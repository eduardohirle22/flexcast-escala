## Solicitação de integração ao gwapi

> Modelo do §12 do `GUIA_INTEGRACAO_gwapi_padrao_consumidor_V3.md`. Enviar ao operador do gwapi (Alexandre).

**Sistema:** FlexCast Escala — agenda dos estúdios FlexCast e escala dos operadores de gravação
**Responsável técnico:** Eduardo (FlexCast)
**Ambiente solicitado:** HML (produção será solicitada após homologação, com chave nova)
**Onde roda:** appstack `10.20.1.34`, container Docker em rede bridge (`/opt/apps/flexcast-escala`)
**Stack:** Python 3.11 · FastAPI · httpx
**ConsumerClient sugerido:** `flexcast-escala` (HMAC)

### Dados de que preciso

A Connection `mysql-conexa` (réplica `conexa_opensev`) já existe. Se `conexa.agendamentos_por_dia` já devolve
o que está abaixo, posso usá-la no lugar da operação 1: basta me passar o slug, os parâmetros e as colunas.

1. **Reservas das salas-estúdio num intervalo de datas** — slug sugerido `conexa.reservas_estudio`
   - Parâmetros: `de` (date, obrigatório), `ate` (date, obrigatório; no máximo 60 dias depois de `de`)
   - Colunas (resultShape), com estes nomes (pode ser `AS "bookingId"` no SELECT):
     `bookingId`, `roomId`, `roomName`, `customerId`, `customerName` (opcional, via JOIN — dispensa a operação 2),
     `startTime`, `finalTime` (data/hora local ou ISO com fuso), `status`, `isActive`, `notes`
   - **Não preciso** de senhas (`internetPassword`, `visitorPassword`, `roomPassword`), CPF, e-mail ou telefone do cliente.
     As observações (`notes`) trazem o briefing ("TIPO:", "PESSOAS:"); o app já mascara e-mails e telefones
     que aparecerem nelas, mas se o gwapi puder aplicar máscara, melhor.
   - Frequência estimada: 1 chamada a cada 10 min + chamadas manuais (~150/dia, pico 5/min)
   - Leitura ou escrita: **somente leitura** (SQL_READ)
   - Restrição aplicável: somente as salas-estúdio `roomId ∈ {2138, 2139, 2140, 2130}` (pode ser fixo no template ou
     em `constraints` do grant)
   - Tolerância a truncamento: `maxRows` 500 é suficiente (15 dias × 4 salas). O app trata `rowCount == maxRows`
     como possivelmente truncado e, nesse caso, não marca nenhuma reserva como removida.
   - `cacheTtlSec`: até 60 s é aceitável.

2. **Nome do cliente pelo ID** — slug sugerido `conexa.cliente_nome` (dispensável se a operação 1 trouxer `customerName`)
   - Parâmetro: `customerId` (int, obrigatório, min 1)
   - Colunas: `customerId`, `name`
   - Frequência: só para clientes novos (o app guarda o nome por 7 dias) — poucas dezenas/dia
   - Leitura · `maxRows` 1

### Restrições que aceito de antemão
- [x] Aceito receber apenas as colunas necessárias (resultShape)
- [x] Aceito teto de linhas por chamada (maxRows) sem sinalização de truncamento (§5.2 do guia)
- [x] Aceito rate limit por grant e o teto global de 600/min por cliente
- [x] Meu sistema não armazenará PII retornada além do necessário (nome do cliente e briefing mascarado)

### Confirmações técnicas
- [x] O sistema roda dentro da VPN/LAN (appstack)
- [x] O relógio do host é sincronizado por NTP (conferir `timedatectl` no appstack)
- [x] A chave HMAC ficará em variável de ambiente (`.env.hml`, `chmod 600`), nunca no repositório
- [x] As chamadas partem do servidor, nunca do navegador
- [x] A chave hex será usada como string (não vou decodificar com `bytes.fromhex`)
- [x] Meu timeout de cliente é ≥ 35s (é 35 s)

### Depois de receber a chave
- Guardar em `GWAPI_SECRET_HEX` no `.env.hml` do servidor e **aguardar 60 s** antes da primeira chamada (cache HMAC).
- Provas de falha que vou executar em HML: sem grant → 403; assinatura adulterada → 401; replay → 401;
  timestamp fora da janela → 401; parâmetro não declarado → 400.
