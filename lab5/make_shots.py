"""把自测 HTML 截图切成适合 A4 页面的分块（每块高不超过宽的 1.35 倍）。"""
import os
import subprocess
from PIL import Image

EDGE = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
SELF = r'D:\codes\wry\lab1-takeout\lab5\_selftest'
IMG = r'D:\codes\wry\lab1-takeout\lab5\build\img'


def shot(html, out, width, height):
    url = 'file:///' + os.path.join(SELF, html).replace('\\', '/')
    subprocess.run([EDGE, '--headless=new', '--disable-gpu', '--hide-scrollbars',
                    '--window-size=%d,%d' % (width, height),
                    '--screenshot=%s' % out, url],
                   capture_output=True)


def trim(im):
    """裁掉底部空白（以左下角像素作为页面背景色，容差比较）。"""
    rgb = im.convert('RGB')
    w, h = rgb.size
    px = rgb.load()
    br, bg_, bb = px[3, h - 3]
    bottom = h
    for y in range(h - 1, 0, -1):
        row_has = False
        for x in range(0, w, 3):
            r, g, b = px[x, y]
            if abs(r - br) > 6 or abs(g - bg_) > 6 or abs(b - bb) > 6:
                row_has = True
                break
        if row_has:
            bottom = y + 1
            break
    return rgb.crop((0, 0, w, min(h, bottom + 20)))


def split(path_prefix, im, max_ratio=1.4):
    w, h = im.size
    chunk = int(w * max_ratio)
    parts = []
    y = 0
    idx = 1
    while y < h:
        y2 = min(h, y + chunk)
        part = im.crop((0, y, w, y2))
        out = '%s_%d.png' % (path_prefix, idx)
        part.save(out, optimize=True)
        parts.append(out)
        y = y2
        idx += 1
    return parts


jobs = [
    ('report_open.html', 1200, 3600, 'shot_judge'),
    ('demo.html', 1500, 2600, 'shot_demo'),
    ('selftest.html', 1400, 5200, 'shot_selftest'),
]
for html, w, h, name in jobs:
    raw = os.path.join(SELF, name + '_full.png')
    shot(html, raw, w, h)
    im = trim(Image.open(raw))
    im.save(raw, optimize=True)
    parts = split(os.path.join(IMG, name), im)
    print(name, im.size, '->', [os.path.basename(p) for p in parts])
