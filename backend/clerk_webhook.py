"""Webhook do Clerk (user.created): verifica a assinatura Svix e envia o e-mail de boas-vindas."""
import base64
import hashlib
import hmac
import json
import logging
import os
from time import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from email_sender import send_email

router = APIRouter()
logger = logging.getLogger("uvicorn.error")
TOLERANCE_SECONDS = 300

WELCOME_SUBJECT = "Bem-vindo ao FinAnalyser"
WELCOME_HTML = """<div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;color:#1a1a2e;line-height:1.5">
<h2>Olá{name}, bem-vindo ao FinAnalyser!</h2>
<p>Você tem <b>10 análises grátis</b> para ler balanços e calls de resultados em minutos.</p>
<p>Para começar, escolha uma empresa (por exemplo PETR4, ITUB4 ou AAPL) e peça a análise do último trimestre.</p>
<p><a href="https://finanalyser.com.br/pt" style="background:#6b46c1;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none">Analisar uma empresa</a></p>
<p>Ficou com alguma dúvida ou sugestão? É só responder este e-mail.</p>
<p>André, FinAnalyser</p></div>"""


def verify(secret, svix_id, timestamp, signatures, body):
    """Assinatura Svix: HMAC-SHA256 de 'id.timestamp.corpo' com a chave whsec_ em base64."""
    try:
        key = base64.b64decode(secret.removeprefix("whsec_"))
        if abs(time() - int(timestamp)) > TOLERANCE_SECONDS:
            return False
    except (ValueError, TypeError):
        return False
    expected = base64.b64encode(hmac.new(key, f"{svix_id}.{timestamp}.".encode() + body, hashlib.sha256).digest()).decode()
    return any(hmac.compare_digest(expected, part.split(",", 1)[-1]) for part in signatures.split())


def primary_email(user):
    primary = user.get("primary_email_address_id")
    for item in user.get("email_addresses") or []:
        if item.get("id") == primary:
            return item.get("email_address")
    return None


@router.post("/api/webhooks/clerk")
async def clerk_webhook(request: Request):
    secret = os.getenv("CLERK_WEBHOOK_SECRET", "")
    body = await request.body()
    if not secret or not verify(secret, request.headers.get("svix-id", ""), request.headers.get("svix-timestamp", ""),
                                request.headers.get("svix-signature", ""), body):
        raise HTTPException(400, "Assinatura inválida")
    event = json.loads(body)
    if event.get("type") == "user.created":
        user = event.get("data") or {}
        email = primary_email(user)
        if email:
            first = (user.get("first_name") or "").strip()
            html = WELCOME_HTML.replace("{name}", ", " + first if first else "")
            await run_in_threadpool(send_email, email, WELCOME_SUBJECT, html)
    return {"ok": True}
