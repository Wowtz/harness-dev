using MediatR;
namespace Laqus.Api.Handlers;
public record CriarOrdemCommand(string Ticker, decimal Quantidade) : IRequest<Guid>;
public class CriarOrdemHandler : IRequestHandler<CriarOrdemCommand, Guid>
{
    private readonly IOrdemRepositorio _repositorio;
    private readonly ILogger<CriarOrdemHandler> _logger;
    public CriarOrdemHandler(IOrdemRepositorio repositorio, ILogger<CriarOrdemHandler> logger) { _repositorio = repositorio; _logger = logger; }
    public async Task<Guid> Handle(CriarOrdemCommand comando, CancellationToken ct)
    {
        if (comando.Quantidade <= 0) throw new ArgumentException("quantidade");
        return await _repositorio.Inserir(comando);
    }
}
public record ObterOrdemQuery(Guid Id) : IRequest<OrdemDto>;
public class ObterOrdemHandler : IRequestHandler<ObterOrdemQuery, OrdemDto>
{
    private readonly IOrdemRepositorio _repositorio;
    public ObterOrdemHandler(IOrdemRepositorio repositorio) { _repositorio = repositorio; }
    public async Task<OrdemDto> Handle(ObterOrdemQuery consulta, CancellationToken ct) => await _repositorio.Buscar(consulta.Id);
}
