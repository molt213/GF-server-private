-- ==== missionbar-skip: assetactivity 缺失兜底（2026-10-28） ====
-- assetactivity.ab 在 PC StreamingAssets、Android manifest、官方 CDN 三处都没有
-- （requests.log:173035 404；report 8 §4.4 记录 5 种补包尝试均失败并回滚）。
-- 缺失时 ResManager.LoadABObject 返回 null，原生
-- MissionSelectionController.CreateMissionBar 抛 NRE，冒泡出
-- MissionSelectionActivityController.RefreshUI（crashlog:12935 起的
-- MissionBarActivity / assetactivity 报错链）。
--
-- 这里只把原生 CreateMissionBar 包进 pcall：
--   - assetactivity 补回来后：行为和原生完全一致；
--   - 仍缺失时：静默跳过，MissionSelection 页面其余部分继续可用。
-- 本段由 tools/append_missionbar_skip.py 追加进
-- luapatch/3060/missionselectionactivitybar.lua.txt（PatchList patch3060 已加载）。
local mb_util = require 'xlua.util'
xlua.private_accessible(CS.MissionSelectionController)

local mb_warned = false
local mb_createMissionBar = function(self)
    local ok, err = pcall(function()
        self:CreateMissionBar()
    end)
    if not ok and not mb_warned then
        mb_warned = true
        pcall(function()
            print('[missionbar-skip] assetactivity missing, CreateMissionBar skipped: ' .. tostring(err))
        end)
    end
end

mb_util.hotfix_ex(CS.MissionSelectionController, 'CreateMissionBar', mb_createMissionBar)
-- ==== end missionbar-skip ====
