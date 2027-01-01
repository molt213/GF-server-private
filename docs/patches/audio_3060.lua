local util = require 'xlua.util'
xlua.private_accessible(CS.CommonAudioController)
xlua.private_accessible(CS.DeploymentUIController)
xlua.private_accessible(CS.DeploymentController)
xlua.private_accessible(CS.DeploymentFriendlyTeamController)

-- PlayCharacterVoiceHandle 在下方欢迎对话框段内统一安装，并保留 ModMod 归一。


-- 每个 key 只报一次，避免刷爆 logcat
local reported = {}

local function note(where, name, err)
	local key = tostring(where) .. '|' .. tostring(name)
	if reported[key] then
		return
	end
	reported[key] = true
	print('[gf-audio] ' .. tostring(where) .. ' swallowed: ' .. tostring(name)
		.. ' / ' .. tostring(err))
end

local SoundSourcePlay = function(self, audioName, sourceWrapper)
	local ok, err = pcall(function()
		self:SoundSourcePlay(audioName, sourceWrapper)
	end)
	if not ok then
		note('SoundSourcePlay', audioName, err)
	end
end

local PlaySoundHandle = function(self, audioName, soundSource)
	local ok, err = pcall(function()
		self:PlaySoundHandle(audioName, soundSource)
	end)
	if not ok then
		note('PlaySoundHandle', audioName, err)
	end
end

local uiN=0
local PlayUI = function(...)
 local ok, err=pcall(CS.CommonAudioController.PlayUI,...)
 if uiN<15 then
  print('[gf-ui] play='..tostring(select(1,...))..' n='..select('#',...)..' ok='..tostring(ok)..' err='..tostring(err))
  uiN=uiN+1
 end
 if not ok then note('PlayUI', select(1,...), err) end
end

util.hotfix_ex(CS.CommonAudioController, 'SoundSourcePlay', SoundSourcePlay)
util.hotfix_ex(CS.CommonAudioController, 'PlaySoundHandle', PlaySoundHandle)
util.hotfix_ex(CS.CommonAudioController, 'PlayUI', PlayUI)

-- 友军 AI 在本环境缺 currentSpot/BuildingAction，WaitAction 每帧 NRE；
-- 它会通过 TriggerSelectTeam 冒泡进 OnClickButton，掐断按钮的主逻辑。
local WaitAction = function(self)
	local ok, err = pcall(function()
		self:WaitAction()
	end)
	if not ok then
		note('FriendlyWaitAction', '', err)
	end
end

util.hotfix_ex(CS.DeploymentFriendlyTeamController, 'WaitAction', WaitAction)

-- SelectTeam 在缺少 SangvisSkillPanel 预制物时也会 NRE，同样兜住。
local SelectTeam = function(self, team, checkHolder)
	local ok, err = pcall(function()
		self:SelectTeam(team, checkHolder)
	end)
	if not ok then
		note('SelectTeam', '', err)
	end
end

util.hotfix_ex(CS.DeploymentController, 'SelectTeam', SelectTeam)

-- 灰域战斗：选中梯队时 OnSelectTeamSkillUI 收到 team=nil，转手调用
-- DeploymentFairySkillPanelController.OnSelectTeam(nil)，面板内部解引用空对象抛
-- NRE；异常沿 UnityEvent 冒泡，后续监听器（真正的选中动作）不执行 → 客户端从不
-- 发 Mission/teamMove，梯队永远不动（2026-10-28 实机 17:10/17:13/17:14 栈）。
-- 面板刷新失败不该掐断选中链路，兜住。
local FairyOnSelectTeam = function(self, team)
	local ok, err = pcall(function()
		self:OnSelectTeam(team)
	end)
	if not ok then
		note('FairyOnSelectTeam', '', err)
	end
end

util.hotfix_ex(CS.DeploymentFairySkillPanelController, 'OnSelectTeam', FairyOnSelectTeam)

-- 诊断：确认「战役结算」按钮点击是否真的进到 OnClickButton，以及主逻辑是否跑完。
local OnClickButton = function(self, buttonName)
	CS.UnityEngine.Debug.Log('[gf-ui] OnClickButton ' .. tostring(buttonName))
	if tostring(buttonName) == 'resultMenu' then
		local ok, info = pcall(function() return CS.GameData.currentSelectedMissionInfo end)
		local ok2, endless = pcall(function() return info and info.isEndless end)
		CS.UnityEngine.Debug.Log('[gf-ui] resultMenu info=' .. tostring(info)
			.. ' endless=' .. tostring(endless) .. ' ok=' .. tostring(ok)
			.. ' ok2=' .. tostring(ok2))
	end
	local ok, err = pcall(function()
		return self:OnClickButton(buttonName)
	end)
	CS.UnityEngine.Debug.Log('[gf-ui] OnClickButton done ok=' .. tostring(ok)
		.. ' err=' .. tostring(err))
end

util.hotfix_ex(CS.DeploymentUIController, 'OnClickButton', OnClickButton)

-- ===== 2026-11-09：BGM 保护 —— 屏蔽 GFCriSourceExclusive.DetachAnalyzer =====
-- 现象：大厅进厅后约 10s（语音/看板娘路径）CriAtomExOutputAnalyzer 被 detach，
-- CRI 打出 "CriAtomExPlayer is forced to stop for detaching
-- CriAtomExOutputAnalyzer."，BGM 停住且 30s 内不恢复；标题画面（无看板娘）
-- 时 BGM 连续输出、无 detach。
-- 反汇编：GFCriSourceExclusive::Update 0x20f8260 bl DetachAnalyzer(0x20f80e0)，
-- DetachAnalyzer 0x20f8158 尾调用 CriAtomExOutputAnalyzer::DetachExPlayer。
-- 该类带 xLua hotfix 前置（static_fields+0x10 = __Hotfix0_DetachAnalyzer），
-- 注册后 native 函数体整段不执行，DetachExPlayer 不再被调用。
-- 注意：hotfix 只阻止“未来的 detach”，不主动恢复已经被 stop 的播放。
local okShield, errShield = pcall(function()
	xlua.private_accessible(CS.GFCriSourceExclusive)
	local suppressed = 0
	local DetachAnalyzer = function(self)
		-- 复刻 native 前半段：清空 listenerSpectrumLevel0。原 native 在调用
		-- DetachExPlayer 前就把它置 null；清零后 Update 下一帧会在
		-- listener==null 处提前返回，避免每帧重入本函数。
		pcall(function()
			self.listenerSpectrumLevel0 = nil
		end)
		if suppressed == 0 then
			print('[gf-audio] DetachAnalyzer suppressed by gf shield')
		end
		suppressed = suppressed + 1
	end
	xlua.hotfix(CS.GFCriSourceExclusive, 'DetachAnalyzer', DetachAnalyzer)
end)
print('[gf-audio] DetachAnalyzer shield ok=' .. tostring(okShield)
	.. ' err=' .. tostring(errShield))

