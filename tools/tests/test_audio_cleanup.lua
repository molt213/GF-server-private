-- Run with Lua 5.3+; the argument must contain only the expanded cleanup section.
-- No host filesystem or client access from the tested code.
local source = ...
local root = '/fixture'
local legacy_marker = root .. '/gf_audio_stale_cleanup_v022_resready.done'
local header_marker = root .. '/gf_audio_stale_cleanup_v022_allready.done'
local marker = root .. '/gf_audio_stale_cleanup_v022_sized989.done'
local dir = root .. '/Android/New/'
local names = assert(source:match('local names = %[%=%[(.-)%]=%]'))
-- 虚拟文件只保存头部；用 seek 模拟清单长度，不分配整套音频。
local lengths, index = {}, 0
local sizes = assert(source:match('local sizes = {(.-)}')):gmatch('%d+')
for name in names:gmatch('[^\r\n]+') do
    lengths[dir .. name .. '.bytes'] = assert(tonumber(sizes()))
    index = index + 1
end
assert(lengths[dir .. '6P62.acb.bytes'] == 879392 and lengths[dir .. 'AVG.acb.bytes'] == 101171296)
assert(lengths[dir .. 'BGM_No Why.acb.bytes'] == 7553312)
assert(index == 989 and not sizes() and lengths[dir .. 'Battle.acb.bytes'] == 45391712)
local function arrive_ready(files)
    local count = 0
    for name in names:gmatch('[^\r\n]+') do
        local path = dir .. name .. '.bytes'
        if files[path] == nil then files[path] = '@UTFdata' end
        count = count + 1
    end
    assert(count == 989)
