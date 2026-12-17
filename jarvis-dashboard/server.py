#!/usr/bin/env python3
"""Jarvis dashboard server (stdlib + optional twilio).

Serves the dashboard on http://localhost:8765 and provides:
  GET  /api/updates      -> data/updates.json (re-read on every request)
  POST /api/ask          -> answers a question (OpenJarvis API if reachable)
  POST /twilio/voice     -> Hindi TwiML: briefing + a spoken question
  POST /twilio/answer    -> stores the Hindi speech answer from a call
Run:  uv run python jarvis-dashboard/server.py
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).parent
STATIC = ROOT / "static"
DATA = ROOT / "data"
PORT = int(os.environ.get("JARVIS_DASH_PORT", "8765"))
JARVIS_API = os.environ.get("JARVIS_API_URL", "http://127.0.0.1:8000").rstrip("/")
JARVIS_MODEL = os.environ.get("JARVIS_MODEL", "")
PUBLIC_URL = os.environ.get("JARVIS_PUBLIC_URL", "").rstrip("/")  # e.g. ngrok URL
TWILIO_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript",
         ".css": "text/css", ".jpg": "image/jpeg", ".json": "application/json"}

SYSTEM_HI = ("You are Jarvis, a personal assistant. Always reply in Hindi "
             "(Devanagari), in at most three short sentences.")


def load_updates() -> dict:
    p = DATA / "updates.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else {}


def briefing_hi(u: dict) -> str:
    """Hindi briefing text used for phone calls (the browser builds its own)."""
    parts = ["नमस्ते! मैं जार्विस बोल रहा हूँ। आपके लिए आज की ज़रूरी अपडेट्स।"]
    cal = u.get("calendar", [])
    if cal:
        parts.append(f"आज आपकी {len(cal)} मीटिंग्स हैं। पहली, {cal[0]['time']} बजे, {cal[0]['title']}।")
    mails = u.get("emails", [])
    if mails:
        parts.append(f"{len(mails)} ज़रूरी ईमेल हैं। {mails[0]['from']} का ईमेल: {mails[0].get('summary_hi', mails[0]['subject'])}।")
    wa = u.get("whatsapp", [])
    if wa:
        parts.append(f"व्हाट्सऐप पर {wa[0]['from']} का संदेश: {wa[0]['text']}।")
    return " ".join(parts)


def ask_jarvis(question: str) -> str:
    body = {"messages": [{"role": "system", "content": SYSTEM_HI},
                         {"role": "user", "content": question}]}
    if JARVIS_MODEL:
        body["model"] = JARVIS_MODEL
    req = urllib.request.Request(
        f"{JARVIS_API}/v1/chat/completions", json.dumps(body).encode(),
        {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)["choices"][0]["message"]["content"].strip()
    except Exception:  # noqa: BLE001 - model backend not running
        return ("मैं अभी अपने मॉडल से जुड़ा नहीं हूँ। कृपया `jarvis serve` चालू करें, "
                f"तब तक आपका सवाल मैंने नोट कर लिया: {question}")


def valid_twilio(handler, params: dict) -> bool:
    """Fail closed: reject unless the Twilio signature verifies."""
    if not (TWILIO_TOKEN and PUBLIC_URL):
        return False
    try:
        from twilio.request_validator import RequestValidator
    except ImportError:
        return False
    sig = handler.headers.get("X-Twilio-Signature", "")
    return RequestValidator(TWILIO_TOKEN).validate(PUBLIC_URL + handler.path, params, sig)


def twiml(body: str) -> bytes:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>'.encode()


class H(BaseHTTPRequestHandler):
    def _send(self, code: int, data: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/updates":
            return self._send(200, json.dumps(load_updates(), ensure_ascii=False).encode(), TYPES[".json"])
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        f = (STATIC / name).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        self._send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

    def do_POST(self) -> None:  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode("utf-8", "replace")
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/ask":
            # Local dashboard only: refuse cross-site callers.
            if self.headers.get("Host", "").split(":")[0] not in ("localhost", "127.0.0.1"):
                return self._send(403, b"forbidden", "text/plain")
            q = (json.loads(raw or "{}").get("question") or "")[:500]
            return self._send(200, json.dumps({"answer": ask_jarvis(q)}, ensure_ascii=False).encode(), TYPES[".json"])
        if path in ("/twilio/voice", "/twilio/answer"):
            params = {k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}
            if not valid_twilio(self, params):
                return self._send(403, b"invalid signature", "text/plain")
            if path == "/twilio/voice":
                say = escape(briefing_hi(load_updates()))
                act = escape(f"{PUBLIC_URL}/twilio/answer")
                xml = (f'<Say voice="Polly.Aditi" language="hi-IN">{say}</Say>'
                       f'<Gather input="speech" language="hi-IN" speechTimeout="auto" action="{act}">'
                       '<Say voice="Polly.Aditi" language="hi-IN">क्या आप कुछ पूछना चाहते हैं? बोलिए।</Say></Gather>'
                       '<Say voice="Polly.Aditi" language="hi-IN">धन्यवाद, नमस्ते।</Say>')
                return self._send(200, twiml(xml), "text/xml")
            speech = params.get("SpeechResult", "")
            ans = ask_jarvis(speech) if speech else "मुझे कुछ सुनाई नहीं दिया।"
            log = DATA / "call_answers.jsonl"
            with log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"heard": speech, "answer": ans}, ensure_ascii=False) + "\n")
            return self._send(200, twiml(f'<Say voice="Polly.Aditi" language="hi-IN">{escape(ans)}</Say>'), "text/xml")
        self._send(404, b"not found", "text/plain")

    def log_message(self, *a) -> None:  # quiet
        pass


if __name__ == "__main__":
    print(f"Jarvis dashboard: http://localhost:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
