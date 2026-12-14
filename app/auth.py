"""Login: local (login e senha por pessoa, AUTH_MODO=local) ou Keycloak (padrão BR Conecta, AUTH_MODO=keycloak).

Local: senhas definidas pelo chefe, guardadas só como hash PBKDF2-SHA256 com sal; limite de tentativas por
login e por IP; redefinir a senha encerra as sessões abertas da pessoa.

Keycloak — fluxo (client confidencial, Authorization Code + PKCE S256, backend-for-frontend):
1. /auth/login gera state, nonce e code_verifier (cookie assinado de 10 min) e redireciona ao Keycloak.
2. /auth/callback troca o code no token endpoint (client_secret + code_verifier).
3. Valida o ID token e o access token pela JWKS do realm: assinatura, iss, aud/azp, exp e nonce.
4. Papéis: client roles do app (resource_access[client].roles) ou realm roles — escala:chefe / escala:operador.
   Quem não tem nenhum dos dois não entra.
5. Cria uma sessão no servidor (cookie httpOnly só com o id) que dura no máximo SESSAO_MAX_HORAS.
6. /auth/logout encerra a sessão local e a do Keycloak (end_session com id_token_hint).
"""
import base64
import hashlib
import hmac
import logging
import re
import secrets
import time
from datetime import timedelta
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from .config import (ADMIN_LOGIN, ADMIN_NOME, ADMIN_SENHA, APP_URL, AUTH_MODO, OIDC_CLIENT_ID, OIDC_CLIENT_SECRET, OIDC_ISSUER, ROLE_CHEFE, ROLE_OPERADOR,
                     SECRET_KEY, SESSAO_MAX_HORAS)
from .db import Sessao, Usuario, agora, sessao

COOKIE = "escala_sessao"
COOKIE_OIDC = "escala_oidc"
_ser = URLSafeTimedSerializer(SECRET_KEY, salt="oidc")
TRANSPORTE_TESTE: httpx.AsyncBaseTransport | None = None
_cache: dict = {"disc": None, "disc_t": 0.0, "jwks": None, "jwks_t": 0.0}


log = logging.getLogger("auth")


class ErroLogin(Exception):
    pass


# ------------------------------------------------------------------ senhas (login local)
_ITER = 390_000
SENHA_MIN = 8
LOGIN_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,39}$")
_HASH_FALSO = None  # usado quando o login não existe, para o tempo de resposta não denunciar


def hash_senha(senha: str) -> str:
    sal = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", senha.encode(), bytes.fromhex(sal), _ITER)
    return f"pbkdf2_sha256${_ITER}${sal}${dk.hex()}"


def confere_senha(senha: str, guardado: str | None) -> bool:
    try:
        _, it, sal, h = (guardado or "").split("$")
        dk = hashlib.pbkdf2_hmac("sha256", senha.encode(), bytes.fromhex(sal), int(it))
        return hmac.compare_digest(dk.hex(), h)
    except (ValueError, TypeError):
        return False


def validar_senha(senha: str):
    if len(senha or "") < SENHA_MIN:
        raise ValueError(f"A senha precisa ter pelo menos {SENHA_MIN} caracteres.")
    if len(senha) > 128:
        raise ValueError("A senha pode ter no máximo 128 caracteres.")


def normalizar_login(login: str) -> str:
    login = (login or "").strip().lower()
    if not LOGIN_RE.match(login):
        raise ValueError("Login inválido: use de 3 a 40 letras minúsculas, números, ponto, hífen ou sublinhado.")
    return login


_tentativas: dict[str, list[float]] = {}
MAX_FALHAS, JANELA = 8, 600


def _bloqueado(*chaves: str) -> bool:
    t = time.time()
    for c in chaves:
        _tentativas[c] = [x for x in _tentativas.get(c, []) if t - x < JANELA]
    return any(len(_tentativas[c]) >= MAX_FALHAS for c in chaves)


def login_local(login: str, senha: str, ip: str) -> str:
    """Confere login e senha e devolve o id de uma nova sessão. Mensagem de erro sempre genérica."""
    global _HASH_FALSO
    login = (login or "").strip().lower()
    chaves = (f"l:{login}", f"ip:{ip}")
    if _bloqueado(*chaves):
        raise ErroLogin("Muitas tentativas. Aguarde 10 minutos e tente de novo.")
    with sessao() as s:
        u = s.query(Usuario).filter_by(login=login).one_or_none() if login else None
        if u is None:
            _HASH_FALSO = _HASH_FALSO or hash_senha(secrets.token_hex(8))
            confere_senha(senha or "", _HASH_FALSO)
            ok = False
        else:
            ok = confere_senha(senha or "", u.senha_hash)
        if not ok or not u.ativo:
            for c in chaves:
                _tentativas.setdefault(c, []).append(time.time())
            log.warning("login local recusado (login=%s)", login[:40])
            raise ErroLogin("Login ou senha inválidos." if not ok else "Seu acesso foi desativado pelo chefe.")
        _tentativas.pop(chaves[0], None)
        return _nova_sessao(s, u.id)


