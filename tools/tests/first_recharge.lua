-- 从成品 Lua 5.3 宿主传入 hooks、CS、网关调用函数。submit 接口使用真实合成档与网关回包。
local hooks, CS, submit = ...
local init = assert(hooks["MallGoodController.Init"])
local click = assert(hooks["MallGoodController.OnClick"])
local D, Net, Common = CS.GameData, CS.ConnectionController, CS.CommonController
local count, original, adds, refresh, calls = 0, 0, 0, 0, 0
local ok, success, fail, result, request, tip
local function live(t)
    function t:Equals(v) return v == nil and self.dead == true end
    return t
end
local view = live({textPrice={}, imgPriceIcon=live({enabled=true})})
function view:Init(good)
    assert(not CS.MallGoodController.__Hotfix0_Init)
    self.good = good
    self.textPrice.text = "旧价格"
    count = count + 1
end
function view:OnClick()
    assert(not CS.MallGoodController.__Hotfix0_OnClick)
    original = original + 1
end
CS.System.Text = {StringBuilder=function(s) return s end}
CS.UnityEngine.Events = {UnityAction=function(f) return f end}
CS.CommonTopController.TriggerRefershResourceEvent = function() refresh = refresh + 1 end
function Common.CustomConfirmBox(text, yes, cb, no, cancel, close, disable)
    assert(text:find("单机模拟充值 6 元") and text:find("60 钻石"))
    assert((text:find("FAL") ~= nil) == (D.userRecord.spendPoint == 0))
    assert(yes == "确认充值" and no == "取消" and cancel == nil and close and not disable)
    ok = cb
end
function Common.LightMessageTips(s) tip = s end
function Net.CreateConnection(route, msg, body, done, failed, silent)
    assert(route == "Mall/gemToGiftbag" and msg == "" and silent == false)
    request, success, fail = body, done, failed
    calls = calls + 1
end
function Net.DecodeAndMapJson(text, decode)
    assert(decode and text == "reply")
    return result
end
local function reset(before)
    D.userInfo = {gem=0}
    D.userRecord = {spendPoint=before, sevenSpendPoint=12}
    D.listGun = {GetDataById=function(t, k) return t[k] end}
    D.listPrize = {GetDataById=function(_, id)
        assert(id == 99999)
        return {GetPackage=function(_, src, extra, force, play, mail, row, limit)
            assert(src == "Mall" and extra == nil and force and play and not mail and not limit)
            local g = row:GetValue("guns")[0]
            local n = g:GetValue("gun_with_user_id").Int
            assert(g:GetValue("gun_id").Int == 106 and n == 5000001 and not D.listGun[n])
            D.listGun[n], adds = true, adds + 1
        end}
    end}
    D.UpdateTeamList = function() assert(D.listGun[5000001]) end
    local good = {id=98001, classificationId=2000, pointPrice=6, gem=60, restNumber=1}
    init(view, good)
    assert(view.textPrice.text == "6 元" and not view.imgPriceIcon.enabled)
    return good
end

for _, id in ipairs({98002,98007,98008,98009,1211,101,71791,98001}) do
    reset(0)
    init(view, {id=id, classificationId=2000, pointPrice=0, gem=60})
    click(view)
    assert(view.imgPriceIcon.enabled and view.textPrice.text == "旧价格")
end
assert(count == 16 and original == 8 and calls == 0)
local good = reset(0)
click(view)
assert(calls == 0 and ok) -- 取消时不调用确认委托。
ok()
assert(calls == 1)
fail()
assert(tip:find("未确认"))
for _, bad in ipairs({"denied", "malformed", "wrong", "empty"}) do
    result = submit(bad, request)
    success({text="reply"})
    assert(tip:find("未确认") and refresh == 0 and adds == 0 and D.userInfo.gem == 0)
end
-- 退出旧档后的迟到回包与旧确认都不能更新新档。
result = submit("first", request)
local old = ok
good = reset(0)
old()
success({text="reply"})
assert(adds == 0 and calls == 1 and D.userRecord.spendPoint == 0)
-- 服务器已提交，重发相同请求。只有客户端缺实例时才执行原生奖包。
click(view)
ok()
result = submit("repeat", request)
success({text="reply"})
success({text="reply"})
assert(refresh == 1 and adds == 1 and D.listGun[5000001] and D.userRecord.spendPoint == 6)
assert(D.userInfo.gem == 60 and D.userRecord.sevenSpendPoint == 12 and good.restNumber == 0)
assert(view.textPrice.text == "已购" and tip:find("FAL"))
click(view)
assert(tip:find("售罄") and calls == 2)
good = reset(0)
click(view)
ok()
result = submit("new", request)
success({text="reply"})
success({text="reply"})
assert(adds == 2 and refresh == 2 and D.userRecord.spendPoint == 6 and D.userInfo.gem == 60)
good = reset(6.5)
click(view)
ok()
result = submit("paid", request)
success({text="reply"})
assert(adds == 2 and refresh == 3 and D.userRecord.spendPoint == 12.5)
assert(not D.listGun[5000001] and D.userInfo.gem == 60 and tip:find("60 钻石"))
assert(original == 8 and calls == 4)
return count, calls, adds, refresh
