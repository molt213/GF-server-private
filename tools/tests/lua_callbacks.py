"""在 Lua 5.3 VM 逐个调用 3060 和 3010 的回调。需显式配置 lupa.lua53。

直接执行读工作树。成品入口用 runpy.run_path 的 init_globals 传入 patches，
键为脚本名，值为成品字节。默认校验连接与购买，传 product_order 后在同一 VM
加载立绘和剧情，由 test_avg_portraits.py 继续执行并核对38 个及新增好友回调。
"""
from pathlib import Path
import hashlib
import json
from lupa.lua53 import LuaRuntime

if not __debug__:
    raise RuntimeError("Lua callback tests require Python assertions")


def read_patch(name):
    if "patches" not in globals():
        return (Path(__file__).resolve().parents[2] / "docs/patches" / (name + ".lua")).read_bytes()
    supplied = globals()["patches"]
    if not isinstance(supplied, dict) or not isinstance(supplied.get(name), bytes) or not supplied[name]:
        raise ValueError("missing or invalid patch bytes: " + name)
    return supplied[name]


host = r"""
assert(_VERSION=="Lua 5.3")
hooks, called, collisions, errors, owners = {}, {}, {}, {}, {}
local registered, active, owner = {}, {}, nil
local denied, globals = 0, 0
local function record(msg)
 if msg:find("failed") or msg:find("error") or msg:find("unavailable") then errors[#errors+1]=msg end
end
local function register(cls,k,f,auto)
 local name,slot=cls.name.."."..k,"__Hotfix0_"..k
 local first=registered[name]
 -- xlua.hotfix 的七个 void 回调自行临时解挂，再装回原函数。
 if not f and active[name] and hooks[name] then
  hooks[name],cls[slot]=nil,nil
  return
 end
 if not f or cls[slot] or hooks[name] or (first and (not active[name] or first.fn~=f)) then
  collisions[#collisions+1]=name
  error("duplicate or invalid hook "..name)
 end
 if not first then
  local function invoke(...)
   assert(hooks[name] and cls[slot]==hooks[name] and not active[name],name)
   called[name]=(called[name] or 0)+1
   active[name]=true
   -- hotfix_ex 在原方法执行时临时撤钩。仅测试自行复装的回调能否从异常中恢复。
   local wrapper=hooks[name]
   if auto then hooks[name],cls[slot]=nil,nil end
   local out=table.pack(pcall(f,...))
   if auto and out[1] then hooks[name],cls[slot]=wrapper,wrapper end
   active[name]=nil
   assert(hooks[name]==wrapper and cls[slot]==wrapper,"lost hook "..name)
   if not out[1] then error(out[2],0) end
   return table.unpack(out,2,out.n)
  end
  first={cls=cls,slot=slot,fn=f,wrapper=invoke}
  registered[name],owners[name]=first,owner
 end
 hooks[name],cls[slot]=first.wrapper,first.wrapper
end
local util={hotfix_ex=function(cls,k,f) register(cls,k,f,true) end}
xlua={private_accessible=function(c) assert(c) end,hotfix=register}
local stdout=print
function print(s) record(s) stdout(s) end
function typeof(t) return t end
function container()
 return {Count=0,Add=function(self,x) assert(not self[x.id]) self[x.id]=x self.Count=self.Count+1 end,
 GetDataById=function(self,id) return self[id] end,ContainsKey=function(self,id)return self[id]~=nil end}
end
function row(t)
 t.Contains=function(self,k) return self[k]~=nil end
 t.GetValue=function(self,k)
  if type(self[k])=='table' then return self[k] end
  return {Int=self[k],String=tostring(self[k])}
 end
 return t
end
-- 只允许大破设置写到内存，pcall 吞掉的写盘尝试也必须被记录。
local function forbidden()
 denied=denied+1
 error("unexpected I/O")
end
local blocked=setmetatable({},{__index=function() return forbidden end})
prefs={reads=0,writes=0}
local file=setmetatable({},getmetatable(blocked))
local function checkPath(path)
 if path~="mock/gf_damage24_prefs.txt" then forbidden() end
end
function file.Exists(path)
 checkPath(path)
 return prefs.value~=nil or prefs.fault
end
function file.ReadAllText(path)
 checkPath(path)
 prefs.reads=prefs.reads+1
 assert(not prefs.fault,"fixture read")
 return assert(prefs.value)
end
function file.WriteAllText(path,text)
 checkPath(path)
 prefs.writes=prefs.writes+1
 assert(not prefs.fault,"fixture write")
 prefs.value=text
end
refreshed,updates=0,0
CS={Request={},TargetTrainGameData={name='TargetTrainGameData'},ConnectionController={name='ConnectionController',
 EnqueueAndRequest=function(req) return req end,ReLogin=function() return 53 end},
 CommonSceneManagerController={instance={needResetBuildScene=true}},
 RequestHomeData={name='RequestHomeData'},RequestGiveGiftToGun={name='RequestGiveGiftToGun'},
 RequestStartAutoMission={name='RequestStartAutoMission'},MallGood={name='MallGood'},
 DeploymentController={name='DeploymentController'},DeploymentSpotController={},Belong={enemy=2},
 DeploymentBackgroundController={Instance={listSpot=container()}},
 CommonGuideController={name='CommonGuideController'},GuideManagerController={name='GuideManagerController'},
 GuideType={isHomeToFormation=4,isFormation=5,isFormationBuildTeam=6,isGoHome=38,
 isHomeToFormation2=7,isFormation2Type1=8,isFormation2Type2=9,isFormation2=10,
 isHomeToBuild=11,isFactoryBuild=12,isHomeToFeed=13,isFeed=14,isHomeToCombine=15,
 isCombine=16,isHomeToQuest=25,isQuest2=27,isHomeToAutoMission=28,isAutoMission=29,
 isHomeToOperation=36,isOperation=37,isHomeToDormNew=196,isDormToDataAnalysisNew=197,End=221},
 System={Boolean={},IO={File=file,FileStream=forbidden,StreamWriter=forbidden},
 Array={CreateInstance=function(t,n) assert(t==CS.System.Boolean and n==0) return {Length=n} end}},
 GameData={name='GameData',listGun=container(),listMission=container(),listMissionInfo=container(),
 listAutoMissionAction={Count=0,Add=function(self,x) self[0]=x self.Count=1 end},
 AnalysisMissionResult=function() return 91 end,UpdateTeamList=function() updates=updates+1 end},
 GF={Battle={BattleController={Instance={}},Gun=function(id,gid,b) assert(b==false) return {id=id,gid=gid} end}},
 Mission=function(r)return {id=tonumber(r.mission_id),winCount=0,counter=0} end,
 AutoMissionAction=function(r)return {info={missionId=r.auto_mission_id},restTime=30,listTeamId={Count=1,[0]=2}} end,
 UnityEngine={Debug={},Application={persistentDataPath="mock"},
 Object={FindObjectsOfType=function() return {Length=1,[0]={RefreshUIAfterGift=function() refreshed=refreshed+1 end}} end}}}
CS.UnityEngine.SystemInfo={graphicsDeviceType="OpenGLES3"}
CS.Utility={loadedLevelName="Formation"}
for name in ("GashaponController PlayerReturnPVCtrl PlayerRecallCtrl HomeController HomeAdjutantController AdjutantInfo "..
             "CommonController RequestGetBonus PassBuyPassBoxController PassOrderUserData PassOrderController CommonTopController "..
             "GunStateController GunInfo AVGPicController DialoguePicHolder PicControlEffect ResManager"):gmatch("%S+") do
 CS[name]={name=name}
end
CS.ConfigData={name="ConfigData",showHurt=false,showHurtNORMAL=0,showSkinHurt=0,showSkinHurtNORMAL=false}
CS.LoadLevel={StoreRoom={value=5},Dorm={value=1},IllustratedBook={value=4}}
CS.PicControlEffect.Effect={Tongxun=1}
CS.System.Convert={ToInt32=function(n) return n.value end}
-- 成品不能访问宿主的 hooks、文件系统、Python 桥或 Lua 模块加载器。
local base={CS=CS,xlua=xlua,typeof=typeof,print=print,io=blocked,os=blocked,
 require=function(k) assert(k=="xlua.util") return util end,
 rawget=rawget,setmetatable=setmetatable,math=math,table=table,string=string,select=select,next=next,
 type=type,tonumber=tonumber,tostring=tostring,pairs=pairs,ipairs=ipairs,
 assert=assert,error=error,pcall=pcall}
local env=setmetatable({},{__index=base,__newindex=function(_,k)
 globals=globals+1
 error("unexpected global "..k)
end})
base._G=env
local function checkSlots()
 assert(denied==0 and globals==0 and not next(env),"unexpected I/O or global")
 assert(not next(active),"active hook")
 for name,r in pairs(registered) do
  assert(CS[r.cls.name]==r.cls and r.cls[r.slot]==r.wrapper and hooks[name]==r.wrapper,name)
 end
end
function checkHooks()
 checkSlots()
 assert(not next(collisions),"hook conflict")
end
local function loadChunk(label,script)
 owner=label
 assert(load(script,"@"..label,"t",env))()
 owner=nil
end
function installChunk(label,script)
 loadChunk(label,script)
 checkHooks()
 assert(not next(errors),errors[1])
end
-- 最后才故意重装。重复尝试单列，不能混进正常加载或吞掉非冲突错误。
function reloadChunk(label,script)
 local before=#collisions
 local ok,err=pcall(loadChunk,label,script)
 owner=nil
 assert(#collisions>before,"expected duplicate attempt")
 if not ok then assert(err:find("duplicate or invalid hook "..collisions[before+1],1,true),err) end
 checkSlots()
 assert(not next(errors) and prefs.writes==0)
 return table.concat(collisions,",",before+1),ok
end
"""

