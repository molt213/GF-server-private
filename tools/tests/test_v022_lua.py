"""Build and read back an offline Lua test pair. Never deploy this test version."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import sys

import UnityPy
from lupa.lua53 import LuaRuntime

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import avg_preload as avg
import patch_cdn_lua as patch

PREFIX = "assets/resources/dabao/luapatch/"
STORY = "3020/CommonCombatSettlementController"
AUDIO = "3060/CommonAudioController"
BUY = "3010/PassBuyPassBoxController"
TARGETS = {STORY: "settlement_3060", AUDIO: "audio_3060", BUY: "pass_buy_3010"}
ORIGINAL = {"pass_buy_3010": BUY, "connection_3060": "3060/ConnectionController",
            "damage24_wip": "3010/GunData", "portrait23_avg_fix": "3050/AVGPicController"}
LEGACY = {"OPSPanelController.LoadLeftBG", "DeploymentUIController.OnClickButton", "AVGController.Awake"}
EXTRA = {"HomeAdjutantController.UpdateHomeAdjutant", "HomeController.UpdateDialogText",
         "RequestGetBonus.SuccessHandleData", "ResCenter.InsteadConfigData",
         "ResCenter.CheckResConfigAgain", "ResCenter.CheckResData", "ResCenter.CompareOldNewData",
         "CommonCombatSettlementController.Start", "CommonCombatSettlementController.JumpSence",
         "CommonCombatSettlementController.OnClickLastScene"}


def runtime():
    vm = LuaRuntime(register_eval=False, register_builtins=False)
    assert vm.eval("_VERSION") == "Lua 5.3"
    return vm


def pointer(name):
    return PREFIX + name.lower() + ".lua.txt"


def raw(env, name):
    data = env.container[pointer(name)].read().m_Script
    return patch.xor_stream(data.encode("utf8", "surrogateescape"))


def active(env):
    vm = runtime()
    vm.execute("""
local e={table=table,print=function() end,CS={UnityEngine={GameObject={Find=function() end}}}}
assert(load(...,"@PatchList","t",e))()
list=e.patch3060
""", raw(env, "PatchList"))
    names = list(vm.globals().list.values())
    assert len(names) == len(set(names))
    return names


def build(source, output):
    output.mkdir(parents=True, exist_ok=False)
    bundle, = source.glob("*asset_textlpatch.ab")
    dest = output / bundle.name
    cfg = avg.Manifest((source / "ResConfigLocal").read_bytes())
    row = cfg.bundles["asset_textlpatch"]
    assert row["fileHash"] == avg.tm.sha1_dashed(str(bundle))
    assert row["sizeOriginal"] == row["sizeCompress"] == bundle.stat().st_size
    seed = json.loads((ROOT / "tools/audio_seed_rows.json").read_bytes())
    assert len(seed) == len(cfg.lists["bytes"]) == 989
    assert {r["fileName"]: r["sizeOriginal"] for r in seed} == {
        r["fileName"]: r["sizeOriginal"] for r in cfg.lists["bytes"]}
    old = UnityPy.load(bundle.read_bytes())
    baseline = active(old)
    assert len(baseline) == 50 and STORY not in baseline
    # GunData 与 AVGPicController 成品含原生脚本前缀，不能拿补丁片段覆盖。
    assert hashlib.sha256(raw(old, BUY)).hexdigest() == (
        "6d335226857eb06de2fa49ac9f0c043b9c0a5b03b88da1b85005e27496dfaf33")
    script = raw(old, "PatchList")
    anchor = b'table.insert(patch3060, "collaboration/Va11/OPSPanelMissionBase");'
    assert script.count(anchor) == 1
    eol = b"\r\n" if b"\r\n" in script else b"\n"
    plan = {k: (ROOT / "docs/patches" / (v + ".lua")).read_bytes() for k, v in TARGETS.items()}
    plan["PatchList"] = script.replace(anchor, anchor + eol + b'table.insert(patch3060, "' + STORY.encode() + b'");')
    obj = {r.path_id: r.get_raw_data() for r in old.objects}
    for name, data in plan.items():
        node = old.container[pointer(name)].read()
        node.m_Script = patch.xor_stream(data).decode("utf8", "surrogateescape")
        node.save()
    dest.write_bytes(old.file.save(packer="lz4"))
    new = UnityPy.load(dest.read_bytes())
    assert len(obj) == len(new.objects) == 621
    assert {r.path_id for r in new.objects if obj[r.path_id] != r.get_raw_data()} == {
        old.container[pointer(key)].path_id for key in plan}
    assert {k: v.path_id for k, v in old.container.items()} == {k: v.path_id for k, v in new.container.items()}
    assert active(new) == baseline + [STORY]
    assert all(raw(new, k) == v for k, v in plan.items())
    assert all(k in plan or raw(old, k) == raw(new, k) for k in baseline)
    # Test-only number, never copy this file to a client.
    expected = cfg.apply({}, dest, "913939")
    cfg.obj.set_raw_data(expected)
    manifest = output / "ResConfigLocal"
    manifest.write_bytes(cfg.env.file.save(packer="lz4"))
    check = avg.Manifest(manifest.read_bytes())
    assert check.obj.get_raw_data() == expected and check.tail == cfg.tail
    assert check.lists["bytes"] == cfg.lists["bytes"]
    assert check.bundles["asset_textlpatch"] == row
    for path in (dest, manifest):
        print(path.name, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())
    print("objects", len(obj), "containers", len(new.container), "tail", len(check.tail), "audio", len(seed))
    return UnityPy.load(bundle.read_bytes()), new


# The three historical stock overrides were already active before 结算补丁.
PROLOGUE = r"""
local stockGlobals,modules={},{}
writes,duplicate={},{}
stockOverride={["OPSPanelController.LoadLeftBG"]=true,["DeploymentUIController.OnClickButton"]=true,["AVGController.Awake"]=true}
local allowed={Split=true,UpdateIntelligenceRedpoint=true,OnClickWeb=true,OnClickRate=true,
 Va11Table=true,Va11PlayBartenderAVG=true,Handler=true,UpdateVa11Status=true}
