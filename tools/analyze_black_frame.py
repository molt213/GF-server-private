#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only near-black connected-domain analyzer for a single PNG.

For each of several max(RGB) thresholds:
  * build an 8-connected mask of pixels whose max(R,G,B) <= threshold
  * report every component with area >= 3000: bbox, area, fill, mean RGB
  * flag "hollow frames": bbox_area/area >= 3 AND axis-aligned border
    band coverage > 0.8
  * list components whose bbox (or hollow interior) contains the image
    centre separately
  * save 2x nearest-neighbour crops of every reported component

The input image is read only. The JSON report goes to stdout (redirect it
into D:/claude/gf/docs/shots_r23); 2x crops are written only into that
same screenshots directory, never into the repo.
"""

import argparse
import json
import os
import re
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

THRESHOLDS = (30, 45, 60, 75)
MIN_AREA = 3000
FILL_RATIO_MIN = 3.0       # bbox_area / area for a hollow shape
BORDER_COVER_MIN = 0.8     # per-edge band coverage for a hollow frame
OUTDIR = "D:/claude/gf/docs/shots_r23"


def safe_stem(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", stem) or "image"


def edge_band_stats(mask_bbox, thickness):
    """Coverage of the component in four axis-aligned border strips."""
    h, w = mask_bbox.shape
    t = max(2, min(thickness, h // 2 if h > 1 else 1, w // 2 if w > 1 else 1))
    top = float(mask_bbox[:t, :].mean())
    bottom = float(mask_bbox[-t:, :].mean())
    left = float(mask_bbox[:, :t].mean())
    right = float(mask_bbox[:, -t:].mean())
    band = np.zeros_like(mask_bbox)
    band[:t, :] = True
    band[-t:, :] = True
    band[:, :t] = True
    band[:, -t:] = True
    overall = float(mask_bbox[band].mean())
    return {
        "top": round(top, 4),
        "bottom": round(bottom, 4),
        "left": round(left, 4),
        "right": round(right, 4),
        "min_edge": round(min(top, bottom, left, right), 4),
        "overall": round(overall, 4),
    }


def analyse(path):
    img = Image.open(path).convert("RGB")
    arr = np.asarray(img)
    h, w = arr.shape[:2]
    maxc = arr.max(axis=2)
    cx, cy = w // 2, h // 2
    stem = safe_stem(path)

    structure = np.ones((3, 3), dtype=bool)  # 8-connectivity
    report = {
        "input": os.path.abspath(path),
        "size": [w, h],
        "image_center": [cx, cy],
        "min_area": MIN_AREA,
        "hollow_rule": {
            "bbox_area_over_area_min": FILL_RATIO_MIN,
            "border_band_coverage_min": BORDER_COVER_MIN,
        },
        "thresholds": {},
        "saved_crops": [],
    }

    for thr in THRESHOLDS:
        mask = maxc <= thr
        labels, n = ndimage.label(mask, structure=structure)
        slices = ndimage.find_objects(labels)
        comps = []
        for idx in range(1, n + 1):
            sl = slices[idx - 1]
            if sl is None:
                continue
            m = labels[sl] == idx
            area = int(m.sum())
            if area < MIN_AREA:
                continue
            y0, y1 = sl[0].start, sl[0].stop
            x0, x1 = sl[1].start, sl[1].stop
            bh, bw = y1 - y0, x1 - x0
            bbox_area = bw * bh
            fill = area / bbox_area if bbox_area else 0.0
            pix = arr[sl][m]
            mean_rgb = [round(float(v), 2) for v in pix.mean(axis=0)]

            thickness = max(2, min(bw, bh) // 40)
            band = edge_band_stats(m, thickness)
            ratio = bbox_area / area if area else 0.0
            hollow = bool(ratio >= FILL_RATIO_MIN and band["min_edge"] > BORDER_COVER_MIN)

            filled = ndimage.binary_fill_holes(m)
            hole = filled & ~m
            hole_area = int(hole.sum())
            center_local = (cy - y0, cx - x0)
            center_in_bbox = bool(0 <= center_local[0] < bh and 0 <= center_local[1] < bw)
            center_in_hole = bool(center_in_bbox and hole[center_local])
            center_in_comp = bool(center_in_bbox and m[center_local])
            contains_center = center_in_bbox  # bbox wraps the middle of the frame

            rec = {
                "id": "thr%d_%d" % (thr, idx),
                "bbox": [int(x0), int(y0), int(bw), int(bh)],
                "bbox_center": [int(x0 + bw // 2), int(y0 + bh // 2)],
                "area": area,
                "bbox_area": int(bbox_area),
                "fill": round(fill, 4),
                "mean_rgb": mean_rgb,
                "bbox_area_over_area": round(ratio, 3),
                "hollow": hollow,
                "edge_band_coverage": band,
                "hole_area": hole_area,
                "contains_image_center": contains_center,
                "center_in_hole": center_in_hole,
                "center_in_component": center_in_comp,
            }
            comps.append(rec)

            pad = max(12, int(0.06 * max(bw, bh)))
            cx0, cy0 = max(0, x0 - pad), max(0, y0 - pad)
            cx1, cy1 = min(w, x1 + pad), min(h, y1 + pad)
            crop = img.crop((cx0, cy0, cx1, cy1))
            crop = crop.resize((crop.width * 2, crop.height * 2), Image.NEAREST)
            crop_name = "%s_%s_x%d_y%d_w%d_h%d_2x.png" % (stem, rec["id"], x0, y0, bw, bh)
            crop_path = os.path.join(OUTDIR, crop_name)
            crop.save(crop_path)
            rec["crop_2x"] = crop_path
            report["saved_crops"].append(crop_path)

        comps.sort(key=lambda r: r["area"], reverse=True)
        middle = [c for c in comps if c["contains_image_center"]]
        report["thresholds"][str(thr)] = {
            "component_count": len(comps),
            "components": comps,
            "middle_components": [c["id"] for c in middle],
            "hollow_frames": [c["id"] for c in comps if c["hollow"]],
        }

    return report


def main():
    ap = argparse.ArgumentParser(description="Analyze near-black domains in one PNG (read-only).")
    ap.add_argument("image", help="input PNG")
    args = ap.parse_args()
    if not os.path.isfile(args.image):
        sys.exit("not a file: " + args.image)
    os.makedirs(OUTDIR, exist_ok=True)
    rep = analyse(args.image)
    print(json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
