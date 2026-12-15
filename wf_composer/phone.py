"""Temporary HTTPS listener for one run. Never forward the desktop API."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from pathlib import Path
import secrets
import socket
import ssl
import tempfile
from threading import Event, Thread, Timer
import time

from .config import PHASES
from .pipeline import DecisionConflict

STATIC = Path(__file__).parent / "static"
NETWORKS = [ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]
TTL = 3600
DECISIONS = {
    "operation_failed": {"retry"}, "manual_pause": {"resume"}, "brief_answer": {"answer"},
    "brief_round": {"finish_brief","more_questions"}, "context_edit": {"accept","edit"},
}
ASSETS = {"/": ("phone.html","text/html; charset=utf-8"),
          "/phone.js": ("phone.js","text/javascript; charset=utf-8"),
          "/phone.css": ("phone.css","text/css; charset=utf-8")}


def addresses():
    values = {ipaddress.IPv4Address(item[4][0])
              for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    return [str(ip) for network in NETWORKS for ip in sorted(values) if ip in network]


def certificate(ip):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Workflow Composer")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=2)).not_valid_after(now+timedelta(seconds=TTL+120))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))]), False)
            .sign(key,hashes.SHA256()))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    with tempfile.TemporaryDirectory() as folder:
        pem = Path(folder)/"listener.pem"
        pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM))
        tls.load_cert_chain(pem)
    return tls, cert.fingerprint(hashes.SHA256()).hex(":").upper()


def first_line(text):
    return str(text or "").partition("\n")[0][:220]


def decision(state, control):
    d = state.get("decision")
    if not d:
        return None
    kind = d["kind"]
    actions = [a for a in d["actions"] if control and a in DECISIONS.get(kind, set())]
    return dict(kind=kind, id=d["decision_id"], revision=d["revision"], actions=actions,
                prompt=d["prompt"] if kind in DECISIONS else "Откройте решение на компьютере.",
                text=d["details"].get("text") if kind in ("brief_round","context_edit") else None)


class Listener(ThreadingHTTPServer):
    def __init__(self, engine, rid, ip, control):
        import segno
        self.engine, self.rid, self.control = engine, rid, control
        self.tls, self.fingerprint = certificate(ip)
        self.token = secrets.token_urlsafe(32)
        self.revoked = Event()
        self.stages = {}
        self.agendas = {}
        self.expiry = time.time() + TTL
        super().__init__((ip, 0), PhoneHandler)
        self.origin = f"https://{ip}:{self.server_port}"
        self.url = self.origin + "/#" + self.token
        self.qr = segno.make_qr(self.url, error="m").png_data_uri(scale=7)
        self.timer = Timer(TTL, self.stop)
        self.timer.daemon = True
        Thread(target=self.serve_forever, kwargs={"poll_interval":0.1}, daemon=True).start()
        self.timer.start()

    def handle_error(self, request, client_address):
        # A browser may reject the temporary certificate before the user checks it.
        import sys
        if not isinstance(sys.exception(), (ssl.SSLError,ConnectionError,TimeoutError)):
            super().handle_error(request,client_address)

    def stop(self):
        if not self.revoked.is_set():
            self.revoked.set()
            self.timer.cancel()
            self.shutdown()
            self.server_close()

    def valid(self):
        return not self.revoked.is_set() and time.time() < self.expiry

    def snapshot(self):
        s = self.engine.state(self.rid)
        m = s["map_progress"]
        phases = [p for p in PHASES if s["config"]["phases"][p]["enabled"]]
        stories = []
        if m["hierarchical"]:
            for item in s["stories"]:
                sid = item["id"]
                phase = s["phase"] if sid == s.get("story_id") else m["upcoming"].get(sid)
                stories.append(dict(id=sid,title=first_line(item["title"]),phase=phase))
        with closing(self.engine.store.connect()) as db:
            calls = [dict(c) for c in db.execute("""
                SELECT row_number() over (ORDER BY rowid) AS num, call_id,phase,story_id,agent,status,started_at,
                       input_tokens,output_tokens,cached_input_tokens
                FROM calls WHERE run_id=? ORDER BY rowid DESC""",(self.rid,))]
            if any(c["call_id"] not in self.stages for c in calls[:100]):
                self.stages.update(db.execute("""SELECT json_extract(payload,'$.call_id'),
                    json_extract(payload,'$.request.stage') FROM events
                    WHERE run_id=? AND kind='call_started' ORDER BY id DESC LIMIT 100""",(self.rid,)))
            briefing = None
            if s["phase"] == "enrich":
                starts = [i for i,c in enumerate(calls) if self.stages.get(c["call_id"]) == "briefing"]
                if starts:
                    i = starts[0]
                    cid = calls[i]["call_id"]
                    if cid not in self.agendas and calls[i]["status"] == "ok":
                        result = db.execute("""SELECT json_extract(payload,'$.request.response') FROM events
                            WHERE run_id=? AND kind='call_started' AND json_extract(payload,'$.call_id')=?""",
                            (self.rid,cid)).fetchone()
                        try:
                            questions = json.loads(result[0]) if result else []
                            self.agendas[cid] = len(questions) if isinstance(questions,list) else 0
                        except (TypeError,ValueError,RecursionError):
                            self.agendas[cid] = 0
                    if self.agendas.get(cid):
                        count = sum(self.stages.get(c["call_id"])=="synthesis" and c["status"]=="ok" for c in calls[:i])
                        briefing = dict(total=self.agendas[cid],done=count)
            for call in calls:
                call["stage"] = self.stages.get(call.pop("call_id"))
            complete = [r[0] for r in db.execute(
                "SELECT DISTINCT phase FROM events WHERE run_id=? AND kind='phase_completed'",(self.rid,))]
        if s.get("brief_progress") and s["brief_progress"]["total"]:
            briefing=s["brief_progress"]
        return dict(title=first_line(m["task_text"]),status=s["status"],phase=s["phase"],stage=m["stage"],
                    phases=phases,completed=complete,story=s.get("story_id"),stories=stories,
                    epics=[dict(id=e["id"],title=first_line(e.get("title")),stories=e.get("story_ids",[]))
                           for e in m["epics"]], revision=s["revision"],pending=s["pending_control"],
                    briefing=briefing,control=self.control,decision=decision(s,self.control),calls=calls[:100],
                    count=len(calls),finished=sum(c["status"]=="ok" for c in calls),
                    tokens=sum((c["input_tokens"] or 0)+(c["output_tokens"] or 0) for c in calls))

    def reply(self, number):
        if type(number) is not int or number < 1:
            raise ValueError
        with closing(self.engine.store.connect()) as db:
            call = db.execute("SELECT call_id FROM calls WHERE run_id=? ORDER BY rowid LIMIT 1 OFFSET ?",
                              (self.rid,number-1)).fetchone()
            if not call:
                raise ValueError
            row = db.execute("""SELECT json_extract(payload,'$.request.stage'),json_extract(payload,'$.request.response'),
                json_extract(payload,'$.request.error') FROM events WHERE run_id=? AND kind='call_started'
                AND json_extract(payload,'$.call_id')=?""",(self.rid,call[0])).fetchone()
        if not row:
            raise ValueError
        return dict(stage=row[0],text=(row[1] or row[2] or "Ответ пока не получен.")[:100000])

    def command(self, data):
        if not self.control or not self.valid():
            raise PermissionError
        state = self.engine.state(self.rid)
        action = data.get("action")
        if state["revision"] != data.get("revision"):
            raise DecisionConflict("Данные устарели")
        if action == "pause" and state["status"]=="running":
            self.engine.request_control(self.rid,"pause")
            return
        d = decision(state, True)
        if not d or data.get("id") != d["id"] or action not in d["actions"]:
            raise PermissionError
        args = {}
        if action in ("answer","edit"):
            value = data.get("text")
            if not isinstance(value,str) or not value.strip():
                raise ValueError
            args["answer" if action=="answer" else "text"] = value
        self.engine.decide(self.rid,d["id"],d["revision"],action,args)


class PhoneHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(8)
        self.request = self.server.tls.wrap_socket(self.request, server_side=True)
        super().setup()

    def log_message(self, *args):
        pass

    def send(self, code, payload, mime="application/json"):
        raw = payload if isinstance(payload,bytes) else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def valid_host(self):
        return self.server.valid() and self.headers.get_all("Host")==[self.server.origin[8:]]

    def do_GET(self):
        if not self.valid_host() or self.path not in ASSETS:
            return self.send(404,{})
        name,mime = ASSETS[self.path]
        self.send(200,(STATIC/name).read_bytes(),mime)

    def do_POST(self):
        server = self.server
        try:
            if (not self.valid_host() or self.headers.get_all("Origin") != [server.origin]
                    or not secrets.compare_digest(self.headers.get("Authorization","").encode(),
                                                  ("Bearer "+server.token).encode())):
                raise PermissionError
            length = int(self.headers.get("Content-Length","0"))
            if not 0 < length <= 512000 or self.headers.get_content_type()!="application/json":
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data,dict) or not server.valid():
                raise ValueError
            if self.path=="/view":
                result=server.snapshot()
            elif self.path=="/reply":
                result=server.reply(data.get("num"))
            elif self.path=="/command":
                server.command(data)
                result={"ok":True}
            else:
                return self.send(404,{})
            self.send(200,result)
        except PermissionError:
            self.send(403,{})
        except DecisionConflict:
            self.send(409,{})
        except (ValueError,TypeError,OverflowError,RecursionError):
            self.send(400,{})


class PhoneAccess:
    def __init__(self, engine):
        self.engine, self.current = engine, None

    def close(self):
        if self.current:
            self.current.stop()
            self.current = None

    def manage(self, rid, body):
        action=body.get("action","status")
        if self.current and not self.current.valid():
            self.close()
        if action=="stop":
            if self.current and self.current.rid==rid:
                self.close()
        elif action=="start":
            ip=body.get("address")
            if ip not in addresses() or body.get("mode") not in ("view","control"):
                raise ValueError("Выберите локальный адрес и режим доступа.")
            if self.current and self.current.rid!=rid:
                raise ValueError("Сначала отключите доступ к предыдущей задаче.")
            try:
                new = Listener(self.engine,rid,ip,body["mode"]=="control")
            except ImportError as exc:
                raise ValueError("Установите зависимости Composer для доступа с телефона.") from exc
            except OSError as exc:
                raise ValueError("Не удалось открыть выбранный сетевой адрес.") from exc
            self.close()
            self.current=new
        elif action!="status":
            raise ValueError("Неизвестный режим.")
        result={"addresses":addresses(),"active":False}
        if self.current and self.current.rid==rid:
            c=self.current
            result.update(active=True,mode="control" if c.control else "view",url=c.url,qr=c.qr,
                          expires=c.expiry,fingerprint=c.fingerprint)
        return result