-- ===== 2026-11-10：ACF 注册修复 =====
-- get_filePathAcf 找的是 New/<name>.acf.bytes，设备上不存在；
-- 而 New/<name>.acf（8000B，含 Music/Voices bus）存在但从不被查。
-- 没有这个 ACF 时 CRI 只有 MasterOut 一个 bus，BGM 的 cue 引用 Music → 静音。
local okAcf, errAcf = pcall(function()
	local acf = CS.UnityEngine.Application.persistentDataPath .. "/Android/New/Girls_Frontline_ADX2_Project.acf"
	xlua.private_accessible(CS.AudioResManager)
	xlua.hotfix(CS.AudioResManager, 'get_filePathAcf', function() return acf end)
	print('[gf-audio] acf hotfix -> ' .. acf)
end)
print('[gf-audio] acf hotfix ok=' .. tostring(okAcf) .. ' err=' .. tostring(errAcf))

-- >>> gf welcome dialog snippet begin
-- Track the native UpdateHomeAdjutant(bool playLogin) call (506: 0x2e4b960).
-- Its welcome branches call PlayCharacterVoice with this adjutant's voice code;
-- only a successful matching inner PlayCharacterVoiceHandle may supply text.
-- No synthesized playback, event lookup by guessed ID, or delayed delivery.
do
pcall(function() xlua.private_accessible(CS.HomeController) end)
pcall(function() xlua.private_accessible(CS.HomeAdjutantController) end)
pcall(function() xlua.private_accessible(CS.CommonAudioController) end)
pcall(function() xlua.private_accessible(CS.AdjutantInfo) end)
pcall(function() xlua.private_accessible(CS.Data) end)

local gf_dialog_seen = setmetatable({}, { __mode = 'k' })
local welcome

local function normalize_voice(code)
    if code ~= nil then return (string.gsub(code, 'ModMod', 'Mod')) end
end

local function capture_welcome(audio, character, voice, playback)
    if not welcome or welcome.text or type(voice) ~= 'string' or voice == '' then return end
    -- Native playback returns a positive ID; zero is the no-instance path and
    -- the CRI invalid ID is UINT32_MAX. Neither is evidence of playback.
    if type(playback) ~= 'number' or playback < 1 or playback >= 4294967295
            or playback % 1 ~= 0 then return end
    local adj = welcome.adjutant.adjutantInfo
    if not adj or normalize_voice(adj:GetVoiceCode()) ~= character then return end
    if voice ~= 'HELLO' then
        local npc = CS.Data.GetNpcLoginVoiceType(adj.id)
        if npc ~= voice then return end
    end
    welcome.played = true
    local code = adj:GetVoiceDialogCode()
    if not code or code == '' then code = character end
    local text = audio:GetCharacterDialog(code, voice)
    if text ~= nil and tostring(text) ~= '' then welcome.text = tostring(text) end
end

-- util.hotfix_ex does not reinstall its slot if the native call raises.
local function welcome_hotfix(cls, method, callback)
    local function wrapper(...)
        xlua.hotfix(cls, method, nil)
        local result = table.pack(pcall(callback, ...))
        xlua.hotfix(cls, method, wrapper)
        if not result[1] then error(result[2], 0) end
        return table.unpack(result, 2, result.n)
    end
    xlua.hotfix(cls, method, wrapper)
end

local function gf_welcome_play(self, character, voice, ...)
    character = normalize_voice(character) -- preserve the mounted base patch
    local ret = table.pack(self:PlayCharacterVoiceHandle(character, voice, ...))
    if welcome then
        local ok, err = pcall(capture_welcome, self, character, voice, ret[1])
        if not ok then print('[gf-ui] welcome playback capture failed: ' .. tostring(err)) end
    end
    return table.unpack(ret, 1, ret.n)
end

local function gf_dialog_update(self, text, ...)
    local ret = table.pack(self:UpdateDialogText(text, ...))
    if welcome and welcome.home == self and text ~= nil and tostring(text) ~= '' then
        welcome.native_line = true
    end
    return table.unpack(ret, 1, ret.n)
end

local function active_home(adjutant)
    local home = CS.UnityEngine.Object.FindObjectOfType(typeof(CS.HomeController))
    if home and home.gameObject.activeInHierarchy and home.adjutantController == adjutant then return home end
end

local function gf_update_home_adjutant(self, playLogin, ...)
    local ok, home = false, nil
    if playLogin == true then ok, home = pcall(active_home, self) end
    local previous = welcome
    local current
    if ok and home and not gf_dialog_seen[home] then current = {adjutant = self, home = home} end
    welcome = current
    local ret = table.pack(pcall(function(...) return self:UpdateHomeAdjutant(playLogin, ...) end, ...))
    welcome = previous
    if not ret[1] then error(ret[2], 0) end
    -- Only a line rendered by this native login call for its own Home can
    -- suppress the fallback. An unrelated earlier Home prompt is not a welcome.
    if current and current.played and current.native_line then
        gf_dialog_seen[home] = true
    elseif current and current.text then
        local shown, err = pcall(function()
            if active_home(self) ~= home or gf_dialog_seen[home] then return end
            home:UpdateDialogText(current.text, true)
            gf_dialog_seen[home] = true
            print('[gf-ui] welcome dialog shown')
        end)
        if not shown then print('[gf-ui] welcome dialog failed: ' .. tostring(err)) end
    end
    return table.unpack(ret, 2, ret.n)
end

local gf_welcome_hook_ok, gf_welcome_hook_err = pcall(function()
    welcome_hotfix(CS.HomeController, 'UpdateDialogText', gf_dialog_update)
    welcome_hotfix(CS.CommonAudioController, 'PlayCharacterVoiceHandle', gf_welcome_play)
    welcome_hotfix(CS.HomeAdjutantController, 'UpdateHomeAdjutant', gf_update_home_adjutant)
end)
print('[gf-ui] welcome dialog hook ok=' .. tostring(gf_welcome_hook_ok)
    .. ' err=' .. tostring(gf_welcome_hook_err))
end
-- <<< gf welcome dialog snippet end

