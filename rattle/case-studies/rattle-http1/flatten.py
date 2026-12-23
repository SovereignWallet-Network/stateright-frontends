"""Flatten rattle-http1's crates into one crate of modules for rattlec. Only `use` paths and the
platform attribute change; every other byte of the implementation is kept."""
import hashlib, re, sys
from pathlib import Path
import os
SRC = Path(os.environ.get("RATTLE_HTTP1", Path(__file__).resolve().parent / "build/rattle-http1"))
CRATES = ["types", "wire", "encode", "engine", "fields"]
def crate(name):
    t = (SRC / name / "src/lib.rt").read_text()
    assert t.count('#![targets("x86_64-linux")]\n') == 1
    t = t.replace('#![targets("x86_64-linux")]\n', "")
    return re.sub(r"^use http1_", "use crate::http1_", t, flags=re.M)
EXPECT = "26054e71cb4cb743bf8e937575c184230f5d7fe4518083e20d25bf6815382f6b"
def digest():
    h = hashlib.sha256()
    for c in CRATES: h.update((SRC / c / "src/lib.rt").read_bytes())
    return h.hexdigest()
def lay(out, main):
    assert digest() == EXPECT, "rattle-http1 changed"
    s = Path(out) / "src"; s.mkdir(parents=True, exist_ok=True)
    for c in CRATES: (s / f"http1_{c}.rt").write_text(crate(c))
    (s / "main.rt").write_text(main)
if __name__ == "__main__":
    main = (SRC / "cli/src/main.rt").read_text().replace('#![targets("x86_64-linux")]\n', "")
    main = re.sub(r"(?<!:)\bhttp1_(\w+)::", r"crate::http1_\1::", main)
    # The driver is not under test: give it the Rust dialect so its casts need no rewriting.
    main = main.replace('#![total]\n', '#![dialect(Rust)]\n', 1)
    mods = "".join(f"mod http1_{c};\n" for c in CRATES)
    # after the leading inner attributes / docs
    lines = main.splitlines(True); i = max(k for k, l in enumerate(lines[:140]) if l.startswith(("#![", "//!"))) + 1
    lay(sys.argv[1], "".join(lines[:i]) + mods + "".join(lines[i:]))
