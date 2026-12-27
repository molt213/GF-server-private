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
        return { Int = n, __is_scalar = true }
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
        local o = {}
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
            currentOrder = active_order,
            normalPassBuy_Btn = make_button(),
            deluxePassBtn_Buy_Btn = make_button(),
            normalPassBuyPrice_Tex = { text = '' },
            deluxePassBtn_BuyPrice_Tex = { text = '' },
            normalPassBuyImgObj = { SetActive = function() end },
            deluxePassBtn_BuyImgObj = { SetActive = function() end },
        })
        return s
    end

    local function start_ui(self)
        local wrapper = hotfix_reg[CS.PassBuyPassBoxController]
            and hotfix_reg[CS.PassBuyPassBoxController]['Start']
        assert(wrapper, 'Start hotfix_ex wrapper not registered')
        wrapper(self)
        return self
    end

    -- Simulate the engine calling tBaseRequest.SuccessHandler(WWW):
    -- wrapper(Self, www) runs capture then native; then successCallBack(this)
    -- is invoked with the request object.
    local function deliver(rec, text)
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

test('success_capture_and_callback_reads_real_response', function()
    local h = make_mock_env()
    local success_json = '{"bonus":{},"unlock_items":[140089,140090],"battlepass_id":45}'
    h.response_by_text[success_json] = h.Json.jobject({
        bonus = h.Json.jobject({}),
        unlock_items = h.Json.jarray({ 140089, 140090 }),
        battlepass_id = h.Json.jscalar(45),
    })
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
    assert(h.native_calls.n == 1, 'native runs for failure response too')
    assert(has_line(h.out, 'buy callback bp=45 source=captured root=true status=0'),
        'failure callback status=0 missing')
    assert(has_line(h.out, '[bp_hotfix] buy failed status=0 bp=45'),
        'failure reason missing')
    assert(self.normalPassBuyPrice_Tex.text == '购买失败，请重试',
        'failed marker text missing: ' .. tostring(self.normalPassBuyPrice_Tex.text))
    assert(not has_line(h.out, 'unlock_items bp=45'),
        'failure must not remember unlock_items')

    -- not bought: clicking again sends a new request
    local before = #h.out.connections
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
    self.normalPassBuy_Btn.handlers[1]()
    assert(#h.out.connections == before + 1, 'retry allowed after invalid response')
end)

test('non99_success_does_not_steal_pending_capture', function()
    local h = make_mock_env()
    local success_json = '{"bonus":{},"unlock_items":[140089],"battlepass_id":45}'
    local other_json = '{"bonus":{"1":["1:110001"]}}'
    h.response_by_text[success_json] = h.Json.jobject({
        bonus = h.Json.jobject({}),
        unlock_items = h.Json.jarray({ 140089 }),
        battlepass_id = h.Json.jscalar(45),
    })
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
    wrapper(other_req, { text = other_json })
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
        h.response_by_text.B = h.Json.jobject({bonus = h.Json.jobject({}),
            battlepass_id = h.Json.jscalar(46), unlock_items = h.Json.jarray({140091})})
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
        click()
        local old = h.get_last_created()
        h.advance(31)
        assert(has_line(h.out, 'timed out bp=45') and #h.api.pending_buys == 0)
        click()
        local retry = h.get_last_created()
        assert(retry ~= old and #h.api.pending_buys == 1)
        h.response_by_text.old = h.Json.jobject({status = h.Json.jscalar(0)})
        h.response_by_text.retry = h.Json.jobject({bonus = h.Json.jobject({}),
            battlepass_id = h.Json.jscalar(45), unlock_items = h.Json.jarray({140089})})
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
        h.response_by_text.ok = h.Json.jobject({bonus = h.Json.jobject({}),
            battlepass_id = h.Json.jscalar(45), unlock_items = h.Json.jarray({140089})})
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
    h.response_by_text.ok = h.Json.jobject({status = h.Json.jscalar(1)})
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
        h.response_by_text.ok = h.Json.jobject({status = h.Json.jscalar(1)})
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
        h.pass_order:Update()
        assert(tries == (change == 'none' and 2 or 1))
        if change == 'period' then h.set_active_order(45) end
        h.advance(2)
        h.pass_order:Update()
        assert(tries == (change == 'none' and 2 or 1), 'task must not reappear after success or scope change')
    end
end)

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
