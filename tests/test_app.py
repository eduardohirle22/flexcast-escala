"""Teste de ponta a ponta com Keycloak e gwapi simulados: login OIDC (PKCE, JWKS, papéis), leitura do
Conexa pelo gwapi (HMAC, retentativa, grant, truncamento, máscara de PII), disponibilidade, distribuição
automática, confirmação, visão do operador e cancelamentos."""
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

ISSUER = "http://keycloak.teste/realms/brconnecta"
os.environ.update(
    ESCALA_DATA_DIR=tempfile.mkdtemp(prefix="escala-teste-"), SYNC_DESLIGADO="1", APP_URL="http://testserver",
    AUTH_MODO="keycloak", OIDC_ISSUER=ISSUER, OIDC_CLIENT_ID="flexcast-escala", OIDC_CLIENT_SECRET="segredo-teste", MOCK_ISSUER=ISSUER,
    GWAPI_BASE_URL="http://gwapi.teste", GWAPI_CLIENT="flexcast-escala", GWAPI_SECRET_HEX="a3f5" * 16)
os.environ.pop("DATABASE_URL", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

import mock_gwapi  # noqa: E402
import mock_keycloak  # noqa: E402
from app import ajustes, auth, conexa, escala, gwapi  # noqa: E402
from app.db import Usuario, agora, sessao  # noqa: E402
from app.main import app  # noqa: E402

HOJE = agora().date()
mock_gwapi.dados["reservas"] = mock_gwapi.reservas_padrao(HOJE)
conexa.TRANSPORTE_TESTE = httpx.ASGITransport(app=mock_gwapi.app)
auth.TRANSPORTE_TESTE = httpx.ASGITransport(app=mock_keycloak.app)
KC = TestClient(mock_keycloak.app)


def entrar(usuario: str | None) -> TestClient:
    c = TestClient(app)
    c.__enter__()
    if usuario:
        r = c.get("/auth/login", follow_redirects=False)
        assert r.status_code == 302, r.text
        r2 = KC.get(r.headers["location"] + f"&login_hint={usuario}", follow_redirects=False)
        assert r2.status_code == 302, r2.text
        r3 = c.get(r2.headers["location"], follow_redirects=False)
        assert r3.status_code == 302 and r3.headers["location"] == "/", r3.text
    return c


@pytest.fixture(scope="module", autouse=True)
def _sem_revezamento():
    # estes testes conferem a escala sem turnos (limite 0 = não divide); os turnos têm o próprio arquivo
    from app.db import criar_tabelas
    criar_tabelas()
    ajustes.gravar({"turno_max_horas": "0", "teto_horas_dia": "0"})  # sem turnos e sem teto


@pytest.fixture(scope="module")
def chefe():
    return entrar("chefe")


def ids():
    with sessao() as s:
        return {u.nome: u.id for u in s.query(Usuario)}


def todos_os_dias(ini, fim):
    return [{"dia_semana": d, "inicio": ini, "fim": fim} for d in range(7)]


# ------------------------------------------------------------------ Keycloak
def test_login_keycloak(chefe):
    anon = entrar(None)
    assert anon.get("/api/me").status_code == 401
    assert anon.get("/").status_code == 200
    me = chefe.get("/api/me").json()
    assert me["papel"] == "chefe" and me["email"] == "chefe@teste.local"
    r = anon.get("/auth/login", follow_redirects=False)
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["code_challenge_method"] == ["S256"] and q["redirect_uri"] == ["http://testserver/auth/callback"]
    assert "Content-Security-Policy" in r.headers


def test_login_sem_role_e_state_errado():
    c = TestClient(app)
    r = c.get("/auth/login", follow_redirects=False)
    r2 = KC.get(r.headers["location"] + "&login_hint=semacesso", follow_redirects=False)
    r3 = c.get(r2.headers["location"], follow_redirects=False)
    assert r3.status_code == 403 and "não tem acesso" in r3.text
    assert c.get("/api/me").status_code == 401
    # state adulterado
    r = c.get("/auth/login", follow_redirects=False)
    r2 = KC.get(r.headers["location"] + "&login_hint=ana", follow_redirects=False)
    errado = r2.headers["location"].replace("state=", "state=x")
    assert c.get(errado, follow_redirects=False).status_code == 403
    # callback sem o cookie temporário (outro navegador)
    r = c.get("/auth/login", follow_redirects=False)
    r2 = KC.get(r.headers["location"] + "&login_hint=ana", follow_redirects=False)
    assert TestClient(app).get(r2.headers["location"], follow_redirects=False).status_code == 403


def test_logout_encerra_sessao():
    c = entrar("duda")
    assert c.get("/api/me").status_code == 200
    cookie = c.cookies.get(auth.COOKIE)
    r = c.get("/auth/logout", follow_redirects=False)
    loc = r.headers["location"]
    assert loc.startswith(ISSUER + "/protocol/openid-connect/logout") and "id_token_hint=" in loc
    outro = TestClient(app)
    outro.cookies.set(auth.COOKIE, cookie)
    assert outro.get("/api/me").status_code == 401  # sessão apagada no servidor


# ------------------------------------------------------------------ equipe e disponibilidade
def test_equipe_e_disponibilidade(chefe):
    for nome in ("ana", "bruno", "caio"):
        entrar(nome)
    i = ids()
    chefe.patch(f"/api/usuarios/{i['Chefe Teste']}", json={"opera": False})
    for nome, nivel in (("Ana", 1), ("Bruno", 2), ("Caio", 3)):
        assert chefe.patch(f"/api/usuarios/{i[nome]}", json={"nivel": nivel, "telefone": "62 99999-0000"}).status_code == 200
    assert chefe.patch(f"/api/usuarios/{i['Duda']}", json={"opera": False}).status_code == 200
    assert chefe.put(f"/api/disponibilidade/semanal?usuario_id={i['Ana']}", json=todos_os_dias("07:00", "23:59")).status_code == 200
    assert chefe.put(f"/api/disponibilidade/semanal?usuario_id={i['Bruno']}", json=todos_os_dias("07:00", "16:00")).status_code == 200
    assert chefe.put(f"/api/disponibilidade/semanal?usuario_id={i['Caio']}", json=todos_os_dias("12:00", "24:00")).status_code == 200
    ana = entrar("ana")
    assert ana.get(f"/api/disponibilidade?usuario_id={i['Bruno']}").status_code == 403
    for url in ("/api/usuarios", "/api/config", "/api/historico"):
        assert ana.get(url).status_code == 403
    assert ana.post("/api/distribuir", json={}).status_code == 403
    assert ana.patch(f"/api/usuarios/{i['Ana']}", json={"nivel": 3}).status_code == 403
    # o primeiro login cria a disponibilidade padrão
    with sessao() as s:
        j = escala.janelas_do_dia(s, i["Duda"], HOJE - timedelta(days=HOJE.weekday()))
    assert [(a.strftime("%H:%M"), b.strftime("%H:%M")) for a, b in j] == [("07:30", "22:30")]


def test_config_sem_segredos(chefe):
    c = chefe.get("/api/config").json()
    assert c["gwapi"]["configurado"] is True and c["gwapi"]["cliente"] == "flexcast-escala"
    assert "a3f5" not in str(c)
    chefe.put("/api/config", json={"distribuir_ao_sincronizar": "0", "GWAPI_SECRET_HEX": "x"})
    assert chefe.get("/api/config").json()["distribuir_ao_sincronizar"] == "0"


# ------------------------------------------------------------------ gwapi
def test_assinatura_hmac_bate_com_o_guia():
    # mesmo cálculo do §4.7 (openssl dgst -hmac "$HMAC_KEY"), com a chave como string
    import hashlib
    import hmac as hm
    corpo = b'{"limite":10}'
    canon = "POST\n/v1/operations/list-clientes/invoke\n1753459200\nn-1\n" + hashlib.sha256(corpo).hexdigest()
    esperado = hm.new(("a3f5" * 16).encode(), canon.encode(), hashlib.sha256).hexdigest()
    assert gwapi.assinar("a3f5" * 16, "POST", "/v1/operations/list-clientes/invoke", "1753459200", "n-1", corpo) == esperado
    assert gwapi.assinar("a3f5" * 16, "POST", "/v1/operations/x/invoke", "1", "n", corpo) != \
        gwapi.assinar("a3f5" * 16, "POST", "/v1/operations/x/invoke?version=2", "1", "n", corpo)


def test_sincroniza_pelo_gwapi(chefe):
    mock_gwapi.chamadas.clear()
    r = chefe.post("/api/conexa/sincronizar").json()
    assert r["ok"], r
    assert r["total"] == 8  # 7 hoje + 1 amanhã; sala comum (999) fica fora do grant
    ch = mock_gwapi.chamadas
    assert ch[0]["slug"] == mock_gwapi.OP_RESERVAS and ch[0]["query"] == {}
    assert ch[0]["corpo"] == f'{{"de":"{HOJE}","ate":"{HOJE + timedelta(days=14)}"}}'
    assert all(not c["extras"] for c in ch)  # só os 4 headers X-GWAPI-*
    assert len({c["nonce"] for c in ch}) == len(ch)
    ag = chefe.get(f"/api/agenda?data={HOJE}").json()
    assert ag["sync"]["ultimo_request_id"] == ch[0]["nonce"]
    por_id = {a["conexa_id"]: a for a in ag["agendamentos"]}
    assert len(por_id) == 7 and por_id[848]["cancelado"] is True
    assert por_id[817]["cliente"] == "Cliente Alfa"
    assert por_id[817]["tipo"] == "Live" and por_id[817]["nivel_exigido"] == 2
    assert por_id[757]["nivel_exigido"] == 2 and por_id[877]["nivel_exigido"] == 1
    obs = por_id[817]["observacoes"]
    # a descrição chega inteira para o chefe (ADR-008); o histórico do sistema nunca leva os contatos
    assert "contato@cliente.com.br" in obs and "99999-1234" in obs
    hist = " ".join(h["texto"] for h in chefe.get("/api/historico").json())
    assert "contato@cliente" not in hist and "99999-1234" not in hist
    chefe.post("/api/conexa/sincronizar")
    assert len(chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]) == 7


