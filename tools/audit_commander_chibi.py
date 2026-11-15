"""只读取证：指挥官 chibi 渲染相关资源审计。

加载三个包（只读，不写回任何 bundle）：
  - android3060/f573ca5d...charactercommander.ab   （169 套 chibi：Material/Texture2D/
    SkeletonData/Atlas/TextAsset）
  - android3060/b0b3b478...resourcespine.ab        （Spine 预制体/共享 shader/材质）
  - android3060/0c900775...resourcecommanderclass11.ab

导出：
  - 每个 Material：名字、shader（解析结果/platforms/raw 长度/sha256）、_Color RGBA、
    _MainTex 解析结果（含宽高与格式）、全部 _TexEnv、queue（自定义 + shader QUEUE tag
    推导）、blend / colormask / ztest / zwrite（逐 pass，取自 shader m_ParsedForm）。
  - 每个 Texture2D：格式、宽高、mip、readable、数据大小。
  - 每个 Mesh：顶点数、LocalAABB（三个包里没有 Mesh 对象时为空表，另附 MeshFilter
    PPtr 汇总，说明 Spine 网格是运行时生成）。
  - 每个 SkeletonDataAsset：skeletonJSON / atlasAssets / controller 的 PPtr 解析结果；
    另附 AtlasAsset 的 atlasFile / materials PPtr 解析结果。

输出固定为项目 docs/commander_chibi_audit.json（不接收外部路径），stdout 打印摘要。

用法：
  python tools/audit_commander_chibi.py
"""
import collections
import hashlib
import json
import pathlib

import UnityPy
from UnityPy.enums import TextureFormat

ROOT = pathlib.Path(__file__).resolve().parent.parent
CDN = ROOT / "server" / "data" / "cdn" / "android3060"
DOCS_DIR = ROOT / "docs"
OUT_PATH = DOCS_DIR / "commander_chibi_audit.json"

BUNDLES = [
    ("charactercommander", CDN / "f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab"),
    ("resource_spine", CDN / "b0b3b4781bb5b20607a11ce6b7732d2eresourcespine.ab"),
    ("resourcecommanderclass11", CDN / "0c900775f39864315c694a3e72155337resourcecommanderclass11.ab"),
]

QUEUE_NAMES = {
    "Background": 1000,
    "Geometry": 2000,
    "AlphaTest": 2450,
    "Transparent": 3000,
    "Overlay": 4000,
}


def vec3(d):
    if not isinstance(d, dict):
        return None
    return [d.get("x"), d.get("y"), d.get("z")]


def tag_dict(m_tags):
    """m_Tags 形如 {'tags': [('QUEUE','Transparent'), ...]}（UnityPy typetree）。"""
    if not isinstance(m_tags, dict):
        return {}
    return dict(m_tags.get("tags") or [])


def fmt_texture_format(v):
    try:
        return TextureFormat(v).name
    except Exception:
        return "Unknown(%s)" % v


def _val(box):
    return (box or {}).get("val")


def shader_detail(tt, raw_len):
    pf = tt.get("m_ParsedForm") or {}
    subshaders = []
    for ss in pf.get("m_SubShaders") or []:
        tags = tag_dict(ss.get("m_Tags"))
        passes = []
        for pa in ss.get("m_Passes") or []:
            st = pa.get("m_State") or {}
            rb = st.get("rtBlend0") or {}
            passes.append({
                "name": pa.get("m_Name"),
                "srcBlend": _val(rb.get("srcBlend")),
                "dstBlend": _val(rb.get("destBlend")),
                "srcBlendAlpha": _val(rb.get("srcBlendAlpha")),
                "dstBlendAlpha": _val(rb.get("dstBlendAlpha")),
                "blendOp": _val(rb.get("blendOp")),
                "blendOpAlpha": _val(rb.get("blendOpAlpha")),
                "colMask": _val(rb.get("colMask")),
                "zTest": _val(st.get("zTest")),
                "zWrite": _val(st.get("zWrite")),
                "culling": _val(st.get("culling")),
                "tags": tag_dict(pa.get("m_Tags")),
            })
        subshaders.append({
            "tags": tags,
            "queue": tags.get("QUEUE"),
            "passes": passes,
        })
    props = [p.get("m_Name") for p in
             ((pf.get("m_PropInfo") or {}).get("m_Props") or [])]
    return {
        "name": pf.get("m_Name"),
        "platforms": tt.get("platforms"),
        "raw_size": raw_len,
        "property_names": props,
        "subshaders": subshaders,
    }


