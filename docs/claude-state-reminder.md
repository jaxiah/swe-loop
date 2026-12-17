# Claude Code task-state reminders

This optional hook prompts the active session to check task-local instructions and `STOP.md` after a Bash or PowerShell tool returns. It uses Python 3.10 or later. The task files remain the source of instructions and authority.

Generate settings with the task workspace and a private state directory for the hook. Place the generated settings and hook state outside the checkout.

```sh
python /path/to/swe-loop/tools/claude_state_hook.py settings /path/to/project/.swe-loop/tasks/task-a /private/run/reminders > /private/run/claude-settings.json
```

Pass the generated settings through the launcher's backend options. For example, from the project checkout in PowerShell:

```powershell
pwsh -NoProfile -File .swe-loop/tasks/task-a/loop.ps1 5 claude -- --settings D:/private/run/claude-settings.json
```

On Windows PowerShell 5.1, use `powershell.exe` with the same arguments.

The hook binds to the absolute task path in the fresh session prompt. It checks for changed Markdown instructions and the stop file when a matching tool returns, including on tool failure. A reminder asks the executor to read the files. The hook runs at tool boundaries, so an active tool can delay delivery. The launcher still checks for a stop file before the next fresh session. [Claude Code hook reference](https://code.claude.com/docs/en/hooks) · [CLI settings reference](https://code.claude.com/docs/en/cli-reference)
