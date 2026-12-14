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
    from app import ajustes
    ajustes.gravar({"turno_max_horas": "4", "turno_passagem_min": "15"})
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


# ------------------------------------------------------------------ Task 2: turnos
TER = date(2027, 3, 2)   # terça
SAB = date(2027, 3, 6)   # sábado: só a equipe deste arquivo trabalha


def _ag_solto(ini, fim, dia=TER):
    from datetime import datetime
    return Agendamento(inicio=datetime.fromisoformat(f"{dia}T{ini}"), fim=datetime.fromisoformat(f"{dia}T{fim}"))


def test_divide_em_turnos():
    t = escala.turnos(_ag_solto("08:00", "18:00"), 240, 15)
    assert [(x.indice, x.total, f"{x.inicio:%H:%M}", f"{x.fim:%H:%M}") for x in t] == [
        (1, 3, "08:00", "11:35"), (2, 3, "11:20", "14:55"), (3, 3, "14:40", "18:00")]
    assert len(escala.turnos(_ag_solto("10:00", "14:00"), 240, 15)) == 1      # exatamente no limite
    dois = escala.turnos(_ag_solto("10:00", "14:01"), 240, 15)
    assert len(dois) == 2 and dois[-1].fim.strftime("%H:%M") == "14:01"


def _turnos_de(conexa_id):
    with sessao() as s:
        a = s.query(Agendamento).filter_by(conexa_id=conexa_id).one()
        return {at.turno: at.operador_id for at in a.atribuicoes}


def test_cada_turno_tem_operador_e_ninguem_emenda_dois():
    gravar(reserva(90010, 2138, "08:00", "18:00", "TIPO: Gravação", dia=TER))
    escala.distribuir_dia(TER)
    por_turno = _turnos_de(90010)
    assert sorted(por_turno) == [1, 2, 3]
    assert por_turno[1] != por_turno[2] and por_turno[2] != por_turno[3]


def test_dois_operadores_cobrem_tres_turnos():
    from app.db import DisponibilidadeSemanal, Excecao
    with sessao() as s:
        for u in s.query(Usuario).all():
            if u.nome in ("Turno Um", "Turno Dois"):
                s.add(DisponibilidadeSemanal(usuario_id=u.id, dia_semana=5, inicio="07:00", fim="23:00"))
            else:  # o resto da equipe (de outros testes) folga neste sábado
                s.add(Excecao(usuario_id=u.id, data=SAB.isoformat(), disponivel=False, motivo="teste"))
    gravar(reserva(90011, 2139, "08:00", "18:00", "TIPO: Gravação", dia=SAB))
    with sessao() as s:
        sit = escala.montar_situacao(s, SAB)
        a = s.query(Agendamento).filter_by(conexa_id=90011).one()
        aptos = {op.nome for op in sit.operadores if sit.motivo_inapto(op, a, escala.turnos(a)[0]) is None}
    assert aptos == {"Turno Um", "Turno Dois"}  # garante o cenário
    escala.distribuir_dia(SAB)
    por_turno = _turnos_de(90011)
    assert sorted(por_turno) == [1, 2, 3] and por_turno[1] == por_turno[3] != por_turno[2]


def test_turno_some_quando_reserva_encurta():
    assert sorted(_turnos_de(90010)) == [1, 2, 3]
    gravar(reserva(90010, 2138, "08:00", "11:00", "TIPO: Gravação", dia=TER))
    assert sorted(_turnos_de(90010)) == [1]
    from app.db import Historico
    with sessao() as s:
        assert any("turno" in h.texto for h in s.query(Historico).all())


