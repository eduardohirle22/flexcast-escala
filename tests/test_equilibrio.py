"""Equilíbrio na semana: quem já está bem à frente em horas passa a vez, sem trocar a ordem da fila."""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, ids  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, conexa, escala  # noqa: E402
from app.db import Agendamento, DisponibilidadeSemanal, Excecao, Usuario, criar_tabelas, sessao  # noqa: E402

EQ = ("Eq A", "Eq B", "Eq C")
SEG = date(2027, 6, 7)  # segunda-feira
DIAS = [SEG + timedelta(days=n) for n in range(5)]


@pytest.fixture(scope="module", autouse=True)
def _tabelas():
    criar_tabelas()
    ajustes.gravar({"turno_max_horas": "0", "teto_horas_dia": "8", "equilibrio_semana_horas": "4"})
    yield
    ajustes.gravar({"equilibrio_semana_horas": "4", "teto_horas_dia": "8"})


@pytest.fixture(scope="module")
def equipe(chefe):
    """Três operadores nível 3 (fila A, B, C) disponíveis na semana; o resto da base folga nesses dias."""
    with sessao() as s:
        for nome in EQ:
            if not s.query(Usuario).filter_by(nome=nome).first():
                u = Usuario(sub=f"eq:{nome}", nome=nome, papel="operador", nivel=3)
                s.add(u)
                s.flush()
                for d in range(5):
                    s.add(DisponibilidadeSemanal(usuario_id=u.id, dia_semana=d, inicio="07:00", fim="23:00"))
        for u in s.query(Usuario).all():
            if u.nome not in EQ:
                for d in DIAS:
                    s.add(Excecao(usuario_id=u.id, data=d.isoformat(), disponivel=False, motivo="teste"))
    i = ids()
    assert chefe.put("/api/equipe/ordem", json={"ids": [i[n] for n in EQ]}).status_code == 200
    return i


def _reserva(bid, dia, ini, fim):
    d = dia.isoformat()
    return {"bookingId": bid, "roomId": 2138, "roomName": "Sala 2138", "customerId": 1, "customerName": "Equilíbrio",
            "notes": "TIPO: Gravação", "status": "paid", "isActive": True,
            "startTime": f"{d}T{ini}:00-03:00", "finalTime": f"{d}T{fim}:00-03:00"}


def _gravar(*rows):
    conexa._gravar(list(rows), {}, None, None, marcar_sumidas=False)


def _quem(conexa_id):
    with sessao() as s:
        return [at.operador.nome for at in s.query(Agendamento).filter_by(conexa_id=conexa_id).one().atribuicoes]


def _semana(base):
    """Seg, ter e qua com uma gravação de 2 h e outra de 4 h; distribui dia a dia."""
    _gravar(_reserva(base + 1, DIAS[0], "10:00", "12:00"), _reserva(base + 2, DIAS[0], "14:00", "18:00"),
            _reserva(base + 3, DIAS[1], "10:00", "12:00"), _reserva(base + 4, DIAS[1], "14:00", "18:00"),
            _reserva(base + 5, DIAS[2], "10:00", "12:00"))
    for d in DIAS[:3]:
        escala.distribuir_dia(d, refazer_sugestoes=True)
    return [_quem(base + n) for n in range(1, 6)]


def _limpar(base):
    with sessao() as s:
        for n in range(1, 6):
            a = s.query(Agendamento).filter_by(conexa_id=base + n).first()
            if a:
                s.delete(a)


def test_quem_esta_a_frente_na_semana_passa_a_vez(equipe):
    quem = _semana(96000)
    _limpar(96000)
    # A pega a segunda (2 h + 4 h); com 6 h contra 0 h, passa a vez; B pega a terça; C a quarta
    assert quem == [["Eq A"], ["Eq A"], ["Eq B"], ["Eq B"], ["Eq C"]]


def test_sem_equilibrio_vale_so_a_fila(equipe):
    ajustes.gravar({"equilibrio_semana_horas": "0"})
    try:
        quem = _semana(96100)
    finally:
        ajustes.gravar({"equilibrio_semana_horas": "4"})
        _limpar(96100)
    assert quem == [["Eq A"]] * 5


def test_quem_nao_pode_nao_segura_o_equilibrio(equipe):
    """C de folga a semana toda: a diferença conta só entre quem está disponível (A e B)."""
    with sessao() as s:
        c = s.query(Usuario).filter_by(nome="Eq C").one()
        folgas = [Excecao(usuario_id=c.id, data=d.isoformat(), disponivel=False, motivo="eq-folga") for d in DIAS]
        s.add_all(folgas)
    try:
        quem = _semana(96200)
    finally:
        with sessao() as s:
            s.query(Excecao).filter(Excecao.motivo == "eq-folga").delete()
        _limpar(96200)
    assert quem == [["Eq A"], ["Eq A"], ["Eq B"], ["Eq B"], ["Eq A"]]


def test_config_valida_equilibrio(chefe):
    for v in ("-1", "nan", "inf", "0.5", "abc", "200"):
        assert chefe.put("/api/config", json={"equilibrio_semana_horas": v}).status_code == 400, v
    r = chefe.put("/api/config", json={"equilibrio_semana_horas": "6,5"})
    assert r.status_code == 200 and r.json()["equilibrio_semana_horas"] == "6.5"
    assert chefe.put("/api/config", json={"equilibrio_semana_horas": "0"}).json()["equilibrio_semana_horas"] == "0"
    chefe.put("/api/config", json={"equilibrio_semana_horas": "4"})
