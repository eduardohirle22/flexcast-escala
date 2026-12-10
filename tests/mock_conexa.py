"""Simulador da API v2 do Conexa (só o que o app usa): GET /room/bookings e GET /customer/{id}.

Rodar sozinho:  .venv\\Scripts\\python.exe tests\\mock_conexa.py  (porta 8020, token "teste")
Endereço da API no app: http://127.0.0.1:8020/index.php/api/v2
"""
from datetime import datetime, timedelta

from fastapi import FastAPI, Header, HTTPException, Request

TOKEN = "teste"
app = FastAPI()
SALAS = {2138: "Studio MesaCast (4 pessoas)", 2139: "Studio HexaCast (6 pessoas)",
         2140: "Studio Flex (2 pessoas)", 2130: "Sala Panorama", 999: "Sala de reunião comum"}
CLIENTES = {40: "Cliente Alfa", 67: "Cliente Beta", 163: "Cliente Gama", 176: "Cliente Delta", 240: "Cliente Épsilon"}
pedidos: list[dict] = []


def _reserva(bid, sala, cliente, dia, ini, fim, status="paid", ativo=True, notes=""):
    d = dia.strftime("%Y-%m-%d")
    return {"bookingId": bid, "saleId": None, "place": {"id": sala, "name": SALAS[sala]}, "customerId": cliente,
            "personId": 1, "idRecurringBooking": None, "notes": notes, "status": status, "isActive": ativo,
            "completed": False, "cancellationReason": None, "startTime": f"{d}T{ini}:00-03:00",
            "finalTime": f"{d}T{fim}:00-03:00", "createdAt": f"{d}T08:00:00-03:00"}


def reservas_padrao(hoje=None):
    hoje = hoje or datetime.now().date()
    amanha = hoje + timedelta(days=1)
    return [
        _reserva(877, 2139, 67, hoje, "08:00", "10:00", "notBilled", notes="TIPO: Gravação\nPESSOAS: 3"),
        _reserva(868, 2140, 240, hoje, "08:00", "17:00", "notBilled", notes="TIPO: Gravação\nPESSOAS: 2"),
        _reserva(817, 2138, 40, hoje, "13:00", "17:00", notes="TIPO: Live\nPESSOAS: 02 presenciais; 01 online\nBRIEFING: Imagem na TV"),
        _reserva(869, 2138, 240, hoje, "17:30", "19:00", "notBilled", notes="TIPO: Gravação"),
        _reserva(848, 2140, 67, hoje, "20:00", "21:00", "cancelled", ativo=False),
        _reserva(876, 2140, 176, hoje, "20:00", "21:00", "deductedFromQuota"),
        _reserva(757, 2139, 163, hoje, "21:30", "23:59", "notBilled", notes="TIPO: Transmissão Teams"),
        _reserva(861, 2138, 40, amanha, "09:00", "12:00"),
        _reserva(500, 999, 40, hoje, "10:00", "11:00"),  # sala que não é estúdio: deve ser ignorada
    ]


dados = {"reservas": reservas_padrao()}


def _auth(authorization: str | None):
    if authorization != f"Bearer {TOKEN}":
        raise HTTPException(401, "Unauthorized")


@app.get("/index.php/api/v2/room/bookings")
async def bookings(request: Request, authorization: str | None = Header(None)):
    _auth(authorization)
    q = request.query_params
    pedidos.append(dict(q))
    de = datetime.fromisoformat(q["bookingDateTimeFrom"]) if "bookingDateTimeFrom" in q else None
    ate = datetime.fromisoformat(q["bookingDateTimeTo"]) if "bookingDateTimeTo" in q else None
    salas = {int(x) for x in q.get("roomId[]", "").split(",") if x.strip()}
    lista = []
    for r in dados["reservas"]:
        ini = datetime.fromisoformat(r["startTime"])
        if (de and ini < de) or (ate and ini > ate) or (salas and r["place"]["id"] not in salas):
            continue
        lista.append(r)
    limit, offset = int(q.get("limit", 20)), int(q.get("offset", 0))
    pagina = lista[offset:offset + limit]
    return {"data": pagina, "pagination": {"limit": limit, "offset": offset, "hasNext": offset + limit < len(lista)}}


@app.get("/index.php/api/v2/customer/{cid}")
async def customer(cid: int, authorization: str | None = Header(None)):
    _auth(authorization)
    if cid not in CLIENTES:
        raise HTTPException(404, "not found")
    return {"customerId": cid, "name": CLIENTES[cid] + " Ltda", "tradeName": CLIENTES[cid]}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8020)
