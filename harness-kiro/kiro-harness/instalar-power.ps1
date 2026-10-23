# instalar-power.ps1 — camada MCP do harness. Idempotente, aditivo, chamado pelo instalar.ps1 no final.
# NÃO toca em .harness/, em steering/ nem nos agents de mapeamento: o instalar.ps1 já publica tudo isso.
# Faz três coisas:
#   1. instala a dependência do servidor (mcp), pinada;
#   2. publica power-harness/ em $KiroHome\harness\power-harness (é a pasta que o Kiro importa como Power);
#   3. registra o repositório em $KiroHome\harness\repos.txt (usado por harness_repos / harness_usar).
# O servidor em si é <repo>\.harness\mcp_harness.py, copiado pelo instalar.ps1 junto com o template. Dono único:
# harness-core\mcp_harness.py. Não existe cópia global concorrente.
param([string]$Repo = "", [switch]$Silencioso)
$ErrorActionPreference = "Stop"
$Aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
$KiroHome = if ($env:KIRO_HOME) { $env:KIRO_HOME } else { Join-Path $HOME ".kiro" }
function Diga($m) { if (-not $Silencioso) { Write-Host $m } }

# 1. dependência
$temMcp = $false
try { python -c "import mcp" 2>$null; $temMcp = ($LASTEXITCODE -eq 0) } catch { }
if (-not $temMcp) {
  Diga "  instalando mcp==2.2.0"
  python -m pip install -q "mcp==2.2.0" 2>$null
  if ($LASTEXITCODE -ne 0) { python -m pip install -q --user "mcp==2.2.0" 2>$null }
}
try { python -c "import mcp" 2>$null; $temMcp = ($LASTEXITCODE -eq 0) } catch { }
if (-not $temMcp) {
  Diga "  aviso: 'mcp' não instalou. O harness funciona igual; só as ferramentas @harness ficam indisponíveis."
  Diga "         resolva depois com: python -m pip install `"mcp==2.2.0`""
}

# 2. power (a pasta que o Kiro importa)
$PowerSrc = Join-Path $Aqui "power-harness"
$PowerDst = Join-Path $KiroHome "harness\power-harness"
if (Test-Path $PowerSrc) {
  New-Item -ItemType Directory -Force (Join-Path $KiroHome "harness") | Out-Null
  if (Test-Path $PowerDst) { Remove-Item $PowerDst -Recurse -Force }
  Copy-Item $PowerSrc $PowerDst -Recurse -Force
  # O servidor roda com cwd=${PLUGIN_ROOT} (o schema do Agent Plugins não permite apontar cwd para o repo),
  # então o script precisa existir DENTRO da pasta publicada. Dono único continua sendo
  # harness-core\mcp_harness.py: a cópia é feita aqui, no install, e nunca versionada em power-harness\.
  $ServidorSrc = Join-Path (Split-Path -Parent (Split-Path -Parent $Aqui)) "harness-core\mcp_harness.py"
  if (Test-Path $ServidorSrc) {
    Copy-Item $ServidorSrc (Join-Path $PowerDst "mcp_harness.py") -Force
    Copy-Item (Join-Path (Split-Path -Parent $ServidorSrc) "exemplos-padrao.md") (Join-Path $PowerDst "exemplos-padrao.md") -Force
    Diga "  servidor publicado no power (sincronizado do template)"
  } else {
    Diga "  aviso: harness-core\mcp_harness.py nao encontrado — o power ficara sem servidor"
  }
  Diga "  power publicado em $PowerDst"
}

# 3. registro do repositório (para harness_repos e harness_usar)
if ($Repo) {
  try { $RepoAbs = (Resolve-Path $Repo).Path } catch { $RepoAbs = $Repo }
  $Reg = Join-Path $KiroHome "harness\repos.txt"
  $atual = if (Test-Path $Reg) { Get-Content $Reg } else { @() }
  # Sem BOM: Add-Content/Out-File -Encoding UTF8 no PowerShell 5.1 grava BOM, e o
  # BOM entrava na primeira linha como parte do caminho ("\ufeffC:\Repos\..."),
  # que nunca existe. O servidor também tira o BOM na leitura, defensivamente.
  $atual = @($atual | ForEach-Object { $_.TrimStart([char]0xFEFF) })
  if ($atual -notcontains $RepoAbs) {
    $todos = @($atual | Where-Object { $_ }) + $RepoAbs
    [IO.File]::WriteAllLines($Reg, $todos, (New-Object Text.UTF8Encoding $false))
  }
}

# 4. teste: o servidor do repo sobe e lista ferramentas?
if ($Repo -and $temMcp -and (Test-Path (Join-Path $Repo ".harness\mcp_harness.py"))) {
  $t = @"
import asyncio, sys, os
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def m():
    p = StdioServerParameters(command=sys.executable, args=['.harness/mcp_harness.py'], cwd=r'$Repo')
    async with stdio_client(p) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize(); t = await s.list_tools(); print('  servidor @harness: ' + str(len(t.tools)) + ' ferramentas')
asyncio.run(m())
"@
  try { python -c $t } catch { Diga "  aviso: servidor @harness não subiu no teste — veja POWER-E-AGENTS.md, seção Verificar" }
}

Diga ""
Diga "camada MCP: agents 'harness-dev' e 'harness-consultor' já publicados pelo instalador principal."
Diga "Falta UM passo manual no Kiro, uma vez por máquina (só para o agente PADRÃO usar o mapa):"
Diga "  Powers -> Add Custom Power -> Import power from a folder -> $PowerDst"
Diga "Os dois agents funcionam sem esse passo. Abra conversa nova para recarregar."
