# Decisões pendentes

| Item | Com quem | Observação |
|---|---|---|
| Fonte do Conexa no servidor: gwapi (recomendado) ou token direto | Eduardo + Alexandre | até decidir, `CONEXA_FONTE=nenhuma` (o app sobe sem ler o Conexa) |
| Token da API do Conexa (`CONEXA_TOKEN`) e endereço `https://SUBDOMINIO.conexa.app/index.php/api/v2` | Eduardo (admin do Conexa) | só se a escolha for o token direto (ADR-006); o appstack precisa sair para a internet |
| Ciência do desvio do runbook §7.1 (Conexa direto) | Alexandre | voltar para o gwapi quando o grant sair |
| Grant no gwapi (HML) + chave HMAC do cliente `flexcast-escala` | operador do gwapi (Alexandre) | enviar `docs/solicitacao-gwapi.md`; se `conexa.agendamentos_por_dia` servir, ajustar `GWAPI_OP_RESERVAS` |
| Ciência de que o app guarda a descrição da reserva com e-mails/telefones de clientes (ADR-008) | Alexandre | visível só para chefes e o operador escalado; nada em log/histórico |
| Ciência do login próprio do app em vez do BR Conecta (ADR-007) | Alexandre | Keycloak só se/quando quiserem voltar (`AUTH_MODO=keycloak`) |
| Client `flexcast-escala-hml`, roles e grupos no Keycloak | admin do Keycloak | **opcional** enquanto `AUTH_MODO=local`; `docs/keycloak.md` |
| Banco `escala_hml`/`escala` no PG18 | admin do Postgres | `docs/implantacao.md` §1 |
| DNS interno + certificado + backend HAProxy (portas 8090/8091) | admin do pfSense | confirmar que 8090/8091 estão livres no appstack |
| Acesso ao appstack para o deploy (usuário SSH ou execução pelo Alexandre) | Alexandre | o agente não faz deploy em produção |
| Deploy key do appstack no GitHub (só leitura) | Alexandre gera, Eduardo cadastra | `docs/pedido-alexandre.md` item 3 |
| Acesso de operadores fora do escritório | Alexandre/Eduardo | app interno = só VPN/LAN; celular precisa da VPN |
| GitLab Runner para rodar os testes no CI | Alexandre | `.gitlab-ci.yml` já pronto; sem runner os jobs ficam parados |
