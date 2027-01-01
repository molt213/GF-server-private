-- Only the book owns these views. The data chunk can load in either order.
local util = require 'xlua.util'
local U = CS.UnityEngine
local Book = CS.IllustratedBookController
local view, data, enemyFlags
local home, classic, openNative, story, art, music, dispose, leavePage, fallback
local WHITE, INK, GOLD = {1,1,1,1}, {0.06,0.075,0.09,0.94}, {1,0.78,0.25,1}
local REGULAR, SERIF, NUMBER = "NOTOSANSHANS-REGULAR", "方正特雅宋_GBK", "Mohave"
local function alive(o)
    return o ~= nil and not o:Equals(nil)
end

local function safe(tag, fn, ...)
    local ok, result = pcall(fn, ...)
    if not ok then print("[GF0158] " .. tag) end
    return ok, result
end

-- Restore the bridge on native exceptions as well. Do not take another patch's slot.
local function hook(cls, method, callback)
    xlua.private_accessible(cls)
    local slot = "__Hotfix0_" .. method
    if rawget(cls,slot) ~= nil or cls[slot] ~= nil then return end
    local function invoke(...)
        xlua.hotfix(cls,method,nil)
        local ok, result = pcall(callback, ...)
        xlua.hotfix(cls,method,invoke)
        if not ok then error(result,0) end
        return result
    end
    xlua.hotfix(cls,method,invoke)
end

local function run(s, fn, ...)
    if view ~= s or s.dead then return end
    if not pcall(fn, ...) then fallback(s) end
end

local function trim(v)
    return (v or ""):match("^%s*(.-)%s*$")
end

