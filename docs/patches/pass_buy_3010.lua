-- 3.0600_506 本地购买。两个入口共用当期付费解锁。
local util = require 'xlua.util'
xlua.private_accessible(CS.PassBuyPassBoxController)
xlua.private_accessible(CS.PassOrderUserData)
xlua.private_accessible(CS.PassOrderController)
xlua.private_accessible(CS.GameData)
xlua.private_accessible(CS.CommonTopController)

local PRICE = 30
local LABEL = "钻石 " .. PRICE

local function notify(reason, text)
    print('[bp] ' .. reason)
    local ok = pcall(function() CS.CommonController.LightMessageTips(text) end)
    if not ok then print('[bp] tips failed') end
end

local function protect(label, fn, ...)
    local ok, value = pcall(fn, ...)
    if ok then return value end
    -- 不把网络正文、账号或异常全文送进日志。
    local line = tostring(value):match(':(%d+):')
    print('[bp] ' .. label .. ' failed' .. (line and (' @' .. line) or ''))
    if label == 'buy' or label == 'confirm' then
        notify('retry', '购买请求异常，请刷新后重试')
    end
end

local warnedLookup = false

local function rowFor(user, id)
    local map = user and user.dynamicDataMap
    if not map or not id then return end
    -- 优先一次取回 bool 和 out 值。506 的整数键也可在判存后用数字索引。
    local tryGet = map.TryGetValue
    if tryGet then
        local ok, found, row = pcall(tryGet, map, id)
        if ok and found == false then return end
        if ok and found == true and row then return row end
        if not warnedLookup then
            warnedLookup = true
            print('[bp] TryGetValue fallback')
        end
    end
    if map.ContainsKey then
        if map:ContainsKey(id) then return map[id] end
        return
    end
    if not map.GetEnumerator then return map[id] end
    local it = map:GetEnumerator()
    local row
    while it:MoveNext() do
        local pair = it.Current
        if pair.Key == id then
            row = pair.Value
            break
        end
    end
    if it.Dispose then it:Dispose() end
    return row
end

local function unlocked(row)
    return row and not row.isExpired and tonumber(row.extraBonus) == 1
end

local function myUnlockLevel(self, bpId)
    if protect('row', function() return unlocked(rowFor(self, bpId)) end) then
        return CS.PassOrderUserData.PassOrderUnLockType.PassOrderUnLockTypeAdvanced
    end
    return self:UnlockLevel(bpId)
end

local function setVisible(obj, show)
    if obj and obj.activeSelf ~= show then obj:SetActive(show) end
end

local function setPrice(self)
    local normal, deluxe = self.normalPassBuyPrice_Tex, self.deluxePassBtn_BuyPrice_Tex
    if normal and normal.text ~= LABEL then normal.text = LABEL end
    if deluxe and deluxe.text ~= LABEL then deluxe.text = LABEL end
    local order = self.currentOrder
    local owned = order and unlocked(rowFor(CS.PassOrderUserData.Instance, order.id)) or false
    setVisible(self.normalDiscountPrice_Obj, false)
    setVisible(self.deluxeDiscountPrice_Obj, false)
    setVisible(self.normalPassBuyPrice_Obj, not owned)
    setVisible(self.deluxePassBuyPrice_Obj, not owned)
    setVisible(self.normalPassBuyImgObj, owned)
    setVisible(self.deluxPassBuyImgObj, owned)
end

local function showPurchase()
    local data = CS.PassGetItemData()
    data.normalPay = true
    CS.GameData.queuePerformance:Enqueue(CS.Performance(data))
    CS.UIManager.Instance:DequeuePerformance()
end

local function findPage(self, bpId)
    local function current(page)
        return page and page.currentOrder and page.currentOrder.id == bpId
            and page.buyPassController == self
    end
    local cls = typeof(CS.PassOrderController)
    local page = CS.UnityEngine.Object.FindObjectOfType(cls)
    if current(page) then return page end
    local pages = CS.UnityEngine.Resources.FindObjectsOfTypeAll(cls)
    for i = 0, pages.Length - 1 do
        local candidate = pages[i]
        local ok, match = pcall(function()
            local scene = candidate.gameObject.scene
            return scene and scene.name and scene.name ~= '' and current(candidate)
        end)
        if ok and match then return candidate end
    end
