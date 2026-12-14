# FlexCast Escala — guia para o Claude

App web (FastAPI + HTML/JS sem build) para a agenda dos estúdios e a escala dos operadores da FlexCast.
Interface, mensagens, commits e docs em português do Brasil. Identidade visual **FlexCast** (Verde Flex #21A179,
Preto #111111, Montserrat/Poppins/Inter embutidas; tokens em `web/css/app.css`, logo em `web/img/` — não recolorir).

## Padrões BR.Offices (obrigatórios)
- Dados de terceiros (Conexa) **só pelo gwapi**: `app/gwapi.py` (HMAC: chave hex usada como string, PATH com query,
  nonce novo a cada tentativa, só os 4 headers X-GWAPI-*, timeout 35 s, retry só 429/5xx, logar request-id e nunca payload).
- Fonte alternativa `CONEXA_FONTE=api` (`app/conexa_api.py`, token no env) em uso até o grant do gwapi (ADR-006).
  As duas fontes devolvem linhas no mesmo formato; mudanças na leitura precisam passar nas duas.
- Login (`app/auth.py`, `AUTH_MODO`): `local` (padrão, ADR-007) = login e senha por pessoa, hash PBKDF2, limite de
  tentativas, chefe cadastra/redefine; `keycloak` = code + PKCE S256. Sessão no servidor, deny-by-default.
  Nunca guardar nem registrar senha em texto; trocar/redefinir senha encerra as outras sessões.
- Segredos só em env (hex). Em `ENVIRONMENT=HML|PROD` o app aborta se faltar algum (`app/config.py`).
- Deploy: `docker-compose.yml` + `deploy/Caddyfile` + `deploy.sh --env-file .env.hml|.env.prod` no appstack.
  O agente não faz deploy em produção: prepara e reporta os comandos.
- Mudanças de banco sempre aditivas (o app usa `create_all`; não renomear/remover colunas).

## Estrutura
- `app/main.py` — rotas `/auth/*` (OIDC), `/api/...`, `/health`, front-end; ciclo de leitura do Conexa.
- `app/conexa.py` — operações do gwapi → tabela de agendamentos (cancelamentos, mudanças, truncamento por maxRows).
- `app/escala.py` — disponibilidade, turnos de revezamento (`turnos`, `podar_turnos`) e distribuição automática por turno. `app/db.py` — modelos. `app/ajustes.py` — configs não secretas.
- `web/js/app.js` — telas Agenda, Minha escala, Disponibilidade, Equipe, Configurações.
- `tests/` — `mock_keycloak.py`, `mock_gwapi.py` (confere HMAC), `test_app.py`, `demo_local.py`.

## Verificação e Git
- `.venv\Scripts\python.exe -m pytest -q tests` precisa passar inteiro. Testes novos têm que provar que conseguem falhar.
- Remoto `origin` (por enquanto): https://github.com/eduardohirle22/flexcast-escala. Remoto `gitlab`
  (`git@gitlab.broffices.com.br:broffices1/flexcast-escala.git`) fica para quando o acesso SSH ao GitLab funcionar.
- Fluxo: trabalhar na `testes` (commit + push); só com os testes passando, `git switch main` +
  `git merge --ff-only testes` + push. Nunca commitar direto na `main`. Conventional Commits em português.
- Registrar decisões em `HISTORY.md` e pendências em `DECISOES_PENDENTES.md`.

## Fluxo de trabalho (plugin superpowers)
O plugin **superpowers** está ativo na conta do Eduardo e vale neste projeto. Usar as habilidades dele nesta ordem,
sempre com as regras acima tendo prioridade (branch `testes`, português, nada de segredo no repositório):
- **Ideia ou funcionalidade nova** → `superpowers:brainstorming` (entender o pedido, propor opções, fechar o desenho
  antes de codar) → `superpowers:writing-plans` (plano em passos curtos; salvar em `docs/planos/AAAA-MM-DD-<tema>.md`).
- **Implementar** → `superpowers:test-driven-development`: teste falhando primeiro em `tests/`, depois o código.
  Planos com tarefas independentes → `superpowers:subagent-driven-development`; senão `superpowers:executing-plans`.
- **Bug ou teste falhando** → `superpowers:systematic-debugging` antes de propor correção.
- **Antes de dizer que terminou** → `superpowers:verification-before-completion` (rodar `pytest -q tests`,
  `node --check web/js/app.js`, `bash -n deploy.sh` e mostrar a saída).
- **Revisão** → `superpowers:requesting-code-review` em mudanças grandes (login, Conexa, deploy) antes de ir para a `main`.
- **Fechar o trabalho** → `superpowers:finishing-a-development-branch`, mas o destino é sempre o fluxo deste
  arquivo: commit + push na `testes`, depois `merge --ff-only` para a `main` só com zero falhas. Sem PR por enquanto.
- Não usar `superpowers:using-git-worktrees` com o demo rodando: `data-demo/` e o `.venv` ficam na pasta principal.
