# Implantação no appstack (BR.Offices)

Segue o `Runbook_Sistema_Central_BROffices_v3`. Sempre **HML primeiro**; PROD só depois de validado,
com segredos novos. O app fica só na rede interna (VPN/LAN), como todo app interno da casa.

```
navegador (VPN/LAN) → DNS pfSense escala[-hml].broffices.com.br → 10.20.1.30
  → HAProxy :443 (TLS, Let's Encrypt DNS-01) → appstack 10.20.1.34:8090 (HML) / :8091 (PROD)
    → Caddy do app → container app :8000
```

## 1. Banco (bdpostgres 10.20.1.33) — admin do Postgres

```sql
-- senha: openssl rand -hex 24 (nunca reaproveitar entre HML e PROD)
CREATE USER escala WITH PASSWORD '<SENHA_HEX>';
CREATE DATABASE escala_hml OWNER escala;
CREATE DATABASE escala OWNER escala;
REVOKE CONNECT ON DATABASE escala_hml, escala FROM PUBLIC;
```
O app cria as próprias tabelas na subida (mudanças sempre aditivas).
Backup: incluir `escala` no `pg_dump` diário.

## 2. Rede — admin do pfSense/HAProxy

- **DNS Resolver → Host Overrides**: `escala-hml.broffices.com.br` e `escala.broffices.com.br` → `10.20.1.30`.
- **Certificado**: ACME DNS-01 Cloudflare (token `DNS-PRIME-BROFFICES`) para os dois nomes. Não criar registro A público.
- **HAProxy**: backend `escala-hml` → `10.20.1.34:8090`; backend `escala` → `10.20.1.34:8091`; ACL por Host header.
- Diagnóstico: `nslookup escala.broffices.com.br` deve responder `10.20.1.30`.

## 3. Login e fonte do Conexa

- **Login local (em uso, ADR-007):** `AUTH_MODO=local`. Preencher `ADMIN_LOGIN` e `ADMIN_SENHA` no `.env` para criar o
  primeiro admin na primeira subida; ele entra, troca a senha no "Meu perfil" (tocando no nome, no topo) e cadastra a equipe em Equipe. Depois,
  apagar `ADMIN_SENHA` do `.env`.
- Keycloak (opcional, `AUTH_MODO=keycloak`): ver [keycloak.md](keycloak.md).
- **Conexa direto (em uso agora, ADR-006):** no Conexa, Configurações → Integrações → API → gerar token; colocar em
  `CONEXA_TOKEN` com `CONEXA_FONTE=api` e `CONEXA_BASE_URL` no `.env`. Quem gera o token é o administrador do Conexa.
- gwapi (padrão da casa, recomendado): enviar [solicitacao-gwapi.md](solicitacao-gwapi.md); receber slug/versão/maxRows e a chave HMAC por canal seguro.
- **Ainda sem liberação:** `CONEXA_FONTE=nenhuma`. O app sobe sem ler o Conexa (o `deploy.sh` só avisa) e dá para validar
  banco, rede, login e equipe. Com `gwapi`/`api` e variável faltando, o app e o `deploy.sh` param de propósito.

## 4. Código no servidor (appstack)

```bash
# deploy key read-only do servidor no GitHub (passo a passo em pedido-alexandre.md, item 3);
# quando o código for para o GitLab: git@gitlab.broffices.com.br:broffices1/flexcast-escala.git
sudo mkdir -p /opt/apps && cd /opt/apps
git clone git@github-flexcast-escala:eduardohirle22/flexcast-escala.git
cd flexcast-escala
cp .env.example .env.hml && nano .env.hml      # preencher; segredos hex
timedatectl                                    # NTP precisa estar sincronizado (HMAC do gwapi)
./deploy.sh --env-file .env.hml --expect-branch main
```

Os containers sobem com `restart: unless-stopped`: voltam sozinhos depois de reinício do servidor ou do Docker.
Se der 502 depois de `--force-recreate` no Ubuntu 26.04: `sudo systemctl restart docker` (runbook, apêndice A).

## 5. Validação (HML)

1. `curl -s http://127.0.0.1:8090/health` → `{"status":"ok"}`
2. `https://escala-hml.broffices.com.br` pela VPN → login e senha do primeiro admin → agenda.
3. Senha errada → "Login ou senha inválidos"; cadastrar um operador em Equipe e entrar com ele em outro navegador.
4. Configurações → fonte do Conexa configurada e última leitura sem erro.
5. Configurações → **Divisão automática**: "ligada · já entra confirmada" e uma "Última divisão" recente
   (roda a cada leitura do Conexa, `sync_intervalo_min`, padrão 10 min). Um operador cadastrado com
   disponibilidade deve ver as gravações dos próximos dias em "Minha agenda" sem ninguém confirmar.
6. Sair → volta para a tela de login.

## 6. Produção

Repetir com `.env.prod` (`ENVIRONMENT=PROD`, `ENV_SLUG=prod`, `APP_HTTP_PORT=8091`, banco `escala`,
client `flexcast-escala`, `gwapi.broffices.com.br` e chave **nova**):

```bash
./deploy.sh --env-file .env.prod --expect-branch main --expect-sha <sha validado em HML>
```

## Divisão automática

O próprio container divide a escala, sem cron nem serviço extra: a cada ciclo (padrão 10 min) ele lê o
Conexa e divide os próximos `sync_dias` dias (padrão 14) entre os operadores, pela fila de prioridade,
disponibilidade, nível, teto de horas no dia e equilíbrio na semana. Quem já está escalado não é trocado.

- `MODO_DISTRIBUICAO=automatico` no `.env` (já no `.env.example`): entra confirmada para o operador.
  Com `sugestao`, o admin confirma cada dia na Agenda. Se o admin trocar o modo em Configurações, vale a
  escolha dele (fica no banco).
- Se o Conexa não responder (token/grant ainda não liberado), a divisão roda mesmo assim com as reservas
  já salvas e as cadastradas à mão.
- Um único worker por ambiente (o `Dockerfile` já sobe assim): o ciclo roda dentro do processo.
- Para desligar só a leitura e a divisão automáticas (manutenção): `SYNC_DESLIGADO=1` no `.env` e novo deploy.

## Rollback

```bash
git switch -c rollback/<sha-anterior> <sha-anterior>
./deploy.sh --env-file .env.prod --expect-branch rollback/<sha-anterior> --expect-sha <sha-anterior>
```

## Diagnóstico

`docker compose --env-file .env.hml logs --tail 200 app` · o app registra só slug, status e request-id do gwapi
(nunca payload nem PII).
