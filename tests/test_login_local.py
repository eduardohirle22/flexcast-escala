"""Login local (AUTH_MODO=local): primeiro chefe pelas variáveis, login e senha por pessoa, chefe cadastra
pessoas e redefine senhas, troca da própria senha, limite de tentativas e o que operador não pode fazer."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_app  # noqa: E402,F401  (mesmo ambiente de teste: banco temporário, mocks)
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, main  # noqa: E402
from app.db import Usuario, criar_tabelas, sessao  # noqa: E402
from app.main import app  # noqa: E402

SENHA_CHEFE = "chefe-local-123"


@pytest.fixture(scope="module", autouse=True)
def modo_local():
    mp = pytest.MonkeyPatch()
    for m in (main, auth):
        mp.setattr(m, "AUTH_MODO", "local")
    mp.setattr(auth, "ADMIN_LOGIN", "gestor")
    mp.setattr(auth, "ADMIN_SENHA", SENHA_CHEFE)
    mp.setattr(auth, "ADMIN_NOME", "Gestor Local")
    auth._tentativas.clear()
    criar_tabelas()
    auth.garantir_primeiro_chefe()
    yield
    mp.undo()


def login(usuario, senha, cliente=None):
    c = cliente or TestClient(app)
    return c, c.post("/auth/entrar", json={"login": usuario, "senha": senha})


@pytest.fixture(scope="module")
def gestor():
    c, r = login("gestor", SENHA_CHEFE)
    assert r.status_code == 200, r.text
    return c


def test_primeiro_chefe_e_senha_so_em_hash(gestor):
    me = gestor.get("/api/me").json()
    assert me["papel"] == "chefe" and me["login"] == "gestor" and me["auth_modo"] == "local"
    with sessao() as s:
        u = s.query(Usuario).filter_by(login="gestor").one()
        assert SENHA_CHEFE not in u.senha_hash and u.senha_hash.startswith("pbkdf2_sha256$")
    auth.garantir_primeiro_chefe()  # rodar de novo não cria outro
    with sessao() as s:
        assert s.query(Usuario).filter_by(login="gestor").count() == 1
    assert TestClient(app).get("/api/auth/modo").json() == {"modo": "local"}
    assert TestClient(app).get("/auth/login", follow_redirects=False).headers["location"] == "/"


def test_senha_errada_e_login_inexistente_dao_a_mesma_resposta():
    _, r1 = login("gestor", "errada-123")
    _, r2 = login("ninguem", "errada-123")
    assert r1.status_code == r2.status_code == 401
    assert r1.json() == r2.json() == {"detail": "Login ou senha inválidos."}


def test_chefe_cadastra_operador_e_ele_entra(gestor):
    r = gestor.post("/api/usuarios", json={"nome": "Eva Lima", "login": "Eva.Lima", "senha": "curta"})
    assert r.status_code == 400 and "8 caracteres" in r.json()["detail"]
    r = gestor.post("/api/usuarios", json={"nome": "Eva Lima", "login": "eva lima", "senha": "senha-da-eva"})
    assert r.status_code == 400  # login com espaço
    r = gestor.post("/api/usuarios", json={"nome": "Eva Lima", "login": "Eva.Lima", "senha": "senha-da-eva",
                                           "nivel": 2, "telefone": "62 99999-0000"})
    assert r.status_code == 200, r.text
    eva = r.json()
    assert eva["login"] == "eva.lima" and eva["papel"] == "operador" and eva["opera"] and eva["nivel"] == 2
    assert "senha" not in str(eva).replace("tem_senha", "")
    assert gestor.post("/api/usuarios", json={"nome": "Outra", "login": "eva.lima",
                                              "senha": "outra-senha"}).status_code == 409
    op, r = login("eva.lima", "senha-da-eva")
    assert r.status_code == 200 and op.get("/api/me").json()["nome"] == "Eva Lima"
    # disponibilidade padrão criada, e operador não acessa nada de chefe
    assert op.get("/api/disponibilidade").json()["semanal"]
    assert op.post("/api/usuarios", json={"nome": "X", "login": "xxx", "senha": "12345678"}).status_code == 403
    assert op.post(f"/api/usuarios/{eva['id']}/senha", json={"senha": "nova-senha-1"}).status_code == 403
    assert op.get("/api/usuarios").status_code == 403


def test_chefe_redefine_senha_e_derruba_a_sessao(gestor):
    op, r = login("eva.lima", "senha-da-eva")
    assert r.status_code == 200
    uid = op.get("/api/me").json()["id"]
    assert gestor.post(f"/api/usuarios/{uid}/senha", json={"senha": "1234"}).status_code == 400
    assert gestor.post(f"/api/usuarios/{uid}/senha", json={"senha": "senha-nova-eva"}).status_code == 200
    assert op.get("/api/me").status_code == 401  # sessão antiga encerrada
    assert login("eva.lima", "senha-da-eva")[1].status_code == 401
    assert login("eva.lima", "senha-nova-eva")[1].status_code == 200


def test_operador_troca_a_propria_senha():
    op, _ = login("eva.lima", "senha-nova-eva")
    outro, _ = login("eva.lima", "senha-nova-eva")  # outro aparelho
    assert op.post("/api/me/senha", json={"atual": "errada-000", "nova": "minha-senha-1"}).status_code == 400
    assert op.post("/api/me/senha", json={"atual": "senha-nova-eva", "nova": "curta"}).status_code == 400
    assert op.post("/api/me/senha", json={"atual": "senha-nova-eva", "nova": "minha-senha-1"}).status_code == 200
    assert op.get("/api/me").status_code == 200      # este aparelho continua
    assert outro.get("/api/me").status_code == 401   # o outro sai
    assert login("eva.lima", "minha-senha-1")[1].status_code == 200


def test_chefe_cria_outro_chefe_com_login_proprio(gestor):
    r = gestor.post("/api/usuarios", json={"nome": "Fabio Chefe", "login": "fabio", "senha": "senha-do-fabio",
                                           "papel": "chefe"})
    assert r.status_code == 200 and r.json()["papel"] == "chefe" and r.json()["opera"] is False
    fabio, r = login("fabio", "senha-do-fabio")
    assert r.status_code == 200 and fabio.get("/api/usuarios").status_code == 200
    meu_id = gestor.get("/api/me").json()["id"]
    assert gestor.patch(f"/api/usuarios/{meu_id}", json={"papel": "operador"}).status_code == 400
    assert gestor.patch(f"/api/usuarios/{meu_id}", json={"ativo": False}).status_code == 400


def test_chefe_cria_login_para_quem_veio_sem(gestor):
    import secrets
    with sessao() as s:
        u = Usuario(sub=f"kc:{secrets.token_hex(4)}", nome="Hugo Antigo", papel="operador")
        s.add(u); s.flush(); uid = u.id
    assert gestor.post(f"/api/usuarios/{uid}/senha", json={"senha": "senha-do-hugo"}).status_code == 400
    assert gestor.post(f"/api/usuarios/{uid}/senha", json={"senha": "senha-do-hugo", "login": "fabio"}).status_code == 409
    assert gestor.post(f"/api/usuarios/{uid}/senha", json={"senha": "senha-do-hugo", "login": "hugo"}).status_code == 200
    assert login("hugo", "senha-do-hugo")[1].status_code == 200


def test_desativado_nao_entra(gestor):
    gestor.post("/api/usuarios", json={"nome": "Gil", "login": "gil", "senha": "senha-do-gil"})
    gil, r = login("gil", "senha-do-gil")
    uid = gil.get("/api/me").json()["id"]
    assert gestor.patch(f"/api/usuarios/{uid}", json={"ativo": False}).status_code == 200
    assert gil.get("/api/me").status_code == 401
    _, r = login("gil", "senha-do-gil")
    assert r.status_code == 401 and "desativado" in r.json()["detail"]


def test_pessoa_edita_o_proprio_email_e_telefone(gestor):
    from app.db import Historico
    r = gestor.post("/api/usuarios", json={"nome": "Lia Rocha", "login": "lia.rocha", "senha": "senha-da-lia",
                                           "telefone": "62 90000-0000", "email": "antigo@exemplo.com"})
    assert r.status_code == 200, r.text
    op, r = login("lia.rocha", "senha-da-lia")
    assert r.status_code == 200
    r = op.put("/api/me", json={"email": "  Lia.Nova@Exemplo.com ", "telefone": " (62) 98888-7777 ",
                                "papel": "chefe", "nome": "Outro Nome", "nivel": 3})
    assert r.status_code == 200, r.text
    me = op.get("/api/me").json()
    assert me["email"] == "lia.nova@exemplo.com" and me["telefone"] == "(62) 98888-7777"
    assert me["papel"] == "operador" and me["nome"] == "Lia Rocha" and me["nivel"] == 1  # o resto é do admin
    # vazio pode (apaga); inválido não
    assert op.put("/api/me", json={"email": "", "telefone": ""}).status_code == 200
    assert op.put("/api/me", json={"email": "sem-arroba"}).status_code == 400
    assert op.put("/api/me", json={"telefone": "123"}).status_code == 400
    assert op.put("/api/me", json={"telefone": "abc 99999-0000 xyz"}).status_code == 400
    me = op.get("/api/me").json()
    assert me["email"] == "" and me["telefone"] == ""
    # o histórico registra a mudança sem expor o contato
    with sessao() as s:
        textos = [h.texto for h in s.query(Historico) if "Lia Rocha" in h.texto and "contato" in h.texto]
    assert textos and not any("exemplo.com" in x or "98888" in x for x in textos)
    assert TestClient(app).put("/api/me", json={"telefone": "62 98888-7777"}).status_code == 401


def test_limite_de_tentativas(monkeypatch):
    auth._tentativas.clear()
    for _ in range(8):  # regra: 8 erros em 10 minutos bloqueiam
        assert login("fabio", "errada-xyz")[1].status_code == 401
    _, r = login("fabio", "senha-do-fabio")  # até a senha certa é barrada durante o bloqueio
    assert r.status_code == 429
    auth._tentativas.clear()
    assert login("fabio", "senha-do-fabio")[1].status_code == 200


def test_keycloak_bloqueia_rotas_locais(gestor, monkeypatch):
    monkeypatch.setattr(main, "AUTH_MODO", "keycloak")
    assert TestClient(app).post("/auth/entrar", json={"login": "gestor", "senha": SENHA_CHEFE}).status_code == 404
    assert gestor.post("/api/usuarios", json={"nome": "X", "login": "xyz", "senha": "12345678"}).status_code == 400


def test_banco_antigo_ganha_colunas_de_login(tmp_path):
    import subprocess
    import sqlite3
    db = tmp_path / "antigo.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE usuarios (id INTEGER PRIMARY KEY, sub VARCHAR(80), nome VARCHAR(120), email VARCHAR(200),"
                " papel VARCHAR(20), opera BOOLEAN, nivel INTEGER, telefone VARCHAR(40), ativo BOOLEAN, criado_em DATETIME)")
    con.commit(); con.close()
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db.as_posix()}", "ESCALA_DATA_DIR": str(tmp_path)}
    r = subprocess.run([sys.executable, "-c", "from app.db import criar_tabelas; criar_tabelas(); criar_tabelas()"],
                       env=env, capture_output=True, text=True, cwd=Path(__file__).resolve().parent.parent)
    assert r.returncode == 0, r.stderr
    cols = {c[1] for c in sqlite3.connect(db).execute("PRAGMA table_info(usuarios)")}
    assert {"login", "senha_hash"} <= cols
