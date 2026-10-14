# Arquitetura — como se faz AQUI · GERADO 2026-09-09 03:43Z (não editar; decisões humanas em decisoes-arquitetura.json)

Receitas derivadas do código real deste repositório. Cada receita aponta um exemplar (arquivo:linha) e mostra só assinaturas — o corpo você lê no arquivo.
Estado de cada pattern: presente = evidência no grafo · sinais parciais = nome/pasta sem relação confirmada · não encontrado = no que o extrator lê, não no mundo.

## 0. Identidade desta aplicação
- linguagens: cs (39 nós), ts (8 nós)
- forma: **uma unidade implantável (serviço único neste repo)** — executável: `Laqus.Api`; 1 projeto(s) de biblioteca
- portas de entrada externas: 3 (endpoints + consumers)
- jobs/workers: 1 (execução interna ou agendada; não contam como porta externa)
- **Monolito × microserviço não se decide neste repo.** Este repo é uma unidade; se há outras, elas estão nos outros repositórios — veja `topologia-repos.md` (gerado por `extrair.py --federar`): lá aparece quantos serviços existem e como conversam.

## 1. Idioma dos identificadores
- **pt** — tokens pt: 29, en: 1 · ex. pt: `LiquidacaoConsumer`, `CustodiaController`, `Liquidar`, `Obter` · ex. en: `ExecuteAsync`
- Regra derivada: **novos métodos, classes e campos de negócio em português**; sufixos de framework (Controller, Handler, Async) ficam como o código já usa.

## 2. Projetos e camadas (.csproj → ProjectReference)
- `Laqus.Api` (executável) → `Laqus.Dominio`
- `Laqus.Dominio` → (sem referências)
- pacotes que definem estilo: `MediatR`, `Microsoft.EntityFrameworkCore`

## 3. Composição e DI
- composition root(s): `Api/Program.cs`
- varredura/registro em bloco: `AddMediatR` em Api/Program.cs:2
- varredura/registro em bloco: `AddDbContext` em Api/Program.cs:3
- varredura/registro em bloco: `AddHostedService` em Api/Program.cs:6
- DbContext: `CustodiaDbContext`
- registros explícitos: 2 (scoped: 2). Exemplos:
  - `IOrdemRepositorio` → `OrdemRepositorio` [scoped] — Api/Program.cs:4
  - `ICustodiaService` → `CustodiaService` [scoped] — Api/Program.cs:5
- injetados sem registro explícito (2): `IPosicaoRepository`, `IProdutor` — provavelmente por varredura (acima)

## 4. Patterns presentes (com evidência)
- **CQRS (por separação Command/Query)** — presente. 1 handlers de comando, 1 de query — separação por NOME; leitura/escrita em bancos distintos não avaliada
- **Repository** — presente. 1 implementações, 1 registradas interface→impl (ex.: IOrdemRepositorio → OrdemRepositorio em Api/Program.cs:4)
- **Event-driven (mensageria)** — presente. 1 tópicos/filas literais, 1 consumers; ver `topologia-repos.md` para o outro lado
- **Jobs/Workers** — presente. 1 (ReconciliacaoJob); registro em Api/Program.cs:6
- **DDD / domínio rico × anêmico** — o grafo não decide isso (forma, não intenção). Pergunta aberta na seção 7.

## 5. Receitas por papel — "para criar um novo X aqui"

### endpoint (2 no repo) · tecnologias: MVC Controller
- exemplar: `Liquidar` · id `Laqus.Api.Controllers.CustodiaController.Liquidar__sig_6c277b2ca923` — Api/Controllers/CustodiaController.cs:14 · heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico
- pasta: `Api/Controllers/` (2) · sufixo: `(sem sufixo)` (2) · namespace: `Laqus.Api.Controllers.CustodiaController`
- esqueleto (assinaturas do exemplar):
  ```
  [HttpPost("liquidar")]
  public async Task<IActionResult> Liquidar([FromBody] LiquidacaoRequest req)
  ```
- para criar um novo: crie em `Api/Controllers/` → atributo de rota e verbo iguais aos vizinhos do mesmo controller; DTO de entrada/saída no mesmo padrão → nomes em **pt** conforme seção 1; depois `/topo` e anotação

### handler-comando (1 no repo)
- exemplar: `CriarOrdemHandler` · id `Laqus.Api.Handlers.CriarOrdemHandler` — Api/Handlers/CriarOrdemHandler.cs:4 · heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico
  faz: valida quantidade e insere a ordem [termos: dominio:ordem, acao:criar] (alta)
