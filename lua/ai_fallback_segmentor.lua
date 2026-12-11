local delimiter = require("inline_en_delimiter")
-- Only the explicit whole-sentence shortcut may join backtick literal spans.
local M = {}
function M.init(env)
    env.delimiter = delimiter(env)
end
function M.func(segs, env)
    local code = segs.input
    if segs:get_current_start_position() ~= 0 or not code:find(env.delimiter, 1, true)
        or env.engine.context:get_property("qiwo_ai_input") ~= code then return true end
    local seg = Segment(0, #code)
    seg.tags = Set({"abc"})
    segs:add_segment(seg)
    return false
end
return M
