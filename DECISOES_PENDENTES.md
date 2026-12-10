# Decisões pendentes

| Item | Com quem | Observação |
|---|---|---|
| Token da API do Conexa (`CONEXA_TOKEN`) e endereço `https://SUBDOMINIO.conexa.app/index.php/api/v2` | Eduardo (admin do Conexa) | fonte em uso agora (ADR-006) |
| Ciência do desvio do runbook §7.1 (Conexa direto) | Alexandre | voltar para o gwapi quando o grant sair |
| Grant no gwapi (HML) + chave HMAC do cliente `flexcast-escala` | operador do gwapi (Alexandre) | enviar `docs/solicitacao-gwapi.md`; se `conexa.agendamentos_por_dia` servir, ajustar `GWAPI_OP_RESERVAS` |
| Client `flexcast-escala-hml`, roles e grupos no Keycloak | admin do Keycloak | `docs/keycloak.md` |
| Banco `escala_hml`/`escala` no PG18 | admin do Postgres | `docs/implantacao.md` §1 |
| DNS interno + certificado + backend HAProxy (portas 8090/8091) | admin do pfSense | confirmar que 8090/8091 estão livres no appstack |
| Acesso ao appstack para o deploy (usuário SSH ou execução pelo Alexandre) | Alexandre | o agente não faz deploy em produção |
| Acesso de operadores fora do escritório | Alexandre/Eduardo | app interno = só VPN/LAN; celular precisa da VPN |
| GitLab Runner para rodar os testes no CI | Alexandre | `.gitlab-ci.yml` já pronto; sem runner os jobs ficam parados |
