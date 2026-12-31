"""Offline 506 replay with UnityPy and lupa.lua53.

python tools/tests/test_avg_portraits.py BUILD CDN --base PREVIOUS_BUILD [--stc stc_package.zip]

190321 retains its AVG-only replay. For 190322 use the reviewed 190321 parent
beside 190320, the local android3060 CDN and matching 506 STC package.
The full gate checks all four decoded chunks in both orders without writing files.
"""
import argparse
import hashlib
import runpy
from collections import Counter
import json
from pathlib import Path
import re
import sys
import zipfile

from lupa.lua53 import LuaRuntime
import UnityPy

if not __debug__:
    raise RuntimeError("Lua product tests require Python assertions")

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import avg_preload as avg
import patch_cdn_lua as patch
import stc_table_extract as stc

AVG = "assets/resources/dabao/luapatch/3050/avgpiccontroller.lua.txt"


# Frozen from the separately reviewed 190320, 190321 and 190322 inventories.
# The 190307 verifier retains its version lock. Only its CODE_EXTRA checks apply here.
MANIFEST_SHA256 = {
    "190320": "1588f228798b455f47d7ce0a01ef018fe3a80033ee5e52f4d55a3897c152ec00",
    "190321": "18b192187cc3e50a19677f57dce41de328b745cdeaee44c87754e785f8799bd9",
    "190322": "6fe399cc29db3fc2a6f9ba75cb0e5ec72ff738f3cc3b768c7301717da560b976",
}
TAIL_SHA256 = "9cec71c0d36fc04eb9306e76acfb9d907a6901f1ce60a11bacd5b2e5c98aa38e"
# Independently reviewed in 190318. The 190320 snapshot supplies the frozen table.
TABLE_SHA256 = "e2491d9f6222990858478a63ff8e969be35703e7b1b79580b3fddbaa205cf758"
SCRIPTS = {
    "pass_buy_3010": "assets/resources/dabao/luapatch/3010/passbuypassboxcontroller.lua.txt",
    "connection_3060": "assets/resources/dabao/luapatch/3060/connectioncontroller.lua.txt",
    "damage24_wip": "assets/resources/dabao/luapatch/3010/gundata.lua.txt",
    "portrait23_avg_fix": AVG,
}
PATCHES = Path(avg.__file__).resolve().parents[1] / "docs/patches"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def read_manifest(folder, version):
    raw = (folder / "manifest.json").read_bytes()
    assert digest(raw) == MANIFEST_SHA256[version], f"unreviewed manifest for {version}"
    m = json.loads(raw)
    assert m["resVison"] == version and re.fullmatch(version + r"-\d{8}-\d{6}-\d{6}", folder.name)
    assert digest((folder / "ResConfigLocal").read_bytes()) == m["files"]["ResConfigLocal"]
    return m


