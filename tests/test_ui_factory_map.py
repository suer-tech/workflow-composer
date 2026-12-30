"""Exercise the Workflow view through the shared Composer page."""
from playwright.sync_api import expect

from test_ui_factory import create_factory
from test_ui_graph import graph_browser, close_phase
from test_ui_workspace_demo import demo_page
from wf_composer.config import factory_preset


def assert_map_controls(scene):
    toggle = scene.get_by_role("button", name="Дашборды", exact=True)
    expect(toggle).to_have_text("")
    expect(toggle.locator("svg")).to_be_visible()
    assert scene.evaluate("""map => {
        const box = s => map.querySelector(s).getBoundingClientRect();
        const canvas = box("canvas"), bar = box(".mapbar"), stats = box(".df-kpis");
        return bar.top >= canvas.top && bar.top - canvas.top <= 12
            && bar.left >= canvas.left && bar.right <= canvas.right && canvas.right - bar.right <= 12
            && (stats.right <= bar.left + 1 || stats.top >= bar.bottom);
    }""")


def assert_factory_dashboards(scene):
    assert scene.evaluate("""map => {
        const canvas = map.querySelector("canvas").getBoundingClientRect();
        const side = map.querySelector(".df-side").getBoundingClientRect();
        const totals = map.querySelector(".df-dashboard").getBoundingClientRect();
        const rows = [...map.querySelectorAll(".df-breakdown .df-reading")];
        return Math.abs(side.left - canvas.right) < 1 && Math.abs(side.bottom - canvas.bottom) < 1
            && Math.abs(totals.top - canvas.bottom) < 1 && Math.abs(totals.left - canvas.left) < 1
            && Math.abs(totals.right - side.right) < 1 && totals.height < 60 && rows.length >= 6
            && rows.every(r => r.offsetTop === rows[0].offsetTop && r.getBoundingClientRect().right <= totals.right);
    }""")


def assert_right_dashboard(scene):
    rail = scene.locator(".df-rail")
    expect(rail).to_be_visible()
    assert scene.evaluate("""map => {
        const canvas = map.querySelector("canvas").getBoundingClientRect();
        const rail = map.querySelector(".df-rail");
        const box = rail.getBoundingClientRect();
        return Math.abs(box.left - canvas.right) < 1 && Math.abs(box.top - canvas.top) < 1
            && Math.abs(box.bottom - canvas.bottom) < 1 && rail.scrollWidth <= rail.clientWidth
            && [...map.querySelectorAll(".df-panel")].every(panel => rail.contains(panel));
    }""")


def test_command_tabs_below_title_and_launch(graph_browser):
    page, *_ = graph_browser
    for selector in (".page-head", ".flow-head"):
        if selector == ".flow-head":
            page.mouse.move(900, 400)
            create_factory(page)
        head = page.locator(".command-center > " + selector)
        tabs = page.locator(".command-center > .desktop-tabs")
        expect(tabs.get_by_role("button", name="Шаблоны")).to_be_visible()
        for width in (1280, 1000, 390):
            page.set_viewport_size({"width":width, "height":900})
            header = head.bounding_box()
            nav = tabs.bounding_box()
            assert nav["y"] >= header["y"] + header["height"] - 1
            assert abs(tabs.locator(".desktop-tab").first.bounding_box()["x"] - header["x"]) < 1
            assert tabs.evaluate("nav => nav.scrollWidth <= nav.clientWidth")
        tabs.get_by_role("button", name="Logs").click()
        expect(tabs.locator('[aria-current="page"]')).to_have_text("Logs")
        tabs.get_by_role("button", name="Workflow").click()
        page.set_viewport_size({"width":1280, "height":900})


