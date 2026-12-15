"""Prazo de ciente: o operador tem 24 h (ajustável) para dar "Estou ciente"; passou, o admin é avisado
e pode trocar o operador com um clique (o próximo da fila é sugerido)."""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, entrar, ids, todos_os_dias  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, ciente, conexa  # noqa: E402
from app.db import Agendamento, Atribuicao, Historico, Saida, criar_tabelas, sessao  # noqa: E402

DIA = date(2027, 9, 6)  # segunda-feira
INI = datetime(2027, 9, 6, 10, 0)


@pytest.fixture(scope="module", autouse=True)
def _base():
    criar_tabelas()
    ajustes.gravar({"turno_max_horas": "0", "prazo_ciente_horas": "24"})
    for nome in ("caio", "ana", "bruno"):
        c = entrar(nome)
        assert c.put("/api/disponibilidade/semanal", json=todos_os_dias("06:00", "23:00")).status_code == 200
    d = DIA.isoformat()

    def r(bid, sala, ini, fim):
        return {"bookingId": bid, "roomId": sala, "roomName": f"Sala {sala}", "customerId": 1,
                "customerName": "Cliente Prazo", "notes": "TIPO: Gravação", "status": "paid", "isActive": True,
                "startTime": f"{d}T{ini}:00-03:00", "finalTime": f"{d}T{fim}:00-03:00"}
    conexa._gravar([r(99301, 2138, "10:00", "12:00"), r(99302, 2139, "10:00", "12:00")], {}, None, None,
                   marcar_sumidas=False)
    yield
    ajustes.gravar({"prazo_ciente_horas": "24"})


def _ag(bid):
    with sessao() as s:
        return s.query(Agendamento).filter_by(conexa_id=bid).one().id


def _escalar(cli, bid, nome, estado="confirmada"):
    r = cli.put(f"/api/agendamentos/{_ag(bid)}/operadores", json={"operador_ids": [ids()[nome]], "estado": estado})
    assert r.status_code == 200, r.text
    with sessao() as s:
        return s.query(Atribuicao).filter_by(agendamento_id=_ag(bid), operador_id=ids()[nome]).one().id


def _pedido(at_id, quando):
    with sessao() as s:
        s.get(Atribuicao, at_id).ciente_pedido_em = quando


# ------------------------------------------------------------------ regra do prazo
def test_confirmar_pede_ciente_e_sugestao_nao(chefe):
    at_id = _escalar(chefe, 99301, "Caio", "sugerida")
    with sessao() as s:
        assert s.get(Atribuicao, at_id).ciente_pedido_em is None
    _escalar(chefe, 99301, "Caio", "confirmada")
    with sessao() as s:
        assert s.get(Atribuicao, at_id).ciente_pedido_em is not None


def test_prazo_de_24h_a_partir_da_confirmacao(chefe):
    at_id = _escalar(chefe, 99301, "Caio")
    _pedido(at_id, INI - timedelta(days=3))
    with sessao() as s:
        at = s.get(Atribuicao, at_id)
        assert ciente.estado(at, INI - timedelta(days=2, hours=1)) == {
            "prazo": (INI - timedelta(days=2)).isoformat(), "atrasado": False}
        assert ciente.estado(at, INI - timedelta(days=1, hours=23))["atrasado"] is True


def test_prazo_nunca_passa_do_inicio_da_gravacao(chefe):
    at_id = _escalar(chefe, 99301, "Caio")
    _pedido(at_id, INI - timedelta(hours=3))
    with sessao() as s:
        assert ciente.estado(s.get(Atribuicao, at_id), INI - timedelta(hours=1))["prazo"] == INI.isoformat()


def test_ciente_dado_ou_gravacao_acabada_nao_atrasa(chefe):
    at_id = _escalar(chefe, 99301, "Caio")
    _pedido(at_id, INI - timedelta(days=3))
    with sessao() as s:
        at = s.get(Atribuicao, at_id)
        assert ciente.estado(at, INI + timedelta(hours=3))["atrasado"] is False  # já acabou
    caio = entrar("caio")
    assert caio.post("/api/minha-escala/ciente", json={"agendamento_id": _ag(99301)}).status_code == 200
    with sessao() as s:
        assert ciente.estado(s.get(Atribuicao, at_id), INI - timedelta(hours=1)) == {"prazo": None, "atrasado": False}


