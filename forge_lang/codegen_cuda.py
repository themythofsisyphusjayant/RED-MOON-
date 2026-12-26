"""Qasida -> CUDA code generation (Phase 1, GPU backend).

Emits ONE .cu file — __global__ kernels plus host code — from a
checked Qasida program. This is a real backend, not the old stub:
it walks the AST (like codegen_rv.py) and translates the user's
program instead of returning a canned string.

Subset (everything else is a NAMED ForgeError, never a silent
miscompile):
- Top level: plain non-generic functions; `fn main()` required.
- Types: int, float, bool, [int], [float], void. No strings (except
  string literals as print arguments), no structs/enums/match,
  no closures, no spawn/defer/yield, no generics.
- `parallel for i in 0..n { body }` lowers to one __global__
  kernel per loop, launched with 256 threads/block. The body must
  satisfy the checker's validation (no calls, no shared-scalar
  writes, no strings/structs, no nested parallel for, no
  break/continue targeting the loop). f64 on device (Qasida float
  is f64); int is i64.
- Memory: compiler-managed copies per launch. On launch, inputs
  are copied H2D, the kernel runs, outputs are copied D2H, device
  memory is freed. No user-visible device pointers in v1.
- Every CUDA return code is checked (FORGE_CUDA_CHECK); a failed
  call prints the CUDA error string and exits(1). The old stub
  left cudaMalloc/cudaMemcpy unchecked — fixed here.
- The .cu host code is UNCHECKED C: no safe-mode bounds/overflow
  checks are emitted (v1). Kernel indexing is unchecked too —
  the launch bound-check only guards the thread index. Programs
  must index in bounds, as on the CPU in fast mode.
- fma contraction: the notebook and build_cuda pass -fmad=false
  to nvcc, so GPU results match the CPU reference bit-exactly
  (same per-element summation order, no fused multiply-add).
- Math builtins sqrt/exp/log/sin/cos/tan/pow/abs lower to
  device math inside kernels and libm on the host (#439).
- Hosted compiler: NOT mirrored in v1 (Python-only, like
  big32/WASM — the hosted driver already defers emit-cuda).

Local verification: this VM has no GPU and no nvcc, so the .cu
is verified by structure checks plus execution under the stub
CUDA runtime (tools/forge_cuda_stub.h + tools/simulate_cu.py),
which compiles the emitted .cu with gcc and runs each "thread"
serially. Real GPU execution is the pending Kaggle gate.
"""

import math

from . import ast_nodes as A
from .errors import ForgeError

THREADS_PER_BLOCK = 256

PREAMBLE = r'''#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <math.h>
#include <cuda_runtime.h>

/* Every CUDA call is checked (the old stub left them unchecked). */
#define FORGE_CUDA_CHECK(call) do { cudaError_t _forge_e = (call); \
    if (_forge_e != cudaSuccess) { \
        fprintf(stderr, "cuda error at %s:%d: %s\n", __FILE__, __LINE__, \
                cudaGetErrorString(_forge_e)); exit(1); } } while (0)

/* Minimal host array runtime (v1 subset): plain {data, len, cap}
   structs, no refcounting — the .cu host code is a standalone
   translation, not the full native runtime. */
typedef struct { double *data; long long len; long long cap; } ForgeFloatArray;
typedef struct { long long *data; long long len; long long cap; } ForgeIntArray;
static ForgeFloatArray forge_float_array_from(const double *vals, long long n) {
    ForgeFloatArray a; a.len = n; a.cap = n;
    a.data = (double *)malloc(sizeof(double) * (n > 0 ? n : 1));
    if (n > 0) memcpy(a.data, vals, sizeof(double) * n);
    return a;
}
static ForgeIntArray forge_int_array_from(const long long *vals, long long n) {
    ForgeIntArray a; a.len = n; a.cap = n;
    a.data = (long long *)malloc(sizeof(long long) * (n > 0 ? n : 1));
    if (n > 0) memcpy(a.data, vals, sizeof(long long) * n);
    return a;
}
static void forge_float_array_free(ForgeFloatArray a) { free(a.data); }
static void forge_int_array_free(ForgeIntArray a) { free(a.data); }

'''

SCALAR_C_TYPE = {"int": "long long", "float": "double", "bool": "bool"}
ARRAY_C_TYPE = {"[float]": "ForgeFloatArray", "[int]": "ForgeIntArray"}
ARRAY_ELEM_C_TYPE = {"[float]": "double", "[int]": "long long"}
ARRAY_FROM = {"[float]": "forge_float_array_from", "[int]": "forge_int_array_from"}
ARRAY_FREE = {"[float]": "forge_float_array_free", "[int]": "forge_int_array_free"}


def _is_array_type(t):
    return isinstance(t, str) and t.startswith("[") and t.endswith("]")


def _elem_type(t):
    if _is_array_type(t):
        return t[1:-1]
    return None


