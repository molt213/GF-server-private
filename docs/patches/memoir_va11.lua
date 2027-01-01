local util = require 'xlua.util'
xlua.private_accessible(CS.CafeGunMemoirListController)
xlua.private_accessible(CS.DormCafeController)
xlua.private_accessible(CS.DormUIController)
xlua.private_accessible(CS.DormEstablishmentController)

local Va11EventOpen = function()
    if CS.OPSConfig.ContainCampaigns:Contains(-32) then
        local stamp = CS.GameData.GetCurrentTimeStamp();
        if stamp >= CS.OPSConfig.startTime and stamp < CS.OPSConfig.endTime then
            return true;
        end
    end
    return false;
end

local GotoAVG = function(self, id, msg)
    if id == 114514 then
        self.msgAVG = msg
        CS.DormUIController.Instance.gameObject:GetComponent("Canvas").enabled = false
        local fakeGunInfo = CS.GunInfo()
        fakeGunInfo.code = msg
        CS.DormCafeController.instance.CallMemoirCustomer(fakeGunInfo)
        self.fCounter = CS.DormController.instance.listFurnitureControllerCurrentFloor:Find(function(f)
            return type(f) == typeof(CS.DormEstablishmentController) and f.establish.info.id == 40005
        end)
        if self.fCounter ~= nil then
            CS.DormUIController.Instance.interactionController:SetLookAtTarget(self.fCounter.transform, CS.UnityEngine.Vector3.up)
        end
        CS.CommonController.Invoke(function()
            if self.fCounter ~= nil then
                self.fCounter.arrPieceController[0]:PlayAnim("action")
            end
        end, 1, CS.DormUIController.Instance)
        CS.CommonController.Invoke(self:SkipStartAVG(), 4.5, CS.DormUIController.Instance)
    else
        self:GotoAVG(id, msg)
    end
end

local InitUIElements = function(self)
    self:InitUIElements();
    if Va11EventOpen() then
        pcall(function()
            local img = self.transform:Find("Image")
            if img ~= nil then img.gameObject:SetActive(false) end
            if self.transform:Find("VA11_Bartender(Clone)") == nil then
                local prefab = CS.ResManager.GetObjectByPath("Va11Prefabs/VA11_Bartender")
                if prefab ~= nil then
                    local bartender = CS.UnityEngine.Object.Instantiate(prefab);
                    bartender.transform:SetParent(self.transform, false);
                    bartender.transform:SetSiblingIndex(6);
                end
            end
        end)
    end
end

-- Keep InitUIElements even on clients without a static GotoAVG slot or reflection support.
local target=CS.CafeGunMemoirListController
local ok,slot=pcall(function()
    return typeof(target):GetField("__Hotfix0_GotoAVG",CS.System.Reflection.BindingFlags.__CastFrom(56))
end)
if ok and slot and target.__Hotfix0_GotoAVG==nil then
    util.hotfix_ex(target,'GotoAVG',GotoAVG)
end
util.hotfix_ex(CS.CafeGunMemoirListController, 'InitUIElements', InitUIElements)
