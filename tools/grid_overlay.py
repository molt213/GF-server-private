"""给截图叠加带数字标签的网格，用于精确读点按坐标（避免目测缩放偏差）。

用法：python grid_overlay.py <png> [--step 100] [--out out.png]
"""
import argparse
from PIL import Image, ImageDraw

ap = argparse.ArgumentParser()
ap.add_argument("png")
ap.add_argument("--step", type=int, default=100)
ap.add_argument("--out", default=None)
a = ap.parse_args()

im = Image.open(a.png).convert("RGB")
W, H = im.size
d = ImageDraw.Draw(im)
for x in range(0, W, a.step):
    d.line([(x, 0), (x, H)], fill=(255, 0, 255), width=1)
    for y in range(0, H, a.step):
        d.text((x + 3, y + 3), "%d,%d" % (x, y), fill=(255, 255, 0))
for y in range(0, H, a.step):
    d.line([(0, y), (W, y)], fill=(255, 0, 255), width=1)
out = a.out or (a.png.rsplit(".", 1)[0] + "_grid.png")
im.save(out)
print("尺寸 %dx%d -> %s" % (W, H, out))