def test_minha_escala_mostra_passagem(chefe):
    ana, bruno, caio = entrar("ana"), entrar("bruno"), entrar("caio")
    i = ids()
    gravar(reserva(90012, 2140, "08:00", "18:00", "TIPO: Gravação", dia=TER))
    a = ag(90012)
    for turno, nome in ((1, "Ana"), (2, "Bruno"), (3, "Caio")):
        r = chefe.put(f"/api/agendamentos/{a.id}/operadores",
                      json={"operador_ids": [i[nome]], "estado": "confirmada", "turno": turno})
        assert r.status_code == 200, r.text
    assert _turnos_de(90012) == {1: i["Ana"], 2: i["Bruno"], 3: i["Caio"]}
    item = next(x for x in bruno.get("/api/minha-escala?dias=1000").json()["agendamentos"] if x["id"] == a.id)
    t = item["meu_turno"]
    assert (t["indice"], t["total"], t["recebe_de"], t["passa_para"]) == (2, 3, "Ana", "Caio")
    assert t["inicio"].endswith("11:20:00") and t["fim"].endswith("14:55:00")
    assert t["passa_as"].endswith("14:40:00")  # a passagem começa quando o próximo turno chega
    turnos = next(x for x in chefe.get(f"/api/agenda?data={TER}").json()["agendamentos"] if x["id"] == a.id)["turnos"]
    assert [len(x["atribuicoes"]) for x in turnos] == [1, 1, 1]


def test_banco_antigo_aceita_mesma_pessoa_em_dois_turnos(tmp_path):
    import os
    import sqlite3
    import subprocess
    db = tmp_path / "antigo.db"
    con = sqlite3.connect(db)
    con.executescript("""
      CREATE TABLE usuarios (id INTEGER PRIMARY KEY, sub VARCHAR(80), nome VARCHAR(120), email VARCHAR(200),
        papel VARCHAR(20), opera BOOLEAN, nivel INTEGER, telefone VARCHAR(40), ativo BOOLEAN, criado_em DATETIME);
      CREATE TABLE agendamentos (id INTEGER PRIMARY KEY, origem VARCHAR(20), conexa_id INTEGER UNIQUE,
        inicio DATETIME, fim DATETIME);
      CREATE TABLE atribuicoes (id INTEGER PRIMARY KEY, agendamento_id INTEGER REFERENCES agendamentos(id),
        operador_id INTEGER REFERENCES usuarios(id), estado VARCHAR(20), origem VARCHAR(20), ciente_em DATETIME,
        criado_em DATETIME, UNIQUE (agendamento_id, operador_id));
      INSERT INTO usuarios (id, sub, nome) VALUES (1, 'x', 'Ana');
      INSERT INTO agendamentos (id, origem, inicio, fim) VALUES (1, 'manual', '2027-03-02 08:00', '2027-03-02 18:00');
      INSERT INTO atribuicoes (agendamento_id, operador_id, estado, origem, criado_em)
        VALUES (1, 1, 'confirmada', 'manual', '2026-12-01 10:00');""")
    con.commit()
    con.close()
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db.as_posix()}", "ESCALA_DATA_DIR": str(tmp_path)}
    r = subprocess.run([sys.executable, "-c", "from app.db import criar_tabelas; criar_tabelas(); criar_tabelas()"],
                       env=env, capture_output=True, text=True, cwd=Path(__file__).resolve().parent.parent)
    assert r.returncode == 0, r.stderr
    con = sqlite3.connect(db)
    assert con.execute("SELECT turno, estado FROM atribuicoes").fetchall() == [(1, "confirmada")]  # dado preservado
    con.execute("INSERT INTO atribuicoes (agendamento_id, operador_id, estado, turno, origem, criado_em) "
                "VALUES (1, 1, 'sugerida', 3, 'automatica', '2026-12-01 10:00')")
    con.commit()
    try:
        con.execute("INSERT INTO atribuicoes (agendamento_id, operador_id, estado, turno, origem, criado_em) "
                    "VALUES (1, 1, 'x', 3, 'automatica', '2026-12-01 10:00')")
        raise AssertionError("o mesmo operador no mesmo turno deveria ser recusado")
    except sqlite3.IntegrityError:
        pass


