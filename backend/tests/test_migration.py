"""Regressões offline: sem banco, credenciais reais ou publicações no X."""
import importlib
import io
import json
from pathlib import Path
import sys
from unittest.mock import Mock

import httpx
import pytest
from pypdf import PdfWriter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from openai_client import OpenAIClient, OpenAIError
from agents.auto_fetcher import AutoFetcher
from agents.prompt_builder import PromptBuilder
from agents.sec_fetcher import FetchedDocument, SECFetcher
from report_generator import _parse_sections, generate_report_html


def official_release(company='Apple', year=2025, quarter=1):
    return FetchedDocument('https://www.sec.gov/report.htm','SEC',text=
        f'{company} reports Q{quarter} {year} financial results. Revenue increased to 100 million. '+
        'Net income increased to 20 million, operating income 25 million. '+
        'Consolidated quarterly revenue and net income, currency USD. '*6)


ANALYSIS = "\n".join(f"Seção {i}: Teste\nResultados do trimestre.\nNota Seção {i}: 4/5" for i in range(1, 5)) + '\nSeção 5: Conclusão\nEmpresa com resultados consistentes.\nNota Geral: 4/5\n```json\n[{"name":"1T25","receita":100,"lucro":20,"margemBruta":40,"margemLiquida":20,"segmentos":[{"nome":"Serviços","valor":100}]}]\n```'


@pytest.fixture
def openai_client(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    return OpenAIClient()


def transport(monkeypatch, handler):
    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))


