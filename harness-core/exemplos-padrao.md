# Exemplos por papel — o norte em código (few-shot)

Um exemplo curto e correto por papel, para copiar a FORMA. Ordem de autoridade:

1. o **exemplar canônico do repositório** (`harness_receita <papel>`) diz ONDE fica, COMO se registra e o idioma dos nomes;
2. os **contratos ratificados** (`harness_arquitetura`, seção 8) dizem o que é obrigatório;
3. este arquivo é o norte quando o repositório não tem o papel, ou quando o exemplar está fora do §12.

Consulte só o papel que vai criar: `harness_exemplo <papel>` devolve uma seção, e `harness_receita <papel> <Nome>` devolve o esqueleto já com o seu nome, a pasta e o contrato. Cada bloco de código é um arquivo: um tipo por arquivo, com o nome do tipo (§12). Nomes aqui em pt-BR; no repositório, siga o idioma dele (§11). Código sem comentário (§12): a intenção está no nome, a regra no teste. As bibliotecas citadas (MediatR, FluentValidation, MassTransit, Quartz) são as mais comuns no .NET; se o repositório usa outra, vale a do repositório. O MediatR e o AutoMapper passaram a ter licença comercial (e o MassTransit, a partir da v9): por isso os marcadores `ICommand`/`IQuery` ficam no seu código, a biblioteca de despacho e a de mensageria viram detalhe atrás de interface, e vale conferir a licença da versão que o repositório usa. Os exemplos foram compilados com .NET 10, EF Core 10, MassTransit 8 e xUnit v3.

Papéis: marcadores · command · query · handler-comando · handler-query · resultado · validator · behavior · entidade · objeto-de-valor · evento-de-dominio · handler-evento · servico-de-dominio · repositorio · unidade-de-trabalho · cancelamento · concorrencia-otimista · configuracao-ef · consultas · paginacao-por-chave · consulta-sql-bruta · escrita-atomica · evento-de-integracao · producer · consumer · outbox-e-inbox · worker · job · gerenciador-de-processo · controller · endpoint · requisicao-assincrona · middleware · filtro-endpoint · tratador-de-excecao · cliente-http · options · health-check · pipeline · limite-de-taxa · tempo-limite · cache-de-saida · cache-de-dados · observabilidade · api-aot · autorizacao · autorizacao-padrao · sessao-no-navegador · cabecalhos-de-seguranca · template-seguro · comando-seguro · arquivo-seguro · http-de-saida · webhook-assinado · caixa-de-avisos · webhook-pix · exportar-planilha · pacotes · segredos · criptografia · desserializacao-segura · hub · mapeamento · usuario-atual · relogio · registro-di · teste-unitario · teste-integracao · teste-contagem-consultas · angular-service · angular-component

## marcadores (ICommand, IQuery e os handlers)

Marcador próprio separa comando de consulta: o behavior de transação vale só para `ICommand`, o de cache só para `IQuery`, e a régua/contrato do harness reconhece o papel pelo tipo.

```csharp
namespace Loja.Application.Abstracoes;

public interface ICommand<out TResposta> : IRequest<TResposta>
{
}
```

```csharp
namespace Loja.Application.Abstracoes;

public interface IQuery<out TResposta> : IRequest<TResposta>
{
}
```

```csharp
namespace Loja.Application.Abstracoes;

public interface ICommandHandler<in TCommand, TResposta> : IRequestHandler<TCommand, TResposta>
    where TCommand : ICommand<TResposta>
{
}
```

```csharp
namespace Loja.Application.Abstracoes;

public interface IQueryHandler<in TQuery, TResposta> : IRequestHandler<TQuery, TResposta>
    where TQuery : IQuery<TResposta>
{
}
```

Não faça: handler que implementa `IRequestHandler` direto quando o repositório tem os marcadores; comando e consulta no mesmo tipo.

## command

Dado imutável, sem comportamento, um por intenção de mudança. Nome no imperativo + `Command`.

```csharp
namespace Loja.Application.Pedidos.AprovarPedido;

public sealed record AprovarPedidoCommand(Guid PedidoId) : ICommand<Resultado>;
```

Não faça: `set` público; método no command; command que carrega a entidade inteira em vez dos ids; o id de quem pede como campo (campo do corpo qualquer um preenche: vem do token, seção usuario-atual).

## query

Dado imutável que pede uma leitura; responde com DTO de leitura, nunca com a entidade.

```csharp
namespace Loja.Application.Pedidos.ListarPedidosDoCliente;

public sealed record ListarPedidosDoClienteQuery(Guid ClienteId, int Pagina = 1, int Tamanho = 20)
    : IQuery<IReadOnlyList<PedidoResumo>>;
```

Não faça: query que devolve a entidade ou `IQueryable`; query com efeito colateral (gravar, publicar); paginação sem tamanho máximo; `ClienteId` lido da rota ou da query string quando quem pede é o próprio cliente (vem do token, seção usuario-atual).

## handler-comando

Uma responsabilidade: carrega o agregado, chama o método de intenção dele, salva uma vez. Regra de negócio fica na entidade; o handler orquestra.

```csharp
namespace Loja.Application.Pedidos.AprovarPedido;

public sealed class AprovarPedidoCommandHandler(
    IPedidoRepository pedidos, IUnitOfWork unidadeDeTrabalho, IUsuarioAtual usuario, TimeProvider relogio)
    : ICommandHandler<AprovarPedidoCommand, Resultado>
{
    public async Task<Resultado> Handle(AprovarPedidoCommand comando, CancellationToken cancellationToken)
    {
        var pedido = await pedidos.ObterAsync(comando.PedidoId, cancellationToken);
        if (pedido is null || usuario.Id is not { } aprovadorId)
        {
            return Resultado.Falha("pedido.nao-encontrado", $"Pedido {comando.PedidoId} não encontrado.");
        }

        pedido.Aprovar(aprovadorId, relogio.GetUtcNow());
        await unidadeDeTrabalho.SalvarAsync(cancellationToken);
        return Resultado.Ok();
    }
}
```

Não faça: `if (pedido.Status == ...) pedido.Status = ...` no handler (regra fora da entidade); `SaveChanges` mais de uma vez; chamar outro handler pelo mediator de dentro de um handler.

## handler-query

Lê por uma abstração de consulta (ou projeção direta no banco), sem carregar agregado e sem rastreamento.

```csharp
namespace Loja.Application.Pedidos.ListarPedidosDoCliente;

public sealed class ListarPedidosDoClienteQueryHandler(IPedidoConsultas consultas)
    : IQueryHandler<ListarPedidosDoClienteQuery, IReadOnlyList<PedidoResumo>>
{
    public Task<IReadOnlyList<PedidoResumo>> Handle(ListarPedidosDoClienteQuery query, CancellationToken cancellationToken) =>
        consultas.ListarPorClienteAsync(query.ClienteId, query.Pagina, query.Tamanho, cancellationToken);
}
```

Não faça: carregar o agregado pelo repositório só para ler; `Include` e mapeamento em memória (projete com `Select`); `ToListAsync` antes do filtro; despachar outro handler pelo mediator de dentro do handler.

## resultado

Falha esperada de negócio volta como valor, não como exceção; exceção fica para o que é excepcional. O erro tem código estável (o front e o teste usam o código, nunca o texto) e, quando a falha é de um dado de entrada, o campo — é o contrato de erro do `/reuso`.

```csharp
namespace Loja.Application.Abstracoes;

public sealed record Erro(string Codigo, string Mensagem, string? Campo = null);
```

```csharp
namespace Loja.Application.Abstracoes;

public sealed record Resultado(bool Sucesso, Erro? Erro)
{
    public static Resultado Ok() => new(true, null);

    public static Resultado Falha(string codigo, string mensagem, string? campo = null) =>
        new(false, new Erro(codigo, mensagem, campo));
}
```

Na fronteira HTTP, um tradutor só, para controller e endpoint responderem o mesmo envelope:

```csharp
namespace Loja.Api.Erros;

public static class ErroHttp
{
    public static ProblemDetails ParaProblemDetails(this Erro erro, int status) => new()
    {
        Status = status,
        Detail = erro.Mensagem,
        Extensions = { ["codigo"] = erro.Codigo, ["campo"] = erro.Campo },
    };
}
```

Não faça: `throw` para falha de negócio esperada (não encontrado, estado inválido); `null` como sinal de falha; erro só em texto (o front não sabe qual campo falhou nem tem código para traduzir); `Resultado<object>` ou `dynamic`.

## validator

Um por command, só formato e obrigatoriedade; regra de negócio (estado do agregado) fica na entidade.

```csharp
namespace Loja.Application.Pedidos.AprovarPedido;

public sealed class AprovarPedidoCommandValidator : AbstractValidator<AprovarPedidoCommand>
{
    public AprovarPedidoCommandValidator()
    {
        RuleFor(c => c.PedidoId).NotEmpty();
    }
}
```

Todo número tem mínimo e máximo, todo texto e toda lista têm tamanho máximo (`GreaterThan(0)`, `LessThanOrEqualTo`, `MaximumLength`): quantidade negativa vira crédito, e lista sem teto derruba o serviço.

Não faça: consultar o banco no validator para regra de negócio (unicidade fica no índice único e no handler); validator que altera o command; a mesma validação repetida no controller.

## behavior

Transversal do pipeline: roda em todo despacho, antes do handler. Este interrompe com `ValidationException` (o tratador de exceções devolve 400) e o handler nem roda. Behavior de transação usa `where TRequest : ICommand<TResponse>` para envolver só comandos.

```csharp
namespace Loja.Application.Comportamentos;

public sealed class ValidacaoBehavior<TRequest, TResponse>(IEnumerable<IValidator<TRequest>> validadores)
    : IPipelineBehavior<TRequest, TResponse>
    where TRequest : notnull
{
    public async Task<TResponse> Handle(TRequest request, RequestHandlerDelegate<TResponse> next, CancellationToken cancellationToken)
    {
        var resultados = await Task.WhenAll(validadores.Select(v => v.ValidateAsync(request, cancellationToken)));
        var falhas = resultados.SelectMany(r => r.Errors).ToList();
        if (falhas.Count > 0)
        {
            throw new ValidationException(falhas);
        }

        return await next();
    }
}
```

Não faça: regra de negócio no behavior; `catch` que engole a exceção; transação aberta para query; ordem de registro ao acaso (a ordem do `AddOpenBehavior` é a ordem de execução).

## entidade

Raiz de agregado: identidade, comportamento e invariantes protegidas. Sem `set` público; mudança por método de intenção; criação por fábrica que entrega objeto válido; evento de domínio levantado aqui.

```csharp
namespace Loja.Domain.Pedidos;

public sealed class Pedido : Entidade, IRaizDeAgregado
{
    private readonly List<ItemPedido> _itens = [];

    private Pedido()
    {
    }

    public Guid ClienteId { get; private set; }

    public StatusPedido Status { get; private set; }

    public DateTimeOffset CriadoEm { get; private set; }

    public IReadOnlyList<ItemPedido> Itens => _itens;

    public static Pedido Abrir(Guid clienteId, DateTimeOffset agora)
    {
        var pedido = new Pedido { Id = Guid.NewGuid(), ClienteId = clienteId, Status = StatusPedido.Aberto, CriadoEm = agora };
        pedido.AdicionarEvento(new PedidoAberto(pedido.Id));
        return pedido;
    }

    public void Aprovar(Guid aprovadorId, DateTimeOffset agora)
    {
        if (Status != StatusPedido.Aberto)
        {
            throw new RegraDeNegocioException($"Só pedido aberto pode ser aprovado; este está {Status}.");
        }

        Status = StatusPedido.Aprovado;
        AdicionarEvento(new PedidoAprovado(Id, aprovadorId, agora));
    }
}
```

Base comum das entidades (no Domain):

```csharp
namespace Loja.Domain.Abstracoes;

public abstract class Entidade
{
    private readonly List<IEventoDeDominio> _eventos = [];

    public Guid Id { get; protected set; }

    public IReadOnlyList<IEventoDeDominio> Eventos => _eventos;

    public void LimparEventos() => _eventos.Clear();

    protected void AdicionarEvento(IEventoDeDominio evento) => _eventos.Add(evento);
}
```

```csharp
namespace Loja.Domain.Abstracoes;

public interface IRaizDeAgregado
{
}
```

Não faça: `pedido.Status = StatusPedido.Aprovado` fora da entidade; coleção exposta como `List<T>` mutável; referência de objeto para outro agregado (use o Id); entidade que conhece DbContext, HTTP ou configuração.

## objeto-de-valor

Imutável, igualdade por valor, válido desde a criação. Substitui primitivo solto para conceito de negócio.

```csharp
namespace Loja.Domain.Clientes;

public sealed record Cpf
{
    private Cpf(string numero) => Numero = numero;

    public string Numero { get; }

    public static Cpf Criar(string valor)
    {
        var numero = new string(valor.Where(char.IsDigit).ToArray());
        if (numero.Length != 11)
        {
            throw new ArgumentException("CPF deve ter 11 dígitos.", nameof(valor));
        }

        return new Cpf(numero);
    }

    public override string ToString() => Numero;
}
```

Não faça: `set` público ou construtor público sem validação; igualdade por referência (`class` sem `record`); objeto de valor com Id; `string`/`decimal` solto onde o conceito tem regra (CPF, dinheiro, e-mail).

## evento-de-dominio

Fato no passado, levantado pelo agregado, publicado pela unidade de trabalho no commit. Nome no particípio, sem sufixo técnico.

```csharp
namespace Loja.Domain.Pedidos;

public sealed record PedidoAprovado(Guid PedidoId, Guid AprovadorId, DateTimeOffset AprovadoEm) : IEventoDeDominio;
```

```csharp
namespace Loja.Domain.Abstracoes;

public interface IEventoDeDominio : INotification
{
}
```

O despacho: a unidade de trabalho lê `Eventos` das entidades rastreadas, limpa a lista, salva e publica cada evento pelo mediator. Decida (e registre como decisão de arquitetura) se publica antes do commit, na mesma transação — o eShop faz assim —, ou depois dele com outbox.

Não faça: evento no imperativo (`AprovarPedido`) — isso é command; evento que carrega a entidade inteira (leve os ids e os valores do fato); publicar direto do handler em vez de levantar no agregado.

## handler-evento

Reage a um evento de domínio; um efeito por handler; nome diz a reação.

```csharp
namespace Loja.Application.Pedidos.Eventos;

public sealed class AoAprovarPedidoNotificarCliente(INotificador notificador) : INotificationHandler<PedidoAprovado>
{
    public Task Handle(PedidoAprovado evento, CancellationToken cancellationToken) =>
        notificador.PedidoAprovadoAsync(evento.PedidoId, cancellationToken);
}
```

Não faça: um handler com vários efeitos; depender da ordem entre handlers do mesmo evento; alterar outro agregado na mesma transação sem decisão de arquitetura registrada.

## servico-de-dominio

Só quando a regra envolve mais de um agregado e não pertence a nenhum; sem estado, sem I/O.

```csharp
namespace Loja.Domain.Precos;

public sealed class CalculadoraDeFrete
{
    public decimal Calcular(Endereco destino, decimal pesoKg) =>
        destino.Estado == "SP" ? 10m + pesoKg * 0.5m : 20m + pesoKg * 0.8m;
}
```

Não faça: repositório, `HttpClient` ou `DbContext` no serviço de domínio; mover para serviço regra que cabe numa entidade (domínio anêmico); sufixo `Manager`/`Helper`/`Util`.

## repositorio

Um por raiz de agregado; interface no Domain, implementação na Infrastructure; devolve o agregado, nunca `IQueryable`.

```csharp
namespace Loja.Domain.Pedidos;

public interface IPedidoRepository
{
    Task<Pedido?> ObterAsync(Guid id, CancellationToken cancellationToken);

    void Adicionar(Pedido pedido);
}
```

```csharp
namespace Loja.Infrastructure.Pedidos;

public sealed class PedidoRepository(LojaDbContext contexto) : IPedidoRepository
{
    public Task<Pedido?> ObterAsync(Guid id, CancellationToken cancellationToken) =>
        contexto.Pedidos.Include(p => p.Itens).FirstOrDefaultAsync(p => p.Id == id, cancellationToken);

    public void Adicionar(Pedido pedido) => contexto.Pedidos.Add(pedido);
}
```

Não faça: repositório genérico exposto à aplicação; método `Salvar` no repositório (é da unidade de trabalho); repositório para entidade que não é raiz.

## unidade-de-trabalho

Um commit por comando. O próprio DbContext implementa.

```csharp
namespace Loja.Application.Abstracoes;

public interface IUnitOfWork
{
    Task SalvarAsync(CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Infrastructure;

public sealed class LojaDbContext(DbContextOptions<LojaDbContext> options) : DbContext(options), IUnitOfWork
{
    public DbSet<Pedido> Pedidos => Set<Pedido>();

    public async Task SalvarAsync(CancellationToken cancellationToken) => await SaveChangesAsync(cancellationToken);

    protected override void OnModelCreating(ModelBuilder modelBuilder) =>
        modelBuilder.ApplyConfigurationsFromAssembly(typeof(LojaDbContext).Assembly);
}
```

Não faça: `SaveChanges` dentro do repositório ou em laço; dois commits no mesmo comando; transação manual quando um `SaveChanges` basta.

## cancelamento

O token nasce na porta (parâmetro `CancellationToken` da action ou do endpoint, `context.CancellationToken` no consumer e no job, `stoppingToken` no worker) e desce até o I/O em todo método assíncrono. Ele vale **até o commit**: antes dele, cancelar desfaz tudo; o commit leva junto a mensagem (outbox) e os eventos de domínio, para que o cancelamento não corte entre os dois; depois dele, nada obrigatório roda no token da requisição.

Variante da unidade de trabalho quando há eventos de domínio: os handlers deles rodam dentro da transação, e o que publicam vai para a outbox do mesmo commit.

```csharp
namespace Loja.Infrastructure;

public sealed class UnidadeDeTrabalhoComEventos(LojaDbContext contexto, IPublisher publicador) : IUnitOfWork
{
    public async Task SalvarAsync(CancellationToken cancellationToken)
    {
        var entidades = contexto.ChangeTracker.Entries<Entidade>().Select(e => e.Entity).ToList();
        var eventos = entidades.SelectMany(e => e.Eventos).ToList();
        entidades.ForEach(e => e.LimparEventos());

        await using var transacao = await contexto.Database.BeginTransactionAsync(cancellationToken);
        foreach (var evento in eventos)
        {
            await publicador.Publish(evento, cancellationToken);
        }

        await contexto.SaveChangesAsync(cancellationToken);
        await transacao.CommitAsync(cancellationToken);
    }
}
```

Com `EnableRetryOnFailure` no `UseSqlServer`, a transação manual vai dentro de `contexto.Database.CreateExecutionStrategy().ExecuteAsync(...)` — fora dela o EF lança `InvalidOperationException`.

Não faça: `CancellationToken.None` ou `default` no meio do caminho (corta o cancelamento de quem chamou); método assíncrono com I/O sem token; token guardado em campo; publicar no broker depois do `SaveChanges` sem outbox (escrita dupla: cai entre os dois e banco e mensagem divergem); usar o token da requisição em trabalho que sobrevive a ela (fire-and-forget, fila em memória); confundir cancelamento de negócio ("cancelar pedido" é comando e evento) com `CancellationToken`.

## concorrencia-otimista

Duas requisições alteram o mesmo agregado ao mesmo tempo: sem token de concorrência, o segundo `SaveChanges` grava por cima do primeiro e a mudança some sem erro nenhum (atualização perdida). Com o token, o EF põe `WHERE Versao = @lida` no `UPDATE` e, se nenhuma linha mudou, lança `DbUpdateConcurrencyException`. O token fica na configuração (`builder.Property<byte[]>("Versao").IsRowVersion()`, seção configuracao-ef): no SQL Server vira `rowversion`, que o banco muda a cada `UPDATE`; no PostgreSQL (Npgsql 7+), `builder.Property<uint>("Versao").IsRowVersion()` usa a coluna de sistema `xmin` (sem coluna nova). A unidade de trabalho traduz a exceção do EF para uma da aplicação (que não conhece EF), e o tratador de exceções responde 409.

```csharp
namespace Loja.Application.Abstracoes;

public sealed class ConflitoDeConcorrenciaException(string mensagem, Exception causa) : Exception(mensagem, causa);
```

```csharp
namespace Loja.Infrastructure;

public sealed class UnidadeDeTrabalhoComConcorrencia(LojaDbContext contexto) : IUnitOfWork
{
    public async Task SalvarAsync(CancellationToken cancellationToken)
    {
        try
        {
            await contexto.SaveChangesAsync(cancellationToken);
        }
        catch (DbUpdateConcurrencyException ex)
        {
            throw new ConflitoDeConcorrenciaException("O registro mudou desde a leitura; recarregue e tente de novo.", ex);
        }
    }
}
```

Quando a unidade de trabalho é o próprio `LojaDbContext`, o mesmo `try/catch` vai no `SalvarAsync` dele; o `TratadorDeExcecoes` (seção tratador-de-excecao) mapeia `ConflitoDeConcorrenciaException` para 409, e o handler fica sem `try/catch`.

Edição longa (formulário aberto por minutos): a consulta devolve a versão (`EF.Property<byte[]>(p, "Versao")` na projeção, `ETag` na resposta), o cliente a manda de volta (`If-Match`) e o repositório a põe como valor original antes do commit: `contexto.Entry(pedido).Property("Versao").OriginalValue = versaoLida;`. Repetir sozinho só quando refazer é seguro: recarregue o agregado e reaplique o comando inteiro; senão o 409 volta ao cliente, que decide.

Não faça: `catch (DbUpdateConcurrencyException)` que ignora, ou que recarrega e salva por cima ("o último vence" é decisão humana, não padrão); versão como propriedade pública com `set` na entidade; trava pessimista (`UPDLOCK`, `SELECT ... FOR UPDATE`) como primeira opção para editar agregado (fila em tabela e ponto quente são outra coisa: seção escrita-atomica); conflito respondido como 500.

## configuracao-ef

Uma por entidade, fora da entidade (o domínio não conhece EF).

```csharp
namespace Loja.Infrastructure.Pedidos;

public sealed class PedidoConfiguration : IEntityTypeConfiguration<Pedido>
{
    public void Configure(EntityTypeBuilder<Pedido> builder)
    {
        builder.ToTable("Pedidos");
        builder.HasKey(p => p.Id);
        builder.Property(p => p.Id).ValueGeneratedNever();
        builder.Property(p => p.Status).HasConversion<string>().HasMaxLength(20);
        builder.HasMany(p => p.Itens).WithOne().HasForeignKey("PedidoId");
        builder.Navigation(p => p.Itens).UsePropertyAccessMode(PropertyAccessMode.Field);
        builder.Property<byte[]>("Versao").IsRowVersion();
        builder.HasIndex(p => new { p.ClienteId, p.CriadoEm, p.Id });
    }
}
```

