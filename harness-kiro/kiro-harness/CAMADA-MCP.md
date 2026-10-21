# Camada MCP do harness — fundida no repositório principal

Este pacote é um **overlay** de `kiro-harness`: copie o conteúdo por cima do repositório e apague `kiro-harness-power`. Nada é substituído a não ser os dois instaladores, que ganharam um bloco no final.

## O que vai aonde

| arquivo | novo/alterado | quem publica |
|---|---|---|
| `harness-template/mcp_harness.py` | **novo** — o servidor MCP, dono único | `instalar.ps1` já copia `harness-template/*` → vira `<repo>/.harness/mcp_harness.py` |
| `agents/harness-dev.md` | **novo** | `instalar.ps1` já copia `agents/*` → `~/.kiro/agents/` |
| `agents/harness-consultor.md` | **novo** | idem |
| `power-harness/` (plugin.json, mcp.json, skills/) | **novo** | `instalar-power` copia para `~/.kiro/harness/power-harness` |
| `instalar-power.ps1` / `.sh` | **novo** | — |
| `instalar.ps1` | **alterado**: `-SemPower` no `param()` + 6 linhas antes de `"instalação concluída"` | — |
| `instalar.sh` | **alterado**: `--sem-power` + 4 linhas antes de `etapa "instalação concluída"` | — |

Os agents `mapear*`, os steering, o template e o pipeline **não foram tocados**.

### Antes de copiar
Apague as cópias soltas do servidor, que são resíduo da entrega anterior:
```
C:\Repos\mcp_harness.py
C:\Repos\kiro-harness\mcp_harness.py     (na raiz — o lugar certo é harness-template\)
C:\Repos\kiro-harness-power\             (pasta inteira)
```

## Instalar (um passo, como antes)

```
PS> cd C:\Repos\kiro-harness
PS> .\instalar.ps1 -Repo C:\Repos\NOME-DO-REPO
```
No fim aparece `camada MCP (@harness)` e, se tudo deu certo, `servidor @harness: 16 ferramentas`.
`-SemPower` (ou `--sem-power`) pula a camada. Se ela falhar, **a instalação do harness não falha**: o bloco é `try/catch` e o aviso diz para rodar `instalar-power.ps1` depois.

Um passo manual no Kiro, uma vez por máquina, **só se você quiser o mapa no agente padrão**: Powers → Add Custom Power → Import power from a folder → `~/.kiro/harness/power-harness`. Os dois agents novos funcionam sem isso.

## Por que o skew de versão morreu

O servidor não é global. Ele é `<repo>/.harness/mcp_harness.py`, copiado pelo mesmo instalador atômico que publica `extrair.py`, `planejar_mapeamento.py` e `arquitetura.py` — mesma geração, mesmo staging, mesma troca por rename. Agents e Power apontam para o caminho **relativo** `.harness/mcp_harness.py`, resolvido a partir da raiz do workspace. Original único: `harness-template/mcp_harness.py`.

## Multi-repo: `harness_usar`

Chame `harness_usar <caminho>` uma vez na sessão e todas as outras ferramentas herdam a raiz — sem repetir `raiz=` em cada chamada. `harness_repos` lista o que está registrado em `~/.kiro/harness/repos.txt` (o instalador registra cada `-Repo`). Ordem de resolução: `raiz` explícito → `harness_usar` → `HARNESS_ROOT` → pasta atual subindo → único repo registrado.

## Permissões do `harness-dev`: a lição do `/mapear` aplicada

A versão anterior usava allowlist estreita de shell. Errado, e pelo motivo que já estava escrito no seu `mapear.md`: comando legítimo imprevisto (`cmd /c`, `Get-Item`, `dotnet --info`, contar linha) vira aprovação, e aprovação em subagente não interativo **falha rápido** e derruba a tarefa. Agora:

- `shell: allow ["*"]`, com a defesa na lista de **negados** — `rm`, `Remove-Item`, `git reset --hard`, `git clean`, `git checkout -- `, `git restore`, `git push`, `git rebase`, `git commit`, `sudo`. `deny` é irreversível e vence qualquer `allow`; comando composto é dividido em `;` `&&` `||` `|` e cada pedaço é avaliado sozinho.
- `pip install` / `npm install` / `dotnet add package` ficam em **`ask`**, não `deny`: mudam o contrato do projeto, mas travar seria pior.
- `fs_write` em código do repositório: **`allow`** no `harness-dev`. O popup a cada arquivo não protegia uma reforma de centenas de arquivos; o freio mecânico é o `validar_entrega.py`, que sai `7` com arquivo alterado fora da lista de todo trabalho aprovado, e o agente para antes de escrever arquivo marcado `[confirmar]`.
- `fs_write` em gerados e no overlay: **`deny`**, irreversível.
- Documentos humanos do harness (`trabalhos/`, `anotacoes.md`, `regras.md`, `fluxos-e2e.md`, telemetria, panorama): `allow`.

O `harness-consultor` mantém allowlist estreita porque é interativo e não tem partição para derrubar: `fs_write` negado em tudo, shell só para `python .harness/*` e git de leitura, o resto `ask`.

## O que eu não fiz, e por quê

**`harness_aplicar_eventos` como ferramenta MCP.** A análise sugeriu, e o raciocínio é bom — tiraria o último shell do `/mapear`. Mas o agent `mapear` já tem `shell: allow ["*"]`, então não há atrito a remover ali; e um segundo caminho de escrita para `mapa-semantico.jsonl` é exatamente o tipo de contrato duplicado que produziu envelope inválido. O servidor nunca escreve em `mapa-semantico.jsonl`: grava eventos só no envelope (`harness_gravar_eventos`), e quem aplica é o planner, sob lock. Se um dia o `/mapear` rodar sob um agent com shell restrito, isso muda.

## Correções pontuais que ficaram na fila

Cada uma é independente; peça uma por vez.

1. `harness_fluxo` e `harness_impacto` chamam `extrair.py` por subprocesso. Confirmado que `--fluxo` e `--impacto` estão em `comandos_sem_extracao` (não regeneram), mas em repositório grande o start-up ainda custa. Alternativa: consultar `catalogo.json` em processo.
2. `harness_buscar` com `limite: 20` em repo grande pode bater no corte de 7000 caracteres. Falta paginação (`offset`).
3. O shim de import (`mcp.server.mcpserver` → fallback `mcp.server.fastmcp`) está verificado para `mcp==2.2.0`: o primeiro caminho é o certo, o segundo só serve para mcp 1.x. Se subir para 3.x, revalidar.
4. `plugin.json` do Power ainda não foi testado numa importação real do Kiro. Se a importação reclamar de campo, o erro aparece no painel de Powers.
5. `POWER-E-AGENTS.md` (documento anterior) descreve a instalação em dois repositórios; está superado por este arquivo.
