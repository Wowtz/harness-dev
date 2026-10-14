# Fluxos ponta a ponta

## POST /api/custodia/liquidar — `Laqus.Api.Controllers.CustodiaController.Liquidar__sig_6c277b2ca923`
confianca: gerado
1. Cliente → POST /api/custodia/liquidar
2. `Laqus.Api.Controllers.CustodiaController.Liquidar__sig_6c277b2ca923` — Api/Controllers/CustodiaController.cs:14
3. (otimista) `Laqus.Api.Services.CustodiaService.Liquidar__sig_6c277b2ca923` — Api/Services/CustodiaService.cs:9 · publica/consome `custodia.liquidacao.solicitada`
4. (otimista) `produtor.PublicarNoTopico`
5. (otimista) `Laqus.Api.Services.ICustodiaService.Liquidar__sig_6c277b2ca923` — Api/Services/CustodiaService.cs:2
6. (otimista) retorna resposta / efeito — confirmar lendo
hipoteses:
fora-do-mapa:

## GET /api/custodia/{x} — `Laqus.Api.Controllers.CustodiaController.Obter__sig_974cc5325873`
confianca: gerado
1. Cliente → GET /api/custodia/{x}
2. `Laqus.Api.Controllers.CustodiaController.Obter__sig_974cc5325873` — Api/Controllers/CustodiaController.cs:11
3. (otimista) `custodia.ObterPosicao`
4. (otimista) retorna resposta / efeito — confirmar lendo
hipoteses:
fora-do-mapa:

## consumer Laqus.Api.Consumers.LiquidacaoConsumer — `Laqus.Api.Consumers.LiquidacaoConsumer`
confianca: gerado
1. Mensagem → consumer Laqus.Api.Consumers.LiquidacaoConsumer
2. `Laqus.Api.Consumers.LiquidacaoConsumer` — Api/Consumers/LiquidacaoConsumer.cs:2
3. (otimista) retorna resposta / efeito — confirmar lendo
hipoteses:
fora-do-mapa:
