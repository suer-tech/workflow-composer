"""Persist page receipts and content fingerprints, never raw OCR data."""
from hashlib import sha256
import json

DETAIL_GAP = "Часть подробностей событий недоступна"
DOCUMENT_PAGE = 96_000
FIELDS_PAGE = 32_000
STEPS = {"fields": "fields", "model_parsed": "result", "validation_result": "detail",
         "extraction_review": "detail", "field_presence": "detail"}


def source_page(primary, key, page, data=None):
    """Split only after redaction. The first page is included in the initial prompt."""
    value = primary.get(key)
    if key == "text":
        encoded, size = value or "", DOCUMENT_PAGE
    else:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        size = FIELDS_PAGE
    pages = max(1, (len(encoded) + size - 1) // size)
    if not 0 <= page < pages:
        return {"error": "Unknown page", "pages": pages}
    offset = page * size
    result = dict(page=page, pages=pages, more_pages=page+1 < pages,
                  offset=offset, total_chars=len(encoded))
    if key == "text":
        result.update(text=encoded[offset:offset+size], truncated=bool(primary.get("truncated")))
    elif pages == 1:
        result["fields"] = value
    else:
        result["fragment"] = encoded[offset:offset+size]
    if data is not None and pages > 1:
        coverage = _coverage(data, primary)
        digest = sha256(encoded.encode()).hexdigest()
        receipt = coverage.get(key)
        if not receipt or receipt["digest"] != digest or receipt["pages"] != pages:
            receipt = coverage[key] = dict(digest=digest, pages=pages, seen=[])
        if page not in receipt["seen"]:
            receipt["seen"].append(page)
        _refresh(data, coverage)
    return result


def _coverage(data, primary):
    coverage = data.setdefault("ocr_coverage", {})
    if coverage.get("uid") != primary["id"]:
        coverage.clear()
        coverage.update(uid=primary["id"], snapshots={})
    return coverage


def _refresh(data, coverage):
    if "ocr_report" in data and "required" in coverage:
        refresh(data["ocr_report"], coverage)


def trace_page(data, primary, page, row):
    """Only unfiltered primary trace pages can account for missing events."""
    events = row.get("events")
    if (not page or not primary.get("more_events") or row.get("id") != primary.get("id")
            or not events or type(row.get("more_events")) is not bool):
        return
    coverage = _coverage(data, primary)
    pages = coverage.setdefault("trace", {})
    # Keep handles for subsequent snapshot reads, not event contents.
    missing = [{k: e[k] for k in ("snapshot", "step", "at", "omitted", "unavailable") if k in e}
               for e in events if e.get("omitted") or e.get("unavailable")]
    pages[str(page)] = dict(more=row["more_events"], missing=missing)
    _refresh(data, coverage)


def _event(primary, index, coverage):
    events = (primary.get("events") or ()) if index < 160 else (
        coverage.get("trace", {}).get(str(index // 160), {}).get("missing", ()))
    return next((e for e in events if e.get("snapshot") == index
                 and e.get("step") in STEPS and e.get("omitted")), None)


def received(data, primary, index, page, result):
    """Count complete pages of the original event, irrespective of read order."""
    coverage = _coverage(data, primary)
    event = _event(primary, index, coverage)
    if not event or event.get("unavailable") or result.get("error") or result.get("omitted"):
        return
    if (type(result.get("snapshot")) is not int or result["snapshot"] != index
            or type(result.get("page")) is not int or result["page"] != page
            or result.get("step") != event["step"]
            or event.get("at") and result.get("at") != event["at"]):
        return
    pages = result.get("pages")
    if (type(pages) is not int or not 0 <= page < pages
            or result.get("more_pages") is not (page + 1 < pages)):
        return
    values = result.get(STEPS[event["step"]])
    if not (isinstance(values, dict) and values or
            isinstance(result.get("fragment"), str) and result["fragment"] and result.get("field")):
        return
    number = str(index)
    entry = coverage["snapshots"].get(number)
    if not entry or entry["pages"] != pages or entry["at"] != event.get("at") or entry["step"] != event["step"]:
        entry = coverage["snapshots"][number] = dict(pages=pages, at=event.get("at"), step=event["step"], seen=[])
    if page not in entry["seen"]:
        entry["seen"].append(page)
    _refresh(data, coverage)


def assess(data, primary, eligible):
    coverage = _coverage(data, primary)
    for key in ("text","fields"):
        if source_page(primary, key, 0, data)["pages"] == 1:
            coverage.pop(key, None)
    gaps, required = [], []
    if not primary.get("text") or primary.get("truncated"):
        gaps.append("Текст отсутствует или обрезан")
    coverage["more_events"] = bool(primary.get("more_events"))
    if not (primary.get("fields") or primary.get("events")):
        gaps.append("Доступна неполная история обработки")
    for event in primary.get("events") or ():
        if not (event.get("omitted") or event.get("unavailable")):
            continue
        index = event.get("snapshot")
        if (event.get("unavailable") or type(index) is not int or index < 0
                or event.get("step") not in STEPS):
            if DETAIL_GAP not in gaps:
                gaps.append(DETAIL_GAP)
            continue
        entry = coverage["snapshots"].get(str(index))
        if entry and (entry["at"] != event.get("at") or entry["step"] != event["step"]):
            del coverage["snapshots"][str(index)]
        required.append(index)
    coverage.update(gaps=gaps, required=sorted(set(required)), eligible=eligible)
    refresh(data["ocr_report"], coverage)


def _gaps(coverage):
    missing = []
    gaps = list(coverage["gaps"])
    for key, tool in (("text","get_document"),("fields","get_processing")):
        receipt = coverage.get(key)
        if receipt and len(receipt["seen"]) < receipt["pages"]:
            seen = set(receipt["seen"])
            page = next(n for n in range(receipt["pages"]) if n not in seen)
            gaps.append(f"Не все данные прочитаны · {tool} page={page}")
    required = list(coverage["required"])
    if coverage.get("more_events"):
        pages = coverage.get("trace", {})
        number = 1
        while str(number) in pages:
            current = pages[str(number)]
            for event in current["missing"]:
                index = event.get("snapshot")
                if event.get("unavailable") or type(index) is not int or event.get("step") not in STEPS:
                    if DETAIL_GAP not in gaps:
                        gaps.append(DETAIL_GAP)
                else:
                    entry = coverage["snapshots"].get(str(index))
                    if entry and (entry["step"] != event["step"] or entry["at"] != event.get("at")):
                        missing.append(index)
                    else:
                        required.append(index)
            if not current["more"]:
                break
            number += 1
        else:
            gaps.append(f"Доступна неполная история обработки · get_trace page={number}")
    for index in required:
        entry = coverage["snapshots"].get(str(index))
        if not entry or len(set(entry["seen"])) != entry["pages"]:
            missing.append(index)
    if missing:
        gaps.append("Не прочитаны полностью снимки OCR · " + ", ".join(map(str, missing)))
    return gaps


def refresh(report, coverage):
    gaps = _gaps(coverage)
    report.update(gaps=gaps, proof=bool(coverage["eligible"] and not gaps))


def complete_source(data, uid):
    """Match the original adapter selection and primary tool reference, never a similar run."""
    coverage = data.get("ocr_coverage", {})
    refs = data.get("ocr_limits", {}).get("refs", [])
    return bool(uid and refs and refs[0] == uid == coverage.get("uid")
                and "required" in coverage and "gaps" in coverage and not _gaps(coverage))