def test_reserva_mudou_reabre_o_prazo_a_partir_da_mudanca(chefe):
    at_id = _escalar(chefe, 99301, "Caio")
    caio = entrar("caio")
    caio.post("/api/minha-escala/ciente", json={"agendamento_id": _ag(99301)})
    mudou = INI - timedelta(hours=30)
    with sessao() as s:
        ag = s.get(Agendamento, _ag(99301))
        ag.observacoes = "TIPO: Gravação\nBRIEFING: mudou"
        s.flush()
        ag.atualizado_em = mudou
    with sessao() as s:
        est = ciente.estado(s.get(Atribuicao, at_id), mudou + timedelta(hours=1))
        assert est == {"prazo": (mudou + timedelta(hours=24)).isoformat(), "atrasado": False}
    caio.post("/api/minha-escala/ciente", json={"agendamento_id": _ag(99301)})


def test_prazo_ajustavel_e_zero_desliga(chefe):
    at_id = _escalar(chefe, 99302, "Ana")
    _pedido(at_id, INI - timedelta(days=3))
    assert chefe.put("/api/config", json={"prazo_ciente_horas": "200"}).status_code == 400
    assert chefe.put("/api/config", json={"prazo_ciente_horas": "0"}).status_code == 200
    with sessao() as s:
        assert ciente.estado(s.get(Atribuicao, at_id), INI - timedelta(hours=1)) == {"prazo": None, "atrasado": False}
    assert chefe.put("/api/config", json={"prazo_ciente_horas": "12"}).status_code == 200
    with sessao() as s:
        assert ciente.estado(s.get(Atribuicao, at_id), INI)["prazo"] == (INI - timedelta(days=2, hours=12)).isoformat()
    ajustes.gravar({"prazo_ciente_horas": "24"})


# ------------------------------------------------------------------ telas
def test_admin_ve_quem_esta_sem_ciente_no_prazo(chefe, monkeypatch):
    at_id = _escalar(chefe, 99302, "Ana")
    _pedido(at_id, INI - timedelta(days=3))
    monkeypatch.setattr(ciente, "agora", lambda: INI - timedelta(hours=2))
    d = chefe.get(f"/api/escala-equipe?inicio={DIA.isoformat()}&dias=1").json()
    linhas = [x for x in d["sem_ciente"] if x["atribuicao_id"] == at_id]
    assert linhas and linhas[0]["operador"] == "Ana" and linhas[0]["prazo"]
    ana = next(p for p in d["pessoas"] if p["nome"] == "Ana")
    assert any(i["ciente_atrasado"] for i in ana["itens"] if i["agendamento_id"] == _ag(99302))
    ag = chefe.get(f"/api/agenda?data={DIA.isoformat()}").json()
    at_d = next(a for x in ag["agendamentos"] if x["id"] == _ag(99302) for a in x["atribuicoes"])
    assert at_d["ciente_atrasado"] is True and at_d["ciente_prazo"]


def test_operador_ve_ate_quando_confirmar(chefe, monkeypatch):
    at_id = _escalar(chefe, 99302, "Ana")
    _pedido(at_id, INI - timedelta(days=3))
    monkeypatch.setattr(ciente, "agora", lambda: INI - timedelta(days=2, hours=5))
    monkeypatch.setattr("app.main.agora", lambda: INI - timedelta(days=2, hours=5))
    ana = entrar("ana")
    item = next(x for x in ana.get("/api/minha-escala").json()["agendamentos"] if x["id"] == _ag(99302))
    assert item["meu_ciente"] == {"prazo": (INI - timedelta(days=2)).isoformat(), "atrasado": False}


