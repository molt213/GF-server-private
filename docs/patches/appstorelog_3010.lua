-- 506, 3010/AppstoreLog. Keep the missing-PV workaround from 190324.
-- Never replace a different script's callback. Restore the bridge even if
-- the original method throws. Only the optional presentation work can fail soft.
local warned = {}
local function warn(key)
    if not warned[key] then
        warned[key] = true
        print("[506 OPS] skipped " .. key)
    end
end

local function install(class, method, callback)
    xlua.private_accessible(class)
    local slot = "__Hotfix0_" .. method
    if rawget(class, slot) ~= nil or class[slot] ~= nil then
        warn("occupied " .. method)
        return
    end
    local function invoke(...)
        xlua.hotfix(class, method, nil)
        local ok, result = pcall(callback, ...)
        xlua.hotfix(class, method, invoke)
        if not ok then error(result, 0) end
        if result ~= nil then return result end
    end
    xlua.hotfix(class, method, invoke)
end

local Panel = CS.OPSPanelController
install(Panel, "LoadFirstVideo", function(self)
    self:LoadBackgroundVideo()
end)

-- ResManager.CheckHasLoadAb returns void on 506. Check the same bundle
-- dictionary as LoadAb and retain only real, live LoadFromFile results.
xlua.private_accessible(CS.ResManager)
local loaded = {}
local bundles = {
    {"sprites_nospritepacker_activityops_202505", "e9db5543f77154e008537627f7073374sprites_nospritepacker_activityops_202505.ab"},
    {"sprites_nospritepacker_activityops_202507", "3d13d6e59ba5bce2a0a4219f16d314a9sprites_nospritepacker_activityops_202507.ab"},
    {"sprites_nospritepacker_activityops_202509", "ba5ff649c442c5b0804786f3f989c0d3sprites_nospritepacker_activityops_202509.ab"},
    {"sprites_nospritepacker_activityops_202602", "d224880f0c8723ef6c654a7c71ff2e4esprites_nospritepacker_activityops_202602.ab"},
    {"sprites_activemap_assess202309", "cS8qoLgzcgBuOwjAkFpWGtaBVDxyQKBi9aOOV6veKjVUeO7oxa54HSIoXGqbspritesactivemapassess202309.ab"},
}
local function alive(obj)
    return obj ~= nil and not obj:Equals(nil)
end
local function alreadyLoaded(key, file)
    local cache = CS.ResManager.abpath_AB
    return cache ~= nil and ((cache:ContainsKey(key) and alive(cache[key]))
        or (cache:ContainsKey(file) and alive(cache[file])))
end
local function preload(key, file)
    if alive(loaded[key]) then return end
    loaded[key] = nil
    local ok, present = pcall(alreadyLoaded, key, file)
    if ok and present then return end
    local path = CS.UnityEngine.Application.persistentDataPath .. "/Android/New/" .. file
    local bundle = CS.UnityEngine.AssetBundle.LoadFromFile(path)
    if alive(bundle) then loaded[key] = bundle else warn(key) end
end

