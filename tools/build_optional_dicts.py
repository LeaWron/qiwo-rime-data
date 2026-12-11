#!/usr/bin/env python3
"""Build reproducible optional cell dictionaries and their offline release catalog."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / "optional_dicts/cn_dicts_cell"
RELEASE = "https://github.com/LeaWron/qiwo-releases/releases/download"
DOMAINS = {
    "composite": ("综合扩展", "跨领域通用扩展词汇", ["composite"]),
    "game": ("游戏", "游戏名称、角色和装备术语", ["game"]),
    "food": ("美食", "菜品、食材与烹饪词汇", ["food"]),
    "medication": ("医药健康", "医学、药品与健康词汇", ["medication"]),
    "shulihua": ("数理化", "数学、物理和化学术语", ["shulihua"]),
    "literature": ("文学诗词", "文学作品、诗词与名句", ["literature"]),
    "history": ("历史地理", "历史事件、地理名词与地名", ["history", "geography", "place"]),
    "sport": ("体育棋牌", "体育项目、棋类与牌类术语", ["sport", "chess", "chess2"]),
    "name": ("人名", "常见姓名及译名", ["name", "name2"]),
    "industry_product": ("工业产品", "工业品、商品与产品名称", ["industry_product"]),
    "animal": ("动物", "动物名称与分类词汇", ["animal"]),
    "inputmethod": ("输入法", "输入法与文字录入术语", ["inputmethod"]),
    "luna": ("明月补充", "明月拼音补充词汇", ["luna"]),
}


def build(out):
    expected = [name + ".dict.yaml" for _, _, names in DOMAINS.values() for name in names]
    if sorted(expected) != sorted(p.name for p in SOURCE.glob("*.dict.yaml")):
        raise ValueError("领域清单有遗漏、重复或已移除的词库")
    out.mkdir(parents=True, exist_ok=True)
    packs = []
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        for key, (title, description, names) in DOMAINS.items():
            filename = f"qiwo-optional-{key}.tar.gz"
            path = stage / filename
            files = []
            with path.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=6) as gz, tarfile.open(fileobj=gz, mode="w|", format=tarfile.USTAR_FORMAT) as tar:
                for name in names:
                    member = name + ".dict.yaml"
                    data = (SOURCE / member).read_bytes()
                    lines = iter(data.decode("utf-8-sig").splitlines())
                    if not any(line.strip() == "..." for line in lines):
                        raise ValueError(f"{member}: 缺少词典头结束标记")
                    entries = sum(bool(line.strip()) and not line.lstrip().startswith("#") for line in lines)
                    if not entries:
                        raise ValueError(f"{member}: 空词库")
                    info = tarfile.TarInfo(member)
                    info.size, info.mode = len(data), 0o644
                    tar.addfile(info, io.BytesIO(data))
                    files.append(dict(name=member, entries=entries, size=len(data), sha256=hashlib.sha256(data).hexdigest()))
            packs.append(dict(id=key, name=title, description=description, entries=sum(f["entries"] for f in files),
                              filename=filename, size=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), files=files))
        tag = "optional-dicts-v1-" + hashlib.sha256("".join(p["sha256"] for p in packs).encode()).hexdigest()[:16]
        template = f"{RELEASE}/{tag}/{{filename}}"
        for pack in packs:
            pack["url"] = template.format(filename=pack["filename"])
        catalog = dict(schema=1, tag=tag, url_template=template, packs=packs)
        for pack in packs:
            os.replace(stage / pack["filename"], out / pack["filename"])
        manifest = stage / "optional-dicts.json"
        manifest.write_bytes((json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode())
        os.replace(manifest, out / manifest.name)
    print(f"{tag}: {len(packs)} 个领域，{len(expected)} 份词库，{sum(p['entries'] for p in packs)} 条")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    build(parser.parse_args().package)
