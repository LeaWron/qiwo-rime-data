#!/usr/bin/env python3
"""Build reviewed hotwords without mandatory third-party modules or network access."""

from __future__ import annotations
import argparse
import datetime as dt
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tarfile
import unicodedata
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
HAN = re.compile(r"[\u3400-\u9fff\U00020000-\U000323af]")
PINYIN = re.compile(r"^[a-zv]+$")


def entries(path):
    """Stream TSV dictionary body, preserving codes and explicit weights."""
    body = False
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip() == "...":
                body = True
                continue
            if not body or not line.strip() or line.startswith("#"):
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) >= 2:
                yield fields


def normalize(code):
    code = code.lower().replace("ü", "v").replace("u:", "v")
    return "".join(
        c for c in unicodedata.normalize("NFD", code) if not unicodedata.combining(c)
    )


def pinyin_syllables(root=ROOT):
    """Include rare Unihan readings as well as the standard 8105 syllabary."""
    result = set()
    for path in (root / "cn_dicts/8105.dict.yaml", root / "kMandarin.dict.yaml"):
        for _, code, *_ in entries(path):
            for item in code.split():
                value = normalize(item)
                if PINYIN.fullmatch(value):
                    result.add(value)
    return result


def flypy(code):
    """Mirror the shipped flypy algebra for one legal pinyin syllable."""
    if len(code) == 1:
        return code * 2
    if code[0] in "aoe":
        return code if len(code) == 2 else code[0] + "g"
    initial = {"zh": "v", "ch": "i", "sh": "u"}.get(code[:2], code[0])
    final = code[2:] if code[:2] in ("zh", "ch", "sh") else code[1:]
    finals = {
        "iu": "q",
        "ei": "w",
        "uan": "r",
        "ue": "t",
        "ve": "t",
        "un": "y",
        "uo": "o",
        "ie": "p",
        "iong": "s",
        "ong": "s",
        "ai": "d",
        "en": "f",
        "eng": "g",
        "ang": "h",
        "an": "j",
        "ing": "k",
        "uai": "k",
        "iang": "l",
        "uang": "l",
        "ou": "z",
        "ia": "x",
        "ua": "x",
        "ao": "c",
        "ui": "v",
        "in": "b",
        "iao": "n",
        "ian": "m",
    }
    if final == "u" and initial in "jqxy":
        final = "v"
    return initial + finals.get(final, final)


class Pronouncer:
    def __init__(self, root=ROOT, force_fallback=False):
        self.chars = {}
        weights = {}
        for text, code, *rest in entries(root / "cn_dicts/8105.dict.yaml"):
            weight = int(rest[0]) if rest and rest[0].isdigit() else 0
            if len(text) == 1 and weight > weights.get(text, -1):
                self.chars[text] = code
                weights[text] = weight
        for text, code, *_ in entries(root / "kMandarin.dict.yaml"):
            self.chars.setdefault(text, normalize(code.split()[0]))
        self.existing = set()
        self.phrases = {}
        for name in ("base", "ext"):
            for text, code, *_ in entries(root / f"cn_dicts/{name}.dict.yaml"):
                self.existing.add(text)
                syllables = code.split()
                if all(HAN.fullmatch(c) for c in text) and len(syllables) == len(text):
                    self.phrases.setdefault(text, syllables)
        overrides = root / "hotwords/pronunciation_overrides.tsv"
        if overrides.exists():
            for line in overrides.read_text(encoding="utf-8").splitlines():
                if line.strip() and not line.startswith("#"):
                    word, code = line.split("\t")
                    self.phrases[word] = code.split()
        self.pinyin = None
        if not force_fallback:
            try:
                from pypinyin import lazy_pinyin, Style

                self.pinyin = lambda text: lazy_pinyin(
                    text, style=Style.NORMAL, strict=False
                )
            except ImportError:
                pass

    def chinese(self, text):
        if text in self.phrases:
            codes = self.phrases[text]
        elif self.pinyin:
            codes = [normalize(c) for c in self.pinyin(text)]
        else:
            codes = []
            offset = 0
            while offset < len(text):
                # Prefer existing phrases to resolve polyphones without pypinyin.
                for end in range(min(len(text), offset + 16), offset + 1, -1):
                    word = text[offset:end]
                    if word in self.phrases:
                        codes.extend(self.phrases[word])
                        offset = end
                        break
                else:
                    if text[offset] not in self.chars:
                        raise ValueError(
                            f"No local pronunciation for {text[offset]!r} in {text!r}"
                        )
                    codes.append(self.chars[text[offset]])
                    offset += 1
        if len(codes) != len(text) or not all(PINYIN.fullmatch(c) for c in codes):
            raise ValueError(f"Invalid pronunciation: {text!r}: {codes}")
        return codes

    def mixed(self, text, double=False):
        codes = []
        for chunk in re.findall(
            r"[\u3400-\u9fff\U00020000-\U000323af]+|[A-Za-z0-9]+", text
        ):
            if HAN.match(chunk):
                codes.extend(flypy(c) if double else c for c in self.chinese(chunk))
            else:
                codes.append(chunk.lower())
        return "".join(codes)


def read_inbox(path):
    rows = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        word, _, meta = line.partition("\t")
        word = word.strip()
        if not word or not all(
            HAN.fullmatch(c) or c.isascii() and c.isalnum() for c in word
        ):
            raise ValueError(
                f"{path}:{number}: only Han characters and ASCII letters/digits are supported"
            )
        match = re.search(r"\badded:(\d{4}-\d{2})\b", meta)
        added = dt.date.fromisoformat(match[1] + "-01") if match else None
        if "added:" in meta and not match:
            raise ValueError(f"{path}:{number}: invalid added:YYYY-MM")
        # Repeated proposal lines must not silently discard pin/date metadata.
        if word in rows and rows[word] != (added, bool(re.search(r"\bpinned\b", meta))):
            raise ValueError(f"{path}:{number}: conflicting metadata for {word}")
        rows[word] = (added, bool(re.search(r"\bpinned\b", meta)))
    return rows


