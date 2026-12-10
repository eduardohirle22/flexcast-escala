"""Cliente do gwapi — padrão obrigatório de consumidor BR.Offices (GUIA_INTEGRACAO_gwapi v3).

- Operação nomeada: POST /v1/operations/{slug}/invoke[?version=N], body = objeto de parâmetros direto.
- Assinatura: HMAC-SHA256(chave, "METHOD\\nPATH\\nTIMESTAMP\\nNONCE\\nsha256(BODY)") em hex minúsculo.
  A chave hex é usada COMO STRING (bytes UTF-8 da hex) — nunca bytes.fromhex (§4.2).
- PATH da canônica inclui a query string (§4.1). Corpo serializado uma vez e enviado igual (§4.1).
- Só os 4 headers X-GWAPI-* do §4.3. Nonce/assinatura novos a cada tentativa (§4.4, §7.2).
- Retentativa só em 429 (retryAfter do corpo) e 5xx, com backoff exponencial + jitter, até 3 tentativas.
- Timeout do cliente 35 s (> 30 s do gateway, §7.3). X-GWAPI-Request-Id sempre no log (§9).
- Nada de chave, payload ou PII em log (§8).
"""
import asyncio
import hashlib
import hmac
import json
import logging
import random
import time
import uuid
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from .config import GWAPI_BASE_URL, GWAPI_CLIENT, GWAPI_SECRET_HEX

log = logging.getLogger("gwapi")
TIMEOUT_S = 35
MAX_TENTATIVAS = 3


class ErroGwapi(Exception):
    def __init__(self, status: int, mensagem: str, request_id: str = ""):
        self.status, self.request_id = status, request_id
        super().__init__(mensagem)


@dataclass
class Resultado:
    rows: list[dict]
    row_count: int
    cached: bool
    request_id: str


def assinar(chave_hex: str, metodo: str, caminho: str, timestamp: str, nonce: str, corpo: bytes) -> str:
    corpo_hash = hashlib.sha256(corpo).hexdigest()
    canonica = "\n".join([metodo.upper(), caminho, timestamp, nonce, corpo_hash])
    return hmac.new(chave_hex.encode("utf-8"), canonica.encode("utf-8"), hashlib.sha256).hexdigest()


def _mensagem(resp: httpx.Response) -> str:
    try:
        d = resp.json()
    except ValueError:
        return resp.text[:200]
    msg = d.get("message", "")
    return "; ".join(msg) if isinstance(msg, list) else str(msg)


class ClienteGwapi:
    def __init__(self, base_url: str = GWAPI_BASE_URL, cliente: str = GWAPI_CLIENT,
                 chave_hex: str = GWAPI_SECRET_HEX, transport: httpx.AsyncBaseTransport | None = None):
        if not (base_url and cliente and chave_hex):
            raise ErroGwapi(0, "gwapi não configurado: defina GWAPI_BASE_URL, GWAPI_CLIENT e GWAPI_SECRET_HEX "
                               "no ambiente do servidor.")
        self.base, self.cliente, self._chave = base_url.rstrip("/"), cliente, chave_hex
        self.http = httpx.AsyncClient(timeout=TIMEOUT_S, transport=transport)

    async def fechar(self):
        await self.http.aclose()

    async def invocar(self, slug: str, params: dict, versao: int = 1) -> Resultado:
        query = f"?version={versao}" if versao > 1 else ""
        caminho = f"/v1/operations/{quote(slug, safe='')}/invoke{query}"
        corpo = json.dumps(params, separators=(",", ":"), ensure_ascii=False).encode("utf-8")  # UMA vez
        for tentativa in range(1, MAX_TENTATIVAS + 1):
            ts, nonce = str(int(time.time())), str(uuid.uuid4())  # novos a cada tentativa
            headers = {
                "Content-Type": "application/json",
                "X-GWAPI-Client": self.cliente,
                "X-GWAPI-Timestamp": ts,
                "X-GWAPI-Nonce": nonce,
                "X-GWAPI-Signature": assinar(self._chave, "POST", caminho, ts, nonce, corpo),
            }
            espera = None
            try:
                resp = await self.http.post(self.base + caminho, content=corpo, headers=headers)
            except httpx.TimeoutException:
                log.warning("gwapi %s v%s: timeout (nonce=%s, tentativa %d)", slug, versao, nonce, tentativa)
                status, rid = 504, nonce
                msg = "o gwapi não respondeu a tempo"
            except httpx.HTTPError as e:
                raise ErroGwapi(0, f"sem conexão com o gwapi ({type(e).__name__}) — o servidor está na VPN/LAN?")
            else:
                status, rid = resp.status_code, resp.headers.get("X-GWAPI-Request-Id", nonce)
                log.info("gwapi %s v%s → %s (request-id=%s)", slug, versao, status, rid)
                if 200 <= status < 300:
                    d = resp.json()
                    return Resultado(rows=d.get("rows") or [], row_count=int(d.get("rowCount", 0)),
                                     cached=bool(d.get("cached")), request_id=rid)
                msg = _mensagem(resp)
                if status == 429:
                    try:
                        espera = float(resp.json().get("retryAfter", 0))  # vem no corpo, não no header (§7.5)
                    except (ValueError, AttributeError):
                        espera = None
                elif status < 500:
                    raise ErroGwapi(status, _texto_erro(status, msg), rid)  # 4xx: nunca retentar
            if tentativa == MAX_TENTATIVAS:
                raise ErroGwapi(status, _texto_erro(status, msg), rid)
            if espera is None:
                espera = min(20.0, 2 ** tentativa) + random.uniform(0, 1)
            await asyncio.sleep(espera)
        raise AssertionError("inalcançável")


def _texto_erro(status: int, msg: str) -> str:
    dicas = {
        400: "parâmetro inválido para a operação",
        401: "assinatura recusada — confira o relógio (NTP) do servidor e a chave HMAC do ambiente",
        403: "sem grant para esta operação — peça ao operador do gwapi",
        404: "operação não encontrada — confira slug e versão",
        429: "limite de requisições do gwapi atingido",
    }
    base = dicas.get(status, "erro no gwapi ou no destino")
    return f"gwapi {status}: {base}" + (f" ({msg})" if msg and status != 401 else "")
