"""Imprevisto do operador sobre gravação já confirmada: ele vê na hora, o admin vê "precisa trocar"."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, entrar, ids  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, conexa  # noqa: E402
from app.db import Agendamento, Historico, criar_tabelas, sessao  # noqa: E402

QUI = date(2027, 5, 13)  # quinta


@pytest.fixture(scope="module", autouse=True)
def _tabelas():
    criar_tabelas()
    ajustes.gravar({"turno_max_horas": "0", "teto_horas_dia": "0"})


def _r(bid, ini, fim, cliente):
    d = QUI.isoformat()
    return {"bookingId": bid, "roomId": 2160, "roomName": "Sala Imprevisto", "customerId": 1, "customerName": cliente,
            "notes": "TIPO: Gravação", "status": "paid", "isActive": True,
            "startTime": f"{d}T{ini}:00-03:00", "finalTime": f"{d}T{fim}:00-03:00"}


def _escalar(chefe, conexa_id, nome, estado="confirmada"):
    with sessao() as s:
        aid = s.query(Agendamento).filter_by(conexa_id=conexa_id).one().id
    r = chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()[nome]], "estado": estado})
    assert r.status_code == 200, r.text
    return aid


@pytest.fixture(scope="module")
def cenario(chefe):
    for nome in ("ana", "caio"):
        entrar(nome)
    conexa._gravar([_r(98001, "10:00", "12:00", "Cliente Manhã"), _r(98002, "15:00", "16:00", "Cliente Tarde")],
                   {}, None, None, marcar_sumidas=False)
    _escalar(chefe, 98001, "Caio")
    _escalar(chefe, 98002, "Ana", estado="sugerida")
    return chefe


def _exc(cliente, **corpo):
    r = cliente.post("/api/disponibilidade/excecoes", json={"data": QUI.isoformat(), **corpo})
    assert r.status_code == 200, r.text
    return r.json()


def _item_caio(chefe):
    d = chefe.get(f"/api/escala-equipe?inicio={QUI}&dias=1").json()
    caio = next(p for p in d["pessoas"] if p["nome"] == "Caio")
    return next(i for i in caio["itens"] if i["cliente"] == "Cliente Manhã"), d


def test_sem_conflito_nao_avisa(cenario):
    caio = entrar("caio")
    r = _exc(caio, inicio="13:00", fim="14:00", motivo="almoço")
    assert r["conflitos"] == []
    item, d = _item_caio(cenario)
    assert item["imprevisto"] == ""
    caio.delete(f"/api/disponibilidade/excecoes/{r['id']}")


def test_disponivel_extra_nao_e_conflito(cenario):
    r = _exc(entrar("caio"), disponivel=True, inicio="09:00", fim="13:00")
    assert r["conflitos"] == []
    entrar("caio").delete(f"/api/disponibilidade/excecoes/{r['id']}")


def test_sugerida_nao_conta(cenario):
    ana = entrar("ana")
    r = _exc(ana, motivo="viagem")  # dia todo
    assert r["conflitos"] == []
    ana.delete(f"/api/disponibilidade/excecoes/{r['id']}")


def test_imprevisto_sobre_gravacao_confirmada(cenario):
    caio = entrar("caio")
    r = _exc(caio, inicio="11:00", fim="13:00", motivo="consulta médica")
    assert [c["cliente"] for c in r["conflitos"]] == ["Cliente Manhã"]
    assert r["conflitos"][0]["inicio"].endswith("10:00:00") and r["conflitos"][0]["fim"].endswith("12:00:00")
    # o admin vê na escala da equipe e na agenda
    item, d = _item_caio(cenario)
    assert "consulta médica" in item["imprevisto"]
    assert [(x["operador"], x["cliente"]) for x in d["trocar"]] == [("Caio", "Cliente Manhã")]
    ag = cenario.get(f"/api/agenda?data={QUI}").json()
    at = next(a for a in ag["agendamentos"] if a["cliente"] == "Cliente Manhã")["atribuicoes"][0]
    assert "consulta médica" in at["imprevisto"]
    # a pessoa continua escalada: quem troca é o admin
    assert at["operador"] == "Caio" and at["estado"] == "confirmada"
    with sessao() as s:
        assert s.query(Historico).filter(Historico.texto.contains("Cliente Manhã"),
                                         Historico.texto.contains("imprevisto")).count() == 1
    # tirou o imprevisto: o destaque some
    caio.delete(f"/api/disponibilidade/excecoes/{r['id']}")
    item, d = _item_caio(cenario)
    assert item["imprevisto"] == "" and d["trocar"] == []


def test_dia_todo_tambem_conflita(cenario):
    caio = entrar("caio")
    r = _exc(caio)
    assert [c["cliente"] for c in r["conflitos"]] == ["Cliente Manhã"]
    item, _ = _item_caio(cenario)
    assert item["imprevisto"].startswith("indisponível o dia todo")
    caio.delete(f"/api/disponibilidade/excecoes/{r['id']}")
