# Catálogo — GERADO, não editar
_extraído em 2026-09-09 05:28Z · 47 nós · 47 arestas · 2 chamadas Angular casadas com endpoints .NET_

Anotações de negócio vão em `anotacoes.md` (chave = símbolo). Sinônimos em `lexico.md`.
Regra: **o que não está aqui não é ausência — é lacuna do mapa. Investigue.**

## controller (1)
- `Laqus.Api.Controllers.CustodiaController` :ControllerBase · Api/Controllers/CustodiaController.cs:4 [ad10724e45c2]

## endpoint (2)
- `Laqus.Api.Controllers.CustodiaController.Liquidar__sig_6c277b2ca923` `POST /api/custodia/liquidar` · Api/Controllers/CustodiaController.cs:14 [2288181da7a2]
- `Laqus.Api.Controllers.CustodiaController.Obter__sig_974cc5325873` `GET /api/custodia/{x}` · Api/Controllers/CustodiaController.cs:11 [41dc12abd6c9]

## handler (2)
- `Laqus.Api.Handlers.CriarOrdemHandler` :IRequestHandler<CriarOrdemCommand, Guid> · Api/Handlers/CriarOrdemHandler.cs:4 [ebba89a1c8a5] — valida quantidade e insere a ordem [termos: dominio:ordem, acao:criar] (alta)
- `Laqus.Api.Handlers.ObterOrdemHandler` :IRequestHandler<ObterOrdemQuery, OrdemDto> · Api/Handlers/CriarOrdemHandler.cs:16 [219fa24986d0]

## mensageria (1)
- `Laqus.Api.Consumers.LiquidacaoConsumer` :IConsumer<LiquidacaoSolicitada> · Api/Consumers/LiquidacaoConsumer.cs:2 [7215798fc890]

## servico (2)
- `Laqus.Api.Services.CustodiaService` :ICustodiaService · Api/Services/CustodiaService.cs:3 [9e20c4d38ae6]
- `ng.CustodiaService` · web/src/app/services/custodia.service.ts:5 [9b2140967082]

## repositorio (1)
- `Laqus.Api.Repositorios.OrdemRepositorio` :IAuditoriaOrdem,IOrdemRepositorio · Api/Repositorios/OrdemRepositorio.cs:26 [b7b3c805b0f9]

## contrato (4)
- `Laqus.Api.Contracts.LiquidacaoRequest` · Api/Contracts/LiquidacaoRequest.cs:2 [56e9e1c6ce17]
- `Laqus.Api.Contracts.PosicaoDto` · Api/Contracts/LiquidacaoRequest.cs:3 [c307ac24e8fe]
- `Laqus.Api.Handlers.CriarOrdemCommand` :IRequest<Guid> · Api/Handlers/CriarOrdemHandler.cs:3 [1230e7f12cab]
- `Laqus.Api.Handlers.ObterOrdemQuery` :IRequest<OrdemDto> · Api/Handlers/CriarOrdemHandler.cs:15 [f99078aba14a]

## component (1)
- `ng.PosicaoComponent` · web/src/app/posicao.component.ts:4 [1bc68c9385f3]

## chamada-http (2)
- `ng.CustodiaService.liquidar` `POST /api/custodia/liquidar` · web/src/app/services/custodia.service.ts:8 [ba51b9d7c784]
- `ng.CustodiaService.obter` `GET /api/custodia/{x}` · web/src/app/services/custodia.service.ts:7 [50e5a067465a]

## interface (5)
- `Laqus.Api.Repositorios.IAuditoriaOrdem` · Api/Repositorios/OrdemRepositorio.cs:11 [d20289f1ab30]
- `Laqus.Api.Repositorios.IOrdemRepositorio` · Api/Repositorios/OrdemRepositorio.cs:3 [e9a3aa59fbda]
- `Laqus.Api.Repositorios.IProjetor__arity_1` · Api/Repositorios/OrdemRepositorio.cs:16 [4c1abf39fecf]
- `Laqus.Api.Repositorios.IProjetor__arity_2` · Api/Repositorios/OrdemRepositorio.cs:21 [c4f19658c267]
- `Laqus.Api.Services.ICustodiaService` · Api/Services/CustodiaService.cs:2 [ab0c9cc53965]

## classe (1)
- `Laqus.Api.Infra.ReconciliacaoJob` :BackgroundService · Api/Infra/ReconciliacaoJob.cs:2 [41ef0269f793]

