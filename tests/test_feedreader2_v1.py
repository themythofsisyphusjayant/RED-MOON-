"""Top-500 #119 extension: feed-reader v2 (tests/test_feedreader2_v1.py).
Atom parsing extended in forge_lang/stdlib/feedreader2.fg: double-quoted
href, the <link>url</link> element form, and <summary> / <updated> per
entry (Feed2 struct with parallel arrays). RSS <item> parsing is ADDED
here: rss.fg only has title/link helpers and no description parsing and
no Feed builder, so fr2_parse_rss_items builds a Feed2 with the
description as the summary. Also: entry count, summary/updated
accessors, mark-one / mark-all read, unread count and unread titles.
Every expected value was hand-computed before the first Qasida run.
fmt is run on TEMP COPIES only (fmt strips // comments); the real
files are verified byte-identical afterwards.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ENV_PY = dict(os.environ, QASIDA_COMPILER="python")
ENV_HOSTED = dict(os.environ)
ENV_HOSTED.pop("QASIDA_COMPILER", None)

IMP = 'import "feedreader2.fg";\n'

DEMO_EXPECTED = ("count:\n3\ntitles:\nDouble Post\nElement Post\n"
                 "Single Post\nlinks:\nhttps://example.com/double\n"
                 "https://example.com/element\n/single\nsummaries:\n"
                 "A double-quoted link entry.\nLink as an element.\n"
                 "Old-style single quotes.\nupdated:\n"
                 "2026-11-30T08:00:00Z\n2026-11-29T09:30:00Z\n"
                 "2026-11-28T10:00:00Z\nunread:\n3\nafter mark 1:\n2\n"
                 "unread titles:\nDouble Post\nSingle Post\n"
                 "after mark all:\n0\nrss count:\n1\nrss title:\n"
                 "RSS One\nrss link:\nhttps://example.com/rss1\n"
                 "rss summary:\nFirst RSS item.\n")

ATOM3 = ("<feed>"
         "<entry><title>A</title><link href=\\\"https://x.test/a\\\"/>"
         "<summary>S1</summary><updated>2026-11-01T00:00:00Z</updated></entry>"
         "<entry><title>B</title><link>https://x.test/b</link>"
         "<summary>S2</summary><updated>2026-11-02T00:00:00Z</updated></entry>"
         "<entry><title>C</title><link href='/c'/>"
         "<summary>S3</summary><updated>2026-11-03T00:00:00Z</updated></entry>"
         "</feed>")

# (name, program, expected stdout) — must run clean.
OK_CASES = [
    ("double-quoted href link",
     IMP + "fn main() {\n"
     "  let f: Feed2 = fr2_parse_atom2(\"<feed><entry><title>A</title>"
     "<link href=\\\"https://x.test/a\\\"/></entry></feed>\");\n"
     "  println(f.links[0]);\n"
     "  println(f.titles[0]);\n}\n",
     "https://x.test/a\nA\n"),
    ("element-form link",
     IMP + "fn main() {\n"
     "  let f: Feed2 = fr2_parse_atom2(\"<feed><entry><title>B</title>"
     "<link>https://x.test/b</link></entry></feed>\");\n"
     "  println(f.links[0]);\n}\n",
     "https://x.test/b\n"),
    ("single-quoted href still works (v1)",
     IMP + "fn main() {\n"
     "  let f: Feed2 = fr2_parse_atom2(\"<feed><entry><title>C</title>"
     "<link href='/c'/></entry></feed>\");\n"
     "  println(f.links[0]);\n}\n",
     "/c\n"),
    ("summary and updated extraction",
     IMP + "fn main() {\n"
     "  let f: Feed2 = fr2_parse_atom2(\"<feed><entry><title>A</title>"
     "<link href='/a'/><summary>S1</summary>"
     "<updated>2026-01-02T03:04:05Z</updated></entry></feed>\");\n"
     "  println(fr2_summary(f, 0));\n"
     "  println(fr2_updated(f, 0));\n}\n",
     "S1\n2026-01-02T03:04:05Z\n"),
    ("missing summary/updated/link give empty strings",
     IMP + "fn main() {\n"
     "  let f: Feed2 = fr2_parse_atom2(\"<feed><entry><title>Only</title>"
     "</entry></feed>\");\n"
     "  println(\"[\" + f.links[0] + \"]\");\n"
     "  println(\"[\" + fr2_summary(f, 0) + \"]\");\n"
     "  println(\"[\" + fr2_updated(f, 0) + \"]\");\n}\n",
     "[]\n[]\n[]\n"),
    ("unterminated double-quoted href falls back to empty link",
     IMP + "fn main() {\n"
     "  let f: Feed2 = fr2_parse_atom2(\"<feed><entry><title>No Close</title>"
     "<link href=\\\"https://x.test/noclose></entry></feed>\");\n"
     "  println(\"[\" + f.links[0] + \"]\");\n}\n",
     "[]\n"),
    ("empty feed: count 0, unread 0, no unread titles",
     IMP + "fn main() {\n"
     "  let f: Feed2 = fr2_parse_atom2(\"<feed></feed>\");\n"
     "  println(fr2_entry_count(f));\n"
     "  println(fr2_unread_count(f));\n"
     "  println(len(fr2_unread_titles(f)));\n}\n",
     "0\n0\n0\n"),
    ("RSS single item: title, link, description",
     IMP + "fn main() {\n"
     "  let r: Feed2 = fr2_parse_rss_items(\"<rss><channel><item>"
     "<title>RSS One</title><link>https://x.test/rss1</link>"
     "<description>First RSS item.</description></item></channel></rss>\");\n"
     "  println(r.titles[0]);\n"
     "  println(r.links[0]);\n"
     "  println(fr2_summary(r, 0));\n}\n",
     "RSS One\nhttps://x.test/rss1\nFirst RSS item.\n"),
    ("RSS multiple items",
     IMP + "fn main() {\n"
     "  let r: Feed2 = fr2_parse_rss_items(\"<rss><item><title>One</title>"
     "<link>https://x.test/1</link><description>First desc.</description></item>"
     "<item><title>Two</title><link>https://x.test/2</link>"
     "<description>Second desc.</description></item></rss>\");\n"
     "  println(fr2_entry_count(r));\n"
     "  println(r.titles[0]);\n"
     "  println(r.titles[1]);\n"
     "  println(r.links[0]);\n"
     "  println(r.links[1]);\n"
     "  println(fr2_summary(r, 1));\n}\n",
     "2\nOne\nTwo\nhttps://x.test/1\nhttps://x.test/2\nSecond desc.\n"),
    ("RSS item missing description, empty RSS feed",
     IMP + "fn main() {\n"
     "  let r: Feed2 = fr2_parse_rss_items(\"<rss><item><title>T</title>"
     "<link>https://x.test/t</link></item></rss>\");\n"
     "  println(\"[\" + fr2_summary(r, 0) + \"]\");\n"
     "  let e: Feed2 = fr2_parse_rss_items(\"<rss></rss>\");\n"
     "  println(fr2_entry_count(e));\n}\n",
     "[]\n0\n"),
    ("mark all read clears unread count",
     IMP + "fn main() {\n"
     "  let mut f: Feed2 = fr2_parse_atom2(\"" + ATOM3 + "\");\n"
     "  println(fr2_unread_count(f));\n"
     "  f = fr2_mark_all_read(f);\n"
     "  println(fr2_unread_count(f));\n"
     "  println(len(fr2_unread_titles(f)));\n}\n",
     "3\n0\n0\n"),
    ("unread titles after marking one read",
     IMP + "fn main() {\n"
     "  let mut f: Feed2 = fr2_parse_atom2(\"" + ATOM3 + "\");\n"
     "  f = fr2_mark_read(f, 1);\n"
     "  println(fr2_unread_count(f));\n"
     "  for t in fr2_unread_titles(f) {\n"
     "    println(t);\n"
     "  }\n}\n",
     "2\nA\nC\n"),
    ("mark_read single + accessors",
     IMP + "fn main() {\n"
     "  let mut f: Feed2 = fr2_parse_atom2(\"" + ATOM3 + "\");\n"
     "  f = fr2_mark_read(f, 0);\n"
     "  println(fr2_unread_count(f));\n"
     "  println(fr2_summary(f, 1));\n"
     "  println(fr2_updated(f, 0));\n}\n",
     "2\nS2\n2026-11-01T00:00:00Z\n"),
]


def run(args, cwd, env):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def md5_of(path):
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "feedreader2_demo.fg")
    # Demo under BOTH compilers, byte-identical stdout.
    r_hosted = run([sys.executable, os.path.join(ROOT, "forge.py"),
                    "run", demo], ROOT, ENV_HOSTED)
    if not check("feedreader2 demo (hosted)",
                 r_hosted.returncode == 0
                 and r_hosted.stdout == DEMO_EXPECTED,
                 f"(rc={r_hosted.returncode} out={r_hosted.stdout!r} "
                 f"err={r_hosted.stderr[:200]!r})"):
        failures.append("demo hosted")
    r_py = run([sys.executable, os.path.join(ROOT, "forge.py"),
                "run", demo], ROOT, ENV_PY)
    if not check("feedreader2 demo (python)",
                 r_py.returncode == 0 and r_py.stdout == DEMO_EXPECTED,
                 f"(rc={r_py.returncode} out={r_py.stdout!r} "
                 f"err={r_py.stderr[:200]!r})"):
        failures.append("demo python")
    if not check("demo md5 identical across compilers",
                 hashlib.md5(r_hosted.stdout.encode()).hexdigest()
                 == hashlib.md5(r_py.stdout.encode()).hexdigest(),
                 f"(hosted={hashlib.md5(r_hosted.stdout.encode()).hexdigest()} "
                 f"python={hashlib.md5(r_py.stdout.encode()).hexdigest()})"):
        failures.append("demo md5")
    for name, prog, expected in OK_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                     "run", path], ROOT, ENV_PY)
            ok = r.returncode == 0 and r.stdout == expected
            if not check(name, ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:200]!r})"):
                failures.append(name)
        finally:
            os.unlink(path)
    # fmt idempotent on TEMP COPIES only; real files byte-identical.
    new_files = ("forge_lang/stdlib/feedreader2.fg",
                 "examples/feedreader2_demo.fg")
    before = {rel: md5_of(os.path.join(ROOT, rel)) for rel in new_files}
    with tempfile.TemporaryDirectory() as td:
        for rel in new_files:
            src = os.path.join(ROOT, rel)
            copy = os.path.join(td, os.path.basename(rel))
            shutil.copyfile(src, copy)
            rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                      "fmt", copy], ROOT, ENV_HOSTED)
            if not check(f"fmt runs ({rel})", rf.returncode == 0,
                         rf.stderr.strip()):
                failures.append(f"fmt runs ({rel})")
                continue
            m1 = md5_of(copy)
            rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                       "fmt", copy], ROOT, ENV_HOSTED)
            m2 = md5_of(copy)
            if not check(f"fmt idempotent ({rel})",
                         rf2.returncode == 0 and m1 == m2,
                         rf2.stderr.strip()):
                failures.append(f"fmt idempotent ({rel})")
    after = {rel: md5_of(os.path.join(ROOT, rel)) for rel in new_files}
    if not check("real .fg files byte-identical after fmt",
                 before == after, f"(before={before} after={after})"):
        failures.append("real files changed by fmt")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "feedreader2.c")
        bin_path = os.path.join(td, "feedreader2_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT, ENV_HOSTED)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT, ENV_HOSTED)
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            r = run([bin_path], ROOT, ENV_HOSTED)
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED
                  and "AddressSanitizer" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    total = 3 + len(OK_CASES) + 2 * len(new_files) + 1 + 1
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
