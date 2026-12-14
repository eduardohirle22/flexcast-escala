# Descrição completa, turnos e reservas sem operador — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** operadores veem a descrição inteira da reserva; reservas longas viram turnos com operadores diferentes; "só espaço" e bloqueios de ausência não recebem operador.

**Architecture:** o turno não é uma linha nova de agendamento (o `conexa_id` é único e a sincronização atualiza a reserva inteira): é calculado de `inicio/fim` + ajustes por `escala.turnos(ag)`, e cada `Atribuicao` ganha a coluna `turno` (1..n). A distribuição passa a trabalhar por (agendamento, turno). "Sem operador" é uma classificação gravada na sincronização (`sem_operador_motivo`), que o chefe pode anular (`forcar_operador`).

**Tech Stack:** FastAPI, SQLAlchemy 2 (SQLite/Postgres), JS sem build, pytest.

**Spec:** `docs/superpowers/specs/2026-12-14-descricao-turnos-design.md`

## Global Constraints
- Interface e mensagens em português do Brasil; visual FlexCast já usado em `web/css/app.css`.
- Limite padrão **4 h por turno**, **15 min de sobreposição** (passagem); ajustáveis em Configurações (`turno_max_horas`, `turno_passagem_min`).
- Palavras padrão: só espaço = `somente o espaço`, `só o espaço`, `sem operador`; bloqueio = `ausência da equipe` (comparação sem acento e sem caixa).
- Contatos (e-mail/telefone) visíveis só para chefes e para o operador escalado na gravação; nunca em logs.
- Fora: faturamento e senhas de acesso da reserva. Nada é escrito no Conexa.
- Bancos existentes migram sozinhos (`db._migrar`, aditivo).
- Fluxo git do CLAUDE.md: commits na `testes`; `main` só por `--ff-only` com `pytest -q tests` zerado.

## Review Focus
1. Reserva que **muda de duração** no Conexa depois de escalada (10 h → 3 h): atribuições de turnos que deixaram de existir são removidas e registradas no histórico, não ficam penduradas.
2. Chefe muda `turno_max_horas` com escala confirmada: mesma regra do item 1 na próxima distribuição.
3. Reserva exatamente no limite (4 h) **não** é dividida; 4 h 01 min vira 2 turnos.
4. Operador chamando `/api/agenda` direto: não recebe descrições de gravações que não são dele.
5. Descrição com acento/caixa diferente ("Somente o Espaço", "AUSENCIA DA EQUIPE") é classificada igual.

---

### Task 1: Reservas sem operador ("só espaço" e bloqueio)

**Files:**
- Modify: `app/db.py` (colunas + `_migrar`), `app/ajustes.py` (padrões), `app/conexa.py` (`_gravar`), `app/escala.py` (`necessarios`), `app/main.py` (`_agendamento`, `EdicaoAgendamento`), `web/js/app.js` (card da agenda), `web/css/app.css`
- Test: `tests/test_turnos_descricao.py` (novo; importa `test_app` como `test_login_local.py` faz)

**Interfaces:**
- Produces: `Agendamento.sem_operador_motivo: str` (`""`, `"espaco"`, `"bloqueio"`), `Agendamento.forcar_operador: bool`; `conexa.classificar_sem_operador(notes: str) -> str`; `escala.necessarios(ag: Agendamento) -> int` (0 quando motivo e não forçado; senão `operadores_necessarios`); JSON do agendamento ganha `"sem_operador_motivo"`, `"forcar_operador"`; PATCH aceita `forcar_operador: bool`.
- Ajustes: `palavras_so_espaco` = `"somente o espaço,só o espaço,sem operador"`, `palavras_bloqueio` = `"ausência da equipe"`.

- [ ] **Step 1: testes que falham**
  - `test_classifica_sem_operador`: `classificar_sem_operador("SOMENTE O ESPAÇO") == "espaco"`, `("Somente o espaco") == "espaco"`, `("AUSENCIA DA EQUIPE — não agendar") == "bloqueio"`, `("TIPO: Live") == ""`.
  - `test_so_espaco_e_bloqueio_nao_recebem_operador`: grava via `conexa._gravar` 3 reservas no mesmo dia (uma "SOMENTE O ESPAÇO", uma "Ausência da equipe", uma "TIPO: Gravação"); `escala.distribuir_dia` atribui só a de gravação; as outras têm `atribuicoes == []` e não aparecem em `sem_operador`; `minutos_dia` do operador conta só a gravação.
  - `test_chefe_forca_operador`: PATCH `{"forcar_operador": true}` na "só espaço" → próxima distribuição atribui 1 operador.
