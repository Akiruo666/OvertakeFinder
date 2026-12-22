"""Research parser for the schema in the TRLR block of an ACRP2 (v2) replay."""
import struct, sys

def parse(d, start):
    """Groups from `start` (the 8-byte schema hash) on. Returns hash, list of groups, end offset."""
    h = d[start:start + 8]
    p = start + 8
    groups = []
    while p + 2 <= len(d):
        n = struct.unpack_from("<H", d, p)[0]
        if not (1 <= n <= 40):
            break
        name = d[p + 2:p + 2 + n]
        if not all(32 <= c < 127 for c in name):
            break
        q = p + 2 + n
        hdr = d[q:q + 20]
        kind, z1, percar, period, b10, x, b13, size, nf = struct.unpack_from("<BIBIBHBIH", hdr)
        q += 20
        fields = []
        for _ in range(nf):
            rs, nl = struct.unpack_from("<HH", d, q)
            fname = d[q + 4:q + 4 + nl].decode()
            body = d[q + 4 + nl:q + 2 + rs]
            vtype, comps, sem, b3, b4 = body[:5]
            quantum, off = struct.unpack_from("<fI", body, 5)
            fields.append(dict(name=fname, vtype=vtype, comps=comps, sem=sem, b3=b3, b4=b4, q=quantum, off=off,
                               extra=body[13:].hex()))
            q += 2 + rs
        tail = d[q:q + 12]
        groups.append(dict(name=name.decode(), kind=kind, z1=z1, percar=percar, period=period, b10=b10, x=x, b13=b13,
                           size=size, fields=fields, tail=tail.hex(), at=p))
        p = q + 12
    return h, groups, p

if __name__ == "__main__":
    d = open(sys.argv[1], "rb").read()
    start = d.find(b"frame") - 10
    h, groups, end = parse(d, start)
    print("hash", h.hex(), "groups", len(groups), "end", end, "of", len(d))
    for g in groups[:40]:
        print("%-16s kind %d pc %d period %6d x %5d size %4d n %2d tail %s" % (
            g["name"], g["kind"], g["percar"], g["period"], g["x"], g["size"], len(g["fields"]), g["tail"]))
        for f in g["fields"]:
            print("     %-20s type %2d comps %d sem %d b3 %3d b4 %2d q %-12.6g off %3d %s" % (
                f["name"], f["vtype"], f["comps"], f["sem"], f["b3"], f["b4"], f["q"], f["off"], f["extra"]))
    print("after schema:", d[end:end + 64].hex(" "))
