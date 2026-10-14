# Kiro Harness

O Kiro Harness mantém um mapa local integral do repositório e conduz exploração, decisões, planejamento, aprovação humana e implementação sem varredura indiscriminada nem escrita sem controle.

O mapeamento é AST-first: cada fonte suportada é parseada exatamente uma vez pelo tree-sitter, e a mesma árvore é reutilizada para inventário, símbolos, relações, sinais e métricas. O planner usa essa fotografia técnica para separar o trabalho por capacidade de modelo, e o `/mapear` começa pelas âncoras que podem reclassificar o restante. Arquivos sem parser e ruído continuam no inventário para preservar segurança de leitura entre sessões.

Documentação complementar: [instalação](INSTALAR.md), [manual de operação](COMO-USAR.md) e [passo a passo](PASSO-A-PASSO.md).

## 1. Instalação rápida

### Windows PowerShell

```powershell
Set-Location C:\Repos\kiro-harness
.\instalar.ps1 -Repo "C:\Repos\meu-repositorio" -AtualizarModelo
```

### Linux, macOS ou Git Bash

```bash
./instalar.sh /caminho/do/repositorio --atualizar-modelo
```

O alvo precisa conter `.git`. A opção de atualização autoriza substituir steerings e agents globais gerenciados que estejam divergentes. Sem ela, arquivos globais divergentes são preservados; uma instalação ausente ainda é criada.

O instalador publica:

- o núcleo em `<repo>/.harness/`;
- os comandos em `${KIRO_HOME:-~/.kiro}/steering/`;
- `mapear-forte`, `mapear-medio`, `mapear-economico` e `mapear-excepcional` em `${KIRO_HOME:-~/.kiro}/agents/`;
- hooks locais `post-merge` e `post-checkout`, quando não existe hook alheio.

Abra uma conversa nova no Kiro após instalar ou atualizar para recarregar steerings e agents.

## 2. Atualização atômica e migração

Toda instalação ou atualização local é montada em staging no mesmo repositório. Antes de trocar a pasta ativa, o instalador:

1. copia somente o contrato atual;
2. preserva conhecimento humano, trabalhos e o par topológico válido;
3. copia `catalogo.json` e `estado-docs.json` ativos somente como insumos transitórios de migração;
4. normaliza os textos preservados para UTF-8;
5. instala dependências e executa `py_compile`;
6. executa `extrair → planejar_mapeamento → arquitetura` no staging — o extrator substitui os dois insumos transitórios por artefatos atuais;
7. valida catálogo e plano schema 2 estrito, `parse_health`, métricas AST locais/agregadas, geração completa, cobertura integral de nós/hashes/inventário, IDs globais únicos e identidade C# assinada válida;
8. valida `topologia-repos.json` + `topologia-repos.md` como par indivisível schema 2 quando preservado;
9. troca `.harness` por rename no mesmo volume.

Falha antes da troca deixa a instalação ativa intacta. Falha durante a troca restaura a pasta anterior. Depois de sucesso, a pasta substituída é removida imediatamente: não ficam `backups/`, `.old`, staging ou retiring persistentes. `catalogo.json` e `estado-docs.json` copiados da instalação ativa nunca são publicados como legado: servem apenas de baseline para a execução que os regrava no staging.

### O que atravessa a migração

São preservados como conhecimento:

- `anotacoes.md`, `regras.md` e `fluxos-e2e.md`;
- `vocabulario.md` e `vocabulario-pendente.md`;
- `jira.md`;
- `decisoes-arquitetura.json`;
- `mapa-semantico.jsonl`;
- `erros-extrator.md`;
- `topologia-repos.json` + `topologia-repos.md`, sempre juntos e somente como par schema 2 válido;
- tarefas `trabalhos/*.md`;
- transcrições `transcricoes/*.md`.

`trabalhos/README.md` e `transcricoes/README.md` são sempre substituídos pela versão atual do pacote. Catálogo, estado documental, plano, arquitetura, panorama, saúde, telemetria e outros estados gerados não são transportados como saída da instalação anterior: catálogo e estado ativos entram apenas como baseline transitório, e todos são reconstruídos no formato vigente. A instalação publica somente schema 2 estrito; entrada schema 1 é rejeitada.

