# Plano de mapeamento semântico — GERADO, não editar
_schema 2 · 2026-09-09T03:43:30Z · taxonomia `mapeamento-semantico-v2`_

O catálogo técnico permanece a fonte de identidade. Este plano decide ordem e capacidade de leitura.

## Modelos e lotes

| tier | modelo | lote | fila |
|---|---|---:|---:|
| forte | `claude-opus-5` | 5 | 3 |
| medio | `claude-sonnet-5` | 10 | 14 |
| economico | `claude-haiku-4.5` | 20 | 9 |
| deterministico | `sem modelo` | 0 | 0 |

## Coberturas

| eixo | atual | total | cobertura |
|---|---:|---:|---:|
| inventario | 13 | 13 | 100% |
| triagem | 47 | 47 | 100% |
| revisao semantica | 1 | 47 | 2% |
| regras | 0 | 1 | 0% |
| contratos integracoes | 1 | 18 | 6% |
| fluxos | 0 | 3 | 0% |
| ruidos | 4 | 4 | 100% |

## Próximos lotes

### forte — claude-opus-5
- `Laqus.Api.Repositorios.OrdemRepositorio`
- `Laqus.Api.Services.CustodiaService.Liquidar__sig_6c277b2ca923`
- `Laqus.Api.Infra.ReconciliacaoJob`

### medio — claude-sonnet-5
- `Laqus.Api.Services.CustodiaService`
- `Laqus.Api.Repositorios.IOrdemRepositorio`
- `Laqus.Api.Controllers.CustodiaController.Liquidar__sig_6c277b2ca923`
- `ts.web.src.app.services.custodia.service`
- `Laqus.Api.Handlers.CriarOrdemHandler`
- `ng.CustodiaService`
- `Laqus.Api.Consumers.LiquidacaoConsumer`
- `Laqus.Api.Controllers.CustodiaController.Obter__sig_974cc5325873`
- `ng.CustodiaService.obter`
- `Laqus.Api.Handlers.CriarOrdemHandler.Handle__sig_30167d170012`

### economico — claude-haiku-4.5
- `ts.web.src.app.posicao.component`
- `ng.PosicaoComponent.carregar`
- `Laqus.Api.Repositorios.OrdemRepositorio.Inserir__sig_bd681490c259`
- `Laqus.Api.Consumers.LiquidacaoConsumer.Consume__sig_1ae3b510314e`
- `Laqus.Api.Repositorios.OrdemRepositorio.Projetar__sig_e2baa2e3d76f`
- `Laqus.Api.Services.CustodiaService.BuscarPosicao__sig_f8c6951e3c14`
- `Laqus.Api.Repositorios.IOrdemRepositorio.Projetar__sig_e2baa2e3d76f`
- `Laqus.Api.Repositorios.OrdemRepositorio.IAuditoriaOrdem.Registrar__sig_a8b1c6150605`
- `Laqus.Api.Repositorios.IAuditoriaOrdem.Registrar__sig_9f5a2dabb997`

### deterministico — sem modelo
- 20 item(ns) resolvidos por sinais técnicos; nenhuma chamada de modelo.

## Filas completas

### forte (pendentes 3 · resolvidos 0)
- 1. `Laqus.Api.Repositorios.OrdemRepositorio` — integracao · risco medio · ambiguidade baixo · impacto alto · Api/Repositorios/OrdemRepositorio.cs:26
- 2. `Laqus.Api.Services.CustodiaService.Liquidar__sig_6c277b2ca923` — regra · risco alto · ambiguidade medio · impacto baixo · Api/Services/CustodiaService.cs:9
- 3. `Laqus.Api.Infra.ReconciliacaoJob` — orquestracao · risco medio · ambiguidade baixo · impacto alto · Api/Infra/ReconciliacaoJob.cs:2

