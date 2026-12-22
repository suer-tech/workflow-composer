import json
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pytest
from playwright.sync_api import expect

from test_ui_graph import graph_browser
from test_pipeline_content import Context
from wf_composer import phone
from wf_composer.config import factory_preset
from wf_composer.phase_content import execute_content


def test_deep_panel_asks_before_additional_rounds(tmp_path):
    replies = []
    for n in range(4):
        replies.extend([json.dumps([f"Q{n}"]), "Role A","Role B","Role C",f"Result {n}"])
    replies.append('["Open question"]')
    ctx = Context(tmp_path, "enrich", {"depth":"edge_cases","respondent":"ai_panel","code_research":False},
                  replies, [{"action":"more_questions"},{"action":"finish_brief"}])
    result = execute_content(ctx, "enrich")
    assert [r[0] for r in ctx.requests] == ["brief_round","brief_round"]
    assert [r[3]["rounds"] for r in ctx.requests] == [3,4]
    assert "Result 3" in result and "Open question" in result
    assert "not approved" in result and len(ctx.prompts)==21


def request(listener, path, body=None, token=None, origin=None):
    headers = {"Authorization":"Bearer "+(token or listener.token),
               "Content-Type":"application/json","Origin":origin or listener.origin}
    req = Request(listener.origin+path, data=json.dumps(body).encode() if body is not None else None,headers=headers)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with urlopen(req, context=context,timeout=4) as response:
        return json.load(response)


def test_phone_view_and_control_scoped_to_run(graph_browser,monkeypatch):
    page,app,_,tid = graph_browser
    monkeypatch.setattr(phone,"addresses",lambda:["127.0.0.1"])
    app.engine.runner = lambda **kwargs: dict(status="ok",text=json.dumps(["Согласовать формат?"]))
    config = factory_preset("fast")
    for key, phase in config["phases"].items():
        phase["enabled"] = key == "enrich"
    config["phases"]["enrich"]["settings"].update(briefing=True,respondent="human",depth="short",code_research=False)
    rid = app.engine.start(tid,config)
    page.reload()
    page.get_by_role("button",name="Сведения о запуске",exact=True).click()
    page.get_by_role("button",name="Телефон",exact=True).click()
    dialog = page.get_by_role("dialog",name="Доступ с телефона")
    dialog.get_by_role("button",name="Открыть просмотр на час").click()
    expect(dialog.locator("img")).to_be_visible()
    assert dialog.locator("img").evaluate("img=>img.naturalWidth")>100
    listener=app.phone.current
    for path,body,options,code in [
        ("/api/session",None,{},404),("/api/runs/"+rid,{}, {},404),
        ("/view",{},{"token":"wrong"},403),("/view",{},{"origin":"https://other.invalid"},403),
        ("/command",{"action":"pause"},{},403)
    ]:
        with pytest.raises(HTTPError) as err:
            request(listener,path,body,**options)
        assert err.value.code == code
    snapshot=request(listener,"/view",{})
    assert "config" not in snapshot and "prompts" not in snapshot
    assert snapshot["decision"]["actions"]==[] and not snapshot["control"]
    assert snapshot["calls"][0]["stage"]=="briefing"
    with pytest.raises(ValueError):
        app.phone.manage(rid,{"action":"start","mode":"view","address":"0.0.0.0"})
    errors=[]
    with page.context.browser.new_context(ignore_https_errors=True, viewport={"width":375,"height":812}) as mobile:
        tab=mobile.new_page()
        tab.on("pageerror",lambda e: errors.append(str(e)))
        tab.goto(listener.url)
        expect(tab.locator("#mode")).to_have_text("Только просмотр")
        expect(tab.locator("#decision")).to_contain_text("Согласовать формат?")
        assert listener.token not in tab.url
        assert tab.evaluate("document.body.scrollWidth <= window.innerWidth")
        tab.get_by_role("button",name="Live Log").click()
        tab.locator("#log summary").first.click()
        expect(tab.locator("#log pre")).to_contain_text("Согласовать формат?")
        dialog.get_by_role("button",name="Отключить доступ").click()
        expect(dialog.get_by_role("button",name="Открыть просмотр на час")).to_be_visible()
        assert listener.revoked.is_set()
        with pytest.raises((URLError,OSError)):
            request(listener,"/view",{})
        dialog.get_by_label("Уровень доступа").select_option("control")
        dialog.get_by_role("button",name="Открыть управление на час").click()
        expect(dialog.locator("img")).to_be_visible()
        new=app.phone.current
        assert new.token!=listener.token
        with pytest.raises(HTTPError) as err:
            request(new,"/command",{"action":"answer","revision":0,"id":"old","text":"old"})
        assert err.value.code==409
        tab.goto(new.url)
        tab.on("dialog",lambda d:d.accept())
        tab.get_by_label("Ответ").fill("Согласовано")
        tab.get_by_role("button",name="Ответить").click()
        expect(tab.locator("#progress")).to_contain_text("Завершено",timeout=12000)
        assert app.engine.state(rid)["status"]=="done"
        new.expiry=time.time()-1
        with pytest.raises(HTTPError) as err:
            request(new,"/view",{})
        assert err.value.code==403
        assert not errors
