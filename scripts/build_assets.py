#!/usr/bin/env python3
"""Generate deterministic pastel header and stack SVGs with text converted to paths."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Dict, List, Tuple

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"

DEFAULT_FONT_CANDIDATES = [
    os.environ.get("FREDOKA_FONT_DIR", ""),
    str(REPO_ROOT.parent.parent / "pastel-work" / "fredoka" / "package" / "files"),
    str(REPO_ROOT / "node_modules" / "@fontsource" / "fredoka" / "files"),
]

ACCENTS = [
    "#FFC9DC",  # pink
    "#DCD2FA",  # lavender
    "#C9E8FA",  # sky
    "#CDF0DA",  # mint
    "#FFEAB0",  # butter
    "#F7A8C4",  # blush
]

THEMES = {
    "light": {
        "bg": "#FFF0F6",
        "main": "#4A3556",
        "secondary": "#76597F",
    },
    "dark": {
        "bg": "#2B2139",
        "main": "#FFE4F0",
        "secondary": "#D5C2E8",
    },
}

STACK_ROWS = [
    ["Rust", "Python", "FastAPI", "Flask", "SQLite"],
    ["scikit-learn", "pytest", "Docker", "Linux", "GitHub Actions"],
]

SPARKLE_PATH = "M 0 -1 C 0.16 -0.30 0.30 -0.16 1 0 C 0.30 0.16 0.16 0.30 0 1 C -0.16 0.30 -0.30 0.16 -1 0 C -0.30 -0.16 -0.16 -0.30 0 -1 Z"


def resolve_font_dir(explicit: str | None) -> Path:
    candidates = [explicit] if explicit else DEFAULT_FONT_CANDIDATES
    for raw in candidates:
        if not raw:
            continue
        path = Path(raw)
        if (path / "fredoka-latin-500-normal.woff2").is_file() and (
            path / "fredoka-latin-600-normal.woff2"
        ).is_file():
            return path
    raise FileNotFoundError(
        "Could not find fredoka-latin-500-normal.woff2 and "
        "fredoka-latin-600-normal.woff2. Pass --font-dir or set FREDOKA_FONT_DIR."
    )


def _extract_kern_pairs(font: TTFont) -> Dict[Tuple[str, str], int]:
    pairs: Dict[Tuple[str, str], int] = {}
    if "kern" in font:
        for table in font["kern"].kernTables:
            if getattr(table, "format", None) == 0:
                pairs.update(table.kernTable)
    if "GPOS" in font:
        gpos = font["GPOS"].table
        if gpos and gpos.LookupList:
            for lookup in gpos.LookupList.Lookup:
                for subtable in lookup.SubTable:
                    ext = getattr(subtable, "ExtSubTable", subtable)
                    if getattr(ext, "LookupType", None) != 2:
                        continue
                    if getattr(ext, "Format", None) == 1 and getattr(ext, "Coverage", None):
                        for first, pair_set in zip(ext.Coverage.glyphs, ext.PairSet):
                            for rec in pair_set.PairValueRecord:
                                v1 = rec.Value1
                                x_adv = getattr(v1, "XAdvance", 0) if v1 else 0
                                if x_adv:
                                    pairs[(first, rec.SecondGlyph)] = pairs.get(
                                        (first, rec.SecondGlyph), 0
                                    ) + int(x_adv)
                    elif getattr(ext, "Format", None) == 2 and getattr(ext, "Coverage", None):
                        class1_def = ext.ClassDef1.classDefs
                        class2_def = ext.ClassDef2.classDefs
                        class2_by_idx: Dict[int, List[str]] = {}
                        for glyph_name, cls in class2_def.items():
                            class2_by_idx.setdefault(cls, []).append(glyph_name)
                        for first in ext.Coverage.glyphs:
                            c1 = class1_def.get(first, 0)
                            if c1 >= len(ext.Class1Record):
                                continue
                            rec1 = ext.Class1Record[c1]
                            for c2, rec2 in enumerate(rec1.Class2Record):
                                v1 = rec2.Value1
                                x_adv = getattr(v1, "XAdvance", 0) if v1 else 0
                                if not x_adv:
                                    continue
                                for second in class2_by_idx.get(c2, []):
                                    pairs[(first, second)] = pairs.get((first, second), 0) + int(
                                        x_adv
                                    )
    return pairs


class FontOutlineRenderer:
    """Renders text strings as deterministic SVG path elements via fontTools."""

    def __init__(self, font_path: Path) -> None:
        self.font = TTFont(str(font_path))
        self.upm = float(self.font["head"].unitsPerEm)
        self.cmap = self.font.getBestCmap()
        self.glyph_set = self.font.getGlyphSet()
        self.hmtx = self.font["hmtx"].metrics
        self.kern = _extract_kern_pairs(self.font)
        if "OS/2" in self.font and getattr(self.font["OS/2"], "sCapHeight", 0):
            self.cap_height = float(self.font["OS/2"].sCapHeight)
        else:
            self.cap_height = float(self.font["head"].yMax) * 0.72

    def _glyphs_for_text(self, text: str) -> List[str]:
        names: List[str] = []
        for ch in text:
            code = ord(ch)
            if code not in self.cmap:
                raise ValueError(f"Character {ch!r} (U+{code:04X}) missing from font cmap")
            names.append(self.cmap[code])
        return names

    def measure(self, text: str, font_size: float) -> float:
        glyphs = self._glyphs_for_text(text)
        scale = font_size / self.upm
        total = 0.0
        for idx, gname in enumerate(glyphs):
            advance, _ = self.hmtx[gname]
            total += advance
            if idx + 1 < len(glyphs):
                total += self.kern.get((gname, glyphs[idx + 1]), 0)
        return total * scale

    def cap_px(self, font_size: float) -> float:
        return self.cap_height * (font_size / self.upm)

    def path_elements(
        self, text: str, x: float, baseline_y: float, font_size: float, fill: str
    ) -> str:
        glyphs = self._glyphs_for_text(text)
        scale = font_size / self.upm
        pen_x = 0.0
        parts: List[str] = []
        for idx, gname in enumerate(glyphs):
            svg_pen = SVGPathPen(self.glyph_set)
            self.glyph_set[gname].draw(svg_pen)
            cmds = svg_pen.getCommands()
            if cmds:
                parts.append(
                    f'<path d="{cmds}" transform="translate({pen_x:.2f},0)"/>'
                )
            advance, _ = self.hmtx[gname]
            pen_x += advance
            if idx + 1 < len(glyphs):
                pen_x += self.kern.get((gname, glyphs[idx + 1]), 0)
        inner = "".join(parts)
        return (
            f'<g fill="{fill}" '
            f'transform="translate({x:.2f},{baseline_y:.2f}) scale({scale:.6f},{-scale:.6f})">'
            f"{inner}</g>"
        )


def _sparkle(cx: float, cy: float, radius: float, fill: str) -> str:
    return (
        f'<path d="{SPARKLE_PATH}" fill="{fill}" '
        f'transform="translate({cx:.1f},{cy:.1f}) scale({radius:.1f})"/>'
    )


def _cloud_mascot(cx: float = 114.0, cy: float = 118.0) -> str:
    """Original minimal lavender cloud with dot eyes, smile, and pink cheeks."""
    face_ink = "#4A3556"
    cloud_fill = "#DCD2FA"
    cheek_fill = "#F7A8C4"
    return "\n  ".join(
        [
            "<!-- Original lavender cloud -->",
            '<g id="cloud" class="cloud-float">',
            f'  <rect x="{cx - 64:.1f}" y="{cy - 4:.1f}" width="128" height="44" rx="22" fill="{cloud_fill}"/>',
            f'  <circle cx="{cx - 39:.1f}" cy="{cy - 1:.1f}" r="26" fill="{cloud_fill}"/>',
            f'  <circle cx="{cx - 11:.1f}" cy="{cy - 24:.1f}" r="30" fill="{cloud_fill}"/>',
            f'  <circle cx="{cx + 22:.1f}" cy="{cy - 15:.1f}" r="25" fill="{cloud_fill}"/>',
            f'  <circle cx="{cx + 42:.1f}" cy="{cy + 4:.1f}" r="23" fill="{cloud_fill}"/>',
            f'  <g transform="translate({cx - 21:.1f},{cy + 4:.1f})"><circle class="cloud-eye" cx="0" cy="0" r="5.6" fill="{face_ink}"/></g>',
            f'  <g transform="translate({cx + 21:.1f},{cy + 4:.1f})"><circle class="cloud-eye" cx="0" cy="0" r="5.6" fill="{face_ink}"/></g>',
            f'  <ellipse cx="{cx - 37:.1f}" cy="{cy + 15:.1f}" rx="8.5" ry="4.8" fill="{cheek_fill}"/>',
            f'  <ellipse cx="{cx + 37:.1f}" cy="{cy + 15:.1f}" rx="8.5" ry="4.8" fill="{cheek_fill}"/>',
            f'  <path d="M {cx - 9.5:.1f} {cy + 14.5:.1f} Q {cx:.1f} {cy + 24.5:.1f} {cx + 9.5:.1f} {cy + 14.5:.1f}" '
            f'fill="none" stroke="{face_ink}" stroke-width="3.6" stroke-linecap="round"/>',
            "</g>",
        ]
    )


def build_header_svg(
    theme_name: str,
    font_500: FontOutlineRenderer,
    font_600: FontOutlineRenderer,
) -> str:
    tokens = THEMES[theme_name]
    title_text = "SeeThisDiva"
    subtitle = "Data Science and AI/ML"

    text_x = 222.0
    max_text_right = 608.0
    title_size = 62.0
    while font_600.measure(title_text, title_size) + text_x > max_text_right:
        title_size -= 1.0

    sub_size = 25.0
    while font_500.measure(subtitle, sub_size) + text_x > max_text_right:
        sub_size -= 0.5

    title_w = font_600.measure(title_text, title_size)
    sub_w = font_500.measure(subtitle, sub_size)
    assert text_x + title_w <= 616.0, f"Title overflow: {text_x + title_w}"
    assert text_x + sub_w <= 616.0, f"Subtitle overflow: {text_x + sub_w}"

    title_baseline = 116.0
    sub_baseline = 154.0

    title_el = font_600.path_elements(title_text, text_x, title_baseline, title_size, tokens["main"])
    sub_el = font_500.path_elements(subtitle, text_x, sub_baseline, sub_size, tokens["secondary"])

    sparkles = "\n  ".join(
        [
            _sparkle(60.0, 56.0, 9.5, "#F7A8C4"),
            _sparkle(194.0, 54.0, 7.0, "#FFEAB0"),
            _sparkle(56.0, 174.0, 6.0, "#CDF0DA"),
            _sparkle(182.0, 178.0, 8.0, "#C9E8FA"),
            _sparkle(596.0, 44.0, 8.5, "#FFC9DC"),
        ]
    )

    header_style = (
        "  <style><![CDATA[\n"
        "    .cloud-float {\n"
        "      animation: cloudFloat 4.2s ease-in-out infinite;\n"
        "    }\n"
        "    .cloud-eye {\n"
        "      transform-origin: 0 0;\n"
        "      animation: cloudBlink 4.6s ease-in-out infinite;\n"
        "    }\n"
        "    @keyframes cloudFloat {\n"
        "      0%, 100% { transform: translateY(0px); }\n"
        "      50% { transform: translateY(-4.5px); }\n"
        "    }\n"
        "    @keyframes cloudBlink {\n"
        "      0%, 90%, 100% { transform: scaleY(1); }\n"
        "      94% { transform: scaleY(0.12); }\n"
        "      98% { transform: scaleY(1); }\n"
        "    }\n"
        "    @media (prefers-reduced-motion: reduce) {\n"
        "      .cloud-float, .cloud-eye { animation: none !important; }\n"
        "    }\n"
        "  ]]></style>\n"
    )

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 220" width="100%" '
        'role="img" aria-label="SeeThisDiva, Data Science and AI/ML">\n'
        f"{header_style}"
        f'  <rect x="0" y="0" width="640" height="220" rx="32" fill="{tokens["bg"]}"/>\n'
        f"  {sparkles}\n"
        f"  {_cloud_mascot(114.0, 118.0)}\n"
        f"  {title_el}\n"
        f"  {sub_el}\n"
        "</svg>\n"
    )


def _peeking_cloud(cx: float = 320.0, cy: float = 28.0, scale: float = 0.44) -> str:
    """Matching lavender cloud peeking up over the bottom edge, blinking every 6s."""
    face_ink = "#4A3556"
    cloud_fill = "#DCD2FA"
    cheek_fill = "#F7A8C4"
    return "\n  ".join(
        [
            "<!-- Peeking lavender cloud -->",
            '<g clip-path="url(#peek-clip)">',
            f'  <g transform="translate({cx:.1f},{cy:.1f}) scale({scale:.3f})">',
            f'    <rect x="-64" y="-4" width="128" height="44" rx="22" fill="{cloud_fill}"/>',
            f'    <circle cx="-39" cy="-1" r="26" fill="{cloud_fill}"/>',
            f'    <circle cx="-11" cy="-24" r="30" fill="{cloud_fill}"/>',
            f'    <circle cx="22" cy="-15" r="25" fill="{cloud_fill}"/>',
            f'    <circle cx="42" cy="4" r="23" fill="{cloud_fill}"/>',
            f'    <g transform="translate(-21,4)"><circle class="peek-eye" cx="0" cy="0" r="5.6" fill="{face_ink}"/></g>',
            f'    <g transform="translate(21,4)"><circle class="peek-eye" cx="0" cy="0" r="5.6" fill="{face_ink}"/></g>',
            f'    <ellipse cx="-37" cy="15" rx="8.5" ry="4.8" fill="{cheek_fill}"/>',
            f'    <ellipse cx="37" cy="15" rx="8.5" ry="4.8" fill="{cheek_fill}"/>',
            f'    <path d="M -9.5 14.5 Q 0 24.5 9.5 14.5" fill="none" stroke="{face_ink}" stroke-width="3.6" stroke-linecap="round"/>',
            "  </g>",
            "</g>",
        ]
    )


def _sleepy_cloud(cx: float = 668.0, cy: float = 54.0, scale: float = 0.42) -> str:
    """Static sleepy lavender cloud with closed eyes resting on the ribbon."""
    face_ink = "#4A3556"
    cloud_fill = "#DCD2FA"
    cheek_fill = "#F7A8C4"
    return "\n  ".join(
        [
            "<!-- Static sleepy lavender cloud -->",
            f'<g id="sleepy-cloud" transform="translate({cx:.1f},{cy:.1f}) scale({scale:.3f})">',
            f'  <rect x="-64" y="-4" width="128" height="44" rx="22" fill="{cloud_fill}"/>',
            f'  <circle cx="-39" cy="-1" r="26" fill="{cloud_fill}"/>',
            f'  <circle cx="-11" cy="-24" r="30" fill="{cloud_fill}"/>',
            f'  <circle cx="22" cy="-15" r="25" fill="{cloud_fill}"/>',
            f'  <circle cx="42" cy="4" r="23" fill="{cloud_fill}"/>',
            f'  <path d="M -28 2 Q -21 9 -14 2" fill="none" stroke="{face_ink}" stroke-width="4.2" stroke-linecap="round"/>',
            f'  <path d="M 14 2 Q 21 9 28 2" fill="none" stroke="{face_ink}" stroke-width="4.2" stroke-linecap="round"/>',
            f'  <ellipse cx="-37" cy="15" rx="8.5" ry="4.8" fill="{cheek_fill}"/>',
            f'  <ellipse cx="37" cy="15" rx="8.5" ry="4.8" fill="{cheek_fill}"/>',
            f'  <path d="M -7 16 Q 0 21 7 16" fill="none" stroke="{face_ink}" stroke-width="3.6" stroke-linecap="round"/>',
            "</g>",
        ]
    )


def build_sparkle_divider_svg(theme_name: str) -> str:
    """Transparent 640x40 divider with 4 twinkling sparkles and a peeking blinking cloud."""
    if theme_name == "light":
        colors = ["#F7A8C4", "#C9E8FA", "#FFEAB0", "#DCD2FA"]
        min_opacity = "0.35"
    else:
        colors = ["#FFC9DC", "#C9E8FA", "#FFEAB0", "#CDF0DA"]
        min_opacity = "0.25"

    # (cx, cy, radius, duration_s, delay_s)
    specs = [
        (186.0, 21.0, 5.0, 3.6, 0.0),
        (246.0, 14.0, 6.2, 3.2, 1.1),
        (394.0, 22.0, 5.6, 4.1, 0.5),
        (454.0, 15.0, 4.6, 3.8, 1.9),
    ]

    rules = ["    .sp { transform-origin: 0 0; }"]
    nodes: List[str] = []
    for idx, ((cx, cy, radius, dur, delay), fill) in enumerate(zip(specs, colors), start=1):
        rules.append(
            f"    .sp-{idx} {{ animation: twinkle {dur:.1f}s ease-in-out {delay:.1f}s infinite; }}"
        )
        nodes.append(
            f'  <g transform="translate({cx:.1f},{cy:.1f}) scale({radius:.1f})">'
            f'<path class="sp sp-{idx}" d="{SPARKLE_PATH}" fill="{fill}"/></g>'
        )

    style_block = (
        "  <style><![CDATA[\n"
        + "\n".join(rules)
        + "\n    .peek-eye {\n"
        + "      transform-origin: 0 0;\n"
        + "      animation: peekBlink 6s ease-in-out infinite;\n"
        + "    }\n"
        + "    @keyframes twinkle {\n"
        + f"      0%, 100% {{ opacity: {min_opacity}; transform: scale(0.72); }}\n"
        + "      50% { opacity: 1; transform: scale(1.14); }\n"
        + "    }\n"
        + "    @keyframes peekBlink {\n"
        + "      0%, 92%, 100% { transform: scaleY(1); }\n"
        + "      95% { transform: scaleY(0.12); }\n"
        + "      98% { transform: scaleY(1); }\n"
        + "    }\n"
        + "    @media (prefers-reduced-motion: reduce) {\n"
        + "      .sp, .peek-eye { animation: none !important; }\n"
        + "    }\n"
        + "  ]]></style>\n"
    )

    defs_block = (
        "  <defs>\n"
        '    <clipPath id="peek-clip"><rect x="0" y="0" width="640" height="40"/></clipPath>\n'
        "  </defs>\n"
    )

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 40" width="100%" '
        'aria-hidden="true">\n'
        f"{defs_block}"
        f"{style_block}"
        + "\n".join(nodes)
        + f"\n  {_peeking_cloud(320.0, 28.0, 0.44)}\n"
        "</svg>\n"
    )


def build_ribbon_svg(theme_name: str, font_600: FontOutlineRenderer) -> str:
    """840x96 pastel wave ribbon with static sparkles/pearls, static sleepy cloud, and drifting z paths."""
    if theme_name == "light":
        w1_mid = "#76597F"
        w1_op, w2_op, w3_op = "0.48", "0.46", "0.42"
        w1_sw, w2_sw, w3_sw = "0.7", "0.88", "0.92"
        pearl_colors = ["#F7A8C4", "#DCD2FA", "#FFEAB0", "#C9E8FA", "#FFC9DC", "#CDF0DA"]
        star_colors = ["#F7A8C4", "#76597F", "#FFEAB0", "#C9E8FA", "#F7A8C4", "#DCD2FA", "#CDF0DA"]
        z_color = "#76597F"
    else:
        w1_mid = "#D5C2E8"
        w1_op, w2_op, w3_op = "0.24", "0.24", "0.20"
        w1_sw, w2_sw, w3_sw = "0.72", "0.86", "0.90"
        pearl_colors = ["#FFC9DC", "#DCD2FA", "#FFEAB0", "#C9E8FA", "#F7A8C4", "#CDF0DA"]
        star_colors = ["#F7A8C4", "#DCD2FA", "#FFEAB0", "#C9E8FA", "#FFC9DC", "#D5C2E8", "#CDF0DA"]
        z_color = "#D5C2E8"

    pearl_specs = [
        (122, 28, 2.6),
        (294, 48, 2.2),
        (446, 24, 2.8),
        (588, 44, 2.3),
        (774, 30, 2.5),
        (364, 64, 2.0),
    ]
    star_specs = [
        (86, 30, 0.85),
        (216, 18, 0.62),
        (342, 34, 0.95),
        (492, 54, 0.70),
        (618, 22, 0.82),
        (792, 52, 0.68),
        (174, 58, 0.55),
    ]

    pearls = "\n    ".join(
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{col}"/>'
        for (cx, cy, r), col in zip(pearl_specs, pearl_colors)
    )
    stars = "\n    ".join(
        f'<g transform="translate({cx}, {cy}) scale({sc})"><use href="#star" fill="{col}"/></g>'
        for (cx, cy, sc), col in zip(star_specs, star_colors)
    )

    z_specs = [
        (698.0, 48.0, 11.0, 0.0),
        (711.0, 35.0, 14.0, 1.6),
        (727.0, 21.0, 17.0, 3.2),
    ]
    z_elements = "\n  ".join(
        f'<g class="z-{idx}">{font_600.path_elements("z", zx, zy, zsize, z_color)}</g>'
        for idx, (zx, zy, zsize, _) in enumerate(z_specs, start=1)
    )

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 96" width="100%" aria-hidden="true">\n'
        "  <defs>\n"
        '    <linearGradient id="fade-h" x1="0" y1="0" x2="1" y2="0">\n'
        '      <stop offset="0%" stop-color="#000000"/>\n'
        '      <stop offset="8%" stop-color="#ffffff"/>\n'
        '      <stop offset="92%" stop-color="#ffffff"/>\n'
        '      <stop offset="100%" stop-color="#000000"/>\n'
        "    </linearGradient>\n"
        '    <mask id="edge-fade">\n'
        '      <rect x="0" y="0" width="840" height="96" fill="url(#fade-h)"/>\n'
        "    </mask>\n"
        '    <linearGradient id="w1-stroke" x1="0" y1="0" x2="1" y2="0">\n'
        '      <stop offset="0%" stop-color="#DCD2FA"/>\n'
        f'      <stop offset="50%" stop-color="{w1_mid}"/>\n'
        '      <stop offset="100%" stop-color="#DCD2FA"/>\n'
        "    </linearGradient>\n"
        '    <linearGradient id="w1-fill" x1="0" y1="0" x2="0" y2="1">\n'
        f'      <stop offset="0%" stop-color="#DCD2FA" stop-opacity="{w1_op}"/>\n'
        '      <stop offset="100%" stop-color="#DCD2FA" stop-opacity="0"/>\n'
        "    </linearGradient>\n"
        '    <linearGradient id="w2-stroke" x1="0" y1="0" x2="1" y2="0">\n'
        '      <stop offset="0%" stop-color="#F7A8C4"/>\n'
        '      <stop offset="50%" stop-color="#FFC9DC"/>\n'
        '      <stop offset="100%" stop-color="#F7A8C4"/>\n'
        "    </linearGradient>\n"
        '    <linearGradient id="w2-fill" x1="0" y1="0" x2="0" y2="1">\n'
        f'      <stop offset="0%" stop-color="#FFC9DC" stop-opacity="{w2_op}"/>\n'
        '      <stop offset="100%" stop-color="#FFC9DC" stop-opacity="0"/>\n'
        "    </linearGradient>\n"
        '    <linearGradient id="w3-stroke" x1="0" y1="0" x2="1" y2="0">\n'
        '      <stop offset="0%" stop-color="#FFEAB0"/>\n'
        '      <stop offset="25%" stop-color="#F7A8C4"/>\n'
        '      <stop offset="50%" stop-color="#C9E8FA"/>\n'
        '      <stop offset="75%" stop-color="#CDF0DA"/>\n'
        '      <stop offset="100%" stop-color="#FFEAB0"/>\n'
        "    </linearGradient>\n"
        '    <linearGradient id="w3-fill" x1="0" y1="0" x2="0" y2="1">\n'
        f'      <stop offset="0%" stop-color="#C9E8FA" stop-opacity="{w3_op}"/>\n'
        '      <stop offset="100%" stop-color="#C9E8FA" stop-opacity="0"/>\n'
        "    </linearGradient>\n"
        '    <path id="star" d="M 0 -8 C 1.1 -2.2 2.2 -1.1 8 0 C 2.2 1.1 1.1 2.2 0 8 C -1.1 2.2 -2.2 1.1 -8 0 C -2.2 -1.1 -1.1 -2.2 0 -8 Z"/>\n'
        "  </defs>\n"
        "  <style><![CDATA[\n"
        "    .wave-1 { animation: slide 28s linear infinite; }\n"
        "    .wave-2 { animation: slide 22s linear infinite; }\n"
        "    .wave-3 { animation: slide 16s linear infinite; }\n"
        "    .z-1 { animation: zDrift 4.8s ease-in-out 0.0s infinite; }\n"
        "    .z-2 { animation: zDrift 4.8s ease-in-out 1.6s infinite; }\n"
        "    .z-3 { animation: zDrift 4.8s ease-in-out 3.2s infinite; }\n"
        "    @keyframes slide {\n"
        "      from { transform: translateX(0px); }\n"
        "      to { transform: translateX(-840px); }\n"
        "    }\n"
        "    @keyframes zDrift {\n"
        "      0% { opacity: 0.15; transform: translate(0px, 4px); }\n"
        "      30% { opacity: 0.95; }\n"
        "      75% { opacity: 0.85; }\n"
        "      100% { opacity: 0.0; transform: translate(5px, -11px); }\n"
        "    }\n"
        "    @media (prefers-reduced-motion: reduce) {\n"
        "      .wave-1, .wave-2, .wave-3, .z-1, .z-2, .z-3 { animation: none !important; }\n"
        "      .z-1, .z-2, .z-3 { opacity: 0.85 !important; }\n"
        "    }\n"
        "  ]]></style>\n"
        '  <g mask="url(#edge-fade)">\n'
        '    <g class="wave-1">\n'
        '      <path d="M 0 52 C 140 30, 280 30, 420 52 C 560 74, 700 74, 840 52 C 980 30, 1120 30, 1260 52 C 1400 74, 1540 74, 1680 52 L 1680 96 L 0 96 Z" fill="url(#w1-fill)"/>\n'
        f'      <path d="M 0 52 C 140 30, 280 30, 420 52 C 560 74, 700 74, 840 52 C 980 30, 1120 30, 1260 52 C 1400 74, 1540 74, 1680 52" fill="none" stroke="url(#w1-stroke)" stroke-width="1.6" stroke-opacity="{w1_sw}"/>\n'
        "    </g>\n"
        '    <g class="wave-2">\n'
        '      <path d="M 0 36 C 140 36, 280 72, 420 72 C 560 72, 700 36, 840 36 C 980 36, 1120 72, 1260 72 C 1400 72, 1540 36, 1680 36 L 1680 96 L 0 96 Z" fill="url(#w2-fill)"/>\n'
        f'      <path d="M 0 36 C 140 36, 280 72, 420 72 C 560 72, 700 36, 840 36 C 980 36, 1120 72, 1260 72 C 1400 72, 1540 36, 1680 36" fill="none" stroke="url(#w2-stroke)" stroke-width="1.8" stroke-opacity="{w2_sw}"/>\n'
        "    </g>\n"
        '    <g class="wave-3">\n'
        '      <path d="M 0 58 C 140 74, 280 74, 420 58 C 560 42, 700 42, 840 58 C 980 74, 1120 74, 1260 58 C 1400 42, 1540 42, 1680 58 L 1680 96 L 0 96 Z" fill="url(#w3-fill)"/>\n'
        f'      <path d="M 0 58 C 140 74, 280 74, 420 58 C 560 42, 700 42, 840 58 C 980 74, 1120 74, 1260 58 C 1400 42, 1540 42, 1680 58" fill="none" stroke="url(#w3-stroke)" stroke-width="2" stroke-opacity="{w3_sw}"/>\n'
        "    </g>\n"
        f"    {pearls}\n"
        f"    {stars}\n"
        "  </g>\n"
        f"  {_sleepy_cloud(668.0, 54.0, 0.42)}\n"
        f"  {z_elements}\n"
        "</svg>\n"
    )


def build_stack_svg(font_500: FontOutlineRenderer) -> str:
    view_w = 640.0
    pill_h = 36.0
    pill_rx = 18.0
    gap = 10.0
    pad_x = 18.0
    font_size = 16.0
    text_color = "#4A3556"
    row_ys = [10.0, 54.0]
    cap_px = font_500.cap_px(font_size)

    elements: List[str] = []
    accent_idx = 0
    for row_labels, row_y in zip(STACK_ROWS, row_ys):
        pill_widths = [font_500.measure(label, font_size) + pad_x * 2.0 for label in row_labels]
        total_w = sum(pill_widths) + gap * (len(row_labels) - 1)
        assert total_w <= view_w - 20.0, f"Stack row overflow: {total_w:.1f} > {view_w - 20.0}"
        cur_x = (view_w - total_w) / 2.0
        baseline_y = row_y + (pill_h + cap_px) / 2.0
        for label, pw in zip(row_labels, pill_widths):
            fill = ACCENTS[accent_idx % len(ACCENTS)]
            accent_idx += 1
            text_w = font_500.measure(label, font_size)
            text_x = cur_x + (pw - text_w) / 2.0
            elements.append(
                f'  <rect x="{cur_x:.2f}" y="{row_y:.1f}" width="{pw:.2f}" height="{pill_h:.1f}" '
                f'rx="{pill_rx:.1f}" fill="{fill}"/>'
            )
            elements.append(
                f"  {font_500.path_elements(label, text_x, baseline_y, font_size, text_color)}"
            )
            cur_x += pw + gap

    body = "\n".join(elements)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 100" width="100%" '
        'role="img" aria-label="Stack: Rust, Python, FastAPI, Flask, SQLite, scikit-learn, pytest, Docker, Linux, GitHub Actions">\n'
        f"{body}\n"
        "</svg>\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font-dir", help="Directory containing @fontsource/fredoka woff2 files")
    args = parser.parse_args()

    font_dir = resolve_font_dir(args.font_dir)
    font_500 = FontOutlineRenderer(font_dir / "fredoka-latin-500-normal.woff2")
    font_600 = FontOutlineRenderer(font_dir / "fredoka-latin-600-normal.woff2")

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    outputs = {
        "header-light.svg": build_header_svg("light", font_500, font_600),
        "header-dark.svg": build_header_svg("dark", font_500, font_600),
        "stack-light.svg": build_stack_svg(font_500),
        "stack-dark.svg": build_stack_svg(font_500),
        "sparkle-divider-light.svg": build_sparkle_divider_svg("light"),
        "sparkle-divider-dark.svg": build_sparkle_divider_svg("dark"),
        "ribbon-light.svg": build_ribbon_svg("light", font_600),
        "ribbon-dark.svg": build_ribbon_svg("dark", font_600),
    }

    for name, content in outputs.items():
        target = ASSETS_DIR / name
        target.write_text(content, encoding="utf-8", newline="\n")
        print(f"wrote {target.relative_to(REPO_ROOT)} ({len(content.encode('utf-8'))} bytes)")


if __name__ == "__main__":
    main()
