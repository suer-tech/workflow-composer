"""Exercise the installed Pi SDK against loopback only, with disposable credentials."""
import json
from pathlib import Path
import shutil
import subprocess
import time

import pytest
from playwright.sync_api import expect

import test_pipeline_engine as support
from test_ui_graph import graph_browser, edit_phase, close_phase
from wf_composer.pi_runner import PiRunner, SDK
from wf_composer.model_context import recorded_request

requires_pi = pytest.mark.skipif(not shutil.which("node") or not (SDK/"node_modules").exists(),
                                 reason="Install the optional Pi SDK with python -m wf_composer --install-pi")


@pytest.mark.parametrize("model", ["pi/fixture/test", "cli/default"])
def test_legacy_token_limit_does_not_reach_either_adapter(tmp_path, monkeypatch, model):
    runner = PiRunner(tmp_path)
    runner.catalog = {"fixture": ["test"]}
    sent = []

    def capture(body, event=None):
        sent.append(body["parameters"])
        return {"status": "ok", "text": "done"}

    monkeypatch.setattr(runner, "_invoke", capture)
    monkeypatch.setattr("wf_composer.pi_runner.run_codex", lambda **kwargs: capture(kwargs))
    legacy = {"max_tokens": 512, "thinking": "high"}
    runner(workspace=tmp_path, prompt="Review", model=model, parameters=legacy)
    assert sent == [{"thinking": "high"}]
    assert legacy == {"max_tokens": 512, "thinking": "high"}


def test_preview_cache_tracks_project_instructions(tmp_path, monkeypatch):
    runner = PiRunner(tmp_path)
    calls = []
    def invoke(body):
        calls.append(body)
        return dict(status="ok", system=str(len(calls)), definitions=[])
    monkeypatch.setattr(runner, "_invoke", invoke)
    def preview():
        return runner.preview(tmp_path, "pi/test/model", False, False, ())["system"]
    assert preview() == preview() == "1"
    (tmp_path / "AGENTS.md").write_text("first")
    assert preview() == "2"
    (tmp_path / "AGENTS.md").write_text("revised")
    assert preview() == "3"
    override = tmp_path / "AGENTS.override.md"
    override.write_text("custom")
    assert preview() == "4"
    override.unlink()
    assert preview() == "3"


@requires_pi
def test_pi_tools_and_session(tmp_path):
    subprocess.run(["node","--input-type=module","-",str(tmp_path)],cwd=SDK,timeout=45,check=True,
                   input=Path(__file__).with_name("pi_sdk.mjs").read_bytes())
    from wf_composer.session_documents import _pi_messages, digest
    sid = (tmp_path/"resumed-session.txt").read_text()
    messages = _pi_messages((tmp_path/"private"/"sessions").resolve(), sid, (tmp_path/"repo").resolve())
    assert messages == {digest("Build example"), digest("Review")}


