"""Small stable librime C function-table binding; no external header required.

ABI field names follow librime 1.16.1 rime_api.h (RIME Developers, BSD license).
The prefix through candidate_list_end is version/size checked before use.
"""

import ctypes as C
import hashlib
import json
from pathlib import Path
from simulate_keys import RimeTraits, RimeContext, RimeCommit, RimeCandidate, SessionId

API_NAMES = """setup set_notification_handler initialize finalize start_maintenance is_maintenance_mode join_maintenance_thread deployer_initialize prebuild deploy deploy_schema deploy_config_file sync_user_data create_session find_session destroy_session cleanup_stale_sessions cleanup_all_sessions process_key commit_composition clear_composition get_commit free_commit get_context free_context get_status free_status set_option get_option set_property get_property get_schema_list free_schema_list get_current_schema select_schema schema_open config_open config_close config_get_bool config_get_int config_get_double config_get_string config_get_cstring config_update_signature config_begin_map config_next config_end simulate_key_sequence register_module find_module run_task get_shared_data_dir get_user_data_dir get_sync_dir get_user_id get_user_data_sync_dir config_init config_load_string config_set_bool config_set_int config_set_double config_set_string config_get_item config_set_item config_clear config_create_list config_create_map config_list_size config_begin_list get_input get_caret_pos select_candidate get_version set_caret_pos select_candidate_on_current_page candidate_list_begin candidate_list_next candidate_list_end""".split()


class Api(C.Structure):
    _fields_ = [("data_size", C.c_int)] + [(name, C.c_void_p) for name in API_NAMES]


class CandidateIterator(C.Structure):
    _fields_ = [("ptr", C.c_void_p), ("index", C.c_int), ("candidate", RimeCandidate)]


def find_library(requested=None):
    if requested:
        path = Path(requested).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"librime not found: {path}")
        return path
    candidates = [
        Path("/Library/Input Methods/Qiwo.app/Contents/Frameworks/librime.1.dylib")
    ]
    for root in [Path("/Library/Input Methods"), Path.home() / "Library/Input Methods"]:
        candidates.extend(sorted(root.glob("*.app/Contents/Frameworks/librime*.dylib")))
    for path in candidates:
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(
        "Cannot find macOS librime; pass --lib /path/to/librime.1.dylib"
    )


