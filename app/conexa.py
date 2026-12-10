"""Leitura das reservas de estúdio no Conexa (API v2) e sincronização com o banco.

API: GET {base}/room/bookings com Authorization: Bearer <token>.
Filtros: bookingDateTimeFrom/To (formato Y-m-d\\TH:i:sP), roomId[] (vírgula), limit ≤ 100, offset.
Resposta: {"data": [...], "pagination": {"limit", "offset", "hasNext"}}.
Reserva: bookingId, place{id,name}, customerId, startTime, finalTime, status, isActive, notes.
"""
import asyncio
import logging
import re
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select

from . import ajustes
from .config import TZ
from .db import Agendamento, Cliente, Historico, agora, sessao

log = logging.getLogger("conexa")

STATUS_CANCELADO = {"cancelled", "billedCancelled"}
estado = {"ultima_sync": None, "ultimo_erro": "", "ultima_qtd": 0, "rodando": False}
TRANSPORTE_TESTE: httpx.AsyncBaseTransport | None = None  # os testes apontam para o simulador


class ErroConexa(Exception):
    pass


def _w3c(dt: datetime) -> str:
    return dt.replace(tzinfo=TZ).isoformat(timespec="seconds")


def _local(valor: str) -> datetime:
    dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(TZ).replace(tzinfo=None)
    return dt


def ler_observacoes(notes: str) -> dict:
    """As reservas trazem 'TIPO: Live', 'PESSOAS: 02 presenciais' etc. nas observações."""
    out = {}
    for chave, campo in (("TIPO", "tipo"), ("PESSOAS", "pessoas")):
        m = re.search(rf"^\s*{chave}\s*:\s*(.+?)\s*$", notes or "", re.IGNORECASE | re.MULTILINE)
        if m:
            out[campo] = m.group(1)[:120]
    return out


def nivel_para_tipo(tipo: str, sala: str = "") -> int:
    regras = ajustes.ler_json("niveis_por_tipo")
    texto = f"{tipo} {sala}".lower()
    nivel = 1
    for palavra, n in regras.items():
        if palavra.lower() in texto:
            nivel = max(nivel, int(n))
    return nivel


class ClienteConexa:
    def __init__(self, base_url: str, token: str, transport: httpx.AsyncBaseTransport | None = None):
        if not base_url or not token:
            raise ErroConexa("Configure o endereço da API e o token do Conexa em Configurações.")
        self.http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), timeout=30, transport=transport,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})

    async def fechar(self):
        await self.http.aclose()

    async def _get(self, caminho: str, params=None) -> dict:
        for tentativa in range(4):
            r = await self.http.get(caminho, params=params)
            if r.status_code == 429:  # limite de 60 req/min
                await asyncio.sleep(5 * (tentativa + 1))
                continue
            if r.status_code in (401, 403):
                raise ErroConexa(f"O Conexa recusou o acesso ({r.status_code}). Confira o token e se a "
                                 f"conta tem acesso aos endpoints de reserva. {r.text[:200]}")
            if r.status_code >= 400:
                raise ErroConexa(f"Conexa respondeu {r.status_code} em {caminho}: {r.text[:300]}")
            return r.json()
        raise ErroConexa("Conexa: limite de requisições atingido, tente de novo em 1 minuto.")

    async def reservas(self, de: datetime, ate: datetime, salas: list[int]) -> list[dict]:
        out, offset = [], 0
        while True:
            params = {"bookingDateTimeFrom": _w3c(de), "bookingDateTimeTo": _w3c(ate),
                      "limit": 100, "offset": offset}
            if salas:
                params["roomId[]"] = ",".join(str(s) for s in salas)
            dados = await self._get("/room/bookings", params)
            if isinstance(dados, list):
                lista, pag = dados, {}
            else:
                lista, pag = dados.get("data") or [], dados.get("pagination") or {}
            out.extend(lista)
            if not pag.get("hasNext") or not lista:
                return out
            offset += len(lista)

    async def nome_cliente(self, cliente_id: int) -> str:
        d = await self._get(f"/customer/{cliente_id}")
        d = d.get("data", d) if isinstance(d, dict) else {}
        return (d.get("tradeName") or d.get("name") or d.get("firstName") or "").strip()


async def _nomes_clientes(cli: ClienteConexa, ids: set[int]) -> dict[int, str]:
    limite = agora() - timedelta(days=7)
    with sessao() as s:
        cache = {c.id: c for c in s.scalars(select(Cliente).where(Cliente.id.in_(ids)))}
    nomes = {i: c.nome for i, c in cache.items() if c.nome}
    for i in ids:
        if i in cache and cache[i].atualizado_em > limite and cache[i].nome:
            continue
        try:
            nome = await cli.nome_cliente(i)
        except (ErroConexa, httpx.HTTPError) as e:
            log.warning("cliente %s: %s", i, e)
            continue
        nomes[i] = nome
        with sessao() as s:
            c = s.get(Cliente, i)
            if c:
                c.nome, c.atualizado_em = nome, agora()
            else:
                s.add(Cliente(id=i, nome=nome))
    return nomes