CONNECTION = {
    "TargetTrainGameData.SaveRecordToLocal",
    "ConnectionController.ReLogin", "ConnectionController.EnqueueAndRequest",
    "RequestHomeData.SuccessJsonHandleData", "RequestGiveGiftToGun.SuccessJsonHandleData",
    "GameData.AnalysisMissionResult", "RequestStartAutoMission.SuccessJsonHandleData",
    "DeploymentController.RequestStartTurnHandle", "MallGood.RequestBuyGoodHandle",
    "GuideManagerController.Skip", "CommonGuideController.RequestSetGuideInfo",
    "CommonGuideController.ChangeGuideStatus", "CommonGuideController.SetGuideFinish",
    "CommonGuideController.InstantiateGuideCanvas", "GuideManagerController.InvokeShowSkipRight",
    "GuideManagerController.InvokeShowSkipLeft", "GashaponController.UpdateCurrentGashaPoolExchangCoin",
    "PlayerReturnPVCtrl.StartPlayPV", "HomeAdjutantController.InitAdjutant", "CommonController.PlayAudio",
}
PASS = {
    "PassBuyPassBoxController.Start", "PassOrderUserData.UnlockLevel",
    "PassBuyPassBoxController.InitData", "PassBuyPassBoxController.RefreshPriceLabel",
    "PassBuyPassBoxController.Update", "RequestGetBonus.SuccessHandleData",
}
DAMAGE = {
    "ConfigData.CheckHexieOpen", "GunInfo.CheckSkinIdCanShowDamage",
    "GunStateController.InitUIElements", "GunStateController.SwichPic",
    "GunStateController.SwichPicLive2D", "GunStateController.OnClickPic",
    "GunStateController.OnClickReturn", "GunStateController.LoadPic",
}
PORTRAIT = {
    "AVGPicController.UpdatePic", "DialoguePicHolder.SetSprite",
    "PicControlEffect.ShowMessageEffect", "PicControlEffect.ShowOriginal",
}
GROUPS = {
    "pass_buy_3010": PASS, "connection_3060": CONNECTION,
    "damage24_wip": DAMAGE, "portrait23_avg_fix": PORTRAIT,
}
assert [len(names) for names in GROUPS.values()] == [6, 20, 8, 4]
connection_digest = hashlib.sha256(read_patch("connection_3060")).hexdigest()
legacy_guide = "patches" in globals() and connection_digest in {
    "206f9062852665d746b4a16ec40459bd3cdb242848232b1f46a444b82315f704",
    "8d4e64b470104a4b86252e0ec5f29ca60dc1ac6984dda41298c59bb1a0f3e421",
}
friend_gate = not (legacy_guide or ("patches" in globals() and connection_digest ==
                                   "af9ac6925855b123d0f3ae76e1dfee4b36549aebbe796d219c81421154b7be21"))
if friend_gate:
    CONNECTION.add("HomeController.RequestHomeDataHandler")
expected = CONNECTION | PASS
all_hooks = expected | DAMAGE | PORTRAIT
assert len(expected) == 26 + friend_gate and len(all_hooks) == 38 + friend_gate


def runtime(order, *, vulkan=False, occupied=None, meta=False, settings=None, fault=False):
    vm = LuaRuntime(register_eval=False, register_builtins=False)
    vm.execute(host)
    env = vm.globals()
    if vulkan:
        env.CS.UnityEngine.SystemInfo.graphicsDeviceType = "Vulkan"
    env.prefs.value, env.prefs.fault = settings, fault
    exclude = set()
    if occupied:
        cls, method = occupied.split(".")
        slot = "__Hotfix0_" + method
        vm.execute("""
            local cls,slot,meta=...
            local old=function() return 99 end
            if meta then setmetatable(cls,{__index={[slot]=old}}) else cls[slot]=old end
        """, env.CS[cls], slot, meta)
        exclude = {occupied}
        if cls == "GunStateController":
            exclude = {k for k in DAMAGE if k.startswith(cls + ".") and not k.endswith(".InitUIElements")}
    want = {}
    for label in order:
        env.installChunk(label, selected[label])
        want.update({k: label for k in GROUPS[label] - exclude})
        assert dict(env.owners) == want and set(env.hooks) == set(want), (label, set(env.hooks) ^ set(want))
    if occupied:
        assert env.CS[cls][slot]() == 99, occupied
    return vm


def check_reload(vm, order):
    # 190322 并不幂等。GunData 的三个错误在包内 pcall，其余脚本首个冲突向外抛出。
    blocked = {
        "pass_buy_3010": "PassBuyPassBoxController.Start",
        "connection_3060": "ConnectionController.ReLogin",
        "damage24_wip": "ConfigData.CheckHexieOpen,GunInfo.CheckSkinIdCanShowDamage,GunStateController.InitUIElements",
        "portrait23_avg_fix": "AVGPicController.UpdatePic",
    }
    env = vm.globals()
    calls = dict(env.called)
    for label in order:
        names, handled = env.reloadChunk(label, selected[label])
        assert names == blocked[label] and handled == (label == "damage24_wip"), (label, names)
        print("RELOAD blocked by host", names, "caught inside patch" if handled else "propagated")
    assert set(env.hooks) == all_hooks and dict(env.called) == calls
    print(f"PASS same VM: {len(all_hooks)} bindings retained, 6 duplicate attempts blocked, patches not idempotent")