class Rime:
    def __init__(self, lib, user, shared=None):
        self.library = C.CDLL(str(lib), mode=C.RTLD_GLOBAL)
        self.plugins = []
        for plugin in ["lua", "octagram"]:
            options = [
                lib.parent / "rime-plugins" / f"librime-{plugin}.dylib",
                lib.parent / f"librime-{plugin}.dylib",
                lib.parent / "rime-plugins" / f"librime-{plugin}.so",
            ]
            found = next((p for p in options if p.is_file()), None)
            if found:
                self.plugins.append(C.CDLL(str(found), mode=C.RTLD_GLOBAL))
        self.library.rime_get_api.restype = C.POINTER(Api)
        self.api = self.library.rime_get_api().contents
        required = (
            Api.candidate_list_end.offset + C.sizeof(C.c_void_p) - C.sizeof(C.c_int)
        )
        if self.api.data_size < required:
            raise RuntimeError(
                f"librime function table too old: {self.api.data_size} < {required}"
            )
        self.setup = self.bind("setup", None, C.POINTER(RimeTraits))
        self.initialize = self.bind("initialize", None, C.POINTER(RimeTraits))
        self.finalize = self.bind("finalize", None)
        self.start = self.bind("start_maintenance", C.c_int, C.c_int)
        self.join = self.bind("join_maintenance_thread", None)
        self.create = self.bind("create_session", SessionId)
        self.destroy = self.bind("destroy_session", C.c_int, SessionId)
        self.select = self.bind("select_schema", C.c_int, SessionId, C.c_char_p)
        self.clear = self.bind("clear_composition", None, SessionId)
        self.simulate = self.bind(
            "simulate_key_sequence", C.c_int, SessionId, C.c_char_p
        )
        self.set_option = self.bind("set_option", None, SessionId, C.c_char_p, C.c_int)
        self.get_option = self.bind("get_option", C.c_int, SessionId, C.c_char_p)
        self.get_context = self.bind(
            "get_context", C.c_int, SessionId, C.POINTER(RimeContext)
        )
        self.free_context = self.bind("free_context", C.c_int, C.POINTER(RimeContext))
        self.get_commit = self.bind(
            "get_commit", C.c_int, SessionId, C.POINTER(RimeCommit)
        )
        self.free_commit = self.bind("free_commit", C.c_int, C.POINTER(RimeCommit))
        self.get_property = self.bind(
            "get_property", C.c_int, SessionId, C.c_char_p, C.c_void_p, C.c_size_t
        )
        self.begin = self.bind(
            "candidate_list_begin", C.c_int, SessionId, C.POINTER(CandidateIterator)
        )
        self.next = self.bind(
            "candidate_list_next", C.c_int, C.POINTER(CandidateIterator)
        )
        self.end = self.bind("candidate_list_end", None, C.POINTER(CandidateIterator))
        self.version = self.bind("get_version", C.c_char_p)().decode()
        self.user = user
        (user / "log").mkdir(exist_ok=True)
        self.traits = RimeTraits()
        self.traits.data_size = C.sizeof(RimeTraits) - C.sizeof(C.c_int)
        self.traits.shared_data_dir = str(shared or user).encode()
        self.traits.user_data_dir = str(user).encode()
        self.traits.log_dir = str(user / "log").encode()
        self.traits.app_name = b"rime.qiwo-regression"
        self.traits.min_log_level = 0
        self.modules = (C.c_char_p * 4)(b"default", b"lua", b"octagram", None)
        self.traits.modules = self.modules
        self.setup(C.byref(self.traits))
        find_module = self.bind("find_module", C.c_void_p, C.c_char_p)
        for module in (b"lua", b"octagram"):
            if not find_module(module):
                raise RuntimeError(
                    f"Required librime module is unavailable: {module.decode()}"
                )
        self.initialize(None)
        if self.start(1):
            self.join()
        self.sid = self.create()
        if not self.sid:
            raise RuntimeError("Could not create Rime session")

    def bind(self, name, result, *args):
        return C.CFUNCTYPE(result, *args)(getattr(self.api, name))

    def schema(self, name):
        self.clear(self.sid)
        if not self.select(self.sid, name.encode()):
            raise RuntimeError(f"Cannot select schema: {name}")

    def option(self, name, value):
        self.clear(self.sid)
        self.set_option(self.sid, name.encode(), value)
        assert bool(self.get_option(self.sid, name.encode())) == bool(value)

    def property(self, name):
        buf = C.create_string_buffer(65536)
        self.get_property(self.sid, name.encode(), buf, len(buf))
        return buf.value.decode()

    def inspect(self):
        if not self.simulate(self.sid, b"{F12}"):
            raise RuntimeError("Regression observer unavailable")
        return json.loads(self.property("qiwo_regression_probe"))

    def caret(self, position):
        self.bind("set_caret_pos", None, SessionId, C.c_size_t)(self.sid, position)

    def choose(self, index):
        return bool(
            self.bind("select_candidate", C.c_int, SessionId, C.c_size_t)(
                self.sid, index
            )
        )

    def snapshot(self, all_candidates=False):
        ctx = RimeContext()
        ctx.data_size = C.sizeof(ctx) - C.sizeof(C.c_int)
        if not self.get_context(self.sid, C.byref(ctx)):
            raise RuntimeError("No context")
        snapshot = {
            "preedit": (ctx.composition.preedit or b"").decode(),
            "preview": (ctx.commit_text_preview or b"").decode(),
            "candidates": [
                (
                    ctx.menu.candidates[i].text.decode(),
                    (ctx.menu.candidates[i].comment or b"").decode(),
                )
                for i in range(ctx.menu.num_candidates)
            ],
        }
        self.free_context(C.byref(ctx))
        if all_candidates:
            iterator = CandidateIterator()
            digest = hashlib.sha256()
            count = 0
            if self.begin(self.sid, C.byref(iterator)):
                try:
                    while self.next(C.byref(iterator)):
                        row = (
                            iterator.candidate.text.decode(),
                            (iterator.candidate.comment or b"").decode(),
                        )
                        data = json.dumps(row, ensure_ascii=False).encode()
                        digest.update(len(data).to_bytes(8, "big"))
                        digest.update(data)
                        count += 1
                finally:
                    self.end(C.byref(iterator))
            # Hash the entire ordered stream without retaining tens of thousands
            # of abbreviation/completion candidates in each JSON snapshot.
            snapshot["all_candidate_count"] = count
            snapshot["all_candidate_sha256"] = digest.hexdigest()
        snapshot["top1"] = (
            snapshot["candidates"][0][0] if snapshot["candidates"] else ""
        )
        return snapshot

    def query(self, keys, all_candidates=False):
        self.clear(self.sid)
        if not self.simulate(self.sid, keys.encode()):
            raise RuntimeError(f"Key sequence rejected: {keys}")
        return self.snapshot(all_candidates)

    def close(self):
        self.destroy(self.sid)
        self.finalize()
