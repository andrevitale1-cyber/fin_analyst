"""Lifetime Free and monthly Premium allowances with transaction-safe reservations."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import logging
import os
import threading
from time import monotonic
import uuid
from zoneinfo import ZoneInfo

from fastapi import Depends, Form, HTTPException
import requests

from email_sender import send_email
from report_auth import require_report_user

FREE_ANALYSES = 10
PREMIUM_ANALYSES = 50
TIMEZONE = ZoneInfo("America/Sao_Paulo")
_plans = {}
logger = logging.getLogger("uvicorn.error")


def connection():
    from main import get_db_connection
    return get_db_connection()


def create_tables(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS account_usage (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('analysis','full_report')),
        usage_day DATE NOT NULL, state TEXT NOT NULL CHECK(state IN ('pending','completed','failed')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), expires_at TIMESTAMPTZ NOT NULL DEFAULT NOW()+INTERVAL '15 minutes'
    )""")
    cur.execute("CREATE INDEX IF NOT EXISTS account_usage_user_day ON account_usage(user_id,usage_day,kind)")
    cur.execute("CREATE INDEX IF NOT EXISTS account_usage_user_period ON account_usage(user_id,kind,created_at)")
    cur.execute("CREATE TABLE IF NOT EXISTS limit_emails (user_id TEXT PRIMARY KEY, sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW())")
    reset_existing_trials(cur)


def reset_existing_trials(cur):
    # One-time customer reset, committed with database initialization; never renew on restart.
    cur.execute("SELECT pg_advisory_xact_lock(%s)", (64209120261101,))
    cur.execute("CREATE TABLE IF NOT EXISTS account_migrations (id TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())")
    cur.execute("INSERT INTO account_migrations(id) VALUES (%s) ON CONFLICT(id) DO NOTHING RETURNING id", ('existing-trials-reset-2026-11-01',))
    if not cur.fetchone(): return
    cur.execute("""INSERT INTO trial_users(user_id,trial_start)
        SELECT user_id,NOW() FROM (
            SELECT user_id FROM trial_users UNION SELECT user_id FROM account_usage
            UNION SELECT CAST(user_id AS TEXT) FROM historico
        ) existing_accounts WHERE user_id IS NOT NULL AND user_id<>''
        ON CONFLICT(user_id) DO UPDATE SET trial_start=EXCLUDED.trial_start""")
    logger.info('existing_trial_reset accounts=%s',cur.rowcount)


def plan_for(user):
    if getattr(user, "plan", None) in ("free", "premium"):
        return user.plan
    cached = _plans.get(str(user))
    if cached and cached[1] > monotonic():
        return cached[0]
    token = getattr(user, "token", "")
    if not token:
        raise HTTPException(401, "Entre novamente para verificar seu plano.")
    try:
        base = os.getenv("PLATFORM_URL", "https://finanalyser.com.br").rstrip("/")
        if not base.startswith("https://"):
            raise ValueError("Plan verification requires HTTPS")
        response = requests.get(base + "/api/account-plan", headers={"Authorization": "Bearer " + token}, timeout=12)
        response.raise_for_status()
        payload = response.json()
        if payload.get("user_id") != str(user) or payload.get("plan") not in ("free", "premium"):
            raise ValueError("Invalid plan response")
        if len(_plans) > 10000:
            _plans.clear()
        _plans[str(user)] = payload["plan"], monotonic() + 60
        return payload["plan"]
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        raise HTTPException(503, "Não foi possível verificar seu plano. Tente novamente em instantes.") from None


def usage_count(cur, user, kind, start, end):
    end_clause = ' AND created_at<%s' if end is not None else ''
    params = (str(user), kind, start) + ((end,) if end is not None else ())
    cur.execute("SELECT COUNT(*) FROM account_usage WHERE user_id=%s AND kind=%s AND created_at>=%s" + end_clause +
        " AND (state='completed' OR (state='pending' AND expires_at>NOW()))", params)
    return cur.fetchone()[0]


