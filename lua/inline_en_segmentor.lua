-- Keep Chinese and literal spans as native independent Rime segments. Returning
-- false seals each boundary before abc_segmentor can merge across a delimiter.
local M = {}
function M.init(env)
    env.delimiter = env.engine.schema.config:get_string("inline_en/delimiter") or "`"
end
function M.func(segs, env)
    local start, input = segs:get_current_start_position(), segs.input
    -- The native punctuator temporarily stages a single idle delimiter.
    -- Keep its punctuation segment instead of stealing it as inline English.
    if input == env.delimiter then return true end
    if not input:find(env.delimiter, 1, true) or start >= #input then return true end
    local literal = input:sub(start + 1, start + 1) == env.delimiter
    local boundary
    if literal then
        local closing = input:find(env.delimiter, start + 2, true)
        boundary = closing or #input
    else
        local opening = input:find(env.delimiter, start + 1, true)
        boundary = opening and opening - 1 or #input
    end
    local seg = Segment(start, boundary)
    seg.tags = Set({literal and "inline_en" or "abc"})
    segs:add_segment(seg)
    return false
end
return M
