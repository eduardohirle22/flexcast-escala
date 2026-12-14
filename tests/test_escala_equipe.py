"""Escala da equipe: o admin vê as gravações de todas as pessoas num período (e filtra por pessoa)."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, entrar, ids  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, conexa  # noqa: E402
from app.db import Agendamento, criar_tabelas, sessao  # noqa: E402

QUA = date(2027, 5, 5)  # quarta


@pytest.fixture(scope="module", autouse=True)
def _tabelas():
    criar_tabelas()
    ajustes.gravar({"turno_max_horas": "0", "teto_horas_dia": "0"})


def _r(bid, ini, fim, status="paid", cliente="Cliente Equipe"):
    d = QUA.isoformat()
    return {"bookingId": bid, "roomId": 2150, "roomName": "Sala Equipe", "customerId": 1, "customerName": cliente,
            "notes": "TIPO: Gravação", "status": status, "isActive": True,
            "startTime": f"{d}T{ini}:00-03:00", "finalTime": f"{d}T{fim}:00-03:00"}


def _gravar(*rows):
    conexa._gravar(list(rows), {}, None, None, marcar_sumidas=False)


def _escalar(chefe, conexa_id, nome, estado="confirmada"):
    with sessao() as s:
        aid = s.query(Agendamento).filter_by(conexa_id=conexa_id).one().id
    r = chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()[nome]], "estado": estado})
    assert r.status_code == 200, r.text
    return aid


@pytest.fixture(scope="module")
def semana(chefe):
    for nome in ("ana", "caio"):
        entrar(nome)  # o primeiro login cria a pessoa
    _gravar(_r(97001, "09:00", "11:00", cliente="Cliente Um"), _r(97002, "13:00", "14:30", cliente="Cliente Dois"),
            _r(97003, "15:00", "16:00", cliente="Cliente Sug"), _r(97004, "17:00", "18:00", cliente="Cliente Livre"))
    _escalar(chefe, 97001, "Caio")
    _escalar(chefe, 97002, "Caio")
    _escalar(chefe, 97003, "Ana", estado="sugerida")
    return chefe


def _pessoa(dados, nome):
    return next(p for p in dados["pessoas"] if p["nome"] == nome)


def test_admin_ve_a_escala_de_cada_pessoa(semana):
    d = semana.get(f"/api/escala-equipe?inicio={QUA}&dias=1").json()
    caio = _pessoa(d, "Caio")
    assert [i["cliente"] for i in caio["itens"]] == ["Cliente Um", "Cliente Dois"]
    assert caio["minutos"] == 210  # 2h + 1h30, só confirmadas
    assert all(i["estado"] == "confirmada" for i in caio["itens"])
    ana = _pessoa(d, "Ana")
    assert [(i["cliente"], i["estado"]) for i in ana["itens"]] == [("Cliente Sug", "sugerida")]
    assert ana["minutos"] == 0


def test_reserva_sem_ninguem_aparece_em_sem_operador(semana):
    d = semana.get(f"/api/escala-equipe?inicio={QUA}&dias=1").json()
    assert "Cliente Livre" in [x["cliente"] for x in d["sem_operador"]]
    assert "Cliente Um" not in [x["cliente"] for x in d["sem_operador"]]


def test_filtro_por_pessoa(semana):
    d = semana.get(f"/api/escala-equipe?inicio={QUA}&dias=1&pessoa={ids()['Caio']}").json()
    assert [p["nome"] for p in d["pessoas"]] == ["Caio"]


def test_cancelada_aparece_riscada_e_nao_conta_horas(semana):
    _gravar(_r(97002, "13:00", "14:30", status="cancelled", cliente="Cliente Dois"))
    d = semana.get(f"/api/escala-equipe?inicio={QUA}&dias=1").json()
    caio = _pessoa(d, "Caio")
    dois = next(i for i in caio["itens"] if i["cliente"] == "Cliente Dois")
    assert dois["cancelado"] is True
    assert caio["minutos"] == 120


def test_operador_nao_ve_a_escala_da_equipe(semana):
    assert entrar("ana").get(f"/api/escala-equipe?inicio={QUA}").status_code == 403


def test_periodo_invalido(semana):
    assert semana.get("/api/escala-equipe?inicio=2027-99-01").status_code == 400
    assert semana.get(f"/api/escala-equipe?inicio={QUA}&dias=0").status_code == 400
    assert semana.get(f"/api/escala-equipe?inicio={QUA}&dias=400").status_code == 400
