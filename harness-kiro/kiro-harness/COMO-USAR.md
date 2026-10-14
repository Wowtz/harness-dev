# Como usar o harness — manual de operação

Leia `INSTALAR.md` para instalar e `PASSO-A-PASSO.md` para o roteiro literal.

## Modelo mental

1. O extrator é AST-first: parseia cada fonte suportada uma vez pelo tree-sitter e reutiliza a mesma árvore para inventário, símbolos, relações, contratos, sinais, `parse_health` e métricas AST locais/agregadas.
2. O planner valida catálogo schema 2, geração completa e fatos AST antes de transformá-los em filas por capacidade de modelo.
3. Agents read-only analisam partições; o planner valida o envelope schema 2 inteiro numa passada e aplica, sob lock, as unidades íntegras; as com defeito voltam ao analista com a lista de erros.
4. O humano decide intenção, regra, contrato, arquitetura, risco, escopo e aprovação.
5. Arquitetura e demais comandos reutilizam o mapa; não refazem classificação por conta própria.
6. O mapa afirma presença, nunca ausência; literal, ownership, nome ou adjacência não provam direção.

## Preparar o mapa

```powershell
python .harness\extrair.py
python .harness\planejar_mapeamento.py
python .harness\arquitetura.py
```

A sequência é obrigatória porque cada etapa consome a anterior. Hooks de merge/checkout executam o mesmo pipeline; se falharem, deixam `.harness/falha-pipeline.md`. Enquanto esse marcador existir, não confie em catálogo/plano/arquitetura como uma geração coerente: rode as três etapas manualmente.

O preflight compara o objeto de geração completo `{id, origem, head, dirty, catalogo_hash}` entre catálogo, plano e deriva. Com `origem=git`, HEAD e dirty observados precisam coincidir; com `origem=catalogo`, `head` e `dirty` são `null`. O catálogo schema 2 deve trazer `inventario_arquivos[*].parse_health`, métricas AST por arquivo, `nos[*].metricas_ast`, agregados dos filhos nos containers e agregado na raiz. O plano projeta isso como `saude_parse.arquivos[*].parse_health`, `metricas_ast_local` e `metricas_ast_filhos`.

| Resultado | Onde consultar |
|---|---|
| fatos técnicos, saúde de parse, métricas AST e inventário integral | `catalogo.md/json` |
| classes, tiers, campanhas, capacidades e cobertura | `plano-mapeamento.md/json` |
| onda corrente pronta para executar, sem abrir o plano inteiro | `campanha-atual.jsonl` |
| mudanças entre planos | `reclassificacoes.md` |
| classificações persistentes | `mapa-semantico.jsonl` |
| visão arquitetural atual | `arquitetura.md` |
| cobertura e mudança de código | `pendentes.md` / `deriva.json` / `deriva.md` |
| federação schema 2 | `topologia-repos.json` + `topologia-repos.md`, sempre juntos |

## Mapear strong-first

```text
/mapear
```

Cada chamada tenta concluir a campanha publicada, usando o primeiro tier não vazio em `forte → medio → economico`. Determinístico não chama modelo. A matriz AST-first é:

- `deterministico`: estrutura declarativa pura, parse íntegro, baixo impacto e construtor comprovadamente `somente_di`;
- `economico`: atributo/decorator, default/initializer, nullability/optionalidade e metadado declarativo relevante;
- `medio`: orquestração/integração/transformação ou branch, getter calculado, validação/throw, cálculo, side effect, await/yield, estado ou teste comportamental;
- `forte`: regra, risco, impacto ou ambiguidade altos e transversais/âncoras de roteamento;
- parse suspeito tem piso médio, ou forte com risco/impacto alto; nome `Controller`/`Repository` não promove sozinho.

Cada onda admite até quatro partições paralelas do mesmo tier:

- forte e médio: Sonnet, alvo 120.000 tokens estimados por partição, máximo 150.000;
- econômico: Haiku, alvo 120.000 tokens estimados por partição, máximo 150.000;
- excepcional: Opus, alvo 120.000 tokens estimados, máximo 150.000, somente após escalonamento Sonnet, sequencial e fora das quatro partições.

