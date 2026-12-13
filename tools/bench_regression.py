#!/usr/bin/env python3
"""Isolated five-category librime regression suite; --gram enables model assertions.

Requires PyYAML (same dependency as validate.py) and a Lua/octagram-enabled librime.
The AI probe uses direct and loopback modes and the sibling companion native transport source
(or a built module set via QIWO_AI_TEST_TRANSPORT). No public network is used.
Each native worker runs in its own process. Logs and JSON are retained outside the
repository. Commit/selection checks run after every no-learning corpus comparison.
"""

from __future__ import annotations
import argparse
import ctypes as C
from simulate_keys import RimeCommit
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
from rime_runtime import Rime, find_library

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tools/fixtures"
LONG_SHA256 = "ad64599129fdb47596f36ddd82e981f296f8d2917a204d2c2dd78ed576916936"
ABBREVIATIONS = [
    "nh",
    "zg",
    "sjk",
    "zhguo",
    "chsh",
    "x'ai",
    "an",
    "en",
    "in",
    "un",
    "ian",
]


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def correction_examples():
    return [
        row | {"shape": shape}
        for shape, file in [
            ("substitution", "correction_typos.json"),
            ("insertion", "correction_insertions.json"),
            ("transposition", "correction_transpositions.json"),
        ]
        for row in load(file)
    ]


def distance(left, right):
    row = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        nxt = [i]
        for j, b in enumerate(right, 1):
            nxt.append(min(nxt[-1] + 1, row[j] + 1, row[j - 1] + (a != b)))
        row = nxt
    return row[-1]


def metric(rows):
    edits = sum(distance(row["top1"], row["answer"]) for row in rows)
    chars = sum(len(row["answer"]) for row in rows)
    return dict(
        sentences=len(rows),
        exact=sum(row["top1"] == row["answer"] for row in rows),
        exact_rate=sum(row["top1"] == row["answer"] for row in rows) / len(rows),
        char_accuracy=1 - edits / chars,
        edit_distance=edits,
        answer_characters=chars,
    )


def clean_comments(observation):
    banned = ("〔邻键", "〔原样英文〕", "〔热词〕")
    for segment in observation["segments"]:
        for candidate in segment["candidates"]:
            assert not any(label in candidate["comment"] for label in banned), candidate
            if candidate["type"] in ("inline_en", "hot_en") or candidate.get(
                "genuine_type"
            ) in ("inline_en", "hot_en"):
                assert candidate["comment"] == "", candidate


def read_commit(runtime):
    commit = RimeCommit()
    commit.data_size = C.sizeof(commit) - C.sizeof(C.c_int)
    if not runtime.get_commit(runtime.sid, C.byref(commit)):
        return ""
    text = (commit.text or b"").decode()
    runtime.free_commit(C.byref(commit))
    return text


def query_example(runtime, example, use_preview=False):
    read_commit(runtime)  # Discard commits from earlier independent test inputs.
    if example.get("direct_commit"):
        runtime.clear(runtime.sid)
        presses = []
        for key in example["keys"]:
            assert runtime.simulate(runtime.sid, key.encode())
            # Fetch the commit before the F12 observer sends another key event.
            committed = read_commit(runtime)
            snapshot = runtime.snapshot()
            observation = runtime.inspect()
            assert committed == key, (example, key, committed)
            assert not observation["is_composing"] and observation["input"] == "", observation
            assert not observation["segments"] and not snapshot["candidates"], (observation, snapshot)
            presses.append(dict(commit_text=committed, is_composing=False, candidates=[]))
        actual = "".join(row["commit_text"] for row in presses)
        assert actual == example["expected"], (example, actual)
        observation.update(commit_text=actual, presses=presses)
    else:
        snapshot = runtime.query(example["keys"])
        observation = runtime.inspect()
        actual = snapshot["preview"] if use_preview else snapshot["top1"]
    return snapshot, observation, actual