def check_occupied():
    # 同时模拟直接绑定与 xLua 类元表已有委托。
    cases = {
        "connection_3060": ("MallGood.RequestBuyGoodHandle", "CommonGuideController.InstantiateGuideCanvas",
                            "GuideManagerController.InvokeShowSkipRight", "GuideManagerController.InvokeShowSkipLeft",
                            "GashaponController.UpdateCurrentGashaPoolExchangCoin"),
        "damage24_wip": sorted(k for k in DAMAGE if k.startswith("GunStateController.") and
                               not k.endswith(".InitUIElements")),
        "portrait23_avg_fix": ("DialoguePicHolder.SetSprite",),
    }
    for group, names in cases.items():
        for name in names:
            for meta in (True, False):
                runtime([group], occupied=name, meta=meta)
    if friend_gate:
        for meta in (True, False):
            runtime(["connection_3060"], occupied="HomeController.RequestHomeDataHandler", meta=meta)
    print(f"PASS {11 + friend_gate} occupied hooks, direct and metatable")


order = globals().get("product_order", ("connection_3060", "pass_buy_3010"))
if "product_order" in globals():
    assert "patches" in globals() and order in (tuple(GROUPS), tuple(reversed(GROUPS)))
selected = {label: read_patch(label) for label in order}
print("Lua input:", "explicit script bytes" if "patches" in globals() else "working tree")
assert b"RequestAttendanceInfoHandle" not in selected["connection_3060"]
if "product_order" in globals():
    check_occupied()
lua = runtime(order)
g = lua.globals()
vulkan = runtime(["connection_3060"], vulkan=True)
assert set(vulkan.globals().hooks) == CONNECTION
assert not list(vulkan.globals().collisions.values()) and not list(vulkan.globals().errors.values())
lua.execute("""
local d=CS.GameData
local cc=CS.ConnectionController
local logins,queued=0,0
cc.ReLogin=function(...)
 assert(select("#",...)==0 and not CS.CommonSceneManagerController.instance.needResetBuildScene)
 logins=logins+1
 return 53
end
assert(hooks["ConnectionController.ReLogin"]()==53 and logins==1)
assert(not CS.CommonSceneManagerController.instance.needResetBuildScene)
local r={functionName='Index/getResourceInMail',complateHandler=function() return 77 end,
 GetJson=function()return row({gun_with_user_add_list={Count=1,[0]=row({id=9,gun_id=4})}}) end}
local incoming={functionName="noop"}
cc.EnqueueAndRequest=function(req)
 queued=queued+1
 assert(req==(queued==1 and incoming or r))
 return req
end
cc.currentRequest={sceneName="Home",timeOut=true}
cc.existsRequest=true
assert(hooks["ConnectionController.EnqueueAndRequest"](incoming)==incoming and not cc.existsRequest)
cc.currentRequest=nil
assert(hooks["ConnectionController.EnqueueAndRequest"](r)==r and queued==2)
assert(r.complateHandler({text='{}'})==77 and d.listGun[9].gid==4)
local old=d.listGun[9]
local native=0
local t={}
local home=row({gf_guide_roster={Count=1,[0]=row({id=9,gun_id=5})},index_getmaillist={Count=0}})
function t:SuccessJsonHandleData(x)
 assert(self==t and x and (native>0 or x==home))
 native=native+1
 return 7
end
assert(select("#",hooks["RequestHomeData.SuccessJsonHandleData"](t,home))==0 and native==1)
assert(d.listGun.Count==1 and old==d.listGun[9])
assert(hooks["RequestGiveGiftToGun.SuccessJsonHandleData"](t,row({gf_gift_after=row({gun_with_user_id=9,gun_exp=3000,gun_level=6,favor=21,life=73})}))==7)
assert(old.experience==3000 and old.level==6 and old.favor==21 and old.life==73 and refreshed==1)
hooks["RequestGiveGiftToGun.SuccessJsonHandleData"](t,row({status=0}))
assert(refreshed==1 and native==3)
d.listMissionInfo[5]={id=5}
local result=row({gf_story_rows={Count=2,[0]=row({mission_id=5,is_open=1,counter=2}),[1]=row({mission_id=6,is_close=1})}})
assert(hooks["GameData.AnalysisMissionResult"](result)==91)
hooks["GameData.AnalysisMissionResult"](result)
assert(d.listMission.Count==1 and d.listMission[5].counter==2 and not d.listMission[6])
t.isQuick=0 t.autoMissionInfo={missionId=5} t.listTeamIds={Count=1,[0]=2}
local timed=row({auto_mission_act_info={Count=1,[0]=row({auto_mission_id=5})}})
local auto=hooks["RequestStartAutoMission.SuccessJsonHandleData"]
assert(select("#",auto(t,timed))==0)
assert(d.listAutoMissionAction.Count==1 and native==3 and t.mission==d.listMission[5])
t.isQuick=1
assert(select("#",auto(t,timed))==0 and native==4)
print("PASS relogin, mail, home, gift, locked/unlocked, timed and quick")
""")


# 190313 两次 startTurn 的独立摘录，仅保留回调消费的五个字符串字段。
_STORY_HISTORY = [
    [
        dict(mission_id="5", counter="1", win_counter="1", is_open="1", is_close="0"),
        dict(mission_id="6", counter="0", win_counter="0", is_open="1", is_close="0"),
        dict(mission_id="11", counter="0", win_counter="0", is_open="1", is_close="0"),
    ],
    [
        dict(mission_id="6", counter="1", win_counter="1", is_open="1", is_close="0"),
        dict(mission_id="7", counter="0", win_counter="0", is_open="1", is_close="0"),
    ],
]


def replay_history(lua, history):
    # 每项独立固定 (关卡、尝试次数、胜场)。不从回包推导预期或反造输入。
    checks = (((5, 1, 1), (6, 0, 0), (11, 0, 0)), ((6, 1, 1), (7, 0, 0)))
    if not isinstance(history, list) or len(history) != len(checks):
        raise ValueError("190313 history requires two settlements")
    g = lua.globals()
    d = g.CS.GameData
    for index, (rows, check) in enumerate(zip(history, checks), 1):
        label = f"190313 settlement {index}"
        if not isinstance(rows, list) or len(rows) != len(check):
            raise ValueError(label + ": missing or extra rows")
        d.listMission = g.container()
        d.listMissionInfo = g.container()
        arr = lua.table(Count=len(rows))
        for j, (r, (mid, count, wins)) in enumerate(zip(rows, check)):
            if r != dict(mission_id=str(mid), counter=str(count), win_counter=str(wins),
                         is_open="1", is_close="0"):
                raise ValueError(f"{label} row {j + 1}: wrong fields, types or counts")
            d.listMissionInfo[mid] = lua.table(id=mid)
            arr[j] = g.row(lua.table_from(r))
        response = g.row(lua.table(mission_win_result=g.row(lua.table(gf_story_rows=arr))))
        for delivery in (1, 2):
            stage = f"{label} delivery {delivery}"
            assert g.hooks["GameData.AnalysisMissionResult"](response, True) == 91, stage
            found = {k for k in d.listMission if type(k) is int}
            assert found == {m for m, _, _ in check} and d.listMission.Count == len(check), stage
            for mid, count, wins in check:
                mission = d.listMission[mid]
                assert (mission.id, mission.counter, mission.winCount) == (mid, count, wins), stage
    print("PASS 190313 historical projections: 2 settlements, 2 deliveries each")


