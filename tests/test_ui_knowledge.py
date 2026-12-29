from pathlib import Path
import json

from playwright.sync_api import expect

from test_ui_graph import graph_browser
from test_ui_factory import open_board
from test_ui_workspace_demo import demo_page
from wf_composer import knowledge,projects


def test_project_knowledge_in_factory(graph_browser):
    page,app,pid,_=graph_browser
    page.set_default_timeout(6500)
    root=Path(projects.get_project(app.store,pid)["path"])
    (root/"app.py").write_text("answer=42")
    profile=json.loads((Path(__file__).parents[1]/"examples/ocr-monitoring.workflow.json").read_text("utf8"))
    app.factory.save(pid,profile,importing=True)
    open_board(page)
    page.locator(".lane-content [data-step=ocr_agent]").first.click()
    editor=page.locator(".phase-dialog")
    editor.get_by_label("Отбор правил",exact=True).check()
    editor.get_by_role("button",name="Открыть базу знаний проекта").click()
    kb=page.locator("dialog.kb-editor")
    kb.get_by_role("button",name="Новое правило").click()
    expect(kb.get_by_label("Категория",exact=True)).to_have_value("implementation")
    kb.get_by_label("Название",exact=True).fill("Размер платежа")
    kb.get_by_label("Подключение",exact=True).select_option("always")
    kb.get_by_label("ID правила",exact=True).fill("price")
    kb.get_by_label("Правило",exact=True).fill("Значения хранятся в копейках.")
    kb.locator("textarea[rows='2']").fill("app.py")
    kb.get_by_role("button",name="Сохранить",exact=True).click()
    expect(kb.get_by_role("status")).to_contain_text("Сохранено")
    assert len(knowledge.describe(root)["rules"])==1
    expect(kb.locator(".kb-group")).to_have_count(3)
    def update(**kw):
        assert not kw["writable"]
        return dict(text=json.dumps(dict(rules=[dict(id="price",title="Размер платежа",mode="always",category="recommendation",
                         text="Сумма передаётся в копейках без округления.",sources=["app.py"])])),status="ok")
    app.engine.runner=update
    kb.get_by_role("button",name="Проверить обновления").click()
    kb.get_by_role("button",name="Начать анализ").click()
    expect(kb.locator("article")).to_contain_text("без округления")
    expect(kb.locator("article")).to_contain_text("Рекомендация")
    expect(kb.locator("article")).to_contain_text("Значения хранятся")
    kb.get_by_role("checkbox").check()
    kb.get_by_role("button",name="В черновик").click()
    assert "хранятся" in knowledge.describe(root)["rules"][0]["text"]
    kb.get_by_role("button",name="Сохранить",exact=True).click()
    expect(kb.get_by_role("status")).to_contain_text("Сохранено")
    assert "округления" in knowledge.describe(root)["rules"][0]["text"]
    assert knowledge.describe(root)["rules"][0]["category"]=="recommendation"
    expect(kb.get_by_label("Категория",exact=True)).to_have_value("recommendation")
    page.set_viewport_size({"width":390,"height":810})
    assert kb.evaluate("d=>d.scrollWidth<=d.clientWidth && d.getBoundingClientRect().right<=innerWidth")
    page.set_viewport_size({"width":1280,"height":900})
    kb.get_by_role("button",name="Закрыть базу знаний").click()
    editor.locator(".phase-context-toggle").click()
    expect(editor.locator(".transition-context")).to_contain_text("без округления",timeout=12000)
    editor.locator(".phase-close").click()
    expect(editor).to_have_count(0)
    expect(page.locator("[data-lane=architect] [data-step=use_kb]")).to_have_count(0)
    page.locator("[data-phase=architect] .phase-title").click()
    expect(editor.get_by_role("button",name="Открыть базу знаний проекта")).to_have_count(0)
    expect(editor.locator("[data-step=use_kb]")).to_have_count(0)
    editor.locator("[data-step=design] summary").click()
    expect(editor.get_by_label("Уточнять правила по запросу")).to_be_checked()
    editor.locator(".phase-close").click()
    expect(editor).to_have_count(0)
    page.locator(".lane-content [data-step=ocr_agent]").first.click()
    editor.get_by_role("button",name="Открыть базу знаний проекта").click()
    expect(kb.get_by_label("Название",exact=True)).to_have_value("Размер платежа")
    kb.get_by_role("button",name="Удалить правило").click()
    kb.get_by_role("button",name="Отмена",exact=True).click()
    expect(kb.get_by_label("Название",exact=True)).to_have_value("Размер платежа")

    kb.get_by_label("Категория",exact=True).select_option("requirement")
    kb.get_by_role("button",name="Сохранить",exact=True).click()
    page.get_by_role("button",name="Отмена",exact=True).click()
    assert knowledge.describe(root)["rules"][0]["category"]=="recommendation"
    kb.get_by_role("button",name="Сохранить",exact=True).click()
    page.get_by_role("button",name="Подтвердить и сохранить").click()
    expect(kb.get_by_role("status")).to_contain_text("Сохранено")
    assert knowledge.describe(root)["rules"][0]["category"]=="requirement"

    with page.expect_download() as downloaded:
        kb.get_by_role("button",name="Экспорт",exact=True).click()
    exported=json.loads(downloaded.value.path().read_bytes())
    assert exported["format"]==knowledge.FORMAT and exported["rules"][0]["category"]=="requirement"
    legacy={"format":knowledge.LEGACY_FORMAT,
            "rules":[dict(id="before",title="До изменений",mode="topic",text="Локальная логика.",sources=["app.py"])]}
    kb.locator('input[type="file"]').set_input_files(dict(name="before.json",mimeType="application/json",
                                                          buffer=json.dumps(legacy).encode()))
    expect(kb.locator("article")).to_contain_text("Текущая реализация")
    kb.get_by_role("checkbox").check()
    kb.get_by_role("button",name="В черновик").click()
    expect(kb.get_by_label("Категория",exact=True)).to_have_value("implementation")
    kb.get_by_role("button",name="Сохранить",exact=True).click()
    expect(kb.get_by_role("status")).to_contain_text("Сохранено")
    assert [r["category"] for r in knowledge.describe(root)["rules"]]==["requirement","implementation"]


