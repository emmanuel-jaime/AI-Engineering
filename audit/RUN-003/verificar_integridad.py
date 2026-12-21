"""Comprueba el cambio de commit y busca indicios de información sensible sin imprimir valores."""

import difflib
import hashlib
import json
import pathlib
import re
import subprocess
import sys


ROOT = pathlib.Path.cwd()
BEFORE = "078a0571679fc65309459e2cbd9b9cf3ad3785bf"
AFTER = "cc9386f2ef7421e403915040a1140372141d6315"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def blob(commit, path):
    return git("show", f"{commit}:{path}")


def text(commit, path):
    data = blob(commit, path)
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        decoded = data.decode("utf-16")
    else:
        try:
            decoded = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            decoded = data.decode("latin-1")
    return decoded.replace("\r\n", "\n")


def paths(commit):
    return git("ls-tree", "-r", "--name-only", commit).decode().splitlines()


print("HEAD", git("rev-parse", "HEAD").decode().strip())
print("origin/master", git("rev-parse", "origin/master").decode().strip())
print("Mismo padre", git("rev-parse", BEFORE + "^") == git("rev-parse", AFTER + "^"))
changed = git("diff", "--name-only", BEFORE, AFTER).decode().splitlines()
print("Archivos distintos", len(changed))
print("Archivos sin cambio", len(set(paths(AFTER)) - set(changed)))
for path in changed:
    previous = text(BEFORE, path)
    current = text(AFTER, path)
    if path.endswith(".txt"):
        replaced = previous.replace(str(ROOT), "<repo>").replace(ROOT.as_posix(), "<repo>")
        raw = blob(BEFORE, path).replace(str(ROOT).encode(), b"<repo>").replace(ROOT.as_posix().encode(), b"<repo>")
        print(path, "solo reemplazo literal de ruta", replaced == current,
              "igualdad exacta de bytes después del reemplazo", raw == blob(AFTER, path),
              "líneas", len(previous.splitlines()), len(current.splitlines()))
    else:
        edits = [op for op in difflib.SequenceMatcher(None, previous.splitlines(), current.splitlines()).get_opcodes()
                 if op[0] != "equal"]
        print(path, "operaciones de edición", edits)
        for kind, start, end, a, b in edits:
            # Los rangos se informan, sin imprimir las líneas antiguas o rutas personales.
            print("  líneas modificadas antes/después", start + 1, end, a + 1, b, "tipo", kind)


print("\nComparación de pruebas originales con huellas RUN-001 (LF/CRLF)")
initial = {row["archivo"]: row["sha256_inicial"].lower()
           for row in json.loads(text(AFTER, "audit/RUN-001/integridad.json"))}


def hashes(content):
    data = content.replace(b"\r\n", b"\n")
    return {hashlib.sha256(data).hexdigest(), hashlib.sha256(data.replace(b"\n", b"\r\n")).hexdigest()}


schemas_test = "tests/test_schemas_and_manager.py"
print(schemas_test, initial[schemas_test] in hashes(blob(AFTER, schemas_test)))
clients_test = "tests/test_clients.py"
current = text(AFTER, clients_test)
old_fixture = '''def openai_stream(request: httpx2.Request) -> httpx2.Response:
    def chunk(content: str | None) -> dict:
        return {"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": "test-model",
                "choices": [{"index": 0, "delta": {"content": content}, "finish_reason": None}]}
    return sse([(None, chunk("Medida ")), (None, chunk(None)), (None, chunk("del desorden.")),
                (None, "[DONE]")])'''
rebuilt = re.sub(r"def openai_stream\(request:.*?(?=\n\n\ndef anthropic_message)",
                 lambda _: old_fixture, current, count=1, flags=re.S)
print(clients_test, "revirtiendo exclusivamente el fixture", initial[clients_test] in hashes(rebuilt.encode()))

if len(sys.argv) == 2:
    # Opcional: reconstruir el archivo de pruebas RUN-001 para ejecutarlo en una copia temporal.
    assert initial[clients_test] in hashes(rebuilt.encode())
    pathlib.Path(sys.argv[1]).write_bytes(rebuilt.encode())
    sys.exit(0)


PATTERNS = {
    "clave OpenAI/Anthropic": r"\bsk-(?:[A-Za-z0-9_-]{20,})\b",
    "token GitHub": r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b",
    "clave AWS": r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "clave privada": r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----",
    "token bearer literal": r"(?i)\bBearer [A-Za-z0-9._\-]{24,}",
    "ruta de perfil personal": r"(?i)(?:[A-Z]:[\\/]+(?:Users|Documents and Settings)[\\/]+[^\\/\r\n]+|/(?:home|Users)/[^/\s]+)",
    "correo electrónico": r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b",
}
print("\nEscaneo de indicios en los archivos versionados (no se muestran valores)")
for commit in (AFTER, BEFORE, git("rev-parse", AFTER + "^").decode().strip()):
    print("Revisión", commit[:7], "archivos", len(paths(commit)))
    counts = {kind: 0 for kind in PATTERNS}
    for path in paths(commit):
        content = text(commit, path)
        for kind, pattern in PATTERNS.items():
            matches = list(re.finditer(pattern, content))
            if matches:
                counts[kind] += len(matches)
                marker = ""
                if kind == "correo electrónico":
                    synthetic = all(m.group().lower().endswith(("@example.com", "@example.org", "@example.net"))
                                    for m in matches)
                    marker = " (todos de ejemplo)" if synthetic else " (requiere revisión)"
                print(f"  {path} | {kind} | {len(matches)}{marker}")
    print("Totales", counts)


print("\nMetadatos de los commits públicos (sin valores personales)")
for commit in (AFTER, git("rev-parse", AFTER + "^").decode().strip()):
    emails = git("show", "-s", "--format=%ae%n%ce", commit).decode().splitlines()
    print(commit[:7], ["noreply" if ("noreply" in item.lower()) else "correo no anonimizado" for item in emails])
