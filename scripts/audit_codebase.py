"""Automated AST/regex codebase audit gate for CyberFin.

Exits non-zero if any non-test Python source file contains:
- Hardcoded demo account IDs (ACC_002747, ACC_004611, ACC_000815)
- Legacy google.generativeai imports
- Import-time or runtime sys.stdout / sys.stderr reassignment
- Printing api_key / secret values
- TODO / FIXME markers or non-abstract NotImplementedError / pass-only stubs
- Random fake risk scoring inside scoring functions
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {
    ".git",
    ".repowise",
    ".claude",
    ".github",
    ".vscode",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "venv",
    "env",
    "tests",
    "docs",
}

HARDCODED_ID_RE = re.compile(r"\b(?:ACC_002747|ACC_004611|ACC_000815)\b")
LEGACY_GENAI_RE = re.compile(r"\bgoogle\.generativeai\b|google-generativeai")
STD_REASSIGN_RE = re.compile(r"\bsys\.(?:stdout|stderr)\s*=")
PRINT_SECRET_RE = re.compile(r"\bprint\s*\([^\n]*(?:api_key|GEMINI_API_KEY|NEO4J_PASSWORD|SUPABASE_KEY)", re.IGNORECASE)
TODO_FIXME_RE = re.compile(r"\b(?:TODO|FIXME)\b")
FAKE_RANDOM_RE = re.compile(r"\b(?:random\.uniform|np\.random\.)")
SCORING_FUNC_RE = re.compile(r"(?:risk|score)", re.IGNORECASE)


def _is_test_file(rel: Path) -> bool:
    if any(part in SKIP_DIRS for part in rel.parts):
        return True
    if rel.name.startswith("test_") and len(rel.parts) == 1:
        return True
    if rel.as_posix() == "scripts/audit_codebase.py":
        return True
    return False


def _is_abstractmethod(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in node.decorator_list:
        if isinstance(dec, ast.Name) and dec.id == "abstractmethod":
            return True
        if isinstance(dec, ast.Attribute) and dec.attr == "abstractmethod":
            return True
    return False


def _is_docstring_stmt(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)


def _is_ellipsis_expr(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis


def _stub_finding(rel: Path, node: ast.FunctionDef | ast.AsyncFunctionDef, body: List[ast.stmt]) -> List[Tuple[str, int, str]]:
    if len(body) != 1:
        return []
    only = body[0]
    if isinstance(only, ast.Pass) and node.name != "close":
        return [(rel.as_posix(), only.lineno, f"Empty pass-only stub function `{node.name}`")]
    if _is_ellipsis_expr(only):
        return [(rel.as_posix(), only.lineno, f"Ellipsis-only stub function `{node.name}`")]
    return []


def _check_function_node(
    rel: Path,
    source: str,
    node: ast.FunctionDef | ast.AsyncFunctionDef,
) -> List[Tuple[str, int, str]]:
    if _is_abstractmethod(node):
        return []
    body = [stmt for stmt in node.body if not _is_docstring_stmt(stmt)]
    out = _stub_finding(rel, node, body)
    if SCORING_FUNC_RE.search(node.name) and FAKE_RANDOM_RE.search(ast.get_source_segment(source, node) or ""):
        out.append((rel.as_posix(), node.lineno, f"Random scoring call inside `{node.name}`"))
    return out


def _is_not_implemented_raise(node: ast.Raise) -> bool:
    if node.exc is None:
        return False
    exc_node = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    return isinstance(exc_node, ast.Name) and exc_node.id == "NotImplementedError"


def _collect_abstract_nodes(tree: ast.AST) -> set[ast.AST]:
    return {
        sub
        for cand in ast.walk(tree)
        if isinstance(cand, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_abstractmethod(cand)
        for sub in ast.walk(cand)
    }


def _audit_ast(rel: Path, source: str) -> List[Tuple[str, int, str]]:
    try:
        tree = ast.parse(source, filename=str(rel))
    except SyntaxError as exc:
        return [(rel.as_posix(), exc.lineno or 1, f"SyntaxError: {exc.msg}")]
    abstract_nodes = _collect_abstract_nodes(tree)
    findings: List[Tuple[str, int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            findings.extend(_check_function_node(rel, source, node))
        elif isinstance(node, ast.Raise) and _is_not_implemented_raise(node) and node not in abstract_nodes:
            findings.append((rel.as_posix(), node.lineno, "Non-abstract NotImplementedError stub"))
    return findings


def _audit_file(path: Path) -> List[Tuple[str, int, str]]:
    rel = path.relative_to(ROOT)
    if _is_test_file(rel):
        return []
    source = path.read_text(encoding="utf-8", errors="replace")
    findings: List[Tuple[str, int, str]] = []

    for lineno, line in enumerate(source.splitlines(), 1):
        stripped = line.strip()
        if HARDCODED_ID_RE.search(line):
            findings.append((rel.as_posix(), lineno, f"Hardcoded demo account ID: {stripped[:90]}"))
        if LEGACY_GENAI_RE.search(line):
            findings.append((rel.as_posix(), lineno, f"Legacy google.generativeai reference: {stripped[:90]}"))
        if STD_REASSIGN_RE.search(line):
            findings.append((rel.as_posix(), lineno, f"sys.stdout/sys.stderr reassignment: {stripped[:90]}"))
        if PRINT_SECRET_RE.search(line):
            findings.append((rel.as_posix(), lineno, f"Potential secret print statement: {stripped[:90]}"))
        if TODO_FIXME_RE.search(line):
            findings.append((rel.as_posix(), lineno, f"TODO/FIXME marker: {stripped[:90]}"))

    findings.extend(_audit_ast(rel, source))
    return findings


def _audit_requirements() -> List[Tuple[str, int, str]]:
    req_file = ROOT / "requirements.txt"
    if not req_file.exists():
        return []
    return [
        ("requirements.txt", lineno, f"Legacy google-generativeai dependency: {line.strip()}")
        for lineno, line in enumerate(req_file.read_text(encoding="utf-8").splitlines(), 1)
        if LEGACY_GENAI_RE.search(line)
    ]


def _audit_docs(doc_targets: Tuple[str, ...]) -> List[Tuple[str, int, str]]:
    stale_pth_re = re.compile(r"best_gnn_a_transactions\.pth")
    checks = (
        (HARDCODED_ID_RE, "Hardcoded legacy demo account ID in doc"),
        (LEGACY_GENAI_RE, "Legacy google-generativeai reference in doc"),
        (stale_pth_re, "Stale quarantined .pth reference in doc"),
    )
    findings: List[Tuple[str, int, str]] = []
    for doc_name in doc_targets:
        doc_path = ROOT / doc_name
        if not doc_path.exists():
            continue
        lines = doc_path.read_text(encoding="utf-8", errors="replace").splitlines()
        findings.extend(
            (doc_name, lineno, f"{msg}: {line.strip()[:90]}")
            for lineno, line in enumerate(lines, 1)
            for pat, msg in checks
            if pat.search(line)
        )
    return findings


def main() -> int:
    py_files = [p for p in sorted(ROOT.rglob("*.py")) if not _is_test_file(p.relative_to(ROOT))]
    all_findings = [item for py_file in py_files for item in _audit_file(py_file)]
    doc_targets = ("README.md",)
    all_findings.extend(_audit_requirements())
    all_findings.extend(_audit_docs(doc_targets))

    if all_findings:
        print(f"AUDIT FAILED: {len(all_findings)} issue(s) across {len(py_files)} Python files:")
        for rel_path, lineno, msg in all_findings:
            print(f"  {rel_path}:{lineno}: {msg}")
        return 1

    print(f"AUDIT PASSED: 0 issues across {len(py_files)} source Python files, requirements.txt, and {len(doc_targets)} docs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
