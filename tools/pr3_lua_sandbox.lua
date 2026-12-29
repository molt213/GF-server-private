-- Trusted prelude. Only it can read stdin or see native libraries.
local function frame()
    local hex = assert(io.read('*l'))
    assert(#hex <= 524288 and #hex % 2 == 0 and not hex:find('[^0-9a-f]'))
    return (hex:gsub('..', function(pair) return string.char(tonumber(pair, 16)) end))
end
local mode, scenario = frame(), frame()
local source, spec = frame(), frame()
assert(io.read('*l') == nil)
local env = {
    assert = assert, error = error, ipairs = ipairs, next = next, pairs = pairs,
    pcall = pcall, rawget = rawget, select = select, setmetatable = setmetatable,
    tonumber = tonumber, tostring = tostring, type = type,
    table = {pack = table.pack, unpack = table.unpack},
    print = function() end,
}
env._G = env
local function compile(bytes, label)
    return assert(load(bytes, label, 't', env))
end
if mode == 'compile' then
    compile(source, '@pr3-connection')
    compile(spec, '@pr3-spec')
    print('PR3_COMPILE_OK')
else
    assert(mode == 'run')
    local fixtures = compile(spec, '@pr3-spec')()
    if scenario == 'negative' then
        assert(env.io == nil and env.os == nil and env.debug == nil and env.pandoc == nil)
        assert(env.load == nil and env.loadfile == nil and env.dofile == nil and env.package == nil)
        assert(env.require == nil and env.CS == nil)
        assert(not pcall(compile, '\27Lua', '@binary'))
    else
        local test = assert(fixtures[scenario], 'unknown fixture scenario')
        local verify = test()
        compile(source, '@pr3-connection')()
        verify()
    end
    print('PR3_CASE_OK ' .. scenario)
end
