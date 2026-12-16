"""Offline regressions for the optional Claude Code reminder."""

from pathlib import Path
import sys
import tempfile
import unittest
from uuid import UUID


TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
from claude_state_hook import handle, settings


SESSION = str(UUID(int=1))
SECRET = "test-secret-alias://user/private"


class ReminderTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def test_reminder_scopes_deduplicates_and_rechecks_edits(self):
        task = self.root / "task with spaces"
        instructions = task / "instructions"
        instructions.mkdir(parents=True)
        first = instructions / "01.md"
        first.write_text("initial", encoding="utf-8")
        journal = self.root / "hooks"
        config = settings(task, journal)
        self.assertEqual(config["hooks"]["PostToolUse"][0]["hooks"][0]["args"][-2:], [
            str(task), str(journal)
        ])

        def hook(event, **data):
            payload = {"hook_event_name": event, "session_id": SESSION, **data}
            return handle(task, journal, payload)

        hook("UserPromptSubmit", prompt=f"Task workspace: {self.root}\n")
        self.assertIsNone(hook("PostToolUse"))
        self.assertFalse(journal.exists())
        hook("UserPromptSubmit", prompt=f"Task workspace: {task}\n")
        (self.root / "STOP.md").touch()
        self.assertIsNone(hook("PostToolUse"))
        first.write_text(SECRET, encoding="utf-8")
        notice = hook("PostToolUseFailure")
        self.assertIn("Task state changed", str(notice))
        self.assertNotIn(SECRET, str(notice))
        self.assertIsNone(hook("PostToolUse"))
        stop = task / "STOP.md"
        stop.write_text(SECRET, encoding="utf-8")
        self.assertIn("STOP.md is present", str(hook("PostToolUse")))
        stop.unlink()
        self.assertIsNotNone(hook("PostToolUse"))


if __name__ == "__main__":
    unittest.main()
