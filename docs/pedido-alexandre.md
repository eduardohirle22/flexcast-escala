# Pedido de implantação — FlexCast Escala

Alexandre, preciso da sua ajuda para colocar no ar, em **homologação**, o FlexCast Escala: agenda dos estúdios
(lida do Conexa) e escala dos operadores. Ele segue o runbook: Docker no appstack com Caddy próprio, login pelo
banco próprio no PG18 e segredos hex. O login é do próprio app (login e senha por pessoa, ver item 3). O passo a passo completo está em `docs/implantacao.md`.

**Código:** https://github.com/eduardohirle22/flexcast-escala (privado; branch `main`).
Provisório no GitHub porque o SSH do GitLab recusa as minhas chaves (ver item 6).

## 1. Banco (bdpostgres 10.20.1.33)
```sql
CREATE USER escala WITH PASSWORD '<openssl rand -hex 24>';
CREATE DATABASE escala_hml OWNER escala;
REVOKE CONNECT ON DATABASE escala_hml FROM PUBLIC;
```
Incluir no `pg_dump` diário.

## 2. Rede (pfSense / HAProxy)
- Host Override: `escala-hml.broffices.com.br` → `10.20.1.30` (só interno, sem registro público).
- Certificado ACME DNS-01 (Cloudflare) para esse nome.
- Backend HAProxy `escala-hml` → `10.20.1.34:8090` (porta conferida livre em 12/12).

## 3. Login — decisão para sua ciência
Por decisão minha, cada pessoa entra com **login e senha do próprio app** (`AUTH_MODO=local`, ADR-007): eu, como
chefe, cadastro a equipe e redefino senhas. Senhas só em hash PBKDF2, limite de tentativas, sessões no servidor.
O primeiro chefe vem de `ADMIN_LOGIN`/`ADMIN_SENHA` no `.env.hml` (apagar a senha de lá depois do primeiro acesso).
**Não é preciso criar client no Keycloak agora.** Se um dia quisermos o BR Conecta, é só configurar:

### Keycloak (opcional — authhml, realm `brconnecta`)
- Client **confidencial** `flexcast-escala-hml`, Standard flow, PKCE S256.
- Redirect URI: `https://escala-hml.broffices.com.br/auth/callback`. Post-logout: `https://escala-hml.broffices.com.br/`.
- Roles do client: `escala:chefe` e `escala:operador`, com o mapper de client roles no access token.
- Grupos: `/flexcast/chefes-operacao` → `escala:chefe`; `/flexcast/operadores` → `escala:operador`.
- O client secret vai só para o `.env.hml`. Detalhes em `docs/keycloak.md`.

## 4. Deploy no appstack
```bash
sudo mkdir -p /opt/apps && cd /opt/apps
git clone https://github.com/eduardohirle22/flexcast-escala.git   # precisa de deploy key read-only (eu cadastro no GitHub)
cd flexcast-escala && cp .env.example .env.hml && nano .env.hml
timedatectl
./deploy.sh --env-file .env.hml --expect-branch main
```
O `deploy.sh` confere as variáveis antes de subir e espera `/health` responder `"status":"ok"`. Os containers usam
`restart: unless-stopped`.

## 5. Conexa — decisão para sua ciência
Para entrar em uso logo, o app lê a **API v2 do Conexa direto com token** (`CONEXA_FONTE=api`), em vez do gwapi.
É um desvio do runbook §7.1, registrado no ADR-006. Com o token só no `.env`, o app lê apenas as reservas das 4
salas-estúdio e o nome do cliente. Quando der, peço o grant no gwapi (`docs/solicitacao-gwapi.md`) e troco só
pela configuração.

## 6. GitLab
O `ssh -T git@gitlab.broffices.com.br` recusa as minhas chaves (rsa e ed25519) mesmo depois de cadastradas.
Pode conferir minha conta? Depois disso crio `broffices1/flexcast-escala` e passo o código para lá.

Ao terminar, me avise que eu valido o login e a agenda pela VPN. Se preferir, posso fazer o item 4 com um usuário
SSH no appstack com acesso ao Docker.