def check_native_selection(runtime):
    # Earlier option-comparison queries may have directly committed punctuation.
    read_commit(runtime)
    results = []
    for schema, prefix, suffix in [
        ("rime_frost", "woyong", "guanli"),
        ("rime_frost_double_pinyin_flypy", "woys", "grli"),
    ]:
        runtime.schema(schema)
        keys = prefix + "`useState`" + suffix
        runtime.query(keys)
        observation = runtime.inspect()
        segments = observation["segments"]
        assert len(segments) == 3 and [s["tag"] for s in segments] == [
            "abc",
            "inline_en",
            "abc",
        ], observation
        assert [(s["start"], s["end"]) for s in segments] == [
            (0, len(prefix)),
            (len(prefix), len(prefix) + 10),
            (len(prefix) + 10, len(keys)),
        ]
        assert (
            len(segments[0]["candidates"]) > 1 and len(segments[2]["candidates"]) > 1
        ), observation
        clean_comments(observation)
        commits = []
        for alternative in [False, True]:
            runtime.query(keys)
            # Native caret/navigation activates the earlier Chinese menu. Both
            # paging and native selection must remain available for that span.
            runtime.caret(len(prefix))
            first_page = runtime.snapshot()["candidates"]
            assert runtime.simulate(runtime.sid, b"{Page_Down}")
            assert runtime.snapshot()["candidates"] != first_page
            assert runtime.simulate(runtime.sid, b"{Page_Up}")
            assert runtime.snapshot()["top1"] == "我用"
            assert runtime.choose(0)
            runtime.caret(len(prefix) + 10)
            assert runtime.snapshot()["top1"] == "useState"
            assert runtime.choose(0)
            last = runtime.snapshot()
            assert len(last["candidates"]) > 1
            wanted = "惯例" if alternative else "管理"
            index = next(
                i for i, row in enumerate(last["candidates"]) if row[0] == wanted
            )
            assert runtime.choose(index)
            cm = RimeCommit()
            cm.data_size = C.sizeof(cm) - C.sizeof(C.c_int)
            assert runtime.get_commit(runtime.sid, C.byref(cm))
            actual = cm.text.decode()
            runtime.free_commit(C.byref(cm))
            assert actual == "我用useState" + wanted, actual
            commits.append(actual)
        # Selecting a partial Chinese candidate must also keep the remaining
        # syllables editable: 我 + 永, not a hard-coded whole-span concatenation.
        runtime.query(keys)
        runtime.caret(len(prefix))
        menu = runtime.snapshot()["candidates"]
        assert runtime.choose(next(i for i, row in enumerate(menu) if row[0] == "我"))
        runtime.caret(len(prefix))
        menu = runtime.snapshot()["candidates"]
        assert runtime.choose(next(i for i, row in enumerate(menu) if row[0] == "永"))
        runtime.caret(len(prefix) + 10)
        assert runtime.choose(0)
        menu = runtime.snapshot()["candidates"]
        assert runtime.choose(next(i for i, row in enumerate(menu) if row[0] == "管理"))
        cm = RimeCommit()
        cm.data_size = C.sizeof(cm) - C.sizeof(C.c_int)
        assert runtime.get_commit(runtime.sid, C.byref(cm))
        actual = cm.text.decode()
        runtime.free_commit(C.byref(cm))
        assert actual == "我永useState管理", actual
        commits.append(actual)
        results.append(
            dict(
                schema=schema,
                keys=keys,
                segments=segments,
                commits=commits,
                passed=True,
            )
        )
    return results