O custo é `ceil(caracteres / 3)`; não é contagem exata do runtime nem promessa de payload real. Não há limite fixo de símbolos. Classes/unidades ficam inteiras; a próxima unidade que não couber no máximo é adiada. Somente unidade oversized pode ser fragmentada, e símbolo individual oversized fica isolado e sinalizado.

Opus exige na entrada e no evento `escalonado_por_modelo=claude-sonnet-5` e `motivo_escalonamento`, somente para ambiguidade irredutível, contrato contraditório ou regra transversal densa após investigação Sonnet. Tamanho, impacto isolado, erro, timeout ou indisponibilidade não autorizam fallback Opus.

Cada `contexto_relacionado` contém exatamente `simbolo`, `hash`, `direcao`, `tipo_aresta`, `peso`, `origem` e `motivo`. A fila forte vem primeiro porque suas âncoras podem mudar o roteamento dos demais símbolos. Depois de cada onda, o agente principal persiste propostas válidas, faz checkpoint e executa planner e arquitetura.

Os subagentes nunca editam o mapa. Se os custom agents não estiverem disponíveis, preserve campanha, tier, unidades, ondas, partições, custos estimados, alvos e máximos na fila manual sem mudar capacidade, modelo ou ordem silenciosamente.

### Ingestão transacional e revisão

O retorno do agent usa exatamente o envelope:

```text
{"schema_version":2,"geracao_catalogo":"<id>","campanha_id":"<id>"}
{"unidade_id":"<id>","simbolo":"<id assinado>","hash":"<sha256>","tipo":"classificacao", ...}
{"unidade_id":"<id>","simbolo":"<id assinado>","hash":"<sha256>","tipo":"classificacao", ...}
```

O agente principal não faz append. Ele grava o envelope temporário e executa exclusivamente:

```text
python .harness/planejar_mapeamento.py --aplicar-eventos <envelope da partição>
```

O planner revalida todos os campos, geração/HEAD/dirty, campanha, unidade, símbolo e hash. Sob `mapa-semantico.jsonl.lock`, aplica as unidades íntegras e deixa no envelope só as retidas, com todos os erros listados de uma vez (`--validar-eventos` faz a mesma checagem sem escrever).

- `revisado=true`: o agent leu o corpo; o item sai das filas;
- `revisado=false`: uma âncora mudou tier/classe de outro símbolo sem ler seu corpo; ele continua pendente;
- novo hash: evento anterior vira histórico e não classifica o corpo novo;
- o último evento válido do mesmo símbolo+hash prevalece, sem reescrever o histórico.

Assim, o mapa aprende sem fingir leitura e sem reler itens já concluídos.

### Ruído também é mapa

Ruído não é descartado. O inventário conserva caminho, estado, motivo, saúde de parse e métricas disponíveis; nós de ruído conservam identidade, hash, sinais e relações. Isso permite que uma sessão futura saiba que o arquivo foi visto e por que não recebeu leitura cara. Se surgir regra, contrato ou efeito oculto, o item é escalonado para tier médio ou forte.

## Humano dentro do fluxo

1. Lacuna mecânica: siga exemplar/contrato inequívoco.
2. Lacuna técnica: resolva com leitura limitada, build ou teste.
3. Lacuna humana: mostre evidência, impacto e alternativas; faça uma pergunta e pare.
4. `Pular` mantém a decisão aberta; não autoriza suposição.

Marcadores como `decisão: aberta`, `STALE`, `REMOVIDO`, `[inferido]`, `(otimista)`, `suspeito` e `fora-do-mapa` precisam ser resolvidos quando bloqueiam o comando atual.

`[transcricao]` entra nessa mesma lista: prova que algo foi dito em reunião, não que valha hoje. Vira `[humano]` só por ratificação explícita.

Já `[estrutural]` e `[igual a X]` não são decisão aberta e não param nada: vêm do parser. O primeiro afirma só forma e contrato; o segundo afirma comportamento porque o corpo tem hash idêntico ao do exemplar citado, sem afirmar o contexto dele. Se a resposta precisa de regra de negócio e o símbolo no caminho só tem `[estrutural]`, isso é lacuna de leitura declarada, não ausência de regra.

