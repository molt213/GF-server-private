"""Read-only AVG preload audit: python tools/avg_preload.py BUILD CDN [--base BUILD].

BUILD contains ResConfigLocal and the local overlay, CDN the other android3060
bundles. The packer can call Manifest.updated() for a new ResConfigLocal blob.
No filename normalization, fallback by Sprite name, or writes to source assets.
"""
import argparse
from collections import defaultdict
import hashlib
from pathlib import Path

import UnityPy

import patch_cdn_lua as patch
import trim_manifest as tm

ANNIVERSARY = "assets/resources/dabao/avgtxt/anniversary/104.txt"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(rows, key):
    index = {}
    for row in rows:
        value = row[key]
        require(value not in index, f"duplicate {key}: {value}")
        index[value] = row
    return index


def anniversary_bundle(blob):
    """Correct the two actor tokens in the original 506 script. Reject upstream drift."""
    env = UnityPy.load(blob)
    item = env.container[ANNIVERSARY].read()
    text = item.m_Script
    require(hashlib.sha256(text.encode()).hexdigest() ==
            "e88f22c93b6bede7135ed2a1119b07498404a9e165e5d44c8f56da25dd13124b",
            "review the changed anniversary/104 script before patching")
    lines = text.splitlines(keepends=True)
    require(len(lines) == 2 and all(line.startswith("G36C(7)<Speaker>") for line in lines),
            "unexpected anniversary actors")
    item.m_Script = "".join(line.replace("G36C(7)", "G36CMod(7)", 1) for line in lines)
    item.save()
    return env.file.save(packer="lz4")


class Manifest:
    def __init__(self, blob):
        self.env = UnityPy.load(blob)
        self.obj = patch.find_resdata(self.env)
        raw = self.obj.get_raw_data()
        self.head, self.sc, self.lists, self.enc, self.offset = tm.parse(raw)
        self.tail = raw[self.offset:]
        require(self.offset > 0 and self.tail and self.model() == raw[:self.offset],
                "invalid ResData prefix or empty tail")
        # Independently traverse the Unity type tree through tips and prefabVision.
        tree = self.obj.read_typetree()
        require(tree["m_Name"] == "ResData" and tree["resVison"] == self.sc["resVison"]
                and tree["tips"] and tree["prefabVision"], "incomplete ResData type tree")
        for group in ("Base", "Add"):
            records = tree[group + "AssetBundles"]
            rows = self.lists[group]
            require(len(rows) == len(records) and all(
                row == {k: record[k] for k in row} for row, record in zip(rows, records)
            ), f"{group} failed independent parse")
        self.bundles = unique(self.lists["Base"] + self.lists["Add"], "assetBundleName")
        rows = [r for group in ("passivity", "Base", "Add", "JP", "CN")
                for b in self.lists[group] for r in b["assetAllRes"]]
        self.codes = unique(rows, "hashCode")
        self.paths = unique(rows, "pathKey")

    def model(self):
        return tm.serialize(self.head, self.sc, self.lists, self.enc)

    def apply(self, plan, lua_path, version, textavg_path=None):
        """Apply the preload additions and the supplied bundle/version fields in memory."""
        for key, additions in plan.items():
            row = self.paths[key]
            for code in additions:
                require(code > 0 and code in self.codes and code not in row["hasCodes"],
                        f"invalid addition {key} {code}")
                row["hasCodes"].append(code)
        for name, path in (("asset_textlpatch", lua_path), ("asset_textavg", textavg_path)):
            if path is not None:
                digest = tm.sha1_dashed(str(path))
                size = path.stat().st_size
                self.bundles[name].update(fileHash=digest, fileHashs=[digest],
                                          sizeCompress=size, sizeOriginal=size, crc=0)
        self.sc["resVison"] = str(version)
        model = self.model()
        # hasCodes is an aligned vector of int32. Both version strings have the
        # same encoded size. No other change may move the opaque tail.
        delta = 4 * sum(map(len, plan.values()))
        require(len(model) == self.offset + delta, "unexpected ResData size delta")
        return model + self.tail

    def updated(self, slots, lua_path, version, textavg_path=None):
        plan = additions(self, slots)
        expected = self.apply(plan, lua_path, version, textavg_path)
        self.obj.set_raw_data(expected)
        blob = self.env.file.save(packer="lz4")
        check = Manifest(blob)
        require(check.obj.get_raw_data() == expected and check.tail == self.tail,
                "ResData or tail changed on repack")
        require(not additions(check, slots), "preload repair incomplete")
        return blob


