# FlexCast Escala — guia para o Claude

App web (FastAPI + HTML/JS sem build) para a agenda dos estúdios e a escala dos operadores da FlexCast.
Interface e mensagens em português do Brasil. Identidade visual FlexCast (tokens em `web/css/app.css`,
logo em `web/img/` — não recolorir/redesenhar).

- `app/main.py` — API `/api/...` e front-end; ciclo de sincronização com o Conexa em segundo plano.
- `app/conexa.py` — cliente da API v2 do Conexa (`/room/bookings`, `/customer/{id}`) e gravação no banco.
- `app/escala.py` — disponibilidade (semana padrão + exceções) e distribuição automática.
- `app/db.py` — modelos SQLAlchemy (SQLite local, Postgres na nuvem via `DATABASE_URL`).
- `app/ajustes.py` — configurações editáveis na tela; o token do Conexa nunca volta ao navegador.
- `web/js/app.js` — telas: Agenda (chefe), Minha escala, Disponibilidade, Equipe, Configurações.
- Testes: `.venv\Scripts\python.exe -m pytest -q tests` (simulador do Conexa em `tests/mock_conexa.py`).

Regras: endpoints que dependem de papel usam `so_chefe`; horários são guardados como hora local do
estúdio (America/Sao_Paulo) sem fuso; datas para o Conexa vão no formato `Y-m-d\TH:i:sP`.
Git: trabalhar na branch `testes`; só levar para a `main` com os testes passando.
