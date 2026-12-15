# Pedido de implantação — FlexCast Agenda (HML)

Alexandre, preciso da sua ajuda para colocar no ar, em **homologação**, o **FlexCast Agenda**: a agenda dos
estúdios FlexCast (lida do Conexa) e quem opera cada gravação. No código e na infraestrutura o nome técnico continua
`flexcast-escala` (repositório, container, banco, DNS).

Ele segue o runbook:
- Docker no appstack, com Caddy próprio numa porta livre e rede bridge;
- banco próprio no PG18;
- segredos em hexadecimal, só no `.env` do servidor.

O login é do próprio app: cada pessoa tem login e senha, e o admin cadastra a equipe.

- **Código:** https://github.com/eduardohirle22/flexcast-escala (privado, branch `main`). Está provisoriamente no
  GitHub porque o SSH do GitLab recusa as minhas chaves (item 7).
- **Detalhes técnicos:** [`docs/implantacao.md`](implantacao.md) (passo a passo, validação, rollback) e
  [`.env.example`](../.env.example) (todas as variáveis comentadas).

A ordem sugerida: itens 1 e 2 (banco e rede), depois 3 a 5 (código, `.env` e subida), validação no item 6. A leitura
do Conexa (item 5) pode ficar para depois: o app sobe e funciona sem ela.

---

## 1. Banco — PG18 (bdpostgres 10.20.1.33)

```sql
-- senha: openssl rand -hex 24  (só hexadecimal; nunca a mesma de PROD)
CREATE USER escala WITH PASSWORD '<SENHA_HEX>';
CREATE DATABASE escala_hml OWNER escala;
REVOKE CONNECT ON DATABASE escala_hml FROM PUBLIC;
```

- Liberar o acesso do appstack (10.20.1.34) ao banco no `pg_hba.conf`, se ainda não houver regra para essa origem.
- O app cria e atualiza as próprias tabelas quando sobe. As mudanças são sempre aditivas, nunca apagam coluna.
- Incluir `escala_hml` (e depois `escala`) no `pg_dump` diário.

## 2. Rede — pfSense / HAProxy

- **Host Override:** `escala-hml.broffices.com.br` → `10.20.1.30` (só interno, sem registro A público).
- **Certificado:** ACME DNS-01 (Cloudflare) para esse nome.
- **Backend HAProxy:** `escala-hml` → `10.20.1.34:8090` (porta conferida livre em 12/12; por favor confirme). O TLS
  termina no HAProxy; o Caddy do app recebe HTTP puro na 8090.
- **Saída para a internet do appstack:** o build precisa baixar as imagens `python:3.11-slim` e `caddy:2` (Docker Hub),
  os pacotes Python (PyPI) e o código do GitHub (item 3).

## 3. Acesso ao código no GitHub (deploy key só de leitura)

O repositório é privado. O jeito mais seguro é uma **deploy key**: uma chave SSH do servidor que só lê esse repositório.

**No appstack** (usuário que vai fazer o deploy):

```bash
ssh-keygen -t ed25519 -N "" -C "appstack flexcast-escala (somente leitura)" -f ~/.ssh/flexcast_escala_deploy
cat >> ~/.ssh/config <<'EOF'
Host github-flexcast-escala
  HostName github.com
  User git
  IdentityFile ~/.ssh/flexcast_escala_deploy
  IdentitiesOnly yes
EOF
cat ~/.ssh/flexcast_escala_deploy.pub    # me mande SÓ esta linha (a chave pública)
```

Se a porta 22 de saída estiver bloqueada, use `HostName ssh.github.com` e acrescente `Port 443` no bloco acima.

**Eu** cadastro a chave pública no GitHub (repositório → Settings → Deploy keys → Add deploy key, **sem** permissão de
escrita) e te aviso. Depois disso, `ssh -T git@github-flexcast-escala` responde com o nome do repositório.

## 4. Código e `.env` no servidor

```bash
sudo mkdir -p /opt/apps && sudo chown "$USER" /opt/apps && cd /opt/apps
git clone git@github-flexcast-escala:eduardohirle22/flexcast-escala.git
cd flexcast-escala
cp .env.example .env.hml && nano .env.hml
timedatectl          # "System clock synchronized: yes" (necessário para o gwapi)
```

No `.env.hml`:

| Variável | Valor |
|---|---|
| `ENVIRONMENT` / `ENV_SLUG` / `APP_HTTP_PORT` | `HML` / `hml` / `8090` |
| `APP_URL` | `https://escala-hml.broffices.com.br` |
| `DATABASE_URL` | `postgresql://escala:<SENHA_HEX>@10.20.1.33:5432/escala_hml` |
| `SECRET_KEY` | `openssl rand -hex 32` |
| `AUTH_MODO` | `local` (login e senha do app; Keycloak não é necessário agora) |
| `ADMIN_LOGIN` / `ADMIN_SENHA` / `ADMIN_NOME` | o primeiro admin: me passe o login e a senha **por canal seguro**. Na primeira subida ele é criado; eu entro, troco a senha no "Meu perfil" e te aviso para **apagar `ADMIN_SENHA`** do arquivo |
| `CONEXA_FONTE` | `nenhuma` por enquanto (ver item 5) |
| `MODO_DISTRIBUICAO` | `automatico` |

