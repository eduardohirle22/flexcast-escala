"""Teste de ponta a ponta: login, equipe, disponibilidade, sincronização com o Conexa (simulado),
distribuição automática, confirmação, visão do operador e cancelamentos."""
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

TMP = tempfile.mkdtemp(prefix="escala-teste-")
os.environ.update(ESCALA_DATA_DIR=TMP, SYNC_DESLIGADO="1", ADMIN_EMAIL="chefe@teste.com",
                  ADMIN_SENHA="senha-chefe-1", ADMIN_NOME="Chefe Teste")
os.environ.pop("DATABASE_URL", None)
os.environ.pop("CONEXA_TOKEN", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

import mock_conexa  # noqa: E402
from app import conexa, escala  # noqa: E402
from app.db import agora, sessao, Usuario  # noqa: E402
from app.main import app  # noqa: E402

HOJE = agora().date()
mock_conexa.dados["reservas"] = mock_conexa.reservas_padrao(HOJE)
conexa.TRANSPORTE_TESTE = httpx.ASGITransport(app=mock_conexa.app)


def cliente(email=None, senha=None):
    c = TestClient(app)
    c.__enter__()
    if email:
        r = c.post("/api/login", json={"email": email, "senha": senha})
        assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="module")
def chefe():
    return cliente("chefe@teste.com", "senha-chefe-1")


def todos_os_dias(ini, fim):
    return [{"dia_semana": d, "inicio": ini, "fim": fim} for d in range(7)]


def test_login(chefe):
    anon = cliente()
    assert anon.get("/api/me").status_code == 401
    assert anon.post("/api/login", json={"email": "chefe@teste.com", "senha": "errada"}).status_code == 401
    assert chefe.get("/api/me").json()["papel"] == "chefe"
    assert anon.get("/").status_code == 200
    assert anon.get("/static/js/app.js").status_code == 200


def test_equipe_e_disponibilidade(chefe):
    # o chefe não opera neste teste
    me = chefe.get("/api/me").json()
    assert chefe.patch(f"/api/usuarios/{me['id']}", json={"opera": False}).status_code == 200
    for nome, nivel in (("Ana", 1), ("Bruno", 2), ("Caio", 3)):
        r = chefe.post("/api/usuarios", json={"nome": nome, "email": f"{nome.lower()}@teste.com",
                                              "senha": "senha-op-123", "nivel": nivel, "telefone": "62 99999-0000"})
        assert r.status_code == 200, r.text
    ids = {u["nome"]: u["id"] for u in chefe.get("/api/usuarios").json()}
    assert chefe.put(f"/api/disponibilidade/semanal?usuario_id={ids['Ana']}", json=todos_os_dias("07:00", "23:59")).status_code == 200
    assert chefe.put(f"/api/disponibilidade/semanal?usuario_id={ids['Bruno']}", json=todos_os_dias("07:00", "16:00")).status_code == 200
    # Caio: tarde e noite
    assert chefe.put(f"/api/disponibilidade/semanal?usuario_id={ids['Caio']}", json=todos_os_dias("12:00", "24:00")).status_code == 200
    # operador não mexe na disponibilidade dos outros nem vê rotas do chefe
    ana = cliente("ana@teste.com", "senha-op-123")
    assert ana.get(f"/api/disponibilidade?usuario_id={ids['Bruno']}").status_code == 403
    assert ana.get("/api/usuarios").status_code == 403
    assert ana.get("/api/config").status_code == 403
    assert ana.post("/api/distribuir", json={}).status_code == 403


def test_config_sem_vazar_token(chefe):
    r = chefe.put("/api/config", json={"conexa_base_url": "http://conexa-simulado/index.php/api/v2",
                                       "conexa_token": "teste", "distribuir_ao_sincronizar": "0"})
    assert r.status_code == 200
    c = chefe.get("/api/config").json()
    assert c["conexa_token_configurado"] is True
    assert "teste" not in str({k: v for k, v in c.items() if k != "conexa_base_url"})
    # campo vazio mantém o token
    chefe.put("/api/config", json={"conexa_token": ""})
    assert chefe.get("/api/config").json()["conexa_token_configurado"] is True


