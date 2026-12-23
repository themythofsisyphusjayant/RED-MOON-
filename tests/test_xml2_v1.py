"""Top-500 #19 extension: xml2 entities + nested lookup (tests/test_xml2_v1.py).
Entity decoding/encoding and nested child lookup in
forge_lang/stdlib/xml2.fg. Self-contained: it does NOT import
xml.fg and shares no function names with it. Decode handles the
five predefined entities plus numeric character references
&#NN; (decimal) and &#xHH; (hex) for code points 32..126;
unknown entities, out-of-range references and a bare & with no
; are left as-is. Encode is the exact inverse of decode for
the five characters & < > " '. xml2_child walks a slash path
whose first segment must match the document root tag, and
returns the inner text entity-decoded ("" if any step is
missing); xml2_is_wellformed is the v1 rule: every opening tag
has a matching closing tag in the right order, ignoring
self-closing tags and <?...?> / <!--...--> sections.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "xml2.fg";\n'

ENV = dict(os.environ, QASIDA_COMPILER="python")

DEMO_EXPECTED = ("decode: A & B <tag> \"q\" 's' A B\n"
                 "encode: A &amp; B &lt;tag&gt; &quot;q&quot; &apos;s&apos; A B\n"
                 "round-trip: true\nchild: deep\nattr: 42\n"
                 "wellformed: true\nwellformed: false\n")

# (name, program, expected stdout) — must run clean.
# Every expected value was hand-computed with a plain-Python
# reference implementation of the same spec before the first
# Qasida run.
OK_CASES = [
    ("each of the five predefined entities decodes",
     IMP + "fn main() {\n"
     "  println(xml2_decode(\"&amp; &lt; &gt; &quot; &apos;\"));\n}\n",
     "& < > \" '\n"),
    ("numeric decimal references decode",
     IMP + "fn main() {\n"
     "  println(xml2_decode(\"&#65;&#66;&#32;&#126;&#33;\"));\n}\n",
     "AB ~!\n"),
    ("numeric hex references decode, lower- and upper-case x",
     IMP + "fn main() {\n"
     "  println(xml2_decode(\"&#x41;&#x42;&#x7e;&#x21;&#X43;\"));\n}\n",
     "AB~!C\n"),
    ("unknown entities are left as-is",
     IMP + "fn main() {\n"
     "  println(xml2_decode(\"a &nbsp; b &foo; c\"));\n}\n",
     "a &nbsp; b &foo; c\n"),
    ("a bare & with no ; is left as-is",
     IMP + "fn main() {\n"
     "  println(xml2_decode(\"a & b &amp c &\"));\n}\n",
     "a & b &amp c &\n"),
    ("out-of-range and malformed references are left as-is",
     IMP + "fn main() {\n"
     "  println(xml2_decode(\"&#31;&#127;&#0;&#200;&#xZZ;&#;&#x;\"));\n}\n",
     "&#31;&#127;&#0;&#200;&#xZZ;&#;&#x;\n"),
    ("encode escapes exactly the five characters",
     IMP + "fn main() {\n"
     "  println(xml2_encode(\"&<>\\\"'\"));\n"
     "  println(xml2_encode(\"plain text\"));\n"
     "  println(xml2_encode(\"a & b\"));\n}\n",
     "&amp;&lt;&gt;&quot;&apos;\nplain text\na &amp; b\n"),
    ("encode/decode round-trip both ways",
     IMP + "fn main() {\n"
     "  println(xml2_decode(xml2_encode(\"a & b <c> \\\"q\\\" 's'\")));\n"
     "  println(xml2_encode(xml2_decode(\"&amp;&lt;&gt;&quot;&apos;\")));\n}\n",
     "a & b <c> \"q\" 's'\n&amp;&lt;&gt;&quot;&apos;\n"),
    ("nested child lookup two levels deep",
     IMP + "fn main() {\n"
     "  println(xml2_child(\"<root><a><b>deep</b></a></root>\", \"root/a\"));\n"
     "  println(xml2_child(\"<root><a><b>deep</b></a></root>\", \"root/a/b\"));\n}\n",
     "<b>deep</b>\ndeep\n"),
    ("nested lookup with a missing step returns empty",
     IMP + "fn main() {\n"
     "  println(xml2_child(\"<root><a><b>deep</b></a></root>\", \"root/a/zzz\"));\n"
     "  println(xml2_child(\"<root><a><b>deep</b></a></root>\", \"root/zzz/b\"));\n"
     "  println(xml2_child(\"<root><a><b>deep</b></a></root>\", \"wrong/a/b\"));\n}\n",
     "\n\n\n"),
    ("child text is entity-decoded",
     IMP + "fn main() {\n"
     "  println(xml2_child(\"<root><a>fish &amp; chips &#65;</a></root>\", \"root/a\"));\n}\n",
     "fish & chips A\n"),
    ("attribute lookup: double quotes, single quotes, missing, decoded",
     IMP + "fn main() {\n"
     "  println(xml2_attr(\"<root id=\\\"42\\\">\", \"root\", \"id\"));\n"
     "  println(xml2_attr(\"<root name='x'>\", \"root\", \"name\"));\n"
     "  println(xml2_attr(\"<root id=\\\"42\\\">\", \"root\", \"missing\"));\n"
     "  println(xml2_attr(\"<root title=\\\"a &amp; b\\\">\", \"root\", \"title\"));\n}\n",
     "42\nx\n\na & b\n"),
    ("attribute lookup takes the first matching tag, not a suffix",
     IMP + "fn main() {\n"
     "  println(xml2_attr(\"<root><item id=\\\"1\\\"/><item id=\\\"2\\\"/></root>\", \"item\", \"id\"));\n"
     "  println(xml2_attr(\"<root xid=\\\"9\\\" id=\\\"7\\\">\", \"root\", \"id\"));\n}\n",
     "1\n7\n"),
    ("nested same-name elements match the right close",
     IMP + "fn main() {\n"
     "  println(xml2_child(\"<root><a><a>inner</a></a></root>\", \"root/a\"));\n"
     "  println(xml2_child(\"<root><a/><b>bee</b></root>\", \"root/a\"));\n"
     "  println(xml2_child(\"<root><a/><b>bee</b></root>\", \"root/b\"));\n}\n",
     "<a>inner</a>\n\nbee\n"),
    ("wellformed: true cases",
     IMP + "fn main() {\n"
     "  println(xml2_is_wellformed(\"<root/>\"));\n"
     "  println(xml2_is_wellformed(\"<root><a>x</a></root>\"));\n"
     "  println(xml2_is_wellformed(\"<root><a><b/></a></root>\"));\n"
     "  println(xml2_is_wellformed(\"<?xml version=\\\"1.0\\\"?><root><!-- hi --><a>x</a></root>\"));\n"
     "  println(xml2_is_wellformed(\"\"));\n"
     "  println(xml2_is_wellformed(\"hello\"));\n}\n",
     "true\ntrue\ntrue\ntrue\ntrue\ntrue\n"),
    ("wellformed: false cases",
     IMP + "fn main() {\n"
     "  println(xml2_is_wellformed(\"<root><a>x</root></a>\"));\n"
     "  println(xml2_is_wellformed(\"<root><a>x</a>\"));\n"
     "  println(xml2_is_wellformed(\"</root>\"));\n"
     "  println(xml2_is_wellformed(\"<root><a></b></root>\"));\n"
     "  println(xml2_is_wellformed(\"<root\"));\n"
     "  println(xml2_is_wellformed(\"<!-- unclosed\"));\n}\n",
     "false\nfalse\nfalse\nfalse\nfalse\nfalse\n"),
]


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=ENV, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "xml2_demo.fg")
    r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run", demo],
            ROOT)
    if not check("xml2 demo", r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                 f"(rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r})"):
        failures.append("xml2 demo")
    for name, prog, expected in OK_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                     "run", path], ROOT)
            ok = r.returncode == 0 and r.stdout == expected
            if not check(name, ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:200]!r})"):
                failures.append(name)
        finally:
            os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/xml2.fg", "examples/xml2_demo.fg"):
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
        c_path = os.path.join(td, "xml2.c")
        bin_path = os.path.join(td, "xml2_asan")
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
            ok = r.returncode == 0 and r.stdout == DEMO_EXPECTED
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    print(f"ALL PASS ({1 + len(OK_CASES) + 4 + 1} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
