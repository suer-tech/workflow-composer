"""On-demand Story history. Only public workflow outputs and explicit notes are journal entries."""

import hashlib
import json
import zlib
from contextlib import closing
from pathlib import Path, PurePosixPath

from .engine_storage import tx
from .redaction import mask


def save_version(store, text):
    """Keep immutable content even if the same attempt writes the same name again."""
    data = text.encode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    content = zlib.compress(data, level=3)
    with tx(store) as db:
        db.execute("INSERT OR IGNORE INTO story_versions(digest,content) VALUES (?,?)", (digest, content))
    return digest


_OUTPUTS = {
    "enrich": "context_pack.md", "architect": "architecture.md", "plan": "plan.md",
    "test_first": "test_design.md", "build": "implementation.md", "verify": "verify.json",
    "review": "review.json", "complete": "summary_report.md",
}
_FILTERS = ("id", "phase", "section", "kind", "attempt_id", "name", "agent", "stage", "outcome", "status")
_MISSING = "Эта версия файла недоступна. Сохранилась только запись журнала."
_DECISIONS = {
    "story_approval": "Согласование Story", "quality_intervention": "Уточнение по проверке",
    "gate": "Проверка результата", "manual_review": "Ручное Review", "approve": "Согласование работы",
    "factory_route": "Выбор маршрута", "attempt_limit": "Повтор фазы", "correction_limit": "Исчерпаны попытки исправления",
    "brief_answer": "Ответ на вопрос", "hierarchy": "Разбиение на Story", "offer_review": "Запуск Review",
    "scope_choices": "Уточнение требований", "operation_failed": "Восстановление работы",
}
_ACTIONS = {
    "answer": "Получен ответ", "accept": "Принято", "reject": "Отклонено", "pass": "Принято",
    "rework": "На доработку", "retry": "Повторить", "extend": "Продолжить", "stop": "Остановить",
    "skip": "Пропустить", "review": "Запустить Review", "resolve_scope": "Выбран объём работы",
    "architect": "Передать в Architect",
}


def _number(value, minimum=0):
    if isinstance(value, str) and value.isdecimal():
        value = int(value)
    if type(value) is not int or value < minimum:
        raise ValueError(f"Ожидалось целое число от {minimum}.")
    return value


def _short(text):
    return " ".join(text[:400].split())[:240]


def _format(data):
    return mask(json.dumps(data, ensure_ascii=False, indent=2))


def _visible_text(text, needle):
    # A full search often misses many megabytes of output. Skip expensive masking
    # on misses, but always mask before selecting excerpts or returning matches.
    if needle and needle not in text.casefold() and needle not in "[redacted]":
        return ""
    return mask(text)


def _legacy_file(workspace, run_id, sid, attempt, name, path):
    """A past event may name a file, but cannot authorize arbitrary workspace reads."""
    if (not path or not workspace or any(value in (".", "..") or "/" in value or "\\" in value or ":" in value
                                          for value in (run_id, attempt or ""))):
        return None
    root = PurePosixPath(".wf-composer", "runs", run_id)
    scope = hashlib.sha256(sid.encode()).hexdigest()[:20] if sid else "task"
    expected = [root / scope / attempt / name, root / attempt / name] if attempt else []
    if name == "summary_report.md":
        expected.append(root / name)
    if path not in {p.as_posix() for p in expected}:
        return None
    try:
        workspace = Path(workspace).resolve(strict=True)
        candidate = workspace / path
        if (candidate.is_relative_to(workspace) and candidate.resolve(strict=True) == candidate
                and candidate.is_file() and candidate.stat().st_nlink == 1):
            return candidate
    except (OSError, ValueError, RuntimeError):
        pass
    return None