def check_candidate(build, base, current):
    import verify_resource_manifest as verify

    assert len(verify.CODE_EXTRA_EXPECTED) == 24
    verify.check_make_assets_code_extra()
    verify.check_payload_code_extra_matches()
    m = read_manifest(build, "190322")
    parent = read_manifest(base, "190321")
    assert build.parent.resolve() == base.parent.resolve() and m["base_folder"] == base.name
    assert m["base"] == "190321" and m["base_manifest_sha256"] == MANIFEST_SHA256["190321"]
    origin = base.parent / parent["base_folder"]
    assert parent["base"] == "190320" and parent["base_manifest_sha256"] == MANIFEST_SHA256["190320"]
    old = read_manifest(origin, "190320")
    assert current.sc["resVison"] == "190322"
    assert len(current.bundles) == 6321 and len(current.codes) == 99238
    assert sum(len(r["hasCodes"]) for r in current.codes.values()) == 144867
    assert len(current.tail) == m["tail_bytes"] == 17624
    assert digest(current.tail) == m["avg_preload"]["tail_sha256"] == TAIL_SHA256
    assert digest((build / "fetch_resources.py").read_bytes()) == m["android_fetch_sha256"]
    expected = {"ResConfigLocal"}
    for name, size in (("asset_textlpatch", 1268559), ("resource_avglanguage", 904690),
                       ("asset_textavg", 8301281)):
        row = current.bundles[name]
        info = m if name == "asset_textlpatch" else m[name]
        assert row["sizeOriginal"] == row["sizeCompress"] == size
        assert info["sizeOriginal"] == info["sizeCompress"] == size
        assert row["fileHashs"] == [row["fileHash"]] == [info["fileHash"]]
        prefix = "" if name == "asset_textlpatch" else "android3060/"
        paths = {prefix + stem + ".ab" for stem in (row["hashString"] + name, row["resname"])}
        if name == "asset_textavg":
            assert paths == {info["path"], info["resname_path"]} and len(paths) == 2
        elif name == "resource_avglanguage":
            assert paths == set(info["paths"]) and len(paths) == 2
        else:
            lua_name, = paths
        expected.update(paths)
        assert len({m["files"][rel] for rel in paths}) == 1
        for rel in paths:
            path = build / rel
            assert path.stat().st_size == size and avg.tm.sha1_dashed(str(path)) == row["fileHash"], rel
            assert digest(path.read_bytes()) == m["files"][rel], rel
    assert set(m["files"]) == expected and len(expected) == 6
    assert {p.name for p in build.iterdir()} == {
        "android3060", lua_name, "manifest.json", "ResConfigLocal", "fetch_resources.py"}
    overlay = {"android3060/" + p.name for p in (build / "android3060").iterdir()}
    assert overlay == {p for p in expected if p.startswith("android3060/")}, "wrong overlay or alias"
    assert parent["files"][lua_name] == m["files"][lua_name]
    prior = (origin / lua_name).read_bytes()
    assert digest(prior) == old["files"][lua_name]
    historic = decode(UnityPy.load(prior), old, "damage24_wip").decode("utf8")
    table, = re.findall(r"^local available=(\{.+\})$", historic, re.M)
    assert digest(table.encode()) == TABLE_SHA256
    print("PASS 190322 manifest 6/6, CODE_EXTRA 24, dual aliases, 144867 references, frozen tail")
    return m, origin, build / lua_name, table


def decode(env, manifest, label):
    key = SCRIPTS[label]
    meta = manifest["scripts"][key]
    ptr = env.container[key]
    assert ptr.type.name == "TextAsset" and ptr.path_id == meta["path_id"], label
    assert meta["file"] == f"docs/patches/{label}.lua"
    asset, = env.assets
    assert digest(asset.objects[ptr.path_id].get_raw_data()) == meta["raw_after"], label
    content = patch.xor_stream(ptr.read().m_Script.encode("utf8", "surrogateescape"))
    assert len(content) == meta["bytes"] and digest(content) == meta["sha256"], label
    return content


def read_product(path, m, table):
    blob = path.read_bytes()
    assert digest(blob) == m["files"][path.name], "wrong active Lua bundle"
    env = UnityPy.load(blob)
    assert len(env.objects) == m["objects_checked"] == 621
    assert len(env.container) == m["containers"] == 620
    assert sum(o.type.name == "TextAsset" for o in env.objects) == m["text_assets"] == 620
    assert set(m["scripts"]) == set(SCRIPTS.values())
    scripts = {}
    for label, key in SCRIPTS.items():
        content = decode(env, m, label)
        source = (PATCHES / (label + ".lua")).read_text("utf8")
        meta = m["scripts"][key]
        if label == "portrait23_avg_fix":
            assert content.decode("utf8").count(source) == 1
            assert digest(source.encode()) == meta["fragment_sha256"]
        else:
            if label == "damage24_wip":
                if m["resVison"] == "190322":
                    # The retired preference writer is pinned to the archived release.
                    source = content.decode("utf8").replace(table, "__AVAILABLE__")
                    assert meta["template_sha256"] == "6901942a847fdc578e797eb06993a1922df2e472b016690b190ecba3eaed0fa6"
                assert digest(source.encode()) == meta["template_sha256"]
                assert meta["table_sha256"] == TABLE_SHA256 and source.count("__AVAILABLE__") == 1
                source = source.replace("__AVAILABLE__", table)
            assert source.encode() == content, label
        assert not re.search(rb"\bio\.(open|write|output)|AppendAllText|gf_[\w.]*\.log|FileStream|StreamWriter", content)
        assert content.count(b"WriteAllText") == int(label == "damage24_wip" and m["resVison"] == "190322")
        if m["resVison"] != "190322":
            assert b"gf_damage24_prefs" not in content and b"ReadAllText" not in content
        scripts[label] = content
    print("PASS 620 TextAssets, 4 decoded objects and release-specific source checks")
    return scripts


