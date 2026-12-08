"""Static HTML realization of the checked AXIOM UI tree. Compile-time only."""
from html import escape
from fractions import Fraction
from common import UIError

def px(value):
    # Web logical pixels use one UI unit; no target hardware pixel assumption.
    return f"{float(Fraction(value)):.8g}px"

def color(value):
    return "transparent" if value == "none" else "#%02x%02x%02x" % value

def render(app):
    """Requires check.compile_app success. Reject behavior not realized by this target."""
    if app.state or app.reduced:
        raise UIError("HTML static target does not support state or motion", app.path, 1)
    rules = []
    def node(n, mode):
        if n.kind == "with" and n.mode[0] == "static":
            return node(n.children[0], n.mode[1])
        if n.kind == "fit":
            parts = []
            prior = []
            for index, (cls, child) in enumerate(n.cases):
                ident = f"fit-{n.id}-{index}"
                parts.append(f'<div id="{ident}" class="fit-case">' + node(child, mode) + '</div>')
                if cls == "_":
                    rules.append(f"#{ident}{{display:block}}")
                else:
                    lo, hi = app.theme.tokens["width"][cls][app.theme.modes[0]][1:]
                    if lo.denominator != 1 or (hi is not None and hi.denominator != 1):
                        raise n.line.err("HTML fit requires whole-unit width boundaries")
                    query = f"(width >= {px(lo)})"
                    if hi is not None:
                        query += f" and (width < {px(hi + 1)})"
                    rules.append(f"@media {query}{{#{ident}{{display:block}}}}")
                for previous in prior:
                    rules.append(f"@media {previous}{{#{ident}{{display:none}}}}")
                if cls != "_":
                    prior.append(query)
            return "".join(parts)
        if n.kind not in ("column", "grid", "Text"):
            raise n.line.err(f"HTML static target does not support {n.kind}")
        allowed = {
            "column": {"gap", "inset", "overflow"},
            "grid": {"gap", "inset", "cols"},
            "Text": {"overflow"},
        }[n.kind]
        if set(n.props) - allowed:
            raise n.line.err("HTML static target does not support these layout properties")
        overflow = n.props.get("overflow")
        if overflow not in {"column": (None, "scroll"), "grid": (None,),
                            "Text": (None, "wrap")}[n.kind]:
            raise n.line.err("HTML static target does not support this overflow rule")
        e = app.elems[n.id]
        css = []
        if e.sname:
            if any(not isinstance(v, str) for v in e.args.values()):
                raise n.line.err("HTML static target requires static style axes")
            f = app.theme.resolve(e.sname, e.combos[0], "rest", mode)
            css += ["background:" + color(f["fill"]), "color:" + color(f["ink"]),
                    "font-size:" + px(f["text"]),
                    "border-radius:" + ("9999px" if f["corner"] == "round" else px(f["corner"]))]
        if n.kind in ("column", "grid"):
            css += ["gap:" + px(n.props.get("gap", 0)),
                    "padding:" + px(n.props.get("inset", 0))]
            if n.kind == "grid":
                css += ["display:grid", f'grid-template-columns:repeat({n.props.get("cols", 1)},minmax(0,1fr))',
                        "align-items:start"]
            else:
                css += ["display:flex", "flex-direction:column"]
            if overflow == "scroll":
                css.append("overflow:auto")
            content = "".join(node(c, mode) for c in n.children)
            tag = "div"
        else:
            if any(not isinstance(p, str) for p in n.text):
                raise n.line.err("HTML static target requires literal text")
            css += ["margin:0", "min-width:0", "white-space:" + ("pre-wrap" if overflow == "wrap" else "pre")]
            content = escape("".join(n.text))
            tag = "p"
        return '<' + tag + ' style="' + escape(";".join(css), quote=True) + '">' + content + '</' + tag + '>'
    body = node(app.root, app.theme.modes[0])
    return ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>' + escape(app.name) + '</title>'
            '<style>*{box-sizing:border-box}body{margin:0;font-family:system-ui,sans-serif}'
            'main{max-width:100%;margin:auto}p{line-height:1.3}.fit-case{display:none}' + ''.join(rules) + '</style></head>'
            '<body><main>' + body + '</main></body></html>\n')