- pasta: `Api/Handlers/` (1) · sufixo: `Handler` (1) · namespace: `Laqus.Api.Handlers`
- implementa: `IRequestHandler`
- registro: por varredura (ver seção 3) — não precisa registrar à mão
- esqueleto (assinaturas do exemplar):
  ```
  public class CriarOrdemHandler : IRequestHandler<CriarOrdemCommand, Guid>
  private readonly IOrdemRepositorio _repositorio;
  private readonly ILogger<CriarOrdemHandler> _logger;
  public async Task<Guid> Handle(CriarOrdemCommand comando, CancellationToken ct)
  ```
- para criar um novo: crie em `Api/Handlers/` com sufixo `Handler` → implemente `IRequestHandler` (e crie a interface ao lado, se for contrato novo) → crie o request (Command/Query) no mesmo lugar dos existentes; o handler implementa `IRequestHandler<Request, Resposta>` → chame por `_mediator.Send(new SeuComando(...))` a partir do endpoint — o parser liga os dois pelo tipo → registro por varredura: nada a fazer, mas confirme rodando → nomes em **pt** conforme seção 1; depois `/topo` e anotação

### handler-query (1 no repo)
- exemplar: `ObterOrdemHandler` · id `Laqus.Api.Handlers.ObterOrdemHandler` — Api/Handlers/CriarOrdemHandler.cs:16 · heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico
- pasta: `Api/Handlers/` (1) · sufixo: `Handler` (1) · namespace: `Laqus.Api.Handlers`
- implementa: `IRequestHandler`
- registro: por varredura (ver seção 3) — não precisa registrar à mão
- esqueleto (assinaturas do exemplar):
  ```
  public class ObterOrdemHandler : IRequestHandler<ObterOrdemQuery, OrdemDto>
  private readonly IOrdemRepositorio _repositorio;
  public async Task<OrdemDto> Handle(ObterOrdemQuery consulta, CancellationToken ct) => await _repositorio.Buscar(consulta.Id);
  ```
- para criar um novo: crie em `Api/Handlers/` com sufixo `Handler` → implemente `IRequestHandler` (e crie a interface ao lado, se for contrato novo) → crie o request (Command/Query) no mesmo lugar dos existentes; o handler implementa `IRequestHandler<Request, Resposta>` → chame por `_mediator.Send(new SeuComando(...))` a partir do endpoint — o parser liga os dois pelo tipo → registro por varredura: nada a fazer, mas confirme rodando → nomes em **pt** conforme seção 1; depois `/topo` e anotação

### consumer (1 no repo) · tecnologias: MassTransit
- exemplar: `LiquidacaoConsumer` · id `Laqus.Api.Consumers.LiquidacaoConsumer` — Api/Consumers/LiquidacaoConsumer.cs:2 · heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico
- pasta: `Api/Consumers/` (1) · sufixo: `Consumer` (1) · namespace: `Laqus.Api.Consumers`
- implementa: `IConsumer`
- registro: **não achei** — confirme antes de criar um novo
- esqueleto (assinaturas do exemplar):
  ```
  public class LiquidacaoConsumer : IConsumer<LiquidacaoSolicitada>
  private readonly ICustodiaService _svc;
  public async Task Consume(ConsumeContext<LiquidacaoSolicitada> ctx)
  ```
- para criar um novo: crie em `Api/Consumers/` com sufixo `Consumer` → implemente `IConsumer` (e crie a interface ao lado, se for contrato novo) → tópico/fila como literal (o parser lê) — nunca só em config → nomes em **pt** conforme seção 1; depois `/topo` e anotação

### job (1 no repo) · tecnologias: HostedService
- exemplar: `ReconciliacaoJob` · id `Laqus.Api.Infra.ReconciliacaoJob` — Api/Infra/ReconciliacaoJob.cs:2 · heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico
- pasta: `Api/Infra/` (1) · sufixo: `Job` (1) · namespace: `Laqus.Api.Infra`
- registrado em: Api/Program.cs:6 (global)
- esqueleto (assinaturas do exemplar):
  ```
  public class ReconciliacaoJob : BackgroundService
  ```
- para criar um novo: crie em `Api/Infra/` com sufixo `Job` → registre com `AddHostedService<>` (ou o que o exemplar usa) senão fica NÃO REGISTRADO → nomes em **pt** conforme seção 1; depois `/topo` e anotação

### repositorio (1 no repo) · tecnologias: EF Core
- exemplar: `OrdemRepositorio` · id `Laqus.Api.Repositorios.OrdemRepositorio` — Api/Repositorios/OrdemRepositorio.cs:26 · heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico
- pasta: `Api/Repositorios/` (1) · sufixo: `Repositorio` (1) · namespace: `Laqus.Api.Repositorios`
- implementa: `IAuditoriaOrdem`, `IOrdemRepositorio`
- registrado em: Api/Program.cs:4 [scoped]
- esqueleto (assinaturas do exemplar):
  ```
  public partial class OrdemRepositorio : IOrdemRepositorio, IAuditoriaOrdem
  private readonly CustodiaDbContext _db;
  public async Task<Guid> Inserir(object o)
  public Task<(T Item, string? Codigo)[]> Projetar<T>(T item, int[,] indices, params string[] tags)
  ```