class _Journal:
    def __init__(self, db, run_id, sid, allowed):
        self.db = db
        self.run_id = run_id
        self.sid = sid
        self.allowed = allowed
        self.all_stories = allowed is None and not sid
        self.entries = []
        self.texts = {}
        self.files = {}
        self.attempts = {}
        self.started = {}
        self.related = {}
        self.versions = {}
        self.check_refs = {}
        self.last_path = {}
        # Use the pinned assignment. Never fetch model requests, session transcripts or the private queue.
        run = db.execute("""SELECT workspace,created_at,status,
                json_extract(state_json,'$.task.prompt') AS assignment,
                json_extract(state_json,'$.task.id') AS task_id,
                json_extract(state_json,'$.queue[0].id') AS current_attempt,
                json_extract(state_json,'$.decision.decision_id') AS waiting,
                json_extract(state_json,'$.stories') AS stories,
                json_extract(state_json,'$.findings') AS findings,
                json_extract(state_json,'$.artifacts') AS artifacts
            FROM runs WHERE run_id=?""", (run_id,)).fetchone()
        if not run:
            raise KeyError(run_id)
        self.workspace = run["workspace"]
        self.active = run["current_attempt"]
        self.waiting = run["waiting"]
        self.status = run["status"]
        stories = json.loads(run["stories"] or "[]")
        self.stories = [{"id": s["id"], "title": mask(s.get("title") or s["id"])}
                        for s in stories if allowed is None or s["id"] == sid]
        if run["assignment"]:
            if self._permitted("@task"):
                self._add("assignment:task","assignment","assignment",None,None,None,run["created_at"],
                          "Постановка задачи",mask(run["assignment"],binary=True))
            for story in stories:
                if not self._visible(story["id"]) or not self._permitted("@story"):
                    continue
                # A flat task uses the assignment itself as a synthetic Story.
                if story["id"] == run["task_id"] and story.get("description")==run["assignment"]:
                    continue
                details = {k:story[k] for k in ("id","title","description","acceptance","acceptance_criteria","criteria")
                           if k in story}
                self._add("assignment:story:"+story["id"], "assignment","assignment",None,story["id"],None,
                          run["created_at"], "Story "+story["id"],_format(details))
        self._events()
        self._results(run["created_at"])
        self._findings(json.loads(run["findings"] or "[]"))
        # Very early runs can have a latest path in state without an artifact event.
        for owner, links in json.loads(run["artifacts"] or "{}").items():
            if not self._visible(owner or None):
                continue
            for name, path in links.items():
                if path in self.last_path or not self._permitted(name):
                    continue
                attempt = PurePosixPath(path).parent.name
                entry = self.attempts.get(attempt)
                if entry and entry["story_id"] == (owner or None):
                    info = {"name": name, "path": path}
                    self._artifact(f"file:{attempt}:{name}", entry["phase"], owner or None,
                                   attempt, entry["created_at"], info)
        # Older stores may give several writes the same timestamp.
        self.entries.reverse()
        self.entries.sort(key=lambda i: i["created_at"], reverse=True)

    def _visible(self, sid):
        return self.all_stories or not sid or sid == self.sid

    def _permitted(self, name):
        return self.allowed is None or name in self.allowed

    def _unfinished(self, attempt):
        if attempt == self.active and self.status in ("running", "waiting", "failed", "stopped"):
            return self.status
        return "interrupted"

    def _add(self, key, section, kind, phase, sid, attempt, stamp, title, text="", **fields):
        entry = {"id": key, "section": section, "kind": kind, "phase": phase, "story_id": sid,
                 "attempt_id": attempt, "created_at": stamp, "title": mask(title),
                 "summary": _short(text), **fields}
        self.entries.append(entry)
        self.texts[key] = text
        return entry

    def _events(self):
        # Select a narrow set of structured events. call_started includes a private
        # request and response and is deliberately never part of this query.
        pending = {}
        rows = self.db.execute("""SELECT id,phase,story_id,kind,created_at,
            CASE kind WHEN 'waiting' THEN json_object(
                'decision_id', json_extract(payload,'$.decision_id'), 'kind',json_extract(payload,'$.kind'))
            WHEN 'decision' THEN json_object(
                'decision_id',json_extract(payload,'$.decision_id'), 'action',json_extract(payload,'$.action'),
                'note',json_extract(payload,'$.args.note'), 'answer',json_extract(payload,'$.args.answer'),
                'feedback',json_extract(payload,'$.args.feedback'), 'targets',json_extract(payload,'$.args.story_ids'),
                'routes',json_extract(payload,'$.args.return_phases'), 'phase',json_extract(payload,'$.args.phase'))
            ELSE payload END AS payload
            FROM events WHERE run_id=? AND (? OR story_id IS NULL OR story_id=?
                OR (kind='artifact' AND (json_extract(payload,'$.shared_environment')=1
                                      OR json_extract(payload,'$.shared_intake')=1)))
            AND (kind IN ('phase_started','phase_completed','phase_rejected','artifact','story_note','story_access',
                          'waiting','decision','build_route','verify_route','review_route','environment_recovery','environment_setup')
                 OR (kind='agent_message' AND json_type(payload,'$.check')='object'))
            ORDER BY id""",
            (self.run_id, self.all_stories, self.sid))
        for row in rows:
            data = json.loads(row["payload"])
            key = "e" + str(row["id"])
            phase, sid, stamp = row["phase"], row["story_id"], row["created_at"]
            attempt = data.get("attempt_id") or self.started.get((sid, phase))
            if row["kind"] == "phase_started":
                if attempt:
                    self.started[sid, phase] = attempt
                    self.attempts[attempt] = self._add(
                        "attempt:" + attempt, "attempts", "attempt", phase, sid, attempt,
                        stamp, phase or "Этап", outcome=self._unfinished(attempt), revision_of=data.get("revision_of"))
            elif row["kind"] in ("phase_completed", "phase_rejected"):
                if attempt in self.attempts:
                    self.attempts[attempt]["outcome"] = "accepted" if row["kind"] == "phase_completed" else "rejected"
            elif row["kind"] == "artifact":
                if not attempt and data.get("path"):
                    attempt = PurePosixPath(data["path"]).parent.name
                self._artifact(key, phase, None if data.get("shared_environment") or data.get("shared_intake") else sid, attempt, stamp, data)
            elif row["kind"] == "agent_message":
                check = data["check"]
                attempt = check.get("attempt_id") or attempt
                if check.get("status") not in ("passed","failed"):
                    continue
                title = " · ".join(str(check[k]) for k in ("purpose","project","status") if check.get(k))
                details = {k:check[k] for k in ("purpose","project","files","exit_code","status","snapshot",
                                                "after","truncated","output_size") if k in check}
                entry = self._add(key,"checks","check",phase,sid,attempt,stamp,title,_format(details),
                                  status=check["status"],call_id=data.get("call_id"))
                entry["summary"] = _short(mask(", ".join(check.get("files", ())) or title))
                if version := check.get("output_version"):
                    entry["available"] = True
                    self.files[key] = {"version":version}
                    self.check_refs["check:" + attempt + ":" + version] = key
            elif row["kind"] == "waiting":
                stage = data.get("kind")
                pending[data["decision_id"]] = (phase, sid, attempt, stage)
                if data["decision_id"] and data["decision_id"] == self.waiting:
                    self._add(key, "notes", "decision", phase, sid, attempt, stamp,
                              _DECISIONS.get(stage, "Ожидает решения"), "Решение ещё не принято.",
                              important=True, stage=stage, status="waiting")
            elif row["kind"] == "decision":
                if origin := pending.pop(data["decision_id"], None):
                    self._decision(key, stamp, origin, data)
            elif row["kind"] in ("environment_recovery", "environment_setup"):
                if not self._permitted("environment.json"):
                    continue
                status = data.get("status")
                if status in ("started", "diagnosing", "installing", "retrying"):
                    continue
                label = "Подготовка окружения" if row["kind"] == "environment_setup" else "Диагностика окружения"
                detail = data.get("reason") or data.get("text") or ""
                self._add(key, "notes", "decision", phase, sid, attempt, stamp,
                          label + (" · " + data["purpose"] if data.get("purpose") else ""), mask(detail),
                          important=True, stage=row["kind"], status=status, call_id=data.get("call_id"))
            elif row["kind"] in ("build_route", "verify_route", "review_route"):
                if self._permitted(_OUTPUTS.get(phase)):
                    route = data.get("route")
                    text = mask(data.get("reason") or data.get("text") or "")
                    self._add(key, "notes", "decision", phase, sid, attempt, stamp,
                              f"Маршрут · {phase} → {route}", text, important=True,
                              stage=row["kind"], actor=data.get("actor", "agent"), status="decided", action=route,
                              reviewed_attempt=data.get("reviewed_attempt"), reviewed_attempts=data.get("reviewed_attempts", []),
                              proposed_route=data.get("proposed_route"))
            else:
                note = row["kind"] == "story_note"
                tool = data.get("tool")
                title = data.get("title") or ("Важная заметка" if note else {
                    "story_overview": "Оглавление журнала", "story_search": "Поиск по журналу",
                    "project_journal": "История инцидентов проекта",
                    "story_read": "Чтение записи", "read_artifact": "Чтение артефакта",
                }.get(tool, "Чтение журнала"))
                fields = ("agent", "stage", "call_id", "action", "operation", "status", "access_action",
                          "tool", "entry_id", "source_attempt")
                meta = {k: mask(data[k]) for k in fields if isinstance(data.get(k), str)}
                if tool=="project_journal":
                    meta["refs"]=[mask(str(ref)) for ref in data.get("refs",[]) if ref]
                if not note:
                    if data.get("name") and self._permitted(data["name"]):
                        meta["source_name"] = mask(data["name"])
                    meta.update({k: data[k] for k in ("offset", "size", "count") if type(data.get(k)) is int})
                text = mask(data.get("text") or "") if note else _format(meta)
                item = self._add(key, "notes" if note else "access", row["kind"], phase, sid, attempt,
                                 stamp, title, text, important=note, **meta)
                if not note:
                    if tool in ("story_read", "read_artifact"):
                        target = meta.get("source_name") or meta.get("entry_id") or "Запись"
                        item["summary"] = (f"{target} · с позиции {meta.get('offset', 0)} "
                                           f"· {meta.get('size', 0)} симв.")
                    else:
                        item["summary"] = f"Получено записей · {meta.get('count', 0)}"

    def _decision(self, key, stamp, origin, data):
        phase, sid, attempt, stage = origin
        action = data.get("action")
        # A task-wide approval can return only selected Stories. Never expose
        # the list of other recipients or their individual routes.
        targets = data.get("targets") if stage == "approve" and action == "rework" else None
        if targets:
            if not isinstance(targets, list) or not all(isinstance(t, str) for t in targets):
                return
            if not self.all_stories and self.sid not in targets:
                return
            sid = targets[0] if len(targets) == 1 else self.sid
        comment = ""
        if stage in ("gate", "manual_review", "approve") and action in ("reject", "rework", "pass"):
            comment = data.get("feedback")
        elif action == "answer" and (stage == "quality_intervention" or
                                     stage == "brief_answer" and self._permitted("brief.md")):
            comment = data.get("answer")
        elif stage in ("story_approval", "factory_route", "operation_failed", "build_recovery"):
            comment = data.get("note")
        if not isinstance(comment, str) or (targets and len(targets) > 1 and not self.all_stories):
            comment = ""
        label = _ACTIONS.get(action, action) or "Решение"
        title = _DECISIONS.get(stage, stage or "Решение") + " · " + label
        if action == "rework":
            routes = data.get("routes")
            target = routes.get(sid) if isinstance(routes, dict) else None
            title += " → " + str(target or data.get("phase") or "build")
        self._add(key, "notes", "decision", phase, sid, attempt, stamp, title, mask(comment.strip() or title),
                  important=True, stage=stage, actor="human", status="decided", action=action)

    def _artifact(self, key, phase, sid, attempt, stamp, data):
        name, path, digest = data.get("name"), data.get("path"), data.get("version")
        if (not name or not self._permitted(name) or name in (".", "..") or
                any(c in name for c in "/\\:\x00")):
            return
        version = self.versions.get((sid, name), 0) + 1
        self.versions[sid, name] = version
        if path:
            old = self.last_path.get(path)
            if old and not self.files[old["id"]].get("version"):
                old.update(available=False, summary=_MISSING)
            self.last_path[path] = None
        if digest:
            available = bool(self.db.execute("SELECT 1 FROM story_versions WHERE digest=?", (digest,)).fetchone())
        else:
            available = bool(_legacy_file(self.workspace, self.run_id, sid, attempt, name, path))
        entry = self._add(key, "artifacts", "artifact", phase, sid, attempt, stamp, name,
                          name=name, version=version, available=available)
        entry["summary"] = f"Версия {version}" if available else _MISSING
        self.files[key] = data
        if path:
            self.last_path[path] = entry

    def _results(self, created_at):
        rows = self.db.execute("""SELECT json_extract(r.value,'$.attempt_id') AS attempt,
            json_extract(r.value,'$.phase') AS phase, json_extract(r.value,'$.story_id') AS sid,
            json_extract(r.value,'$.outcome') AS outcome, json_extract(r.value,'$.revision_of') AS revision,
            json_extract(r.value,'$.snapshot.tree') AS tree,
            json_extract(r.value,'$.result.decision.route') AS route,
            json_extract(r.value,'$.result.decision.reason') AS reason,
            json_extract(r.value,'$.result.fix_summary') AS summary,
            json_extract(r.value,'$.result.changed_paths') AS paths,
            json_extract(r.value,'$.result.test_files') AS tests,
            json_extract(r.value,'$.result.observations') AS observations,
            json_extract(r.value,'$.result.coverage') AS coverage,
            json_extract(r.value,'$.result.metrics') AS metrics,
            json_extract(r.value,'$.result.judgments') AS judgments,
            json_extract(r.value,'$.result.revision') AS revised,
            (SELECT json_group_array(json_object(
                'purpose',json_extract(c.value,'$.purpose'), 'exit_code',json_extract(c.value,'$.exit_code'),
                'cwd',json_extract(c.value,'$.cwd'), 'reused_from',json_extract(c.value,'$.reused_from')))
             FROM json_each(r.value,'$.result.checks') c WHERE c.type='object') AS checks,
            json_extract(r.value,'$.reviews') AS reviews
            FROM runs, json_each(state_json,'$.results') AS r WHERE run_id=?
            AND (? OR json_extract(r.value,'$.story_id') IS NULL OR json_extract(r.value,'$.story_id')=?)""",
            (self.run_id, self.all_stories, self.sid))
        for row in rows:
            attempt, phase, sid = row["attempt"], row["phase"], row["sid"]
            if not attempt:
                continue
            item = self.attempts.get(attempt)
            if item is None:
                item = self._add("attempt:" + attempt, "attempts", "attempt", phase, sid, attempt,
                                 created_at, phase or "Этап")
                self.attempts[attempt] = item
            outcome = row["outcome"] or ("rejected" if item.get("outcome") == "rejected" else "accepted")
            if outcome == "pending":
                outcome = self._unfinished(attempt)
            item.update(outcome=outcome, revision_of=row["revision"] or item.get("revision_of"))
            details = {k: item[k] for k in ("phase", "story_id", "attempt_id", "outcome", "revision_of")}
            if row["tree"]:
                details["tree"] = row["tree"]
            if self._permitted(_OUTPUTS.get(phase)):
                if row["route"]:
                    item["route"] = details["route"] = row["route"]
                reason = mask(row["reason"] or row["summary"] or "")
                if reason:
                    details["reason"] = reason
                    item["summary"] = _short(reason)
                for field in ("paths", "tests", "observations", "coverage", "metrics", "checks"):
                    if row[field] and row[field] != "[]":
                        details[field] = json.loads(row[field])
                for key in ("reviews", "judgments", "revised"):
                    if row[key] and row[key] != "[]":
                        values = json.loads(row[key])
                        details[key] = [
                            {k: review[k] for k in ("reviewer", "role", "verdict", "feedback", "issues",
                                                     "reviewed_attempt", "reviewed_attempts") if k in review}
                            for review in (values if isinstance(values, list) else [values]) if isinstance(review, dict)
                        ]
                if not item["summary"]:
                    checks = [f"{c['purpose']} · exit {c['exit_code']}" +
                              (f" · из журнала {c['reused_from'][:8]}" if c.get("reused_from") else "")
                              for c in details.get("checks", [])]
                    votes = [r["feedback"] for r in details.get("reviews", []) if isinstance(r.get("feedback"), str)]
                    lines = checks or votes or details.get("paths") or details.get("tests") or []
                    item["summary"] = _short(mask(", ".join(map(str, lines))))
            self.texts[item["id"]] = _format(details)

    def _findings(self, findings):
        for finding in findings:
            sid, phase = finding.get("story_id"), finding.get("phase")
            if not self._visible(sid) or not self._permitted(_OUTPUTS.get(phase)):
                continue
            history = finding.get("history") or []
            last = history[-1] if history else {}
            fid = finding["id"]
            details = {k: finding[k] for k in (
                "id", "text", "reviewer", "target", "status", "severity", "history") if k in finding}
            entry = self._add("finding:" + fid, "findings", "finding", phase, sid, last.get("attempt"),
                              last.get("at", ""), fid, _format(details), status=finding.get("status"),
                              severity=finding.get("severity"))
            entry["summary"] = _short(mask(finding.get("text") or ""))
            self.related[entry["id"]] = {h["attempt"] for h in history if h.get("attempt")}

    def text(self, entry, needle=""):
        key = entry["id"]
        if key not in self.files:
            return self.texts[key] or _format(entry)
        if not entry["available"]:
            return ""
        data = self.files[key]
        try:
            if digest := data.get("version"):
                row = self.db.execute("SELECT content FROM story_versions WHERE digest=?", (digest,)).fetchone()
                if row:
                    raw = zlib.decompress(row[0])
                    if hashlib.sha256(raw).hexdigest() == digest:
                        return _visible_text(raw.decode("utf-8"), needle)
            else:
                path = _legacy_file(self.workspace, self.run_id, entry["story_id"], entry["attempt_id"],
                                    entry["name"], data.get("path"))
                if path:
                    return _visible_text(path.read_text(encoding="utf-8"), needle)
        except (OSError, UnicodeError, zlib.error):
            pass
        entry.update(available=False, summary=_MISSING)
        return ""