O Id nasce no domínio (`Pedido.Abrir`), por isso `ValueGeneratedNever()`, e o mesmo vale para cada entidade do agregado com Id do domínio: sem ele, o filho novo adicionado a um pedido já carregado vira `UPDATE` de 0 linhas e `DbUpdateConcurrencyException`. Entidade cujo Id o EF gera (seção gerenciador-de-processo) não leva a linha. `Versao` é o token de concorrência (seção concorrencia-otimista), em propriedade de sombra: a entidade não sabe dele. O índice nasce da consulta que ele serve (filtro de igualdade primeiro, depois a ordenação; seção paginacao-por-chave), nunca "por via das dúvidas": cada índice custa em toda escrita.

`HasQueryFilter` aqui filtra TODA consulta da entidade (soft delete, tenant): é armadilha — o harness a lista em `transversais.md`.

Não faça: atributo de EF (`[Table]`, `[Column]`) na entidade de domínio; chave atribuída pelo domínio sem `ValueGeneratedNever()`; `HasQueryFilter` sem a decisão registrada; `HasConversion` em coluna usada em filtro sem conferir o SQL gerado.

## consultas

Lado de leitura do CQRS: interface na Application, implementação na Infrastructure com `AsNoTracking`, projeção para DTO, filtro e paginação no banco.

```csharp
namespace Loja.Application.Pedidos;

public interface IPedidoConsultas
{
    Task<IReadOnlyList<PedidoResumo>> ListarPorClienteAsync(Guid clienteId, int pagina, int tamanho, CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Application.Pedidos;

public sealed record PedidoResumo(Guid Id, decimal Total, StatusPedido Status);
```

```csharp
namespace Loja.Infrastructure.Pedidos;

public sealed class PedidoConsultas(LojaDbContext contexto) : IPedidoConsultas
{
    public async Task<IReadOnlyList<PedidoResumo>> ListarPorClienteAsync(
        Guid clienteId, int pagina, int tamanho, CancellationToken cancellationToken) =>
        await contexto.Pedidos
            .AsNoTracking()
            .Where(p => p.ClienteId == clienteId)
            .OrderByDescending(p => p.CriadoEm)
            .Skip((pagina - 1) * tamanho)
            .Take(tamanho)
            .Select(p => new PedidoResumo(p.Id, p.Itens.Sum(i => i.Preco * i.Quantidade), p.Status))
            .ToListAsync(cancellationToken);
}
```

Não faça: `ToListAsync()` antes do `Where`; `Include` em leitura (projete); consulta dentro de laço (N+1); método C# próprio dentro do `Where` (não traduz para SQL); `Count() > 0` (use `AnyAsync`). Tabela grande: pagine por chave (seção paginacao-por-chave), não por `Skip` profundo. Otimize só com o SQL gerado (`ToQueryString()`) e o plano medidos.

## paginacao-por-chave

Tabela que cresce sem limite (pedidos, movimentos, logs) ou rolagem infinita: `Skip(n)` faz o banco ler e descartar as `n` linhas anteriores (a última página é a mais cara), e uma linha inserida entre duas chamadas desloca a página (item repetido ou pulado). Por chave, o cliente devolve a última chave que viu e o banco continua dali pelo índice, com o mesmo custo em qualquer página. A ordem é total: a coluna de ordenação mais o `Id` para desempatar, as duas no índice (`HasIndex(p => new { p.ClienteId, p.CriadoEm, p.Id })`, seção configuracao-ef). Tela pequena que precisa pular para a página N: `Skip`/`Take` (seção consultas) basta.

```csharp
namespace Loja.Application.Pedidos;

public sealed record CursorDePedido(DateTimeOffset CriadoEm, Guid Id);
```

```csharp
namespace Loja.Application.Pedidos;

public sealed record PedidoNoHistorico(Guid Id, DateTimeOffset CriadoEm, StatusPedido Status);
```

```csharp
namespace Loja.Application.Pedidos;

public sealed record PaginaDePedidos(IReadOnlyList<PedidoNoHistorico> Itens, CursorDePedido? Proximo);
```

```csharp
namespace Loja.Application.Pedidos;

public interface IHistoricoDePedidosConsultas
{
    Task<PaginaDePedidos> ListarAsync(Guid clienteId, CursorDePedido? depoisDe, int tamanho, CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Infrastructure.Pedidos;

public sealed class HistoricoDePedidosConsultas(LojaDbContext contexto) : IHistoricoDePedidosConsultas
{
    public async Task<PaginaDePedidos> ListarAsync(
        Guid clienteId, CursorDePedido? depoisDe, int tamanho, CancellationToken cancellationToken)
    {
        var consulta = contexto.Pedidos.AsNoTracking().Where(p => p.ClienteId == clienteId);
        if (depoisDe is not null)
        {
            consulta = consulta.Where(p => p.CriadoEm < depoisDe.CriadoEm
                || (p.CriadoEm == depoisDe.CriadoEm && p.Id < depoisDe.Id));
        }

        var itens = await consulta
            .OrderByDescending(p => p.CriadoEm)
            .ThenByDescending(p => p.Id)
            .Take(tamanho + 1)
            .Select(p => new PedidoNoHistorico(p.Id, p.CriadoEm, p.Status))
            .ToListAsync(cancellationToken);
        if (itens.Count <= tamanho)
        {
            return new PaginaDePedidos(itens, null);
        }

        var pagina = itens.GetRange(0, tamanho);
        return new PaginaDePedidos(pagina, new CursorDePedido(pagina[^1].CriadoEm, pagina[^1].Id));
    }
}
```

Pedir `tamanho + 1` diz se há próxima página sem `COUNT`. Na API, o cursor vai e volta opaco (Base64 do par, por exemplo) e o `tamanho` tem teto no validator.

Não faça: `Skip` profundo em tabela grande; ordenar só por coluna que repete (data sem o `Id`: itens empatados pulam ou repetem entre páginas); `CountAsync` do total a cada página (varre tudo de novo); índice com as colunas em outra ordem que a do filtro e da ordenação; cursor que o cliente monta à mão.

## consulta-sql-bruta

Leitura: só quando a medição mostra que supera o LINQ (para escrita que depende de leitura, o motivo é correção, não tempo — seção escrita-atomica): os dois com os mesmos dados, comparando plano de execução, leituras lógicas e tempo — e o ganho paga a manutenção (SQL bruto não acompanha renomeação nem é checado pelo compilador). A decisão é humana e vai para `## Consultas` do trabalho. Interpolação vira parâmetro; concatenação é injeção.

```csharp
namespace Loja.Application.Relatorios;

public interface IRelatorioDeVendasConsultas
{
    Task<IReadOnlyList<VendaPorDia>> PorDiaAsync(DateTime inicio, DateTime fim, CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Application.Relatorios;

public sealed record VendaPorDia(DateTime Dia, decimal Total);
```

```csharp
namespace Loja.Infrastructure.Relatorios;

public sealed class RelatorioDeVendasConsultas(LojaDbContext contexto) : IRelatorioDeVendasConsultas
{
    public async Task<IReadOnlyList<VendaPorDia>> PorDiaAsync(DateTime inicio, DateTime fim, CancellationToken cancellationToken) =>
        await contexto.Database
            .SqlQuery<VendaPorDia>($"""
                SELECT CAST(p.CriadoEm AS date) AS Dia, SUM(i.Preco * i.Quantidade) AS Total
                FROM Pedidos p JOIN ItensPedido i ON i.PedidoId = p.Id
                WHERE p.CriadoEm >= {inicio} AND p.CriadoEm < {fim}
                GROUP BY CAST(p.CriadoEm AS date)
                """)
            .ToListAsync(cancellationToken);
}
```

Antes de trocar: o SQL que o LINQ gera sai de `consulta.ToQueryString()`; muitas vezes o ganho vem de índice ou de projeção, não de SQL à mão, e consulta quente ganha primeiro com consulta compilada (`EF.CompileAsyncQuery`). O `SqlQuery<T>` não aplica o `HasQueryFilter` (o `FromSql` na `DbSet` aplica: o EF envolve o SQL numa subconsulta) — se `Pedidos` tiver filtro de inquilino ou de exclusão lógica, ele vai escrito no SQL deste relatório. Onde o SQL à mão vence com folga, medido no PostgreSQL 16 com EF Core 10: carga em massa — 10.000 linhas em 661 ms com `AddRange` + `SaveChanges` e em 15 ms com `COPY` binário (`BeginBinaryImportAsync` do Npgsql; no SQL Server, `SqlBulkCopy`). Atualização em conjunto não precisa dele: 10.000 linhas rastreadas em 413 ms e com `ExecuteUpdate` (LINQ) em 26 ms. Não faça: `FromSqlRaw`/`SqlQueryRaw` com texto concatenado; SQL bruto sem medir os dois lados; SQL bruto para escrever o que o agregado deveria fazer (escrita passa pela entidade; a exceção é a escrita atômica da seção escrita-atomica).

## escrita-atomica

Escrita que depende de uma leitura — inserir se não existe, somar se já existe, baixar saldo ou estoque com condição, processar uma mensagem uma vez só, pegar trabalho de uma tabela com várias instâncias — não pode ler, decidir na memória e gravar: duas requisições ao mesmo tempo leem o mesmo estado e as duas gravam. O conserto é um comando só, que o banco executa de forma atômica, apoiado em índice único na chave. Medido no PostgreSQL 16 com EF Core 10, 50 requisições ao mesmo tempo na mesma chave: verificar e gravar em LINQ deixou 9 linhas para o mesmo cliente e somou 20 de 50, sem erro nenhum; com índice único, 1 linha, 9 de 50 e 10 violações de unicidade; o upsert desta seção, 1 linha e 50 de 50.

Condição atômica, sem SQL bruto — o LINQ basta (`ExecuteUpdate`, EF Core 7+):

```csharp
namespace Loja.Application.Estoques;

public interface IReservaDeEstoque
{
    Task<bool> ReservarAsync(Guid produtoId, int quantidade, CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Infrastructure.Estoques;

public sealed class ReservaDeEstoque(LojaDbContext contexto) : IReservaDeEstoque
{
    public async Task<bool> ReservarAsync(Guid produtoId, int quantidade, CancellationToken cancellationToken) =>
        await contexto.Set<Estoque>()
            .Where(e => e.ProdutoId == produtoId && e.Disponivel >= quantidade)
            .ExecuteUpdateAsync(s => s.SetProperty(e => e.Disponivel, e => e.Disponivel - quantidade), cancellationToken) == 1;
}
```

A condição do `Where` é a invariante (nunca negativo) e as linhas afetadas são a resposta: 0 é estoque insuficiente. Quantidade negativa passaria na condição e aumentaria o estoque: o validator exige `GreaterThan(0)`. Medido: 50 reservas ao mesmo tempo para 30 unidades → 30 confirmadas e estoque 0; lendo a entidade, conferindo e gravando → 50 confirmadas e estoque 23. O `ExecuteUpdate` roda na hora, fora do rastreador e do agregado: entidade já carregada no mesmo contexto fica velha, o evento de domínio sai do handler, e dois `Execute*` (ou um `Execute*` e um `SaveChanges`) só ficam juntos dentro de `BeginTransaction`. O filtro global (`HasQueryFilter`) vale nele. Quando a regra é do agregado (várias invariantes), a resposta é a entidade com token de concorrência (seção concorrencia-otimista) e nova tentativa.

Inserir ou somar (upsert): o EF Core não tem até a versão 11 (o `ExecuteUpsert` está previsto para o EF Core 12), e aqui o SQL bruto é o caminho:

```csharp
namespace Loja.Application.Fidelidade;

public interface IPontosDeFidelidade
{
    Task SomarAsync(Guid clienteId, int pontos, CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Infrastructure.Fidelidade;

public sealed class PontosDeFidelidade(LojaDbContext contexto, TimeProvider relogio) : IPontosDeFidelidade
{
    public async Task SomarAsync(Guid clienteId, int pontos, CancellationToken cancellationToken) =>
        await contexto.Database.ExecuteSqlAsync($"""
            INSERT INTO "SaldosDePontos" ("ClienteId", "Pontos", "AtualizadoEm")
            VALUES ({clienteId}, {pontos}, {relogio.GetUtcNow()})
            ON CONFLICT ("ClienteId") DO UPDATE
            SET "Pontos" = "SaldosDePontos"."Pontos" + EXCLUDED."Pontos", "AtualizadoEm" = EXCLUDED."AtualizadoEm"
            """, cancellationToken);
}
```

O `ON CONFLICT` usa o índice único (ou a chave primária) de `ClienteId` como árbitro: sem ele, o comando falha. No SQL Server, o mesmo comando é `MERGE` com `HOLDLOCK` — sem a dica, dois `MERGE` ao mesmo tempo ainda violam a chave única (documentação do `MERGE`); a forma abaixo segue a documentação e não foi executada aqui:

```sql
MERGE [SaldosDePontos] WITH (HOLDLOCK) AS alvo
USING (SELECT @clienteId AS [ClienteId], @pontos AS [Pontos], @agora AS [AtualizadoEm]) AS origem
ON alvo.[ClienteId] = origem.[ClienteId]
WHEN MATCHED THEN UPDATE SET [Pontos] = alvo.[Pontos] + origem.[Pontos], [AtualizadoEm] = origem.[AtualizadoEm]
WHEN NOT MATCHED THEN INSERT ([ClienteId], [Pontos], [AtualizadoEm]) VALUES (origem.[ClienteId], origem.[Pontos], origem.[AtualizadoEm]);
```

Processar uma vez só (consumidor sem o inbox do MassTransit, chave de idempotência de requisição HTTP):

```csharp
namespace Loja.Application.Abstracoes;

public interface IMensagensProcessadas
{
    Task<bool> RegistrarSeNovaAsync(Guid mensagemId, CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Infrastructure;

public sealed class MensagensProcessadas(LojaDbContext contexto, TimeProvider relogio) : IMensagensProcessadas
{
    public async Task<bool> RegistrarSeNovaAsync(Guid mensagemId, CancellationToken cancellationToken) =>
        await contexto.Database.ExecuteSqlAsync($"""
            INSERT INTO "MensagensProcessadas" ("Id", "RecebidaEm") VALUES ({mensagemId}, {relogio.GetUtcNow()})
            ON CONFLICT ("Id") DO NOTHING
            """, cancellationToken) == 1;
}
```

O registro vai na mesma transação do efeito: o handler abre a transação, registra, aplica o efeito e confirma; `false` é repetida e sai sem efeito. Medido: a mesma mensagem 50 vezes ao mesmo tempo → 1 processamento; verificando antes com `AnyAsync`, 16 processamentos (e 15 violações de chave). Com o outbox do MassTransit (seção outbox-e-inbox), o inbox dele já faz isso. No SQL Server, o `MERGE ... WITH (HOLDLOCK)` só com o `WHEN NOT MATCHED`.

Pegar trabalho com várias instâncias (fila em tabela): cada instância reivindica o lote e empurra o prazo no mesmo comando, pulando o que outra já travou:

```sql
UPDATE "ProcessosDeFaturamento" SET "ProximaExecucaoEm" = @prazo
WHERE "Id" IN (
    SELECT "Id" FROM "ProcessosDeFaturamento"
    WHERE "Estado" IN ('Pendente', 'EmAndamento') AND "ProximaExecucaoEm" <= @agora
    ORDER BY "ProximaExecucaoEm"
    LIMIT @lote
    FOR UPDATE SKIP LOCKED)
RETURNING "Id" AS "Value"
```

Em C#, `contexto.Database.SqlQuery<Guid>($"""...""").ToListAsync(cancellationToken)`, sem compor LINQ por cima. No SQL Server, `WITH (UPDLOCK, READPAST, ROWLOCK)` na subconsulta e `OUTPUT inserted.[Id]` (a documentação das dicas de tabela cita o `READPAST` para fila em tabela). Medido, 10 instâncias e 200 tarefas: ler e marcar em LINQ processou 760 tarefas em dobro; com token de concorrência (`xmin`), nenhuma em dobro, mas 184 lotes perdidos em conflito (290 ms); com `SKIP LOCKED`, nenhuma em dobro e nenhum lote perdido (49 ms). O gerenciador-de-processo usa o token porque é portável e deixa a regra de reivindicar no agregado; trocar pelo `SKIP LOCKED` tira essa regra do agregado — decisão humana, com medição.

Alternativa portável ao upsert: índice único e tratar a violação (`23505` no PostgreSQL, `2627`/`2601` no SQL Server) como "já existe". Custa uma ida a mais ao banco e uma exceção; no PostgreSQL, erro dentro de transação invalida a transação inteira — o `SaveChanges` numa transação já aberta cria um savepoint e volta a ele sozinho (no SQL Server, não com MARS ligado), mas o `ExecuteSql` não.

SQL bruto, sempre: interpolado (`ExecuteSql`, `SqlQuery` e `FromSql` com `$"..."` viram parâmetros; nunca `*Raw` com concatenação — o detector `sql-concatenado` acusa e o EF Core 10 avisa); tabela e coluna com os nomes que o mapeamento do EF criou (aspas no PostgreSQL), conferidos por teste em banco real — mock não executa SQL, e renomear a propriedade só quebra em execução; mora na Infrastructure, atrás da interface; e o `HasQueryFilter` não vale em `ExecuteSql` nem em `SqlQuery<T>` (verificado: viu 2 de 2 linhas, inclusive a excluída), então inquilino e exclusão lógica vão escritos no SQL.

Não faça: ler, decidir e gravar (`AnyAsync`/`FirstOrDefaultAsync` seguido de `Add` ou de alteração) onde duas requisições podem chegar juntas; unicidade conferida só no validator (`MustAsync` com `AnyAsync`) — ajuda a mensagem de erro, não garante nada: a garantia é o índice único, e a violação dele (23505/2627/2601) vira o mesmo erro de negócio; upsert sem índice único na chave; `MERGE` sem `HOLDLOCK`; violação de unicidade num `catch` que engole; trava em memória (`lock`, `SemaphoreSlim`) para serializar escrita no banco — não vale com duas instâncias (sem linha para travar, `pg_advisory_xact_lock` ou `sp_getapplock`); comando atômico para regra do agregado com várias invariantes (aí é a entidade com token de concorrência).

## evento-de-integracao

Contrato público entre serviços: `record` imutável, só dados primitivos/serializáveis, versionado por nome (`PedidoAprovadoV2`), publicado por outbox para não perder mensagem quando o commit passa e o broker falha.

```csharp
namespace Loja.Contratos.Pedidos;

public sealed record PedidoAprovadoIntegrationEvent(Guid PedidoId, Guid ClienteId, DateTimeOffset AprovadoEm);
```

Não faça: reaproveitar o evento de domínio como evento de integração; entidade ou objeto de valor dentro do contrato; alterar campo existente (crie a versão nova); publicar depois do commit sem outbox.

## producer

Publicação atrás de uma interface da Application; a tecnologia do broker fica na Infrastructure.

```csharp
namespace Loja.Application.Abstracoes;

public interface IPublicadorDeEventos
{
    Task PublicarAsync<TEvento>(TEvento evento, CancellationToken cancellationToken)
        where TEvento : class;
}
```

```csharp
namespace Loja.Infrastructure.Mensageria;

public sealed class PublicadorMassTransit(IPublishEndpoint publicador) : IPublicadorDeEventos
{
    public Task PublicarAsync<TEvento>(TEvento evento, CancellationToken cancellationToken)
        where TEvento : class =>
        publicador.Publish(evento, cancellationToken);
}
```

Uso no handler de evento de domínio: `await publicador.PublicarAsync(new PedidoAprovadoIntegrationEvent(...), cancellationToken);`. Não faça: SDK do broker (RabbitMQ.Client, Confluent.Kafka) fora do pacote de mensageria.

## consumer

Fino e idempotente: traduz a mensagem num command e despacha. A regra fica no handler.

```csharp
namespace Loja.Infrastructure.Mensageria;

public sealed class PagamentoConfirmadoConsumer(ISender sender) : IConsumer<PagamentoConfirmadoIntegrationEvent>
{
    public Task Consume(ConsumeContext<PagamentoConfirmadoIntegrationEvent> context) =>
        sender.Send(new ConfirmarPagamentoCommand(context.Message.PedidoId, context.Message.PagamentoId), context.CancellationToken);
}
```

Idempotência: o handler ignora mensagem já processada (id da mensagem guardado, ou estado do agregado que já reflete o efeito). Não faça: lógica de negócio no consumer; `catch` que engole e confirma a mensagem.

## outbox-e-inbox

Commit e mensagem são uma coisa só: a publicação grava na tabela de outbox **na mesma transação** do `SaveChanges`, e um processo de fundo entrega ao broker depois; o inbox descarta a mensagem que chega de novo. Com isso a mensagem não se perde (banco gravou, broker não) nem duplica o efeito (redelivery). No MassTransit é o EF outbox; no NServiceBus, o `Outbox`; o CAP já funciona assim.

```csharp
namespace Loja.Infrastructure;

public static class MensageriaModule
{
    public static IServiceCollection AddMensageria(this IServiceCollection services, IConfiguration configuracao)
    {
        services.AddMassTransit(x =>
        {
            x.AddEntityFrameworkOutbox<LojaDbContext>(o =>
            {
                o.UseSqlServer();
                o.UseBusOutbox();
            });
            x.AddConsumer<PagamentoConfirmadoConsumer>();
            x.UsingRabbitMq((contexto, rabbit) =>
            {
                rabbit.Host(configuracao.GetConnectionString("Broker"));
                rabbit.ConfigureEndpoints(contexto);
            });
        });
        return services;
    }
}
```

As tabelas vêm do modelo do próprio DbContext, no `OnModelCreating`: `modelBuilder.AddInboxStateEntity(); modelBuilder.AddOutboxMessageEntity(); modelBuilder.AddOutboxStateEntity();` — e entram por migração, como qualquer tabela.

Não faça: `SaveChanges` e `Publish` direto no broker sem outbox (escrita dupla); consumidor que aplica o efeito duas vezes quando a mensagem repete (sem o inbox do MassTransit, `ON CONFLICT DO NOTHING` na transação do efeito: seção escrita-atomica); outbox em transação separada do commit do negócio; `UseInMemoryOutbox`/`AddInMemoryOutbox` como se fosse outbox (segura a mensagem só enquanto o processo vive: não fecha com o commit nem sobrevive ao restart).

