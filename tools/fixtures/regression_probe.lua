-- Test-only observer, injected into isolated regression schemas, never deployed.
local function quote(value)
    return '"' .. tostring(value):gsub('\\','\\\\'):gsub('"','\\"'):gsub('\n','\\n'):gsub('\r','\\r'):gsub('\t','\\t') .. '"'
end
local function candidate(cand)
    return '{"text":' .. quote(cand.text) .. ',"type":' .. quote(cand.type) .. ',"genuine_type":' .. quote(cand:get_genuine().type) .. ',"preedit":' .. quote(cand.preedit or "") .. ',"comment":' .. quote(cand.comment or "") .. '}'
end
return function(key, env)
    if key:repr() ~= "F12" then return 2 end
    local ctx, rows = env.engine.context, {}
    for _, seg in ipairs(ctx.composition:toSegmentation():get_segments()) do
        if seg._end > seg.start then
            local candidates = {}
            if seg.menu then
                seg.menu:prepare(8)
                for i = 0, 7 do
                    local cand = seg:get_candidate_at(i)
                    if not cand then break end
                    candidates[#candidates+1] = candidate(cand)
                end
            end
            rows[#rows+1] = '{"start":' .. seg.start .. ',"end":' .. seg._end .. ',"tag":' .. quote(seg:has_tag("inline_en") and "inline_en" or (seg:has_tag("abc") and "abc" or "other")) .. ',"status":' .. quote(seg.status) .. ',"candidates":[' .. table.concat(candidates, ',') .. ']}'
        end
    end
    ctx:set_property("qiwo_regression_probe", '{"is_composing":' .. tostring(ctx:is_composing()) .. ',"input":' .. quote(ctx.input) .. ',"segments":[' .. table.concat(rows, ',') .. ']}')
    return 1
end
