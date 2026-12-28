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


def build_sparkle_divider_svg(theme_name: str) -> str:
    """Transparent 640x40 divider with 4 staggered twinkling four-point sparkles."""
    if theme_name == "light":
        colors = ["#F7A8C4", "#C9E8FA", "#FFEAB0", "#DCD2FA"]
        min_opacity = "0.35"
    else:
        colors = ["#FFC9DC", "#C9E8FA", "#FFEAB0", "#CDF0DA"]
        min_opacity = "0.25"

    # (cx, cy, radius, duration_s, delay_s)
    specs = [
        (200.0, 22.0, 5.2, 3.6, 0.0),
        (280.0, 15.0, 6.8, 3.2, 1.1),
        (360.0, 23.0, 5.8, 4.1, 0.5),
        (440.0, 16.0, 4.8, 3.8, 1.9),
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
        + "\n    @keyframes twinkle {\n"
        + f"      0%, 100% {{ opacity: {min_opacity}; transform: scale(0.72); }}\n"
        + "      50% { opacity: 1; transform: scale(1.14); }\n"
        + "    }\n"
        + "    @media (prefers-reduced-motion: reduce) {\n"
        + "      .sp { animation: none !important; }\n"
        + "    }\n"
        + "  ]]></style>\n"
    )

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 40" width="100%" '
        'aria-hidden="true">\n'
        f"{style_block}"
        + "\n".join(nodes)
        + "\n</svg>\n"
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
    }

    for name, content in outputs.items():
        target = ASSETS_DIR / name
        target.write_text(content, encoding="utf-8", newline="\n")
        print(f"wrote {target.relative_to(REPO_ROOT)} ({len(content.encode('utf-8'))} bytes)")


if __name__ == "__main__":
    main()
