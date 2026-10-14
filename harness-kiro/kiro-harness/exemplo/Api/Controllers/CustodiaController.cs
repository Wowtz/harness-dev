using Microsoft.AspNetCore.Mvc;
namespace Laqus.Api.Controllers;

[ApiController]
[Route("api/[controller]")]
public class CustodiaController : ControllerBase
{
    private readonly ICustodiaService _custodia;
    public CustodiaController(ICustodiaService custodia, ILogger<CustodiaController> log) { _custodia = custodia; }

    [HttpGet("{id}")]
    public async Task<IActionResult> Obter(Guid id) => Ok(await _custodia.ObterPosicao(id));

    [HttpPost("liquidar")]
    public async Task<IActionResult> Liquidar([FromBody] LiquidacaoRequest req)
    {
        await _custodia.Liquidar(req);
        return Accepted();
    }
}
