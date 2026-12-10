"""Senhas (PBKDF2) e sessão por cookie assinado."""
import hashlib
import hmac
import secrets
import time

from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .config import SECRET_KEY, SESSION_DAYS
from .db import Usuario, sessao

COOKIE = "escala_sessao"
_ser = URLSafeTimedSerializer(SECRET_KEY, salt="sessao")
_ITER = 240_000


def hash_senha(senha: str) -> str:
    sal = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", senha.encode(), bytes.fromhex(sal), _ITER)
    return f"pbkdf2${_ITER}${sal}${dk.hex()}"


def confere_senha(senha: str, guardado: str) -> bool:
    try:
        _, it, sal, h = guardado.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", senha.encode(), bytes.fromhex(sal), int(it))
        return hmac.compare_digest(dk.hex(), h)
    except (ValueError, TypeError):
        return False


def gerar_token(usuario: Usuario) -> str:
    # o pedaço do hash invalida a sessão quando a senha muda
    return _ser.dumps({"u": usuario.id, "h": usuario.senha_hash[-12:]})


def usuario_do_token(token: str | None) -> Usuario | None:
    if not token:
        return None
    try:
        dados = _ser.loads(token, max_age=SESSION_DAYS * 86400)
    except (BadSignature, SignatureExpired):
        return None
    with sessao() as s:
        u = s.get(Usuario, dados.get("u"))
        if not u or not u.ativo or u.senha_hash[-12:] != dados.get("h"):
            return None
        s.expunge(u)
        return u


def usuario_atual(request: Request) -> Usuario:
    u = usuario_do_token(request.cookies.get(COOKIE))
    if not u:
        raise HTTPException(401, "Faça login para continuar.")
    return u


def so_chefe(u: Usuario = Depends(usuario_atual)) -> Usuario:
    if u.papel != "chefe":
        raise HTTPException(403, "Só o operador chefe/gestão pode fazer isso.")
    return u


# limite simples de tentativas de login (por e-mail + IP)
_tentativas: dict[str, list[float]] = {}


def checar_limite(chave: str):
    agora = time.time()
    lista = [t for t in _tentativas.get(chave, []) if agora - t < 600]
    _tentativas[chave] = lista
    if len(lista) >= 8:
        raise HTTPException(429, "Muitas tentativas. Aguarde alguns minutos.")


def registrar_falha(chave: str):
    _tentativas.setdefault(chave, []).append(time.time())
