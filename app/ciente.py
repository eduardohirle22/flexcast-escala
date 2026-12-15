"""Prazo para o operador dar "Estou ciente" numa gravação confirmada para ele.

O prazo conta de quando a gravação foi confirmada para a pessoa (ou de quando a reserva mudou, se mudou
depois), dura `prazo_ciente_horas` (24 h) e nunca passa do início do turno. Passou do prazo sem ciente,
o admin vê "sem ciente no prazo" e pode trocar o operador (main.py: /api/atribuicoes/{id}/troca).
"""
from datetime import datetime, timedelta

from . import ajustes, escala
from .db import Atribuicao
from .db import agora as _agora


def agora() -> datetime:
    return _agora()


def prazo(at: Atribuicao, horas: int | None = None) -> datetime | None:
    """Até quando a pessoa precisa dar ciente; None se não há ciente pendente."""
    ag = at.agendamento
    if at.estado != "confirmada" or ag.cancelado:
        return None
    mudou = bool(escala.aviso_de(at))
    if at.ciente_em and not mudou:
        return None
    horas = ajustes.ler_int("prazo_ciente_horas") if horas is None else horas
    t = escala.turno_de(ag, at.turno or 1)
    if horas <= 0 or not t:
        return None
    base = at.ciente_pedido_em or at.criado_em
    if mudou and ag.atualizado_em and ag.atualizado_em > base:
        base = ag.atualizado_em  # a reserva mudou: o ciente é pedido de novo a partir da mudança
    return min(base + timedelta(hours=horas), t.inicio)


def estado(at: Atribuicao, quando: datetime | None = None, horas: int | None = None) -> dict:
    p = prazo(at, horas)
    quando = quando or agora()
    t = escala.turno_de(at.agendamento, at.turno or 1)
    return {"prazo": p.isoformat() if p else None,
            "atrasado": bool(p and t and p < quando < t.fim)}
