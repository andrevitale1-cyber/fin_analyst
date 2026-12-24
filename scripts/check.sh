#!/bin/bash
# Checagem rápida, igual no CI e no hook do Claude. Roda num clone novo, sem .env e sem serviços reais.
# O build fica de fora: a Vercel já faz um em cada PR, e ele depende do Google Fonts.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

failed=()
run() { local name=$1; shift; echo "== $name"; "$@" || failed+=("$name"); }

# Só reinstala quando o arquivo de dependências muda
backend_deps() {
  local stamp; stamp=$(sha256sum backend/requirements.txt)
  [ "$(cat .venv/.check-stamp 2>/dev/null)" = "$stamp" ] && return 0
  python3 -m venv .venv && .venv/bin/pip install -q -r backend/requirements.txt pytest && echo "$stamp" > .venv/.check-stamp
}
frontend_deps() {
  local stamp; stamp=$(sha256sum frontend/package-lock.json)
  [ "$(cat frontend/node_modules/.check-stamp 2>/dev/null)" = "$stamp" ] && return 0
  (cd frontend && npm ci --no-audit --no-fund --loglevel=error) && echo "$stamp" > frontend/node_modules/.check-stamp
}
# Valor vazio impede que um .env local ligue a IA, o banco ou os robôs durante os testes
backend_tests() {
  env OPENAI_API_KEY= OPENAI_CALL_AGENT_ID= TAVILY_API_KEY= DATABASE_URL= \
    RELEASE_PREFETCH_ENABLED=0 REPORT_JOB_WORKER=0 DETAILED_ANALYSIS_WORKER=0 PYTHONPATH=backend \
    .venv/bin/python -m pytest backend/tests -q -p no:cacheprovider
}
frontend_tests() { (cd frontend && node --import ./scripts/resolve-ts.mjs --test lib/*.test.mjs); }
frontend_types() { (cd frontend && npx --no-install next typegen && npx --no-install tsc --noEmit); }

run "dependências do backend" backend_deps
run "dependências do frontend" frontend_deps
run "testes do backend" backend_tests
run "testes do frontend" frontend_tests
run "tipos do frontend" frontend_types

if [ ${#failed[@]} -gt 0 ]; then
  echo; echo "Falhou:"; printf '  - %s\n' "${failed[@]}"; exit 1
fi
echo "Tudo passou"
