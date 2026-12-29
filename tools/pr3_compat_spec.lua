-- Synthetic Unity/xLua calls. Native implementations are captured, and recursive
-- calls from within a hotfix go to that original, as in util.hotfix_ex.
local function bridge()
    CS, xlua = {}, {private_accessible = function(class) assert(type(class) == 'table') end}
    local hooks, util = {}, {}
    function util.hotfix_ex(class, method, hook)
        assert(type(class[method]) == 'function', 'bad fixture method: ' .. method)
        local slot = '__Hotfix0_' .. method
        assert(not class[slot], 'occupied method: ' .. method)
        local id = tostring(class) .. method
        hooks[id] = hook
        local native = class[method]
        class[slot] = hook
        class[method] = function(...)
            if hooks[id] == nil then return native(...) end
            hooks[id] = nil
            local result = table.pack(pcall(hook, ...))
            hooks[id] = hook
            if not result[1] then error(result[2], 0) end
            return table.unpack(result, 2, result.n)
        end
    end
    require = function(name)
        assert(name == 'xlua.util')
        return util
    end
    CS.Utility = {loadedLevelName = 'Home'}
    CS.ConnectionController = {currentRequest = {sceneName = 'Battle', timeOut = true}, existsRequest = true}
    function CS.ConnectionController.EnqueueAndRequest(request)
        CS.ConnectionController.last = request
        return 'native', nil, 'tail'
    end
    CS.CommonSceneManagerController = {instance = {needResetBuildScene = true}}
    function CS.ConnectionController.ReLogin()
        assert(not CS.CommonSceneManagerController.instance.needResetBuildScene)
        return 'native relogin'
    end
end

local function list(...)
    local rows = {Count = select('#', ...)}
    for i = 1, rows.Count do rows[i - 1] = select(i, ...) end
    return rows
end

local function json(values)
    return {
        Contains = function(_, key) return values[key] ~= nil end,
        GetValue = function(_, key) return assert(values[key], 'missing fixture field ' .. key) end,
    }
end

local function baseline()
    bridge()
    return function()
        local c = CS.ConnectionController
        local req = {functionName = 'Index/getTime'}
        assert(select('#', c.EnqueueAndRequest(req)) == 0, 'changed baseline enqueue return contract')
        assert(not c.existsRequest and c.last == req, 'base enqueue lost timeout cleanup')
        c.existsRequest, c.currentRequest.sceneName = true, 'Home'
        c.EnqueueAndRequest(req)
        assert(c.existsRequest and c.last == req, 'same-scene request was unblocked')
        assert(select('#', c.ReLogin()) == 0, 'changed baseline relogin return contract')
        assert(not CS.CommonSceneManagerController.instance.needResetBuildScene, 'base relogin lost scene cleanup')
    end
end

