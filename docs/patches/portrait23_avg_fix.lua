local U = CS.UnityEngine
local tickets = setmetatable({}, {__mode='k'})
local free = {}
local lines = 0
local function trace(msg)
    if lines >= 80 then return end
    lines = lines + 1
    local line = "[AVG23] "..tostring(msg)
    pcall(function() U.Debug.Log(line) end)
    pcall(function()
        local path=U.Application.persistentDataPath.."/gf_avg23.log"
        if lines==1 then CS.System.IO.File.WriteAllText(path,line.."\n")
        else CS.System.IO.File.AppendAllText(path,line.."\n") end
    end)
end
trace("loaded")
local function holderAt(go)
    if not isRealObj(go) then return nil end
    local h
    pcall(function() h=go:GetComponent("DialoguePicHolder") end)
    if not isRealObj(h) then
        pcall(function() h=go:GetComponentInChildren(typeof(CS.DialoguePicHolder),true) end)
    end
    return h
end
local function restore(self,order)
    local go=self.gameLoadPic
    local img=self.imageSelf
    local h=holderAt(go)
    if not isRealObj(h) and isRealObj(img) then h=holderAt(img.gameObject) end
    if not isRealObj(h) then return "no holder" end
    if not isRealObj(img) then img=h:GetComponent(typeof(U.UI.Image)) end
    if not isRealObj(img) then return "no image" end
    local tex=getArrItem(h.picAlpha,order)
    local src=getArrItem(h.pic,order)
    if not isRealObj(tex) then return "no local texture "..order end
    local name=string.lower(tostring(tex.name))
    if not string.match(name,"^pic_") or string.find(name,"alpha") then return "skip "..name end
    local material=""
    pcall(function() material=string.lower(img.material.shader.name) end)
    if string.find(material,"communication") or string.find(material,"cloak") then return "special" end
    local sprite=src
    if not isRealObj(sprite) or not isRealObj(sprite.texture) or sprite.texture~=tex then
        local id=tex:GetInstanceID()
        sprite=spriteCache[id]
        if not isRealObj(sprite) or sprite.texture~=tex then
            sprite=U.Sprite.Create(tex,U.Rect(0,0,tex.width,tex.height),U.Vector2(0.5,0.5),100)
            spriteCache[id]=sprite
            free[#free+1]=id
            if #free>16 then spriteCache[table.remove(free,1)]=nil end
        end
    end
    -- Force the ordinary RGBA renderer after the client has bound its split-alpha material.
    local image=img.gameObject:GetComponent(typeof(U.UI.Image))
    if not isRealObj(image) then image=img end
    pcall(function() image:SetAlphaTexture(nil) end)
    pcall(function() image.overrideSprite=nil end)
    image.sprite=sprite
    image.material=image.defaultMaterial
    image:SetAllDirty()
    pcall(function() image.canvasRenderer:SetAlphaTexture(nil) end)
    pcall(function() image.canvasRenderer:SetTexture(tex) end)
    return "bound "..name.." shader="..material.." image="..tostring(image.name)
end
local function schedule(self,info,skip)
    local ticket={}
    tickets[self]=ticket
    if skip then return end
    local order=math.max(0,tonumber(info.picId) or 0)
    local function apply()
        if tickets[self]~=ticket or not isRealObj(self) then return end
        local ok,msg=pcall(restore,self,order)
        trace((ok and "" or "error ")..tostring(msg))
    end
    apply()
    for _,delay in ipairs({0.06,0.3,0.9}) do
        local ok,err=pcall(function() CS.CommonController.Invoke(apply,delay,CS.UIManager.Instance) end)
        if not ok then trace(err) end
    end
end

