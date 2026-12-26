"""Property-test replay tokens (`qasida replay`, Blood steal).

Blood prints the exact `--replay` command reproducing a minimal
failing case. Qasida's proptest.fg generates deterministic cases
from a seed but had no replay token; this encodes seed/count/
range/minimal-failing into one copy-pasteable token and
regenerates the identical case list (same LCG as proptest.fg:
1103515245/12345 masked by 2147483647).

Token: qasida-replay:v1:seed=7:count=535:lo=0:hi=1000:minimal=1
"""

_PREFIX = "qasida-replay:v1:"


def make_token(seed, count, lo, hi, minimal):
    return (f"{_PREFIX}seed={seed}:count={count}:lo={lo}:hi={hi}"
            f":minimal={minimal}")


def parse_token(token):
    token = token.strip()
    if not token.startswith(_PREFIX):
        raise ValueError(f"not a replay token: {token!r}")
    fields = {}
    for part in token[len(_PREFIX):].split(":"):
        name, _, value = part.partition("=")
        fields[name] = int(value)
    for required in ("seed", "count", "lo", "hi", "minimal"):
        if required not in fields:
            raise ValueError(f"replay token missing {required}")
    return fields


def replay_cases(seed, count, lo, hi):
    """Identical to proptest.fg pt_gen(seed, count, lo, hi)."""
    out, s, span = [], seed, hi - lo + 1
    for _ in range(count):
        s = (1103515245 * s + 12345) % 2147483647
        out.append(lo + s % span)
    return out