-- >>> gf audio stale cleanup begin
-- Names and sizes follow tools/audio_seed_rows.json in order.
do
    local names = [=[
Battle.acb
P90.acb
Agent_buhuo.acb
GLN_GC_rainbow.usm
2022_white_valentine_BGM1.acb
2022_white_valentine_BGM2.acb
2023_springact_tower_battle.acb
AMB_tvmusic_random.acb
BGM_21Christmas_Battle.acb
BGM_21Christmas_Christmas.acb
BGM_21Christmas_DeathMetal.acb
BGM_22Swim_Battle_Fast.acb
BGM_22Swim_Battle_Slow.acb
BGM_22Swim_langrensha.acb
BGM_22Swim_Main.acb
BGM_23SF_Battle_1.acb
BGM_23SF_Battle_2.acb
BGM_23SF_Battle_3.acb
BGM_23SF_Main.acb
BGM_23SF_zonghe_1.acb
BGM_23SF_zonghe_2.acb
BGM_23SF_zonghe_3.acb
BGM_23S_Crossroads_Warrior.acb
BGM_23S_ED.acb
BGM_23S_Expedition_Story.acb
BGM_23S_War_Sacrifice.acb
BGM_23S_Winter_Night.acb
BGM_23S_Winter_Night_Bayan_Version.acb
BGM_23S_Winter_Night_Bayan_Version_2.acb
BGM_23S_Winter_Night_Highcut.acb
BGM_23S_Winter_Night_Slow.acb
BGM_23S_Winter_Night_Slow_2.acb
BGM_23S_Winter_Night_Slow_3.acb
BGM_arenabreakout_battle1.acb
BGM_arenabreakout_battle2.acb
BGM_arenabreakout_home.acb
BGM_arenabreakout_minigame.acb
BGM_AuguriesofInnocence.acb
BGM_Battle.acb
BGM_Boss.acb
BGM_Brain.acb
BGM_carmona.acb
BGM_Dailymap_Main_1.acb
BGM_Danger.acb
BGM_DescartesInTheTheatre.acb
BGM_Empty.acb
BGM_ev2408_BeeCatcher.acb
BGM_ev2408_DanceWithDeath.acb
BGM_ev2408_LoveStory.acb
BGM_ev2408_StungtotheMorrow.acb
BGM_ev2410_LaNuit.acb
BGM_ev2410_MareLunaris.acb
BGM_ev2410_RespectedGray.acb
BGM_ev2412_2064.acb
BGM_ev2412_ED.acb
BGM_ev2412_GoTime.acb
BGM_ev2412_PrinceIgor.acb
BGM_ev2412_tranquility.acb
BGM_ev2412_Yaroslavna.acb
BGM_Frontline.acb
BGM_Gacha_New.acb
BGM_Gacha_New_loop.acb
BGM_ghost_in_the_shell_battle_1.acb
BGM_ghost_in_the_shell_main_1.acb
BGM_Hume_FourAdventures.acb
BGM_Hume_ImFutue_Full.acb
BGM_Hume_ImFutue_Main.acb
BGM_Hume_LibraryAdventure.acb
BGM_Hume_TheCircularRuins.acb
BGM_Hume_TheCircularRuins_HarpSolo.acb
BGM_IceAndBlood_ED.acb
BGM_lullaby.acb
BGM_MissionSelect.acb
BGM_Pharos.acb
BGM_Room.acb
BGM_SAC2045_AI2Z64.acb
BGM_SAC2045_LastSunset.acb
BGM_SAC2045_Utopia.acb
BGM_Sad.acb
BGM_Saga_AVG_Day.acb
BGM_Saga_AVG_Dusk.acb
BGM_Saga_AVG_Live_Bad.acb
BGM_Saga_AVG_Live_Good.acb
BGM_Saga_Song_1.acb
BGM_Saga_Song_1_Short_Marker.acb
BGM_Saga_Song_2.acb
BGM_Saga_Song_3.acb
BGM_Saga_UI.acb
BGM_Scar_Battle.acb
BGM_Scar_Main.acb
BGM_Scar_Morichongfeng.acb
BGM_Scar_Shenzhizi.acb
BGM_Si.acb
BGM_Sneak.acb
BGM_TalesofTheBlackFreighter.acb
BGM_TheUniverse-TheWheelofFortune.acb
BGM_TK_face.acb
BGM_TK_loading.acb
BGM_Truth.acb
BGM_vehicle_garage_main.acb
BGM_Victory.acb
BGM_War.acb
bluestar_1_0(win).acb
bluestar_2_0(lose).acb
DJMAX_ArmoredPhantom.acb
DJMAX_AsktoWind.acb
DJMAX_BELL.acb
DJMAX_BeyondYourself.acb
DJMAX_BlackCat.acb
DJMAX_BulletWanted.acb
DJMAX_FallenAngel.acb
DJMAX_FirstKiss.acb
DJMAX_GloryDay.acb
DJMAX_IWantYou.acb
DJMAX_LadyMadeStar.acb
DJMAX_LadyMadeStar_fadeout.acb
DJMAX_Miles.acb
DJMAX_Nightmare.acb
DJMAX_OBLIVION.acb
DJMAX_OnlyForYou.acb
DJMAX_PlasticMethod.acb
DJMAX_ShadowFlower.acb
DJMAX_ShadowFlowerF.acb
DJMAX_Syriana.acb
DJMAX_TheLastScene.acb
DJMAX_TheObliterator.acb
DJMAX_Ventilator.acb
DJMAX_VirginForce.acb
DJMAX_WHY.acb
dorm.acb
event_summer_combat.acb
event_summer_Title.acb
GF_2022_Summer_AVG_1.acb
GF_2022_Summer_AVG_2.acb
GF_2022_Summer_AVG_3.acb
GF_2022_Summer_AVG_4.acb
GF_2022_Summer_Battle_1.acb
GF_2022_Summer_Battle_2.acb
GF_2022_Summer_Battle_3.acb
GF_2022_Summer_ED.acb
GF_2022_Summer_Main_1.acb
GF_20HW_Battle1_BPM102_Loop.acb
GF_20HW_Battle2_BPM133_Loop.acb
GF_20HW_Scene2.acb
GF_20HW_Scene_BPM82_loop.acb
GF_20HW_Theme_Selfloop_Freesync.acb
GF_21summer_avg_Crisis.acb
GF_21summer_avg_Demon.acb
GF_21summer_avg_Funeral.acb
GF_21summer_avg_Reunion.acb
GF_21summer_avg_SecretAgent.acb
GF_21summer_battle_3.acb
GF_21summer_battle_4.acb
GF_21summer_intro_DemonVariation.acb
GF_21summer_song.acb
GF_21winter_avg_betray.acb
GF_21winter_avg_mahaline.acb
GF_21winter_avg_nightbar.acb
GF_21winter_avg_pathfinder.acb
GF_21winter_battle_1.acb
GF_21winter_battle_2.acb
GF_21winter_battle_3.acb
GF_21winter_song.acb
GF_22W_BGM_1.acb
GF_22W_BGM_1_NM.acb
GF_22W_BGM_2.acb
GF_22W_BGM_2_NM.acb
GF_22W_BGM_3.acb
GF_22W_BGM_4.acb
GF_22W_ED.acb
GF_22W_SFX_chant.acb
GF_Achieve_loop.acb
GF_Bingocard_loop.acb
GF_BOSS_Common.acb
GF_Boss_Map.acb
GF_Cafe.acb
GF_Daily02_loop.acb
GF_Daily_01_loop.acb
GF_Day1_Mix.acb
GF_dorm_3rdlive.acb
GF_Electronic_Battle.acb
GF_Emotional_Normal_loop.acb
GF_Emotional_Without_Chorus_loop.acb
GF_EV1Boss_loop.acb
GF_EV1Stage_LoopV2.acb
GF_EV3_Boss.acb
GF_EV3_Boss_Inst.acb
GF_EV3_Intermission.acb
GF_EV3_Map1_tri.acb
GF_EV3_Map2.acb
GF_EV3_Map3.acb
GF_EV3_MapEX.acb
GF_EV4_Boss1.acb
GF_EV4_Boss2.acb
GF_EV4_intermission.acb
GF_EV4_Map1.acb
GF_EV4_Map2.acb
GF_EV4_Map3.acb
GF_EV5_BattleL1.acb
GF_EV5_BattleL2.acb
GF_EV5_BattleL3.acb
GF_EV5_Boss.acb
GF_EV5_Intermission.acb
GF_EV6_90w_pt1.acb
GF_EV6_90w_pt2.acb
GF_EV6_90w_pt3.acb
GF_EV6_ED.acb
GF_EV6_G&K_pt1.acb
GF_EV6_G&K_pt2.acb
GF_EV6_G&K_pt3.acb
GF_EV6_G&K_pt3_nonloop.acb
GF_EV6_Motor_Loop.acb
GF_EV6_SF_pt1.acb
GF_EV6_SF_pt2.acb
GF_EV6_SF_pt3.acb
GF_EV6_SF_pt3_nonloop.acb
GF_EV9_Battle1.acb
GF_EV9_Battle2.acb
GF_EV9_Battle3.acb
GF_EV9_ED.acb
GF_EV9_Intermission.acb
GF_EV9_Story.acb
GF_Factory_loop.acb
GF_Factory_loop_old.acb
GF_FlightChess_Game.acb
GF_FlightChess_Prepare.acb
GF_Jyashinchan_Battle_1.acb
GF_Jyashinchan_Battle_2.acb
GF_Jyashinchan_Story_Jinbouchou.acb
GF_Jyashinchan_Story_JSC.acb
GF_Lobby_New_loop.acb
GF_MAP10_BGM.acb
GF_MAP11_BGM.acb
GF_MAP12_BGM.acb
GF_MAP13_1_BGM.acb
GF_MAP1_BGM.acb
GF_MAP2_BGM.acb
GF_MAP3_BGM.acb
GF_MAP4_BGM.acb
GF_MAP5_BGM.acb
GF_MAP6_BGM.acb
GF_MAP7_BGM.acb
GF_MAP8_BGM_old.acb
GF_MAP9_BGM.acb
GF_MAP_EX_8_1.acb
GF_MAP_EX_8_2.acb
GF_MAP_EX_8_3.acb
GF_MAP_EX_8_4.acb
GF_MAP_EX_8_select.acb
GF_Memorial.acb
GF_Room_Bond.acb
GF_room_idol_loop.acb
GF_room_intel_loop.acb
GF_Room_Rocktheme.acb
GF_room_violin_loop.acb
GF_SF_Marriage_loop.acb
GF_Shop.acb
GF_Simulation_loop.acb
GF_Song.acb
GF_Swim_Battle.acb
GF_Swim_Marnie.acb
GF_The_Division_Ola_Strandh_Dark Zone.acb
GF_The_Division_Ola_Strandh_Ferro.acb
GF_The_Division_Ola_Strandh_Prologue.acb
GF_Title_loop.acb
GF_Warzone_Phase1.acb
GF_Warzone_Phase2.acb
GF_Winter_Hiru.acb
GF_Winter_Night.acb
GF_xDivision_Battle1.acb
GF_xDivision_Battle2.acb
GF_xDivision_Scene1.acb
GF_xDivision_Scene2.acb
GF_xDivision_Scene3.acb
GF_xGS2_07.acb
GF_xGS2_11.acb
GF_xGS2_12.acb
GF_xGS2_13.acb
GF_xGS2_15.acb
GF_xGS2_16.acb
GF_xGS2_17.acb
GF_xGS2_22.acb
GF_xGS2_25.acb
GF_xGS2_27.acb
GF_xGS2_32.acb
GF_xGS2_33.acb
GF_xGS2_36.acb
GUN_CineTense_loop.acb
GUN_combat_simulation_loop.acb
GUN_formation_loop.acb
GUN_Intermission_loop.acb
GUN_Wedding.acb
home_formation_factory.acb
m_19christmas_avg.acb
m_19christmas_battle.acb
m_19christmas_theme.acb
m_19summer_elecwar_h.acb
m_19summer_elecwar_n.acb
m_19summer_lobby.acb
m_19summer_mainenemy_h.acb
m_19summer_mainenemy_n.acb
m_19summer_song.acb
m_19summer_zombie_h.acb
m_19summer_zombie_n.acb
m_20winter_1_n.acb
m_20winter_2_n.acb
m_20winter_3_n.acb
m_20winter_end.acb
m_20winter_end1.acb
m_20winter_lobby.acb
m_avg_casual.acb
m_avg_hope.acb
m_avg_labyrinth.acb
m_avg_tension.acb
m_halloween19_cury.acb
m_halloween19_host.acb
m_halloween19_made_in_heaven.acb
m_room_operation.acb
m_sf_recap_battle.acb
m_sf_recap_intermission.acb
m_sys_explorationroom.acb
m_sys_mainframe.acb
m_va_all_systems_go.acb
m_va_a_new_frontier.acb
m_va_digital_drive.acb
m_va_drive_me_wild.acb
m_va_every_day_is_night.acb
m_va_follow_the_trail.acb
m_va_glitch_city.acb
m_va_hopes_and_dreams.acb
m_va_march_of_the_white_knights.acb
m_va_reminiscence.acb
m_va_shine_spark.acb
m_va_showtime.acb
m_va_snowfall.acb
m_va_synthestitch.acb
m_va_those_who_dwell_in_shadows.acb
m_va_through_the_storm_we_will_find_a_way.acb
m_va_troubling_news.acb
m_va_welcome_to_va11_hall_a.acb
m_va_where_do_i_go_from_here_.acb
m_va_your_love_is_a_drug.acb
m_va_your_love_is_a_drug_song.acb
m_va_youve_got_me.acb
m_wv_battle.acb
m_wv_scenario.acb
m_wv_title.acb
OP_XXS_FinalMix.acb
OP_XXS_FinalMix_Inst.acb
UI_DropkickonMyDevil_Alarm.acb
UI_DrumLoop.acb
UI_top.acb
UI5.acb
Agent_buhuo.usm
Alchemist_buhuo.usm
BossArchitect_buhuo.usm
BossArchitect_Summer_buhuo.usm
BossCerberus_buhuo.usm
BossGager_buhuo.usm
BossNarciss_buhuo.usm
Destroyer_buhuo.usm
Destroyer_Christmas_buhuo.usm
Dreamer_buhuo.usm
Dreamer_Halloween_buhuo.usm
Excutioner_buhuo.usm
Excutioner_Halloween_buhuo.usm
GagerSwimwear_buhuo.usm
GLN_GC_white.usm
Hunter_buhuo.usm
Hunter_WhiteDay_buhuo.usm
Intruder_buhuo.usm
Intruder_Halloween_buhuo.usm
Justice_buhuo.usm
M16A1_Boss_buhuo.usm
Mrsgray_buhuo.usm
Nyto_black_buhuo.usm
Nyto_mecha2_buhuo.usm
Nyto_sana_buhuo.usm
Nyto_tareus_buhuo.usm
Nyto_white_buhuo.usm
Nyto_White_Summer_buhuo.usm
Scarecrow_buhuo.usm
Scarecrow_SpringFes_buhuo.usm
Weaver_buhuo.usm
06TypeSMG.acb
06TypeSMG_0.acb
100s.acb
357.acb
4type.acb
56-1type.acb
56-1typeMod.acb
56typeR.acb
56typeRMod.acb
56typeR_0.acb
59type.acb
63type.acb
64type.acb
64typeMod.acb
79type.acb
79typeMod.acb
80type.acb
80typeMod.acb
81typeR.acb
88type.acb
88typeMod.acb
88typeMod_Live2D.acb
92type.acb
92typeMod.acb
95type.acb
95type_0.acb
97type.acb
97typeS.acb
97typeSMod.acb
98K.acb
98KMod.acb
98K_Live2D.acb
9A91.acb
A545.acb
A91.acb
AA12.acb
AA12_0.acb
AAT52.acb
ACR.acb
ADS.acb
AEK999.acb
Agent.acb
Ai.acb
AK12.acb
AK12_Live2D.acb
AK15.acb
AK15Mod.acb
AK47.acb
Ak5.acb
Ak5_0.acb
AK74M.acb
AK74U.acb
AKAlfa.acb
AKAlfa_0.acb
Alchemist.acb
Alchemist_buhuo.acb
Ameli.acb
AN94.acb
AN94Mod.acb
Angelica.acb
APC556.acb
APC9K.acb
APS.acb
APSMod.acb
AR.acb
AR15.acb
AR15Mod.acb
AR15Mod_Live2D.acb
AR18.acb
AR57.acb
AR70.acb
ARMod.acb
ART556.acb
ARX160.acb
Ash127.acb
ASVAL.acb
ASVALMod.acb
AUG.acb
AUGPARA.acb
Ballista.acb
BB_Noel.acb
BB_Noel_503.acb
Beowulf.acb
BM59.acb
BossArchitect.acb
BossArchitect_buhuo.acb
BossArchitect_Summer_buhuo.acb
BossCerberus_buhuo.acb
BossGager.acb
BossGager_buhuo.acb
BossNarciss_buhuo.acb
BoysAntiTank.acb
BrenMK.acb
BrenMKMod.acb
BrenTen.acb
BrowningHP.acb
BrowningHP_0.acb
C14.acb
C93.acb
C96.acb
C96Mod.acb
C96_0.acb
CAR.acb
Carcano1891.acb
Carcano1891_0.acb
Carcano1938.acb
Carcano1938_0.acb
CBJMS.acb
CBJMS_0.acb
CETME556.acb
ChauchatM1915.acb
Claes.acb
CM901.acb
CMR30.acb
ColtDefender.acb
ColtSCW.acb
ColtWalker.acb
Contender.acb
CR21.acb
Cx4Storm.acb
CZ100.acb
CZ2000.acb
CZ52.acb
CZ75.acb
CZ805.acb
Danuvia43M.acb
Delisle.acb
Derringer.acb
DesertEagle.acb
Destroyer.acb
Destroyer_buhuo.acb
Destroyer_Christmas_buhuo.acb
DP12.acb
DP12Mod.acb
DP12_Live2D.acb
DP28.acb
Dreamer.acb
Dreamer_buhuo.acb
Dreamer_Halloween_buhuo.acb
DSR50.acb
DTASRS.acb
EM2.acb
EM2Mod.acb
Erma.acb
EV03.acb
EVO3.acb
EVO3Mod.acb
EVO3_0.acb
Excutioner.acb
ExcutionerElite.acb
Excutioner_buhuo.acb
Excutioner_Halloween_buhuo.acb
Ezaki.acb
F1.acb
F1Mod.acb
F2000.acb
Falcon.acb
FalconMod.acb
FAMAS.acb
FAMAS_0.acb
FARA83.acb
Fedorov.acb
FG42.acb
FM24.acb
FMG9.acb
FN49.acb
FN49Mod.acb
FN57.acb
FN57_0.acb
FNFAL.acb
FNFNC.acb
FNP9.acb
FNSPR.acb
FO12.acb
FP6.acb
FX05.acb
G11.acb
G11Mod.acb
G11_0.acb
G28.acb
G3.acb
G36.acb
G36C.acb
G36CMod.acb
G36C_Live2D.acb
G36Mod.acb
G36_0.acb
G3Mod.acb
G41.acb
G43.acb
GeneralLiu.acb
GeneralLiu_Live2D.acb
GepardM1.acb
GepardM1Mod.acb
GG_elfeldt.acb
GG_Elfeldt_SF.acb
Glock17.acb
Gm6Lynx.acb
Grizzly.acb
Grizzly_0.acb
GSH18.acb
GSH18Mod.acb
Henrietta.acb
HEZISM1.acb
HK21.acb
HK23.acb
HK33.acb
HK416.acb
HK416Mod.acb
HK416Mod_Live2D.acb
HK416_0.acb
HK433.acb
HK45.acb
HK512.acb
HKCAWS.acb
HowaType89.acb
HS2000.acb
HS50.acb
HSM10.acb
Hunter.acb
HunterElite.acb
Hunter_buhuo.acb
Hunter_WhiteDay_buhuo.acb
IDW.acb
IDWMod.acb
INSAS.acb
Intruder.acb
Intruder_buhuo.acb
Intruder_Halloween_buhuo.acb
Ithaca37.acb
IWS2000.acb
Jashinchan.acb
Jatimatic.acb
Jericho.acb
JS-127.acb
JS9mm.acb
Junko.acb
Justice.acb
Justice_buhuo.acb
K11.acb
K11_0.acb
K2.acb
K3.acb
K31.acb
K5.acb
K5Mod.acb
KAC.acb
KH2002.acb
KLIN.acb
Kolibri.acb
Kord.acb
KP31.acb
KP31Mod.acb
KS23.acb
KSG.acb
KSVK.acb
KSVKMod.acb
KSVK_0.acb
L85A1.acb
LAMG.acb
Lewis.acb
Lewis_Live2D.acb
Liberator.acb
Lily.acb
LS26.acb
LTLX7000.acb
Lusa.acb
Lusa_0.acb
LWMMG.acb
LWMMGMod.acb
M1.acb
M1014.acb
M110.acb
M12.acb
M14.acb
M14Mod.acb
M16A1.acb
M1851N.acb
M1873.acb
M1873Mod.acb
M1887.acb
M1891.acb
M1891Mod.acb
M1895.acb
M1895MG.acb
M1895Mod.acb
M1897.acb
M1897Mod.acb
M1903.acb
M1911.acb
M1911Mod.acb
M1911_0.acb
M1918.acb
M1918Mod.acb
M1919A4.acb
M1919A4Mod.acb
M1928A1.acb
M1A1.acb
M200.acb
M21.acb
M240L.acb
M240L_0.acb
M249SAW.acb
M26MASS.acb
M2HB.acb
M3.acb
M327.acb
M4 SOPMOD II.acb
M4 SOPMOD IIMod.acb
m45.acb
M4A1.acb
M4A1Mod.acb
M500.acb
M500Mod.acb
M590.acb
M60.acb
M6ASW.acb
M82.acb
M82A1.acb
M82_0.acb
M870P.acb
M9.acb
M950A.acb
M950AMod.acb
M99.acb
MAB38.acb
MAB38Mod.acb
MAC10.acb
MAG7.acb
Magal.acb
MartiniHenry.acb
MAS38.acb
MAT49.acb
MDR.acb
Medusa.acb
MG15.acb
MG3.acb
MG338.acb
MG34.acb
MG36.acb
MG3Mod.acb
MG3_0.acb
MG4.acb
MG42.acb
MG4Mod.acb
MG5.acb
MicroUZI.acb
MicroUZIMod.acb
Minosu.acb
Mizukinn.acb
Mk12.acb
Mk23.acb
MK3A1.acb
Mk46.acb
Mk48.acb
MLEMK1.acb
MLEMK1Mod.acb
MLEMK1_0.acb
MondragonM1908.acb
Motoko.acb
MP40.acb
MP40_0.acb
MP41.acb
MP443.acb
MP443Mod.acb
MP446.acb
MP446Mod.acb
MP448.acb
MP5.acb
MP5Mod.acb
MP7.acb
MPK.acb
MPL.acb
MSBS.acb
MT9.acb
Narciss_buhuo.acb
NEGEV.acb
NEGEV_0.acb
Nova.acb
NPC_Ange.acb
NPC_Havel.acb
NPC_Helianthus.acb
NPC_Jason.acb
NPC_Kalina.acb
NPC_Kryuger.acb
NPC_Maid.acb
NPC_Persica.acb
NPC_Seele.acb
NS2000.acb
NTW20.acb
NTW20Mod.acb
Nyto_black_buhuo.acb
Nyto_mecha2_buhuo.acb
Nyto_tareus_buhuo.acb
Nyto_white_buhuo.acb
Nyto_White_Summer_buhuo.acb
NZ75.acb
OBR.acb
OBRMod.acb
OC44.acb
OC44_0.acb
OTs12.acb
OTs14.acb
OTs39.acb
Owen.acb
P08.acb
P10C.acb
P2000.acb
P22.acb
P226.acb
P290.acb
P30.acb
P38.acb
P50.acb
P7.acb
P99.acb
PA15.acb
PDW.acb
Pekora.acb
PK.acb
PKP.acb
PKP_0.acb
PM.acb
PM06.acb
PM1910.acb
PM9.acb
PMMod.acb
PP19.acb
PP1901.acb
PP19Mod.acb
PP19_0.acb
PP2000.acb
PP90.acb
PPD40.acb
PPK.acb
PPKMod.acb
PPQ.acb
PPS43.acb
PPsh41.acb
PPsh41Mod.acb
PSG1.acb
PSG1_0.acb
PSM.acb
PTRD.acb
Px4Storm.acb
Px4StormMod.acb
Px4Storm_0.acb
Python.acb
PzB39.acb
QBU191.acb
QBU88.acb
QBZ191.acb
QSB91.acb
R5RGP.acb
R93.acb
R93_Live2D.acb
RexZero1.acb
RFB.acb
Rhino.acb
Ribeyrolles.acb
RibeyrollesMod.acb
Rico.acb
RMB93.acb
RMB93Mod.acb
RO635.acb
RO635Mod.acb
RPD.acb
RPK16.acb
RPK203.acb
RPK203_0.acb
RT20.acb
SACR.acb
SACR_0.acb
SAF.acb
Saiga12.acb
Saiga308.acb
Saki.acb
Sakura.acb
Sana_buhuo.acb
SAR21.acb
SAT8.acb
Savage99.acb
Scarecrow.acb
Scarecrow_buhuo.acb
Scarecrow_SpringFes_buhuo.acb
SCARH.acb
SCARL.acb
scout.acb
SCR.acb
Shipka.acb
SIG510.acb
SIG556.acb
SIGMCX.acb
Six12.acb
SKS.acb
SL8.acb
SP9.acb
SPAS12.acb
SPAS15.acb
SpectreM4.acb
Spitfire.acb
SPP1.acb
SPS.acb
SR2.acb
SR3MP.acb
SSG3000.acb
SSG69.acb
StenMK2.acb
StenMK2Mod.acb
Sterling.acb
Stevens520.acb
Stevens620.acb
STG44.acb
STG44Mod.acb
stg940.acb
SUB2000.acb
SuperSASS.acb
SuperSASSMod.acb
SuperShorty.acb
SV98.acb
SV98Mod.acb
SVCh.acb
SVD.acb
SVT38.acb
T5000.acb
T5000_0.acb
T65.acb
T77.acb
T91.acb
Tabuk.acb
Tabuk_0.acb
TAC50.acb
Tae.acb
TAR21.acb
TavorTS12.acb
TCMS.acb
TEC9.acb
TFQ.acb
Thunder50.acb
Thunder50_0.acb
TKB408.acb
TMP.acb
TMP_0.acb
TPS.acb
Triela.acb
TT33.acb
Type03.acb
Type100.acb
Type100Mod.acb
Type62.acb
Type64-AR.acb
Type82S.acb
Type88.acb
UKM2000.acb
UMP40.acb
UMP45.acb
UMP45Mod.acb
UMP45_0.acb
UMP45_0Mod.acb
UMP9.acb
UMP9Mod.acb
UMP9Mod_Live2D.acb
UMP9_0.acb
UMP9_0Mod.acb
USAS12.acb
USPCompact.acb
UTS15.acb
Vector.acb
VEPR.acb
VHS.acb
VigneronM2.acb
VP1915.acb
VP70.acb
VP9.acb
VPM5.acb
VRB.acb
VSK.acb
VSK_0.acb
VZ61.acb
WA2000.acb
Weaver.acb
WeaverElite.acb
Weaver_buhuo.acb
Webley.acb
Welrod.acb
WelrodMod.acb
WKP.acb
wz29.acb
wz29_0.acb
X95.acb
X95_0.acb
xm3.acb
XM3Mod.acb
XM8.acb
XM8Mod.acb
Yurine.acb
Yuugiri.acb
Z62.acb
ZasM76.acb
ZastavaM21.acb
ZB26.acb
ZIP22.acb
6P62.acb
AVG.acb
BGM_No Why.acb
]=]
    -- 与 audio_seed_rows.json 的 fileName 同序，资源门逐项比对清单 sizeOriginal。
    local sizes = {
        45391712,1368160,1631136,10457376,3453792,3794912,2273568,10512832,2856800,3286048,2722048,2669376,2630144,2079072,2784064,3373504,3174912,2711840,3089600,2600064,
        2782176,2969056,2875712,8733824,3367232,3394016,3252224,1650688,1622016,3447616,3387168,3315488,3315488,2462176,5803968,5803968,4175360,2920768,2231648,2155264,
        1997728,4175328,4744736,2698816,2951616,52672,2909728,3855680,2733728,2930816,2857088,3052896,3192128,3683840,7062240,2936960,3821568,2806240,2968448,2426016,
        360992,1180288,3009568,3764800,3106912,4020640,3047584,3093408,2149408,2149408,7575776,6099936,2513312,2894560,2420576,2869600,3241632,3317088,3441536,3296256,
        3639392,3933248,3933248,5943072,3205536,6334528,6777152,3099936,2782176,3560416,3338016,2718816,2854304,2512640,3035776,2381248,2904768,1988832,2385120,3330016,
        2403520,2666784,2008768,1042240,3672768,3186464,6392544,3474976,3594976,2785440,3543136,6447776,4846432,3131200,3697280,423744,3815264,3682272,3607232,4180800,
        3964640,3448352,5293184,3740224,3422432,3350848,3136672,4158976,3549952,2826400,3583232,2675456,2919872,4333568,2896128,3301824,3162112,4130304,4130304,7019264,
        2833408,2740672,2819104,2921792,2928224,2806592,3403520,3315584,865120,3219424,4048160,3907040,3888480,3783520,7757280,2784832,3942272,2816224,2889408,3582880,
        3846752,3510592,7137920,3923392,3923392,3637504,3637504,3541184,3465312,9068096,731552,3295712,2611520,2664800,2950656,2441344,2967520,3413568,2825408,5572320,
        3783872,2927360,2927360,2685184,3486528,2282816,2282816,2760288,2779968,3451072,3596000,4452032,3841888,2010016,2593216,3530944,3505088,3715840,3460000,3695392,
        3707680,3750688,3437920,2422624,2557888,2590592,9021536,2319744,3161344,2058496,2266400,1635776,1872352,1329472,1767552,1767136,2650400,3881056,2732352,9105504,
        2351776,2513600,4164032,1951392,3390240,3942784,2606240,2718112,2474208,2688224,2826368,3501472,3953440,3541184,3498112,3683712,6417376,7058464,6839680,3640704,
        7087072,7305376,3612640,3504352,6937792,8561408,6181696,8997920,1972064,2835168,2029920,1593440,1699552,976352,3472224,3662016,2422048,2826464,8463776,2826752,
        3529568,6595776,9575424,3952352,1573536,2473120,1340992,2834624,3080384,4088384,3241888,3079776,3558752,2882656,4803456,3157792,3802944,2879520,2456000,4006880,
        3252576,3587424,2558304,3816576,3629728,3785216,3397152,1769248,1715456,1752224,1742016,1633536,1911872,2541920,3609536,2600608,3894848,3936160,3329312,3504352,
        3504512,5702240,4235072,3900672,3196192,3824608,3824608,7479456,7479616,2003264,2209536,2209888,2019616,2363232,2468160,1425504,1295936,2870656,2826496,2742560,
        2119968,2058848,4450272,7290016,3067168,5233504,6494112,3380896,4310304,2631968,3348736,4596736,5947616,5646560,4162304,6730784,3531552,5035008,1617792,5529856,
        3488544,2277312,9297824,3843872,3491968,2650368,1798560,8194432,8194464,420928,621792,3586112,44488608,1394496,1579904,1162688,1719104,1721632,1229344,2036704,
        1660512,1661152,1367520,1990880,1382368,1840544,2971328,10441952,1669600,1898240,1966208,1630752,1353728,3073472,1776320,1771776,2079776,2079776,1994592,1809216,
        1783488,1760032,1885536,1495360,1710336,1404352,1199808,1137984,1950528,1292864,1434432,1487712,1479008,1294368,1363520,1484640,1244096,1298144,1394016,1431456,
        1068736,1332768,1246688,1867328,1416672,1022240,1092672,1181344,1347744,1393632,1528416,1212224,1309696,2216544,2110656,201824,1310848,1709696,1495296,1409088,
        1528832,1008896,2461024,2371296,1054400,962848,1236832,1139872,155648,1877216,1699488,1198144,1315040,997536,1511872,1317792,1557184,1317728,773856,1259296,
        1531968,1297536,1653760,96864,1870432,2119680,1044640,1444256,1137024,1245728,1237184,676672,2653120,2122880,1711232,1459360,1244672,1818272,1164576,1431392,
        1780448,1393536,1911488,1165408,206048,197088,1055424,1111520,789664,1365024,1416512,952448,679872,1030016,1521920,1842208,1030656,1381024,1512256,1670336,
        1078336,1544288,2201600,1215968,1394112,1139616,1702080,1326784,1084448,1523264,1422368,1271616,1031488,1425792,1742016,60192,1308992,1936224,1643296,1154848,
        1751424,1497728,1585760,1409408,2166560,1422592,1617664,1123616,1150912,1923424,2255360,1985760,2134752,820096,1159488,1795552,2024192,1981216,90464,1319360,
        934144,1537472,1988384,1390368,1345024,1731360,1777472,2175648,1534624,1540032,1831808,1170720,670784,590880,978848,1338944,1177472,1217408,1363744,1448256,
        2585792,2766240,1123840,1273408,1650464,1974400,1346240,1984608,1303424,1228864,1590848,1555488,1046528,1705984,1348480,1450528,1482496,2043104,1492992,1484352,
        1130208,1953568,2052480,1422752,914304,1141568,1845376,1936064,100448,1222912,984384,1337376,1084576,964128,1661888,454112,1281216,1608384,452000,61824,
        1149120,1448704,1172576,835744,1670464,1533888,88224,1787520,1436224,1207296,2041856,1152416,1275552,1683360,1113344,2570080,1129888,2296096,1545984,2333088,
        1653024,2384352,1697152,638112,569344,933824,1459904,1382560,1402112,1651936,823232,1347040,2293280,1104512,1377696,1799072,2125056,1641120,1142944,1367744,
        1489792,604992,1266848,1508128,1546176,1107520,2288800,1461120,1504544,1617920,1870880,1813056,986720,2054688,1641152,1572832,1656736,932928,1195744,1310080,
        1380480,1174368,1231552,1827264,1405248,94912,1725344,1055200,2039808,1738816,1825184,1191520,1381984,1421024,1062784,1602176,3056480,1003264,1273344,1485696,
        1049408,1946048,1220032,1357280,1215168,1072128,1178624,1487232,2390528,1630848,1585280,1559424,1244288,1197536,1556192,1213440,1070400,1521216,972768,1108480,
        1213280,1187040,1983008,1262560,2242368,2493920,1250848,1813728,921280,1282976,2443680,1198240,1246144,1049088,830144,1408320,1336768,1547328,1397536,966112,
        1908512,2124960,1628960,1453216,1494848,977920,1083168,1717856,1356160,1352416,1788288,1134560,2327200,1716320,2062848,1948576,1429568,1675168,1665760,2044224,
        1163072,2370208,1235776,1843808,1496640,1461152,1724640,1299488,1660800,1006560,1305792,1409696,1375680,683712,1400736,1148608,2437312,1357664,1729024,1044544,
        1687936,878016,1644928,923520,1318688,958688,2514528,1253344,1288384,1099040,1159616,1334528,1108224,1354016,1340416,2286656,2299072,2128544,1338368,1521792,
        1311232,1042880,1892608,2971008,3262528,2789664,2808928,6371072,2890272,4628832,3515520,4266176,1078912,988832,1186752,1832960,1929472,1476544,1433952,1358912,
        1703840,1610240,2096288,1565920,1175360,1177856,1372160,1296448,2549728,998848,2417408,1707392,1561504,1429920,1978816,1583456,1343936,1681024,1278528,1019520,
        1474304,1272928,1351808,741536,1156448,1031584,990688,1278496,1405504,1674592,1347968,1197152,1379040,1280928,882720,1018336,1480352,2007680,1601152,1947712,
        1597728,1130368,1362432,1484000,1568128,1646368,1188832,1173888,1482336,1487392,1435776,1258528,1289280,1674912,1815104,2019552,2093696,1677664,1623936,410752,
        1777248,975424,1963776,1510464,1616736,41856,1469696,1640896,991552,1623584,1070624,2344832,1922816,1346496,1472256,2153504,1641536,1779936,1227456,2591936,
        1206656,1450880,1929248,1677120,1366720,2171008,778848,1438592,1372320,1724256,1938080,1426080,1984864,1117600,1161408,1614944,1765920,1582624,1284704,1496832,
        2398496,1006944,2165216,1291328,1215360,1493408,1530208,1579648,1416896,1775360,1007552,1561024,1626048,2112448,1719072,2013984,1243968,1488192,2095264,1747232,
        1457952,1347392,983232,1119968,1398880,1683392,1409792,1076608,1507616,1226784,1305344,1386144,1406176,1676608,1970752,1460032,606112,1002560,1684512,2337344,
        1692512,1751104,1292800,1033312,2050592,1395584,1304960,2022112,176480,1533376,1782368,1268736,1339328,1547136,1369824,1755040,2008480,1531424,1216416,1218272,
        1536960,1198080,1198080,1003264,1005280,424256,1232032,1232032,1474976,1710880,2314208,1047712,1736576,2168128,2033568,1569760,2343904,1977408,1953120,1832992,
        1633696,1252192,1172672,1219680,744320,667136,1115424,2325856,1436672,1436800,1849344,1412160,1478560,1861184,1277248,1557344,1977184,1225376,1142848,1707264,
        1623456,903840,1493824,1413472,1602880,2373504,
        879392,101171296,7553312
    }
    -- 旧标记仅检查文件头，不能证明长度匹配。
    local tag = 'gf_audio_stale_cleanup_v022_sized989'
    local removed, failed
    local zeros = string.rep('\0', 65536)
    local function inspect(f, expected)
        local size = assert(f:seek('end'))
        assert(f:seek('set', 0) == 0)
        local pos = 0
        while pos < size do
            local n = math.min(size - pos, pos == 0 and 4 or 65536)
            local block = assert(f:read(n))
            assert(#block == n)
            if pos == 0 and (block == '@UTF' or block == 'CRID') then
                if size ~= expected then return nil end
                return false
            end
            -- Unknown nonzero content: neither a verified audio file nor a placeholder.
            if block ~= zeros and block ~= zeros:sub(1, n) then return nil end
            pos = pos + n
        end
        local extra, err = f:read(1)
        assert(extra == nil and err == nil and f:seek('end') == size)
        return true
    end
    local function scan(path, expected)
        local f, _, errno = io.open(path, 'rb')
        if not f then return errno == 2, false end -- ENOENT is not evidence of readiness
        local ok, stale = pcall(inspect, f, expected)
        local closed = f:close()
        if not closed or not ok or stale == nil then return false end
        if stale then
            local called, deleted = pcall(os.remove, path)
            if not called or not deleted then return false end
            removed = removed + 1
        end
        return true, not stale
    end
    local function cleanup(at_compare)
        local root = CS.UnityEngine.Application.persistentDataPath
        assert(type(root) == 'string' and root:sub(1, 1) == '/')
        local marker = root .. '/' .. tag .. '.done'
        local done, _, errno = io.open(marker, 'rb')
        if done then
            -- EOF returns nil; an I/O failure returns nil, message, errno even under pcall.
            local readOK, value, readErr, readCode = pcall(function() return done:read(4) end)
            assert(done:close() and readOK and readErr == nil and readCode == nil)
            if value == 'done' then return 'cached' end
        else
            assert(errno == 2)
        end
        local dir = root .. '/Android/New/'
        assert(CS.System.IO.Directory.Exists(dir))
        local count, ready = 0, 0
        for name in names:gmatch('[^\r\n]+') do
            assert(name:match('%.acb$') or name:match('%.usm$'))
            assert(not name:find('[/\\]'))
            count = count + 1
            local ran, success, valid = pcall(scan, dir .. name .. '.bytes', sizes[count])
            if not ran or not success then failed = failed + 1 end
            if ran and success and valid then ready = ready + 1 end
        end
        assert(count == 989 and failed == 0)
        -- A missing entry or a removed placeholder may still arrive later.
        -- Only stamp once every entry is recognized at native comparison time.
        if not at_compare or ready ~= count then return 'retry' end
        -- Publish only after a successful write and close, never an empty marker.
        local tmp = marker .. '.tmp'
        local out = assert(io.open(tmp, 'w'))
        local wrote, value = pcall(function() return out:write('done') end)
        assert(out:close() and wrote and value)
        assert(os.rename(tmp, marker))
        return 'done'
    end
    local complete = false
    local function try_cleanup(at_compare)
        if complete then return end
        removed, failed = 0, 0
        local ok, result = pcall(cleanup, at_compare)
        complete = ok and (result == 'done' or result == 'cached')
        pcall(print, '[gf-audio] ' .. tag .. ' stale bytes removed=' .. removed
            .. ' pending=' .. failed .. ' status=' .. (ok and result or 'retry'))
    end
    try_cleanup()
    if not complete then
        -- Directory creation/config writes can precede cache visibility. Recheck at
        -- the native comparison itself (including the asynchronous WWW path).
        -- Keep the early cleanup opportunities; never delay or replace native checks.
        pcall(function() xlua.private_accessible(CS.ResCenter) end)
        local function hook(method, callback)
            local function wrapper(...)
                xlua.hotfix(CS.ResCenter, method, nil)
                local ret = table.pack(pcall(callback, ...))
                xlua.hotfix(CS.ResCenter, method, wrapper)
                if not ret[1] then error(ret[2], 0) end
                return table.unpack(ret, 2, ret.n)
            end
            local ok, err = pcall(xlua.hotfix, CS.ResCenter, method, wrapper)
            if not ok then pcall(print, '[gf-audio] cleanup hook ' .. method .. ' failed: ' .. tostring(err)) end
        end
        hook('InsteadConfigData', function(self, ...)
            local ret = table.pack(self:InsteadConfigData(...))
            try_cleanup()
            return table.unpack(ret, 1, ret.n)
        end)
        hook('CheckResConfigAgain', function(self, ...)
            try_cleanup()
            return self:CheckResConfigAgain(...)
        end)
        hook('CheckResData', function(self, ...)
            try_cleanup()
            return self:CheckResData(...)
        end)
        hook('CompareOldNewData', function(self, ...)
            try_cleanup(true)
            return self:CompareOldNewData(...)
        end)
    end
end
-- <<< gf audio stale cleanup end
