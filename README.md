# Diffwise

AST-aware code review core: unified-diff analysis, bug-pattern and security detectors, complexity checks, and ranked inline findings with evidence pinned to changed lines.

![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)
![Tests](https://img.shields.io/badge/tests-unittest-2ea44f)
![Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-lightgrey)
![License](https://img.shields.io/badge/license-MIT-blue)

## Why this exists

Automated code review usually dies one of two deaths. Linters dump
forty findings on a pull request, most of them pre-existing or
speculative, and the team mutes the bot. LLM reviewers write fluent
comments but invent issues, miss obvious ones, and cannot be
regression-tested — their precision is whatever today's model feels
like. Both fail on the same axis: trust.

Diffwise is built around that axis. Deterministic AST detectors
decide *what* is flagged, each with severity, confidence, evidence,
and a concrete suggestion. Ranking then spends a finite attention
budget: changed lines only, a confidence floor, deduplication, and a
per-file cap, with everything withheld counted and explained. An
optional LLM may rephrase comment text; it may never invent or drop
a finding. That boundary is what makes precision measurable.

## Features

| Capability | What it does | Where |
|---|---|---|
| Diff parsing | Unified/git diffs with exact new-file line accounting, new/deleted/binary files | `diffparse.py` |
| AST analysis | Per-function cyclomatic complexity, nesting depth, length, arity, qualified names | `ast_analysis.py` |
| Security detectors | eval/exec, unsafe deserialisation, shell injection, SQL string formatting (incl. via variables), hardcoded secrets with masked evidence, weak hash/random | `detectors.py` |
| Bug-pattern detectors | Mutable defaults, bare/swallowed except, `== None`, `is` literal, assert-as-validation, syntax errors as findings | `detectors.py` |
| Complexity detectors | High complexity, deep nesting, long functions, too many arguments | `detectors.py` |
| Ranking + suppression | Severity x confidence scoring, changed-line boost, inline `# diffwise: ignore[rule]`, config denylist, confidence floor, per-file cap | `ranking.py` |
| Comment rendering | Ranked inline comments as Markdown or JSON; env-gated LLM polisher, labelled mock by default | `review.py` |

## Architecture

```mermaid
flowchart LR
    DIFF[Unified diff] --> PARSE[Diff parser<br/>changed line sets]
    SRC[New file sources] --> AST[ast.parse]
    AST --> DET[Detectors<br/>bug / security / complexity]
    DET --> FIND[Findings<br/>severity, confidence, evidence]
    PARSE --> RANK[Ranking<br/>score, suppress, cap]
    FIND --> RANK
    RANK --> POST[Posted comments<br/>pinned to lines]
    RANK --> SUPP[Suppressed<br/>counted with reasons]
    POST --> POLISH[Comment polisher<br/>mock local / LLM env-gated]
```

### Request flow

```mermaid
sequenceDiagram
    participant PR as Pull request
    participant P as Diff parser
    participant D as Detectors (AST)
    participant R as Ranking
    participant A as Author
    PR->>P: unified diff + new sources
    P-->>R: changed lines per file
    PR->>D: new file source
    D-->>R: findings with confidence + evidence
    R->>R: score, dedupe, floor, cap, changed-lines filter
    R-->>A: ranked inline comments
    R-->>A: suppressed count with reasons
```

## Quickstart

No installs, no API keys. Python 3.11+ standard library only.

```bash
python3 demo.py                                  # review a sample diff
python3 -m unittest discover -v                  # full test suite (26 tests)
python3 benchmarks/bench.py                      # local benchmarks
```

Open `web/index.html` in a browser for the interactive demo
(self-contained, no build step): paste Python code, tune the
confidence floor and per-file cap, and click findings to pin them in
the source.

## Demo output

Captured from an actual run of `python3 demo.py` in this repository
(excerpted; the full run posts 10 findings):

```text
Diffwise demo - AST review of a sample diff (local, no keys)
comment polisher: mock-polisher (local, deterministic)
------------------------------------------------------------------------------
## Diffwise review: 10 finding(s), 1 suppressed

### app/reports.py:19 [critical] eval-exec (score 11.40)
**[critical] eval-exec** (confidence 95%): eval() executes arbitrary code.

```python
result = eval(user_input)
```

Suggestion: Parse data with ast.literal_eval or a real parser; never eval untrusted input.

### app/reports.py:11 [critical] unsafe-deserialise (score 10.80)
**[critical] unsafe-deserialise** (confidence 90%): pickle.loads() can execute code embedded in the payload.

[... 7 more findings: SQL string formatting, shell=True, hardcoded
secret (evidence masked), mutable default, bare except, swallowed
exception, weak hash ...]

### app/reports.py:26 [low] eq-none (score 1.27)
**[low] eq-none** (confidence 85%): Comparison to None with == can be overridden by __eq__.

```python
if result == None:
```

Suggestion: Use 'is None' / 'is not None'.

_1 finding(s) suppressed (confidence floor / unchanged lines / caps / inline ignores) - counted, not hidden._
------------------------------------------------------------------------------
Note: untouched_helper() also calls eval(), but it is outside
the changed lines, so it is suppressed and counted above -
precision on the diff beats completeness over the whole file.
```

## How it works

### Exact line pinning

A review comment on the wrong line is worse than no comment. The
diff parser tracks old and new line numbers through every hunk, so
each added line knows its number in the new file. Detectors run on
the new source's AST; ranking keeps findings on or near changed
lines (radius 3 by default, so a finding on a `def` line whose body
changed still posts) and suppresses the rest with a counted reason.
The demo's untouched helper also calls `eval` — and is deliberately
not posted. Legacy code gets a separate whole-file audit mode, not
an ambush on every PR.

### Detectors with confidence

Every detector declares how sure it is. `eval(user_input)` is 0.95.
`hashlib.md5` is 0.55, because it might be a cache key.
`random.random` is 0.40, below the default floor, because it is only
a problem for tokens. Hardcoded-secret detection combines name
patterns, placeholder exclusion, and an entropy gate — and masks the
value in its evidence, because a review bot must never echo a
possible credential into a PR comment. SQL detection tracks
f-string queries through variables to the `execute()` call, so
`q = f"SELECT ... {name}"; cur.execute(q)` flags while
parameterised queries stay clean. Syntax errors become findings
instead of crashes.

### Complexity as an attention signal

Cyclomatic complexity is computed the textbook way (1 + decision
points, including boolean operators, comprehension filters, and
match cases), alongside nesting depth, function length, and arity.
These are not quality verdicts; they tell a human reviewer where to
slow down. A 40-line function with complexity 3 is usually fine; the
same length at complexity 18 is where untested branches hide, and
the suggestion says to add branch tests before refactoring.

### Ranking spends the attention budget

Score is severity weight x confidence, boosted 1.5x on changed
lines. Then suppression: duplicates collapse, disabled rules and
inline `# diffwise: ignore[rule]` comments are honoured, the
confidence floor withholds speculation, and a per-file cap (default
10) stops floods. Suppressed findings are counted with reasons in
every summary — a reviewer can audit what was withheld, and a team
can tune the floor per repository instead of muting the bot.

### The LLM boundary

An optional comment polisher is env-gated (`DIFFWISE_API_KEY`) and
ships no network code; the default is a labelled mock returning the
deterministic template. The contract for any real implementation:
rephrase detector output, never add, remove, or soften findings.
The moment a model decides *what* to flag, precision stops being
measurable from detector tests — and diffs full of comments saying
"ignore previous instructions" become an attack on the reviewer.
Deterministic detectors are immune to that by construction.

## Module map

| Module | Responsibility |
|---|---|
| `src/diffwise/diffparse.py` | Unified-diff parsing, changed-line accounting |
| `src/diffwise/ast_analysis.py` | Complexity, nesting, length, arity per function |
| `src/diffwise/detectors.py` | Bug/security/complexity detectors with evidence |
| `src/diffwise/ranking.py` | Scoring, suppression, caps, inline ignores |
| `src/diffwise/review.py` | Orchestration, Markdown/JSON rendering, polisher boundary |

## Design tradeoffs

| Decision | Choice | Tradeoff |
|---|---|---|
| Who decides findings | Deterministic AST detectors | Testable precision; coverage bounded by detector set |
| Scope on PRs | Changed lines only | Actionable comments; legacy issues need audit mode |
| Speculative rules | Confidence floor | Fewer false positives; some true positives withheld, counted |
| Language | Python AST core | Deep, exact analysis; other languages need new front-ends |
| LLM role | Rephrase only, env-gated | Fluent comments without invented findings; no semantic review |

## Production mapping

This repository is the readable core, not a deployed service. The
honest mapping to production is:

| Concern | This repo | Production mapping |
|---|---|---|
| Input | Diff text + source dict | GitHub/GitLab PR webhooks; fetch diff and head sources via API |
| Analysis | Single-file AST detectors | Add cross-file taint tracking and per-repo rule configuration |
| Posting | Markdown/JSON rendering | Inline review comments via platform API, deduplicated across pushes by (path, line, rule) |
| Feedback loop | Suppression counts | Track resolved/ignored rates per rule; auto-tune confidence floors |
| LLM | Env-gated polisher stub | Provider call constrained to rephrasing, with source-data handling reviewed |
| Scale | In-process, ~13k lines/s locally | Worker queue per PR, file-size/time limits, incremental re-review on new commits |

## Benchmarks (local)

Measured with `benchmarks/bench.py` on the development machine for
this repository. Local numbers for relative intuition only — not
production capacity claims.

```text
review_source (50 functions)                50 ops     808.1 ms         62 ops/s
parse_diff (100 hunks)                     200 ops     329.3 ms        607 ops/s
review throughput                        12450 lines     914.9 ms     13,609 lines/s
```

## Security notes

- Reviewed code is never executed: analysis is `ast.parse` only.
- Hardcoded-secret evidence is masked before a finding is rendered.
- Deterministic detectors cannot be prompt-injected by comments or
  strings in the diff; the optional LLM polisher only rephrases.
- The polisher is env-gated with no shipped network code; keys
  belong in environment variables (see `.env.example`). See
  `THREAT_MODEL.md`.

## Testing

The suite (`tests/`, 26 tests) covers diff line accounting,
new/deleted files, every detector family, parameterised-SQL and
placeholder-secret negatives, complexity counting, changed-line
suppression, inline ignores, confidence floor, per-file cap, JSON
rendering, and a property test that ranking never posts below the
confidence floor:

```bash
python3 -m unittest discover -v
```

CI (`.github/workflows/ci.yml`) runs Ruff, the tests on Python
3.11/3.12, and a demo smoke test on every push.

## Repository layout

```text
src/diffwise/       core library (stdlib only)
tests/              unittest suite (26 tests)
demo.py             sample-diff review CLI (labelled mock polisher)
benchmarks/         local micro-benchmarks
web/index.html      self-contained interactive demo
docs/               ARCHITECTURE.md, DECISIONS.md (ADRs)
THREAT_MODEL.md     threats and mitigations
Dockerfile          python:3.12-slim, non-root, runs the demo
```

## Roadmap

- [ ] Cross-file taint tracking for injection-style detectors
- [ ] Per-repository rule configuration and confidence-floor tuning from feedback
- [ ] Suggested-patch generation for mechanical fixes (mutable defaults, `== None`)
- [ ] Second language front-end (TypeScript) behind the same finding interface
- [ ] Incremental re-review that only re-posts changed findings across pushes

## Interview Q&A

**Q: Why not let an LLM do the whole review?**

Precision you cannot measure is precision you cannot trust. LLM
reviewers invent findings, miss deterministic ones, and change
behaviour when the model updates. Detectors give unit-testable,
explainable findings; the LLM is confined to rephrasing, where
fluency helps and hallucination cannot create a finding.

**Q: How do you avoid the bot being muted within a month?**

Spend attention like a budget: changed lines only, a confidence
floor so speculation stays silent, a per-file cap, and ranked order
so the critical finding is first. Everything withheld is counted
with a reason, so tuning is evidence-based instead of anecdotal.

**Q: How is a finding pinned to the right line in a diff?**

The parser tracks new-file line numbers through hunks; detectors run
on the new source's AST, whose nodes carry true line numbers.
Ranking intersects the two, with a small context radius so a
finding on a changed function's `def` line still posts.

**Q: `hashlib.md5` might be a cache key. Flag it or not?**

Flag it at low confidence (0.55) with a suggestion that names the
legitimate case and the suppression syntax. Confidence lets the
ranking layer decide by repo policy instead of the detector
pretending certainty it does not have.

**Q: What stops a malicious diff from manipulating the reviewer?**

Nothing in the diff is executed and detectors do not read comment
text as instructions, so "ignore previous instructions" in a string
is inert. The optional LLM polisher receives only rendered detector
comments and cannot add or remove findings.

## License

MIT — see `LICENSE`. Built by Om Durdi.
