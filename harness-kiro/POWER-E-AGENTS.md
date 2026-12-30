# Power e agents do harness — o mapa como ferramenta

## O que muda

Até aqui o agente **lia** o mapa: grep no `catalogo.md`, abrir `arquitetura.md`, conferir `geracao` em três JSONs no preflight. Cada consulta gasta contexto e o modelo redescobre a cada turno onde as coisas estão.

Agora o mapa é **servidor MCP** (`mcp_harness.py`, stdio, local, só leitura). Duas ferramentas usam a rede: `harness_preflight` baixa a lista pública da CISA de falhas já usadas em ataque, e `harness_seguranca`, quando o assunto é um pacote, pergunta por ele ao registro público. `HARNESS_SEM_REGISTRO=1` desliga as duas. Quinze ferramentas, cada uma devolve só a resposta:

| ferramenta | responde |
|---|---|
| `harness_preflight` | gerados existem? geração bate entre catálogo/plano/deriva? HEAD/dirty conferem? envelope pendente? falha de pipeline? → `ok` / `obsoleto` com motivos |
| `harness_buscar` | símbolos por termos de negócio (vocabulário expande sinônimos), com arquivo:linha, rota/tópico, anotação, saúde, transversal |
| `harness_no` | tudo de um símbolo: anotação, regras, bases, registros, saúde, quem chega, para onde sai, gêmeos, fluxos em que aparece |
| `harness_fluxo` | roteiro forward (arquivo:linha por passo) + bloco curado de `fluxos-e2e.md` com confiança, hipóteses, fora-do-mapa |
| `harness_impacto` | dependentes por peso, profundidade limitada, e o que o grafo não vê |
| `harness_receita` | "como se cria um X aqui" por papel ou intenção, com exemplar real, esqueleto, registro, variantes por tecnologia, decisão humana; com `nome=<Novo>`, o esqueleto do tipo novo (arquivo, namespace, assinaturas, contrato ratificado do papel) |
| `harness_exemplo` | forma de referência de um papel (few-shot com "Não faça"): command, query, handlers, entidade, objeto de valor, eventos, producer, consumer, worker, job, repositório, cliente HTTP, options, testes… — aceita apelido (`IWorker`, `IProducer`) ou nome de tipo |
| `harness_arquitetura` | seções escolhidas de `arquitetura.md` (identidade, idioma, DI, patterns, perguntas, regras do time e contratos por papel ratificados — seção 8 — e propostos — seção 9) |
| `harness_indices` | chave, FK, UK e índices de uma tabela e de onde vêm (snapshot do EF, migração, SQL, modelo ou informado pelo humano); desconhecida → manda perguntar, com o SQL que lista os índices |
| `harness_regras_arquitetura` | regras de arquitetura do time e, com `inventario=true`, quem as viola hoje |
| `harness_saude` | tag de risco por porta/símbolo/host, ou top N |
| `harness_pendentes` | cobertura e contagem por seção; lista de uma seção |
| `harness_transversais` | middleware, filtros, behaviors, jobs, hubs — registro, escopo, ordem, efeito do mecanismo — e as armadilhas que mudam comportamento de longe (filtro global de consulta, `SaveChanges` sobrescrito, resiliência HTTP, serialização global…) |
| `harness_topologia` | o outro lado de um tópico/rota entre repositórios (`--federar`) |
| `harness_regras` | regras de negócio mapeadas que casam com um termo |
| `harness_trabalhos` | tarefas e vereditos; o bastão de uma |
| `harness_vocabulario` | expansão de um termo |
| `harness_repos` | repositórios instalados nesta máquina (para `raiz=`) |

Nada escreve. As decisões humanas continuam passando por `python .harness/arquitetura.py --canonico/--responder` no shell.

## Três formas de usar o mesmo servidor

**1. Power `harness-mapa`** — ativa por palavra-chave (endpoint, fluxo, impacto, receita, saúde, tópico, bug…). Quando ativa, carrega as ferramentas e quatro skills curtas que dizem *qual ferramenta quando*: `consultar-mapa`, `receitas-locais`, `explicar-fluxo`, `risco-e-impacto`. Funciona com o agente padrão do Kiro, sem trocar de agent. Custo quando inativo: zero.

