from dataclasses import dataclass


@dataclass
class Program:
    imports: list  # [path string]
    funcs: list
    structs: list | None = None  # [StructDef]; None for old call sites
    enums: list | None = None  # [EnumDef]
    traits: list | None = None  # [TraitDef]
    impls: list | None = None  # [ImplDef]
    aliases: list | None = None  # [AliasDef]
    newtypes: list | None = None  # [NewtypeDef]
    # File-level effect defaults: the `effect <level>;`
    # directive at the top of this file ("total" /
    # "never_panics" / "unconfined") or None. Last field so
    # positional construction keeps working. The parser also
    # stamps it onto the file's own top-level functions
    # (FuncDef.file_effect) before any import merge, so a
    # merged program's Program node carries no default and
    # isolation falls out of the stamp.
    effect_default: object = None
    # Assurance levels: the `assurance <level>;` directive
    # at the top of this file ("checked" / "contracted" /
    # "proved") or None, stamped onto the file's own
    # top-level functions (FuncDef.file_assurance) exactly
    # like effect_default above.
    assurance_default: object = None
    # Capability effects: the `capabilities <set>;`
    # directive at the top of this file (a list of domain
    # names in canonical order, [] for `capabilities
    # none;`) or None, stamped onto the file's own
    # top-level functions (FuncDef.file_capabilities)
    # exactly like effect_default above.
    capabilities_default: object = None
    # Top-500 #108: direct import edges [(importer file,
    # imported file)] recorded by compiler.load_program;
    # extension-method visibility is decided from them.
    # None for compile_source (no files: everything in the
    # one source is visible to itself).
    import_edges: list | None = None


@dataclass
class StructDef:
    name: str
    fields: list  # [(name, type)]
    line: int
    col: int
    type_params: list | None = None  # [param name] for generic structs
    # Invariants v1: the invariant clause expression (None when
    # absent), a pure bool expression over the fields by bare
    # name. Last field so positional construction keeps working.
    invariant: object = None
    # Top-500 #108: defining file, stamped by load_program
    # ("" for compile_source). An inherent impl in a
    # different file is an extension impl.
    file: str = ""
    # Top-500 #111: embedded type spellings in declaration
    # order (`embed User;`). Each embed is also an ordinary
    # entry in fields, named by its type ((User, User)), so
    # layout/ownership/literals see a named field; this list
    # only drives promotion resolution and fmt. Last field
    # so positional construction keeps working.
    embeds: list | None = None


@dataclass
class EnumDef:
    name: str
    variants: list  # [variant name]
    line: int
    col: int
    type_params: list | None = None
    variant_payloads: dict | None = None  # variant -> payload type or None