def trial_window(cur, user):
    # Keep the last authorized reset as the accounting baseline, without an expiry date.
    cur.execute("SELECT trial_start FROM trial_users WHERE user_id=%s", (str(user),))
    row = cur.fetchone()
    if not row:
        starts = [datetime.now(timezone.utc)]
        cur.execute("SELECT MIN(created_at) FROM account_usage WHERE user_id=%s", (str(user),))
        usage = cur.fetchone()
        cur.execute("SELECT data_criacao FROM historico WHERE CAST(user_id AS TEXT)=%s ORDER BY id ASC LIMIT 1", (str(user),))
        history = cur.fetchone()
        for record in (usage, history):
            if not record or not record[0]: continue
            try:
                value = datetime.fromisoformat(record[0]) if isinstance(record[0], str) else record[0]
                starts.append(value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value)
            except (ValueError, AttributeError): pass
        cur.execute("INSERT INTO trial_users(user_id,trial_start) VALUES (%s,%s) ON CONFLICT(user_id) DO NOTHING", (str(user),min(starts)))
        cur.execute("SELECT trial_start FROM trial_users WHERE user_id=%s", (str(user),))
        row = cur.fetchone()
    start = row[0]
    if isinstance(start, str): start = datetime.fromisoformat(start)
    if start.tzinfo is None: start = start.replace(tzinfo=timezone.utc)
    return start, None


def entitlement_window(cur, user, plan, now):
    if plan == 'premium':
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return start, end, PREMIUM_ANALYSES
    start, end = trial_window(cur, user)
    return start, end, FREE_ANALYSES


def require_active_user(user: str = Depends(require_report_user)):
    plan_for(user)
    return user


def require_premium_user(user: str = Depends(require_active_user)):
    if plan_for(user) != 'premium':
        raise HTTPException(403, 'Gerar relatórios completos é exclusivo do Premium. / Creating full reports requires Premium.')
    return user


def full_reports_enabled():
    # Off unless set: no route, worker or job serves or generates a full report. Saved rows stay in the database.
    return os.getenv('FULL_REPORTS_ENABLED', '0') == '1'


def unlimited_analyses(user):
    # Match only the authenticated Clerk ID configured on the server, never a submitted email.
    return str(user) in {value.strip() for value in os.getenv('UNLIMITED_ANALYSIS_USER_IDS', '').split(',') if value.strip()}


def reserve_usage(user, kind, locale="pt"):
    plan = plan_for(user)
    if kind == 'full_report':
        require_premium_user(require_active_user(user))
        return None
    now = datetime.now(TIMEZONE)
    key = int.from_bytes(sha256(f"usage:{user}:{kind}".encode()).digest()[:8], "big", signed=True)
    conn = connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (key,))
            start, end, limit = entitlement_window(cur, user, plan, now)
            if not unlimited_analyses(user) and usage_count(cur, user, kind, start, end) >= limit:
                detail = (('Your 50 monthly analyses have been used. The allowance renews next month.' if locale == 'en' else 'Você utilizou as 50 análises mensais. O limite renova no próximo mês.') if plan == 'premium' else
                          ('You have used the 10 analyses included in Free. Upgrade to continue analyzing.' if locale == 'en' else 'Você utilizou as 10 análises incluídas no Grátis. Assine o Premium para continuar analisando.'))
                raise HTTPException(429, detail)
            ticket = str(uuid.uuid4())
            cur.execute("INSERT INTO account_usage (id,user_id,kind,usage_day,state) VALUES (%s,%s,%s,%s,'pending')", (ticket, str(user), kind, now.date()))
        conn.commit()
        return ticket
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def complete_usage(cur, ticket):
    if ticket:
        cur.execute("UPDATE account_usage SET state='completed' WHERE id=%s AND state='pending'", (ticket,))


def cancel_usage(ticket):
    if not ticket:
        return
    conn = connection()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE account_usage SET state='failed' WHERE id=%s AND state='pending'", (ticket,))
        conn.commit()
    except Exception:
        conn.rollback()
        logger.warning("usage_reservation_cleanup_failed; pending lease will expire")
    finally:
        conn.close()


def analysis_access(user_id: str = Form(...), locale: str = Form(default="pt"), user: str = Depends(require_report_user)):
    if user_id != user:
        raise HTTPException(403, "A conta informada não corresponde à sessão.")
    ticket = reserve_usage(user, "analysis", locale)
    try:
        yield ticket
    finally:
        # Successful endpoints complete the reservation in the same transaction as the saved analysis.
        cancel_usage(ticket)
        notify_limit_reached_async(user, locale)


