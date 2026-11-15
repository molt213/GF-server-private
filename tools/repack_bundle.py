"""M4: convert one PC asset bundle into an Android-loadable bundle.

Pipeline (each step proven piecemeal in M8, now in one place):
  1. load the PC UnityFS shell (Unity 2018.4.36f1, target_platform=19)
  2. swap Shader raw data with the mobile GLES build (matched by shader name)
  3. swap Texture2D raw data with the mobile build (matched by object name,
     only when the dimensions match -- the atlas layout must be the same)
  4. swap Sprite raw data and rewrite its texture PPtr to the shell texture's
     path_id (the shell object graph keeps its own path_ids)
  5. optionally re-encode remaining PC-only textures (DXT/BC) to a mobile
     format: --mode rgba32 (RGBA32) or --mode etc2 (ETC2_RGBA8)
  6. patch every SerializedFile's target_platform to Android (13) -- without
     this the Android runtime refuses to load the bundle at all
  7. save UnityFS (lz4)

The bundle bytes go to STDOUT, diagnostics to STDERR (Bash redirects the bytes
into server/data/cdn/android3060/<name>.ab); the tool writes no files itself,
matching the rest of gfserver/tools.

Usage:
  python tools/repack_bundle.py --ab-name characternpcgrig --mode keep \
      > server/data/cdn/android3060/<requested-name>.ab
"""
import argparse
import json
import os
import re
import struct
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
PC_DIR = (r"D:\steam\steamapps\common\GIRLS' FRONTLINE"
          r"\GrilsFrontLine_Data\StreamingAssets\Res\Pc")
APK_DATA = os.path.join(os.path.dirname(BASE), "apk_cn", "assets", "bin", "Data")
INDEX = os.path.join(BASE, "mobile_asset_index.json")
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,200}$")
ANDROID = 13
# DXT1/3/5, BC4/5/6/7 -- formats the mobile GLES runtime may not have
BC_FORMATS = {10, 12, 21, 22, 23, 24, 25}
FMT_RGBA32 = 4
FMT_ETC2_RGBA8 = 47


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def shader_name(obj):
    try:
        d = obj.read().export()
    except Exception:
        return None
    if isinstance(d, str):
        d = d.encode("utf-8", "replace")
    m = re.search(rb'Shader "([^"]+)"', d)
    return m.group(1).decode("utf-8", "replace") if m else None


# PC 侧有、移动索引里没有的 shader → 用移动端同族 shader 的 GLES 变体顶上。
# 判定依据：属性表几乎一致（SkeletonGhostBack 是 SkeletonGhost 的超集，
# 多 _BackColor/_OffsetFactor/_OffsetUnits，材质不设就用默认值）。
# 不换 = 包里留着 PC(D3D) 变体 → Android 取不到变体 → 整块渲染成紫色
# （M17 实证：charactercommander.ab 只有这一个 shader，169 个材质全紫）。
SHADER_ALIAS = {
    "Spine/SkeletonGhost": "Spine/SkeletonGhostBack",
}


def obj_name(obj):
    try:
        return obj.peek_name() or None
    except Exception:
        pass
    try:
        return obj.read().m_Name or None
    except Exception:
        return None


def get_field(obj, *path):
    """Walk attributes / dict keys; returns None when any hop is missing."""
    cur = obj
    for key in path:
        if cur is None:
            return None
        if isinstance(cur, dict):
            cur = cur.get(key)
        else:
            cur = getattr(cur, key, None)
    return cur


