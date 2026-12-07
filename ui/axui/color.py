"""Colors: OKLCH and hex in, exact sRGB out, WCAG contrast, and the theme's color functions.

OKLCH is a color space where equal steps look equal (Björn Ottosson's Oklab, in polar form).
Derived colors (shade, fade, mix) are computed in Oklab, then converted to 8-bit sRGB once.
"""
import math

def _lin(c): return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
def _gam(c): return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055

def oklab_to_rgb(L, a, b):
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    r = +4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    bl = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return tuple(max(0, min(255, round(_gam(max(0.0, min(1.0, v))) * 255))) for v in (r, g, bl))

def rgb_to_oklab(rgb):
    r, g, b = (_lin(v / 255) for v in rgb)
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = (math.copysign(abs(v) ** (1 / 3), v) for v in (l, m, s))
    return (0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_)

def oklch(L, C, h):
    return oklab_to_rgb(L, C * math.cos(math.radians(h)), C * math.sin(math.radians(h)))

def hex_rgb(s):
    s = s.lstrip('#')
    if len(s) == 3: s = ''.join(c * 2 for c in s)
    if len(s) != 6: raise ValueError('colors are opaque: write #rgb or #rrggbb')
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))

def luminance(rgb):
    r, g, b = (_lin(v / 255) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b

def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)

def shade(rgb, steps):
    """Lighter (+) or darker (-) by steps of 0.06 Oklab lightness, keeping hue and chroma."""
    L, a, b = rgb_to_oklab(rgb)
    return oklab_to_rgb(max(0.0, min(1.0, L + 0.06 * steps)), a, b)

def fade(rgb, over):
    """Disabled look: 40% of the way from the color to the background it sits on (in Oklab)."""
    return mix(rgb, over, 40)

def mix(x, y, pct):
    A, B = rgb_to_oklab(x), rgb_to_oklab(y)
    t = pct / 100
    return oklab_to_rgb(*(p + (q - p) * t for p, q in zip(A, B)))

def native(rgb):
    """The 32-bit value native_fill takes: opaque, red in the low byte (Android RGBA_8888)."""
    r, g, b = rgb
    return 0xFF000000 | (b << 16) | (g << 8) | r

def hexs(rgb): return '#%02x%02x%02x' % rgb
