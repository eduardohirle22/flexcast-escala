"""Ajustes editáveis pelo chefe (guardados no banco)."""
import json

from .config import CONEXA_BASE_URL_ENV, CONEXA_TOKEN_ENV
from .db import Ajuste, sessao

PADROES: dict[str, str] = {
    # ex.: https://SUBDOMINIO.conexa.app/index.php/api/v2
    "conexa_base_url": CONEXA_BASE_URL_ENV,
    "conexa_token": "",
    # IDs das salas do Conexa que viram gravação (Studio MesaCast, HexaCast, Flex e Sala Panorama)
    "conexa_salas": "2138,2139,2140,2130",
    "sync_intervalo_min": "10",
    "sync_dias": "14",
    # sugestao: o app sugere e o chefe confirma · automatico: já entra confirmado
    "modo_distribuicao": "sugestao",
    "distribuir_ao_sincronizar": "1",
    # preparação da sala antes e limpeza de disco/upload depois (Figura 2 do mapeamento)
    "folga_antes_min": "30",
    "folga_depois_min": "30",
    # palavra no "TIPO:" das observações do Conexa → nível mínimo do operador
    "niveis_por_tipo": json.dumps({"live": 2, "transmiss": 2, "vertical": 2, "externa": 3}),
}

SECRETOS = {"conexa_token"}


def ler(chave: str) -> str:
    with sessao() as s:
        a = s.get(Ajuste, chave)
        valor = a.valor if a else PADROES.get(chave, "")
    if chave == "conexa_token" and CONEXA_TOKEN_ENV:
        return CONEXA_TOKEN_ENV
    return valor


def ler_int(chave: str) -> int:
    try:
        return int(ler(chave))
    except ValueError:
        return int(PADROES[chave])


def ler_json(chave: str):
    try:
        return json.loads(ler(chave) or "{}")
    except json.JSONDecodeError:
        return json.loads(PADROES[chave])


def todos_publicos() -> dict:
    """Para a tela de configurações: o token nunca volta para o navegador."""
    out = {k: ler(k) for k in PADROES if k not in SECRETOS}
    out["conexa_token_configurado"] = bool(ler("conexa_token"))
    out["conexa_token_do_ambiente"] = bool(CONEXA_TOKEN_ENV)
    return out


def gravar(dados: dict):
    with sessao() as s:
        for k, v in dados.items():
            if k not in PADROES:
                continue
            if k in SECRETOS and not v:
                continue  # campo vazio = manter o token atual
            if k == "niveis_por_tipo" and not isinstance(v, str):
                v = json.dumps(v)
            a = s.get(Ajuste, k)
            if a:
                a.valor = str(v)
            else:
                s.add(Ajuste(chave=k, valor=str(v)))