class ObjectIndex:
    """path_id -> 对象条目；PPtr 解析用（fileID==0 优先同包）。"""

    def __init__(self):
        self.by_pid = collections.defaultdict(list)

    def add(self, bundle, obj, name, cls):
        self.by_pid[obj.path_id].append({
            "bundle": bundle,
            "path_id": obj.path_id,
            "type": obj.type.name,
            "class": cls,
            "name": name,
        })

    def resolve(self, pptr, owner_bundle):
        if not isinstance(pptr, dict):
            return None
        fid = pptr.get("m_FileID", 0) or 0
        pid = pptr.get("m_PathID", 0) or 0
        out = {"m_FileID": fid, "m_PathID": pid, "resolved": False}
        if pid == 0 and fid == 0:
            out["status"] = "null"
            return out
        cands = self.by_pid.get(pid) or []
        if fid == 0:
            pool = [c for c in cands if c["bundle"] == owner_bundle]
            if pool:
                out["status"] = "local"
            elif cands:
                out["status"] = "missing_local_found_other_bundle"
                pool = cands
            else:
                out["status"] = "missing"
        else:
            pool = cands
            out["status"] = "external_by_pathid" if pool else "external_unresolved"
        if pool:
            c = pool[0]
            out.update({
                "resolved": True,
                "resolved_bundle": c["bundle"],
                "resolved_type": c["type"],
                "resolved_class": c["class"],
                "resolved_name": c["name"],
                "ambiguous": len(pool) > 1,
            })
        return out


def object_name(obj, tt):
    if obj.type.name == "MonoScript":
        return tt.get("m_ClassName")
    if obj.type.name == "Shader":
        return (tt.get("m_ParsedForm") or {}).get("m_Name")
    return tt.get("m_Name")


