"""Medición aproximada de líneas ejecutadas por la suite original, usando Python 3.12.

No mide ramas, y su denominador usa la tabla de líneas de bytecode de stdlib trace.
Ejecutar desde la raíz del repositorio con python -B audit/RUN-001/measure_original_lines.py.
"""

import pathlib
import sys
import trace

import pytest


root = pathlib.Path.cwd().resolve()
files = {str((root / path).resolve()): set() for path in (
    "schemas.py", "manager.py", "main.py", "clients/__init__.py", "clients/base.py",
    "clients/openai_client.py", "clients/anthropic_client.py",
)}


def collect(frame, event, arg):
    executed = files.get(frame.f_code.co_filename)
    if executed is None:
        return None
    if event == "line":
        executed.add(frame.f_lineno)
    return collect


sys.settrace(collect)
try:
    status = pytest.main(["-p", "no:cacheprovider", "-vv", "tests"])
finally:
    sys.settrace(None)

total_hit = total_lines = 0
print("\nLíneas ejecutables según stdlib trace (aproximación, no cobertura de ramas):")
for filename, executed in files.items():
    executable = {line for line in trace._find_executable_linenos(filename) if line > 0}
    hit = len(executable & executed)
    total_hit += hit
    total_lines += len(executable)
    print(f"{pathlib.Path(filename).relative_to(root)}: {hit}/{len(executable)} = {100 * hit / len(executable):.1f}%")
    print("  Líneas sin ejecutar:", ", ".join(map(str, sorted(executable - executed))))
print(f"TOTAL: {total_hit}/{total_lines} = {100 * total_hit / total_lines:.1f}%")
raise SystemExit(status)
