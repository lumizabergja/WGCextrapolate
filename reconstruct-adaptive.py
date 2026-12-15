import base64, hashlib, json, zipfile, zlib
from pathlib import Path
root=Path(__file__).resolve().parent
raw=zlib.decompress(base64.b64decode((root/"adaptive-warp.delta.b64").read_bytes()))
assert hashlib.sha256(raw).hexdigest()=="efb08c1a8e37aea85346469f4873d84bd495045e051ec037656c3cffaa5ecf2f", "Delta mismatch"
ops=json.loads(raw)
source=root/"adaptive"/"Source"
source.mkdir(parents=True,exist_ok=True)
digest=hashlib.sha256()
with zipfile.ZipFile(root/"V3-source.zip") as z:
    for name, edits in sorted(ops.items()):
        data=z.read("FG/Source/"+name)
        if edits is not None:
            lines=data.splitlines(keepends=True)
            data=b"".join(b"".join(lines[x[0]:x[1]]) if isinstance(x,list) else x.encode("ascii") for x in edits)
        (source/name).write_bytes(data)
        digest.update(name.encode()+b"\0"+data)
actual=digest.hexdigest()
assert actual=="acbd4feca4f8bce05a0719cad8af2801ff267a738b36e39fd7a7c45bde84b2e5", "Source mismatch: "+actual
print("Exact adaptive-warp V3 source verified:",actual)