def test_factory_map_toggle_keeps_phase_map_and_dashboard_settings(graph_browser):
    page, *_ = graph_browser
    tabs = page.locator(".command-center > .desktop-tabs")
    toggle = tabs.get_by_role("button", name="Карта фабрики", exact=True)
    scene = page.locator(".factory-viewport")
    phases = page.locator(".timeline-viewport")
    for board in (False, True):
        if board:
            create_factory(page)
        expect(toggle).to_have_text("")
        expect(toggle.locator("svg")).to_be_visible()
        assert toggle.evaluate("b=>b.nextElementSibling.textContent==='Шаблоны' && "
                               "b.getBoundingClientRect().right <= b.nextElementSibling.getBoundingClientRect().left")
        expect(toggle).to_have_attribute("aria-pressed", "true")
        expect(scene.locator(".df-dashboard")).to_be_visible()
        color = toggle.evaluate("b=>getComputedStyle(b).color")
        scene.locator('[data-action="lens-plus"]').click()
        top = phases.bounding_box()["y"]
        toggle.click()
        expect(toggle).to_have_attribute("aria-pressed", "false")
        assert toggle.evaluate("b=>getComputedStyle(b).color") != color
        expect(scene).to_be_hidden()
        expect(scene.locator(".df-dashboard")).to_be_hidden()
        expect(phases).to_be_visible()
        assert phases.bounding_box()["y"] < top
        tabs.get_by_role("button", name="Logs", exact=True).click()
        tabs.get_by_role("button", name="Workflow", exact=True).click()
        expect(scene).to_be_hidden()
        toggle.click()
        expect(scene.locator(".mapbar output")).to_have_text("120%")
        expect(scene.locator(".df-dashboard")).to_be_visible()
        toggle.click()
        page.reload()
        expect(toggle).to_have_attribute("aria-pressed", "false")
        expect(scene).to_be_hidden()
        expect(phases).to_be_visible()
        toggle.click()
        expect(scene.locator("canvas")).to_be_visible()
        expect(scene.locator(".room").first).to_be_visible()
        toggle.click()


