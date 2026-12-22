"""Ranking, deduplication, and precision-oriented suppression.

The hard problem in automated review is not finding issues, it is
*not* posting the other forty. Three mechanisms spend a finite
attention budget:

1. Score = severity x confidence, boosted on changed lines, so a
   probable critical on the diff outranks a speculative nit elsewhere.
2. Suppression: inline ``# diffwise: ignore[rule]`` comments, a
   config rule denylist, a minimum-confidence floor, and a per-file
   cap. Suppressed findings are counted and reported, never silently
   dropped -- a reviewer should be able to audit what was withheld.
3. Deduplication: the same rule on the same line (or repeated
   identical findings) collapses to one comment.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from .detectors import SEVERITY_WEIGHT, Finding

_IGNORE_RE = re.compile(r"#\s*diffwise:\s*ignore(?:\[([^\]]+)\])?")


@dataclass
class ReviewConfig:
    min_confidence: float = 0.5
    max_per_file: int = 10
    changed_lines_only: bool = True
    disabled_rules: frozenset[str] = frozenset()
    # Lines within this distance of a changed line still count as
    # "in the change" (a finding on the def line of a changed body).
    context_radius: int = 3


@dataclass
class RankedReview:
    findings: list[Finding] = field(default_factory=list)  # posted, ranked
    suppressed: list[tuple[Finding, str]] = field(default_factory=list)

    @property
    def suppressed_count(self) -> int:
        return len(self.suppressed)

    def by_severity(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for finding in self.findings:
            counts[finding.severity] = counts.get(finding.severity, 0) + 1
        return counts


def score(finding: Finding) -> float:
    base = SEVERITY_WEIGHT[finding.severity] * finding.confidence
    return base * (1.5 if finding.on_changed_line else 1.0)


def inline_suppressions(source: str) -> dict[int, set[str] | None]:
    """Map line number -> suppressed rules (None = all rules)."""
    out: dict[int, set[str] | None] = {}
    for lineno, line in enumerate(source.splitlines(), start=1):
        match = _IGNORE_RE.search(line)
        if match:
            rules = match.group(1)
            out[lineno] = ({r.strip() for r in rules.split(",")}
                           if rules else None)
    return out


def _near_changed(lineno: int, changed: set[int], radius: int) -> bool:
    return any(abs(lineno - c) <= radius for c in changed)


def rank(findings: list[Finding],
         changed_lines: dict[str, set[int]] | None = None,
         sources: dict[str, str] | None = None,
         config: ReviewConfig | None = None) -> RankedReview:
    config = config or ReviewConfig()
    changed_lines = changed_lines or {}
    sources = sources or {}
    suppressions = {path: inline_suppressions(src)
                    for path, src in sources.items()}

    annotated: list[Finding] = []
    for finding in findings:
        changed = changed_lines.get(finding.path)
        if changed is None:
            on_changed = True  # whole-file review: everything is "changed"
        else:
            on_changed = _near_changed(finding.lineno, changed,
                                       config.context_radius)
        annotated.append(replace(finding, on_changed_line=on_changed))

    kept: list[Finding] = []
    suppressed: list[tuple[Finding, str]] = []
    seen: set[tuple[str, str, int]] = set()
    for finding in annotated:
        key = (finding.path, finding.rule, finding.lineno)
        if key in seen:
            suppressed.append((finding, "duplicate"))
            continue
        seen.add(key)
        if finding.rule in config.disabled_rules:
            suppressed.append((finding, "rule disabled in config"))
            continue
        rules = suppressions.get(finding.path, {}).get(finding.lineno, set())
        if rules is None or finding.rule in rules:
            suppressed.append((finding, "inline ignore comment"))
            continue
        if finding.confidence < config.min_confidence:
            suppressed.append((finding,
                               f"confidence {finding.confidence:.2f} below "
                               f"floor {config.min_confidence:.2f}"))
            continue
        if (config.changed_lines_only and finding.path in changed_lines
                and not finding.on_changed_line):
            suppressed.append((finding, "outside changed lines"))
            continue
        kept.append(finding)

    kept.sort(key=lambda f: (-score(f), f.path, f.lineno))
    capped: list[Finding] = []
    per_file: dict[str, int] = {}
    for finding in kept:
        count = per_file.get(finding.path, 0)
        if count >= config.max_per_file:
            suppressed.append((finding,
                               f"per-file cap ({config.max_per_file}) reached"))
            continue
        per_file[finding.path] = count + 1
        capped.append(finding)
    return RankedReview(findings=capped, suppressed=suppressed)
