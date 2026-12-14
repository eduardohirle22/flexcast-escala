"""Fila de prioridade com teto de horas/dia, avisos de mudança ao operador e o nome "admin" nas telas."""
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, entrar, ids  # noqa: E402,F401

import pytest  # noqa: E402

from app import ajustes, conexa, escala  # noqa: E402
from app.db import Agendamento, Usuario, criar_tabelas, sessao  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module", autouse=True)
def _tabelas():
    criar_tabelas()
    ajustes.gravar({"turno_max_horas": "0", "teto_horas_dia": "8"})


# ------------------------------------------------------------------ Task 1: admin
def test_textos_dizem_admin(chefe):
    js = (RAIZ / "web/js/app.js").read_text(encoding="utf-8")
    # o valor interno do papel continua 'chefe' (banco/Keycloak); só o que aparece na tela muda
    sem_codigo = re.sub(r"['\"]chefe['\"]|nota_chefe|so_chefe|eChefe|ehChefe|\(chefe\)|// .*", "", js)
    textos = re.findall(r"'[^'\n]*'|`[^`]*`|\"[^\"\n]*\"|>[^<>]*<", sem_codigo)
    visiveis = [s for s in textos if re.search(r"\bchef", s, re.I)]
    assert visiveis == [], visiveis
    r = entrar("ana").get("/api/usuarios")
    assert r.status_code == 403 and "admin" in r.json()["detail"].lower()


# ------------------------------------------------------------------ Task 2: fila de prioridade com teto
FILA = ("Fila A", "Fila B", "Fila C")


@pytest.fixture(scope="module")
def fila(chefe):
    """Três operadores nível 3 que só trabalham aos domingos (ninguém mais da base trabalha domingo)."""
    from app.db import DisponibilidadeSemanal
    with sessao() as s:
        for nome in FILA:
            if not s.query(Usuario).filter_by(nome=nome).first():
                u = Usuario(sub=f"f:{nome}", nome=nome, papel="operador", nivel=3)
                s.add(u)
                s.flush()
                s.add(DisponibilidadeSemanal(usuario_id=u.id, dia_semana=6, inicio="07:00", fim="23:00"))
    i = ids()
    r = chefe.put("/api/equipe/ordem", json={"ids": [i[n] for n in FILA]})
    assert r.status_code == 200, r.text
    return i


def _reserva(bid, ini, fim, dia, sala=2138, notes="TIPO: Gravação"):
    d = dia.isoformat()
    return {"bookingId": bid, "roomId": sala, "roomName": f"Sala {sala}", "customerId": 1, "customerName": "Fila",
            "notes": notes, "status": "paid", "isActive": True,
            "startTime": f"{d}T{ini}:00-03:00", "finalTime": f"{d}T{fim}:00-03:00"}


def _gravar(*rows):
    conexa._gravar(list(rows), {}, None, None, marcar_sumidas=False)


def _quem(conexa_id):
    with sessao() as s:
        return sorted(at.operador.nome for at in s.query(Agendamento).filter_by(conexa_id=conexa_id).one().atribuicoes)


def test_fila_define_quem_recebe(chefe, fila):
    dom = date(2027, 3, 14)
    _gravar(_reserva(95001, "10:00", "12:00", dom))
    escala.distribuir_dia(dom)
    assert _quem(95001) == ["Fila A"]
    chefe.put("/api/equipe/ordem", json={"ids": [fila["Fila C"], fila["Fila A"], fila["Fila B"]]})
    escala.distribuir_dia(dom, refazer_sugestoes=True)
    assert _quem(95001) == ["Fila C"]
    nomes = [u["nome"] for u in chefe.get("/api/usuarios").json() if u["nome"] in FILA]
    assert nomes == ["Fila C", "Fila A", "Fila B"]  # a Equipe mostra a fila
    chefe.put("/api/equipe/ordem", json={"ids": [fila[n] for n in FILA]})


def test_teto_passa_para_o_proximo(chefe, fila):
    dom = date(2027, 3, 21)
    _gravar(_reserva(95010, "09:00", "15:00", dom), _reserva(95011, "16:00", "19:00", dom, sala=2139))
    escala.distribuir_dia(dom)
    assert _quem(95010) == ["Fila A"]  # 6 h
    assert _quem(95011) == ["Fila B"]  # A iria a 9 h > teto de 8 h


def test_acima_do_teto_so_se_ninguem_mais(chefe, fila):
    dom = date(2027, 3, 28)
    from app.db import Excecao
    with sessao() as s:  # só a Fila A trabalha neste domingo
        for u in s.query(Usuario).all():
            if u.nome != "Fila A":
                s.add(Excecao(usuario_id=u.id, data=dom.isoformat(), disponivel=False, motivo="teste"))
    _gravar(_reserva(95020, "09:00", "15:00", dom), _reserva(95021, "16:00", "19:00", dom, sala=2139))
    escala.distribuir_dia(dom)
    assert _quem(95021) == ["Fila A"]
    a = next(x for x in chefe.get(f"/api/agenda?data={dom}").json()["agendamentos"] if x["conexa_id"] == 95021)
    c = next(c for c in a["candidatos"] if c["nome"] == "Fila A")
    assert c["apto"] and "teto" in c["motivo"]


def test_teto_zero_desliga(chefe, fila):
    dom = date(2027, 4, 4)
    ajustes.gravar({"teto_horas_dia": "0"})
    try:
        _gravar(_reserva(95030, "09:00", "15:00", dom), _reserva(95031, "16:00", "19:00", dom, sala=2139))
        escala.distribuir_dia(dom)
        assert _quem(95031) == ["Fila A"]
    finally:
        ajustes.gravar({"teto_horas_dia": "8"})


def test_ordem_so_admin(fila):
    assert entrar("ana").put("/api/equipe/ordem", json={"ids": []}).status_code == 403


def test_pessoa_nova_entra_no_fim(chefe, fila):
    with sessao() as s:  # qualquer caminho de cadastro (login local, Keycloak, primeiro admin) passa por aqui
        s.add(Usuario(sub="f:nova", nome="Fila Nova", papel="operador", nivel=1))
    lista = chefe.get("/api/usuarios").json()
    ativos = [u for u in lista if u["ativo"]]
    assert ativos[-1]["nome"] == "Fila Nova" and ativos[-1]["prioridade"] == max(u["prioridade"] for u in lista)
