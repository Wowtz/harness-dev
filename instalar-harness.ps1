# Instala Kiro + Claude em todos os repos e roda o pipeline uma vez por repo.
#
# Ordem NAO e indiferente: os dois instaladores escrevem no mesmo .harness/, e o
# pipeline do Claude e superset estrito do Kiro (mesmas funcoes e flags, mais
# --cabecalho-onda, o help de --so-deriva e tres ferramentas MCP). Kiro primeiro,
# Claude por ultimo: assim o superset vence e os dois harnesses rodam codigo que
# serve aos dois. Invertido, o /mapear do Claude chamaria --cabecalho-onda num
# planner que nao o tem.
#
# O extrair roda uma vez so por repo, depois dos dois instaladores, e junto do
# planejar e do arquitetura — extrair sozinho deixa plano e deriva em geracoes
# diferentes, que e exatamente o que o preflight da secao 0 recusa.

# Os instaladores sao procurados AO LADO deste script, nao num caminho fixo: assim
# o mesmo arquivo serve no clone do git e no zip do empacotar.py descompactado em
# qualquer pasta de qualquer maquina.
param(
  [string]$Raiz = "C:\Repo",
  [string]$Kiro = (Join-Path $PSScriptRoot "harness-kiro\kiro-harness\instalar.ps1"),
  [string]$Claude = (Join-Path $PSScriptRoot "claude-code-harness\instalar.py"),
  [switch]$SemKiro,
  [switch]$SemPipeline,
  # Repassado ao instalador do Kiro: descarta de propósito envelopes pendentes.
  [switch]$IgnorarEnvelopesPendentes,
  # Seu nome: registra as regras de arquitetura recomendadas (harness-core\regras-recomendadas.json, regime
  # "nao piora") como decisao sua, em cada repo. Regra ja registrada, ativa ou desativada, nunca e sobrescrita.
  [string]$Quem = "",
  # Com -Quem: instala sem registrar as regras recomendadas.
  [switch]$SemRegras
)

$ErrorActionPreference = "Continue"
$env:PYTHONIOENCODING = "utf-8"

$instaladores = @($Claude)
if (-not $SemKiro) { $instaladores += $Kiro }
foreach ($instalador in $instaladores) {
  if (-not (Test-Path $instalador)) {
    throw "instalador nao encontrado: $instalador. harness-core, claude-code-harness e harness-kiro precisam estar juntos, ao lado deste script."
  }
}

$repos = Get-ChildItem -Path $Raiz -Directory | Where-Object { Test-Path (Join-Path $_.FullName ".git") }
Write-Host "repos encontrados: $($repos.Count)" -ForegroundColor Cyan

$resultado = @()

foreach ($r in $repos) {
  $nome = $r.Name
  $caminho = $r.FullName
  Write-Host ""
  Write-Host "=============== $nome ===============" -ForegroundColor Cyan
  $linha = [ordered]@{ repo = $nome; kiro = "-"; claude = "-"; extrair = "-"; planejar = "-"; arquitetura = "-"; regras = "-" }

  if (-not $SemKiro) {
    Write-Host "-- kiro" -ForegroundColor Yellow
    $extraKiro = @()
    if ($IgnorarEnvelopesPendentes) { $extraKiro += "-IgnorarEnvelopesPendentes" }
    & powershell -NoProfile -ExecutionPolicy Bypass -File $Kiro -Repo $caminho @extraKiro
    $linha.kiro = if ($LASTEXITCODE -eq 0) { "ok" } else { "FALHA($LASTEXITCODE)" }
  }

  Write-Host "-- claude" -ForegroundColor Yellow
  # O Claude roda por ultimo, entao e ele quem registra as regras: o .harness e o mesmo para os dois clientes.
  $extraClaude = @()
  if ($Quem -and -not $SemRegras) { $extraClaude += @("--quem", $Quem) }
  & python $Claude --repo $caminho @extraClaude
  $linha.claude = if ($LASTEXITCODE -eq 0) { "ok" } else { "FALHA($LASTEXITCODE)" }
  if ($Quem -and -not $SemRegras) { $linha.regras = "por $Quem" }

  # O instalador do Kiro ja roda extrair -> planejar -> arquitetura por conta
  # propria, e os dois extrair.py divergem em 6 linhas de help e nada mais, entao
  # o catalogo que ele produz e o mesmo que o Claude produziria. Repetir aqui
  # seria extrair duas vezes o mesmo repo. So rodamos o pipeline quando o Kiro
  # nao rodou.
  $precisaPipeline = (-not $SemPipeline) -and $SemKiro
  if ($precisaPipeline) {
    Push-Location $caminho
    foreach ($etapa in @("extrair", "planejar_mapeamento", "arquitetura")) {
      Write-Host "-- $etapa" -ForegroundColor Yellow
      $extraEtapa = @()
      if ($IgnorarEnvelopesPendentes -and $etapa -ne "arquitetura") { $extraEtapa += "--ignorar-envelopes-pendentes" }
      & python ".harness\$etapa.py" @extraEtapa
      $chave = if ($etapa -eq "planejar_mapeamento") { "planejar" } else { $etapa }
      $linha.$chave = if ($LASTEXITCODE -eq 0) { "ok" } else { "FALHA($LASTEXITCODE)" }
      if ($LASTEXITCODE -ne 0) {
        Write-Host "   pipeline interrompido para $nome" -ForegroundColor Red
        break
      }
    }
    Pop-Location
  } elseif (-not $SemKiro) {
    $linha.extrair = "kiro"; $linha.planejar = "kiro"; $linha.arquitetura = "kiro"
  }

  $resultado += [pscustomobject]$linha
}

Write-Host ""
Write-Host "=============== RESUMO ===============" -ForegroundColor Cyan
$resultado | Format-Table -AutoSize
if (-not $Quem -and -not $SemRegras) {
  Write-Host "regras recomendadas nao registradas: rode de novo com -Quem `"Seu Nome`" (ou, num repo, python .harness\arquitetura.py --regras-recomendadas --quem `"Seu Nome`")" -ForegroundColor Yellow
}
Write-Host "seguranca: uma vez por mes, python `"$(Join-Path $PSScriptRoot 'harness-core\seguranca.py')`" --atualizar; varrer tudo: o mesmo comando com --pasta `"$Raiz`" (rode uma vez: e o que faz o aviso de falha explorada valer para todos)" -ForegroundColor Yellow
