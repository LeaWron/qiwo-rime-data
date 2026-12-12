# 热词维护与句中英文

在 `hotwords_inbox.txt` 每行添加一个词；空行与 `#` 注释忽略。末尾可用制表符加 `# added:2026-12 pinned`。当前支持汉字、ASCII 字母/数字；代码中的符号与空格请使用下述分隔符轨道。

```sh
python3 tools/build_hotwords.py --package /tmp/qiwo-hot-pkg
python3 tools/build_en_inline.py
python3 tools/validate.py
```

中文先查已校订词音与 base/ext 短语，再优先 pypinyin；未安装时按仓内 8105 字频、Unihan 音表与已有短语最长匹配回退。多音字请在 `pronunciation_overrides.tsv` 校订。未知字或非法注音会明确报错，不静默跳过。`--no-pypinyin` 可强制本地注音；`--today YYYY-MM-DD` 可复现衰减结果。两份基础词库已收录的中文不重复生成，沿用基础词频。

热词中文/英文权重 800；混排表为全拼、小鹤分别生成。带 added 且超过 6 个日历月的非 pinned 词从活跃表移入 `archived.txt`；恰好 6 个月仍保留。归档由 inbox 重建，源词不丢失。MCP/Docker/GitHub/Python 为 pinned 常驻开发工具词。

`--llm` 才会尝试远端清洗，读取 `OPENAI_API_KEY` 或 `GITHUB_TOKEN`、`QIWO_LLM_BASE_URL`（OpenAI 兼容、含 `/v1` 的基础 URL），可选 `QIWO_LLM_MODEL`。不满足配置或请求失败时纯规则运行。构建步骤默认不调用 LLM；从不打印密钥。

发布包包含四份活跃表、归档、GPL LICENSE 和 manifest.json（内容版本、路径、字节数、SHA-256）。在已启用本层的 Qiwo 数据目录解包后重新部署；该包不覆盖用户配置。`en_inline` 属于完整数据更新，不包含在热词增量包内，避免增量包同时改写拼写规则。

全拼英文层固定筛选约 4,500 条，源数据没有逐词频率排名，使用科技词人工优先级、显式权重、基础小写常见词与词长作为确定性代理。每词编码小写、显示保留规范大小写；8105 + Unihan 全部合法拼音，以及非白名单 2–3 字母短词均排除。生成器同时维护全拼 algebra 的保护/恢复规则，避免英文派生简拼与倒手码。不要只手改生成词表。

小鹤入口 `rime_frost_flypy.dict.yaml` 不导入 en_inline；它与全拼共用中文层。独立 hot_en 精确匹配候选只接受完整热词，不参与小鹤整句解码，也不把完整拼音变成双拼。

用成对反引号保留任意 ASCII 英文或代码。例如：

- 全拼：`` woyong`useState`guanli `` → 我用useState管理。
- 小鹤：`` woys`useState`grli `` → 我用useState管理。
- 内部空格、大小写与符号原样保留：`` woyong`x = foo(1, 2);`guanli ``。
- 未闭合末尾实时预览；关闭分隔符后空格选择整句。独立反引号加空格可提交反引号。
- `inline_en/delimiter` 可改为其他单个 ASCII 标点，实测 `|` 也可用；选择未被其他功能使用的键。内容中不能包含未转义的同一个分隔符，需要时换键。

中文、原样英文、中文尾段使用 Rime 原生独立分段，中文段保留完整候选、翻页和选重。可使用原生光标导航回到前段继续选词；英文段只去掉分隔符，不显示额外标签。普通无分隔符输入完全走原生解码器。需要恢复旧辅码时，先改掉 inline_en 分隔符，再按两个 schema 注释恢复 frost_aux / aux_lookup_filter 并同步改辅码键。

CI 每周一 UTC 03:17 或手动运行，仅更新 `automation/hotwords-update` PR。需要仓库启用 “Allow GitHub Actions to create and approve pull requests”；流程不直接写默认分支。

## 自动发现与发布

每周审核 PR 会先从近 14 天的 GitHub 高星项目、Hugging Face Trending、三个中文科技 RSS 和中文维基近期热门页面取材。配置 Secret `HOTWORDS_LLM_API_KEY` 可启用 OpenAI 兼容接口提纯。可选 Variables `HOTWORDS_LLM_BASE_URL`、`HOTWORDS_LLM_MODEL` 也支持同名 Secrets，变量优先，默认值分别为 `https://api.openai.com/v1` 和 `gpt-4o-mini`。缺少密钥或接口失败时，仅推荐结构化源的名称和条目。

`HOTWORDS_LLM_MODEL` 可填单个模型，也可用逗号或换行按优先级列出同一接口下的多个模型，例如 `model-a,model-b,model-c`。忽略首尾空白和空项，全部为空时使用默认模型。

- 单模型每次请求超时 90 秒。遇到超时、HTTP 429 或 5xx 时，等待 5 秒后重试一次。
- 多模型每个请求超时 45 秒，失败或返回格式无效时直接尝试下一顺位。首个通过校验的结果即被采用，全部失败时回退到结构化规则。
- 审核报告只显示命中顺位，失败日志记录顺位和错误类型或 HTTP 状态码，不输出模型名、接口地址或密钥。

本地预览用 `python3 tools/discover_hotwords.py --dry-run --report /tmp/hotwords.md`，默认最多 35 条。审核 PR 中的来源和注音，保留的行随 PR 合并。永久拒绝的词移入 `rejected.txt`，每行一词，英文忽略大小写。

在 GitHub 网页端编辑同仓 PR 的 `hotwords/hotwords_inbox.txt`、`hotwords/rejected.txt` 或 `hotwords/pronunciation_overrides.tsv`，直接提交到该 PR 的来源分支即可。Actions 会自动重编词典并运行校验和单测。全部通过且生成物有变化时，机器人会将生成物提交回同一分支。合并前请查看最新提交和检查结果。此流程跳过 fork PR、默认分支作为来源的 PR 和机器人触发的事件。

合并到 main 后，热词数据变化会触发构建、校验和打包，也可手动运行 Publish reviewed hotwords。每次保存压缩包和 SHA256SUMS 到 Actions artifact；配置对 LeaWron/qiwo-releases 拥有 Contents 写权限的 Secret `QIWO_RELEASES_TOKEN` 后，还会发布正式 Release。标签按 UTC 日期生成，同日追加数字序号。