- [ ] **Step 2:** `pytest tests/test_turnos_descricao.py -q` → FAIL (`classificar_sem_operador` não existe).
- [ ] **Step 3:** implementar. `classificar_sem_operador` normaliza com `unicodedata` (NFD, sem marcas, minúsculas) e procura as palavras dos ajustes; `_gravar` grava o motivo em toda sincronização; `distribuir_dia` usa `necessarios(ag)` no lugar de `ag.operadores_necessarios`. Card: chip "Só espaço" / "Bloqueio · ausência da equipe", sem seletor de operador, com botão "Precisa de operador" (PATCH).
- [ ] **Step 4:** `pytest -q tests` → tudo passa.
- [ ] **Step 5:** commit `feat: reservas só espaço e bloqueios de ausência não recebem operador`.

### Task 2: Revezamento em turnos

**Files:**
- Modify: `app/db.py` (`Atribuicao.turno` int default 1 + `_migrar`), `app/ajustes.py`, `app/escala.py`, `app/main.py` (`_agendamento`, `definir_operadores`, `minha_escala`), `web/js/app.js` (agenda + Minha escala)
- Test: `tests/test_turnos_descricao.py`

**Interfaces:**
- Consumes: `escala.necessarios(ag)` (Task 1).
- Produces:
  - `@dataclass(frozen=True) Turno: indice:int, total:int, inicio:datetime, fim:datetime` e `escala.turnos(ag, max_min:int|None=None, passagem_min:int|None=None) -> list[Turno]` (lê os ajustes quando `None`).
  - `Situacao.janela_trabalho(ag, t: Turno)`: folga antes só no turno 1, folga depois só no último; `motivo_inapto(op, ag, t)`, `ocupar(op_id, ag, t)`, `emendado(op_id, ag, t)` passam a receber o turno; a ocupação guarda o intervalo do turno.
  - JSON do agendamento: `"turnos": [{"indice","total","inicio","fim","atribuicoes":[...],"candidatos":[...]}]`; cada atribuição ganha `"turno"`. Mantém `"atribuicoes"` (todas) para o que já usa.
  - `PUT /api/agendamentos/{id}/operadores` aceita `turno: int = 1` (só mexe nas atribuições daquele turno).
  - `minha_escala`: cada item traz `"meu_turno": {"indice","total","inicio","fim","recebe_de": str|None,"passa_para": str|None}`.
- Ajustes: `turno_max_horas` = `"4"`, `turno_passagem_min` = `"15"`.

Divisão (decidida aqui, o teste fixa): `n = ceil(dur / max)`; turnos de tamanho igual `dur/n` arredondado a 5 min; o turno *i* começa em `inicio + i*base` e termina em `inicio + (i+1)*base + passagem` (o último termina em `fim`).

- [ ] **Step 1: testes que falham**
  - `test_divide_em_turnos`: 08:00–18:00, max 240, passagem 15 → 3 turnos: 08:00–11:35, 11:20–14:55, 14:40–18:00. 10:00–14:00 → 1 turno. 10:00–14:01 → 2 turnos.
  - `test_cada_turno_tem_operador_diferente`: reserva de 10 h, 3 operadores aptos → 3 atribuições com `turno` 1,2,3 e operadores distintos. Com só 2 aptos, os 3 turnos são cobertos e o mesmo operador fica com os turnos 1 e 3 (o turno 1 vai até 11:35 e o 3 começa 14:40, então há descanso entre eles); nenhum operador fica com dois turnos seguidos.
  - `test_turno_some_quando_reserva_encurta`: escala 3 turnos, sincroniza a mesma reserva com 3 h → só a atribuição do turno 1 fica; histórico contém "turno".
  - `test_minha_escala_mostra_passagem`: operador do turno 2 vê `recebe_de` = operador do turno 1 e `passa_para` = do turno 3.
