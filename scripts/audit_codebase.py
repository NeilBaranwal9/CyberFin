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


def _audit_ast(rel: Path, source: str) -> List[Tuple[str, int, str]]:
    findings: List[Tuple[str, int, str]] = []
    try:
        tree = ast.parse(source, filename=str(rel))
    except SyntaxError as exc:
        findings.append((rel.as_posix(), exc.lineno or 1, f"SyntaxError: {exc.msg}"))
        return findings

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            is_abs = _is_abstractmethod(node)
            body = [
                stmt
                for stmt in node.body
                if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str))
            ]
            if not is_abs and len(body) == 1:
                only = body[0]
                if isinstance(only, ast.Pass) and node.name != "close":
                    findings.append((rel.as_posix(), only.lineno, f"Empty pass-only stub function `{node.name}`"))
                elif isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant) and only.value.value is Ellipsis:
                    findings.append((rel.as_posix(), only.lineno, f"Ellipsis-only stub function `{node.name}`"))

            if not is_abs and SCORING_FUNC_RE.search(node.name):
                seg = ast.get_source_segment(source, node) or ""
                if FAKE_RANDOM_RE.search(seg):
                    findings.append((rel.as_posix(), node.lineno, f"Random scoring call inside `{node.name}`"))

        elif isinstance(node, ast.Raise) and node.exc is not None:
            exc_node = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            if isinstance(exc_node, ast.Name) and exc_node.id == "NotImplementedError":
                # Allow NotImplementedError strictly inside @abstractmethod bodies.
                parent_ok = False
                for candidate in ast.walk(tree):
                    if isinstance(candidate, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_abstractmethod(candidate):
                        if any(sub is node for sub in ast.walk(candidate)):
                            parent_ok = True
                            break
                if not parent_ok:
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


def main() -> int:
    py_files = sorted(ROOT.rglob("*.py"))
    all_findings: List[Tuple[str, int, str]] = []
    scanned = 0
    for py_file in py_files:
        rel = py_file.relative_to(ROOT)
        if _is_test_file(rel):
            continue
        scanned += 1
        all_findings.extend(_audit_file(py_file))

    req_file = ROOT / "requirements.txt"
    if req_file.exists():
        for lineno, line in enumerate(req_file.read_text(encoding="utf-8").splitlines(), 1):
            if LEGACY_GENAI_RE.search(line):
                all_findings.append(("requirements.txt", lineno, f"Legacy google-generativeai dependency: {line.strip()}"))

    doc_targets = (
        "README.md",
        "DEMO_CHEAT_SHEET.txt",
        "TESTING_GUIDE.md",
        "AI_FEATURES_GUIDE.md",
        "GNN_INTEGRATION_COMPLETE.md",
        "PROJECT_INDEX.md",
    )
    stale_pth_re = re.compile(r"best_gnn_a_transactions\.pth")
    for doc_name in doc_targets:
        doc_path = ROOT / doc_name
        if not doc_path.exists():
            continue
        for lineno, line in enumerate(doc_path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            stripped = line.strip()
            if HARDCODED_ID_RE.search(line):
                all_findings.append((doc_name, lineno, f"Hardcoded legacy demo account ID in doc: {stripped[:90]}"))
            if LEGACY_GENAI_RE.search(line):
                all_findings.append((doc_name, lineno, f"Legacy google-generativeai reference in doc: {stripped[:90]}"))
            if stale_pth_re.search(line):
                all_findings.append((doc_name, lineno, f"Stale quarantined .pth reference in doc: {stripped[:90]}"))

    if all_findings:
        print(f"AUDIT FAILED: {len(all_findings)} issue(s) across {scanned} Python files:")
        for rel_path, lineno, msg in all_findings:
            print(f"  {rel_path}:{lineno}: {msg}")
        return 1

    print(f"AUDIT PASSED: 0 issues across {scanned} source Python files, requirements.txt, and {len(doc_targets)} companion docs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
