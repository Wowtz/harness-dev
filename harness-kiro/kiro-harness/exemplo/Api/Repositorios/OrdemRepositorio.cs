namespace Laqus.Api.Repositorios;

public interface IOrdemRepositorio
{
    Task<Guid> Inserir(object o);
    Task<OrdemDto> Buscar(Guid id);
    Task<OrdemDto[]> Buscar(string status);
    Task<(T Item, string? Codigo)[]> Projetar<T>(T item, int[,] indices, params string[] tags);
}

public interface IAuditoriaOrdem
{
    Task Registrar((Guid Id, string? Motivo) evento);
}

public interface IProjetor<T>
{
    T Projetar(T valor);
}

public interface IProjetor<T, TContext>
{
    T Projetar(T valor, TContext contexto);
}

public partial class OrdemRepositorio : IOrdemRepositorio, IAuditoriaOrdem
{
    private readonly CustodiaDbContext _db;

    public OrdemRepositorio(CustodiaDbContext db) { _db = db; }

    public async Task<Guid> Inserir(object o)
    {
        var id = Guid.NewGuid();
        AoInserir(id);
        return id;
    }

    public async Task<OrdemDto> Buscar(Guid id) { return null; }

    public async Task<OrdemDto[]> Buscar(string status) { return Array.Empty<OrdemDto>(); }

    public Task<(T Item, string? Codigo)[]> Projetar<T>(T item, int[,] indices, params string[] tags)
        => Task.FromResult(new[] { (Item: item, Codigo: (string?)null) });

    Task IAuditoriaOrdem.Registrar((Guid Id, string? Motivo) evento) => Task.CompletedTask;

    partial void AoInserir(Guid id);
    partial void AoInserir(Guid id) { }
}