def test_gwapi_retentativa_com_nonce_novo(chefe, monkeypatch):
    monkeypatch.setattr(gwapi.asyncio, "sleep", _sem_espera)
    mock_gwapi.chamadas.clear()
    mock_gwapi.falhas[:] = [500, 429]
    r = chefe.post("/api/conexa/sincronizar").json()
    assert r["ok"], r
    tentativas = [c for c in mock_gwapi.chamadas if c["slug"] == mock_gwapi.OP_RESERVAS]
    assert len(tentativas) == 3 and len({c["nonce"] for c in tentativas}) == 3


async def _sem_espera(_s):
    return None


def test_gwapi_sem_grant_nao_retenta(chefe):
    mock_gwapi.chamadas.clear()
    mock_gwapi.grants.discard(mock_gwapi.OP_RESERVAS)
    try:
        r = chefe.post("/api/conexa/sincronizar").json()
    finally:
        mock_gwapi.grants.add(mock_gwapi.OP_RESERVAS)
    assert not r["ok"] and "403" in r["erro"] and "grant" in r["erro"] and "request-id" in r["erro"]
    assert len(mock_gwapi.chamadas) == 1


def test_gwapi_chave_errada(chefe, monkeypatch):
    monkeypatch.setattr(gwapi, "GWAPI_SECRET_HEX", "0" * 64)
    monkeypatch.setattr(gwapi.ClienteGwapi.__init__, "__defaults__",
                        (gwapi.GWAPI_BASE_URL, gwapi.GWAPI_CLIENT, "0" * 64, None))
    r = chefe.post("/api/conexa/sincronizar").json()
    assert not r["ok"] and "401" in r["erro"] and "NTP" in r["erro"]