## worker

Laço em segundo plano (`BackgroundService`): é singleton, então abre um escopo por iteração; espera com `PeriodicTimer`; respeita o `stoppingToken`; uma falha numa iteração é logada e não derruba o laço.

```csharp
namespace Loja.Infrastructure.Trabalhos;

public sealed class ExpirarPedidosWorker(
    IServiceScopeFactory fabricaDeEscopo, TimeProvider relogio, ILogger<ExpirarPedidosWorker> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        using var intervalo = new PeriodicTimer(TimeSpan.FromMinutes(5), relogio);
        while (await intervalo.WaitForNextTickAsync(stoppingToken))
        {
            await ExecutarIteracaoAsync(stoppingToken);
        }
    }

    private async Task ExecutarIteracaoAsync(CancellationToken stoppingToken)
    {
        try
        {
            await using var escopo = fabricaDeEscopo.CreateAsyncScope();
            var sender = escopo.ServiceProvider.GetRequiredService<ISender>();
            await sender.Send(new ExpirarPedidosVencidosCommand(relogio.GetUtcNow()), stoppingToken);
        }
        catch (Exception excecao) when (excecao is not OperationCanceledException)
        {
            logger.LogError(excecao, "Falha ao expirar pedidos vencidos");
        }
    }
}
```

Registro: `services.AddHostedService<ExpirarPedidosWorker>();`. O `GetRequiredService` no escopo do worker é o uso que a própria Microsoft documenta para serviço scoped dentro de `BackgroundService`; com a regra `service-locator` ativa, registre `regra-adiada:<id>` para o arquivo.

Não faça: serviço scoped no construtor do worker (ele é singleton); `while (true)` com `Task.Delay` sem o token; exceção escapando do `ExecuteAsync` (desde o .NET 6 derruba o host); regra de negócio dentro do laço; trabalho aceito guardado em `Channel` ou coleção do worker (o restart apaga — o que precisa acontecer vai para o banco, seção gerenciador-de-processo).

## job

Tarefa agendada (cron) com biblioteca de agendamento: o job só despacha o command.

```csharp
namespace Loja.Infrastructure.Trabalhos;

[DisallowConcurrentExecution]
public sealed class FecharCaixaDiarioJob(ISender sender) : IJob
{
    public Task Execute(IJobExecutionContext context) =>
        sender.Send(new FecharCaixaDiarioCommand(), context.CancellationToken);
}
```

Não faça: regra de negócio no job; job sem `[DisallowConcurrentExecution]` quando duas execuções juntas corrompem dado; `DateTime.Now` no cálculo (use `TimeProvider`); agendamento criado em tempo de execução (prazo de um pedido, lembrete) no armazenamento em memória do Quartz (`RAMJobStore`, o padrão) — some no restart; com mais de uma instância, o armazenamento em banco (`UsePersistentStore`) com `UseClustering`.

## gerenciador-de-processo

Processo de vários passos que vive mais que a requisição (faturar o pedido: reservar estoque, cobrar, emitir nota). O estado mora numa tabela — estado, passo, tentativas, prazo e versão — e um supervisor lê do banco o que venceu e despacha um passo por vez (Microsoft, *Scheduler Agent Supervisor*). Se o processo cair no meio de um passo, o prazo vence e o supervisor o retoma depois do restart; a versão (concorrência otimista, seção concorrencia-otimista) impede duas réplicas de pegarem o mesmo item. Aceitar o trabalho é gravar a linha no mesmo commit da mudança de negócio — `processos.Adicionar(new ProcessoDeFaturamento(pedido.Id, relogio.GetUtcNow()))` antes do único `SalvarAsync` do handler que confirma o pedido —, e o índice único em `PedidoId` torna a aceitação idempotente. O Id fica para o EF gerar (sequencial no SQL Server).

```csharp
namespace Loja.Domain.Processos;

public enum EstadoDoProcesso
{
    Pendente,
    EmAndamento,
    Concluido,
    Falhou,
}
```

```csharp
namespace Loja.Domain.Processos;

public sealed class ProcessoDeFaturamento : Entidade, IRaizDeAgregado
{
    private ProcessoDeFaturamento()
    {
    }

    public ProcessoDeFaturamento(Guid pedidoId, DateTimeOffset agora)
    {
        PedidoId = pedidoId;
        CriadoEm = agora;
        AtualizadoEm = agora;
        ProximaExecucaoEm = agora;
    }

    public Guid PedidoId { get; private set; }

    public EstadoDoProcesso Estado { get; private set; } = EstadoDoProcesso.Pendente;

    public int Passo { get; private set; }

    public int Tentativas { get; private set; }

    public DateTimeOffset ProximaExecucaoEm { get; private set; }

    public DateTimeOffset CriadoEm { get; private set; }

    public DateTimeOffset AtualizadoEm { get; private set; }

    public string? UltimoErro { get; private set; }

    public void Reivindicar(DateTimeOffset agora, TimeSpan prazoDoPasso, int maximoDeTentativas)
    {
        if (Estado is EstadoDoProcesso.Concluido or EstadoDoProcesso.Falhou)
        {
            throw new RegraDeNegocioException($"Processo {Id} já terminou.");
        }

        AtualizadoEm = agora;
        if (Tentativas == maximoDeTentativas)
        {
            Estado = EstadoDoProcesso.Falhou;
            UltimoErro ??= $"Passo {Passo} sem concluir em {maximoDeTentativas} tentativas.";
            return;
        }

        Tentativas++;
        Estado = EstadoDoProcesso.EmAndamento;
        ProximaExecucaoEm = agora + prazoDoPasso;
    }

    public void ConcluirPasso(int totalDePassos, DateTimeOffset agora)
    {
        Passo++;
        Tentativas = 0;
        UltimoErro = null;
        Estado = Passo == totalDePassos ? EstadoDoProcesso.Concluido : EstadoDoProcesso.Pendente;
        ProximaExecucaoEm = agora;
        AtualizadoEm = agora;
    }

    public void RegistrarFalha(string erro, DateTimeOffset agora)
    {
        UltimoErro = erro;
        Estado = EstadoDoProcesso.Pendente;
        ProximaExecucaoEm = agora + TimeSpan.FromSeconds(Math.Pow(2, Tentativas));
        AtualizadoEm = agora;
    }
}
```

```csharp
namespace Loja.Infrastructure.Processos;

public sealed class ProcessoDeFaturamentoConfiguration : IEntityTypeConfiguration<ProcessoDeFaturamento>
{
    public void Configure(EntityTypeBuilder<ProcessoDeFaturamento> builder)
    {
        builder.ToTable("ProcessosDeFaturamento");
        builder.HasKey(p => p.Id);
        builder.HasIndex(p => p.PedidoId).IsUnique();
        builder.HasIndex(p => new { p.Estado, p.ProximaExecucaoEm });
        builder.Property(p => p.Estado).HasConversion<string>().HasMaxLength(20);
        builder.Property(p => p.UltimoErro).HasMaxLength(2000);
        builder.Property<byte[]>("Versao").IsRowVersion();
    }
}
```

O supervisor pergunta ao banco o que está vencido: pendente na hora, ou em andamento com o prazo estourado (o passo que caiu no meio). Lote limitado por iteração é a admissão: o que não coube fica para a próxima. Com várias instâncias, duas podem pegar o mesmo processo: o token de concorrência faz a segunda perder no commit (correto, com rodada perdida); no PostgreSQL, `FOR UPDATE SKIP LOCKED` evita a rodada perdida (seção escrita-atomica).

```csharp
namespace Loja.Application.Processos;

public interface IProcessosVencidos
{
    Task<IReadOnlyList<Guid>> ListarAsync(DateTimeOffset agora, int lote, CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Infrastructure.Processos;

public sealed class ProcessosVencidos(LojaDbContext contexto) : IProcessosVencidos
{
    public async Task<IReadOnlyList<Guid>> ListarAsync(DateTimeOffset agora, int lote, CancellationToken cancellationToken) =>
        await contexto.Set<ProcessoDeFaturamento>()
            .Where(p => (p.Estado == EstadoDoProcesso.Pendente || p.Estado == EstadoDoProcesso.EmAndamento)
                        && p.ProximaExecucaoEm <= agora)
            .OrderBy(p => p.ProximaExecucaoEm)
            .Select(p => p.Id)
            .Take(lote)
            .ToListAsync(cancellationToken);
}
```

Cada passo é idempotente — rodar de novo depois de um restart não dobra o efeito (cobrança com chave de idempotência `PedidoId` + passo, nota que confere se já foi emitida) — e devolve falha esperada como `Resultado`:

```csharp
namespace Loja.Application.Processos;

public interface IPassosDoFaturamento
{
    int Total { get; }

    Task<Resultado> ExecutarAsync(Guid pedidoId, int passo, CancellationToken cancellationToken);
}
```

O handler faz dois commits de propósito: o primeiro reivindica (o item fica reservado até o prazo, e outra réplica que tentar o mesmo recebe conflito de concorrência), o segundo registra o resultado do passo. Exceção inesperada no meio deixa o processo em andamento: o prazo vence e o supervisor tenta de novo, até esgotar as tentativas. O comando é `public sealed record ExecutarPassoDoFaturamentoCommand(Guid ProcessoId) : ICommand<Resultado>;`.

```csharp
namespace Loja.Application.Processos;

public sealed class ExecutarPassoDoFaturamentoCommandHandler(
    IProcessoDeFaturamentoRepository processos, IUnitOfWork unidadeDeTrabalho, IPassosDoFaturamento passos, TimeProvider relogio)
    : ICommandHandler<ExecutarPassoDoFaturamentoCommand, Resultado>
{
    private const int MaximoDeTentativas = 5;
    private static readonly TimeSpan PrazoDoPasso = TimeSpan.FromMinutes(5);

    public async Task<Resultado> Handle(ExecutarPassoDoFaturamentoCommand comando, CancellationToken cancellationToken)
    {
        var processo = await processos.ObterAsync(comando.ProcessoId, cancellationToken);
        if (processo is null)
        {
            return Resultado.Falha("processo.nao-encontrado", $"Processo {comando.ProcessoId} não encontrado.");
        }

        processo.Reivindicar(relogio.GetUtcNow(), PrazoDoPasso, MaximoDeTentativas);
        await unidadeDeTrabalho.SalvarAsync(cancellationToken);
        if (processo.Estado == EstadoDoProcesso.Falhou)
        {
            return Resultado.Falha("processo.tentativas-esgotadas", processo.UltimoErro!);
        }

        var resultado = await passos.ExecutarAsync(processo.PedidoId, processo.Passo, cancellationToken);
        if (resultado.Sucesso)
        {
            processo.ConcluirPasso(passos.Total, relogio.GetUtcNow());
        }
        else
        {
            processo.RegistrarFalha(resultado.Erro!.Mensagem, relogio.GetUtcNow());
        }

        await unidadeDeTrabalho.SalvarAsync(cancellationToken);
        return resultado;
    }
}
```

```csharp
namespace Loja.Infrastructure.Processos;

public sealed class SupervisorDeFaturamentoWorker(
    IServiceScopeFactory fabricaDeEscopo, TimeProvider relogio, ILogger<SupervisorDeFaturamentoWorker> logger) : BackgroundService
{
    private const int Lote = 50;

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        using var intervalo = new PeriodicTimer(TimeSpan.FromSeconds(10), relogio);
        while (await intervalo.WaitForNextTickAsync(stoppingToken))
        {
            await ExecutarIteracaoAsync(stoppingToken);
        }
    }

    private async Task ExecutarIteracaoAsync(CancellationToken stoppingToken)
    {
        try
        {
            await using var escopo = fabricaDeEscopo.CreateAsyncScope();
            var vencidos = escopo.ServiceProvider.GetRequiredService<IProcessosVencidos>();
            foreach (var processoId in await vencidos.ListarAsync(relogio.GetUtcNow(), Lote, stoppingToken))
            {
                await ExecutarPassoAsync(processoId, stoppingToken);
            }
        }
        catch (Exception excecao) when (excecao is not OperationCanceledException)
        {
            logger.LogError(excecao, "Falha ao listar os processos de faturamento vencidos");
        }
    }

    private async Task ExecutarPassoAsync(Guid processoId, CancellationToken stoppingToken)
    {
        try
        {
            await using var escopo = fabricaDeEscopo.CreateAsyncScope();
            var sender = escopo.ServiceProvider.GetRequiredService<ISender>();
            await sender.Send(new ExecutarPassoDoFaturamentoCommand(processoId), stoppingToken);
        }
        catch (ConflitoDeConcorrenciaException)
        {
            logger.LogDebug("Processo {ProcessoId} reivindicado por outra instância", processoId);
        }
        catch (Exception excecao) when (excecao is not OperationCanceledException)
        {
            logger.LogError(excecao, "Falha no passo do processo {ProcessoId}", processoId);
        }
    }
}
```

Registro: `services.AddHostedService<SupervisorDeFaturamentoWorker>(); services.AddScoped<IProcessosVencidos, ProcessosVencidos>();` e os passos atrás de `IPassosDoFaturamento` (o `GetRequiredService` no escopo segue a nota da seção worker). Um escopo por passo: um `DbContext` novo para cada item, e a falha de um não contamina o lote. O cliente acompanha pela seção requisicao-assincrona. Com MassTransit, a máquina de estados (`MassTransitStateMachine<T>`) com o repositório do EF guarda o mesmo estado no banco — nunca o `InMemoryRepository`.

Não faça: fila de trabalho aceito em `Channel`, `ConcurrentQueue` ou lista de um singleton (some no restart e cada réplica tem a sua — detector `estado-em-memoria`); `Task.Run` para "processar depois"; passo e tentativas guardados em campo do worker; retry dentro do passo e de novo no supervisor (retry sobre retry); processo que falha só no log, sem estado `Falhou` consultável; passo que não aguenta rodar duas vezes; prazo do passo menor que o tempo real do passo (duas réplicas executam juntas).

## controller

Só despacha: recebe, monta o command, manda, traduz o resultado em HTTP. Sem regra, sem repositório. Login no controller inteiro e a política na ação que muda dado (seção autorizacao-padrao).

```csharp
namespace Loja.Api.Pedidos;

[ApiController]
[Authorize]
[Route("api/pedidos")]
public sealed class PedidosController(ISender sender) : ControllerBase
{
    [HttpPost("{id:guid}/aprovacao")]
    [Authorize(Policy = AutorizacaoPadrao.AprovarPedido)]
    public async Task<IActionResult> Aprovar(Guid id, CancellationToken cancellationToken)
    {
        var resultado = await sender.Send(new AprovarPedidoCommand(id), cancellationToken);
        return resultado.Sucesso
            ? NoContent()
            : UnprocessableEntity(resultado.Erro!.ParaProblemDetails(StatusCodes.Status422UnprocessableEntity));
    }
}
```

Não faça: repositório, `DbContext` ou regra no controller; `try/catch` por ação (o tratador de exceções decide); devolver a entidade; receber a entidade no corpo (o cliente preenche campo que não devia: receba o command ou um DTO); rota ou verbo fora do padrão dos vizinhos.

## endpoint

API mínima agrupada por recurso, com `TypedResults` (o tipo da resposta vai para o OpenAPI). O grupo exige login, e a ação que muda dado exige a política dela (seção autorizacao-padrao).

```csharp
namespace Loja.Api.Pedidos;

public static class PedidosEndpoints
{
    public static RouteGroupBuilder MapPedidos(this IEndpointRouteBuilder app)
    {
        var grupo = app.MapGroup("/api/pedidos").RequireAuthorization();
        grupo.MapPost("/{id:guid}/aprovacao", AprovarAsync).RequireAuthorization(AutorizacaoPadrao.AprovarPedido);
        return grupo;
    }

    private static async Task<Results<NoContent, ProblemHttpResult>> AprovarAsync(
        Guid id, ISender sender, CancellationToken cancellationToken)
    {
        var resultado = await sender.Send(new AprovarPedidoCommand(id), cancellationToken);
        return resultado.Sucesso
            ? TypedResults.NoContent()
            : TypedResults.Problem(resultado.Erro!.ParaProblemDetails(StatusCodes.Status422UnprocessableEntity));
    }
}
```

Não faça: lambda longa dentro do `MapPost` (extraia para método estático); `Results` sem tipo; endpoint do recurso fora do grupo dele.

## requisicao-assincrona

Trabalho longo pedido por HTTP (Microsoft, *Asynchronous Request-Reply*): a API grava o processo (seção gerenciador-de-processo) e responde `202 Accepted` com `Location` do status e `Retry-After`; o status responde `200` com o estado enquanto não termina, `303 See Other` para o resultado quando conclui (303, não 302: o cliente segue com `GET`, nunca repete o `POST`) e o erro em ProblemDetails (RFC 9457) quando falha. O cliente nunca segura a conexão esperando o processo. Pedir de novo devolve o mesmo `202` (o índice único em `PedidoId` faz da solicitação idempotente).

```csharp
namespace Loja.Contratos.Faturamentos;

public sealed record StatusDoFaturamento(
    Guid PedidoId, string Estado, int Passo, DateTimeOffset CriadoEm, DateTimeOffset AtualizadoEm, string? Erro);
```

```csharp
namespace Loja.Api.Faturamentos;

public static class FaturamentoEndpoints
{
    private const string SegundosAteNovaConsulta = "5";

    public static RouteGroupBuilder MapFaturamento(this IEndpointRouteBuilder app)
    {
        var grupo = app.MapGroup("/api/pedidos/{id:guid}/faturamento").RequireAuthorization();
        grupo.MapPost("/", SolicitarAsync);
        grupo.MapGet("/", ConsultarAsync);
        return grupo;
    }

    private static async Task<Results<Accepted, ProblemHttpResult>> SolicitarAsync(
        Guid id, ISender sender, HttpContext httpContext, CancellationToken cancellationToken)
    {
        var resultado = await sender.Send(new SolicitarFaturamentoCommand(id), cancellationToken);
        if (!resultado.Sucesso)
        {
            return TypedResults.Problem(resultado.Erro!.ParaProblemDetails(StatusCodes.Status422UnprocessableEntity));
        }

        httpContext.Response.Headers.RetryAfter = SegundosAteNovaConsulta;
        return TypedResults.Accepted($"/api/pedidos/{id}/faturamento");
    }

    private static async Task<Results<Ok<StatusDoFaturamento>, NotFound, StatusCodeHttpResult, ProblemHttpResult>> ConsultarAsync(
        Guid id, ISender sender, HttpContext httpContext, CancellationToken cancellationToken)
    {
        var status = await sender.Send(new ObterStatusDoFaturamentoQuery(id), cancellationToken);
        if (status is null)
        {
            return TypedResults.NotFound();
        }

        if (status.Estado == nameof(EstadoDoProcesso.Concluido))
        {
            httpContext.Response.Headers.Location = $"/api/pedidos/{id}/nota-fiscal";
            return TypedResults.StatusCode(StatusCodes.Status303SeeOther);
        }

        if (status.Estado == nameof(EstadoDoProcesso.Falhou))
        {
            var erro = new Erro("faturamento.falhou", status.Erro ?? "O faturamento falhou.");
            return TypedResults.Problem(erro.ParaProblemDetails(StatusCodes.Status422UnprocessableEntity));
        }

        httpContext.Response.Headers.RetryAfter = SegundosAteNovaConsulta;
        return TypedResults.Ok(status);
    }
}
```

O status é a porta que costuma ficar sem dono: a consulta filtra por quem está logado, e pedido de outro cliente responde o mesmo `404` de pedido que não existe. É uma query comum (seção handler-query), sem carregar o agregado:

```csharp
namespace Loja.Infrastructure.Processos;

public sealed class FaturamentosDoUsuario(LojaDbContext contexto, IUsuarioAtual usuario) : IFaturamentosDoUsuario
{
    public Task<StatusDoFaturamento?> ObterStatusAsync(Guid pedidoId, CancellationToken cancellationToken) =>
        contexto.Set<ProcessoDeFaturamento>()
            .AsNoTracking()
            .Where(processo => processo.PedidoId == pedidoId
                               && contexto.Pedidos.Any(pedido => pedido.Id == pedidoId && pedido.ClienteId == usuario.Id))
            .Select(processo => new StatusDoFaturamento(
                processo.PedidoId, processo.Estado.ToString(), processo.Passo,
                processo.CriadoEm, processo.AtualizadoEm, processo.UltimoErro))
            .FirstOrDefaultAsync(cancellationToken);
}
```

O handler do `POST` faz a mesma conferência antes de gravar o processo: procura o pedido por `IPedidosDoUsuario` (seção autorizacao). Retenção: o status e o resultado ocupam espaço — defina quanto tempo ficam (e avise com `Expires`); cancelamento pelo cliente, quando existir, é `DELETE` no status, que vira comando de cancelamento no processo (com compensação, se o passo já teve efeito).

Não faça: status ou resultado entregue só pelo id, sem conferir o dono; segurar a requisição até o processo terminar (timeout do proxy, conexão presa); `302` no fim (o cliente pode repetir o `POST`); `404` enquanto o resultado não existe (confunde com Id inválido — o status existe desde o `202`); status só em memória (o restart apaga e o cliente consulta para sempre); `Retry-After` ausente (o cliente consulta em laço apertado).

## middleware

Roda em toda requisição, na ordem do `Program.cs`. `IMiddleware` precisa de registro no DI.

```csharp
namespace Loja.Api.Infraestrutura;

public sealed class CorrelacaoMiddleware : IMiddleware
{
    public Task InvokeAsync(HttpContext context, RequestDelegate next)
    {
        var correlacao = context.Request.Headers["X-Correlation-Id"].FirstOrDefault() ?? Guid.NewGuid().ToString("N");
        context.Response.Headers["X-Correlation-Id"] = correlacao;
        return next(context);
    }
}
```

Registro: `services.AddTransient<CorrelacaoMiddleware>();` e `app.UseMiddleware<CorrelacaoMiddleware>();`.

Não faça: regra de negócio no middleware; ler o corpo sem `EnableBuffering`; serviço scoped no construtor de middleware por convenção (use `IMiddleware` ou parâmetro do `InvokeAsync`).

## filtro-endpoint

Envolve endpoint mínimo: pode curto-circuitar (aqui, 400 de validação antes do endpoint).

```csharp
namespace Loja.Api.Infraestrutura;

public sealed class ValidacaoFiltro<T>(IValidator<T> validador) : IEndpointFilter
{
    public async ValueTask<object?> InvokeAsync(EndpointFilterInvocationContext context, EndpointFilterDelegate next)
    {
        var argumento = context.Arguments.OfType<T>().FirstOrDefault();
        if (argumento is not null)
        {
            var resultado = await validador.ValidateAsync(argumento, context.HttpContext.RequestAborted);
            if (!resultado.IsValid)
            {
                return TypedResults.ValidationProblem(resultado.ToDictionary());
            }
        }

        return await next(context);
    }
}
```

