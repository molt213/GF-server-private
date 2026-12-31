"""Build an offline illustrated book candidate. Inputs are never opened for writing."""
import argparse
import copy
import json
from pathlib import Path

from lupa.lua53 import LuaRuntime
import UnityPy
from avg_preload import Manifest
import patch_cdn_lua as codec
import trim_manifest as tm

from gen_illustratedbook_data import check, digest, file_hash, PATCHES, ROOT

EXTRA = ["3060/IllustratedBookData", "3060/IllustratedBook506"]
PREFIX = "assets/resources/dabao/luapatch/"
AB = "asset_textlpatch"
TEST_VERSION = "915801"


def path(name):
    return PREFIX + name.lower() + ".lua.txt"


def raw(env, name):
    script = env.container[path(name)].read().m_Script
    return codec.xor_stream(script.encode("utf8", "surrogateescape"))


def active(env):
    vm = LuaRuntime(register_eval=False, register_builtins=False)
    names = vm.execute("""
        assert(_VERSION == 'Lua 5.3')
        local env = {table=table, print=function() end, CS={UnityEngine={GameObject={Find=function() end}}}}
        assert(load(...,"@PatchList","t",env))()
        return env.patch3060
    """, raw(env, "PatchList"))
    result = list(names.values())
    check(len(result) == len(set(result)), "duplicate patch")
    return result


def ab_info(env):
    obj, = (o for o in env.objects if o.type.name == "AssetBundle")
    check(int(obj.assets_file.target_platform) == 13, "not Android")
    return obj, obj.read()


def write_text(node, text, name):
    asset = node.read()
    asset.m_Name = name.split("/")[-1] + ".lua"
    asset.m_Script = codec.xor_stream(text).decode("utf8", "surrogateescape")
    asset.save()


def build_lua(before, dst, meta):
    env = UnityPy.load(before)
    originals = active(env)
    check(len(originals) == 51 and set(originals) == set(meta["active3060"]), "190325 active set")
    for key in originals:
        check(digest(raw(env, key)) == meta["active3060"][key]["sha256"], key)
    old_objects = {o.path_id: digest(o.get_raw_data()) for o in env.objects}
    old_links = {k: o.path_id for k, o in env.container.items()}
    patchlist = raw(env, "PatchList")
    marker = b'table.insert(patch3060, "3020/CommonCombatSettlementController");'
    check(patchlist.count(marker) == 1, "patchlist anchor")
    lines = [f'table.insert(patch3060, "{name}");'.encode() for name in EXTRA]
    new_list = patchlist.replace(marker, b"\r\n".join([marker] + lines))
    obj, ab = ab_info(env)
    pl = obj.assets_file.objects[old_links[path("PatchList")]]
    write_text(pl, new_list, "PatchList")
    sources = {"PatchList": new_list}
    check(len(old_links) == len(ab.m_Container) == len(ab.m_PreloadTable) == 620, "baseline")
    pointer = ab.m_PreloadTable[0]
    info = ab.m_Container[0][1]
    for index, name in enumerate(EXTRA, 1):
        check(path(name) not in old_links, name)
        clone = copy.copy(pl)
        clone.path_id = 1580000 + index
        check(clone.path_id not in obj.assets_file.objects, "object id in use")
        obj.assets_file.objects[clone.path_id] = clone
        sources[name] = (PATCHES / (name.split("/")[-1] + ".lua")).read_bytes()
        write_text(clone, sources[name], name)
        ptr = type(pointer)(m_FileID=0, m_PathID=clone.path_id, assetsfile=obj.assets_file)
        entry = type(info)(asset=ptr, preloadIndex=len(ab.m_PreloadTable), preloadSize=1)
        ab.m_PreloadTable.append(ptr)
        ab.m_Container.append((path(name), entry))
    ab.m_Container.sort(key=lambda pair: pair[0])
    ab.save()
    dst.write_bytes(env.file.save(packer="lz4"))
    # Only the bytes read back from disk are accepted below.
    check_env = UnityPy.load(dst.read_bytes())
    _, result = ab_info(check_env)
    changes = {o.path_id for o in check_env.objects if o.path_id in old_objects and
               digest(o.get_raw_data()) != old_objects[o.path_id]}
    check(changes == {obj.path_id, pl.path_id}, "unexpected original object changes")
    links = {k: o.path_id for k, o in check_env.container.items()}
    check(len(links) == len(result.m_Container) == len(result.m_PreloadTable) == 622, "container")
    check(len(check_env.objects) == 623 and all(links[k] == v for k, v in old_links.items()),
          "old path moved")
    for k, ref in result.m_Container:
        check(ref.preloadSize == 1 and result.m_PreloadTable[ref.preloadIndex].m_PathID ==
              links[k] == ref.asset.m_PathID, k)
    check(active(check_env) == originals + EXTRA, "patch order")
    for name, buf in sources.items():
        check(raw(check_env, name) == buf, name + " byte comparison")
    for name in originals:
        check(digest(raw(check_env, name)) == meta["active3060"][name]["sha256"], name)
    return {"objects": 623, "containers": len(links), "unchanged_active": 51,
            "patchlist_sha256": digest(new_list),
            "active3060": {k: {"container": path(k), "path_id": links[path(k)],
                               "sha256": digest(raw(check_env, k))} for k in active(check_env)}}


