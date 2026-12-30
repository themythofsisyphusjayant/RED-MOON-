"""COW isolation vs mut-inout (beat-Blood gate-fix A flag).

Mut-inout made `mut c: Cow` the caller's place by address: it
holds no extra refcount, unlike a plain parameter copy. The
cow.fg writers still tested ``refcount(c.data) > 2`` (calibrated
for a plain copy), so a buffer shared by exactly two holders
looked sole-owned and cow_set wrote in place: the demo printed
99 where the untouched alias must print 1. Writers now use
``> 1``; the plain-parameter cow_is_shared observers keep
``> 2`` because their parameter copy holds one ref.

Pinned on both compilers: shared-alias isolation for set/push
(int and float), sole-holder in-place write staying
caller-visible through the mut place, cow_is_shared truth
values, mut inout itself (push/rebind caller-visible), and
readonly preservation (a plain Cow parameter cannot be
forwarded to a mut writer).

Python test harness (named exception to .fg-default): it must
drive both compiler binaries, like the existing
tests/test_*_v1.py harness files.
Run: python3 tests/test_cow_isolation_mut_v1.py
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]

PROG = """
import "cow.fg";
fn wrap_mut(mut c: Cow) -> Cow { return cow_set(c, 0, 66); }
fn grow(mut xs: [int]) -> int { push(xs, 9); return len(xs); }
fn rebind(mut xs: [int]) -> int { xs = [5, 6]; return len(xs); }
struct Holder { cow: Cow; }
fn main() -> int {
  let c = cow_new([1, 2]);
  let d = c;
  let e = cow_set(d, 0, 99);
  println(cow_get(c, 0));
  println(cow_get(d, 0));
  println(cow_get(e, 0));
  println(cow_is_shared(c));
  let f = e;
  let g = cow_set(f, 0, 111);
  println(cow_get(e, 0));
  println(cow_get(g, 0));
  let s = cow_new([7, 8]);
  println(cow_is_shared(s));
  let s2 = cow_set(s, 0, 70);
  println(cow_get(s, 0));
  println(cow_get(s2, 0));
  let x = cow_new([1, 2]);
  let y = cow_clone(x);
  let z = cow_push(y, 3);
  println(cow_len(x));
  println(cow_len(y));
  println(cow_len(z));
  println(cow_get(z, 2));
  let z2 = cow_set(z, 0, 99);
  println(cow_get(x, 0));
  println(cow_get(z2, 0));
  let fx = cowf_new([1.5, 2.5]);
  let fy = cowf_clone(fx);
  let fz = cowf_set(fy, 0, 9.5);
  println(cowf_get(fx, 0));
  println(cowf_get(fz, 0));
  println(cowf_is_shared(fx));
  let fp = cowf_push(fy, 3.5);
  println(cowf_len(fx));
  println(cowf_len(fp));
  let r = cow_new([1, 2]);
  let r2 = wrap_mut(r);
  println(cow_get(r, 0));
  println(cow_get(r2, 0));
  let mut holder: Holder = Holder { cow: cow_new([1, 2]) };
  let alias = holder.cow;
  let he = cow_set(holder.cow, 0, 99);
  println(cow_get(alias, 0));
  println(cow_get(he, 0));
  let mut a: [int] = [1, 2];
  println(grow(a));
  println(len(a));
  println(rebind(a));
  println(a[0]);
  return 0;
}
"""
EXPECTED = (
    "1\n1\n99\ntrue\n99\n111\nfalse\n70\n70\n"
    "2\n2\n3\n3\n1\n99\n"
    "1.5\n9.5\ntrue\n2\n3\n"
    "66\n66\n1\n99\n3\n3\n2\n5\n"
)

REJECT = (
    "plain Cow param forwarded to mut writer",
    ('import "cow.fg";\n'
     "fn f(c: Cow) -> Cow { return cow_set(c, 0, 9); }\n"
     "fn main() -> int { return 0; }\n"),
    "must be mut Cow",
)


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True,
                          text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "cow_isolation.fg")
        with open(src, "w") as fh:
            fh.write(PROG)
        emits = {}
        for label, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["run", src], ROOT)
            if not check(f"cow isolation runs ({label})",
                         r.returncode == 0 and r.stdout == EXPECTED,
                         repr(r.stdout) + r.stderr.strip()[-200:]):
                failures.append(f"cow isolation runs ({label})")
            e = run(FORGE + prefix + ["emit", src], ROOT)
            emits[label] = e.stdout
            if not check(f"cow isolation emits ({label})",
                         e.returncode == 0 and e.stdout != "",
                         e.stderr.strip()[-200:]):
                failures.append(f"cow isolation emits ({label})")
        if not check("emit byte-identical hosted vs python",
                     emits.get("hosted") == emits.get("python")
                     and emits.get("hosted") != ""):
            failures.append("emit byte-identical")
        demo = os.path.join(ROOT, "examples", "cow_demo.fg")
        for label, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["run", demo], ROOT)
            if not check(f"cow demo isolated ({label})",
                         r.returncode == 0
                         and r.stdout == "1\n99\n2\n77\n",
                         repr(r.stdout) + r.stderr.strip()[-200:]):
                failures.append(f"cow demo isolated ({label})")
        name, prog, frag = REJECT
        p = os.path.join(td, "reject.fg")
        with open(p, "w") as fh:
            fh.write(prog)
        for label, prefix in (("hosted", []), ("python", ["--python"])):
            rr = run(FORGE + prefix + ["check", p], ROOT)
            ok = rr.returncode != 0 and frag in (rr.stderr + rr.stdout)
            if not check(f"{name} rejected ({label})", ok,
                         (rr.stderr.strip().splitlines() or [""])[-1]):
                failures.append(f"{name} rejected ({label})")
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
