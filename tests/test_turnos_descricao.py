"""Reservas sem operador ("só espaço" e bloqueio de ausência), revezamento em turnos e descrição completa
para quem está na gravação. Usa um dia de 2027 só deste arquivo para não esbarrar nos outros testes."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, entrar, ids  # noqa: E402,F401  (mesmo ambiente: banco temporário, mocks, fixture)

from app import conexa, escala  # noqa: E402
import pytest  # noqa: E402

from app.db import Agendamento, Usuario, criar_tabelas, sessao  # noqa: E402

DIA = date(2027, 3, 1)  # segunda-feira


@pytest.fixture(scope="module", autouse=True)
def _tabelas():
    criar_tabelas()
    with sessao() as s:  # equipe própria deste arquivo (seg–sex 07:30–22:30, nível 3)
        for nome in ("Turno Um", "Turno Dois", "Turno Tres"):
            if not s.query(Usuario).filter_by(nome=nome).first():
                u = Usuario(sub=f"t:{nome}", nome=nome, papel="operador", nivel=3)
                s.add(u)
                s.flush()
                escala.disponibilidade_padrao(s, u.id)


def reserva(bid, sala, ini, fim, notes="", dia=DIA, cliente="Cliente Teste"):
    d = dia.isoformat()
    return {"bookingId": bid, "roomId": sala, "roomName": f"Sala {sala}", "customerId": 1, "customerName": cliente,
            "notes": notes, "status": "paid", "isActive": True,
            "startTime": f"{d}T{ini}:00-03:00", "finalTime": f"{d}T{fim}:00-03:00"}


def gravar(*rows):
    conexa._gravar(list(rows), {}, None, None, marcar_sumidas=False)


def ag(conexa_id):
    with sessao() as s:
        a = s.query(Agendamento).filter_by(conexa_id=conexa_id).one()
        s.expunge(a)
        return a


def n_atribuicoes(conexa_id):
    with sessao() as s:
        return len(s.query(Agendamento).filter_by(conexa_id=conexa_id).one().atribuicoes)


# ------------------------------------------------------------------ Task 1: sem operador
def test_classifica_sem_operador():
    assert conexa.classificar_sem_operador("SOMENTE O ESPAÇO") == "espaco"
    assert conexa.classificar_sem_operador("Somente o espaco") == "espaco"
    assert conexa.classificar_sem_operador("AUSENCIA DA EQUIPE — não agendar") == "bloqueio"
    assert conexa.classificar_sem_operador("TIPO: Live") == ""
    assert conexa.classificar_sem_operador("") == ""


def test_so_espaco_e_bloqueio_nao_recebem_operador():
    gravar(reserva(90001, 2138, "09:00", "11:00", "SOMENTE O ESPAÇO"),
           reserva(90002, 2139, "09:00", "11:00", "Ausência da equipe — não agendar nada nesse horário"),
           reserva(90003, 2140, "09:00", "11:00", "TIPO: Gravação"))
    assert ag(90001).sem_operador_motivo == "espaco" and ag(90002).sem_operador_motivo == "bloqueio"
    r = escala.distribuir_dia(DIA)
    assert n_atribuicoes(90001) == 0 and n_atribuicoes(90002) == 0 and n_atribuicoes(90003) == 1
    assert {x["agendamento_id"] for x in r["sem_operador"]}.isdisjoint({ag(90001).id, ag(90002).id})
    with sessao() as s:  # as horas do dia contam só a gravação de verdade
        sit = escala.montar_situacao(s, DIA)
        assert sum(sit.minutos_dia(op.id) for op in sit.operadores) == 120 + 60  # 2 h + 30 min antes e depois


def test_chefe_forca_operador(chefe):
    a = ag(90001)
    antes = next(x for x in chefe.get(f"/api/agenda?data={DIA}").json()["agendamentos"] if x["id"] == a.id)
    assert antes["necessarios"] == 0
    r = chefe.patch(f"/api/agendamentos/{a.id}", json={"forcar_operador": True})
    assert r.json()["necessarios"] == 1
    assert r.status_code == 200 and r.json()["forcar_operador"] is True and r.json()["sem_operador_motivo"] == "espaco"
    escala.distribuir_dia(DIA)
    assert n_atribuicoes(90001) == 1