def _nova_sessao(s, usuario_id: int, id_token: str = "") -> str:
    sid = secrets.token_hex(32)
    s.add(Sessao(id=hashlib.sha256(sid.encode()).hexdigest(), usuario_id=usuario_id, id_token=id_token,
                 expira_em=agora() + timedelta(hours=SESSAO_MAX_HORAS)))
    s.query(Sessao).filter(Sessao.expira_em < agora()).delete()
    return sid


def encerrar_sessoes(s, usuario_id: int, exceto: str | None = None):
    q = s.query(Sessao).filter(Sessao.usuario_id == usuario_id)
    if exceto:
        q = q.filter(Sessao.id != hashlib.sha256(exceto.encode()).hexdigest())
    q.delete()


def garantir_primeiro_chefe():
    """Login local: cria o primeiro chefe (ADMIN_LOGIN/ADMIN_SENHA) se ainda não há chefe com senha."""
    if AUTH_MODO != "local":
        return
    with sessao() as s:
        tem = s.query(Usuario).filter(Usuario.papel == "chefe", Usuario.senha_hash.isnot(None),
                                      Usuario.ativo.is_(True)).first()
        if tem:
            return
        if not (ADMIN_LOGIN and ADMIN_SENHA):
            log.error("Nenhum chefe com login e senha. Defina ADMIN_LOGIN e ADMIN_SENHA e reinicie o app.")
            return
        login = normalizar_login(ADMIN_LOGIN)
        validar_senha(ADMIN_SENHA)
        if s.query(Usuario).filter_by(login=login).first():
            log.error("ADMIN_LOGIN %s já existe e não é chefe ativo com senha; nada foi alterado.", login)
            return
        u = Usuario(sub=f"local:{secrets.token_hex(8)}", nome=ADMIN_NOME, login=login,
                    senha_hash=hash_senha(ADMIN_SENHA), papel="chefe", opera=False)
        s.add(u)
        log.info("primeiro chefe criado: %s", login)


def configurado() -> bool:
    return bool(OIDC_ISSUER and OIDC_CLIENT_ID and OIDC_CLIENT_SECRET)


def _http() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=15, transport=TRANSPORTE_TESTE)


async def descoberta() -> dict:
    if _cache["disc"] and time.time() - _cache["disc_t"] < 3600:
        return _cache["disc"]
    async with _http() as h:
        r = await h.get(f"{OIDC_ISSUER}/.well-known/openid-configuration")
        r.raise_for_status()
    _cache.update(disc=r.json(), disc_t=time.time())
    return _cache["disc"]


async def _chave(kid: str):
    for forcar in (False, True):  # chave nova (rotação) → recarrega a JWKS uma vez
        if forcar or not _cache["jwks"] or time.time() - _cache["jwks_t"] > 3600:
            async with _http() as h:
                r = await h.get((await descoberta())["jwks_uri"])
                r.raise_for_status()
            _cache.update(jwks=r.json(), jwks_t=time.time())
        for k in _cache["jwks"].get("keys", []):
            if k.get("kid") == kid and k.get("use", "sig") == "sig":
                return jwt.PyJWK(k).key
    raise ErroLogin("chave de assinatura desconhecida")


async def validar(token: str, *, audiencia: str | None = None, nonce: str | None = None) -> dict:
    try:
        kid = jwt.get_unverified_header(token).get("kid", "")
        claims = jwt.decode(token, await _chave(kid), algorithms=["RS256", "RS384", "RS512", "ES256", "PS256"],
                            issuer=OIDC_ISSUER, audience=audiencia,
                            options={"require": ["exp", "iat", "iss"], "verify_aud": audiencia is not None},
                            leeway=30)
    except jwt.PyJWTError as e:
        raise ErroLogin(f"token inválido ({type(e).__name__})") from e
    if audiencia is None and claims.get("azp") != OIDC_CLIENT_ID:
        raise ErroLogin("token emitido para outro client")
    if nonce is not None and claims.get("nonce") != nonce:
        raise ErroLogin("nonce não confere")
    return claims


def papeis(claims: dict) -> set[str]:
    out = set((claims.get("realm_access") or {}).get("roles") or [])
    out |= set(((claims.get("resource_access") or {}).get(OIDC_CLIENT_ID) or {}).get("roles") or [])
    return out