class MobileSource:
    """Lazy access to the APK's mobile assets, keyed by the prebuilt index."""

    def __init__(self, index_path, keep_envs=8):
        with open(index_path, encoding="utf-8") as f:
            idx = json.load(f)
        self.shaders = idx["shaders"]
        self.textures = idx["textures"]
        self.sprites = idx["sprites"]
        self.keep = keep_envs
        self._envs = {}
        self._dims = {}

    def _env(self, fname):
        rec = self._envs.get(fname)
        if rec is None:
            if len(self._envs) >= self.keep:
                self._envs.pop(next(iter(self._envs)))
            env = UnityPy.load(os.path.join(APK_DATA, fname))
            by_pid = {o.path_id: o for o in env.objects}
            rec = (env, by_pid)
            self._envs[fname] = rec
        return rec

    def obj(self, rec):
        return self._env(rec["f"])[1].get(rec["p"])

    def by_path(self, fname, path_id):
        return self._env(fname)[1].get(path_id)

    def raw(self, rec):
        return self.obj(rec).get_raw_data()

    def tex_raw(self, rec):
        """Raw bytes of a mobile Texture2D, or None when it is streamed.

        A streamed mobile texture points into the mobile file's own .resS,
        which does not exist in the shell bundle -- swapping it would leave a
        dangling stream reference.
        """
        o = self.obj(rec)
        if o is None:
            return None
        try:
            sd = getattr(o.read(), "m_StreamData", None)
            if sd is not None and getattr(sd, "path", ""):
                return None
        except Exception:
            return None
        return o.get_raw_data()

    def dims(self, rec):
        """(width, height) of a mobile Texture2D, cached."""
        key = (rec["f"], rec["p"])
        if key not in self._dims:
            d = self.obj(rec).read()
            self._dims[key] = (int(d.m_Width), int(d.m_Height))
        return self._dims[key]


def shell_dims(obj):
    try:
        d = obj.read()
        return int(d.m_Width), int(d.m_Height)
    except Exception:
        return None


def rewrite_pptr(raw, old_pid, new_pid):
    """Point a raw-swapped Sprite's texture PPtr at the shell texture.

    A PPtr is [i32 fileID][i64 pathID]; the texture PPtr in SpriteRenderData is
    immediately followed by the alphaTexture PPtr, so the shape
    [0][old_pid][12 zero bytes] is unique (M8 graph_swap). Fall back to a plain
    unique-occurrence search when the alpha texture is not null.
    """
    needle = struct.pack("<i", 0) + struct.pack("<q", old_pid)
    strict, loose = [], []
    start = 0
    while True:
        i = raw.find(needle, start)
        if i < 0:
            break
        loose.append(i + 4)
        if raw[i + 12:i + 24] == b"\x00" * 12:
            strict.append(i + 4)
        start = i + 1
    hits = strict if len(strict) == 1 else loose
    if len(hits) != 1:
        return None
    out = bytearray(raw)
    struct.pack_into("<q", out, hits[0], new_pid)
    return bytes(out)


def swap_sprite(spr_obj, rec, msrc, shell_tex):
    """Raw-swap a mobile Sprite, rewired to the shell's texture object."""
    mobj = msrc.obj(rec)
    if mobj is None:
        return False
    try:
        md = mobj.read()
    except Exception:
        return False
    fid = get_field(md, "m_RD", "texture", "m_FileID")
    pid = get_field(md, "m_RD", "texture", "m_PathID")
    if fid is None or pid is None or int(fid) != 0 or not int(pid):
        return False
    mtex = msrc.by_path(rec["f"], int(pid))
    if mtex is None:
        return False
    tex_name = obj_name(mtex)
    shell_t = shell_tex.get(tex_name) if tex_name else None
    if shell_t is None:
        return False
    mdims = msrc.dims({"f": rec["f"], "p": int(pid)})
    sdims = shell_dims(shell_t)
    if mdims != sdims:
        return False
    new_raw = rewrite_pptr(mobj.get_raw_data(), int(pid), shell_t.path_id)
    if new_raw is None:
        return False
    spr_obj.set_raw_data(new_raw)
    return True


def patch_platform(env):
    n = 0
    for _name, f in env.file.files.items():
        if hasattr(f, "_m_target_platform"):
            f._m_target_platform = ANDROID
            try:
                f.target_platform = type(f.target_platform)(ANDROID)
            except Exception:
                pass
            n += 1
    return n


