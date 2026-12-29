"""Replay recovery events against the same journal used by task and factory Logs."""
import json

from playwright.sync_api import expect

from test_ui_graph import graph_browser
from test_ui_journal import event, new_journal


def test_recovery_call_keeps_its_progress_after_completion_and_across_filters(graph_browser):
    page, *_ = graph_browser
    log = new_journal(page)
    meta = dict(stage="environment_recovery", session="diag", agent="executor", runtime="pi")
    request = dict(action="install_dependency", package="sample", source="api/Dockerfile",
                   reason="Не хватает пакета <sample>")
    check = dict(phase="verify", call_id="fix", purpose="test", project="api", attempt=1)
    page.evaluate("pushLog", [
        event("started", 0, phase="verify"), event("phase_started", 1, phase="verify"),
        event("environment_recovery", 2, phase="verify", status="diagnosing", purpose="test"),
        event("call_started", 3, phase="verify", call_id="fix", call=dict(meta, status="running")),
        event("agent_message", 4, phase="verify", call_id="fix", text=json.dumps(request)),
        event("call_completed", 5, phase="verify", call_id="fix", call=dict(meta, status="ok")),
        event("environment_recovery", 6, status="installing", **check, **request),
    ])
    timeline = log.locator(".journal-timeline")
    step = timeline.locator(".trace-step[data-stage=environment_recovery]")
    expect(step).to_contain_text("Восстановление окружения")
    expect(step).to_contain_text("Установка пакета")
    expect(step).to_contain_text("sample")
    step.locator(".trace-more > summary").click()
    expect(step.locator(".trace-body")).to_contain_text("Не хватает пакета <sample>")
    page.evaluate("pushLog", [
        event("environment_recovery", 7, status="installed", requirement="sample==3", **check, **request),
        event("environment_recovery", 8, status="retrying", **check, **request),
        event("environment_recovery", 9, status="passed", **check, **request),
    ])
    expect(step).to_have_attribute("data-tone", "ok")
    expect(step.locator(".trace-badge")).to_have_text("Проверка пройдена")
    expect(step.locator(".trace-more")).to_have_attribute("open", "")
    step.get_by_text("Действия · 4").click()
    expect(step.locator(".trace-tools")).to_contain_text("Источник · api/Dockerfile")
    expect(step.locator(".trace-tools")).to_contain_text("Повтор проверки")
    expect(step.locator("sample")).to_have_count(0)
    log.get_by_label("Этап журнала").select_option("environment_recovery")
    expect(timeline.locator(".trace-step")).to_have_count(1)
    expect(step).to_contain_text("sample==3")
    log.get_by_label("Сессия агента").select_option("diag")
    expect(timeline.locator(".trace-step")).to_have_count(1)
    log.get_by_role("button", name="Events", exact=True).click()
    expect(log.locator(".mon-list")).to_contain_text("Verify · №1 · Пакет установлен")
    log.get_by_role("button", name="Обсуждение", exact=True).click()
    log.locator(".talk-call > summary").click()
    expect(log.locator(".talk-message")).to_contain_text("Предложена установка")
    expect(log.locator(".talk-message")).not_to_contain_text("install_dependency")


def test_advisory_install_is_bound_to_the_correct_call_and_visible_in_issues(graph_browser):
    page, *_ = graph_browser
    log = new_journal(page)
    page.evaluate("pushLog", [
        event("phase_started", 0, phase="build"),
        event("call_started", 1, phase="build", call_id="a", call=dict(
            agent="executor", stage="build", session="first", runtime="pi", status="running")),
        event("call_started", 2, phase="build", call_id="b", call=dict(
            agent="judge", stage="gate", session="second", runtime="pi", status="running")),
        event("agent_message", 3, phase="build", call_id="a", tool="install_dependency",
              status="blocked", purpose="lint", reason="Не объявлена", package="demo", text="Отказ"),
    ])
    timeline = log.locator(".journal-timeline")
    expect(timeline.locator("[data-stage=gate]")).not_to_contain_text("demo")
    timeline.get_by_label("Тип шага").select_option("issues")
    expect(timeline.locator(".trace-step")).to_have_count(1)
    step = timeline.locator(".trace-step[data-stage=build]")
    expect(step).to_contain_text("Установка заблокирована")
    step.locator(".trace-more > summary").click()
    step.get_by_text("Действия · 1").click()
    expect(step.locator(".trace-tools")).to_contain_text("Не объявлена")