def test_template_preview_shows_both_maps_and_keeps_saved_layout(graph_browser):
    page, *_ = graph_browser
    page.set_default_timeout(7000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    create_factory(page)
    scene = page.locator(".df-map")
    picker = page.get_by_role("button", name="Шаблоны", exact=True)
    zoom = page.locator('.mapbar:visible [data-action="lens-plus"]')
    level = page.locator(".mapbar:visible output")
    zoom.click()
    expect(level).to_have_text("120%")
    original = scene.locator(".room").count()
    picker.click()
    for preset in ("review", "deep", "review"):
        page.locator(f'[data-source="p/{preset}"]').click()
        preview = page.locator(".preset-preview")
        expect(preview.locator(".df-map canvas")).to_be_visible()
        expect(preview.locator(".timeline-viewport")).to_be_visible()
        lanes = preview.locator(".workflow-lane").evaluate_all("els=>els.map(e=>e.dataset.lane)")
        assert preview.locator(".room").evaluate_all("els=>els.map(e=>e.dataset.station)") == lanes
        if preset == "review":
            assert lanes == ["monitoring", "review"]
        else:
            assert "test_first" in lanes
    zoom.click()
    expect(level).to_have_text("120%")
    page.get_by_role("button", name="Отмена", exact=True).click()
    expect(scene.locator(".room")).to_have_count(original)
    expect(level).to_have_text("120%")
    picker.click()
    page.locator('[data-source="p/review"]').click()
    expect(level).to_have_text("100%")
    page.get_by_role("button", name="Применить к проекту").click()
    expect(page.locator(".preset-preview")).to_have_count(0)
    expect(scene.locator(".room")).to_have_count(2)
    expect(page.locator(".mapbar")).to_have_count(1)
    page.reload()
    expect(scene.locator(".room")).to_have_count(2)
    expect(page.locator(".workflow-lane")).to_have_count(2)
    assert not errors


def test_factory_map_demo_intake(demo_page):
    page = demo_page
    page.set_default_timeout(7000)
    create_factory(page)
    scene = page.locator(".df-map")
    expect(scene.locator(".df-dashboard")).to_contain_text("В демоверсии нет запусков фабрики")
    scene.locator("[data-station=monitoring]").click()
    expect(scene.locator(".detailtools strong")).to_have_text("Intake")
    scene.locator(".settings").click()
    expect(page.locator("dialog.factory")).to_be_visible()
    expect(page.locator(".flow-head").get_by_role("button", name="Запуск")).to_have_count(0)


def test_factory_palette_and_internal_return(graph_browser):
    page, *_ = graph_browser
    page.set_default_timeout(6000)
    page.evaluate("""async config => {
      const {mountGraph}=await import('/static/graph.js');
      const host=document.createElement('section');
      document.body.replaceChildren(host);
      Object.assign(config.phases.build.gate,{mode:"agent",reviewers:["judge"],max_retries:2});
      const run={phase:"build",status:"running",story_id:"S1",stories:[{id:"S1"}],map_progress:{stage:"build"}};
      const graph=mountGraph(host,{config,run,monitoring:{phase_enabled:true,notifications:true,status:"open"}});
      const events=[
        {kind:"call_started",call:{stage:"gate",agent:"judge"}},
        {kind:"phase_rejected",phase:"build",story_id:"S1"},
        {kind:"transition",phase:"build",story_id:"S1"}
      ];
      graph.updateRun(run,events);
      window.waitForReview=()=>graph.updateRun({...run,phase:"review",status:"waiting",
        map_progress:{stage:"review_analysis"}},events);
    }""", factory_preset("deep"))
    arrow = page.locator(".workflow-returns > path")
    expect(arrow).to_have_attribute("data-state", "active")
    expect(arrow).to_have_css("animation-name", "return-flow")
    amber = arrow.evaluate("e=>getComputedStyle(e).stroke")
    assert amber == "rgb(255, 212, 137)"
    page.evaluate("waitForReview()")
    expect(arrow).to_have_attribute("data-state", "past")
    expect(arrow).to_have_css("animation-name", "none")
    expect(page.locator("[data-step=verdict]")).to_have_css("color", amber)
    intake = page.locator("[data-step=notifications]").evaluate("e=>getComputedStyle(e).color")
    label = page.locator("[data-station=review] .sign")
    expect(label).to_have_css("color", amber)
    page.locator("[data-station=monitoring]").click()
    expect(page.locator("[data-operation=notifications]")).to_have_css("color", intake)
    page.evaluate("document.documentElement.classList.add('paper-theme')")
    expect(page.locator(".detailtools")).to_have_css("background-color", "rgb(251, 252, 251)")
    expect(page.locator(".df-map .hall")).to_have_css("background-color", "rgb(41, 43, 45)")


def test_verify_replay_machine_follows_user_switch(graph_browser):
    page, *_ = graph_browser
    page.set_default_timeout(7000)
    create_factory(page)
    scene = page.locator(".df-map")
    scene.locator("[data-station=verify]").click()
    row = scene.locator('[data-operation="incident_replay"]')
    expect(row).to_have_count(0)
    for enabled in (True, False):
        version = page.locator(".flow-version-btn")
        previous = version.inner_text()
        scene.locator(".settings").click()
        page.locator('.phase-form [data-step="incident_replay"] input').set_checked(enabled)
        close_phase(page, "verify")
        expect(version).not_to_have_text(previous)
        expect(row).to_have_count(int(enabled))
        if enabled:
            expect(row).to_contain_text("Воспроизведение инцидента")
            row.hover()
            expect(scene.locator("canvas")).to_be_visible()


def test_factory_map_view(graph_browser):
    page, _, _, _ = graph_browser
    page.set_default_timeout(7000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    create_factory(page)
    expect(page.locator(".toggle-factory-view")).to_have_count(0)
    scene = page.locator(".df-map")
    timeline = page.locator(".timeline-viewport")
    expect(timeline).to_be_visible()
    expect(scene).to_be_visible()
    controls = scene.locator(".mapbar")
    expect(controls).to_be_visible()
    expect(page.locator("[data-action=keep-plan], [data-action=my-plan], [data-action=restore-map]")).to_have_count(0)
    assert scene.locator("canvas").bounding_box()["y"] == scene.bounding_box()["y"]
    assert_map_controls(scene)
    assert scene.evaluate("e=>e.getBoundingClientRect().bottom <= document.querySelector('.timeline-viewport').getBoundingClientRect().top")
    scene.locator("[data-station=enrich]").click()
    expect(scene.locator('[data-operation="reviewer:judge"]')).to_have_count(1)
    expect(scene.locator(".operation")).not_to_have_count(0)
    assert not scene.locator(".pin").count()

    def change_research():
        version = page.locator(".flow-version-btn")
        before_save = version.inner_text()
        scene.locator(".settings").click()
        research = page.locator('.phase-form [data-step="code_research"] input[type=checkbox]').first
        research.set_checked(not research.is_checked())
        close_phase(page, "enrich")
        # The board remounts the graph after a version change. Compare the
        # saved canvases, not the temporary preview while the save is pending.
        expect(version).not_to_have_text(before_save)
        expect(scene.locator(".settings")).to_be_visible()

    row = scene.locator('[data-operation="code_research"]')
    initial = row.count()
    before = scene.locator("canvas").screenshot()
    change_research()
    expect(row).to_have_count(1 - initial)
    assert scene.locator("canvas").screenshot() != before
    change_research()
    expect(row).to_have_count(initial)
    assert scene.locator("canvas").screenshot() == before
    scene.locator(".back").click()
    controls.locator('[data-action="lens-plus"]').click()
    expect(controls.locator("output")).to_have_text("120%")
    page.reload()
    expect(controls.locator("output")).to_have_text("120%")
    expect(timeline).to_be_visible()
    assert not errors


def test_factory_map_remembers_drag_pan_and_keyboard_moves(graph_browser):
    page, *_ = graph_browser
    create_factory(page)
    room = page.locator('.df-map [data-station="review"]')
    canvas = page.locator(".df-map canvas")

    def position():
        return room.evaluate("""el => {
            const box = el.getBoundingClientRect();
            const floor = el.closest(".hall").getBoundingClientRect();
            return [Math.round(box.left - floor.left), Math.round(box.top - floor.top)];
        }""")

    def move(dx, dy, cancel=False):
        box = room.bounding_box()
        x, y = box["x"] + box["width"]/2, box["y"] + box["height"]/2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx, y + dy, steps=6)
        if cancel:
            page.keyboard.press("Escape")
        page.mouse.up()

    original = position()
    move(58, 60)
    placed = position()
    assert placed != original
    page.reload()
    expect(room).to_be_visible()
    assert position() == placed
    move(-58, -60, cancel=True)
    page.reload()
    expect(room).to_be_visible()
    assert position() == placed
    room.press("ArrowRight")
    adjusted = position()
    assert adjusted != placed
    page.reload()
    expect(room).to_be_visible()
    assert position() == adjusted
    box = canvas.bounding_box()
    x, y = box["x"] + 30, box["y"] + 130
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 24, y + 18, steps=5)
    page.mouse.up()
    page.reload()
    expect(room).to_be_visible()
    assert position() == [adjusted[0] + 24, adjusted[1] + 18]


