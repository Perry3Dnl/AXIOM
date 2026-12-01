import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol import ProtocolError, Session, validate_snapshot

TOKEN = "0123456789abcdef0123456789abcdef"
EXAMPLE = Path(__file__).resolve().parents[1] / "examples/counter.json"

def frame(obj):
    return json.dumps(obj, ensure_ascii=True).encode()

class ContractTests(unittest.TestCase):
    def setUp(self):
        self.screen = json.loads(EXAMPLE.read_text())
        self.session = Session(TOKEN, granted=True)

    def event(self, **changes):
        e = dict(version=1, session=TOKEN, revision=1, seq=1,
                 target="increment", kind="activate")
        e.update(changes)
        return frame(e)

    def test_complete_counter_cycle_and_unicode_input(self):
        self.session.present(frame(self.screen))
        self.assertEqual(self.session.event(self.event())["kind"], "activate")
        self.screen["revision"] = 2
        self.screen["root"]["children"][0]["text"] = "1"
        self.session.present(frame(self.screen))
        change = self.session.event(self.event(revision=2, seq=2, target="name",
                                             kind="change", value="hé測試🙂"))
        self.assertEqual(change["value"], "hé測試🙂")

    def test_absent_authority_and_close(self):
        denied = Session(TOKEN)
        with self.assertRaises(PermissionError):
            denied.present(frame(self.screen))
        self.session.present(frame(self.screen))
        self.session.close()
        for operation, payload in ((self.session.present, frame(self.screen)),
                                   (self.session.event, self.event())):
            with self.assertRaises(PermissionError):
                operation(payload)

    def test_stale_duplicate_skipped_and_wrong_session_events(self):
        self.session.present(frame(self.screen))
        for changes in (dict(revision=2), dict(seq=2),
                        dict(session="f"*32), dict(target="absent"),
                        dict(target="count"), dict(kind="command")):
            with self.subTest(changes=changes), self.assertRaises(ProtocolError):
                self.session.event(self.event(**changes))
        self.assertEqual(self.session.event(self.event())["seq"], 1)
        with self.assertRaises(ProtocolError):
            self.session.event(self.event(seq=2))
        self.screen["revision"] = 2
        self.session.present(frame(self.screen))
        with self.assertRaises(ProtocolError):
            self.session.event(self.event())
        self.assertEqual(self.session.event(self.event(revision=2, seq=2))["seq"], 2)

    def test_disabled_controls_and_target_type(self):
        self.screen["root"]["children"][1]["enabled"] = False
        self.session.present(frame(self.screen))
        with self.assertRaises(ProtocolError):
            self.session.event(self.event())
        with self.assertRaises(ProtocolError):
            self.session.event(self.event(target="name"))
        self.assertEqual(self.session.event(self.event(target="name", kind="change",
                                                       value="typed"))["seq"], 1)

    def test_rejected_present_preserves_previous_screen(self):
        self.session.present(frame(self.screen))
        bad = copy.deepcopy(self.screen)
        bad["revision"] = 2
        bad["root"]["children"][1]["id"] = "count"
        with self.assertRaises(ProtocolError):
            self.session.present(frame(bad))
        self.assertEqual(self.session.revision, 1)
        self.assertEqual(self.session.event(self.event())["target"], "increment")

    def test_present_and_returned_objects_cannot_mutate_session_targets(self):
        result = self.session.present(frame(self.screen))
        result["root"]["children"][1]["enabled"] = False
        self.screen["root"]["children"][1]["enabled"] = False
        self.assertEqual(self.session.event(self.event())["target"], "increment")

    def test_malformed_frames_unknown_fields_types_and_versions(self):
        for payload in (b"\xff", b"[]", b'{"a":1,"a":2}', b'{"a":NaN}',
                        b'{"a":Infinity}', b"x"*65537):
            with self.subTest(payload=payload[:20]), self.assertRaises(ProtocolError):
                validate_snapshot(payload)
        for key, value in (("version", True), ("version", 2), ("revision", True),
                           ("revision", 0), ("revision", 9007199254740992),
                           ("session", "wrong"), ("title", "\ud800")):
            bad = copy.deepcopy(self.screen)
            bad[key] = value
            with self.subTest(key=key, value=repr(value)), self.assertRaises(ProtocolError):
                validate_snapshot(frame(bad))
        bad = copy.deepcopy(self.screen)
        bad["command"] = "do something"
        with self.assertRaises(ProtocolError):
            validate_snapshot(frame(bad))

    def test_node_bounds_and_unknown_widgets(self):
        for kind in ("webview", "native", [], None):
            bad = copy.deepcopy(self.screen)
            bad["root"]["kind"] = kind
            with self.subTest(kind=kind), self.assertRaises(ProtocolError):
                validate_snapshot(frame(bad))
        bad = copy.deepcopy(self.screen)
        bad["root"]["children"][0]["text"] = "x"*16385
        with self.assertRaises(ProtocolError):
            validate_snapshot(frame(bad))
        for depth in (16, 17):
            root = dict(kind="text", id="leaf", text="deep")
            for n in range(depth-1):
                root = dict(kind="scroll", id="s"+str(n), children=[root])
            bad = copy.deepcopy(self.screen)
            bad["root"] = root
            if depth == 16:
                validate_snapshot(frame(bad))
            else:
                with self.assertRaises(ProtocolError):
                    validate_snapshot(frame(bad))

    def test_total_node_and_child_limits(self):
        for total in (256, 257):
            root = dict(kind="column", id="root", children=[])
            # root + four groups + leaves, with no group exceeding 64 children.
            count = 0
            remaining = total-5
            for group in range(4):
                size = min(64, remaining)
                children = [dict(kind="text", id="n"+str(i), text="") for i in range(count, count+size)]
                count += size
                remaining -= size
                root["children"].append(dict(kind="row", id="g"+str(group), children=children))
            bad = copy.deepcopy(self.screen)
            bad["root"] = root
            if total == 256:
                validate_snapshot(frame(bad))
            else:
                with self.assertRaises(ProtocolError):
                    validate_snapshot(frame(bad))
        bad = copy.deepcopy(self.screen)
        bad["root"]["children"] = [dict(kind="text", id="n"+str(i), text="") for i in range(65)]
        with self.assertRaises(ProtocolError):
            validate_snapshot(frame(bad))

if __name__ == "__main__":
    unittest.main()