Na normalização do overlay, uma classificação histórica que declare `modelo=claude-opus-5` sem `agente=mapear-excepcional`, `escalonado_por_modelo=claude-sonnet-5` e `motivo_escalonamento` não vazio preserva a classificação e toda a provenance restante, remove somente o claim de modelo não comprovado e recebe uma evidência explícita de migração. Eventos Opus com os três comprovantes permanecem intactos; repetir a atualização não duplica a nota.

## 3. Pipeline do mapa

No uso normal:

```powershell
python .harness\extrair.py
python .harness\planejar_mapeamento.py
python .harness\arquitetura.py
```

| Etapa | Responsabilidade | Não faz |
|---|---|---|
| `extrair.py` | faz um parse tree-sitter por fonte, reutiliza a árvore e publica inventário, símbolos, contratos, sinais, relações, saúde do parse e métricas AST | não atribui significado de negócio |
| `planejar_mapeamento.py` | valida o catálogo AST-first, classifica por métricas/heurística, aplica overlay transacional e monta filas/modelos | não lê código com LLM nem altera catálogo/documentos humanos |
| `arquitetura.py` | valida catálogo/plano/topologia e publica a visão arquitetural determinística | não classifica por modelo nem chama LLM |

Schema 2 é estrito em todo o pipeline. O objeto de geração completo é `{id, origem, head, dirty, catalogo_hash}` e deve ser igual entre catálogo, plano e deriva. Quando `origem=git`, `head` e `dirty` precisam coincidir com o repositório observado; quando `origem=catalogo`, ambos são `null`.

O catálogo publica:

- `inventario_arquivos[*].parse_health` e `inventario_arquivos[*].metricas_ast`;
- `nos[*].metricas_ast` local;
- `nos[*].metricas_ast_agregadas_dos_filhos` em containers;
- `metricas_ast_agregadas` na raiz.

As métricas incluem condicionais, loops, exceções, throws, cálculos, operadores/booleanos, literais, chamadas, awaits, yields, retornos, atribuições, profundidade de controle, complexidade ciclomática, corpo/declaratividade, origem e side effects HTTP/outros. O plano projeta essas evidências como `saude_parse.arquivos[*].parse_health`, `metricas_ast_local` e `metricas_ast_filhos`.

Cada nó C# `metodo`/`endpoint` traz `nome`, `dono`, `id_base` e `assinatura` como strings não vazias; implementação explícita pode inserir o qualificador de interface entre dono e nome. O ID exato é `<id_base>__sig_<sha256(assinatura UTF-8)[:12]>`. TypeScript e TSX assinam callables pela mesma regra, porque também têm overload. JavaScript e Python nunca assinam: ali o marcador `__sig_` denuncia identidade inválida. IDs são globalmente únicos em qualquer linguagem.

Membro de tipo literal anônimo não pendura no escopo nomeado mais próximo: o literal recebe identidade derivada do próprio conteúdo, `__tipo_<membros>_<sha256(texto)[:12]>`, e seus campos ficam sob ela. Ocorrências textualmente iguais no mesmo escopo colapsam num único nó com várias `declaracoes`, e o mesmo vale para declaration merging do TypeScript, em que a mesma interface é declarada mais de uma vez. Corpo do alias nomeado continua direto sob o alias, sem segmento sintético.

A fixture `exemplo/` deve ser regenerada pelo pipeline completo, sem publicar uma fotografia parcial:

```powershell
python ..\harness-template\extrair.py --raiz . --harness-dir .harness
python ..\harness-template\planejar_mapeamento.py --raiz . --harness-dir .harness
python .harness\arquitetura.py
```

Os hooks locais executam a mesma sequência após merge e checkout. Se o triplete não terminar, criam `.harness/falha-pipeline.md` e retornam sem bloquear o Git; os comandos devem tratar catálogo/plano/arquitetura como potencialmente mistos até uma execução manual completa remover o marcador. Se já existir um hook não gerenciado, o instalador não o sobrescreve e mostra a sequência que deve ser acrescentada manualmente.

### Inventário integral

O catálogo schema 2 contém `inventario_arquivos` e `nos`. O plano contém um item para cada nó e repete o inventário integral. Arquivo sem parser ou sem nó técnico continua registrado com estado, motivo, saúde de parse e métricas disponíveis; ruído preserva identidade, hash, arquivo, literais e relações conhecidas. Cobertura `0/0` é exibida como `0%`, sem divisão inválida nem falsa completude.

## 4. `/mapear` adaptativo strong-first

```text
/mapear
```

