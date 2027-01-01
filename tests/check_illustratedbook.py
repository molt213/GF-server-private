"""Lua 5.3: replay the merged 190333 baseline twice in forward/reverse order.

190333 has 52 active scripts (the two illustrated-book scripts are already
present, old 3050/AVGPicController is retained byte-exact but not mounted),
622 TextAsset/containers, 623 objects and 987 audio rows.
"""
import argparse
import ast
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

import UnityPy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from build_illustratedbook_candidate import (active, raw, EXTRA, PATCHES, digest,
                                             BASE_ACTIVE, BASE_CONTAINERS, BASE_OBJECTS,
                                             BASE_AUDIO, AVG_OLD, AVG_OLD_SIZE, AVG_OLD_SHA256)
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


def fixture(mobile, stc_package):
    labels = {}
    for k, ref in mobile.bundle("asset_texttable").m_Container:
        if Path(k).stem in ("story_playback", "story_util", "cg_collection", "music_collection"):
            for line in ref.asset.read().m_Script.splitlines():
                key, sep, text = line.partition(",")
                if sep:
                    labels[key] = text
    source = read_tables(stc_package)
    return {"lang": labels, "tables": source}


def full_vm(vt, env, reverse, host, classes):
    vm = vt.runtime()
    with patch.object(vt, "runtime", return_value=vm), patch.object(vt, "SETUP", vt.SETUP+"\n"+classes):
        owners, writes = vt.load_all(env, reverse, host)
    return vm, owners, writes


def regress(replay_input, tests, vt, new):
    import test_avg_portraits as qa
    rows, calls, damage = json.loads(replay_input.read_bytes())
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


def run(build, cdn, stc_package, replay_input, tests):
    builds = list(build.glob("*asset_textlpatch.ab"))
    if not builds and (build / "android3060").is_dir():
        builds = list((build / "android3060").glob("*asset_textlpatch.ab"))
    if len(builds) != 1:
        raise SystemExit("父版构建目录中必须恰好有一个 *asset_textlpatch.ab：%s" % build)
    baseline = builds[0]
    if not replay_input.is_file():
        raise SystemExit("缺少脱敏回放输入文件：%s" % replay_input)
    if not stc_package.is_file():
        raise SystemExit("缺少 STC 压缩包：%s" % stc_package)
    if not (tests / "test_v022_lua.py").is_file():
        raise SystemExit("测试目录缺少 test_v022_lua.py：%s" % tests)
    sys.path.insert(0, str(tests))
    import test_v022_lua as vt
    host, classes = setup(tests)
    old = UnityPy.load(baseline.read_bytes())
    new = UnityPy.load((ROOT / "candidate/asset_textlpatch.ab").read_bytes())
    base, names = active(old), active(new)
    assert len(base) == BASE_ACTIVE and names == base
    assert set(EXTRA) <= set(base) and AVG_OLD not in base
    assert len(old.container) == len(new.container) == BASE_CONTAINERS
    assert sum(o.type.name == "TextAsset" for o in old.objects) == BASE_CONTAINERS
    assert len(old.objects) == len(new.objects) == BASE_OBJECTS
    old_avg = raw(old, AVG_OLD)
    assert len(old_avg) == AVG_OLD_SIZE and digest(old_avg) == AVG_OLD_SHA256
    assert raw(new, AVG_OLD) == old_avg
    compiler = vt.runtime()
    for name in names:
        buf = raw(new, name)
        compiler.compile(buf, name="@"+name, mode="t")
        if name in EXTRA:
            assert buf == (PATCHES / (Path(name).name + ".lua")).read_bytes()
        else:
            assert buf == raw(old, name)
    for rel, name, suffix in vt.SOURCES:
        assert raw(new, name) == vt.normalize_source((ROOT / rel).read_bytes()) + suffix, rel
    print("PASS syntax", len(names), "physical Lua, byte match, old AVG retained")
    mobile = Mobile(build, cdn)
    inputs = fixture(mobile, stc_package)
    records = []
    for reverse in (False, True):
        _, before, old_writes = full_vm(vt, old, reverse, host, classes)
        vm, after, writes = full_vm(vt, new, reverse, host, classes)
        assert len(before) == len(after) == 187 and len(old_writes) == 11
        assert set(after) == set(before) and ADDED <= set(after)
        assert {k: v for k, v in after.items() if k not in ADDED} == {
            k: v for k, v in before.items() if k not in ADDED} and writes == old_writes
        assert all(after[k] in EXTRA for k in ADDED)
        g = vm.globals()
        print("PASS", "reverse" if reverse else "forward", len(before), "->", len(after),
              "slots; 3 known stock overlaps, 0 new; globals unchanged")
        snapshot = dict(g.hooks)
        result = vm.execute((ROOT / "tests/illustratedbook506.lua").read_bytes(),
                            vm.table_from(inputs, recursive=True), name="@illustratedbook506.lua")
        g.checkHooks()
        assert not list(g.errors.values()) and g.prefs.writes == 0 and not list(g.collisions.values())
        assert set(g.called) >= ADDED, ADDED-set(g.called)
        assert all(vm.eval("rawequal")(fn, g.hooks[k]) for k,fn in snapshot.items())
        records.append(dict(reverse=reverse, owners=after, legacy=list(g.duplicate.values()),
                            globals=writes, called=dict(g.called), result=dict(result)))
        print("PASS 506", dict(result))
    assert {k for k,v in records[0]["owners"].items() if v != records[1]["owners"][k]} == vt.LEGACY
    assert records[0]["result"] == records[1]["result"]
    regress(replay_input, tests, vt, new)
    results = dict(candidate=digest((ROOT / "candidate/asset_textlpatch.ab").read_bytes()), runs=records)
    (ROOT / "logs").mkdir(exist_ok=True)
    (ROOT / "logs/lua.json").write_bytes(json.dumps(results, indent=2, ensure_ascii=False).encode())
    print("PASS 190333 full product (52 active, 622 containers, 987 audio), both orders")


