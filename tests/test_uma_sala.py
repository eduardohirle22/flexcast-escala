"""Ninguém opera duas salas ao mesmo tempo: nem na divisão automática, nem escalando à mão."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, ids  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, conexa, escala  # noqa: E402
from app.db import Agendamento, DisponibilidadeSemanal, Excecao, Usuario, criar_tabelas, sessao  # noqa: E402

SEG = date(2027, 7, 5)  # segunda-feira


@pytest.fixture(scope="module", autouse=True)
def _base():
    criar_tabelas()
    ajustes.gravar({"turno_max_horas": "0", "teto_horas_dia": "0"})
    with sessao() as s:
        if not s.query(Usuario).filter_by(nome="Sala Op").first():
            u = Usuario(sub="sala:op", nome="Sala Op", papel="operador", nivel=3)
            s.add(u)
            s.flush()
            s.add(DisponibilidadeSemanal(usuario_id=u.id, dia_semana=0, inicio="07:00", fim="23:00"))
        for u in s.query(Usuario).all():  # neste dia só o Sala Op trabalha
            if u.nome != "Sala Op":
                s.add(Excecao(usuario_id=u.id, data=SEG.isoformat(), disponivel=False, motivo="teste"))
    d = SEG.isoformat()

    def r(bid, sala, ini, fim):
        return {"bookingId": bid, "roomId": sala, "roomName": f"Sala {sala}", "customerId": 1, "customerName": "Uma",
                "notes": "TIPO: Gravação", "status": "paid", "isActive": True,
                "startTime": f"{d}T{ini}:00-03:00", "finalTime": f"{d}T{fim}:00-03:00"}
    # A 10–12 e B 11–13 se sobrepõem (salas diferentes); C 12–14 só encosta em A pela preparação
    conexa._gravar([r(99101, 2138, "10:00", "12:00"), r(99102, 2139, "11:00", "13:00"),
                    r(99103, 2140, "12:00", "14:00")], {}, None, None, marcar_sumidas=False)


def _ag(bid):
    with sessao() as s:
        return s.query(Agendamento).filter_by(conexa_id=bid).one().id


def _quem(bid):
    with sessao() as s:
        return sorted(at.operador.nome for at in s.query(Agendamento).filter_by(conexa_id=bid).one().atribuicoes)


def _escalar(chefe, bid, uid, estado="confirmada"):
    return chefe.put(f"/api/agendamentos/{_ag(bid)}/operadores", json={"operador_ids": [uid], "estado": estado})


def _limpar(chefe):
    for bid in (99101, 99102, 99103):
        chefe.put(f"/api/agendamentos/{_ag(bid)}/operadores", json={"operador_ids": []})


def test_divisao_automatica_nao_poe_em_duas_salas(chefe):
    _limpar(chefe)
    escala.distribuir_dia(SEG, refazer_sugestoes=True)
    assert _quem(99101) == ["Sala Op"]
    assert _quem(99102) == []  # o único operador do dia já está na outra sala
    _limpar(chefe)


def test_escalar_a_mao_em_duas_salas_e_bloqueado(chefe):
    uid = ids()["Sala Op"]
    _limpar(chefe)
    assert _escalar(chefe, 99101, uid).status_code == 200
    r = _escalar(chefe, 99102, uid)
    assert r.status_code == 409, r.text
    assert "duas salas" in r.json()["detail"] and "Sala 2138" in r.json()["detail"]
    assert _quem(99102) == []
    _limpar(chefe)


def test_sugestao_tambem_conta(chefe):
    uid = ids()["Sala Op"]
    _limpar(chefe)
    assert _escalar(chefe, 99101, uid, estado="sugerida").status_code == 200
    assert _escalar(chefe, 99102, uid).status_code == 409
    _limpar(chefe)


def test_so_a_preparacao_encostando_continua_permitido(chefe):
    uid = ids()["Sala Op"]
    _limpar(chefe)
    assert _escalar(chefe, 99101, uid).status_code == 200
    assert _escalar(chefe, 99103, uid).status_code == 200  # 12–14 depois de 10–12: o admin confirmou na tela
    assert _quem(99103) == ["Sala Op"]
    _limpar(chefe)


def test_agenda_marca_o_candidato_como_bloqueado(chefe):
    uid = ids()["Sala Op"]
    _limpar(chefe)
    _escalar(chefe, 99101, uid)
    ags = {a["conexa_id"]: a for a in chefe.get(f"/api/agenda?data={SEG}").json()["agendamentos"]}
    b = next(c for c in ags[99102]["candidatos"] if c["id"] == uid)
    c = next(c for c in ags[99103]["candidatos"] if c["id"] == uid)
    assert b["apto"] is False and b["bloqueado"] is True and "Sala 2138" in b["motivo"]
    assert c["apto"] is False and c["bloqueado"] is False  # só preparação: pode forçar com confirmação
    _limpar(chefe)


def test_mesma_sala_nao_conta_como_duas(chefe):
    """Duas reservas sobrepostas na MESMA sala (ex.: duplicada no Conexa) não são operar duas salas."""
    d = SEG.isoformat()
    conexa._gravar([{"bookingId": 99104, "roomId": 2138, "roomName": "Sala 2138", "customerId": 1,
                     "customerName": "Uma", "notes": "TIPO: Gravação", "status": "paid", "isActive": True,
                     "startTime": f"{d}T10:30:00-03:00", "finalTime": f"{d}T11:30:00-03:00"}],
                   {}, None, None, marcar_sumidas=False)
    uid = ids()["Sala Op"]
    _limpar(chefe)
    assert _escalar(chefe, 99101, uid).status_code == 200
    assert _escalar(chefe, 99104, uid).status_code == 200
    chefe.put(f"/api/agendamentos/{_ag(99104)}/operadores", json={"operador_ids": []})
    _limpar(chefe)
