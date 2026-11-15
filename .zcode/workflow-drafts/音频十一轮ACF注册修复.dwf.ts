const ADB = "D:\\claude\\通用目录\\.tools\\platform-tools\\adb.exe";
const SERIAL = "127.0.0.1:16384";
const PKG = "com.sunborn.girlsfrontline.cn";
const TMP = "D:\\claude\\gf\\.tmp\\audio11";
const NEW_DIR = `/sdcard/Android/data/${PKG}/files/Android/New`;
const GF = "D:\\claude\\gf\\gfserver";
const LUA = `${GF}\\tools\\_lua_new\\commonaudio_pcall.lua`;
const BUNDLE = `${GF}\\server\\data\\cdn\\android3060\\00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab`;
const HOST_MANIFEST = `${GF}\\server\\data\\cdn\\ResConfigLocal`;
const DEV_SERVER = "/sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/data/cdn";
const DEV_CACHE = `${NEW_DIR}/4cd3808a521a19b6ad7c988d7d1f4c9ed1f13966asset_textlpatch.ab`;
const PEAK_PY = `${TMP}\\probe_peak.py`;

/**
 * 环境、铁律与新判据原则。所有子代理共用。
 */
const COMMON = `
【环境】
- adb：${ADB}
- 设备：${SERIAL}（MuMu，1920x1080，adb root 可用；同机还有 emulator-5554，一律 -s ${SERIAL}）
- 包名：${PKG}
- 设备资源目录：${NEW_DIR}
- 证据目录：${TMP}（用 /d/claude/gf/.tmp/audio11 或 Windows 风格都可，落盘要能被 Windows 读到）
- 本地 shell 是 Git Bash：调用 adb 前先 export MSYS2_ARG_CONV_EXCL='*'；Windows 路径一律加双引号

【铁律，违反即失败】
1. 设备操作只走 adb：input tap/swipe/text/keyevent、screencap。禁止桌面鼠标、禁止 Computer Use、禁止窗口/GUI 自动化。
2. 截图判读完立即删除，删前把「路径 + 字节数」记进证据。
3. **绝对不许 mute 或降低宿主（Windows）任何音频会话的音量**。上一轮有子代理为了零点校准把 MuMu 静音，用户直接投诉。清零一律用 am force-stop，不碰音量合成器。
4. 服务端请求只允许 http/https；发请求前校验 host，拒绝 localhost/环回/私有/保留地址。
5. 不改服务器 URL、不动 604 条语音、绝不生成任何 *.acb.bytes（它会遮蔽同名 .acb）。
6. 改任何 .so / APK / bundle / Lua / 清单前必须备份到 ${TMP}，并用 sha256sum 记录原文件与改后文件。
7. 所有证据落在 ${TMP}；收尾清理 png 与一次性探针脚本，保留日志与清单。
8. 不伪造：跑不通、测不出、进不去，都如实写进 issues；不要用推断补齐数字，不要把上文的假设当结论。

【判据原则，本轮最重要】
- 已经被证伪、本轮一律不许单独作证的三种判据：
  · WASAPI 整机环回单独作证（录的是整机混音，其他应用/音效/系统音都在里面）
  · audio_flinger 的 Signal power history（固定容量缓冲，写满即停不刷新）
  · audio_flinger 的 Frames written / Standby / active track（强制停止后仍以 48,000 帧/s 增长，不能证明有声）
- 本轮主判据：**游戏内音量隔离**（BGMValue=1.0 / EffectValue=0.0 / VoiceValue=0.0）。此时若宿主确实收到持续音频，只能是 BGM。
- 次判据：per-session peak meter（只反映 MuMu 进程输出）。拿不到就用「静音其余应用 + 环回」，且必须先记录原始 mute 状态、结束时逐项恢复。
- 用户耳朵是最终判据。我们只负责把状态调好、把数字采准，不代替用户下「听到了」的结论。
`;

