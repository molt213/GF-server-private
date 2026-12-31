-- Run in the 506 product host after installing fresh/tick from 动态副官回放.
-- Native boundary only. No pixels or device timings are inferred from the mock.
local fixed, manifest, crossed = ...
local H, R = CS.HomeController, CS.ResManager
local codes = {[11501]="HK433", [11201]="SPAS15", [11301]="MartiniHenry", [11603]="GeneralLiu"}
local function obj(t)
    function t:Equals(x) return self == x end
    return t
end

if fixed == "setup" then
    local make = fresh
    function fresh(...)
        local s,h,c = make(...)
        local draw = c.UpdateAdjutant
        s.forced = 0
        function c:UpdateAdjutant(...)
            draw(self,...)
            if not s.model then return end
            local fault = s.draws == 1 and s.fault
            if s.loadModel and not s.loadModel() then fault="material" end
            local mesh = obj({enabled=fault~="disabled",isVisible=fault~="culled"})
            if fault~="material" then
                mesh.sharedMaterial = obj({})
                if fault~="shader" then mesh.sharedMaterial.shader=obj({}) end
            end
            local part = obj({_opacity=fault=="opacity" and 0 or 1, MeshRenderer=mesh})
            local list = {Length=2,[0]=obj({_opacity=0,MeshRenderer=obj({enabled=false})}),[1]=part}
            local render = obj({Opacity=fault=="transparent" and 0 or 1,Renderers=list})
            s.model._renderController = render
            function s.model.model:ForceUpdateNow()
                s.forced = s.forced+1
                if fault=="late" then mesh.isVisible = true end
            end
            if fault=="late" then mesh.isVisible=false end
            s.part,s.render = part,render
        end
        return s,h,c
    end
    return
end

local original = R.GetObjectByPath
local function start(skin, dual, fault, login, bundles, earlyMail)
    local s,h,c = fresh(2048)
    local a = s.record.adjutantGroup[0]
    if not dual then s.record.adjutantGroup[1]=nil end
    a.skinid = skin
    a.GetCode = function(_,id) assert(id==skin) return codes[id] end
    local name = codes[skin].."_"..skin
    local entry = "Pics/Guns/"..name.."/"..name.."_big_New_Live2D"
    local path = "Live2DNew/Gun/"..name.."/Normal"
    for k,ab in pairs({[entry]="resource_perfab_live2d",[path.."/model"]="live2dnew_gun_"..name:lower()}) do
        R.path_ResData["Assets/Resources/DaBao/"..k..".prefab"]={abName=ab}
        CS.ResCenter.name_resname[ab] = ab=="resource_perfab_live2d" and "entry" or "model"
    end
    function R.GetObjectByPath(k,ext,cb,log)
        assert(ext==".prefab" and cb==nil and log==false)
        s.probes=s.probes+1
        if k==entry then
            return obj({GetComponent=function(_,t)
                assert(t==CS.Live2DModelController)
                return obj({live2DPath=path,prefabName="model"})
            end})
        end
        assert(k==path.."/model",k)
        return obj({})
    end
    if bundles then
        local function load(key)
            local data = assert(manifest[key])
            for _,code in ipairs(data.hasCodes) do
                bundles[assert(manifest[code]).abName]=true
            end
            bundles[data.abName]=true
        end
        function s.loadModel()
            load("Assets/Resources/DaBao/"..entry..".prefab")
            load("Assets/Resources/DaBao/"..path.."/model.prefab")
            return bundles.asset_otherres and bundles.asset_shader
        end
        function s.otherScreen() load(206806) end -- reference model with both shared CABs
        local update=c.UpdateHomeAdjutant
        function c:UpdateHomeAdjutant(play)
            -- ConfigData.characterLive2dAlwaysLogin=false
            update(self,play and H.isLogin)
        end
    end
    s.fault=fault
    H.isLogin=login
    h:ShowUI()
    if login then assert(s.draws==0) end
    if not bundles or earlyMail then H.isLogin=false end
    tick()
    H.isLogin=false
    assert(s.draws==1 and s.init==1 and s.rolls==1 and c.picController and s.model.model)
    return s,h,c
end
local function drawn(s)
    local m=s.part.MeshRenderer
    return s.render.Opacity>0 and s.part._opacity>0 and m.enabled and m.isVisible
        and m.sharedMaterial~=nil and m.sharedMaterial.shader~=nil
end
if crossed then
    -- Mixed pairs isolate which change closes the shared-CAB gap. A redraw
    -- using the same incomplete manifest and cold caches cannot fix it.
    for skin in pairs(codes) do
        for _,dual in ipairs({false,true}) do
            local s,h=start(skin,dual,nil,true,{})
            s.playing=false
            settle(6)
            assert(drawn(s)==not fixed and s.rolls==1 and s.init==1 and s.voices==1)
            assert(s.draws==(fixed and 2 or 1) and s.forced==(fixed and 1 or 0))
            h:OnDisable()
        end
    end
    print(fixed and "CROSS new Lua alone cannot load missing dependencies (8)"
        or "CROSS new manifest alone preloads shared CABs (8)")
    R.GetObjectByPath=original
    return
