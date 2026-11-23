"""Offline regression tests. Never launch Codex, contact Core, or spend tokens."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("bridge", Path(__file__).with_name("codex_bridge.py"))
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.project = self.base / "project with spaces"
        self.project.mkdir()
        self.sessions = self.base / "sessions"
        self.sessions.mkdir()
        self.brief = self.base / "brief.md"
        self.brief.write_text("实现任务；不要执行任何真实外部进程")
        self.calls = []
        self.call_options = []
        self.t = {"address": "t99", "created_ms": 123, "state": "live", "turn": 2,
                  "labels": {}, "foreground": {"argv": ["/bin/codex", "--no-daemon"]},
                  "status": {"app": "codex", "state": "idle"}}
        self.send_error = False
        self.auto_complete = True
        self.visible = True
        self.wait_result = {"ended": False, "reason": "timeout", "status": "working"}
        for name, value in (("INDEX_ROOT", self.base / "index"), ("SESSIONS", self.sessions)):
            p = patch.object(b, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(b, "call", self.call)
        p.start()
        self.addCleanup(p.stop)

    def call(self, argv, **kwargs):
        argv = [str(x) for x in argv]
        self.calls.append(argv)
        self.call_options.append(dict(kwargs))
        if argv[0] == "git":
            raise b.BridgeError("not a repo")
        if argv[:3] == [b.HC, "server", "status"]:
            return {"core": {"id": "core-test"}}
        if argv[:2] == [b.HC, "run"]:
            binding = next(x.split("=", 1)[1] for x in argv if x.startswith("agy.binding="))
            self.t["labels"]["agy.binding"] = binding
            return dict(self.t)
        if argv[:2] == [b.HC, "get"]:
            return dict(self.t)
        if argv[:2] == [b.APP, "ls"]:
            return {"spaces": [{"id": b.DEFAULT_SPACE_ID, "name": b.SPACE_NAME,
                                "tabs": [{"terminals": [{"terminal": "t99"}] if self.visible else []}]}]}
        if argv[:2] == [b.APP, "do"]:
            return {}
        if argv[:2] == [b.HC, "label"]:
            return ""
        if argv[:2] == [b.HC, "send"]:
            if self.send_error:
                raise b.BridgeError("timeout after possible delivery")
            st = b.load(self.project)
            if self.auto_complete:
                self.write_rollout(st["pending"]["marker"], st.get("thread_id") or "new-thread")
            else:
                self.t["status"]["state"] = "working"
            return {"started": True, "turn": 3}
        if argv[:2] == [b.HC, "wait"]:
            return self.wait_result
        if argv[:2] == [b.HC, "read"]:
            return "screen snapshot, NOT a verified final response"
        self.fail("Unexpected command: %r" % argv)

    def write_rollout(self, marker, thread="new-thread", complete=True, intervening=False):
        events = [
            {"type": "session_meta", "payload": {"id": thread}},
            {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "STALE"}},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
                "content": [{"type": "input_text", "text": marker}]}},
            {"type": "event_msg", "payload": {"type": "token_count", "info": {
                "last_token_usage": {"input_tokens": 10}, "model_context_window": 100}}},
        ]
        if intervening:
            events.append({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"text": "another task"}]}})
        if complete:
            events.append({"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "STATUS: done\n验证: mocked"}})
        (self.sessions / (thread + ".jsonl")).write_text("\n".join(json.dumps(e) for e in events))

    def invoke(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = b.main(list(args))
        return code, output.getvalue()

    def run_task(self, *args):
        return self.invoke("run", "--dir", str(self.project), "--prompt-file", str(self.brief), "--timeout", "0", *args)

    def bound(self):
        state = {"project_dir": str(self.project), "thread_id": "existing-thread", "terminal": "t99",
                 "terminal_created_ms": 123, "core_id": "core-test", "binding": "owned", "history": [],
                 "sandbox": "workspace-write", "model": b.MODEL, "effort": b.EFFORT}
        self.t["labels"]["agy.binding"] = "owned"
        b.save(self.project, state)
        return state

    def sends(self):
        return [c for c in self.calls if c[:2] == [b.HC, "send"]]

    def test_status_does_not_create_state(self):
        code, out = self.invoke("status", "--dir", str(self.project))
        self.assertEqual(code, 0)
        self.assertIn("NO_SESSION", out)
        self.assertFalse((self.project / ".agy-codex").exists())

    def test_new_requires_consent_flag(self):
        self.assertEqual(self.run_task()[0], 3)
        self.assertFalse(self.sends())

    def test_new_visible_interactive_and_correlated_result(self):
        code, out = self.run_task("--new")
        self.assertEqual(code, 0, out)
        state = b.load(self.project)
        self.assertEqual(state["thread_id"], "new-thread")
        self.assertNotIn("pending", state)
        self.assertEqual(state["ctx_pct"], 10)
        launch = next(c for c in self.calls if c[:2] == [b.HC, "run"])
        self.assertIn("--no-daemon", launch)
        self.assertIn("--no-parent", launch)
        self.assertNotIn("exec", launch)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", launch)
        self.assertIn("STATUS: done", Path(state["last_result"]).read_text())
        self.assertNotIn("STALE", Path(state["last_result"]).read_text())

    def test_legacy_thread_resumed_by_exact_id(self):
        b.save(self.project, {"project_dir": str(self.project), "thread_id": "legacy-id", "turns": 8, "history": []})
        code, out = self.run_task()
        self.assertEqual(code, 0, out)
        launch = next(c for c in self.calls if c[:2] == [b.HC, "run"])
        self.assertEqual(launch[-2:], ["resume", "legacy-id"])
        self.assertEqual(b.load(self.project)["turns"], 9)

    def test_reuse_does_not_spawn(self):
        self.bound()
        self.assertEqual(self.run_task()[0], 0)
        self.assertFalse(any(c[:2] == [b.HC, "run"] for c in self.calls))

    def test_timeout_collect_never_resends(self):
        self.bound()
        self.auto_complete = False
        self.assertEqual(self.run_task()[0], 6)
        self.assertEqual(self.run_task()[0], 4)
        self.assertEqual(len(self.sends()), 1)
        st = b.load(self.project)
        self.write_rollout(st["pending"]["marker"], "existing-thread")
        self.t["status"]["state"] = "done"
        code, out = self.invoke("collect", "--dir", str(self.project), "--timeout", "0")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.sends()), 1)

    def waits(self):
        return [(argv, options) for argv, options in zip(self.calls, self.call_options)
                if argv[:2] == [b.HC, "wait"]]

    def assert_wait_budget(self, seconds, previous_count):
        waits = self.waits()
        self.assertEqual(len(waits), previous_count + int(seconds > 0))
        if seconds:
            self.assertEqual(waits[-1][0], [b.HC, "wait", "t99", "--timeout", str(seconds), "--json"])
            self.assertEqual(waits[-1][1]["timeout"], seconds + 15)

    def test_default_wait_is_1800_for_run_and_collect_without_resending(self):
        self.bound()
        self.auto_complete = False
        args = ("run", "--dir", str(self.project), "--prompt-file", str(self.brief))
        self.assertEqual(self.invoke(*args)[0], 6)
        self.assert_wait_budget(1800, 0)
        pending = b.load(self.project)["pending"]
        self.assertEqual(self.invoke(*args)[0], 4)
        self.assertEqual(len(self.waits()), 1)
        self.assertEqual(self.invoke("collect", "--dir", str(self.project))[0], 6)
        self.assert_wait_budget(1800, 1)
        self.assertEqual(b.load(self.project)["pending"], pending)
        self.assertEqual(len(self.sends()), 1)
        self.write_rollout(pending["marker"], "existing-thread")
        self.t["status"]["state"] = "done"
        self.wait_result = {"ended": True, "reason": "done", "status": "done"}
        code, out = self.invoke("collect", "--dir", str(self.project))
        self.assertEqual(code, 0, out)
        self.assert_wait_budget(1800, 2)
        self.assertNotIn("pending", b.load(self.project))
        self.assertEqual(len(self.sends()), 1)

    def test_run_timeout_overrides_and_zero_skip_wait(self):
        self.bound()
        for seconds in (0, 1, 1200, 3600):
            with self.subTest(seconds=seconds):
                count = len(self.waits())
                code, out = self.run_task("--timeout", str(seconds))
                self.assertEqual(code, 0, out)
                self.assert_wait_budget(seconds, count)

    def test_collect_timeout_overrides_do_not_resend(self):
        self.bound()
        self.auto_complete = False
        self.assertEqual(self.run_task()[0], 6)
        pending = b.load(self.project)["pending"]
        for seconds in (0, 1, 1200, 3600):
            with self.subTest(seconds=seconds):
                count = len(self.waits())
                self.assertEqual(self.invoke("collect", "--dir", str(self.project), "--timeout", str(seconds))[0], 6)
                self.assert_wait_budget(seconds, count)
                self.assertEqual(b.load(self.project)["pending"], pending)
                self.assertEqual(len(self.sends()), 1)

    def test_invalid_timeout_has_no_side_effects(self):
        for command in ("run", "collect"):
            for seconds in (-1, 3601):
                with self.subTest(command=command, seconds=seconds):
                    args = [command, "--dir", str(self.project), "--timeout", str(seconds)]
                    if command == "run":
                        args += ["--prompt-file", str(self.brief)]
                    code, out = self.invoke(*args)
                    self.assertEqual(code, 2)
                    self.assertIn("0..3600 seconds", out)
                    self.assertFalse(self.calls)
                    self.assertFalse((self.project / ".agy-codex").exists())

    def test_timeout_help_shows_default_and_limit(self):
        for command in ("run", "collect"):
            with self.subTest(command=command):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    with self.assertRaises(SystemExit) as raised:
                        b.main([command, "--help"])
                self.assertEqual(raised.exception.code, 0)
                self.assertIn("1800", output.getvalue())
                self.assertIn("3600", output.getvalue())
                self.assertFalse(self.calls)

    def test_ambiguous_send_retains_pending(self):
        self.bound()
        self.send_error = True
        self.assertEqual(self.run_task()[0], 5)
        self.assertEqual(b.load(self.project)["pending"]["phase"], "sending")
        self.assertEqual(self.run_task()[0], 4)
        self.assertEqual(len(self.sends()), 1)

    def test_shell_recovery_cannot_receive_prompt(self):
        self.bound()
        self.t["foreground"]["argv"] = ["/bin/zsh", "-l"]
        self.assertEqual(self.run_task()[0], 6)
        self.assertFalse(self.sends())

    def test_blocked_cannot_receive_prompt(self):
        self.bound()
        self.t["status"]["state"] = "blocked"
        self.assertEqual(self.run_task()[0], 6)
        self.assertFalse(self.sends())

    def test_working_cannot_receive_prompt(self):
        self.bound()
        self.t["status"]["state"] = "working"
        self.assertEqual(self.run_task()[0], 4)
        self.assertFalse(self.sends())

    def test_wrong_core_or_identity_cannot_receive_prompt(self):
        state = self.bound()
        state["core_id"] = "other-core"
        b.save(self.project, state)
        self.assertEqual(self.run_task()[0], 5)
        self.assertFalse(self.sends())
        state["core_id"] = "core-test"
        state["terminal_created_ms"] = 456
        b.save(self.project, state)
        self.assertEqual(self.run_task()[0], 5)
        self.assertFalse(self.sends())

    def test_wrong_ownership_cannot_receive_prompt(self):
        self.bound()
        self.t["labels"]["agy.binding"] = "someone-else"
        self.assertEqual(self.run_task()[0], 5)
        self.assertFalse(self.sends())

    def test_no_desktop_visibility_no_dispatch(self):
        self.visible = False
        self.assertEqual(self.run_task("--new")[0], 6)
        self.assertEqual(b.load(self.project)["terminal"], "t99")
        self.assertFalse(self.sends())

    def test_policy_change_requires_explicit_restart(self):
        self.bound()
        self.assertEqual(self.run_task("--sandbox", "read-only")[0], 2)
        self.assertFalse(self.sends())

    def test_unrelated_final_is_not_success(self):
        self.bound()
        self.auto_complete = False
        self.run_task()
        self.write_rollout("some-other-marker", "existing-thread")
        self.t["status"]["state"] = "done"
        self.assertEqual(self.invoke("collect", "--dir", str(self.project), "--timeout", "0")[0], 6)
        self.assertIn("pending", b.load(self.project))

    def test_intervening_user_task_not_attributed(self):
        self.bound()
        self.auto_complete = False
        self.run_task()
        st = b.load(self.project)
        self.write_rollout(st["pending"]["marker"], "existing-thread", intervening=True)
        self.t["status"]["state"] = "done"
        self.assertEqual(self.invoke("collect", "--dir", str(self.project), "--timeout", "0")[0], 6)

    def test_legacy_lock_is_respected(self):
        local = b.prepare(self.project)
        (local / "runs/.lock").write_text("legacy process")
        self.assertEqual(self.run_task("--new")[0], 4)
        self.assertFalse(self.sends())

    def test_os_lock_is_respected(self):
        with b.locked(self.project):
            self.assertEqual(self.run_task("--new")[0], 4)
        self.assertFalse(self.sends())

    def test_manual_resolution_does_not_send(self):
        self.bound()
        self.auto_complete = False
        self.run_task()
        self.assertEqual(self.invoke("resolve", "--dir", str(self.project), "--note", "verified manually")[0], 4)
        self.t["status"]["state"] = "done"
        self.assertEqual(self.invoke("resolve", "--dir", str(self.project), "--note", "user approved after inspection")[0], 0)
        self.assertNotIn("pending", b.load(self.project))
        self.assertEqual(len(self.sends()), 1)

    def test_exited_pending_can_be_inspected_and_manually_resolved(self):
        self.bound()
        self.auto_complete = False
        self.run_task()
        self.t["state"] = "finished"
        self.assertEqual(self.invoke("collect", "--dir", str(self.project), "--timeout", "0")[0], 6)
        self.assertEqual(self.invoke("resolve", "--dir", str(self.project), "--note", "user confirmed interrupted task")[0], 0)
        self.assertNotIn("pending", b.load(self.project))
        self.assertEqual(len(self.sends()), 1)

    def test_archive_keeps_terminal_and_history(self):
        self.bound()
        self.assertEqual(self.invoke("archive", "--dir", str(self.project))[0], 0)
        state = b.load(self.project)
        self.assertIsNone(state["thread_id"])
        self.assertEqual(state["history"][0]["terminal"], "t99")
        self.assertFalse(any("kill" in c or "rm" in c for c in self.calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
