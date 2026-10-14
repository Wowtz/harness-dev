# Transversais — GERADO 2026-09-09 05:28Z (permanente; regenerado a cada extração)

**Ordem** = ordem de registro global = ordem de execução na pipeline (middleware: primeiro registrado, primeiro a rodar na entrada e último na saída; behaviors idem).
Nós que muitos fluxos atravessam. Detectados por **tipo** (pipeline, middleware, filtro, handler de exceção, job, validador, conversor — o framework invoca, ninguém chama)
ou por **grau** (top 2% em chamadores, ou ≥ 8). Anotar UMA vez; fluxos citam em `atravessa:`; quem os usa não os descreve.
Editar aqui não adianta — a anotação mora em `anotacoes.md` com a tag `[transversal]`.

## job (1)
- `Laqus.Api.Infra.ReconciliacaoJob` — Api/Infra/ReconciliacaoJob.cs:2 · grau 0 · **ordem 1**
  registrado em Api/Program.cs:6 · escopo: global · `builder.Services.AddHostedService<ReconciliacaoJob>();`
  _(sem anotação — está na fila do /mapear)_

## Registros por varredura de assembly (ativa TUDO do tipo, mesmo com nome esquisito)
- varredura:mediatr em Api/Program.cs:2 · `builder.Services.AddMediatR(cfg => cfg.RegisterServicesFromAssembly(typeof(Program).Assembly));`

