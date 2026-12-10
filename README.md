# FlexCast Escala

Agenda dos estúdios (puxada do Conexa) e escala dos operadores — passo 8 do Mapeamento de Processos
("Escalonamento de operador"), sem WhatsApp para perguntar disponibilidade.

## Como funciona

1. **Conexa → app**: a cada 10 min (configurável) o app lê as reservas dos estúdios (Studio MesaCast,
   HexaCast, Flex e Sala Panorama) de hoje até +14 dias. Novas, alteradas, canceladas e removidas são
   registradas no histórico. `TIPO:` e `PESSOAS:` das observações da reserva viram etiquetas.
2. **Operadores** informam a disponibilidade: semana padrão + folgas/exceções por dia (pelo celular).
3. **Distribuição**: o app sugere quem opera cada gravação, respeitando:
   - disponibilidade de (início − 30 min de preparação) até (fim + 30 min de pós-gravação);
   - sem sobreposição com outra gravação do mesmo operador;
   - nível do operador ≥ nível exigido (Live, Transmissão, Vertical = nível 2; Externa = 3 — configurável);
   - preferência por quem já está no mesmo estúdio logo antes/depois, depois quem tem menos horas no dia,
     nível mais próximo do exigido (guarda os seniores) e menos horas na semana.
4. **Operador chefe** confere a agenda do dia, troca quem quiser (o app mostra por que alguém não serve)
   e confirma. Modo "automático" (Configurações) confirma direto, sem passar pelo chefe.
5. **Operador** vê "Minha escala" e toca em "Estou ciente". O chefe vê quem já viu e pode mandar
   lembrete pelo WhatsApp (link pronto com a mensagem).

Gravações fora do Conexa (eventos do prédio, demandas internas, externas) são lançadas à mão na Agenda.

## Rodar no computador (desenvolvimento)

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt pytest
$env:ADMIN_EMAIL="voce@exemplo.com"; $env:ADMIN_SENHA="uma-senha-forte"
.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

Abra http://localhost:8000. O primeiro acesso (chefe) é criado com `ADMIN_EMAIL`/`ADMIN_SENHA` quando o
banco está vazio. Dados ficam em `data/escala.db` (SQLite).

Testes (usa o simulador do Conexa em `tests/mock_conexa.py`):

```powershell
.venv\Scripts\python.exe -m pytest -q tests
```

## Publicar na nuvem

Imagem Docker pronta (`Dockerfile`). No **Render** (render.com) o `render.yaml` cria o serviço web e um
Postgres: New → Blueprint → aponte para o repositório. Depois preencha no painel:

| Variável | Para quê |
|---|---|
| `ADMIN_EMAIL`, `ADMIN_SENHA` | primeiro acesso do chefe (só usado com o banco vazio) |
| `CONEXA_TOKEN` | token da API (Conexa → Config → Integrações → API / Token). Alternativa: colar em Configurações |
| `CONEXA_BASE_URL` | `https://SUBDOMINIO.conexa.app/index.php/api/v2` (ou em Configurações) |
| `SECRET_KEY` | gerada automaticamente; assina as sessões |
| `DATABASE_URL` | vem do Postgres do Render; sem ela usa SQLite em `ESCALA_DATA_DIR` |

Rode **uma** instância (o ciclo de sincronização roda dentro do processo).

## Conexa

API v2: `GET /room/bookings` com `Authorization: Bearer <token>`, filtros `bookingDateTimeFrom/To`
(formato `2026-12-10T00:00:00-03:00`), `roomId[]` (vírgula), `limit` ≤ 100, `offset`; resposta
`{data, pagination{hasNext}}`. Nome do cliente via `GET /customer/{id}` (`tradeName` ou `name`).
Limite de 60 req/min (nomes de clientes ficam em cache por 7 dias).

**Atenção:** o Conexa só libera os endpoints de reserva para contas autorizadas — se a sincronização
mostrar "O Conexa recusou o acesso (403)", peça ao suporte do Conexa para habilitar o token.
