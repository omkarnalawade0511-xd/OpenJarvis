#!/usr/bin/env python3
"""Fill data/updates.json from your real Gmail and Google Calendar (read-only calls).

Uses the OAuth tokens created by `jarvis connect gcalendar` / `jarvis connect gmail`
(stored in ~/.openjarvis/connectors/). Expired access tokens are refreshed automatically.

Usage:
  uv run python jarvis-dashboard/sync_updates.py            # one sync
  uv run python jarvis-dashboard/sync_updates.py --every 15 # repeat every 15 minutes
Optional: --hindi  summarises each email in Hindi via the OpenJarvis server
          (`jarvis serve`); without it the original subject/snippet is used.
Extra items: put {"whatsapp": [...], "tasks": [...]} in data/manual.json to merge them in.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import httpx

OUT = Path(__file__).parent / "data" / "updates.json"
MANUAL = Path(__file__).parent / "data" / "manual.json"
CONN_DIR = Path.home() / ".openjarvis" / "connectors"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CAL = "https://www.googleapis.com/calendar/v3"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JARVIS_API = os.environ.get("JARVIS_API_URL", "http://127.0.0.1:8000").rstrip("/")


class NotConnected(RuntimeError):
    pass


def _token_file(*names: str) -> Path:
    for n in names + ("google.json",):
        p = CONN_DIR / n
        if p.exists():
            return p
    raise NotConnected(
        f"No Google credentials in {CONN_DIR}. Run: uv run jarvis connect gcalendar "
        "(and gmail) first — see SETUP-CONNECTIONS.md."
    )


class Google:
    """Tiny authenticated client with one-shot refresh on 401."""

    def __init__(self, token_path: Path, client: httpx.Client | None = None):
        self.path = token_path
        self.tokens = json.loads(token_path.read_text("utf-8"))
        self.http = client or httpx.Client(timeout=30)

    def _access(self) -> str:
        return self.tokens.get("access_token") or self.tokens.get("token", "")

    def _refresh(self) -> None:
        t = self.tokens
        if not all(t.get(k) for k in ("refresh_token", "client_id", "client_secret")):
            raise NotConnected("Token expired and no refresh_token stored; re-run `jarvis connect`.")
        r = self.http.post(TOKEN_URL, data={
            "client_id": t["client_id"], "client_secret": t["client_secret"],
            "refresh_token": t["refresh_token"], "grant_type": "refresh_token"})
        r.raise_for_status()
        t["access_token"] = t["token"] = r.json()["access_token"]
        self.path.write_text(json.dumps(t), "utf-8")
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def get(self, url: str, **params) -> dict:
        for attempt in (0, 1):
            r = self.http.get(url, params=params, headers={"Authorization": f"Bearer {self._access()}"})
            if r.status_code == 401 and attempt == 0:
                self._refresh()
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError("unreachable")


def fetch_calendar(g: Google, now: datetime) -> list[dict]:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    events: list[dict] = []
    cals = g.get(f"{CAL}/users/me/calendarList", minAccessRole="reader").get("items", [])
    for c in cals[:10]:
        if c.get("selected") is False:
            continue
        items = g.get(f"{CAL}/calendars/{quote(c['id'], safe='')}/events",
                      timeMin=start.isoformat(), timeMax=end.isoformat(),
                      singleEvents="true", orderBy="startTime", maxResults=20).get("items", [])
        for e in items:
            if e.get("status") == "cancelled":
                continue
            s = e.get("start", {})
            when = s.get("dateTime")
            events.append({
                "sort": when or s.get("date", ""),
                "time": datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone().strftime("%H:%M") if when else "पूरे दिन",
                "title": e.get("summary", "(बिना शीर्षक)"),
                "where": e.get("hangoutLink") and "Google Meet" or e.get("location", ""),
            })
    events.sort(key=lambda x: x["sort"])
    return [{k: v for k, v in e.items() if k != "sort"} for e in events]


def fetch_emails(g: Google, limit: int = 6) -> list[dict]:
    q = "is:unread newer_than:2d (is:important OR category:primary)"
    ids = [m["id"] for m in g.get(f"{GMAIL}/messages", q=q, maxResults=limit).get("messages", [])]
    out = []
    for mid in ids:
        m = g.get(f"{GMAIL}/messages/{mid}", format="metadata", metadataHeaders=["From", "Subject"])
        h = {x["name"]: x["value"] for x in m.get("payload", {}).get("headers", [])}
        sender = h.get("From", "").split("<")[0].strip(' "') or h.get("From", "")
        out.append({"from": sender, "subject": h.get("Subject", ""), "summary_hi": m.get("snippet", "")[:140]})
    return out


def hindi_summaries(emails: list[dict]) -> None:
    """Best-effort: replace summary_hi with a one-line Hindi summary from the local model."""
    for e in emails:
        body = {"messages": [
            {"role": "system", "content": "Summarise this email in one short Hindi (Devanagari) sentence."},
            {"role": "user", "content": f"From: {e['from']}\nSubject: {e['subject']}\n{e['summary_hi']}"}]}
        try:
            r = httpx.post(f"{JARVIS_API}/v1/chat/completions", json=body, timeout=60)
            r.raise_for_status()
            e["summary_hi"] = r.json()["choices"][0]["message"]["content"].strip()
        except Exception:  # noqa: BLE001 - model not running: keep original snippet
            return


def build(cal_g: Google, mail_g: Google, hindi: bool, now: datetime | None = None) -> dict:
    now = now or datetime.now().astimezone()
    data = {"generated": now.isoformat(timespec="minutes"), "calendar": [], "emails": [],
            "whatsapp": [], "tasks": []}
    data["calendar"] = fetch_calendar(cal_g, now)
    data["emails"] = fetch_emails(mail_g)
    if hindi:
        hindi_summaries(data["emails"])
    if MANUAL.exists():
        extra = json.loads(MANUAL.read_text("utf-8"))
        for k in ("whatsapp", "tasks"):
            data[k] = extra.get(k, [])
    return data


def run_once(hindi: bool) -> int:
    try:
        data = build(Google(_token_file("gcalendar.json")), Google(_token_file("gmail.json")), hindi)
    except NotConnected as e:
        print("✗", e, file=sys.stderr)
        return 1
    except httpx.HTTPStatusError as e:
        print(f"✗ Google API error {e.response.status_code}: {e.response.text[:200]}", file=sys.stderr)
        return 2
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    print(f"✓ wrote {OUT} — {len(data['calendar'])} events, {len(data['emails'])} emails")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--every", type=int, metavar="MIN", help="repeat every MIN minutes")
    ap.add_argument("--hindi", action="store_true", help="summarise emails in Hindi via jarvis serve")
    a = ap.parse_args()
    rc = run_once(a.hindi)
    while a.every and rc != 1:
        time.sleep(a.every * 60)
        rc = run_once(a.hindi)
    sys.exit(rc)
