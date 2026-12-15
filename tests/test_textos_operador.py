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


def test_topo_do_operador_mostra_agenda():
    # o rótulo do app no topo vira "Agenda" para quem não é admin
    assert re.search(r"brand-app'\)\.textContent = eu\.papel === 'chefe' \? 'Escala' : 'Agenda'", JS)