replay_history(lua, globals().get("history", _STORY_HISTORY))

lua.execute(r"""
local d=CS.GameData
local apply=hooks["GameData.AnalysisMissionResult"]
-- 与历史回放分离，合成拒单和恢复场景自行建立已解锁的两关。
d.listMission=container()
d.listMissionInfo=container()
for _,id in ipairs({6,7}) do
 d.listMissionInfo[id]={id=id}
 d.listMission:Add({id=id,winCount=0,counter=0})
end
local old=d.listMission[6]
old.winCount=9 old.counter=12
d.listMissionInfo[8]={id=8}
d.listMissionInfo[9]={id=9}
local rows={Count=7,[0]=row({mission_id=6,is_open=1,counter=1,win_counter=1}),
 [1]=row({mission_id=9,is_open=0}),[2]=row({mission_id=9,is_open=1,is_close=1}),
 [3]=row({mission_id=9}),[4]=row({mission_id=111111,is_open=1}),
 [5]={},[6]=row({mission_id=8,is_open=1,counter=2})}
local win=row({mission_win_result=row({gf_story_rows=rows})})
local native=d.AnalysisMissionResult
d.AnalysisMissionResult=function(data,flag) assert(data==win and flag==true) return false end
assert(apply(win,true)==false)
d.AnalysisMissionResult=native
apply(win,false)
apply(row({mission_lose_result=row({gf_story_rows=rows}),gf_story_rows=rows}),true)
apply(row({mission_win_result=row({})}),true)
assert(d.listMission.Count==2)
local ctor=CS.Mission
CS.Mission=function(r)
 assert(not r)
 return setmetatable({counter=0,winCount=0},{__newindex=function(t,k,v)
  if k=='missionInfo' then rawset(t,'id',v.id) end
  rawset(t,k,v)
 end})
end
assert(#errors==0)
assert(apply(win,true)==91)
-- 第 6 行故意传入无 Contains 的对象，单行错误须被保护并继续处理第 7 行。
assert(#errors==1 and errors[1]=="callback failed\n")
errors={}
CS.Mission=ctor
assert(d.listMission.Count==3 and d.listMission[8].counter==2 and not d.listMission[9])
assert(old==d.listMission[6] and old.counter==12 and old.winCount==9)
print("PASS native rejection, loss, missing or closed, fallback constructor, malformed sibling, no rollback")
""")
print("PASS synthetic mission results: 2 scenarios (open/closed, rejection/recovery)")