## Estados e aprovação guiada

```text
elaboracao → pendente → aprovado → concluido
                         ↘ cancelado
```

| Estado | Significado |
|---|---|
| `elaboracao` | levantamento, decisão ou critério aberto |
| `pendente` | decisões zeradas, critérios cobertos, arquivos e validações fechados |
| `aprovado` | humano escolheu Aprovar; autor/data foram registrados |
| `concluido` | implementação e validação terminaram |
| `cancelado` | humano decidiu não prosseguir |

No portão final, `/reuso` apresenta comportamento, decisões, impacto, arquivos, cobertura e validações, pergunta uma vez e para:

```text
A. Aprovar
B. Solicitar ajustes
C. Manter pendente
D. Cancelar
```

Silêncio, recomendação do agente, aprovação genérica anterior e modo Autopilot não aprovam.

## Comandos do chat

### `/arquitetura`

Resume receitas, decisões e o plano atual. Mostra cobertura, campanha e capacidades; ignora classificação incompatível com o hash e rejeita geração/topologia obsoleta. Continua determinístico: não chama modelos.

### `/mapear`

Tenta concluir a campanha adaptativa publicada. O agente principal delega até quatro partições por onda ao agent do tier, valida o envelope, pede a aplicação transacional e recalcula o plano.

### `/reuso <tarefa>`

Cria `trabalhos/<slug>.md` em `elaboracao`. Usa catálogo, mapa semântico, arquitetura, saúde e exemplares para reutilizar antes de criar. Mantém cobertura `critério → evidência/alteração → validação`.

### `/reuso --continuar <slug> [complemento]`

Retoma levantamento. Sem complemento, um trabalho realmente `pendente` abre o portão A/B/C/D. Mudança de escopo volta a `elaboracao`.

### `/impacto [--slug <slug>] <símbolo ou termo>`

Percorre dependentes usando o grafo. Não altera o plano nem amplia arquivos autorizados. Descoberta relevante volta ao `/reuso --continuar`.

### `/explicar <pergunta>`

Parte das portas e fluxos do mapa, abre somente os arquivos necessários e explica entrada, regras, integrações, saída e limites.

### `/implementar`

Aceita somente um trabalho `aprovado`. Escreve apenas nos arquivos autorizados e executa as validações acordadas. Descoberta que muda comportamento, contrato, tecnologia, risco ou escopo invalida a aprovação.

### `/topo`

Executa o preflight/pipeline necessário e conduz uma decisão por turno sobre a deriva atual.

### `/saude`

Cruza risco e portas mapeadas. Mudança proposta segue para `/reuso`.

### `/transcricao-contexto [--slug <slug>] <arquivo>`

Recebe a transcrição de uma reunião técnica, casa os termos contra o catálogo e o vocabulário e devolve quatro coisas: o que a fala **confirma**, o que ela **acrescenta**, o que **divergiu** do código e o que ficou **fora do mapa**.

Deixe a transcrição em `.harness/transcricoes/<slug>.md`. O que sai entra marcado `[transcricao]`, com citação âncora (`arquivo#bloco`, quem falou, trecho verbatim) e o símbolo qualificado do catálogo. Nunca vira `[humano]` sem ratificação em pergunta própria, nunca vira `[lido]` e nunca produz evento em `mapa-semantico.jsonl`: `revisado=true` significa corpo lido.

Limites por invocação: no máximo 8 arquivos abertos, blocos de 30.000 caracteres e 120.000 caracteres de transcrição. Estourando, o comando diz onde parou e oferece continuar. Divergência entre fala e código não é corrigida aqui: vai para `/reuso`.

### `/triagem-jira [--board <id>] [--projeto <key>] [--max <1..50>]`

Lê `jira.md`, consulta Jira sem mutações e cruza tickets com mapa, vocabulário, saúde e topologia atual.

### Prova de integração entre repositórios