class _Kernel:
    """One `parallel for` lowered to a __global__ function."""

    def __init__(self, index, node, start, end, fn_name):
        self.index = index
        self.node = node  # the ParallelFor node
        self.fn_name = fn_name  # enclosing function (for typing)
        self.loop_var = node.name
        self.start = start  # start expr node (host mode)
        self.end = end  # end expr node (host mode)
        # [(name, type, "read"/"write"/"both")] in first-use order.
        self.arrays = []
        # [(name, type)] in first-use order.
        self.scalars = []

    def kernel_name(self):
        return f"__forge_kernel_{self.index}"

    def param_list(self):
        """C parameter declarations, in launch order."""
        parts = []
        for name, t, access in self.arrays:
            elem = ARRAY_ELEM_C_TYPE[t]
            const = "const " if access == "read" else ""
            parts.append(f"{const}{elem} *{name}")
        for name, t in self.scalars:
            parts.append(f"{SCALAR_C_TYPE[t]} {name}")
        parts.append(f"long long __forge_start_{self.index}")
        parts.append(f"long long __forge_end_{self.index}")
        return ", ".join(parts)

    def arg_list(self, dev_names):
        """C launch arguments (device pointers + scalars + bounds)."""
        args = [dev_names[name] for name, _t, _a in self.arrays]
        args += [name for name, _t in self.scalars]
        args.append(f"__forge_start_{self.index}")
        args.append(f"__forge_end_{self.index}")
        return ", ".join(args)


