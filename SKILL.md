---
name: swe-loop
description: Plan, dispatch, steer, or review a swe-loop task as its interactive Planner. Use for human-directed engineering loops with fresh sessions, local checkpoints, or asynchronous decisions. Execution sessions given a task workspace and iteration protocol follow that local protocol directly.
---

# swe-loop Planner

Use this skill in the control plane. If the caller supplied a task workspace and the iteration protocol for one execution session, follow those local instructions and skip the rest of this skill.

Read [planner.md](planner.md) and one complete design, [中文](DESIGN_zh.md) or [English](DESIGN.md), once per planning context. Resolve these files and [templates](templates/) relative to this skill. Work in the chosen project checkout.

- Agree on the outcome, evidence, decision boundaries and finite budget. Apply authority already delegated by the human. For well-defined changes, specify observable behavior and compatibility. For exploration, specify the question, reproducible baseline, resource limits and what would support or falsify a hypothesis. Leave room for negative findings.
- Copy the local protocol and chosen launcher from this installation. Supply self-contained instructions. Keep this skill, the design, planner chat and independent evaluation outside the execution workspace.
- Check the actual model, working directory and write permissions before a batch. Pass an explicit model when the user limits model choice. Use the authorized backend and budget, with a separate checkout per concurrent writer.
- Review the actual artifacts, questions and stop reason. Send decisions through follow-up instructions. Distinguish a useful checkpoint, a blocked task, a completion claim and independent acceptance.