- [ ] **Step 2:** rodar → FAIL.
- [ ] **Step 3:** implementar. Atribuições com `turno > total` são removidas em `distribuir_dia` (antes de montar a situação) e em `conexa._gravar` quando o horário muda, com `Historico`. Agenda: um bloco por turno ("Turno 2 de 3 · 11:20–14:55") com seu seletor e botão Confirmar. Minha escala: "Turno 2 de 3 · recebe da Ana às 11:20 · passa para o Caio às 14:40".
- [ ] **Step 4:** `pytest -q tests` → tudo passa (ajustar testes antigos que leem `atribuicoes` só se quebrarem por formato, nunca afrouxando o que afirmam).
- [ ] **Step 5:** commit `feat: revezamento em turnos para reservas longas`.

### Task 3: Descrição completa para quem está na gravação

**Files:**
- Modify: `app/conexa.py` (`_gravar` guarda `notes` íntegro; `mascarar` fica só para logs/histórico), `app/conexa_api.py` (normaliza `guests`/`visitors` → `visitantes` quando vier), `app/db.py` (`Agendamento.visitantes` Text default "" + `_migrar`), `app/main.py` (`/api/agenda` restrito), `web/js/app.js`, `HISTORY.md` (ADR-008), `tests/test_app.py` (teste de máscara antigo)
- Test: `tests/test_turnos_descricao.py`

**Interfaces:**
- Produces: `conexa.partes_descricao(notes: str) -> list[tuple[str, str]]` (pares rótulo/valor para linhas `CHAVE: valor`; texto solto vira `("", texto)`); JSON ganha `"descricao": [[rotulo, valor], ...]` e `"visitantes"`.
- `/api/agenda` passa a exigir chefe (`so_chefe`): operador não tem a aba e não deve ler descrições alheias.

- [ ] **Step 1: testes que falham**
  - `test_descricao_integral_para_escalado`: reserva com "BRIEFING: Terá teleprompter; Enviar para: rodrigo@exemplo.com.br" → operador escalado e confirmado vê em `/api/minha-escala` o e-mail inteiro em `observacoes` e `descricao` contém `["BRIEFING", "Terá teleprompter; Enviar para: rodrigo@exemplo.com.br"]`.
  - `test_outro_operador_nao_ve`: outro operador recebe 403 em `/api/agenda` e não vê a reserva em `/api/minha-escala`.
  - `test_partes_descricao`: `"TIPO: Live\nPESSOAS: 2\nBRIENFING: Live pelo Instagram"` → `[("TIPO","Live"),("PESSOAS","2"),("BRIENFING","Live pelo Instagram")]`; `"SOMENTE O ESPAÇO"` → `[("", "SOMENTE O ESPAÇO")]`.
  - Ajustar o teste antigo de máscara em `test_app.py` para afirmar o novo contrato: o texto guardado é íntegro e o `Historico`/log não contém o e-mail.
- [ ] **Step 2:** rodar → FAIL.
- [ ] **Step 3:** implementar. Cards (agenda e Minha escala): descrição **aberta**, uma linha por parte com o rótulo em destaque, e-mails como `mailto:` e telefones como `tel:` (montados com `esc()` — nunca `innerHTML` de texto do Conexa sem escapar); "Visitantes" quando houver; turno do item 2 em cada turno. ADR-008 em `HISTORY.md` (revisa a máscara do ADR-006).
- [ ] **Step 4:** `pytest -q tests`, `node --check web/js/app.js` → ok.
- [ ] **Step 5:** commit `feat: descrição completa da reserva para o operador escalado`.

### Task 4: Conferência com as reservas reais e entrega

**Files:** `README.md`/`CLAUDE.md` (uma linha cada sobre turnos e descrição), `DECISOES_PENDENTES.md` (ciência do ADR-008 pelo Alexandre)

- [ ] **Step 1:** reiniciar `tests/demo_local.py` com `data-demo/conexa-real.json`, puxar do Conexa, sugerir. Conferir no navegador: Rianliv (859/860) e Gabriel (882–885) sem operador; ABDE (763) mostra "Enviar para" com e-mail clicável na Minha escala do operador escalado.
- [ ] **Step 2:** lançar pela tela uma "Gravação fora do Conexa" de 10 h → 3 turnos com operadores diferentes.
- [ ] **Step 3:** `pytest -q tests`, `node --check web/js/app.js`, `bash -n deploy.sh` → zero falhas (mostrar a saída).
- [ ] **Step 4:** commit na `testes`, push; `git switch main && git merge --ff-only testes && git push origin main`.
