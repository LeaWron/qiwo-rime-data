# 统一回归数据与运行方法

从仓库根目录运行（需要 PyYAML、带 Lua/octagram 的 librime）：

```sh
python3 tools/validate.py
python3 tools/bench_regression.py --gram /path/to/wanxiang-lts-zh-hans.gram
```

macOS 自动探测已安装输入法的 `librime.1.dylib`，优先 Qiwo.app；也可用 `--lib /absolute/path/to/librime.1.dylib` 显式指定。动态插件从同目录或 `rime-plugins/` 加载，也支持库内已注册的模块。缺少库、插件、模型或结构校验依赖时会明确失败。

`--output-dir /tmp/qiwo-regression-new` 可指定新的仓库外产物目录，默认生成系统临时目录；已有测试状态目录不会被覆盖。输出保存 stdout、完整 librime 日志、逐句 JSON、候选快照和 summary.json。长句与开关比较阶段不提交候选；多段选词上屏验证在全部准确率/一致性比较之后进行，仅使用临时词典。不向个人用户数据或仓库 build 写入产物，不访问网络。

省略 `--gram` 时仍执行结构/热词/混拼及无万象跳过检查；模型召回与模型准确率阈值明确标记 SKIP。完整五类 PASS 验收需要传入万象模型。

- `long_sentences_100.json`：逐字节复制用户提供并已验收的 benchmark_100.json；100 条、100 个独立 ID。SHA-256：`ad64599129fdb47596f36ddd82e981f296f8d2917a204d2c2dd78ed576916936`。结构校验和基准入口均固定校验哈希，不能通过修改答案降低门槛。
- `hotwords.json`：两方案各 5 条；小鹤中文使用对应双拼编码。
- `mixed_input.json`：全拼英文连打、双方案原样英文、代码空格/符号、退格、未闭合预览、单反引号、混排热词、小鹤普通中文。
- `correction_typos.json`：12 条一次相邻按键替换，含输入、规范拼音与目标首选。
- `correction_preserve.json`：正确全拼、合法低频词和现有 u/v 容错必须保留；`shujvku` → 数据库是已有容错兼容检查，不计入 12 条新增误触召回。

默认无万象状态下，在同一会话开关纠错，逐项比较预编辑、提交预览、第一页候选，以及**完整有序候选流**的数量和 SHA-256；没有截断为 Top-1，纠错查询计数必须为 0。有模型时检查误触 Top-1、精确输入及简拼保持、实时关闭回到基线、小鹤隔离、纠错开启长句命中 ≥87% 且逐条 Top-1 与关闭基线一致，默认关闭长句命中 ≥87%、字级 ≥98.7%。所有状态均要求零 Encode failure、零 fatal/error。

纠错使用首次初始化时缓存的模型可用性，模型文件安装/移除后重新部署或重新初始化方案；开关本身在运行时立即生效。保守范围为 4–24 个字母的一次邻键替换、邻键/重复键多按删除或相邻颠倒；完整精确词、首声母简拼和干净长句受保护。内部单声母缩略与多按存在歧义，开启纠错时按完整拼音与质量排序。同音词由现有词频/模型决定；不会把合法低频词强制改成另一个高频词。

原生 UX 断言由 regression_probe.lua 测试观察器检查真实 composition/候选对象：混拼分为 abc/inline_en/abc 三段，首尾均有多个候选；验证前段翻页、尾段选择“管理/惯例”均可提交。邻键候选 preedit 必须等于原输入（含 uniquifier 包装后的候选），comment 仅为简洁拼音；英文与热词 comment 为空。观察器仅注入隔离测试目录，不部署到输入法。

Tier 2 Layer A 另含 correction_insertions.json（5 条邻键/重复键多按）与 correction_transpositions.json（7 条相邻颠倒）。结构校验核对真实单操作形态；已有原生倒手规则已正确命中的用例要求完整快照不变，不计为新增 Lua 召回。混拼另验证中文后刚打开反引号非空，输入 u 后变为 u。100 条长句现要求逐条 Top-1 完全相同，纠错开启命中仍 ≥87%、零回退。共享补强不搜索缺字补字；shujku 的已有简拼能力不计作该层召回。
