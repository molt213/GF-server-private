-- 前线协议「钻石解锁」热修（私服专用，2026-10-11 v2；2026-12-21 v4 即时刷新）
--
-- 为什么要它：陆运/空运物资的购买按钮在客户端里走 IAP（MicaSDK）：
--   PassBuyPassBoxController.Start 会清空两个购买按钮的监听，等 OnIAPValidateComplete
--   回调再绑到 self:BuyPassOrder → MallGoodController.OnClickCashBuy →
--   ServerInfo.GenerateOrderId4SunbornPayment（现金下单）。私服没有支付通道，
--   按钮点下去没有任何反应（实机 2026-10-10 复现：零请求）。
--
-- 本补丁（v3）：
--   1) Start 里把两个购买按钮绑到 Battlepass/getBonus {type=99}（私服购买通道，
--      RequestGetBonus::Request 反汇编定案 body = {battlepass_id,type,param}）。
--      服务端：未解锁则扣钻石 + 按当期 5187.boxes 发解锁道具（45 期=140089/140090）
--      + 写回行 extra_bonus='1'；响应保留 bonus {} 并新增 unlock_items/battlepass_id。
--   2) 价格文案改成钻石价（原来读 SDK 商品价，私服为空）。
--   3) UnlockLevel 判定：会话内已购（bought）、响应 unlock_items 任一持有、
--      服务端行标记 extraBonus、或旧期（43 期 boxes[0]=140085）标记道具 → Advanced；
--      都没有才落回原生 UnlockLevel（读 STC 5187 当期 boxes 的两个道具 GetItem）。
--      不使用设备本地偏好设置落盘：按存档槽重登会泄露跨槽权益（前序修复保留）。
--   4) 购买成功回调：立即刷新当前购买框；并在内存里找活的 PassOrderController
--      （FindObjectsOfType / FindObjectsOfTypeAll 兜底未激活对象）调用官方成功链同款
--      InitData(order) / RefreshGetAllBtnStatus(true) / RefreshListUI()，使背后协议
--      列表瞬间显示已解锁、已购；每一步 pcall 保护并 print 诊断标记 [bp_hotfix]。
--      若一个对象都找不到：记录诊断标记（不伪造成功、不瞎猜请求类）。
--   5) 购买响应读取（2026-12-26 修复）：CreateConnection<RequestGetBonus> 回调参数
--      是 C# 请求对象（RequestGetBonus 字段只有 battlepass_id/type/param/pkg，无
--      响应字段；对照原生 Lua TheaterDetailUIController/FormationController 同款
--      回调）。真实响应只在 RequestGetBonus.SuccessHandleData(UnityEngine.WWW)
--      里由 www.text 经 ConnectionController.DecodeAndMapJson 解码成
--      LitJson.JsonData。这里用 util.hotfix_ex 包装 SuccessHandleData（仅在本补丁
--      购买请求待响应期间抓取 type=99 的 www.text 并解码暂存），回调里先取暂存
--      的真实 JsonData，再交给 read_status/remember_unlock_items；无捕获且回调
--      不是 RequestResult/JsonData 时按无效响应处理（不再把请求对象当 JsonData）。
local util = require 'xlua.util'
xlua.private_accessible(CS.PassBuyPassBoxController)
xlua.private_accessible(CS.PassOrderUserData)
xlua.private_accessible(CS.GameData)
xlua.private_accessible(CS.CommonTopController)
xlua.private_accessible(CS.PassOrderController)
pcall(function() xlua.private_accessible(CS.RequestResult) end)
pcall(function() xlua.private_accessible(CS.RequestGetBonus) end)
pcall(function() xlua.private_accessible(CS.ConnectionController) end)

local PASS_ITEM = 140085
local PASS_ITEM_BP_ID = 43   -- 仅 43 期 boxes[0] 是 140085（5187: 43=140085;140086）
local FAILED_TEXT = "购买失败，请重试"
local UNKNOWN_PRICE = '正在获取钻石价格'
local NO_PRICE = '无法确认钻石价格，点击重试'
local quotes = setmetatable({}, {__mode = 'k'}) -- per mounted purchase box
local quote_revision = {}
local custom_requests = setmetatable({}, {__mode = 'k'}) -- includes completed/expired requests
local bought = {}
local failed = {}
local unlocked_items = {}
-- 购买请求待响应表：CreateConnection<RequestGetBonus> 回调参数是请求对象
-- （RequestGetBonus 字段仅 battlepass_id/type/param/pkg，无响应字段）；真实
-- 响应由 RequestGetBonus.SuccessHandleData(WWW) 在内部从 www.text 解码。
-- 这里按购买请求记录待响应状态，等 SuccessHandleData 包装捕获并解码后收尾。
local pending_buys = {}
local pending_refresh = nil
local purchase_timeout = 30
local refresh_retry_seconds = 1
local session_user, session_uid
local session = {sent = 0, applied = 0, wallet = 0}