@dataclass
class FuncDef:
    name: str
    params: list
    ret: str
    body: object
    line: int
    col: int
    is_extern: bool = False
    type_params: list | None = None  # [param name] for generic functions
    # Source file this function was defined in, stamped
    # by compiler.load_program ("" for compile_source,
    # which has no file). Powers --debug #line output.
    file: str = ""
    # Top-500 #104: default argument expressions, parallel to
    # params (None or the literal AST node). Last field on
    # purpose: generators.py builds FuncDef positionally.
    defaults: list | None = None
    # Top-500 #106: index of the variadic parameter (`...T`),
    # or -1 when the function has none. The variadic param's
    # entry in params carries the array type ("[T]"); the
    # element type is params[variadic][1] with one bracket pair
    # stripped. Last field (after defaults) so positional
    # construction in generators.py keeps working.
    variadic: int = -1
    # Contracts v1: the requires/ensures clause expressions
    # (None when absent). After variadic so positional
    # construction in generators.py keeps working. Generic
    # instantiations deepcopy the FuncDef, so specs carry the
    # clauses; contract_origin (stamped on specs by the
    # checker) keeps blame messages naming the function as
    # written, not the mangled instantiation.
    requires: object = None
    ensures: object = None
    # Effect levels: the declared level ("total" /
    # "never_panics" / "unconfined") or None. After ensures
    # so positional construction keeps working; generic
    # instantiations deepcopy it with the clauses.
    effect: object = None
    # File-level effect defaults: the level of the defining
    # file's `effect <level>;` directive, stamped by the
    # parser on top-level non-extern functions (None when
    # the file has no directive; methods, externs and the
    # generated generator constructor/step never carry it).
    # `effect` may also be "partial": the per-function
    # opt-out from this default, not a level.
    file_effect: object = None
    # Assurance levels: the declared level ("checked" /
    # "contracted" / "proved", or "partial" for the
    # per-function opt-out from a file assurance default)
    # or None; file_assurance is the defining file's
    # `assurance <level>;` directive stamped by the parser
    # on top-level non-extern functions, like file_effect.
    assurance: object = None
    file_assurance: object = None
    # Capability effects: the declared ceiling (a list of
    # domain names in canonical order, [] for
    # `capabilities none`, or "partial" for the
    # per-function opt-out from a file capabilities
    # default) or None; file_capabilities is the defining
    # file's `capabilities <set>;` directive stamped by
    # the parser on top-level non-extern functions, like
    # file_effect.
    capabilities: object = None
    file_capabilities: object = None
    # Typed fails: the declared error-variant set of a
    # `fails { Variant, ... }` clause (a list of variant
    # names in written order, [] for `fails {}`) or None.
    # Last field so positional construction keeps working.
    # Checked against the inferred error set (checker
    # _check_fails_clauses); erased at runtime.
    fails: object = None
    # needs/provide v1: declared service kinds of a
    # `needs { fs, clock }` clause (canonical lowercase
    # names in written order) or None. The checker-entry
    # desugar (needs.py) monomorphises the function per
    # provider assignment and clears this on every clone.
    needs: object = None
    # Row polymorphism: row_params is the declared row
    # variables (`fn map<T, row R>(...)`, at most one in
    # v1) and row_var the variable named by the trailing
    # `row R` clause (the function's row is its concrete
    # capabilities/needs/fails clauses unioned with R).
    # Last fields so positional construction keeps working;
    # generic instantiations and needs clones deepcopy
    # both. Erased at runtime.
    row_params: object = None
    row_var: object = None


@dataclass
class NestedFn:
    # A nested function definition (Top-500 #77): `fn name(params)
    # -> Ret { body }` as a STATEMENT inside a function body.
    # The parser produces it; the checker desugars it in place
    # to `let name = fn(params) -> Ret { body };` (an ordinary
    # Lambda binding) before the statement is checked, so infer
    # and all three codegens never see one. `-> Ret` is required
    # (a missing return type is a parse error). type_params is
    # non-empty only for a generic nested fn, which the checker
    # rejects with a named error in v1 (F5A).
    name: str
    params: list
    ret: str
    body: object
    line: int
    col: int
    type_params: list | None = None


@dataclass
class Pattern:
    """One match-arm pattern (Top-500 #69: value patterns).

    kind: "variant" (enum variant or union member name), "lit_int",
    "lit_bool", "lit_str", "struct", "wildcard", "binding" (a
    struct-field binding, field patterns only). value: the int for
    lit_int, the bool for lit_bool, the string for lit_str, the
    struct name for struct, the member name for variant, the
    binding name for binding, "" for wildcard. fields: for kind
    "struct", the (field_name, Pattern) list in written order.
    binding: the payload binding for variant patterns, ""
    otherwise.
    """
    kind: str
    value: object = None
    fields: list | None = None
    binding: str | None = None  # payload binding for variant patterns, None when absent
    line: int = 0
    col: int = 0


@dataclass
class Match:
    expr: object
    arms: list  # [(Pattern, Block)]; pattern is a Pattern node (#69)
    line: int
    col: int


