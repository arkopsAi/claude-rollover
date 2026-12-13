"""session-rollover core (stdlib only). Subcommands:

  session-start   SessionStart hook: record the session, claim + print a pending rollover note for this cwd.
  handoff F.json  write a handoff file from fields JSON; print its path.
  launch H.md     validate the handoff, leave a note for the new session, open a new Claude Code tab in VS Code.
  current         print the current session id and transcript path.

State lives in CLAUDE_PLUGIN_DATA. The hook never blocks a session (always exit 0).
"""
import json
import os
import re
import sys
import time
import hashlib
import urllib.parse
from pathlib import Path

NOTE_TTL = 6 * 3600
SAFE = re.compile(r"[^A-Za-z0-9-]")


def sanitize(s):
    return SAFE.sub("-", str(s)).strip("-") or "x"


def data_dir():
    d = os.environ.get("CLAUDE_PLUGIN_DATA")
    if not d:
        raise RuntimeError("CLAUDE_PLUGIN_DATA is not set")
    p = Path(d)
    p.mkdir(parents=True, exist_ok=True)
    return p


def note_path(cwd):
    d = data_dir() / "notes"
    d.mkdir(exist_ok=True)
    key = os.path.normcase(str(cwd))
    return d / f"{sanitize(key)[:80]}-{hashlib.sha256(key.encode()).hexdigest()[:10]}.json"


def claim_note(cwd, now=None):
    """Atomically take the note for cwd (os.replace), delete it, return its dict or None. Stale notes are dropped."""
    p = note_path(cwd)
    mine = p.with_name(p.name + f".claimed-{os.getpid()}")
    try:
        os.replace(p, mine)
    except OSError:
        return None
    try:
        d = json.loads(mine.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = None
    finally:
        try:
            mine.unlink()
        except OSError:
            pass
    if not isinstance(d, dict):
        return None
    if (now or time.time()) - float(d.get("ts", 0)) > NOTE_TTL:
        return None
    return d


def find_transcript(session_id):
    sid = sanitize(session_id)
    for t in (Path.home() / ".claude" / "projects").glob(f"*/{sid}.jsonl"):
        return t
    return None


def session_start(raw):
    try:
        ev = json.loads(raw)
    except ValueError:
        return None
    sid, cwd = sanitize(ev.get("session_id", "")), ev.get("cwd") or os.getcwd()
    d = data_dir() / "sessions"
    d.mkdir(exist_ok=True)
    (d / f"{sid}.json").write_text(json.dumps(
        {"session_id": ev.get("session_id"), "transcript_path": ev.get("transcript_path"),
         "cwd": cwd, "at": time.strftime("%Y-%m-%d %H:%M:%S")}), encoding="utf-8")
    note = claim_note(cwd)
    try:  # evidence trail: one line per start, so a failed claim is diagnosable after the fact
        with (data_dir() / "hook.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} sid={sid} cwd={cwd} claimed={bool(note)}\n")
    except OSError:
        pass
    if not note:
        return None
    msg = (f"[rollover {note.get('at')}] Continue from handoff {note.get('handoff')}. "
           "Read it in full before anything else.")
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg}}


def bullets(v):
    return "\n".join(f"- {x}" for x in v) if v else "- none"


def write_handoff(d, base):
    for k in ("project", "topic", "meta_prompt", "goal"):
        if not str(d.get(k, "")).strip():
            raise ValueError(f"missing field: {k}")
    proj, topic = sanitize(d["project"]), sanitize(d["topic"])
    active, done = base / "active", base / "completed"
    active.mkdir(parents=True, exist_ok=True)
    done.mkdir(exist_ok=True)
    for old in active.glob(f"*_{proj}_*_handoff.md"):
        os.replace(old, done / old.name)
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(d.get("next_steps") or [], 1)) or "1. none"
    path = active / f"{time.strftime('%Y-%m-%d-%H%M')}_{proj}_{topic}_handoff.md"
    path.write_text(f"""---
date: {time.strftime('%Y-%m-%d %H:%M')}
project: {d['project']}
topic: {d['topic']}
status: active
source_session: {d.get('session', '')}
---

# Handoff: {d['project']} - {d['topic']}

## Meta-prompt for the next session
{d['meta_prompt'].strip()}

## Goal
{d['goal']}

## State now
- **Done (verified):**
{bullets(d.get('done_verified'))}
- **Done (unverified):**
{bullets(d.get('done_unverified'))}
- **Files that matter:**
{bullets(d.get('files'))}

## Next steps
{steps}

## Decisions and constraints
{bullets((d.get('decisions') or []) + (d.get('constraints') or []))}

## Gotchas
{bullets(d.get('gotchas'))}

## Open questions
{bullets(d.get('questions'))}
""", encoding="utf-8")
    return path


