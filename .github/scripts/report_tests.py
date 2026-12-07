#!/usr/bin/env python3
# Summarise the surefire XML reports of this build: total tests run / passed /
# failed / skipped, then every skipped test grouped by its skip reason (one line
# per reason), so the result is the last output of the job log.
import glob
import os
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict
import re

MAX_LINE = 400
MAX_TOTAL = 12000


# Assumption messages such as "assumption is not true" say nothing about the cause; the
# aborting frame of the stack trace does. Resolve it to the source line of the assume call
# (e.g. "SSLEngineTest.java:612 assumeTrue(OpenSsl.isTlsv13Supported())").
GENERIC = ("assumption is not true", "assumption is not false", "Not expected",
           "Expecting value to be true but was false", "Expecting value to be false but was true",
           "no reason given")
FRAME = re.compile(r"at (io\.netty\.[\w.$]+)\.[\w$<>]+\((\w+\.java):(\d+)\)")
CAUSE = re.compile(r"Caused by: ([^\n]+)")
_src_cache = {}


def is_generic(msg):
    return any(g in msg for g in GENERIC)


def find_source(cls, fname):
    pkg = cls.split("$")[0].rsplit(".", 1)[0].replace(".", "/")
    key = (pkg, fname)
    if key not in _src_cache:
        hits = glob.glob(os.path.join("*", "src", "*", "java", pkg, fname))
        _src_cache[key] = hits[0] if hits else None
    return _src_cache[key]


def assumption_source(trace):
    for m in FRAME.finditer(trace):
        cls, fname, line = m.group(1), m.group(2), int(m.group(3))
        path = find_source(cls, fname)
        if not path:
            return "%s:%d" % (fname, line)
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        stmt = ""
        for l in lines[line - 1:line + 3]:
            stmt += " " + l.strip()
            if stmt.rstrip().endswith(";") or stmt.rstrip().endswith("{"):
                break
        cause = CAUSE.search(trace)
        cause = (" (caused by %s)" % " ".join(cause.group(1).split())[:140]) if cause else ""
        return "%s %s%s" % (fname, " ".join(stmt.split())[:200], cause)
    return None


def main():
    files = sorted(glob.glob(os.path.join("**", "target", "surefire-reports", "TEST-*.xml"), recursive=True))
    total = failures = errors = skipped = 0
    modules = set()
    reasons = OrderedDict()
    for f in files:
        try:
            root = ET.parse(f).getroot()
        except ET.ParseError as e:
            print("WARN: cannot parse %s: %s" % (f, e))
            continue
        modules.add(f.split(os.sep)[0])
        for case in root.iter("testcase"):
            total += 1
            name = "%s#%s" % (case.get("classname", "?").rsplit(".", 1)[-1], case.get("name", "?"))
            if case.find("failure") is not None:
                failures += 1
            elif case.find("error") is not None:
                errors += 1
            else:
                sk = case.find("skipped")
                if sk is not None:
                    skipped += 1
                    msg = (sk.get("message") or (sk.text or "").strip() or "no reason given (@Disabled / assumption)")
                    if msg.rstrip().endswith("is @Disabled"):
                        msg = "@Disabled annotation (without a reason string) in the upstream test source"
                    msg = " ".join(msg.split())[:200]
                    if is_generic(msg):
                        cond = assumption_source(sk.text or "")
                        if cond:
                            msg = "%s -- condition at %s" % (msg, cond)
                    reasons.setdefault(msg, []).append(name)
    passed = total - failures - errors - skipped
    print("=" * 78)
    print("TEST SUMMARY: %d report files from %d modules" % (len(files), len(modules)))
    print("Tests run: %d, Passed: %d, Failures: %d, Errors: %d, Skipped: %d" % (total, passed, failures, errors, skipped))
    print("=" * 78)
    if skipped:
        print("SKIPPED TESTS BY REASON (%d reasons):" % len(reasons))
        budget = MAX_TOTAL
        for msg, names in sorted(reasons.items(), key=lambda kv: -len(kv[1])):
            line = "SKIPPED %d [reason: %s]: %s" % (len(names), msg, ", ".join(sorted(set(names))))
            if len(line) > MAX_LINE:
                classes = sorted(set(n.split("#")[0] for n in names))
                line = "SKIPPED %d [reason: %s] in classes: %s" % (len(names), msg, ", ".join(classes))
                if len(line) > MAX_LINE:
                    line = line[: MAX_LINE - 4] + " ..."
            budget -= len(line)
            if budget < 0:
                print("... remaining skip reasons truncated")
                break
            print(line)
    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(main())