def pattern_text(pat):
    """Render a Pattern for error messages and fmt (Top-500 #69)."""
    if pat.kind == "lit_int":
        return str(pat.value)
    if pat.kind == "lit_bool":
        return "true" if pat.value else "false"
    if pat.kind == "lit_str":
        return f'"{pat.value}"'
    if pat.kind == "struct":
        inner = ", ".join(f"{fn}: {pattern_text(fp)}" for fn, fp in (pat.fields or []))
        return f"{pat.value} {{ {inner} }}"
    if pat.kind == "binding":
        return str(pat.value)
    if pat.kind == "wildcard":
        return "_"
    return str(pat.value or "")


@dataclass
class Spawn:
    call: object  # Call node
    line: int
    col: int


@dataclass
class Provide:
    # needs/provide v1: `provide { fs: memfs } { body }`.
    # bindings: [(service kind, provider expression)] in
    # written order; body: Block. Desugared away at checker
    # entry (needs.py) before checking/codegen.
    bindings: list
    body: object
    line: int
    col: int


@dataclass
class Scope:
    body: object  # Block node: tasks spawned inside are joined at its end
    line: int
    col: int


@dataclass
class Try:
    expr: object
    line: int
    col: int
    kind: str | None = None  # "Option" or "Result", set by checker
    value_type: str | None = None
    ret_type: str | None = None
    error_type: str | None = None


@dataclass
class Block:
    stmts: list


@dataclass
class Let:
    name: str
    mutable: bool
    ann: object
    expr: object
    line: int
    col: int
    # Top-500 #494: True when the checker proved this let rebinds
    # a name already declared in the same scope (same-type only
    # in v1); codegen then lowers it to the Assign path instead
    # of emitting a second C declaration.
    rebind: bool = False


@dataclass
class Assign:
    name: str
    expr: object
    line: int
    col: int
    # Top-500 #109: compound assignment spelling ("+=", "-=",
    # "*=", "/=", "%=") when written that way; expr is already
    # desugared to BinOp(op, Var(name), rhs) by the parser, so
    # every later pass sees an ordinary assignment. "" for a
    # plain "=". Only fmt reads it (to keep the spelling).
    op: str = ""


@dataclass
class IndexAssign:
    base: object  # Index node whose base is a Var, a field, or another index
    expr: object
    line: int
    col: int


@dataclass
class Pred:
    """One comptime-if predicate (Top-500 #70). A tiny dedicated
    tree — NOT the general expression AST: only the fixed predicate
    set is decidable at compile time.

    kind: "target"/"arch"/"os"/"mode" for valued atoms, "debug"/
    "freestanding" for bare bool atoms, "and"/"or"/"not" for
    combinators. op: "==" / "!=" for valued atoms, "" otherwise.
    value: the string value for valued atoms, None otherwise.
    kids: operand Preds for combinators, None otherwise.
    """
    kind: str
    op: str = ""
    value: object = None
    kids: list | None = None
    line: int = 0
    col: int = 0


def pred_text(pred, parent_prec=0):
    """Render a Pred for error messages and fmt (Top-500 #70).
    Precedence: or=1, and=2, not=3, atom=4; parentheses only
    where the parent would otherwise rebind the operand."""
    if pred.kind == "or":
        s = (f"{pred_text(pred.kids[0], 1)} || "
             f"{pred_text(pred.kids[1], 2)}")
        return f"({s})" if 1 < parent_prec else s
    if pred.kind == "and":
        s = (f"{pred_text(pred.kids[0], 2)} && "
             f"{pred_text(pred.kids[1], 3)}")
        return f"({s})" if 2 < parent_prec else s
    if pred.kind == "not":
        s = f"!{pred_text(pred.kids[0], 3)}"
        return f"({s})" if 3 < parent_prec else s
    if pred.kind in ("debug", "freestanding"):
        return pred.kind
    return f'{pred.kind} {pred.op} "{pred.value}"'


