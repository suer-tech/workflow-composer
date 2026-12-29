"""Composer's offline OCR proof runner, executed inside the approved project environment."""
import json
import os
import socket
import sys
import tempfile
from pathlib import Path

# On Windows asyncio wakes the event loop through a TCP pair created by the
# standard library. Python 3.11 defines this helper as socketpair directly.
_PAIR_CODE = getattr(getattr(socket, "_fallback_socketpair", socket.socketpair), "__code__", None)
_SOCKET = socket.socket


def offline(event, args):
    if event != "socket.connect" or not isinstance(args[1], tuple):
        return
    client, address = args
    if os.name == "nt" and _PAIR_CODE is not None:
        caller = sys._getframe(1)
        if caller.f_code is _PAIR_CODE:
            local = caller.f_locals
            listener = local.get("lsock")
            if (client is local.get("csock") and type(client) is _SOCKET and type(listener) is _SOCKET
                    and address == (local.get("addr"), local.get("port"))
                    and address[0] in ("127.0.0.1", "::1") and address[1] > 0
                    and listener.getsockname()[:2] == address):
                return
    raise PermissionError("External services are disabled in OCR verification")


def _witnesses(data, file, arcs, passed):
    """Return exact executed arcs by passing test, not just contexts touching both lines."""
    if not arcs or not passed:
        return {arc: [] for arc in arcs}
    from coverage.exceptions import DataError

    # coverage.py 7 stores arcs and their exact contexts together. Query its
    # in-memory data once per file, rather than re-reading it per test.
    found = {arc: [] for arc in arcs}
    origins = sorted({arc[0] for arc in arcs})
    sql = """SELECT a.fromno, a.tono, c.context
             FROM arc a JOIN context c ON a.context_id = c.id
             WHERE a.file_id = (SELECT id FROM file WHERE path = ?)"""
    params = [file]
    if len(origins) < 900:
        sql += " AND a.fromno IN (" + ",".join("?" for _ in origins) + ")"
        params.extend(origins)
    try:
        with data._connect() as db, db.execute(sql, params) as rows:
            for start, end, test in rows:
                if (start, end) in found and test in passed:
                    found[start, end].append(test)
    except (AttributeError, TypeError, DataError):
        # A different coverage backend may expose only the public per-context API.
        found = {arc: [] for arc in arcs}
        try:
            for test in sorted(passed):
                data.set_query_context(test)
                for arc in data.arcs(file) or ():
                    if arc in found:
                        found[arc].append(test)
        finally:
            data.set_query_contexts(None)
    for tests in found.values():
        tests.sort()
    return found


def main():
    import pytest
    advisory = sys.argv[1] == "--advisory"
    if not advisory:
        import coverage
        dest=Path(sys.argv[1])
        spec=json.loads(dest.with_suffix(".input").read_text("utf8"))
    project=Path.cwd()
    sys.path[:0]=[str(project/"src"),str(project)]
    selected, passed, failed, skipped, xpassed = set(), set(), set(), set(), set()
    collection_errors = set()
    os.environ.update(OCR_DATABASE_URL="sqlite://",OCR_LOG_FILE_PATH="",LANGFUSE_TRACING_ENABLED="false",
                      OCR_RABBITMQ_URL="amqp://guest:guest@127.0.0.1:1/%2F",MLFLOW_TRACKING_URI="sqlite:///:memory:",
                      OCR_ROUTER_AI_API_KEY="offline-test-placeholder",PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                      COVERAGE_CORE="ctrace",PYTHONDONTWRITEBYTECODE="1")
    sys.addaudithook(offline)

    class Witnesses:
        def pytest_collection_finish(self, session):
            selected.update(item.nodeid for item in session.items)

        def pytest_collectreport(self, report):
            if report.failed:
                collection_errors.add(report.nodeid)

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_call(self,item):
            cov.switch_context(item.nodeid)
            try:
                yield
            finally:
                cov.switch_context("")

        def pytest_runtest_logreport(self,report):
            if report.failed:
                failed.add(report.nodeid)
            elif report.skipped:
                skipped.add(report.nodeid)
            elif hasattr(report, "wasxfail"):
                xpassed.add(report.nodeid)
            elif report.when=="call":
                passed.add(report.nodeid)

    with tempfile.TemporaryDirectory() as work:
        os.environ["OCR_STORAGE_DIR"]=str(Path(work)/"storage")
        import importlib.util
        plugins=[]
        if importlib.util.find_spec("pytest_asyncio"):
            from pytest_asyncio import plugin
            plugins.append(plugin)
        args = [*sys.argv[2:], "-p", "no:cacheprovider"]
        if advisory:
            return int(pytest.main(["-x", "--tb=short", *args], plugins=plugins))
        cov=coverage.Coverage(branch=True,config_file=False,data_file=None,source=[str(project/"src")])
        with cov.collect():
            code=int(pytest.main(args,plugins=[Witnesses(), *plugins]))
        if code not in (pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED):
            return code
        # A passing call can still have a failing teardown. Such a test cannot
        # witness a branch, even when the call itself executed that exact arc.
        skipped -= failed
        xpassed -= failed | skipped
        passed -= failed | skipped | xpassed
        not_run = selected - passed - failed - skipped - xpassed
        data=cov.get_data()
        evidence=[]
        for name,lines in spec["changed"].items():
            file=str((project/name).resolve())
            data.set_query_contexts(None)
            analysis=cov._analyze(file)
            branches = set(analysis.branch_stats())
            changed = set(lines)
            arcs = [a for a in analysis.arc_possibilities
                    if a[0] in branches and (a[0] in changed or a[1] in changed)]
            witnesses = _witnesses(data, file, arcs, passed)
            evidence.extend({"file": name, "arc": list(arc), "tests": tests} for arc, tests in witnesses.items())
        missing=[r for r in evidence if not r["tests"]]
        ok = bool(passed) and not (code or failed or missing or not_run or collection_errors)
        status = "complete" if ok else "partial" if passed else "unconfirmed"
        report = {
            **spec, "pytest_exit": code, "status": status, "ok": ok,
            "passed": sorted(passed), "failed": sorted(failed), "skipped": sorted(skipped),
            "xpassed": sorted(xpassed), "not_run": sorted(not_run),
            "collection_errors": sorted(collection_errors), "evidence": evidence, "missing": missing,
        }
        dest.write_text(json.dumps(report), encoding="utf8")
        return code


if __name__=="__main__":
    sys.exit(main())
