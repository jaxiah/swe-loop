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

        # 2. Reading instructions redirected to logs is allowed; writing to instructions is blocked
        code, out, err = hook.handle("codex", {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "cat .swe-loop/task-01-demo/instructions/01-goal.md > logs/copy.txt"},
        })
        self.assertEqual((code, out, err), (0, None, None))

        code, out, err = hook.handle("codex", {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "echo hacked > .swe-loop/task-01-demo/instructions/01-goal.md"},
        })
        self.assertEqual(code, 2)

        # 2a. Non-.swe-loop repo files with similar names and task progress/logs files are allowed
        for allowed_cmd in (
            "sed -i 's/a/b/' scripts/check.sh",
            "echo x > src/loop.py",
            "rm tests/hook.py",
            "echo x > docs/instructions/setup.md",
            "echo x > .swe-loop/task-01-demo/progress/01-loop.md",
            "echo x > .swe-loop/task-01-demo/logs/check.py",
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

    def test_post_tool_state_changes_and_stats(self) -> None:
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
        stats = json.loads((self.journal / "stats.json").read_text(encoding="utf-8"))
        self.assertEqual(stats["hook_notices"], 2)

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

    def test_interrupt_kills_child_tree_and_records_ledger(self) -> None:
        from unittest import mock

        spawned: list[subprocess.Popen[bytes]] = []
        real_popen = subprocess.Popen

        class InterruptingPopen(real_popen):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self._interrupted_once = False

            def wait(self, *args, **kwargs):
                if not self._interrupted_once:
                    self._interrupted_once = True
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

        # Interrupting main() during a child session kills the child and records reason=interrupted
        orig_file = loop.__file__
        orig_argv = list(sys.argv)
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

        self.assertEqual(exit_code, 130)
        self.assertEqual(len(spawned), 1)
        self.assertIsNotNone(spawned[0].poll())
        entry = json.loads((self.task / "ledger.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(entry["exit"], 130)
        self.assertEqual(entry["reason"], "interrupted")

    def _run_loop_subproc(
        self,
        args: list[str],
        extra_env: dict[str, str] | None = None,
        with_verify: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        shutil.copyfile(TEMPLATES / "loop.py", self.shared / "loop.py")
        shutil.copyfile(TEMPLATES / "hook.py", self.shared / "hook.py")
        if with_verify:
            shutil.copyfile(TEMPLATES / "verify.md", self.shared / "verify.md")
        else:
            (self.shared / "verify.md").unlink(missing_ok=True)
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("SWE_LOOP_")
        }
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, "-B", str(self.shared / "loop.py"), *args],
            cwd=str(self.checkout),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_verify_md_protected_and_hook_bypass_for_verifier(self) -> None:
        (self.shared / "verify.md").write_text("# verify\n", encoding="utf-8")
        self._activate_env()
        hook.handle("claude", {"hook_event_name": "UserPromptSubmit"})

        # Executor cannot modify shared or task verify.md
        edit_verify = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Edit",
            "tool_input": {"file_path": str(self.shared / "verify.md")},
        }
        self.assertEqual(hook.handle("codex", edit_verify)[0], 2)
        self.assertEqual(
            hook.handle("codex", {
                "hook_event_name": "PreToolUse",
                "tool_name": "Bash",
                "tool_input": {"command": "echo hacked > .swe-loop/verify.md"},
            })[0],
            2,
        )

        # SWE_LOOP_HOOK_BYPASS=1 silences hooks completely (for verifier isolation)
        os.environ["SWE_LOOP_HOOK_BYPASS"] = "1"
        try:
            self.assertEqual(hook.handle("codex", edit_verify), (0, None, None))
            self.assertEqual(
                hook.handle("claude", {
                    "hook_event_name": "UserPromptSubmit",
                    "prompt": f"Task workspace: {self.task}\n",
                }),
                (0, None, None),
            )
        finally:
            os.environ.pop("SWE_LOOP_HOOK_BYPASS", None)

    def test_stop_verifier_reject_then_accept_and_hook_isolation(self) -> None:
        product = self.checkout / "app.txt"
        product.write_text("buggy\n", encoding="utf-8")
        trace_file = self.task / "logs" / "trace.jsonl"
        mock_agent = self.checkout / "mock_exec_and_verify.py"
        mock_agent.write_text(
            "import json, os, pathlib, re, sys\n"
            "prompt = sys.argv[-1]\n"
            f"trace = pathlib.Path({str(trace_file)!r})\n"
            "trace.parent.mkdir(parents=True, exist_ok=True)\n"
            f"product = pathlib.Path({str(product)!r})\n"
            "if prompt.startswith('Verification role: verifier'):\n"
            "    m_rep = re.search(r'^Report file: (.+)$', prompt, re.M)\n"
            "    report = pathlib.Path(m_rep.group(1).strip())\n"
            "    has_hook_env = any(k in os.environ for k in ('SWE_LOOP_TASK_DIR', 'SWE_LOOP_SHARED_DIR', 'SWE_LOOP_JOURNAL_DIR'))\n"
            "    bypass = os.environ.get('SWE_LOOP_HOOK_BYPASS')\n"
            "    ok = product.read_text(encoding='utf-8').strip() == 'fixed'\n"
            "    verdict = 'ACCEPT' if ok else 'REJECT'\n"
            "    report.write_text(f'VERDICT: {verdict}\\nProduct state={product.read_text(encoding=\"utf-8\").strip()}\\n', encoding='utf-8')\n"
            "    with trace.open('a', encoding='utf-8') as f:\n"
            "        f.write(json.dumps({'role': 'verifier', 'has_hook_env': has_hook_env, 'bypass': bypass, 'verdict': verdict}) + '\\n')\n"
            "else:\n"
            "    task = pathlib.Path(os.environ['SWE_LOOP_TASK_DIR'])\n"
            "    saw_feedback = 'Verification feedback:' in prompt\n"
            "    if saw_feedback:\n"
            "        product.write_text('fixed\\n', encoding='utf-8')\n"
            "    (task / 'STOP.md').write_text('Status: done\\nClaimed complete.\\n', encoding='utf-8')\n"
            "    with trace.open('a', encoding='utf-8') as f:\n"
            "        f.write(json.dumps({'role': 'executor', 'saw_feedback': saw_feedback}) + '\\n')\n",
            encoding="utf-8",
        )

        res = self._run_loop_subproc([self.task.name, "4", sys.executable, str(mock_agent)])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("reason=verified_done", res.stderr)
        self.assertTrue((self.task / "STOP.md").is_file())
        self.assertEqual(product.read_text(encoding="utf-8").strip(), "fixed")
        self.assertEqual(len(list((self.task / "logs").glob("rejected-stop-*.md"))), 1)

        trace = [json.loads(line) for line in trace_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(trace, [
            {"role": "executor", "saw_feedback": False},
            {"role": "verifier", "has_hook_env": False, "bypass": "1", "verdict": "REJECT"},
            {"role": "executor", "saw_feedback": True},
            {"role": "verifier", "has_hook_env": False, "bypass": "1", "verdict": "ACCEPT"},
        ])
        ledger = [json.loads(line) for line in (self.task / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(ledger), 2)
        self.assertEqual(ledger[0]["verify_verdict"], "reject")
        self.assertFalse(ledger[0]["stop_file"])
        self.assertEqual(ledger[1]["verify_verdict"], "accept")
        self.assertEqual(ledger[1]["reason"], "verified_done")

    def test_stop_verifier_reject_limit(self) -> None:
        calls_file = self.task / "logs" / "calls.jsonl"
        mock_agent = self.checkout / "mock_always_reject.py"
        mock_agent.write_text(
            "import json, os, pathlib, re, sys\n"
            "prompt = sys.argv[-1]\n"
            f"p = pathlib.Path({str(calls_file)!r})\n"
            "p.parent.mkdir(parents=True, exist_ok=True)\n"
            "if prompt.startswith('Verification role: verifier'):\n"
            "    m = re.search(r'^Report file: (.+)$', prompt, re.M)\n"
            "    pathlib.Path(m.group(1).strip()).write_text('VERDICT: REJECT\\nStill missing AC-01.\\n', encoding='utf-8')\n"
            "    role = 'verifier'\n"
            "else:\n"
            "    task = pathlib.Path(os.environ['SWE_LOOP_TASK_DIR'])\n"
            "    (task / 'STOP.md').write_text('Status: done\\nClaimed complete.\\n', encoding='utf-8')\n"
            "    role = 'executor'\n"
            "with p.open('a', encoding='utf-8') as f: f.write(json.dumps(role) + '\\n')\n",
            encoding="utf-8",
        )

        res = self._run_loop_subproc([self.task.name, "5", sys.executable, str(mock_agent)])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("reason=verify_reject_limit", res.stderr)
        self.assertTrue((self.task / "STOP.md").is_file())
        roles = [json.loads(line) for line in calls_file.read_text(encoding="utf-8").splitlines()]
        # 2 rejections allowed + 3rd hits reject limit without burning remaining budget
        self.assertEqual(roles, ["executor", "verifier", "executor", "verifier", "executor", "verifier"])
        self.assertEqual(len(list((self.task / "logs").glob("rejected-stop-*.md"))), 2)

    def test_stop_verifier_respects_pause_dirty_worktree_and_disable_flag(self) -> None:
        # 1. Status: pause skips verifier completely
        verifier_ran = self.task / "logs" / "verifier_ran.txt"
        paused_agent = self.checkout / "paused_agent.py"
        paused_agent.write_text(
            "import os, pathlib, sys\n"
            "prompt = sys.argv[-1]\n"
            "if prompt.startswith('Verification role: verifier'):\n"
            f"    pathlib.Path({str(verifier_ran)!r}).write_text('yes', encoding='utf-8')\n"
            "else:\n"
            "    task = pathlib.Path(os.environ['SWE_LOOP_TASK_DIR'])\n"
            "    (task / 'STOP.md').write_text('Status: pause\\nHuman requested pause.\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        r_pause = self._run_loop_subproc([self.task.name, "3", sys.executable, str(paused_agent)])
        self.assertEqual(r_pause.returncode, 0, r_pause.stderr)
        self.assertIn("verify skipped", r_pause.stderr)
        self.assertFalse(verifier_ran.exists())
        self.assertTrue((self.task / "STOP.md").is_file())

        # 2. Verifier modifying tracked git file fails closed as verify_escalated
        (self.task / "STOP.md").unlink()
        subprocess.run(["git", "init"], cwd=str(self.checkout), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        (self.checkout / "tracked.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "tracked.py"], cwd=str(self.checkout), check=True)
        subprocess.run(
            ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-m", "init"],
            cwd=str(self.checkout), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
        )
        dirty_agent = self.checkout / "dirty_verifier_agent.py"
        dirty_agent.write_text(
            "import os, pathlib, re, sys\n"
            "prompt = sys.argv[-1]\n"
            "if prompt.startswith('Verification role: verifier'):\n"
            "    m_rep = re.search(r'^Report file: (.+)$', prompt, re.M)\n"
            "    pathlib.Path(m_rep.group(1).strip()).write_text('VERDICT: ACCEPT\\nLooks good.\\n', encoding='utf-8')\n"
            f"    pathlib.Path({str(self.checkout / 'tracked.py')!r}).write_text('x = 999\\n', encoding='utf-8')\n"
            "else:\n"
            "    task = pathlib.Path(os.environ['SWE_LOOP_TASK_DIR'])\n"
            "    (task / 'STOP.md').write_text('Status: done\\nReady.\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        r_dirty = self._run_loop_subproc([self.task.name, "3", sys.executable, str(dirty_agent)])
        self.assertEqual(r_dirty.returncode, 0, r_dirty.stderr)
        self.assertIn("warning=verifier_modified_worktree", r_dirty.stderr)
        self.assertIn("reason=verify_escalated", r_dirty.stderr)
        last_entry = json.loads((self.task / "ledger.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertTrue(last_entry["verify_dirty_worktree"])
        self.assertEqual(last_entry["verify_verdict"], "escalate")

        # 3. Omitting verify.md disables verifier cleanly
        (self.task / "STOP.md").unlink()
        r_dis = self._run_loop_subproc(
            [self.task.name, "3", sys.executable, str(dirty_agent)],
            with_verify=False,
        )
        self.assertEqual(r_dis.returncode, 0, r_dis.stderr)
        self.assertNotIn("verify invocation=", r_dis.stderr)
        self.assertIn("reason=stop_file", r_dis.stderr)

    def test_open_parent_stdin_does_not_hang_and_task_lock_blocks_concurrent_runner(self) -> None:
        shutil.copyfile(TEMPLATES / "loop.py", self.shared / "loop.py")
        shutil.copyfile(TEMPLATES / "hook.py", self.shared / "hook.py")
        stdin_reader = self.checkout / "read_stdin.py"
        stdin_reader.write_text("import sys; data = sys.stdin.read(); print('read_len', len(data))\n", encoding="utf-8")

        # Parent holds stdin pipe OPEN (never closed); child must get DEVNULL EOF and finish quickly
        env = {k: v for k, v in os.environ.items() if not k.startswith("SWE_LOOP_")}
        proc = subprocess.Popen(
            [sys.executable, "-B", str(self.shared / "loop.py"), self.task.name, "1", sys.executable, str(stdin_reader)],
            cwd=str(self.checkout),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            code = proc.wait(timeout=10)
            self.assertEqual(code, 0)
        finally:
            if proc.poll() is None:
                proc.kill()
            if proc.stdin is not None:
                proc.stdin.close()
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stderr is not None:
                proc.stderr.close()

        # Large prompt (>8KB) via file-backed stdin in run_agent_subprocess completes without pipe deadlock
        big_payload = b"X" * 16384
        res_big = loop.run_agent_subprocess(
            [sys.executable, str(stdin_reader)],
            self.checkout,
            env,
            stdin_bytes=big_payload,
            timeout_s=10,
        )
        self.assertEqual(res_big.exit_code, 0)
        self.assertFalse(res_big.timed_out)

        # Concurrent runner against the same task is rejected immediately by task_lock
        lock_path = self.task / "logs" / ".runner.lock"
        with loop.task_lock(lock_path):
            r_locked = self._run_loop_subproc([self.task.name, "1", sys.executable, str(stdin_reader)], with_verify=False)
        self.assertEqual(r_locked.returncode, 2)
        self.assertIn("another runner is already active", r_locked.stderr)

    def test_verifier_claude_does_not_receive_executor_hook_settings(self) -> None:
        argv_log = self.task / "logs" / "claude_argv.jsonl"
        driver_py = self.checkout / "claude_driver.py"
        driver_py.write_text(
            "import json, os, pathlib, re, sys\n"
            "args = sys.argv[1:]\n"
            "prompt = args[-1] if args else ''\n"
            "if not prompt or prompt == '-p':\n"
            "    prompt = sys.stdin.read()\n"
            f"log = pathlib.Path({str(argv_log)!r})\n"
            "log.parent.mkdir(parents=True, exist_ok=True)\n"
            "is_verifier = prompt.startswith('Verification role: verifier')\n"
            "with log.open('a', encoding='utf-8') as f:\n"
            "    f.write(json.dumps({'role': 'verifier' if is_verifier else 'executor', 'has_settings': '--settings' in args}) + '\\n')\n"
            "if is_verifier:\n"
            "    m = re.search(r'^Report file: (.+)$', prompt, re.M)\n"
            "    pathlib.Path(m.group(1).strip()).write_text('VERDICT: ACCEPT\\nVerified.\\n', encoding='utf-8')\n"
            "else:\n"
            "    task = pathlib.Path(os.environ['SWE_LOOP_TASK_DIR'])\n"
            "    (task / 'STOP.md').write_text('Status: done\\nDone.\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        if os.name == "nt":
            mock_claude = self.checkout / "mock-claude.ps1"
            mock_claude.write_text(
                f'& "{sys.executable}" "{driver_py}" @args\nexit $LASTEXITCODE\n',
                encoding="utf-8",
            )
        else:
            mock_claude = self.checkout / "mock-claude.sh"
            mock_claude.write_text(
                f'#!/usr/bin/env bash\nexec "{sys.executable}" "{driver_py}" "$@"\n',
                encoding="utf-8",
            )
            mock_claude.chmod(0o755)

        res = self._run_loop_subproc([self.task.name, "2", str(mock_claude)])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("reason=verified_done", res.stderr)
        records = [json.loads(line) for line in argv_log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(records, [
            {"role": "executor", "has_settings": True},
            {"role": "verifier", "has_settings": False},
        ])
        status = json.loads((self.task / "logs" / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["state"], "finished")
        self.assertEqual(status["reason"], "verified_done")

    def test_default_model_placeholder_and_heartbeat_status(self) -> None:
        # `default` behaves identically to `-` in the model slot (PowerShell-safe)
        self.assertEqual(
            loop.parse_backend_args("claude", ["--yolo", "default", "high"]),
            ("claude", True, False, ["--dangerously-skip-permissions", "--effort", "high", "-p"]),
        )
        self.assertEqual(
            loop.parse_backend_args("codex", ["default", "medium"]),
            ("codex", True, False, ["exec", "-c", "model_reasoning_effort=medium"]),
        )

        # Heartbeat callback fires during long silent waits without triggering timeout
        beats: list[int] = []
        res = loop.run_agent_subprocess(
            [sys.executable, "-c", "import time; time.sleep(0.35)"],
            self.checkout,
            dict(os.environ),
            stdin_bytes=None,
            timeout_s=5,
            heartbeat_s=0.1,
            heartbeat_cb=beats.append,
        )
        self.assertEqual(res.exit_code, 0)
        self.assertFalse(res.timed_out)
        self.assertGreaterEqual(len(beats), 1)

    def test_should_verify_stop_not_bypassed_by_trailing_shell_call(self) -> None:
        stop_file = self.task / "STOP.md"

        # 1. Explicit Status: done ALWAYS verifies even if a trailing shell command tripped stop_guard_blocks
        stop_file.write_text("Status: done\nAll ACs pass.\n", encoding="utf-8")
        self.assertEqual(loop.should_verify_stop(stop_file, stop_guard_blocks=1, executor_stop_writes=0), (True, "status_done"))
        self.assertEqual(loop.should_verify_stop(stop_file, stop_guard_blocks=2, executor_stop_writes=1), (True, "status_done"))

        # 2. Free-form STOP written by executor via Write tool + trailing shell call still verifies
        stop_file.write_text("Finished implementing feature.\n", encoding="utf-8")
        self.assertEqual(loop.should_verify_stop(stop_file, stop_guard_blocks=1, executor_stop_writes=1), (True, "claimed_done"))

        # 3. Free-form external human pause (not written by executor) with stop_guard_blocks skips verifier
        stop_file.write_text("Human pause: let's rethink scope.\n", encoding="utf-8")
        self.assertEqual(loop.should_verify_stop(stop_file, stop_guard_blocks=1, executor_stop_writes=0), (False, "external_stop"))

        # 4. Explicit Status: blocked routes to blocked triage; Status: pause skips verifier
        stop_file.write_text("Status: blocked\nPort 8080 in use.\n", encoding="utf-8")
        self.assertEqual(loop.should_verify_stop(stop_file, stop_guard_blocks=0, executor_stop_writes=1), (True, "status_blocked"))
        stop_file.write_text("Status: pause\nWait for human.\n", encoding="utf-8")
        self.assertEqual(loop.should_verify_stop(stop_file, stop_guard_blocks=0, executor_stop_writes=1), (False, "status_pause"))

        # 5. End-to-end hook journal tracking: Write to STOP.md records executor_stop_writes,
        #    and trailing Bash is still blocked (stop_guard_blocks=1) without bypassing verification
        stop_file.unlink()
        self._activate_env()
        hook.handle("claude", {"hook_event_name": "UserPromptSubmit"})
        code, out, err = hook.handle("claude", {
            "hook_event_name": "PreToolUse",
            "tool_name": "Write",
            "tool_input": {"file_path": str(stop_file)},
        })
        self.assertEqual((code, out, err), (0, None, None))
        stop_file.write_text("Finished.\n", encoding="utf-8")
        code, out, _ = hook.handle("claude", {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "git status"},
        })
        self.assertEqual(code, 0)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        stats = json.loads((self.journal / "stats.json").read_text(encoding="utf-8"))
        self.assertEqual(stats["executor_stop_writes"], 1)
        self.assertEqual(stats["stop_guard_blocks"], 1)
        self.assertEqual(
            loop.should_verify_stop(stop_file, stats["stop_guard_blocks"], stats["executor_stop_writes"]),
            (True, "claimed_done"),
        )

    def test_blocked_stop_triage_reject_limit_and_fail_closed(self) -> None:
        # 1. Blocked stop rejected once -> unblocked with workaround -> succeeds on done
        calls_file = self.task / "logs" / "blocked_trace.jsonl"
        unblock_agent = self.checkout / "unblock_agent.py"
        unblock_agent.write_text(
            "import json, os, pathlib, re, sys\n"
            "prompt = sys.argv[-1]\n"
            f"p = pathlib.Path({str(calls_file)!r})\n"
            "p.parent.mkdir(parents=True, exist_ok=True)\n"
            "if prompt.startswith('Verification role: verifier'):\n"
            "    m_claim = re.search(r'^Stop claim: (.+)$', prompt, re.M)\n"
            "    m_rep = re.search(r'^Report file: (.+)$', prompt, re.M)\n"
            "    claim = m_claim.group(1).strip()\n"
            "    verdict = 'REJECT' if claim == 'blocked' else 'ACCEPT'\n"
            "    body = 'Use another free port.' if claim == 'blocked' else 'All ACs pass.'\n"
            "    pathlib.Path(m_rep.group(1).strip()).write_text(f'VERDICT: {verdict}\\n{body}\\n', encoding='utf-8')\n"
            "    with p.open('a', encoding='utf-8') as f: f.write(json.dumps({'role': 'verifier', 'claim': claim, 'verdict': verdict}) + '\\n')\n"
            "else:\n"
            "    task = pathlib.Path(os.environ['SWE_LOOP_TASK_DIR'])\n"
            "    saw_fb = 'previous blocked STOP.md was rejected' in prompt\n"
            "    status = 'done' if saw_fb else 'blocked'\n"
            "    (task / 'STOP.md').write_text(f'Status: {status}\\nDetails.\\n', encoding='utf-8')\n"
            "    with p.open('a', encoding='utf-8') as f: f.write(json.dumps({'role': 'executor', 'status': status, 'saw_fb': saw_fb}) + '\\n')\n",
            encoding="utf-8",
        )
        r1 = self._run_loop_subproc([self.task.name, "4", sys.executable, str(unblock_agent)])
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertIn("reason=verified_done", r1.stderr)
        trace = [json.loads(line) for line in calls_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(trace, [
            {"role": "executor", "status": "blocked", "saw_fb": False},
            {"role": "verifier", "claim": "blocked", "verdict": "REJECT"},
            {"role": "executor", "status": "done", "saw_fb": True},
            {"role": "verifier", "claim": "done", "verdict": "ACCEPT"},
        ])

        # 2. Blocked stop rejected twice -> hits MAX_BLOCKED_REJECTS=1 and parks fail-closed
        (self.task / "STOP.md").unlink()
        for f in (self.task / "logs").glob("rejected-stop-*.md"):
            f.unlink()
        always_reject_blocked = self.checkout / "always_reject_blocked.py"
        always_reject_blocked.write_text(
            "import os, pathlib, re, sys\n"
            "prompt = sys.argv[-1]\n"
            "if prompt.startswith('Verification role: verifier'):\n"
            "    m_rep = re.search(r'^Report file: (.+)$', prompt, re.M)\n"
            "    pathlib.Path(m_rep.group(1).strip()).write_text('VERDICT: REJECT\\nTry workaround.\\n', encoding='utf-8')\n"
            "else:\n"
            "    task = pathlib.Path(os.environ['SWE_LOOP_TASK_DIR'])\n"
            "    (task / 'STOP.md').write_text('Status: blocked\\nStill stuck.\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        r2 = self._run_loop_subproc([self.task.name, "5", sys.executable, str(always_reject_blocked)])
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("reason=verify_blocked_reject_limit", r2.stderr)
        self.assertTrue((self.task / "STOP.md").is_file())
        self.assertEqual(len(list((self.task / "logs").glob("rejected-stop-*.md"))), 1)

        # 3. Genuine blocked: both ESCALATE and accidental ACCEPT park as verified_blocked (never verified_done)
        for v_word in ("ESCALATE", "ACCEPT"):
            (self.task / "STOP.md").unlink()
            confirm_agent = self.checkout / f"confirm_blocked_{v_word.lower()}.py"
            confirm_agent.write_text(
                "import os, pathlib, re, sys\n"
                "prompt = sys.argv[-1]\n"
                "if prompt.startswith('Verification role: verifier'):\n"
                "    m_rep = re.search(r'^Report file: (.+)$', prompt, re.M)\n"
                f"    pathlib.Path(m_rep.group(1).strip()).write_text('VERDICT: {v_word}\\nNeeds --yolo.\\n', encoding='utf-8')\n"
                "else:\n"
                "    task = pathlib.Path(os.environ['SWE_LOOP_TASK_DIR'])\n"
                "    (task / 'STOP.md').write_text('Status: blocked\\nNo write permission.\\n', encoding='utf-8')\n",
                encoding="utf-8",
            )
            r3 = self._run_loop_subproc([self.task.name, "3", sys.executable, str(confirm_agent)])
            self.assertEqual(r3.returncode, 0, r3.stderr)
            self.assertIn("reason=verified_blocked", r3.stderr)
            self.assertNotIn("verified_done", r3.stderr)
            self.assertTrue((self.task / "STOP.md").is_file())

        # 4. Blocked triage enforces 300s timeout cap (min(iter_timeout, 300))
        from unittest import mock
        (self.task / "STOP.md").write_text("Status: blocked\nPort conflict.\n", encoding="utf-8")
        (self.shared / "verify.md").write_text("# verify\n", encoding="utf-8")
        seen_timeouts: list[int | None] = []

        def fake_run(cmd, checkout, env, stdin_bytes, timeout_s, **kwargs):
            seen_timeouts.append(timeout_s)
            return loop.RunResult(0, 1, False, None)

        with mock.patch.object(loop, "run_agent_subprocess", side_effect=fake_run):
            for outer_t in (None, 7200, 120):
                loop.handle_claimed_stop(
                    invocation=1, budget=3, now=1, task=self.task, shared_dir=self.shared,
                    checkout=self.checkout, stop_file=self.task / "STOP.md",
                    ledger_path=self.task / "ledger.jsonl", executable=sys.executable,
                    family=None, shorthand=False, verifier_backend_args=[],
                    iter_timeout=outer_t, stop_guard_blocks=0, executor_stop_writes=1,
                    stop_rejects=0, blocked_rejects=0, entry={"exit": 0, "elapsed_s": 1},
                    status_path=self.task / "logs" / "status.json",
                )
        self.assertEqual(seen_timeouts, [300, 300, 120])

    def test_executor_timeout_continues_batch_and_injects_handoff_notice(self) -> None:
        calls_file = self.task / "logs" / "timeout_trace.jsonl"
        agent = self.checkout / "timeout_then_finish.py"
        agent.write_text(
            "import json, os, pathlib, re, sys, time\n"
            "prompt = sys.argv[-1]\n"
            f"p = pathlib.Path({str(calls_file)!r})\n"
            "p.parent.mkdir(parents=True, exist_ok=True)\n"
            "if prompt.startswith('Verification role: verifier'):\n"
            "    m = re.search(r'^Report file: (.+)$', prompt, re.M)\n"
            "    pathlib.Path(m.group(1).strip()).write_text('VERDICT: ACCEPT\\nVerified.\\n', encoding='utf-8')\n"
            "    with p.open('a', encoding='utf-8') as f: f.write(json.dumps({'role': 'verifier'}) + '\\n')\n"
            "else:\n"
            "    task = pathlib.Path(os.environ['SWE_LOOP_TASK_DIR'])\n"
            "    saw_notice = 'Previous session notice:' in prompt\n"
            "    with p.open('a', encoding='utf-8') as f: f.write(json.dumps({'role': 'executor', 'saw_notice': saw_notice}) + '\\n')\n"
            "    if not saw_notice:\n"
            "        time.sleep(10)\n"
            "    else:\n"
            "        (task / 'STOP.md').write_text('Status: done\\nFinished after timeout handoff.\\n', encoding='utf-8')\n",
            encoding="utf-8",
        )
        res = self._run_loop_subproc(["--timeout", "1", self.task.name, "3", sys.executable, str(agent)])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("continuing to next session", res.stderr)
        self.assertIn("reason=verified_done", res.stderr)
        trace = [json.loads(line) for line in calls_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(trace, [
            {"role": "executor", "saw_notice": False},
            {"role": "executor", "saw_notice": True},
            {"role": "verifier"},
        ])
        ledger = [json.loads(line) for line in (self.task / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(ledger), 2)
        self.assertEqual(ledger[0]["exit"], 124)
        self.assertEqual(ledger[0]["reason"], "iter_timeout")
        self.assertEqual(ledger[1]["reason"], "verified_done")

    def test_periodic_progress_checkpoint_nudge_in_hook(self) -> None:
        from unittest import mock

        subprocess.run(["git", "init"], cwd=str(self.checkout), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        (self.checkout / "app.py").write_text("v = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "app.py"], cwd=str(self.checkout), check=True)
        subprocess.run(
            ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-m", "init"],
            cwd=str(self.checkout), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
        )
        self._activate_env()
        hook.handle("claude", {"hook_event_name": "UserPromptSubmit"})

        with mock.patch.object(hook, "CHECKPOINT_TOOL_INTERVAL", 3), mock.patch.object(hook, "CHECKPOINT_TIME_INTERVAL_S", 999999):
            # Calls 1-2 below threshold -> quiet
            (self.checkout / "app.py").write_text("v = 2\n", encoding="utf-8")
            self.assertEqual(hook.handle("claude", {"hook_event_name": "PostToolUse"}), (0, None, None))
            self.assertEqual(hook.handle("claude", {"hook_event_name": "PostToolUse"}), (0, None, None))
            # Call 3 hits threshold with dirty code and no progress/ -> emits Checkpoint reminder
            code, out, _ = hook.handle("claude", {"hook_event_name": "PostToolUse"})
            self.assertEqual(code, 0)
            self.assertIn("Checkpoint reminder", out["hookSpecificOutput"]["additionalContext"])
            # Call 4 does not spam
            self.assertEqual(hook.handle("claude", {"hook_event_name": "PostToolUse"}), (0, None, None))
            # Writing progress/ resets the baseline so next threshold with no new code edits stays quiet
            (self.task / "progress" / "cp1.md").write_text("saved\n", encoding="utf-8")
            self.assertEqual(hook.handle("claude", {"hook_event_name": "PostToolUse"}), (0, None, None))
            for _ in range(3):
                self.assertEqual(hook.handle("claude", {"hook_event_name": "PostToolUse"}), (0, None, None))


if __name__ == "__main__":
    unittest.main()
