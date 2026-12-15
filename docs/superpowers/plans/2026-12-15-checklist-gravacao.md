# Checklist da gravação — plano

**Spec:** docs/superpowers/specs/2026-12-15-checklist-gravacao-design.md · execução inline (TDD), branch `testes`.

## Tarefas
1. **Modelo + ajustes** — `app/db.py`: `Checklist(id, agendamento_id unique FK cascade, itens JSON, marcas JSON,
   link_storage, link_drive, concluido_em, concluido_por)`; `app/ajustes.py`: `checklist_itens` (JSON list, 14
   itens), `email_envio`, `email_lembrete`.
2. **Regras** — `app/checklist.py`: `obter(s, ag, criar=False)`, `status(ag, ck, agora) -> dict`
   `{estado, feitos, total}`, `marcar(s, ag, idx, marcado, u)`, `links(s, ag, storage, drive)`,
   `concluir(s, ag, u)`, `reabrir(s, ag, u)`. Testes: status em cada estado; snapshot dos itens; concluir
   exige tudo + links; link inválido recusado.
3. **API** — `GET /api/gravacoes/{id}`; `PUT /api/gravacoes/{id}/checklist/{idx}`;
   `PUT /api/gravacoes/{id}/links`; `POST .../concluir`; `POST .../reabrir` (admin). Acesso: admin ou
   operador confirmado; senão 404. Status em `_agendamento`, nos itens da `escala-equipe` e na
   `minha-escala` (+ `checklist_pendente` em ambas). Testes de acesso, fluxo completo e Histórico sem links.
4. **Front** — `telaGravacao(id)`; Minha escala abre a tela + seção pendentes; chips na Agenda e Escala da
   equipe + painel; Configurações (itens e e-mails); CSS.
5. **Verificação** — suíte, `node --check`, `bash -n deploy.sh`, navegador na demo, revisão final.
