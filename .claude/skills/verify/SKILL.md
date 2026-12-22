---
name: verify
description: Abre o FinAnalyser de verdade e confere uma mudança como um usuário faria. Use depois de mudar tela, rota ou API, antes de abrir o PR.
---

1. Rode `bash scripts/check.sh`. Ele também instala o que falta.
2. Mudou tela: em `frontend/`, crie `.env.local` a partir de `.env.example` se não houver um, rode `npm run dev` e abra `http://localhost:3000/pt` e a página que mudou, no celular (390 px) e no computador, em `/pt` e `/en`.
3. Mudou API: em `backend/`, rode `../.venv/bin/uvicorn main:app --port 8000` com `REPORT_JOB_WORKER=0 DETAILED_ANALYSIS_WORKER=0 RELEASE_PREFETCH_ENABLED=0` e chame a rota com `curl`. Sem `DATABASE_URL`, as rotas que leem o banco falham: diga isso em vez de apontar para o banco de produção.
4. Mudou número de balanço: confira um ticker da B3 e um dos EUA contra o documento da CVM ou da SEC, e cite o link.
5. Não gere análise nem transcrição reais para testar, porque cada uma gasta créditos.
6. Relate cada passo, passou ou falhou, com a saída ou uma captura de tela. Diga o que não deu para conferir.