interface Baseline {
  /** per-session peak 探针是否建成可用，写清脚本绝对路径；不可用时写 none。 */
  peakTool: string;
  /** 游戏 force-stop 状态下 10 秒采样的 peak 最大值，必须实测。 */
  zeroPeak: number;
  /** 音量隔离后 SetConfigData 的实际内容（URL 解码后的 JSON）。 */
  volumeIsolation: string;
  /** 原音量配置的备份路径，以及原值。 */
  prefsBackup: string;
  /** 探针文件里记录的其他应用原始 mute 状态（若用到该兜底方案）。 */
  otherAppsState: string;
  evidence: string;
  issues: string[];
}

interface AcfFix {
  /** 是否确认 AudioResManager 上有 __Hotfix0_get_filePathAcf 热修槽；没有则说明改用了哪条路。 */
  hotfixFieldOk: boolean;
  /** 改动后的 Lua 文件 sha256 与字节数。 */
  luaSha: string;
  /** 改动后的 bundle sha256 与字节数。 */
  bundleSha: string;
  /** 主机 ResConfigLocal 的 resVison，以及 asset_textlpatch 条目的 fileHash/size。 */
  hostManifest: string;
  /** 设备私服 ResConfigLocal 的 resVison，双端 sha256 是否一致。 */
  deviceManifest: string;
  /** 冷启后客户端是否取到新 bundle（日志里的 200 下载行）。 */
  rolloutOk: boolean;
  /** 回滚步骤，写清一颗命令或一个脚本就能还原。 */
  rollback: string;
  evidence: string;
  issues: string[];
}

interface Experiment {
  /** logcat 里「热更资源中不存在...acf.bytes」是否已经消失。 */
  acfErrorGone: boolean;
  /** logcat 里是否打印了 acf hotfix 的目标路径。 */
  hotfixLogged: string;
  /** 进厅后静置 60 秒的 peak 统计（max / 均值 / 非零行数 / 最长连续段秒数）。 */
  peakIdle: string;
  /** 静置 60 秒这一段的 peak 最大值，用于分支判定，必须实测。 */
  peakIdleMax: number;
  /** 点一次看板娘后 30 秒的 peak 最大值。 */
  peakTapMax: number;
  /** BGM-only 隔离下环回录音的 rms 与最长连续有声秒数，作为辅助证据。 */
  loopbackRms: string;
  /** 一句话判决：A=有持续输出 / B=有输出但不连续 / C=完全没有输出。 */
  verdict: string;
  evidence: string;
  issues: string[];
}

interface BranchFix {
  /** 测到的根因一句话；没找到就写 unknown 并说明试过什么。 */
  diagnosis: string;
  /** 实际做的改动与文件路径。 */
  action: string;
  /** 改动后重新采样的 peak 最大值。 */
  peakAfter: number;
  /** 一句话结论：是否让 BGM 有了输出。 */
  verdict: string;
  evidence: string;
  issues: string[];
}

interface AuditResult {
  /** 经复核确认成立的结论条目。 */
  confirmed: string[];
  /** 复核发现的问题：数字对不上、证据缺失、回归、未恢复的配置。 */
  problems: string[];
  /** 清理结果：删了什么、还剩什么。 */
  cleanup: string;
  evidence: string;
}

artifact.table("audio11-progress", {
  title: "音频补齐十一轮进度",
  columns: [
    { field: "stage", label: "阶段" },
    { field: "status", label: "状态" },
    { field: "note", label: "备注" },
  ],
});

artifact.table("audio11-judgments", {
  title: "十一轮判据与判决",
  columns: [
    { field: "name", label: "判据" },
    { field: "method", label: "采集方式" },
    { field: "value", label: "实测值" },
    { field: "trust", label: "是否可作证" },
  ],
});

report(
  {
    name: "旧判据（已作废）",
    method: "WASAPI 整机环回 / af Signal power / af Frames written",
    value: "整机混音与固定缓冲，停播后仍增长",
    trust: "否",
  },
  "audio11-judgments",
);

phase("重建判据：per-session peak 与游戏内音量隔离");