Não faça: regra de negócio no filtro; a mesma validação no filtro e no endpoint.

## tratador-de-excecao

Um lugar decide status e corpo de todo erro (`ProblemDetails`); nunca devolva 200 para erro, nunca vaze detalhe interno no 500.

```csharp
namespace Loja.Api.Infraestrutura;

public sealed class TratadorDeExcecoes(ILogger<TratadorDeExcecoes> logger) : IExceptionHandler
{
    public async ValueTask<bool> TryHandleAsync(HttpContext httpContext, Exception exception, CancellationToken cancellationToken)
    {
        if (exception is OperationCanceledException && httpContext.RequestAborted.IsCancellationRequested)
        {
            httpContext.Response.StatusCode = StatusCodes.Status499ClientClosedRequest;
            return true;
        }

        var (status, titulo) = exception switch
        {
            ValidationException => (StatusCodes.Status400BadRequest, "Requisição inválida"),
            RegraDeNegocioException => (StatusCodes.Status422UnprocessableEntity, "Regra de negócio violada"),
            ConflitoDeConcorrenciaException => (StatusCodes.Status409Conflict, "Conflito de concorrência"),
            _ => (StatusCodes.Status500InternalServerError, "Erro inesperado"),
        };
        if (status == StatusCodes.Status500InternalServerError)
        {
            logger.LogError(exception, "Erro não tratado em {Caminho}", httpContext.Request.Path);
        }

        httpContext.Response.StatusCode = status;
        var detalhe = status == StatusCodes.Status500InternalServerError ? null : exception.Message;
        await httpContext.Response.WriteAsJsonAsync(new ProblemDetails { Status = status, Title = titulo, Detail = detalhe }, cancellationToken);
        return true;
    }
}
```

Registro: `services.AddExceptionHandler<TratadorDeExcecoes>(); services.AddProblemDetails();` e `app.UseExceptionHandler();`. Cliente que desistiu (`RequestAborted`) não é erro: 499, sem log e sem corpo. Desde o .NET 10, o middleware não registra mais a exceção que um `IExceptionHandler` tratou (devolveu `true`) — por isso o próprio tratador registra o 500.

Não faça: `try/catch` no controller para montar resposta; `ex.Message` ou stack trace no corpo do 500; `catch (Exception)` que engole e devolve 200.

## cliente-http

Cliente tipado atrás de interface da Application; `HttpClient` vem do `IHttpClientFactory` (nunca `new HttpClient()`); resiliência no registro.

```csharp
namespace Loja.Application.Pagamentos;

public interface IPagamentoClient
{
    Task<PagamentoDto?> ObterAsync(Guid pagamentoId, CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Infrastructure.Pagamentos;

public sealed class PagamentoClient(HttpClient http) : IPagamentoClient
{
    public Task<PagamentoDto?> ObterAsync(Guid pagamentoId, CancellationToken cancellationToken) =>
        http.GetFromJsonAsync<PagamentoDto>($"pagamentos/{pagamentoId}", cancellationToken);
}
```

Registro (no `AddInfrastructure`):

```csharp
services.AddHttpClient<IPagamentoClient, PagamentoClient>((provedor, http) =>
    {
        var opcoes = provedor.GetRequiredService<IOptions<PagamentoOptions>>().Value;
        http.BaseAddress = new Uri(opcoes.UrlBase);
    })
    .AddStandardResilienceHandler();
```

Retry repete a chamada: para POST/PUT não idempotente, desligue o retry de métodos inseguros na configuração de resiliência ou mande chave de idempotência.

Não faça: `new HttpClient()` ou `HttpClient` estático; URL fixa no código (vai em options); `.Result`/`.Wait()`; retry em POST não idempotente.

## options

Configuração tipada, validada na subida (falha cedo, não na primeira requisição).

```csharp
using System.ComponentModel.DataAnnotations;

namespace Loja.Infrastructure.Pagamentos;

public sealed class PagamentoOptions
{
    [Required]
    [Url]
    public required string UrlBase { get; init; }

    [Range(1, 60)]
    public int TimeoutSegundos { get; init; } = 10;
}
```

Registro: `services.AddOptions<PagamentoOptions>().BindConfiguration("Pagamento").ValidateDataAnnotations().ValidateOnStart();`. Segredo nunca em `appsettings.json` versionado.

Não faça: `configuration["chave"]` espalhado no código; options sem validação na subida; `IOptionsSnapshot` injetado em singleton.

## health-check

Verifica a dependência de verdade (banco, broker), barato e com timeout; liveness separado de readiness.

```csharp
namespace Loja.Infrastructure.Saude;

public sealed class BancoHealthCheck(LojaDbContext contexto) : IHealthCheck
{
    public async Task<HealthCheckResult> CheckHealthAsync(HealthCheckContext context, CancellationToken cancellationToken = default) =>
        await contexto.Database.CanConnectAsync(cancellationToken)
            ? HealthCheckResult.Healthy()
            : HealthCheckResult.Unhealthy("Banco inacessível");
}
```

Não faça: health check que faz trabalho pesado ou grava; a mesma rota para liveness e readiness quando o orquestrador distingue os dois; detalhe interno exposto sem autenticação.

## pipeline

A ordem dos `Use*` é contrato (Microsoft, *Middleware order*): cada middleware só enxerga o que os anteriores já prepararam — o esquema e o IP de quem está atrás do proxy, o endpoint que o roteamento escolheu, o usuário da autenticação. Um método só monta o pipeline da API, e o `Program.cs` o chama (seção registro-di). O detector `pipeline-fora-de-ordem` acusa a ordem errada no mesmo método. O pipeline do MediatR, em volta de cada comando, é outra coisa: seção behavior.

```csharp
namespace Loja.Api.Infraestrutura;

public static class PipelineDaApi
{
    public static WebApplication UsePipelineDaApi(this WebApplication app)
    {
        app.UseForwardedHeaders();
        app.UseCabecalhosDeSeguranca();
        app.UseExceptionHandler();
        if (!app.Environment.IsDevelopment())
        {
            app.UseHsts();
        }

        app.UseHttpsRedirection();
        app.UseRouting();
        app.UseCors();
        app.UseAuthentication();
        app.UseAuthorization();
        app.UseRateLimiter();
        app.UseRequestTimeouts();
        app.UseOutputCache();
        return app;
    }
}
```

Registro (no `AddApi`; a rede do proxy confiável vem da configuração):

```csharp
services.AddProblemDetails();
services.AddExceptionHandler<TratadorDeExcecoes>();
services.Configure<ForwardedHeadersOptions>(opcoes =>
{
    opcoes.ForwardedHeaders = ForwardedHeaders.XForwardedFor | ForwardedHeaders.XForwardedProto;
    foreach (var rede in configuration.GetSection("Proxy:Redes").Get<string[]>() ?? [])
    {
        opcoes.KnownIPNetworks.Add(System.Net.IPNetwork.Parse(rede));
    }
});
services.AddCors(opcoes => opcoes.AddDefaultPolicy(politica => politica
    .WithOrigins(configuration.GetSection("Cors:Origens").Get<string[]>() ?? [])
    .AllowAnyHeader()
    .AllowAnyMethod()));
services.AddAutorizacaoPadrao(configuration);
services.AddLimiteDeTaxa();
services.AddTempoLimite();
services.AddCacheDeSaida(configuration);
```

O que cada posição garante, com o que a Microsoft exige e o que foi provado no ASP.NET Core 10:
- `UseForwardedHeaders` primeiro: antes do HSTS, do redirecionamento e de quem lê IP ou esquema. Só proxy e rede confiáveis (Microsoft: senão, falsificação de IP); o padrão aceita só o loopback e não lê cabeçalho nenhum (`ForwardedHeaders` = `None`, verificado), por isso o registro diz quais. A rede vai em `KnownIPNetworks` (`System.Net.IPNetwork`): o `KnownNetworks` ficou obsoleto no .NET 10 (ASPDEPR005, verificado).
- `UseExceptionHandler` cedo: o que roda antes dele lança sem passar por ele.
- `UseRouting` explícito antes de CORS, autorização e cache: depois dele, esses middlewares veem o endpoint e a política dele. Sem `UseRouting`, o `WebApplication` põe o roteamento no começo sozinho.
- CORS → autenticação → autorização, nessa ordem (Microsoft): o preflight (`OPTIONS`) não leva credencial.
- `UseRateLimiter` depois do `UseRouting` quando há política por endpoint (antes dele o limite foi ignorado: 200, 200, 200) e depois da autenticação quando a partição é por usuário (antes dela todos caíram na partição "anônimo").
- `UseRequestTimeouts` depois do tratamento de exceção (antes dele o estouro saiu `499`, não `504`) e do roteamento.
- `UseOutputCache` depois da autorização: entre a autenticação e a autorização, um anônimo recebeu o perfil de outro usuário com `200`.

Não faça: `UseAuthorization` antes de `UseAuthentication`; `UseCors` depois da autenticação; `UseOutputCache` antes da autorização; `UseRateLimiter` antes do `UseRouting` explícito com política por endpoint; `UseRequestTimeouts` antes do `UseExceptionHandler`; pipeline espalhado em vários métodos (a ordem deixa de ser vista); `UseForwardedHeaders` sem a rede do proxy de verdade.

## limite-de-taxa

Limite por cliente (Microsoft, *Rate limiting middleware*): partição pelo usuário autenticado (ou pelo IP, com `UseForwardedHeaders` antes), rejeição `429` com `Retry-After`. O padrão do .NET rejeita com `503`, que diz ao cliente e ao balanceador que o servidor caiu (provado; o detector `limitador-sem-429` acusa).

```csharp
using System.Globalization;
using System.Threading.RateLimiting;

namespace Loja.Api.Infraestrutura;

public static class LimiteDeTaxa
{
    public const string PorUsuario = "por-usuario";

    public static IServiceCollection AddLimiteDeTaxa(this IServiceCollection services) =>
        services.AddRateLimiter(opcoes =>
        {
            opcoes.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
            opcoes.OnRejected = (contexto, _) =>
            {
                if (contexto.Lease.TryGetMetadata(MetadataName.RetryAfter, out var espera))
                {
                    contexto.HttpContext.Response.Headers.RetryAfter =
                        ((int)Math.Ceiling(espera.TotalSeconds)).ToString(CultureInfo.InvariantCulture);
                }

                return ValueTask.CompletedTask;
            };
            opcoes.AddPolicy(PorUsuario, contexto => RateLimitPartition.GetTokenBucketLimiter(
                contexto.User.Identity?.Name ?? contexto.Connection.RemoteIpAddress?.ToString() ?? string.Empty,
                _ => new TokenBucketRateLimiterOptions
                {
                    TokenLimit = 20,
                    TokensPerPeriod = 10,
                    ReplenishmentPeriod = TimeSpan.FromSeconds(1),
                    QueueLimit = 0,
                }));
        });
}
```

No endpoint: `.RequireRateLimiting(LimiteDeTaxa.PorUsuario)` (ou `[EnableRateLimiting]`); `[DisableRateLimiting]` tira a política do endpoint, mas o limitador global ainda roda (Microsoft). Limite para a API inteira: `opcoes.GlobalLimiter` — e aí o `UseRateLimiter` pode vir antes do roteamento. O limitador de concorrência (`AddConcurrencyLimiter`) mede a capacidade do servidor, e nele o `503` faz sentido.

Os contadores ficam na memória de cada instância: com N instâncias, o limite efetivo é N vezes o configurado (Microsoft). O limite que precisa valer no total (cota de cliente, API cara) vai para uma camada compartilhada, como o gateway; o do app protege a instância. Teste de carga antes de subir (Microsoft).

Não faça: deixar o `503` padrão; partição por valor que o cliente escolhe (cabeçalho, query) — cada valor novo vira uma partição nova (Microsoft: abre para negação de serviço); partição por IP atrás de proxy sem `UseForwardedHeaders` (todos ficam no IP do proxy — provado); `QueueLimit` alto em API síncrona (a fila segura a conexão); contador próprio em `ConcurrentDictionary` (não expira nem particiona, e o detector `estado-em-memoria` acusa).

## tempo-limite

Tempo máximo da requisição (Microsoft, *Request timeouts middleware*): ao estourar, o middleware cancela o `HttpContext.RequestAborted` e responde `504`. Só funciona para quem repassa o token até o I/O: sem o token, o trabalho seguiu até o fim e a resposta saiu `200` depois de 2 s, com limite de 200 ms (provado). Com o depurador anexado, o middleware não dispara (Microsoft).

```csharp
using Microsoft.AspNetCore.Http.Timeouts;

namespace Loja.Api.Infraestrutura;

public static class TempoLimite
{
    public const string Relatorio = "relatorio";

    public static IServiceCollection AddTempoLimite(this IServiceCollection services) =>
        services.AddRequestTimeouts(opcoes =>
        {
            opcoes.DefaultPolicy = new RequestTimeoutPolicy { Timeout = TimeSpan.FromSeconds(10) };
            opcoes.AddPolicy(Relatorio, TimeSpan.FromSeconds(60));
        });
}
```

No endpoint: `.WithRequestTimeout(TempoLimite.Relatorio)` ou `[RequestTimeout(TempoLimite.Relatorio)]`; `.DisableRequestTimeout()` em streaming e long polling. Ordem: depois de `UseExceptionHandler` e de `UseRouting` (seção pipeline).

Não faça: tempo limite sem o token chegar ao I/O (não para nada); `CancellationTokenSource` com prazo montado à mão em cada endpoint para o mesmo fim; contar que o middleware corta a resposta (Microsoft: ele não chama `Abort()`, e quem ignora o token ainda responde).

## cache-de-saida

Resposta HTTP inteira guardada pelo servidor (Microsoft, *Output caching middleware*). Por padrão, só `GET`/`HEAD` com `200`, sem cookie e **sem usuário autenticado**; a chave é esquema, host, porta, caminho e query. Invalidação por *tag* depois que o comando gravou. Com mais de uma instância, o armazenamento vai para o Redis: em memória, a invalidação feita numa instância não chegou na outra, que seguiu com o preço antigo até expirar (provado).

```csharp
using Microsoft.AspNetCore.OutputCaching;

namespace Loja.Api.Catalogo;

public static class CatalogoEndpoints
{
    public const string TagDoCatalogo = "catalogo";

    public static RouteGroupBuilder MapCatalogo(this IEndpointRouteBuilder app)
    {
        var grupo = app.MapGroup("/api/catalogo/produtos");
        grupo.MapGet("/{id:guid}", ObterAsync)
            .CacheOutput(politica => politica.Tag(TagDoCatalogo).Expire(TimeSpan.FromMinutes(5)))
            .AllowAnonymous();
        grupo.MapPut("/{id:guid}/preco", AlterarPrecoAsync).RequireAuthorization(AutorizacaoPadrao.GerenciarCatalogo);
        return grupo;
    }

    private static async Task<Results<Ok<ProdutoDto>, NotFound>> ObterAsync(
        Guid id, ISender sender, CancellationToken cancellationToken) =>
        await sender.Send(new ObterProdutoQuery(id), cancellationToken) is { } produto
            ? TypedResults.Ok(produto)
            : TypedResults.NotFound();

    private static async Task<Results<NoContent, ProblemHttpResult>> AlterarPrecoAsync(
        Guid id, AlterarPrecoRequest corpo, ISender sender, IOutputCacheStore cache, CancellationToken cancellationToken)
    {
        var resultado = await sender.Send(new AlterarPrecoCommand(id, corpo.Preco), cancellationToken);
        if (!resultado.Sucesso)
        {
            return TypedResults.Problem(resultado.Erro!.ParaProblemDetails(StatusCodes.Status422UnprocessableEntity));
        }

        await cache.EvictByTagAsync(TagDoCatalogo, cancellationToken);
        return TypedResults.NoContent();
    }
}
```

```csharp
namespace Loja.Api.Catalogo;

public static class CacheDeSaida
{
    public static IServiceCollection AddCacheDeSaida(this IServiceCollection services, IConfiguration configuration)
    {
        services.AddStackExchangeRedisOutputCache(opcoes => opcoes.Configuration = configuration.GetConnectionString("Redis"));
        return services.AddOutputCache();
    }
}
```

`AddOutputCache` sozinho não guarda nada: guarda o endpoint com `.CacheOutput(...)` (ou `[OutputCache]`), ou todos, com `AddBasePolicy`. A expiração padrão é de 60 s; o `304` da revalidação (`ETag`) e a trava que impede dez requisições iguais de executarem juntas já vêm ligados (Microsoft). Pacote do Redis: `Microsoft.AspNetCore.OutputCaching.StackExchangeRedis`.

Não faça: política que guarda resposta autenticada sem variar por usuário ou inquilino (`VaryByValue`) — o perfil de um saiu para o outro (provado); invalidar antes do commit (o próximo `GET` guarda o valor velho de novo); `UseOutputCache` antes da autorização; armazenamento em memória com várias instâncias para dado que muda; `IDistributedCache` como armazenamento do cache de saída (Microsoft: falta a operação atômica que as tags exigem).

## cache-de-dados

Dado caro reaproveitado entre requisições (Microsoft, *HybridCache*): memória local (L1) mais o cache distribuído registrado (L2, o Redis), com proteção contra a enxurrada de chamadas simultâneas na mesma chave — só dentro da mesma instância (Microsoft). Na aplicação, só a abstração `HybridCache`; a ligação com o Redis fica no registro. A resposta HTTP inteira guardada é a seção cache-de-saida.

```csharp
using Microsoft.Extensions.Caching.Hybrid;

namespace Loja.Application.Catalogo;

public sealed class ObterProdutoQueryHandler(ICatalogoLeitura catalogo, HybridCache cache)
    : IQueryHandler<ObterProdutoQuery, ProdutoDto?>
{
    public const string TagDoCatalogo = "catalogo";

    public async Task<ProdutoDto?> Handle(ObterProdutoQuery query, CancellationToken cancellationToken) =>
        await cache.GetOrCreateAsync(
            $"produto:{query.ProdutoId:N}",
            (catalogo, query.ProdutoId),
            static async (estado, token) => await estado.catalogo.ObterAsync(estado.ProdutoId, token),
            tags: [TagDoCatalogo],
            cancellationToken: cancellationToken);
}
```

Registro (no `AddInfrastructure`):

```csharp
services.AddStackExchangeRedisCache(opcoes => opcoes.Configuration = configuration.GetConnectionString("Redis"));
services.AddHybridCache(opcoes => opcoes.DefaultEntryOptions = new HybridCacheEntryOptions
{
    Expiration = TimeSpan.FromMinutes(10),
    LocalCacheExpiration = TimeSpan.FromSeconds(30),
});
```

Quem altera o dado invalida depois do commit: `await cache.RemoveByTagAsync(ObterProdutoQueryHandler.TagDoCatalogo, cancellationToken)` (ou `RemoveAsync` da chave). Essa invalidação apaga o L2 e o L1 desta instância; o L1 das outras instâncias continua valendo até o `LocalCacheExpiration` (Microsoft), por isso o L1 é curto. Dado que não pode ficar velho nem por segundos não vai para cache. Pacotes: `Microsoft.Extensions.Caching.Hybrid` e `Microsoft.Extensions.Caching.StackExchangeRedis`.

Não faça: `IMemoryCache` + `IDistributedCache` montados à mão (sem proteção contra a enxurrada); texto que o cliente mandou direto na chave (Microsoft: normalize, e a chave tem limite de 1024 caracteres); chave sem o inquilino ou o usuário quando o dado depende deles; valor que passa de 1 MB (limite padrão); tipo mutável no valor (use `record` `sealed`; com `[ImmutableObject(true)]` o HybridCache reaproveita a instância em vez de desserializar a cada leitura); cache como fonte da verdade.

## observabilidade

Traços, métricas e logs com as APIs do próprio .NET (`ActivitySource`, `Meter`, `ILogger`) na aplicação; o SDK do OpenTelemetry só no host, que coleta e exporta por OTLP (Microsoft, *.NET observability with OpenTelemetry*). O `ActivitySource` nasce uma vez, em campo `static`; o `Meter` vem do `IMeterFactory`. O detector `telemetria-por-instancia` acusa o resto: 1000 criações ficaram 1000 registradas depois do GC (provado).

```csharp
using System.Diagnostics;

namespace Loja.Application.Abstracoes;

public static class Telemetria
{
    public const string Nome = "Loja";

    public static readonly ActivitySource Fonte = new(Nome);
}
```

Um behavior dá a cada comando e consulta o seu traço, num lugar só:

```csharp
using System.Diagnostics;

namespace Loja.Application.Comportamentos;

public sealed class TelemetriaBehavior<TRequest, TResponse> : IPipelineBehavior<TRequest, TResponse>
    where TRequest : notnull
{
    public async Task<TResponse> Handle(TRequest request, RequestHandlerDelegate<TResponse> next, CancellationToken cancellationToken)
    {
        using var atividade = Telemetria.Fonte.StartActivity(typeof(TRequest).Name);
        try
        {
            var resposta = await next();
            if (resposta is Resultado { Sucesso: false } falha)
            {
                atividade?.SetStatus(ActivityStatusCode.Error, falha.Erro?.Codigo);
            }

            return resposta;
        }
        catch (Exception excecao)
        {
            atividade?.AddException(excecao);
            atividade?.SetStatus(ActivityStatusCode.Error, excecao.GetType().Name);
            throw;
        }
    }
}
```

Métrica de negócio atrás de interface da aplicação, com o medidor do `IMeterFactory` (registrado sozinho desde o .NET 8):

```csharp
namespace Loja.Application.Pedidos;

public interface IMetricasDePedidos
{
    void PedidoAprovado(string canal, TimeSpan duracao);
}
```

```csharp
using System.Diagnostics;
using System.Diagnostics.Metrics;

namespace Loja.Infrastructure.Observabilidade;

public sealed class MetricasDePedidos : IMetricasDePedidos
{
    private readonly Counter<long> _aprovados;
    private readonly Histogram<double> _duracaoDaAprovacao;

    public MetricasDePedidos(IMeterFactory fabrica)
    {
        var medidor = fabrica.Create(Telemetria.Nome);
        _aprovados = medidor.CreateCounter<long>("loja.pedidos.aprovados", unit: "{pedido}");
        _duracaoDaAprovacao = medidor.CreateHistogram<double>("loja.pedidos.aprovacao.duracao", unit: "s");
    }

    public void PedidoAprovado(string canal, TimeSpan duracao)
    {
        var tags = new TagList { { "loja.pedido.canal", canal } };
        _aprovados.Add(1, tags);
        _duracaoDaAprovacao.Record(duracao.TotalSeconds, tags);
    }
}
```

