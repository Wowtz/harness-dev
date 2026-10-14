---
name: convencoes-csharp
description: Convencoes ao tocar C#. Leia antes de editar .cs ou .csproj.
---

# Convenções ao tocar C#

Obedeça ao **Protocolo obrigatório de decisão humana** de `CLAUDE.md`, inclusive uma pergunta por turno e nenhuma ferramenta depois dela.

- Antes de criar controller, endpoint, consumer/handler/producer, serviço, repositório ou contrato, cite receita e exemplar canônico do catálogo.
- Rota = `[Route]` da controller + `[HttpX]` do método. Verifique duplicidade por verbo+rota normalizada. Direção federada HTTP requer ainda a `chamada-http` correspondente e o endpoint ligados por evidência estruturada.
- **Arquivo tocado sai no padrão** (§12: Clean Architecture da Microsoft, SOLID, Clean Code, YAGNI e DRY). O que ele precisa está no diagnóstico `python .harness/estrutura_codigo.py <arquivo>` e na seção **Reforma** do dossiê; ponto sem desenho no dossiê é descoberta, não improviso.
- Dependência entra por construtor e por **interface** (DIP): na aplicação e na apresentação, nunca classe concreta da solução. A interface mora no Domain/Application, pequena e por necessidade de quem usa (ISP); o registro interface → implementação vai para o composition root (`Program.cs` + método de extensão de registro da camada). Interface ausente no catálogo exige checar composition root/varredura antes de concluir que falta registro.
- Command/query/DTO é `record` ou `init`, sem método; regra vai para o handler. Comportamento novo é tipo novo, não mais um ramo num `switch` existente (OCP).
- Antes de escrever lógica, procure quem já faz (`harness_buscar`, gêmeos de `harness_no`): reuse ou extraia para um lugar só (DRY). Nada de parâmetro, flag ou extensão sem critério que use (YAGNI).
- Tópicos/filas vêm de `lit:`. O literal identifica canal ou candidato, mas não prova publicador, consumidor ou direção; mensageria dirigida exige `publica-em` e `consome-de` para o mesmo canal. Não digite literal novo sem decisão explícita.
- Novo framework, pacote, transporte, rota pública, tópico/fila, forma de contrato ou desvio de canônico é decisão humana quando não estiver fechado no trabalho aprovado: mostre a alternativa existente, impactos, pergunte e pare.
- Dúvida de sintaxe, tipo, registro ou compilação é técnica: use código/build, não pergunte preferência.
- Ao terminar a unidade, `python .harness/validar_entrega.py` (build, testes e cobertura numa rodada só); não compile a cada trecho.
