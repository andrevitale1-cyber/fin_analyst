from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import account_limits as al
from report_auth import SessionUser


def fake_connection(claimed):
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = ("u1",) if claimed else None
    return conn, cur


def run(used, claimed=True, email="ana@ex.com", plan="free", sent=True):
    user = SessionUser("u1", token="t", plan=plan)
    conn, cur = fake_connection(claimed)
    with patch.object(al, "connection", return_value=conn), \
         patch.object(al, "entitlement_window", return_value=(None, None, 10)), \
         patch.object(al, "usage_count", return_value=used), \
         patch.object(al, "account_contact", return_value=(email, "Ana")), \
         patch.object(al, "send_email", return_value=sent) as send:
        al.notify_limit_reached(user)
    return send, cur


def deleted(cur):
    return any("DELETE FROM limit_emails" in str(c) for c in cur.execute.call_args_list)


def test_sends_once_when_limit_reached():
    send, cur = run(used=10)
    send.assert_called_once()
    assert send.call_args.args[0] == "ana@ex.com" and "Ana" in send.call_args.args[2]
    assert not deleted(cur)


def test_no_email_before_limit():
    send, _ = run(used=9)
    send.assert_not_called()


def test_no_email_if_already_sent():
    send, _ = run(used=10, claimed=False)
    send.assert_not_called()


def test_no_email_for_premium():
    send, _ = run(used=10, plan="premium")
    send.assert_not_called()


def test_releases_claim_when_send_fails():
    send, cur = run(used=10, sent=False)
    send.assert_called_once()
    assert deleted(cur)


def test_releases_claim_without_email():
    send, cur = run(used=10, email=None)
    send.assert_not_called()
    assert deleted(cur)
