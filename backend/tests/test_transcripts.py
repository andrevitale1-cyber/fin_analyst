"""Offline regressions for earnings-call transcript discovery and analysis."""
import importlib
import json
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agents.auto_fetcher import AutoFetcher
from agents.prompt_builder import PromptBuilder
from agents.search_client import SearchError
from agents.sec_fetcher import FetchedDocument
from openai_client import OpenAIClient, OpenAIError


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr("psycopg2.connect", Mock())
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    main = importlib.import_module("main")
    from fastapi.testclient import TestClient
    main.app.dependency_overrides[main.analysis_access] = lambda: None
    try:
        yield main, TestClient(main.app)
    finally:
        main.app.dependency_overrides.pop(main.analysis_access, None)


def html_response(url, text):
    return Mock(url=url, content=text.encode(), text=text,
                headers={"Content-Type": "text/html"}, raise_for_status=lambda: None)


@pytest.mark.parametrize("heading", [
    "Q1 FY2026", "FY26 first quarter", "1Q26",
    "2026 First Quarter", "FY-2026-Q1", "Q1 FY'26",
])
def test_period_matches_common_fiscal_quarter_headings(heading):
    assert AutoFetcher._period_matches(heading, 2026, 1)


def test_transcript_download_accepts_html_and_validates_identity_period_and_primary_heading(monkeypatch):
    fetcher = AutoFetcher()
    monkeypatch.setattr("requests.get", lambda *a, **k: Mock(
        url="https://ir.apple.com/call", content=b"<html>",
        text="<h1>Apple Inc. Q1 FY2026 Earnings Call Transcript</h1><p>Operator: " + "Revenue grew. " * 60 + "</p>",
        headers={"Content-Type": "text/html"}, raise_for_status=lambda: None,
    ))
    doc = fetcher._download_transcript("https://ir.apple.com/call", 2026, 1, company="Apple")
    assert doc and "Revenue grew" in doc.text and not doc.pdf_bytes


@pytest.mark.parametrize("text", [
    "Microsoft Q1 FY2026 earnings call transcript",
    "Apple Q4 FY2025 earnings call transcript; comparative Q1 FY2026 results",
])
def test_transcript_download_rejects_wrong_company_or_comparison_period(monkeypatch, text):
    fetcher = AutoFetcher()
    monkeypatch.setattr("requests.get", lambda *a, **k: Mock(
        url="https://ir.example.com/call", content=b"<html>", text=f"<h1>{text}</h1><p>Operator: " + "discussion. " * 60 + "</p>",
        headers={"Content-Type": "text/html"}, raise_for_status=lambda: None,
    ))
    assert fetcher._download_transcript("https://ir.example.com/call", 2026, 1, company="Apple") is None


def test_competitor_mention_does_not_change_transcript_issuer():
    text = "Microsoft Q1 FY2026 earnings call transcript\nOperator: We also discussed Apple. " + "Prepared remarks. " * 50
    assert not AutoFetcher()._valid_transcript(text, "Apple", 2026, 1)


def test_transcript_search_keeps_company_name_and_ticker(tmp_path):
    fetcher = AutoFetcher(tmp_path)
    fetcher._fetch_transcript_ir = Mock(return_value=None)
    fetcher.search_client.search_transcripts = Mock(return_value=[])
    fetcher.fetch_transcript("Apple", 2026, "1T")
    query = fetcher.search_client.search_transcripts.call_args.args[0]
    assert "Apple" in query


def test_bad_tavily_candidates_still_allow_one_openai_fallback(tmp_path):
    fetcher = AutoFetcher(tmp_path)
    fetcher._fetch_transcript_ir = Mock(return_value=None)
    valid = {"title": "Apple 1Q26 earnings call transcript", "url": "https://apple.com/call"}
    search = Mock(side_effect=[[{"title": "wrong company", "url": "https://example.com/1Q26-transcript"}], [valid]])
    fetcher.search_client.search_transcripts = search
    document = FetchedDocument(valid["url"], "Earnings Call Transcript", text="Apple 1Q26 transcript")
    fetcher._download_transcript = Mock(side_effect=[None, document])
    assert fetcher.fetch_transcript("Apple", 2026, "1T") == document
    assert search.call_count == 2
    assert search.call_args_list[-1].kwargs["allow_openai"] is True