Log de caminho quente pelo gerador (sem boxing nem alocação a cada chamada — Microsoft):

```csharp
using Microsoft.Extensions.Logging;

namespace Loja.Application.Pedidos;

public static partial class LogDePedidos
{
    [LoggerMessage(Level = LogLevel.Information, Message = "Pedido {PedidoId} aprovado por {AprovadorId}")]
    public static partial void PedidoAprovado(this ILogger logger, Guid pedidoId, Guid aprovadorId);
}
```

Valor de fora dentro do log forja linha: um nome com quebra de linha vira outro registro, e o `ESC` repinta ou apaga a tela de quem lê (CWE-117; ASVS 5.0, 16.4.1). O parâmetro do modelo (`{Nome}`) não resolve no console de texto. Provado no .NET 10: o formato simples deixou a quebra passar, `SingleLine` e `systemd` trocaram por espaço e deixaram o `ESC`, e só o JSON escapou os dois. Onde o console é o log de produção (ECS, Kubernetes), é o JSON:

```csharp
builder.Logging.AddJsonConsole(opcoes => opcoes.IncludeScopes = true);
```

Registro no host (usings `OpenTelemetry`, `OpenTelemetry.Resources`, `OpenTelemetry.Trace`, `OpenTelemetry.Metrics`); o destino vem de `OTEL_EXPORTER_OTLP_ENDPOINT`, que o Aspire já preenche:

```csharp
services.AddSingleton<IMetricasDePedidos, MetricasDePedidos>();
services.AddOpenTelemetry()
    .ConfigureResource(recurso => recurso.AddService("Loja.Api"))
    .WithTracing(rastros => rastros
        .AddSource(Telemetria.Nome)
        .AddAspNetCoreInstrumentation()
        .AddHttpClientInstrumentation())
    .WithMetrics(metricas => metricas
        .AddMeter(Telemetria.Nome)
        .AddAspNetCoreInstrumentation()
        .AddHttpClientInstrumentation()
        .AddRuntimeInstrumentation())
    .WithLogging()
    .UseOtlpExporter();
```

O teste da métrica lê o que foi medido, sem coletor de verdade (`Microsoft.Extensions.Diagnostics.Testing`):

```csharp
using System.Diagnostics.Metrics;
using Microsoft.Extensions.Diagnostics.Metrics.Testing;
using Loja.Infrastructure.Observabilidade;

namespace Loja.Infrastructure.Tests.Observabilidade;

public sealed class MetricasDePedidosTests
{
    [Fact]
    public void PedidoAprovado_ContaComOCanal()
    {
        using var servicos = new ServiceCollection().AddMetrics().BuildServiceProvider();
        var fabrica = servicos.GetRequiredService<IMeterFactory>();
        using var coletor = new MetricCollector<long>(fabrica, Telemetria.Nome, "loja.pedidos.aprovados");
        var metricas = new MetricasDePedidos(fabrica);

        metricas.PedidoAprovado("site", TimeSpan.FromMilliseconds(120));

        var medicao = Assert.Single(coletor.GetMeasurementSnapshot());
        Assert.Equal(1, medicao.Value);
        Assert.Equal("site", medicao.Tags["loja.pedido.canal"]);
    }
}
```

Nome de instrumento em minúsculas, com pontos (`loja.pedidos.aprovados`); unidade UCUM (`s`, `By`, `{pedido}`); duração em segundos, `double` (Microsoft). Tag de métrica com poucos valores: abaixo de umas 1000 combinações por instrumento é seguro, e no histograma de 10 a 100 vezes menos (Microsoft) — nunca id de pedido, usuário ou URL crua (esses vão no traço). O ASP.NET Core já mede a requisição (`http.server.request.duration`), o limitador (`aspnetcore.rate_limiting.*`), o Kestrel e as exceções: não duplique.

Não faça: `new ActivitySource`/`new Meter` em handler, em serviço com escopo ou dentro de método (vaza — provado); `atividade.SetTag` sem `?.` (sem ouvinte, `StartActivity` devolve `null` — provado); pacote do OpenTelemetry na aplicação ou no domínio (só o host conhece o SDK); tag de métrica com id, e-mail ou URL; log com interpolação (`$"..."`) no caminho quente.

## api-aot

Native AOT (Microsoft, *ASP.NET Core support for Native AOT*): binário nativo, subida rápida e menos memória, ao preço de não ter reflexão em tempo de execução. Só API mínima (MVC, Blazor Server e sessão não são suportados; SignalR, em parte). JSON só pelo gerador: todo tipo de corpo e de resposta vai num `JsonSerializerContext` registrado. O analisador do build pega o `JsonSerializer` chamado direto (IL2026/IL3050), mas **não** pega o endpoint que devolve um tipo fora do contexto — e esse tipo derrubou todos os endpoints do binário com `500`, inclusive os certos (provado). Quem pega é o teste de integração rodando sem reflexão.

```csharp
using Loja.Api;
using Loja.Api.Pedidos;
using Microsoft.AspNetCore.Authorization;

var builder = WebApplication.CreateSlimBuilder(args);
builder.Services.ConfigureHttpJsonOptions(opcoes =>
    opcoes.SerializerOptions.TypeInfoResolverChain.Insert(0, LojaJsonContext.Default));
builder.Services.AddAuthentication().AddJwtBearer();
builder.Services.AddAuthorizationBuilder()
    .SetFallbackPolicy(new AuthorizationPolicyBuilder().RequireAuthenticatedUser().Build());
builder.Services.AddHttpContextAccessor()
    .AddScoped<IUsuarioAtual, UsuarioAtual>()
    .AddScoped<IPedidosDoUsuario, PedidosDoUsuario>();
var app = builder.Build();
app.MapPedidos();
app.Run();
```

```csharp
using System.Text.Json.Serialization;

namespace Loja.Api;

[JsonSerializable(typeof(PedidoDto))]
[JsonSerializable(typeof(CriarPedidoRequest))]
internal sealed partial class LojaJsonContext : JsonSerializerContext
{
}
```

```csharp
namespace Loja.Api.Pedidos;

public static class PedidosEndpoints
{
    public static RouteGroupBuilder MapPedidos(this IEndpointRouteBuilder app)
    {
        var grupo = app.MapGroup("/api/pedidos").RequireAuthorization();
        grupo.MapGet("/{id:guid}", ObterAsync);
        grupo.MapPost("/", CriarAsync);
        return grupo;
    }

    private static async Task<Results<Ok<PedidoDto>, NotFound>> ObterAsync(
        Guid id, IPedidosDoUsuario pedidos, CancellationToken cancellationToken) =>
        await pedidos.ObterAsync(id, cancellationToken) is { } pedido ? TypedResults.Ok(pedido) : TypedResults.NotFound();

    private static async Task<Created<PedidoDto>> CriarAsync(
        CriarPedidoRequest corpo, IPedidosDoUsuario pedidos, CancellationToken cancellationToken)
    {
        var pedido = await pedidos.CriarAsync(corpo, cancellationToken);
        return TypedResults.Created($"/api/pedidos/{pedido.Id}", pedido);
    }
}
```

Projeto da API e projeto de teste:

```xml
<PropertyGroup>
  <PublishAot>true</PublishAot>
</PropertyGroup>
```

```xml
<PropertyGroup>
  <JsonSerializerIsReflectionEnabledByDefault>false</JsonSerializerIsReflectionEnabledByDefault>
</PropertyGroup>
```

O dono do pedido vem do token, dentro de `IPedidosDoUsuario` (seção autorizacao): `CriarPedidoRequest` não tem `ClienteId`. O `PublishAot` liga o analisador já no build e no editor, e grava no app a mesma chave que desliga a reflexão do JSON. Sem ela no projeto de teste, o `WebApplicationFactory` roda com reflexão, e o teste passa enquanto o binário falha (provado). Sem aviso de AOT no publish, o binário se comporta como o app compilado sob demanda (Microsoft): aviso se conserta, não se suprime. O `CreateSlimBuilder` não traz HTTPS nem HTTP/3 no Kestrel, nem as restrições de rota `regex` e `alpha`. O modelo `webapiaot` também liga o `InvariantGlobalization`, que desliga as culturas: a moeda sai `¤1,234.50` e `new CultureInfo("pt-BR")` lança `CultureNotFoundException` (provado); só ligue se nada formata data, número ou moeda por cultura. No Linux, o publish precisa do `clang`.

Não faça: tipo de corpo ou resposta fora do `JsonSerializerContext`; `JsonSerializer.Serialize(objeto)` sem o `JsonTypeInfo`; teste de integração padrão como prova de AOT; controller/MVC, `Assembly.Load`, `Reflection.Emit` ou biblioteca que varre assembly em tempo de execução; `UnconditionalSuppressMessage` para calar aviso de AOT sem prova.

## autorizacao

Regra de acesso por recurso num handler de autorização, não espalhada em `if` no controller.

```csharp
namespace Loja.Api.Autorizacao;

public sealed class DonoDoPedidoRequirement : IAuthorizationRequirement
{
}
```

```csharp
namespace Loja.Api.Autorizacao;

public sealed class DonoDoPedidoHandler : AuthorizationHandler<DonoDoPedidoRequirement, Pedido>
{
    protected override Task HandleRequirementAsync(
        AuthorizationHandlerContext context, DonoDoPedidoRequirement requirement, Pedido pedido)
    {
        if (context.User.FindFirstValue(ClaimTypes.NameIdentifier) == pedido.ClienteId.ToString())
        {
            context.Succeed(requirement);
        }

        return Task.CompletedTask;
    }
}
```

Na leitura, o dono entra na própria consulta: "não existe" e "não é seu" dão a mesma resposta, `404`, sem confirmar que o id existe (OWASP API1).

```csharp
namespace Loja.Infrastructure.Pedidos;

public sealed class PedidosDoUsuario(LojaDbContext contexto, IUsuarioAtual usuario) : IPedidosDoUsuario
{
    public Task<PedidoDto?> ObterAsync(Guid pedidoId, CancellationToken cancellationToken) =>
        contexto.Pedidos
            .AsNoTracking()
            .Where(pedido => pedido.Id == pedidoId && pedido.ClienteId == usuario.Id)
            .Select(pedido => new PedidoDto(pedido.Id, pedido.Status.ToString(), pedido.Itens.Count))
            .FirstOrDefaultAsync(cancellationToken);
}
```

Todo endpoint que recebe id tem o teste do intruso: o usuário B pede o recurso do usuário A e recebe `404`. Id difícil de adivinhar (`Guid`) não substitui a conferência: ele vaza em link, log e tela compartilhada.

Não faça: buscar só pelo id que veio na rota; `if` de dono do recurso no controller ou no handler; papel comparado por string espalhada (use política com nome); confiar no id que vem no corpo da requisição em vez da claim.

## autorizacao-padrao

O host nasce fechado: a política padrão exige login em tudo, e cada porta pública declara `AllowAnonymous` e entra numa lista que um teste confere (OWASP A01 e API5; Microsoft, *Require authenticated users*). Sem ela, esquecer um `[Authorize]` publica o endpoint e ninguém percebe.

```csharp
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.IdentityModel.Tokens;

namespace Loja.Api.Infraestrutura;

public static class AutorizacaoPadrao
{
    public const string AprovarPedido = "aprovar-pedido";
    public const string GerenciarCatalogo = "gerenciar-catalogo";

    public static IServiceCollection AddAutorizacaoPadrao(this IServiceCollection services, IConfiguration configuration)
    {
        services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme).AddJwtBearer(opcoes =>
        {
            opcoes.Authority = configuration["Autenticacao:Emissor"];
            opcoes.Audience = configuration["Autenticacao:Audiencia"];
            opcoes.TokenValidationParameters.ValidAlgorithms = [SecurityAlgorithms.RsaSha256];
        });
        services.AddAuthorizationBuilder()
            .SetFallbackPolicy(new AuthorizationPolicyBuilder().RequireAuthenticatedUser().Build())
            .AddPolicy(AprovarPedido, politica => politica.RequireAuthenticatedUser().RequireRole("gerente"))
            .AddPolicy(GerenciarCatalogo, politica => politica.RequireAuthenticatedUser().RequireRole("catalogo"));
        return services;
    }
}
```

O teste que impede porta esquecida (uma linha nova na lista é decisão, com motivo na revisão):

```csharp
using Microsoft.AspNetCore.Routing;

namespace Loja.Api.Tests;

public sealed class PortasPublicasTests(WebApplicationFactory<Program> fabrica) : IClassFixture<WebApplicationFactory<Program>>
{
    private static readonly string[] Publicas = ["HTTP: GET /api/catalogo/produtos/{id:guid} => ObterAsync"];

    [Fact]
    public async Task SoAListaRespondeSemLogin()
    {
        var politica = await fabrica.Services.GetRequiredService<IAuthorizationPolicyProvider>().GetFallbackPolicyAsync();
        var semLogin = fabrica.Services.GetRequiredService<EndpointDataSource>().Endpoints
            .Where(porta => porta.Metadata.GetMetadata<IAllowAnonymous>() is not null)
            .Select(porta => porta.DisplayName);

        Assert.NotNull(politica);
        Assert.Equivalent(Publicas, semLogin, strict: true);
    }
}
```

A chave de assinatura vem do provedor, pelo `Authority`; assinatura, emissor, público e validade já são conferidos por padrão, basta não desligar. A política com nome não herda a padrão: cada uma repete `RequireAuthenticatedUser()`. Com a política padrão ligada, rota que não existe e arquivo servido depois da autorização também respondem `401` (provado): `UseStaticFiles` fica antes. Entre serviços também há login (token de cliente ou papel IAM); a rede fechada é a segunda camada. Pacote: `Microsoft.AspNetCore.Authentication.JwtBearer`.

Não faça: `[AllowAnonymous]` na classe (vence qualquer `[Authorize]` de dentro: ASP0026); ler quem é o usuário de cabeçalho (`X-User-Id`) ou do corpo; `ValidateAudience`, `ValidateLifetime` ou `RequireSignedTokens` em `false`; chave simétrica fixa no código; `catch` da verificação que devolve `true` (na dúvida, nega); OpenAPI, painel de jobs ou diagnóstico publicados sem política.

## sessao-no-navegador

Quando o navegador guarda a sessão, ela vai num cookie que o JavaScript não lê, e toda escrita confere o token antifalsificação (OWASP *Session Management* e *CSRF Prevention*). Token em `localStorage` sai no primeiro XSS.

```csharp
services.AddAuthentication(CookieAuthenticationDefaults.AuthenticationScheme).AddCookie(opcoes =>
{
    opcoes.Cookie.Name = "__Host-loja";
    opcoes.Cookie.HttpOnly = true;
    opcoes.Cookie.SecurePolicy = CookieSecurePolicy.Always;
    opcoes.Cookie.SameSite = SameSiteMode.Lax;
    opcoes.ExpireTimeSpan = TimeSpan.FromMinutes(30);
});
services.AddAntiforgery(opcoes => opcoes.HeaderName = "X-XSRF-TOKEN");
```

```csharp
using Microsoft.AspNetCore.Antiforgery;

namespace Loja.Api.Infraestrutura;

public sealed class AntiforgeryFiltro(IAntiforgery antiforgery) : IEndpointFilter
{
    public async ValueTask<object?> InvokeAsync(EndpointFilterInvocationContext context, EndpointFilterDelegate next) =>
        await antiforgery.IsRequestValidAsync(context.HttpContext)
            ? await next(context)
            : TypedResults.Problem("Recarregue a página e tente de novo.", statusCode: StatusCodes.Status400BadRequest);
}
```

```csharp
using Microsoft.AspNetCore.Antiforgery;

namespace Loja.Api.Sessao;

public static class SessaoEndpoints
{
    public static RouteHandlerBuilder MapTokenAntifalsificacao(this IEndpointRouteBuilder app) =>
        app.MapGet("/api/sessao/token", Emitir).RequireAuthorization();

    private static NoContent Emitir(IAntiforgery antiforgery, HttpContext contexto)
    {
        var token = antiforgery.GetAndStoreTokens(contexto).RequestToken!;
        contexto.Response.Cookies.Append("XSRF-TOKEN", token, new CookieOptions { Secure = true, SameSite = SameSiteMode.Strict });
        return TypedResults.NoContent();
    }
}
```

O filtro vai no grupo inteiro (`grupo.AddEndpointFilter<AntiforgeryFiltro>()`): `GET`, `HEAD`, `OPTIONS` e `TRACE` passam sem token. O Angular lê o cookie `XSRF-TOKEN` e devolve o cabeçalho `X-XSRF-TOKEN` sozinho nas escritas para o mesmo domínio. O prefixo `__Host-` faz o navegador recusar o cookie sem `Secure`, com `Domain` ou fora da raiz. Sem sessão, endpoint com `TypedResults` ou `[ApiController]` responde `401` no .NET 10; antes dele, e no endpoint que devolve texto solto, sai `302` para a tela de login (provado): trate em `opcoes.Events.OnRedirectToLogin`. API que só aceita `Authorization: Bearer` não precisa de antiforgery: o navegador não manda esse cabeçalho sozinho.

Não faça: token de acesso ou de renovação em `localStorage`/`sessionStorage`; `SameSite=None` sem outro site que precise do cookie; escrita por `GET` (o antiforgery não confere); `Domain` amplo no cookie (o subdomínio esquecido passa a lê-lo).

## cabecalhos-de-seguranca

Regras que o navegador faz valer (W3C: *Content Security Policy*, *Referrer Policy*, *Permissions Policy*), num lugar só. A API não serve página, então nega tudo; o host da página libera só o que ela usa.

```csharp
namespace Loja.Api.Infraestrutura;

public static class CabecalhosDeSeguranca
{
    public static IApplicationBuilder UseCabecalhosDeSeguranca(this IApplicationBuilder app) =>
        app.Use(async (contexto, proximo) =>
        {
            contexto.Response.OnStarting(() =>
            {
                var cabecalhos = contexto.Response.Headers;
                cabecalhos.ContentSecurityPolicy = "default-src 'none'; frame-ancestors 'none'";
                cabecalhos.XContentTypeOptions = "nosniff";
                cabecalhos["Referrer-Policy"] = "no-referrer";
                cabecalhos["Permissions-Policy"] = "camera=(), geolocation=(), microphone=()";
                return Task.CompletedTask;
            });
            await proximo(contexto);
        });
}
```

O `OnStarting` é de propósito: o `UseExceptionHandler` limpa os cabeçalhos já escritos, e a resposta de erro sairia sem proteção (provado).

O front (nginx na frente do Angular):

```nginx
server {
    listen 8080;
    server_tokens off;
    root /usr/share/nginx/html;

    add_header Content-Security-Policy "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'" always;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    add_header Permissions-Policy "camera=(), geolocation=(), microphone=()" always;

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

Um `add_header` dentro de um `location` apaga todos os de cima naquele caminho (nginx): repita o bloco ou use `include`. Estreie com `Content-Security-Policy-Report-Only` e leia o console antes de valer. O `unsafe-inline` é só para estilo (o Angular injeta a folha de cada componente); com `ngCspNonce` ele sai. Limpo o relatório, acrescente `require-trusted-types-for 'script'; trusted-types angular`. HTML de verdade vindo de fora passa por sanitizador: `HtmlSanitizer` no .NET, `DOMPurify` no navegador.

Não faça: `unsafe-inline` ou `unsafe-eval` em `script-src`; `bypassSecurityTrust*`, `[innerHTML]` ou `Html.Raw` com texto de fora; `AllowAnyOrigin`, ou `SetIsOriginAllowed(_ => true)` com credencial, no CORS; script de outro domínio sem `integrity` e versão fixa; `X-XSS-Protection` (abandonado).

## template-seguro

Template é código do projeto: escolhido por uma chave de lista fechada, compilado no build, e o que vem de fora entra só como dado, já escapado (OWASP *Server-Side Template Injection*; CWE-1336). O `HtmlRenderer` renderiza componente Razor fora de requisição, sem motor de texto em tempo de execução.

```razor
@namespace Loja.Infrastructure.Recibos
@using System.Globalization
@using Microsoft.AspNetCore.Components

<h1>Recibo @Dados.Numero</h1>
<p>Recebemos de @Dados.Cliente o valor de @Dados.Valor.ToString("C", CultureInfo.GetCultureInfo("pt-BR")).</p>

@code {
    [Parameter, EditorRequired]
    public required DadosDoRecibo Dados { get; set; }
}
```

```csharp
using Microsoft.AspNetCore.Components;
using Microsoft.AspNetCore.Components.Web;

namespace Loja.Infrastructure.Recibos;

public sealed class RenderizadorDeRecibo(HtmlRenderer renderizador) : IRenderizadorDeRecibo
{
    private static readonly Dictionary<ModeloDeRecibo, Type> Modelos = new()
    {
        [ModeloDeRecibo.Pagamento] = typeof(ReciboDePagamento),
    };

    public Task<string> RenderizarAsync(ModeloDeRecibo modelo, DadosDoRecibo dados) =>
        renderizador.Dispatcher.InvokeAsync(async () =>
        {
            var parametros = ParameterView.FromDictionary(new Dictionary<string, object?> { ["Dados"] = dados });
            var pagina = await renderizador.RenderComponentAsync(Modelos[modelo], parametros);
            return pagina.ToHtmlString();
        });
}
```

Registro: `services.AddScoped<HtmlRenderer>();`. Quando o negócio precisa editar o texto, troque o motor por campos de lista fechada: o texto guardado não executa nada.

```csharp
using System.Text.Encodings.Web;
using System.Text.RegularExpressions;

namespace Loja.Application.Recibos;

public static partial class TextoComCampos
{
    public static string Preencher(string texto, IReadOnlyDictionary<string, string> campos) =>
        Campo().Replace(texto, achado => campos.TryGetValue(achado.Groups[1].Value, out var valor)
            ? HtmlEncoder.Default.Encode(valor)
            : throw new RegraDeNegocioException($"Campo desconhecido no texto: {achado.Groups[1].Value}"));

