# Checklist da gravação — desenho (aprovado em 15/12/2026)

## Por quê
O operador precisa ver a gravação inteira e registrar que fez cada passo do trabalho (do estúdio ao envio
do material); os admins precisam ver, por gravação, se tudo foi feito — hoje isso fica numa lista de
verificação fora do app.

## O que entra
- **Tela da gravação** (`#/gravacao/<id>`): horário, estúdio, cliente, tipo, pessoas, briefing completo,
  resumo do que fazer (6 passos do pedido), checklist, botão **Copiar e-mail** (envio e lembrete),
  campos **Link do storage** e **Link do Drive**, botão **Concluir** (só com tudo marcado e os dois links).
- Cada item marcado guarda quem e quando. Admin pode desmarcar e **Reabrir** uma concluída.
- **Status** por gravação: `a_fazer`, `andamento` (x/n), `pendente` (gravação já acabou, não concluída),
  `atrasada` (passou o dia seguinte ao fim sem concluir), `concluida`, `nao_se_aplica`
  (cancelada, só espaço, bloqueio).
- Admins: chip de status na **Agenda** e na **Escala da equipe**, painel **Checklist pendente** na Escala da
  equipe, acesso à tela da gravação. Operador: cartão da Minha escala abre a tela; seção
  **Checklist pendente** com as próprias gravações passadas não concluídas.
- **Configurações**: itens do checklist (um por linha) e os dois textos de e-mail.

## Regras
- Um checklist por gravação; todos os operadores escalados (confirmados) nela, em qualquer turno, preenchem.
- Os itens são copiados para a gravação na primeira marcação: mudar a lista em Configurações não altera
  checklists já começados.
- Links: só http(s), até 500 caracteres; visíveis só para admins e operadores escalados (ADR-008);
  nunca no Histórico nem em log. Histórico registra só "concluiu/reabriu checklist de <sala> <data>".
- Quem não está escalado (nem é admin) recebe 404 na tela da gravação.

## Abordagens consideradas
1. **Tabela própria `checklists` (1 por gravação) com itens/marcas em JSON** — escolhida: aditiva
   (create_all cria, sem migração), snapshot dos itens simples, leitura de status barata.
2. Uma linha por item marcado — mais normalizada, mas mais consultas e migração para o snapshot.
3. Colunas novas em `agendamentos` — exige migração e mistura dados do Conexa com trabalho do operador.

## Decisões do construtor
- Texto do e-mail: o do print veio cortado; padrão provisório completado e editável em Configurações.
- Itens padrão: os 14 do print, na ordem.