def llm_clean(rows):
    """Optional, explicitly opted-in review; unavailable service falls back to rules.

    Only proposed public terms are sent, never environment values or repository data.
    The service may remove terms, but cannot inject new ones.
    """
    key = os.getenv("OPENAI_API_KEY") or os.getenv("GITHUB_TOKEN")
    base = os.getenv("QIWO_LLM_BASE_URL")
    if not key or not base:
        print("LLM unavailable: using local rules")
        return rows
    payload = {
        "model": os.getenv("QIWO_LLM_MODEL", "gpt-4o-mini"),
        "messages": [
            {
                "role": "user",
                "content": 'Return JSON {"terms": [...]} retaining only correctly spelled public technology terms from: '
                + json.dumps(list(rows), ensure_ascii=False),
            }
        ],
        "response_format": {"type": "json_object"},
    }
    try:
        req = urllib.request.Request(
            base.rstrip("/") + "/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                "Authorization": "Bearer " + key,
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.load(response)
        terms = json.loads(result["choices"][0]["message"]["content"])["terms"]
        if (
            not isinstance(terms, list)
            or not terms
            or not all(isinstance(t, str) and t in rows for t in terms)
        ):
            raise ValueError("invalid LLM terms")
        return {term: rows[term] for term in terms}
    except Exception:
        # Do not print exception objects that may contain credentials or remote bodies.
        print("LLM review unavailable or invalid: using local rules")
        return rows


def dictionary(name, rows):
    return (
        f'# Generated by tools/build_hotwords.py; edit hotwords_inbox.txt instead.\n---\nname: {name}\nversion: "1"\nsort: by_weight\n...\n'
        + "".join(f"{word}\t{code}\t{weight}\n" for word, code, weight in sorted(rows))
    )


def package(out, files):
    out.mkdir(parents=True, exist_ok=True)
    records = [
        {
            "path": str(p.relative_to(ROOT)),
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            "bytes": p.stat().st_size,
        }
        for p in files
    ]
    version = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()[
        :16
    ]
    manifest = (
        json.dumps({"version": version, "files": records}, ensure_ascii=False, indent=2)
        + "\n"
    )
    (out / "manifest.json").write_text(manifest, encoding="utf-8")
    archive = out / f"qiwo-hotwords-{version}.tar.gz"
    with archive.open("wb") as raw, gzip.GzipFile(
        filename="", fileobj=raw, mode="wb", mtime=0
    ) as gz, tarfile.open(fileobj=gz, mode="w") as tar:
        for name, content in [
            (str(p.relative_to(ROOT)), p.read_bytes()) for p in files
        ] + [("manifest.json", manifest.encode())]:
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(content))
    print(
        f"Package: {archive} SHA-256={hashlib.sha256(archive.read_bytes()).hexdigest()}"
    )


def build(args):
    rows = read_inbox(args.inbox)
    if args.llm:
        rows = llm_clean(rows)
    pron = Pronouncer(root=ROOT, force_fallback=args.no_pypinyin)
    cn, en, mixed, double, archived = [], [], [], [], []
    skipped = 0
    for word, (added, pinned) in sorted(rows.items()):
        age = (
            (args.today.year - added.year) * 12 + args.today.month - added.month
            if added
            else 0
        )
        if age > 6 and not pinned:
            archived.append(f"{word}\t# added:{added:%Y-%m} archived:age>6months\n")
            continue
        if all(HAN.fullmatch(c) for c in word):
            if word in pron.existing:
                skipped += 1
                continue
            cn.append((word, " ".join(pron.chinese(word)), 800))
        elif not HAN.search(word):
            en.append((word, word, 800))
        else:
            mixed.append((word, pron.mixed(word)))
            double.append((word, pron.mixed(word, True)))
    hot = ROOT / "hotwords"
    outputs = {
        "qiwo_hot_cn.dict.yaml": dictionary("qiwo_hot_cn", cn),
        "qiwo_hot_en.dict.yaml": dictionary("qiwo_hot_en", en),
        "qiwo_hot_cn_en.txt": "# Rime table\n# coding: utf-8\n"
        + "".join(f"{w}\t{c}\t800\n" for w, c in mixed),
        "qiwo_hot_cn_en_flypy.txt": "# Rime table\n# coding: utf-8\n"
        + "".join(f"{w}\t{c}\t800\n" for w, c in double),
        "archived.txt": "# Generated archive; restore via pinned in hotwords_inbox.txt.\n"
        + "".join(archived),
    }
    for name, text in outputs.items():
        (hot / name).write_text(text, encoding="utf-8")
    print(
        f'Hotwords: inbox={len(rows)}, cn={len(cn)}, en={len(en)}, mixed={len(mixed)}, existing={skipped}, archived={len(archived)}, pronunciation={"pypinyin" if pron.pinyin else "local"}'
    )
    if args.package:
        package(args.package, [hot / name for name in outputs] + [ROOT / "LICENSE"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--inbox", type=Path, default=ROOT / "hotwords/hotwords_inbox.txt"
    )
    parser.add_argument("--today", type=dt.date.fromisoformat, default=dt.date.today())
    parser.add_argument(
        "--no-pypinyin", action="store_true", help="force zero-dependency pronunciation"
    )
    parser.add_argument(
        "--llm",
        action="store_true",
        help="opt in to remote cleaning when credentials and base URL are configured",
    )
    parser.add_argument("--package", type=Path)
    args = parser.parse_args()
    try:
        build(args)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")


if __name__ == "__main__":
    main()