def answer(text="Resposta"):
    return httpx.Response(200, json={"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]})


def test_native_upload(monkeypatch, openai_client):
    calls = []
    def handler(request):
        calls.append(request)
        if request.url.path == "/v1/files":
            assert b"user_data" in request.content
            return httpx.Response(200, json={"id": "file-test"})
        payload = json.loads(request.content)
        assert payload["store"] is False
        assert payload["input"][0]["content"][1] == {"type": "input_file", "file_id": "file-test"}
        return answer()
    transport(monkeypatch, handler)
    assert openai_client.analyze_document("Prompt", pdf_bytes=b"%PDF-test") == "Resposta"
    assert len(calls) == 2


@pytest.mark.parametrize("upload_fails", [True, False])
def test_pdf_text_fallback(monkeypatch, openai_client, upload_fails):
    monkeypatch.setattr(OpenAIClient, "extract_text", staticmethod(lambda _: "Resultados 1T25"))
    def handler(request):
        if request.url.path.endswith("files"):
            return httpx.Response(400) if upload_fails else httpx.Response(200, json={"id": "file-test"})
        content = json.loads(request.content)["input"][0]["content"]
        if any(c.get("type") == "input_file" for c in content):
            return httpx.Response(400)
        assert "--- TEXTO DO PDF ---\nResultados 1T25" in content[0]["text"]
        return answer()
    transport(monkeypatch, handler)
    assert openai_client.analyze_document("Prompt", pdf_bytes=b"%PDF-test") == "Resposta"


def test_http_error_does_not_leak_body(monkeypatch, openai_client):
    transport(monkeypatch, lambda _: httpx.Response(401, text="test-placeholder private document"))
    with pytest.raises(OpenAIError, match=r"HTTP 401") as exc:
        openai_client.chat_text("Prompt")
    assert "test-placeholder" not in str(exc.value)
    assert "private document" not in str(exc.value)


def test_blank_pdf_rejected():
    out = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(640, 260)
    writer.write(out)
    with pytest.raises(OpenAIError, match="texto selecionável"):
        OpenAIClient.extract_text(out.getvalue())


def test_cache_persists_without_refetch(tmp_path, monkeypatch):
    document = FetchedDocument("https://www.sec.gov/report.htm", "SEC", text="Apple financial results")
    fetch = Mock(return_value=document)
    monkeypatch.setattr(SECFetcher, "fetch", fetch)
    assert AutoFetcher(tmp_path).fetch_result_pdf("aapl", "2025", "1T") == document
    assert AutoFetcher(tmp_path).fetch_result_pdf("AAPL", "2025", "Q1") == document
    fetch.assert_called_once_with("AAPL", 2025, 1)


def test_brazilian_ticker_without_share_class_resolves_to_b3():
    fetcher = AutoFetcher()
    assert fetcher.resolve_ticker("ITUB") == "ITUB4"
    assert fetcher.resolve_ticker("VALE") == "VALE3"
    assert fetcher.resolve_ticker("MRVL") == "MRVL"


def test_search_candidates_allow_official_result_pages_without_period_in_title():
    fetcher = AutoFetcher()
    candidates = fetcher._candidates([
        {"title": "Itaú Unibanco — Central de Resultados", "url": "https://ri.example.com/resultados"},
        {"title": "Annual report", "url": "https://ri.example.com/annual.pdf"},
    ], 2025, 1)
    assert [candidate["url"] for candidate in candidates] == ["https://ri.example.com/resultados"]


def test_official_result_page_follows_quarter_pdf_link(monkeypatch):
    fetcher = AutoFetcher()
    html = '<html><body>Resultados 1T25<a href="/release.pdf">1T25 Release de Resultados</a></body></html>'
    pdf = Mock(content=b"%PDF-test", url="https://ri.example.com/release.pdf", headers={"Content-Type": "application/pdf"})
    page = Mock(content=html.encode(), text=html, url="https://ri.example.com/resultados", headers={"Content-Type": "text/html"})
    monkeypatch.setattr("requests.get", Mock(side_effect=[page, pdf]))
    monkeypatch.setattr(OpenAIClient, "extract_text", staticmethod(lambda _: "Resultados 1T25 Receita líquida"))
    document = fetcher._download_release(page.url, 2025, 1)
    assert document and document.pdf_bytes == b"%PDF-test" and document.source == "RI"


def test_prompt_and_parser_support_english_analysis_and_long_term_score(api):
    prompt = PromptBuilder().build_prompt("MRVL", "Release text", locale="en", periodo="2T/2026")
    assert "OUTPUT LANGUAGE: English" in prompt
    assert "Section 1: Operating Performance and Top Line" in prompt
    assert "backlog" in prompt and "NÃO é uma média aritmética" in prompt

    main, _ = api
    analysis = """Quarter overview in English.
Section 1: Operating Performance and Top Line
**Revenue reached $2.0 billion, up 20%.**
Section Score 1: 5/5
Section 2: Profitability and Margins
Margin expanded.
Section Score 2: 4/5
Section 3: Capital Structure and Risk Management
Cash conversion remained strong.
Section Score 3: 4/5
Section 4: Net Income Summary
Net income included a one-off charge.
Section Score 4: 3/5
Section 5: Strategic Conclusion and Outlook
**AI Conclusion:** Durable growth is supported by contracted demand.
Section 6: Final Rating
Overall Score: 4/5
"""
    parsed = main.parse_results(analysis)
    assert parsed["nota_geral"] == 4
    assert parsed["tese_investimento"].startswith("**AI Conclusion:**")
    sections = _parse_sections(analysis)
    assert sections[0]["body"] == "Quarter overview in English."
    assert sections[1]["nota"] == 5


@pytest.mark.parametrize("prefix", ["", "## ", "### ", "## **"])
@pytest.mark.parametrize("language", ["Section", "Seção"])
def test_quarterly_thesis_accepts_markdown_headings_without_scores_or_chart_json(api, prefix, language):
    main, _ = api
    suffix = "**" if prefix.endswith("**") else ""
    thesis = "**Cash conversion improved.** Growth supports the business.\n\n**AI Conclusion:** A balanced quarter."
    analysis = f"Introduction.\n\n{prefix}{language} 5: Conclusion{suffix}\n\n{thesis}\n\n{prefix}{language} 6: Rating{suffix}\nOverall Score: 4/5\n## Section 7: Charts\n```json\n[]\n```"
    assert main.parse_results(analysis)["tese_investimento"] == thesis


def test_history_recovers_quarterly_thesis_from_saved_analysis_without_regeneration(api, monkeypatch):
    main, client = api
    original = {"metadata": {"empresa": "WEGE3", "periodo": "2T/2026"},
                "data": {"nota_geral": 4, "tese_investimento": "Análise concluída. Ver detalhes no relatório."},
                "analise_completa": "Introduction.\n## Section 5: Strategic Conclusion\n**High ROIC supports resilience.**\n## Section 6: Rating\nOverall Score: 4/5"}
    conn = Mock(); conn.cursor.return_value.fetchall.return_value = [(216, "WEGE3", "2026", "2T", "2026-10-19", json.dumps(original))]
    monkeypatch.setattr(main, "get_db_connection", lambda: conn)
    monkeypatch.setattr(main, "OpenAIClient", Mock(side_effect=AssertionError("No paid regeneration")))
    result = client.get("/api/history", params={"user_id": "test"})
    assert result.status_code == 200
    assert result.json()[0]["conteudo"]["data"]["tese_investimento"] == "**High ROIC supports resilience.**"
    assert result.json()[0]["conteudo"]["data"]["nota_geral"] == 4
    conn.commit.assert_not_called()


def test_unmapped_petr4_wrong_quarter_rejected(tmp_path, monkeypatch):
    fetcher = AutoFetcher(tmp_path)
    fetcher.ir_urls = {}
    fetcher.search_client.search_financial_reports = Mock(return_value=[
        {"title": "Petrobras resultados 4T24", "url": "https://example.com/release-4T24.pdf"},
        {"title": "Petrobras resultados 2025", "url": "https://example.com/release-2025.pdf"},
    ])
    download = Mock(side_effect=AssertionError("Não deve baixar trimestre errado"))
    monkeypatch.setattr("requests.get", download)
    assert fetcher.fetch_result_pdf("PETR4", "2025", "1T") is None
    assert not list(tmp_path.iterdir())
    fetcher.search_client.search_financial_reports.assert_called_once_with("PETR4", 2025, "1T")


def test_transcript_search_uses_company_name_and_selected_quarter(tmp_path):
    fetcher = AutoFetcher(tmp_path)
    document = FetchedDocument("https://example.com/1q25-transcript.pdf", "Earnings Call Transcript", pdf_bytes=b"%PDF-test")
    fetcher._fetch_transcript_ir = Mock(return_value=None)
    fetcher.search_client.search_transcripts = Mock(return_value=[
        {"title": "Itaú Unibanco earnings call transcript 2Q25", "url": "https://example.com/2q25-transcript.pdf"},
        {"title": "Itaú Unibanco earnings call transcript 1Q25", "url": "https://example.com/1q25-transcript.pdf"},
    ])
    fetcher._download_transcript = Mock(return_value=document)
    assert fetcher.fetch_transcript("Itaú Unibanco", "2025", "1T") == document
    fetcher._download_transcript.assert_called_once_with("https://example.com/1q25-transcript.pdf", 2025, 1, "ITUB4")


@pytest.mark.parametrize("selected", ["file:///secret.pdf", "https://other.test/1T25.pdf", None])
def test_picker_rejects_unlisted_urls(tmp_path, monkeypatch, selected):
    fetcher = AutoFetcher(tmp_path)
    fetcher.ir_urls = {}
    fetcher.search_client.search_financial_reports = Mock(return_value=[
        {"title": "Resultados 1T25", "url": "https://example.com/a.pdf"},
        {"title": "Resultados 1T25", "url": "https://example.com/b.pdf"},
    ])
    monkeypatch.setattr(OpenAIClient, "chat_text", Mock(return_value=json.dumps({"pdf_url": selected})))
    fetcher._download_release = Mock(return_value=None)
    assert fetcher.fetch_result_pdf("PETR4", 2025, "1T") is None
    assert all(call.args[0] in ("https://example.com/a.pdf", "https://example.com/b.pdf")
               for call in fetcher._download_release.call_args_list)


def test_pdf_content_period_verified(tmp_path, monkeypatch):
    fetcher = AutoFetcher(tmp_path)
    response = Mock(content=b"%PDF-test", url="https://example.com/release-1T25.pdf")
    monkeypatch.setattr("requests.get", Mock(return_value=response))
    monkeypatch.setattr(OpenAIClient, "extract_text", Mock(return_value="Resultados 4T24 comparativo 1T25"))
    assert fetcher._download_release(response.url, 2025, 1) is None
    monkeypatch.setattr(OpenAIClient, "extract_text", Mock(return_value="Resultados 1T25 comparativo 1T24"))
    assert fetcher._download_release(response.url, 2025, 1).pdf_bytes == b"%PDF-test"


def test_sec_fiscal_quarter_uses_report_date_not_calendar(monkeypatch):
    from unittest.mock import Mock
    fetcher = SECFetcher()
    monkeypatch.setattr(fetcher, "_catalog", lambda: [{"ticker": "MU", "cik_str": 723125}])
    filings = {"form": ["10-Q", "10-Q"], "filingDate": ["2026-06-24", "2026-03-19"],
               "reportDate": ["2026-05-28", "2026-02-26"], "accessionNumber": ["q3", "q2"],
               "primaryDocument": ["q3.htm", "q2.htm"]}
    facts = {"facts": {"us-gaap": {"Revenue": {"units": {"USD": [
        {"fy": 2026, "fp": "Q2", "form": "10-Q", "accn": "q2", "end": "2026-02-26"},
        {"fy": 2026, "fp": "Q3", "form": "10-Q", "accn": "q3", "end": "2026-05-28"},
        {"fy": 2026, "fp": "Q2", "form": "10-Q", "accn": "q2", "end": "2025-02-27"},
    ]}}}}}
    def get(url):
        return Mock(json=lambda: facts if "companyfacts" in url else {"filings": {"recent": filings}})
    monkeypatch.setattr(fetcher, "_get", get)
    monkeypatch.setattr(fetcher, "_filing_document", lambda batch, i, cik, **kw: FetchedDocument(batch["primaryDocument"][i], "SEC", text="Micron"))
    assert fetcher.fetch("MU", 2026, 2).url == "q2.htm"
    assert fetcher.fetch("MU", 2026, 3).url == "q3.htm"


def test_sec_fourth_quarter_does_not_return_annual_filing(monkeypatch):
    from unittest.mock import Mock
    fetcher = SECFetcher()
    monkeypatch.setattr(fetcher, "_catalog", lambda: [{"ticker": "MU", "cik_str": 723125}])
    filings = {"form": ["10-K"], "filingDate": ["2026-10-01"], "reportDate": ["2026-08-31"],
               "accessionNumber": ["annual"], "primaryDocument": ["annual.htm"]}
    facts = {"facts": {"gaap": {"x": {"units": {"USD": [
        {"fy": 2026, "fp": "FY", "form": "10-K", "accn": "annual", "end": "2026-08-31"}
    ]}}}}}
    monkeypatch.setattr(fetcher, "_get", lambda url: Mock(json=lambda: facts if "companyfacts" in url else {"filings": {"recent": filings}}))
    assert fetcher.fetch("MU", 2026, 4) is None


def test_sec_web_result_follows_exhibit_without_period_in_link_title(monkeypatch):
    url = 'https://www.sec.gov/Archives/edgar/data/1018724/0001/amzn.htm'
    cover = '<html>FORM 8-K Item 2.02 Third quarter 2026<a href="#ex99">Exhibit 99</a><a href="amzn-ex991.htm">Press Release dated</a></html>'
    release = '<html>Amazon third quarter 2026 Net sales increased to $201.9 billion. Net income was $20.7 billion.</html>'
    calls = []
    def get(self, target):
        calls.append(target)
        html = cover if target == url else release
        return Mock(text=html, content=html.encode(), url=target, headers={'Content-Type':'text/html'})
    monkeypatch.setattr(SECFetcher, '_get', get)
    document = AutoFetcher()._download_release(url, 2026, 3)
    assert document.url.endswith('/amzn-ex991.htm')
    assert '201.9' in document.text and document.source == 'SEC'
    assert calls == [url, url.rsplit('/', 1)[0]+'/amzn-ex991.htm']


def test_sec_notice_without_financial_exhibit_is_rejected(monkeypatch):
    from bs4 import BeautifulSoup
    url = 'https://www.sec.gov/Archives/edgar/data/1/2/cover.htm'
    soup = BeautifulSoup('<html>FORM 8-K Third quarter 2026 earnings release<a href="#99">99.1</a><a href="https://other.example/99.htm">99.1</a></html>', 'html.parser')
    fetcher = SECFetcher()
    get = Mock()
    monkeypatch.setattr(fetcher, '_get', get)
    assert fetcher.fetch_earnings_exhibit(url, soup) is None
    get.assert_not_called()


@pytest.mark.parametrize('route', ['analyze', 'analyze-auto'])
def test_unrateable_quarterly_analysis_is_not_saved_or_charged(api, monkeypatch, openai_client, route):
    main, client = api
    conn = Mock()
    conn.cursor.return_value.fetchone.return_value = None
    monkeypatch.setattr(main, 'get_db_connection', lambda: conn)
    monkeypatch.setattr(OpenAIClient, 'analyze_document', lambda *a, **k: 'Section Score 1: Not rateable\nOverall Score: Not rateable')
    monkeypatch.setattr(AutoFetcher, 'fetch_result_pdf', lambda *a: official_release('Amazon',2026,3))
    response = client.post('/api/'+route, data={'ticker':'AMZN','empresa':'AMZN','ano':'2026','trimestre':'3T','user_id':'test','locale':'en'}, files={'file':('release.pdf',b'%PDF-test')})
    assert response.status_code == 422
    assert 'No analysis was saved or charged' in response.json()['detail']
    statements = [call.args[0] for call in conn.cursor.return_value.execute.call_args_list]
    assert not any('INSERT INTO historico' in sql or "state='completed'" in sql for sql in statements)


@pytest.mark.parametrize('route',['analyze','analyze-auto'])
def test_missing_event_prices_stop_before_ai_save_and_charge(api,monkeypatch,openai_client,route):
    import market_data
    main,client=api
    monkeypatch.setattr(main,'reaction_prompt',Mock(side_effect=market_data.MarketDataUnavailable()))
    monkeypatch.setattr(AutoFetcher,'fetch_result_pdf',lambda *a:official_release('Amazon',2026,3))
    monkeypatch.setattr(OpenAIClient,'extract_text',lambda *a:'Amazon October 29, 2026 announces results')
    analyze=Mock()
    complete=Mock()
    monkeypatch.setattr(OpenAIClient,'analyze_document',analyze)
    monkeypatch.setattr(main,'complete_usage',complete)
    response=client.post('/api/'+route,data={'ticker':'AMZN','empresa':'AMZN','ano':'2026','trimestre':'3T','user_id':'test'},files={'file':('release.pdf',b'%PDF-test')})
    assert response.status_code==503
    analyze.assert_not_called()
    complete.assert_not_called()


def test_openai_web_search_without_tavily(monkeypatch, openai_client):
    from agents.search_client import SearchClient
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    calls = []
    def handler(request):
        calls.append(json.loads(request.content))
        return answer('[{"title":"Resultados 1T25","url":"https://ri.example.com/release-1T25.pdf"}]')
    transport(monkeypatch, handler)
    links = SearchClient().search_financial_reports("PETR4", 2025, "1T")
    assert links[0]["url"].endswith("1T25.pdf")
    assert calls[0]["tools"] == [{"type": "web_search", "search_context_size": "low"}]
    assert calls[0]["tool_choice"] == "required"


@pytest.mark.parametrize("response_text", ["Invalid JSON", "{}", "null"])
def test_invalid_search_response_is_not_report_not_found(monkeypatch, openai_client, response_text):
    from agents.search_client import SearchClient, SearchError
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    transport(monkeypatch, lambda _: answer(response_text))
    with pytest.raises(SearchError):
        SearchClient().search_financial_reports("VIVA3", 2026, "1T")


def test_search_rejects_local_urls():
    assert not AutoFetcher._valid_url("http://127.0.0.1/release.pdf")
    assert not AutoFetcher._valid_url("http://localhost/release.pdf")
    assert AutoFetcher._valid_url("https://ri.example.com/release.pdf")


def test_period_names_and_dates():
    assert AutoFetcher._period_matches("Resultados do primeiro trimestre de 2025", 2025, 1)
    assert AutoFetcher._period_matches("First quarter ended March 31, 2025", 2025, 1)
    assert not AutoFetcher._period_matches("Resultados do quarto trimestre de 2024", 2025, 1)


@pytest.fixture
def api(monkeypatch):
    # Evita efeitos colaterais do init_db() ao importar o backend legado.
    monkeypatch.setattr("psycopg2.connect", Mock())
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    main = importlib.import_module("main")
    monkeypatch.setattr('release_pipeline.issuer_identity',lambda symbol:{'symbol':symbol})
    monkeypatch.setattr('release_pipeline.stored',lambda *a,**kw:None)
    from fastapi.testclient import TestClient
    main.app.dependency_overrides[main.analysis_access] = lambda: None
    main.app.dependency_overrides[main.require_active_user] = lambda: "test"
    try:
        yield main, TestClient(main.app)
    finally:
        main.app.dependency_overrides.pop(main.analysis_access, None)
        main.app.dependency_overrides.pop(main.require_active_user, None)


@pytest.mark.parametrize("route", ["analyze", "analyze-auto", "analyze-call"])
def test_missing_key(api, monkeypatch, route):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    _, client = api
    result = client.post("/api/" + route, data={"empresa": "AAPL", "ticker": "AAPL", "ano": "2025", "trimestre": "1T", "user_id": "test"}, files={"file": ("report.pdf", b"%PDF-test")})
    assert result.status_code == 500
    assert result.json() == {"detail": "Chave OPENAI_API_KEY não encontrada"}


def test_manual_auto_same_parser_and_saved_format(api, monkeypatch, openai_client):
    main, client = api
    factory = Mock(wraps=OpenAIClient)
    monkeypatch.setattr(main, "OpenAIClient", factory)
    conn = Mock()
    conn.cursor.return_value.fetchone.return_value = (7,)
    monkeypatch.setattr(main, "get_db_connection", lambda: conn)
    analyze = Mock(return_value=ANALYSIS)
    monkeypatch.setattr(OpenAIClient, "analyze_document", analyze)
    monkeypatch.setattr(AutoFetcher, "fetch_result_pdf", lambda *a: official_release())
    data = {"empresa": "AAPL", "ticker": "AAPL", "ano": "2025", "trimestre": "1T", "user_id": "test"}
    manual = client.post("/api/analyze", data=data, files={"file": ("report.pdf", b"%PDF-test")})
    automatic = client.post("/api/analyze-auto", data=data)
    assert manual.status_code == automatic.status_code == 200
    assert manual.json()["data"] == automatic.json()["data"]
    assert automatic.json()["source"]["name"] == "SEC"
    assert manual.json()["data"]["nota_geral"] == 4
    history_insert = next(call for call in reversed(conn.cursor.return_value.execute.call_args_list) if "INSERT INTO historico" in call.args[0])
    saved = json.loads(history_insert.args[1][3])
    assert set(saved) == {"metadata", "data", "analise_completa"}
    assert analyze.call_args.kwargs["pdf_text"] == official_release().text
    assert len(factory.call_args_list) == 2
    assert all(call.kwargs == {"task": "analysis"} for call in factory.call_args_list)


def test_auto_not_found_requests_manual_upload(api, monkeypatch, openai_client):
    _, client = api
    monkeypatch.setattr(AutoFetcher, "fetch_result_pdf", lambda *a: None)
    result = client.post("/api/analyze-auto", data={"ticker": "PETR4", "ano": "2025", "trimestre": "1T", "user_id": "test"})
    assert result.status_code == 404
    assert "upload manual" in result.json()["detail"]


def test_recent_analyses_use_authenticated_account(api, monkeypatch):
    from unittest.mock import MagicMock
    main, client = api
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = [(9, 'MU', '{"metadata":{"periodo":"2T/2026"}}')]
    monkeypatch.setattr(main, 'get_db_connection', lambda: conn)
    main.app.dependency_overrides[main.require_report_user] = lambda: 'owner'
    main.app.dependency_overrides[main.require_active_user] = lambda: 'owner'
    try:
        response = client.get('/api/recent-analyses?user_id=other')
        assert response.status_code == 200 and response.json()[0]['symbol'] == 'MU'
        assert cursor.execute.call_args.args[1] == ('owner',)
    finally:
        main.app.dependency_overrides.pop(main.require_report_user, None)


def test_auto_reuses_public_analysis_for_another_user(api, monkeypatch, openai_client):
    main, client = api
    shared = {}
    class Cursor:
        def execute(self, sql, params=None):
            self.result = None
            if "SELECT response_text FROM public_quarterly_cache" in sql:
                self.result = (shared[params[0]],) if params[0] in shared else None
            elif "INSERT INTO public_quarterly_cache" in sql:
                shared[params[0]] = params[1]
            elif "INSERT INTO historico" in sql:
                shared.setdefault("users", []).append(params[-1])
                self.result = (len(shared["users"]),)
        def fetchone(self): return self.result
        def close(self): pass
    class Connection:
        def cursor(self): return Cursor()
        def commit(self): pass
        def close(self): pass
    monkeypatch.setattr(main, "get_db_connection", Connection)
    monkeypatch.setattr(main, "save_analysis_document", lambda *a, **k: None)
    monkeypatch.setattr(main, "note_official_result", lambda *a, **k: None)
    analyze = Mock(return_value=ANALYSIS)
    monkeypatch.setattr(OpenAIClient, "analyze_document", analyze)
    monkeypatch.setattr(AutoFetcher, "fetch_result_pdf", lambda *a: official_release())
    data = {"ticker": "AAPL", "ano": "2025", "trimestre": "1T", "user_id": "first", "locale": "pt"}
    first = client.post("/api/analyze-auto", data=data)
    second = client.post("/api/analyze-auto", data={**data, "user_id": "second"})
    assert first.status_code == second.status_code == 200
    assert shared["users"] == ["first", "second"]
    assert first.json()["id"] != second.json()["id"]
    assert analyze.call_count == 1
    third = client.post("/api/analyze-auto", data={**data, "user_id": "second", "locale": "en"})
    assert third.status_code == 200 and analyze.call_count == 2


def test_auto_search_outage_is_retryable_instead_of_report_not_found(api, monkeypatch, openai_client):
    from agents.search_client import SearchError
    _, client = api
    monkeypatch.setattr(AutoFetcher, "fetch_result_pdf", Mock(side_effect=SearchError("PROVIDER_PRIVATE_DETAIL")))
    result = client.post("/api/analyze-auto", data={"company": "Weg", "ano": "2026", "trimestre": "1T", "user_id": "test"})
    assert result.status_code == 503
    assert "temporariamente" in result.json()["detail"] and "PROVIDER_PRIVATE_DETAIL" not in result.text


def test_auto_partial_category_is_saved_cached_and_never_shown_as_zero(api,monkeypatch,openai_client):
    main,client=api
    conn=Mock();conn.cursor.return_value.fetchone.return_value=(7,)
    monkeypatch.setattr(main,'get_db_connection',lambda:conn)
    monkeypatch.setattr(AutoFetcher,'fetch_result_pdf',lambda *a:official_release())
    response=ANALYSIS.replace('Nota Seção 3: 4/5','**Nota Seção 3:** N/A')
    monkeypatch.setattr(OpenAIClient,'analyze_document',lambda *a,**kw:response)
    completed=Mock();monkeypatch.setattr(main,'complete_usage',completed)
    result=client.post('/api/analyze-auto',data={'ticker':'AAPL','ano':'2025','trimestre':'1T','user_id':'test'})
    assert result.status_code==200
    assert result.json()['data']['divida_nota'] is None
    assert result.json()['data']['rated_fundamentals']==3
    sql=[call.args[0] for call in conn.cursor.return_value.execute.call_args_list]
    assert any('INSERT INTO public_quarterly_cache' in statement for statement in sql)
    assert any('INSERT INTO historico' in statement for statement in sql)
    completed.assert_called_once()


def test_wrong_source_is_rejected_before_ai_history_and_usage(api,monkeypatch,openai_client):
    main,client=api
    conn=Mock();monkeypatch.setattr(main,'get_db_connection',lambda:conn)
    monkeypatch.setattr(AutoFetcher,'fetch_result_pdf',lambda *a:official_release('Suzano'))
    analyze=Mock();monkeypatch.setattr(OpenAIClient,'analyze_document',analyze)
    completed=Mock();monkeypatch.setattr(main,'complete_usage',completed)
    result=client.post('/api/analyze-auto',data={'ticker':'AAPL','ano':'2025','trimestre':'1T','user_id':'test'})
    assert result.status_code==422 and result.headers['x-error-code']=='issuer_mismatch'
    analyze.assert_not_called();completed.assert_not_called()


def test_report_invalid_chart_data():
    html = generate_report_html({"metadata": {"empresa": "AAPL", "periodo": "1T/2025"}, "analise_completa": ANALYSIS.split('```')[0], "data": {"chart_data": {"invalid": 1}}})
    assert 'const CD = [];' in html
    assert "Sem série histórica neste relatório" in html
    assert 'width="640" height="260"' in html
    assert 'Rascunhos para o X' not in html
    assert 'Análise de AAPL (1T/2025): nota geral' not in html


def test_bot_generates_drafts_even_with_write_credentials(monkeypatch, tmp_path):
    from agents.x_replier_agent import XReplierAgent
    monkeypatch.chdir(tmp_path)
    for key in ("X_CONSUMER_KEY", "X_CONSUMER_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"):
        monkeypatch.setenv(key, "test-placeholder")
    agent = XReplierAgent()
    agent.client = Mock()
    agent.client.search_recent_tweets.return_value = Mock(data=[Mock(id="123", author_id="456", text="$AAPL earnings")])
    agent.is_already_replied = Mock(return_value=False)
    agent.get_company_analysis_from_db = Mock(return_value=None)
    agent.generate_reply_text = Mock(return_value="Rascunho")
    agent.record_reply_history = Mock()
    result = agent.run_auto_replier(limit=1)
    assert result["draft_only"] and result["replies_processed"] == 1
    agent.client.create_tweet.assert_not_called()
    agent.record_reply_history.assert_not_called()


@pytest.mark.parametrize("locale,heading,overall", [("pt","Seção 6: Nota Final","Nota Geral: X/5"),("en","Section 6: Final Rating","Overall Score: X/5")])
def test_quarterly_prompt_experiment_preserves_ratings_without_chart_section(locale,heading,overall):
    from agents.prompt_builder import PromptBuilder
    prompt=PromptBuilder().build_prompt("WEGE3","Supplied release",locale=locale,periodo="1T/2026")
    assert heading in prompt and overall in prompt
    assert "Seção 7" not in prompt and "Section 7" not in prompt and "```json" not in prompt
    assert "NÃO é uma média aritmética" in prompt and "Não use 3 ou 4 como refúgio" in prompt
    assert "merece 1/5" in prompt and "merece 5/5" in prompt
    assert "Nunca escreva frases sobre o que o release" in prompt
    assert "Não atribua nota por empresa" in prompt
    assert "Supplied release" in prompt
