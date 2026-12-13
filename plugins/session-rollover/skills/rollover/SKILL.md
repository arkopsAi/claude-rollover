---
name: rollover
description: End this session cleanly and continue in a new VS Code Claude Code tab with a handoff. Use when the user types /session-rollover:rollover or asks to roll over, continue in a new session, or hand off and restart.
---

# rollover

Helper (works in Bash and PowerShell; always pass `--data-dir`, because commands run through the shell do not get the plugin data dir in their environment): `python "${CLAUDE_PLUGIN_ROOT}/scripts/rollover_core.py" --data-dir "${CLAUDE_PLUGIN_DATA}" <command> ...` (exit 0 ok, 1 error, 2 launch refused; stop and report on non-zero).

1. `current` prints this session's id and transcript path (from the session environment, never guessed by file age).
2. Write a fields JSON (utf-8) in the scratchpad: `project, topic, session (id from step 1), meta_prompt, goal, done_verified[], done_unverified[], files[], next_steps[], decisions[], constraints[], gotchas[], questions[]`. `meta_prompt` is a self-contained brief with labelled parts: Goal (objective + done criterion), Context (decisions, verified vs not, user preferences), Constraints, Deliverable, Verification, Read first (absolute paths). Facts from this session only; no secrets.
3. `handoff <fields.json>` writes the handoff and prints its path; older handoffs of the same project move to `completed/`.
4. `launch <handoff.md>` opens a new Claude Code tab with the resume prompt pre-filled; the user presses Enter. It refuses an empty handoff.
5. Tell the user in 3 lines: the handoff path; "press Enter in the new tab"; "then confirm it resumed and close this tab". Never close sessions yourself.
