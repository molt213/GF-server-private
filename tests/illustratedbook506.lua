-- Real 506-shaped boundaries, synthetic progress. Exercise only installed hooks and UI events.
local fixture = ...
local U,D,B = CS.UnityEngine,CS.GameData,CS.IllustratedBookController
local util = testUtil
local summary = {entrances=0,stories=0,fragments=0,cg=0,music=0,chapters=0,peak=0,loads=0}
local queue,listenerCount,nextMockId = {},0,0
local function eq(a,b,what)
    assert(a == b,(what or "").." expected "..tostring(b).." got "..tostring(a))
end
local function object(t)
    t = t or {}
    function t:Equals(o) return self == o or (o == nil and self.dead == true) end
    return t
end
local function call(cls,name,...)
    return assert(hooks[cls.name.."."..name],name)(...)
end
local function vec(x,y,z,w) return {x=x,y=y,z=z,w=w} end
U.Vector2,U.Vector3,U.Color,U.Quaternion,U.Rect = vec,vec,vec,vec,vec
U.UI = {Image={Type={Sliced=1,Filled=3},FillMethod={Horizontal=0}},Button={},Text={},RawImage={},
        ScrollRect={MovementType={Clamped=2}},RectMask2D={},Mask={},ContentSizeFitter={FitMode={PreferredSize=2}}}
U.TextAnchor,U.Time,U.Sprite,U.Texture2D,U.Font,U.RectTransform = {MiddleCenter=4},{unscaledTime=0},{},{},{},{}
U.Events = {UnityAction=function(fn) return function(...) return fn(...) end end}
CS.ExImage,CS.RollingText = {},{}
local function event()
    local e = {}
    function e:AddListener(fn)
        assert(not self.f)
        self.f = fn
        listenerCount = listenerCount+1
    end
    function e:RemoveListener(fn)
        eq(fn,self.f,"listener identity")
        self.f = nil
        listenerCount = listenerCount-1
    end
    return e
