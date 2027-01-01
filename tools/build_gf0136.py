"""Build 动态立绘补全包 from the unissued 动态立绘基础包 or 剧情与人形资源基线 overlay. No deployment."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

import UnityPy
import avg_preload as avg
import live2d_preload
import patch_cdn_lua as patch
import trim_manifest as tm

ROOT = Path(__file__).resolve().parents[1]
GF0136 = "5270d060d51bd40a24b2c6820a690e679dbd86642104af82d1b5aaed9fbfa62d"
GF0130 = "fe4a704423b1bbfd3581c2ad02b88ebf64e7f4e07b9dd8f6c2964ff3e377ff6b"
OLD_CONFIG = "f95aba0f145f9a0c076b29adaee84f7efa731dfebed7de637b19d0a9487fd7f7"
SPINE = "Assets/Resources/DaBao/Spine/M1895.prefab"
CODES = [414034, 466904, 466906, 414036, 414038, 466908, 466910,
         466912, 466914, 414066, 414040, 414042, 414044, 414046]
SOURCES = {"3060/ConnectionController": "docs/patches/connection_3060.lua",
           "3010/AppstoreLog": "docs/patches/appstorelog_3010.lua"}
ZIP_NAME = "GF-0137-190325.zip"
CDN = "gfserver/data/cdn/"
require = avg.require


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def old_prefab(path):
    require(digest(path) == OLD_CONFIG, "expected verified 190110 trimmed config")
    raw = patch.find_resdata(UnityPy.load(path.read_bytes())).get_raw_data()
    head, sc, lists, enc, end = tm.parse(raw)
    require(sc["resVison"] == "190110" and tm.serialize(head, sc, lists, enc) == raw[:end], "old config")
    row, = [r for group in ("Base", "Add") for b in lists[group]
            for r in b["assetAllRes"] if r["pathKey"] == SPINE]
    require(row == dict(pathKey=SPINE, resName="M1895.prefab", abName="resource_spine",
                        hashCode=203576, prefabName="", packing=False, hasCodes=CODES), "old M1895")
    return row


def lua(env, key):
    return patch.xor_stream(env.container[key].read().m_Script.encode("utf8", "surrogateescape"))


def build(base, old, out, cdn):
    require(not out.exists() or not any(out.iterdir()), "output must be empty")
    index = base / "manifest.json"
    parent = digest(index)
    require(parent in (GF0136, GF0130), "unexpected candidate input")
    meta = json.loads(index.read_bytes())
    for name, expected in meta["files"].items():
        require(digest(base / name) == expected, name)
    bundle, = [name for name in meta["files"] if name.endswith("asset_textlpatch.ab")]
    trial = meta["trial"]
    with zipfile.ZipFile(base / trial["path"]) as src:
        packed = src.read(CDN + "ResConfigLocal")
        script_ab = src.read(CDN + "android3060/" + bundle)
        require(packed == (base / "ResConfigLocal").read_bytes()
                and script_ab == (base / bundle).read_bytes(), "trial/loose mismatch")
    config = avg.Manifest(packed)
    require(config.sc["resVison"] == "190325" and not meta["applied"], "candidate only")
    # 414066 was already absent from the 190110 catalog. Preserve M1895's
    # verified record without inventing a key for the embedded shader.
    require(set(CODES) - config.codes.keys() == {414066}, "changed shared references")
    row = old_prefab(old)
    if parent == GF0130:
        require(203576 not in config.codes and SPINE not in config.paths, "duplicate prefab")
        config.bundles["resource_spine"]["assetAllRes"].append(row)
        meta["new_paths"].append(row)
    else:
        require(config.codes[203576] == row and len(meta["live2d_preloads"]) == 16, "GF-0136")
    preloads = meta.setdefault("live2d_preloads", {})
    changes = live2d_preload.scan(config, avg.bundle_files(config, base, cdn))
    require(len(changes) == (21 if parent == GF0136 else 37), "unexpected repair count")
    preloads.update(changes)
    aliases = live2d_preload.kalina_paths(config)
    meta["new_paths"].extend(aliases)
    preloads.update({r["pathKey"]: r["hasCodes"] for r in aliases if r["hasCodes"]})
    env = UnityPy.load(script_ab)
    scripts = {}
    changed = 0
    for slot, source in SOURCES.items():
        item = meta["active3060"][slot]
        key = item["container"]
        require(hashlib.sha256(lua(env, key)).hexdigest() == item["sha256"], slot)
        obj = env.container[key].deref()
        asset = obj.read()
        data = (ROOT / source).read_bytes()
        if data != lua(env, key):
            asset.m_Script = patch.xor_stream(data).decode("utf8", "surrogateescape")
            asset.save()
            changed += 1
        item["sha256"] = meta["source_files"][source] = digest(ROOT / source)
        scripts[key] = dict(file=source, bytes=len(data), sha256=item["sha256"], path_id=obj.path_id)
    require(changed == (1 if parent == GF0136 else 2), "wrong Lua delta")
    out.mkdir(parents=True, exist_ok=True)
    ab = out / bundle
    ab.write_bytes(env.file.save(packer="lz4"))
    after = UnityPy.load(ab.read_bytes())
    require(all(lua(after, k) == (ROOT / v["file"]).read_bytes() for k, v in scripts.items()), "Lua")
    digest_ab = tm.sha1_dashed(str(ab))
    fields = dict(fileHash=digest_ab, fileHashs=[digest_ab], sizeOriginal=ab.stat().st_size,
                  sizeCompress=ab.stat().st_size, crc=0)
    config.bundles["asset_textlpatch"].update(fields)
    expected_data = config.model() + config.tail
    config.obj.set_raw_data(expected_data)
    (out / "ResConfigLocal").write_bytes(config.env.file.save(packer="lz4"))
    check = avg.Manifest((out / "ResConfigLocal").read_bytes())
    require(check.obj.get_raw_data() == expected_data and check.tail == config.tail, "ResData")
    require(check.codes[203576] == row and len(check.paths) == len(check.codes) == 99329, "index")
    require(len(preloads) == 41 and all(check.paths[k]["hasCodes"] == v and
            set(v) <= check.codes.keys() for k, v in preloads.items()), "preload readback")

    # Preserve the 13 unchanged trial entries, including the unmodified audio
    # index from 剧情与人形资源基线. Never source any server file from the working tree.
    replace = {CDN + "ResConfigLocal": out / "ResConfigLocal", CDN + "android3060/" + bundle: ab}
    entries = {}
    with zipfile.ZipFile(base / trial["path"]) as src, zipfile.ZipFile(out / ZIP_NAME, "x") as dst:
        require(len(src.infolist()) == 15 and set(src.namelist()) == set(trial["entries"]), "trial layout")
        for key in sorted(src.namelist()):
            if key in replace:
                data = replace[key].read_bytes()
            else:
                data = src.read(key)
                require(hashlib.sha256(data).hexdigest() == trial["entries"][key]["sha256"], key)
            info = zipfile.ZipInfo(key, (2026, 12, 30, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            dst.writestr(info, data)
            entries[key] = dict(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    with zipfile.ZipFile(out / ZIP_NAME) as archive:
        require(archive.testzip() is None and set(archive.namelist()) == entries.keys(), "zip verification")
    files = {}
    for name in meta["files"]:
        if name == trial["path"]:
            name = ZIP_NAME
        elif name not in (bundle, "ResConfigLocal"):
            (out / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(base / name, out / name)
        files[name] = digest(out / name)
    meta["changed_bundles"]["asset_textlpatch"] = fields
    meta.update(files=files, sizes={k: (out / k).stat().st_size for k in files},
                scripts=scripts, objects_changed=changed, parent_candidate_sha256=parent)
    trial.update(path=ZIP_NAME, entries=entries, size=meta["sizes"][ZIP_NAME], sha256=files[ZIP_NAME])
    (out / "manifest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf8", newline="\n")
    for key in ("ResConfigLocal", bundle, ZIP_NAME, "manifest.json"):
        print(key, digest(out / key))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("old", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("cdn", type=Path)
    args = parser.parse_args()
    build(args.base, args.old, args.output, args.cdn)
