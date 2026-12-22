"""Bug-pattern, security, and complexity detectors over a Python AST.

Every detector emits a :class:`Finding` with evidence (the exact
source line), a confidence, and a concrete suggestion. Confidence is
what separates a review agent from a linter dump: ``eval(user_input)``
is a near-certain problem, ``hashlib.md5`` might be a cache key.
Ranking and suppression (see ``ranking.py``) spend that confidence
budget so the top comments are the ones worth a human's attention.

Detectors are AST-based, not regex-over-text, except hardcoded-secret
detection which is inherently textual (and therefore lower
confidence, with an entropy/length gate to cut false positives).
"""
from __future__ import annotations

import ast
import math
import re
from collections import Counter
from dataclasses import dataclass

from .ast_analysis import analyse_functions

SEVERITIES = ("info", "low", "medium", "high", "critical")
SEVERITY_WEIGHT = {"info": 0.5, "low": 1.0, "medium": 2.0, "high": 4.0,
                   "critical": 8.0}


@dataclass(frozen=True)
class Finding:
    rule: str
    category: str  # bug | security | complexity | style
    severity: str
    confidence: float  # 0..1
    path: str
    lineno: int
    message: str
    evidence: str
    suggestion: str
    on_changed_line: bool = True

    def __post_init__(self) -> None:
        if self.severity not in SEVERITY_WEIGHT:
            raise ValueError(f"bad severity {self.severity!r}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be 0..1")


def _call_name(node: ast.Call) -> str:
    func = node.func
    parts: list[str] = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if isinstance(func, ast.Name):
        parts.append(func.id)
    return ".".join(reversed(parts))


def _is_const(node: ast.AST, value: object) -> bool:
    return isinstance(node, ast.Constant) and node.value is value


_SECRET_NAME = re.compile(
    r"(password|passwd|secret|api[_-]?key|token|private[_-]?key)", re.IGNORECASE)
_PLACEHOLDERS = ("example", "placeholder", "changeme", "your-", "xxx", "test",
                 "fake", "dummy", "<", "${", "os.environ", "getenv")


def _shannon_entropy(text: str) -> float:
    if not text:
        return 0.0
    counts = Counter(text)
    return -sum((c / len(text)) * math.log2(c / len(text))
                for c in counts.values())


