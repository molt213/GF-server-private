-- Run after gf0136.lua setup in the 506 Home host. Manifest rows are from
-- the actual overlay. Each tuple fixes the row ID, outfit, count and CAB keys.
local rows, fixed = ...
local R, H = CS.ResManager, CS.HomeController
local cases = {
    {581709,11609,21,431732,431740,431778,432100,432158},
    {581710,11609,23,431732,431740,431778,432100},
    {581775,0,10,431732,431740,431778},
    {581776,0,8,431732,431740},
    {581875,11406,21,431730,431732,431740,431778,432100,432128},
    {581876,11406,23,431732,431740,431778,432100},
    {582208,214,18,431732,431740},
    {582551,212,17,431732,431740},
    {583295,0,12,431730,431732,431740,431778,432128,432158},
    {583296,0,10,431732,431740,431778,432128},
    {583433,211,19,431732,431740,431778,432128},
    {583586,0,15,431730,431732,431740,431778},
    {583587,0,12,431730,431732,432128},
    {583640,213,19,431732,431740,431778,432128},
    {583679,0,11,431732,431740,432128,432146},
    {583680,0,6},
    {583681,0,6},
    {200014,2402,10,431730,431732,431740},
    {179002,2205,8,431732,431740},
    {190314,0,21,431730,431732,431740,432100},
    {210148,4501,24,431730,431732,431740,431778,432100},
}
local get = R.GetObjectByPath
local function run(case,dual,fault)
    local key,skin,count = case[1],case[2],case[3]
    local row = assert(rows[key])
    local path,name = row.pathKey:match("^Assets/Resources/DaBao/(.+)/([^/]+)%.prefab$")
    local kalina = skin>=211 and skin<=214
    if kalina then
        path="Live2DNew/Gun/NPC_Kalina_"..skin.."/Normal"
        if fixed then
            local alias=assert(rows[592283+2*(skin-211)])
            assert(alias.pathKey=="Assets/Resources/DaBao/"..path.."/model.prefab")
            assert(table.concat(alias.hasCodes,",")==table.concat(row.hasCodes,","))
            row=alias
        end
    end
    local s,h,c=fresh(2048)
    if not dual then s.record.adjutantGroup[1]=nil end
    local a=s.record.adjutantGroup[0]
    a.skinid=skin
    a.isDamage=path:find("/Destroy",1,true)~=nil
    -- William has AVG entries only. Simulate a supplied controller here,
    -- without inferring that he can be selected as a Home adjutant.
    if kalina or path:find("William_1",1,true) then a.gunInfo=nil; a.npcInfo={} end
    local function preload()
        local seen={}
        for _,code in ipairs(row.hasCodes) do
            assert(not seen[code] and rows[code] and code~=key)
            seen[code]=rows[code].abName
        end
        if not fixed then
            if key<500000 then
                assert(not seen[431732] and #row.hasCodes==count-1)
                return true -- Same CAB already loaded, individual global mask missing.
            end
            assert(#row.hasCodes==0)
            return false
        end
        assert(#row.hasCodes==count and seen[431720]=="asset_shader" and seen[431722]=="asset_otherres")
        for j=4,#case do assert(seen[case[j]]=="asset_otherres",key) end
        return true
    end
    s.loadModel=preload
    local update=c.UpdateAdjutant
    function c:UpdateAdjutant(...)
        update(self,...)
        s.model.live2DPath,s.model.prefabName=path,name
    end
    local wanted=path.."/"..name
    R.path_ResData["Assets/Resources/DaBao/"..wanted..".prefab"]=row
    CS.ResCenter.name_resname[row.abName]="model"
    function R.GetObjectByPath(k,ext,cb,log)
        assert(k==wanted and ext==".prefab" and cb==nil and log==false,k)
        s.probes=s.probes+1
        return {Equals=function() return false end}
    end
    s.fault=fault
    h:ShowUI()
    H.isLogin=false
    tick()
    settle(7)
    local m=s.part.MeshRenderer
    local drawn=s.render.Opacity>0 and s.part._opacity>0 and m.enabled and m.isVisible
        and m.sharedMaterial~=nil and m.sharedMaterial.shader~=nil
    local redraw=fixed and fault and fault~="late"
    assert(drawn==(fixed or key<500000),key)
    assert(s.forced==(fixed and fault and 1 or 0) and s.probes==(redraw and 1 or 0),key)
    assert(s.draws==(redraw and 2 or 1) and s.rolls==1 and s.init==1 and s.voices==1,key)
    h:OnDisable()
end
for _,case in ipairs(cases) do
    for _,dual in ipairs({false,true}) do
        run(case,dual)
        if fixed then
            for _,fault in ipairs({"disabled","opacity","culled","transparent","late","material","shader"}) do
                run(case,dual,fault)
            end
        end
    end
end
R.GetObjectByPath=get
checkHooks()
print(fixed and "PASS 21 rows x 2 layouts, 294 renderer faults, 4 runtime aliases"
    or "BASE 17 empty and 4 partial model rows x 2 layouts")
