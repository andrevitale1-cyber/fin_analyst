import httpx
import pytest

from company_match import same_company
import openai_client


@pytest.mark.parametrize('label,symbol,expected', [
    ('WEGE3', 'WEGE3', True), ('wege3 ', 'WEGE3', True), ('WEG', 'WEGE3', True), ('WEG S.A.', 'WEGE3', True),
    ('WEGE4', 'WEGE3', True), ('PETR4.SA', 'PETR4', True), ('Petrobras', 'PETR4', True), ('Petróleo Brasileiro S.A.', 'PETR3', True),
    ('Microsoft Corporation (MSFT)', 'MSFT', True), ('Microsoft', 'MSFT', True), ('GOOG', 'GOOGL', True), ('Apple Inc.', 'AAPL', True),
    ('Costco', 'COST', True), ('Visa Inc.', 'V', True), ('Berkshire Hathaway', 'BRK-B', True), ('Itaú Unibanco', 'ITUB4', True),
    ('Itaúsa', 'ITUB4', False), ('META3', 'META', False), ('B3 (B3SA3)', 'B3SA3', True), ('B3SA', 'B3SA3', False), ('Vale', 'PETR4', False), ('Apple', 'MSFT', False), ('', 'MSFT', False), (None, 'MSFT', False),
])
def test_same_company(label, symbol, expected):
    assert same_company(label, symbol) is expected


def test_chat_text_sends_a_plain_prompt_and_logs_its_usage(monkeypatch):
    # The real request path: the usage record reads the prompt back, so a plain string prompt must not break it.
    sent = []

    def handler(request):
        sent.append(request.read())
        return httpx.Response(200, json={'status': 'completed', 'usage': {'input_tokens': 3, 'output_tokens': 2},
                                          'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '{"points": []}'}]}]})
    real = httpx.Client
    monkeypatch.setattr(openai_client.httpx, 'Client', lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setenv('OPENAI_API_KEY', 'test')
    client = openai_client.OpenAIClient(task='general')
    assert client.chat_text('Choose the points.', 'system', max_tokens=50) == '{"points": []}'
    assert b'input_text' in sent[0] and len(client.usage_calls) == 1