class Detector:
    """Stateful walk collecting findings for one file."""

    def __init__(self, source: str, path: str) -> None:
        self.source = source
        self.lines = source.splitlines()
        self.path = path
        self.findings: list[Finding] = []
        # Names assigned a string-built SQL query, for execute(name).
        self._sql_string_vars: set[str] = set()

    def add(self, rule, category, severity, confidence, lineno, message,
            suggestion) -> None:
        evidence = (self.lines[lineno - 1].strip()
                    if 1 <= lineno <= len(self.lines) else "")
        if rule == "hardcoded-secret":
            # Never echo a possible secret back into a review comment.
            evidence = re.sub(r"(['\"]).*?\1", r"\1***\1", evidence)
        self.findings.append(Finding(
            rule=rule, category=category, severity=severity,
            confidence=confidence, path=self.path, lineno=lineno,
            message=message, evidence=evidence[:160], suggestion=suggestion))

    # -- individual checks -------------------------------------------------
    def check_call(self, node: ast.Call) -> None:
        name = _call_name(node)
        line = node.lineno
        if name in ("eval", "exec"):
            self.add("eval-exec", "security", "critical", 0.95, line,
                     f"{name}() executes arbitrary code",
                     "Parse data with ast.literal_eval or a real parser; "
                     "never eval untrusted input.")
        elif name in ("pickle.loads", "pickle.load", "marshal.loads"):
            self.add("unsafe-deserialise", "security", "critical", 0.9, line,
                     f"{name}() can execute code embedded in the payload",
                     "Use a data-only format (JSON) or sign payloads before "
                     "unpickling.")
        elif name in ("os.system", "os.popen"):
            self.add("shell-command", "security", "high", 0.85, line,
                     f"{name}() runs a shell command string",
                     "Use subprocess with an argument list and shell=False.")
        elif name.startswith("subprocess.") and any(
                kw.arg == "shell" and _is_const(kw.value, True)
                for kw in node.keywords):
            self.add("shell-true", "security", "high", 0.9, line,
                     "subprocess with shell=True invites command injection",
                     "Pass an argument list with shell=False; quote any "
                     "unavoidable shell fragments with shlex.quote.")
        elif name in ("yaml.load",) and not any(
                kw.arg == "Loader" for kw in node.keywords):
            self.add("yaml-unsafe-load", "security", "high", 0.85, line,
                     "yaml.load without a SafeLoader can construct objects",
                     "Use yaml.safe_load.")
        elif name in ("hashlib.md5", "hashlib.sha1"):
            self.add("weak-hash", "security", "medium", 0.55, line,
                     f"{name} is broken for security purposes",
                     "Use SHA-256+ for integrity, and a password KDF "
                     "(argon2/bcrypt/scrypt) for passwords. Fine for "
                     "non-security cache keys - suppress if so.")
        elif name in ("random.random", "random.randint", "random.choice",
                      "random.getrandbits"):
            self.add("weak-random", "security", "low", 0.4, line,
                     "random module is predictable if used for tokens/ids",
                     "Use secrets module for anything security-relevant.")
        # SQL built by string formatting (inline or via a variable).
        if name.split(".")[-1] in ("execute", "executemany") and node.args:
            arg = node.args[0]
            if isinstance(arg, (ast.JoinedStr, ast.BinOp)) or (
                    isinstance(arg, ast.Call)
                    and isinstance(arg.func, ast.Attribute)
                    and arg.func.attr == "format") or (
                    isinstance(arg, ast.Name)
                    and arg.id in self._sql_string_vars):
                self.add("sql-string-format", "security", "critical", 0.9,
                         line,
                         "SQL query built by string formatting (injection)",
                         "Use parameterised queries with placeholders.")

    def check_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        defaults = list(node.args.defaults) + [
            d for d in node.args.kw_defaults if d is not None]
        for default in defaults:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self.add("mutable-default", "bug", "medium", 0.95,
                         default.lineno,
                         f"Mutable default argument in {node.name}() is "
                         "shared across calls",
                         "Default to None and create the object inside.")

    def check_except(self, node: ast.ExceptHandler) -> None:
        if node.type is None:
            self.add("bare-except", "bug", "medium", 0.9, node.lineno,
                     "Bare except catches KeyboardInterrupt/SystemExit too",
                     "Catch Exception, or the specific error you expect.")
        body = [n for n in node.body if not isinstance(n, ast.Expr)]
        if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
            self.add("swallowed-exception", "bug", "medium", 0.8, node.lineno,
                     "Exception is silently swallowed",
                     "Log it, re-raise, or handle it; silent pass hides bugs.")
        elif not body:
            pass

    def check_compare(self, node: ast.Compare) -> None:
        for op, comparator in zip(node.ops, node.comparators, strict=False):
            if isinstance(op, (ast.Eq, ast.NotEq)) and (
                    _is_const(comparator, None) or _is_const(node.left, None)):
                self.add("eq-none", "bug", "low", 0.85, node.lineno,
                         "Comparison to None with == can be overridden by "
                         "__eq__",
                         "Use 'is None' / 'is not None'.")
            if isinstance(op, (ast.Is, ast.IsNot)) and isinstance(
                    comparator, ast.Constant) and isinstance(
                    comparator.value, (int, str)) and comparator.value not in (0, 1, ""):
                self.add("is-literal", "bug", "medium", 0.9, node.lineno,
                         "Identity comparison with a literal is unreliable "
                         "(interning is an implementation detail)",
                         "Use == for value comparison.")

    def check_assign(self, node: ast.Assign) -> None:
        # Track `query = f"SELECT ... {x}"` for the execute() check.
        value = node.value
        looks_sql = isinstance(value, (ast.JoinedStr, ast.BinOp)) or (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Attribute)
            and value.func.attr == "format")
        if looks_sql:
            text = ast.dump(value).lower()
            if any(kw in text for kw in ("select", "insert", "update",
                                         "delete", "where")):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self._sql_string_vars.add(target.id)
        if not isinstance(node.value, ast.Constant) or not isinstance(
                node.value.value, str):
            return
        value = node.value.value
        for target in node.targets:
            name = target.id if isinstance(target, ast.Name) else (
                target.attr if isinstance(target, ast.Attribute) else "")
            if not _SECRET_NAME.search(name):
                continue
            lowered = value.lower()
            if len(value) < 8 or any(p in lowered for p in _PLACEHOLDERS):
                continue
            confidence = 0.85 if _shannon_entropy(value) > 3.0 else 0.6
            self.add("hardcoded-secret", "security", "high", confidence,
                     node.lineno,
                     f"Possible hardcoded secret assigned to {name!r}",
                     "Load secrets from the environment or a secret "
                     "manager; rotate this value if it was ever real.")

    def check_assert(self, node: ast.Assert) -> None:
        self.add("assert-in-code", "bug", "low", 0.5, node.lineno,
                 "assert is stripped under python -O; do not use it for "
                 "validation",
                 "Raise a real exception for input/state validation.")

    def run(self, tree: ast.Module) -> list[Finding]:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                self.check_call(node)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.check_function(node)
            elif isinstance(node, ast.ExceptHandler):
                self.check_except(node)
            elif isinstance(node, ast.Compare):
                self.check_compare(node)
            elif isinstance(node, ast.Assign):
                self.check_assign(node)
            elif isinstance(node, ast.Assert):
                self.check_assert(node)
        self._check_complexity(tree)
        return self.findings

    def _check_complexity(self, tree: ast.Module) -> None:
        for info in analyse_functions(tree):
            if info.complexity >= 15:
                self.add("high-complexity", "complexity", "medium", 0.9,
                         info.lineno,
                         f"{info.qualname}() cyclomatic complexity "
                         f"{info.complexity} (>= 15)",
                         "Extract branches into named helpers; add tests "
                         "per branch before refactoring.")
            elif info.complexity >= 10:
                self.add("high-complexity", "complexity", "low", 0.8,
                         info.lineno,
                         f"{info.qualname}() cyclomatic complexity "
                         f"{info.complexity} (>= 10)",
                         "Consider extracting helpers to keep reviewable.")
            if info.max_nesting >= 5:
                self.add("deep-nesting", "complexity", "medium", 0.85,
                         info.lineno,
                         f"{info.qualname}() nests {info.max_nesting} levels deep",
                         "Use guard clauses / early returns to flatten.")
            if info.length >= 80:
                self.add("long-function", "complexity", "low", 0.8,
                         info.lineno,
                         f"{info.qualname}() is {info.length} lines long",
                         "Split by responsibility; long functions hide "
                         "untested paths.")
            if info.arg_count >= 7:
                self.add("too-many-args", "complexity", "low", 0.75,
                         info.lineno,
                         f"{info.qualname}() takes {info.arg_count} arguments",
                         "Group related arguments into a dataclass/config.")


def detect(source: str, path: str = "<input>") -> list[Finding]:
    """Run all detectors; syntax errors become a finding, not a crash."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        lines = source.splitlines()
        evidence = (lines[exc.lineno - 1].strip()
                    if exc.lineno and exc.lineno <= len(lines) else "")
        return [Finding("syntax-error", "bug", "high", 1.0, path,
                        exc.lineno or 1, f"Syntax error: {exc.msg}",
                        evidence[:160], "Fix the syntax error first; "
                        "deeper review is impossible until it parses.")]
    return Detector(source, path).run(tree)
