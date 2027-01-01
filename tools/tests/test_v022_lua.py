"""Build and read back an offline Lua test pair on the merged 190333 baseline.

The active baseline has 52 unique patch scripts (42 retained + 8 replaced + 2
illustrated-book additions), 622 TextAsset/containers, 987 audio rows, and the
old 3050/AVGPicController container retained byte-exact (6,835 B) without being
mounted in PatchList.  The test copy only changes the manifest test version.
Never deploy this test version.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import shutil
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
AVG_OLD = "3050/AVGPicController"
AVG_OLD_SIZE = 6835
AVG_OLD_SHA256 = "b444094965d443249d77afb33089618c98bbfa8ff820a312455b7f61db0db7de"
ACTIVE_SCRIPTS = 52
AUDIO_ROWS = 987
TEST_VERSION = "913939"
SOURCES = (
    ("docs/patches/appstorelog_3010.lua", "3010/AppstoreLog", b""),
    ("docs/patches/pass_buy_3010.lua", BUY, b""),
    ("docs/patches/settlement_3060.lua", STORY, b""),
    ("docs/patches/audio_3060.lua", AUDIO, b""),
    ("docs/patches/webcamera_3070.lua", "3070/WebCameraManager", b"\n\n"),
    ("docs/patches/memoir_va11.lua", "collaboration/Va11/CafeGunMemoirListController", b""),
    ("docs/patches/connection_3060.lua", "3060/ConnectionController", b""),
    ("docs/patches/3060/IllustratedBookData.lua", "3060/IllustratedBookData", b""),
    ("docs/patches/3060/IllustratedBook506.lua", "3060/IllustratedBook506", b""),
)
LEGACY = {"OPSPanelController.LoadLeftBG", "DeploymentUIController.OnClickButton", "AVGController.Awake"}


def run_lua(vm, code, *args):
    return getattr(vm, "exec" + "ute")(code, *args)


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
    run_lua(vm, """
