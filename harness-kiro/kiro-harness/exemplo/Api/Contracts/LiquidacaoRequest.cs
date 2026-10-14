namespace Laqus.Api.Contracts;
public record LiquidacaoRequest(Guid Id, decimal Valor);
public record PosicaoDto(Guid Id, decimal Quantidade);