def bundle_files(manifest, build, cdn):
    """Bind by exact byte length and SHA-1, including bundles with multiple disk aliases."""
    by_size = defaultdict(list)
    for directory in (build, build / "android3060", cdn):
        for path in directory.glob("*.ab"):
            by_size[path.stat().st_size].append(path)
    files = {}
    for name, bundle in manifest.bundles.items():
        size, digest = bundle["sizeOriginal"], bundle["fileHash"]
        require(size == bundle["sizeCompress"] and bundle["fileHashs"] == [digest],
                f"{name}: inconsistent size or digest fields")
        for path in by_size[size]:
            if tm.sha1_dashed(str(path)) == digest:
                files[name] = path
                break
        require(name in files, f"{name}: no matching AB")
    return files


def pointer(p):
    return p["m_FileID"], p["m_PathID"]


def preload(bundle, info):
    start, count = info["preloadIndex"], info["preloadSize"]
    table = bundle["m_PreloadTable"]
    require(start >= 0 and count >= 0 and start + count <= len(table), "bad preload range")
    return {pointer(p) for p in table[start:start + count]}


def texture(asset, pid):
    obj = asset.objects[pid]
    require(obj.type.name == "Texture2D", f"not a texture: {pid}")
    tex = obj.read()
    require(tex.m_Width > 0 and tex.m_Height > 0, f"bad texture: {pid}")
    return dict(name=tex.m_Name, width=tex.m_Width, height=tex.m_Height, format=tex.m_TextureFormat)


def read_holders(asset, bundle, rows):
    roots = {path: info for path, info in bundle["m_Container"]}
    holders = {}
    for obj in asset.objects.values():
        if obj.type.name != "MonoBehaviour":
            continue
        data = obj.read_typetree()
        if "pic" in data and "picAlpha" in data:
            gid = data["m_GameObject"]["m_PathID"]
            require(gid not in holders, f"ambiguous holder: {gid}")
            holders[gid] = data
    for row in rows:
        info = roots[row["pathKey"].lower()]
        gid = info["asset"]["m_PathID"]
        if gid not in holders:  # effects, Live2D, labels
            continue
        name = asset.objects[gid].read().m_Name
        require(name + ".prefab" == row["resName"], f"wrong root: {name}")
        holder = holders[gid]
        refs = preload(bundle, info)
        pics, alpha = holder["pic"], holder["picAlpha"]
        for order, ptr in enumerate(pics):
            fid, pid = pointer(ptr)
            require(not pid or (fid, pid) in refs, f"missing preload: {name}/{order}")
            require(0 <= fid <= len(asset.externals), f"bad fileID: {name}/{order}")
            cab = asset.externals[fid - 1].path.split("/")[-1] if fid else asset.name
            local = None
            if order < len(alpha):
                af, ap = pointer(alpha[order])
                if ap:
                    require(af == 0 and (af, ap) in refs, f"bad local texture: {name}/{order}")
                    local = texture(asset, ap)
            yield dict(name=name, order=order, length=len(pics), alen=len(alpha),
                       key=row["pathKey"], cab=cab.lower(), pid=pid, local_tex=local,
                       scale=[v["picname"] for v in holder["orderScale"]],
                       deps=bundle["m_Dependencies"], external=bool(fid))


def read_sprites(asset, bundle, rows, needed):
    # m_Container can repeat a path for Texture2D and Sprite. Keep the exact
    # pathID pair. Only a real prefab preloading this same Sprite may stand
    # in for an absent PNG row (QBU191 and both RMB93_1705 expressions).
    direct, indirect = defaultdict(set), defaultdict(set)
    by_path = defaultdict(list)
    for row in rows:
        by_path[row["pathKey"].lower()].append(row["hashCode"])
    for path, info in bundle["m_Container"]:
        codes = by_path.get(path)
        if not codes:
            continue
        fid, pid = pointer(info["asset"])
        if not fid and pid in needed:
            direct[pid].update(codes)
        elif not fid and path.endswith(".prefab") and asset.objects[pid].type.name == "GameObject":
            for file_id, sp in preload(bundle, info):
                if not file_id and sp in needed:
                    indirect[sp].update(codes)
    for pid in needed:
        obj = asset.objects[pid]
        require(obj.type.name == "Sprite", f"not a Sprite: {asset.name}/{pid}")
        sprite = obj.read_typetree()
        fid, tid = pointer(sprite["m_RD"]["texture"])
        require(fid == 0 and tid, f"missing local Sprite texture: {pid}")
        yield pid, dict(name=sprite["m_Name"], texture=texture(asset, tid),
                        candidates=sorted(direct[pid] or indirect[pid]))


