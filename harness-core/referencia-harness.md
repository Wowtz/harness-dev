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
- `trabalhos/<slug>.md` — um por task: plano, decisões, veredito, fotografia técnica, bastão. `trabalhos/<slug>.rodadas.json` é o contador do `validar_entrega.py`. `trabalhos/<slug>.requisitos.json` é o atestado do `requisitos_trabalho.py` (§4.4). No `/reuso-granular`, `trabalhos/<slug>.entrega.json` é o hash dos arquivos que a parte entregou no `--fechamento` verde (só o validador grava).
- `sessoes-arvore.json` — `/reuso-granular`: qual sessão do Claude Code é qual parte (ou o raiz). Só o hook `vinculo_sessao.py` grava, quando `/reuso-granular --parte <slug>` é digitado; o portão libera para cada sessão só os arquivos da parte dela.
- `telemetria-tarefas.jsonl` — telemetria das tarefas, gravada por `python .harness/telemetria.py` (campos em `telemetria.md`). É do repositório: a reinstalação não a apaga.
- `fluxos-e2e.md` — fluxos curados (processo → sequência de nós).
- `arestas-curadas.jsonl` / `padroes-fluxo.json` — lacunas de fluxo fechadas no uso. Escrita só por `curar_fluxo.py` / `harness_curar_aresta` / `harness_aprovar_padrao`.
- `exemplos-padrao.md` — forma de referência por papel (few-shot: código curto e correto + "Não faça"), da família inteira (command, query, handlers, entidade, objeto de valor, eventos, producer, consumer, worker, job, repositório, cliente HTTP, options, testes…). Vem do instalador; consulte uma seção por `harness_exemplo <papel>`, nunca o arquivo inteiro.
- `regras-recomendadas.json` — as regras de arquitetura que o instalador registra em nome de quem instala (`--quem`/`-Quem`), no regime não piora, e o trecho de `.editorconfig` com os analisadores do .NET que cobrem o mesmo terreno. Vem do instalador; quem grava a decisão é `arquitetura.py --regras-recomendadas --quem <nome>` (detalhe no §12, em **Regras de arquitetura do time**).
- `indices-informados.json` — FK, UK e índices que o humano informou para tabela que o catálogo não conhece (o agente pergunta e grava a resposta). Formato no §12, em **Consultas**.
- `consultas-verificadas.jsonl` — consultas aprovadas no fechamento, por arquivo + hash da expressão + hash dos índices. **Só o `validar_entrega.py --fechamento` grava**; o portão recusa escrita à mão.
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
| como se cria aqui | `harness_receita` (com `nome=<Novo>`: esqueleto do tipo novo, arquivo, namespace e contrato do papel) | ~270–500 |
| forma de referência de um papel | `harness_exemplo <papel>` (aceita apelido como `IWorker` ou nome de tipo) | ~400 |
| índices de uma tabela (chave, FK, UK, índices e de onde vêm) | `harness_indices <Entidade>`; desconhecido → pergunta ao humano | ~200 |
| regras do time e contratos por papel | `harness_arquitetura` seções 8 e 9, `harness_regras_arquitetura` | variável |
| onde dói | `harness_saude` | variável |
| o que falta ler | `harness_pendentes`, `harness_fila`, `harness_cobertura` | variável |
| fronteira entre repos | `harness_topologia`, `harness_impacto_federado` | variável |

**Despacho e eventos de domínio no fluxo.** `despacha` liga quem envia ao handler pelo tipo da mensagem: `Send`/`Publish`/`SendAsync`… num receptor de mediator, barramento ou sessão (`_mediator`, `sender`, `bus`, `publisher`…), inclusive com a mensagem numa variável local (`var cmd = new X(...); await sender.Send(cmd)`). Agregado que levanta evento (`AddDomainEvent`, `Raise`, `AdicionarEvento`…) liga ao `INotificationHandler<Evento>` com `origem: evento-de-dominio`. Despacho polimórfico (destino é interface ou base abstrata) não vira aresta: sem prova do tipo concreto, o mapa não afirma.

**Armadilhas no caminho.** O `harness_transversais` (e o `--fluxo`) lista mecanismos que mudam o comportamento de longe — filtro global de consulta (`HasQueryFilter`), `SaveChanges` sobrescrito, rastreamento desligado por padrão, lazy loading, retry do SQL, resiliência HTTP (por cliente ou global via `ConfigureHttpClientDefaults`), resposta de validação customizada, validação de modelo desligada, serialização global, política de autorização padrão, cache de resposta e limite de requisições —, cada um com o efeito do mecanismo. Antes de concluir "o código faz X", veja se uma armadilha do caminho muda X.

**Registro dos transversais e base no caminho.** O `harness_transversais` diz onde cada transversal é ligado: `Use*`/`Add*`/`Filters.Add`/`[atributo]`/`Converters.Add`; varredura de assembly (`AddMediatR` liga todo `IRequestHandler`, `INotificationHandler`, behavior e pre/post-processor, direto ou por base do repositório — `AggregateHandlerBase<T> : IRequestHandler<T, R>` —; `AddValidatorsFromAssembly`; `AddAutoMapper`); herança (base de N tipos do repositório); ou uso direto (`new X(`/`typeof(X)` noutro arquivo ou antes da declaração; uso só em teste vem avisado). **NÃO REGISTRADO** sobra só sem nenhuma dessas provas, e hub (achado por grau) nunca é. Handler que herda de base genérica entra no fluxo pela cadeia (`trata`, origem `cadeia-generica`). **LACUNA BLOQUEANTE**: transversal de grau ≥ 50 sem anotação curada (entrada em `anotacoes.md` que cita `arquivo:linha`) no caminho de uma porta — base de handler, behavior, middleware — sai no `harness_fluxo` e no `requisitos_trabalho.py`: ela envolve o fluxo (try/catch, transação, retry, retorno nulo) sem aparecer como passo, e o `/reuso` não sai de `elaboracao` até a anotação existir.

Lacuna de fluxo — passo `fora do mapa` ou `despacha … (handler fora do mapa)`:
- prova inequívoca lendo o código (arquivo:linha) → `harness_curar_aresta` (ou `curar_fluxo.py`), `autor=agente:<quem>`; vale na hora para fluxo e impacto; se o código de uma ponta mudar, volta como suspeita;
- dois destinos possíveis, reflexão sem prova, intenção → pergunta (§4); a resposta vira curadoria com `autor=humano:<nome>`;
- a mesma lacuna se repetindo → `harness_sugerir_padroes`; padrão muda todos os fluxos, então só com SIM explícito: `harness_aprovar_padrao(..., aprovado_por=<nome>)`.

