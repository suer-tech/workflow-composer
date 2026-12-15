import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from wf_composer.codex import _parse, _session_context, _windows_sandbox_options, run_codex


def stream(*events):
    return "\n".join(map(json.dumps, events))


class TestCodexExecution(unittest.TestCase):
    @patch("wf_composer.codex._windows_sandbox_options",return_value=[])
    @patch("wf_composer.codex.subprocess.Popen")
    def test_explicit_cli_default_and_reasoning(self, popen, probe):
        process = popen.return_value
        process.returncode = 0
        process.communicate.return_value = (b'{"type":"turn.completed"}', b'')
        run_codex(workspace=".",prompt="Task",model="cli/default",cli_path="test-codex",
                  parameters={"thinking":"high","timeout":8})
        argv = popen.call_args.args[0]
        self.assertNotIn("--model",argv)
        self.assertEqual(argv[-3:],["-c",'model_reasoning_effort="high"',"-"])
        process.communicate.assert_called_once_with(b"Task",timeout=8)

    def test_only_matching_exec_journal_instructions(self):
        session = str(uuid4())
        with tempfile.TemporaryDirectory() as root, patch("wf_composer.codex.os.environ",{"CODEX_HOME":root}):
            workspace = Path(root).resolve()
            folder = workspace/"sessions"/"2026"/"01"/"25"
            folder.mkdir(parents=True)
            journal = folder/f"rollout-test-{session}.jsonl"
            def message(role,text):
                return dict(type="response_item",payload=dict(type="message",role=role,content=[dict(type="input_text",text=text)]))
            meta = dict(id=session,cwd=str(workspace),source="exec",base_instructions=dict(text="Base"))
            journal.write_text(stream(dict(type="session_meta",payload=meta),
                dict(type="turn_context",payload=dict(model="test",effort="low")),
                message("developer","Rules"),message("assistant","Private"),
                message("user","Task")),encoding="utf-8")
            self.assertIsNone(_session_context(workspace,session,"Other"))
            self.assertIsNone(_session_context(folder,session,"Task"))
            self.assertEqual(_session_context(workspace,session,"Task"),
                dict(blocks=[dict(role="system",text="Base"),dict(role="developer",text="Rules")],
                     model="test",effort="low"))
            def usage(n):
                return dict(type="event_msg",payload=dict(type="token_count",info=dict(
                    model_context_window=200000,last_token_usage=dict(input_tokens=n,cached_input_tokens=20,
                    output_tokens=5,other="private"), total_token_usage=dict(input_tokens=900))))
            with journal.open("a",encoding="utf-8") as log:
                log.write("\n"+stream(usage(100),usage(300)))
            info = _session_context(workspace,session,"Task")
            self.assertEqual(info["context_window"],200000)
            self.assertEqual(info["usage"],dict(input_tokens=300,cached_input_tokens=20,output_tokens=5))
            with journal.open("a",encoding="utf-8") as log:
                log.write("\n"+stream(message("user","Next")))
            self.assertNotIn("usage",_session_context(workspace,session,"Next"))

    def test_resume_usage_is_a_difference_not_session_total(self):
        session = str(uuid4())
        events = stream({"type": "thread.started", "thread_id": session},
                        {"type": "turn.completed", "usage": {
                            "input_tokens": 40, "cached_input_tokens": 9, "output_tokens": 13}})
        parsed = _parse(events, "", 0, session, previous_usage={
            "input_tokens": 30, "cached_input_tokens": 4, "output_tokens": 3})
        self.assertEqual((parsed["input_tokens"], parsed["cached_input_tokens"],
                          parsed["output_tokens"]), (10, 5, 10))
        self.assertEqual(parsed["session_usage"]["input_tokens"], 40)
        self.assertIsNone(_parse(events, "", 0, session)["input_tokens"])

    def test_failure_retains_agent_text_session_errors_and_stderr(self):
        session = str(uuid4())
        events = stream({"type": "thread.started", "thread_id": session},
                        {"type": "item.completed", "item": {"type": "agent_message", "text": "partial"}},
                        {"type": "turn.failed", "error": {"message": "unknown model"}})
        result = _parse(events, "diagnostic", 1, None)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["session_id"], session)
        self.assertEqual(result["text"], "partial")
        self.assertIn("unknown model", result["error"])
        self.assertIn("diagnostic", result["error"])
        self.assertIsNone(result["output_tokens"])

    def test_malformed_stream_and_unexpected_thread_cannot_succeed(self):
        session = str(uuid4())
        events = stream({"type": "thread.started", "thread_id": str(uuid4())},
                        {"type": "turn.completed", "usage": None})
        result = _parse("junk\n" + events, "", 0, session)
        self.assertIn("JSONL", result["error"])
        self.assertIn("thread ID", result["error"])
        self.assertEqual(result["session_id"], session)

    def test_recovered_connection_and_tool_output_are_not_final_message(self):
        events = stream({"type": "error", "message": "Reconnecting..."},
                        {"type": "item.completed", "item": {"type": "command_execution", "text": "junk"}},
                        {"type": "item.completed", "item": {"type": "agent_message", "text": "final"}},
                        {"type": "turn.completed", "usage": {"cached_input_tokens": 0}})
        result = _parse(events, "", 0, None)
        self.assertEqual(result["text"], "final")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["cached_input_tokens"], 0)

    @patch("wf_composer.codex._windows_sandbox_options", return_value=["-c", "windows.sandbox=mxc", "-a", "never"])
    @patch("wf_composer.codex.subprocess.Popen")
    def test_resume_passes_exact_prompt_and_model_without_shell(self, popen, probe):
        session = str(uuid4())
        process = popen.return_value
        process.returncode = 0
        process.communicate.return_value = (b'{"type":"turn.completed"}', b'')
        prompt = "Строка & whoami\n$HOME"
        with tempfile.TemporaryDirectory() as root:
            run_codex(workspace=root, prompt=prompt, model="specific-model", writable=True,
                      session_id=session, timeout=7, cli_path="my-codex")
            argv = popen.call_args.args[0]
            probe.assert_called_once_with("my-codex", Path(root).resolve(), True)
            self.assertEqual(argv, ["my-codex", "-c", "windows.sandbox=mxc", "-a", "never",
                                    "exec", "--cd", str(Path(root).resolve()),
                                    "--sandbox", "workspace-write", "resume", "--skip-git-repo-check",
                                    "--json", "--model", "specific-model", session, "-"])
            process.communicate.assert_called_once_with(prompt.encode(), timeout=7)

    @patch("wf_composer.codex.os.name", "nt")
    @patch("wf_composer.codex.subprocess.run")
    def test_mxc_requires_successful_managed_device_probe(self, probe):
        probe.return_value.returncode = 0
        probe.return_value.stdout = b"wf-mxc\r\n"
        self.assertIn("windows.sandbox=mxc", _windows_sandbox_options("codex", ".", True))
        self.assertIn("--include-managed-config", probe.call_args.args[0])
        self.assertIn(":workspace", probe.call_args.args[0])
        self.assertIn("windows.sandbox=mxc", _windows_sandbox_options("codex", ".", False))
        self.assertIn(":read-only", probe.call_args.args[0])
        probe.return_value.returncode = 1
        self.assertEqual(_windows_sandbox_options("codex", ".", True), [])
        probe.return_value.returncode = 0
        probe.return_value.stdout = b"Usage: codex sandbox..."
        self.assertEqual(_windows_sandbox_options("codex", ".", False), [])

    def test_timeout_and_unknown_model_are_distinct(self):
        with (patch("wf_composer.codex.subprocess.Popen") as popen,
              patch("wf_composer.codex._windows_sandbox_options", return_value=[]),
              patch("wf_composer.codex._kill_tree") as kill):
            import subprocess
            process = popen.return_value
            process.returncode = -1
            process.communicate.side_effect = [subprocess.TimeoutExpired("codex", 1), (b'', b'partial stderr')]
            result = run_codex(workspace=".", prompt="test", timeout=1, cli_path="codex")
            kill.assert_called_once_with(process)
            self.assertIn("timed out", result["error"])
            self.assertIn("partial stderr", result["error"])

    def test_unavailable_executable_and_session_option_are_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            missing = str(Path(root) / "missing-codex")
            result = run_codex(workspace=root, prompt="test", cli_path=missing)
            self.assertEqual(result["status"], "failed")
            result = run_codex(workspace=root, prompt="test", cli_path=missing, session_id="--last")
            self.assertIn("UUID", result["error"])
