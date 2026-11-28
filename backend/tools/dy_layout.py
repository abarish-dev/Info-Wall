"""Python port of firmware/include/DailyDraw.h's fact-slide layout (DY_EARTH).

Main walls (fw 1.3.3) draw the sports / geography / Yiddish / history slides
with this one layout: amber title, sky-blue topic line, then the body wrapped
to 21 columns, 5 lines per page, at most 3 pages (DisplayManager::dailyPages),
each page held holdDurationMs (default 12 s). The civics + Federalist slides
ride that same layout, so this module lets tests and preview tooling check
that text fits and render pixel-faithful 128x64 frames without a compiler.

    python3 tools/dy_layout.py TITLE TOPIC TEXT OUT_PREFIX     # writes OUT_PREFIX_<page>.png
Font: Adafruit_GFX glcdfont.c (set GLCDFONT or pass font_path).
"""
from __future__ import annotations

import os
import re
import sys

COLS, PER_PAGE_TOPIC, PER_PAGE_NO_TOPIC, MAX_PAGES = 21, 5, 6, 3
W, H = 128, 64
SOFT, FAINT = (185, 185, 180), (38, 38, 38)
AMBER, SKY = (245, 158, 11), (56, 189, 248)   # main-wall palette (g_momPal = false)


def wrap(s: str, cols: int = COLS, max_lines: int = 40) -> list[str]:
    """Exact port of dyWrap()."""
    lines, p = [], 0
    while p < len(s) and len(lines) < max_lines:
        while p < len(s) and s[p] == " ":
            p += 1
        if p >= len(s):
            break
        ln = len(s) - p
        take = ln if ln <= cols else cols
        if ln > cols:
            sp = -1
            for i in range(take, 0, -1):
                if s[p + i] == " ":
                    sp = i
                    break
            if sp > 0:
                take = sp
        lines.append(s[p:p + take])
        p += take
    return lines


def per_page(topic: str) -> int:
    return PER_PAGE_TOPIC if topic else PER_PAGE_NO_TOPIC


def pages(topic: str, text: str) -> int:
    """dyPages(DY_EARTH) capped like dailyPages() (max 3)."""
    n = (len(wrap(text)) + 4) // 5
    return min(max(n, 1), MAX_PAGES)


def fits(title: str, topic: str, text: str) -> tuple[bool, str]:
    """True if nothing is cut off on the panel (title/topic one line, body <= 3 pages)."""
    if len(title) > COLS:
        return False, f"title {len(title)} > {COLS} cols"
    if len(topic) > COLS:
        return False, f"topic {len(topic)} > {COLS} cols"
    n = len(wrap(text))
    if n > per_page(topic) * MAX_PAGES:
        return False, f"{n} lines > {per_page(topic) * MAX_PAGES}"
    return True, f"{n} lines, {pages(topic, text)} page(s)"


def _font(path: str | None):
    path = path or os.environ.get("GLCDFONT") or "/workspace/infowall_tools/glcdfont.c"
    src = open(path).read()
    body = src[src.index("{") + 1:src.rindex("}")]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    body = re.sub(r"//[^\n]*", "", body)
    return [int(x, 16) for x in re.findall(r"0x[0-9A-Fa-f]{2}", body)]


def render(title: str, topic: str, text: str, sub: int = 0, font_path: str | None = None):
    """128x64 frame as rows of (r,g,b), identical to dyDraw(DY_EARTH, sub)."""
    font = _font(font_path)
    buf = [[(0, 0, 0)] * W for _ in range(H)]

    def px(x, y, c):
        if 0 <= x < W and 0 <= y < H:
            buf[y][x] = c

    def center(s, y, c):
        w = len(s) * 6 - 1 if s else 0
        x = (W - w) // 2
        for ch in s:
            for col in range(5):
                bits = font[ord(ch) * 5 + col]
                for row in range(8):
                    if bits >> row & 1:
                        px(x + col, y + row, c)
            x += 6

    lines = wrap(text)
    tp = bool(topic)
    first, per = (23, 5) if tp else (14, 6)
    n = min(max(len(lines) - sub * per, 0), per)
    bottom = first + (n - 1) * 8 + 7 if n else (13 + 7 if tp else 10)
    oy = max((64 - bottom) // 2 - 1, 0)
    center(title, 1 + oy, AMBER)
    for x in range(8, 120):
        px(x, 10 + oy, FAINT)
    if tp:
        center(topic, 13 + oy, SKY)
    for i in range(per):
        k = sub * per + i
        if k >= len(lines):
            break
        center(lines[k], first + oy + i * 8, SOFT)
    np_ = pages(topic, text)
    if np_ > 1:
        for i in range(np_):
            c = SOFT if i == sub else FAINT
            px(124 - (np_ - 1 - i) * 3, 62, c)
    return buf


def to_png(buf, path: str, scale: int = 8, led: bool = True):
    from PIL import Image, ImageDraw, ImageFilter
    if not led:
        im = Image.new("RGB", (W, H))
        im.putdata([c for row in buf for c in row])
        im.resize((W * scale, H * scale), Image.NEAREST).save(path)
        return
    im = Image.new("RGB", (W * scale, H * scale), (14, 14, 16))
    d = ImageDraw.Draw(im)
    r = scale * 0.38
    for y in range(H):
        for x in range(W):
            cx, cy = x * scale + scale / 2, y * scale + scale / 2
            col = buf[y][x]
            if col == (0, 0, 0):
                col = (26, 26, 28)
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    im = Image.blend(im, im.filter(ImageFilter.GaussianBlur(scale * 0.6)), 0.25)
    im.save(path)


if __name__ == "__main__":
    title, topic, text, out = sys.argv[1:5]
    for s in range(pages(topic, text)):
        to_png(render(title, topic, text, s), f"{out}_{s}.png")
    print(fits(title, topic, text))