local function loader(t,k) return stockGlobals[k] or base[k] end
local function glob(t,k,v)
 assert(allowed[k],"unexpected global "..tostring(k))
 writes[#writes+1]=owner..":"..k
 stockGlobals[k]=v
end
local env=setmetatable({},{__index=loader,__newindex=glob})
base.require=function(k)
 if k=="xlua.util" then return util end
 assert(k=="collaboration/Va11/VA11Config",k)
 if not modules[k] then
  assert(load(vaConfig,"@VA11Config","t",env))()
  modules[k]=true
 end
 return true
end
"""
SETUP = """
CS.HotUpdateController={instance={mUsePlatform="CN"},EUsePlatform={ePlatform_Korea="KR"}}
CS.System.Int32={}; CS.System.String={}
local function factory(...)return function()return {} end end
CS.System.Collections={Generic={Dictionary=factory,List=factory}}
CS.System.Reflection={BindingFlags={__CastFrom=function(v) return v end}}
CS.DormCafeController,CS.DormUIController,CS.DormEstablishmentController={},{},{}
CS.OPSConfig={ContainCampaigns={Contains=function(_,n) return false end}}
CS.Utility.loadedLevelName="Home"
for _,n in ipairs({"WebCameraManager","CafeGunMemoirListController"}) do
    CS[n]={name=n,GetField=function() return nil end}
end
"""


def load_all(env, reverse, host):
    vm = runtime()
    begin = host.index("local env=setmetatable({},{__index=base")
    probe = host[:begin] + PROLOGUE + host[host.index("base._G=env", begin):]
    target = " local first=registered[name]"
    assert probe.count(target) == 1
    vm.execute(probe.replace(target, target + """
 if first and not active[name] then
  assert(stockOverride[name],"unreviewed duplicate "..name)
  duplicate[#duplicate+1]=name
  first=nil; registered[name]=nil; hooks[name]=nil;cls[slot]=nil
 end"""))
    vm.execute(SETUP)
    g = vm.globals()
    g.vaConfig = raw(env, "collaboration/va11/va11config")
    names = active(env)
    classes = {"OPSPanelBackGround", "IllustratedBookAVGLabelController", "ResCenter",
               "HomeAdjutantController", "HomeController", "RequestGetBonus"}
    for name in names:
        classes.update(re.findall(r"(?:private_accessible|hotfix_ex|xlua\.hotfix)\s*\(\s*CS\.([\w.]+)",
                                  raw(env, name).decode("utf8")))
    for cls in sorted(classes):
        vm.execute("""
local path=...
local t=CS
for k in path:gmatch('[^.]+') do if t[k]==nil then t[k]={} end t=t[k] end
if type(t) == "function" then return end
if not t.name then t.name=path end
if not CS[t.name] then CS[t.name]=t end
""", cls)
    for name in names[::(-1 if reverse else 1)]:
        g.installChunk(name, raw(env, name))
    g.checkHooks()
    assert not list(g.errors.values()) and not list(g.collisions.values()), list(g.errors.values())
    assert len(g.duplicate) == 3 and set(g.duplicate.values()) == LEGACY
    assert g.prefs.writes == 0
    assert g.hooks["AudioResManager.get_filePathAcf"]().endswith("Girls_Frontline_ADX2_Project.acf")
    return dict(g.owners), sorted(g.writes.values())


def test_pair(old, new):
    data = {k: raw(new, n) for k, n in ORIGINAL.items()}
    audio = raw(new, AUDIO)
    welcome = audio[audio.index(b"-- >>> gf welcome"):audio.index(b"-- <<< gf welcome")]
    cleanup = audio[audio.index(b"-- >>> gf audio stale"):]
    rows = json.loads((ROOT / "tools/audio_seed_rows.json").read_bytes())
    names = re.search(rb"local names = \[=\[(.*?)\]=\]", cleanup, re.S)[1].decode().strip().splitlines()
    sizes = re.search(rb"local sizes = \{(.*?)\}", cleanup, re.S)[1]
    assert list(zip(names, map(int, re.findall(rb"\d+", sizes)), strict=True)) == [
        (r["fileName"], r["sizeOriginal"]) for r in rows]
    results = []
    for rev in (False, True):
        order = tuple(ORIGINAL)[::(-1 if rev else 1)]
        checks = runpy.run_path(str(HERE / "lua_callbacks.py"),
                                init_globals={"patches": data, "product_order": order})
        before, writes = load_all(old, rev, checks["host"])
        after, current = load_all(new, rev, checks["host"])
        assert set(after) - set(before) == EXTRA, set(after) ^ set(before)
        assert all(after.get(k) == owner for k, owner in before.items())
        assert writes == current
        for test, payload in (("welcome_playback", welcome), ("audio_cleanup", cleanup),
                              ("combat_settlement", raw(new, STORY))):
            vm = runtime()
            result = vm.execute((HERE / ("test_" + test + ".lua")).read_bytes(), payload)
            assert result
            print(test, result)
        results.append(after)
        print("reverse" if rev else "forward", len(before), len(after), "51 active, 0 new conflicts")
    assert results[0].keys() == results[1].keys()
    assert {k for k in results[0] if results[0][k] != results[1][k]} == LEGACY


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    test_pair(*build(args.source, args.output))
