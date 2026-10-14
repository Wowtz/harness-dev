namespace Laqus.Api.Services;
public interface ICustodiaService { Task<PosicaoDto> BuscarPosicao(Guid id); Task Liquidar(LiquidacaoRequest r); }
public class CustodiaService : ICustodiaService
{
    private readonly IPosicaoRepository _repo;
    private readonly IProdutor _produtor;
    public CustodiaService(IPosicaoRepository repo, IProdutor produtor) { _repo = repo; _produtor = produtor; }
    public async Task<PosicaoDto> BuscarPosicao(Guid id) { var p = await _repo.Buscar(id); return p.ParaDto(); }
    public async Task Liquidar(LiquidacaoRequest r)
    {
        if (r.Valor <= 0) throw new ArgumentException("valor minimo");
        await _produtor.PublicarNoTopico("custodia.liquidacao.solicitada", r);
    }
}
