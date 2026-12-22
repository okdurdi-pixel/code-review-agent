# Diffwise architecture

Diffwise is a precision-first review core: deterministic AST
detectors decide *what* is flagged, ranking decides *what posts*,
and an optional LLM may only rephrase the result. That separation is
what makes the agent's precision measurable and its comments
auditable.

## Components

| Module | Responsibility |
|---|---|
| `diffparse.py` | Unified-diff parsing with exact new-file line accounting |
| `ast_analysis.py` | Per-function cyclomatic complexity, nesting, length, arity |
| `detectors.py` | Bug-pattern, security, and complexity detectors emitting findings with evidence + confidence |
| `ranking.py` | Scoring, deduplication, inline/config suppression, confidence floor, per-file cap |
| `review.py` | Orchestration: diff/source in, ranked inline comments (Markdown/JSON) out |

## Data flow

```text
unified diff ──> parse_diff ──> changed line sets per file
                                      │
new file sources ──> ast.parse ──> detectors ──> findings
                                      │              │
                                      └──── ranking ─┘
                                     (score, suppress, cap)
                                              ▼
                              inline comments pinned to lines
```

## Key design choices

**Line pinning is exact.** The diff parser tracks old/new line
numbers through hunks; findings from AST analysis of the new source
are kept only on or near changed lines (configurable radius, default
3, so a finding on a `def` line whose body changed still posts).

**Confidence is a budget.** Each detector declares how sure it is:
`eval()` at 0.95, `hashlib.md5` at 0.55 (it might be a cache key),
`random` at 0.40. The default floor (0.50) withholds speculative
findings; suppressed findings are counted with reasons, never
silently dropped.

**Evidence, masked.** Every finding carries the exact source line —
except hardcoded-secret findings, whose evidence masks the value.
A review bot must never echo a possible secret into a comment.

**Syntax errors are findings.** Unparseable code returns a
high-severity finding instead of crashing the review.

**No-source fallback.** If only a diff is supplied, added lines are
reconstructed at their true line numbers and analysed; pinning stays
exact, but complexity checks may under-report without full context.
Supplying new-file sources is the supported path.

## Wiring an LLM polisher

`ProviderCommentPolisher` is env-gated (`DIFFWISE_API_KEY`) and ships
no network code. The contract for any implementation: input is a
detector-rendered comment, output is a rephrasing. It must not add,
remove, or soften findings — the moment a model decides *what* to
flag, precision stops being measurable from detector tests.

## Limits

Python only in this core; other languages need their own AST
front-ends behind the same finding/ranking interface. Detectors are
intra-file: no cross-file taint tracking, so `eval` of a value
sanitised three modules away still flags (and can be suppressed
inline with a reason). Complexity thresholds are review-attention
signals, not quality verdicts.