def test_sincroniza_conexa(chefe):
    r = chefe.post("/api/conexa/sincronizar").json()
    assert r["ok"], r
    assert r["total"] == 8  # 7 hoje + 1 amanhã; sala comum (999) fica de fora
    pedido = mock_conexa.pedidos[-1]
    assert pedido["roomId[]"] == "2138,2139,2140,2130"
    assert pedido["bookingDateTimeFrom"].endswith("-03:00") and "T00:00:00" in pedido["bookingDateTimeFrom"]
    ag = chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]
    assert len(ag) == 7
    por_id = {a["conexa_id"]: a for a in ag}
    assert por_id[848]["cancelado"] is True
    assert por_id[817]["cliente"] == "Cliente Alfa"
    assert por_id[817]["tipo"] == "Live" and por_id[817]["nivel_exigido"] == 2
    assert por_id[757]["nivel_exigido"] == 2  # transmissão
    assert por_id[877]["nivel_exigido"] == 1
    assert por_id[757]["inicio"].endswith("21:30:00")
    # sincronizar de novo não duplica
    chefe.post("/api/conexa/sincronizar")
    assert len(chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]) == 7


def _sem_sobreposicao(ags, folga=timedelta(minutes=30)):
    por_op = {}
    for a in ags:
        if a["cancelado"]:
            continue
        for t in a["atribuicoes"]:
            por_op.setdefault(t["operador"], []).append(
                (datetime.fromisoformat(a["inicio"]) - folga, datetime.fromisoformat(a["fim"]) + folga))
    for op, js in por_op.items():
        js.sort()
        for (a1, b1), (a2, b2) in zip(js, js[1:]):
            assert a2 >= b1, f"{op} escalado em horários sobrepostos"


def test_distribuicao(chefe):
    r = chefe.post("/api/distribuir", json={"data": str(HOJE)}).json()
    assert r["estado"] == "sugerida"
    ag = chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]
    niveis = {"Ana": 1, "Bruno": 2, "Caio": 3}
    for a in ag:
        if a["cancelado"]:
            assert a["atribuicoes"] == []
            continue
        for t in a["atribuicoes"]:
            assert t["estado"] == "sugerida"
            assert niveis[t["operador"]] >= a["nivel_exigido"], a
    _sem_sobreposicao(ag)
    por_id = {a["conexa_id"]: a for a in ag}
    # live das 13h exige N2: Bruno só vai até 16h, então tem que ser o Caio
    assert [t["operador"] for t in por_id[817]["atribuicoes"]] == ["Caio"]
    # transmissão 21:30–23:59 exige N2 e vai até 00:29 com o pós-gravação: Caio (até 24h) não cobre
    assert por_id[757]["atribuicoes"] == []
    # 17:30 no MesaCast: Ana e Caio ainda estão no pós-gravação das 17h, Bruno já saiu
    assert por_id[869]["atribuicoes"] == []
    assert {x["agendamento_id"] for x in r["sem_operador"]} == {por_id[757]["id"], por_id[869]["id"]}
    # 08:00 no Flex (até 17h) e 08:00 no HexaCast: Ana e Bruno, um em cada
    manha = {por_id[877]["atribuicoes"][0]["operador"], por_id[868]["atribuicoes"][0]["operador"]}
    assert manha == {"Ana", "Bruno"}
    # candidatos explicam por que alguém não serve
    cand = {c["nome"]: c for c in por_id[817]["candidatos"]}
    assert cand["Ana"]["apto"] is False and "nível" in cand["Ana"]["motivo"]


def test_confirmacao_e_visao_do_operador(chefe):
    antes = cliente("caio@teste.com", "senha-op-123").get("/api/minha-escala").json()["agendamentos"]
    assert antes == []  # sugestão ainda não aparece para o operador
    n = chefe.post("/api/confirmar-sugestoes", json={"data": str(HOJE)}).json()["confirmadas"]
    assert n == 4
    caio = cliente("caio@teste.com", "senha-op-123")
    minhas = caio.get("/api/minha-escala").json()["agendamentos"]
    assert any(a["conexa_id"] == 817 for a in minhas)
    alvo = next(a for a in minhas if a["conexa_id"] == 817)
    assert caio.post("/api/minha-escala/ciente", json={"agendamento_id": alvo["id"]}).status_code == 200
    a = next(a for a in chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"] if a["conexa_id"] == 817)
    assert a["atribuicoes"][0]["ciente"]
    # operador não pode marcar ciente em gravação que não é dele
    ana = cliente("ana@teste.com", "senha-op-123")
    assert ana.post("/api/minha-escala/ciente", json={"agendamento_id": alvo["id"]}).status_code == 404


def test_troca_manual_e_aviso_de_conflito(chefe):
    ids = {u["nome"]: u["id"] for u in chefe.get("/api/usuarios").json()}
    ag = {a["conexa_id"]: a for a in chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]}
    # chefe força Ana (N1) na live que exige N2 → fica registrado e aparece aviso
    r = chefe.put(f"/api/agendamentos/{ag[817]['id']}/operadores", json={"operador_ids": [ids["Ana"]]})
    assert r.status_code == 200
    a = next(x for x in chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"] if x["conexa_id"] == 817)
    assert a["atribuicoes"][0]["operador"] == "Ana"
    assert any("nível" in av for av in a["avisos"])
    # volta para o Caio
    chefe.put(f"/api/agendamentos/{ag[817]['id']}/operadores", json={"operador_ids": [ids["Caio"]]})


def test_folga_gera_aviso(chefe):
    ids = {u["nome"]: u["id"] for u in chefe.get("/api/usuarios").json()}
    ag = chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]
    escalado = next(t for a in ag if not a["cancelado"] for t in a["atribuicoes"])
    nome = escalado["operador"]
    bruno = cliente(f"{nome.lower()}@teste.com", "senha-op-123")
    r = bruno.post("/api/disponibilidade/excecoes", json={"data": str(HOJE), "motivo": "médico"})
    assert r.status_code == 200, r.text
    ag = chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]
    assert any(f"{nome}: fora da disponibilidade" in av for a in ag for av in a.get("avisos", []))
    bruno.delete(f"/api/disponibilidade/excecoes/{r.json()['id']}")