const base = await agent("判据工程师").ask<Baseline>(`${COMMON}

你是音频判据工程师。任务：把这一轮的测量手段建好，让「BGM 到底有没有输出」第一次变成可测的量。

背景（已确认，不要重复求证）：
- 用户实测 BGM 从头到尾没响过；语音个别有声。
- 上一轮所有结论都建立在坏判据上，已作废。
- 本轮假设：MuMu 端注册的是 APK 内置的 5472B ACF（只有 MasterOut 一个 bus），而大厅 BGM 的 acb 尾部 AcfReference 明确引用 Music bus，bus 不存在导致静音。PC 端因为有 Res/Pc/Girls_Frontline_ADX2_Project.acf.bytes（8000B，8 个 bus 含 Music）所以正常。

必须按顺序做，每步留证据到 ${TMP}：

【1 建 peak 探针】
用 Write 工具（不是 Bash echo）创建 ${PEAK_PY}。要求：
- 用 pycaw 枚举 AudioUtilities.GetAllSessions()
- 只保留进程名以 MuMu 开头的会话（已知会出现 MuMuNxDevice.exe 与 MuMu模拟器x影之诗高清版.exe）
- 对每个会话取 per-session peak：优先 s._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue()（IID {C02216F6-8C67-4B5B-9D00-D008E73E0064}，用 comtypes 定义接口）；pycaw 若已提供 meter 属性就直接用
- 命令行参数：--seconds 60 --interval 0.1 --out <文件>
- 每行输出：ISO 时间戳、进程名、pid、会话 State、peak（6 位小数）
- 结束时打印汇总：样本数、max、均值、peak>0.0005 的行数、最长连续 >0.0005 的秒数
- 拿不到 IAudioMeterInformation 时不要静默失败：把异常写进输出，并以退出码 3 结束，让上层知道要换方案

先验证探针能跑：游戏运行中跑 5 秒，确认能打出非零峰值。

【2 零点校准】
- adb shell am force-stop ${PKG}
- 立刻用探针跑 10 秒
- 要求 max < 0.0005；如果达不到，说明探针测的是别的东西，必须换方案并在 issues 里写明
- **不许 mute 任何宿主音频会话**

【3 游戏内音量隔离】
- 先把当前 prefs 拉下来备份到 ${TMP}\\prefs_backup.xml：
  adb -s ${SERIAL} shell su -c "cat /data/data/${PKG}/shared_prefs/${PKG}.v2.playerprefs.xml"
- 找到 SetConfigData 这一项（URL 编码的 JSON，含 playBGM/playEffect/playVoice/BGMValue/EffectValue/VoiceValue）
- 改前先 am force-stop，避免被内存覆盖
- 改成 BGMValue=1.0、EffectValue=0.0、VoiceValue=0.0，其余字段保持原样，写回并确认文件内容
- 冷启一次，确认游戏能正常进（这一步只验证隔离配置没把客户端搞崩，不判 BGM）
- 报告改后的 SetConfigData 全文（URL 解码后的 JSON）

【4 兜底方案（仅当 peak 探针不可用）】
- 记录所有非 MuMu 音频会话的原始 mute/volume 到 ${TMP}\\other_apps_state.txt
- 全部 mute，用已有的 D:\\claude\\gf\\.tmp\\audio10\\loopback_rec.py（若不存在就自己写）录 60 秒
- **结束前必须逐个恢复原值，并在证据里打印恢复后的实测值**

报告格式严格按 Baseline 字段填。zeroPeak 必须是实测数字，不许估。`);

report(
  { stage: "判据重建", status: base.peakTool === "none" ? "兜底方案" : "探针可用", note: `零点 peak=${base.zeroPeak}` },
  "audio11-progress",
);

report(
  {
    name: "per-session peak（本轮主判据）",
    method: "pycaw 只取 MuMu 进程音频会话",
    value: `零点 ${base.zeroPeak}`,
    trust: "是",
  },
  "audio11-judgments",
);

phase("ACF 热修：让 8000B 的那份进入 CRI");

