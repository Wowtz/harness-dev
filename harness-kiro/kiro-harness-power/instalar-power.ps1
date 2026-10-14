# instalar-power.ps1 — instala o servidor MCP do harness, o Power e os agents harness-dev / harness-consultor.
# Aditivo: não toca no instalar.ps1 principal nem em .harness/ (exceto copiar mcp_harness.py se -Repo for dado).
param([string]$Repo = "")
$ErrorActionPreference = "Stop"
$Aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
$KiroHome = if ($env:KIRO_HOME) { $env:KIRO_HOME } else { Join-Path $HOME ".kiro" }
$KiroHomeFwd = $KiroHome -replace "\\", "/"

# 1) dependência (pinada) e servidor
python -m pip install -q "mcp==2.2.0"
New-Item -ItemType Directory -Force (Join-Path $KiroHome "harness") | Out-Null
Copy-Item (Join-Path (Split-Path -Parent (Split-Path -Parent $Aqui)) "harness-core\mcp_harness.py") (Join-Path $KiroHome "harness\mcp_harness.py") -Force

# 2) power (com caminho absoluto no mcp.json)
$PowerDst = Join-Path $KiroHome "harness\power-harness"
if (Test-Path $PowerDst) { Remove-Item -Recurse -Force $PowerDst }
Copy-Item (Join-Path $Aqui "power-harness") $PowerDst -Recurse
$mcp = Get-Content (Join-Path $PowerDst "mcp.json") -Raw
$mcp = $mcp -replace "__KIRO_HOME__", $KiroHomeFwd
Set-Content (Join-Path $PowerDst "mcp.json") $mcp -Encoding UTF8

# 3) agents (com caminho absoluto no mcpServers)
New-Item -ItemType Directory -Force (Join-Path $KiroHome "agents") | Out-Null
foreach ($a in @("harness-dev.md", "harness-consultor.md")) {
  $c = Get-Content (Join-Path $Aqui "agents\$a") -Raw
  $c = $c -replace "__KIRO_HOME__", $KiroHomeFwd
  Set-Content (Join-Path $KiroHome "agents\$a") $c -Encoding UTF8
}

# 4) registrar repo (para harness_repos e para passar raiz quando o workspace não é o repo)
if ($Repo) {
  $Repo = (Resolve-Path $Repo).Path
  $reg = Join-Path $KiroHome "harness\repos.txt"
  if (-not (Test-Path $reg) -or -not (Select-String -Path $reg -SimpleMatch $Repo -Quiet)) { Add-Content $reg $Repo }
  if (Test-Path (Join-Path $Repo ".harness")) { Copy-Item (Join-Path (Split-Path -Parent (Split-Path -Parent $Aqui)) "harness-core\mcp_harness.py") (Join-Path $Repo ".harness\mcp_harness.py") -Force }
}

# 5) teste rápido: o servidor sobe e lista ferramentas?
$teste = @"
import asyncio, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def m():
    async with stdio_client(StdioServerParameters(command=sys.executable, args=[r'$($KiroHome)\harness\mcp_harness.py'])) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize(); t = await s.list_tools(); print('ferramentas:', len(t.tools))
asyncio.run(m())
"@
python -c $teste

Write-Host ""
Write-Host "ok. Falta UM passo manual no Kiro (uma vez):"
Write-Host "  Powers → Add Custom Power → Import power from a folder → $PowerDst"
Write-Host "Depois, no chat: /agent → harness-dev (trabalhar) ou harness-consultor (só perguntar)."
Write-Host "Abra uma conversa nova para recarregar agents e power."