def check_hidden_hints(runtime, show_comment=True):
    """Real custom patch, isolated from the user's Rime directory."""
    runtime.schema("rime_frost")
    runtime.option("spelling_correction_comment", show_comment)
    runtime.option("spelling_correction", False)
    native = runtime.query("nihao")
    assert native["top1"] == "你好" and all(
        "［" not in comment for _, comment in native["candidates"]
    ), native
    runtime.option("spelling_correction", True)
    assert runtime.query("nihao") == native, "Exact input must remain unchanged"
    rows = []
    for keys, expected in [
        ("nijao", "你好"), ("zhonggho", "中国"), ("xiexir", "谢谢"),
        ("nihjao", "你好"), ("woemn", "我们"),
    ]:
        # Send actual individual keys and enforce the budget at each step.
        runtime.clear(runtime.sid)
        for key in keys:
            previous = int(runtime.property("qiwo_correction_queries"))
            assert runtime.simulate(runtime.sid, key.encode())
            snapshot = runtime.snapshot()
            queries = int(runtime.property("qiwo_correction_queries")) - previous
            assert 0 <= queries <= 5, (keys, key, queries)
        assert snapshot["top1"] == expected and snapshot["preedit"] == keys, snapshot
        corrections = [
            c for segment in runtime.inspect()["segments"]
            for c in segment["candidates"]
            if c["type"] == "spelling_correction"
            or c.get("genuine_type") == "spelling_correction"
        ]
        assert any(c["text"] == expected for c in corrections), corrections
        assert all(c["preedit"] == keys and
                   (bool(re.fullmatch(r"［[a-z ']+］", c["comment"])) if show_comment else c["comment"] == "")
                   for c in corrections), corrections
        if show_comment and keys in ("nijao", "nihjao"):
            assert next(c for c in corrections if c["text"] == expected)["comment"] == "［ni hao］"
        rows.append(dict(keys=keys, expected=expected, snapshot=snapshot,
                         corrections=corrections, show_comment=show_comment, passed=True))
    return rows


def prepare_ai_probe(user, direct):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import secrets
    import threading
    token = secrets.token_hex(32)
    calls = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if direct:
                assert self.path == "/v1/chat/completions"
                message = request["messages"][-1]["content"]
                code = message.splitlines()[0].removeprefix("拼音: ")
                if code in ("nihao", "jintiantianqihenhao"):
                    assert "\n音节: " in message
                    if code == "nihao":
                        assert "\n纠错提示: " in message and "本地候选:" not in message
                    else:
                        assert "\n本地候选: " in message and "纠错提示:" not in message
                calls.append((self.path, code))
                if code == "jintiantianqihenhao":
                    time.sleep(0.5)
                payload = {"choices": [{"message": {"content": "**混排 API**"}}]}
            else:
                assert self.headers["X-Qiwo-Token"] == token
                code = request["input"]
                if code in ("nihao", "jintiantianqihenhao"):
                    assert request["preedit"] and 1 <= len(request["candidates"]) <= 3
                calls.append((self.path, code))
                pending = self.path.endswith("async_query") and calls.count((self.path, code)) == 1
                payload = {"status":"pending"} if pending else {"status":"ready", "candidate":"混排 API"}
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    # Test the same native module delivered by the companion. CI can also
    # provide the target binary when testing the data repository in isolation.
    ext = "dylib" if sys.platform == "darwin" else ("dll" if os.name == "nt" else "so")
    native = user / ("qiwo_ai_transport." + ext)
    if os.environ.get("QIWO_AI_TEST_TRANSPORT"):
        shutil.copyfile(os.environ["QIWO_AI_TEST_TRANSPORT"], native)
    else:
        crate = ROOT.parent / "qiwo-companion/src-tauri/ai-transport"
        command = ["cargo", "build", "--locked", "--release", "--manifest-path", str(crate / "Cargo.toml")]
        result = subprocess.run(command + ["--message-format=json"], check=True, capture_output=True, text=True)
        artifact = next(f for line in result.stdout.splitlines() for f in json.loads(line).get("filenames", [])
                        if Path(f).name in (native.name, "lib" + native.name))
        shutil.copyfile(artifact, native)
    (user / "qiwo_ai_enabled.yaml").write_text("patch:\n  __include: qiwo_ai:/components\n")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state = user / "qiwo_ai_bridge.json"
    state.touch(mode=0o600)
    meta = dict(enabled=True, auto_long_sentence=True, auto_min_length=12, timeout_ms=1500)
    if direct:
        config = user.parent / "ai-fallback.json"
        config.touch(mode=0o600)
        config.write_text(json.dumps(dict(meta, base_url=f"http://127.0.0.1:{server.server_port}/v1",
                                          auto_debounce_ms=100)))
        digest = hashlib.sha256(native.read_bytes()).hexdigest()[:12]
        versioned = native.with_name(f"qiwo_ai_transport_{digest}.{ext}")
        native.rename(versioned)
        meta.update(mode="direct", config_path=str(config), transport_file=versioned.name)
    else:
        meta.update(token=token, port=server.server_port)
    state.write_text(json.dumps(meta))
    return server, calls