    [GeneratedRegex(@"\{\{(\w{1,40})\}\}", RegexOptions.CultureInvariant, matchTimeoutMilliseconds: 200)]
    private static partial Regex Campo();
}
```

Quem edita tem papel próprio, a mudança fica registrada (quem, quando, o texto antes) e o HTML salvo passa pelo `HtmlSanitizer`. Virar PDF é outra porta: o motor que converte HTML busca imagem e arquivo por conta própria, então bloqueie rede e `file:` e rode num processo sem credencial.

Não faça: `Template.Parse(textoDaRequisicao)`, `RunCompile` ou `RazorEngine` com texto que veio de fora ou do banco; nome do template montado com valor da requisição; passar entidade ou serviço ao template (passe um DTO só com o que ele mostra); rota de prévia aberta (`/preview`, `/render`), mesmo em homologação; destinatário e assunto de e-mail vindos do corpo.

## comando-seguro

Primeiro, uma biblioteca no lugar do comando. Sem alternativa: executável fixo, sem shell, cada argumento num item da lista, prazo e fim garantido (OWASP *OS Command Injection Defense*; CWE-78 e CWE-88).

```csharp
using System.Diagnostics;

namespace Loja.Infrastructure.Comprovantes;

public sealed class LeitorDePdf(IOptions<LeitorDePdfOptions> opcoes) : ILeitorDePdf
{
    private static readonly TimeSpan Prazo = TimeSpan.FromSeconds(20);

    public async Task<string> ExtrairTextoAsync(string caminho, CancellationToken cancellationToken)
    {
        var inicio = new ProcessStartInfo(opcoes.Value.Executavel, ["-enc", "UTF-8", "--", caminho, "-"]) { RedirectStandardOutput = true };
        using var limite = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        limite.CancelAfter(Prazo);
        using var processo = Process.Start(inicio) ?? throw new InvalidOperationException("O leitor de PDF não iniciou.");
        try
        {
            var texto = await processo.StandardOutput.ReadToEndAsync(limite.Token);
            await processo.WaitForExitAsync(limite.Token);
            return processo.ExitCode == 0 ? texto : throw new RegraDeNegocioException("O PDF não pôde ser lido.");
        }
        catch (OperationCanceledException)
        {
            processo.Kill(entireProcessTree: true);
            throw;
        }
    }
}
```

O `--` encerra as opções: um arquivo chamado `-opw` continua sendo arquivo (provado com o `pdftotext`). `UseShellExecute` já é `false` no .NET atual; no .NET Framework, declare. O executável vem da configuração, com caminho completo.

Não faça: `cmd /c`, `bash -c` ou `powershell -Command` com valor dentro; `Arguments` com texto interpolado; extensão ou opção escolhida pelo cliente sem lista fechada; processo sem prazo (um arquivo malicioso prende o servidor).

## arquivo-seguro

O servidor escolhe o nome, reconhece o tipo pelos primeiros bytes, limita o tamanho e guarda fora da pasta pública (OWASP *File Upload*; CWE-434 e CWE-22). Depois disso, o cliente só conhece o id.

```csharp
namespace Loja.Application.Comprovantes;

public static class TipoDeArquivo
{
    private static readonly (string Extensao, byte[] Assinatura)[] Aceitos =
    [
        (".pdf", "%PDF-"u8.ToArray()),
        (".png", [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]),
        (".jpg", [0xFF, 0xD8, 0xFF]),
    ];

    public static async Task<string?> ReconhecerAsync(Stream conteudo, CancellationToken cancellationToken)
    {
        var inicio = new byte[8];
        var lidos = await conteudo.ReadAtLeastAsync(inicio, inicio.Length, throwOnEndOfStream: false, cancellationToken);
        conteudo.Position = 0;
        return Array.Find(Aceitos, tipo => inicio.AsSpan(0, lidos).StartsWith(tipo.Assinatura)).Extensao;
    }
}
```

```csharp
namespace Loja.Infrastructure.Comprovantes;

public sealed class ArmazenamentoDeComprovantes(IOptions<ArmazenamentoOptions> opcoes) : IArmazenamentoDeComprovantes
{
    private readonly string _pasta = Path.GetFullPath(opcoes.Value.Pasta);

    public async Task<string> GuardarAsync(Stream conteudo, string extensao, CancellationToken cancellationToken)
    {
        var nome = $"{Guid.CreateVersion7():N}{extensao}";
        await using var destino = new FileStream(CaminhoDe(nome), FileMode.CreateNew, FileAccess.Write);
        await conteudo.CopyToAsync(destino, cancellationToken);
        return nome;
    }

    public Stream Abrir(string nome) => File.OpenRead(CaminhoDe(nome));

    private string CaminhoDe(string nome)
    {
        var caminho = Path.GetFullPath(nome, _pasta);
        return caminho.StartsWith(_pasta + Path.DirectorySeparatorChar, StringComparison.Ordinal)
            ? caminho
            : throw new RegraDeNegocioException("Arquivo inválido.");
    }
}
```

No endpoint: `IFormFile`, `[RequestSizeLimit(5 * 1024 * 1024)]` (o padrão do Kestrel aceita 30 MB) e a mesma autorização do dono do pedido, para enviar e para baixar. O download sai com `TypedResults.File(conteudo, "application/octet-stream", "comprovante.pdf")`: vira anexo, não página. Na AWS, o arquivo vai para bucket com bloqueio público, e o link é assinado e curto. `ZipFile.ExtractToDirectory` já recusa caminho que sai da pasta; num laço próprio, confira cada item como o `CaminhoDe` e limite a soma descompactada. Arquivo que outra pessoa vai abrir passa por antivírus.

Não faça: `arquivo.FileName` no caminho (guarde só para mostrar); confiar no `ContentType` do cliente; `Path.Combine(pasta, nome)` sem conferir o resultado (caminho absoluto descarta a pasta); guardar em `wwwroot`; aceitar `.svg`, `.html` ou `.xml` como imagem.

## http-de-saida

Quando a URL, o host ou o começo dela vem de fora, quem está na internet passa a usar o seu servidor para chegar à rede interna e à credencial da máquina em `169.254.169.254` (OWASP *SSRF Prevention*; CWE-918). A primeira escolha é não aceitar URL: receba um id e monte o caminho sobre um endereço fixo.

```csharp
namespace Loja.Infrastructure.Transportadoras;

public sealed class RastreioClient(HttpClient http) : IRastreioClient
{
    public Task<RastreioDto?> ObterAsync(string codigo, CancellationToken cancellationToken) =>
        http.GetFromJsonAsync<RastreioDto>($"rastreios/{Uri.EscapeDataString(codigo)}", cancellationToken);
}
```

Quando o cliente precisa informar a URL (webhook, imagem por link), o bloqueio é na conexão, depois do DNS. A biblioteca da Microsoft faz isso (`Microsoft.Security.AntiSSRF`, licença MIT, .NET 8+ e .NET Framework):

```csharp
using Microsoft.Security.AntiSSRF;

namespace Loja.Infrastructure.Http;

public static class ClienteParaUrlDeFora
{
    public const string Nome = "url-de-fora";

    public static IServiceCollection AddClienteParaUrlDeFora(this IServiceCollection services)
    {
        services.AddHttpClient(Nome, http => http.Timeout = TimeSpan.FromSeconds(10))
            .ConfigurePrimaryHttpMessageHandler(() =>
            {
                var bloqueio = new AntiSSRFPolicy(PolicyConfigOptions.ExternalOnlyLatest).GetHandler();
                bloqueio.AllowAutoRedirect = false;
                return bloqueio;
            });
        return services;
    }
}
```

Provado com `127.0.0.1`, `localhost`, `10.0.0.1`, `169.254.169.254` e `[::ffff:127.0.0.1]`: todos recusados antes de sair um byte. Só `https` passa. Domínio conhecido: `URIValidator.InDomain(url, "parceiro.com.br")` antes da chamada. Na AWS, exija IMDSv2 com salto 1 e feche a saída no security group.

Não faça: conferir a URL com `Contains`, `StartsWith` sem a barra final (`https://api.loja.com.atacante.net`) ou expressão regular; resolver o DNS, conferir o IP e depois chamar pelo nome (o DNS muda entre as duas); `BaseAddress` fixo achando que segura (uma URL absoluta o substitui); devolver ao cliente o corpo ou o erro da chamada; `ServerCertificateCustomValidationCallback` que aceita tudo.

## webhook-assinado

Porta aberta por necessidade: quem chama prova quem é pela assinatura do corpo cru, com carimbo de tempo, e o id do evento impede repetição (OWASP *Webhook Security*; formato do *Standard Webhooks*, usado também por provedores prontos). A porta só confere, guarda e responde. O aviso não é prova de pagamento: quem confirma é a consulta ao provedor, depois (seção caixa-de-avisos). Banco que exige certificado (Pix): seção webhook-pix.

```csharp
using System.Globalization;
using System.Security.Cryptography;
using System.Text;

namespace Loja.Api.Webhooks;

public sealed class AssinaturaDeWebhook(IOptions<WebhookOptions> opcoes, TimeProvider relogio)
{
    private static readonly TimeSpan Tolerancia = TimeSpan.FromMinutes(5);

    public string? MotivoDaRecusa(IHeaderDictionary cabecalhos, ReadOnlySpan<byte> corpo)
    {
        var (id, carimbo) = (cabecalhos["webhook-id"].ToString(), cabecalhos["webhook-timestamp"].ToString());
        if (id.Length == 0 || !long.TryParse(carimbo, CultureInfo.InvariantCulture, out var segundos))
        {
            return "sem identificação";
        }

        if (!Recente(segundos))
        {
            return "fora do prazo";
        }

        var recebidas = cabecalhos["webhook-signature"].ToString().Split(' ');
        foreach (var segredo in opcoes.Value.Segredos)
        {
            var esperada = Encoding.ASCII.GetBytes(Assinar(segredo, id, carimbo, corpo));
            if (recebidas.Any(recebida => CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(recebida), esperada)))
            {
                return null;
            }
        }

        return "assinatura diferente";
    }

    public static string Assinar(string segredo, string id, string carimbo, ReadOnlySpan<byte> corpo)
    {
        using var hmac = IncrementalHash.CreateHMAC(HashAlgorithmName.SHA256, Convert.FromBase64String(segredo));
        hmac.AppendData(Encoding.UTF8.GetBytes($"{id}.{carimbo}."));
        hmac.AppendData(corpo);
        return "v1," + Convert.ToBase64String(hmac.GetHashAndReset());
    }

    private bool Recente(long segundos)
    {
        var agora = relogio.GetUtcNow().ToUnixTimeSeconds();
        return segundos >= agora - Tolerancia.TotalSeconds && segundos <= agora + Tolerancia.TotalSeconds;
    }
}
```

```csharp
using System.Text.Json;

namespace Loja.Api.Webhooks;

public static partial class PagamentosWebhook
{
    private const int TamanhoMaximo = 64 * 1024;

    public static RouteHandlerBuilder MapPagamentosWebhook(this IEndpointRouteBuilder app) =>
        app.MapPost("/webhooks/pagamentos", ReceberAsync)
            .AllowAnonymous()
            .RequireRateLimiting(LimiteDeTaxa.PorUsuario)
            .WithMetadata(new RequestSizeLimitAttribute(TamanhoMaximo));

    private static async Task<Results<Ok, BadRequest, UnauthorizedHttpResult>> ReceberAsync(
        HttpRequest requisicao, AssinaturaDeWebhook assinatura, ICaixaDeAvisos caixa, ILogger<AssinaturaDeWebhook> logger,
        CancellationToken cancellationToken)
    {
        using var corpo = new MemoryStream();
        await requisicao.Body.CopyToAsync(corpo, cancellationToken);
        var bruto = corpo.GetBuffer().AsMemory(0, (int)corpo.Length);
        if (assinatura.MotivoDaRecusa(requisicao.Headers, bruto.Span) is { } motivo)
        {
            AvisoRecusado(logger, motivo);
            return TypedResults.Unauthorized();
        }

        if (PagamentoDo(bruto.Span) is not { Length: > 0 } pagamentoId)
        {
            return TypedResults.BadRequest();
        }

        await caixa.GuardarAsync(requisicao.Headers["webhook-id"].ToString(), pagamentoId, cancellationToken);
        return TypedResults.Ok();
    }

    private static string? PagamentoDo(ReadOnlySpan<byte> corpo)
    {
        try
        {
            return JsonSerializer.Deserialize<AvisoDePagamento>(corpo, JsonSerializerOptions.Web)?.Data?.Id;
        }
        catch (JsonException)
        {
            return null;
        }
    }

    [LoggerMessage(Level = LogLevel.Warning, Message = "Webhook de pagamento recusado: {Motivo}")]
    private static partial void AvisoRecusado(ILogger logger, string motivo);
}
```

```csharp
namespace Loja.Api.Webhooks;

public sealed record AvisoDePagamento(string Type, DadosDoAviso? Data);
```

```csharp
namespace Loja.Api.Webhooks;

public sealed record DadosDoAviso(string? Id);
```

Quem chama recebe `401` sem saber por quê; o motivo fica no log interno, e um salto de recusas é alerta. Corpo assinado que não se lê é `400`, outro método é `405`, corpo grande é `413`. Repetido responde `200` como o primeiro, porque já está guardado: qualquer outra resposta faria o provedor insistir. `Segredos` é uma lista por causa da troca de chave: na troca planejada entram a nova e a velha até o provedor virar; em suspeita de vazamento, só a nova, na hora. Um segredo por provedor e por ambiente (seção segredos). O provedor tem formato próprio (Stripe, GitHub)? Use a biblioteca dele, e saiba o que ele assina: o GitHub assina só o corpo, sem carimbo, e ali quem segura a repetição é o id guardado.

Os testes que provam a porta são os que ela recusa:

```csharp
using System.Text;

namespace Loja.Api.Tests;

public sealed class PagamentosWebhookTests(ApiDeTeste api) : IClassFixture<ApiDeTeste>
{
    private const string Corpo = """{"type":"payment.succeeded","data":{"id":"pag_1"}}""";
    private const string Alterado = """{"type":"payment.succeeded","data":{"id":"pag_2"}}""";

    [Theory]
    [InlineData(0, Corpo, HttpStatusCode.OK)]
    [InlineData(0, Alterado, HttpStatusCode.Unauthorized)]
    [InlineData(-360, Corpo, HttpStatusCode.Unauthorized)]
    [InlineData(360, Corpo, HttpStatusCode.Unauthorized)]
    public async Task Aviso_SoEntraAssinadoENoPrazo(int segundos, string enviado, HttpStatusCode esperado)
    {
        using var aviso = Assinado(segundos, enviado);

        var resposta = await api.CreateClient().SendAsync(aviso, TestContext.Current.CancellationToken);

        Assert.Equal(esperado, resposta.StatusCode);
        Assert.Empty(await resposta.Content.ReadAsStringAsync(TestContext.Current.CancellationToken));
    }

    [Fact]
    public async Task Aviso_SemAssinatura_Retorna401()
    {
        var resposta = await api.CreateClient().PostAsync("/webhooks/pagamentos", new StringContent(Corpo), TestContext.Current.CancellationToken);

        Assert.Equal(HttpStatusCode.Unauthorized, resposta.StatusCode);
    }

    private static HttpRequestMessage Assinado(int segundos, string enviado)
    {
        var (evento, carimbo) = (Guid.NewGuid().ToString(), DateTimeOffset.UtcNow.AddSeconds(segundos).ToUnixTimeSeconds().ToString());
        return new HttpRequestMessage(HttpMethod.Post, "/webhooks/pagamentos")
        {
            Content = new StringContent(enviado),
            Headers =
            {
                { "webhook-id", evento },
                { "webhook-timestamp", carimbo },
                { "webhook-signature", AssinaturaDeWebhook.Assinar(ApiDeTeste.Segredo, evento, carimbo, Encoding.UTF8.GetBytes(Corpo)) },
            },
        };
    }
}
```

Não faça: ler o corpo como objeto e serializar de novo para conferir (qualquer espaço muda a assinatura); `==` na comparação; confiar só no IP de origem; dizer na resposta o que falhou; processar antes de responder (o provedor desiste de esperar e manda de novo); gravar corpo, segredo ou assinatura no log; segredo na URL.

## caixa-de-avisos

O que todo webhook de dinheiro tem atrás da porta: o aviso é guardado antes da resposta, com chave única; um worker confirma no provedor o que ele diz; o que não se resolve fica à vista; e a conciliação acha o que nunca chegou. A tabela guarda só a referência do pagamento, sem o corpo: dado pessoal que não foi guardado não vaza.

```csharp
namespace Loja.Domain.Avisos;

public sealed class AvisoRecebido
{
    public const int MaximoDeTentativas = 8;

    private AvisoRecebido()
    {
    }

    public long Id { get; private set; }

    public string Chave { get; private set; } = string.Empty;

    public string PagamentoId { get; private set; } = string.Empty;

    public DateTimeOffset RecebidoEm { get; private set; }

    public int Tentativas { get; private set; }

    public DateTimeOffset ProximaTentativaEm { get; private set; }

    public DateTimeOffset? ConcluidoEm { get; private set; }

    public string? UltimoErro { get; private set; }

    public void Encerrar(string? erro, DateTimeOffset agora)
    {
        UltimoErro = erro;
        ConcluidoEm = erro is null ? agora : null;
    }
}
```

```csharp
namespace Loja.Infrastructure.Avisos;

public sealed class AvisoRecebidoConfiguration : IEntityTypeConfiguration<AvisoRecebido>
{
    public void Configure(EntityTypeBuilder<AvisoRecebido> builder)
    {
        builder.ToTable("AvisosRecebidos");
        builder.HasKey(a => a.Id);
        builder.HasIndex(a => a.Chave).IsUnique();
        builder.HasIndex(a => a.ProximaTentativaEm).HasFilter("\"ConcluidoEm\" IS NULL");
        builder.Property(a => a.Chave).HasMaxLength(200);
        builder.Property(a => a.PagamentoId).HasMaxLength(100);
        builder.Property(a => a.UltimoErro).HasMaxLength(200);
    }
}
```

```csharp
namespace Loja.Application.Avisos;

public interface ICaixaDeAvisos
{
    Task<bool> GuardarAsync(string chave, string pagamentoId, CancellationToken cancellationToken);

    Task<IReadOnlyList<long>> ReivindicarAsync(int lote, CancellationToken cancellationToken);

    Task<AvisoRecebido> ObterAsync(long avisoId, CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Infrastructure.Avisos;

public sealed class CaixaDeAvisos(LojaDbContext contexto, TimeProvider relogio) : ICaixaDeAvisos
{
    public async Task<bool> GuardarAsync(string chave, string pagamentoId, CancellationToken cancellationToken) =>
        await contexto.Database.ExecuteSqlAsync($"""
            INSERT INTO "AvisosRecebidos" ("Chave", "PagamentoId", "RecebidoEm", "Tentativas", "ProximaTentativaEm")
            VALUES ({chave}, {pagamentoId}, {relogio.GetUtcNow()}, 0, {relogio.GetUtcNow()})
            ON CONFLICT ("Chave") DO NOTHING
            """, cancellationToken) == 1;

    public async Task<IReadOnlyList<long>> ReivindicarAsync(int lote, CancellationToken cancellationToken) =>
        await contexto.Database.SqlQuery<long>($"""
            UPDATE "AvisosRecebidos"
            SET "Tentativas" = "Tentativas" + 1, "ProximaTentativaEm" = {relogio.GetUtcNow()} + INTERVAL '1 minute' * POWER(2, "Tentativas")
            WHERE "Id" IN (
                SELECT "Id" FROM "AvisosRecebidos"
                WHERE "ConcluidoEm" IS NULL AND "Tentativas" < {AvisoRecebido.MaximoDeTentativas} AND "ProximaTentativaEm" <= {relogio.GetUtcNow()}
                ORDER BY "ProximaTentativaEm"
                LIMIT {lote}
                FOR UPDATE SKIP LOCKED)
            RETURNING "Id" AS "Value"
            """).ToListAsync(cancellationToken);

    public Task<AvisoRecebido> ObterAsync(long avisoId, CancellationToken cancellationToken) =>
        contexto.Set<AvisoRecebido>().SingleAsync(a => a.Id == avisoId, cancellationToken);
}
```

Reivindicar já conta a tentativa e empurra o prazo: se o processo cair no meio, o aviso volta sozinho, e o que derruba o processo toda vez também chega ao limite. O worker é o da seção gerenciador-de-processo, com `ReivindicarAsync(50, …)` no lugar da lista de vencidos e um `ProcessarAvisoCommand` por item, cada um no seu escopo.

```csharp
namespace Loja.Application.Avisos;

public interface IProvedorDePagamento
{
    Task<PagamentoNoProvedor?> ObterAsync(string pagamentoId, CancellationToken cancellationToken);

    IAsyncEnumerable<PagamentoNoProvedor> ListarAsync(DateTimeOffset inicio, DateTimeOffset fim, CancellationToken cancellationToken);
}
```

```csharp
namespace Loja.Application.Avisos;

public sealed record PagamentoNoProvedor(
    string Id, string ChaveDoAviso, string CobrancaId, decimal Valor, decimal Devolvido, string Moeda, string Recebedor, bool Confirmado);
```

```csharp
namespace Loja.Application.Avisos;

public sealed class ProcessarAvisoCommandHandler(
    ICaixaDeAvisos avisos, IProvedorDePagamento provedor, ICobrancaRepository cobrancas, IUnitOfWork unidadeDeTrabalho, TimeProvider relogio)
    : ICommandHandler<ProcessarAvisoCommand, Resultado>
{
    public async Task<Resultado> Handle(ProcessarAvisoCommand comando, CancellationToken cancellationToken)
    {
        var aviso = await avisos.ObterAsync(comando.AvisoId, cancellationToken);
        var resultado = await ConfirmarAsync(aviso.PagamentoId, cancellationToken);
        aviso.Encerrar(resultado.Erro?.Codigo, relogio.GetUtcNow());
        await unidadeDeTrabalho.SalvarAsync(cancellationToken);
        return resultado;
    }

    private async Task<Resultado> ConfirmarAsync(string pagamentoId, CancellationToken cancellationToken)
    {
        if (await provedor.ObterAsync(pagamentoId, cancellationToken) is not { Confirmado: true } pagamento)
        {
            return Resultado.Falha("pagamento.nao-confirmado", "O provedor não confirma este pagamento.");
        }

        if (await cobrancas.ObterAsync(pagamento.CobrancaId, cancellationToken) is not { } cobranca)
        {
            return Resultado.Falha("pagamento.sem-cobranca", "Nenhuma cobrança nossa tem este identificador.");
        }

        if (pagamento.Valor != cobranca.Valor || pagamento.Moeda != cobranca.Moeda || pagamento.Recebedor != cobranca.Recebedor)
        {
            return Resultado.Falha("pagamento.divergente", "Valor, moeda ou recebedor diferente do cobrado.");
        }

        return cobranca.Registrar(pagamento.Id, pagamento.Devolvido, relogio.GetUtcNow())
            ? Resultado.Ok()
            : Resultado.Falha("pagamento.em-dobro", "A cobrança já foi paga por outro pagamento.");
    }
}
```

