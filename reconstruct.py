import base64, hashlib, io, pathlib, tarfile
root = pathlib.Path(__file__).resolve().parent
parts = [root / "payload" / ("%02d.b64" % i) for i in range(10)]
data = base64.b64decode("".join(p.read_text(encoding="ascii").strip() for p in parts), validate=True)
actual = hashlib.sha256(data).hexdigest()
expected = "5d651542567336b9db6439bd037a831c90f386050947ce1eda89db86c96a362c"
if actual != expected:
    raise SystemExit("Source SHA-256 mismatch: " + actual)
out = root / "source"
out.mkdir(exist_ok=True)
with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as archive:
    for member in archive.getmembers():
        path = out / member.name
        if not member.isfile() or not path.resolve().is_relative_to(out.resolve()):
            raise SystemExit("Unexpected archive member: " + member.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(archive.extractfile(member).read())
print("Verified and extracted exact NvFBC Window UI source.")