def load_lua(path):
    env = UnityPy.load(path.read_bytes())
    assert len(env.container) == 620
    text = env.container[AVG].read().m_Script
    content = patch.xor_stream(text.encode("utf8", "surrogateescape"))
    fragment = (PATCHES / "portrait23_avg_fix.lua").read_text("utf8")
    assert content.decode("utf8").count(fragment) == 1
    return content


def check_slots(base, slots):
    old = avg.Manifest((base / "ResConfigLocal").read_bytes())
    assert old.sc["resVison"] == "190320" and len(old.codes) == 99238
    assert len(slots) == 3579
    plan = avg.additions(old, slots)
    assert len(plan) == 13 and sum(map(len, plan.values())) == 27
    by_slot = {(s["name"], s["order"]): s for s in slots}
    assert len(by_slot) == len(slots)
    broken = {}
    for s in slots:
        current = old.paths[s["key"]]["hasCodes"]
        s["missing_preload"] = bool(s["sprite"] and s["external"] and
                                    not any(old.codes[c]["abName"] == s["target"] for c in current))
        if s["missing_preload"]:
            assert set(s["sprite"]["candidates"]) <= set(plan[s["key"]])
        if s["pid"] and not s["sprite"]:
            assert s["external"] and s["local_tex"]
            broken[s["name"], s["order"]] = s["local_tex"]
    assert sum(s["missing_preload"] for s in slots) == 30
    assert Counter(t["format"] for t in broken.values()) == {12: 409, 4: 3}
    assert Counter(n for n, k in broken if n.startswith("NPC-")) == {
        "NPC-Ange": 39, "NPC-Persica": 14, "NPC-Havel": 2, "NPC-Seele": 2,
        "NPC-Jason": 3, "NPC-Laplace": 16}
    for key, name in [(("NPC-Ange", 6), "NPC-Ange(6)"), (("HK45_HE", 0), "pic_HK45"),
                      (("FN57_HE", 0), "pic_FN57"), (("QBU-191", 0), "Pic_QBU-191"),
                      (("56-1type", 6), "pic_56-1type_2"), (("56-1type", 7), "pic_56-1type_3"),
                      (("MG3", 6), "pic_MG3_2")]:
        assert broken[key]["name"] == name
    assert by_slot["QBU-191", 0]["key"] not in plan
    assert plan[by_slot["QBU191", 0]["key"]] == [579965]
    for name in ("RMB93", "RMB93_HE"):
        assert plan[by_slot[name, 2]["key"]] == [209510]
    for k, code in [(4, 420350), (5, 420348)]:
        normal, he = by_slot["SAT8", k], by_slot["SAT8_HE", k]
        assert not he["pid"] and not he["local_tex"]
        assert normal["target"] == "character_sat8_2601"
        assert normal["sprite"]["candidates"] == [code]
        assert code in old.paths[normal["key"]]["hasCodes"]
    assert all(by_slot["Henrietta", k]["sprite"]["texture"]["format"] == 10 for k in range(1, 5))


