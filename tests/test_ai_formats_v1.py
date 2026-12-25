#!/usr/bin/env python3
"""Tests for Qasida Phase C AI inference components:
  - forge_lang/stdlib/safetensors.fg (zero-copy mmap F32/F16/BF16 + bounds checks)
  - forge_lang/stdlib/gguf.fg (GGUF v3 header, KV skipping, F32/F16/Q8_0/Q4_0)
  - forge_lang/stdlib/json_schema_gen.fg (logit masking + JSON key/enum validation)
  - forge_lang/runtime/ai_kernels.c (f32, Q8_0, Q4_0, RMSNorm, Softmax, SiLU, OpenBLAS)
  - examples/slm_mmap_demo.fg (end-to-end single-binary SLM forward from mmap safetensors)
"""

import ctypes
import json
import math
import os
import struct
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(REPO, "forge.py")
AI_KERNELS_C = os.path.join(REPO, "forge_lang", "runtime", "ai_kernels.c")
OPENBLAS_SO = "/lib/x86_64-linux-gnu/libopenblas.so.0"


def _run(*cmd, cwd=REPO):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)


def _write_safetensors(path, tensors, metadata=None):
    """Write a real Hugging Face safetensors file from [(name, dtype, shape, raw_bytes)]."""
    header = {}
    if metadata:
        header["__metadata__"] = metadata
    payload = bytearray()
    for name, dtype, shape, raw in tensors:
        start = len(payload)
        payload.extend(raw)
        header[name] = {
            "dtype": dtype,
            "shape": list(shape),
            "data_offsets": [start, len(payload)],
        }
    hdr_bytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
    data = struct.pack("<Q", len(hdr_bytes)) + hdr_bytes + bytes(payload)
    with open(path, "wb") as f:
        f.write(data)
    return len(data)


def _f32_to_bf16_u16(val):
    bits = struct.unpack("<I", struct.pack("<f", val))[0]
    return (bits >> 16) & 0xFFFF


def _write_gguf_v3(path, q8_vals, q4_vals, f32_vals):
    """Write a real GGUF v3 file with metadata KVs and F32/Q8_0/Q4_0 tensors."""
    def gguf_str(s):
        b = s.encode("utf-8")
        return struct.pack("<Q", len(b)) + b

    # Build Q8_0 block (scale f16 + 32 int8).
    q8_scale = 0.25
    q8_ints = [max(-127, min(127, round(v / q8_scale))) for v in q8_vals]
    q8_raw = struct.pack("<e", q8_scale) + bytes(q & 0xFF for q in q8_ints)
    q8_expected = [q * q8_scale for q in q8_ints]

    # Build Q4_0 block (scale f16 + 16 packed nibble bytes: lo=0..15, hi=16..31).
    q4_scale = 0.5
    q4_qs = [max(0, min(15, round(v / q4_scale) + 8)) for v in q4_vals]
    q4_packed = bytes((q4_qs[i] & 0xF) | ((q4_qs[i + 16] & 0xF) << 4) for i in range(16))
    q4_raw = struct.pack("<e", q4_scale) + q4_packed
    q4_expected = [(q - 8) * q4_scale for q in q4_qs]

    f32_raw = struct.pack(f"<{len(f32_vals)}f", *f32_vals)

    out = bytearray()
    # Magic "GGUF", version 3, tensor_count=3, kv_count=3
    out.extend(b"GGUF")
    out.extend(struct.pack("<IQQ", 3, 3, 3))
    # KV 1: string metadata
    out.extend(gguf_str("general.architecture"))
    out.extend(struct.pack("<I", 8))  # STRING
    out.extend(gguf_str("qasida-tiny"))
    # KV 2: u32 array metadata
    out.extend(gguf_str("general.tags_len"))
    out.extend(struct.pack("<IIQ", 9, 4, 2))  # ARRAY of UINT32, len 2
    out.extend(struct.pack("<II", 7, 9))
    # KV 3: custom general.alignment = 64 (UINT32)
    out.extend(gguf_str("general.alignment"))
    out.extend(struct.pack("<II", 4, 64))

    # Align data offsets within data blob.
    off_f32 = 0
    off_q8 = off_f32 + len(f32_raw)
    off_q4 = off_q8 + len(q8_raw)

    for name, n_elem, gtype, off in (
        ("w_f32", len(f32_vals), 0, off_f32),
        ("w_q8", 32, 8, off_q8),
        ("w_q4", 32, 2, off_q4),
    ):
        out.extend(gguf_str(name))
        out.extend(struct.pack("<IQ", 1, n_elem))
        out.extend(struct.pack("<IQ", gtype, off))

    rem = len(out) % 64
    if rem:
        out.extend(b"\x00" * (64 - rem))
    out.extend(f32_raw)
    out.extend(q8_raw)
    out.extend(q4_raw)
    with open(path, "wb") as f:
        f.write(out)
    return len(out), q8_expected, q4_expected


