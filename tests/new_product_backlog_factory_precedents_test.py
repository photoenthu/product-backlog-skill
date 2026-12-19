"""factory_precedents: the committed file of the operator's past answers.
Pure stdlib. Nothing here starts a run or touches anything outside a
temporary folder."""
import fnmatch
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import core  # noqa: E402
import factory_precedents as precedents  # noqa: E402
import factory_store as store  # noqa: E402
import prioritize  # noqa: E402

NOW = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
EMPTY = {"version": 1, "counter": 0, "precedents": []}


def entry(pid, retired=None, **over):
    return dict({"id": pid, "at": "2026-12-01T10:00:00Z", "item": "BL-001",
                 "question": "Which format?", "answer": "CSV.", "note": None,
                 "retiredAt": retired}, **over)


class _Project(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name).resolve()
        self.dir = self.root / "docs" / "backlog"
        self.path = self.dir / "product-backlog.json"
        core.init(self.path)
        self.file = self.dir / "factory" / "precedents.json"

    def tearDown(self):
        self._dir.cleanup()

    def add(self, question="Which format?", answer="CSV.", note=None, item="BL-001", now=NOW):
        doc = precedents.load(self.path)
        return precedents.add(self.path, doc, item, question, answer, note, now)

    def put(self, content):
        store.ensure_dir(self.path)
        if isinstance(content, bytes):
            self.file.write_bytes(content)
        elif isinstance(content, str):
            self.file.write_text(content, encoding="utf-8")
        else:
            self.file.write_text(json.dumps(content), encoding="utf-8")
        return self.file.read_bytes()


class PathTest(_Project):
    def test_it_lives_in_the_factory_folder_and_is_owned(self):
        self.assertEqual(precedents.path(self.path), self.file)
        self.assertIn(self.file, store.owned_paths(self.path))
        self.assertIn(self.file, prioritize.owned_paths(self.path))

    def test_it_is_not_git_ignored(self):
        for pattern in store.GITIGNORE.split("\n"):
            if pattern:
                with self.subTest(pattern=pattern):
                    self.assertFalse(fnmatch.fnmatch("precedents.json", pattern.rstrip("/")))