@requires_pi
def test_api_connection_and_selection(graph_browser, tmp_path):
    page, app, _, tid = graph_browser
    app.pi.home = tmp_path / "private"
    app.pi.file = app.pi.home / "connections.json"
    page.get_by_role("button", name="Настройки", exact=True).click()
    button = page.get_by_role("button",name="Модели",exact=True)
    button.click()
    panel = page.get_by_role("dialog",name="Модели и подключения")
    panel.get_by_label("Провайдер API").select_option("anthropic")
    key = "local-fixture-secret"
    panel.get_by_label("API-ключ",exact=True).fill(key)
    panel.get_by_role("button",name="Сохранить ключ").click()
    expect(panel).to_contain_text("Ключ сохранён",timeout=20000)
    assert key not in app.pi.file.read_text("utf-8")
    assert key not in json.dumps(app.pi.manage({}))
    choices = app.pi.choices()
    assert len(choices)>1 and all(m.startswith("pi/anthropic/") for m in choices)
    panel.get_by_label("Модель по умолчанию").select_option(choices[0])
    panel.get_by_role("button",name="Сохранить",exact=True).click()
    expect(panel).to_contain_text("Выбор сохранён")
    panel.get_by_role("button",name="Закрыть ×").click()
    lane = edit_phase(page,"enrich")
    lane.get_by_label("Модель исполнителя").select_option(choices[1])
    advanced = lane.locator(".timeline-general .model-advanced")
    advanced.locator("summary").click()
    advanced.get_by_label("Тайм-аут, с").fill("333")
    advanced.get_by_label("Лимит обращений").fill("12")
    advanced.get_by_role("button", name="ls", exact=True).click()
    security = lane.locator('[data-step="reviewer:security"]')
    security.get_by_role("checkbox").check()
    security.get_by_label("Модель · Security").select_option(choices[0])
    security.locator(".model-advanced summary").click()
    security.get_by_label("Сессия · Security").select_option("fresh")
    lane.locator(".phase-context-toggle").click()
    context = page.get_by_role("complementary", name="Контекст перехода")
    context.get_by_label("Сценарий перехода").select_option("gate")
    expect(context).to_contain_text("Инструкции Pi",timeout=15000)
    expect(context).to_contain_text("Workflow Composer saves")
    expect(context).not_to_contain_text(key)
    close_phase(page,"enrich")
    phase = app.workflow(tid)["phases"]["enrich"]
    assert phase["model"] == choices[1]
    assert phase["model_options"] == {
        "executor":{"timeout":333,"iterations":12,"disabled_tools":["ls"]},
        "gate:security":{"session":"fresh"}}
    assert phase["gate"]["reviewer_models"]["security"] == choices[0]
    assert key not in json.dumps(phase)
    with pytest.raises(ValueError):
        app.pi.manage({"action":"logout","provider":"anthropic"})
    app.pi.manage({"action":"default","model":None})
    assert not app.pi.manage({"action":"logout","provider":"anthropic"})["models"]
    assert app.pi(workspace=tmp_path, model=choices[0], prompt="x")["status"]=="failed"


@requires_pi
def test_oauth_link_cancel_never_returns_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    pi = PiRunner(tmp_path)
    try:
        pi.manage({"action":"login","provider":"openai-codex"})
        limit = time.monotonic()+20
        while pi.pending and pi.pending.get("starting") and time.monotonic()<limit:
            time.sleep(.05)
        assert pi.pending["url"].startswith("https://auth.openai.com/")
        assert not pi.manage({"action":"cancel"})["oauth"]
        assert not pi.choices()
    finally:
        pi.close()


def test_explicit_cli_overrides_pi_default_and_displays_journal(graph_browser, monkeypatch):
    from wf_composer.config import factory_preset
    page, app, _, tid = graph_browser
    app.pi.default_model = "pi/openai-codex/fixture"
    app.pi.catalog = {"openai-codex":["fixture"]}
    app.pi.parameters = {app.pi.default_model: {"levels":["low","high"]}}
    cfg = factory_preset("fast")
    for key, phase in cfg["phases"].items():
        phase["enabled"] = key in ("enrich","plan")
    cfg["phases"]["enrich"]["settings"]["briefing"] = False
    cfg["phases"]["plan"].update(model="cli/default",model_options={"executor":{"timeout":27,"iterations":8}})
    app.settings.save_workflow(tid,cfg)
    received = []
    def cli(**kwargs):
        received.append(kwargs)
        return dict(text="A plan",status="ok",model="fixture-executor",cli={
            "blocks":[{"role":"system","text":"Local CLI base"},{"role":"developer","text":"CLI rules"}],
            "context_window":200000,"usage":dict(input_tokens=20000,cached_input_tokens=10000,output_tokens=40),
            "effort":"high"})
    monkeypatch.setattr("wf_composer.pi_runner.run_codex",cli)
    page.reload()
    page.get_by_role("button",name="Запустить задачу").click()
    page.get_by_role("button",name="Запустить",exact=True).click()
    expect(page.locator(".mon-meta")).to_contain_text("Завершён",timeout=12000)
    assert len(received) == 1
    assert received[0]["model"] == "cli/default"
    assert received[0]["parameters"] == {"timeout":27}
    page.locator('[data-phase=enrich] .phase-title').click()
    page.locator(".phase-context-toggle").click()
    panel = page.locator(".transition-context")
    expect(panel.locator(".context-meta")).to_contain_text("Codex CLI")
    expect(panel).to_contain_text("Базовые инструкции Codex CLI")
    expect(panel).to_contain_text("context_pack.md · целиком")
    expect(panel.get_by_role("progressbar")).to_have_attribute("aria-valuenow","20000")
    expect(panel.locator(".token-budget")).to_contain_text("Свободно 180 000")
    expect(panel.locator(".token-budget")).to_contain_text("10%")
    expect(panel).not_to_contain_text("Инструкции Pi")
    panel.get_by_role("button",name="Текст запроса").click()
    assert panel.locator(".request-content pre").text_content() == (
        "[SYSTEM]\nLocal CLI base\n\n[DEVELOPER]\nCLI rules\n\n[USER]\n"+received[0]["prompt"])


