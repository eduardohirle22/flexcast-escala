"""Simulador do gwapi para testes: confere a assinatura HMAC exatamente como o guia v3 descreve
(chave hex como string, PATH com query, sha256 do corpo cru, janela ±5 min, nonce de uso único),
grant por operação, e devolve o envelope real {status,rowCount,rows,operation,cached}.
Por trás, simula o Conexa com reservas de exemplo.

Rodar sozinho:  .venv\\Scripts\\python.exe tests\\mock_gwapi.py   (porta 8020)
"""
import hashlib
import hmac
import time
from datetime import datetime, timedelta

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

CLIENTE = "flexcast-escala"
CHAVE_HEX = "a3f5" * 16  # 64 chars, como o operador entrega
OP_RESERVAS = "conexa.reservas_estudio"
OP_CLIENTE = "conexa.cliente_nome"
SALAS_DO_GRANT = {2138, 2139, 2140, 2130}  # constraints do grant

app = FastAPI()
nonces: set[str] = set()
chamadas: list[dict] = []
grants = {OP_RESERVAS, OP_CLIENTE}
falhas: list[int] = []  # status a devolver nas próximas chamadas (para testar retentativa)

SALAS = {2138: "Studio MesaCast (4 pessoas)", 2139: "Studio HexaCast (6 pessoas)",
         2140: "Studio Flex (2 pessoas)", 2130: "Sala Panorama", 999: "Sala de reunião comum"}
CLIENTES = {40: "Cliente Alfa", 67: "Cliente Beta", 163: "Cliente Gama", 176: "Cliente Delta", 240: "Cliente Épsilon"}


def _reserva(bid, sala, cliente, dia, ini, fim, status="paid", ativo=True, notes=""):
    d = dia.strftime("%Y-%m-%d")
    return {"bookingId": bid, "roomId": sala, "roomName": SALAS[sala], "customerId": cliente,
            "notes": notes, "status": status, "isActive": ativo,
            "startTime": f"{d}T{ini}:00-03:00", "finalTime": f"{d}T{fim}:00-03:00"}


def reservas_padrao(hoje=None):
    hoje = hoje or datetime.now().date()
    amanha = hoje + timedelta(days=1)
    return [
        _reserva(877, 2139, 67, hoje, "08:00", "10:00", "notBilled", notes="TIPO: Gravação\nPESSOAS: 3"),
        _reserva(868, 2140, 240, hoje, "08:00", "17:00", "notBilled", notes="TIPO: Gravação\nPESSOAS: 2"),
        _reserva(817, 2138, 40, hoje, "13:00", "17:00",
                 notes="TIPO: Live\nPESSOAS: 02 presenciais; 01 online\nBRIEFING: Imagem na TV; contato@cliente.com.br (62) 99999-1234"),
        _reserva(869, 2138, 240, hoje, "17:30", "19:00", "notBilled", notes="TIPO: Gravação"),
        _reserva(848, 2140, 67, hoje, "20:00", "21:00", "cancelled", ativo=False),
        _reserva(876, 2140, 176, hoje, "20:00", "21:00", "deductedFromQuota"),
        _reserva(757, 2139, 163, hoje, "21:30", "23:59", "notBilled", notes="TIPO: Transmissão Teams"),
        _reserva(861, 2138, 40, amanha, "09:00", "12:00"),
        _reserva(500, 999, 40, hoje, "10:00", "11:00"),  # fora do grant: o gwapi não devolve
    ]


dados = {"reservas": reservas_padrao()}


def _erro(status, msg, rid, **extra):
    nomes = {400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found"}
    corpo = {"statusCode": status, "message": msg, **({"error": nomes[status]} if status in nomes else {}), **extra}
    return JSONResponse(corpo, status_code=status, headers={"X-GWAPI-Request-Id": rid})


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/v1/operations/{slug}/invoke")
async def invoke(slug: str, request: Request):
    corpo = await request.body()
    h = request.headers
    rid = h.get("X-GWAPI-Nonce", "")
    extras = [k for k in h.keys() if k.lower().startswith("x-gwapi-") and k.lower() not in
              ("x-gwapi-client", "x-gwapi-timestamp", "x-gwapi-nonce", "x-gwapi-signature")]
    chamadas.append({"slug": slug, "query": dict(request.query_params), "corpo": corpo.decode(), "nonce": rid,
                     "extras": extras})
    if h.get("X-GWAPI-Client") != CLIENTE:
        return _erro(401, "Assinatura HMAC inválida", rid)
    try:
        ts = int(h.get("X-GWAPI-Timestamp", ""))
    except ValueError:
        return _erro(401, "Assinatura HMAC inválida", rid)
    if abs(time.time() - ts) > 300:
        return _erro(401, "Assinatura HMAC inválida", rid)
    caminho = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    canonica = "\n".join(["POST", caminho, str(ts), rid, hashlib.sha256(corpo).hexdigest()])
    esperado = hmac.new(CHAVE_HEX.encode("utf-8"), canonica.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(esperado, h.get("X-GWAPI-Signature", "")):
        return _erro(401, "Assinatura HMAC inválida", rid)
    if rid in nonces:
        return _erro(401, "Assinatura HMAC inválida", rid)  # replay
    nonces.add(rid)
    if slug not in (OP_RESERVAS, OP_CLIENTE):
        return _erro(404, "Operação não encontrada", rid)
    if slug not in grants:
        return _erro(403, "Sem grant para esta operação", rid)
    if falhas:
        st = falhas.pop(0)
        if st == 429:
            return JSONResponse({"statusCode": 429, "message": "Rate limit excedido", "scope": "client",
                                 "retryAfter": 0}, status_code=429, headers={"X-GWAPI-Request-Id": rid})
        return JSONResponse({"statusCode": st, "message": "Internal server error"}, status_code=st,
                            headers={"X-GWAPI-Request-Id": rid})
    params = await request.json()
    if slug == OP_RESERVAS:
        try:
            de, ate = datetime.fromisoformat(params["de"]).date(), datetime.fromisoformat(params["ate"]).date()
        except (KeyError, ValueError):
            return _erro(400, ["de must be a date", "ate must be a date"], rid)
        rows = [r for r in dados["reservas"] if r["roomId"] in SALAS_DO_GRANT
                and de <= datetime.fromisoformat(r["startTime"]).date() <= ate]
    else:
        cid = params.get("customerId")
        if not isinstance(cid, int):
            return _erro(400, "customerId must be an integer", rid)
        rows = [{"customerId": cid, "name": CLIENTES[cid]}] if cid in CLIENTES else []
    return JSONResponse({"status": "ok", "rowCount": len(rows), "rows": rows,
                         "operation": {"slug": slug, "version": int(request.query_params.get("version", 1)),
                                       "kind": "HTTP"}, "cached": False},
                        status_code=201, headers={"X-GWAPI-Request-Id": rid})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8020)
