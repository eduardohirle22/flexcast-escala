"""Meu perfil: tocar no nome abre os dados da pessoa (só leitura), com "Trocar senha" e "Sair"."""
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import chefe, entrar  # noqa: E402,F401

RAIZ = Path(__file__).resolve().parent.parent
JS = (RAIZ / "web/js/app.js").read_text(encoding="utf-8")
HTML = (RAIZ / "web/index.html").read_text(encoding="utf-8")


def test_api_me_traz_tudo_do_perfil():
    eu = entrar("caio").get("/api/me").json()
    for campo in ("nome", "login", "email", "telefone", "papel", "nivel", "opera", "criado_em"):
        assert campo in eu, campo
    datetime.fromisoformat(eu["criado_em"])
    assert "senha_hash" not in eu and "sub" not in eu


def test_topo_abre_o_perfil_e_nao_tem_botoes_soltos():
    topo = re.search(r'<div class="who".*?</header>', HTML, re.S).group(0)
    assert 'id="perfil"' in topo
    assert "/auth/logout" not in topo, "Sair agora fica dentro do perfil"
    assert "minha-senha" not in topo, "Trocar senha agora fica dentro do perfil"


def test_perfil_mostra_dados_e_tem_trocar_senha_e_sair():
    corpo = JS[JS.index("function abrirPerfil"):]
    corpo = corpo[:corpo.index("\n}\n")]
    for texto in ("Meu perfil", "Login", "E-mail", "Telefone", "Perfil", "Nível", "Na equipe desde",
                  "Trocar senha", "/auth/logout", "Sair", "formMinhaSenha"):
        assert texto in corpo, texto
    for campo in ('name="email"', 'name="telefone"', "'PUT', '/api/me'", 'type="file"', 'accept="image/',
                  "/api/me/foto", "Trocar foto", "Remover foto"):
        assert campo in corpo, campo
    for campo in ('name="nome"', 'name="papel"', 'name="nivel"', 'name="login"'):
        assert campo not in corpo, "nome, perfil, nível e login continuam com o admin"


def test_com_br_conecta_so_o_telefone_muda():
    """No BR Conecta o e-mail vem do Keycloak a cada login: só o telefone é editável aqui."""
    c = entrar("ana")
    antes = c.get("/api/me").json()
    try:
        r = c.put("/api/me", json={"telefone": "62 97777-1111"})
        assert r.status_code == 200, r.text
        assert c.get("/api/me").json()["telefone"] == "62 97777-1111"
        r = c.put("/api/me", json={"email": "outro@exemplo.com"})
        assert r.status_code == 400 and "BR Conecta" in r.json()["detail"]
        assert c.get("/api/me").json()["email"] == antes["email"]
    finally:
        c.put("/api/me", json={"telefone": antes["telefone"]})


# ------------------------------------------------------------------ foto de perfil
import base64  # noqa: E402

PNG_1PX = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
JPEG_FALSO = base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 64).decode()


def test_foto_de_perfil_envia_mostra_e_remove(chefe):
    caio = entrar("caio")
    eu = caio.get("/api/me").json()
    assert eu["foto"] == ""
    r = caio.put("/api/me/foto", json={"foto": f"data:image/png;base64,{PNG_1PX}"})
    assert r.status_code == 200, r.text
    v = caio.get("/api/me").json()["foto"]
    assert v, "a versão da foto muda o endereço (cache)"
    img = caio.get(f"/api/usuarios/{eu['id']}/foto")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert img.content == base64.b64decode(PNG_1PX)
    # o admin vê a foto de quem é da equipe (e a versão vem na lista)
    assert chefe.get(f"/api/usuarios/{eu['id']}/foto").status_code == 200
    assert next(x for x in chefe.get("/api/usuarios").json() if x["id"] == eu["id"])["foto"] == v
    # outro operador não vê
    assert entrar("ana").get(f"/api/usuarios/{eu['id']}/foto").status_code == 403
    assert TestClientSemLogin().get(f"/api/usuarios/{eu['id']}/foto").status_code == 401
    # trocar muda a versão; remover apaga
    assert caio.put("/api/me/foto", json={"foto": f"data:image/jpeg;base64,{JPEG_FALSO}"}).status_code == 200
    assert caio.get("/api/me").json()["foto"] not in ("", v)
    assert caio.delete("/api/me/foto").status_code == 200
    assert caio.get("/api/me").json()["foto"] == ""
    assert caio.get(f"/api/usuarios/{eu['id']}/foto").status_code == 404


def test_foto_recusa_o_que_nao_e_imagem_ou_e_grande_demais():
    caio = entrar("caio")
    for foto in ("nada", "data:text/html;base64,PGgxPm9pPC9oMT4=", "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
                 f"data:image/png;base64,{JPEG_FALSO}",  # diz PNG, mas os bytes não são
                 "data:image/png;base64,@@@",
                 "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"0" * 400_000).decode()):
        r = caio.put("/api/me/foto", json={"foto": foto})
        assert r.status_code in (400, 422), (foto[:40], r.status_code)
    assert caio.get("/api/me").json()["foto"] == ""


def test_foto_aparece_no_topo_e_na_equipe():
    assert "function avatarHtml" in JS
    assert JS.count("avatarHtml(") >= 4, "topo, perfil e equipe usam a mesma foto (ou as iniciais)"
    assert "redimensionarFoto" in JS and "toDataURL('image/jpeg'" in JS


def TestClientSemLogin():
    return entrar(None)


# ------------------------------------------------------------------ menu sem rolagem e nome do perfil
def test_menu_do_topo_nao_rola():
    css = (RAIZ / "web/css/app.css").read_text(encoding="utf-8")
    regra = re.search(r"\n\.tabs \{[^}]*\}", css).group(0)
    assert "overflow-x: auto" not in regra and "overflow: hidden" in regra, "o menu não pode virar uma faixa que rola"
    assert "function ajustarMenu" in JS and "'compacto'" in JS and "'icones'" in JS
    assert ".tabs.compacto a .l { display: none; }" in css and ".tabs.icones a .c { display: none; }" in css


def test_perfil_de_quem_opera_se_chama_operacao():
    assert "'Admin' : 'Operação'" in JS
    assert ">Operação</option>" in JS
    assert "'Admin' : 'Operador'" not in JS and ">Operador</option>" not in JS and ">Operador —" not in JS