def check_ai_probe(runtime, calls, direct):
    manual = "/v1/chat/completions" if direct else "/v1/rewrite"
    code = "jintiantianqihenhao"
    runtime.query("nihao")
    assert not calls
    assert runtime.simulate(runtime.sid, b"{Control+Shift+G}")
    assert runtime.snapshot()["candidates"][0] == ("混排 API", "[AI]"), (runtime.snapshot(), calls, runtime.property("qiwo_ai_input"))
    assert runtime.snapshot()["preedit"] == "nihao"
    assert (manual, "nihao") in calls
    mixed = "woyong`useState`guanli"
    runtime.query(mixed)
    runtime.simulate(runtime.sid, b"{Control+Shift+g}")
    assert runtime.snapshot()["top1"] == "混排 API", runtime.snapshot()
    assert runtime.snapshot()["preedit"] == mixed
    assert (manual, mixed) in calls
    start = time.monotonic()
    first = runtime.query(code)
    elapsed = time.monotonic() - start
    if direct:
        print(f"direct cold async query {elapsed * 1000:.2f} ms")
        assert elapsed < 0.4
    assert all(comment != "[AI]" for _, comment in first["candidates"]), first
    deadline = time.monotonic() + 3
    if direct:
        # Replaying the keys before debounce expires would replace the pending
        # sentence with each prefix. Leave the input idle until HTTP starts.
        while (manual, code) not in calls and time.monotonic() < deadline:
            time.sleep(0.01)
        assert (manual, code) in calls, calls
    again = runtime.query(code)
    while direct and ("混排 API", "[AI]") not in again["candidates"] and time.monotonic() < deadline:
        time.sleep(0.15)
        again = runtime.query(code)
    assert first["top1"] == again["top1"]
    assert again["candidates"][1] == ("混排 API", "[AI]"), again
    assert (manual if direct else "/v1/async_query", code) in calls
    runtime.schema("rime_frost_double_pinyin_flypy")
    count = len(calls)
    runtime.query("woys")
    runtime.simulate(runtime.sid, b"{Control+Shift+G}")
    assert len(calls) == count

