# FlexCast Agenda

> Nome visível do app. Internamente (repositório `flexcast-escala`, deploy, Keycloak, cookies) o nome técnico continua "escala".

Agenda dos estúdios (puxada do Conexa) e escala dos operadores — passo 8 do Mapeamento de Processos
("Escalonamento de operador"), sem WhatsApp para perguntar disponibilidade.

## Como funciona

1. **Conexa → app**: a cada 10 min (configurável) o app lê as reservas dos estúdios (Studio MesaCast,
   HexaCast, Flex e Sala Panorama) de hoje até +14 dias. Novas, alteradas, canceladas e removidas são
   registradas no histórico. `TIPO:` e `PESSOAS:` das observações da reserva viram etiquetas, e a
   **descrição inteira** (briefing, e-mails e telefones para envio) aparece aberta no card — para os admins e
   para o operador escalado naquela gravação (ADR-008). Reservas "somente o espaço" e bloqueios de
   "ausência da equipe" não recebem operador (o admin pode forçar).
2. **Operadores** informam a disponibilidade: semana padrão + folgas/exceções por dia (pelo celular).
3. **Distribuição**: o app sugere quem opera cada gravação, respeitando:
   - disponibilidade de (início − 30 min de preparação) até (fim + 30 min de pós-gravação);
   - sem sobreposição com outra gravação do mesmo operador;
   - **ninguém opera duas salas ao mesmo tempo**: regra fixa, vale também quando o admin escala à mão
     (a pessoa aparece bloqueada ⛔ e o servidor recusa). Só a preparação/pós encostando pode, com confirmação;
   - nível do operador ≥ nível exigido (Live, Transmissão, Vertical = nível 2; Externa = 3 — configurável);
   - preferência por quem já está no mesmo estúdio logo antes/depois, depois quem tem menos horas no dia,
     nível mais próximo do exigido (guarda os seniores) e menos horas na semana;
   - **revezamento**: reserva com mais de 4 h vira turnos de tamanho parecido, com 15 min de passagem, cada um
     com seu operador, e ninguém pega dois turnos seguidos (ADR-009; Configurações → Revezamento em turnos).
4. **Admin** confere a agenda do dia, troca quem quiser (o app mostra por que alguém não serve)
   e confirma. Modo "automático" confirma direto, sem passar pelo admin — é o padrão no servidor da
   BR.Offices (`MODO_DISTRIBUICAO=automatico`): a cada leitura do Conexa o servidor divide os próximos dias
   sozinho, com fila de prioridade, teto de horas no dia e equilíbrio na semana.
5. **Operador** vê "Minha agenda" e toca em "Estou ciente". O admin vê quem já viu e pode mandar
   lembrete pelo WhatsApp (link pronto com a mensagem).

Gravações fora do Conexa (eventos do prédio, demandas internas, externas) são lançadas à mão na Agenda.

## Padrões BR.Offices seguidos

- **Dados do Conexa pelo gwapi** (HMAC-SHA256, operações nomeadas), módulo `app/gwapi.py`; pedido de acesso em
  [docs/solicitacao-gwapi.md](docs/solicitacao-gwapi.md). Enquanto o grant não sai, o app lê **direto da API v2 do
  Conexa** com token (`CONEXA_FONTE=api`, `app/conexa_api.py`) — desvio registrado no ADR-006.
- **Login e senha por pessoa** (`AUTH_MODO=local`, ADR-007): o admin cadastra operadores e admins em Equipe,
  define a senha inicial e pode redefinir; cada um troca a própria no "Meu perfil" (tocando no nome, no topo). Senhas só em hash PBKDF2.
  Alternativa pronta: Keycloak/BR Conecta (`AUTH_MODO=keycloak`, [docs/keycloak.md](docs/keycloak.md)).
- **Hospedagem no appstack** (Docker, Caddy próprio, HAProxy com TLS, banco próprio no PG18 central), só VPN/LAN.
  Passo a passo em [docs/implantacao.md](docs/implantacao.md).
- **Código** no GitHub `eduardohirle22/flexcast-escala` por enquanto (o servidor clona com deploy key só de leitura);
  vai para o GitLab `broffices1/flexcast-escala` quando o acesso SSH for resolvido.
- Segredos só em variáveis de ambiente, sempre hex; em HML/PROD o app aborta se faltar algum
  (a leitura do Conexa pode ficar desligada de propósito com `CONEXA_FONTE=nenhuma` até a liberação).
- Decisões em [HISTORY.md](HISTORY.md); pendências em [DECISOES_PENDENTES.md](DECISOES_PENDENTES.md).

## Rodar no computador (desenvolvimento, sem VPN)

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt pytest
.venv\Scripts\python.exe tests\demo_local.py
```

Abra http://localhost:8030 e entre com o admin de demonstração (`DEMO_CHEFE_LOGIN`/`DEMO_CHEFE_SENHA` (admin) em
`tests/demo_local.py`, só para a demo local). Com `DEMO_AUTH=keycloak`, a demo usa o Keycloak simulado. O gwapi simulado confere a
assinatura HMAC como o real e devolve reservas de exemplo. Dados da demo em `data-demo/`.

Testes (Keycloak e gwapi simulados, inclusive as provas de falha 401/403/429/5xx):

```powershell
.venv\Scripts\python.exe -m pytest -q tests
```

## Variáveis de ambiente

Modelo comentado em [.env.example](.env.example). No servidor: `.env.hml` e `.env.prod` (fora do git, `chmod 600`).
Rode **uma** instância por ambiente (o ciclo de leitura do Conexa roda dentro do processo).
