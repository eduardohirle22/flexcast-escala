"""Checklist do trabalho em cada gravação: itens marcados (quem/quando), links do material e conclusão.

Status para os admins: a_fazer · andamento · pendente (a gravação acabou e não foi concluída) ·
atrasada (passou o dia seguinte ao fim) · concluida · nao_se_aplica (cancelada, só espaço, bloqueio)."""
import json
from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import ajustes, escala
from .db import Agendamento, Checklist, Historico, Usuario
from .db import agora as _agora

LINK_MAX = 500


class ListaMudou(ValueError):
    """O item que a pessoa viu não é mais o desse número (a lista mudou antes da 1ª marcação)."""


def agora() -> datetime:
    return _agora()


def aplica(ag: Agendamento) -> bool:
    return not ag.cancelado and escala.necessarios(ag) > 0


def _itens(ck: Checklist | None) -> list[str]:
    return json.loads(ck.itens) if ck else list(ajustes.ler_json("checklist_itens") or [])


def _marcas(ck: Checklist | None) -> dict:
    return json.loads(ck.marcas or "{}") if ck else {}


def status(ag: Agendamento, ck: Checklist | None, quando: datetime | None = None) -> dict:
    if not aplica(ag):
        return {"estado": "nao_se_aplica", "feitos": 0, "total": 0}
    quando = quando or agora()
    itens, marcas = _itens(ck), _marcas(ck)
    feitos = sum(1 for i in range(len(itens)) if str(i) in marcas)
    if ck and ck.concluido_em:
        estado = "concluida"
    elif quando < ag.fim:
        estado = "andamento" if feitos else "a_fazer"
    elif quando >= datetime.combine(ag.fim.date() + timedelta(days=2), time.min):
        estado = "atrasada"
    else:
        estado = "pendente"
    return {"estado": estado, "feitos": feitos, "total": len(itens)}


def detalhe(ag: Agendamento, ck: Checklist | None) -> dict:
    """Status + itens com quem marcou + links (só para admins e o operador escalado)."""
    marcas = _marcas(ck)
    itens = [{"texto": t, "marcado": str(i) in marcas, "por": marcas.get(str(i), {}).get("por", ""),
              "em": marcas.get(str(i), {}).get("em", "")} for i, t in enumerate(_itens(ck))]
    return {**status(ag, ck), "itens": itens,
            "link_storage": ck.link_storage if ck else "", "link_drive": ck.link_drive if ck else "",
            "concluido_em": ck.concluido_em.isoformat() if ck and ck.concluido_em else None,
            "concluido_por": ck.concluido_por if ck else ""}


def _travado(s, ag_id: int) -> Checklist | None:
    # trava a linha e relê do banco: dois operadores marcando juntos não apagam a marca um do outro
    q = (select(Checklist).where(Checklist.agendamento_id == ag_id).with_for_update()
         .execution_options(populate_existing=True))
    return s.scalars(q).first()


def obter(s, ag: Agendamento) -> Checklist:
    """O checklist da gravação (travado para alterar); na primeira vez copia os itens de Configurações."""
    ck = _travado(s, ag.id)
    if ck is None:
        try:
            with s.begin_nested():  # outro operador pode criar no mesmo instante
                ck = Checklist(agendamento_id=ag.id, itens=json.dumps(_itens(None), ensure_ascii=False),
                               marcas="{}")
                s.add(ck)
                s.flush()
        except IntegrityError:
            ck = _travado(s, ag.id)
    s.expire(ag, ["checklist"])
    return ck


def _editavel(s, ag: Agendamento) -> Checklist:
    if not aplica(ag):
        raise ValueError("Esta gravação não tem checklist (cancelada, só espaço ou bloqueio).")
    ck = obter(s, ag)
    if ck.concluido_em:
        raise ValueError("Checklist já concluído. Peça a um admin para reabrir.")
    return ck


def marcar(s, ag: Agendamento, indice: int, marcado: bool, u: Usuario, texto: str | None = None):
    ck = _editavel(s, ag)
    itens = _itens(ck)
    if not 0 <= indice < len(itens):
        raise ValueError("Item do checklist não existe.")
    if texto is not None and itens[indice] != texto:
        raise ListaMudou("A lista do checklist mudou. Recarregue a página e marque de novo.")
    marcas = _marcas(ck)
    if marcado:
        marcas[str(indice)] = {"por": u.nome, "por_id": u.id, "em": agora().isoformat(timespec="minutes")}
    else:
        marcas.pop(str(indice), None)
    ck.marcas = json.dumps(marcas, ensure_ascii=False)


def _link(valor: str, nome: str) -> str:
    valor = (valor or "").strip()
    if valor and (not valor.lower().startswith(("http://", "https://")) or len(valor) > LINK_MAX
                  or any(c.isspace() for c in valor)):
        raise ValueError(f"Link do {nome} inválido: use o endereço completo (https://…).")
    return valor


def links(s, ag: Agendamento, storage: str, drive: str):
    ck = _editavel(s, ag)
    ck.link_storage, ck.link_drive = _link(storage, "storage"), _link(drive, "Drive")


def _rotulo(ag: Agendamento) -> str:
    return f"{ag.sala_nome} {ag.inicio:%d/%m %H:%M}"


def concluir(s, ag: Agendamento, u: Usuario):
    ck = _editavel(s, ag)
    st = status(ag, ck)
    if st["feitos"] < st["total"]:
        raise ValueError(f"Faltam {st['total'] - st['feitos']} item(ns) do checklist.")
    if not ck.link_storage or not ck.link_drive:
        raise ValueError("Preencha o link do storage e o link do Drive antes de concluir.")
    ck.concluido_em, ck.concluido_por = agora(), u.nome
    s.add(Historico(usuario_id=u.id, texto=f"{u.nome} concluiu o checklist de {_rotulo(ag)}"))


def reabrir(s, ag: Agendamento, u: Usuario):
    ck = obter(s, ag)
    ck.concluido_em, ck.concluido_por = None, ""
    s.add(Historico(usuario_id=u.id, texto=f"{u.nome} reabriu o checklist de {_rotulo(ag)}"))
