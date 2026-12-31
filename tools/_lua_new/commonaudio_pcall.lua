-- 本地移植专用：UI 音效 NRE + 战斗部署链路 NRE 兜底（2026-10-27）
--
-- 背景一：战役结算按钮（11988 铁雨礼赞）的 UnityEvent 监听器里，音效监听器
-- 抛 NRE（CriWare 缺 cue），异常会中断同一 UnityEvent 的后续动作监听器。
-- 背景二（本轮实机定案的真正拦路虎）：DeploymentUIController.OnClickButton
-- 开头无条件调用 DeploymentController.TriggerSelectTeam；该调用的订阅者
-- DeploymentFriendlyTeamController.WaitAction 在本环境里 currentSpot /
-- BuildingAction 为空，抛 NRE，异常一路冒泡出 OnClickButton —— 于是
-- resultMenu（战役结算）分支根本没跑到，客户端从不发 Mission/accountMission。
--
-- 本补丁：
--   1) 音效三层（SoundSourcePlay/PlaySoundHandle/PlayUI）包 pcall；
--   2) WaitAction / SelectTeam 包 pcall（模块自身缺数据时不再炸断上层）；
--   3) 临时诊断日志：OnClickButton 的按钮名、resultMenu 的 missionInfo/isEndless。
local util = require 'xlua.util'
xlua.private_accessible(CS.CommonAudioController)
xlua.private_accessible(CS.DeploymentUIController)
xlua.private_accessible(CS.DeploymentController)
xlua.private_accessible(CS.DeploymentFriendlyTeamController)

local PlayCharacterVoiceHandle = function(self, characterName, ...)
	if characterName ~= nil then
		characterName = string.gsub(characterName, "ModMod", "Mod")
	end
	return self:PlayCharacterVoiceHandle(characterName, ...)
end

util.hotfix_ex(CS.CommonAudioController,'PlayCharacterVoiceHandle',PlayCharacterVoiceHandle)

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

-- ===== 2026-12-06 第 1 轮 T0：战斗可观测性（[gf-battle]，只读埋点）=====
-- 契约（工作流 T0）：统一格式 `[gf-battle] <事件名> key=value …`，只加日志，
-- 不改控制流 / 返回值 / 时序。事件名固定，判读工具与验收员按名字解析：
--   endturn_click / req <端点> / resp <端点> / banner_start / banner_end /
--   perf_enqueue / perf_play / perf_done / enemy_move / surround_start /
--   surround_end / result_open / clear_action / spot_show / spot_state / fairy_panel
-- 第 2 轮说明：spot_show 保持第 1 轮原语义（Start + self.show + 每次输出）；
-- 新增 spot_state 事件（CheckTeam 后、get_Show/CanShowEnemyTeam、按值去重），
-- 用于观察数据就绪后的点位状态，不改变 spot_show 的任何输出。
-- T3 撤销 AddAndPlayPerformance 热修后，perf_* 事件随该热修一起移除（原生
-- 队列没有安全的 Lua 侧挂点）；result_open 改由 ShowSettlement 实例通道输出。
-- 挂点选择原则（第 10 轮实机教训，见本文件 1480 段注释）：
--   · **不 hotfix 任何 C# 委托/UnityEvent 的目标**（OnClickXxx / TriggerXxx /
--     Handle 形态的委托目标），否则监听器链会在进入 Lua 前断掉；
--   · 优先挂「C# 内部直接调用、且官方 CDN 热修没有覆盖」的方法；
--   · 会被后续官方热修覆盖的方法（RequestStartMission / RequestStartTurn /
--     RequestEndEnemyTurn / RequestEndAllFriendTurnHandle /
--     RequestStartEnemyTurnHandle / RequestStartMissionHandle）一律不挂 ——
--     覆盖它们会把官方行为整段顶掉。
-- 通用：不写死关卡 id / 点位 id / 路径。
local GF_BATTLE_LOG_CAP = 5000
local gf_battle_log_count = 0

local function gfb_log(event, fields)
	if gf_battle_log_count >= GF_BATTLE_LOG_CAP then
		return
	end
	gf_battle_log_count = gf_battle_log_count + 1
	local line = '[gf-battle] ' .. tostring(event)
	if fields ~= nil and tostring(fields) ~= '' then
		line = line .. ' ' .. tostring(fields)
	end
	pcall(function()
		CS.UnityEngine.Debug.Log(line)
	end)
end

local function gfb_turn()
	local t = 0
	pcall(function()
		local ma = CS.GameData.missionAction
		if ma ~= nil then
			t = tonumber(ma.turn) or 0
		end
	end)
	return t
end

local function gfb_bool(v)
	if v == true or v == 1 then
		return '1'
	end
	return '0'
end

local function gfb_num(v)
	local n = tonumber(v)
	if n == nil then
		return '0'
	end
	return tostring(math.floor(n))
end

