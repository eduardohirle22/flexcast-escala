"""Leitura direta da API v2 do Conexa (fonte alternativa ao gwapi, decisão registrada no ADR-006).

GET {CONEXA_BASE_URL}/room/bookings com Authorization: Bearer <CONEXA_TOKEN>
  filtros bookingDateTimeFrom/To (Y-m-d\\TH:i:sP), roomId[] (vírgula), limit ≤ 100 (obrigatório), offset
  resposta {"data": [...], "pagination": {"limit", "offset", "hasNext"}} (ou lista pura)
GET {CONEXA_BASE_URL}/customer/{id} → tradeName/name
Limite do Conexa: 60 req/min. O token fica só no ambiente do servidor; nunca em log, tela ou banco.
As linhas são normalizadas para o mesmo formato das operações do gwapi.
"""
import asyncio
import logging
from datetime import datetime

import httpx

from .config import CONEXA_BASE_URL, CONEXA_TOKEN, TZ

log = logging.getLogger("conexa.api")
LIMITE = 100
MAX_PAGINAS = 20  # 2.000 reservas — além disso tratamos como truncado


class ErroConexaApi(Exception):
    def __init__(self, status: int, mensagem: str):
        super().__init__(mensagem)
        self.status = status


def _w3c(dt: datetime) -> str:
    return dt.replace(tzinfo=TZ).isoformat(timespec="seconds")


def normalizar(r: dict) -> dict:
    lugar = r.get("place") or r.get("room") or {}
    return {
        "bookingId": r.get("bookingId") or r.get("id"),
        "roomId": r.get("roomId") or lugar.get("id"),
        "roomName": r.get("roomName") or lugar.get("name") or "",
        "customerId": r.get("customerId") or (r.get("customer") or {}).get("id"),
        "startTime": r.get("startTime"), "finalTime": r.get("finalTime"),
        "status": r.get("status") or "", "isActive": r.get("isActive", True), "notes": r.get("notes") or "",
        "visitantes": _visitantes(r.get("visitors") or r.get("guests") or r.get("visitantes")),
    }


def _visitantes(v) -> str:
    """Visitantes da reserva (lista de nomes/objetos ou texto) em uma linha; nunca e-mail/telefone soltos."""
    if not v:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, list):
        return "; ".join(str(x.get("name") or x.get("nome") or "") if isinstance(x, dict) else str(x) for x in v).strip("; ")
    return ""


class ClienteConexaApi:
    def __init__(self, base_url: str | None = None, token: str | None = None,
                 transport: httpx.AsyncBaseTransport | None = None):
        base_url, token = base_url or CONEXA_BASE_URL, token or CONEXA_TOKEN
        if not base_url or not token:
            raise ErroConexaApi(0, "Acesso direto ao Conexa não configurado (CONEXA_BASE_URL e CONEXA_TOKEN).")
        self.http = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=30, transport=transport,
                                      headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})

    async def fechar(self):
        await self.http.aclose()

    async def _get(self, caminho: str, params=None) -> dict | list:
        for tentativa in range(4):
            try:
                r = await self.http.get(caminho, params=params)
            except httpx.HTTPError as e:
                if tentativa == 3:
                    raise ErroConexaApi(0, f"Conexa inacessível ({type(e).__name__}).")
                await asyncio.sleep(2 * (tentativa + 1))
                continue
            if r.status_code == 429 or r.status_code >= 500:  # 60 req/min ou instabilidade
                await asyncio.sleep(5 * (tentativa + 1))
                continue
            if r.status_code in (401, 403):
                raise ErroConexaApi(r.status_code, f"O Conexa recusou o token ({r.status_code}). Gere um token novo "
                                                   "em Conexa → Configurações → Integrações → API e atualize CONEXA_TOKEN.")
            if r.status_code >= 400:
                raise ErroConexaApi(r.status_code, f"O Conexa respondeu {r.status_code} em {caminho}.")
            return r.json()
        raise ErroConexaApi(429, "Conexa: limite de requisições (60/min) — tente de novo em 1 minuto.")

    async def reservas(self, de: datetime, ate: datetime, salas: set[int]) -> tuple[list[dict], bool]:
        """Devolve (linhas normalizadas, truncado)."""
        out, offset = [], 0
        for _ in range(MAX_PAGINAS):
            params = {"bookingDateTimeFrom": _w3c(de), "bookingDateTimeTo": _w3c(ate), "limit": LIMITE,
                      "offset": offset}
            if salas:
                params["roomId[]"] = ",".join(str(s) for s in sorted(salas))
            dados = await self._get("/room/bookings", params)
            lista, pag = (dados, {}) if isinstance(dados, list) else (dados.get("data") or [], dados.get("pagination") or {})
            out.extend(normalizar(x) for x in lista)
            if not lista or not pag.get("hasNext"):
                return out, False
            offset += len(lista)
        return out, True

    async def nome_cliente(self, cliente_id: int) -> str:
        d = await self._get(f"/customer/{cliente_id}")
        d = d.get("data", d) if isinstance(d, dict) else {}
        return str(d.get("tradeName") or d.get("name") or d.get("firstName") or "").strip()