def test_truncamento_maxrows_nao_cancela(chefe, monkeypatch):
    monkeypatch.setattr(conexa, "GWAPI_MAX_ROWS", 8)
    reservas = mock_gwapi.dados["reservas"]
    guardada = next(r for r in reservas if r["bookingId"] == 861)
    reservas.remove(guardada)  # "sumiu" — mas com o teto atingido não dá para concluir isso
    reservas.append(mock_gwapi._reserva(900, 2130, 40, HOJE + timedelta(days=2), "10:00", "11:00"))
    try:
        r = chefe.post("/api/conexa/sincronizar").json()
        assert r["ok"] and r["aviso"] and r["cancelados"] == 0, r
    finally:
        reservas.remove(reservas[-1])
        reservas.append(guardada)


# ------------------------------------------------------------------ escala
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
            assert t["estado"] == "sugerida" and niveis[t["operador"]] >= a["nivel_exigido"], a
    _sem_sobreposicao(ag)
    por_id = {a["conexa_id"]: a for a in ag}
    assert [t["operador"] for t in por_id[817]["atribuicoes"]] == ["Caio"]  # live N2, Bruno sai às 16h
    assert por_id[757]["atribuicoes"] == []  # 21:30–23:59 + pós vai até 00:29
    assert por_id[869]["atribuicoes"] == []  # Ana e Caio no pós-gravação das 17h
    assert {x["agendamento_id"] for x in r["sem_operador"]} == {por_id[757]["id"], por_id[869]["id"]}
    manha = {por_id[877]["atribuicoes"][0]["operador"], por_id[868]["atribuicoes"][0]["operador"]}
    assert manha == {"Ana", "Bruno"}
    cand = {c["nome"]: c for c in por_id[817]["candidatos"]}
    assert cand["Ana"]["apto"] is False and "nível" in cand["Ana"]["motivo"]