end
local function gameObject(name,kind)
    assert(kind == U.RectTransform)
    nextMockId = nextMockId+1
    local go = object({name=name,activeSelf=true,layer=5,components={}})
    local rt = object({name=name,gameObject=go,children={},id=nextMockId,rect={width=2048,height=1152}})
    go.transform = rt
    setmetatable(go,{__index=function(t,k)
        if k == "activeInHierarchy" then return t.activeSelf and not t.dead
            and (not rt.parent or rt.parent.gameObject.activeInHierarchy) end
    end})
    function rt:GetInstanceID() return self.id end
    function rt:SetParent(parent,stay)
        eq(stay,false)
        rt.parent,rt.root = parent,parent.root or parent
        parent.children[#parent.children+1] = self
    end
    function rt:SetAsLastSibling()
        local c = self.parent.children
        for i,x in ipairs(c) do if self == x then table.remove(c,i) break end end
        c[#c+1] = self
    end
    function rt:Find(path)
        local current = self
        for k in path:gmatch("[^/]+") do
            local found
            for _,ch in ipairs(current.children) do if not ch.dead and ch.name == k then found=ch break end end
            if not found then return nil end
            current = found
        end
        return current
    end
    function rt:DOKill() self.killed = true end
    function go:SetActive(value) eq(type(value),"boolean") self.activeSelf=value end
    function go:AddComponent(cls)
        assert(cls and not self.components[cls],self.name)
        local o = object({transform=rt,rectTransform=rt,gameObject=self,interactable=true})
        self.components[cls]=o
        if cls == U.UI.Button then o.onClick = event() end
        if cls == U.UI.ScrollRect then function o:StopMovement() self.moving=false end end
        if cls == CS.RollingText then function o:SetText(v) self.text=v end end
        return o
    end
    function go:GetComponent(cls) return self.components[cls] end
    function rt:GetComponent(cls) return go:GetComponent(cls) end
    return go
end
U.GameObject = gameObject
local function child(rt,name)
    local go = gameObject(name,U.RectTransform)
    go.transform:SetParent(rt,false)
    return go.transform
end
local function destroy(go)
    for _,rt in ipairs(go.transform.children) do if not rt.dead then destroy(rt.gameObject) end end
    go.dead,go.transform.dead=true,true
    for _,cmp in pairs(go.components) do cmp.dead=true end
end
U.Object = {Destroy=destroy}
local live,failAsset = nil,nil
local function loadAsset(ab,path,kind)
    assert(ab.name and type(path)=="string" and path:sub(1,7)=="assets/")
    if failAsset and path:find(failAsset,1,true) then return nil end
    local obj = object({path=path,width=2048,height=2048,name=path:match("([^/]+)%.[^./]+$")})
    if kind == U.Texture2D then
        assert(not live,"overlapping full textures")
        assert(ab.name:match("^resource_avgtexture") and path:match("/avgtexture/"))
        live = obj
        summary.loads = summary.loads+1
        summary.peak = 1
    elseif kind == U.Sprite then assert(ab.name:match("^atlasclips_"))
    elseif kind == U.Font then eq(ab.name,"asset_fonts")
    else error("unexpected asset type") end
    return obj
end
U.Resources = {UnloadAsset=function(obj)
    eq(obj,live,"unload")
    obj.dead = true
    live = nil
end}
CS.ResCenter.name_resname = setmetatable({},{__index=function(_,k) return k..".mobile" end})
local borrowed
function CS.ResManager.GetAssetIfLoad(path)
    if borrowed and path:lower() == borrowed.path then return borrowed end
end
function CS.ResManager.LoadAb(key)
    return object({name=assert(key:match("^(.+)%.mobile$")),LoadAsset=loadAsset})
end
CS.Utility.loadedLevelName = "IllustratedBook"
CS.CommonController.sceneJumpType = 0
function CS.CommonController.Invoke(fn,delay,owner,unscaled)
    assert(delay > 0 and owner and unscaled)
    queue[#queue+1]=fn
end
local function tick(delta)
    U.Time.unscaledTime = U.Time.unscaledTime + (delta or 0.05)
    local pending = queue
    queue = {}
    for _,invoke in ipairs(pending) do invoke() end
    assert(#queue<=1,"duplicate timers")
end
CS.PLTable = {Instance={GetTableLang=function(_,k) return fixture.lang[k] or k end}}
CS.AVGEffectType = {Credits2=7}
local played, calls506, original = {},{},{}
D.listMission,D.listMissionInfo,D.listAVGPlayBack = container(),container(),container()
D.currentSelectedMissionInfo = {id=73}
local function win(mid,count,endless)
    D.listMission[mid]={info={id=mid,isEndless=endless or false},winCount=count}
    D.listMissionInfo[mid]=D.listMission[mid].info
end
for id,rows in pairs(fixture.tables) do
    local actual = assert(util.GF0158Data.tables[id])
    eq(#actual,#rows)
    for i,r in ipairs(rows) do
        eq(#actual[i],#r)
        for col,v in ipairs(r) do eq(actual[i][col],v,"STC column") end
        if id == 5044 then
            local mid = tonumber(r[2]:match("%d+"))
            D.listAVGPlayBack[r[1]] = {id=r[1],campaign=r[5],isUnLocked=false,mission={info={id=mid}}}
            if mid then D.listMissionInfo[mid] = {id=mid} end
        end
    end
end
CS.IllustratedBookCGPlayBackController.currentSelectedMissionId = 83
function CS.ResManager.GetInstantiate(url,parent)
    eq(url,"UGUIPrefabs/IllustratedBook/PlayButton")
    local part = child(parent,"NativePlayButton").gameObject
    local p = part:AddComponent(CS.IllustratedBookPlayAVGButtonController)
    function p:Init(id,script,info)
        assert(info == D.listAVGPlayBack[info.id] and info.isUnLocked)
        self.id,self.script,self.info=id,script,info
    end
    function p:OnClick()
        eq(self.info.isUnLocked,true)
        played[#played+1]={self.id,self.script,self.info.id}
        CS.IllustratedBookCGPlayBackController.currentSelectedMissionId = self.info.mission.info.id
    end
    return part
end
local function hit(name) calls506[name]=(calls506[name] or 0)+1 end
CS.FetterListController = {Open=function() hit("fetter") end}
CS.CafeGunMemoirListController.Open=function() hit("memoir") end
CS.DormMemoriesListController = {OpenComic=function() hit("comic") end,OpenSkinMemory=function() hit("skin") end}
local src = {cueName="GF_Lobby_New_loop",paused=true,status="Playing"}
function src:IsPaused() return self.paused end
function src:Pause(v) self.paused=v end
function src:Stop() self.status="Stop" self.cueName="" end
local audio = CS.CommonAudioController
audio.Instance,audio.CurrentBGM={bgmSource=src},"BGM_Home"
local playedKeys = {}
local mapping = {BGM_Home="GF_Lobby_New_loop",["11404"]="BGM_23S_ED",BGM_No_Why="BGM_No Why",
                 BGM_Room="BGM_Room",UI_top="GF_Title_loop"}
function audio.PlayBGM(key)
    local cue = assert(mapping[key] or util.GF0158Data.cues[key],"unregistered BGM "..key)
    playedKeys[#playedKeys+1]=key
    src.cueName,src.paused,src.status=cue,false,"Playing"
    audio.CurrentBGM=key
end

local route = {
    {"Gun/Btn_Gun","characterButton","OpenCharacterPanel",1},
    {"Gun/Btn_GunSP","spCharacterButton","OpenCharacterAdditionalPanel",1},
    {"Equipment/Btn_Equipment","equipButton","OpenEquipPanel",2},
    {"Equipment/Btn_EquipmentSP","equipAdditionButton","OpenEquipAdditional",2},
    {"Fairy/Btn_Fairy","fairyButton","OpenFairyList",3},
    {"Fairy/Btn_FairySP","spFairyButton","OpenFairyAdditionalPanel",3},
    {"Enemy/Btn_Enemy","enemyButton","OpenEnemyPanel",7},
    {"Enemy/Btn_EnemySP","enemyButton","OpenEnemyPanel",7},
    {"Squad/Btn_Squad","squadButton","OpenSquadList",4},
    {"Vehicle/Btn_Vehicle","vehicleListBtn","OpenVehicleList",5},
    {"Vehicle/Btn_VehicleComponent","vehicleComponentBtn","OpenVehicleComponent",6},
    {"Vehicle/Btn_VehicleSkin","vehicleSkinBtn","OpenVehicleSkinList",12},
    {"Organization/Btn_Vehicle","btnOrgMap","OnOrgMapBtnClicked"},
    {"Achievement/Btn_Achievement","achievementButton","OpenAchievement",9},
    {"Furniture/Btn_Furniture","fuButton","OpenFuPanel",8},
    {"Medal/Btn_Medal","medalButton","OpenMedal"},
    {"","playBackButton","OpenPlayBack",10},
}
local owner,scene,root
local function buildOwner()
    scene=gameObject("IllustratedBook",U.RectTransform).transform
    local tr = child(child(scene,"Canvas"),"MainController")
    local o = object({transform=tr,gameObject=tr.gameObject})
    B.Instance=o
    child(tr,"Left")
    local main=child(tr,"Main")
    child(child(tr,"Top"),"ExternLayout")
    o.btnReturn=child(tr,"Return").gameObject:AddComponent(U.UI.Button)
    o.btnReturn.onClick.f=function() hit("back") end
    original.back=o.btnReturn.onClick.f
    local enemy=object({gameObject=child(main,"Enemy").gameObject,checkCapture=true})
    o.illustratedBookEnemyListController,o._illustratedBookEnemyListController=enemy,enemy
    function enemy:EnemyFilter(info,capture) return info.pass end
    function enemy:CreateCharacterList(auto) eq(auto,false) hit("rebuild") end
    function o:Start() hit("start") end
    function o:ShowUI() hit("show") end
    function o:CloseAllPanel(index) hit("close"..index) end
    function o:UpdateOrgMapStatus(gun,fairy)
        self.btnOrgMap.transform:Find("Img_RewardAvailable").gameObject:SetActive(gun and not fairy)
    end
    local toggles = {}
    for _,args in ipairs(route) do
        local _,prop,method,index = table.unpack(args)
        o[method]=function(self,v)
            if index then eq(v,true) call(B,"CloseAllPanel",self,index) else eq(v,nil) end
            hit(method)
        end
        if not o[prop] then
            local node=child(tr:Find("Left"),prop)
            if prop=="btnOrgMap" then child(node,"Img_RewardAvailable") end
            local t=object({gameObject=node.gameObject,transform=node,interactable=true})
            o[prop]=t
            setmetatable(t,{__index=function(_,k)
                if k=="isOn" then return toggles.current==t end
            end,__newindex=function(obj,k,v)
                if k=="isOn" then
                    assert(v and toggles.current~=t)
                    toggles.current=t
                    o[method](o,true)
                else rawset(obj,k,v) end
            end})
        end
    end
    owner=o
end
local function find(path,parent)
    return assert((parent or root):Find(path),"not found "..path)
end
local function click(path,parent)
    local rt = find(path,parent)
    local b = assert(rt:GetComponent(U.UI.Button),path)
    assert(b.interactable and rt.gameObject.activeInHierarchy,"inactive "..path)
    local f=assert(b.onClick.f,"no callback "..path)
    f()
    assert(not root.dead,"unexpected fallback after "..path)
end
local function getText(path,parent) return find(path,parent):GetComponent(U.UI.Text).text end
local function boot()
    buildOwner()
    call(B,"ShowUI",owner)
    call(B,"Start",owner)
    root=find("GF0158",owner.transform)
    assert(find("Entrance").gameObject.activeInHierarchy)
    eq(listenerCount,21,"home listener count")
end
local function checkReturn()
    eq(owner.btnReturn.onClick.f,original.back)
    assert(owner.btnReturn.gameObject.activeInHierarchy)
end
local function cleanup()
    local cleaner = {transform=child(scene,"UGUIClean"),OnDestroy=function() hit("destroy") end}
    call(CS.CleanUGUIRes,"OnDestroy",cleaner)
    tick()
    eq(listenerCount,0,"clean listeners")
    eq(#queue,0,"clean updates")
    eq(live,nil)
    checkReturn()
    assert(root.dead)
end
boot()
eq(find("Entrance/Gun").anchoredPosition.x,-696)
eq(find("Entrance/Organization/Btn_Vehicle/Text_Name"):GetComponent(U.UI.Text).text,"内部一览")
-- The complete PC hit rectangles must fit the design frame. No other entry may
-- cover the centre of a tap target, including the two distinct Btn_Vehicle nodes.
do
    local rectangles = {}
    for _,group in ipairs(find("Entrance").children) do
        for _,node in ipairs(group.children) do
            if node:GetComponent(U.UI.Button) then
                local x=group.anchoredPosition.x + node.anchoredPosition.x
                local y=group.anchoredPosition.y + node.anchoredPosition.y
                local w,h=node.sizeDelta.x/2,node.sizeDelta.y/2
                assert(w>0 and h>0 and math.abs(x)+w<=1024 and math.abs(y)+h<=576,group.name)
                for _,box in ipairs(rectangles) do
                    assert(math.abs(x-box.x)>=math.max(w,box.w) or math.abs(y-box.y)>=math.max(h,box.h))
                end
                rectangles[#rectangles+1]={x=x,y=y,w=w,h=h}
            end
        end
    end
    eq(#rectangles,19)
    for _,size in ipairs({{2048,1152},{2400,1080},{1440,1080}}) do
        owner.transform.rect={width=size[1],height=size[2]}
        call(B,"ShowUI",owner)
        eq(root.localScale.x,root.localScale.y)
        assert(root.localScale.x*2048 <= size[1] and root.localScale.y*1152<=size[2])
    end
end
local saved = find("Entrance/Art/Btn_Art"):GetComponent(U.UI.Button).onClick.f
local function homeCheck()
    tick()
    assert(find("Entrance").gameObject.activeInHierarchy)
    eq(listenerCount,21)
    eq(live,nil)
    eq(#queue,0)
    checkReturn()
end
click("Classic")
assert(owner.transform:Find("Left").gameObject.activeInHierarchy)
checkReturn()
click("Overview")
for _,v in ipairs({false,true}) do
    call(B,"UpdateOrgMapStatus",owner,v,false)
    eq(find("Entrance/Organization/Notice").gameObject.activeSelf,v)
end
owner.spFairyButton.gameObject:SetActive(false)
call(B,"UpdateOrgMapStatus",owner,false,false)
eq(find("Entrance/Fairy/Btn_FairySP"):GetComponent(U.UI.Button).interactable,false)
owner.spFairyButton.gameObject:SetActive(true)
call(B,"UpdateOrgMapStatus",owner,true,false)
for i=1,16 do
    local path,_,method = table.unpack(route[i])
    local before = calls506[method] or 0
    click("Entrance/"..path)
    eq(calls506[method],before+1,method)
    eq(find("Entrance").gameObject.activeSelf,false)
    if method == "OpenEnemyPanel" then
        local enemy = owner.illustratedBookEnemyListController
        eq(enemy.checkCapture,false)
        for _,row in ipairs(fixture.tables[5090]) do
            local info={pass=true,enemyInfo={sub_id=row[1],id=row[2]},enemyUnlock=false,captureUnlock=true}
            local function allow(cap) return call(CS.IllustratedBookEnemyListController,"EnemyFilter",enemy,info,cap) end
            eq(allow(false),row[27] == i-7,"5090")
            eq(allow(true),true)
            info.pass=false
            eq(allow(false),false)
            eq(info.enemyUnlock,false)
            eq(info.captureUnlock,true)
        end
    end
    if i==13 then call(B,"ShowUI",owner)
    elseif i==16 then
        call(CS.HomeMedalController,"OnCloseBtn",{OnCloseBtn=function() hit("medalClose") end})
        eq(calls506.medalClose,1)
    elseif i%2==0 then call(B,"CloseAllPanel",owner,0)
    else click("Overview") end
    homeCheck()
    eq(owner.illustratedBookEnemyListController.checkCapture,true)
    summary.entrances=summary.entrances+1
end
print("PASS 16 native entries, 375 x 2 enemy flags + capture/native filtering")

local function rowAt(frame,path,index,stride)
    local list = find(path,frame)
    local content = find("Content",list)
    content.anchoredPosition = vec(0,math.min((index-1)*stride,content.sizeDelta.y-list.sizeDelta.y))
    tick()
    for _,node in ipairs(content.children) do
        if node.gameObject.activeSelf and node.anchoredPosition.y == -(index-0.5)*stride then return node end
    end
    error("unreachable row "..path.." "..index)
end
local function selectRow(frame,path,index,stride)
    local rt = rowAt(frame,path,index,stride)
    click(rt.name,rt.parent)
    return rt
end
local function leave(frame)
    click("Btn_Back",frame)
    homeCheck()
end
local function credits(mid)
    local avg={currentNode={Value={}},avgCreditsName="initial",OnDestroy=function() end}
    function avg:WriteEffectToLineData(e,line,a,b,id,kind,delay)
        eq(e,"ending") eq(id,4) eq(kind,7) eq(delay,false)
        self.avgCreditsName="credits2"
    end
    function avg:PlayOneLine() eq(self.avgCreditsName,"credits2") end
    call(CS.AVGController,"WriteEffectToLineData",avg,"ending",avg.currentNode.Value,"a","b",4,7,false)
    avg.avgCreditsName="other"
    call(CS.AVGController,"PlayOneLine",avg)
    local prev=D.currentSelectedMissionInfo
    local function expect() eq(D.currentSelectedMissionInfo.id,mid,"credits") end
    call(CS.AVGCreditsController,"Start",{Start=expect})
    D.currentSelectedMissionInfo=prev
    call(CS.RequestCredits,"Request",{Request=expect})
    call(CS.AVGController,"OnDestroy",avg)
    eq(CS.IllustratedBookCGPlayBackController.currentSelectedMissionId,83)
    eq(D.currentSelectedMissionInfo,prev)
end

do
    click("Entrance/Story/Btn_Story")
    summary.entrances=summary.entrances+1
    local frame=find("StoryPlayback/Frame")
    local function select(name,index) return selectRow(frame,name,index,name=="StoryList" and 103 or 135) end
    local function choose(n) return select("ActivityList",n) end
    eq(getText("Text_Name",frame),"尚未解锁")
    eq(live,nil)
    eq(#find("PlayButtonList",frame).children,0)
    click("Btn_Fetter",frame)
    click("Btn_SkinStory",frame)
    click("Memories/Memoir",frame)
    click("Memories/Skins",frame)
    click("Btn_SkinStory",frame)
    eq(calls506.fetter,1) eq(calls506.memoir,1) eq(calls506.skin,1)
    for _,info in pairs(D.listAVGPlayBack) do if type(info)=="table" then info.isUnLocked=true end end
    click("Btn_MainEvent",frame)
    D.listAVGPlayBack[1].isUnLocked=false
    click("PlayButtonList/Part1",frame)
    eq(#played,0,"recheck stale unlock")
    D.listAVGPlayBack[1].isUnLocked=true
    click("Btn_Next",frame)
    click("Btn_Prev",frame)
    local old = fixture.lang["story_playback-50000013"]
    fixture.lang["story_playback-50000013"]="一;;三"
    choose(13)
    eq(getText("Text_Name",select("ChapterList",3)),"第 2 幕")
    eq(getText("Text_Name",select("ChapterList",4)),"三")
    fixture.lang["story_playback-50000013"]=old
    local matched,nonzero,zero,trimmed,visited={},0,0,false,0
    local function browse(fes)
        click(fes and "Btn_FesEvent" or "Btn_MainEvent",frame)
        local chapters = {}
        for _,r in ipairs(fixture.tables[5186]) do
            if (r[5]==3)==fes and r[8]==0 then chapters[#chapters+1]=r end
        end
        table.sort(chapters,function(a,b) return a[10]<b[10] end)
        eq(#chapters,fes and 12 or 39)
        for i,ch in ipairs(chapters) do
            local tag=choose(i)
            eq(getText("Text_Name",tag),fixture.lang[ch[3]],"chapter")
            summary.chapters=summary.chapters+1
            local byAct,indices={},{}
            for _,row in ipairs(fixture.tables[5044]) do
                if (","..ch[2]..","):find(","..row[5]..",",1,true) and row[4]~="" then
                    local act=row[18]
                    if not byAct[act] then byAct[act]={} indices[#indices+1]=act end
                    table.insert(byAct[act],row)
                end
            end
            table.sort(indices)
            if ch[1]==13 then eq(#indices,4) end
            for j,n in ipairs(indices) do
                local selected=select("ChapterList",j)
                if n==0 then eq(getText("Text_Name",selected),"默认幕") end
                local rows=byAct[n]
                if ch[1]==13 and n>0 then eq(#rows,4) end
                for k,row in ipairs(rows) do
                    local entry=select("StoryList",k)
                    eq(getText("Text_Name",entry),fixture.lang[row[7]] or "","story title")
                    eq(getText("Text_Name",frame),fixture.lang[row[7]] or "","no prefix")
                    eq(getText("Text_Description",frame),fixture.lang[row[3]] or "")
                    assert(not matched[row[1]])
                    matched[row[1]]=true
                    visited=visited+1
                    if n==0 then zero=zero+1 else nonzero=nonzero+1 end
                    if row[1]==747 then
                        assert(live and live.path:find("2021white_factory_old",1,true))
                        trimmed=true
                    elseif row[19]=="" or row[19]=="无" then eq(live,nil) end
                    if row[5]==-75 or row[5]==-76 or row[5]==-78 then
                        summary.stories=summary.stories+1
                        local part=0
                        for script in row[4]:gmatch("[^,]+") do
                            part=part+1
                            local was=#played
                            click("PlayButtonList/Part"..part,frame)
                            eq(#played,was+1)
                            local evt=played[#played]
                            eq(evt[1],part-1) eq(evt[2],script) eq(evt[3],row[1])
                            if row[1]==1461 then
                                eq(script,"-77-A-"..(32+2*part))
                                eq(CS.IllustratedBookCGPlayBackController.currentSelectedMissionId,11983)
                            end
                            if row[1]==1463 then credits(11985)
                            else call(CS.AVGController,"OnDestroy",{OnDestroy=function() end}) end
                        end
                        if row[1]==1461 then eq(part,5) end
                        summary.fragments=summary.fragments+part
                    end
                end
            end
        end
    end
    browse(false)
    browse(true)
    eq(visited,1067) eq(nonzero,1065) eq(zero,2)
    assert(matched[197] and matched[1160] and not matched[1444] and not matched[1465] and trimmed)
    eq(summary.stories,47) eq(summary.fragments,51) eq(summary.chapters,51)
    eq(#played,51)
    assert(not D.listMission[11985] and not D.listMission[11986])
    summary.grouped=visited
    click("ClassicList",frame)
    eq(calls506.OpenPlayBack,1)
    click("Overview")
    homeCheck()
    local label=object({textTitle=object({text="终章"})})
    function label:Init(info) eq(info.id,1461) end
    local info=D.listAVGPlayBack[1461]
    for _=1,2 do call(CS.IllustratedBookAVGLabelController,"Init",label,info) end
    eq(label.textTitle.text,"【第三幕 归来记】终章")
    print("PASS 51 chapters, 1067 rows, 47/51 new, credits, native AVG, 3010 single prefix")
end

do
    click("Entrance/Art/Btn_Art")
    summary.entrances=summary.entrances+1
    local frame=find("ArtCollection/Frame")
    local function choose(i) return selectRow(frame,"CGScroll",i,216) end
    local first=assert(live)
    eq(find("CGScroll/Content/Item1/Thumbnail",frame):GetComponent(U.UI.RawImage).texture,first)
    assert(first.path:find("dfcg_1608summer"))
    click("Btn_HideUI",frame)
    eq(frame.gameObject.activeSelf,false)
    click("ArtCollection/RestoreUI")
    eq(frame.gameObject.activeSelf,true)
    eq(live,first)
    choose(18)
    eq(live,nil)
    eq(find("CGScroll/Content/Item1/Thumbnail",frame):GetComponent(U.UI.RawImage).texture,nil)
    assert(first.dead and getText("Text_Detail",frame):find("10002 或 10019"))
    win(10002,0)
    choose(18)
    eq(live,nil)
    win(10019,1)
    choose(18)
    assert(live)
    win(58,0,true)
    choose(20)
    assert(live)
    win(58,0)
    choose(20)
    eq(live,nil)
    win(10108,1)
    choose(35)
    eq(getText("Text_Name",frame),"")
    assert(#getText("Text_Detail",frame)>0)
    for _,r in ipairs(fixture.tables[5250]) do
        for mid in r[6]:gmatch("%d+") do win(tonumber(mid),1) end
    end
    local previous=-1
    for i=1,104 do
        choose(i)
        local r=fixture.tables[5250][i]
        assert(live and live.path:find(r[4]:lower(),1,true))
        eq(getText("Text_Name",frame),fixture.lang[r[2]])
        assert(r[5]>previous)
        previous=r[5]
        summary.cg=summary.cg+1
    end
    click("Btn_Comic",frame)
    eq(calls506.comic,1)
    click("Btn_PV",frame)
    assert(getText("Hint",frame):find("无本地高清片源") and getText("Hint",frame):find("不会扣费"))
    click("Btn_CG",frame)
    borrowed=live
    click("Btn_Back",frame)
    assert(borrowed and not borrowed.dead,"native cache evicted")
    live,borrowed=nil,nil
    homeCheck()
    eq(summary.peak,1)
    print("PASS CG 104, locked/no image, single/OR/endless, empty #35, HideUI, comic, PV")
end

local function openMusic()
    click("Entrance/Music/Btn_Music")
    return find("MusicCollection/Frame")
end
do
    D.listMission=container()
    local frame=openMusic()
    summary.entrances=summary.entrances+1
    local function choose(i) return selectRow(frame,"MusicScroll",i,110) end
    local function key() return playedKeys[#playedKeys] end
    choose(10)
    eq(#playedKeys,0) eq(src.paused,true)
    win(11418,0)
    choose(10)
    eq(#playedKeys,0)
    win(11418,1)
    local player=audio.PlayBGM
    audio.PlayBGM=function(k)
        player(k)
        if k=="11404" then error("synthetic CRI interruption") end
    end
    choose(10)
    eq(getText("Status",frame),"未能开始播放")
    eq(src.cueName,"GF_Lobby_New_loop") eq(src.paused,true)
    audio.PlayBGM=player
    choose(10)
    eq(key(),"11404") eq(src.cueName,"BGM_23S_ED")
    local cover=assert(live)
    local function time() return getText("Text_RemainingTime",frame) end
    tick(5)
    eq(time(),"00:05 / 04:33")
    local bar=find("ProgressBar",frame):GetComponent(U.UI.Image)
    assert(bar.fillAmount>0 and bar.fillAmount<0.02)
    local angle=find("Img_Record",frame).localEulerAngles.z
    assert(angle~=0)
    click("Btn_Pause",frame)
    assert(src.paused)
    tick(3)
    eq(time(),"00:05 / 04:33")
    eq(find("Img_Record",frame).localEulerAngles.z,angle)
    click("Btn_Play",frame)
    tick(2)
    eq(time(),"00:07 / 04:33")
    click("Btn_Next",frame)
    eq(key(),"UI_top")
    assert(cover.dead)
    click("Btn_Prev",frame)
    eq(key(),"11404")
    win(11985,1)
    choose(13)
    eq(key(),"11404")
    win(11986,1)
    choose(13)
    eq(key(),"BGM_No_Why") eq(src.cueName,"BGM_No Why")
    eq(time(),"00:00 / 03:56")
    win(5,0,true)
    choose(49)
    eq(key(),"BGM_Room")
    win(11099,0)
    choose(200)
    eq(key(),"BGM_Room")
    win(11100,1)
    choose(200)
    eq(key(),"Campaion-52")
    click("Filter2",frame)
    eq(find("MusicScroll/Content",frame).sizeDelta.y,12*110)
    click("Filter1",frame)
    eq(find("MusicScroll/Content",frame).sizeDelta.y,197*110)
    click("Filter0",frame)
    eq(find("MusicScroll/Content",frame).sizeDelta.y,209*110)
    local ordered,covers={},{}
    for _,r in ipairs(fixture.tables[5251]) do
        for mid in r[8]:gmatch("%d+") do win(tonumber(mid),1) end
        ordered[#ordered+1]=r
    end
    table.sort(ordered,function(a,b)
        if a[7]==b[7] then return a[1]<b[1] end
        return a[7]<b[7]
    end)
    for i,r in ipairs(ordered) do
        choose(i)
        eq(key(),r[3],"logical BGM")
        eq(getText("Title",frame),fixture.lang[r[4]])
        assert(live.path:find(r[6]:lower(),1,true))
        covers[live.path]=true
        summary.music=summary.music+1
    end
    local total=0
    for _ in pairs(covers) do total=total+1 end
    eq(total,35)
    click("Btn_Pause",frame)
    leave(frame)
    eq(key(),"BGM_Home") eq(src.paused,true)
    eq(src.cueName,"GF_Lobby_New_loop")
    eq(summary.entrances,19)
    src.paused=false
    frame=openMusic()
    choose(10)
    click("Btn_Pause",frame)
    leave(frame)
    eq(key(),"BGM_Home") eq(src.paused,false)
    frame=openMusic()
    choose(10)
    src.cueName="different_scene"
    local prior=#playedKeys
    tick()
    homeCheck()
    eq(#playedKeys,prior,"do not overwrite new owner")
    frame=openMusic()
    choose(10)
    eq(#playedKeys,prior,"ambiguous prior cue must fail closed")
    leave(frame)
    src:Stop()
    frame=openMusic()
    choose(10)
    leave(frame)
    eq(src.status,"Stop")
    audio.PlayBGM("BGM_Home")
    print("PASS music 209 x 35, aliases and sort, pause clock, lock skip, prior and foreign source")
end

do
    local parent=child(scene,"Achievement")
    local tx=child(parent,"Reward").gameObject:AddComponent(U.UI.Text)
    local item={textRewardExtra=tx,Init=function(self,info,more)
        eq(more,true) tx.text=info.text hit("reward")
    end}
    for _,value in ipairs({"很长的文本很长的文本很长的文本","短"}) do
        call(CS.IllustratedBookAchievementItemController,"Init",item,{text=value},true)
        eq(item.scrollSequence,-1)
        eq(tx.rectTransform.pivot.x,0)
        eq(tx.rectTransform.killed,true)
        eq(tx.gameObject:GetComponent(U.UI.ContentSizeFitter).horizontalFit,2)
        eq(parent:GetComponent(CS.RollingText).text,value)
    end
    eq(calls506.reward,2)
    local skin={btnWearBig=child(scene,"Wear").gameObject,InitUIElements=function() hit("skinInit") end}
    call(CS.GunStateSkinPageController,"InitUIElements",skin)
    local bg=child(skin.btnWearBig.transform,"Img_WearBG").gameObject:AddComponent(CS.ExImage)
    call(CS.GunStateSkinPageController,"InitUIElements",skin)
    eq(bg.raycastTarget,true)
    eq(calls506.skinInit,2)
    -- The native exception must propagate, without losing the restored hotfix.
    local ok = pcall(call,CS.GunStateSkinPageController,"InitUIElements",{InitUIElements=function() error("native") end})
    eq(ok,false)
    call(CS.GunStateSkinPageController,"InitUIElements",skin)
    eq(calls506.skinInit,3)
end
local frame = openMusic()
selectRow(frame,"MusicScroll",10,110)
cleanup()
eq(src.cueName,"GF_Lobby_New_loop")
saved()
eq(listenerCount,0)
boot()
frame=openMusic()
selectRow(frame,"MusicScroll",10,110)
CS.Utility.loadedLevelName="MotherBase"
cleanup()
eq(src.status,"Stop")
CS.Utility.loadedLevelName="IllustratedBook"
buildOwner()
CS.CommonController.sceneJumpType=11
call(B,"ShowUI",owner)
eq(owner.transform:Find("GF0158"),nil)
CS.CommonController.sceneJumpType=0
failAsset="主页底框1"
call(B,"Start",owner)
eq(owner.transform:Find("GF0158"),nil)
eq(listenerCount,0)
assert(owner.transform:Find("Left").gameObject.activeInHierarchy)
checkReturn()
failAsset=nil
call(B,"ShowUI",owner)
root=find("GF0158",owner.transform)
homeCheck()
failAsset="dfcg_1608summer"
find("Entrance/Art/Btn_Art"):GetComponent(U.UI.Button).onClick.f()
tick()
eq(listenerCount,0)
eq(live,nil)
assert(root.dead and owner.transform:Find("Left").gameObject.activeInHierarchy)
checkReturn()
failAsset=nil
boot()
cleanup()
print("PASS M5, guide path, native exception bridge, fallback, detach, stale listeners, scene destroy")
return summary
