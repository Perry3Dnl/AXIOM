"""AXIOM-C modules: loading, name resolution and content-based identity (manual §14).

A module is one source file. `use "path" (a, b as c, T)` makes the named exports of another module
visible; `export` marks a definition or type alias as visible to other modules. Exported definitions
carry a complete explicit signature, which is all an importer relies on.

Linking is static and happens here, before analysis: every definition of every module is renamed to
an internal name (`geo.area` for definition `area` of module `geo`; the program's own definitions keep
their names), references are rewritten, and type aliases are expanded in place. The analysis in axc.py
then sees one set of definitions, and the engine format is unchanged.

Identity: sha256 over the module's token stream (comments and layout removed, text literals by value),
with each `use` path replaced by the identity of the module it names. Two files with the same
definitions and the same dependencies therefore have the same identity wherever they are stored.
"""
import os, hashlib
from axc_parse import parse_module, Node, CompileError, where

IDENTITY_VERSION = 'axiom-module-1'
TYPE_NODES = ('RecT', 'SeqT', 'NameT')

class Source:
    __slots__ = ('base', 'src', 'label')
    def __init__(self, base, src, label): self.base, self.src, self.label = base, src, label

class Module:
    def __init__(self, path, display, ident):
        self.path, self.display, self.ident = path, display, ident
        self.exports = {}          # exported definition name -> internal name
        self.type_exports = {}     # exported alias name -> expanded type node
        self.defs = []             # renamed definition Nodes
        self.source = None

