"""Run controls acknowledge a boundary before launching another external operation."""
from threading import Event
import time

import pytest

from wf_composer import projects
from wf_composer.config import factory_preset
from wf_composer.pipeline import DecisionConflict, Engine
from wf_composer.store import Store


@pytest.mark.parametrize("requested", ["pause", "stop"])
def test_control_at_phase_boundary(tmp_path, requested):
    store = Store(tmp_path / "state.db")
    project = projects.open_project(store, tmp_path / "repo")
    task = projects.create_task(store, project["id"], "Собрать план")
    entered, release = Event(), Event()
    calls = []

    def runner(**kwargs):
        calls.append(kwargs["prompt"])
        entered.set()
        assert release.wait(10)
        return {"text": "Готовый план", "status": "ok"}

    engine = Engine(store, runner=runner)
    cfg = factory_preset("fast")
    for key, phase in cfg["phases"].items():
        phase["enabled"] = key == "plan"
        phase["gate"]["mode"] = "off"
    cfg["phases"]["plan"]["settings"]["auto_slice"] = False
    run = engine.start(task["id"], cfg)
    try:
        assert entered.wait(10)
        assert engine.request_control(run, requested)["pending_control"] == requested
        if requested == "stop":
            assert engine.request_control(run, "pause")["pending_control"] == "stop"
    finally:
        release.set()

    def wait_for(*allowed):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            state = engine.state(run)
            if state["status"] in allowed:
                return state
            time.sleep(.025)
        pytest.fail(str(engine.state(run)))

    if requested == "pause":
        state = wait_for("waiting")
        decision = state["decision"]
        assert decision["kind"] == "manual_pause"
        with pytest.raises(DecisionConflict):
            engine.start(task["id"], cfg)
        engine.decide(run, decision["decision_id"], decision["revision"], "resume")
        assert wait_for("done")["pending_control"] is None
    else:
        assert wait_for("stopped")["pending_control"] is None
        assert engine.request_control(run, "stop")["status"] == "stopped"
        assert all(e["phase"] != "complete" for e in engine.events(run) if e["kind"] == "phase_started")
    assert len(calls) == 1