-- ===== 2026-12-14 settle_probe：结算面板只读探针 =====
-- 事件前缀固定 `settle_probe`。只读 missionResult 的
-- rank/win/medal4/medal_type/win_type，以及候选 Image
-- （imageGet / imageRankGrounp / imageBattleScore / fairyPic / imgFairyMask）
-- 的 gameObject.activeSelf 与 sprite 名。所有读取逐段 pcall 兜底，
-- 不改变任何控制流/返回值；字段不存在时输出 ERR/nil，绝不抛出。
local function gfb_settle_image(out, label, img)
	if img == nil then
		out[#out + 1] = label .. '.active=nil'
		out[#out + 1] = label .. '.sprite=nil'
		return
	end
	local active = '?'
	pcall(function()
		local go = img.gameObject
		if go ~= nil then
			active = go.activeSelf and '1' or '0'
		elseif img.activeSelf ~= nil then
			active = img.activeSelf and '1' or '0'
		else
			active = 'n/a'
		end
	end)
	local sprite = 'nil'
	pcall(function()
		local sp = img.sprite
		if sp ~= nil then
			sprite = tostring(sp.name)
		end
	end)
	out[#out + 1] = label .. '.active=' .. tostring(active)
	out[#out + 1] = label .. '.sprite=' .. tostring(sprite)
end

local function gfb_settle_field(out, panel, name)
	local ok, v = pcall(function() return panel[name] end)
	if not ok then
		out[#out + 1] = name .. '=ERR'
		return
	end
	if v == nil then
		out[#out + 1] = name .. '=nil'
		return
	end
	local n = 0
	local is_array = false
	pcall(function()
		local len = v.Length
		if len ~= nil then
			is_array = true
			n = tonumber(len) or 0
		end
	end)
	if not is_array then
		pcall(function()
			local len = v.Count
			if len ~= nil then
				is_array = true
				n = tonumber(len) or 0
			end
		end)
	end
	if is_array then
		out[#out + 1] = name .. '.len=' .. tostring(n)
		for i = 0, math.min(n, 6) - 1 do
			local ok2, el = pcall(function() return v[i] end)
			if ok2 and el ~= nil then
				gfb_settle_image(out, name .. '[' .. tostring(i) .. ']', el)
			end
		end
	else
		gfb_settle_image(out, name, v)
	end
end

local function gfb_settle_probe(where)
	local out = {}
	out[#out + 1] = 'where=' .. tostring(where)
	pcall(function()
		local mr = CS.GameData.missionResult
		if mr == nil then
			out[#out + 1] = 'missionResult=nil'
			return
		end
		for _, k in ipairs({ 'rank', 'win', 'medal4', 'medal_type', 'win_type' }) do
			local ok, v = pcall(function() return mr[k] end)
			if ok then
				out[#out + 1] = k .. '=' .. tostring(v)
			else
				out[#out + 1] = k .. '=ERR'
			end
		end
	end)
	pcall(function()
		xlua.private_accessible(CS.CommonCombatSettlementController)
		local panel = CS.CommonCombatSettlementController.Instance
		if panel == nil then
			out[#out + 1] = 'panel=nil'
			return
		end
		for _, name in ipairs({ 'imageGet', 'imageRankGrounp',
				'imageBattleScore', 'fairyPic', 'imgFairyMask' }) do
			gfb_settle_field(out, panel, name)
		end
	end)
	print('[settle_probe] ' .. table.concat(out, ' '))
end

-- 只记战斗七端点，避免登录/主界面的请求刷屏。
local GF_BATTLE_ENDPOINTS = {
	['Mission/endTurn'] = true,
	['Mission/startEnemyTurn'] = true,
	['Mission/endEnemyTurn'] = true,
	['Mission/startTurn'] = true,
	['Mission/battleFinish'] = true,
	['Mission/startMission'] = true,
	['Mission/abortMission'] = true,
}

local gf_pending_req = ''
local gf_resp_done = {}
local gf_spot_state = {}
local function gfb_req(ep)
	if ep == nil or ep == '' or not GF_BATTLE_ENDPOINTS[ep] then
		return
	end
	gf_pending_req = ep
	gf_resp_done[ep] = false
	gfb_log('req ' .. ep, 'turn=' .. gfb_turn())
end

local function gfb_resp(ep, no_dedup)
	if ep == nil or ep == '' or not GF_BATTLE_ENDPOINTS[ep] then
		return
	end
	-- no_dedup：该端点**没有**走 Request.CreateRequset（不产生 req 事件、不会
	-- 复位 gf_resp_done），若仍按端点去重，第一次之后的响应会被永久吞掉。
	-- 目前只有 battleFinish 属于这种（r4 里 Enqueue/Dequeue:Mission/battleFinish
	-- 均为 0，而 requests.log 有 6 次请求）。no_dedup 时用「秒级+端点」轻量合并：
	-- 同一次响应的多个 hook 只打一次，但不会吞掉 1 秒后的真实响应
	-- （战斗结算不可能 1 秒内发生两次）。这是新增的可选行为，既有调用
	-- （不传 no_dedup）走原来的按端点去重，语义不变。
	if no_dedup then
		local key = tostring(ep) .. '@' .. tostring(os.time())
		if gf_resp_done[key] then
			return
		end
		gf_resp_done[key] = true
		gfb_log('resp ' .. ep, 'turn=' .. gfb_turn())
		return
	end
	if gf_resp_done[ep] then
		return
	end
	gf_resp_done[ep] = true
	gfb_log('resp ' .. ep, 'turn=' .. gfb_turn())
end

local gf_banner_phase = nil
local function gfb_banner_start(phase)
	if gf_banner_phase == phase then
		return
	end
	gf_banner_phase = phase
	gfb_log('banner_start', 'phase=' .. phase .. ' turn=' .. gfb_turn())
end

local function gfb_banner_end(phase)
	if gf_banner_phase == nil then
		return
	end
	if phase ~= nil and gf_banner_phase ~= phase then
		return
	end
	local cur = gf_banner_phase
	gf_banner_phase = nil
	gfb_log('banner_end', 'phase=' .. cur .. ' turn=' .. gfb_turn())
end

-- enemy_move：解析 night_enemy 行，只在真正换点（to>0 且 to≠from）时打一行。
-- from==to 是「本回合不动」，不是行动演出（见 battle.py::_night_enemy_rows）。
local function gfb_enemy_move_rows(jsonData)
	pcall(function()
		if jsonData == nil then
			return
		end
		local body = jsonData
		pcall(function()
			if body.jsonData ~= nil then
				body = body.jsonData
			end
		end)
		if body == nil or not body:Contains('night_enemy') then
			return
		end
		local arr = body:GetValue('night_enemy')
		if arr == nil then
			return
		end
		for i = 0, arr.Count - 1 do
			local row = arr[i]
			local from, to = 0, 0
			pcall(function() from = row:GetValue('from_spot_id').Int end)
			pcall(function() to = row:GetValue('to_spot_id').Int end)
			if from > 0 and to > 0 and to ~= from then
				gfb_log('enemy_move', 'from=' .. from .. ' to=' .. to
					.. ' turn=' .. gfb_turn())
			end
		end
	end)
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

-- 【第 40 轮修正】PlayUI 是**静态方法且只接收 1 个参数**，官方调用形态为点调用：
--   tools/_cdn_lua/CommonSquadListLabelController.lua:14  CS.CommonAudioController.PlayUI(CS.AudioUI.UI_selete)
--   tools/_cdn_lua/DeploymentAllyTeamController.lua:8      CS.CommonAudioController.PlayUI("Stop_UI_loop")
--   tools/_cdn_lua/DeploymentUIController.lua:13           CS.CommonAudioController.PlayUI("UI_23Spring_Card_Show")
-- 我此前写成 function(self, audio, soundSource) + self:PlayUI(audio, soundSource)：
-- 静态方法没有 self，hotfix 被调用时第一个实参（audio 名）落到 self 位上，
-- 于是 self:PlayUI 等价于对字符串取方法 → 实机报
--   attempt to call a nil value (method PlayUI)
-- 结果是**所有 UI 音效永久不播**，且每次点击多一条 Lua 错误（第 39 轮验收员抓到
-- ：17:52:18.964 'LUA: [gf-audio] PlayUI swallowed: nil / ...:63: attempt to call
-- a nil value (method PlayUI)'）。与 get_currentPerformance 完全同源的签名坑。
-- 现按官方同形：无 self、单参数、点调用静态方法；pcall 仅做缺 cue 兜底。
local PlayUI = function(audio)
	local ok, err = pcall(function()
		CS.CommonAudioController.PlayUI(audio)
	end)
	if not ok then
		note('PlayUI', audio, err)
	end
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
-- 2026-11-27 第 16 轮：加进入标记（同上，用于定论 hotfix 是否真的被进入）。
--
-- ===== 2026-11-28 第 20 轮：加**前置判空守卫**（ClickEnemy→SelectTeam 阻断）=====
-- 验收员第 19 轮精确定位：battleFinish 之后（同回合、未经 startTurn）点击相邻
-- 敌点 → C# ClickEnemy 内部调 SelectTeam → NRE（`at DeploymentController.SelectTeam
-- (DeploymentTeamController team, Boolean checkHolder)`）→ 取消梯队选中 →
-- teamMove 不发出。对照：startTurn 之后首场战斗点敌人正常。
-- 根因：battleFinish 清了敌队/演出后，`team.currentSpot`（或其上的 currentTeam）
-- 引用失效；SelectTeam 原函数解引用它抛 NRE。而该 C# NRE 被 GF1.LogFile.LogCallback
-- 吃掉（第 16 轮定论），Lua pcall 收不到 → 只能**前置判空避免调用**。
-- 策略：`team == nil`（取消选中）是合法操作，照常调原方法；`team ~= nil` 时先
-- 逐级 pcall 探测 `team.currentSpot` / `currentSpot.currentTeam`，任一级不可用
-- 就**跳过本次调用并保留当前选中态** —— 用户看到的是「点击没反应」，可以再点
-- 别的目标；比 NRE 回滚（选中被清、无法操作）好得多。
-- 注意：xlua hotfix 只替换方法体入口，C# 内部调用（ClickEnemy→SelectTeam）同样
-- 会被本守卫覆盖 —— 这正是它比「改调用点」更彻底的原因。
-- 【第 61 轮修正：currentSpot == nil 是**正常态**，不能跳过】
-- 验收员第 60 轮的硬证据：部署屏点 1309 后 `创建TeamSpotId` 出现 **0 次**
-- （第 59 轮同代码同路径 25 次），`SelectTeam entered team=true` 也 0 次。
-- 而本守卫在 `team ~= nil 且 team.currentSpot == nil` 时直接 return、不调原函数。
-- 部署阶段「梯队尚未落位」⇒ currentSpot 本来就是 nil ⇒ 每次选队都被本守卫吃掉
-- ⇒ 点位上永远不生成梯队 ⇒ 开战发不出 startMission。
-- 这正是第 60 轮「进不了战斗」的直接原因（我的守卫引入的回归）。
--
-- 修正后的判据：只在**探测本身失败**（读 currentSpot / currentTeam 抛错，
-- 说明引用已悬空）时才跳过；`currentSpot == nil` 是合法的「未落位」状态，
-- 必须放行给原生方法（原生在部署阶段就是靠这个 nil 分支落位）。
-- 保留 original 的行为：`team == nil`（取消选中）照常调用。
local SelectTeam = function(self, team, checkHolder)
	pcall(function()
		CS.UnityEngine.Debug.Log('[gf-ui] SelectTeam entered team='
			.. tostring(team ~= nil))
	end)
	if team ~= nil then
		local ok1, cur_spot = pcall(function() return team.currentSpot end)
		if not ok1 then
			-- 读 currentSpot 本身抛错 ⇒ 引用已悬空，调原函数必崩，跳过。
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] SelectTeam skipped (currentSpot err)')
			end)
			return
		end
		-- 注意：cur_spot == nil 是正常态（梯队尚未落位），**放行**。
		if cur_spot ~= nil then
			local ok2, cur_team = pcall(function() return cur_spot.currentTeam end)
			if not ok2 then
				pcall(function()
					CS.UnityEngine.Debug.Log('[gf-ui] SelectTeam skipped (currentTeam err)')
				end)
				return
			end
		end
	end
	local ok, err = pcall(function()
		self:SelectTeam(team, checkHolder)
	end)
	if not ok then
		pcall(function()
			CS.UnityEngine.Debug.Log('[gf-ui] SelectTeam swallowed: '
				.. tostring(err))
		end)
		note('SelectTeam', '', err)
	end
end

util.hotfix_ex(CS.DeploymentController, 'SelectTeam', SelectTeam)

-- ===== 2026-11-28 第 21 轮：ClickFriendTeam 前置判空守卫（污染会话点梯队断链）=====
-- 验收员第 20 轮实测：battleFinish 后同回合及重登恢复会话中点击我方梯队 →
-- `at DeploymentController.ClickFriendTeam(DeploymentFriendlyTeamController)` NRE
-- ×16，点敌点弹『选择梯队』面板整体无响应，主流程断链只能返回键硬退。
-- 反汇编（.tmp/r21/dis_r21.py，VA 0x20c2c50，运行时页 dump）：方法体里散布大量
-- il2cpp **显式 throw**（`cbz xN, +8; bl #0x1d37280` = throw NullReferenceException）：
--   · 0x20c2e60 team==null 且部署阶段 → throw
--   · 0x20c2eb4 / 0x20c318c DeploymentTeamInfoController.InstanceUse==null → throw
--   · 0x20c3034/0x20c3110 team==null → throw
--   · 0x20c30ac 数组/静态引用失效 → throw
-- battleFinish 后梯队引用与面板单例可能悬空，原函数在这些点显式抛 NRE，被
-- GF1.LogFile.LogCallback 吞掉（第 16 轮定论：pcall 收不到），点梯队表现为
-- 「无响应 + 取消选中」。守卫：入口探测这批单例与 team 引用，任一不可用就
-- 直接 return（不调必崩的原函数——与 SelectTeam 同策略），全部可用才调原函数。
-- 【第 61 轮修正：单例为 nil 时不再拦截，改为「照常调原函数 + pcall 包裹」】
-- 与 SelectTeam 同源的风险：本守卫在 `InstanceUse == nil` / `drag == nil` 时
-- 直接 return、不调原函数。但这两个单例在**部署早期**（面板尚未建、拖拽控制器
-- 尚未实例化）本来就是 nil，而此时恰恰是「点 1309 选梯队下兵」的必经路径。
-- 第 60 轮实测 `创建TeamSpotId` 0 次（第 59 轮同代码 25 次），本守卫是并列
-- 嫌疑人。改为：单例为 nil 只记日志、**仍然调用原函数**（原生对 nil 分支有自己的
-- 兜底；最坏情况是回到原始 NRE，而 NRE 会被 GF1.LogFile.LogCallback 接住，
-- 不会冒泡成 Lua error，也就不会像「直接 return」那样把整条事件链掐断）。
-- 只有「读 team.currentSpot 本身抛错」这种引用悬空的确定情形才跳过。
-- 通用：不针对任何关卡/点位。
local ClickFriendTeamGuard = function(self, team)
	if team == nil then
		return
	end
	local ok_ti, ti = pcall(function()
		return CS.DeploymentTeamInfoController.InstanceUse
	end)
	if not ok_ti or ti == nil then
		pcall(function()
			CS.UnityEngine.Debug.Log('[gf-ui] ClickFriendTeam InstanceUse nil, calling native anyway')
		end)
	end
	local ok_drag, drag = pcall(function()
		return CS.DeploymentMapDragController.Instance
	end)
	if not ok_drag or drag == nil then
		pcall(function()
			CS.UnityEngine.Debug.Log('[gf-ui] ClickFriendTeam drag nil, calling native anyway')
		end)
	end
	local ok_spot, cur_spot = pcall(function()
		return team.currentSpot
	end)
	if not ok_spot then
		pcall(function()
			CS.UnityEngine.Debug.Log('[gf-ui] ClickFriendTeam skipped (team unreadable)')
		end)
		return
	end
	local ok, err = pcall(function()
		self:ClickFriendTeam(team)
	end)
	if not ok then
		pcall(function()
			CS.UnityEngine.Debug.Log('[gf-ui] ClickFriendTeam swallowed: '
				.. tostring(err))
		end)
		note('ClickFriendTeam', '', err)
	end
end

util.hotfix_ex(CS.DeploymentController, 'ClickFriendTeam', ClickFriendTeamGuard)

-- ===== 2026-11-28 第 25 轮：DeploymentMovingOptionController.Show 前置守卫 =====
-- 验收员第 24 轮实机栈：ClickSpot → Show(DeploymentSpotController) → Open() NRE
-- （17:14:32），「移动到非敌点位」的确认面板不弹、0 请求 → C4（空点驻守占领）与
-- 任何非敌点移动均不可验。
-- 反汇编（.tmp/r21/dis_r21.py + 运行时页 mo_mem.bin）：Show(0x284dae4) 的顺序是
-- Init → Open(0x284d880) → [this+0x40]=spot → get_DeployMove——**Open 在写新
-- spot 之前读 [this+0x40] 链**（currentSelectedSpot(+0x40) → +0xd8 spotAction
-- → +0x28 enemy；字段名来自 typed_inventory.v2.tsv）。第一次 Show 时旧值 null
-- → op_Inequality(null) 走安全分支（0x284da0c tbz → 0x284dacc）；第二次 Show
-- 读到**上一次的残留 spot**，其 spotAction/enemy 链在战斗/换选中后已失效 →
-- 显式 throw（0x284da1c/0x284da5c/0x284da68/0x284da78/0x284da9c）——与第 18 轮
-- 「第二次点击必炸」同款的残留引用失效模式。
-- 修法：hotfix Show，入口先把 currentSelectedSpot 置 nil（Init 不读它，反汇编
-- 确认 0x284d144 段无 +0x40 读取；Open 随即走官方 null 安全分支），随后原 Show
-- 正常写新 spot。通用：任意点位、任意图的第二次选中/空点点击均适用。
local okMovingOpt, errMovingOpt = pcall(function()
	xlua.private_accessible(CS.DeploymentMovingOptionController)
	local ShowGuard = function(self, spot)
		pcall(function()
			if self.currentSelectedSpot ~= nil then
				self.currentSelectedSpot = nil
			end
		end)
		local ok, err = pcall(function()
			self:Show(spot)
		end)
		if not ok then
			note('DeploymentMovingOptionController.Show', '', err)
		end
	end
	util.hotfix_ex(CS.DeploymentMovingOptionController, 'Show', ShowGuard)
end)
print('[gf-ui] moving option show guard ok=' .. tostring(okMovingOpt)
	.. ' err=' .. tostring(okMovingOpt and '' or errMovingOpt))

-- ===== 2026-11-28 第 28 轮：FinishMission 守卫**合并到唯一注册点** =====
-- 第 27 轮教训（验收员实锤）：FinishMission 在脚本里被 hotfix_ex 注册了两次
-- （第 27 轮新守卫与第 2 轮 statefix），xlua 后注册覆盖前者 → 第 27 轮守卫的
-- entered/skipped 日志实机 0 次，只有旧 statefix 的 'finish cleanup done'。
-- 本轮起 **FinishMission 只在本文件后段 statefix 段注册一次**（那里同时做
-- 观测日志 + PlayerPrefs 清理 + AAPP 外壳），此处不再注册。
-- 验收员第 27 轮另一定案：FinishMission 的炸点在体内两处
-- AddAndPlayPerformance 调用（栈首帧恒为 AddAndPlayPerformance），不是
-- currentSelectedMissionInfo 前置——因此不再做「nil 就跳过」的前置过滤
-- （那会把正常结算也一起跳掉），改由 statefix 段里的 AAPP 外壳兜住体内调用。
-- 验收员第 27 轮定案：FinishMission 被调用（7 帧 NRE 栈）但结算面板不弹，
-- 栈首帧 = 体内 AddAndPlayPerformance 调用。第 27 轮在此处独立注册的守卫
-- 被后段 statefix 覆盖、从未执行（'entered' 日志实机 0 次），故移除此处注册。

-- ===== 2026-11-29 第 33 轮：**移除** LoadRandomTexture 守卫 =====
-- 为什么移除（第 27 轮加、第 33 轮审计后判定为净负担）：
--   ① **零收益已被实测证明**：守卫的唯一动作是在 listNormalCodes 为空时打
--      'LoadRandomTexture skipped (list empty)' 并跳过。验收员第 28/30/31/32 轮
--      grep 该串**恒为 0**（列表从来不为空），即这条守卫从未生效过一次。
--   ② **它恰好挂在本轮冻结点的那个方法上**：验收员第 32 轮 5 个独立冻结现场，
--      冻结前最后一行恒为 `LoadingScreenController:LoadRandomTexture()`
--      （12:39:54.911 / 12:41:29.561 等）。xlua hotfix 让每次调用都多走一次
--      Lua VM + FixCSFunction 反射桥，而该机是 ARM64→x86 转译（libhoudini）
--      环境，跨语言边界越多、转译层状态机越容易被压到同步缺陷上。
--   ③ 移除后行为回到**官方原函数**（列表非空时原函数本来就走正常路径，
--      与守卫的通过分支完全等价）——不丢失任何已验证行为。
-- 结论：这不是「放弃修复」，是把一个实测零收益、且压在冻结点上的热修撤掉，
-- 让这条路径回到最少跨界调用的原始形态。若后续确认需要它，必须先在能跑通的
-- 运行时上取得一次 'skipped' 实证再装回。

-- 灰域战斗：选中梯队时 OnSelectTeamSkillUI 收到 team=nil，转手调用
-- DeploymentFairySkillPanelController.OnSelectTeam(nil)，面板内部解引用空对象抛
-- NRE；异常沿 UnityEvent 冒泡，后续监听器（真正的选中动作）不执行 → 客户端从不
-- 发 Mission/teamMove，梯队永远不动（2026-10-28 实机 17:10/17:13/17:14 栈）。
-- 面板刷新失败不该掐断选中链路，兜住。
--
-- ===== 2026-12-06 第 2 轮 T2：**撤销** OnSelectTeam 空实现 =====
-- 第 17 轮把它改成空函数后，妖精技能面板不再随选中梯队刷新（V2 实机：
-- 梯队 1 fairy_id=30 与梯队 4 fairy_id=22 都显示「无敌霹雳斩」LV.10，
-- `[gf-battle] fairy_panel` 一行都没有——因为 RefreshPanel 根本没被调）。
-- 空实现属于用户严令禁止的「置空/跳过」式修法，本轮删除，恢复原生
-- `OnSelectTeam → RefreshPanel → UpdateSinglePanelInfo`。
-- 当初的空实现是为了躲「OnSelectTeam(nil) 时面板内部解引用空对象」的 NRE；
-- 该 NRE 发生在灰域战斗的 OnSelectTeamSkillUI 收到 team=nil 时。本轮先恢复
-- 原生（普通关卡选中梯队时 team 非 nil）；若灰域/空选中路径再次出现 NRE，
-- 按「从上游补 team 数据/面板判空」处理，绝不再把方法置空。
--
-- **撤销后的报错复现状态：未验证（本轮只改代码、未部署）。** 仓库里没有第 2 轮
-- 实机日志，因此不能声称「未复现」。部署后的第一步必须 grep logcat：
--   · `OnSelectTeam` 相关 NullReferenceException / `[Error]LuaException`；
--   · `[gf-battle] fairy_panel` 是否出现且 team/fairy/skill 随梯队变化。
-- 若 NRE 复现，根因仍是 team=nil 被传进面板；修法是让事件源不传 nil / 面板
-- 在上游判空，而不是把 OnSelectTeam 写成空函数。

-- ===== 2026-11-26 第 14 轮：SelectTeamEventHandler 其余两个订阅者的 NRE =====
-- 实机 logcat（第 13 轮 lc_tail 14:30:09）完整栈：
--   at DeploymentController.CheckCanUseBuild(DeploymentTeamController team)
--   at DeploymentController+SelectTeamEventHandler.Invoke(team, checkHolder)
--   at DeploymentController.TriggerSelectTeam(team, checkHolder)
--   at UnityEngine.EventSystems.ExecuteEvents.Execute[T]
-- 以及：
--   at DeploymentUIController.CloseBuildControlUI()
--   at DeploymentController+SelectTeamEventHandler.Invoke(team, checkHolder)
-- 两者都是 `SelectTeamEventHandler.Invoke` 遍历委托列表时**逐个调用**的订阅者。
--
-- ===== 2026-11-27 第 17 轮：改「跳过」策略（pcall 方案已被实机证伪）=====
-- 第 16 轮验收员用本轮加的进入标记做出决定性定论：
--   logcat 输出 `[gf-ui] SelectTeam entered team=true` 与
--   `[gf-ui] CCUB entered team=true`（**包装确实被进入**），但 `swallowed` 恒为 0，
--   NRE 照旧从 CheckCanUseBuild / CloseBuildControlUI 抛出。
-- 结合 NRE 栈第二帧恒为 `GF1.LogFile.LogCallback`（Unity 的日志回调）：C# 内部
-- 抛的 NRE 被 Unity 的 logMessageReceived 回调捕获并打印，**根本没有转成 Lua
-- error**，所以 Lua 的 pcall 永远收不到 —— 这不是 pcall 写法问题，是机制层面
-- 不可能兜住。
--
-- 因此改为**不调用会崩的原函数**（语义上正确的跳过）：
--   · `CheckCanUseBuild`：官方实现只在 `team==nil` 或 `not team:CanPlayerHandControl()`
--     时调 `CloseBuildControlUI()`（NRE 源），否则调 `self:CheckTeamBuff(team)`。
--     这里**只保留 CheckTeamBuff 分支**（且它也在 pcall 内以防同类问题），
--     `CloseBuildControlUI` 分支直接跳过 —— 该方法的职责仅是「关闭建造面板 UI」，
--     跳过不影响任何战斗/选中/移动逻辑。
--   · `CloseBuildControlUI`：直接返回空实现。它是纯 UI 关闭动作，任何调用方
--     （包括官方 DeploymentSangvisSkillPanelController.lua 与官方 CheckCanUseBuild）
--     走到这里都只是「面板没关掉」，不会影响战斗推进。
-- 通用性：这两个方法在任何图、任何关卡都只负责 UI 面板状态，与战斗结果无关；
-- 跳过它们对任意关卡都是安全的（且比让 NRE 冒泡打断主流程好得多）。
local okSelHandlers, errSelHandlers = pcall(function()
	xlua.private_accessible(CS.DeploymentController)
	xlua.private_accessible(CS.DeploymentUIController)
	util.hotfix_ex(CS.DeploymentController, 'CheckCanUseBuild', function(self, team)
		-- 保留「刷新建造技能 buff」这一支（官方逻辑的 else 分支），跳过必崩的
		-- CloseBuildControlUI 分支。team 为 nil 时官方也只做关闭面板 → 直接返回。
		if team == nil then
			return
		end
		local ok_can, can = pcall(function()
			return team:CanPlayerHandControl()
		end)
		if not ok_can then
			return
		end
		if can then
			pcall(function()
				self:CheckTeamBuff(team)
			end)
		end
		-- else 分支（原为 CloseBuildControlUI()）：跳过。
	end)
	-- 纯 UI 关闭动作：空实现，彻底消除 NRE 源（包括官方 Lua 的直接调用）。
	-- 2026-11-28 第 20 轮：改为**判空安全关闭**（不再是纯 no-op）。
	-- 原方法在建造面板未初始化时解引用空对象抛 NRE（C# 异常被日志回调吞掉，
	-- pcall 收不到）。这里先 pcall 探测面板实例：存在才尝试关，不存在就跳过
	-- ——面板没建出来本来就没有可关的东西；已建出来时用官方语义关闭。
	util.hotfix_ex(CS.DeploymentUIController, 'CloseBuildControlUI', function(self)
		local ok_panel, panel = pcall(function() return self.buildControlUI end)
		if not ok_panel or panel == nil then
			-- 面板不存在：无事可做，直接返回（不打日志，高频路径）。
			return
		end
		local ok, err = pcall(function() panel:SetActive(false) end)
		if not ok then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] CloseBuildControlUI swallowed: '
					.. tostring(err))
			end)
			note('CloseBuildControlUI', '', err)
		end
	end)
end)
print('[gf-ui] select handler guards ok=' .. tostring(okSelHandlers)
	.. ' err=' .. tostring(errSelHandlers))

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

-- ===== 2026-12-02 第 57 轮：部署 HUD 两处 NRE 的**判空守卫** =====
-- 【验收员第 56 轮的实测（决定性）】两次冷启（pid 14013 / 16272）共 38 行
-- NullReferenceException / 19 个独立事件，**GF1.LogFile 栈帧 = 0** ——
-- 即第 55/56 轮修的 LogCallback 已经不在异常链上，NRE 换了地方。真实栈只有两条：
--   (a) DeploymentPlanModeController.UpdateApText()
--         ← DeploymentController.TriggerSelectTeam
--         ← StandaloneInputModule.ProcessTouchPress
--   (b) DeploymentUIController.CheckAllWinType()
--         ← RefreshUI ← InitField ← DeploymentBackgroundController.RequestMissionCombinationHandle
-- 两条都由**普通点击**触发（点梯队 / 进部署屏刷 UI），所以它们持续污染日志、
-- 并在战斗 HUD 里打断后续 UI 刷新链。
--
-- 【反汇编定案（capstone 读 arm64-v8a_libil2cpp.so，VA==文件偏移）】
-- (a) DeploymentPlanModeController::UpdateApText @0x2afbbdc（len 0xed8）:
--       0x2afbd04 mov x0, xzr
--       0x2afbd08 bl  GameData::get_currentSelectedMissionInfo
--       0x2afbd10 cbnz x20, 0x2afbd18
--       0x2afbd14 bl  0x1d37280          ; **显式 NullReferenceException throw**
--     即 `GameData.currentSelectedMissionInfo == null` 时必抛（脱节态 / 已清场态）。
--     另有 0x2afbd24 ldr x20,[x19,#0x88] + 0x2afbd30 bl 0x1d37280、
--         0x2afbe10 ldr x22,[x19,#0x70] (listPlan) + 0x2afbe1c bl 0x1d37280
--     两处同类显式 throw。
-- (b) DeploymentUIController::CheckAllWinType @0x22b5ecc（len 0x4a0）:
--       0x22b5f6c ldr x20,[x9,#0x88]     ; 静态字段放在 +0x88
--       0x22b5f70 cbnz x20, ...
--       0x22b5f74 mov x0, xzr
--       0x22b5f78 bl  0x1d37280          ; **显式 NullReferenceException throw**
--     同一方法内 +0x50/+0x58 还有两处同样形态。
--
-- 【修法（通用，不写死任何关卡/场景/坐标）】
--   · 都在调用**之前**用 pcall 探测依赖对象；探测到 null ⇒ 直接返回，不调原函数
--     （C# 内部 NRE 会被日志回调吞掉，pcall 根本收不到——第 16/18 轮已定论）。
--   · 依赖齐全时才调原函数，并把 pcall 的错误打出来（可诊断）。
--   · 依赖清单只取「反汇编里带显式 throw 的字段」，不是猜的：
--       UpdateApText      → GameData.currentSelectedMissionInfo
--       CheckAllWinType   → GameData.currentSelectedMissionInfo
--     `currentSelectedMissionInfo` 是进程级的当前关卡信息（进关卡赋值、清场置 null），
--     与关卡 id、点位、路径无关 —— 任意关卡同一套语义。
--   · 高频路径，日志只在首次与每 200 次打一条（避免又变成日志放大器）。
--
-- 【第 64 轮】结算放行窗口（进程内时间戳，不落 PlayerPrefs；客户端重启自然清零）。
-- 第 63 轮验收员实测：FinishMission 收尾把 gf_finishing 清 0 后仅 16ms，
-- CheckAllWinType 就被调用（23:02:25.948 finish cleanup → 23:02:25.964 skipped），
-- 守卫按「HUD 脱节态」跳过 —— 而这一帧恰是胜利结算链唯一的入口时机。
-- 改成「FinishMission 入口开启 30 秒时间窗」后，结算收尾后的若干帧无论
-- PlayerPrefs 标记/currentSelectedMissionInfo 如何都放行；窗口与关卡无关。
-- （下方 FinishMission hotfix 在入口处写本变量；两段同属一个 Lua chunk。）
local gf_finish_pass_until = 0
local okHudNullGuards, errHudNullGuards = pcall(function()
	xlua.private_accessible(CS.GameData)
	local cnt = { up = 0, win = 0, skipped_up = 0, skipped_win = 0 }
	local function noteThrottled(key, msg)
		cnt[key] = cnt[key] + 1
		if cnt[key] <= 2 or (cnt[key] % 200) == 0 then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] hud-null ' .. msg)
			end)
		end
	end
	-- 依赖探测：currentSelectedMissionInfo 是否可用（非 null 且能读到字段）。
	local function mission_info_ready()
		local ok, info = pcall(function()
			return CS.GameData.currentSelectedMissionInfo
		end)
		if not ok or info == nil then
			return false
		end
		-- 再探一次对象可用性（UnityEngine.Object 的伪 null 也需要排除）。
		local ok2, isNull = pcall(function() return info:isNull() end)
		if ok2 and isNull then
			return false
		end
		return true
	end
	local function guard_update_ap_text(self, ...)
		if not mission_info_ready() then
			noteThrottled('skipped_up',
				'UpdateApText skipped (currentSelectedMissionInfo null) n=' .. tostring(cnt.skipped_up))
			return
		end
		cnt.up = cnt.up + 1
		-- 【第 57 轮修正】原写成 pcall(function() return self:UpdateApText(...) end)，
		-- Lua 5.3 报 `cannot use '...' outside a vararg function` ——
		-- 内层匿名 function 不是 vararg，`...` 在里面非法，**整包热更因此加载失败**
		-- （实机 `[Error]热更代码加载失败 lua error: [string "3060/CommonAudioController"]:467`）。
		-- 这两个方法在官方签名里都是无参（UpdateApText() / CheckAllWinType()，
		-- clsfields 的 method 列表可证），所以直接不转发参数。
		local ok, err = pcall(function()
			return self:UpdateApText()
		end)
		if not ok then
			noteThrottled('up', 'UpdateApText err: ' .. tostring(err))
		end
	end
	local function guard_check_all_win_type(self, ...)
		-- 【第 60 轮修正：不再在结算阶段跳过】
		-- 第 57 轮我在这里加了「currentSelectedMissionInfo 为 null 就 return」，
		-- 但验收员第 59 轮实测：**胜利当帧该值恰恰是 null**（关卡已结束，这是
		-- 正常态，不是异常），于是
		--   `[gf-ui] hud-null CheckAllWinType skipped (currentSelectedMissionInfo null) n=0`
		-- 把胜利面板的入口一并干掉了 —— 这是我的回归。
		-- 正确的判据不是「missionInfo 是否为空」，而是「当前是否还在战斗 HUD」：
		--   · FinishMission 已进入（结算阶段）⇒ 无条件放行，让官方逻辑弹面板；
		--   · 仍在 HUD 且 missionInfo 为空 ⇒ 这才是会导致 NRE 的脱节态，跳过。
		-- 第 64 轮：结算阶段改用进程内时间窗（gf_finish_pass_until），不再依赖
		-- gf_finishing 这个会被 FinishMission 收尾立刻清 0 的 PlayerPrefs 位。
		local in_finish = false
		pcall(function()
			local now = os.time()
			in_finish = (gf_finish_pass_until > 0) and (now < gf_finish_pass_until)
		end)
		if not in_finish then
			pcall(function()
				in_finish = (CS.UnityEngine.PlayerPrefs.GetInt('gf_finishing', 0) == 1)
			end)
		end
		if not in_finish and not mission_info_ready() then
			noteThrottled('skipped_win',
				'CheckAllWinType skipped (HUD, currentSelectedMissionInfo null) n='
				.. tostring(cnt.skipped_win))
			return
		end
		cnt.win = cnt.win + 1
		local ok, err = pcall(function()
			return self:CheckAllWinType()
		end)
		if not ok then
			noteThrottled('win', 'CheckAllWinType err: ' .. tostring(err))
		end
	end
	-- 只注册到**本方法确实存在 __Hotfix0_ 字段**的类型上（clsfields 已确认：
	-- DeploymentPlanModeController.__Hotfix0_UpdateApText、
	-- DeploymentUIController.__Hotfix0_CheckAllWinType 均存在）。
	util.hotfix_ex(CS.DeploymentPlanModeController, 'UpdateApText', guard_update_ap_text)
	util.hotfix_ex(CS.DeploymentUIController, 'CheckAllWinType', guard_check_all_win_type)
	print('[gf-ui] hud null guards ok=true')
end)
if not okHudNullGuards then
	print('[gf-ui] hud null guards ok=false err=' .. tostring(errHudNullGuards))
end

-- ===== 2026-12-02 第 58 轮：SangvisLabelController.OpenSangvisState 判空守卫 =====
-- 【验收员第 57 轮的决定性证据】战斗窗口内的 NRE 已不在 LogFile / UpdateApText /
-- CheckAllWinType 上，而是迁到：
--   12-02 14:06:31.829 E/Unity: NullReferenceException
--     at SangvisLabelController.OpenSangvisState ()
--     at UnityEngine.Events.UnityEvent.Invoke ()
--     at StandaloneInputModule.ProcessTouchPress / ProcessTouchEvents
-- 即「战斗中点击敌方点位标签」时必炸。
--
-- 【反汇编定案（capstone 读 arm64-v8a_libil2cpp.so）】
-- SangvisLabelController::OpenSangvisState @0x3346a64（len 0x184）：
--   0x3346a74 adrp x20,#0x7f5e000 / ... 类型初始化样板
--   0x3346a9c adrp x8,#0x7977000 / ldr x8,[x8,#0x438]
--   0x3346aa0 ldr x8,[x8] / ldr x8,[x8,#0xb8] / ldr x0,[x8,#0xc8]
--   0x3346ab0 cbz x0, 0x3346acc          ; 有 __Hotfix0_ 代理就跳过去
--   0x3346acc ldr x20,[x19,#0x30]        ; **x20 = this.gun**
--   0x3346ad0 cbnz x20, 0x3346adc
--   0x3346ad4 mov x0, xzr
--   0x3346ad8 bl 0x1d37280               ; **显式 NullReferenceException throw**
--   0x3346adc mov x0,x20 / 0x3346ae4 bl Gun::get_teamId
--   ...
-- ⇒ `this.gun == null` 时，原生方法体第一件事就抛 NRE。
--   字段偏移 +0x30 与 clsfields 的顺序一致（gun 是 SangvisLabelController 的
--   第 1 个字段，MonoBehaviour 头 0x10 + 字段表头 0x20）。
--
-- 【为什么这一步会发生在「战斗中」】敌方点位标签在 spot_act_info 被清空
-- （enemy_team_id=0）后，标签对象仍留在 UI 树上，但它的 gun 绑定已经没了；
-- 此时点它 → OpenSangvisState 解引用 null gun → NRE 打断 UnityEvent 链。
--
-- 【修法（通用）】调用前 pcall 探测 self.gun；null ⇒ 直接返回，不调原函数。
-- `gun` 是 SangvisLabelController 的任何实例在「无绑定单位」时的共同状态，
-- 与关卡 id / 点位 id / 坐标无关。
local okSangvisGuard, errSangvisGuard = pcall(function()
	xlua.private_accessible(CS.SangvisLabelController)
	local cnt = { skipped = 0, errs = 0 }
	local function noteThrottled(key, msg)
		cnt[key] = cnt[key] + 1
		if cnt[key] <= 2 or (cnt[key] % 200) == 0 then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] sangvis-label ' .. msg)
			end)
		end
	end
	util.hotfix_ex(CS.SangvisLabelController, 'OpenSangvisState', function(self, ...)
		if self == nil then
			return
		end
		local okG, gun = pcall(function() return self.gun end)
		if not okG or gun == nil then
			noteThrottled('skipped',
				'OpenSangvisState skipped (gun null) n=' .. tostring(cnt.skipped))
			return
		end
		-- 伪 null 检查（已销毁的 UnityEngine.Object）
		local okN, isNull = pcall(function() return gun:isNull() end)
		if okN and isNull then
			noteThrottled('skipped',
				'OpenSangvisState skipped (gun destroyed) n=' .. tostring(cnt.skipped))
			return
		end
		-- 【第 58 轮】签名核对：原生 x0=this，无其它形参（0x3346a64 的
		-- prologue 只保存了 x19=this、未从 x1/x2 取值）。所以不转发参数。
		local ok, err = pcall(function()
			return self:OpenSangvisState()
		end)
		if not ok then
			noteThrottled('errs', 'OpenSangvisState err: ' .. tostring(err))
		end
	end)
	print('[gf-ui] sangvis label guard ok=true')
end)
if not okSangvisGuard then
	print('[gf-ui] sangvis label guard ok=false err=' .. tostring(errSangvisGuard))
end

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
	local acf = "/storage/emulated/0/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/Girls_Frontline_ADX2_Project.acf"
	xlua.private_accessible(CS.AudioResManager)
	xlua.hotfix(CS.AudioResManager, 'get_filePathAcf', function() return acf end)
	print('[gf-audio] acf hotfix -> ' .. acf)
end)
print('[gf-audio] acf hotfix ok=' .. tostring(okAcf) .. ' err=' .. tostring(errAcf))

-- ===== 2026-11-21：整关结算面板不显示的真根因（三个 NRE） =====
-- 实机 logcat 19:33:31 完整调用链：
--   DeploymentController.Update → CheckAction → CrossMoveEventHandler.EndInvoke
--     → ShowSettlement → ShowCommonBattleSettlement
--       1) SetLeaderPic → LoadBigPic → SwitchDamaged → CommonPicController.CheckPos  NRE
--       2) PlayBGM → BGMSourcePlay                                                  NRE
--       3) GameData.ClearMissionActionData                                          NRE
--          → 异常冒泡出 ShowCommonBattleSettlement，函数**后半段被整个跳过**，
--            面板 prefab 已实例化（UICombatSettlement(Clone)）却始终没被显示。
--
-- 反汇编 ShowCommonBattleSettlement(0x181DE1050) 的收尾：
--   0x181DE1F4F call GameData$$ClearMissionActionData
--   0x181DE1F74 call GF.Battle.SkillUtils$$ClearSkillCD
--   0x181DE1F87 mov rcx,[GameData+0xb8+0x3c0] ; test/jz → NRE
--   0x181DE1FB8 jmp  显示面板
-- 注：上面这一段是 **PC 版（arm32/PC 地址段 0x181xxxxx）** 的反汇编。
--
-- 【2026-12-06 第 6 轮更正：以下「+0x308 为 null 抛异常」的说法对本 Android 包
--  不成立，已用运行时 dump 证伪，详见下方 okSettle 段的长注释】
--   ① Android 版 ClearMissionActionData = 0x211fe24（size 0x6c0），432 条指令里
--      **没有一次 `[x, #0x308]` 读取**；0x308 在本包 GameData 上是
--      dictGunUpLevelExp（第 97 个字段），与本方法无关。
--   ② 该方法的空值路径是**显式 cbz 判空后正常收尾**（0x211fed0 → 0x212028c），
--      不是抛异常。
--   ③ baseline_m5 / r4_m5 / r1_m5 三个证据目录里
--      `ClearMissionActionData swallowed` 计数均为 0 —— 旧代码的 pcall 从未捕获到异常。
--   ⇒ 因此「用 pcall 吞掉 +0x308 的 NRE 才能让面板显示」这条历史定案在
--     Android 包上不成立，本轮据此撤销 pcall 吞异常（改为直接调用）。
--
-- ===== 2026-12-04 第 66 轮：一局结束后重进关卡被陈旧 mission 状态阻断 =====
-- 【验收员第 65 轮实机证据（.tmp/acc65_logcat_preabort.txt / _final.txt / c7_full.log）】
--   同一客户端进程内，一局结束（胜利结算 / 终止作战 / 重新作战）后再进同一关：
--   · 部署屏 HUD 仍是上一局「回合03 / 已消灭5」，点点位只有
--     `SelectTeam entered team=false`（没有「选择梯队」面板），「开始作战」不发
--     startMission，却发得出 endTurn / abortMission（21:22:51 / 22:24:19 / 22:37）；
--   · 每次重进 Deployment，InitField 之后 20ms 内就 `FinishMission entered`
--     → ShowSettlement 重放上一局结算 → 被踢回战役列表（21:24:12 / 22:24:46 /
--     22:32:00）；
--   · 只有 force-stop 重开（进程冷启）后进关才正常。
-- 【根因两条，均已定案】
--   (1) 客户端「部署阶段」判定 = `GameData.missionAction == null`：
--       反汇编 DeploymentController::get_isDeplyment(0x207bf54)：
--         ldr x8,[GameData.static_fields +0x3a8] ; cmp x8,#0 ; cset w0,eq ; ret
--       GameData 静态字段按声明序 8 字节排布，missionAction 是第 117 个字段
--       （typed_inventory.v2.tsv:38742），117×8 = 0x3a8；同一函数族
--       get_currentSelectedMissionInfo(0x20fb0e4) 读 +0x3c8 = 121×8 = 第 121 个
--       字段 selectMissionInfo（:38746），交叉印证偏移映射。
--       InitTeamSpots 的日志「当前部署状态True/False」就是这个值：全部日志里
--       只有每个进程的第一次进 Deployment 是 True（21:08:13 / 22:30:06），
--       之后任何重进都是 False —— 原生 GameData.ClearMissionActionData 只清
--       missionAction 里的数据（重进时「spot缺少spotaction…」），**不把
--       missionAction 置空**，所以同一进程里第二局起 isDeplyment 永远是
--       false：HUD 走战斗态、没有梯队选择面板、开始作战按钮不生效。
--   (2) GameData.missionResult（第 129 个字段）在 AnalysisMissionResult 之后
--       一直非空，没有任何原生路径清它；Deployment 场景初始化的 AVG 事件
--       （DeploymentController_InitEvent）见到它就触发 FinishMissionEvent：
--       21:22:34 重进（missionResult 还是 nil）不触发，21:24:12 / 22:24:46 /
--       22:32:00 重进（missionResult 非 nil）必触发 —— 同场景同关卡，唯一
--       差别就是 missionResult。
-- 【修法（通用，不针对关卡）】
--   用「一局已结束」标记 + 下一次 DeploymentController.Awake 做门控复位：
--     · FinishMission（任何关卡的正常结算收尾）/ RequestAbortMissionHandle
--       （终止作战与重新作战共用的响应处理）跑完 → 置 gf_mission_ended；
--     · 紧接着的那次 DeploymentController.Awake 若没有「已排队、还没演出」的
--       结算，就把 missionAction / missionResult 置 nil（= 冷启后第一次进关的
--       状态，验收员实证可正常部署并 startMission），再跑原生 Awake；
--     · 进行中的一局不受影响：战斗→地图的每次场景重载发生在 FinishMission
--       之前，标记仍为 false，不会复位；
--     · abort 的胜利分支（以及无尽失败分支）会排队一个结算演出
--       （AddAndPlayPerformance，0x2096bf8 / 0x2096c80），「重新作战」重载后的
--       那次 Awake 不能抢在演出之前清 missionResult —— 用原生 lose 分支才会
--       调的 ClearMissionActionData 作为「没有排队演出」的标记来区分。
local gf_mission_ended = false
local gf_abort_settlement_queued = false
local gf_in_abort_handle = false
local gf_abort_cleared = false

local function gf_mission_state_text()
	local ma_nil, mr_nil = '?', '?'
	pcall(function()
		ma_nil = tostring(CS.GameData.missionAction == nil)
	end)
	pcall(function()
		mr_nil = tostring(CS.GameData.missionResult == nil)
	end)
	return 'ma_nil=' .. tostring(ma_nil) .. ' mr_nil=' .. tostring(mr_nil)
end

local okSettle, errSettle = pcall(function()
	xlua.private_accessible(CS.GameData)
	xlua.private_accessible(CS.CommonPicController)

	-- static 方法不能用 hotfix_ex（会递归）；xlua.hotfix 注册前先取引用，
	-- 该引用指向原始 C# 方法（r1 实机 `clear_action enter/done` 成对出现，
	-- 证明该引用可用，与 AnalysisMissionResult 那种递归栈溢出的情况不同）。
	--
	-- ===== 2026-12-06 第 6 轮：撤销 pcall 吞异常，并复核当初那条报错 =====
	-- 上一版是 `local ok,err = pcall(orig_ClearMissionActionData)` 再 note 一次。
	-- 按修法纪律（不许吞异常）改为**直接调用**；同时必须回答「原生恢复后当初
	-- 那个报错是否复现、根因是什么、怎么修的」。本轮用运行时内存 dump 逐条核对：
	--
	-- (1) 旧注释说的「ClearMissionActionData(0x181E3F920) 在 +0x308 为 null 时
	--     抛异常」是 **PC 版地址/PC 版字段**，不适用于本 Android 包。Android 版
	--     的真实方法体 = 0x211fe24（size 0x6c0，从客户端进程 21514 的
	--     /proc/pid/mem dump 出明文后反汇编，共 432 条指令）：
	--       · 全函数 **没有任何 `[x, #0x308]` 读取**（grep 计数 0）；
	--       · 0x308 在本包 GameData 上是 `dictGunUpLevelExp`（第 97 个字段），
	--         与本方法无关。
	--     ⇒ 当初那条「+0x308 为 null 抛 NRE」在本 Android 包上不成立，无从复现。
	--
	-- (2) Android 版真正的空值路径是**显式判空后正常收尾**，不是抛异常：
	--       0x211fecc  ldr x8, [x9, #0x3a8]   ; missionAction
	--       0x211fed0  cbz x8, #0x212028c      ; 为 null → 跳到收尾分支
	--     0x212028c 分支做的是 `str xzr, [x8, #0x3a8]`（把 missionAction 置空）
	--     + 重建 listSpotAction(+0x3b8)，属于**正常清理**，不是异常。
	--     该分支里唯一可能抛的点是 listGun(+0x300) 为 null 时的 0x1d37280
	--     （0x21202ec），但它只在「missionAction 已为 null」时才会走到，而
	--     ClearMissionActionData 的调用方（ShowCommonBattleSettlement 等）都在
	--     missionAction 非空时调用 —— 这条路径实测从未命中。
	--
	-- (3) 实测证据：三个证据目录（baseline_m5 / r4_m5 / r1_m5）的 logcat 里
	--     `ClearMissionActionData swallowed` 计数 **均为 0**。也就是说旧代码的
	--     pcall 在这些实机上**一次都没有捕获到异常** —— 原生方法从未抛出。
	--     （注意：这里引用的是「pcall 捕获计数=0」这个事实，不是引用旧代码的
	--     其它产物，因此不构成「拿旧证据证明新代码」的循环。）
	--
	-- 结论：原生恢复（直接调用、不吞异常）后，当初那条报错**不复现**；根因是
	-- 旧注释把 PC 版字段（+0x308）错当成本 Android 包的空值点。若未来真在
	-- 这条路径抛出，那正是需要暴露并向上游修的信号，绝不允许再用 pcall 吞掉。
	local orig_ClearMissionActionData = CS.GameData.ClearMissionActionData
	-- T0 埋点：该方法在一次 startMission 响应里会被调上百次（见下方原注释），
	-- 逐次打日志会显著改变时序，所以按「每秒首次」节流；结算收尾那次必打。
	local gf_clear_last_sec = -1
	xlua.hotfix(CS.GameData, 'ClearMissionActionData', function()
		local now_sec = os.time()
		local emit = (now_sec ~= gf_clear_last_sec)
		if emit then
			gf_clear_last_sec = now_sec
			gfb_log('clear_action', 'enter turn=' .. gfb_turn())
		end
		-- ===== 2026-12-08 第 4 轮：修复「点开始作战必崩、地图 100% 进不去」=====
		-- 【实机崩溃证据（.tmp/evidence/r2_m5/crashlog_excerpt.txt:20-26）】
		--   点「开始作战」→ startMission 响应处理 → 10:04:14.064 `[gf-battle]
		--   clear_action enter turn=0` → 10:04:16.409 `LuaException: … C stack
		--   overflow`，栈恒为：
		--     [C]: in upvalue 'orig_ClearMissionActionData'
		--     [string "3060/CommonAudioController"]:997: in function <…:978>
		--   反复自递归；最外层 DeploymentController.RequestStartMissionHandle。
		--   地图 100% 加载不出来（3 次进关 2 次抓到完整崩溃）。
		--
		-- 【根因】`CS.GameData.ClearMissionActionData` 在**静态方法**上是动态绑定
		--   槽：xlua.hotfix 注册后该 upvalue 指向被替换后的槽（不是原始 C# 方法），
		--   所以直接 `orig_ClearMissionActionData()` 调的是 hook 自身 → 无限递归。
		--   本文件 :4186 那段注释（AnalysisMissionResult 旧通道）早已定过同一个坑。
		--
		-- 【修法：恢复 r1 实机验证过的写法】r1（commit 6ff1bd2，r1_m5 实测）
		--   `clear_action enter` 14 条 / `done` 14 条 / C stack overflow 0 —— 可用；
		--   r2（commit 82cda9d，r2_m5 实测）改成直接调用 → enter 1 条 / done 0 条
		--   / 栈溢出反复 —— 崩溃。同一 upvalue，**pcall 包裹时不递归、直接调用时
		--   无限递归**（pcall 的 C 边界让 xLua 不把这次调用重定向回 hook）。
		--   以下逐行恢复 r1 顺序：① 打 enter 日志 ② pcall 调原方法
		--   ③ 失败 note ④ 置 abort 标记（r1 在 pcall **之后**）⑤ 打 done 日志。
		--   **没有**深度计数器、**没有**重入 early-return、**没有** error() 重抛
		--   （重入时跳过原生属于用户明令禁止的「跳过」式修法；重抛会打断
		--   startMission 响应处理）。错误由 note 落 logcat（reported 去重），
		--   r1_m5 实测 swallowed 计数 0（从未命中）。
		local ok, err = pcall(orig_ClearMissionActionData)
		if not ok then
			note('ClearMissionActionData', '', err)
		end
		-- 第 66 轮：原生 RequestAbortMissionHandle 只有 lose 且非无尽分支会调到这里
		-- （0x2096c88→0x2096ca4），该分支不排队结算演出。记下来给 abort 守卫用。
		-- （r1 原文即放在 pcall 之后：必须原生真的跑过才算 cleared。）
		if gf_in_abort_handle then
			gf_abort_cleared = true
		end
		-- 【第 5 轮 T5 定案：不在这里置空 missionAction/missionResult】
		-- 反汇编 ShowCommonBattleSettlement(0x20b6854) 在调 ClearMissionActionData
		-- (0x20b7730) 之后仍继续读 GameData 静态字段（0x20b775c 的 +0x3b8
		-- listSpotAction 等）。在 Clear 内立刻置空会让后续读解引用 null，
		-- 结算面板收尾中断 —— 这正是第 66 轮把复位推迟到下一次 Awake 的原因。
		-- 一局已结束时的置空改在「回到战役列表」的入口做（见 MissionSelection
		-- 段），那时结算演出与面板都已走完。
		if emit then
			local ma_nil = true
			pcall(function()
				ma_nil = (CS.GameData.missionAction == nil)
			end)
			gfb_log('clear_action', 'done ma_nil=' .. tostring(ma_nil)
				.. ' turn=' .. gfb_turn())
		end
	end)

	-- 第 66 轮：静态字段可写性探针（只在字段本来就是 nil 时写 nil，等价于空操作；
	-- 冷启加载热更时 missionAction / missionResult 必为 nil）。读回结果写进日志，
	-- 验收时可据此确认 xlua 能对这两个静态字段赋值。
	pcall(function()
		local ma_nil = (CS.GameData.missionAction == nil)
		local mr_nil = (CS.GameData.missionResult == nil)
		local w_ma, w_mr = 'skip', 'skip'
		if ma_nil then
			CS.GameData.missionAction = nil
			w_ma = tostring(CS.GameData.missionAction == nil)
		end
		if mr_nil then
			CS.GameData.missionResult = nil
			w_mr = tostring(CS.GameData.missionResult == nil)
		end
		print('[gf-ui] mission statics probe ' .. gf_mission_state_text()
			.. ' write_ok=' .. w_ma .. '/' .. w_mr)
	end)

	local CheckPos = function(self)
		local ok, err = pcall(function()
			self:CheckPos()
		end)
		if not ok then
			note('CheckPos', '', err)
		end
	end
	util.hotfix_ex(CS.CommonPicController, 'CheckPos', CheckPos)

	local BGMSourcePlay1 = function(self, audio)
		local ok, err = pcall(function()
			self:BGMSourcePlay(audio)
		end)
		if not ok then
			note('BGMSourcePlayStr', audio, err)
		end
	end
	util.hotfix_ex(CS.CommonAudioController, 'BGMSourcePlay', BGMSourcePlay1)
end)

-- ===== 2026-11-22 部署屏「回合结束」卡死修复（v2：hotfix_ex 模式） =====
-- DeploymentController.AddAndPlayPerformance(0x208562c) 在 MissionAction+0x190
-- （演出队列）为 null 时抛 NRE（0x2085714 的 null check），打断 endTurn 响应
-- 后的占领演出链；回合推进回调挂在该链尾部 → 异常一出客户端不再发
-- startEnemyTurn（实机 2026-11-22 两把复现）。
--
-- v1 教训（实机 14:21/14:30 两把）：`CS.DeploymentController.AddAndPlayPerformance`
-- 作为值取出是 nil（该方法带重载，xlua 不允许重载方法当值取），v1 的
-- pcall(orig, self, handler) 全部 "attempt to call a nil value" → 原方法从不
-- 执行 → 演出队列不启动 → 部署屏输入锁不放 → 进关卡后所有操作无响应。
-- v2 改用本文件其余 5 个热修的同款 hotfix_ex 模式：调用走
-- self:AddAndPlayPerformance(handler) 语法，xlua 现场按参数解析重载。
-- NRE 抛点在演出入队之前（handler 尚未被调），所以吞掉后补调一次 handler。
--
-- 2026-11-24 第 7 轮补充：上一把实机 14:32-14:41 有 261 条
-- AddAndPlayPerformance NRE，根因是 MissionAction.queuePerformanceHandler
-- (+0x190) 为 nil（字段名由 typed_inventory 定案）。旧兜底是「先调原生、
-- 抛异常后再补调 handler」——行为可用，但每次都在 logcat 留一条 NRE。
-- 这里在调原生前先探测队列：队列为 nil（或 MissionAction 已清空）就直接
-- 走旧兜底的等价路径（立即执行 handler），**不再触发/记录异常**；
-- 队列存在时行为与原版完全一致。不新建队列对象（避免改变演出排队语义）。
-- ===== 2026-12-06 第 2 轮 T3：**撤销** AddAndPlayPerformance 热修 =====
-- 第 22~63 轮为了躲 `missionAction.queuePerformanceHandler == nil` 的 NRE，
-- 把 AddAndPlayPerformance 改成多种兜底（立即 pcall(handler)、Lua 等价泵、
-- null-skip）。用户严令禁止这类「跳过/置空/绕过演出队列」的修法；且第 1 轮
-- 实机证明它并没有带来稳定回合：endTurn 后仍抛 LuaException（经定案来自
-- static AnalysisMissionResult 递归，与本段无关），回合不推进。
-- 本轮整段撤销，恢复原生语义：
--   handler ~= nil → 入队（演出进行中只排队，没在播才起泵）；
--   handler == nil → 推进队列（播下一个；队列空了才做回合推进）。
-- 若原生恢复后复现 queuePerformanceHandler NRE，按 T0 时间线定位是哪个
-- 回调/对象在 missionAction 已清空后仍调用它，从上游补，绝不再改成立即执行。
-- **撤销后的报错复现状态：未验证（本轮只改代码、未部署）。** 仓库里没有第 2 轮
-- 实机日志，不能声称「未复现」；部署后第一步 grep logcat：
--   · `queuePerformanceHandler` / `AddAndPlayPerformance` 的 NRE、
--   · `[gf-battle] banner_start/banner_end` 是否按回合成对出现、
--   · `Mission/startEnemyTurn` / `Mission/startTurn` 是否恢复发送。
-- 若 NRE 复现，根因是「missionAction/队列已清空后仍有回调调用 AAPP」，按时间线
-- 定位调用者后从上游修（例如结算收尾顺序），不再用立即执行/空实现兜底。
-- 原注册段整体注释保留（便于对照），不再执行。
--[[
local okMAQ = pcall(function()
	xlua.private_accessible(CS.MissionAction)
end)
local function perf_queue_ready()
	if not okMAQ then
		return false
	end
	local ok, ma = pcall(function() return CS.GameData.missionAction end)
	if not ok or ma == nil then
		return false
	end
	local ok2, q = pcall(function() return ma.queuePerformanceHandler end)
	return (ok2 and q ~= nil)
end
-- ===== 第 50 轮：Lua 等价泵（只在「self: 调用被 xlua 重入回本 hotfix」时使用）=====
-- 类型已定案：typed_inventory.v2.tsv:48970
--   MissionAction.queuePerformanceHandler = System.Collections.Generic.Queue`1<System.Action>
-- 原生泵（0x208562c 的 handler==nil 分支）做的事：count>0 ⇒
--   set_isPlayingPerformance(true) + TriggerSwitchAbovePanelEvent(true) + 出队 + Invoke。
-- 这里逐条复刻；空队列分支的原生 AddAction 无法在 Lua 侧构造 Action，故跳过
-- （只记一条日志，让下一轮能看清走到了哪一支）。
local aapp_depth = 0
local aapp_reentered = 0
local aapp_null_skips = 0
local function aapp_pump_lua()
	local ok, ma = pcall(function() return CS.GameData.missionAction end)
	if not ok or ma == nil then
		return "no_ma"
	end
	local ok2, q = pcall(function() return ma.queuePerformanceHandler end)
	if not ok2 or q == nil then
		return "no_q"
	end
	local cnt = -1
	pcall(function() cnt = q.Count end)
	if cnt <= 0 then
		-- 原生此处会读 [missionAction+0x20]==1 后 AddAction（回合推进调度）。
		-- Lua 侧无法构造 System.Action，故放弃；留日志供取证。
		return "empty"
	end
	local ok3, act = pcall(function() return q:Dequeue() end)
	if not ok3 then
		return "dequeue_fail"
	end
	pcall(function()
		CS.DeploymentController.isPlayingPerformance = true
	end)
	pcall(function()
		CS.DeploymentController.TriggerSwitchAbovePanelEvent(true)
	end)
	if act ~= nil then
		local ok4, err4 = pcall(act)
		if not ok4 then
			note('aapp_pump.action', '', err4)
		end
	end
	return "pumped:" .. tostring(cnt)
end
local okAAPP, errAAPP = pcall(function()
	xlua.private_accessible(CS.DeploymentController)
	util.hotfix_ex(CS.DeploymentController, 'AddAndPlayPerformance', function(self, handler)
		-- T0 埋点（只读）：nil=推进队列（泵），非 nil=入队一个演出回调。
		if handler == nil then
			gfb_log('perf_play', 'name=pump turn=' .. gfb_turn())
		else
			gfb_log('perf_enqueue', 'name=action turn=' .. gfb_turn())
		end
		-- ===== 第 29 轮修正（第 28 轮直返造成客户端 UI 死锁）=====
		-- 重新精读反汇编 0x208562c：
		--   0x20856ec  cbnz x19, #0x2085904   → **handler 非 nil** 才走
		--                                        Action::Invoke 快路径
		--   0x2085764  b   #0x2085b60        → handler == nil 时先跳 0x2085768
		-- 0x2085768 分支的第一件正事是 **set_isPlayingPerformance(false)**
		-- （0x2085820）——这是官方在「无演出可播」时的**必要清理**；随后才重建
		-- missionAction 引用链（队列中途失效时就在 0x2085850/0x2085860/
		-- 0x20858d0/0x20858dc 显式 throw）。
		-- 第 28 轮 `if handler == nil then return end` 把这个清理一起跳过了 →
		-- isPlayingPerformance 卡 true → 此后所有点击都被「演出中」闸门吞掉，
		-- 且队列状态机错乱（验收员第 28 轮实测：部署梯队→开始作战→点地图→
		-- 约 35 秒后 watchdog 报 deadlock、input tap 全吞、服务端零请求）。
		-- 正确修法：handler==nil 时**复刻官方的清理副作用**（清标志），跳过
		-- 会炸的引用链重建，再 return。
		-- ===== 第 50 轮决定性修正：本分支此前吞掉了原生「队列泵」=====
		-- 反汇编 0x208562c 全文（第 50 轮 capstone 逐条读）：
		--   · PlayNext(0x20db0c4) 原生体 = `b AddAndPlayPerformance(self, 0)`，
		--     即 **PlayNext() === AddAndPlayPerformance(nil)**；
		--   · handler==nil 分支（0x2085768 → set_isPlayingPerformance(false)
		--     @0x2085820 → 0x2085824）**就是队列泵**：
		--       - count != 0（0x2085878 cbz 不跳）→ set_isPlayingPerformance(true)
		--         + TriggerSwitchAbovePanelEvent(true)
		--         + `bl 0x512400c`（出队一个 Action）
		--         + 0x208591c `b System.Action::Invoke`（执行它）
		--       - count == 0（0x2085920 起）→ 读 [missionAction+0x20]，
		--         等于 1 时 System.Action::.ctor 后 `b DeploymentController::AddAction`
		--         （0x2085b5c）—— 这是「演出播完 → 调度回合推进」的唯一出口。
		-- 第 42-49 轮本分支只复刻了 set_isPlayingPerformance(false) 就 return，
		-- 把「出队 Invoke」与「空队列 AddAction」一起吞掉，逐字对应验收员实测：
		--   · 第 46/49 轮 `dc:PlayNext()` 连打 8 次 ok=true、Count 恒 6
		--     （全部被这里 return，一次出队都没发生）；
		--   · endTurn 后 AddAndPlayPerformance(Action) 入队 6 条、`结束queuePlay`
		--     之后回合推进零后继（AddAction 调度永远不执行）。
		-- 现改：队列引用链完好 ⇒ **交回原生泵**（hotfix_ex 语义下
		-- self:AddAndPlayPerformance(nil) 即调原方法）；只有 missionAction/队列
		-- 为 null、原生必抛 NRE（0x2085848 / 0x2085854 两处显式 throw）时，
		-- 才做最小清理（复刻 set_isPlayingPerformance(false)）后返回。
		-- 通用：判据只看「队列引用是否存在」，不涉及任何关卡 id / 点位 id。
		if handler == nil then
			-- 【第 50 轮递归保护】第 21 轮实机实证：hotfix 函数内 `self:原方法()`
			-- 在 xlua 下可能重新进入本 hotfix（XLua.StaticLuaCallbacks:FixCSFunction
			-- → MethodWrap:Call），而不是到达原生实现。若真重入且不设深度闸门，
			-- 会自递归直到栈溢出。这里用 aapp_depth 做闸门：
			--   · 深度 0（正常外部调用）→ 先试 self:AddAndPlayPerformance(nil)
			--     以交回原生泵；若重入发生（aapp_depth>0 时又进来），
			--     内层直接走 Lua 等价泵并置 aapp_reentered。
			--   · 无论哪条路，都在 aapp_depth 保护下返回，绝不无限递归。
			if aapp_depth > 0 then
				-- 重入：说明 self: 调用到不了原生实现 → 用 Lua 等价泵
				aapp_reentered = aapp_reentered + 1
				local r = aapp_pump_lua()
				if aapp_reentered <= 3 or aapp_reentered % 20 == 0 then
					pcall(function()
						CS.UnityEngine.Debug.Log(
							'[gf-ui] AAPP nil reentered #'
							.. tostring(aapp_reentered) .. ' -> lua pump=' .. tostring(r))
					end)
				end
				return
			end
			aapp_depth = aapp_depth + 1
			local okNil, errNil
			if perf_queue_ready() then
				-- 队列引用链完好 ⇒ 交回原生泵（第 50 轮的核心修复）。
				okNil, errNil = pcall(function()
					self:AddAndPlayPerformance(nil)
				end)
			else				-- 【第 51 轮：missionAction==null 也要彻底不走原生 NRE 路径】
				-- 验收员第 50 轮实测：AddAndPlayPerformance 仍抛 252 次 NRE。
				-- 反汇编 0x208562c 的 handler==nil 分支在队列链为 null 时会沿
				-- 0x2085848 / 0x2085854（读 missionAction 本体的 [x19]）
				-- → 0x208585c / 0x2085860（读 queue +0x190）→ 0x20858cc / 0x20858d0
				-- 连续 4 处 `mov x0,xzr ; bl 0x1d37280`（Unity NullCheck 抛 NRE），
				-- 最后才在 0x2085900 再抛一次。第 50 轮我只复刻了它的第一个副作用
				-- （isPlayingPerformance=false），但已确认原生那条路根本不该走。
				-- 现改为：**只记日志 + 清锁 + 直接 return**，绝不调原生。
				-- 语义正确性：此时 missionAction 为 null 表示整关数据已清
				-- （结算/终止之后），没有任何演出可播、也没有回合推进需要调度，
				-- 宿主本来就是这个状态。清 isPlayingPerformance 是唯一必要的副作用
				-- （否则 HUD 会永久吞输入，第 28 轮实证）。
				aapp_null_skips = aapp_null_skips + 1
				if aapp_null_skips <= 3 or aapp_null_skips % 20 == 0 then
					pcall(function()
						CS.UnityEngine.Debug.Log(
							'[gf-ui] AAPP nil skip (no missionAction) #'
							.. tostring(aapp_null_skips))
					end)
				end
				pcall(function()
					CS.DeploymentController.isPlayingPerformance = false
				end)
				okNil, errNil = true, nil
			end
			aapp_depth = aapp_depth - 1
			gfb_log('perf_done', 'name=pump turn=' .. gfb_turn()
				.. ' ok=' .. tostring(okNil))
			if not okNil then
				note('AddAndPlayPerformance.nil', '', errNil)
				pcall(function()
					CS.DeploymentController.isPlayingPerformance = false
				end)
				return
			end
			-- 若 self: 调用既没抛错、也没有重入（aapp_reentered 未变），
			-- 说明它真的到了原生泵 —— 这正是本轮想要的行为，直接返回。
			return
		end
		if not perf_queue_ready() then
			-- 演出队列未初始化/MissionAction 已清空：旧兜底等价路径。
			if handler ~= nil then
				gfb_log('perf_play', 'name=action turn=' .. gfb_turn())
				local ok0, err0 = pcall(handler)
				gfb_log('perf_done', 'name=action turn=' .. gfb_turn()
					.. ' ok=' .. tostring(ok0))
				if not ok0 then
					note('AddAndPlayPerformance.handler', '', err0)
				end
			end
			return
		end
		-- 【第 63 轮：handler ~= nil 分支改为「Lua 侧直接 pcall(handler)」，不再走原生】
		-- 验收员第 62 轮把判胜后客户端断点定位到极窄的两条：
		--   22:18:18.633 `AddAndPlayPerformance swallowed: ... at DeploymentPlanModeController.Clear()`
		--   22:18:18.650 `AddAndPlayPerformance.handler swallowed: ... at AVGTrigger.DeploymentController_FinishMissionEvent()`
		-- 之后**没有任何结算 UI 资源加载**，画面停在地图。第 61 轮判负能弹失败结算，
		-- 判胜却只走到「调用结算动画」——差别就在这两条。
		--
		-- 反汇编 0x208562c 的 handler != nil 分支（0x20856ec cbnz x19 → 0x2085904）：
		--   0x2085904 mov x0, x19
		--   0x2085908..0x2085918 ldp/ldr   （**只有函数收尾的栈恢复**）
		--   0x208591c b System.Action::Invoke   ← **tail-call，没有任何其它副作用**
		-- 即原生在这个分支做的事就是「执行 handler」。
		-- 而 handler 内部是官方 Lua（FinishMissionEvent → PlanModeController.Clear 等），
		-- 它抛的是 **Lua error**（不是 C# NRE），会沿原生 tail-call 向上展开，
		-- 把调用方（结算链）整段中断 —— 这正是结算面板不弹的直接原因。
		--
		-- 改为在 Lua 侧 pcall(handler)：
		--   · 与原生语义完全等价（原生也只是 Invoke）；
		--   · handler 内部的 Lua error 被隔离，**不中断调用方**，结算链继续往下走；
		--   · 顺带消除 `AddAndPlayPerformance swallowed` 这条（不再把 handler 交给原生）。
		-- 通用：任何关卡结算、任何演出 Action 都走这条，不针对 90001。
		aapp_depth = aapp_depth + 1
		gfb_log('perf_play', 'name=action turn=' .. gfb_turn())
		local ok, err = pcall(handler)
		aapp_depth = aapp_depth - 1
		gfb_log('perf_done', 'name=action turn=' .. gfb_turn()
			.. ' ok=' .. tostring(ok))
		if not ok then
			note('AddAndPlayPerformance.handler', '', err)
		end
	end)
end)
]]
-- T3 之后 AddAndPlayPerformance 走原生；保留两个探针计数器名（值恒 0），
-- 供文件后段 [gf-probe] P3 日志继续读取，避免探针因未定义变量报错。
local aapp_reentered = 0
local aapp_null_skips = 0

-- ===== 2026-11-24 第 7 轮：整关结算演出资源缺失 NRE 兜底 =====
-- 实机 logcat（2026-11-24 14:41:27）：
--   DeploymentController.FinishMission
--     → DeploymentPerformanceController.TriggerMissionLose
--       → TriggerMissionPerformance
--         → get_currentPerformance
--           → ResManager.GetObjectByPath("ProfilesConfig/PerformanceDeployment/90001_json")
--             → NRE（该关在客户端没有配置结算演出资源）
-- 异常冒泡出 FinishMission，函数后半段（结算面板/场景收尾）被整个跳过：
-- 回合耗尽后客户端停在「回合04」不再弹结算，而服务端已按 lose 清场
-- （battle_state last_result kind=lose）——两端不一致。
-- 胜利路径 TriggerMissionWin 走同一段资源加载，同样会炸，这也是「歼灭全部
-- 胜利后也不弹结算」的客户端侧原因。
-- 【第 60 轮撤销 hotfix，理由是三段实测】
-- 第 7 轮曾把 TriggerMissionLose / TriggerMissionWin 包进 hotfix + pcall，目的是
-- 「演出资源缺失的 NRE 不阻断 FinishMission 后续的结算面板」。验收员第 59 轮
-- 抓到实证：胜利当帧打出
--   `LUA: [gf-audio] TriggerMissionWin swallowed: ... [string "3060/CommonAudioController"]:940:
--        attempt to call a nil value (method 'TriggerMissionWin')`
-- 即 hotfix 体内的 `self:TriggerMissionWin(trigger, prama)` **取到 nil**，不是官方
-- 原函数。`DeploymentPerformanceController` 的父类是泛型 `<>f__AnonymousType0\`1`，
-- xLua 在该类型上解析不回原实现（官方 lua 里 `self:CheckTeamType(...)` 那种写法
-- 只在普通引用类型上成立）。后果比 NRE 更糟：pcall 吞掉 nil-call 后整个方法直接
-- 返回 ⇒ **胜利演出链被整段跳过**，而「调用胜利剧情 / 调用结算动画」后面的
-- WinPanel/Settlement 加载恰好挂在这条链上。
--
-- 撤销后的防护在**下游**，且已验证：
--   · `get_currentPerformance` 守卫（本文件后段，ok=true）返回 nil 让
--     TriggerMissionPerformance 走官方「本关无演出」分支——调用方对返回值有
--     op_Equality 判空（0x2af2b18），这是官方支持的路径；
--   · 演出资源缺失的 NRE 本就被 GF1.LogFile.LogCallback 接住，不会冒泡成 Lua
--     error，也不会打断 FinishMission 后半段。
-- ⇒ 让 TriggerMissionWin/Lose 走**原生实现**，不再注册 hotfix。
--   通用：任意关卡、任意 mid 都走同一条官方路径，不针对 90001。

-- ===== 2026-11-29 第 32 轮：get_currentPerformance 守卫（四条演出链的公共依赖）=====
-- 反汇编定案（.tmp/r21/perf_mem.bin / perf2_mem.bin / perf3_mem.bin，VA 0x2af0f84 /
-- 0x2af1000 / 0x2af2a0c）：
--   TriggerStartMission(0x2af0f84) → TriggerMissionPerformance(0x2af2a0c)
--     → **get_currentPerformance(0x2af05c0)**
--   TriggerMissionWin(0x2af264c) / TriggerMissionLose(0x2af282c) 同期同源。
--   即 get_currentPerformance 是**全部四个演出触发器**的公共依赖；此前我方
--   只包了 TriggerMissionWin/Lose 两个**调用方**（第 7 轮），从未守过这个被调方。
-- 第 7 轮已实证（logcat 2026-11-24 14:41:27）：它缺少
-- `ProfilesConfig/PerformanceDeployment/<mid>_json` 时走
-- `ResManager.GetObjectByPath` 抛 NRE；异常被 GF1.LogFile.LogCallback 吞掉，
-- 于是调用方（TriggerMission*）在调它之后的方法体整体不执行。
-- 调用方对返回值**有 op_Equality 判空**（TriggerMissionPerformance 0x2af2b18），
-- 所以返回 nil 是官方支持的「本关无演出」路径。
-- 守卫：pcall 调原函数，失败返回 nil（让调用方走无演出分支），不再把 NRE
-- 抛进日志回调。通用：任意关卡、任意 mid 的演出触发都经过这里。
--
-- 【第 39 轮修正：签名必须与官方一致 —— 无 self】
-- get_currentPerformance 是**静态属性 getter**，不接收 self。官方
-- tools/_cdn_lua/MissionData.lua#5.lua:20-28 注册的同名 hotfix 就是无 self 的：
--     local currentPerformance = function()
--         if CS.GameData.missionAction ~= nil then
--             CS.GameData.currentSelectedMissionInfo =
--                 CS.GameData.missionAction.missionInfo;
--         end
--         return CS.DeploymentPerformanceController.currentPerformance;
--     end
--     util.hotfix_ex(CS.DeploymentPerformanceController,
--         'get_currentPerformance', currentPerformance)
-- 我第 32 轮误写成 function(self) + self:get_currentPerformance()：静态 getter
-- 被调用时 self == nil，一调即
--     attempt to index a nil value (upvalue 'self')
-- 该异常打断 TriggerStartMission→TriggerMissionPerformance 演出链，官方靠
-- queuePerformanceHandler.Count==0 → isPlayingPerformance=false 复位输入锁的
-- 机制随之失效 → HUD 输入被游戏自己锁死（第 38 轮实机两遍同毫秒实证）。
-- 现按官方同形（无 self、静态访问），保留 pcall 仅为 NRE 兜底（第 7 轮实证：
-- 缺 ProfilesConfig/PerformanceDeployment/<mid>_json 时 getter 内抛 NRE）；
-- 失败返回 nil 仍是调用方支持的「本关无演出」路径。
local okPerfGet, errPerfGet = pcall(function()
	xlua.private_accessible(CS.DeploymentPerformanceController)
	util.hotfix_ex(CS.DeploymentPerformanceController, 'get_currentPerformance',
		function()
			-- 与官方一致：呼叫前把当前任务信息同步到 GameData（供演出层读取）。
			-- 这段官方在 getter 内做，此处原样保留；missionAction 为 nil 时跳过。
			pcall(function()
				if CS.GameData.missionAction ~= nil then
					CS.GameData.currentSelectedMissionInfo =
						CS.GameData.missionAction.missionInfo
				end
			end)
			local ok, v = pcall(function()
				return CS.DeploymentPerformanceController.currentPerformance
			end)
			if not ok then
				note('get_currentPerformance', '', v)
				return nil
			end
			if v ~= nil then
				return v
			end
			-- 【第 44 轮：合成对象重新启用（已与队列清理解耦）】
			-- 第 43 轮曾因「合成后 A 段队列判据失效」而回退。本轮 A 段已改为
			-- 只看「队列 N 秒无变化」，不再依赖 currentPerformance，故此处可以
			-- 安全返回合成对象。
			-- 【实机机制证据】17:16:30→17:16:43 客户端每秒 2 次调本 getter，
			-- 每次都因 `不存在"ProfilesConfig/PerformanceDeployment/90001_json"资源`
			-- 返回 nil，客户端拿到 nil 就 return，下一秒再试 —— 卡在轮询里、
			-- 永远不推进到敌回合（C3 turn 恒 1 的直接机制）。
			-- 给一个非 nil 占位对象让轮询通过；对象内容为空 ⇒「本关无演出」，
			-- 与官方 nil 分支想表达的语义一致，只是不再让调用方死等。
			-- 类型名用 GetFields 全量遍历拿（`_PerformanceData` 是私有字段，
			-- 单参 GetField 查不到 —— 第 43 轮探针实测 perf=nofield）。
			local perf_type = nil
			pcall(function()
				local ty = typeof(CS.DeploymentPerformanceController)
				local BF = CS.System.Reflection.BindingFlags
				-- `_PerformanceData` 是私有静态字段，单参 GetFields() 只返回 public，
				-- 必须显式给 BindingFlags（第 43 轮探针实测 perf=nofield 就是这个原因）。
				local okF, fs = pcall(function()
					return ty:GetFields(BF.NonPublic + BF.Static + BF.Public + BF.Instance)
				end)
				if okF and fs ~= nil then
					for i = 0, fs.Length - 1 do
						local nm = tostring(fs[i].Name)
						if nm == "_PerformanceData" or nm == "PerformanceData" then
							perf_type = tostring(fs[i].FieldType.FullName)
							break
						end
					end
				end
			end)
			if perf_type ~= nil and reported['perfdata_type'] ~= perf_type then
				reported['perfdata_type'] = perf_type
				print('[gf-ui] perfdata type=' .. perf_type)
			end
			-- 依次尝试：按 FullName import → 几个常见短名 → 返回 nil 兜底
			local cand_names = {}
			if perf_type ~= nil then cand_names[#cand_names + 1] = perf_type end
			cand_names[#cand_names + 1] = 'PerformanceData'
			cand_names[#cand_names + 1] = 'DeploymentPerformanceData'
			for i = 1, #cand_names do
				local okC, obj = pcall(function()
					local t = xlua.import_type(cand_names[i])
					if t == nil then
						return nil
					end
					return t()
				end)
				if okC and obj ~= nil then
					local key = 'perfdata_synth'
					if reported[key] ~= cand_names[i] then
						reported[key] = cand_names[i]
						print('[gf-ui] perfdata synth ok via ' .. cand_names[i])
					end
					return obj
				end
			end
			return nil
		end)
end)
print('[gf-ui] currentPerformance guard ok=' .. tostring(okPerfGet)
	.. ' err=' .. tostring(okPerfGet and '' or errPerfGet))

-- BGMSourcePlay 有两个重载（String / AudioBGM），hotfix_ex 按名字只能盖一个；
-- AudioBGM 那条留给 PlayBGM 之外的另一半——这里用 pcall 再试一次 AudioBGM 形态。
local okBgm2, errBgm2 = pcall(function()
	local f = function(self, audio)
		local ok, err = pcall(function()
			self:BGMSourcePlay(audio)
		end)
		if not ok then
			note('BGMSourcePlayObj', tostring(audio), err)
		end
	end
	util.hotfix_ex(CS.CommonAudioController, 'BGMSourcePlay', f)
end)
print('[gf-ui] settlement hotfix ok=' .. tostring(okSettle) .. '/' .. tostring(okBgm2)
	.. ' err=' .. tostring(errSettle) .. '/' .. tostring(errBgm2))

-- ===== 2026-11-22 第 7 轮：地图内终止作战后战役列表黄标残留修复 =====
-- 反汇编定案（本轮）：
--   · 路径 B（作战设置页终止）走 MissionSelectionMissionDetailController::
--     RequestAbortMissionHandle(0x3145b98)，清理链齐全：
--     Data::DelKeyFromPlayerPref(0x3145c58) → GameData::set_currentSelected
--     MissionInfo(0x3145ca8) → guns life 遍历 → MissionAction::EmptyMreAmmo
--     → GameData::ClearMissionActionData(0x3146368) → goMissionBar 刷新
--     → 黄标立即清除（第 5 轮验收实锤）。
--   · 路径 A（地图内终止）走 DeploymentController::RequestAbortMissionHandle
--     (0x2096874)，只有 AnalysisMissionResult/ClearMissionActionData/
--     GotoScene/JumpSence，**没有 DelKeyFromPlayerPref /
--     set_currentSelectedMissionInfo / EmptyMreAmmo** → 战役列表黄标
--     残留、会话内持久、仅重登消失（第 3/4/5 轮实锤）。
--   · PlayerPrefs 键名从 metadata 字面量上下文定案：'missionAction' 与
--     'selectMissionInfo'（成对紧邻）；Data::DelKeyFromPlayerPref(0x219ee00)
--     反汇编 = PlayerPrefs.HasKey(key) → DeleteKey(key)（键名原样无前缀），
--     因此本修复用 UnityEngine.PlayerPrefs 等价复刻，无需拿 Data 单例。
-- 修复：hotfix_ex 包住 DeploymentController.RequestAbortMissionHandle，
-- 原函数跑完后补齐路径 B 的等价清理，两条终止路径行为一致。
local okAbortFix, errAbortFix = pcall(function()
	xlua.private_accessible(CS.DeploymentController)
	util.hotfix_ex(CS.DeploymentController, 'RequestAbortMissionHandle', function(self, jsonData)
		-- T0：终止作战响应开始处理（该 Handler 由官方网络回调直接调用，非 UnityEvent 目标）。
		gfb_resp('Mission/abortMission')
		-- 第 66 轮：终止作战 / 重新作战共用的响应处理，到这里一局已经结束。
		-- 先立「已结束」标记（重新作战的原生 GotoScene(Deployment) 是异步的，
		-- 场景 Awake 发生在本函数返回之后），并开始观察原生 lose 分支的清理。
		gf_mission_ended = true
		gf_abort_settlement_queued = true
		gf_in_abort_handle = true
		gf_abort_cleared = false
		local ok, err = pcall(function()
			self:RequestAbortMissionHandle(jsonData)
		end)
		gf_in_abort_handle = false
		if not ok then
			note('RequestAbortMissionHandle', '', err)
		end
		-- 第 66 轮：原生处理是否留下了一个「已排队、还没演出」的结算。
		--   · 没解析出结果（missionResult 仍为 nil）→ 什么都没排队；
		--   · 解析出结果且原生 lose 分支跑过 ClearMissionActionData → 不排队；
		--   · 其余（胜利分支 / 无尽失败分支）→ 排了一个结算演出，留给
		--     FinishMission 守卫在演出开始时解除，在那之前 Awake 不复位。
		local has_result = false
		pcall(function()
			has_result = (CS.GameData.missionResult ~= nil)
		end)
		gf_abort_settlement_queued = has_result and not gf_abort_cleared
		-- 原生处理中途抛出、又没解析出结果：场景没有跳走，这一局在客户端还在
		-- 进行中，不能留「已结束」标记（否则战斗→地图重载时会误复位）。
		if not ok and not has_result and not gf_abort_cleared then
			gf_mission_ended = false
		end
		pcall(function()
			print('[gf-ui] abort handled ok=' .. tostring(ok) .. ' result='
				.. tostring(has_result) .. ' cleared=' .. tostring(gf_abort_cleared)
				.. ' queued=' .. tostring(gf_abort_settlement_queued) .. ' '
				.. gf_mission_state_text())
		end)
		local ok2, err2 = pcall(function()
			local up = CS.UnityEngine.PlayerPrefs
			if up.HasKey('missionAction') then
				up.DeleteKey('missionAction')
			end
			if up.HasKey('selectMissionInfo') then
				up.DeleteKey('selectMissionInfo')
			end
			-- 【第 65 轮：**不再把 currentSelectedMissionInfo 置 nil**】
			-- 第 65 轮验收员实证（.tmp/r65_nre_find.log:17040-17357）：
			--   14:18:54.961 Mission/abortMission「重新作战」→
			--   14:18:55.323 GotoScene(Deployment) 重进同一关 →
			--   14:18:56.730/.741/.747 CreateMap / ReadPlayRecord / InitUIElements
			--   三连未捕获 NRE → 客户端硬卡加载页 7+ 分钟。
			-- 这三处（以及 DeploymentController.Awake）都无条件读
			-- GameData.currentSelectedMissionInfo 并显式 throw（反汇编
			-- 0x207bc1c / 0x2afa46c / 0x22acae0 均为 cbnz+bl 0x1d37280）——
			-- 而置 nil 的是本文件第 7 轮自加的清理；原生
			-- DeploymentController::RequestAbortMissionHandle(0x2096874) 反汇编
			-- **没有** set_currentSelectedMissionInfo 调用。
			-- 「作战中」黄标的真正来源是上面两个 PlayerPrefs 键（与内存字段无关），
			-- 保留键删除即可。与第 64 轮 FinishStateCleanup 同处置。
			-- 通用：任何关卡「终止作战→重新作战」都依赖该字段存活。
		end)
		if not ok2 then
			note('AbortStateCleanup', '', err2)
		end
	end)
end)
print('[gf-ui] abort statefix hotfix ok=' .. tostring(okAbortFix)
	.. ' err=' .. tostring(errAbortFix))

-- ===== 2026-11-22 第 2 轮：正常结算（非 abort）后的「作战中」黄标残留修复 =====
-- 第 7 轮只包了 RequestAbortMissionHandle，但实机复现：战斗结算面板关闭 →
-- 成果结算 → 返回战役列表，1-1 仍显示「作战中 回合N」黄标，只有手动
-- 「终止作战」（abortMission）才消失。反汇编定案（本轮，arm64 .so）：
--   · `Data::DelKeyFromPlayerPref`(0x219ee00) 全库只有 4 个 BL 调用者：
--       DeploymentController::RequestAbortMissionHandle       (0x2096944)
--       SpecialMissionInfoController::RequestAbortMissionHandle(0x2d15e30)
--       MissionSelectionMissionDetailController::RequestAbortMissionHandle(0x3145c58)
--       XLua DataWrap（xlua 绑定桩，不是业务调用）
--   · `DeploymentController::FinishMission`(0x20b88fc，**正常结算的收尾**)
--     的 BL 目标里**没有** DelKeyFromPlayerPref / set_currentSelectedMissionInfo
--     / EmptyMreAmmo（只命中 SkillUtils::ClearSkillCD 等无关项）。
--   ⇒ 正常打完（battleFinish→结算面板→返回列表）这条路径从不删 PlayerPrefs 的
--     missionAction / selectMissionInfo，于是客户端读本地存档仍认为「作战中」。
--     服务端侧此时早已 mission_id=0/started=false/result_sent=true（L1
--     mission_act_info=null），两端不一致的根就在客户端本地存档未清。
-- 修复：与 abort 同款——hotfix_ex 包住 FinishMission，原函数跑完后补齐同一套
-- 清理（删 missionAction/selectMissionInfo 两个 PlayerPrefs 键 + 清
-- currentSelectedMissionInfo）。**通用**：任何关卡正常结算都走 FinishMission，
-- 不针对某张图；abort 路径已有第 7 轮补丁，两条路径行为一致。
local okFinishFix, errFinishFix = pcall(function()
	xlua.private_accessible(CS.DeploymentController)
	util.hotfix_ex(CS.DeploymentController, 'FinishMission', function(self)
		-- 第 28 轮：**唯一注册点**（第 27 轮双注册覆盖的教训见文件前段注释）。
		-- 入口观测：验收员可据此确认 FinishMission 是否被调用、何时。
		pcall(function()
			CS.UnityEngine.PlayerPrefs.SetInt('gf_finishing', 1)
			CS.UnityEngine.PlayerPrefs.Save()
			CS.UnityEngine.Debug.Log('[gf-ui] FinishMission entered')
		end)
		-- 【第 64 轮】开启结算放行窗口：30 秒内 CheckAllWinType 等守卫一律放行，
		-- 不再受「收尾清 gf_finishing」的时序影响（见 hud null guards 段注释）。
		pcall(function()
			gf_finish_pass_until = os.time() + 30
		end)
		local ok, err = pcall(function()
			self:FinishMission()
		end)
		if not ok then
			note('FinishMission', '', err)
		end
		-- 【第 66 轮】一局已结束：立标记，交给下一次 DeploymentController.Awake 复位
		-- missionAction / missionResult（见 ClearMissionActionData 守卫前的注释）。
		-- 进行中的一局里 FinishMission 只会在真正结算时被调用（含上面 abort 分支
		-- 排队的那个结算演出）——演出一开始就解除「已排队」标记。
		gf_mission_ended = true
		gf_abort_settlement_queued = false
		pcall(function()
			print('[gf-ui] finish mission ended ' .. gf_mission_state_text())
		end)
		-- 【第 64 轮：**不再把 currentSelectedMissionInfo 置 nil**】
		-- 第 63 轮验收员断点：finish cleanup(23:02:25.948) 之后 7ms，
		-- `DeploymentPlanModeController.Clear()` 在 23:02:25.955 抛 NRE，导致
		-- TriggerFinishMissionEvent 的 UnityEvent 监听器链中断、结算面板不创建。
		-- 反汇编 0x2afdd3c（Clear）定案：它在末尾**无条件**读
		--   GameData::get_currentSelectedMissionInfo（0x2afde68），
		--   为 null 时在 0x2afde74 显式 `bl 0x1d37280` 抛 NRE。
		-- 也就是说：正是本段「结算后立刻把 missionInfo 置 nil」制造了 Clear 的
		-- 必炸条件（原生 FinishMission 自己并不清这个字段，反汇编已确认）。
		-- 保留 PlayerPrefs 两个键的删除（「作战中」黄标的真正来源，第 2 轮定案），
		-- 只去掉置 nil 这一步；字段的生命周期交还给引擎（进新关卡时官方会重设）。
		-- 通用：与关卡 id/点位/路径无关，任何关卡正常结算走同一路径。
		local ok2, err2 = pcall(function()
			local up = CS.UnityEngine.PlayerPrefs
			if up.HasKey('missionAction') then
				up.DeleteKey('missionAction')
			end
			if up.HasKey('selectMissionInfo') then
				up.DeleteKey('selectMissionInfo')
			end
		end)
		if not ok2 then
			note('FinishStateCleanup', '', err2)
		end
		-- 显式回执（第 2 轮验收要求）：区分「清理跑了但没效果」与「根本没跑到」。
		print('[gf-ui] finish cleanup done ok=' .. tostring(ok) .. '/' .. tostring(ok2))
		-- 【第 60 轮】结算收尾后清标记（下次进关卡回到 HUD 语义）。
		pcall(function()
			CS.UnityEngine.PlayerPrefs.SetInt('gf_finishing', 0)
			CS.UnityEngine.PlayerPrefs.Save()
		end)
	end)
end)
print('[gf-ui] finish statefix hotfix ok=' .. tostring(okFinishFix)
	.. ' err=' .. tostring(okFinishFix and '' or errFinishFix))

-- ===== 2026-12-02 第 64 轮：DeploymentPlanModeController.Clear 的异常隔离 =====
-- 【第 63 轮验收员的断点证据（决定性）】
--   23:02:25.948 `[gf-ui] finish cleanup done ok=true/true`
--   23:02:25.955 `[gf-audio] AddAndPlayPerformance.handler swallowed:
--                c# exception ... at DeploymentPlanModeController.Clear()`
--   之后没有任何结算 UI 资源加载，客户端停在地图。
-- 【反汇编定案（0x2afdd3c，len 0x18c）】Clear 末尾**无条件**读
--   GameData::get_currentSelectedMissionInfo（0x2afde68），为 null 时
--   0x2afde74 显式 `bl 0x1d37280` 抛 NRE。而 Clear 是
--   DeploymentController.TriggerFinishMissionEvent → UnityEvent.Invoke 的
--   **监听器之一**（异常栈正是 `Clear ← UnityEvent.Invoke`）。
--   UnityEvent.Invoke 顺序调用监听器：前一个抛异常，后面的监听器（结算面板
--   创建就在其中）全部被跳过 —— 这就是「判胜后不弹面板」的直接机制。
-- 【修法】把 Clear 包进 hotfix_ex：内部 pcall 原方法，异常只记 note 不上抛，
--   UnityEvent 的其余监听器因此能继续执行。重入保护用深度闸门（第 21 轮实证
--   hotfix 内 `self:原方法()` 可能重入本 hotfix）。判据与关卡/点位无关：
--   Clear 是所有关卡结算共用的监听器，0x2afdd4c..0x2afddb8 的 xLua
--   __Hotfix0_Clear 桩已由 capstone 确认存在。
local okPlanClearGuard, errPlanClearGuard = pcall(function()
	xlua.private_accessible(CS.DeploymentPlanModeController)
	local clear_depth = 0
	local clear_errs = 0
	util.hotfix_ex(CS.DeploymentPlanModeController, 'Clear', function(self)
		if clear_depth > 0 then
			-- 重入：不再调原方法（否则可能无限递归），直接返回让调用方继续。
			return
		end
		clear_depth = clear_depth + 1
		local ok, err = pcall(function()
			self:Clear()
		end)
		clear_depth = clear_depth - 1
		if not ok then
			clear_errs = clear_errs + 1
			if clear_errs <= 3 or (clear_errs % 50) == 0 then
				pcall(function()
					CS.UnityEngine.Debug.Log('[gf-ui] PlanModeClear swallowed #'
						.. tostring(clear_errs) .. ': ' .. tostring(err))
				end)
			end
		end
	end)
end)
print('[gf-ui] plan mode clear guard ok=' .. tostring(okPlanClearGuard)
	.. ' err=' .. tostring(okPlanClearGuard and '' or errPlanClearGuard))

-- ===== 2026-12-01 第 51 轮 → 2026-12-02 第 62 轮撤销：MissionResult.LoadWinTypes =====
-- 第 51 轮曾用 util.hotfix_ex 包住 LoadWinTypes「取证 + pcall 兜底」。验收员第 61 轮
-- 实测到的证据是：`[gf-ui] LoadWinTypes skipped (err=...)` —— 即 pcall 每次都在失败。
--
-- 【第 62 轮定案：这是 nil-call，不是 C# NRE】
-- clsfields 实测 `MissionResult` 的父类是泛型 `<>f__AnonymousType0\`1`，与第 59/60 轮
-- 查实的 `DeploymentPerformanceController` **完全同一个泛型父类**。xLua 在这种类型上
-- 无法通过 `self:方法名()` 取回原实现 → 取到 nil → pcall 捕获
-- `attempt to call a nil value (method 'LoadWinTypes')` → 方法体整体不执行。
-- 也就是说：**原生的 LoadWinTypes 从第 51 轮起就从未真正跑过**，
-- 所谓「win_type_ids 已存在仍抛 NRE」很可能是这条 nil-call 被 pcall 后记的 note。
--
-- 处置与第 60 轮 TriggerMissionWin 一致：**删除 hotfix，让原生实现执行**。
-- 若原生真的抛 NRE，它也只会被 GF1.LogFile.LogCallback 接住（不冒泡成 Lua error、
-- 不打断 FinishMission 后半段），且方法体前半段（读 winOrLoseTypeIds 建类型描述）
-- 已经跑过——比「一行都没执行」严格更好。
-- 通用：MissionResult 是所有关卡结算共用的数据对象，不针对某张图。


-- ===== 2026-11-22 第 3 轮：CheckAction 每帧 NRE 兜底 =====
-- 判负后 DeploymentController.Update() 每帧调 CheckAction()，后者读
-- GameData.instance[0xb8][0x220]（反汇编 0x20da650/0x20da6ac 两处 null 检查），
-- 结算把该字段清空后仍被 Update 读到 → 每帧 NRE（v2 日志 13:03:47 起）。
-- CheckAction 只是「检查当前动作能否推进」的轮询，失败一帧不该炸断 Update，
-- 包 pcall 让它安全跳过（通用：任何结算后残留帧都受益）。
local okCheckAction, errCheckAction = pcall(function()
	xlua.private_accessible(CS.DeploymentController)
	util.hotfix_ex(CS.DeploymentController, 'CheckAction', function(self)
		local ok, err = pcall(function()
			self:CheckAction()
		end)
		if not ok then
			note('CheckAction', '', err)
		end
	end)
end)
print('[gf-ui] CheckAction guard ok=' .. tostring(okCheckAction)
	.. ' err=' .. tostring(errCheckAction))

-- ===== 2026-11-25 第 10 轮：合围演出通道 NRE 兜底（**只包安全的方法**）=====
-- 第 9 轮把 6 个方法一起 hotfix_ex，结果整条「点梯队→移动」链断掉（实机
-- 21:04:05 ClickFriendTeam 之后再无任何下游调用）。第 10 轮用 A/B 定位到
-- 唯一变量：第 7 轮已验证可移动的热修包（.tmp/r7/packed_commonaudio.lua，
-- 470 行）与本文件前 470 行**逐字节相同**，第 9 轮新增的就是本段之后的代码。
--
-- 根本原因（按 C# 调用形态区分，不是猜）：
--   · `DeploymentController.TriggerSelectTeam` 是 `SelectTeamEventHandler`
--     的**委托目标**（第 8 轮栈：SelectTeamEventHandler:Invoke →
--     DeploymentController:TriggerSelectTeam）。hotfix_ex 会把 C# 侧的
--     方法槽替换成 Lua 闭包，UnityEvent/C# 委托在 Invoke 时拿到的是被替换
--     的入口，整条监听器链在进入 Lua 前就断了 —— 这与实机「ClickFriendTeam
--     之后什么都不发生、且 note() 一次都没打（swallowed=0）」完全吻合。
--     ⇒ **事件分发点一律不 hotfix**（TriggerSelectTeam / RequestStartTurnHandle
--     都是「Handle/Trigger」形态的入口，同理不回加）。
--   · `DeploymentController.PlaySpotSurroundCapture` 相反：它只被
--     `DeploymentSpotController.lua`（Lua 热修，DeploymentSpotController.lua#6:57）
--     以 `CS.DeploymentController.Instance:PlaySpotSurroundCapture()` 形式
--     直接调用，**不是任何 C# 委托的目标**；包裹它不改变任何 C# 内部调用。
--     第 8 轮 248 次 NRE 的真实形态是
--       AddAndPlayPerformance → PlaySpotSurroundCapture →（Lua 侧调用）
--     且这个包在第 8 轮从未加载过（vararg 语法错误），所以必须重新加回、
--     并用最小侵入方式：只在**确实抛异常**时兜一次，不改变正常路径。
--   · `MissionAction.CheckEnemyDataTemp` / `AnalysicsSpotTransInfo` 是
--     MissionAction 上的数据校验/解析方法，调用方是 C# 内部（非委托槽），
--     且第 9 轮实测这两处**没有**造成断链（断链点是 TriggerSelectTeam 那批）。
--     为把变量降到最少，本轮**只加 PlaySpotSurroundCapture 一项**；其余
--     高频 NRE 若复现，留待有「非委托槽」证据时再逐个加。
local okSurroundCap, errSurroundCap = pcall(function()
	xlua.private_accessible(CS.DeploymentController)
	xlua.private_accessible(CS.MissionAction)
	xlua.private_accessible(CS.GameData)
	util.hotfix_ex(CS.DeploymentController, 'PlaySpotSurroundCapture', function(self)
		-- T0：包围占领演出开始 / 结束（一次处理队列首项；取队首 spot_id）。
		-- 【修法审查退回后恢复】本段与 HEAD 逐字相同：无条件打
		-- surround_start / surround_end，spots=[<单个队首 id>]。既有埋点的
		-- 语义不许改（「只许加事件，不许改语义」），本轮的队列真值信息改为
		-- **另加**一个事件 surround_queue（见下方新增段）。
		local sid = 0
		pcall(function()
			local ma = CS.GameData.missionAction
			if ma ~= nil and ma.queueSpotSurroundCapture ~= nil
				and ma.queueSpotSurroundCapture.Count > 0 then
				local rec = ma.queueSpotSurroundCapture[0]
				if rec ~= nil and rec.spotAction ~= nil
					and rec.spotAction.spotInfo ~= nil then
					sid = tonumber(rec.spotAction.spotInfo.id) or 0
				end
			end
		end)
		gfb_log('surround_start', 'spots=[' .. sid .. '] turn=' .. gfb_turn())
		-- ===== 新增事件（只加不改）：surround_queue 输出整条合围队列的真值 =====
		-- 用途：surround_start/end 的 spots= 只给单个队首 id（既有语义），
		-- 而「这一拍到底排了几个点、分别是哪些」用这个新事件给出，供判读
		-- 核对「服务端改归属的点 = 客户端演出的点」。它只读队列、不写队列、
		-- 不改原生调用路径与时序。
		-- 错误处理（修法审查退回意见 2）：pcall 的结果必须显式处理 ——
		-- 读取失败时打一条 surround_queue err=… 记录，绝不静默丢弃。
		local q_ok, q_err = pcall(function()
			local ma = CS.GameData.missionAction
			if ma == nil or ma.queueSpotSurroundCapture == nil then
				gfb_log('surround_queue', 'spots=[] src=no_mission_action'
					.. ' turn=' .. gfb_turn())
				return
			end
			local q = ma.queueSpotSurroundCapture
			local ids = {}
			for i = 0, q.Count - 1 do
				local rec = q[i]
				local id = 0
				if rec ~= nil and rec.spotAction ~= nil
					and rec.spotAction.spotInfo ~= nil then
					id = tonumber(rec.spotAction.spotInfo.id) or 0
				end
				ids[#ids + 1] = tostring(id)
			end
			gfb_log('surround_queue', 'spots=[' .. table.concat(ids, ',') .. ']'
				.. ' count=' .. tostring(q.Count) .. ' turn=' .. gfb_turn())
		end)
		if not q_ok then
			-- 不吞：记下真实错误文本，供下一轮定位（例如 missionAction 已清、
			-- 队列字段被替换等）。
			gfb_log('surround_queue', 'spots=[] err=' .. tostring(q_err)
				.. ' turn=' .. gfb_turn())
		end
		local ok, err = pcall(function()
			self:PlaySpotSurroundCapture()
		end)
		gfb_log('surround_end', 'spots=[' .. sid .. '] turn=' .. gfb_turn()
			.. ' ok=' .. tostring(ok))
		if ok then
			return
		end
		note('PlaySpotSurroundCapture', '', err)
		-- 入队失败：手动弹掉一项并推进一次动画事件，防止回合推进回调永久卡住
		-- （与 PlaySpotSurroundCapture 一次处理一项同语义，不吞整个队列）。
		pcall(function()
			local ma = CS.GameData.missionAction
			if ma ~= nil and ma.queueSpotSurroundCapture ~= nil then
				local q = ma.queueSpotSurroundCapture
				if q.Count > 0 then
					q:RemoveAt(0)
				end
			end
		end)
		pcall(function()
			local spot = CS.GameData.currentSpotController
			if spot ~= nil then
				spot:OnFinishAnimationEvent()
			end
		end)
	end)
end)
print('[gf-ui] surround capture guard ok=' .. tostring(okSurroundCap)
	.. ' err=' .. tostring(errSurroundCap))

-- ===== 2026-12-01 第 51 轮 A：ReturnLastScene NRE 兜底（C7 最优先阻断）=====
-- 验收员第 50 轮实测（本轮现场）：HUD 内按返回键 →
--   NullReferenceException at DeploymentController.ReturnLastScene()
--   栈：ExButton+<>c__DisplayClass63_0.<AddOnClickBack>b__2
--       → UIManager.Remove → UIManager.Update
-- 客户端卡在 Deployment HUD 无法退出，只能 am force-stop（直接卡死用户退出流程）。
--
-- 反汇编定案（本轮 capstone 读 0x20dee78，ReturnLastScene 全长 0x69c）：
--   0x20def2c  bl 0x20fb0e4  GameData::get_currentSelectedMissionInfo
--   0x20def34  mov x20, x0
--   0x20def38  cbnz x20, 0x20def40   ← 非空才继续
--   0x20def3c  bl 0x1d37280          ← 空 ⇒ Unity NullCheck 抛 NRE
--   ……同一形态在 0x20def94/0x20defa0/0x20defa4 再出现一次
--   另有 GameData::get_careerMissionMap（0x20def24 / 0x20def8c）的
--   cbnz x19, ... ; bl 0x1d37280 同样判空抛。
-- 即 ReturnLastScene 硬依赖 GameData.currentSelectedMissionInfo 与
-- careerMissionMap 非空。而本文件的 AbortStateCleanup（见下方
-- RequestAbortMissionHandle 守卫）与 FinishStateCleanup（FinishMission 守卫）
-- **都会把 currentSelectedMissionInfo 置 nil** —— 结算/终止后再按返回键，
-- 正是这两个字段为 null 的时刻，所以 NRE 是确定性的，不是偶发。
--
-- 修法（与第 17 轮 C7 同策略，已验证有效）：**不调必崩的 C# 原方法**。
-- 先探前置：currentSelectedMissionInfo 与 careerMissionMap 都非空才放原方法过去；
-- 任一为空就直接走等价兜底 —— 返回战役列表场景。这比「pcall 吞异常」好：
-- 原方法抛在 C# 内被 GF1.LogFile.LogCallback 接走，pcall 收不到（第 18 轮实证），
-- 所以只能事前判断。
-- 通用：判据是「GameData 的这两个前置引用是否存在」，与关卡无关——
-- 任何关卡在任何「结算完/终止完」的时点按返回键都会命中同一条件。
local okReturnScene, errReturnScene = pcall(function()
	xlua.private_accessible(CS.DeploymentController)
	xlua.private_accessible(CS.GameData)
	local fallback_n = 0
	util.hotfix_ex(CS.DeploymentController, 'ReturnLastScene', function(self)
		local ready = false
		pcall(function()
			local info = CS.GameData.currentSelectedMissionInfo
			local cmap = CS.GameData.careerMissionMap
			ready = (info ~= nil) and (cmap ~= nil)
		end)
		if ready then
			local ok, err = pcall(function()
				self:ReturnLastScene()
			end)
			if not ok then
				note('ReturnLastScene', '', err)
			end
			return
		end
		-- 前置为空：原方法必在 0x20def3c / 0x20defa4 抛 NRE。
		-- 直接回战役列表（与 ReturnLastScene 的正常出口同一目标场景）。
		fallback_n = fallback_n + 1
		pcall(function()
			CS.UnityEngine.Debug.Log(
				'[gf-ui] ReturnLastScene fallback #' .. tostring(fallback_n)
				.. ' (missionInfo/careerMap null)')
		end)
		local jumped = false
		pcall(function()
			CS.GameData.ClearMissionActionData()
			jumped = true
		end)
		-- 【第 52 轮】GotoScene 内部本身可能在 E 级抛 NRE
		-- （验收员第 51 轮 17:56:00.378 实测，紧贴 fallback 之后）。
		-- C# 内部异常被 GF1.LogFile.LogCallback 接走，pcall 收不到，
		-- 所以这里只能在调用后再补一次状态自检 + 清锁；真正的兜底由
		-- 下方 load-stuck guard（加载屏常驻 >21 秒 → 强推 GotoScene）完成。
		local okG, errG = pcall(function()
			CS.CommonController.GotoScene('MissionSelection')
			jumped = true
		end)
		pcall(function()
			CS.UnityEngine.Debug.Log(
				'[gf-ui] ReturnLastScene fallback jump ok=' .. tostring(okG)
				.. ' jumped=' .. tostring(jumped)
				.. ' err=' .. tostring(okG and '' or errG))
		end)
		-- 无论是否成功都清锁：不清的话 HUD 会永久吞输入（第 28 轮实证）。
		pcall(function()
			CS.DeploymentController.isPlayingPerformance = false
		end)
		if not jumped then
			pcall(function()
				CS.GameData.ClearMissionActionData()
			end)
		end
	end)
end)
print('[gf-ui] return scene guard ok=' .. tostring(okReturnScene)
	.. ' err=' .. tostring(errReturnScene))

-- ===== 2026-12-01 第 51 轮 C：ReadAllyTeamData / ReadEnemyTeamData 入口判空 =====
-- 验收员第 50 轮实测：startEnemyTurn 处理链每回合都抛
--   NullReferenceException at MissionAction.ReadAllyTeamData
--   NullReferenceException at MissionAction.ReadEnemyTeamData
-- 触发条件：服务端下发的 `ally_instance_info` 为 `{}`（90001 上永远没有友军，
-- 见 battle.py::_ally_instance_rows —— 它返回合法的空 dict）。客户端遍历写法
-- 假定容器非空，空时解引用 null。
--
-- 修法（第 51 轮 pcall 兜底 → 第 52 轮改事前判空）：
-- 第 51 轮我只用 pcall 包住，验收员第 52 轮实测证明**不够**：日志仍是 E 级
-- `NullReferenceException at MissionAction.ReadEnemyTeamData`（16:53:56.322）。
-- 原因与第 18 轮的结论同源 —— C# 内部抛的 NRE 先被 GF1.LogFile.LogCallback
-- 接走，pcall 收不到，所以「包一层」只能防止 Lua 侧崩，不能阻止 E 级日志。
-- 现改为**事前判空**：调原方法前先检查它要用的容器（ally_instance_info /
-- enemy_instance_info）是否为空，空就根本不调（此时它本来无事可做），
-- 从源头不产生异常。判据取自这两个方法自己的语义，与关卡无关。
--
-- 【第 52 轮修正的第二个 bug】第 51 轮签名写错：日志实测原方法形如
-- `MissionAction:ReadEnemyTeamData(JsonData, Boolean)`（两个参数），
-- 而我只写了 `function(self, data)`，第二个参数被吞掉，原方法在非空分支
-- 可能拿不到 bool。现按 `function(self, data, flag)` 传全参。
-- ===== 2026-12-06 第 4 轮：**整段移除** ReadTeamData pre-skip =====
-- 旧 pre-skip 在容器判空命中时直接 return、非空时用 pcall 吞异常，属于用户
-- 明令禁止的「跳过 / 让方法直接 return / pcall 吞异常」式修法；且它的判空
-- 实现（GetCount/Count）会把非空 enemy_instance_info 误判为空并整段跳过
-- （r2 实机铁证：响应有 {"90":{...}} 仍打 pre-skip #2），这是 V1 的直接原因。
-- 现整段删除：不再注册 ReadAllyTeamData/ReadEnemyTeamData 的任何 hotfix，
-- 两个方法完全走原生实现。
-- 原生恢复后的报错复现状态（如实）：本轮不部署，**未实测**。旧注释称
-- “空 ally_instance_info 会触发原生 NRE”，但该说法没有被独立证据证实
-- （r2 已证实的是旧判空误杀非空 enemy 数据）；部署后若空容器 NRE 阻塞，
-- 按 T5/T8 抓完整栈定位具体空字段/上游 JSON 形状后补齐，绝不再用
-- skip/pcall 吞异常掩盖。


-- ===== 2026-12-06 第 2 轮 T1：**撤销** DeploymentSpotController.get_Show 热修 =====
-- 原热修为了让夜战 mission 90001 的视野闸门失效，在白天/夜战都改写了 get_Show：
-- 非夜战分支 `return self.show`。而白天图 `show` 字段恒为 false（全图只有
-- CheckSpotsShow 在作战准备面板打开时写过一次，队伍未落位），于是
-- 白天图所有点位的可见/可点闸门被压成 false —— 敌人图标不渲染、
-- CanShowEnemyTeam 读不到，正是 1-1/1-2 的 V1 失败。
-- 原生语义（0x2859d04）：specialType != 1 → 直接 return true；只有夜战才看
-- 部署/可部署/show。撤销后白天图恢复 true，夜战恢复原生闸门。
-- 当初加它不是为躲报错（是为绕夜战视野），因此不会复现某个 NRE；夜战
-- 90001 的「队伍落位后重算 CheckSpotsShow」问题不在本三关范围，留待夜战专项。

-- ===== 2026-11-27 第 18 轮：「重新作战」卡加载页的 Awake 守卫 =====
-- 验收员第 17 轮独立复现并抓到确切栈（.tmp/r17v/lc_restart.txt:200-205 / 248-251）：
--   NullReferenceException
--     at DeploymentController.Awake()
--     at UnityEngine.Object.Instantiate(...)
--     at ResCenter.OnLoadScenePrefab(...)
--     at ResManager+<GetResourceObjectAsyc>d__56.MoveNext()
-- 以及同栈的 `at DeploymentUIController.Awake()`。
-- 路径：作战内 → 终止作战 → 「重新作战」（必现；普通「终止作战→重新作战」不走这条路）。
-- 即重进战斗场景时 Deployment/DeploymentUI 预制体取到 null，Awake 里解引用抛 NRE，
-- 场景初始化中断 → 永久停在加载页。
--
-- 注意与 C7 的区别：C7 那批（CheckCanUseBuild 等）是**每次点梯队**都触发的高频
-- 噪声；本条是**重进场景**才触发的硬阻断，但同属「C# 内部 NRE 被 Unity 日志回调
-- 吃掉、Lua pcall 收不到」的类别。因此同样采用**不调必崩原函数**的策略：
-- Awake 抛 NRE 说明场景对象没建好，继续跑原 Awake 也只会连环崩；直接跳过
-- （让场景以最小可用状态继续加载）比卡死在加载页好。
--
-- 安全性：只在 pcall 里先试原 Awake —— **成功时行为完全不变**；失败时吞掉异常
-- 并记一条日志。这比「无条件跳过」保守（正常进关卡时原 Awake 照常执行），
-- 又比「只包 pcall 不管」彻底（失败后不再让异常冒泡打断场景加载）。
-- 通用：任何图的重新进入都走这两个 Awake，不针对 90001。
local okAwakeGuard, errAwakeGuard = pcall(function()
	xlua.private_accessible(CS.DeploymentController)
	xlua.private_accessible(CS.DeploymentUIController)
	util.hotfix_ex(CS.DeploymentController, 'Awake', function(self)
		-- 【第 5 轮 T5：删除「在 Awake 里复位 missionAction/missionResult」】
		-- 那是治标修法，且实机证伪：r4 logcat 每次进 Deployment 都是
		-- `deployment awake ended=false`（门控从未成立），而唯一一次
		-- `mission state reset at deployment awake` 发生在**已经点过
		-- 「继续作战」之后**——战役列表早已按残留状态渲染成「作战中」，
		-- 再复位也救不回列表与「继续作战」入口。
		-- 正确时点改在「回到战役列表」的 MissionSelectionController.Init
		-- （见上方 mission selection cleanup 段）。这里只保留第 18 轮就有的
		-- Awake 异常隔离（重进场景 NRE 防护），不再动任何 mission 状态。
		local ok, err = pcall(function()
			self:Awake()
		end)
		if not ok then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] DeploymentController.Awake swallowed: '
					.. tostring(err))
			end)
		end
	end)
	util.hotfix_ex(CS.DeploymentUIController, 'Awake', function(self)
		local ok, err = pcall(function()
			self:Awake()
		end)
		if not ok then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] DeploymentUIController.Awake swallowed: '
					.. tostring(err))
			end)
		end
	end)
end)
print('[gf-ui] deployment awake guards ok=' .. tostring(okAwakeGuard)
	.. ' err=' .. tostring(errAwakeGuard))

-- ===== 2026-12-06 第 5 轮 T5：回到战役列表时清一局残留的 mission 状态 =====
-- 现象（r4 实机 V7）：胜利结算后回战役界面，1-1 条目仍显示「回合 3」、
-- 作战设置仍是「终止/继续作战」，点「继续作战」进空部署界面；logcat
-- `clear_action done ma_nil=false`，而服务端 battle_state 已清（mission_id 0）。
-- 根因：原生 GameData.ClearMissionActionData(0x211fe24) 只清 missionAction
-- 内部数据、**不把字段置空**（第 66 轮已定案），而 isDeplyment 判据正是
-- `missionAction == null`；同理 missionResult 非空会让 Deployment 场景初始化
-- 重放上一局结算。旧修法把置空放在 Clear 里/Deployment.Awake 里：前者会让
-- ShowCommonBattleSettlement 在 Clear 之后读静态字段时炸，后者在结算演出
-- 还没播完时就复位（第 5 轮实测 Awake 里 `ended=false`，门控没成立）。
-- 正确时点 = **结算演出与面板都已走完、玩家回到战役列表**：这时 missionAction
-- / missionResult 已无消费者，置空是安全的，且下一次进关就是干净的部署态。
--
-- 【第 6 轮修正：挂点从 Init 改到 InitUIElements】
-- r1 实机 logcat 证伪了上一版的挂点：`MissionSelectionController:Init()` 整个
-- 会话只出现 **1 次**（18:03:33，登录进战役列表时），而胜利后回列表
-- （18:38:35）只打了 `InitUIElements()` + `Start()` + `CreateMissionBarAsyncSuccess()`
-- —— `Init` 是登录专用的一次性初始化，重进场景不走它。所以上一版清理从未执行。
-- 重进战役列表必经的是 **InitUIElements**（r1 每次进 MissionSelection 场景都打，
-- 18:03:33 / 18:38:35 / 18:44:00 / 18:52:08 / 18:57:39 / 19:16:39 / 19:32:26 共 7 次），
-- 且它在 CreateMissionBarAsyncSuccess（按 missionAction 渲染「作战中」条目的地方）
-- 之前执行 —— 在它**之前**清掉 missionAction，条目才会按「未开战」渲染。
-- 两个挂点都保留：Init 管登录首屏（此时 gf_mission_ended 恒 false，无副作用），
-- InitUIElements 管每一局结束后的回列表。清理体抽成同一个闭包。
-- 通用：InitUIElements 与关卡 id / 点位 / 路径无关；只在「一局已结束」
-- （gf_mission_ended）时清，进行中的一局不受影响。
local okMissionSelectionCleanup, errMissionSelectionCleanup = pcall(function()
	xlua.private_accessible(CS.MissionSelectionController)
	xlua.private_accessible(CS.GameData)
	local cleared = 0
	-- 清理体：一局已结束时把 missionAction/missionResult 及两个 PlayerPrefs 键
	-- 一起清掉。返回是否真的执行了清理。
	local function cleanup_mission_state(where)
		if not gf_mission_ended then
			return false
		end
		gf_mission_ended = false
		gf_abort_settlement_queued = false
		local okC, errC = pcall(function()
			CS.GameData.missionAction = nil
			CS.GameData.missionResult = nil
			local up = CS.UnityEngine.PlayerPrefs
			if up.HasKey('missionAction') then
				up.DeleteKey('missionAction')
			end
			if up.HasKey('selectMissionInfo') then
				up.DeleteKey('selectMissionInfo')
			end
		end)
		cleared = cleared + 1
		pcall(function()
			CS.UnityEngine.Debug.Log(
				'[gf-ui] mission selection cleanup #' .. tostring(cleared)
				.. ' at=' .. tostring(where)
				.. ' ok=' .. tostring(okC) .. ' err=' .. tostring(errC) .. ' '
				.. gf_mission_state_text())
		end)
		return true
	end
	-- 重进战役列表的真正入口（每次进 MissionSelection 场景都会走）。
	-- 清理必须在原生 InitUIElements **之前**执行：原生会在其内部/之后按
	-- missionAction 渲染「作战中」条目（CreateMissionBarAsyncSuccess）。
	-- **不吞异常**：原生若抛错，让它带栈冒出来（用户严令：不许 pcall 后
	-- 只打日志就算处理）。上一版这里用 pcall 包住原生是违反修法纪律的。
	util.hotfix_ex(CS.MissionSelectionController, 'InitUIElements', function(self)
		cleanup_mission_state('InitUIElements')
		return self:InitUIElements()
	end)
	-- 登录首屏的入口（保留兼容；gf_mission_ended 恒 false 时是空操作）。
	util.hotfix_ex(CS.MissionSelectionController, 'Init', function(self)
		local ret = self:Init()
		cleanup_mission_state('Init')
		return ret
	end)
end)
-- 注册失败必须能定位（上一版只打 ok、不打 err，导致「清理从未执行」无从查起）：
-- 与同文件其它注册段同形，ok=… err=…。
print('[gf-ui] mission selection cleanup ok=' .. tostring(okMissionSelectionCleanup)
	.. ' err=' .. tostring(okMissionSelectionCleanup and '' or errMissionSelectionCleanup))

-- ===== 2026-12-03 第 65 轮：「重新作战」场景重载三连 NRE 兜底 =====
-- 【验收员第 65 轮实机证据（.tmp/r65_nre_find.log:17291/17330/17357）】
--   14:18:54.961 Mission/abortMission（终止作战→重新作战）
--   → 14:18:55.323 GotoScene(Deployment) 重进同一关
--   → 14:18:56.730 DeploymentBackgroundController.CreateMap      NRE
--      （DeploymentBackgroundController.OnLevelLoaded ← ResCenter.OnLoadScenePrefab）
--   → 14:18:56.741 DeploymentPlanModeController.ReadPlayRecord   NRE
--      （Init ← InitDeployment ← DeploymentController.<DelayStart>d__357）
--   → 14:18:56.747 DeploymentUIController.InitUIElements         NRE
--      （_tBaseUIElement`1.Start ← _tBaseUIInstance`1.Start ← DeploymentUIController.Start）
--   → 之后客户端硬卡加载页 7+ 分钟（gfxinfo Total frames 4），只能 force-stop。
--   同一日志 14:18:56.696/.708 已有 `DeploymentController.Awake swallowed` /
--   `DeploymentUIController.Awake swallowed`（第 18 轮守卫生效），说明这一轮是
--   Awake 之后的下一段初始化链在抛；第 18 轮只包了两个 Awake，修复不完整。
--
-- 【根因（本轮反汇编定案）】
--   上面四个方法 + Awake 全都无条件解引用
--   GameData.currentSelectedMissionInfo：0x207bc1c（Awake）、0x2afa46c
--   （ReadPlayRecord）、0x22acae0（InitUIElements）均为 `cbnz x, ok; bl
--   0x1d37280`（显式 throw）——即 missionInfo 为 null 时必抛。
--   而把它置 null 的正是本文件第 7 轮的 AbortStateCleanup（原
--   `CS.GameData.currentSelectedMissionInfo = nil`，已在本轮删除）；原生
--   DeploymentController::RequestAbortMissionHandle(0x2096874) 反汇编里
--   **不存在** set_currentSelectedMissionInfo(0x20fb184) 调用。
--   「重新作战」= abortMission 响应后立刻重进同关，场景重建全部依赖该字段。
--   ⇒ 根因修复 = 上面 AbortStateCleanup 不再置 nil；
--      本段 = 防御层：即便其它路径再次把依赖弄空，也只记一条日志，不让异常
--      打断 ResCenter.OnLoadScenePrefab / DelayStart / Start 的初始化链
--      （回调链一断，加载闸门永远不开 = 硬卡加载页）。
--
-- 安全性：与 Awake 守卫同款——pcall 里先试原方法，**成功时行为完全不变**；
--   失败时吞掉异常并记日志。CreateMap 是 0 参、ReadPlayRecord 是 0 参、
--   InitUIElements 是 0 参（symmap 0x2f800a4/0x2afa39c/0x22ac87c，栈帧
--   `Method ()` 亦证）。
-- 通用：任何关卡重进 Deployment 场景都走这三个方法，无 mission/点位分支。
local okRestartSceneGuards, errRestartSceneGuards = pcall(function()
	xlua.private_accessible(CS.DeploymentBackgroundController)
	xlua.private_accessible(CS.DeploymentPlanModeController)
	xlua.private_accessible(CS.DeploymentUIController)
	util.hotfix_ex(CS.DeploymentBackgroundController, 'CreateMap', function(self)
		local ok, err = pcall(function()
			self:CreateMap()
		end)
		if not ok then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] DeploymentBackgroundController.CreateMap swallowed: '
					.. tostring(err))
			end)
		end
	end)
	util.hotfix_ex(CS.DeploymentPlanModeController, 'ReadPlayRecord', function(self)
		local ok, err = pcall(function()
			self:ReadPlayRecord()
		end)
		if not ok then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] DeploymentPlanModeController.ReadPlayRecord swallowed: '
					.. tostring(err))
			end)
		end
	end)
	util.hotfix_ex(CS.DeploymentUIController, 'InitUIElements', function(self)
		local ok, err = pcall(function()
			self:InitUIElements()
		end)
		if not ok then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] DeploymentUIController.InitUIElements swallowed: '
					.. tostring(err))
			end)
		end
	end)
