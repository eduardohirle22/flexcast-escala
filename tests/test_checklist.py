"""Checklist da gravação: o operador marca os passos e os links; os admins acompanham o status."""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, entrar, ids  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, checklist, conexa  # noqa: E402
from app.db import Agendamento, Atribuicao, Historico, criar_tabelas, sessao  # noqa: E402

DIA = date(2027, 8, 2)  # segunda-feira
LINKS = {"storage": "https://storage.flexcast.local/2027/cliente-check", "drive": "https://drive.google.com/drive/x"}


@pytest.fixture(scope="module", autouse=True)
def _base():
    criar_tabelas()
    ajustes.gravar({"turno_max_horas": "0"})
    entrar("caio"), entrar("ana")
    d = DIA.isoformat()

    def r(bid, sala, ini, fim, status="paid", notes="TIPO: Gravação\nBRIEFING: imagem na TV"):
        return {"bookingId": bid, "roomId": sala, "roomName": f"Sala {sala}", "customerId": 1,
                "customerName": "Cliente Check", "notes": notes, "status": status, "isActive": True,
                "startTime": f"{d}T{ini}:00-03:00", "finalTime": f"{d}T{fim}:00-03:00"}
    conexa._gravar([r(99201, 2138, "10:00", "12:00"), r(99202, 2139, "14:00", "16:00"),
                    r(99203, 2140, "18:00", "19:00", notes="Somente o espaço")], {}, None, None, marcar_sumidas=False)
    i = ids()
    with sessao() as s:
        for bid in (99201, 99202):
            ag = s.query(Agendamento).filter_by(conexa_id=bid).one()
            ag.atribuicoes.append(Atribuicao(operador_id=i["Caio"], estado="confirmada", turno=1))


def _id(bid):
    with sessao() as s:
        return s.query(Agendamento).filter_by(conexa_id=bid).one().id


# ------------------------------------------------------------------ status
def test_status_ao_longo_do_tempo():
    with sessao() as s:
        ag = s.query(Agendamento).filter_by(conexa_id=99201).one()
        n = len(ajustes.ler_json("checklist_itens"))
        antes = checklist.status(ag, None, datetime(2027, 8, 2, 9, 0))
        assert antes == {"estado": "a_fazer", "feitos": 0, "total": n}
        assert checklist.status(ag, None, datetime(2027, 8, 2, 13, 0))["estado"] == "pendente"
        assert checklist.status(ag, None, datetime(2027, 8, 3, 23, 59))["estado"] == "pendente"
        assert checklist.status(ag, None, datetime(2027, 8, 4, 0, 1))["estado"] == "atrasada"
        so_espaco = s.query(Agendamento).filter_by(conexa_id=99203).one()
        assert checklist.status(so_espaco, None, datetime(2027, 8, 4))["estado"] == "nao_se_aplica"


def test_itens_padrao_vem_do_print():
    itens = ajustes.ler_json("checklist_itens")
    assert len(itens) == 14
    assert itens[0].startswith("Confirmar data e horário") and itens[-1].startswith("Enviar o link do drive")


# ------------------------------------------------------------------ acesso
def test_so_admin_e_operador_escalado_abrem_a_gravacao(chefe):
    aid = _id(99201)
    g = entrar("caio").get(f"/api/gravacoes/{aid}")
    assert g.status_code == 200, g.text
    d = g.json()
    assert d["cliente"] == "Cliente Check" and d["checklist"]["estado"] in ("a_fazer", "pendente", "atrasada")
    assert len(d["checklist"]["itens"]) == 14 and d["email_envio"]
    assert entrar("ana").get(f"/api/gravacoes/{aid}").status_code == 404
    assert chefe.get(f"/api/gravacoes/{aid}").status_code == 200
    assert entrar("ana").put(f"/api/gravacoes/{aid}/checklist/0", json={"marcado": True}).status_code == 404


# ------------------------------------------------------------------ fluxo do operador
def test_marcar_links_e_concluir(chefe):
    aid = _id(99201)
    caio = entrar("caio")
    r = caio.put(f"/api/gravacoes/{aid}/checklist/0", json={"marcado": True})
    assert r.status_code == 200, r.text
    item = r.json()["checklist"]["itens"][0]
    assert item["marcado"] and item["por"] == "Caio" and item["em"]
    assert r.json()["checklist"]["feitos"] == 1
    assert caio.put(f"/api/gravacoes/{aid}/checklist/99", json={"marcado": True}).status_code == 400
    # concluir sem tudo marcado e sem links: recusa
    assert caio.post(f"/api/gravacoes/{aid}/concluir").status_code == 400
    for idx in range(1, 14):
        caio.put(f"/api/gravacoes/{aid}/checklist/{idx}", json={"marcado": True})
    r = caio.post(f"/api/gravacoes/{aid}/concluir")
    assert r.status_code == 400 and "link" in r.json()["detail"].lower()
    assert caio.put(f"/api/gravacoes/{aid}/links", json={"storage": "ftp://x", "drive": ""}).status_code == 400
    assert caio.put(f"/api/gravacoes/{aid}/links", json=LINKS).status_code == 200
    r = caio.post(f"/api/gravacoes/{aid}/concluir")
    assert r.status_code == 200, r.text
    ck = r.json()["checklist"]
    assert ck["estado"] == "concluida" and ck["concluido_por"] == "Caio"
    assert ck["link_storage"] == LINKS["storage"]
    # concluída: o operador não mexe mais; só o admin reabre
    assert caio.put(f"/api/gravacoes/{aid}/checklist/0", json={"marcado": False}).status_code == 400
    with sessao() as s:
        textos = [h.texto for h in s.query(Historico).all()]
    assert any("concluiu o checklist" in t for t in textos)
    assert not any(LINKS["storage"] in t or LINKS["drive"] in t for t in textos)  # links nunca no histórico


