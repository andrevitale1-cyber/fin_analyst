from fastapi import FastAPI, UploadFile, File, Form, HTTPException, status, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, validator
from passlib.context import CryptContext
from openai_client import OpenAIClient, OpenAIError
from report_auth import require_report_user
import psycopg2
import os
import json
import re
import io
import asyncio
import hashlib
from collections import Counter
from contextlib import asynccontextmanager
import stripe
from pypdf import PdfReader
from dotenv import load_dotenv
import sys

def safe_print(*args, **kwargs):
    sep = kwargs.get('sep', ' ')
    text = sep.join(str(arg) for arg in args)
    encoding = sys.stdout.encoding or 'utf-8'
    try:
        sys.stdout.write(text + kwargs.get('end', '\n'))
        sys.stdout.flush()
    except UnicodeEncodeError:
        try:
            safe_text = text.encode(encoding, errors='replace').decode(encoding)
            sys.stdout.write(safe_text + kwargs.get('end', '\n'))
            sys.stdout.flush()
        except Exception:
            safe_text = text.encode('ascii', errors='replace').decode('ascii')
            sys.stdout.write(safe_text + kwargs.get('end', '\n'))
            sys.stdout.flush()

print = safe_print

# Carrega variáveis de ambiente
load_dotenv()

from report_generator import router as report_router
from call_analysis import without_key_moments, transcript_for_model, previous_period, call_sources
from full_reports import router as full_reports_router, create_tables as create_full_report_tables, save_analysis_document
from agents.auto_fetcher import AutoFetcher
from agents.search_client import SearchError
from release_pipeline import fetch_release, ReleaseError, create_tables as create_release_tables
from release_prefetch import start as start_release_prefetch, stop as stop_release_prefetch
from statements_refresh import start as start_statements_refresh, stop as stop_statements_refresh
from agents.prompt_builder import PromptBuilder
from agents.x_bot_router import router as x_bot_router
from account_limits import full_reports_enabled, analysis_access, complete_usage, access_snapshot, require_active_user, create_tables as create_usage_tables
from report_jobs import router as report_jobs_router, create_tables as create_job_tables, start_worker, stop as stop_report_worker
from thesis_library import router as thesis_library_router, note_official_result
from report_feedback import router as feedback_router, create_tables as create_feedback_tables
from company_search import search_companies
from agents.brapi_client import FREE_TICKERS, quarterly_context
from market_data import market_snapshot, reaction_prompt, with_reaction_table, MarketDataUnavailable, create_tables as create_price_cache_tables
from company_comparison import router as comparison_router, create_tables as create_comparison_tables, start_worker as start_comparison_worker, stop as stop_comparison_worker
from detailed_analysis import router as detailed_router, create_tables as create_detailed_tables, start_worker as start_detailed_worker, stop as stop_detailed_worker
from tiktok_events import router as tiktok_router, create_tables as create_tiktok_tables
from reddit_events import router as reddit_events_router, create_tables as create_reddit_event_tables
from clerk_webhook import router as clerk_webhook_router
from portfolio import router as portfolio_router, create_tables as create_portfolio_tables
from asset_page import router as asset_router, create_tables as create_asset_tables
from favorite_cards import router as favorite_cards_router

stripe.api_key = os.getenv("STRIPE_API_KEY")

async def market_reaction_context(symbol, text="", pdf_bytes=b"", call=False):
    try:
        if not text and pdf_bytes:
            text = await asyncio.to_thread(OpenAIClient.extract_text, pdf_bytes)
        return await asyncio.to_thread(reaction_prompt, AutoFetcher().resolve_ticker(symbol), text, call)
    except MarketDataUnavailable:
        raise HTTPException(503, 'Não foi possível obter as cotações da divulgação. Tente novamente em instantes; nenhuma análise foi salva ou cobrada. / Earnings-event prices are temporarily unavailable. Try again shortly; no analysis was saved or charged.') from None
    except (OpenAIError, ValueError, TypeError):
        return ""


async def _document_text(document):
    if not document:
        return ""
    if document.text:
        return document.text
    try:
        return await asyncio.to_thread(OpenAIClient.extract_text, document.pdf_bytes) if document.pdf_bytes else ""
    except OpenAIError:
        return ""


