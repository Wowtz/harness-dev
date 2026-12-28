---
inclusion: fileMatch
fileMatchPattern: ["**/*.ts", "**/*.html"]
---
# Convenções ao tocar Angular

Obedeça ao **Protocolo obrigatório de decisão humana** de `harness.md`, inclusive uma pergunta por turno e nenhuma ferramenta depois dela.

- Uma integração HTTP dirigida exige `chamada-http` e o endpoint correspondente ligados por evidência estruturada, com verbo e rota comprovados nos dois lados. Literal de URL/rota ou adjacência sem endpoint casado identifica candidato, mas não prova `Angular → .NET`. Antes de criar, procure endpoint e método Angular existentes.
- Reuse serviço já injetado no componente vizinho e o `baseUrl`/interceptor/cliente canônico.
- **Arquivo tocado sai no padrão** (§12): método até 40 linhas, 5 parâmetros e complexidade 10, arquivo até 300 linhas, nada duplicado — antes de escrever, procure método, pipe ou serviço que já faz (DRY) — e nada "para o futuro" (YAGNI). O diagnóstico é `python .harness/estrutura_codigo.py <arquivo>`. Componente apresenta; regra de negócio e HTTP ficam no service.
- Nova rota, forma de payload, mecanismo de transporte, cliente/interceptor paralelo ou tecnologia que o repo não usa é decisão humana se não estiver no trabalho aprovado: mostre padrão atual e impacto, pergunte e pare.
- **Sem comentário** no arquivo criado ou tocado (remova os que já existem); só diretiva de ferramenta (`// eslint-`, `// @ts-`) fica. **KISS**: o mais simples que cumpre o critério, sem abstração sem o problema presente.
- **Segurança:** o navegador não guarda token nem decide permissão (quem decide é a API); sem `bypassSecurityTrust*`, `innerHTML` com valor de fora, `eval` nem segredo no pacote do front; endereço de redirecionamento e origem de `postMessage` vêm de lista fechada. CSV montado no navegador neutraliza texto que começa com `=`, `+`, `-` ou `@` (`harness_exemplo exportar-planilha`). Pacote novo: `python .harness/seguranca.py --pacote npm/<pacote>` antes do `npm install`. Dúvida: `harness_seguranca <tema>` e `harness_exemplo sessao-no-navegador`.
- Service ou componente novo: `harness_receita angular-service|angular-component nome=<Novo>` dá o arquivo e as assinaturas pela forma do canônico; `harness_exemplo angular-service|angular-component`, a forma de referência e o "Não faça". Estilo é o do eslint/prettier do repositório (o validador confere).
- Dúvida de tipagem, import, DI ou compilação é técnica: confirme pelo código e `tsc`, não delegue ao humano.
- Ao terminar a unidade, `python .harness/validar_entrega.py` (build, testes e cobertura numa rodada só); não compile a cada trecho.