def test_config_dos_turnos_valida(chefe):
    assert chefe.put("/api/config", json={"turno_max_horas": "-1"}).status_code == 400
    assert chefe.put("/api/config", json={"turno_max_horas": "quatro"}).status_code == 400
    assert chefe.put("/api/config", json={"turno_passagem_min": "-5"}).status_code == 400
    r = chefe.put("/api/config", json={"turno_max_horas": "4,5", "turno_passagem_min": "10"})
    assert r.status_code == 200 and r.json()["turno_max_horas"] == "4.5"
    assert len(escala.turnos(_ag_solto("08:00", "18:00"))) == 3  # 600 / 270 → 3 turnos
    chefe.put("/api/config", json={"turno_max_horas": "4", "turno_passagem_min": "15"})


# ------------------------------------------------------------------ Task 3: descrição completa
QUA = date(2027, 3, 3)  # quarta
BRIEF = "TIPO: Gravação 4k\nPESSOAS: 3\nBRIEFING: Terá teleprompter; Enviar para: rodrigo@exemplo.com.br (61) 98177-1977"


def test_partes_descricao():
    assert conexa.partes_descricao("TIPO: Live\nPESSOAS: 2\nBRIENFING: Live pelo Instagram") == [
        ("TIPO", "Live"), ("PESSOAS", "2"), ("BRIENFING", "Live pelo Instagram")]
    assert conexa.partes_descricao("SOMENTE O ESPAÇO") == [("", "SOMENTE O ESPAÇO")]
    assert conexa.partes_descricao("") == []
    assert conexa.partes_descricao("Obs: ver http://x.com/a:b") == [("Obs", "ver http://x.com/a:b")]


def test_descricao_integral_para_escalado(chefe):
    caio = entrar("caio")
    gravar(reserva(90020, 2138, "10:00", "12:00", BRIEF, dia=QUA, cliente="ABDE"))
    a = ag(90020)
    chefe.put(f"/api/agendamentos/{a.id}/operadores", json={"operador_ids": [ids()["Caio"]], "estado": "confirmada"})
    item = next(x for x in caio.get("/api/minha-escala?dias=1000").json()["agendamentos"] if x["id"] == a.id)
    assert "rodrigo@exemplo.com.br" in item["observacoes"] and "98177-1977" in item["observacoes"]
    assert ["BRIEFING", "Terá teleprompter; Enviar para: rodrigo@exemplo.com.br (61) 98177-1977"] in item["descricao"]


def test_outro_operador_nao_ve():
    ana = entrar("ana")
    assert ana.get(f"/api/agenda?data={QUA}").status_code == 403
    assert all(x["conexa_id"] != 90020 for x in ana.get("/api/minha-escala?dias=1000").json()["agendamentos"])


def test_visitantes_da_reserva():
    gravar({**reserva(90021, 2139, "14:00", "15:00", "TIPO: Live", dia=QUA), "visitantes": "Maria; João"})
    assert ag(90021).visitantes == "Maria; João"


def test_tela_atualizada_depois_do_deploy(chefe):
    # sem isto o navegador guarda o app.js antigo por estimativa e o operador fica com a tela velha
    r = chefe.get("/static/js/app.js")
    assert r.status_code == 200 and "no-cache" in r.headers.get("cache-control", "")


# ------------------------------------------------------------------ correções da revisão final
QUI = date(2027, 3, 4)  # quinta