- para criar um novo: crie em `Api/Repositorios/` com sufixo `Repositorio` → implemente `IAuditoriaOrdem` (e crie a interface ao lado, se for contrato novo) → registre como o exemplar: Api/Program.cs:4 [scoped] → nomes em **pt** conforme seção 1; depois `/topo` e anotação

### servico (1 no repo)
- exemplar: `CustodiaService` · id `Laqus.Api.Services.CustodiaService` — Api/Services/CustodiaService.cs:3 · heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico
- pasta: `Api/Services/` (1) · sufixo: `Service` (1) · namespace: `Laqus.Api.Services`
- implementa: `ICustodiaService`
- registrado em: Api/Program.cs:5 [scoped]
- esqueleto (assinaturas do exemplar):
  ```
  public class CustodiaService : ICustodiaService
  private readonly IPosicaoRepository _repo;
  private readonly IProdutor _produtor;
  public async Task Liquidar(LiquidacaoRequest r)
  ```
- para criar um novo: crie em `Api/Services/` com sufixo `Service` → implemente `ICustodiaService` (e crie a interface ao lado, se for contrato novo) → registre como o exemplar: Api/Program.cs:5 [scoped] → nomes em **pt** conforme seção 1; depois `/topo` e anotação

### angular-service (1 no repo)
- exemplar: `CustodiaService` · id `ng.CustodiaService` — web/src/app/services/custodia.service.ts:5 · heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico
- pasta: `web/src/app/services/` (1) · sufixo: `Service` (1) · namespace: `ng`
- esqueleto (assinaturas do exemplar):
  ```
  export class CustodiaService
  ```
- para criar um novo: crie em `web/src/app/services/` com sufixo `Service` → nomes em **pt** conforme seção 1; depois `/topo` e anotação

### angular-component (1 no repo)
- exemplar: `PosicaoComponent` · id `ng.PosicaoComponent` — web/src/app/posicao.component.ts:4 · heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico
- pasta: `web/src/app/` (1) · sufixo: `(sem sufixo)` (1) · namespace: `ng`
- esqueleto (assinaturas do exemplar):
  ```
  export class PosicaoComponent
  private _embedded = false;
  ```
- para criar um novo: crie em `web/src/app/` → nomes em **pt** conforme seção 1; depois `/topo` e anotação

## 6. Quando não existe: intenção da task → receita
- criar / alterar / remover algo → receita **handler-comando**, receita **endpoint**
- consultar / listar / obter → receita **handler-query**, receita **endpoint**
- reagir a mensagem de fila/tópico → receita **consumer**
- rodar em background / agendado → receita **job**
- acessar/persistir dados → receita **repositorio**
- chamar sistema externo → não há exemplar de `cliente-http` neste repo — **pergunte antes de inventar o padrão**; olhe os outros repos (`--federar`)
- lógica de aplicação reutilizável → receita **servico**
- tela / chamada do front → receita **angular-service**, receita **angular-component**

## 7. Perguntas que só uma pessoa responde (3 em aberto de 3)

Responda no chat com `/arquitetura` ou grave direto: `python .harness/arquitetura.py --responder <chave> "<valor>"`.
Resposta gravada não é perguntada de novo — volta a aparecer se a evidência mudar, ou quando você rodar `/arquitetura` para revisar.

- ❓ `dominio-rico` — O domínio é **rico** (regra dentro da entidade) ou **anêmico** (entidade só com dados, regra no serviço/handler)?
  opções: rico | anemico | misto · evidência: 0 classes em namespace de domínio; serviços de aplicação: 1
- ❓ `regra-camadas` — Há projetos nomeados por camada. Existe **regra de dependência** obrigatória (ex.: Domínio não referencia Infra) que devo respeitar ao criar coisas novas?
  opções: sim, domínio não depende de infra | sim, outra regra | não há regra formal · evidência: Laqus.Api→Laqus.Dominio; Laqus.Dominio→∅
- ❓ `testes` — Coisa nova precisa vir com teste? De que tipo?
  opções: unitário obrigatório | integração obrigatório | só quando tocar regra | não é praxe · evidência: projetos de teste: nenhum encontrado

## Decisões humanas

- nenhuma. Fixe exemplares com `python .harness/arquitetura.py --canonico <papel> <símbolo>` ou via `/arquitetura`.

## 8. Plano de leitura semântica (consumo determinístico)

- plano: `mapeamento-semantico-v2` · gerado 2026-09-09T03:43:30Z
- validade contra o catálogo atual: **47/47 nós** · revisados 1 · overlay aplicado 1 · determinísticos resolvidos 20 · determinísticos pendentes 0

