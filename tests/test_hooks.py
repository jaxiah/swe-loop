"""Offline tests for the unified project-local lifecycle hook (Claude, Codex, Copilot)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
sys.path.insert(0, str(TEMPLATES))
import hook  # noqa: E402
import loop  # noqa: E402


class UnifiedHookTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.checkout = Path(self._tmp.name).resolve() / "repo's path with spaces"
        self.shared = self.checkout / ".swe-loop"
        self.task = self.shared / "task-01-demo"
        (self.task / "instructions" / "sub").mkdir(parents=True)
        (self.task / "progress").mkdir(parents=True)
        (self.shared / "loop.md").write_text("shared protocol\n", encoding="utf-8")
        (self.shared / "loop.py").write_text("# loop\n", encoding="utf-8")
        (self.shared / "hook.py").write_text("# hook\n", encoding="utf-8")
        (self.task / "instructions" / "01-goal.md").write_text("initial goal\n", encoding="utf-8")
        self.journal = Path(self._tmp.name).resolve() / "journal"

        self._saved_env = {
            k: os.environ.get(k)
            for k in (
                "SWE_LOOP_TASK_DIR",
                "SWE_LOOP_SHARED_DIR",
                "SWE_LOOP_SESSION_STARTED",
                "SWE_LOOP_JOURNAL_DIR",
                "SWE_LOOP_ITER_SOFT_LIMIT_S",
                "SWE_LOOP_ALLOW_GIT_PUSH",
            )
        }
        self.addCleanup(self._restore_env)

    def _restore_env(self) -> None:
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _activate_env(self, started: int | None = None) -> None:
        os.environ["SWE_LOOP_TASK_DIR"] = str(self.task)
        os.environ["SWE_LOOP_SHARED_DIR"] = str(self.shared)
        os.environ["SWE_LOOP_SESSION_STARTED"] = str(started if started is not None else int(time.time()))
        os.environ["SWE_LOOP_JOURNAL_DIR"] = str(self.journal)
        os.environ.pop("SWE_LOOP_ITER_SOFT_LIMIT_S", None)
        os.environ.pop("SWE_LOOP_ALLOW_GIT_PUSH", None)

    def test_silent_outside_swe_loop(self) -> None:
        for k in ("SWE_LOOP_TASK_DIR", "SWE_LOOP_SHARED_DIR", "SWE_LOOP_JOURNAL_DIR"):
            os.environ.pop(k, None)
        for backend in ("claude", "codex", "copilot"):
            code, out, err = hook.handle(backend, {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git push"}})
            self.assertEqual((code, out, err), (0, None, None))

    def test_project_local_init_for_all_backends(self) -> None:
        for backend, rel in (
            ("claude", ".swe-loop/claude-settings.json"),
            ("codex", ".codex/hooks.json"),
            ("copilot", ".github/hooks/swe-loop.json"),
        ):
            res = subprocess.run(
                [sys.executable, "-B", str(TEMPLATES / "hook.py"), "init", backend, str(self.checkout)],
                capture_output=True, text=True, check=True,
            )
            self.assertIn(backend, res.stdout)
            target = self.checkout / rel
            self.assertTrue(target.is_file())
            data = json.loads(target.read_text(encoding="utf-8"))
            if backend == "codex":
                self.assertEqual(set(data), {"hooks"})
                self.assertEqual(set(data["hooks"]), {"UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"})
                for event in ("UserPromptSubmit", "Stop"):
                    self.assertNotIn("matcher", data["hooks"][event][0])
            elif backend == "copilot":
                self.assertEqual(data["version"], 1)
                self.assertIn("preToolUse", data["hooks"])
                self.assertIn("postToolUse", data["hooks"])
            else:
                self.assertIn("PreToolUse", data["hooks"])
                self.assertIn("Stop", data["hooks"])

    def test_codex_generated_command_runs_from_a_subdirectory(self) -> None:
        shutil.copyfile(TEMPLATES / "hook.py", self.shared / "hook.py")
        self._activate_env()
        _, config = hook.generate_config("codex", self.checkout)
        command = config["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        if os.name == "nt":
            shell = shutil.which("pwsh") or "powershell.exe"
            argv = [shell, "-NoProfile", "-Command", f"{command}\nexit $LASTEXITCODE"]
        else:
            argv = ["/bin/sh", "-c", command]
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Edit",
            "tool_input": {"file_path": str(self.task / "instructions" / "01-goal.md")},
        }
        result = subprocess.run(
            argv, input=json.dumps(payload), cwd=self.task, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("human/Planner-owned", result.stderr)

    def test_pre_tool_guards_across_backends(self) -> None:
        self._activate_env()
        hook.handle("claude", {"hook_event_name": "UserPromptSubmit"})

        # 1. Protected file edit blocked on all three backends
        edit_payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Edit",
            "tool_input": {"file_path": str(self.task / "instructions" / "01-goal.md")},
        }
        code, out, err = hook.handle("claude", edit_payload)
        self.assertEqual(code, 0)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

        code, out, err = hook.handle("codex", edit_payload)
        self.assertEqual(code, 2)
        self.assertIn("human/Planner-owned", err)

        copilot_payload = {
            "event": "preToolUse",
            "toolName": "edit",
            "toolArgs": json.dumps({"path": str(self.shared / "loop.py")}),
        }
        code, out, err = hook.handle("copilot", copilot_payload)
        self.assertEqual(code, 0)
        self.assertEqual(out["permissionDecision"], "deny")

        # 2. Reading instructions redirected to scratch is allowed; writing to instructions is blocked
        code, out, err = hook.handle("codex", {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "cat .swe-loop/task-01-demo/instructions/01-goal.md > scratch/copy.txt"},
        })
        self.assertEqual((code, out, err), (0, None, None))

        code, out, err = hook.handle("codex", {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "echo hacked > .swe-loop/task-01-demo/instructions/01-goal.md"},
        })
        self.assertEqual(code, 2)

        # 2a. Non-.swe-loop repo files with similar names and task progress/scratch files are allowed
        for allowed_cmd in (
            "sed -i 's/a/b/' scripts/check.sh",
            "echo x > src/loop.py",
            "rm tests/hook.py",
            "echo x > docs/instructions/setup.md",
            "echo x > .swe-loop/task-01-demo/progress/01-loop.md",
            "echo x > .swe-loop/task-01-demo/scratch/check.py",
        ):
            self.assertEqual(
                hook.handle("codex", {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "tool_input": {"command": allowed_cmd},
                }),
                (0, None, None),
                allowed_cmd,
            )

        for blocked_cmd in (
            "echo hacked >.swe-loop/loop.py",
            "rm -rf .swe-loop/task-01-demo/instructions",
            "Set-Content -Path '.swe-loop\\hook.py' -Value x",
        ):
            self.assertEqual(
                hook.handle("codex", {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "PowerShell",
                    "tool_input": {"command": blocked_cmd},
                })[0],
                2,
                blocked_cmd,
            )

        # 2b. Task check.{py,sh,ps1} is directly protected against Edit and Bash writes
        (self.task / "check.py").write_text("print('ok')\n", encoding="utf-8")
        check_edit = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Edit",
            "tool_input": {"file_path": str(self.task / "check.py")},
        }
        self.assertEqual(hook.handle("claude", check_edit)[1]["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(hook.handle("codex", {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "rm -f .swe-loop/task-01-demo/check.py"},
        })[0], 2)

        # 3. git push/merge/reset --hard blocked by default (including exec_command), safe git commands allowed
        for allowed_git in (
            "git merge-base HEAD main",
            "git commit -m 'fix git push handling'",
        ):
            self.assertEqual(
                hook.handle("codex", {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "tool_input": {"command": allowed_git},
                }),
                (0, None, None),
                allowed_git,
            )
        for blocked_git in (
            "git push origin main",
            "env FOO=1 git push origin main",
            "cd repo && git merge feature",
            "git --no-pager reset --hard HEAD~1",
        ):
            self.assertEqual(
                hook.handle("codex", {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "exec_command",
                    "tool_input": {"command": blocked_git},
                })[0],
                2,
                blocked_git,
            )
        push_payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git push origin main"}}
        os.environ["SWE_LOOP_ALLOW_GIT_PUSH"] = "1"
        self.assertEqual(hook.handle("codex", push_payload)[0], 0)
        os.environ.pop("SWE_LOOP_ALLOW_GIT_PUSH")

        # 4. STOP.md blocks shell commands but still allows writing progress/ checkpoint
        (self.task / "STOP.md").write_text("human pause\n", encoding="utf-8")
        shell_payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "pytest"}}
        code, out, err = hook.handle("claude", shell_payload)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("STOP.md", out["hookSpecificOutput"]["permissionDecisionReason"])

        progress_edit = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Write",
            "tool_input": {"file_path": str(self.task / "progress" / "01.md")},
        }
        self.assertEqual(hook.handle("claude", progress_edit), (0, None, None))
        stats = json.loads((self.journal / "stats.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(stats["hook_blocks"], 6)

    def test_post_tool_state_changes_soft_limit_and_stats(self) -> None:
        started = 1_700_000_000
        self._activate_env(started=started)
        hook.handle("claude", {"hook_event_name": "UserPromptSubmit"})

        # No change -> quiet, but stats increments
        self.assertEqual(hook.handle("claude", {"hook_event_name": "PostToolUse"}), (0, None, None))
        stats = json.loads((self.journal / "stats.json").read_text(encoding="utf-8"))
        self.assertEqual(stats["tool_calls"], 1)

        # Nested instruction change (including non-Markdown attachments) triggers reminder across backends
        (self.task / "instructions" / "sub" / "02.md").write_text("secret-value\n", encoding="utf-8")
        code, out, err = hook.handle("copilot", {"event": "postToolUse"})
        self.assertEqual(code, 0)
        self.assertIn("Task state changed", out["additionalContext"])
        self.assertNotIn("secret-value", out["additionalContext"])
        self.assertEqual(hook.handle("copilot", {"event": "postToolUse"}), (0, None, None))

        (self.task / "instructions" / "03-schema.json").write_text('{"version": 1}\n', encoding="utf-8")
        code, out, err = hook.handle("claude", {"hook_event_name": "PostToolUse"})
        self.assertEqual(code, 0)
        self.assertIn("Task state changed", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(hook.handle("claude", {"hook_event_name": "PostToolUse"}), (0, None, None))

        # Soft limit fires once
        os.environ["SWE_LOOP_ITER_SOFT_LIMIT_S"] = "600"
        code, out, err = hook.handle("codex", {"hook_event_name": "PostToolUse"}, now_epoch=started + 605)
        self.assertIn("Soft iteration time limit (600s) reached", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(hook.handle("codex", {"hook_event_name": "PostToolUse"}, now_epoch=started + 610), (0, None, None))
        stats = json.loads((self.journal / "stats.json").read_text(encoding="utf-8"))
        self.assertEqual(stats["hook_notices"], 3)

    def test_stop_hook_bounces_once_when_code_changed_without_progress(self) -> None:
        subprocess.run(["git", "init"], cwd=str(self.checkout), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        (self.checkout / "app.py").write_text("print('v1')\n", encoding="utf-8")
        subprocess.run(["git", "add", "app.py"], cwd=str(self.checkout), check=True)
        subprocess.run(
            ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-m", "init"],
            cwd=str(self.checkout), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
        )

        self._activate_env()
        hook.handle("claude", {"hook_event_name": "UserPromptSubmit"})

        # No code change -> Stop allowed
        self.assertEqual(hook.handle("claude", {"hook_event_name": "Stop"}), (0, None, None))

        # Modify product code without updating progress/ -> bounces once on Claude
        (self.checkout / "app.py").write_text("print('v2')\n", encoding="utf-8")
        code, out, err = hook.handle("claude", {"hook_event_name": "Stop"})
        self.assertEqual(code, 0)
        self.assertEqual(out["decision"], "block")
        self.assertIn("progress/", out["reason"])

        # Second Stop in same session is allowed (never loops infinitely)
        self.assertEqual(hook.handle("claude", {"hook_event_name": "Stop"}), (0, None, None))
        stats = json.loads((self.journal / "stats.json").read_text(encoding="utf-8"))
        self.assertEqual(stats["stop_bounces"], 1)

        # Fresh journal with progress/ updated -> allowed immediately on Codex
        self.journal = self.journal.parent / "journal-2"
        self._activate_env()
        hook.handle("codex", {"hook_event_name": "UserPromptSubmit"})
        (self.checkout / "app.py").write_text("print('v3')\n", encoding="utf-8")
        # Without progress -> Codex blocks with exit 2
        code, out, err = hook.handle("codex", {"hook_event_name": "Stop"})
        self.assertEqual(code, 2)
        self.assertIn("progress/", err)

        # Fresh journal where progress IS written -> Codex allows
        self.journal = self.journal.parent / "journal-3"
        self._activate_env()
        hook.handle("codex", {"hook_event_name": "UserPromptSubmit"})
        (self.checkout / "app.py").write_text("print('v4')\n", encoding="utf-8")
        (self.task / "progress" / "iter-01.md").write_text("checkpoint\n", encoding="utf-8")
        self.assertEqual(hook.handle("codex", {"hook_event_name": "Stop"}), (0, None, None))

        # Local git commit leaving clean working tree WITHOUT progress update -> still bounces once
        self.journal = self.journal.parent / "journal-4"
        self._activate_env()
        hook.handle("claude", {"hook_event_name": "UserPromptSubmit"})
        (self.checkout / "app.py").write_text("print('v5')\n", encoding="utf-8")
        subprocess.run(["git", "add", "app.py"], cwd=str(self.checkout), check=True)
        subprocess.run(
            ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-m", "v5"],
            cwd=str(self.checkout), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
        )
        code, out, err = hook.handle("claude", {"hook_event_name": "Stop"})
        self.assertEqual(code, 0)
        self.assertEqual(out["decision"], "block")
        self.assertIn("progress/", out["reason"])

    def test_run_check_timeout_and_last_check_log(self) -> None:
        log_path = self.task / "scratch" / "last-check.log"
        fail_cmd = f'"{sys.executable}" -c "import sys; print(\'traceback line 1\'); print(\'SWE_LOOP_METRIC=1/5\'); sys.exit(1)"'
        fail_res = loop.run_check(fail_cmd, self.checkout, os.environ.copy(), timeout_s=10, log_path=log_path)
        self.assertEqual(fail_res.exit_code, 1)
        self.assertEqual(fail_res.metric, "1/5")
        self.assertIn("traceback line 1", log_path.read_text(encoding="utf-8"))

        hang_cmd = f'"{sys.executable}" -c "import time; time.sleep(30)"'
        t0 = time.monotonic()
        result = loop.run_check(hang_cmd, self.checkout, os.environ.copy(), timeout_s=1, log_path=log_path)
        elapsed = time.monotonic() - t0
        self.assertEqual(result.exit_code, 124)
        self.assertEqual(result.metric, "check_timeout(1s)")
        self.assertEqual(result.summary, "")
        self.assertLess(elapsed, 10.0)
        self.assertIn("check_timeout(1s)", log_path.read_text(encoding="utf-8"))

    def test_interrupt_kills_child_tree_and_records_ledger(self) -> None:
        from unittest import mock

        spawned: list[subprocess.Popen[bytes]] = []
        real_popen = subprocess.Popen

        class InterruptingPopen(real_popen):
            def communicate(self, *args, **kwargs):
                time.sleep(0.1)
                raise KeyboardInterrupt()

            def wait(self, *args, **kwargs):
                if kwargs.get("timeout") is None:
                    time.sleep(0.1)
                    raise KeyboardInterrupt()
                return super().wait(*args, **kwargs)

        def popen_factory(*args, **kwargs):
            cmd_arg = args[0] if args else kwargs.get("args")
            if isinstance(cmd_arg, list) and cmd_arg and str(cmd_arg[0]).lower() == "taskkill.exe":
                return real_popen(*args, **kwargs)
            proc = InterruptingPopen(*args, **kwargs)
            spawned.append(proc)
            return proc

        hang_cmd = f'"{sys.executable}" -c "import time; time.sleep(30)"'
        with mock.patch.object(loop.subprocess, "Popen", popen_factory):
            with self.assertRaises(KeyboardInterrupt):
                loop.run_check(hang_cmd, self.checkout, os.environ.copy(), timeout_s=10)
        self.assertEqual(len(spawned), 1)
        self.assertIsNotNone(spawned[0].poll())

        # Interrupting main() during a child session kills the child and records reason=interrupted
        spawned.clear()
        orig_file = loop.__file__
        orig_argv = list(sys.argv)
        saved_check = os.environ.pop("SWE_LOOP_CHECK_CMD", None)
        saved_timeout = os.environ.pop("SWE_LOOP_ITER_TIMEOUT_S", None)
        try:
            loop.__file__ = str(self.shared / "loop.py")
            sys.argv = [
                str(self.shared / "loop.py"),
                self.task.name,
                "3",
                sys.executable,
                "-c",
                "import time; time.sleep(30)",
            ]
            with mock.patch.object(loop.subprocess, "Popen", popen_factory):
                exit_code = loop.main()
        finally:
            loop.__file__ = orig_file
            sys.argv = orig_argv
            if saved_check is not None:
                os.environ["SWE_LOOP_CHECK_CMD"] = saved_check
            if saved_timeout is not None:
                os.environ["SWE_LOOP_ITER_TIMEOUT_S"] = saved_timeout

        self.assertEqual(exit_code, 130)
        self.assertEqual(len(spawned), 1)
        self.assertIsNotNone(spawned[0].poll())
        entry = json.loads((self.task / "ledger.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(entry["exit"], 130)
        self.assertEqual(entry["reason"], "interrupted")


if __name__ == "__main__":
    unittest.main()
