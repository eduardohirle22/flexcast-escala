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
    assert "<input" not in corpo, "o perfil é só para ver; quem corrige os dados é o admin"
