"""生成宿舍采购横幅图（本地移植自制，避免客户端「资源下载失败」）。

产出：server/data/cdn/GashaBanner_2016.png（826×606，与 battlepass 横幅同尺寸）。
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(r"D:\claude\gf\gfserver\server\data\cdn\GashaBanner_2016.png")
W, H = 826, 606


def main():
    img = Image.new("RGB", (W, H), (24, 26, 32))
    d = ImageDraw.Draw(img)
    for y in range(H):                      # 竖向渐变底
        k = y / H
        d.line([(0, y), (W, y)], fill=(int(30 + 30 * k), int(32 + 26 * k),
                                       int(44 + 40 * k)))
    d.rectangle([18, 18, W - 18, H - 18], outline=(210, 170, 60), width=3)
    d.text((42, 60), "FURNITURE PROCUREMENT", fill=(235, 220, 180))
    d.text((42, 96), "宿舍家具采购", fill=(255, 236, 190))
    d.text((42, H - 90), "2016 - 2025 SETS", fill=(200, 190, 170))
    d.text((42, H - 62), "本地移植自制横幅", fill=(150, 145, 140))
    img.save(OUT)
    print("写出", OUT, OUT.stat().st_size, "字节")


main()
