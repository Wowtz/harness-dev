# Referência do harness — leia só a seção que precisar

As regras sempre ativas (CLAUDE.md no Claude, `harness.md` no Kiro) são curtas de propósito: entram em toda
mensagem. O detalhe mora aqui, com a mesma numeração. Ninguém lê este arquivo inteiro.

## Inventário de `.harness/` (fora do git)

- `catalogo.json` / `catalogo.md` — índice GERADO AST-first (tree-sitter), schema 2; JSON é a fonte. Nunca editar; consulte por `harness_buscar`/`harness_no`.
- `plano-mapeamento.json` / `.md` — filas GERADAS do `/mapear`. Nunca editar; nunca abrir o JSON inteiro.
- `mapa-semantico.jsonl` — overlay append-only por `simbolo + hash`; só o planner escreve.
- `taxonomia-mapeamento.md`, `modelos-mapeamento.json`, `dominio-mapeamento.json` — contrato dos eixos, modelos e normalização do `/mapear`. Vêm do instalador.
- `anotacoes.md`, `regras.md`, `vocabulario.md`, `jira.md` — conhecimento humano. Edite só quando instruído. `vocabulario.md` é o único que quebra sem barulho.
- `topologia-repos.json` / `.md` — par federado GERADO e indivisível (ambos ou nenhum). Ausência não autoriza inferir dono externo.
- `saude.json` / `.md` — saúde GERADA; JSON é a fonte.
- `trabalhos/<slug>.md` — um por task: plano, decisões, veredito, fotografia técnica, bastão. `trabalhos/<slug>.rodadas.json` é o contador do `validar_entrega.py`.
- `fluxos-e2e.md` — fluxos curados (processo → sequência de nós).
- `arestas-curadas.jsonl` / `padroes-fluxo.json` — lacunas de fluxo fechadas no uso. Escrita só por `curar_fluxo.py` / `harness_curar_aresta` / `harness_aprovar_padrao`.
- `gabarito-mapeamento.jsonl`, `validacao.json` — dono humano (avaliação de modelos; comandos e limites da validação).
- `transcricoes/<slug>.md` — transcrição bruta de reunião; nunca reescrita (a citação âncora depende dela).
- `deriva.json` / `.md` — o que mudou desde a última extração; `dependentes_primeiro_nivel` é raio de impacto, não prova.
- `campanha-atual.jsonl` — handoff do `/mapear`. **Ninguém abre**, nem a linha 1: resumo por `--cabecalho-onda`, recorte por `--prompt-particao <n>`.
- `eventos-<campanha>-onda-<i>-p<n>.jsonl` — envelope de partição; existir com conteúdo = leitura paga não persistida. Vazio é rastro de partição abortada.
- `eventos-orfaos.md`, `falha-pipeline.md` — marcadores GERADOS de problema no pipeline.

## §0 Preflight à mão (só sem MCP/power)

Com MCP, `harness_preflight` faz tudo isto e devolve `ok | obsoleto | ausente`. Sem ele:

1. `falha-pipeline.md` e `eventos-orfaos.md` não existem; não há `eventos-*.jsonl` com conteúdo. Envelope pendente se aplica com `planejar_mapeamento.py --aplicar-eventos` **antes** de regenerar (replanejar troca a geração e o planner o recusa).
2. Catálogo, plano e deriva no schema 2 e com o MESMO objeto de geração `{id, origem, head, dirty, catalogo_hash}` (só o `id` não basta).
3. `origem=git`: `head`/`dirty` iguais ao HEAD e à working tree atuais. `origem=catalogo`: `head` e `dirty` nulos.
4. Catálogo com `parse_health` e métricas AST (inventário, nós e agregados); ausente = não é evidência atual.
5. Topologia federada: o par `topologia-repos.json` + `.md`, `schema_version=2`, gerações completas dos repos. Par parcial é inválido.
6. Saúde: `saude.json` da geração atual e dentro da janela do comando.
7. Artefato ausente, parcial, sem metadado ou de outra geração é `ausente`/`obsoleto`, nunca evidência.

Regenerar: resolva envelope pendente, depois `extrair.py` → `planejar_mapeamento.py` → `arquitetura.py`; só siga com sucesso completo e novo preflight. O hook de `pull`/`checkout` recusa o pipeline com envelope pendente e lista em `eventos-orfaos.md`. Comando só de leitura não corrige: declara o limite.

## §1 Roteamento detalhado