async def url_login() -> tuple[str, str]:
    """URL do Keycloak + valor do cookie temporário (state, nonce, verifier)."""
    state, nonce, verifier = secrets.token_hex(16), secrets.token_hex(16), secrets.token_urlsafe(64)
    desafio = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = {"response_type": "code", "client_id": OIDC_CLIENT_ID, "redirect_uri": f"{APP_URL}/auth/callback",
              "scope": "openid profile email", "state": state, "nonce": nonce,
              "code_challenge": desafio, "code_challenge_method": "S256"}
    url = (await descoberta())["authorization_endpoint"] + "?" + urlencode(params)
    return url, _ser.dumps({"s": state, "n": nonce, "v": verifier})


async def concluir_login(code: str, state: str, cookie_oidc: str | None) -> str:
    """Troca o code, valida os tokens, atualiza o usuário e devolve o id da nova sessão."""
    try:
        tmp = _ser.loads(cookie_oidc or "", max_age=600)
    except BadSignature as e:
        raise ErroLogin("login expirado — tente de novo") from e
    if not secrets.compare_digest(tmp["s"], state or ""):
        raise ErroLogin("state não confere")
    async with _http() as h:
        r = await h.post((await descoberta())["token_endpoint"], data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": f"{APP_URL}/auth/callback",
            "client_id": OIDC_CLIENT_ID, "client_secret": OIDC_CLIENT_SECRET, "code_verifier": tmp["v"]})
    if r.status_code != 200:
        raise ErroLogin(f"o Keycloak recusou o código ({r.status_code})")
    tokens = r.json()
    idc = await validar(tokens["id_token"], audiencia=OIDC_CLIENT_ID, nonce=tmp["n"])
    acc = await validar(tokens["access_token"])
    if acc.get("sub") != idc.get("sub"):
        raise ErroLogin("tokens de usuários diferentes")
    roles = papeis(acc)
    if ROLE_CHEFE in roles:
        papel = "chefe"
    elif ROLE_OPERADOR in roles:
        papel = "operador"
    else:
        raise ErroLogin(f"sua conta não tem acesso ao FlexCast Escala (peça o grupo com a role "
                        f"{ROLE_OPERADOR} ou {ROLE_CHEFE})")
    nome = idc.get("name") or idc.get("preferred_username") or idc.get("email") or "Usuário"
    email = (idc.get("email") or acc.get("email") or "").lower()
    with sessao() as s:
        u = s.query(Usuario).filter_by(sub=idc["sub"]).one_or_none()
        if u is None:
            u = Usuario(sub=idc["sub"], nome=nome, email=email, papel=papel, nivel=1,
                        opera=papel == "operador")
            s.add(u)
            s.flush()
            from .escala import disponibilidade_padrao
            disponibilidade_padrao(s, u.id)
        else:
            u.nome, u.email, u.papel = nome, email, papel
        if not u.ativo:
            raise ErroLogin("seu acesso ao FlexCast Escala foi desativado pelo chefe")
        s.flush()
        return _nova_sessao(s, u.id, tokens["id_token"])


def _sessao_do_cookie(valor: str | None):
    if not valor:
        return None, None
    with sessao() as s:
        ss = s.get(Sessao, hashlib.sha256(valor.encode()).hexdigest())
        if not ss or ss.expira_em < agora():
            return None, None
        u = s.get(Usuario, ss.usuario_id)
        if not u or not u.ativo:
            return None, None
        s.expunge(u)
        return u, ss.id_token


async def url_logout(cookie: str | None) -> str:
    _, id_token = _sessao_do_cookie(cookie)
    if cookie:
        with sessao() as s:
            s.query(Sessao).filter_by(id=hashlib.sha256(cookie.encode()).hexdigest()).delete()
    if AUTH_MODO != "keycloak" or not configurado():
        return "/"
    fim = (await descoberta()).get("end_session_endpoint")
    if not fim:
        return "/"
    p = {"client_id": OIDC_CLIENT_ID, "post_logout_redirect_uri": f"{APP_URL}/"}
    if id_token:
        p["id_token_hint"] = id_token
    return fim + "?" + urlencode(p)


def usuario_atual(request: Request) -> Usuario:
    u, _ = _sessao_do_cookie(request.cookies.get(COOKIE))
    if not u:
        raise HTTPException(401, "Faça login para continuar.")
    return u


def so_chefe(u: Usuario = Depends(usuario_atual)) -> Usuario:
    if u.papel != "chefe":
        raise HTTPException(403, "Só o operador chefe/gestão pode fazer isso.")
    return u
