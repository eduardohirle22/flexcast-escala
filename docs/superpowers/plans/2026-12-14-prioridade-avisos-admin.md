# Prioridade, avisos e admin — plano

> Executado inline (superpowers:executing-plans), TDD por tarefa, revisão final do branch inteiro.

**Spec:** docs/superpowers/specs/2026-12-14-prioridade-avisos-admin-design.md

## Global Constraints
- Branch `testes`; `main` só por `--ff-only` com `pytest -q tests`, `node --check web/js/app.js`, `bash -n deploy.sh` sem erro.
- Valor interno do papel continua `chefe`; só o texto visível muda.
- Contatos de clientes nunca em log/histórico; avisos ao operador não citam a descrição, só que ela mudou.

## Review Focus
1. Reserva cancelada e depois reativada no Conexa: aviso coerente, sem duplicar.
2. Mudança só de cliente/nome (sem horário/estúdio/descrição) não gera aviso.
3. Primeira leitura de uma reserva nova não gera aviso para ninguém.
4. Operador desativado ou que deixa de operar: fila não quebra (posições sem buracos para a tela).
5. Teto 0 desliga; operador já acima do teto só entra quando ninguém dentro do teto pode.

### Task 1: Admin
Textos de web/js/app.js, web/index.html, mensagens HTTP de app/main.py e app/auth.py, README/CLAUDE/docs, demo (`admin`).
Teste: `test_textos_dizem_admin` (nenhum "chefe" visível em app.js fora de identificadores; mensagem 403 diz "admin").

### Task 2: Fila de prioridade com teto
`Usuario.prioridade` (int, migração; novos = max+1). `PUT /api/equipe/ordem {"ids": [...]}` (admin).
`/api/usuarios` ordenado pela fila, com `prioridade`. Ajuste `teto_horas_dia` = "8".
`candidatos`: chave `(acima_teto, prioridade, emendado, minutos_dia, ...)`; motivo informativo de teto.
Testes: `test_fila_define_quem_recebe`, `test_teto_passa_para_o_proximo`, `test_acima_do_teto_so_se_ninguem_mais`,
`test_ordem_so_admin`, `test_pessoa_nova_entra_no_fim`.

### Task 3: Avisos de mudança
`Atribuicao.aviso` (String 300, migração). `escala.avisar(ag, texto)` zera `ciente_em` e grava o aviso em todas as
atribuições. Chamado em conexa._gravar (horário, estúdio, descrição, cancelamento/reativação) e no PATCH manual.
Ciente limpa o aviso. JSON: `aviso` por atribuição. UI: faixa amarela no card do operador; chip no card do admin.
Testes: `test_mudanca_de_horario_avisa_e_pede_ciente`, `test_cancelamento_avisa`, `test_reserva_nova_nao_avisa`,
`test_troca_so_de_cliente_nao_avisa`, `test_ciente_limpa_aviso`.

### Task 4: Verificação na demonstração + docs (HISTORY ADR-010)
