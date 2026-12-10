# Qiwo 对 rime-frost 的修改

本仓库是 [rime-frost](https://github.com/gaboolic/rime-frost) 的修改版，
按 GPL-3.0 第 5(a) 条在此声明修改内容与日期。上游许可（GPL-3.0）不变，
`LICENSE` 与上游 `README.md` 的著作权与致谢声明原样保留。

**上游基线**：`6af2892b8344cfd792bff4463a0de99b8d0b0125`（`1.0.4-12-g6af2892`）
**首次导入并修改**：2026-08-31

---

## 1. 删除的目录与文件（2026-08-31）

只删不改，删的都是运行时不需要的东西。

| 路径 | 体积 | 理由 |
| --- | --- | --- |
| `others/` | 103 MB | 词库制作原料与工具：`维基频.txt` 36M、`知频.txt` 29M、`zhihu_deal_sort_merge.txt` 20M、`3字统计结果.txt` 14M、`2字词频表.txt` 3.5M，以及 `program/` `script/` `recipes/` `test/` 与 README 配图。librime 运行时不读取其中任何一个字节。 |
| `.github/` | — | 上游的 nightly/release 工作流与 FUNDING.yml。在本仓库会空跑失败，且赞助链接指向上游会造成混淆。 |
| `cn_dicts/tencent.dict.yaml` | 11 MB | 腾讯词向量词库。`rime_frost.dict.yaml` 里这一行本来就是注释掉的（`# - cn_dicts/tencent`），默认方案不加载。 |

删除依据（实证，非推断）：

- 全仓 `*.yaml` / `*.lua` / `*.json` 中对 `others/` 路径的引用只有两处，
  且都是 YAML 注释——`cn_dicts/8105.dict.yaml:20` 与
  `cn_dicts/tencent.dict.yaml:17` 的「需要注音的字词设定在
  others/script/rime/需要注音.txt」。
- `lua/` 下全部 `io.open` / `loadfile` / `dofile` 只读两个文件：
  `lua/aux_code/moqi_aux_code.txt` 与 `cn_dicts/corrections.dict.yaml`，
  都不在 `others/` 内。

### 名字里带 others 但**必须保留**的文件

再导入时若要重写排除规则，请务必用目录前缀 `others/` 匹配，
不要用 `*others*` 之类的通配：

- `cn_dicts/others.dict.yaml` —— 被 `rime_frost.dict.yaml` 的
  `import_tables: - cn_dicts/others` 导入，默认方案的主词典组成部分。
- `opencc/others.txt` —— 被 `opencc/emoji.json` 引用，emoji 转换依赖它。

### 同样**必须保留**的大目录

它们都被 `import_tables` 引用，删掉会导致对应方案编不出词典：

- `cn_dicts_cell/`（45 MB，23 个细胞词库）—— `rime_frost.dict.yaml` 直接依赖，
  **默认方案就用它**。
- `cn_dicts_common/`（4.3 MB）—— `rime_frost_moqi_single_xh.dict.yaml` 依赖。
- `cn_dicts_wb/`（4.3 MB）—— `rime_frost_wubi86.dict.yaml` 依赖。

---

## 2. 代码修改（2026-08-31）

### `lua/corrector.lua`：补共享数据目录回退

原实现只查用户数据目录：

```lua
local file = io.open(rime_api.get_user_data_dir() .. corrections_file, "r")
if not file then
    return corrections        -- 静默返回空表
end
```

Qiwo 五端把分发的词库放在 **共享数据目录**（Android 的
`usr/share/rime-data`、Windows 的 `%INSTDIR%\data`），用户目录只留个人数据
（`user.yaml` / `userdb` / `custom_phrase` / `sync` / `installation.yaml`）。
在这种布局下 `cn_dicts/corrections.dict.yaml` 不在用户目录里，
原实现会静默返回空表，**错音错字提示完全失效且没有任何报错**。

而 `corrector` 是默认方案的一等功能：`rime_frost.schema.yaml` 挂了
`lua_filter@*corrector`，并专门为它配了 `spelling_hints: 8`、
`always_show_comments: true` 与 `comment_format`。

修改后补上共享目录回退，写法与同仓 `lua/aux_lookup_filter.lua`
（上游本来就写对了的那个）保持一致：

```lua
local file = io.open(rime_api.get_user_data_dir() .. corrections_file, "r")
if not file and rime_api.get_shared_data_dir then
    file = io.open(rime_api.get_shared_data_dir() .. corrections_file, "r")
end
if not file then
    return corrections
end
```

全仓 `lua/` 只有这一处存在该问题。

### `default.yaml` 与各方案：内置 Qiwo 的默认开关

以下设置原本由 `init-frost` 在**用户的** `default.custom.yaml` / `*.custom.yaml`
里做字符串拼接注入。那套拼接会在用户手改过配置时毁掉它——例如用户写了
`patch: # 我的配置`，锚点匹配不上，就会再追加一个顶层 `patch:` 键，yaml-cpp
取后者，用户原有的整个 `schema_list` 被静默丢弃。Rust 与 C++ 两侧各有一份
同样的实现，同样的毛病。

改为放在分发层，走 Rime 正确的分层：分发层给默认值，用户在自己的
`*.custom.yaml` 里覆盖，我们只读不写。

| 文件 | 追加 |
| --- | --- |
| `default.yaml` → `switcher/hotkeys` | `- F4` |
| `default.yaml` → `switcher/save_options` | `- auto_commit_spacing` |
| 9 个自带 `switches:` 的 `rime_frost*.schema.yaml` | `auto_commit_spacing` 开关 |

`rime_frost_aux` 与 `rime_frost_t9` 通过 `__include` 继承 `rime_frost.schema.yaml`
的 `switches`，**不要**给它们单独加，否则会重复。

`default.yaml` 的 `schema_list` 本来就以 `rime_frost` 打头，原先注入的那条
`schema_list` patch 是冗余的，一并去掉。

注意：开关未设 `reset`，故初始值为状态 0（关闭），由 `save_options` 记忆。
这与原先注入的行为一致；若要改为默认开启需另行决定。

---

## 3. 为什么是 squash 而不是 fork 完整历史

上游 `.git` 有 351 MB（363 次提交，历史里全是那 103 MB 语料的 blob），
工作树 213 MB。作为子模块被五个平台仓各挂一次，每次克隆约 564 MB。
本仓库以单提交导入 **98.4 MB / 167 文件** 的运行时数据，克隆体积降到约 1/6，
各平台构建脚本也不再需要各自维护一份排除规则。

代价是不能 `git rebase upstream`，上游更新要走下面的再导入流程。
rime-frost 一年更新数次，可以接受。

---

## 4. 再导入上游的流程

1. 克隆或更新一份上游工作副本，检出目标 commit。
2. 把上游工作树复制过来，排除 `.git`、`others/`、`cn_dicts/tencent.dict.yaml`
   （**只按目录前缀 `others/` 排除**，见上文陷阱）。
3. 重新施加第 2 节的**全部**修改（corrector.lua 回退、`default.yaml` 的
   F4 与 save_options、9 个方案的 auto_commit_spacing 开关）；逐条核对是否
   仍然必要（若上游已自行修复，则从本文件移除该条）。
4. 更新本文件的「上游基线」与日期，在下方追加一条导入记录。
5. 单提交提交，commit message 写明上游 commit 与本次改动。
6. 跑一次真机验证：部署成功、候选正常、错音错字提示可见
   （输入 `geiyu` 应在候选注释里看到「给予」的正确读音提示）。

## 导入记录

| 日期 | 上游 commit | 备注 |
| --- | --- | --- |
| 2026-08-31 | `6af2892` | 首次导入；删 `others/` 与 `tencent.dict.yaml`；补 `corrector.lua` 共享目录回退 |
| 2026-08-31 | `6af2892` | 内置 Qiwo 默认开关（`default.yaml` 的 F4 / save_options，9 个方案的 auto_commit_spacing），取代 init-frost 对用户文件的字符串拼接 |

### 10 个白霜系方案：`express_editor` → `fluid_editor`（2026-08-31）

express_editor 的 BackSpace 绑定 `RevertLastEdit`——只有「紧随选词之后」
按退格才回退该次选择，一旦中间发生过光标移动等任何操作就退化为删除
末字符。移动端预编辑点击编辑是一等交互（Qiwo Android 的核心功能），
「选了词 → 移光标 → 想撤销选择」是高频路径，express 语义在此不可用。

fluid_editor 的 BackSpace 绑定 `BackToPreviousInput`：
`ReopenPreviousSegment() || ReopenPreviousSelection() || PopInput()`——
无条件先尝试回退已确认段，与光标状态无关；无段可回退时才删字符。

涉及：`rime_frost*.schema.yaml` 全部 10 个（melt_eng 英文方案与
cangjie5/radical_pinyin 辅助方案保持上游 express_editor 不动）。

### 符号触发前缀 `/` → `v`（2026-08-31）

`symbols_v.yaml` 的 401 个符号键与 `rime_frost.schema.yaml` 的
recognizer punct 模式统一由 `/` 前缀改为 `v` 前缀（如 `v1` `vfh` `vxq`）。
原因：移动端软键盘上 `/` 无法进入 rime 组合（符号面板直接上屏），
该功能在手机上结构性不可达；`v` 是字母可正常进组合，与拼音 nv/lv
不冲突（模式要求 v 在串首）。仅改全拼主方案系（t9/aux 继承生效）；
双拼方案暂保持原样（v 是双拼声母键，字母型触发会冲突）。

### corrector.lua 临时调试探针（2026-08-31，诊断后移除）

加载路径与条目数写入用户目录 `qiwo-corrector-debug.txt`，
排查 Android 上纠错提示无效的问题。

补充（同日）：计算器识别模式由 `^[Vv].*$` 收窄为 `^V.*$`（仅大写）——
原模式贪婪匹配吞掉全部 v 开头输入，与改为 v 前缀的符号触发冲突。
现在：小写 `v` = 符号（v1/vfh…），大写 `V` = 计算器（V1+2）。

### 部件拆字模式：前缀常显、带声调注音、无候选兜底（2026-09-09～09-10）

上游用 `affix_segmentor@radical_lookup` 把前缀（全拼 `u`、双拼 `uU`）
切成独立的 phony 段，于是编辑栏里前缀「消失」；注音取自本方案词库的
无声调拼音。三处修改（`rime_frost*.schema.yaml` 九个自带拆字块的方案，
t9 经 `__include` 继承）：

- **带声调注音**：新增 `kMandarin.dict.yaml`（`tools/gen_kmandarin.py`
  从 Unicode Unihan 的 kTGHZ2013/kMandarin 生成，kTGHZ2013 优先）与
  最小化的 `kMandarin.schema.yaml`（只为编出 `kMandarin.reverse.bin`），
  各方案 `schema/dependencies` 加 `kMandarin`，
  `radical_reverse_lookup/dictionary` 改指向它。
- **前缀常显**：`radical_lookup/preedit_format` 加 `xform/^/<前缀>/`，
  把 affix 段剥掉的前缀拼回候选的 preedit。
- **无候选兜底**：新增 `lua/radical_fallback.lua`，挂在各方案 filters
  **最末**（`tags_match` 只命中拆字段）。翻译结果为空时（如 `unite`）
  补一个「前缀+编码」原文候选，preedit 与提交文本都带前缀——否则
  librime 会回退到 phony 段之外的原文（`nite`）。这一点纯配置绕不开：
  matcher 不独占本轮分段，去掉 affix_segmentor 会让 abc 标签合并进来、
  拼音候选混入（曾试过 `extra_tags: [abc]`，正是此症状）。

新增 `tools/simulate_keys.py`：用 rime.dll 模拟按键打印编辑栏/候选，
改方案后本机回归用（用法见文件头）。

### 编辑器按端选择：桌面 express_editor、移动 fluid_editor（2026-09-10）

D12「全端统一 fluid_editor」在桌面上表现为「空格选词后还要回车才上屏」「回车从
上屏字母变成上屏候选」，被当作 bug 报了两次；桌面并没有移动端那个退格约束。
改为平台层：十个白霜系方案 `engine/processors` 里的编辑器项写成
`__include: qiwo_platform:/editor`。仓库根目录的 `qiwo_platform.yaml` 是移动端
默认值（fluid_editor，Android/iOS 整棵树安装即得）；`qiwo_platform.desktop.yaml`
是桌面版本（express_editor），Windows/macOS/Linux 打包时把它覆盖为
`qiwo_platform.yaml`。文件缺失会让所有引用它的方案编译失败（librime 沿用旧 build，
静默出错），所以 `tools/validate.py` 与各端打包断言都检查它。

- 2026-09-10：`qiwo_platform.yaml`（移动端默认）编辑器由 fluid_editor 改回 express_editor——Android 实际使用反馈不要整句编辑；两端默认均为 express，平台层机制保留。`tools/validate.py` 期望值同步。

### 符号触发 `/` 与 `v` 前缀并存（2026-09-10）

9 月 1 日把符号键与全拼系识别模式从 `/` 改成 `v` 之后，桌面老习惯 `/pjm` 失效；
而双拼/墨奇/五笔的识别模式仍是 `^/`、符号表的键却已是 `v…`，这些方案的符号
功能实际上坏了。现在 `symbols_v.yaml` 每个符号同时有 `/xx` 与 `vxx` 两个键
（`tools/symbols_dual_prefix.py` 维护，`tools/validate.py` 防漂移），全拼系识别
模式改为 `^[/v](...)$`；双拼系保持 `^/`（`v` 是声母键），靠 `/` 键恢复可用。
手机打不出 `/`，两种前缀互不冲突。


## Phase 1 WP1 / WP2（2026-12-10）

- 主力方案缩减为白霜全拼、小鹤双拼；删除无保留方案依赖的其他方案、独立词库、混输表和 T9 Lua。
- 23 个细胞词库分层：默认 idiom/exthot，18 个移至 optional_dicts/cn_dicts_cell，删除 media/computer/music 空壳；可选包启用方法与行数见 optional_dicts/README.md。
- 修复 en_ext 中 iPhone Air、macOS Tahoe、Turso、MacBook Neo 的 TSV 字段；MacBook Neo 编码为 MacBookNeo。
- 语法配置独立为 qiwo_grammar.yaml（离线 zh-moqi）与 qiwo_grammar.wanxiang.yaml（万象 LTS 模板）；两方案使用 include，删除无效 grammar_penalty，max_homophones 统一为 8。
- validate.py 增加语法层、默认词库分层及引用完整性检查；保留许可证、平台层、自动空格、部件回退和双符号前缀定制。
- 新增 tools/phase1_acceptance.py，以指定 macOS librime 与基准数据在全新目录执行双配置验收；临时结果 PHASE1-VALIDATION.md 已按要求移至外部 scratch 目录。

## Phase 1 WP3 / WP4（2026-12-10）

- 新增 hotwords 人工提词入口（首批 143 条）、中文/英文/全拼混排/小鹤混排生成表、6 个月归档与多音字校订表。中文默认权重 800，去除 base/ext 重复词；英文接入 melt_eng。MCP/Docker/GitHub/Python 为 pinned 常驻开发工具词。
- 新增 tools/build_hotwords.py：优先 pypinyin，缺少时由仓内字表、Unihan 和基础短语分词注音；提供 --no-pypinyin、--today、显式 --llm 可选清洗，以及可复现 tar.gz / SHA-256 manifest 增量包。无凭证或无服务均回退规则。
- 新增每周/手动热词 CI，仅提议到独立 PR 分支；本次本地工作未执行 commit、push 或远端工作流。
- 全拼导入 4,500 条受拼写保护的精选英文，排除全部本地合法拼音与非白名单短词；英文源无逐词频率排名，按人工科技优先级、显式权重和常见词形长度确定性筛选。
- 小鹤独立词典 rime_frost_flypy 与全拼共用中文表和热词，但绝不导入 en_inline；独立精确英文热词 Lua 候选保证 DeepSeek/MCP 首选，不进入小鹤主解码图。
- 默认注释关闭 frost_aux / aux_lookup_filter，保留配置及重新改键启用说明。新增可配置分隔符原样混拼 Lua：中文段调用本方案原生 script_translator，英文段保留大小写、空格和标点；支持未闭合预览、退格与单分隔符上屏。
- 修复既有计算器对小鹤 v 开头普通输入求值为 nil 时产生无效候选的问题，保留有效算式功能。
- 扩充 validate.py 与自动化测试，新增 tools/phase34_acceptance.py 以真实 librime 验证双方案、替代分隔符、提交行为及无学习中文基准。

## Phase 1 WP5（2026-12-10）

- 全拼新增 spelling_correction 方案选单开关，首次缺省关闭，不设置 reset；default.yaml/save_options 持久记忆。全拼、小鹤主 translator 均显式 enable_correction: false，小鹤不挂纠错开关或辅助翻译器。
- pinyin_correct 继承主 translator，enable_correction: true、initial_quality: 1.1；由 spelling_correction_gate Lua 按需构造 script_translator@pinyin_correct，未直接注册为无条件引擎翻译器。关闭开关或无万象文件时不构造/查询辅助解码器。
- Lua 初始化时严格检查 grammar/language=wanxiang-lts-zh-hans 及 user/shared 目录对应 .gram；缓存结果，按键阶段不做文件 I/O。两个条件同时满足才查询邻键候选。
- 保守短词纠错范围为 4–24 个小写字母、一次 QWERTY 相邻键替换；native corrector 候选经过真实编辑距离过滤，并补足上下排邻键。保护已有精确词、首声母混合简拼和干净完整长句；纠错候选不学习用户词典。歧义同音词继续沿用词频/模型排序。
- 复核 an/en/in/un/ian 倒手规则：会把合法的全拼/简拼边界（例如 x'ai）引入跨音节歧义，继续保持原注释状态，未扩大全局 algebra 容错。统一测试覆盖 nh、zg、sjk、zhguo、chsh、x'ai 与上述韵母边界开关前后一致性。
- 固化已验收 100 条长句（SHA-256 ad64599129fdb47596f36ddd82e981f296f8d2917a204d2c2dd78ed576916936），新增热词/混拼/12 条真实邻键误触/精确输入保护 fixtures。
- 新增 tools/bench_regression.py 与自包含 rime_runtime.py：支持 macOS 动态库自动探测、--lib、可选 --gram；统一执行结构、热词、双轨混拼、小鹤隔离、模型门控纠错及 100 句长句阈值测试。完整候选流使用有序流式哈希比较，避免简拼海量候选占用内存；临时构建和日志均在仓库外，零提交、零学习、零网络。

## 本机试打 UX 修复（2026-12-10）

- inline_en_segmentor 改为原生独立 abc/inline_en/abc 边界，阻止 abc_segmentor 跨越反引号；inline_en_translator 仅翻译单个原样段，中文候选、翻页与选择完全由原生翻译器处理。
- 纠错候选改为 Candidate 并固定 preedit=input，保留原始按键预览；继续保护有效精确词及简拼，并对已存在的完整有效匹配施加质量上限。
- 删除原样英文/热词的额外 comment 标签，纠错候选只保留 ［拼音］；corrector 滤镜对纠错候选及其 uniquifier 包装保留提示。
- 统一回归新增真实 composition/candidate 观察器（仅注入临时测试目录），断言三段、中文多候选/翻页/选重、默认及“惯例”备选上屏、原始纠错预览与清爽 comment。准确率比较先执行，上屏测试后执行，避免学习污染。

## Tier 2 Layer A：共享 Lua 多按与颠倒补强（2026-12-10）

- spelling_correction_gate 在模型/开关门控及 strong_exact 之后，新增物理邻键/重复键多按删除与相邻不同字符颠倒；不新增缺字补字或复合多编辑。变换后的查询使用独立实际长度 Segment，完整规范拼音、全跨度及 quality>=2 校验通过才收集。
- 每次输入对相同修正编码只查一次，和原替换候选按词去重、quality 降序最多 4 条；短码/最大长度限制、首声母简拼、完整原生精确词和干净长句保护继续保留。内部缩略扩展不再被误认为完整精确词（如 ni'j'hao），删除查询按原上下文长度产生的覆盖比例惩罚做规范化，防止重复处罚多按。
- 纠错 Candidate 仍 preedit=input，comment 仅为 ［规范拼音］；无模型或开关关闭不创建/查询纠错组件，按键阶段无文件 I/O。
- inline_en 单个刚打开分隔符（包括中文后）输出可见反引号；输入首个字符后正常剥掉分隔符。独立反引号上屏及原生多段中文选词保留。
- 新增 5 条多按、7 条颠倒 fixtures，区分已有原生倒手已命中和新增 Lua 召回；增加全拼/小鹤开分隔符非空断言，100 句断言收紧为每条 Top-1 与关闭基线相同、零回退。

### Tier 1 四端分发同步

- 增加构建期 `tools/stage_distribution.py`：排除可选词库、工具、CI 与万象启用模板，桌面覆盖平台层；清理旧方案及旧细胞包，保留平台专有配置与 OpenCC 数据。
- 统一回归套件替代阶段临时验收驱动；清除曾入库的 Python 字节码并忽略后续缓存。

### 纠错拼音提示按端默认值（2026-12-10）

- 新增 spelling_correction_comment 独立方案开关；平台层移动端 reset=0、桌面 reset=1。
- 关闭时仅隐藏纠错候选注释，候选文本、排序与 preedit 不变；开启时保留原注释，缺失注释时仍从规范拼音生成提示。
- validate 与 librime 回归验证平台 include 编译后的 reset、实际 option 默认值，以及显隐两种状态下的召回与隐藏主翻译器注释场景。