def _input_path(args, attr, env_name, label, *, default=None):
    value = getattr(args, attr)
    if value is None and os.environ.get(env_name):
        value = Path(os.environ[env_name])
    if value is None:
        value = default
    if value is None:
        raise SystemExit("缺少%s：请通过 --%s 或环境变量 %s 提供"
                         % (label, attr.replace("_", "-"), env_name))
    value = value.resolve()
    if not value.exists():
        raise SystemExit("%s不存在：%s" % (label, value))
    return value


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("tests need Python assertions")
    parser = argparse.ArgumentParser(
        description="校验图鉴候选 Lua；父版构建、CDN、STC 包与脱敏回放输入从参数或环境变量读取")
    parser.add_argument("--build", type=Path, help="父版构建目录（含 asset_textlpatch.ab）")
    parser.add_argument("--cdn", type=Path, help="移动端 CDN 资源目录")
    parser.add_argument("--stc-package", type=Path, help="STC 压缩包 stc_package.zip")
    parser.add_argument("--replay-input", type=Path, help="脱敏回放输入 JSON")
    parser.add_argument("--tests-dir", type=Path, help="包含 lua_callbacks.py 的测试目录（默认仓库 tools/tests）")
    args = parser.parse_args()
    run(_input_path(args, "build", "GF_ILLUSTRATEDBOOK_BUILD", "父版构建目录"),
        _input_path(args, "cdn", "GF_ILLUSTRATEDBOOK_CDN", "移动端 CDN 目录"),
        _input_path(args, "stc_package", "GF_ILLUSTRATEDBOOK_STC_PACKAGE", "STC 压缩包"),
        _input_path(args, "replay_input", "GF_ILLUSTRATEDBOOK_REPLAY_INPUT", "脱敏回放输入"),
        _input_path(args, "tests_dir", "GF_ILLUSTRATEDBOOK_TESTS", "测试目录",
                    default=ROOT / "tools/tests"))