def story_calls(path, original):
    old = UnityPy.load(original.read_bytes())
    env = UnityPy.load(path.read_bytes())
    links = lambda e: {key: item.path_id for key, item in e.container.items()}
    assert len(env.container) == 3713 and links(old) == links(env)
    before = {obj.path_id: obj.get_raw_data() for obj in old.objects}
    after = {obj.path_id: obj.get_raw_data() for obj in env.objects}
    target = env.container[avg.ANNIVERSARY]
    assert len(after) == 3714 and before.keys() == after.keys()
    assert [k for k in before if before[k] != after[k]] == [target.path_id]
    text = old.container[avg.ANNIVERSARY].read().m_Script
    assert text.count("G36C(7)") == 2
    assert target.read().m_Script == text.replace("G36C(7)", "G36CMod(7)")
    calls = []
    for key, obj in env.container.items():
        for line in obj.read().m_Script.split("\n"):
            actors, sep, _ = line.partition("||")
            if not sep:
                continue
            for token in actors.replace("；", ";").split(";"):
                match = re.fullmatch(r"([^()]*)\(([^()]*)\).*", token)
                assert match, key
                actor, order = match.groups()
                if actor.strip() and order:
                    calls.append((key, actor.strip().split("#")[0].lower(), int(order)))
    assert len(calls) == 128549
    assert sum(name.endswith("_he") for _, name, _ in calls) == 62
    assert [(n, k) for key, n, k in calls if key == avg.ANNIVERSARY] == [("g36cmod", 7)] * 2
    return calls


def replay(payload, slots, calls=None, lua=None):
    shared = lua.globals() if lua is not None else None
    if lua is None:
        lua = LuaRuntime()
    script = (HERE / "avg_portraits.lua").read_text("utf8")
    # Multiple holders can reference one Python Sprite dict. In this Lua bridge
    # a repeated nested dict in a single conversion can arrive as an empty table.
    rows = lua.table()
    for i, slot in enumerate(slots, 1):
        row = lua.table_from(slot, recursive=True)
        if slot["sprite"]:
            assert row.sprite.name == slot["sprite"]["name"]
            assert row.sprite.texture.name == slot["sprite"]["texture"]["name"]
        rows[i] = row
    expected = dict(native=3160, local_color=824, normal=4, empty=10,
                    bounds=2, mask=48, preload_color=12)
    stories = None
    if calls:
        actors = {s["name"].lower() for s in slots}
        index = {(s["name"].lower(), s["order"]): i for i, s in enumerate(slots, 1)}
        first, second = [i for i, row in enumerate(calls, 1) if row[0] == avg.ANNIVERSARY]
        stories = lua.table()
        for i, normal in enumerate((True, False), 1):
            indices = [index[name if normal or name + "_he" not in actors else name + "_he", order]
                       for _, name, order in calls]
            stories[i] = lua.table(normal=normal, indices=lua.table_from(indices),
                                   first=first, second=second)
        expected["native"] += 122412 + 110612
        expected["local_color"] += 6137 + 17793
        expected["normal"] += 144
    result = dict(lua.execute(script, payload, rows, stories, shared))
    assert result == expected, result
    print("PASS Lua 5.3", sum(result.values()), result)
    print("PASS formats, masks, missing arrays, stale writes, effects, reuse, disposal, occupied hook")