def test_factory_dashboard_and_unbounded_map(graph_browser):
    page, _, _, _ = graph_browser
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    create_factory(page)
    scene = page.locator(".df-map")
    dashboard = scene.locator(".df-dashboard")
    expect(dashboard.locator(".df-caption strong")).to_have_text(["Итоги работы"])
    side = scene.locator(".df-side")
    expect(side.locator(".df-caption strong")).to_have_text([
        "Этапы по фазам", "Приём задач", "Время прохождения", "Задачи с коммитом", "Задачи по дням"
    ])
    expect(side.locator(".df-reading span")).to_have_text(["Очередь / лимит"])
    expect(side.locator(".df-plot .df-day")).to_have_count(7)
    expect(side.locator(".df-trend")).to_have_count(2)
    expect(scene.locator(".df-kpis strong")).to_have_count(5)
    expect(scene.locator(".df-summaries strong")).to_have_count(4)
    expect(scene.locator(".df-corrections strong")).to_have_text(["—", "—", "—"])
    expect(page.locator("[data-action=expand]")).to_have_text("")
    expect(page.locator("[data-action=expand]")).to_have_accessible_name("На всё окно")
    assert_factory_dashboards(scene)
    scene.locator(".df-side .df-phase").filter(has_text="Build").click()
    expect(scene.locator(".detailtools strong")).to_have_text("Build")
    scene.locator(".back").click()
    page.locator("[data-action=expand]").click()
    expect(dashboard).to_be_hidden()
    expect(scene.locator(".df-kpis")).to_be_visible()
    assert_map_controls(scene)
    scene.locator("[data-action=metrics]").click()
    expect(scene.locator(".df-hud")).to_be_hidden()
    scene.locator("[data-action=metrics]").click()
    page.wait_for_function("""() => {
        const c = document.querySelector('.df-map canvas').getBoundingClientRect();
        return c.left === 0 && c.right === innerWidth && c.bottom === innerHeight;
    }""")
    scene.locator("[data-action=dashboard]").click()
    expect(dashboard).to_be_visible()
    expect(scene.locator(".df-side")).to_be_visible()
    assert_factory_dashboards(scene)
    scene.locator("[data-action=dashboard]").click()
    expect(dashboard).to_be_hidden()
    canvas = scene.locator("canvas")
    page.wait_for_function("() => document.querySelector('.df-map canvas').clientWidth === innerWidth")
    box = canvas.bounding_box()
    room = scene.locator('[data-station="review"]')

    def center():
        b = room.bounding_box()
        return b["x"] + b["width"]/2, b["y"] + b["height"]/2

    def drag(x, y, end_x, end_y):
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(end_x, end_y, steps=6)
        page.mouse.up()

    edge = box["width"] - 55
    drag(*center(), edge, box["y"] + box["height"]/2)
    assert abs(center()[0] - edge) < 30
    bar = scene.locator(".mapbar").bounding_box()
    pan_y = bar["y"] + bar["height"] + 20
    drag(edge, pan_y, 45, pan_y)
    expect(room).to_be_in_viewport()
    page.wait_for_function("""() => document.querySelector('[data-station=review]')
        .getBoundingClientRect().left < 120""")
    drag(*center(), box["width"]/2, box["y"]+box["height"]/2)
    assert abs(center()[0] - box["width"]/2) < 35
    scene.locator("[data-action=lens-fit]").click()
    for r in scene.locator(".room").all():
        expect(r).to_be_in_viewport()
    page.keyboard.press("Escape")
    expect(page.locator("[data-action=expand]")).to_have_attribute("aria-pressed", "false")
    expect(dashboard).to_be_visible()
    assert not errors


