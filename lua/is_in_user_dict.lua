local M = {}

function M.init(env)
    local config = env.engine.schema.config
    env.name_space = env.name_space:gsub('^*', '')
    env.enabled = config:get_bool(env.name_space) ~= false
end

function M.func(input, env)
    for cand in input:iter() do
        if env.enabled and (cand.comment or "") == "" then
            if cand.type == "user_phrase" then cand.comment = "*" end
            if cand.type == "sentence" then cand.comment = "∞" end
        end
        yield(cand)
    end
end

return M