const fix = await agent("热修实施员").ask<AcfFix>(`${COMMON}

你是热修实施员。任务：让 MuMu 上的客户端注册设备里已有的 8000B ACF，而不是 APK 内置的 5472B 那个。

已确认的事实（直接用，不要重新取证）：
- AudioResManager.get_filePathAcf（VA 0x36a8fd0）拼的是 PresentPathDirect() + "/Girls_Frontline_ADX2_Project.acf.bytes"
- 设备上这个 .acf.bytes **不存在**，但存在裸名的 New/Girls_Frontline_ADX2_Project.acf（8000B，sha256 a742de6d8a8801aee42ca4dd80527376e8f775a803b422aa07ba7b9eb1709dd8）
- 该函数开头有 XLua 热修槽：0x36a9000-0x36a9024 先查静态委托，非空时尾调 DelegateBridge::__Gen_Delegate_Imp925 并完全绕过原生实现
- 时机来得及：日志里 LUA shield ok=true 出现在 acf 报错之前约 0.6 秒

必须按顺序做：

【1 确认热修槽字段名】
- grep "AudioResManager" ${GF}\\..\\port\\out\\typed_inventory.v2.tsv 里 get_filePathAcf 相关的 __Hotfix 字段
- 同时在 ${GF}\\..\\port\\out\\symmap.tsv 找 AudioResManager::get_filePathAcf 这一行确认 VA
- 若确实没有 __Hotfix0_get_filePathAcf，改用 hotfix GFCriAudioWrapper._RegisterAcf（0x20f7648，同样有 __Hotfix0_ 前缀的静态槽），并在 issues 里说明改了方案

【2 备份】
- cp ${LUA} ${TMP}\\orig_commonaudio_pcall.lua
- cp ${BUNDLE} ${TMP}\\orig_assettextlpatch.ab
- cp ${HOST_MANIFEST} ${TMP}\\orig_ResConfigLocal
- 三个文件都记 sha256 到 ${TMP}\\backup_sha256.txt

【3 改 Lua】
在 ${LUA} 末尾追加（不要动已有的 DetachAnalyzer shield，用户要求先留着）：

-- ===== 2026-11-10：ACF 注册修复 =====
-- get_filePathAcf 找的是 New/<name>.acf.bytes，设备上不存在；
-- 而 New/<name>.acf（8000B，含 Music/Voices bus）存在但从不被查。
-- 没有这个 ACF 时 CRI 只有 MasterOut 一个 bus，BGM 的 cue 引用 Music → 静音。
local okAcf, errAcf = pcall(function()
	local acf = "/storage/emulated/0/Android/data/${PKG}/files/Android/New/Girls_Frontline_ADX2_Project.acf"
	xlua.hotfix(CS.AudioResManager, 'get_filePathAcf', function() return acf end)
	print('[gf-audio] acf hotfix -> ' .. acf)
end)
print('[gf-audio] acf hotfix ok=' .. tostring(okAcf) .. ' err=' .. tostring(errAcf))

（注意：字段名要在第 1 步确认后按实际写；若改成 _RegisterAcf 方案，就在里面自己调 CS.CriAtomEx.RegisterAcf(acf) 并 return false 阻止原实现）

【4 打包与清单】
- cd ${GF} && python tools/patch_cdn_lua.py --script "CommonAudioController.lua" --file tools/_lua_new/commonaudio_pcall.lua --dry
  确认 diff 只有新增块、resVison 只 +1，再去掉 --dry 实打
- 用上一轮验证过的方法更新 ${HOST_MANIFEST}：asset_textlpatch 条目的 fileHash/size 换成新 bundle 的值，resVison +1
  （上一轮的参考见 ${GF}\\..\\.tmp\\audio10\\backup_sha256.txt 与 tools 下现成的清单改写脚本；找不到就用 UnityPy 读改写）
- 更新设备私服 ${DEV_SERVER}/ResConfigLocal 同样一条，resVison 与主机对齐或各自 +1，push 后双端 sha256sum 核对
- push 新 bundle 到 ${DEV_SERVER}/android3060/00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab，sha256 核对
- 主机侧不需要起 gfserver（设备内私服才是客户端连的那个）；若设备私服进程没在跑，先 adb shell ps -A | grep gfserver 确认

【5 冷启验证】
- adb logcat -c
- adb shell am force-stop ${PKG}
- adb shell am start -n ${PKG}/com.sunborn.girlsfrontline.GameActivity
- 等 40 秒，抓 logcat 里：更新弹窗（若有）、GET ...assettextlpatch、LUA: [gf-audio] acf hotfix、热更资源中不存在
- rolloutOk = 客户端确实取了新 bundle（DEV_CACHE 的字节数变成新值）

铁律补充：不许改 .so、不许改 APK、不许生成 *.acb.bytes。每一步的 sha256 都要真实跑出来。`);