def scan(manifest, files):
    """Resolve every holder pointer through the serialized file's own externals."""
    slots, cabs = [], {}
    needed = defaultdict(set)
    sprites = {}
    # Visit prefab bundles first, then only decode the referenced Sprite objects.
    for name in sorted(files, key=lambda n: not n.startswith("avgpicprefabs_")):
        asset, = UnityPy.load(files[name].read_bytes()).assets
        cab = asset.name.lower()
        require(cab not in cabs, f"ambiguous CAB: {cab}")
        cabs[cab] = name
        is_avg = name.startswith("avgpicprefabs_")
        if not is_avg and cab not in needed:
            continue
        bundle, = (o.read_typetree() for o in asset.objects.values() if o.type.name == "AssetBundle")
        rows = manifest.bundles[name]["assetAllRes"]
        require(all(r["abName"] == name for r in rows), f"wrong abName in {name}")
        if is_avg:
            for slot in read_holders(asset, bundle, rows):
                slots.append(slot)
                if slot["pid"]:
                    needed[slot["cab"]].add(slot["pid"])
        if cab in needed:
            sprites[cab] = dict(read_sprites(asset, bundle, rows, needed[cab]))
    for slot in slots:
        target = cabs.get(slot["cab"])
        slot["sprite"] = None
        if not slot["pid"] or target is None:
            continue
        require(not slot["external"] or target in slot["deps"], f"undeclared AB: {target}")
        slot["target"] = target
        slot["sprite"] = sprites[slot["cab"]][slot["pid"]]
    return slots


def additions(manifest, slots):
    """Check the original list for each slot, so all missing expressions are included."""
    result = {}
    for slot in slots:
        if not slot["external"] or not slot["sprite"]:
            continue
        key, target = slot["key"], slot["target"]
        current = manifest.paths[key]["hasCodes"]
        if any(manifest.codes[c]["abName"] == target for c in current):
            continue
        codes = slot["sprite"]["candidates"]
        require(len(codes) == 1, f"ambiguous or missing asset: {key}/{slot['order']}")
        code = codes[0]
        require(code > 0 and manifest.codes[code]["abName"] == target, f"wrong asset: {code}")
        row = result.setdefault(key, [])
        if code not in row:
            row.append(code)
    return result


def verify_delta(base, result, slots, lua_path, textavg_path=None):
    plan = additions(base, slots)
    if textavg_path is not None:
        require(not plan and base.bundles["asset_textlpatch"] == result.bundles["asset_textlpatch"],
                "anniversary update must preserve preloads and Lua")
        require(base.bundles["asset_textavg"]["sizeOriginal"] != textavg_path.stat().st_size,
                "506 can reuse a stale same-size cached bundle")
    expected = base.apply(plan, lua_path, int(base.sc["resVison"]) + 1, textavg_path)
    require(result.tail == base.tail and result.obj.get_raw_data() == expected,
            "unexpected ResData delta or changed tail")
    return plan


def audit(build, cdn, base=None):
    result = Manifest((build / "ResConfigLocal").read_bytes())
    files = bundle_files(result, build, cdn)
    slots = scan(result, files)
    missing = additions(result, slots)
    print(f"resVison={result.sc['resVison']} AB={len(files)} rows={len(result.codes)} "
          f"tail={len(result.tail)} sha256={hashlib.sha256(result.tail).hexdigest()} "
          f"slots={len(slots)} missing={len(missing)}")
    if base:
        previous = Manifest((base / "ResConfigLocal").read_bytes())
        story = files["asset_textavg"] if result.sc["resVison"] == "190322" else None
        plan = verify_delta(previous, result, slots, files["asset_textlpatch"], story)
        print(f"verified rows={len(plan)} additions={sum(map(len, plan.values()))}")
    require(not missing, f"missing preloads: {missing}")
    return files, slots


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("cdn", type=Path)
    parser.add_argument("--base", type=Path)
    audit(**vars(parser.parse_args()))