```csharp
namespace Loja.Domain.Cobrancas;

public sealed class Cobranca : Entidade, IRaizDeAgregado
{
    private Cobranca()
    {
    }

    public Cobranca(string identificador, decimal valor, string moeda, string recebedor)
    {
        Id = Guid.NewGuid();
        (Identificador, Valor, Moeda, Recebedor) = (identificador, valor, moeda, recebedor);
    }

    public string Identificador { get; private set; } = string.Empty;

    public decimal Valor { get; private set; }

    public string Moeda { get; private set; } = string.Empty;

    public string Recebedor { get; private set; } = string.Empty;

    public string? PagamentoId { get; private set; }

    public DateTimeOffset? PagaEm { get; private set; }

    public decimal Devolvido { get; private set; }

    public bool Registrar(string pagamentoId, decimal devolvido, DateTimeOffset agora)
    {
        if (PagamentoId is null)
        {
            (PagamentoId, PagaEm) = (pagamentoId, agora);
            AdicionarEvento(new CobrancaPaga(Id, agora));
        }

        if (PagamentoId == pagamentoId && devolvido > Devolvido)
        {
            Devolvido = devolvido;
            AdicionarEvento(new CobrancaDevolvida(Id, devolvido, agora));
        }

        return PagamentoId == pagamentoId;
    }
}
```

O efeito e o aviso concluído vão no mesmo `SalvarAsync`. `Registrar` recebe o estado que o provedor mostra e só levanta evento do que mudou: repetir não faz nada, e a devolução que chega depois entra pelo mesmo caminho. Um segundo pagamento da mesma cobrança devolve `false`, e alguém devolve o dinheiro. A `Cobranca` tem token de concorrência (seção concorrencia-otimista), porque dois avisos do mesmo pagamento podem rodar juntos. Não há ordem garantida entre avisos: por isso o handler pergunta o estado atual em vez de aplicar o que o aviso conta. Aviso que chega depois de a cobrança vencer também é dinheiro que entrou: registre e decida, não descarte.

A conciliação guarda de novo tudo o que o provedor mostra no período, e o índice único descarta o que já veio. O que sobra nunca tinha chegado:

```csharp
namespace Loja.Application.Avisos;

public sealed class ConciliarPagamentosCommandHandler(ICaixaDeAvisos avisos, IProvedorDePagamento provedor, TimeProvider relogio)
    : ICommandHandler<ConciliarPagamentosCommand, int>
{
    private static readonly TimeSpan Janela = TimeSpan.FromDays(3);

    public async Task<int> Handle(ConciliarPagamentosCommand comando, CancellationToken cancellationToken)
    {
        var (fim, faltavam) = (relogio.GetUtcNow(), 0);
        await foreach (var pagamento in provedor.ListarAsync(fim - Janela, fim, cancellationToken))
        {
            faltavam += await avisos.GuardarAsync(pagamento.ChaveDoAviso, pagamento.Id, cancellationToken) ? 1 : 0;
        }

        return faltavam;
    }
}
```

Rode de hora em hora (seção job). `ChaveDoAviso` é a mesma chave que o webhook usaria; quando a listagem do provedor não a mostra, use uma da conciliação (`$"conciliacao:{id}:{situacao}"`): o aviso roda duas vezes, e o efeito, uma.

A fila de mortos é uma consulta: `ConcluidoEm == null && Tentativas >= AvisoRecebido.MaximoDeTentativas`, com `UltimoErro` dizendo por quê. Ela vira métrica com alerta e nome de quem responde (seção observabilidade), porque cada linha é um pagamento sem baixa. As 8 tentativas cabem em duas horas; para reabrir o aviso, zere `Tentativas`, porque a conciliação não o repete. Guarde os avisos por mais tempo que o provedor insiste em reenviar, e pelo menos o dobro da tolerância da assinatura; a limpeza é um job por `RecebidoEm`.

Provado em PostgreSQL 16: 50 avisos iguais ao mesmo tempo viraram uma linha e um `CobrancaPaga`; 8 workers dividiram 400 avisos sem repetir nenhum; dois avisos do mesmo pagamento processados juntos colidiram em 19 de 20 rodadas, e nenhuma deu baixa duas vezes (quem perdeu voltou depois e terminou); valor ou recebedor diferente não liberou nada.

Não faça: liberar o pedido com o valor que veio no aviso; responder `200` antes de gravar (a queda entre os dois perde o pagamento, e o provedor não reenvia); `if (await avisos.AnyAsync(…))` antes de inserir (seção escrita-atomica); fila em memória; tentar para sempre sem limite nem alerta; conciliação que corrige sozinha a divergência de valor.

## webhook-pix

A API Pix protege o aviso por mTLS: o banco (PSP) prova quem é com um certificado de cliente, e o corpo não vem assinado (especificação da API Pix, Bacen). O PSP cadastra a `webhookUrl` e chama `{webhookUrl}/pix`: cadastre `https://webhook.loja.com.br/webhooks` e exponha só `/webhooks/pix`. Cobrança e recorrência têm avisos próprios, em `/cob`, `/cobv`, `/cobr` e `/rec`. Duas conferências fazem o mTLS valer: a cadeia (quem emitiu) e o titular (é mesmo este banco). Só a primeira aceita qualquer cliente da mesma autoridade.

Na borda, um host só para isso, com uma rota:

```nginx
limit_req_zone $server_name zone=psp:1m rate=50r/s;

server {
    listen 443 ssl;
    server_name webhook.loja.com.br;
    ssl_certificate /etc/nginx/tls/webhook.pem;
    ssl_certificate_key /etc/nginx/tls/webhook.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers ECDHE+AESGCM:ECDHE+CHACHA20;
    ssl_client_certificate /etc/nginx/psp/cadeia.pem;
    ssl_verify_client on;
    ssl_verify_depth 3;

    location = /webhooks/pix {
        limit_except POST { deny all; }
        limit_req zone=psp burst=200 nodelay;
        limit_req_status 429;
        client_max_body_size 256k;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Client-Cert $ssl_client_escaped_cert;
        proxy_pass http://loja-api:8080;
    }

    location / {
        return 404;
    }
}
```

Na aplicação, o certificado que o proxy repassa é conferido de novo, agora com o titular:

```csharp
using System.Security.Cryptography.X509Certificates;
using Microsoft.AspNetCore.Authentication.Certificate;

namespace Loja.Api.Webhooks;

public static class CertificadoDoPsp
{
    public const string Politica = "psp-do-pix";

    public static IServiceCollection AddCertificadoDoPsp(this IServiceCollection services, PspOptions psp)
    {
        services.AddAuthentication().AddCertificate(opcoes =>
        {
            opcoes.ChainTrustValidationMode = X509ChainTrustMode.CustomRootTrust;
            opcoes.CustomTrustStore.ImportFromPem(psp.CadeiaPem);
            opcoes.AdditionalChainCertificates.ImportFromPem(psp.CadeiaPem);
            opcoes.RevocationMode = psp.Revogacao;
            opcoes.Events = new CertificateAuthenticationEvents
            {
                OnCertificateValidated = contexto =>
                {
                    if (!psp.Titulares.Any(titular => contexto.ClientCertificate.MatchesHostname(titular, allowWildcards: false)))
                    {
                        contexto.Fail("Certificado válido, de outro titular.");
                    }

                    return Task.CompletedTask;
                },
            };
        });
        services.AddCertificateForwarding(opcoes =>
        {
            opcoes.CertificateHeader = "X-Client-Cert";
            opcoes.HeaderConverter = pem => X509Certificate2.CreateFromPem(Uri.UnescapeDataString(pem));
        });
        services.AddAuthorizationBuilder().AddPolicy(Politica, politica => politica
            .AddAuthenticationSchemes(CertificateAuthenticationDefaults.AuthenticationScheme)
            .RequireAuthenticatedUser());
        return services;
    }

    public static IApplicationBuilder UseCertificadoDoPsp(this IApplicationBuilder app, PspOptions psp) =>
        app.UseWhen(
            contexto => contexto.Connection.RemoteIpAddress is { } origem && psp.Proxies.Any(rede => rede.Contains(origem)),
            ramo => ramo.UseCertificateForwarding());
}
```

A ordem no pipeline: `app.UseCertificadoDoPsp(psp)`, `app.UseForwardedHeaders()`, …, `app.UseAuthentication()`. O primeiro precisa ver o IP do proxy, que o segundo troca pelo de quem chamou. O segundo é obrigatório aqui: o autenticador ignora o certificado quando a requisição não é HTTPS, e atrás do proxy ela só volta a ser com o `X-Forwarded-Proto` (sem ele, nem o banco entra: `403`).

O cabeçalho leva um certificado, que é público, e não a prova de posse da chave: quem alcança a aplicação sem passar pelo proxy e manda nele o certificado do banco se passa pelo banco. Por isso o proxy sobrescreve o cabeçalho, a aplicação só o lê vindo da rede do proxy (`Proxies`) e a porta dela não fica exposta. No ALB da AWS é o modo `verify`, e o cabeçalho é o `X-Amzn-Mtls-Clientcert-Leaf`; em `passthrough` ele não confere nada. `Uri.UnescapeDataString`, e não `UrlDecode`, que troca `+` por espaço e estraga o certificado que o ALB manda. `Titulares` é uma lista para a troca de certificado do banco: o novo entra antes de o velho sair.

```csharp
namespace Loja.Infrastructure.Pix;

public sealed record PixConsultado(string EndToEndId, string? Txid, string Valor, string? Chave, IReadOnlyList<DevolucaoDoPix>? Devolucoes)
{
    public string ChaveDoAviso => $"{EndToEndId}:{Devolucoes?.Count(d => d.Status != DevolucaoDoPix.EmProcessamento) ?? 0}";
}
```

```csharp
namespace Loja.Infrastructure.Pix;

public sealed record DevolucaoDoPix(string Valor, string Status)
{
    public const string EmProcessamento = "EM_PROCESSAMENTO";

    public const string Devolvida = "DEVOLVIDO";
}
```

O mesmo `endToEndId` chega mais de uma vez: no recebimento e de novo quando cada devolução termina (`DEVOLVIDO` ou `NAO_REALIZADO`, na especificação). Chave única só nele descartaria o aviso da devolução; com o número de devoluções terminadas, a repetição cai e a devolução passa.

```csharp
namespace Loja.Api.Webhooks;

public static class PixWebhook
{
    private const int TamanhoMaximo = 256 * 1024;

    public static RouteHandlerBuilder MapPixWebhook(this IEndpointRouteBuilder app) =>
        app.MapPost("/webhooks/pix", ReceberAsync)
            .RequireAuthorization(CertificadoDoPsp.Politica)
            .WithMetadata(new RequestSizeLimitAttribute(TamanhoMaximo));

    private static async Task<Ok> ReceberAsync(AvisoDePix aviso, ICaixaDeAvisos caixa, CancellationToken cancellationToken)
    {
        foreach (var pix in aviso.Pix ?? [])
        {
            await caixa.GuardarAsync(pix.ChaveDoAviso, pix.EndToEndId, cancellationToken);
        }

        return TypedResults.Ok();
    }
}
```

```csharp
namespace Loja.Api.Webhooks;

public sealed record AvisoDePix(IReadOnlyList<PixConsultado>? Pix);
```

O PSP pode juntar vários Pix numa chamada e espera `200`. Quem confirma é a consulta à API dele, atrás do `IProvedorDePagamento` da seção caixa-de-avisos:

```csharp
using System.Globalization;
using System.Runtime.CompilerServices;

namespace Loja.Infrastructure.Pix;

public sealed class PixDoPsp(HttpClient http) : IProvedorDePagamento
{
    public async Task<PagamentoNoProvedor?> ObterAsync(string pagamentoId, CancellationToken cancellationToken)
    {
        using var resposta = await http.GetAsync($"pix/{Uri.EscapeDataString(pagamentoId)}", cancellationToken);
        if (resposta.StatusCode == HttpStatusCode.NotFound)
        {
            return null;
        }

        resposta.EnsureSuccessStatusCode();
        return Traduzir((await resposta.Content.ReadFromJsonAsync<PixConsultado>(cancellationToken))!);
    }

    public async IAsyncEnumerable<PagamentoNoProvedor> ListarAsync(
        DateTimeOffset inicio, DateTimeOffset fim, [EnumeratorCancellation] CancellationToken cancellationToken)
    {
        var periodo = $"inicio={inicio.UtcDateTime:s}Z&fim={fim.UtcDateTime:s}Z";
        for (var (pagina, paginas) = (0, 1); pagina < paginas; pagina++)
        {
            var lista = (await http.GetFromJsonAsync<PixConsultados>($"pix?{periodo}&paginacao.paginaAtual={pagina}", cancellationToken))!;
            paginas = lista.Parametros.Paginacao.QuantidadeDePaginas;
            foreach (var pix in lista.Pix ?? [])
            {
                yield return Traduzir(pix);
            }
        }
    }

    private static PagamentoNoProvedor Traduzir(PixConsultado pix) => new(
        pix.EndToEndId,
        pix.ChaveDoAviso,
        pix.Txid ?? string.Empty,
        EmReais(pix.Valor),
        pix.Devolucoes?.Where(d => d.Status == DevolucaoDoPix.Devolvida).Sum(d => EmReais(d.Valor)) ?? 0,
        "BRL",
        pix.Chave ?? string.Empty,
        Confirmado: true);

    private static decimal EmReais(string valor) => decimal.Parse(valor, CultureInfo.InvariantCulture);
}
```

O valor vem como texto com ponto (`"110.00"`): lido na cultura pt-BR, vira 11 mil (provado). `chave` é opcional na especificação: se o seu PSP não a manda, quem prova o recebedor é a credencial usada na consulta, uma por conta. Só o Pix com `txid` gera aviso (especificação): o que chega direto na chave aparece só na conciliação, sem cobrança a que se ligar. Se isso é comum no negócio, trate à parte (`txIdPresente` filtra a consulta). O `HttpClient` leva o certificado da empresa e o token OAuth 2.0 (seção cliente-http), e a rede de saída libera só o endereço do PSP.

Os testes negativos, em memória, com uma autoridade criada na hora:

```csharp
using System.Text;

namespace Loja.Api.Tests;

public sealed class PixWebhookTests(ApiDeTeste api) : IClassFixture<ApiDeTeste>
{
    private const string Banco = "webhook.banco.example";

    [Theory]
    [InlineData(Banco, true, StatusCodes.Status200OK)]
    [InlineData("outro-cliente.example", true, StatusCodes.Status403Forbidden)]
    [InlineData(Banco, false, StatusCodes.Status403Forbidden)]
    [InlineData(null, false, StatusCodes.Status403Forbidden)]
    public async Task Aviso_SoEntraComOCertificadoDoBanco(string? titular, bool emitidoPelaAutoridadeDoBanco, int esperado)
    {
        using var certificado = titular is null ? null : api.Emitir(titular, emitidoPelaAutoridadeDoBanco);

        Assert.Equal(esperado, await EnviarAsync("{}", chamada => chamada.Connection.ClientCertificate = certificado));
    }

    [Theory]
    [InlineData("10.0.0.7", StatusCodes.Status200OK)]
    [InlineData("203.0.113.9", StatusCodes.Status403Forbidden)]
    public async Task CertificadoNoCabecalho_SoValeVindoDoProxy(string origem, int esperado)
    {
        using var certificado = api.Emitir(Banco, emitidoPelaAutoridadeDoBanco: true);

        var status = await EnviarAsync("{}", chamada =>
        {
            chamada.Connection.RemoteIpAddress = IPAddress.Parse(origem);
            chamada.Request.Headers["X-Client-Cert"] = Uri.EscapeDataString(certificado.ExportCertificatePem());
        });

        Assert.Equal(esperado, status);
    }

    [Fact]
    public async Task DevolucaoDoMesmoPix_EOutroAviso_ERepetidoNao()
    {
        using var certificado = api.Emitir(Banco, emitidoPelaAutoridadeDoBanco: true);
        const string Recebido = """{"pix":[{"endToEndId":"E1","valor":"110.00"}]}""";
        const string Devolvido = """{"pix":[{"endToEndId":"E1","valor":"110.00","devolucoes":[{"valor":"10.00","status":"DEVOLVIDO"}]}]}""";

        foreach (var corpo in new[] { Recebido, Recebido, Devolvido, Devolvido })
        {
            Assert.Equal(StatusCodes.Status200OK, await EnviarAsync(corpo, chamada => chamada.Connection.ClientCertificate = certificado));
        }

        Assert.Equal(["E1:0", "E1:1"], api.Caixa.Guardados.Keys.Order());
    }

    private async Task<int> EnviarAsync(string corpo, Action<HttpContext> preparar)
    {
        var contexto = await api.Server.SendAsync(
            chamada =>
            {
                var requisicao = chamada.Request;
                (requisicao.Method, requisicao.Scheme, requisicao.Path, requisicao.ContentType) = ("POST", "https", "/webhooks/pix", "application/json");
                requisicao.Body = new MemoryStream(Encoding.UTF8.GetBytes(corpo));
                chamada.Features.Set<IHttpRequestBodyDetectionFeature>(new ComCorpo());
                preparar(chamada);
            },
            TestContext.Current.CancellationToken);
        return contexto.Response.StatusCode;
    }
}
```

```csharp
namespace Loja.Api.Tests;

public sealed class ComCorpo : IHttpRequestBodyDetectionFeature
{
    public bool CanHaveBody => true;
}
```

`Server.SendAsync` põe o certificado e o IP na conexão, o que o `HttpClient` de teste não faz, mas não avisa que há corpo (sem `ComCorpo`, `400`). A autoridade de teste sai de `CertificateRequest`: um certificado raiz com `X509BasicConstraintsExtension` e os de cliente assinados por ela (`raiz.Create`), com o nome em `SubjectAlternativeNameBuilder.AddDnsName` e o uso `1.3.6.1.5.5.7.3.2`.

O que o código não mostra e alguém confere, com data: só esta rota responde no host público; a aplicação não responde sem passar pelo proxy; os certificados (o do banco, o nosso e o da autoridade) têm dono e alerta de vencimento; a rede de saída tem lista; o `GET /webhook/{chave}` do PSP ainda devolve a nossa URL (quem rouba a credencial da API troca o endereço). Para instituição autorizada pelo Bacen, e para quem a atende por contrato, o mTLS do webhook, a guarda de log e o teste de intrusão são exigência de norma: confira a edição vigente com Compliance.

`Revogacao` fica em `Online`, o padrão. Autoridade que não publica lista de revogação, ou rede de saída fechada até ela, recusa todo mundo (`RevocationStatusUnknown`): libere o endereço da lista ou, se ela não existe, `NoCheck` é exceção registrada, com o titular fixado e o prazo do certificado curto. PSP que cadastra sem mTLS (`x-skip-mtls-checking`, na Efí) também é exceção, com risco aceito por escrito: sem certificado e sem assinatura, qualquer um que ache a URL enche a caixa de avisos.

Não faça: aceitar o certificado só porque a cadeia confere; `ServerCertificateCustomValidationCallback` ou `ClientCertificateValidation` que devolve `true`; ler o titular de um cabeçalho que o proxy não sobrescreve; exigir o certificado no servidor e deixar a rota em `AllowAnonymous` sem ninguém olhar para ele; dar baixa pelo `valor` do aviso.

## exportar-planilha

CSV e Excel executam a célula que começa com `=`, `+`, `-` ou `@`: o cadastro com nome `=HYPERLINK(…)` ou `=cmd|…` roda no computador de quem abre o relatório (OWASP *CSV Injection*; ASVS 5.0, 1.2.10). Tab, quebra de linha, nulo e as versões largas (`＝`) no começo dão no mesmo. O conserto é um apóstrofo na frente, só no que é texto. Número continua número, senão a soma da planilha para de funcionar.

```csharp
using System.Buffers;
using CsvHelper;
using CsvHelper.Configuration;
using CsvHelper.TypeConversion;

namespace Loja.Infrastructure.Planilhas;

public sealed class TextoSemFormula : StringConverter
{
    private static readonly SearchValues<char> AbreFormula = SearchValues.Create("=+-@\t\r\n\0＝＋－＠");

    public override string? ConvertToString(object? value, IWriterRow row, MemberMapData memberMapData) =>
        value is string { Length: > 0 } texto && AbreFormula.Contains(texto[0]) ? $"'{texto}" : base.ConvertToString(value, row, memberMapData);
}
```

```csharp
using System.Globalization;
using System.Text;
using CsvHelper;
using CsvHelper.Configuration;

namespace Loja.Infrastructure.Planilhas;

public static class PlanilhaCsv
{
    public static async Task EscreverAsync<T>(Stream destino, IAsyncEnumerable<T> linhas, CancellationToken cancellationToken)
    {
        await using var texto = new StreamWriter(destino, new UTF8Encoding(encoderShouldEmitUTF8Identifier: true), leaveOpen: true);
        await using var csv = new CsvWriter(texto, new CsvConfiguration(CultureInfo.GetCultureInfo("pt-BR")));
        csv.Context.TypeConverterCache.AddConverter<string>(new TextoSemFormula());
        await csv.WriteRecordsAsync(linhas, cancellationToken);
    }
}
```

No endpoint, direto para a resposta, sem montar o arquivo na memória:

```csharp
namespace Loja.Api.Pedidos;

public static class ExportacaoDePedidos
{
    public static RouteHandlerBuilder MapExportacaoDePedidos(this IEndpointRouteBuilder app) =>
        app.MapGet("/api/pedidos/planilha", (IPedidosParaPlanilha pedidos, CancellationToken cancellationToken) => TypedResults.Stream(
                destino => PlanilhaCsv.EscreverAsync(destino, pedidos.ListarAsync(cancellationToken), cancellationToken),
                "text/csv; charset=utf-8",
                "pedidos.csv"))
            .RequireAuthorization("pedidos:exportar");
}
```

A cultura pt-BR escolhe o `;` e a vírgula decimal, e a marca do UTF-8 no começo faz o Excel ler os acentos. Provado com CsvHelper 33.1: `=HYPERLINK(…)` saiu com o apóstrofo, `-10,5` e `28/12/2026` saíram intactos, e `Ana; "Bia"` ficou numa célula só. O apóstrofo aparece na célula e entra também no telefone que começa com `+`: é para arquivo que gente abre. CSV que outro sistema importa vai sem ele, e quem importa trata.

Exportação é a porta de saída de dados preferida de quem entrou: permissão própria, teto de linhas, consulta filtrada pelo que a pessoa pode ver e registro de quem exportou o quê.