end

local function refresh(self, bpId, purchased)
    protect('top', function() CS.CommonTopController.TriggerRefershResourceEvent() end)
    local page = protect('page', findPage, self, bpId)
    if not page then return end
    local visible = protect('visible', function()
        return page.buyPassController == self and self.gameObject.activeInHierarchy
    end)
    if visible then
        protect('price', function() self:RefreshPriceLabel() end)
        protect('close', function() page:Hidden() end)
    end
    protect('list', function() page:RefreshListUI() end)
    protect('claim', function() page:RefreshGetAllBtnStatus(true) end)
    if visible and purchased then protect('purchase', showPurchase) end
end

-- 506 的 CreateConnection 回调参数可能没有 WWW.text。仅接管本脚本的请求。
local pending = setmetatable({}, {__mode = 'k'})
local wallets = setmetatable({}, {__mode = 'k'})

local function matchingRequest(request)
    if pending[request] then return request end
    for key in pairs(pending) do
        local ok, same = pcall(function() return CS.System.Object.ReferenceEquals(key, request) end)
        if ok and same then return key end
    end
end

local function onSuccess(request, www)
    local cls = CS.RequestGetBonus
    xlua.hotfix(cls, 'SuccessHandleData', nil)
    local result = table.pack(pcall(function()
        local key = matchingRequest(request)
        if not key then return request:SuccessHandleData(www) end
        local confirm = pending[key]
        if confirm == true then return end
        pending[key] = true
        if not protect('confirm', confirm, www) then return end
        return protect('native', function() return request:SuccessHandleData(www) end)
    end))
    xlua.hotfix(cls, 'SuccessHandleData', onSuccess)
    if not result[1] then error(result[2], 0) end
    return table.unpack(result, 2, result.n)
end

local function buy(self)
    local user, info = CS.PassOrderUserData.Instance, CS.GameData.userInfo
    local order = user and user:HasActivePassOrder()
    local bpId = order and order.id
    if not info or type(bpId) ~= 'number' or bpId <= 0 or not self.currentOrder or self.currentOrder.id ~= bpId then
        return notify('period', '前线协议期号无效，请重新进入')
    end
    local row = rowFor(user, bpId)
    if not row or row.isExpired then
        return notify('expired', '本期前线协议未开放或已过期')
    end
    if unlocked(row) then
        notify('owned', '本期前线协议已解锁')
        return setPrice(self)
    end
    if info.gem < PRICE then
        return notify('balance', '钻石不足，需要 ' .. PRICE .. ' 钻石')
    end

    local wallet = wallets[info]
    if not wallet then
        wallet = {sent = 0, applied = 0, revision = 0}
        wallets[info] = wallet
    end
    wallet.sent = wallet.sent + 1
    local serial = wallet.sent
    local function current()
        if CS.PassOrderUserData.Instance ~= user or CS.GameData.userInfo ~= info then return false end
        local active = user:HasActivePassOrder()
        return active and active.id == bpId and rowFor(user, bpId) == row
            and not row.isExpired and not unlocked(row)
    end
    local function reject()
        notify('rejected', '购买未成功，请刷新前线协议后重试')
    end
    local function confirm(req)
        if not current() then return end
        if not req or not req.text or req.text == '' then
            return notify('network', '网络异常，请刷新后重试')
        end
        local json = CS.ConnectionController.DecodeAndMapJson(req.text, true)
        if not json or (json:Contains('status') and json:GetValue('status').Int ~= 1)
            or not json:Contains('gf_bp') then return reject() end
        local ack = json:GetValue('gf_bp')
        if not ack or not ack:Contains('battlepass_id') or not ack:Contains('gem')
            or not ack:Contains('purchased') or ack:GetValue('battlepass_id').Int ~= bpId then
            return reject()
        end
        local gem = ack:GetValue('gem').Int
        local first = ack:GetValue('purchased').Int
        if not gem or gem < 0 or (first ~= 0 and first ~= 1) then return reject() end
        -- 只同步当期解锁和扣后余额。领奖列表与奖包仍由原生领取路径处理。
        local revision = json:Contains('gf_wallet_revision') and json:GetValue('gf_wallet_revision').Int
        if revision then
            if type(revision) ~= 'number' or revision < 0 or revision % 1 ~= 0 then return reject() end
            if revision < wallet.revision then return end
        end
        if (revision and revision > wallet.revision)
                or (wallet.revision == 0 and serial > wallet.applied) then
            wallet.revision = revision or 0
            wallet.applied = serial
            info.gem = gem
        end
        row.extraBonus = 1
        protect('refresh', refresh, self, bpId, first == 1)
        return true
    end
    local function failed()
        if current() then notify('request', '网络异常或服务端拒绝购买，请刷新后重试') end
    end
    local create = xlua.get_generic_method(CS.ConnectionController, 'CreateConnection')(CS.RequestGetBonus)
    local request = CS.RequestGetBonus(bpId, 99, 1, nil)
    pending[request] = confirm
    create(request, function(response)
        if pending[request] == confirm and protect('confirm', confirm, response) then
            pending[request] = true
        end
    end, function()
        if pending[request] ~= confirm then return end
        pending[request] = true
        protect('confirm', failed)
    end)