end
for skin in pairs(codes) do
    for _,dual in ipairs({false,true}) do
        for _,early in ipairs({false,true}) do
            -- Model the cold dependency boundary. Navigation may load both
            -- CABs, but a return by itself must not magically populate them.
            local s,h=start(skin,dual,nil,true,{},early)
            assert(drawn(s)==fixed and s.voices==(early and 0 or 1))
            s.playing=false
            settle(6)
            assert(drawn(s)==fixed and s.draws==1 and s.probes==0 and s.forced==0)
            for i=2,3 do
                h:OnDisable()
                if i==3 then s.otherScreen() end
                s.picks[i]=0
                h:ShowUI()
                settle(3)
                assert(drawn(s)==(fixed or i==3) and s.draws==i and s.rolls==i and s.init==i)
                assert(not s.playing and s.voices==(early and 0 or 1))
            end
        end
        local warm=start(skin,dual,nil,true,{asset_otherres=true,asset_shader=true})
        assert(drawn(warm))
        for _,fault in ipairs({"disabled","opacity","culled","transparent","late","material","shader"}) do
            local s,h,c=start(skin,dual,fault,true)
            assert(not drawn(s))
            s.playing=false
            settle(6)
            assert(drawn(s)==fixed,skin.." "..fault)
            assert(s.draws==(fixed and fault~="late" and 2 or 1))
            assert(s.forced==(fixed and 1 or 0))
            assert(s.voices==1 and s.init==1 and s.rolls==1 and s.shown==skin)
            h:OnDisable()
            s.picks[2]=0
            h:ShowUI()
            s.playing=false
            settle(3)
            assert(drawn(s) and s.rolls==2 and s.init==2)
        end
        local s,h=start(skin,dual,nil,true)
        s.playing=false
        settle(3)
        assert(drawn(s) and s.draws==1 and s.forced==0 and s.probes==0)
        s,h=start(skin,dual,"disabled",false)
        s.playing=false
        settle(3)
        assert(s.draws==1 and s.forced==0 and s.probes==0)
    end
end
if fixed then
    for _,cancel in ipairs({"exit","replace","skin","tween"}) do
        local s,h,c=start(11501,true,"culled",true)
        tick()
        if cancel=="exit" then h:OnDisable()
        elseif cancel=="replace" then s.model.model.dead=true; c.picController:GetCurrLive2D().dead=true; h:OnDestroy()
        elseif cancel=="skin" then c.adjutantInfo.skinid=8502
        else s.group.alpha=0; s.fade.to=0 end
        s.playing=false
        settle(6)
        assert(s.draws==1 and s.probes==0,cancel)
    end
end
R.GetObjectByPath=original
print(fixed and "PASS 16 cold preload cases, 56 transient faults, return/normal/stale controls"
    or "BASE 16 cold misses, warm succeeds; 56 transient faults missed by visible")
local slot="PresentInfo.get_dueTime"
local due=hooks[slot]
local ids={1500023,1500107,1500045,1500128,1500135,1500142,1500149,1500152,
           1500164,1500190,1500203,1500237,1500246,1500253,1500260}
local function click(id,time)
    local item={item_id=id,due_time=time}
    local date=due and due(item) or time
    local permanent=date==nil or date==""
    local rest=permanent and -2 or (date<"2026/12/30" and -1 or 1)
    local expired=not permanent and rest<=0
    return expired and "CheckOutTimeItem" or "PresentWindow.Open",permanent,rest,date
end
for _,id in ipairs(ids) do
    local flow,permanent,rest=click(id,"2025/01/15")
    assert(permanent==fixed and rest==(fixed and -2 or -1))
    assert(flow==(fixed and "PresentWindow.Open" or "CheckOutTimeItem"))
end
for _,id in ipairs({1500022,1500151,1500153,1500261,0,"1500023"}) do
    local flow,perm,rest,date=click(id,"2025/01/15")
    assert(flow=="CheckOutTimeItem" and not perm and rest==-1 and date=="2025/01/15")
end
assert(select(3,click(1500021,""))==-2 and select(3,click(1500021,"2027/01/02"))==1)
if fixed then
    assert(due and called[slot]>0)
    local ok=pcall(due,setmetatable({},{__index=function() error("bad getter") end}))
    assert(not ok and hooks[slot]==due and due({item_id=1500152})=="")
    assert(due({item_id=42,due_time=nil})==nil)
end
checkHooks()
print(fixed and "PASS 15 tickets and expiry controls, fault/restoration" or "BASE 15/15 expiry intercepts")
