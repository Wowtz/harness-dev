---
name: convencoes-angular
description: Convencoes ao tocar Angular. Leia antes de editar .ts ou .html.
---

# Convenções ao tocar Angular

Obedeça ao **Protocolo obrigatório de decisão humana** de `CLAUDE.md`, inclusive uma pergunta por turno e nenhuma ferramenta depois dela.

- Uma integração HTTP dirigida exige `chamada-http` e o endpoint correspondente ligados por evidência estruturada, com verbo e rota comprovados nos dois lados. Literal de URL/rota ou adjacência sem endpoint casado identifica candidato, mas não prova `Angular → .NET`. Antes de criar, procure endpoint e método Angular existentes.
- Reuse serviço já injetado no componente vizinho e o `baseUrl`/interceptor/cliente canônico.
- Nova rota, forma de payload, mecanismo de transporte, cliente/interceptor paralelo ou tecnologia que o repo não usa é decisão humana se não estiver no trabalho aprovado: mostre padrão atual e impacto, pergunte e pare.
- Dúvida de tipagem, import, DI ou compilação é técnica: confirme pelo código e `tsc`, não delegue ao humano.
- Ao terminar a unidade, `python .harness/validar_entrega.py` (build, testes e cobertura numa rodada só); não compile a cada trecho.
