-- 506 RequestHomeDataHandler is void. Model its original branch, including
-- Badge.ExistsFriendApply's live Count lookup, then inspect the final button.
local persist = ...
local slot = "HomeController.RequestHomeDataHandler"
local hook = assert(hooks[slot])
local H, C, D, U = CS.HomeController, CS.CommonGuideController, CS.GameData, CS.UnityEngine
local oldHome, oldGuide, oldList, oldVector = H.Instance, C.Instance, D.listFriendApply, U.Vector2
local switch, badge, rank, mission = CS.GameFunctionSwitch, CS.Badge, CS.Rank, CS.MissionType
local oldType, oldBadgeType = CS.GuideType.isFriend, badge and badge.BadgeType
local open, score, calls, checks, writes = false, 0, 0, 0, 0
local button, guide = {}, {arrGuideStatus={Length=221}}
local home = {btnFriend=button, Equals=function(self,x) return self==x end}
local request = {isExistsNew=false}
H.Instance, C.Instance, D.listFriendApply = home, guide, {Count=0}
CS.GameFunctionSwitch = {GameFunction={friend=27},GetGameFunctionOpen=function(n)
    assert(n==27)
    return open
end}
-- VA-11 already owns Badge.UpdateBadge in a full PatchList VM.
CS.Badge = badge or {}
CS.Badge.BadgeType = {Close=0,Show=12,ExistsFriendApply=13}
CS.GuideType.isFriend, CS.Rank, CS.MissionType = 75, {B=3}, {normal=0}
U.Vector2 = function(x,y) assert(x==20 and y==20) return {x=x,y=y} end
for i=0,220 do guide.arrGuideStatus[i]=i==12 end
function guide:CheckGuide(id)
    assert(id==75)
    return self.arrGuideStatus[id]
end
function guide:CheckCampaignRank(sub,campaign,minRank,kind)
    checks=checks+1
    assert(open and not self.arrGuideStatus[75])
    assert(sub==2 and campaign==1 and minRank==3 and kind==0)
    return score>=3
end
function button:SetBadge(kind,offset)
    assert(offset.x==20 and offset.y==20)
    self.kind=kind
    self.active=kind==12 or (kind==13 and D.listFriendApply.Count>0)
    writes=writes+1
end
function home:RequestHomeDataHandler(result)
    assert(self==home and result==request and not hooks[slot])
    calls=calls+1
    if self.fault then error("native home",0) end
    if not open then return end
    button:SetBadge((not guide.arrGuideStatus[75] or result.isExistsNew) and 12 or 0,U.Vector2(20,20))
    if not button.active then button:SetBadge(13,U.Vector2(20,20)) end
end
local function check(msg,applications,want)
    request.isExistsNew, D.listFriendApply.Count = msg, applications
    local before,bit,count=calls,guide.arrGuideStatus[75],checks
    assert(select("#",hook(home,request))==0)
    assert(calls==before+1 and hooks[slot]==hook and guide.arrGuideStatus[75]==bit)
    assert(checks==count+((open and not bit and not msg) and 1 or 0))
    assert(button.active==(want~=0) and (want==0 or button.kind==want))
    if open and score<3 and not bit and want==0 then assert(button.kind==0) end
end
button.active=false
check(false,0,0)
check(true,1,0)
assert(writes==0)
open=true
for _,r in ipairs({0,1,2}) do
    score=r
    check(false,0,0)
    check(true,0,12)
    check(false,1,13)
    check(true,1,12)
    check(false,0,0)
end
for _,r in ipairs({5,4,3}) do
    score=r
    check(false,0,12)
    check(false,1,12)
end
-- Model Friend1..4 Next and Friend5 End, bypassing GuideManager.Skip.
local submitted
function guide:RequestSetGuideInfo()
    assert(not submitted and not hooks["CommonGuideController.RequestSetGuideInfo"])
    submitted={}
    for i=0,220 do
        assert(self.arrGuideStatus[i]==(i==12 or i==75))
        submitted[i+1]=self.arrGuideStatus[i] and 1 or 0
    end
end
for page=1,5 do
    assert(not guide.arrGuideStatus[75] and not submitted)
    if page==5 then
        guide.arrGuideStatus[75]=true
        hooks["CommonGuideController.RequestSetGuideInfo"](guide)
    end
end
assert(#submitted==221 and submitted[76]==1)
check(false,0,0)
check(true,1,12)
check(false,1,13)
local login = persist and persist(submitted) or submitted
guide.arrGuideStatus={Length=221}
for i=0,220 do guide.arrGuideStatus[i]=login[i+1]==1 end
assert(guide.arrGuideStatus[75])
check(false,0,0)
score=0
check(false,0,0)
check(true,0,12)
check(false,2,13)
home.fault=true
local ok,err=pcall(hook,home,request)
assert(not ok and err=="native home" and hooks[slot]==hook)
home.fault=false
check(false,0,0)
checkHooks()
assert(#errors==0)
H.Instance, C.Instance, D.listFriendApply, U.Vector2 = oldHome, oldGuide, oldList, oldVector
CS.Badge.BadgeType=oldBadgeType
CS.GameFunctionSwitch, CS.Badge, CS.Rank, CS.MissionType = switch, badge, rank, mission
CS.GuideType.isFriend=oldType
print("PASS friend gate, D/C/B/A/S, messages, applications, Friend5, 75 and relogin, hook restoration")