@dataclass
class NamedExpr:
    """`name := expr` (Top-500 #72, walrus). A first-class
    expression node at parse time; the checker resolves it by
    desugaring (only legal in if/while conditions, §3.3) before
    infer/codegen ever see it."""
    name: str
    expr: object
    line: int
    col: int


@dataclass
class ComptimeIf:
    """`comptime if <pred> { } else { }` (Top-500 #70). The checker
    resolves it by splicing the taken branch's statements in place
    (the discarded branch is parsed only, never checked/compiled).
    els is a Block, or a one-statement Block wrapping a nested
    ComptimeIf for `else comptime if`, or None when else-less.
    """
    pred: object  # Pred
    then: object  # Block
    els: object  # Block or None
    line: int
    col: int


@dataclass
class If:
    cond: object
    then: object
    els: object
    line: int
    col: int


@dataclass
class While:
    cond: object
    body: object
    line: int
    col: int
    label: object = None
    # Top-500 #72: True when the condition binds a walrus
    # (set by the checker's desugar); `continue` targeting
    # this loop is an error in v1 (it would skip the re-read).
    has_walrus: bool = False


@dataclass
class For:
    name: str
    expr: object
    body: object
    line: int
    col: int
    label: object = None


@dataclass
class ParallelFor(For):
    """GPU backend (Phase 1): `parallel for i in 0..n { body }`.

    A SUBCLASS of For on purpose: every pass that dispatches on
    `isinstance(stmt, A.For)` — checker, infer, native codegen
    (serial lowering), big32 codegen, loop-proof, error sets,
    tail calls, generators, nested functions — treats it as an
    ordinary for loop, which is exactly the serial semantics.
    The GPU meaning lives in exactly two places: the checker's
    body validation (rejects cross-iteration dependencies, so a
    program that runs serially cannot silently change meaning
    in parallel) and codegen_cuda.py (lowers the body to a
    __global__ kernel). pretty.py has its own branch so `fmt`
    round-trips the `parallel` keyword.
    """



@dataclass
class Break:
    line: int
    col: int
    label: object = None


@dataclass
class Continue:
    line: int
    col: int
    label: object = None


@dataclass
class TraitDef:
    name: str
    # [(name, params, ret, line, col, body, has_self)]; params
    # exclude the receiver. Top-500 #110: body is a Block for a
    # default method (has_self is then always true), None for a
    # required signature-only method.
    methods: list
    line: int
    col: int


@dataclass
class ImplDef:
    trait: object  # trait name, or None for an inherent impl
    # Receiver type spelling: a struct name for trait/real
    # impls; Top-500 #108 extension impls may name str, a
    # primitive, an array type ([T] / [int]) or a generic
    # struct instantiation (Box<T> / Box<int>).
    struct: str
    methods: list  # [FuncDef], each with the receiver as first param
    line: int
    col: int
    # Top-500 #108: defining file, stamped by load_program.
    file: str = ""


@dataclass
class AliasDef:
    name: str
    target: str  # a type spelling, e.g. "int", "[int]", "Stack<int>"
    line: int
    col: int
    # Refinement types v1: `type Month = int where self >= 1 &&
    # self <= 12;` carries [(op, bound), ...] here (None for a
    # plain alias). The hosted parser encodes the same list in
    # the AliasDef node's label as canonical predicate text.
    refine: list | None = None


@dataclass
class NewtypeDef:
    name: str
    target: str  # the underlying type; the newtype is DISTINCT from it
    line: int
    col: int


@dataclass
class Yield:
    """`yield expr;` (Top-500 #74). A statement in a generator fn;
    the checker resolves it by desugaring the fn into a state
    machine before infer/codegen ever see it."""
    expr: object
    line: int
    col: int


@dataclass
class Return:
    expr: object
    line: int
    col: int


@dataclass
class ExprStmt:
    expr: object
    line: int
    col: int
    # Top-500 #487/#489: True when this expression statement
    # was written without a semicolon directly before the
    # closing brace of its block (a tail expression). The
    # parser converts it to a Return in a non-void function /
    # lambda body (implicit return); anywhere else it stays an
    # ordinary expression statement (semicolon optional before
    # `}`). The hosted parser marks the same node with
    # label "tail".
    tail: bool = False