def test_confirmacao_e_visao_do_operador(chefe):
    caio = entrar("caio")
    assert caio.get("/api/minha-escala").json()["agendamentos"] == []  # sugestão não aparece
    assert chefe.post("/api/confirmar-sugestoes", json={"data": str(HOJE)}).json()["confirmadas"] == 4
    minhas = caio.get("/api/minha-escala").json()["agendamentos"]
    alvo = next(a for a in minhas if a["conexa_id"] == 817)
    assert caio.post("/api/minha-escala/ciente", json={"agendamento_id": alvo["id"]}).status_code == 200
    a = next(a for a in chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"] if a["conexa_id"] == 817)
    assert a["atribuicoes"][0]["ciente"]
    assert entrar("ana").post("/api/minha-escala/ciente", json={"agendamento_id": alvo["id"]}).status_code == 404


def test_troca_manual_e_aviso_de_conflito(chefe):
    i = ids()
    ag = {a["conexa_id"]: a for a in chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]}
    # a Ana está no Studio Flex 08–17: a Live das 13–17 em outra sala seria operar duas salas ao mesmo tempo
    r = chefe.put(f"/api/agendamentos/{ag[817]['id']}/operadores", json={"operador_ids": [i["Ana"]]})
    assert r.status_code == 409 and "duas salas" in r.json()["detail"]
    # na transmissão das 21:30 ela está livre: o admin pode escalar, e o app avisa que falta nível
    assert chefe.put(f"/api/agendamentos/{ag[757]['id']}/operadores", json={"operador_ids": [i["Ana"]]}).status_code == 200
    a = next(x for x in chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"] if x["conexa_id"] == 757)
    assert a["atribuicoes"][0]["operador"] == "Ana" and any("nível" in av for av in a["avisos"])
    chefe.put(f"/api/agendamentos/{ag[757]['id']}/operadores", json={"operador_ids": []})


def test_folga_gera_aviso(chefe):
    ag = chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]
    nome = next(t for a in ag if not a["cancelado"] for t in a["atribuicoes"])["operador"]
    op = entrar(nome.lower())
    r = op.post("/api/disponibilidade/excecoes", json={"data": str(HOJE), "motivo": "médico"})
    assert r.status_code == 200, r.text
    ag = chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]
    assert any(f"{nome}: fora da disponibilidade" in av for a in ag for av in a.get("avisos", []))
    op.delete(f"/api/disponibilidade/excecoes/{r.json()['id']}")


def test_janelas_com_excecoes():
    uid = ids()["Ana"]
    c = entrar("ana")
    dia = HOJE + timedelta(days=3)
    c.post("/api/disponibilidade/excecoes", json={"data": str(dia), "inicio": "10:00", "fim": "12:00"})
    c.post("/api/disponibilidade/excecoes", json={"data": str(dia), "disponivel": True, "inicio": "05:00", "fim": "06:00"})
    with sessao() as s:
        j = [(a.strftime("%H:%M"), b.strftime("%H:%M")) for a, b in escala.janelas_do_dia(s, uid, dia)]
    assert j == [("05:00", "06:00"), ("07:00", "10:00"), ("12:00", "23:59")]
    assert c.post("/api/disponibilidade/excecoes", json={"data": str(dia), "inicio": "12:00"}).status_code == 400