local function sync_session()
    local ok, user, uid = pcall(function()
        local u = CS.GameData.userInfo
        return u, u and tostring(u.userId) or nil
    end)
    if not ok then return end
    local same = user == session_user
    if not same and user ~= nil and session_user ~= nil then
        local compared, result = pcall(function()
            return CS.System.Object.ReferenceEquals(user, session_user)
        end)
        same = compared and result
    end
    if not same or uid ~= session_uid then
        session_user, session_uid = user, uid
        session = {sent = 0, applied = 0, wallet = 0}
        bought, failed, unlocked_items, quote_revision = {}, {}, {}, {}
        quotes = setmetatable({}, {__mode = 'k'})
        for i = #pending_buys, 1, -1 do
            pending_buys[i].handled = true
            pending_buys[i] = nil
        end
        pending_refresh = nil
    end
end

local function take_pending(pending)
    for i = #pending_buys, 1, -1 do
        if pending_buys[i] == pending then
            table.remove(pending_buys, i)
        end
    end
end

local function find_pending(request)
    if request == nil or #pending_buys == 0 then
        return nil
    end
    -- 期号不是请求身份：超时重试的旧回包和官方领奖都不能抢占。
    for _, pending in ipairs(pending_buys) do
        if pending.request == request then
            return pending
        end
        -- xLua 可能为同一托管对象返回不同 userdata；用 CLR 引用身份兜底。
        local ok, same = pcall(function()
            return CS.System.Object.ReferenceEquals(pending.request, request)
        end)
        if ok and same then
            return pending
        end
    end
    return nil
end

local function response_root(data)
    -- 真实响应根只接受两类对象：带 jsonData 字段的包装（RequestResult）或
    -- LitJson.JsonData 本身（含 Contains 方法）。RequestGetBonus 请求对象没有
    -- 响应字段；旧实现 else root=data 把请求对象当 JsonData，root:Contains
    -- 抛错返回 nil，导致服务端成功响应也被判失败。这里对非响应对象回 nil，
    -- 绝不把请求对象当响应、也不伪造 data.jsonData。
    if data == nil then
        return nil
    end
    local okj, jd = pcall(function() return data.jsonData end)
    if okj and jd ~= nil then
        return jd
    end
    local okc, has_contains = pcall(function() return data.Contains ~= nil end)
    if okc and has_contains then
        return data
    end
    return nil
end

local function decode_response_text(text)
    if text == nil or text == '' then
        return nil
    end
    local ok, root = pcall(function()
        return CS.ConnectionController.DecodeAndMapJson(text, false)
    end)
    if not ok or root == nil then
        print('[bp_hotfix] response decode failed: ' .. tostring(root))
        return nil
    end
    return root
end