def build(build_dir):
    out = ROOT / "candidate"
    android = out / "android3060"
    android.mkdir(parents=True, exist_ok=True)
    cfg = Manifest((build_dir / "ResConfigLocal").read_bytes())
    row = cfg.bundles[AB]
    original_name = row["resname"] + ".ab"
    before = (build_dir / original_name).read_bytes()
    check(before == (build_dir / "android3060" / original_name).read_bytes(), "baseline aliases")
    check(cfg.sc["resVison"] == "190325" and row["fileHash"] == file_hash(before)
          and row["sizeOriginal"] == row["sizeCompress"] == len(before), "wrong base")
    dst = out / (AB + ".ab")
    result = build_lua(before, dst, json.loads((build_dir / "manifest.json").read_bytes()))
    buf = dst.read_bytes()
    for link in [out / original_name, android / original_name, android / dst.name]:
        link.write_bytes(buf)
        check(link.read_bytes() == buf, "alias")
    # ResData has an opaque tail. Compute the exact permitted growth independently.
    rows = row["assetAllRes"]
    prev = len(rows)
    code = max(cfg.codes)
    writer = tm.W()
    for i, name in enumerate(EXTRA, 1):
        added = dict(pathKey="Assets/Resources/DaBao/LuaPatch/" + name + ".lua.txt",
                     resName=Path(name).name + ".lua.txt", abName=AB, prefabName="",
                     hashCode=code+i, packing=False, hasCodes=[])
        check(added["pathKey"] not in cfg.paths, "duplicate resource")
        rows.append(added)
        tm.write_resdata_item(writer, added)
    check(len(writer.b) % 4 == 0, "new rows not aligned")
    sha1 = file_hash(buf)
    row.update(fileHash=sha1, fileHashs=[sha1], sizeOriginal=len(buf), sizeCompress=len(buf), crc=0)
    cfg.sc["resVison"] = TEST_VERSION
    model = cfg.model()
    check(len(model) == cfg.offset + len(writer.b), "unexpected tail offset")
    cfg.obj.set_raw_data(model + cfg.tail)
    config_file = out / "ResConfigLocal"
    config_file.write_bytes(cfg.env.file.save(packer="lz4"))
    after = Manifest(config_file.read_bytes())
    check(after.obj.get_raw_data() == model + cfg.tail and after.tail == cfg.tail, "tail corruption")
    check(after.lists == cfg.lists and after.sc == cfg.sc and after.enc == cfg.enc, "resdata drift")
    check(len(after.codes) == len(cfg.codes)+2 and all(after.codes[k] == v for k,v in cfg.codes.items()),
          "changed preload links")
    check(all(after.paths[r["pathKey"]] == r for r in rows[prev:]), "new path index")
    result.update(base="190325", resVison=TEST_VERSION, release=False, base_sha256=digest(before),
                  fileHash=sha1, sizeOriginal=len(buf), sizeCompress=len(buf),
                  tail_bytes=len(after.tail), tail_sha256=digest(after.tail), model_delta=len(writer.b),
                  new_paths=rows[prev:], audio_rows=len(after.lists["bytes"]),
                  files={dst.name:digest(buf), original_name:digest(buf),
                         config_file.name:digest(config_file.read_bytes())})
    (out / "manifest.json").write_bytes(json.dumps(result, ensure_ascii=False, indent=2).encode())
    print("PASS 51 unchanged + 2 byte-exact new scripts, PatchList, 622 links, 623 objects")
    print("ResConfigLocal", TEST_VERSION, "model growth", len(writer.b), "tail", len(after.tail))
    print(result["files"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("build_dir", type=Path)
    build(ap.parse_args().build_dir)