class CudaGen:
    """AST-walking CUDA emitter (v1 subset, see module docstring)."""

    def __init__(self, program, types):
        self.program = program
        self.types = types or {}
        self.funcs = {}
        for fn in program.funcs:
            if getattr(fn, "type_params", None):
                # Generic templates are not concrete code; the checker
                # appends concrete instantiations as separate fns.
                continue
            if getattr(fn, "is_extern", False):
                raise ForgeError(
                    "extern functions are not supported by the CUDA "
                    f"backend in v1 (fn '{fn.name}')",
                    fn.line, fn.col)
            self.funcs[fn.name] = fn
        if "main" not in self.funcs:
            raise ForgeError("a CUDA program must define fn main()")
        # Reachability: only functions reachable from main are
        # emitted. An imported stdlib file may define helpers the
        # program never calls; emitting them all would fail on any
        # unused function with an unsupported type (e.g. str).
        self.reachable = self._reachable_from_main()
        # Function-wide name -> type maps (first declaration wins;
        # a same-name redeclaration with a different type is a
        # named error — the kernel free-var analysis needs one
        # type per name).
        self.var_types = {}  # fn name -> {var name: type}
        self.kernels = []  # [_Kernel] in program order
        self._kernel_by_id = {}
        # Array-literal hoists (29 Nov 2026): nvcc compiles .cu as C++,
        # where taking the address of a compound-literal temporary array
        # is an error ("taking address of temporary array"). Host-mode
        # array literals are therefore hoisted into named `static const`
        # arrays, declared just before the statement that uses them
        # (see _emit, which drains pending_hoists first).
        self.pending_hoists = []  # [C declaration lines]
        self.lit_counter = 0
        self._analyze()

    def _reachable_from_main(self):
        """Function names reachable from main via direct calls."""
        seen = {"main"}
        work = ["main"]
        while work:
            name = work.pop()
            fn = self.funcs.get(name)
            if fn is None:
                continue
            for node in self._walk_nodes(fn.body):
                if isinstance(node, A.Call) and node.name in self.funcs:
                    if node.name not in seen:
                        seen.add(node.name)
                        work.append(node.name)
        return seen

    @staticmethod
    def _walk_nodes(node):
        """Yield every AST node in the subtree (pre-order)."""
        yield node
        for v in vars(node).values():
            if isinstance(v, list):
                for item in v:
                    if hasattr(item, "__dict__"):
                        yield from CudaGen._walk_nodes(item)
            elif hasattr(v, "__dict__"):
                yield from CudaGen._walk_nodes(v)

    # ------------------------------------------------------------------
    # Analysis: per-function var types + kernel free variables.
    # ------------------------------------------------------------------
    def _err(self, msg, node):
        raise ForgeError("cuda: " + msg, node.line, node.col)

    def _analyze(self):
        for name in self.reachable:
            fn = self.funcs.get(name)
            if fn is not None:
                self._analyze_function(fn)

    def _analyze_function(self, fn):
        # Seed with params (a duplicate param name is the checker's
        # error, not ours — but a param colliding with a let of a
        # different type is ours to name).
        ftypes = {}
        for pname, ptype in fn.params:
            self._check_type_supported(ptype, fn)
            ftypes[pname] = ptype
        self.var_types[fn.name] = ftypes
        self._collect_lets(fn.body, ftypes, fn)
        self._collect_kernels(fn, ftypes)

    def _check_type_supported(self, t, node):
        if t in ("int", "float", "bool", "void", "[int]", "[float]"):
            return
        self._err(
            f"type '{t}' is not supported by the CUDA backend in v1 "
            "(int, float, bool, [int], [float] only)", node)

    def _collect_lets(self, node, ftypes, fn):
        """Record every `let` in the function (in source order).

        The recorded type comes from the annotation, or from the
        initializer's structural type. A same-name redeclaration
        with a different type is a named error.
        """
        if isinstance(node, A.Let):
            t = node.ann if node.ann is not None else self._expr_type(node.expr, ftypes, fn)
            if t is None:
                self._err(f"could not determine the type of '{node.name}'", node)
            self._check_type_supported(t, node)
            if node.name in ftypes and ftypes[node.name] != t:
                self._err(
                    f"variable '{node.name}' is declared with two different types "
                    f"in one function ('{ftypes[node.name]}' and '{t}'); shadowing with a "
                    "different type is not supported in v1", node)
            ftypes[node.name] = t
        for v in vars(node).values():
            if isinstance(v, list):
                for item in v:
                    if hasattr(item, "__dict__"):
                        self._collect_lets(item, ftypes, fn)
            elif hasattr(v, "__dict__"):
                self._collect_lets(v, ftypes, fn)

    def _collect_kernels(self, fn, ftypes):
        """Find every ParallelFor in the function (source order) and
        compute its free variables with an order-sensitive walk:
        a name counts as free only if it is USED before any inner
        declaration of that name, so shadowing inside the body
        cannot smuggle an undeclared kernel parameter in.
        """
        for node in self._iter_stmts(fn.body):
            if isinstance(node, A.ParallelFor):
                self._collect_one_kernel(fn, ftypes, node)

    def _iter_stmts(self, node):
        """Yield every statement node in source order (pre-order)."""
        if isinstance(node, A.Block):
            for s in node.stmts:
                yield from self._iter_stmts(s)
            return
        yield node
        for v in vars(node).values():
            if isinstance(v, list):
                for item in v:
                    if hasattr(item, "__dict__"):
                        yield from self._iter_stmts(item)
            elif hasattr(v, "__dict__"):
                yield from self._iter_stmts(v)

    def _collect_one_kernel(self, fn, ftypes, node):
        if not isinstance(node.expr, A.RangeLit):
            self._err("parallel for needs a range (0..n) in v1", node)
        kernel = _Kernel(len(self.kernels), node, node.expr.start, node.expr.end, fn.name)
        self.kernels.append(kernel)
        self._kernel_by_id[id(node)] = kernel
        # Ordered free-var walk: scopes start with the loop var;
        # a use of an undeclared name is a free variable.
        scopes = [{node.name: "int"}]
        free_arrays = {}  # name -> access ("read"/"write"/"both")
        free_scalars = []  # [name] in first-use order

        def declared(name):
            return any(name in s for s in scopes)

        def note_var(name, access):
            if declared(name):
                return
            t = ftypes.get(name)
            if t is None:
                self._err(f"could not determine the type of '{name}'", node)
            if _is_array_type(t):
                prev = free_arrays.get(name)
                if prev is None:
                    free_arrays[name] = access
                elif prev != access:
                    free_arrays[name] = "both"
            elif t in ("int", "float", "bool"):
                if name not in free_scalars:
                    free_scalars.append(name)
            else:
                self._err(
                    f"variable '{name}' has type '{t}', which cannot be passed "
                    "to a kernel in v1", node)

        def walk_expr(expr):
            if isinstance(expr, A.Var):
                note_var(expr.name, "read")
            elif isinstance(expr, A.Index):
                # The base is the array; the index is scalar code.
                walk_expr(expr.index)
                if isinstance(expr.base, A.Var):
                    note_var(expr.base.name, "read")
                else:
                    walk_expr(expr.base)
            elif isinstance(expr, A.Call):
                if expr.name in ("sqrt", "exp", "log", "sin", "cos",
                                 "tan", "pow", "abs"):
                    for a in expr.args:
                        walk_expr(a)
                else:
                    # Other calls are rejected by the checker in
                    # kernel bodies; this is defense in depth.
                    self._err("function calls are not supported inside "
                              "'parallel for' in v1", expr)
            elif isinstance(expr, A.MethodCall):
                self._err("method calls are not supported inside "
                          "'parallel for' in v1", expr)
            elif isinstance(expr, A.Lambda):
                self._err("closures are not supported inside "
                          "'parallel for' in v1", expr)
            elif isinstance(expr, A.Match):
                self._err("match is not supported inside 'parallel "
                          "for' in v1", expr)
            else:
                for v in vars(expr).values():
                    if isinstance(v, list):
                        for item in v:
                            if hasattr(item, "__dict__"):
                                walk_expr(item)
                    elif hasattr(v, "__dict__"):
                        walk_expr(v)

        _STMT_TYPES = (A.Let, A.Assign, A.IndexAssign, A.For, A.While,
                       A.If, A.Block, A.Scope, A.ParallelFor, A.ExprStmt,
                       A.Return, A.Break, A.Continue, A.Defer)

        def walk_any(node):
            if isinstance(node, _STMT_TYPES):
                walk_stmt(node)
            else:
                walk_expr(node)

        def walk_stmt(stmt, in_kernel=True):
            if isinstance(stmt, A.ParallelFor):
                self._err("nested 'parallel for' is not supported in v1", stmt)
            if isinstance(stmt, A.Let):
                walk_expr(stmt.expr)
                scopes[-1][stmt.name] = (
                    stmt.ann if stmt.ann is not None
                    else self._expr_type(stmt.expr, ftypes, fn))
                return
            if isinstance(stmt, A.Assign):
                walk_expr(stmt.expr)
                return
            if isinstance(stmt, A.IndexAssign):
                walk_expr(stmt.expr)
                base = stmt.base
                while isinstance(base, A.Index):
                    walk_expr(base.index)
                    base = base.base
                if isinstance(base, A.Var):
                    note_var(base.name, "write")
                else:
                    walk_expr(base)
                return
            if isinstance(stmt, A.For):
                walk_expr(stmt.expr)
                scopes.append({stmt.name: "int"})
                walk_block(stmt.body)
                scopes.pop()
                return
            if isinstance(stmt, A.While):
                walk_expr(stmt.cond)
                walk_block(stmt.body)
                return
            if isinstance(stmt, A.If):
                walk_expr(stmt.cond)
                walk_block(stmt.then)
                if stmt.els is not None:
                    walk_block(stmt.els)
                return
            if isinstance(stmt, A.Block):
                walk_block(stmt)
                return
            if isinstance(stmt, A.Scope):
                walk_block(stmt.body)
                return
            # Everything else (ExprStmt, Return, Break, Continue,
            # Defer): descend into the children; expressions are
            # walked for free-variable uses, and a Call anywhere
            # under them is rejected by walk_expr.
            for v in vars(stmt).values():
                if isinstance(v, list):
                    for item in v:
                        if hasattr(item, "__dict__"):
                            walk_any(item)
                elif hasattr(v, "__dict__"):
                    walk_any(v)

        def walk_block(block):
            scopes.append({})
            for s in block.stmts:
                walk_stmt(s)
            scopes.pop()

        walk_block(node.body)
        # First-use order: dicts preserve insertion order.
        for name, access in free_arrays.items():
            kernel.arrays.append((name, ftypes[name], access))
        for name in free_scalars:
            kernel.scalars.append((name, ftypes[name]))
    # ------------------------------------------------------------------
    # Structural expression typing (v1 subset). Deterministic for
    # the subset; anything outside it is a named error.
    # ------------------------------------------------------------------
    def _reject_operator(self, node):
        # #109: struct operator methods are not CUDA v1.
        if getattr(node, "resolved", None):
            self._err("operator methods are not supported by "
                      "the CUDA backend in v1", node)

    def _expr_type(self, node, ftypes, fn):
        if isinstance(node, A.IntLit):
            return "int"
        if isinstance(node, A.FloatLit):
            return "float"
        if isinstance(node, A.BoolLit):
            return "bool"
        if isinstance(node, A.StrLit):
            return "str"
        if isinstance(node, A.Var):
            t = ftypes.get(node.name)
            if t is None:
                t = self.types.get(id(node))
            if t is None:
                self._err(f"could not determine the type of '{node.name}'", node)
            return t
        if isinstance(node, A.Index):
            bt = self._expr_type(node.base, ftypes, fn)
            et = _elem_type(bt)
            if et is None:
                self._err(f"cannot index a value of type '{bt}'", node)
            return et
        if isinstance(node, A.BinOp):
            self._reject_operator(node)
            if node.op in ("<", "<=", ">", ">=", "==", "!=", "&&", "||",
                           "and", "or"):
                return "bool"
            lt = self._expr_type(node.left, ftypes, fn)
            rt = self._expr_type(node.right, ftypes, fn)
            if lt != rt:
                self._err(
                    f"mixed-type arithmetic ('{lt}' and '{rt}') is not "
                    "supported by the CUDA backend in v1", node)
            if lt not in ("int", "float"):
                self._err(
                    f"arithmetic on type '{lt}' is not supported by the "
                    "CUDA backend in v1", node)
            return lt
        if isinstance(node, A.UnaryOp):
            self._reject_operator(node)
            if node.op == "!":
                return "bool"
            return self._expr_type(node.expr, ftypes, fn)
        if isinstance(node, A.Cast):
            self._check_type_supported(node.target, node)
            return node.target
        if isinstance(node, A.RangeLit):
            return "range"
        if isinstance(node, A.Call):
            if node.name == "len":
                return "int"
            if node.name in ("sqrt", "exp", "log", "sin", "cos",
                             "tan", "pow"):
                return "float"
            if node.name == "abs":
                return self._expr_type(node.args[0], ftypes, fn)
            if node.name in self.funcs:
                return self.funcs[node.name].ret
            self._err(
                f"builtin '{node.name}' is not supported by the CUDA backend in v1", node)
        if isinstance(node, A.ArrayLit):
            # Top-500 #106: a synthetic pack literal carries its
            # declared element type (an empty pack has no element
            # to derive it from); a parsed literal derives it
            # from its first element as before.
            elem_type = getattr(node, "elem_type", None)
            if elem_type is not None:
                return f"[{elem_type}]"
            if not node.elems:
                return None  # empty literal: type comes from the annotation
            et = self._expr_type(node.elems[0], ftypes, fn)
            return f"[{et}]"
        self._err(
            f"expression of type '{type(node).__name__}' is not supported by the CUDA "
            "backend in v1", node)

    # ------------------------------------------------------------------
    # C emission. `mode` is "host" or "kernel". The emitter keeps a
    # scope stack (self.scopes) mirroring the analysis walk, so a
    # Var always resolves to the binding in force at that point.
    # ------------------------------------------------------------------
    def _emit(self, line):
        # Drain any pending array-literal hoists first: they were
        # recorded while building this line's expression (Python
        # evaluates the format arguments before _emit runs), so they
        # land immediately before the statement that uses them.
        for hoist in self.pending_hoists:
            self.out.append("    " * self.indent + hoist)
        self.pending_hoists = []
        self.out.append("    " * self.indent + line)

    def _c_float(self, v):
        if not math.isfinite(v):
            raise ForgeError("cuda: non-finite float literal is not supported")
        return repr(float(v))

    def _c_str(self, s):
        out = ['"']
        for ch in s:
            if ch == '"':
                out.append('\\"')
            elif ch == "\\":
                out.append("\\\\")
            elif ch == "\n":
                out.append("\\n")
            elif ch == "\t":
                out.append("\\t")
            elif ord(ch) < 32:
                out.append(f"\\x{ord(ch):02x}")
            else:
                out.append(ch)
        out.append('"')
        return "".join(out)

    def _lookup(self, name, node):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        self._err(f"undefined variable '{name}'", node)

    def _fill_args(self, call):
        """Top-500 #104/#105: the call's args in declared parameter
        order (#105: named args placed at their positions),
        extended with the callee's default literals for missing
        trailing params (#104). Top-500 #106: a variadic callee's
        extra args are bundled into the pack ArrayLit."""
        from . import ast_nodes as A
        fn = self.funcs.get(call.name)
        if fn is None:
            return list(call.args)
        defaults = getattr(fn, "defaults", None) or [None] * len(fn.params)
        resolved = A.resolve_call_args(call.args, fn.params, defaults,
                                       getattr(fn, "variadic", -1),
                                       call.line, call.col)
        return resolved if resolved is not None else list(call.args)

    def gen_expr(self, node, mode):
        if isinstance(node, A.IntLit):
            return f"{node.value}LL"
        if isinstance(node, A.FloatLit):
            return self._c_float(node.value)
        if isinstance(node, A.BoolLit):
            return "true" if node.value else "false"
        if isinstance(node, A.StrLit):
            if mode == "kernel":
                self._err("string literals are not supported inside "
                          "'parallel for' in v1", node)
            return self._c_str(node.value)
        if isinstance(node, A.Var):
            t = self._lookup(node.name, node)
            if mode == "kernel" and _is_array_type(t):
                self._err(
                    f"array '{node.name}' cannot be used as a value inside a kernel "
                    "in v1 (index it instead)", node)
            if mode == "kernel" and t == "str":
                self._err("strings are not supported inside 'parallel "
                          "for' in v1", node)
            return node.name
        if isinstance(node, A.Index):
            if not isinstance(node.base, A.Var):
                self._err(
                    "only a plain array variable can be indexed by the "
                    "CUDA backend in v1 (no indexing of call results or "
                    "nested arrays)", node)
            bt = self._lookup(node.base.name, node.base)
            if not _is_array_type(bt):
                self._err(f"cannot index a value of type '{bt}'", node)
            idx = self.gen_expr(node.index, mode)
            if mode == "kernel":
                return f"{node.base.name}[{idx}]"
            return f"{node.base.name}.data[{idx}]"
        if isinstance(node, A.BinOp):
            op = {"and": "&&", "or": "||"}.get(node.op, node.op)
            left = self.gen_expr(node.left, mode)
            right = self.gen_expr(node.right, mode)
            return f"({left} {op} {right})"
        if isinstance(node, A.UnaryOp):
            inner = self.gen_expr(node.expr, mode)
            if node.op == "!":
                return f"(!{inner})"
            return f"(-{inner})"
        if isinstance(node, A.Cast):
            inner = self.gen_expr(node.expr, mode)
            if node.target == "int":
                return f"((long long)({inner}))"
            if node.target == "float":
                return f"((double)({inner}))"
            if node.target == "bool":
                return f"((bool)({inner}))"
            self._err(f"cast to '{node.target}' is not supported by the CUDA "
                      "backend in v1", node)
        if isinstance(node, A.Call):
            if node.name == "len":
                if mode == "kernel":
                    self._err("len() is not available inside a kernel in "
                              "v1 (pass the length as a scalar)", node)
                if len(node.args) != 1 or not isinstance(node.args[0], A.Var):
                    self._err("len() takes one array variable in v1", node)
                return f"{node.args[0].name}.len"
            if node.name in ("sqrt", "exp", "log", "sin", "cos",
                             "tan", "pow", "abs"):
                # Top-500 #439: device/host math builtins. abs is
                # llabs for int, fabs for float; the rest are the
                # double-precision libm/device functions.
                args = [self.gen_expr(a, mode) for a in node.args]
                if node.name == "abs":
                    at = self._expr_type(node.args[0],
                                         self._scope_flat(), self.fn)
                    fn_name = "llabs" if at == "int" else "fabs"
                    return f"{fn_name}({args[0]})"
                return f"{node.name}({', '.join(args)})"
            if node.name in self.funcs:
                if mode == "kernel":
                    self._err("function calls are not supported inside "
                              "'parallel for' in v1", node)
                args = ", ".join(self.gen_expr(a, mode)
                                 for a in self._fill_args(node))
                return f"{node.name}({args})"
            self._err(f"builtin '{node.name}' is not supported by the CUDA "
                      "backend in v1", node)
        if isinstance(node, A.ArrayLit):
            if mode == "kernel":
                self._err("array literals (heap allocation) are not "
                          "supported inside 'parallel for' in v1", node)
            et = self._expr_type(node, self._scope_flat(), self.fn)
            if et is None:
                self._err("an empty array literal needs a type annotation "
                          "in v1", node)
            elem = ARRAY_ELEM_C_TYPE[et]
            vals = ", ".join(self.gen_expr(e, mode) for e in node.elems)
            # Hoisted, not a compound literal: nvcc compiles .cu as C++
            # and rejects taking the address of a temporary array
            # (v2 hardware run, 29 Nov 2026). _emit drains the hoist
            # just before the statement that uses this literal.
            name = f"__qasida_lit_{self.lit_counter}"
            self.lit_counter += 1
            self.pending_hoists.append(
                f"static const {elem} {name}[] = {{{vals}}};")
            return f"{ARRAY_FROM[et]}({name}, {len(node.elems)})"
        self._err(
            f"expression of type '{type(node).__name__}' is not supported by the CUDA "
            "backend in v1", node)

    def _scope_flat(self):
        flat = {}
        for scope in self.scopes:
            flat.update(scope)
        return flat

    # ------------------------------------------------------------------
    # Statements.
    # ------------------------------------------------------------------
    def gen_block(self, block, mode):
        self._emit("{")
        self.indent += 1
        self.scopes.append({})
        for stmt in block.stmts:
            self.gen_stmt(stmt, mode)
        self.scopes.pop()
        self.indent -= 1
        self._emit("}")

    def gen_stmt(self, stmt, mode):
        if isinstance(stmt, A.Let):
            t = stmt.ann if stmt.ann is not None else self._expr_type(
                stmt.expr, self._scope_flat(), self.fn)
            if t is None:
                self._err(f"could not determine the type of '{stmt.name}'", stmt)
            self._check_type_supported(t, stmt)
            if mode == "kernel" and _is_array_type(t):
                self._err(
                    f"array-typed local '{stmt.name}' is not supported inside "
                    "'parallel for' in v1 (arrays live outside the "
                    "kernel; index them instead)", stmt)
            if mode == "kernel" and t == "str":
                self._err("strings are not supported inside 'parallel "
                          "for' in v1", stmt)
            if getattr(stmt, "rebind", False):
                # Top-500 #494: a same-scope rebind lowers to Assign,
                # not a second C declaration (which would not compile).
                self._emit(f"{stmt.name} = {self.gen_expr(stmt.expr, mode)};")
                return
            if _is_array_type(t):
                if mode == "kernel":
                    self._err(f"array-typed local '{stmt.name}' is not supported "
                              "inside 'parallel for' in v1", stmt)
                if self.fn.name == "main" and len(self.scopes) == 2:
                    # Top-level array in main: freed at the end of main.
                    self.fn_arrays.append((stmt.name, t))
                self.scopes[-1][stmt.name] = t
                self._emit(f"{ARRAY_C_TYPE[t]} {stmt.name} = {self.gen_expr(stmt.expr, mode)};")
                return
            self.scopes[-1][stmt.name] = t
            self._emit(f"{SCALAR_C_TYPE[t]} {stmt.name} = {self.gen_expr(stmt.expr, mode)};")
            return
        if isinstance(stmt, A.Assign):
            t = self._lookup(stmt.name, stmt)
            if mode == "kernel" and _is_array_type(t):
                self._err(f"array '{stmt.name}' cannot be assigned inside a kernel "
                          "in v1", stmt)
            self._emit(f"{stmt.name} = {self.gen_expr(stmt.expr, mode)};")
            return
        if isinstance(stmt, A.IndexAssign):
            base = stmt.base
            while isinstance(base, A.Index):
                base = base.base
            if not isinstance(base, A.Var):
                self._err("only a plain array variable can be assigned "
                          "through by the CUDA backend in v1", stmt)
            bt = self._lookup(base.name, base)
            if not _is_array_type(bt):
                self._err(f"cannot index-assign a value of type '{bt}'", stmt)
            # Rebuild the full index chain text (base[idx] / base.data[idx]).
            target = self.gen_expr(stmt.base, mode)
            self._emit(f"{target} = {self.gen_expr(stmt.expr, mode)};")
            return
        if isinstance(stmt, A.If):
            self._emit(f"if ({self.gen_expr(stmt.cond, mode)}) ")
            # gen_block emits its own braces; strip the trailing space form.
            self.out[-1] = self.out[-1].rstrip()
            self.gen_block(stmt.then, mode)
            if stmt.els is not None:
                self._emit("else ")
                self.out[-1] = self.out[-1].rstrip()
                self.gen_block(stmt.els, mode)
            return
        if isinstance(stmt, A.While):
            self._emit(f"while ({self.gen_expr(stmt.cond, mode)}) ")
            self.out[-1] = self.out[-1].rstrip()
            self.gen_block(stmt.body, mode)
            return
        if isinstance(stmt, A.ParallelFor):
            # Checked BEFORE the For branch: ParallelFor subclasses
            # For, so the For branch would swallow it (and emit a
            # serial loop instead of a kernel launch).
            if mode == "kernel":
                self._err("nested 'parallel for' is not supported in v1", stmt)
            self._gen_launch(stmt)
            return
        if isinstance(stmt, A.For):
            self._gen_for(stmt, mode)
            return
        if isinstance(stmt, A.ExprStmt):
            call = stmt.expr
            if isinstance(call, A.Call) and call.name in ("print", "println"):
                if mode == "kernel":
                    self._err("print is not supported inside 'parallel "
                              "for' in v1", stmt)
                self._gen_print(call)
                return
            if isinstance(call, A.Call) and call.name in self.funcs:
                if self.funcs[call.name].ret != "void":
                    self._err(
                        f"discarding the return value of '{call.name}' is not "
                        "supported by the CUDA backend in v1 (bind it "
                        "with let)", stmt)
                args = ", ".join(self.gen_expr(a, mode)
                                 for a in self._fill_args(call))
                self._emit(f"{call.name}({args});")
                return
            self._err(
                "a bare expression statement is not supported by the CUDA "
                "backend in v1 (only print/println and void calls)", stmt)
        if isinstance(stmt, A.Return):
            if stmt.expr is None:
                self._emit("return;")
            else:
                self._emit(f"return {self.gen_expr(stmt.expr, mode)};")
            return
        if isinstance(stmt, A.Break):
            self._emit("break;")
            return
        if isinstance(stmt, A.Continue):
            self._emit("continue;")
            return
        if isinstance(stmt, A.Block):
            self.gen_block(stmt, mode)
            return
        if isinstance(stmt, A.Scope):
            self.gen_block(stmt.body, mode)
            return
        self._err(
            f"statement of type '{type(stmt).__name__}' is not supported by the CUDA "
            "backend in v1", stmt)

    def _gen_print(self, call):
        newline = call.name == "println"
        for i, arg in enumerate(call.args):
            if i > 0:
                self._emit('printf(" ");')
            t = self._expr_type(arg, self._scope_flat(), self.fn)
            if t == "float":
                self._emit('printf("%.17g", {});'.format(self.gen_expr(arg, "host")))
            elif t == "int":
                self._emit('printf("%lld", {});'.format(self.gen_expr(arg, "host")))
            elif t == "bool":
                self._emit('printf("%s", {} ? "true" : "false");'.format(self.gen_expr(arg, "host")))
            elif t == "str":
                self._emit('printf("%s", {});'.format(self.gen_expr(arg, "host")))
            else:
                self._err(f"println cannot print a value of type '{t}' in v1", call)
        if newline:
            self._emit('printf("\\n");')

    def _gen_for(self, stmt, mode):
        expr = stmt.expr
        if isinstance(expr, A.RangeLit):
            start = self.gen_expr(expr.start, mode)
            end = self.gen_expr(expr.end, mode)
            self._emit("{")
            self.indent += 1
            self._emit(f"for (long long {stmt.name} = {start}; {stmt.name} < {end}; {stmt.name}++) {{")
            self.indent += 1
            self.scopes.append({stmt.name: "int"})
            for s in stmt.body.stmts:
                self.gen_stmt(s, mode)
            self.scopes.pop()
            self.indent -= 1
            self._emit("}")
            self.indent -= 1
            self._emit("}")
            return
        if isinstance(expr, A.Call) and expr.name == "range":
            if len(expr.args) == 1:
                start, end = "0LL", self.gen_expr(expr.args[0], mode)
            elif len(expr.args) == 2:
                start = self.gen_expr(expr.args[0], mode)
                end = self.gen_expr(expr.args[1], mode)
            else:
                self._err("range() takes 1 or 2 arguments in v1", expr)
            self._emit("{")
            self.indent += 1
            self._emit(f"for (long long {stmt.name} = {start}; {stmt.name} < {end}; {stmt.name}++) {{")
            self.indent += 1
            self.scopes.append({stmt.name: "int"})
            for s in stmt.body.stmts:
                self.gen_stmt(s, mode)
            self.scopes.pop()
            self.indent -= 1
            self._emit("}")
            self.indent -= 1
            self._emit("}")
            return
        if mode == "kernel":
            self._err("only range loops are supported inside 'parallel "
                      "for' in v1 (array iteration needs the length, "
                      "which the kernel does not receive)", stmt)
        # Array iteration (host only): len + data.
        arr_t = self._expr_type(expr, self._scope_flat(), self.fn)
        et = _elem_type(arr_t)
        if et is None:
            self._err(f"for loop needs an array or range, got '{arr_t}'", stmt)
        if et not in SCALAR_C_TYPE:
            self._err(f"array iteration over element type '{et}' is not "
                      "supported by the CUDA backend in v1", stmt)
        arr = self.gen_expr(expr, mode)
        tmp = f"__forge_i_{self._tmp_counter}"
        self._tmp_counter += 1
        self._emit("{")
        self.indent += 1
        self._emit(f"for (long long {tmp} = 0; {tmp} < {arr}.len; {tmp}++) {{")
        self.indent += 1
        self._emit(f"{SCALAR_C_TYPE[et]} {stmt.name} = {arr}.data[{tmp}];")
        self.scopes.append({stmt.name: et})
        for s in stmt.body.stmts:
            self.gen_stmt(s, mode)
        self.scopes.pop()
        self.indent -= 1
        self._emit("}")
        self.indent -= 1
        self._emit("}")
        return

    # ------------------------------------------------------------------
    # Kernels + launches.
    # ------------------------------------------------------------------
    def _gen_kernel(self, kernel):
        self.out.append(f"__global__ void {kernel.kernel_name()}({kernel.param_list()}) {{")
        self.indent = 1
        self._emit(f"long long {kernel.loop_var} = __forge_start_{kernel.index} + (long long)blockIdx.x * (long long)blockDim.x + (long long)threadIdx.x;")
        self._emit(f"if ({kernel.loop_var} >= __forge_end_{kernel.index}) return;")
        # Kernel-mode scopes: loop var + params.
        self.scopes = [{kernel.loop_var: "int"}]
        for name, t, _a in kernel.arrays:
            self.scopes[0][name] = t
        for name, t in kernel.scalars:
            self.scopes[0][name] = t
        self.fn = self.funcs[kernel.fn_name]
        # The body is emitted statement by statement (no extra braces:
        # the kernel function body already is a block).
        self.scopes.append({})
        for stmt in kernel.node.body.stmts:
            self.gen_stmt(stmt, "kernel")
        self.scopes.pop()
        self.indent = 0
        self.out.append("}")
        self.out.append("")

    def _gen_launch(self, stmt):
        kernel = self._kernel_by_id[id(stmt)]
        k = kernel.index
        self._emit("{")
        self.indent += 1
        self._emit(f"long long __forge_start_{k} = {self.gen_expr(kernel.start, 'host')};")
        self._emit(f"long long __forge_end_{k} = {self.gen_expr(kernel.end, 'host')};")
        dev_names = {}
        for name, t, access in kernel.arrays:
            elem = ARRAY_ELEM_C_TYPE[t]
            dev = f"__forge_d_{name}_{k}"
            dev_names[name] = dev
            self._emit(f"{elem} *{dev} = NULL;")
            self._emit(f"FORGE_CUDA_CHECK(cudaMalloc((void **)&{dev}, sizeof({elem}) * ({name}.len > 0 ? {name}.len : 1)));")
            if access in ("read", "both"):
                self._emit(f"FORGE_CUDA_CHECK(cudaMemcpy({dev}, {name}.data, sizeof({elem}) * {name}.len, cudaMemcpyHostToDevice));")
        self._emit(f"int __forge_blocks_{k} = (int)(((__forge_end_{k} - __forge_start_{k}) + 255) / {THREADS_PER_BLOCK});")
        self._emit(f"if (__forge_blocks_{k} < 1) __forge_blocks_{k} = 1;")
        self._emit(f"{kernel.kernel_name()}<<<__forge_blocks_{k}, {THREADS_PER_BLOCK}>>>({kernel.arg_list(dev_names)});")
        self._emit("FORGE_CUDA_CHECK(cudaGetLastError());")
        self._emit("FORGE_CUDA_CHECK(cudaDeviceSynchronize());")
        for name, t, access in kernel.arrays:
            elem = ARRAY_ELEM_C_TYPE[t]
            dev = dev_names[name]
            if access in ("write", "both"):
                self._emit(f"FORGE_CUDA_CHECK(cudaMemcpy({name}.data, {dev}, sizeof({elem}) * {name}.len, cudaMemcpyDeviceToHost));")
            self._emit(f"FORGE_CUDA_CHECK(cudaFree({dev}));")
        self.indent -= 1
        self._emit("}")

    # ------------------------------------------------------------------
    # Functions + whole program.
    # ------------------------------------------------------------------
    def _c_func_type(self, t, node):
        if t == "void":
            return "void"
        if t in SCALAR_C_TYPE:
            return SCALAR_C_TYPE[t]
        if t in ARRAY_C_TYPE:
            return ARRAY_C_TYPE[t]
        self._err(f"type '{t}' is not supported by the CUDA backend in v1", node)

    def _gen_function(self, fn):
        self.fn = fn
        self.fn_arrays = []
        self._tmp_counter = 0
        for pname, ptype in fn.params:
            self._check_type_supported(ptype, fn)
        self._check_type_supported(fn.ret, fn)
        if fn.name == "main":
            header = "int main(void)"
        else:
            params = ", ".join(
                f"{self._c_func_type(pt, fn)} {pn}" for pn, pt in fn.params)
            header = f"{self._c_func_type(fn.ret, fn)} {fn.name}({params})"
        self.out.append(f"{header} {{")
        self.indent = 1
        self.scopes = [{pn: pt for pn, pt in fn.params}]
        self.scopes.append({})
        for stmt in fn.body.stmts:
            self.gen_stmt(stmt, "host")
        self.scopes.pop()
        if fn.name == "main":
            for name, t in self.fn_arrays:
                self._emit(f"{ARRAY_FREE[t]}({name});")
            self._emit("return 0;")
        self.indent = 0
        self.out.append("}")
        self.out.append("")

    def generate(self):
        self.out = [PREAMBLE]
        self.indent = 0
        for kernel in self.kernels:
            self._gen_kernel(kernel)
        # Forward declarations (Qasida allows calls to later
        # functions; C needs them declared first). Only reachable
        # functions are emitted (see _reachable_from_main).
        for name in sorted(self.reachable):
            if name == "main":
                continue
            fn = self.funcs[name]
            params = ", ".join(
                f"{self._c_func_type(pt, fn)} {pn}" for pn, pt in fn.params)
            self.out.append(f"{self._c_func_type(fn.ret, fn)} {fn.name}({params});")
        if len(self.reachable) > 1:
            self.out.append("")
        # main last (helpers first, so the file reads top-down).
        ordered = [self.funcs[name] for name in sorted(self.reachable)
                   if name != "main"]
        ordered.append(self.funcs["main"])
        for fn in ordered:
            self._gen_function(fn)
        return "\n".join(self.out)


def generate_cuda(program, types=None):
    """Emit CUDA source for a checked Qasida program.

    Replaces the old stub (which checked the raw source text for a
    "parallel_dot"/"parallel_matmul" substring and returned a canned
    program). `program` is the checked AST; `types` is the infer
    map (kept for API parity with the other backends).
    """
    return CudaGen(program, types).generate()
