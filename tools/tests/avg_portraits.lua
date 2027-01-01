-- 506 warehouse controls. Use the same CS objects and installed callbacks as the
-- other three patches. Never let a mock recover a gun or mutate its health.
local function damage(H)
    local samples=H.samples
    H.recover,H.network,H.lifeWrites,H.bounds,H.wrongButton,H.wrongType,H.legacy=0,0,0,0,0,0,0
    local function obj(name)
        return {name=name,Equals=function(self,v) return self==v or (v==nil and self.destroyed==true) end}
    end
    local function array(n,prefix,missing)
        local a={}
        for i=0,n-1 do if i~=missing then a[i]=obj(prefix..i) end end
        return setmetatable({Length=n},{__index=function(t,i)
            if math.type(i)~="integer" or i<0 or i>=n then
                H.bounds=H.bounds+1; error('oob '..prefix..':'..tostring(i)..'/'..n)
            end
            return a[i]
        end})
    end
    local function art(live,hurt)
        local p=obj("controller")
        p.isLive2D=live;p.ConfigHexie=false;p.n=0
        if live then
            p.mode=hurt and 1 or 0;p.isHurt=hurt;p.mLive2DData={fitGun=2,showDLive2d=true}
            p.model=obj('model')
            function p:GetCurrLive2DType() return self.mode end
            function p:GetCurrLive2D() return self.model end
        else
            p.hurt=hurt;p.arrPic=array(2,"sprite");p.arrAlphaPic=array(2,"alpha")
            p.imagePic=obj('image');p.imagePic.sprite=p.arrPic[hurt and 1 or 0]
        end
        function p:SwitchDamaged(request,image,force)
            assert(type(request)=='boolean' and image==nil and force==false)
            self.n=self.n+1
            local actual=request and not self.deny and not self.ConfigHexie
            if self.isLive2D then
                self.isHurt=actual
                if not self.modelFail then self.mode=actual and 1 or 0 end
            else
                self.hurt=actual
                self.imagePic.sprite=self.arrPic[actual and 1 or 0]
                self.alpha=self.arrAlphaPic[actual and 1 or 0]
            end
        end
        return p
    end
    local function gun(hurt)
        local fields={isDamaged=hurt,life=hurt and 5 or 100}
        return setmetatable({},{__index=fields,__newindex=function() H.lifeWrites=H.lifeWrites+1;error('gun write') end})
    end
    local function button(page,live)
        local b={activeSelf=false,activeInHierarchy=false,sets=0}
        function b:SetActive(on)
            assert(type(on)=='boolean')
            if on and not page.nativeLoading and (not page.picController or live~=page.picController.isLive2D) then
                H.wrongButton=H.wrongButton+1
            end
            self.sets=self.sets+1;self.activeSelf=on;self.activeInHierarchy=on
        end
        return b
    end
    local function invoke(q,name,...)
        local fn=H.hooks['GunStateController.'..name] or q[name]
        return fn(q,...)
    end
    local function scene(q,n)
        return q.currentLoadLevel==n or (type(q.currentLoadLevel)=='table' and q.currentLoadLevel.value==n)
    end
    local function page(level)
        local q={currentLoadLevel=level,existGun=true,gun=gun(false),DmgPic=false,
            goLeft={activeSelf=true},goLeftRecoverBtn={gameObject={activeSelf=false}},
            currentSelectSkinId=-1,currentShowSkinId=0,owned=true,isSkinPreview=false,
            loads=0,init=0,normal=0,live=0,shadow=0,open=0,close=0}
        q.goButtonSwichPic=button(q,false);q.goLeftSwichPicLive2DBtn=button(q,true)
        setmetatable(q,{__index=function(_,k)
            if k=='btnSwitchGunDamage' then H.legacy=H.legacy+1;error('obsolete') end
            if k=='goButtonSwichPicLive2D' then H.wrongType=H.wrongType+1;error('not a 506 field') end
        end})
        function q:Equals(v) return self==v end
        function q:InitUIElements() self.init=self.init+1 end
        function q:IsExistCurrentSelectSkin() if self.brokenSkin then error('skin lookup') end return self.owned end
        function q:LoadPic(change)
            self.loads=self.loads+1;self.change=change
            if self.loadFail then error('fixture native failure before post-hook') end
            self.nativeLoading=true
            self.picController=self.next
            local p=self.picController
            if scene(self,4) then
                self.goButtonSwichPic:SetActive(not p.isLive2D)
                self.goLeftSwichPicLive2DBtn:SetActive(p.isLive2D)
                if not p.isLive2D then self.DmgPic=false end
            end
            -- Model the postcondition of the original native load. Fault fixtures may
            -- discard arrays AFTER loading. No fixture simulates an index into a nil array here.
            if p and not p.isLive2D and p.arrAlphaPic then
                local i=self.gun and self.gun.isDamaged and 1 or 0
                if i<p.arrAlphaPic.Length then self.echelonShadowTexture=p.arrAlphaPic[i] end
            end
            self.goLeftRecoverBtn.gameObject.activeSelf=self.recovery==true
            if self.recovery then self.goLeftSwichPicLive2DBtn:SetActive(p.isLive2D) end
            if self.afterNative then self.afterNative(self,p) end
            self.nativeLoading=false
        end
        function q:OnClickPic()
            self.open=self.open+1
            if not self.goLeft.activeSelf then return invoke(self,'OnClickReturn') end
            self.goLeft.activeSelf=false
        end
        function q:OnClickReturn() self.close=self.close+1;self.goLeft.activeSelf=true end
        function q:GunRecover() H.recover=H.recover+1 end
        function q:RequestGunDamage() H.network=H.network+1 end
        function q:RequestRecoverGun() H.network=H.network+1 end
        function q:ChangeGunCampsShadow() self.shadow=self.shadow+1;self.material=self.echelonShadowTexture end
        function q:SwichPic(clip)
            self.normal=self.normal+1;self.clip=clip
            local p=self.picController
            if p.isLive2D then return end
            self.DmgPic=not self.DmgPic
            p:SwitchDamaged(self.DmgPic,nil,false)
            self.echelonShadowTexture=p.arrAlphaPic[self.DmgPic and 1 or 0]
            self:ChangeGunCampsShadow()
        end
        function q:SwichPicLive2D()
            self.live=self.live+1
            if not self.picController.isLive2D then
                if self.absent then self:GunRecover() end
                return
            end
            self.DmgPic=not self.DmgPic
            self.picController:SwitchDamaged(self.DmgPic,nil,false)
        end
        invoke(q,'InitUIElements');assert(q.init==1)
        return q
    end
    local function loadPic(q,p,change)
        q.next=p
        local n=q.loads
        invoke(q,'LoadPic',change)
        assert(q.loads==n+1 and q.change==change,'native load count/args')
    end
    local function state(q,a,b)
        assert(q.goButtonSwichPic.activeSelf==a and q.goLeftSwichPicLive2DBtn.activeSelf==b,
            'wanted '..tostring(a)..'/'..tostring(b)..', got '..tostring(q.goButtonSwichPic.activeSelf)..'/'..tostring(q.goLeftSwichPicLive2DBtn.activeSelf))
    end
    local function click(q,live)
        if live then invoke(q,'SwichPicLive2D') else invoke(q,'SwichPic',2) end
    end
    local function check(q,p,hurt)
        state(q,not p.isLive2D,p.isLive2D)
        assert(q.DmgPic==hurt,'DmgPic')
        if p.isLive2D then
            assert(p.mode==(hurt and 1 or 0) and p.isHurt==hurt)
        else
            local i=hurt and 1 or 0
            assert(p.hurt==hurt and p.imagePic.sprite==p.arrPic[i])
            assert(q.echelonShadowTexture==p.arrAlphaPic[i],'shadow')
            if p.n>0 then assert(q.material==p.arrAlphaPic[i] and q.clip==2) end
        end
    end
    local function start(q,live,hurt,change)
        local p=art(live,hurt);q.gun=gun(hurt);q.DmgPic=not hurt
        loadPic(q,p,change);check(q,p,hurt);return p
    end
    local function both(q) q.absent=true;click(q,false);click(q,true) end
    local function disabled(q,p)
        state(q,false,false)
        local n=p and p.n
        both(q);state(q,false,false)
        assert(not p or n==p.n)
    end

    -- The host carries only the saved text across fresh VM instances.
    local function preferences()
        local phase=H.phase
        local function selectGun(id,gid,skin,live,hurt,prepare,level)
            local q=page(level or 5)
            local p=art(live,hurt)
            q.gunInfo={id=gid}
            q.currentShowSkinId=skin
            q.currentSelectSkinId=skin or -1
            local fields={id=id,info=q.gunInfo,currentSkinId=skin,isDamaged=hurt,life=hurt and 5 or 100}
            q.gun=setmetatable({},{__index=fields,__newindex=function() H.lifeWrites=H.lifeWrites+1;error("gun write") end})
            if prepare then prepare(p,q) end
            loadPic(q,p,false)
            assert(fields.life==(hurt and 5 or 100))
            return q,p
        end
        local function shows(q,p,expect)
            assert(q.DmgPic==expect and (p.isLive2D and p.mode==(expect and 1 or 0) or
                        not p.isLive2D and p.hurt==expect and p.imagePic.sprite==p.arrPic[expect and 1 or 0]
                        and q.echelonShadowTexture==p.arrAlphaPic[expect and 1 or 0]),"preference not applied")
        end
        local function get(id,live,hurt,expected,skin)
            local q,p=selectGun(id,1,skin or 301,live,hurt)
            shows(q,p,expected)
            return q,p
        end
        local function times(writes)
            assert(H.prefs.writes==writes,phase.." writes "..H.prefs.writes)
        end
        local big=9007199254740993
        if phase=='temporary' then
            for _,live in ipairs({false,true}) do
                for _,hurt in ipairs({false,true}) do
                    local q,p=get(big,live,hurt,hurt)
                    click(q,live);shows(q,p,not hurt)
                    invoke(q,"OnClickPic");invoke(q,"OnClickReturn");shows(q,p,not hurt)
                    get(big+1,live,false,false)
                    get(big,live,hurt,hurt)
                    get(big,live,hurt,hurt,2105)
                end
            end
            for _,row in ipairs(H.models) do
                local a,b=selectGun(18,row.gid,row.skin,true,false)
                shows(a,b,false);assert(b.n==0)
                click(a,true);shows(a,b,true)
                a,b=selectGun(18,row.gid,row.skin,true,false)
                shows(a,b,false);assert(b.n==0)
            end
            times(0);assert(#H.models==179 and H.prefs.reads==0)
        elseif phase=='save' then
            local q,p=get(big,false,false,false)
            times(0);click(q,false);shows(q,p,true);times(1)
            invoke(q,"OnClickPic");invoke(q,"OnClickReturn");shows(q,p,true)
            get(big+1,false,false,false)
            get(big,false,false,true)
            get(big,false,false,true,2105)
            get(big,true,false,true)
            local b,r=get(17,true,false,false)
            click(b,true);shows(b,r,true);times(2)
            get(17,true,false,true)
            local a,s=selectGun(nil,2,4514,false,false)
            click(a,false);shows(a,s,true);times(3)
            local c,t=selectGun(0,2,4514,false,false);shows(c,t,true)
            c,t=selectGun(nil,2,8406,false,false);shows(c,t,false)
            c,t=selectGun(nil,1,4514,false,false);shows(c,t,false)
            -- Two pages loaded before a tap: repeating the same preference does not dirty the file.
            local u,v=get(18,false,false,false)
            local x,y=get(18,false,false,false)
            click(u,false);click(x,false);shows(u,v,true);shows(x,y,true)
            times(4)
            for j=1,240 do get(j%2==1 and big or big+1,j%3==0,false,j%2==1) end
            times(4)
            assert(H.prefs.reads<=1)
        elseif phase=='reload' then
            local q,p=get(big,false,false,true)
            get(17,true,false,true)
            local a,s=selectGun(nil,2,4514,false,false);shows(a,s,true)
            times(0);click(q,false);shows(q,p,false);times(1)
            get(big,false,true,false)
            get(big,true,true,false)
            local b,r=get(17,true,false,true)
            click(b,true);shows(b,r,false);times(2)
            get(17,true,true,false)
            assert(H.prefs.reads==1)
        elseif phase=='normal' then
            get(big,true,true,false);get(17,false,true,false)
            local q,p=get(18,false,false,true)
            for _,lv in ipairs({1,2,3,4,6,7,8,H.CS.LoadLevel.IllustratedBook}) do
                local a,b=selectGun(18,1,301,false,false,nil,lv)
                assert(not b.hurt and b.n==0)
            end
            for _,live in ipairs({false,true}) do
                local guard=function(p,q) q.recovery=true end
                local a,b=selectGun(18,1,301,live,false,guard)
                disabled(a,b);assert(b.n==0)
                a,b=selectGun(18,1,301,live,false,function(p,q)q.isSkinPreview=true end)
                disabled(a,b)
                a,b=selectGun(18,1,301,live,false,function(p,q)q.owned=false end)
                disabled(a,b)
                a,b=selectGun(18,1,301,live,false,function(p)p.deny=true end)
                assert(b.n==1);shows(a,b,false);disabled(a,b)
                a,b=selectGun(19,1,301,live,false,function(p)p.deny=true end)
                click(a,live);assert(b.n==1);disabled(a,b)
                a,b=selectGun(18,1,301,live,false,function(p)
                    p.arrPic=array(2,"sprite");p.arrAlphaPic=array(2,"alpha",1)
                end)
                assert(b.n==0)
                a,b=selectGun(18,1,301,live,false,function(p)
                    p.arrPic=array(2,"sprite");p.arrAlphaPic=array(2,"alpha")
                end)
                shows(a,b,true)
            end
            local n=0
            for _,row in ipairs(samples) do
                if not row.a[1] and not row.a[2] then
                    local a,b=selectGun(18,1,0,false,false,function(p)p.arrAlphaPic={Length=2} end)
                    disabled(a,b);assert(b.n==0)
                    n=n+1
                end
            end
            assert(n==6)
            assert(#H.models==179)
            for _,row in ipairs(H.models) do
                local a,b=selectGun(18,row.gid,row.skin,true,false)
                shows(a,b,true);assert(b.n==1)
            end
            for _,args in ipairs({{23,0},{127,0},{162,3203},{1,999999}}) do
                local a,b=selectGun(18,args[1],args[2],true,false)
                assert(b.n==0)
            end
            times(0);assert(H.prefs.reads==1)
        elseif phase=='corrupt' then
            local q,p=get(big,false,false,false)
            get(17,true,true,true);times(0)
            click(q,false);shows(q,p,true);times(1)
        elseif phase=='fault' then
            local q,p=get(big,false,false,false)
            click(q,false);shows(q,p,true)
            get(big,false,false,true)
            times(1)
        elseif phase=='isolation' then
            for _,level in ipairs({1,2,3,4,6,7,8}) do
                local q,p=selectGun(18,1,301,false,false,nil,level)
                if level==4 then click(q,false) end
            end
            times(0);assert(H.prefs.reads==0)
        else error(phase) end
        return phase.." R/W="..H.prefs.reads.."/"..H.prefs.writes
    end
    if H.phase then return preferences() end

    -- Check the four toggles, the frozen skin table and native argument forwarding.
    local C=H.CS.ConfigData
    local function reset()
        C.showHurt=false;C.showHurtNORMAL=0;C.showSkinHurt=0;C.showSkinHurtNORMAL=false
    end
    local function enabled()
        assert(C.showHurt==true and C.showHurtNORMAL==1 and C.showSkinHurt==1 and C.showSkinHurtNORMAL==true)
    end
    enabled()
    local configured=0
    C.CheckHexieOpen=function(arg)
        assert(arg==71 and not C.__Hotfix0_CheckHexieOpen)
        configured=configured+1;reset()
        return 45
    end
    assert(H.hooks["ConfigData.CheckHexieOpen"](71)==45 and configured==1)
    enabled()
    reset()
    local ui={}
    function ui:InitUIElements(arg)
        assert(self==ui and arg==17 and not H.CS.GunStateController.__Hotfix0_InitUIElements)
        self.count=(self.count or 0)+1
        return 71,nil,"ok",nil
    end
    local out=table.pack(H.hooks["GunStateController.InitUIElements"](ui,17))
    assert(out.n==4 and out[1]==71 and out[2]==nil and out[3]=="ok" and out[4]==nil and ui.count==1)
    enabled()
    local subject={fallback=0}
    function subject:CheckSkinIdCanShowDamage(sid)
        assert(self==subject and (sid==999998 or sid==999999))
        self.fallback=self.fallback+1
        return sid==999998
    end
    local skin=H.hooks["GunInfo.CheckSkinIdCanShowDamage"]
    assert(#H.pairs==1197)
    for _,pair in ipairs(H.pairs) do
        subject.id=pair[1]
        assert(skin(subject,pair[2])==true)
    end
    assert(subject.fallback==0)
    for _,id in ipairs({2,999999}) do
        subject.id=id
        assert(skin(subject,999999)==false and skin(subject,999998)==true)
    end
    assert(subject.fallback==4)
    -- The native methods delegate back through the current class slot when present.
    -- Pass-through calls must preserve argument identity, multiple results and nils.
    for _,name in ipairs({"SwichPic","SwichPicLive2D","OnClickPic","OnClickReturn","LoadPic"}) do
        local q={currentLoadLevel=4}
        local n=0
        q[name]=function(self,...)
            assert(self==q and not H.CS.GunStateController["__Hotfix0_"..name])
            assert(select("#",...)==2 and (...)==q and select(2,...)==false)
            n=n+1
            return 3,nil,5,nil
        end
        local result=table.pack(invoke(q,name,q,false))
        assert(result.n==4 and result[1]==3 and result[2]==nil and result[3]==5 and result[4]==nil and n==1)
    end

    local counts,order={},{}
    local function test(group,label,fn)
        local ok,err=pcall(fn)
        assert(ok,group..'/'..label..' '..tostring(err))
        if not counts[group] then order[#order+1]=group;counts[group]=0 end
        counts[group]=counts[group]+1
    end

    -- Non-store controls run identically before and after installing the preview.
    for _,level in ipairs({1,2,3,4,6,7,8,H.CS.LoadLevel.IllustratedBook,H.CS.LoadLevel.Dorm}) do
        for _,live in ipairs({false,true}) do
            test('native',tostring(level)..tostring(live),function()
                local q=page(level);local p=art(live,false);loadPic(q,p,false)
                local book=scene(q,4)
                state(q,book and not live,book and live)
                invoke(q,'OnClickPic');invoke(q,'OnClickReturn')
                assert(q.open==1 and q.close==1 and q.goLeft.activeSelf)
                assert(q.goButtonSwichPic.sets==(book and 1 or 0) and q.goLeftSwichPicLive2DBtn.sets==(book and 1 or 0))
                if book then
                    click(q,live);assert(q.DmgPic==true)
                    click(q,live);assert(q.DmgPic==false and p.n==2)
                    assert((live and q.live==2) or (not live and q.normal==2))
                end
            end)
        end
    end
    for _,live in ipairs({false,true}) do
        for _,hurt in ipairs({false,true}) do
            for _,level in ipairs({5,H.CS.LoadLevel.StoreRoom}) do
                test('twoClicks',tostring(live)..tostring(hurt),function()
                    local q=page(level);local p=start(q,live,hurt,false)
                    local life=q.gun.life
                    q.absent=true;click(q,not live);check(q,p,hurt);assert(p.n==0)
                    click(q,live);check(q,p,not hurt);click(q,live);check(q,p,hurt)
                    assert(q.gun.life==life and p.n==2 and q.live==0)
                end)
            end
            test('fullscreen',tostring(live)..tostring(hurt),function()
                local q=page(5);local p=start(q,live,hurt,false)
                click(q,live);invoke(q,'OnClickPic');disabled(q,p)
                invoke(q,'OnClickReturn');check(q,p,not hurt)
                invoke(q,'OnClickPic');invoke(q,'OnClickPic');check(q,p,not hurt)
                assert(q.open==3 and q.close==2)
            end)
        end
    end
    test('reload','gun skin scene and reentry',function()
        local q=page(5);local p=start(q,false,false,false);click(q,false);check(q,p,true)
        for _,live in ipairs({false,true,false,true,true,false}) do
            q.gun=gun(false);q.currentSelectSkinId=0;q.currentShowSkinId=3905
            p=art(live,false);loadPic(q,p,true);check(q,p,false)
            click(q,live);check(q,p,true)
            q.gun=gun(true);q.currentSelectSkinId=-1;q.currentShowSkinId=0
            p=art(not live,true);loadPic(q,p,false);check(q,p,true)
            click(q,not live);check(q,p,false)
        end
        q.currentLoadLevel=4;loadPic(q,art(false,false),false);state(q,true,false)
        q.currentLoadLevel=5;start(q,true,false,false)
        assert(q.loads==15)
    end)
    local malformed={
        single=function(p)p.arrPic=array(1,'sprite') end,
        noSprites=function(p)p.arrPic=nil end,
        empty=function(p)p.arrPic=array(0,'sprite') end,
        extra=function(p)p.arrPic=array(3,'sprite') end,
        noAlpha=function(p)p.arrAlphaPic=nil end,
        alpha0=function(p)p.arrAlphaPic=array(0,'alpha') end,
        alpha1=function(p)p.arrAlphaPic=array(1,'alpha') end,
        firstNil=function(p)p.arrAlphaPic=array(2,'alpha',0) end,
        secondNil=function(p)p.arrAlphaPic=array(2,'alpha',1) end,
        firstSpriteNil=function(p)p.arrPic=array(2,'sprite',0) end,
        secondSpriteNil=function(p)p.arrPic=array(2,'sprite',1) end,
        destroyed=function(p)p.arrPic[1].destroyed=true end,
        same=function(p)p.arrPic[1]=p.arrPic[0] end,
        lost=function(p)p.destroyed=true end,
        blocked=function(p)p.ConfigHexie=true end,
        unknown=function(p)p.isLive2D=nil end
    }
    for label,breakIt in pairs(malformed) do
        for _,hurt in ipairs({false,true}) do
            test('badArrays',label,function()
                local q=page(5);start(q,true,false,false)
                local p=art(false,hurt);q.gun=gun(hurt);q.afterNative=function(_,loaded) breakIt(loaded) end
                loadPic(q,p,true);disabled(q,p)
            end)
            test('staleClick',label,function()
                local q=page(5);local p=start(q,false,hurt,false)
                breakIt(p);both(q);disabled(q,p);assert(q.normal==0)
            end)
        end
    end
    for _,live in ipairs({false,true}) do
        for _,kind in ipairs({'missing','noGun','notOwned','mask','notExist','recover','lookupError','invalidSkin'}) do
            test('eligibility',kind,function()
                local q=page(5);start(q,not live,false,false)
                local p=art(live,false)
                if kind=='missing' then p=nil
                elseif kind=='noGun' then q.gun=nil
                elseif kind=='notOwned' then q.currentSelectSkinId=0;q.owned=false
                elseif kind=='mask' then q.isSkinPreview=true
                elseif kind=='notExist' then q.existGun=false
                elseif kind=='recover' then q.recovery=true
                elseif kind=='lookupError' then q.currentSelectSkinId=2;q.brokenSkin=true
                else q.currentSelectSkinId=-2 end
                loadPic(q,p,true);disabled(q,p)
                assert(q.goLeftRecoverBtn.gameObject.activeSelf==(kind=='recover'))
            end)
        end
        test('staleSkin','lost while open',function()
            local q=page(5);local p=start(q,live,false,false);q.currentSelectSkinId=0;q.owned=false
            click(q,live);disabled(q,p);assert(p.n==0)
        end)
        test('reject','native restriction',function()
            local q=page(5);local p=start(q,live,false,false)
            p.deny=true;click(q,live);disabled(q,p);assert(q.DmgPic==false)
            if not live then assert(q.material==p.arrAlphaPic[0]) end
        end)
    end
    test('reject','native shadow follows health but displayed sprite does not',function()
        local q=page(5);q.gun=gun(true)
        local p=art(false,false);p.deny=true
        loadPic(q,p,true);check(q,p,false)
        assert(q.material==p.arrAlphaPic[0] and q.shadow==1)
        click(q,false);disabled(q,p)
        assert(q.DmgPic==false and q.material==p.arrAlphaPic[0] and q.gun.life==5)
    end)
    test('staleClick','live event after static replacement',function()
        local q=page(5);start(q,true,false,false)
        q.absent=true;q.picController=art(false,false)
        click(q,true);disabled(q,q.picController)
        assert(q.live==0 and q.picController.n==0)
    end)
    for _,kind in ipairs({'disabled','noData','noModel','modelGone','unknownMode','noMatch','denied','failedToLoad','failedReturn'}) do
        test('liveLimits',kind,function()
            local q=page(5);local p=art(true,false)
            if kind=='disabled' then p.mLive2DData.showDLive2d=false
            elseif kind=='noData' then p.mLive2DData=nil
            elseif kind=='noModel' then p.model=nil
            elseif kind=='modelGone' then p.model.destroyed=true
            elseif kind=='unknownMode' then p.mode=2
            elseif kind=='noMatch' then p.isHurt=true
            elseif kind=='denied' then p.ConfigHexie=true
            else
                local hurt=kind=='failedReturn'
                p=start(q,true,hurt,false);p.modelFail=true;click(q,true)
                assert(q.DmgPic==hurt);disabled(q,p);return
            end
            loadPic(q,p,false);disabled(q,p)
        end)
    end
    test('faults','original load exception/retry',function()
        local q=page(5);local p=start(q,false,false,false)
        q.loadFail=true;loadPic(q,p,true);disabled(q,p)
        q.loadFail=false;start(q,true,true,true)
    end)
    test('faults','unknown source preserves load',function()
        local q=page(5);q.currentLoadLevel=nil
        local fallback=getmetatable(q).__index
        getmetatable(q).__index=function(self,k)
            if k=='currentLoadLevel' and not self.nativeLoading then error('level read error') end
            return fallback(self,k)
        end
        loadPic(q,art(false,false),false);both(q);assert(q.normal==0 and q.live==0)
    end)
    test('faults','missing private button',function()
        local q=page(5);q.goButtonSwichPic=nil;local p=art(true,false)
        loadPic(q,p,false);assert(not q.goLeftSwichPicLive2DBtn.activeSelf)
    end)
    test('faults','two controllers',function()
        local a,b=page(5),page(5);local p,r=start(a,false,false,false),start(b,true,true,false)
        click(a,false);click(b,true);check(a,p,true);check(b,r,false)
    end)
    -- Replay serialized references, never silently turn external Sprite pointers into nulls.
    local complete,missing,external=0,0,0
    for _,row in ipairs(samples) do
        assert(#row.s==2)
        if not (row.s[1] and row.s[2]) then
            external=external+1
        else
            local ready=row.a[1] and row.a[2] and row.s[1]~=row.s[2]
            if ready then complete=complete+1 else missing=missing+1 end
            for _,hurt in ipairs({false,true}) do
                local q,p=page(5),art(false,hurt)
                q.gun=gun(hurt)
                for j=0,1 do
                    p.arrPic[j].name=row.s[j+1]
                    if row.a[j+1] then p.arrAlphaPic[j].name=row.a[j+1]
                    else p.arrAlphaPic[j]=nil end
                end
                if not ready then
                    assert(not row.a[1] and not row.a[2])
                    p.arrAlphaPic=setmetatable({Length=2},{__index=function(_,j)
                        if j~=0 and j~=1 then H.bounds=H.bounds+1;error('alpha bounds') end
                    end})
                end
                loadPic(q,p,false)
                if ready then
                    check(q,p,hurt);click(q,false);check(q,p,not hurt);click(q,false);check(q,p,hurt)
                else disabled(q,p) end
            end
        end
    end
    assert(complete==1536 and missing==6 and external==0)
    local out,total={},0
    for _,k in ipairs(order) do out[#out+1]=k.."="..counts[k];total=total+counts[k] end
    assert(total==130,table.concat(out," "))
    assert(H.prefs.writes==0)
    return total.." cases, 1536 prefab pairs, 6 disabled, 1197 skins"
end

-- Run the complete shipped 3050 chunk, including its outer UpdatePic and effect hooks.
local script, rows, stories, shared = ...
if shared and shared.damage then
    local out=damage(shared)
    for _,key in ipairs({"recover","network","lifeWrites","bounds","wrongButton","wrongType","legacy"}) do
        assert(shared[key]==0,key)
    end
    return out
end
assert(_VERSION=="Lua 5.3")
local hooks, timer, warnings, prefab = {}, nil, {}, nil
local created, destroyed, ordinaryLoads, ids = 0, 0, 0, 0
local errors = {}
local function object(name)
    ids=ids+1
    return {name=name, id=ids, GetInstanceID=function(self) return self.id end,
        Equals=function(self,o) return self==o or (o==nil and self.dead==true) end}
end
local function texture(t)
    if not t then return nil end
    local tex=object(t.name)
    tex.width,tex.height,tex.format=t.width,t.height,t.format
    return tex
end
local function sprite(name,tex)
    local sp=object(name)
    sp.texture=tex
    return sp
end
local function tick()
    local f=timer
    timer=nil
    if f then f() end
end
local function vector(...) return {...} end
local U={Rect=vector,Vector2=vector,Color=vector,TextureFormat={RGBA32=4},
    Events={UnityAction=function(f) return f end},Debug={},Sprite={},Object={}}
function U.Debug.Log(msg) errors[#errors+1]=msg end
function U.Debug.LogWarning(msg)
    local key=assert(msg:match('fallback=transparent holder="(.-" order=%-?%d+) reason=%w+'))
    assert(not warnings[key], "duplicate warning "..key)
    warnings[key]=true
end
function U.Texture2D(w,h,fmt,mip)
    assert(w==1 and h==1 and fmt==4 and not mip)
    local tex=texture{name="",width=w,height=h,format=fmt}
    function tex:SetPixel(x,y,color)
        assert(x==0 and y==0 and color[4]==0)
        self.clear=true
    end
    function tex:Apply() self.applied=self.clear end
    return tex
end
function U.Sprite.Create(tex,rect,pivot,ppu)
    assert(rect[1]==0 and rect[2]==0 and rect[3]==tex.width and rect[4]==tex.height)
    assert(pivot[1]==.5 and pivot[2]==.5 and ppu==100)
    created=created+1
    local sp=sprite("",tex)
    sp.generated=true
    return sp
end
function U.Object.Destroy(sp)
    assert(sp.generated and not sp.dead and not sp.texture.clear,"destroyed a borrowed or released Sprite")
    sp.dead=true
    destroyed=destroyed+1
end
function U.Object.Instantiate(m) return {shader=m.shader} end
-- The 190321 entry exercises the standalone 3050 host. The 190322 entry uses
-- the already installed methods in its joint VM, preserving the cached UnityEngine.
local CS
if shared then
    CS=shared.CS
    for k,v in pairs(CS.UnityEngine.Object) do U.Object[k]=v end
    for k,v in pairs(U) do CS.UnityEngine[k]=v end
    U=CS.UnityEngine
    for _,name in ipairs({"AVGPicController.UpdatePic","DialoguePicHolder.SetSprite",
                          "PicControlEffect.ShowMessageEffect","PicControlEffect.ShowOriginal"}) do
        hooks[name:match("%.(.+)")]=assert(shared.hooks[name])
    end
else
    CS={UnityEngine=U,DialoguePicHolder={},AVGPicController={},
        PicControlEffect={Effect={Tongxun=1}},UIManager={Instance={}},ResManager={},CommonController={},
        System={Convert={ToInt32=function(f) return f.value end}}}
end
function CS.CommonController.Invoke(f,t,host,ignore)
    assert(not timer and host==CS.UIManager.Instance and t>0 and ignore)
    timer=f
end
function CS.ResManager.GetObjectByPath(path,ext)
    if ext==".mat" then return {shader="cloak"} end
    if ext==".shader" then return "communication" end
    ordinaryLoads=ordinaryLoads+1
    assert(ext==".prefab" and path=="AVGPicPrefabs/SAT8")
    return prefab
end
if not shared then
    local function install(t,k,fn)
        local field="__Hotfix0_"..k
        assert(t[field]==nil and not hooks[k],"hook occupied")
        local function wrapped(...)
            assert(t[field])
            t[field]=nil
            local out=table.pack(fn(...))
            t[field]=hooks[k]
            return table.unpack(out,1,out.n)
        end
        t[field],hooks[k]=wrapped,wrapped
    end
    local env=setmetatable({CS=CS, xlua={private_accessible=function() end},
        require=function(module) assert(module=="xlua.util") return {hotfix_ex=install} end},
        {__index=_G,__newindex=function() error("global write") end})
    local function loadPatch() assert(load(script,"3050","t",env))() end
    local occupied=function() error("second hook") end
    CS.DialoguePicHolder.__Hotfix0_SetSprite=occupied
    loadPatch()
    assert(not hooks.SetSprite and CS.DialoguePicHolder.__Hotfix0_SetSprite==occupied)
    hooks,CS.DialoguePicHolder,CS.AVGPicController,CS.PicControlEffect={}, {}, {}, {Effect={Tongxun=1}}
    loadPatch()
    assert(hooks.SetSprite and hooks.UpdatePic and hooks.ShowMessageEffect and hooks.ShowOriginal)
end

local function image()
    local im=object("image")
    im.overrideSprite,im.defaultMaterial,im.material="old",{},"old"
    im.canvasRenderer={alpha=true,SetAlphaTexture=function(self,t) self.alpha=t end}
    function im:SetAllDirty()
        self.dirty=(self.dirty or 0)+1
        if self.listener then self.listener() end
    end
    function im:RegisterDirtyVerticesCallback(fn) assert(not self.listener) self.listener=fn end
    function im:UnregisterDirtyVerticesCallback(fn) assert(self.listener==fn) self.listener=nil end
    return setmetatable(im,{__index=function(t,k) if k=="sprite" then return t.actual end end,
        __newindex=function(t,k,v)
            if k=="sprite" then t.actual=v; t:SetAllDirty() else rawset(t,k,v) end
        end})
end
local function holder(name,len,alen)
    local h=object(name)
    h.gameObject=object(name)
    h.gameObject.GetComponent=function(_,k) assert(k=="DialoguePicHolder") return h end
    h.imageName=name:gsub("_HE$","")
    h.pic,h.picAlpha={Length=len},{Length=alen}
    function h:SetSprite(im,k)
        assert(not CS.DialoguePicHolder.__Hotfix0_SetSprite and not im.listener)
        assert(k>=0 and k<self.pic.Length,"native bounds")
        self.native=(self.native or 0)+1
        im.sprite=self.pic[k]
        if not im.sprite and self.warm then im.sprite=object("pic") end
        im.material="native"
        return 123
    end
    return h
end
local inventory={}
for _,r in ipairs(rows) do
    local h=inventory[r.name] or holder(r.name,r.length,r.alen)
    inventory[r.name]=h
    h.picAlpha[r.order]=texture(r.local_tex)
    if r.sprite then h.pic[r.order]=sprite(r.sprite.name,texture(r.sprite.texture)) end
end
prefab=inventory.SAT8.gameObject
local blank
local function clear(im,name,k)
    local sp=im.sprite
    assert(sp.name~="" and sp.texture.applied and sp.texture.width==1 and sp.texture.height==1)
    assert(warnings[name..'" order='..k] and (not blank or blank==sp))
    blank=sp
end
local function checkBinding(im)
    assert(im.material==im.defaultMaterial and not im.overrideSprite and im.canvasRenderer.alpha==nil)
    assert(im.listener and timer and im.dirty>=2)
end
local totals={native=0,local_color=0,normal=0,empty=0,bounds=0,mask=0,preload_color=0}
local function replay(r,mode,expected)
    local name,k=r.name,r.order
    local h=inventory[name]
    local im=image()
    local nativeBefore=h.native or 0
    local original,localTex=h.pic[k],h.picAlpha[k]
    local warm=mode=="warm"
    h.warm=warm
    if warm then im.sprite=object("pic") end
    local controller={imageSelf=im}
    local effect={mat={},currentEffect=1}
    local updates,originals,messages=0,0,0
    function effect:ShowOriginal()
        assert(self==effect and not CS.PicControlEffect.__Hotfix0_ShowOriginal)
        originals=originals+1
    end
    function effect:ShowMessageEffect(time)
        assert(self==effect and time==1 and not CS.PicControlEffect.__Hotfix0_ShowMessageEffect)
        messages=messages+1
    end
    function controller:UpdatePic(info)
        assert(self==controller and not CS.AVGPicController.__Hotfix0_UpdatePic)
        updates=updates+1
        assert(tonumber(info.picId)==k and info.picName==name)
        local result=hooks.SetSprite(h,im,k)
        -- Assert before the native Find predicate runs, not after a delayed callback.
        local sp=im.sprite
        assert(sp and sp.texture and not sp.dead and sp.name~="",name.." immediate sprite "..k)
        if expected=="native" then
            assert(result==123 and sp==original and h.native==nativeBefore+1,
                string.format("native %s(%d) result=%s sprite=%s expected=%s calls=%s prior=%d",name,k,
                    tostring(result),sp.name,tostring(original and original.name),tostring(h.native),nativeBefore))
            assert(im.material=="native" and im.overrideSprite=="old" and im.canvasRenderer.alpha==true)
            assert(not im.listener)
        else
            assert(result==nil and (h.native or 0)==nativeBefore)
            checkBinding(im)
            if expected=="normal" then
                assert(sp==inventory.SAT8.pic[k] and not sp.generated)
            elseif expected=="local_color" or expected=="preload_color" then
                assert(sp.texture==localTex and sp.name==localTex.name and sp.generated)
            else
                clear(im,name,k)
            end
        end
        for _,n in ipairs(r.scale or {}) do if n==sp.name then self.scaleName=n; break end end
        if name=="NPC-Ange" and k==6 then assert(self.scaleName=="NPC-Ange(6)") end
        if expected~="native" then
            assert(select("#",hooks.ShowOriginal(effect))==0 and effect.mat.shader=="communication")
            effect.mat.shader=nil
            assert(select("#",hooks.ShowMessageEffect(effect,1))==0 and effect.mat.shader=="communication")
            im.material=effect.mat
            im.color={.2,.2,.2,.5}
        end
    end
    local cloak=warm and expected~="native"
    local actor=name..(cloak and "#隐身" or "")
    local info={picName=actor,picId=tostring(k)}
    assert(select("#",hooks.UpdatePic(controller,info))==0)
    assert(updates==1 and originals==messages and messages==(expected=="native" and 0 or 1))
    assert(info.picName==actor and h.pic[k]==original and h.picAlpha[k]==localTex)
    local sp,mat,color=im.sprite,im.material,im.color
    if expected~="native" then
        assert(mat.shader==(cloak and "cloak" or "communication"))
        im.sprite=object("ResReplace/pic")
        assert(im.sprite==sp and im.material==mat and im.color==color)
        im.actual=object("pic")
        tick()
        assert(im.sprite==sp and im.material==mat and color[1]==.2 and color[4]==.5)
    end
    im.dead=true
    tick()
    assert(not timer and (not sp.generated or sp==blank or sp.dead))
    totals[expected]=totals[expected]+1
    return sp.name
end
for _,r in ipairs(rows) do
    if r.sprite then
        replay(r,"valid","native")
    end
    if not r.sprite or r.missing_preload then
        local h=inventory[r.name]
        local previous=h.pic[r.order]
        h.pic[r.order]=nil
        for _,mode in ipairs({"cold","warm"}) do
            local category
            if r.missing_preload then
                category=r.local_tex.name:lower():match("_alpha$") and "mask" or "preload_color"
            elseif r.pid~=0 then category="local_color"
            elseif r.name=="SAT8_HE" then category="normal"
            else category="empty" end
            replay(r,mode,category)
        end
        h.pic[r.order]=previous
    end
end
for _,name in ipairs({"G36C","G36C_HE"}) do
    assert(inventory[name].pic.Length==7)
    replay({name=name,order=7},"cold","bounds")
end
assert(ordinaryLoads==4)

if stories then
    -- Replay in script order. On a fresh install the unselected AB family
    -- can be absent even when a hasCodes dependency still points at it.
    for _,story in ipairs(stories) do
        local skipped=story.normal and "_he" or "_nom"
        local hits,excluded=0,0
        for i,index in ipairs(story.indices) do
            local r=rows[index]
            local h,k=inventory[r.name],r.order
            local original=h.pic[k]
            if r.target and r.target:sub(-#skipped)==skipped then
                h.pic[k]=nil
                excluded=excluded+1
            end
            local expected=h.pic[k] and "native" or (r.local_tex and "local_color" or "normal")
            local name=replay(r,"cold",expected)
            assert(name~="AVG23_Transparent" and name~="pic")
            if i==story.first or i==story.second then
                assert(r.name==(story.normal and "G36CMod" or "G36CMod_HE") and k==7)
                assert(name=="pic_G36CMod" and expected==(story.normal and "native" or "local_color"))
                hits=hits+1
            end
            h.pic[k]=original
        end
        assert(hits==2 and excluded==(story.normal and 128 or 0))
    end
end

-- Image reuse, multiple Images sharing the same texture, and stale listeners.
local set=hooks.SetSprite
local a,b=image(),image()
local broken,good=inventory["NPC-Ange"],inventory.Henrietta
set(broken,a,6)
local first,old=a.sprite,a.listener
set(broken,a,6)
assert(a.sprite==first and not first.dead)
set(broken,b,6)
assert(b.sprite==first)
set(broken,a,7)
old()
assert(a.sprite~=first and not first.dead)
local second=a.sprite
assert(set(good,a,1)==123 and a.sprite==good.pic[1] and second.dead and not a.listener)
old()
assert(a.sprite==good.pic[1])
set(broken,a,6)
assert(a.sprite==first)
b.dead=true
tick()
assert(not first.dead and timer)
a.sprite=object("unrelated")
tick()
assert(first.dead and not a.listener and not timer)
local sat=inventory.SAT8_HE
set(sat,a,4)
set(sat,a,5)
set(good,a,2)
assert(not inventory.SAT8.pic[4].dead and not inventory.SAT8.pic[5].dead)

local function expectClear(h,k)
    local before=h.native
    for _=1,2 do
        set(h,a,k)
        clear(a,h.gameObject.name,k)
        checkBinding(a)
    end
    assert(h.native==before)
end
local h=holder("Invalid_HE",1,1)
local attempts=ordinaryLoads
expectClear(h,-1)
h.pic=nil
expectClear(h,0)
h.pic={Length=0}
expectClear(h,1)
assert(ordinaryLoads==attempts)
h=holder("Bad",1,1)
local tex=texture{name="color",width=32,height=32,format=12}
h.picAlpha[0]=tex
for _,fmt in ipairs({4,5,12,47,54,55,56,57,58,59}) do
    for _,value in ipairs({fmt,{value=fmt}}) do
        tex.format=value
        set(h,a,0)
        assert(a.sprite.texture==tex)
    end
end
-- Alpha8, RGB24, R16, DXT1, ETC_RGB4, ETC2_RGB/A1, ASTC_RGB, R8, unknown.
for _,fmt in ipairs({1,3,9,10,34,45,46,48,49,50,51,52,53,63,999}) do
    tex.format=fmt
    expectClear(h,0)
end
tex.format=12
for _,n in ipairs({"pic_alpha","Mask_AlPhA",""}) do tex.name=n; expectClear(h,0) end
tex.name="color"
tex.width=0
expectClear(h,0)
tex.width=32
h.picAlpha.Length=0
expectClear(h,0)
h.picAlpha=nil
expectClear(h,0)
h.picAlpha={Length=1,[0]=tex}
local invalid=object("invalid")
h.pic[0]=invalid
for _,bad in ipairs({{width=0,height=32},{width=32,height=0},{dead=true,Equals=tex.Equals}}) do
    invalid.texture=bad
    set(h,a,0)
    assert(a.sprite.texture==tex)
end
invalid.dead=true
set(h,a,0)
assert(a.sprite.texture==tex)
prefab=holder("SAT8X",6,0).gameObject
expectClear(sat,4)
prefab=sat.gameObject
expectClear(sat,4)
prefab=holder("SAT8",4,0).gameObject
expectClear(sat,4)
local mismatch=holder("SAT8",6,0)
mismatch.pic[4]=sprite("pic_SAT80_2601",tex)
prefab=mismatch.gameObject
expectClear(sat,4)
prefab=nil
expectClear(sat,4)
a.dead=true
tick()
assert(not timer and created==destroyed+1 and not blank.dead)
assert(#errors==0,errors[1])
return totals
