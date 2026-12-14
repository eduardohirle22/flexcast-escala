"""Simulador de Keycloak (OIDC) para testes e demonstração local: realm brconnecta, client confidencial
flexcast-escala, PKCE S256 obrigatório, tokens RS256 assinados e JWKS.

Rodar sozinho:  .venv\\Scripts\\python.exe tests\\mock_keycloak.py   (porta 8021)
Issuer: http://127.0.0.1:8021/realms/brconnecta · client secret: segredo-teste
Na tela de login, escolha um dos usuários de exemplo (não há senha: é só um simulador).
"""
import base64
import hashlib
import html
import os
import secrets
import time
from urllib.parse import urlencode

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

ISSUER = os.environ.get("MOCK_ISSUER", "http://127.0.0.1:8021/realms/brconnecta")
CLIENT_ID, CLIENT_SECRET = "flexcast-escala", "segredo-teste"
_chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KID = "teste-1"
USUARIOS = {
    "chefe": {"sub": "u-chefe", "name": "Chefe Teste", "email": "chefe@teste.local", "roles": ["escala:chefe"]},
    "ana": {"sub": "u-ana", "name": "Ana", "email": "ana@teste.local", "roles": ["escala:operador"]},
    "bruno": {"sub": "u-bruno", "name": "Bruno", "email": "bruno@teste.local", "roles": ["escala:operador"]},
    "caio": {"sub": "u-caio", "name": "Caio", "email": "caio@teste.local", "roles": ["escala:operador"]},
    "duda": {"sub": "u-duda", "name": "Duda", "email": "duda@teste.local", "roles": ["escala:operador"]},
    "semacesso": {"sub": "u-x", "name": "Sem Acesso", "email": "x@teste.local", "roles": ["outro-app"]},
}
codigos: dict[str, dict] = {}
app = FastAPI()
P = "/realms/brconnecta"


@app.get(P + "/.well-known/openid-configuration")
async def disc():
    return {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
            "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
            "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
            "end_session_endpoint": f"{ISSUER}/protocol/openid-connect/logout"}


@app.get(P + "/protocol/openid-connect/certs")
async def certs():
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(_chave.public_key(), as_dict=True)
    jwk.update(kid=KID, use="sig", alg="RS256")
    return {"keys": [jwk]}


@app.get(P + "/protocol/openid-connect/auth")
async def autorizar(request: Request, login_hint: str = ""):
    q = dict(request.query_params)
    if q.get("client_id") != CLIENT_ID or q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
        return JSONResponse({"error": "invalid_request"}, status_code=400)
    if login_hint in USUARIOS:
        return _emitir_codigo(q, login_hint)
    itens = "".join(f'<button name="u" value="{k}">{html.escape(v["name"])} — {", ".join(v["roles"])}</button><br>'
                    for k, v in USUARIOS.items())
    ocultos = "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">' for k, v in q.items())
    novo = ('<hr><h3>Pessoa nova (simula alguém colocado no grupo do Keycloak)</h3>'
            '<p>Nome <input name="novo_nome"> E-mail <input name="novo_email" type="email"> '
            '<select name="novo_papel"><option value="escala:operador">operador</option>'
            '<option value="escala:chefe">chefe</option></select> '
            '<button name="u" value="__novo__">Entrar como pessoa nova</button></p>')
    return HTMLResponse(f'<meta charset="utf-8"><h2>Keycloak simulado — brconnecta</h2>'
                        f'<form method=post>{ocultos}{itens}{novo}</form>')


@app.post(P + "/protocol/openid-connect/auth")
async def autorizar_post(request: Request):
    f = dict(await request.form())
    u = f.pop("u")
    nome, email, papel = (f.pop(k, "").strip() for k in ("novo_nome", "novo_email", "novo_papel"))
    if u == "__novo__":
        if not nome:
            return HTMLResponse("Informe o nome.", status_code=400)
        u = "u-" + secrets.token_hex(4)
        USUARIOS[u] = {"sub": u, "name": nome, "email": email or f"{u}@teste.local",
                       "roles": [papel if papel in ("escala:operador", "escala:chefe") else "escala:operador"]}
    if u not in USUARIOS:
        return HTMLResponse("Usuário desconhecido.", status_code=400)
    return _emitir_codigo(f, u)


def _emitir_codigo(q: dict, usuario: str):
    code = secrets.token_hex(16)
    codigos[code] = {"u": usuario, "nonce": q.get("nonce"), "challenge": q["code_challenge"],
                     "redirect": q["redirect_uri"]}
    return RedirectResponse(q["redirect_uri"] + "?" + urlencode({"code": code, "state": q.get("state", "")}),
                            status_code=302)


def _jwt(claims: dict) -> str:
    agora = int(time.time())
    return jwt.encode({"iss": ISSUER, "iat": agora, "exp": agora + 300, **claims}, _chave, algorithm="RS256",
                      headers={"kid": KID})


@app.post(P + "/protocol/openid-connect/token")
async def token(grant_type: str = Form(...), code: str = Form(...), redirect_uri: str = Form(...),
                client_id: str = Form(...), client_secret: str = Form(""), code_verifier: str = Form("")):
    c = codigos.pop(code, None)
    if grant_type != "authorization_code" or not c or client_id != CLIENT_ID or client_secret != CLIENT_SECRET \
            or redirect_uri != c["redirect"]:
        return JSONResponse({"error": "invalid_grant"}, status_code=400)
    desafio = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest()).rstrip(b"=").decode()
    if desafio != c["challenge"]:
        return JSONResponse({"error": "invalid_grant", "error_description": "PKCE"}, status_code=400)
    u = USUARIOS[c["u"]]
    base = {"sub": u["sub"], "email": u["email"], "name": u["name"], "preferred_username": c["u"]}
    return {"token_type": "Bearer", "expires_in": 300,
            "id_token": _jwt({**base, "aud": CLIENT_ID, "azp": CLIENT_ID, "nonce": c["nonce"]}),
            "access_token": _jwt({**base, "aud": "account", "azp": CLIENT_ID,
                                  "resource_access": {CLIENT_ID: {"roles": u["roles"]}}})}


@app.get(P + "/protocol/openid-connect/logout")
async def logout(post_logout_redirect_uri: str = "/", id_token_hint: str = ""):
    return RedirectResponse(post_logout_redirect_uri, status_code=302)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8021)
