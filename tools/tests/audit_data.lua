-- Run from the data root with Lua 5.4: lua tools/tests/audit_data.lua
package.path = "./lua/?.lua;" .. package.path
local output
function yield(c) output[#output+1] = c end
function Candidate(kind, start, finish, text, comment)
    assert(type(text) == "string")
    return {type=kind, start=start, _end=finish, text=text, comment=comment,
            get_genuine=function(self) return self end}
end
local function stream(rows)
    local i = 0
    return {iter=function() return function() i=i+1; return rows[i] end end}
end
local function environment(values)
    values = values or {}
    local function get(_, key) return values[key] end
    local ctx = {set_property=function() end, get_property=function() return "" end,
                 get_option=get, input="", get_preedit=function(self) return {text=self.input} end}
    return {name_space="test", engine={context=ctx, schema={config={
        get_bool=get, get_int=get, get_string=get, get_list=get}}}}
end
local function seg(tag)
    return {start=3, _end=10, has_tag=function(_, t) return tag == t end}
end
local function run(f, ...)
    output = {}
    f(...)
    return output
end
local function list(rows)
    return {size=#rows, get_value_at=function(_, i) return {value=rows[i+1]} end}
end
local function init(name, values)
    local mod, env = require(name), environment(values)
    mod.init(env)
    return mod.func, env
end

local cap, env = require("autocap_filter"), environment()
for _, input in ipairs({"V(", "V[", "A%B", "HEL"}) do
    env.engine.context.input = input
    local row = run(cap, stream({Candidate("completion",3,10,"hello","")}), env)[1]
    assert(row.start == 3 and row._end == 10 and row.text == (input == "HEL" and "HELLO" or "Hello"))
end

local calc, ce = init("calculator")
init("calculator", {["test/trigger"]="X"})
local function calculate(code) return run(calc, code, seg("calculator"), ce) end
for _, code in ipairs({"vtrue","vsin","vand","Vtrue","Vsin","V999999999!","Vfact(1.5)"}) do
    assert(#calculate(code) == 0, code)
end
assert(#run(calc,"V2+2",seg("abc"),ce) == 0)
assert(tonumber(calculate("V170!")[1].text) > 1e306)
for _, fn in ipairs({"atan2","log10","ldexp","sinh","cosh","tanh"}) do math[fn] = nil end
for expr, expected in pairs({["atan2(1,0)"]=math.pi/2, ["log10(100)"]=2, ["ldexp(2,3)"]=16,
                             ["sinh(0)"]=0, ["cosh(0)"]=1, ["tanh(1000)"]=1}) do
    assert(math.abs(tonumber(calculate("V"..expr)[1].text)-expected) < 1e-10, expr)
end

local lunar, le = require("lunar"), environment()
for _, code in ipairs({"Node","Nginx","N2024","N20240230","N19000229","N21010101","N18990101"}) do
    assert(#run(lunar,code,seg("gregorian_to_lunar"),le) == 0, code)
end
assert(#run(lunar,"N20240210",seg("abc"),le) == 0)
assert(run(lunar,"N20240210",seg("gregorian_to_lunar"),le)[1].text:find("正月初一",1,true))
local lunar_segment = seg("gregorian_to_lunar")
for year = 1900, 2100 do
    local leap = year % 400 == 0 or (year % 4 == 0 and year % 100 ~= 0)
    local days = {31, leap and 29 or 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31}
    for month, length in ipairs(days) do
        for day = 1, length do
            local input = ("N%04d%02d%02d"):format(year, month, day)
            assert(#run(lunar,input,lunar_segment,le) == 3, input)
        end
    end
end
assert(#run(lunar,"nl",seg("abc"),le) == 3 and _G.LunarDate3 == nil)

local mark, off = init("is_in_user_dict", {test=false})
local _, on = init("is_in_user_dict")
local user = Candidate("user_phrase",0,2,"好","")
assert(run(mark,stream({user}),off)[1].comment == "")
assert(run(mark,stream({user}),on)[1].comment == "*")
user.comment="纠音"
assert(run(mark,stream({user}),on)[1].comment == "纠音")

local reduce, re = init("reduce_english_filter")
init("reduce_english_filter",{["test/mode"]="none"})
re.engine.context.input="and"
local en = Candidate("completion",0,3,"and","")
en.preedit="and"
assert(#run(reduce,stream({en}),re) == 1)
local cn = Candidate("phrase",0,3,"安","")
cn.preedit="an"
local rows=run(reduce,stream({en,cn,en}),re)
assert(#rows == 3 and rows[1] == cn and rows[2] == en)

local pin, pe = init("pin_cand_filter",{test=list({"broken","da zhuan\t专","da zhong\t众"}),pin_cand=true})
assert(#pe.pin_cands.dazhuan == 1 and #pe.pin_cands.dazh == 2)
pe.engine.context.input="dazh"
local function pinned(text)
    local c=Candidate("phrase",0,4,text,"")
    c.preedit="dazh"
    return c
end
rows=run(pin,stream({pinned("专"),pinned("专"),pinned("别"),pinned("众"),cn}),pe)
assert(rows[1].text == "专" and rows[2].text == "众" and #rows == 5)
assert(#run(pin,stream({user}),pe) == 1)

for _, value in ipairs({"","XX","|"}) do
    for _, name in ipairs({"inline_en_processor","inline_en_segmentor","inline_en_translator"}) do
        local f, e = init(name,{["inline_en/delimiter"]=value})
        assert(e.delimiter == (value == "|" and "|" or "`"))
        if name == "inline_en_translator" then
            assert(#run(f,e.delimiter:rep(2),seg("inline_en"),e) == 0)
        end
    end
end

rime_api={get_user_data_dir=function() return "." end, get_shared_data_dir=function() return "." end}
local real_open, real_time, real_loadlib = io.open, os.time, package.loadlib
local opens, clock, loads = 0, 10, 0
os.time=function() return clock end
io.open=function()
    opens=opens+1
    return {read=function() return '{"enabled":true,"port":123,"token":"'..("a"):rep(64)..'"}' end,
            close=function() end}
end
package.loadlib=function() loads=loads+1 end
local bridge=require("ai_fallback_bridge")
local state=bridge.state()
assert(state.port == 123 and bridge.state() == state and opens == 1)
clock=12
assert(bridge.state() ~= state and opens == 2)
bridge.query(state,"rewrite","abc")
bridge.query(state,"rewrite","abc")
assert(loads == 3)
local direct = {path="config", transport_file="qiwo_ai_transport_0123456789ab.so"}
bridge.query(direct,"rewrite","abc")
bridge.query(direct,"rewrite","abc")
assert(loads == 4)
direct.transport_file="qiwo_ai_transport_fedcba987654.so"
bridge.query(direct,"rewrite","abc")
assert(loads == 5)
clock=14
bridge.query(state,"rewrite","abc")
assert(loads == 8)
local reply, args
package.loadlib=function() return function(...) args={...}; if not reply then error("transport") end; return reply end end
package.loaded.ai_fallback_bridge=nil
bridge=require("ai_fallback_bridge")
assert(not bridge.query(state,"rewrite","abc"))
reply=[[{"status":"ready","candidate":"A\n\t\r\u4e2d\ud83d\ude00"}]]
assert(bridge.query(state,"rewrite","abc") == "A\n\t\r中😀")
assert(#args == 5)
bridge.query(direct,"rewrite","abc",{})
assert(#args == 3)
local hints={preedit="a bc‸",candidates={'中"\\\n',"乙","丙","丁"}}
bridge.query(direct,"rewrite","abc",hints)
assert(#args == 4 and args[4] == [=[{"preedit":"a bc","candidates":["中\u0022\u005c\u000a","乙","丙"]}]=])
local encoded=args[4]
bridge.query(state,"rewrite","abc",hints)
assert(#args == 6 and args[6] == encoded)
assert(bridge.valid("a|b","|") and not bridge.valid("a`b","|"))
io.open, os.time, package.loadlib = real_open, real_time, real_loadlib
local filter, fe = init("ai_fallback_translator",{["inline_en/delimiter"]="|"})
fe.engine.context.input="a|b"
bridge.state=function() return {auto=true, minimum=1} end
local captured
bridge.query=function(_,_,_,context) captured=context; return "安" end
assert(#run(filter,stream({cn}),fe) == 1)
assert(run(filter,stream({}),fe)[1].text == "安")
local ap=require("ai_fallback_processor")
KeyEvent=function(key) assert(key == "Control+Shift+G"); return {repr=function() return key end} end
fe.engine.context.update_notifier={connect=function() end}
ap.init(fe)
local rows={{text="甲",preedit="a b"},{type="ai_fallback",text="旧"},{text="乙"},{text="丙"},{text="丁"}}
local result=run(filter,stream(rows),fe)
assert(result[1]==rows[1] and result[2].text=="安" and result[6]==rows[5])
assert(captured.preedit=="a b" and table.concat(captured.candidates)=="甲乙丙")
local ctx=fe.engine.context
ctx.caret_pos=3
ctx.refresh_non_confirmed_composition=function() end
ctx.composition={empty=function() return false end,back=function()
    return {menu={get_candidate_at=function(_,i) return rows[i+1] end}}
end}
ctx.input="abc"
assert(ap.func(KeyEvent("Control+Shift+G"),fe)==1 and table.concat(captured.candidates)=="甲乙丙")
ctx.composition=nil
assert(ap.func(KeyEvent("Control+Shift+G"),fe)==1 and #captured.candidates==0)

local reads={}
io.open=function(path)
    reads[path]=(reads[path] or 0)+1
    return {lines=function() return function() end end, close=function() end}
end
local cfg={["grammar/language"]="wanxiang-lts-zh-hans",["inline_en/delimiter"]=""}
local gate, first=init("spelling_correction_gate",cfg)
local _, second=init("spelling_correction_gate",cfg)
local dict="./cn_dicts/base.dict.yaml"
run(gate,"abcd",seg("abc"),first)
assert(first.model_available and first.delimiter == "`" and not reads[dict])
cfg.spelling_correction=true
run(gate,"abcd",seg("abc"),first)
run(gate,"abcd",seg("abc"),second)
assert(reads[dict] == 1 and reads["./cn_dicts/8105.dict.yaml"] == 1)
io.open=real_open
local date, de = init("date_translator", {["test/datetime"]="clock"})
init("date_translator", {["test/datetime"]="other"})
assert(#run(date,"clock",seg("number"),de) == 0)
assert(run(date,"clock",seg("abc"),de)[1].text:match("[+-]%d%d:%d%d$"))

local number, ne = require("number_translator"), environment({["recognizer/patterns/number"]="^R"})
assert(#run(number,"R0",seg("abc"),ne) == 0)
assert(#run(number,"R0",seg("number"),environment()) == 0)
assert(#run(number,"R",seg("number"),ne) == 0)
assert(run(number,"R0",seg("number"),ne)[1].text == "〇")

local read_count=0
io.open=function()
    read_count=read_count+1
    return {lines=function() return ("词\tci yu\t1\t100%%\n"):gmatch("[^\n]+") end, close=function() end}
end
local correct, co=init("corrector",{test="[{comment}]",["speller/delimiter"]="%"})
init("corrector",{test="<{comment}>"})
assert(read_count == 1)
local word=Candidate("phrase",0,2,"词","［ci%yu］")
assert(run(correct,stream({word}),co)[1].comment == "[100%%]")
word.comment=nil
assert(run(correct,stream({word}),co)[1].comment == nil)
io.open=function() read_count=read_count+1 end
local hot, he=init("hot_en")
local after=read_count
init("hot_en")
assert(#run(hot,"abc",seg("abc"),he) == 0 and read_count == after)
io.open=real_open

local aux=require("aux_lookup_filter")
aux.aux_table={["好"]={"ab"}}
local ae=environment()
ae.engine.context.input="hao`a"
ae.trigger_key="`"
local scanned=0
local source={iter=function() return function()
    scanned=scanned+1
    assert(scanned <= 300)
    return Candidate("phrase",0,3,scanned == 1 and string.char(255) or "好","")
end end}
assert(#run(aux.func,source,ae) == 299 and scanned == 300)
print("Batch 2 Lua regression passed", _VERSION)
