"""Lua 5.3: run each physical candidate twice alongside all 190325 hotfixes."""
import argparse
import ast
import json
from pathlib import Path
import sys
from unittest.mock import patch

import UnityPy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from build_illustratedbook_candidate import active, raw, EXTRA, PATCHES, digest
from gen_illustratedbook_data import Mobile, read_tables

SLOTS = {
    "IllustratedBookController": ["Start", "ShowUI", "CloseAllPanel", "UpdateOrgMapStatus"],
    "IllustratedBookEnemyListController": ["EnemyFilter"],
    "CleanUGUIRes": ["OnDestroy"],
    "HomeMedalController": ["OnCloseBtn"],
    "AVGController": ["WriteEffectToLineData", "PlayOneLine", "OnDestroy"],
    "AVGCreditsController": ["Start"],
    "RequestCredits": ["Request"],
    "IllustratedBookAchievementItemController": ["Init"],
    "GunStateSkinPageController": ["InitUIElements"],
}
ADDED = {f"{cls}.{m}" for cls, methods in SLOTS.items() for m in methods}


def setup(tests):
    tree = ast.parse((tests / "lua_callbacks.py").read_text("utf8"))
    host, = (ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
             and any(isinstance(x, ast.Name) and x.id == "host" for x in node.targets))
    # Export the shared util table to the test driver, outside the patches' sandbox.
    host = host.replace("base._G=env", "base._G=env\ntestUtil=util")
    names = set(SLOTS) | {"IllustratedBookPlayAVGButtonController", "IllustratedBookCGPlayBackController",
                          "PresentInfo", "MallGoodController"}
    classes = "\n".join('CS.%s=CS.%s or {}; CS.%s.name="%s"' % ((k,)*4) for k in sorted(names))
    return host, classes


def fixture(workspace, mobile):
    labels = {}
    for k, ref in mobile.bundle("asset_texttable").m_Container:
        if Path(k).stem in ("story_playback", "story_util", "cg_collection", "music_collection"):
            for line in ref.asset.read().m_Script.splitlines():
                key, sep, text = line.partition(",")
                if sep:
                    labels[key] = text
    source = read_tables(workspace / "artifacts/resources/stc_package.zip")
    return {"lang": labels, "tables": source}


def full_vm(vt, env, reverse, host, classes):
    vm = vt.runtime()
    with patch.object(vt, "runtime", return_value=vm), patch.object(vt, "SETUP", vt.SETUP+"\n"+classes):
        owners, writes = vt.load_all(env, reverse, host)
    return vm, owners, writes


def regress(workspace, tests, vt, new):
    import test_avg_portraits as qa
    historical = workspace / "temp/GF-0126/replay-input.json"
    rows, calls, damage = json.loads(historical.read_bytes())
    scripts = {k:raw(new, v[len(vt.PREFIX):-8]) for k,v in qa.SCRIPTS.items()}
    qa.replay_product(scripts, rows, calls, damage, temporary=True)
    audio = raw(new, vt.AUDIO)
    welcome = audio[audio.index(b"-- >>> gf welcome"):audio.index(b"-- <<< gf welcome")]
    cleanup = audio[audio.index(b"-- >>> gf audio stale"):]
    for name, buf in (("welcome_playback", welcome), ("audio_cleanup", cleanup),
                      ("combat_settlement", raw(new, vt.STORY))):
        result = vt.runtime().execute((tests / ("test_" + name + ".lua")).read_bytes(), buf)
        assert result
        print("PASS", name, result)


def run(workspace, cdn):
    build, = (workspace / "artifacts/builds").glob("190325-*")
    tests = workspace / "repositories/worktrees/integration/tools/tests"
    sys.path.insert(0, str(tests))
    import test_v022_lua as vt
    host, classes = setup(tests)
    baseline, = build.glob("*asset_textlpatch.ab")
    old = UnityPy.load(baseline.read_bytes())
    new = UnityPy.load((ROOT / "candidate/asset_textlpatch.ab").read_bytes())
    base, names = active(old), active(new)
    assert len(base) == 51 and names == base + EXTRA
    compiler = vt.runtime()
    for name in names:
        buf = raw(new, name)
        compiler.compile(buf, name="@"+name, mode="t")
        if name in EXTRA:
            assert buf == (PATCHES / (Path(name).name + ".lua")).read_bytes()
        else:
            assert buf == raw(old, name)
    print("PASS syntax", len(names), "physical Lua, byte match")
    mobile = Mobile(build, cdn)
    inputs = fixture(workspace, mobile)
    records = []
    for reverse in (False, True):
        _, before, old_writes = full_vm(vt, old, reverse, host, classes)
        vm, after, writes = full_vm(vt, new, reverse, host, classes)
        assert len(before) == 177 and len(old_writes) == 11
        assert set(after)-set(before) == ADDED, (set(after)-set(before)) ^ ADDED
        assert {k:v for k,v in after.items() if k not in ADDED} == before and writes == old_writes
        assert all(after[k] == EXTRA[1] for k in ADDED)
        g = vm.globals()
        print("PASS", "reverse" if reverse else "forward", len(before), "->", len(after),
              "slots; 3 known stock overlaps, 0 new; globals unchanged")
        snapshot = dict(g.hooks)
        result = vm.execute((ROOT / "tests/illustratedbook506.lua").read_bytes(),
                            vm.table_from(inputs, recursive=True), name="@illustratedbook506.lua")
        for name in EXTRA:
            g.installChunk(name, raw(new, name))
        g.checkHooks()
        assert not list(g.errors.values()) and g.prefs.writes == 0 and not list(g.collisions.values())
        assert set(g.called) >= ADDED, ADDED-set(g.called)
        assert all(vm.eval("rawequal")(fn, g.hooks[k]) for k,fn in snapshot.items())
        records.append(dict(reverse=reverse, owners=after, legacy=list(g.duplicate.values()),
                            globals=writes, called=dict(g.called), result=dict(result)))
        print("PASS 506", dict(result))
    assert {k for k,v in records[0]["owners"].items() if v != records[1]["owners"][k]} == vt.LEGACY
    assert records[0]["result"] == records[1]["result"]
    regress(workspace, tests, vt, new)
    results = dict(candidate=digest((ROOT / "candidate/asset_textlpatch.ab").read_bytes()), runs=records)
    (ROOT / "logs/lua.json").write_bytes(json.dumps(results, indent=2, ensure_ascii=False).encode())
    print("PASS GF-0158 full product, both orders")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("tests need Python assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    parser.add_argument("cdn", type=Path)
    args = parser.parse_args()
    run(args.workspace.resolve(), args.cdn)
