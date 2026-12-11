#!/usr/bin/env python3
"""校验这份分发数据的内部一致性。

这个仓库被五个端同时消费（qiwo-win / qiwo-mac / qiwo-ibus / qiwo-android，
以及 qiwo-sync-core 的共享目录自检），一个坏掉的 YAML 或一处引用不到的 lua
会同时发给所有客户端，而且往往要到用户机器上部署失败才暴露。

覆盖的都是已经真实发生过、或差一点发生的问题：

* YAML 解析失败——批量改 schema 的脚本用 `\\s*` 匹配缩进时吞掉了前导换行，
  把 rime_frost_wubi86.schema.yaml 改坏过一次，靠人眼才发现。
* schema_list 里的方案没有对应文件。
* 分发的方案缺 auto_commit_spacing 开关——「自动空格状态按设备记忆」全靠它。
* `lua_translator@*foo` 引用了 lua/ 下不存在的脚本。qiwo-ibus 的 CMake 就因为
  FILES_MATCHING 里漏了 `*.lua`，装出过一批引用 31 个不存在脚本的方案。
* GPL-3 §4/§5(a)：LICENSE 与改动声明必须在仓库里，各端打包时才拷得到。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - CI 会装上
    sys.exit("需要 PyYAML: pip install pyyaml")

ROOT = Path(__file__).resolve().parent.parent

# Rime 词典是「YAML 头 + `...` + TSV 正文」，整份喂给 YAML 解析器必然失败。
DOC_END = re.compile(r"^\.\.\.\s*$", re.M)

# lua_translator@*date_translator / lua_filter@*corrector@xxx / lua_processor@*v_filter
LUA_REF = re.compile(r"lua_(?:translator|filter|processor|segmentor)@\*([A-Za-z0-9_./]+)")

errors: list[str] = []
warnings: list[str] = []


def fail(msg: str) -> None:
    errors.append(msg)


class RimeLoader(yaml.SafeLoader):
    """按 librime 用的 yaml-cpp 的宽松度来解析，而不是 PyYAML 的默认严格度。

    这里的目标是「这份数据 librime 读不读得了」，所以凡是 yaml-cpp 接受、
    PyYAML 拒绝的写法都要放行——否则校验器会把上游正常工作的数据判成坏的，
    进而诱使人去「修」根本没坏的东西。
    """


# `calculator: {prefix: =}`（rime_frost_t9 等）。PyYAML 把裸 `=` 解析成 YAML 1.1
# 的 tag:yaml.org,2002:value 并因为没有构造器而报错；yaml-cpp 当普通字符串。
RimeLoader.add_constructor(
    "tag:yaml.org,2002:value", lambda loader, node: loader.construct_scalar(node)
)


def load_yaml(path: Path) -> dict | None:
    """解析一份 Rime YAML。词典只解析 `...` 之前的头部。"""
    text = path.read_text(encoding="utf-8")
    if path.name.endswith(".dict.yaml"):
        m = DOC_END.search(text)
        if not m:
            fail(f"{path.relative_to(ROOT)}: 词典缺少 `...` 文档结束标记")
            return None
        text = text[: m.start()]

    # 上游 rime-frost 的 pin_cand_filter 用字面 tab 作字段分隔符
    # （`- q<TAB>去 其实 岂不是`，7 个方案里都有）。YAML 规范不允许 tab 出现在
    # token 起始位置，PyYAML 的扫描器据此直接报错，而 yaml-cpp 接受并照常工作。
    # 我们只关心结构（switches / schema_list / lua 引用），把 tab 当空白处理，
    # 既不改数据也不会把正常数据判成坏的。
    text = text.replace("\t", " ")

    try:
        return yaml.load(text, Loader=RimeLoader)
    except yaml.YAMLError as exc:
        fail(f"{path.relative_to(ROOT)}: YAML 解析失败: {exc}")
        return None


def check_all_yaml_parses() -> dict[Path, dict]:
    parsed: dict[Path, dict] = {}
    for path in sorted(ROOT.rglob("*.yaml")):
        if ".git" in path.parts:
            continue
        doc = load_yaml(path)
        if isinstance(doc, dict):
            parsed[path] = doc
        elif doc is not None:
            fail(f"{path.relative_to(ROOT)}: 顶层不是映射")
    return parsed


def check_default_yaml(parsed: dict[Path, dict]) -> list[str]:
    """返回 schema_list 里分发的方案 id。"""
    default = parsed.get(ROOT / "default.yaml")
    if default is None:
        fail("default.yaml 缺失或无法解析")
        return []

    switcher = default.get("switcher") or {}
    if "F4" not in (switcher.get("hotkeys") or []):
        fail("default.yaml: switcher/hotkeys 缺少 F4（Qiwo 的方案选单热键）")

    save_options = switcher.get("save_options") or []
    if "auto_commit_spacing" not in save_options:
        fail(
            "default.yaml: switcher/save_options 缺少 auto_commit_spacing。"
            "这是「自动空格状态按设备记忆」的唯一机制，缺了开关一关机就忘。"
        )

    ids = [e["schema"] for e in (default.get("schema_list") or []) if isinstance(e, dict) and "schema" in e]
    if not ids:
        fail("default.yaml: schema_list 为空")
    return ids


def resolve_switch(schema_id: str, parsed: dict[Path, dict], seen: set[str]) -> bool:
    """方案自身或其 __include 链上是否定义了 auto_commit_spacing 开关。"""
    if schema_id in seen:
        return False
    seen.add(schema_id)

    path = ROOT / f"{schema_id}.schema.yaml"
    doc = parsed.get(path)
    if doc is None:
        return False

    for sw in doc.get("switches") or []:
        if isinstance(sw, dict) and sw.get("name") == "auto_commit_spacing":
            states = sw.get("states") or []
            if len(states) != 2:
                fail(f"{path.name}: auto_commit_spacing 的 states 应有 2 项，实际 {len(states)}")
            return True

    # `__include: rime_frost.schema.yaml:/` 或 `__include: bopomofo.schema:/`
    inc = doc.get("__include")
    if isinstance(inc, str):
        base = inc.split(":")[0].removesuffix(".schema.yaml").removesuffix(".schema")
        return resolve_switch(base, parsed, seen)
    return False


def check_distributed_schemas(ids: list[str], parsed: dict[Path, dict]) -> None:
    for schema_id in ids:
        path = ROOT / f"{schema_id}.schema.yaml"
        if not path.exists():
            fail(f"default.yaml 的 schema_list 引用了不存在的方案: {path.name}")
            continue
        if not resolve_switch(schema_id, parsed, set()):
            fail(
                f"{path.name}: 分发的方案没有 auto_commit_spacing 开关"
                "（自身或 __include 链上都没有），该方案下自动空格无法切换也无法记忆"
            )


def check_lua_references() -> None:
    lua_dir = ROOT / "lua"
    for path in sorted(ROOT.glob("*.schema.yaml")):
        text = path.read_text(encoding="utf-8")
        for name in sorted(set(LUA_REF.findall(text))):
            # `*corrector@xxx` 这类带参数的，取 @ 之前的脚本名
            script = name.split("@")[0]
            candidates = [lua_dir / f"{script}.lua", lua_dir / script / "init.lua"]
            if not any(c.exists() for c in candidates):
                fail(f"{path.name}: 引用了不存在的 lua 脚本 lua/{script}.lua")


def check_platform_layer() -> None:
    # 各方案 engine/processors 里的编辑器是 `__include: qiwo_platform:/editor`：
    # 文件缺失会让全部方案编译失败（librime 沿用旧 build，静默出错），所以根目录的
    # 移动端默认值必须在；桌面覆盖版也必须在（桌面三端打包时覆盖为 qiwo_platform.yaml）。
    for name, editor in (("qiwo_platform.yaml", "express_editor"), ("qiwo_platform.desktop.yaml", "express_editor")):
        path = ROOT / name
        if not path.exists():
            fail(f"缺少平台层文件 {name}")
            continue
        doc = load_yaml(path)
        got = doc.get("editor") if isinstance(doc, dict) else None
        if got != editor:
            fail(f"{name}: editor 应为 {editor}，实际 {got!r}")
    for path in sorted(ROOT.glob("rime_frost*.schema.yaml")):
        text = path.read_text(encoding="utf-8")
        if "fluid_editor" in text or "express_editor" in text:
            fail(f"{path.name}: 编辑器要经 __include: qiwo_platform:/editor 按端选择，不要写死")

def check_symbols_dual_prefix() -> None:
    # 符号触发：全拼系 v 前缀（手机打不出 /），桌面老习惯与双拼系 / 前缀（v 是双拼声母键）。
    # 两种前缀都要能用，符号表就得两种键都有——tools/symbols_dual_prefix.py 维护，这里防漂移。
    doc = load_yaml(ROOT / "symbols_v.yaml")
    table = doc.get("symbols") if isinstance(doc, dict) else None
    if not isinstance(table, dict):
        fail("symbols_v.yaml: 没有 symbols 映射")
        return
    for key, value in table.items():
        if not isinstance(key, str) or len(key) < 2 or key[0] not in "v/":
            continue
        twin = ("/" if key[0] == "v" else "v") + key[1:]
        if twin not in table:
            fail(f"symbols_v.yaml: {key!r} 缺另一种前缀的键 {twin!r}（跑 tools/symbols_dual_prefix.py）")
        elif table[twin] != value:
            fail(f"symbols_v.yaml: {key!r} 与 {twin!r} 的符号列表不一致")
    text = (ROOT / "rime_frost.schema.yaml").read_text(encoding="utf-8")
    if 'punct: "^[/v](' not in text:
        fail("rime_frost.schema.yaml: recognizer/patterns/punct 应同时响应 / 与 v 前缀（^[/v](...)$）")

def check_license_files() -> None:
    # 数据是 GPL-3.0：§4 要求许可证随分发，§5(a) 要求声明改动。
    # 各端打包时从这里拷（build.bat 的 LICENSE.rime-data.txt、CMake 的
    # install(FILES ... RENAME)、Makefile 的 stage-shared-data），源头缺了就都缺。
    for name in ("LICENSE", "QIWO-CHANGES.md"):
        if not (ROOT / name).exists():
            fail(f"缺少 {name}（GPL-3 §4/§5(a) 要求随分发提供）")


def check_opencc_present() -> None:
    # librime 在 shared_data_dir 下找 opencc/。各端都直接分发这一份。
    required = ["TSCharacters.ocd2", "TSPhrases.ocd2", "STCharacters.ocd2"]
    missing = [n for n in required if not (ROOT / "opencc" / n).exists()]
    if missing:
        fail(f"opencc/ 缺少标准转换数据: {', '.join(missing)}")


def check_grammar_and_dictionaries(parsed: dict[Path, dict]) -> None:
    expected = {
        "qiwo_grammar.yaml": {"language": "zh-moqi", "non_collocation_penalty": -4},
        "qiwo_grammar.wanxiang.yaml": {
            "language": "wanxiang-lts-zh-hans", "collocation_max_length": 6,
            "collocation_min_length": 2, "collocation_penalty": -14,
            "non_collocation_penalty": -6, "weak_collocation_penalty": -100,
            "rear_penalty": -18,
        },
    }
    for name, grammar in expected.items():
        doc = parsed.get(ROOT / name)
        if not doc or doc.get("grammar") != grammar:
            fail(f"{name}: 缺失或语法配置不符合发布模板 {grammar}")
    for name in ("rime_frost", "rime_frost_double_pinyin_flypy"):
        doc = parsed.get(ROOT / f"{name}.schema.yaml", {})
        if doc.get("grammar") != {"__include": "qiwo_grammar:/grammar"}:
            fail(f"{name}: grammar 必须引用 qiwo_grammar:/grammar")
        translator = doc.get("translator") or {}
        if translator.get("max_homophones") != 8 or "grammar_penalty" in translator:
            fail(f"{name}: max_homophones 必须为 8，且不得使用无效 grammar_penalty")
    tables = parsed.get(ROOT / "rime_frost.dict.yaml", {}).get("import_tables", [])
    cells = [t for t in tables if t.startswith("cn_dicts_cell/")]
    if set(cells) != {"cn_dicts_cell/idiom", "cn_dicts_cell/exthot"}:
        fail("rime_frost.dict.yaml: 默认细胞层必须仅为 idiom/exthot")
    for path, doc in parsed.items():
        for table in doc.get("import_tables", []):
            if not (ROOT / f"{table}.dict.yaml").is_file():
                fail(f"{path.relative_to(ROOT)}: import_tables 缺少 {table}.dict.yaml")
        if path.name.endswith(".schema.yaml"):
            for dependency in (doc.get("schema") or {}).get("dependencies", []):
                if not (ROOT / f"{dependency}.schema.yaml").is_file():
                    fail(f"{path.name}: 缺少依赖方案 {dependency}")


def check_hotwords_and_inline(parsed: dict[Path, dict]) -> None:
    from build_hotwords import HAN, Pronouncer, entries, read_inbox, pinyin_syllables
    from build_en_inline import SHORT

    full = parsed.get(ROOT / "rime_frost.dict.yaml", {}).get("import_tables", [])
    double = parsed.get(ROOT / "rime_frost_flypy.dict.yaml", {}).get("import_tables", [])
    if "hotwords/qiwo_hot_cn" not in full or "en_dicts/en_inline" not in full:
        fail("全拼词典必须导入中文热词与 en_inline")
    if double != [table for table in full if table != "en_dicts/en_inline"]:
        fail("小鹤必须与全拼共用中文层，但绝不能导入 en_inline")
    if "hotwords/qiwo_hot_en" not in parsed.get(ROOT / "melt_eng.dict.yaml", {}).get("import_tables", []):
        fail("melt_eng 缺少英文热词")
    for name, dictionary in (("rime_frost", "rime_frost"), ("rime_frost_double_pinyin_flypy", "rime_frost_flypy")):
        doc = parsed.get(ROOT / f"{name}.schema.yaml", {})
        if (doc.get("translator") or {}).get("dictionary") != dictionary:
            fail(f"{name}: 主词典应为 {dictionary}")
        engine = doc.get("engine") or {}
        for section, component in (("processors", "lua_processor@*inline_en_processor"),
                                   ("segmentors", "lua_segmentor@*inline_en_segmentor"),
                                   ("translators", "lua_translator@*inline_en_translator")):
            if component not in engine.get(section, []):
                fail(f"{name}: 缺少 {component}")
        if "table_translator@frost_aux" in engine.get("translators", []) or "lua_filter@*aux_lookup_filter" in engine.get("filters", []):
            fail(f"{name}: 默认必须关闭旧反引号辅码")
        delimiter = (doc.get("inline_en") or {}).get("delimiter")
        if not isinstance(delimiter, str) or not re.fullmatch(r"[!-/:-@\[-`{-~]", delimiter):
            fail(f"{name}: inline_en/delimiter 应为单个 ASCII 标点")
    try:
        inbox = read_inbox(ROOT / "hotwords/hotwords_inbox.txt")
        if len(inbox) < 60:
            fail("热词入口不足 60 条")
        pron = Pronouncer(force_fallback=True)
        legal = pinyin_syllables()
        chinese = list(entries(ROOT / "hotwords/qiwo_hot_cn.dict.yaml"))
        for word, code, *weight in chinese:
            if word in pron.existing or not all(HAN.fullmatch(c) for c in word):
                fail(f"中文热词重复基础词或包含非中文: {word}")
            if len(code.split()) != len(word) or any(c not in legal for c in code.split()):
                fail(f"中文热词音节非法或字音数量不符: {word}: {code}")
            if not weight or not weight[0].isdigit() or not 500 <= int(weight[0]) <= 1000:
                fail(f"中文热词权重不在 500–1000: {word}")
        english = list(entries(ROOT / "en_dicts/en_inline.dict.yaml"))
        if not 3000 <= len(english) <= 6000:
            fail("en_inline 数量应在 3000–6000")
        codes = set()
        for word, code, *_ in english:
            if not re.fullmatch("[a-z]+", code) or code != word.lower() or code in legal or (len(code) <= 3 and code not in SHORT):
                fail(f"en_inline 编码或冲突过滤非法: {word}: {code}")
            if code in codes:
                fail(f"en_inline 重复编码: {code}")
            codes.add(code)
        algebra = parsed.get(ROOT / "rime_frost.schema.yaml", {}).get("speller", {}).get("algebra", [])
        protected = set()
        for rule in algebra:
            if rule.startswith("xform/^(") and rule.endswith(")$/⟦$1⟧/"):
                protected.update(rule[len("xform/^("):-len(")$/⟦$1⟧/")].split("|"))
        if protected != codes or "xform/^⟦(.*)⟧$/$1/" not in algebra:
            fail("en_inline 拼写保护规则与词表不同步（运行 build_en_inline.py）")
        for name in ("qiwo_hot_cn_en.txt", "qiwo_hot_cn_en_flypy.txt"):
            path = ROOT / "hotwords" / name
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line or line.startswith("#"):
                    continue
                fields = line.split("\t")
                if len(fields) != 3 or not re.fullmatch("[a-z0-9]+", fields[1]) or not fields[2].isdigit():
                    fail(f"{name}: 非法 TSV 词条 {line!r}")
    except (OSError, ValueError) as exc:
        fail(f"热词校验失败: {exc}")


def check_spelling_correction(parsed: dict[Path, dict]) -> None:
    import hashlib
    import json

    full = parsed.get(ROOT / "rime_frost.schema.yaml", {})
    double = parsed.get(ROOT / "rime_frost_double_pinyin_flypy.schema.yaml", {})
    switches = [sw for sw in full.get("switches", []) if sw.get("name") == "spelling_correction"]
    if len(switches) != 1 or switches[0].get("states") != ["邻键纠错关", "邻键纠错开"] or "reset" in switches[0]:
        fail("全拼 spelling_correction 必须有两个状态且不得设置 reset")
    comment_include = {"__include": "qiwo_platform:/spelling_correction_comment_switch"}
    if full.get("switches", []).count(comment_include) != 1:
        fail("全拼纠错注释开关必须经平台层 __include 引入一次")
    for filename, reset in (("qiwo_platform.yaml", 0), ("qiwo_platform.desktop.yaml", 1)):
        platform = parsed.get(ROOT / filename, {})
        switch = platform.get("spelling_correction_comment_switch", {})
        if (platform.get("spelling_correction_comment_reset") != reset
                or switch.get("name") != "spelling_correction_comment"
                or switch.get("reset") != {"__include": "qiwo_platform:/spelling_correction_comment_reset"}
                or switch.get("states") != ["纠错无提示", "纠错显拼音"]):
            fail(f"{filename}: 纠错注释开关的平台默认值/引用错误")
    options = parsed.get(ROOT / "default.yaml", {}).get("switcher", {}).get("save_options", [])
    if options.count("spelling_correction") != 1:
        fail("default.yaml: save_options 必须记忆 spelling_correction 一次")
    for name, doc in (("全拼", full), ("小鹤", double)):
        if doc.get("translator", {}).get("enable_correction") is not False:
            fail(f"{name}: 主翻译器 enable_correction 必须显式为 false")
    gate = "lua_translator@*spelling_correction_gate"
    translators = full.get("engine", {}).get("translators", [])
    if translators.count(gate) != 1 or "script_translator@pinyin_correct" in translators:
        fail("全拼必须由 Lua 按需门控 pinyin_correct，不得无条件查询辅助翻译器")
    auxiliary = full.get("pinyin_correct", {})
    if auxiliary.get("__include") != "translator" or auxiliary.get("enable_correction") is not False:
        fail("pinyin_correct 必须继承主 translator 并显式禁用全图纠错")
    if "dictionary" in auxiliary or auxiliary.get("initial_quality") != full.get("translator", {}).get("initial_quality"):
        fail("pinyin_correct 必须共用主词典和精确解码初始质量")
    if (auxiliary.get("spelling_hints") != 8
            or auxiliary.get("always_show_comments") is not True
            or auxiliary.get("enable_user_dict") is not False
            or auxiliary.get("comment_format") != ["xform/^/［/", "xform/$/］/"]):
        fail("pinyin_correct 必须显式固定拼音提示、注释格式并禁用用户词典")
    if auxiliary.get("max_input_length") != 24:
        fail("pinyin_correct/max_input_length 应为已验收的 24")
    if (any(sw.get("name") == "spelling_correction" for sw in double.get("switches", []))
            or gate in double.get("engine", {}).get("translators", []) or "pinyin_correct" in double):
        fail("小鹤不得接入 spelling_correction 开关或辅助翻译器")
    path = ROOT / "tools/fixtures/long_sentences_100.json"
    try:
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != "ad64599129fdb47596f36ddd82e981f296f8d2917a204d2c2dd78ed576916936":
            fail("100 句长句基准 SHA-256 与已验收数据不一致")
        corpus = json.loads(raw)
        if len(corpus) != 100 or len({row["id"] for row in corpus}) != 100:
            fail("长句基准必须为 100 条唯一 ID")
        if not all(isinstance(row.get("answer"), str) and re.fullmatch("[a-z]+", row.get("pinyin", "")) for row in corpus):
            fail("长句基准答案/编码格式非法")
        typos = json.loads((ROOT / "tools/fixtures/correction_typos.json").read_text())
        if len(typos) < 10 or len({row["keys"] for row in typos}) != len(typos):
            fail("邻键误触基准至少需要 10 条且不得重复")
        for row in typos:
            left, right = row["keys"], row["canonical"]
            if len(left) != len(right) or sum(a != b for a, b in zip(left, right)) != 1:
                fail(f"邻键基准必须为一次按键替换: {left} / {right}")
        positions = {}
        for row, (letters, offset) in enumerate((("qwertyuiop",0),("asdfghjkl",.25),("zxcvbnm",.75))):
            for column, letter in enumerate(letters):
                positions[letter] = (column+offset,row)
        def adjacent(a, b):
            return a == b or (a in positions and b in positions and abs(positions[a][0]-positions[b][0]) <= 1.05 and abs(positions[a][1]-positions[b][1]) <= 1)
        for shape, filename in (("insertion","correction_insertions.json"),("transposition","correction_transpositions.json")):
            rows = json.loads((ROOT / "tools/fixtures" / filename).read_text())
            if len(rows) < 5 or len({r["keys"] for r in rows}) != len(rows):
                fail(f"{filename}: 至少需要 5 条不重复用例")
            for row in rows:
                raw, target = row["keys"], row["canonical"]
                if shape == "insertion":
                    valid = len(raw)==len(target)+1 and any(raw[:i]+raw[i+1:]==target and ((i>0 and adjacent(raw[i-1],raw[i])) or (i+1<len(raw) and adjacent(raw[i],raw[i+1]))) for i in range(len(raw)))
                else:
                    valid = len(raw)==len(target) and any(raw[i]!=raw[i+1] and raw[:i]+raw[i+1]+raw[i]+raw[i+2:]==target for i in range(len(raw)-1))
                if not valid:
                    fail(f"{filename}: 不是指定的一次错误形态: {raw} / {target}")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        fail(f"回归基准缺失或格式错误: {exc}")


def main() -> int:
    parsed = check_all_yaml_parses()
    ids = check_default_yaml(parsed)
    check_distributed_schemas(ids, parsed)
    check_lua_references()
    check_platform_layer()
    check_symbols_dual_prefix()
    check_license_files()
    check_opencc_present()
    check_grammar_and_dictionaries(parsed)
    check_hotwords_and_inline(parsed)
    check_spelling_correction(parsed)
    full = load_yaml(ROOT / "rime_frost.schema.yaml")
    if full["ai_fallback"]["hotkey"] != "Control+Shift+G" or full.get("__patch") != ["rime_frost.custom:/patch?", "qiwo_ai_enabled:/patch?", "qiwo_optional_mounts:/full?", "qiwo_fuzzy_enabled:/patch?"]:
        fail("全拼 AI 手动快捷键或可选补丁缺失")
    flypy = parsed.get(ROOT / "rime_frost_double_pinyin_flypy.schema.yaml", {})
    if flypy.get("__patch") != ["rime_frost_double_pinyin_flypy.custom:/patch?", "qiwo_optional_mounts:/flypy?"]:
        fail("双拼可选词库挂载或用户补丁缺失")
    if (ROOT / "qiwo_optional_mounts.yaml").exists():
        fail("分发目录不应预装可选词库挂载表")
    if (ROOT / "qiwo_ai_enabled.yaml").exists():
        fail("AI 默认补丁必须为空")
    for name in ("ai_fallback_bridge", "ai_fallback_processor", "ai_fallback_segmentor", "ai_fallback_translator"):
        if not (ROOT / "lua" / (name + ".lua")).is_file():
            fail("缺少 AI 桥接组件 " + name)
    if "qiwo_ai" in (ROOT / "rime_frost_double_pinyin_flypy.schema.yaml").read_text():
        fail("小鹤双拼不应挂载 AI 桥接")

    print(f"解析了 {len(parsed)} 份 YAML，分发方案 {len(ids)} 个: {', '.join(ids)}")
    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"ERROR {e}", file=sys.stderr)
    if errors:
        print(f"\n{len(errors)} 项检查未通过", file=sys.stderr)
        return 1
    print("全部检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