## §4.4 Estados de `trabalhos/<slug>.md` e aprovação guiada

`elaboracao → pendente → aprovado → concluido`; `cancelado` é terminal, decidido pelo humano.

- `elaboracao`: levantamento em curso ou decisão/lacuna aberta.
- `pendente`: zero decisões abertas, todo critério ligado a validação, contrato, fotografia técnica e lista fechada de arquivos.
- `aprovado`: resposta explícita do humano no portão. `concluido`: `/implementar` validou. `cancelado`: `/implementar` recusa.

Árvore do `/reuso-granular` (`papel:` no trabalho): raiz `elaboracao → pendente → particionado → concluido` (`pausado:` trava as partes sem mudar o veredito); parte `elaboracao → pendente → na-fila → aprovado → concluido`. O raiz nunca autoriza escrita de código, e a lista dele no validador é a união das partes locais (`filhos:`). As partes da mesma onda ficam `aprovado` juntas, no mesmo checkout: cada uma autoriza só a sessão ligada a ela e só os arquivos dela. A parte valida só a estrutura; build, estilo, testes, cobertura, critérios e escopo rodam na integração do raiz (ou com `--integracao` no repositório onde o raiz não mora). Arquivo em duas partes para a validação (saída `5`).

Antes de oferecer aprovação, releia a tarefa e monte `critério pedido → evidência/alteração → validação`; critério opcional, sem validação, contraditório ou "a confirmar" impede. No portão: resumo de comportamento, decisões, impacto, fotografia, arquivos, cobertura e validações; opções **Aprovar**, **Solicitar ajustes**, **Manter pendente**, **Cancelar**; uma pergunta, nada entre ela e a resposta. Com a resposta registrada, aplique só a escolha: Aprovar → `aprovado` + `aprovação: <quem> | <data> | portão guiado`; Ajustes → `elaboracao` + pedido; Manter → nada; Cancelar → `cancelado` + autor/data. Nunca autoaprovação. Descoberta que muda comportamento, contrato, risco, arquivos, fotografia ou escopo de um `aprovado` invalida a aprovação: volte a `elaboracao` e `/reuso --continuar <slug>`.

**Atestado de requisitos** (antes de `pendente`, e de novo antes de `aprovado` se o catálogo mudou): `python .harness/requisitos_trabalho.py <slug>` confere no mapa atual — em bugfix, `## Causa raiz` com `símbolo@hash` que confere com o catálogo e `porta: <VERBO /rota | símbolo>` cujo fluxo forward alcança a causa; em todo trabalho, base transversal de grau ≥ 50 sem anotação curada no fluxo das portas ou na cadeia de bases dos tipos dos arquivos autorizados — e grava `trabalhos/<slug>.requisitos.json` (saída `0`; `1` com lacuna; `2` sem trabalho ou catálogo). O portão de escrita (Claude Code) recusa gravar `pendente`/`aprovado` sem o atestado, com atestado de outra versão da causa raiz, das portas ou dos arquivos autorizados, ou de outro catálogo. Diff colado pelo humano não substitui levantamento, fluxo e fotografia. No Kiro, sem portão, o comando é o mesmo e a disciplina é do steering.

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

## §12 Estrutura de código — tocou, reformou: Clean Architecture (Microsoft), SOLID, Clean Code, YAGNI e DRY

