"""Run the same offline package and regression checks locally and in CI."""

import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/narwal_cloud"


def run(*args):
    print("+ python", *args, flush=True)
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)


def main():
    version = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))["version"]
    ref = os.getenv("GITHUB_REF", "")
    if ref.startswith("refs/tags/v") and ref != f"refs/tags/v{version}":
        raise SystemExit(f"Tag {ref} does not match manifest version {version}")
    run("-m", "ruff", "check", "--isolated", "--target-version", "py313", "--select",
        "E4,E7,E9,F", "custom_components", "tests", "build_release.py", ".github/check.py")
    run("-m", "compileall", "-q", "custom_components", "tests", "build_release.py")
    run("build_release.py")
    sources = {p.relative_to(ROOT).as_posix(): p for p in COMPONENT.rglob("*")
               if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}
    with ZipFile(ROOT / "dist" / f"narwal-cloud-eu-{version}.zip") as archive:
        if sorted(archive.namelist()) != sorted(sources):
            raise SystemExit("Release ZIP has missing, duplicate or unexpected entries")
        for name, path in sources.items():
            if archive.read(name) != path.read_bytes():
                raise SystemExit(f"Archive differs from source: {name}")
    tests = sorted((ROOT / "tests").glob("test_*.py"))
    required = {"test_dock_diagnostic.py", "test_z10_transport.py", "test_z_ultra.py"}
    missing = required - {test.name for test in tests if test.is_file()}
    if missing:
        raise SystemExit(f"Missing required standalone tests: {', '.join(sorted(missing))}")
    for test in tests:
        run(test.relative_to(ROOT).as_posix())
    print(f"Verified v{version}: {len(sources)} packaged files, {len(tests)} test modules")


if __name__ == "__main__":
    main()
