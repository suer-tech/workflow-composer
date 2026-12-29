"""Fixed OCR reader. Neither prompts nor workflow files can supply a shell command."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

from . import redaction


def redact(text):
    return redaction.mask(text, "[скрыто]", "[адрес скрыт]")


def _model_facts(value):
    # Model-authored labels such as key_findings and prompt_mismatch are meaningful.
    # The stricter filter for raw server records remains in the adapter.
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            name = key.casefold().replace("-", "_")
            if (name in {"prompt", "raw_response", "headers", "auth", "key", "base64"}
                    or name.endswith(("_key", "_auth", "_url", "_cookie"))
                    or redaction.sensitive(key + "=value")):
                continue
            result[redact(key)] = _model_facts(item)
        return result
    if isinstance(value, list):
        return [_model_facts(item) for item in value]
    return redact(value) if isinstance(value, str) else value


def evidence_lines(value):
    """Keep model-authored facts readable even when the model groups them by topic."""
    value = _model_facts(value)
    if isinstance(value, dict):
        items = [f"{redact(key)} — {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}"
                 for key, v in value.items()]
    else:
        items = value if isinstance(value, list) else [value]
    lines = (item.strip() if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
             for item in items if item is not None and item != {} and item != [])
    return list(dict.fromkeys(line for line in lines if line))


def evidence_sources(answer):
    # Some models place the primary processing ID inside the evidence object.
    facts = answer.get("evidence")
    groups = facts if isinstance(facts, list) else [facts]
    return [obj["pipeline_run_id"] for obj in (answer, *groups)
            if isinstance(obj, dict) and "pipeline_run_id" in obj and obj.get("ref", 0) == 0]


def _folder(store, pid):
    # A portable template cannot enable an SSH adapter in a different project.
    key = sha256((str(store.db_path) + "/" + pid).encode()).hexdigest()[:24]
    return Path.home() / ".workflow-composer" / "sources" / key


def bind(store, pid, helper):
    """Local operator action, intentionally not exposed through HTTP."""
    if not shutil.which("pwsh"):
        raise ValueError("Установите PowerShell 7 (pwsh)")
    raw = Path(helper).read_bytes()
    if b"function Invoke-OcrSsh" not in raw:
        raise ValueError("Ожидается функция Invoke-OcrSsh")
    root = _folder(store, pid)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    (root / "reader.ps1").write_bytes(raw)
    (root / "reader.sha256").write_text(sha256(raw).hexdigest(), encoding="ascii")


def connected(store, pid):
    root = _folder(store, pid)
    try:
        return bool(shutil.which("pwsh") and sha256((root / "reader.ps1").read_bytes()).hexdigest()
                    == (root / "reader.sha256").read_text("ascii"))
    except OSError:
        return False


# Executed by the existing OCR container. Only scoped, filtered data leaves it.
_HEADER = r'''
import base64, json, os, zlib
from datetime import datetime, timedelta
from sqlalchemy import select, tuple_
from ocr_platform.storage import repository, trace_store
from ocr_platform.storage.models import PipelineRun as Run, TextVersion, StructuredVersion, PipelineEvent

os.environ["OCR_TRACE_OPERATOR"] = "workflow-composer"
'''
# Both readers filter credentials with exactly the same implementation as local processing.
_COMMON = _HEADER + Path(redaction.__file__).read_text("ascii")
_READER = _COMMON + r'''
import re

def version(cls, col, run):
    return db.scalar(select(col).where(cls.pipeline_run_id==run.id).order_by(cls.id.desc()).limit(1))

def event_detail(step, payload):
    keys = ("result","fields","reason","issues","status","validation_status",
            "validation_issues","human_review_required","verdict")
    if step == "field_presence":
        keys = ("field","status","probability","threshold","attempts","model")
    return clean({k:payload[k] for k in keys if k in payload})

def snapshot_page(row, index, page):
    meta = (row.payload or {}) if row is not None else {}
    if (row is None or row.step_name not in ("fields","model_parsed","validation_result","extraction_review","field_presence") or
            meta.get("artifact") != "sealed" or not meta.get("event_id")):
        return {"error":"Snapshot unavailable. Use a snapshot number from get_trace."}
    payload = trace_store.read_private(row.pipeline_run_id,meta["event_id"],"workflow-composer-read")
    key = {"fields":"fields", "model_parsed":"result"}.get(row.step_name,"detail")
    detail = event_detail(row.step_name, payload)
    values = detail if key=="detail" else detail.get(key)
    if not isinstance(values,dict):
        return {"error":"No structured fields in this snapshot."}
    # Keep related fields together. Only unusually large single values need fragments.
    pages, group, size = [], {}, 0
    chunk = 24000  # transport frame, not a limit on the snapshot or number of pages
    for k,v in values.items():
        encoded = json.dumps(v,ensure_ascii=False)
        length = len(k) + len(encoded) + 6
        if group and size + length > chunk:
            pages.append({key:group})
            group, size = {}, 0
        if length > chunk:
            pages.extend(dict(field=k,fragment=encoded[i:i+chunk],offset=i)
                         for i in range(0,len(encoded),chunk))
        else:
            group[k] = v
            size += length
    if group or not pages:
        pages.append({key:group})
    if page >= len(pages):
        return {"error":"Unknown snapshot page","pages":len(pages)}
    return dict(snapshot=index,step=row.step_name,at=row.created_at.isoformat(),
                reason=detail.get("reason") if key!="detail" else None,page=page,pages=len(pages),total_fields=len(values),
                more_pages=page+1<len(pages),**pages[page])

def snapshot(run):
    if args.get("signal_field"):
        # The comparison needs no OCR text, field values, or trace payloads.
        fields = version(StructuredVersion, StructuredVersion.data, run)
        field = fields.get(args["signal_field"]) if isinstance(fields,dict) else None
        signal = None
        if isinstance(field,dict):
            signal = dict(issue=bool(field.get("validation_issue")))
            if "value" in field:
                signal["null"] = field["value"] is None
            if type(field.get("empty_field_retries")) is int:
                signal["retries"] = field["empty_field_retries"]
            presence = field.get("presence_check")
            if isinstance(presence,dict) and presence.get("status") in (
                    "present","absent","uncertain","unavailable","no_text","blocked"):
                signal["presence"] = presence["status"]
        return dict(id=run.id,profile=run.profile_id,signal=signal)
    if args.get("similar"):
        return dict(id=run.id, profile=run.profile_id, status=run.status,
                    finished=run.finished_at.isoformat(), retries=run.retry_count)
    q = select(PipelineEvent).where(PipelineEvent.pipeline_run_id==run.id).order_by(
        PipelineEvent.created_at.desc(),PipelineEvent.id.desc()).limit(161)
    if "snapshot" in args:
        index = args["snapshot"]
        row = db.scalar(q.offset(index).limit(1))
        return dict(id=run.id,profile=run.profile_id,selection=snapshot_page(row,index,args["page"]))
    text = clean(version(TextVersion, TextVersion.text, run) or "")
    fields = clean(version(StructuredVersion, StructuredVersion.data, run))
    if args.get("steps"):
        q = q.where(PipelineEvent.step_name.in_(args["steps"]))
    q = q.offset(args.get("offset",0))
    events = []
    # A single processing may contain several full attempts. Keep their snapshots
    # together instead of spending the model's tool budget fetching each one.
    # A multi-document poll keeps its original per-document budget.
    single = len(args.get("ids", ())) == 1 and args.get("limit") == 1
    remaining = 64000 if single else 12000
    more = False
    for index,row in enumerate(db.scalars(q),args.get("offset",0)):
        if len(events)==160:
            more = True
            break
        meta = row.payload or {}
        step = row.step_name
        event = dict(step=step,status=row.status,at=row.created_at.isoformat())
        for key in ("attempt","delivery","revision","provider_code","failure_kind","duration_ms","model","route","codes"):
            if key in meta:
                event[key] = clean(meta[key])
        if step == "quality_signal" and type(meta.get("review")) is bool:
            event["review"] = meta["review"]
        if step == "quality_signal" and row.status == "schema_check":
            codes = event.pop("codes", None)
            names = meta.get("names")
            if (isinstance(codes, list) and isinstance(names, list) and len(codes) == len(names)+1
                    and isinstance(codes[0], str) and re.fullmatch(r"[a-f0-9]{16}", codes[0])
                    and meta.get("service") in ("agent", "gateway")
                    and all(isinstance(n,str) and re.fullmatch(r"[a-z][a-z0-9_]{0,62}",n) for n in names)
                    and all(c in ("missing_key","object_expected","enum","invalid_type") for c in codes[1:])):
                event.update(schema_id=codes[0], service=meta["service"],
                             schema_issues=[dict(field=n,reason=c) for n,c in zip(names,codes[1:])])
        if (step in ("model_parsed","fields","validation_result","extraction_review","field_presence")
                and meta.get("artifact") == "sealed" and meta.get("event_id")):
            if not args.get("steps"):
                event["snapshot"] = index
            if remaining <= 0:
                event["omitted"] = True
                events.append(event)
                continue
            try:
                payload = trace_store.read_private(run.id,meta["event_id"],"workflow-composer-read")
                detail = event_detail(step, payload)
                # Filter before the event budget. A full snapshot can otherwise
                # hide every attempt at the one field under investigation.
                field = args.get("field")
                if field:
                    for key in ("fields","result"):
                        if key in detail:
                            values = detail.pop(key)
                            if isinstance(values,dict):
                                detail[key] = {field:values[field]} if field in values else {}
                            else:
                                event["omitted"] = True
                    if step == "field_presence" and detail.get("field") != field:
                        detail = {}
                    for key in ("issues","validation_issues"):
                        if isinstance(detail.get(key),list):
                            detail[key] = [i for i in detail[key] if isinstance(i,dict) and
                                           i.get("field",i.get("field_name")) == field]
                size = len(json.dumps(detail,ensure_ascii=False))
                if size <= remaining:
                    event["detail"] = detail
                    remaining -= size
                else:
                    event["omitted"] = True
            except Exception:
                event["unavailable"] = True
        events.append(event)
    return dict(id=run.id,profile=run.profile_id,status=run.status,document=run.document_id,
        processor_version=getattr(run,"processor_version",None),
        started=run.started_at.isoformat() if run.started_at else None,finished=run.finished_at.isoformat(),
        text=text,truncated=False,fields=fields,events=events[::-1],
        retries=run.retry_count, more_events=more)

with repository.get_session() as db:
    q=select(Run).where(Run.finished_at.is_not(None))
    if args.get("similar"):
        anchor=db.get(Run,args["ids"][0])
        q=q.where(Run.profile_id==anchor.profile_id, Run.id!=anchor.id)
        q=q.order_by(Run.finished_at.desc(),Run.id.desc())
    elif args["ids"]:
        q=q.where(Run.id.in_(args["ids"]))
    elif args["cursor"]:
        stamp,uid=args["cursor"]
        q=q.where(tuple_(Run.finished_at,Run.id) > tuple_(datetime.fromisoformat(stamp),uid))
    elif args.get("since"):
        q=q.where(Run.finished_at >= datetime.fromisoformat(args["since"]))
    else:
        q=q.where(Run.finished_at >= datetime.utcnow()-timedelta(minutes=args["minutes"]))
    if not args.get("similar"):
        q=q.order_by(Run.finished_at,Run.id)
    rows = db.scalars(q.limit(args["limit"])).all()
    result = [snapshot(run) for run in rows]
'''
_FOOTER = r'''
encoded=base64.b64encode(zlib.compress(json.dumps(result,ensure_ascii=False).encode())).decode()
for i in range(0,len(encoded),1500):
    print("OCR_DATA="+encoded[i:i+1500])
'''


_READER += _FOOTER

_HISTORY = _HEADER + Path(__file__).with_name("ocr_history_search.py").read_text("utf8") + """
from ocr_platform.storage.models import HumanReviewTask
with repository.get_session() as db:
    result = search(db, Run, PipelineEvent, args, HumanReviewTask)
