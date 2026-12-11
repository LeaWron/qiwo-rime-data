-- Exact standalone hotword candidates for both schemas. They do not enter the
-- flypy decoder graph, and completion/Chinese sentence decoding is unaffected.
local M = {}
local cache = {}
function M.init(env)
    local key = rime_api.get_user_data_dir() .. "\0" .. rime_api.get_shared_data_dir()
    env.words = cache[key]
    if env.words then return end
    env.words = {}
    cache[key] = env.words
    local file = io.open(rime_api.get_user_data_dir() .. "/hotwords/qiwo_hot_en.dict.yaml", "r")
        or io.open(rime_api.get_shared_data_dir() .. "/hotwords/qiwo_hot_en.dict.yaml", "r")
    if not file then return end
    local body = false
    for line in file:lines() do
        if line == "..." then body = true
        elseif body and line:sub(1, 1) ~= "#" then
            local text, code = line:match("^([^\t]+)\t([^\t]+)")
            if text and code then env.words[code:lower()] = text end
        end
    end
    file:close()
end
function M.func(input, seg, env)
    if not seg:has_tag("abc") then return end
    local text = env.words[input:lower()]
    if text then
        local cand = Candidate("hot_en", seg.start, seg._end, text, "")
        cand.quality = 10
        yield(cand)
    end
end
return M