def _test_safetensors_and_gguf(td):
    f32_vals = [1.5, -2.25, 0.0, 3.75]
    f16_vals = [0.5, -1.0, 2.5, 0.0]
    bf16_vals = [1.0, -4.0]
    st_path = os.path.join(td, "test.safetensors")
    st_len = _write_safetensors(st_path, [
        ("t_f32", "F32", [4], struct.pack("<4f", *f32_vals)),
        ("t_f16", "F16", [4], struct.pack("<4e", *f16_vals)),
        ("t_bf16", "BF16", [2], struct.pack("<2H", *[_f32_to_bf16_u16(v) for v in bf16_vals])),
    ], metadata={"t_f32": "decoy", "note": '{"t_f32":{"dtype":"F16"}}'})

    q8_vals = [(i - 16) * 0.25 for i in range(32)]
    q4_vals = [((i % 15) - 7) * 0.5 for i in range(32)]
    gg_f32 = [0.25, -1.5, 4.0, 0.0]
    gg_path = os.path.join(td, "test.gguf")
    gg_len, q8_exp, q4_exp = _write_gguf_v3(gg_path, q8_vals, q4_vals, gg_f32)

    prog = os.path.join(td, "loaders.fg")
    with open(prog, "w", encoding="utf-8") as f:
        f.write(
            'import "safetensors.fg";\n'
            'import "gguf.fg";\n'
            'import "json_schema_gen.fg";\n'
            "fn main() -> int {\n"
            f'    let st_id: int = mmap_open("{st_path}");\n'
            f"    let sh_len: int = st_header_len(st_id, {st_len});\n"
            f"    let sh: str = st_header_json(st_id, {st_len});\n"
            f'    let tf32: [float] = st_load_tensor_as_float(st_id, st_find_tensor(sh, "t_f32", 8 + sh_len, {st_len}), {st_len});\n'
            f'    let tf16: [float] = st_load_tensor_as_float(st_id, st_find_tensor(sh, "t_f16", 8 + sh_len, {st_len}), {st_len});\n'
            f'    let tbf16: [float] = st_load_tensor_as_float(st_id, st_find_tensor(sh, "t_bf16", 8 + sh_len, {st_len}), {st_len});\n'
            "    mmap_close(st_id);\n"
            "    println(tf32);\n"
            "    println(tf16);\n"
            "    println(tbf16);\n"
            f'    let gg_id: int = mmap_open("{gg_path}");\n'
            f"    let hdr: GgufHeader = gguf_parse_header(gg_id, {gg_len});\n"
            "    println(hdr.version);\n"
            "    println(hdr.tensor_count);\n"
            "    println(hdr.kv_count);\n"
            f'    let gf: [float] = gguf_load_tensor(gg_id, hdr, gguf_find_tensor(hdr, "w_f32"), {gg_len});\n'
            f'    let gq8: [float] = gguf_load_tensor(gg_id, hdr, gguf_find_tensor(hdr, "w_q8"), {gg_len});\n'
            f'    let gq4: [float] = gguf_load_tensor(gg_id, hdr, gguf_find_tensor(hdr, "w_q4"), {gg_len});\n'
            "    mmap_close(gg_id);\n"
            "    println(gf);\n"
            "    println(gq8[0]);\n"
            "    println(gq8[16]);\n"
            "    println(gq8[31]);\n"
            "    println(gq4[0]);\n"
            "    println(gq4[16]);\n"
            "    println(gq4[31]);\n"
            "    let masked: [float] = jsg_mask_logits([1.0, 9.0, 3.0, 2.0], [0, 2]);\n"
            "    println(jsg_argmax(masked));\n"
            '    println(jsg_validate_required_keys("{\\"tool\\":\\"run\\",\\"arg\\":1}", ["tool", "arg"]));\n'
            '    println(jsg_in_enum("run", ["check", "run"]));\n'
            "    return 0;\n"
            "}\n"
        )
    for label, prefix in (("hosted", ()), ("python", ("--python",))):
        r = _run(sys.executable, FORGE, *prefix, "run", prog)
        assert r.returncode == 0, f"{label} failed: {r.stderr}"
        lines = r.stdout.strip().splitlines()
        assert lines[0] == "[1.5, -2.25, 0, 3.75]", (label, lines)
        assert lines[1] == "[0.5, -1, 2.5, 0]", (label, lines)
        assert lines[2] == "[1, -4]", (label, lines)
        assert lines[3:6] == ["3", "3", "3"], (label, lines)
        assert lines[6] == "[0.25, -1.5, 4, 0]", (label, lines)
        assert math.isclose(float(lines[7]), q8_exp[0], abs_tol=1e-4), (label, lines[7], q8_exp[0])
        assert math.isclose(float(lines[8]), q8_exp[16], abs_tol=1e-4), (label, lines[8], q8_exp[16])
        assert math.isclose(float(lines[9]), q8_exp[31], abs_tol=1e-4), (label, lines[9], q8_exp[31])
        assert math.isclose(float(lines[10]), q4_exp[0], abs_tol=1e-4), (label, lines[10], q4_exp[0])
        assert math.isclose(float(lines[11]), q4_exp[16], abs_tol=1e-4), (label, lines[11], q4_exp[16])
        assert math.isclose(float(lines[12]), q4_exp[31], abs_tol=1e-4), (label, lines[12], q4_exp[31])
        assert lines[13:16] == ["2", "true", "true"], (label, lines[13:16])

    # Invalid GGUF magic rejected cleanly.
    bad_gg = os.path.join(td, "bad.gguf")
    with open(bad_gg, "wb") as f:
        f.write(b"NOPE" + b"\x00" * 32)
    bad_prog = os.path.join(td, "bad_gg.fg")
    with open(bad_prog, "w", encoding="utf-8") as f:
        f.write(
            'import "gguf.fg";\n'
            "fn main() -> int {\n"
            f'    let id: int = mmap_open("{bad_gg}");\n'
            "    let _h: GgufHeader = gguf_parse_header(id, 36);\n"
            "    mmap_close(id);\n"
            "    return 0;\n"
            "}\n"
        )
    rb = _run(sys.executable, FORGE, "--python", "run", bad_prog)
    assert rb.returncode != 0 and "invalid magic" in rb.stderr, rb.stderr

    # Read-only file falls back to O_RDONLY/PROT_READ and rejects mmap_set cleanly.
    ro_path = os.path.join(td, "readonly.safetensors")
    ro_len = _write_safetensors(ro_path, [
        ("t_ro", "F32", [2], struct.pack("<2f", 2.5, -3.5)),
    ])
    os.chmod(ro_path, 0o444)
    try:
        ro_read_prog = os.path.join(td, "ro_read.fg")
        with open(ro_read_prog, "w", encoding="utf-8") as f:
            f.write(
                'import "safetensors.fg";\n'
                "fn main() -> int {\n"
                f'    let id: int = mmap_open("{ro_path}");\n'
                f"    let hlen: int = st_header_len(id, {ro_len});\n"
                f"    let hdr: str = st_header_json(id, {ro_len});\n"
                f'    let vals: [float] = st_load_tensor_as_float(id, st_find_tensor(hdr, "t_ro", 8 + hlen, {ro_len}), {ro_len});\n'
                "    mmap_close(id);\n"
                "    println(vals);\n"
                "    return 0;\n"
                "}\n"
            )
        rr = _run(sys.executable, FORGE, "--python", "run", ro_read_prog)
        assert rr.returncode == 0 and rr.stdout.strip() == "[2.5, -3.5]", (rr.stdout, rr.stderr)

        ro_write_prog = os.path.join(td, "ro_write.fg")
        with open(ro_write_prog, "w", encoding="utf-8") as f:
            f.write(
                "fn main() -> int {\n"
                f'    let id: int = mmap_open("{ro_path}");\n'
                "    mmap_set(id, 0, 1);\n"
                "    mmap_close(id);\n"
                "    return 0;\n"
                "}\n"
            )
        rw = _run(sys.executable, FORGE, "--python", "run", ro_write_prog)
        assert rw.returncode != 0 and "read-only" in rw.stderr, (rw.returncode, rw.stderr)
    finally:
        os.chmod(ro_path, 0o644)


