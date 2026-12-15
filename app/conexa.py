"""Reservas dos estúdios no Conexa — lidas pelo gwapi (padrão) ou direto da API v2 (CONEXA_FONTE=api, ADR-006).

Operações nomeadas (modeladas pelo operador do gwapi; ver docs/solicitacao-gwapi.md):
- GWAPI_OP_RESERVAS  params {"de": "AAAA-MM-DD", "ate": "AAAA-MM-DD"} → linhas
  {bookingId, roomId, roomName, customerId, startTime, finalTime, status, isActive, notes}.
  As salas ficam fixadas no grant (constraints), não no parâmetro.
- GWAPI_OP_CLIENTE   params {"customerId": int} → linha {customerId, name}.
A descrição da reserva é guardada inteira (com contatos) para o operador escalado e os chefes (ADR-008);
nada dela vai para logs ou histórico.
"""
import asyncio
import logging
import re
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select

from . import ajustes
from .config import (CONEXA_FONTE, GWAPI_MAX_ROWS, GWAPI_OP_CLIENTE, GWAPI_OP_CLIENTE_VERSAO, GWAPI_OP_RESERVAS,
                     GWAPI_OP_RESERVAS_VERSAO, TZ)
from .db import Agendamento, Cliente, Historico, agora, sessao
from .conexa_api import ClienteConexaApi, ErroConexaApi
from .gwapi import ClienteGwapi, ErroGwapi

log = logging.getLogger("conexa")

STATUS_CANCELADO = {"cancelled", "billedCancelled"}
estado = {"ultima_sync": None, "ultimo_erro": "", "ultimo_aviso": "", "ultima_qtd": 0, "rodando": False,
          "ultimo_request_id": ""}
TRANSPORTE_TESTE: httpx.AsyncBaseTransport | None = None  # os testes apontam para o simulador do gwapi



