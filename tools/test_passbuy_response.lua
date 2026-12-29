-- Lua 5.3 test harness for tools/_lua_new/passbuypassbox.lua (hotfix v5).
-- Run from repo root; reads the script and exercises buy/response paths with
-- mocked CS / xlua / util (util.hotfix_ex copied from the APK's xlua util.lua).
-- Usage: lua53 tools/test_passbuy_response.lua [source.lua]

local src_path = (arg and arg[1]) or rawget(_G, 'PASSBUY_SOURCE')
    or 'tools/_lua_new/passbuypassbox.lua'
local fh, ferr = io.open(src_path, 'rb')
assert(fh, tostring(ferr))
local source = fh:read('*a')
fh:close()

-- xLua util.hotfix_ex implementation recovered from APK assets
-- (4397ec772c2d41e46a9766cf46b8bec6: util.lua): unregister during call.
local function make_mock_env()
    local out = {}
    local function emit(line)
        out[#out + 1] = tostring(line)
    end

    local hotfix_reg = {}
    local objects_mt = setmetatable({}, { __mode = 'k' })

    local function new_class(name, methods)
        local cls = methods or {}
        cls.__class_name = name
        return cls
    end

    local function new_obj(cls, fields)
        local o = fields or {}
        local mt = {
            __index = function(_, k)
                local reg = hotfix_reg[cls]
                if reg and reg[k] ~= nil then
                    return reg[k]
                end
                return cls[k]
            end,
        }
        setmetatable(o, mt)
        return o
    end

    local xlua = {}
    xlua.private_accessible = function() end
    xlua.hotfix = function(cs, field, func)
        assert(type(field) == 'string')
        if func == nil then
            if hotfix_reg[cs] then
                hotfix_reg[cs][field] = nil
            end
        else
            hotfix_reg[cs] = hotfix_reg[cs] or {}
            hotfix_reg[cs][field] = func
        end
    end
    local util = {}
    function util.hotfix_ex(cs, field, func)
        assert(type(field) == 'string' and type(func) == 'function',
            'invalid argument: #2 string needed, #3 function needed!')
        local function func_after(...)
            xlua.hotfix(cs, field, nil)
            local ret = { func(...) }
            xlua.hotfix(cs, field, func_after)
            return table.unpack(ret)
        end
        xlua.hotfix(cs, field, func_after)
    end
    local last_created = nil
    xlua.get_generic_method = function(cls, name)
        assert(cls and name == 'CreateConnection')
        return function(req_cls)
            return function(request, cb, failed_cb)
                last_created = { request = request, cb = cb, failed_cb = failed_cb }
                if request.battlepass_id == -1 and request.type == 99 then
                    out.quote = last_created
                    return
                end
                out.connections = out.connections or {}
                out.connections[#out.connections + 1] = last_created
                emit('[mock] enqueue ' .. tostring(req_cls.__class_name)
                    .. ' bp=' .. tostring(request.battlepass_id)
                    .. ' type=' .. tostring(request.type))
            end
        end
    end

    -- JsonData mock
    local function jscalar(n)
        return { Int = n, IsInt = type(n) == 'number' and n % 1 == 0, __is_scalar = true }
    end
    local function jarray(items)
        local o = { IsArray = true }
        local raw = {}
        for i, v in ipairs(items) do
            raw[i - 1] = type(v) == 'table' and v or jscalar(v)
        end
        o.Count = #items
        setmetatable(o, {
            __index = function(_, k)
                if raw[k] ~= nil then return raw[k] end
                return nil
            end,
        })
        return o
    end
    local function jobject(fields)
        local o = {IsObject = true}
        o.Contains = function(self, key)
            return fields[key] ~= nil
        end
        o.GetValue = function(self, key)
            return fields[key]
        end
        return o
    end
    local Json = { jscalar = jscalar, jarray = jarray, jobject = jobject }

    -- Known server responses used by tests; keyed by raw www.text.
    local response_by_text = {}
    local decode_calls = { n = 0, last_text = nil }
    local native_calls = { n = 0, n99 = 0 }
    local refresh_calls = { init = 0, getall = 0, list = 0, res = 0 }
    local get_items = {}

    local clock = { realtimeSinceStartup = 0 }
    local ConnectionController = new_class('ConnectionController', {
        Update = function() end,
        DecodeAndMapJson = function(wwwText, printLog)
            decode_calls.n = decode_calls.n + 1
            decode_calls.last_text = wwwText
            emit('[mock] DecodeAndMapJson printLog=' .. tostring(printLog)
                .. ' text=' .. tostring(wwwText))
            return response_by_text[wwwText]
        end,
    })

    local RequestGetBonus
    local function make_request(bp, typ, param)
        return new_obj(RequestGetBonus, {
            battlepass_id = bp,
            type = typ,
            param = param,
        })
    end
    RequestGetBonus = new_class('RequestGetBonus', {
        SuccessHandleData = function(self, www)
            native_calls.n = native_calls.n + 1
            if tonumber(self.type) == 99 then
                native_calls.n99 = native_calls.n99 + 1
            end
            local text = www and www.text or nil
            self.nativeDecoded = ConnectionController.DecodeAndMapJson(text, true)
            if self.nativeError then error(self.nativeError, 0) end
            return self.nativeDecoded, nil, self.type
        end,
    })
    setmetatable(RequestGetBonus, {
        __call = function(_, bp, typ, param, pkg)
            return make_request(bp, typ, param)
        end,
    })

    local PassOrderController = new_class('PassOrderController', {
        Update = function() end,
        InitData = function(self, order)
            refresh_calls.init = refresh_calls.init + 1
            return true
        end,
        RefreshGetAllBtnStatus = function(self, flag)
            refresh_calls.getall = refresh_calls.getall + 1
            return true
        end,
        RefreshListUI = function(self)
            refresh_calls.list = refresh_calls.list + 1
            return true
        end,
    })
    local fake_po = new_obj(PassOrderController, {
        gameObject = {scene = {name = 'PassOrder'}, activeInHierarchy = true},
    })
    local prefab = new_obj(PassOrderController, {
        gameObject = {scene = {name = ''}, activeInHierarchy = false},
    })

    local PassOrderUserData = new_class('PassOrderUserData', {
        UnlockLevel = function(self, bpId)
            return 'native_unlock'
        end,
    })
    PassOrderUserData.PassOrderUnLockType = {
        PassOrderUnLockTypeAdvanced = 'advanced',
    }
    local active_order = { id = 45 }
    fake_po.currentOrder = { id = 45 }
    local dyn_map = {
        get_Item = function(self, key)
            return nil
        end,
    }
    PassOrderUserData.Instance = new_obj(PassOrderUserData, {
        HasActivePassOrder = function(self) return active_order end,
        dynamicDataMap = dyn_map,
    })

    local GameData = new_class('GameData', {
        userInfo = {userId = 42},
        GetItem = function(itemId)
            return get_items[itemId] or 0
        end,
    })

    local CommonTopController = new_class('CommonTopController', {
        TriggerRefershResourceEvent = function()
            refresh_calls.res = refresh_calls.res + 1
        end,
    })

    local UnityEngineObject = new_class('Object', {
        FindObjectsOfType = function(t)
            return fake_po.gameObject.activeInHierarchy and { fake_po } or {}
        end,
        FindObjectsOfTypeAll = function()
            error('Object.FindObjectsOfTypeAll is not bound')
        end,
    })
    local UnityEngine = { Object = UnityEngineObject, Time = clock,
        Resources = { FindObjectsOfTypeAll = function() return { prefab, fake_po } end },
    }

    local PassBuyPassBoxController = new_class('PassBuyPassBoxController', {
        Start = function(self)
            self.started = true
        end,
    })

    local function make_button()
        local b = { handlers = {} }
        b.onClick = {
            RemoveAllListeners = function() b.handlers = {} end,
        }
        b.AddOnClick = function(self, fn) self.handlers[#self.handlers + 1] = fn end
        return b
    end

    local CS = {
        RequestGetBonus = RequestGetBonus,
        ConnectionController = ConnectionController,
        PassBuyPassBoxController = PassBuyPassBoxController,
        PassOrderUserData = PassOrderUserData,
        PassOrderController = PassOrderController,
        GameData = GameData,
        CommonTopController = CommonTopController,
        UnityEngine = UnityEngine,
        RequestResult = new_class('RequestResult', {}),
    }

    local env = setmetatable({
        print = emit,
        type = type,
        tostring = tostring,
        tonumber = tonumber,
        pcall = pcall,
        pairs = pairs,
        ipairs = ipairs,
        table = table,
        string = string,
        os = os,
        math = math,
        require = function(name)
            if name == 'xlua.util' then
                return util
            end
            error('unexpected require: ' .. tostring(name))
        end,
        xlua = xlua,
        CS = CS,
        typeof = function(x) return x end,
    }, { __index = _G })

    local chunk, err = load(source, 'passbuypassbox.lua', 't', env)
    assert(chunk, 'load failed: ' .. tostring(err))
    -- Expose locals for direct helper assertions without modifying production file.
    local exposed_src = source .. [[

return {
    read_status = read_status,
    remember_unlock_items = remember_unlock_items,
    response_root = response_root,
    capture_success_response = capture_success_response,
    find_pending = find_pending,
    pending_buys = pending_buys,
}
]]
    local chunk2, err2 = load(exposed_src, 'passbuypassbox_exposed.lua', 't', env)
    assert(chunk2, 'load exposed failed: ' .. tostring(err2))
    local api = chunk2()

    local function make_self()
        local s = new_obj(CS.PassBuyPassBoxController, {
            started = false,
            gameObject = {activeInHierarchy = true},
            currentOrder = active_order,
            normalPassBuy_Btn = make_button(),
            deluxePassBtn_Buy_Btn = make_button(),
            normalPassBuyPrice_Tex = { text = '' },
            deluxePassBtn_BuyPrice_Tex = { text = '' },
            normalPassBuyImgObj = { SetActive = function() end },
            deluxePassBtn_BuyImgObj = { SetActive = function() end },
            GetComponentInParent = function(self)
                if fake_po.buyPassController == self then return fake_po end
            end,
        })
        if not fake_po.buyPassController then fake_po.buyPassController = s end
        return s
    end

    local deliver
    local function start_ui(self, skip_quote, price)
        local wrapper = hotfix_reg[CS.PassBuyPassBoxController]
            and hotfix_reg[CS.PassBuyPassBoxController]['Start']
        assert(wrapper, 'Start hotfix_ex wrapper not registered')
        out.quote = nil
        wrapper(self)
        if out.quote and not skip_quote then
            response_by_text.quote = Json.jobject({status = jscalar(1), gf_bp_quote = jobject({
                battlepass_id = jscalar(active_order.id), price_gem = jscalar(price or 30),
            })})
            deliver(out.quote, 'quote')
        end
        return self
    end

    -- Simulate the engine calling tBaseRequest.SuccessHandler(WWW):
    -- wrapper(Self, www) runs capture then native; then successCallBack(this)
    -- is invoked with the request object.
    deliver = function(rec, text)
        assert(rec and rec.request and rec.cb, 'no pending connection')
        local www = { text = text }
        local reg = hotfix_reg[CS.RequestGetBonus]
        local wrapper = reg and reg['SuccessHandleData']
        assert(wrapper, 'RequestGetBonus.SuccessHandleData hotfix not registered')
        wrapper(rec.request, www)
        rec.cb(rec.request)
    end

    return {
        env = env,
        out = out,
        hotfix_reg = hotfix_reg,
        Json = Json,
        response_by_text = response_by_text,
        decode_calls = decode_calls,
        native_calls = native_calls,
        refresh_calls = refresh_calls,
        get_items = get_items,
        api = api,
        CS = CS,
        make_self = make_self,
        start_ui = start_ui,
        deliver = deliver,
        get_last_created = function() return last_created end,
        emit = emit,
        set_active_order = function(id) active_order.id = id end,
        pass_order = fake_po,
        resource_instances = function(rows)
            UnityEngine.Resources.FindObjectsOfTypeAll = function() return rows end
        end,
        advance = function(seconds)
            clock.realtimeSinceStartup = clock.realtimeSinceStartup + seconds
            hotfix_reg[ConnectionController].Update(new_obj(ConnectionController, {}))
        end,
    }
end

local tests = {}
local function test(name, fn)
    tests[#tests + 1] = { name = name, fn = fn }
end

local function has_line(out, needle)
    for _, line in ipairs(out) do
        if tostring(line):find(needle, 1, true) then
            return true
        end
    end
    return false
end

local function ack(h, bp, gem, purchased, revision)
    local j = h.Json
    return j.jobject({gf_wallet_revision = revision and j.jscalar(revision),
        bonus = j.jobject({}), unlock_items = j.jarray({140089, 140090}),
        battlepass_id = j.jscalar(bp), gf_bp = j.jobject({battlepass_id = j.jscalar(bp),
            gem = j.jscalar(gem or 70), purchased = j.jscalar(purchased or 1)})})
end

local function retry_quote(h, click)
    click()
    local q = h.get_last_created()
    assert(q.request.battlepass_id == -1, 'failure click must only request a quote')
    h.deliver(q, 'quote')
end

local function window_price_and_failure_prompts_never_purchase()
    local h = make_mock_env()
    local a = h.start_ui(h.make_self(), true)
    local q = h.out.quote
    local b = h.start_ui(h.make_self(), true)
    h.response_by_text.quote47 = h.Json.jobject({status = h.Json.jscalar(1), gf_bp_quote = h.Json.jobject({
        battlepass_id = h.Json.jscalar(45), price_gem = h.Json.jscalar(47)})})
    h.deliver(q, 'quote47')
    b.normalPassBuy_Btn.handlers[1]()
    assert(not h.out.connections, 'querying window submitted param=' .. tostring(h.get_last_created().request.param))
    assert(a.normalPassBuyPrice_Tex.text == '钻石 47')
    a.normalPassBuy_Btn.handlers[1]()
    local buy = h.get_last_created()
    assert(buy.request.param == 50)
    buy.failed_cb(buy.request)
    assert(a.normalPassBuyPrice_Tex.text == '购买失败，请重试')
    a.normalPassBuy_Btn.handlers[1]()
    assert(#h.out.connections == 1, 'failure prompt sent a second purchase')
    local stale = h.get_last_created()
    local old_label = a.normalPassBuyPrice_Tex
    a.normalPassBuyPrice_Tex = {text = 'recreated'}
    h.CS.GameData.userInfo = {userId = 43, gem = 200}
    h.start_ui(a, true)
    local fresh = h.out.quote
    h.deliver(stale, 'quote47')
    assert(a.normalPassBuyPrice_Tex.text == '正在获取钻石价格' and old_label.text ~= '钻石 47')
    h.deliver(fresh, 'quote47')
    a.normalPassBuyPrice_Tex = {text = '正在获取钻石价格'}
    a.normalPassBuy_Btn.handlers[1]()
    assert(#h.out.connections == 1 and a.normalPassBuyPrice_Tex.text == '钻石 47')
    a.normalPassBuy_Btn.handlers[1]()
    assert(#h.out.connections == 2 and h.get_last_created().request.param == 50)
end

local function confirmation_rejects_wrong_period_missing_ack_and_bad_wallet_before_native()
    local function check(fields, name)
        local h = make_mock_env()
        h.CS.GameData.userInfo.gem = 100
        local ui = h.start_ui(h.make_self())
        ui.normalPassBuy_Btn.handlers[1]()
        local rec = h.get_last_created()
        h.response_by_text.invalid = h.Json.jobject(fields(h.Json))
        h.deliver(rec, 'invalid'); h.deliver(rec, 'invalid')
        assert(h.CS.PassOrderUserData.Instance:UnlockLevel(45) == 'native_unlock', name .. ' unlocked')
        assert(h.CS.GameData.userInfo.gem == 100 and h.native_calls.n == 0
            and h.refresh_calls.res == 0 and h.refresh_calls.list == 0, name .. ' had side effects')
    end
    check(function(j) return {status = j.jscalar(1), battlepass_id = j.jscalar(46)} end, 'wrong naked success')
    check(function(j) return {bonus = j.jobject({}), unlock_items = j.jarray({140089}),
        battlepass_id = j.jscalar(45)} end, 'missing ack')
    for _, gem in ipairs({-1, 1.5, '49', math.huge}) do
        check(function(j) return {bonus = j.jobject({}), unlock_items = j.jarray({140089}),
            battlepass_id = j.jscalar(45), gf_bp = j.jobject({battlepass_id = j.jscalar(45),
                gem = j.jscalar(gem), purchased = j.jscalar(1)})} end, 'bad balance')
    end
end

test('success_capture_and_callback_reads_real_response', function()
    local h = make_mock_env()
    local success_json = '{"bonus":{},"unlock_items":[140089,140090],"battlepass_id":45}'
    h.response_by_text[success_json] = ack(h, 45)
    h.get_items[140089] = 1
    h.get_items[140090] = 1

    local self = h.make_self()
    h.start_ui(self)
    assert(self.normalPassBuyPrice_Tex.text == '钻石 30',
        'initial price text: ' .. tostring(self.normalPassBuyPrice_Tex.text))
    assert(#self.normalPassBuy_Btn.handlers == 1, 'normal buy button bound')
    assert(#self.deluxePassBtn_Buy_Btn.handlers == 1, 'deluxe buy button bound')

    self.normalPassBuy_Btn.handlers[1]()
    local rec = h.get_last_created()
    assert(rec ~= nil, 'buy() did not enqueue request')
    assert(rec.request.type == 99 and rec.request.battlepass_id == 45,
        'request fields wrong')
    assert(rec.request.jsonData == nil, 'request has no jsonData field')

    -- Regression: direct helper rejects request object (old else root=data).
    assert(h.api.response_root(rec.request) == nil,
        'response_root must reject RequestGetBonus request')
    assert(h.api.read_status(rec.request) == nil,
        'read_status must reject RequestGetBonus request')

    h.deliver(rec, success_json)
    assert(h.native_calls.n == 1 and h.native_calls.n99 == 1,
        'native SuccessHandleData must still run once')
    local capture_at, native_at
    for i, line in ipairs(h.out) do
        if line:find('response captured bp=45', 1, true) then capture_at = i end
        if line:find('DecodeAndMapJson printLog=true text=' .. success_json, 1, true) then native_at = i end
    end
    assert(capture_at and native_at and capture_at < native_at, 'WWW captured before matching native decode')
    assert(has_line(h.out, '[bp_hotfix] response captured bp=45'),
        'capture marker missing')
    assert(has_line(h.out, 'buy callback bp=45 source=captured root=true status=1'),
        'success callback status=1 missing')
    assert(has_line(h.out, '[bp_hotfix] unlock_items bp=45 ids=140089,140090'),
        'unlock_items not remembered')
    assert(not has_line(h.out, 'buy failed status=0')
        and not has_line(h.out, 'buy failed invalid response'),
        'success must not log failure')
    assert(self.normalPassBuyPrice_Tex.text ~= '购买失败，请重试',
        'success must not set failed marker')

    -- bought[bpId] prevents a second request on click.
    local before = #h.out.connections
    self.normalPassBuy_Btn.handlers[1]()
    assert(#h.out.connections == before,
        'bought state should skip duplicate buy request')

    -- direct helper accepts both RequestResult{jsonData=...} and JsonData
    local jd = h.response_by_text[success_json]
    assert(h.api.read_status({ jsonData = jd }) == 1,
        'read_status(RequestResult jsonData) should be 1')
    assert(h.api.read_status(jd) == 1, 'read_status(JsonData) should be 1')
end)

test('quote_must_be_authoritative_and_reconfirmation_does_not_debit_twice', function()
    local q = make_mock_env()
    q.CS.GameData.userInfo.gem = 100
    local ui = q.start_ui(q.make_self(), true)
    assert(ui.normalPassBuyPrice_Tex.text == '正在获取钻石价格')
    local quote = q.out.quote
    assert(quote.request.battlepass_id == -1 and quote.request.param == 45)
    ui.normalPassBuy_Btn.handlers[1]()
    assert(not q.out.connections, 'cannot buy without a trusted quote')
    q.deliver(quote, 'no-quote')
    assert(ui.normalPassBuyPrice_Tex.text == '无法确认钻石价格，点击重试')
    ui.normalPassBuy_Btn.handlers[1]()
    assert(not q.out.connections, 'click only retries quote, not purchase')
    local function quoted(price, status)
        return q.Json.jobject({status = q.Json.jscalar(status), gf_bp_quote = q.Json.jobject({
            battlepass_id = q.Json.jscalar(45), price_gem = q.Json.jscalar(price),
        })})
    end
    q.response_by_text.quote47 = quoted(47, 1)
    q.deliver(q.out.quote, 'quote47')
    assert(ui.normalPassBuyPrice_Tex.text == '钻石 47' and ui.deluxePassBtn_BuyPrice_Tex.text == '钻石 47')
    ui.normalPassBuy_Btn.handlers[1]()
    assert(q.get_last_created().request.param == 50)
    q.response_by_text.stale = quoted(51, 0)
    q.deliver(q.get_last_created(), 'stale')
    assert(q.CS.GameData.userInfo.gem == 100 and ui.normalPassBuyPrice_Tex.text == '钻石 51')
    assert(#q.out.connections == 1, 'revised quote must not auto-confirm')
    ui.deluxePassBtn_Buy_Btn.handlers[1]()
    assert(q.get_last_created().request.param == 54)
    q.response_by_text.paid = ack(q, 45, 49)
    q.deliver(q.get_last_created(), 'paid')
    assert(q.CS.GameData.userInfo.gem == 49 and q.native_calls.n == 1)
    local refresh = q.refresh_calls.res
    q.deliver(q.get_last_created(), 'paid')
    assert(q.native_calls.n == 1 and q.refresh_calls.res == refresh, 'duplicate valid response replayed effects')
end)

test('status0_failure_marks_not_bought_and_allows_retry', function()
    local h = make_mock_env()
    local fail_json = '{"status":0}'
    h.response_by_text[fail_json] = h.Json.jobject({
        status = h.Json.jscalar(0),
    })
    local self = h.make_self()
    h.start_ui(self)
    self.normalPassBuy_Btn.handlers[1]()
    local rec = h.get_last_created()
    h.deliver(rec, fail_json)
    assert(h.native_calls.n == 0, 'custom failure response must not reach native effects')
    assert(has_line(h.out, 'buy callback bp=45 source=captured root=true status=0'),
        'failure callback status=0 missing')
    assert(has_line(h.out, '[bp_hotfix] buy failed status=0 bp=45'),
        'failure reason missing')
    assert(self.normalPassBuyPrice_Tex.text == '购买失败，请重试',
        'failed marker text missing: ' .. tostring(self.normalPassBuyPrice_Tex.text))
    assert(not has_line(h.out, 'unlock_items bp=45'),
        'failure must not remember unlock_items')

    -- not bought: query first; only a subsequent click on the new displayed price buys.
    local before = #h.out.connections
    retry_quote(h, self.normalPassBuy_Btn.handlers[1])
    assert(#h.out.connections == before)
    self.normalPassBuy_Btn.handlers[1]()
    assert(#h.out.connections == before + 1,
        'failed purchase should allow retry request')
    -- helper: RequestResult with status=0 returns 0
    assert(h.api.read_status({ jsonData = h.response_by_text[fail_json] }) == 0,
        'read_status(status0) should be 0')
end)

test('callback_without_capture_never_treats_request_as_response', function()
    local h = make_mock_env()
    local self = h.make_self()
    h.start_ui(self)
    self.normalPassBuy_Btn.handlers[1]()
    local rec = h.get_last_created()
    -- Invoke callback directly with request object (old bug shape): no capture.
    rec.cb(rec.request)
    assert(has_line(h.out, 'buy callback bp=45 source=callback root=false status=nil'),
        'request object must resolve to root=false status=nil')
    assert(has_line(h.out, 'buy failed invalid response bp=45'),
        'uncaptured request callback should be invalid response')
    assert(self.normalPassBuyPrice_Tex.text == '购买失败，请重试',
        'invalid response should set failed marker')
    assert(not has_line(h.out, 'unlock_items bp=45'),
        'invalid response must not remember items')
    -- retry still allowed
    local before = #h.out.connections
    retry_quote(h, self.normalPassBuy_Btn.handlers[1])
    assert(#h.out.connections == before)
    self.normalPassBuy_Btn.handlers[1]()
    assert(#h.out.connections == before + 1, 'retry allowed after invalid response and reconfirmation')
end)

test('non99_success_does_not_steal_pending_capture', function()
    local h = make_mock_env()
    local success_json = '{"bonus":{},"unlock_items":[140089],"battlepass_id":45}'
    local other_json = '{"bonus":{"1":["1:110001"]}}'
    h.response_by_text[success_json] = ack(h, 45)
    h.response_by_text[other_json] = h.Json.jobject({
        bonus = h.Json.jobject({ ['1'] = h.Json.jarray({}) }),
    })
    local self = h.make_self()
    h.start_ui(self)
    self.normalPassBuy_Btn.handlers[1]()
    local rec = h.get_last_created()

    -- Other (official type=1) RequestGetBonus response goes through wrapper first.
    local other_req = h.CS.RequestGetBonus(45, 1, 1, nil)
    local wrapper = h.hotfix_reg[h.CS.RequestGetBonus]['SuccessHandleData']
    local ret = table.pack(wrapper(other_req, { text = other_json }))
    assert(ret.n == 3 and ret[1] == h.response_by_text[other_json] and ret[2] == nil and ret[3] == 1,
        'ordinary request must preserve its original return tuple')
    local sentinel = {}
    other_req.nativeError = sentinel
    local ok, err = pcall(wrapper, other_req, { text = other_json })
    assert(not ok and err == sentinel, 'ordinary request must preserve its original exception')
    assert(h.hotfix_reg[h.CS.RequestGetBonus].SuccessHandleData == wrapper,
        'ordinary exception must not uninstall the pending-purchase hook')
    local foreign = h.CS.RequestGetBonus(45, 99, 1, nil)
    local untouched = table.pack(wrapper(foreign, {text = other_json}))
    assert(untouched.n == 3 and untouched[1] == ret[1] and untouched[3] == 99,
        'unmatched type 99 must also preserve native behavior')
    assert(has_line(h.out, 'DecodeAndMapJson printLog=true text=' .. other_json),
        'native must process non-99 response')
    assert(not has_line(h.out, '[bp_hotfix] response captured bp=45 len=' .. #other_json),
        'non-99 response must not be captured for pending buy')
    assert(h.api.pending_buys[1] and h.api.pending_buys[1].text == nil,
        'pending buy must not receive non-99 text')

    -- Now real buy response arrives and is captured.
    h.deliver(rec, success_json)
    assert(has_line(h.out, '[bp_hotfix] response captured bp=45 len=' .. #success_json),
        'buy success response should be captured')
    assert(has_line(h.out, 'buy callback bp=45 source=captured root=true status=1'),
        'buy success after non-99 response')
end)

test('direct_helpers_and_remember_unlock_items', function()
    local h = make_mock_env()
    local jd = h.Json.jobject({
        bonus = h.Json.jobject({}),
        unlock_items = h.Json.jarray({ 140089, 140090 }),
        battlepass_id = h.Json.jscalar(45),
    })
    assert(h.api.read_status(jd) == 1, 'JsonData direct status')
    assert(h.api.read_status({ jsonData = jd }) == 1, 'wrapper jsonData status')
    assert(h.api.read_status({}) == nil, 'plain table invalid')
    assert(h.api.read_status(nil) == nil, 'nil invalid')
    assert(h.api.response_root({}) == nil, 'empty table no response')
    local req = h.CS.RequestGetBonus(45, 99, 0, nil)
    assert(h.api.remember_unlock_items(45, req) == nil,
        'request object must not yield unlock_items')
    local res = h.api.remember_unlock_items(45, { jsonData = jd })
    assert(res and res[140089] and res[140090],
        'remember_unlock_items should return id map')
end)

test('request_identity_and_same_period_single_flight_in_both_orders', function()
    for _, reversed in ipairs({false, true}) do
        local h = make_mock_env()
        local a_ui = h.start_ui(h.make_self())
        a_ui.normalPassBuy_Btn.handlers[1]()
        local a = h.get_last_created()
        a_ui.deluxePassBtn_Buy_Btn.handlers[1]()
        assert(#h.out.connections == 1, 'duplicate in-flight purchase must be blocked')
        local foreign = h.CS.RequestGetBonus(45, 99, 0, nil)
        assert(h.api.find_pending(foreign) == nil, 'same period and type are not an identity')
        h.set_active_order(46)
        local b_ui = h.start_ui(h.make_self())
        b_ui.normalPassBuy_Btn.handlers[1]()
        local b = h.get_last_created()
        h.response_by_text.B = ack(h, 46)
        h.response_by_text.A = h.Json.jobject({status = h.Json.jscalar(0)})
        if reversed then h.deliver(b, 'B'); h.deliver(a, 'A')
        else h.deliver(a, 'A'); h.deliver(b, 'B') end
        assert(has_line(h.out, 'buy callback bp=45 source=captured root=true status=0'))
        assert(has_line(h.out, 'buy callback bp=46 source=captured root=true status=1'))
        assert(#h.api.pending_buys == 0)
    end
end)

test('transport_failure_and_timeout_allow_retry_without_late_capture', function()
    for _, deliver_old_first in ipairs({false, true}) do
        local h = make_mock_env()
        local ui = h.start_ui(h.make_self())
        local click = ui.normalPassBuy_Btn.handlers[1]
        click()
        local transport = h.get_last_created()
        transport.failed_cb(transport.request)
        assert(has_line(h.out, 'transport failed bp=45') and #h.api.pending_buys == 0)
        assert(ui.normalPassBuyPrice_Tex.text == '购买失败，请重试')
        retry_quote(h, click)
        click()
        local old = h.get_last_created()
        h.advance(31)
        assert(has_line(h.out, 'timed out bp=45') and #h.api.pending_buys == 0)
        retry_quote(h, click)
        click()
        local retry = h.get_last_created()
        assert(retry ~= old and #h.api.pending_buys == 1)
        h.response_by_text.old = h.Json.jobject({status = h.Json.jscalar(0)})
        h.response_by_text.retry = ack(h, 45)
        if deliver_old_first then h.deliver(old, 'old'); h.deliver(retry, 'retry')
        else h.deliver(retry, 'retry'); h.deliver(old, 'old') end
        assert(not has_line(h.out, 'buy failed status=0'), 'late callback must not finish retry')
        assert(has_line(h.out, 'buy callback bp=45 source=captured root=true status=1'))
        assert(#h.api.pending_buys == 0)
    end
end)

test('inactive_or_missing_pass_controller_refreshes_on_reactivation', function()
    for _, visible_to_resources in ipairs({false, true}) do
        local h = make_mock_env()
        local ui = h.start_ui(h.make_self())
        h.pass_order.gameObject.activeInHierarchy = false
        if not visible_to_resources then h.resource_instances({}) end
        h.response_by_text.ok = ack(h, 45)
        ui.normalPassBuy_Btn.handlers[1]()
        h.deliver(h.get_last_created(), 'ok')
        assert(h.refresh_calls.init == 0, 'inactive instance or prefab must not receive UI calls')
        h.pass_order.gameObject.activeInHierarchy = true
        h.pass_order:Update()
        assert(h.refresh_calls.init == 1 and h.refresh_calls.getall == 1 and h.refresh_calls.list == 1)
        h.pass_order:Update()
        assert(h.refresh_calls.list == 1, 'pending refresh must be consumed once')
    end
end)

test('unlock_uses_requested_period_and_current_account', function()
    local h = make_mock_env()
    local instance = h.CS.PassOrderUserData.Instance
    local unlock = function(bp) return h.hotfix_reg[h.CS.PassOrderUserData].UnlockLevel(instance, bp) end
    instance.dynamicDataMap.get_Item = function(_, bp)
        return bp == 45 and {extraBonus = 1} or nil
    end
    assert(unlock(45) == 'advanced')
    assert(unlock(46) == 'native_unlock', 'active season must not unlock another')
    h.set_active_order(46)
    assert(unlock(45) == 'advanced', 'read the row supplied in bpId')
    instance.dynamicDataMap.get_Item = function() return nil end
    local ui = h.start_ui(h.make_self())
    h.response_by_text.ok = ack(h, 46)
    ui.normalPassBuy_Btn.handlers[1]()
    h.deliver(h.get_last_created(), 'ok')
    assert(unlock(46) == 'advanced')
    h.CS.GameData.userInfo = {userId = 43}
    assert(unlock(46) == 'native_unlock', 'do not share bought state across accounts')
end)

test('deferred_refresh_retries_without_crossing_period_or_account', function()
    for _, change in ipairs({'none', 'period', 'account'}) do
        local h = make_mock_env()
        local ui = h.start_ui(h.make_self())
        h.pass_order.gameObject.activeInHierarchy = false
        h.response_by_text.ok = ack(h, 45)
        ui.normalPassBuy_Btn.handlers[1]()
        h.deliver(h.get_last_created(), 'ok')
        h.pass_order.gameObject.activeInHierarchy = true
        local tries = 0
        h.pass_order.RefreshListUI = function()
            tries = tries + 1
            if tries == 1 then error('temporary refresh failure') end
        end
        h.pass_order:Update()
        h.pass_order:Update()
        assert(tries == 1, 'retry must be throttled')
        if change == 'period' then h.set_active_order(46) end
        if change == 'account' then h.CS.GameData.userInfo = {userId = 42} end
        h.advance(1)
        if change == 'period' then h.set_active_order(45) end -- switch back before the page UPDATE
        h.pass_order:Update()
        assert(tries == (change == 'none' and 2 or 1))
        if change == 'period' then h.set_active_order(45) end
        h.advance(2)
        h.pass_order:Update()
        assert(tries == (change == 'none' and 2 or 1), 'task must not reappear after success or scope change')
    end
end)

local function committed_purchase_reconciles_after_period_switch()
    for _, mode in ipairs({'committed', 'new-session', 'wrong-ack'}) do
        local same_session = mode ~= 'new-session'
        local committed = mode == 'committed'
        local h = make_mock_env()
        h.CS.GameData.userInfo.gem = 100
        local box = h.start_ui(h.make_self())
        local row45, row46 = {extraBonus = 0}, {extraBonus = 0}
        local instance = h.CS.PassOrderUserData.Instance
        instance.dynamicDataMap.get_Item = function(_, bp) return ({[45] = row45, [46] = row46})[bp] end
        box.normalPassBuy_Btn.handlers[1]()
        local purchase = h.get_last_created()
        h.response_by_text.ack45 = ack(h, mode == 'wrong-ack' and 46 or 45)
        h.set_active_order(46)
        h.pass_order.currentOrder = {id = 46}
        local box_calls = 0
        box.InitData = function() box_calls = box_calls + 1 end
        h.start_ui(box) -- the same UI object has been reused for period 46
        if not same_session then h.CS.GameData.userInfo = {userId = 42, gem = 200} end
        h.deliver(purchase, 'ack45')
        local want = committed and 70 or (same_session and 100 or 200)
        assert(h.CS.GameData.userInfo.gem == want, 'wallet after switch: ' .. tostring(h.CS.GameData.userInfo.gem))
        assert(h.native_calls.n99 == (committed and 1 or 0) and h.refresh_calls.res == (committed and 1 or 0))
        assert(instance:UnlockLevel(45) == (committed and 'advanced' or 'native_unlock'))
        assert(row45.extraBonus == (committed and 1 or 0) and row46.extraBonus == 0)
        assert(instance:UnlockLevel(46) == 'native_unlock' and box.normalPassBuyPrice_Tex.text == '钻石 30')
        assert(box_calls == 0 and h.refresh_calls.init == 0 and h.refresh_calls.list == 0)
        h.CS.GameData.userInfo.gem = 155
        h.set_active_order(45)
        h.pass_order.currentOrder = {id = 45}
        h.pass_order:Update()
        h.deliver(purchase, 'ack45')
        assert(h.CS.GameData.userInfo.gem == 155 and h.refresh_calls.list == 0
            and h.native_calls.n99 == (committed and 1 or 0), 'old reply or page refresh replayed')
        if committed then
            h.start_ui(box)
            assert(box.normalPassBuyPrice_Tex.text ~= '购买失败，请重试')
        end
    end
end

local function deferred_refresh_ignores_wrong_page_activated_first()
    local h = make_mock_env()
    local ui = h.start_ui(h.make_self())
    local good = h.pass_order
    good.buyPassController = ui
    local wrong = h.start_ui(h.make_self())
    local unrelated = setmetatable({currentOrder = {id = 45}, buyPassController = wrong,
        gameObject = {activeInHierarchy = true}}, getmetatable(good))
    local stale = setmetatable({currentOrder = {id = 44}, buyPassController = ui,
        gameObject = {activeInHierarchy = true}}, getmetatable(good))
    good.gameObject.activeInHierarchy = false
    h.resource_instances({good})
    h.response_by_text.ok = ack(h, 45)
    ui.normalPassBuy_Btn.handlers[1]()
    h.deliver(h.get_last_created(), 'ok')
    good.gameObject.activeInHierarchy = true
    stale:Update()
    unrelated:Update()
    local wrong_init = h.refresh_calls.init
    good:Update()
    assert(wrong_init == 0 and h.refresh_calls.init == 1,
        'wrong page InitData=' .. wrong_init .. ', correct page InitData=' .. (h.refresh_calls.init - wrong_init))
    good:Update()
    assert(h.refresh_calls.list == 1, 'completed refresh was repeated')
end

local function destroyed_purchase_box_does_not_abort_late_failure()
    for _, mode in ipairs({'gameObject', 'currentOrder', 'getter', 'response', 'reprice'}) do
        local h = make_mock_env()
        local ui = h.start_ui(h.make_self())
        ui.normalPassBuy_Btn.handlers[1]()
        local rec = h.get_last_created()
        local response = mode == 'response' or mode == 'reprice'
        local key = response and 'gameObject' or mode
        if mode == 'getter' then
            setmetatable(ui.gameObject, {__index = function() error('destroyed active getter') end})
            ui.gameObject.activeInHierarchy = nil
        else
            local native = getmetatable(ui).__index
            ui[key] = nil
            setmetatable(ui, {__index = function(self, field)
                if field == key then error('destroyed ' .. field) end
                return native(self, field)
            end})
        end
        local callback = function()
            if response then
                local j = h.Json
                h.response_by_text.failed = j.jobject({status = j.jscalar(0),
                    gf_bp_quote = mode == 'reprice' and j.jobject({battlepass_id = j.jscalar(45),
                        price_gem = j.jscalar(50)}) or nil})
                h.deliver(rec, 'failed')
            else
                rec.failed_cb(rec.request)
            end
        end
        local ok, err = pcall(callback)
        assert(ok, mode .. ': connection callback aborted: ' .. tostring(err))
        h.advance(31)
        local fresh = h.start_ui(h.make_self())
        assert(fresh.normalPassBuyPrice_Tex.text == '购买失败，请重试', 'late failure record lost')
        fresh.normalPassBuy_Btn.handlers[1]()
        assert(#h.out.connections == 1 and h.out.quote, 'failed box initiated a second purchase')
    end
end

local function purchase_order_and_native_failure()
    for _, mode in ipairs({'reverse', 'native', 'credit', 'server_first', 'server_last'}) do
        local h = make_mock_env()
        h.CS.GameData.userInfo.gem = 100
        local reversed = mode == 'server_first' or mode == 'server_last'
        local function order(period, gem, revision)
            h.set_active_order(period)
            local box = h.start_ui(h.make_self())
            box.normalPassBuy_Btn.handlers[1]()
            local rec = h.get_last_created()
            h.response_by_text[tostring(period)] = ack(h, period, gem, 1, revision)
            return rec, box
        end
        -- 先发出的 45 期请求后成交，两个响应到达顺序都要以成交顺序为准。
        local a, box = order(45, reversed and 40 or 70, reversed and 12 or nil)
        if mode == 'native' then
            a.request.nativeError = 'native UI unavailable'
            h.deliver(a, '45')
            assert(box.normalPassBuyPrice_Tex.text ~= '购买失败，请重试')
            assert(h.CS.GameData.userInfo.gem == 70 and h.native_calls.n99 == 1)
        else
            local b = order(46, reversed and 70 or mode == 'credit' and 110 or 40, reversed and 11 or nil)
            if mode == 'reverse' or mode == 'server_last' then h.deliver(b, '46'); h.deliver(a, '45')
            else h.deliver(a, '45'); h.deliver(b, '46') end
            assert(h.CS.GameData.userInfo.gem == (mode == 'credit' and 110 or 40), '跨期钱包回滚')
            assert(h.CS.PassOrderUserData.Instance:UnlockLevel(46) == 'advanced')
        end
        assert(h.CS.PassOrderUserData.Instance:UnlockLevel(45) == 'advanced')
        assert(#h.api.pending_buys == 0)
    end
end
purchase_order_and_native_failure()
window_price_and_failure_prompts_never_purchase()
confirmation_rejects_wrong_period_missing_ack_and_bad_wallet_before_native()
io.stdout:write('PASSBUY_CONFIRMATION_OK window, failure, account, late, malformed, duplicate\n')
deferred_refresh_ignores_wrong_page_activated_first()
destroyed_purchase_box_does_not_abort_late_failure()
io.stdout:write('PASSBUY_R28_OK reverse activation and destroyed-window callbacks\n')
committed_purchase_reconciles_after_period_switch()
io.stdout:write('PASSBUY_R29_OK period switch before acknowledgement and session isolation\n')
local passed = 0
for _, t in ipairs(tests) do
    local ok, err = xpcall(t.fn, debug.traceback)
    if not ok then
        io.stderr:write('FAIL ' .. t.name .. ': ' .. tostring(err) .. '\n')
        error('FAIL ' .. t.name .. ': ' .. tostring(err), 0)
    end
    passed = passed + 1
    io.stdout:write('ok ' .. t.name .. '\n')
end
local summary = string.format('LUA_TEST_OK %d cases', passed)
io.stdout:write(summary .. '\n')
return summary