def _test_slm_mmap_demo(td):
    vocab, dim = 8, 4
    emb = [((i * 7) % 11 - 5) * 0.1 for i in range(vocab * dim)]
    norm_w = [1.0 + 0.1 * i for i in range(dim)]
    ffn_w = [((i * 5) % 9 - 4) * 0.15 for i in range(dim * dim)]
    lm_head = [((i * 3) % 13 - 6) * 0.1 for i in range(vocab * dim)]

    def ref_step(tok):
        x = emb[tok * dim:(tok + 1) * dim]
        inv = 1.0 / math.sqrt(sum(v * v for v in x) / dim + 1e-5)
        xn = [x[i] * inv * norm_w[i] for i in range(dim)]
        h = []
        for r in range(dim):
            acc = sum(ffn_w[r * dim + c] * xn[c] for c in range(dim))
            h.append(acc / (1.0 + math.exp(-acc)))
        logits = [sum(lm_head[r * dim + c] * h[c] for c in range(dim)) for r in range(vocab)]
        return max(range(vocab), key=lambda k: logits[k])

    expected_tokens = []
    t = 0
    for _ in range(5):
        t = ref_step(t)
        expected_tokens.append(str(t))

    model_path = os.path.join(td, "tiny_slm.safetensors")
    size = _write_safetensors(model_path, [
        ("tok_emb", "F32", [vocab, dim], struct.pack(f"<{len(emb)}f", *emb)),
        ("norm_w", "F32", [dim], struct.pack(f"<{len(norm_w)}f", *norm_w)),
        ("ffn_w", "F32", [dim, dim], struct.pack(f"<{len(ffn_w)}f", *ffn_w)),
        ("lm_head", "F32", [vocab, dim], struct.pack(f"<{len(lm_head)}f", *lm_head)),
    ])
    demo = os.path.join(REPO, "examples", "slm_mmap_demo.fg")
    for label, prefix in (("hosted", ()), ("python", ("--python",))):
        r = _run(sys.executable, FORGE, *prefix, "run", demo, "--", model_path, str(size), "5")
        assert r.returncode == 0, f"{label} slm demo failed: {r.stderr}"
        lines = r.stdout.strip().splitlines()
        assert lines[:5] == expected_tokens, (label, lines, expected_tokens)
        assert int(lines[5]) >= 0, lines