def worker(args):
    user = args.output_dir / args.worker
    if user.exists():
        raise RuntimeError(f"Refusing to reuse generated directory {user}")
    shutil.copytree(
        ROOT,
        user,
        ignore=shutil.ignore_patterns(
            ".git",
            "build",
            "sync",
            "*.userdb",
            "__pycache__",
            "optional_dicts",
            "*.custom.yaml",
            "user.yaml",
            "installation.yaml",
        ),
    )
    target = user / "wanxiang-lts-zh-hans.gram"
    # State isolation must not inherit a model that may later be bundled locally.
    if target.exists() or target.is_symlink():
        target.unlink()
    if args.worker not in ("offline", "desktop-defaults", "ai-bridge", "ai-direct"):
        shutil.copyfile(user / "qiwo_grammar.wanxiang.yaml", user / "qiwo_grammar.yaml")
        target.symlink_to(args.gram)
    else:
        assert not target.exists()
    if args.worker == "desktop-defaults":
        shutil.copyfile(user / "qiwo_platform.desktop.yaml", user / "qiwo_platform.yaml")
    # Observer is confined to this sandbox and never installed into Qiwo.app.
    shutil.copy2(FIXTURES / "regression_probe.lua", user / "lua/regression_probe.lua")
    for schema in ("rime_frost", "rime_frost_double_pinyin_flypy"):
        patch = 'patch:\n  "engine/processors/@before 0": lua_processor@*regression_probe\n'
        if schema == "rime_frost" and args.worker.startswith("hidden"):
            patch += ('  "translator/spelling_hints": 0\n'
                      '  "translator/always_show_comments": false\n')
            if args.worker == "hidden-fallback":
                # Defense-in-depth: also hide the dedicated decoder's comments.
                patch += ('  "pinyin_exact_hint/spelling_hints": 0\n'
                          '  "pinyin_exact_hint/always_show_comments": false\n')
        (user / (schema + ".custom.yaml")).write_text(patch)
    if args.worker in ("ai-bridge", "ai-direct"):
        server, calls = prepare_ai_probe(user, args.worker == "ai-direct")
    runtime = Rime(args.lib, user)
    runtime.schema("rime_frost")
    import yaml
    compiled = yaml.safe_load((user / "build/rime_frost.schema.yaml").read_text())
    if args.worker in ("ai-bridge", "ai-direct"):
        try:
            check_ai_probe(runtime, calls, args.worker == "ai-direct")
        finally:
            runtime.close()
            server.shutdown()
            server.server_close()
            (user / "qiwo_ai_bridge.json").unlink()
        (args.output_dir / (args.worker + ".json")).write_text(json.dumps(dict(passed=True)))
        print("PASS native AI manual #1, async #2, flypy isolation")
        return
    assert "ai_fallback" not in str(compiled["engine"]), "Disabled schema loaded AI components"
    comment_switch = next(s for s in compiled["switches"] if s.get("name") == "spelling_correction_comment")
    expected_default = args.worker == "desktop-defaults"
    assert comment_switch["reset"] == int(expected_default), comment_switch
    assert bool(runtime.get_option(runtime.sid, b"spelling_correction_comment")) == expected_default
    if args.worker == "desktop-defaults":
        runtime.close()
        (args.output_dir / (args.worker + ".json")).write_text(json.dumps(dict(passed=True, reset=1)))
        print("Desktop compiled reset=1 and runtime comment option=True PASS", flush=True)
        return
    if args.worker.startswith("hidden"):
        try:
            rows = check_hidden_hints(runtime, True) + check_hidden_hints(runtime, False)
            assert compiled["translator"]["spelling_hints"] == 0
            assert compiled["translator"]["always_show_comments"] is False
            if args.worker == "hidden-hints":
                for name in ("pinyin_exact_hint", "pinyin_correct"):
                    assert compiled[name]["spelling_hints"] == 8
                    assert compiled[name]["always_show_comments"] is True
                    assert compiled[name]["comment_format"] == ["xform/^/［/", "xform/$/］/"]
                for example in correction_examples():
                    snapshot = runtime.query(example["keys"])
                    assert snapshot["top1"] == example["expected"], (example, snapshot)
                print(f"Hidden personal hints: {len(correction_examples())} top-1 recalls PASS", flush=True)
            result = dict(state=args.worker, passed=True, hidden_hints=rows,
                          librime_version=runtime.version)
        finally:
            runtime.close()
        (args.output_dir / (args.worker + ".json")).write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"{args.worker}: 10/10 comment-on/off hidden-hint recalls PASS", flush=True)
        return
    result = dict(
        state=args.worker,
        librime_version=runtime.version,
        hotwords=[],
        mixed=[],
        typos=[],
        preserve=[],
    )
    try:
        runtime.schema("rime_frost")
        assert not runtime.get_option(
            runtime.sid, b"spelling_correction"
        ), "Must start off"
        assert runtime.property("qiwo_correction_available") == (
            "1" if args.worker == "wanxiang" else "0"
        )
        for group, file in [
            ("hotwords", "hotwords.json"),
            ("mixed", "mixed_input.json"),
        ]:
            for example in load(file):
                runtime.schema(example["schema"])
                runtime.option("spelling_correction", False)
                snapshot, observation, actual = query_example(
                    runtime, example, use_preview=group == "mixed"
                )
                clean_comments(observation)
                if (
                    group == "mixed"
                    and not example.get("direct_commit")
                    and example["keys"].endswith("`")
                    and example["keys"].count("`") % 2
                ):
                    literal = observation["segments"][-1]
                    assert (
                        literal["tag"] == "inline_en"
                        and literal["candidates"][0]["text"] == "`"
                    ), observation
                result[group].append(
                    example
                    | dict(
                        top1=actual,
                        direct_commit_observation=observation if example.get("direct_commit") else None,
                        passed=actual == example["expected"],
                    )
                )
        runtime.schema("rime_frost")
        runtime.option("spelling_correction", False)
        baseline = []
        for example in load("long_sentences_100.json"):
            snapshot = runtime.query(example["pinyin"], all_candidates=True)
            baseline.append(example | dict(top1=snapshot["top1"], snapshot=snapshot))
        result["baseline"] = metric(baseline)
        result["baseline_rows"] = baseline
        # Same session, no redeployment: exercise the saved runtime option.
        comparison_keys = sorted(
            set(
                [r["pinyin"] for r in baseline]
                + [r["keys"] for r in correction_examples()]
                + [r["keys"] for r in load("correction_preserve.json")]
                + [
                    r["keys"]
                    for r in load("hotwords.json") + load("mixed_input.json")
                    if r["schema"] == "rime_frost"
                ]
                + ABBREVIATIONS
            )
        )
        if args.worker == "offline":
            off = {
                keys: runtime.query(keys, all_candidates=True)
                for keys in comparison_keys
            }
            assert runtime.property("qiwo_correction_queries") == "0"
            runtime.option("spelling_correction", True)
            on = {
                keys: runtime.query(keys, all_candidates=True)
                for keys in comparison_keys
            }
            differences = [keys for keys in comparison_keys if on[keys] != off[keys]]
            result["no_model"] = dict(
                inputs=len(comparison_keys),
                identical=len(comparison_keys) - len(differences),
                differences=differences,
                decoder_queries=int(runtime.property("qiwo_correction_queries")),
                snapshots_off=off,
                snapshots_on=on,
            )
            assert not differences and result["no_model"]["decoder_queries"] == 0
        else:
            off_typos = {
                row["keys"]: runtime.query(row["keys"]) for row in correction_examples()
            }
            off_preserve = {
                row["keys"]: runtime.query(row["keys"], all_candidates=True)
                for row in load("correction_preserve.json")
            }
            off_abbreviations = {
                keys: runtime.query(keys, all_candidates=True) for keys in ABBREVIATIONS
            }
            assert (
                runtime.property("qiwo_correction_queries") == "0"
            ), "Disabled gate queried decoder"
            visible = check_hidden_hints(runtime, True)
            hidden = check_hidden_hints(runtime, False)
            assert [r["snapshot"]["top1"] for r in visible] == [r["snapshot"]["top1"] for r in hidden]
            result["comment_switch"] = dict(visible=len(visible), hidden=len(hidden), passed=True)
            runtime.option("spelling_correction_comment", True)
            runtime.option("spelling_correction", True)
            for example in correction_examples():
                snapshot = runtime.query(example["keys"])
                observation = runtime.inspect()
                clean_comments(observation)
                corrections = [
                    c
                    for s in observation["segments"]
                    for c in s["candidates"]
                    if c["type"] == "spelling_correction"
                    or c.get("genuine_type") == "spelling_correction"
                ]
                if corrections:
                    assert all(
                        c["preedit"] == example["keys"] for c in corrections
                    ), observation
                    assert all(
                        re.fullmatch(r"［[a-z ']+］", c["comment"]) for c in corrections
                    ), observation
                    assert snapshot["preedit"] == example["keys"], snapshot
                    assert len(corrections) <= 4 and len(
                        {c["text"] for c in corrections}
                    ) == len(corrections)
                else:
                    # Existing full native matches/algebra stay untouched; they
                    # are coverage cases, not credited as new Lua recalls.
                    assert (
                        snapshot == off_typos[example["keys"]]
                        and snapshot["top1"] == example["expected"]
                    ), observation
                result["typos"].append(
                    example
                    | dict(
                        before=off_typos[example["keys"]]["top1"],
                        top1=snapshot["top1"],
                        candidates=snapshot["candidates"],
                        correction_candidates=corrections,
                        raw_preedit=snapshot["preedit"],
                        native_preserved=not bool(corrections),
                        passed=snapshot["top1"] == example["expected"],
                    )
                )
            for example in load("correction_preserve.json"):
                snapshot = runtime.query(example["keys"], all_candidates=True)
                result["preserve"].append(
                    example
                    | dict(
                        top1=snapshot["top1"],
                        passed=snapshot == off_preserve[example["keys"]]
                        and snapshot["top1"] == example["expected"],
                    )
                )
            result["abbreviations"] = {
                keys: runtime.query(keys, all_candidates=True)
                == off_abbreviations[keys]
                for keys in ABBREVIATIONS
            }
            corrected = []
            for example in load("long_sentences_100.json"):
                snapshot = runtime.query(example["pinyin"])
                corrected.append(example | dict(top1=snapshot["top1"]))
            result["correction_on"] = metric(corrected)
            result["correction_rows"] = corrected
            result["long_unchanged"] = all(
                a["top1"] == b["top1"] for a, b in zip(baseline, corrected)
            )
            result["corrected_decoder_queries"] = int(
                runtime.property("qiwo_correction_queries")
            )
            # Existing hotwords/mixed tracks must still work with correction on.
            result["enabled_tracks"] = []
            for example in load("hotwords.json") + load("mixed_input.json"):
                if example["schema"] == "rime_frost":
                    snap, observation, actual = query_example(
                        runtime, example, use_preview="`" in example["keys"]
                    )
                    clean_comments(observation)
                    result["enabled_tracks"].append(
                        example
                        | dict(top1=actual, passed=actual == example["expected"])
                    )
            # Toggle back off without deployment; no corrective queries may run.
            before_queries = runtime.property("qiwo_correction_queries")
            runtime.option("spelling_correction", False)
            result["disabled_again"] = (
                all(
                    runtime.query(row["keys"]) == off_typos[row["keys"]]
                    for row in correction_examples()
                )
                and runtime.property("qiwo_correction_queries") == before_queries
            )
            # Setting the unrelated runtime property cannot enable flypy correction.
            runtime.schema("rime_frost_double_pinyin_flypy")
            double = [
                r
                for r in load("hotwords.json") + load("mixed_input.json")
                if r["schema"].endswith("flypy")
            ]
            runtime.option("spelling_correction", False)
            double_off = [runtime.query(r["keys"], all_candidates=True) for r in double]
            runtime.option("spelling_correction", True)
            double_on = [runtime.query(r["keys"], all_candidates=True) for r in double]
            result["flypy_unchanged"] = double_on == double_off
        result["passed"] = all(
            row["passed"]
            for group in ["hotwords", "mixed", "typos", "preserve"]
            for row in result[group]
        )
        if args.worker == "wanxiang":
            result["passed"] &= (
                result["baseline"]["exact_rate"] >= 0.87
                and result["baseline"]["char_accuracy"] >= 0.987
                and result["correction_on"]["exact_rate"] >= 0.87
                and result["long_unchanged"]
                and result["baseline"]["exact_rate"]
                - result["correction_on"]["exact_rate"]
                <= 0
                and all(result["abbreviations"].values())
                and result["flypy_unchanged"]
                and result["disabled_again"]
                and all(row["passed"] for row in result["enabled_tracks"])
            )
        # Commit tests run only after the no-learning corpus/option comparisons.
        result["native_selection"] = check_native_selection(runtime)
    finally:
        runtime.close()
    (args.output_dir / (args.worker + ".json")).write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not result["passed"]:
        raise RuntimeError(f"{args.worker} assertions failed; see {args.worker}.json")
    print(f"{args.worker}: native assertions PASS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--lib",
        type=Path,
        help="librime dynamic library; auto-detect macOS Qiwo by default",
    )
    parser.add_argument(
        "--gram",
        type=Path,
        help="optional Wanxiang LTS model; omit to test offline skip path",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="fresh artifact directory; default system temporary directory",
    )
    parser.add_argument(
        "--worker", choices=["ai-bridge", "ai-direct", "offline", "desktop-defaults", "wanxiang", "hidden-hints", "hidden-fallback"], help=argparse.SUPPRESS
    )
    args = parser.parse_args()
    args.lib = find_library(args.lib)
    if args.gram:
        args.gram = args.gram.expanduser().resolve()
        if not args.gram.is_file():
            parser.error(f"Model does not exist: {args.gram}")
    if args.output_dir:
        args.output_dir = args.output_dir.expanduser().resolve()
    else:
        args.output_dir = Path(tempfile.mkdtemp(prefix="qiwo-regression-"))
    if args.output_dir == ROOT or ROOT in args.output_dir.parents:
        parser.error("--output-dir must be outside the repository")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    corpus = FIXTURES / "long_sentences_100.json"
    if (
        hashlib.sha256(corpus.read_bytes()).hexdigest() != LONG_SHA256
        or len(load(corpus.name)) != 100
    ):
        parser.error("100-sentence fixture does not match the reviewed corpus SHA-256")
    if args.worker:
        worker(args)
        return 0
    print(f"Artifacts: {args.output_dir}", flush=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    validation = subprocess.run(
        [sys.executable, str(ROOT / "tools/validate.py")],
        env=env,
        capture_output=True,
        text=True,
    )
    (args.output_dir / "validate.log").write_text(
        validation.stdout + validation.stderr, encoding="utf-8"
    )
    if validation.returncode:
        print(validation.stdout + validation.stderr, file=sys.stderr)
        return 1
    print("PASS 1/5 structure validation", flush=True)
    reports = {}
    for state in ["offline", "desktop-defaults"] + (["ai-bridge", "ai-direct", "wanxiang", "hidden-hints", "hidden-fallback"] if args.gram else []):
        log = args.output_dir / (state + ".stdout.log")
        cmd = [
            sys.executable,
            __file__,
            "--lib",
            str(args.lib),
            "--output-dir",
            str(args.output_dir),
            "--worker",
            state,
        ]
        if args.gram:
            cmd += ["--gram", str(args.gram)]
        with log.open("w") as stream:
            process = subprocess.run(
                cmd, env=env, stdout=stream, stderr=subprocess.STDOUT
            )
        logs = (
            log.read_text(encoding="utf-8")
            + "\n"
            + "\n".join(
                p.read_text(encoding="utf-8")
                for p in (args.output_dir / state / "log").glob("*.log")
            )
        )
        bad = [
            line
            for line in logs.splitlines()
            if re.match(r"^[EF]\d{8} ", line)
            or "Encode failure" in line
            or "Traceback" in line
        ]
        if process.returncode or bad:
            print(
                f"FAIL {state}; inspect {log}\n" + "\n".join(bad[:8]), file=sys.stderr
            )
            return 1
        reports[state] = json.loads(
            (args.output_dir / (state + ".json")).read_text(encoding="utf-8")
        )
        print(f"{state}: Encode failure=0, fatal/error=0", flush=True)
    print("PASS 2/5 hotwords (full pinyin + flypy)", flush=True)
    print(
        "PASS 3/5 native three-segment input, Chinese paging/selection, clean comments and flypy isolation",
        flush=True,
    )
    skip = reports["offline"]["no_model"]
    print(
        f"No Wanxiang: {skip['identical']}/{skip['inputs']} full candidate/preedit snapshots identical; correction decoder queries={skip['decoder_queries']}",
        flush=True,
    )
    if args.gram:
        report = reports["wanxiang"]
        for row in report["typos"]:
            print(
                f"  [{row['shape']}] {row['keys']}: {row['before']} -> {row['top1']}"
                + (" (native preserved)" if row["native_preserved"] else ""),
                flush=True,
            )
        print("PASS comment toggle: mobile reset=0, desktop reset=1; hidden-hint workers on/off 10/10 each; <=5 queries/key", flush=True)
        on, base = report["correction_on"], report["baseline"]
        print(
            f"PASS 4/5 correction: {len(report['typos'])}/{len(report['typos'])} typos, correct-input long sentences {on['exact']}/100 ({on['exact_rate']:.2%})",
            flush=True,
        )
        print(
            f"PASS 5/5 long corpus: {base['exact']}/100 ({base['exact_rate']:.2%}), character accuracy {base['char_accuracy']:.6%}",
            flush=True,
        )
    else:
        print(
            "PASS 4/5 no-model skip; model-dependent typo recall SKIP (supply --gram)",
            flush=True,
        )
        print("SKIP 5/5 model accuracy thresholds (supply --gram)", flush=True)
    summary = dict(
        passed=True,
        library=str(args.lib),
        gram=str(args.gram) if args.gram else None,
        corpus_sha256=LONG_SHA256,
        states={
            name: {
                k: v
                for k, v in report.items()
                if k in ["librime_version", "baseline", "correction_on", "passed"]
            }
            for name, report in reports.items()
        },
    )
    (args.output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("All requested checks PASS", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
