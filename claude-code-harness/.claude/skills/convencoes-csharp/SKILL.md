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
- **Sem comentário** no arquivo criado ou tocado (remova os que já existem): o nome diz o que faz, o teste diz a regra. Só diretiva de ferramenta fica.
- **Cancelamento:** método assíncrono com I/O recebe o `CancellationToken` como último parâmetro e o repassa até o I/O; nunca `CancellationToken.None`/`default` no meio do caminho nem token em campo; nada obrigatório depois do commit no token da requisição — a mensagem vai pela outbox na mesma transação (`harness_exemplo cancelamento`, `outbox-e-inbox`).
- **Consultas:** nada de consulta, `SaveChanges` ou leitura de repositório dentro de laço ou de `Select`/`Task.WhenAll` (N+1); coluna pura no filtro (sem `ToLower()`, `Contains` → `LIKE '%x%'`, `.Year`); índice desconhecido se pergunta ao humano (`harness_indices`); a prova de N+1 é o teste de contagem 1 × 10 (`harness_exemplo teste-contagem-consultas`); SQL bruto só medido contra o LINQ, parametrizado (`harness_exemplo consulta-sql-bruta`).
- **Tipo novo nasce do esqueleto**: `harness_receita <papel> nome=<Novo>` dá arquivo, namespace, assinaturas e o contrato ratificado do papel (bases, `sealed`, `record`); `harness_exemplo <papel>` dá a forma de referência e o "Não faça" — worker (`BackgroundService` com escopo por iteração), producer (interface na Application, broker na Infrastructure, outbox), consumer (fino e idempotente), job, handlers, eventos, entidade, objeto de valor, repositório, cliente HTTP, options, testes. O canônico do repositório vem antes do exemplo.
- **DDD** (Evans, Vernon, guia de microsserviços da Microsoft): entidade com comportamento e invariantes protegidas (sem `set` público; `pedido.Aprovar()`, não `pedido.Status = ...`); objeto de valor `record` validado na criação; agregado pequeno, outro agregado por Id, um por transação; repositório por raiz, devolvendo agregado e nunca `IQueryable`; evento de domínio no passado; domínio sem EF/HTTP/mensageria.
- **KISS**: o mais simples que cumpre o critério; sem Strategy/Factory/interface sem o problema presente.
- **C#/.NET (Microsoft)**: `async` de ponta a ponta com `CancellationToken`, nunca `.Result`/`.Wait()`/`async void`; nullable honrado; `ILogger<T>` com template estruturado; `IOptions<T>`; `IHttpClientFactory`; `TimeProvider`/UTC; `record` para dado, `sealed` por padrão, `IReadOnlyList<T>` exposto; `catch` só do que trata e `throw;`.
- **Consultas (EF Core *Efficient Querying*)**: leitura com `AsNoTracking()` + `Select` para DTO; `Where`/`OrderBy`/`Skip`/`Take` antes de materializar (nunca `ToList()` antes do `Where`); sem consulta em laço (N+1); `AsSplitQuery()` com vários `Include` de coleção; `AnyAsync` em vez de `Count() > 0`; predicado traduzível para SQL; `ExecuteUpdateAsync`/`ExecuteDeleteAsync` em lote; otimização só com o SQL gerado (`ToQueryString()`) e o plano medidos. Detalhe e fontes: `.harness/referencia-harness.md` §12.1.
- Dúvida de sintaxe, tipo, registro ou compilação é técnica: use código/build, não pergunte preferência.
- Ao terminar a unidade, `python .harness/validar_entrega.py` (build, testes e cobertura numa rodada só); não compile a cada trecho.
