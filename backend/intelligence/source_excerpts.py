"""Commit-pinned source excerpts, secret filtering, and Python AST symbol extraction (Milestone 8)."""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|secret[_-]?key|password|access[_-]?token|private[_-]?key)\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)

_GENERATED_HINTS = ("_pb2.py", ".min.js", ".min.css", "node_modules/", "vendor/", "dist/", "build/")


def is_binary_or_generated(path: str, raw: bytes) -> bool:
    """Reject binary payloads (null bytes) and obvious generated/vendored files."""
    low = (path or "").lower()
    if any(h in low for h in _GENERATED_HINTS):
        return True
    if b"\x00" in raw[:2048]:
        return True
    return False


def redact_secrets(text: str) -> tuple[str, int]:
    """Redact potential hardcoded secrets before storing or sending excerpts to an LLM."""
    count = 0
    cleaned = text
    for pat in _SECRET_PATTERNS:
        cleaned, n = pat.subn("[REDACTED_SECRET]", cleaned)
        count += n
    return cleaned, count


@dataclass
class ExtractedSymbol:
    name: str
    kind: str  # class | function | method | route
    line_start: int
    line_end: int
    parent: str | None = None
    docstring: str = ""
    decorators: list[str] = field(default_factory=list)


@dataclass
class SourceExcerpt:
    evidence_id: str
    repository_id: str
    commit_sha: str
    file_path: str
    start_line: int
    end_line: int
    content: str
    content_hash: str
    symbols: list[str] = field(default_factory=list)
    language: str = "python"
    redacted_secrets: int = 0
    verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "repository_id": self.repository_id,
            "commit_sha": self.commit_sha,
            "file_path": self.file_path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "content": self.content,
            "content_hash": self.content_hash,
            "symbols": self.symbols,
            "language": self.language,
            "redacted_secrets": self.redacted_secrets,
            "verified": self.verified,
        }


def extract_python_symbols(source_text: str) -> list[ExtractedSymbol]:
    """Parse Python AST safely (never executes code) to extract classes, functions, methods, and routes."""
    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return []

    symbols: list[ExtractedSymbol] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
            doc = (ast.get_docstring(node) or "").splitlines()[0][:120] if ast.get_docstring(node) else ""
            symbols.append(ExtractedSymbol(name=node.name, kind="class", line_start=node.lineno, line_end=end_ln, docstring=doc))
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    m_end = getattr(item, "end_lineno", item.lineno) or item.lineno
                    m_doc = (ast.get_docstring(item) or "").splitlines()[0][:120] if ast.get_docstring(item) else ""
                    symbols.append(
                        ExtractedSymbol(
                            name=item.name,
                            kind="method",
                            line_start=item.lineno,
                            line_end=m_end,
                            parent=node.name,
                            docstring=m_doc,
                        )
                    )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
            decs = [ast.unparse(d)[:60] for d in node.decorator_list] if hasattr(ast, "unparse") else []
            is_route = any(k in d.lower() for d in decs for k in ("route", ".get(", ".post(", ".put(", ".delete("))
            doc = (ast.get_docstring(node) or "").splitlines()[0][:120] if ast.get_docstring(node) else ""
            symbols.append(
                ExtractedSymbol(
                    name=node.name,
                    kind="route" if is_route else "function",
                    line_start=node.lineno,
                    line_end=end_ln,
                    docstring=doc,
                    decorators=decs,
                )
            )
    return symbols


def build_source_excerpt(
    *,
    repository_id: str,
    commit_sha: str,
    file_path: str,
    full_source: str,
    preferred_symbols: list[str] | None = None,
    max_lines: int = 24,
    language: str = "python",
) -> SourceExcerpt:
    """Slice a precise, line-numbered excerpt anchored on a meaningful symbol or module top."""
    cleaned, redacted = redact_secrets(full_source)
    lines = cleaned.splitlines()
    total = max(1, len(lines))
    start_line = 1
    end_line = min(total, max_lines)
    matched_syms: list[str] = []

    if language == "python":
        syms = extract_python_symbols(cleaned)
        target = None
        if preferred_symbols:
            wanted = {s.lower() for s in preferred_symbols}
            target = next((s for s in syms if s.name.lower() in wanted), None)
        if target is None:
            # Prefer a meaningful class or route/function over imports
            target = next((s for s in syms if s.kind in {"class", "route"}), None) or (syms[0] if syms else None)
        if target is not None:
            start_line = max(1, target.line_start)
            end_line = min(total, max(start_line, min(target.line_end, start_line + max_lines - 1)))
            matched_syms = [f"{target.parent}.{target.name}" if target.parent else target.name]
        else:
            matched_syms = [s.name for s in syms[:4]]

    elif language in {"javascript", "typescript", "tsx"}:
        # Optional Tree-sitter source ranges, using the original unredacted source
        # only for syntax locations; emitted text is always redacted.
        from backend.intelligence.semantic_parsers import parse_source
        result = parse_source(full_source,language,file_path)
        syms=result.get("symbols",[])
        wanted={s.lower() for s in preferred_symbols or []}
        target=next((s for s in syms if s["name"].lower() in wanted or s["qualified"].lower() in wanted),None)
        target=target or (syms[0] if syms else None)
        if target:
            start_line=max(1,target["line"])
            end_line=min(total,max(start_line,min(target["end"],start_line+max_lines-1)))
            matched_syms=[target["qualified"]]

    snippet = "\n".join(lines[start_line - 1 : end_line])
    digest = hashlib.sha256(f"{repository_id}:{commit_sha}:{file_path}:{start_line}:{end_line}:{snippet}".encode("utf-8")).hexdigest()[:16]
    return SourceExcerpt(
        evidence_id=f"ev:src:{digest[:10]}",
        repository_id=repository_id,
        commit_sha=commit_sha,
        file_path=file_path,
        start_line=start_line,
        end_line=end_line,
        content=snippet,
        content_hash=digest,
        symbols=matched_syms,
        language=language,
        redacted_secrets=redacted,
        verified=True,
    )


def verify_excerpt_matches_source(excerpt: SourceExcerpt, full_source: str) -> bool:
    """Confirm a displayed excerpt exactly matches the retrieved pinned source lines."""
    cleaned, _ = redact_secrets(full_source)
    lines = cleaned.splitlines()
    if excerpt.start_line < 1 or excerpt.end_line > len(lines) or excerpt.start_line > excerpt.end_line:
        return False
    actual = "\n".join(lines[excerpt.start_line - 1 : excerpt.end_line])
    return actual == excerpt.content