def handoff_problem(text):
    def sec(name):
        m = re.search(rf"^##\s+{name}[^\n]*\n(.*?)(?=^##\s|\Z)", text, re.S | re.M)
        return m.group(1).strip() if m else ""
    steps = [re.sub(r"^\s*(\d+\.|[-*])\s*", "", l).strip() for l in sec("Next steps").splitlines()]
    bad = [n for n, ok in (("Meta-prompt", sec("Meta-prompt")), ("Goal", sec("Goal")),
                           ("Next steps", [s for s in steps if s and s.lower() != "none"])) if not ok]
    return ", ".join(bad)


def resume_prompt(handoff):
    return (f"Rollover from the previous session. Read the handoff {handoff} in full; its 'Meta-prompt for the next "
            "session' section is your brief: show it compactly, then execute it, then continue the next steps.")


def launch_url(handoff):
    return "vscode://anthropic.claude-code/open?prompt=" + urllib.parse.quote(
        resume_prompt(handoff).replace('"', "'"), safe="")


def launch(handoff, cwd, open_url=None):
    h = Path(handoff)
    problem = handoff_problem(h.read_text(encoding="utf-8-sig"))
    if problem:
        return f"refused: empty section(s): {problem}"
    try:
        pending = time.time() - float(json.loads(note_path(cwd).read_text(encoding="utf-8")).get("ts", 0)) <= NOTE_TTL
    except (OSError, ValueError, AttributeError):
        pending = False
    if pending:  # a second launch before the first note was claimed would overwrite it and orphan the first tab
        return "refused: an unclaimed rollover note already exists for this cwd (open the pending tab first)"
    note_path(cwd).write_text(json.dumps({"handoff": str(h), "at": time.strftime("%Y-%m-%d %H:%M"),
                                          "ts": time.time()}), encoding="utf-8")
    try:
        (open_url or os.startfile)(launch_url(str(h)))
    except Exception as e:
        note_path(cwd).unlink(missing_ok=True)
        return f"refused: could not open VS Code ({e})"
    return None


def session_cwd():
    """cwd the current session started in (from the hook record), else the process cwd. A new tab opens there,
    so the note must be keyed by it, not by wherever a shell command happened to cd."""
    try:
        r = json.loads((data_dir() / "sessions" / f"{sanitize(os.environ.get('CLAUDE_CODE_SESSION_ID', ''))}.json")
                       .read_text(encoding="utf-8"))
        return r["cwd"]
    except (OSError, ValueError, KeyError, RuntimeError):
        return os.getcwd()


def main(argv):
    argv = list(argv)
    if "--data-dir" in argv:  # shell-neutral way to pass the plugin data dir (skills run in Bash or PowerShell)
        i = argv.index("--data-dir")
        if i + 1 < len(argv) and argv[i + 1].strip():
            os.environ["CLAUDE_PLUGIN_DATA"] = argv[i + 1]
        del argv[i:i + 2]
    cmd, args = (argv[1] if len(argv) > 1 else ""), argv[2:]
    if cmd == "session-start":
        try:
            out = session_start(sys.stdin.read())
            if out:
                print(json.dumps(out))
        except Exception:
            pass
        return 0
    try:
        if cmd == "handoff":
            print(write_handoff(json.loads(Path(args[0]).read_text(encoding="utf-8-sig")), data_dir() / "handoffs"))
        elif cmd == "launch":
            err = launch(args[0], session_cwd())
            if err:
                print(err)
                return 2
            print("opened new Claude Code tab in VS Code (press Enter there)")
        elif cmd == "current":
            sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
            print(sid, find_transcript(sid) or "")
        else:
            print(__doc__)
            return 1 if cmd else 0
    except Exception as e:
        print(f"rollover: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
