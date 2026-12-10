"""Simulador da API v2 do Conexa (/room/bookings e /customer/{id}) com Bearer, paginação e limite de 60/min.
Usa as mesmas reservas do simulador do gwapi, no formato da API (place{id,name})."""
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import mock_gwapi

TOKEN = "token-de-teste"
app = FastAPI()
chamadas: list[dict] = []
falhas: list[int] = []


def _ok(req: Request):
    return req.headers.get("Authorization") == f"Bearer {TOKEN}"


@app.get("/index.php/api/v2/room/bookings")
async def bookings(request: Request):
    q = dict(request.query_params)
    chamadas.append({"caminho": "bookings", **q})
    if not _ok(request):
        return JSONResponse({"message": "Unauthorized"}, status_code=401)
    if falhas:
        return JSONResponse({"message": "Too Many Requests"}, status_code=falhas.pop(0))
    if "limit" not in q:
        return JSONResponse({"message": "limit obrigatório"}, status_code=422)
    de = datetime.fromisoformat(q["bookingDateTimeFrom"]).replace(tzinfo=None)
    ate = datetime.fromisoformat(q["bookingDateTimeTo"]).replace(tzinfo=None)
    salas = {int(x) for x in q.get("roomId[]", "").split(",") if x}
    todas = []
    for r in mock_gwapi.dados["reservas"]:
        ini = datetime.fromisoformat(r["startTime"]).replace(tzinfo=None)
        if de <= ini <= ate and (not salas or r["roomId"] in salas):
            x = {k: v for k, v in r.items() if k not in ("roomId", "roomName", "customerName")}
            x["place"] = {"id": r["roomId"], "name": r["roomName"]}
            todas.append(x)
    limit, offset = min(int(q["limit"]), 100), int(q.get("offset", 0))
    pagina = todas[offset:offset + limit]
    return {"data": pagina, "pagination": {"limit": limit, "offset": offset, "hasNext": offset + limit < len(todas)}}


@app.get("/index.php/api/v2/customer/{cid}")
async def customer(cid: int, request: Request):
    chamadas.append({"caminho": f"customer/{cid}"})
    if not _ok(request):
        return JSONResponse({"message": "Unauthorized"}, status_code=401)
    if cid not in mock_gwapi.CLIENTES:
        return JSONResponse({"message": "Not found"}, status_code=404)
    return {"customerId": cid, "name": mock_gwapi.CLIENTES[cid] + " LTDA", "tradeName": mock_gwapi.CLIENTES[cid]}
