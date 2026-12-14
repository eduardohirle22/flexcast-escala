# HISTORY — decisões (ADRs)

## ADR-001 · Python/FastAPI em vez de NestJS/Next.js (10/12/2026)
O runbook cita NestJS + Next.js como stack da casa. O app já existia em FastAPI + JS sem build, é pequeno,
tem um processo só e não usa Prisma. Mantido em Python; os padrões que importam (gwapi, Keycloak, Docker/Caddy,
segredos hex, deploy.sh, healthcheck) foram seguidos. Reescrever só se a manutenção passar para o time NestJS.

## ADR-002 · Conexa só pelo gwapi (10/12/2026)
Troca do acesso direto à API v2 do Conexa (token no app) por duas operações do gwapi (`conexa.reservas_estudio`,
`conexa.cliente_nome`), assinadas por HMAC. A operação de reservas pode trazer `customerName` e dispensar a segunda.
Com `rowCount ≥ maxRows` o app não marca reservas como removidas (truncamento silencioso do gwapi).

## ADR-003 · Keycloak como BFF (client confidencial) (10/12/2026)
O navegador nunca vê tokens: o servidor faz code + PKCE S256, valida id_token/access token pelo JWKS (iss, aud/azp,
exp, nonce) e cria uma sessão no banco (só o hash do id). Usuários são criados no primeiro login; papéis vêm das roles
`escala:chefe`/`escala:operador` atribuídas a grupos. Sem senhas locais.

## ADR-004 · Hospedagem interna no appstack (10/12/2026)
Seguindo o runbook, app interno sem superfície externa: DNS split-horizon no pfSense, TLS no HAProxy, Caddy próprio
(HML :8090, PROD :8091), banco próprio `escala`/`escala_hml` no PG18 central. Operadores acessam pela VPN/LAN.

## ADR-005 · Visual FlexCast (10/12/2026)
Por decisão do Eduardo, o app usa a identidade visual da FlexCast (não o guia de design BR.Offices), com fontes
embutidas — sem dependência do Google Fonts.

## ADR-006 · Leitura direta da API do Conexa enquanto o gwapi não sai (10/12/2026)
Por decisão do Eduardo, o app passa a ler o Conexa direto pela API v2, com token (`CONEXA_FONTE=api`), para entrar
em uso sem esperar o grant do gwapi. **Desvio consciente do runbook §7.1** ("nenhum sistema acessa direto"): avisar o
Alexandre. Mitigações: token só no `.env` do servidor (nunca em tela, log ou banco); só leitura de reservas das 4
salas-estúdio e nome do cliente; e-mails/telefones das observações mascarados; respeito ao limite de 60 req/min.
A troca para o gwapi é só de configuração (`CONEXA_FONTE=gwapi` + `GWAPI_*`), sem mudança de código.

## ADR-007 · Login e senha próprios do app (14/12/2026)
Por decisão do Eduardo, cada pessoa (operadores e chefes) entra com login e senha do próprio app
(`AUTH_MODO=local`); o chefe cadastra a equipe, define as senhas iniciais e pode redefini-las. **Desvio do
guia "padrão BR Conecta"** (o app passa a guardar credenciais): avisar o Alexandre. Mitigações: só o hash
PBKDF2-SHA256 (390 mil iterações, sal por senha), mínimo de 8 caracteres, 8 erros em 10 min bloqueiam o login e o
IP, mesma mensagem para login inexistente e senha errada, redefinir/trocar a senha encerra as outras sessões,
sessões no servidor com cookie httpOnly, primeiro chefe criado por `ADMIN_LOGIN`/`ADMIN_SENHA` no `.env`.
O Keycloak continua no código: voltar é só `AUTH_MODO=keycloak` + `OIDC_*`.

## ADR-008 · Descrição completa da reserva para quem está na gravação (14/12/2026)
Por decisão do Eduardo ("os e-mails são necessários para o envio; o mais importante é o que está na descrição"),
o app guarda a descrição da reserva do Conexa **inteira**, com e-mails e telefones, e mostra aberta no card. Revisa a
máscara de contatos do ADR-006. Quem vê: os chefes (agenda, só chefes) e o operador escalado e confirmado naquela
gravação (Minha escala); outros operadores não. Nada da descrição vai para logs nem para o histórico. O texto é sempre
escapado na tela; e-mails e telefones viram links. Fora: faturamento e senhas de acesso da reserva.

## ADR-009 · Revezamento em turnos e reservas sem operador (14/12/2026)
Reserva mais longa que `turno_max_horas` (4 h) vira turnos de tamanho parecido, sobrepostos `turno_passagem_min`
(15 min) para a passagem; cada turno tem seu operador e ninguém pega dois turnos seguidos (eles se sobrepõem).
Preparação só antes do 1º turno; pós-gravação só depois do último. 0 desliga. Reservas cuja descrição diz "somente o
espaço" (só aluguel) ou "ausência da equipe" (bloqueio) não recebem operador; o chefe pode forçar.

## ADR-010 · "Chefe" vira "Admin"; fila de prioridade com teto; avisos de mudança (14/12/2026)
Pedido do Eduardo. Nas telas, mensagens e documentos o papel se chama **Admin**; internamente o valor continua
`chefe` (banco, API, roles `escala:chefe` do Keycloak), para não quebrar a ligação com o Keycloak.
Distribuição: entre os aptos, quem fica dentro do teto de horas do dia (`teto_horas_dia`, padrão 8 h) vem primeiro, na
ordem da fila definida pelo admin em Equipe; ninguém é escalado automaticamente além do teto (sem ninguém livre, fica "falta operador" para o admin decidir). Admins que também operam vêm sempre depois de todos os operadores.
Mudança de horário, estúdio, descrição ou cancelamento de uma reserva escalada gera aviso no card do operador e
volta a pedir o "Estou ciente". Ver docs/superpowers/specs/2026-12-14-prioridade-avisos-admin-design.md.