# 同一宿主连续触发新旧挂接。保留原生调用顺序、返回值和原有编队实例。
lua.execute("""
local d=CS.GameData
local paints,turns=0,0
local spots=CS.DeploymentBackgroundController.Instance.listSpot
local enemy={id=106,spotAction={belong=1},UpdateColor=function(self,side,force)
 assert(turns==1 and side==2 and force==false)
 paints=paints+1
end}
spots:Add(enemy)
spots:Add({id=99,spotAction={belong=1},UpdateColor=function() error("friendly spot") end})
local turn={}
function turn:RequestStartTurnHandle(data)
 assert(self==turn and data and not CS.DeploymentController.__Hotfix0_RequestStartTurnHandle)
 turns=turns+1 enemy.spotAction.belong=2 return 17
end
local ids={Count=3,[0]={Int=106},[1]={Int=99},[2]={Int=404}}
local start=hooks["DeploymentController.RequestStartTurnHandle"]
assert(start(turn,row({gf_enemy_surround=ids}))==17)
assert(start(turn,row({gf_enemy_surround=ids,night_spots={}}))==17)
assert(start(turn,row({}))==17 and turns==3 and paints==1)

local prev,orders=updates,0
local buy=hooks["MallGood.RequestBuyGoodHandle"]
local good={}
function good:RequestBuyGoodHandle(data)
 assert(self==good and data and not CS.MallGood.__Hotfix0_RequestBuyGoodHandle)
 if orders==0 then assert(not d.listGun[42] and updates==prev) end
 orders=orders+1
 return 77,nil,"ok",nil
end
local batch={Count=2,[0]=row({id="42",gun_id="46"}),[1]=row({id=9,gun_id=10})}
local reply=row({status=1,gf_gun_add_list=batch})
local ret=table.pack(buy(good,reply))
assert(ret.n==4 and ret[1]==77 and ret[2]==nil and ret[3]=="ok" and ret[4]==nil)
assert(d.listGun.Count==2 and d.listGun[42].gid==46 and d.listGun[9].gid==4 and updates==prev+1)
local gun=d.listGun[42]
buy(good,reply)
buy(good,row({status=0,gf_gun_add_list=batch}))
buy(good,row({status=1}))
assert(orders==4 and updates==prev+2 and gun==d.listGun[42] and d.listGun.Count==2)

local bits={Length=221}
for i=0,220 do bits[i]=false end
bits[4]=true
local c={arrGuideStatus=bits,currentGuide=12}
CS.CommonGuideController.Instance=c
local sends,skips,finished=0,0,0
local function send(self)
 assert(self.arrGuideStatus==bits and bits.Length==221)
 sends=sends+1
end
function c:RequestSetGuideInfo()
 return (hooks["CommonGuideController.RequestSetGuideInfo"] or send)(self)
end
local manager={currentGuide=12}
function manager:Skip()
 skips=skips+1
 local a=c.arrGuideStatus
 assert(a.Length==0)
 for i=0,a.Length-1 do a[i]=true end
 c.currentAction=function() finished=finished+1 end
 c:RequestSetGuideInfo()
end
hooks["GuideManagerController.Skip"](manager)
c.currentAction()
assert(sends==1 and skips==1 and finished==1 and c.arrGuideStatus==bits)
for i=0,220 do assert(bits[i]==(i==4 or i==11 or i==12)) end
function c:ChangeGuideStatus(url)
 if url=="Operation/startOperation" then bits[36]=true bits[37]=true end
end
function c:SetGuideFinish(k) bits[k]=true end
for n=1,2 do
 hooks["CommonGuideController.ChangeGuideStatus"](c,"Gun/teamGun")
 assert(not bits[7] and not bits[10])
 hooks["CommonGuideController.ChangeGuideStatus"](c,"Operation/startOperation")
 hooks["CommonGuideController.SetGuideFinish"](c,8)
 assert(sends==3 and bits[36] and bits[37] and bits[8] and not bits[9])
end
manager.currentGuide=196
c.currentGuide=196
hooks["GuideManagerController.Skip"](manager)
assert(sends==4 and skips==2 and bits[196] and bits[197] and not bits[195] and not bits[198])
""")
lua.execute("""
-- 故意让新旧字段共存。原生回调接管实例时，不许 Lua 抢建或事后再刷新队伍。
local cc,d,battle=CS.ConnectionController,CS.GameData,CS.GF.Battle
local enqueue=hooks["ConnectionController.EnqueueAndRequest"]
local send,gun=cc.EnqueueAndRequest,battle.Gun
local before,synced,native=updates,0,0
cc.EnqueueAndRequest=function(r) return r end
battle.Gun=function(id,gid,collect)
 assert(collect==false)
 synced=synced+1
 return gun(id,gid,collect)
end
local function packageFor(id)
 return row({guns={Count=1,[0]=row({gun_with_user_id=id,gun_id=97})}})
end
local function consume(pkg)
 local g=pkg:GetValue("guns")[0]
 assert(not d.listGun[g.gun_with_user_id] and synced==0)
 d.listGun:Add({id=g.gun_with_user_id,gid=g.gun_id})
 native=native+1
end
local mail=packageFor(51)
mail.gun_with_user_add_list={Count=1,[0]=row({id="51",gun_id="97"})}
local r={functionName="Index/getResourceInMail",GetJson=function() return mail end,
 complateHandler=function(www) assert(www.text=="reward") consume(mail) return 73 end}
assert(enqueue(r)==r and r.complateHandler({text="reward"})==73)
local good={RequestBuyGoodHandle=function(self,data)
 for i=0,data.prize.Count-1 do consume(data.prize[i]) end
 return 77,nil,"ok"
end}
local data=row({status=1,prize={Count=2,[0]=packageFor(52),[1]=packageFor(53)},
 gf_gun_add_list={Count=1,[0]=row({id="52",gun_id="97"})}})
local ret=table.pack(hooks["MallGood.RequestBuyGoodHandle"](good,data))
assert(ret.n==3 and ret[1]==77 and ret[2]==nil and ret[3]=="ok")
assert(native==3 and synced==0 and updates==before and d.listGun.Count==5)
for _,route in ipairs({"Giftbox/open","Index/QuickGetQuestsResourceInMails","Index/quickGetResourceInMails"}) do
 local cb=function() return 81 end
 local req={functionName=route,complateHandler=cb}
 assert(enqueue(req)==req and req.complateHandler==cb)
end
local home=row({gf_guide_roster={Count=2,[0]=row({id=51,gun_id=4}),[1]=row({id=54,gun_id=358})},
                index_getmaillist={Count=0}})
for i=1,2 do hooks["RequestHomeData.SuccessJsonHandleData"]({SuccessJsonHandleData=function() end},home) end
assert(synced==1 and d.listGun[51].gid==97 and d.listGun[54].gid==358 and d.listGun.Count==6)
cc.EnqueueAndRequest,battle.Gun=send,gun
print("PASS native mail + two mall prizes: 3 instances, 0 Lua additions; home: 1 Collect=false")
""")
lua.execute("""
-- 二队未达标保留原生画布，达到门槛后只同步 7 和 10。
local guns={Count=7,GetDataByIndex=function(self,i) return {id=i+1,teamId=i<5 and 1 or 2} end}
CS.GameData.listGun=guns
CS.UnityEngine.Object.FindObjectOfType=function() end
local a={Length=221}
for i=0,220 do a[i]=false end
local native,sent=0,0
local c={arrGuideStatus=a,CheckGuide=function() return false end,
 InstantiateGuideCanvas=function() native=native+1 end,RequestSetGuideInfo=function() sent=sent+1 end}
local canvas=hooks["CommonGuideController.InstantiateGuideCanvas"]
canvas(c,"TextGuide/Guide-Formation2Type2",9)
assert(native==1 and sent==0)
guns.Count=10
canvas(c,"TextGuide/Guide-Formation2Type2",9)
assert(native==1 and sent==1)
for i=0,220 do assert(a[i]==(i==7 or i==10)) end
for _,side in ipairs({"Right","Left"}) do
 local calls,raised=0,0
 local button={gameObject={activeInHierarchy=true},GetSiblingIndex=function() return 4 end,
  SetAsLastSibling=function() assert(calls==1) raised=raised+1 end}
 local mask={gameObject={activeInHierarchy=true},GetSiblingIndex=function() return 12 end}
 local parent={Find=function(_,name)
  if name=="MaskImage" then return mask end
  assert(name==side.."SkipButton") return button
 end}
 local name="InvokeShowSkip"..side
 local manager={transform={parent=parent},[name]=function() calls=calls+1 end}
 hooks["GuideManagerController."..name](manager)
 mask.gameObject.activeInHierarchy=false
 hooks["GuideManagerController."..name](manager)
 assert(raised==1 and calls==2)
end

local d=CS.GameData
d.listGashaInfo={Count=2,[0]={id=2025},[1]={id=22135}}
local u={[2025]=99,[22135]=0}
d.userInfo=u
function u:GetGashaPoolExchangeCoinByPoolId(id) return self[id] end
function u:SetGashaPoolExchangeCoinByPoolId(id,total) self[id]=total end
local update=hooks["GashaponController.UpdateCurrentGashaPoolExchangCoin"]
local pool={UpdateCurrentGashaPoolExchangCoin=function(self,total) u[2025]=total return 42 end}
for _,value in ipairs({110,0}) do
 assert(update(pool,value)==42 and u[2025]==value and u[22135]==value)
end

local pv=hooks["PlayerReturnPVCtrl.StartPlayPV"]
local dest,muted,volume,restore
local child={name="Vedio",gameObject={SetActive=function(_,v) muted=not v end}}
local recall={transform={Find=function(_,k) assert(k=="Vedio") return child end}}
local ctrl={StartPlayPV=function(self) self.started=true end,
 gameObject={GetComponentInChildren=function(_,k) assert(k==CS.PlayerRecallCtrl) return recall end}}
CS.CommonController.GotoScene=function(name) dest=name end
CS.ConfigData.BGMValue=0.5
CS.CommonAudioController={SetBGMSoundVolume=function(v) volume=v end}
CS.CommonController.Invoke=function(f,t,r,repeatCall)
 assert(t==0 and r==recall and not repeatCall) restore=f
end
assert(select("#",pv(ctrl))==0)
assert(ctrl.started and recall.isPlaying and muted and not volume and not dest)
restore()
assert(volume==0.5 and not dest)
ctrl.StartPlayPV=function() error("load") end
local prior=#errors
pv(ctrl)
assert(dest=="Home" and #errors==prior+1 and errors[#errors]=="[returnback] PV load failed, returning Home")
table.remove(errors)

local info={gunInfo={},isSingle=true,isDamage=false,skinid=0,adjutantSkinId=0,mod=0,
 GetVoiceDialogCode=function() return "demo" end}
local initialized,shown=0,0
local adj={isAdjutantLive2D=false,adjutantInfo=info,InitAdjutant=function() initialized=initialized+1 end}
CS.CommonAudioController={Instance={GetCharacterDialog=function(_,code,key)
 assert(code=="demo" and key=="HELLO") return "hello" end}}
CS.HomeController.Instance={adjutantController=adj,goDialogue={activeSelf=false},
 UpdateDialogText=function(_,text,visible) assert(text=="hello" and visible) shown=shown+1 end}
CS.HomeController.isLogin=true
local greet=hooks["HomeAdjutantController.InitAdjutant"]
assert(select("#",greet(adj))==0)
adj.isAdjutantLive2D=true
assert(select("#",greet(adj))==0)
assert(initialized==2 and shown==1)
local play=hooks["CommonController.PlayAudio"]
local plays=0
CS.CommonController.PlayAudio=function(button)
 plays=plays+1
 assert(button==(plays==1 and "Home" or "Tutorial"))
 return button
end
CS.Utility.loadedLevelName="Battle"
assert(play("Tutorial")==nil and play("Home")=="Home")
CS.Utility.loadedLevelName="Home"
assert(play("Tutorial")=="Tutorial" and plays==2)
""")