@dataclass
class IntLit:
    value: int
    line: int
    col: int


@dataclass
class FloatLit:
    value: float
    line: int
    col: int


@dataclass
class StrLit:
    value: str
    line: int
    col: int


@dataclass
class BoolLit:
    value: bool
    line: int
    col: int


@dataclass
class ArrayLit:
    elems: list
    line: int
    col: int
    # Top-500 #106: declared element type of a synthetic pack
    # literal built by resolve_call_args (None for a parsed
    # literal). Codegen prefers it over the infer table: the
    # pack's elements may be int literals for a `...float` pack
    # (first-element derivation would say "[int]"), and an
    # empty pack has no element at all.
    elem_type: str | None = None


@dataclass
class TupleLit:
    elems: list
    line: int
    col: int


@dataclass
class StructLit:
    name: str
    fields: list  # [(field_name, expr)]
    line: int
    col: int
    concrete_type: str | None = None  # set by checker: base name or "Base<args>"


@dataclass
class FieldAccess:
    base: object
    field: str
    line: int
    col: int


@dataclass
class MethodCall:
    base: object
    method: str
    args: list
    line: int
    col: int
    # Top-500 #108: mangled callee name stamped by the
    # checker (Struct__method for a real method,
    # __qasida_ext__... for an extension method, with an
    # __inst__ suffix for a generic extension). None until
    # checked / for range and opaque receivers, whose
    # dispatch is not a plain function call.
    resolved: object = None
    # Direct fn-field call (b.f(x) where f is a fn-typed
    # struct field and no method of that name wins): the
    # checker stamps the field's fn type here instead of a
    # resolved callee, and effects/infer/codegen treat the
    # node as an indirect call through that type (its row
    # joins exactly, like a let-bound call). None for an
    # ordinary method call.
    fn_type: object = None


@dataclass
class FieldAssign:
    target: object  # FieldAccess node
    expr: object
    line: int
    col: int
    # Top-500 #109: compound spelling, as on Assign.
    op: str = ""


@dataclass
class Var:
    name: str
    line: int
    col: int
    # Set by the checker (Top-500 #103, FN-C1): True when this Var
    # is a bare function name used as a fn value (not a local).
    # Codegen reads it to collect wrapper functions.
    is_fn_value: bool = False


@dataclass
class Lambda:
    # A closure literal (Top-500 #101): fn(params) -> ret { body }.
    # params is [(name, type)] like FuncDef; ret is "void" when the
    # `-> R` is omitted. Stamped by the checker: captures is the
    # first-use-ordered [(name, type)] of captured variables, and
    # fn_type is the fn-type string of the lambda.
    params: list
    ret: str
    body: object
    line: int
    col: int
    captures: list | None = None
    fn_type: str | None = None
    # Row clauses on a lambda (fn-type rows): needs is a
    # list of service kinds or None; fails is a list of
    # variant names ([] = explicit fails {}) or None
    # (undeclared = TOP). The needs resolver captures the
    # provider boxes for `needs` from the enclosing scope.
    needs: list | None = None
    fails: list | None = None
    # Capability row clause on a lambda: `capabilities
    # none|console, file` (declaration spelling), a list
    # of domains ([] = none) or None (undeclared = TOP).
    # The effect walker checks the body against it.
    capabilities: list | None = None
    # Syntax-sugar batch (Top-500 #482/#483/#488): True when
    # the `-> R` was omitted (ret is then the placeholder
    # "void"). The checker infers the return type from the
    # body's return statements (all must agree exactly) and
    # stamps it into ret; an explicit `-> void` keeps the old
    # void rules. The hosted parser marks the same node with
    # label "infer".
    ret_omitted: bool = False
    # Type ascription (Top-500 #495): True only for the
    # identity lambda `(expr: Type)` desugars to. The
    # checker binds its parameter at the written type
    # (not the readonly view a plain heap parameter
    # binds) and checks the operand with strict
    # accepts(), so ascription is a checked annotation
    # whose value keeps exactly the written type --
    # never a readonly-to-mutable laundering route.
    # The hosted parser marks the same node with
    # label "ascribe".
    ascribe: bool = False


