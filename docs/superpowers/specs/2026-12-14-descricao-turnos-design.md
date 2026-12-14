# Descrição completa, revezamento em turnos e reservas sem operador — desenho

Data: 14/12/2026 · Pedido do Eduardo depois do teste com as reservas reais do Conexa (14 a 21/12).

## Por quê
O operador precisa chegar ao estúdio sabendo o que montar (teleprompter, imagem na TV, slides, gravação 4k) e para
quem enviar o material. Isso está na **descrição da reserva** no Conexa, que hoje aparece escondida e com e-mails e
telefones trocados por `[e-mail]`/`[telefone]`. Reservas longas não podem ficar com uma pessoa só: cansa. E o teste
real mostrou reservas que não precisam de operador recebendo um.

## Objetivos
1. **Descrição completa** da reserva para o operador escalado e para os chefes: texto integral, com e-mails e
   telefones, aberto no card (não escondido), e-mail e telefone clicáveis, Tipo/Pessoas/Briefing destacados.
2. **Revezamento em turnos**: reserva mais longa que o limite é dividida em turnos seguidos, um operador por turno.
3. **Reservas sem operador**: "SOMENTE O ESPAÇO" (só aluguel da sala) e bloqueios "Ausência da equipe" não recebem
   operador nem contam horas.

## Fora do escopo
- Mudar a regra de folga (30 min antes/depois) ou a disponibilidade. (No teste, a Duda não pegou o sábado 19/12 porque
  a reserva vai até 23:30 + 30 min de limpeza e ela está livre só até 23:59 — comportamento correto.)
- Mostrar dados de faturamento ou senhas de acesso da reserva.
- Alterar qualquer coisa no Conexa (só leitura).

## Anti-objetivos
- Contato de cliente vazando para quem não está na gravação (outro operador) ou para logs do servidor.
- Turno quebrando uma reserva curta, ou deixando um buraco sem operador no meio da gravação.

## Abordagens consideradas (turnos)
1. **Revezamento em turnos sequenciais** — escolhida. Ninguém passa do limite; a equipe não fica parada. Custo: troca
   de operador no meio, resolvida com sobreposição para passagem.
2. Dupla o tempo todo — ocupa o dobro da equipe e não dá descanso real. Descartada.
3. Só teto de horas por dia — não divide uma reserva longa. Descartada.

## Decisões
- **Quem vê os contatos** (decisão do Eduardo: "os e-mails são necessários para o envio"): o operador escalado naquela
  gravação e os chefes. O app guarda a descrição integral; o log do servidor continua sem e-mails/telefones.
  Registrar como ADR-008 (revisa a mitigação de máscara do ADR-006).
- **Campos extras** da reserva, quando preenchidos no Conexa: Visitantes. Ficam fora: faturamento, senhas de acesso.
- **Turnos** (minha proposta, não contestada): limite de **4 h por turno** e **15 min de sobreposição** para a passagem,
  os dois ajustáveis pelo chefe em Configurações. Turnos de tamanho parecido (ex.: 08–18 → 3 turnos de ~3h20).
  Cada turno tem seu operador; o card mostra "Turno 2 de 3 · recebe da Ana às 11h20" e a descrição completa.
  O chefe pode trocar o operador de um turno; o nível exigido vale para todos os turnos.
- **Sem operador**: palavras na descrição, ajustáveis em Configurações — padrão `somente o espaço`, `só o espaço`,
  `sem operador` (→ "Só espaço") e `ausência da equipe` (→ "Bloqueio"). Aparecem na agenda com etiqueta própria,
  sem sugestão e sem contar horas. O chefe pode forçar "precisa de operador" se a palavra pegar errado.

## Para quem for construir decidir
- Modelo de dados dos turnos (tabela própria ou intervalo na atribuição), desde que bancos existentes migrem sozinhos.
- Visual exato dos cards, seguindo o padrão FlexCast já usado.

## Pronto quando
Com as 15 reservas reais carregadas na demonstração: a Rianliv (859/860) e os bloqueios do Gabriel (882–885) ficam sem
operador; uma reserva de teste de 10 h vira 3 turnos com operadores diferentes; o operador escalado vê a descrição
inteira com o e-mail da ABDE clicável; outro operador não vê; `pytest -q tests` sem falhas, com testes que falham sem
a mudança.