def test_official_microsoft_transcript_skips_search(tmp_path, monkeypatch):
    fetcher = AutoFetcher(tmp_path)
    event_url = "https://www.microsoft.com/en-us/investor/events/fy-2026/earnings-fy-2026-q1"
    body = "Microsoft Q1 FY2026 earnings call transcript\nOperator: " + "Prepared remarks and answers. " * 25
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        return html_response(event_url, f"<main><h1>Microsoft Q1 FY2026 earnings call transcript</h1><p>{body}</p></main>")
    monkeypatch.setattr("requests.get", get)
    search = Mock(side_effect=AssertionError("official transcript should be enough"))
    fetcher.search_client.search_transcripts = search
    doc = fetcher.fetch_transcript("Microsoft", 2026, "1T")
    assert doc and doc.source == "Earnings Call Transcript" and len(doc.text) > 500
    assert calls == [event_url]
    search.assert_not_called()


def test_audio_only_ir_falls_back_to_matching_public_archive_link(tmp_path, monkeypatch):
    fetcher = AutoFetcher(tmp_path)
    archive = "https://stockanalysis.com/stocks/aapl/transcripts/"
    old = "https://stockanalysis.com/stocks/aapl/transcripts/2025-q4/"
    target = "https://stockanalysis.com/stocks/aapl/transcripts/2026-q1/"
    transcript = "Apple Q1 FY2026 Earnings Call Transcript\nOperator: " + "Prepared remarks and question answers. " * 25
    pages = {
        "https://investor.apple.com/investor-relations/default.aspx": html_response(
            "https://investor.apple.com/investor-relations/default.aspx", "<main><p>Listen to the audio webcast.</p></main>"),
        archive: html_response(archive, f'<main><h1>Apple earnings calls</h1><a href="{old}">Apple Q4 FY2025 Transcript</a><a href="{target}">Apple Q1 FY2026 Earnings Call Transcript</a></main>'),
        target: html_response(target, f"<article><h1>{transcript.splitlines()[0]}</h1><p>{transcript.splitlines()[1]}</p></article>"),
    }
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        return pages[url]
    monkeypatch.setattr("requests.get", get)
    search = Mock(side_effect=AssertionError("public archive should resolve the transcript"))
    fetcher.search_client.search_transcripts = search
    doc = fetcher.fetch_transcript("Apple", 2026, "1T")
    assert doc and doc.url == target and doc.text.startswith("Apple Q1 FY2026")
    assert calls == ["https://investor.apple.com/investor-relations/default.aspx", archive, target]
    search.assert_not_called()


def test_search_provider_errors_still_reach_openai_fallback(tmp_path, monkeypatch):
    fetcher = AutoFetcher(tmp_path)
    fetcher._fetch_transcript_ir = Mock(return_value=None)
    fetcher.search_client.api_key = "test-placeholder"
    monkeypatch.setattr("requests.post", Mock(side_effect=requests.RequestException("offline")))
    result = [{"title": "Apple 1Q26 earnings call transcript", "url": "https://apple.com/call"}]
    fallback = Mock(return_value=result)
    monkeypatch.setattr(OpenAIClient, "search_pdf_links", fallback)
    document = FetchedDocument(result[0]["url"], "Earnings Call Transcript", text="verified transcript")
    fetcher._download_transcript = Mock(return_value=document)
    assert fetcher.fetch_transcript("Apple", 2026, "1T") == document
    fallback.assert_called_once()
    assert fallback.call_args.kwargs["document_type"] == "transcript"


