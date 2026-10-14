# Pendentes — GERADO 2026-09-09 05:28Z (lista de trabalho do /mapear e do /topo; regenerado a cada extração e a cada pull)

## Cobertura
- nós de negócio anotados: 2/21 (9%)
- fluxos com confianca ≥ lido: 0/3 (0%)
- suspeitos (texto igual, código mudou — persistente até reler): regras 0 · anotações 0 · fluxos 0 · órfãs 0

## Regras suspeitas (0) — PRIORIDADE ZERO: regra escrita sobre método cujo corpo mudou. Reler; depois `--confirmar <símbolo>` ou editar o texto
- nenhuma

## Fluxos suspeitos (0) — algum símbolo do fluxo mudou de corpo
- nenhum

## Anotações suspeitas (0)
- nenhuma

## Anotações órfãs (0) — símbolo sumiu ou foi renomeado
- nenhuma

## Transversais sem anotação (1) — PRIMEIRO da fila: uma leitura serve a todos os fluxos. Lista completa e permanente em `transversais.md`
- `Laqus.Api.Infra.ReconciliacaoJob` [job, grau 0] — Api/Infra/ReconciliacaoJob.cs:2

## Grupos de métodos iguais (0) — mesma forma, nomes/literais diferentes. Anote o EXEMPLAR; os demais herdam com `[igual a X]`
(também é achado de manutenção: N cópias do mesmo bloco = N lugares para corrigir o mesmo bug)
- nenhum

## Sem anotação (19) — ordem de prioridade; o /mapear pega daqui, 20 por vez. `≈ X` = igual ao exemplar X: não leia, herde.
- `Laqus.Api.Infra.ReconciliacaoJob` [classe] — Api/Infra/ReconciliacaoJob.cs:2
- `Laqus.Api.Controllers.CustodiaController` [controller] — Api/Controllers/CustodiaController.cs:4
- `Laqus.Api.Controllers.CustodiaController.Liquidar__sig_6c277b2ca923` [endpoint] — Api/Controllers/CustodiaController.cs:14
- `Laqus.Api.Controllers.CustodiaController.Obter__sig_974cc5325873` [endpoint] — Api/Controllers/CustodiaController.cs:11
- `Laqus.Api.Handlers.ObterOrdemHandler` [handler] — Api/Handlers/CriarOrdemHandler.cs:16
- `Laqus.Api.Consumers.LiquidacaoConsumer` [mensageria] — Api/Consumers/LiquidacaoConsumer.cs:2
- `Laqus.Api.Services.CustodiaService` [servico] — Api/Services/CustodiaService.cs:3
- `ng.CustodiaService` [servico] — web/src/app/services/custodia.service.ts:5
- `Laqus.Api.Repositorios.OrdemRepositorio` [repositorio] — Api/Repositorios/OrdemRepositorio.cs:26
- `Laqus.Api.Consumers.LiquidacaoConsumer.Consume__sig_1ae3b510314e` [metodo] — Api/Consumers/LiquidacaoConsumer.cs:6
- `Laqus.Api.Handlers.CriarOrdemHandler.Handle__sig_30167d170012` [metodo] — Api/Handlers/CriarOrdemHandler.cs:9
- `Laqus.Api.Handlers.ObterOrdemHandler.Handle__sig_c285ab83091d` [metodo] — Api/Handlers/CriarOrdemHandler.cs:20
- `Laqus.Api.Repositorios.OrdemRepositorio.AoInserir__sig_6db6ad1b7836` [metodo] — Api/Repositorios/OrdemRepositorio.cs:48
- `Laqus.Api.Repositorios.OrdemRepositorio.Buscar__sig_76a05ac4682f` [metodo] — Api/Repositorios/OrdemRepositorio.cs:41
- `Laqus.Api.Repositorios.OrdemRepositorio.IAuditoriaOrdem.Registrar__sig_a8b1c6150605` [metodo] — Api/Repositorios/OrdemRepositorio.cs:46
- `Laqus.Api.Repositorios.OrdemRepositorio.Inserir__sig_bd681490c259` [metodo] — Api/Repositorios/OrdemRepositorio.cs:32
- `Laqus.Api.Repositorios.OrdemRepositorio.Projetar__sig_e2baa2e3d76f` [metodo] — Api/Repositorios/OrdemRepositorio.cs:43
- `Laqus.Api.Services.CustodiaService.BuscarPosicao__sig_f8c6951e3c14` [metodo] — Api/Services/CustodiaService.cs:8
- `Laqus.Api.Services.CustodiaService.Liquidar__sig_6c277b2ca923` [metodo] — Api/Services/CustodiaService.cs:9

## Fluxos abaixo de lido (3) — esqueleto em fluxos-e2e.md; confirmar lendo e trocar `confianca: lido`
- `Laqus.Api.Consumers.LiquidacaoConsumer` —   (confianca: gerado)
- `Laqus.Api.Controllers.CustodiaController.Liquidar__sig_6c277b2ca923` — POST /api/custodia/liquidar (confianca: gerado)
- `Laqus.Api.Controllers.CustodiaController.Obter__sig_974cc5325873` — GET /api/custodia/{x} (confianca: gerado)