local function surround()
    bridge()
    local paints, nativeCalls = {}, 0
    local enemy = {spotAction = {belong = 1}}
    local friend = {spotAction = {belong = 1}}
    function enemy:UpdateColor(belong, animate)
        assert(belong == 2 and animate == false)
        paints[#paints + 1] = belong
    end
    function friend:UpdateColor() error('friendly spot repainted') end
    CS.Belong = {enemy = 2}
    CS.DeploymentBackgroundController = {Instance = {listSpot = {
        GetDataById = function(_, id) return ({[71] = enemy, [72] = friend})[id] end,
    }}}
    CS.DeploymentSpotController = {}
    CS.DeploymentController = {}
    function CS.DeploymentController:RequestStartTurnHandle()
        nativeCalls = nativeCalls + 1
        enemy.spotAction.belong = CS.Belong.enemy
        return 'native', nil, 'tail'
    end
    return function()
        local c = CS.DeploymentController
        local rows = list({Int = 71}, {Int = 72}, {Int = 73})
        c:RequestStartTurnHandle(json{gf_enemy_surround = rows, night_spots = list()})
        c:RequestStartTurnHandle(json{})
        assert(#paints == 0, 'night or vanilla response repainted')
        enemy.spotAction.belong = 1
        local a, b, c1 = c:RequestStartTurnHandle(json{gf_enemy_surround = rows})
        assert(nativeCalls == 3 and a == 'native' and b == nil and c1 == 'tail', 'native return changed')
        assert(#paints == 1, 'daytime enemy surround not repainted after native')
    end
end

local function gift()
    bridge()
    local gun, refreshed, received = {experience = 3, level = 1, favor = 0, life = 1}, 0, 0
    CS.GameData = {listGun = {GetDataById = function(_, id) if id == 27 then return gun end end}}
    CS.GunStateController = {}
    typeof = function(class) return class end
    local screen = {RefreshUIAfterGift = function() refreshed = refreshed + 1 end}
    CS.UnityEngine = {Object = {FindObjectsOfType = function(class)
        assert(class == CS.GunStateController)
        return {Length = 1, [0] = screen}
    end}}
    CS.RequestGiveGiftToGun = {SuccessJsonHandleData = function()
        received = received + 1
        gun.experience = gun.experience + 50
        return 'native_gift', nil, true
    end}
    return function()
        local after = json{gun_with_user_id = {Int = 27}, gun_exp = {Int = 15},
                           gun_level = {Int = 3}, favor = {Int = 4}, life = {Int = 5}}
        local a, b, c = CS.RequestGiveGiftToGun:SuccessJsonHandleData(json{gf_gift_after = after})
        assert(a == 'native_gift' and b == nil and c and received == 1, 'native gift result changed')
        assert(gun.experience == 15 and gun.level == 3 and gun.favor == 4 and gun.life == 5,
               'gift values must use server absolutes after native')
        assert(refreshed == 1, 'gift screen not refreshed')
        CS.RequestGiveGiftToGun:SuccessJsonHandleData(json{})
        assert(gun.experience == 65 and refreshed == 1 and received == 2, 'generic gift flow changed')
        local partial = json{gun_with_user_id = {Int = 27}, gun_exp = {Int = 2}}
        CS.RequestGiveGiftToGun:SuccessJsonHandleData(json{gf_gift_after = partial})
        assert(gun.experience == 115 and refreshed == 1, 'malformed absolute row was partly applied')
    end
end

local function inventory(homeOnly)
    bridge()
    local guns, teams, native = {[4] = {id = 4, teamId = 7}}, 0, 0
    local gunList = {
        GetDataById = function(_, id) return guns[id] end,
        ContainsKey = function(_, id) return guns[id] ~= nil end,
        Add = function(_, gun) assert(not guns[gun.id]); guns[gun.id] = gun end,
    }
    CS.GameData = {listGun = gunList, UpdateTeamList = function() teams = teams + 1 end}
    CS.GF = {Battle = {Gun = function(id, gid, damaged)
        assert(damaged == false)
        return {id = id, gid = gid}
    end}}
    local function receive()
        native = native + 1
        return false, nil, 'native'
    end
    CS.MallGood = {RequestBuyGoodHandle = receive}
    CS.RequestHomeData = {SuccessJsonHandleData = receive}
    local function row(id, gid)
        return json{id = {String = id}, gun_id = {String = gid}}
    end
    return function()
        if homeOnly then
            CS.RequestHomeData:SuccessJsonHandleData(json{index_getmaillist = list()})
            assert(teams == 0 and guns[12] == nil, 'stock home response changed roster')
            local a, b, c = CS.RequestHomeData:SuccessJsonHandleData(json{gf_guide_roster = list(row('4', '1'), row('12', '3'))})
            assert(a == false and b == nil and c == 'native' and native == 2, 'home native callback changed')
            assert(teams == 1 and guns[12] and guns[4].teamId == 7, 'home tutorial roster not synced')
            CS.RequestHomeData:SuccessJsonHandleData(json{gf_guide_roster = list(row('12', '3'))})
            assert(teams == 1 and native == 3, 'roster retry updated teams despite no new guns')
        else
            local data = list(row('4', '1'), row('5', '2'), row('-1', '2'), json{}, row('8', '11'))
            CS.MallGood:RequestBuyGoodHandle(json{status = {Int = 0}, gf_gun_add_list = data})
            assert(guns[5] == nil and teams == 0, 'failed sale injected guns')
            local a, b, c = CS.MallGood:RequestBuyGoodHandle(json{status = {Int = 1}, gf_gun_add_list = data})
            assert(a == false and b == nil and c == 'native' and native == 2, 'mall native callback changed')
            assert(guns[4].teamId == 7 and guns[5] and guns[5].gid == 2 and guns[8] and not guns[-1] and teams == 1,
                   'successful mall response did not add only new valid guns')
            CS.MallGood:RequestBuyGoodHandle(json{status = {Int = 1}, gf_gun_add_list = data})
            assert(teams == 1, 'mall retry updated teams despite no new guns')
        end
    end
end

local function mail()
    bridge()
    CS.Request = {}
    local existing = {id = 4, teamId = 7}
    local guns, teams, created = {[4] = existing}, 0, 0
    CS.GameData = {
        listGun = {
            GetDataById = function(_, id) return guns[id] end,
            ContainsKey = function(_, id) return guns[id] ~= nil end,
            Add = function(_, gun) assert(not guns[gun.id]); guns[gun.id] = gun end,
        },
        UpdateTeamList = function() teams = teams + 1 end,
    }
    CS.GF = {Battle = {Gun = function(id, gid, damaged)
        created = created + 1
        assert(damaged == false)
        return {id = id, gid = gid}
    end}}
    local function row(id)
        return json{id = {String = tostring(id)}, gun_id = {String = '7'}}
    end
    return function()
        local c = CS.ConnectionController
        for n, route in ipairs({'Index/getResourceInMail', 'Index/getMailResource'}) do
            local id, calls = 10 + n, 0
            local response = {text = json{gun_with_user_add_list = list(row(4), row(id), row(id))}}
            local req = {functionName = route, GetJson = function(_, text) return text end}
            req.complateHandler = function(www)
                calls = calls + 1
                assert(www == response, 'mail response replaced')
                assert(guns[id] and guns[id].gid == 7 and teams == n, 'mail not visible before native completion')
                return false, nil, 'native-mail', nil
            end
            assert(select('#', c.EnqueueAndRequest(req)) == 0 and c.last == req and not c.existsRequest,
                   'mail enqueue lost baseline behavior')
            local result = table.pack(c.last.complateHandler(response))
            assert(result.n == 4 and result[1] == false and result[2] == nil and result[3] == 'native-mail'
                   and result[4] == nil and calls == 1, 'mail callback or result changed')
            c.last.complateHandler(response)
            response.text = json{}
            c.last.complateHandler(response)
            assert(teams == n and created == n and calls == 3 and guns[4] == existing and existing.teamId == 7,
                   'mail retry added an instance, changed a team or suppressed completion')
        end

        local parses, calls = 0, 0
        local req = {functionName = 'Index/quickGetResourceInMails', GetJson = function(_, text)
            parses = parses + 1
            if not text then error('invalid response') end
            return text
        end}
        local untouched = function() calls = calls + 1 end
        req.complateHandler = untouched
        c.EnqueueAndRequest(req)
        assert(req.complateHandler == untouched, 'bulk claim callback wrapped')
        req.functionName, req.complateHandler = 'Index/getMailResource', nil
        c.EnqueueAndRequest(req)
        assert(req.complateHandler == nil, 'callback fabricated')
        req.complateHandler = untouched
        c.EnqueueAndRequest(req)
        c.EnqueueAndRequest(req)
        req.complateHandler({})
        assert(calls == 1 and parses == 1, 'retry stacked wrappers or decode failure blocked native mail')
        req.functionName = 'Index/quickGetResourceInMails'
        c.EnqueueAndRequest(req)
        req.complateHandler({text = json{gun_with_user_add_list = list(row(16))}})
        assert(calls == 2 and parses == 1 and not guns[16], 'reused request applied bulk response as single mail')
        req.functionName = 'Index/getMailResource'
        req.complateHandler = function() error('native mail error', 0) end
        c.EnqueueAndRequest(req)
        local ok, why = pcall(req.complateHandler, {text = json{gun_with_user_add = row(15)}})
        assert(not ok and why == 'native mail error' and parses == 2 and not guns[15] and teams == 2,
               'native mail error hidden, replacement callback missed or non-list reward applied')
    end
end

local function tickets()
    bridge()
    local balances, native, writes = {[8] = 9, [9] = 9}, 0, 0
    CS.GameData = {listGashaInfo = list({id = 8}, {id = 9}, {id = 0}), userInfo = {
        GetGashaPoolExchangeCoinByPoolId = function(_, id) return balances[id] end,
        SetGashaPoolExchangeCoinByPoolId = function(_, id, total)
            assert(id == 8 or id == 9)
            writes = writes + 1
            balances[id] = total
        end,
    }}
    CS.GashaponController = {UpdateCurrentGashaPoolExchangCoin = function(_, total)
        native = native + 1
        balances[8] = total
        return 'native', nil, 42
    end}
    return function()
        local c = CS.GashaponController
        local a, b, n = c:UpdateCurrentGashaPoolExchangCoin(0)
        assert(native == 1 and a == 'native' and b == nil and n == 42, 'procurement native result changed')
        assert(balances[8] == 0 and balances[9] == 0, 'switching pools still shows the stale ticket balance')
        c:UpdateCurrentGashaPoolExchangCoin(0)
        c:UpdateCurrentGashaPoolExchangCoin(-1)
        assert(native == 3 and writes == 1 and balances[9] == 0, 'redundant or invalid ticket mirror')
    end
end

local function timed()
    bridge()
    local mission, native = {}, 0
    local function actions()
        local rows = list()
        rows.Add = function(self, row) self[self.Count] = row; self.Count = self.Count + 1 end
        return rows
    end
    local current = actions()
    CS.GameData = {listAutoMissionAction = current, listMission = {GetDataById = function(_, id)
        if id == 9 then return mission end
    end}}
    CS.AutoMissionAction = function(row)
        return {restTime = row:GetValue('seconds').Int, listTeamId = row:GetValue('teams'), info = {missionId = 9}}
    end
    CS.RequestStartAutoMission = {SuccessJsonHandleData = function()
        native = native + 1
        return 'native-timed'
    end}
    local function response(seconds, teams)
        return json{auto_mission_act_info = list(json{auto_mission_id = {String = '9'}, seconds = {Int = seconds}, teams = teams})}
    end
    return function()
        local req = {isQuick = 1, autoMissionInfo = {missionId = 9}, listTeamIds = list(1, 2),
                     SuccessJsonHandleData = CS.RequestStartAutoMission.SuccessJsonHandleData}
        assert(req:SuccessJsonHandleData(response(50, list(1, 2))) == 'native-timed', 'quick path intercepted')
        req.isQuick = 0
        assert(req:SuccessJsonHandleData(response(50, list(2, 1))) == 'native-timed', 'wrong teams intercepted')
        assert(req:SuccessJsonHandleData(response(0, list(1, 2))) == 'native-timed', 'expired task intercepted')
        assert(native == 3 and current.Count == 0, 'invalid timer changed local state')
        req:SuccessJsonHandleData(response(50, list(1, 2)))
        assert(native == 3 and req.mission == mission and current.Count == 1 and current[0].restTime == 50,
               'normal start still takes settlement path instead of installing current timer')
        req:SuccessJsonHandleData(response(45, list(1, 2)))
        assert(native == 3 and current.Count == 1 and current[0].restTime == 45, 'timer retry duplicates task')
    end
end

local function guide()
    bridge()
    local bits, sends, fail = {Length = 221, [4] = true}, 0, false
    local c = {arrGuideStatus = bits, currentGuide = 173}
    CS.GuideType = {End = 221}
    CS.CommonGuideController = {Instance = c}
    CS.GuideManagerController = {}
    typeof = function(t) return t end
    CS.System = {Boolean = {}, Array = {CreateInstance = function(_, n) return {Length = n} end}}
    function CS.CommonGuideController.RequestSetGuideInfo(self)
        assert(self.arrGuideStatus == bits and bits[4] and bits[173])
        for i = 0, 220 do
            assert(i == 4 or i == 173 or not bits[i], 'skip changed another step')
        end
        if fail then error('send failed') end
        sends = sends + 1
    end
    function CS.GuideManagerController.Skip()
        for i = 0, c.arrGuideStatus.Length - 1 do c.arrGuideStatus[i] = true end
        c.currentAction = function() return 'finish' end
        c:RequestSetGuideInfo()
    end
    return function()
        c.RequestSetGuideInfo = CS.CommonGuideController.RequestSetGuideInfo
        local manager = {currentGuide = 173, Skip = CS.GuideManagerController.Skip}
        fail = true
        manager:Skip()
        assert(c.arrGuideStatus == bits and not bits[173] and not c.currentAction and sends == 0)
        fail = false
        manager:Skip()
        assert(sends == 1 and c.currentAction() == 'finish' and bits[173])
        manager.currentGuide = 174
        manager:Skip()
        assert(not bits[174] and sends == 1, 'stale guide submitted')
        c:RequestSetGuideInfo()
        assert(sends == 2, 'unrelated guide request swallowed')
    end
end

local function conflicts()
    bridge()
    local mallSlot, giftSlot, repaint = function() end, function() end, 0
    local mall = function() return 'existing mall' end
    local gift = function() return 'existing gift' end
    CS.MallGood = setmetatable({RequestBuyGoodHandle = mall}, {__index = {__Hotfix0_RequestBuyGoodHandle = mallSlot}})
    CS.RequestGiveGiftToGun = {SuccessJsonHandleData = gift, __Hotfix0_SuccessJsonHandleData = giftSlot}
    local spot = {spotAction = {belong = 2}, UpdateColor = function() repaint = repaint + 1 end}
    CS.Belong = {enemy = 2}
    CS.DeploymentSpotController = {}
    CS.DeploymentBackgroundController = {Instance = {listSpot = {GetDataById = function() return spot end}}}
    CS.DeploymentController = {RequestStartTurnHandle = function(_, data)
        if data:Contains('native_error') then error('native fixture error', 0) end
        return 'normal'
    end}
    return function()
        assert(CS.MallGood.RequestBuyGoodHandle == mall and CS.MallGood.__Hotfix0_RequestBuyGoodHandle == mallSlot,
               'an exposed mall delegate was overwritten')
        assert(CS.RequestGiveGiftToGun.SuccessJsonHandleData == gift and
               CS.RequestGiveGiftToGun.__Hotfix0_SuccessJsonHandleData == giftSlot, 'an occupied gift delegate was overwritten')
        local rows = list({Int = 71})
        local call = function(data) return CS.DeploymentController:RequestStartTurnHandle(data) end
        local ok, why = pcall(call, json{gf_enemy_surround = rows, native_error = true})
        assert(not ok and why == 'native fixture error' and repaint == 0, 'native error swallowed or recolored failed turn')
        assert(call(json{gf_enemy_surround = rows}) == 'normal' and repaint == 1,
               'unrelated hooks unavailable after occupied delegates or native error')
    end
end

return {baseline = baseline, surround = surround, gift = gift,
        mall = function() return inventory(false) end, home = function() return inventory(true) end,
        tickets = tickets, timed = timed, guide = guide, conflicts = conflicts, mail = mail}
