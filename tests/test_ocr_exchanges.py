"""Synthetic model traffic only. No server, provider or private document is needed."""
from datetime import datetime
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from wf_composer import factory_evidence, ocr_exchanges, ocr_source, ocr_tools
from wf_composer.pi_runner import pi_tools


def event(side, parent, uid, attempt=0, delivery="delivery"):
    return SimpleNamespace(step_name=side, status="ok", created_at=datetime(2026,1,1),
                           payload=dict(event_id=uid, parent=parent, delivery=delivery,
                                        attempt=attempt, artifact="sealed"))


def envelope(body, service="agent"):
    return dict(service=service, body=body)


def test_matching_by_span_and_attempt_and_no_data_in_list():
    events = [event("request", "A", 1), event("request", "B", 2),
              event("response", "B", 3), event("response", "A", 4),
              event("request", "A", 5, 1), event("response", "A", 6, 1),
              event("request", "C", 7), event("response", "C", 8)]
    payloads = {1: envelope(dict(model="gemini", messages=[{"role":"system","content":"instructions"}])),
                2: envelope(dict(model="jev", questions={"date":{"instructions":"filing only"}},
                                 state={"document":"private","fields":{"date":None}}), "llm_gateway"),
                3: envelope(dict(answers={"date":{"noul":0.65}}), "llm_gateway"),
                4: envelope(dict(choices=[dict(message=dict(tool_calls=[dict(function=dict(
                    name="final_result",arguments='{"date":null,"other":3}'))]))])),
                5: envelope(dict(model="gemini")), 6: envelope(dict(result={"date":None})),
                7: envelope(dict(input="private"),"web_search"), 8:envelope(dict(text="private"),"web_search")}
    def load(**args):
        return ocr_exchanges.selection(events, payloads.get, **args)
    index = load()
    assert [v["model"] for v in index["calls"]]==["gemini","jev","gemini"]
    assert index["calls"][1]["questions"] == ["date"]
    assert "private" not in str(index) and "instructions" not in str(index)
    first, jev, retry = [load(call=i) for i in (1,2,3)]
    assert ocr_exchanges.selection(events, payloads.get, 2, source_text="private")["text_comparison"]=="exact"
    assert ocr_exchanges.selection(events, payloads.get, 2, source_text="different")["text_comparison"]=="different"
    payloads[2]["body"]["state"]["document"]="a [external URL omitted] b"
    masked=ocr_exchanges.selection(events,payloads.get,2,source_text="a https://invalid/path b")
    assert masked["text_comparison"]=="matches_after_url_redaction"
    assert first["request"]["messages"][0]["content"]=="instructions"
    args = first["response"]["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
    assert json.loads(args)=={"date":None,"other":3}
    assert jev["request"]["questions"]["date"]["instructions"]=="filing only"
    assert jev["request"]["state"]["fields"]=={"date":None}
    assert jev["response"]["answers"]["date"]["noul"]==0.65
    assert retry["attempt"]==1 and retry["response"]["result"]["date"] is None
    assert "error" in load(call=4) and "error" in load(call=10)


def test_missing_expired_and_ambiguous_never_join_unrelated_events():
    events = [event("request",None,1),event("response",None,2),
              event("request","lost",3),event("response","lost",4),
              event("request","dup",5),event("request","dup",6),event("response","dup",7),
              event("request","diff",8),event("response","diff",9,delivery="other")]
    def read(uid):
        if uid == 4:
            raise OSError("private failure")
        return envelope(dict(model="example",text=str(uid)))
    listed = ocr_exchanges.selection(events, read)
    assert len(listed["calls"])==8
    assert all(not (v["request_available"] and v["response_available"]) for v in listed["calls"])
    part = ocr_exchanges.selection(events, read, 3)
    assert part["response_status"]=="unavailable" and listed["calls"][0]["response_status"]=="missing_event"
    assert part["request"] and part["response"] is None and "private failure" not in str(part)


def test_redaction_before_paging_and_preserved_business_fields():
    events=[event("request","p",1),event("response","p",2)]
    text = "дата " * 9000
    payloads = {1:envelope(dict(model="model", state=dict(document=text, headers={"x":"sensitive"},
        url="https://invalid/sensitive", api_key="sensitive", password="sensitive",
        extra="Bearer sensitive", image="sensitive", entry="data:image/jpeg;base64,c2Vuc2l0aXZl"),
        raw_response="sensitive", auth="sensitive")),
        2:envelope(dict(choices=[dict(message=dict(reasoning_details=["sensitive"],
        reasoning_content="sensitive", content=None, tool_calls=[dict(function=dict(
            arguments=json.dumps(dict(secret="sensitive",date=None,date_reasoning="allowed"))))]))]))}
    pages=[ocr_exchanges.selection(events,payloads.get,1,page) for page in [0,1]]
    assert pages[0]["more_pages"] and not pages[1]["more_pages"]
    assert "sensitive" not in str(pages) and "c2Vuc2l0aXZl" not in str(pages)
    body = json.loads("".join(v["fragment"] for v in pages))
    assert body["request"]["state"]["document"]==text
    args=body["response"]["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
    assert json.loads(args)=={"date":None,"date_reasoning":"allowed"}
    assert "error" in ocr_exchanges.selection(events,payloads.get,1,2)
    compile(ocr_source._model_reader(), "<reader>", "exec")


def test_full_trace_remains_accessible_past_compact_index_and_page_boundaries(monkeypatch):
    events = [event(side, i + 1, 2 * i + n) for i in range(25)
              for n, side in enumerate(("request", "response"))]
    model = "example/version." * 25 + "stable"
    questions = {f"field_{i}":{"instructions":"rule " * 4} for i in range(120)}
    question_data = dict(questions, api_key="sensitive", password="sensitive")
    question_data["x" * 800] = "sensitive"
    # A second pass of text regexes over JSON fragments used to eat the
    # closing quote after trailing whitespace in normal prose.
    document = "начало 🍀 " * 1000 + "basic "
    reply = "вывод\n" * 2500 + "конец"
    bodies = {48:envelope(dict(model=model, questions=question_data, state=dict(document=document))),
              49:envelope(dict(content=reply, fields=dict(binary="sensitive", value="X" * 1000)))}
    def read(uid):
        return bodies.get(uid, envelope(dict(model="small")))
    first = ocr_exchanges.selection(events, read)
    assert first["pages"] == 2 and first["more_pages"]
    last = ocr_exchanges.selection(events, read, page=1)
    assert not last["more_pages"] and last["calls"][0]["call"] == 25
    entry = last["calls"][0]
    assert entry["question_count"] == 120 and "questions" not in entry
    assert "model" not in entry and "call=25" in entry["full_view"]
    assert "sensitive" not in str(last)
    assert "error" in ocr_exchanges.selection(events, read, page=2)
    assert "error" in ocr_exchanges.selection(events, read, call=25, page=-1)
    assert "error" in ocr_exchanges.selection(events, read, call=True)
    monkeypatch.setattr(ocr_exchanges, "_PAGE", 3000)
    def fetch(page):
        result = ocr_exchanges.selection(events, read, 25, page)
        return ocr_exchanges.sanitize_selection(json.loads(json.dumps(result)))
    head = fetch(0)
    assert head["pages"] > 10
    pages = [head] + [fetch(n) for n in range(1, head["pages"])]
    data = "".join(p["fragment"] for p in pages)
    assert all(p["offset"] == n * 3000 and p["more_pages"] == (n < len(pages)-1)
               and p["total_chars"] == len(data) for n, p in enumerate(pages))
    assert "sensitive" not in data and "X" * 512 not in data
    pair = json.loads(data)
    assert pair["model"] == pair["request"]["model"] == model
    assert pair["questions"] == list(questions) and pair["request"]["questions"] == questions
    assert pair["request"]["state"]["document"] == document
    assert pair["response"]["content"] == reply
    assert pair["response"]["fields"] == {"value":"[binary omitted]"}
    for bad in (dict(head, offset=1), dict(head, pages=0), dict(head, more_pages=False),
                dict(head, fragment=head["fragment"][:-1]), {"fragment":"sensitive"}):
        with pytest.raises(ValueError):
            ocr_exchanges.sanitize_selection(bad)
    assert "sensitive" not in str(ocr_exchanges.sanitize_selection(dict(head, extra="sensitive")))


def test_model_pages_have_no_absolute_ceiling(monkeypatch):
    # Shrink pages rather than allocating hundreds of MB in a unit test.
    monkeypatch.setattr(ocr_exchanges, "_PAGE", 7)
    events = [event("request", 1, 1), event("response", 1, 2)]
    body = {1:envelope({"input":"long input " * 3000}), 2:envelope({"text":"tail"})}
    head = ocr_exchanges.selection(events, body.get, 1)
    assert head["pages"] > 4096
    page = ocr_exchanges.selection(events, body.get, 1, 4096)
    assert ocr_exchanges.sanitize_selection(page)["offset"] == 7 * 4096
    tail = ocr_exchanges.selection(events, body.get, 1, head["pages"] - 1)
    assert tail["offset"] + len(tail["fragment"]) == head["total_chars"]
    assert tail["fragment"].endswith("}}") or tail["fragment"] == "}"
    assert not tail["more_pages"]


def context(refs):
    return SimpleNamespace(state=dict(ocr_refs=refs), data={}, task=dict(project_id="p",ocr_run_id=refs[0]),
                           engine=SimpleNamespace(store=None))


def test_cache_is_local_to_worker_and_independent_of_role_limits(monkeypatch):
    uid, other = str(uuid4()), str(uuid4())
    ctx = context([uid, other])
    requests = []
    def fetch(store,pid,args):
        requests.append(args)
        return [dict(id=args["ids"][0],profile="p",text="private document",
                     selection=dict(call=args.get("call"),request={"input":"private request"}))]
    monkeypatch.setattr(ocr_source,"_read",fetch)
    executor = ocr_tools.Investigation(None,"p",dict(id=uid,profile="p",text="private document"),
                                       cache=ocr_tools.cache_for(ctx))
    result=executor("get_model_calls",{"call":1})
    assert executor.last_read==dict(server_reads=1,call=1,view="full")
    result["request"]["input"]="changed"
    judge = ocr_tools.reviewer_reader(ctx,"judge")
    assert judge("get_document",{})["text"]=="private document"
    assert judge("get_model_calls",{"call":1})["request"]["input"]=="private request"
    second = ocr_tools.reviewer_reader(ctx,"route")
    assert second("get_model_calls",{"call":1})["request"]["input"]=="private request"
    assert judge.last_read==second.last_read==dict(server_reads=0,call=1,view="full")
    assert len(requests)==1 and executor.calls==1
    assert ctx.data["ocr_review_calls"]==dict(judge=2,route=1)
    assert "private" not in json.dumps([ctx.state,ctx.data])
    second("get_model_calls",{"call":1,"ref":1})
    assert requests[-1]["ids"]==[other]
    second("get_model_calls",{"call":1,"page":1})
    second("get_model_calls",{})
    second("get_trace",dict(snapshot=1))
    assert "snapshot · 1" in ocr_tools.inspected(ctx,ocr_tools.NAMES)
    assert "call · 1" in ocr_tools.inspected(ctx,ocr_tools.NAMES)
    assert not ocr_tools.inspected(ctx,ocr_tools.enabled(["get_trace"]))
    assert len(requests)==5
    assert "private" not in json.dumps([ctx.state,ctx.data])
    resumed = ocr_tools.reviewer_reader(context([uid]),"judge")
    resumed("get_model_calls",{"call":1})
    assert len(requests)==7


@pytest.mark.parametrize("blocked",["get_model_calls","get_document","get_trace","get_processing"])
def test_permissions_and_arguments_are_checked_before_read_or_cache(monkeypatch,blocked):
    uid=str(uuid4())
    ctx=context([uid])
    monkeypatch.setattr(ocr_source,"_read",lambda *a:pytest.fail("unexpected SSH"))
    assert "get_model_calls" not in pi_tools(False,False,[],ocr=True,disabled=[blocked])
    assert "get_model_calls" not in [t["name"] for t in ocr_tools.definitions([blocked])]
    assert "error" in ocr_tools.reviewer_reader(ctx,"judge",[blocked])("get_model_calls",{"call":1})
    reader=ocr_tools.reviewer_reader(ctx,"allowed")
    for args in ({"call":0},{"call":True},{"call":"1"},{"ref":1},{"ref":uid},{"page":-1},{"id":uid},{"url":"x"}):
        assert "error" in reader("get_model_calls",args)


def test_nine_known_differences_despite_absent_retry_counters(monkeypatch):
    refs=[str(uuid4()) for _ in range(10)]
    ctx=context(refs)
    target=dict(null=True,issue=True,presence="present",retries=1)
    rows=[dict(id=ref,profile="rtk2",signal=(dict(null=True,issue=True,presence="absent")
                 if i<7 else dict(null=False,issue=False))) for i,ref in enumerate(refs[1:])]
    monkeypatch.setattr(ocr_source,"_read",lambda *a:rows)
    def sample():
        return factory_evidence.similar(ctx,"rtk2","date",target)
    assert sample()==dict(available=True,read=9,compared=9,matching=0,different=9,incomplete=0,
                          unreadable=0,presence={"absent":7},filled=2,field="date")
    rows.pop()
    rows[0]["signal"]=None
    rows[1]["signal"]=dict(null=True,issue=True,presence="present")
    rows[2]["signal"]=dict(target)
    rows.append(rows[2])
    s=sample()
    assert s["read"]==7 and s["unreadable"]==2 and s["incomplete"]==1
    assert s["matching"]==1 and s["different"]==5 and s["compared"]==6