def test_openai_transcript_search_prompt_does_not_request_releases(monkeypatch):
    client = OpenAIClient()
    calls = []
    def request(_, path, **kwargs):
        calls.append(kwargs["json"]["input"])
        return {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": "[]"}]}]}
    monkeypatch.setattr(client, "_client", lambda: _Context(client))
    monkeypatch.setattr(client, "_request", request)
    client.search_pdf_links('"Apple" Q1 2026 transcript', document_type="transcript")
    prompt = calls[0].lower()
    assert "transcript" in prompt
    assert "earnings-release pdf" not in prompt and "release pages" not in prompt


class _Context:
    def __init__(self, value): self.value = value
    def __enter__(self): return self.value
    def __exit__(self, *args): pass


def test_transcript_cache_avoids_second_search(tmp_path):
    fetcher = AutoFetcher(tmp_path)
    fetcher._fetch_transcript_ir = Mock(return_value=None)
    text = "Apple Q1 FY2026 Earnings Call Transcript\nOperator: " + "Prepared remarks and question answers. " * 20
    doc = FetchedDocument("https://apple.com/call", "Earnings Call Transcript", text=text)
    fetcher.search_client.search_transcripts = Mock(return_value=[{"title": "Apple Q1 FY2026 transcript", "url": doc.url}])
    fetcher._download_transcript = Mock(return_value=doc)
    assert fetcher.fetch_transcript("Apple", "2026", "1T") == doc
    again = AutoFetcher(tmp_path)
    again._fetch_transcript_ir = Mock(return_value=None)
    again.search_client.search_transcripts = Mock(side_effect=AssertionError("cache should be used"))
    assert again.fetch_transcript("Apple", "2026", "1T") == doc


def test_call_prompt_is_localized_and_places_verified_timestamps_inline():
    builder = PromptBuilder()
    pt = builder.build_call_prompt("Apple", "1T/2026")
    en = builder.build_call_prompt("Apple", "1T/2026", locale="en")
    assert "Apple" in pt and "1T/2026" in pt and "Tom predominante:" not in pt
    assert "Apple" in en and "1T/2026" in en and "Predominant tone:" not in en
    assert "**O trimestre em resumo**" in pt and "**Quarter at a glance**" in en
    assert "**1. Os temas da call**" in pt and "**1. Key themes of the call**" in en
    for prompt in (pt, en):
        assert "Key moments" not in prompt and "Momentos principais" not in prompt
        assert "**Reação do mercado:**" in prompt or "**Market reaction:**" in prompt
        assert "**3." in prompt and "**4." not in prompt
        assert ("Metric | Now | What management said | Horizon | How to check" in prompt
                or "Indicador | Hoje | O que a gestão disse | Prazo | Como conferir" in prompt)
        assert "[mm:ss]" in prompt and "[hh:mm:ss]" in prompt
        assert "Markdown **bold**" in prompt or "Markdown **negrito**" in prompt
        # The reading is written into the text, never as a labelled "AI interpretation" line.
        assert 'Never label sentences as "AI interpretation"' in prompt or 'Nunca rotule frases como "Interpretação da IA"' in prompt
        assert "previous quarter" in prompt or "trimestre anterior" in prompt
        assert "acronym" in prompt or "sigla" in prompt


def test_auto_transcript_route_keeps_body_out_of_prompt_and_sends_text_once(api, monkeypatch):
    main, client = api
    factory = Mock(wraps=OpenAIClient)
    monkeypatch.setattr(main, "OpenAIClient", factory)
    conn = Mock()
    conn.cursor.return_value.fetchone.return_value = (17,)
    monkeypatch.setattr(main, "get_db_connection", lambda: conn)
    monkeypatch.setattr(main, "fetch_release", Mock(return_value=None))
    transcript = "Apple Q1 FY2026 transcript body " * 30
    monkeypatch.setattr(AutoFetcher, "fetch_transcript", Mock(return_value=FetchedDocument(
        "https://apple.com/call", "Earnings Call Transcript", text=transcript,
    )))
    analyze = Mock(return_value="Analysis [12:34]\n**5. Key moments**\nOld list")
    monkeypatch.setattr(OpenAIClient, "analyze_transcript", analyze)
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    response = client.post("/api/analyze-call-auto", data={
        "company": "Apple", "ano": "2026", "trimestre": "1T", "user_id": "test", "locale": "en",
    })
    assert response.status_code == 200
    assert response.json()["analise_completa"] == "Analysis [12:34]"
    analyze.assert_called_once()
    prompt, text, sources = analyze.call_args.args
    assert "Apple" in prompt and transcript not in prompt
    assert prompt == PromptBuilder().build_call_prompt("Apple", "1T/2026", locale="en")
    assert text == transcript.strip()
    # Last quarter's call (4Q/2025) goes in as a reference source, looked up without a paid web search.
    assert "PREVIOUS QUARTER'S CALL" in sources
    assert ("Apple", "2025", "4T") in [c.args for c in AutoFetcher.fetch_transcript.call_args_list]
    assert AutoFetcher.fetch_transcript.call_args_list[-1].kwargs == {"search": False}
    factory.assert_called_once_with(task="call")


def test_search_error_is_returned_as_502_not_not_found(api, monkeypatch):
    main, client = api
    monkeypatch.setattr(AutoFetcher, "fetch_transcript", Mock(side_effect=SearchError("search unavailable")))
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    response = client.post("/api/analyze-call-auto", data={
        "company": "Apple", "ano": "2026", "trimestre": "1T", "user_id": "test",
    })
    assert response.status_code == 502
    assert response.json()["detail"] == "search unavailable"


def test_saved_call_history_omits_retired_section_but_preserves_financial_reports(api, monkeypatch):
    main, _ = api
    conn = Mock()
    call = {"metadata": {"tipo": "Earnings Call"}, "analise_completa": "Conclusion [12:34]\n**5. Key moments**\nOld list"}
    report = {"metadata": {"tipo": "Financial Report"}, "analise_completa": "**5. Strategic outlook**\nKeep this"}
    conn.cursor.return_value.fetchall.return_value = [
        (1, "Example", "2026", "1Q", "2026-10-14", json.dumps(call)),
        (2, "Example", "2026", "1Q", "2026-10-14", json.dumps(report)),
    ]
    monkeypatch.setattr(main, "get_db_connection", lambda: conn)
    history = main.get_history("test-user", "test-user")
    assert history[0]["conteudo"]["analise_completa"] == "Conclusion [12:34]"
    assert history[1]["conteudo"]["analise_completa"] == report["analise_completa"]


def test_manual_transcript_route_extracts_and_sends_text_once(api, monkeypatch):
    main, client = api
    conn = Mock()
    conn.cursor.return_value.fetchone.return_value = (18,)
    monkeypatch.setattr(main, "get_db_connection", lambda: conn)
    monkeypatch.setattr(main, "fetch_release", Mock(return_value=None))
    transcript = "Apple Q1 FY2026 transcript from uploaded PDF"
    monkeypatch.setattr(OpenAIClient, "extract_text", Mock(return_value=transcript))
    analyze = Mock(return_value="Analysis")
    monkeypatch.setattr(OpenAIClient, "analyze_transcript", analyze)
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    response = client.post("/api/analyze-call", data={
        "empresa": "Apple", "ano": "2026", "trimestre": "1T", "user_id": "test", "locale": "en",
    }, files={"file": ("transcript.pdf", b"placeholder pdf", "application/pdf")})
    assert response.status_code == 200
    analyze.assert_called_once()
    prompt, text, _ = analyze.call_args.args
    assert "Apple" in prompt and transcript not in prompt
    assert prompt == PromptBuilder().build_call_prompt("Apple", "1T/2026", locale="en")
    assert text == transcript


def test_transcript_analysis_sends_text_once_without_file_upload(monkeypatch):
    monkeypatch.delenv("OPENAI_CALL_AGENT_ID", raising=False)
    client = OpenAIClient()
    sent = []
    monkeypatch.setattr(client, "_client", lambda: _Context(client))
    monkeypatch.setattr(client, "_chat", lambda _, content, *a, **k: sent.append(content) or "Analysis")
    transcript = "Apple Q1 FY2026 transcript body"
    assert client.analyze_transcript("Analyze this call", transcript) == "Analysis"
    assert len(sent) == 1 and len(sent[0]) == 1
    assert sent[0][0]["type"] == "input_text"
    assert sent[0][0]["text"].count(transcript) == 1


def test_scanned_manual_transcript_preserves_native_pdf_reading(api, monkeypatch):
    main, client = api
    conn = Mock()
    conn.cursor.return_value.fetchone.return_value = (19,)
    monkeypatch.setattr(main, "get_db_connection", lambda: conn)
    monkeypatch.setattr(OpenAIClient, "extract_text", Mock(side_effect=OpenAIError("No selectable text")))
    analyze = Mock(return_value="Analysis")
    monkeypatch.setattr(OpenAIClient, "analyze_document", analyze)
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    response = client.post("/api/analyze-call", data={
        "empresa": "Apple", "ano": "2026", "trimestre": "1T", "user_id": "test", "locale": "en",
    }, files={"file": ("transcript.pdf", b"scanned pdf", "application/pdf")})
    assert response.status_code == 200
    analyze.assert_called_once()
    assert analyze.call_args.kwargs["pdf_bytes"] == b"scanned pdf"


@pytest.mark.parametrize("issuer", ["CAVA", "SBUX", "PLTR", "BRK.B"])
def test_every_us_symbol_uses_public_archive_without_alias_whitelist(tmp_path, monkeypatch, issuer):
    fetcher = AutoFetcher(tmp_path)
    fetcher.ir_urls = {}
    document = FetchedDocument(f"https://stockanalysis.com/stocks/{issuer.lower()}/transcripts/100-q1-2026/", "Transcript", text="verified")
    download = Mock(return_value=document)
    monkeypatch.setattr(fetcher, "_download_transcript", download)
    assert fetcher._fetch_transcript_ir(issuer, issuer, 2026, 1) == document
    assert download.call_args.args[0] == f"https://stockanalysis.com/stocks/{issuer.lower()}/transcripts/"


def test_cava_archive_selects_requested_fiscal_quarter_and_not_summary(tmp_path, monkeypatch):
    fetcher = AutoFetcher(tmp_path)
    fetcher.ir_urls = {}
    archive = "https://stockanalysis.com/stocks/cava/transcripts/"
    target = archive + "569001-q1-2026/"
    body = "CAVA Group Q1 2026 Earnings Call Transcript\nOperator: " + "Prepared remarks and answers. " * 30
    pages = {
        archive: html_response(archive, '<main>CAVA Group Q1 2026 transcript summary and prepared remarks ' + 'summary ' * 80 +
                               f'<a href="{archive}800-q2-2026/">Earnings Call Q2 2026</a><a href="{target}">Read full transcript</a></main>'),
        target: html_response(target, f'<main>{body}</main>'),
    }
    get = Mock(side_effect=lambda url, **kwargs: pages[url])
    monkeypatch.setattr("requests.get", get)
    fetcher.search_client.search_transcripts = Mock(side_effect=AssertionError("archive should avoid paid search"))
    doc = fetcher.fetch_transcript("CAVA Group, Inc.", 2026, "1Q")
    assert doc and doc.url == target and "Prepared remarks" in doc.text
    assert [c.args[0] for c in get.call_args_list] == [archive, target]
    assert fetcher.fetch_transcript("CAVA", 2026, "1Q").url == target
    assert get.call_count == 2


def test_archive_prefers_the_main_call_and_appends_the_post_earnings_qa(tmp_path, monkeypatch):
    fetcher = AutoFetcher(tmp_path)
    fetcher.ir_urls = {}
    archive = "https://stockanalysis.com/stocks/mu/transcripts/"
    post = archive + "760934-q1-2027-post-call/"
    main_call = archive + "760901-q1-2027/"
    remarks = "Micron Technology Q1 2027 Earnings Call Transcript\nOperator: " + "Prepared remarks on revenue and margins. " * 20
    qa = "Micron Technology Q1 2027 post-earnings analyst call transcript\nOperator: " + "Question and answer session. " * 20
    pages = {
        archive: html_response(archive, f'<main><a href="{post}">Q1 2027 Post-Call Transcript</a><a href="{main_call}">Q1 2027 Earnings Call Transcript</a></main>'),
        main_call: html_response(main_call, f"<main>{remarks}</main>"),
        post: html_response(post, f"<main>{qa}</main>"),
    }
    get = Mock(side_effect=lambda url, **kwargs: pages[url])
    monkeypatch.setattr("requests.get", get)
    fetcher.search_client.search_transcripts = Mock(side_effect=AssertionError("archive should avoid paid search"))
    doc = fetcher.fetch_transcript("MU", 2027, "1T")
    assert doc.url == main_call
    assert doc.text.index("Prepared remarks") < doc.text.index("Post-earnings analyst call") < doc.text.index("Question and answer")


def test_previous_quarter_lookup_never_pays_for_web_search(tmp_path):
    fetcher = AutoFetcher(tmp_path)
    fetcher._fetch_transcript_ir = Mock(return_value=None)
    fetcher.search_client.search_transcripts = Mock(side_effect=AssertionError("no paid search"))
    assert fetcher.fetch_transcript("Apple", "2025", "4T", search=False) is None


def test_archive_rejects_other_issuer_even_if_requested_company_is_mentioned(monkeypatch):
    get = Mock(side_effect=AssertionError("foreign issuer must not be downloaded"))
    monkeypatch.setattr("requests.get", get)
    assert AutoFetcher()._download_transcript("https://stockanalysis.com/stocks/sbux/transcripts/10-q1-2026/", 2026, 1, "CAVA") is None


def test_blocked_source_is_not_found_not_unavailable(tmp_path, monkeypatch):
    fetcher = AutoFetcher(tmp_path)
    fetcher._fetch_transcript_ir = Mock(return_value=None)
    error = requests.HTTPError(response=Mock(status_code=403))
    monkeypatch.setattr("requests.get", Mock(return_value=Mock(raise_for_status=Mock(side_effect=error))))
    fetcher.search_client.search_transcripts = Mock(side_effect=[[
        {"title": "Panvel 3T26 transcrição teleconferência", "url": "https://seekingalpha.com/article/1-panvel-3t26-transcript"},
        {"title": "Panvel 3T26 transcrição teleconferência", "url": "https://example.com/panvel-3t26-transcricao"},
    ], []])
    assert fetcher.fetch_transcript("PNVL3", 2026, "3T") is None
    calls = fetcher.search_client.search_transcripts.call_args_list
    assert calls[0].kwargs["ticker"] == "PNVL3"
    assert requests.get.call_count == 1  # the paywalled host is skipped without a download


def test_network_failure_is_reported_as_unavailable(tmp_path, monkeypatch):
    fetcher = AutoFetcher(tmp_path)
    fetcher._fetch_transcript_ir = Mock(return_value=None)
    monkeypatch.setattr("requests.get", Mock(side_effect=requests.ConnectionError("offline")))
    fetcher.search_client.search_transcripts = Mock(return_value=[
        {"title": "Panvel 3T26 transcrição", "url": "https://example.com/panvel-3t26-transcricao"}])
    with pytest.raises(SearchError):
        fetcher.fetch_transcript("PNVL3", 2026, "3T")


def test_b3_ticker_adds_query_and_excludes_paywalled_domains(monkeypatch):
    from agents.search_client import SearchClient
    client = SearchClient()
    client.api_key = "test-placeholder"
    post = Mock(return_value=Mock(raise_for_status=lambda: None, json=lambda: {"results": []}))
    monkeypatch.setattr("requests.post", post)
    client.search_transcripts("Panvel", 2026, 3, ticker="PNVL3")
    bodies = [call.kwargs["json"] for call in post.call_args_list]
    assert any(body["query"].startswith("PNVL3 3T26") for body in bodies)
    assert all("seekingalpha.com" in body["exclude_domains"] for body in bodies)


def test_call_reaction_label_receives_the_verified_price_table():
    from market_data import REACTION_DATA_PREFIX, with_reaction_table
    window = {"currency": "BRL", "preReleasePerformance": {"5d": {"start": {"time": "2026-10-27", "close": 18.79},
              "end": {"time": "2026-11-04", "close": 18.34}, "changePercent": -2.4}}}
    prompt = PromptBuilder().build_call_prompt("PNVL3", "3T/2026") + REACTION_DATA_PREFIX + json.dumps(window)
    answer = "**6. Perguntas e respostas**\nTexto.\n\n**Reação do mercado:**\nReação justa.\n\n**7. Conclusão da IA**\nTom predominante: confiante."
    assert "| 5 pregões antes |" in with_reaction_table(answer, prompt)


def test_call_context_uses_the_official_release_date_first_and_sends_the_release(api, monkeypatch):
    import asyncio
    main, _ = api
    release = FetchedDocument("https://ri.example/release.pdf", "Release", text="5 de novembro de 2026 – A Fras-le anuncia seus resultados")
    previous = FetchedDocument("https://ri.example/2t.pdf", "Release", text="Guidance para o 3T: receita de R$ 1,2 bilhão")
    monkeypatch.setattr(main, "fetch_release", Mock(side_effect=lambda symbol, year, quarter, **_: release if quarter == "3T" else previous))
    monkeypatch.setattr(AutoFetcher, "fetch_transcript", Mock(return_value=None))
    reaction = Mock(return_value="CONTEXT")
    monkeypatch.setattr(main, "reaction_prompt", reaction)
    market, sources = asyncio.run(main.call_context("FRAS3", "2026", "3T", "transcript text"))
    assert market == "CONTEXT"
    assert reaction.call_args.args[1] == release.text and reaction.call_args.args[2] is False
    assert release.text in sources and previous.text in sources
    assert sources.index(release.text) < sources.index(previous.text)
    monkeypatch.setattr(main, "fetch_release", Mock(side_effect=RuntimeError("offline")))
    market, sources = asyncio.run(main.call_context("FRAS3", "2026", "3T", "transcript text"))
    assert reaction.call_args.args[1] == "transcript text" and reaction.call_args.args[2] is True
    assert sources == ""


def test_jbs_resolves_to_its_nyse_ticker_after_leaving_b3():
    from agents.auto_fetcher import AutoFetcher
    fetcher = AutoFetcher()
    assert {fetcher.resolve_ticker(name) for name in ('JBS', 'jbs', 'JBSS3', 'JBSS32', 'JBS N.V.')} == {'JBS'}


def test_renamed_b3_tickers_resolve_to_their_current_symbols():
    from agents.auto_fetcher import AutoFetcher
    fetcher = AutoFetcher()
    expected = {'NTCO3': 'NATU3', 'EMBR3': 'EMBJ3', 'ELET3': 'AXIA3', 'ELET6': 'AXIA6', 'CCRO3': 'MOTV3',
                'BRFS3': 'MBRF3', 'CPLE6': 'CPLE3', 'AZUL4': 'AZUL3', 'Embraer': 'EMBJ3', 'Eletrobras': 'AXIA3'}
    assert {old: fetcher.resolve_ticker(old) for old in expected} == expected
    assert 'CIEL3' not in fetcher.ir_urls


def test_taurus_release_on_its_ir_site_counts_as_official():
    from types import SimpleNamespace
    from agents.auto_fetcher import AutoFetcher
    import release_pipeline
    fetcher = AutoFetcher()
    assert fetcher.resolve_ticker('TASA4') == 'TASA4'
    doc = SimpleNamespace(url='https://ri.taurusarmas.com.br/Download.aspx?Arquivo=x', text='Taurus Armas S.A. 3T26 ' * 40, pdf_bytes=None, sources=[])
    try:
        release_pipeline.validate_document(doc, fetcher, {'symbol': 'TASA4', 'name': 'TAURUS ARMAS S.A.'}, 2026, 3)
    except release_pipeline.ReleaseError as error:
        assert str(error) != 'source_unverified'


def test_us_tickers_are_not_expanded_into_b3_tickers_that_share_a_prefix():
    from agents.auto_fetcher import AutoFetcher
    fetcher = AutoFetcher()
    assert fetcher.resolve_ticker('CMI') == 'CMI' and fetcher.resolve_ticker('EQT') == 'EQT'
    assert fetcher.resolve_ticker('PETR') == 'PETR4' and fetcher.resolve_ticker('VALE') == 'VALE3'



def test_b3_issuer_uses_public_bvmf_transcript_archive(tmp_path, monkeypatch):
    fetcher = AutoFetcher(tmp_path)
    fetcher.ir_urls = {}
    archive = "https://stockanalysis.com/quote/bvmf/WEGE3/transcripts/"
    other = "https://stockanalysis.com/quote/bvmf/BBAS3/transcripts/1-q3-2026/"
    target = "https://stockanalysis.com/quote/bvmf/WEGE3/transcripts/728000-q3-2026/"
    transcript = "WEG S.A. (BVMF:WEGE3) Q3 2026 Earnings Call Transcript\nOperator: " + "Prepared remarks and question answers. " * 25
    pages = {
        archive: html_response(archive, f'<main><a href="{other}">Q3 2026 Transcript</a><a href="{target}">Q3 2026 Earnings Call Transcript</a></main>'),
        target: html_response(target, f"<article><h1>{transcript.splitlines()[0]}</h1><p>{transcript.splitlines()[1]}</p></article>"),
    }
    calls = []
    monkeypatch.setattr("requests.get", lambda url, **kwargs: calls.append(url) or pages[url])
    fetcher.search_client.search_transcripts = Mock(side_effect=AssertionError("archive should resolve the transcript"))
    doc = fetcher.fetch_transcript("WEGE3", 2026, "3T")
    assert doc and doc.url == target
    assert other not in calls