Outras bibliotecas: PapaParse `escapeFormulae: true`, fast-csv `escapeFormulas: true`, csv-stringify `escape_formulas: true`, export-to-csv `escapeFormulas: true`; `csv-writer`, `@json2csv` e o `exportCSV()` do PrimeNG não têm a opção (no PrimeNG, trate na `exportFunction`). Em XLSX, texto gravado como texto (`cell.Value = nome`) não executa; o perigo é `FormulaA1` ou `formula` com dado de fora.

Não faça: `InjectionOptions.Strip` do CsvHelper em arquivo com valor (tira o sinal: `-10,50` vira `10,50`); `InjectionOptions.Escape` na planilha inteira (número negativo vira texto e sai da soma); montar a linha com `string.Join(";", …)`; confiar em `Content-Type` para o arquivo não abrir no Excel; exportar CPF, telefone ou endereço que o relatório não usa.

## pacotes

Acrescentar pacote é decisão, não detalhe: o nome existe, alguém usa, é esse mesmo? Nome inventado por IA acaba registrado por invasor, e pacote popular tomado (Axios, em abril de 2026; Shai-Hulud, em setembro de 2025) costuma ser descoberto em horas ou dias. Antes de instalar, `python .harness/seguranca.py --pacote NuGet/CsvHelper@33.1.0` confere no registro público e na base de falhas; o portão faz o mesmo quando vê o comando. O resto é configuração na raiz do repositório.

`nuget.config`:

```xml
<configuration>
  <packageSources>
    <clear />
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" minPublishAgeHours="72" />
    <add key="loja" value="https://nuget.loja.example/v3/index.json" />
  </packageSources>
  <packageSourceMapping>
    <packageSource key="nuget.org">
      <package pattern="*" />
    </packageSource>
    <packageSource key="loja">
      <package pattern="Loja.*" />
    </packageSource>
  </packageSourceMapping>
</configuration>
```

`Directory.Build.props`:

```xml
<Project>
  <PropertyGroup>
    <RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>
    <RestoreLockedMode Condition="'$(CI)' == 'true'">true</RestoreLockedMode>
    <NuGetAuditMode>all</NuGetAuditMode>
    <NuGetAuditLevel>low</NuGetAuditLevel>
    <WarningsAsErrors>$(WarningsAsErrors);NU1903;NU1904</WarningsAsErrors>
  </PropertyGroup>
</Project>
```

`.npmrc` e `package.json`:

```ini
min-release-age=3
ignore-scripts=true
```

```json
"devEngines": { "packageManager": { "name": "npm", "version": ">=11.10.0", "onFail": "error" } }
```

- **Fonte.** `<clear />` corta a fonte herdada da máquina de cada um, e o mapeamento impede que um `Loja.Comum` público, de versão maior, entre no lugar do interno.
- **Trava.** No pipeline, `npm ci` e o restore travado: trava que não bate com o projeto falha com `NU1004` (provado).
- **Auditoria.** Falha alta ou crítica reprova o restore (`NU1903`, `NU1904`), inclusive em pacote que veio de carona.
- **Idade mínima.** Com `min-release-age=3`, o npm trouxe a versão anterior no lugar da publicada 5 horas antes e recusou a exata. O npm 10.9 ignorou a opção calado e instalou a de 5 horas: é o `devEngines` que o faz parar (provado). No NuGet a opção vale a partir do SDK 11 (o 10 também a ignora calado) e só para versão que ele escolhe; a escrita à mão no projeto passa (Microsoft).
- **Correção urgente, de menos de três dias.** Exceção por nome, retirada depois: `min-release-age-exclude[]=<pacote>`; no NuGet, `<minPublishAgeExceptions>`.
- **Script de instalação.** O `postinstall` é por onde o pacote tomado roda. O que precisa compilar ganha `npm rebuild <pacote>`, um a um; do npm 12 em diante o bloqueio é o padrão, e `allowScripts` no `package.json` libera por nome.

Não faça: `*`, `latest` ou versão flutuante; `npx <pacote>` fora da trava em pipeline; fonte `http://`; revisar PR sem olhar o que entrou no arquivo de trava; `dangerously-allow-all-scripts`.

## segredos

Credencial não fica no repositório: nem em `appsettings.json`, nem em `Dockerfile`, nem no pipeline. Ela entra em tempo de execução, e o código lê pela configuração de sempre (OWASP *Secrets Management*). Na AWS, o papel IAM substitui a chave de acesso; o que sobra (senha de banco, chave de terceiro) fica no Secrets Manager ou no Parameter Store.

| Onde roda | De onde vem |
|---|---|
| sua máquina | `dotnet user-secrets set "Pagamento:Chave" "<valor>"`, guardado fora da pasta do projeto |
| ECS | `secrets` da task definition: a variável `Pagamento__Chave` aponta para o ARN do segredo |
| Lambda e EC2 | papel IAM que lê só aquele segredo, na subida, com cache |
| GitHub Actions | OIDC que assume um papel; nenhuma chave guardada |

```json
"secrets": [{ "name": "Pagamento__Chave", "valueFrom": "arn:aws:secretsmanager:sa-east-1:<conta>:secret:loja/pagamento" }]
```

O tipo que carrega o segredo não o deixa sair em log nem em JSON:

```csharp
using System.ComponentModel.DataAnnotations;
using System.Text.Json.Serialization;

namespace Loja.Infrastructure.Pagamentos;

public sealed class CredencialDePagamento
{
    [Required]
    [JsonIgnore]
    public required string Chave { get; init; }

    public override string ToString() => $"{nameof(CredencialDePagamento)} {{ {nameof(Chave)} = *** }}";
}
```

Vazou? A ordem é: 1) troque a credencial; 2) veja no CloudTrail se foi usada; 3) tire do código. Apagar do código primeiro não protege ninguém: ela continua no histórico do git e em cada clone. As chaves do Data Protection também são segredo: `PersistKeysToAWSSystemsManager("/loja/data-protection")` (pacote `Amazon.AspNetCore.DataProtection.SSM`) guarda cifrado; `PersistKeysToFileSystem` ou `PersistKeysToDbContext` sozinhos guardam em texto claro. Um usuário de banco por aplicação, só com o que ela usa; migração roda com outro, no pipeline.

Não faça: segredo com valor de exemplo que funciona; `.env` no repositório; a mesma senha em dois sistemas; registrar a cadeia de conexão ou o objeto de configuração inteiro no log; endpoint que mostra variáveis de ambiente.

## criptografia

Escolha pelo que você precisa, não pelo algoritmo (OWASP *Password Storage* e *Cryptographic Storage*):

| Preciso de | Uso |
|---|---|
| guardar senha | `PasswordHasher<T>` com 220 mil iterações (PBKDF2-HMAC-SHA512), ou Argon2id (19 MiB, 2 iterações) |
| convite, link, código, chave de API | `RandomNumberGenerator`; no banco, só o SHA-256 dele |
| valor que a própria aplicação lê de volta | `IDataProtector` com finalidade no nome |
| dado cifrado por anos ou entre sistemas | AES-GCM com nonce novo por mensagem e chave do KMS |
| provar que não mudou | HMAC-SHA256 e `CryptographicOperations.FixedTimeEquals` |

```csharp
using System.Security.Cryptography;

namespace Loja.Application.Convites;

public sealed record TokenDeConvite(string Valor, byte[] Resumo)
{
    public static TokenDeConvite Gerar()
    {
        var valor = RandomNumberGenerator.GetHexString(64, lowercase: true);
        return new TokenDeConvite(valor, ResumoDe(valor));
    }

    public static byte[] ResumoDe(string valor) => SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(valor));
}
```

O `Valor` vai no link e não é guardado; o banco guarda o `Resumo`, com validade e uso único. A busca é pelo resumo: quem copiar a tabela não tem nenhum convite. Senha: `services.Configure<PasswordHasherOptions>(opcoes => opcoes.IterationCount = 220_000);` (o padrão do .NET é 100 mil). No login, `SuccessRehashNeeded` manda gravar de novo: é assim que a base antiga migra.

Não faça: `Random` ou `Guid` como segredo; MD5, SHA-1 ou SHA-256 puro em senha; AES em ECB, ou CBC sem HMAC; nonce ou IV fixo; chave derivada de texto do código; algoritmo próprio; exigir maiúscula e símbolo na senha (OWASP e NIST pedem tamanho e conferência contra senha vazada).

## desserializacao-segura

O tipo é decidido pelo código, nunca pelo dado: `System.Text.Json` para um tipo fechado, e polimorfismo com a lista de derivados declarada (OWASP *Deserialization*; CWE-502).

```csharp
using System.Text.Json.Serialization;

namespace Loja.Contratos.Pagamentos;

[JsonPolymorphic(TypeDiscriminatorPropertyName = "tipo")]
[JsonDerivedType(typeof(PagamentoComPix), "pix")]
[JsonDerivedType(typeof(PagamentoComCartao), "cartao")]
public abstract record NovoPagamento(decimal Valor);
```

`tipo` fora da lista responde `400`. Sem `tipo` nenhum, o `System.Text.Json` lança `NotSupportedException` e a API responde `500` (provado): traduza para `400` no tratador de exceções. XML sem DTD e com teto:

```csharp
using System.Xml;
using System.Xml.Linq;

namespace Loja.Infrastructure.Notas;

public static class LeitorDeXml
{
    private static readonly XmlReaderSettings Configuracao = new()
    {
        Async = true,
        DtdProcessing = DtdProcessing.Prohibit,
        XmlResolver = null,
        MaxCharactersInDocument = 5_000_000,
    };

    public static async Task<XDocument> LerAsync(Stream conteudo, CancellationToken cancellationToken)
    {
        using var leitor = XmlReader.Create(conteudo, Configuracao);
        return await XDocument.LoadAsync(leitor, LoadOptions.None, cancellationToken);
    }
}
```

Não faça: `BinaryFormatter`, `NetDataContractSerializer`, `SoapFormatter` ou `LosFormatter` (não há modo seguro; o `BinaryFormatter` saiu do .NET 9); `TypeNameHandling` diferente de `None` no Newtonsoft; `Type.GetType` com nome que veio na mensagem; `DtdProcessing.Parse`; `yaml.load` ou `pickle` no Python.

## hub

SignalR tipado: o contrato do cliente é uma interface, nada de nome de método em string.

```csharp
namespace Loja.Api.TempoReal;

public interface IPedidosCliente
{
    Task PedidoAtualizado(Guid pedidoId, string status);
}
```

```csharp
namespace Loja.Api.TempoReal;

[Authorize]
public sealed class PedidosHub : Hub<IPedidosCliente>
{
}
```

Envio de fora do hub: `IHubContext<PedidosHub, IPedidosCliente>` injetado → `hub.Clients.Group($"pedido-{id}").PedidoAtualizado(id, status)`.

Não faça: hub sem `[Authorize]`; entrar num grupo (`AddToGroupAsync`) com id que o cliente mandou sem conferir de quem é; `Clients.All.SendAsync("NomeEmString", ...)`; regra de negócio no hub; estado em campo do hub (a instância é descartada a cada chamada).

## mapeamento

Mapeamento explícito (método de extensão): campo novo não vaza nem some em silêncio, e o compilador acusa.

```csharp
namespace Loja.Application.Pedidos;

public static class PedidoMapeamento
{
    public static PedidoDto ParaDto(this Pedido pedido) =>
        new(pedido.Id, pedido.Status.ToString(), pedido.Itens.Count);
}
```

Não faça: mapeador por convenção que esconde campo novo (e o AutoMapper agora tem licença comercial); mapeamento dentro do controller; carregar o agregado para mapear em memória o que a consulta podia projetar.

## usuario-atual

Quem está logado é abstração da Application; a Web implementa com o `HttpContext`.

```csharp
namespace Loja.Application.Abstracoes;

public interface IUsuarioAtual
{
    Guid? Id { get; }
}
```

```csharp
namespace Loja.Api.Infraestrutura;

public sealed class UsuarioAtual(IHttpContextAccessor acessor) : IUsuarioAtual
{
    public Guid? Id =>
        Guid.TryParse(acessor.HttpContext?.User.FindFirstValue(ClaimTypes.NameIdentifier), out var id) ? id : null;
}
```

Não faça: `IHttpContextAccessor` na Application ou no domínio; claim lida em vários lugares; id do usuário vindo do corpo da requisição.

## relogio

`TimeProvider` (já vem no .NET) é a abstração do relógio: `relogio.GetUtcNow()`; registro `services.AddSingleton(TimeProvider.System)`; no teste, `FakeTimeProvider`. Não faça: `DateTime.Now`/`DateTime.UtcNow` direto no código; uma interface `IRelogio` própria.

## registro-di

Um método de extensão por camada; o `Program.cs` só chama os três e o pipeline (seção pipeline).

```csharp
namespace Microsoft.Extensions.DependencyInjection;

public static class DependencyInjection
{
    public static IServiceCollection AddApplication(this IServiceCollection services)
    {
        var assembly = typeof(DependencyInjection).Assembly;
        services.AddMediatR(configuracao => configuracao.RegisterServicesFromAssembly(assembly));
        services.AddValidatorsFromAssembly(assembly);
        services.AddTransient(typeof(IPipelineBehavior<,>), typeof(ValidacaoBehavior<,>));
        return services;
    }
}
```

```csharp
var builder = WebApplication.CreateBuilder(args);
builder.Services.AddApplication();
builder.Services.AddInfrastructure(builder.Configuration);
builder.Services.AddApi();
var app = builder.Build();
app.UsePipelineDaApi();
app.MapPedidos();
app.MapCatalogo();
app.Run();
```

Não faça: registro espalhado no `Program.cs`; projeto "IoC" à parte; `BuildServiceProvider()` dentro do registro; scoped injetado em singleton.

## teste-unitario

Nome `Metodo_Cenario_Resultado`, Arrange/Act/Assert separados por linha em branco, um comportamento por teste, critério do trabalho no `Trait` (o `--fechamento` confere).

```csharp
namespace Loja.Application.Tests.Pedidos;

public sealed class AprovarPedidoCommandHandlerTests
{
    [Fact]
    [Trait("Criterio", "C1")]
    public async Task Handle_PedidoAberto_AprovaELevantaEvento()
    {
        var relogio = new FakeTimeProvider(new DateTimeOffset(2026, 10, 1, 12, 0, 0, TimeSpan.Zero));
        var pedido = Pedido.Abrir(Guid.NewGuid(), relogio.GetUtcNow());
        var repositorio = new PedidoRepositoryEmMemoria(pedido);
        var handler = new AprovarPedidoCommandHandler(repositorio, repositorio, new UsuarioFixo(Guid.NewGuid()), relogio);

        var resultado = await handler.Handle(new AprovarPedidoCommand(pedido.Id), TestContext.Current.CancellationToken);

        Assert.True(resultado.Sucesso);
        Assert.Equal(StatusPedido.Aprovado, pedido.Status);
        Assert.Contains(pedido.Eventos, e => e is PedidoAprovado);
    }
}
```

Dublê de teste: classe pequena em memória que implementa a interface (ou a biblioteca de mock que o repositório já usa). Não faça: teste que só confere que o mock foi chamado; `Thread.Sleep`; teste dependente de ordem.

## teste-integracao

API de verdade em memória (`WebApplicationFactory`), banco de teste (Testcontainers ou o que o repositório usa), só pela fronteira HTTP.

```csharp
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.TestHost;

namespace Loja.Api.Tests;

public sealed class PedidosApiTests(WebApplicationFactory<Program> fabrica) : IClassFixture<WebApplicationFactory<Program>>
{
    private readonly string _aprovacao = $"/api/pedidos/{Guid.NewGuid()}/aprovacao";

    [Fact]
    [Trait("Criterio", "C2")]
    public async Task Aprovar_PedidoInexistente_Retorna422()
    {
        var gerente = fabrica.WithWebHostBuilder(host => host.ConfigureTestServices(servicos => servicos
            .AddAuthentication(GerenteDeTeste.Esquema)
            .AddScheme<AuthenticationSchemeOptions, GerenteDeTeste>(GerenteDeTeste.Esquema, null))).CreateClient();

        var resposta = await gerente.PostAsync(_aprovacao, null, TestContext.Current.CancellationToken);

        Assert.Equal(HttpStatusCode.UnprocessableEntity, resposta.StatusCode);
    }

    [Fact]
    [Trait("Criterio", "C3")]
    public async Task Aprovar_SemLogin_Retorna401()
    {
        var resposta = await fabrica.CreateClient().PostAsync(_aprovacao, null, TestContext.Current.CancellationToken);

        Assert.Equal(HttpStatusCode.Unauthorized, resposta.StatusCode);
    }
}
```

O login de teste entra só no projeto de teste, como um esquema de autenticação (Microsoft, *Mock authentication*); o teste sem login usa o esquema de verdade:

```csharp
using System.Text.Encodings.Web;
using Microsoft.AspNetCore.Authentication;
using Microsoft.Extensions.Logging;

namespace Loja.Api.Tests;

public sealed class GerenteDeTeste(IOptionsMonitor<AuthenticationSchemeOptions> opcoes, ILoggerFactory logs, UrlEncoder codificador)
    : AuthenticationHandler<AuthenticationSchemeOptions>(opcoes, logs, codificador)
{
    public const string Esquema = "GerenteDeTeste";

    protected override Task<AuthenticateResult> HandleAuthenticateAsync()
    {
        Claim[] claims = [new(ClaimTypes.NameIdentifier, Guid.NewGuid().ToString()), new(ClaimTypes.Role, "gerente")];
        var gerente = new ClaimsPrincipal(new ClaimsIdentity(claims, Esquema));
        return Task.FromResult(AuthenticateResult.Success(new AuthenticationTicket(gerente, Esquema)));
    }
}
```

Com top-level statements, a API expõe `public partial class Program` para a fábrica; marque-a com `[ExcludeFromCodeCoverage]` (o validador entende).

Não faça: endpoint novo sem o teste de `401` (sem login) e, quando recebe id, o do intruso (`404`); desligar a autorização no ambiente de teste; provedor em memória do EF para testar consulta (traduz diferente do banco real); teste que depende da ordem de outro; chamar o handler direto (isso é teste unitário); chamada que aceita token sem `TestContext.Current.CancellationToken` (xUnit v3: xUnit1051).

## teste-contagem-consultas

A prova de "livre de N+1" que não depende de ler o código: o mesmo caso com 1 e com 10 itens tem de mandar o mesmo número de comandos ao banco. Cresceu com N, é N+1. Um interceptador do EF conta; o banco é o que o repositório já usa nos testes de integração (`BancoDeTeste` é esse fixture). SQLite em memória serve para contar só se a consulta traduz nele (agregação de `decimal` e ordenação ou comparação de `DateTimeOffset` não traduzem — a `ListarPorClienteAsync` deste exemplo, que ordena por `CriadoEm`, cai no SQLite com `NotSupportedException` no EF Core 10); plano e tempo, só no banco real.

```csharp
namespace Loja.Infrastructure.Tests;

public sealed class ContadorDeComandos : DbCommandInterceptor
{
    public int Total { get; private set; }

    public void Zerar() => Total = 0;

    public override InterceptionResult<DbDataReader> ReaderExecuting(
        DbCommand command, CommandEventData eventData, InterceptionResult<DbDataReader> result)
    {
        Total++;
        return result;
    }

    public override ValueTask<InterceptionResult<DbDataReader>> ReaderExecutingAsync(
        DbCommand command, CommandEventData eventData, InterceptionResult<DbDataReader> result,
        CancellationToken cancellationToken = default)
    {
        Total++;
        return ValueTask.FromResult(result);
    }
}
```

```csharp
namespace Loja.Infrastructure.Tests;

public sealed class PedidoConsultasContagemTests(BancoDeTeste banco) : IClassFixture<BancoDeTeste>
{
    [Fact]
    [Trait("Criterio", "C3")]
    public async Task ListarPorCliente_MesmaQuantidadeDeComandosCom1E10Pedidos()
    {
        var comUm = await ContarComandosAsync(1);
        var comDez = await ContarComandosAsync(10);

        Assert.Equal(comUm, comDez);
    }

    private async Task<int> ContarComandosAsync(int quantidade)
    {
        var contador = new ContadorDeComandos();
        await using var contexto = banco.NovoContexto(contador);
        var clienteId = Guid.NewGuid();
        contexto.Pedidos.AddRange(Enumerable.Range(0, quantidade).Select(_ => Pedido.Abrir(clienteId, DateTimeOffset.UtcNow)));
        await contexto.SaveChangesAsync(TestContext.Current.CancellationToken);
        contador.Zerar();

        await new PedidoConsultas(contexto).ListarPorClienteAsync(clienteId, 1, 50, TestContext.Current.CancellationToken);

        return contador.Total;
    }
}
```

Não faça: provar N+1 olhando o código ("não tem laço"); contar com o provedor `InMemory` do EF (não gera comando nenhum); comparar com número fixo de comandos em vez de 1 × 10 (o número muda com `AsSplitQuery`, `Include` e versão do EF — o que não pode é crescer com N).

## angular-service

HTTP e regra ficam no service; devolve `Observable` tipado; quem assina é o template.

```ts
@Injectable({ providedIn: 'root' })
export class PedidosService {
  private readonly http = inject(HttpClient);

  listarDoCliente(clienteId: string, pagina = 1): Observable<PedidoResumo[]> {
    return this.http.get<PedidoResumo[]>(`/api/clientes/${clienteId}/pedidos`, { params: { pagina } });
  }
}
```

Não faça: `subscribe` dentro do service (devolva o `Observable`); `any` no retorno; URL base fixa no código (vai no `environment` ou num interceptor); `HttpClient` usado direto pelo componente.

## angular-component

Componente apresenta: `OnPush`, `async` pipe (sem `subscribe` manual), controle de fluxo novo do template, nada de `any`.

```ts
@Component({
  selector: 'app-pedidos-do-cliente',
  standalone: true,
  imports: [AsyncPipe, CurrencyPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (pedidos$ | async; as pedidos) {
      @for (pedido of pedidos; track pedido.id) {
        <p>{{ pedido.total | currency: 'BRL' }} — {{ pedido.status }}</p>
      } @empty {
        <p>Nenhum pedido.</p>
      }
    }
  `,
})
export class PedidosDoClienteComponent implements OnInit {
  @Input({ required: true }) clienteId!: string;

  private readonly pedidosService = inject(PedidosService);

  pedidos$!: Observable<PedidoResumo[]>;

  ngOnInit(): void {
    this.pedidos$ = this.pedidosService.listarDoCliente(this.clienteId);
  }
}
```

Não faça: `subscribe` no componente sem `takeUntilDestroyed`; regra de negócio ou URL no componente; estado mutável compartilhado sem signal/serviço.
