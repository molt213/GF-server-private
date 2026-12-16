-- 活动页首视频缺失跳过热修（本地移植专用，2026-10-24 初版；2026-10-25 fix8：
-- 跳过视频但保留 UI 初始化，不再整段替换为空操作）
--
-- 背景：OPSPanelController.LoadFirstVideo（VA 0x249ee64）按 OPSConfig 的
-- firstVideo 配置去热更资源系统取视频（当前期指向 202412ActivityPV /
-- 202509ActivityPV，另见 GLN_GC_white）。官方热更清单（OSS 仍在分发的
-- resVison=190110）里**没有任何** ActivityPV 资产，官方 CDN 的
-- android3060 包树整树 404（2026-10-24 实测，/activity/ 横幅路径仍活但
-- 无视频文件），真件取不回。客户端 ResManager 找不到视频返回 null 后
-- LoadFirstVideo 空引用（crashlog.txt:2944/12244：NullReferenceException
-- at OPSPanelController.LoadFirstVideo + LoadVideoDelay 协程）→ 活动页卡死。
--
-- 本补丁（fix8）：跳过缺失的首视频，但必须走原始“无首视频”分支：
-- LoadBackgroundVideo → LoadUI/InitShowContainer/ShowProcess/CheckVideo
-- → ShowPanelUI。此前把 LoadFirstVideo 整个替换为空操作，导致
-- CloseUI 置三个 CanvasGroup alpha=0 后再无人调用 ShowPanelUI，面板永久黑屏。
-- 槽位说明：占用 3010/AppStoreLog（官方 3010 补丁清单早已废弃、该脚本
-- 无任何 PatchList 引用，iOS 商店日志助手与本地移植无关）；加载入口 =
-- PatchList.lua 的 patch3060 列表新增 "3010/AppStoreLog" 条目。
local util = require 'xlua.util'
xlua.private_accessible(CS.OPSPanelController)

local loadFirstVideo = function(self)
    -- 跳过缺失的 PV，但保留 UI 初始化链路（否则面板 alpha 永远为 0）。
    self:LoadBackgroundVideo()
end

-- fix8j：InitBackground 在 LoadFirstVideo 之前执行；它加载
-- 202509Activity_PanelBackground / 202602Activity_Left prefab 时，精灵 PPtr 指向
-- sprites_nospritepacker_activityops_202505/202509/202602 与
-- sprites_activemap_assess202309，而旧 APK 的 ResConfig 没有这些 pathKey，
-- PPtr 解析为 null → 白底。这里在原始 InitBackground 之前按缓存文件名直接
-- AssetBundle.LoadFromFile，注册 CAB 名后 prefab 的精灵即可解析。
local preloaded = {}
local loaded = {}
local bundle_list = {
    {'sprites_nospritepacker_activityops_202505',
     'e9db5543f77154e008537627f7073374sprites_nospritepacker_activityops_202505.ab'},
    {'sprites_nospritepacker_activityops_202509',
     'ba5ff649c442c5b0804786f3f989c0d3sprites_nospritepacker_activityops_202509.ab'},
    {'sprites_nospritepacker_activityops_202602',
     'd224880f0c8723ef6c654a7c71ff2e4esprites_nospritepacker_activityops_202602.ab'},
    {'sprites_activemap_assess202309',
     'cS8qoLgzcgBuOwjAkFpWGtaBVDxyQKBi9aOOV6veKjVUeO7oxa54HSIoXGqbspritesactivemapassess202309.ab'},
}

-- 二次进入 OPS 面板时这些包可能已被本进程加载过；直接 LoadFromFile 会抛
-- "can't be loaded because another AssetBundle with the same files is already
-- loaded" 并被客户端上报 crashLog（2026-10-26 crashlog 13019-13047）。先用
-- CheckHasLoadAb 探测，再用 loaded 表避免重复尝试。
local function has_loaded(name, file)
    local ok, r = pcall(function() return CS.ResManager.CheckHasLoadAb(name) end)
    if ok and r then
        return true
    end
    ok, r = pcall(function() return CS.ResManager.CheckHasLoadAb(file) end)
    return ok and r
end

local initBackground = function(self)
    pcall(function()
        local base = CS.UnityEngine.Application.persistentDataPath .. '/Android/New/'
        for _, e in ipairs(bundle_list) do
            local key, file = e[1], e[2]
            if not loaded[key] and not has_loaded(key, file) then
                local ok, ab = pcall(function()
                    return CS.UnityEngine.AssetBundle.LoadFromFile(base .. file)
                end)
                if ok and ab ~= nil then
                    preloaded[#preloaded + 1] = ab
                end
            end
            loaded[key] = true
        end
    end)
    self:InitBackground()
end

util.hotfix_ex(CS.OPSPanelController, 'LoadFirstVideo', loadFirstVideo)
util.hotfix_ex(CS.OPSPanelController, 'InitBackground', initBackground)
