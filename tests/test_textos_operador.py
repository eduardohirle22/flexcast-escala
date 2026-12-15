"""Operadores são PJ: o que eles veem fala em "agenda", não em "escala"."""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
JS = (RAIZ / "web/js/app.js").read_text(encoding="utf-8")
MAIN = (RAIZ / "app/main.py").read_text(encoding="utf-8")


def test_aba_e_titulo_do_operador_sao_minha_agenda():
    assert "['minha', 'Minha agenda']" in JS
    assert "<h1>Minha agenda</h1>" in JS


def test_textos_do_operador_nao_falam_em_escala():
    for texto in ("Minha escala", "Saiu da escala", "app de escala", "Você está escalado",
                  "Você já está escalado", "você continua escalado", "Escala de operadores"):
        assert texto not in JS, texto
    assert "Você não está escalado" not in MAIN


def test_nome_do_app_e_flexcast_agenda_para_todos():
    """O nome visível do app é "FlexCast Agenda" (login, topo, janela, instalável, erros)."""
    arquivos = {
        "web/index.html": None, "web/js/app.js": None, "web/manifest.webmanifest": None,
        "app/main.py": None, "app/auth.py": None,
    }
    for nome in arquivos:
        texto = (RAIZ / nome).read_text(encoding="utf-8")
        assert "FlexCast Escala" not in texto, nome
        assert 'class="brand-app">Escala<' not in texto, nome
    assert '"name": "FlexCast Agenda"' in (RAIZ / "web/manifest.webmanifest").read_text(encoding="utf-8")
    assert '<span class="brand-app">Agenda</span>' in (RAIZ / "web/index.html").read_text(encoding="utf-8")


def test_nome_de_quem_esta_logado_aparece_em_qualquer_tela():
    css = (RAIZ / "web/css/app.css").read_text(encoding="utf-8")
    assert not re.search(r"\.who \.nome \{ display: none; \}", css), "o nome não pode sumir em telas menores"
    assert "document.getElementById('quem')" in JS and "primeiroNome" in JS
