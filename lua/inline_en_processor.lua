-- Capture raw ASCII inside a configured literal delimiter, before the speller.
-- Outside a literal, ordinary punctuation/selection/editing remains with Rime.
local M = {}
function M.init(env)
    env.delimiter = env.engine.schema.config:get_string("inline_en/delimiter") or "`"
    assert(#env.delimiter == 1 and env.delimiter:match("%p"), "inline_en/delimiter must be one ASCII punctuation character")
end
function M.func(key, env)
    local ctx = env.engine.context
    if key:release() or key:ctrl() or key:alt() or key:super() or ctx:get_option("ascii_mode") then return 2 end
    local code = key.keycode
    if code < 32 or code > 126 then return 2 end
    local ch = string.char(code)
    local prefix = ctx.input:sub(1, ctx.caret_pos)
    local count, pos = 0, 1
    while true do
        local at = prefix:find(env.delimiter, pos, true)
        if not at then break end
        count, pos = count + 1, at + 1
    end
    if ch == env.delimiter or count % 2 == 1 or (count > 0 and ch:match("%a")) then
        -- A standalone delimiter followed by Space commits the punctuation.
        if prefix == env.delimiter and ch == " " then
            env.engine:commit_text(env.delimiter)
            ctx:clear()
        else
            ctx:push_input(ch)
        end
        return 1
    end
    return 2
end
return M