@dataclass
class NamedArg:
    # A named call argument (Top-500 #105): `name: expr` inside a
    # call's parentheses. Lives inside Call/MethodCall/
    # IndirectCall.args in call order, mixed with positional
    # expressions. The checker validates names against the
    # callee's declared params and codegen reorders to declared
    # order (resolve_call_args below); passes that zip args with
    # params must resolve first.
    name: str
    expr: object
    line: int
    col: int


@dataclass
class Spread:
    # Top-500 #485: `...expr` as a call argument. Only valid
    # as the sole variadic-pack argument of a variadic
    # function (`f(a, ...xs)` where xs: [T] and the pack is
    # `...T`); the checker rejects every other position with
    # a named error. Array-literal spread desugars in the
    # parser and never builds this node. Hosted kind 61.
    expr: object
    line: int
    col: int


def resolve_call_args(args, params, defaults, variadic=-1, line=0, col=0):
    """Top-500 #105: reorder a call's args (which may contain
    NamedArg nodes) into declared parameter order, filling any
    missing defaulted params with their default literals (#104).
    Top-500 #106: when `variadic` >= 0 (index of the trailing
    `...T` parameter), the positional args beyond the fixed
    params are bundled into ONE ArrayLit for the pack slot (an
    empty literal for zero extra args), stamped with the
    declared element type so codegen emits the pack with the
    right type. Returns the resolved list, or the ORIGINAL list
    object when nothing needs doing (no named args, no fill,
    no variadic pack), or None when the args cannot be resolved
    (unknown name / supplied twice / positional after named /
    missing required param / variadic supplied by name) — the
    checker rejects those first, so codegen treats None as
    'leave the call alone'. Defaults are deep-copied per call
    site so no state is shared between calls."""
    has_named = False
    for a in args:
        if isinstance(a, NamedArg):
            has_named = True
            break
    if variadic < 0 and not has_named and len(args) >= len(params):
        return args
    import copy
    defaults = defaults or [None] * len(params)
    if variadic >= 0:
        # The variadic param is last by construction; the fixed
        # params are params[:variadic] and the pack slot is
        # params[variadic] with array type "[T]".
        n_fixed = variadic
        pt = params[variadic][1]
        elem = pt[1:-1] if pt.startswith("[") and pt.endswith("]") else pt
        resolved = [None] * len(params)
        pos = 0
        seen_named = False
        for a in args:
            if isinstance(a, NamedArg):
                seen_named = True
                if a.name == params[variadic][0]:
                    return None
                idx = None
                for i in range(n_fixed):
                    if params[i][0] == a.name:
                        idx = i
                        break
                if idx is None or resolved[idx] is not None:
                    return None
                resolved[idx] = a.expr
            else:
                if seen_named:
                    return None
                if pos < n_fixed:
                    if resolved[pos] is not None:
                        return None
                    resolved[pos] = a
                pos += 1
        # Positional args beyond the fixed params are the pack.
        pack = []
        for pos, a in enumerate(args):
            if isinstance(a, NamedArg):
                break
            if pos >= n_fixed:
                pack.append(a)
        for i in range(n_fixed):
            if resolved[i] is None:
                d = defaults[i]
                if d is None:
                    return None
                resolved[i] = copy.deepcopy(d)
        if len(pack) == 1 and isinstance(pack[0], Spread):
            # Top-500 #485: `f(...xs)` — the spread array IS
            # the pack value; no synthetic literal.
            resolved[variadic] = pack[0].expr
            return resolved
        if any(isinstance(a, Spread) for a in pack):
            return None
        if pack:
            pline, pcol = pack[0].line, pack[0].col
        else:
            pline, pcol = line, col
        resolved[variadic] = ArrayLit(pack, pline, pcol, elem_type=elem)
        return resolved
    resolved = [None] * len(params)
    pos = 0
    seen_named = False
    for a in args:
        if isinstance(a, NamedArg):
            seen_named = True
            idx = None
            for i, (pn, _pt) in enumerate(params):
                if pn == a.name:
                    idx = i
                    break
            if idx is None or resolved[idx] is not None:
                return None
            resolved[idx] = a.expr
        else:
            if seen_named:
                return None
            if pos >= len(params):
                return None
            resolved[pos] = a
            pos += 1
    for i in range(len(params)):
        if resolved[i] is None:
            d = defaults[i]
            if d is None:
                return None
            resolved[i] = copy.deepcopy(d)
    return resolved