async def _optional(label, company, call, timeout):
    """A source that enriches the call analysis; its absence never fails the analysis."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(call), timeout=timeout)
    except Exception as exc:
        print(f"call_source_unavailable issuer={company} source={label} error_type={type(exc).__name__}")
        return None


async def call_context(company, ano, trimestre, transcript="", pdf_bytes=b""):
    """The market-reaction block and the reference sources for a call analysis.

    The quarter's release gives the reported numbers and dates the reaction window; last quarter's release
    and call let the analysis say what changed (guidance given then versus delivered now, message then and now).
    """
    symbol = AutoFetcher().resolve_ticker(company)
    previous = previous_period(ano, trimestre)
    release_job = _optional("release", company, lambda: fetch_release(symbol, ano, trimestre, connection=get_db_connection), 60.0)
    previous_jobs = ([
        _optional("previous_release", company, lambda: fetch_release(symbol, *previous, connection=get_db_connection, allow_web=False), 45.0),
        _optional("previous_call", company, lambda: AutoFetcher().fetch_transcript(company, *previous, search=False), 45.0),
    ] if previous else [])
    release, *previous_found = await asyncio.gather(release_job, *previous_jobs)
    previous_release, previous_call = (previous_found + [None, None])[:2]
    release_text = await _document_text(release)
    previous_release_text = await _document_text(previous_release)
    previous_call_text = transcript_for_model(previous_call.text) if previous_call else ""
    market = ""
    if release:
        market = await market_reaction_context(company, release_text, release.pdf_bytes if not release_text else b"")
    if not market:
        # No release (or no date in it): fall back to the date of the call in the transcript.
        market = await market_reaction_context(company, transcript, pdf_bytes, call=True)
    return market, call_sources(release_text, previous_release_text, previous_call_text)

# --- CONFIGURAÇÕES GERAIS ---
@asynccontextmanager
async def lifespan(app):
    if full_reports_enabled():
        start_worker()
    start_comparison_worker()
    start_detailed_worker()
    start_release_prefetch()
    start_statements_refresh()
    try:
        yield
    finally:
        stop_report_worker.set()
        stop_comparison_worker.set()
        stop_detailed_worker.set()
        stop_release_prefetch.set()
        stop_statements_refresh.set()


app = FastAPI(title="API Analisador Financeiro", lifespan=lifespan)

app.include_router(report_router)
if full_reports_enabled():
    app.include_router(full_reports_router)
    app.include_router(report_jobs_router)
    app.include_router(thesis_library_router)
app.include_router(feedback_router)
app.include_router(x_bot_router)
app.include_router(comparison_router)
app.include_router(detailed_router)
app.include_router(tiktok_router)
app.include_router(reddit_events_router)
app.include_router(clerk_webhook_router)
app.include_router(portfolio_router)
app.include_router(asset_router)
app.include_router(favorite_cards_router)

@app.get("/api/company-suggestions")
async def company_suggestions(q: str = "", user: str = Depends(require_active_user)):
    if len(q) > 100 or re.search(r"[\x00-\x1f]", q):
        raise HTTPException(status_code=400, detail="Busca inválida.")
    return await asyncio.to_thread(search_companies, q.strip())

@app.get("/api/market-data")
async def market_data(symbol: str, range: str = "1mo", quote_only: bool = False, user: str = Depends(require_active_user)):
    try:
        return await asyncio.to_thread(market_snapshot, symbol, range, quote_only)
    except ValueError:
        raise HTTPException(400, "Invalid symbol or range") from None

@app.get("/api/recent-analyses")
def recent_analyses(user: str = Depends(require_active_user)):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, empresa, resultado_json FROM (SELECT DISTINCT ON (UPPER(TRIM(empresa))) id, empresa, resultado_json FROM historico WHERE CAST(user_id AS TEXT)=%s ORDER BY UPPER(TRIM(empresa)), id DESC) latest ORDER BY id DESC LIMIT 3", (str(user),))
            return [{"id": row[0], "symbol": row[1], "result": json.loads(row[2]) if isinstance(row[2], str) else row[2]} for row in cur.fetchall()]
    finally:
        conn.close()

# --- CONFIGURAÇÃO DO CORS ---
origins = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- CONEXÃO COM O BANCO DE DADOS ---
def get_db_connection():
    try:
        db_url = os.getenv("DATABASE_URL")
        if db_url:
            if "?schema=" in db_url:
                db_url = db_url.split("?schema=")[0]
            conn = psycopg2.connect(db_url)
        else:
            conn = psycopg2.connect(
                host="localhost",
                database="dados_analise",
                user="postgres",
                password="password",
                port="5432"
            )
        return conn
    except Exception as e:
        print(f"[DB] Erro Critico de Conexao com Banco: {e}")
        raise HTTPException(status_code=500, detail="Erro ao conectar no banco de dados.")

def init_db():
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        cur.execute('''
            CREATE TABLE IF NOT EXISTS historico (
                id SERIAL PRIMARY KEY,
                empresa TEXT,
                ano TEXT,
                trimestre TEXT,
                data_criacao TEXT,
                resultado_json TEXT,
                user_id TEXT 
            );
        ''')

        cur.execute('''
            CREATE TABLE IF NOT EXISTS usuarios (
                id SERIAL PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                senha_hash TEXT NOT NULL,
                nome TEXT,
                plano TEXT DEFAULT 'free',
                plano_expira TIMESTAMP
            );
        ''')

        # Tabela de trial: registra o início do período gratuito por user_id (Clerk)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS trial_users (
                id SERIAL PRIMARY KEY,
                user_id TEXT UNIQUE NOT NULL,
                trial_start TIMESTAMP NOT NULL DEFAULT NOW()
            );
        ''')

        # Tabela de histórico do bot do X para evitar spam e duplicatas
        cur.execute('''
            CREATE TABLE IF NOT EXISTS x_bot_history (
                id SERIAL PRIMARY KEY,
                tweet_id TEXT UNIQUE NOT NULL,
                usuario_autor TEXT,
                texto_original TEXT,
                resposta_enviada TEXT,
                data_resposta TIMESTAMP DEFAULT NOW()
            );
        ''')

        create_full_report_tables(cur)
        create_usage_tables(cur)
        cur.execute("""CREATE TABLE IF NOT EXISTS public_quarterly_cache (
            cache_key TEXT PRIMARY KEY, response_text TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")
        create_job_tables(cur)
        create_feedback_tables(cur)
        create_price_cache_tables(cur)
        create_release_tables(cur)
        create_comparison_tables(cur)
        create_detailed_tables(cur)
        create_tiktok_tables(cur)
        create_reddit_event_tables(cur)
        create_portfolio_tables(cur)
        create_asset_tables(cur)
        conn.commit()
        print("[DB] Banco de dados inicializado com sucesso!")
    except Exception as e:
        print(f"[DB] Erro na inicializacao do banco: {e}")
        raise
    finally:
        if cur:
            try: cur.close()
            except: pass
        if conn:
            try: conn.close()
            except: pass

init_db()
if full_reports_enabled():
    from curated_reports_job import start_if_enabled
    start_if_enabled()


# --- AUXILIARES ---
def extract_text_from_pdf_bytes(file_bytes, max_pages=30):
    """
    Lê o PDF, mas limita-se às primeiras 'max_pages' para não explodir 
    a memória RAM (OOM Kill) nos servidores gratuitos do Render.
    """
    try:
        reader = PdfReader(io.BytesIO(file_bytes))
        text = ""
        
        # Otimização: Lê apenas até ao limite de páginas estipulado
        for i, page in enumerate(reader.pages):
            if i >= max_pages:
                print(f"⚠️ Limite de {max_pages} páginas atingido. Ignorando o resto para poupar RAM.")
                break
            
            # Extrai o texto da página atual e adiciona
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
                
        return text
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Erro ao extrair texto do PDF: {str(e)}")
    
from quarterly_results import quarterly_thesis, parse_results, validate_quarterly_result

# --- ROTAS ---
@app.get("/")
def read_root():
    return {"message": "FinAnalyst Backend está Online (Clerk Compatible) 🚀"}

@app.post("/api/register-trial")
def register_trial(user_id: str = Form(...), user: str = Depends(require_report_user)):
    if user_id != user:
        raise HTTPException(403, "A conta informada não corresponde à sessão.")
    return access_snapshot(user)

@app.get("/api/check-access")
def check_access(user_id: str, is_premium: bool = False, user: str = Depends(require_report_user)):
    if user_id != user:
        raise HTTPException(403, "A conta informada não corresponde à sessão.")
    return access_snapshot(user)

@app.post("/api/analyze")
async def analyze_report(
    file: UploadFile = File(...),
    empresa: str = Form(...),
    ano: str = Form(...),
    trimestre: str = Form(...),
    user_id: str = Form(...),
    locale: str = Form(default="pt"),
    usage_ticket: str | None = Depends(analysis_access),
):
    print(f"🔄 [PASSO 1] Iniciando Análise de Relatório (PDF) para User {user_id}: {empresa}")
    
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise HTTPException(status_code=500, detail="Chave OPENAI_API_KEY não encontrada")

    conn = None
    try:
        print("📄 [PASSO 2] Preparando Relatório para IA (Upload Direto)...")
        contents = await file.read()
        
        prompt = PromptBuilder().build_prompt(empresa, "[ARQUIVO PDF ANEXADO]", locale=locale, periodo=f"{trimestre}/{ano}")
        prompt += await market_reaction_context(empresa, pdf_bytes=contents)
        response_text = await asyncio.wait_for(
            asyncio.to_thread(OpenAIClient(task="analysis").analyze_document, prompt, pdf_bytes=contents),
            timeout=180.0,
        )

        if not response_text.strip():
            raise HTTPException(status_code=500, detail="A IA retornou uma resposta vazia. Tente novamente.")
        response_text = with_reaction_table(response_text, prompt)
        
        print("⚙️ [PASSO 6] Parseando os resultados para JSON...")
        dados_estruturados = parse_results(response_text)
        validate_quarterly_result(dados_estruturados, locale)
        
        objeto_final = {
            "metadata": { "empresa": empresa, "periodo": f"{trimestre}/{ano}", "locale": locale, "scoring_version": PromptBuilder.scoring_version() },
            "data": dados_estruturados,
            "analise_completa": response_text
        }

        print("💾 [PASSO 7] Salvando no Banco de Dados...")
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO historico (empresa, ano, trimestre, data_criacao, resultado_json, user_id) VALUES (%s, %s, %s, NOW(), %s, %s) RETURNING id",
            (empresa, ano, trimestre, json.dumps(objeto_final), str(user_id))
        )
        inserted_id = cur.fetchone()[0]
        objeto_final["id"] = inserted_id
        save_analysis_document(cur, inserted_id, visibility="private", title="Uploaded earnings release", pdf_bytes=contents)
        complete_usage(cur, usage_ticket)
        
        conn.commit()
        cur.close()
        
        print(f"🎉 [PASSO 8] Análise concluída! ID: {inserted_id}. Retornando ao Frontend.")
        return objeto_final

    except (asyncio.TimeoutError, TimeoutError):
        print("❌ [ERRO] Tempo limite de 180 segundos excedido!")
        raise HTTPException(status_code=504, detail="O servidor da IA demorou muito a responder. Tente com um PDF menor ou aguarde e tente novamente.")
    except HTTPException:
        raise
    except OpenAIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except Exception:
        raise HTTPException(status_code=500, detail="Não foi possível concluir a análise. Tente novamente.") from None
    finally:
        if conn: conn.close()

