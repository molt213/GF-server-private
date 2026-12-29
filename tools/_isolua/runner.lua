-- Only this prelude sees native libraries. The fixture sees a fresh environment
-- with readonly in-memory files prevalidated and supplied by the Python parent.
local function frame()
    local hex = assert(io.read('*l'))
    assert(#hex <= 2097152 and #hex % 2 == 0 and not hex:find('[^0-9a-f]'))
    local data = hex:gsub('..', function(pair) return string.char(tonumber(pair, 16)) end)
    return data
end
local mode = frame()
local files = {}
local count = assert(tonumber(io.read('*l')))
assert(count >= 0 and count <= 8 and count % 1 == 0)
for _ = 1, count do
    local path = frame()
    files[path] = frame()
end
local stdin = frame()
local outside = frame()
local raw_load = load
local real_print = print
local function deny() error('ISOLUA_DENIED', 2) end
local function contents(path, mode)
    if (mode ~= nil and mode ~= 'r' and mode ~= 'rb') or type(path) ~= 'string'
            or files[path] == nil then deny() end
    return files[path]
end
local function open_readonly(path, mode)
    local data = contents(path, mode)
    return setmetatable({}, {
        __metatable = false,
        __index = {
            read = function(_, fmt)
                if fmt ~= '*a' and fmt ~= 'a' then deny() end
                return data
            end,
            close = function() return true end,
        },
    })
end
local env = {
    assert = assert, error = error, ipairs = ipairs, next = next, pairs = pairs,
    pcall = pcall, xpcall = xpcall, print = real_print, select = select,
    tonumber = tonumber, tostring = tostring, type = type, rawequal = rawequal,
    rawget = rawget, rawset = rawset, rawlen = rawlen,
    getmetatable = getmetatable, setmetatable = setmetatable,
    string = string, math = math, table = table, utf8 = utf8, coroutine = coroutine,
    _VERSION = _VERSION,
    debug = {traceback = debug.traceback},
    os = {time = os.time, clock = os.clock, date = os.date, difftime = os.difftime,
          execute = deny, exit = deny, getenv = deny, remove = deny, rename = deny,
          setlocale = deny, tmpname = deny},
    package = {preload = {}, loaded = {}, searchers = {deny, deny, deny, deny}, loadlib = deny},
    io = {open = open_readonly, popen = deny, output = deny, tmpfile = deny, input = deny,
          close = deny, flush = io.flush, type = io.type,
          read = function(fmt)
              if fmt ~= '*a' and fmt ~= 'a' then deny() end
              local result = stdin
              stdin = ''
              return result
          end,
          stdout = {write = function(_, ...) return io.stdout:write(...) and true end},
          stderr = {write = function(_, ...) return io.stderr:write(...) and true end}},
}
env._G = env
local function load_text(source, name, mode, target)
    if mode ~= nil and mode ~= 't' then deny() end
    return raw_load(source, name, 't', target or env)
end
env.load = load_text
env.loadfile = function(path, mode, target)
    return load_text(contents(path), '@' .. path, mode, target)
end
env.dofile = function(path) return assert(env.loadfile(path))() end
env.require = function(name)
    -- Only preload entries supplied explicitly by the test itself, never disk.
    local preload = env.package.preload[name]
    if type(preload) ~= 'function' then deny() end
    if env.package.loaded[name] == nil then env.package.loaded[name] = preload(name) or true end
    return env.package.loaded[name]
end
env.io.lines = function(path)
    local data = contents(path)
    return (data .. (data:sub(-1) == '\n' and '' or '\n')):gmatch('([^\n]*)\n')
end
if mode == 'negative' then
    local function blocked(fn, ...)
        local ok, why = pcall(fn, ...)
        assert(not ok and tostring(why):find('ISOLUA_DENIED', 1, true))
    end
    blocked(env.io.open, 'tools/synthetic.txt', 'w')
    blocked(env.io.open, outside, 'rb')
    blocked(env.loadfile, outside)
    blocked(env.os.remove, outside)
    blocked(env.package.loadlib, outside, 'dummy')
    blocked(env.io.open, 'tools/../synthetic.txt', 'rb')
    blocked(env.require, 'ffi')
    assert(env.io.open('tools/synthetic.txt', 'rb'):read('*a') == 'synthetic')
    print('ISOLUA_NEGATIVE_OK')
else
    assert(mode == 'passbuy' or mode == 'combat' or mode == 'audio')
    local path = ({passbuy = 'tools/test_passbuy_response.lua', combat = 'tools/test_combat_settlement.lua',
                  audio = 'tools/test_audio_cleanup.lua'})[mode]
    env.arg = {[0] = path, [1] = mode == 'passbuy' and 'tools/_lua_new/passbuypassbox.lua' or nil}
    local result = assert(env.loadfile(path))()
    if mode == 'audio' then print(result) end
end
