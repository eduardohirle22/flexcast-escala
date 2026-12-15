"""Mudanças no Conexa que deixam alguém escalado sem poder fazer a gravação (duas salas ao mesmo tempo, fora da
disponibilidade, nível maior): a sugestão automática se refaz sozinha; quem já confirmou vai para o painel
"Precisa trocar operador" com o motivo e o botão de troca (o próximo da fila vem sugerido)."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, entrar, ids, todos_os_dias  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, conexa, escala  # noqa: E402
from app.db import Agendamento, Atribuicao, Historico, Saida, criar_tabelas, sessao  # noqa: E402

DIA = date(2027, 10, 4)  # segunda-feira
D = DIA.isoformat()


def _r(bid, sala, ini, fim, notes="TIPO: Gravação"):
    return {"bookingId": bid, "roomId": sala, "roomName": f"Sala {sala}", "customerId": 1,
            "customerName": f"Cliente {bid}", "notes": notes, "status": "paid", "isActive": True,
            "startTime": f"{D}T{ini}:00-03:00", "finalTime": f"{D}T{fim}:00-03:00"}


def _conexa(*reservas):
    return conexa._gravar(list(reservas), {}, None, None, marcar_sumidas=False)


def _ag(bid):
    with sessao() as s:
        return s.query(Agendamento).filter_by(conexa_id=bid).one().id


def _por(bid, nome, estado, origem="manual"):
    with sessao() as s:
        s.query(Atribuicao).filter_by(agendamento_id=_ag(bid), operador_id=ids()[nome]).delete()
        at = Atribuicao(agendamento_id=_ag(bid), operador_id=ids()[nome], estado=estado, origem=origem, turno=1)
        s.add(at)
        s.flush()
        return at.id


def _limpar(bid):
    with sessao() as s:
        s.query(Atribuicao).filter_by(agendamento_id=_ag(bid)).delete()


def _no(bid):
    with sessao() as s:
        return sorted((a.operador.nome, a.estado) for a in s.get(Agendamento, _ag(bid)).atribuicoes)


@pytest.fixture(scope="module", autouse=True)
def _base():
    criar_tabelas()
    ajustes.gravar({"turno_max_horas": "0", "modo_distribuicao": "sugestao"})
    for nome in ("caio", "ana", "bruno"):
        c = entrar(nome)
        assert c.put("/api/disponibilidade/semanal", json=todos_os_dias("06:00", "23:00")).status_code == 200
    _conexa(_r(99401, 2140, "10:00", "12:00"), _r(99402, 2141, "15:00", "17:00"))
    yield


def _painel(cli):
    d = cli.get(f"/api/escala-equipe?inicio={D}&dias=1").json()
    return [x for x in d["trocar"] if x["inicio"].startswith(D)]


def test_sugestao_que_ficou_invalida_se_refaz_sozinha():
    _por(99401, "Caio", "confirmada")
    _por(99402, "Caio", "sugerida", origem="automatica")
    # o Conexa puxa a 2ª gravação para o mesmo horário da 1ª, em outra sala
    _conexa(_r(99401, 2140, "10:00", "12:00"), _r(99402, 2141, "10:30", "12:30"))
    escala.distribuir_dia(DIA)
    assert ("Caio", "confirmada") in _no(99401)
    no_b = _no(99402)
    assert len(no_b) == 1 and no_b[0][0] != "Caio" and no_b[0][1] == "sugerida"
    with sessao() as s:
        assert s.query(Historico).filter(Historico.texto.contains("Caio"),
                                         Historico.texto.contains("Sala 2141"),
                                         Historico.texto.contains("já opera")).count() >= 1


def test_quem_confirmou_e_ficou_invalido_vai_para_o_painel_e_nao_sai_sozinho(chefe):
    _conexa(_r(99401, 2140, "10:00", "12:00"), _r(99402, 2141, "15:00", "17:00"))
    _limpar(99402)
    _por(99401, "Caio", "confirmada")
    at_b = _por(99402, "Caio", "confirmada")
    assert not [x for x in _painel(chefe) if x["operador"] == "Caio"]
    _conexa(_r(99401, 2140, "10:00", "12:00"), _r(99402, 2141, "11:00", "13:00"))
    escala.distribuir_dia(DIA)
    assert ("Caio", "confirmada") in _no(99402), "quem confirmou só sai quando o admin trocar"
    itens = [x for x in _painel(chefe) if x["operador"] == "Caio"]
    assert {x["sala"] for x in itens} >= {"Sala 2141"}
    item = next(x for x in itens if x["sala"] == "Sala 2141")
    assert item["atribuicao_id"] == at_b and "já opera Sala 2140" in item["motivo"]
    # a troca sugere outra pessoa e aceita sem precisar de atraso no ciente
    info = chefe.get(f"/api/atribuicoes/{at_b}/troca").json()
    assert "já opera Sala 2140" in info["motivo"]
    sug = info["sugestao"]
    assert sug and sug["nome"] != "Caio"
    r = chefe.post(f"/api/atribuicoes/{at_b}/troca", json={"operador_id": sug["id"]})
    assert r.status_code == 200, r.text
    assert _no(99402) == [(sug["nome"], "confirmada")]
    with sessao() as s:
        assert s.query(Saida).filter(Saida.usuario_id == ids()["Caio"], Saida.texto.contains("Sala 2141")).count()
        assert s.query(Historico).filter(Historico.texto.contains(f"trocou Caio por {sug['nome']}"),
                                         Historico.texto.contains("já opera")).count() == 1
    assert not [x for x in _painel(chefe) if x["operador"] == "Caio" and x["sala"] == "Sala 2141"]


def test_troca_continua_recusada_sem_problema_e_sem_atraso(chefe):
    _conexa(_r(99401, 2140, "10:00", "12:00"), _r(99402, 2141, "15:00", "17:00"))
    _limpar(99402)
    at_b = _por(99402, "Ana", "confirmada")
    r = chefe.post(f"/api/atribuicoes/{at_b}/troca", json={"operador_id": ids()["Bruno"]})
    assert r.status_code == 400 and "Agenda" in r.json()["detail"]


def test_mudanca_de_estudio_e_de_descricao_vao_para_o_historico_sem_o_texto():
    _conexa(_r(99401, 2140, "10:00", "12:00"), _r(99402, 2141, "15:00", "17:00"))
    r = _conexa(_r(99401, 2142, "10:00", "12:00", notes="TIPO: Gravação\nBRIEFING: ligar 62 98888-1234"),
                _r(99402, 2141, "15:00", "17:00"))
    assert r["alterados"] >= 1
    with sessao() as s:
        textos = [h.texto for h in s.query(Historico) if "Cliente 99401" in h.texto]
    assert any("estúdio" in x and "Sala 2140" in x and "Sala 2142" in x for x in textos), textos
    assert any("descrição" in x for x in textos), textos
    assert not any("98888" in x for x in textos), "o histórico não guarda a descrição (tem contatos)"


def test_painel_mostra_o_motivo_e_troca_direto():
    js = (Path(__file__).resolve().parent.parent / "web/js/app.js").read_text(encoding="utf-8")
    painel = js[js.index("<h2>Precisa trocar operador"):]
    painel = painel[:painel.index("</div>` : ''}")]
    assert "esc(x.motivo)" in painel and 'data-troca="${x.atribuicao_id}"' in painel
    assert "mudou no Conexa" in painel
    assert "(sem ciente no prazo) e passar" not in js and "esc(t.motivo)" in js
