import base64
import hashlib
import hmac
import json
from time import time
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import clerk_webhook

SECRET = "whsec_" + base64.b64encode(b"segredo-de-teste").decode()


def signed(payload, ts=None, secret=SECRET):
    body = json.dumps(payload).encode()
    ts = str(int(ts or time()))
    key = base64.b64decode(secret.removeprefix("whsec_"))
    sig = base64.b64encode(hmac.new(key, b"msg_1." + ts.encode() + b"." + body, hashlib.sha256).digest()).decode()
    return body, {"svix-id": "msg_1", "svix-timestamp": ts, "svix-signature": "v1," + sig}


def client(monkeypatch):
    monkeypatch.setenv("CLERK_WEBHOOK_SECRET", SECRET)
    app = FastAPI()
    app.include_router(clerk_webhook.router)
    return TestClient(app)


USER_CREATED = {"type": "user.created", "data": {"first_name": "Ana", "primary_email_address_id": "e2",
    "email_addresses": [{"id": "e1", "email_address": "x@x.com"}, {"id": "e2", "email_address": "ana@ex.com"}]}}


def test_sends_welcome_to_primary_email(monkeypatch):
    body, headers = signed(USER_CREATED)
    with patch("clerk_webhook.send_email") as send:
        assert client(monkeypatch).post("/api/webhooks/clerk", content=body, headers=headers).status_code == 200
        to, subject, html = send.call_args.args
        assert to == "ana@ex.com" and "Ana" in html and subject.startswith("Bem-vindo")


def test_rejects_bad_signature(monkeypatch):
    body, headers = signed(USER_CREATED, secret="whsec_" + base64.b64encode(b"outro").decode())
    with patch("clerk_webhook.send_email") as send:
        assert client(monkeypatch).post("/api/webhooks/clerk", content=body, headers=headers).status_code == 400
        send.assert_not_called()


def test_rejects_old_timestamp(monkeypatch):
    body, headers = signed(USER_CREATED, ts=time() - 3600)
    assert client(monkeypatch).post("/api/webhooks/clerk", content=body, headers=headers).status_code == 400


def test_ignores_other_events(monkeypatch):
    body, headers = signed({"type": "user.updated", "data": {}})
    with patch("clerk_webhook.send_email") as send:
        assert client(monkeypatch).post("/api/webhooks/clerk", content=body, headers=headers).status_code == 200
        send.assert_not_called()