lua.execute("""
-- 伪造跨期确认必须被忽略，匹配当期才同步余额和付费层级。
local order={id=45}
local pass={extraBonus=0}
-- 506 不把整数键索引器导出为普通方法。缺键时禁止直接索引。
local map=setmetatable({ContainsKey=function(_,i) return i==45 end},{
 __index=function(_,i) if type(i)=="number" then assert(i==45) return pass end end})
local user={dynamicDataMap=map,HasActivePassOrder=function() return order end,
 UnlockLevel=function() return 0 end}
CS.PassOrderUserData.Instance=user
CS.PassOrderUserData.PassOrderUnLockType={PassOrderUnLockTypeAdvanced=2}
local unlock=hooks["PassOrderUserData.UnlockLevel"]
local tips,reads,writes={},0,0
CS.CommonController.LightMessageTips=function(text) tips[#tips+1]=text end
local function action(f) assert(type(f)=="function") return f end
CS.UnityEngine.Events={UnityAction=action,UnityEventBase={},InvokableCall=action}
local function event()
 return {GetType=function() return "ButtonClickedEvent" end,
  AddListener=function(self,f) assert(not self.cb) self.cb=action(f) end}
end
CS.System.Activator={CreateInstance=function(t) assert(t=="ButtonClickedEvent") return event() end}
local function button()
 local b={onClick=event()}
 b.click=function() b.onClick.cb() end
 return b
end
local function arrow()
 return {activeSelf=false,SetActive=function(self,v)
  assert(self.activeSelf~=v) self.activeSelf=v writes=writes+1
 end}
end
local function scroll()
 local list={x=0,onValueChanged={AddCall=function(self,f) assert(not self.cb) self.cb=action(f) end}}
 return setmetatable(list,{__index=function(s,k)
  assert(k=="horizontalNormalizedPosition") reads=reads+1 return s.x
 end})
end
local prefix="PassBuyPassBoxController."
local box={normalPassBuy_Btn=button(),deluxePassBtn_Buy_Btn=button(),currentOrder=order,
 normalPassBuyPrice_Tex={},deluxePassBtn_BuyPrice_Tex={},gameObject={activeInHierarchy=true},
 normalCount=4,deluxeCount=3,srNormalList=scroll(),srDeluxeList=scroll(),
 normalArrowLeft=arrow(),normalArrowRight=arrow(),deluxeArrowLeft=arrow(),deluxeArrowRight=arrow(),
 Start=function(self) self.started=true end,
 InitData=function(self,o) assert(o==order) self.currentOrder=o self:RefreshPriceLabel() end,
 RefreshPriceLabel=function(self)
  local hook=hooks[prefix.."RefreshPriceLabel"]
  if hook then return hook(self) end
  self.normalPassBuyPrice_Tex.text="30"
  self.deluxePassBtn_BuyPrice_Tex.text="30"
 end}
local page={buyPassController=box,currentOrder=order,Hidden=function(self) self.closed=true end,
 RefreshListUI=function(self) self.level=unlock(user,self.currentOrder.id) end,
 RefreshGetAllBtnStatus=function(self,force) self.refreshed=force end}
CS.UnityEngine.Object.FindObjectOfType=function(cls) assert(cls==CS.PassOrderController) return page end
local d=CS.GameData
d.userInfo={gem=100}
local lastRequest
local top,fx,reply,failure,requests=0,0,nil,nil,0
CS.CommonTopController.TriggerRefershResourceEvent=function() top=d.userInfo.gem end
CS.PassGetItemData=function() return {} end
CS.Performance=function(data) assert(data.normalPay) return data end
d.queuePerformance={Enqueue=function(_,obj) assert(obj.normalPay) end}
CS.UIManager={Instance={DequeuePerformance=function() fx=fx+1 end}}
setmetatable(CS.RequestGetBonus,{__call=function(_,id,t,p) assert(id==45 and t==99 and p==1) return {} end})
xlua.get_generic_method=function(cls,key)
 assert(cls==CS.ConnectionController and key=="CreateConnection")
 return function(t) assert(t==CS.RequestGetBonus) return function(req,cb,fail)
  assert(type(fail)=="function") requests=requests+1 reply,failure=cb,fail lastRequest=req
 end end
end
CS.ConnectionController.DecodeAndMapJson=function(text) return text end
assert(select("#",hooks["PassBuyPassBoxController.Start"](box))==0)
assert(box.started and box.normalPassBuyPrice_Tex.text=="钻石 30" and unlock(user,45)==0)
for i=1,2 do
 assert(select("#",hooks[prefix.."InitData"](box,order))==0)
 box:RefreshPriceLabel()
 assert(box.normalPassBuyPrice_Tex.text=="钻石 30" and box.deluxePassBtn_BuyPrice_Tex.text=="钻石 30")
end
for i=1,60 do hooks[prefix.."Update"](box) end
assert(reads==4 and writes==2 and not box.normalArrowLeft.activeSelf and box.normalArrowRight.activeSelf)
box.srNormalList.x=0.5
box.srNormalList.onValueChanged.cb()
box.srNormalList.onValueChanged.cb()
assert(reads==6 and writes==3 and box.normalArrowLeft.activeSelf and box.normalArrowRight.activeSelf)
d.userInfo.gem=29
box.normalPassBuy_Btn.click()
assert(requests==0 and d.userInfo.gem==29 and tips[#tips]:find("钻石不足"))
d.userInfo.gem=100
pass.isExpired=true
box.normalPassBuy_Btn.click()
pass.isExpired=false
box.currentOrder={id=44}
box.deluxePassBtn_Buy_Btn.click()
assert(requests==0 and d.userInfo.gem==100)
box.currentOrder=order
box.normalPassBuy_Btn.click()
reply({text=row({gf_bp=row({battlepass_id=44,gem=70,purchased=1})})})
assert(d.userInfo.gem==100 and unlock(user,45)==0 and fx==0)
box.deluxePassBtn_Buy_Btn.click()
local ack={text=row({gf_bp=row({battlepass_id=45,gem=70,purchased=1})})}
pass.isExpired=true
reply(ack)
pass.isExpired=false
reply({text=row({status=0,gf_bp=row({battlepass_id=45,gem=70,purchased=1})})})
assert(tips[#tips]:find("购买未成功") and pass.extraBonus==0 and d.userInfo.gem==100)
reply({text=row({gf_bp=row({battlepass_id=45,gem=-1,purchased=1})})})
assert(pass.extraBonus==0 and d.userInfo.gem==100 and top==0 and fx==0)
reply(ack)
reply(ack)
box.deluxePassBtn_Buy_Btn.click()
assert(requests==2 and tips[#tips]:find("已解锁"))
assert(pass.extraBonus==1 and unlock(user,45)==2 and unlock(user,44)==0)
assert(d.userInfo.gem==70 and top==70 and page.closed and page.level==2 and page.refreshed and fx==1)

-- 同一购买框切到 46 期，只有 TryGetValue 的宿主也必须能处理拒单和已购重放。
local current={isExpired=false,extraBonus=0}
order={id=46}
page.currentOrder=order
user.dynamicDataMap={TryGetValue=function(_,i) return i==46,i==46 and current or nil end}
setmetatable(CS.RequestGetBonus,{__call=function(_,id,t,p) assert(id==46 and t==99 and p==1) return {} end})
hooks[prefix.."InitData"](box,order)
assert(unlock(user,46)==0 and box.deluxePassBtn_BuyPrice_Tex.text=="钻石 30")
box.normalPassBuy_Btn.click()
assert(requests==3)
failure()
assert(tips[#tips]:find("网络") and current.extraBonus==0 and d.userInfo.gem==70)
box.deluxePassBtn_Buy_Btn.click()
assert(requests==4)
local nativeCalls=0
lastRequest.SuccessHandleData=function() nativeCalls=nativeCalls+1 return 17 end
local success=hooks['RequestGetBonus.SuccessHandleData']
local prefab={currentOrder=order,buyPassController=box,gameObject={scene={name=""}},
 RefreshListUI=function() nativeCalls=nativeCalls+100 end}
page.gameObject={scene={name="Pass"}}
page.refreshed=false
CS.UnityEngine.Object.FindObjectOfType=function() return nil end
CS.UnityEngine.Resources={FindObjectsOfTypeAll=function() return {[0]=prefab,[1]=page,Length=2} end}
local www={text=row({gf_bp=row({battlepass_id=46,gem=40,purchased=0}),gf_wallet_revision=2})}
assert(success(lastRequest,www)==17)
reply({})
success(lastRequest,www)
assert(page.refreshed and nativeCalls==1)
local other={SuccessHandleData=function() return 48,nil,51 end}
local a,b,c=success(other,www)
assert(a==48 and b==nil and c==51)
current.extraBonus=0
box.normalPassBuy_Btn.click()
success(lastRequest,{text=row({gf_bp=row({battlepass_id=46,gem=70,purchased=1}),gf_wallet_revision=1})})
assert(d.userInfo.gem==40 and current.extraBonus==0)
current.extraBonus=1
assert(current.extraBonus==1 and unlock(user,46)==2 and d.userInfo.gem==40 and top==40 and fx==1)
""")
lua.execute("""
local keys={ContainsKey=function(self,k) return self[k]~=nil end,
 Add=function(self,k,v) assert(self[k]==nil) self[k]=v end}
local d,bag=CS.GameData,{}
d.missionKeyNum=keys
d.SetItem=function(k,n) bag[k]=n end
local win=row({gf_zlsr_after={Count=3,[0]=row({key_id=1126200,number=25}),
 [1]=row({item_id=9020,number=3000}),[2]=row({item_id=9025,number=100})}})
local payload=row({mission_win_result=win})
local name="GameData.AnalysisMissionResult"
local native,called,accept=d.AnalysisMissionResult,0,true
local function dispatch(...)
 return (hooks[name] or d.AnalysisMissionResult)(...)
end
local expected,flag
d.AnalysisMissionResult=function(data,won)
 called=called+1
 assert(not hooks[name] and data==expected and won==flag)
 if called==1 then
  assert(dispatch(data,won) and not keys[1126200])
 end
 return accept
end
local function apply(data,won)
 expected,flag=data,won
 return dispatch(data,won)
end
assert(apply(payload,false) and not keys[1126200])
accept=false
assert(not apply(payload,true) and not keys[1126200])
accept=true
assert(apply(row({mission_lose_result=win,mission_win_result=win}),true) and not keys[1126200])
assert(not next(bag) and apply(payload,true) and keys[1126200]==25 and bag[9025]==100 and bag[9020]==3000)
win.gf_zlsr_after[0].number=26
for i=1,2 do assert(apply(win,true) and keys[1126200]==26 and bag[9025]==100 and bag[9020]==3000) end
assert(called==7)
d.AnalysisMissionResult=native
print("PASS mission reentry, loss, native rejection, absolute event balances and replay")
""")
if friend_gate:
    lua.execute(Path(__file__).with_name("gf0137_friend.lua").read_bytes())