def collect(index, envs, tt_cache, bundle_info):
    materials = []
    textures = []
    meshes = []
    skeletons = []
    atlases = []
    shaders = []
    mesh_filter_pptrs = collections.Counter()

    # 先收集 shader / Texture2D / Mesh，材质解析 PPtr 时不受对象遍历顺序影响。
    for bundle, env in envs.items():
        for o in env.objects:
            tname = o.type.name
            tt = tt_cache[(bundle, o.path_id)]
            if tname == "Shader":
                raw = o.get_raw_data()
                d = shader_detail(tt, len(raw))
                d.update({
                    "bundle": bundle,
                    "path_id": o.path_id,
                    "raw_sha256": hashlib.sha256(raw).hexdigest(),
                })
                shaders.append(d)
            elif tname == "Texture2D":
                img = tt.get("image data")
                textures.append({
                    "bundle": bundle,
                    "path_id": o.path_id,
                    "name": tt.get("m_Name"),
                    "width": tt.get("m_Width"),
                    "height": tt.get("m_Height"),
                    "format": fmt_texture_format(tt.get("m_TextureFormat")),
                    "format_value": tt.get("m_TextureFormat"),
                    "mip_count": tt.get("m_MipCount"),
                    "is_readable": tt.get("m_IsReadable"),
                    "complete_image_size": tt.get("m_CompleteImageSize"),
                    "inline_image_bytes": len(img) if isinstance(img, (bytes, bytearray)) else None,
                    "texture_dimension": tt.get("m_TextureDimension"),
                })
            elif tname == "Mesh":
                vd = tt.get("m_VertexData") or {}
                aabb = tt.get("m_LocalAABB") or {}
                meshes.append({
                    "bundle": bundle,
                    "path_id": o.path_id,
                    "name": tt.get("m_Name"),
                    "vertex_count": vd.get("m_VertexCount"),
                    "bounds": {
                        "center": vec3(aabb.get("m_Center")),
                        "extent": vec3(aabb.get("m_Extent")),
                    },
                })

    for bundle, env in envs.items():
        for o in env.objects:
            tt = tt_cache[(bundle, o.path_id)]
            tname = o.type.name

            if tname in ("Shader", "Texture2D", "Mesh"):
                continue

            if tname == "MeshFilter":
                pptr = index.resolve((tt.get("m_Mesh") or {}), bundle)
                key = (pptr["status"] if pptr else "null",
                       (pptr or {}).get("resolved_type"))
                mesh_filter_pptrs[str(key)] += 1
                continue

            if tname == "Material":
                sp = tt.get("m_SavedProperties") or {}
                colors = dict(sp.get("m_Colors") or [])
                texenvs = dict(sp.get("m_TexEnvs") or [])
                floats = dict(sp.get("m_Floats") or [])
                shader_pptr = index.resolve(tt.get("m_Shader") or {}, bundle)
                shader_obj = None
                if shader_pptr and shader_pptr.get("resolved"):
                    shader_obj = next(
                        (s for s in shaders
                         if s["bundle"] == shader_pptr["resolved_bundle"]
                         and s["path_id"] == shader_pptr["m_PathID"]), None)

                tex_env_out = {}
                for prop, envv in texenvs.items():
                    tex_env_out[prop] = index.resolve(
                        ((envv or {}).get("m_Texture") or {}), bundle)
                main_tex = tex_env_out.get("_MainTex")
                main_tex_obj = None
                if main_tex and main_tex.get("resolved"):
                    main_tex_obj = next(
                        (t for t in textures
                         if t["bundle"] == main_tex["resolved_bundle"]
                         and t["path_id"] == main_tex["m_PathID"]), None)

                queue = {
                    "custom_render_queue": tt.get("m_CustomRenderQueue"),
                    "shader_queue_tag": None,
                    "effective": None,
                    "source": "default(Geometry)",
                }
                passes_out = []
                if shader_obj:
                    first = (shader_obj["subshaders"] or [{}])[0]
                    qtag = first.get("queue")
                    queue["shader_queue_tag"] = qtag
                    if isinstance(qtag, str):
                        if qtag.lstrip("-").isdigit():
                            queue["effective"] = int(qtag)
                            queue["source"] = "shader QUEUE tag (numeric)"
                        elif qtag in QUEUE_NAMES:
                            queue["effective"] = QUEUE_NAMES[qtag]
                            queue["source"] = "shader QUEUE tag"
                    for si, ss in enumerate(shader_obj["subshaders"]):
                        for pi, pa in enumerate(ss["passes"]):
                            passes_out.append({
                                "subshader": si,
                                "pass": pi,
                                "srcBlend": pa["srcBlend"],
                                "dstBlend": pa["dstBlend"],
                                "srcBlendAlpha": pa["srcBlendAlpha"],
                                "dstBlendAlpha": pa["dstBlendAlpha"],
                                "blendOp": pa["blendOp"],
                                "colMask": pa["colMask"],
                                "zTest": pa["zTest"],
                                "zWrite": pa["zWrite"],
                            })
                crq = tt.get("m_CustomRenderQueue")
                if isinstance(crq, int) and crq >= 0:
                    queue["effective"] = crq
                    queue["source"] = "material m_CustomRenderQueue"

                col = colors.get("_Color") or {}
                materials.append({
                    "bundle": bundle,
                    "path_id": o.path_id,
                    "name": tt.get("m_Name"),
                    "shader": {
                        "pptr": shader_pptr,
                        "name": shader_obj["name"] if shader_obj else None,
                        "platforms": shader_obj["platforms"] if shader_obj else None,
                        "raw_size": shader_obj["raw_size"] if shader_obj else None,
                        "raw_sha256": shader_obj["raw_sha256"] if shader_obj else None,
                    },
                    "color": {
                        "r": col.get("r"), "g": col.get("g"),
                        "b": col.get("b"), "a": col.get("a"),
                    },
                    "main_tex": dict(main_tex or {}, texture=(
                        {
                            "name": main_tex_obj["name"],
                            "width": main_tex_obj["width"],
                            "height": main_tex_obj["height"],
                            "format": main_tex_obj["format"],
                        } if main_tex_obj else None)),
                    "tex_envs": tex_env_out,
                    "queue": queue,
                    "passes": passes_out,
                    "blend": [{
                        "pass": p["pass"], "srcBlend": p["srcBlend"],
                        "dstBlend": p["dstBlend"], "srcBlendAlpha": p["srcBlendAlpha"],
                        "dstBlendAlpha": p["dstBlendAlpha"], "blendOp": p["blendOp"],
                    } for p in passes_out],
                    "color_mask": [{
                        "pass": p["pass"], "colMask": p["colMask"],
                    } for p in passes_out],
                    "shader_keywords": tt.get("m_ShaderKeywords"),
                    "saved_props": {
                        "floats": floats,
                        "color_names": sorted(colors.keys()),
                        "tex_names": sorted(texenvs.keys()),
                    },
                })
                continue

            if tname != "MonoBehaviour":
                continue

            sp = tt.get("m_Script") or {}
            is_sd = "atlasAssets" in tt and "skeletonJSON" in tt
            is_atlas = "atlasFile" in tt and "materials" in tt
            if not (is_sd or is_atlas):
                continue

            if is_sd:
                atlas_refs = [index.resolve(x, bundle) for x in (tt.get("atlasAssets") or [])]
                skel_json = index.resolve(tt.get("skeletonJSON") or {}, bundle)
                ctrl = index.resolve(tt.get("controller") or {}, bundle)
                text_len = None
                if skel_json and skel_json.get("resolved"):
                    tgt = tt_cache.get((skel_json["resolved_bundle"],
                                        skel_json["m_PathID"])) or {}
                    script = tgt.get("m_Script")
                    if isinstance(script, (bytes, bytearray)):
                        text_len = len(script)
                    elif isinstance(script, str):
                        text_len = len(script.encode("utf-8", "replace"))
                skeletons.append({
                    "bundle": bundle,
                    "path_id": o.path_id,
                    "name": tt.get("m_Name"),
                    "script": index.resolve(sp, bundle),
                    "skeletonJSON": skel_json,
                    "skeletonJSON_text_bytes": text_len,
                    "atlasAssets": atlas_refs,
                    "controller": ctrl,
                    "all_pptr_resolved": bool(
                        skel_json and skel_json.get("resolved")
                        and all(x and x.get("resolved") for x in atlas_refs)),
                })
            else:
                mat_refs = [index.resolve(x, bundle) for x in (tt.get("materials") or [])]
                file_ref = index.resolve(tt.get("atlasFile") or {}, bundle)
                atlases.append({
                    "bundle": bundle,
                    "path_id": o.path_id,
                    "name": tt.get("m_Name"),
                    "script": index.resolve(sp, bundle),
                    "atlasFile": file_ref,
                    "materials": mat_refs,
                    "all_pptr_resolved": bool(
                        file_ref and file_ref.get("resolved")
                        and all(x and x.get("resolved") for x in mat_refs)),
                })

    return {
        "materials": materials,
        "textures": textures,
        "meshes": meshes,
        "skeletons": skeletons,
        "atlases": atlases,
        "shaders": shaders,
        "mesh_filter_pptrs": mesh_filter_pptrs,
    }