### medio (pendentes 14 · resolvidos 1)
- 5. `Laqus.Api.Services.CustodiaService` — desconhecido · risco medio · ambiguidade medio · impacto medio · Api/Services/CustodiaService.cs:3
- 6. `Laqus.Api.Repositorios.IOrdemRepositorio` — integracao · risco medio · ambiguidade baixo · impacto medio · Api/Repositorios/OrdemRepositorio.cs:3
- 7. `Laqus.Api.Controllers.CustodiaController.Liquidar__sig_6c277b2ca923` — integracao · risco medio · ambiguidade baixo · impacto medio · Api/Controllers/CustodiaController.cs:14
- 8. `ts.web.src.app.services.custodia.service` — integracao · risco medio · ambiguidade baixo · impacto medio · web/src/app/services/custodia.service.ts:1
- 9. `Laqus.Api.Handlers.CriarOrdemHandler` — orquestracao · risco medio · ambiguidade baixo · impacto medio · Api/Handlers/CriarOrdemHandler.cs:4
- 10. `ng.CustodiaService` — integracao · risco medio · ambiguidade baixo · impacto medio · web/src/app/services/custodia.service.ts:5
- 11. `Laqus.Api.Consumers.LiquidacaoConsumer` — integracao · risco medio · ambiguidade baixo · impacto medio · Api/Consumers/LiquidacaoConsumer.cs:2
- 12. `Laqus.Api.Controllers.CustodiaController.Obter__sig_974cc5325873` — integracao · risco medio · ambiguidade baixo · impacto medio · Api/Controllers/CustodiaController.cs:11
- 13. `ng.CustodiaService.obter` — integracao · risco medio · ambiguidade baixo · impacto medio · web/src/app/services/custodia.service.ts:7
- 14. `Laqus.Api.Handlers.CriarOrdemHandler.Handle__sig_30167d170012` — desconhecido · risco medio · ambiguidade medio · impacto baixo · Api/Handlers/CriarOrdemHandler.cs:9
- 15. `ng.CustodiaService.liquidar` — integracao · risco medio · ambiguidade baixo · impacto medio · web/src/app/services/custodia.service.ts:8
- 16. `Laqus.Api.Controllers.CustodiaController` — orquestracao · risco baixo · ambiguidade baixo · impacto medio · Api/Controllers/CustodiaController.cs:4
- 17. `Laqus.Api.Handlers.ObterOrdemHandler` — orquestracao · risco baixo · ambiguidade baixo · impacto medio · Api/Handlers/CriarOrdemHandler.cs:16
- 18. `ng.PosicaoComponent` — orquestracao · risco baixo · ambiguidade baixo · impacto medio · web/src/app/posicao.component.ts:4

### economico (pendentes 9 · resolvidos 0)
- 19. `ts.web.src.app.posicao.component` — desconhecido · risco baixo · ambiguidade medio · impacto medio · web/src/app/posicao.component.ts:1
- 20. `ng.PosicaoComponent.carregar` — desconhecido · risco baixo · ambiguidade medio · impacto medio · web/src/app/posicao.component.ts:19
- 21. `Laqus.Api.Repositorios.OrdemRepositorio.Inserir__sig_bd681490c259` — desconhecido · risco baixo · ambiguidade medio · impacto baixo · Api/Repositorios/OrdemRepositorio.cs:32
- 22. `Laqus.Api.Consumers.LiquidacaoConsumer.Consume__sig_1ae3b510314e` — desconhecido · risco baixo · ambiguidade medio · impacto baixo · Api/Consumers/LiquidacaoConsumer.cs:6
- 23. `Laqus.Api.Repositorios.OrdemRepositorio.Projetar__sig_e2baa2e3d76f` — desconhecido · risco baixo · ambiguidade medio · impacto baixo · Api/Repositorios/OrdemRepositorio.cs:43
- 24. `Laqus.Api.Services.CustodiaService.BuscarPosicao__sig_f8c6951e3c14` — desconhecido · risco baixo · ambiguidade medio · impacto baixo · Api/Services/CustodiaService.cs:8
- 25. `Laqus.Api.Repositorios.IOrdemRepositorio.Projetar__sig_e2baa2e3d76f` — desconhecido · risco baixo · ambiguidade medio · impacto baixo · Api/Repositorios/OrdemRepositorio.cs:8
- 26. `Laqus.Api.Repositorios.OrdemRepositorio.IAuditoriaOrdem.Registrar__sig_a8b1c6150605` — desconhecido · risco baixo · ambiguidade medio · impacto baixo · Api/Repositorios/OrdemRepositorio.cs:46
- 27. `Laqus.Api.Repositorios.IAuditoriaOrdem.Registrar__sig_9f5a2dabb997` — desconhecido · risco baixo · ambiguidade medio · impacto baixo · Api/Repositorios/OrdemRepositorio.cs:13

