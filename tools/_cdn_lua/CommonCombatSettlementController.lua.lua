local util = require 'xlua.util'
xlua.private_accessible(CS.CommonCombatSettlementController)
pcall(function() xlua.private_accessible(CS.GameData) end)
pcall(function() xlua.private_accessible(CS.Mission) end)
pcall(function() xlua.private_accessible(CS.MissionInfo) end)

-- One cleanup per settlement screen; reset when Start begins a new settlement.
local last_scene_state = setmetatable({}, { __mode = 'k' })

local Start = function(self)
	last_scene_state[self] = nil
	self:Start();
	if not self.isAutoMission then
		-- 旧档缺当前 Mission 时只跳过本地奖章写入。章节进度由结果解析回调消费。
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

-- 5016 主线判定与服务端 battle_settle._story_progress 同口径：
-- campaign>=0、duplicate_type==0、if_emergency in {0,1,3}。活动/其他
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

local function story_int(row, key)
    if not row:Contains(key) then return nil end
    local n = tonumber(row:GetValue(key).String)
    if n and n >= 0 and n <= 2147483647 and n % 1 == 0 then return n end
end

local function apply_story_row(row)
    local id = story_int(row, 'mission_id')
    if not id or id == 0 or story_int(row, 'is_open') ~= 1 or story_int(row, 'is_close') ~= 0 then return end
    local list = CS.GameData.listMission
    local m = list:GetDataById(id)
    if m == nil then
        local info = CS.GameData.listMissionInfo:GetDataById(id)
        if info == nil or list:ContainsKey(id) then return end
        m = CS.Mission()
        m.missionInfo = info
        list:Add(m)
    end
    m.open = true
    m.clocked = false
    local count, wins = story_int(row, 'counter'), story_int(row, 'win_counter')
    if count then m.counter = math.max(m.counter, count) end
    if wins then m.winCount = math.max(m.winCount, wins) end
end

local function apply_story_unlocks(data, info)
    if not is_main_mission_info(info) or is_daily_info(info) or data == nil
            or data:Contains('mission_lose_result') then return end
    if data:Contains('mission_win_result') then data = data:GetValue('mission_win_result') end
    if not data:Contains('gf_story_rows') then return end
    local rows = data:GetValue('gf_story_rows')
    for i = 0, rows.Count - 1 do
        local ok, err = pcall(apply_story_row, rows[i])
        if not ok then print('[mission_unlock] row failed: ' .. tostring(err)) end
    end
end

-- The existing xLua convention temporarily unhooks even static native calls.
-- Preserve native acceptance and exceptions; never infer unlocks from rank/ID.
local analysis_mission_result
analysis_mission_result = function(data, win, ...)
    local ok_info, info = pcall(read_mission_info)
    xlua.hotfix(CS.GameData, 'AnalysisMissionResult', nil)
    local result = table.pack(pcall(CS.GameData.AnalysisMissionResult, data, win, ...))
    xlua.hotfix(CS.GameData, 'AnalysisMissionResult', analysis_mission_result)
    if not result[1] then error(result[2], 0) end
    if result[2] == true and win == true and ok_info then
        local ok, err = pcall(apply_story_unlocks, data, info)
        if not ok then print('[mission_unlock] result failed: ' .. tostring(err)) end
    end
    return table.unpack(result, 2, result.n)
end
xlua.hotfix(CS.GameData, 'AnalysisMissionResult', analysis_mission_result)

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

-- Advance only after each binding returns normally. Keep the selected route even
-- if the first cleanup mutates the data used by the original branch checks.
local close_steps = {
    {'audio', function() CS.CommonAudioController.PlayUI(CS.AudioUI.UI_default) end},
    {'mission action', function() CS.GameData.ClearMissionActionData() end},
    {'mission result', function() CS.GameData.missionResult = nil end},
    {'temp team', function() CS.DeploymentBackgroundController.ClearTempTeamPosData() end},
}
local function resume_close(close)
    if close.running or close.done then return end
    close.running = true
    while close.step <= #close_steps do
        local step = close_steps[close.step]
        local ok, err = pcall(step[2])
        if not ok then
            close.running = false
            print('[gf-ui] OnClickLastScene ' .. step[1] .. ' failed: ' .. tostring(err))
            return
        end
        close.step = close.step + 1
    end
    close.done = jump_to_mission_select('OnClickLastScene')
    close.running = false
end

local JumpSence = function(self)
    local close = last_scene_state[self]
    if close ~= nil then return resume_close(close) end
    if self.isAutoMission then return self:JumpSence() end
    local info = read_mission_info()
    if is_main_mission_info(info) and not is_daily_info(info) then
        -- Share the success flag with the close callback, including re-entry
        -- while the scene binding is dispatching. Direct failure keeps its native fallback.
        close = {running = true, step = 1}
        last_scene_state[self] = close
        if jump_to_mission_select('JumpSence') then
            close.running, close.done = false, true
            return
        end
        last_scene_state[self] = nil
        return self:JumpSence()
    end
    -- daily / 非主线 / info 为空：保留原生行为（灰域回 DailyGame / ReturnLastScene / 目标场景）。
    return self:JumpSence()
end
util.hotfix_ex(CS.CommonCombatSettlementController, 'JumpSence', JumpSence)

local OnClickLastScene = function(self)
    local close = last_scene_state[self]
    if close ~= nil then return resume_close(close) end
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
    close = {step = 1}
    last_scene_state[self] = close
    return resume_close(close)
end
util.hotfix_ex(CS.CommonCombatSettlementController, 'OnClickLastScene', OnClickLastScene)
