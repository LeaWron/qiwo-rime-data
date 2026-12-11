# 可选细胞词库

默认保留基础词库及 idiom、exthot。桌面端在「输入体验设置 → 可选专业细胞词库」勾选领域，可从发布附件安装，也可导入本地领域包或单个 Rime 词典。保存后重新部署全拼及小鹤。两套方案均须包含可选挂载表的引用。用户自定义补丁保存在原处。

运行 `python3 tools/build_optional_dicts.py --package <out_dir>` 生成 13 个领域包和 `optional-dicts.json`。清单中的 tag 由全部压缩包摘要决定。发布时将附件上传到清单指定的 qiwo-releases tag，将同一份清单复制到 qiwo-releases 的 `updates/` 和 qiwo-companion 的 `src-tauri/resources/`。桌面端使用内置清单离线列出领域。默认安装包继续排除 `optional_dicts/`。

“总行数”为文本逻辑行数，包含 YAML 头、注释和空行；“词条行数”为 `...` 后非空且非注释的行数，未经去重，不代表唯一词数。
三个空壳 media（19 行）、computer（27 行）、music（34 行）已删除。

| 扩展包文件 | 总行数 | 词条行数 |
| --- | ---: | ---: |
| `animal.dict.yaml` | 586 | 575 |
| `chess.dict.yaml` | 167 | 154 |
| `chess2.dict.yaml` | 3233 | 3222 |
| `composite.dict.yaml` | 622492 | 622481 |
| `food.dict.yaml` | 144452 | 144441 |
| `game.dict.yaml` | 150747 | 150735 |
| `geography.dict.yaml` | 2618 | 2607 |
| `history.dict.yaml` | 19968 | 19957 |
| `industry_product.dict.yaml` | 2991 | 2980 |
| `inputmethod.dict.yaml` | 132 | 123 |
| `literature.dict.yaml` | 35477 | 35466 |
| `luna.dict.yaml` | 97978 | 97965 |
| `medication.dict.yaml` | 129419 | 129408 |
| `name.dict.yaml` | 1364 | 1353 |
| `name2.dict.yaml` | 18372 | 18360 |
| `place.dict.yaml` | 6405 | 6396 |
| `shulihua.dict.yaml` | 36755 | 36744 |
| `sport.dict.yaml` | 13275 | 13264 |