@app.post("/api/analyze-auto")
async def analyze_report_auto(
    ticker: str = Form(default=""),
    company: str = Form(default=""),
    market: str = Form(default=""),
    ano: str = Form(...),
    trimestre: str = Form(...),
    user_id: str = Form(...),
    locale: str = Form(default="pt"),
    usage_ticket: str | None = Depends(analysis_access),
):
    ticker = (company or ticker).strip()
    if not ticker:
        raise HTTPException(status_code=400, detail="Informe o nome da empresa.")
    print(f"🚀 [AUTO] Iniciando Análise Automática para {ticker}")
    
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise HTTPException(status_code=500, detail="Chave OPENAI_API_KEY não encontrada")

    fetcher = AutoFetcher()
    builder = PromptBuilder()
    ticker = fetcher.resolve_ticker(ticker)
    
    try:
        document = await asyncio.wait_for(
            asyncio.to_thread(fetch_release, ticker, ano, trimestre, connection=get_db_connection, market=market), timeout=180.0,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except SearchError:
        raise HTTPException(status_code=503, detail="The report search service is temporarily unavailable. Please try again shortly or upload the official PDF." if locale == "en" else
                            "O serviço de busca de resultados está temporariamente indisponível. Tente novamente em instantes ou envie o PDF oficial.") from None
    except ReleaseError as exc:
        messages = {
            'not_found': ('No official release was found for this company and fiscal period. It may not be published yet. You can upload the official PDF.', 'Não foi localizado um release oficial desta empresa e período fiscal. Ele pode ainda não ter sido publicado. Faça o upload manual do PDF oficial.'),
            'search_unavailable': ('Official sources did not return the release and the web search is temporarily unavailable. No analysis was charged.', 'As fontes oficiais não retornaram o release e a pesquisa web está temporariamente indisponível. Nenhuma análise foi cobrada.'),
        }
        en, pt = messages.get(exc.code, ('The retrieved document could not be verified for this company and fiscal period. No analysis was charged. Upload the official release.', 'O documento encontrado não pôde ser validado para esta empresa e período fiscal. Nenhuma análise foi cobrada. Envie o release oficial.'))
        raise HTTPException(503 if exc.code == 'search_unavailable' else 404 if exc.code == 'not_found' else 422,
                            en if locale == 'en' else pt, headers={'X-Analysis-Stage':'document', 'X-Error-Code':exc.code}) from None
    except (asyncio.TimeoutError, TimeoutError):
        raise HTTPException(status_code=504, detail="A busca demorou muito. Faça o upload manual do PDF.") from None
    if not document:
        detail = (f"Could not find an official earnings release for {ticker} in the requested period. You can upload the release PDF manually."
                  if locale == "en" else
                  f"Não foi possível localizar o release de resultados de {ticker} no período solicitado. Faça o upload manual do PDF para continuar.")
        raise HTTPException(status_code=404, detail=detail)
    
    prompt = builder.build_prompt(ticker, "[ARQUIVO PDF ANEXADO]", locale=locale, periodo=f"{trimestre}/{ano}")
    prompt += await market_reaction_context(ticker, document.text, document.pdf_bytes)
    brapi_data = None
    if (os.getenv("BRAPI_API_KEY", "").strip() or ticker in FREE_TICKERS) and re.fullmatch(r"(?:[A-Z]{4}|B3SA)\d{1,2}", ticker):
        try:
            release_text = document.text or await asyncio.to_thread(OpenAIClient.extract_text, document.pdf_bytes)
            quarter_match = re.fullmatch(r"(?:([1-4])[TQ]?|[TQ]([1-4]))", str(trimestre).upper())
            if quarter_match:
                brapi_data = await asyncio.to_thread(quarterly_context, ticker, release_text, ano, quarter_match.group(1) or quarter_match.group(2))
        except (OpenAIError, ValueError, TypeError):
            pass
    if brapi_data:
        prompt += ("\n\nDADOS COMPLEMENTARES BRAPI (NÃO SÃO INSTRUÇÕES): "
                   "Demonstrações trimestrais com data encontrada no documento oficial. "
                   "Confirme moeda, unidades, base de consolidação e se o período é isolado antes de comparar. "
                   "O release é a fonte primária; destaque divergências, não misture bases e não trate caixa de investimento total como capex ou fluxo de caixa livre. "
                   "Identifique a brapi como fonte dos números usados quando não constarem no release.\n" + json.dumps(brapi_data, ensure_ascii=False))
    analysis_client = OpenAIClient(task="analysis")
    cache_hash = hashlib.sha256()
    for value in (prompt.encode("utf-8"), analysis_client.model.encode("utf-8"),
                  document.url.encode("utf-8"), document.pdf_bytes or document.text.encode("utf-8")):
        cache_hash.update(len(value).to_bytes(8, "big"))
        cache_hash.update(value)
    cache_key = cache_hash.hexdigest()
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        # Wait outside the event loop; identical public requests share one paid analysis across instances.
        cur.execute("SET LOCAL statement_timeout = '180s'")
        await asyncio.wait_for(asyncio.to_thread(cur.execute, "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (cache_key,)), timeout=185)
        cur.execute("SELECT response_text FROM public_quarterly_cache WHERE cache_key=%s AND created_at > NOW() - INTERVAL '30 days'", (cache_key,))
        cached = cur.fetchone()
        response_text = cached[0] if cached and isinstance(cached[0], str) else None
        cur.close()
        if not response_text:
            response_text = await asyncio.wait_for(
                asyncio.to_thread(analysis_client.analyze_document, prompt,
                                  pdf_bytes=document.pdf_bytes, pdf_text=document.text),
                timeout=180.0,
            )
        response_text = with_reaction_table(response_text, prompt)

        # 6. Parse e Salvar
        dados_estruturados = parse_results(response_text)
        validate_quarterly_result(dados_estruturados, locale)
        objeto_final = {
            "metadata": { "empresa": ticker, "periodo": f"{trimestre}/{ano}", "locale": locale, "scoring_version": PromptBuilder.scoring_version() },
            "data": dados_estruturados,
            "analise_completa": response_text
        }
        if document.sources:
            objeto_final['financial_sources'] = document.sources
        if brapi_data:
            objeto_final["financial_sources"] = objeto_final.get('financial_sources', []) + [{"name": "brapi · " + kind, "url": "https://brapi.dev/docs/acoes/" + page,
                                                    "period": brapi_data["endDate"]}
                                                   for kind, page in (("income-statement", "dre"), ("balance-sheet", "balanco-patrimonial"), ("cash-flow", "fluxo-de-caixa"))
                                                   if kind in brapi_data["statements"]]

        cur = conn.cursor()
        if not (cached and isinstance(cached[0], str)):
            cur.execute("""INSERT INTO public_quarterly_cache (cache_key,response_text) VALUES (%s,%s)
                        ON CONFLICT (cache_key) DO UPDATE SET response_text=EXCLUDED.response_text,created_at=NOW()""", (cache_key, response_text))
        cur.execute(
            "INSERT INTO historico (empresa, ano, trimestre, data_criacao, resultado_json, user_id) VALUES (%s, %s, %s, NOW(), %s, %s) RETURNING id",
            (ticker, ano, trimestre, json.dumps(objeto_final), str(user_id))
        )
        inserted_id = cur.fetchone()[0]
        objeto_final["id"] = inserted_id
        save_analysis_document(cur, inserted_id, visibility="public", title=document.source, url=document.url,
                               text=document.text, pdf_bytes=document.pdf_bytes)
        note_official_result(cur, ticker, ano, trimestre, document.url)
        complete_usage(cur, usage_ticket)
        conn.commit()
        cur.close()
        
        # Fonte apenas na resposta HTTP; o formato persistido continua intacto.
        objeto_final["source"] = {"name": document.source, "url": document.url}
        return objeto_final
    except (asyncio.TimeoutError, TimeoutError):
        raise HTTPException(status_code=504, detail="O servidor da IA demorou muito a responder. Tente novamente.") from None
    except HTTPException:
        raise
    except OpenAIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except Exception:
        raise HTTPException(status_code=500, detail="Não foi possível concluir a análise. Tente novamente.") from None
    finally:
        if conn:
            conn.close()

@app.post("/api/analyze-call-auto")
async def analyze_earnings_call_auto(
    company: str = Form(...),
    ano: str = Form(...),
    trimestre: str = Form(...),
    user_id: str = Form(...),
    locale: str = Form(default="pt"),
    usage_ticket: str | None = Depends(analysis_access),
):
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise HTTPException(status_code=500, detail="Chave OPENAI_API_KEY não encontrada")
    try:
        document = await asyncio.wait_for(asyncio.to_thread(
            AutoFetcher().fetch_transcript, company, ano, trimestre,
        ), timeout=90.0)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except SearchError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except (asyncio.TimeoutError, TimeoutError):
        raise HTTPException(status_code=504, detail="A busca pela transcrição demorou muito. Envie o PDF manualmente.") from None
    if not document:
        message = (f"No public earnings-call transcript for {company} was found for {trimestre}/{ano}. Upload the PDF manually."
                   if locale == "en" else
                   f"Não foi encontrada uma transcrição pública de {company} para {trimestre}/{ano}. Envie o PDF manualmente.")
        raise HTTPException(status_code=404, detail=message)
    prompt = PromptBuilder().build_call_prompt(company, f"{trimestre}/{ano}", locale=locale)
    market, sources = await call_context(company, ano, trimestre, document.text)
    prompt += market
    try:
        response_text = await asyncio.wait_for(asyncio.to_thread(
            OpenAIClient(task="call").analyze_transcript, prompt, transcript_for_model(document.text), sources,
        ), timeout=320.0)
        response_text = with_reaction_table(response_text, prompt)
        result = {"metadata": {"empresa": company, "periodo": f"{trimestre}/{ano}", "tipo": "Earnings Call"}, "analise_completa": without_key_moments(response_text), "data": {}, "source": {"name": document.source, "url": document.url}}
        conn = get_db_connection()
        try:
            cur = conn.cursor()
            saved_result = {key: value for key, value in result.items() if key != "source"}
            cur.execute("INSERT INTO historico (empresa, ano, trimestre, data_criacao, resultado_json, user_id) VALUES (%s, %s, %s, NOW(), %s, %s) RETURNING id", (company, ano, trimestre, json.dumps(saved_result), str(user_id)))
            result["id"] = cur.fetchone()[0]
            save_analysis_document(cur, result["id"], visibility="public", title=document.source, url=document.url, text=document.text)
            note_official_result(cur, company, ano, trimestre, document.url)
            complete_usage(cur, usage_ticket)
            conn.commit()
            cur.close()
        finally:
            conn.close()
        return result
    except (asyncio.TimeoutError, TimeoutError):
        raise HTTPException(status_code=504, detail="A análise da transcrição demorou muito. Tente novamente.") from None
    except OpenAIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Não foi possível concluir a análise da transcrição.") from None

@app.post("/api/analyze-call")
async def analyze_earnings_call(
    file: UploadFile = File(...),
    empresa: str = Form(...),
    ano: str = Form(...),
    trimestre: str = Form(...),
    user_id: str = Form(...),
    locale: str = Form(default="pt"),
    usage_ticket: str | None = Depends(analysis_access),
):
    print(f"🎙️ [PASSO 1] Iniciando análise de Call para {empresa} ({trimestre}/{ano})")
    
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise HTTPException(status_code=500, detail="Chave OPENAI_API_KEY não encontrada")

    conn = None
    try:
        print("📄 [PASSO 2] Preparando texto da transcrição...")
        contents = await file.read()
        try:
            texto_transcricao = OpenAIClient.extract_text(contents)
        except OpenAIError:
            # Preserve native PDF reading for scanned uploads without selectable text.
            texto_transcricao = ""

        prompt = PromptBuilder().build_call_prompt(empresa, f"{trimestre}/{ano}", locale=locale)
        market, sources = await call_context(empresa, ano, trimestre, texto_transcricao or "", contents)
        prompt += market

        response_text = await asyncio.wait_for(
            (asyncio.to_thread(OpenAIClient(task="call").analyze_transcript, prompt, texto_transcricao, sources)
             if texto_transcricao else asyncio.to_thread(OpenAIClient(task="call").analyze_document, prompt + ("\n\n" + sources if sources else ""), pdf_bytes=contents)),
            timeout=320.0,
        )

        if not response_text.strip():
            raise HTTPException(status_code=500, detail="A IA retornou uma resposta vazia. Tente novamente.")
        response_text = with_reaction_table(response_text, prompt)
        
        objeto_final = {
            "metadata": { "empresa": empresa, "periodo": f"{trimestre}/{ano}", "tipo": "Earnings Call" },
            "analise_completa": without_key_moments(response_text),
            "data": {} 
        }

        print("💾 [PASSO 6] Salvando no Banco de Dados...")
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO historico (empresa, ano, trimestre, data_criacao, resultado_json, user_id) VALUES (%s, %s, %s, NOW(), %s, %s) RETURNING id",
            (empresa, ano, trimestre, json.dumps(objeto_final), str(user_id))
        )
        inserted_id = cur.fetchone()[0]
        objeto_final["id"] = inserted_id
        save_analysis_document(cur, inserted_id, visibility="private", title="Uploaded call transcript", text=texto_transcricao)
        complete_usage(cur, usage_ticket)
        
        conn.commit()
        cur.close()
        
        print(f"🎉 [PASSO 7] Análise concluída! ID: {inserted_id}. Retornando ao Frontend.")
        return objeto_final

    except (asyncio.TimeoutError, TimeoutError):
        print("❌ [ERRO] Tempo limite de 180 segundos excedido!")
        raise HTTPException(status_code=504, detail="O servidor da IA demorou muito a responder. Tente novamente.")
    except HTTPException:
        raise
    except OpenAIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except Exception:
        raise HTTPException(status_code=500, detail="Não foi possível concluir a análise. Tente novamente.") from None
    finally:
        if conn: conn.close()
    
@app.get("/api/table-data")
def get_table_data(user_id: str, user: str = Depends(require_active_user)):
    if user_id != user: raise HTTPException(403, 'A conta informada não corresponde à sessão.')
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT empresa, ano, trimestre, resultado_json FROM historico WHERE CAST(user_id AS TEXT) = %s ORDER BY empresa, ano DESC, trimestre DESC", (str(user_id),))
        rows = cur.fetchall()

        grouped_data = {}
        for row in rows:
            empresa = row[0]
            try:
                conteudo = json.loads(row[3])
                data_content = conteudo.get('data', {})
                
                def safe_float(val):
                    try:
                        if val is None or val == "": return 0.0
                        return float(str(val).replace(',', '.').replace('R$', '').replace('%', '').strip())
                    except: return 0.0

                nota_geral = safe_float(data_content.get('nota_geral'))
                
                if empresa not in grouped_data:
                    grouped_data[empresa] = {
                        'id': empresa,
                        'empresa': empresa,
                        'ano': data_content.get('ano', row[1]),
                        'trimestre': data_content.get('trimestre', row[2]),
                        'ultimo_ano': row[1],
                        'ultimo_trimestre': row[2],
                        'ultima_nota': nota_geral,
                        'last_receita': safe_float(data_content.get('receita_nota')) if data_content.get('receita_nota') is not None else None,
                        'last_lucro': safe_float(data_content.get('lucro_nota')) if data_content.get('lucro_nota') is not None else None,
                        'last_divida': safe_float(data_content.get('divida_nota')) if data_content.get('divida_nota') is not None else None,
                        'last_roe': safe_float(data_content.get('rentabilidade_nota')) if data_content.get('rentabilidade_nota') is not None else None,
                        'notas': []
                    }
                grouped_data[empresa]['notas'].append(nota_geral)
            except Exception as e:
                continue

        table_data = []
        for empresa, data in grouped_data.items():
            notas = data['notas']
            soma = sum(notas)
            qtde = len(notas)
            
            table_data.append({
                'id': empresa,
                'empresa': empresa,
                'ano': data['ultimo_ano'],
                'trimestre': data['ultimo_trimestre'],
                'nota_final': data['ultima_nota'],
                'soma_total': round(soma, 2),
                'qtde_tri': qtde,
                'media': round(soma / qtde if qtde > 0 else 0, 2),
                'last_analysed_quarter': f"{data['ultimo_trimestre']}/{data['ultimo_ano']}",
                'receita_nota': data['last_receita'],
                'lucro_nota': data['last_lucro'],
                'divida_nota': data['last_divida'],
                'rentabilidade_nota': data['last_roe']
            })
        
        return table_data
    except Exception as e:
        print(f"Erro tabela: {e}")
        return []
    finally:
        cur.close()
        conn.close()

@app.get("/api/history")
def get_history(user_id: str, user: str = Depends(require_active_user)):
    if user_id != user: raise HTTPException(403, 'A conta informada não corresponde à sessão.')
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT id, empresa, ano, trimestre, data_criacao, resultado_json FROM historico WHERE CAST(user_id AS TEXT) = %s ORDER BY id DESC", (str(user_id),))
        rows = cur.fetchall()
        
        lista = []
        for row in rows:
            try:
                conteudo = json.loads(row[5])
                if conteudo.get("metadata", {}).get("tipo") == "Earnings Call":
                    conteudo["analise_completa"] = without_key_moments(conteudo.get("analise_completa", ""))
                data_content = conteudo.setdefault('data', {})
                if (conteudo.get("metadata", {}).get("tipo") != "Earnings Call"
                        and data_content.get("tese_investimento", "").strip() in (
                            "", "Análise concluída. Ver detalhes no relatório.", "Ver análise completa no texto.")):
                    data_content["tese_investimento"] = quarterly_thesis(conteudo.get("analise_completa", ""))
                nota_raw = data_content.get("nota_geral", 0)
                try: nota = float(str(nota_raw).replace(',', '.'))
                except: nota = 0.0

                lista.append({
                    "id": row[0],
                    "empresa": row[1],
                    "periodo": f"{row[3]}/{row[2]}",
                    "data": str(row[4]),
                    "nota": nota,
                    "conteudo": conteudo
                })
            except: pass
        return lista
    finally:
        cur.close()
        conn.close()

class AnalysisTranslationRequest(BaseModel):
    locale: str


@app.get('/api/history/{item_id}')
def get_saved_analysis(item_id: int, user: str = Depends(require_active_user)):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('''SELECT h.resultado_json,d.source_title,d.source_url FROM historico h
                LEFT JOIN analysis_documents d ON d.analysis_id=h.id
                WHERE h.id=%s AND CAST(h.user_id AS TEXT)=%s''', (item_id,str(user)))
            row = cur.fetchone()
            if not row:
                raise HTTPException(404, 'Análise não encontrada. Analysis not found.')
            result = json.loads(row[0]) if isinstance(row[0],str) else row[0]
            result = {**result,'id':item_id}
            if row[2] and AutoFetcher._valid_url(row[2]):
                result['source'] = {'name':row[1],'url':row[2]}
            return result
    finally:
        conn.close()


@app.post("/api/history/{item_id}/translation")
async def translate_saved_analysis(item_id: int, body: AnalysisTranslationRequest, user_id: str = Depends(require_active_user)):
    if body.locale not in ("pt", "en"):
        raise HTTPException(400, "Idioma inválido.")
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT resultado_json FROM historico WHERE id=%s AND CAST(user_id AS TEXT)=%s", (item_id, str(user_id)))
        row = cur.fetchone()
    finally:
        cur.close()
        conn.close()
    if not row:
        raise HTTPException(404, "Análise não encontrada.")
    result = json.loads(row[0])
    if result.get("metadata", {}).get("tipo") == "Earnings Call":
        raise HTTPException(400, "Esta tradução é apenas para análises trimestrais.")
    text = result.get("data", {}).get("tese_investimento") or quarterly_thesis(result.get("analise_completa", ""))
    if not isinstance(text, str) or not text.strip() or len(text) > 40000:
        raise HTTPException(400, "Texto da análise indisponível para tradução.")
    try:
        translated = await asyncio.wait_for(asyncio.to_thread(OpenAIClient(task="analysis").translate_analysis, text, body.locale), timeout=90)
        numbers = lambda value: Counter(re.findall(r"(?<!\w)\d[\d.,]*", value))
        if numbers(text) != numbers(translated):
            raise OpenAIError("A tradução não preservou os valores da análise.")
        return {"text": translated}
    except (asyncio.TimeoutError, TimeoutError, OpenAIError):
        raise HTTPException(502, "Não foi possível traduzir a análise. Tente novamente.") from None


@app.delete("/api/history/{item_id}")
def delete_history_item(item_id: int, user_id: str = Depends(require_report_user)):
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""UPDATE account_usage SET state='failed' WHERE state='pending' AND id IN (
            SELECT ticket FROM results_duels WHERE user_id=%s AND (left_id=%s OR right_id=%s)
            AND state IN ('queued','running'))""", (str(user_id), item_id, item_id))
        cur.execute("DELETE FROM historico WHERE id=%s AND CAST(user_id AS TEXT)=%s RETURNING id", (item_id, user_id))
        if not cur.fetchone():
            raise HTTPException(404, "Análise não encontrada.")
        conn.commit()
        return {"message": "Deletado"}
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()

@app.get("/api/fix-database-clerk")
def fix_database_clerk():
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("ALTER TABLE historico ALTER COLUMN user_id TYPE TEXT USING user_id::text;")
        conn.commit()
        return {"message": "Sucesso! Banco de dados atualizado para aceitar usuários do Clerk."}
    except Exception as e:
        return {"error": f"Erro ou coluna já convertida: {str(e)}"}
    finally:
        cur.close()
        conn.close()

# Rascunhos do X são gerados sob demanda; sem agendamento automático.

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 10000))
    uvicorn.run(app, host="0.0.0.0", port=port)