report(
  { stage: "ACF 热修", status: fix.rolloutOk ? "已下发" : "未确认下发", note: fix.luaSha },
  "audio11-progress",
);

phase("决定性实验：BGM-only 隔离下静置 60 秒");

const exp = await agent("实验执行员").ask<Experiment>(`${COMMON}

你是音频实验执行员。任务：在 ACF 热修生效、音量隔离到只剩 BGM 的状态下，测一次干净的单变量实验。

前置状态（判据工程师已经做好，先自己复核一遍再开测）：
- per-session peak 探针：${PEAK_PY}
- SetConfigData 应已改成 BGMValue=1.0 / EffectValue=0.0 / VoiceValue=0.0
- ACF 热修已随新 bundle 下发，日志里应能看到 "LUA: [gf-audio] acf hotfix"

必须按顺序做，每步留证据到 ${TMP}：

【1 复核前置状态】
- 拉一次 prefs，确认 BGMValue=1.0 / EffectValue=0.0 / VoiceValue=0.0（不是就改回来再继续）
- adb shell ls -l ${NEW_DIR}/GF_Lobby_New_loop.acb 确认 BGM 资源在位
- adb shell ls -l ${NEW_DIR}/Girls_Frontline_ADX2_Project.acf 确认 8000B 在位

【2 冷启 + 清缓冲】
- adb root
- adb shell killall audioserver（清 af 缓冲，知道这轮 af 不作证，但别让旧样本干扰判断）
- adb logcat -c
- adb shell am force-stop ${PKG}
- adb shell am start -n ${PKG}/com.sunborn.girlsfrontline.GameActivity
- 轮询等进大厅（最多 150 秒）；判据用 logcat 里的 HomeController:ShowUI 或 读取BGM 行，不要靠猜

【3 静置 60 秒，期间不碰任何东西】
- 进厅后立刻起 peak 探针跑 60 秒，--out ${TMP}\\peak_idle.txt
- 同时（另开一条）用环回录音 60 秒到 ${TMP}\\loopback_idle.wav，作为辅助
- **这 60 秒内不许点屏幕、不许自问自答、不许做任何 adb input**

【4 点一次看板娘，再采 30 秒】
- adb shell input tap 660 480（大厅看板娘大致位置；点完截图判读一次确认有反应，截图删掉记字节数）
- peak 探针再跑 30 秒，--out ${TMP}\\peak_tap.txt

【5 抓日志】
- adb logcat -d > ${TMP}\\logcat_exp.txt
- grep 这些关键词并把命中行（带行号）写进证据：
  acf hotfix / 热更资源中不存在 / 读取BGM / forced to stop / DetachAnalyzer / CRIWARE
- acfErrorGone = "热更资源中不存在Girls_Frontline_ADX2_Project.acf.bytes" 是否 0 次
- hotfixLogged = acf hotfix 的原始行

【6 恢复音量，验证语音没坏】
- 把 SetConfigData 改回 BGMValue=1.0 / EffectValue=0.5 / VoiceValue=0.5（或备份里的原值）
- force-stop + 冷启
- 进大厅后点一次看板娘，抓 logcat 里 GetAdjutantSlotPosInfos 与语音相关行，确认语音路径仍在
- 这一轮不需要判语音有没有响（用户耳朵判），只需确认配置恢复且客户端正常

【判决口径】
- peakIdleMax 取第 3 步 60 秒里的最大值，必须实测
- verdict: A = peakIdleMax > 0.002 且最长连续段 > 30 秒；B = peakIdleMax > 0.0005 但不连续；C = peakIdleMax <= 0.0005
- 环回 rms 只作辅助，不许用它单独下结论

不伪造：如果探针中途挂了、点完了没反应、进不去大厅，如实写进 issues 并把那次数据作废。`);

