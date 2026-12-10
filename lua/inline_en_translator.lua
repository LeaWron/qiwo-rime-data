-- Translate exactly one literal span. Chinese menus, paging and selection are
-- owned entirely by the native script_translator, never manually concatenated.
local M = {}
function M.init(env)
    env.delimiter = env.engine.schema.config:get_string("inline_en/delimiter") or "`"
end
function M.func(input, seg, env)
    if not seg:has_tag("inline_en") then return end
    local text
    if input == env.delimiter then
        text = input
    else
        text = input:sub(2)
        if #input > 1 and input:sub(-1) == env.delimiter then text = text:sub(1, -2) end
    end
    local candidate = Candidate("inline_en", seg.start, seg._end, text, "")
    candidate.preedit = input
    candidate.quality = 100
    yield(candidate)
end
return M
