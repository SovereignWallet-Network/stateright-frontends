"""Every model check in the report, with expected verdicts asserted on both engines."""
from h1mc import *
exe = compile_pair(HERE / "build/pair")
OK = ["Verified"] * 3 + ["Witness"]; LOST = ["Violated"] + OK[1:]
rows = []
for name, kw in [("valid request", {}), ("refused, body fits in the socket buffer", dict(right_host=0)),
                 ("refused, body does not fit", dict(right_host=0, body=200)), ("valid request, then trailing bytes", dict(extra=2))]:
    for linger in (0, 1):
        for keep in (1, 0):
            for purge in (0, 1):
                bad = not linger and name != "valid request" and (purge or (not keep and "not fit" in name))
                got = check(exe, f"{name} | {'lingering' if linger else 'literal'} close", traces=bool(bad),
                            linger=linger, keep_reading=keep, purge=purge, **kw)
                assert got == (LOST if bad else OK), (name, linger, keep, purge, got)
                rows.append((name, linger, keep, purge, got[0]))
print(f"\nAll {len(rows)} configurations gave the expected verdicts on both engines. Answer lost in:")
for r in rows:
    if r[4] == "Violated": print("  %s | linger=%d keep_reading=%d reset_discards=%d" % r[:4])