O `deploy.sh` faz `chmod 600` no `.env.hml`. O arquivo nunca vai para o repositório (`.gitignore`).

## 5. Leitura do Conexa — a decidir com você

O app sabe ler o Conexa de dois jeitos. A troca é só no `.env` e um novo deploy:

1. **Pelo gwapi (recomendo — padrão da casa).** Ele já está dentro da rede, então não depende de o appstack sair para
   a internet. O que eu preciso está em [`docs/solicitacao-gwapi.md`](solicitacao-gwapi.md):
   - uma operação de leitura das reservas das 4 salas-estúdio na Connection `mysql-conexa`;
   - o ConsumerClient `flexcast-escala`, com o grant;
   - a chave HMAC.

   No `.env.hml`: `CONEXA_FONTE=gwapi`, `GWAPI_BASE_URL=https://gwapi-hml.broffices.com.br`,
   `GWAPI_CLIENT=flexcast-escala`, `GWAPI_SECRET_HEX=<chave>`. Esperar 60 s depois de criar a chave antes da primeira
   chamada.
2. **Direto na API do Conexa, com token** (desvio do runbook §7.1, ADR-006). Eu gero o token no Conexa. O appstack
   precisa conseguir sair para `https://<subdomínio>.conexa.app`. No `.env.hml`: `CONEXA_FONTE=api`,
   `CONEXA_BASE_URL`, `CONEXA_TOKEN`.

**Enquanto isso não sai:** `CONEXA_FONTE=nenhuma`. O app sobe normalmente, o `deploy.sh` só avisa, e a agenda mostra as
gravações cadastradas à mão. Assim já dá para validar banco, rede, login e a equipe.

Se `CONEXA_FONTE` for `gwapi` ou `api` com alguma variável faltando, o app e o `deploy.sh` **param** de propósito, para
não subir calado sem ler as reservas.

## 6. Subir e validar

```bash
cd /opt/apps/flexcast-escala
./deploy.sh --env-file .env.hml --expect-branch main
```

O `deploy.sh` faz isto:
- confere branch e variáveis;
- faz o build das imagens;
- sobe os containers com `restart: unless-stopped`;
- espera o `/health` responder `"status":"ok"`.

**Validação:**
1. `curl -s http://127.0.0.1:8090/health` → `{"status":"ok"}`.
2. Pela VPN, `https://escala-hml.broffices.com.br` → tela de login do FlexCast Agenda → entrar com o primeiro admin.
3. Senha errada → "Login ou senha inválidos".
4. Ajustes → quadro **Conexa** mostra a fonte. Com `gwapi`/`api`: "Puxar do Conexa" traz as reservas e a Agenda mostra
   "Conexa lido às HH:MM". Com `nenhuma`: aparece "desligado".
5. Logs: `docker compose --env-file .env.hml logs --tail 200 app`. O app só registra slug, status e request-id do gwapi.
   Nunca registra chave, token, senha ou dado de cliente.

**Atualizações:** quando eu avisar que há versão nova na `main`, basta rodar o mesmo
`./deploy.sh --env-file .env.hml --expect-branch main`. Ele faz o `git pull`, o build e sobe de novo.

**Produção:** depois de validado em HML, repetir com `.env.prod`:
- `ENVIRONMENT=PROD`, `ENV_SLUG=prod`, `APP_HTTP_PORT=8091`, banco `escala`;
- `escala.broffices.com.br`, `gwapi.broffices.com.br` e segredos **novos**.

Depois rodar `./deploy.sh --env-file .env.prod --expect-branch main --expect-sha <sha validado em HML>`.

## 7. GitLab (quando der)

O `ssh -T git@gitlab.broffices.com.br` recusa as minhas chaves (rsa e ed25519), mesmo cadastradas. Pode conferir minha
conta? Resolvido isso, passo o código para `broffices1/flexcast-escala` e trocamos o remoto do servidor.

## O que eu preciso de volta

- [ ] A chave **pública** da deploy key (item 3) — eu cadastro no GitHub.
- [ ] Confirmação da porta 8090 e do nome `escala-hml.broffices.com.br`.
- [ ] Sua decisão sobre o Conexa: gwapi (com prazo do grant) ou token direto.
- [ ] Aviso quando subir, para eu validar o login e a agenda pela VPN.

Se preferir, eu mesmo faço os itens 4 e 6 com um usuário SSH no appstack com acesso ao Docker.