def summarize(inv):
    materials = inv["materials"]
    textures = inv["textures"]
    skeletons = inv["skeletons"]
    atlases = inv["atlases"]

    shader_names = collections.Counter(m["shader"]["name"] for m in materials)
    fmt_hist = collections.Counter(t["format"] for t in textures)
    sizes = collections.Counter("%sx%s" % (t["width"], t["height"]) for t in textures)

    shadow_prop_mats = sum(
        1 for m in materials
        if {"_ShadowOffset", "_ShadowColor", "_ShadowLerp"} &
        (set(m["saved_props"]["floats"]) | set(m["saved_props"]["color_names"])))
    fog_prop_mats = sum(
        1 for m in materials
        if {"_useFog", "_AMBIENT", "_FarFogColor", "_FarMinDistance",
            "_FarAddDistance", "_Use2DMask"} <=
        (set(m["saved_props"]["floats"]) | set(m["saved_props"]["color_names"])))
    maintex_unresolved = sum(
        1 for m in materials
        if not (m["main_tex"] or {}).get("resolved"))
    alpha_tex_null = sum(
        1 for m in materials
        if (m["tex_envs"].get("_AlphaTex") or {}).get("status") == "null")
    anim_tex_null = sum(
        1 for m in materials
        if (m["tex_envs"].get("_AnimTexture") or {}).get("status") == "null")

    flags = []
    # chibi 材质全部在 charactercommander 包里；按该包子集判断 shader/属性匹配，
    # 避免 resource_spine 的 Sprites/Default 等无关 shader 干扰结论。
    spine_mats = [m for m in materials if m["bundle"] == "charactercommander"]
    spine_shadow = sum(
        1 for m in spine_mats
        if {"_ShadowOffset", "_ShadowColor", "_ShadowLerp"} &
        (set(m["saved_props"]["floats"]) | set(m["saved_props"]["color_names"])))
    spine_fog = sum(
        1 for m in spine_mats
        if {"_useFog", "_AMBIENT", "_FarFogColor", "_FarMinDistance",
            "_FarAddDistance", "_Use2DMask"} <=
        (set(m["saved_props"]["floats"]) | set(m["saved_props"]["color_names"])))
    if spine_mats:
        shader_set = {m["shader"]["name"] for m in spine_mats}
        if spine_shadow == 0 and spine_fog == len(spine_mats) and \
                all("Shadow" in (n or "") for n in shader_set):
            flags.append(
                "chibi 材质属性集（%d/%d 含 _useFog/_AMBIENT/_FarFog*/_Use2DMask，"
                "0 个含 _Shadow*）与当前 shader %s 不匹配：材质是按基础 "
                "Spine/SkeletonGhost 制作的" % (spine_fog, len(spine_mats),
                                               sorted(shader_set, key=str)))
        else:
            flags.append(
                "chibi 材质属性集与 shader %s 一致（基础 Ghost：%d/%d 含 fog 属性，"
                "0 个含 _Shadow*）" % (sorted(shader_set, key=str), spine_fog,
                                      len(spine_mats)))
    if alpha_tex_null or anim_tex_null:
        flags.append(
            "_AlphaTex null %d/%d、_AnimTexture null %d/%d（两个 shader 都声明这两个"
            "属性；材质未设置，按 Unity 规则走 shader 默认纹理）"
            % (alpha_tex_null, len(materials), anim_tex_null, len(materials)))
    if not inv["meshes"]:
        flags.append("三个包内 Mesh 对象 = 0；Spine 网格由 SkeletonRenderer 运行时生成，"
                     "不存在包内 4 顶点矩形 Mesh")
    sd_bad = [s["name"] for s in skeletons if not s["all_pptr_resolved"]]
    at_bad = [x["name"] for x in atlases if not x["all_pptr_resolved"]]
    if sd_bad:
        flags.append("SkeletonDataAsset PPtr 未完全解析：%d 个（示例 %s）"
                     % (len(sd_bad), sd_bad[:3]))
    if at_bad:
        flags.append("AtlasAsset PPtr 未完全解析：%d 个（示例 %s）"
                     % (len(at_bad), at_bad[:3]))

    return {
        "shaders": inv["shaders"],
        "materials": {
            "count": len(materials),
            "distinct_shaders": dict(shader_names),
            "maintex_unresolved": maintex_unresolved,
            "alpha_tex_null": alpha_tex_null,
            "anim_tex_null": anim_tex_null,
            "shadow_prop_materials": shadow_prop_mats,
            "fog_prop_materials": fog_prop_mats,
        },
        "textures": {
            "count": len(textures),
            "formats": dict(fmt_hist),
            "sizes": dict(sizes),
        },
        "meshes": {
            "count": len(inv["meshes"]),
            "mesh_filter_pptrs": dict(inv["mesh_filter_pptrs"]),
            "note": "Spine 网格运行时生成；MeshFilter.m_Mesh 为 0 或外部引用",
        },
        "skeletons": {
            "count": len(skeletons),
            "all_resolved": sum(1 for s in skeletons if s["all_pptr_resolved"]),
            "unresolved": len(sd_bad),
        },
        "atlases": {
            "count": len(atlases),
            "all_resolved": sum(1 for x in atlases if x["all_pptr_resolved"]),
            "unresolved": len(at_bad),
        },
        "flags": flags,
    }


