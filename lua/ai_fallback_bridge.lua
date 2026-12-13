-- The opt-in schema patch is the only entry point. No subprocess or shell.
local M = {}
local root = rime_api.get_user_data_dir() .. "/"
local transports, failed_at = {}, {}
local function load_file(file, symbol)
    local path = root .. file
    local key = path .. ":" .. symbol
    if transports[key] then return transports[key] end
    -- Retry a missing file after deployment, without probing every keystroke.
    local now, last = os.time(), failed_at[key]
    if last and now >= last and now - last < 2 then return end
    local call = package.loadlib(path, symbol)
    if call then
        transports[key], failed_at[key] = call, nil
    else
        failed_at[key] = now
    end
    return call
end

local function load_transport(state)
    local symbol = state.path and "qiwo_ai_direct" or "qiwo_loopback"
    if state.transport_file then return load_file(state.transport_file, symbol) end
    for _, ext in ipairs({"dylib", "dll", "so"}) do
        local call = load_file("qiwo_ai_transport." .. ext, symbol)
        if call then return call end
    end
end

local function json_string(reply, key)
    local first = reply:match('"' .. key .. '"%s*:%s*"()')
    if not first then return end
    local chars, i = {}, first
    while i <= #reply do
        local c = reply:sub(i,i)
        if c == '"' then return #chars > 0 and table.concat(chars) or nil end
        if c == '\\' then
            i = i+1
            c = reply:sub(i,i)
            if c == 'u' then
                local function unit(at)
                    local hex = reply:sub(at, at+3)
                    return hex:match("^%x%x%x%x$") and tonumber(hex, 16)
                end
                local cp = unit(i+1)
                if not cp then return end
                i = i+4
                if cp >= 0xd800 and cp <= 0xdbff then
                    if reply:sub(i+1,i+2) ~= '\\u' then return end
                    local low = unit(i+3)
                    if not low or low < 0xdc00 or low > 0xdfff then return end
                    cp = 0x10000 + (cp-0xd800)*1024 + low-0xdc00
                    i = i+6
                elseif cp >= 0xdc00 and cp <= 0xdfff then return end
                c = utf8.char(cp)
            else
                local escapes = {n='\n', t='\t', r='\r', b='\b', f='\f', ['"']='"', ['\\']='\\', ['/']='/'}
                c = escapes[c]
                if not c then return end
            end
        elseif c:byte() < 32 then return end
        chars[#chars+1] = c
        i = i+1
    end
end

local function read_state()
    local f = io.open(root .. "qiwo_ai_bridge.json", "rb")
    if not f then return end
    local data = f:read(65537)
    f:close()
    if not data or #data > 65536 or not data:match('"enabled"%s*:%s*true') then return end
    local function integer(key)
        return tonumber(data:match('"' .. key .. '"%s*:%s*(%d+)'))
    end
    local state = {timeout=integer("timeout_ms") or 1500,
                   auto=data:match('"auto_long_sentence"%s*:%s*true') ~= nil,
                   minimum=integer("auto_min_length") or 12}
    if json_string(data, "mode") == "direct" then
        state.path = json_string(data, "config_path")
        if data:match('"transport_file"%s*:') then
            local file = json_string(data, "transport_file")
            if not file then return end
            local hash, ext = file:match("^qiwo_ai_transport_(%x+)%.(%a+)$")
            if not hash or #hash ~= 12 or (ext ~= "dylib" and ext ~= "dll" and ext ~= "so") then return end
            state.transport_file = file
        end
        if state.path then return state end
        return
    end
    state.port = integer("port")
    state.token = data:match('"token"%s*:%s*"(%x+)"')
    if state.port and state.port >= 1 and state.port <= 65535 and state.token and #state.token == 64 then
        return state
    end
end

local cached_state, checked_at
function M.state()
    local now = os.time()
    if (cached_state and cached_state.path) or not checked_at or now < checked_at or now - checked_at >= 2 then
        cached_state = read_state()
        checked_at = now
    end
    return cached_state
end

function M.valid(input, delimiter)
    local allowed = "^[a-zA-Z0-9 '%-" .. delimiter:gsub("(%W)", "%%%1") .. "]+$"
    return #input <= 256 and input:find("[A-Za-z]") and input:match(allowed)
end

function M.add_candidate(context, cand)
    if not cand or cand.type == "ai_fallback" or not cand.text or cand.text == "" then return end
    if not context.preedit or context.preedit == "" then context.preedit = cand.preedit end
    for _, text in ipairs(context.candidates) do
        if text == cand.text then return end
    end
    table.insert(context.candidates, cand.text)
end

local function quote(text)
    return '"' .. text:gsub('[%z\1-\31"\\]', function(c)
        return string.format("\\u%04x", c:byte())
    end) .. '"'
end

local function encode(context)
    if not context then return end
    local fields, items = {}, {}
    local preedit = (context.preedit or ""):gsub("%s+$", ""):gsub("‸$", ""):gsub("[|^]$", ""):gsub("%s+$", "")
    if preedit ~= "" then fields[1] = '"preedit":' .. quote(preedit) end
    for _, text in ipairs(context.candidates or {}) do
        if text ~= "" then items[#items+1] = quote(text) end
        if #items == 3 then break end
    end
    if #items > 0 then fields[#fields+1] = '"candidates":[' .. table.concat(items, ",") .. ']' end
    if #fields > 0 then return "{" .. table.concat(fields, ",") .. "}" end
end

function M.query(state, route, input, context)
    local call = load_transport(state)
    if not call then return end
    local args = state.path and {state.path, route, input}
        or {tostring(state.port), state.token, route, input, tostring(state.timeout)}
    args[#args+1] = encode(context)
    local ok, reply = pcall(call, table.unpack(args))
    if ok and type(reply) == "string" and reply:match('"status"%s*:%s*"ready"') then
        return json_string(reply, "candidate")
    end
end
return M
