import base64
import csv
import hashlib
from dataclasses import asdict, replace
import json
import ipaddress
import logging
import os
from pathlib import Path
import re
import tempfile
import time
import zipfile
import unicodedata
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from agents.search_client import BLOCKED_TRANSCRIPT_DOMAINS, SearchClient, SearchError
from agents.equibles_client import EquiblesClient
from agents import cvm_ipe, cvm_itr
from agents.sec_fetcher import FetchedDocument, SECFetcher
from openai_client import OpenAIClient, OpenAIError

POST_CALL = re.compile(r"post[-\s]?(?:earnings[-\s]?)?call|post[-\s]?earnings", re.I)

logger = logging.getLogger("uvicorn.error")


class AutoFetcher:
    _small_caps = None
    _small_caps_expires = 0
    # Query Vivara's verified catalogue without depending on the RI site's certificate chain.
    mziq_catalogs = {"VIVA3": ("61a4df2d-a461-44d6-9128-da74058019db", "release-de-resultados"),
                     "TFCO4": ("8e49886e-dded-49c0-b8db-c35451e75eed", "central_release_de_resultados "),
                     "PNVL3": ("d19425c2-0ba6-490e-af3b-87fc04d4fc88", "press_release"),
                     "ITUB4": ("42787847-4cf6-4461-94a5-40ed237dca33", "central_analise_gerencial_da_operacao")}
    transcript_issuers = {
        "CAVA": ("CAVA Group", "CAVA"), "NKE": ("NIKE",), "MU": ("Micron", "Micron Technology"),
        "SK HYNIX": ("SK hynix",),
        "TFCO4": ("Track & Field", "Track and Field", "TRACK FIELD"),
        "PNVL3": ("Panvel", "Dimed"),
        "RADL3": ("RD Saúde", "RDsaúde", "Raia Drogasil", "RaiaDrogasil"),
        "BBSE3": ("BB Seguridade", "BB Seguros"),
        "AAPL": ("Apple",), "MSFT": ("Microsoft",), "GOOGL": ("Alphabet", "Google"),
        "AMZN": ("Amazon",), "META": ("Meta", "Facebook"), "NVDA": ("Nvidia",), "TSLA": ("Tesla",),
        "MCD": ("McDonald's", "McDonald’s", "McDonalds"),
        "ITUB4": ("Itaú Unibanco", "Itaú"), "ITSA4": ("Itaúsa",), "BBAS3": ("Banco do Brasil",),
        "BBDC4": ("Bradesco",), "SANB11": ("Santander Brasil", "Santander"),
        "PETR4": ("Petrobras",), "VALE3": ("Vale",), "ABEV3": ("Ambev",), "WEGE3": ("WEG",),
        "RENT3": ("Localiza",), "LREN3": ("Lojas Renner",), "B3SA3": ("B3",), "VIVA3": ("Vivara",),
    }
    def __init__(self, cache_dir=None):
        base_dir = Path(__file__).resolve().parent.parent
        self.ir_urls = json.loads((base_dir / "data/ir_map.json").read_text(encoding="utf-8"))
        self.watchlist = [
            {"ticker": ticker, "mercado": "US" if re.fullmatch(r"[A-Z]{1,5}", ticker) else "B3", "ir_url": url}
            for ticker, url in self.ir_urls.items()
        ]
        self.search_client = SearchClient()
        self.equibles_client = EquiblesClient()
        self.cache_dir = Path(cache_dir or os.getenv("REPORT_CACHE_DIR", str(Path(tempfile.gettempdir()) / "finanalyzer-releases")))
        self._transcript_download_failed = False
        self.allow_web = True
        self.cvm_issuer = (None, None)  # (CVM code, CNPJ) set by the release pipeline from B3's catalogue
        self.cvm_name = None  # CVM registrant name pattern for Brazilian issuers listed abroad

    def resolve_ticker(self, ticker):
        """Accept common Brazilian symbols typed without their share-class suffix."""
        ticker = ticker.strip().upper()
        ticker = re.sub(r"^((?:[A-Z]{4}|B3SA)\d{1,2})\.SA$", r"\1", ticker)
        company_aliases = {
            "ITAU": "ITUB4", "ITAU UNIBANCO": "ITUB4", "ITAU UNIBANCO HOLDING": "ITUB4",
            "PETROBRAS": "PETR4", "PETROLEO BRASILEIRO": "PETR4", "VALE": "VALE3",
            "AMBEV": "ABEV3", "BRADESCO": "BBDC4", "BANCO DO BRASIL": "BBAS3",
            "ITAUSA": "ITSA4", "SANTANDER BRASIL": "SANB11", "WEG": "WEGE3",
            "WEG S.A.": "WEGE3", "WEG S A": "WEGE3", "WEG SA": "WEGE3",
            "VIVARA": "VIVA3", "VIVARA S.A.": "VIVA3", "VIVARA S A": "VIVA3",
            "VIVARA PARTICIPACOES": "VIVA3", "VIVARA PARTICIPACOES S.A.": "VIVA3", "VIVARA PARTICIPACOES S A": "VIVA3",
            "LOCALIZA": "RENT3", "LOJAS RENNER": "LREN3", "B3": "B3SA3",
            "RD SAUDE": "RADL3", "RDSAUDE": "RADL3", "RAIA DROGASIL": "RADL3", "RAIA DROGASIL S.A.": "RADL3", "RAIADROGASIL": "RADL3",
            "BB SEGURIDADE": "BBSE3", "BB SEGURIDADE PARTICIPACOES": "BBSE3",
            "CAVA GROUP": "CAVA", "CAVA GROUP INC": "CAVA", "CAVA GROUP, INC": "CAVA", "CAVA GROUP, INC.": "CAVA",
            "APPLE": "AAPL", "MICROSOFT": "MSFT", "GOOGLE": "GOOGL", "ALPHABET": "GOOGL",
            "AMAZON": "AMZN", "META": "META", "FACEBOOK": "META", "NVIDIA": "NVDA", "TESLA": "TSLA",
            "MICRON": "MU", "MICRON TECHNOLOGY": "MU", "MICRON TECHNOLOGY INC": "MU", "MICRON TECHNOLOGY INC.": "MU",
            "TRACK AND FIELD": "TFCO4", "TRACK & FIELD": "TFCO4", "TRACK&FIELD": "TFCO4", "TRACK FIELD": "TFCO4",
            "PANVEL": "PNVL3", "GRUPO PANVEL": "PNVL3", "DIMED": "PNVL3",
            "SK HYNIX": "SK HYNIX", "SK HYNIX INC": "SK HYNIX", "SK HYNIX INC.": "SK HYNIX",
            "000660": "SK HYNIX", "000660.KS": "SK HYNIX",
            # Tickers renamed or merged on B3 (2025-2026); old symbols and names keep working.
            "NTCO3": "NATU3", "NATURA": "NATU3", "NATURA &CO": "NATU3", "NATURA&CO": "NATU3",
            "EMBR3": "EMBJ3", "EMBRAER": "EMBJ3",
            "ELET3": "AXIA3", "ELET5": "AXIA5", "ELET6": "AXIA6", "ELETROBRAS": "AXIA3", "AXIA ENERGIA": "AXIA3",
            "CCRO3": "MOTV3", "CCR": "MOTV3", "MOTIVA": "MOTV3",
            "BRFS3": "MBRF3", "MRFG3": "MBRF3", "BRF": "MBRF3", "MARFRIG": "MBRF3", "MBRF": "MBRF3",
            "CPLE6": "CPLE3", "CPLE5": "CPLE3", "COPEL": "CPLE3",
            "AZUL4": "AZUL3", "AZUL54": "AZUL3", "AZUL53": "AZUL3",
            # JBSS3 left B3 in June 2025; JBS N.V. trades on the NYSE as JBS (B3 BDR: JBSS32).
            "JBS": "JBS", "JBSS3": "JBS", "JBSS32": "JBS", "JBS N.V.": "JBS", "JBS NV": "JBS", "JBS N": "JBS", "JBS S.A.": "JBS", "JBS SA": "JBS",
            "ROBINHOOD": "HOOD", "ROBINHOOD MARKETS": "HOOD", "ROBINHOOD MARKETS INC": "HOOD",
        }
        normalized = " ".join("".join(c for c in unicodedata.normalize("NFKD", ticker) if not unicodedata.combining(c)).split())
        if normalized in company_aliases:
            return company_aliases[normalized]
        if ticker in self.ir_urls:
            return ticker
        # Only a full 4-letter B3 issuer code expands (PETR -> PETR4); shorter inputs are US tickers (CMI is Cummins, not CMIG4).
        if ticker.isalpha() and len(ticker) == 4:
            matches = [symbol for symbol in self.ir_urls if symbol[:4] == ticker and re.search(r"\d", symbol)]
            if matches:
                return sorted(matches, key=lambda symbol: (0 if symbol.endswith("4") else 1, len(symbol)))[0]
        return ticker

    def _resolve_b3_name(self, company):
        """Map a verified B3 issuer only when the local ticker mapping is unique."""
        try:
            if AutoFetcher._small_caps is None or time.monotonic() >= AutoFetcher._small_caps_expires:
                query = base64.b64encode(json.dumps({"language": "pt-br", "pageNumber": 1, "pageSize": 200,
                                                      "index": "SMLL", "segment": "1"}, separators=(",", ":")).encode()).decode()
                response = requests.get("https://sistemaswebb3-listados.b3.com.br/indexProxy/indexCall/GetPortfolioDay/" + query, timeout=5)
                response.raise_for_status()
                payload = response.json()
                rows = payload.get("results", [])
                if rows and payload.get("page", {}).get("totalPages") == 1:
                    AutoFetcher._small_caps = rows
                    AutoFetcher._small_caps_expires = time.monotonic() + 86400
            target = SECFetcher._company_name(company)
            matches = {row.get("cod") for row in (AutoFetcher._small_caps or []) if isinstance(row, dict)
                       and SECFetcher._company_name(str(row.get("asset", ""))) == target
                       and re.fullmatch(r"(?:[A-Z]{4}|B3SA)\d{1,2}", str(row.get("cod", "")))}
            if len(matches) == 1:
                return next(iter(matches))
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            pass
        try:
            params = {"language": "pt-br", "pageNumber": 1, "pageSize": 20, "company": company}
            encoded = base64.b64encode(json.dumps(params, separators=(",", ":")).encode()).decode()
            response = requests.get("https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/GetInitialCompanies/" + encoded, timeout=5)
            response.raise_for_status()
            records = response.json().get("results", [])
            target = SECFetcher._company_name(company)
            roots = {row.get("issuingCompany") for row in records if isinstance(row, dict)
                     and row.get("status") == "A" and row.get("type") == "1"
                     and target in {SECFetcher._company_name(str(row.get("companyName", ""))),
                                    SECFetcher._company_name(str(row.get("tradingName", "")))}}
            matches = [symbol for symbol in self.ir_urls if any(
                isinstance(root, str) and re.fullmatch(r"[A-Z]{4}|B3SA", root) and symbol.startswith(root) for root in roots)]
            return matches[0] if len(matches) == 1 else None
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            return None

    @staticmethod
    def _valid_url(url):
        if not isinstance(url, str):
            return False
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username:
            return False
        host = parsed.hostname.lower()
        if host in ("localhost", "metadata.google.internal") or host.endswith((".local", ".localhost", ".internal")):
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return "." in host

    @staticmethod
    def _period_matches(text, year, quarter):
        text = " ".join(unquote(text).upper().split())
        year_pattern = f"(?:{year}|{str(year)[-2:]})"
        if AutoFetcher._transcript_period_matches(text, year, quarter):
            return True
        if re.search(
            rf"(?<![A-Z0-9])(?:{quarter}[TQ]|[TQ]{quarter})[\s_./-]*(?:FY|FISCAL(?:\s+YEAR)?)?[\s_./-]*{year_pattern}(?!\d)", text
        ):
            return True
        names = {1: ("PRIMEIRO", "FIRST", "MARCH", "MARÇO"),
                 2: ("SEGUNDO", "SECOND", "JUNE", "JUNHO"),
                 3: ("TERCEIRO", "THIRD", "SEPTEMBER", "SETEMBRO"),
                 4: ("QUARTO", "FOURTH", "DECEMBER", "DEZEMBRO")}
        pt, en, month_en, month_pt = names[quarter]
        if re.search(rf"(?:THREE|3)\s+(?:AND\s+(?:SIX|NINE|TWELVE)\s+)?MONTHS\s+ENDED\s+{month_en}\s+\d{{1,2}},?\s+{year}", text):
            return True  # Realty Income: "three and nine months ended September 30, 2026"
        release_months = ("APRIL|MAY|JUNE", "JULY|AUGUST|SEPTEMBER", "OCTOBER|NOVEMBER|DECEMBER", "JANUARY|FEBRUARY|MARCH")[quarter - 1]
        release_year = year + 1 if quarter == 4 else year
        if re.search(rf"{en}[\s-]+QUARTER", text[:1500]) and not re.search(r"(?:FIRST|SECOND|THIRD|FOURTH)[\s-]+QUARTER.{0,30}(?:19|20)\d\d", text[:1500]) \
                and re.search(rf"(?:{release_months})\s+\d{{1,2}},?\s+{release_year}", text[:1500]):
            return True  # IDEX: "reports record third quarter results", dated in the following month, with no year in the title
        return bool(re.search(
            rf"(?:{quarter}\s*(?:º|°)?\s*TRIMESTRE|{pt}\s+TRIMESTRE|{en}[\s-]+QUARTER|"
            rf"(?:QUARTER|TRIMESTRE)\s+(?:ENDED?|ENCERRADO)?\s*(?:EM|DE)?\s*(?:{month_en}|{month_pt}))"
            rf".{{0,45}}{year}", text
        ))

    def fetch_result_pdf(self, ticker, ano, trimestre):
        original_ticker = ticker.strip().upper()
        ticker = self.resolve_ticker(ticker)
        if not re.fullmatch(r"[\w .,&'()-]{1,100}", ticker, re.UNICODE):
            raise ValueError("Informe um nome de empresa ou ticker válido.")
        match = re.fullmatch(r"(?:([1-4])[TQ]?|[TQ]([1-4]))", str(trimestre).upper())
        if not match or not re.fullmatch(r"\d{4}", str(ano)) or not 1900 <= int(ano) <= 2100:
            raise ValueError("Ano ou trimestre inválido. Use ano com quatro dígitos e trimestre de 1T a 4T.")
        year, quarter = int(ano), int(match.group(1) or match.group(2))
        if ticker == original_ticker and ticker != "SK HYNIX" and ticker not in self.ir_urls and not re.fullmatch(r"(?:[A-Z]{4}|B3SA)\d{1,2}", ticker):
            ticker = SECFetcher().resolve_name(ticker) or self._resolve_b3_name(ticker) or ticker
        logger.info("release_lookup issuer=%s year=%s quarter=%s", ticker, year, quarter)
        cache_path = self.cache_dir / f"fiscal-v7-{ticker}-{year}-{quarter}.json"
        try:
            if time.time() - cache_path.stat().st_mtime > 3600:
                raise ValueError("Expired release cache")
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            cached["pdf_bytes"] = base64.b64decode(cached["pdf_bytes"], validate=True)
            document = FetchedDocument(**cached)
            if (document.pdf_bytes.startswith(b"%PDF-") or document.text.strip()) and self._release_company_matches(document, ticker):
                logger.info("release_lookup issuer=%s year=%s quarter=%s source=cache outcome=found", ticker, year, quarter)
                return document
        except (OSError, ValueError, TypeError, KeyError):
            pass
        if re.fullmatch(r"[A-Z]{1,5}(?:[-.][A-Z])?", ticker):
            document = SECFetcher().fetch(ticker.replace(".", "-"), year, quarter)
            if not document:
                candidate = self._fetch_b3(ticker, year, quarter)
                if candidate:
                    if any(isinstance(item, dict) and item.get("name") in ("CVM IPE", "CVM ITR") for item in candidate.sources) \
                            or self._release_company_matches(candidate, ticker):
                        document = candidate
        else:
            document = self._fetch_b3(ticker, year, quarter)
        if document:
            logger.info("release_lookup issuer=%s year=%s quarter=%s outcome=found source=%s", ticker, year, quarter, urlparse(document.url).hostname)
            try:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                data = asdict(document)
                data["pdf_bytes"] = base64.b64encode(document.pdf_bytes).decode("ascii")
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache_dir, delete=False) as temp:
                    json.dump(data, temp)
                os.replace(temp.name, cache_path)
            except OSError:
                pass
        return document

    def _fetch_equibles(self, ticker, year, quarter):
        candidates = self._candidates(self.equibles_client.release_candidates(ticker), year, quarter)
        candidates = [c for c in candidates if not self._transcript_period(c["title"] + " " + c["url"])
                      or self._period_matches(c["title"] + " " + c["url"], year, quarter)]
        for candidate in candidates[:2]:
            document = self._download_release(candidate["url"], year, quarter, depth=1, timeout=8)
            if not document:
                continue
            try:
                text = document.text or OpenAIClient.extract_text(document.pdf_bytes)
            except OpenAIError:
                continue
            if not self._transcript_company_matches(text[:4000], ticker):
                continue
            logger.info("release_lookup issuer=%s year=%s quarter=%s source=equibles outcome=found", ticker, year, quarter)
            return FetchedDocument(document.url, "Equibles / RI", pdf_bytes=document.pdf_bytes, text=document.text)
        return None

    def fetch_transcript(self, company, ano, trimestre, *, search=True):
        """search=False looks only at IR pages and the public archive, never a paid web search."""
        match = re.fullmatch(r"(?:([1-4])[TQ]?|[TQ]([1-4]))", str(trimestre).upper())
        if not match or not re.fullmatch(r"\d{4}", str(ano)) or not 1900 <= int(ano) <= 2100:
            raise ValueError("Ano ou trimestre inválido.")
        company = company.strip()
        if not re.fullmatch(r"[\w .,&'()-]{1,100}", company, re.UNICODE):
            raise ValueError("Informe um nome de empresa ou ticker válido.")
        year, quarter = int(ano), int(match.group(1) or match.group(2))
        issuer = self.resolve_ticker(company)
        if not re.fullmatch(r"[A-Z]{1,5}(?:[.-][A-Z])?|(?:[A-Z]{4}|B3SA)\d{1,2}", issuer):
            issuer = SECFetcher().resolve_name(issuer) or issuer
        query_name = self.transcript_issuers.get(issuer, (company,))[0]
        logger.info("transcript_lookup issuer=%s year=%s quarter=%s", issuer, year, quarter)
        cache_key = hashlib.sha256(issuer.encode("utf-8")).hexdigest()[:24]
        cache_path = self.cache_dir / f"transcript-v3-{cache_key}-{year}-{quarter}.json"
        try:
            document = FetchedDocument(**json.loads(cache_path.read_text(encoding="utf-8")))
            if (self._valid_url(document.url) and not re.search(r"/transcripts/?$", urlparse(document.url).path)
                    and self._valid_transcript(document.text, issuer, year, quarter)):
                return document
        except (OSError, ValueError, TypeError):
            pass
        self._transcript_download_failed = False
        document = self._fetch_transcript_ir(issuer, issuer, year, quarter)
        seen = set()
        for allow_openai in ((False, True) if search else ()):
            if document:
                break
            try:
                results = self.search_client.search_transcripts(query_name, year, quarter, allow_openai=allow_openai, ticker=issuer)
            except SearchError:
                if allow_openai:
                    raise
                continue
            for item in results[:8]:
                url = item.get("url", "")
                evidence = f"{item.get('title', '')} {url}"
                host = (urlparse(url).hostname or "").lower()
                if not self._valid_url(url) or url in seen or any(host == d or host.endswith("." + d) for d in BLOCKED_TRANSCRIPT_DOMAINS):
                    continue
                if self._transcript_period(evidence) and not self._transcript_period_matches(evidence, year, quarter):
                    continue
                if not re.search(r"transcript|transcri[cç][aã]o|teleconfer[eê]ncia|earnings.call", evidence + " " + str(item.get("content") or ""), re.I):
                    continue
                seen.add(url)
                document = self._download_transcript(url, year, quarter, issuer)
                if document:
                    break
        if document:
            logger.info("transcript_lookup issuer=%s year=%s quarter=%s outcome=found source=%s", issuer, year, quarter, urlparse(document.url).hostname)
            try:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                # Only verified text is cached; analysis never needs a second PDF copy.
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache_dir, delete=False) as temp:
                    json.dump({"url": document.url, "source": document.source, "text": document.text}, temp)
                os.replace(temp.name, cache_path)
            except OSError:
                pass
            return document
        logger.info("transcript_lookup issuer=%s year=%s quarter=%s outcome=%s", issuer, year, quarter, "source_unavailable" if self._transcript_download_failed else "not_found")
        if self._transcript_download_failed:
            raise SearchError("Não foi possível acessar as fontes de transcrição. Tente novamente ou envie o PDF.")
        return None

    @staticmethod
    def _transcript_period(text):
        text = unquote(text[:12000]).upper()
        periods = []
        for match in re.finditer(r"(?<![A-Z0-9])(?:([1-4])\s*[TQ]|[TQ]\s*([1-4]))[\s_./'-]*(?:FY|FISCAL(?:\s+YEAR)?)?[\s_./'’-]*((?:19|20)\d{2}|\d{2})(?!\d)", text):
            periods.append((match.start(), int(match[1] or match[2]), int(match[3])))
        for match in re.finditer(r"(?:FY|FISCAL(?:\s+YEAR)?)[\s_./'’-]*((?:19|20)\d{2}|\d{2})[\s_./-]*(?:([1-4])[TQ]|[TQ]([1-4]))", text):
            periods.append((match.start(), int(match[2] or match[3]), int(match[1])))
        names = {"FIRST": 1, "SECOND": 2, "THIRD": 3, "FOURTH": 4,
                 "PRIMEIRO": 1, "SEGUNDO": 2, "TERCEIRO": 3, "QUARTO": 4}
        year_pattern = r"(?:(?:FY|FISCAL(?:\s+YEAR)?)[\s_./'’-]*((?:19|20)\d{2}|\d{2})(?!\d)|((?:19|20)\d{2}))"
        for match in re.finditer(r"(FIRST|SECOND|THIRD|FOURTH|PRIMEIRO|SEGUNDO|TERCEIRO|QUARTO|[1-4](?:ST|ND|RD|TH|º|°)?)\s+(?:QUARTER|TRIMESTRE)", text):
            after = re.search(year_pattern, text[match.end():match.end()+50])
            before = list(re.finditer(year_pattern, text[max(0,match.start()-40):match.start()]))
            found = after or (before[-1] if before else None)
            if found:
                number = names.get(match[1]) or int(match[1][0])
                periods.append((match.start(), number, int(found[1] or found[2])))
        if not periods:
            return None
        _, found_quarter, found_year = min(periods)
        return found_quarter, found_year

    @staticmethod
    def _transcript_period_matches(text, year, quarter):
        period = AutoFetcher._transcript_period(text)
        return period in ((quarter, year), (quarter, year % 100))

    def _transcript_company_matches(self, text, company):
        issuer = self.resolve_ticker(company)
        aliases = (*self.transcript_issuers.get(issuer, (company,)), issuer)
        normalize = lambda value: "".join(c for c in unicodedata.normalize("NFKD", value).upper() if not unicodedata.combining(c))
        return any(re.search(r"(?<!\w)" + re.escape(normalize(name)) + r"(?!\w)", normalize(text)) for name in aliases)

    def _release_company_matches(self, document, company):
        try:
            text = document.text or OpenAIClient.extract_text(document.pdf_bytes)
            if self._transcript_company_matches(text[:12000], company):
                return True
            for row in self._small_caps or []:
                if row.get("cod") == company and self._transcript_company_matches(text[:12000], row.get("asset", "")):
                    return True
        except (OpenAIError, ValueError, TypeError, AttributeError):
            pass
        logger.warning("release_document_rejected issuer=%s reason=issuer_not_verified", company)
        return False

    def _valid_transcript(self, text, company, year, quarter):
        if not isinstance(text, str) or len(text.strip()) < 500 or not self._transcript_period_matches(text, year, quarter):
            return False
        if company:
            if not self._transcript_company_matches(text[:2500], company):
                return False
            title = text.strip().splitlines()[0]
            if (any(self._transcript_company_matches(title, issuer) for issuer in self.transcript_issuers)
                    and not self._transcript_company_matches(title, company)):
                return False
        dialogue = re.search(r"\boperator\s*[:\n]|\bQ\s*&\s*A\b|questions?.{0,10}answers?|prepared remarks", text, re.I)
        speakers = set(re.findall(r"\b(?:[A-Z][A-Za-z'-]+ ){1,3}[A-Z][A-Za-z'-]+\s*:", text))
        return bool(re.search(r"transcript|transcri[cç][aã]o|teleconfer[eê]ncia|earnings.call|conference.call", text, re.I)
                    and (dialogue or len(speakers) >= 2))

    def _fetch_transcript_ir(self, issuer, company, year, quarter):
        if issuer == "MSFT":
            url = f"https://www.microsoft.com/en-us/investor/events/fy-{year}/earnings-fy-{year}-q{quarter}"
            if document := self._download_transcript(url, year, quarter, company):
                return document
        url = self.ir_urls.get(issuer)
        if self._valid_url(url):
            try:
                response = requests.get(url, timeout=8)
                response.raise_for_status()
                if self._valid_url(response.url):
                    soup = BeautifulSoup(response.text, "html.parser")
                    links = [(a.get_text(" ", strip=True), urljoin(response.url, a["href"])) for a in soup.find_all("a", href=True)]
                    links = [(title, href) for title, href in links if re.search(r"transcript|transcri[cç][aã]o", title + " " + href, re.I)]
                    links.sort(key=lambda link: not self._period_matches(" ".join(link), year, quarter))
                    for _, href in links[:2]:
                        if document := self._download_transcript(href, year, quarter, company):
                            return document
            except requests.RequestException:
                pass
        # A public text archive avoids paid web search when IR only offers audio.
        if re.fullmatch(r"[A-Z]{1,5}(?:[.-][A-Z])?", issuer):
            return self._download_transcript(f"https://stockanalysis.com/stocks/{issuer.lower()}/transcripts/", year, quarter, company)
        if re.fullmatch(r"(?:[A-Z]{4}|B3SA)\d{1,2}", issuer):  # B3 issuers (VIVA3, WEGE3) have the same archive under /quote/bvmf/
            return self._download_transcript(f"https://stockanalysis.com/quote/bvmf/{issuer}/transcripts/", year, quarter, company)
        return None

    def _download_transcript(self, url, year, quarter, company=None, depth=0):
        if not self._valid_url(url):
            return None
        try:
            def same_archive_issuer(candidate):
                parsed = urlparse(candidate)
                match = re.match(r"/(?:stocks|quote/bvmf)/([^/]+)/transcripts(?:/|$)", parsed.path)
                return not (company and parsed.hostname in ("stockanalysis.com", "www.stockanalysis.com") and match
                            and match[1].upper() != self.resolve_ticker(company))
            if not same_archive_issuer(url):
                return None
            response = requests.get(url, timeout=12)
            response.raise_for_status()
            if not self._valid_url(response.url) or not same_archive_issuer(response.url):
                return None
            if response.content.startswith(b"%PDF-"):
                text = OpenAIClient.extract_text(response.content)
            else:
                if "html" not in response.headers.get("Content-Type", "").lower() and not response.text.lstrip().startswith("<"):
                    return None
                soup = BeautifulSoup(response.text, "html.parser")
                for tag in soup(["script", "style", "nav", "footer", "aside"]):
                    tag.decompose()
                region = soup.find("article") or soup.find("main") or soup
                text = region.get_text("\n", strip=True)
                archive = bool(re.search(r"/transcripts/?$", urlparse(response.url).path))
                if (archive or not self._valid_transcript(text, company, year, quarter)) and depth == 0:
                    links = [(a.get_text(" ", strip=True), urljoin(response.url, a["href"])) for a in soup.find_all("a", href=True)]
                    links = [(title, href) for title, href in links if re.search(r"transcript|transcri[cç][aã]o", title + " " + href, re.I) and self._valid_url(href) and urlparse(href).hostname == urlparse(response.url).hostname]
                    links = [(title, href) for title, href in links if not self._transcript_period(title + " " + href)
                             or self._transcript_period_matches(title + " " + href, year, quarter)]
                    # Some issuers (Micron) hold a second, Q&A-only "post-earnings" call; the main call comes first
                    # because it carries the prepared remarks, and the extra Q&A is appended to it.
                    links.sort(key=lambda link: (not self._transcript_period_matches(" ".join(link), year, quarter),
                                                 bool(POST_CALL.search(" ".join(link)))))
                    for _, href in links[:4]:
                        if href != response.url and (document := self._download_transcript(href, year, quarter, company, depth=1)):
                            if not POST_CALL.search(document.url):
                                extra = next((h for t, h in links if h not in (href, response.url) and POST_CALL.search(t + " " + h)
                                              and self._transcript_period_matches(t + " " + h, year, quarter)), None)
                                if extra and (post := self._download_transcript(extra, year, quarter, company, depth=1)):
                                    document = replace(document, text=(document.text + "\n\n--- Post-earnings analyst call ---\n\n" + post.text)[:180000])
                            return document
            if not re.search(r"/transcripts/?$", urlparse(response.url).path) and self._valid_transcript(text, company, year, quarter):
                return FetchedDocument(response.url, "Earnings Call Transcript", text=text[:180000])
        except requests.RequestException as exc:
            # An HTTP answer (403 paywall, 404, 500 page) means "no document here"; only network failures are retryable.
            if not isinstance(exc, requests.HTTPError):
                self._transcript_download_failed = True
        except OpenAIError:
            return None
        return None

    def _fetch_ir(self, ticker, year, quarter):
        if ticker == "SK HYNIX":
            url = f"https://news.skhynix.com/en/q{quarter}-{year}-business-results/"
            document = self._download_release(url, year, quarter, depth=1, timeout=10)
            if document and self._release_company_matches(document, ticker):
                return document
        catalog = self.mziq_catalogs.get(ticker)
        if catalog:
            company_id, category = catalog
            for candidate in self._mziq_catalog_candidates(company_id, [category], year, quarter):
                if (document := self._download_release(candidate["url"], year, quarter)) and self._release_company_matches(document, ticker):
                    return document
        ir_url = self.ir_urls.get(ticker)
        if ticker == 'BBSE3' and ir_url:
            ir_url = f'{ir_url.rstrip("/")}/{year}'
        if ir_url and self._valid_url(ir_url):
            try:
                response = requests.get(ir_url, timeout=15)
                response.raise_for_status()
                if not self._valid_url(response.url):
                    raise requests.RequestException("Redirecionamento inválido")
                soup = BeautifulSoup(response.text, "html.parser")
                candidates = self._table_release_candidates(soup, response.url, year, quarter) + [{"title": a.get_text(" ", strip=True), "url": urljoin(response.url, a["href"])}
                              for a in soup.find_all("a", href=True)]
                candidates = ([] if catalog else self._mziq_release_candidates(soup, year, quarter)) + candidates
                for candidate in self._candidates(candidates, year, quarter)[:12]:
                    document = self._download_release(candidate["url"], year, quarter)
                    if document and self._release_company_matches(document, ticker):
                        document.sources = [*document.sources, {'name':'RI catalogue', 'url':ir_url}]
                        return document
            except requests.RequestException:
                pass
        return None

    def _fetch_b3(self, ticker, year, quarter):
        if document := self._fetch_ir(ticker, year, quarter):
            return document
        if document := self._fetch_equibles(ticker, year, quarter):
            return document
        if document := self._fetch_cvm(ticker, year, quarter):
            return document
        if document := self._fetch_itr(ticker, year, quarter):
            return document
        if not self.allow_web:
            return None
        results = self.search_client.search_financial_reports(ticker, year, f"{quarter}T")
        candidates = self._candidates(results, year, quarter)
        for candidate in candidates[:12]:
            evidence = candidate["title"] + " " + candidate["url"]
            mentioned_quarters = re.findall(r"(?<![A-Z0-9])([1-4][TQ]|[TQ][1-4])[\s_./-]*(?:20\d{2}|\d{2})", evidence.upper())
            if mentioned_quarters and not self._period_matches(evidence, year, quarter):
                continue
            if re.search(r"20\d{2}", evidence) and not self._period_matches(evidence, year, quarter):
                continue
            document = self._download_release(candidate["url"], year, quarter)
            if document and self._release_company_matches(document, ticker):
                return document
        return None

    def _fetch_cvm(self, ticker, year, quarter):
        candidates = cvm_ipe.release_candidates(*self.cvm_issuer, year, quarter, self._period_matches, ticker, name=self.cvm_name)
        for candidate in candidates[:4]:
            # A filing whose CVM subject names the quarter overrides cover parsing (comparison tables can come first).
            document = self._download_release(candidate["url"], year, quarter, timeout=45, period_named=candidate.get("names_period", False))
            # The filing was selected by the issuer's CVM code/CNPJ, so its provenance identifies the company;
            # trade names (Bradesco, BTG) often differ from the ticker the text check looks for.
            if document and urlparse(document.url).hostname == "www.rad.cvm.gov.br":
                logger.info("release_lookup issuer=%s year=%s quarter=%s source=cvm outcome=found", ticker, year, quarter)
                document.source = "CVM"
                document.sources = [*(document.sources or []), {"name": "CVM IPE", "url": candidate["url"], "names_period": candidate.get("names_period", False)}]
                return document
            # Every 3T/4T release is past its CVM deadline when checked, so a rejection here is a bug to fix.
            logger.info("cvm_candidate_rejected issuer=%s year=%s quarter=%s title=%r url=%s", ticker, year, quarter,
                        candidate["title"][:120], candidate["url"])
        logger.info("release_lookup issuer=%s year=%s quarter=%s source=cvm outcome=not_found candidates=%s", ticker, year, quarter, len(candidates))
        return None

    def _fetch_itr(self, ticker, year, quarter):
        # Holdings such as Bradespar file no earnings release; their ITR statements are the official quarterly report.
        try:
            result = cvm_itr.quarterly_statements(self.cvm_issuer[1], cvm_ipe.period_end(ticker, year, quarter), f"{quarter}T{year % 100:02d}", self.cvm_issuer[0])
        except (requests.RequestException, ValueError, OSError, zipfile.BadZipFile, csv.Error) as exc:
            logger.info("release_lookup issuer=%s year=%s quarter=%s source=cvm_itr outcome=unavailable reason=%s", ticker, year, quarter, type(exc).__name__)
            return None
        logger.info("release_lookup issuer=%s year=%s quarter=%s source=cvm_itr outcome=%s", ticker, year, quarter, "found" if result else "not_found")
        if not result:
            return None
        link, text = result
        return FetchedDocument(link, "CVM ITR", text=text, sources=[{"name": "CVM ITR", "url": link, "names_period": True}])

    def _table_release_candidates(self, soup, base_url, year, quarter):
        # Icon-only PDF links inherit the document type and fiscal period from their table row/column.
        candidates = []
        for table in soup.find_all('table'):
            rows = table.find_all('tr')
            if not rows:
                continue
            headers = rows[0].find_all(['th', 'td'], recursive=False)
            for index, header in enumerate(headers):
                period = header.get_text(' ', strip=True)
                if not self._period_matches(period, year, quarter):
                    continue
                for row in rows[1:]:
                    cells = row.find_all(['td', 'th'], recursive=False)
                    if len(cells) != len(headers):
                        continue
                    title = cells[0].get_text(' ', strip=True)
                    for link in cells[index].find_all('a', href=True):
                        candidates.append({'title': f'{title} {period}', 'url': urljoin(base_url, link['href'])})
        return candidates

    def _mziq_release_candidates(self, soup, year, quarter):
        scripts = "\n".join(script.get_text() for script in soup.find_all("script"))
        company = re.search(r"\b(?:fmId|company_id)\s*=\s*['\"]([a-fA-F0-9-]{36})['\"]", scripts)
        categories = re.findall(r"internal_name\s*:\s*['\"]([a-zA-Z0-9_ -]+)['\"]", scripts)
        categories = list(dict.fromkeys(name for name in categories if re.search(r"release|earnings|analise_gerencial|sumario[-_]resultado", name, re.I)))
        if not company or not categories:
            return []
        return self._mziq_catalog_candidates(company[1], categories, year, quarter)

    def _mziq_catalog_candidates(self, company_id, categories, year, quarter):
        try:
            response = requests.post(f"https://api.mziq.com/mzfilemanager/company/{company_id}/filter/categories/year/meta",
                                     json={"year": year, "categories": categories[:6], "language": "pt_BR", "published": True}, timeout=12)
            response.raise_for_status()
            payload = response.json()
            rows = payload.get("data", {}).get("document_metas", []) if isinstance(payload, dict) else []
            if payload.get("success") is not True or not isinstance(rows, list):
                return []
            candidates = []
            for row in rows[:100]:
                if not isinstance(row, dict) or row.get("company_id") != company_id or row.get("internal_name") not in categories:
                    continue
                if str(row.get("file_year")) != str(year) or str(row.get("file_quarter")) != str(quarter) or row.get("is_published") is not True:
                    continue
                url = row.get("file_url") or row.get("permalink")
                if not self._valid_url(url) or urlparse(url).hostname not in ("api.mziq.com", "filemanager-cdn.mziq.com"):
                    continue
                if company_id.lower() not in urlparse(url).path.lower().split("/"):
                    continue
                candidates.append({"title": str(row.get("file_title") or "Release de resultados"), "url": url,
                                   "content": f"Release de resultados {quarter}T{year}"})
            logger.info("release_catalog provider=mziq year=%s quarter=%s candidates=%d", year, quarter, len(candidates))
            return candidates
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            logger.warning("release_catalog_unavailable provider=mziq year=%s quarter=%s", year, quarter)
            return []

    def _candidates(self, results, year, quarter):
        candidates = []
        for result in results:
            url = result.get("url")
            title = result.get("title", "")
            evidence = f"{title} {result.get('content', '')} {url or ''}"
            if re.search(r"annual report|annual accounts|form 10-k", evidence, re.I) and not re.search(
                r"quarterly|earnings release|quarterly results|resultados trimestrais|central de resultados", evidence, re.I
            ):
                continue
            if self._valid_url(url) and re.search(
                r"release|resultados?|results?|earnings|financial results|central de resultados|demonstra[cç][oõ]es|an[aá]lise gerencial|apresenta[cç][aã]o|relat[oó]rio.*trimestral|\.pdf",
                evidence, re.I,
            ):
                candidates.append({"title": title, "url": url, "content": result.get("content", "")})
        def rank(candidate):
            text = candidate["title"] + " " + candidate.get("content", "")
            standalone_statements = bool(re.search(
                r"financial statements|demonstra[cç][oõ]es cont[aá]beis|itr|10-q|10-k", text, re.I
            )) and not bool(re.search(r"an[aá]lise gerencial|management discussion and analysis|\bmd&a\b", text, re.I))
            return (
                not self._period_matches(text + " " + candidate["url"], year, quarter),
                standalone_statements,
                not bool(re.search(r"earnings release|press release|results presentation|apresenta[cç][aã]o.*resultado|an[aá]lise (?:gerencial|d[oe] desempenho)|coment[aá]rios? sobre os resultados", text, re.I)),
                not bool(re.search(r"\.pdf(?:$|[?#])", candidate["url"], re.I)),
            )
        return sorted(candidates, key=rank)

    @staticmethod
    def _release_period_text(text, url, year, quarter):
        # BB's current official PDF retains one obsolete template footer on its otherwise empty cover.
        parsed = urlparse(url)
        expected = f'{quarter}T{str(year)[-2:]}'
        headers = list(re.finditer(r'BB Seguridade Participa[çc][õo]es S\.A\.\s*\|\s*An[áa]lise do Desempenho\s+([1-4]T\d{2})\s+\d+', text, re.I))
        if (parsed.hostname == 'www.bbseguridaderi.com.br'
                and re.search(rf'/docs/bb-seguridade-{year}-{int(quarter)*3:02d}-(?:30|31)-', parsed.path)
                and len(headers) >= 4 and headers[0][1].upper() != expected
                and all(match[1].upper() == expected for match in headers[1:])):
            text = text[:headers[0].start()] + text[headers[0].end():]
        # SEC exhibit labels glue onto titles ("EXHIBIT 99.1Q3 2026"), hiding the quarter from the period pattern.
        period_text = re.sub(r'\bEX(?:HIBIT)?[\s-]*\d{1,3}\.\d{1,2}', ' ', text[:4000].upper())
        period_text = re.sub(r'(?<![A-Z0-9])([1-4])\s+([TQ])', r'\1\2', period_text)
        return re.sub(r'(?<![A-Z0-9])([1-4][TQ])\s*((?:\d\s+){1,3}\d)(?!\d)',
                      lambda match: match[1] + re.sub(r'\s+', '', match[2]), period_text)

    def _download_release(self, url, year, quarter, depth=0, *, timeout=30, period_named=False):
        if not self._valid_url(url):
            return None
        try:
            response = (SECFetcher()._get(url) if urlparse(url).hostname == "www.sec.gov"
                        else requests.get(url, timeout=timeout))
            response.raise_for_status()
            if not self._valid_url(response.url):
                return None
            if response.content.startswith(b"%PDF-"):
                text = OpenAIClient.extract_text(response.content)
                pdf_bytes = response.content
            else:
                content_type = response.headers.get("Content-Type", "")
                if "html" not in content_type.lower() and not response.text.lstrip().startswith(("<", "<!DOCTYPE")):
                    return None
                soup = BeautifulSoup(response.text, "html.parser")
                catalog = self._mziq_release_candidates(soup, year, quarter) if depth == 0 else []
                for tag in soup(["script", "style", "nav", "footer"]):
                    tag.decompose()
                if (urlparse(response.url).hostname == "www.sec.gov"
                        and re.search(r"FORM\s+8-K", soup.get_text(" ", strip=True), re.I)):
                    document = SECFetcher().fetch_earnings_exhibit(response.url, soup)
                    if not document:
                        return None
                    if document.pdf_bytes:
                        return document if self._period_matches(OpenAIClient.extract_text(document.pdf_bytes)[:10000], year, quarter) else None
                    return document if self._period_matches(document.text[:10000], year, quarter) else None
                if depth == 0:
                    linked = catalog + self._table_release_candidates(soup, response.url, year, quarter) + [
                        {"title": a.get_text(" ", strip=True), "url": urljoin(response.url, a["href"])}
                        for a in soup.find_all("a", href=True)]
                    for candidate in self._candidates(linked, year, quarter)[:8]:
                        if (urlparse(candidate["url"]).netloc == urlparse(response.url).netloc
                                or urlparse(candidate["url"]).hostname in ("api.mziq.com", "filemanager-cdn.mziq.com")):
                            document = self._download_release(candidate["url"], year, quarter, depth=1, timeout=timeout)
                            if document:
                                return document
                text = soup.get_text("\n", strip=True)
                pdf_bytes = b""
            # PDF cover typography can extract "1 T 2 6" before comparative figures in footnotes.
            period_text = self._release_period_text(text, response.url, year, quarter)
            if not self._period_matches(period_text, year, quarter):
                logger.info("release_document_rejected year=%s quarter=%s reason=period_not_found", year, quarter)
                return None
            # A release header identifies its own period; opening highlight cards may cite last year's quarter first.
            headers = re.findall(r"(?<![A-Z0-9])((?:[1-4][TQ]|[TQ][1-4])[\s_./-]*(?:20\d{2}|\d{2}))[ \t]*[|·][ \t]*(?:RELEASE|RESULTADOS)", period_text)
            primary_period = self._transcript_period(headers[0] if headers else period_text)
            if primary_period and primary_period not in ((quarter, year), (quarter, year % 100)) and not period_named:
                logger.info("release_document_rejected year=%s quarter=%s reason=cover_period_mismatch found=%s", year, quarter, primary_period)
                return None
            return FetchedDocument(response.url, "RI", pdf_bytes=pdf_bytes, text="" if pdf_bytes else text[:180000])
        except (requests.RequestException, OpenAIError):
            return None
