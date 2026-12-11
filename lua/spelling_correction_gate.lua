local delimiter = require("inline_en_delimiter")
-- Bounded exact-decoder correction: both the saved option and an installed
-- Wanxiang model are required. Init probes the model. The first eligible
-- correction loads the shared dictionaries, before constructing a decoder.
local M = {}
local function open_data(name)
    return io.open(rime_api.get_user_data_dir() .. "/" .. name, "rb")
        or io.open(rime_api.get_shared_data_dir() .. "/" .. name, "rb")
end
local function compact(code)
    return (code:gsub("［", ""):gsub("］", ""):gsub("[%s']", ""))
end
local function canonical(cand)
    return (cand.comment or ""):match("^［([a-z ']+)］$")
end
-- One entry per data-directory pair for the lifetime of the Lua module.
local cache = {}
local function load_tables()
    local syllables, word_weights, neighbors = {}, {}, {}
    local file = open_data("cn_dicts/8105.dict.yaml")
    if file then
        for line in file:lines() do
            local code = line:match("^[^#\t]+\t([a-z]+)\t")
            if code then syllables[code] = true end
        end
        file:close()
    end
    -- A small static lexical prior keeps common complete words inside the hard
    -- decoder budget. The packed tables are shared across sessions.
    local buckets = {}
    local words = open_data("cn_dicts/base.dict.yaml")
    if words then
        for line in words:lines() do
            local code, weight = line:match("^[^#\t]+\t([a-z ]+)\t(%d+)")
            if code and tonumber(weight) >= 1000 then
                code = compact(code)
                local key = code:sub(1,2)
                buckets[key] = buckets[key] or {}
                table.insert(buckets[key], code .. "\t" .. weight .. "\n")
            end
        end
        words:close()
    end
    -- Packed immutable strings avoid hundreds of thousands of live Lua objects:
    -- librime-lua runs a full GC when a translation coroutine is destroyed.
    for key, rows in pairs(buckets) do word_weights[key] = "\n" .. table.concat(rows) end
    -- Physical QWERTY layout, including diagonal neighbors absent from librime's
    -- horizontal-only map. Shared by substitution and adjacent extra-key guards.
    local positions = {}
    for row, text in ipairs({"qwertyuiop", "asdfghjkl", "zxcvbnm"}) do
        local offset = ({0, 0.25, 0.75})[row]
        for column = 1, #text do positions[text:sub(column,column)] = {column + offset, row} end
    end
    for key, p in pairs(positions) do
        neighbors[key] = {}
        for other, q in pairs(positions) do
            if key ~= other and math.abs(p[1]-q[1]) <= 1.05 and math.abs(p[2]-q[2]) <= 1 then
                neighbors[key][other] = true
            end
        end
    end
    return {syllables = syllables, word_weights = word_weights, neighbors = neighbors}
end

function M.init(env)
    local config = env.engine.schema.config
    env.model_available = false
    if config:get_string("grammar/language") == "wanxiang-lts-zh-hans" then
        env.cache_key = rime_api.get_user_data_dir() .. "\0" .. rime_api.get_shared_data_dir()
        local model = open_data("wanxiang-lts-zh-hans.gram")
        if model then
            model:close()
            env.model_available = true
        end
    end
    env.engine.context:set_property("qiwo_correction_available", env.model_available and "1" or "0")
    env.engine.context:set_property("qiwo_correction_queries", "0")
    env.queries = 0
    env.delimiter = delimiter(env)
    env.max_length = config:get_int("pinyin_correct/max_input_length") or 24
end
-- Minimum syllable counts at every complete prefix/suffix boundary. No decoder.
local function prefix_boundaries(input, syllables)
    local n, pref = #input, {[0]=0}
    for i = 1, n do
        for size = 1, math.min(6, i) do
            local previous = pref[i-size]
            if previous and syllables[input:sub(i-size+1,i)] then
                pref[i] = math.min(pref[i] or math.huge, previous+1)
            end
        end
    end
    return pref
end
local function boundaries(input, syllables)
    local pref = prefix_boundaries(input, syllables)
    local n, suff = #input, {[#input+1]=0}
    for i = n, 1, -1 do
        for size = 1, math.min(6,n-i+1) do
            local following = suff[i+size]
            if following and syllables[input:sub(i,i+size-1)] then
                suff[i] = math.min(suff[i] or math.huge, following+1)
            end
        end
    end
    return pref, suff