lua.execute("""
-- 每个分组逐位验，故障后仍用同一对钩子。所有故障都要命中预期分支。
local legacy=...
local skipKey,reqKey="GuideManagerController.Skip","CommonGuideController.RequestSetGuideInfo"
local trials=0
local function run(k,targets,mode)
 trials=trials+1
 local a,expect={Length=221},{}
 for i=0,220 do a[i]=(mode=="full" or mode=="last") end
 a[99]=true
 if mode=="prior" or mode=="send-prior" then a[197]=true end
 if mode=="full" then a[196],a[197]=false,false end
 if mode=="last" then a[196]=false end
 for i=0,220 do expect[i]=a[i] end
 local calls,sends,finished=0,0,0
 local c={arrGuideStatus=a,currentGuide=k,currentAction=8}
 local m={currentGuide=(mode=="mismatch" and 11 or k)}
 CS.CommonGuideController.Instance=c
 function c:RequestSetGuideInfo()
  if hooks[reqKey] then return hooks[reqKey](self) end
  sends=sends+1
  assert(self==c and self.arrGuideStatus==a and a.Length==221,"bad send buffer")
  if mode=="full" or mode=="last" then
   local count=0
   for i=0,220 do if a[i] then count=count+1 end end
   assert(count==(mode=="full" and 219 or 220)+sends and finished==0)
  end
  if mode=="send" or mode=="send-prior" then error("send") end
 end
 function m:Skip()
  assert(self==m and not hooks[skipKey] and c.arrGuideStatus.Length==0,"unscoped Skip")
  calls=calls+1
  c.currentAction=function() finished=finished+1 end
  for i=0,c.arrGuideStatus.Length-1 do c.arrGuideStatus[i]=true end
  if mode~="missing" then c:RequestSetGuideInfo() end
  if mode=="native" then error("native") end
 end
 local f,r=hooks[skipKey],hooks[reqKey]
 assert(select("#",f(m))==0)
 assert(f==hooks[skipKey] and r==hooks[reqKey] and c.arrGuideStatus==a,"hook or buffer lost")
 local blocked=mode=="mismatch" or (legacy and (mode=="full" or mode=="last"))
 local sent=not blocked and mode~="native" and mode~="missing"
 local success=sent and mode~="send" and mode~="send-prior"
 assert(calls==(blocked and 0 or 1) and sends==(sent and 1 or 0),"native/send count")
 if success then
  if mode=="full" then
   assert(not a[196] and a[197])
   c.currentAction()
   assert(sends==2 and finished==0 and a[196])
  end
  c.currentAction()
  assert(finished==1)
 else
  assert(c.currentAction==8 and finished==0,"rollback action")
 end
 if success then for _,i in ipairs(targets) do expect[i]=true end end
 for i=0,220 do assert(a[i]==expect[i],"bit "..i) end
 if mode=="send" or mode=="send-prior" then
  assert(#errors==1 and table.remove(errors)=="[guide] skip send failed")
 end
 assert(#errors==0)
end
for _,pair in ipairs({{4,5,6,38},{7,8,9,10},{11,12},{13,14},{15,16},{25,27},{28,29},{36,37},{196,197}}) do
 for _,k in ipairs(pair) do if k~=38 then run(k,pair,"ok") end end
end
run(38,{38},"ok")
run(150,{150},"ok")
for _,mode in ipairs({"prior","full","last","mismatch","send","send-prior","native","missing"}) do
 run(196,{196,197},mode)
end
run(196,{196,197},"recovery")
assert(trials==32)
for _,name in ipairs({reqKey,"CommonGuideController.ChangeGuideStatus","CommonGuideController.SetGuideFinish",
                      "CommonGuideController.InstantiateGuideCanvas","GuideManagerController.InvokeShowSkipRight",
                      "GuideManagerController.InvokeShowSkipLeft"}) do
 local method=name:match("%.(.+)")
 local target={transform={}}
 local n=0
 local arg=method=="SetGuideFinish" and 8 or "other"
 target[method]=function(self,value)
  assert(not hooks[name] and self==target and (method=="RequestSetGuideInfo" or value==arg))
  n=n+1
  if n==1 then error("fixture",0) end
 end
 local original=hooks[name]
 local ok,err=pcall(original,target,arg,0)
 assert(not ok and err=="fixture" and hooks[name]==original)
 assert(select("#",hooks[name](target,arg,0))==0 and n==2)
end
print("PASS guide 32 cases, callback restoration after 6 native failures")
""", legacy_guide)
# 506 演习标靶的 career_code 没有胜负。核对补送时点、内容和原生特殊靶分流。
g.CS.LitJson = lua.table(JsonMapper=lua.table(ToJson=lambda text: json.dumps(text)))
g.CS.System.Text = lua.table(StringBuilder=lambda body: body)
lua.execute(r'''
local saved,sent=0,0
local battle=CS.GF.Battle.BattleController.Instance
local sample={currentTargetTrainData={id=170202,target_type=2},currentRecordData={battleTime=12.5}}
function sample:SaveRecordToLocal() assert(self==sample) saved=saved+1 end
function sample:GetRecordString() assert(saved==sent+1) return '{"RecordType":2,"DifficultLevel":2}' end
CS.ConnectionController.CreateConnection=function(route,url,body,silent)
 assert(route=="Targettrain/endBattle" and url==".." and silent and saved==sent+1)
 sent=sent+1
 trainBodies[sent]=body
end
trainBodies={}
local save=hooks["TargetTrainGameData.SaveRecordToLocal"]
battle.isTargetTrain=true
battle.ifEnemyDie=false
assert(select("#",save(sample))==0)
battle.ifEnemyDie=true
assert(select("#",save(sample))==0)
sample.currentTargetTrainData.target_type=3
assert(select("#",save(sample))==0)
sample.currentTargetTrainData.target_type=2
battle.isTargetTrain=false
assert(select("#",save(sample))==0)
battle.isTargetTrain=true
battle.ifEnemyDie=nil
assert(select("#",save(sample))==0)
assert(saved==5 and sent==2)
''')
for i in (1, 2):
    evidence = json.loads(g.trainBodies[i])
    assert evidence == dict(mission_id=170202, score=12.5, is_win=i-1,
                            log_data='{"RecordType":2,"DifficultLevel":2}')
