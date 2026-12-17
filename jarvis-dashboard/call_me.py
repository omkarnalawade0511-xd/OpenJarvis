#!/usr/bin/env python3
"""Place a Hindi phone call to you via Twilio.

Needs: TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_PHONE_NUMBER,
       MY_PHONE_NUMBER (E.164, e.g. +91XXXXXXXXXX) and
       JARVIS_PUBLIC_URL (public https URL that reaches server.py, e.g. ngrok).
Usage: uv run python jarvis-dashboard/call_me.py
"""
import os
import sys

from twilio.rest import Client

need = ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER",
        "MY_PHONE_NUMBER", "JARVIS_PUBLIC_URL"]
missing = [k for k in need if not os.environ.get(k)]
if missing:
    sys.exit("Missing environment variables: " + ", ".join(missing))

client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"])
call = client.calls.create(
    to=os.environ["MY_PHONE_NUMBER"],
    from_=os.environ["TWILIO_PHONE_NUMBER"],
    url=os.environ["JARVIS_PUBLIC_URL"].rstrip("/") + "/twilio/voice",
    method="POST",
)
print("Calling you... SID:", call.sid)
