"""E-mails de envio e lembrete para o cliente: texto novo com saudação, e o botão Copiar preenche
{cliente}, {data} e {link} (link do Drive do checklist)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_app  # noqa: E402,F401

from app import ajustes  # noqa: E402
from app.db import Ajuste, criar_tabelas, sessao  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
JS = (RAIZ / "web/js/app.js").read_text(encoding="utf-8")

ANTIGO_ENVIO = ("Segue link de envio do material produzido na FlexCast. Lembramos que os arquivos ficarão "
                "disponíveis por 15 dias nesta pasta. Recomendamos o download imediato. Qualquer dúvida, "
                "estamos à disposição.")


def test_texto_novo_tem_saudacao_e_marcas():
    for k in ("email_envio", "email_lembrete"):
        txt = ajustes.PADROES[k]
        assert txt.startswith("Olá, {cliente}!"), k
        assert "{data}" in txt and "{link}" in txt and "Equipe FlexCast" in txt, k
        assert "Relembro" not in txt and "15 dias" in txt, k


def test_quem_guardou_o_texto_antigo_sem_mexer_recebe_o_novo():
    criar_tabelas()
    with sessao() as s:
        a = s.get(Ajuste, "email_envio") or Ajuste(chave="email_envio", valor="")
        a.valor = ANTIGO_ENVIO
        s.merge(a)
    assert ajustes.ler("email_envio") == ajustes.PADROES["email_envio"]
    ajustes.gravar({"email_envio": "Texto próprio do admin {link}"})
    assert ajustes.ler("email_envio") == "Texto próprio do admin {link}"  # personalizado continua
    ajustes.gravar({"email_envio": ajustes.PADROES["email_envio"]})


def test_copiar_preenche_cliente_data_e_link():
    corpo = JS[JS.index("function preencherEmail"):]
    corpo = corpo[:corpo.index("\n}\n")]
    for marca in ("{cliente}", "{data}", "{link}", "link_drive", "[link do Drive]"):
        assert marca in corpo, marca
    assert "preencherEmail(g.email_envio, g)" in JS and "preencherEmail(g.email_lembrete, g)" in JS
    assert "{cliente}, {data} e {link}" in JS  # ajuda em Ajustes
