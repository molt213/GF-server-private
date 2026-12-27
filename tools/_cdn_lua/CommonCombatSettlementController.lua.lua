local util = require 'xlua.util'
xlua.private_accessible(CS.CommonCombatSettlementController)
pcall(function() xlua.private_accessible(CS.GameData) end)
pcall(function() xlua.private_accessible(CS.Mission) end)
pcall(function() xlua.private_accessible(CS.MissionInfo) end)

-- 通关后把后续关卡在客户端内存里立即置 open=true（无需重登即可在章节选择看到）。
-- 规则镜像服务端 battle_settle._story_progress：索引只收 campaign>=0、
-- duplicate_type==0、if_emergency in {0,1,3} 的 5016 主线行。
local function build_story_index()
    local idx = {}
    local ok, err = pcall(function()
        local list = CS.GameData.listMissionInfo
        if list == nil then
            return
        end
        for i = 0, list.Count - 1 do
            local info = list:GetDataByIndex(i)
            if info ~= nil then
                local id = tonumber(info.id)
                local camp = tonumber(info.campaign)
                local sub = tonumber(info.sub) or 0
                local emerg = tonumber(info.if_emergency)
                local dup = tonumber(info.duplicate_type) or 0
                if id ~= nil and camp ~= nil and camp >= 0 and dup == 0
                        and (emerg == 0 or emerg == 1 or emerg == 3) then
                    idx[camp .. '_' .. emerg .. '_' .. sub] = id
                end
            end
        end
    end)
    if not ok then
        print('[mission_unlock] build index failed: ' .. tostring(err))
    end
    return idx
end

