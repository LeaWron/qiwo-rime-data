"""Boundary and artifact tests, including the zero-dependency build path."""

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_hotwords as hot
import build_en_inline as inline


def fixture_dict(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\nname: fixture\n...\n" + body, encoding="utf-8")


class HotwordTests(unittest.TestCase):
    def test_full_fallback_build_and_expiry_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "hotwords").mkdir()
            fixture_dict(
                root / "cn_dicts/8105.dict.yaml",
                "智\tzhi\t100\n能\tneng\t100\n体\tti\t100\n长\tzhang\t200\n长\tchang\t100\n",
            )
            fixture_dict(root / "kMandarin.dict.yaml", "㐀\tqiū\n")
            fixture_dict(root / "cn_dicts/base.dict.yaml", "已有\tyi you\t100\n")
            fixture_dict(root / "cn_dicts/ext.dict.yaml", "")
            (root / "hotwords/pronunciation_overrides.tsv").write_text("长\tchang\n")
            (root / "hotwords/hotwords_inbox.txt").write_text(
                "# comment\n智能体\t# added:2026-06\n已有\n"
                "Expired\t# added:2026-05\nPinned\t# added:2025-01 pinned\n"
                "MCP服务\t# added:2025-01\nClaude\n长\n㐀\n"
            )
            args = argparse.Namespace(
                inbox=root / "hotwords/hotwords_inbox.txt",
                today=dt.date(2026, 12, 10),
                no_pypinyin=True,
                llm=False,
                package=None,
            )
            with patch.object(hot, "ROOT", root):
                hot.build(args)
            cn = (root / "hotwords/qiwo_hot_cn.dict.yaml").read_text()
            self.assertIn("智能体\tzhi neng ti\t800", cn)  # exactly six months retained
            self.assertIn("㐀\tqiu\t800", cn)  # local accented kMandarin fallback
            self.assertIn(
                "长\tchang\t800", cn
            )  # reviewed polyphone overrides frequency
            self.assertNotIn("已有\t", cn)
            en = (root / "hotwords/qiwo_hot_en.dict.yaml").read_text()
            self.assertIn("Pinned\tPinned\t800", en)
            self.assertNotIn("Expired\t", en)
            archived = (root / "hotwords/archived.txt").read_text()
            self.assertIn("Expired\t", archived)
            self.assertIn("MCP服务\t", archived)

    def test_pypinyin_selected_when_available(self):
        class Style:
            NORMAL = "normal"

        class Module:
            pass

        fake = Module()
        fake.Style = Style
        fake.lazy_pinyin = lambda text, **kwargs: ["zhi", "neng", "ti"]
        with patch.dict(sys.modules, pypinyin=fake):
            pron = hot.Pronouncer()
            self.assertIsNotNone(pron.pinyin)
            self.assertEqual(pron.chinese("智能体"), ["zhi", "neng", "ti"])

    def test_invalid_annotation_or_input_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "inbox.txt"
            for text in [
                "Word\t# added:2026-99",
                "Word\t# added:December",
                "Bad Word",
                "A\t# pinned\nA",
            ]:
                p.write_text(text)
                with self.assertRaises(ValueError):
                    hot.read_inbox(p)

    def test_no_credentials_never_calls_network(self):
        rows = {"MCP": (None, False)}
        with patch.dict(os.environ, {}, clear=True), patch.object(
            hot.urllib.request, "urlopen"
        ) as network:
            self.assertEqual(hot.llm_clean(rows), rows)
            network.assert_not_called()

    def test_package_hashes_and_reproducibility(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            files = [hot.ROOT / "hotwords/qiwo_hot_cn.dict.yaml", hot.ROOT / "LICENSE"]
            hot.package(out, files)
            archive = next(out.glob("*.tar.gz"))
            initial = archive.read_bytes()
            hot.package(out, files)
            self.assertEqual(initial, archive.read_bytes())
            with tarfile.open(archive) as tar:
                manifest = json.load(tar.extractfile("manifest.json"))
                for entry in manifest["files"]:
                    body = tar.extractfile(entry["path"]).read()
                    self.assertEqual(hashlib.sha256(body).hexdigest(), entry["sha256"])
                    self.assertEqual(len(body), entry["bytes"])

    def test_flypy_and_mixed_codes(self):
        pron = hot.Pronouncer(force_fallback=True)
        self.assertEqual("".join(map(hot.flypy, ["zhi", "neng", "ti"])), "vingti")
        self.assertEqual(pron.mixed("MCP服务", True), "mcpfuwu")
        self.assertEqual(pron.mixed("Git工作树", True), "gitgszouu")
        self.assertEqual(pron.mixed("Token消耗"), "tokenxiaohao")

    def test_english_conflict_filter_and_casing(self):
        rows = inline.select()
        self.assertEqual(len(rows), 4500)
        by_code = {code: word for word, code, _ in rows}
        legal = hot.pinyin_syllables()
        self.assertFalse(set(by_code) & legal)
        self.assertTrue(all(len(code) > 3 or code in inline.SHORT for code in by_code))
        for text in ["Docker", "GitHub", "Python", "Claude", "MCP"]:
            self.assertEqual(by_code[text.lower()], text)


if __name__ == "__main__":
    unittest.main()