def convert(pc_path, mode, msrc):
    stats = {"shader": 0, "shader_alias": 0, "texture": 0, "sprite": 0,
             "sprite_skip": 0, "tex_dim_mismatch": 0, "tex_streamed_skip": 0,
             "reencode": 0, "kept_bc": 0, "reencode_fail": 0}
    env = UnityPy.load(pc_path)

    shell_tex = {}
    for o in env.objects:
        if o.type.name == "Texture2D":
            nm = obj_name(o)
            if nm:
                shell_tex.setdefault(nm, o)

    for o in env.objects:
        t = o.type.name
        if t == "Shader":
            nm = shader_name(o)
            if nm:
                src = nm if nm in msrc.shaders else SHADER_ALIAS.get(nm)
                if src and src in msrc.shaders:
                    o.set_raw_data(msrc.raw(msrc.shaders[src]))
                    stats["shader"] += 1
                    if src != nm:
                        stats["shader_alias"] += 1
        elif t == "Texture2D":
            nm = obj_name(o)
            rec = msrc.textures.get(nm) if nm else None
            if rec is None:
                continue
            if shell_dims(o) == msrc.dims(rec):
                raw = msrc.tex_raw(rec)
                if raw is None:
                    stats["tex_streamed_skip"] += 1
                else:
                    o.set_raw_data(raw)
                    stats["texture"] += 1
            else:
                stats["tex_dim_mismatch"] += 1
        elif t == "Sprite":
            nm = obj_name(o)
            rec = msrc.sprites.get(nm) if nm else None
            if rec is None:
                continue
            if swap_sprite(o, rec, msrc, shell_tex):
                stats["sprite"] += 1
            else:
                stats["sprite_skip"] += 1

    patch_platform(env)

    target = {"rgba32": FMT_RGBA32, "etc2": FMT_ETC2_RGBA8}.get(mode)
    for o in env.objects:
        if o.type.name != "Texture2D":
            continue
        try:
            d = o.read()
        except Exception:
            continue
        fmt = int(d.m_TextureFormat)
        if fmt not in BC_FORMATS:
            continue
        if target is None:
            stats["kept_bc"] += 1
            continue
        try:
            d.set_image(d.image, target_format=target)
            stats["reencode"] += 1
        except Exception as e:
            stats["reencode_fail"] += 1
            log("  reencode failed: %s (%s): %r" % (getattr(d, "m_Name", "?"), fmt, e))

    return env.file.save(packer="lz4"), stats


def find_pc(ab_name):
    if not SAFE_NAME.match(ab_name):
        sys.exit("bad --ab-name: %r" % ab_name)
    suffix = ab_name + ".ab"
    hits = [f for f in os.listdir(PC_DIR) if f.endswith(suffix)]
    if len(hits) != 1:
        sys.exit("PC match for %r: %d hits %r" % (ab_name, len(hits), hits[:5]))
    return os.path.join(PC_DIR, hits[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pc", help="explicit PC bundle path")
    ap.add_argument("--ab-name", help="content name; PC file found by suffix")
    ap.add_argument("--mode", default="keep", choices=["keep", "rgba32", "etc2"])
    ap.add_argument("--verify", action="store_true",
                    help="reload the output and report object counts")
    a = ap.parse_args()
    if not a.pc and not a.ab_name:
        ap.error("need --pc or --ab-name")
    pc = a.pc or find_pc(a.ab_name)
    if not os.path.isfile(pc):
        sys.exit("missing PC bundle: " + pc)

    msrc = MobileSource(INDEX)
    out, stats = convert(pc, a.mode, msrc)
    log("repacked %s mode=%s -> %d bytes  %s"
        % (os.path.basename(pc), a.mode, len(out),
           " ".join("%s=%d" % kv for kv in sorted(stats.items()) if kv[1])))
    if a.verify:
        from collections import Counter
        chk = UnityPy.load(out)
        plat = set()
        for _n, f in chk.file.files.items():
            if hasattr(f, "_m_target_platform"):
                plat.add(f._m_target_platform)
        objs = list(chk.objects)
        log("verify: objects=%d platforms=%s types=%s"
            % (len(objs), sorted(plat),
               Counter(o.type.name for o in objs).most_common(6)))
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