class Loader:
    def __init__(self, reserved, prelude_names):
        self.reserved, self.prelude = set(reserved), set(prelude_names)
        self.sources = []          # Source, by base offset
        self.next_base = 0
        self.by_path, self.by_ident = {}, {}
        self.displays = set()
        self.modules = []          # in dependency order (dependencies first); the program is last

    # ------------------------------------------------------------ positions
    def where(self, pos):
        for s in reversed(self.sources):
            if s.base <= pos <= s.base + len(s.src):
                return s.label + where(s.src, pos - s.base)
        return 'prelude'
    def err(self, pos, msg): raise CompileError(f"{self.where(pos)}: {msg}")

    # ------------------------------------------------------------ loading
    def load(self, src, path, root=False, chain=()):
        """Load one module and, first, everything it uses. Returns the Module."""
        real = os.path.realpath(path) if path else None
        if real and real in self.by_path: return self.by_path[real]
        base = self.next_base; self.next_base += len(src) + 1
        if root: self.home = os.path.dirname(real) if real else os.getcwd()
        if root:
            label = ''
        else:
            try:
                label_path = os.path.relpath(path, self.home)
            except ValueError:       # Windows: module and program can be on different drives.
                label_path = os.path.abspath(path)
            label = f"{label_path}: "
        source = Source(base, src, label); self.sources.append(source)
        parser, (defs, types) = parse_module(src, base, label)
        here = os.path.dirname(real) if real else os.getcwd()

        visible, aliases = {}, {}            # source name -> internal definition name / type node
        origin = {}                          # source name -> where it came from (for messages)
        dep_ids = {}                         # token index of a use path -> identity of that module
        for path_text, pin, items, upos, ptok in parser.uses:
            target = os.path.normpath(os.path.join(here, path_text))
            if not os.path.isfile(target): self.err(upos, f"module file not found: {path_text}")
            treal = os.path.realpath(target)
            if treal in chain or treal == real:
                cyc = ' -> '.join(os.path.basename(c) for c in chain + (real or '<program>', treal))
                self.err(upos, f"modules use each other in a cycle ({cyc}); a module may only use modules below it")
            with open(target, encoding='utf-8') as f: tsrc = f.read()
            m = self.load(tsrc, target, False, chain + ((real or '<program>'),))
            if pin is not None and not m.ident.startswith(pin):
                self.err(upos, f"{path_text} has identity {m.ident[:16]}…, but this use is pinned to {pin}")
            dep_ids[ptok] = m.ident
            for name, local, ipos in items:
                if local in visible or local in aliases:
                    self.err(ipos, f"'{local}' is already imported from {origin[local]}; use 'as' to give one a different name")
                if name in m.exports:
                    if local in self.reserved or local in self.prelude:
                        self.err(ipos, f"'{local}' names a built-in capability; import it with 'as' under another name")
                    visible[local] = m.exports[name]
                elif name in m.type_exports:
                    aliases[local] = m.type_exports[name]
                else:
                    private = any(d.source_name == name for d in m.defs) or name in m.private_types
                    self.err(ipos, f"{path_text} does not export '{name}'" + (" (it is private to that module)" if private else ""))
                origin[local] = path_text

        # local definitions and type aliases
        display = self.display_name(path, root)
        local_names = {}
        for d in defs:
            if d.name in self.reserved: self.err(d.pos, f"'{d.name}' is a built-in capability")
            if d.name in local_names: self.err(d.pos, f"'{d.name}' defined twice")
            if d.name in visible: self.err(d.pos, f"'{d.name}' is both defined here and imported from {origin[d.name]}")
            local_names[d.name] = d.name if root else f"{display}.{d.name}"
        for n in types:
            if n in aliases: self.err(base, f"type '{n}' is both defined here and imported from {origin[n]}")
        for n in parser.exports:
            if n not in local_names and n not in types: self.err(base, f"'{n}' is exported but not defined")
        aliases.update(types)
        expanded = {n: self.expand(t, aliases, base, ()) for n, t in aliases.items()}

        # rewrite references and expand types
        rewrite = {n: i for n, i in local_names.items() if n != i}
        rewrite.update(visible)
        for d in defs:
            bound = self.binders(d)
            for n in sorted(bound & set(rewrite)):
                self.err(d.pos, f"in '{d.name}': local name '{n}' hides the definition '{n}'; choose another name")
            self.rename(d.body, rewrite)
            d.f['params'] = [(pn, self.expand(t, expanded, pp, ()) if t else None, pp) for pn, t, pp in d.params]
            if d.ann is not None: d.f['ann'] = self.expand(d.ann, expanded, d.pos, ())
            self.expand_body(d.body, expanded)
            d.f['source_name'] = d.name
            d.f['name'] = local_names[d.name]

        # exported signatures must be complete: every parameter and the result have a declared domain
        for d in defs:
            if not d.export: continue
            missing = [pn for pn, t, _ in d.params if t is None]
            if missing: self.err(d.pos, f"exported '{d.source_name}' needs a declared domain for parameter(s) {', '.join(missing)}")
            if d.ann is None: self.err(d.pos, f"exported '{d.source_name}' needs a declared result domain (': T'), and its failures !F and effects @E if any")
            d.f['fails'] = d.fails or set(); d.f['effects'] = d.effects or set()

        ident = self.identity(parser.t, dep_ids)
        if not root and ident in self.by_ident:          # same content, same dependencies: the same module
            m = self.by_ident[ident]
            self.by_path[real] = m
            return m
        m = Module(path, display, ident)
        m.source = source
        m.defs = defs
        m.exports = {d.source_name: d.name for d in defs if d.export}
        m.type_exports = {n: expanded[n] for n in types if n in parser.exports}
        m.private_types = {n for n in types if n not in parser.exports}
        m.aliases = expanded
        m.visible = {l: (i, origin[l]) for l, i in visible.items()}   # imported name -> (internal name, use path)
        m.uses = [(p, dep_ids[t]) for p, _, _, _, t in parser.uses]
        if real: self.by_path[real] = m
        if not root: self.by_ident[ident] = m; self.displays.add(display)
        self.modules.append(m)
        return m

    def display_name(self, path, root):
        if root: return ''
        stem = os.path.splitext(os.path.basename(path))[0]
        name, k = stem, 1
        while name in self.displays: k += 1; name = f"{stem}~{k}"
        return name

    # ------------------------------------------------------------ identity
    @staticmethod
    def identity(tokens, dep_ids):
        h = hashlib.sha256(IDENTITY_VERSION.encode())
        for i, (kind, value, _) in enumerate(tokens):
            if i in dep_ids: kind, value = 'module', dep_ids[i]
            h.update(b'\x00' + kind.encode() + b'\x01' + value.encode('utf-8'))
        return h.hexdigest()

    # ------------------------------------------------------------ tree walks
    def binders(self, d):
        """Every name the definition binds locally (parameters, bindings, lambda parameters, generators,
        match variables)."""
        out = {pn for pn, _, _ in d.params}
        def walk(n):
            if isinstance(n, Node):
                if n.kind == 'bind': out.add(n.name)
                elif n.kind == 'lam': out.update(n.params)
                elif n.kind == 'comp':
                    for c in n.clauses:
                        if c[0] == 'gen': out.add(c[1])
                elif n.kind == 'match':
                    for pat, _, _ in n.arms:
                        if pat[0] == 'var': out.add(pat[1])
                for v in n.f.values(): walk(v)
            elif isinstance(n, (list, tuple)):
                for v in n: walk(v)
        walk(d.body)
        return out

    def rename(self, n, rw):
        if isinstance(n, Node):
            if n.kind == 'call' and n.fn in rw: n.f['fn'] = rw[n.fn]
            elif n.kind == 'name' and n.name in rw: n.f['name'] = rw[n.name]
            for v in n.f.values(): self.rename(v, rw)
        elif isinstance(n, (list, tuple)):
            for v in n: self.rename(v, rw)

    def expand(self, t, aliases, pos, seen):
        """Replace alias names in a type node by their definitions (aliases are structural)."""
        if t is None: return None
        if t[0] == 'RecT': return ('RecT', tuple((n, self.expand(x, aliases, pos, seen)) for n, x in t[1]))
        if t[0] == 'SeqT': return ('SeqT', t[1], self.expand(t[2], aliases, pos, seen))
        if t[0] == 'NameT' and t[1] in aliases:
            if t[1] in seen: self.err(pos, f"type '{t[1]}' is defined in terms of itself")
            return self.expand(aliases[t[1]], aliases, pos, seen + (t[1],))
        return t

    def expand_body(self, n, aliases):
        if isinstance(n, Node):
            if n.kind in ('as', 'assert'): n.f['t'] = self.expand(n.t, aliases, n.pos, ())
            for k, v in n.f.items():
                if k != 't': self.expand_body(v, aliases)
        elif isinstance(n, list):
            for v in n: self.expand_body(v, aliases)
        elif isinstance(n, tuple) and not (n and n[0] in TYPE_NODES):
            for v in n: self.expand_body(v, aliases)
