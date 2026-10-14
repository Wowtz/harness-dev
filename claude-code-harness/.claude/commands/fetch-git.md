---
description: Atualiza o repositório (fetch/pull), regenera o mapa e corta o arquivo de órfãos
model: haiku
allowed-tools: Bash(git fetch:*), Bash(git pull --ff-only:*), Bash(git status:*), Bash(git log:*), Bash(python .harness/:*), Read, Glob, mcp__harness__harness_preflight
---

# /fetch-git — atualizar repositório, regenerar o mapa e controlar o crescimento do overlay

Tudo aqui é determinístico. Não analise, não explique, não abra artefatos gerados. Decida só por código de saída e pela linha de resumo do stdout; nunca use `2>&1`.

1. `git fetch --prune`, depois `git status -sb`.
   - Atrás e árvore limpa: `git pull --ff-only`.
   - Árvore suja ou histórico divergente: pare e diga isso em uma linha.
   - Sem novidade: siga (o passo 3 decide se regenera).
2. Se existir `.harness/eventos-*.jsonl` (use Glob), aplique cada um com `python .harness/planejar_mapeamento.py --aplicar-eventos <arquivo>` antes de regenerar (replanejar invalida envelope pendente). O planner apaga o envelope depois de aplicar. Se rejeitar um envelope (geração antiga), pare e reporte a mensagem: não apague nem force.
3. Rode em sequência, parando no primeiro código de saída diferente de 0:
   - `python .harness/extrair.py` (arquiva no `mapa-semantico.arquivado.jsonl` os eventos de símbolos que saíram do catálogo e devolve os que voltaram)
   - `python .harness/planejar_mapeamento.py`
   - `python .harness/arquitetura.py`
4. Corte de crescimento: `python .harness/extrair.py --podar-arquivo` (mantém só os últimos 2000 eventos do arquivo de órfãos; nunca toca o overlay ativo).
5. Confirme o resultado por `harness_preflight` — uma chamada devolve geração, HEAD, dirty e envelope pendente, e é a única leitura de mapa permitida aqui; abrir artefato gerado continua proibido. Se a MCP do harness não estiver na sessão, diga isso em uma linha e confie no código de saída dos scripts.
6. Falha: reporte as 3 últimas linhas do erro e pare. Se o erro for `ErroMigracaoAmbigua` ou `unrecognized arguments: --podar-arquivo`, diga: "harness desatualizado: rode `python C:\meusAgents\claude-code-harness\instalar.py --repo <este repositório>`". Não edite `.harness/*.py`, não tente contornar e não escolha por conta própria.

## Resposta (máximo 3 linhas)

- `HEAD <antes> → <depois>` (ou `sem novidade`); acrescente `N envelope(s) aplicado(s)` se o passo 2 aplicou.
- A linha de resumo do `extrair.py` (símbolos, deriva), a do `planejar_mapeamento.py` (`forte=… medio=… economico=…`) e o resultado do corte (`nada a podar` ou `N cortado(s)`).
- Erro, se houver, com o comando que falhou.
