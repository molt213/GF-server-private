"""Resolve the 190325 Live2D prefab dependencies from the actual Unity containers."""
from collections import defaultdict
import gc

import UnityPy

from avg_preload import require


def read_bundle(config, files, name):
    env = UnityPy.load(files[name].read_bytes())
    asset, = env.assets
    ab, = (o.read() for o in asset.objects.values() if o.type.name == "AssetBundle")
    rows = defaultdict(list)
    for row in config.bundles[name]["assetAllRes"]:
        rows[row["pathKey"].lower()].append(row)
    index = {}
    for path, info in ab.m_Container:
        if path in rows:
            index[info.asset.m_PathID] = rows[path][0]
    return asset, ab, rows, index


def external(asset, fid):
    require(0 < fid <= len(asset.externals), asset.name)
    return asset.externals[fid - 1].path.split("/")[-1].lower()


def shared_assets(config, files):
    # LoadABObject only expands the top-level list. Resolve the actual shader
    # pointer on every material, even if another material already uses its CAB.
    shared = {}
    for name in ("asset_shader", "asset_otherres", "asset_assetother", "asset_particlesother"):
        asset, _, _, index = read_bundle(config, files, name)
        shared[asset.name.lower()] = (asset, index)
    return shared


def dependencies(shared, cab, pid):
    material, index = shared[cab]
    item = index[pid]
    obj = material.objects[pid]
    codes = {item["hashCode"]}
    if obj.type.name == "Material":
        data = obj.read_typetree()
        refs = [data["m_Shader"]] + [v["m_Texture"] for _, v in data["m_SavedProperties"]["m_TexEnvs"]]
        for ref in refs:
            fid, target = ref["m_FileID"], ref["m_PathID"]
            if not target:
                continue
            if fid:
                source, by_id = shared[external(material, fid)]
                require(target in source.objects, item["pathKey"])
                codes.add(by_id[target]["hashCode"])
            else:
                require(target in material.objects, item["pathKey"])
                if target in index:
                    codes.add(index[target]["hashCode"])
                else:
                    # Particle shaders embedded in the material CAB have no catalog key.
                    require(material.objects[target].type.name == "Shader", item["pathKey"])
    return codes


def scan(config, files):
    shared = shared_assets(config, files)
    cubism = {(cab, pid) for cab, (_, index) in shared.items()
              for pid, r in index.items() if "/Cubism/" in r["pathKey"]}
    require(len(cubism) == 10, "Cubism materials and global mask")
    seen, updates, wrappers = set(), {}, set()
    for i, name in enumerate(files):
        if i % 40 == 0:
            gc.collect()
        asset, ab, rows, index = read_bundle(config, files, name)
        for path, info in ab.m_Container:
            if not path.endswith(".prefab"):
                continue
            start, size = info.preloadIndex, info.preloadSize
            require(0 <= start <= start + size <= len(ab.m_PreloadTable), path)
            segment = ab.m_PreloadTable[start:start + size]
            refs = {(external(asset, p.m_FileID), p.m_PathID) for p in segment if p.m_FileID}
            model = "/live2dnew/" in path or name.startswith("live2dnew_") or bool(refs & cubism)
            if not model and "live2d" not in path:
                continue
            require(rows[path] and not info.asset.m_FileID and info.asset.m_PathID in asset.objects, path)
            outside = set()
            for cab, pid in refs:
                outside.update(dependencies(shared, cab, pid))
            if not model:
                for row in rows[path]:
                    original = row["hasCodes"]
                    # Six snow effects carry a stale shader number. Their
                    # material has a local shader, verified above, not an external key.
                    if 413784 in original:
                        require(413784 not in config.codes and 421576 in outside
                                and set(original) == outside | {413784, 422950}, path)
                        original.remove(413784)
                        wrappers.add(row["hashCode"])
                    require(outside <= set(original) <= config.codes.keys(), path)
                continue
            require(refs <= cubism and {431720, 431722} <= outside, path)
            local = {p.m_PathID for p in segment if not p.m_FileID and p.m_PathID}
            require(info.asset.m_PathID in local and local <= asset.objects.keys(), path)
            local.remove(info.asset.m_PathID)
            meshes = [asset.objects[pid] for pid in local if asset.objects[pid].type.name == "MeshRenderer"]
            require(meshes, path)
            for mesh in meshes:
                for ptr in mesh.read_typetree()["m_Materials"]:
                    require((external(asset, ptr["m_FileID"]), ptr["m_PathID"]) in refs, path)
            inside = {index[pid]["hashCode"] for pid in local if pid in index}
            require(inside and not inside & outside, path)
            codes = [431720] + sorted(outside - {431720}) + sorted(inside)
            for row in rows[path]:
                key, original = row["pathKey"], row["hasCodes"]
                require(key not in seen and row["hashCode"] not in codes, key)
                seen.add(key)
                if row["hashCode"] in (204990, 206806):  # native HK433 8502
                    require(sorted(original) == sorted(codes), key)
                if outside - set(original):
                    # Empty rows use shader -> materials/mask -> local assets.
                    # Preserve the native order of any already present entries.
                    missing = [code for code in codes if code not in original]
                    original.extend(missing)
                    updates[key] = original
                require(set(codes) <= set(original) <= config.codes.keys()
                        and len(set(original)) == len(original), key)
    expected = {r["pathKey"] for r in config.codes.values()
                if "/live2dnew/" in r["pathKey"].lower() and r["pathKey"].lower().endswith(".prefab")}
    require(len(files) == 6321 and seen == expected and len(seen) == 449, "model coverage")
    require(wrappers == {190820, 180446, 192252, 196874, 208006, 178936}, "particle wrappers")
    return updates


def kalina_paths(config):
    # The 5014 code and Live2DModelController.live2DPath use NPC_Kalina.
    # Keep the old spelling too: the Unity container folds case, ResData does not.
    added = []
    for entry, model in ((580083, 583433), (580084, 582551), (580085, 583640), (580086, 582208)):
        for code in (entry, model):
            row = config.codes[code]
            key = row["pathKey"].replace("/Npc_kalina_", "/NPC_Kalina_")
            new = 592282 + len(added)
            require(key not in config.paths and new not in config.codes and
                    key.lower() == row["pathKey"].lower(), key)
            alias = dict(row, pathKey=key, hashCode=new, hasCodes=list(row["hasCodes"]))
            config.bundles[row["abName"]]["assetAllRes"].append(alias)
            added.append(alias)
    return added
