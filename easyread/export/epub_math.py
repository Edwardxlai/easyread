"""Render self-contained equation images for readers without JS or math fonts."""
from __future__ import annotations

import re
import threading
import xml.etree.ElementTree as ET

import ziamath

# Path outlines also work on readers without SVG 2 glyph references.
ziamath.config.svg2 = False
_SIZE = 24
_LOCK = threading.Lock()  # the renderer shares font and glyph state across exports


def render_equation(tex: str, display: bool) -> tuple[bytes, str] | None:
    """Return SVG bytes and font-relative sizing, or keep the original TeX."""
    if not tex or len(tex) > 8192 or re.search(r"\\(?:def|gdef|newcommand|renewcommand|href|url)\b", tex):
        return None
    try:
        with _LOCK:
            equation = ziamath.Math.fromlatex(tex, size=_SIZE, inline=not display)
            if re.search(r"\\[a-zA-Z]+", "".join(equation.mathml.itertext())):
                return None  # unknown commands would be typeset literally
            svg = equation.svgxml()
            width = float(svg.attrib["width"]) / _SIZE
            shift = (equation.getyofst() - equation.margin) / _SIZE
        if not len(svg) or any("url(" in v.lower() for el in svg.iter() for v in el.attrib.values()):
            return None
        style = f"width:{width:.3f}em"
        if not display:
            style += f";vertical-align:{shift:.3f}em"
        return ET.tostring(svg, encoding="utf-8"), style
    except Exception:
        # One malformed or unsupported expression must not discard the book.
        return None
