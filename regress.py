#!/usr/bin/env python3
"""Run every extension's test several at a time, through the firmware repository's tools/regress.py.

    python3 regress.py             # every suite, 6 at a time
    python3 regress.py -j 2        # 2 at a time
    python3 regress.py gapless     # only suites whose path contains one of these words

Each suite's output goes in build/regress/ here.
"""
import sys

from firmware import FIRMWARE, ROOT

sys.path.insert(0, str(FIRMWARE / "tools"))
import regress  # noqa: E402

if __name__ == "__main__":
    regress.main(ROOT, ("*/test_*.py",), __doc__)
