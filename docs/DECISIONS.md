# Architecture decision records

## ADR-1: Deterministic detectors decide, LLM only rephrases

**Context.** LLM-only review agents are fluent but their precision
is hard to measure, reproduce, or regression-test; they also invent
findings and miss obvious ones nondeterministically.

**Decision.** AST detectors produce findings with severity,
confidence, evidence, and suggestion. An optional env-gated LLM
polisher may rephrase comment text and nothing else. The default
polisher is a labelled mock that returns the template unchanged.

**Consequences.** Every finding is unit-testable and explainable.
Coverage is bounded by the detector set; novel bug classes need new
detectors, not a bigger prompt.

## ADR-2: Changed-lines-only by default

**Context.** Reviewing whole files on every PR re-litigates legacy
code, floods authors, and gets the bot muted — the standard death of
automated review.

**Decision.** In diff mode, findings post only on or near changed
lines (radius 3). Everything else is suppressed and counted with a
reason.

**Consequences.** Comments are actionable by the PR author. Legacy
issues need a separate whole-file audit mode (`review_source`),
which exists but is not the PR default.

## ADR-3: Confidence floor and per-file cap

**Context.** Detectors vary in certainty; posting everything above
zero confidence trains reviewers to ignore the bot.

**Decision.** Findings carry confidence; ranking applies a floor
(default 0.50), deduplication, and a per-file cap (default 10),
sorting by severity weight x confidence with a changed-line boost.

**Consequences.** The top comments are the ones worth attention.
Some true positives below the floor are withheld — visible in the
suppressed count, tunable per repo.

## ADR-4: Inline suppression with rule names

**Context.** Some findings are wrong in context (md5 for a cache
key). Without an escape hatch, teams disable the whole bot.

**Decision.** `# diffwise: ignore[rule]` on the finding's line
suppresses that rule there; bare `ignore` suppresses all. Config can
disable rules globally.

**Consequences.** Suppressions are explicit, greppable, and counted.
They can also hide real issues, which is why they are reported in
every review summary rather than vanishing.

## ADR-5: Mask secret evidence

**Context.** A hardcoded-secret finding that quotes the secret in a
PR comment spreads the very credential it flags.

**Decision.** Evidence for `hardcoded-secret` findings masks the
assigned value before the finding leaves the detector.

**Consequences.** Comments are safe to post anywhere. The author
still sees file, line, and variable name — enough to act.