@dataclass
class Call:
    name: str
    args: list
    line: int
    col: int
    concrete_type: str | None = None  # set by checker for enum constructions
    fn_type: str | None = None  # set by checker for indirect calls through
    # a fn-typed variable (Top-500 #103): the callee's fn type,
    # which codegen uses for the argument-ownership loop.
    trycall_fn_type: str | None = None  # set by checker for try_call
    # (Top-500 #48): the callee's fn type. Deliberately NOT
    # fn_type — is_fresh_str/is_fresh_fn read fn_type and would
    # wrongly treat try_call as returning R instead of Result.


@dataclass
class IndirectCall:
    # Calling through a computed fn value: handlers[i](x),
    # make()(x), (f)(x). The callee is any expression whose type
    # is a fn type (Top-500 #103). fn_type is stamped by the
    # checker: the callee's fn type, for codegen's ownership loop.
    callee: object
    args: list
    line: int
    col: int
    fn_type: str | None = None


@dataclass
class Index:
    base: object
    index: object
    line: int
    col: int


@dataclass
class TupleIndex:
    base: object
    index: int
    line: int
    col: int


@dataclass
class RangeLit:
    start: object
    end: object
    line: int
    col: int


@dataclass
class Defer:
    call: object
    line: int
    col: int


@dataclass
class Cast:
    expr: object
    target: str
    line: int
    col: int


@dataclass
class BinOp:
    op: str
    left: object
    right: object
    line: int
    col: int
    # Top-500 #109: when the operator resolved to a user
    # method (struct operator overloading), the checker
    # stamps the mangled callee here (Struct__add, an
    # overloaded-real __qasida_ext__... name, or an extension
    # __qasida_ext__... name) exactly like MethodCall.resolved
    # (#108). None for every built-in operator meaning.
    # "!=" stamps the eq callee (codegen negates); ordering
    # stamps the cmp callee (codegen compares against 0).
    resolved: object = None


@dataclass
class UnaryOp:
    op: str
    expr: object
    line: int
    col: int
    # Top-500 #109: mangled neg callee for unary "-" on a
    # struct, stamped by the checker; None for built-ins.
    resolved: object = None


def find_resolved_operator(node, _seen=None):
    """First BinOp/UnaryOp stamped with a #109 operator
    callee under node, or None. Backend gates (big32/WASM)
    use it so a struct operator gets the named method-call
    rejection before signature validation rejects the
    operator method's struct parameter/return type."""
    if _seen is None:
        _seen = set()
    if id(node) in _seen:
        return None
    if isinstance(node, (BinOp, UnaryOp)) and node.resolved:
        return node
    if isinstance(node, (list, tuple)):
        _seen.add(id(node))
        for item in node:
            found = find_resolved_operator(item, _seen)
            if found is not None:
                return found
        return None
    if isinstance(node, dict):
        _seen.add(id(node))
        for item in node.values():
            found = find_resolved_operator(item, _seen)
            if found is not None:
                return found
        return None
    if hasattr(node, "__dict__"):
        _seen.add(id(node))
        for item in vars(node).values():
            found = find_resolved_operator(item, _seen)
            if found is not None:
                return found
    return None


