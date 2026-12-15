"""Gravação manual (fora do Conexa): estúdios com os nomes reais do Conexa, aviso de estúdio ocupado, nível e
operadores na hora de lançar, edição pelo admin (com aviso a quem já confirmou) e gravação que passa da meia-noite."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, entrar, ids, todos_os_dias  # noqa: E402,F401

import pytest  # noqa: E402

from app import conexa  # noqa: E402
from app.db import Agendamento, Atribuicao, Historico, criar_tabelas, sessao  # noqa: E402

DIA = date(2027, 11, 8)  # segunda-feira
D = DIA.isoformat()
SALA_ID, SALA = 2170, "Studio Manual (2 pessoas)"


@pytest.fixture(scope="module", autouse=True)
def _base():
    criar_tabelas()
    entrar("caio").put("/api/disponibilidade/semanal", json=todos_os_dias("06:00", "23:59"))
    conexa._gravar([{"bookingId": 99501, "roomId": SALA_ID, "roomName": SALA, "customerId": 1,
                     "customerName": "Cliente Conexa", "notes": "TIPO: Gravação", "status": "paid", "isActive": True,
                     "startTime": f"{D}T13:00:00-03:00", "finalTime": f"{D}T17:00:00-03:00"}], {}, None, None,
                   marcar_sumidas=False)
    yield


def _novo(cli, **extra):
    corpo = {"sala": SALA, "sala_id": SALA_ID, "cliente": "Evento Interno", "inicio": f"{D}T09:00:00",
             "fim": f"{D}T11:00:00", "tipo": "Gravação", **extra}
    return cli.post("/api/agendamentos", json=corpo)


def test_lista_de_estudios_tem_os_nomes_do_conexa(chefe):
    r = chefe.get("/api/estudios")
    assert r.status_code == 200
    assert {"id": SALA_ID, "nome": SALA} in r.json()
    assert entrar("caio").get("/api/estudios").status_code == 403


def test_estudio_ocupado_avisa_e_ignora_a_propria(chefe):
    q = f"/api/estudio-ocupado?sala_id={SALA_ID}&sala=x&inicio={D}T16:00:00&fim={D}T18:00:00"
    r = chefe.get(q).json()
    assert [(x["cliente"], x["inicio"][11:16], x["fim"][11:16]) for x in r] == [("Cliente Conexa", "13:00", "17:00")]
    assert chefe.get(q.replace("16:00", "17:00").replace("18:00", "19:00")).json() == []  # encostar não conflita
    ag_conexa = r[0]["id"]
    assert chefe.get(q + f"&ignorar={ag_conexa}").json() == []
    # outro local (sem sala_id): compara pelo nome
    assert chefe.get(f"/api/estudio-ocupado?sala={SALA}&inicio={D}T14:00:00&fim={D}T15:00:00").json()


def test_lancar_com_nivel_operadores_e_descricao(chefe):
    r = _novo(chefe, sala="nome digitado errado", nivel_exigido=3, operadores_necessarios=2,
              observacoes="BRIEFING: gravação do podcast interno")
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["origem"] == "manual" and a["sala"] == SALA and a["sala_id"] == SALA_ID  # nome oficial do Conexa
    assert a["nivel_exigido"] == 3 and a["operadores_necessarios"] == 2
    assert "podcast interno" in a["observacoes"]
    with sessao() as s:
        assert s.get(Agendamento, a["id"]).nivel_manual is True


def test_outro_local_e_passar_da_meia_noite(chefe):
    r = _novo(chefe, sala="Externa — Auditório do cliente", sala_id=None,
              inicio=f"{D}T22:00:00", fim=f"{date(2027, 11, 9).isoformat()}T01:30:00")
    assert r.status_code == 200, r.text
    assert r.json()["sala"] == "Externa — Auditório do cliente" and r.json()["sala_id"] is None
    assert _novo(chefe, fim=f"{date(2027, 11, 9).isoformat()}T10:00:00").status_code == 400  # mais de 24 h
    assert _novo(chefe, fim=f"{D}T08:00:00").status_code == 400  # fim antes do início
    assert _novo(chefe, sala_id=999999).status_code == 400  # estúdio que não existe


def test_editar_avisa_quem_confirmou_e_vai_para_o_historico(chefe):
    a = _novo(chefe).json()
    with sessao() as s:
        s.add(Atribuicao(agendamento_id=a["id"], operador_id=ids()["Caio"], estado="confirmada", origem="manual",
                         turno=1))
    caio = entrar("caio")
    assert caio.post("/api/minha-escala/ciente", json={"agendamento_id": a["id"]}).status_code == 200
    r = chefe.patch(f"/api/agendamentos/{a['id']}", json={
        "inicio": f"{D}T10:00:00", "fim": f"{D}T12:00:00", "cliente": "Evento Interno (novo nome)",
        "observacoes": "BRIEFING: mudou", "tipo": "Live"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["inicio"].endswith("10:00:00") and b["cliente"] == "Evento Interno (novo nome)" and b["tipo"] == "Live"
    at = b["atribuicoes"][0]
    assert "Horário mudou" in at["aviso"] and not at["ciente"]
    with sessao() as s:
        textos = [h.texto for h in s.query(Historico) if "editou" in h.texto and SALA in h.texto]
    assert textos and "horário" in textos[-1] and "descrição" in textos[-1]
    assert not any("BRIEFING" in x or "novo nome" in x for x in textos)  # só o que mudou, nunca o conteúdo


def test_editar_reserva_do_conexa_continua_proibido(chefe):
    with sessao() as s:
        ag_id = s.query(Agendamento).filter_by(conexa_id=99501).one().id
    r = chefe.patch(f"/api/agendamentos/{ag_id}", json={"observacoes": "x"})
    assert r.status_code == 400 and "Conexa" in r.json()["detail"]
    r = chefe.patch(f"/api/agendamentos/{ag_id}", json={"sala_id": SALA_ID})
    assert r.status_code == 400


def test_editar_trocando_de_estudio_e_validando_horario(chefe):
    a = _novo(chefe).json()
    r = chefe.patch(f"/api/agendamentos/{a['id']}", json={"sala": "Externa", "sala_id": None})
    assert r.status_code == 200 and r.json()["sala"] == "Externa" and r.json()["sala_id"] is None
    r = chefe.patch(f"/api/agendamentos/{a['id']}", json={"fim": f"{D}T08:00:00"})
    assert r.status_code == 400


def test_reserva_longa_do_conexa_ainda_aceita_nota_e_nivel(chefe):
    # bloqueio de vários dias vindo do Conexa: o limite de 24 h vale só para a gravação manual
    conexa._gravar([{"bookingId": 99502, "roomId": SALA_ID, "roomName": SALA, "customerId": 1,
                     "customerName": "Bloqueio", "notes": "", "status": "paid", "isActive": True,
                     "startTime": "2027-11-20T08:00:00-03:00", "finalTime": "2027-11-23T18:00:00-03:00"}],
                   {}, None, None, marcar_sumidas=False)
    with sessao() as s:
        ag_id = s.query(Agendamento).filter_by(conexa_id=99502).one().id
    r = chefe.patch(f"/api/agendamentos/{ag_id}", json={"nota_chefe": "ok", "nivel_exigido": 2})
    assert r.status_code == 200, r.text


def test_editar_horario_quando_o_estudio_saiu_da_lista(chefe):
    a = _novo(chefe).json()
    with sessao() as s:  # estúdio que não aparece mais em nenhuma reserva do Conexa
        s.get(Agendamento, a["id"]).sala_id, s.get(Agendamento, a["id"]).sala_nome = 777777, "Estúdio antigo"
    r = chefe.patch(f"/api/agendamentos/{a['id']}", json={"sala": "Estúdio antigo", "sala_id": 777777,
                                                         "inicio": f"{D}T09:30:00", "fim": f"{D}T11:00:00"})
    assert r.status_code == 200, r.text
    assert r.json()["sala"] == "Estúdio antigo" and r.json()["sala_id"] == 777777


def test_estudio_ocupado_sem_local_nao_casa_com_tudo(chefe):
    assert chefe.get(f"/api/estudio-ocupado?sala=&inicio={D}T00:00:00&fim={D}T23:59:00").json() == []
