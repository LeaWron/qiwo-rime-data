-- The opt-in schema patch is the only entry point. No subprocess or shell.
local M = {}
local root = rime_api.get_user_data_dir() .. "/"
local transport
local function load_transport()
    if transport ~= nil then return transport end
    for _, ext in ipairs({"dylib", "dll", "so"}) do
        local call = package.loadlib(root .. "qiwo_ai_transport." .. ext, "qiwo_loopback")
        if call then transport = call; return call end
    end
    transport = false
end

local function read_state()
    local f = io.open(root .. "qiwo_ai_bridge.json", "rb")
    if not f then return end
    local data = f:read(2049)
    f:close()
    if not data or #data > 2048 or not data:match('"enabled"%s*:%s*true') then return end
    local function integer(key)
        return tonumber(data:match('"' .. key .. '"%s*:%s*(%d+)'))
    end
    local port = integer("port")
    local token = data:match('"token"%s*:%s*"(%x+)"')
    if not port or port < 1 or port > 65535 or not token or #token ~= 64 then return end
    return {port=port, token=token, timeout=integer("timeout_ms") or 1500,
            auto=data:match('"auto_long_sentence"%s*:%s*true') ~= nil,
            minimum=integer("auto_min_length") or 12}
end

local cached_state, checked_at
function M.state()
    local now = os.time()
    if not checked_at or now < checked_at or now - checked_at >= 2 then
        cached_state = read_state()
        checked_at = now
    end
    return cached_state
end

function M.valid(input, delimiter)
    local allowed = "^[a-zA-Z0-9 '%-" .. delimiter:gsub("(%W)", "%%%1") .. "]+$"
    return #input <= 256 and input:find("[A-Za-z]") and input:match(allowed)
end

function M.query(state, route, input)
    local call = load_transport()
    if not call then return end
    local ok, reply = pcall(call, tostring(state.port), state.token, route, input, tostring(state.timeout))
    if not ok or type(reply) ~= "string" or not reply:match('"status"%s*:%s*"ready"') then return end
    -- serde_json emits literal UTF-8. Decode quoted JSON strings without
    -- evaluating server output as Lua or interpreting it as Rime markup.
    local first = reply:match('"candidate"%s*:%s*"()')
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
return M