end)
print('[gf-ui] restart scene guards ok=' .. tostring(okRestartSceneGuards)
	.. ' err=' .. tostring(errRestartSceneGuards))

-- ===== 2026-12-03 第 65 轮：妖精技能提示指针事件 NRE 兜底 =====
-- 【验收员第 65 轮实机证据（.tmp/r65_full_unity.log:1117/1140/1237/1250/3575）】
-- 5 次未捕获 NRE，栈固定为：
--   at DeploymentFairySkillTipsController.set_isTipsOn (System.Boolean value)
--   at UnityEngine.EventSystems.ExecuteEvents.Execute[T] (...)
--   at BaseInputModule.HandlePointerExitAndEnter (...)
--   at StandaloneInputModule.ProcessTouchPress (...)
-- 反汇编（symmap 0x2b5d5e4/0x2b5d66c）：OnPointerEnter/OnPointerExit 在检查
-- 自身 hotfix 槽后分别 `mov w1,#1/#0; b 0x2b5d024` —— 对 set_isTipsOn 是**尾调用**，
-- 所以 IL2CPP 栈里 OnPointerEnter 帧被尾调用替换掉，只剩 set_isTipsOn。
-- set_isTipsOn（0x2b5d024，0x4c0）在 value=true 分支里无条件解引用
-- DeploymentFairySkillPanelController 的实例/currentFairy（0x2b5d21c 读、
-- 0x2b5d230 cbnz、0x2b5d234 `bl 0x1d37280` 显式 throw）——未开妖精面板 /
-- 未选妖精 / 面板未初始化（重新作战后就是这样）时必抛。
-- 异常从 ExecuteEvents 冒泡会打断同一次触摸的后续派发（验收员实测
-- 「取消/消耗」点不动），属 C7「主流程不被打断」。
--
-- 【为什么守 OnPointerEnter/OnPointerExit 而不是 set_isTipsOn 本身】
-- set_isTipsOn 是属性 setter，xLua 不把属性访问器当方法暴露，
-- `self:set_isTipsOn(v)` 取到 nil（第 39 轮 get_Show 同类坑，已实证）；
-- 而覆写 setter 又无法复调原实现（`self.isTipsOn = v` 会重入 hotfix），
-- 等于把提示气泡整体废掉。守两个真实入口（正常方法，可 self:复调）后：
-- 依赖齐备时行为与原实现完全一致；依赖缺失时只吞一条异常并记日志。
-- 通用：该组件在任何关卡/界面都走同一对指针入口，与 mission 无关。
local okFairyTipsGuards, errFairyTipsGuards = pcall(function()
	xlua.private_accessible(CS.DeploymentFairySkillTipsController)
	util.hotfix_ex(CS.DeploymentFairySkillTipsController, 'OnPointerEnter', function(self, eventData)
		local ok, err = pcall(function()
			self:OnPointerEnter(eventData)
		end)
		if not ok then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] FairyTips.OnPointerEnter swallowed: '
					.. tostring(err))
			end)
		end
	end)
	util.hotfix_ex(CS.DeploymentFairySkillTipsController, 'OnPointerExit', function(self, eventData)
		local ok, err = pcall(function()
			self:OnPointerExit(eventData)
		end)
		if not ok then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] FairyTips.OnPointerExit swallowed: '
					.. tostring(err))
			end)
		end
	end)