def test_cancelamento_e_mudanca_no_conexa(chefe):
    reservas = mock_gwapi.dados["reservas"]
    next(r for r in reservas if r["bookingId"] == 817).update(status="cancelled", isActive=False)
    r869 = next(r for r in reservas if r["bookingId"] == 869)
    r869["finalTime"] = r869["finalTime"].replace("19:00", "20:00")
    reservas[:] = [r for r in reservas if r["bookingId"] != 861]
    r = chefe.post("/api/conexa/sincronizar").json()
    # 817 cancelada, 861 removida e a 900 do teste de truncamento (que também sumiu)
    assert r["ok"] and r["cancelados"] == 3 and r["alterados"] == 1, r
    ag = {a["conexa_id"]: a for a in chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]}
    assert ag[817]["cancelado"] and ag[869]["fim"].endswith("20:00:00")
    hist = " ".join(h["texto"] for h in chefe.get("/api/historico").json())
    assert "cancelou" in hist and "sumiu do Conexa" in hist
    minhas = entrar("caio").get("/api/minha-escala").json()["agendamentos"]
    assert any(a["conexa_id"] == 817 and a["cancelado"] for a in minhas)


def test_gravacao_manual(chefe):
    dia = HOJE + timedelta(days=2)
    r = chefe.post("/api/agendamentos", json={"sala": "Externa", "cliente": "Evento do prédio",
                                              "inicio": f"{dia}T18:00:00", "fim": f"{dia}T20:00:00", "tipo": "Live"})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["origem"] == "manual" and a["nivel_exigido"] == 3
    assert chefe.patch(f"/api/agendamentos/{a['id']}", json={"operadores_necessarios": 2}).status_code == 200
    d = chefe.post("/api/distribuir", json={"data": str(dia)}).json()
    assert len(d["atribuidos"]) + len(d["sem_operador"]) >= 1
    assert chefe.delete(f"/api/agendamentos/{a['id']}").status_code == 200
    ag_conexa = chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"][0]
    assert chefe.delete(f"/api/agendamentos/{ag_conexa['id']}").status_code == 400


def test_operador_desativado_perde_acesso(chefe):
    i = ids()
    bruno = entrar("bruno")
    assert chefe.patch(f"/api/usuarios/{i['Bruno']}", json={"ativo": False}).status_code == 200
    assert bruno.get("/api/me").status_code == 401
    c = TestClient(app)
    r = c.get("/auth/login", follow_redirects=False)
    r2 = KC.get(r.headers["location"] + "&login_hint=bruno", follow_redirects=False)
    assert c.get(r2.headers["location"], follow_redirects=False).status_code == 403
    chefe.patch(f"/api/usuarios/{i['Bruno']}", json={"ativo": True})


# ------------------------------------------------------------------ subida em HML/PROD
def test_health():
    assert TestClient(app).get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("faltando", ["SECRET_KEY", "GWAPI_SECRET_HEX", "OIDC_CLIENT_SECRET"])
def test_hml_aborta_sem_segredo(faltando, tmp_path):
    import subprocess
    env = {**os.environ, "ENVIRONMENT": "HML", "ESCALA_DATA_DIR": str(tmp_path), "APP_URL": "https://escala.teste",
           "DATABASE_URL": "sqlite:///x.db", "SECRET_KEY": "b" * 64}
    env.pop(faltando, None)
    r = subprocess.run([sys.executable, "-c", "import app.config"], env=env, capture_output=True, text=True,
                       cwd=Path(__file__).resolve().parent.parent)
    assert r.returncode != 0 and faltando in r.stderr
    # e o mesmo ambiente completo sobe (prova de que o teste é capaz de passar)
    env[faltando] = "c" * 64
    ok = subprocess.run([sys.executable, "-c", "import app.config"], env=env, capture_output=True, text=True,
                        cwd=Path(__file__).resolve().parent.parent)
    assert ok.returncode == 0, ok.stderr


def test_customer_name_na_linha_dispensa_segunda_operacao(chefe):
    reservas = mock_gwapi.dados["reservas"]
    extra = mock_gwapi._reserva(901, 2130, 999999, HOJE + timedelta(days=4), "14:00", "15:00")
    extra["customerName"] = "Cliente Zeta"
    reservas.append(extra)
    mock_gwapi.chamadas.clear()
    try:
        assert chefe.post("/api/conexa/sincronizar").json()["ok"]
    finally:
        reservas.remove(extra)
    assert not any(c["slug"] == mock_gwapi.OP_CLIENTE and "999999" in c["corpo"] for c in mock_gwapi.chamadas)
    ag = chefe.get(f"/api/agenda?data={HOJE + timedelta(days=4)}").json()["agendamentos"]
    assert any(a["conexa_id"] == 901 and a["cliente"] == "Cliente Zeta" for a in ag)


