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
    # aqui se testa a fila pura; o equilíbrio na semana tem seus próprios testes (test_equilibrio.py)
    ajustes.gravar({"turno_max_horas": "0", "teto_horas_dia": "8", "equilibrio_semana_horas": "0"})
    yield
    ajustes.gravar({"equilibrio_semana_horas": "4"})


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
    a = next(x for x in chefe.get(f"/api/agenda?data={dom}").json()["agendamentos"] if x["conexa_id"] == 95010)
    c = next(c for c in a["candidatos"] if c["nome"] == "Fila A")
    assert "teto" not in c["motivo"]  # a gravação que ela já tem não conta duas vezes


def test_ninguem_passa_do_teto_sozinho(chefe, fila):
    """Sem ninguém dentro do teto, a gravação fica sem operador (o admin decide) — nunca sobrecarrega."""
    dom = date(2027, 3, 28)
    from app.db import Excecao
    with sessao() as s:  # só a Fila A trabalha neste domingo
        for u in s.query(Usuario).all():
            if u.nome != "Fila A":
                s.add(Excecao(usuario_id=u.id, data=dom.isoformat(), disponivel=False, motivo="teste"))
    _gravar(_reserva(95020, "09:00", "15:00", dom), _reserva(95021, "16:00", "19:00", dom, sala=2139))
    r = escala.distribuir_dia(dom)
    assert _quem(95020) == ["Fila A"] and _quem(95021) == []
    assert any(x["agendamento_id"] for x in r["sem_operador"])
    a = next(x for x in chefe.get(f"/api/agenda?data={dom}").json()["agendamentos"] if x["conexa_id"] == 95021)
    c = next(c for c in a["candidatos"] if c["nome"] == "Fila A")
    assert c["apto"] is False and "teto" in c["motivo"]


def test_admin_so_opera_depois_dos_operadores(chefe, fila):
    from app.db import DisponibilidadeSemanal, Excecao
    dom = date(2027, 4, 11)
    with sessao() as s:
        adm = s.query(Usuario).filter_by(nome="Fila Admin").first()
        if not adm:
            adm = Usuario(sub="f:adm", nome="Fila Admin", papel="chefe", opera=True, nivel=3)
            s.add(adm)
            s.flush()
            s.add(DisponibilidadeSemanal(usuario_id=adm.id, dia_semana=6, inicio="07:00", fim="23:00"))
        adm_id = adm.id
    # mesmo em 1º na fila, o admin vem depois de qualquer operador
    chefe.put("/api/equipe/ordem", json={"ids": [adm_id] + [fila[n] for n in FILA]})
    _gravar(_reserva(95040, "10:00", "12:00", dom))
    escala.distribuir_dia(dom)
    assert _quem(95040) == ["Fila A"]
    with sessao() as s:  # operadores de folga → aí sim o admin
        for u in s.query(Usuario).all():
            if u.papel != "chefe":
                s.add(Excecao(usuario_id=u.id, data=dom.isoformat(), disponivel=False, motivo="teste"))
    escala.distribuir_dia(dom, refazer_sugestoes=True)
    assert _quem(95040) == ["Fila Admin"]
    chefe.put("/api/equipe/ordem", json={"ids": [fila[n] for n in FILA]})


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
    ops = [u for u in lista if u["ativo"] and u["papel"] != "chefe"]  # admins vêm depois, sempre
    assert ops[-1]["nome"] == "Fila Nova" and ops[-1]["prioridade"] == max(u["prioridade"] for u in lista)
    assert all(u["papel"] == "chefe" for u in lista[len(ops):] if u["ativo"])


# ------------------------------------------------------------------ Task 3: avisos de mudança
TER = date(2027, 4, 6)  # terça


def _r(bid, ini="10:00", fim="12:00", notes="TIPO: Gravação", cliente="Cliente Aviso", status="paid", sala=2140):
    r = _reserva(bid, ini, fim, TER, sala=sala, notes=notes)
    return {**r, "customerName": cliente, "status": status}


def _meu(op, conexa_id):
    return next((x for x in op.get("/api/minha-escala?dias=1000").json()["agendamentos"]
                 if x["conexa_id"] == conexa_id), None)


def _escalar_caio(chefe, conexa_id):
    with sessao() as s:
        aid = s.query(Agendamento).filter_by(conexa_id=conexa_id).one().id
    chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Caio"]], "estado": "confirmada"})
    return aid