### deterministico (pendentes 0 · resolvidos 20)
- 28. `Laqus.Api.Services.ICustodiaService` — estrutura · risco baixo · ambiguidade baixo · impacto medio · estado deterministico · Api/Services/CustodiaService.cs:2
- 29. `Laqus.Api.Repositorios.OrdemRepositorio.Buscar__sig_76a05ac4682f` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Repositorios/OrdemRepositorio.cs:41
- 30. `Laqus.Api.Repositorios.IOrdemRepositorio.Buscar__sig_76a05ac4682f` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Repositorios/OrdemRepositorio.cs:7
- 31. `Laqus.Api.Repositorios.IOrdemRepositorio.Buscar__sig_99e7e2d32b68` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Repositorios/OrdemRepositorio.cs:6
- 32. `Laqus.Api.Handlers.CriarOrdemCommand` — estrutura · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Handlers/CriarOrdemHandler.cs:3
- 33. `Laqus.Api.Handlers.ObterOrdemQuery` — estrutura · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Handlers/CriarOrdemHandler.cs:15
- 34. `Laqus.Api.Repositorios.IAuditoriaOrdem` — estrutura · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Repositorios/OrdemRepositorio.cs:11
- 35. `Laqus.Api.Repositorios.IOrdemRepositorio.Inserir__sig_bd681490c259` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Repositorios/OrdemRepositorio.cs:5
- 36. `Laqus.Api.Services.ICustodiaService.Liquidar__sig_6c277b2ca923` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Services/CustodiaService.cs:2
- 37. `Laqus.Api.Handlers.ObterOrdemHandler.Handle__sig_c285ab83091d` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Handlers/CriarOrdemHandler.cs:20
- 38. `ng.PosicaoComponent.embedded` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · web/src/app/posicao.component.ts:10
- 39. `Laqus.Api.Contracts.LiquidacaoRequest` — estrutura · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Contracts/LiquidacaoRequest.cs:2
- 40. `Laqus.Api.Contracts.PosicaoDto` — estrutura · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Contracts/LiquidacaoRequest.cs:3
- 41. `Laqus.Api.Infra.ReconciliacaoJob.ExecuteAsync__sig_5d5a3ea75960` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Infra/ReconciliacaoJob.cs:4
- 42. `Laqus.Api.Repositorios.IProjetor__arity_1` — estrutura · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Repositorios/OrdemRepositorio.cs:16
- 43. `Laqus.Api.Repositorios.IProjetor__arity_2` — estrutura · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Repositorios/OrdemRepositorio.cs:21
- 44. `Laqus.Api.Repositorios.OrdemRepositorio.AoInserir__sig_6db6ad1b7836` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Repositorios/OrdemRepositorio.cs:48
- 45. `Laqus.Api.Repositorios.IProjetor__arity_1.Projetar__sig_c1e788e7fb53` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Repositorios/OrdemRepositorio.cs:18
- 46. `Laqus.Api.Repositorios.IProjetor__arity_2.Projetar__sig_8be5e6f6bf69` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Repositorios/OrdemRepositorio.cs:23
- 47. `Laqus.Api.Services.ICustodiaService.BuscarPosicao__sig_f8c6951e3c14` — auxiliar · risco baixo · ambiguidade baixo · impacto baixo · estado deterministico · Api/Services/CustodiaService.cs:2

## Inventário integral

- `Api/Consumers/LiquidacaoConsumer.cs` — triado · 2 nó(s) técnico(s) incluído(s) no plano
- `Api/Contracts/LiquidacaoRequest.cs` — triado · 2 nó(s) técnico(s) incluído(s) no plano
- `Api/Controllers/CustodiaController.cs` — triado · 3 nó(s) técnico(s) incluído(s) no plano
- `Api/Handlers/CriarOrdemHandler.cs` — triado · 6 nó(s) técnico(s) incluído(s) no plano
- `Api/Infra/ReconciliacaoJob.cs` — triado · 2 nó(s) técnico(s) incluído(s) no plano
- `Api/Laqus.Api.csproj` — preservado · inventariado sem nó: sem parser para .csproj
- `Api/Program.cs` — preservado · inventariado sem nó: fonte suportada
- `Api/Repositorios/OrdemRepositorio.cs` — triado · 18 nó(s) técnico(s) incluído(s) no plano
- `Api/Services/CustodiaService.cs` — triado · 6 nó(s) técnico(s) incluído(s) no plano
- `Dominio/Laqus.Dominio.csproj` — preservado · inventariado sem nó: sem parser para .csproj
- `README.md` — preservado · inventariado sem nó: sem parser para .md
- `web/src/app/posicao.component.ts` — triado · 4 nó(s) técnico(s) incluído(s) no plano
- `web/src/app/services/custodia.service.ts` — triado · 4 nó(s) técnico(s) incluído(s) no plano

## Avisos

- nenhum
