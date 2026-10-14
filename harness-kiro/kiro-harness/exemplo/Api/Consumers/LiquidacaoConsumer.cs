namespace Laqus.Api.Consumers;
public class LiquidacaoConsumer : IConsumer<LiquidacaoSolicitada>
{
    private readonly ICustodiaService _svc;
    public LiquidacaoConsumer(ICustodiaService svc) { _svc = svc; }
    public async Task Consume(ConsumeContext<LiquidacaoSolicitada> ctx)
    {
        // queue: custodia.liquidacao.solicitada
        await _svc.ObterPosicao(ctx.Message.Id);
    }
}