def test_pi_turns_in_transition_panel(graph_browser, monkeypatch):
    from wf_composer.config import factory_preset
    page, app, _, tid = graph_browser
    app.pi.catalog = {"openai-codex":["fixture"]}
    app.pi.default_model = "pi/openai-codex/fixture"
    app.pi.parameters = {app.pi.default_model: {"levels":["low","high"]}}

    def respond(body, on_event):
        blocks = [{"role":"developer","text":"Pi system prompt"},
                  {"role":"user","text":body["prompt"]},
                  {"role":"assistant","text":"read"},
                  {"role":"tool","text":"Fixture file <button>output</button>"}]
        return dict(status="ok",text="A plan",session_id="fixture",input_tokens=500,
                    output_tokens=25,cached_input_tokens=110,
                    pi=dict(blocks=blocks,turns=[[0,1],[0,1,2,3]],context_window=1000,
                            diagnostics=[dict(kind="websocket",turn=1,phase="after_message_stream_start",
                                              retryDelayMs=1000,retryTransport="sse")],usage=[
                        dict(input_tokens=100,cached_input_tokens=20,output_tokens=10),
                        dict(input_tokens=400,cached_input_tokens=90,output_tokens=15)]))

    monkeypatch.setattr(app.pi,"_invoke",respond)
    cfg = factory_preset("fast")
    for key, phase in cfg["phases"].items():
        phase["enabled"] = key in ("enrich","plan")
    cfg["phases"]["enrich"]["settings"]["briefing"] = False
    app.settings.save_workflow(tid,cfg)
    page.reload()
    page.get_by_role("button",name="Запустить задачу").click()
    page.get_by_role("button",name="Запустить",exact=True).click()
    expect(page.locator(".mon-meta")).to_contain_text("Завершён",timeout=12000)
    page.locator('[data-phase=enrich] .phase-title').click()
    page.locator(".phase-context-toggle").click()
    panel = page.locator(".transition-context")
    expect(panel.locator(".context-role > span")).to_have_text(["DEVELOPER","USER"])
    meter=panel.locator(".token-budget")
    for value in ("10%","Свободно 900","Из кэша 20","За сессию","525 ток."):
        expect(meter).to_contain_text(value)
    expect(panel.locator(".context-cost").first).to_contain_text("ток.")
    panel.get_by_role("button",name="Текст запроса").click()
    expect(panel.locator("pre")).not_to_contain_text("Fixture file")
    panel.get_by_label("Запрос Pi").select_option("1")
    for value in ("40%","Свободно 600","Из кэша 90"):
        expect(meter).to_contain_text(value)
    expect(panel.locator("pre")).to_contain_text("[TOOL]")
    expect(panel.locator("pre")).to_contain_text("Fixture file")
    expect(panel.locator("pre button")).to_have_count(0)
    close_phase(page,"enrich")
    page.get_by_role("button",name="Logs",exact=True).click()
    log = page.locator(".mon-live-log")
    log.get_by_text("Запрос и ответ",exact=True).click()
    expect(log.locator(".journal-body")).to_contain_text("context_pack.md · целиком")
    log.get_by_role("button",name="Текст запроса").click()
    expect(log.locator(".journal-body pre")).not_to_contain_text("Fixture file")
    expect(log.locator(".journal-inspect .token-budget")).to_contain_text("10%")
    expect(log.locator(":scope > .token-budget")).to_contain_text("40%")
    diagnostics = log.locator(".journal-diagnostics")
    expect(diagnostics).to_contain_text("Соединение WebSocket прервано")
    expect(diagnostics).to_contain_text("SSE")
    diagnostics.get_by_text("Техническая диагностика").click()
    expect(diagnostics).to_contain_text("after_message_stream_start")
    log.get_by_label("Обращение Pi").select_option("1")
    expect(log.locator(".journal-inspect .token-budget")).to_contain_text("Из кэша 90")
    expect(log.locator(".journal-body pre")).to_contain_text("Fixture file")
    expect(log.locator(".journal-body button")).to_have_count(0)
    diagnostics.get_by_role("button", name="Запрос №1").click()
    expect(log.get_by_label("Обращение Pi")).to_have_value("0")


