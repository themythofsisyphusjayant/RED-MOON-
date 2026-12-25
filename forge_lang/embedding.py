"""Top-500 #111: struct embedding promotion resolution.

`embed User;` inside a struct stores the embedded value as an
ordinary field named by its type (`User: User`), so layout,
ownership, move/drop and freeing are exactly a named field's.
Promotion is name resolution only: a field or method of an
embedded struct (transitively, through its own embeds) is usable
directly on the outer value, resolved at check time to the
explicit field path (`a.name` -> `a.User.name`,
`a.greet()` -> `a.User.greet()`).

Collision rules (the #108/#110 rules): a member declared on the
outer struct wins over a promoted one; among promoted members
the shallowest embedding depth wins, and two paths at the same
depth promoting the same name are an ambiguity error at the use
site -- never a silent pick. The explicit path always resolves
it. Embedding does not confer the embedded struct's trait
impls in v1, and only named non-generic structs may be embedded.
"""


def promoted_paths(embeds, has_member, struct_name, member):
    """Promotion paths for `member` on `struct_name`.

    embeds maps a struct name to its embedded type names, in
    declaration order. has_member(struct, member) reports a
    member declared on that struct itself (a field for field
    promotion; a real or visible extension method for method
    promotion). Returns the list of explicit field paths (each
    a tuple of embedded field names, outermost first) at the
    shallowest depth: [] when nothing promotes the member,
    [path] for the unique promotion, and 2+ paths when the
    use is ambiguous. A member declared on struct_name itself
    returns [()] -- the outer declaration wins and no path is
    needed. The owning struct of a path is its last element.
    """
    if has_member(struct_name, member):
        return [()]
    found = []

    def walk(owner, prefix, seen):
        for embedded in embeds.get(owner, []):
            if embedded in seen:
                continue
            path = prefix + (embedded,)
            if has_member(embedded, member):
                found.append(path)
            else:
                walk(embedded, path, seen | {embedded})

    walk(struct_name, (), {struct_name})
    if not found:
        return []
    shallowest = min(len(path) for path in found)
    paths = []
    for path in found:
        if len(path) == shallowest and path not in paths:
            paths.append(path)
    return paths


def embedding_cycle(embeds, start):
    """The embedding cycle reachable from `start`, or None.

    Returns the chain [start, ..., start] naming the cycle in
    embedding order, for the checker error message.
    """
    def visit(owner, chain):
        for embedded in embeds.get(owner, []):
            if embedded == start:
                return chain + [embedded]
            if embedded in chain:
                continue
            hit = visit(embedded, chain + [embedded])
            if hit is not None:
                return hit
        return None

    return visit(start, [start])