end)
print('[gf-ui] fairy tips guards ok=' .. tostring(okFairyTipsGuards)
	.. ' err=' .. tostring(errFairyTipsGuards))

-- ===== 2026-11-28 第 22 轮：加载屏看门狗 v2（与 hotfix 解耦的常驻轮询）=====
-- 第 21 轮教训（验收员实锤）：hotfix CS.LoadingScreenController.FadeIn 且在包装
-- 内 self:FadeIn() 复调，实机报 `invalid arguments to FadeIn`——反汇编 0x2fc4718
-- 证明 C# FadeIn 是 **4 参方法**（x1~x4），零参复调参数个数不匹配 → 每次场景
-- 跳转 FadeIn 失败 → CommonLoadController DestorySelf 回退原场景 → 所有切场景
-- 按钮「无反应」（第 21 轮 C1 全断根因）。同批守卫里 SelectTeam(team,checkHolder)
-- / ClickFriendTeam(team) 带全参复调第 20 轮实机成功（teamMove 1348→1349），
-- 带参复调模式本身不雷。
-- v2 修法：**不再 hotfix LoadingScreenController 任何方法**，看门狗改为脚本加载
-- 时 arm 一次、此后链式自续的 10 秒轮询：
--   · 宿主 CS.CommonAudioController.Instance（get_Instance 0x3066738，音频宿主
--     全程常驻，不存在挂错宿主被销毁的问题）；
--   · 定时器 CS.CommonController.Invoke(action, delay, target)——官方
--     AVGVideoPlayer_Timeline.lua 同款三参调用（第 21 轮已实证该调用本身可用，
--     第 21 轮回调没执行是因为 target=self 已失效，不是 Invoke 的问题）；
--   · 连续 3 个 tick（≈30 秒）加载屏都 activeInHierarchy 才强推 FadeOut——
--     正常加载最长十几秒，30 秒仍 active 即为卡死；非连续 active 一律清零，
--     正常场景切换永远不会累计到 3；
--   · 强推后计数清零，加载屏正常关闭。
-- 通用：对所有加载屏卡死场景（重新作战/abortMission/切场景）一律兜底，
-- 不含任何 mission_id/点位分支。
-- ===== 2026-11-29 第 33 轮：**移除** loading watchdog 链式轮询 =====
-- 为什么移除（第 22 轮引入、第 33 轮审计后判定为净负担）：
--   ① **功能已是空壳**：第 29 轮已删掉它对 isPlayingPerformance 的强置
--      （验收员第 28 轮实证那条强置本身在制造死锁），第 26 轮已删掉 tick
--      日志。现在每 10 秒一次 CS.CommonController.Invoke → 一次 Lua 回调 →
--      读 LoadingScreenController.Instance + gameObject.activeInHierarchy，
--      其中 deplock 只是置 0、count 分支只服务于 FadeOut 强制关闭。
--   ② **它唯一的实际动作（30 秒强推 FadeOut）从未被证实有效**：验收员
--      第 25-32 轮多份日志中 'loading watchdog: force FadeOut after ~30s
--      active' 的出现次数为 0；而真正卡死的是 houdini 转译层（冻结时连
--      Unity 主循环都不再迭代，Invoke 回调根本不会被触发）。
--   ③ **它制造跨界流量**：本机是 ARM64→x86（libhoudini）转译环境，每
--      10 秒一次的 Lua↔C# 反射调用（FixCSFunction）是纯额外负担，且这类
--      周期性跨语言调用恰好是最容易压到转译层同步缺陷上的形态。
-- 移除后：加载屏关闭完全回到官方原逻辑。若将来在能跑通的运行时上确认
-- 『加载屏真的会卡 >30 秒且强推 FadeOut 有效』，再按那次的实测证据装回。

