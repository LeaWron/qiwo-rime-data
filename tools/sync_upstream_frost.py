"""Copy reviewed dictionary paths only. Do not execute upstream code."""
import argparse
from pathlib import Path
import re
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[1]
ALLOW = {
    "cn_dicts": "41448 8105 GB18030-2022 base corrections ext others",
    "cn_dicts_cell": "idiom exthot",
    "optional_dicts/cn_dicts_cell": (
        "animal chess chess2 composite food game geography history industry_product "
        "inputmethod literature luna medication name name2 place shulihua sport"
    ),
    "en_dicts": "en en_ext",
}
REPAIRS = {
    "iPhone Air iPhone 1": "iPhone Air\tiPhone\t1",
    "macOS Tahoe  macOS 9": "macOS Tahoe\tmacOS\t9",
    "Turso  Turso": "Turso\tTurso",
    "MacBook Neo MacBook Neo": "MacBook Neo\tMacBookNeo",
}


def english_body(body):
    result = []
    removed = repaired = 0
    for line in body.splitlines(keepends=True):
        row = line.rstrip("\r\n")
        if row in REPAIRS:
            line = REPAIRS[row] + line[len(row):]
            repaired += 1
        elif row.strip() and not row.lstrip().startswith("#"):
            fields = row.split("\t")
            # Unlike en_inline, melt_eng accepts punctuation, case and multiword labels.
            if (len(fields) not in (2, 3) or not fields[0].strip()
                    or not re.fullmatch(r"[!-~·]+", fields[1])
                    or (len(fields) == 3 and not re.fullmatch(r"[0-9]+", fields[2]))):
                removed += 1
                continue
        result.append(line)
    return "".join(result), removed, repaired


def sync(root, upstream, report):
    sha = subprocess.check_output(
        ["git", "-C", str(upstream), "rev-parse", "--verify", "HEAD"], text=True
    ).strip()
    lines = ["## 白霜词典同步", "", f"上游 [`{sha}`](https://github.com/gaboolic/rime-frost/commit/{sha})",
             "", "| 更新文件 | 新增 | 删除 |", "|---|---:|---:|"]
    removed = repaired = changed = 0
    for folder, names in ALLOW.items():
        for name in names.split():
            rel = Path(folder) / f"{name}.dict.yaml"
            target = root / rel
            source = upstream / Path(folder).name / rel.name
            if not target.is_file() or not source.is_file():
                continue
            for path in (target, source):
                if path.resolve() != path:
                    raise ValueError(f"Refusing symlink: {rel}")
            old = target.read_bytes()
            new = source.read_bytes()
            if old == new and folder != "en_dicts":
                continue
            text = new.decode("utf-8")
            marker = re.search(r"(?m)^\.\.\.\r?\n", text)
            if not marker or not isinstance(yaml.safe_load(text[:marker.start()]), dict):
                raise ValueError(f"Invalid dictionary header: {rel}")
            body = text[marker.end():]
            if folder == "en_dicts":
                body, bad, fixed = english_body(body)
                removed += bad
                repaired += fixed
                new = (text[:marker.end()] + body).encode()
            if not body.strip():
                raise ValueError(f"Empty dictionary: {rel}")
            if old == new:
                continue
            diff = subprocess.run(["git", "diff", "--no-index", "--numstat", "--", str(target), "-"],
                                  input=new, stdout=subprocess.PIPE)
            if diff.returncode != 1:
                raise RuntimeError(f"Cannot count changes for {rel}")
            added, deleted, _ = diff.stdout.decode().split("\t", 2)
            target.write_bytes(new)
            changed += 1
            lines.append(f"| `{rel}` | +{int(added)} | -{int(deleted)} |")
    summary = f"更新 {changed} 份词典，过滤异常英文行 {removed} 条，修复已知编码 {repaired} 条。"
    report.write_text("\n".join([*lines, "", summary, ""]), encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    sync(ROOT, args.upstream_dir.resolve(), args.report)