def static_pairs(files, manifest, names):
    """Resolve normal and HE prefab Sprite references, including external CABs."""
    rows = []
    for path, row in manifest.paths.items():
        if not path.lower().endswith(("_big.prefab", "_big_he.prefab")):
            continue
        if Path(path).stem.casefold().removesuffix("_he") not in names:
            continue
        env = UnityPy.load(files[row["abName"]].read_bytes())
        asset, = env.assets
        obj = env.container[path.lower()].read()
        data, = (data for c in obj.m_Component if "arrPic" in (data := c.component.read_typetree()))
        assert len(data["arrPic"]) == len(data["arrAlphaPic"]) == 2, path
        external = {}

        def resolve(ptr, kind):
            fid, pid = avg.pointer(ptr)
            if not pid:
                return None
            target = asset
            if fid:
                if not external:
                    for code in row["hasCodes"]:
                        if code in manifest.codes:
                            name = manifest.codes[code]["abName"]
                            dep, = UnityPy.load(files[name].read_bytes()).assets
                            external[dep.name.lower()] = dep
                target = external[asset.externals[fid - 1].path.split("/")[-1].lower()]
            ref = target.objects[pid]
            assert ref.type.name == kind, path
            return ref.read().m_Name

        sprites = [resolve(p, "Sprite") for p in data["arrPic"]]
        alpha = [resolve(p, "Texture2D") for p in data["arrAlphaPic"]]
        assert all(sprites) and sprites[0] != sprites[1] and (all(alpha) or not any(alpha)), path
        rows.append(dict(s=sprites, a=alpha))
    assert len(rows) == 1542 and sum(all(r["a"]) for r in rows) == 1536
    return rows


def check_damage_and_live(files, manifest, package, table):
    with zipfile.ZipFile(package) as z:
        guns = {r[0]: r[3] for r in stc.parse_stc(z, "5005.stc")["rows"]}
        owners = {r[0]: r[3] for r in stc.parse_stc(z, "5048.stc")["rows"]}
        live = {r[4]: r[2] for r in stc.parse_stc(z, "5014.stc")["rows"]
                if r[4] > 0 and owners[r[4]] == r[3]}
    assert (guns[104], guns[20104]) == ("G36C", "G36CMod")
    assert {i for i, g in owners.items() if g in (104, 20104)} == {1202, 3103, 3802, 5050, 5201}
    pairs = [(int(g), int(i)) for g, block in re.findall(r"\[(\d+)\]=\{([^}]+)\}", table)
             for i in re.findall(r"\[(\d+)\]", block)]
    assert len(set(pairs)) == len(pairs) == 1197 and len({g for g, _ in pairs}) == 418
    names = set()
    prefix = "Assets/Resources/DaBao/"
    for gun, skin in pairs:
        name = guns[gun] + ("_" + str(skin) if skin else "")
        names.add((name + "_big").casefold())
        big = manifest.paths[f"{prefix}Pics/Guns/{name}/{name}_big.prefab"]
        assert not big["abName"].endswith("_he")
    dual = [dict(gid=g, skin=i) for g, i in pairs if i in live]
    assert len(dual) == 179
    assert len(live) == 190 and {i for i in live if owners[i] == -1} == {211, 212, 213, 214}
    prefabs = UnityPy.load(files["resource_perfab_live2d"].read_bytes())
    for skin, name in live.items():
        bundle = "live2dnew_gun_" + name.lower()
        models = UnityPy.load(files[bundle].read_bytes())
        if owners[skin] == -1:
            paths = [r["pathKey"] for r in manifest.bundles[bundle]["assetAllRes"]
                     if r["pathKey"].endswith(".prefab")]
            assert len(paths) == 1
        else:
            paths = []
            for suffix, side in (("", "Normal"), ("_D", "Destroy")):
                path = f"{prefix}Pics/Guns/{name}/{name}_big{suffix}_New_Live2D.prefab"
                assert manifest.paths[path]["abName"] == "resource_perfab_live2d"
                root = prefabs.container[path.lower()].read()
                controller, = (data for c in root.m_Component
                               if "live2DPath" in (data := c.component.read_typetree()))
                assert controller["live2DPath"].endswith("/" + side)
                paths.append(prefix + controller["live2DPath"] + "/" + controller["prefabName"] + ".prefab")
        for path in paths:
            assert manifest.paths[path]["abName"] == bundle
            root = models.container[path.lower()].read()
            moc, = (data["_moc"] for c in root.m_Component
                    if "_moc" in (data := c.component.read_typetree()))
            assert not moc["m_FileID"] and moc["m_PathID"]
            raw = models.assets[0].objects[moc["m_PathID"]].get_raw_data()
            assert b"MOC3" in raw[:100] and len(raw) > 65536
    print("PASS 3010 GunData 1197 entries / 179 dual models, Live2D 186 pairs + 4 NPC")
    return pairs, dual, static_pairs(files, manifest, names)


