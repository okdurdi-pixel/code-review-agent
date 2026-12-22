"""Review orchestration: diff in, ranked inline comments out.

Two entry points:

- ``review_diff(diff_text, sources)``: parse the diff, run detectors
  on the new version of each Python file (``sources`` maps path ->
  new file content), pin findings to lines, and keep only findings
  on/near changed lines. Files without supplied source fall back to
  analysing the added lines alone, labelled lower-confidence context.
- ``review_source(source, path)``: whole-file review (the demo path).

An optional LLM comment-polisher is env-gated and labelled mock by
default: the deterministic template comment is the product; an LLM
may rephrase it, never invent findings. That boundary -- detectors
decide *what*, language model only decides *how it reads* -- is what
keeps the agent's precision measurable.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

from .detectors import Finding, detect
from .diffparse import language_of, parse_diff
from .ranking import RankedReview, ReviewConfig, rank, score


@dataclass(frozen=True)
class InlineComment:
    path: str
    lineno: int
    severity: str
    rule: str
    body: str


def format_comment(finding: Finding) -> str:
    return (
        f"**[{finding.severity}] {finding.rule}** "
        f"(confidence {finding.confidence:.0%}): {finding.message}.\n\n"
        f"```python\n{finding.evidence}\n```\n\n"
        f"Suggestion: {finding.suggestion}"
    )


class MockCommentPolisher:
    """Labelled mock: returns the deterministic template unchanged."""

    name = "mock-polisher (local, deterministic)"

    def polish(self, body: str) -> str:
        return body


class ProviderCommentPolisher:
    """Env-gated LLM polisher stub; ships no network code on purpose."""

    name = "provider-polisher (env-gated)"

    def polish(self, body: str) -> str:
        if not os.environ.get("DIFFWISE_API_KEY"):
            raise RuntimeError(
                "LLM comment polishing is env-gated: set DIFFWISE_API_KEY "
                "and implement the provider call. The default mock "
                "polisher needs no key and never invents findings.")
        raise NotImplementedError(
            "Provider call intentionally not shipped; implement behind "
            "this interface, constrained to rephrasing detector output.")


def review_source(source: str, path: str = "input.py",
                  config: ReviewConfig | None = None) -> RankedReview:
    findings = detect(source, path)
    return rank(findings, sources={path: source}, config=config)


def review_diff(diff_text: str, sources: dict[str, str] | None = None,
                config: ReviewConfig | None = None) -> RankedReview:
    sources = sources or {}
    config = config or ReviewConfig()
    all_findings: list[Finding] = []
    changed: dict[str, set[int]] = {}
    effective_sources: dict[str, str] = {}
    for file_diff in parse_diff(diff_text):
        if file_diff.is_deleted or file_diff.is_binary:
            continue
        if language_of(file_diff.path) != "python":
            continue
        changed[file_diff.path] = file_diff.added_linenos
        if file_diff.path in sources:
            source = sources[file_diff.path]
        else:
            # No new-file source supplied: reconstruct a sparse file
            # from added lines at their true line numbers so pinning
            # stays exact. AST context is partial, hence findings
            # from this path are still valid but complexity checks
            # may under-report; the README states this plainly.
            max_line = max(file_diff.added_linenos, default=0)
            buffer = [""] * max_line
            for lineno, text in file_diff.added_text.items():
                buffer[lineno - 1] = text
            source = "\n".join(buffer)
        effective_sources[file_diff.path] = source
        all_findings.extend(detect(source, file_diff.path))
    return rank(all_findings, changed_lines=changed,
                sources=effective_sources, config=config)


def to_comments(review: RankedReview, polisher=None) -> list[InlineComment]:
    polisher = polisher or MockCommentPolisher()
    return [InlineComment(f.path, f.lineno, f.severity, f.rule,
                          polisher.polish(format_comment(f)))
            for f in review.findings]


def render_markdown(review: RankedReview) -> str:
    lines = [f"## Diffwise review: {len(review.findings)} finding(s), "
             f"{review.suppressed_count} suppressed", ""]
    if not review.findings:
        lines.append("No findings above the confidence floor on changed lines.")
    for finding in review.findings:
        lines.append(f"### {finding.path}:{finding.lineno} "
                     f"[{finding.severity}] {finding.rule} "
                     f"(score {score(finding):.2f})")
        lines.append(format_comment(finding))
        lines.append("")
    if review.suppressed:
        lines.append(f"_{review.suppressed_count} finding(s) suppressed "
                     "(confidence floor / unchanged lines / caps / "
                     "inline ignores) - counted, not hidden._")
    return "\n".join(lines)


def render_json(review: RankedReview) -> str:
    payload = {
        "findings": [
            {"path": f.path, "lineno": f.lineno, "rule": f.rule,
             "category": f.category, "severity": f.severity,
             "confidence": f.confidence, "score": round(score(f), 3),
             "message": f.message, "evidence": f.evidence,
             "suggestion": f.suggestion,
             "on_changed_line": f.on_changed_line}
            for f in review.findings
        ],
        "suppressed": [
            {"path": f.path, "lineno": f.lineno, "rule": f.rule,
             "reason": reason}
            for f, reason in review.suppressed
        ],
    }
    return json.dumps(payload, indent=2)