class LoadTest(_Project):
    def test_a_missing_file_is_the_empty_shape_and_is_not_created(self):
        self.assertEqual(precedents.load(self.path), EMPTY)
        self.assertFalse(self.file.exists())

    def test_the_empty_shape_loads_as_it_is(self):
        self.put(EMPTY)
        self.assertEqual(precedents.load(self.path), EMPTY)

    def test_a_damaged_file_raises_and_is_left_alone(self):
        damaged = {
            "not json": "{nope",
            "not utf-8": b"\xff\xfe{}",
            "a list": [],
            "no list": {"version": 1, "counter": 0},
            "list not a list": {"version": 1, "counter": 0, "precedents": 3},
            "an entry not a dict": {"version": 1, "counter": 1, "precedents": ["D-001"]},
            "a bad id": {"version": 1, "counter": 1, "precedents": [entry("X-1")]},
            "a short id": {"version": 1, "counter": 1, "precedents": [entry("D-1")]},
            "a repeated id": {"version": 1, "counter": 2,
                              "precedents": [entry("D-001"), entry("D-001")]},
            "a question not text": {"version": 1, "counter": 1,
                                    "precedents": [entry("D-001", question=3)]},
            "a missing answer": {"version": 1, "counter": 1,
                                 "precedents": [{"id": "D-001", "at": "x", "item": "BL-001",
                                                 "question": "q"}]},
            "a note not text": {"version": 1, "counter": 1,
                                "precedents": [entry("D-001", note=7)]},
            "a counter not a number": {"version": 1, "counter": "three", "precedents": []},
            "a negative counter": {"version": 1, "counter": -1, "precedents": []},
            "a later version": {"version": 2, "counter": 0, "precedents": []},
            # Each text held to the rule and the limits a written one obeys.
            "an escape in a question": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", question="Which\x1b[2J format?")]},
            "a separator in an answer": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", answer="CSV\u2028forged")]},
            "a carriage return in a note": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", note="ok\rforged")]},
            "an override in an answer": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", answer="CSV\u202e")]},
            "a code fence in a question": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", question="Use ``` here?")]},
            "an empty question": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", question=" ")]},
            "a question too long": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", question="q" * (core.QUESTION_MAX + 1))]},
            "an answer too long": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", answer="a" * (core.WRITTEN_ANSWER_MAX + 1))]},
            "a note too long": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", note="n" * (core.NOTE_MAX + 1))]},
            "an item that is not an id": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", item="BL-001\nforged")]},
            "an item in another pattern": {"version": 1, "counter": 1, "precedents": [
                entry("D-001", item="bl-1")]},
        }
        for label, content in damaged.items():
            with self.subTest(label):
                before = self.put(content)
                with self.assertRaises(core.BacklogError) as cm:
                    precedents.load(self.path)
                self.assertIn("precedents.json", str(cm.exception))
                with self.assertRaises(core.BacklogError):
                    self.add()
                self.assertEqual(self.file.read_bytes(), before)

    def test_texts_at_their_limits_load(self):
        self.put({"version": 1, "counter": 1, "precedents": [entry(
            "D-001", question="q" * core.QUESTION_MAX, answer="a" * core.WRITTEN_ANSWER_MAX,
            note="n" * core.NOTE_MAX, item="BL-1234")]})
        self.assertEqual(len(precedents.load(self.path)["precedents"]), 1)

    def test_a_file_nested_too_deep_is_damaged_not_a_crash(self):
        # The depth at which the decoder gives up depends on the Python; the
        # decoder's RecursionError is what matters.
        before = self.put("[" * 1000 + "]" * 1000)
        with mock.patch.object(precedents.json, "loads",
                               side_effect=RecursionError("maximum recursion depth exceeded")):
            with self.assertRaises(core.BacklogError) as cm:
                precedents.load(self.path)
        self.assertIn("precedents.json is not valid JSON (it is nested too deeply)",
                      str(cm.exception))
        self.assertEqual(self.file.read_bytes(), before)

    def test_a_directory_in_its_place_raises(self):
        store.ensure_dir(self.path)
        self.file.mkdir()
        with self.assertRaises(core.BacklogError):
            precedents.load(self.path)

    def test_a_hand_edited_counter_below_the_highest_id_is_repaired(self):
        self.put({"version": 1, "counter": 1,
                  "precedents": [entry("D-001"), entry("D-007")]})
        doc = precedents.load(self.path)
        self.assertEqual(doc["counter"], 7)
        self.assertEqual(precedents.next_id(doc), "D-008")
        self.assertEqual(self.add()["id"], "D-008")

    def test_a_missing_counter_note_and_retirement_are_filled(self):
        self.put({"precedents": [{"id": "D-002", "at": "2026-12-01T10:00:00Z",
                                  "item": "BL-004", "question": "q", "answer": "a"}]})
        doc = precedents.load(self.path)
        self.assertEqual(doc, {"version": 1, "counter": 2,
                               "precedents": [entry("D-002", item="BL-004", question="q",
                                                    answer="a")]})


class AddTest(_Project):
    def test_add_then_load_round_trips(self):
        doc = precedents.load(self.path)
        made = precedents.add(self.path, doc, "BL-003", "Which format?", "CSV.",
                              "The finance team asked.", NOW)
        self.assertEqual(made, {"id": "D-001", "at": "2026-12-19T12:00:00Z", "item": "BL-003",
                                "question": "Which format?", "answer": "CSV.",
                                "note": "The finance team asked.", "retiredAt": None})
        self.assertEqual(doc, {"version": 1, "counter": 1, "precedents": [made]})
        self.assertEqual(precedents.load(self.path), doc)
        self.assertEqual(json.loads(self.file.read_text()), doc)
        self.assertTrue((self.dir / "factory" / ".gitignore").exists())

    def test_next_id_does_not_write(self):
        self.assertEqual(precedents.next_id(precedents.load(self.path)), "D-001")
        self.assertFalse(self.file.exists())
        self.add()
        self.add()
        doc = precedents.load(self.path)
        before = self.file.read_bytes()
        self.assertEqual(precedents.next_id(doc), "D-003")
        self.assertEqual(doc["counter"], 2)
        self.assertEqual(self.file.read_bytes(), before)

    def test_ids_go_past_999(self):
        self.put({"version": 1, "counter": 999, "precedents": []})
        self.assertEqual(self.add()["id"], "D-1000")
        self.assertEqual(precedents.load(self.path)["counter"], 1000)

    def test_text_is_made_one_line(self):
        made = self.add(question="Which\n   format,\tthen?", answer=" CSV,\n\nplease. ",
                        note="  \n ")
        self.assertEqual(made["question"], "Which format, then?")
        self.assertEqual(made["answer"], "CSV, please.")
        self.assertIsNone(made["note"])

    def test_text_is_held_to_its_limit_and_never_cut(self):
        at_limit = self.add(question="q" * core.QUESTION_MAX,
                            answer="a" * core.WRITTEN_ANSWER_MAX, note="n" * core.NOTE_MAX)
        self.assertEqual(len(at_limit["answer"]), core.WRITTEN_ANSWER_MAX)
        before = self.file.read_bytes()
        refused = {
            "question": dict(question="q" * (core.QUESTION_MAX + 1)),
            "answer": dict(answer="a" * (core.WRITTEN_ANSWER_MAX + 1)),
            "note": dict(note="n" * (core.NOTE_MAX + 1)),
        }
        for field, kw in refused.items():
            with self.subTest(field):
                with self.assertRaises(core.BacklogError) as cm:
                    self.add(**kw)
                self.assertIn(field, str(cm.exception))
                self.assertEqual(self.file.read_bytes(), before)

    def test_empty_text_a_code_fence_and_a_bad_item_are_refused(self):
        refused = {
            "question": dict(question=" \n "),
            "answer": dict(answer=""),
            "a fenced answer": dict(answer="use ``` blocks"),
            "a fenced note": dict(note="```"),
            "an item that is no id": dict(item="nope"),
            "an item that is not text": dict(item=None),
        }
        for label, kw in refused.items():
            with self.subTest(label):
                with self.assertRaises(core.BacklogError):
                    self.add(**kw)
                self.assertFalse(self.file.exists())

    def test_a_control_character_is_refused_naming_the_field(self):
        for field, kw in (("answer", dict(answer="red\x1b[31m")),
                          ("question", dict(question="nul\x00?")),
                          ("note", dict(note="bell\x07"))):
            with self.subTest(field):
                with self.assertRaises(core.BacklogError) as cm:
                    self.add(**kw)
                self.assertIn(f"{field}: must be a single line", str(cm.exception))
                self.assertFalse(self.file.exists())
        made = self.add(answer="CSV\u2028please")     # a separator is collapsed first
        self.assertEqual(made["answer"], "CSV please")

    def test_a_failed_write_leaves_the_document_alone(self):
        doc = precedents.load(self.path)
        with mock.patch.object(precedents.store, "write_json", side_effect=OSError("disk full")):
            with self.assertRaises(core.BacklogError) as cm:
                precedents.add(self.path, doc, "BL-001", "q", "a", None, NOW)
        self.assertIn("precedents.json", str(cm.exception))
        self.assertEqual(doc, EMPTY)


class ReserveTest(_Project):
    def test_reserve_raises_the_counter_in_the_file_before_anything_is_added(self):
        doc = precedents.load(self.path)
        self.assertEqual(precedents.reserve(self.path, doc), "D-001")
        self.assertEqual(doc, {"version": 1, "counter": 1, "precedents": []})
        self.assertEqual(precedents.load(self.path), doc)
        self.assertEqual(precedents.next_id(precedents.load(self.path)), "D-002")

    def test_add_under_a_reserved_id_does_not_move_the_counter_again(self):
        doc = precedents.load(self.path)
        first = precedents.reserve(self.path, doc)
        second = precedents.reserve(self.path, doc)
        made = precedents.add(self.path, doc, "BL-001", "Which format?", "CSV.", None, NOW,
                              pid=first)
        self.assertEqual((made["id"], doc["counter"]), ("D-001", 2))
        self.assertEqual(precedents.load(self.path)["counter"], 2)
        later = self.add()
        self.assertEqual(later["id"], "D-003")          # D-002 is reserved: never handed out
        self.assertEqual(second, "D-002")

    def test_the_counter_never_goes_backwards(self):
        self.put({"version": 1, "counter": 7, "precedents": [entry("D-002")]})
        doc = precedents.load(self.path)
        precedents.add(self.path, doc, "BL-001", "q", "a", None, NOW, pid="D-003")
        self.assertEqual(precedents.load(self.path)["counter"], 7)
        self.assertEqual(precedents.reserve(self.path, doc), "D-008")

    def test_a_reserved_id_already_in_the_file_or_not_an_id_is_refused(self):
        self.put({"version": 1, "counter": 1, "precedents": [entry("D-001")]})
        before = self.file.read_bytes()
        for pid in ("D-001", "nope", 7):
            with self.subTest(pid=pid):
                with self.assertRaises(core.BacklogError):
                    precedents.add(self.path, precedents.load(self.path), "BL-001", "q", "a",
                                   None, NOW, pid=pid)
                self.assertEqual(self.file.read_bytes(), before)

    def test_a_reserve_that_cannot_be_written_changes_nothing(self):
        doc = precedents.load(self.path)
        with mock.patch.object(precedents.store, "write_json", side_effect=OSError("disk full")):
            with self.assertRaises(core.BacklogError) as cm:
                precedents.reserve(self.path, doc)
        self.assertIn("precedents.json", str(cm.exception))
        self.assertEqual(doc, EMPTY)
        self.assertFalse(self.file.exists())


class RetireTest(_Project):
    def test_retire_records_when_and_returns_the_precedent(self):
        self.add()
        later = NOW + timedelta(days=2)
        retired = precedents.retire(self.path, "D-001", later)
        self.assertEqual(retired["id"], "D-001")
        self.assertEqual(retired["retiredAt"], "2026-12-21T12:00:00Z")
        self.assertEqual(precedents.load(self.path)["precedents"], [retired])

    def test_retiring_twice_or_an_unknown_id_is_refused(self):
        self.add()
        precedents.retire(self.path, "D-001", NOW)
        before = self.file.read_bytes()
        for pid in ("D-001", "D-002", "nope"):
            with self.subTest(pid):
                with self.assertRaises(core.BacklogError) as cm:
                    precedents.retire(self.path, pid, NOW)
                self.assertIn(pid, str(cm.exception))
                self.assertEqual(self.file.read_bytes(), before)

    def test_ids_are_never_reused(self):
        self.add()
        self.add()
        precedents.retire(self.path, "D-002", NOW)
        self.assertEqual(self.add()["id"], "D-003")
        # A precedent deleted by hand does not give its id back either.
        doc = precedents.load(self.path)
        doc["precedents"] = [p for p in doc["precedents"] if p["id"] != "D-003"]
        self.put(doc)
        self.assertEqual(self.add()["id"], "D-004")


class InForceTest(_Project):
    def test_in_force_is_newest_first_and_leaves_out_the_retired(self):
        for n in range(3):
            self.add(question=f"Question {n + 1}?", now=NOW + timedelta(minutes=n))
        precedents.retire(self.path, "D-002", NOW)
        doc = precedents.load(self.path)
        self.assertEqual([p["id"] for p in precedents.in_force(doc)], ["D-003", "D-001"])
        self.assertEqual(precedents.get(doc, "D-002")["question"], "Question 2?")
        self.assertIsNotNone(precedents.get(doc, "D-002")["retiredAt"])
        self.assertIsNone(precedents.get(doc, "D-009"))

    def test_newest_is_by_id_whatever_the_order_in_the_file(self):
        self.put({"version": 1, "counter": 12,
                  "precedents": [entry("D-012"), entry("D-003"), entry("D-010")]})
        doc = precedents.load(self.path)
        self.assertEqual([p["id"] for p in precedents.in_force(doc)],
                         ["D-012", "D-010", "D-003"])

    def test_an_empty_file_has_none_in_force(self):
        self.assertEqual(precedents.in_force(precedents.load(self.path)), [])


if __name__ == "__main__":
    unittest.main()