Uma invocação tenta concluir a campanha publicada pelo planner. O primeiro tier não vazio em `forte → medio → economico` define o modelo da campanha; determinístico não chama modelo. Cada onda usa até quatro partições paralelas do mesmo tier:

| tier | custom agent | modelo | alvo por partição | tolerância máxima por partição |
|---|---|---|---:|---:|
| forte | `mapear-forte` | `claude-sonnet-5` | 120.000 tokens estimados | 150.000 tokens estimados |
| medio | `mapear-medio` | `claude-sonnet-5` | 120.000 tokens estimados | 150.000 tokens estimados |
| economico | `mapear-economico` | `claude-haiku-4.5` | 120.000 tokens estimados | 150.000 tokens estimados |
| deterministico | nenhum | sem modelo | resolvido pelo planner | resolvido pelo planner |

A matriz AST-first mantém estrutura declarativa pura, parse íntegro, baixo impacto e construtor `somente_di` no determinístico; metadado/default/nullability declarativo no econômico; branch, getter calculado, validação/throw, cálculo, side effect, await/yield, estado e teste comportamental no Sonnet. Parse suspeito nunca cai em econômico/determinístico: o piso é médio, ou forte com risco/impacto alto. Nome `Controller`/`Repository` não promove tier sozinho.

`mapear-excepcional` usa `claude-opus-5` com alvo de 120.000 tokens estimados e reserva/tolerância até o máximo de 150.000, somente após investigação Sonnet. O escalonamento e o evento Opus exigem `escalonado_por_modelo=claude-sonnet-5` e `motivo_escalonamento`; tamanho, erro, timeout ou indisponibilidade nunca acionam Opus. Ele é sequencial e fica fora das quatro partições concorrentes.

O custo local é `ceil(caracteres / 3)`: uma estimativa determinística de planejamento, não contagem exata de tokens do runtime nem promessa de payload real. Não há limite fixo de símbolos. Classes/unidades permanecem inteiras; a próxima que não couber no máximo é adiada. Somente unidade oversized pode ser fragmentada, e símbolo individual oversized fica isolado e sinalizado.

Quando forte é o primeiro tier não vazio, suas âncoras maximizam diversidade de domínio e arquivo antes dos itens baratos. Após cada onda, o agente principal persiste, faz checkpoint e recalcula plano e arquitetura.

Os quatro custom agents são leitores e propõem um envelope schema 2 em memória. Cada `contexto_relacionado` usa exatamente `simbolo`, `hash`, `direcao`, `tipo_aresta`, `peso`, `origem` e `motivo`. Se os agents não estiverem disponíveis, preserve campanha, tier, unidades, ondas, partições, custos estimados, alvos e máximos em fila manual sem trocar capacidade ou modelo.

### Overlay e ingestão transacional

O envelope contém exatamente:

```text
{"schema_version":2,"geracao_catalogo":"<id>","campanha_id":"<id>"}
{"unidade_id":"<id>","simbolo":"<id assinado>","hash":"<sha256>","tipo":"classificacao", ...}
{"unidade_id":"<id>","simbolo":"<id assinado>","hash":"<sha256>","tipo":"classificacao", ...}
```

O agente principal lê a onda em `campanha-atual.jsonl`, nunca o `plano-mapeamento.json` inteiro. Cada partição tem seu próprio envelope, gravado pelo subagente daquela partição e aplicado assim que ela volta:

```text
.harness/eventos-<campanha_id>-onda-<indice>-p<particao>.jsonl
python .harness/planejar_mapeamento.py --aplicar-eventos <envelope da partição>
```

Escrita fora de `<repo>/.harness/` é proibida, inclusive `%TEMP%`. Arquivo por unidade, por partição ou por símbolo é violação de contrato: fura a escrita centralizada, obriga aprovação manual repetida e derruba a campanha por contexto.

O planner revalida envelope, eventos, geração completa, HEAD/dirty, campanha, unidade, símbolo e hash; sob `mapa-semantico.jsonl.lock`, aplica as unidades íntegras e retém no envelope as com defeito, listando todos os erros de uma vez. Append manual em `mapa-semantico.jsonl` é inválido. Para um mesmo `simbolo + hash`, o último evento válido prevalece:

- `revisado=true`: o corpo foi efetivamente lido; o item sai da fila de modelo;
- `revisado=false`: houve roteamento ou reclassificação indireta; o item permanece pendente na fila recalculada;
- hash antigo nunca classifica o corpo atual;
- símbolo determinístico não chama modelo;
- decisão humana aberta não pode ser convertida em item revisado.

Fora do overlay, o planner resolve mais dois casos sozinho, e nenhum deles se passa por leitura:

- `estado=estrutural`: contrato declarativo materializado do parser (tipo, opcionalidade, default, decorators). Afirma forma, não comportamento;
- `estado=herdado`: corpo com hash idêntico ao de um exemplar já lido. Afirma comportamento, nunca contexto, e publica `herdado_de` como `<exemplar>@<hash>`. Se o corpo mudar, o hash muda e a herança cai sozinha na geração seguinte.

`plano-mapeamento.md` publica a cobertura em buckets exaustivos — `lido`, `herdado`, `estrutural`, `deterministico`, `pendente` — e o **marco de suficiência**: com as âncoras de tier forte resolvidas, o mapa já responde comportamento de risco, e médio/econômico passam a ser varredura opcional. O instalador falha se os buckets não fecharem com o total de itens ou se um item `herdado` não tiver `herdado_de` casando com exemplar e hash do catálogo atual.

## 5. Artefatos do mapeamento

| Arquivo | Tipo | Papel |
|---|---|---|
| `catalogo.json` / `catalogo.md` | gerado | identidade técnica, hashes, parse health, métricas AST, contratos, sinais, relações e inventário |
| `modelos-mapeamento.json` | gerenciado | modelos, ordem e capacidades canônicas por tier |
| `taxonomia-mapeamento.md` | gerenciado | classes, tiers, eixos e contrato do overlay |
| `mapa-semantico.jsonl` | persistente, append-only | classificações aplicadas transacionalmente por símbolo+hash |
| `plano-mapeamento.json` / `.md` | gerado | itens, filas, campanha, unidades, ondas, partições, capacidades, coberturas, cobertura semântica por procedência com marco de suficiência, e inventário |
| `campanha-atual.jsonl` | gerado | handoff indexado da onda corrente: linha 1 com o índice `partição → range de linhas`, uma unidade de leitura por linha depois, com símbolos, hash, contexto, custos, provenance e caminho do envelope |
| `reclassificacoes.md` | gerado | diferenças de classe/tier/risco/ambiguidade/impacto entre planos |
| `telemetria-mapeamento.jsonl` | gerado | execuções do planner e tamanhos de fila |
| `arquitetura.md` | gerado | visão determinística compatível com catálogo e plano atuais |
| `topologia-repos.json` / `.md` | gerado, par indivisível | federação schema 2; JSON estruturado e Markdown derivado |
| `anotacoes.md`, `regras.md`, `fluxos-e2e.md` | curado | conhecimento confirmado usado pelos demais comandos |
| `pendentes.md`, `deriva.json` / `.md`, `transversais.md` | gerado | cobertura, mudanças e transversais |
| `trabalhos/<slug>.md` | humano-no-loop | critérios, decisões, arquivos, validações, aprovação e bastão |

Não edite catálogo, plano, reclassificações, deriva, pendentes ou arquitetura gerados.

## 6. Como o mapa ajuda os demais comandos

- `/arquitetura` consome o plano schema 2, mostra filas, modelos e coberturas e ignora classificação cujo hash diverge do catálogo.
- `/reuso` usa anotações, regras, fluxos, arquitetura e exemplares do catálogo para planejar sem recriar padrões existentes.
- `/explicar` parte de portas e relações já mapeadas e lê somente o necessário para completar o fluxo.
- `/impacto` percorre relações reversas e pode vincular o resultado a um trabalho, sem ampliar seu escopo sozinho.
- `/implementar` consulta mapa e trabalho aprovado, mas só altera os arquivos autorizados.
- `/topo` regenera o pipeline e prioriza deriva e decisões.
- `/saude` cruza risco e portas mapeadas.
- `/triagem-jira` cruza tickets com mapa, vocabulário, saúde e topologia local, sem mutar o Jira.
- `/transcricao-contexto` casa a transcrição de uma reunião com o catálogo e devolve candidatos `[transcricao]` com citação âncora, termos de vocabulário e divergências entre fala e código. Não lê corpo para classificar, não escreve overlay e nada vira `revisado`.

Portanto, uma atualização não joga fora o trabalho anterior: conhecimento curado, overlay semântico, decisões, tarefas e o par topológico válido são preservados; estados deriváveis são recalculados no schema atual.