def query(store, run_id, story_id, args, *, allowed=None):
    """Scope comes from the authenticated caller, never from tool-supplied arguments."""
    if (not isinstance(args, dict) or args.get("story_id", story_id) != story_id
            or story_id is not None and not isinstance(story_id, str)):
        raise ValueError("Нельзя менять Story внутри запроса.")
    action = args.get("action", "list")
    if action not in ("list", "search", "read"):
        raise ValueError("Выберите list, search или read.")
    offset = _number(args.get("offset", 0))
    read = action == "read"
    limit = min(_number(args.get("limit", 8192 if read else 40), 1), 65536 if read else 200)
    filters = {k: args[k] for k in _FILTERS if args.get(k)}
    if any(not isinstance(value, str) for value in filters.values()):
        raise ValueError("Ожидался текстовый фильтр журнала.")
    if args.get("version") is not None:
        filters["version"] = _number(args["version"], 1)
    if read and not (filters.get("id") or filters.get("name")):
        raise ValueError("Для чтения укажите id записи или имя артефакта.")
    query_text = args.get("query", "")
    if not isinstance(query_text, str) or action == "search" and not query_text.strip():
        raise ValueError("Для поиска укажите текст.")
    needle = query_text.strip().casefold()
    with closing(store.connect()) as db:
        db.execute("BEGIN")
        journal = _Journal(db, run_id, story_id, allowed)
        if read and filters.get("id") in journal.check_refs:
            filters["id"] = journal.check_refs[filters["id"]]
        items = []
        for item in journal.entries:
            # Each journal tool call records an access. Don't shift the agent's
            # own next page by inserting its preceding read at the top.
            if (allowed is not None and item["section"] == "access" and not read
                    and filters.get("section") != "access" and filters.get("kind") != "story_access"):
                continue
            if any(item.get(k) != v and not (k == "attempt_id" and v in journal.related.get(item["id"], ()))
                   for k, v in filters.items()):
                continue
            if read:
                text = journal.text(item)
                return {"item": item, "text": text[offset:offset+limit], "offset": offset, "total": len(text),
                        "next_offset": offset + limit if offset + limit < len(text) else None}
            if needle:
                text = journal.text(item, needle)
                index = text.casefold().find(needle)
                if index == -1 and needle not in (item["title"] + " " + item["summary"]).casefold():
                    continue
                if index >= 0:
                    start = max(0, index - 80)
                    item = dict(item, summary=_short(text[start:]), match_offset=index)
            items.append(item)
        if read:
            raise ValueError("Запись недоступна в этой Story.")
        page = {"items": items[offset:offset+limit], "offset": offset, "total": len(items),
                "next_offset": offset + limit if offset + limit < len(items) else None}
        if allowed is None:
            page["stories"] = journal.stories
            page["attempts"] = [{k: entry[k] for k in ("attempt_id", "phase", "story_id", "outcome")}
                                for entry in reversed(journal.attempts.values())]
        return page
