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
assert(load(...))()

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
-- 章节行消费由 lua_callbacks.py 直接调用成品 ConnectionController 验证。
return "settlement OK"