def test_task_dashboard_opens_from_right_on_phone(graph_browser):
    page, *_ = graph_browser
    scene = page.locator(".df-map")
    assert_right_dashboard(scene)
    assert_map_controls(scene)
    expect(scene.locator(".df-rail")).to_contain_text("Состав маршрута")
    page.set_viewport_size({"width":390, "height":810})
    rail = scene.locator(".df-rail")
    expect(rail).to_be_hidden()
    assert_map_controls(scene)
    toggle = scene.locator("[data-action=dashboard]")
    toggle.click()
    expect(rail).to_be_visible()
    assert scene.evaluate("""map => {
        const canvas = map.querySelector("canvas").getBoundingClientRect();
        const box = map.querySelector(".df-rail").getBoundingClientRect();
        return box.left > canvas.left && Math.abs(box.right - canvas.right) < 1
            && Math.abs(box.top - canvas.top) < 1 && Math.abs(box.bottom - canvas.bottom) < 1;
    }""")
    toggle.click()
    expect(rail).to_be_hidden()
    toggle.click()
    page.keyboard.press("Escape")
    expect(rail).to_be_hidden()
    page.set_viewport_size({"width":1280, "height":900})
    assert_right_dashboard(scene)


def test_factory_map_reads_legacy_archive_and_journal(graph_browser):
    from datetime import datetime, timedelta, timezone
    page, _, _, _ = graph_browser
    create_factory(page)
    end = datetime.now(timezone.utc)
    task = dict(id="a", status="done", run_id="latest", updated_at=end.isoformat(), commit_sha="a1")
    previous = dict(id="b", status="stopped", updated_at=end.isoformat())
    run = dict(run_id="latest", created_at=(end-timedelta(minutes=2)).isoformat(), updated_at=end.isoformat())

    def legacy_board(route):
        response = route.fetch()
        data = response.json()
        data.pop("outcomes", None)
        route.fulfill(response=response, json=data)

    page.route("**/factory-board", legacy_board)
    page.route("**/factory-board?offset=0", lambda r: r.fulfill(json=dict(tasks=[task], more=True)))
    page.route("**/factory-board?offset=1", lambda r: r.fulfill(json=dict(tasks=[previous], more=False)))
    page.route("**/factory-journal?view=quality&status=done&offset=0",
               lambda r: r.fulfill(json=dict(rows=[dict(run, run_id="earlier")], next_offset=1)))
    page.route("**/factory-journal?view=quality&status=done&offset=1",
               lambda r: r.fulfill(json=dict(rows=[run], next_offset=None)))
    events = [dict(kind="phase_rejected", attempt_id="judge"), dict(kind="transition"),
              dict(kind="phase_rejected", attempt_id="human"), dict(kind="transition"),
              dict(kind="ocr_review", actor="judge", verdict="reject"), dict(kind="ocr_diagnosis")]
    page.route("**/factory-journal?view=quality&compare=latest",
               lambda r: r.fulfill(json=dict(compare=[dict(run, events=events)])))
    page.route("**/runs/latest/versions", lambda r: r.fulfill(json=[
        dict(attempt=actor, reviews=[dict(reviewer=actor, verdict="reject")]) for actor in ("judge","human")]))
    page.reload()
    expect(page.locator(".df-corrections strong")).to_have_text(["1 из 1", "2", "2"])
    expect(page.locator(".df-breakdown")).to_contain_text("Правки кода1")
    dashboard = page.locator(".df-side")
    expect(dashboard.locator(".df-panel")).to_have_count(5)
    expect(dashboard).to_contain_text("Готово 1")
    expect(dashboard).to_contain_text("Остановлено и отменено 1")
    expect(dashboard).to_contain_text("С коммитом 1")
    expect(dashboard).to_contain_text("n = 1")
    expect(dashboard).to_contain_text("Медиана 2 мин")


