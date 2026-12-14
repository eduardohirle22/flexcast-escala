# Prioridade dos operadores, avisos de mudança e "admin" — desenho curto

Pedido do Eduardo (14/12/2026): (1) as reservas são relidas de tempos em tempos e, se mudarem ou forem canceladas,
o operador precisa ficar sabendo; (2) o chefe define uma fila de prioridade — o primeiro tem a preferência, o último
só recebe se for extremamente necessário — **com teto de horas por dia**; (3) "chefe" passa a se chamar "admin".

## Por quê
Hoje a releitura (a cada 10 min) já atualiza a reserva, mas o operador não é avisado e o "Estou ciente" antigo continua
valendo; a distribuição divide as horas por igual, e a FlexCast quer uma ordem de preferência própria.

## Abordagens consideradas
- **Fila estrita sem teto**: o 1º pega tudo que puder. Descartada pelo Eduardo (cansaço em dias cheios).
- **Fila com teto de horas/dia (escolhida)**: a ordem manda; quem já passaria do teto no dia vai para o fim, atrás
  até do último da fila. Se ninguém abaixo do teto puder, o app ainda escala acima do teto e marca o aviso. **Revisto pelo Eduardo:** teto rígido — ninguém é sobrecarregado; sem ninguém dentro do teto, fica "falta operador" e o admin decide. Admins que operam vêm sempre depois de todos os operadores.
- **Pesos por operador**: mais flexível, difícil de entender e de ajustar. Descartada.

## Regras
1. **Fila**: Equipe mostra os operadores em ordem (1º, 2º…), com setas ↑↓ (só admin). Pessoa nova entra no fim.
   Distribuição: entre os aptos (disponível, nível, sem sobreposição — regras obrigatórias de sempre),
   primeiro quem fica dentro do teto, na ordem da fila; depois quem passaria do teto, também na ordem da fila.
   Os critérios antigos (mesmo estúdio, menos horas) só desempatam, o que na prática não ocorre.
2. **Teto**: `teto_horas_dia` (padrão 8, 0 desliga), em Configurações. Conta as horas de gravação/turnos do dia
   já escaladas mais a deste turno. Acima do teto aparece "acima do teto de 8 h no dia" no seletor.
3. **Avisos**: quando a releitura do Conexa (ou o admin, em gravação manual) muda horário, estúdio ou descrição, ou
   cancela a reserva, cada pessoa escalada recebe um aviso no card da Minha escala ("Horário mudou: era 10:00–12:00,
   agora 14:00–16:00", "Cancelada no Conexa", "Estúdio mudou", "A descrição da reserva mudou"); o "Estou ciente"
   volta a ser pedido e o aviso some quando ela toca nele. O admin vê "aguardando ciente" e o WhatsApp. Choque
   com folga/outra gravação já aparece nos avisos do admin. Gravação cancelada continua na Minha escala, riscada,
   até a pessoa dar ciente; não conta horas.
4. **Admin**: todo texto visível ("Chefe" → "Admin": menu, mensagens, documentos, login da demonstração). O valor
   interno do papel continua `chefe` (banco, roles do Keycloak, API) — mudar quebraria a ligação com o Keycloak.

## Fora
Notificação ativa (push/e-mail/WhatsApp automático) — o app só prepara o link do WhatsApp, como hoje.
