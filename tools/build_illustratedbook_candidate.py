"""Copy/read back the 190333 illustrated-book baseline as an offline test candidate.

The merged 190333 baseline already contains 52 active patch scripts, including
3060/IllustratedBookData and 3060/IllustratedBook506 (path IDs 1580001/1580002).
The old 3050/AVGPicController container is retained byte-exact (6,835 B) without
being mounted in PatchList.  No new paths or audio rows are added here; inputs
are never opened for writing.
"""
import argparse
import hashlib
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
BASE_VERSION = "190333"
BASE_ACTIVE = 52
BASE_CONTAINERS = 622
BASE_OBJECTS = 623
BASE_PATHS = 99224
BASE_AUDIO = 987
AVG_OLD = "3050/AVGPicController"
AVG_OLD_SIZE = 6835
AVG_OLD_SHA256 = "b444094965d443249d77afb33089618c98bbfa8ff820a312455b7f61db0db7de"
ILLUSTRATION_CODES = {"3060/IllustratedBookData": 592184, "3060/IllustratedBook506": 592185}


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
    check(len(result) == len(set(result)) == BASE_ACTIVE, "duplicate or missing patch")
    return result


def ab_info(env):
    obj, = (o for o in env.objects if o.type.name == "AssetBundle")
    check(int(obj.assets_file.target_platform) == 13, "not Android")
    return obj, obj.read()


def build_lua(before, dst, meta):
    env = UnityPy.load(before)
    originals = active(env)
    check(len(originals) == BASE_ACTIVE and set(originals) == set(meta["active3060"]),
          "190333 active set")
    for key in originals:
        check(digest(raw(env, key)) == meta["active3060"][key]["sha256"], key)
    check(set(EXTRA) <= set(originals), "missing illustrated-book scripts")
    check(AVG_OLD not in originals, "old AVGPic must not be active")
    old_avg = raw(env, AVG_OLD)
    check(len(old_avg) == AVG_OLD_SIZE and digest(old_avg) == AVG_OLD_SHA256,
          "old AVGPic container changed")
    old_objects = {o.path_id: digest(o.get_raw_data()) for o in env.objects}
    old_links = {k: o.path_id for k, o in env.container.items()}
    patchlist = raw(env, "PatchList")
    for name in EXTRA:
        marker = f'table.insert(patch3060, "{name}");'.encode()
        check(patchlist.count(marker) == 1, "patchlist illustration mount " + name)
    check(b'table.insert(patch3060, "3050/AVGPicController");' not in patchlist,
          "old AVGPic mount must be removed")
    obj, ab = ab_info(env)
    check(len(old_links) == len(ab.m_Container) == len(ab.m_PreloadTable) == BASE_CONTAINERS,
          "baseline containers")
    check(len(env.objects) == BASE_OBJECTS, "baseline objects")
    for index, name in enumerate(EXTRA, 1):
        pid = old_links[path(name)]
        check(pid == 1580000 + index, "illustration path id " + name)
        source = (PATCHES / (name.split("/")[-1] + ".lua")).read_bytes()
        check(raw(env, name) == source, name + " source mismatch")
    dst.write_bytes(before)
    # Only the bytes read back from disk are accepted below.
    check_env = UnityPy.load(dst.read_bytes())
    _, result_ab = ab_info(check_env)
    changes = {o.path_id for o in check_env.objects if o.path_id in old_objects and
               digest(o.get_raw_data()) != old_objects[o.path_id]}
    check(not changes, "unexpected original object changes")
    links = {k: o.path_id for k, o in check_env.container.items()}
    check(len(links) == len(result_ab.m_Container) == len(result_ab.m_PreloadTable) == BASE_CONTAINERS,
          "container")
    check(len(check_env.objects) == BASE_OBJECTS and links == old_links, "old path moved")
    for k, ref in result_ab.m_Container:
        check(ref.preloadSize == 1 and result_ab.m_PreloadTable[ref.preloadIndex].m_PathID ==
              links[k] == ref.asset.m_PathID, k)
    check(active(check_env) == originals, "patch order")
    for name in originals:
        check(raw(check_env, name) == raw(env, name), name)
    return {"objects": BASE_OBJECTS, "containers": len(links), "unchanged_active": BASE_ACTIVE,
            "patchlist_sha256": digest(patchlist),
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
    check(cfg.sc["resVison"] == BASE_VERSION and row["fileHash"] == file_hash(before)
          and row["sizeOriginal"] == row["sizeCompress"] == len(before), "wrong base")
    result = build_lua(before, out / (AB + ".ab"), json.loads((build_dir / "manifest.json").read_bytes()))
    buf = (out / (AB + ".ab")).read_bytes()
    for link in [out / original_name, android / original_name, android / (AB + ".ab")]:
        link.write_bytes(buf)
        check(link.read_bytes() == buf, "alias")
    rows = row["assetAllRes"]
    check(len(rows) == BASE_CONTAINERS, "assetAllRes rows")
    by_path = {r["pathKey"]: r for r in rows}
    for name in EXTRA:
        key = "Assets/Resources/DaBao/LuaPatch/" + name + ".lua.txt"
        expected = dict(pathKey=key, resName=Path(name).name + ".lua.txt", abName=AB,
                        prefabName="", hashCode=ILLUSTRATION_CODES[name],
                        packing=False, hasCodes=[])
        check(by_path.get(key) == expected, "illustrated path row " + name)
    check(len(cfg.paths) == BASE_PATHS and len(cfg.lists["bytes"]) == BASE_AUDIO,
          "baseline path/audio counts")
    sha1 = file_hash(buf)
    check(sha1 == row["fileHash"] and len(buf) == row["sizeOriginal"], "bundle mismatch")
    cfg.sc["resVison"] = TEST_VERSION
    model = cfg.model()
    check(len(model) == cfg.offset, "unexpected model growth")
    cfg.obj.set_raw_data(model + cfg.tail)
    config_file = out / "ResConfigLocal"
    config_file.write_bytes(cfg.env.file.save(packer="lz4"))
    after = Manifest(config_file.read_bytes())
    check(after.obj.get_raw_data() == model + cfg.tail and after.tail == cfg.tail, "tail corruption")
    check(after.lists == cfg.lists and after.sc == cfg.sc and after.enc == cfg.enc, "resdata drift")
    check(after.codes == cfg.codes and after.paths == cfg.paths, "resource index drift")
    result.update(base=BASE_VERSION, resVison=TEST_VERSION, release=False, base_sha256=digest(before),
                  fileHash=sha1, sizeOriginal=len(buf), sizeCompress=len(buf),
                  tail_bytes=len(after.tail), tail_sha256=digest(after.tail), model_delta=0,
                  new_paths=[], audio_rows=len(after.lists["bytes"]),
                  files={Path(AB + ".ab").name: digest(buf), original_name: digest(buf),
                         config_file.name: digest(config_file.read_bytes())})
    (out / "manifest.json").write_bytes(json.dumps(result, ensure_ascii=False, indent=2).encode())
    print("PASS 52 active (2 illustrated scripts present, old AVGPic retained), 622 links, 623 objects")
    print("ResConfigLocal", TEST_VERSION, "model growth 0, tail", len(after.tail),
          "audio", len(after.lists["bytes"]))
    print(result["files"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("build_dir", type=Path)
    build(ap.parse_args().build_dir)