def _gravacao_manual(chefe, ini="08:00", fim="18:00", dia=QUI):
    r = chefe.post("/api/agendamentos", json={"sala": "Sala Manual", "cliente": "Teste", "tipo": "Gravação",
                                               "inicio": f"{dia}T{ini}:00", "fim": f"{dia}T{fim}:00"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_editar_horario_tira_quem_ficou_sem_turno(chefe):
    caio = entrar("caio")
    aid = _gravacao_manual(chefe)
    chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Caio"]], "turno": 3})
    r = chefe.patch(f"/api/agendamentos/{aid}", json={"fim": f"{QUI}T11:00:00"}).json()
    assert r["atribuicoes"] == [] and len(r["turnos"]) == 1
    assert all(x["id"] != aid for x in caio.get("/api/minha-escala?dias=1000").json()["agendamentos"])
    hist = " ".join(h["texto"] for h in chefe.get("/api/historico").json())
    assert "Caio saiu do turno 3" in hist


def test_mudar_limite_tira_quem_ficou_sem_turno(chefe):
    aid = _gravacao_manual(chefe, dia=date(2027, 3, 5))
    chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Caio"]], "turno": 2})
    chefe.put("/api/config", json={"turno_max_horas": "0"})
    try:
        with sessao() as s:
            assert s.get(Agendamento, aid).atribuicoes == []
    finally:
        chefe.put("/api/config", json={"turno_max_horas": "4"})


def test_reserva_que_vira_so_espaco_perde_o_operador(chefe):
    gravar(reserva(90030, 2140, "10:00", "12:00", "TIPO: Live", dia=QUI))
    a = ag(90030)
    chefe.put(f"/api/agendamentos/{a.id}/operadores", json={"operador_ids": [ids()["Caio"]]})
    assert n_atribuicoes(90030) == 1
    gravar(reserva(90030, 2140, "10:00", "12:00", "SOMENTE O ESPAÇO", dia=QUI))
    assert n_atribuicoes(90030) == 0
    assert "não precisa mais de operador" in " ".join(h["texto"] for h in chefe.get("/api/historico").json())


def test_palavras_so_valem_inteiras():
    assert conexa.classificar_sem_operador("BRIEFING: para isso o espaço deve estar montado") == ""
    assert conexa.classificar_sem_operador("Cliente pediu: não deixar sem operador") == ""
    assert conexa.classificar_sem_operador("Reserva: apenas o espaço.") == "espaco"


def test_falta_operador_conta_por_turno(chefe):
    aid = _gravacao_manual(chefe, dia=date(2027, 3, 8))
    chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Ana"]], "turno": 1})
    a = next(x for x in chefe.get("/api/agenda?data=2027-03-08").json()["agendamentos"] if x["id"] == aid)
    assert a["falta_operador"] is True  # turnos 2 e 3 vazios
    chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Caio"]], "turno": 2})
    chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Ana"]], "turno": 3})
    a = next(x for x in chefe.get("/api/agenda?data=2027-03-08").json()["agendamentos"] if x["id"] == aid)
    assert a["falta_operador"] is False


def test_contatos_nao_vao_para_o_log_de_erro_do_banco():
    from app.db import engine
    assert engine.hide_parameters is True
    gravar(reserva(90031, 2138, "10:00", "11:00", "TIPO: " + "x" * 300 + "\nPESSOAS: " + "9" * 300, dia=QUI))
    a = ag(90031)
    assert len(a.tipo) <= 80 and len(a.pessoas) <= 120  # tamanhos das colunas


def test_ciente_vale_para_todos_os_turnos_da_pessoa(chefe):
    caio = entrar("caio")
    aid = _gravacao_manual(chefe, dia=date(2027, 3, 9))
    for t in (1, 3):
        chefe.put(f"/api/agendamentos/{aid}/operadores", json={"operador_ids": [ids()["Caio"]], "turno": t})
    assert caio.post("/api/minha-escala/ciente", json={"agendamento_id": aid}).status_code == 200
    with sessao() as s:
        assert all(at.ciente_em for at in s.get(Agendamento, aid).atribuicoes)


def test_turno_curto_demais_e_recusado(chefe):
    assert chefe.put("/api/config", json={"turno_max_horas": "0.5"}).status_code == 400
    assert chefe.put("/api/config", json={"turno_max_horas": "4", "turno_passagem_min": "120"}).status_code == 400
