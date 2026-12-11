local delimiter = require("inline_en_delimiter")
-- Final filter sees the native first candidate after ranking and deduplication.
local bridge = require("ai_fallback_bridge")
local M = {}
function M.init(env)
    env.delimiter = delimiter(env)
end
function M.tags_match(seg, env)
    return seg.start == 0 and seg._end == #env.engine.context.input and seg:has_tag("abc")
end
function M.func(input, env)
    local ctx = env.engine.context
    local code = ctx.input
    local manual = ctx:get_property("qiwo_ai_input") == code
    local state = bridge.valid(code, env.delimiter) and bridge.state()
    local text
    if state and manual then text = ctx:get_property("qiwo_ai_text")
    elseif state and state.auto and #code >= state.minimum then
        text = bridge.query(state, "async_query", code)
    end
    local function emit_ai()
        local cand = Candidate("ai_fallback", 0, #code, text, "[AI]")
        cand.preedit = code
        yield(cand)
    end
    if manual and text then emit_ai() end
    local first = true
    for cand in input:iter() do
        yield(cand)
        if first and not manual and text and text ~= cand.text then emit_ai() end
        first = false
    end
    if first and not manual and text then emit_ai() end
end
return M