def test_admin_reabre_e_operador_nao(chefe):
    aid = _id(99201)
    assert entrar("caio").post(f"/api/gravacoes/{aid}/reabrir").status_code == 403
    r = chefe.post(f"/api/gravacoes/{aid}/reabrir")
    assert r.status_code == 200 and r.json()["checklist"]["estado"] != "concluida"
    assert chefe.put(f"/api/gravacoes/{aid}/checklist/3", json={"marcado": False}).json()["checklist"]["feitos"] == 13


def test_mudar_itens_nao_altera_checklist_comecado(chefe):
    aid = _id(99201)
    antes = ajustes.ler("checklist_itens")
    try:
        assert chefe.put("/api/config", json={"checklist_itens": "Só um item\n\n  Outro item  "}).status_code == 200
        assert ajustes.ler_json("checklist_itens") == ["Só um item", "Outro item"]
        assert len(chefe.get(f"/api/gravacoes/{aid}").json()["checklist"]["itens"]) == 14
        assert len(chefe.get(f"/api/gravacoes/{_id(99202)}").json()["checklist"]["itens"]) == 2
        assert chefe.put("/api/config", json={"checklist_itens": "   "}).status_code == 400
    finally:
        ajustes.gravar({"checklist_itens": antes})


# ------------------------------------------------------------------ visão dos admins
def test_status_na_agenda_e_na_escala_da_equipe(chefe):
    ag = {a["conexa_id"]: a for a in chefe.get(f"/api/agenda?data={DIA}").json()["agendamentos"]}
    assert ag[99201]["checklist"]["feitos"] == 13
    assert ag[99203]["checklist"]["estado"] == "nao_se_aplica"
    eq = chefe.get(f"/api/escala-equipe?inicio={DIA}&dias=1").json()
    caio = next(p for p in eq["pessoas"] if p["nome"] == "Caio")
    assert {i["checklist"]["estado"] for i in caio["itens"]} <= {"a_fazer", "andamento", "pendente", "atrasada",
                                                                  "concluida"}
    assert "checklist_pendente" in eq


def test_pendente_aparece_para_admin_e_operador(chefe, monkeypatch):
    # finge que já é o dia seguinte às gravações
    monkeypatch.setattr(checklist, "agora", lambda: datetime(2027, 8, 3, 9, 0))
    eq = chefe.get(f"/api/escala-equipe?inicio={DIA}&dias=1").json()
    pend = {p["conexa_id"]: p for p in eq["checklist_pendente"]}
    assert set(pend) == {99201, 99202} and pend[99202]["operadores"] == ["Caio"]
    minhas = entrar("caio").get("/api/minha-escala").json()
    assert {p["conexa_id"] for p in minhas["checklist_pendente"]} == {99201, 99202}
    assert entrar("ana").get("/api/minha-escala").json()["checklist_pendente"] == []


# ------------------------------------------------------------------ revisão final
def test_primeira_marcacao_simultanea_nao_quebra(chefe):
    """Dois operadores marcam ao mesmo tempo a 1ª vez: o segundo encontra o checklist já criado."""
    from app import checklist as ck_mod
    from app.db import Checklist, Usuario
    aid = _id(99202)
    with sessao() as s:
        s.query(Checklist).filter_by(agendamento_id=aid).delete()
    with sessao() as a:
        ag = a.get(Agendamento, aid)
        assert ag.checklist is None  # sessão A ainda não viu checklist
        with sessao() as b:  # sessão B cria antes
            ck_mod.marcar(b, b.get(Agendamento, aid), 0, True, b.query(Usuario).filter_by(nome="Caio").one())
        ck_mod.marcar(a, ag, 1, True, a.query(Usuario).filter_by(nome="Caio").one())
    with sessao() as s:
        assert ck_mod.status(s.get(Agendamento, aid), s.get(Agendamento, aid).checklist)["feitos"] == 2


def test_lista_mudou_antes_da_primeira_marcacao_nao_marca_item_errado(chefe):
    from app.db import Checklist
    aid = _id(99202)
    with sessao() as s:
        s.query(Checklist).filter_by(agendamento_id=aid).delete()
    caio = entrar("caio")
    texto_visto = caio.get(f"/api/gravacoes/{aid}").json()["checklist"]["itens"][3]["texto"]
    antes = ajustes.ler("checklist_itens")
    try:
        chefe.put("/api/config", json={"checklist_itens": "Item novo A\nItem novo B\nItem novo C\nItem novo D"})
        r = caio.put(f"/api/gravacoes/{aid}/checklist/3", json={"marcado": True, "texto": texto_visto})
        assert r.status_code == 409 and "recarregue" in r.json()["detail"].lower()
    finally:
        ajustes.gravar({"checklist_itens": antes})
