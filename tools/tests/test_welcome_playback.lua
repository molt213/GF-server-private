-- Exercise the same mounted section with a synchronous native welcome/voice stub.
local source = ...
local function run(case)
    local hooks = {}
    local rendered, played, delayed = {}, 0, {}
    local home, adj, audio = {}, {}, {}
    home.gameObject = {activeInHierarchy = true}
    home.adjutantController = adj
    adj.adjutantInfo = {GetVoiceCode = function() return 'fixtureModMod' end,
        GetVoiceDialogCode = function() return 'fixture_dialog' end}
    local native, raising, sentinel = {}, case, {}
    local function dispatch(obj)
        return setmetatable(obj, {__index = function(_, name) return hooks[name] or native[name] end})
    end
    dispatch(home); dispatch(adj); dispatch(audio)
    function native.UpdateDialogText(self, text)
        if raising == 'UpdateDialogText' then error(sentinel, 0) end
        rendered[#rendered + 1] = text
        return 'dialog-return', nil, 'tail', nil
    end
    function audio:GetCharacterDialog(code, voice)
        assert(voice == 'HELLO' and (code == 'fixture_dialog' or case == 'legacy'), 'voice/text mismatch')
        if case ~= 'missing-text' then return 'welcome fixture' end
    end
    function native.PlayCharacterVoiceHandle(self, code, event)
        if raising == 'PlayCharacterVoiceHandle' then error(sentinel, 0) end
        assert(code == 'fixtureMod', 'base ModMod normalization lost')
        if case == 'no-cue' or event ~= 'HELLO' then return 0 end
        played = played + 1
        return 42, nil, 'tail', nil
    end
    local function dispatch_voice(event)
        return audio:PlayCharacterVoiceHandle('fixtureModMod', event)
    end
    function native.UpdateHomeAdjutant(self, playLogin)
        if playLogin == true and case ~= 'no-dispatch' then
            dispatch_voice('HELLO')
            if raising == 'UpdateHomeAdjutant' then error(sentinel, 0) end
            if case == 'native-line' or raising == 'UpdateDialogText' then home:UpdateDialogText('native') end
            if case == 'disabled' then home.gameObject.activeInHierarchy = false end
        end
        return 'native-return', nil, 'tail', nil
    end
    local env = setmetatable({
        print = function() end,
        typeof = function(t) return t end,
        CS = {HomeController = {}, HomeAdjutantController = {}, AdjutantInfo = {},
            CommonAudioController = {Instance = audio},
            Data = {GetHomeAdjutantInfo = function() return {[0] = adj.adjutantInfo} end},
            CommonController = {Invoke = function(fn) delayed[#delayed + 1] = fn end},
            UnityEngine = {Object = {FindObjectOfType = function() return home end}}},
    }, {__index = {pcall = pcall, table = table, tostring = tostring, type = type,
        string = string, math = math, setmetatable = setmetatable, error = error}})
    env.xlua = {private_accessible = function() end,
        hotfix = function(_, name, cb) hooks[name] = cb end}
    env.util = {hotfix_ex = function(cls, name, cb)
        local function wrapped(...)
            env.xlua.hotfix(cls, name, nil)
            local ret = {cb(...)}
            env.xlua.hotfix(cls, name, wrapped)
            return table.unpack(ret)
        end
        env.xlua.hotfix(cls, name, wrapped)
    end}
    assert(load(source, 'mounted welcome section', 't', env))()
    if hooks.InitUIElements then hooks.InitUIElements(home) end
    if case == 'click' then
        dispatch_voice('DIALOGUE1')
        dispatch_voice('HELLO') -- even a same-cue play outside native login is not welcome
    else
        if case ~= 'normal' and native[case] then
            local ok, err = pcall(function() adj:UpdateHomeAdjutant(true) end)
            assert(not ok and err == sentinel, case .. ': original exception did not propagate')
            for name in pairs(native) do
                assert(hooks[name], case .. ': hook lost after exception: ' .. name)
            end
            assert(#rendered == 0, case .. ': failed welcome rendered a line')
            raising = nil
            dispatch_voice('HELLO') -- stale welcome context must not show or suppress the next one
            assert(#rendered == 0)
            local ret = table.pack(adj:UpdateHomeAdjutant(true))
            assert(ret.n == 4 and ret[1] == 'native-return' and ret[2] == nil
                and ret[3] == 'tail' and ret[4] == nil)
            local voice = table.pack(dispatch_voice('HELLO'))
            assert(voice.n == 4 and voice[1] == 42 and voice[2] == nil and voice[3] == 'tail')
            local dialog = table.pack(home:UpdateDialogText('after'))
            assert(dialog.n == 4 and dialog[1] == 'dialog-return' and dialog[2] == nil and dialog[3] == 'tail')
        else
            if case == 'prior-hint' then home:UpdateDialogText('unrelated home hint') end
            assert(adj:UpdateHomeAdjutant(true) == 'native-return')
            if case == 'normal' then assert(adj:UpdateHomeAdjutant(true) == 'native-return') end
        end
    end
    for _, fn in ipairs(delayed) do fn() end
    return table.concat(rendered, ','), played
end
for _, case in ipairs({'no-dispatch', 'normal', 'no-cue', 'disabled', 'native-line', 'click', 'legacy'}) do
    local text, played = run(case)
    local want = case == 'native-line' and 'native'
        or (case == 'normal' or case == 'legacy') and 'welcome fixture' or ''
    assert(text == want, case .. ': rendered=' .. text .. ' played=' .. played)
end
local hint_text, hint_played = run('prior-hint')
assert(hint_text == 'unrelated home hint,welcome fixture' and hint_played == 1,
    'unrelated prompt suppressed welcome: ' .. hint_text .. ' played=' .. hint_played)
local text, played = run('missing-text')
assert(text == '' and played == 1, 'missing text must not prevent native playback or show a dialog')
for _, method in ipairs({'UpdateHomeAdjutant', 'PlayCharacterVoiceHandle', 'UpdateDialogText'}) do
    local after = run(method)
    assert(after == 'welcome fixture,after', method .. ': subsequent call did not recover: ' .. after)
end
return 'WELCOME_PLAYBACK_OK 7 cases', 'WELCOME_R29_OK prior hint does not suppress welcome'
