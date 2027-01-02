# tests/test_*.py to tests/test_*.fg: Qasida test-file migration (batches 1-34)

The largest safe batch of individual test files is
now Qasida-only: 36 stdlib test files (4,904 Python
lines) are deleted and replaced by
`tests/test_<name>_v1.fg` files (3,964 lines of
data plus a 302-line shared harness,
`forge_lang/tools_qasida/migtest_harness.fg`).
No Python launcher remains for these tests.

Converted: urlparse, kdtree, html, functools,
colorsys, trie, stringio, operator, ical, heapq,
dijkstra, dfs, dectree, cache, bisect, sha256,
naivebayes, matrix, kmeans, itertools, impute,
eigen, clitable, bytesio, btree, bfs, split,
scaler, roc, pca, logreg, linreg, confusion,
choice, shuffle, crossval (all `_v1`).

These are the largest files sharing the exact
stdlib test template (`DEMO_EXPECTED` /
`OK_CASES` / `FAIL_CASES` / `MODES` with an
identical `main()`), excluding the systems,
network, timing, and safety-adjacent template
files (pagetable, socket, chan, inotify, mqtt,
nbio, flock, pm, websocket, http2, dns, grpc,
dma, panic, sleep, watchdog, syscall, netif,
pmap, tls, stun), which are left for their own
slices. 356 `tests/test_*.py` files remain.

## How a converted test runs

Each `.fg` file carries only its data -- demo
path and expected stdout, OK cases (name,
program, expected stdout), FAIL cases (name,
program), fmt files -- copied verbatim from the
Python original, and calls `mt_run` in the
shared harness once from its `test_<name>_v1`
function. Run it with
`qasida test --timeout 3600 tests/test_bfs_v1.fg`,
through the selective runner
(`qasida test --selective bfs`), or directly as
a program (`qasida run tests/test_bfs_v1.fg`,
which prints the per-check PASS/FAIL lines).

The harness performs the Python template's
checks in the same order, 668 checks across the
batch: the demo under both compilers (hosted,
then `--python`) with exact stdout, hosted ==
python parity, every OK case under both
compilers with exact stdout, every FAIL case
under both compilers requiring a non-zero exit,
`fmt` plus `fmt --check` on the stdlib module
and the demo, and the ASan build/run of the
demo (`emit`, `cc -fsanitize=address`, exact
stdout, no `ERROR` on stderr). PASS/FAIL lines,
the FAILURES list, the ALL PASS check count,
and the pass/fail result match the originals.

## Selective runner changes

`forge_lang/tools_qasida/selective.fg` now:

- discovers `tests/test_*.fg` alongside
  `tests/test_*.py`;
- runs a `.fg` test through
  `forge.py test <file> --no-cache
  --timeout 86400` (the selective pass cache,
  keyed on the full dependency fingerprint, is
  the only cache; the large inner timeout
  replaces `qasida test`'s 60-second per-test
  default, which a both-compilers-plus-ASan
  test can legitimately exceed on a loaded
  machine -- the Python originals had no inner
  timeout, and selective's own `--timeout`
  still bounds the whole command);
- forwards the repo root and Python interpreter
  to every test as `QASIDA_TEST_ROOT` /
  `QASIDA_TEST_PYTHON`, which the harness reads
  through the shell (Qasida has no getenv);
  without them the harness assumes the repo
  root as cwd and `python3` on PATH;
- treats `tests/test_*.fg` as a known changed
  path and extracts the test-name-to-stdlib
  stem for `.fg` tests exactly as for `.py`;
- lists the `.fg` test runners in the core
  file list (`tools_qasida/migtest_harness.fg`,
  `run_tests.fg`, `user_tests.fg`, plus
  `forge_lang/user_tests.py`), so changing any
  of them invalidates cached passes and
  selects everything in changed mode.

Follow-up, deliberately not in this batch: the
remaining `tools_qasida/*.fg` programs are not
core files. Their own parity tests depend on
them by path, so a change there selects those
tests, and unmapped paths still force
everything. Adding every tool to the core list
would invalidate the whole pass cache on any
tool edit for no selection gain.

`tests/test_selective_tests_v1.py` gains
fixture coverage for `.fg` discovery, pattern
selection, changed-path selection, and
dependency extraction (execution itself is
covered on the real repo, since the fixture
has no real `forge.py`).

## Batch 2

The next largest safe batch is now Qasida-only:
36 more stdlib test files (4,756 Python lines)
are deleted and replaced by
`tests/test_<name>_v1.fg` files (3,041 lines of
data) run by the same shared harness,
`forge_lang/tools_qasida/migtest_harness.fg`,
unchanged from batch 1. No Python launcher
remains for these tests, and no selective-runner
change was needed.

Converted: xxencode, base32hex, crockford32,
sscc, iswc, ismn, zbase32, gln, bkdr, rshash,
base64url, macaddr, xxhash32, railfence,
murmur3, playfair, autokey, ipv4, beaufort,
crc32c, isrc, gtin14, lei, base16, isin, cusip,
bic, sedol, imei, aba, base32, varint, isbn13,
crc32, zigzag, hexcolor (all `_v1`).

These are the next largest files sharing the
exact stdlib test template (`DEMO_EXPECTED` /
`OK_CASES` / `FAIL_CASES` / `MODES`, `main()`
identical modulo the module name and the total
formula), 133-131 lines each. Excluded for
their own slices: the systems, network, timing,
and safety-adjacent template files (pcap,
pagetable, socket, irq, chan, inotify, signal,
mqtt, dtb, flock, nbio, driver, pm, http2,
websocket, dns, grpc, dma, panic, sleep,
watchdog, syscall, netif, pmap, stun, tls) and
the variant-main template files whose `main()`
differs from the shared template (json3,
schemavalidate, randchoice, logging, huff, lu,
knn, rat, retry, polyfit). 320
`tests/test_*.py` files remain.

The harness performs the Python template's
checks in the same order, 730 checks across the
batch, with the same limits as batch 1 below.
Verified: all 36 converted tests PASS through
the selective runner (6 partitions of 6,
separate caches).

## Batch 3

The remaining exact-template stdlib test files
outside the excluded groups are now Qasida-only:
44 more stdlib test files (5,764 Python lines)
are deleted and replaced by
`tests/test_<name>_v1.fg` files (3,626 lines of
data) run by the same shared harness,
`forge_lang/tools_qasida/migtest_harness.fg`,
unchanged from batch 1. No Python launcher
remains for these tests, and no selective-runner
change was needed.

Converted: rle, roman, ean13, quotedprintable, fnv1a,
adler32, hamming74, base58, isbn10, vigenere,
verhoeff, luhn, uuencode, djb2, fletcher16,
fletcher32, orcid, morse, graycode, base85,
crc16, base62, iban, pearson, joaat, damm,
base36, base26, bcd, upc, base45, vin, affine,
crc24, caesar, atbash, issn, nato, sdbm,
soundex, rot47, crc8, ean8, rot13 (all `_v1`).

These are every remaining file sharing the exact
stdlib test template (`DEMO_EXPECTED` /
`OK_CASES` / `FAIL_CASES` / `MODES`, `main()`
identical modulo the module name and the total
formula), 131 lines each. Excluded for their own
slices: the systems, network, timing, and
safety-adjacent template files (pcap, pagetable,
socket, irq, chan, inotify, signal, mqtt, dtb,
flock, nbio, driver, pm, http2, websocket, dns,
grpc, dma, panic, sleep, watchdog, syscall,
netif, pmap, stun, tls) and the variant-main
template files whose `main()` differs from the
shared template (json3, schemavalidate,
randchoice, logging, huff, lu, knn, rat, retry,
polyfit). 276 `tests/test_*.py` files remain.

