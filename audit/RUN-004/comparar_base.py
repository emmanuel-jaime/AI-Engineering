"""Ejecuta las regresiones N-01 sobre la revisión base y el árbol actual."""

import io
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

BASE = "cc9386f2ef7421e403915040a1140372141d6315"
ROOT = Path(__file__).resolve().parents[2]
TEST = Path("tests/test_regressions_run003.py")
ARGS = ["-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "--tb=line", str(TEST), "-k", "test_n01"]


def execute(directory):
    env = {name: value for name, value in os.environ.items() if name.upper() != "PYTHONPATH"}
    return subprocess.run([sys.executable, *ARGS], cwd=directory, capture_output=True,
                          encoding="utf-8", errors="replace", env=env, timeout=90)


def show(label, result, directory):
    print(f"Revisión: {label} | cwd: {('<repo>' if directory == ROOT else '<base>')}", flush=True)
    print("Comando: python " + " ".join(ARGS), flush=True)
    output = result.stdout + result.stderr
    for path, placeholder in ((ROOT, "<repo>"), (directory, "<base>")):
        output = output.replace(str(path), placeholder).replace(path.as_posix(), placeholder)
    print(output, end="", flush=True)
    print(f"Exit code: {result.returncode}", flush=True)


def main():
    package = subprocess.check_output(["git", "archive", "--format=zip", BASE], cwd=ROOT)
    with TemporaryDirectory(prefix="audit-run004-") as temporary:
        base = Path(temporary)
        with ZipFile(io.BytesIO(package)) as archive:
            archive.extractall(base)
        shutil.copyfile(ROOT / TEST, base / TEST)
        previous = execute(base)
        show(BASE, previous, base)
    current = execute(ROOT)
    show("árbol local", current, ROOT)
    return 0 if previous.returncode == 1 and current.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