def replay_damage(lua, pairs, models, samples, phase=None):
    g = lua.globals()
    case = lua.table(CS=g.CS, hooks=g.hooks, prefs=g.prefs, phase=phase, damage=True)
    case.samples = lua.table_from(samples, recursive=True)
    case.models = lua.table_from(models, recursive=True)
    case.pairs = lua.table_from(pairs, recursive=True)
    report = lua.execute((HERE / "avg_portraits.lua").read_text("utf8"), None, None, None, case)
    g.checkHooks()
    assert not list(g.errors.values()), list(g.errors.values())
    return report


def replay_product(scripts, slots, calls, damage, *, temporary=False):
    assert set(scripts) == set(SCRIPTS), "missing or unexpected script"
    totals = []
    for order in (tuple(SCRIPTS), tuple(reversed(SCRIPTS))):
        print("LOAD", " -> ".join(order), flush=True)
        host = runpy.run_path(str(HERE / "lua_callbacks.py"),
                              init_globals={"patches": scripts, "product_order": order})
        lua, g = host["lua"], host["g"]
        print("PASS warehouse", replay_damage(lua, *damage))
        replay(scripts["portrait23_avg_fix"], slots, calls, lua=lua)
        g.checkHooks()
        assert g.prefs.writes == 0 and not list(g.errors.values())
        assert set(g.called) == set(g.hooks) == host["all_hooks"]
        totals.append(dict(g.called))
        for name, count in sorted(totals[-1].items()):
            print(f"PASS {g.owners[name]}/{name} calls={count}")
        print(f"PASS {len(totals[-1])}/{len(host['all_hooks'])}, duplicates=0 unexpected globals=0 debug writes=0")
        host["check_reload"](lua, order)
        if temporary:
            for previous in (None, "i9007199254740993=1\ni18=1\n", "bad\n"):
                fresh = host["runtime"](order, settings=previous)
                print("PASS temporary preview", replay_damage(fresh, *damage, phase="temporary"))
                assert fresh.globals().prefs.value == previous
            continue
        saved = None
        for phase in ("save", "reload", "normal", "isolation", "corrupt", "fault"):
            if phase == "corrupt":
                saved = "invalid\ninvalid=9\n???\n"
            fresh = host["runtime"](order, settings=saved, fault=phase == "fault")
            print("PASS settings", replay_damage(fresh, *damage, phase=phase))
            saved = fresh.globals().prefs.value
            if phase == "save":
                assert set(saved.splitlines()) == {"i9007199254740993=1", "i17=1", "g2:4514=1", "i18=1"}
    assert totals[0] == totals[1], "load order changed invocation counts"
    print("PASS Lua 5.3 both orders, 179 models per order, temporary preview:", temporary)