end

local function bind(self)
    local normal, deluxe = self.normalPassBuy_Btn, self.deluxePassBtn_Buy_Btn
    local click = CS.UnityEngine.Events.UnityAction(function() protect('buy', buy, self) end)
    local function prepare(button)
        local event = CS.System.Activator.CreateInstance(button.onClick:GetType())
        event:AddListener(click)
        return event
    end
    -- 两个 ButtonClickedEvent 都成功接入委托后再替换，失败时原监听仍可用。
    local left, right = prepare(normal), prepare(deluxe)
    normal.onClick, deluxe.onClick = left, right
end

local watched = setmetatable({}, {__mode = 'k'})

local function watch(self, scroll, side)
    local events = watched[self] or {}
    watched[self] = events
    local function update()
        local count = self[side .. 'Count']
        local x = count > 0 and scroll.horizontalNormalizedPosition or 0
        local edge = count > 0 and 1 / count or 1
        setVisible(self[side .. 'ArrowLeft'], x > edge)
        setVisible(self[side .. 'ArrowRight'], x < 1 - edge)
    end
    update()
    local changed = assert(scroll.onValueChanged)
    if events[side] == changed then return end
    -- 506 的 UnityEvent<Vector2>.Invoke 在 0x51f8560 支持无参 InvokableCall。
    -- 只追加自己的监听，不依赖未找到的 void(Vector2) Lua 委托桥。
    local E = CS.UnityEngine.Events
    xlua.private_accessible(E.UnityEventBase)
    local listener = E.UnityAction(function()
        if events[side] == changed then protect('scroll', update) end
    end)
    changed:AddCall(E.InvokableCall(listener))
    events[side] = changed
end

local function myStart(self)
    self:Start()
    protect('price', setPrice, self)
    protect('bind', bind, self)
end

local function myInitData(self, order)
    self:InitData(order)
    protect('price', setPrice, self)
    protect('bind', bind, self)
    protect('normal scroll', function() watch(self, self.srNormalList, 'normal') end)
    protect('deluxe scroll', function() watch(self, self.srDeluxeList, 'deluxe') end)
end

local function myRefreshPriceLabel(self)
    self:RefreshPriceLabel()
    protect('price', setPrice, self)
end

util.hotfix_ex(CS.PassBuyPassBoxController, 'Start', myStart)
util.hotfix_ex(CS.PassOrderUserData, 'UnlockLevel', myUnlockLevel)
util.hotfix_ex(CS.PassBuyPassBoxController, 'InitData', myInitData)
util.hotfix_ex(CS.PassBuyPassBoxController, 'RefreshPriceLabel', myRefreshPriceLabel)
-- 506 原 Update 只轮询两栏箭头。无需每帧解挂和重挂热修。
xlua.hotfix(CS.PassBuyPassBoxController, 'Update', function() end)
xlua.private_accessible(CS.RequestGetBonus)
xlua.hotfix(CS.RequestGetBonus, 'SuccessHandleData', onSuccess)