def access_snapshot(user):
    plan = plan_for(user)
    unlimited = unlimited_analyses(user)
    now = datetime.now(TIMEZONE)
    conn = connection()
    try:
        with conn.cursor() as cur:
            start, end, limit = entitlement_window(cur, user, plan, now)
            remaining = None if unlimited else max(0, limit - usage_count(cur, user, 'analysis', start, end))
        conn.commit()
    finally:
        conn.close()
    reports = plan == 'premium' and full_reports_enabled()
    if plan == 'free' and remaining == 0 and not unlimited:
        notify_limit_reached_async(user)
    return {"plan": plan, "status": plan, "has_access": True,
            "can_analyze": unlimited or remaining > 0, "can_generate_full_report": reports,
            "days_left": None, "trial_end": None,
            "analysis_remaining": remaining, "analysis_limit": None if unlimited else limit, "analysis_unlimited": unlimited,
            "full_report_remaining": None if reports else 0, "full_report_limit": None if reports else 0,
            "resets_at": end.isoformat() if plan == 'premium' and not unlimited else None}


LIMIT_EMAIL = {
    "pt": ("Como foi seu teste no FinAnalyser?", """<div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;color:#1a1a2e;line-height:1.5">
<p>Oi{name}, tudo bem? Aqui é o André, criador do FinAnalyser.</p>
<p>Vi que você usou as 10 análises grátis e queria saber o que achou. Faltou alguma coisa?</p>
<p>Para continuar sem limite, o plano Premium custa R$29/mês:</p>
<p><a href="https://finanalyser.com.br/pt" style="background:#6b46c1;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none">Conhecer o Premium</a></p>
<p>Se preferir, responda este e-mail com sua opinião, mesmo que seja uma crítica. Isso ajuda muito.</p>
<p>Abraço,<br>André</p></div>"""),
    "en": ("How was your FinAnalyser trial?", """<div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;color:#1a1a2e;line-height:1.5">
<p>Hi{name}, I'm André, the creator of FinAnalyser.</p>
<p>I saw you used all 10 free analyses and I'd love to know what you thought. Is anything missing?</p>
<p>To keep going without limits, Premium is R$29/month:</p>
<p><a href="https://finanalyser.com.br/en" style="background:#6b46c1;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none">See Premium</a></p>
<p>Just reply to this email with your feedback, even if it's critical. It helps a lot.</p>
<p>Best,<br>André</p></div>"""),
}


def account_contact(user):
    """E-mail e nome da conta, pedidos ao site com o token do próprio usuário (o backend não guarda e-mails)."""
    base = os.getenv("PLATFORM_URL", "https://finanalyser.com.br").rstrip("/")
    response = requests.get(base + "/api/account-plan", headers={"Authorization": "Bearer " + user.token}, timeout=12)
    response.raise_for_status()
    payload = response.json()
    return (payload.get("email") if payload.get("user_id") == str(user) else None), payload.get("first_name") or ""


def notify_limit_reached(user, locale="pt"):
    """Manda uma única vez, por conta, o e-mail de fim das análises grátis. Nunca levanta: não pode atrapalhar a análise.
    Se o e-mail não puder ser enviado agora (ex.: token expirado), libera a conta para uma nova tentativa."""
    try:
        if plan_for(user) != "free" or unlimited_analyses(user) or not getattr(user, "token", ""):
            return
        conn = connection()
        try:
            with conn.cursor() as cur:
                start, end, limit = entitlement_window(cur, user, "free", datetime.now(TIMEZONE))
                if usage_count(cur, user, "analysis", start, end) < limit:
                    return
                cur.execute("INSERT INTO limit_emails(user_id) VALUES (%s) ON CONFLICT DO NOTHING RETURNING user_id", (str(user),))
                claimed = cur.fetchone()
            conn.commit()
        finally:
            conn.close()
        if not claimed:
            return
        sent = False
        try:
            email, first = account_contact(user)
            subject, html = LIMIT_EMAIL["en" if locale == "en" else "pt"]
            sent = bool(email) and send_email(email, subject, html.replace("{name}", ", " + first if first else ""))
        finally:
            if not sent:
                conn = connection()
                try:
                    with conn.cursor() as cur:
                        cur.execute("DELETE FROM limit_emails WHERE user_id=%s", (str(user),))
                    conn.commit()
                finally:
                    conn.close()
    except Exception:
        logger.warning("limit_email_failed", exc_info=True)


def notify_limit_reached_async(user, locale="pt"):
    threading.Thread(target=notify_limit_reached, args=(user, locale), daemon=True).start()