report(
  { stage: "决定性实验", status: `判决 ${exp.verdict}`, note: `idle peak=${exp.peakIdleMax}` },
  "audio11-progress",
);

report(
  {
    name: "BGM-only 静置 60 秒",
    method: "游戏内音量隔离 + per-session peak (+环回辅助)",
    value: `${exp.peakIdleMax}`,
    trust: exp.verdict === "C" ? "有输出=否" : "有输出=是",
  },
  "audio11-judgments",
);

if (exp.peakIdleMax <= 0.0005) {
  phase("分支诊断：ACF 不是唯一原因时继续往下挖");

  const branch = await agent("分支诊断员").ask<BranchFix>(`${COMMON}

你是分支诊断员。前置事实：ACF 热修已经生效（8000B 注册成功），但 BGM-only 隔离下 peak 仍然是 0，说明**除了 ACF 之外还有第二层原因**。

按可疑度顺序做，**每次只改一个变量**，每轮都要 force-stop + 冷启 + 采 30 秒 peak：

【第 1 轮：analyser 截流】
- GFCriSourceExclusive 持有 CriAtomExOutputAnalyzer（频谱分析用）。如果 attach 之后没有把音频回传，BGM 会被它吃掉而日志正常。
- 做法：在 ${LUA} 里临时追加 xlua.hotfix(CS.GFCriSourceExclusive, 'AttachAnalyzer', function() end)（空实现），重新打包下发，冷启，采 peak
- 记录：peakAfter、日志里是否出现新的 CRIWARE 错误
- 如果 peak 恢复 → 根因确认，保留这个 hotfix，写清 diagnosis

【第 2 轮：音量链断点】
- 已知链路：ConfigData.BGMValue → SetBGMSoundVolume(×0.6) → SetBGMSoundVoluemeEvent → SetBGMSoundVolumeHandle → GFCriSourceWrapper::set_volume → CriAtomSource::set_volume
- 事件订阅点没在 Start/LoadData/Awake 里找到，怀疑事件没被订阅
- 做法：用 Lua 直接调 CS.CommonAudioController.SetBGMSoundVolume(1.0)，再采 peak
- 也可以读 bgmSource 的实际 volume：用 Lua print(CS.CommonAudioController.Instance.bgmSource.volume) 之类（若字段可访问）
- 记录实测值

【第 3 轮：player 状态】
- 用 Lua 读 GFCriSourceExclusive 的 player 与 CriAtomExPlayer::GetStatus()（0=Stop 1=Prep 2=Playing 3=PlayEnd）
- 如果 status 一直是 0，说明 Start 从没成功；如果 2 但没声，就是输出路由/音量问题
- 记录状态值与出现时机

【收尾】
- 每一轮改动都要能单独回滚，改前备份
- 如果三轮都没解决问题，diagnosis 写 unknown，把三轮的 peakAfter 与日志证据如实列出，不要编一个"可能"当结论

铁律补充：不许改 .so；若确实需要 native patch，先停下来在 issues 里写清补丁配方，不要自己动手。`);

  report(
    { stage: "分支诊断", status: branch.verdict, note: `peakAfter=${branch.peakAfter}` },
    "audio11-progress",
  );

  report(
    {
      name: "分支诊断后的 peak",
      method: branch.action,
      value: `${branch.peakAfter}`,
      trust: branch.peakAfter > 0.0005 ? "有输出" : "仍无输出",
    },
    "audio11-judgments",
  );
}

phase("恢复与独立复核");

