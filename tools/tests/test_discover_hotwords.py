"""Offline tests for discovery, source grounding, and review output."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import discover_hotwords as d
from test_hotwords import fixture_dict


class DiscoveryTests(unittest.TestCase):
    def test_structured_sources(self):
        repos = {"items": [{"name": "NewKit", "description": "SDK"}]}
        self.assertEqual(next(d.github(json.dumps(repos))).word, "NewKit")
        models = {"recentlyTrending": [{"repoData": {
            "id": "Org/Qwen4-35B-A3B", "authorData": {"type": "org"}}}]}
        self.assertEqual([r.word for r in d.huggingface(json.dumps(models)) if d.clean(r.word)],
                         ["Org", "Qwen4"])
        words = ["流光引擎", "Wikipedia:介绍", "Special:搜索", "首页", "2026年12月",
                 "2026年世界盃", "某某遇害案", "某某事件", "123", "一二三四五六七", "含 空格", "https://x", "2026"]
        raw = {"items": [{"articles": [{"article": w} for w in words]}]}
        self.assertEqual([r.word for r in d.wiki(json.dumps(raw))], ["流光引擎"])

    def test_rss_and_atom(self):
        for raw in ["<rss><item><title>产品发布</title><description>流光引擎</description></item></rss>",
                    '<feed xmlns="urn:atom"><entry><title>产品发布</title><summary>流光引擎</summary></entry></feed>']:
            row, = d.rss(raw, "少数派")
            self.assertEqual((row.word, row.reason), ("", "产品发布 流光引擎"))

    def test_collect_continues_and_retries_previous_wiki_day(self):
        wiki = json.dumps({"items": [{"articles": [{"article": "流光引擎"}]}]})
        with patch.object(d, "request", side_effect=[TimeoutError()] * 6 + [wiki]) as req:
            rows, stats = d.collect(dt.date(2026, 12, 11))
        self.assertEqual(rows[0].word, "流光引擎")
        self.assertIn("失败", stats["GitHub"])
        self.assertTrue(req.call_args.args[0].endswith("/2026/12/09"))

    def test_local_exclusions(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for folder, word in [("cn_dicts", "已有"), ("en_dicts", "Alpha"), ("hotwords", "Beta")]:
                fixture_dict(root / folder / "fixture.dict.yaml", word + "\n")
            for name, word in [("hotwords_inbox", "Gamma"), ("archived", "Delta"), ("rejected", "Never")]:
                (root / "hotwords" / (name + ".txt")).write_text("# header\n" + word + "\t# meta\n")
            known = d.existing(root)
            words = ["已有", "ALPHA", "beta", "GAMMA", "delta", "never", "NewKit", "newkit", "NextKit"]
            with patch.dict(os.environ, {}, clear=True):
                rows, _ = d.choose([d.Item(w, "tech", "", "GitHub") for w in words], known, 1)
            self.assertEqual([r.word for r in rows], ["NewKit"])

    def test_llm(self):
        pool = [d.Item("", "tech", "流光引擎、已有", "少数派"), d.Item("NewKit", "tech", "", "GitHub")]
        items = [dict(word=w, category="tech", reason="新产品", source="少数派")
                 for w in ["已有", "虚构词", "流光引擎", "流光引擎"]]
        def envelope(content):
            return json.dumps({"choices": [{"message": {"content": content}}]})
        with patch.dict(os.environ, {"HOTWORDS_LLM_API_KEY": "fixture"}, clear=True):
            with patch.object(d, "request", return_value=envelope(json.dumps(items))) as req:
                rows, mode = d.choose(pool, {"已有"}, 25)
                self.assertEqual(req.call_args.args[0], "https://api.openai.com/v1/chat/completions")
                self.assertEqual([r.word for r in rows], ["流光引擎"])
                self.assertIn("LLM", mode)
            for response in [envelope("{}"), envelope('[{"word":7}]'), envelope("bad"), OSError()]:
                with patch.object(d, "request", side_effect=[response]):
                    rows, mode = d.choose(pool, set(), 25)
                    self.assertEqual([r.word for r in rows], ["NewKit"])
                    self.assertEqual(mode, "结构化规则降级模式")

    def test_inbox_and_report(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            fixture_dict(root / "cn_dicts/8105.dict.yaml", "光\tguang\n流\tliu\n")
            for path in ("cn_dicts/base.dict.yaml", "cn_dicts/ext.dict.yaml", "kMandarin.dict.yaml"):
                fixture_dict(root / path, "")
            pron = d.Pronouncer(root, force_fallback=True)
            rows = [d.Item(w, "tech", "上下文|说明", "GitHub") for w in ("流光", "AI流光", "Kit", "未知")]
            path = root / "inbox"
            path.write_text("# comment")
            d.append_words(path, rows, dt.date(2026, 12, 11))
            self.assertTrue(path.read_text().startswith("# comment\n流光\t# added:2026-12\n"))
            d.report(root / "report", rows, "结构化规则降级模式", {"GitHub": "取得 4 条"}, pron)
            body = (root / "report").read_text()
            for part in ("liu guang", "ailiuguang", "英文（原拼写）", "无法注音", "取得 4 条",
                         "自动注音预览", "rejected.txt", "上下文&#124;说明", "结构化规则降级模式"):
                self.assertIn(part, body)
