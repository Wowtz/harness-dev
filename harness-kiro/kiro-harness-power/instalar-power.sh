#!/usr/bin/env bash
# instalar-power.sh — instala o servidor MCP do harness, o Power e os agents harness-dev / harness-consultor. Aditivo.
set -euo pipefail
AQUI="$(cd "$(dirname "$0")" && pwd)"
KIRO_HOME="${KIRO_HOME:-$HOME/.kiro}"
REPO="${1:-}"
python3 -m pip install -q "mcp==2.2.0" 2>/dev/null || python3 -m pip install -q --break-system-packages "mcp==2.2.0" || python3 -m pip install -q --user "mcp==2.2.0"
mkdir -p "$KIRO_HOME/harness" "$KIRO_HOME/agents"
cp "$(cd "$AQUI/../.." && pwd)/harness-core/mcp_harness.py" "$KIRO_HOME/harness/mcp_harness.py"
rm -rf "$KIRO_HOME/harness/power-harness"; cp -r "$AQUI/power-harness" "$KIRO_HOME/harness/power-harness"
sed -i "s|__KIRO_HOME__|$KIRO_HOME|g" "$KIRO_HOME/harness/power-harness/mcp.json"
sed -i 's|"command": "python"|"command": "python3"|' "$KIRO_HOME/harness/power-harness/mcp.json"
for a in harness-dev.md harness-consultor.md; do
  sed -e "s|__KIRO_HOME__|$KIRO_HOME|g" -e 's|command: python$|command: python3|' "$AQUI/agents/$a" > "$KIRO_HOME/agents/$a"
done
if [ -n "$REPO" ]; then
  REPO="$(cd "$REPO" && pwd)"
  grep -qxF "$REPO" "$KIRO_HOME/harness/repos.txt" 2>/dev/null || echo "$REPO" >> "$KIRO_HOME/harness/repos.txt"
  [ -d "$REPO/.harness" ] && cp "$(cd "$AQUI/../.." && pwd)/harness-core/mcp_harness.py" "$REPO/.harness/mcp_harness.py"
fi
python3 - <<PY
import asyncio, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def m():
    async with stdio_client(StdioServerParameters(command=sys.executable, args=["$KIRO_HOME/harness/mcp_harness.py"])) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize(); t = await s.list_tools(); print("ferramentas:", len(t.tools))
asyncio.run(m())
PY
echo
echo "ok. Falta UM passo manual no Kiro (uma vez): Powers → Add Custom Power → Import power from a folder → $KIRO_HOME/harness/power-harness"
echo "Depois: /agent → harness-dev (trabalhar) ou harness-consultor (só perguntar). Abra conversa nova."