def test_factory_parallel_steps_and_review_pairs(graph_browser):
    page, _, _, _ = graph_browser
    result = page.evaluate("""async config => {
      const {factoryStations} = await import('/static/factory-stages.js');
      const lanes = [{id:'review',title:'Review',steps:[
        'role:security','role:correctness','role:test_completeness','role:architecture_compliance',
        'adversarial','verdict','clean_runs_required','threshold:complexity','reviewer:judge'
      ].map(key=>({key,label:key}))}];
      const tasks=['security','correctness','adversarial'].map((reviewer,n)=>({
        phase:'review',reviewer,stage:'review',run_id:"run-"+n,status:n===2?'waiting':'running'
      }));
      const [station]=factoryStations(lanes,config,null,tasks);
      return station.rows;
    }""", factory_preset("deep"))
    assert len({tuple(row["slots"]) for row in result}) == len(result) == 9
    assert all(len(row["slots"]) == 2 for row in result)
    assert [row["key"] for row in result if row["running"]] == ["role:security", "role:correctness"]
    assert [row["key"] for row in result if row["waiting"]] == ["adversarial"]


def test_machine_hover_and_live_judge(graph_browser):
    page, _, _, _ = graph_browser
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.evaluate("""async config => {
      const {mountGraph}=await import('/static/graph.js');
      const host=document.createElement('section');
      document.body.replaceChildren(host);
      Object.assign(config.phases.enrich.gate,{mode:"agent",reviewers:["judge","security"]});
      Object.assign(config.phases.enrich.settings,{ocr_agent:true,code_research:true});
      Object.assign(config.phases.architect.settings,{mermaid:false,use_kb:true});
      const run={phase:"enrich",status:"running",factory:{},stories:[]};
      const editor=mountGraph(host,{config,run});
      window.advance=(stage)=>editor.updateRun({...run,map_progress:{stage,reviewer:"judge"}});
      window.advance('ocr_gate');
    }""", factory_preset("deep"))
    expect(page.locator('.lane-content [data-step="ocr_agent"]')).to_have_text("Диагностика")
    scene = page.locator(".df-map")
    expect(scene.locator(".df-dashboard")).to_contain_text("События запуска")
    assert_right_dashboard(scene)
    expect(scene.locator(".df-day")).to_have_count(0)
    scene.locator("[data-station=enrich]").click()
    expect(scene.locator('[data-operation="ocr_agent"]')).to_have_text("Диагностика")
    expect(scene.locator('[data-operation="enrichment"]')).to_have_text("Сборка контекста")
    judge = scene.locator('[data-operation^="reviewer:"]')
    expect(judge).to_have_count(1)
    for stage, label in [("ocr_gate", "Проверка диагноза"), ("gate", "Проверка контекста"), ("route_gate", "Проверка маршрута")]:
        page.evaluate("stage=>advance(stage)", stage)
        expect(judge).to_have_attribute("data-status", "running")
        expect(judge).to_contain_text(label)
        expect(scene.locator('.operation[data-status=running]')).to_have_count(1)
    scene.locator(".phase-strip").get_by_text("Architect", exact=True).click()
    expect(scene.locator('[data-operation="use_kb"]')).to_have_count(0)
    drawing = scene.locator('[data-operation="design"]')
    canvas = scene.locator("canvas")
    before = canvas.screenshot()
    drawing.hover()
    assert canvas.screenshot() != before
    canvas.hover(position={"x":canvas.bounding_box()["width"] * .47, "y":canvas.bounding_box()["height"] * .54})
    expect(drawing).to_have_class("operation inspecting")
    canvas.hover(position={"x":5,"y":5})
    expect(drawing).to_have_class("operation")
    assert not errors
