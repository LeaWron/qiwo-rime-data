-- The opt-in schema patch is the only entry point. No subprocess or shell.
local M = {}
local root = rime_api.get_user_data_dir() .. "/"
local transport
local function load_transport()
    if transport then return transport end
    for _, ext in ipairs({"dylib", "dll", "so"}) do
        local call = package.loadlib(root .. "qiwo_ai_transport." .. ext, "qiwo_loopback")
        if call then transport = call; return call end
    end
end

function M.state()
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

function M.valid(input)
    return #input <= 256 and input:find("[A-Za-z]") and input:match("^[a-zA-Z0-9 '`%-]+$")
end

function M.query(state, route, input)
    local call = load_transport()
    if not call then return end
    local reply = call(tostring(state.port), state.token, route, input, tostring(state.timeout))
    if not reply or not reply:match('"status"%s*:%s*"ready"') then return end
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
            if c ~= '"' and c ~= '\\' and c ~= '/' then return end
        end
        chars[#chars+1] = c
        i = i+1
    end
end
return M
