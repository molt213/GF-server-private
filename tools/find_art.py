"""Find which served bundle contains a given on-screen art.

Read-only.  The target is a screenshot crop of the art as the game renders it
(with the screen background behind it); candidates are every Texture2D of a
served bundle, alpha-composited over a similar neutral colour and normalised
to their opaque bounding box.  Comparison = mean abs diff of 16x16 signatures.

  python tools/find_art.py --shot tools/_curK.png --crop 140,10,950,1080 \
      [--limit N] [--min-w 512]
"""
import argparse
import os
import sys
import time

import UnityPy
from PIL import Image

BASE = os.path.dirname(os.path.abspath(__file__))
ANDROID = os.path.join(os.path.dirname(BASE), "server", "data", "cdn", "android3060")
BG = (200, 200, 200)
N = 16


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def signature(img):
    """16x16 RGB signature of the opaque part of an RGBA image."""
    a = img.getchannel("A")
    bbox = a.getbbox()
    if bbox is None:
        return None
    c = img.crop(bbox)
    bg = Image.new("RGB", c.size, BG)
    bg.paste(c, (0, 0), c)
    return bg.resize((N, N))


def target_signature(shot, crop):
    im = Image.open(shot).convert("RGB")
    c = im.crop(crop)
    return c.resize((N, N))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot", required=True)
    ap.add_argument("--crop", required=True, help="x0,y0,x1,y1")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--min-w", type=int, default=512)
    ap.add_argument("--save-target", default="")
    a = ap.parse_args()

    x0, y0, x1, y1 = [int(v) for v in a.crop.split(",")]
    tgt = target_signature(a.shot, (x0, y0, x1, y1))
    if a.save_target:
        tgt.resize((256, 256)).save(a.save_target)
    tp = list(tgt.getdata())

    files = sorted(f for f in os.listdir(ANDROID) if f.endswith(".ab"))
    if a.limit:
        files = files[:a.limit]
    log("scanning %d bundles" % len(files))

    results = []
    t0 = time.time()
    for i, fn in enumerate(files):
        try:
            env = UnityPy.load(os.path.join(ANDROID, fn))
            for o in env.objects:
                if o.type.name != "Texture2D":
                    continue
                try:
                    d = o.read()
                except Exception:
                    continue
                if d.m_Width < a.min_w:
                    continue
                try:
                    img = d.image.convert("RGBA")
                except Exception:
                    continue
                sig = signature(img)
                if sig is None:
                    continue
                sp = list(sig.getdata())
                dist = sum(abs(p[0] - q[0]) + abs(p[1] - q[1]) + abs(p[2] - q[2])
                           for p, q in zip(tp, sp)) / (3.0 * len(tp))
                results.append((dist, fn, d.m_Name, d.m_Width))
            del env
        except Exception as exc:
            log("  skip %s: %s" % (fn[-50:], exc.__class__.__name__))
        if (i + 1) % 200 == 0:
            log("  %d/%d  %.0fs  best=%s" % (i + 1, len(files), time.time() - t0,
                                             results and round(min(r[0] for r in results), 1)))

    results.sort()
    print("TOP MATCHES (distance, bundle, texture, size):")
    for dist, fn, name, w in results[:25]:
        print("  %6.1f  %s  %s  %d" % (dist, fn, name, w))


if __name__ == "__main__":
    main()