def _test_native_ai_kernels(td):
    so_scalar = os.path.join(td, "libai_scalar.so")
    rc = _run("cc", "-O3", "-shared", "-fPIC", AI_KERNELS_C, "-o", so_scalar, "-lm")
    assert rc.returncode == 0, f"ai_kernels.c compile failed: {rc.stderr}"

    libs = [("scalar", ctypes.CDLL(so_scalar))]
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            cpuinfo = f.read()
        has_avx2_fma = "avx2" in cpuinfo and "fma" in cpuinfo
        has_f16c = "f16c" in cpuinfo
    except OSError:
        has_avx2_fma = False
        has_f16c = False
    if has_avx2_fma:
        so_avx2 = os.path.join(td, "libai_avx2.so")
        avx_flags = ["-O3", "-mavx2", "-mfma"]
        if has_f16c:
            avx_flags.append("-mf16c")
        avx_flags.extend(["-pthread", "-shared", "-fPIC", AI_KERNELS_C, "-o", so_avx2, "-lm"])
        ra = _run("cc", *avx_flags)
        assert ra.returncode == 0, f"ai_kernels.c AVX2+FMA compile failed: {ra.stderr}"
        libs.append(("avx2_fma", ctypes.CDLL(so_avx2)))
    if os.path.exists(OPENBLAS_SO):
        so_blas = os.path.join(td, "libai_blas.so")
        rb = _run(
            "cc", "-O3", "-shared", "-fPIC", "-DQAS_USE_CBLAS",
            AI_KERNELS_C, OPENBLAS_SO, "-o", so_blas, "-lm",
        )
        assert rb.returncode == 0, f"ai_kernels.c OpenBLAS compile failed: {rb.stderr}"
        libs.append(("openblas", ctypes.CDLL(so_blas)))

    rows, cols = 16, 64
    w_py = [math.sin(i * 0.13) * 0.5 for i in range(rows * cols)]
    x_py = [math.cos(i * 0.21) for i in range(cols)]
    ref_mv = [sum(w_py[r * cols + c] * x_py[c] for c in range(cols)) for r in range(rows)]

    w_arr = (ctypes.c_float * len(w_py))(*w_py)
    x_arr = (ctypes.c_float * len(x_py))(*x_py)
    out_arr = (ctypes.c_float * rows)()
    q8_buf = (ctypes.c_uint8 * (rows * (cols // 32) * 34))()
    q4_buf = (ctypes.c_uint8 * (rows * (cols // 32) * 18))()

    # Large buffers to exercise the 4-row-tiled persistent pthread pool path
    # (threshold: rows >= 64 and rows * (cols / 32) >= 4096).
    mt_rows, mt_cols = 128, 1024
    mt_w_py = [math.sin(i * 0.017) * 0.25 for i in range(mt_rows * mt_cols)]
    mt_x_py = [math.cos(i * 0.031) for i in range(mt_cols)]
    mt_w = (ctypes.c_float * len(mt_w_py))(*mt_w_py)
    mt_x = (ctypes.c_float * len(mt_x_py))(*mt_x_py)
    mt_out = (ctypes.c_float * mt_rows)()
    mt_ref = [
        sum(mt_w_py[r * mt_cols + c] * mt_x_py[c] for c in range(mt_cols))
        for r in range(mt_rows)
    ]
    mt_q8 = (ctypes.c_uint8 * (mt_rows * (mt_cols // 32) * 34))()
    mt_q4 = (ctypes.c_uint8 * (mt_rows * (mt_cols // 32) * 18))()

    for label, lib in libs:
        lib.qas_f32_matvec.argtypes = [
            ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_float), ctypes.c_int64, ctypes.c_int64,
        ]
        lib.qas_f32_matvec(w_arr, x_arr, out_arr, rows, cols)
        max_err = max(abs(out_arr[r] - ref_mv[r]) for r in range(rows))
        assert max_err < 1e-4, f"{label} f32 matvec err={max_err}"

        lib.qas_q8_0_quantize(w_arr, q8_buf, rows * cols)
        lib.qas_q8_0_matvec(q8_buf, x_arr, out_arr, rows, cols)
        q8_err = max(abs(out_arr[r] - ref_mv[r]) for r in range(rows))
        assert q8_err < 0.05, f"{label} q8_0 matvec err={q8_err}"

        lib.qas_q4_0_quantize(w_arr, q4_buf, rows * cols)
        lib.qas_q4_0_matvec(q4_buf, x_arr, out_arr, rows, cols)
        q4_err = max(abs(out_arr[r] - ref_mv[r]) for r in range(rows))
        assert q4_err < 0.6, f"{label} q4_0 matvec err={q4_err}"

        # Zero-copy *_matvec_off: aligned, unaligned (f32), and bounds rejections.
        f32_raw = bytes(w_arr)
        q8_raw = bytes(q8_buf)
        q4_raw = bytes(q4_buf)
        off_out = (ctypes.c_float * rows)()
        for fn_name, payload, tol, extra_offsets in (
            ("qas_f32_matvec_off", f32_raw, 1e-4, (0, 3, 16)),
            ("qas_q8_0_matvec_off", q8_raw, 0.05, (0, 3, 16)),
            ("qas_q4_0_matvec_off", q4_raw, 0.6, (0, 3, 16)),
        ):
            fn = getattr(lib, fn_name)
            fn.argtypes = [
                ctypes.POINTER(ctypes.c_uint8), ctypes.c_int64, ctypes.c_int64,
                ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float),
                ctypes.c_int64, ctypes.c_int64,
            ]
            fn.restype = ctypes.c_int
            for off in extra_offsets:
                blob = (b"\xAA" * off) + payload
                buf = (ctypes.c_uint8 * len(blob)).from_buffer_copy(blob)
                rc = fn(buf, off, len(blob), x_arr, off_out, rows, cols)
                assert rc == 0, f"{label} {fn_name} off={off} returned {rc}"
                err = max(abs(off_out[r] - ref_mv[r]) for r in range(rows))
                assert err < tol, f"{label} {fn_name} off={off} err={err}"
            # OOB and negative offsets rejected cleanly.
            short = (ctypes.c_uint8 * len(payload)).from_buffer_copy(payload)
            assert fn(short, 1, len(payload), x_arr, off_out, rows, cols) == -1
            assert fn(short, -1, len(payload), x_arr, off_out, rows, cols) == -1

        # Multi-threaded 4-row-tiled pool path check.
        lib.qas_q8_0_quantize(mt_w, mt_q8, mt_rows * mt_cols)
        lib.qas_q8_0_matvec(mt_q8, mt_x, mt_out, mt_rows, mt_cols)
        mt_q8_err = max(abs(mt_out[r] - mt_ref[r]) for r in range(mt_rows))
        assert mt_q8_err < 0.25, f"{label} mt q8_0 err={mt_q8_err}"

        lib.qas_q4_0_quantize(mt_w, mt_q4, mt_rows * mt_cols)
        lib.qas_q4_0_matvec(mt_q4, mt_x, mt_out, mt_rows, mt_cols)
        mt_q4_err = max(abs(mt_out[r] - mt_ref[r]) for r in range(mt_rows))
        assert mt_q4_err < 1.5, f"{label} mt q4_0 err={mt_q4_err}"

        sm = (ctypes.c_float * 4)(1.0, 2.0, 3.0, 4.0)
        lib.qas_softmax_f32(sm, 4)
        assert abs(sum(sm) - 1.0) < 1e-5, f"{label} softmax sum={sum(sm)}"

        rn_w = (ctypes.c_float * 4)(1.0, 1.0, 1.0, 1.0)
        rn_x = (ctypes.c_float * 4)(3.0, 4.0, 0.0, 0.0)
        rn_out = (ctypes.c_float * 4)()
        lib.qas_rmsnorm_f32(rn_x, rn_w, rn_out, 4, ctypes.c_float(1e-5))
        assert abs(rn_out[0] - 1.2) < 1e-3, f"{label} rmsnorm={rn_out[0]}"

        si = (ctypes.c_float * 2)(0.0, 2.0)
        lib.qas_silu_f32(si, 2)
        assert abs(si[0]) < 1e-6 and abs(si[1] - 2.0 / (1.0 + math.exp(-2.0))) < 1e-5


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_ai_formats_") as td:
        _test_safetensors_and_gguf(td)
        _test_slm_mmap_demo(td)
        _test_native_ai_kernels(td)
    print("ai_formats_v1: all checks passed")


if __name__ == "__main__":
    main()
