# FinAnalyser

- **`recomeço` é a produção.** Um merge nela publica o site (Vercel) e a API (Render, pasta `backend/`) na hora, e a API ajusta as tabelas do banco ao iniciar. Por isso toda mudança entra por pull request. A `main` parou em janeiro de 2026: não parta dela.
- **Antes de abrir o PR, rode `bash scripts/check.sh`.** Funciona num clone novo, sem `.env`, e é o mesmo comando do CI.
- **No backend, rode só `pytest backend/tests`.** Os `backend/test_*.py` e o `test_search.py` da raiz são scripts manuais: `test_live_tweet.py` publica no X de verdade e `test_trigger.py` liga o robô de respostas. Um `pytest` sem caminho executa parte deles.
- **As dependências da API ficam em `backend/requirements.txt`,** que é o arquivo que o Render instala. O `requirements.txt` da raiz é antigo.
- **Análise, busca web e transcrição gastam créditos da OpenAI e da Tavily.** Teste com respostas simuladas, como em `backend/tests`.
- **Um build da Vercel que falha em `next/font/google` não é culpa da sua mudança:** o Google às vezes devolve um endereço de fonte que o Turbopack não lê. O branch `fix/self-host-fonts` resolve; apague esta linha quando ele entrar.
- **O repositório é público.** Chave nunca vai no código, nem em script de teste: o histórico do Git guarda para sempre.

# Development workflow

These are the user's standing preferences for this project:

- Use the installed **Ponytail** skill for every development task. Read its `SKILL.md` and follow the smallest complete solution approach.
- Use **Headroom** during development to manage context efficiently. Prefer its MCP file-reading and compression tools for substantial reads and large outputs, with focused searches first. The local installation is at `../.tools/headroom/headroom-ai/` in the project workspace.
- Whenever the user asks to clone, copy, or take inspiration from a website, use **clone-website**. Read `../design-reference-cloner/.agents/skills/clone-website/SKILL.md`; the command entry point is `../design-reference-cloner/.claude/commands/clone-website.md`.
- If a required skill or tool is unavailable, look for its current location, explain the limitation, and continue the work that can be completed. Do not claim to have used an unavailable tool.

Keep synced files under the parent workspace's `sources/` directory read-only.