def test_task_marks_embedded_and_standalone_rule_selection(graph_browser):
    from wf_composer.config import factory_preset

    page, *_ = graph_browser
    page.evaluate("""async config => {
      const {mountGraph}=await import('/static/graph.js');
      const host=document.createElement("section");
      document.body.replaceChildren(host);
      Object.assign(config.phases.enrich.settings,{use_kb:true,code_research:true,ocr_agent:true});
      Object.assign(config.phases.enrich.gate,{mode:"agent",reviewers:["judge"]});
      const run={config,phase:"enrich",status:"running",task_id:"T",stories:[]};
      const graph=mountGraph(host,{config,run});
      window.advance=(stage,calls,has_rules)=>{
        const events=calls.map(key=>key==="output"
          ? {phase:"enrich",kind:"phase_output"}
          : {phase:"enrich",kind:"call_started",call:{stage:key}});
        graph.updateRun({...run,map_progress:{stage,has_rules,reviewer:"judge",
          knowledge_reads:has_rules?1:0}},events);
      };
      advance("ocr_gate",["ocr_agent"],true);
    }""", factory_preset("standard"))
    lane = page.locator(".workflow-lane[data-lane=enrich]")
    def green():
        return lane.locator("[data-progress=passed]").evaluate_all("els=>els.map(e=>e.dataset.step)")
    assert "use_kb" in green() and "code_research" not in green()
    page.evaluate("advance('gate',['research','output'],false)")
    assert "use_kb" not in green() and "code_research" in green()
    page.evaluate("advance('gate',['research','output'],true)")
    assert "use_kb" in green()
    page.evaluate("advance('knowledge',['knowledge'],true)")
    expect(lane.locator("[data-step=use_kb]")).to_have_attribute("data-run-state", "running")
    assert "use_kb" not in green()
    page.evaluate("advance('gate',['knowledge','output'],true)")
    assert "use_kb" in green() and "code_research" not in green()
