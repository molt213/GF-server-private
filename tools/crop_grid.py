"""裁一块区域 + 细网格，精确读按钮坐标。

用法：python crop_grid.py <png> x0 y0 x1 y1 [--step 20] [--scale 2]
"""
import argparse
from PIL import Image, ImageDraw

ap = argparse.ArgumentParser()
ap.add_argument("png")
ap.add_argument("box", nargs=4, type=int)
ap.add_argument("--step", type=int, default=20)
ap.add_argument("--scale", type=float, default=2.0)
a = ap.parse_args()

im = Image.open(a.png).convert("RGB")
x0, y0, x1, y1 = a.box
crop = im.crop((x0, y0, x1, y1))
W, H = crop.size
crop = crop.resize((int(W * a.scale), int(H * a.scale)), Image.LANCZOS)
d = ImageDraw.Draw(crop)
for gx in range(0, W + 1, a.step):
    X = int(gx * a.scale)
    d.line([(X, 0), (X, crop.size[1])], fill=(255, 0, 255), width=1)
    d.text((X + 2, 2), str(x0 + gx), fill=(255, 255, 0))
for gy in range(0, H + 1, a.step):
    Y = int(gy * a.scale)
    d.line([(0, Y), (crop.size[0], Y)], fill=(255, 0, 255), width=1)
    d.text((2, Y + 2), str(y0 + gy), fill=(0, 255, 255))
out = a.png.rsplit(".", 1)[0] + "_crop.png"
crop.save(out)
print("裁 (%d,%d)-(%d,%d) -> %s" % (x0, y0, x1, y1, out))
