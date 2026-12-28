# harness-dev

Harness pessoal para Claude Code e Kiro: mapa determinístico do repositório, portão de escrita e régua de código (Clean Architecture da Microsoft, SOLID, Clean Code, YAGNI e DRY — arquivo criado ou tocado sai no padrão). Varre repositórios atrás de falha de segurança e mantém a base local de CVEs e fragilidades em dia (`harness-core/seguranca.py`). O agente faz commit, push e PR/MR por um caminho só, que barra dado sensível (`harness-core/enviar.py`).

| Pasta | O que é |
|---|---|
| `harness-core/` | núcleo agnóstico de cliente: extrator, planner, validador, servidor MCP e contratos de `.harness/` (versão em `nucleo.json`) |
| `claude-code-harness/` | camada Claude Code (`CLAUDE.md`, commands, agents, skills, hooks) e o instalador `instalar.py` |
| `harness-kiro/kiro-harness/` | camada Kiro (steering, agents, power) e os instaladores `instalar.ps1`/`instalar.sh` |
| `instalar-harness.ps1` | instala Kiro + Claude em todos os repositórios git de uma pasta |

`harness-kiro/kiro-harness-power/` e `harness-kiro/patch-corrigido/` são cópias antigas que nenhum instalador lê; não entram no pacote.

## Desenvolver

Edite aqui, no git. Mudou algo em `harness-core/`: suba `versao` em `harness-core/nucleo.json` (o instalador nunca rebaixa o núcleo instalado). Antes de commitar:

```
python claude-code-harness/testar_validar_entrega.py
python claude-code-harness/testar_envelope.py
python claude-code-harness/testar_mcp.py
python claude-code-harness/testar_seguranca.py
python claude-code-harness/testar_fragilidades.py    # os detectores, em tabela
python claude-code-harness/testar_envio.py
python claude-code-harness/.claude/hooks/testar_portao.py
python harness-kiro/testar_portao.py            # precisa de PyYAML
```

Alterou o harness direto no pacote descompactado (`C:\meusAgents`)? Traga de volta antes de editar aqui, ou a próxima instalação a partir do git apaga o que foi feito lá. O script compara pacote, repositório e o commit de onde o pacote saiu; conflito vai para `pacote-conflitos/`:

```
python ferramentas/trazer_instalado.py --pacote C:\meusAgents            # mostra
python ferramentas/trazer_instalado.py --pacote C:\meusAgents --aplicar  # copia
```

## Levar para outra máquina sem git

```
python empacotar.py            # dist/harness-<versão>-<commit>-<data>.zip
```

O zip traz só o que os instaladores usam, um `LEIA-ME.md` com os passos e um `MANIFESTO.sha256`. Na máquina de destino, descompacte (ex.: `C:\meusAgents`) e rode:

```
powershell -NoProfile -ExecutionPolicy Bypass -File C:\meusAgents\instalar-harness.ps1 -Raiz C:\Repo -Quem "Seu Nome"
```

`instalar-harness.ps1` acha os instaladores ao lado dele, então funciona igual no clone e no zip. `-Quem` registra em seu nome as regras de arquitetura recomendadas (`harness-core/regras-recomendadas.json`, regime **não piora**: arquivo novo cumpre inteiro, existente tocado não aumenta as ocorrências); sem ele a instalação é a mesma e só não registra. Detalhe e como desligar uma regra: o `LEIA-ME.md` do pacote.
