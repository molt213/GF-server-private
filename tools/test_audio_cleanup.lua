-- Run with Lua 5.3+; stdin must contain only the expanded cleanup section.
-- No host filesystem or client access from the tested code.
local source = assert(io.read('*a'))
local root = '/fixture'
local marker = root .. '/gf_audio_stale_cleanup_v022.done'
local dir = root .. '/Android/New/'
local stale, empty = dir .. 'Battle.acb.bytes', dir .. 'P90.acb.bytes'
local valid = dir .. 'Agent_buhuo.usm.bytes'
local unknown = dir .. 'not-listed.acb.bytes'
local function run(files, fault, expected, scans)
    local count, result, writes, closed = 0, nil, 0, false
    local function error_result() return nil, 'I/O error', 5 end
    local function open(path, mode)
        local tag = path == marker and 'marker' or path == marker .. '.tmp' and 'output' or 'audio'
        if tag == 'audio' then count = count + 1 end
        if fault == tag .. '_open' then return error_result() end
        if mode == 'w' then
            assert(tag == 'output')
            files[path], writes = '', writes + 1
        elseif not files[path] then return nil, 'missing', 2 end
        local pos = 0
        return {
            seek = function(_, where, offset)
                pos = where == 'end' and #files[path] or offset
                return pos
            end,
            read = function(_, n)
                if fault == tag .. '_read' then return error_result() end
                if fault == tag .. '_throw' then error('read') end
                if pos >= #files[path] then return nil end
                local bytes = files[path]:sub(pos + 1, pos + n)
                pos = pos + #bytes
                return bytes
            end,
            write = function(self, bytes)
                if fault == 'write' then return error_result() end
                files[path] = bytes
                return self
            end,
            close = function()
                if tag == 'marker' then closed = true end
                if fault == tag .. '_close' then return error_result() end
                return true
            end
        }
    end
    local env = {
        CS = {UnityEngine = {Application = {persistentDataPath = root}}},
        string = string, math = math, pcall = pcall, assert = assert, type = type,
        print = function(line) result = line:match('status=(%w+)') end,
        io = {open = open}, os = {
            remove = function(path)
                if fault == 'remove' and path == stale then return error_result() end
                files[path] = nil
                return true
            end,
            rename = function(src, dest)
                if fault == 'rename' then return error_result() end
                assert(src == marker .. '.tmp' and dest == marker and files[src] == 'done')
                files[dest], files[src] = files[src], nil
                return true
            end
        }
    }
    local before = files[marker]
    assert(load(source, 'cleanup', 't', env))()
    assert(result == expected, tostring(fault) .. ': ' .. tostring(result) .. ' expected ' .. expected)
    assert(count == scans and (scans > 0 or writes == 0))
    if before and fault ~= 'marker_open' then assert(closed) end
    if expected == 'done' then assert(files[marker] == 'done' and not files[marker .. '.tmp'])
    else assert(files[marker] == before) end
    assert(files[valid] == 'CRIDdata' and files[unknown] == '')
end
for _, fault in ipairs({'marker_read', 'marker_throw', 'marker_close', 'marker_open',
        'audio_open', 'audio_read', 'audio_throw', 'audio_close', 'remove',
        'output_open', 'write', 'output_close', 'rename', 'unknown', 'eof'}) do
    local files = {[stale] = string.rep('\0', 70000), [empty] = '', [valid] = 'CRIDdata', [unknown] = ''}
    local early = fault:match('^marker')
    if early or fault == 'eof' then files[marker] = '' end
    if fault == 'unknown' then files[stale] = files[stale] .. 'x' end
    run(files, fault, fault == 'eof' and 'done' or 'retry', early and 0 or 986)
    if fault == 'remove' or fault == 'unknown' then assert(files[stale] and not files[empty]) end
    if fault == 'unknown' then files[stale] = '@UTFdata' end
    if fault ~= 'eof' then run(files, nil, 'done', 986) end
    assert(not files[empty] and files[stale] == (fault == 'unknown' and '@UTFdata' or nil))
    files[empty] = ''
    run(files, nil, 'cached', 0)
    assert(files[empty] == '')
end
for _, magic in ipairs({'@UTF', 'CRID'}) do
    for _, offset in ipairs({4, 65540}) do
        local data = string.rep('\0', offset) .. magic
        local files = {[stale] = data, [valid] = 'CRIDdata', [unknown] = ''}
        run(files, nil, 'retry', 986)
        assert(files[stale] == data and not files[marker] and not files[marker .. '.tmp'])
        files[stale] = magic
        run(files, nil, 'done', 986)
        assert(files[stale] == magic)
    end
end
return '19 Lua cases: retry, publish, cached, misplaced magic OK'