## 7. Fluxo ponta a ponta

```text
instalar/atualizar
→ extrair AST-first
→ planejar_mapeamento
→ arquitetura
→ /mapear (forte antes de médio/econômico)
→ /reuso <tarefa>
→ cobertura integral e decisões humanas
→ pendente
→ humano escolhe Aprovar
→ aprovado
→ /implementar
→ validações
→ concluido
→ /topo
```

Estados de trabalho:

```text
elaboracao → pendente → aprovado → concluido
                         ↘ cancelado
```

Antes de aprovação, cada critério precisa estar ligado a evidência/alteração e validação. Silêncio, recomendação do agente e modo autônomo não aprovam.

## 8. Comandos de chat

| Comando | Sintaxe | Efeito principal |
|---|---|---|
| `/arquitetura` | `/arquitetura [pedido]` | resume receitas e conduz decisões arquiteturais |
| `/mapear` | `/mapear` | tenta concluir uma campanha strong-first por ondas e partições |
| `/explicar` | `/explicar <pergunta>` | explica fluxo existente, somente leitura |
| `/reuso` | `/reuso <tarefa>` | cria dossiê e planeja com reuso antes de criação |
| `/reuso` | `/reuso --continuar <slug> [complemento]` | retoma levantamento ou abre aprovação quando pendente |
| `/impacto` | `/impacto [--slug <slug>] <alvo>` | analisa dependentes sem ampliar plano sozinho |
| `/implementar` | `/implementar` | implementa exatamente um trabalho aprovado |
| `/saude` | `/saude` | conduz triagem de risco |
| `/topo` | `/topo [pedido]` | regenera índices e processa uma decisão por turno |
| `/triagem-jira` | `/triagem-jira [--board <id>] [--projeto <key>] [--max <1..50>]` | triagem Jira read-only |
| `/transcricao-contexto` | `/transcricao-contexto [--slug <slug>] <arquivo>` | transforma transcrição de reunião em candidatos `[transcricao]` e divergências |

`/reuso`, `/impacto`, `/explicar` e `/transcricao-contexto` exigem operando. `/mapear` não aceita tier ou modelo como flag: a seleção vem do plano.

## 9. Referência de `extrair.py`

```text
python .harness/extrair.py [opções]
```

| Opção | Padrão / efeito |
|---|---|
| `-h`, `--help` | ajuda |
| `--raiz <caminho>` | raiz inferida quando ausente |
| `--federar <repo...>` | cruza catálogos; maior precedência |
| `--saida <diretório>` | saída da federação; padrão `~/.kiro/harness/federado` |
| `--impacto <símbolo>` | dependentes reversos |
| `--fluxo <origem>` | fluxo forward por símbolo, rota ou `VERBO /rota` |
| `--saude` | gera `saude.md/json` |
| `--dias <N>` | 90; usado por saúde |
| `--logs <CSV>` | acrescenta logs à saúde |
| `--confirmar <símbolo|todos>` | confirma releitura contra hash atual |
| `--profundidade <N>` | 2; usado por fluxo/impacto |
| `--so-deriva` | não regrava catálogos na extração normal |
| `--harness-dir <diretório>` | **interno do instalador atômico**; redireciona estado/saída ao staging |

Precedência: `--federar > --saude > --fluxo > --impacto > extração normal`.

## 10. Referência de `planejar_mapeamento.py`

```text
python .harness/planejar_mapeamento.py [opções]
```

| Opção | Padrão / efeito |
|---|---|
| `-h`, `--help` | ajuda |
| `--raiz <caminho>` | pai do diretório do script |
| `--sem-telemetria` | não acrescenta evento em `telemetria-mapeamento.jsonl` |
| `--aplicar-eventos <arquivo>` | valida e aplica envelope schema 2 de forma indivisível; aceita JSON ou JSONL apendável |
| `--harness-dir <diretório>` | **interno do instalador atômico**; lê e escreve no staging |

Entradas obrigatórias: `catalogo.json` schema 2 AST-first estrito, `modelos-mapeamento.json` e `mapa-semantico.jsonl`. Saídas atômicas: `plano-mapeamento.json`, `plano-mapeamento.md` e `reclassificacoes.md`; por padrão também acrescenta telemetria JSONL. A ingestão de eventos usa `mapa-semantico.jsonl.lock`, rejeita qualquer envelope/evento incompatível e nunca aplica subconjunto.