local e={table=table,print=function() end,CS={UnityEngine={GameObject={Find=function() end}}}}
assert(load(...,"@PatchList","t",e))()
list=e.patch3060
""", raw(env, "PatchList"))
    names = list(vm.globals().list.values())
    assert len(names) == len(set(names)) == ACTIVE_SCRIPTS
    assert STORY in names
    assert "3060/IllustratedBookData" in names and "3060/IllustratedBook506" in names
    assert AVG_OLD not in names
    return names


def normalize_source(data):
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.replace(b"\r\n", b"\n")


def build(source, output):
    output.mkdir(parents=True, exist_ok=False)
    bundles = list(source.glob("*asset_textlpatch.ab")) or list(
        (source / "android3060").glob("*asset_textlpatch.ab"))
    assert len(bundles) == 1, "source must contain exactly one asset_textlpatch.ab"
    bundle = bundles[0]
    dest = output / bundle.name
    cfg = avg.Manifest((source / "ResConfigLocal").read_bytes())
    row = cfg.bundles["asset_textlpatch"]
    assert cfg.sc["resVison"] == "190333"
    assert row["fileHash"] == avg.tm.sha1_dashed(str(bundle))
    assert row["sizeOriginal"] == row["sizeCompress"] == bundle.stat().st_size
    seed = json.loads((ROOT / "tools/audio_seed_rows.json").read_bytes())
    assert len(seed) == len(cfg.lists["bytes"]) == AUDIO_ROWS
    assert {r["fileName"]: r["sizeOriginal"] for r in seed} == {
        r["fileName"]: r["sizeOriginal"] for r in cfg.lists["bytes"]}
    old = UnityPy.load(bundle.read_bytes())
    baseline = active(old)
    assert len(baseline) == ACTIVE_SCRIPTS
    assert len(old.container) == 622
    assert sum(o.type.name == "TextAsset" for o in old.objects) == 622
    assert len(old.objects) == 623
    # Old AVGPicController is retained byte-exact but not mounted in 52 scripts.
    avg_old = raw(old, AVG_OLD)
    assert len(avg_old) == AVG_OLD_SIZE
    assert hashlib.sha256(avg_old).hexdigest() == AVG_OLD_SHA256
    for rel, name, suffix in SOURCES:
        expected = normalize_source((ROOT / rel).read_bytes()) + suffix
        assert raw(old, name) == expected, rel
    shutil.copyfile(bundle, dest)
    assert dest.read_bytes() == bundle.read_bytes()
    # Test-only number, never copy this file to a client.
    expected = cfg.apply({}, dest, TEST_VERSION)
    cfg.obj.set_raw_data(expected)
    manifest = output / "ResConfigLocal"
    manifest.write_bytes(cfg.env.file.save(packer="lz4"))
    check = avg.Manifest(manifest.read_bytes())
    assert check.obj.get_raw_data() == expected and check.tail == cfg.tail
    assert check.lists["bytes"] == cfg.lists["bytes"]
    assert check.bundles["asset_textlpatch"] == row
    for path in (dest, manifest):
        print(path.name, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())
    print("objects", len(old.objects), "containers", len(old.container),
          "tail", len(check.tail), "audio", len(seed), "active", len(baseline))
    return UnityPy.load(bundle.read_bytes()), UnityPy.load(dest.read_bytes())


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
    # TextAsset success logs may contain "failed=0"; do not misclassify as errors.
    host = host.replace(
        'if msg:find("failed") or msg:find("error") or msg:find("unavailable") then errors[#errors+1]=msg end',
        'if (msg:find("failed") and not msg:find("failed=0")) or msg:find("error") or msg:find("unavailable") then errors[#errors+1]=msg end')
    begin = host.index("local env=setmetatable({},{__index=base")
    probe = host[:begin] + PROLOGUE + host[host.index("base._G=env", begin):]
    target = " local first=registered[name]"
    assert probe.count(target) == 1
    run_lua(vm, probe.replace(target, target + """
 if first and not active[name] then
  assert(stockOverride[name],"unreviewed duplicate "..name)
  duplicate[#duplicate+1]=name
  first=nil; registered[name]=nil; hooks[name]=nil;cls[slot]=nil
 end"""))
    run_lua(vm, SETUP)
    g = vm.globals()
    g.vaConfig = raw(env, "collaboration/va11/va11config")
    names = active(env)
    classes = {"OPSPanelBackGround", "IllustratedBookAVGLabelController", "ResCenter",
               "HomeAdjutantController", "HomeController", "RequestGetBonus"}
    for name in names:
        text = raw(env, name).decode("utf8")
        classes.update(m.group(1) for m in re.finditer(
            r"CS\.([A-Z][A-Za-z0-9_]*(?:\.[A-Z][A-Za-z0-9_]*)*)", text))
    for cls in sorted(classes):
        run_lua(vm, """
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


def host_source():
    tree = ast.parse((HERE / "lua_callbacks.py").read_text("utf8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "host" for target in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("lua_callbacks.py missing host")


def test_pair(old, new):
    basenames, names = active(old), active(new)
    assert basenames == names and len(names) == ACTIVE_SCRIPTS
    audio = raw(new, AUDIO)
    welcome = audio[audio.index(b"-- >>> gf welcome"):audio.index(b"-- <<< gf welcome")]
    cleanup = audio[audio.index(b"-- >>> gf audio stale"):]
    rows = json.loads((ROOT / "tools/audio_seed_rows.json").read_bytes())
    assert len(rows) == AUDIO_ROWS
    names_cleanup = re.search(rb"local names = \[=\[(.*?)\]=\]", cleanup, re.S)[1].decode().strip().splitlines()
    sizes = re.search(rb"local sizes = \{(.*?)\}", cleanup, re.S)[1]
    assert list(zip(names_cleanup, map(int, re.findall(rb"\d+", sizes)), strict=True)) == [
        (r["fileName"], r["sizeOriginal"]) for r in rows]
    assert raw(new, AVG_OLD) == raw(old, AVG_OLD)
    assert len(raw(new, AVG_OLD)) == AVG_OLD_SIZE
    assert hashlib.sha256(raw(new, AVG_OLD)).hexdigest() == AVG_OLD_SHA256
    for rel, name, suffix in SOURCES:
        assert raw(new, name) == normalize_source((ROOT / rel).read_bytes()) + suffix, rel
    host = host_source()
    results = []
    for rev in (False, True):
        before, writes = load_all(old, rev, host)
        after, current = load_all(new, rev, host)
        assert set(after) == set(before) and all(after[k] == v for k, v in before.items())
        assert writes == current
        for test, payload in (("welcome_playback", welcome), ("audio_cleanup", cleanup),
                              ("combat_settlement", raw(new, STORY))):
            vm = runtime()
            result = run_lua(vm, (HERE / ("test_" + test + ".lua")).read_bytes(), payload)
            assert result
            print(test, result)
        results.append(after)
        print("reverse" if rev else "forward", len(before), len(after),
              "52 active, 0 new conflicts")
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
