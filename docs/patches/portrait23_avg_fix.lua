local U = CS.UnityEngine
local active = {}
local pending = false
local warned = {}
local transparent
local function trace(msg)
    pcall(function() U.Debug.Log("[AVG23] "..tostring(msg)) end)
end

local function release(image)
    local binding=active[image]
    if not binding then return end
    active[image]=nil
    if binding.listener and isRealObj(image) then
        pcall(function() image:UnregisterDirtyVerticesCallback(binding.listener) end)
    end
    local entry=binding.entry
    entry.refs=entry.refs-1
    if entry.refs==0 and entry.owned then
        if spriteCache[entry.id]==entry then spriteCache[entry.id]=nil end
        -- The prefab owns both its textures and its original Sprites.
        if isRealObj(entry.sprite) then U.Object.Destroy(entry.sprite) end
    end
end

local function guard(image,binding)
    if active[image]~=binding then return end
    local sprite=binding.entry.sprite
    if not isRealObj(image) or not isRealObj(sprite) then
        release(image)
    elseif image.sprite~=sprite then
        -- A previously queued ResReplace callback writes Image.sprite. Leave
        -- effect materials (cloak / communication) selected by UpdatePic intact.
        local current=image.sprite
        if isRealObj(current) and current.name~="" and current.name~="pic"
           and current.name~="ResReplace/pic" then
            -- A named, unrelated Sprite means another renderer took ownership.
            release(image)
            return
        end
        image.sprite=sprite
    end
end

-- One outstanding timer for all affected Images. Also reaps destroyed objects
-- when the scene disappears without a subsequent SetSprite.
local function sweep()
    pending=false
    for image,binding in pairs(active) do
        local ok,err=pcall(guard,image,binding)
        if not ok then trace(err) end
    end
    if next(active) then
        pending=true
        local ok=pcall(function() CS.CommonController.Invoke(sweep,0.9,CS.UIManager.Instance,true) end)
        if not ok then pending=false end
    end
end

local function validTexture(tex)
    return isRealObj(tex) and tex.width>0 and tex.height>0
end

local function validSprite(sp)
    return isRealObj(sp) and validTexture(sp.texture)
end

local function fullColor(tex)
    local name=string.lower(tex.name or "")
    if name=="" or name:sub(-6)=="_alpha" then return false end
    -- 506 TextureFormat: RGBA32, ARGB32, DXT5, ETC2_RGBA8, ASTC_RGBA_4x4..12x12.
    -- ASTC_RGB (48..53) and split-alpha masks must never be displayed alone.
    local f=tonumber(tex.format) or CS.System.Convert.ToInt32(tex.format)
    return f==4 or f==5 or f==12 or f==47 or (f>=54 and f<=59)
end

local function makeSprite(tex)
    local sp=U.Sprite.Create(tex,U.Rect(0,0,tex.width,tex.height),U.Vector2(0.5,0.5),100)
    sp.name=tex.name
    return sp
end

local function acquire(tex)
    local id=tex:GetInstanceID()
    local entry=spriteCache[id]
    if not entry or not isRealObj(entry.sprite) or entry.sprite.texture~=tex or entry.sprite.name~=tex.name then
        entry={id=id,sprite=makeSprite(tex),owned=true,refs=0}
        spriteCache[id]=entry
    end
    entry.refs=entry.refs+1
    return entry
end

local function placeholder(name,order,reason)
    local key=name.."("..tostring(order)..")"
    if not warned[key] then
        warned[key]=true
        local msg=string.format("[AVG23] fallback=transparent holder=%q order=%s reason=%s",name,tostring(order),reason)
        if not pcall(function() U.Debug.LogWarning(msg) end) then trace(msg) end
    end
    if not validSprite(transparent) then
        local tex=U.Texture2D(1,1,U.TextureFormat.RGBA32,false)
        tex.name="AVG23_Transparent"
        tex:SetPixel(0,0,U.Color(0,0,0,0))
        tex:Apply(false,true)
        transparent=makeSprite(tex)
    end
    return {sprite=transparent,owned=false,refs=1}
end

local function sameActor(sp,base)
    if not validSprite(sp) then return false end
    local name=string.lower(sp.name or ""):gsub("^pic_","")
    local actor=string.lower(base)
    local separator=name:sub(#actor+1,#actor+1)
    return name:sub(1,#actor)==actor and (separator=="" or separator=="_" or separator=="(")
end

local function recover(holder,name,order)
    local tex=getArrItem(holder.picAlpha,order)
    if validTexture(tex) then
        if fullColor(tex) then return acquire(tex) end
        return nil,"mask_or_format"
    end
    -- Load the exact ordinary prefab through its own ResData preload list.
    -- imageName can be overwritten by SetSpriteName, so verify the actual root.
    local base=name:match("^(.+)_[Hh][Ee]$")
    if not base then return nil,"empty" end
    local go=CS.ResManager.GetObjectByPath("AVGPicPrefabs/"..base,".prefab")
    if isRealObj(go) and go~=holder.gameObject and go.name==base then
        local normal=go:GetComponent("DialoguePicHolder")
        if isRealObj(normal) and normal~=holder and normal.gameObject==go then
            local sp=getArrItem(normal.pic,order)
            if sameActor(sp,base) then
                return {sprite=sp,owned=false,refs=1}
            end
        end
    end
    return nil,"normal_unavailable"
end

local function bind(image,entry)
    local binding={entry=entry}
    active[image]=binding
    image.overrideSprite=nil
    image.sprite=entry.sprite
    image.material=image.defaultMaterial
    pcall(function() image.canvasRenderer:SetAlphaTexture(nil) end)
    image:SetAllDirty()
    pcall(function()
        local listener=U.Events.UnityAction(function()
            if active[image]==binding then
                local ok,err=pcall(guard,image,binding)
                if not ok then trace(err) end
            end
        end)
        image:RegisterDirtyVerticesCallback(listener)
        binding.listener=listener
    end)
    if not pending then sweep() end
end

-- 506 UpdatePic obtains the holder internally and calls SetSprite at 0x39aafb0.
-- Bypass only an actually broken slot, before the null branch at 0x24eefb0
-- and the synchronous orderScale.Find at 0x39ab744. Never mutate the prefab.
local T=CS.DialoguePicHolder
if T.__Hotfix0_SetSprite==nil then
    util.hotfix_ex(T,"SetSprite",function(holder,image,order)
        local pics=holder.pic
        local inRange=pics~=nil and order>=0 and order<pics.Length
        if inRange and validSprite(getArrItem(pics,order)) then
            release(image)
            return holder:SetSprite(image,order)
        end
        local name=isRealObj(holder.gameObject) and holder.gameObject.name or holder.imageName or "?"
        local ok,entry,reason=true,nil,"out_of_range"
        if inRange then ok,entry,reason=pcall(recover,holder,name,order) end
        if not ok then entry,reason=nil,"recovery_failed" end
        if not entry then entry=placeholder(name,order,reason) end
        -- Acquire before release: the Image may already own the very same Sprite.
        release(image)
        bind(image,entry)
    end)
end

-- Existing 3050 post-hook. Only recheck a binding created by the pre-hook.
local function schedule(self)
    local image=self.imageSelf
    local binding=active[image]
    if binding then
        guard(image,binding)
        if not pending then sweep() end
    end
end