end
local stale, empty = dir .. 'Battle.acb.bytes', dir .. 'P90.acb.bytes'
local valid = dir .. 'Agent_buhuo.usm.bytes'
local unknown = dir .. 'not-listed.acb.bytes'
local function run(files, fault, expected, scans, missing_dir, late_directory, late_files)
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
                local data = files[path]
                local size = #data
                if data == '@UTFdata' or data == 'CRIDdata' then size = assert(lengths[path]) end
                if data == '@UTFshort' then size = lengths[path] - 1 end
                if data == 'CRIDlong' then size = lengths[path] + 1 end
                pos = where == 'end' and size or offset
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
    local hooks, native_checked, native_compares = {}, 0, 0
    local native = {}
    local resa = setmetatable({}, {__index = function(_, name) return hooks[name] or native[name] end})
    local sentinel = {}
    native.InsteadConfigData = function() missing_dir = false end
    native.CompareOldNewData = function(_, ticks)
        native_compares = native_compares + 1
        if late_files == 'native-error' and native_compares == 1 then error(sentinel, 0) end
        if ticks == 7 then
            assert(not files[stale], 'native comparison saw late 32-byte placeholder')
        end
        if late_directory or late_files == true then
            assert(files[stale] == nil and not files[marker], 'native comparison saw stale content or a premature marker')
        end
        return 'native-compare', nil, ticks, nil
    end
    native.CheckResConfigAgain = function(self, handle)
        assert(files[stale] == nil, 'native second check saw stale content already present at entry')
        assert(not files[marker], 'second-check entry is not the native comparison')
        native_checked = native_checked + 1
        if late_files then
            files[stale] = string.rep('\0', 32)
            files[valid] = 'CRIDdata'
        end
        local compare = hooks.CompareOldNewData or resa.CompareOldNewData
        compare(self)
        handle()
    end
    local xlua = {private_accessible = function() end,
        hotfix = function(cls, name, cb) assert(cls == resa); hooks[name] = cb end}
    local env = {
        xlua = xlua,
        util = {hotfix_ex = function(cls, name, cb)
            local function wrapped(...)
                xlua.hotfix(cls, name, nil)
                local ret = table.pack(cb(...))
                xlua.hotfix(cls, name, wrapped)
                return table.unpack(ret, 1, ret.n)
            end
            xlua.hotfix(cls, name, wrapped)
        end},
        CS = {ResCenter = resa, UnityEngine = {Application = {persistentDataPath = root}},
              System = {IO = {Directory = {Exists = function(path)
                  assert(path == dir)
                  return not missing_dir
              end}}}},
        string = string, math = math, table = table, pcall = pcall, assert = assert, type = type,
        error = error, tostring = tostring,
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
    if late_files == 'partial' then
        resa:CompareOldNewData()
        local premature = files[marker]
        files[stale] = string.rep('\0', 32)
        resa:CompareOldNewData(7)
        assert(result == 'retry' and not premature and not files[marker], 'partial cache was marked complete')
        assert(not files[stale] and files[valid] == 'CRIDdata')
        return
    end
    if late_files == 'native-error' then
        local ok, err = pcall(function() resa:CompareOldNewData() end)
        assert(not ok and err == sentinel, 'native comparison did not rethrow the original error')
        assert(result == 'retry' and not files[marker], 'missing files from failed compare were cached')
        files[stale] = string.rep('\0', 32)
        local ret = table.pack(resa:CompareOldNewData(7))
        assert(native_compares == 2 and ret.n == 4 and ret[1] == 'native-compare'
            and ret[2] == nil and ret[3] == 7 and ret[4] == nil)
        assert(not files[stale] and not files[marker])
        return
    end
    if late_files == 'empty-compare' then
        hooks.CompareOldNewData(resa)
        assert(result == 'retry' and not files[marker], 'an all-ENOENT comparison must not stamp done')
        files[valid] = 'CRIDdata'
        late_files = nil
    end
    if fault == 'truncated' then
        assert(count == 989 and not files[marker])
        hooks.CompareOldNewData(resa)
        assert(native_compares == 1 and writes == 0 and not files[marker .. '.tmp'])
    elseif not fault and not missing_dir and not late_files and expected == 'done' then
        assert(files[marker] ~= 'done' and hooks.CompareOldNewData)
        assert(files[stale] == nil or files[stale]:match('^@UTF') or files[stale]:match('^CRID'),
            'stale audio survived startup cleanup')
        assert(files[empty] == nil or files[empty]:match('^@UTF'), 'empty audio survived startup cleanup')
        arrive_ready(files)
        hooks.CompareOldNewData(resa)
    elseif fault and not missing_dir and count > 0 and result ~= 'cached' then
        -- Marker I/O faults must still be exercised when all audio is ready.
        if fault:match('^output') or fault == 'write' or fault == 'rename' or fault == 'eof' then
            assert(not files[stale] and not files[empty], 'placeholders not removed before download')
            arrive_ready(files)
        end
        hooks.CompareOldNewData(resa)
        if fault == 'eof' then assert(result == 'done') end
    end
    if late_files then
        assert(not files[marker], 'directory-only startup prematurely stamped done; scans=' .. count)
        hooks.InsteadConfigData(resa)
        assert(not files[marker], 'config write alone does not prove files are visible')
        local callbacks = 0
        hooks.CheckResConfigAgain(resa, function() callbacks = callbacks + 1 end)
        assert(native_checked == 1 and callbacks == 1 and not files[stale])
        assert(result == 'retry' and not files[marker])
        arrive_ready(files)
        late_files = nil
        hooks.CompareOldNewData(resa)
        local completed_scans = count
        hooks.CompareOldNewData(resa)
        hooks.InsteadConfigData(resa)
        assert(count == completed_scans and writes == 1, 'same mounted chunk repeated completed cleanup')
        result = files[marker]
    elseif late_directory then
        assert(result == 'retry' and count == 0 and not files[marker])
        assert(hooks.CheckResConfigAgain, 'late directory: scans=' .. count .. ' no second-check hook')
        if late_directory == 'config' then
            hooks.InsteadConfigData(resa)
            assert(result == 'retry' and count == 989 and not files[stale] and not files[marker])
        else
            missing_dir = false
        end
        local callbacks = 0
        hooks.CheckResConfigAgain(resa, function() callbacks = callbacks + 1 end)
        assert(native_checked == 1 and callbacks == 1 and count == scans - 989)
        assert(result == 'retry' and not files[marker])
        arrive_ready(files)
        late_directory = nil
        hooks.CompareOldNewData(resa)
        result = files[marker]
    end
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
    run(files, fault, fault == 'eof' and 'done' or 'retry', early and 0 or 1978)
    if fault == 'remove' or fault == 'unknown' then assert(files[stale] and not files[empty]) end
    if fault == 'unknown' then files[stale] = '@UTFdata' end
    if fault ~= 'eof' then
        run(files, nil, 'done', 1978)
    end
    assert(files[empty] == '@UTFdata' and files[stale] == '@UTFdata')
    files[empty] = ''
    run(files, nil, 'cached', 0)
    assert(files[empty] == '')
end
for _, magic in ipairs({'@UTF', 'CRID'}) do
    for _, offset in ipairs({4, 65540}) do
        local data = string.rep('\0', offset) .. magic
        local files = {[stale] = data, [valid] = 'CRIDdata', [unknown] = ''}
        run(files, nil, 'retry', 989)
        assert(files[stale] == data and not files[marker] and not files[marker .. '.tmp'])
        files[stale] = magic .. 'data'
        run(files, nil, 'done', 1978)
        assert(files[stale] == magic .. 'data')
    end
end
for _, data in ipairs({'@UTF', 'CRID', '@UTFshort', 'CRIDlong', 'unknown'}) do
    local files = {[stale] = data, [valid] = 'CRIDdata', [unknown] = '', [header_marker] = 'done'}
    arrive_ready(files)
    run(files, 'truncated', 'retry', 1978)
    assert(files[stale] == data and not files[marker])
    files[stale] = '@UTFdata'
    run(files, nil, 'done', 1978)
    run(files, nil, 'cached', 0)
end
print('AUDIO_LENGTH_OK truncated, wrong size, legacy marker, repaired and cached')
local partial = {[valid] = 'CRIDdata', [unknown] = '', [legacy_marker] = 'done'}
run(partial, nil, 'retry', nil, false, nil, 'partial')
partial[stale] = string.rep('\0', 32)
run(partial, nil, 'retry', 989)
assert(not partial[stale], 'cold mount did not remove another late placeholder')
print('AUDIO_PARTIAL_OK same mount and cold mount remove late placeholders')
run({[unknown] = ''}, nil, 'retry', nil, false, nil, 'native-error')
print('AUDIO_NATIVE_ERROR_OK original exception and subsequent native compare')
local old_marker = root .. '/gf_audio_stale_cleanup_v022.done'
local files = {[valid] = 'CRIDdata', [unknown] = '', [old_marker] = 'done'}
run(files, nil, 'retry', 0, true)
assert(not files[marker] and not files[marker .. '.tmp'])
files[stale] = string.rep('\0', 32)
run(files, nil, 'done', 1978)
assert(files[stale] == '@UTFdata') -- startup deletion is verified before simulated download
run(files, nil, 'cached', 0)
for _, stage in ipairs({'config', 'second-check'}) do
    local late = {[valid] = 'CRIDdata', [unknown] = '', [stale] = string.rep('\0', 32)}
    run(late, nil, 'done', stage == 'config' and 3956 or 2967, true, stage)
    run(late, nil, 'cached', 0)
end
print('AUDIO_LATE_DIRECTORY_OK config and pre-second-check, single load')
local early = {[unknown] = ''}
run(early, nil, 'done', 4945, false, nil, true)
assert(early[stale] == '@UTFdata')
early[empty] = ''
run(early, nil, 'cached', 0)
assert(early[empty] == '', 'cold chunk did not reuse the completed marker')
local unproven = {[unknown] = '', [root .. '/gf_audio_stale_cleanup_v022_dirready.done'] = 'done'}
run(unproven, nil, 'done', 2967, false, nil, 'empty-compare')
print('AUDIO_LATE_FILES_OK same-load compare and cold-cache reuse')
return '19 Lua cases: retry, publish, cached, misplaced magic OK', 'AUDIO_R29_OK partial cache and native failure'
