"""Reassemble and verify the ASTRA research bundles using only Python 3."""
import hashlib
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
manifest = json.loads((here / "manifest.json").read_text(encoding="utf-8"))
destination = Path(sys.argv[1]) if len(sys.argv) == 2 else here / "restored"
if len(sys.argv) > 2:
    raise SystemExit("Usage: python restore.py [output_directory]")
destination.mkdir(parents=True, exist_ok=True)
for item in manifest:
    name = item["name"]
    source = [here / name] if item["parts"] == 1 else [
        here / (name + ".part%03d" % i) for i in range(1, item["parts"] + 1)
    ]
    data = b"".join(p.read_bytes() for p in source)
    if len(data) != item["size"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("size or checksum mismatch: " + name)
    target = destination / name
    if target.exists() and target.read_bytes() != data:
        raise FileExistsError("refusing to overwrite different file: " + str(target))
    target.write_bytes(data)
    print("Verified", name)
print("PASS: archive checksums")