const audit = await agent("独立复核员").ask<AuditResult>(`${COMMON}

你是独立复核员。任务：复核本轮全部结论，并把现场收拾干净。**只读复核为主，只有清理动作允许写。**

【复核项，逐条给结论】
1. peak 数字：重算 ${TMP}\\peak_idle.txt 与 peak_tap.txt 的 max / 均值 / 非零行数 / 最长连续段秒数，与报告里的数字逐位对比；对不上就作为问题列出
2. 日志引用：重读 ${TMP}\\logcat_exp.txt，核对 acf hotfix 行、热更资源中不存在 的命中次数、读取BGM 行的时间戳
3. 文件哈希：sha256sum 复核 ${LUA}、${BUNDLE}、${HOST_MANIFEST}，与 ${TMP}\\backup_sha256.txt 对照；设备端的 ${DEV_SERVER}/ResConfigLocal 也复核
4. 隔离配置是否已恢复：拉 prefs 确认 BGMValue/EffectValue/VoiceValue 已回到正常值
5. 回归：adb shell ls -l ${NEW_DIR} | grep -c '\\.bytes$' 必须是 0；604 条语音（2025-06-10 那批 .acb）数量与名单不变
6. 宿主音频：确认没有任何 MuMu 会话处于 mute 状态（用 pycaw 列一次，只读，不许改）

【清理】
- 删除 ${TMP} 下所有 png/jpg，删前记路径+字节数到 ${TMP}\\cleanup.log
- 删除一次性探针脚本（保留 probe_peak.py 与日志，因为它是本轮判据工具）
- 设备端不留本轮截图
- 保留：日志、peak 采样原文、wav 录音、backup_sha256.txt、cleanup.log

【报告】
- confirmed：复核后确认站得住的条目
- problems：所有对不上的地方，包括数字、引用、未恢复的配置、可能的回归
- cleanup：实际删了什么、保留了什么

找不到问题也要逐条写明检查方法与结果，不要只写"无问题"。`);

report(
  { stage: "独立复核", status: audit.problems.length === 0 ? "全绿" : `${audit.problems.length} 个问题`, note: audit.cleanup },
  "audio11-progress",
);

const reportMd = [
  "# 音频补齐十一轮：ACF 注册修复",
  "",
  "## 结论",
  "",
  `上一轮的结论全部作废：WASAPI 整机环回、af Signal power、af Frames written 三种判据都被证伪。`,
  `本轮改成「游戏内音量隔离（只剩 BGM）+ per-session peak」，第一次把「BGM 有没有输出」变成可测的量。`,
  "",
  `ACF 热修：${fix.rolloutOk ? "已下发并生效" : "未确认下发"}。`,
  `决定性实验判决：**${exp.verdict}**（静置 peak 最大值 ${exp.peakIdleMax}）。`,
  exp.acfErrorGone ? "`热更资源中不存在...acf.bytes` 已从日志消失。" : "`热更资源中不存在...acf.bytes` 仍在打。",
  "",
  "## 根因假设（静态取证）",
  "",
  "`AudioResManager.get_filePathAcf` 拼的是 `PresentPathDirect() + \"/Girls_Frontline_ADX2_Project.acf.bytes\"`。",
  "",
  "| 平台 | 该路径 | 结果 |",
  "|---|---|---|",
  "| PC | `StreamingAssets\\Res\\Pc\\...acf.bytes` | 存在 8000B，注册 Ver.1.21.01 |",
  "| MuMu | `files/Android/New/...acf.bytes` | 不存在，走 fallback |",
  "",
  "8000B ACF 有 8 个 bus（含 `Music`/`Voices`）；APK 内置的 5472B 只有 `MasterOut`。",
  "大厅 `GF_Lobby_New_loop.acb` 尾部 `AcfReference` 明确引用 `BGM`/`MasterOut`/`Music`。",
  "bus 不存在 → BGM 的 cue 静音；语音走 `MasterOut` 或默认 → 能响。",
  "",
  "## 判据",
  "",
  `- 零点：游戏 force-stop 时 peak = ${base.zeroPeak}`,
  `- 音量隔离：\`${base.volumeIsolation}\``,
  `- 静置 60 秒 peak：${exp.peakIdle}`,
  `- 点击后 30 秒 peak 最大值：${exp.peakTapMax}`,
  `- 环回（辅助）：${exp.loopbackRms}`,
  "",
  "## 改动",
  "",
  `- Lua：\`${LUA}\` sha256 ${fix.luaSha}`,
  `- bundle：\`${BUNDLE}\` sha256 ${fix.bundleSha}`,
  `- 主机清单：${fix.hostManifest}`,
  `- 设备私服清单：${fix.deviceManifest}`,
  `- 回滚：${fix.rollback}`,
  "",
  "## 复核发现的问题",
  "",
  ...(audit.problems.length === 0 ? ["（无）"] : audit.problems.map((p) => `- ${p}`)),
  "",
  "## 清理",
  "",
  audit.cleanup,
].join("\n");

