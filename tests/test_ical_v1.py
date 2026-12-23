"""Roadmap #115 (ical-lite): iCalendar event text v1
(tests/test_ical_v1.py). Pure Qasida in
forge_lang/stdlib/ical.fg: VEVENT serialise/parse, escape
and unescape for , ; \\ and newline. v1 limits: LF line
endings only (strict CRLF is v2), DTSTART/DTEND are plain
strings (no datetime arithmetic), values with a colon are
not parsed, unknown keys are ignored.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261203/replica_libs.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "ical.fg";\n'

DEMO_EXPECTED = 'BEGIN:VEVENT\nUID:evt-1\nDTSTART:20261203T090000Z\nDTEND:20261203T100000Z\nSUMMARY:Team sync\\, weekly\\; room A\nLOCATION:Room 4\\, Main\nEND:VEVENT\nevt-1\nTeam sync, weekly; room A\n20261203T090000Z\n20261203T100000Z\nRoom 4, Main\na\\,b\\;c\\\\d\na,b;c\\d\ntrue\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('event text round-trips', 'import "ical.fg";\nfn main() {\n  let e: ICalEvent = ICalEvent { uid: "evt-9", summary: "Demo", start: "20261203T090000Z", end: "20261203T100000Z", location: "Room 1" };\n  let back = ical_parse_event(ical_event_text(e));\n  println(back.uid);\n  println(back.summary);\n  println(back.start);\n  println(back.end);\n  println(back.location);\n}\n', 'evt-9\nDemo\n20261203T090000Z\n20261203T100000Z\nRoom 1\n'), ('escape covers all four specials', 'import "ical.fg";\nfn main() {\n  println(ical_escape("a,b;c\\\\d\\ne"));\n}\n', 'a\\,b\\;c\\\\d\\ne\n'), ('unescape restores the original', 'import "ical.fg";\nfn main() {\n  println(ical_unescape("a\\\\,b"));\n}\n', 'a,b\n'), ('parse ignores unknown keys', 'import "ical.fg";\nfn main() {\n  let back = ical_parse_event("BEGIN:VEVENT\\nUID:u1\\nX-FOO:bar\\nSUMMARY:s\\nEND:VEVENT\\n");\n  println(back.uid);\n  println(back.summary);\n}\n', 'u1\ns\n'), ('empty event parses to empty fields', 'import "ical.fg";\nfn main() {\n  println(ical_parse_event("").uid);\n}\n', '\n')]

# The ical API reports some errors by fail().
FAIL_CASES = []

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "ical_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"ical demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"ical demo ({mode})")
    if not check("ical demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("ical demo parity")
    for name, prog, expected in OK_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode == 0 and r.stdout == expected
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    for name, prog in FAIL_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode != 0
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/ical.fg", "examples/ical_demo.fg"):
        p = os.path.join(ROOT, rel)
        rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                  "fmt", p], ROOT)
        if not check(f"fmt runs ({rel})", rf.returncode == 0,
                     rf.stderr.strip()):
            failures.append(f"fmt runs ({rel})")
            continue
        rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                   "fmt", "--check", p], ROOT)
        if not check(f"fmt idempotent ({rel})", rf2.returncode == 0,
                     rf2.stderr.strip()):
            failures.append(f"fmt idempotent ({rel})")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "ical.c")
        bin_path = os.path.join(td, "ical_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT)
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            r = run([bin_path], ROOT)
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED
                  and "ERROR" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    total = 18
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