def test_reserva_nova_nao_avisa(chefe):
    caio = entrar("caio")
    _gravar(_r(96000))
    _escalar_caio(chefe, 96000)
    assert _meu(caio, 96000)["meu_aviso"] == ""


def test_mudanca_de_horario_avisa_e_pede_ciente(chefe):
    caio = entrar("caio")
    _gravar(_r(96001))
    aid = _escalar_caio(chefe, 96001)
    assert caio.post("/api/minha-escala/ciente", json={"agendamento_id": aid}).status_code == 200
    _gravar(_r(96001, "14:00", "16:00"))
    item = _meu(caio, 96001)
    assert "Horário mudou" in item["meu_aviso"] and "10:00–12:00" in item["meu_aviso"] and "14:00–16:00" in item["meu_aviso"]
    assert all(at["ciente"] is None for at in item["atribuicoes"])


def test_estudio_e_descricao_mudados_avisam(chefe):
    caio = entrar("caio")
    _gravar(_r(96002))
    aid = _escalar_caio(chefe, 96002)
    _gravar(_r(96002, notes="TIPO: Gravação\nBRIEFING: trazer teleprompter", sala=2139))
    aviso = _meu(caio, 96002)["meu_aviso"]
    assert "Estúdio mudou" in aviso and "descrição da reserva mudou" in aviso
    # tira o Caio: a reserva agora está em outra sala no mesmo horário das próximas (uma sala por vez)
    chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": []})


def test_cancelamento_avisa(chefe):
    caio = entrar("caio")
    _gravar(_r(96003))
    aid = _escalar_caio(chefe, 96003)
    _gravar(_r(96003, status="cancelled"))
    item = _meu(caio, 96003)
    assert item["cancelado"] is True and "Cancelada" in item["meu_aviso"]
    caio.post("/api/minha-escala/ciente", json={"agendamento_id": aid})
    assert _meu(caio, 96003) is None  # depois do ciente, a cancelada sai da Minha escala


def test_troca_so_de_cliente_nao_avisa(chefe):
    caio = entrar("caio")
    _gravar(_r(96004))
    _escalar_caio(chefe, 96004)
    _gravar(_r(96004, cliente="Outro Nome"))
    assert _meu(caio, 96004)["meu_aviso"] == ""


def test_ciente_limpa_aviso(chefe):
    caio = entrar("caio")
    _gravar(_r(96005))
    aid = _escalar_caio(chefe, 96005)
    _gravar(_r(96005, "11:00", "12:00"))
    assert _meu(caio, 96005)["meu_aviso"]
    caio.post("/api/minha-escala/ciente", json={"agendamento_id": aid})
    assert _meu(caio, 96005)["meu_aviso"] == ""


def test_admin_muda_horario_manual_avisa(chefe):
    caio = entrar("caio")
    r = chefe.post("/api/agendamentos", json={"sala": "Sala Manual", "cliente": "X", "tipo": "Gravação",
                                               "inicio": f"{TER}T08:00:00", "fim": f"{TER}T09:00:00"}).json()
    chefe.put(f"/api/agendamentos/{r['id']}/operadores", json={"operador_ids": [ids()["Caio"]]})
    chefe.patch(f"/api/agendamentos/{r['id']}", json={"inicio": f"{TER}T08:30:00", "fim": f"{TER}T09:30:00"})
    item = next(x for x in caio.get("/api/minha-escala?dias=1000").json()["agendamentos"] if x["id"] == r["id"])
    assert "Horário mudou" in item["meu_aviso"]


# ------------------------------------------------------------------ correções da revisão (avisos)
def test_aviso_mostra_o_que_a_pessoa_viu_e_o_horario_atual(chefe):
    caio = entrar("caio")
    _gravar(_r(96100))
    aid = _escalar_caio(chefe, 96100)
    caio.post("/api/minha-escala/ciente", json={"agendamento_id": aid})
    for h in ("11", "12", "13", "14", "15", "16"):
        _gravar(_r(96100, f"{h}:00", f"{int(h) + 2}:00"))
    aviso = _meu(caio, 96100)["meu_aviso"]
    assert aviso.count("Horário mudou") == 1 and "10:00–12:00" in aviso and "16:00–18:00" in aviso