def test_pipeline_pi_scopes_and_artifacts(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    c = support.EngineTests()
    c.setUp()
    try:
        pi = PiRunner(tmp_path)
        pi.catalog = {"openai-codex":["first"], "google":["other"]}
        pi.default_model = "pi/openai-codex/first"
        c.engine.runner = pi
        c.enable("enrich","plan","build","review")
        c.cfg["phases"]["enrich"]["settings"]["briefing"] = False
        c.cfg["phases"]["review"]["settings"].update(roles=["security"],clean_runs_required=1)
        c.cfg["phases"]["review"]["gate"].update(reviewer_models={"security":"pi/google/other"})
        c.cfg["phases"]["review"]["model_options"] = {
            "reviewer:security":{"thinking":"high","disabled_tools":["ls"]},
            "gate:security":{"thinking":"low"}}
        requests = []
        def respond(body, on_event):
            requests.append(body)
            if body.get("liveDiff"):
                body["observed_diff"] = on_event.project_diff()
            pi.default_model = "pi/google/other"
            return dict(c.run_model(**body), pi={"blocks":[{"role":"system","text":"Pi test"}],"turns":[[0]]})
        monkeypatch.setattr(pi,"_invoke",respond)
        rid = c.start(init_git=True,allow_empty_commit=True)
        state = c.wait(rid,"done",timeout=60)
        assert {a["name"] for a in state["artifacts"]} >= {
            "context_pack.md","plan.md","implementation.md","changes.json","review.json","summary_report.md"}
        assert [r["provider"] for r in requests] == ["openai-codex"]*3 + ["google"]
        assert [r["writable"] for r in requests] == [False, True, False, False]
        assert requests[2]["session_id"] and requests[3]["session_id"] is None
        log = [e["call"] for e in c.engine.events(rid) if e["kind"]=="call_started"]
        assert [row["stage"] for row in log] == ["plan","build","classification","review"]
        assert log[1]["session"] == log[2]["session"] != log[3]["session"]
        assert log[2]["resumed"] and not log[3]["resumed"]
        assert "plan.md" in requests[1]["artifacts"]
        assert requests[-1]["parameters"] == {"thinking":"high","disabled_tools":["ls"]}
        assert "first.txt" in requests[2]["observed_diff"] and "sensitive_change" in requests[2]["prompt"]
        assert "first.txt" in requests[-1]["observed_diff"]
        assert "implementation.md" in requests[-1]["artifacts"]
        actual = recorded_request(c.store, rid, "build")["request"]
        assert actual["pi"]["blocks"][0]["text"] == "Pi test"
        assert "read_artifact" in actual["tools"] and "project_diff" in actual["tools"]
        assert "write" not in actual["tools"] and "edit" not in actual["tools"]
    finally:
        c.doCleanups()



def test_recover_pi_failure_only_for_unique_matching_legacy_session(tmp_path):
    from wf_composer.pi_runner import recover_pi_failure

    root = tmp_path / "sessions"
    root.mkdir()
    session = root / "2026-12-15T09-16-30-141Z_fixture.jsonl"
    messages = [
        {"cwd": str(tmp_path)},
        {"message": {"role":"user", "content":[{"type":"text","text":"task"}]}},
        {"timestamp":"2026-12-15T09:16:49.791Z", "message":{
            "role":"assistant", "stopReason":"error", "errorMessage":"WebSocket error",
            "diagnostics":[{"type":"provider_transport_failure", "error":{"stack":"secret"},
                            "details":{"phase":"after_message_stream_start","token":"secret"}}]}}
    ]
    session.write_text("\n".join(map(json.dumps,messages)))
    request = {"parts":[{"before":"","text":"task"}], "pi":{"turns":[[],[]]}}
    args = (tmp_path, tmp_path, "2026-12-15T09:16:27+00:00", "2026-12-15T09:16:50+00:00", request)
    result = recover_pi_failure(*args)
    assert result["turn"] == 2 and result["kind"] == "websocket" and result["recovered"]
    assert "secret" not in json.dumps(result)
    request["parts"][0]["text"]="different"
    assert recover_pi_failure(*args) is None
    request["parts"][0]["text"]="task"
    shutil.copyfile(session,root / "2026-12-15T09-16-31-141Z_other.jsonl")
    assert recover_pi_failure(*args) is None


@requires_pi
def test_crashed_bridge_keeps_partial_usage_and_never_relays_stderr(tmp_path,monkeypatch):
    from wf_composer import pi_runner

    (tmp_path/"node_modules/@earendil-works/pi-coding-agent").mkdir(parents=True)
    (tmp_path/"bridge.mjs").write_text("""
        process.stdin.resume();
        process.stdin.on("end",()=>{
            console.error("MODULE_NOT_FOUND secret");
            console.log(JSON.stringify({tool:"edit"}));
            console.log(JSON.stringify({context_usage:{total:{input_tokens:77,output_tokens:8,cached_input_tokens:10}}}));
            process.exitCode=2;
        });
    """)
    monkeypatch.setattr(pi_runner, "SDK", tmp_path)
    result=PiRunner(tmp_path)._invoke({"action":"run"})
    assert result["status"]=="failed" and result["write_started"]
    assert result["input_tokens"]==77 and result["output_tokens"]==8 and result["cached_input_tokens"]==10
    assert result["pi"]["diagnostics"]==[{"kind":"process","exitCode":2,"code":"MODULE_NOT_FOUND"}]
    assert "secret" not in json.dumps(result)


def test_failed_pi_write_blocks_replaying_changes(tmp_path,monkeypatch):
    c = support.EngineTests()
    c.setUp()
    try:
        pi = PiRunner(tmp_path)
        pi.catalog = {"openai-codex":["fixture"]}
        pi.default_model = "pi/openai-codex/fixture"
        c.engine.runner = pi
        c.enable("build")
        monkeypatch.setattr(pi,"_invoke",lambda body,on_event:dict(status="failed",error="network",write_started=True,
                            input_tokens=25,cached_input_tokens=5,output_tokens=1,pi={"diagnostics":[{"kind":"network"}]}))
        rid = c.start(init_git=True,allow_empty_commit=True)
        state = c.wait(rid,"waiting","operation_failed")
        assert state["decision"]["actions"]==["stop"]
        request = recorded_request(c.store, rid, "build", incoming=True)["request"]
        assert request["session_usage"]["input_tokens"]==25
        assert request["session_usage"]["partial"]
        assert request["pi"]["diagnostics"][0]["kind"]=="network"
    finally:
        c.doCleanups()


def test_transport_settings_per_recipient(graph_browser,monkeypatch):
    page, app, _, tid = graph_browser
    app.pi.catalog = {"openai-codex":["fixture"]}
    app.pi.default_model = "pi/openai-codex/fixture"
    app.pi.parameters = {app.pi.default_model: {"levels":["low","high"]}}
    monkeypatch.setattr(app.pi,"preview",lambda *a,**kw: dict(system="Test",definitions=[]))
    page.reload()
    lane = edit_phase(page,"enrich")
    lane.get_by_label("Модель исполнителя").select_option(app.pi.default_model)
    advanced = lane.locator(".timeline-general .model-advanced")
    advanced.locator("summary").click()
    advanced.get_by_label("Транспорт Codex").select_option("sse")
    advanced.get_by_label("Сетевые повторы").fill("0")
    close_phase(page,"enrich")
    options = app.workflow(tid)["phases"]["enrich"]["model_options"]
    assert options["executor"] == {"transport":"sse","network_retries":0}