""" + _FOOTER


def _model_reader():
    # Keep the remote implementation importable for tests and independent of Composer.
    source = Path(__file__).with_name("ocr_exchanges.py").read_text("ascii")
    return _COMMON + source + r'''
with repository.get_session() as db:
    run = db.scalar(select(Run).where(Run.id==args["ids"][0], Run.finished_at.is_not(None)))
    result = []
    if run is not None:
        events = db.scalars(select(PipelineEvent).where(PipelineEvent.pipeline_run_id==run.id,
            PipelineEvent.step_name.in_(("request","response"))).order_by(
            PipelineEvent.created_at, PipelineEvent.id)).all()
        def read(event_id):
            return trace_store.read_private(run.id, event_id, "workflow-composer-read")
        text = db.scalar(select(TextVersion.text).where(TextVersion.pipeline_run_id==run.id)
                         .order_by(TextVersion.id.desc()).limit(1))
        if args.get("replay"):
            # Only the internal offline runner requests the pinned input and all sanitized pairs.
            pairs = [_item(i, group, read, True, text) for i, group in enumerate(_groups(events), 1)]
            body = dict(text=text, calls=[p for p in pairs if p is not None])
        else:
            body = selection(events, read, args.get("call"), args["page"], text)
        result.append(dict(id=run.id,profile=run.profile_id,selection=body))
''' + _FOOTER


_OBSERVATIONS = _HEADER + r'''
with repository.get_session() as db:
    q=select(Run).where(Run.profile_id==args["profile"],Run.finished_at.is_not(None))
    if args["cursor"]:
        stamp,uid=args["cursor"]
        q=q.where(tuple_(Run.finished_at,Run.id) > tuple_(datetime.fromisoformat(stamp),uid))
    else:
        q=q.where(Run.finished_at>=datetime.fromisoformat(args["since"]))
    result=[dict(id=str(r.id),document=str(r.document_id or ""),at=r.finished_at.isoformat(),
                 processor=str(getattr(r,"processor_version",None) or ""))
            for r in db.scalars(q.order_by(Run.finished_at,Run.id).limit(200))]
''' + _FOOTER


def _read(store, pid, args):
    import zlib
    if not connected(store, pid):
        raise ValueError("Источник OCR не привязан к этому проекту на текущей машине")
    # Selector values are data, never command or SQL fragments.
    reader = _HISTORY if args.get("history") else _model_reader() if args.get("model_calls") else _READER
    if args.get("journal"):
        reader = _OBSERVATIONS
    command = ("set -eu\ncd /opt/ocr-platform/OCR-document-parser\n"
               "docker compose exec -T -e PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=15000' "
               "api python -B - <<'PY'\nimport json\nargs=json.loads(" + repr(json.dumps(args)) + ")\n" + reader + "\nPY\n")
    try:
        proc = subprocess.run([shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-Command",
            "$ErrorActionPreference='Stop'; . ./reader.ps1; Invoke-OcrSsh -Script ([Console]::In.ReadToEnd())"],
            cwd=_folder(store, pid), input=command.encode(), capture_output=True, timeout=100)
        lines = proc.stdout.splitlines()
        if proc.returncode or b"REMOTE_EXIT=0" not in lines:
            raise ValueError
        data = b"".join(line[9:] for line in lines if line.startswith(b"OCR_DATA="))
        return json.loads(zlib.decompress(base64.b64decode(data, validate=True)))
    except (OSError, ValueError, zlib.error, subprocess.TimeoutExpired):
        raise ValueError("Не удалось прочитать OCR. Проверьте локальный SSH-профиль, доступ к API и трассировке.") from None


def _run_links(word):
    try:
        link = urlsplit(word)
    except ValueError:
        return
    parts = link.path.strip("/").split("/")
    if len(parts) == 1 or parts[-2] in ("runs", "run", "trace", "pipeline_runs"):
        yield parts[-1]
    for key, value in parse_qsl(link.query):
        if key in ("pipeline_run_id", "trace", "run_id", "id"):
            yield value


def identifiers(notification):
    """Read canonical processing IDs from structured keys and links, never bare document UUIDs."""
    tokens = notification.lower().translate(str.maketrans({c: " " for c in "{}[](),;\"'<>"})).split()
    ids = {}
    for i, word in enumerate(tokens):
        if word.startswith(("https://", "http://")):
            values = _run_links(word)
        elif word.startswith(("pipeline_run_id", "/trace")):
            key = "pipeline_run_id" if word.startswith("pipeline_run_id") else "/trace"
            tail = word[len(key):]
            if key == "pipeline_run_id" and not tail:
                tail = tokens[i+1] if i+1 < len(tokens) else ""
            if key == "pipeline_run_id" and not tail.startswith((":", "=")):
                continue
            if tail and tail[0] not in "/?=:":
                continue
            value = tail[1:] if tail else ""
            if not value:
                index = i + (2 if word == "pipeline_run_id" else 1)
                value = tokens[index] if index < len(tokens) else ""
            values = [value]
        else:
            continue
        for value in values:
            value = value.rstrip(".!?")
            if len(value) != 36:
                continue
            try:
                if str(UUID(value)) == value:
                    ids[value] = None
            except ValueError:
                continue
    return list(ids)


def collect(store, project, opts, cursor, notification):
    ids = identifiers(notification)
    if notification and not ids:
        raise ValueError("Укажите полный pipeline_run_id или /trace с UUID обработки")
    if len(ids) > opts["limit"]:
        raise ValueError("В уведомлении больше обработок, чем разрешено за одну проверку")
    rows = _read(store, project["id"], dict(ids=ids, cursor=json.loads(cursor) if cursor and not notification else None,
                                            since=opts.get("since"), minutes=opts["interval"], limit=opts["limit"]))
    if ids and set(ids) != {row["id"] for row in rows}:
        raise ValueError("Не все запуски из уведомления завершены или найдены. Проверьте ID и повторите позже.")
    return scrub(rows)


def scrub(value):
    return redaction.clean(value, "[скрыто]", "[адрес скрыт]")


def forward(port, pid, notification, *, receipt=False):
    """Send only to the loopback instance, never follow redirects or use proxies."""
    from http.client import HTTPConnection
    origin = f"http://127.0.0.1:{port}"
    client = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        client.request("GET", "/api/session")
        token = json.loads(client.getresponse().read())["token"]
        client.request("POST", f"/api/projects/{pid}/factory-notify", json.dumps({"notification": notification}),
                       {"Origin": origin, "X-WF-Token": token, "Content-Type":"application/json"})
        response = client.getresponse()
        data = json.loads(response.read())
        if response.status != 200:
            raise ValueError(data.get("error", "Уведомление не принято"))
        return data if receipt else data["id"]
    finally:
        client.close()
