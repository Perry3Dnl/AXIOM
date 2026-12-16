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

Modules v2 (docs/proposals/modules-v2.md): a header line `alias => full.name#pin @E…` at the top of a file
names a module by its global full name (`axiom.stats` is the file axiom/stats.axc under a module root); the
body reaches it only as `alias.member`. The pin is required and must be a prefix of the module's identity;
the effects must be exactly those declared by the exports the file uses. In identity, the full name and
pin are replaced by the named module's identity.
"""
import os, hashlib, difflib, re, stat
from axc_parse import parse_module, Node, CompileError, where, NAME_PART

PIN_SHOWN = 16                 # hex digits the compiler prints in a suggested pin (12..64 accepted)
BUNDLED_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'modules')
FULL_NAME = re.compile(r'[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+')

def module_roots(extra=()):
    """Module roots in search order: --path directories, then AXIOM_PATH entries, then the bundled root."""
    out = []
    for d in list(extra) + [d for d in os.environ.get('AXIOM_PATH', '').split(os.pathsep) if d] + [BUNDLED_ROOT]:
        r = os.path.realpath(d)
        if r not in out: out.append(r)
    return out

def all_modules(roots):
    """{full name: [file, …]} for every module file under the roots (names of two or more valid parts)."""
    found = {}
    for r in roots:
        if not os.path.isdir(r): continue
        for d, dirs, files in os.walk(r):
            rel = os.path.relpath(d, r)
            parts = [] if rel == '.' else rel.split(os.sep)
            if not all(NAME_PART.fullmatch(p) for p in parts): dirs[:] = []; continue
            dirs.sort()
            for f in sorted(files):
                stem, ext = os.path.splitext(f)
                if ext == '.axc' and NAME_PART.fullmatch(stem) and parts:
                    found.setdefault('.'.join(parts + [stem]), []).append(os.path.join(d, f))
    return found

def closest(word, options, n=3):
    return difflib.get_close_matches(word, sorted(set(options)), n=n, cutoff=0.6)

def did_you_mean(word, options):
    c = closest(word, options)
    return f" Did you mean: {', '.join(c)}?" if c else ''

def effect_key(e): return (e[0] != '@', e[1:])

def header_line(alias, name, pin, effects):
    return f"{alias} => {name}#{pin}" + ''.join(' ' + e for e in sorted(effects, key=effect_key))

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
    def __init__(self, reserved, prelude_names, roots=None):
        self.reserved, self.prelude = set(reserved), set(prelude_names)
        self.roots = module_roots() if roots is None else roots
        self._all = None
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

    # ------------------------------------------------------------ names -> files
    def known(self):
        if self._all is None: self._all = all_modules(self.roots)
        return self._all
    def resolve(self, name, pos):
        """The file of the module with this full name: <root>/a/b/c.axc, in exactly one root."""
        parts = name.split('.')
        hits = []
        for r in self.roots:
            d, ok = r, True
            for p in parts[:-1]:
                if not (os.path.isdir(d) and p in os.listdir(d)): ok = False; break
                d = os.path.join(d, p)
            if ok and os.path.isdir(d) and parts[-1] + '.axc' in os.listdir(d):   # exact case, on any file system
                hits.append(os.path.join(d, parts[-1] + '.axc'))
        if len(hits) > 1:
            self.err(pos, f"module {name} is found in more than one module root ({', '.join(hits)}); "
                          f"a full name must name exactly one module")
        if not hits:
            known = self.known()
            ns = parts[0]
            near = closest(name, known)
            same_ns = sorted(n for n in known if n.split('.')[0] == ns)
            msg = f"no module named {name} (looked for {os.path.join(*parts)}.axc in: {', '.join(self.roots)})."
            if near: msg += f" Did you mean: {', '.join(near)}?"
            elif same_ns: msg += f" Modules in {ns}: {', '.join(same_ns[:20])}{' …' if len(same_ns) > 20 else ''}."
            else: msg += f" There is no namespace {ns}; namespaces: {', '.join(sorted({n.split('.')[0] for n in known})) or 'none'}."
            self.err(pos, msg)
        return hits[0]

    # ------------------------------------------------------------ loading
    def load(self, src, path, root=False, chain=(), fullname=None):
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

        # The declared digest participates in token identity. Verify bytes
        # before admitting the module. This is build-time checking, not loading.
        artifacts = {}
        for relative, digest, pos in parser.artifacts:
            if relative in artifacts:
                self.err(pos, f"duplicate artifact declaration: {relative}")
            self.verify_artifact(real, relative, digest, pos)
            artifacts[relative] = digest

        visible, aliases = {}, {}            # source name -> internal definition name / type node
        origin = {}                          # source name -> where it came from (for messages)
        dep_ids = {}                         # token index of a use path -> identity of that module
        skip = set()                         # token indexes left out of identity (the rest of a header's name and pin)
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

        # header lines (modules v2): alias => full.name#pin @E
        hmods = {}                           # alias -> (Header, Module)
        for h in parser.headers:
            if h.alias in self.reserved or h.alias in self.prelude:
                self.err(h.pos, f"alias '{h.alias}' is the name of a built-in capability; choose another alias")
            if h.alias in visible or h.alias in aliases:
                self.err(h.pos, f"alias '{h.alias}' is also imported from {origin[h.alias]}")
            target = self.resolve(h.name, h.pos)
            treal = os.path.realpath(target)
            if treal in chain or treal == real:
                cyc = ' -> '.join(os.path.basename(c) for c in chain + (real or '<program>', treal))
                self.err(h.pos, f"modules use each other in a cycle ({cyc}); a module may only use modules below it")
            with open(target, encoding='utf-8') as f: tsrc = f.read()
            m = self.load(tsrc, target, False, chain + ((real or '<program>'),), fullname=h.name)
            hmods[h.alias] = (h, m)
            dep_ids[h.first] = m.ident
            for k in range(h.first + 1, h.last + 1): skip.add(k)

        # local definitions and type aliases
        display = fullname or self.display_name(path, root)
        local_names = {}
        for d in defs:
            if d.name in self.reserved: self.err(d.pos, f"'{d.name}' is a built-in capability")
            if d.name in local_names: self.err(d.pos, f"'{d.name}' defined twice")
            if d.name in visible: self.err(d.pos, f"'{d.name}' is both defined here and imported from {origin[d.name]}")
            if d.name in hmods: self.err(d.pos, f"'{d.name}' is both defined here and a header alias (for {hmods[d.name][0].name}); choose another name")
            local_names[d.name] = d.name if root else f"{display}.{d.name}"
        for n in types:
            if n in aliases: self.err(base, f"type '{n}' is both defined here and imported from {origin[n]}")
        for n in parser.exports:
            if n not in local_names and n not in types: self.err(base, f"'{n}' is exported but not defined")
        aliases.update(types)
        qualified = self.check_header(parser, hmods, defs, types, local_names, visible)
        for q, (kind, target) in qualified.items():
            if kind == 'type': aliases[q] = target
        expanded = {n: self.expand(t, aliases, base, ()) for n, t in aliases.items()}

        # rewrite references and expand types
        rewrite = {n: i for n, i in local_names.items() if n != i}
        rewrite.update(visible)
        rewrite.update({q: t for q, (kind, t) in qualified.items() if kind == 'def'})
        for d in defs:
            bound = self.binders(d)
            for n in sorted(bound & set(rewrite)):
                self.err(d.pos, f"in '{d.name}': local name '{n}' hides the definition '{n}'; choose another name")
            for n in sorted(bound & set(hmods)):
                self.err(d.pos, f"in '{d.name}': local name '{n}' hides the header alias '{n}' (for {hmods[n][0].name}); choose another name")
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

        ident = self.identity(parser.t, dep_ids, skip)
        if not root and ident in self.by_ident:          # same content, same dependencies: the same module
            m = self.by_ident[ident]
            self.by_path[real] = m
            return m
        m = Module(path, display, ident)
        m.source = source
        m.artifacts = artifacts
        m.defs = defs
        m.exports = {d.source_name: d.name for d in defs if d.export}
        m.type_exports = {n: expanded[n] for n in types if n in parser.exports}
        m.private_types = {n for n in types if n not in parser.exports}
        m.aliases = expanded
        m.visible = {l: (i, origin[l]) for l, i in visible.items()}   # imported name -> (internal name, use path)
        m.uses = [(p, dep_ids[t]) for p, _, _, _, t in parser.uses] + [(h.name, hm.ident) for h, hm in hmods.values()]
        m.headers = [(h.alias, h.name, hm) for h, hm in hmods.values()]
        for a, (h, hm) in hmods.items():                                  # qualified names, for --at context
            for n, i in hm.exports.items(): m.visible[f"{a}.{n}"] = (i, h.name)
        m.fullname = fullname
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

    def verify_artifact(self, module_path, relative, digest, pos, snapshot=False):
        """Check a declared file. For a linker, return exactly the bytes hashed,
        not a path that would need to be reopened after verification."""
        parts = relative.split('/')
        if not module_path or not all(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', part) for part in parts):
            self.err(pos, "artifact path must be a portable module-relative file path")
        here = os.path.dirname(os.path.realpath(module_path))
        target = os.path.join(here, *parts)
        cursor = here
        for part in parts:
            cursor = os.path.join(cursor, part)
            if os.path.islink(cursor):
                self.err(pos, f"artifact symlinks are not allowed: {relative}")
        try:
            if not stat.S_ISREG(os.stat(target).st_mode):
                self.err(pos, f"artifact is not a regular file: {relative}")
            with open(target, 'rb') as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    self.err(pos, f"artifact is not a regular file: {relative}")
                data = f.read() if snapshot else None
                actual = hashlib.sha256(data).hexdigest() if snapshot else self.artifact_digest(f)
        except OSError as e:
            self.err(pos, f"cannot read artifact {relative}: {e.strerror}")
        if actual != digest:
            self.err(pos, f"artifact digest mismatch: {relative} (expected {digest}, got {actual})")
        return data

    def artifact_bytes(self, module, relative):
        """Build-time handoff to a native linker; only admitted module objects
        and their declared artifacts may be requested. No runtime loading."""
        if not any(module is m for m in self.modules):
            raise CompileError("artifact request for an unresolved module")
        if relative not in module.artifacts:
            self.err(module.source.base, f"undeclared artifact: {relative}")
        return self.verify_artifact(module.path, relative, module.artifacts[relative],
                                    module.source.base, snapshot=True)

    def native_symbol(self, module, relative, target, name):
        """Resolve a function from the verified artifact snapshot, at build time."""
        from axc_native_objects import resolve_function
        return resolve_function(self.artifact_bytes(module, relative), target, name)

    def native_text(self, module, relative, target, name):
        """Realize the restricted same-section native link profile."""
        from axc_native_objects import link_text
        return link_text(self.native_symbol(module, relative, target, name))

    @staticmethod
    def artifact_digest(stream):
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
        return h.hexdigest()

    # ------------------------------------------------------------ identity
    @staticmethod
    def identity(tokens, dep_ids, skip=()):
        h = hashlib.sha256(IDENTITY_VERSION.encode())
        for i, (kind, value, _) in enumerate(tokens):
            if i in skip: continue
            if i in dep_ids: kind, value = 'module', dep_ids[i]
            h.update(b'\x00' + kind.encode() + b'\x01' + value.encode('utf-8'))
        return h.hexdigest()

    # ------------------------------------------------------------ header checks
    def check_header(self, parser, hmods, defs, types, local_names, visible):
        """Resolve every qualified name alias.member in the bodies and types; check that each header line is
        used, pinned to the module's identity and lists exactly the effects of the exports used. Returns
        {qualified name: ('def', internal name) | ('type', type node)}. Pin and effect problems are reported
        together, with the complete corrected header to copy."""
        refs = []                                  # (qualified name, pos, is_type)
        plain_calls = []                           # (name, pos) of unqualified calls, to catch a missing alias
        def walk(n):
            if isinstance(n, Node):
                if n.kind == 'call':
                    if '.' in n.fn: refs.append((n.fn, n.pos, False))
                    else: plain_calls.append((n.fn, n.pos))
                elif n.kind == 'name' and '.' in n.name: refs.append((n.name, n.pos, False))
                for v in n.f.values(): walk(v)
            elif isinstance(n, (list, tuple)):
                if len(n) == 3 and n[0] == 'NameT' and isinstance(n[1], str):
                    if '.' in n[1]: refs.append((n[1], n[2], True))
                    return
                for v in n: walk(v)
        for d in defs:
            walk(d.params); walk(d.ann); walk(d.body)
        for t in types.values(): walk(t)
        out, used = {}, {a: set() for a in hmods}
        for q, pos, is_type in refs:
            a, _, member = q.partition('.')
            h, m = hmods[a]
            if member in m.exports and not is_type:
                out[q] = ('def', m.exports[member]); used[a].add(member)
            elif member in m.type_exports and is_type:
                out[q] = ('type', m.type_exports[member]); used[a].add(member)
            elif member in m.exports or member in m.type_exports:
                what = 'a type' if member in m.type_exports else 'a definition, not a type'
                self.err(pos, f"{h.name}.{member} is {what}")
            else:
                private = any(dd.source_name == member for dd in m.defs) or member in m.private_types
                if private: self.err(pos, f"'{member}' is private to {h.name}; only exported names can be used from another module")
                names = sorted(set(m.exports) | set(m.type_exports))
                self.err(pos, f"{h.name} has no export '{member}'.{did_you_mean(member, names)} "
                              f"Its exports: {', '.join(names) or 'none'}")
        # an unqualified call of a name that only a header module exports: the alias was left out
        local = set(local_names) | set(visible) | self.reserved | self.prelude
        for n, pos in plain_calls:
            if n in local: continue
            owners = [f"{a}.{n}" for a, (h, m) in hmods.items() if n in m.exports]
            if owners:
                self.err(pos, f"'{n}' is not defined in this file; it is exported by a header module, so write {' or '.join(owners)}")
        # pins, effects, unused lines
        problems, lines = [], []
        for a, (h, m) in hmods.items():
            line_no = where(parser.src, h.pos - parser.base).split(':')[0]
            if not used[a]:
                problems.append(f"{line_no}: '{a} => {h.name}' is not used; remove the line")
                continue
            pin = h.pin
            if pin is None:
                problems.append(f"{line_no}: {h.name} has no pin (a pin is required)"); pin = m.ident[:PIN_SHOWN]
            elif not m.ident.startswith(pin):
                problems.append(f"{line_no}: {h.name} is not the module that was pinned: the pin is #{h.pin}, its identity "
                                f"is now #{m.ident[:PIN_SHOWN]}… (check what changed in {h.name} before updating the pin)")
                pin = m.ident[:PIN_SHOWN]
            need = set()
            for member in used[a]:
                if member in m.exports:
                    dd = next(x for x in m.defs if x.source_name == member)
                    need |= set(dd.f.get('effects') or ())
            have = set(h.effects)
            if have != need:
                miss, extra = sorted(need - have, key=effect_key), sorted(have - need, key=effect_key)
                why = []
                if miss: why.append(f"the exports used have {' '.join(miss)}")
                if extra: why.append(f"no export used has {' '.join(extra)}")
                problems.append(f"{line_no}: the effects of {h.name} must be exactly those of the exports this file uses: {'; '.join(why)}")
            lines.append(header_line(a, h.name, pin, need))
        if problems:
            self.err(parser.headers[0].pos, "the header does not match the modules it names:\n  " + '\n  '.join(problems)
                     + "\nReplace the header with:\n" + '\n'.join(lines))
        return out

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
