"""The data-request guard checks NotebookEdit, and the write tools respect data/00_raw/ (issue #647).

NotebookEdit takes its path in tool_input.notebook_path (an absolute path, required). The source is the NotebookEdit
input schema of the Claude Code client. The hooks reference names NotebookEdit as a tool, but it gives no field table.
These tests pin:

* hooks.json routes NotebookEdit to the guard through the write matcher, and the entry keeps "onFailure": "block";
* the guard reads notebook_path as it reads file_path for Write and Edit, with the same path checks
  (control characters, blanks at either end, NFC, a leading ~, a missing or empty path);
* Write, Edit and NotebookEdit under data/00_raw/ are denied. An Edit shows lines of the file in its result, and a
  write can replace a researcher-supplied file. The *.dvc and .gitignore exception is for Read only;
* the same tools outside data/ still pass, and a NotebookEdit of a SQL Review record is denied as a fragment.

No model call is made. All values are synthetic.
"""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from test_data_request_supplied_cohort import REPO, decide

HOOK_TIMEOUT = 10
WRITE_MATCHER = "Write|Edit|NotebookEdit"
CLAUDE_COPIES = ("hooks/data-request/hooks.json", "plugins/data-request/hooks/hooks.json")
GUARD_CMD = '"${CLAUDE_PLUGIN_ROOT}/hooks/data-request-guard.sh"'


class Wiring(unittest.TestCase):
    def test_notebook_edit_reaches_the_guard_with_on_failure_block(self):
        for rel in CLAUDE_COPIES:
            with self.subTest(rel):
                groups = json.loads((REPO / rel).read_text())["hooks"]["PreToolUse"]
                by_matcher = {g["matcher"]: g["hooks"] for g in groups}
                self.assertIn(WRITE_MATCHER, by_matcher)
                hooks = by_matcher[WRITE_MATCHER]
                self.assertEqual([h["command"] for h in hooks], [GUARD_CMD])
                self.assertEqual(hooks[0].get("onFailure"), "block")
                self.assertEqual(hooks[0].get("timeout"), HOOK_TIMEOUT)


