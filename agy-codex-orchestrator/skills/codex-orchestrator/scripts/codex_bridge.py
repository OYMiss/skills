#!/usr/bin/env python3
"""AGY -> visible interactive Codex, through herdr-core. Python 3.9+, stdlib.

No subagents, no codex exec, no shell interpolation, no automatic resend.
A pending dispatch survives timeouts/crashes; collect continues without sending.
Legacy thread bindings are resumed by explicit ID. New threads require --new.
"""
import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

SKILL = Path(__file__).resolve().parents[1]
INDEX_ROOT = Path(os.environ.get("AGY_CODEX_HOME", str(Path.home() / ".agy-codex")))
SESSIONS = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "sessions"
HC = os.environ.get("AGY_CODEX_HC", "hc")
APP = os.environ.get("AGY_CODEX_APP", "herdr-app")
MODEL = "mlsys/gpt-6-astra"
EFFORT = "xhigh"
DEFAULT_PROVIDER = "mlsys"
DEFAULT_TIMEOUT = 1800
MAX_TIMEOUT = 3600


class BridgeError(Exception):
    def __init__(self, message, code=5):
        super().__init__(message)
        self.code = code


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def call(argv, timeout=30, as_json=True):
    try:
        p = subprocess.run([str(x) for x in argv], text=True, capture_output=True,
                           timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise BridgeError("Command unavailable/timed out; do NOT resend automatically: %s" % e)
    if p.returncode:
        raise BridgeError("Command failed (%s): %s" % (p.returncode, (p.stderr or p.stdout)[-2500:]))
    if not as_json:
        return p.stdout
    try:
        result = json.loads(p.stdout)
    except ValueError:
        raise BridgeError("Invalid JSON response; inspect logs before any retry")
    if isinstance(result, dict) and result.get("error"):
        raise BridgeError(str(result["error"]))
    return result


def root(directory):
    path = Path(directory or os.getcwd()).expanduser().resolve()
    if not path.is_dir():
        raise BridgeError("Project directory does not exist: %s" % path, 2)
    try:
        result = call(["git", "-C", path, "rev-parse", "--show-toplevel"], as_json=False)
        return Path(result.strip()).resolve()
    except BridgeError:
        return path


def read_json(path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def load(project):
    return read_json(project / ".agy-codex/state.json", {
        "project_dir": str(project), "thread_id": None, "history": []})


def save(project, state):
    state["project_dir"] = str(project)
    atomic_json(project / ".agy-codex/state.json", state)
    try:
        INDEX_ROOT.mkdir(parents=True, exist_ok=True)
        with (INDEX_ROOT / "index.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            index = read_json(INDEX_ROOT / "index.json", {})
            index[str(project)] = {k: state.get(k) for k in (
                "thread_id", "terminal", "title", "turns", "ctx_pct", "last_run_at", "transport")}
            atomic_json(INDEX_ROOT / "index.json", index)
    except (OSError, ValueError) as e:
        print("WARNING: index update failed: %s" % e, file=sys.stderr)


def prepare(project):
    local = project / ".agy-codex"
    (local / "briefs").mkdir(parents=True, exist_ok=True)
    (local / "runs").mkdir(exist_ok=True)
    try:
        path = Path(call(["git", "-C", project, "rev-parse", "--git-path", "info/exclude"], as_json=False).strip())
        if not path.is_absolute():
            path = project / path
        text = path.read_text() if path.exists() else ""
        if "/.agy-codex/" not in text.splitlines():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as f:
                f.write(("\n" if text and not text.endswith("\n") else "") + "/.agy-codex/\n")
    except (BridgeError, OSError):
        pass
    return local


@contextlib.contextmanager
def locked(project):
    local = prepare(project)
    # Do not delete the old bridge's lock: an old AGY may still be executing it.
    if (local / "runs/.lock").exists():
        raise BridgeError("BUSY: legacy bridge lock exists; inspect its process before migration", 4)
    with (local / "bridge.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BridgeError("BUSY: another bridge command owns this project", 4)
        yield


def core_id():
    return call([HC, "server", "status", "--json"])["core"]["id"]


def terminal(state, allow_finished=False):
    if not state.get("terminal"):
        return None
    if state.get("core_id") != core_id():
        raise BridgeError("Core identity changed; refuse to reuse a possibly recycled terminal address")
    t = call([HC, "get", state["terminal"], "--json"])
    if t.get("created_ms") != state.get("terminal_created_ms"):
        raise BridgeError("Terminal identity changed; refuse to send")
    if t.get("labels", {}).get("agy.binding") != state.get("binding"):
        raise BridgeError("Terminal ownership label mismatch; refuse to send")
    if t.get("state") != "live" and not allow_finished:
        raise BridgeError("Bound terminal finished. Inspect it; use reopen to resume its known thread")
    return t


def status_word(t):
    return (t.get("status") or {}).get("state")


def require_codex(t):
    # A kept terminal may now be a shell; the old status label is not enough.
    foreground = t.get("foreground") or {}
    argv = foreground.get("argv") or []
    if not argv or Path(argv[0]).name not in ("codex", "codex.exe"):
        raise BridgeError("Foreground is not Codex (possibly shell/recovery/startup). Inspect the pane; no text sent", 6)
    if (t.get("status") or {}).get("app") != "codex":
        raise BridgeError("Codex readiness has not been reported; inspect the pane", 6)
    if status_word(t) not in ("idle", "done"):
        raise BridgeError("Codex is %s; no task sent. Never bypass approval dialogs" % status_word(t), 4 if status_word(t) == "working" else 6)


SPACE_NAME = os.environ.get("AGY_CODEX_SPACE", "agy-subagents")
DEFAULT_SPACE_ID = "sp_agy_subagents"


def show(state):
    """Give only our bound terminal a visible tab in the dedicated agy-subagents space."""
    term = state["terminal"]
    layout = call([APP, "ls"])
    target_space = next(
        (s for s in layout.get("spaces", [])
         if not s.get("machine") and (s.get("name") == SPACE_NAME or s.get("id") == DEFAULT_SPACE_ID)),
        None,
    )
    space_id = target_space["id"] if target_space else DEFAULT_SPACE_ID
    in_other_space = any(
        t.get("terminal") == term
        for s in layout.get("spaces", []) if s.get("id") != space_id
        for tab in s.get("tabs", []) for t in tab.get("terminals", [])
    )
    if in_other_space:
        call([APP, "do", "terminal.park", json.dumps({"terminal": term})])
        for _ in range(15):
            time.sleep(0.2)
            cur = call([APP, "ls"])
            still_there = any(
                t.get("terminal") == term
                for s in cur.get("spaces", []) if s.get("id") != space_id
                for tab in s.get("tabs", []) for t in tab.get("terminals", [])
            )
            if not still_there:
                break
    already_in_target = any(
        t.get("terminal") == term
        for s in layout.get("spaces", []) if s.get("id") == space_id
        for tab in s.get("tabs", []) for t in tab.get("terminals", [])
    )
    if not already_in_target:
        call([HC, "label", term, "herdr.space=" + space_id], as_json=False)
    visible = False
    for _ in range(20):
        layout = call([APP, "ls"])
        space_obj = next((s for s in layout.get("spaces", []) if s.get("id") == space_id), None)
        if space_obj and any(t.get("terminal") == term
                             for tab in space_obj.get("tabs", [])
                             for t in tab.get("terminals", [])):
            if space_obj.get("name") != SPACE_NAME:
                call([APP, "do", "space.rename", json.dumps({"id": space_id, "name": SPACE_NAME})])
            visible = True
            break
        time.sleep(0.2)
    if not visible:
        raise BridgeError("Terminal exists but desktop visibility in %s was not confirmed; do not dispatch yet" % SPACE_NAME, 6)
    state["visible"] = True


def model_identity(model):
    provider, separator, name = model.partition("/")
    return (provider, name) if separator else (DEFAULT_PROVIDER, model)


def launch(project, state, sandbox, model, effort):
    # Check the window first; never silently fall back to hidden exec mode.
    call([APP, "ls"])
    identity = core_id()
    binding = uuid.uuid4().hex
    name = "agy-" + hashlib.sha256(str(project).encode()).hexdigest()[:8] + "-" + binding[:6]
    sandbox_args = (["--approve-for-me"] if sandbox == "workspace-write"
                    else ["-s", sandbox, "-a", "on-request"])
    provider, model_name = model_identity(model)
    argv = ["codex", "--no-daemon", "-C", str(project), *sandbox_args,
            "-m", model_name, "-c", "model_provider=" + json.dumps(provider),
            "-c", 'model_reasoning_effort="%s"' % effort]
    if state.get("thread_id"):
        argv += ["resume", state["thread_id"]]
    # Launch WITHOUT a task. Readiness and visibility are checked before any send.
    t = call([HC, "run", "--bg", "--no-parent", "--name", name, "--cwd", project,
              "--label", "agy.binding=" + binding, "--label", "agy.project=" + str(project),
              "--", *argv], timeout=90)
    info = t if "created_ms" in t else call([HC, "get", t["address"], "--json"])
    state.update(terminal=t["address"], terminal_created_ms=info["created_ms"],
                 core_id=identity, binding=binding, transport="hc", sandbox=sandbox,
                 model=provider + "/" + model_name, effort=effort,
                 preamble_sent=False, visible=False)
    save(project, state)  # Persist before UI/wait, so a partial failure cannot spawn duplicates.
    show(state)
    save(project, state)
    call([HC, "wait", state["terminal"], "--timeout", "15", "--json"], timeout=25)
    require_codex(terminal(state))


def summary(state):
    pct = state.get("ctx_pct")
    return {
        "project": state.get("project_dir"), "session": state.get("thread_id"),
        "terminal": state.get("terminal"), "title": state.get("title"),
        "turns": state.get("turns", 0), "context_pct_last_observed": pct,
        "context_observed_at": state.get("context_observed_at"),
        "advice": "NO_SESSION" if not (state.get("thread_id") or state.get("terminal")) else
                  "SUGGEST_NEW_SESSION" if (pct is not None and pct >= 60) or state.get("turns", 0) >= 30 else "CONTINUE",
        "pending": state.get("pending"),
        "briefs_dir": str(Path(state["project_dir"]) / ".agy-codex/briefs"),
    }


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)


def transcript(state, pending):
    """Only accept task_complete AFTER this run's unique marker in a user message.

    Rollouts are an optional, version-dependent local source; failure to find one
    is NOT task success. Screen output is kept for manual inspection instead.
    """
    known = state.get("thread_id")
    candidates = []
    cached = state.get("rollout")
    if cached and Path(cached).is_file():
        candidates.append(Path(cached))
    if SESSIONS.exists():
        pattern = "*%s*.jsonl" % known if known else "*.jsonl"
        candidates += [p for p in SESSIONS.rglob(pattern) if p not in candidates
                       and p.stat().st_mtime >= pending["started_epoch"] - 5]
    matches = []
    for path in candidates:
        thread = None
        matched = False
        complete = None
        ctx = None
        with path.open(errors="replace") as f:
            for line in f:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                p = event.get("payload") or {}
                if event.get("type") == "session_meta":
                    if (p.get("parent_thread_id")
                            or p.get("thread_source") == "guardian_review"
                            or isinstance(p.get("source"), dict)):
                        break
                    thread = p.get("id") or p.get("session_id")
                if (event.get("type") == "response_item" and p.get("type") == "message"
                        and p.get("role") == "user"):
                    text = "\n".join(c.get("text", "") for c in p.get("content", []) if isinstance(c, dict))
                    if pending["marker"] in text:
                        matched = True
                    elif matched:
                        # A human started another task; do not attribute its result to this dispatch.
                        break
                if matched and event.get("type") == "event_msg":
                    if p.get("type") == "token_count":
                        ctx = p.get("info") or {}
                    if p.get("type") == "task_complete":
                        complete = p.get("last_agent_message")
                        break
        if matched and thread and (not known or thread == known):
            matches.append((thread, str(path), complete, ctx))
    if len(matches) > 1:
        raise BridgeError("Multiple rollouts contain the dispatch marker; cannot safely identify the result", 6)
    return matches[0] if matches else None


def collect(project, state, seconds):
    pending = state.get("pending")
    if not pending:
        raise BridgeError("No pending dispatch to collect", 2)
    t = terminal(state, allow_finished=True)
    wait = None
    if seconds > 0 and t.get("state") == "live":
        wait = call([HC, "wait", state["terminal"], "--timeout", str(seconds), "--json"], timeout=seconds + 15)
        t = terminal(state, allow_finished=True)
    found = transcript(state, pending)
    if found:
        thread, rollout, message, ctx = found
        state.update(thread_id=thread, rollout=rollout)
        if ctx:
            tokens = (ctx.get("last_token_usage") or {}).get("input_tokens")
            window = ctx.get("model_context_window")
            if tokens is not None and window:
                state.update(ctx_tokens=tokens, ctx_window=window, ctx_pct=100 * tokens / window,
                             context_observed_at=now())
        if message is not None and status_word(t) in ("idle", "done"):
            last = Path(pending["run_dir"]) / "last.md"
            last.write_text(message)
            state.update(turns=state.get("turns", 0) + 1, last_run_at=now(), preamble_sent=True,
                         last_result=str(last))
            state.pop("pending")
            save(project, state)
            atomic_json(Path(pending["run_dir"]) / "result.json", {"run": "completed", "wait": wait, "last": str(last)})
            # This is a completed TURN, not a claim the task or tests succeeded.
            emit({"run": "completed", "codex_status": status_word(t), "last": str(last),
                  "summary": message[:4000], "summary_truncated": len(message) > 4000,
                  "session": summary(state)})
            return 0
    screen = Path(pending["run_dir"]) / "screen.txt"
    screen.write_text(call([HC, "read", state["terminal"], "--lines", "160"], as_json=False))
    save(project, state)
    emit({"run": "pending", "codex_status": status_word(t), "wait": wait,
          "screen": str(screen), "terminal": state["terminal"],
          "next": "Inspect if blocked/not_started/unknown. Otherwise collect again; NEVER resend this brief.",
          "note": "Missing correlated final message is not success (rollout format may differ)."})
    return 6


def cmd_run(project, a):
    with locked(project):
        state = load(project)
        if state.get("pending"):
            raise BridgeError("BUSY: unresolved dispatch; use collect, not run (no duplicate send)", 4)
        brief = Path(a.prompt_file).expanduser().resolve()
        text = brief.read_text().strip()
        if not text:
            raise BridgeError("Empty brief", 2)
        if a.handoff_file and not a.new:
            raise BridgeError("--handoff-file requires --new", 2)
        if a.new:
            # Preserve old terminals and old state; never kill/close somebody's work.
            if state.get("terminal"):
                t = terminal(state, allow_finished=True)
                if t.get("state") == "live":
                    require_codex(t)
            history = state.get("history", [])
            history.append({k: v for k, v in state.items() if k != "history"})
            state = {"project_dir": str(project), "history": history, "thread_id": None,
                     "title": a.title or project.name, "created_at": now(), "turns": 0}
        if not (state.get("thread_id") or state.get("terminal")) and not a.new:
            raise BridgeError("NO_SESSION: ask user before run --new", 3)
        sandbox = a.sandbox or state.get("sandbox", "workspace-write")
        model = a.model or state.get("model", MODEL)
        effort = a.effort or state.get("effort", EFFORT)
        if not state.get("terminal"):
            launch(project, state, sandbox, model, effort)
        else:
            for k, v in (("sandbox", sandbox), ("model", model), ("effort", effort)):
                previous = state.get(k)
                if k == "model" and previous is not None:
                    # Bare model names in legacy state used the default provider.
                    previous, v = model_identity(previous), model_identity(v)
                if previous != v:
                    raise BridgeError("Live session %s cannot silently change; use a separately approved new session" % k, 2)
            require_codex(terminal(state))
            show(state)
        marker = "AGY_RUN_" + uuid.uuid4().hex
        rd = project / ".agy-codex/runs" / (dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + marker[-8:])
        rd.mkdir()
        parts = ["[%s]" % marker]
        if not state.get("preamble_sent"):
            parts.append((SKILL / "resources/codex_session_preamble.md").read_text())
        if a.handoff_file:
            parts.append("## 交接摘要\n" + Path(a.handoff_file).expanduser().read_text())
        parts.append("## 本轮任务\n" + text)
        prompt = "\n\n".join(parts)
        (rd / "prompt.md").write_text(prompt)
        shutil.copyfile(brief, rd / "brief.md")
        state["pending"] = {"marker": marker, "run_dir": str(rd), "started_epoch": time.time(),
                            "phase": "sending", "brief": str(brief)}
        save(project, state)  # Write-ahead: send failure/timeout is ambiguous, NEVER retry automatically.
        sent = call([HC, "send", state["terminal"], prompt, "--json"], timeout=60)
        atomic_json(rd / "send.json", sent)
        state["pending"].update(phase="sent", receipt=sent)
        save(project, state)
        return collect(project, state, a.timeout)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "collect", "show", "archive", "reopen", "resolve"):
        p = sub.add_parser(name)
        p.add_argument("--dir")
        if name == "collect":
            p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                           help=f"Wait budget in seconds (default: %(default)s; 0 skips waiting; max: {MAX_TIMEOUT})")
        if name == "resolve":
            p.add_argument("--note", required=True, help="User-approved manual resolution after inspecting an ambiguous run")
    sub.add_parser("list")
    p = sub.add_parser("run")
    p.add_argument("--dir")
    p.add_argument("--prompt-file", required=True)
    p.add_argument("--new", action="store_true", help="Only after user consents")
    p.add_argument("--title")
    p.add_argument("--handoff-file")
    p.add_argument("--sandbox", choices=("read-only", "workspace-write"))
    p.add_argument("--model")
    p.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"))
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                   help=f"Wait budget in seconds (default: %(default)s; 0 skips waiting; max: {MAX_TIMEOUT})")
    a = parser.parse_args(argv)
    try:
        if hasattr(a, "timeout") and not 0 <= a.timeout <= MAX_TIMEOUT:
            raise BridgeError(f"--timeout must be 0..{MAX_TIMEOUT} seconds", 2)
        if a.command == "list":
            emit(read_json(INDEX_ROOT / "index.json", {}))
            return 0
        project = root(a.dir)
        if a.command == "status":
            state = load(project)
            result = summary(state)
            if state.get("terminal"):
                try:
                    result["live"] = terminal(state)
                except BridgeError as e:
                    result["live_error"] = str(e)
            emit(result)
            return 0
        if a.command == "run":
            return cmd_run(project, a)
        with locked(project):
            state = load(project)
            if a.command == "collect":
                return collect(project, state, a.timeout)
            if a.command == "show":
                if not terminal(state):
                    raise BridgeError("No bound terminal; run will resume an existing thread", 3)
                show(state)
            elif a.command == "resolve":
                if not state.get("pending"):
                    raise BridgeError("No pending dispatch", 2)
                t = terminal(state, allow_finished=True)
                if t.get("state") == "live":
                    require_codex(t)
                pending = state.pop("pending")
                atomic_json(Path(pending["run_dir"]) / "manual-resolution.json", {"at": now(), "note": a.note})
            elif a.command == "archive":
                if state.get("pending"):
                    raise BridgeError("Pending task: collect/resolve before unbinding", 4)
                if state.get("terminal"):
                    t = terminal(state, allow_finished=True)
                    if t.get("state") == "live":
                        require_codex(t)
                history = state.get("history", [])
                history.append({k: v for k, v in state.items() if k != "history"})
                state = {"project_dir": str(project), "thread_id": None, "history": history}
            elif a.command == "reopen":
                if state.get("pending"):
                    raise BridgeError("Pending task: inspect and resolve before reopening", 4)
                if not state.get("thread_id"):
                    raise BridgeError("No known thread ID; cannot safely resume. Do not guess --last", 3)
                if state.get("terminal"):
                    # Even a live shell is not permission to replace a session silently.
                    t = terminal(state, allow_finished=True)
                    if t.get("state") == "live":
                        raise BridgeError("Old terminal is still live; inspect it, do not open a duplicate", 4)
                launch(project, state, state.get("sandbox", "workspace-write"),
                       state.get("model", MODEL), state.get("effort", EFFORT))
            save(project, state)
            emit(summary(state))
        return 0
    except (BridgeError, OSError, ValueError, KeyError) as e:
        emit({"run": "error", "message": str(e),
              "hint": "Inspect status/pane. Sending may have succeeded; never blindly rerun run."})
        return e.code if isinstance(e, BridgeError) else 5


if __name__ == "__main__":
    sys.exit(main())