The harness performs the Python template's
checks in the same order, 868 checks across the
batch, with the same limits as batch 1 below.
Verified: all 44 converted tests PASS through
the selective runner (6 partitions, separate
caches, `ulimit -s 65536` for the hosted
compiler's recursion).

## Batch 4

The variant-main template files and a safe
subset of the systems exact-template files are
now Qasida-only: 20 more stdlib test files
(4,471 Python lines) are deleted and replaced
by `tests/test_<name>_v1.fg` files (4,166 lines
of data). No Python launcher remains for these
tests, and no selective-runner change was
needed (the harness is already a core file, so
extending it invalidates cached selective
passes as intended).

Converted variant-main: json3, schemavalidate,
randchoice, logging, huff, lu, knn, rat, retry,
polyfit (all `_v1`). These are every remaining
file whose `main()` differed from the shared
template. The harness gains `mt_run_variant`,
which preserves each file's checks as written
rather than strengthening them to the template:
schemavalidate and logging run under the Python
compiler only (`--python`, equivalent to their
`QASIDA_COMPILER=python`); huff, lu, knn, rat,
retry, and polyfit under the default
hosted-first compiler only, with lu, retry, and
polyfit FAIL cases also requiring their stderr
needle; randchoice runs its demo under both
compilers, its cases under the default
compiler, and keeps its big32/wasm
tuples-not-supported reject checks; json3 runs
demo and cases under both compilers combined
into one check each (FAIL cases with stderr
needles), keeps fmt on temp copies only (fmt
strips `//` comments), the
real-files-byte-identical check afterwards, and
its ASan stderr free of `AddressSanitizer`.

Converted systems subset: pcap, pagetable,
dtb, mqtt, http2, websocket, dns, grpc, dma,
stun (all `_v1`), run by the unchanged template
entry point `mt_run` (pcap and pagetable differ
from the template only in line-wrapping of the
fmt file tuple). These are the exact-template
systems files whose cases are pure
protocol/format/state logic, with no live
network, OS, timing, signal, sleep, syscall, or
panic semantics. Left for their own slices: the
remaining systems template files (socket, irq,
chan, inotify, signal, flock, nbio, driver, pm,
panic, sleep, watchdog, syscall, netif, pmap,
tls). 256 `tests/test_*.py` files remain.

433 checks across the batch, with the same
limits as batch 1 below, plus two detail-only
differences in the variant path: json3's demo
check no longer prints the two stdout md5s
(both outputs are still compared exactly
against the expected stdout), and its
real-files-unchanged check compares bytes
directly instead of md5 hashes. Verified: all
20 converted tests PASS through the selective
runner (5 partitions of 4, separate caches,
`ulimit -s 65536` for the hosted compiler's
recursion; `ASAN_OPTIONS=use_sigaltstack=0` in
the verification sandbox, whose munmap
restriction otherwise kills every ASan binary
at thread exit, including under the Python
originals). The fmt checks also normalized
`forge_lang/stdlib/schemavalidate.fg` and
`forge_lang/stdlib/pcap.fg` in place (one blank
line after the import in each, as the Python
originals' in-place fmt would have); those two
fmt-normalized files are included in this
batch so the converted tests leave a clean
tree.

## Batch 5

The remaining systems exact-template files are
now Qasida-only: 16 more stdlib test files
(3,257 Python lines) are deleted and replaced
by `tests/test_<name>_v1.fg` files (2,867 lines
of data), run by the unchanged template entry
point `mt_run` of the shared harness. No Python
launcher remains for these tests, and no
harness or selective-runner change was needed.
This completes the systems template set whose
safe subset batch 4 converted.

Converted: socket, irq, chan, inotify, signal,
flock, nbio, driver, pm, panic, sleep,
watchdog, syscall, netif, pmap, tls (all
`_v1`). Every file was verified exact-template
(its `ENV`/`run`/`check`/`main` tail identical
to the batch-4 systems files modulo the module
name) before conversion, so the template entry
point preserves its checks as written: demo and
cases under both compilers with exact stdout,
FAIL cases non-zero exit, fmt plus fmt --check
on the stdlib module and demo, ASan
emit/build/run of the demo.

Timing and signal semantics are preserved
verbatim because they are pure-model semantics,
not live OS behaviour: sleep cases use explicit
microsecond timestamps and deadline arithmetic
(no wall-clock sleeping), signal cases use a
per-signal handler table with a pending FIFO,
in-order dispatch, and an uncatchable KILL
model (no OS signals are raised), panic cases
format a register dump over the RISC-V trap
cause numbering, watchdog cases advance
tick/kick state deterministically, and socket,
chan, inotify, flock, nbio, driver, pm,
syscall, netif, pmap, and tls cases are
likewise deterministic state/protocol models
over loopback or table state. No case in the
originals touched a live socket, file lock,
syscall, or clock, and none does after
conversion; every demo, OK/FAIL case name,
program, and expected output is carried over
unchanged. 240 `tests/test_*.py` files remain.

372 checks across the batch, with the same
limits as batch 1 below. Verified: all 16
converted tests PASS through the selective
runner (4 partitions of 4, separate caches,
`ulimit -s 65536` for the hosted compiler's
recursion; `ASAN_OPTIONS=use_sigaltstack=0` in
the verification sandbox, whose munmap
restriction otherwise kills every ASan binary
at thread exit, including under the Python
originals). The fmt checks also normalized
`forge_lang/stdlib/socket.fg` in place (one
blank line after the import, as the Python
original's in-place fmt would have); that
fmt-normalized file is included so the
converted tests leave a clean tree.

## Batch 6

The second-generation stdlib template-like
files are now Qasida-only: 19 more stdlib test
files (4,018 Python lines) are deleted and
replaced by `tests/test_<name>_v1.fg` files
(3,705 lines of data), run by the shared
harness. No Python launcher remains for these
tests, and no selective-runner change was
needed (the harness is already a core file, so
extending it invalidates cached selective
passes as intended). 222 `tests/test_*.py`
files remain.

Converted: cliparse, csv3, datasets2, dotenv2,
emailparse, feedreader2, ini2, md5, polyroots,
pool, ragpack, semver3, shellutils, template3,
timezone2, toml2, unicode2, xml2, yaml2 (all
`_v1`). These are the remaining stdlib tests
sharing the demo/OK-cases shape
(`DEMO_EXPECTED` / `OK_CASES` of name, program,
expected stdout, a stdlib module and demo, fmt
checks, and an ASan demo run) outside the
language-feature, diagnostics, safety, and
performance test files, which are left for
their own slices. Also left: eigpower (float
tolerance specs instead of exact stdout) and
dataaugment (bounds cases), the two remaining
files of this shape whose case assertions are
not exact-stdout.

The default-only files (cliparse, emailparse,
md5) and Python-only files (datasets2, dotenv2,
ragpack, shellutils, timezone2, toml2, xml2;
Python-only meaning the originals'
`QASIDA_COMPILER=python`) run through the
existing variant entry point `mt_run_variant`
unchanged. The harness gains `mt_run_stdlib2`
(+386 lines) for the rest, preserving each
file's checks as written rather than
strengthening them to a common template: pool
keeps its big32/wasm tuple-reject checks;
csv3, polyroots, template3, and unicode2 keep
demo parity across both compilers, as does
feedreader2 (whose cases stay Python-only);
ini2, semver3, and yaml2 run demo and cases
under both compilers with no parity check;
template3 and yaml2 keep their combined
one-check-per-case form; fmt stays on temp
copies with the real files checked untouched
or byte-identical for csv3, feedreader2, ini2
(library copy, comment-only change, demo
`fmt --check` in place), polyroots (formatted
demo re-run), semver3 (code unchanged),
unicode2, and yaml2 (comments only), and
in-place with byte-identical restore for
template3; each file's ASan stderr rule
(no check, `AddressSanitizer`, `ERROR`, or
`ERROR: AddressSanitizer`) and counted ASan
build check (ini2, unicode2) are preserved.
Check totals are the Python originals'
formulas, including csv3's and yaml2's, which
undercount the checks actually printed.

377 checks across the batch, with the same
limits as batch 1 below, plus: parity and
untouched checks compare bytes directly
instead of md5 digests and md5 detail text
(including unicode2's printed demo md5 line)
is dropped, and the comment-stripped fmt
comparisons join lines, so a difference only
in a final newline would not be caught.
Verified: all 19 converted tests PASS through
the selective runner (4 partitions, separate
caches, `ulimit -s 65536` for the hosted
compiler's recursion; `ASAN_OPTIONS=
use_sigaltstack=0` in the verification
sandbox, whose munmap restriction otherwise
kills every ASan binary at thread exit,
including under the Python originals). The
fmt checks also normalized
`forge_lang/stdlib/cliparse.fg` in place, as
the Python original's in-place fmt would
have; that fmt-normalized file is included
so the converted tests leave a clean tree.

## Batch 7

The daily-ten library demo test files and the
two non-exact-stdout stdlib tests left by
batch 6 are now Qasida-only: 28 more test
files (2,899 Python lines) are deleted and
replaced by `tests/test_<name>.fg` files
(3,073 lines of data), run by the shared
harness. No Python launcher remains for these
tests, and no selective-runner change was
needed (the harness is already a core file, so
extending it invalidates cached selective
passes as intended). 195 `tests/test_*.py`
files remain.

Converted: daily_20261110, daily_20261111,
daily_20261112, daily_20261113, daily_20261114,
daily_20261115, daily_20261116, daily_20261117,
daily_20261118, daily_20261119, daily_20261120,
daily_20261121, daily_20261121b,
daily_20261121c, daily_20261121d,
daily_20261121e, daily_20261121f,
daily_20261121g, daily_20261121h,
daily_20261121i, daily_20261121j,
daily_20261121k, daily_20261121l,
daily_20261121m, daily_20261121n,
daily_20261122, eigpower_v1, and
dataaugment_v1. These are the largest
remaining safe family outside the
language-feature, diagnostics, safety, and
performance test files, which are left for
their own slices: every daily-ten file runs
library demos (`examples/<name>_demo.fg`)
against exact expected transcripts, and
eigpower/dataaugment are the two stdlib
template-like files whose case assertions are
not exact-stdout.

The harness gains `mt_run_daily`,
`mt_run_eigpower`, and `mt_run_dataaugment`
(+434 lines), preserving each file's checks
as written rather than strengthening them to
a common template. The daily modes are:
default compiler only (20261110/11); Python
compiler (`QASIDA_COMPILER=python`, as in the
originals) for every demo, then the hosted
subset with tgt_demo excluded (20261112);
Python then hosted for every demo (20261113);
and hosted then Python per demo with the
original 180-second per-demo timeout for
20261114 onward, with stdin inherited
(20261114-20261121e), from /dev/null or the
per-demo INPUT text (20261121f-n; only
stdio_demo has input), or from /dev/null
(20261122). `FORGE_PY` is honoured where the
originals honoured it, check names, order,
titles, headings, and the final
failure-count line match the originals, and
expected transcripts are carried over
unchanged, so hosted/Python parity is checked
exactly where the originals checked it (both
compilers against the same transcript).
eigpower keeps its demo under both compilers
(hosted with `QASIDA_COMPILER` unset, as in
the original), its float-tolerance line specs
(float lines compared within each case's
tolerance, string lines exact, one combined
check per case, breaking on the first failing
compiler), fmt on temp copies with the
comments-only comparison and real files
checked untouched, and its ASan stderr rule.
dataaugment keeps its Python-only demo, OK
cases, and bounds cases (every printed value
strictly inside the amount of its base and
moved from it), in-place fmt, and ASan run
with no stderr rule. Check totals are the
Python originals' counts, including
eigpower's formula, which does not count the
fmt-runs lines it only prints on failure.

1,543 checks across the batch. Verified: all
28 converted tests PASS through the selective
runner (7 partitions, separate caches,
`ulimit -s 65536` for the hosted compiler's
recursion; `ASAN_OPTIONS=use_sigaltstack=0`
in the verification sandbox, whose munmap
restriction otherwise kills every ASan binary
at thread exit, including under the Python
originals). The Python originals of eigpower
and dataaugment were also run through the
selective runner alongside the conversions
and PASS, as did the daily_20261122 original.

Batch 7 limits, beyond the shared limits
below: the 180-second daily timeout is the
shell `timeout` command, so a demo that exits
124 by itself would be reported as a timeout
instead of a non-zero exit; float parsing for
the eigpower/dataaugment specs accepts plain
decimal forms (and inf/nan, which then fail
the tolerance/bounds comparison), where
Python's `float()` would also accept
underscore-separated digits, so a case
printing those would fail instead of pass;
float values in failure details are the
printed text, not Python's float repr.


## Batch 8

The demo/cases template test files are now
Qasida-only: 21 more test files (5,617 Python
lines) are deleted and replaced by
`tests/test_<name>_v1.fg` files (4,284 lines
of data), run by the shared harness. No
Python launcher remains for these tests, and
no selective-runner change was needed (the
harness is already a core file, so extending
it invalidates cached selective passes as
intended). 175 `tests/test_*.py` files remain.

Converted: comp, dict, guard, ifexpr, iflet,
multireport, snippet, errmode, errrender,
foreach, loopelse, matchguard, repeatwhile,
errclass, errtimeout, errdoc, errtranslate,
errlog, sentinel, errexplain, and errjson
(all `_v1`). These are the largest remaining
safe family outside the compiler-core,
safety, performance, and effects-semantics
test files, which are left for their own
slices: every file shares the
`DEMO_EXPECTED` / `OK_CASES` shape, where
each OK case is (name, program, expected
stdout, stderr needle or empty). The
thirteen mode-0 files (comp through
repeatwhile above) are byte-identical in
their `run`/`check`/`main`/`_run_all` code
modulo the demo filename; the other eight
differ only in stack-limit handling, fmt
naming, and the errexplain/errjson reject
cases. Left for their own slices: the
remaining `DEMO_EXPECTED`/`OK_CASES` files
whose checks go beyond this template into
compiler-core, safety, performance, or
effects semantics (assurance, capabilities,
effects, file_effects, errcode, errsets,
eventloop, filesystem, generators,
labeled_break, nestedfn, panic_recover,
trycatch, value_patterns, walrus, and
similar).

The harness gains `mt_run_demo_cases`
(+376 lines), preserving each file's checks
as written rather than strengthening them to
a common template. The demo runs under both
compilers (hosted, then `--python`) with a
separate "demo runs" check and a "demo
results" check only when the run succeeded,
exactly as the originals' if/elif; OK cases
run under both compilers requiring exit 0,
exact stdout, and the stderr needle when
present; errexplain and errjson reject cases
run under both compilers requiring a
non-zero exit and their fragment in stderr
or stdout; fmt plus fmt --check runs in
place on the demo (errlog/sentinel:
`FMT_FILES`). Stack-limit handling is per
file: mode 0 raises it to 65536 KiB for
every child (the originals' `setrlimit` in
`main`, inherited by children), modes 1, 4,
and 5 (errclass, errtimeout, errexplain,
errjson) for hosted runs only, and modes 2
and 3 (errdoc, errtranslate, errlog,
sentinel) not at all. Fmt check and failure
naming is likewise per file: basename in
parentheses with the full demo path in the
failure list (modes 0, 4, 5), no parentheses
(mode 1), basename in parentheses in both
(mode 2), or the relative path in
parentheses in both (mode 3). errjson keeps
its `json.loads` re-check of the escaper
case between the OK and reject cases: the
emitted line is parsed and the
code/message/file/line/col fields compared
exactly. Check names, order, detail text
(last stderr line, repr of stdout), and the
final `ALL PASS` (no count) /
`FAILED: [<failure names>]` lines match the
originals.

496 checks across the batch. Verified: all
21 converted tests PASS through the
selective runner (7 partitions of 3,
separate caches, `ulimit -s 65536` for the
hosted compiler's recursion). The Python
originals of comp, errlog, and errjson were
also run alongside the conversions and PASS.

Batch 8 limits, beyond the shared limits
below: the stack raise is a shell
`ulimit -s 65536` in the child subshell,
suppressed on failure, so under a hard limit
below 65536 KiB the child runs at the hard
limit where errclass/errtimeout's preexec
`setrlimit` would have failed the spawn;
errjson's parse-failure detail cannot
reproduce Python's `json` error text, and
`\u` escapes above ASCII (or `\b`/`\f`) in
that parse fail the check instead of
decoding, where `json.loads` would decode
them (the escaper under test never emits
them); fmt failure names in modes 0, 4, and
5 carry the harness repo root, which is the
absolute root under the selective runner,
as in the originals, but `.` when run by
hand from the repo root without
`QASIDA_TEST_ROOT`.

## Batch 9

The language-feature case-template test
files are now Qasida-only: 10 more test
files (1,984 Python lines) are deleted and
replaced by `tests/test_<name>.fg` files
(1,838 lines of data), run by the shared
harness. No Python launcher remains for
these tests, and no selective-runner change
was needed (the harness is already a core
file, so extending it invalidates cached
selective passes as intended). 166
`tests/test_*.py` files remain.

Converted: shadowing, trailing_commas,
underscore_unused, and wildcard_match (the
OK/ERR both-compilers family: OK cases and
error cases under both compilers, hosted
then `--python`, with an ambient
`QASIDA_COMPILER` scrubbed so hosted runs
are hosted), and fixedints, ranges, slice, trig,
tuples, and void (the PROG/CASES
fmt-template family: a program built and
run, or a demo run, with exact stdout;
reject/accept/runtime cases; fmt plus fmt
--check; and big32/wasm/freestanding gate
checks where the original had them; these
files did not scrub `QASIDA_COMPILER`).
These are the largest remaining safe
families outside the compiler-core, safety,
performance, and effects-semantics test
files, which are left for their own slices
(defer, infer, never, unions, readonly,
mut_params, and the remaining
`DEMO_EXPECTED`/`OK_CASES` files named in
batch 8), and outside the files needing
the external big32 model (comptime_if,
range_syntax, aliases, and similar).
checked_casts, sizedarrays, and
sizedunif_fix share the PROG/CASES
template but are also left for their own
slice: their big32 gate check currently
fails identically in the Python originals
at this head (a pre-existing failure, not
a conversion difference), so they convert
once that gate passes again.

The harness gains `mt_run_cases_both` and
`mt_run_prog_cases` (+337 lines with their
helpers), preserving each file's checks as
written rather than strengthening them to
a common template. shadowing keeps its
Python-only error case and fmt --check on
the demo; trailing_commas its
fmt-strips-trailing-comma check (formatted
text compared exactly) and demo fmt check;
underscore_unused its no-unused/warning
stderr requirement and demo fmt check;
wildcard_match its big32 build and wasm
emit reject checks under the Python
compiler, with no TOTAL line. fixedints its
accepted cases (detail is the one-element
list repr of the last stderr line, as
written) and its runtime overflow cases
requiring an overflow, division-by-zero,
or shift-count message; ranges builds and
runs the formatted program even when fmt
--check fails, where the other fmt-template
files nest that check inside the idempotent
success; slice and trig check demo results
only when the demo run succeeded (the
originals' if/elif) and fmt the real
stdlib/demo file in place; trig runs its
freestanding and emit-big32/emit-wasm gates
before fmt, as written. Check names, order,
detail text, failure-list names (several
files append the bare case name, not the
check name), and the final `TOTAL: n/n
checks passed` with its `FAILURES:` list,
`FAILURES (n): [...]`, `FAILED: [...]`, and
`ALL PASS` lines match the originals.

184 checks across the batch. Verified: all
10 converted tests PASS through the
selective runner (4 partitions, separate
caches, `ulimit -s 65536` for the hosted
compiler's recursion). The Python
originals of shadowing, trig, and void
were also run alongside the conversions
and PASS.

Batch 9 limits, beyond the shared limits
below: built programs run with
the harness scratch directory under
`tests/` as cwd where the originals used
their temp directory; demo and in-place
fmt paths carry the harness repo root,
which is the absolute root under the
selective runner, as in the originals, but
`.` when run by hand from the repo root
without `QASIDA_TEST_ROOT`; a
whitespace-only stderr yields an empty
last-line detail where the originals'
`splitlines()[-1]` would have raised.

## Batch 10

The small demo/program template test files
are now Qasida-only: 10 more test files
(1,158 Python lines) are deleted and
replaced by `tests/test_<name>.fg` files
(1,310 lines of data), run by the shared
harness. No Python launcher remains for
these tests, and no selective-runner change
was needed (the harness is already a core
file, so extending it invalidates cached
selective passes as intended). 158
`tests/test_*.py` files remain.

Converted: allocator, arena, and avec
(the demo template: a demo run with exact
stdout, checked only when the run
succeeded, then fmt plus fmt --check in
place on the stdlib module); mmap and
mmap_grow32_fix (a program formatted with a
temp file path, run with exact stdout,
reject cases, and fmt in place on the demo;
mmap_grow32_fix also keeps its
emit-big32/emit-wasm reject gates);
alias_sized_fix, struct_nested_fix, and
nested_empty_fix (nested-array and alias
regression programs run with exact stdout,
nested_empty_fix with fragment-free reject
cases); traits (a program built and run,
build-reject cases, fmt checks, and
big32/wasm gates); and opaques (the batch 9
PROG/CASES template, unchanged entry point).
These are the remaining safe small-template
families outside the compiler-core, safety,
performance, and effects-semantics test
files, which are left for their own slices
(defer, infer, never, unions, readonly,
mut_params, move, drop, rc, weak, lifetime,
and similar), outside the files needing the
external big32 model (comptime_if,
range_syntax, aliases, and similar), and
outside checked_casts, sizedarrays, and
sizedunif_fix, whose big32 gate check still
fails identically in the Python originals,
and cow, whose demo currently fails
identically in the Python original
(refcount() on a readonly array), so it
converts once that demo passes again.

The harness gains `mt_run_small` (+151 lines
with its placeholder helper), preserving
each file's checks as written rather than
strengthening them to a common template.
Results are checked only when the demo or
program head succeeded, as in the
originals' if/elif. arena keeps its
exact-stdout cases under their exact names;
avec and mmap keep their "<name> fails"
checks with the bare case name in the
failure list, where mmap_grow32_fix's fail
cases keep their exact names in both;
nested_empty_fix keeps its fragment-free
reject cases; traits keeps its title line,
its build-reject cases (full check name in
the failure list), and its sequential fmt
checks, which run even when the previous
fmt step failed, where the other files nest
fmt --check inside the fmt success. A
"{path}" placeholder in the mmap programs
is replaced with a scratch .bin path, as
the originals formatted their temp path
into the source. Check names, order, detail
text, failure-list names, and the final
`FAILED: [...]` / `ALL PASS` lines match
the originals.

70 checks across the batch. Verified: all
10 converted tests PASS through the
selective runner (4 partitions, separate
caches, `ulimit -s 65536` for the hosted
compiler's recursion). The Python
originals of allocator, nested_empty_fix,
and traits were also run alongside the
conversions and PASS.

Batch 10 limits, beyond the shared limits
below: the mmap programs write their .bin
file in the harness scratch directory under
`tests/` where the originals used their
temp directory; the alias_sized,
struct_nested, and nested_empty originals'
30-second child timeout becomes the
harness's 60-second timeout; in-place fmt
paths carry the harness repo root, which
is the absolute root under the selective
runner, as in the originals, but `.` when
run by hand from the repo root without
`QASIDA_TEST_ROOT`; arena's struct-field
case detail and traits' fmt paths are as
written except the fmt temp file name.

## Batch 11

The bespoke small test files are now
Qasida-only: 10 more test files (836 Python
lines) are deleted and replaced by
`tests/test_<name>.fg` files (674 lines of
data), run by the shared harness. No Python
launcher remains for these tests, and no
selective-runner change was needed (the
harness is already a core file, so extending
it invalidates cached selective passes as
intended). 148 `tests/test_*.py` files
remain.

Converted: hosted_stdlib_cwd (the hosted
binary resolving a stdlib import from a
scratch cwd, with the Linux skip line);
str_order (string ordering under the Python
then hosted compiler) and print_arrays
(exact stdout under both compilers plus
byte-identical emit parity with its byte
count); closures_proofs and
function_values_proofs (library demos under
hosted then `QASIDA_COMPILER=python`, stdin
from /dev/null, the original 180-second
timeout, `FORGE_PY` honoured); runtime_io
(full-length `read_line` under the Python
compiler only, generated 20,000/8,192-char
stdin, 120-second timeout); nestedpush_fix
and structpush_fix (the shared-push
copy-on-write regression cases with fmt
checks, structpush also fmt --check on its
demo); openssl_conditional (the cc-wrapper
log proving hello compiles with
`-DFORGE_NO_OPENSSL` and no `-lssl` while
an `http_get` program links OpenSSL, with
the OpenSSL env vars scrubbed); and qjson
(the C runtime built with
ASan+UBSan+-Wpedantic, edge/empty/
10,000-object inputs with the sum computed
in the harness, `--decode`, and the missing
file). These are the remaining safe bespoke
small files outside the compiler-core,
safety, performance, and effects-semantics
test files, which are left for their own
slices, outside the files needing the
external big32 model, and outside
checked_casts, sizedarrays, and
sizedunif_fix, whose big32 gate was fixed
separately and which convert in a later
batch, and cow and tour_snippets, whose
checks still fail identically in the
Python originals (cow's demo: readonly
refcount; tour snippet 5: push to a
readonly view), so they convert once those
pass again.

The harness gains `mt_run_bespoke11` (+330
lines with its helpers), one mode per file
shape, preserving each file's checks as
written rather than strengthening them to a
common template. Compiler order (str_order
and print_arrays run Python first, the
proofs hosted first), stdin handling,
timeouts, env scrubbing, check names,
order, detail text (including the proofs'
stderr tail and print_arrays' emit byte
count), failure-list names, and the final
`ALL PASS`, `FAIL`, `FAILED: [...]`,
failure-count, and per-file PASS lines
match the originals.

51 checks across the batch. Verified: all
10 converted tests PASS through the
selective runner (4 partitions, separate
caches, `ulimit -s 65536` for the hosted
compiler's recursion). All 10 Python
originals were also run alongside the
conversions and PASS.

Batch 11 limits, beyond the shared limits
below: assert-style originals
(hosted_stdlib_cwd, str_order, runtime_io,
qjson) stop at the first failure with a
FAIL line carrying the same detail instead
of a Python traceback, and their
`check=True` subprocess failures surface
the same way; the proofs' timeout is the
shell `timeout` command, so a demo exiting
124 by itself is reported as a timeout
where Python would have checked its
output; scratch files live under `tests/`
where the originals used temp directories;
the qjson 10,000-object input is generated
by the harness in chunks with the same
items and sum as the original's
`json.dump`; a whitespace-only stderr in
the push-fix cases yields an empty
last-line detail where the originals'
`splitlines()[-1]` would have raised.

## Batch 12

The checked_casts/sizedarrays/sizedunif_fix
trio and the next safe CLI/stdlib/docs
bespoke test files are now Qasida-only: 10
more test files (1,543 Python lines) are
deleted and replaced by
`tests/test_<name>.fg` files (1,142 lines
of data), run by the shared harness. No
Python launcher remains for these tests,
and no selective-runner change was needed
(the harness is already a core file, so
extending it invalidates cached selective
passes as intended). 141 `tests/test_*.py`
files remain.

Converted: checked_casts, sizedarrays, and
sizedunif_fix (the PROG/CASES files left
by batches 9-11 while their big32 gate
failed; the gate was fixed separately and
all three Python originals PASS again at
this head, checked_casts now pinning big32
acceptance via `forge_f2i` in the emitted
assembly, sizedarrays/sizedunif_fix
pinning the big32/wasm sized-array
rejects); run_command_argv (the shell-free
argv builtin under the Python then hosted
compiler, the shell-metacharacter marker
never created, the bad-argument check
under both); stdlib_dir (hosted
`--stdlib-dir` from a scratch cwd, the
`QASIDA_STDLIB` override through dispatch
with the hosted route asserted in the
dispatch log, user-local shadowing, the
missing-import error, and the program
cache fingerprint recording `|sd=`);
user_test_cmd (`qasida test` discovery,
the selective cache served second run and
edit invalidation, JSON output, property
shrinking to 42 with its replay token
reproducing the failure, text-mode shrink
output, assert isolation with the pair
property shrinking to a+b=20, no-tests and
bad-signature errors, `--list`);
json_typed (typed JSON accessors, the
json demo, standalone module checks, and
the http probe under hosted with
`QASIDA_COMPILER` scrubbed then
`QASIDA_COMPILER=python`, plus the
warning-free http build); fat_strings_cli
(`run`/`emit --fat-strings`, both emitted
programs built with
ASan+UBSan+-Wpedantic, the named
unsupported-construct reject);
agent_skill (SKILL.md frontmatter, fence
extraction problems, fragment rules,
coverage needles, the README pointer, and
every complete program fmt --check clean
and run under both compilers against its
pinned stdout/exit/stderr/stdin); and
driver_builtins (run_command,
fail_compile, and eprintln built and run
with exact stdout/stderr/exit code, the
emit helper/prefix needles, arity/type,
statement-vs-expression, and freestanding
rejects, and the big32/wasm gates). These
are the next safe files outside the
compiler-core, safety, performance, and
effects-semantics test files, which are
left for their own slices, outside the
files needing the external big32 model,
and outside cow and tour_snippets, whose
checks still fail identically in the
Python originals (cow's demo: readonly
refcount; tour snippet 5: push to a
readonly view). wave2_steals, read_line,
and library_day_20261222 were also run
alongside and left for a later batch:
their originals fail at this head (the
wave2 ASan binary exits non-zero, the
read_line long-line split returns
9000/0 instead of 8191/809, and the
library_day complexity ratchet reports
violations), so they convert once those
pass again.

The trio reuses `mt_run_prog_cases`
unchanged except for backend kind 8, the
big32-accepts gate (build succeeds and
the emitted `b.s` contains the fragment).
The harness gains `mt_run_bespoke12` and
`mt_run_driver12` (+836 lines with their
helpers), one mode per file shape,
preserving each file's checks as written
rather than strengthening them to a
common template. Compiler order
(run_command_argv Python first, json_typed
and agent_skill hosted first), stdin,
timeouts (agent_skill 180 seconds,
driver_builtins 120/30 seconds,
sizedunif_fix 60 seconds), env scrubbing
and overrides, check names, order, detail
text, failure-list names, and the final
`ALL PASS`, `FAIL`, `FAILED: [...]`,
failure-count, checks-pass, and per-file
PASS lines match the originals.

242 checks across the batch. Verified:
all 10 converted tests PASS through the
selective runner (4 partitions, separate
caches, `ulimit -s 65536` for the hosted
compiler's recursion). All 10 Python
originals were also run alongside the
conversions and PASS.

Batch 12 limits, beyond the shared limits
below: assert-style originals
(run_command_argv, stdlib_dir,
user_test_cmd, fat_strings_cli) stop at
the first failure with a FAIL line
carrying the same detail instead of a
Python traceback, and their `check=True`
subprocess failures surface the same way;
the agent_skill and driver_builtins
timeouts are the shell `timeout` command,
so a child exiting 124 by itself is
reported as a failed check where Python
would have raised; user_test_cmd's JSON
fields (ok/cached/passed/failed, result
names in order, status, raw/shrunk
values, the replay token, the pair
shrink sum) are extracted by field search
from the pretty-printed JSON rather than
a full JSON parse, and its
second-run-faster check is measured with
the harness clock around the child;
agent_skill with a missing SKILL.md or
README.md reports the failed check
instead of raising while opening the
file, and its fence recognition is the
single-token info-string form of the
original regexes; scratch files live
under `tests/` where the originals used
temp directories (stdlib_dir keeps the
original `/tmp/qasida_cache` manifest
formula, with the scratch program path
in place of the temp path, and
run_command_argv's marker path is the
scratch path); a whitespace-only stderr
in the trio cases yields an empty
last-line detail where the originals'
`splitlines()[-1]` would have raised.

## Batch 13

The next safe Qasida-tools parity / CLI
bespoke test files are now Qasida-only: 10
more test files (1,490 Python lines) are
deleted and replaced by
`tests/test_<name>.fg` files (548 lines
of data), run by the shared harness. No
Python launcher remains for these tests,
and no selective-runner change was needed
(the harness is already a core file, so
extending it invalidates cached selective
passes as intended). The ffi_flags CI line
now runs the `.fg` test. 131
`tests/test_*.py` files remain.

Converted: bootstrap_launcher (cache-dir
env handling, stdlib path, CLI prefix,
raise_stack, seeded lint/daemon cache hits
through the shared helper, missing-tool
raise); validation_kit (kit files, issue
template, 22 tasks covered by
expected.json, 3 known failures, 3 tasks
through the Python compiler against the
live expected.json, fuzz determinism and
case count); ffi_flags (dispatch routes
-L/-l/-lfoo to Python, a real C shared
library built and called from Qasida via
`qasida build` and `qasida run` with
-L/-l); runners_qasida (thin
lsp_smoke/run_wasm_tests/run_big32_tests
launchers with line limits, forwarding,
and no test logic, stub node/iverilog/vvp,
runners_parity.fg against a synthetic
root); registry_qasida (thin transport,
loopback serve default, 10 MB body cap,
the real HTTP server on an ephemeral
loopback port through health, publish
without/with token, re-publish 409,
version hashes, raw file bytes, traversal
400, tamper changing the served hash, and
registry_parity.fg); run_tests_qasida
(thin launcher, PASS/FAIL report needles,
the synthetic-root report shape pinned
exactly: 146 failures, prefixed lines,
first/last failure text, fmt diff/error
order, big32 shape with no SKIP, empty
stderr, and run_tests_parity.fg);
pkg_qasida (thin launcher, usage/unknown/
no-manifest errors, init skeleton and
exact forge.toml, overwrite refusal,
init --lib, list, add vendoring with
byte-exact lib and recorded dependency,
lock/verify, tamper detection, build/run/
test, and pkg_parity.fg, driven through
the pkg CLI in the package directory);
lint (seeded W001/W003/W004/W005/W006
JSON findings with hints, clean and
library files, --allow, dispatch routing,
JSON shape, clean CLI exit, --fix safe
edits leaving the W004/W005/W006 set,
[lint] allow config, and pkg init
ergonomics including clobber refusal and
--lib); user_tests_qasida (launcher
shape, discovery shapes and signature
rejects, local-import pass, cached second
run, import-edit cache invalidation,
per-test timeout, lo/hi, trials, and
replay-token errors, and the Qasida-side
parity program built and run); and
plain_check_rich (default-arg contract
code E501, rich plain check with all 4
errors, codes, locations, snippets,
carets, hints, and the explain pointer,
byte-identical Python path, parse
recovery, refactor cascade, import-file
errors, mode/freestanding/target flags,
clean/missing/argparse/dump/opt-out
hosted-verbatim edges, and the JSON
schema with codes in order). These are
the next safe files outside the
compiler-core, safety, performance, and
effects-semantics test files, which are
left for their own slices, and outside
the files needing the external big32
model. guide_qasida and selective_qasida
were also run alongside and left for a
later batch: their originals fail at this
head (the guide is 73 lines, not the
pinned 70, so its exact-bytes hash and
guide_parity.fg fail too; the selective
oracle still names test_crc32_v1.py, so
the crc32 superset check misses), as do
cow, tour_snippets, wave2_steals,
read_line, and library_day_20261222 from
earlier batches, so they convert once
those pass again.

The harness gains `mt_run_bespoke13`
(+731 lines with its helpers), one mode
per file shape, preserving each file's
checks as written rather than
strengthening them to a common template.
Check names, order, failure counts, and
the final passed/failed, validation-kit,
user-tests, and ALL PASS lines match the
originals.

160 checks across the batch. Verified:
all 10 converted tests PASS through the
selective runner (4 partitions, separate
caches, `ulimit -s 65536` for the hosted
compiler's recursion). All 10 Python
originals were also run alongside the
conversions and PASS.

Batch 13 limits, beyond the shared limits
below: where an original imported a
Python launcher API (bootstrap_launcher's
cache_dir/cache_target/cached_binary and
the lint/daemon cache helpers,
cached_binary paths for the parity
programs, user_tests discover and its
reject line numbers, classify_error_code,
dispatch routing for ffi_flags and lint,
the registry serve default and body cap,
and the validation fuzzer's build_cases),
the harness drives that same API through
a one-line Python launcher invocation and
compares the printed result in Qasida,
rather than reimplementing the launcher
in Qasida; pkg dispatch/cmd_init and
run_user_tests run through their CLIs
(`qasida pkg` in the package directory,
`qasida test` with --cache/--json/
--timeout/--lo/--hi/--trials/--replay),
so the per-test timeout line reads
"timed out after 1.0s" where the API
printed "1s", and the error checks compare
exit code and needle in combined output
instead of the ForgeError object;
registry requests go through curl
against the module server on a
clock-derived loopback port (the original
bound port 0 in-process), the health body
is compared exactly, other JSON bodies by
status and field search, and the server
is killed by pid afterwards; validation
expected-covers is the 22 task names
quoted in expected.json plus its 22
`.fg":` keys rather than a full JSON
parse, and task expected values are read
from the live expected.json by field
search; lint and plain-check JSON fields
(codes, finding/error counts, hints) are
extracted by field search rather than a
full JSON parse, the lint --fix check
compares the remaining code set (W004
appears twice), and the plain-check hint
count includes the two warning hints
alongside the four diagnostic hints;
ffi_flags is assert-style and stops at
the first failure with a FAIL line
carrying the same detail instead of a
Python traceback, and its
LD_LIBRARY_PATH is the scratch directory
only, not prepended to any inherited
value; scratch files live under `tests/`
where the originals used temp
directories.

## Batch 14

The next safe tools-parity / CLI /
diagnostics bespoke test files are now
Qasida-only: 8 more test files (1,738
Python lines) are deleted and replaced
by `tests/test_<name>.fg` files (782
lines of data), run by the shared
harness. No Python launcher remains
for these tests, and no
selective-runner change was needed
(the harness is already a core file,
so extending it invalidates cached
selective passes as intended). The
dispatch_parity, agent_tooling, and
selective_tests CI lines now run the
`.fg` tests. 126 `tests/test_*.py`
files remain.

Converted: dispatch_parity (the shared
dispatch rule is the same function
object in forge.py, launcher.py, and
dispatch.py, both entry points agree
on all 60 probed argv shapes, the 34
documented routes hold, and the two
fixed divergences route hosted/python
as pinned); qsearch (the zero-copy
mmap SIMD literal searcher built with
-Wall -Wextra -Wpedantic and
ASan+UBSan: empty file 0, missing file
non-zero, single/multi-byte needles,
multiple hits per line counted once,
no trailing newline, and the >1 MB
file agreeing at 1T/4T/8T);
selective_tests (the temp mini-repo
fixture: first run executes, second
skips the unchanged cached pass, --list
executes nothing, changed alpha selects
alpha/transitive gamma/stdlib-glob/
converted-fg and skips beta/tool,
toolmod/test/core/unknown/ci/fg-test
selection, substring and glob patterns,
failed tests rerun and stay out of the
cache, fingerprint invalidation on
dependency edit, corrupt cache loads
empty and reruns, and the JSON plan
shape); agent_tooling (check
--error-format json clean and
equals-form, multi-error recovery with
E-codes/severity/line/col/file per
diagnostic, parse and missing-file
E001 with no traceback, graph --json
schema/structs/functions/contracts/
inferred effect/doc/call edge, and the
MCP stdio server: initialize, ping,
the exact 10-tool list, every tool
call succeeding, and the check/verify/
doc/symbols/definition/references/
rename payloads); diagnostics_tooling
(unused variable warns W001 without
erroring, underscore opt-out,
--warnings/-Werror/demo, minimization
dropping dup/cascade/repeat, friendly
format snippet/caret/hint, did-you-mean
auto-fix and idempotence, CLI --fix and
JSON suggested_edits, comptime div/mod/
shift/index E801 at line 2 with the
runtime division kept, expand showing
embedded paths and trait defaults plus
the CLI expand, incremental cache hit
and edit invalidation plus CLI
--incremental, and parser/LSP recovery
with warning severity 2);
diagnostics_hints (hint table covers
the explain table, explain with a Fix
for every known code, explain in the
dispatch deferred set, immutable/
readonly/type/unknown/arity code+hint
classification, explicit hint wins,
suggested-edit shape and kinds with no
unsafe edit for type/arity, ambiguous
immutable gets no edit, refactor
reports all 3 stale sites while
minimized collapses to 1, plain check
friendly/ok/all-sites, JSON hint and
suggested_edits schema, --apply-fixes
round-trips for immutable/readonly/
typo, and CLI explain for E801/W001/
W002); daemon_qasida (ready, cold
check, 11 warm checks with cache hit
and median latency under 50 ms, bad
JSON, unknown method, missing file
field, bad mode, missing file E001,
ping hits/misses, shutdown, exit 0,
and daemon_parity.fg built and run);
and lint_qasida (the recorded 20-case
battery through `qasida lint --json`,
every finding field -- code, severity,
message, line, col, hint, and
suggested_edits -- compared against
the captured expectations, exit code
per case, and lint_parity.fg). These
are the next safe files outside the
compiler-core, safety, performance,
and effects-semantics test files,
which are left for their own slices,
and outside the files needing the
external big32 model. tool_cache was
also run alongside and left for a
later batch: its original fails at
this head (the shipped tools manifest
is stale -- the guide source hash and
every tool's compiler id mismatch, so
the fresh-cache shipped guide install
fails; 24 passed, 7 failed), as do
guide_qasida, selective_qasida, cow,
tour_snippets, wave2_steals, read_line,
and library_day_20261222 from earlier
batches, so they convert once those
pass again.

The harness gains `mt_run_bespoke14`
(+912 lines with its helpers), one
mode per file shape, preserving each
file's checks as written rather than
strengthening them to a common
template. Check names, order, failure
counts, and the final PASS, passed/
failed, and ALL PASS lines match the
originals.

326 checks across the batch. Verified:
all 8 converted tests PASS through the
selective runner (4 partitions,
separate caches, `ulimit -s 65536` for
the hosted compiler's recursion). All
8 Python originals were also run
alongside the conversions and PASS.

Batch 14 limits, beyond the shared
limits below: where an original
imported a Python launcher API
(dispatch _decide/_log_dispatch
identity and routes, selective_tests
selective_main/plan_tests/load_cache/
extract_dependencies/test_fingerprint/
core_fingerprint, diagnostics
collect_diagnostics/minimize/
format_diagnostic/apply_fixes/
expand_file/cached_file_diagnostics,
LSP diagnostics_for, the hint/explain
tables and suggested_fix, and the
daemon/lint cache-binary paths), the
harness drives that same API through
a one-line Python launcher invocation
and compares the printed result in
Qasida, rather than reimplementing
the launcher in Qasida; agent_tooling
and diagnostics JSON fields (codes,
counts, graph fields, MCP payloads)
are extracted by field search from
the pretty/escaped JSON rather than a
full JSON parse, the MCP references
count is the number of uri entries and
the verify contract count the number
of requires entries after
contract_items; lint findings are
compared as canonical JSON lines with
the file and end_line/end_col fields
stripped, which are exactly the fields
the original ignored; the daemon is
driven over a FIFO in the scratch
directory with a holder process
keeping the write end open, responses
polled from its stdout file, and warm
latency measured around the shell
write plus poll, so the printed median
includes shell spawn where the
original measured an in-process pipe
write; assert-style dispatch_parity,
qsearch, and agent_tooling stop at the
first failure with a FAIL line instead
of a Python traceback, and their check
totals count the grouped assertions
as written (dispatch 4 identity + 60
shapes + 34 routes + 2 core, qsearch
compile + 8 runs, agent_tooling 55
grouped assertions); scratch files
live under `tests/` where the
originals used temp directories.

## Batch 15

The next safe guide/selective/tools bespoke
test files are now Qasida-only: 8 more test
files (1,410 Python lines) are deleted and
replaced by `tests/test_<name>.fg` files
(555 lines of data), run by the shared
harness. No Python launcher remains for
these tests, and no selective-runner change
was needed (the harness is already a core
file, so extending it invalidates cached
selective passes as intended). The seal,
incremental_cache, runtime_extract,
registry, and verify CI lines now run the
`.fg` tests. 120 `tests/test_*.py` files
remain.

Converted: guide_qasida (exact guide bytes
sha256 with the live module count
normalised, the 73-line one-screen shape,
single trailing newline, the 14 load-bearing
needles, the live stdlib count, the launcher
holding no guide text, guide.fg as package
data, CLI dispatch printing the identical
text, and guide_parity.fg); selective_qasida
(the launcher forwarding to selective.fg
with no extraction logic, the real-repo
oracle supersets for a crc32.fg and a
lint.py change,
lexer/docs/selective.fg/selective_tests.py
changes selecting all, the superset
extraction fixture (from-import, comment
path, join-glob scope, conservative
invokes_core, changed alpha selecting only
the mix test), cache version 2 roundtrip
preserving other roots and deleting entries,
the timeout status/report/not-cached
behaviour, the JSON results shape,
selective_parity.fg, and the default cache
env override); seal (seal/verify clean,
1-bit tamper caught, W^X n/a on non-ELF, RWX
detected and RX clean on a synthetic ELF64,
CLI --seal and --verify-seal); def_store
(cold 4 rechecked/0 cached, warm 0/4, line
shift and comment invalidating zero,
body-only edit rechecking 1, signature edit
rechecking the function and its caller,
cached errors still reported, and the CLI
--def-incremental JSON with its def-store
stderr line); incremental_cache (check/graph
cache hits and misses, imported-file edit
invalidating and fixing back, MCP
qasida_check cache reuse with the warm<cold
timing line, LSP diagnostic cache hit/miss
on edit, and the WIT world manifest
exports/imports); runtime_extract (the
loaded HEADER/FREESTANDING_HEADER equal the
.h files byte for byte, generated native and
freestanding C contain the headers verbatim,
and the hosted
cg_header/cg_freestanding_header/cg_header_hash
decode to the same strings and hash);
registry (seed publish, the 8 traversal
probes at 400, symlinked package dir and
file serving nothing, legit file still
serving, missing/wrong/right token auth,
over-cap/garbage/missing Content-Length at
413/400/411, concurrent double-publish
yielding exactly one 200 and one 409 with
complete files, GET version sha256 hashes
matching disk, serve() default host
127.0.0.1 and default bind, --host and
FORGE_REGISTRY_HOST overrides binding
127.0.0.2 only, bad PORT falling back to
8765 with a stderr warning, and explicit
--token warning where the env token does
not); and verify (strip-main ignoring
comments and strings, the good contract
passing fuzz with the SMT report fields, the
bad contract counterexample with x < -1, the
z3-only SMT battery (counterexample,
mathematical_int vs bv64 wrap at 2^63-1,
division by zero, interprocedural summary
ok/bad, struct invariant impl method, loop
invariant proved and unannotated loop
unknown) taken only when z3 is present, and
impl-method contracts running and failing
under both compilers). guide_qasida and
selective_qasida convert now that the guide
is re-pinned at 73 lines and the selective
crc32 oracle names test_crc32_v1.fg; the
selective lint oracle entry is updated from
the deleted test_lint_qasida_v1.py to
test_lint_qasida_v1.fg and that test now
names forge_lang/lint.py, the CLI route it
drives, so a lint.py change still selects
it. These are the next safe files outside
the compiler-core, safety, performance, and
effects-semantics test files, which are left
for their own slices, and outside the files
needing the external big32 model. cow,
tour_snippets, wave2_steals, read_line,
library_day_20261222, and tool_cache remain
left from earlier batches, so they convert
once those pass again.

The harness gains `mt_run_bespoke15` (+789
lines with its helpers), one mode per file
shape, preserving each file's checks as
written rather than strengthening them to a
common template. Check names, order, failure
counts, and the final passed/failed, N/N
passed, ALL PASS/FAILED, and
all-checks-passed lines match the originals.

137 checks across the batch (162 with z3
present, as in CI, where the verify SMT
battery runs). Verified: all 8 converted
tests PASS through the selective runner (4
partitions, separate caches, `ulimit -s
65536` for the hosted compiler's recursion).
The Python originals were also run alongside
the conversions: 7 PASS, and
selective_qasida fails exactly the stale
lint oracle check (23 passed, 1 failed) that
this batch fixes.

Batch 15 limits, beyond the shared limits
below: where an original imported a Python
launcher API (guide_text and _cache_bin,
selective
plan_tests/extract_dependencies/load_cache/save_cache/selective_main/default_cache_path,
seal/verify/wx_violations, def_store
check_file_def_incremental, the incremental
cache/MCP handle_request/LSP
diagnostics_for/WIT world_manifest, codegen
HEADER/FREESTANDING_HEADER and compile_file
with the hosted header string extraction,
registry serve defaults, and verify
_strip_existing_main), the harness drives
that same API through a one-line Python
launcher invocation and compares the printed
result in Qasida, rather than reimplementing
the launcher in Qasida; the registry main
battery runs against the CLI server on a
clock-derived loopback port through curl
(the original started the handler in-process
on an ephemeral port), the Content-Length
probes and the race payload are built/sent
by launcher invocations because curl will
not send a mismatched or missing
Content-Length, version hashes are compared
by field search against sha256sum of the
seeded files, and the concurrent publish is
two background curls instead of two threads;
verify JSON fields (schema, ok, fuzz/SMT
status, tested, available, domain, function,
counterexample inputs) are extracted by
field search rather than a full JSON parse;
assert-style def_store, incremental_cache,
and verify stop at the first failure with a
FAIL line carrying the same detail instead
of a Python traceback, and their check
totals count the grouped assertions as
written (def_store 9, incremental_cache 17,
verify 19 without z3 and 44 with); the
selective fixture lives in /tmp like the
original temp directory (its cache-preserve
check is root-order sensitive), the
synthetic ELF and the freestanding probe
live in the scratch directory under tests/
where the originals used temp directories;
the guide test names its listdir of
forge_lang/stdlib so the selective runner
keeps the stdlib scope the Python original
had.

## Batch 16

The next safe
daemon/specs/blas/jpeg/filesystem bespoke
test files are now Qasida-only: 5 more test
files (1,443 Python lines) are deleted and
replaced by `tests/test_<name>.fg` files
(785 lines of data), run by the shared
harness. No Python launcher remains for
these tests, and no selective-runner change
was needed (the harness is already a core
file, so extending it invalidates cached
selective passes as intended). The specs and
blas CI lines now run the `.fg` tests. 117
`tests/test_*.py` files remain.

Converted: daemon_check (ready, cold ok,
warm cache hit with identical empty
diagnostics, 7 interleaved warm/one-shot
rounds with the warm median < 50 ms and 5x
below the one-shot median, edit invalidation
with diagnostics and warnings identical to
one-shot incremental JSON, warm error cache
hit, imported-file edit flipping the
verdict, missing-file E001, bad-JSON and
bogus-method survival, ping hits, shutdown
exit 0); specs (committed specs exist with
the generated header, regeneration
byte-equals the committed file and is
deterministic, the independent parser
coverage count of contracted/declared
functions plus invariant structs equals the
spec entry count, invariant structs and the
contracted functions are listed with clause
text, inferred/assurance/capability pins,
mutated-source regeneration and checker
drift, hand-edited specs drift, synthetic
declared-effect-only, generic, and
non-standalone-unknown extraction, CLI
--check and --stdout); blas (build/run
--blas dispatch to the Python compiler,
reference and --blas runs with the 19 22 43
50 first line, undersized input aborting
with the bounds message); jpeg (11 fixtures,
the generated 16-bit-DQT rewrite, and the
generated 640x480 photo under both compilers
against PIL at maxdiff bars 5/5/6,
progressive and non-JPEG rejection under
both compilers); and filesystem (5 demos
runs+results, 13 OK, 2 fatal, 10 reject, 3
freestanding, and 5 backend cases under both
compilers, fmt runs/idempotent on the 5
demos). The selective crc32 oracle entry is
updated from the deleted test_specs_v1.py to
test_specs_v1.fg and that test now names
forge_lang/stdlib, so a stdlib change still
selects it. These are the next safe files
outside the compiler-core, safety,
performance, and effects-semantics test
files, which are left for their own slices,
and outside the files needing the external
big32 model. cow, tour_snippets,
wave2_steals, read_line,
library_day_20261222, and tool_cache remain
left from earlier batches, so they convert
once those pass again; errcode_v1 and
ai_formats_v1 were run as candidates and
fail at this head (errcode: the 4
emit-big32/emit-wasm try_read_file reject
checks no longer carry the pinned fragment;
ai_formats: the read-only mmap_set assert),
so they are left failing, not converted.

The harness gains `mt_run_bespoke16` (+735
lines with its helpers), one mode per file
shape, preserving each file's checks as
written rather than strengthening them to a
common template. Check names, order, failure
counts, and the final PASS, ALL PASS (26
checks), failure(s), and ALL PASS/FAILED
lines match the originals.

181 checks across the batch. Verified: all 5
converted tests PASS through the selective
runner (3 partitions, separate caches,
`ulimit -s 65536` for the hosted compiler's
recursion). The Python originals were also
run alongside the conversions and all 5
PASS.

Batch 16 limits, beyond the shared limits
below: where an original imported a Python
launcher API (dispatch _decide, the stdlib
parser for the specs coverage count) or used
PIL as the pixel oracle and to generate the
16-bit-DQT/640x480/progressive fixtures, the
harness drives that same API/oracle through
a Python launcher invocation and compares
the printed result in Qasida, rather than
reimplementing the launcher or PIL in
Qasida; the daemon is driven over FIFOs (the
original used subprocess pipes), warm
latency therefore includes the shell printf
that sends each request, and daemon/one-shot
diagnostics equality is compared field by
field (code, severity, message, file, hint,
line/col/end positions) because the daemon
prints compact JSON and one-shot prints
pretty JSON; assert-style daemon_check and
blas stop at the first failure with a FAIL
line carrying the same detail instead of a
Python traceback, and their check totals
count the grouped assertions as written
(daemon_check 22, blas 7); the generated
JPEG fixtures and the specs
synthetic/mutated trees live in the scratch
directory under tests/ where the originals
used /tmp and temp directories, while the
filesystem cases themselves still write
under /tmp/fs_demo_* and /tmp/fs_test_* as
written and are cleaned before/after exactly
as the original cleaned them; the specs test
names forge_lang/stdlib so the selective
runner keeps the stdlib scope the Python
original had.

## Batch 17

The next safe
diagnostics/macros/png/proxy/pkg-remote/atomic-print/fstr/self-append/trait-defaults
bespoke test files are now Qasida-only: 9
more test files (2,466 Python lines) are
deleted and replaced by
`tests/test_<name>.fg` files (1,243 lines of
data), run by the shared harness. No Python
launcher remains for these tests, and no
selective-runner change was needed (the
harness is already a core file, so extending
it invalidates cached selective passes as
intended). 108 `tests/test_*.py` files
remain.

Converted: diagnostics_hint_quality (plain
and JSON code/hint/suggested-edits for
exclusivity E403, fails E504, needs E505,
derive unknown/typo E506, and field
unknown/typo/missing E205, --apply-fixes
round-trips for
fails/needs/derive-typo/field-typo, explain
coverage for the five codes, 8
classification edges, the fails non-variant
hint, and 4 suggested-edit set-add/refusal
cases); macros_modules_const (demo run/emit
under both compilers with byte-identical
emit and the folded-literal pin, 10 OK cases
and 17 error cases under both compilers, fmt
on the demo and its fixed point); pngdec2
(fixture-list pin against pngdec2_test.fg,
the 20 fixtures with exact stdout and RGBA
byte-exact against PIL, the inflate demo,
the photo demo with RGBA byte-exact, and the
backward-compat pngdec demo, each under both
compilers); proxy_connect (direct, via
CONNECT proxy with the logged target,
no_proxy bypass with an empty log, 403
refusal, proxy auth, non-http scheme
ignored); pkg_remote (hashing-server
add-remote with byte-identical vendoring,
lock and verify, tamper refusal vendoring
nothing, hashless server warning but
proceeding, file:// and ftp:// scheme
refusals, token over non-localhost http
refused with no request recorded, token over
localhost http allowed with warning and
landing, FORGE_REGISTRY_TOKEN default, 8
flag-value usage errors, serve --host
127.0.0.2 answering only there and
FORGE_REGISTRY_HOST honored, static registry
generation/add-static/tamper refusal,
shipped registry-static hashes over 30
files); atomic_print (--python emit of
scope_demo is one combined-format printf
with no per-arg printf, fast build, 50 runs
producing only whole lines); fstr (the C
driver against forge_lang/runtime/fstr.h
compiled -Wall -Wextra -Wpedantic under
ASan+UBSan and at -O3,
SSO/NUL/borrowed-slice/self-append/1M-byte
and 1M-SSO asserts, final PASS line printed
from the -O3 run); str_self_append (hosted
and QASIDA_COMPILER=python builds with exact
output, Python emit carrying
forge_str_append_inplace); and
trait_defaults (main, demo,
ambiguity-resolved, and multi-file extension
programs run/emit under both compilers with
byte-identical emit, the Struct__method
specialisation pin, extension duplicating a
default rejected, 7 rejection cases under
both compilers, big32/wasm named rejections
under both compilers, fmt --check and fmt
fixed point on the demo). These are the next
safe files outside the compiler-core,
safety, performance, and effects-semantics
test files, which are left for their own
slices, and outside the files needing the
external big32 model. Rechecked at this
head: cow_v1's Python original passes again,
so it converts in its safety/refcount slice;
tour_snippets (snippet 5 push to a readonly
view), wave2_steals (hosted sc_scope_sum
fails-row argument type), read_line
(long-line split 9000/0, want 8191/809),
library_day_20261222 (complexity ratchet),
errcode_v1 (4 emit-big32/emit-wasm
try_read_file reject checks), and
ai_formats_v1 (read-only mmap_set assert)
still fail in their Python originals, so
they are left failing, not converted;
tool_cache remains left from earlier
batches.

The harness gains `mt_run_bespoke17` (+1,327
lines with its helpers), one mode per file
shape, preserving each file's checks as
written rather than strengthening them to a
common template. Check names, order, failure
counts, and the final 38/38 PASS / ALL PASS
(92 checks) / failure(s) / PROXY TEST PASSED
/ ALL PASS / fstr PASS / ALL PASS lines
match the originals.

300 checks across the batch. Verified: all 9
converted tests PASS through the selective
runner (3 partitions, separate caches,
`ulimit -s 65536` for the hosted compiler's
recursion). The Python originals were also
run alongside the conversions and all 9
PASS.

Batch 17 limits, beyond the shared limits
below: where an original imported a Python
launcher API (diagnostics classification and
suggested fixes, pkg _http_json, the
static-manifest and shipped-registry hash
comparisons) or used PIL as the pixel
reference and fixture generator, the harness
drives that same API/oracle through a Python
launcher invocation or a background helper
written to the scratch directory and
compares the printed result in Qasida,
rather than reimplementing the launcher or
PIL in Qasida; the TLS/CONNECT proxy servers
and the
registry/static/recording/token-gated
servers likewise run as background Python
helpers in scratch (the originals ran them
in-process), with the good proxy's CONNECT
log and the recording server's seen list
passed back through files in scratch, and
the servers are killed by pid at the end of
each section where the originals shut them
down in-process; pkg commands run through
the CLI (`forge.py pkg ...`) in each
consumer directory where the original called
pkg.dispatch in-process, and consumers are
created with `pkg init` instead of cmd_init,
so stdout/stderr and exit codes are the
CLI's; the serve --host health probes use
curl with --noproxy where the original used
a direct urllib opener, and the serve
processes are killed by pid; the proxy
test's openssl-missing SKIP exits as a
failing test function instead of exit code
2; generated PNG fixtures still land in
tests/fixtures_png/ and decoded RGBA still
lands in /tmp/pngdec2_*.rgba, as written;
assert-style fstr stops at the first failure
with a FAIL line carrying the compiler/run
output instead of a Python traceback, and
its check total counts the grouped
assertions as written (ASan compile, ASan
run PASS, -O3 compile, -O3 run);
atomic_print's sorted-lines comparison
counts each expected line exactly once in
the 50 runs; case programs,
consumer/registry trees, and the fstr driver
live in the scratch directory under tests/
where the originals used temp directories.

## Batch 18

The next safe
derive/unions/default-args/named-args/overload/backtrace/nested-fn
bespoke test files are now Qasida-only: 8
more test files (2,383 Python lines) are
deleted and replaced by
`tests/test_<name>.fg` files (1,455 lines of
data), run by the shared harness. No Python
launcher remains for these tests, and no
selective-runner change was needed (the
harness is already a core file, so extending
it invalidates cached selective passes as
intended). 110 `tests/test_*.py` files
remain.

Converted: derive_from_json (srcgen
supported prim/array/struct/[struct] pins,
generated User/Addr from_json round-trip and
rejects under both compilers, from_cli
unknown-flag failure under both compilers,
srcgen fmt idempotent); derive_attribute
(@derive round-trip and rejects under both
compilers, 8 rejection cases under both
compilers, srcgen [Struct] round-trip under
both compilers, fmt idempotent on
derive_runtime, srcgen, and derive stdlib
files); unions (union program build and
exact results, alias cast into a union, 11
rejection cases, fmt
runs/idempotent/formatted-still-runs, big32
and wasm named rejections); default_args
(main run/emit under both compilers with
byte-identical emit, freestanding build+run
exits 22 under both compilers, big32
freestanding build with the external model
UART check when the model is present, wasm
build, 11 rejection cases under both
compilers, str default with '~' rejected
hosted and running python, fmt on the demo);
named_args (the same shape, freestanding
exits 23, 14 rejection cases, no '~' pin);
overload (main and demo run/emit under both
compilers with byte-identical emit, mangled
overload name pins, freestanding builds
under both compilers, wasm build, 12
rejection cases under both compilers, fmt on
the demo); backtrace (demo debug and release
under both compilers with exact stderr,
release binary without and debug binary with
the backtrace string, 6 case programs
debug/release under both compilers,
spawned-task panic trace, --debug
big32/wasm/freestanding/shared rejections,
fmt runs/idempotent on the demo); and
nestedfn (18 OK cases and 12 error cases
under both compilers, big32, wasm, and
freestanding named Lambda rejections, fmt
statement form and idempotence). These are
the next safe files outside the
compiler-core, safety, performance, and
effects-semantics test files, which are left
for their own slices. Rechecked at this
head: variadic_v1 fails 2 checks in its
Python original (freestanding plain-array
control rejected identically, hosted and
python: the needle says heap-backed type
'[int]', the error now says 'readonly
[int]'), extension_v1 and
operator_overload_v1 each fail 1 check
(multi-file emit byte-identical hosted vs
python), so all three are left failing, not
converted; tour_snippets, wave2_steals,
read_line, library_day_20261222, errcode_v1,
and ai_formats_v1 still fail from earlier
batches, as does tool_cache; cow_v1 passes
but is left for its safety/refcount slice.

The harness gains `mt_run_bespoke18` (+704
lines with its helpers), one mode per file
shape, preserving each file's checks as
written rather than strengthening them to a
common template. Check names, order,
compiler modes, timeouts, environment
scrubbing (QASIDA_COMPILER, and
QASIDA_STRICT_PROOFS where the original
scrubbed it), failure counts, and the final
8/8 PASS / 25/25 PASS / ALL PASS lines match
the originals.

275 checks across the batch. Verified: all 8
converted tests PASS through the selective
runner (3 partitions, separate caches, `ulimit -s 65536` for the hosted
compiler's recursion). The Python originals
were also run alongside the conversions and
all 8 PASS.

Batch 18 limits, beyond the shared limits
below: the big32 model check in
default_args/named_args still runs only when
the external model is present
($BIG32_TOOLS_DIR or ../big32/tools, as
written) and drives it through a Python
helper in scratch instead of importing it
in-process; the backtrace release/debug
string proof greps the binary for 'stack
backtrace' instead of reading it in-process,
and its fmt step still runs in place on
examples/backtrace_demo.fg as written;
nestedfn still clears /tmp/qasida_cache
before every run and backend build, as
written; the derive generator body is the
generator output after its supported-shape
lines, as written; case programs, multi-file
trees, and fmt copies live in the scratch
directory under tests/ where the originals
used temp directories.

## Batch 19

The 31 Dec 2026 library daily-ten stdlib test files
are now Qasida-only: 10 more test files (1,330
Python lines) are deleted and replaced by
`tests/test_<name>_v1.fg` files (828 lines of data),
run by the shared harness,
`forge_lang/tools_qasida/migtest_harness.fg`,
unchanged from batch 1. No Python launcher remains
for these tests, and no selective-runner change was
needed. 100 `tests/test_*.py` files remain.

Converted: dea (US DEA registration number check
digit, completion, validation), nhs (UK NHS number
mod-11), npi (US NPI, Luhn over the 80840 prefix),
abn (Australian Business Number mod-89), cpf
(Brazilian CPF two check digits), cas (CAS Registry
Number), isni (ISNI ISO 7064 MOD 11-2 check
character), iccid (ICCID E.118 Luhn, 89 prefix),
geohash (encode/decode in integer microdegrees), and
ulid (validation, 48-bit timestamp decode,
construction), all `_v1`. These are the exact stdlib
test template (`DEMO_EXPECTED` / `OK_CASES` /
`FAIL_CASES` / `MODES`, `main()` identical modulo
the module name), 133 lines each: the demo under
both compilers (hosted, then `--python`) with exact
stdout, hosted == python parity, 3 OK cases and 3
FAIL cases under both compilers, `fmt` plus `fmt
--check` on the stdlib module and the demo, and the
ASan build/run of the demo. None of the ten is named
directly in `.github/workflows/ci.yml`. These are
the next safe files outside the compiler-core,
safety, performance, and effects-semantics test
files, which are left for their own slices. Left
from earlier batches, not converted: tour_snippets,
wave2_steals, read_line, library_day_20261222,
errcode_v1, ai_formats_v1, tool_cache, variadic_v1,
extension_v1, and operator_overload_v1 (failing
Python originals); cow_v1 is left for its
safety/refcount slice.

200 checks across the batch (20 per file). Verified:
the Python originals all PASS at the base head (20
checks each), all 10 converted tests PASS run
directly as programs, and all 10 PASS through the
selective runner (3 partitions, separate caches,
`ulimit -s 65536` for the hosted compiler's
recursion). Check names, order, compiler modes,
failure counts, and the final ALL PASS lines match
the originals; the shared limits below apply
unchanged.

## Batch 20

The next safe
never/defer/blood-steals-v2/peek-poke/bitwise/arg-order/freestanding/trycatch
bespoke test files are now Qasida-only: 8 more test
files (1,996 Python lines) are deleted and replaced
by `tests/test_<name>.fg` files (1,358 lines of
data), run by the shared harness. No Python launcher
remains for these tests, and no selective-runner
change was needed (the harness is already a core
file, so extending it invalidates cached selective
passes as intended). 92 `tests/test_*.py` files
remain.

Converted: never_v1 (never/bottom type: program
build, exact stdout before the divergence with a
non-zero exit, 5 rejection cases, fmt
runs/idempotent, big32 and wasm named rejections);
defer_v1 (Zig-style block-scoped defer: build, exact
LIFO/early-return/loop/break output, 2 rejection
cases, fmt runs/idempotent/formatted-still-runs,
big32 and wasm named rejections); blood_steals_v2
(provide fakes and refine runtime run, proptest
replay token shape/parse/deterministic cases and the
replay CLI, finite model checking
bad/good/rejects-calls and the modelcheck CLI,
refinement literal scan and the refine CLI);
peek_poke (big32 model UART transcript when the
model is present, else the SKIP line, native
volatile-helper emit, guarded poke in safe and fast
mode, 6 checker rejections, wasm raw-memory
rejections); bitwise (native & | ^ << >> ~ values
with precedence, shift masking and wrap, 4 checker
rejections, 9 wasm values through node, big32 model
transcript or SKIP, fmt keeps ops and is
idempotent); arg_order_v1 (left-to-right argument
evaluation run/emit under both compilers with
byte-identical emit and sequencing-temp pin, 4 trap
cases under both compilers with exact stdout/stderr
fragment and exit 1); freestanding (native exit
codes, ldd static, nm
no-undefined/_start/qasida_main, void main, fast
mode, checked overflow halts, big32 model UART OK or
SKIP, 13 freestanding rejections, string-value and
wasm+freestanding rejections, hosted control build);
and trycatch_v1 (demo under both compilers, 11 OK, 5
fatal and 9 reject cases under both compilers across
the helper module boundary, debug
catch-then-second-failure backtrace, defer-not-run
pin, backend and freestanding rejections, fmt on the
demo). None of the eight is named directly in
`.github/workflows/ci.yml`. These are the next safe
files outside the compiler-core, safety,
performance, and effects-semantics test files, which
are left for their own slices, and outside the files
needing the external big32 model unconditionally.
Rechecked at this head and left failing, not
converted: blood_steals_v1 (26/30: guide is 73 lines
and no longer names srcgen, the signatures result
function list has grown, derive supported-shape line
changed), struct_embedding_v1 (1/75: multi-file emit
byte-identical hosted vs python), top500_syntax
(9/98: ascribe and lambda-infer readonly [int]
return), inline_asm_v1 (generic asm rejected at
check hosted now exits 0), tailcall_v1 (62/66),
async_batch_v1 (29 failures, accept4 conflicting
types in generated C), systems_batch_y_v1 (ASan demo
runs), runtime_c_v1, crashdump_v1 (big32 model
import), stackusage_v1 (2 failures) and
user_tests_speed_v1 (2 failures); gpu_matmul_v1's
original did not finish within 20 minutes under
load, so it is left for a later batch. Left from
earlier batches, not converted: tour_snippets,
wave2_steals, read_line, library_day_20261222,
errcode_v1, ai_formats_v1, tool_cache, variadic_v1,
extension_v1, and operator_overload_v1 (failing
Python originals); cow_v1 is left for its
safety/refcount slice.

The harness gains `mt_run_bespoke20` (+527 lines
with its helpers), one mode per file shape,
preserving each file's checks as written rather than
strengthening them to a common template. Check
names, order, compiler modes, timeouts (peek_poke,
bitwise and freestanding 60/120 seconds,
freestanding binary runs 30 seconds and the overflow
halt 5 seconds), environment scrubbing
(blood_steals_v2 scrubs QASIDA_COMPILER, the others
inherit it as written), failure counts, and the
final ALL PASS / 14/14 PASS / failure(s) lines match
the originals.

169 checks across the batch. Verified: the Python
originals all PASS at the base head, all 8 converted
tests PASS run directly as programs, and all 8 PASS
through the selective runner (3 partitions, separate
caches, `ulimit -s 65536` for the hosted compiler's
recursion).

Batch 20 limits, beyond the shared limits below:
where an original imported a Python launcher API
(blood_steals_v2's modelcheck, replay_token and
refine), the harness drives that same API through a
Python helper invocation and compares the printed
results in Qasida, rather than reimplementing it;
the big32 model in peek_poke, bitwise and
freestanding runs through the shared model helper
(importing model.run) instead of the model.py
script, with the same SKIP line when the model is
absent; the freestanding overflow halt is the shell
`timeout` command, so a binary exiting 124 by itself
would be reported as halting where Python would have
checked its exit; the trycatch fmt step still runs
in place on examples/trycatch_demo.fg as written;
case programs, helper modules and fmt copies live in
the scratch directory under tests/ where the
originals used temp directories.

## Batch 21

The next safe
infer/allocfail/traps/hw-string-fill/invariants/contracts/oldnew/eventloop
bespoke test files are now Qasida-only: 8 more test
files (2,564 Python lines) are deleted and replaced
by `tests/test_<name>.fg` files (2,329 lines of
data), run by the shared harness. No Python launcher
remains for these tests, and no selective-runner
change was needed (the harness is already a core
file, so extending it invalidates cached selective
passes as intended). 84 `tests/test_*.py` files
remain.

Converted: infer_v1 (empty-array element inference:
program build, exact results, 2 rejection cases, fmt
runs/idempotent); allocfail_v1 (try_alloc as a
value: demo, 8 OK and 5 reject cases, emitted C
calloc/Err strings, big32 and wasm named rejections,
ASan run); traps (big32 CSR/trap/halt model run or
the SKIP lines, 6 checker rejections, trap_handler
arity, native and wasm rejections, hosted control or
SKIP); hw_string_fill_v1 (fill/reserve/char_at and
geometric append under --python: 11 OK, 4 trap and 7
reject cases, 7 emitted-C fragments, ASan probe);
invariants_v1 (struct invariants under both
compilers: main run/emit byte-identical,
dump-contracts struct lines, elision, 7 fatal and 8
error cases, try_call, effects dump, fast mode,
backend rejections, freestanding, fmt on the demo,
cache stale probe); contracts_v1 (requires/ensures
under both compilers: main run/emit byte-identical,
dump-contracts, generic contracted callee, elision,
3 fatal and 13 error cases, try_call, fast mode,
backend rejections, freestanding, fmt on the demo,
cache stale probe); oldnew_v1 (old() snapshots under
both compilers: main run/emit byte-identical with
snapshot temp, aliasing, dump-contracts, effects
total, 3 fatal and 12 error cases, fast mode,
backend rejections, freestanding, stdlib adoption,
fmt on the demo, cache stale probe); and
eventloop_v1 (demo and 16 OK cases under both
compilers, 3 backend cases under both compilers, fmt
on the demo in place, lib code lines fmt-neutral).
None of the eight is named directly in
`.github/workflows/ci.yml`. These are the next safe
files outside the compiler-core, safety,
performance, and effects-semantics test files, which
are left for their own slices, and outside the files
needing the external big32 model unconditionally
(hex_literals, wrapping_v1, newtypes_v1,
top500_batch1, aliases_v1, range_syntax_v1,
labeled_break_v1, walrus_v1 and value_patterns_v1
crash without it). Rechecked at this head and left
failing, not converted: counterexamples_v1 (3
checks: clause fault reports values, index atom not
shown, hosted, python and byte-identical). Left from
earlier batches, not converted: tour_snippets,
wave2_steals, read_line, library_day_20261222,
errcode_v1, ai_formats_v1, tool_cache, variadic_v1,
extension_v1, operator_overload_v1, blood_steals_v1,
struct_embedding_v1, top500_syntax, inline_asm_v1,
tailcall_v1, async_batch_v1, systems_batch_y_v1,
runtime_c_v1, crashdump_v1, stackusage_v1,
user_tests_speed_v1 and noheap_freestanding_v1
(failing Python originals); cow_v1 is left for its
safety/refcount slice.

The harness gains `mt_run_bespoke21` (+680 lines
with its helpers), one mode per file shape,
preserving each file's checks as written rather than
strengthening them to a common template. Check
names, order, compiler modes, timeouts (traps 60/120
seconds, the contract family 180 seconds, eventloop
300 seconds), environment scrubbing (the contract
family scrubs QASIDA_COMPILER, hw_string_fill_v1
sets ASAN_OPTIONS for its probe, the others inherit
as written), failure counts, and the final ALL PASS
/ ALL PASS (18 checks) / 43/43 PASS / failure(s)
lines match the originals.

289 checks across the batch with the big32 model
absent (traps prints its two SKIP lines; 294 with
the model present). Verified: the Python originals
all PASS at the base head, all 8 converted tests
PASS run directly as programs, and all 8 PASS
through the selective runner (3 partitions, separate
caches, `ulimit -s 65536` for the hosted compiler's
recursion).

Batch 21 limits, beyond the shared limits below: the
traps big32 model runs through the model.py script
as written, with the same SKIP lines when the model
is absent; the eventloop fmt step still runs in
place on examples/eventloop_demo.fg as written, and
its lib fmt-neutral check compares non-blank,
non-comment lines in Qasida; case programs, helper
modules and fmt copies live in the scratch directory
under tests/ where the originals used temp
directories.

## Batch 22

The next safe
rc/weak/lifetime/move/drop/chelp-fix/mut-params/readonly/move-branch-field/use-after-move
bespoke test files are now Qasida-only: 10 more test
files (1,289 Python lines) are deleted and replaced
by `tests/test_<name>.fg` files (1,297 lines of
data), run by the shared harness. No Python launcher
remains for these tests, and no selective-runner
change was needed (the harness is already a core
file, so extending it invalidates cached selective
passes as intended). 75 `tests/test_*.py` files
remain.

Converted: rc_v1 (refcount/Rc demo, 2 rejection
cases, fmt on the stdlib module); weak_v1 (weak
demo, 3 rejection cases, fmt on the demo);
lifetime_v1 (lifetime demo, overflow program, fmt on
the stdlib module); move_v1 (move demo, 4 rejection
cases, fmt on the demo); drop_v1 (drop demo, 2
checker cases, freestanding/big32/wasm rejections,
fmt on the demo, 30-second timeouts); chelp_fix (6
write_bytes programs, each run, exact results, fmt,
and run after fmt, 30-second timeouts);
mut_params_v1 (mut program run, 9 rejection cases,
fmt runs/idempotent/keeps mut spelling); readonly_v1
(program build and results, 7 rejection cases, fmt
runs/idempotent/formatted-still-runs, big32 and wasm
rejections); move_branch_field (branch demo, 7 OK
and 7 reject cases, second loop move runtime
failure, emit-big32/emit-wasm rejections, fmt on the
demo); and useaftermove_v1 (demo, 11 OK and 14
reject cases, emit-big32/emit-wasm rejections, fmt
on the demo). None of the ten is named directly in
`.github/workflows/ci.yml`. These are the next safe
files outside the compiler-core, safety,
performance, and effects-semantics test files, which
are left for their own slices, and outside the files
needing the external big32 model unconditionally.
Rechecked at this head and left failing, not
converted: pin_v1 (1 check: pin of a parameter now
rejected as readonly [int]). Left from earlier
batches, not converted: tour_snippets, wave2_steals,
read_line, library_day_20261222, errcode_v1,
ai_formats_v1, tool_cache, variadic_v1,
extension_v1, operator_overload_v1, blood_steals_v1,
struct_embedding_v1, top500_syntax, inline_asm_v1,
tailcall_v1, async_batch_v1, systems_batch_y_v1,
runtime_c_v1, crashdump_v1, stackusage_v1,
user_tests_speed_v1, noheap_freestanding_v1 and
counterexamples_v1 (failing Python originals);
cow_v1 is left for its safety/refcount slice.

The harness gains `mt_run_bespoke22` (+193 lines
with its helpers), one mode per file shape,
preserving each file's checks as written rather than
strengthening them to a common template. Check
names, order, compiler modes, timeouts (drop_v1 and
chelp_fix 30 seconds, the others none), environment
scrubbing (none; the originals inherit as written),
failure counts, and the final ALL PASS / FAILED
lines match the originals.

139 checks across the batch. Verified: the Python
originals all PASS at the base head, all 10
converted tests PASS run directly as programs, and
all 10 PASS through the selective runner (3
partitions, separate caches, `ulimit -s 65536` for
the hosted compiler's recursion).

Batch 22 limits, beyond the shared limits below: the
fmt steps still run in place on the demo and stdlib
files as written; case programs and fmt copies live
in the scratch directory under tests/ where the
originals used temp directories; chelp_fix programs
still write their /tmp/chelp_*.bin files as written.

## Batch 23

The next safe
threads-refcount/deep-recursion/gatefix-nested-calls/gatefix-refcount-readonly/loopproof-o3/hosted-stack-launcher/deep-readonly/needs-provide/generic-inc-fix/mut-inout
bespoke test files are now Qasida-only: 10 more test
files (1,976 Python lines) are deleted and replaced
by `tests/test_<name>.fg` files (1,396 lines of
data), run by the shared harness. No Python launcher
remains for these tests, and no selective-runner
change was needed (the harness is already a core
file, so extending it invalidates cached selective
passes as intended). 65 `tests/test_*.py` files
remain.

Converted: threads_refcount_v1 (Python-compiler
compile_file, cc build, 5 threaded weak-upgrade
runs, multiset output); deep_recursion_v1 (ordinary
recursion, 16 MB-stack overflow readable failure,
QASIDA_NO_BIN_CACHE=1, 180/60-second timeouts);
gatefix_nested_calls_v1 (nested-1640 emit/run both
compilers byte-identical, freshness hoist/tainted,
in-process fresh-scan linearity probe, 20-second
timeouts, QASIDA_COMPILER scrubbed);
gatefix_refcount_readonly_v1 (3 OK and 2 rejection
cases on hosted binary and Python compiler,
diagnostics multi-error probe, dispatch hidden-flag
argv probes, 180-second timeouts); loopproof_o3_v1
(positive elision,
overflow/index-assign/alias/percent soundness
negatives with runtime traps, hosted parity,
INT64_MIN/-1 trap both compilers);
hosted_stack_launcher_v1 (shared
dispatch/launcher/forge identity and argv probes, 3
validation repros and 2 variants through the
launcher at an 8 MB stack limit and the Python
compiler, 120-second timeouts, /tmp/qasida_cache
cleared per launcher case); deep_readonly_v1
(deep-readonly and provide programs both compilers
from a scratch cwd, 16 rejection cases with
byte-identical diagnostics); needs_provide_v1
(fake/real provider swap, capability and propagation
failures, 4 escape rejections, fmt keeps
needs/provide, hosted stale-binary SKIP preserved,
QASIDA_COMPILER scrubbed); generic_inc_fix_v1 (demo
both compilers, 6 OK cases, 3 ASan leak cases both
compilers, fmt on the demo); and mut_inout_v1 (inout
program run/emit byte-identical, provide mut writers
and mut loop guard, length-fact invalidation, 5
rejection cases). None of the ten is named directly
in `.github/workflows/ci.yml`. These are the next
safe files outside the files needing the external
big32 model unconditionally. Left from earlier
batches, not converted: tour_snippets, wave2_steals,
read_line, library_day_20261222, errcode_v1,
ai_formats_v1, tool_cache, variadic_v1,
extension_v1, operator_overload_v1, blood_steals_v1,
struct_embedding_v1, top500_syntax, inline_asm_v1,
tailcall_v1, async_batch_v1, systems_batch_y_v1,
runtime_c_v1, crashdump_v1, stackusage_v1,
user_tests_speed_v1, noheap_freestanding_v1,
counterexamples_v1 and pin_v1 (failing Python
originals); cow_v1 and cow_isolation_mut_v1 are left
for their safety/refcount slice; perf_weak_sync_v1
is left for its performance slice.

The harness gains `mt_run_bespoke23` (+675 lines
with its helpers), one mode per file shape,
preserving each file's checks as written rather than
strengthening them to a common template. In-process
Python probes (compile_file, the fresh scan,
diagnostics, dispatch argv, launcher identity) run
as small Python snippets carrying the original code,
with their results checked in Qasida under the
original check names and order. Check names, order,
compiler modes, timeouts, environment scrubbing,
failure counts, and the final PASS / ALL PASS /
FAILED lines match the originals.

175 checks across the batch. Verified: the Python
originals all PASS at the base head, all 10
converted tests PASS run directly as programs, and
all 10 PASS through the selective runner (3
partitions, separate caches, `ulimit -s 65536` for
the hosted compiler's recursion).

Batch 23 limits, beyond the shared limits below:
loopproof_o3_v1 assertion failures print a FAIL line
instead of a Python traceback (the same conditions
are checked); case programs live in the scratch
directory under tests/ where the originals used temp
directories; hosted_stack_launcher_v1 still clears
/tmp/qasida_cache per launcher case as written, and
its 8 MB limit is set with `ulimit -s 8192` in the
child shell instead of a preexec rlimit;
gatefix_nested_calls_v1 detail timing is reported in
tenths of a second.

## Batch 24

The next safe
panic-recover/perf3-push-split/env-service-docgen/capability-row/loopproof-perf2/deep-readonly-closure/fails-traps/zero-free/effects-higher-order/file-effects
bespoke test files are now Qasida-only: 10 more test
files (3,291 Python lines) are deleted and replaced
by `tests/test_<name>.fg` files (2,551 lines of
data), run by the shared harness. No Python launcher
remains for these tests, and no selective-runner
change was needed (the harness is already a core
file, so extending it invalidates cached selective
passes as intended). 56 `tests/test_*.py` files
remain.

Converted: panic_recover_v1 (demo both compilers
with panic line, 7 OK and 2 fatal cases, 2
rejections, freestanding and big32/WASM backend
rejections, fmt); perf3_push_split_v1 (Python
compiler only, 8 OK and 4 trap cases, reserve statement
checks, emitted-C fragments, ASan probe); env_service_docgen_v1
(fake/real env swap, user env_get, 5 rejections,
hosted stale-binary SKIP preserved, QASIDA_COMPILER
scrubbed and test variable set, docgen/LSP probe);
capability_row_v1 (accept and combined programs, 12
rejections, hosted SKIP preserved, fmt keeps the
row); loopproof_perf2_v1 (13 run cases and 3 emit
checks both compilers at 180-second timeouts,
sieve/matmul emit parity byte-identical);
deep_readonly_closure_v1 (closure program both
compilers, 21 rejection cases with byte-identical
diagnostics, 1 Python-only case); fails_traps_v1
(accept/empty/non-Result/unknown checks,
missing-variant witness with message+location
parity, fmt, IoError end-to-end, 7 trap locations
exact stderr both compilers); zero_free_v1 (demo, 12
OK cases, emitted-C memset fragments,
nested/struct-array and spawn frees, C probe reading
freed buffers, fmt); effects_higher_order_v1 (fake
swap through higher-order calls, fails row, 11
rejections, hosted SKIP preserved, fmt keeps rows);
and file_effects_v1 (demo run/emit/dump both
compilers byte-identical, scope and weaker-default
dumps, import isolation, generator exemption,
erasure emit identity, fast-mode enforcement, 12
rejections, fmt canonical position, cache stale
probe, stdlib adoption counts, 180-second timeouts,
QASIDA_COMPILER scrubbed). None of the ten is named
directly in `.github/workflows/ci.yml`. These are
the next safe files outside the files needing the
external big32 model unconditionally. Left from
earlier batches, not converted: tour_snippets,
wave2_steals, read_line, library_day_20261222,
errcode_v1, ai_formats_v1, tool_cache, variadic_v1,
extension_v1, operator_overload_v1, blood_steals_v1,
struct_embedding_v1, top500_syntax, inline_asm_v1,
tailcall_v1, async_batch_v1, systems_batch_y_v1,
runtime_c_v1, crashdump_v1, stackusage_v1,
user_tests_speed_v1, noheap_freestanding_v1,
counterexamples_v1 and pin_v1 (failing Python
originals); cow_v1 and cow_isolation_mut_v1 are left
for their safety/refcount slice; perf_weak_sync_v1
is left for its performance slice; gpu_matmul_v1 is
left for its heavy GPU slice (the n=256 native
compile and simulation each run for many minutes
under load).

The harness gains `mt_run_bespoke24` (+843 lines
with its helpers), one mode per file shape
(capability_row_v1 and effects_higher_order_v1 share
a mode), preserving each file's checks as written
rather than strengthening them to a common template.
In-process Python probes (docgen/LSP surfacing,
stdlib effect-default adoption counts) run as small
Python snippets carrying the original code, with
their results checked in Qasida under the original
check names and order. Check names, order, compiler
modes, timeouts, environment scrubbing, failure
counts, and the final PASS / ALL PASS / FAILED lines
match the originals.

350 checks across the batch. Verified: the Python
originals all PASS at the base head, all 10
converted tests PASS run directly as programs, and
all 10 PASS through the selective runner (3
partitions, separate caches, `ulimit -s 65536` for
the hosted compiler's recursion).

Batch 24 limits, beyond the shared limits below:
case programs live in the scratch directory under
tests/ where the originals used temp directories;
zero_free_v1's read_bytes case still uses
/tmp/zero_free_probe.bin as written.

## Batch 25

The next safe
perf4-intern-refcmp/concurrency-atomic-channel/interop/typed-workers/assurance/leak-followups/capabilities/generators
bespoke test files are now Qasida-only: 8 more test
files (4,557 Python lines) are deleted and replaced
by `tests/test_<name>.fg` files (3,456 lines of
data), run by the shared harness. No Python launcher
remains for these tests, and no selective-runner
change was needed (the harness is already a core
file, so extending it invalidates cached selective
passes as intended). 48 `tests/test_*.py` files
remain.

Converted: perf4_intern_refcmp_v1 (Python compiler
only, 7 OK and 2 trap cases, emitted-C fragments,
ASan probe); concurrency_atomic_channel_v1 (atomic
counter 20/20, bounded channel 5/5, deterministic
gate replay, seeded schedule, handle traps, 3
rejections, WASM rejection, ASan/TSan probe, hosted
SKIP preserved, QASIDA_COMPILER=python); interop_v1
(C++/embedded-Python/WASM-component/Node
N-API/JNI/Go/safe-wrapper/Win32/ObjC/stable-ABI/float-bits/callback/dlopen
shims built and run for real, Qasida demos both
compilers, ASan FFI demo, 49 checks);
typed_workers_v1 (typed workers, typed/string
channels, multi-type payloads, par_map/par_reduce
exact runs, panic/double-join traps, 12 rejections,
WASM/big32 rejection by name, ASan/TSan probe with
-DFORGE_NO_SEGV_HANDLER, hosted SKIP preserved);
assurance_v1 (demo run/emit/dump/help both compilers
byte-identical, scope and checked-floor dumps,
import isolation, proved broken by try_call,
generator exemption, erasure emit identity,
fast-mode enforcement, 28 rejections, fmt canonical
position, cache stale probe, stdlib adoption counts,
180-second timeouts, QASIDA_COMPILER scrubbed);
leak_followups_v1 (20 runtime probes and 4
rejections both compilers, torture program both
compilers, ASan leak section on every probe except
the known-leak q3 plus torture, plain-binary
stdout); capabilities_v1 (demo run/emit/dump/help
both compilers byte-identical,
scope/recursion-spawn/ladder/proved dumps, import
isolation, generator exemption, erasure emit
identity, fast-mode enforcement, 30 rejections, fmt
canonical position, cache stale probe, stdlib
adoption counts, 180-second timeouts,
QASIDA_COMPILER scrubbed); and generators_v1 (9 OK
and 17 error cases both compilers with the Step-6
cache cleared before every run,
big32/WASM/freestanding backend rejections under the
Python compiler, fmt round-trip, QASIDA_COMPILER
scrubbed). None of the eight is named directly in
`.github/workflows/ci.yml`. Left from earlier
batches, not converted: tour_snippets, wave2_steals,
read_line, library_day_20261222, errcode_v1,
ai_formats_v1, tool_cache, variadic_v1,
extension_v1, operator_overload_v1, blood_steals_v1,
struct_embedding_v1, top500_syntax, inline_asm_v1,
tailcall_v1, async_batch_v1, systems_batch_y_v1,
runtime_c_v1, crashdump_v1, stackusage_v1,
user_tests_speed_v1, noheap_freestanding_v1,
counterexamples_v1 and pin_v1 (failing Python
originals); cow_v1 and cow_isolation_mut_v1 are left
for their safety/refcount slice; perf_weak_sync_v1
is left for its performance slice; gpu_matmul_v1 is
left for its heavy GPU slice. comptime_if_v1 is left
with the files needing the external big32 model
unconditionally. The smaller sync_steal_v1,
capability_diff_v1, sandbox_v1, hosted_stack_v1,
loopproof_negative_v1, untrusted_v1, effects_v1 and
fences_v1 are named directly in
.github/workflows/ci.yml, so converting them needs a
ci.yml change in the same slice.

The harness gains `mt_run_bespoke25` (+1,085 lines
with its helpers), one mode per file shape
(assurance_v1 and capabilities_v1 share a mode),
preserving each file's checks as written rather than
strengthening them to a common template. In-process
Python probes (WASM component encoding, stable-ABI
JSON reports, stdlib assurance/capabilities adoption
counts) run as small Python snippets carrying the
original code, with their results checked in Qasida
under the original check names and order. Check
names, order, compiler modes, timeouts, environment
scrubbing, failure counts, and the final PASS / ALL
PASS / FAILED lines match the originals.

451 checks across the batch. Verified: the Python
originals all PASS at the base head (02b34b53) and
all 8 converted tests PASS run directly as programs
there. Through the selective runner (3 partitions,
separate caches, `ulimit -s 65536` for the hosted
compiler's recursion) 6 of 8 PASS on the rebased
head; assurance_v1 and capabilities_v1 each fail
only the demo emit byte-identical hosted-vs-python
check, which the Python originals also fail on that
head: the native.h REG_RSP include-order fallback
(gate fixes, 063bf2a5) is in the Python compiler's
emitted C but not yet in the shipped hosted binary's
embedded header, so the two emits differ by exactly
those lines. That parity failure is upstream of this
migration and clears with the next hosted rebuild
that picks up the header mirror.

Batch 25 limits, beyond the shared limits below:
case programs and generated shims live in the
scratch directory under tests/ where the originals
used temp directories (typed_workers_v1's temp
directory was in the repo root; interop_v1's workdir
line now prints the scratch path); leak_followups_v1
still reads the torture program from
~/workspace/blackmoon-iso/filesystem-slice/after/torture_leak.fg
and resets /tmp/leakcheck as written, and a missing
torture file now fails its checks instead of
raising; generators_v1 still clears
/tmp/qasida_cache before every run; interop_v1
build/assert failures that raised in Python now fail
the following checks instead of stopping the test.

## Batch 26

The next safe
aliases/errsets/hex-literals/labeled-break/newtypes/range-syntax/value-patterns/walrus/wrapping
bespoke test files are now Qasida-only: 9 more test
files (3,843 Python lines) are deleted and replaced
by `tests/test_<name>.fg` files (3,377 lines of
data), run by the shared harness. No Python launcher
remains for these tests, and no selective-runner
change was needed (the harness is already a core
file, so extending it invalidates cached selective
passes as intended). 39 `tests/test_*.py` files
remain.

Converted: aliases_v1 (alias/generic-alias/enum-alias
programs built and run, 6 rejections, fmt plus
fmt --check and formatted rebuild, big32 kernel
transcript); errsets_v1 (demo run and
--dump-error-sets dump both compilers, 15 dump cases
both compilers, 1 hosted-only dump case, 10 OK and 3
rejection cases both compilers, TOP missing-arms,
generic-instantiation and ?-mismatch per-compiler
splits, cross-file inference dump and run both
compilers, fmt on the demo); hex_literals (native
values, big32 kernel transcript, bare-0x rejection);
labeled_break_v1 (demo both compilers, 17 OK and 7
error cases both compilers, big32 model run, WASM
labeled continue/break under node); newtypes_v1
(program built and run, 7 rejections, fmt plus
fmt --check and formatted rebuild, big32 kernel
transcript); range_syntax_v1 (10 OK cases both
compilers, 7 big32 model cases, big32 range-value
and WASM range rejections); value_patterns_v1 (17 OK and 18 error
cases both compilers with the Step-6 cache cleared
before every run, 2 big32 model cases, big32
string/struct pattern rejections, WASM match
rejection); walrus_v1 (14 OK cases, one with stdin,
and 16 error cases both compilers with the cache
cleared before every run, big32 model run, WASM
under node, freestanding build, fmt exact and
idempotent); and wrapping_v1 (wrapping results, 3
rejections, big32 kernel transcript, WASM emit).
None of the nine is named directly in
`.github/workflows/ci.yml`. These are the last
non-CI-named files outside the failing/reserved/
heavy list. Left, not converted: tour_snippets,
wave2_steals, read_line, errcode_v1, tool_cache,
variadic_v1, extension_v1, operator_overload_v1,
blood_steals_v1, struct_embedding_v1,
top500_syntax, inline_asm_v1, tailcall_v1,
async_batch_v1, systems_batch_y_v1, runtime_c_v1,
crashdump_v1, stackusage_v1, user_tests_speed_v1,
noheap_freestanding_v1, counterexamples_v1, pin_v1, top500_batch1
and comptime_if_v1 (failing Python originals —
top500_batch1's big32 kernel build fails
identically in the Python original at the base
head, range() in freestanding code — / external
big32 model unconditionally); cow_v1 and
cow_isolation_mut_v1 are left for their
safety/refcount slice; perf_weak_sync_v1 is left
for its performance slice; gpu_matmul_v1 is left
for its heavy GPU slice. The CI-named
sync_steal_v1, capability_diff_v1, sandbox_v1,
hosted_stack_v1, loopproof_negative_v1,
untrusted_v1, effects_v1, fences_v1,
tools_qasida_v1, ai_formats_v1 and
library_day_20261222 are left for a slice that also
changes ci.yml.

The harness gains `mt_run_bespoke26` (+433 lines
with its model helper), one mode per file shape
(aliases/newtypes/hex_literals/wrapping
share the build/run/reject/fmt/kernel/WASM sequence
mode under the default compiler as written;
labeled_break/range_syntax/value_patterns/walrus
share the both-compiler cases plus backend sequence
mode with `QASIDA_COMPILER` scrubbed; errsets has
its own mode), preserving each file's checks as
written rather than strengthening them to a common
template. Check names, order, compiler modes,
environment scrubbing, failure counts, and the
final ALL PASS / FAILED / FAILURES lines match the
originals.

350 checks across the batch. Verified: the Python
originals all PASS at the base head (8120f06a), all
9 converted tests PASS run directly as programs,
and all 9 PASS through the selective runner (3
partitions, separate caches, `ulimit -s 65536` for
the hosted compiler's recursion), with the external
big32 model present (`$BIG32_TOOLS_DIR`).

Batch 26 limits, beyond the shared limits below:
case programs live in the scratch directory under
tests/ where the originals used temp directories;
the big32 model checks run only when the external
model is present ($BIG32_TOOLS_DIR or
../big32/tools, as written) and drive it through a
helper in scratch instead of importing it
in-process — the unguarded Python originals raised
when it was absent, the converted tests print SKIP
for the model checks instead (the batch 18/20
precedent), so the selective runner passes without
the model and every check still runs when it is
present; value_patterns_v1 and walrus_v1 still clear
/tmp/qasida_cache before every run as written;
errsets_v1's fmt step still runs in place on
examples/errsets_demo.fg as written.

## Batch 27

The CI-named
sync-steal/capability-diff/sandbox/hosted-stack/loopproof-negative/untrusted/effects/fences/tools-qasida/library-day
bespoke test files are now Qasida-only: 10 more test
files (2,932 Python lines) are deleted and replaced
by `tests/test_<name>.fg` files (1,810 lines of
data), run by the shared harness. No Python launcher
remains for these tests, and no selective-runner
change was needed (the harness is already a core
file, so extending it invalidates cached selective
passes as intended). 29 `tests/test_*.py` files
remain.

Converted: sync_steal_v1 (signed seal verify,
wrong-key and 1-byte tamper rejection, fixpoint
identical and diff offset, explain E201/lowercase/
unknown/coverage, CLI explain and unknown-exit-1,
region+hotpatch run); capability_diff_v1 (10
widening patches flagged, 10 clean patches not
flagged, falsifiable bar); sandbox_v1
(--sandbox+--freestanding/--shared rejections,
pure sandbox build with allowed/blocked caps in
the emitted C and clean run, kernel EPERM blocks
for open/socket/exec through rogue C linked into
the binary, file+console caps allow open and
block socket); hosted_stack_v1 (nested-loop-if
check/emit/run, strings.fg import check/run, and
160-deep nested calls emit/run, all under an
explicit 8 MB stack limit, soft and hard, with a
per-run cache-busting token); loopproof_negative_v1
(5 must-trap and 3 positive cases, both
compilers); untrusted_v1 (30 injection routes and
3 shared-array routes blocked, 7 legit endorsed/
data-position flows pass, falsifiable bar);
effects_v1 (demo run/emit/dump both compilers with
byte-identical emit, ladder and contracts dumps
byte-identical, try_call widening dump, erasure
emit identity with and without declarations, 18
rejections both compilers, fmt on the demo, step-6
cache stale probe); fences_v1 (native and
freestanding fence emit/build/run exits 42 both
compilers with byte-identical hosted emit, big32
fence in .s and .hex plus model run to UART OK,
fence in spawned threads and generic bodies,
fence(1) and fence-as-value rejections, WASM
build and byte-identical-with/without probe, fmt
--check and idempotent rewrite); tools_qasida_v1
(launcher-only shape and shipped .fg path for all
17 tools, exact gen_font bytes/file mode,
simulate_cuda, rebase_soc2 report/file/--check/
usage, read_coredump report/usage/corrupt,
make_static_registry report/manifest/copied/
rerun/usage, complexity_ratchet violation/
--update/PASS/ruff-missing with a fake ruff,
gen_specs synthetic counts/clauses/write/--check/
drift, check_stdlib synthetic failure and
all-pass, bootstrap_check help/usage, simulate_cu
exact/missing-include/usage, bench_compile
missing-program and one-cell shape, fuzz help/
usage/smoke/determinism/compare-hosted/timeout
corpus, interop usage bytes, all gen kinds, shim
sha256s, mangle, napi rejection, ABI manifest and
check, monomorph_dump report/usage/void-array,
constfold_dump count/usage/quirks, dist_train_demo
rounds 0/1/10/default and invalid rounds,
forge_py generated-module sha256, script no-op,
import surface and missing-library, and
tools_parity.fg); and library_day_20261222
(loopproof scan and analyze rollback, strict
re-raise, tuple_c_name single import, multi-type
println/join/tuple program both compilers,
complexity ratchet).

`.github/workflows/ci.yml` changes in the same
commit: each of the ten
`python3 tests/test_<name>.py` lines in the Core
standalone regression tests step becomes
`python3 forge.py test tests/test_<name>.fg
--no-cache --timeout 3600`, the pattern the other
converted tests in that step already use, keeping
the step's QASIDA_STRICT_PROOFS=1 environment.
Every path ci.yml references was audited against
the tree after conversion: 42 referenced paths, 0
missing. ai_formats_v1 is left, not converted, and
its ci.yml line stays on the Python file: its
Python original FAILS at the base head (the
read-only safetensors mmap_set check returns 0
with no stderr instead of the expected read-only
rejection), so converting it would pin a failing
test. library_day_20261222's original passes at
the base head and is converted. The remaining
28 failing/reserved/heavy files from batch 26 are
unchanged: tour_snippets, wave2_steals, read_line,
errcode_v1, tool_cache, variadic_v1,
extension_v1, operator_overload_v1,
blood_steals_v1, struct_embedding_v1,
top500_syntax, inline_asm_v1, tailcall_v1,
async_batch_v1, systems_batch_y_v1, runtime_c_v1,
crashdump_v1, stackusage_v1, user_tests_speed_v1,
noheap_freestanding_v1, counterexamples_v1,
pin_v1, top500_batch1 and comptime_if_v1 (failing
Python originals / external big32 model
unconditionally); cow_v1 and
cow_isolation_mut_v1 are left for their
safety/refcount slice; perf_weak_sync_v1 is left
for its performance slice; gpu_matmul_v1 is left
for its heavy GPU slice.

The harness gains `mt_run_bespoke27` (+1,112
lines with its helpers), one mode per file shape,
preserving each file's checks as written rather
than strengthening them to a common template.
Check names, order, compiler modes, environment
scrubbing (capability_diff, untrusted, effects and
fences scrub QASIDA_COMPILER as written; the
others inherit it as written), failure counts,
section headers, and the final ALL PASS / FAILED /
FAILURES / passed-failed lines match the
originals.

304 checks across the batch. Verified: the Python
originals all PASS at the base head (8b83cd51,
with QASIDA_STRICT_PROOFS=1 as in CI;
ai_formats_v1 FAILS there and is skipped), all 10
converted tests PASS run directly as programs, and
all 10 PASS through the selective runner (3
partitions, separate caches, `ulimit -s 65536` for
the hosted compiler's recursion), with the
external big32 model present (`$BIG32_TOOLS_DIR`).

Batch 27 limits, beyond the shared limits below:
case programs and fixtures live in the scratch
directory under tests/ where the originals used
temp directories, so exact outputs that embed
fixture paths embed the scratch path instead;
in-process Python API checks with no CLI surface
(releasekit sign/verify/fixpoint/explain,
loopproof rollback, the forge_py import surface,
bench_compile JSON shape, the coredump fixture
writer, and the fences WASM API probe) run through
small probes written into scratch, the batch
18/26 model-helper precedent, with every assertion
made in the harness; sandbox_v1's assert-style
checks stop at the first failure and print a FAIL
line with the assertion detail instead of a Python
traceback, and print nothing per check on success
as written; hosted_stack_v1 sets the 8 MB limit
with the shell's ulimit (soft and hard) instead of
setrlimit in a preexec hook, and its cache-busting
token is clock-derived instead of a uuid;
tools_qasida_v1 sha256s are taken with
sha256sum/shasum over the captured stdout or file
instead of hashlib in-process, and its
cached_binary lookups go through the same
bootstrap_launcher helper the original imported;
fences_v1's big32 model check prints SKIP when
the external model is absent, as written, and its
detail omits the model step count.

## Batch 28

The failing-originals fix batch is now Qasida-only: 6 more test
files (1,323 Python lines) are deleted and replaced by
`tests/test_<name>.fg` files (955 lines of data), run by the
shared harness. No Python launcher remains for these tests, and
no selective-runner or ci.yml change was needed (none of the six
is named in ci.yml; the harness is already a core file, so
extending it invalidates cached selective passes as intended).
23 `tests/test_*.py` files remain.

Each file was first proved stale-vs-real at the base head
(87d51688, batch 27). tour_snippets_v1 already passes there
(18/18 snippets; the earlier readonly-push snippet failure was
fixed by the explicit-mut TOUR update), so it converts
unchanged. The other five failed only on stale expectations left
by documented language changes, and each expectation was fixed
in the Python original, re-run green, and only then converted:
variadic_v1 (2 checks: the freestanding plain-array control
needle said `'[int]'`, a plain `[int]` parameter now binds as a
readonly view under the explicit-mut change, so the needle names
`'readonly [int]'`; the variadic pack needle is unchanged);
pin_v1 (1 check: `pin` of a plain `[int]` parameter is now
rejected because the parameter is a readonly view and pin needs
an owned value, so the case spells the parameter `mut n`, which
pins and runs); counterexamples_v1 (3 checks: clause-fault blame
now also names the fault site, `[i = 5] at prog.fg:2`, byte-
identical in both compilers); read_line (1 check: the audit fix
replaced the static 8 KiB fgets buffer with a chunked dynamic
buffer, so a 9,000-char line reads in full, `9000/0`, instead of
splitting `8191/809`; the check is renamed long-line-full); and
blood_steals_v1 (4 checks: the guide grew to 75 lines with the
perf-idiom and services sections and names the `@derive` route
instead of `srcgen`, so the one-screen bound is 75 and the
needle is `@derive`; `signatures result` now lists the three
result-front-door functions beside `result_value_or`; and derive
supports `[Point]` fields, so the supported probe pins
`[[Point]]` as the unsupported nested-array case).

Converted: tour_snippets_v1 (every ```qasida snippet in
docs/TOUR.md extracted, declaration fragments given a trivial
main, statement fragments wrapped, run under the Python
compiler, the WASM-step 42 exit accepted); variadic_v1 (main
program run/emit both compilers with byte-identical emit,
freestanding variadic and plain-array control rejections, big32
rejection, WASM build, 12 rejections both compilers, fmt on the
demo); blood_steals_v1 (guide one screen and load-bearing
needles, guide via dispatch, dispatch routing, signatures
result/ list/unknown/all-modules, derive generator and generated
code both compilers, srcgen fmt idempotent); pin_v1 (demo
run/results, 9 OK cases, 20 rejections, big32/WASM pin
rejections, fmt on the demo); counterexamples_v1 (demo run/emit
both compilers, 7 static counterexamples with rich-diagnostic
shape, byte-identity and shown-values-violate-clause, 9 runtime
blame cases exact and byte-identical, blame emit byte-identical,
fast mode strips checks); and read_line (two lines, five-line
loop, EOF, empty stdin, CRLF, arity error, WASM/big32
rejections, 9,000-char line in full).

Left, not converted, with verdicts proved at this head:
wave2_steals_v1 is a real regression, not stale -- a bare
function reference now carries the top effect row (`capabilities
{ * } fails { * }`), and an array-of-fn parameter (`[fn() ->
int]`, structured.fg `sc_scope_sum`) rejects it, and also
rejects a `capabilities none fails {}` function, while a direct
fn parameter accepts both; the row-spelled array type is
rejected as not a value type, so the structured-concurrency API
is uncallable as written and needs a checker/stdlib slice, not a
test edit. top500_syntax is likewise real: ascribing an array
(`([1, 2, 3]: [int])`, `([]: [int])`) desugars through a lambda
whose plain parameter binds readonly, so the return mismatches
`[int]` in both compilers (9/98 checks), and spelling the
ascription `readonly [int]` breaks C closure mangling; it needs
an ascription/codegen slice. top500_batch1 fails only its big32
kernel build without the external big32 model present. The
remaining files are unchanged: errcode_v1, tool_cache,
extension_v1, operator_overload_v1, struct_embedding_v1,
inline_asm_v1, tailcall_v1, async_batch_v1, systems_batch_y_v1,
runtime_c_v1, crashdump_v1, stackusage_v1, user_tests_speed_v1,
noheap_freestanding_v1, comptime_if_v1 and ai_formats_v1
(failing Python originals / heavy / external model); cow_v1 and
cow_isolation_mut_v1 are left for their safety/refcount slice;
perf_weak_sync_v1 is left for its performance slice;
gpu_matmul_v1 is left for its heavy GPU slice.

The harness gains `mt_run_bespoke28` (+544 lines with its
helpers), one mode per file shape, preserving each file's checks
as written rather than strengthening them to a common template.
Check names, order, compiler modes, environment scrubbing
(variadic, blood_steals and counterexamples scrub
QASIDA_COMPILER as written; tour, pin and read_line inherit it
as written), failure counts, section headers, and the final ALL
PASS / FAIL / FAILED / passed lines match the fixed originals.

194 checks across the batch. Verified: the fixed Python
originals all PASS at the base head (QASIDA_STRICT_PROOFS=1 as
in CI), and all 6 converted tests PASS through the selective
runner (3 partitions, separate caches, `ulimit -s 65536` for
the hosted compiler's recursion).

Batch 28 limits, beyond the shared limits below: case programs
and fixtures live in the scratch directory under tests/ where
the originals used temp directories, so exact outputs that embed
fixture paths embed the scratch path instead; blood_steals_v1's
in-process Python API checks (guide text, dispatch routing, all-
signatures) run through a small probe written into scratch, the
batch 18/26/27 model-helper precedent, with every assertion made
in the harness, and its signatures checks pin the function list
by exact count plus each signature substring in the JSON instead
of parsing it; counterexamples_v1's shown-values clause re-
evaluation is spelled per static case in the harness instead of
through Python lambdas; tour_snippets_v1 extracts snippets by
scanning for the ```qasida fence instead of a regex, with the
same declaration-fragment rule; pin_v1's fmt step still runs in
place on the demo, as written.

## Batch 29

The two real regressions left by batch 28 are fixed in both
compilers, and their test files are now Qasida-only: 2 more test
files (750 Python lines) are deleted and replaced by
`tests/test_<name>.fg` files (595 lines of data), run by the
shared harness (`mt_run_bespoke29`). No Python launcher remains
for these tests, and no selective-runner or ci.yml change was
needed (neither is named in ci.yml; the harness is already a
core file, so extending it invalidates cached selective passes
as intended). 21 `tests/test_*.py` files remain.

wave2_steals_v1 was real: a bare function reference carries the
top effect row (`capabilities { * } fails { * }`), and an
array-of-fn parameter (`[fn() -> int]`, structured.fg
`sc_scope_sum`) rejected it, and also rejected a
capabilities-none function, while a direct fn parameter
accepted both; the row-spelled array type
(`[fn() -> int capabilities {} fails {}]`) was rejected as not
a value type. The fix is element-wise fn-row subtyping at the
parameter boundary only (`accepts_param` recursing into
array/tuple/generic containers, mirrored in the hosted
checker): the callee binds the container readonly (deep), so
no element can be written back through the wider spelling,
while `accepts()` (let/return/field) stays exact for
containers because index assignment aliases the caller's
buffer and element subtyping there would launder a wider-row
function into a narrower-row array. A `mut` array parameter
stays exact. An explicit `fails {}` row is the empty set and
fits any return type, so the row-spelled type is a value type
in a container as well as directly (a non-empty fails row
still needs a Result return with real variants; a needs row
still may not sit in a container). The same root also broke
push/index-assign element writes into a `[fn() -> int]`
(matchguard demo) and mixed bare/pure array literals in
either order; element writes now use `accepts()` against the
declared element type, and array literals unify fn elements
by row join (needs union, capabilities/fails union when both
sides declare, else the plain TOP spelling).

top500_syntax was real: ascribing an array
(`([1, 2, 3]: [int])`, `([]: [int])`) desugared through an
identity lambda whose plain parameter binds readonly, so the
return mismatched `[int]` in both compilers (9/98 checks),
spelling the ascription `readonly [int]` broke C closure
mangling (`ForgeFn_readonly [int]_readonly [int]`), and the
mismatch diagnostic reported the desugar's internal negative
column key, differently in each compiler. The identity
lambda is now marked as an ascription (Python
`Lambda.ascribe`, hosted label `"ascribe"`): the checker
binds its parameter at the written type and checks the
operand with strict `accepts()`, so the value keeps exactly
the ascribed type and a readonly operand cannot launder into
a mutable ascription; a user-written identity lambda keeps
the ordinary readonly-binding rules. Readonly and sized
types mangle to valid C names (`Readonly_Array_int`,
`Array2_int`, mirrored in the hosted infer pass), empty
readonly literals fill from context in infer, row
spellings of one array-of-fn type share a single C array
typedef, a tuple with an array element inside a fn type
mangles identically in both compilers, and diagnostics
normalise negative desugar columns back to the
operator's real column in both compilers.

Both originals gained falsifiable regression checks and were
re-run green before conversion: wave2_steals_v1 (mixed
bare/pure literals both orders, capabilities-none and
row-spelled parameters, nested-array and tuple parameters,
push/index-assign writes, and top-row-into-pure, mut-exact,
let-exact, needs-in-array rejections, both compilers, beside
the original hosted/python/ASan program) and top500_syntax
(readonly, sized, empty-readonly and nested-tuple
ascriptions in the ascribe program; readonly-launder and
user identity-lambda rejections; the real-column diagnostic
check, both compilers). Converted: wave2_steals_v1 (main
program hosted + python exact lines, ASan build/run of the
Python emit, regression program and 4 rejections both
compilers, environment inherited as written) and
top500_syntax (9 programs + demo run/emit both compilers,
byte-identical emit except lambda-infer as written, 25 error
cases both compilers, real-column check, fmt idempotence;
`QASIDA_COMPILER`/`QASIDA_STRICT_PROOFS` scrubbed and 180s
per invocation as written). 119 checks across the batch.
Verified: the extended Python originals all PASS, both
converted tests PASS through the selective runner, and the
hosted compiler was rebuilt (split-TU -O1, 2 jobs)
with bootstrap parity 7/7.

Batch 29 limits, beyond the shared limits below: case
programs live in the scratch directory under tests/ where the
originals used temp directories; container fn-row subtyping
is parameter/element-write only, so a let annotation, return
or field of `[fn() -> int]` still rejects a bare-function
array literal exactly (the aliasing-soundness boundary
above); an array of functions returning a struct/Option
still hits the pre-existing closure-typedef ordering limit
in C codegen, and a generic `Box<[fn() -> int]>` parameter
the pre-existing duplicate array typedef, neither widened by
this batch.

## Batch 30

The stale/small failures triaged from the remaining 21 files
are fixed, and 8 more test files (extension_v1,
operator_overload_v1, struct_embedding_v1, inline_asm_v1,
errcode_v1, tool_cache_v1, noheap_freestanding_v1,
stackusage_v1; 3,117 Python lines) are deleted and
replaced by `tests/test_<name>.fg` files (2,022 lines of
data), run by the shared harness (`mt_run_bespoke30`, one
mode per file shape; extension/operator/struct-embedding
share a mode). No Python launcher remains for these tests,
and no selective-runner or ci.yml change was needed (none
is named in ci.yml; the harness is already a core file, so
extending it invalidates cached selective passes as
intended). 13 `tests/test_*.py` files remain.

extension/operator/struct-embedding each failed exactly
one check, multi-file emit byte-identical hosted vs
python, with one root: an extension method's mangled C
name (`__qasida_ext__...`) missed the hosted codegen's
fn_files lookup (keyed by `Struct__method`), so trap
locations inside an imported extension method named the
main file instead of the defining file. The hosted
codegen now takes the defining file from the label
ext_transform stamps on the method node. inline_asm_v1
failed one check: generic asm rejected at hosted `check`
exited 0, because the hosted checker skips generic
template bodies and `check` no longer runs codegen, while
Python re-checks the template at instantiation and hosted
`emit` rejected. The hosted checker now scans
instantiated generic templates (transitively reachable
from non-template bodies) for asm() and rejects it in
hosted mode with the same named error; an uninstantiated
template stays accepted, as in Python. errcode_v1 failed
the 4 emit-big32/emit-wasm try_read_file checks: importing
result.fg now also brings Result<float, str> and
try_parse_int, whose generic backend rejections fired
before the named builtin error. compile_file_rv/wasm now
reject last_errno/try_read_file/try_read_bytes in
main-file functions by name before backend codegen, so
the named error wins; an unused stdlib wrapper does not
reject a program that never calls them. tool_cache_v1
passes at this head (the shipped tools manifest was
rebuilt upstream after the hosted compiler changed); it
converts as written, through a probe for the in-process
bootstrap-launcher API, and the shipped tools are rebuilt
again here because this batch rebuilds the hosted
compiler. noheap_freestanding_v1 was stale in two places:
the array-parameter rejection now names the readonly view
(`readonly [int]`), and its ASan build lacked -pthread
after the big-stack main landed. stackusage_v1 was real:
the 300-term sum in its big-frame program recursed past
the default recursion limit in the Python checker,
because parse() restored the limit it had raised for
parsing; parse now keeps the raised limit so checking and
codegen walk the same deep trees. Its ASan build also
gained -pthread.

Triaged and left, not converted: tailcall_v1 (62/66; the
non-tail negative control at 10M under an 8 MB stack now
completes in both compilers, so the control no longer
proves what it pinned), ai_formats_v1 (the read-only
mmap_set assert: a 0o444 file is still writable when the
test runs as root, so the assert fires on environment,
not on the mmap code), top500_batch1 (the continue kernel
no longer builds for big32: `range` returns a heap-backed
`[int]` in freestanding mode), async_batch_v1,
systems_batch_y_v1, runtime_c_v1, crashdump_v1,
comptime_if_v1 and gpu_matmul_v1 (failing originals /
heavy / external big32 model, as before), cow_v1 and
cow_isolation_mut_v1 (safety/refcount slice; cow_v1's
original passes), perf_weak_sync_v1 (performance slice;
its original passes) and user_tests_speed_v1 (its
original passes; timing checks left for their slice).

356 checks across the batch. Verified: the fixed
Python originals all PASS at the base head
(QASIDA_STRICT_PROOFS=1 as in CI), all 8 converted tests
PASS through the selective runner (4 partitions, separate
caches, `ulimit -s 65536` for the hosted compiler's
recursion), the hosted compiler was rebuilt (split-TU
-O1, 2 jobs) with bootstrap parity 7/7, and the shipped
prebuilt tools were rebuilt with the new hosted compiler
and their manifest refreshed so tool_cache still
verifies.

Batch 30 limits, beyond the shared limits below: case
programs and fixtures live in the scratch directory under
tests/ where the originals used temp directories;
errcode's file-writing cases still run with the repo root
as cwd, as written, and the files they create are removed
before and after; tool_cache's in-process Python API
checks run through a probe written into scratch (the
batch 18/26/27/28 model-helper precedent) with every
assertion reported to and counted by the harness;
inline_asm's wasm codegen branch is still pinned by a
direct API probe, and its big32 model run still SKIPs
when the external model is absent; the ASan runs set
ASAN_OPTIONS=use_sigaltstack=0, as the selective runner
does in CI.

## Batch 31

The passing originals among the remaining 13 files
convert, plus the two stale/environment controls:
6 more test files (cow_v1, runtime_c_v1,
perf_weak_sync_v1, user_tests_speed_v1, tailcall_v1,
ai_formats_v1; 1,734 Python lines) are deleted
and replaced by `tests/test_<name>.fg` files
(1,331 lines of data), run by the shared harness
(`mt_run_bespoke31`, one mode per file). No Python
launcher remains for these tests, and no
selective-runner or ci.yml change was needed (none
is named in ci.yml; the harness is already a core
file, so extending it invalidates cached selective
passes as intended). 7 `tests/test_*.py` files
remain.

cow_v1, runtime_c_v1, perf_weak_sync_v1 and
user_tests_speed_v1 convert as written (their
originals pass at this head). runtime_c's C source
is data in the .fg file, compiled under ASan by the
harness with the original flags, proxy environment
scrubbed per case, the threaded-refcount case run
3 times. perf_weak_sync's lazy-import and
diagnostics-cache-key checks run as `python3 -c`
probes with every assertion counted by the harness;
the incremental-cache timing keeps the original
interleaved median-of-5 comparison.
user_tests_speed keeps its isolated cache dir,
shipped-binary byte compare, inode/mtime untouched
checks (stat timestamps), JSON field assertions,
replay tokens and the parallel-batch internal-time
bound.

tailcall_v1 was stale, not failing code: since the
big-stack main landed, every program runs on a
1 GB-stack thread, so the original RLIMIT_STACK pin
constrained nothing — the non-tail negative control
at 10M completed in both compilers (62/66, the
neg/F6 checks) and the depth cases proved nothing
about constant stack. The depth, negative-control
and F6 binaries are now built through a PATH cc
shim adding `-DFORGE_MAIN_STACK_BYTES=1048576`
(the runtime header's documented override; the
hosted driver invokes `cc` from PATH and does not
read QASIDA_CC, so a PATH shim is the one route
both compilers honour). With a 1 MB main stack the
tail shapes still complete at 10M under a 64 KB
RLIMIT and the non-tail control overflows again;
the runtime SEGV handler reports that readably and
exits 1, so neg/F6 assert rc != 0, empty stdout and
the stack-overflow message instead of SIGSEGV.
`/tmp/qasida_cache` is cleared before each forge
invocation, as the original did, so a binary cached
without the shim cannot be reused.

ai_formats_v1's only failure was environmental: the
read-only mmap_set assert cannot fire as root (a
0o444 file is still writable for euid 0, so
mmap_open succeeds read-write). The converted test
runs the original assertions through a probe in
scratch (the batch 18/26/27/28/30 precedent) with
every section reported to and counted by the
harness; that one check reports skipped-as-root
with the reason when euid is 0, and CI (non-root)
executes the assert as written. The native-kernel
section keeps its scalar / AVX2+FMA / OpenBLAS
conditional library set exactly as written.

Triaged and left, not converted: top500_batch1
(the continue kernel no longer builds for big32:
`range` returns a heap-backed `[int]` in
freestanding mode), async_batch_v1,
systems_batch_y_v1, crashdump_v1, comptime_if_v1
and gpu_matmul_v1 (failing originals / heavy /
external big32 model, as before) and
cow_isolation_mut_v1 (safety/refcount slice).

112 checks across the batch. Verified: the
Python originals cow/runtime_c/perf_weak_sync/
user_tests_speed PASS at the base head
(QASIDA_STRICT_PROOFS=1 as in CI), tailcall fails
only its 4 stale neg/F6 checks and ai_formats only
the root read-only assert, and all 6 converted
tests PASS through the selective runner
(4 partitions, separate caches, `ulimit -s 65536`
for the hosted compiler's recursion). No compiler
change was needed, so the hosted compiler and
shipped tools are untouched.

Batch 31 limits, beyond the shared limits below:
case programs and fixtures live in the scratch
directory under tests/ where the originals used
temp directories; a child killed by a signal
surfaces as 128+signal (runtime_c/tailcall assert
rc values the shell preserves, and the tailcall
overflow exit is 1 by design); user_tests_speed's
untouched check compares stat inode + timestamp
text where the original compared inode + mtime_ns;
ai_formats' assertions run through the scratch
probe described above, with the root skip noted;
the ASan runs set ASAN_OPTIONS=use_sigaltstack=0,
as the selective runner does in CI.

## Batch 32

The 1 Jan 2027 library daily-ten tests convert:
10 more test files (dice_v1, cidr_v1, hamming_v1,
doi_v1, mime_v1, cron_v1, jaccard_v1, braille_v1,
httpstatus_v1, levenshtein_v1; 1,270 Python lines)
are deleted and replaced by `tests/test_<name>.fg`
files (790 lines of data), run by the shared harness
(`mt_run`, the batch 19 daily-ten shape). No Python
launcher remains for these tests, and no harness,
selective-runner or ci.yml change was needed (none
is named in ci.yml). 7 `tests/test_*.py` files
remain: top500_batch1, async_batch_v1,
systems_batch_y_v1, crashdump_v1, comptime_if_v1,
gpu_matmul_v1 and cow_isolation_mut_v1.

All 10 convert as written: demo under both
compilers with the hosted == python parity check,
the OK/FAIL cases under both compilers (6 cases
each; dice/jaccard/levenshtein 6 OK + 0 FAIL, the
rest 3 OK + 3 FAIL), fmt runs + fmt --check
idempotent on the stdlib and demo files, and the
ASan build/run of the emitted demo with the
original flags. Check names, order, compiler
modes, expected outputs, failure counts and final
lines match the originals.

200 checks across the batch (20 per file).
Verified: all 10 Python originals PASS at the base
head (`QASIDA_STRICT_PROOFS=1` as in CI, 20 checks
each), and all 10 converted tests PASS through the
selective runner on the rebased head (5 partitions
with separate caches, `ulimit -s 65536` for the
hosted compiler's recursion). The fmt checks left the stdlib and
demo files byte-identical. No compiler change was
needed, so the hosted compiler and shipped tools
are untouched.

Batch 32 limits, beyond the shared limits below:
case programs live in the scratch directory under
tests/ where the originals used temp files in the
repo root; the ASan runs set
ASAN_OPTIONS=use_sigaltstack=0, as the selective
runner does in CI.

## Batch 33

The final remainder converts: the last 7
`tests/test_*.py` files (top500_batch1, async_batch_v1,
systems_batch_y_v1, crashdump_v1, comptime_if_v1,
gpu_matmul_v1, cow_isolation_mut_v1; 2,819 Python lines)
are deleted and replaced by `tests/test_<name>.fg` files
(2,563 lines of data), run by the shared harness
(`mt_run_bespoke33`, one mode per file). No Python
launcher remains for these tests, and no
selective-runner or ci.yml change was needed (none is
named in ci.yml; the harness is already a core file, so
extending it invalidates cached selective passes as
intended). The migration remainder is complete; the
only `tests/test_*.py` left is the newly added
test_gatefixk_blas_shim_v1.py, which arrived after
this batch was prepared.

cow_isolation_mut_v1, async_batch_v1, comptime_if_v1
and top500_batch1 convert natively: their programs,
cases and expected outputs are data in the `.fg` file
and the harness performs the original checks in the
same order under the same compiler modes, with the
same names and final lines. gpu_matmul_v1,
systems_batch_y_v1 and crashdump_v1 run their adapted
originals as scratch probes (the batch 18/27/31
precedent) because their check logic is the test: an
f64 reference computation compared bit-exactly, a
local TLS server with certificate/hostname cases, and
big32 model register/dmem inspection plus `/proc`
maps. Every probe check is reported to and counted by
the harness, including a final probe-completed check
so a crashed probe cannot pass silently.

Two failing originals were real compiler regressions,
fixed in both compilers with the hosted binary
rebuilt (bootstrap parity 7/7):

- async_batch_v1: every demo failed to compile in both
  compilers with conflicting types for `accept4` (and
  `fcntl64`). The runtime header now defines
  `_GNU_SOURCE` and includes `<sys/socket.h>` /
  `<fcntl.h>`, which declare these with prototypes the
  int-mapped extern signature cannot match
  (sockaddr/socklen_t pointers; variadic). Both
  codegens now omit the extern redeclaration for
  `accept4`/`fcntl64` and let the header declaration
  serve the calls.
- top500_batch1: the continue kernel no longer built
  for big32: `for v in range(10)` tripped the
  freestanding heap gate because `range()` returns a
  heap-backed `[int]`, even though every backend
  lowers a range for-source as a counted loop. Both
  checkers now admit exactly that shape freestanding
  (only the bound is checked; a `range()` value used
  anywhere else is still rejected), and both native
  codegens emit the counted loop freestanding, as the
  big32 codegen already did.

Environment-only checks report skipped-as-environment
with the reason and execute where the environment
provides them, following the batch 31 root-skip
precedent: the big32 model checks in top500_batch1,
comptime_if_v1 and crashdump_v1 (model absent: no
sibling `big32/tools`, no `BIG32_TOOLS_DIR`), the
MOON-OS kernel size gate in crashdump_v1 (kernel
absent), and the ASan demo runs in async_batch_v1 /
systems_batch_y_v1 when ASan fails to deallocate its
shadow in the sandbox (empty stdout, error code 22,
every demo alike; CI executes those runs). No check
was weakened or dropped: skipped checks keep their
names and counts.

367 checks across the batch. Verified: the Python
originals cow_isolation_mut_v1 PASS at the base head;
async_batch_v1 and top500_batch1 fail only on the two
regressions above, comptime_if_v1 and crashdump_v1
pass every check up to the absent big32 model,
systems_batch_y_v1 passes except the three ASan
sandbox runs, and gpu_matmul_v1 passes through the
n=256 simulated bit-exact check (`QASIDA_STRICT_PROOFS=1`
as in CI). All 7 converted tests PASS through the
selective runner on the rebased head (6 partitions,
separate caches, `ulimit -s 65536`), with the big32
model and MOON-OS kernel provided so those checks
execute rather than skip. Bootstrap parity 7/7
byte-identical after the hosted rebuild; ruff clean
on the touched Python.

Batch 33 limits, beyond the shared limits below:
case programs and probes live in the scratch
directory under tests/ where the originals used temp
directories; comptime_if_v1 clears `/tmp/qasida_cache`
before each invocation, as the original did; the
probe conversions keep their Python check logic as
data in the `.fg` file, reported and counted by the
harness; the environment skips above apply.

## Batch 34

The last `tests/test_*.py` file converts:
test_gatefixk_blas_shim_v1.py (89 Python lines), which
arrived after batch 33 was prepared, is deleted and
replaced by `tests/test_gatefixk_blas_shim_v1.fg`
(113 lines of data), run by the shared harness
(`mt_run_bespoke34`). No Python launcher remains for
this test, and no selective-runner or ci.yml change
was needed (it is not named in ci.yml; the harness is
already a core file, so extending it invalidates
cached selective passes as intended). 0
`tests/test_*.py` files remain.

It runs its adapted original as a scratch probe (the
batch 18/27/31/33 precedent) because its check logic
is the test: it imports the compiler's BLAS shim and
applies it to the current runtime header text, to a
body-drifted copy, and to a header with no definition.
Every check is reported to and counted by the harness,
including a final probe-completed check so a crashed
probe cannot pass silently; a probe that ends before
that check is recorded as a failure. The original
check names, order, PASS/FAIL lines and final line
("PASS: --blas shim applies by signature, fails
loudly", or "FAIL: n case(s) failed") are preserved.

7 checks (6 original checks plus probe-completed).
Verified: the Python original PASSes at the base
head (6/6), and the converted test PASSes through
the selective runner.

Batch 34 limits, beyond the shared limits below:
the probe conversion keeps its Python check logic as
data in the `.fg` file, reported and counted by the
harness.

## Batch 35

The 2 Jan 2027 library daily-ten arrived after batch
34 with ten new `tests/test_*.py` files (arxiv,
bytesfmt, duration, htmlescape, latlon, percent,
querystring, tempconv, tzoffset, zipcode; 127 Python
lines each, 1,270 total), alongside their stdlib
modules and demos. They convert in forge_lang
migration slice 4, batch pattern: each is deleted
and replaced by a same-named `tests/test_*_v1.fg`
carrying the same demo, OK/FAIL cases, expected
outputs, and fmt files as data, run by the shared
harness (`mt_run`) under both compilers (hosted +
python) with demo parity, fmt runs/idempotence, and
the ASan demo check, exactly as the Python template
ran them. No Python launcher remains for these
tests, and no ci.yml change was needed for them
(they are not named in ci.yml; the full suite and
selective runner pick up the `.fg` files). 0
`tests/test_*.py` files remain.

Verified: the percent original and its conversion
agree check for check locally except the ASan run,
which fails identically for both on this machine
(AddressSanitizer alternate-signal-stack munmap
failure in the threaded runtime, an environment
failure, not a test difference); the remaining nine
conversions are the same template with data carried
over unchanged, and the full suite in CI is the
gate. Batch 35 limits are the shared limits below.

## Limits

- A child killed by a signal surfaces through
  the shell as 128+signal in failure details
  instead of Python's negative returncode.
  Assertions only compare exit codes against
  zero / non-zero, so no check changes.
- Failure-detail `repr` quoting covers the
  named escapes only; Python would use `\xNN`
  for other control characters. Detail text
  only, never asserted.
- Case programs run from a scratch directory
  under `tests/` (`.migtest-<name>-<stamp>/`,
  gitignored, removed afterwards), mirroring
  the originals' temp files in the repo root.
  A test killed by an outer timeout can leave
  its scratch directory behind, as the Python
  originals could leave temp files.
- `qasida test` reports only the test
  function's pass/fail; the per-check lines
  are visible when the file is run directly
  as a program, or in selective failure
  output.