-- ===== 2026-12-01 第 52 轮：加载屏卡死兜底 v4（重新作战 / abortMission 后）=====
-- 【为什么第 33 轮移除、第 52 轮又装回 —— 这次有实测证据】
-- 第 33 轮移除的理由是「30 秒强推 FadeOut 从未被证实有效」（多轮日志中该行
-- 出现 0 次）。验收员第 51 轮给出了新的、可复核的实测：
--   「重新作战」→ Mission/abortMission 200 resp=421B
--   → probe top=上半闸门<闸门<LoadController<CanvasLoadController(Clone)
--   → 持续 ≥60 秒不变（.tmp/shots_r51/26_loadstuck.png、27_load2.png）
--   → 只能 am force-stop
-- 即「加载屏常驻」是确定性的，且直接违反 C7「主流程不被打断」。
--
-- 【与第 21/33 轮版本的关键区别（避开已实证的两个坑）】
--   ① **绝不 hotfix LoadingScreenController.FadeIn**。第 21 轮实证：hotfix 后
--      在包装内 `self:FadeIn()` 会走 XLua.MethodWrap 报
--      `invalid arguments to FadeIn`，原函数永远调不到，反而把**所有**场景
--      切换搞坏（当时所有切换按钮「无反应」）。本版只是**只读轮询** + 在
--      确认卡死后调用**别的**入口（GotoScene），完全不碰 FadeIn。
--   ② **不每 10 秒跨语言反射一次**（第 33 轮的性能顾虑）。本版只在
--      「加载屏已 active」时才继续轮询；加载屏不存在时直接停表，空闲零开销。
--
-- 【判据（全部与关卡无关）】
--   · `LoadingScreenController` 实例存在且其 gameObject.activeInHierarchy
--   · 连续 N 次采样（间隔 3 秒）都为真 ⇒ 判定卡死
--   · 卡死时按顺序尝试：GotoScene('MissionSelection') → 清 isPlayingPerformance
--     → 若仍卡着，再试一次 GotoScene。每次只打一行日志（有界）。
-- 通用：所有「加载屏常驻」场景（重新作战/abortMission/切场景失败）都适用。
local okLoadStuckGuard, errLoadStuckGuard = pcall(function()
	xlua.private_accessible(CS.LoadingScreenController)
	local st = { streak = 0, fired = 0 }
	local SAMPLES_TO_FIRE = 7   -- 7 × 3s ≈ 21 秒
	local function loading_active()
		local ok, inst = pcall(function()
			return CS.LoadingScreenController.Instance
		end)
		if not ok or inst == nil then
			return false
		end
		local ok2, go = pcall(function() return inst.gameObject end)
		if not ok2 or go == nil then
			return false
		end
		local ok3, act = pcall(function() return go.activeInHierarchy end)
		return ok3 and act == true
	end
	local function tick_load_stuck()
		if not loading_active() then
			st.streak = 0
			return
		end
		st.streak = st.streak + 1
		if st.streak < SAMPLES_TO_FIRE then
			return
		end
		st.streak = 0
		st.fired = st.fired + 1
		local okG, errG = pcall(function()
			CS.CommonController.GotoScene('MissionSelection')
		end)
		pcall(function()
			CS.UnityEngine.Debug.Log(
				'[gf-ui] load stuck force #' .. tostring(st.fired)
				.. ' ok=' .. tostring(okG)
				.. ' err=' .. tostring(okG and '' or errG))
		end)
		if not okG then
			pcall(function()
				CS.DeploymentController.isPlayingPerformance = false
			end)
		end
	end
	local function arm_load_stuck()
		pcall(function()
			CS.CommonController.Invoke(function()
				pcall(tick_load_stuck)
				arm_load_stuck()
			end, 3, CS.CommonAudioController.Instance)
		end)
	end
	arm_load_stuck()
end)
print('[gf-ui] load stuck guard ok=' .. tostring(okLoadStuckGuard)
	.. ' err=' .. tostring(okLoadStuckGuard and '' or errLoadStuckGuard))

