#!/usr/bin/env python3
"""Local micro-benchmarks. Relative intuition only, not capacity claims."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from diffwise.diffparse import parse_diff
from diffwise.review import review_source

SOURCE = "\n".join(
    [f"def handler_{i}(request, cache={{}}):\n"
     f"    if request and request.get('id'):\n"
     f"        return eval(request['expr_{i}'])\n"
     f"    return None\n" for i in range(50)])

DIFF = "diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n" + "\n".join(
    f"@@ -{i * 10},3 +{i * 10},4 @@\n context\n-old_{i} = 1\n"
    f"+new_{i} = eval(x)\n tail" for i in range(100))


def bench(label, fn, ops):
    start = time.perf_counter()
    fn()
    elapsed_ms = (time.perf_counter() - start) * 1000
    print(f"{label:<38} {ops:>7} ops {elapsed_ms:>9.1f} ms "
          f"{ops / (elapsed_ms / 1000):>10,.0f} ops/s")


def main():
    bench("review_source (50 functions)", lambda: [
        review_source(SOURCE) for _ in range(50)], 50)
    bench("parse_diff (100 hunks)", lambda: [
        parse_diff(DIFF) for _ in range(200)], 200)
    lines = SOURCE.count("\n")
    start = time.perf_counter()
    for _ in range(50):
        review_source(SOURCE)
    elapsed = time.perf_counter() - start
    print(f"{'review throughput':<38} {lines * 50:>7} lines "
          f"{elapsed * 1000:>9.1f} ms {lines * 50 / elapsed:>10,.0f} lines/s")


if __name__ == "__main__":
    main()