def check_temporary_build(build, base, cdn, package):
    """Check a 190323 rebuild against the independently pinned 190322 parent."""
    previous = avg.Manifest((base / "ResConfigLocal").read_bytes())
    parent, origin, prior, table = check_candidate(base, base.parent / read_manifest(base, "190322")["base_folder"], previous)
    m = json.loads((build / "manifest.json").read_bytes())
    assert m["base_manifest_sha256"] == MANIFEST_SHA256["190322"] and m["base_folder"] == base.name
    assert set(m["files"]) == set(parent["files"])
    for rel, expected in parent["files"].items():
        actual = digest((build / rel).read_bytes())
        assert actual == m["files"][rel] and (actual != expected) == (rel in (prior.name, "ResConfigLocal"))
    assert digest((build / "fetch_resources.py").read_bytes()) == parent["android_fetch_sha256"]
    current = avg.Manifest((build / "ResConfigLocal").read_bytes())
    assert current.sc == dict(previous.sc, resVison="190323") and current.tail == previous.tail
    assert set(current.bundles) == set(previous.bundles) and len(current.paths) == 99318
    assert all(current.paths[p] == r for p, r in previous.paths.items())
    files = avg.bundle_files(current, build, cdn)
    assert files["asset_textlpatch"] == build / prior.name
    aliases = set(current.paths) - set(previous.paths)
    assert len(aliases) == 80
    cases = ("SPAS15_11201", "MartiniHenry_11301", "HK433_11501", "GeneralLiu_11603")
    for name in cases:
        ab = "live2dnew_gun_" + name.lower()
        env = UnityPy.load(files[ab].read_bytes())
        moves = {p for p in aliases if current.paths[p]["abName"] == ab}
        assert len(moves) == 20
        for path in moves:
            assert f"/Gun/{name}/" in path and path.endswith(".anim")
            assert env.container[path.lower()].type.name == "AnimationClip"
            old, = (r for r in previous.bundles[ab]["assetAllRes"] if r["pathKey"].lower() == path.lower())
            assert current.paths[path] == dict(old, pathKey=path, hashCode=current.paths[path]["hashCode"])
    scripts = read_product(files["asset_textlpatch"], m, table)
    old_scripts = read_product(prior, parent, table)
    assert {k for k in scripts if scripts[k] != old_scripts[k]} == {"damage24_wip"}
    slots = avg.scan(current, files)
    assert not avg.additions(current, slots)
    check_slots(origin, slots)
    story = files["asset_textavg"]
    calls = story_calls(story, cdn / parent["asset_textavg"]["upstream_file"])
    damage = check_damage_and_live(files, current, package, table)
    replay_product(scripts, slots, calls, damage, temporary=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("cdn", type=Path)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--stc", type=Path, help="stc_package.zip for 190322")
    args = parser.parse_args()
    version = json.loads((args.build / "manifest.json").read_bytes())["resVison"]
    if version == "190323":
        check_temporary_build(args.build, args.base, args.cdn,
                              args.stc or args.build.parents[1] / "resources/stc_package.zip")
        sys.exit(0)
    assert version in ("190321", "190322"), "review this build separately before replay"
    if version == "190322":
        current = avg.Manifest((args.build / "ResConfigLocal").read_bytes())
        m, origin, lua_path, table = check_candidate(args.build, args.base, current)
        scripts = read_product(lua_path, m, table)
    files, rows = avg.audit(args.build, args.cdn, args.base)
    assert len(files) == 6321 and files["asset_textlpatch"].parent == args.build
    base = args.base
    calls = None
    if version == "190322":
        assert files["asset_textlpatch"] == lua_path
        previous = avg.Manifest((base / "ResConfigLocal").read_bytes())
        assert current.sc["resVison"] == "190322" and previous.sc["resVison"] == "190321"
        # Cover both exact server lookups without overwriting the base archive's file.
        story = current.bundles["asset_textavg"]
        names = {story["hashString"] + story["assetBundleName"], story["resname"]}
        overlay = {args.build / "android3060" / (name + ".ab") for name in names}
        assert len(overlay) == 2 and files["asset_textavg"] in overlay
        assert all(avg.tm.sha1_dashed(str(path)) == story["fileHash"] for path in overlay)
        old = previous.bundles["asset_textavg"]
        original, = (path for path in args.cdn.glob("*.ab")
                     if path.stat().st_size == old["sizeOriginal"]
                     and avg.tm.sha1_dashed(str(path)) == old["fileHash"])
        assert not (args.build / "android3060" / original.name).exists()
        calls = story_calls(files["asset_textavg"], original)
        package = args.stc or args.build.parents[1] / "resources/stc_package.zip"
        damage = check_damage_and_live(files, current, package, table)
        # Reuse the 190320 snapshot to inject all 30 historical preload failures.
        base = origin
    check_slots(base, rows)
    if version == "190322":
        replay_product(scripts, rows, calls, damage)
    else:
        replay(load_lua(files["asset_textlpatch"]), rows, calls)