Fontes da forma: [Clean Architecture — Architect Modern Web Applications with ASP.NET Core](https://learn.microsoft.com/dotnet/architecture/modern-web-apps-azure/common-web-application-architectures) (eShopOnWeb), [CQRS/MediatR — .NET Microservices](https://learn.microsoft.com/dotnet/architecture/microservices/microservice-ddd-cqrs-patterns/microservice-application-layer-implementation-web-api) (eShopOnContainers), [C# coding conventions](https://learn.microsoft.com/dotnet/csharp/fundamentals/coding-style/coding-conventions) e o template que a Microsoft indica, [ardalis/CleanArchitecture](https://github.com/ardalis/cleanarchitecture). O legado não é parâmetro: a receita do repo diz ONDE fica e COMO se registra; a FORMA vem daqui.

`validar_entrega.py` mede pela árvore sintática (`estrutura_codigo.py`) e para com saída `6`.

### §12.1 Norte de projeto — DDD, KISS, C#/.NET e consultas

O que a régua mede é o mínimo; isto é o norte para desenhar. Fontes: Eric Evans, *Domain-Driven Design* (2003); Vaughn Vernon, *Implementing Domain-Driven Design* (2013) e *Effective Aggregate Design*; Microsoft, *.NET Microservices: Architecture for Containerized .NET Applications* (capítulos de DDD e CQRS) e *Architect Modern Web Applications with ASP.NET Core*; Robert C. Martin, *Clean Code* e *Clean Architecture*; Cwalina e Abrams, *Framework Design Guidelines*; Don Norman, *The Design of Everyday Things*; Mark Maier e Eberhardt Rechtin, *The Art of Systems Architecting*; documentação da Microsoft: convenções de código C#, *Cancellation in managed threads*, *Efficient Querying*, *Performance* e *SQL Queries* do EF Core, e os padrões *Saga* e *Transactional Outbox* do Azure Architecture Center.

**Design de uso e de sistemas (Norman; Maier e Rechtin)**
- Feedback: todo erro diz o que falhou, onde e como corrigir — é o contrato de erro (campo, código estável, status) e é a saída do próprio harness (só os erros, com o trecho).
- Restrição e *forcing function*: o tipo impede o estado inválido (objeto de valor validado na criação); o parâmetro obrigatório impede o esquecimento (`CancellationToken` sem `= default` dentro da aplicação); o portão impede a escrita sem plano.
- Deslize × engano: o deslize (mão errada) se pega com restrição e checagem mecânica; o engano (plano errado) se pega antes, no `/reuso`. Desfazer vale mais que confirmar (`remover_criado.py`; no front, ação destrutiva com desfazer).
- Simplifique; a maior alavanca está nas interfaces — contrato público (rota, tópico, forma, erro) é decisão humana; estrutura funcional e física casam (papel ↔ pasta ↔ namespace, que a régua mede); não assuma que o enunciado do problema é o certo (o `/reuso` questiona a história antes do EARS); elementos com pouca complexidade externa e muita interna (agregado e interface pequenos). "Mantenha opções abertas" convive com YAGNI assim: a opção fica na fronteira (interface), nunca em funcionalidade especulativa.

**Código sem comentário (medido, saída 6).** Arquivo novo ou tocado sai sem nenhum comentário — inclusive os antigos, como parte da reforma. Comentário em código de IA vira validação falsa: descreve o que o código deveria fazer, não o que faz, e ninguém o atualiza. Intenção vai para o nome (método, variável, tipo), regra vai para o teste, e "por que" que não cabe em nome vai para o commit ou o trabalho. Ficam só diretivas que ferramentas leem (`// ReSharper ...`, `// eslint-...`, `// @ts-...`, `/// <reference ...>`, `<auto-generated`); outras, por decisão humana, em `validacao.json` → `estrutura.comentarios_permitidos` (regex). `reforma-adiada` só impede que aumentem.

**DDD**
- Linguagem ubíqua: tipo e método têm o nome do negócio (o `vocabulario.md` do harness é a fonte); nada de `Manager`, `Helper` genérico, `Data`, `Info`.
- Entidade tem identidade e comportamento e protege as próprias invariantes: sem setter público, mudança por método de intenção (`pedido.Aprovar(aprovador)`, não `pedido.Status = ...`); construtor ou fábrica entrega objeto válido. Entidade anêmica com regra no serviço é sinal de lógica no lugar errado.
- Objeto de valor é imutável, com igualdade por valor (`record`), e se valida na criação (Cpf, Dinheiro, Periodo). Primitivo solto para conceito de negócio é *primitive obsession*.
- Agregado: a raiz é a única porta; outro agregado se referencia por Id; uma transação altera um agregado; agregado pequeno. Consistência entre agregados é eventual, por evento de domínio.
- Repositório por raiz de agregado: interface no domínio, implementação na infraestrutura; devolve agregado, nunca `IQueryable`; repositório genérico não vaza para a aplicação.
- Evento de domínio é fato no passado (`PedidoAprovado`), levantado pelo agregado e tratado por handler; entre serviços, evento de integração com outbox (guia da Microsoft).
- Serviço de domínio só quando a regra não cabe em uma entidade; sem estado. O domínio não conhece EF, HTTP, mensageria nem configuração.
- CQRS (Microsoft): comando passa pelo domínio (agregado + repositório + unidade de trabalho); consulta pode ir direto ao banco com projeção para DTO, sem carregar agregado.

**KISS** — a solução mais simples que cumpre o critério do trabalho. Padrão de projeto só com o problema que ele resolve presente agora (Strategy com uma estratégia, Factory com um produto, interface com uma implementação que nunca será trocada nem dublada em teste são complexidade). Nada de camada, genérico ou configuração "para o futuro" (YAGNI); legibilidade vence esperteza (sem LINQ de dez operadores numa linha, sem ternário aninhado).

**C# e .NET (Microsoft)**
- Nomes: PascalCase em tipo, método, propriedade e constante; camelCase em local e parâmetro; `_camelCase` em campo privado; `I` em interface; sufixo `Async` em método assíncrono.
- `async` de ponta a ponta, `CancellationToken` propagado até o I/O, nunca `async void` (salvo handler de evento), nunca `.Result`/`.Wait()`.
- Cancelamento: o token nasce na porta e vale até o commit; nada de `CancellationToken.None` no meio do caminho nem token guardado em campo; o token da requisição nunca vai para trabalho que sobrevive a ela; `OperationCanceledException` não é erro (não loga como falha nem vira 500); timeout de chamada externa sem resiliência com `CreateLinkedTokenSource(ct)` + `CancelAfter`.
- Consistência: um agregado por transação; commit e mensagem na mesma transação (outbox); consumidor idempotente (inbox ou estado do agregado); concorrência otimista (`RowVersion`) em agregado editado por mais de um, com `DbUpdateConcurrencyException` virando 409 no contrato de erro (`harness_exemplo concorrencia-otimista`).
- Nullable reference types honrados; validação na fronteira pública (`ArgumentNullException.ThrowIfNull`, `ArgumentException.ThrowIfNullOrWhiteSpace`).
- Exceção não é fluxo de controle; capture só o que trata; `throw;` preserva a pilha; nunca `catch` vazio.
- `ILogger<T>` com log estruturado (template com marcadores, não interpolação de string); `IOptions<T>` para configuração; `IHttpClientFactory`/cliente tipado em vez de `new HttpClient()`; `TimeProvider` ou UTC em vez de `DateTime.Now`.
- `record` para dado; `sealed` por padrão em classe que não foi desenhada para herança; coleção exposta como `IReadOnlyCollection<T>`/`IReadOnlyList<T>`; `using`/`await using` para descartável.
- Comparação de texto com `StringComparison` explícito; `string.IsNullOrWhiteSpace`; interpolação em vez de concatenação.

**Consultas: LINQ e EF Core (Microsoft, *Efficient Querying*)**
- Leitura não rastreia: `AsNoTracking()` e projeção com `Select` para DTO, só as colunas usadas. Carregar entidade inteira é para alterar.
- Filtro, ordenação e paginação no banco: `Where`/`OrderBy`/`Skip`/`Take` antes de materializar; nunca `ToList()`/`AsEnumerable()` antes do `Where`. Tabela grande pagina por chave (*keyset*: `Where` depois da última chave vista, ordem total com o `Id` desempatando, `Take(n + 1)`), não por `Skip` profundo — `harness_exemplo paginacao-por-chave`.
- Sem N+1: nada de consulta dentro de laço; `Include` só ao carregar agregado para alterar; leitura usa projeção. `AsSplitQuery()` quando vários `Include` de coleção explodem o produto cartesiano.
- `AnyAsync` em vez de `Count() > 0`; predicado dentro de `FirstOrDefaultAsync`/`SingleOrDefaultAsync`; `FindAsync` pela chave primária; métodos assíncronos do EF com `CancellationToken`.
- Expressão no `Where` precisa ser traduzível para SQL: método C# próprio ali vira avaliação no cliente ou exceção. `EF.Functions.Like` em vez de `ToLower().Contains`. `IQueryable` não sai do repositório; `IEnumerable` não é enumerado duas vezes.
- Atualização e exclusão em lote com `ExecuteUpdateAsync`/`ExecuteDeleteAsync` (EF Core 7+) em vez de carregar e salvar um a um; `SaveChangesAsync` uma vez por unidade de trabalho.
- Tunning com medição, nunca no palpite: SQL gerado (`LogTo`/`ToQueryString()`), plano de execução e índice para o filtro e a ordenação usados. Consulta compilada (`EF.CompileAsyncQuery`) e SQL bruto parametrizado (`FromSql`) só com a medição mostrando o ganho — e SQL nunca concatenado com entrada do usuário.

### Novo, tocado e intocado

| Arquivo de produção | Régua |
|---|---|
| novo | inteira |
| **tocado** (diferente do HEAD) | **inteira, como o novo** — tocar é reformar. Só o namespace existente não é cobrado: mudar namespace quebra quem usa (é contrato) |
| tocado com `reforma-adiada` (decisão humana) | não piora: acima do limite não é cobrado, mas não cresce; tipo, método, `using`, dependência e privado novos cumprem a régua |
| intocado | não é medido |

Diagnóstico antes de planejar: `python .harness/estrutura_codigo.py <arquivo> [...]` mede arquivos existentes como se já estivessem tocados e lista o que cada um precisa para sair no padrão (o `/reuso` leva isso para a seção **Reforma** do dossiê).

Reforma muda estrutura, não comportamento nem contrato público (rota, verbo, tópico, fila, forma serializada). A ordem é: teste de caracterização verde → reforma com os testes verdes → mudança pedida. Assinatura pública que muda leva os chamadores (`harness_impacto`) para a lista autorizada no plano.

### Exceções — só por decisão humana

Seção `## Exceções estruturais` em `trabalhos/<slug>.md`, uma linha por arquivo, com a palavra `decisão` (quem e quando); linha sem decisão é ignorada e o validador avisa:

```
## Exceções estruturais
- `src/Svc.Application/Legado/GrandeService.cs` — reforma-adiada — 2.000 linhas, fora do escopo do bugfix — decisão: Fulano 2026-10-14
- `src/Svc.Application/Notas/SomadorFrete.cs` — dry-coincidente — mesma forma, regras diferentes — decisão: Fulano 2026-10-14
```

Para o repositório inteiro, `validacao.json` → `"estrutura": {"legado": "nao_piorar"}` volta ao regime antigo; também é decisão humana.

### Da Microsoft

| Regra | Como se mede |
|---|---|
| Dependências apontam para dentro: domínio não usa aplicação/infra/apresentação; aplicação não usa infra/apresentação; apresentação só liga infra no composition root (`Program`, `Startup`, `*DependencyInjection*`, `IoC`, `*Module`) | `using` para outro projeto DA MESMA solução; a camada vem do nome do projeto (`Domain`, `Application`, `Data`/`Infra`/adaptadores, `Api`). `Facade` (abstrações) e libs compartilhadas não contam |
| Abstração no núcleo, implementação na infra, ligação no composition root (`Program.cs` + método de extensão de registro por camada; não há projeto "IoC" à parte) | DIP abaixo |
| Command/Query/DTO: "data structures that contain read-only data, and no behavior" | papel `dado`: 0 métodos públicos e nenhum `set` público (use `init` ou `record`) |
| O handler é a unidade de SRP | papel `tratador`: 1 método público, o ponto de entrada |
| O controller só despacha para o MediatR; validação/log/auditoria no pipeline | ação de controller até 15 linhas e complexidade 3 |
| Namespace por arquivo, batendo com a pasta (IDE0130) | arquivo novo: namespace termina no nome da pasta; novo e tocado: arquivo com o nome do tipo |

### SOLID, Clean Code, YAGNI e DRY

| Princípio | Como se mede (ou se exige no plano) |
|---|---|
| **S** — uma responsabilidade | métodos públicos por papel (tabela abaixo); um tipo por arquivo |
| **O** — aberto para extensão | plano: comportamento novo entra por tipo novo (handler, estratégia, decorator), não por mais um ramo no existente; a complexidade por método segura o `switch` que cresce |
| **L** — substituição | revisão: subtipo sem `NotImplementedException` nem teste de tipo concreto |
| **I** — interface segregada | interface até 7 membros (`interface_membros`); a grande pode herdar as pequenas sem quebrar quem a usa |
| **D** — depender de abstração | na aplicação e na apresentação (fora do composition root), parâmetro de construtor — inclusive construtor primário — que é classe da solução é recusado. Passam: `I*`, primitivos, genéricos do tipo, POCO de configuração (`*Options`, `*Settings`, `*Configuration`…) e `dip_concretos_permitidos` (padrão: `HttpClient`, `CancellationToken`, `TimeProvider`, `RequestDelegate`, `Func`, `Action`, `Lazy`, `Guid`, `DateTime`, `DateTimeOffset`, `TimeSpan`, `Uri`, `ActivitySource`, `Meter`). Infra e domínio não são medidos |
| **Clean Code** | linhas, parâmetros e complexidade por método; linhas por tipo e arquivo (tabela abaixo) |
| **YAGNI** | todo privado alcançável a partir de um ponto de entrada da própria classe (privado solto = outra responsabilidade ou código morto); plano sem parâmetro/flag/ponto de extensão que nenhum critério usa |
| **DRY** | método com 400+ caracteres (`dry_min_caracteres`) com a mesma forma (clone tipo 2: nomes e literais trocados) de outro método do catálogo ou de outro arquivo entregue. Construtor e ação de controller não contam. Arquivo entregue entra pela medida atual, nunca pela versão antiga do catálogo |

### Granularidade por papel

| Papel (sufixo do nome) | Métodos públicos (sem contar construtor) |
|---|---|
| `Command`, `Query`, `Request`, `Event`, `Notification`, `Dto`, `Response`, `ViewModel`, `Message` | 0 |
| `Handler`, `Consumer`, `Job`, `UseCase`, `Processor`, `Behavior` | 1 |
| `Helper`, `Service` | 1 |
| `Repository`, `Validator`, `Extensions`, `Controller`, `Mapper`, `Profile`, `Client`, `Specification`, entidade, value object | vários, todos da mesma responsabilidade (teto 10) |

| Medida | Limite |
|---|---|
| linhas por arquivo / por tipo | 300 / 250 |
| linhas / parâmetros / complexidade por método (construtor incluído) | 40 / 5 / 10 |
| membros por interface | 7 |
| tamanho mínimo para DRY | 400 caracteres |

Membro de interface e implementação explícita (`void IFoo.Bar()`) são ponto de entrada, não privado. Interfaces e enums não entram na contagem por papel. Angular/TypeScript: limites gerais e DRY (camadas, papéis e YAGNI medidos são .NET). Tudo vive em `validacao.json` → `"estrutura"` (limites, `papeis`, `camadas_nomes`, `dip_concretos_permitidos`, `legado`, `dry`); mudar é decisão humana.

**Papéis configurados** (`"estrutura": {"papeis": ...}`, lista `[{"papel", "sufixos", "publicos"}]` ou mapa `{"multiplo": ["Query"]}`) vêm na frente dos padrão em todo o medidor, e o sufixo configurado sai do papel padrão: `Query` em `multiplo` deixa de ser "dado"; os outros sufixos padrão continuam valendo.

**Código gerado** fica fora da estrutura, do DRY e da cobertura: cabeçalho `<auto-generated` nas primeiras 15 linhas, ou caminho em `validacao.json` → `"gerados"` (lista de globs; padrão `**/Migrations/**`, `**/*.Designer.cs`, `**/*ModelSnapshot.cs`). O relatório lista os gerados da entrega. Mudar a lista é decisão humana.

**Limites por papel:** `"estrutura": {"limites_por_papel": {"multiplo": {"arquivo_linhas": 400, "tipo_linhas": 350}}}` — o papel do tipo principal do arquivo decide o limite do arquivo; o de cada tipo, o do tipo. Só `arquivo_linhas` e `tipo_linhas`; o padrão segue 300/250 e nenhum papel vem diferente de fábrica.

**Regras de arquitetura do time** (`decisoes-arquitetura.json` → `regras`, gravadas só por `arquitetura.py --regra <id> --detector <d> --titulo ... --conserto ... --quem <nome>`): o validador mede cada regra ativa no arquivo de produção novo ou tocado, inteiro (saída `6`); intocado não é medido; `regra-adiada:<id>` com decisão humana em `Exceções estruturais` deixa a regra em "não piora" naquele arquivo. **Regime** da regra: `reforma` (padrão — tocado cumpre inteiro, como o novo) ou `nao-piora` (`--nao-piora` no registro — arquivo novo cumpre inteiro; existente tocado não pode aumentar as ocorrências que tinha no HEAD; é o regime para adotar regra em repositório com legado grande sem travar toda tarefa). **Regras recomendadas** (`regras-recomendadas.json`): o instalador com `--quem <nome>` (`-Quem` no `instalar-harness.ps1`) registra em nome de quem instala — é dela a decisão — `sem-token-descartado`, `sem-sql-concatenado`, `transacao-na-estrategia`, `sem-sync-over-async`, `sem-catch-silencioso`, `sem-fire-and-forget`, `sem-httpclient-direto` e `sem-escrita-dupla`, todas em não piora e todas com conserto local; regra já registrada, ativa ou desativada, nunca é sobrescrita; `--sem-regras` pula; depois, ou só no Kiro: `python .harness/arquitetura.py --regras-recomendadas --quem <nome>`; desligar uma: `--desativar-regra <id> --quem <nome>`. Detectores (catálogo fechado, pela árvore sintática do tree-sitter): `token-de-cancelamento`, `token-descartado`, `escrita-dupla`, `transacao-com-retry`, `sql-concatenado` (abaixo, em **Cancelamento e consistência**), `catch-morto-em-agregado`, `chave-unica-sob-filtro` e `mock-agregado-lanca` (abaixo, em **Persistência e handler base**), `service-locator`, `concreto-instanciado`, `sync-over-async`, `httpclient-direto`, `catch-silencioso`, `fire-and-forget`, `hora-local`, `dynamic`, `region`, `mensageria-tecnologia`, `erro-sem-campo` (`AddError("texto")` de um argumento só, `Validate()`/`Validar()` que devolve `string`, `List<string>` ou `out string`, e `BadRequest`/`UnprocessableEntity`/`Conflict` cujo argumento não cita o envelope de erro do projeto), e `contrato-papel` (só por `--contrato`). **Regra sem detector** (`--regra <id> --cobrada-no-plano`): fica oficial em `decisoes-arquitetura.json` e na seção 8, é conferida na Checagem da constituição do `/reuso`, e o validador só a lista numa nota ("cobradas no plano, sem medição"); trocar por um detector depois é registrar de novo o mesmo id com `--detector`. Composition root (Program/Startup, `*Module.cs`, DependencyInjection, método `Add*`) é isento de `service-locator` e `concreto-instanciado`. Sem modelo semântico do compilador, o tipo de uma expressão vem do que a sintaxe prova: `sync-over-async` só acusa `.Result`/`.Wait()` sobre chamada `*Async`/`Task.*` ou variável local declarada Task; `concreto-instanciado` usa as classes do catálogo. Listas em `validacao.json` → `"regras"` (`concreto_sufixos`, `mensageria_sdks`, `mensageria_pacote`, `erro_envelope` — padrão `ValidationProblem`/`ProblemDetails`/`ValidationProblemDetails`; ponha o envelope do projeto —, `erro_metodos_resposta`, `erro_metodos_sem_campo`, `erro_metodos_validacao`, `agregado_sufixos` — padrão `Aggregate`/`Agregado` —, `persistencia_excecoes`). Inventário de quem viola hoje, sem reprovar nada: `python .harness/estrutura_codigo.py --regras --inventario` (ou `harness_regras_arquitetura` com `inventario=true`).

**Contratos por papel** (seção 9 propõe, seção 8 mostra o ratificado): o `arquitetura.py` agrupa os tipos de produção pelo sufixo do papel (`*CommandHandler`, `*Command`, `*Consumer`, `*Producer`, `*Worker`, `*Job`, `*Repository`, `*Validator`…, o sufixo mais longo vence) e propõe a convenção dominante — bases que pelo menos 10% dos membros implementam (até 4 alternativas, cobrindo 70% ou mais), `sealed`/`record` quando 70% ou mais já são — com quem está fora hoje. O humano ratifica no `/arquitetura` (`arquitetura.py --contrato <Sufixo> [--bases "A|B"] [--sealed sim|nao] [--record sim|nao] --quem <nome>`), e o contrato vira a regra `contrato-<sufixo>` (detector `contrato-papel`), medida como as outras: tipo do papel em arquivo novo ou tocado sem a base, o `sealed` ou o `record` reprova (saída `6`). `I{Nome}` nas bases é a interface com o nome do próprio tipo. Tipo aninhado, abstrato ou estático não é cobrado, e cada tipo responde só ao contrato do seu sufixo mais longo. Interface onde é cerimônia não se ratifica: entidade, objeto de valor, DTO, command, query, options e controller não têm interface; serviço interno com uma implementação só, que não cruza camada nem precisa de dublê, também não.

**Portão de escrita, shell e outros repositórios** (Claude): o corpo de heredoc é dado (`git commit -F - <<'EOF'` com `<noreply@…>` passa); script lido do stdin (`python - <<'EOF'`) passa se só analisa e barra se grava ou apaga arquivo; saída para `/dev/null` não é escrita; a pasta temporária da sessão (scratchpad, ou `HARNESS_PASTA_TEMP`) é livre para Write e para redirecionamento por caminho absoluto. Escrita em OUTRO repositório com harness é recusada com a orientação de abrir a sessão lá; o humano pode declarar a pasta em `HARNESS_RAIZES_ADICIONAIS` (variável de ambiente dele, nunca arquivo do repositório), e mesmo assim vale a lista de trabalho aprovado do outro repo. `python .harness/remover_criado.py <arquivo>` remove o que a unidade criou e o git nunca viu (recusa rastreado, `[confirmar]`, fora de lista e `.harness/`). Trabalho `concluido` ainda sem commit continua autorizando os próprios arquivos na detecção e no escopo; `harness_preflight` avisa quando a raiz fixada por `harness_usar` (que vale para todos os agentes da sessão) difere da pasta de trabalho.

**Consultas** (etapa depois da estrutura). Vale para consulta ao banco **criada ou alterada** e para método criado ou alterado; a que não mudou não volta a ser checada (só se os índices dela mudarem desde a verificação).
- *Reprova (saída `6`)*: acesso a dado repetido por item — consulta, `SaveChanges`, leitura de repositório ou query no mediator dentro de `foreach`/`for` ou de `Select`/`ForEach`/`Task.WhenAll` (N+1; `while` fica de fora: paginação e polling) — e filtro não-sargável (função ou cálculo sobre a coluna: `ToLower()`, `Contains` → `LIKE '%x%'`, `.Year`, `Valor * 2`). Laço intencional (lote) é decisão humana: `consulta-aceita` em `Exceções estruturais`.
- *Formas caras (saída `6`, com conserto no próprio código)*: **explosão cartesiana** — `Include` de duas ou mais coleções (as navegações de coleção vêm do catálogo) sem `AsSplitQuery()`/`AsSingleQuery()` e sem `UseQuerySplittingBehavior` global; **leitura rastreada** — no lado de leitura (classe `*Queries`/`*Consultas`/`*QueryHandler`/`*QueryService`/`*ReadRepository`/`*Relatorio`/`*ReadModel`…, ou método que recebe uma `*Query`/`*Consulta`), cadeia que nasce no DbSet e materializa entidade sem `AsNoTracking()` nem projeção, e sem `NoTracking` global; **contagem para saber se existe** — `Count()`/`LongCount()` comparado com 0 (`> 0`, `!= 0`, `>= 1`, `0 <`…) em vez de `Any()`; **filtro em memória** — `Where`/`OrderBy`/`Take` depois do `ToList`/`AsEnumerable`, ou na variável que guardou o resultado, quando a consulta não filtrou nem paginou no banco. Consulta deliberada (tela pequena, tabela de referência) é `consulta-aceita` com decisão humana. Catálogo de antes da 2.14 (sem navegações de coleção) avisa que a explosão cartesiana não foi avaliada: rode o `extrair.py`.
- *Consulta montada em variável* (`var q = db.Pedidos.AsNoTracking(); if (...) q = q.Where(...); await q.ToListAsync()`): o harness soma o inicializador e cada reatribuição anterior ao terminal (filtro condicional conta: é coluna que o banco pode receber), segue variável alimentada por outra e para no que já foi materializado; o DbSet também é achado atrás de propriedade do contexto (`this._db.Pedidos`, `services.Context.Itens`). `StartsWith` e `Equals` sobre a coluna são filtro sargável (usam índice); `Contains`, `EndsWith`, `ToLower()` não.
- *Pendência de tunagem*: filtro (ou ordenação paginada) em coluna que não abre nenhum índice conhecido, ou tabela cujos índices o harness não conhece. Cada uma precisa de registro em `## Consultas` do trabalho, por `Classe.Metodo`: índices usados (ou informados), prova de N+1 (teste de contagem 1 × 10, `harness_exemplo teste-contagem-consultas`), SQL gerado (`ToQueryString()`) e a comparação **LINQ × SQL bruto** medida. Rodada comum só avisa; `--fechamento` sai `8` sem o registro completo.
- *Protocolo*: índice desconhecido → **pergunte ao humano** FK, UK e índices da tabela (portão 4.2, uma pergunta; `harness_indices <Entidade>` traz o SQL que os lista no banco) e grave a resposta em `indices-informados.json`. Tunar: projeção, `AsNoTracking`, coluna pura no filtro, índice. Comparar LINQ × SQL bruto com os mesmos dados (plano de execução, leituras lógicas, tempo); SQL bruto só se vencer e pagar a manutenção, sempre parametrizado (`FromSql`/`SqlQuery` com interpolação). Índice novo é migração e adotar SQL bruto muda o padrão do repositório: as duas são decisão humana.
- *Registro*: o `--fechamento` verde grava cada consulta criada ou alterada em `consultas-verificadas.jsonl` (arquivo, método, hash da expressão, hash dos índices, trabalho). Tocar o arquivo de novo não refaz a checagem da consulta igual; índice removido numa migração faz ela voltar como pendência.
- *Índices conhecidos*: o extrator monta o catálogo pelo snapshot do EF (`*ModelSnapshot.cs`, o estado final — com ele, migração antiga não conta), por migração (`CreateIndex`/`DropIndex`), pelos `.sql` do repositório (`CREATE INDEX`, `PRIMARY KEY`, `UNIQUE`, `FOREIGN KEY`), por configuração fluente e por `[Index]`/`[Key]`. Snapshot, migração, SQL e informado provam o banco; configuração e atributo descrevem só o modelo — com eles, falta de índice vira pergunta, não afirmação. FK de SQL não é índice; FK de configuração tem índice por convenção do EF. O filtro do índice parcial (`HasFilter`, `filter:` na migração, `WHERE` no `CREATE UNIQUE INDEX` de `.sql` ou de `migrationBuilder.Sql`) e os filtros globais (`HasQueryFilter` em `Entity<X>()` ou em `IEntityTypeConfiguration<X>`) entram no catálogo; filtro global montado em laço ou genérico (`Entity<T>`) o extrator não resolve: informe-o.
- *`indices-informados.json`*: `{"Pedido": {"tabela": "Pedidos", "chave": ["Id"], "indices": [{"colunas": ["ClienteId", "Status"], "unico": false}], "uks": [{"colunas": ["Numero"]}], "fks": [{"colunas": ["ClienteId"], "para": "Cliente", "indexado": true}], "filtros_globais": [{"condicao": "x => x.EstaAtivo && acesso.Contains(x.EmpresaId)", "colunas": ["EstaAtivo", "EmpresaId"]}], "fonte": "Fulano 2026-12-06 (sys.indexes)"}}` — índice parcial leva `"filtro": "\"EstaAtivo\" = true"` no item.
- *Para o humano listar os índices*: SQL Server `SELECT t.name, i.name, i.is_unique, c.name, ic.key_ordinal FROM sys.indexes i JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id JOIN sys.tables t ON t.object_id = i.object_id WHERE t.name = '<Tabela>' ORDER BY i.name, ic.key_ordinal;` · PostgreSQL `SELECT indexname, indexdef FROM pg_indexes WHERE tablename = '<tabela>';`.

**Cancelamento e consistência.** Detectores para regra do time (registre com `/arquitetura`; os de conserto local vêm nas recomendadas): `token-descartado` (o subconjunto que se conserta na própria linha: `CancellationToken.None`/`default` no lugar do token que o método já tem, token não repassado a quem com certeza o aceita — EF, `HttpClient`, `IPublishEndpoint`, streams… —, token guardado em campo; repositório e barramento do próprio projeto ficam de fora, porque a assinatura deles pode não ter o parâmetro), `sql-concatenado` (texto de SQL montado com valor: `FromSqlRaw`/`ExecuteSqlRaw`/`SqlQueryRaw` com concatenação, `+`, `string.Format` ou interpolação; `FromSql`/`SqlQuery`/`ExecuteSql` com concatenação (interpolação ali vira parâmetro e passa); `SqlQuery`/`ExecuteSqlCommand` do EF6 até com `$""`; Dapper e `SqlCommand`/`CommandText` com texto que parece SQL; a variável local que guarda o texto é seguida; `nameof`, `Environment.NewLine` e `FormattableString` são seguros), `token-de-cancelamento` (o estrito: método assíncrono com I/O sem `CancellationToken` — o token nasce na porta: parâmetro da action ou do endpoint, `context.CancellationToken` no consumer e no job, `stoppingToken` no worker —; token descartado com `CancellationToken.None`/`default`; token não repassado ao I/O que o aceita; token guardado em campo; override, `Main`, teste, composition root e cliente tipado do SignalR ficam de fora), `escrita-dupla` (`SaveChanges` e publicação no broker no mesmo método sem outbox no repositório) e `transacao-com-retry` (`BeginTransaction` manual com `EnableRetryOnFailure` fora de `CreateExecutionStrategy().ExecuteAsync`). Os fatos do repositório (há outbox? há retry do SQL? quais interfaces são cliente de `Hub<T>`?) vêm de `git grep`. Grátis e complementar: os analisadores do .NET no `.editorconfig` do time — `dotnet_diagnostic.CA2016.severity = warning` (repassar o token), `CA1068` (token por último), `CA1849` (versão async), `CA2100` (SQL de `CommandText` montado com valor), `CA2254` (template de log constante), e o `xUnit1051` nos testes — a etapa de estilo passa a cobrar nos arquivos tocados; mudar o `.editorconfig` é decisão do time.
Plano que junta unidade de trabalho e mensageria (commit e publicação ou consumo) precisa de `## Consistência e cancelamento`: onde a transação fecha; até onde o token vale (até o commit; depois dele, nada obrigatório no token da requisição); outbox e idempotência (inbox); e se precisa de saga. **Saga** quando as quatro valem juntas: muda estado em mais de um agregado ou serviço; ao menos um passo é remoto; falha posterior exige desfazer (compensar) um passo anterior; o processo espera evento externo ou prazo. Faltou uma, basta um agregado por transação + evento de domínio + outbox. Orquestração (máquina de estados) a partir de três passos ou com compensação não trivial; introduzir saga é decisão humana. Cancelamento de negócio ("cancelar pedido") é comando, evento e compensação — nunca `CancellationToken`. `--fechamento` sai `8` sem a seção.

**Persistência e handler base.** Detectores para regra do time (o padrão que eles pressupõem é do repositório, então não vêm nas recomendadas; registre com `/arquitetura`): `catch-morto-em-agregado` (`catch` de exceção de persistência — `DbUpdateException`, `DbUpdateConcurrencyException`, `PostgresException`, `SqlException`… em `persistencia_excecoes`, ou `catch (Exception) when` que cita uma delas — cujo `try` só despacha um agregado pelo mediator: `Send`/`SendAsync` de tipo com sufixo de `agregado_sufixos`, com log, `ConfigureAwait`, atribuição e retorno ao redor; quando a base do handler engole a exceção — registra no validation handler e devolve nulo —, o retry ou a compensação desse `catch` nunca roda: confira o resultado ou as notificações do envio, ou trate no handler), `chave-unica-sob-filtro` (leitura pela chave de um índice único — `First*`/`Single*`/`Last*`/`Any`/`Count`/`ExecuteUpdate`/`ExecuteDelete`, síncronos e assíncronos — numa entidade com `HasQueryFilter` que restringe colunas além das do índice e do filtro do índice, sem `IgnoreQueryFilters()`: a linha que bloqueia a unicidade fica invisível e o `INSERT` estoura — 23505/2627; conserto: `IgnoreQueryFilters()` na leitura mantendo a condição do índice, ou o filtro do índice igual ao global; sem a regra, a etapa de consultas do validador só avisa, nota ATENÇÃO) e `mock-agregado-lanca` (detector de **teste**: `IMediator.Send(<…Aggregate>)` configurado para lançar — Moq `Setup`/`SetupSequence` com `Throws`/`ThrowsAsync`, NSubstitute `Throws`/`Returns(Task.FromException…)`/`When…Do(throw)`, FakeItEasy `A.CallTo(…).Throws…` —, que prova um caminho que não existe quando o handler real engole a exceção). Detector de teste mede só os arquivos de teste tocados ou novos da unidade; os de produção nunca medem teste. O inventário (`estrutura_codigo.py --regras --inventario`) varre os dois lados.

**Contrato de erro** (`## Contrato de erro` no trabalho): obrigatório quando o plano cria ou toca porta HTTP ou validação de entrada (controller, `Map*`, validator, `ModelState`). Formato da resposta, campo, código estável, status HTTP e o que o front faz com isso. Uma rodada comum só avisa; o `--fechamento` sai `8` sem a seção completa. É também princípio da Checagem da constituição.

**Testes que não são da unidade** (saída `2` só para o que é dela): falha por falta de infraestrutura (banco, broker, contêiner) vira `NÃO EXECUTADO` e não reprova — por sinal na mensagem (`SqlException`, `Connection refused`, `Testcontainers`…), por nome em `validacao.json` → `exige_infraestrutura.testes` ou na seção `## Testes que exigem infraestrutura` do trabalho (com `decisão`). Falha que já existia no HEAD de origem entra em `## Vermelho alheio`, uma linha por teste: `` `Ns.Classe.Teste` — falha idêntica no HEAD <sha>: "trecho da mensagem" — decisão: <quem> <data> ``; só a mesma falha é alheia. `timeout_segundos` (validacao.json) ou `--timeout` mudam o limite de 1800 s; estourar sai `5` e a rodada não conta no teto. Estilo que o `dotnet format` não corrige (xUnit1051, CA*, CS*…) é listado inteiro como correção manual.

**Bugfix de persistência → banco real.** Trabalho `tipo: bugfix` cuja causa raiz, critérios ou diff tocam persistência — índice único, filtro global, transação, concorrência, código de erro do banco (23505, 23503, 23P01, 40001, 40P01, 2601, 2627, 1205), nome de índice `IX_`/`UX_`/`UK_`/`AK_` — tem, no `--fechamento`, cada critério de persistência citado por um teste com banco real (Testcontainers, `UseNpgsql`/`UseSqlServer`/`UseMySql`/`UseSqlite`/`UseOracle`, connection string, pasta de integração; InMemory não conta, nem com nome de integração) ou a linha `NÃO EXECUTADO — Cn: motivo` em `## Testes que exigem infraestrutura` (vira nota ATENÇÃO: critério fechado sem banco real). Senão sai `8` (BANCO REAL): só mock não fecha critério de persistência.

**Estilo** (etapa depois da estrutura, saída `6`): o validador roda o formatador e o lint **do próprio repositório**, com a configuração do time, só nos arquivos tocados — `dotnet format --verify-no-changes --include <arquivos>` quando um `.editorconfig` alcança o arquivo, `eslint` e `prettier --check` quando o repo tem a configuração deles. Sem configuração do time, a etapa não roda (o harness não inventa estilo). Arquivo tocado que já estava fora do estilo no HEAD também sai no padrão (tocou, reformou). O conserto é o formatador no arquivo, nunca mudar a configuração; `validacao.json` → `"estilo": false` desliga, por decisão humana.

**Critérios de aceite e rastreio** (spec ancorada no teste): o dossiê tem `## Critérios de aceite`, um por linha com id e em EARS — `- C1: QUANDO <gatilho>, O SISTEMA DEVE <resposta>` (também `ENQUANTO`, `SE … ENTÃO`, `ONDE`, ou só `O SISTEMA DEVE`). O teste cita o id numa string (`[Trait("Criterio", "C1")]`, `[Category("C1")]`, `[TestCategory("C1")]`, `DisplayName = "C1: …"`, `it('C1: …')`). No `--fechamento`, critério sem teste autorizado que o cite sai `8`; critério fora do formato EARS é nota, não erro. A **Checagem da constituição** do `/reuso` passa cada princípio deste §12, cada regra ativa e cada contrato ratificado antes do `pendente`.

**Exemplos por papel** (`exemplos-padrao.md`, `harness_exemplo <papel>`): a forma de referência quando o repositório não tem o papel ou o exemplar está fora do §12. Ordem de autoridade: exemplar canônico do repositório (onde fica, como se registra, idioma) → contrato ratificado (o que é obrigatório) → exemplo. Os blocos foram compilados (.NET 10, EF Core 10, MediatR, FluentValidation, MassTransit 8 com outbox, Quartz, xUnit v3) sem nenhum aviso, passam na própria régua (um tipo por arquivo, sem comentário) e nos detectores novos; o teste de contagem 1 × 10 foi rodado e acusa a consulta por item (1 comando com 1 pedido, 10 com 10) e não acusa a consulta única. Os de concorrência otimista e paginação por chave foram provados no provedor do SQL Server (sem banco, por interceptador): o `UPDATE` sai com `WHERE [Id] = @p AND [Versao] = @p` e, sem linha afetada, a unidade de trabalho entrega `ConflitoDeConcorrenciaException`; a página sai com `TOP(@p)`, `[CriadoEm] < @c OR ([CriadoEm] = @c AND [Id] < @id)` e `ORDER BY [CriadoEm] DESC, [Id] DESC`.

**Cobertura:** arquivo com `[ExcludeFromCodeCoverage]` em todo tipo de topo (ou no assembly; com top-level statements, no `partial class Program` do próprio arquivo ou de outro do mesmo projeto) aparece como "excluído por atributo" e não reprova. Atributo só num método não exclui o arquivo.

**Build .NET:** além da solução, compila o projeto de cada `.cs` da lista que a solução não inclui — teste da lista que não compila reprova o build, e o `dotnet test --no-build` nunca roda binário de antes da alteração. `.cs` da lista sem `.csproj` acima reprova como "não compila em lugar nenhum"; arquivo ainda inexistente é outro caso (nota, ou erro no `--fechamento`).
