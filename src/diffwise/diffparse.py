"""Unified-diff parser: hunks, added lines, and new-file line numbers.

A review agent that comments on the wrong line is worse than no
agent. This parser's one job is exact line accounting: for every
added line in a unified diff it records the line number that line
will have in the *new* version of the file, so findings from AST
analysis of the new source can be pinned to lines the author actually
changed (and filtered to those lines, which is the single biggest
precision lever in automated review).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_HUNK_RE = re.compile(
    r"^@@ -(?P<old_start>\d+)(?:,(?P<old_len>\d+))? "
    r"\+(?P<new_start>\d+)(?:,(?P<new_len>\d+))? @@(?P<context>.*)$"
)


@dataclass(frozen=True)
class DiffLine:
    kind: str  # "add" | "del" | "context"
    text: str
    old_lineno: int | None
    new_lineno: int | None


@dataclass
class Hunk:
    old_start: int
    new_start: int
    context: str = ""
    lines: list[DiffLine] = field(default_factory=list)

    @property
    def added_linenos(self) -> set[int]:
        return {ln.new_lineno for ln in self.lines
                if ln.kind == "add" and ln.new_lineno is not None}


@dataclass
class FileDiff:
    old_path: str
    new_path: str
    hunks: list[Hunk] = field(default_factory=list)
    is_new_file: bool = False
    is_deleted: bool = False
    is_binary: bool = False

    @property
    def path(self) -> str:
        return self.new_path if not self.is_deleted else self.old_path

    @property
    def added_linenos(self) -> set[int]:
        out: set[int] = set()
        for hunk in self.hunks:
            out |= hunk.added_linenos
        return out

    @property
    def added_text(self) -> dict[int, str]:
        return {ln.new_lineno: ln.text for hunk in self.hunks
                for ln in hunk.lines
                if ln.kind == "add" and ln.new_lineno is not None}

    @property
    def additions(self) -> int:
        return sum(1 for h in self.hunks for ln in h.lines if ln.kind == "add")

    @property
    def deletions(self) -> int:
        return sum(1 for h in self.hunks for ln in h.lines if ln.kind == "del")


def _strip_prefix(path: str) -> str:
    path = path.strip().strip('"')
    for prefix in ("a/", "b/"):
        if path.startswith(prefix):
            return path[len(prefix):]
    return path


def parse_diff(text: str) -> list[FileDiff]:
    """Parse a unified diff (git-style or plain ``diff -u``)."""
    files: list[FileDiff] = []
    current: FileDiff | None = None
    hunk: Hunk | None = None
    old_lineno = new_lineno = 0

    for raw in text.splitlines():
        if raw.startswith("diff --git "):
            parts = raw.split()
            old = _strip_prefix(parts[2]) if len(parts) > 2 else ""
            new = _strip_prefix(parts[3]) if len(parts) > 3 else old
            current = FileDiff(old_path=old, new_path=new)
            files.append(current)
            hunk = None
            continue
        if raw.startswith("Binary files ") or raw.startswith("GIT binary patch"):
            if current is not None:
                current.is_binary = True
            continue
        if raw.startswith("--- "):
            path = raw[4:].strip()
            if current is None or (current.hunks and hunk is None):
                current = FileDiff(old_path="", new_path="")
                files.append(current)
            if path == "/dev/null":
                current.is_new_file = True
                current.old_path = "/dev/null"
            else:
                current.old_path = _strip_prefix(path)
            continue
        if raw.startswith("+++ "):
            path = raw[4:].strip()
            if current is None:
                current = FileDiff(old_path="", new_path="")
                files.append(current)
            if path == "/dev/null":
                current.is_deleted = True
                current.new_path = "/dev/null"
            else:
                current.new_path = _strip_prefix(path)
            continue
        match = _HUNK_RE.match(raw)
        if match:
            if current is None:
                current = FileDiff(old_path="", new_path="")
                files.append(current)
            hunk = Hunk(old_start=int(match.group("old_start")),
                        new_start=int(match.group("new_start")),
                        context=match.group("context").strip())
            current.hunks.append(hunk)
            old_lineno = hunk.old_start
            new_lineno = hunk.new_start
            continue
        if hunk is None or current is None:
            continue
        if raw.startswith("\\"):  # "\ No newline at end of file"
            continue
        if raw.startswith("+"):
            hunk.lines.append(DiffLine("add", raw[1:], None, new_lineno))
            new_lineno += 1
        elif raw.startswith("-"):
            hunk.lines.append(DiffLine("del", raw[1:], old_lineno, None))
            old_lineno += 1
        elif raw.startswith(" ") or raw == "":
            body = raw[1:] if raw.startswith(" ") else ""
            hunk.lines.append(DiffLine("context", body, old_lineno, new_lineno))
            old_lineno += 1
            new_lineno += 1
        # Anything else (index lines, mode changes) is metadata; ignore.
    return [f for f in files if f.hunks or f.is_binary or f.is_deleted]


def language_of(path: str) -> str:
    if path.endswith(".py"):
        return "python"
    if path.endswith((".js", ".jsx", ".ts", ".tsx")):
        return "javascript"
    if path.endswith((".md", ".rst", ".txt")):
        return "docs"
    return "other"