async def sincronizar(transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """Puxa as reservas de hoje até hoje + N dias e atualiza o banco. Devolve um resumo."""
    if estado["rodando"]:
        return {"ok": False, "erro": "Sincronização já em andamento."}
    estado["rodando"] = True
    try:
        salas = [int(x) for x in re.findall(r"\d+", ajustes.ler("conexa_salas"))]
        hoje = agora().replace(hour=0, minute=0, second=0)
        de, ate = hoje, hoje + timedelta(days=ajustes.ler_int("sync_dias"), hours=23, minutes=59, seconds=59)
        cli = ClienteConexa(ajustes.ler("conexa_base_url"), ajustes.ler("conexa_token"),
                            transport or TRANSPORTE_TESTE)
        try:
            reservas = await cli.reservas(de, ate, salas)
            reservas = [r for r in reservas if not salas or int((r.get("place") or {}).get("id") or 0) in salas]
            nomes = await _nomes_clientes(cli, {int(r["customerId"]) for r in reservas if r.get("customerId")})
        finally:
            await cli.fechar()
        resumo = _gravar(reservas, nomes, de)
        estado.update(ultima_sync=agora().isoformat(), ultimo_erro="", ultima_qtd=len(reservas))
        return {"ok": True, **resumo}
    except (ErroConexa, httpx.HTTPError) as e:
        estado["ultimo_erro"] = str(e)
        log.error("sincronização: %s", e)
        return {"ok": False, "erro": str(e)}
    finally:
        estado["rodando"] = False


def _gravar(reservas: list[dict], nomes: dict[int, str], de: datetime) -> dict:
    novos = alterados = cancelados = 0
    vistos = set()
    with sessao() as s:
        for r in reservas:
            cid = int(r.get("bookingId") or r.get("id"))
            vistos.add(cid)
            place = r.get("place") or {}
            obs = r.get("notes") or ""
            extra = ler_observacoes(obs)
            cancel = (r.get("isActive") is False) or (r.get("status") in STATUS_CANCELADO)
            campos = dict(
                sala_id=place.get("id"), sala_nome=place.get("name") or "",
                cliente_id=r.get("customerId"),
                cliente_nome=nomes.get(int(r.get("customerId") or 0), ""),
                inicio=_local(r["startTime"]), fim=_local(r["finalTime"]),
                status_conexa=r.get("status") or "", cancelado=cancel, observacoes=obs,
                tipo=extra.get("tipo", ""), pessoas=extra.get("pessoas", ""))
            a = s.scalar(select(Agendamento).where(Agendamento.conexa_id == cid))
            if not a:
                a = Agendamento(origem="conexa", conexa_id=cid, **campos)
                a.nivel_exigido = nivel_para_tipo(a.tipo, a.sala_nome)
                s.add(a)
                if not cancel:
                    novos += 1
                continue
            mudou_horario = (a.inicio, a.fim) != (campos["inicio"], campos["fim"])
            if cancel and not a.cancelado:
                cancelados += 1
                s.add(Historico(texto=f"Conexa cancelou {a.sala_nome} {a.inicio:%d/%m %H:%M} ({a.cliente_nome})"))
            if mudou_horario:
                alterados += 1
                s.add(Historico(texto=f"Conexa mudou o horário de {a.sala_nome} ({a.cliente_nome}): "
                                     f"{a.inicio:%d/%m %H:%M} → {campos['inicio']:%d/%m %H:%M}"))
            if not campos["cliente_nome"]:
                campos.pop("cliente_nome")
            for k, v in campos.items():
                setattr(a, k, v)
            if not a.nivel_manual:
                a.nivel_exigido = nivel_para_tipo(a.tipo, a.sala_nome)
        # reservas que sumiram do Conexa dentro da janela consultada
        for a in s.scalars(select(Agendamento).where(
                Agendamento.origem == "conexa", Agendamento.inicio >= de, Agendamento.cancelado.is_(False))):
            if a.conexa_id not in vistos:
                a.cancelado, a.status_conexa = True, "removida"
                cancelados += 1
                s.add(Historico(texto=f"Reserva {a.conexa_id} sumiu do Conexa — marcada como cancelada"))
    return {"novos": novos, "alterados": alterados, "cancelados": cancelados, "total": len(reservas)}