local function story_targets(idx, camp, sub, emerg)
    local out = {}
    local function add(id)
        if id ~= nil then
            out[#out + 1] = id
        end
    end
    if emerg == 0 then
        -- 普通：同章下一节；无则下一章第 1 节；第 1 节或无下一节解锁本章紧急 1 节；
        -- 第 4 章章末且无下一节再解锁 0-1。
        local nxt = idx[camp .. '_0_' .. (sub + 1)]
        if nxt ~= nil then
            add(nxt)
        else
            add(idx[(camp + 1) .. '_0_1'])
        end
        if sub == 1 or nxt == nil then
            add(idx[camp .. '_1_1'])
        end
        if camp == 4 and nxt == nil then
            add(idx['0_0_1'])
        end
    elseif emerg == 1 then
        -- 紧急：下一节紧急；无则本章夜战 1 节（4 章再解锁 0-1）。
        local nxt = idx[camp .. '_1_' .. (sub + 1)]
        if nxt ~= nil then
            add(nxt)
        else
            add(idx[camp .. '_3_1'])
            if camp == 4 then
                add(idx['0_0_1'])
            end
        end
    elseif emerg == 3 then
        -- 夜战：下一节夜战。
        add(idx[camp .. '_3_' .. (sub + 1)])
    end
    return out
end

local function unlock_next_missions(mission)
    local info = nil
    if mission ~= nil then
        info = mission.missionInfo
    end
    if info == nil then
        info = CS.GameData.currentSelectedMissionInfo
    end
    if info == nil then
        return
    end
    local camp = tonumber(info.campaign)
    local sub = tonumber(info.sub) or 0
    local emerg = tonumber(info.if_emergency)
    local dup = tonumber(info.duplicate_type) or 0
    if camp == nil or camp < 0 or dup ~= 0
            or (emerg ~= 0 and emerg ~= 1 and emerg ~= 3) then
        return
    end
    local idx = build_story_index()
    local targets = story_targets(idx, camp, sub, emerg)
    local done = {}
    for _, mid in ipairs(targets) do
        if not done[mid] then
            done[mid] = true
            local ok, err = pcall(function()
                local m = CS.GameData.listMission:GetDataById(mid)
                if m ~= nil and not m.open then
                    m.open = true
                    print('[mission_unlock] open ' .. tostring(mid))
                end
            end)
            if not ok then
                print('[mission_unlock] set ' .. tostring(mid) .. ' failed: ' .. tostring(err))
            end
        end
    end
end

-- One cleanup per settlement screen; reset when Start begins a new settlement.
local last_scene_state = setmetatable({}, { __mode = 'k' })

local Start = function(self)
	last_scene_state[self] = nil
	self:Start();
	if not self.isAutoMission then
		-- 2026-12-22 复核：当前 Mission 不存在（listMission 缺该 id / info 为空 /
		-- listMission 异常）时不得在 mission.medal1 处抛错，否则后面的
		-- unlock_next_missions 永远执行不到；这里判空后安全跳过奖章写入，
		-- 仍按原顺序在 pcall 内调用 unlock_next_missions（其内部对 nil
		-- mission 回退 currentSelectedMissionInfo，信息缺失时直接返回）。
		local mission = nil;
		local ok_info, info = pcall(function()
			return CS.GameData.currentSelectedMissionInfo
		end)
		if ok_info and info ~= nil then
			local ok_get, m = pcall(function()
				return CS.GameData.listMission:GetDataById(info.id)
			end)
			if ok_get then
				mission = m
			end
		end
		if CS.GameData.missionResult ~= nil then
			if CS.GameData.missionResult.rank ~= CS.Rank.C and CS.GameData.missionResult.rank ~= CS.Rank.D then
				if mission ~= nil then
					mission.medal1 = true;
				else
					print('[mission_unlock] current mission missing; skip medal1')
				end
				pcall(function() unlock_next_missions(mission) end)
			end
			if mission ~= nil then
				if not mission.medal2 then
					mission.medal2 = CS.GameData.missionResult.medal4;
				end
			else
				print('[mission_unlock] current mission missing; skip medal2')
			end
		end
	end
end
util.hotfix_ex(CS.CommonCombatSettlementController,'Start',Start)

-- ===== v0.2.2 2b：主线通关后留在关卡选择界面（gf_mission_select_stay）=====
-- 原生 JumpSence/OnClickLastScene 依据 listMission[6](1-2) 的 counter>0 或
-- currentSelectedMissionInfo.isDailyExploreMission 才 ReturnLastScene，否则
-- GotoScene('Home')。新号/未通关 1-2 的存档主线结算后会被送回主界面。
-- 这里对 5016 主线（campaign>=0、duplicate_type==0、if_emergency∈{0,1,3}）且
-- 非 daily 的情况改跳 MissionSelection；daily / 非主线 / info 为空保持原行为。
pcall(function() xlua.private_accessible(CS.CommonController) end)
pcall(function() xlua.private_accessible(CS.CommonAudioController) end)
pcall(function() xlua.private_accessible(CS.DeploymentBackgroundController) end)

local function read_mission_info()
    local info = nil
    local ok, err = pcall(function()
        info = CS.GameData.currentSelectedMissionInfo
    end)
    if not ok then
        print('[gf-ui] JumpSence read currentSelectedMissionInfo failed: '
            .. tostring(err))
    end
    return info
end

local function is_daily_info(info)
    if info == nil then
        return false
    end
    local daily = false
    pcall(function()
        daily = (info.isDailyExploreMission == true)
    end)
    return daily
end

-- 5016 主线判定（与服务端 battle_settle._story_progress 及本脚本 unlock 索引
-- 同口径）：campaign>=0、duplicate_type==0、if_emergency in {0,1,3}。活动/其他
-- 非 daily 关卡（if_emergency==2 / -1 等）不算主线，保持原生跳转行为。
local function is_main_mission_info(info)
    if info == nil then
        return false
    end
    local main = false
    local ok, err = pcall(function()
        local camp = tonumber(info.campaign)
        local dup = tonumber(info.duplicate_type)
        local emerg = tonumber(info.if_emergency)
        main = (camp ~= nil and camp >= 0 and dup ~= nil and dup == 0
                and (emerg == 0 or emerg == 1 or emerg == 3))
    end)
    if not ok then
        print('[gf-ui] is_main_mission_info failed: ' .. tostring(err))
    end
    return ok and main
end

local function jump_to_mission_select(tag)
    local ok, err = pcall(function()
        CS.CommonController.GotoScene('MissionSelection')
    end)
    if ok then
        if tag == 'JumpSence' then
            print('[gf-ui] JumpSence -> MissionSelection gf_mission_select_stay')
        else
            print('[gf-ui] ' .. tostring(tag) .. ' -> MissionSelection '
                .. 'gf_mission_select_stay')
        end
        return true
    end
    print('[gf-ui] ' .. tostring(tag) .. ' GotoScene(MissionSelection) failed: '
        .. tostring(err))
    return false
end

local JumpSence = function(self)
    if self.isAutoMission then return self:JumpSence() end
    local info = read_mission_info()
    if is_main_mission_info(info) and not is_daily_info(info) then
        if jump_to_mission_select('JumpSence') then
            return
        end
        return self:JumpSence()
    end
    -- daily / 非主线 / info 为空：保留原生行为（灰域回 DailyGame / ReturnLastScene / 目标场景）。
    return self:JumpSence()
end
util.hotfix_ex(CS.CommonCombatSettlementController, 'JumpSence', JumpSence)

local OnClickLastScene = function(self)
    local previous = last_scene_state[self]
    if previous ~= nil then
        -- Clearing mission action can invalidate the info used by the original
        -- branch checks. Once cleanup starts, retry only the chosen scene.
        if previous == 'retry' then
            last_scene_state[self] = 'jumping'
            last_scene_state[self] = jump_to_mission_select('OnClickLastScene') and 'done' or 'retry'
        end
        return
    end
    if self.isAutoMission then return self:OnClickLastScene() end
    local info = read_mission_info()
    if not is_main_mission_info(info) or is_daily_info(info) then
        return self:OnClickLastScene()
    end
    -- 保留原生可点击闸门与 getCoin 提示分支（有战役币时不跳转）。
    local can_click = true
    pcall(function()
        if self.canClick == false then
            can_click = false
        end
    end)
    if not can_click then
        return
    end
    -- 排队演出闸门（2026-12-22 复核）：原生 OnClickLastScene 在 canClick/
    -- PlayUI 之后、getCoin 之前检查 GameData.queuePerformance，Count>=1 时
    -- 交回原生（UIManager::DequeuePerformance 播放掉落演出）后 return；
    -- 否则排队掉落/演出会被跳过。这里在 getCoin 前同口径委派原生。
    local queued_performance = false
    pcall(function()
        if CS.GameData.queuePerformance ~= nil
                and CS.GameData.queuePerformance.Count >= 1 then
            queued_performance = true
        end
    end)
    if queued_performance then
        return self:OnClickLastScene()
    end
    local coin = 0
    pcall(function()
        coin = tonumber(self.getCoin) or 0
    end)
    if coin ~= 0 then
        return self:OnClickLastScene()
    end
    -- 原生顺序：音效、清结算和临时队伍、再跳转。清理开始后不再委派
    -- 原生点击路径，即使场景绑定抛异常也不能让原生访问已清的结算数据。
    last_scene_state[self] = 'jumping'
    local ok_audio, err_audio = pcall(function()
        CS.CommonAudioController.PlayUI(CS.AudioUI.UI_default)
    end)
    if not ok_audio then
        print('[gf-ui] OnClickLastScene audio failed: ' .. tostring(err_audio))
    end
    local ok_clean, err_clean = pcall(function()
        CS.GameData.ClearMissionActionData()
        CS.GameData.missionResult = nil
    end)
    if not ok_clean then
        print('[gf-ui] OnClickLastScene cleanup failed: ' .. tostring(err_clean))
    end
    local ok_temp, err_temp = pcall(function()
        CS.DeploymentBackgroundController.ClearTempTeamPosData()
    end)
    if not ok_temp then
        print('[gf-ui] OnClickLastScene temp team cleanup failed: ' .. tostring(err_temp))
    end
    last_scene_state[self] = jump_to_mission_select('OnClickLastScene') and 'done' or 'retry'
end
util.hotfix_ex(CS.CommonCombatSettlementController, 'OnClickLastScene', OnClickLastScene)
