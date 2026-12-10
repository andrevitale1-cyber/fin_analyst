from unittest.mock import patch

import requests

import email_sender


def test_skips_without_key(monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    with patch("email_sender.requests.post") as post:
        assert email_sender.send_email("a@b.com", "s", "<p>x</p>") is False
        post.assert_not_called()


def test_sends_with_key(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    with patch("email_sender.requests.post") as post:
        assert email_sender.send_email("a@b.com", "Oi", "<p>x</p>") is True
        kwargs = post.call_args.kwargs
        assert kwargs["headers"]["Authorization"] == "Bearer re_test"
        assert kwargs["json"]["to"] == ["a@b.com"] and kwargs["json"]["from"].endswith("<contato@finanalyser.com.br>")


def test_returns_false_on_failure(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    with patch("email_sender.requests.post", side_effect=requests.ConnectionError()):
        assert email_sender.send_email("a@b.com", "s", "x") is False
