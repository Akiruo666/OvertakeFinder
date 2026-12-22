"""Walks the entries of an unpacked chunk and matches them to schema groups (research code)."""
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schema

def walk(c, groups):
    tails = {}
    for i, g in enumerate(groups):
        tails.setdefault(bytes.fromhex(g["tail"])[4:], []).append(i)
    p = 8
    out = []
    while p + 16 <= len(c):
        a, n, ln, z = struct.unpack_from("<IIII", c, p)
        end = p + 16 + ln
        if end + 8 > len(c):
            out.append(("stop", p, a, n, ln, z)); break
        hsh = c[end:end + 8]
        out.append((p, a, n, ln, z, tails.get(hsh)))
        p = end + 8
    return out, p

if __name__ == "__main__":
    c = open(sys.argv[1], "rb").read()
    t = open(sys.argv[2], "rb").read()
    h, groups, _ = schema.parse(t, t.find(b"frame") - 10)
    es, p = walk(c, groups)
    print("entries", len(es), "ended at", p, "of", len(c))
    for e in es[:8] + es[-4:]:
        print(e[:5], [groups[i]["name"] for i in (e[5] or [])][:2], (e[5] or [])[:4])
    print("unmatched:", sum(1 for e in es if e[0] != "stop" and not e[5]))
    print("a values:", sorted(set(e[1] for e in es if e[0] != "stop"))[:20])