# ------------------------------------------------------------------
# Contracts v1: contract-expression purity. A clause may mention
# parameters (and `result` in ensures), literals, arithmetic,
# comparisons, &&/||/!, len(...), field reads and index reads —
# nothing else. No user calls, no IO, no mutation, no spawn, no
# `?`. Checked at parse time in both compilers so no later
# transform can desugar an impure form into an accepted one.
# Returns (message, line, col) for the first violation, or None.
# ------------------------------------------------------------------

_CONTRACT_BINOPS = {"+", "-", "*", "/", "%",
                    "==", "!=", "<", "<=", ">", ">=",
                    "&&", "||"}


def contract_purity_error(expr, allow_result, kind="contract",
                          in_old=False):
    # kind is "contract" (requires/ensures) or "invariant"
    # (struct invariant clause); the purity rules are identical,
    # only the blame wording differs. For an invariant,
    # allow_result is true only when a field is literally named
    # result (the parser knows the fields by then).
    # Old/new v1: old(expr) is allowed only in an ensures clause
    # (allow_result true, kind "contract"), never nested, and
    # result has no entry value inside it. The snapshot type
    # restriction is the checker's (it knows the types).
    if isinstance(expr, (IntLit, FloatLit, StrLit, BoolLit)):
        return None
    if isinstance(expr, Var):
        if expr.name == "result" and in_old:
            return (("old(result) is not supported in v1 "
                     "(result has no entry value)"),
                    expr.line, expr.col)
        if expr.name == "result" and not allow_result:
            if kind == "invariant":
                return (("'result' is not available in an "
                         "invariant clause"), expr.line, expr.col)
            return ("'result' is only available in an ensures clause",
                    expr.line, expr.col)
        return None
    if isinstance(expr, BinOp):
        if expr.op not in _CONTRACT_BINOPS:
            return (f"{kind} expression must be pure in v1",
                    expr.line, expr.col)
        return (contract_purity_error(expr.left, allow_result, kind,
                                      in_old)
                or contract_purity_error(expr.right, allow_result,
                                         kind, in_old))
    if isinstance(expr, UnaryOp):
        if expr.op not in ("-", "!"):
            return (f"{kind} expression must be pure in v1",
                    expr.line, expr.col)
        return contract_purity_error(expr.expr, allow_result, kind,
                                     in_old)
    if isinstance(expr, Call):
        if expr.name == "old":
            if kind == "invariant":
                return (("'old()' is not available in an "
                         "invariant clause"), expr.line, expr.col)
            if in_old:
                return (("nested old() is not supported in v1 "
                         "(old(old(x)))"), expr.line, expr.col)
            if not allow_result:
                return (("'old()' is only available in an ensures "
                         "clause (it snapshots a parameter's entry "
                         "value)"), expr.line, expr.col)
            if len(expr.args) != 1:
                return ("old() takes exactly one argument",
                        expr.line, expr.col)
            return contract_purity_error(expr.args[0], False, kind,
                                         in_old=True)
        # len(...) is the one pure builtin a clause may use.
        if expr.name != "len" or len(expr.args) != 1:
            return (f"{kind} expression must be pure in v1",
                    expr.line, expr.col)
        return contract_purity_error(expr.args[0], allow_result, kind,
                                     in_old)
    if isinstance(expr, FieldAccess):
        return contract_purity_error(expr.base, allow_result, kind,
                                     in_old)
    if isinstance(expr, TupleIndex):
        return contract_purity_error(expr.base, allow_result, kind,
                                     in_old)
    if isinstance(expr, Index):
        return (contract_purity_error(expr.base, allow_result, kind,
                                      in_old)
                or contract_purity_error(expr.index, allow_result,
                                         kind, in_old))
    return (f"{kind} expression must be pure in v1",
            getattr(expr, "line", 0), getattr(expr, "col", 0))