| Pergunta | Ferramenta | Custo típico |
|---|---|---|
| estado do mapa | `harness_preflight` | ~60 tokens |
| caminho de uma porta (endpoint, consumer, job) | `harness_fluxo` — roteiro `arquivo:linha` em ordem de execução | ~350 |
| onde está X | `harness_buscar` (vocabulário expande sinônimos; filtre por `kinds`) | ~500 |
| o que é / com quem fala | `harness_no` | ~150 |
| quem quebra | `harness_impacto` (salto 1 = contexto de edição; 2+ = risco) | ~150 |
| como se cria aqui | `harness_receita` | ~270 |
| onde dói | `harness_saude` | variável |
| o que falta ler | `harness_pendentes`, `harness_fila`, `harness_cobertura` | variável |
| fronteira entre repos | `harness_topologia`, `harness_impacto_federado` | variável |

Lacuna de fluxo — passo `fora do mapa` ou `despacha … (handler fora do mapa)`:
- prova inequívoca lendo o código (arquivo:linha) → `harness_curar_aresta` (ou `curar_fluxo.py`), `autor=agente:<quem>`; vale na hora para fluxo e impacto; se o código de uma ponta mudar, volta como suspeita;
- dois destinos possíveis, reflexão sem prova, intenção → pergunta (§4); a resposta vira curadoria com `autor=humano:<nome>`;
- a mesma lacuna se repetindo → `harness_sugerir_padroes`; padrão muda todos os fluxos, então só com SIM explícito: `harness_aprovar_padrao(..., aprovado_por=<nome>)`.

## §4.4 Estados de `trabalhos/<slug>.md` e aprovação guiada

`elaboracao → pendente → aprovado → concluido`; `cancelado` é terminal, decidido pelo humano.

- `elaboracao`: levantamento em curso ou decisão/lacuna aberta.
- `pendente`: zero decisões abertas, todo critério ligado a validação, contrato, fotografia técnica e lista fechada de arquivos.
- `aprovado`: resposta explícita do humano no portão. `concluido`: `/implementar` validou. `cancelado`: `/implementar` recusa.

Antes de oferecer aprovação, releia a tarefa e monte `critério pedido → evidência/alteração → validação`; critério opcional, sem validação, contraditório ou "a confirmar" impede. No portão: resumo de comportamento, decisões, impacto, fotografia, arquivos, cobertura e validações; opções **Aprovar**, **Solicitar ajustes**, **Manter pendente**, **Cancelar**; uma pergunta, encerre. Na mensagem seguinte, aplique só a escolha: Aprovar → `aprovado` + `aprovação: <quem> | <data> | portão guiado`; Ajustes → `elaboracao` + pedido; Manter → nada; Cancelar → `cancelado` + autor/data. Nunca autoaprovação. Descoberta que muda comportamento, contrato, risco, arquivos, fotografia ou escopo de um `aprovado` invalida a aprovação: volte a `elaboracao` e `/reuso --continuar <slug>`.

## §6 Depois de atualização do repositório

Preflight; se falhar, pipeline completo (§0). Depois: `pendentes.md` (o que falta), `deriva.md` (o que mudou) e, em `plano-mapeamento.md`, os avisos e a *Cobertura semântica* (buckets `lido`, `herdado`, `estrutural`, `deterministico`, `pendente` e o marco de suficiência). Releia só símbolos alterados, novos ou suspeitos; nunca a aplicação inteira. Regra suspeita relevante é prioridade zero (§4). Ligação curada suspeita: `curar_fluxo.py --listar-suspeitas` e reconfirme.

## §6.1 `/mapear` — resumo (o contrato completo está no comando `/mapear`)

- Tiers `forte → medio → economico`; `deterministico` não chama modelo. Modelo, orçamento e paralelismo vêm de `modelos-mapeamento.json` via `--cabecalho-onda`, nunca de número em prosa.
- Analistas são read-only; cada um grava só o envelope da própria partição (preferindo `harness_gravar_eventos`), e só o planner altera o overlay, por `--aplicar-eventos`, que aplica as unidades íntegras e devolve as com defeito com a lista de erros.
- Cabeçalho do envelope: `schema_version`, `geracao_catalogo`, `campanha_id`, `agente`, `modelo`; sem `eventos`. Por evento, só o que é julgado ou copiado do recorte; `tipo`, `taxonomia`, `origem` o planner preenche.
- `revisado=true` só para corpo lido e exige ao menos uma evidência `arquivo:linha`.
- Replanejar só com a onda inteira aplicada e nenhum `eventos-*.jsonl` com conteúdo; o planner e o extrator recusam antes disso.
- Opus só por escalonamento explícito do Sonnet (`escalonado_por_modelo`, `motivo_escalonamento`); nunca por falha, tamanho ou timeout.

## §11 Idioma — tabela completa

