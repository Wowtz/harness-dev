#!/usr/bin/env bash
# instalar-power.sh — camada MCP do harness. Idempotente, aditivo, chamado pelo instalar.sh no final.
# NÃO toca em .harness/, steering/ nem nos agents de mapeamento. O servidor é <repo>/.harness/mcp_harness.py,
# publicado pelo instalador principal junto com o template. Dono único: harness-core/mcp_harness.py.
set -uo pipefail
AQUI="$(cd "$(dirname "$0")" && pwd)"
KIRO_HOME="${KIRO_HOME:-$HOME/.kiro}"
REPO="${1:-}"
PY="${PYTHON:-python3}"
diga() { [ "${SILENCIOSO:-0}" = "1" ] || echo "$@"; }

if ! "$PY" -c "import mcp" >/dev/null 2>&1; then
  diga "  instalando mcp==2.2.0"
  "$PY" -m pip install -q "mcp==2.2.0" >/dev/null 2>&1 ||
  "$PY" -m pip install -q --break-system-packages "mcp==2.2.0" >/dev/null 2>&1 ||
  "$PY" -m pip install -q --user "mcp==2.2.0" >/dev/null 2>&1 || true
fi
if ! "$PY" -c "import mcp" >/dev/null 2>&1; then
  diga "  aviso: 'mcp' não instalou. O harness funciona igual; só as ferramentas @harness ficam indisponíveis."
  diga "         resolva depois com: $PY -m pip install \"mcp==2.2.0\""
fi

if [ -d "$AQUI/power-harness" ]; then
  mkdir -p "$KIRO_HOME/harness"
  rm -rf "$KIRO_HOME/harness/power-harness"
  cp -r "$AQUI/power-harness" "$KIRO_HOME/harness/power-harness"
  # O servidor roda com cwd=${PLUGIN_ROOT}, então o script precisa existir DENTRO da pasta publicada
  # (mesma regra do instalar-power.ps1). Dono único: harness-core/mcp_harness.py, copiado aqui, nunca versionado.
  SERVIDOR="$(cd "$AQUI/../.." && pwd)/harness-core/mcp_harness.py"
  if [ -f "$SERVIDOR" ]; then
    cp "$SERVIDOR" "$KIRO_HOME/harness/power-harness/mcp_harness.py"
    cp "$(dirname "$SERVIDOR")/exemplos-padrao.md" "$KIRO_HOME/harness/power-harness/exemplos-padrao.md"
    diga "  servidor publicado no power (sincronizado do template)"
  else
    diga "  aviso: harness-core/mcp_harness.py não encontrado — o power ficará sem servidor"
  fi
  # no Linux/WSL o comando é python3
  sed -i 's|"command": "python"|"command": "python3"|' "$KIRO_HOME/harness/power-harness/mcp.json" 2>/dev/null || true
  diga "  power publicado em $KIRO_HOME/harness/power-harness"
fi

if [ -n "$REPO" ]; then
  REPO_ABS="$(cd "$REPO" 2>/dev/null && pwd || echo "$REPO")"
  mkdir -p "$KIRO_HOME/harness"
  grep -qxF "$REPO_ABS" "$KIRO_HOME/harness/repos.txt" 2>/dev/null || echo "$REPO_ABS" >> "$KIRO_HOME/harness/repos.txt"
  if [ -f "$REPO_ABS/.harness/mcp_harness.py" ] && "$PY" -c "import mcp" >/dev/null 2>&1; then
    "$PY" - <<PY 2>/dev/null || diga "  aviso: servidor @harness não subiu no teste — veja POWER-E-AGENTS.md, seção Verificar"
import asyncio, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def m():
    p = StdioServerParameters(command=sys.executable, args=[".harness/mcp_harness.py"], cwd="$REPO_ABS")
    async with stdio_client(p) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize(); t = await s.list_tools(); print("  servidor @harness: %d ferramentas" % len(t.tools))
asyncio.run(m())
PY
  fi
fi

diga ""
diga "camada MCP: agents 'harness-dev' e 'harness-consultor' já publicados pelo instalador principal."
diga "Falta UM passo manual no Kiro, uma vez por máquina (só para o agente PADRÃO usar o mapa):"
diga "  Powers -> Add Custom Power -> Import power from a folder -> $KIRO_HOME/harness/power-harness"
diga "Os dois agents funcionam sem esse passo. Abra conversa nova para recarregar."