# ------------------------------------------------------------------ Conexa direto (CONEXA_FONTE=api)
@pytest.fixture
def fonte_api(monkeypatch):
    import mock_conexa_api
    from app import conexa_api
    monkeypatch.setattr(conexa, "CONEXA_FONTE", "api")
    monkeypatch.setattr(ajustes, "CONEXA_FONTE", "api")
    monkeypatch.setattr(conexa_api, "CONEXA_BASE_URL", "http://conexa.teste/index.php/api/v2")
    monkeypatch.setattr(conexa_api, "CONEXA_TOKEN", mock_conexa_api.TOKEN)
    monkeypatch.setattr(conexa, "TRANSPORTE_TESTE", httpx.ASGITransport(app=mock_conexa_api.app))
    monkeypatch.setattr(conexa_api.asyncio, "sleep", _sem_espera)
    mock_conexa_api.chamadas.clear()
    return mock_conexa_api


def test_conexa_direto_pagina_e_grava(chefe, fonte_api, monkeypatch):
    from app import conexa_api
    monkeypatch.setattr(conexa_api, "LIMITE", 3)  # força várias páginas
    with sessao() as s:  # esquece os nomes em cache para provar que a API de clientes é chamada
        from app.db import Cliente
        s.query(Cliente).delete()
    r = chefe.post("/api/conexa/sincronizar").json()
    assert r["ok"], r
    paginas = [c for c in fonte_api.chamadas if c["caminho"] == "bookings"]
    assert len(paginas) >= 2 and all(c["limit"] == "3" for c in paginas)
    assert paginas[0]["roomId[]"] == "2130,2138,2139,2140"
    assert any(c["caminho"].startswith("customer/") for c in fonte_api.chamadas)
    ag = {a["conexa_id"]: a for a in chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]}
    assert ag[877]["sala"] == "Studio HexaCast (6 pessoas)" and ag[877]["cliente"] == "Cliente Beta"
    assert ag[848]["cancelado"] is True
    assert chefe.get("/api/config").json()["fonte"]["tipo"] == "api"
    assert fonte_api.TOKEN not in str(chefe.get("/api/config").json())


def test_conexa_direto_retenta_429_e_5xx(chefe, fonte_api):
    fonte_api.falhas[:] = [429, 502]
    assert chefe.post("/api/conexa/sincronizar").json()["ok"]
    assert len([c for c in fonte_api.chamadas if c["caminho"] == "bookings"]) >= 3


def test_conexa_direto_token_errado(chefe, fonte_api, monkeypatch):
    from app import conexa_api
    monkeypatch.setattr(conexa_api, "CONEXA_TOKEN", "token-velho")
    r = chefe.post("/api/conexa/sincronizar").json()
    assert not r["ok"] and "401" in r["erro"] and "CONEXA_TOKEN" in r["erro"] and "token-velho" not in r["erro"]
    # e nada foi marcado como cancelado por causa do erro
    ag = chefe.get(f"/api/agenda?data={HOJE}").json()["agendamentos"]
    assert any(not a["cancelado"] for a in ag)


@pytest.mark.parametrize("fonte,faltando", [("api", "CONEXA_TOKEN"), ("gwapi", "GWAPI_SECRET_HEX")])
def test_hml_exige_segredos_da_fonte_escolhida(fonte, faltando, tmp_path):
    import subprocess
    env = {**os.environ, "ENVIRONMENT": "HML", "ESCALA_DATA_DIR": str(tmp_path), "APP_URL": "https://escala.teste",
           "DATABASE_URL": "sqlite:///x.db", "SECRET_KEY": "b" * 64, "CONEXA_FONTE": fonte,
           "CONEXA_BASE_URL": "https://x.conexa.app/index.php/api/v2", "CONEXA_TOKEN": "t"}
    env.pop(faltando, None)
    raiz = Path(__file__).resolve().parent.parent
    r = subprocess.run([sys.executable, "-c", "import app.config"], env=env, capture_output=True, text=True, cwd=raiz)
    assert r.returncode != 0 and faltando in r.stderr
    if fonte == "api":  # com a fonte direta, o gwapi não é exigido
        for n in ("GWAPI_BASE_URL", "GWAPI_CLIENT", "GWAPI_SECRET_HEX"):
            env.pop(n, None)
        env["CONEXA_TOKEN"] = "t"
        ok = subprocess.run([sys.executable, "-c", "import app.config"], env=env, capture_output=True, text=True, cwd=raiz)
        assert ok.returncode == 0, ok.stderr