| espanhol (errado) | português (certo) |
|---|---|
| `archivo` | `arquivo` |
| `carpeta` | `pasta` |
| `búsqueda`, `buscador` | `busca` |
| `usuario` | `usuário` |
| `mensaje` | `mensagem` |
| `nombre` | `nome` |
| `fecha` | `data` |
| `dirección` | `endereço` |
| `cuenta` | `conta` |
| `cantidad` | `quantidade` |
| `precio` | `preço` |
| `envío` | `envio` |
| `cambio` | `mudança`, `alteração` |
| `desarrollo` | `desenvolvimento` |
| `según` | `conforme`, `segundo` |
| `entonces` | `então` |
| `sin`, `con` | `sem`, `com` |
| `los`, `las`, `del` | `os`, `as`, `do`, `da` |
| `hacer`, `tiene` | `fazer`, `tem` |
| `mapeamiento` | `mapeamento` |

O idioma legítimo (pt, en ou misto) é fato do repositório, publicado em `arquitetura.md` §1; `misto` segue a pasta e o namespace de destino. Na dúvida, espelhe um símbolo vizinho do mesmo papel. Nunca renomeie identificador existente para corrigir idioma (é mudança de contrato, §4); registre como achado.

## §12 Estrutura de código — Clean Architecture (Microsoft) + SRP granular

Fontes da forma: [Clean Architecture — Architect Modern Web Applications with ASP.NET Core](https://learn.microsoft.com/dotnet/architecture/modern-web-apps-azure/common-web-application-architectures) (eShopOnWeb), [CQRS/MediatR — .NET Microservices](https://learn.microsoft.com/dotnet/architecture/microservices/microservice-ddd-cqrs-patterns/microservice-application-layer-implementation-web-api) (eShopOnContainers), [C# coding conventions](https://learn.microsoft.com/dotnet/csharp/fundamentals/coding-style/coding-conventions) e o template que a Microsoft indica, [ardalis/CleanArchitecture](https://github.com/ardalis/cleanarchitecture). O legado não é parâmetro: a receita do repo diz ONDE fica e COMO se registra; a FORMA vem daqui.

`validar_entrega.py` mede pela árvore sintática (`estrutura_codigo.py`) e para com saída `6`.

**Da Microsoft**

| Regra | Como se mede |
|---|---|
| Dependências apontam para dentro: domínio não usa aplicação/infra/apresentação; aplicação não usa infra/apresentação; apresentação só liga infra no composition root (`Program`, `Startup`, `*DependencyInjection*`, `IoC`, `*Module`) | `using` novo para outro projeto DA MESMA solução; a camada vem do nome do projeto (`Domain`, `Application`, `Data`/`Infra`/adaptadores, `Api`). `Facade` (abstrações) e libs compartilhadas não contam |
| Command/Query/DTO: "data structures that contain read-only data, and no behavior" | papel `dado`: 0 métodos públicos e nenhum `set` público (use `init` ou `record`) |
| O handler é a unidade de SRP | papel `tratador`: 1 método público, o ponto de entrada |
| O controller só despacha para o MediatR; validação/log/auditoria no pipeline | ação de controller até 15 linhas e complexidade 3 |
| Namespace por arquivo, batendo com a pasta (IDE0130) | namespace termina no nome da pasta; arquivo com o nome do tipo |

**Nossa, por cima (granularidade)**

| Papel (sufixo do nome) | Métodos públicos (sem contar construtor) |
|---|---|
| `Command`, `Query`, `Request`, `Event`, `Notification`, `Dto`, `Response`, `ViewModel`, `Message` | 0 |
| `Handler`, `Consumer`, `Job`, `UseCase`, `Processor`, `Behavior` | 1 |
| `Helper`, `Service` | 1 |
| `Repository`, `Validator`, `Extensions`, `Controller`, `Mapper`, `Profile`, `Client`, `Specification`, entidade, value object | vários, todos da mesma responsabilidade (teto 10) |

| Medida | Limite |
|---|---|
| todo privado alcançável a partir de um ponto de entrada da própria classe | ligado (privado solto = outra responsabilidade ou código morto) |
| um tipo por arquivo | ligado (command e handler em arquivos separados) |
| linhas por arquivo novo / por tipo | 300 / 250 |
| linhas / parâmetros / complexidade por método | 40 / 5 / 10 |

Arquivo novo cumpre tudo. Legado acima do limite não é cobrado, mas não piora; tipo, método ou `using` novo cumpre as regras. Interfaces e enums não entram na contagem por papel. Angular/TypeScript: só os limites gerais (o guia acima é .NET). Tudo vive em `validacao.json` → `"estrutura"` (limites, `papeis`, `camadas_nomes`); mudar é decisão humana.
