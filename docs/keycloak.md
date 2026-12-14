# Keycloak — configuração do FlexCast Escala

Padrão BR Conecta (`keycloak-padrao-uso.md`). Instância única da casa: `https://authhml.broffices.com.br`,
realm **`brconnecta`** (o "hml" no nome é herança — vale para produção também).

## Client (um por ambiente)

| Campo | HML | PROD |
|---|---|---|
| Client ID | `flexcast-escala-hml` | `flexcast-escala` |
| Client authentication | **On** (confidential — o backend troca o código) | On |
| Standard flow | On · Direct access grants **Off** · Implicit **Off** | idem |
| PKCE (Advanced → Proof Key for Code Exchange) | **S256** | S256 |
| Valid redirect URIs | `https://escala-hml.broffices.com.br/auth/callback` | `https://escala.broffices.com.br/auth/callback` |
| Valid post logout redirect URIs | `https://escala-hml.broffices.com.br/` | `https://escala.broffices.com.br/` |
| Web origins | `https://escala-hml.broffices.com.br` | `https://escala.broffices.com.br` |

Nunca `*` em redirect. O **client secret** vai só no `.env` do servidor (`OIDC_CLIENT_SECRET`).

## Roles e grupos (permissões sempre por grupo)

1. No client, aba **Roles**: criar `escala:chefe` e `escala:operador`.
2. **Groups**: `/flexcast/operadores` → role `escala:operador`; `/flexcast/admins-operacao` → role `escala:chefe` (admin).
3. Colocar cada pessoa no grupo. No primeiro login ela aparece na tela **Equipe** do app; o admin ajusta nível e WhatsApp.
4. **Client scopes → dedicated scope → Mappers**: garantir o mapper "client roles" (`resource_access.${client_id}.roles`)
   no access token. O app também aceita a role em `realm_access.roles`.
5. Recomendado: 2FA (OTP) obrigatório para o grupo de admins.

Quem não tem nenhuma das duas roles recebe "não tem acesso" — o app é deny-by-default.

## Sessão

O app guarda a sessão no servidor (cookie httpOnly com id aleatório; no banco, só o hash) por até
`SESSAO_MAX_HORAS` (10 h, igual ao SSO Session Max). Sair encerra a sessão no app e no Keycloak (`end_session_endpoint`).