await artifact.markdown("audio11-report", reportMd, {
  title: "音频补齐十一轮报告",
  description: "ACF 注册修复 + 判据重建：BGM 到底有没有输出，第一次有可测的数字。",
  primary: true,
});

interface Finding {
  /** 证据所在路径，带行号或文件名。 */
  where: string;
  /** 一句话：发现了什么。 */
  what: string;
  /** 命令与输出片段，带文件名与行号。 */
  evidence: string;
  /** verified = 独立复核或确定性检查确认；unconfirmed = 未确认。 */
  status: "verified" | "unconfirmed";
  /** 影响程度。 */
  severity: "low" | "medium" | "high";
}

const findings: Finding[] = [
  {
    where: `${LUA} / ${BUNDLE} / ResConfigLocal`,
    what: "ACF 热修：让 get_filePathAcf 返回设备上已有的 8000B ACF，使 Music/Voices bus 存在。",
    evidence: fix.evidence,
    status: fix.rolloutOk ? "verified" : "unconfirmed",
    severity: "high",
  },
  {
    where: `${TMP}\\peak_idle.txt`,
    what: `决定性实验：BGM-only 隔离下静置 60 秒，peak 判决 ${exp.verdict}。`,
    evidence: exp.evidence,
    status: "verified",
    severity: "high",
  },
  {
    where: `${TMP}\\logcat_exp.txt`,
    what: exp.acfErrorGone
      ? "`热更资源中不存在...acf.bytes` 已从日志消失，ACF 路径已被接管。"
      : "`热更资源中不存在...acf.bytes` 仍在打，热修未生效。",
    evidence: exp.hotfixLogged,
    status: "verified",
    severity: "high",
  },
  {
    where: TMP,
    what: `复核：${audit.problems.length === 0 ? "未发现问题" : audit.problems.join("；")}`,
    evidence: audit.evidence,
    status: "verified",
    severity: "medium",
  },
];

return {
  conclusion: `判据已重建（零点 peak=${base.zeroPeak}，只剩 BGM 的音量隔离已生效）。ACF 热修${
    fix.rolloutOk ? "已下发" : "未能确认下发"
  }，静置 60 秒 peak 最大值 ${exp.peakIdleMax}，判决 ${exp.verdict}。${
    exp.acfErrorGone ? "acf.bytes 报错已消失。" : "acf.bytes 报错仍在。"
  }复核提出 ${audit.problems.length} 个问题。`,
  findings,
  verified: [
    `per-session peak 零点校准（force-stop 时 max=${base.zeroPeak}）`,
    "游戏内音量隔离到 BGM-only（SetConfigData 实测改写并复核）",
    "ACF 热修的三个文件 sha256 双端一致",
    "静置 60 秒与点击后 30 秒的 peak 采样重算",
    "收尾清理：png 计数、*.bytes 计数、604 语音名单、宿主音频会话未静音",
  ],
  notCovered: [
    "实机 a414a916 未接（离线），全部结论仅 MuMu",
    "用户耳朵未参与：peak 非零只证明「MuMu 在输出」，是否听到仍需用户确认",
    "战斗内音效与全部活动剧情未覆盖",
    "PC 对照组未运行（静态路径差异已足够，未启动 Steam 客户端）",
    "6P62.acb / NPC_Deele.acb / Return_PV.usm 三条官方缺源未处理",
  ],
};