def main():
    index = ObjectIndex()
    envs = {}
    tt_cache = {}
    bundle_info = {}

    for bundle, path in BUNDLES:
        if not path.is_file():
            raise SystemExit("包不存在：%s" % path)
        env = UnityPy.load(str(path))
        envs[bundle] = env
        counts = collections.Counter(o.type.name for o in env.objects)
        bundle_info[bundle] = {
            "path": path.relative_to(ROOT).as_posix(),
            "size": path.stat().st_size,
            "object_counts": dict(sorted(counts.items())),
        }
        for o in env.objects:
            try:
                tt = o.read_typetree()
            except Exception:
                tt = {}
            tt_cache[(bundle, o.path_id)] = tt
            cls = None
            if o.type.name == "MonoBehaviour":
                sp = tt.get("m_Script") or {}
                cls = sp.get("m_ClassName")
            index.add(bundle, o, object_name(o, tt), cls)
        print("[load] %-28s %8d B  %s"
              % (bundle, bundle_info[bundle]["size"], dict(sorted(counts.items()))))

    inv = collect(index, envs, tt_cache, bundle_info)
    summary = summarize(inv)

    result = {
        "generated_by": "tools/audit_commander_chibi.py",
        "read_only": True,
        "bundles": bundle_info,
        "summary": summary,
        "materials": inv["materials"],
        "textures": inv["textures"],
        "meshes": inv["meshes"],
        "skeletons": inv["skeletons"],
        "atlases": inv["atlases"],
    }

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(result, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8")

    # ---- stdout 摘要 ----
    print()
    print("== 摘要 ==")
    print("materials=%d  shaders=%s"
          % (summary["materials"]["count"],
             summary["materials"]["distinct_shaders"]))
    print("  _MainTex unresolved=%d  _AlphaTex null=%d  _AnimTexture null=%d"
          % (summary["materials"]["maintex_unresolved"],
             summary["materials"]["alpha_tex_null"],
             summary["materials"]["anim_tex_null"]))
    print("  shadow-prop mats=%d  fog-prop mats=%d"
          % (summary["materials"]["shadow_prop_materials"],
             summary["materials"]["fog_prop_materials"]))
    print("textures=%d  formats=%s  sizes=%s"
          % (summary["textures"]["count"],
             summary["textures"]["formats"],
             summary["textures"]["sizes"]))
    print("meshes=%d  mesh_filter_pptrs=%s"
          % (summary["meshes"]["count"],
             summary["meshes"]["mesh_filter_pptrs"]))
    print("skeletons=%d (all_resolved=%d)  atlases=%d (all_resolved=%d)"
          % (summary["skeletons"]["count"],
             summary["skeletons"]["all_resolved"],
             summary["atlases"]["count"],
             summary["atlases"]["all_resolved"]))
    for fl in summary["flags"]:
        print("  * %s" % fl)
    print("写出 %s" % OUT_PATH)


if __name__ == "__main__":
    main()