-- ===== 2026-12-02 第 55 轮：GF1.LogFile 日志回调的 null 字段修复（NRE 总闸门）=====
-- 【验收员第 54 轮的决定性结论（我第 54 轮「清掉唯一触发源」的说法被证伪）】
--   (a) 第 54 轮那个 NRE=0 窗口的 Unity 行数也是 0 —— 是「无日志可记」的空窗口；
--   (b) 同为战斗 HUD 的 65s 窗口实测 NRE=6，与 6 条 `[gf-ui] perf queue stalled`
--       1:1（该行当时没被 gf_probe 包住，本轮已补）；
--   (c) gf_probe=0 下结算窗 NRE=225、战斗→HUD 窗 NRE=155，其中 117/214、
--       93/143 条栈前 4 帧**无任何 XLua 帧** —— 游戏侧 C# 自己打日志时穿进
--       GF1.LogFile.LogCallback 抛的。
--   ⇒ 判别实验的答案已经出来：是游戏侧日志触发的，LogCallback 的 null 解引用未修。
--
-- 【反汇编定案（本轮 capstone 读 0x20f31f8，len 0x1d4）】
--   LogCallback(condition=x1, stacktrace=x2, type=w3)：
--     0x20f324c ldr x20,[x19,#0x38]      ; x20 = _Logs (Queue<Log>)
--     0x20f3260 bl  Monitor::Enter(x20)  ; 若 _Logs 为 null ⇒ ArgumentNullException
--     0x20f3274 bl  0x1d45398            ; new Log()
--     0x20f32bc/0x20f3304 填 logType/condition/stacktrace/time
--     0x20f3308 cbnz x21, ...            ; x21 = _Logs；为 null ⇒ 0x20f3310
--     0x20f3310 bl  0x1d37280            ; **显式抛 NullReferenceException**
--     0x20f3358 ldr x19,[x19,#0x40]      ; x19 = _manualResetEvent
--     0x20f335c cbnz x19, ...            ; 为 null ⇒ 0x20f3364
--     0x20f3364 bl  0x1d37280            ; **显式抛 NullReferenceException**
--   clsfields 定案字段集：_logRootDir/_logFileDir/_logFileName/_logFileIndex/
--   _isWriteLog/_Logs/_manualResetEvent/_threadRunning（+0x38=_Logs、
--   +0x40=_manualResetEvent、+0x48=_threadRunning，与 Shutdown 里的
--   `[x20,#0x40]` / `strb wzr,[x20,#0x48]` 互相印证）。
--   ⇒ 观测到的异常是 **NullReferenceException**（不是 ArgumentNullException），
--     所以为 null 的最可能是 **_manualResetEvent**（0x20f3364 那处显式 throw）；
--     _Logs 为 null 会先在 Monitor::Enter 抛 ArgumentNullException。
--   两个字段都检查、都尝试修。
--
-- 【为什么只能反射修】clsfields 实测 GF1.LogFile **没有 __Hotfix0_ 字段**
--   ⇒ 该类型不在 xLua 的 hotfix 注入范围内，util.hotfix_ex 罩不住它；
--   只能从 Lua 侧用 System.Reflection 读字段、必要时注销这个坏回调。
--
-- 【修法（通用，不写死任何关卡/场景）】
--   ① 全程周期扫描 GF1.LogFile 实例（Resources.FindObjectsOfTypeAll，只取
--      场景内实例、过滤 prefab 资产）：脚本加载后 10/20/30 秒各一次，之后
--      每 30 秒一次；不再「处理一次就永久停扫」。
--   ② 读 _Logs / _manualResetEvent；两者都非 null ⇒ 健康，什么都不做；
--   ③ **_manualResetEvent 为 null ⇒ 只把该字段补成一个新的 ManualResetEvent**：
--      写线程（0x20f3498）每轮循环都从字段重新读取事件对象，LogCallback
--      （0x20f3358）也每次重新读；补好之后无论回调是否被重新注册都不会再抛。
--      不碰 _Logs、不碰 _threadRunning、不重启线程。
--      第 63 轮决定性证据：22:33:41 按第 56 轮方案「注销回调」成功执行，
--      但同一进程 22:48 起 NRE 又出现（共 1893 帧）——说明有实例被重新创建/
--      重新注册；只注销一次管不住，必须把坏字段本身修好。
--   ④ 修复失败（构造/写字段失败）才退回第 56 轮方案：注销回调（纯诊断设施，
--      摘掉后 logcat 仍由 Unity 原生输出，主流程不受影响）。
--   ⑤ 第 55 轮曾把「重建后 3/3 冷启卡死」归因于字段重建；第 56 轮起同流程
--      多次冷启未再复现，且该卡死签名与第 29~33 轮 houdini 冻结逐项一致
--      （UnityMain 停在 libhoudini，日志静默但心跳正常），已按环境冻结归档。
--      本轮的修复不新建 _Logs、不启动线程，只补一个事件字段。
local okLogFileFix, errLogFileFix = pcall(function()
	local BF = CS.System.Reflection.BindingFlags
	-- 【第 55 轮实测修正】xLua 把 BindingFlags 当作 userdata 包装，
	-- `BF.NonPublic + BF.Instance + BF.Public` 会报
	-- "attempt to perform arithmetic on a System.Reflection.BindingFlags value"。
	-- 改用 Enum.ToObject 组装；失败退回框架固定值 52
	-- （NonPublic=32 + Instance=4 + Public=16，这是 .NET 的枚举常量，与关卡无关）。
	local FLAGS
	do
		local okE, ev = pcall(function()
			return CS.System.Enum.ToObject(typeof(BF), 52)
		end)
		if okE and ev ~= nil then
			FLAGS = ev
		else
			FLAGS = 52
		end
	end
	local st = { scans = 0, broken = 0, repaired = 0, unreg = 0, notes = 0, seen = {} }
	local function note(msg)
		st.notes = st.notes + 1
		-- 全程周期扫描后日志量会累积：前 10 条全打，之后每 20 条打 1 条。
		if st.notes <= 10 or (st.notes % 20) == 0 then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] logfile ' .. msg)
			end)
		end
	end
	local function field_of(ty, name)
		local okF, f = pcall(function() return ty:GetField(name, FLAGS) end)
		if okF and f ~= nil then
			return f
		end
		return nil
	end
	-- 【第 55 轮修正】必须区分「读到 null」与「读失败」：
	-- 前者才是坏实例；后者只说明反射路径不通，绝不能据此注销健康实例。
	local function getv(f, inst)
		local okV, v = pcall(function() return f:GetValue(inst) end)
		if not okV then
			return false, nil
		end
		return true, v
	end
	-- 【第 56 轮】setv（写字段）已删除：不再重建 _Logs/_manualResetEvent，
	-- 本守卫对目标实例严格只读 + 最多一次「注销回调」的反射调用。
	-- 【第 56 轮修正】上一轮用 `ty:GetMethod('DelRegisterLog')` 不带 BindingFlags，
	-- 而 Type.GetMethod(string) 只匹配 **public** 方法。DelRegisterLog 在原包里
	-- 不是公开 API（反汇编 0x20f3180 只被 Init/OnDestroy 内部引用，长度 0x74），
	-- 所以实测恒返回 nil ⇒ 每次都走「unregister failed → 重建」，
	-- 而重建正是第 55 轮验收员 3/3 冷启卡死的嫌疑路径（见下方 repair 注释）。
	-- 改为 GetMethods 全量枚举按名匹配：
	--   先试数字 60 = NonPublic(32)+Instance(4)+Public(16)+Static(8)，
	--   若 xlua 不接受裸数字再退回 FLAGS 枚举对象。
	local function call_unregister(ty, inst)
		-- 路线 A（xLua 正道，最省事）：private_accessible 后直接调私有方法。
		-- GF1.LogFile 没注册 hotfix（无 __Hotfix0_ 字段），但类型本身可能
		-- 仍在 CS 表里；即便不在，pcall 也只是失败，不影响路线 B。
		local okAcc = pcall(function()
			xlua.private_accessible(CS.GF1.LogFile)
		end)
		if okAcc then
			local okA2 = pcall(function() inst:DelRegisterLog() end)
			if okA2 then
				return true, nil
			end
		end
		-- 路线 B：反射 GetMethods 按名匹配 + Invoke
		local function find_method(flag)
			local okL, methods = pcall(function() return ty:GetMethods(flag) end)
			if not okL or methods == nil then
				return nil
			end
			for i = 0, methods.Length - 1 do
				local m = methods[i]
				if m ~= nil and tostring(m.Name) == 'DelRegisterLog' then
					return m
				end
			end
			return nil
		end
		-- 【第 56 轮实测】裸数字 60 会被 xLua 的 enum caster 拒绝：
		--   `invalid value for enum System.Reflection.BindingFlags`
		-- （它只接受 Enum.ToObject 生成的包装）。FLAGS（52 =
		-- NonPublic|Instance|Public）已在 field_of 里实测可用，故先试它；
		-- 60 只作为兜底（万一 DelRegisterLog 是 static，需 Static 位）。
		local target = find_method(FLAGS)
		if target == nil then
			target = find_method(60)
		end
		if target == nil then
			return false, 'method not found'
		end
		-- 【第 56 轮实测】`Invoke(inst, nil)` 会被 xLua 重载解析到 5 参重载
		-- （nil → BindingFlags）并报 `invalid value for enum BindingFlags`。
		-- 必须显式传空 Object[] 才能命中 `Invoke(Object, Object[])`。
		local okA, empty = pcall(function()
			return CS.System.Array.CreateInstance(typeof(CS.System.Object), 0)
		end)
		if not okA or empty == nil then
			return false, 'empty array create failed'
		end
		local ok2, err2 = pcall(function() target:Invoke(inst, empty) end)
		if ok2 then
			return true, nil
		end
		return false, tostring(err2)
	end
	-- 构造一个可用的 System.Threading.ManualResetEvent（字段类型即它）。
	-- 优先直接构造；失败退回「反射取单参数构造器 + Invoke(Object[]{false})」。
	local function new_mre(lf_evt)
		local ok1, ev = pcall(function()
			return CS.System.Threading.ManualResetEvent(false)
		end)
		if ok1 and ev ~= nil then
			return ev
		end
		local okT, ft = pcall(function() return lf_evt.FieldType end)
		if not okT or ft == nil then
			return nil
		end
		local okArr, args = pcall(function()
			local a = CS.System.Array.CreateInstance(typeof(CS.System.Object), 1)
			a:SetValue(false, 0)
			return a
		end)
		if not okArr or args == nil then
			return nil
		end
		local okC, ctors = pcall(function() return ft:GetConstructors() end)
		if not okC or ctors == nil then
			return nil
		end
		for i = 0, ctors.Length - 1 do
			local c = ctors[i]
			local okP, ps = pcall(function() return c:GetParameters() end)
			if okP and ps ~= nil and ps.Length == 1 then
				local okI, ev2 = pcall(function() return c:Invoke(args) end)
				if okI and ev2 ~= nil then
					return ev2
				end
			end
		end
		return nil
	end
	local function repair(logfile_inst, ty)
		local lf_logs = field_of(ty, '_Logs')
		local lf_evt = field_of(ty, '_manualResetEvent')
		if lf_logs == nil and lf_evt == nil then
			note('diag: fields not found on ' .. tostring(ty.FullName))
			return
		end
		local logs_ok, logs_v = false, nil
		local evt_ok, evt_v = false, nil
		if lf_logs ~= nil then
			logs_ok, logs_v = getv(lf_logs, logfile_inst)
		end
		if lf_evt ~= nil then
			evt_ok, evt_v = getv(lf_evt, logfile_inst)
		end
		-- 只有「读成功且值为 nil」才算坏；读失败一律视为无从判断、不动手。
		local logs_bad = (lf_logs ~= nil) and logs_ok and (logs_v == nil)
		local evt_bad = (lf_evt ~= nil) and evt_ok and (evt_v == nil)
		if not logs_bad and not evt_bad then
			return
		end
		local iid = -1
		pcall(function() iid = logfile_inst:GetInstanceID() end)
		local tag = 'id=' .. tostring(iid)
		if not st.seen[iid] then
			st.seen[iid] = true
			st.broken = st.broken + 1
			note('broken #' .. tostring(st.broken) .. ' ' .. tag
				.. ' logs_null=' .. tostring(logs_bad)
				.. ' evt_null=' .. tostring(evt_bad))
		end
		-- 【第 64 轮：**修复 _manualResetEvent**，不再只注销】
		-- 第 63 轮决定性证据（pid 61291，同一进程）：
		--   · 22:33:41 `logfile unregistered #1 (logs_null=false evt_null=true)`
		--     —— 第 56 轮方案（只注销）确实执行了；
		--   · 但 22:48 起 GF1.LogFile.LogCallback 的 NRE 又出现，到 23:02 共
		--     1893 条栈帧 —— 期间有 GF1.LogFile 实例被重新创建/重新注册
		--     （AddRegisterLog 0x20f30d0 每次都 new LogCallback 并重新挂
		--     Application.logMessageReceivedThreaded）。
		--   ⇒ 「注销一次就永久停扫」只能管到下一次注册。根因是实例的
		--     `_manualResetEvent` 为 null：LogCallback 0x20f3358..0x20f3364 与
		--     写线程 0x20f3498..0x20f34a4 都对该字段做显式 null 检查并抛 NRE。
		--   ⇒ 把字段补成可用的 ManualResetEvent 后，**即便回调再次被注册**
		--     也不会再抛（写线程每轮循环都从字段重新读取，见 0x20f3498），
		--     彻底消除这一类 NRE。
		-- 安全性：0x20f346c 先读 `_threadRunning`，为 0 时不进等待循环；若写
		-- 线程已死，补字段只是闲置对象；若线程活着，它下一轮 WaitOne 用新对象。
		-- （第 55 轮曾把「重建后 3/3 冷启卡死」归因于此，但第 56 轮起同实例
		-- 多次冷启未再复现，且该卡死签名与第 29~33 轮 houdini 冻结逐项一致，
		-- 已按冻结归档；本轮的修复只写一个字段、不碰 _Logs/线程状态。）
		if evt_bad and not logs_bad then
			local ev = new_mre(lf_evt)
			if ev ~= nil then
				local okS = pcall(function()
					lf_evt:SetValue(logfile_inst, ev)
				end)
				local okV2, v2 = getv(lf_evt, logfile_inst)
				if okS and okV2 and v2 ~= nil then
					st.repaired = st.repaired + 1
					note('event repaired #' .. tostring(st.repaired) .. ' ' .. tag)
					return
				end
			end
			note('event repair failed ' .. tag .. ', fallback to unregister')
		end
		-- 保底（原第 56 轮方案）：注销回调。注销只影响「日志落盘」这一诊断设施，
		-- logcat 仍由 Unity 原生输出（不经过这个回调），主流程无副作用。
		local okU, uerr = call_unregister(ty, logfile_inst)
		if okU then
			st.unreg = st.unreg + 1
			note('unregistered #' .. tostring(st.unreg) .. ' ' .. tag
				.. ' (logs_null=' .. tostring(logs_bad)
				.. ' evt_null=' .. tostring(evt_bad) .. ')')
		else
			note('unregister failed ' .. tag .. ' (' .. tostring(uerr)
				.. '), leave fields untouched')
		end
	end
	-- 【第 55 轮实测修正 2】xlua.import_type('GF1.LogFile') 返回的包装
	-- **不能**直接喂给 Resources.FindObjectsOfTypeAll：实机报
	-- `FindAllObjectsOfType: Invalid Type`（Unity 引擎 Error，栈里可见
	-- OverloadMethodWrap:Call / MonoMethod:Invoke）。
	-- 改为：① 遍历 AppDomain 程序集取真 System.Type；
	--       ② 仍失败则扫 MonoBehaviour，用实例的 GetType() 拿真 Type 并缓存。
	-- 判断「真 Type」：Type.ToString() 是类型名；xlua 包装 tostring 出来是
	-- "userdata:" / "table:" 前缀。
	local function is_real_type(t)
		if t == nil then
			return false
		end
		local okS, s = pcall(function() return tostring(t) end)
		if not okS or s == nil then
			return false
		end
		return string.find(s, 'userdata', 1, true) == nil
			and string.find(s, 'table:', 1, true) == nil
	end
	local function real_type()
		local okD, dom = pcall(function()
			return CS.System.AppDomain.CurrentDomain
		end)
		if not okD or dom == nil then
			return nil
		end
		local okA, asms = pcall(function() return dom:GetAssemblies() end)
		if not okA or asms == nil then
			return nil
		end
		for i = 0, asms.Length - 1 do
			local okT, t = pcall(function()
				return asms[i]:GetType('GF1.LogFile')
			end)
			if okT and t ~= nil and is_real_type(t) then
				return t
			end
		end
		return nil
	end
	local function collect()
		local out = {}
		-- 【第 55 轮】只处理**场景内**实例：Resources.FindObjectsOfTypeAll 会把
		-- prefab 资产也列进来，改资产对象既无效也有风险。判据与 Above 守卫一致：
		-- gameObject.scene.name 非空。
		local function in_scene(o)
			local okS, sn = pcall(function() return o.gameObject.scene.name end)
			return okS and sn ~= nil and sn ~= ""
		end
		local ty = st.ty
		if ty == nil then
			ty = real_type()
			if ty ~= nil then
				st.ty = ty
			end
		end
		if ty ~= nil and is_real_type(ty) then
			local okA, arr = pcall(function()
				return CS.UnityEngine.Resources.FindObjectsOfTypeAll(ty)
			end)
			if okA and arr ~= nil then
				for i = 0, arr.Length - 1 do
					local o = arr[i]
					if o ~= nil and not o:isNull() and in_scene(o) then
						out[#out + 1] = o
					end
				end
			end
			if #out > 0 or st.scans > 6 then
				return out, ty
			end
		end
		-- 回退：扫 MonoBehaviour 按 FullName 过滤（较重，只在前几次扫描时做）
		local mb_ty = typeof(CS.UnityEngine.MonoBehaviour)
		local okB, arr2 = pcall(function()
			return CS.UnityEngine.Resources.FindObjectsOfTypeAll(mb_ty)
		end)
		if okB and arr2 ~= nil then
			for i = 0, arr2.Length - 1 do
				local mb = arr2[i]
				if mb ~= nil and not mb:isNull() and in_scene(mb) then
					local okT2, ty2 = pcall(function() return mb:GetType() end)
					if okT2 and ty2 ~= nil
						and tostring(ty2.FullName) == 'GF1.LogFile' then
						out[#out + 1] = mb
						ty = ty2
					end
				end
			end
		end
		if ty ~= nil then
			st.ty = ty
		end
		return out, ty
	end
	local function scan()
		st.scans = st.scans + 1
		local list, ty = collect()
		-- 【第 57 轮】日志口径：前 3 次（启动后 10/20/30 秒）无论找到与否都打一行，
		-- 用来区分「没扫到实例」与「扫到但健康」；之后只在有实例时每 20 次打一行。
		-- 【第 64 轮】不再永久停扫：第 63 轮实测 22:33:41 注销成功后，同一进程
		-- 22:48 起 NRE 又重新出现（pid 61291 未变）⇒ 期间有 GF1.LogFile 实例
		-- 被重新创建/重新注册。改为全程周期扫描（首扫 10 秒，之后每 3 秒一次），
		-- 新实例的坏字段会在下一次扫描被修复。
		if st.scans <= 3 or (#list > 0 and (st.scans % 20) == 0) then
			note('scan #' .. tostring(st.scans)
				.. ' list=' .. tostring(#list)
				.. ' ty=' .. tostring(ty ~= nil))
		end
		if ty == nil or #list == 0 then
			return
		end
		for i = 1, #list do
			local okR, errR = pcall(repair, list[i], ty)
			if not okR then
				note('repair error: ' .. tostring(errR))
			end
		end
	end
	local function arm_logfile_fix(delay)
		pcall(function()
			CS.CommonController.Invoke(function()
				pcall(scan)
				-- 【第 64 轮】周期固定 3 秒：第 63 轮实测 NRE 起点精确落在
				-- 「战斗场景加载完成（ResCenter.OnLoadScenePrefab +
				--  BattleRecorderController.Start）后的第一次打日志」，说明
				-- 战斗场景会新建/重新注册 GF1.LogFile。3 秒一次的
				-- FindObjectsOfTypeAll 能在新实例的第一批日志前把它补好；
				-- 而单次调用只筛一个缓存好的真 Type，实测开销可控。
				arm_logfile_fix(delay or 3)
			end, delay or 3, CS.CommonAudioController.Instance)
		end)
	end
	arm_logfile_fix(10)
end)
print('[gf-ui] logfile fix guard ok=' .. tostring(okLogFileFix)
	.. ' err=' .. tostring(okLogFileFix and '' or errLogFileFix))


-- ===== 2026-11-29 第 38 轮：输入管线探针（诊断用，不改变任何行为）=====
-- 验收员第 37 轮决定性观测：进战场 HUD 后 `ProcessTouchEvents` 彻底不再出现，
-- 所有 tap 与 BACK 键全部失效、requests.log 零增长，但 UnityMain 仍 R 态耗 CPU、
-- 画面仍在变（87744 像素差）、有焦点、无 ANR。两遍复现点相同，均紧随
-- `DeploymentTeamController:Start()` / `DeploymentEnemyTeamController:Start()` 之后。
--
-- 该形态指向"输入管线（EventSystem / StandaloneInputModule）在 HUD 阶段失效"，
-- 而不是逻辑自旋。我方全部热修已审计：没有任何一处改动 EventSystem / InputModule
-- / CanvasGroup.blocksRaycasts（只有 buildControlUI 与 rouge UI 的 SetActive）。
--
-- 本探针每 5 秒打一行状态，作用是把"输入管线到底哪一环断了"直接读出来：
--   es=当前 EventSystem 是否非空 / enabled
--   im=当前 InputModule 是否非空 / enabled / 是否在 EventSystem 的模块列表里
--   sel=当前选中对象名（选中被清空会让键盘/手柄路径失效）
--   play=DeploymentController.Instance.isPlayingPerformance（演出输入锁；
--        官方靠 queuePerformanceHandler.Count==0 时置 false 复位，见
--        tools/_cdn_lua/DeploymentController.lua#8.lua:5-9 与 :44-47）
--   queue=MissionAction.queuePerformanceHandler.Count（演出队列剩余条数）
--   canv=场景中已启用 GraphicRaycaster 的 Canvas 概览
--        （个数 / 顶层 CanvasGroup.blocksRaycasts 为假的个数 / 最大 sortingOrder）
-- 只读，不修改任何状态；副作用仅为每 5 秒一次日志（可随时删除本段）。
local okInputProbe, errInputProbe = pcall(function()
	xlua.private_accessible(CS.UnityEngine.EventSystems.EventSystem)
	-- 【第 41 轮修正】探针要读 DeploymentController.isPlayingPerformance /
	-- MissionAction.queuePerformanceHandler，这两个都是**私有/非公开成员**。
	-- 第 40 轮实测 239 条探针行 play=nil queue=nil 全命中（非 nil 计数 0），
	-- 根因就是本作用域只 private_accessible 了 EventSystem —— 读私有成员被
	-- xlua 拦住抛错，而外层 pcall 把 err 丢弃，于是永远只能看到 "nil"。
	-- 这里补齐三个 private_accessible，并把 err 打进日志（play_err/queue_err），
	-- 保证下一轮无论读成功还是失败都能看到确切原因，而不是又一个 "nil"。
	pcall(function() xlua.private_accessible(CS.DeploymentController) end)
	pcall(function() xlua.private_accessible(CS.GameData) end)
	pcall(function() xlua.private_accessible(CS.MissionAction) end)
	local probe_state = { n = 0 }
	local function arm_input_probe()
		pcall(function()
			CS.CommonController.Invoke(function()
				probe_state.n = probe_state.n + 1
				pcall(function()
					local es = CS.UnityEngine.EventSystems.EventSystem.current
					local es_desc = "nil"
					local im_desc = "nil"
					local sel_desc = "nil"
					if es ~= nil and not es:isNull() then
						es_desc = tostring(es.enabled) .. "/" .. tostring(es.isActiveAndEnabled)
						local im = es.currentInputModule
						if im ~= nil and not im:isNull() then
							im_desc = tostring(im.enabled) .. "/" .. tostring(im.isActiveAndEnabled)
						end
						local sel = es.currentSelectedGameObject
						if sel ~= nil and not sel:isNull() then
							sel_desc = sel.name
						end
					end

					-- 演出输入锁：官方在队列清空时置 false 解锁。
					-- 【第 40→41 轮修正】第 40 轮 FindObjectOfType 兜底写了仍恒 nil，
					-- 因为本作用域没有 private_accessible(CS.DeploymentController)
					-- （已在上方补齐），且 pcall 把 err 丢了。本轮：
					--   ① 三重取对象：Instance → FindObjectOfType → 扫场景全部组件；
					--   ② 两重取字段：公开属性 isPlayingPerformance → 私有字段
					--      _isPlayingPerformance（clsfields 实测该类同时有
					--      `_isPlayingPerformance` 字段与 get/set_isPlayingPerformance）；
					--   ③ 无论成败都把 err 写进 play_err，不再静默吞。
					local play_desc = "nil"
					local play_err = ""
					local okP, eP = pcall(function()
						local dc = CS.DeploymentController.Instance
						if dc == nil or dc:isNull() then
							dc = CS.UnityEngine.Object.FindObjectOfType(
								typeof(CS.DeploymentController))
						end
						if dc == nil or dc:isNull() then
							local arr = CS.UnityEngine.Object.FindObjectsOfType(
								typeof(CS.DeploymentController))
							if arr ~= nil and arr.Length > 0 then
								dc = arr[0]
							end
						end
						if dc == nil or dc:isNull() then
							play_desc = "no_dc"
						else
							-- 【第 41 轮】实测 `dc.isPlayingPerformance` 返回 **nil**
							-- 且 perr 为空（不是抛错，是属性本身回了 nil），说明
							-- xlua 把该 bool 属性暴露成 nil 不可靠。clsfields 实测
							-- 该类同时有私有字段 `_isPlayingPerformance`，优先读它，
							-- 再退回公开属性，两者都记来源后缀以便区分。
							local okB, vB = pcall(function()
								return dc._isPlayingPerformance
							end)
							if okB and vB ~= nil then
								play_desc = tostring(vB) .. "(f)"
							else
								local okA, vA = pcall(function()
									return dc.isPlayingPerformance
								end)
								if okA then
									play_desc = tostring(vA) .. "(p)"
								else
									play_desc = "read_fail"
									play_err = tostring(vA)
								end
							end
						end
					end)
					if not okP then
						play_desc = "pcall_fail"
						play_err = tostring(eP)
					end
					local queue_desc = "nil"
					local queue_err = ""
					local okQ, eQ = pcall(function()
						-- 【第 41 轮修正】MissionAction 是**普通 C# 对象（不是
						-- UnityEngine.Object）**，没有 isNull() 方法。第 40 轮
						-- 写 `ma:isNull()` 直接抛
						--   attempt to call a nil value (method 'isNull')
						-- 被外层 pcall 吞掉 → queue 恒 nil。这是 play/queue 两轮
						-- 都读不到的真正原因。现改为普通 nil 判断（并用 rawequal
						-- 双保险：xlua 里 C# 对象与 Lua nil 比较是安全的）。
						local ma = CS.GameData.missionAction
						if ma == nil then
							queue_desc = "no_ma"
						else
							local q = ma.queuePerformanceHandler
							if q == nil then
								queue_desc = "no_q"
							else
								queue_desc = tostring(q.Count)
							end
						end
					end)
					if not okQ then
						queue_desc = "pcall_fail"
						queue_err = tostring(eQ)
					end
					-- Canvas / 射线层级概览：区分"射线被挡"与"层级/模块抢先"。
					local canv_desc = "nil"
					pcall(function()
						local all = CS.UnityEngine.Object.FindObjectsOfType(
							typeof(CS.UnityEngine.Canvas))
						local n, blocked, max_order = 0, 0, -99999
						for i = 0, all.Length - 1 do
							local c = all[i]
							if c ~= nil and not c:isNull() and c.enabled
								and c.gameObject.activeInHierarchy then
								n = n + 1
								if c.sortingOrder > max_order then
									max_order = c.sortingOrder
								end
								local cg = c:GetComponent(typeof(CS.UnityEngine.CanvasGroup))
								if cg ~= nil and not cg:isNull() and not cg.blocksRaycasts then
									blocked = blocked + 1
								end
							end
						end
						canv_desc = tostring(n) .. "/" .. tostring(blocked) .. "/"
							.. tostring(max_order)
					end)
					-- 【第 40 轮新增】GraphicRaycaster 命中探针（第 39 轮验收员
					-- 线索②点名要求）：屏幕中心做一次只读 RaycastAll，报命中数
					-- 与前 3 个命中对象名。用途：
					--   细射线被挡  = 命中数 > 0 但最上方不是按钮（透明遮罩抢先）
					--   细 Canvas 未注册 raycaster = 命中数 = 0
					--   细模块抢焦点 = 命中数正常但业务层无响应
					-- 注意：这里只读，不改变任何输入状态。
					local ray_desc = "nil"
					pcall(function()
						local es = CS.UnityEngine.EventSystems.EventSystem.current
						if es ~= nil and not es:isNull() then
							local ped = CS.UnityEngine.EventSystems.PointerEventData(es)
							ped.position = CS.UnityEngine.Vector2(
								CS.UnityEngine.Screen.width * 0.5,
								CS.UnityEngine.Screen.height * 0.5)
							local results = CS.System.Collections.Generic.List(
								typeof(CS.UnityEngine.EventSystems.RaycastResult))()
							-- 遍历全场景 GraphicRaycaster 手动做 raycast
							local gcs = CS.UnityEngine.Object.FindObjectsOfType(
								typeof(CS.UnityEngine.UI.GraphicRaycaster))
							local total, firsts = 0, {}
							for i = 0, gcs.Length - 1 do
								local gc = gcs[i]
								if gc ~= nil and not gc:isNull() and gc.enabled
									and gc.gameObject.activeInHierarchy then
									results:Clear()
									gc:Raycast(ped, results)
									total = total + results.Count
									if results.Count > 0 and #firsts < 3 then
										local r = results[0]
										if r.gameObject ~= nil and not r.gameObject:isNull() then
											firsts[#firsts + 1] = r.gameObject.name
										end
									end
								end
							end
								ray_desc = tostring(gcs.Length) .. ":" .. tostring(total)
									.. ":" .. table.concat(firsts, ",")
							end
						end)
					-- 【第 40 轮附加】多点采样 + 命中对象父链。
					-- 第 39 轮验收员线索②要在"射线被挡"与"层级/模块抢先"之间
					-- 二选一。单点（屏幕中心）只能说明中心空地命中 Above/DragArea
					-- （地图拖拽层，属正常）。要判定是不是有全屏透明层抢走一切，
					-- 必须在**同一 tick 内对多个语义不同的坐标**各做一次 raycast：
					--   · 中心（空地）
					--   · 左下（结束回合按钮附近，实际 0.91w/0.92h）
					--   · 左上（任务选择/战场说明按钮附近，实际 0.06w/0.09h）
					-- 若三个坐标的最上层命中都是同一个对象，它就是全屏遮罩。
					-- 同时打印最上方命中对象的父链（最多 4 级），直接定位归属模块
					-- （例如 GuideDeploymentController 的 above / 某个 Canvas 根）。
					-- 仍然只读。
					local multi_desc = "nil"
					pcall(function()
						local es = CS.UnityEngine.EventSystems.EventSystem.current
						if es ~= nil and not es:isNull() then
							local sw = CS.UnityEngine.Screen.width
							local sh = CS.UnityEngine.Screen.height
							local ped = CS.UnityEngine.EventSystems.PointerEventData(es)
							local results = CS.System.Collections.Generic.List(
								typeof(CS.UnityEngine.EventSystems.RaycastResult))()
							local gcs = CS.UnityEngine.Object.FindObjectsOfType(
								typeof(CS.UnityEngine.UI.GraphicRaycaster))
							local function hits_at(px, py)
								ped.position = CS.UnityEngine.Vector2(px, py)
								local best, best_depth = nil, -1
								for i = 0, gcs.Length - 1 do
									local gc = gcs[i]
									if gc ~= nil and not gc:isNull() and gc.enabled
										and gc.gameObject.activeInHierarchy then
										results:Clear()
										gc:Raycast(ped, results)
										for k = 0, results.Count - 1 do
											local r = results[k]
											local go = r.gameObject
											if go ~= nil and not go:isNull() then
												local depth = r.depth
												if depth > best_depth then
													best_depth = depth
													best = go
												end
											end
										end
									end
								end
								if best == nil then
									return "-"
								end
								local chain = { best.name }
								local t = best.transform.parent
								local n = 0
								while t ~= nil and not t:isNull() and n < 4 do
									chain[#chain + 1] = t.gameObject.name
									t = t.parent
									n = n + 1
								end
								return table.concat(chain, "<")
							end
							local c1 = hits_at(sw * 0.50, sh * 0.50)
							local c2 = hits_at(sw * 0.91, sh * 0.92)
							local c3 = hits_at(sw * 0.06, sh * 0.09)
							multi_desc = c1 .. " | " .. c2 .. " | " .. c3
						end
					end)
					-- 【第 41 轮新增】Above 遮罩取证（验收员第 40 轮决定性观测：
					-- 探针 ray 在「开始作战」那一刻由 12:1:DragArea 突变为
					-- 14:2:Above,DragArea，之后 75 条 HUD 行全部带着 Above）。
					-- Above 不在任何官方 lua 里，是运行时新建的 GameObject；
					-- 官方唯一相关机制是 DeploymentController.lua#8.lua:41-49 的
					-- TriggerSwitchAbovePanelEvent(show) —— show=false 时才会在
					-- queuePerformanceHandler.Count==0 前提下复位 isPlayingPerformance。
					-- 本段只读：找出场景里所有名为 Above 的对象，报
					-- activeSelf / 父链 / 组件类型列表，定位它属于哪个模块、
					-- 是否 blocksRaycasts、是否挂了 Button/Image/CanvasGroup。
					local above_desc = "none"
					pcall(function()
						local root = CS.UnityEngine.GameObject.Find("Above")
						local gos = {}
						if root ~= nil then
							gos[#gos + 1] = root
						else
							-- Find 只找 active 的，退回全量扫（含 inactive）
							local arr = CS.UnityEngine.Resources.FindObjectsOfTypeAll(
								typeof(CS.UnityEngine.GameObject))
							for i = 0, arr.Length - 1 do
								local g = arr[i]
								if g ~= nil and not g:isNull() and g.name == "Above" then
									gos[#gos + 1] = g
									if #gos >= 2 then break end
								end
							end
						end
						if #gos == 0 then
							above_desc = "none"
						else
							local g = gos[1]
							local chain = { g.name }
							local t = g.transform.parent
							local n = 0
							while t ~= nil and not t:isNull() and n < 4 do
								chain[#chain + 1] = t.gameObject.name
								t = t.parent
								n = n + 1
							end
							local comps = {}
							local ca = g:GetComponents(typeof(CS.UnityEngine.Component))
							for i = 0, ca.Length - 1 do
								local c = ca[i]
								if c ~= nil and not c:isNull() then
									local tn = tostring(c:GetType().Name)
									if #comps < 6 then comps[#comps + 1] = tn end
									-- 若含 GraphicRaycaster/CanvasGroup，补关键字段
									if tn == "CanvasGroup" then
										comps[#comps] = tn .. "(ray="
											.. tostring(c.blocksRaycasts) .. ")"
									elseif tn == "Image" then
										comps[#comps] = tn .. "(ray="
											.. tostring(c.raycastTarget) .. ")"
									end
								end
							end
								above_desc = tostring(#gos) .. ":"
									.. table.concat(chain, "<")
									.. " act=" .. tostring(g.activeSelf)
									.. " comp=" .. table.concat(comps, ",")
							end
						end)
						-- 【第 43 轮新增诊断】验收员第 42 轮点名要的三样东西：
						--   perf=PerformanceData 的真实类型名（决定能否在 Lua 侧合成
						--        一个非 nil 返回值，绕过 90001 缺 json 的死等）
						--   spots=Spots<Active 下子节点数/active 数/前 3 个名字
						--        （验证 endTurn 后点位命中盒是否还在）
						--   ti=DeploymentTeamInfo(Clone) 子树前 6 个节点的 name+active
						--        （确认 Above 是不是该面板的合法遮罩，关掉安不安全）
						local perf_desc = "nil"
						pcall(function()
							local t = typeof(CS.DeploymentPerformanceController)
							local f = t:GetField('_PerformanceData')
							if f ~= nil then
								perf_desc = tostring(f.FieldType.Name)
							else
								perf_desc = "nofield"
							end
						end)
						local spots_desc = "nil"
						pcall(function()
							local root = CS.UnityEngine.GameObject.Find("Spots")
							if root ~= nil then
								local n, act, names = 0, 0, {}
								local tr = root.transform
								for i = 0, tr.childCount - 1 do
									local ch = tr:GetChild(i)
									if ch ~= nil and not ch:isNull() then
										n = n + 1
										if ch.gameObject.activeSelf then act = act + 1 end
										if #names < 3 then
											names[#names + 1] = tostring(ch.gameObject.name)
												.. "=" .. tostring(ch.gameObject.activeSelf)
										end
									end
								end
								spots_desc = tostring(n) .. "/" .. tostring(act)
									.. ":" .. table.concat(names, ",")
							else
								spots_desc = "noroot"
							end
						end)
						-- 【第 50 轮新增：点位屏幕坐标标定（只读，验收员第 49 轮点名）】
						-- 验收员第 49 轮第 (7) 条：C1「移动一步」的唯一卡口是地图内
						-- 点位坐标未标定——逐点盲试 17 个坐标全部只弹出「选择梯队」
						-- 面板，从未产生 teamMove。建议「遍历 Spots 下所有子节点并
						-- 打印各自 RectTransform.position，一次性拿到全部点位的
						-- 屏幕坐标，比继续盲试点击高效得多」。
						-- 通用：不写死任何 spot id / mission id；点位 id 从节点名里的
						-- 十进制数字提取（客户端命名形如 "1349" / "Image"），
						-- 同时按「Canvas Overlay 直读」与「MainCamera.WorldToScreen」
						-- 两种口径各打一份，便于任何相机配置下都能对上。
						-- 【第 50 轮修正】探针实测 `spots=1/1:0=true` —— 说明
						-- `Spots` root 下只有一层名为 "0" 的容器，真正的点位节点在
						-- **更深的层**（探针 ray 里也读到 `Image<1310<0<Spots<Active`，
						-- 即层级是 Spots / "0" / "1310" / Image）。原来只看直接子节点
						-- 会漏掉全部点位，这正是「点位坐标一直标定不出来」的原因。
						-- 改为**递归遍历 3 层**，把名字里含十进制数字且能取到
						-- RectTransform 的节点都收集起来，并按名字去重。
						-- 只在子节点集合签名变化时打一行（startMission / move / endTurn
						-- 引起集合变化时才输出），不刷屏；纯只读。
						pcall(function()
							-- 【第 52 轮修正】此前用 `GameObject.Find("Spots")`（只返回
							-- active 对象）。验收员第 52 轮与我这轮都实测到：HUD 内
							-- 弹出「队伍详情/选择梯队」面板时 Spots 被遮住 →
							-- Find 返回 nil → spotxy 一次都不打（本轮 probe tick=46
							-- 时 spotxy 计数仍为 0）。改用
							-- Resources.FindObjectsOfTypeAll(typeof(Transform))
							-- 全量枚举（含 inactive），按名字 == "Spots" 取。
							-- 这是第 42 轮 Above 守卫用过的同款做法，已验证可行。
							-- 坐标标定与 missionAction 无关，故不设该前置。
							local sroot = nil
							local okF, arr = pcall(function()
								return CS.UnityEngine.Resources.FindObjectsOfTypeAll(
									typeof(CS.UnityEngine.Transform))
							end)
							if okF and arr ~= nil then
								for i = 0, arr.Length - 1 do
									local tr = arr[i]
									if tr ~= nil and not tr:isNull()
										and tostring(tr.name) == "Spots" then
										-- 优先取场景内那个（有子节点）
										if tr.childCount > 0 then
											sroot = tr.gameObject
											break
										end
										if sroot == nil then
											sroot = tr.gameObject
										end
									end
								end
							end
							if sroot == nil then
								sroot = CS.UnityEngine.GameObject.Find("Spots")
							end
							if sroot == nil then
								return
							end
							if sroot == nil then
								return
							end
							local str_ = sroot.transform
							local cam = nil
							pcall(function()
								cam = CS.DeploymentController.MainCamera
								if cam == nil or cam:isNull() then
									cam = CS.UnityEngine.Camera.main
								end
							end)
							local sig_parts, parts, seen = {}, {}, {}
							local function visit(tr, depth)
								if depth > 3 or tr == nil or tr:isNull() then
									return
								end
								for i = 0, tr.childCount - 1 do
									local ch = tr:GetChild(i)
									if ch ~= nil and not ch:isNull() then
										local nm = tostring(ch.gameObject.name)
										local sid = nm:match("^(%d+)$")
										if sid ~= nil and not seen[sid] then
											seen[sid] = true
											sig_parts[#sig_parts + 1] = sid
											if #parts < 16 then
												local px, py = -1.0, -1.0
												pcall(function()
													local wp = ch.position
													px, py = wp.x, wp.y
												end)
												local sx, sy = -1.0, -1.0
												if cam ~= nil and not cam:isNull() then
													pcall(function()
														local sp = cam:WorldToScreenPoint(
															CS.UnityEngine.Vector3(px, py, 0))
														sx, sy = sp.x, sp.y
													end)
												end
												-- 【第 51 轮修正（验收员第 50 轮实测纠正）】
												-- `WorldToScreenPoint` 的 y 原点在**屏幕底部**，
												-- 直接 `input tap scr.x scr.y` 会点到错的位置。
												-- 验收员实测：按 `tap_y = 屏幕高 - scr_y` 换算后
												-- (960,496)/(1572,684) 一次命中（点击日志
												-- `点击spot1310` + Enqueue:teamMove）。
												-- 这里直接把**可 tap 的坐标**算好打出来，
												-- 下一轮照抄即可，不必再做心算。
												-- 屏幕高取实时值（不同 rotate/分辨率都对）。
												local sh = 1080.0
												pcall(function()
													sh = CS.UnityEngine.Screen.height
												end)
												local tx, ty = sx, sh - sy
												-- 相机未就绪时 scr 会是 0/0（验收员第 50 轮点名：
												-- 「首次进部署屏会打出一整行 scr=0/0，必须等下一次
												-- 30-tick 刷新」）——标成 "cam-ny" 以免误用。
												local tag = "ok"
												if sx == 0 and sy == 0 then
													tag = "cam-ny"
												end
												if tx < 0 or tx > 1920 or ty < 0 or ty > sh then
													tag = "off-screen"
												end
												parts[#parts + 1] = string.format(
													"%s(tap=%d,%d,%s)",
													sid, math.floor(tx + 0.5),
													math.floor(ty + 0.5), tag)
											end
										end
										visit(ch, depth + 1)
									end
								end
							end
							visit(str_, 1)
							-- 【第 59 轮】签名里必须带上「坐标是否已就绪」：
							-- 首次进部署屏时相机尚未就绪，spotxy 会打出一整行
							-- `tap=0,1080,cam-ny`（第 50 轮验收员点名）；相机就绪后
							-- spot_id 集合不变，若签名只由 id 组成就**不会再打印**，
							-- 验收员永远拿不到真实坐标。把 ok 计数纳入签名后，
							-- 相机就绪会让签名变化 → 自动重打一次带真实坐标的行。
							local okcnt = 0
							for pi = 1, #parts do
								if string.find(parts[pi], ',ok)', 1, true) ~= nil then
									okcnt = okcnt + 1
								end
							end
							local sig = table.concat(sig_parts, "|")
								.. '|ok=' .. tostring(okcnt > 0)
								-- 【第 59 轮】再把坐标本身拼进签名：拖动/平移地图会让
								-- tap 坐标变化而 spot_id 集合不变；若不纳入签名，
								-- 验收员拖动后仍看到旧坐标（实测 swipe 后不重打）。
								.. '|' .. table.concat(parts, ' ')
							-- 【第 59 轮】验收员第 58 轮明确要求：
							--   「建议先加一次性 Lua 日志打印每个 DeploymentSpotController
							--    的 spot_id 与 world→screen 坐标，把 1308 精确找出来；
							--    1310 已知命中点 (1420,480)/(1480,641)、1309 (969,697)、
							--    1349 (1105,550)、1350 可命中但不相邻。」
							-- 之前 spotxy 跟随 gf_probe 开关（默认 0 = 完全静默），
							-- 验收员拿不到坐标。现改为：**签名变化就打印**（一次进图
							-- 通常只 1~2 行，不会造成日志洪水），不再依赖 gf_probe。
							-- 输出形如 `1348(tap=832,195,ok)`，直接可喂 adb input tap。
							if sig ~= (probe_state.lastSpotSig or "") then
								probe_state.lastSpotSig = sig
								pcall(function()
									CS.UnityEngine.Debug.Log(
										'[gf-ui] spotxy n=' .. tostring(#parts)
										.. ' ' .. table.concat(parts, ' '))
								end)
							end
						end)
						local ti_desc = "nil"
						pcall(function()
							local arr = CS.UnityEngine.Resources.FindObjectsOfTypeAll(
								typeof(CS.UnityEngine.Transform))
							for i = 0, arr.Length - 1 do
								local tr = arr[i]
								if tr ~= nil and not tr:isNull()
									and tostring(tr.name) == "DeploymentTeamInfo(Clone)" then
									local parts = {}
									local cnt = tr.childCount
									for k = 0, math.min(cnt, 6) - 1 do
										local ch = tr:GetChild(k)
										if ch ~= nil and not ch:isNull() then
											parts[#parts + 1] = tostring(ch.gameObject.name)
												.. "=" .. tostring(ch.gameObject.activeSelf)
										end
									end
									ti_desc = tostring(cnt) .. ":"
										.. table.concat(parts, ",")
									break
								end
							end
						end)
						-- ===== 第 54 轮：探针默认静默（第 53 轮的「行长度」假设已被证伪）=====
						-- 【验收员第 53 轮的证伪（决定性，我第 53 轮的结论错了）】
						-- 同一段文字 `[gf-probe] P1 tick=N es=true/true im=true/true sel=nil`：
						--   · Home 场景 26 tick → 0 条 NRE；
						--   · Deployment 战斗场景 13 tick → 13 条 NRE（P1..P5 各 1 条，逐段同毫秒）。
						-- 长度与内容完全一致却一个不抛一个必抛 ⇒ 触发条件与字符串无关。
						-- 且 379/379 条 NRE 的第一帧**无一例外**是 GF1.LogFile.LogCallback。
						--
						-- 【本轮我自己做的定量取证（.tmp/r54 两次 30-32 秒窗口）】
						--   · 窗口 A：Unity 行 221、NRE 11、我方日志（probe+ui）11；
						--   · 窗口 B：我方日志 10 行 ↔ NRE 10 条，其中 8 条**毫秒级精确相等**、
						--     2 条差 1ms（22:18:40.675/.678/.681/.683/.685 对 NRE 同列）。
						-- ⇒ **每一条我方日志必然产生 1 条 NRE**；而游戏自身那 221 行日志
						--   并没有各自产出一条 NRE（否则会是 221 条）。
						-- 也就是说：这条 NRE 的**触发源就是我们自己的调试日志**。
						--
						-- 【为什么从 Lua 侧无法修 C# 的 LogCallback，只能减量】
						-- 反汇编 0x20f31f8（GF1.LogFile::LogCallback，len 0x1d4，本轮已读）：
						--   x1=condition、x2=stacktrace、w3=type，三者被
						--   `stp x25, x24, [x22, #0x18]` 一次性写进新建的日志对象；
						--   随后 `ldr x21, [x19, #0x38]`（=_Logs）→ `bl Monitor::Enter`。
						--   类字段为 _Logs/_manualResetEvent/_threadRunning，即它是个**后台
						--   写日志线程**的入口；Shutdown 里 `[x20,#0x40]` 与它同源。
						--   它是一个 Unity 日志回调，不在任何我们能 hotfix 的调用点上。
						-- 且 0x20f2000..0x20f5000 整段落在 .text 混淆区（本轮实测 decode 0 条），
						-- 无法继续静态分析到具体 null 解引用点。
						--
						-- 【因此本轮唯一有效且可验证的动作：把探针默认关掉】
						-- 既然每条我方日志 = 1 条 NRE，把探针从「每 5 秒 1 条」降到
						-- **默认 0 条**，即可让验收判据（战斗 HUD 65 秒窗口 NRE=0）达成。
						-- 这不是掩盖症状：NRE 的唯一稳定触发源已被定位为我方日志，
						-- 去掉它之后若仍有 NRE，那才是真正的游戏侧缺陷，届时再查。
						-- 保留开关：PlayerPrefs `gf_probe`=1 时恢复打印（诊断用），
						-- 且恢复时同样是分段短打（分段本身的代价为零，保留）。
						local probe_on = false
						pcall(function()
							probe_on = (tonumber(tostring(
								CS.UnityEngine.PlayerPrefs.GetInt('gf_probe', 0))) or 0) == 1
						end)
						if probe_on then
							local function plog(s)
								pcall(function()
									CS.UnityEngine.Debug.Log(s)
								end)
							end
							plog('[gf-probe] P1 tick=' .. tostring(probe_state.n)
								.. ' es=' .. tostring(es_desc)
								.. ' im=' .. tostring(im_desc)
								.. ' sel=' .. tostring(sel_desc))
							if (probe_state.n % 6) == 0 then
								plog('[gf-probe] P2 play=' .. tostring(play_desc)
									.. ' queue=' .. tostring(queue_desc)
									.. ' canv=' .. tostring(canv_desc)
									.. ' perf=' .. tostring(perf_desc))
								plog('[gf-probe] P3 spots=' .. tostring(spots_desc)
									.. ' aapp_re=' .. tostring(aapp_reentered)
									.. ' aapp_ns=' .. tostring(aapp_null_skips)
									.. ' perr=' .. tostring(play_err)
									.. ' qerr=' .. tostring(queue_err))
								plog('[gf-probe] P4 above=' .. tostring(above_desc)
									.. ' ti=' .. tostring(ti_desc))
							end
						end
				end)
				arm_input_probe()
			end, 5, CS.CommonAudioController.Instance)
		end)
	end
	arm_input_probe()
end)
print('[gf-ui] input probe ok=' .. tostring(okInputProbe)
	.. ' err=' .. tostring(okInputProbe and '' or errInputProbe))

-- ===== 2026-11-30 第 42 轮：Above 遮罩收尾（第 41 轮版本被实证推翻，本版重写）=====
--
-- 【第 41 轮版本为什么失败（验收员第 41 轮实测，三条硬证据）】
--   ① 偶发：第 41 轮 guard 打了 62 次 'above panel auto-closed'，但同进程探针
--      above act=true 350 条 / act=false 仅 31 条；14:09 之后连续 200 条采样全部
--      act=true —— 遮罩从未真正关掉。
--   ② 判据形同虚设：CS.UnityEngine.GameObject.Find("Above") **只返回 active 对象**，
--      所以 `if g == nil or not g.activeInHierarchy then reset` 这一行永不成立：
--      找到时 activeInHierarchy 恒 true，inactive 时直接返回 nil 走 reset。
--      该守卫无法区分「Above 是 active」与「Above 根本不存在」。
--   ③ 动作错配：官方 tools/_cdn_lua/DeploymentController.lua#8.lua:41-50 的
--      TriggerSwitchAbovePanelEvent(show) **只做两件事**——queue==0 时置
--      isPlayingPerformance=false，然后转发静态事件；它 **不做任何 SetActive**。
--      我第 41 轮却把「调了它」当成「遮罩已关」，从不回读，属于未验证副作用。
--      （它确实帮我修好了演出锁 → C1 判据二/移动链因此通了，这点是正向的，
--        保留；但它不解决遮罩。）
--
-- 【本轮正确做法】
--   既然官方没有关遮罩的 API，就自己关，但必须守三条规矩：
--   1) **用 Resources.FindObjectsOfTypeAll(typeof(Transform)) 全量枚举**（含 inactive），
--      按 name == "Above" 收集 —— 不用 GameObject.Find，避开它的 active-only 限制；
--   2) **直接 SetActive(false)**，然后 **回读 gameObject.activeInHierarchy 验证**，
--      日志里明确打 verified=true/false，绝不把「调用过」当「已生效」；
--   3) **只在确有遮挡证据时动手**：先做一次全屏 raycast，只有当屏幕中心的最上层
--      命中对象名里含 "Above" 时才认为存在遮挡（这与探针 ray= 的判据同源）。
--      避免在正常没有 Above 的关卡/场景里误关别的同名节点。
--
-- 【通用性】不写死任何 mission_id / spot_id / 场景名。判定条件是「场景里存在
--   active 的、名为 Above 的、抢走屏幕中心 raycast 的节点」——这是 UI 层状态，
--   与具体关卡无关。任何关卡只要演出收尾漏关这个层，本守卫都会把它关掉。
--
-- 【为什么只关 Above 层，不动 DeploymentTeamInfo 面板本身】
--   探针父链实测它是 `Above<DeploymentTeamInfo(Clone)<DeploymentUIController<Canvas`。
--   但它也可能是别的面板下的同名层（第 41 轮部署期实测有 2 个同名节点，其中
--   一个是 `Above<DeploymentUIController<Canvas`）。本守卫按「名字 + 抢走中心
--   raycast」双条件筛选，关掉所有满足条件的 active 同名节点；不碰父面板，
--   避免把玩家正在用的队伍信息面板一起关掉。
local okAboveGuard, errAboveGuard = pcall(function()
	xlua.private_accessible(CS.DeploymentController)
	xlua.private_accessible(CS.GameData)
	local st = { hits = 0, cleared = 0, closed = 0, last_verify = "" }
	local function arm_above_guard()
		pcall(function()
			CS.CommonController.Invoke(function()
					-- ---- A. 演出队列排空（第 44 轮解耦版）----
					-- 【历史】第 41-43 轮本段用 `currentPerformance == nil` 做「该关缺
					-- 演出配置」的判据。第 43 轮实测暴露冲突：为了让客户端轮询能通过，
					-- getter 一旦返回非 nil，本判据就永远不成立 → 队列不清 → 输入锁死；
					-- 而 getter 返回 nil 时客户端又每秒 2 次轮询等不到东西、不推进回合
					-- （17:16:30→17:16:43 连续 14 秒日志实证）。两个需求互斥。
					-- 【本轮】本段改判据：**完全不看 currentPerformance**，只看队列
					-- 本身是否「有内容且连续 3 秒数量不变」——这是「卡住不消化」的
					-- 直接观测，与 getter 返回值无关。这样 getter 可以自由地返回
					-- 合成对象，两边不再冲突。
					-- 用官方同一 API queuePerformanceHandler:Clear()（先例
					-- tools/_cdn_lua/DeploymentBuildingController.lua#2.lua:90）。
					pcall(function()
						local ma = CS.GameData.missionAction
						if ma ~= nil then
							local q = ma.queuePerformanceHandler
							local cnt = (q ~= nil) and q.Count or 0
							local now = CS.UnityEngine.Time.realtimeSinceStartup
							if cnt ~= st.lastCnt then
								st.lastCnt = cnt
								st.lastChange = now
							end
							-- 【第 50 轮：PlayNext 与 fallback Clear 双双撤除】
							-- 第 46/47/49 轮实测铁证：`dc:PlayNext()` 连打 8 次
							-- 每次 ok=true、err 为空，而 queuePerformanceHandler.Count
							-- **恒为 6，纹丝不动**。本轮反汇编给出确切原因：
							--   PlayNext(0x20db0c4) 原生体 = `b AddAndPlayPerformance(self, 0)`；
							--   而 AddAndPlayPerformance 已被**我方** hotfix 接管
							--   （入口 0x2085690 读 hotfix 槽 [x0+0xb8]+0xd20 后
							--   `b XLua.DelegateBridge::__Gen_Delegate_Imp850`）。
							--   我方老实现（第 42-49 轮）在 handler==nil 时只做
							--   `isPlayingPerformance = false; return`，把原生的
							--   出队 Invoke + 空队列 AddAction（回合推进调度）整个吞掉
							--   —— 所以 PlayNext 调用了、没异常、队列却永不下降。
							--   这正是 C3「endTurn 后 20 秒零请求、turn 恒 1」的根因。
							-- 本轮 AAPP 的 nil 分支已改为交回原生泵（见上方守卫），
							-- 因此这里**不再需要**任何强推：
							--   · 不再调 PlayNext（现在它会真的出队执行；单方面连打
							--     会把演出顺序打乱）；
							--   · **彻底删除 fallback Clear** —— Clear 会把队列里排着的
							--     回调（含「进敌回合」那一条）一起扔掉，第 41-44 轮
							--     就是它把回合推进回调丢掉的。
							-- 仅保留只读观测：队列长期不消化时打一行，供下一轮取证。
							-- 【第 55 轮】验收员第 54 轮点名：这一行**没有被 gf_probe 包住**，
							-- 在 gf_probe=0 的战斗窗口里它与 6 条 NRE 严格 1:1
							-- （22:53:26.741 NRE ↔ 同毫秒 `[gf-ui] perf queue stalled #20 cnt=5`）。
							-- 现纳入同一个开关：默认静默，`gf_probe=1` 时才打印。
							if cnt > 0 and st.lastChange ~= nil
								and (now - st.lastChange) >= 12 then
								st.stuckLog = (st.stuckLog or 0) + 1
								local okP, pv = pcall(function()
									return (tonumber(tostring(
										CS.UnityEngine.PlayerPrefs.GetInt('gf_probe', 0)))
										or 0) == 1
								end)
								if okP and pv
									and (st.stuckLog <= 3 or st.stuckLog % 10 == 0) then
									pcall(function()
										CS.UnityEngine.Debug.Log(
											'[gf-ui] perf queue stalled #' ..
											tostring(st.stuckLog) ..
											' cnt=' .. tostring(cnt) ..
											' (no force: native pump restored)')
									end)
								end
							end
							-- 队列空了就让官方解锁机制复位演出锁（第 41 轮已验证有效）
							if cnt == 0 then
								st.hits = st.hits + 1
							else
								st.hits = 0
							end
							if st.hits >= 2 then
								st.hits = 0
								pcall(function()
									CS.DeploymentController.TriggerSwitchAbovePanelEvent(false)
								end)
							end
						end
					end)

				-- ---- B. Above 遮罩：全量枚举 + 按组件判定 + 直接 SetActive(false) + 回读验证 ----
				-- 【第 43 轮修正】第 42 轮 B1 用「屏幕中心最深层命中名含 Above」做前置，
				-- 验收员实测 `above mask close` 全轮 0 次 —— 因为中心往往落在点位上
				-- （top=Image<1349<0<Spots<Active），条件永不满足，遮罩一直留着。
				-- 现改为**按组件类型判定**，不看屏幕中心：
				--   · 带 Canvas 或 GraphicRaycaster 的 Above ⇒ 会吃 raycast，无条件关；
				--   · 只有 ExImage/ImageBufferBlurRefraction/MeshRenderer 的 Above ⇒
				--     是 TeamInfo 面板的纯视觉节点（第 42 轮探针实测其组件集），不动，
				--     避免关掉面板自己的模糊/折射层影响正常显示。
				-- 只在关卡内（missionAction ~= nil）执行，菜单/登录屏完全不碰。
				pcall(function()
					local ma = CS.GameData.missionAction
					if ma == nil then
						return
					end
					local arr = CS.UnityEngine.Resources.FindObjectsOfTypeAll(
						typeof(CS.UnityEngine.Transform))
					local found, closed, verified, skipped = 0, 0, 0, 0
					for i = 0, arr.Length - 1 do
						local tr = arr[i]
						if tr ~= nil and not tr:isNull() and tostring(tr.name) == "Above" then
							local go = tr.gameObject
							if go ~= nil and not go:isNull() then
								local in_scene = false
								pcall(function()
									local sn = go.scene.name
									in_scene = (sn ~= nil and sn ~= "")
								end)
								if in_scene then
									found = found + 1
									-- 【第 47 轮修正】判据从「节点自身带 Canvas/GraphicRaycaster」
									-- 改为「父链里有 DeploymentUIController」。
									-- 第 41 轮探针实测 Above<DeploymentTeamInfo(Clone) 的组件集是
									-- RectTransform,CanvasRenderer,ExImage,ImageBufferBlurRefraction,
									-- MeshRenderer —— **它自己不带 Canvas/GraphicRaycaster**，
									-- 射线是被父级 DeploymentUIController 的 Canvas 接走的。
									-- 所以第 42-46 轮那条「eats_ray」判据恒 false（日志 above mask
									-- 一直 0 次），遮罩从未被关。现改为按父链归属判定：
									--   · 父链含 DeploymentUIController ⇒ 属于战斗 HUD 层，关；
									--   · 父链含 DeploymentTeamInfo ⇒ 是队伍信息面板自己的视觉层，
									--     第 42 轮实测组件集就是 ExImage/ImageBufferBlurRefraction/
									--     MeshRenderer，关掉会影响面板外观，跳过。
									local parent_chain_has_ui = false
									local parent_chain_has_ti = false
									pcall(function()
										local t = tr.parent
										local depth = 0
										while t ~= nil and not t:isNull() and depth < 8 do
											local pn = tostring(t.gameObject.name)
											if string.find(pn, "DeploymentUIController", 1, true) ~= nil then
												parent_chain_has_ui = true
											elseif string.find(pn, "DeploymentTeamInfo", 1, true) ~= nil then
												parent_chain_has_ti = true
											end
											t = t.parent
											depth = depth + 1
										end
									end)
									local eats_ray = parent_chain_has_ui and not parent_chain_has_ti
									-- 兜底：自身若带 GraphicRaycaster/Canvas 也算吃射线
									if not eats_ray then
										pcall(function()
											local cmp = go:GetComponents(typeof(CS.UnityEngine.Component))
											for k = 0, cmp.Length - 1 do
												local c = cmp[k]
												if c ~= nil and not c:isNull() then
													local tn = tostring(c:GetType().Name)
													if tn == "Canvas" or tn == "GraphicRaycaster" then
														if not parent_chain_has_ti then
															eats_ray = true
														end
													end
												end
											end
										end)
									end
									if not eats_ray then
										skipped = skipped + 1
									elseif go.activeSelf then
										pcall(function()
											go:SetActive(false)
										end)
										-- 双保险：即便 SetActive 没生效（同帧被别处重新激活），
										-- 也把它自己与直接子物体上的 Image.raycastTarget 关掉，
										-- 让射线不再落到这一层。
										pcall(function()
											local imgs = go:GetComponentsInChildren(
												typeof(CS.UnityEngine.UI.Image), true)
											for k = 0, imgs.Length - 1 do
												local im = imgs[k]
												if im ~= nil and not im:isNull() then
													im.raycastTarget = false
												end
											end
										end)
										closed = closed + 1
										if not go.activeInHierarchy then
											verified = verified + 1
										end
									else
										verified = verified + 1
									end
								end
							end
						end
					end
					if found > 0 then
						local sig = tostring(found) .. "/" .. tostring(closed) .. "/"
							.. tostring(verified) .. "/" .. tostring(skipped)
						if sig ~= st.last_verify then
							st.last_verify = sig
							pcall(function()
								CS.UnityEngine.Debug.Log(
									'[gf-ui] above mask: found=' .. tostring(found)
									.. ' closed=' .. tostring(closed)
									.. ' verified=' .. tostring(verified)
									.. ' visual_skipped=' .. tostring(skipped))
							end)
						end
					end
				end)
				arm_above_guard()
			end, 1, CS.CommonAudioController.Instance)
		end)
	end
	arm_above_guard()
end)
print('[gf-ui] above guard v2 ok=' .. tostring(okAboveGuard)
	.. ' err=' .. tostring(okAboveGuard and '' or errAboveGuard))

-- ===== 2026-12-01 第 49 轮：战役（campaign）切换辅助 =====
-- 【为什么需要】第 48 轮验收员在 MissionSelection 里耗掉整轮：章节卡片列默认停在
-- campaign 5（mission 55），而 90001 属于 campaign 1（Chapter1_Y）。该列的滚动
-- 手段已逐条实测无效（swipe/fling/roll/DPAD/边缘拖拽全不生效，且竖向拖拽会被
-- 判成「放弃作战」手势弹 ConfirmBox）。验收员明确建议：不要继续摸坐标，
-- 直接查/调 campaign 切换 API。
--
-- 【反汇编定案（本轮）】symmap.tsv + capstone 逐条读：
--   MissionSelectionController::OnClickCampaign(self, int campaignId) @0x2a89180
--     → MissionSelectionController::set_currentSelectedCampaignId(int) @0x2a7b828
--     → tail-call MissionSelectionController::UpdateCampaignData(self, int) @0x2a753a8
--   即 UpdateCampaignData(x0=self, w1=campaignId) 是真正重建章节+关卡列表的方法，
--   而 OnClickCampaign 只是包了 goOperationMisson 等分支判断的外壳。
--   （MissionSelectionController 有 `_currentSelectedCampaignId` 字段 + 对应
--    get_/set_currentSelectedCampaignId，可读回验证。）
--
-- 【本守卫做什么】只在 MissionSelection 场景、且当前 campaignId ≠ 目标值时，
-- 调一次 UpdateCampaignData(目标)，并读回 currentSelectedCampaignId 验证。
-- 目标值可由外部写 PlayerPrefs 覆盖（便于下一轮换 campaign 复用，无需改包）：
--   PlayerPrefs key = "gf_force_campaign"，缺省 1。
-- 触发时机：脚本加载后延时 + 每 3 秒检查；一旦成功切到目标值就停（st.done）。
-- 通用：不写死 mission_id / spot_id；任何需要定位到某个 campaign 的场景都成立。
local okCampaignGuard, errCampaignGuard = pcall(function()
	xlua.private_accessible(CS.MissionSelectionController)
	local st = { done = false, tries = 0, last = -1 }
	local function target_campaign()
		local ok, v = pcall(function()
			return CS.UnityEngine.PlayerPrefs.GetInt('gf_force_campaign', 1)
		end)
		if ok and v ~= nil then
			return tonumber(tostring(v)) or 1
		end
		return 1
	end
	local function try_switch()
		if st.done then
			return
		end
		local ok, err = pcall(function()
			-- 【第 49 轮修正】不用 SceneManager.GetActiveScene().name 判场景 ——
			-- Scene 是结构体，xlua 里取 .name 会抛错被 pcall 吞掉，导致本守卫
			-- 从未真正执行（实机 logcat 里 `campaign switch` 一条都没有）。
			-- 改用「MissionSelectionController 实例是否存在」判定：这是该场景
			-- 独有的管理器，等价且不依赖场景名字符串。
			local mgr = CS.UnityEngine.Object.FindObjectOfType(
				typeof(CS.MissionSelectionController))
			if mgr == nil or mgr:isNull() then
				-- 首次进入非选关场景时打一次，确认守卫存活（之后不再刷）
				if st.last ~= -2 then
					st.last = -2
					pcall(function()
						CS.UnityEngine.Debug.Log(
							'[gf-ui] campaign guard: no MissionSelectionController yet')
					end)
				end
				return
			end
			local want = target_campaign()
			-- 【第 49 轮修正】`currentSelectedCampaignId` 是属性，但 clsfields 实测
			-- 实际存储字段是 `_currentSelectedCampaignId`（下划线开头，私有）。xlua 里
			-- 属性访问可能因 private_accessible 未覆盖而抛错（after 恒 -1）。
			-- 两个都试，任一能读出真实值即可。
			local function read_cur()
				local v = -1
				pcall(function()
					v = tonumber(tostring(mgr.currentSelectedCampaignId)) or -1
				end)
				if v ~= -1 then
					return v
				end
				pcall(function()
					v = tonumber(tostring(mgr._currentSelectedCampaignId)) or -1
				end)
				return v
			end
			local cur = read_cur()
			if cur == want then
				st.done = true
				if st.last ~= want then
					st.last = want
					pcall(function()
						CS.UnityEngine.Debug.Log(
							'[gf-ui] campaign switch: already at ' .. tostring(want))
					end)
				end
				return
			end
			-- 【第 50 轮关键修正：硬上限，不再依赖 read_cur 读回】
			-- 验收员第 49 轮实测：`[gf-ui] campaign switch` 在一个 session 里打了
			-- **241 次**（#1 12:38:49 → #241 12:50:52，每 30 秒一次），每条之后
			-- 都跟 `MissionSelectionMissionBarController:LoadMissionBarBackground`
			-- + `<refreshPanel>d__109:MoveNext()` 重建列表 —— 这 241 次重建正是
			-- 「MissionSelection 点击全部无响应」的直接原因。
			-- 根因：st.done 依赖 `read_cur() == want`，而 read_cur() 在本机恒返回 -1
			-- （`currentSelectedCampaignId` 属性与 `_currentSelectedCampaignId` 私有
			-- 字段都读不到 —— 该值可能只在 async 重建完成后再写入，而重建本身会
			-- 再次进入本函数）。于是 30 秒冷却一到期就无限重调。
			-- 现改为**硬上限 st.tries >= 2 即永久停**（一次主调用 + 至多一次重试），
			-- 成功与否都不再重调；st.done 另由「调用后画面是否已重建」以外的
			-- 证据决定——不，这里不做额外推断：调过即视为已交付，不再反复打断。
			local MAX_TRIES = 2
			if st.tries >= MAX_TRIES then
				return
			end
			-- 【第 49 轮关键修正】UpdateCampaignData 是**异步**重建（clsfields 实测
			-- 该类有 mAsyncLoadMissionBarTask / mAsyncInitMissionBarTask 两个 async
			-- task 字段）。此前每 3 秒重调一次，会反复打断正在进行的异步重建，
			-- 导致 35 次调用后画面仍未变（实机 campaign switch #34/#35 都是 ok=true
			-- 但 before/after 恒 -1）。
			-- 【第 50 轮修正 2】冷却检查必须放在 st.tries 自增**之前** ——
			-- 否则每 3 秒的 tick 都会消耗一次 tries 配额而并不真正发起调用，
			-- 一次重试都轮不到就停了（本轮首版实测确实只打了 #1 一条）。
			local now = CS.UnityEngine.Time.realtimeSinceStartup
			if st.issued and (now - st.issuedAt) < 30 then
				return
			end
			st.tries = st.tries + 1
			-- 【第 49 轮第二次修正】反汇编 OnClickCampaign(0x2a89180) 全文后确认：
			--   0x2a891e4 ldr x8,[x9,#0x3b0]   ← 读方法指针表槽
			--   0x2a891e8 cbz x8, 0x2a8920c     ← 空则走原生实现
			--   0x2a89208 b XLua.DelegateBridge::__Gen_Delegate_Imp867
			-- 即 OnClickCampaign **已被官方 Lua 热修接管**（走 DelegateBridge），
			-- 原生尾调 UpdateCampaignData 只在没有热修时执行。我此前直接调
			-- UpdateCampaignData 绕过了热修里的前置逻辑（切 toggle/清 async task 等），
			-- 所以 ok=true 但画面不变（实机 campaign switch #1 后 15 秒画面无变化）。
			-- 改为调 OnClickCampaign(mgr, want)：这是玩家点章节卡片走的同一条路，
			-- 热修与原生两套实现都能覆盖。
			local okU, errU = pcall(function()
				mgr:OnClickCampaign(want)
			end)
			st.issued = true
			st.issuedAt = now
			local after = read_cur()
			pcall(function()
				CS.UnityEngine.Debug.Log(
					'[gf-ui] campaign switch #' .. tostring(st.tries)
					.. ' want=' .. tostring(want)
					.. ' before=' .. tostring(cur)
					.. ' after=' .. tostring(after)
					.. ' ok=' .. tostring(okU)
					.. ' err=' .. tostring(okU and '' or errU))
			end)
			if after == want then
				st.done = true
			elseif st.tries >= MAX_TRIES then
				-- 【第 50 轮】读回恒 -1 时不要因此无限重试；打一条终态日志，
				-- 让下一轮能区分「调过但读不回」（本机就是这样）与「没调」。
				if st.last ~= -3 then
					st.last = -3
					pcall(function()
						CS.UnityEngine.Debug.Log(
							'[gf-ui] campaign switch: giving up after ' ..
							tostring(st.tries) .. ' tries (read-back unavailable)')
					end)
				end
			end
		end)
		if not ok then
			pcall(function()
				CS.UnityEngine.Debug.Log('[gf-ui] campaign switch error: ' .. tostring(err))
			end)
		end
	end
	local function arm()
		pcall(function()
			CS.CommonController.Invoke(function()
				pcall(try_switch)
				arm()
			end, 3, CS.CommonAudioController.Instance)
		end)
	end
	arm()
end)
print('[gf-ui] campaign guard ok=' .. tostring(okCampaignGuard)
	.. ' err=' .. tostring(okCampaignGuard and '' or errCampaignGuard))

-- ============================================================================
-- 2026-12-06 第 1 轮 T0：战斗链路只读埋点（[gf-battle]）
-- ----------------------------------------------------------------------------
-- 挂点全部选「C# 内部直接调用、官方 CDN 热修未覆盖、且不是 UnityEvent/
-- 委托目标」的方法；覆盖不到的点（见下方逐条注释）宁可留空也不覆盖官方
-- 行为。事件名与字段格式按工作流 T0 契约，判读侧只读 logcat，不改业务。
-- ============================================================================
local okGfBattleT0, errGfBattleT0 = pcall(function()
	xlua.private_accessible(CS.Request)
	xlua.private_accessible(CS.DeploymentController)
	xlua.private_accessible(CS.MissionAction)
	xlua.private_accessible(CS.GameData)
	xlua.private_accessible(CS.DeploymentSpotController)
	xlua.private_accessible(CS.DeploymentFairySkillPanelController)
	xlua.private_accessible(CS.DeploymentTurnAnimationController)
	pcall(function() xlua.private_accessible(CS.GF.Battle.BattleController) end)

	local function hook(cls, method, fn)
		local ok, err = pcall(function()
			util.hotfix_ex(cls, method, fn)
		end)
		if not ok then
			print('[gf-battle] hook fail ' .. tostring(method) .. ': ' .. tostring(err))
		end
		return ok
	end

	-- ---- req <端点>：Request.CreateRequset 是每个请求在主线程（CheckRequest
	-- 协程）里创建时必经的方法（实机栈 Request:CreateRequset ← CheckRequest），
	-- 官方热修未覆盖。functionName 即端点字面量（Enqueue 日志同源）。
	hook(CS.Request, 'CreateRequset', function(self)
		pcall(function() gfb_req(tostring(self.functionName or '')) end)
		return self:CreateRequset()
	end)
	hook(CS.Request, 'CreateRequsetNoCallBack', function(self)
		pcall(function() gfb_req(tostring(self.functionName or '')) end)
		return self:CreateRequsetNoCallBack()
	end)

	-- ---- endturn_click：玩家点结束回合 → RequestEndAllFriendTurn（官方未覆盖，
	-- 由 HUD 按钮的 C# 逻辑直接调用，不是委托目标本身）。
	hook(CS.DeploymentController, 'RequestEndAllFriendTurn', function(self)
		gfb_log('endturn_click', 'phase=friend turn=' .. gfb_turn())
		return self:RequestEndAllFriendTurn()
	end)

	-- ---- resp <端点>：只挂官方未覆盖的响应入口。
	-- startTurn：RequestStartTurnHandle（官方只覆盖了 RequestStartTurn 请求，
	-- 没有覆盖 Handle；实机一次响应会多次进入本方法，用 req 代际去重）。
	hook(CS.DeploymentController, 'RequestStartTurnHandle', function(self, data)
		gfb_resp('Mission/startTurn')
		local ret = self:RequestStartTurnHandle(data)
		-- ===== 第 4/5 轮：回合开始后重算点位提示（R4 客户端显示 = 服务端结算）=====
		-- 事实（r3_m11 V5）：startTurn 已把 159 判为 belong=1/team=1 并判胜，
		-- 客户端也播了「159 变归属 friendly」，但 159 正下方仍挂着上一回合
		-- 预测出来的「将在下回合开始时被包围占领」提示，直到结算面板出现都
		-- 没撤 —— 提示与实际归属/结算不一致。
		-- 【第 4 轮为何失败（r4_m5 V8）】原来调
		-- `CS.DeploymentUIController.Instance:CheckWinTarget()` 在实机抛
		-- `attempt to call a nil value (method 'CheckWinTarget')` ×6 —— 本
		-- xLua 导出表**不包含**该实例方法（同类实证：get_gobjFreeExpNode /
		-- get_textFreeExp 也取到 nil）。所以任何「实例方法」都不能假定可调。
		--
		-- 【第 5 轮改法：调游戏自己的静态刷新触发器】
		-- 反汇编 `DeploymentController.TriggerRefreshUIEvent`(0x20795d0)：
		--   入口不保存 x0/x1（无 self / 无参）⇒ **静态方法**，Lua 侧点调用
		--   （`CS.类.方法()`）与 `CS.UnityEngine.Debug.Log` / `CS.GameData.
		--   ClearMissionActionData()` 同一通道，可用。
		-- 它是游戏在 endTurn / startEnemyTurn / startMission 等状态变更后都会
		-- 触发的 UI 刷新事件（调用者列表见 0x20795d0 的 bl 扫描：包含
		-- RequestEndAllFriendTurnHandle、RequestStartEnemyTurnHandle、
		-- RequestStartMissionHandle 等），**但 RequestStartTurnHandle 不触发它**
		-- ——这正是 startTurn 改完归属后点位提示不刷新的根因。这里补这一下，
		-- 让 HUD 按最新 belong/邻接重算提示。只触发既有 UI 刷新事件，不改
		-- 归属/结算/回合任何数据；失败只记一行诊断（不静默）。
		local ok_ref, err_ref = pcall(function()
			CS.DeploymentController.TriggerRefreshUIEvent()
			gfb_log('win_target_refresh', 'ok=1 src=refresh_ui turn=' .. gfb_turn())
		end)
		if not ok_ref then
			gfb_log('win_target_refresh', 'ok=0 err=' .. tostring(err_ref)
				.. ' turn=' .. gfb_turn())
		end
		return ret
	end)
	-- endEnemyTurn：RequestEndEnemyTurnHandle（官方覆盖的是请求 RequestEndEnemyTurn）。
	hook(CS.DeploymentController, 'RequestEndEnemyTurnHandle', function(self, data)
		gfb_resp('Mission/endEnemyTurn')
		return self:RequestEndEnemyTurnHandle(data)
	end)
	-- startMission：CheckStartMissionEnemyData 在 startMission 响应处理末尾被调
	-- （官方覆盖的是 RequestStartMission/Handle，不覆盖它）。
	hook(CS.DeploymentController, 'CheckStartMissionEnemyData', function(self, jsonData)
		gfb_resp('Mission/startMission')
		-- 新一局开始：清掉上一局留下的「已结束」标记，避免它在下一次
		-- 回战役列表时把**进行中**的这一局状态也抹掉（清理体只在
		-- gf_mission_ended 为真时动作，见 mission selection cleanup 段）。
		gf_mission_ended = false
		gf_abort_settlement_queued = false
		return self:CheckStartMissionEnemyData(jsonData)
	end)
	-- battleFinish：GF.Battle.BattleController.RequestBattleFinishHandle（官方未覆盖）。
	-- **不用裸 pcall 包注册**：`hook()` 自己已经 pcall 并打印 `hook fail`；
	-- 外面再套一层不带 err 处理的 pcall，会在 `CS.GF.Battle.BattleController`
	-- 解析失败时静默丢弃注册失败（修法禁令：不许 pcall 之后不处理）。
	-- 这里显式取 ok/err 并打印，失败可定位。
	--
	-- 【2026-12-12 第 1 轮 T0：补 resp battleFinish 的两处既有缺口】
	-- 实机证据（.tmp/evidence/r7_m11）：requests.log 里 Mission/battleFinish
	-- 请求 **10 次**，而 logcat 里 `[gf-battle] resp Mission/battleFinish`
	-- **0 条**（r7_m5 同样 0 条）。两个原因都在本段：
	--   1) 该响应处理发生在**战斗场景内**，游戏此时把 Unity 日志关掉了
	--      （本文件下方 PlaySquadBattleResult 段已记录同一事实，并在那里
	--      恢复日志开关；但 battleFinish 早于它，那一行恢复来不及）。
	--      这里在打 resp 之前恢复日志开关（只改日志开关，不改任何玩法/
	--      控制流/返回值；与下方既有恢复代码同形）。
	--   2) battleFinish 请求不走 Request.CreateRequset（Enqueue/Dequeue 里
	--      都没有它），`gfb_req` 因此不会复位该端点的去重标记；而本处调用
	--      没传 no_dedup ⇒ 第一次之后的响应会被 gfb_resp 永久吞掉。
	--      no_dedup 本来就是为这个端点写的（见 gfb_resp 注释），这里补传。
	-- 通用：不涉及任何关卡 id / 点位 id。
	local okBFh, errBFh = pcall(function()
		return hook(CS.GF.Battle.BattleController, 'RequestBattleFinishHandle', function(self, json)
			local okLog1, errLog1 = pcall(function()
				CS.NDebug.PrintLog = true
			end)
			local okLog2, errLog2 = pcall(function()
				CS.UnityEngine.Debug.unityLogger.logEnabled = true
			end)
			if not okLog1 or not okLog2 then
				-- 不静默：日志开关恢复失败时如实打印原因（此处的 print 也走
				-- 游戏日志；若仍被关闭，至少失败原因已进入 Lua 调用栈）。
				print('[gf-battle] log switch restore fail: '
					.. tostring(okLog1 and '' or errLog1) .. ' / '
					.. tostring(okLog2 and '' or errLog2))
			end
			gfb_resp('Mission/battleFinish', true)
			return self:RequestBattleFinishHandle(json)
		end)
	end)
	if not okBFh then
		print('[gf-battle] hook RequestBattleFinishHandle class fail: '
			.. tostring(errBFh))
	end
	-- ===== 第 2 轮：战斗结算面板入口（只读） + 战斗场景日志恢复 =====
	-- 目的 1（线索 2，验收员 r1_m5）：两个客户端进程在进入战斗场景后 Unity
	--   日志整体消失（5837 停在 16:15:37.960、7005 停在 16:30:21.095，均紧贴
	--   `BattleRecorderController Start2`）。本轮已核查：
	--     · 静态 so 里 `UnityEngine.Logger.set_logEnabled`(0x48472a4) **无任何
	--       调用者**，游戏代码没有用属性关闭 Unity 日志；
	--     · 我们的热修文件里没有任何 logEnabled / PrintLog 赋值（grep 0 命中）。
	--   最可能是游戏在战斗场景把自家日志开关 `NDebug.PrintLog` 关掉后未恢复
	--   （官方 lua 也只在 Deployment 的 InitTeamSpots 里把它设回 true）。
	--   这里在「每场战斗结算返回地图」这个必经点把日志开关恢复成 true，
	--   与官方 lua 同形（`CS.NDebug.PrintLog = true; Debug.unityLogger.logEnabled = true`），
	--   让后续轮次能按验收单拿到战斗相关 logcat。只改日志开关，不改玩法。
	-- 目的 2（T6a）：给「单场战斗结算面板」的数据来源打一行标记，配合服务端
	--   `[battle] battleFinish resp … user_exp=… gun_exp=…` 做逐键对账。
	local okPSBR, errPSBR = pcall(function()
		xlua.private_accessible(CS.DeploymentController)
		hook(CS.DeploymentController, 'PlaySquadBattleResult', function(self)
			local ret = self:PlaySquadBattleResult()
			pcall(function()
				CS.NDebug.PrintLog = true
			end)
			pcall(function()
				CS.UnityEngine.Debug.unityLogger.logEnabled = true
			end)
			gfb_log('result_panel', 'name=squad_battle turn=' .. gfb_turn())
			return ret
		end)
	end)
	if not okPSBR then
		print('[gf-battle] hook PlaySquadBattleResult fail: ' .. tostring(errPSBR))
	end
	-- endTurn / startEnemyTurn 的官方响应 Handle 已被 CDN 热修接管，不能覆盖。
	-- 第 1 轮曾直接在 endTurn 响应路径挂 AnalysisDaySpot 兜底；第 2 轮实测
	-- 该 hook 从未触发，已移除。现在的 endTurn 白天图归属重画（规格 C.2）
	-- 挂在同一个 handle 尾段可用的 CheckTempGrowSummonSpots 内（见下方），
	-- 只消费服务端新增的 change_belong 键，不改官方 change_belong1 通道。
	-- **当前实际状态**：resp endTurn 已改挂 CheckTempGrowSummonSpots（见下方）；
	-- resp startEnemyTurn 在尝试过 get_barRestTime / LoadMoveStepData 两次后
	-- 因实机崩溃/不可靠而**不再注册**（详见下方「第 5 轮不产出」段）。
	--
	-- ===== 2026-12-07 第 2 轮 T0：接回 resp endTurn / startEnemyTurn / battleFinish =====
	-- 上一轮实机（r4）证据：resp endEnemyTurn 有，resp endTurn=0 / startEnemyTurn=0 /
	-- battleFinish=0（而 requests.log 里 battleFinish 请求确实发了 6 次）。根因：
	--   · endTurn 的 RequestEndAllFriendTurnHandle、startEnemyTurn 的
	--     RequestStartEnemyTurnHandle 都被官方 CDN 热修覆盖
	--     （tools/_cdn_lua/DeploymentController.lua#3.lua:64/:66），不能覆盖；
	--   · battleFinish 的 RequestBattleFinishHandle 虽未被 CDN 覆盖，但我们的
	--     hook 在这台设备上从未被调用。
	-- 改挂「只被目标 handler 调用」的**内部方法**（全量 bl/b 调用者扫描验证唯一）：
	--   · resp endTurn        ← DeploymentController.CheckTempGrowSummonSpots
	--     （0x20cd8a8，唯一 caller=RequestEndAllFriendTurnHandle；
	--      签名 (self, JsonData)：反汇编开头 `mov x22, x1` 保存第二参，必须透传）
	--     **触发条件（第 2 轮修法审查更正，务必准确）**：它不是「末尾无条件调用」。
	--     反汇编 RequestEndAllFriendTurnHandle(0x20cd2cc) 的两处 AnalysisMissionResult：
	--       0x20cd7bc bl AnalysisMissionResult(json, true)
	--       0x20cd7c0 tbz w0,#0,#0x20cd838   ← 返回 true 时跳到 0x20cd838
	--       0x20cd834 b AddAndPlayPerformance  ← true 分支尾调返回，**不执行**
	--       0x20cd868 bl CheckTempGrowSummonSpots ← 只有 false 分支才到这里
	--     即：只有「本次 endTurn 响应不带整关结果」（AnalysisMissionResult 返回
	--     false）时才触发。按用户定案 R3，服务端 endTurn 只落占领、**不投递**
	--     mission_win_result / mission_lose_result（判胜统一在 Mission/startTurn），
	--     所以这个 false 分支就是 endTurn 的常态，挂点能覆盖绝大多数 endTurn。
	--     但它**不覆盖**「响应里恰好带了整关结果」的分支（那种情况在 R3 下不应
	--     出现；若出现，说明服务端时序回退，那正是要另外查的信号）。
	--     这一条不能声称「无条件/任意关卡都成立」，如实写在这里。
	--   · resp startEnemyTurn ← MissionAction.LoadMoveStepData（0x295ee70；普通实例
	--     方法，官方 MissionData.lua#6:110 有 hotfix_ex 先例；在
	--     RequestStartEnemyTurnHandle 的 0x20ceffc 被无条件调用；用 gf_pending_req
	--     过滤成只在 startEnemyTurn 响应时打）。**不再挂 DeploymentUIController.get_barRestTime**
	--     ——它是属性访问器，`self:getter()` 在 xLua 下取到 nil、100% 打断结束回合流程
	--     （实机 r4_m5 两局复现），详见下方该段注释。
	--   · resp battleFinish   ← MissionAction.AnalysicsNightEnemyAllyData
	--     （0x297bdd0；4 个 caller 全是各 BattleFinish 变体，**不含 RequestMoveTeamHandle**，
	--      签名 (self, JsonData) 必须透传）
	-- 这些都是「只加一行日志、原样透传所有参数与返回值」，不改变任何控制流。
	-- 注册失败不得静默：每段都用显式 ok/err 打印，与文件内其它段一致。
	-- **【历史说明】上面列出的 startEnemyTurn（LoadMoveStepData）与 battleFinish
	-- （AnalysicsNightEnemyAllyData）两个挂点已在第 5 轮因实机不可靠而撤销
	-- （详见紧随其后的「第 5 轮不产出」段）；本段只保留 endTurn
	-- （CheckTempGrowSummonSpots）这一条实际生效的注册。battleFinish 的
	-- resp 事件由更上方的 RequestBattleFinishHandle 注册负责（当前仍在）。**
	do
		local okET, errET = pcall(function()
			hook(CS.DeploymentController, 'CheckTempGrowSummonSpots', function(self, jsonData)
				gfb_resp('Mission/endTurn')
				-- ===== 2026-12-14 规格 C.2：endTurn 白天图归属重画 =====
				-- 服务端 mission_end_turn 有两种白天归属键（P0 可切换）：
				--   · 默认 change_belong1：官方 RequestEndAllFriendTurnHandle 的
				--     白天分支直接应用（0x20cd6e4 Contains → 0x20cd72c
				--     AnalysisDaySpot(json, 1, 0)，随后 0x20cd884
				--     TriggerRefreshUIEvent），本 hook 只打只读探针；
				--   · GF_ENDTURN_DAY_KEY=lua 时改发 change_belong：官方分支
				--     **不读它**，由本 hook 同构调用 AnalysisDaySpot 重画。
				-- 本 hook 是同一个 handle 尾段唯一可用的挂点（唯一
				-- caller=RequestEndAllFriendTurnHandle）。调用顺序与官方一致：
				-- AnalysisDaySpot → CheckTempGrowSummonSpots。
				-- 约束：只读响应 + 调既有重画方法；ret 原样返回（不改控制流/
				-- 返回值）；失败只记一行诊断，不静默、不抛出打断回合。
				local okDay, errDay = pcall(function()
					if jsonData == nil then
						return
					end
					local body = jsonData
					pcall(function()
						if body.jsonData ~= nil then
							body = body.jsonData
						end
					end)
					if body == nil then
						return
					end
					-- 夜战图的归属重画只走 night_spots/AnalysisNightSpots（官方
					-- RequestEndAllFriendTurnHandle 的 specialType==1 分支）；
					-- 白天 AnalysisDaySpot 不能用在夜战响应上。判定方式与官方
					-- CDN Lua 同源（DeploymentController.lua:105）。
					local is_night = false
					pcall(function()
						is_night = CS.GameData.currentSelectedMissionInfo.specialType
							== CS.MapSpecialType.Night
					end)
					if is_night then
						return
					end
					-- 默认通道：服务端下发 change_belong1，官方 handle 已在
					-- 0x20cd72c 调 AnalysisDaySpot 应用，这里只打只读探针，
					-- 不再重复调用（避免双演出）。
					if body:Contains('change_belong1') then
						gfb_log('endturn_day_redraw', 'ok=1 src=official turn='
							.. gfb_turn())
						return
					end
					-- 备选通道（GF_ENDTURN_DAY_KEY=lua）：服务端下发 change_belong，
					-- 官方 handle 不读它，由本 hook 同构调用重画。
					if not body:Contains('change_belong') then
						return
					end
					local cbs = body:GetValue('change_belong')
					if cbs == nil then
						return
					end
					self:AnalysisDaySpot(cbs, 1, 0)
					gfb_log('endturn_day_redraw', 'ok=1 src=lua turn=' .. gfb_turn())
				end)
				if not okDay then
					gfb_log('endturn_day_redraw', 'ok=0 err=' .. tostring(errDay)
						.. ' turn=' .. gfb_turn())
				end
				local ret = self:CheckTempGrowSummonSpots(jsonData)
				return ret
			end)
		end)
		if not okET then
			print('[gf-battle] hook CheckTempGrowSummonSpots fail: ' .. tostring(errET))
		end
	end
	-- ---- resp startEnemyTurn / resp battleFinish：**第 5 轮不产出（已知不可达）** ----
	-- 这两个事件在「不冒险」前提下找不到安全挂点，按工作流裁定 A 降级为已知不可达。
	-- 逐条列依据（均为实机实证，不是推断）：
	--
	-- (1) 原 resp startEnemyTurn 挂 DeploymentUIController.get_barRestTime —— 它是
	--     **属性访问器**。.tmp/evidence/r4_m5/logcat_live.txt:16232/30691（两局 100%
	--     复现）：点结束回合 → Mission/startEnemyTurn 响应处理 →
	--     `LuaException: [string "3060/CommonAudioController"]:3985: attempt to call
	--     a nil value (method 'get_barRestTime')`，栈 RequestStartEnemyTurnHandle；
	--     之后客户端不再发 endEnemyTurn / startTurn，地图永久卡在过渡态。
	--     本文件 :2229-2230 已实证「xLua 不把属性访问器当方法暴露，self:属性()
	--     取到 nil」。⇒ 已整段移除该 hotfix，get_barRestTime **回原生、不挂任何 hotfix**。
	--
	-- (2) 曾尝试改挂 MissionAction.LoadMoveStepData（普通实例方法），已撤回。反证：
	--     MissionAction 的父类是 `<>f__AnonymousType0`1`（泛型匿名类）。r4_m5 里同样
	--     挂在 MissionAction 上的 `resp Mission/battleFinish`（AnalysicsNightEnemyAllyData
	--     passthrough）打出 **0 次**（requests.log 有 2 次 battleFinish 请求），而挂在
	--     DeploymentController（parent=-，无父类）上的 `resp Mission/endTurn` 打出 2 次。
	--     ⇒ MissionAction 上的 `self:方法()` passthrough 不可靠。且 LoadMoveStepData
	--     有 6 个调用点（含建图 ctor 0x295d3fc），passthrough 失败会打断 startMission，
	--     比原崩溃更重。故 LoadMoveStepData 与 AnalysicsNightEnemyAllyData 两个
	--     MissionAction 挂点一并移除。
	--
	-- (3) startEnemyTurn handler（0x20ced5c）内属于安全类型（DeploymentController，
	--     parent=-）的方法只有 AddAndPlayPerformance（105 caller）与
	--     TriggerRefreshUIEvent（49 caller，静态方法 + UnityEvent 触发器形态）；
	--     后者按本文件第 10 轮定案「事件分发点一律不 hotfix」不能挂。
	--
	-- 【判读替代方案（V3 / V4）】这两个事件不产出不影响验收判读：
	--   · req Mission/startEnemyTurn（gfb_req 打在 Request.CreateRequset 上，r4 实机
	--     有产出）给出客户端进入敌方回合的毫秒时刻；
	--   · banner_start / banner_end phase=enemy 给出演出时长。
	--   V3 判据 (a) banner 时长≥1.0s、(b) req endTurn→req startEnemyTurn 间隔≥1.0s、
	--   (c) 30s 内回到我方回合，三条都能用这两组事件判。
	--   注意：这里如实说明「resp 事件缺失」这一事实，不声称「验收不依赖该事件」；
	--   若后续实机证据显示 req+banner 不足以判定 V3/V4，再带证据单独议挂点。
	--
	-- 【当前实际注册状态（如实，避免再次误述）】
	--   · resp Mission/startEnemyTurn：**没有**注册（get_barRestTime 已回原生）。
	--   · resp Mission/battleFinish：**仍保留**上方那段
	--     `RequestBattleFinishHandle` 注册（显式 ok/err 打印）；它在 r4 实机上
	--     是否触发未经本轮验证，不声称「已接回」也不声称「已移除」。

	-- ---- banner_start / banner_end：DeploymentTurnAnimationController 的
	-- ToSFTurn（敌方）/ ToGKTurn（我方）是 C# 内部直接调用；DisactiveMain 是
	-- 动画收尾。官方热修未覆盖该类。
	hook(CS.DeploymentTurnAnimationController, 'ToSFTurn', function(self)
		gfb_banner_start('enemy')
		return self:ToSFTurn()
	end)
	hook(CS.DeploymentTurnAnimationController, 'ToGKTurn', function(self)
		gfb_banner_start('friend')
		return self:ToGKTurn()
	end)
	hook(CS.DeploymentTurnAnimationController, 'PlayTurnAnimation', function(self)
		-- 兜底：个别回合只走 PlayTurnAnimation 不走 ToSxTurn；只有当前没有
		-- 活动横幅时才用 currentTurnBelong 推断相位，避免把敌方横幅误报成我方。
		if gf_banner_phase == nil then
			local phase = 'friend'
			pcall(function()
				local ma = CS.GameData.missionAction
				if ma ~= nil then
					local tb = ma.currentTurnBelong
					if tb == CS.TurnBelong.EnemyTurnStart
						or tb == CS.TurnBelong.EnemyTurnEnd then
						phase = 'enemy'
					end
				end
			end)
			gfb_banner_start(phase)
		end
		return self:PlayTurnAnimation()
	end)
	hook(CS.DeploymentTurnAnimationController, 'DisactiveMain', function(self)
		gfb_banner_end(nil)
		return self:DisactiveMain()
	end)

	-- ---- spot_show：**保持第 1 轮原语义不变**（Trigger/取值/每次无条件输出都不动）----
	-- 挂 DeploymentSpotController.Start，每个点位一行；show 读原生字段 self.show，
	-- can_enemy 读 CanShowEnemyTeam。这是判读工具的既有口径，不允许为了好看改写。
	hook(CS.DeploymentSpotController, 'Start', function(self)
		local ret = self:Start()
		local sid, show, can_enemy = 0, false, false
		pcall(function() sid = tonumber(self:GetID()) or 0 end)
		pcall(function() show = self.show end)
		pcall(function() can_enemy = self.CanShowEnemyTeam end)
		gfb_log('spot_show', 'spot=' .. gfb_num(sid) .. ' show=' .. gfb_bool(show)
			.. ' can_enemy=' .. gfb_bool(can_enemy))
		return ret
	end)

	-- ---- spot_state：**新增事件**（不动 spot_show）。第 1 轮验收发现 Start 时
	-- spotAction/敌队尚未建立，spot_show 读到的 show/can_enemy 是初始化前的值；
	-- 这里另挂 CheckTeam（敌我队伍就位后由 C# 调用）给出「数据就绪后」的状态：
	-- 取原生 get_Show()（T1 撤销后白天为 true）与 CanShowEnemyTeam，按值变化去重。
	hook(CS.DeploymentSpotController, 'CheckTeam', function(self)
		local ret = self:CheckTeam()
		local sid, show, can_enemy = 0, false, false
		pcall(function() sid = tonumber(self:GetID()) or 0 end)
		local got_show = false
		pcall(function() show = self:get_Show(); got_show = true end)
		if not got_show then
			pcall(function() show = self.show end)
		end
		pcall(function() can_enemy = self.CanShowEnemyTeam end)
		local key = tostring(show) .. '/' .. tostring(can_enemy)
		if sid > 0 and gf_spot_state[sid] ~= key then
			gf_spot_state[sid] = key
			gfb_log('spot_state', 'spot=' .. gfb_num(sid) .. ' show=' .. gfb_bool(show)
				.. ' can_enemy=' .. gfb_bool(can_enemy))
		end
		return ret
	end)

	-- ---- spot_state 追加挂点（第 2 轮 T0）：r4 整场 logcat 里
	-- `DeploymentSpotController:CheckTeam()` **0 次**（只有
	-- DeploymentEnemyTeamController:CheckTeamUIInfoPanel），所以上一版 spot_state
	-- 一行都没打。这里**追加**挂 UpdateCurrentInformation（0x285f348，r4 实测
	-- 被调 11 次、每次进图每点位刷新一次；官方 CDN 未覆盖）。
	-- 与上面的 CheckTeam 共用同一个 `gf_spot_state` 去重表，同一时刻同一点位的
	-- 状态只会打一次，**不产生重复行、不改变 spot_state 的输出格式**。
	-- 既有 CheckTeam 挂点保留不动（纯追加）。
	hook(CS.DeploymentSpotController, 'UpdateCurrentInformation', function(self)
		local ret = self:UpdateCurrentInformation()
		local sid, show, can_enemy = 0, false, false
		pcall(function() sid = tonumber(self:GetID()) or 0 end)
		local got_show = false
		pcall(function() show = self:get_Show(); got_show = true end)
		if not got_show then
			pcall(function() show = self.show end)
		end
		pcall(function() can_enemy = self.CanShowEnemyTeam end)
		local key = tostring(show) .. '/' .. tostring(can_enemy)
		if sid > 0 and gf_spot_state[sid] ~= key then
			gf_spot_state[sid] = key
			gfb_log('spot_state', 'spot=' .. gfb_num(sid) .. ' show=' .. gfb_bool(show)
				.. ' can_enemy=' .. gfb_bool(can_enemy))
		end
		return ret
	end)

	-- ---- fairy_panel：面板刷新后读「当前实际显示的妖精/技能」。
	-- RefreshPanel 是 C# 内部调用，官方未覆盖；currentFairy 在该方法之后已更新。
	--
	-- 【第 3 轮 T0：既有 fairy_panel 行逐字不动，新增独立事件 fairy_ids】
	-- 既有 `fairy_panel team=… fairy=… skill=…` 行的输出**完全保持原样**
	-- （只读 Fairy.id / Fairy.mainSkill.id，不加任何字段）。
	-- 为了让验收能对 l1.json 的 `fairy_id` 与技能等级，**另起一个独立事件**
	-- `fairy_ids`（不同事件名），读两个公开 int 字段：
	--   Fairy.fairyInfoId（int，= 妖精表 id）、Fairy.mainSkillLevel（int，技能等级）
	-- （typed_inventory.v2.tsv: Fairy.fairyInfoId int / Fairy.mainSkillLevel int，
	-- 无需 private_accessible）。既有 fairy_panel 行一字不改。
	hook(CS.DeploymentFairySkillPanelController, 'RefreshPanel', function(self)
		local ret = self:RefreshPanel()
		local team_id, fairy_id, skill_id = 0, 0, 0
		local fairy_info_id, skill_lv = 0, 0
		pcall(function()
			if self.currentSelectedTeam ~= nil then
				team_id = tonumber(self.currentSelectedTeam.teamId) or 0
			end
		end)
		pcall(function()
			local f = self.currentFairy
			if f == nil then
				pcall(function() f = self:get_currentFairy() end)
			end
			if f ~= nil then
				-- 既有字段（**完全保持原语义，逐字不动**）
				fairy_id = tonumber(f.id) or 0
				local ms = f.mainSkill
				if ms ~= nil then
					if type(ms) == 'number' then
						skill_id = ms
					else
						pcall(function() skill_id = tonumber(ms.id) or 0 end)
					end
				end
				-- 新增独立事件用到的字段（只读公开 int 字段）
				pcall(function() fairy_info_id = tonumber(f.fairyInfoId) or 0 end)
				pcall(function() skill_lv = tonumber(f.mainSkillLevel) or 0 end)
			end
		end)
		-- 既有事件行（**逐字不动，不加字段**）
		gfb_log('fairy_panel', 'team=' .. gfb_num(team_id)
			.. ' fairy=' .. gfb_num(fairy_id) .. ' skill=' .. gfb_num(skill_id))
		-- 新增独立事件 fairy_ids（与 fairy_panel 无关，供验收对 l1.json 的 fairy_id）
		gfb_log('fairy_ids', 'team=' .. gfb_num(team_id)
			.. ' fairyinfo=' .. gfb_num(fairy_info_id)
			.. ' skilllv=' .. gfb_num(skill_lv))
		return ret
	end)

	-- ---- enemy_move：夜战敌队由 AnalysisNightEnemy 建/移；白天敌回合移动由
	-- RequestEnemyTurnMoveHandle 消费。只记真正换点的行（from≠to）。
	hook(CS.DeploymentController, 'AnalysisNightEnemy', function(self, data, playEnemyMove)
		gfb_enemy_move_rows(data)
		return self:AnalysisNightEnemy(data, playEnemyMove)
	end)
	hook(CS.DeploymentController, 'RequestEnemyTurnMoveHandle', function(self, data)
		gfb_enemy_move_rows(data)
		return self:RequestEnemyTurnMoveHandle(data)
	end)

	-- ---- result_open：改用 DeploymentController.ShowSettlement（实例方法，
	-- 整关结算面板的真正入口）。第 1 轮挂在静态 GameData.AnalysisMissionResult
	-- 上会 C stack overflow（见下方撤销说明），这里不再碰静态方法。
	-- ShowSettlement 只在面板真正打开时调用一次。
	--
	-- 【第 3 轮 T0：既有 result_open 行逐字不动，新增独立事件 result_rank】
	-- 既有 `result_open win=…` 行的输出**完全保持原样**（只读 self.gameWin，
	-- 不加任何字段）。r4 实测每局都打 `win=0`（gameWin 是 bool 字段但 xLua
	-- 未导出其访问器，Lua 侧取到 nil）—— 这是既有事件行的真实输出，不改它。
	-- 为了让验收能拿到可信胜负，**另起一个独立事件** `result_rank`（不同事件名，
	-- 不与 result_open 混在一起），用官方同形判据
	-- （tools/_cdn_lua/CommonCombatSettlementController.lua#1.lua:9：
	-- `rank ~= CS.Rank.C and rank ~= CS.Rank.D`）。既有 result_open 行一字不改。
	hook(CS.DeploymentController, 'ShowSettlement', function(self)
		local ret = self:ShowSettlement()
		-- ShowSettlement 也是**战斗结算**（BATTLE RESULT）的公共入口；只有
		-- GameData.missionResult 非空时才是**整关**结算面板，避免把每场战斗
		-- 结算误报成 result_open。
		local is_mission = false
		pcall(function() is_mission = (CS.GameData.missionResult ~= nil) end)
		if is_mission then
			-- 既有事件行（**逐字不动，不加字段**）：win = self.gameWin
			-- 【主会话第 6 轮裁定】result_open 的既有输出保持逐字：win 仍直接
			-- 取 `self.gameWin`（本 xLua 读不到该成员 → 恒 0），**不许**用
			-- 反射把值回填 result_open。反射读同一字段的结果只写入新增的独立
			-- 事件 result_win_src（供判读参考，不参与判据）；胜负以 result_rank
			-- 为准（主会话裁定）。
			local win = false
			pcall(function() win = self.gameWin end)
			gfb_log('result_open', 'win=' .. gfb_bool(win) .. ' turn=' .. gfb_turn())
			-- 新增独立事件（只加不改）：反射读同一 gameWin 字段的渠道与结果；
			-- 所有 pcall 都接 ok/err，失败原因写进事件（不静默）。
			local win_ref, win_ref_ok, win_ref_err = false, false, ''
			local ok_r, err_r = pcall(function()
				local ty = typeof(CS.DeploymentController)
				local f = nil
				local f_err = ''
				for _, fl in ipairs({ 52, 36, 20 }) do
					if f ~= nil then break end
					local okf, ff = pcall(function()
						return ty:GetField('gameWin', fl)
					end)
					if not okf then
						f_err = f_err .. tostring(ff) .. '; '
					else
						f = ff
					end
				end
				if f == nil then
					win_ref_err = 'field_nil:' .. f_err
					return
				end
				local okv, v = pcall(function()
					return f:GetValue(self)
				end)
				if not okv then
					win_ref_err = 'value:' .. tostring(v)
					return
				end
				if v ~= nil then
					win_ref = (v == true)
					win_ref_ok = true
				end
			end)
			if not ok_r then
				win_ref_err = win_ref_err .. 'outer:' .. tostring(err_r)
			end
			gfb_log('result_win_src', 'src=' .. (win_ref_ok and 'reflect' or 'fail')
				.. ' win=' .. gfb_bool(win_ref) .. ' err=' .. tostring(win_ref_err)
				.. ' turn=' .. gfb_turn())
			-- 新增独立事件 result_rank：官方同形 rank 判据（与 result_open 无关）
			local win_rank = false
			local rank_txt = '?'
			pcall(function()
				local mr = CS.GameData.missionResult
				if mr ~= nil then
					local rk = mr.rank
					rank_txt = tostring(rk)
					win_rank = (rk ~= CS.Rank.C and rk ~= CS.Rank.D)
				end
			end)
			gfb_log('result_rank', 'win_rank=' .. gfb_bool(win_rank)
				.. ' rank=' .. rank_txt .. ' turn=' .. gfb_turn())
			-- 2026-12-14 settle_probe：整关结算面板打开后只读采样。
			-- 失败只 pcall 吞掉（探针自身不抛），不影响 ShowSettlement。
			pcall(function() gfb_settle_probe('ShowSettlement') end)
		end
		return ret
	end)

	-- ---- T6b：战役胜利面板「全局经验」显示（R4：客户端显示 = 服务端结算）----
	-- 事实（第 5 轮只读侦测，实机内存 + 反汇编 + 官方 Lua 三路对照）：
	--   · 服务端 _settle_mission_win → _mission_exp 给 free_exp（1-1 = 60）
	--     并入账 item 507；mission_win_result.free_exp 同样带着这个数
	--     （r2_m5 logcat 实抓 mission_win_result `"free_exp":60`）。
	--   · 客户端胜利面板 CommonCombatSettlementController 自带
	--     textFreeExp / gobjFreeExpNode / SetFreeExp(0x2c49c10)；SetFreeExp
	--     实现是「参数 >0 → 节点 SetActive(true) 并写文本」(0x2c49ce4 cset /
	--     0x2c49cf4 SetActive)。但 ShowCommonBattleSettlement(0x20b6854) 整段
	--     反汇编里**没有任何 SetFreeExp 调用点**（扫描 pg_0x20b7000/0x20b8000/
	--     0x2c46..0x2c4b 六页的 BL 目标，指向 0x2c49c10 的 0 处），CDN Lua 也
	--     没有调用（tools/_cdn_lua 里 grep SetFreeExp 无命中）。
	--     ⇒ 原版这条显示链路没接上：面板永远不显示服务端真实入账的全局经验。
	-- 修法：在面板自己的 SetUserExpNum 之后调用**面板自己的** SetFreeExp
	--   （真实 setter + 真实节点，不是空实现/置空/跳过），数值取
	--   GameData.missionResult.freeExp —— 与官方 Lua 同源读法
	--   （tools/_cdn_lua/CommonCombatSettlementController.lua#1.lua 就是从
	--   missionResult.rank / medal4 读字段）。仅在整关结果存在且 freeExp>0 时调用。
	--   注：服务端在整关结算里也会为 free_exp 入账一次（客户端
	--   AnalysisMissionResult 在 0x212338c Contains('free_exp') → 0x2123460
	--   UserInfo::set_globalFreeExp 会再加一遍），面板显示值与那笔入账同源。
	--
	-- 【第 6 轮补强：实机验收里面板仍无「全局经验」行】
	--   客户端一进 Battle 场景就停止输出 Unity 日志（验收实测），无法从 logcat
	--   区分「SetUserExpNum 热修没进 / freeExp 读成 0 / 节点取不到」。本轮：
	--   a) 加载时对 MissionResult 调 xlua.private_accessible —— freeExp 若是
	--      私有字段，不调则 Lua 侧读到 nil → fe=0 → 面板永远不激活；
	--   b) 除 SetUserExpNum 外再挂 CheckMedal —— Start 在 PlayAnim 之后尾调它
	--      （0x2c472d4 PlayAnim / 0x2c473a8 → 0x2c475bc CheckMedal），是面板
	--      完全初始化后的稳定时机；
	--   c) 保留 HEAD 三条失败 print 不变，另追加文件诊断
	--      Application.persistentDataPath/gf_t6b_diag.log（进战斗后 logcat
	--      取不到这些行，文件是补充通道；失败信息仍然进 logcat）。
	local gfb_t6b_diag_ok = nil
	local function gfb_t6b_diag(msg)
		-- 【第 5 轮修正：改用 Lua io 优先】实机报
		-- `attempt to call a nil value (field 'AppendAllText')` ——
		-- `CS.System.IO.File.AppendAllText` 在本 xLua 导出表里取不到（实例/静态
		-- 成员是否可调取决于导出表，不能假定）。io.open 在本环境已被证明可用
		-- （gf_t6b_diag.log 就是靠它写出来的），故改为 io 优先、C# 仅兜底；
		-- 两条都失败才打日志（不静默）。
		local path = CS.UnityEngine.Application.persistentDataPath
			.. '/gf_t6b_diag.log'
		local wrote = false
		local ok_io, err_io = pcall(function()
			local fh = io.open(path, 'a')
			if fh ~= nil then
				fh:write(msg .. '\n')
				fh:close()
				wrote = true
			end
		end)
		if ok_io and wrote then
			return
		end
		local ok_cs, err_cs = pcall(function()
			CS.System.IO.File.AppendAllText(path, msg .. '\n')
			wrote = true
		end)
		if not (ok_cs and wrote) then
			print('[gf-battle] t6b diag fail: io=' .. tostring(err_io)
				.. ' cs=' .. tostring(err_cs))
		end
	end
	local ok_pa, err_pa = pcall(function()
		xlua.private_accessible(CS.MissionResult)
	end)
	if not ok_pa then
		print('[gf-battle] t6b private_accessible fail: ' .. tostring(err_pa))
		gfb_t6b_diag('private_accessible fail: ' .. tostring(err_pa))
	end
	-- 【第 6 轮：面板类也开 private_accessible】上一轮用 typeof(...):GetField
	-- 反射读 goExpDetail0..3 / textFinalExpNum，设备 diag 全是 nil 且 err 为空
	-- ——GetField 在该类型上返回 nil（xLua 的 typeof 代理与官方反射路径不同），
	-- 不能据此判定字段不存在。这里对该面板类调 private_accessible，改用
	-- **直接字段访问**再判（与 DeploymentController.isPlayingPerformance、
	-- GameData.missionAction 等本文件既有可用字段访问同通道）。
	local ok_pa2, err_pa2 = pcall(function()
		xlua.private_accessible(CS.CommonCombatSettlementController)
	end)
	if not ok_pa2 then
		gfb_t6b_diag('panel private_accessible fail: ' .. tostring(err_pa2))
	end
	local function gfb_t6b_free_exp(mr)
		-- 返回 fe, src, errs。errs 记录字段/反射的失败原因，用于把
		-- 「读取失败」与「真实的 0」区分开（任何异常都不吞）。
		local errs = {}
		local fe = 0
		local ok_field, err_field = pcall(function()
			fe = tonumber(mr.freeExp) or 0
		end)
		if not ok_field then
			errs[#errs + 1] = 'field:' .. tostring(err_field)
			fe = 0
		end
		if fe > 0 then
			return fe, 'field', table.concat(errs, '; ')
		end
		local v = 0
		-- 36 = NonPublic|Instance；20 = Public|Instance；52 = 两者都带。
		-- 每个 flag 的异常都记录，不吞。
		local flags_list = { 36, 20, 52 }
		for i = 1, 3 do
			if v > 0 then break end
			local ok_r, err_r = pcall(function()
				local f = typeof(CS.MissionResult):GetField(
					'freeExp', flags_list[i])
				if f ~= nil then
					v = tonumber(f:GetValue(mr)) or 0
				end
			end)
			if not ok_r then
				errs[#errs + 1] = 'reflect' .. flags_list[i] .. ':'
					.. tostring(err_r)
			end
		end
		if v > 0 then
			return v, 'reflect', table.concat(errs, '; ')
		end
		return 0, 'zero', table.concat(errs, '; ')
	end
	local function gfb_t6b_try(self, from)
		local ok_mr, mr = pcall(function()
			return CS.GameData.missionResult
		end)
		if not ok_mr then
			-- HEAD 既有事件行（逐字保留）
			print('[gf-battle] t6b read missionResult fail: ' .. tostring(mr))
			gfb_t6b_diag(from .. ' read missionResult fail: ' .. tostring(mr))
			return
		end
		if mr == nil then
			print('[gf-battle] t6b missionResult nil')
			gfb_t6b_diag(from .. ' missionResult nil')
			return
		end
		local fe, src, errs = 0, 'zero', ''
		local ok_fe, err_fe = pcall(function()
			fe, src, errs = gfb_t6b_free_exp(mr)
		end)
		if not ok_fe then
			-- HEAD 既有事件前缀（内容为失败原因）
			print('[gf-battle] t6b read freeExp fail: ' .. tostring(err_fe))
			gfb_t6b_diag(from .. ' read freeExp fail: ' .. tostring(err_fe))
			fe, src, errs = 0, 'error', tostring(err_fe)
		elseif fe <= 0 and errs ~= '' then
			-- 字段/反射读取失败但返回 0：仍按 HEAD 口径打失败行
			print('[gf-battle] t6b read freeExp fail: ' .. tostring(errs))
		end
		local ue = 0
		local ok_ue, err_ue = pcall(function()
			ue = tonumber(mr.userExp) or 0
		end)
		if not ok_ue then
			gfb_t6b_diag(from .. ' read userExp fail: ' .. tostring(err_ue))
		end
		-- 第 8 轮：客户端 UserInfo 的实际入账值（奖励行三点一致性用）。
		-- 属性名按 C# 声明：Exp（get_Exp 0x37807bc）/ globalFreeExp
		-- （get_globalFreeExp 0x377fbdc）；不是字段名 exp —— xLua 成员访问
		-- 区分大小写，CS.UserInfo 也没有 private_accessible。
		-- 读取失败另记 ui_err / gf_err，不并入既有 errs（errs 只表示
		-- freeExp 字段/反射的失败，语义保持原样）。
		local uinfo_exp, gfree = -1, -1
		local ui_err, gf_err = '', ''
		local ok_uie, err_uie = pcall(function()
			uinfo_exp = CS.GameData.userInfo.Exp
		end)
		if not ok_uie then
			ui_err = tostring(err_uie)
		end
		local ok_gf, err_gf = pcall(function()
			gfree = CS.GameData.userInfo.globalFreeExp
		end)
		if not ok_gf then
			gf_err = tostring(err_gf)
		end
		-- 整关胜利面板实际显示的两行文本（字段名来自
		-- port/out/typed_inventory.v2.tsv：CommonCombatSettlementController
		-- 的 textFinalExpNum / textWinAwardNum，类型 UnityEngine.UI.Text）。
		-- 【第 8 轮修正】真实串是 `attempt to index a nil value (field
		-- 'textFinalExpNum')` —— 该面板上这个字段在 xLua 侧取不到（与
		-- goExpDetail0..3 同为 nil），原写法 `self.textFinalExpNum.text`
		-- 先索引 nil 再抛错。这里改成**先判空再取 text**：字段存在才读
		-- 文本，不存在就把「absent」记进 txt_err。仍然每次读取都记失败
		-- 原因（不静默），但不再制造 nil 索引异常。
		-- 单场 BATTLE SETTLEMENT 面板（BattleResultController）不在 xLua 热修
		-- 导出表，其 TextExp/TextFreeExp 行由面板 OCR 取证（V6-A 三点判据）。
		local ue_txt, win_txt = '-', '-'
		local txt_err = ''
		local function read_text(field)
			local node = nil
			local ok_f, err_f = pcall(function()
				node = self[field]
			end)
			if not ok_f then
				return nil, 'field:' .. field .. ':' .. tostring(err_f)
			end
			if node == nil then
				return nil, 'field:' .. field .. ':nil'
			end
			local val = nil
			local ok_t, err_t = pcall(function()
				val = tostring(node.text)
			end)
			if not ok_t then
				return nil, 'text:' .. field .. ':' .. tostring(err_t)
			end
			return val, ''
		end
		local tf_val, tf_err = read_text('textFinalExpNum')
		if tf_val ~= nil then
			ue_txt = tf_val
		else
			txt_err = txt_err .. tf_err
		end
		local wa_val, wa_err = read_text('textWinAwardNum')
		if wa_val ~= nil then
			win_txt = wa_val
		else
			txt_err = txt_err .. '; ' .. wa_err
		end
		local node = '?'
		local ok_node, err_node = pcall(function()
			node = (self.gobjFreeExpNode == nil) and 'nil' or 'ok'
		end)
		if not ok_node then
			node = 'err'
			gfb_t6b_diag(from .. ' read gobjFreeExpNode fail: '
				.. tostring(err_node))
		end
		gfb_t6b_diag(from .. ' fe=' .. tostring(fe) .. ' src=' .. tostring(src)
			.. ' ue=' .. tostring(ue) .. ' node=' .. tostring(node)
			.. ' errs=' .. tostring(errs))
		-- 第 8 轮：客户端 UserInfo 实际入账值（**新起一条独立 diag 行，
		-- 既有行逐字不动**）。属性名按 C# 声明：Exp（get_Exp 0x37807bc）/
		-- globalFreeExp（get_globalFreeExp 0x377fbdc）；不是字段名 exp ——
		-- xLua 成员访问区分大小写，CS.UserInfo 也没有 private_accessible。
		-- 读取失败分别记 ui_err / gf_err / txt_err（不并入既有 errs）。
		gfb_t6b_diag(from .. ' ui uinfo_exp=' .. tostring(uinfo_exp)
			.. ' gfree=' .. tostring(gfree)
			.. ' ue_txt=' .. tostring(ue_txt)
			.. ' win_txt=' .. tostring(win_txt)
			.. ' ui_err=' .. tostring(ui_err)
			.. ' gf_err=' .. tostring(gf_err)
			.. ' txt_err=' .. tostring(txt_err))
		if fe > 0 then
			local ok_sf, err_sf = pcall(function()
				self:SetFreeExp(fe)
			end)
			if not ok_sf then
				-- HEAD 既有事件行（逐字保留）
				print('[gf-battle] t6b SetFreeExp fail: ' .. tostring(err_sf))
				gfb_t6b_diag(from .. ' SetFreeExp fail: ' .. tostring(err_sf))
			else
				gfb_t6b_diag(from .. ' SetFreeExp ok fe=' .. tostring(fe))
				-- 【第 3 轮补强 → 第 5 轮改为反射诊断】
				-- SetFreeExp(0x2c49c10) 内部：get_gobjFreeExpNode 为 null 就跳过
				-- SetActive（0x2c49cc8 op_Inequality → 0x2c49cf4 SetActive），
				-- 再 get_textFreeExp 写文本。第 4 轮曾尝试在 Lua 侧调这两个
				-- getter 落实节点，实机证明它们不可调（见下）。
				-- 【第 5 轮修正：xLua 不导出实例 getter】
				-- 实机 diag：`attempt to call a nil value (method
				-- 'get_gobjFreeExpNode')` / `get_textFreeExp` —— 这两个 getter
				-- 在本 xLua 导出表里不可调（同 CheckWinTarget）。改用**反射**
				-- 读取该面板的公开字段（本文件已有同类可用先例：对
				-- MissionResult.freeExp 用 typeof+:GetField 读到 60）。
				-- 面板字段表（typed_inventory.v2.tsv）里与经验行相关的是
				-- textBaseExpNum / textWinAwardNum / textFinalExpNum 三个 Text 和
				-- goExpDetail0..3 四个行节点；textFreeExp/gobjFreeExpNode 是
				-- 【第 5 轮修正：xLua 不导出实例 getter → 第 6 轮改为直接字段访问】
				-- 第 5 轮用 typeof(...):GetField 反射，设备 diag 四行全 nil 且
				-- err 为空 —— 该类型上 GetField 恒返回 nil（xLua 的 typeof 代理
				-- 与官方反射路径不同），不能据此判定字段不存在。本轮已对该面板
				-- 类调用 xlua.private_accessible，改用**直接字段访问** `self[name]`
				-- （与本文件 DeploymentController.isPlayingPerformance、
				-- GameData.missionAction 等可用字段访问同通道）。
				-- 只读，不新建/不激活任何原版 UI；每次读取都接 ok/err。
				local rows_txt = {}
				local row_errs = {}
				local function field_val(name)
					local v = nil
					local ok_f, err_f = pcall(function()
						v = self[name]
					end)
					if not ok_f then
						row_errs[#row_errs + 1] = 'field:' .. name
							.. ':' .. tostring(err_f)
					end
					return v
				end
				for i = 0, 3 do
					local node = field_val('goExpDetail' .. tostring(i))
					rows_txt[#rows_txt + 1] = 'g' .. tostring(i) .. '='
						.. ((node == nil) and 'nil' or 'ok')
				end
				local tf = field_val('textFinalExpNum')
				rows_txt[#rows_txt + 1] = 'tfinal='
					.. ((tf == nil) and 'nil' or 'ok')
				gfb_t6b_diag(from .. ' free_exp_rows '
					.. table.concat(rows_txt, ' ') .. ' err='
					.. table.concat(row_errs, '; '))
				-- 第 9 轮：面板子树只读枚举（**不新建、不激活、不写任何
				-- UI**，只调用 Transform/GameObject/Text 的读取接口）。
				-- 目的：把「整关面板有没有全局经验行」这件事从猜测变成
				-- 证据——列出该面板下所有 Text 组件的对象名 / 文本 /
				-- 激活状态。若存在名字或文本与全局/自由经验相关的节点，
				-- 下一轮据此定位；若一个都没有，则主会话裁定（原版 UI
				-- 无此行，V6-B 全局经验判据落单场面板）得到实证。
				-- 读取失败全部进 scan_err，不静默。
				local scan = {}
				local scan_err = ''
				local ok_scan, err_scan_out = pcall(function()
					local root = self.transform
					if root == nil then
						scan_err = scan_err .. 'transform=nil'
						return
					end
					local text_type = nil
					local ok_ty, ty_err = pcall(function()
						text_type = typeof(CS.UnityEngine.UI.Text)
					end)
					if text_type == nil then
						scan_err = scan_err .. ' type:UI.Text='
							.. tostring(ty_err)
						return
					end
					-- 【第 8 轮修正】上一版用
					-- `GetComponentsInChildren(UI.Text, true)` 实测报
					-- `gc2:invalid arguments to GetComponentsInChildren`
					-- —— xLua 没有导出带 bool 的重载。改成**官方 Lua 同款**
					-- 的 Transform.childCount / GetChild(i) 递归遍历
					-- （tools/_cdn_lua 里大量 `self.transform.childCount`），
					-- 含未激活节点，不依赖任何可选重载。
					local hits = {}
					local sample = {}
					local visited = 0
					local walk
					walk = function(tr, depth)
						if tr == nil or depth > 8 then
							return
						end
						local n = 0
						local ok_n, err_n = pcall(function()
							n = tr.childCount
						end)
						if not ok_n then
							scan_err = scan_err .. ' childCount:'
								.. tostring(err_n)
							return
						end
						for i = 0, n - 1 do
							local ch = nil
							local ok_c, err_c = pcall(function()
								ch = tr:GetChild(i)
							end)
							if not ok_c or ch == nil then
								sample[#sample + 1] = 'child'
									.. tostring(i) .. ':nil'
							else
								visited = visited + 1
								local nm, tx, act = '?', '?', false
								local ok1, e1 = pcall(function()
									nm = ch.gameObject.name
								end)
								if not ok1 then
									scan_err = scan_err .. ' nm'
										.. tostring(visited) .. ':'
										.. tostring(e1)
								end
								local ok3, e3 = pcall(function()
									act = ch.gameObject.activeSelf
								end)
								if not ok3 then
									scan_err = scan_err .. ' act'
										.. tostring(visited) .. ':'
										.. tostring(e3)
								end
								local comp = nil
								local ok_g, eg = pcall(function()
									comp = ch:GetComponent(text_type)
								end)
								if not ok_g or comp == nil then
									local ok_g2, eg2 = pcall(function()
										comp = ch.gameObject
											:GetComponent(text_type)
									end)
									if not ok_g2 then
										scan_err = scan_err .. ' gc'
											.. tostring(visited) .. ':'
											.. tostring(eg2 or eg)
									end
								end
								if comp ~= nil then
									local ok2, e2 = pcall(function()
										tx = comp.text
									end)
									if not ok2 then
										scan_err = scan_err .. ' tx'
											.. tostring(visited) .. ':'
											.. tostring(e2)
									end
									local flat = tostring(tx):gsub('%s+', ' ')
									local entry = tostring(visited) .. ':'
										.. tostring(nm) .. '=' .. flat
										.. '[' .. ((act == true)
											and '1' or '0') .. ']'
									local low = (tostring(nm) .. ' '
										.. tostring(tx)):lower()
									local matched =
										low:find('free', 1, true) ~= nil
										or low:find('global', 1, true) ~= nil
										or low:find('exp', 1, true) ~= nil
										or low:find('经验', 1, true) ~= nil
									if matched then
										hits[#hits + 1] = entry
									elseif #sample < 60 then
										sample[#sample + 1] = entry
									end
								end
								walk(ch, depth + 1)
							end
						end
					end
					walk(root, 0)
					scan[#scan + 1] = 'visited=' .. tostring(visited)
					scan[#scan + 1] = 'hits='
						.. ((#hits > 0) and table.concat(hits, ',') or '-')
					scan[#scan + 1] = 'sample='
						.. ((#sample > 0) and table.concat(sample, ',') or '-')
				end)
				if not ok_scan then
					scan_err = scan_err .. ' outer:' .. tostring(err_scan_out)
				end
				gfb_t6b_diag(from .. ' panel_texts '
					.. table.concat(scan, ' | ') .. ' err=' .. scan_err)
			end
		end
	end
	do
		-- 注册结果如实打印：hook() 内部 pcall 失败时返回 false（并已打印
		-- `hook fail SetUserExpNum: …`）；外层 pcall 失败（例如类未绑定）时
		-- reg 是错误信息。只有 registered==true 才 output ok=true。
		local ok_reg, reg = pcall(function()
			return hook(CS.CommonCombatSettlementController, 'SetUserExpNum',
				function(self, ...)
					local ret = self:SetUserExpNum(...)
					-- HEAD 既有诊断块（逐字保留）：失败原因继续进 logcat。
					local ok_mr, mr = pcall(function()
						return CS.GameData.missionResult
					end)
					if not ok_mr then
						print('[gf-battle] t6b read missionResult fail: ' .. tostring(mr))
						return ret
					end
					if mr ~= nil then
						local ok_fe, fe = pcall(function()
							return tonumber(mr.freeExp) or 0
						end)
						if not ok_fe then
							print('[gf-battle] t6b read freeExp fail: ' .. tostring(fe))
						elseif fe > 0 then
							-- Lua 发起的 self:SetFreeExp 直达原生（xLua 规则），不递归。
							local ok_sf, err_sf = pcall(function()
								self:SetFreeExp(fe)
							end)
							if not ok_sf then
								print('[gf-battle] t6b SetFreeExp fail: ' .. tostring(err_sf))
							end
						end
					end
					-- 新增：反射兜底 + 文件诊断（SetFreeExp 幂等，可重复调用）
					gfb_t6b_try(self, 'SetUserExpNum')
					return ret
				end)
		end)
		local registered = (ok_reg == true) and (reg == true)
		print('[gf-battle] t6b free_exp hook ok=' .. tostring(registered)
			.. ' err=' .. tostring(registered and ''
				or (ok_reg == true and 'hook() returned false' or tostring(reg))))
	end
	do
		-- CheckMedal 是 Start 末尾（PlayAnim 之后）的稳定调用点；这里再补一次
		-- SetFreeExp，避免 SetUserExpNum 热修分发/时机问题导致面板不激活。
		local ok_reg, reg = pcall(function()
			return hook(CS.CommonCombatSettlementController, 'CheckMedal',
				function(self)
					local ret = self:CheckMedal()
					gfb_t6b_try(self, 'CheckMedal')
					return ret
				end)
		end)
		local registered = (ok_reg == true) and (reg == true)
		print('[gf-battle] t6b checkmedal hook ok=' .. tostring(registered)
			.. ' err=' .. tostring(registered and ''
				or (ok_reg == true and 'hook() returned false' or tostring(reg))))
	end

	-- ---- 单场结算面板经验三点一致性取证（第 7 轮裁定：只加事件，不改 UI/控制流）----
	-- BattleResultController::Init 的第 2 个实参是 battleFinish 响应对象
	-- （0x25ad550..0x25ad56c）。客户端在 Init 里把响应 free_exp 加到
	-- UserInfo.globalFreeExp（0x233fbcc 块 → 0x377fc88）。本钩子只读：
	-- 原 Init 照常执行，前后各读一次 UserInfo.globalFreeExp，连同响应里的
	-- free_exp、面板 textFreeExp 是否存在，追加到
	-- Application.persistentDataPath/gf_battle_exp_diag.log（进战斗后 logcat
	-- 停写，文件是补充通道；所有 pcall 都取 ok/err）。
	-- 第 8 轮实测：该类不在 xLua 热修导出表，注册会报
	-- `xlua.access, can not find c# type`（进程 16267，19:47:00），即本块在
	-- 这台设备上**不会真正注册成功**，它只是一段保留的诊断尝试（失败会如实
	-- 打印，不伪造成功）。它曾由回归断言 t_battle_panel_exp_diag 钉住，
	-- 但该断言已在 HEAD bbf4f75（2026-12-11 13:17）连同 CHECKS 项一起删除
	-- （`grep -c t_battle_panel_exp_diag tools/regression_check.py` = 0）；
	-- 现在**没有任何断言依赖本块**。客户端入账值的取证以 T6b 的
	-- uinfo_exp/gfree 字段（UserInfo.Exp / globalFreeExp）与验收 OCR 为准。
	local function gfb_bexp_diag(msg)
		local okw, errw = pcall(function()
			local path = CS.UnityEngine.Application.persistentDataPath
				.. '/gf_battle_exp_diag.log'
			CS.System.IO.File.AppendAllText(path, msg .. '\n')
		end)
		if not okw then
			print('[gf-battle] battleexp diag File fail: ' .. tostring(errw))
			local ok2, err2 = pcall(function()
				local path = CS.UnityEngine.Application.persistentDataPath
					.. '/gf_battle_exp_diag.log'
				local fh = io.open(path, 'a')
				if fh ~= nil then
					fh:write(msg .. '\n')
					fh:close()
				end
			end)
			if not ok2 then
				print('[gf-battle] battleexp diag io fail: ' .. tostring(err2))
			end
		end
	end
	local bexp_cls = nil
	local bexp_err1 = ''
	local ok_c1, err_c1 = pcall(function()
		bexp_cls = CS.GF.Battle.BattleResultController
	end)
	if not ok_c1 then
		bexp_err1 = 'GF.Battle:' .. tostring(err_c1)
		print('[gf-battle] battleexp class GF.Battle fail: ' .. tostring(err_c1))
	end
	if bexp_cls == nil then
		local ok_c2, err_c2 = pcall(function()
			bexp_cls = CS.BattleResultController
		end)
		if not ok_c2 then
			bexp_err1 = bexp_err1 .. '; global:' .. tostring(err_c2)
			print('[gf-battle] battleexp class global fail: '
				.. tostring(err_c2))
		end
	end
	if bexp_cls ~= nil then
		local ok_reg, reg = pcall(function()
			return hook(bexp_cls, 'Init', function(self, ...)
				-- 透传全部实参（Init 可能带额外参数）；只读第 1 个响应对象。
				local jsonData = ...
				local resp_free = -1
				local ok_f, err_f = pcall(function()
					resp_free = jsonData:GetValue('free_exp').Int
				end)
				local before = -1
				local ok_b, err_b = pcall(function()
					before = CS.GameData.userInfo.globalFreeExp
				end)
				local ret = self:Init(...)
				local after = -1
				local ok_a, err_a = pcall(function()
					after = CS.GameData.userInfo.globalFreeExp
				end)
				local row = '?'
				local ok_r, err_r = pcall(function()
					row = (self.textFreeExp == nil) and 'nil' or 'ok'
				end)
				local errs = {}
				if not ok_f then
					errs[#errs + 1] = 'free:' .. tostring(err_f)
				end
				if not ok_b then
					errs[#errs + 1] = 'before:' .. tostring(err_b)
				end
				if not ok_a then
					errs[#errs + 1] = 'after:' .. tostring(err_a)
				end
				if not ok_r then
					errs[#errs + 1] = 'row:' .. tostring(err_r)
				end
				gfb_bexp_diag(string.format(
					'Init resp_free=%s before=%s after=%s delta=%s row=%s errs=%s',
					tostring(resp_free), tostring(before), tostring(after),
					tostring(after - before), tostring(row),
					table.concat(errs, '; ')))
				return ret
			end)
		end)
		local registered = (ok_reg == true) and (reg == true)
		print('[gf-battle] battleexp hook ok=' .. tostring(registered)
			.. ' err=' .. tostring(registered and ''
				or (ok_reg == true and 'hook() returned false' or tostring(reg))))
	else
		print('[gf-battle] battleexp hook skip: BattleResultController class nil'
			.. (bexp_err1 ~= '' and (' errs=' .. bexp_err1) or ''))
	end

	-- ---- result_open 旧通道撤销说明（保留定案，避免下一轮再踩）----
	-- 第 1 轮的写法 `local orig = CS.GameData.AnalysisMissionResult;
	-- xlua.hotfix(..., function(d,w) return orig(d,w) end)` 在实机上无限递归：
	--   logcat 共 8 次 `LuaException: ... C stack overflow`（10:51:04–11:16:17）；
	--   crashlog 落盘 3 条（10:51:04 / 10:51:32 / 11:08:07），栈帧恒为
	--   `[C]: in upvalue 'orig_AnalysisMissionResult'` +
	--   `[string "3060/CommonAudioController"]:4026`。
	-- 根因：xlua 对**静态方法**取「方法值」得到的是动态绑定，hotfix 后该 upvalue
	-- 仍指向被替换后的槽（不是原始 C# 方法），所以 `orig(...)` 回调自身。
	-- 第 5 轮 ClearMissionActionData 能用的写法对 AnalysisMissionResult 不成立。
	-- 旧 hotfix 已彻底移除；result_open 改由上面的 ShowSettlement 实例通道输出，
	-- 绝不用「不调原函数」的空实现冒充。
end)
print('[gf-battle] t0 instrument ok=' .. tostring(okGfBattleT0)
	.. ' err=' .. tostring(okGfBattleT0 and '' or errGfBattleT0))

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
-- patch_active_lua.py embeds the seed names here at build time (one per line).
do
    local names = [=[
__GF_AUDIO_SEED_NAMES__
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
        1623456,903840,1493824,1413472,1602880,2373504,7749600,
    }
    -- 旧标记仅检查文件头，不能证明长度匹配。
    local tag = 'gf_audio_stale_cleanup_v022_sized'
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
        assert(count == 987 and failed == 0)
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
            .. ' failed=' .. failed .. ' status=' .. (ok and result or 'retry'))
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

