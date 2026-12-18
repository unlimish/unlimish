#!/usr/bin/env python3
"""readme/glyphs.json を Geist / Geist Mono（OFL）から作る。普段は使わない（字を足すときだけ）。

使い方：pip install fonttools
        python3 readme/glyphs.py FONT_DIR
FONT_DIR は npm の geist パッケージの dist/fonts（geist-sans/・geist-mono/ がある所）
"""
import json, os, sys
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

CHARS = ''.join(chr(c) for c in range(0x20, 0x7f)) + '©·—–↗→•’“”…'
FACES = {'sans/400': 'geist-sans/Geist-Regular.ttf', 'sans/500': 'geist-sans/Geist-Medium.ttf',
         'sans/600': 'geist-sans/Geist-SemiBold.ttf', 'mono/400': 'geist-mono/GeistMono-Regular.ttf'}


def face(path):
    f = TTFont(path); gs = f.getGlyphSet(); cmap = f.getBestCmap(); k = 1000 / f['head'].unitsPerEm
    out = {}
    for ch in CHARS:
        name = cmap.get(ord(ch))
        if name is None: continue
        pen = SVGPathPen(gs, ntos=lambda v: f'{round(v):d}')
        gs[name].draw(TransformPen(pen, (k, 0, 0, -k, 0, 0)))  # 上向きの y を SVG の下向きにする
        out[ch] = [pen.getCommands(), round(gs[name].width * k, 1)]
    return out


if __name__ == '__main__':
    root = sys.argv[1]
    data = {key: face(os.path.join(root, p)) for key, p in FACES.items()}
    dst = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'glyphs.json')
    json.dump(data, open(dst, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(dst, os.path.getsize(dst), 'bytes')