print("PASS Targettrain save first, loss/win, special, ordinary battle, missing verdict")


def replay_target_time(vm):
    """506 先把帧计时四舍六入五成双到百分秒，再以单精度保存和上报。"""
    import struct

    def single(x):
        return struct.unpack("<f", struct.pack("<f", x))[0]

    env = vm.globals()
    env.CS.LitJson = vm.table(JsonMapper=vm.table(ToJson=json.dumps))
    env.CS.System.Text = vm.table(StringBuilder=lambda body: body)
    send = vm.eval(r'''function(seconds,record,won)
        local saved,read,sent,body=0,0,0,nil
        local battle=CS.GF.Battle.BattleController.Instance
        battle.isTargetTrain=true
        battle.ifEnemyDie=won
        local sample={currentTargetTrainData={id=170202,target_type=2},currentRecordData={battleTime=seconds}}
        function sample:SaveRecordToLocal()
            assert(self==sample and read==0 and sent==0)
            saved=saved+1
        end
        function sample:GetRecordString()
            assert(self==sample and saved==1 and sent==0 and self.currentRecordData.battleTime==seconds)
            read=read+1
            return record
        end
        CS.ConnectionController.CreateConnection=function(route,url,text,silent)
            assert(route=="Targettrain/endBattle" and url==".." and silent==true and saved==1 and read==1)
            sent=sent+1
            body=text
        end
        assert(select("#",hooks["TargetTrainGameData.SaveRecordToLocal"](sample))==0)
        assert(saved==1 and read==1 and sent==1)
        return body
    end''')
    # RequestBattleFinish 0x2156450..0x2156478。原始 12.345f 略大于中点，12.355f 略小。
    cases = ((12.34, 12.34), (12.344, 12.34), (12.345, 12.35), (12.346, 12.35),
             (12.355, 12.35), (12.125, 12.12), (12.375, 12.38), (299.995, 299.99),
             (0, 0.0), (300, 300.0), (300.01, 300.01))
    reports = {}
    for raw, expected in cases:
        elapsed = single(round(single(raw) * 100) / 100)
        assert elapsed == single(expected)
        record = dict(Timestamp=1798358400, BattleTime=elapsed, RecordType=2, isNight=False,
                      DifficultLevel=2, DodgeLevel=1, ArmorLevel=1, ShieldLevel=1, ForcefieldLevel=1,
                      ForcefieldPercent=100, IsLifeInfi=False, IsEnemyFullMember=False, IsDamageOn=True,
                      enemyID=20201, fightType=1, fightTypeCoef="", environmentCoef="", TotalDamage=3000,
                      TotalTakeDamage=1, TotalDefBreak=0, TotalTakeDamagePercent=0.01, UseFairySkill=False,
                      StatisticData=[dict(statisticDataType=0, dynamicID=1, infoid=1, level=12, skinId=0,
                                          soulbond=False, resolutionLevel=0, advance=0, prefixName="",
                                          qualityLevel=2, rawDamageTotal=3000, shieldDamageTotal=0,
                                          takeDamageTotal=1, shieldTakeDamageTotal=0, defBreakTotal=0,
                                          maxHealth=100)])
        log = json.dumps(record, separators=(",", ":"))
        body = send(elapsed, log, raw != 0)
        packet = json.loads(body)
        assert packet == dict(mission_id=170202, score=expected, is_win=int(raw != 0), log_data=log)
        assert type(packet["is_win"]) is int and type(packet["mission_id"]) is int
        assert type(packet["score"]) is float and '"score":%.2f,' % expected in body
        reports[raw] = packet
    env.checkHooks()
    assert not list(env.errors.values()) and env.prefs.writes == 0
    assert dict(env.called) == {"TargetTrainGameData.SaveRecordToLocal": 11}
    return reports


# 单独的同序 VM 保留原主机五次保存、两次残缺上报，供服务端拒单对照。
target_train_reports = replay_target_time(runtime(order))
print("PASS Targettrain 11 complete records, float32 and centiseconds")
g.checkHooks()
assert set(g.called) == expected
assert set(g.hooks) == (all_hooks if "product_order" in globals() else expected)
assert g.prefs.writes == 0
assert not list(g.collisions.values()) and not list(g.errors.values()), list(g.errors.values())
print(f"PASS Lua 5.3, {len(CONNECTION)} + 6 named callbacks invoked, 0 collisions, 0 unexpected errors")
if "product_order" not in globals():
    for method in sorted(expected):
        print(method, g.called[method])