O planner rejeita schema legado, parse health/métricas inconsistentes, geração/HEAD/dirty obsoletos e identidade assinada inconsistente. Para métodos/endpoints C#, revalida `nome`, `dono`, `id_base`, `assinatura` e o ID assinado; também rejeita IDs globais duplicados e `__sig_` em nós JavaScript ou Python, que nunca assinam. Overlay inválido termina com código 2 e informa a linha problemática.

## 11. Referência de `arquitetura.py`

```text
python .harness/arquitetura.py [opções]
```

| Opção | Efeito |
|---|---|
| `-h`, `--help` | ajuda |
| `--papeis` | lista papéis e exemplos sem regenerar relatório |
| `--canonico <PAPEL> <SIMBOLO>` | valida e registra exemplar canônico; aceita primeiro ID exato e, como abreviação, `id_base` ou `nome` somente quando o casamento combinado é único |
| `--responder <CHAVE> <VALOR>` | responde decisão arquitetural |
| `--quem <nome>` | autor de `--canonico`/`--responder`; padrão `humano` |

Quando `id_base` ou `nome` casa mais de um membro — caso comum em overloads — o comando falha como ambíguo e lista os IDs assinados exatos; não escolhe o primeiro nem grava decisão. Decisões persistidas sempre guardam o ID exato.

`--papeis` tem precedência prática. Sem ele, `--responder` e `--canonico` podem coexistir. A arquitetura permanece determinística e não chama modelos.

## 12. Saúde, CloudWatch e federação

```powershell
python .harness\extrair.py --saude --dias 90
python .harness\saude.py --dias 180 --por mes --top 20
python .harness\coletar_cloudwatch.py --grupo "/aws/ecs/minha-api" --dias 7 --saida "erros.csv" --perfil "meu-perfil" --regiao "sa-east-1"
python .harness\extrair.py --federar "C:\Repos\api" "C:\Repos\worker" --saida "C:\Temp\harness-federado"
```

`saude.py` aceita `-h/--help`, `--dias` (180), `--por mes|semana`, `--logs <CSV>` e `--top` (20). `coletar_cloudwatch.py` exige `--grupo` e aceita `--dias` (7), `--saida` (`erros.csv`), `--perfil` e `--regiao`; requer `boto3` e credenciais adequadas.

A federação publica `topologia-repos.json` + `topologia-repos.md` como par indivisível schema 2. HTTP dirigido exige chamada+endpoint ligados com rota e verbo comprovados nos dois lados. Mensageria dirigida exige `publica-em` + `consome-de` para o mesmo canal. Literal isolado identifica participação/candidato e permanece `direcao=nao-comprovada`.

## 13. Instaladores

PowerShell:

```text
.\instalar.ps1 -Repo <caminho> [-AtualizarModelo]
```

Shell:

```text
./instalar.sh [--atualizar-modelo] <repo>
./instalar.sh <repo> [--atualizar-modelo]
```

`-Repo`/`<repo>` é obrigatório e deve apontar para repositório Git. `-AtualizarModelo` e `--atualizar-modelo` controlam substituição de steerings/agents globais divergentes; não criam backup. O shell retorna código 2 para uso inválido e não implementa `--help`.

`KIRO_HOME` pode ser definido para redirecionar a instalação global em validações isoladas.

## 14. Limites de segurança

- O mapa afirma presença, nunca ausência.
- Ler ou classificar não autoriza alterar código.
- `/reuso` planeja; `/implementar` escreve apenas após aprovação humana registrada.
- Subagentes do mapa são read-only; somente o agente principal persiste por envelope transacional.
- Rota, verbo, tópico, fila e forma de objeto vêm do mapa ou do código aberto.
- Direção HTTP/mensageria exige as provas estruturadas descritas; literal, nome, ownership ou adjacência não bastam.
- Ausência de parser preserva o arquivo no inventário em vez de descartá-lo.
- Reuso de exemplar canônico vem antes de criar controller, serviço, handler, consumer, DTO ou serviço Angular.
- Depois de escrever C#, execute `dotnet build`; em Angular/TypeScript, `ng build` ou `npx tsc --noEmit`.
- Descoberta que muda comportamento, contrato, tecnologia, risco, arquivos ou escopo invalida a aprovação e retorna o trabalho a `elaboracao`.
