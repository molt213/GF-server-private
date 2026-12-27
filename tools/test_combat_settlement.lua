-- Isolated Lua mock for the active CommonCombatSettlementController patch.
local hooks, calls = {}, {}
local function record(value) calls[#calls + 1] = value end
local function expect(want)
    local got = table.concat(calls, ',')
    assert(got == want, 'expected [' .. want .. '], got [' .. got .. ']')
    calls = {}
end
xlua = { private_accessible = function() end }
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
CS.GameData.ClearMissionActionData = function() record('clear') end
CS.DeploymentBackgroundController.ClearTempTeamPosData = function()
    assert(CS.GameData.missionResult == nil, 'missionResult must be cleared first')
    record('team')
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
-- JumpSence did not clean state, so its original fallback is still allowed.
scene_failure = true
CS.GameData.currentSelectedMissionInfo = info
hooks.JumpSence(ui)
expect('MissionSelection,native_jump')
print('SETTLEMENT_LUA_OK 14 cases')
return 'SETTLEMENT_LUA_OK 14 cases'
