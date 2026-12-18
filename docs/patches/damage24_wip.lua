local util=require 'xlua.util'
local available=__AVAILABLE__
local count=0
local function log(s)
 if count>=60 then return end
 count=count+1
 pcall(function()
  local U=CS.UnityEngine
  local p=U.Application.persistentDataPath.."/gf_damage24.log"
  U.Debug.Log("[Damage24] "..s)
  if count==1 then CS.System.IO.File.WriteAllText(p,s.."\n")
  else CS.System.IO.File.AppendAllText(p,s.."\n") end
 end)
end
local function attempt(label,fn)
 local ok,e=pcall(fn)
 if not ok then log(label.." "..tostring(e)) end
end
local C=CS.ConfigData
local function enable(where)
 local status={}
 for _,k in ipairs({"showHurt","showHurtNORMAL","showSkinHurt","showSkinHurtNORMAL"}) do
  attempt(k,function()
   local old=C[k]
   if old==false then C[k]=true elseif old==0 then C[k]=1 end
   status[#status+1]=k.."="..tostring(old).."/"..tostring(C[k])
  end)
 end
 log(where.." "..table.concat(status," "))
end
attempt("config",function() xlua.private_accessible(C) end)
enable("load")
attempt("config hook",function()
 util.hotfix_ex(C,"CheckHexieOpen",function(...)
  local result=C.CheckHexieOpen(...)
  enable("config")
  return result
 end)
end)
attempt("gun",function()
 xlua.private_accessible(CS.GunInfo)
 util.hotfix_ex(CS.GunInfo,"CheckSkinIdCanShowDamage",function(self,sid)
  local id
  pcall(function() id=tonumber(self.id) end)
  local skin=tonumber(sid)
  if id and skin and available[id] and available[id][skin] then
   log("resource "..id.."/"..skin)
   return true
  end
  return self:CheckSkinIdCanShowDamage(sid)
 end)
end)
attempt("warehouse",function()
 local T=CS.GunStateController
 xlua.private_accessible(T)
 util.hotfix_ex(T,"InitUIElements",function(self,...)
  enable("warehouse")
  local result=self:InitUIElements(...)
  attempt("inspect",function()
   CS.CommonController.Invoke(function()
    attempt("button",function()
     if self:Equals(nil) then return end
     local go=self.btnSwitchGunDamage.gameObject
     log("button active="..tostring(go.activeSelf).." visible="..tostring(go.activeInHierarchy))
    end)
   end,0.4,CS.UIManager.Instance)
  end)
  return result
 end)
end)
