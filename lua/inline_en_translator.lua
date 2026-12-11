local delimiter = require("inline_en_delimiter")
-- Translate exactly one literal span. Chinese menus, paging and selection are
-- owned entirely by the native script_translator, never manually concatenated.
local M = {}
function M.init(env)
    env.delimiter = delimiter(env)
end
function M.func(input, seg, env)
    if not seg:has_tag("inline_en") then return end
    -- Only a just-opened in-sentence span needs a visible delimiter preview.
    -- A standalone delimiter is punctuation and never translated here.
    if input == env.delimiter and seg.start == 0 then return end
    local text = input:sub(2)
    if #input > 1 and input:sub(-1) == env.delimiter then
        text = text:sub(1, -2)
    elseif input == env.delimiter then
        text = env.delimiter
    end
    if text == "" then return end
    local candidate = Candidate("inline_en", seg.start, seg._end, text, "")
    candidate.preedit = input
    candidate.quality = 100
    yield(candidate)
end
return M