-- 506 has no native fields for these two keys. Keep them outside OPSPanelConfig.
-- Limit parsing to the four verified campaigns and never reuse the previous page.
local config
local function readConfig(self, id)
    if id ~= -75 and id ~= -76 and id ~= -77 and id ~= -78 then return end
    local asset = CS.ResManager.GetObjectByPath("ProfilesConfig/OPSPanel/Campion" .. id, ".txt")
    if not alive(asset) or type(asset.text) ~= "string" then return end
    local data = {id=id, owner=self:GetInstanceID(), rules={}}
    for line in asset.text:gmatch("[^\r\n]+") do
        if id == -75 then
            local a,b,path = line:match("^MoveXControlTimeline|(%-?%d+),(%-?%d+)|([^|]+)$")
            if path and tonumber(a) < tonumber(b) then
                data.move = {first=tonumber(a), last=tonumber(b), path=path}
            end
        else
            local order,path,selected,on = line:match("^SpotSelectShow|(%d+)|([^|]+)|([01])|([01])$")
            if path then
                local key = selected == "1" and tonumber(order) or 0
                if key > 0 or selected == "0" then
                    local list = data.rules[key] or {}
                    list[#list+1] = {path=path, active=on=="1"}
                    data.rules[key] = list
                end
            end
        end
    end
    config = data
end
install(Panel, "Load", function(self, id)
    config = nil
    self:Load(id)
    if not pcall(readConfig, self, id) then warn("Campion") end
end)

local function current(self)
    return config and self and self.campaionId == config.id and self:GetInstanceID() == config.owner
end
local function setRule(parent, rule)
    local trans = parent:Find(rule.path)
    if alive(trans) and alive(trans.gameObject) then trans.gameObject:SetActive(rule.active) end
end
local function applySelection(self, selected, field)
    if not current(self) then return end
    local order = 0
    if selected ~= nil then
        if not alive(selected) then return end
        order = selected[field]
        if not order or order <= 0 then return end
    end
    local list = config.rules[order]
    if not list then return end
    local parent = self.transform.parent
    if not alive(parent) then return end
    for _,rule in ipairs(list) do
        if not pcall(setRule, parent, rule) then warn(rule.path) end
    end
end
install(Panel, "TriggerSelectOPSMissionBase", function(self, mission)
    self:TriggerSelectOPSMissionBase(mission)
    if not pcall(applySelection, self, mission, "order") then warn("mission") end
end)
install(Panel, "TriggerSelectOPSSpot", function(self, spot)
    self:TriggerSelectOPSSpot(spot)
    if not pcall(applySelection, self, spot, "missionHolderOrder") then warn("spot") end
end)

-- CheckScalePos and MovePos both call CheckOtherPos after changing the map.
-- Only sample the authored background director, never create a new timeline.
local function sample(bg)
    local panel = Panel.Instance
    if not current(panel) or not alive(bg) or not alive(bg.map) then return end
    local move = config.move
    local x = bg.map.transform.localPosition.x
    if type(x) ~= "number" or x ~= x then return end
    local root = panel.transform.parent
    if not alive(root) then return end
    local node = root:Find(move.path)
    if not alive(node) then return end
    local director = node:GetComponent(typeof(CS.UnityEngine.Playables.PlayableDirector))
    if not alive(director) or not alive(director.playableAsset) then return end
    local duration = director.duration
    if not (duration > 0 and duration < math.huge) then return end
    local t = math.max(0, math.min(1, (x-move.first)/(move.last-move.first))) * duration
    local id = director:GetInstanceID()
    if move.id == id and move.time == t then return end
    if move.id ~= id then director:Pause() end
    director.time = t
    director:Evaluate()
    move.id, move.time = id, t
end
install(CS.OPSPanelBackGround, "CheckOtherPos", function(self)
    self:CheckOtherPos()
    if config and config.move and not pcall(sample, self) then warn("MoveXControlTimeline") end
end)
install(Panel, "InitBackground", function(self)
    for _,entry in ipairs(bundles) do
        if not pcall(preload, entry[1], entry[2]) then warn(entry[1]) end
    end
    self:InitBackground()
    if config and config.move then
        config.move.id = nil
        if not pcall(function() sample(CS.OPSPanelBackGround.Instance) end) then warn("initial timeline") end
    end
end)

-- 5044.c17 act boundaries by story ID, not mission number. Fetch 5186.c10
-- through the same localized table as the stock title. No changes to the list,
-- script array, click targets, save data, or the native unlock decision.
local chapters = {
    [-75] = {key="story_playback-50000046", first=1417, ends={1419,1421,1424,1426,1428,1432,1433}},
    [-76] = {key="story_playback-50000047", first=1434, ends={1443}},
    [-78] = {key="story_playback-50000048", first=1445, ends={1450,1453,1464}},
}
local function decorate(self, info)
    local chapter = info and chapters[info.campaign]
    if not chapter or not info.id or info.id < chapter.first or info.isUnLocked ~= true then return end
    for act,last in ipairs(chapter.ends) do
        if info.id <= last then
            local text = self.textTitle
            if not alive(text) or type(text.text) ~= "string" or text.text == "" then return end
            local labels = CS.PLTable.Instance:GetTableLang(chapter.key)
            if not labels or labels == chapter.key then return end
            local i = 0
            for label in (labels .. ";"):gmatch("([^;]*);") do
                i = i+1
                if i == act and label ~= "" then
                    local prefix = "【" .. label .. "】"
                    if text.text:sub(1,#prefix) ~= prefix then text.text = prefix .. text.text end
                    return
                end
            end
            return
        end
    end
end
install(CS.IllustratedBookAVGLabelController, "Init", function(self, info)
    self:Init(info)
    if not pcall(decorate, self, info) then warn("story label") end
end)

-- The normal 506 AudioTemplate lookup already produces the spaced cue.
-- A direct #209 table-key lookup needs the same spelling at the file boundary.
install(CS.AudioResManager, "GetFilePathBGM", function(cue)
    if cue == "BGM_No_Why" then cue = "BGM_No Why" end
    return CS.AudioResManager.GetFilePathBGM(cue)
end)

-- 506 PresentInfo.get_dueTime reads StcPresent.due_time directly. An empty
-- deadline uses the native permanent branch for both the UI and the click.
local shopTickets = {
    [1500023]=true, [1500045]=true, [1500107]=true, [1500128]=true, [1500135]=true,
    [1500142]=true, [1500149]=true, [1500152]=true, [1500164]=true, [1500190]=true,
    [1500203]=true, [1500237]=true, [1500246]=true, [1500253]=true, [1500260]=true,
}
install(CS.PresentInfo, "get_dueTime", function(self)
    if shopTickets[self.item_id] then return "" end
    return self.due_time
end)

-- 首充展示. 506 的军需页沿用 98001 和原生跳转。仅配套服务端把这一行的 pointprice 标成 6。
do
    local Card, D = CS.MallGoodController, CS.GameData
    local C, Net = CS.CommonController, CS.ConnectionController
    local priceIcons = setmetatable({}, {__mode = "k"})
    local function offer(good)
        return good and good.id == 98001 and good.classificationId == 2000
            and good.gem == 60 and good.pointPrice == 6
    end
    local function price(self, good)
        if not offer(good) then return end
        self.textPrice.text = good.restNumber == 0 and "已购" or "6 元"
        local icon = self.imgPriceIcon
        if alive(icon) and icon.enabled then
            icon.enabled = false
            priceIcons[self] = icon
        end
    end
    local function notify(message)
        C.LightMessageTips(message)
    end
    local function confirm(self, good)
        local info, rec = D.userInfo, D.userRecord
        if not info or not rec then return notify("请重新登录后再试") end
        if good.restNumber == 0 then return notify("本档已售罄") end
        local before = rec.spendPoint
        local function current()
            return D.userInfo == info and D.userRecord == rec and rec.spendPoint == before
        end
        local function failed()
            if current() then notify("充值未确认，请重试或重新登录查看") end
        end
        local function accept(www)
            if not current() then return end
            local data = Net.DecodeAndMapJson(www.text, true)
            if not data or not data:Contains("status") or data:GetValue("status").Int ~= 1 then
                return failed()
            end
            local after = tonumber(data:GetValue("spend_point").String)
            local gem = data:GetValue("gem").Int
            local first = data:GetValue("first").Int
            local replay = data:GetValue("replay").Int
            if not after or math.abs(after - before - 6) > 0.000001 or gem < 0
                or (replay ~= 0 and replay ~= 1) or (first ~= 0 and first ~= 1)
                or (first == 1 and (replay ~= 0 or before ~= 0)) then return failed() end
            if before == 0 then
                local row
                if first == 1 then row = data:GetValue("prize")[0]
                elseif replay == 1 and data:Contains("sync") then row = data:GetValue("sync") end
                if not row then return failed() end
                local guns = row:GetValue("guns")
                if guns.Count ~= 1 or guns[0]:GetValue("gun_id").Int ~= 106 then return failed() end
                local id = guns[0]:GetValue("gun_with_user_id").Int
                if id <= 0 then return failed() end
                if not D.listGun:GetDataById(id) then
                    local pkg = D.listPrize:GetDataById(99999)
                    if not pkg then return failed() end
                    -- 使用 5079 的四资与契约，实例号来自本笔响应。extra 必须为 nil，避免被当正文解码。
                    pkg:GetPackage("Mall", nil, true, true, false, row, false)
                    D.UpdateTeamList()
                end
            end
            info.gem, rec.spendPoint = gem, after
            if good.restNumber > 0 then good.restNumber = good.restNumber - 1 end
            CS.CommonTopController.TriggerRefershResourceEvent()
            if alive(self) and self.good == good then price(self, good) end
            notify(before == 0 and "首充成功，FAL 和补给已到账" or "60 钻石已到账")
        end
        local function submit()
            if not current() or not alive(self) or self.good ~= good then return end
            local body = string.format('{"mall_id":98001,"num":1,"spend_before":%.15g}', before)
            Net.CreateConnection("Mall/gemToGiftbag", "", CS.System.Text.StringBuilder(body),
                function(www)
                    if not pcall(accept, www) then failed() end
                end, failed, false)
        end
        local message = "单机模拟充值 6 元，获得 60 钻石。无需支付，不扣钻石。"
        if before == 0 then message = message .. "\n首充加赠五星 FAL、四项资源各 1000 和两种制造契约各 10。" end
        C.CustomConfirmBox(message, "确认充值", CS.UnityEngine.Events.UnityAction(function()
            if not pcall(submit) then failed() end
        end), "取消", nil, true, false)
    end
    xlua.private_accessible(Card)
    if Card.__Hotfix0_Init ~= nil or Card.__Hotfix0_OnClick ~= nil then
        warn("occupied 98001 card")
        return
    end
    install(Card, "Init", function(self, good)
        local icon = priceIcons[self]
        if icon then
            if alive(icon) then icon.enabled = true end
            priceIcons[self] = nil
        end
        self:Init(good)
        price(self, good)
    end)
    install(Card, "OnClick", function(self)
        if not offer(self.good) then return self:OnClick() end
        if not pcall(confirm, self, self.good) then notify("首充页面异常，请重新打开商城") end
    end)
end