## metodo (23)
- `Laqus.Api.Consumers.LiquidacaoConsumer.Consume__sig_1ae3b510314e` · Api/Consumers/LiquidacaoConsumer.cs:6 [d86f2c643f9b]
- `Laqus.Api.Handlers.CriarOrdemHandler.Handle__sig_30167d170012` · Api/Handlers/CriarOrdemHandler.cs:9 [636a6a1fd462]
- `Laqus.Api.Handlers.ObterOrdemHandler.Handle__sig_c285ab83091d` · Api/Handlers/CriarOrdemHandler.cs:20 [b02e4c8066c0]
- `Laqus.Api.Infra.ReconciliacaoJob.ExecuteAsync__sig_5d5a3ea75960` · Api/Infra/ReconciliacaoJob.cs:4 [7a8c11c7e145]
- `Laqus.Api.Repositorios.IAuditoriaOrdem.Registrar__sig_9f5a2dabb997` · Api/Repositorios/OrdemRepositorio.cs:13 [af6d084d620f]
- `Laqus.Api.Repositorios.IOrdemRepositorio.Buscar__sig_76a05ac4682f` · Api/Repositorios/OrdemRepositorio.cs:7 [149e78bf7bb2]
- `Laqus.Api.Repositorios.IOrdemRepositorio.Buscar__sig_99e7e2d32b68` · Api/Repositorios/OrdemRepositorio.cs:6 [701e9a28a8fd]
- `Laqus.Api.Repositorios.IOrdemRepositorio.Inserir__sig_bd681490c259` · Api/Repositorios/OrdemRepositorio.cs:5 [485f10bc1d89]
- `Laqus.Api.Repositorios.IOrdemRepositorio.Projetar__sig_e2baa2e3d76f` · Api/Repositorios/OrdemRepositorio.cs:8 [1846e0818368]
- `Laqus.Api.Repositorios.IProjetor__arity_1.Projetar__sig_c1e788e7fb53` · Api/Repositorios/OrdemRepositorio.cs:18 [0e4c734ed1c9]
- `Laqus.Api.Repositorios.IProjetor__arity_2.Projetar__sig_8be5e6f6bf69` · Api/Repositorios/OrdemRepositorio.cs:23 [86fdf9af0eb8]
- `Laqus.Api.Repositorios.OrdemRepositorio.AoInserir__sig_6db6ad1b7836` · Api/Repositorios/OrdemRepositorio.cs:48 [066f65b963b8]
- `Laqus.Api.Repositorios.OrdemRepositorio.Buscar__sig_76a05ac4682f` · Api/Repositorios/OrdemRepositorio.cs:41 [70081326a20b]
- `Laqus.Api.Repositorios.OrdemRepositorio.Buscar__sig_99e7e2d32b68` · Api/Repositorios/OrdemRepositorio.cs:39 [7412dc57d5c8] — busca uma ordem pelo identificador [termos: dominio:ordem, acao:consultar] (lido)
- `Laqus.Api.Repositorios.OrdemRepositorio.IAuditoriaOrdem.Registrar__sig_a8b1c6150605` · Api/Repositorios/OrdemRepositorio.cs:46 [9f50e2b5dd80]
- `Laqus.Api.Repositorios.OrdemRepositorio.Inserir__sig_bd681490c259` · Api/Repositorios/OrdemRepositorio.cs:32 [5a4eb76ba55c]
- `Laqus.Api.Repositorios.OrdemRepositorio.Projetar__sig_e2baa2e3d76f` · Api/Repositorios/OrdemRepositorio.cs:43 [53237942c2c8]
- `Laqus.Api.Services.CustodiaService.BuscarPosicao__sig_f8c6951e3c14` · Api/Services/CustodiaService.cs:8 [d241073cfc0c]
- `Laqus.Api.Services.CustodiaService.Liquidar__sig_6c277b2ca923` lit:custodia.liquidacao.solicitada · Api/Services/CustodiaService.cs:9 [3f2e65022b23]
- `Laqus.Api.Services.ICustodiaService.BuscarPosicao__sig_f8c6951e3c14` · Api/Services/CustodiaService.cs:2 [78ba7d10a7ce]
- `Laqus.Api.Services.ICustodiaService.Liquidar__sig_6c277b2ca923` · Api/Services/CustodiaService.cs:2 [791f029f3084]
- `ng.PosicaoComponent.carregar` · web/src/app/posicao.component.ts:19 [1a528ea1fa8e]
- `ng.PosicaoComponent.embedded` · web/src/app/posicao.component.ts:10 [784fee9fd69a]

## modulo (2)
- `ts.web.src.app.posicao.component` · web/src/app/posicao.component.ts:1 [0dd31a92c4d1]
- `ts.web.src.app.services.custodia.service` · web/src/app/services/custodia.service.ts:1 [dcd71dbbb118]

## injeção (de → para)
- `Laqus.Api.Consumers.LiquidacaoConsumer` → ICustodiaService
- `Laqus.Api.Controllers.CustodiaController` → ICustodiaService, ILogger
- `Laqus.Api.Handlers.CriarOrdemHandler` → ILogger, IOrdemRepositorio
- `Laqus.Api.Handlers.ObterOrdemHandler` → IOrdemRepositorio
- `Laqus.Api.Repositorios.OrdemRepositorio` → CustodiaDbContext
- `Laqus.Api.Services.CustodiaService` → IPosicaoRepository, IProdutor
- `ng.CustodiaService` → ng.HttpClient
- `ng.PosicaoComponent` → ng.CustodiaService

## Angular → .NET (casadas por verbo+rota)
- `ng.CustodiaService.liquidar` → `Laqus.Api.Controllers.CustodiaController.Liquidar__sig_6c277b2ca923`
- `ng.CustodiaService.obter` → `Laqus.Api.Controllers.CustodiaController.Obter__sig_974cc5325873`