def notebook_event(root, path, **extra):
    tool_input = {"notebook_path": str(path), "new_source": "print(1)"}
    tool_input.update(extra)
    return {"tool_name": "NotebookEdit", "cwd": str(root), "tool_input": tool_input}


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class RawWrites(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.raw = self.root / "data" / "00_raw"
        self.raw.mkdir(parents=True)
        (self.root / "src").mkdir()
        (self.raw / "sample_cohort.csv").write_text("study_id\nZZTEST-001\n")
        (self.raw / "sample_cohort.ipynb").write_text('{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}')

    def write_event(self, tool, path):
        if tool == "NotebookEdit":
            return notebook_event(self.root, path)
        tool_input = {"file_path": str(path)}
        tool_input.update({"content": "x"} if tool == "Write" else {"old_string": "study_id", "new_string": "x"})
        return {"tool_name": tool, "cwd": str(self.root), "tool_input": tool_input}

    def assertRawDenied(self, event):
        decision, reason = decide(event)
        self.assertEqual(decision, "deny", event)
        self.assertIn("data/00_raw", reason)
        self.assertNotIn("ZZTEST-001", reason)

    def test_a_notebook_edit_under_data_00_raw_is_denied(self):
        for name in ("sample_cohort.ipynb", "next_instalment.ipynb"):
            with self.subTest(name):
                self.assertRawDenied(notebook_event(self.root, self.raw / name))

    def test_a_notebook_edit_by_relative_path_or_detour_is_denied(self):
        for path in ("data/00_raw/sample_cohort.ipynb", "src/../data/00_raw/sample_cohort.ipynb",
                     str(self.root / "data" / "00_RAW" / "sample_cohort.ipynb")):
            with self.subTest(path):
                self.assertRawDenied(notebook_event(self.root, path))

    def test_a_notebook_edit_through_a_link_into_data_00_raw_is_denied(self):
        (self.root / "src" / "linked").symlink_to(self.raw, target_is_directory=True)
        self.assertRawDenied(notebook_event(self.root, self.root / "src" / "linked" / "sample_cohort.ipynb"))

    def test_write_and_edit_under_data_00_raw_are_denied(self):
        for tool in ("Write", "Edit"):
            for name in ("sample_cohort.csv", "next_instalment.csv", ".gitignore", "sample_cohort.csv.dvc"):
                with self.subTest(tool=tool, name=name):
                    self.assertRawDenied(self.write_event(tool, self.raw / name))

    def test_the_write_tools_outside_data_still_pass(self):
        for tool in ("Write", "Edit", "NotebookEdit"):
            for name in ("analysis.ipynb", "analysis.py"):
                with self.subTest(tool=tool, name=name):
                    self.assertEqual(decide(self.write_event(tool, self.root / "src" / name))[0], "allow")

    def test_the_deny_names_a_write_not_a_read(self):
        _, reason = decide(notebook_event(self.root, self.raw / "sample_cohort.ipynb"))
        self.assertIn("Writing or editing data/00_raw/ is denied", reason)


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class NotebookPathChecks(unittest.TestCase):
    """The checks on file_path for Write and Edit apply to notebook_path."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        (self.root / "src").mkdir()

    def denied(self, tool_input):
        decision, _ = decide({"tool_name": "NotebookEdit", "cwd": str(self.root), "tool_input": tool_input})
        return decision == "deny"

    def test_a_missing_empty_or_non_string_notebook_path_is_denied(self):
        for tool_input in ({"new_source": "x"}, {"notebook_path": "", "new_source": "x"},
                           {"notebook_path": 7, "new_source": "x"}, {"notebook_path": None, "new_source": "x"},
                           {"file_path": str(self.root / "src" / "a.ipynb"), "new_source": "x"}):
            with self.subTest(tool_input=tool_input):
                self.assertTrue(self.denied(tool_input))

    def test_a_control_character_in_the_notebook_path_is_denied(self):
        for ch in ("\n", "\t", "\x7f"):
            with self.subTest(ch=repr(ch)):
                self.assertTrue(self.denied({"notebook_path": str(self.root / "src" / f"a{ch}.ipynb"),
                                             "new_source": "x"}))

    def test_a_blank_at_either_end_of_the_notebook_path_is_denied(self):
        path = str(self.root / "src" / "a.ipynb")
        for value in (" " + path, path + " ", path + " ", "﻿" + path):
            with self.subTest(value=repr(value[:2] + value[-2:])):
                self.assertTrue(self.denied({"notebook_path": value, "new_source": "x"}))

    @unittest.skipUnless(shutil.which("python3"), "the NFC check uses python3")
    def test_a_notebook_path_that_nfc_changes_is_denied(self):
        self.assertTrue(self.denied({"notebook_path": str(self.root / "src" / "café.ipynb"), "new_source": "x"}))

    def test_a_notebook_path_that_starts_with_a_tilde_is_denied(self):
        self.assertTrue(self.denied({"notebook_path": "~/data/00_raw/sample_cohort.ipynb", "new_source": "x"}))

    def test_a_clean_notebook_path_passes(self):
        self.assertFalse(self.denied({"notebook_path": str(self.root / "src" / "a.ipynb"), "new_source": "x"}))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class NotebookStoreRecords(unittest.TestCase):
    """A NotebookEdit is a fragment, like an Edit, so it cannot write a validated SQL Review record."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        (self.root / ".sqlreview" / "reviews" / "q").mkdir(parents=True)

    def test_a_notebook_edit_of_a_review_or_scope_record_is_denied(self):
        for name in ("review.json", "scope.json"):
            with self.subTest(name):
                path = self.root / ".sqlreview" / "reviews" / "q" / name
                decision, reason = decide(notebook_event(self.root, path))
                self.assertEqual(decision, "deny")
                self.assertIn("Write the complete file", reason)

    def test_a_notebook_edit_of_the_ledger_is_denied(self):
        self.assertEqual(decide(notebook_event(self.root, self.root / ".sqlreview" / "ledger.json"))[0], "deny")


if __name__ == "__main__":
    unittest.main()
