# 可选细胞词库

默认仅加载基础 cn_dicts 与 idiom、exthot。下列 18 个扩展包按需启用。
将需要的文件从 `optional_dicts/cn_dicts_cell/` 复制到部署数据的 `cn_dicts_cell/`，
再向 `rime_frost.dict.yaml` 的 `import_tables` 添加 `cn_dicts_cell/<包名>`（不带 `.dict.yaml`），重新部署。
不要只添加 import 而遗漏复制文件。全拼与小鹤共用此词典。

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
