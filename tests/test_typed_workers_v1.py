"""Typed workers and typed/string channels.

spawn_task(f, args...) -> Worker<T> runs a typed function
on a real thread with owned copies of its typed arguments;
join_task(w) blocks and returns its T value
(int/str/struct/enum/tuple/array/float/bool), task_done(w)
polls. par_map_affine / par_reduce_sum run contiguous
chunks on real threads with a deterministic join option.
tchan_new(cap, proto) -> TChan<T> is a bounded blocking
channel carrying T values; schan_* is the string channel
over an int handle. Falsifiable checks: exact values and
sequences across threads (capacity 2 forces blocking),
scope-join of an unjoined worker, panic join traps instead
of hanging, double join traps, close/drain/free semantics,
checker rejections, WASM/big32/freestanding rejection by
name, ASan/TSan on the emitted C, and hosted-compiler
build/run plus Python-vs-hosted emit parity when
QASIDA_HOSTED_BIN points at a current hosted binary.

Sanitizer builds pass -DFORGE_NO_SEGV_HANDLER: the runtime
alternate signal stack clashes with ASan's per-thread
altstack teardown in this environment (the pre-existing
atomic counter program fails the same way without it).

Exits 0 only if every check passes.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
FAILURES = []

WORKERS = """
import "workers.fg";
struct Point { x: int; label: str; }
fn compute(n: int) -> int { return n * 2; }
fn greet(n: int) -> str { return "hello-" + "worker"; }
fn make_point(n: int) -> Point {
    return Point { x: n + 1, label: "pt" };
}
fn make_xs(n: int) -> [int] { return [n, n + 1, n + 2]; }
fn ratio(n: int) -> float { return 1.5; }
fn flag(n: int) -> bool { return n > 0; }
fn answer() -> int { return 42; }
fn gated(h: int) -> int {
    while atomic_load(h) == 0 {
        let spin = atomic_load(h);
    }
    return 7;
}
fn main() -> int {
    let w1 = spawn_task(compute, 21);
    let w2 = spawn_task(greet, 0);
    let w3 = spawn_task(make_point, 41);
    let w4 = spawn_task(make_xs, 10);
    let w5 = spawn_task(ratio, 0);
    let w6 = spawn_task(flag, 1);
    let w7 = spawn_task(answer);
    if join_task(w1) != 42 { return 1; }
    if join_task(w2) != "hello-worker" { return 2; }
    let p = join_task(w3);
    if p.x != 42 || p.label != "pt" { return 3; }
    let xs = join_task(w4);
    if len(xs) != 3 || xs[0] != 10 || xs[2] != 12 { return 4; }
    if join_task(w5) != 1.5 { return 5; }
    if !join_task(w6) { return 6; }
    if join_task(w7) != 42 { return 7; }
    // task_done polls without blocking.
    let gate = atomic_new(0);
    let wg = spawn_task(gated, gate);
    if task_done(wg) { return 8; }
    let set = atomic_store(gate, 1);
    if join_task(wg) != 7 { return 9; }
    let freed = atomic_free(gate);
    // A worker spawned in a scope is joined by the scope;
    // its value is still there to join afterwards.
    let mut scoped = spawn_task(compute, 1);
    scope {
        scoped = spawn_task(compute, 20);
    }
    if !task_done(scoped) { return 10; }
    if join_task(scoped) != 40 { return 11; }
    println("workers ok");
    return 42;
}
"""

# Producer packs the channel handle in its int argument.
# Point.x is the sequence number, label encodes x mod 3.
TCHAN = """
import "workers.fg";
struct Point { x: int; label: str; }
fn producer(h: int) {
    let ch = tchan_from_handle(h, Point { x: 0, label: "" });
    let mut i = 0;
    while i < 50 {
        let mut label = "a";
        if i % 3 == 1 { label = "bb"; }
        if i % 3 == 2 { label = "ccc"; }
        if !tchan_send(ch, Point { x: i, label: label }) {
            return;
        }
        i = i + 1;
    }
    let closed = tchan_close(ch);
}
fn main() -> int {
    let ch = tchan_new(2, Point { x: 0, label: "" });
    scope {
        spawn producer(worker_handle_of(ch));
        let mut expect = 0;
        while expect < 50 {
            let p = tchan_recv(ch);
            if p.x != expect { return 1; }
            if len(p.label) != expect % 3 + 1 { return 2; }
            expect = expect + 1;
        }
    }
    if len(tchan_try_recv(ch)) != 0 { return 3; }
    if tchan_send(ch, Point { x: 99, label: "late" }) {
        return 4;
    }
    if tchan_close(ch) { return 5; }
    if tchan_len(ch) != 0 { return 6; }
    if !tchan_free(ch) { return 7; }
    if tchan_free(ch) { return 8; }
    // Freeing with queued values frees the payloads.
    let c2 = tchan_new(4, Point { x: 0, label: "" });
    let s1 = tchan_send(c2, Point { x: 1, label: "queued" });
    let s2 = tchan_try_send(c2, Point { x: 2, label: "queued2" });
    if tchan_len(c2) != 2 { return 9; }
    if !tchan_free(c2) { return 10; }
    // str and array payloads.
    let c3 = tchan_new(1, "");
    let s3 = tchan_send(c3, "typed");
    let v3 = tchan_try_recv(c3);
    if len(v3) != 1 || v3[0] != "typed" { return 11; }
    let f3 = tchan_free(c3);
    let c4 = tchan_new(1, [0]);
    let s4 = tchan_send(c4, [5, 6]);
    let v4 = tchan_recv(c4);
    if len(v4) != 2 || v4[1] != 6 { return 12; }
    let f4 = tchan_free(c4);
    println("tchan ok");
    return 42;
}
"""

SCHAN = """
fn producer(ch: int) {
    let mut i = 0;
    while i < 50 {
        if !schan_send(ch, substr("aaaaaaaaaa", 0, i % 10 + 1)) {
            return;
        }
        i = i + 1;
    }
    let closed = schan_close(ch);
}
fn main() -> int {
    let ch = schan_new(2);
    scope {
        spawn producer(ch);
        let mut expect = 0;
        while expect < 50 {
            let s = schan_recv(ch);
            if len(s) != expect % 10 + 1 { return 1; }
            expect = expect + 1;
        }
    }
    if len(schan_try_recv(ch)) != 0 { return 2; }
    if schan_send(ch, "late") { return 3; }
    if schan_try_send(ch, "late") { return 4; }
    if schan_close(ch) { return 5; }
    if schan_len(ch) != 0 { return 6; }
    if !schan_free(ch) { return 7; }
    if schan_free(ch) { return 8; }
    let c2 = schan_new(1);
    if !schan_try_send(c2, "x") { return 9; }
    if schan_try_send(c2, "y") { return 10; }
    let a = schan_try_recv(c2);
    if len(a) != 1 || a[0] != "x" { return 11; }
    if !schan_free(c2) { return 12; }
    println("schan ok");
    return 42;
}
"""

MULTI = """
import "workers.fg";
enum Shape { Dot, Box(int), Named(str) }
struct Point { x: int; label: str; }
fn combine(a: int, s: str, xs: [int], p: Point, sh: Shape,
           pair: (int, bool), f: float, b: bool) -> (int, str) {
    let mut extra = 0;
    match sh {
        Dot => { extra = 1; }
        Box(n) => { extra = n; }
        Named(t) => { extra = len(t); }
    }
    if b { extra = extra + 100; }
    if f != 1.5 { extra = extra + 1000; }
    if pair.1 { extra = extra + 2; }
    return (a + len(s) + xs[0] + xs[1] + p.x + len(p.label)
            + extra + pair.0, s + p.label);
}
fn mkshape(name: str) -> Shape { return Named(name); }
fn main() -> int {
    let s = "abcd";
    let xs = [10, 20];
    let w = spawn_task(combine, 1, s, xs,
                       Point { x: 5, label: "pt" }, Box(7),
                       (3, true), 1.5, true);
    let r = join_task(w);
    if r.0 != 154 || r.1 != "abcdpt" { return 1; }
    // Owned copies: caller values survive the spawn.
    if s != "abcd" || xs[0] != 10 || xs[1] != 20 { return 2; }
    match join_task(spawn_task(mkshape, "hello")) {
        Dot => { return 3; }
        Box(n) => { return 4; }
        Named(t) => { if t != "hello" { return 5; } }
    }
    let tc = tchan_new(1, Dot);
    let sent = tchan_send(tc, Named("chan"));
    if !sent { return 6; }
    match tchan_recv(tc) {
        Dot => { return 7; }
        Box(n) => { return 8; }
        Named(t) => { if t != "chan" { return 9; } }
    }
    if !tchan_free(tc) { return 10; }
    let tc2 = tchan_new(1, (0, ""));
    let s2 = tchan_send(tc2, (9, "nine"));
    let q = tchan_recv(tc2);
    if !s2 || q.0 != 9 || q.1 != "nine" { return 11; }
    if !tchan_free(tc2) { return 12; }
    // Freeing queued enum/tuple payloads frees their heap.
    let tc3 = tchan_new(2, Dot);
    let s3 = tchan_send(tc3, Named("queued-enum"));
    let tc4 = tchan_new(2, (0, ""));
    let s4 = tchan_send(tc4, (1, "queued-tuple"));
    if !s3 || !s4 || !tchan_free(tc3) || !tchan_free(tc4) {
        return 13;
    }
    println("multi ok");
    return 42;
}
"""

PAR = """
import "workers.fg";
fn main() -> int {
    let mut xs: [int] = [];
    let mut i = 0;
    while i < 100 { push(xs, i); i = i + 1; }
    let det = par_map_affine(xs, 3, 7, 4, true);
    let free = par_map_affine(xs, 3, 7, 4, false);
    let one = par_map_affine(xs, 3, 7, 1, true);
    let many = par_map_affine(xs, 3, 7, 64, false);
    i = 0;
    while i < 100 {
        if det[i] != 3 * i + 7 || free[i] != det[i]
                || one[i] != det[i] || many[i] != det[i] {
            return 1;
        }
        i = i + 1;
    }
    if par_reduce_sum(xs, 4, true) != 4950 { return 2; }
    if par_reduce_sum(xs, 7, false) != 4950 { return 3; }
    if len(par_map_affine([], 2, 1, 4, true)) != 0 {
        return 4;
    }
    if par_reduce_sum([], 4, false) != 0 { return 5; }
    let small = par_map_affine([5], 2, 1, 16, false);
    if len(small) != 1 || small[0] != 11 { return 6; }
    println("par ok");
    return 42;
}
"""

PANIC = """
import "workers.fg";
fn boom(n: int) -> int { fail("worker boom"); }
fn main() -> int {
    let w = spawn_task(boom, 1);
    let v = join_task(w);
    println("unreachable", v);
    return 42;
}
"""

DOUBLE_JOIN = """
import "workers.fg";
fn compute(n: int) -> int { return n; }
fn main() -> int {
    let w = spawn_task(compute, 1);
    let a = join_task(w);
    let b = join_task(w);
    println("unreachable", a, b);
    return 42;
}
"""


def run(args, timeout=180):
    env = dict(os.environ)
    env["QASIDA_COMPILER"] = "python"
    return subprocess.run(args, cwd=ROOT, capture_output=True,
                          text=True, env=env, timeout=timeout,
                          check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILURES.append(name)
    return ok


def build(td, name, prog):
    path = os.path.join(td, name + "_prog.fg")  # not workers.fg: would shadow the stdlib import
    with open(path, "w") as f:
        f.write(prog)
    out = os.path.join(td, name)
    r = run(FORGE + ["build", path, "-o", out])
    if r.returncode != 0:
        check(f"build {name}", False, r.stderr.strip()[:300])
        return None
    return out


def main():
    td = tempfile.mkdtemp(prefix="typed-workers-", dir=ROOT)
    try:
        # TCHAN needs the channel handle as a plain int for
        # the spawn argument; tchan_handle is the accessor.
        tchan = TCHAN.replace("worker_handle_of(ch)",
                              "tchan_handle(ch)")
        for name, prog, marker, runs in (
                ("workers", WORKERS, "workers ok", 5),
                ("tchan", tchan, "tchan ok", 5),
                ("schan", SCHAN, "schan ok", 5),
                ("multi", MULTI, "multi ok", 20),
                ("par", PAR, "par ok", 20)):
            print(name)
            exe = build(td, name, prog)
            if exe:
                good = 0
                for _ in range(runs):
                    r = subprocess.run([exe], capture_output=True,
                                       text=True, timeout=30,
                                       check=False)
                    if r.returncode == 42 and marker in r.stdout:
                        good += 1
                check(f"{name} exact, {runs}/{runs}",
                      good == runs, f"good={good}/{runs}")

        print("runtime traps")
        for name, prog, needle in (
                ("panic", PANIC, "worker panicked"),
                ("doublejoin", DOUBLE_JOIN, "not live")):
            exe = build(td, name, prog)
            if exe:
                r = subprocess.run([exe], capture_output=True,
                                   text=True, timeout=30,
                                   check=False)
                check(f"{name} traps",
                      r.returncode != 0
                      and needle in (r.stdout + r.stderr)
                      and "unreachable" not in r.stdout,
                      f"rc={r.returncode}")

        print("checker rejections")
        bad = [
            ("void-worker",
             ('import "workers.fg";\nfn w(n: int) { }\n'
             "fn main() -> int { let t = spawn_task(w, 1);"
             " return 0; }"),
             "must return int, float, bool, str"),
            ("wrong-arg-type",
             ('import "workers.fg";\nfn w(s: str) -> int'
             " { return 1; }\n"
             "fn main() -> int { let t = spawn_task(w, 1);"
             " return 0; }"),
             "must be str, got int"),
            ("mut-param",
             ('import "workers.fg";\n'
             "fn w(mut xs: [int]) -> int { return xs[0]; }\n"
             "fn main() -> int { let t = spawn_task(w, [1]);"
             " return 0; }"),
             "must be a payload type"),
            ("fn-param",
             ('import "workers.fg";\n'
             "fn w(f: fn(int) -> int) -> int { return 1; }\n"
             "fn g(n: int) -> int { return n; }\n"
             "fn main() -> int { let t = spawn_task(w, g);"
             " return 0; }"),
             "must be a payload type"),
            ("arity",
             ('import "workers.fg";\n'
             "fn w(a: int, b: str) -> int { return a; }\n"
             "fn main() -> int { let t = spawn_task(w, 1);"
             " return 0; }"),
             "takes 2 argument(s), got 1"),
            ("fn-payload-chan",
             ('import "workers.fg";\n'
             "fn g(n: int) -> int { return n; }\n"
             "fn main() -> int { let c = tchan_new(1, g);"
             " return 0; }"),
             "payload type"),
            ("missing-import",
             ("fn w(n: int) -> int { return n; }\n"
             "fn main() -> int { let t = spawn_task(w, 1);"
             " return join_task(t); }"),
             'import "workers.fg"'),
            ("join-int",
             ('import "workers.fg";\n'
             "fn main() -> int { return join_task(3); }"),
             "takes a Worker<T> value"),
            ("tchan-wrong-type",
             ('import "workers.fg";\n'
             "fn main() -> int { let c = tchan_new(1, 0);"
             ' let s = tchan_send(c, "x"); return 0; }'),
             "value must be int"),
            ("closure-worker",
             ('import "workers.fg";\n'
             "fn main() -> int { let f = fn(n: int) -> int"
             " { return n; }; let t = spawn_task(f, 1);"
             " return 0; }"),
             "bare function name"),
            ("schan-type",
             ('fn main() -> int { let c = schan_new(1);'
             " let s = schan_send(c, 3); return 0; }"),
             "schan_send() takes (int, str)"),
            ("freestanding",
             ('import "workers.fg";\nfn w(n: int) -> int'
             " { return n; }\n"
             "fn main() -> int { let t = spawn_task(w, 1);"
             " return join_task(t); }"),
             "needs the hosted runtime"),
        ]
        for name, prog, needle in bad:
            path = os.path.join(td, f"bad_{name}.fg")
            with open(path, "w") as f:
                f.write(prog + "\n")
            extra = ["--freestanding"] if name == "freestanding" \
                else []
            r = run(FORGE + ["check", path] + extra)
            check(f"reject {name}",
                  r.returncode != 0
                  and needle in (r.stdout + r.stderr),
                  (r.stdout + r.stderr).strip()[:200])

        print("backend rejections by name")
        # Int-only worker: wasm/big32 must reject spawn_task
        # itself, not an earlier struct-return limit.
        path = os.path.join(td, "backend_prog.fg")
        with open(path, "w") as f:
            f.write('import "workers.fg";\n'
                    "fn compute(n: int) -> int { return n * 2; }\n"
                    "fn main() -> int { let w = spawn_task(compute, 21);"
                    " return join_task(w); }\n")
        for cmd, needle in (("emit-wasm", "spawn_task"),
                            ("emit-big32", "spawn_task")):
            r = run(FORGE + [cmd, path])
            check(f"{cmd} rejects spawn_task by name",
                  r.returncode != 0
                  and needle in (r.stdout + r.stderr),
                  (r.stdout + r.stderr).strip()[:200])

        print("sanitizer probe (emitted C)")
        cc = shutil.which("cc") or shutil.which("gcc")
        if cc:
            for san in ("address", "thread"):
                for name, prog in (("workers", WORKERS),
                                   ("tchan", tchan),
                                   ("schan", SCHAN),
                                   ("multi", MULTI),
                                   ("par", PAR)):
                    path = os.path.join(td, f"san_{name}.fg")
                    with open(path, "w") as f:
                        f.write(prog)
                    r = run(FORGE + ["emit", path])
                    if r.returncode != 0:
                        check(f"{san} emit {name}", False,
                              r.stderr[:200])
                        continue
                    cpath = os.path.join(td, f"san_{name}.c")
                    with open(cpath, "w") as f:
                        f.write(r.stdout)
                    exe = os.path.join(td, f"san_{name}_{san}")
                    r = subprocess.run(
                        [cc, f"-fsanitize={san}",
                         "-DFORGE_NO_SEGV_HANDLER", "-g", "-O1",
                         cpath, "-o", exe, "-lm", "-lpthread"],
                        capture_output=True, text=True,
                        timeout=180, check=False)
                    if r.returncode != 0:
                        print(f"  SKIP {san} {name}: toolchain "
                              f"cannot build "
                              f"({r.stderr.strip()[:120]})")
                        continue
                    cmd = [exe]
                    if san == "thread" and shutil.which("setarch"):
                        cmd = ["setarch", os.uname().machine,
                               "-R", exe]
                    r = subprocess.run(cmd, capture_output=True,
                                       text=True, timeout=60,
                                       check=False)
                    if "unexpected memory mapping" in r.stderr:
                        print(f"  SKIP {san} {name}: TSan cannot "
                              "map shadow memory here")
                        continue
                    check(f"{san} clean: {name}",
                          r.returncode == 42
                          and "Sanitizer" not in
                          (r.stdout + r.stderr),
                          f"rc={r.returncode} "
                          f"{r.stderr.strip()[:200]}")
        else:
            print("  SKIP sanitizers: no cc")

        hosted = os.environ.get("QASIDA_HOSTED_BIN")
        if hosted and os.path.exists(hosted):
            print("hosted compiler (QASIDA_HOSTED_BIN)")
            for name, prog in (("workers", WORKERS),
                               ("tchan", tchan),
                               ("multi", MULTI),
                               ("par", PAR)):
                path = os.path.join(td, name + "_prog.fg")  # not workers.fg: would shadow the stdlib import
                out = os.path.join(td, name + "_hosted")
                r = subprocess.run([hosted, "build", path,
                                    "-o", out], cwd=ROOT,
                                   capture_output=True, text=True,
                                   timeout=300, check=False)
                ok = r.returncode == 0
                if ok:
                    rr = subprocess.run([out], capture_output=True,
                                        text=True, timeout=30,
                                        check=False)
                    ok = rr.returncode == 42
                check(f"hosted builds + runs {name}", ok,
                      (r.stdout + r.stderr).strip()[:200])
                # Emit parity: Python vs hosted byte-identical.
                rp = run(FORGE + ["emit", path])
                rh = subprocess.run([hosted, "emit", path],
                                    cwd=ROOT, capture_output=True,
                                    text=True, timeout=300,
                                    check=False)
                check(f"emit parity {name}",
                      rp.returncode == 0 and rh.returncode == 0
                      and rp.stdout == rh.stdout,
                      f"py={len(rp.stdout)} hosted={len(rh.stdout)}")
        else:
            print("  SKIP hosted: QASIDA_HOSTED_BIN not set")
    finally:
        shutil.rmtree(td, ignore_errors=True)

    print(f"{'FAIL' if FAILURES else 'PASS'}: "
          f"{len(FAILURES)} failure(s) {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
