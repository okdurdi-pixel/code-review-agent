import json
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from diffwise.ast_analysis import analyse_functions, parse_source
from diffwise.detectors import detect
from diffwise.diffparse import language_of, parse_diff
from diffwise.ranking import ReviewConfig, inline_suppressions, score
from diffwise.review import (ProviderCommentPolisher, render_json,
                             review_diff, review_source)

SAMPLE_DIFF = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,3 +1,5 @@
 import os
-x = 1
+x = 2
+y = eval(user_input)
 z = 3
"""


def rules(findings):
    return {f.rule for f in findings}


class TestDiffParse(unittest.TestCase):
    def test_added_line_numbers(self):
        files = parse_diff(SAMPLE_DIFF)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].path, "app.py")
        self.assertEqual(files[0].added_linenos, {2, 3})
        self.assertEqual(files[0].additions, 2)
        self.assertEqual(files[0].deletions, 1)

    def test_new_and_deleted_files(self):
        diff = ("diff --git a/new.py b/new.py\n--- /dev/null\n"
                "+++ b/new.py\n@@ -0,0 +1 @@\n+x = 1\n"
                "diff --git a/old.py b/old.py\n--- a/old.py\n"
                "+++ /dev/null\n@@ -1 +0,0 @@\n-x = 1\n")
        files = parse_diff(diff)
        self.assertTrue(files[0].is_new_file)
        self.assertTrue(files[1].is_deleted)

    def test_empty_diff(self):
        self.assertEqual(parse_diff(""), [])

    def test_language_of(self):
        self.assertEqual(language_of("a/b.py"), "python")
        self.assertEqual(language_of("a/b.ts"), "javascript")
        self.assertEqual(language_of("README.md"), "docs")


class TestDetectors(unittest.TestCase):
    def test_eval_and_exec(self):
        self.assertIn("eval-exec", rules(detect("eval(x)\nexec(y)\n")))

    def test_pickle_and_shell(self):
        src = "import pickle, subprocess\npickle.loads(b)\n" \
              "subprocess.run(cmd, shell=True)\n"
        found = rules(detect(src))
        self.assertIn("unsafe-deserialise", found)
        self.assertIn("shell-true", found)

    def test_sql_via_variable(self):
        src = ("def f(cur, name):\n"
               "    q = f\"SELECT * FROM t WHERE n = '{name}'\"\n"
               "    cur.execute(q)\n")
        self.assertIn("sql-string-format", rules(detect(src)))

    def test_parameterised_sql_is_clean(self):
        src = "def f(cur, name):\n    cur.execute('SELECT * FROM t WHERE n=%s', (name,))\n"
        self.assertNotIn("sql-string-format", rules(detect(src)))

    def test_mutable_default_and_bare_except(self):
        src = ("def f(x=[]):\n    try:\n        pass\n    except:\n        pass\n")
        found = rules(detect(src))
        self.assertIn("mutable-default", found)
        self.assertIn("bare-except", found)
        self.assertIn("swallowed-exception", found)

    def test_eq_none_and_is_literal(self):
        src = "if x == None:\n    pass\nif y is 1000:\n    pass\n"
        found = rules(detect(src))
        self.assertIn("eq-none", found)
        self.assertIn("is-literal", found)

    def test_hardcoded_secret_masked_in_evidence(self):
        findings = detect('API_TOKEN = "xK9mQ2vL8pR4nW7z"\n')
        secret = [f for f in findings if f.rule == "hardcoded-secret"]
        self.assertEqual(len(secret), 1)
        self.assertNotIn("xK9mQ2vL8pR4nW7z", secret[0].evidence)

    def test_placeholder_secret_not_flagged(self):
        self.assertNotIn("hardcoded-secret",
                         rules(detect('API_KEY = "your-api-key-here"\n')))

    def test_syntax_error_becomes_finding(self):
        findings = detect("def broken(:\n")
        self.assertEqual(findings[0].rule, "syntax-error")

    def test_clean_code_no_high_findings(self):
        src = "def add(a, b):\n    return a + b\n"
        self.assertEqual(detect(src), [])


class TestComplexity(unittest.TestCase):
    def test_complexity_counts_branches(self):
        src = ("def f(x):\n    if x and x > 1:\n        return 1\n"
               "    for i in range(x):\n        print(i)\n    return 0\n")
        info = analyse_functions(parse_source(src))[0]
        self.assertGreaterEqual(info.complexity, 4)
        self.assertEqual(info.arg_count, 1)

    def test_high_complexity_flagged(self):
        branches = "\n".join(
            f"    if x == {i}:\n        return {i}" for i in range(16))
        src = f"def f(x):\n{branches}\n    return -1\n"
        self.assertIn("high-complexity", rules(detect(src)))

    def test_nested_function_qualname(self):
        src = ("class A:\n    def m(self):\n        def inner():\n"
               "            return 1\n        return inner()\n")
        names = {i.qualname for i in analyse_functions(parse_source(src))}
        self.assertIn("A.m", names)
        self.assertIn("A.m.inner", names)


class TestRanking(unittest.TestCase):
    def test_changed_lines_only_suppresses_elsewhere(self):
        src = "eval(a)\n" + "x = 1\n" * 10 + "eval(b)\n"
        review = review_diff(
            "diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n"
            "@@ -1,1 +1,1 @@\n-eval(old)\n+eval(a)\n",
            sources={"m.py": src})
        posted_lines = {f.lineno for f in review.findings}
        self.assertIn(1, posted_lines)
        self.assertNotIn(12, posted_lines)
        self.assertGreater(review.suppressed_count, 0)

    def test_inline_suppression(self):
        src = "eval(x)  # diffwise: ignore[eval-exec]\n"
        review = review_source(src)
        self.assertEqual(review.findings, [])
        self.assertEqual(review.suppressed_count, 1)
        self.assertEqual(inline_suppressions(src)[1], {"eval-exec"})

    def test_confidence_floor(self):
        src = "import random\nx = random.random()\n"
        review = review_source(src)  # weak-random confidence 0.4 < 0.5
        self.assertNotIn("weak-random", rules(review.findings))
        review2 = review_source(src, config=ReviewConfig(min_confidence=0.3))
        self.assertIn("weak-random", rules(review2.findings))

    def test_ranking_orders_critical_first(self):
        src = "import hashlib\nhashlib.md5(b'x')\neval(y)\n"
        review = review_source(src)
        self.assertEqual(review.findings[0].rule, "eval-exec")
        scores = [score(f) for f in review.findings]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_per_file_cap(self):
        src = "\n".join(f"eval(x{i})" for i in range(20)) + "\n"
        review = review_source(src, config=ReviewConfig(max_per_file=5))
        self.assertEqual(len(review.findings), 5)
        self.assertEqual(review.suppressed_count, 15)

    def test_disabled_rule(self):
        review = review_source("eval(x)\n", config=ReviewConfig(
            disabled_rules=frozenset({"eval-exec"})))
        self.assertEqual(review.findings, [])

    def test_json_render_roundtrip(self):
        payload = json.loads(render_json(review_source("eval(x)\n")))
        self.assertEqual(payload["findings"][0]["rule"], "eval-exec")
        self.assertIn("suppressed", payload)

    def test_provider_polisher_env_gated(self):
        os.environ.pop("DIFFWISE_API_KEY", None)
        with self.assertRaises(RuntimeError):
            ProviderCommentPolisher().polish("body")

    def test_property_ranking_never_posts_below_floor(self):
        rng = random.Random(0)
        snippets = ["eval(x)", "import hashlib\nhashlib.md5(b'x')",
                    "x = 1", "def f(a=[]):\n    pass",
                    "try:\n    pass\nexcept:\n    pass"]
        for _ in range(30):
            src = "\n".join(rng.choice(snippets) for _ in range(4)) + "\n"
            review = review_source(src)
            for finding in review.findings:
                self.assertGreaterEqual(finding.confidence, 0.5)


if __name__ == "__main__":
    unittest.main()
