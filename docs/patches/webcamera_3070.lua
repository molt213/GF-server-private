local util = require 'xlua.util'
xlua.private_accessible(CS.WebCameraManager)

local Update = function(self)
	if self._webCamera == nil then
		return;
	end
	self:Update();
end


local Start = function(self)
	self:Start();
	local target=CS.WebCameraManager
	-- A vacant slot and a missing field both read as nil. Check static public/non-public fields.
	local ok,slot=pcall(function()
		return typeof(target):GetField("__Hotfix0_Update",CS.System.Reflection.BindingFlags.__CastFrom(56))
	end)
	if ok and slot and target.__Hotfix0_Update==nil then
		util.hotfix_ex(target,'Update',Update)
	end
end

util.hotfix_ex(CS.WebCameraManager,'Start',Start)
