# session-rollover

A Claude Code plugin that ends the current session cleanly and continues the work in a fresh VS Code tab, with a written handoff.

Long sessions fill the context window and lose detail. `/session-rollover:rollover` summarizes the session into a handoff file, opens a new Claude Code tab with a resume prompt pre-filled, and the new session picks up where the old one stopped.

## Requirements

- **Windows** and Claude Code inside **VS Code** (the new tab is opened with `os.startfile` on a `vscode://` link; macOS, Linux and terminal-only use are not supported)
- Python 3 available as `python` on your `PATH` (standard library only, no packages to install)

## Install

Add this repository as a marketplace, then install the plugin:

```text
/plugin marketplace add arkopsAi/claude-rollover
/plugin install session-rollover@session-rollover-dev
```

`session-rollover-dev` is the `name` field in [`.claude-plugin/marketplace.json`](.claude-plugin/marketplace.json). To try it from a local clone, use a path that starts with `./` or `../`:

```text
/plugin marketplace add ./claude-rollover
```

## Use

In a session you want to leave, run:

```text
/session-rollover:rollover
```

Claude then:

1. Reads the current session id from its environment.
2. Writes a handoff file: goal, what is done and verified, what is not, files that matter, next steps, decisions, constraints, gotchas and open questions.
3. Opens a new Claude Code tab in VS Code with a resume prompt pre-filled.

Press Enter in the new tab. The new session reads the handoff first and continues. Once you have confirmed it resumed, close the old tab. Claude never closes sessions itself.

`launch` refuses an empty handoff, and refuses a second launch while a previous note for the same folder is still pending.

## How it works

- `/session-rollover:rollover` calls `scripts/rollover_core.py`, which writes the handoff and leaves a short **note** for the next session, keyed by the working directory.
- A `SessionStart` hook (`startup|clear`) runs `rollover_core.py session-start` in every new session. If a note exists for that folder and is less than 6 hours old, the hook claims it atomically (the note is deleted, so only one session gets it) and injects one line into the context: `[rollover ...] Continue from handoff <path>. Read it in full before anything else.`
- `current` finds the session id and transcript from `CLAUDE_CODE_SESSION_ID` rather than guessing by file age. The hook also records each session under `sessions/` (and appends to `hook.log`) so `launch` can key the note by the folder the session started in. The new tab opens in the focused VS Code window; if that is a different folder, the note stays unclaimed and blocks a new launch for 6 hours.
- The hook never blocks a session: it always exits 0.

## Where files go

All state lives in the plugin data directory (`CLAUDE_PLUGIN_DATA`):

| Path | Contents |
| --- | --- |
| `handoffs/active/` | The current handoff per project, named `YYYY-MM-DD-HHMM_<project>_<topic>_handoff.md` |
| `handoffs/completed/` | Older handoffs of the same project, moved here when a new one is written |
| `notes/` | Pending resume notes; a note older than 6 hours is ignored and dropped the next time it is looked at |
| `sessions/` | One small JSON per session: id, transcript path, working directory, time |
| `hook.log` | One line per session start: session id and working directory |

Nothing in `sessions/` or `hook.log` is cleaned up automatically; delete them whenever you like.

Handoffs are plain Markdown. Do not put secrets in them. Uninstalling the plugin deletes this directory, handoffs included, unless you keep the data (`--keep-data`).

## Tests

```text
python -m unittest discover -s plugins/session-rollover/tests
```

## Layout

```text
.claude-plugin/marketplace.json          marketplace catalog
plugins/session-rollover/
  .claude-plugin/plugin.json             plugin manifest
  hooks/hooks.json                       SessionStart hook
  skills/rollover/SKILL.md               the /session-rollover:rollover skill
  scripts/rollover_core.py               handoff, launch, hook logic
  tests/test_core.py
```

## License

PolyForm Strict 1.0.0. Free for noncommercial use only (see the LICENSE for what counts; use in a for-profit business is not licensed); you may not distribute the software, change it, or build new works from it. See [LICENSE](LICENSE).
