"""Offline tests for discovery, source grounding, and review output."""
import datetime as dt
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import call, patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import discover_hotwords as d
from test_hotwords import fixture_dict


class DiscoveryTests(unittest.TestCase):
    def http_error(self, code, message=""):
        error = HTTPError("private-url", code, message, {}, io.BytesIO())
        self.addCleanup(error.close)
        return error

    def test_structured_sources(self):
        repos = {"items": [{"name": "NewKit", "description": "SDK"}]}
        self.assertEqual(next(d.github(json.dumps(repos))).word, "NewKit")
        models = {"recentlyTrending": [{"repoData": {
            "id": "Org/Qwen4-35B-A3B", "authorData": {"type": "org"}}}]}
        self.assertEqual([r.word for r in d.huggingface(json.dumps(models)) if d.clean(r.word)],
                         ["Org", "Qwen4"])
        words = ["流光引擎", "Wikipedia:介绍", "Special:搜索", "首页", "2026年12月",
                 "2026年世界盃", "某某遇害案", "某某事件", "123", "一二三四五六七", "含 空格", "https://x", "2026"]
        words.extend(["朴珍榮", "防彈少年團", "蔡天鳳碎屍案", "崔傘"])
        words.extend(["臺南縣", "臺灣", "吳克群", "信號2", "國會", "張嘉郡", "百日謊言", "夢響年代"])
        raw = {"items": [{"articles": [{"article": w} for w in words]}]}
        self.assertEqual([r.word for r in d.wiki(json.dumps(raw))], ["流光引擎"])

    def test_rss_and_atom(self):
        for raw in ["<rss><item><title>产品发布</title><description>流光引擎</description></item></rss>",
                    '<feed xmlns="urn:atom"><entry><title>产品发布</title><summary>流光引擎</summary></entry></feed>']:
            row, = d.rss(raw, "少数派")
            self.assertEqual((row.word, row.reason), ("", "产品发布 流光引擎"))

    def test_community_titles(self):
        fixtures = [
            ("B站热搜", {"data": {"trending": {"list": [{"keyword": " 电子榨菜 "}]}}}, "电子榨菜"),
            ("今日头条", {"data": [{"Title": "新技术&amp;趋势"}]}, "新技术&趋势"),
            ("V2EX", [{"title": "工具", "content": "<b>整活</b> https://example.org"}], "工具 整活"),
        ]
        for source, data, expected in fixtures:
            row, = d.community(json.dumps(data), source)
            self.assertEqual(row, d.Item("", "slang", expected, source))

    def test_slang_and_chinese_terms_need_matching_source(self):
        pool = [d.Item("", "tech", "今日新品", "IT之家"),
                d.Item("", "tech", "推出流光引擎", "IT之家"),
                d.Item("", "slang", "大家都在整活", "B站热搜")]
        items = [{"word": "流光引擎", "category": "tech", "source": "IT之家"},
                 {"word": "整活", "category": "Slang", "source": "B站热搜"},
                 {"word": "整活", "category": "slang", "source": "IT之家"},
                 {"word": "不存在", "category": "general", "source": "IT之家"}]
        raw = json.dumps({"choices": [{"message": {"content": json.dumps(items)}}]})
        with patch.object(d, "request", return_value=raw):
            result = d.refine(pool, "fixture", 35, "test", single=True, english=False)
        self.assertEqual([(r.word, r.category) for r in result], [("流光引擎", "tech"), ("整活", "slang")])

    def test_collect_continues_and_retries_previous_wiki_day(self):
        wiki = json.dumps({"items": [{"articles": [{"article": "流光引擎"}]}]})
        with patch.object(d, "request", side_effect=[TimeoutError()] * 13 + [wiki]) as req:
            rows, stats = d.collect(dt.date(2026, 12, 11))
        self.assertEqual(rows[0].word, "流光引擎")
        self.assertIn("失败", stats["GitHub"])
        self.assertTrue(all(c.kwargs["timeout"] == 8 for c in req.call_args_list))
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
                rows, mode = d.choose(pool[:1], {"已有"}, 25)
                self.assertEqual(req.call_args.args[0], "https://api.openai.com/v1/chat/completions")
                self.assertEqual([r.word for r in rows], ["流光引擎"])
                self.assertIn("LLM", mode)
            for response in [envelope("{}"), envelope('[{"word":7}]'), envelope("bad"), OSError()]:
                with patch.object(d, "request", side_effect=[response, response]):
                    rows, mode = d.choose(pool, set(), 25)
                    self.assertEqual([r.word for r in rows], ["NewKit"])
                    self.assertEqual(mode.count("结构化规则降级模式"), 2)

    @patch.dict(os.environ, {"HOTWORDS_LLM_API_KEY": "fixture"}, clear=True)
    def test_retry_and_fenced_array(self):
        item = d.Item("NewKit", "tech", "SDK", "GitHub")
        content = "推荐如下：\n```json\n" + json.dumps([vars(item)]) + "\n```\n以上。"
        response = json.dumps({"choices": [{"message": {"content": content}}]})
        for error in (TimeoutError(), URLError(TimeoutError()), self.http_error(429)):
            with self.subTest(error=error), patch.object(d.time, "sleep") as sleep, \
                    patch.object(d, "request", side_effect=[error, response]) as req:
                self.assertEqual(d.choose([item], set(), 25), ([item], "中文路：未调用（0 条） · 英文路：LLM 第 1 顺位命中（1 条）"))
                sleep.assert_called_once_with(5)
                self.assertEqual([c.kwargs["timeout"] for c in req.call_args_list], [90, 90])

    @patch.dict(os.environ, {"HOTWORDS_LLM_API_KEY": "private-key"}, clear=True)
    def test_retry_exhaustion_and_redaction(self):
        item = d.Item("NewKit", "tech", "SDK", "GitHub")
        for code, waits in [(503, [5]), (401, []), (None, [5])]:
            error = self.http_error(code, "private-key") if code else TimeoutError("private-key")
            with self.subTest(code=code), patch.object(d.time, "sleep") as sleep, \
                    patch.object(d, "request", side_effect=error) as req, \
                    patch("sys.stderr", new_callable=io.StringIO) as log:
                self.assertEqual(d.choose([item], set(), 25), ([item], "中文路：未调用（0 条） · 英文路：结构化规则降级模式（1 条）"))
                self.assertEqual(req.call_count, len(waits) + 1)
                self.assertEqual(sleep.call_args_list, [call(n) for n in waits])
                self.assertIn(f"HTTP {code}" if code else "TimeoutError", log.getvalue())
                self.assertNotIn("private-key", log.getvalue())

    def test_model_pool_empty_and_single(self):
        for value, expected in [(" ,\r\n ", "gpt-4o-mini"), (" , model-a , ", "model-a")]:
            with patch.dict(os.environ, {"HOTWORDS_LLM_MODEL": value}):
                self.assertEqual(d.model_pool(), [expected])

    @patch.dict(os.environ, {"HOTWORDS_LLM_API_KEY": "secret-key",
                             "HOTWORDS_LLM_MODEL": " private-a, , private-b\r\nprivate-c "}, clear=True)
    def test_model_pool_switches_and_stops(self):
        item = d.Item("NewKit", "tech", "SDK", "GitHub")
        response = json.dumps({"choices": [{"message": {"content": json.dumps([vars(item)])}}]})
        for failure in (TimeoutError("secret-key"), b"bad JSON"):
            with patch.object(d.time, "sleep") as sleep, patch("sys.stderr", new_callable=io.StringIO) as log, \
                    patch.object(d, "request", side_effect=[failure, response]) as req:
                rows, mode = d.choose([item], set(), 25)
                self.assertEqual((rows, mode), ([item], "中文路：未调用（0 条） · 英文路：LLM 第 2 顺位命中（1 条）"))
                self.assertEqual([json.loads(c.args[1])["model"] for c in req.call_args_list],
                                 ["private-a", "private-b"])
                self.assertEqual([c.kwargs["timeout"] for c in req.call_args_list], [60, 60])
                sleep.assert_not_called()
                self.assertNotIn("private-", log.getvalue())
                self.assertNotIn("secret-key", log.getvalue())

    @patch.dict(os.environ, {"HOTWORDS_LLM_API_KEY": "fixture",
                             "HOTWORDS_LLM_MODEL": "first\nsecond"}, clear=True)
    def test_model_pool_exhausted(self):
        item = d.Item("NewKit", "tech", "SDK", "GitHub")
        failures = [TimeoutError(), self.http_error(429, "fixture")]
        with patch.object(d.time, "sleep") as sleep, patch("sys.stderr", new_callable=io.StringIO) as log, \
                patch.object(d, "request", side_effect=failures) as req:
            self.assertEqual(d.choose([item], set(), 25), ([item], "中文路：未调用（0 条） · 英文路：结构化规则降级模式（1 条）"))
            self.assertEqual(req.call_count, 2)
            sleep.assert_not_called()
            self.assertIn("#1: TimeoutError", log.getvalue())
            self.assertIn("#2: HTTPError (HTTP 429)", log.getvalue())
            self.assertNotIn("private-url", log.getvalue())

    def test_reasoning_and_tolerant_rows(self):
        pool = [d.Item("AI眼镜", "tech", "", "中文维基"), d.Item("", "ai", "流光引擎", "量子位")]
        rows = [None, {"word": 5}, {"word": "虚构词", "source": "量子位"},
                {"word": " AI眼镜 ", "category": " AI ", "extra": True, "source": "wrong"},
                {"word": "流光引擎", "category": "other", "reason": " ", "source": "量子位"}]
        for prefix, value in [("<think>\n[1]\n</think>", rows),
                              ("<think>example [1]\n", {"items": rows}),
                              ("结果：", {"hotwords": rows, "count": 5})]:
            content = prefix + json.dumps(value) + "\n结束"
            raw = json.dumps({"choices": [{"message": {"content": content}}]})
            with patch.object(d, "request", return_value=raw):
                self.assertEqual(d.refine(pool, "fixture", 25, "test", single=True, english=False), [
                    d.Item("AI眼镜", "ai", "AI眼镜", "中文维基"),
                    d.Item("流光引擎", "ai", "流光引擎", "量子位")])

    @patch.dict(os.environ, {"HOTWORDS_LLM_API_KEY": "secret"}, clear=True)
    def test_safe_response_errors(self):
        item = d.Item("Kit", "tech", "", "GitHub")
        for content, finish, label in [
                (None, "length", "empty content (finish_reason=length)"),
                (" ", "secret", "empty content (finish_reason=unknown)"),
                ('{"items":[],"other":[]}', "stop", "expected array"),
                ("[secret", "stop", "JSONDecodeError: invalid JSON"),
                ("[]", "stop", "no valid items")]:
            raw = json.dumps({"choices": [{"message": {"content": content, "reasoning_content": "secret"},
                                           "finish_reason": finish}]})
            with patch.object(d, "request", return_value=raw), patch("sys.stderr", new_callable=io.StringIO) as log:
                self.assertEqual(d.choose([item], set(), 25), ([item], "中文路：未调用（0 条） · 英文路：结构化规则降级模式（1 条）"))
                self.assertIn(label, log.getvalue())
                self.assertNotIn("secret", log.getvalue())
        self.assertEqual(d.error_label(ValueError("secret")), "ValueError")

    def test_400_retries_without_thinking_extension(self):
        item = d.Item("NewKit", "tech", "SDK", "GitHub")
        response = json.dumps({"choices": [{"message": {"content": json.dumps([vars(item)])}}]})
        for single in (True, False):
            with patch.object(d, "request", side_effect=[self.http_error(400), response]) as req:
                self.assertEqual(d.refine([item], "fixture", 25, "test", single, english=True), [item])
                first, second = [json.loads(c.args[1]) for c in req.call_args_list]
                self.assertIs(first.pop("enable_thinking"), False)
                self.assertEqual(second, first)

    def test_repeated_400_stops_after_one_fallback(self):
        errors = [self.http_error(400), self.http_error(400)]
        with patch.object(d, "request", side_effect=errors) as req:
            with self.assertRaises(HTTPError):
                d.refine([], "fixture", 25, "test", single=True, english=True)
            self.assertEqual(req.call_count, 2)

    def test_llm_context_limits(self):
        pool = [d.Item(f"Kit{i}", "tech", "长" * 200, "GitHub") for i in range(110)]
        response = json.dumps({"choices": [{"message": {"content": "[]"}}]})
        with patch.object(d, "request", return_value=response) as req:
            with self.assertRaisesRegex(ValueError, "no valid items"):
                d.refine(pool, "fixture", 25, "test", single=True, english=True)
        payload = json.loads(req.call_args.args[1])
        self.assertIs(payload["enable_thinking"], False)
        self.assertEqual(payload["temperature"], 0.2)
        self.assertEqual(payload["max_tokens"], 4096)
        sent = json.loads(payload["messages"][1]["content"])
        self.assertEqual(sent, [[r.word, "tech", "长" * 70, "GitHub"] for r in pool[:40]])

    def test_source_balance_and_wiki_cap(self):
        sources = ["中文维基", "GitHub", "Hugging Face", "少数派", "阮一峰", "量子位",
                   "IT之家", "36氪", "爱范儿", "机核", "B站热搜", "今日头条", "V2EX"]
        pool = [d.Item(f"Kit{i}", "tech", "", source) for source in sources for i in range(30)]
        for english, limit, allowed in [(True, 40, d.ENGLISH_SOURCES), (False, 75, d.CHINESE_SOURCES)]:
            selected = d.llm_candidates(pool, english)
            self.assertEqual(len(selected), limit)
            self.assertEqual({r.source for r in selected}, set(allowed))
            for source in allowed:
                words = [r.word for r in selected if r.source == source]
                self.assertEqual(words, [f"Kit{i}" for i in range(len(words))])
        self.assertEqual(len(d.llm_candidates(pool[:30], False)), 9)

    @patch.dict(os.environ, {"HOTWORDS_LLM_API_KEY": "test"}, clear=True)
    def test_dual_lane_prompts_and_dedup(self):
        pool = [d.Item("", "tech", "AI眼镜和NewKit", "IT之家"),
                d.Item("NewKit", "tech", "SDK", "GitHub")]
        def response(words):
            return json.dumps({"choices": [{"message": {"content": json.dumps(words)}}]})
        cn = [{"word": w, "source": "IT之家"} for w in ("AI眼镜", "AI眼镜", "NewKit")]
        en = [{"word": w, "source": "GitHub"} for w in ("NewKit", "newkit")]
        with patch.object(d, "request", side_effect=[response(cn), response(en)]) as req:
            rows, mode = d.choose(pool, set(), 35)
        self.assertEqual([r.word for r in rows], ["AI眼镜", "NewKit"])
        self.assertEqual(mode, "中文路：LLM 第 1 顺位命中（1 条） · 英文路：LLM 第 1 顺位命中（1 条）")
        for c, source, quota in zip(req.call_args_list, ("IT之家", "GitHub"), ("22", "13"), strict=True):
            messages = json.loads(c.args[1])["messages"]
            self.assertIn(quota, messages[0]["content"])
            self.assertEqual([r[3] for r in json.loads(messages[1]["content"])], [source])

    @patch.dict(os.environ, {"HOTWORDS_LLM_API_KEY": "test", "HOTWORDS_LLM_MODEL": "a,b"}, clear=True)
    def test_independent_lane_fallback(self):
        cn = d.Item("新词", "general", "标题", "中文维基")
        en = d.Item("NewKit", "tech", "SDK", "GitHub")
        response = json.dumps({"choices": [{"message": {"content": json.dumps([vars(en)])}}]})
        with patch.object(d, "request", side_effect=[TimeoutError(), TimeoutError(), response]):
            rows, mode = d.choose([cn, en], set(), 35)
        self.assertEqual(rows, [cn, en])
        self.assertEqual(mode, "中文路：结构化规则降级模式（1 条） · 英文路：LLM 第 1 顺位命中（1 条）")

    @patch.dict(os.environ, {}, clear=True)
    def test_no_quota_borrowing(self):
        pool = [d.Item(f"Kit{i}", "tech", "SDK", "GitHub") for i in range(30)]
        self.assertEqual(len(d.choose(pool, set(), 35)[0]), 13)
        self.assertEqual(d.choose(pool, set(), 0)[0], [])

    def test_inbox_date_groups(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "inbox"
            rows = [d.Item(w, "tech", "", "GitHub") for w in ("One", "Two", "Three")]
            day = dt.date(2026, 12, 30)
            d.append_words(path, rows[:1], day)
            self.assertEqual(path.read_text(), "# === 2026-12-30 ===\nOne\t# added:2026-12\n")
            d.append_words(path, rows[1:2], day)
            d.append_words(path, rows[2:], day + dt.timedelta(days=1))
            d.append_words(path, [], dt.date(2027, 1, 1))
            self.assertEqual(path.read_text(), (
                "# === 2026-12-30 ===\nOne\t# added:2026-12\nTwo\t# added:2026-12\n"
                "\n# === 2026-12-31 ===\nThree\t# added:2026-12\n"))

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
            self.assertTrue(path.read_text().startswith("# comment\n\n# === 2026-12-11 ===\n流光\t# added:2026-12\n"))
            d.report(root / "report", rows, "结构化规则降级模式", {"GitHub": "取得 4 条"}, pron)
            body = (root / "report").read_text()
            for part in ("liu guang", "ailiuguang", "英文（原拼写）", "无法注音", "取得 4 条",
                         "自动注音预览", "rejected.txt", "上下文&#124;说明", "结构化规则降级模式"):
                self.assertIn(part, body)
