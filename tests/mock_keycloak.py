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
    return HTMLResponse(_pagina_login(q))


def _papel(roles: list[str]) -> tuple[str, str]:
    if "escala:chefe" in roles:
        return "Chefe", "g"
    if "escala:operador" in roles:
        return "Operador", ""
    return "Sem acesso ao app", "r"


def _pagina_login(q: dict) -> str:
    """Tela de escolha de usuário no visual FlexCast (é só um simulador: não há senha)."""
    origem = "/".join(q.get("redirect_uri", "").split("/")[:3])  # o app, para buscar o logo
    ocultos = "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">' for k, v in q.items())
    pessoas = ""
    for k, v in USUARIOS.items():
        papel, cor = _papel(v["roles"])
        ini = "".join(p[0] for p in v["name"].split()[:2]).upper()
        pessoas += (f'<button class="pessoa" name="u" value="{html.escape(k)}"><span class="av {cor}">{html.escape(ini)}</span>'
                    f'<span class="nm">{html.escape(v["name"])}<small>{html.escape(v["email"])}</small></span>'
                    f'<span class="tag {cor}">{papel}</span></button>')
    return f'''<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Entrar · BR Conecta (simulado)</title>
<style>
@font-face{{font-family:Montserrat;font-weight:700;src:url('{origem}/static/fonts/montserrat-latin-700-normal.woff2')}}
@font-face{{font-family:Poppins;font-weight:500;src:url('{origem}/static/fonts/poppins-latin-500-normal.woff2')}}
@font-face{{font-family:Inter;font-weight:400;src:url('{origem}/static/fonts/inter-latin-400-normal.woff2')}}
*{{box-sizing:border-box}}
body{{margin:0;min-height:100vh;background:#111;color:#F4F4F4;font:14px/1.5 Inter,'Segoe UI',sans-serif;
  display:flex;align-items:flex-start;justify-content:center;padding:6vh 16px}}
.caixa{{width:100%;max-width:440px;background:#181818;border:1px solid #2e2e2e;border-radius:12px;padding:28px}}
.topo{{display:flex;align-items:center;gap:10px;margin-bottom:6px}}
.topo img{{height:30px}}
.topo b{{font:700 14px Montserrat,sans-serif;letter-spacing:3px;text-transform:uppercase;color:#21A179;
  padding-left:10px;border-left:1px solid #2e2e2e}}
.sim{{display:inline-block;font:500 11px Poppins,sans-serif;color:#FFD447;background:rgba(255,212,71,.12);
  border:1px solid #FFD447;border-radius:999px;padding:1px 8px;margin:10px 0 4px}}
h1{{font:700 20px Montserrat,sans-serif;margin:8px 0 4px}}
p{{color:#9a9a9a;margin:0 0 18px}}
h2{{font:500 12px Poppins,sans-serif;letter-spacing:.9px;text-transform:uppercase;color:#21A179;margin:22px 0 8px}}
.pessoa{{width:100%;display:flex;align-items:center;gap:12px;background:#222;border:1px solid #2e2e2e;border-radius:10px;
  padding:10px 12px;margin-bottom:8px;color:inherit;font:inherit;text-align:left;cursor:pointer}}
.pessoa:hover{{border-color:#21A179}}
.av{{width:34px;height:34px;flex:none;border-radius:6px;background:#2e2e2e;color:#F4F4F4;display:flex;align-items:center;
  justify-content:center;font:700 12px Montserrat,sans-serif}}
.av.g{{background:#21A179;color:#111}} .av.r{{background:#3a2224;color:#e5484d}}
.nm{{flex:1;font-weight:600}} .nm small{{display:block;font-weight:400;color:#9a9a9a;font-size:12px}}
.tag{{font:500 11px Poppins,sans-serif;border:1px solid #2e2e2e;border-radius:999px;padding:2px 8px;color:#c8c8c8}}
.tag.g{{border-color:#21A179;color:#21A179}} .tag.r{{border-color:#e5484d;color:#e5484d}}
label{{display:block;font-size:12px;color:#9a9a9a;margin:10px 0 4px}}
input,select{{width:100%;font:inherit;color:#F4F4F4;background:#222;border:1px solid #2e2e2e;border-radius:8px;padding:9px 12px}}
input:focus,select:focus{{outline:2px solid #21A179;outline-offset:-1px}}
.btn{{width:100%;margin-top:14px;font:500 14px Poppins,sans-serif;border:0;border-radius:8px;padding:10px;background:#21A179;
  color:#111;cursor:pointer}} .btn:hover{{background:#26b888}}
.rodape{{font-size:12px;color:#8a8a8a;margin-top:18px}}
</style></head><body><div class="caixa">
<div class="topo"><img src="{origem}/static/img/logo-flexcast.png" alt="FlexCast"><b>Escala</b></div>
<span class="sim">Keycloak simulado · realm brconnecta</span>
<h1>Entrar com BR Conecta</h1>
<p>Escolha com quem entrar. No servidor de verdade, aqui fica o login corporativo do Keycloak.</p>
<h2>Pessoas cadastradas</h2>
<form method="post">{ocultos}{pessoas}</form>
<h2>Pessoa nova</h2>
<form method="post">{ocultos}
  <label for="nn">Nome</label><input id="nn" name="novo_nome" required autocomplete="off" placeholder="Nome do operador">
  <label for="ne">E-mail (opcional)</label><input id="ne" name="novo_email" type="email" autocomplete="off">
  <label for="np">Papel (grupo no Keycloak)</label>
  <select id="np" name="novo_papel"><option value="escala:operador">Operador</option><option value="escala:chefe">Chefe</option></select>
  <button class="btn" name="u" value="__novo__">Entrar como pessoa nova</button>
</form>
<div class="rodape">Simula alguém colocado no grupo do app no Keycloak. Sem senha: é só para teste.</div>
</div></body></html>'''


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