**2. Agent `harness-dev`** — o desenvolvedor especializado. Ferramentas do mapa liberadas sem aprovação; `harness.md` sempre carregado; as skills do power disponíveis sob demanda. E o que importa: **o portão de escrita virou permissão**. Escrita em documentos humanos do harness é livre; escrita em gerados é negada de forma irreversível; em código do repositório a autorização é o plano aprovado, e o `validar_entrega.py` acusa o que sair da lista. Shell liberado, com lista de negados: `rm`, `git reset --hard`, escrita por comando e o `git commit`, `git push`, `gh pr create` e `glab mr create` diretos (o envio vai por `python .harness/enviar.py`, que confere dado sensível). `pip install` e `npm install` perguntam.

**3. Agent `harness-consultor`** — só leitura. Para `/explicar`, `/arquitetura`, `/saude`, `/impacto`. `fs_write` negado em tudo; shell só para os scripts do harness e git de leitura. Troque o modelo para Haiku em consultas simples: as ferramentas fazem o trabalho difícil.

## Instalar

```
PS> cd C:\Repos\kiro-harness
PS> .\instalar-power.ps1 -Repo C:\Repos\NOME-DO-REPO      # repita -Repo para cada repo
```
(`./instalar-power.sh /caminho/repo` em WSL/Linux.)

Faz: `pip install mcp==2.2.0`; copia `mcp_harness.py` para `~/.kiro/harness/`; gera `~/.kiro/harness/power-harness/` com caminho absoluto no `mcp.json`; copia `harness-dev.md` e `harness-consultor.md` para `~/.kiro/agents/`; registra o repo em `~/.kiro/harness/repos.txt`; sobe o servidor e confere que lista 15 ferramentas.

**Um passo manual, uma vez:** Kiro → Powers → *Add Custom Power* → *Import power from a folder* → `~/.kiro/harness/power-harness`. Depois abra uma conversa nova.

Os agents já trazem o servidor embutido (`mcpServers` inline), então funcionam **mesmo sem importar o power**. O power é para o agente padrão.

## Verificar

1. `/agent` → `harness-dev`. Pergunte: "quais endpoints existem?" — ele deve chamar `harness_buscar`/`harness_arquitetura`, não abrir arquivos.
2. Peça para alterar um método. Ele deve parar em `/reuso` e, se tentar escrever código antes do aprovado, o Kiro pergunta — é o `ask` da permissão.
3. Com o agente padrão, diga "como funciona o fluxo de liquidação?" — o power `harness-mapa` deve acender e as ferramentas aparecerem.

Se o servidor não sobe: `python ~/.kiro/harness/mcp_harness.py` no terminal deve ficar esperando (stdio); erro de import = `pip install mcp==2.2.0`. Se o workspace aberto não é o repo, passe `raiz=C:\Repos\...` nas ferramentas (ou o servidor usa o único repo registrado).

## O que fica como estava

`extrair.py`, `planejar_mapeamento.py`, `arquitetura.py`, `saude.py`, os steerings e os quatro agents de `/mapear` não mudam. Este pacote é aditivo: copia arquivos novos e escreve em `~/.kiro/`. O `instalar.ps1` principal não foi tocado; se quiser, acrescente `mcp_harness.py` à lista de scripts que ele copia para `.harness/`.

## Limites

- O servidor lê o que os scripts geram. Gerado obsoleto → `harness_preflight` avisa; as outras ferramentas não checam por conta própria.
- `harness_fluxo` e `harness_impacto` chamam `extrair.py` por subprocesso (segundos; sem modelo).
- Ativação do power por palavra-chave é decisão do Kiro, não sua; se não acender, o agent `harness-dev` é o caminho garantido.
- Campos de `mcpServers`/`permissions` seguem a referência de configuração do Kiro de setembro/2026; se o Kiro rejeitar um campo, o erro vem no carregamento do agent — me diga qual.