### Próximos lotes atuais
- **forte** · `claude-opus-5` · pendentes 3 · próximo lote 3/5
  - `Laqus.Api.Repositorios.OrdemRepositorio` — integracao · risco medio · impacto alto · Api/Repositorios/OrdemRepositorio.cs:26
  - `Laqus.Api.Services.CustodiaService.Liquidar__sig_6c277b2ca923` — regra · risco alto · impacto baixo · Api/Services/CustodiaService.cs:9
  - `Laqus.Api.Infra.ReconciliacaoJob` — orquestracao · risco medio · impacto alto · Api/Infra/ReconciliacaoJob.cs:2
- **medio** · `claude-sonnet-5` · pendentes 14 · próximo lote 10/10
  - `Laqus.Api.Services.CustodiaService` — desconhecido · risco medio · impacto medio · Api/Services/CustodiaService.cs:3
  - `Laqus.Api.Repositorios.IOrdemRepositorio` — integracao · risco medio · impacto medio · Api/Repositorios/OrdemRepositorio.cs:3
  - `Laqus.Api.Controllers.CustodiaController.Liquidar__sig_6c277b2ca923` — integracao · risco medio · impacto medio · Api/Controllers/CustodiaController.cs:14
  - `ts.web.src.app.services.custodia.service` — integracao · risco medio · impacto medio · web/src/app/services/custodia.service.ts:1
  - `Laqus.Api.Handlers.CriarOrdemHandler` — orquestracao · risco medio · impacto medio · Api/Handlers/CriarOrdemHandler.cs:4
  - `ng.CustodiaService` — integracao · risco medio · impacto medio · web/src/app/services/custodia.service.ts:5
  - `Laqus.Api.Consumers.LiquidacaoConsumer` — integracao · risco medio · impacto medio · Api/Consumers/LiquidacaoConsumer.cs:2
  - `Laqus.Api.Controllers.CustodiaController.Obter__sig_974cc5325873` — integracao · risco medio · impacto medio · Api/Controllers/CustodiaController.cs:11
  - `ng.CustodiaService.obter` — integracao · risco medio · impacto medio · web/src/app/services/custodia.service.ts:7
  - `Laqus.Api.Handlers.CriarOrdemHandler.Handle__sig_30167d170012` — desconhecido · risco medio · impacto baixo · Api/Handlers/CriarOrdemHandler.cs:9
- **economico** · `claude-haiku-4.5` · pendentes 9 · próximo lote 9/20
  - `ts.web.src.app.posicao.component` — desconhecido · risco baixo · impacto medio · web/src/app/posicao.component.ts:1
  - `ng.PosicaoComponent.carregar` — desconhecido · risco baixo · impacto medio · web/src/app/posicao.component.ts:19
  - `Laqus.Api.Repositorios.OrdemRepositorio.Inserir__sig_bd681490c259` — desconhecido · risco baixo · impacto baixo · Api/Repositorios/OrdemRepositorio.cs:32
  - `Laqus.Api.Consumers.LiquidacaoConsumer.Consume__sig_1ae3b510314e` — desconhecido · risco baixo · impacto baixo · Api/Consumers/LiquidacaoConsumer.cs:6
  - `Laqus.Api.Repositorios.OrdemRepositorio.Projetar__sig_e2baa2e3d76f` — desconhecido · risco baixo · impacto baixo · Api/Repositorios/OrdemRepositorio.cs:43
  - `Laqus.Api.Services.CustodiaService.BuscarPosicao__sig_f8c6951e3c14` — desconhecido · risco baixo · impacto baixo · Api/Services/CustodiaService.cs:8
  - `Laqus.Api.Repositorios.IOrdemRepositorio.Projetar__sig_e2baa2e3d76f` — desconhecido · risco baixo · impacto baixo · Api/Repositorios/OrdemRepositorio.cs:8
  - `Laqus.Api.Repositorios.OrdemRepositorio.IAuditoriaOrdem.Registrar__sig_a8b1c6150605` — desconhecido · risco baixo · impacto baixo · Api/Repositorios/OrdemRepositorio.cs:46
  - `Laqus.Api.Repositorios.IAuditoriaOrdem.Registrar__sig_9f5a2dabb997` — desconhecido · risco baixo · impacto baixo · Api/Repositorios/OrdemRepositorio.cs:13
- **deterministico** · resolvidos 20 por sinais técnicos · pendentes indiretos 0; nenhuma chamada de modelo

### Coberturas reportadas pelo plano
- inventario: 13/13 (100%)
- triagem: 47/47 (100%)
- revisao semantica: 1/47 (2%)
- regras: 0/1 (0%)
- contratos integracoes: 1/18 (6%)
- fluxos: 0/3 (0%)
- ruidos: 4/4 (100%)
