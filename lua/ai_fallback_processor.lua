local delimiter = require("inline_en_delimiter")
local bridge = require("ai_fallback_bridge")
local M = {}
function M.init(env)
    env.delimiter = delimiter(env)
    env.hotkey = KeyEvent(env.engine.schema.config:get_string("ai_fallback/hotkey") or "Control+Shift+G"):repr():lower()
    env.observer = env.engine.context.update_notifier:connect(function(ctx)
        local code = ctx:get_property("qiwo_ai_input")
        if code ~= "" and ctx.input ~= code then ctx:set_property("qiwo_ai_input", "") end
    end)
end
function M.fini(env) env.observer:disconnect() end
function M.func(key, env)
    local ctx = env.engine.context
    if key:repr():lower() ~= env.hotkey then
        return 2
    end
    local code = ctx.input
    if not bridge.valid(code, env.delimiter) or ctx.caret_pos ~= #code or ctx:get_option("ascii_mode") then return 2 end
    local state = bridge.state()
    if not state then return 2 end
    local text = bridge.query(state, "rewrite", code)
    if text then
        local segmented = code:find(env.delimiter, 1, true) ~= nil
        if segmented then ctx:clear() end
        ctx:set_property("qiwo_ai_text", text)
        ctx:set_property("qiwo_ai_input", code)
        if segmented then ctx:push_input(code)
        else ctx:refresh_non_confirmed_composition() end
    end
    return 1
end
return M
