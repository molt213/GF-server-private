"""M18: 生成「客户端能完整展示的皮肤」清单（供采购限时池挑装扮用）。

实机结论（2026-10-08）：Live2D 表（STC 5014）与 `<code>_HE` 包**两者都缺**的皮肤，
GashaSkinDisplayController.UpdateSkin 会在 Renderer.sharedMaterial 的空检查处抛
NRE，打断点击回调里「设置兑换目标」那步 → 兑换按钮 RequestExchange(null) 再 NRE
→ 该皮肤兑换静默失败。实测：Vector_1901（仅 Live2D）、ART556_1803（仅 HE）都正常；
Type64-AR_11701 / UKM2000_11702（两样都缺）必炸；PC 时代重打包的皮肤几乎都属后者。

输出 server/data/gasha_skin_ok.json = 非「两样都缺」的皮肤内容键列表。

  python tools/gen_gasha_skin_ok.py
"""
import json
import os
import re
import struct
import sys
import zipfile
from pathlib import Path

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CDN = os.path.join(ROOT, "server", "data", "cdn")
OUT = Path(ROOT) / "server" / "data" / "gasha_skin_ok.json"

sys.path.insert(0, BASE)
import stc_patch as sp  # noqa: E402

CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


def live2d_codes():
    b = zipfile.ZipFile(os.path.join(CDN, "stc_package.zip")).read("5014.stc")
    nrows, = struct.unpack_from("<I", b, 6)
    ncols = b[10]
    types = list(b[11:11 + ncols])
    first_off, = struct.unpack_from("<I", b, 11 + ncols + 4)
    rows, _ = sp.parse_rows(b, first_off, types, nrows)
    out = set()
    for r in rows:
        for v in r:
            if isinstance(v, str) and 1 < len(v) <= 40 and CODE_RE.match(v):
                out.add(v)
    return out


def load_keys():
    return json.loads((Path(ROOT) / "server" / "data" / "android_keys.json")
                      .read_text(encoding="utf-8"))


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def skin_codes():
    """皮肤 id -> 客户端请求用的 code（默认皮 = 枪的 code，其余 = code_皮肤id）。"""
    skins = json.loads((Path(ROOT) / "server" / "data" / "stc" / "skin.json")
                       .read_text(encoding="utf-8"))
    guns = json.loads((Path(ROOT) / "server" / "data" / "stc" / "5005.json")
                      .read_text(encoding="utf-8"))["rows"]
    gcode = {int(r[0]): str(r[3]) for r in guns}
    out = {}
    for s in skins:
        if int(s.get("is_hidden") or 0) == 1:
            continue
        g = gcode.get(int(s.get("fit_gun") or 0))
        sid = int(s["id"])
        if not g:
            continue
        out[sid] = g if sid <= 1000 else "%s_%s" % (g, sid)
    return out


def main():
    """可用 = 有 `<code>_nom` 正常包（移动端原生包，实机验证这类皮肤的立绘/spine/
    兑换全通）。PC 时代重打包的皮肤用 `<code>` 命名（没有 _nom）：客户端不加载它
    的 spine 包 → sharedMaterial 空 → NRE，因此排除。"""
    keys = set(load_keys())
    ok = []
    for sid, code in sorted(skin_codes().items()):
        if ("character" + norm(code) + "nom") in keys:
            ok.append(sid)
    OUT.write_text(json.dumps(ok, ensure_ascii=False), encoding="utf-8")
    print("清单键=%d  ->  可用皮肤 id=%d  (%s)" % (len(keys), len(ok), OUT))


if __name__ == "__main__":
    main()
