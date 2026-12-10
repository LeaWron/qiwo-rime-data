-- Only the explicit whole-sentence shortcut may join backtick literal spans.
return function(segs, env)
    local code = segs.input
    if segs:get_current_start_position() ~= 0 or not code:find("`", 1, true)
        or env.engine.context:get_property("qiwo_ai_input") ~= code then return true end
    local seg = Segment(0, #code)
    seg.tags = Set({"abc"})
    segs:add_segment(seg)
    return false
end
