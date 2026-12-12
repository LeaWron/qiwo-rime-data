"""Offline tests with a local upstream commit."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sync_upstream_frost as frost


class FrostTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.up = self.root / "upstream"
        self.up.mkdir()
        self.report = self.root / "report.md"
        self.header = "---\nname: demo\n...\n"

    def put(self, root, path, body):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.header + body, encoding="utf-8")
        return target

    def commit(self):
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=test", "-c",
                      "user.email=test@example.org", "commit", "-qm", "fixture"]):
            subprocess.run(["git", *args], cwd=self.up, check=True)
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.up, text=True).strip()

    def test_whitelist_report_and_idempotency(self):
        protected = ["lua/test.lua", "test.schema.yaml", "hotwords/hotwords_inbox.txt",
                     "qiwo_grammar.yaml", "rime_frost_flypy.dict.yaml", "en_dicts/en_inline.dict.yaml",
                     "cn_dicts_cell/music.dict.yaml"]
        for path in protected:
            self.put(self.root, path, "old")
            self.put(self.up, path, "new")
        for path in ["cn_dicts/base.dict.yaml", "cn_dicts_cell/idiom.dict.yaml",
                     "optional_dicts/cn_dicts_cell/game.dict.yaml"]:
            self.put(self.root, path, "old\n")
            self.put(self.up, path.removeprefix("optional_dicts/"), "new\nsecond\n")
        self.put(self.up, "cn_dicts/ext.dict.yaml", "absent")
        self.put(self.up, "cn_dicts_cell/unknown.dict.yaml", "absent")
        sha = self.commit()
        frost.sync(self.root, self.up, self.report)
        report = self.report.read_text()
        self.assertIn(sha, report)
        self.assertEqual(report.count("| +2 | -1 |"), 3)
        self.assertIn("optional_dicts/cn_dicts_cell/game.dict.yaml", report)
        for path in protected:
            self.assertEqual((self.root / path).read_text(), self.header + "old")
        for path in ["cn_dicts/ext.dict.yaml", "cn_dicts_cell/unknown.dict.yaml",
                     "cn_dicts_cell/game.dict.yaml"]:
            self.assertFalse((self.root / path).exists())
        frost.sync(self.root, self.up, self.report)
        self.assertIn("更新 0", self.report.read_text())

    def test_english_repairs_and_rejections(self):
        path = "en_dicts/en_ext.dict.yaml"
        target = self.put(self.root, path, "old\told\n")
        good = "# comment\nTCP/IP\tTCP/IP\nDALL·E\tDALL·E\n"
        bad = "missing\n\tcode\nterm\t\nword\ttwo words\nword\tcode\tno\n"
        self.put(self.up, path, good + bad + "\n".join(frost.REPAIRS) + "\n")
        self.commit()
        frost.sync(self.root, self.up, self.report)
        self.assertEqual(target.read_text(), self.header + good +
                         "iPhone Air\tiPhone\t1\nmacOS Tahoe\tmacOS\t9\nTurso\tTurso\nMacBook Neo\tMacBookNeo\n")
        self.assertIn("过滤异常英文行 5 条，修复已知编码 4 条", self.report.read_text())

    def test_symlink_refused(self):
        target = self.put(self.root, "cn_dicts/base.dict.yaml", "old")
        (self.up / "cn_dicts").mkdir()
        (self.up / "cn_dicts/base.dict.yaml").symlink_to(target)
        self.commit()
        with self.assertRaisesRegex(ValueError, "symlink"):
            frost.sync(self.root, self.up, self.report)