def test_cancela_e_reativa_nao_acumula(chefe):
    caio = entrar("caio")
    _gravar(_r(96101))
    aid = _escalar_caio(chefe, 96101)
    caio.post("/api/minha-escala/ciente", json={"agendamento_id": aid})
    for _ in range(3):
        _gravar(_r(96101, status="cancelled"))
        _gravar(_r(96101))
    assert _meu(caio, 96101)["meu_aviso"] == ""  # voltou a ser o que ele já viu


def test_quem_sai_do_turno_e_avisado(chefe):
    ana = entrar("ana")
    ajustes.gravar({"turno_max_horas": "4"})
    try:
        _gravar(_r(96102, "08:00", "16:00"))
        with sessao() as s:
            aid = s.query(Agendamento).filter_by(conexa_id=96102).one().id
        chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Caio"]], "turno": 1})
        chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Ana"]], "turno": 2})
        _gravar(_r(96102, "08:00", "11:00"))
    finally:
        ajustes.gravar({"turno_max_horas": "0"})
    saidas = ana.get("/api/minha-escala?dias=1000").json()["saidas"]
    s = next(x for x in saidas if "08:00" in x["texto"] and "06/04" in x["texto"])
    assert "Você saiu" in s["texto"]
    assert ana.post(f"/api/minha-escala/saidas/{s['id']}/visto").status_code == 200
    assert all(x["id"] != s["id"] for x in ana.get("/api/minha-escala?dias=1000").json()["saidas"])
    assert entrar("caio").post(f"/api/minha-escala/saidas/{s['id']}/visto").status_code == 404  # só a própria


def test_so_espaco_avisa_quem_sai(chefe):
    caio = entrar("caio")
    _gravar(_r(96103, "17:00", "18:00"))
    _escalar_caio(chefe, 96103)
    _gravar(_r(96103, "17:00", "18:00", notes="SOMENTE O ESPAÇO"))
    assert any("não precisa mais de operador" in x["texto"]
               for x in caio.get("/api/minha-escala?dias=1000").json()["saidas"])


def test_sugerido_nao_recebe_aviso_antigo(chefe):
    caio = entrar("caio")
    _gravar(_r(96104, "19:00", "20:00"))
    with sessao() as s:
        aid = s.query(Agendamento).filter_by(conexa_id=96104).one().id
    chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Caio"]], "estado": "sugerida"})
    _gravar(_r(96104, "20:00", "21:00"))
    chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Caio"]], "estado": "confirmada"})
    assert _meu(caio, 96104)["meu_aviso"] == ""


def test_cancelada_vista_nao_volta(chefe):
    caio = entrar("caio")
    _gravar(_r(96105, "21:00", "22:00"))
    aid = _escalar_caio(chefe, 96105)
    _gravar(_r(96105, "21:00", "22:00", status="cancelled"))
    caio.post("/api/minha-escala/ciente", json={"agendamento_id": aid})
    _gravar(_r(96105, "20:00", "22:00", status="cancelled"))
    assert _meu(caio, 96105) is None


def test_reserva_que_some_tem_aviso_neutro(chefe):
    caio = entrar("caio")
    dia = date(2027, 5, 4)
    _gravar(_reserva(96106, "10:00", "11:00", dia))
    _escalar_caio(chefe, 96106)
    from datetime import datetime
    conexa._gravar([], {}, datetime(2027, 5, 4), datetime(2027, 5, 5), marcar_sumidas=True)
    aviso = _meu(caio, 96106)["meu_aviso"]
    assert "não aparece mais no Conexa" in aviso and "Cancelada no Conexa" not in aviso


def test_textos_do_servidor_dizem_admin():
    for arq in ("app/auth.py", "app/main.py"):
        src = (RAIZ / arq).read_text(encoding="utf-8")
        msgs = re.findall(r'(?:ErroLogin|HTTPException)\([^"\n]*"([^"\n]*)"', src)
        msgs += re.findall(r'ErroLogin\("[^"\n]*" if [^\n]* else "([^"\n]*)"', src)
        assert not [m for m in msgs if re.search(r"\bchef", m, re.I)], arq


def test_teto_invalido_recusado(chefe):
    for v in ("nan", "inf", "-1", "0.5", "30"):
        assert chefe.put("/api/config", json={"teto_horas_dia": v}).status_code == 400, v
    assert chefe.put("/api/config", json={"turno_max_horas": "nan"}).status_code == 400