def _sem_acento(texto: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", texto or "") if not unicodedata.combining(c)).lower()


def classificar_sem_operador(notes: str) -> str:
    """'espaco' (só aluguel da sala), 'bloqueio' (ausência da equipe) ou '' (gravação com operador)."""
    texto = _sem_acento(notes)
    for motivo, chave in (("bloqueio", "palavras_bloqueio"), ("espaco", "palavras_so_espaco")):
        palavras = (_sem_acento(x).strip() for x in ajustes.ler(chave).split(","))
        # palavra inteira: "isso o espaço" não é "só o espaço"
        if any(p and re.search(rf"(?<!\w){re.escape(p)}(?!\w)", texto) for p in palavras):
            return motivo
    return ""



def _local(valor: str) -> datetime:
    dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(TZ).replace(tzinfo=None)
    return dt


def _bool(v) -> bool:
    return v if isinstance(v, bool) else str(v).lower() in ("1", "true", "t", "sim")


_ROTULO = re.compile(r"^\s*([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ ]{0,29}?)\s*:\s*(?!//)(.*)$")


def partes_descricao(notes: str) -> list[tuple[str, str]]:
    """Descrição da reserva em pares (rótulo, valor): 'BRIEFING: ...' vira ('BRIEFING', '...'); texto solto, ('', texto)."""
    out = []
    for linha in (notes or "").splitlines():
        if not linha.strip():
            continue
        m = _ROTULO.match(linha)
        out.append((m.group(1).strip(), m.group(2).strip()) if m else ("", linha.strip()))
    return out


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


async def _nomes_clientes(gw, ids: set[int]) -> dict[int, str]:
    limite = agora() - timedelta(days=7)
    with sessao() as s:
        cache = {c.id: c for c in s.scalars(select(Cliente).where(Cliente.id.in_(ids)))}
    nomes = {i: c.nome for i, c in cache.items() if c.nome}
    for i in sorted(ids):
        if i in cache and cache[i].atualizado_em > limite and cache[i].nome:
            continue
        try:
            if isinstance(gw, ClienteConexaApi):
                nome = await gw.nome_cliente(i)
            else:
                r = await gw.invocar(GWAPI_OP_CLIENTE, {"customerId": i}, GWAPI_OP_CLIENTE_VERSAO)
                nome = str((r.rows[0] if r.rows else {}).get("name") or "").strip()
        except (ErroGwapi, ErroConexaApi) as e:
            log.warning("nome do cliente %s indisponível: %s", i, e)
            if e.status in (401, 403, 404):
                break  # erro de contrato: não adianta insistir nos outros
            continue
        nomes[i] = nome
        with sessao() as s:
            c = s.get(Cliente, i)
            if c:
                c.nome, c.atualizado_em = nome, agora()
            else:
                s.add(Cliente(id=i, nome=nome))
    return nomes


async def sincronizar(transport: httpx.AsyncBaseTransport | None = None, esperar: bool = False) -> dict:
    """Lê as reservas de hoje até hoje + N dias (gwapi ou API direta) e atualiza o banco. Devolve um resumo.
    esperar=True (botão do admin): se outra leitura estiver em andamento, espera ela terminar e lê de novo."""
    if CONEXA_FONTE == "nenhuma":
        return {"ok": False, "erro": "Leitura do Conexa desligada neste servidor (CONEXA_FONTE=nenhuma). "
                                     "Quando a chave do gwapi ou o token sair, troque no .env e faça novo deploy."}
    if esperar:
        for _ in range(600):  # até 2 min (cada leitura tem timeout próprio)
            if not estado["rodando"]:
                break
            await asyncio.sleep(0.2)
    if estado["rodando"]:
        return {"ok": False, "erro": "Sincronização já em andamento."}
    estado["rodando"] = True
    try:
        salas = {int(x) for x in re.findall(r"\d+", ajustes.ler("conexa_salas"))}
        hoje = agora().replace(hour=0, minute=0, second=0)
        ate = hoje + timedelta(days=ajustes.ler_int("sync_dias"))
        if CONEXA_FONTE == "api":
            cli = ClienteConexaApi(transport=transport or TRANSPORTE_TESTE)
            try:
                linhas, truncado = await cli.reservas(hoje, ate.replace(hour=23, minute=59), salas)
                reservas = [x for x in linhas if not salas or int(x.get("roomId") or 0) in salas]
                nomes = await _nomes_clientes(cli, {int(x["customerId"]) for x in reservas if x.get("customerId")})
            finally:
                await cli.fechar()
            estado["ultimo_request_id"] = ""
            aviso = ("Mais de 2.000 reservas no período — a lista pode estar incompleta; "
                     "reduza os dias à frente.") if truncado else ""
        else:
            gw = ClienteGwapi(transport=transport or TRANSPORTE_TESTE)
            try:
                r = await gw.invocar(GWAPI_OP_RESERVAS, {"de": hoje.date().isoformat(), "ate": ate.date().isoformat()},
                                     GWAPI_OP_RESERVAS_VERSAO)
                estado["ultimo_request_id"] = r.request_id
                reservas = [x for x in r.rows if not salas or int(x.get("roomId") or 0) in salas]
                # se a operação já traz customerName (JOIN no SQL), não precisa da segunda chamada
                nomes = await _nomes_clientes(gw, {int(x["customerId"]) for x in reservas
                                                   if x.get("customerId") and not x.get("customerName")})
            finally:
                await gw.fechar()
            # maxRows corta sem avisar (§5.2): com o teto atingido, a lista pode estar incompleta
            truncado = r.row_count >= GWAPI_MAX_ROWS
            aviso = (f"O gwapi devolveu {r.row_count} linhas (teto maxRows) — a lista pode estar incompleta; "
                     f"reduza os dias à frente ou renegocie o maxRows.") if truncado else ""
        resumo = _gravar(reservas, nomes, hoje, ate + timedelta(days=1), marcar_sumidas=not truncado)
        estado.update(ultima_sync=agora().isoformat(), ultimo_erro="", ultimo_aviso=aviso,
                      ultima_qtd=len(reservas))
        return {"ok": True, "aviso": aviso, **resumo}
    except (ErroGwapi, ErroConexaApi) as e:
        rid = getattr(e, "request_id", "")
        estado["ultimo_erro"] = str(e) + (f" · request-id {rid}" if rid else "")
        log.error("sincronização: %s", estado["ultimo_erro"])
        return {"ok": False, "erro": estado["ultimo_erro"]}
    finally:
        estado["rodando"] = False


def _gravar(reservas: list[dict], nomes: dict[int, str], de: datetime, ate: datetime, marcar_sumidas=True) -> dict:
    novos = alterados = cancelados = 0
    vistos = set()
    with sessao() as s:
        for r in reservas:
            cid = int(r.get("bookingId") or r.get("id"))
            vistos.add(cid)
            notes = r.get("notes") or ""
            extra = ler_observacoes(notes)
            cancel = (not _bool(r.get("isActive", True))) or (r.get("status") in STATUS_CANCELADO)
            campos = dict(
                sala_id=int(r["roomId"]) if r.get("roomId") else None, sala_nome=r.get("roomName") or "",
                cliente_id=r.get("customerId"),
                cliente_nome=(r.get("customerName") or nomes.get(int(r.get("customerId") or 0), "")).strip(),
                inicio=_local(r["startTime"]), fim=_local(r["finalTime"]),
                status_conexa=r.get("status") or "", cancelado=cancel, observacoes=notes,
                visitantes=(r.get("visitantes") or "")[:2000],
                tipo=extra.get("tipo", "")[:80], pessoas=extra.get("pessoas", "")[:120],  # tamanhos das colunas
                sem_operador_motivo=classificar_sem_operador(notes))
            a = s.scalar(select(Agendamento).where(Agendamento.conexa_id == cid))
            if not a:
                a = Agendamento(origem="conexa", conexa_id=cid, **campos)
                a.nivel_exigido = nivel_para_tipo(a.tipo, a.sala_nome)
                s.add(a)
                if not cancel:
                    novos += 1
                continue
            from .escala import podar_turnos
            mudou_horario = (a.inicio, a.fim) != (campos["inicio"], campos["fim"])
            if cancel and not a.cancelado:
                cancelados += 1
                s.add(Historico(texto=f"Conexa cancelou {a.sala_nome} {a.inicio:%d/%m %H:%M} ({a.cliente_nome})"))
            if mudou_horario:
                alterados += 1
                s.add(Historico(texto=f"Conexa mudou o horário de {a.sala_nome} ({a.cliente_nome}): "
                                     f"{a.inicio:%d/%m %H:%M} → {campos['inicio']:%d/%m %H:%M}"))
            nome_cli = campos["cliente_nome"] or a.cliente_nome
            outra_mudanca = False
            # muda de estúdio = muda o roomId (renomear a sala no Conexa não conta)
            if not cancel and a.sala_id and campos["sala_id"] and a.sala_id != campos["sala_id"]:
                outra_mudanca = True
                s.add(Historico(texto=f"Conexa mudou o estúdio de {a.inicio:%d/%m %H:%M} ({nome_cli}): "
                                     f"{a.sala_nome} → {campos['sala_nome']}"))
            if not cancel and (a.observacoes or "") != notes:
                outra_mudanca = True
                # só registra que mudou: a descrição pode ter contatos do cliente
                s.add(Historico(texto=f"Conexa mudou a descrição de {campos['sala_nome'] or a.sala_nome} "
                                     f"{campos['inicio']:%d/%m %H:%M} ({nome_cli})"))
            if outra_mudanca and not mudou_horario:
                alterados += 1
            if not campos["cliente_nome"]:
                campos.pop("cliente_nome")
            for k, v in campos.items():
                setattr(a, k, v)
            podar_turnos(s, a)  # horário mudou ou virou "só espaço": tira quem não vale mais
            if not a.nivel_manual:
                a.nivel_exigido = nivel_para_tipo(a.tipo, a.sala_nome)
        if marcar_sumidas:
            for a in s.scalars(select(Agendamento).where(
                    Agendamento.origem == "conexa", Agendamento.inicio >= de, Agendamento.inicio < ate,
                    Agendamento.cancelado.is_(False))):
                if a.conexa_id not in vistos:
                    a.cancelado, a.status_conexa = True, "removida"
                    cancelados += 1
                    s.add(Historico(texto=f"Reserva {a.conexa_id} sumiu do Conexa — marcada como cancelada"))
    return {"novos": novos, "alterados": alterados, "cancelados": cancelados, "total": len(reservas)}
