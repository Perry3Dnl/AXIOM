"""Shared pieces of the AXIOM UI compiler: errors, the line tokenizer and name suggestions."""
import re, difflib

class UIError(Exception):
    """A compile error with its file and line. `fix` is the exact text to write, when there is one."""
    def __init__(self, msg, file='?', line=0, fix=None, kind='error', data=None):
        self.msg, self.file, self.line, self.fix, self.kind, self.data = msg, file, line, fix, kind, data or {}
        super().__init__(self.text())
    def text(self):
        s = f"{self.file}:{self.line}: {self.msg}"
        if self.fix: s += f"\n  fix: {self.fix}"
        return s
    def json(self):
        d = {'file': self.file, 'line': self.line, 'kind': self.kind, 'message': self.msg}
        if self.fix: d['fix'] = self.fix
        d.update(self.data)
        return d

def did_you_mean(word, options):
    c = difflib.get_close_matches(word, sorted(set(options)), n=3, cutoff=0.55)
    return f" Did you mean: {', '.join(c)}?" if c else f" Known: {', '.join(sorted(set(options))[:12])}."

TOKEN = re.compile(r'''
   (?P<str>"(?:[^"\\]|\\.)*")
 | (?P<pin>\#[0-9a-f]{12,64}\b)
 | (?P<hex>\#[0-9a-fA-F]{3,8}\b)
 | (?P<num>-?\d+(?:\.\d+)?(?:u|t|ms|px|fr)?(?![A-Za-z0-9_]))
 | (?P<op>->|=>|\.\.|//|==|!=|<=|>=|[?|:,().=+\-*%<>;\[\]])
 | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
''', re.X)

class Line:
    """One logical source line: indentation (in spaces), tokens [(kind, text)], file and line number."""
    def __init__(self, indent, toks, file, no, raw):
        self.indent, self.toks, self.file, self.no, self.raw = indent, toks, file, no, raw
    def err(self, msg, **kw): return UIError(msg, self.file, self.no, **kw)

def tokenize(text, file):
    lines = []
    for no, raw in enumerate(text.split('\n'), 1):
        # A comment is '#' followed by a space (or alone at the end). '#abc' colors and 'name#pin' stay.
        body = raw
        for m in re.finditer(r'(^|\s)#(\s|$)', raw):
            if raw[:m.start()].count('"') % 2 == 0: body = raw[:m.start()]; break
        if not body.strip(): continue
        if '\t' in body[:len(body) - len(body.lstrip())]:
            raise UIError('indent with spaces, not tabs', file, no)
        indent = len(body) - len(body.lstrip(' '))
        toks, pos, s = [], 0, body.strip()
        while pos < len(s):
            if s[pos] == ' ': pos += 1; continue
            m = TOKEN.match(s, pos)
            if not m: raise UIError(f"unexpected text {s[pos:pos+12]!r}", file, no)
            toks.append((m.lastgroup, m.group()))
            pos = m.end()
        lines.append(Line(indent, toks, file, no, raw))
    return lines

def blocks(lines, start, indent):
    """Indices of the lines directly under lines[start] (more indented), and the index after the block."""
    i, kids = start + 1, []
    child = None
    while i < len(lines) and lines[i].indent > indent:
        if child is None: child = lines[i].indent
        if lines[i].indent == child: kids.append(i)
        elif lines[i].indent < child:
            raise lines[i].err('inconsistent indentation')
        i += 1
    return kids, i

class Cursor:
    """Reads tokens of one line left to right."""
    def __init__(self, line, toks=None):
        self.line, self.t, self.i = line, toks if toks is not None else line.toks, 0
    def peek(self, k=0):
        return self.t[self.i + k] if self.i + k < len(self.t) else (None, None)
    def done(self): return self.i >= len(self.t)
    def next(self):
        if self.done(): raise self.line.err('line ends too early')
        tok = self.t[self.i]; self.i += 1; return tok
    def text(self, *want):
        k, v = self.next()
        if want and v not in want: raise self.line.err(f"expected {' or '.join(want)}, found {v!r}")
        return v
    def name(self, what='a name'):
        k, v = self.next()
        if k != 'name': raise self.line.err(f"expected {what}, found {v!r}")
        return v
    def accept(self, v):
        if self.peek()[1] == v: self.i += 1; return True
        return False
    def end(self):
        if not self.done(): raise self.line.err(f"unexpected {self.peek()[1]!r}")
