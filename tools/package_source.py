"""Create a source-only ZIP from explicit paths; never include secrets or databases."""
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
output = ROOT / "dist"
output.mkdir(exist_ok=True)
archive = output / "Group-10_Homework_III_Source.zip"
directories = ["common", "services", "tests", "tools", "docs", ".github/workflows"]
files = [".gitignore", ".gitattributes", ".dockerignore", "requirements.txt", "requirements-dev.txt", "README.md",
         "service.py", "run_local.py", "START.cmd", "START-8090.cmd", "Dockerfile", "compose.yaml", "render.yaml"]
selected = [ROOT / name for name in files]
for directory in directories:
    selected.extend(p for p in (ROOT / directory).rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
for name in ("integration-results.json", "browser-results.json", "docker-results.json"):
    path = ROOT / "artifacts" / name
    if path.exists():
        selected.append(path)
manifest = {}
with ZipFile(archive, "w", ZIP_DEFLATED) as zip_file:
    for path in sorted(set(selected)):
        if not path.exists():
            raise SystemExit(f"Required source file is missing: {path}")
        relative = path.relative_to(ROOT).as_posix()
        zip_file.write(path, "SENG315-HW3/" + relative)
        manifest[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    zip_file.writestr("SENG315-HW3/SOURCE_MANIFEST.json", json.dumps(manifest, indent=2))
with ZipFile(archive) as zip_file:
    assert zip_file.testzip() is None
    for name in zip_file.namelist():
        assert ".venv/" not in name and ".browsers/" not in name and "/runtime/" not in name
        assert not name.endswith("/.env") and not name.endswith(".sqlite3")
print(f"Created {archive}")
print(f"{len(manifest)} source/evidence files; {archive.stat().st_size:,} bytes; ZIP integrity verified.")
