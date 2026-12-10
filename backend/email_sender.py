"""Envio de e-mails transacionais pelo Resend (https://resend.com/docs/api-reference/emails/send-email)."""
import logging
import os

import requests

logger = logging.getLogger(__name__)
DEFAULT_FROM = "FinAnalyser <contato@finanalyser.com.br>"


def send_email(to, subject, html):
    """Envia um e-mail. Retorna True se o Resend aceitou; nunca levanta, para não derrubar quem chama."""
    key = os.getenv("RESEND_API_KEY", "")
    if not key:
        logger.warning("email_skipped reason=no_api_key")
        return False
    try:
        response = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": "Bearer " + key},
            json={"from": os.getenv("EMAIL_FROM", DEFAULT_FROM), "to": [to], "subject": subject, "html": html,
                  "reply_to": "contato@finanalyser.com.br"},
            timeout=10,
        )
        response.raise_for_status()
        return True
    except requests.RequestException as error:
        logger.error("email_failed to_domain=%s error=%s", str(to).split("@")[-1], type(error).__name__)
        return False
