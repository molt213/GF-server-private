"""给 _round3/shot.png 叠加 100px 网格（标签=1920x1080 屏幕坐标）→ shot.grid.png"""
from PIL import Image, ImageDraw

SRC = r"D:\claude\gf\gfserver\tools\_round3\shot.png"
DST = r"D:\claude\gf\gfserver\tools\_round3\shot.grid.png"

im = Image.open(SRC).convert("RGB")
W, H = im.size
d = ImageDraw.Draw(im)
for x in range(0, W + 1, 100):
    d.line([(x, 0), (x, H)], fill=(255, 0, 0) if x % 500 == 0 else (255, 160, 160),
           width=2 if x % 500 == 0 else 1)
    if x % 200 == 0:
        d.text((x + 4, 4), str(x), fill=(255, 255, 0))
for y in range(0, H + 1, 100):
    d.line([(0, y), (W, y)], fill=(0, 0, 255) if y % 500 == 0 else (150, 150, 255),
           width=2 if y % 500 == 0 else 1)
    if y % 200 == 0:
        d.text((4, y + 4), str(y), fill=(0, 255, 255))
im.save(DST)
print("ok", W, H)