end
local function is_complete_pinyin(input, env)
    local pref = prefix_boundaries(input, env.syllables)
    return pref[#input]
end
-- Comments are presentation, not a correctness prerequisite. Prefer the actual
-- decoder spelling; reconstruct only a complete, character-aligned exact code.
local function candidate_spelling(cand, env, code)
    local comment = canonical(cand)
    if comment then return comment end
    local tokens = {}
    local preedit = cand.preedit or ""
    if preedit:match("^[a-z ']+$") then
        for syllable in preedit:gmatch("[^ ']+") do
            if not env.syllables[syllable] then tokens = {}; break end
            tokens[#tokens+1] = syllable
        end
        if #tokens > 0 then return table.concat(tokens, " ") end
    end
    if not code then return end
    local pref = prefix_boundaries(code, env.syllables)
    if not pref[#code] or pref[#code] ~= utf8.len(cand.text) then return end
    local position = #code
    while position > 0 do
        for size = 1, math.min(6,position) do
            local syllable = code:sub(position-size+1,position)
            if pref[position-size] == pref[position]-1 and env.syllables[syllable] then
                table.insert(tokens,1,syllable)
                position = position-size
                break
            end
        end
    end
    return table.concat(tokens, " ")
end
local function word_weight(code, env)
    local bucket = env.word_weights[code:sub(1,2)] or ""
    local weight, offset = 0, 1
    while true do
        local _, finish = bucket:find("\n" .. code .. "\t", offset, true)
        if not finish then return weight end
        weight = math.max(weight, tonumber(bucket:match("^(%d+)", finish+1)) or 0)
        offset = finish+1
    end
end
local function first(translation)
    if translation then for cand in translation:iter() do return cand end end
end
local function strong_exact(cand, finish, input, env)
    if not cand or cand._end ~= finish then return false end
    -- A leading initial/zh/ch/sh is intentional mixed full/abbreviated pinyin.
    -- Do not reinterpret zh'guo (中国) as zu'guo (祖国), for example.
    local leading = (cand.preedit or ""):match("^([a-z]+)")
    if (cand.type == "phrase" or cand.type == "user_phrase") and leading and (leading:match("^[bpmfdtnlgkhjqxzcsryw]$") or leading == "zh" or leading == "ch" or leading == "sh") then return true end
    if (cand.type == "phrase" or cand.type == "user_phrase") and cand.quality >= 2 then
        local spelling = candidate_spelling(cand, env, input)
        -- Preserve complete native spellings (including existing same-length
        -- algebra aliases). An interior initial expanded to a longer spelling
        -- is not a strong exact match: ni'j'hao must not block deleting extra j.
        if spelling and #compact(spelling) == #input then return true end
    end
    if cand.type == "sentence" and utf8.len(cand.text) >= 4 then
        for syllable in (cand.preedit or ""):gmatch("[^ ']+") do
            if not env.syllables[syllable] then return false end
        end
        return true
    end
    return false
end
function M.func(input, seg, env)
    if not env.model_available or not env.engine.context:get_option("spelling_correction") then return end
    -- Mixed spans retain native Chinese selection; only correct standalone input.
    if env.engine.context.input:find(env.delimiter, 1, true) then return end
    if not seg:has_tag("abc") or not input:match("^[a-z]+$") or #input < 4 or #input > env.max_length then return end
    if not env.syllables then
        local tables = cache[env.cache_key] or load_tables()
        cache[env.cache_key] = tables
        env.syllables, env.word_weights, env.neighbors = tables.syllables, tables.word_weights, tables.neighbors
    end
    local pref_ok, suff_ok = boundaries(input, env.syllables)
    -- Short strings can be valid syllables yet contain a typo (gong/xu/o).
    -- Leave complete sentences entirely to the normal translator.
    if pref_ok[#input] and pref_ok[#input] >= 4 then return end
    local edits, generated = {}, {}
    local function propose(code, kind, position)
        if code == input or generated[code] then return end
        -- An edit can only repair syllables touching it. Both unchanged sides
        -- must have a legal boundary within the maximum syllable length.
        local prefix, suffix = false, false
        for i = math.max(0,position-6), position-1 do
            if pref_ok[i] then prefix = true; break end
        end
        for i = position+1, math.min(#input+1,position+8) do
            if suff_ok[i] then suffix = true; break end
        end
        if not prefix or not suffix then return end
        generated[code] = true
        local count = is_complete_pinyin(code, env)
        if count then
            local near = 0
            for boundary = math.max(0,position-6), position-1 do
                if pref_ok[boundary] then near = math.max(near,boundary) end
            end
            edits[#edits+1] = {code=code,kind=kind,count=count,near=near,weight=word_weight(code,env)}
        end
    end
    for position = 1, #input do
        for key in pairs(env.neighbors[input:sub(position,position)] or {}) do
            propose(input:sub(1,position-1)..key..input:sub(position+1), "substitution", position)
        end
        if position < #input then
            local left, right = input:sub(position,position), input:sub(position+1,position+1)
            if left == right or (env.neighbors[left] and env.neighbors[left][right]) then
                propose(input:sub(1,position-1)..input:sub(position+1), "insertion", position)
                propose(input:sub(1,position)..input:sub(position+2), "insertion", position)
            end
            if left ~= right then
                propose(input:sub(1,position-1)..right..left..input:sub(position+2), "transposition", position)
            end
        end
    end
    if #edits == 0 then return end
    table.sort(edits, function(a,b)
        local aw, bw = a.weight, b.weight
        if (aw > 0) ~= (bw > 0) then return aw > 0 end
        if a.count ~= b.count then return a.count < b.count end
        if aw ~= bw then return aw > bw end
        if a.near ~= b.near then return a.near > b.near end
        return a.code < b.code
    end)
    if not env.exact then env.exact = Component.Translator(env.engine, "pinyin_exact_hint", "script_translator") end
    local function query(code, query_seg)
        env.queries = env.queries + 1
        env.engine.context:set_property("qiwo_correction_queries", tostring(env.queries))
        return first(env.exact:query(code, query_seg))
    end
    local exact = query(input, seg)
    if strong_exact(exact, seg._end, input, env) then return end
    local rows, seen = {}, {}
    local function collect(cand, code, kind)
        local finish = code and (seg.start + #code) or seg._end
        if not cand or cand._end ~= finish or cand.type == "completion" then return end
        local display = candidate_spelling(cand, env, code)
        if not display then return end
        local spelling = compact(display)
        if code and spelling ~= code then return end
        if cand.quality < 2 then return end
        if kind == "insertion" or kind == "transposition" then
            -- Require complete canonical pinyin, not abbreviations or English.
            for syllable in display:gmatch("[^ ']+") do
                if not env.syllables[syllable] then return end
            end
        end
        if exact and cand.text == exact.text then return end
        -- Normalize the exact fallback to pinyin_correct's lower initial quality.
        local quality = cand.quality - (code and 0.1 or 0)
        if code and #code < #input then
            -- ScriptTranslator uses the original context length in its quality
            -- ratio. Restore full-span quality for a verified shorter spelling;
            -- the extra-key edit is already constrained and need not be counted
            -- again as an abbreviation penalty.
            quality = quality + (1 - #code / #input)
        end
        if not seen[cand.text] or quality > seen[cand.text].quality then
            seen[cand.text] = {cand=cand, quality=quality, spelling=spelling, display=display}
        end
    end
    -- One original lookup plus at most four correction lookups: <=5 per key.
    for index = 1, math.min(4, #edits) do
        local edit = edits[index]
        local query_seg = Segment(seg.start, seg.start + #edit.code)
        query_seg.tags = Set({"abc"})
        collect(query(edit.code, query_seg), edit.code, edit.kind)
    end
    for _, row in pairs(seen) do rows[#rows+1] = row end
    table.sort(rows, function(a,b)
        if a.quality ~= b.quality then return a.quality > b.quality end
        if a.spelling ~= b.spelling then return a.spelling < b.spelling end
        return a.cand.text < b.cand.text
    end)
    local exact_spelling = exact and candidate_spelling(exact, env, input)
    for index, row in ipairs(rows) do
        if index > 4 then break end
        local comment = ""
        if env.engine.context:get_option("spelling_correction_comment") then
            comment = row.cand.comment or ""
            if comment == "" then comment = "［" .. row.display .. "］" end
        end
        local candidate = Candidate("spelling_correction", seg.start, seg._end,
                                    row.cand.text, comment)
        candidate.preedit = input -- Never replace the user's typed spelling.
        candidate.quality = row.quality
        if exact and exact._end == seg._end and exact.quality > 0 and exact_spelling and compact(exact_spelling) == input then
            candidate.quality = math.min(candidate.quality, exact.quality - 0.01)
        end
        yield(candidate)
    end
end
return M
