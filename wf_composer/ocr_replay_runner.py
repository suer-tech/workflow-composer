"""Child of ocr_replay. Read one trace from stdin and emit no command or OCR logs."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace


def _parsed(call):
    msg = call["response"]["choices"][0]["message"]
    tools = msg.get("tool_calls")
    return json.loads(tools[0]["function"]["arguments"] if tools else msg["content"])


class Archive:
    """Never use positional matching or invent a verdict for an unseen request."""

    def __init__(self, calls):
        self.calls = calls
        self.used = []
        self.missing = []
        self.rejected = []
        self.claims = []

    def take(self, entries, purpose):
        if len(entries) != 1:
            self.missing.append(purpose)
            return None
        call, parsed = entries[0]
        self.used.append(call["call"])
        return SimpleNamespace(parsed=parsed, winner_model=call["model"])

    def gateway(self, **kw):
        entries = []
        kind = kw["request_type"]
        for call in self.calls:
            if (call["call"] in self.used or call.get("service") != "llm_gateway"
                    or not call.get("response_available")):
                continue
            request = call.get("request") or {}
            if kind == "decisions":
                if (request.get("state", {}).get("fields") == kw["decisions_state"]["fields"]
                        and request.get("questions") == kw["decisions_questions"]):
                    entries.append((call, call["response"]))
                continue
            schema = request.get("response_format", {}).get("json_schema", {})
            target = kw["response_schema"]["json_schema"]
            if not schema or schema.get("name") != target["name"] or (
                    schema["schema"]["properties"].keys() != target["schema"]["properties"].keys()):
                continue
            try:
                data = _parsed(call)
                kw["validate_reply"](data, call["model"] not in kw["models"])
            except (ValueError, KeyError, TypeError, IndexError):
                self.rejected.append(call["call"])
                continue
            entries.append((call, data))
        reply = self.take(entries, kind)
        if reply and kind == "rtk3_components":
            self.claims = reply.parsed.get("claims") or []
        return reply

    async def combined(self, *args, **kw):
        from ocr_platform.services.extraction_agent import Rtk2Result
        entries = []
        for call in self.calls:
            if (call.get("service") != "agent" or not call.get("response_available")
                    or call["call"] in self.used):
                continue
            try:
                data = Rtk2Result.model_validate(_parsed(call))
            except (ValueError, KeyError, TypeError, IndexError):
                self.rejected.append(call["call"])
                continue
            entries.append((call, data))
        match = self.take(entries, "rtk2_combined")
        if not match:
            raise RuntimeError("No unique combined response")
        return SimpleNamespace(data=match.parsed)


def arithmetic(fields, claims):
    """Report relationships, not amounts. Only compare rows bound to the same contract."""
    rows = fields.get("claims") or []
    if not rows or len(rows) != len(claims):
        return {"comparable": False}
    from ocr_platform.services.rtk3_evidence import money, compact
    amounts, details = [], []
    for row, claim in zip(rows, claims):
        ref = (claim.get("contract") or {}).get("number")
        if not ref or compact(row.get("contract_number") or "") != compact(ref):
            return {"comparable": False}
        stated = money((claim.get("included_total") or {}).get("value"))
        calculated = money(row.get("claimed_amount"))
        costs = [money(c["amount"]) for c in claim.get("components", []) if c["kind"] == "contract_cost"]
        if stated is None or calculated is None:
            return {"comparable": False}
        amounts.append(stated)
        details.append(dict(matches_extracted_subtotal=calculated == stated,
                            excess_equals_contract_cost=calculated > stated and calculated-stated in costs))
    total = money(fields.get("total_claimed_amount"))
    return dict(comparable=True, rows=details,
                total_matches_extracted_subtotals=None if total is None else total == sum(amounts))


async def extract(source):
    from ocr_platform.orchestration.router import load_profile
    from ocr_platform.services import field_review, document_intel_service
    from ocr_platform.services.validation_service import profile_field_issues, review_requirement
    profile = source["profile"]
    cfg = load_profile(profile)
    archive = Archive(source["calls"])
    # No live transport, including in error paths or when reading retry suggestions.
    field_review.request_decision = field_review.request_presence = archive.gateway
    if profile == "rtk2":
        from ocr_platform.services import extraction_agent as agent
        agent.agent_rtk2_combined.run = archive.combined
        agent._get_lf_client = lambda: None
        agent.get_field_instruction = lambda *a, **kw: kw.get("default")

        async def missing(*args, **kwargs):
            archive.missing.append("individual")
            raise RuntimeError("Individual extraction unavailable")

        agent.agent_generic.run = missing
    elif profile == "rtk3":
        from ocr_platform.services import rtk3_regex_jev as service
        service.call_llm_json_with_fallback = archive.gateway

        async def no_lookup(*args, **kw):
            return None

        service._enrich_creditor_inn = no_lookup
    else:
        raise ValueError("Unsupported profile")
    result = await document_intel_service.simple_extract_fields(source["text"], cfg, profile, "offline", "offline")
    issues = profile_field_issues(result, profile, cfg)
    values = {k: v.get("value") for k, v in result.items() if k in cfg["fields"]}
    out = dict(fields=values, used=sorted(archive.used), rejected=sorted(set(archive.rejected)),
               missing=archive.missing, review_for_profile_issues=review_requirement(1.0, issues)[0],
               issues=[[i.field_name, i.code] for i in issues])
    if profile == "rtk3":
        out["arithmetic"] = arithmetic(values, archive.claims)
    return out


def main():
    sys.path.insert(0, str(Path(__file__).parent))
    from ocr_proof_runner import offline
    sys.addaudithook(offline)

    def guard(event, args):
        if event in ("subprocess.Popen", "os.system", "os.posix_spawn", "socket.getaddrinfo",
                     "socket.gethostbyname", "socket.gethostbyaddr", "socket.sendto"):
            raise PermissionError("Offline replay")

    sys.addaudithook(guard)
    os.environ.update(OCR_DATABASE_URL="sqlite://", OCR_LOG_FILE_PATH="", OCR_STORAGE_DIR=str(Path.cwd()),
                      LANGFUSE_TRACING_ENABLED="false", OCR_RABBITMQ_URL="amqp://guest:guest@127.0.0.1:1/%2F",
                      MLFLOW_TRACKING_URI="sqlite:///:memory:", OCR_ROUTER_AI_API_KEY="offline-test-placeholder")
    sys.path.insert(0, str(Path.cwd()))
    with open(os.devnull, "w") as log, contextlib.redirect_stdout(log):
        result = asyncio.run(extract(json.load(sys.stdin)))
    print(json.dumps(result, default=str))


if __name__ == "__main__":
    main()
