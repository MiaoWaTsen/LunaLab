"""
Check the dependency rule: list every import that crosses a ring of the
Clean Architecture circles, and say which way it points.

    python scripts/audit_imports.py [ROOT]

ROOT  the repository to scan (default: the current directory).

Each module is placed in a ring, 0 being the innermost:

    0  Entities             simulation/, terrain/
    1  Use cases            backend/services, jobs, job_types, provenance, ports, errors
    2  Interface adapters   backend/routers, schemas, deps, api; database/
    3  Frameworks, drivers  scripts/, main.py

Python's ast module reads the imports, so an import written inside a
function counts too (marked "lazy"), and a comment or string never does.
tests/ and mutants/ (mutmut's copies) are not scanned.

Prints how many imports fall in each kind, then lists the ones worth a look:

    OUTWARD      an inner ring imports an outer one: breaks the rule
    FRAMEWORK    an inner ring (0 or 1) imports a framework such as FastAPI
    inward-skip  points inwards but skips a ring, e.g. a router calling simulation/
    same         within one ring
    inward, fw-ok  (counted only) one ring inwards; an outer ring using a framework

The rings are a judgement about each module's job; change LAYER to move one.
tests/test_ports.py enforces the part that must never break.
"""

import ast
import collections
import pathlib
import sys

LAYER = {
    "simulation": 0, "terrain": 0,
    "backend.services": 1, "backend.job_types": 1, "backend.jobs": 1,
    "backend.provenance": 1, "backend.ports": 1, "backend.errors": 1,
    "backend.routers": 2, "backend.schemas": 2, "backend.deps": 2, "backend.api": 2,
    "database": 2,
    "scripts": 3, "main": 3,
}
FRAMEWORK = {"fastapi", "starlette", "pydantic", "uvicorn", "psycopg", "sqlite3",
             "requests", "httpx", "PIL", "jose", "bcrypt", "passlib"}
LISTED = ("OUTWARD", "FRAMEWORK", "inward-skip", "same")


def ring(module: str):
    """The ring of a module, from the longest matching LAYER key, or None if not ours."""
    best = None
    for prefix, number in LAYER.items():
        if module == prefix or module.startswith(prefix + "."):
            if best is None or len(prefix) > len(best[0]):
                best = (prefix, number)
    return best[1] if best else None


def imports(path: pathlib.Path):
    """(line, imported module, lazy) for each absolute import in a file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    top_level = {id(node) for node in tree.body}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            targets = [node.module]
        else:
            continue
        for target in targets:
            yield node.lineno, target, id(node) not in top_level


def classify(source: str, target: str):
    """The kind of an import from module `source` of module `target`, or None if irrelevant."""
    here, there = ring(source), ring(target)
    if there is not None:
        if there == here and source.split(".")[0] == target.split(".")[0]:
            return None   # inside one package
        if there > here:
            return "OUTWARD"
        if there < here - 1:
            return "inward-skip"
        return "inward" if there < here else "same"
    if target.split(".")[0] in FRAMEWORK:
        return "FRAMEWORK" if here in (0, 1) else "fw-ok"
    return None


def audit(root: pathlib.Path):
    rows = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if rel.parts[0] in ("tests", "mutants") or "__pycache__" in rel.parts:
            continue
        source = ".".join(rel.with_suffix("").parts).removesuffix(".__init__")
        if ring(source) is None:
            continue
        for line, target, lazy in imports(path):
            kind = classify(source, target)
            if kind:
                rows.append((kind, f"{rel}:{line}", target, lazy))
    return rows


def main():
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    rows = audit(root)
    print(dict(collections.Counter(kind for kind, *_ in rows)))
    for kind in LISTED:
        print(f"\n== {kind}")
        for row_kind, where, target, lazy in rows:
            if row_kind == kind:
                print(f"  {where}  -> {target}{'  (lazy)' if lazy else ''}")


if __name__ == "__main__":
    main()
