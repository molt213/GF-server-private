-- 190330 base hooks (tools/_cdn_lua/ConnectionController.lua.lua).
local util = require 'xlua.util'
xlua.private_accessible(CS.ConnectionController)

local EnqueueAndRequest = function(request)
    if CS.ConnectionController.currentRequest ~= nil then
        if CS.ConnectionController.currentRequest.sceneName ~= CS.Utility.loadedLevelName then
            if CS.ConnectionController.currentRequest.timeOut then
                CS.ConnectionController.existsRequest = false
            end
        end
    end
    CS.ConnectionController.EnqueueAndRequest(request)
end

local ReLogin = function()
    CS.CommonSceneManagerController.instance.needResetBuildScene = false
    CS.ConnectionController.ReLogin()
end

util.hotfix_ex(CS.ConnectionController, 'ReLogin', ReLogin)

-- PR3 additive client consumers. Preserve native callback errors and results;
-- only ordinary timer starts with a valid matching row avoid the settlement path.
do
    -- >>> timed mission and current guide
    local function guarded(fn, ...)
        if not pcall(fn, ...) then print('[gf-pr3] compatibility callback unavailable') end
    end

    local function install(class, method, callback)
        guarded(function()
            if not class then return end
            xlua.private_accessible(class)
            local slot = '__Hotfix0_' .. method
            if rawget(class, slot) ~= nil or class[slot] ~= nil then return end
            util.hotfix_ex(class, method, callback)
        end)
    end

    local function startTimed(self, data)
        if tonumber(self.isQuick) ~= 0 or not data or not data:Contains('auto_mission_act_info') then return false end
        local missionId = tonumber(self.autoMissionInfo.missionId)
        local game = CS.GameData
        local mission = game.listMission:GetDataById(missionId)
        if not mission then return false end
        local rows = data:GetValue('auto_mission_act_info')
        for i = 0, rows.Count - 1 do
            local row = rows[i]
            if tonumber(row:GetValue('auto_mission_id').String) == missionId then
                local action = CS.AutoMissionAction(row)
                local teams = action.listTeamId
                if action.restTime <= 0 or teams.Count ~= self.listTeamIds.Count then return false end
                for j = 0, teams.Count - 1 do
                    if teams[j] ~= self.listTeamIds[j] then return false end
                end
                local current = game.listAutoMissionAction
                self.mission = mission
                for j = 0, current.Count - 1 do
                    if tonumber(current[j].info.missionId) == missionId then
                        current[j] = action
                        return true
                    end
                end
                current:Add(action)
                return true
            end
        end
        return false
    end

    install(CS.RequestStartAutoMission, 'SuccessJsonHandleData', function(self, data)
        local ok, handled = pcall(startTimed, self, data)
        if ok and handled then return end
        return self:SuccessJsonHandleData(data)
    end)

    guarded(function()
        local C, M = CS.CommonGuideController, CS.GuideManagerController
        if not C or not M then return end
        xlua.private_accessible(C)
        xlua.private_accessible(M)
        if C.__Hotfix0_RequestSetGuideInfo or M.__Hotfix0_Skip then return end

        -- Native Skip sets the completion action but also marks every step.
        -- Defer its synchronous request while it operates on an empty array.
        local owner, requested
        util.hotfix_ex(C, 'RequestSetGuideInfo', function(self)
            if self == owner then
                requested = true
                return
            end
            return self:RequestSetGuideInfo()
        end)

        local function index(value)
            return tonumber(value) or CS.System.Convert.ToInt32(value)
        end

        local function skip(manager)
            local c = C.Instance
            local bits, step = c.arrGuideStatus, index(manager.currentGuide)
            local limit = index(CS.GuideType.End)
            if owner or step ~= index(c.currentGuide) or step < 0 or step >= limit or step >= bits.Length then return end
            -- The server rejects a fully set course, even on the final bit.
            local spare = false
            for i = 0, bits.Length - 1 do
                if i < limit and i ~= step and not bits[i] then spare = true break end
            end
            if not spare then return end

            local empty = CS.System.Array.CreateInstance(typeof(CS.System.Boolean), 0)
            local previous, done = c.currentAction, bits[step]
            owner, requested = c, false
            local ok = pcall(function()
                c.arrGuideStatus = empty
                assert(c.arrGuideStatus.Length == 0)
                manager:Skip()
            end)
            owner = nil
            c.arrGuideStatus = bits
            if ok and requested then
                bits[step] = true
                if pcall(function() c:RequestSetGuideInfo() end) then return end
                bits[step] = done
            end
            c.currentAction = previous
            print('[guide] skip interrupted')
        end

        util.hotfix_ex(M, 'Skip', function(self) guarded(skip, self) end)
    end)
    -- <<< timed mission and current guide

    local function after(fn, data, ...)
        guarded(fn, data)
        return ...
    end

    local function repaint(id)
        local spot = CS.DeploymentBackgroundController.Instance.listSpot:GetDataById(id)
        if spot and spot.spotAction and spot.spotAction.belong == CS.Belong.enemy then
            spot:UpdateColor(spot.spotAction.belong, false)
        end
    end

    local function surround(data)
        if not data or not data:Contains('gf_enemy_surround') or data:Contains('night_spots') then return end
        local ids = data:GetValue('gf_enemy_surround')
        for i = 0, ids.Count - 1 do guarded(function() repaint(ids[i].Int) end) end
    end

    local function syncRoster(data, field)
        if not data or not data:Contains(field) then return end
        local rows = data:GetValue(field)
        local game, changed = CS.GameData, false
        local guns = game.listGun
        for i = 0, rows.Count - 1 do
            guarded(function()
                local row = rows[i]
                local id = tonumber(row:GetValue('id').String)
                local gid = tonumber(row:GetValue('gun_id').String)
                if not id or id <= 0 or not gid or gid <= 0 or guns:GetDataById(id) ~= nil then return end
                local gun = CS.GF.Battle.Gun(id, gid, false)
                if gun and tonumber(gun.id) == id and not guns:ContainsKey(id) then
                    guns:Add(gun)
                    changed = true
                end
            end)
        end
        if changed then game.UpdateTeamList() end
    end

    -- A single-mail claim uses Request's WWW callback, not the home data hook.
    -- Only mirror the server's new instances; native code still owns the claim.
    local function isSingleClaim(request)
        local route = request.functionName
        return route == 'Index/getResourceInMail' or route == 'Index/getMailResource'
    end

    local function syncMail(request, www)
        if isSingleClaim(request) then syncRoster(request:GetJson(www.text), 'gun_with_user_add_list') end
    end

    -- Requests can be queued again. Remember the delegate read back from xLua,
    -- not the Lua function assigned to it, without keeping a request alive.
    local wrapped = setmetatable({}, {__mode = 'kv'})
    local function wrapMail(request)
        if not isSingleClaim(request) then return end
        local complete = request.complateHandler
        if not complete or wrapped[request] == complete then return end
        request.complateHandler = function(www)
            guarded(syncMail, request, www)
            return complete(www)
        end
        wrapped[request] = request.complateHandler
    end

    if CS.Request then guarded(xlua.private_accessible, CS.Request) end
    util.hotfix_ex(CS.ConnectionController, 'EnqueueAndRequest', function(request)
        if request then guarded(wrapMail, request) end
        EnqueueAndRequest(request)
    end)

    local function syncMall(data)
        if data and data:Contains('gf_gun_add_list') and data:GetValue('status').Int == 1 then
            syncRoster(data, 'gf_gun_add_list')
        end
    end

    local function syncHome(data)
        syncRoster(data, 'gf_guide_roster')
    end

    install(CS.MallGood, 'RequestBuyGoodHandle', function(self, data)
        return after(syncMall, data, self:RequestBuyGoodHandle(data))
    end)
    install(CS.RequestHomeData, 'SuccessJsonHandleData', function(self, data)
        return after(syncHome, data, self:SuccessJsonHandleData(data))
    end)

    local function mirrorTickets(total)
        total = tonumber(total)
        if not total or total < 0 or total % 1 ~= 0 then return end
        local game = CS.GameData
        local pools, user = game.listGashaInfo, game.userInfo
        if not pools or not user then return end
        for i = 0, pools.Count - 1 do
            guarded(function()
                local id = tonumber(pools[i].id)
                if id and id > 0 and user:GetGashaPoolExchangeCoinByPoolId(id) ~= total then
                    user:SetGashaPoolExchangeCoinByPoolId(id, total)
                end
            end)
        end
    end

    install(CS.GashaponController, 'UpdateCurrentGashaPoolExchangCoin', function(self, total)
        return after(mirrorTickets, total, self:UpdateCurrentGashaPoolExchangCoin(total))
    end)

    local function syncGift(data)
        if not data or not data:Contains('gf_gift_after') then return end
        local row = data:GetValue('gf_gift_after')
        local gun = CS.GameData.listGun:GetDataById(row:GetValue('gun_with_user_id').Int)
        if not gun then return end
        local exp, level = row:GetValue('gun_exp').Int, row:GetValue('gun_level').Int
        local favor, life = row:GetValue('favor').Int, row:GetValue('life').Int
        if gun.experience ~= exp then gun.experience = exp end
        if gun.level ~= level then gun.level = level end
        if gun.favor ~= favor then gun.favor = favor end
        if gun.life ~= life then gun.life = life end
        local screens = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.GunStateController))
        if screens then
            for i = 0, screens.Length - 1 do guarded(function() screens[i]:RefreshUIAfterGift() end) end
        end
    end

    install(CS.RequestGiveGiftToGun, 'SuccessJsonHandleData', function(self, data)
        return after(syncGift, data, self:SuccessJsonHandleData(data))
    end)

    guarded(function()
        if not CS.DeploymentSpotController then return end
        xlua.private_accessible(CS.DeploymentSpotController)
        install(CS.DeploymentController, 'RequestStartTurnHandle', function(self, data)
            return after(surround, data, self:RequestStartTurnHandle(data))
        end)
    end)
end
