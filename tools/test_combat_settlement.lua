-- Isolated Lua mock for the active CommonCombatSettlementController patch.
local hooks, calls = {}, {}
local function record(value) calls[#calls + 1] = value end
local function expect(want)
    local got = table.concat(calls, ',')
    assert(got == want, 'expected [' .. want .. '], got [' .. got .. ']')
    calls = {}
end
xlua = { private_accessible = function() end, hotfix = function(_, name, fn) hooks[name] = fn end }
package.preload['xlua.util'] = function()
    return { hotfix_ex = function(_, name, fn) hooks[name] = fn end }
end
local scene_failure = false
local info = { campaign = 1, duplicate_type = 0, if_emergency = 0 }
local CS_mock = {
    CommonCombatSettlementController = {}, DeploymentBackgroundController = {},
    GameData = { missionResult = {}, currentSelectedMissionInfo = info },
    AudioUI = { UI_default = 7 }, CommonController = {}, CommonAudioController = {},
}
CS = CS_mock
local failure, trace_result
setmetatable(CS.GameData, {__newindex = function(t, key, value)
    if key == 'missionResult' then
        if trace_result then record('result') end
        if failure == 'result' then error('result setter failed') end
        rawset(t, 'storedResult', value)
    else
        rawset(t, key, value)
    end
end, __index = function(t, key)
    if key == 'missionResult' then return rawget(t, 'storedResult') end
end})
rawset(CS.GameData, 'missionResult', nil)
rawset(CS.GameData, 'storedResult', {})
CS.GameData.ClearMissionActionData = function()
    record('clear')
    if trace_result then CS.GameData.currentSelectedMissionInfo = nil end
    if failure == 'clear' then error('clear failed after invalidating info') end
end
CS.DeploymentBackgroundController.ClearTempTeamPosData = function()
    assert(CS.GameData.missionResult == nil, 'missionResult must be cleared first')
    record('team')
    if failure == 'team' then error('team cleanup failed') end
end
CS.CommonAudioController.PlayUI = function(...)
    assert(select('#', ...) == 1 and (...) == CS.AudioUI.UI_default, 'default PlayUI binding')
    record('audio')
end
CS.CommonController.GotoScene = function(scene)
    record(scene)
    if scene_failure then error('scene binding failed') end
end
local ui = {canClick = true, isAutoMission = false, getCoin = 0}
ui.OnClickLastScene = function() record('native_click') end
ui.JumpSence = function() record('native_jump') end
assert(loadfile('tools/_cdn_lua/CommonCombatSettlementController.lua.lua'))()

ui.isAutoMission = true
hooks.OnClickLastScene(ui); hooks.JumpSence(ui)
expect('native_click,native_jump')
ui.isAutoMission = false
info.isDailyExploreMission = true
hooks.OnClickLastScene(ui); hooks.JumpSence(ui)
expect('native_click,native_jump')
info.isDailyExploreMission = false
CS.GameData.currentSelectedMissionInfo = nil
hooks.OnClickLastScene(ui); hooks.JumpSence(ui)
expect('native_click,native_jump')
CS.GameData.currentSelectedMissionInfo = info
ui.canClick = false
hooks.OnClickLastScene(ui)
expect('')
ui.canClick = true
CS.GameData.queuePerformance = {Count = 1}
hooks.OnClickLastScene(ui)
expect('native_click')
CS.GameData.queuePerformance = {Count = 0}
ui.getCoin = 7
hooks.OnClickLastScene(ui)
expect('native_click')
ui.getCoin = 0
hooks.OnClickLastScene(ui)
expect('audio,clear,team,MissionSelection')
hooks.OnClickLastScene(ui)
expect('')
ui.Start = function() record('native_start') end
hooks.Start(ui)
expect('native_start')
CS.GameData.missionResult = {}
scene_failure = true
hooks.OnClickLastScene(ui)
expect('audio,clear,team,MissionSelection')
CS.GameData.currentSelectedMissionInfo = nil
hooks.OnClickLastScene(ui)
expect('MissionSelection')
scene_failure = false
hooks.OnClickLastScene(ui)
expect('MissionSelection')
hooks.OnClickLastScene(ui)
expect('')
-- A separate, untouched settlement can still use the original JumpSence fallback.
hooks.Start(ui); expect('native_start')
scene_failure = true
CS.GameData.currentSelectedMissionInfo = info
hooks.JumpSence(ui)
expect('MissionSelection,native_jump')
-- Refuse combined legacy gates in the original order; failed close may be
-- retried from either callback even after the native clear invalidates info.
scene_failure = false
hooks.Start(ui); expect('native_start')
ui.canClick, ui.getCoin = false, 7
CS.GameData.queuePerformance = {Count = 1}
hooks.OnClickLastScene(ui); expect('')
ui.canClick = true
hooks.OnClickLastScene(ui); expect('native_click')
CS.GameData.queuePerformance.Count = 0
hooks.OnClickLastScene(ui); expect('native_click')
ui.getCoin = 0
for _, case in ipairs({
    {'clear', 'audio,clear', 'clear,result,team,MissionSelection'},
    {'result', 'audio,clear,result', 'result,team,MissionSelection'},
    {'team', 'audio,clear,result,team', 'team,MissionSelection'},
}) do
    CS.GameData.currentSelectedMissionInfo = info
    CS.GameData.missionResult = nil
    hooks.Start(ui); expect('native_start')
    CS.GameData.missionResult = {}
    failure, trace_result = case[1], true
    hooks.OnClickLastScene(ui); expect(case[2])
    failure = nil
    hooks.JumpSence(ui); expect(case[3])
    hooks.OnClickLastScene(ui); hooks.JumpSence(ui); expect('')
    trace_result = false
end
CS.GameData.currentSelectedMissionInfo = info
hooks.Start(ui); expect('native_start')
hooks.JumpSence(ui); expect('MissionSelection')
hooks.JumpSence(ui); hooks.OnClickLastScene(ui); expect('')
hooks.Start(ui); expect('native_start')
hooks.OnClickLastScene(ui); expect('audio,clear,team,MissionSelection')
hooks.JumpSence(ui); expect('')
-- Native result parser feeds authoritative story rows to the mounted settlement patch.
local function json(fields)
    return {Contains = function(_, k) return fields[k] ~= nil end,
        GetValue = function(_, k) return fields[k] end}
end
local function row(id, counter, wins)
    return json({mission_id = {String = tostring(id)}, is_open = {String = '1'},
        is_close = {String = '0'}, counter = {String = tostring(counter)},
        win_counter = {String = tostring(wins)}})
end
local main = {id = 51, campaign = 6, duplicate_type = 0, if_emergency = 0}
local nextMain = {id = 61, campaign = 7, duplicate_type = 0, if_emergency = 0}
local old = {missionInfo = main, open = true, clocked = true, counter = 9, winCount = 5, medal1 = true}
local missions = {[51] = old}
CS.GameData.listMission = {
    GetDataById = function(_, id) return missions[id] end,
    ContainsKey = function(_, id) return missions[id] ~= nil end,
    Add = function(_, m) missions[m.missionInfo.id] = m end,
}
CS.GameData.listMissionInfo = {GetDataById = function(_, id) return id == 51 and main or id == 61 and nextMain or nil end}
CS.Mission = function() return {open = false, clocked = true, counter = 0, winCount = 0} end
CS.GameData.AnalysisMissionResult = function(_, win) return win end
local payload = json({mission_win_result = json({gf_story_rows = {Count = 2, [0] = row(51, 2, 1), [1] = row(61, 0, 0)}})})
local function analyze(win)
    return (hooks.AnalysisMissionResult or CS.GameData.AnalysisMissionResult)(payload, win)
end
CS.GameData.currentSelectedMissionInfo = info
info.isDailyExploreMission = true
assert(analyze(true) and old.clocked and missions[61] == nil, 'daily mutated story')
info.isDailyExploreMission, info.if_emergency = false, 2
assert(analyze(true) and old.clocked and missions[61] == nil, 'event mutated story')
info.if_emergency = 0
assert(not analyze(false) and old.clocked and missions[61] == nil, 'loss mutated story')
assert(analyze(true))
assert(old.open and not old.clocked and missions[61] and missions[61].open and not missions[61].clocked,
    'story unlock not applied: open=' .. tostring(old.open) .. ' close=' .. tostring(old.clocked)
        .. ' created=' .. tostring(missions[61] ~= nil))
assert(old.counter == 9 and old.winCount == 5 and old.medal1 and missions[51] == old, 'old progress replaced')
local created = missions[61]
assert(analyze(true) and missions[61] == created, 'replay replaced row')
print('STORY_UNLOCK_LUA_OK closed, missing, progress, daily/event/loss, replay')
print('SETTLEMENT_LUA_OK 14 cases')
return 'SETTLEMENT_LUA_OK 14 cases'