local function capture_success_response(self, www)
    local pending = find_pending(self)
    if pending == nil or pending.text ~= nil or www == nil then
        return nil
    end
    local ok, text = pcall(function() return www.text end)
    if ok and text ~= nil then
        pending.text = tostring(text)
        print('[bp_hotfix] response captured bp=' .. tostring(pending.bp)
            .. ' len=' .. #pending.text)
        return pending
    end
    print('[bp_hotfix] response capture failed bp=' .. tostring(pending.bp)
        .. ' err=' .. tostring(text))
    return nil
end

local function json_int(root, key, min, max)
    local ok, value = pcall(function()
        local scalar = root:GetValue(key)
        if scalar and scalar.IsInt then return scalar.Int end
    end)
    if ok and type(value) == 'number' and value >= min and value <= max and value % 1 == 0 then
        return value
    end
end

local function current_bp_id()
    local ok, id = pcall(function()
        local order = CS.PassOrderUserData.Instance:HasActivePassOrder()
        return order and tonumber(order.id)
    end)
    return ok and id or 0
end

local function live_refresh_task()
    local task = pending_refresh
    if task and (task.session ~= session or task.bp ~= current_bp_id()) then
        pending_refresh = nil
        return nil
    end
    return task
end

local function get_item_owned(item_id)
    -- GameData.GetItem 原生口径是「返回非零即持有」（UnlockLevel 里 cmp w0,#0），
    -- 返回值可能是计数(int)也可能是道具对象(非 null=持有)，两种都兼容：
    local ok, r = pcall(function() return CS.GameData.GetItem(item_id) end)
    if not ok or r == nil then
        return false
    end
    if type(r) == 'number' then
        return tonumber(r) > 0
    end
    return true
end

local function row_flagged(bpId)
    -- 跨重登解锁标记：服务端购买时把行 extra_bonus 置 1，客户端登录 SetData
    -- 吃进 dynamicDataMap[bpId].extraBonus（GetItem 道具缓存实测不可靠）。
    local ok, r = pcall(function()
        local map = CS.PassOrderUserData.Instance.dynamicDataMap
        local found, dyn = pcall(function() return map:get_Item(bpId) end)
        if not found or dyn == nil then
            dyn = map:get_Item(tostring(bpId))
        end
        if dyn == nil then
            return false
        end
        local eb = dyn.extraBonus
        return eb ~= nil and tonumber(eb) > 0
    end)
    return ok and r or false
end

local function unlocked_items_flagged(bpId)
    local ids = unlocked_items[bpId]
    return ids ~= nil and next(ids) ~= nil
end

local function owned(bpId)
    -- 服务端 type=99 响应的 unlock_items（当期 boxes 解锁道具）逐件查 GetItem；
    -- 140085 只属于 43 期 boxes[0]，只在 43 期作旧数据兼容兜底（其它期旧存档
    -- 若残留 140085 不得误判当期已解锁、否则会跳过购买请求导致服务端付费轨
    -- 仍未解锁）。当期解锁由 unlock_items / extraBonus / 会话 bought 判定。
    local ids = unlocked_items[bpId]
    if ids ~= nil then
        for id in pairs(ids) do
            if get_item_owned(id) then
                return true
            end
        end
    end
    if tonumber(bpId) == PASS_ITEM_BP_ID then
        return get_item_owned(PASS_ITEM)
    end
    return false
end

local function read_status(data)
    -- type=99 购买成功响应是 {"bonus":{}, "unlock_items":[...], ...}（无 status），
    -- 无 status 也必须验证成功包；解析异常不等于成功。
    -- data 必须是真实响应对象：JsonData 本身或 RequestResult（jsonData 字段）。
    -- 请求对象（RequestGetBonus）没有响应字段，response_root 回 nil → 判无效。
    local ok, st = pcall(function()
        local root = response_root(data)
        if root == nil then
            return nil
        end
        local has = root:Contains('status')
        if has == false then
            if root:Contains('bonus') and root:GetValue('bonus') ~= nil
                    and root:Contains('unlock_items') then
                local items = root:GetValue('unlock_items')
                if items ~= nil and items.IsArray then return 1 end
            end
            return nil
        end
        if has ~= true then return nil end
        local v = root:GetValue('status')
        if v == nil then
            return nil
        end
        local okv, iv = pcall(function() return v.Int end)
        if okv then
            return tonumber(iv)
        end
        return tonumber(v)
    end)
    return ok and st or nil
end

local function remember_unlock_items(bpId, data)
    -- data 是真实响应根（LitJson.JsonData）或 RequestResult（字段 jsonData）；
    -- 请求对象不携带响应，不得当 JsonData 解读。读取失败只留诊断，
    -- 不影响 bought 会话标记。
    local ok, res = pcall(function()
        local root = response_root(data)
        if root == nil then
            return nil
        end
        local okt, has = pcall(function() return root:Contains('unlock_items') end)
        if not okt or not has then
            return nil
        end
        local arr = root:GetValue('unlock_items')
        if arr == nil then
            return nil
        end
        local out = {}
        local count = tonumber(arr.Count) or 0
        for i = 0, count - 1 do
            local v = arr[i]
            local id = nil
            if type(v) == 'number' then
                id = v
            elseif v ~= nil then
                local okv, iv = pcall(function() return v.Int end)
                if okv then
                    id = tonumber(iv)
                end
            end
            if id ~= nil and id > 0 then
                out[id] = true
            end
        end
        return out
    end)
    if not ok then
        print('[bp_hotfix] parse unlock_items failed: ' .. tostring(res))
        return nil
    end
    if res ~= nil and next(res) ~= nil then
        unlocked_items[bpId] = res
        local ids = {}
        for id in pairs(res) do
            ids[#ids + 1] = tostring(id)
        end
        table.sort(ids)
        print('[bp_hotfix] unlock_items bp=' .. tostring(bpId)
            .. ' ids=' .. table.concat(ids, ','))
        return res
    end
    return nil
end

-- The active account's row and marker are reloaded on login.
-- Per-season device preferences leak entitlements between local save slots.
local function unlocked(bpId)
    sync_session()
    bpId = tonumber(bpId) or tonumber(current_bp_id()) or 0
    if bpId <= 0 then return false end
    if bought[bpId] then
        return true
    end
    if unlocked_items_flagged(bpId) then
        return true
    end
    return row_flagged(bpId) or owned(bpId)
end

local function myUnlockLevel(self, bpId)
    if tonumber(bpId) and unlocked(bpId) then
        return CS.PassOrderUserData.PassOrderUnLockType.PassOrderUnLockTypeAdvanced
    end
    return self:UnlockLevel(bpId)
end

local function collect_controllers(res, scene_only)
    local out = {}
    if res == nil then
        return out
    end
    -- FindObjectsOfTypeAll 会把未实例化 prefab 资产也列进来（3060 既有补丁
    -- 同口径：gameObject.scene.name 非空才算场景内实例）。scene_only=true 时
    -- 过滤非场景对象，避免对 prefab/资产调 InitData/RefreshListUI 刷错误日志。
    local function in_scene(o)
        local ok_s, sn = pcall(function() return o.gameObject.scene.name end)
        return ok_s and sn ~= nil and sn ~= ''
    end
    local function keep(o)
        if o == nil then
            return false
        end
        if scene_only then
            return in_scene(o)
        end
        return true
    end
    if type(res) == 'table' then
        for _, o in ipairs(res) do
            if keep(o) then
                out[#out + 1] = o
            end
        end
        return out
    end
    local ok_len, n = pcall(function() return res.Length end)
    if ok_len and type(n) == 'number' then
        for i = 0, n - 1 do
            local ok_i, o = pcall(function() return res[i] end)
            if ok_i and keep(o) then
                out[#out + 1] = o
            end
        end
    end
    return out
end

local function find_pass_order_controllers()
    local out = {}
    local ok, res = pcall(function()
        return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.PassOrderController))
    end)
    if ok then
        out = collect_controllers(res)
    else
        print('[bp_hotfix] FindObjectsOfType failed: ' .. tostring(res))
    end
    -- Resources 能找到 inactive 实例；排除 prefab，并保留没有资源绑定时的旧入口。
    local ok_all, res_all = pcall(function()
        if CS.UnityEngine.Resources ~= nil then
            return CS.UnityEngine.Resources.FindObjectsOfTypeAll(typeof(CS.PassOrderController))
        end
        return CS.UnityEngine.Object.FindObjectsOfTypeAll(typeof(CS.PassOrderController))
    end)
    if ok_all then
        local all = collect_controllers(res_all, true)
        if #all > 0 then out = all end
    else
        print('[bp_hotfix] FindObjectsOfTypeAll failed: ' .. tostring(res_all))
    end
    if #out == 0 then
        local ok2, one = pcall(function()
            return CS.UnityEngine.Object.FindObjectOfType(typeof(CS.PassOrderController))
        end)
        if ok2 and one ~= nil then
            out[1] = one
        end
    end
    return out
end

local function resolve_order(self)
    local ok, cur = pcall(function() return self.currentOrder end)
    if ok and cur ~= nil then
        return cur
    end
    local ok2, order = pcall(function()
        return CS.PassOrderUserData.Instance:HasActivePassOrder()
    end)
    if ok2 then
        return order
    end
    return nil
end

local function parent_page(box)
    local ok, page = pcall(function()
        return box:GetComponentInParent(typeof(CS.PassOrderController))
    end)
    if ok then return page end
end

local function matching_page(page, bpId, purchase)
    local ok, matches = pcall(function()
        local order = page.currentOrder
        return order ~= nil and tonumber(order.id) == bpId and page.gameObject.activeInHierarchy == true
            and (purchase == nil or page == purchase.page or page.buyPassController == purchase.owner)
    end)
    return ok and matches
end

local function refresh_pass_order(self, bpId, active_controller, purchase)
    -- 官方 PassOrderBuyLevelController.RequestBuyGoodHandle 成功链同款：
    -- PassOrderController.RefreshGetAllBtnStatus(true) → RefreshListUI()；
    -- 这里额外 InitData(order) 让页头/皮肤/等级区一起刷新。
    local order = purchase and purchase.order or resolve_order(self)
    if order == nil or tonumber(order.id) ~= bpId then return false end
    local controllers = active_controller and {active_controller} or find_pass_order_controllers()
    if purchase and not active_controller and purchase.page then
        -- Prefer the captured parent, but a remounted controller can still own
        -- the very same purchase box; it must independently prove that link.
        table.insert(controllers, 1, purchase.page)
    end
    if #controllers == 0 then
        -- 兜底：购买框/当前对象层级内查找（按钮通常挂在协议页子节点）。
        local anc = parent_page(self)
        if anc ~= nil then
            controllers[1] = anc
        end
    end
    if #controllers == 0 then
        print('[bp_hotfix] refresh skipped: no PassOrderController bp=' .. tostring(bpId))
        return false
    end
    local refreshed, partial = 0, 0
    local attempted = {}
    for _, po in ipairs(controllers) do
        if not attempted[po] and matching_page(po, bpId, purchase) then
            attempted[po] = true
            local ok_i, err_i = pcall(function() po:InitData(order) end)
            if not ok_i then
                print('[bp_hotfix] PassOrderController:InitData failed: ' .. tostring(err_i))
            end
            local ok_b, err_b = pcall(function() po:RefreshGetAllBtnStatus(true) end)
            if not ok_b then
                -- 兼容无参重载：true 参数不被接受时改调无参形态。
                local ok_b2, err_b2 = pcall(function() po:RefreshGetAllBtnStatus() end)
                if ok_b2 then
                    ok_b = true
                else
                    err_b = tostring(err_b) .. ' / noarg: ' .. tostring(err_b2)
                end
            end
            if not ok_b then
                print('[bp_hotfix] PassOrderController:RefreshGetAllBtnStatus failed: ' .. tostring(err_b))
            end
            local ok_l, err_l = pcall(function() po:RefreshListUI() end)
            if not ok_l then
                print('[bp_hotfix] PassOrderController:RefreshListUI failed: ' .. tostring(err_l))
            end
            if ok_i and ok_b and ok_l then
                refreshed = refreshed + 1
                if purchase then return true end
            elseif ok_i or ok_b or ok_l then
                partial = partial + 1
            end
        end
    end
    print('[bp_hotfix] PassOrderController calls complete=' .. tostring(refreshed)
        .. ' partial=' .. tostring(partial) .. ' failed=' .. tostring(#controllers - refreshed - partial)
        .. ' missingOrder=' .. tostring(order == nil) .. ' bp=' .. tostring(bpId))
    return refreshed == #controllers
end

local function try_refresh_pass_order(self, bpId, active_controller, purchase)
    local ok, complete
    if purchase or active_controller then
        ok, complete = pcall(refresh_pass_order, self, bpId, active_controller, purchase)
    else
        ok, complete = pcall(refresh_pass_order, self, bpId)
    end
    if not ok then
        print('[bp_hotfix] refresh exception bp=' .. tostring(bpId) .. ': ' .. tostring(complete))
    elseif not complete then
        print('[bp_hotfix] refresh incomplete bp=' .. tostring(bpId))
    end
    return ok and complete
end

local function apply_failed_marker(self, bpId)
    -- 购买失败（服务端回 status=0）的玩家可感知标记：把购买按钮价格文案改成
    -- 失败提示；failed[bpId] 保留到下一次成功购买才清掉，Start/刷新时也会
    -- 先显示该标记（不是只写 logcat）。
    if failed[bpId] ~= true then
        return false
    end
    local shown = false
    pcall(function()
        local t = self.normalPassBuyPrice_Tex
        if t ~= nil then
            t.text = FAILED_TEXT
            shown = true
        end
    end)
    pcall(function()
        local t2 = self.deluxePassBtn_BuyPrice_Tex
        if t2 ~= nil then
            t2.text = FAILED_TEXT
            shown = true
        end
    end)
    return shown
end

local function realtime()
    return tonumber(CS.UnityEngine.Time.realtimeSinceStartup)
end

local function show_price(self, text)
    if self.normalPassBuyPrice_Tex then self.normalPassBuyPrice_Tex.text = text end
    if self.deluxePassBtn_BuyPrice_Tex then self.deluxePassBtn_BuyPrice_Tex.text = text end
end

local function quote_from(root, bpId)
    local status = read_status(root)
    if status ~= 1 and status ~= 0 then return nil end
    local ok, quote = pcall(function() return root:GetValue('gf_bp_quote') end)
    if ok and json_int(quote, 'battlepass_id', 1, 2147483647) == bpId then
        return json_int(quote, 'price_gem', 1, 2147483644)
    end
end

local function current_box(self, bpId, order)
    return current_bp_id() == bpId and self.currentOrder == order
        and order ~= nil and tonumber(order.id) == bpId
        and self.gameObject.activeInHierarchy
end

local function refresh_quote_label(self, quote)
    quote.normal, quote.deluxe = nil, nil
    if quotes[self] ~= quote or not current_box(self, quote.bp, quote.order) or unlocked(quote.bp) then return end
    local price = quote.price
    local text = price and ('钻石 ' .. price) or (quote.loading and UNKNOWN_PRICE or NO_PRICE)
    show_price(self, text)
    if price then
        quote.normal, quote.deluxe = self.normalPassBuyPrice_Tex, self.deluxePassBtn_BuyPrice_Tex
        return quote.normal ~= nil or quote.deluxe ~= nil
    end
end

local function validate_purchase_ack(bpId, root)
    -- The reply belongs to the confirmed request, not to the currently displayed period.
    if root == nil or read_status(root) ~= 1
            or json_int(root, 'battlepass_id', 1, 2147483647) ~= bpId then return nil end
    local ack, bonus = root:GetValue('gf_bp'), root:GetValue('bonus')
    local items = root:GetValue('unlock_items')
    if not (ack and ack.IsObject and bonus and bonus.IsObject and items and items.IsArray) then return nil end
    for i = 0, items.Count - 1 do
        local item = items[i]
        if not item or not item.IsInt or item.Int <= 0 then return nil end
    end
    if json_int(ack, 'battlepass_id', 1, 2147483647) ~= bpId then return nil end
    local gem = json_int(ack, 'gem', 0, 2147483647)
    local purchased = json_int(ack, 'purchased', 0, 1)
    if gem == nil or purchased == nil or CS.GameData.userInfo == nil then return nil end
    return {gem = gem, purchased = purchased, revision = json_int(root, 'gf_wallet_revision', 1, 2147483647)}
end

local function apply_purchase_ack(bpId, ack, serial)
    -- 两期可以同时成交。按服务端锁内顺序投影余额，旧服务端回退到请求顺序。
    if (ack.revision and ack.revision > session.wallet)
            or (not ack.revision and session.wallet == 0 and serial > session.applied) then
        CS.GameData.userInfo.gem = ack.gem
        session.wallet = ack.revision or session.wallet
        session.applied = serial
    end
    local ok, row = pcall(function()
        return CS.PassOrderUserData.Instance.dynamicDataMap:get_Item(bpId)
    end)
    if ok and row ~= nil then
        pcall(function() if not row.isExpired then row.extraBonus = 1 end end)
    end
    return ack.purchased == 1
end

local function finish_buy(pending, data, reason)
    sync_session()
    if pending.handled then return end
    pending.handled = true
    take_pending(pending)
    local self, bpId = pending.owner, pending.bp
    if pending.quote then
        local root = not reason and pending.text and decode_response_text(pending.text) or nil
        local price = quote_from(root, bpId)
        local quote = pending.quote
        if quotes[self] == quote and quote.revision == quote_revision[bpId] then
            quote.loading, quote.price = false, price
            pcall(refresh_quote_label, self, quote)
        end
        return
    end
    local first_purchase, replacement_price = false, nil
    local ok, success = pcall(function()
        if reason and not pending.validated then
            print('[bp_hotfix] buy ' .. reason .. ' bp=' .. tostring(bpId))
            return false
        end
        local root = pending.root or (pending.text ~= nil and decode_response_text(pending.text) or nil)
        local source = pending.text ~= nil and 'captured' or 'callback'
        if root == nil then root = response_root(data) end
        local status = read_status(root)
        print('[bp_hotfix] buy callback bp=' .. tostring(bpId)
            .. ' source=' .. source .. ' root=' .. tostring(root ~= nil)
            .. ' status=' .. tostring(status))
        if status ~= 1 then
            replacement_price = quote_from(root, bpId)
            local why = status == 0 and 'buy failed status=0' or 'buy failed invalid response'
            print('[bp_hotfix] ' .. why .. ' bp=' .. tostring(bpId))
            return false
        end
        -- Only the WWW handler may validate and run native effects for our request.
        if not pending.validated or pending.session ~= session then return false end
        bought[bpId] = true
        first_purchase = apply_purchase_ack(bpId, pending.validated, pending.serial)
        remember_unlock_items(bpId, root)
        return true
    end)
    if not ok then print('[bp_hotfix] buy callback failed: ' .. tostring(success)) end
    if (ok and success) or bought[bpId] then
        failed[bpId] = nil
    else
        -- Any unsuccessful confirmation invalidates previously rendered prices in
        -- all boxes for this period. Only the originating box may display the reply.
        quote_revision[bpId] = (quote_revision[bpId] or 0) + 1
        local quote = pending.confirmation
        local rendered = false
        if replacement_price and quotes[self] == quote then
            quote.price, quote.revision = replacement_price, quote_revision[bpId]
            local ok_q, shown = pcall(refresh_quote_label, self, quote)
            rendered = ok_q and shown
        end
        if rendered then
            failed[bpId] = nil
        else
            if quotes[self] == quote then quotes[self] = nil end
            failed[bpId] = true
        end
    end
    if not (ok and success) then
        if failed[bpId] and quotes[self] == nil then
            local ok_m, shown = pcall(function()
                return current_box(self, bpId, pending.order) and apply_failed_marker(self, bpId)
            end)
            print('[bp_hotfix] buy failed marker bp=' .. tostring(bpId) .. ' shown=' .. tostring(ok_m and shown or false))
        end
        return
    end
    -- The wallet/header is session-wide; only the original still-matching
    -- box and page may consume a UI refresh for this purchase.
    pcall(function() CS.CommonTopController.TriggerRefershResourceEvent() end)
    sync_session()
    if pending.session ~= session or current_bp_id() ~= bpId then return end
    local ok_i, err_i = pcall(function()
        if current_box(self, bpId, pending.order) then self:InitData(pending.order) end
    end)
    if not ok_i then
        print('[bp_hotfix] buy InitData failed: ' .. tostring(err_i))
    end
    sync_session()
    if pending.session ~= session or current_bp_id() ~= bpId then return end
    pending.next_try = realtime()
    pending_refresh = pending
    if try_refresh_pass_order(self, bpId, nil, pending) and pending_refresh == pending then
        pending_refresh = nil
    end
    if first_purchase and pending.session == session and current_bp_id() == bpId then
        pcall(function()
            for _, page in ipairs(find_pass_order_controllers()) do
                if matching_page(page, bpId, pending)
                        and page.buyPassController == self and self.gameObject.activeInHierarchy then
                    page:Hidden()
                    local data = CS.PassGetItemData()
                    data.normalPay = true
                    CS.GameData.queuePerformance:Enqueue(CS.Performance(data))
                    CS.UIManager.Instance:DequeuePerformance()
                    break
                end
            end
        end)
    end
end

local function expire_pending()
    sync_session()
    live_refresh_task()
    local now = realtime()
    for i = #pending_buys, 1, -1 do
        if now >= pending_buys[i].deadline then
            finish_buy(pending_buys[i], nil, 'timed out')
        end
    end
end

local function enqueue(pending, request_factory)
    pending_buys[#pending_buys + 1] = pending
    local ok, err = pcall(function()
        local createConnection = xlua.get_generic_method(CS.ConnectionController, 'CreateConnection')
        local createRequest = createConnection(CS.RequestGetBonus)
        local request = request_factory()
        pending.request = request
        custom_requests[request] = true
        -- 元数据 59323：CreateConnection<T>(request, successHandler, failedHandler)。
        createRequest(request, function(data)
            finish_buy(pending, data)
        end, function()
            finish_buy(pending, nil, 'transport failed')
        end)
    end)
    if not ok then finish_buy(pending, nil, 'dispatch failed: ' .. tostring(err)) end
end

local function fetch_quote(self, bpId)
    local order = self.currentOrder
    if bpId <= 0 or not current_box(self, bpId, order) then return end
    local quote = {bp = bpId, order = order, revision = quote_revision[bpId], loading = true}
    quotes[self] = quote
    refresh_quote_label(self, quote)
    enqueue({bp = bpId, owner = self, order = order, quote = quote, deadline = realtime() + purchase_timeout},
        function() return CS.RequestGetBonus(-1, 99, bpId, nil) end)
end

local function buy(self, deluxe)
    local bpId = current_bp_id()
    expire_pending()
    if bpId <= 0 then return end
    for _, pending in ipairs(pending_buys) do
        if pending.bp == bpId and not pending.quote then return end
    end
    local ok_u, already = pcall(unlocked)
    if ok_u and already then
        pcall(function() self:InitData(self.currentOrder) end)
        try_refresh_pass_order(self, bpId)
        return
    end
    local order = self.currentOrder
    if not current_box(self, bpId, order) then return end
    local quote = quotes[self]
    if not quote or quote.bp ~= bpId or quote.order ~= order or quote.revision ~= quote_revision[bpId] then
        return fetch_quote(self, bpId)
    end
    if quote.loading then return end
    if not quote.price then return fetch_quote(self, bpId) end
    local label, rendered
    if deluxe then label, rendered = self.deluxePassBtn_BuyPrice_Tex, quote.deluxe
    else label, rendered = self.normalPassBuyPrice_Tex, quote.normal end
    if not label or label ~= rendered or label.text ~= ('钻石 ' .. quote.price) then
        return refresh_quote_label(self, quote)
    end
    session.sent = session.sent + 1
    enqueue({bp = bpId, owner = self, order = order, confirmation = quote, serial = session.sent,
        page = parent_page(self), session = session, deadline = realtime() + purchase_timeout},
        function() return CS.RequestGetBonus(bpId, 99, 3 + quote.price, nil) end)
end

local function setPrice(self)
    local ok_u, is_unlocked = pcall(unlocked)
    if ok_u and is_unlocked then
        -- 官方补丁同款：解锁后两个购买按钮挂「已购买」角标图（Delux 拼写照抄原类名）
        pcall(function()
            if self.normalPassBuyImgObj ~= nil then
                self.normalPassBuyImgObj:SetActive(true)
            end
            if self.deluxPassBuyImgObj ~= nil then
                self.deluxPassBuyImgObj:SetActive(true)
            end
        end)
        return
    end
    local bpId = current_bp_id()
    if failed[bpId] == true then
        pcall(function() apply_failed_marker(self, bpId) end)
        return
    end
    fetch_quote(self, bpId)
end

local function myStart(self)
    sync_session()
    quotes[self] = nil
    self:Start()
    pcall(function() setPrice(self) end)
    self.normalPassBuy_Btn.onClick:RemoveAllListeners()
    self.normalPassBuy_Btn:AddOnClick(function() buy(self) end)
    self.deluxePassBtn_Buy_Btn.onClick:RemoveAllListeners()
    self.deluxePassBtn_Buy_Btn:AddOnClick(function() buy(self, true) end)
end

-- RequestGetBonus.SuccessHandleData(WWW) 是唯一能拿到真实响应的地方：其内部
-- www.text → ConnectionController.DecodeAndMapJson(...)，再把解码出的 JsonData
-- 按 this.type 处理（type=99 时读 bonus/unlock_items 等）。普通请求原样交回；
-- 本补丁自己的确认价请求须在原生发奖/刷新前验包，仅有效且未处理的回包放行。
-- 不为请求对象伪造响应字段；使用同一 DecodeAndMapJson 解码。
-- Unlike hotfix_ex, reinstall before returning OR rethrowing: hotfix_ex's
-- unregister/call/reinstall sequence leaves the hook removed on native errors.
local function success_wrapper(self, www)
    xlua.hotfix(CS.RequestGetBonus, 'SuccessHandleData', nil)
    local ret = table.pack(pcall(function()
        sync_session()
        local pending = find_pending(self)
        if pending == nil then
            if custom_requests[self] then return end
            for request in pairs(custom_requests) do
                local ok, same = pcall(function() return CS.System.Object.ReferenceEquals(request, self) end)
                if ok and same then return end
            end
        end
        if pending == nil then return self:SuccessHandleData(www) end
        if pending.received then return end
        pending.received = true
        pcall(capture_success_response, self, www)
        if pending.quote then return end -- custom read-only reply, never a native award
        if pending.session ~= session then return end
        local root = decode_response_text(pending.text)
        local valid, ack = pcall(validate_purchase_ack, pending.bp, root)
        if not valid or not ack then return end
        pending.validated, pending.root = ack, root
        local native = table.pack(pcall(function() return self:SuccessHandleData(www) end))
        if not native[1] then
            print('[bp_hotfix] 成交后原生界面更新失败: ' .. tostring(native[2]))
            finish_buy(pending, nil)
            return
        end
        return table.unpack(native, 2, native.n)
    end))
    xlua.hotfix(CS.RequestGetBonus, 'SuccessHandleData', success_wrapper)
    if not ret[1] then error(ret[2], 0) end
    return table.unpack(ret, 2, ret.n)
end
xlua.hotfix(CS.RequestGetBonus, 'SuccessHandleData', success_wrapper)

-- ConnectionController.Update remains live while the order panel is inactive.
util.hotfix_ex(CS.ConnectionController, 'Update', function(self)
    self:Update()
    expire_pending()
end)

util.hotfix_ex(CS.PassOrderController, 'Update', function(self)
    self:Update()
    sync_session()
    local task = live_refresh_task()
    if task == nil then return end
    local now = realtime()
    if now >= task.next_try and matching_page(self, task.bp, task) then
        task.next_try = now + refresh_retry_seconds
        if try_refresh_pass_order(task.owner, task.bp, self, task) and pending_refresh == task then
            pending_refresh = nil
        end
    end
end)

util.hotfix_ex(CS.PassBuyPassBoxController, 'Start', myStart)
util.hotfix_ex(CS.PassOrderUserData, 'UnlockLevel', myUnlockLevel)
