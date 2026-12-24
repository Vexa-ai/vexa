"""The colours of the page: one declaration, checked for contrast in light and in dark."""
import re

from pkg.read import Refused, assigned_name, body_lines, literal

# The Shell's colour tokens, one declaration: `name = ("#light", "#dark")` (6 or 8 hex digits; an underscore in the name is a
# hyphen in CSS), and `contrast = [("fg", "bg", ratio), ...]`, the pairs the compiler checks in both themes.
HEX = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$")


def read_colors_class(classdef, word, package, where):
    if package.colors is not None:
        raise Refused("%s: one Colors per package" % where)
    tokens, contrast = {}, None
    for line in body_lines(classdef):
        key = assigned_name(line)
        value = literal(line.value, where)
        if key == "contrast":
            if not isinstance(value, list) or not all(isinstance(c, tuple) and len(c) == 3 and isinstance(c[0], str)
                                                      and isinstance(c[1], str) and isinstance(c[2], (int, float)) and c[2] >= 1
                                                      for c in value):
                raise Refused("%s: Colors %s: contrast is a list of (fg, bg, ratio)" % (where, classdef.name))
            contrast = [[c[0].replace("_", "-"), c[1].replace("_", "-"), c[2]] for c in value]
            continue
        name = key.replace("_", "-")
        if not (isinstance(value, tuple) and len(value) == 2 and all(isinstance(v, str) and HEX.match(v) for v in value)):
            raise Refused("%s: Colors %s: %s is (\"#light\", \"#dark\"), each 6 or 8 hex digits" % (where, classdef.name, name))
        tokens[name] = {"light": value[0].lower(), "dark": value[1].lower()}
    if not tokens:
        raise Refused("%s: Colors %s declares no token" % (where, classdef.name))
    for fg, bg, _ in contrast or []:
        for t in (fg, bg):
            if t not in tokens:
                raise Refused("%s: Colors %s: contrast names %s, which is not declared" % (where, classdef.name, t))
    package.colors = {"tokens": tokens, "contrast": contrast or []}


def _rgba(hexv):
    h = hexv.lstrip("#")
    return [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)] + [int(h[6:8], 16) / 255 if len(h) == 8 else 1.0]


def _over(top, under):
    a = top[3]
    return [top[i] * a + under[i] * (1 - a) for i in range(3)] + [1.0]


def _lum(c):
    v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c[:3]]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def contrast_ratio(fg, bg, page):
    """WCAG ratio of hex fg on hex bg; a translucent bg sits on the page colour, a translucent fg on the bg"""
    b = _over(_rgba(bg), _rgba(page))
    f = _over(_rgba(fg), b)
    x, y = _lum(f), _lum(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def check_colors(colors, where):
    """every declared contrast pair holds in both themes; the page colour is the token `bg`"""
    tokens = colors["tokens"]
    if "bg" not in tokens:
        raise Refused("%s: Colors needs bg, the page colour" % where)
    for theme in ("light", "dark"):
        for fg, bg, need in colors["contrast"]:
            got = contrast_ratio(tokens[fg][theme], tokens[bg][theme], tokens["bg"][theme])
            if got + 1e-9 < need:
                raise Refused("%s: Colors: %s on %s in %s is %.2f:1, needs %s:1" % (where, fg, bg, theme, got, need))


def colors_css(colors):
    """the generated custom-properties block (ui/colors.css): light on :root, dark on :root.shell-dark"""
    t = colors["tokens"]
    light = "".join("  --%s: %s;\n" % (n, v["light"]) for n, v in t.items())
    dark = "".join("  --%s: %s;\n" % (n, v["dark"]) for n, v in t.items())
    return ("/* generated from the Shell's Colors declaration (package.py) by pkg/compiler.py: never edited by hand */\n"
            ":root {\n" + light + "  color-scheme: light;\n}\n:root.shell-dark {\n" + dark + "  color-scheme: dark;\n}\n")
