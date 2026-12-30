#!/usr/bin/env python3
"""Shared atomic cells, bounded channels, deterministic gate.

Before this slice `spawn`/`scope` joined real threads but a
worker could share nothing with its spawner (its only input is
one int argument), and the atomic/mutex/channel stdlib modules
were single-threaded models. Now int handles to runtime cells
and channels cross threads:

- atomic_new/load/store/fetch_add/cas/free: cache-line-padded
  seq-cst cell. Shared-counter correctness: 4 workers x 1000
  fetch_adds, exact total on 20/20 runs.
- chan_new(cap)/send/recv (blocking, bounded), try_send,
  try_recv ([v] or []), close (blocked senders wake false,
  receivers drain), len, free. Producer/consumer exact
  sequence through a capacity-4 channel (forces blocking).
- det_gate_begin(seed, parties)/det_yield(id)/det_gate_end:
  seeded chunk order on real workers, replayed identically
  across runs; different seed gives a different order.
- structured.fg sc_det_schedule: pure seeded interleaving.
- Rejections: wrong arity/type, freestanding, WASM by name;
  stale/wrong-kind handles trap at runtime.
- ASan/TSan probe: rebuild the emitted C with sanitizers when
  the toolchain supports them and run the counter/channel
  programs clean.

The Python compiler runs everything. The hosted compiler is
exercised too when QASIDA_HOSTED_BIN points at a binary built
from the current selfhost sources (the in-repo binary is
rebuilt by the bootstrap process, not by this test).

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

COUNTER = """
fn worker(h: int) {
    let mut i = 0;
    while i < 1000 {
        let old = atomic_fetch_add(h, 1);
        if old < 0 { fail("negative old value"); }
        i = i + 1;
    }
}
fn main() -> int {
    let h = atomic_new(0);
    scope {
        spawn worker(h);
        spawn worker(h);
        spawn worker(h);
        spawn worker(h);
    }
    println("total", atomic_load(h));
    if atomic_load(h) != 4000 { return 1; }
    if !atomic_cas(h, 4000, 7) { return 2; }
    if atomic_cas(h, 4000, 9) { return 3; }
    if atomic_store(h, 5) != 5 { return 4; }
    if !atomic_free(h) { return 5; }
    if atomic_free(h) { return 6; }
    return 42;
}
"""

CHANNEL = """
fn producer(ch: int) {
    let mut i = 0;
    while i < 100 {
        if !chan_send(ch, i * i) { return; }
        i = i + 1;
    }
    let closed = chan_close(ch);
    if !closed { fail("first close must return true"); }
}
fn main() -> int {
    let ch = chan_new(4);
    scope {
        spawn producer(ch);
        let mut expect = 0;
        let mut sum = 0;
        while expect < 100 {
            let v = chan_recv(ch);
            if v != expect * expect { return 1; }
            sum = sum + v;
            expect = expect + 1;
        }
        if sum != 328350 { return 2; }
    }
    if len(chan_try_recv(ch)) != 0 { return 3; }
    if chan_send(ch, 1) { return 4; }
    if chan_try_send(ch, 1) { return 5; }
    if chan_close(ch) { return 6; }
    if chan_len(ch) != 0 { return 7; }
    if !chan_free(ch) { return 8; }
    if chan_free(ch) { return 9; }
    // try variants on a fresh channel, no threads involved.
    let c2 = chan_new(2);
    if !chan_try_send(c2, 10) { return 10; }
    if !chan_try_send(c2, 20) { return 11; }
    if chan_try_send(c2, 30) { return 12; }
    if chan_len(c2) != 2 { return 13; }
    let a = chan_try_recv(c2);
    if len(a) != 1 || a[0] != 10 { return 14; }
    if chan_recv(c2) != 20 { return 15; }
    if !chan_free(c2) { return 16; }
    return 42;
}
"""

# Worker arg packs channel handle and party id: arg = ch*100+id.
DET = """
fn worker(arg: int) {
    let ch = arg / 100;
    let id = arg % 100;
    let mut i = 0;
    while i < 5 {
        let a = det_yield(id);
        if a != 1 { fail("acquire must return 1"); }
        if !chan_try_send(ch, id) { fail("log channel full"); }
        let b = det_yield(id);
        if b != 0 { fail("release must return 0"); }
        i = i + 1;
    }
}
fn main() -> int {
    let ch = chan_new(64);
    if !det_gate_begin(SEED, 4) { return 1; }
    scope {
        spawn worker(ch * 100 + 0);
        spawn worker(ch * 100 + 1);
        spawn worker(ch * 100 + 2);
        spawn worker(ch * 100 + 3);
    }
    if !det_gate_end() { return 2; }
    let mut counts: [int] = [0, 0, 0, 0];
    let mut out = "";
    let mut n = 0;
    while n < 20 {
        let v = chan_recv(ch);
        counts[v] = counts[v] + 1;
        out = out + "x";
        println("chunk", v);
        n = n + 1;
    }
    let mut k = 0;
    while k < 4 {
        if counts[k] != 5 { return 3; }
        k = k + 1;
    }
    let f = chan_free(ch);
    return 42;
}
"""

SCHEDULE = """
import "structured.fg";
fn main() -> int {
    let a = sc_det_schedule(99, [3, 3, 3]);
    let b = sc_det_schedule(99, [3, 3, 3]);
    if len(a) != 9 { return 1; }
    let mut counts: [int] = [0, 0, 0];
    let mut i = 0;
    while i < 9 {
        if a[i] != b[i] { return 2; }
        counts[a[i]] = counts[a[i]] + 1;
        i = i + 1;
    }
    if counts[0] != 3 || counts[1] != 3 || counts[2] != 3 { return 3; }
    println("sched", a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], a[8]);
    return 42;
}
"""

STALE = """
fn main() -> int {
    let h = atomic_new(1);
    let f = atomic_free(h);
    println("v", atomic_load(h));
    return 42;
}
"""

WRONG_KIND = """
fn main() -> int {
    let ch = chan_new(1);
    println("v", atomic_load(ch));
    return 42;
}
"""


def run(args, cwd=ROOT, timeout=180):
    env = dict(os.environ)
    env["QASIDA_COMPILER"] = "python"
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, timeout=timeout, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILURES.append(name)
    return ok


def build(td, name, prog, extra=None):
    path = os.path.join(td, name + ".fg")
    with open(path, "w") as f:
        f.write(prog)
    out = os.path.join(td, name)
    r = run(FORGE + ["build", path, "-o", out] + (extra or []))
    if r.returncode != 0:
        check(f"build {name}", False, r.stderr.strip()[:200])
        return None
    return out


def main():
    td = tempfile.mkdtemp(prefix="conc-")

    print("shared atomic counter (20 runs)")
    exe = build(td, "counter", COUNTER)
    if exe:
        good = 0
        for _ in range(20):
            r = subprocess.run([exe], capture_output=True, text=True,
                               timeout=30, check=False)
            if r.returncode == 42 and "total 4000" in r.stdout:
                good += 1
        check("counter exact 4000, 20/20", good == 20, f"good={good}/20")

    print("bounded channel producer/consumer")
    exe = build(td, "channel", CHANNEL)
    if exe:
        good = 0
        for _ in range(5):
            r = subprocess.run([exe], capture_output=True, text=True,
                               timeout=30, check=False)
            if r.returncode == 42:
                good += 1
        check("channel exact sequence, 5/5", good == 5, f"good={good}/5")

    print("deterministic gate replay")
    seqs = {}
    for seed in ("12345", "12345", "777"):
        exe = build(td, f"det{seed}_{len(seqs)}", DET.replace("SEED", seed))
        if not exe:
            continue
        r = subprocess.run([exe], capture_output=True, text=True,
                           timeout=30, check=False)
        seq = tuple(line.split()[1] for line in r.stdout.splitlines()
                    if line.startswith("chunk "))
        check(f"det seed={seed} rc=42, 20 chunks",
              r.returncode == 42 and len(seq) == 20,
              f"rc={r.returncode} n={len(seq)}")
        seqs.setdefault(seed, []).append(seq)
    if len(seqs.get("12345", [])) == 2:
        check("same seed replays identical interleaving",
              seqs["12345"][0] == seqs["12345"][1],
              " ".join(seqs["12345"][0]))
    if seqs.get("777") and seqs.get("12345"):
        check("different seed, different interleaving",
              seqs["777"][0] != seqs["12345"][0])

    print("structured.fg seeded schedule harness")
    exe = build(td, "sched", SCHEDULE)
    if exe:
        r = subprocess.run([exe], capture_output=True, text=True,
                           timeout=30, check=False)
        check("sc_det_schedule deterministic + complete",
              r.returncode == 42, r.stdout.strip())

    print("runtime handle traps")
    for name, prog, needle in (("stale", STALE, "not live"),
                               ("wrongkind", WRONG_KIND, "not live")):
        exe = build(td, name, prog)
        if exe:
            r = subprocess.run([exe], capture_output=True, text=True,
                               timeout=30, check=False)
            check(f"{name} handle traps",
                  r.returncode != 0 and needle in (r.stdout + r.stderr),
                  f"rc={r.returncode}")

    print("checker rejections")
    bad = [
        ("arity", "fn main() -> int { let h = atomic_new(1, 2); return 0; }",
         "atomic_new() takes 1 int argument(s)"),
        ("type", "fn main() -> int { let h = chan_new(\"x\"); return 0; }",
         "chan_new() takes 1 int argument(s)"),
        ("freestanding",
         "fn main() -> int { let h = atomic_new(1); return atomic_load(h); }",
         "needs the hosted runtime"),
    ]
    for name, prog, needle in bad:
        path = os.path.join(td, f"bad_{name}.fg")
        with open(path, "w") as f:
            f.write(prog + "\n")
        extra = ["--freestanding"] if name == "freestanding" else []
        r = run(FORGE + ["check", path] + extra)
        check(f"reject {name}",
              r.returncode != 0 and needle in (r.stdout + r.stderr),
              (r.stdout + r.stderr).strip()[:160])

    print("wasm rejection by name")
    path = os.path.join(td, "wasm.fg")
    with open(path, "w") as f:
        f.write("fn main() -> int { let h = atomic_new(1);"
                " return atomic_load(h); }\n")
    r = run(FORGE + ["emit-wasm", path])
    check("wasm rejects atomic_new by name",
          r.returncode != 0 and "atomic_new" in (r.stdout + r.stderr),
          (r.stdout + r.stderr).strip()[:160])

    print("sanitizer probe (emitted C)")
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc:
        for san in ("address", "thread"):
            for name, prog in (("counter", COUNTER), ("channel", CHANNEL)):
                path = os.path.join(td, f"san_{name}.fg")
                with open(path, "w") as f:
                    f.write(prog)
                r = run(FORGE + ["emit", path])
                if r.returncode != 0:
                    check(f"{san} emit {name}", False, r.stderr[:160])
                    continue
                cpath = os.path.join(td, f"san_{name}.c")
                with open(cpath, "w") as f:
                    f.write(r.stdout)
                exe = os.path.join(td, f"san_{name}_{san}")
                r = subprocess.run(
                    [cc, f"-fsanitize={san}", "-g", "-O1", cpath,
                     "-o", exe, "-lm", "-lpthread"],
                    capture_output=True, text=True, timeout=180, check=False)
                if r.returncode != 0:
                    print(f"  SKIP {san} {name}: toolchain cannot build "
                          f"({r.stderr.strip()[:120]})")
                    continue
                cmd = [exe]
                if san == "thread" and shutil.which("setarch"):
                    # TSan shadow mapping vs high-entropy ASLR:
                    # disabling ASLR for the child lets it start.
                    cmd = ["setarch", os.uname().machine, "-R", exe]
                r = subprocess.run(cmd, capture_output=True, text=True,
                                   timeout=60, check=False)
                if "unexpected memory mapping" in r.stderr:
                    # TSan vs this VM's ASLR layout: the runtime
                    # itself cannot start, unrelated to the program.
                    print(f"  SKIP {san} {name}: TSan cannot map "
                          "shadow memory in this environment")
                    continue
                check(f"{san} clean: {name}",
                      r.returncode == 42
                      and "Sanitizer" not in (r.stdout + r.stderr),
                      f"rc={r.returncode} {r.stderr.strip()[:160]}")
    else:
        print("  SKIP sanitizers: no cc")

    hosted = os.environ.get("QASIDA_HOSTED_BIN")
    if hosted and os.path.exists(hosted):
        print("hosted compiler (QASIDA_HOSTED_BIN)")
        path = os.path.join(td, "counter.fg")
        out = os.path.join(td, "counter_hosted")
        r = subprocess.run([hosted, "build", path, "-o", out],
                           cwd=ROOT, capture_output=True, text=True,
                           timeout=300, check=False)
        ok = r.returncode == 0
        if ok:
            rr = subprocess.run([out], capture_output=True, text=True,
                                timeout=30, check=False)
            ok = rr.returncode == 42 and "total 4000" in rr.stdout
        check("hosted builds + runs counter exact", ok,
              (r.stdout + r.stderr).strip()[:200])
    else:
        print("  SKIP hosted: QASIDA_HOSTED_BIN not set")

    print(f"{'FAIL' if FAILURES else 'PASS'}: "
          f"{len(FAILURES)} failure(s) {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
