#!/usr/bin/env python3
"""Diffwise demo: review a sample diff, ranked findings pinned to lines.

Local and deterministic: AST detectors decide what is flagged, the
labelled mock polisher leaves comment text as the template renders
it. No network, no API key.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from diffwise.review import render_markdown, review_diff

NEW_SOURCE = '''import hashlib
import os
import pickle
import subprocess

API_TOKEN = "xK9mQ2vL8pR4nW7z"
LEGACY_FLAG = True


def load_session(blob, cache={}):
    data = pickle.loads(blob)
    cache[data["id"]] = data
    return data


def run_report(name, user_input):
    query = f"SELECT * FROM reports WHERE name = '{name}'"
    cursor.execute(query)
    result = eval(user_input)
    subprocess.run("convert " + name, shell=True)
    digest = hashlib.md5(name.encode()).hexdigest()
    try:
        return result, digest
    except:
        pass
    if result == None:
        return None
    return result


def untouched_helper(x):
    return eval(x)
'''

DIFF = """diff --git a/app/reports.py b/app/reports.py
--- a/app/reports.py
+++ b/app/reports.py
@@ -1,6 +1,30 @@
 import hashlib
 import os
+import pickle
+import subprocess
+
+API_TOKEN = "xK9mQ2vL8pR4nW7z"
+LEGACY_FLAG = True
+
+
+def load_session(blob, cache={}):
+    data = pickle.loads(blob)
+    cache[data["id"]] = data
+    return data
+
+
+def run_report(name, user_input):
+    query = f"SELECT * FROM reports WHERE name = '{name}'"
+    cursor.execute(query)
+    result = eval(user_input)
+    subprocess.run("convert " + name, shell=True)
+    digest = hashlib.md5(name.encode()).hexdigest()
+    try:
+        return result, digest
+    except:
+        pass
+    if result == None:
+        return None
+    return result
"""


def main() -> None:
    print("Diffwise demo - AST review of a sample diff (local, no keys)")
    print("comment polisher: mock-polisher (local, deterministic)")
    print("-" * 78)
    review = review_diff(DIFF, sources={"app/reports.py": NEW_SOURCE})
    print(render_markdown(review))
    print("-" * 78)
    print("Note: untouched_helper() also calls eval(), but it is outside")
    print("the changed lines, so it is suppressed and counted above -")
    print("precision on the diff beats completeness over the whole file.")


if __name__ == "__main__":
    main()