`topologia-repos.json` e `topologia-repos.md` formam par indivisível schema 2. HTTP dirigido exige chamada+endpoint ligados com rota e verbo comprovados nos dois lados. Mensageria dirigida exige `publica-em` + `consome-de` para o mesmo canal. Literal isolado identifica participação/candidato e permanece `direcao=nao-comprovada`.

## Fluxo diário

```text
/topo
→ /mapear enquanto houver fila relevante
→ /reuso <tarefa>
→ decisões e validações técnicas
→ pendente
→ humano responde A
→ aprovado
→ /implementar
→ build/testes
→ concluido
```

Não é obrigatório zerar todo o mapa antes de trabalhar: o planner permite começar pelas âncoras fortes e os comandos abrem leitura limitada quando uma evidência necessária ainda estiver pendente.

## Atualizar sem perder trabalho

```powershell
.\instalar.ps1 -Repo C:\Repos\REPO -AtualizarModelo
```

```bash
./instalar.sh /caminho/repo --atualizar-modelo
```

A atualização preserva anotações, regras, fluxos, vocabulário, Jira, decisões arquiteturais, overlay semântico, tarefas e o par válido `topologia-repos.json` + `topologia-repos.md`. Relatórios e estados deriváveis são reconstruídos em schema 2. A troca é atômica e restaura a instalação anterior se falhar; depois do sucesso não mantém backup ou pasta antiga.

Durante a migração, uma classificação histórica que afirme `modelo=claude-opus-5` sem agente excepcional e os dois metadados Sonnet obrigatórios conserva a classificação e a provenance, perde somente esse claim de modelo e ganha uma evidência de migração. Um Opus comprovado permanece inalterado, e novas atualizações são idempotentes.

Abra uma conversa nova para carregar os agents atualizados.

## Comandos determinísticos úteis

```powershell
python .harness\extrair.py
python .harness\planejar_mapeamento.py
python .harness\arquitetura.py
python .harness\planejar_mapeamento.py --aplicar-eventos <arquivo>
python .harness\extrair.py --impacto Namespace.Classe.Metodo
python .harness\extrair.py --fluxo "GET /api/rota" --profundidade 4
python .harness\extrair.py --saude --dias 90
python .harness\extrair.py --federar C:\Repos\a C:\Repos\b
```

`extrair.py --harness-dir` e `planejar_mapeamento.py --harness-dir` são opções internas da instalação atômica. No uso normal, não as informe.

## Conferência humana

- os quatro agents estão em `~/.kiro/agents` ou `$KIRO_HOME/agents` e preservam permissões `read`, `shell` e `subagent`;
- `catalogo.json` e `plano-mapeamento.json` são schema 2 estrito;
- `parse_health` e métricas AST locais/agregadas existem e são coerentes;
- catálogo, plano e deriva têm o mesmo objeto de geração completo; HEAD/dirty observados coincidem;
- inventário e triagem cobrem 100% das respectivas entradas;
- o primeiro tier não vazio respeita `forte → medio → economico`;
- custos e capacidades usam `ceil(caracteres / 3)`, sem limite fixo de símbolos;
- envelopes são aplicados somente por `--aplicar-eventos` sob `mapa-semantico.jsonl.lock`;
- `contexto_relacionado` usa `tipo_aresta`;
- evento Opus preserva os dois metadados de escalonamento Sonnet;
- o par topológico está inteiro e schema 2, ou ausente por completo;
- `revisado=false` continua pendente;
- nenhum requisito obrigatório ficou opcional ou sem validação;
- arquivos autorizados são exatos;
- aprovação foi resposta explícita ao portão;
- build/teste comprova os critérios;
- não existem backups ou formatos paralelos da instalação anterior.

## Limites

O extrator não prova ausência, intenção histórica, consumidores externos, reflexão/configuração dinâmica ou causa de bug. Arquivo sem parser continua no inventário, mas pode precisar de leitura manual. Literal, nome, ownership e adjacência não provam direção. O conector Jira pode não expor metadados Agile; sem filtro/JQL comprovado, a triagem rotula fallback por projeto. Limites viram investigação técnica ou decisão humana, nunca certeza inventada.