local function split(str, sep)
    local out = {}
    for part in (str .. sep):gmatch("(.-)" .. sep) do out[#out+1] = trim(part) end
    return out
end

local function lang(key)
    if not key or key == "" then return "" end
    local text = CS.PLTable.Instance:GetTableLang(key)
    if not text or text == key then return "" end
    return text
end

-- STC column c0 = row[1]. Never cache progress in the static side tables.
local function ordered(id, col, predicate)
    local rows = {}
    for _,r in ipairs(data.tables[id]) do
        if not predicate or predicate(r) then rows[#rows+1] = r end
    end
    table.sort(rows,function(a,b)
        if a[col+1] == b[col+1] then return a[1] < b[1] end
        return a[col+1] < b[col+1]
    end)
    return rows
end

local function unlocked(csv)
    if csv == "" then return true end
    if type(csv) ~= "string" or not CS.GameData.listMission then return false end
    local pass = false
    for _,v in ipairs(split(csv,",")) do
        if not v:match("^%d+$") then return false end
        local m = CS.GameData.listMission:GetDataById(tonumber(v))
        if m and ((m.info and m.info.isEndless) or (m.winCount or 0) > 0) then pass = true end
    end
    return pass
end

local function condition(csv)
    return "尚未解锁  ·  通关任务 " .. table.concat(split(csv,",")," 或 ")
end

local function asset(key, kind)
    local spec = assert(data.assets[key],"asset " .. key)
    assert(spec[3] == kind,"asset type")
    -- Mirror ResManager.LoadObjectByAB: name_resname -> LoadAb, then typed container path.
    local names = CS.ResCenter.name_resname
    local ab = CS.ResManager.LoadAb(names[spec[1]])
    assert(alive(ab),spec[1])
    local obj = ab:LoadAsset(spec[2],typeof(U[kind]))
    assert(alive(obj),key)
    return obj
end

local function cached(key, kind)
    local cache = view.cache
    if not alive(cache[key]) then cache[key] = asset(key,kind) end
    return cache[key]
end

local function active(rt, on)
    if alive(rt) and rt.gameObject.activeSelf ~= on then rt.gameObject:SetActive(on) end
end

local function destroy(rt)
    if alive(rt) then
        active(rt,false)
        U.Object.Destroy(rt.gameObject)
    end
end

local function rect(parent,name,x,y,w,h)
    local go = U.GameObject(name,typeof(U.RectTransform))
    go.layer = parent.gameObject.layer
    local tr = go.transform
    tr:SetParent(parent,false)
    tr.anchorMin, tr.anchorMax = U.Vector2(0.5,0.5), U.Vector2(0.5,0.5)
    tr.pivot = U.Vector2(0.5,0.5)
    tr.anchoredPosition, tr.sizeDelta = U.Vector2(x,y), U.Vector2(w,h)
    return tr
end

local function fit(rt)
    local area = rt.parent.rect
    local scale = math.min(area.width/2048,area.height/1152)
    if scale <= 0 then scale = 1 end
    rt.localScale = U.Vector3(scale,scale,1)
end

local function tint(component,c)
    component.color = U.Color(c[1],c[2],c[3],c[4])
end

local function image(rt,key,c,hit)
    local im = rt.gameObject:AddComponent(typeof(U.UI.Image))
    if key and key ~= "" then im.sprite = cached(key,"Sprite") end
    im.raycastTarget = hit == true
    tint(im,c or WHITE)
    return im
end

local function picture(parent,name,key,x,y,w,h,c)
    return image(rect(parent,name,x,y,w,h),key,c)
end

local function label(rt,value,size,font,c)
    local tx = rt.gameObject:AddComponent(typeof(U.UI.Text))
    tx.raycastTarget, tx.supportRichText = false,false
    tx.font = cached(font or REGULAR,"Font")
    tx.fontSize, tx.alignment = size,U.TextAnchor.MiddleCenter
    tx.resizeTextMinSize, tx.resizeTextMaxSize = math.min(size,18),size
    tx.resizeTextForBestFit = true
    tx.text = value or ""
    tint(tx,c or WHITE)
    return tx
end

local function text(parent,name,value,x,y,w,h,size,font,c)
    return label(rect(parent,name,x,y,w,h),value,size,font,c)
end

local function listen(scope,rt,fn,key,c)
    local bg = image(rt,key,c or (key and WHITE or {1,1,1,0}),true)
    local btn = rt.gameObject:AddComponent(typeof(U.UI.Button))
    btn.targetGraphic = bg
    local s = view
    local action = U.Events.UnityAction(function()
        if not scope.closed and view == s and alive(rt) and rt.gameObject.activeInHierarchy then
            run(s,fn)
        end
    end)
    btn.onClick:AddListener(action)
    scope.listeners[#scope.listeners+1] = {btn,action}
    return btn,bg
end

local function detach(scope)
    scope.closed = true
    for _,pair in ipairs(scope.listeners) do
        safe("detach",function()
            if alive(pair[1]) then pair[1].onClick:RemoveListener(pair[2]) end
        end)
    end
    scope.listeners = {}
end

local function button(scope,parent,name,title,x,y,w,h,fn,sprite)
    local rt = rect(parent,name,x,y,w,h)
    local _,bg = listen(scope,rt,fn,sprite,sprite and WHITE or INK)
    if title then text(rt,"Text",title,0,0,w-12,h-4,30) end
    return rt,bg
end

local function raw(parent,name,x,y,w,h)
    local rt = rect(parent,name,x,y,w,h)
    local im = rt.gameObject:AddComponent(typeof(U.UI.RawImage))
    im.raycastTarget, im.enabled = false,false
    return im
end

-- A single direct AB texture per page. Clear all RawImage borrowers before unloading.
local function release(p)
    if alive(p.preview) then p.preview.texture,p.preview.enabled = nil,false end
    p.preview = nil
    local old,key = p.texture,p.textureKey
    p.texture, p.textureKey = nil,nil
    for _,im in ipairs(p.images) do
        if alive(im) then im.texture,im.enabled = nil,false end
    end
    if alive(old) then
        -- Do not evict a texture the stock AVG loader already owns. The 506
        -- cache uses original-case resource paths. AB container keys are lower case.
        local path = data.assets[key][2]
        local stock = "Assets/Resources/DaBao/AVGTexture/" .. old.name .. path:match("%.[^./]+$")
        if CS.ResManager.GetAssetIfLoad(stock) ~= old and CS.ResManager.GetAssetIfLoad(path) ~= old then
            U.Resources.UnloadAsset(old)
        end
    end
end

local function showPicture(p,name)
    local key = trim(name):lower()
    if p.textureKey == key and alive(p.texture) then return end
    release(p)
    if key == "" or key == "无" then return end
    local tex = asset(key,"Texture2D")
    p.texture, p.textureKey = tex,key
    for _,im in ipairs(p.images) do
        im.texture, im.enabled = tex,true
        -- AVG art often has a square canvas. Crop the central strip, never stretch.
        local size = im.rectTransform.sizeDelta
        local ratio = size.x * tex.height / (size.y * tex.width)
        local w,h = math.min(1,ratio),math.min(1,1/ratio)
        im.uvRect = U.Rect((1-w)/2,(1-h)/2,w,h)
    end
end

-- Fixed-size viewport pool. 506 lacks the PC selection controller and generic list AOT.
local function list(p,parent,name,x,y,w,h,stride,draw)
    local rt = rect(parent,name,x,y,w,h)
    image(rt,nil,{0,0,0,0.04},true)
    rt.gameObject:AddComponent(typeof(U.UI.RectMask2D))
    local scroll = rt.gameObject:AddComponent(typeof(U.UI.ScrollRect))
    local body = rect(rt,"Content",0,0,w,h)
    body.anchorMin, body.anchorMax, body.pivot = U.Vector2(0.5,1),U.Vector2(0.5,1),U.Vector2(0.5,1)
    scroll.viewport, scroll.content = rt,body
    scroll.horizontal,scroll.vertical = false,true
    scroll.movementType = U.UI.ScrollRect.MovementType.Clamped
    local l = {pool={},rows={},rt=rt}
    for j=1,math.ceil(h/stride)+1 do
        local slot = {rt=rect(body,"Item"..j,0,0,w,stride-3)}
        slot.rt.anchorMin,slot.rt.anchorMax = U.Vector2(0.5,1),U.Vector2(0.5,1)
        local _,bg = listen(p,slot.rt,function()
            if slot.row then l.choose(slot.row,slot.index) end
        end)
        slot.bg = bg
        l.pool[j] = slot
    end
    function l.refresh(force)
        local base = math.max(0,math.floor(body.anchoredPosition.y/stride))
        if base == l.base and not force then return end
        l.base = base
        for j,slot in ipairs(l.pool) do
            local i = base+j
            local r = l.rows[i]
            slot.row,slot.index = r,i
            active(slot.rt,r ~= nil)
            if r then
                slot.rt.anchoredPosition = U.Vector2(0,-(i-0.5)*stride)
                tint(slot.bg,r == l.current and {0.75,0.54,0.21,0.52} or {0.05,0.06,0.07,0.55})
                draw(slot,r,r == l.current)
            end
        end
    end
    function l.select(row,i)
        l.current = row
        if i then
            scroll:StopMovement()
            body.anchoredPosition = U.Vector2(0,math.min(math.max(0,#l.rows*stride-h),
                math.max(0,(i-0.5)*stride-h/2)))
        end
        l.refresh(true)
    end
    function l.set(rows,choose)
        l.rows,l.choose = rows,choose
        body.sizeDelta = U.Vector2(w,math.max(h,#rows*stride))
        l.select(nil,1)
    end
    p.lists[#p.lists+1] = l
    return l
end

leavePage = function(s)
    local p = s.page
    if not p then return end
    s.page = nil
    detach(p)
    if p.finish then safe("release page",p.finish) end
    safe("release image",release,p)
    destroy(p.root)
end

local function page(s,name)
    leavePage(s)
    local p = {listeners={},images={},lists={}}
    s.page = p
    p.root = rect(s.root,name,0,0,2048,1152)
    image(rect(p.root,"Backdrop",0,0,8000,5000),nil,{0.06,0.07,0.08,1},true)
    p.frame = rect(p.root,"Frame",0,0,2048,1152)
    active(s.home,false)
    local function tick()
        if view ~= s or s.page ~= p or p.closed then return end
        if not alive(s.owner) or not s.owner.gameObject.activeInHierarchy then
            dispose(s)
            return
        end
        run(s,function()
            fit(s.root)
            for _,l in ipairs(p.lists) do l.refresh(false) end
            if p.update then p.update() end
            if s.page == p then CS.CommonController.Invoke(tick,0.04,s.owner,true) end
        end)
    end
    CS.CommonController.Invoke(tick,0.04,s.owner,true)
    return p
end

local function nav(s,p,parent)
    button(p,parent,"Btn_Back",nil,-895,504,259,144,function() home(s) end,"新图鉴_返回")
end

local function tab(p,parent,name,title,x,fn)
    local rt = rect(parent,name,x,467,115,162)
    listen(p,rt,fn)
    local icon = picture(rt,"Img_Icon","icon_"..title,0,31,94,99)
    text(rt,"Text",title,0,-37,112,50,31)
    return icon
end

local function playback(row)
    local all = CS.GameData.listAVGPlayBack
    local info = all and all:GetDataById(row[1])
    if info and info.isUnLocked == true then return info end
end

local function acts(chapter)
    local campaigns,groups,order = {},{},{}
    for _,id in ipairs(split(chapter[2],",")) do campaigns[tonumber(id)] = true end
    local titles = split(lang(chapter[11]),";")
    for _,r in ipairs(data.tables[5044]) do
        if campaigns[r[5]] and r[4] ~= "" then
            local index = r[18]
            if not groups[index] then
                local title = titles[index]
                if not title or title == "" then title = index == 0 and "默认幕" or "第 "..index.." 幕" end
                local group = {title=title,rows={},number=index}
                groups[index] = group
                order[#order+1] = group
            end
            local list = groups[index].rows
            list[#list+1] = r
        end
    end
    table.sort(order,function(a,b) return a.number < b.number end)
    return order
end

local function playPart(p,row,index)
    local info = playback(row)
    if not info then p.select(row) return end
    local scriptName = split(row[4],",")[index]
    if not scriptName or scriptName == "" then return end
    -- Init writes the part number (zero based) and wires the original AVG action.
    -- Recreate only on demand. Never modify an existing playback button.
    destroy(p.nativePart)
    local go = CS.ResManager.GetInstantiate("UGUIPrefabs/IllustratedBook/PlayButton",p.root)
    p.nativePart = go.transform
    local player = go:GetComponent(typeof(CS.IllustratedBookPlayAVGButtonController))
    player:Init(index-1,scriptName,info)
    go:SetActive(false)
    local old = CS.IllustratedBookCGPlayBackController
    if not p.replay then
        p.replay = {prior=old.currentSelectedMissionId,mission=CS.GameData.currentSelectedMissionInfo}
    end
    local m = info.mission
    if m and m.info then
        p.replay.id = m.info.id
        old.currentSelectedMissionId = p.replay.id
    end
    player:OnClick()
end

local function restoreReplay(p)
    local r = p.replay
    if not r then return end
    p.replay = nil
    local cg = CS.IllustratedBookCGPlayBackController
    if r.id and cg.currentSelectedMissionId == r.id then cg.currentSelectedMissionId = r.prior end
    if r.applied and CS.GameData.currentSelectedMissionInfo == r.applied then
        CS.GameData.currentSelectedMissionInfo = r.mission
    end
end

story = function(s)
    local p = page(s,"StoryPlayback")
    local frame = p.frame
    local layout = data.layout.Story
    local wide = layout["/StoryPlayback/Frame/ActivityList"][9]
    local edge = layout["/StoryPlayback/Frame/ChapterList"][9]
    local side = layout["/StoryPlayback/Frame/StoryPage/StoryList"][9]
    p.images[1] = raw(frame,"Img_CG",0,94,2048,896)
    picture(frame,"Bottom","新图鉴_栏4",0,-393,2048,365)
    picture(frame,"Border","新图鉴_栏3",0,-200,2048,132)
    picture(frame,"PanelB","新图鉴_栏2",edge/2-1024,0,edge,1152)
    picture(frame,"PanelA","新图鉴_栏1",wide/2-1024,0,wide,1152)
    picture(frame,"PanelC","新图鉴_栏2",1024-side/2,65,side,636)
    local title = text(frame,"Text_Name","",76,-151,1100,87,48,SERIF)
    local detail = text(frame,"Text_Description","",238,-287,1230,150,30)
    local parts = rect(frame,"PlayButtonList",220,-464,1470,182)
    local partButtons = {}
    local function menu(width,height,kind)
        return function(slot,row,selected)
            if not slot.tx then
                if kind < 3 then
                    slot.high = picture(slot.rt,"Selected","新图鉴_选中"..kind,0,0,width,height)
                end
                slot.tx = text(slot.rt,"Text_Name","",7,kind == 1 and -20 or 0,width-39,height-26,31,SERIF)
                picture(slot.rt,"Split","新图鉴_分隔",0,-height/2+2,width*0.78,2)
                if kind == 1 then
                    slot.ep = text(slot.rt,"Text_Chapter","",0,38,width-12,38,28,NUMBER)
                elseif kind == 3 then
                    slot.lock = picture(slot.rt,"Lock","新图鉴_锁",20-width/2,0,24,32)
                end
            end
            if slot.high then active(slot.high.rectTransform,selected) end
            if kind == 1 then
                slot.ep.text = lang(row[9]) .. lang(row[4])
                slot.tx.text = lang(row[3])
            elseif kind == 2 then
                slot.tx.text = row.title
            else
                local locked = not playback(row)
                active(slot.lock.rectTransform,locked)
                slot.tx.text = locked and "尚未解锁" or lang(row[7])
            end
            tint(slot.tx,selected and GOLD or WHITE)
        end
    end
    local chapters = list(p,frame,"ActivityList",wide/2-1024,-72,wide,988,135,menu(wide,135,1))
    local groups = list(p,frame,"ChapterList",wide+(edge-wide)/2-1024,-72,edge-wide,988,135,menu(edge-wide,135,2))
    local entries = list(p,frame,"StoryList",1024-side/2,65,side,600,103,menu(side,103,3))
    local function selectEntry(row,scrollTo)
        p.row = row
        entries.select(row,scrollTo)
        local info = row and playback(row)
        showPicture(p,info and row[19] or "")
        title.text = info and lang(row[7]) or (row and "尚未解锁" or "暂无回放")
        detail.text = info and lang(row[3]) or (row and "达到原剧情解锁条件后可回放" or "可在经典列表中查看其他章节")
        local count = info and #split(row[4],",") or 0
        for j=1,count do
            if not partButtons[j] then
                local node = rect(parts,"Part"..j,0,0,150,176)
                listen(p,node,function() playPart(p,p.row,j) end)
                picture(node,"Play","新图鉴_播放",0,22,105,105)
                text(node,"textPart","片段 "..j,0,-59,148,46,28)
                partButtons[j] = node
            end
            partButtons[j].anchoredPosition = U.Vector2((j-(count+1)/2)*160,0)
        end
        for j,node in ipairs(partButtons) do active(node,j <= count) end
    end
    p.select = selectEntry
    p.finish = function() restoreReplay(p) end
    local function selectGroup(group)
        groups.select(group)
        entries.set(group and group.rows or {},function(row) selectEntry(row) end)
        selectEntry(entries.rows[1])
    end
    local function selectChapter(chapter)
        chapters.select(chapter)
        groups.set(chapter and acts(chapter) or {},selectGroup)
        selectGroup(groups.rows[1])
    end
    local main,festival
    local function switch(fes)
        tint(main,fes and WHITE or GOLD)
        tint(festival,fes and GOLD or WHITE)
        local rows = ordered(5186,9,function(r)
            return r[8] == 0 and ((fes and r[5] == 3) or (not fes and (r[5] == 1 or r[5] == 2)))
        end)
        chapters.set(rows,selectChapter)
        selectChapter(rows[1])
    end
    local function step(delta)
        for i,r in ipairs(entries.rows) do
            if r == p.row and entries.rows[i+delta] then selectEntry(entries.rows[i+delta],i+delta) return end
        end
    end
    button(p,frame,"Btn_Prev",nil,-495,-288,57,64,function() step(-1) end,"新图鉴_三角").localScale = U.Vector3(-1,1,1)
    button(p,frame,"Btn_Next",nil,949,-288,57,64,function() step(1) end,"新图鉴_三角")
    main = tab(p,frame,"Btn_MainEvent","主线",545,function() switch(false) end)
    festival = tab(p,frame,"Btn_FesEvent","节日",677,function() switch(true) end)
    tab(p,frame,"Btn_Fetter","往事",809,function() CS.FetterListController.Open() end)
    local memories = rect(frame,"Memories",770,311,480,80)
    tab(p,frame,"Btn_SkinStory","回忆",941,function() active(memories,not memories.gameObject.activeSelf) end)
    button(p,memories,"Memoir","心智升级",-115,0,216,74,function() CS.CafeGunMemoirListController.Open() end)
    button(p,memories,"Skins","装扮回忆",115,0,216,74,function() CS.DormMemoriesListController.OpenSkinMemory() end)
    memories:SetAsLastSibling()
    active(memories,false)
    button(p,frame,"ClassicList","经典列表",-407,495,212,76,function()
        openNative(s,"OpenPlayBack","playBackButton")
    end)
    nav(s,p,frame)
    switch(false)
end

art = function(s)
    local p = page(s,"ArtCollection")
    local frame = p.frame
    local dims = data.layout.Art["/ArtCollection/Frame/CGList/CGScroll/Layout/CGItem"]
    local big = raw(p.root,"Img_CG",0,0,2048,896)
    p.images[1] = big
    frame:SetAsLastSibling()
    picture(frame,"Panel","新图鉴_栏1",-872,0,304,1152)
    picture(frame,"Shade","新图鉴_上下压暗",0,-372,2048,408)
    local name = text(frame,"Text_Name","",209,-309,1180,83,49,SERIF)
    local detail = text(frame,"Text_Detail","",209,-429,1290,141,33)
    local message = text(frame,"Hint","",136,410,1032,93,32,REGULAR,GOLD)
    local rows = ordered(5250,4)
    local gallery = list(p,frame,"CGScroll",-792,-74,dims[9],985,dims[10],function(slot,row,selected)
        if not slot.tx then
            picture(slot.rt,"Frame","新图鉴_CG框",0,0,410,216)
            slot.preview = raw(slot.rt,"Thumbnail",-18,0,338,182)
            slot.selected = picture(slot.rt,"Selected","新图鉴_选中态",0,0,410,216)
            slot.lock = picture(slot.rt,"Locked","新图鉴_锁定",0,0,410,216)
            slot.tx = text(slot.rt,"Text_Name","",0,0,296,121,35,SERIF)
            slot.order = text(slot.rt,"Order","",0,-65,210,37,25,NUMBER)
        end
        local pass = unlocked(row[6])
        -- Only the selected cell borrows the displayed image, never load a second HD texture.
        local preview = selected and pass and p.texture ~= nil
        slot.preview.texture = preview and p.texture or nil
        slot.preview.enabled = preview
        if preview then
            slot.preview.uvRect = big.uvRect
            p.preview = slot.preview
        end
        slot.tx.text = preview and "" or lang(row[2])
        slot.order.text = preview and "" or string.format("CG  /  %03d",row[5])
        active(slot.selected.rectTransform,selected)
        active(slot.lock.rectTransform,not pass)
    end)
    local eye
    local function selectCG(row)
        local pass = unlocked(row[6])
        p.row = row
        message.text = ""
        name.text = lang(row[2])
        detail.text = pass and lang(row[3]) or condition(row[6])
        showPicture(p,pass and row[4] or "")
        gallery.select(row)
        active(eye,pass)
    end
    local touch = rect(p.root,"RestoreUI",0,0,8000,5000)
    listen(p,touch,function()
        active(touch,false)
        active(frame,true)
        if not unlocked(p.row[6]) then selectCG(p.row) end
    end)
    active(touch,false)
    eye = button(p,frame,"Btn_HideUI",nil,921,-364,104,85,function()
        if not unlocked(p.row[6]) then selectCG(p.row) return end
        active(frame,false)
        active(touch,true)
    end,"新图鉴_眼睛")
    tint(tab(p,frame,"Btn_CG","CG",635,function() selectCG(p.row) end),GOLD)
    tab(p,frame,"Btn_Comic","漫画",780,function() CS.DormMemoriesListController.OpenComic() end)
    tab(p,frame,"Btn_PV","PV",926,function()
        message.text = "离线版无本地高清片源，暂不可播放。不会扣费。"
    end)
    nav(s,p,frame)
    gallery.set(rows,selectCG)
    selectCG(rows[1])
end

local function clock(seconds)
    local n = math.floor(seconds)
    return string.format("%02d:%02d",math.floor(n/60),n%60)
end

local function stopped(src)
    local status = tostring(src.status)
    return status == "Stop" or status == "Stopped" or status == "PlayEnd" or status == "Error"
end

local function originalTrack(src)
    local audio = CS.CommonAudioController
    local cue = src.cueName
    local key = audio.CurrentBGM
    local original = {src=src,cue=cue,paused=src:IsPaused(),scene=CS.Utility.loadedLevelName,
                      stopped=stopped(src) or not cue or cue == ""}
    if original.stopped then return original end
    if key and data.cues[key] == cue then
        original.key = key
    else
        -- Only reverse an unambiguous AudioTemplate pair. A cue is not a logical key.
        for logic,name in pairs(data.cues) do
            if cue == name then
                if original.key then original.key = nil break end
                original.key = logic
            end
        end
    end
    return original
end

local function owns(p)
    local orig = p.original
    return p.playing and CS.CommonAudioController.Instance.bgmSource == orig.src
        and orig.src.cueName == data.cues[p.playing[3]]
end

local function restoreAudio(p)
    local orig = p.original
    if not owns(p) then return end
    p.playing = nil
    if orig.scene ~= CS.Utility.loadedLevelName then
        -- The old cue is still ours, but the next scene chooses its own background.
        orig.src:Stop()
    elseif orig.stopped then
        orig.src:Stop()
    else
        CS.CommonAudioController.PlayBGM(orig.key)
        if orig.src.cueName == orig.cue then orig.src:Pause(orig.paused) end
    end
end

music = function(s)
    local p = page(s,"MusicCollection")
    local audio = CS.CommonAudioController
    local src = audio.Instance.bgmSource
    p.original = originalTrack(src)
    p.finish = function() restoreAudio(p) end
    local frame = p.frame
    local layout = data.layout.Music
    local geom = layout["/MusicCollection/Main/Frame/Img_Record"]
    local size = layout["/MusicCollection/Main/Frame/MusicList/MusicScroll/Layout/MusicItem"]
    local back = raw(frame,"Cover",0,0,2048,1060)
    tint(back,{0.4,0.4,0.4,0.65})
    p.images[1] = back
    local record = rect(frame,"Img_Record",geom[7],geom[8],geom[9],geom[10])
    image(record,"新图鉴_黑胶1")
    local mask = rect(record,"LabelMask",0,0,geom[9],geom[10])
    image(mask,"新图鉴_黑胶2")
    mask.gameObject:AddComponent(typeof(U.UI.Mask)).showMaskGraphic = false
    p.images[2] = raw(mask,"Label",0,0,geom[9],geom[10])
    picture(frame,"Left","新图鉴_列表底",-707,0,634,1152)
    picture(frame,"Bottom","新图鉴_压暗",0,-356,2048,440)
    local title = text(frame,"Title","",274,-209,1260,80,48,SERIF)
    local description = text(frame,"Description","",274,-290,1210,73,30)
    local hint = text(frame,"Status","",294,505,1220,76,32,REGULAR,GOLD)
    local time = text(frame,"Text_RemainingTime","",800,-356,300,60,34,NUMBER)
    picture(frame,"ProgressBarBG","新图鉴_进度2",0,-396,1832,13)
    local bar = picture(frame,"ProgressBar","新图鉴_进度1",0,-396,1832,13)
    bar.type = U.UI.Image.Type.Filled
    bar.fillMethod = U.UI.Image.FillMethod.Horizontal
    bar.fillOrigin = 0
    local tracks = list(p,frame,"MusicScroll",-707,-8,size[9],748,size[10],function(slot,row,selected)
        if not slot.tx then
            slot.tx = text(slot.rt,"Text_Name","",73,20,464,55,32)
            slot.detail = text(slot.rt,"Text_Detail","",73,-27,459,39,23,"NotoSansHans-DemiLight")
            slot.time = text(slot.rt,"Text_Time","",-241,0,110,56,29,NUMBER)
            slot.lock = picture(slot.rt,"Locked","新图鉴_锁",-241,0,27,35)
            slot.play = rect(slot.rt,"PlayingDeco",-241,0,90,90)
            local base = "/MusicCollection/Main/Frame/MusicList/MusicScroll/Layout/MusicItem/PlayingDeco/Img_Deco"
            for j=1,4 do
                local g = layout[base .. (j == 1 and "" or "["..j.."]")]
                picture(slot.play,"Beat"..j,"新图鉴_播放中",g[7],g[8]+g[10]/2,g[9],g[10])
            end
        end
        local pass,playing = unlocked(row[8]),p.playing == row and not p.paused
        slot.tx.text,slot.detail.text = lang(row[4]),lang(row[5])
        tint(slot.tx,selected and GOLD or WHITE)
        active(slot.lock.rectTransform,not pass)
        active(slot.play,playing and pass)
        slot.time.text = clock(row[9])
        slot.time.enabled = pass and not playing
    end)
    local play,pause
    local function refresh()
        local running = p.playing and not p.paused
        active(play,not running)
        active(pause,not not running)
        tracks.refresh(true)
    end
    local function display(row)
        p.row = row
        title.text = lang(row[4])
        description.text = lang(row[5])
        showPicture(p,row[6])
        tracks.select(row)
    end
    local function progress()
        local row = p.playing or p.row
        local n = math.min(row[9],p.elapsed or 0)
        bar.fillAmount = n/row[9]
        time.text = clock(n) .. " / " .. clock(row[9])
        record.localEulerAngles = U.Vector3(0,0,-(n*42)%360)
    end
    local function start(row,i)
        if not unlocked(row[8]) then hint.text = condition(row[8]) return end
        local orig = p.original
        if not orig.stopped and not orig.key then hint.text = "当前背景音乐无法安全恢复，暂不可试听" return end
        if orig.scene ~= CS.Utility.loadedLevelName or audio.Instance.bgmSource ~= src
            or (p.playing and not owns(p)) or (not p.playing and src.cueName ~= orig.cue) then
            hint.text = "背景音乐已切换，请重新进入音乐集"
            return
        end
        local key = row[3]
        if not data.cues[key] then hint.text = "本地曲目不可用" return end
        if p.playing ~= row or stopped(src) then
            local ok = safe("preview",audio.PlayBGM,key)
            if src.cueName == data.cues[key] then
                p.playing,p.elapsed = row,0
            end
            if not ok or not owns(p) or p.playing ~= row or stopped(src) then
                if p.playing == row then restoreAudio(p) end
                hint.text = "未能开始播放"
                refresh()
                return
            end
        end
        src:Pause(false)
        p.paused,p.last = false,U.Time.unscaledTime
        hint.text = ""
        display(row)
        if i then tracks.select(row,i) end
        progress()
        refresh()
    end
    local function move(delta)
        local index
        for i,r in ipairs(tracks.rows) do if r == p.row then index = i break end end
        for j=1,#tracks.rows do
            local i = ((index or (delta > 0 and 0 or 1))-1+j*delta)%#tracks.rows+1
            local r = tracks.rows[i]
            if unlocked(r[8]) then start(r,i) return end
        end
        hint.text = "当前分类暂无已解锁曲目"
    end
    p.update = function()
        if not p.playing then return end
        if not owns(p) or p.original.scene ~= CS.Utility.loadedLevelName then
            home(s)
            return
        end
        if stopped(src) or not unlocked(p.playing[8]) then
            hint.text = stopped(src) and "播放已停止" or "曲目尚未解锁"
            restoreAudio(p)
            refresh()
            return
        end
        local now = U.Time.unscaledTime
        local paused = src:IsPaused()
        if not p.paused and not paused then
            p.elapsed = p.elapsed + math.max(0,now-p.last)
            if p.elapsed >= p.playing[9] then p.elapsed = p.elapsed % p.playing[9] end
        end
        p.last = now
        if p.paused ~= paused then p.paused = paused refresh() end
        progress()
    end
    play = button(p,frame,"Btn_Play",nil,0,-488,97,97,function() start(p.row) end,"新图鉴_播放 1")
    pause = button(p,frame,"Btn_Pause",nil,0,-488,97,97,function()
        if owns(p) then
            p.update()
            if s.page == p and owns(p) then
                src:Pause(true)
                p.paused = true
                refresh()
            end
        end
    end,"新图鉴_暂停")
    button(p,frame,"Btn_Prev",nil,-238,-488,65,71,function() move(-1) end,"新图鉴_下一个").localScale = U.Vector3(-1,1,1)
    button(p,frame,"Btn_Next",nil,238,-488,65,71,function() move(1) end,"新图鉴_下一个")
    local filters = {}
    local function filter(category)
        for j,bg in pairs(filters) do tint(bg,j == category and {0.56,0.39,0.11,1} or INK) end
        local rows = ordered(5251,6,function(r) return category == 0 or r[2] == category end)
        tracks.set(rows,function(row) start(row) end)
        hint.text = ""
        if not p.playing then
            local initial
            for _,r in ipairs(rows) do if unlocked(r[8]) then initial = r break end end
            if initial then display(initial)
            else
                p.row = rows[1]
                title.text,description.text = lang(p.row[4]),condition(p.row[8])
                showPicture(p,"")
            end
        else tracks.select(p.playing) end
        progress()
        refresh()
    end
    for j,name in ipairs({"全部","常规","特别与片尾"}) do
        local _,bg = button(p,frame,"Filter"..(j-1),name,-932+(j-1)*211,400,j==3 and 234 or 176,60,
            function() filter(j-1) end)
        filters[j-1] = bg
    end
    nav(s,p,frame)
    filter(0)
end

-- The 506 sidebar remains authoritative for visibility, the selected toggle and guide paths.
local routes = {
    Gun={"OpenCharacterPanel","characterButton"}, GunSP={"OpenCharacterAdditionalPanel","spCharacterButton"},
    Equipment={"OpenEquipPanel","equipButton"}, EquipmentSP={"OpenEquipAdditional","equipAdditionButton"},
    Fairy={"OpenFairyList","fairyButton"}, FairySP={"OpenFairyAdditionalPanel","spFairyButton"},
    Enemy={"OpenEnemyPanel","enemyButton",false}, EnemySP={"OpenEnemyPanel","enemyButton",true},
    Squad={"OpenSquadList","squadButton"}, Vehicle={"OpenVehicleList","vehicleListBtn"},
    VehicleComponent={"OpenVehicleComponent","vehicleComponentBtn"}, VehicleSkin={"OpenVehicleSkinList","vehicleSkinBtn"},
    Organization={"OnOrgMapBtnClicked","btnOrgMap"}, Achievement={"OpenAchievement","achievementButton"},
    Furniture={"OpenFuPanel","fuButton"}, Medal={"OpenMedal","medalButton"},
}

local function gate(s,prop)
    local b = s.owner[prop]
    return alive(b) and b.gameObject.activeSelf and b.interactable
end

local function sync(s)
    local badge = s.owner.btnOrgMap.transform:Find("Img_RewardAvailable")
    active(s.notice,gate(s,"btnOrgMap") and alive(badge) and badge.gameObject.activeSelf)
    for _,entry in ipairs(s.buttons) do
        entry.btn.interactable = not entry.gate or gate(s,entry.gate)
        active(entry.lock,not entry.btn.interactable)
    end
end

local function original(s)
    for rt,was in pairs(s.hidden) do active(rt,was) end
    s.hidden = {}
end

local function clearEnemy(s)
    if s.special == nil then return end
    s.special = nil
    local ctrl = s.owner._illustratedBookEnemyListController
    if alive(ctrl) then
        if s.capture ~= nil then ctrl.checkCapture = s.capture end
        if ctrl.gameObject.activeInHierarchy then ctrl:CreateCharacterList(false) end
    end
    s.capture = nil
end

classic = function(s)
    leavePage(s)
    active(s.home,false)
    active(s.classic,false)
    original(s)
    s.mode,s.modal = "classic",nil
    active(s.returnHome,true)
    clearEnemy(s)
end

home = function(s)
    leavePage(s)
    original(s)
    clearEnemy(s)
    fit(s.root)
    s.root:SetAsLastSibling()
    sync(s)
    for _,path in ipairs({"Main","Left","Top/ExternLayout"}) do
        local rt = assert(s.owner.transform:Find(path),path)
        s.hidden[rt] = rt.gameObject.activeSelf
        active(rt,false)
    end
    active(s.returnHome,false)
    active(s.home,true)
    active(s.classic,true)
    s.mode,s.modal = "home",nil
end

openNative = function(s,method,prop,special)
    if not gate(s,prop) then sync(s) return end
    classic(s)
    local owner = s.owner
    s.mode = "native"
    if method == "OpenMedal" or method == "OnOrgMapBtnClicked" then
        s.modal = method
        owner[method](owner)
        return
    end
    if method == "OpenEnemyPanel" then
        local enemy = owner.illustratedBookEnemyListController
        s.capture,s.special = enemy.checkCapture,special
        enemy.checkCapture = false
    end
    local toggle = owner[prop]
    -- Let the stock ToggleGroup switch its page once. Reopening the already selected
    -- toggle needs the explicit method, since setting isOn=true again raises no event.
    if toggle.isOn then owner[method](owner,true) else toggle.isOn = true end
end

local function enter(s,key)
    if s.mode ~= "home" then return end
    s.modal = nil
    if routes[key] then
        openNative(s,table.unpack(routes[key]))
    else
        s.mode = "page"
        active(s.classic,false)
        if key == "Story" then story(s)
        elseif key == "Art" then art(s)
        elseif key == "Music" then music(s)
        else error("unknown entry") end
    end
end

local function entrance(s)
    local nodes,keys = {},{}
    for i,row in ipairs(data.layout.Entrance) do
        local parent,name,kind,g,key,val,color,value,on = table.unpack(row)
        local rt = rect(nodes[parent] or s.root,name,g[7],g[8],g[9],g[10])
        nodes[i] = rt
        rt.anchorMin,rt.anchorMax,rt.pivot = U.Vector2(g[1],g[2]),U.Vector2(g[3],g[4]),U.Vector2(g[5],g[6])
        rt.sizeDelta,rt.anchoredPosition = U.Vector2(g[9],g[10]),U.Vector2(g[7],g[8])
        rt.localScale = U.Vector3(g[11],g[12],1)
        rt.localRotation = U.Quaternion(g[13],g[14],g[15],g[16])
        if parent == 0 then s.home = rt end
        if name == "Notice" then s.notice = rt end
        if kind == "text" then
            label(rt,value,val,key,color)
        elseif kind == "image" then
            local im = image(rt,key,color)
            if val == 1 then im.type = U.UI.Image.Type.Sliced end
        elseif kind == "button" then
            local id = rt.parent.name == "Organization" and "Organization" or name:sub(5)
            assert(not keys[id] and (routes[id] or id == "Story" or id == "Art" or id == "Music"),id)
            keys[id] = true
            local btn = listen(s,rt,function() enter(s,id) end)
            local lock = picture(rt,"Unavailable","新图鉴_锁",0,0,32,42)
            local prop = routes[id] and routes[id][2] or (id == "Story" and "playBackButton" or nil)
            s.buttons[#s.buttons+1] = {btn=btn,gate=prop,lock=lock.rectTransform}
        end
        active(rt,on)
    end
    assert(#s.buttons == 19 and s.notice,"entrance")
    for _,entry in ipairs(s.buttons) do entry.lock:SetAsLastSibling() end
    s.classic = button(s,s.root,"Classic","切换经典模式",808,491,300,72,function() classic(s) end)
    s.returnHome = button(s,s.root,"Overview","图鉴总览",472,503,194,64,function() home(s) end)
end

dispose = function(s)
    if not s or s.dead then return end
    s.dead = true
    if view == s then view = nil end
    safe("leave",leavePage,s)
    safe("legacy",original,s)
    safe("enemy",clearEnemy,s)
    detach(s)
    safe("destroy",destroy,s.root)
    s.cache = {}
end

fallback = function(s)
    -- Keep only a short diagnostic. Do not print paths, asset contents or account data.
    print("[GF0158] classic fallback (" .. (s.mode or "init") .. ")")
    safe("hide",active,s.root,false)
    dispose(s)
end

local function mount(owner)
    if view and view.owner ~= owner then dispose(view) end
    if view then
        if view.modal then view.modal = nil home(view)
        elseif view.page then fit(view.root)
        elseif view.mode == "home" then home(view) end
        return
    end
    if CS.CommonController.sceneJumpType == 11 then return end -- native direct story jump
    local s = {owner=owner,hidden={},listeners={},buttons={},cache={}}
    view = s
    run(s,function()
        data = assert(util.GF0158Data,"no table")
        assert(data.schema == 1 and #data.tables[5090] == 375,"wrong data")
        enemyFlags = {}
        for _,r in ipairs(data.tables[5090]) do enemyFlags[r[1]] = r[27] == 1 end
        s.sceneRoot = owner.transform.root:GetInstanceID()
        s.root = rect(owner.transform,"GF0158",0,0,2048,1152)
        active(s.root,false)
        entrance(s)
        home(s)
        active(s.root,true)
    end)
end

local function shown(self)
    local ok = safe("mount",mount,self)
    if not ok and view then fallback(view) end
end

local function installBook()
    xlua.private_accessible(CS.ResManager)
    xlua.private_accessible(CS.ResCenter)
    xlua.private_accessible(CS.IllustratedBookPlayAVGButtonController)
    xlua.private_accessible(CS.IllustratedBookCGPlayBackController)
    hook(CS.CleanUGUIRes,"OnDestroy",function(self)
        local s = view
        if s then
            safe("scene exit",function()
                if not alive(s.owner) or self.transform.root:GetInstanceID() == s.sceneRoot then dispose(s) end
            end)
        end
        self:OnDestroy()
    end)
    hook(CS.IllustratedBookEnemyListController,"EnemyFilter",function(self,info,capture)
        if not self:EnemyFilter(info,capture) then return false end
        local s = view
        if not s or capture or s.special == nil or self ~= s.owner._illustratedBookEnemyListController then
            return true
        end
        local e = info and info.enemyInfo
        return e ~= nil and enemyFlags[e.sub_id] == s.special
    end)
    hook(CS.HomeMedalController,"OnCloseBtn",function(self)
        self:OnCloseBtn()
        local s = view
        if s and s.modal == "OpenMedal" then run(s,home,s) end
    end)
    hook(Book,"UpdateOrgMapStatus",function(self,gun,fairy)
        self:UpdateOrgMapStatus(gun,fairy)
        local s = view
        if s and self == s.owner and s.mode == "home" then run(s,sync,s) end
    end)
    hook(Book,"CloseAllPanel",function(self,index)
        self:CloseAllPanel(index)
        local s = view
        if not s or s.owner ~= self then return end
        run(s,function()
            if index <= 0 and s.mode ~= "classic" then home(s)
            elseif index > 0 and (s.mode == "home" or s.mode == "page") then classic(s)
            elseif index ~= 7 then clearEnemy(s) end
        end)
    end)
    hook(Book,"ShowUI",function(self)
        self:ShowUI()
        shown(self)
    end)
    hook(Book,"Start",function(self)
        self:Start()
        shown(self)
    end)
end

-- Compatible subset of 3080/3081. Hold mission context only for a real book replay.
local function creditsContext()
    local instance = Book.Instance
    if not alive(instance) or not instance.gameObject.activeInHierarchy then return end
    local p = view and view.page
    if p and not p.replay then return end
    local id = CS.IllustratedBookCGPlayBackController.currentSelectedMissionId
    if not id or id <= 0 or (p and p.replay.id ~= id) then return end
    local selected = CS.GameData.listMissionInfo:GetDataById(id)
    if selected then
        if p then p.replay.applied = selected end
        CS.GameData.currentSelectedMissionInfo = selected
    end
end

-- Keep Credits2 line wrappers alive until the corresponding player is destroyed.
local names = {}
local function installCredits()
    hook(CS.AVGCreditsController,"Start",function(self)
        safe("credits start",creditsContext)
        self:Start()
    end)
    hook(CS.RequestCredits,"Request",function(self)
        safe("credits request",creditsContext)
        self:Request()
    end)
    hook(CS.AVGController,"WriteEffectToLineData",function(self,effect,line,tag1,tag2,id,kind,delay)
        self:WriteEffectToLineData(effect,line,tag1,tag2,id,kind,delay)
        safe("credits line",function()
            if line and kind == CS.AVGEffectType.Credits2 then
                names[self] = names[self] or {}
                names[self][line] = self.avgCreditsName
            end
        end)
    end)
    hook(CS.AVGController,"PlayOneLine",function(self)
        safe("credits name",function()
            local line = self.currentNode and self.currentNode.Value
            local lines = names[self]
            if line and lines and lines[line] then self.avgCreditsName = lines[line] end
        end)
        self:PlayOneLine()
    end)
    hook(CS.AVGController,"OnDestroy",function(self)
        names[self] = nil
        self:OnDestroy()
        local s = view
        local p = s and s.page
        if p and p.replay then
            run(s,function()
                restoreReplay(p)
                if p.row then p.select(p.row) end
            end)
        end
    end)
end

local function ensure(go,cls)
    return go:GetComponent(typeof(cls)) or go:AddComponent(typeof(cls))
end

local function roll(self)
    local tx = self.textRewardExtra
    if not alive(tx) then return end
    local rt = tx.rectTransform
    safe("stop text tween",function() rt:DOKill() end)
    local fitText = ensure(tx.gameObject,U.UI.ContentSizeFitter)
    local rolling = ensure(rt.parent.gameObject,CS.RollingText)
    self.scrollSequence = -1
    rt.pivot = U.Vector2(0,0.5)
    fitText.horizontalFit = U.UI.ContentSizeFitter.FitMode.PreferredSize
    rolling:SetText(tx.text)
end

safe("book hooks",installBook)
safe("credits hooks",installCredits)
safe("reward hook",hook,CS.IllustratedBookAchievementItemController,"Init",function(self,info,more)
    self:Init(info,more)
    safe("reward scroll",roll,self)
end)
safe("skin hook",hook,CS.GunStateSkinPageController,"InitUIElements",function(self)
    self:InitUIElements()
    safe("skin raycast",function()
        local rt = self.btnWearBig.transform:Find("Img_WearBG")
        if alive(rt) then
            local bg = rt:GetComponent(typeof(CS.ExImage))
            if alive(bg) then bg.raycastTarget = true end
        end
    end)
end)