# ------------------------------------------------------------------ troca
def test_troca_sugere_o_proximo_da_fila_e_troca(chefe, monkeypatch):
    at_id = _escalar(chefe, 99302, "Ana")
    _pedido(at_id, INI - timedelta(days=3))
    monkeypatch.setattr(ciente, "agora", lambda: INI - timedelta(hours=2))
    assert entrar("ana").get(f"/api/atribuicoes/{at_id}/troca").status_code == 403
    sug = chefe.get(f"/api/atribuicoes/{at_id}/troca").json()
    assert sug["atual"] == "Ana" and sug["sugestao"] and sug["sugestao"]["nome"] not in ("Ana", "Caio")
    r = chefe.post(f"/api/atribuicoes/{at_id}/troca", json={"operador_id": sug["sugestao"]["id"]})
    assert r.status_code == 200, r.text
    with sessao() as s:
        ats = s.query(Atribuicao).filter_by(agendamento_id=_ag(99302)).all()
        assert [(a.operador.nome, a.estado) for a in ats] == [(sug["sugestao"]["nome"], "confirmada")]
        assert ats[0].ciente_pedido_em is not None
        assert s.query(Saida).filter(Saida.usuario_id == ids()["Ana"], Saida.texto.like("%ciente%")).count() >= 1
        assert s.query(Historico).filter(Historico.texto.like("%trocou Ana%")).count() >= 1


def test_troca_respeita_uma_sala_por_vez(chefe, monkeypatch):
    """Caio está na sala 2138 no mesmo horário: não pode assumir a 2139."""
    _escalar(chefe, 99301, "Caio")
    at_id = _escalar(chefe, 99302, "Ana")
    _pedido(at_id, INI - timedelta(days=3))
    monkeypatch.setattr(ciente, "agora", lambda: INI - timedelta(hours=2))
    sug = chefe.get(f"/api/atribuicoes/{at_id}/troca").json()
    assert sug["sugestao"] is None or sug["sugestao"]["nome"] != "Caio"
    r = chefe.post(f"/api/atribuicoes/{at_id}/troca", json={"operador_id": ids()["Caio"]})
    assert r.status_code == 409 and "duas salas" in r.json()["detail"]
    assert chefe.post("/api/atribuicoes/999999/troca", json={"operador_id": ids()["Bruno"]}).status_code == 404


# ------------------------------------------------------------------ revisão
def test_reconfirmar_pede_ciente_de_novo_com_prazo_novo(chefe):
    at_id = _escalar(chefe, 99302, "Ana")
    entrar("ana").post("/api/minha-escala/ciente", json={"agendamento_id": _ag(99302)})
    _pedido(at_id, INI - timedelta(days=10))
    _escalar(chefe, 99302, "Ana", "sugerida")
    with sessao() as s:
        at = s.get(Atribuicao, at_id)
        assert at.ciente_pedido_em is None and at.ciente_em is None
    _escalar(chefe, 99302, "Ana", "confirmada")
    with sessao() as s:
        at = s.get(Atribuicao, at_id)
        assert at.ciente_pedido_em is not None and at.ciente_pedido_em != INI - timedelta(days=10)
        assert at.ciente_em is None


def test_troca_so_para_quem_esta_sem_ciente_no_prazo(chefe, monkeypatch):
    at_id = _escalar(chefe, 99302, "Ana")
    bruno = {"operador_id": ids()["Bruno"]}
    _pedido(at_id, INI - timedelta(days=3))
    monkeypatch.setattr(ciente, "agora", lambda: INI - timedelta(days=2, hours=5))  # ainda no prazo
    r = chefe.post(f"/api/atribuicoes/{at_id}/troca", json=bruno)
    assert r.status_code == 400 and "Agenda" in r.json()["detail"]
    monkeypatch.setattr(ciente, "agora", lambda: INI + timedelta(hours=5))  # gravação já acabou
    assert chefe.post(f"/api/atribuicoes/{at_id}/troca", json=bruno).status_code == 400
    with sessao() as s:
        assert s.get(Atribuicao, at_id).operador.nome == "Ana"