def test_janelas_com_excecoes():
    with sessao() as s:
        uid = s.query(Usuario).filter_by(nome="Ana").one().id
    c = cliente("ana@teste.com", "senha-op-123")
    dia = HOJE + timedelta(days=3)
    c.post("/api/disponibilidade/excecoes", json={"data": str(dia), "inicio": "10:00", "fim": "12:00"})
    c.post("/api/disponibilidade/excecoes", json={"data": str(dia), "disponivel": True, "inicio": "05:00", "fim": "06:00"})
    with sessao() as s:
        j = [(a.strftime("%H:%M"), b.strftime("%H:%M")) for a, b in escala.janelas_do_dia(s, uid, dia)]
    assert j == [("05:00", "06:00"), ("07:00", "10:00"), ("12:00", "23:59")]
    assert c.post("/api/disponibilidade/excecoes", json={"data": str(dia), "inicio": "12:00"}).status_code == 400


def test_cancelamento_e_mudanca_no_conexa(chefe):
    reservas = mock_conexa.dados["reservas"]
    r817 = next(r for r in reservas if r["bookingId"] == 817)
    r817.update(status="cancelled", isActive=False)
    r869 = next(r for r in reservas if r["bookingId"] == 869)
    r869["finalTime"] = r869["finalTime"].replace("19:00", "20:00")
    reservas[:] = [r for r in reservas if r["bookingId"] != 861]  # some do Conexa
    r = chefe.post("/api/conexa/sincronizar").json()
    assert r["ok"] and r["cancelados"] == 2 and r["alterados"] == 1, r
    ag = {a["conexa_id"]: a for a in chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]}
    assert ag[817]["cancelado"] and ag[869]["fim"].endswith("20:00:00")
    hist = " ".join(h["texto"] for h in chefe.get("/api/historico").json())
    assert "cancelou" in hist and "sumiu do Conexa" in hist
    # o operador vê a gravação como cancelada na escala dele
    minhas = cliente("caio@teste.com", "senha-op-123").get("/api/minha-escala").json()["agendamentos"]
    assert any(a["conexa_id"] == 817 and a["cancelado"] for a in minhas)


def test_gravacao_manual(chefe):
    r = chefe.post("/api/agendamentos", json={"sala": "Externa", "cliente": "Evento do prédio",
                                              "inicio": f"{HOJE + timedelta(days=2)}T18:00:00",
                                              "fim": f"{HOJE + timedelta(days=2)}T20:00:00", "tipo": "Live"})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["origem"] == "manual" and a["nivel_exigido"] >= 2  # "externa" pede 3 no padrão
    assert chefe.patch(f"/api/agendamentos/{a['id']}", json={"operadores_necessarios": 2}).status_code == 200
    d = chefe.post("/api/distribuir", json={"data": str(HOJE + timedelta(days=2))}).json()
    assert len(d["atribuidos"]) + len(d["sem_operador"]) >= 1
    assert chefe.delete(f"/api/agendamentos/{a['id']}").status_code == 200
    ag_conexa = chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"][0]
    assert chefe.delete(f"/api/agendamentos/{ag_conexa['id']}").status_code == 400


def test_conexa_sem_acesso(chefe):
    chefe.put("/api/config", json={"conexa_token": "errado"})
    r = chefe.post("/api/conexa/sincronizar").json()
    assert not r["ok"] and "recusou" in r["erro"]
    chefe.put("/api/config", json={"conexa_token": "teste"})
