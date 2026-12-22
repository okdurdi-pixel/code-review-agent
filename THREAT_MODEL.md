# Threat model

Scope: Diffwise as a reviewer of untrusted code changes, and the
code it reviews.

## Assets

- Integrity of the review: findings must reflect the actual diff.
- Confidentiality of source code sent to any optional LLM polisher.
- Secrets that appear in diffs (the bot must not amplify them).
- Reviewer attention: a noisy bot is a denial-of-service on humans.

## Threats

| Threat | Vector | Mitigation in this core |
|---|---|---|
| Secret amplification | Hardcoded-secret comment quotes the value | Evidence masking in the detector (ADR-5) |
| Prompt injection via code | Comments/strings in the diff instruct an LLM reviewer to approve or stay silent | Detectors are deterministic and ignore comment text; the optional polisher only rephrases detector output and cannot add/remove findings |
| Review flooding | Huge diff or many low-confidence findings | Confidence floor, per-file cap, changed-lines-only; suppressed counted |
| Evasion by formatting | Obfuscated calls (`getattr`, aliases, dynamic import) | AST checks catch direct forms; aliasing is a documented limit — defence in depth with SAST/CI, not this core alone |
| False-positive fatigue | Speculative rules firing on safe code | Per-detector confidence, placeholder/entropy gates on secret detection, inline suppression |
| Source exfiltration | Wiring the polisher to a third-party API | Env-gated, no network code shipped; default mock is local. Any provider wiring must be reviewed for data handling |
| Pathological input | Deeply nested AST, giant files, binary diffs | Binary/deleted files skipped; syntax errors become findings; complexity walk is linear in AST size. Production deployments should add file-size and time limits |

## Trust boundaries

The diff and source are untrusted input. Nothing in them is executed:
analysis is `ast.parse` only, never import or eval of reviewed code.
Detector regexes run on single lines or bounded patterns. The only
outbound boundary is the optional polisher, which is off by default
and receives rendered comments, not raw repositories.

## Out of scope

Cross-file taint analysis, dependency vulnerability scanning, and
licence compliance. Diffwise complements those tools; it does not
replace them.
