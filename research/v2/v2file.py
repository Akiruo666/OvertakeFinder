"""Opens an ACRP2 (v2) replay: chunks, trailer and schema (research code, needs the zstandard package)."""
import os, sys, struct, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zstandard, schema, walk, decode

class V2:
    def __init__(self, path):
        self.b = open(path, "rb").read()
        self.chunks = [m.start() for m in re.finditer(rb"CHNK", self.b)]
        last = self.chunks[-1]
        end = last + 48 + struct.unpack_from("<I", self.b, last + 32)[0]
        t = self.b.find(b"TRLR", end - 4)
        size, usize = struct.unpack_from("<II", self.b, t + 4)
        self.trailer = zstandard.ZstdDecompressor().decompress(self.b[t + 16:t + 16 + size], max_output_size=usize + 10)
        self.hash, self.groups, _ = schema.parse(self.trailer, self.trailer.find(b"frame") - 10)

    def chunk(self, k):
        c0 = self.chunks[k]
        cs = struct.unpack_from("<I", self.b, c0 + 32)[0]
        usize = struct.unpack_from("<I", self.b, c0 + 36)[0]
        return zstandard.ZstdDecompressor().decompress(self.b[c0 + 48:c0 + 48 + cs], max_output_size=usize + 10)

    def entries(self, k, name):
        c = self.chunk(k)
        es, _ = walk.walk(c, self.groups)
        out = []
        for e in es:
            if e[0] == "stop":
                continue
            if e[5] and self.groups[e[5][0]]["name"] == name:
                out.append((e[5][0], decode.entry(c, e[0], e[2], e[3])))
        return out
