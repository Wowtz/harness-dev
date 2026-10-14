---
description: Campanha de mapeamento semantico strong-first
---

# /mapear — campanha resumível strong-first

Use para avançar o mapeamento semântico na campanha publicada pelo planner. A campanha é dividida em ondas com até o número de partições read-only publicado em `campanha.paralelismo`, limitadas por unidades e orçamento estimado; não reconstrua essa divisão nem presuma a quantidade. Obedeça ao protocolo de decisão humana e ao preflight comum de `CLAUDE.md`.

## Modo de uso: a sessão é o orquestrador, nunca um sub-agent

**Quem recebe `/mapear` é o orquestrador.** Não peça ao humano para trocar de agent e não pare por isso: o app desktop não tem seletor de agent, e a allowlist do pipeline (`python .harness/...` e `mcp__harness`) já está no `settings.json` do projeto, valendo para qualquer sessão.

- Se a sessão já roda como agent `mapear` (terminal: `claude --agent mapear`), siga direto.
- Em qualquer outra sessão, **leia `.claude/agents/mapear.md` antes do primeiro comando e cumpra as Regras duras dele como se fossem suas**, inclusive as ferramentas que ele proíbe (`Grep`, shell para inspecionar JSON). Os analistas `mapear-forte`, `mapear-medio`, `mapear-economico` e `mapear-excepcional` são despachados daqui, como sub-agents, normalmente.

Rode `/mapear` numa **sessão nova**: é isso que dá o contexto isolado que evita estourar a janela em repositório grande.

**Nunca delegue o orquestrador a um sub-agent** (não spawne `mapear` via Task/Agent). Isso quebra o mapeamento de duas formas:

- sub-agent não fala com o humano, então o portão de decisão de `CLAUDE.md` — uma pergunta, encerre o turno — fica inalcançável;
- sub-agent não interativo que precise de aprovação **falha rápido**, então qualquer portão de permissão mata a partição em vez de pausá-la.

**Este arquivo é o contrato.** O agent não o reescreve; ele o consulta. Contrato duplicado é contrato que divergiu — foi assim que envelopes passaram a nascer inválidos, com um trecho mandando devolver a proposta em memória e outro mandando gravar o envelope. Se algo aqui contradisser o prompt de um agent, este arquivo vence, e o prompt do agent é o que deve ser corrigido.

## Preparação determinística

1. Execute o preflight comum. Se falhar, rode, nesta ordem, `python .harness/extrair.py`, `python .harness/planejar_mapeamento.py` e `python .harness/arquitetura.py`; só prossiga após sucesso completo, remoção de `falha-pipeline.md` e igualdade do objeto de geração completo `{id, origem, head, dirty, catalogo_hash}` entre catálogo, plano e deriva. Quando `origem=git`, HEAD e dirty observados devem coincidir; quando `origem=catalogo`, `head` e `dirty` são `null`.
2. Se topologia ou saúde forem usadas como evidência, valide também schema, par e geração completa local conforme `CLAUDE.md`; artefato obsoleto ou parcial não participa da classificação.
3. Obtenha o resumo da onda com `harness_onda`: ele traz onda, partições, custos, orçamentos, `paralelismo`, `checkpoint` e provenance. Sem a MCP na sessão, o equivalente é `python .harness/planejar_mapeamento.py --cabecalho-onda`. **`campanha-atual.jsonl` não é aberto por ninguém** — `Read` nele está negado em `settings.json`, de propósito, porque a própria linha 1 embute a lista de ids de unidade de cada partição e o índice de linhas. O recorte de cada partição vem de `python .harness/planejar_mapeamento.py --prompt-particao <indice>`. **Nunca abra `plano-mapeamento.json` inteiro** — em repositório grande ele passa de dezenas de MB e estoura contexto. O que ele guarda se consulta pela MCP do harness, que o mantém residente e responde por recorte: `harness_fila` (o que falta, por tier e domínio, ordenado por pontuação), `harness_cobertura` (os cinco buckets de procedência e o marco de suficiência), `harness_simbolo_plano` (os campos de um símbolo, incluindo `estado`, `tier` e `piso_tier`) e `harness_taxonomia` (o domínio válido de cada eixo). `harness_preflight`, `harness_buscar`, `harness_no` e `harness_pendentes` cobrem o resto. Alternativa declarada, sem a MCP do harness na sessão: diga isso em uma linha e consulte `catalogo.md`, `plano-mapeamento.md`, `reclassificacoes.md`, `pendentes.md`, `deriva.json` e `deriva.md` de forma dirigida, por trecho.

### O recorte é do planner; o agente não transporta handoff

`campanha-atual.jsonl` é JSONL indexado, e ninguém o abre. A linha 1 é o cabeçalho — geração, campanha, tier, modelo, orçamentos, `paralelismo`, `checkpoint` e o índice `onda.particoes[*].linha_inicial`/`linha_final` — e cada linha seguinte é uma unidade de leitura inteira.

Nem mesmo a linha 1 é lida pelo modelo. Ela não é enxuta: embute a lista completa de ids de unidade de cada partição mais o índice de linhas, então "ler só a linha 1" era transporte disfarçado de cabeçalho. Pior, era pedido em prosa — nada impedia a leitura seguir para a linha 2. `settings.json` nega `Read` no arquivo inteiro, e o que o orquestrador legitimamente precisa sai de `--cabecalho-onda`.

Para despachar uma partição, o agente principal roda `--prompt-particao <indice>` e cola a saída no prompt do subagente; o subagente **não recebe range e não abre o handoff**. Nenhum dos dois toca as linhas de unidade.

Isso não é preferência de estilo. Recortar o handoff dentro do modelo era o gargalo real da campanha: o arquivo chega a 865 KB e ~288.000 tokens estimados, a ferramenta de leitura corta em bytes enquanto o agente pede em linhas, e a linha de unidade varia trinta vezes de tamanho — então ele estoura o range, paga a leitura, reduz e tenta outra vez. O mínimo teórico eram 6 leituras e o observado passou de 20 no mesmo arquivo, com estouro de janela, compactação de contexto no meio da onda e releitura em laço. Sob essa pressão apareceram os dois desvios que custam mais caro: script ad-hoc para fatiar o handoff, e envelope preenchido copiando os eixos que o handoff já trazia — mapa fabricado com `revisado=true` e nenhuma referência a `arquivo:linha`.

Recorte é trabalho determinístico. Trabalho determinístico é do Python.

Nunca use `Select-String`, `grep`, `findstr`, `jq`, `python -c` ou pipeline de shell para inspecionar JSON do harness. Três razões, e a terceira é a que mata a campanha:

- leitura de arquivo não passa por portão de aprovação nenhum; shell passa;
- comando com regex, `|`, `$` ou `[` frequentemente não é parseável pelo Kiro, e **regra salva nunca casa comando não-parseável** — vira aprovação manual a cada invocação, indefinidamente;
- ferramenta que exige aprovação em contexto não interativo **falha rápido**, e a onda morre no meio.

### O sinal de falha de comando é o código de saída

`extrair.py`, `planejar_mapeamento.py` e `arquitetura.py` escrevem o heartbeat de progresso em **stderr**, de propósito, para manter stdout limpo para o resumo do artefato. O PowerShell embrulha escrita em stderr de comando nativo como `ErrorRecord` e exibe a primeira linha como `NativeCommandError` / `RemoteException`. Isso é cosmético: **texto vermelho não é falha.**

Decida por código de saída e pela linha de resumo em stdout:

- `planejar_mapeamento.py` — sucesso imprime `plano schema 2: ... símbolos, ... arquivos · forte=..., medio=...` e retorna `0`; falha imprime `erro: <mensagem>` em stderr e retorna `2`; Ctrl+C retorna `130`;
- `--aplicar-eventos` — sucesso imprime `eventos aplicados: N evento(s), M unidade(s) · campanha ... · geração ...` e retorna `0`.

Não anexe `2>&1` só para "ver o erro": é isso que produz o falso alarme. Nunca relate falha pela cor da saída, nem sucesso sem a linha de resumo correspondente.

### Onde é permitido escrever

A escrita fica **somente** dentro de `<repo>/.harness/`, e nada mais:

- um envelope **por partição**, em `.harness/eventos-<campanha_id>-onda-<indice>-p<particao>.jsonl`, aplicado assim que aquela partição volta e é validada;
- cada envelope é autossuficiente para o seu subconjunto: o planner aplica **por unidade**, sob lock — as íntegras entram, as com defeito ficam no envelope com a lista de erros —, então aplicar partição por partição é válido e preferível;
- não acumule as partições da onda num arquivo único e não reescreva arquivo já gravado para acrescentar eventos: no formato JSONL o cabeçalho é a primeira linha e cada evento é uma linha, então acrescentar é apenas append;
- proibido criar arquivo por unidade ou por símbolo;
- proibido usar `%TEMP%`, `/tmp`, home do usuário ou qualquer caminho fora do repositório;
- proibido reler o envelope que você mesmo acabou de gravar;
- as unidades vão para os subagentes como **saída de `--prompt-particao <indice>`**, colada no prompt: nunca por arquivo intermediário, nunca por range do handoff e nunca recopiada à mão. O agente principal é o único participante que precisa sobreviver à campanha toda, e transportar handoff no contexto dele é justamente o que o derrubava; o recorte sai do planner já dimensionado para uma partição;
- não apague o envelope à mão: o planner o apaga quando tudo entrou, e o reescreve só com as unidades retidas quando parte entrou.

Criar centenas de arquivos temporários fora do repositório é violação de contrato: além de furar a escrita centralizada, obriga aprovação manual repetida e derruba a campanha por contexto.

### Envelope pendente: aplicar antes de replanejar

Envelope gravado e não aplicado é leitura de modelo já paga. Replanejar troca a geração do catálogo e faz o planner rejeitar aquele envelope por geração — o trabalho é perdido e os símbolos voltam para a fila. Portanto:

- antes de qualquer comando do pipeline, verifique se existe `.harness/eventos-*.jsonl`. Se existir, **aplique-o primeiro** com `--aplicar-eventos`, ou apague-o deliberadamente se for lixo de onda abortada;
- **nunca replaneje no meio de uma onda**: enquanto houver partição que não voltou, `extrair.py` e `planejar_mapeamento.py` sem `--aplicar-eventos` estão proibidos. O planner recusa sozinho quando há `eventos-*.jsonl` pendente; `--ignorar-envelopes-pendentes` existe só para descartar de propósito lixo de onda abortada;
- `eventos-orfaos.md` presente significa que o hook de `pull`/`checkout` recusou rodar o pipeline justamente porque havia envelope pendente. É prioridade zero: resolva os envelopes listados, rode `extrair → planejar_mapeamento → arquitetura` e só então retome a campanha. O hook apaga esse marcador sozinho na próxima execução sem pendências;
- se um envelope for de fato rejeitado por geração, diga quantos símbolos voltaram para a fila em vez de relatar a onda como concluída.
4. Todo nó permanece em `itens`; todo arquivo permitido permanece em `inventario_arquivos`.
5. O catálogo schema 2 é AST-first: cada fonte suportada foi parseada exatamente uma vez pelo tree-sitter, e a mesma árvore foi reutilizada para inventário, símbolos, relações, sinais e métricas. Valide `inventario_arquivos[*].parse_health`, `inventario_arquivos[*].metricas_ast`, `nos[*].metricas_ast`, `nos[*].metricas_ast_agregadas_dos_filhos` e `metricas_ast_agregadas` na raiz. O plano projeta isso como `saude_parse.arquivos[*].parse_health`, `metricas_ast_local` e `metricas_ast_filhos`; não troque local por agregado nem aceite catálogo antigo.

## Modelos, tiers e capacidade

- `deterministico`: estrutura declarativa pura com parse íntegro, baixo impacto e construtor comprovadamente `somente_di`; não chama modelo;
- `economico`: metadado declarativo relevante — atributo/decorator, default/initializer, nullability/optionalidade — e auxiliar/scaffolding sem regra; usa Haiku;
- `medio`: orquestração, integração, transformação ou comportamento com branch, getter calculado, validação/throw, cálculo, side effect, await/yield, mudança de estado ou teste comportamental; usa Haiku e escala ao forte por regra densa, em vez de encarecer o tier inteiro;
- `forte`: regra, risco, impacto ou ambiguidade altos, transversal ou âncora de roteamento; usa Sonnet;
- parse suspeito nunca é econômico/determinístico: piso `medio`, ou `forte` com risco/impacto alto;
- nome técnico como `Controller` ou `Repository` não promove tier sozinho;
- **modelo, orçamento e paralelismo por tier são configuração, não prosa.** A verdade mora em `modelos-mapeamento.json` e o plano a republica em `campanha.paralelismo`, `campanha.contexto_alvo_tokens_particao`, `campanha.limite_contexto_tokens_particao` e `campanha.saida_maxima_tokens_particao`. Leia dali. Nunca repita o número aqui nem no prompt de um analista: valor copiado em texto envelhece na primeira vez que alguém afina o arquivo, e aí o contrato passa a mentir sem ninguém ver;
- o tier forte usa o modelo mais forte porque decide comportamento e risco; médio e econômico usam o mais barato porque o volume está ali. Qual modelo é qual, hoje, vem do JSON;
- médio no mesmo modelo do econômico rende em duas frentes: custo de entrada por token, e o fim da releitura do bastão — com os dois no mesmo modelo, rebaixar deixou de exigir que outro modelo reabrisse o mesmo corpo. Houve uma terceira, paralelismo maior no tier barato, que **deixa de valer quando os tiers têm o mesmo paralelismo** — confira o JSON antes de usar esse argumento. O contrapeso é recall menor em nuance de corpo de método, e a válvula é `escalonar_para_forte`, não Opus;
- a partição fecha também por **saída**, e é esse teto — não o de leitura — que costuma limitar a onda. O valor está em `execucao.saida_tokens_maximo_particao`; a quantidade de símbolos que ele permite sai de dividir por `chars_por_evento_estimado`;
- `mapear-excepcional` usa Opus, com alvo de 120.000 tokens estimados e reserva/tolerância até o máximo de 150.000, somente após escalonamento explícito Sonnet que traga e preserve `escalonado_por_modelo=claude-sonnet-5` e `motivo_escalonamento`, por ambiguidade irredutível, contrato contraditório ou regra transversal densa;
- impacto, tamanho, erro, timeout ou indisponibilidade não acionam Opus;
- o excepcional é sequencial, não ocupa nem cria uma quinta partição concorrente;
- o custo local é estimado deterministicamente por `ceil(caracteres / 3)` para planejamento; não é contagem exata de tokens do runtime nem promessa de payload real.

## Campanha publicada

Use somente `campanha`, `unidades_leitura` e `campanha.ondas` do plano atual:

- não há limite fixo de símbolos por campanha, onda ou partição;
- preserve classes/unidades inteiras no empacotamento;
- se a próxima unidade inteira não couber no máximo da partição, adie-a para outra partição ou onda;
- somente unidade que sozinha excede o máximo pode ser fragmentada;
- símbolo individual que sozinho excede o máximo fica isolado e sinalizado como oversized;
- cada onda admite tantas partições paralelas quanto o paralelismo do tier ativo, dentro do orçamento estimado; o número sai de `--cabecalho-onda`, nunca daqui;
- tier: primeiro não vazio em `forte → medio → economico`; determinístico não chama modelo;
- campanha nunca mistura tiers;
- símbolo revisado não é relido;
- cada item de `contexto_relacionado` traz exatamente `simbolo`, `hash`, `direcao`, `tipo_aresta`, `peso`, `origem` e `motivo`; é evidência auxiliar e não transfere leitura, classificação nem `revisado=true`.

Uma invocação tenta concluir a campanha publicada sem nova aprovação. Pare somente em decisão humana bloqueante, erro, divergência de geração/hash/provenance ou esgotamento das ondas publicadas.

## Procedência: cinco buckets e o marco de suficiência

`plano-mapeamento.md`, seção *Cobertura semântica*, e `arquitetura.md` §9 publicam a cobertura em buckets exaustivos e exclusivos — a soma fecha com o total de itens. Cada um afirma uma coisa diferente, e a diferença importa quando `/explicar`, `/impacto` ou `/reuso` citarem a fonte:

- `lido` — corpo lido por modelo ou humano. Único bucket que afirma comportamento observado. No item, o campo correspondente é `estado=revisado`: **não existe `estado=lido`**, e procurar por ele não casa nada. Consulte os buckets por `harness_cobertura` e o estado de um símbolo por `harness_simbolo_plano`;
- `herdado` — corpo com hash idêntico ao de um exemplar já lido. Afirma **comportamento**, nunca contexto: o mesmo corpo pode viver em donos diferentes. Traz `herdado_de` como `<exemplar>@<hash>`;
- `estrutural` — contrato materializado pelo parser (tipo, opcionalidade, default, decorators). Afirma forma, não comportamento;
- `deterministico` — resolvido por sinais técnicos, sem resumo materializado;
- `pendente` — ainda exige leitura.

`herdado` e `estrutural` **não** contam como `revisado` e não se passam por leitura. Nenhum dos dois autoriza afirmar regra de negócio.

O marco de suficiência é: **âncoras de tier forte resolvidas**. Com o tier forte fechado, o mapa já responde sobre o que decide comportamento e risco; `medio` e `economico` viram varredura opcional, não pedágio. O plano publica `cobertura_semantica.suficiencia` com critério, contagem, percentual e `atingido`.

Consequências operacionais:

- ao relatar progresso, cite o marco antes de citar percentual global; percentual global sobe rápido por poda estrutural e engana;
- quando o marco estiver atingido e o humano não tiver pedido varredura completa, ofereça parar em vez de emendar campanha de `medio`;
- não proponha varredura integral como requisito para usar `/explicar`, `/impacto`, `/reuso` ou `/implementar`.

## Execução por onda

1. Chame `harness_onda` para saber `paralelismo`, `tier`, `modelo`, `checkpoint` e quantas partições a onda tem. Depois obtenha o recorte de cada partição com `harness_particao <indice>` — índices começam em **1** — e cole a saída no prompt do subagente daquela partição. Prefira a MCP ao shell nestas duas: são as chamadas mais frequentes da campanha, e pela MCP não passam pelo portão de comando nem falham rápido por aprovação. Sem a MCP, use `--cabecalho-onda` e `--prompt-particao <indice>` pelo planner e declare isso em uma linha. **O handoff não é aberto por ninguém** — nem pelo agente principal, nem pelo subagente. Recortar à mão custava ~288.000 tokens de transporte para produzir algo determinístico, com estouro de janela, compactação no meio da campanha e releitura em laço. Não materialize arquivo por unidade e não escreva script para fatiar o handoff.
2. O recorte publica, por símbolo, `unidade_id`, `simbolo`, `hash`, `arquivo:linha`, `kind`/`lang`, os eixos preliminares do planner (`tier`, `classe`, `risco`, `ambiguidade`, `impacto`, `estado`) e o **piso técnico** (`piso_tier` e o motivo), mais a saúde de parse por unidade e o contexto relacionado. No topo, publica o **domínio válido de cada eixo**, lido da taxonomia do plano: valor fora dele retém a unidade inteira (antes derrubava o envelope, e foi assim que `classe="consulta"` e `confianca="gerado"` custaram 56 símbolos de leitura já paga). O topo também traz o cabeçalho do envelope pronto, com `agente` e `modelo`, e a lista do que o analista **não** escreve. Quando a saída voltar inline em vez de ir para arquivo, use `--prompt-particao <indice> --saida .harness/<arquivo>.txt`, que grava dentro de `.harness/` e imprime só o caminho. `campanha_id` e `geracao_catalogo` são herdados do cabeçalho do envelope. **Ficam fora de propósito** `resumo`, `evidencias`, `motivo_tier` e os contadores AST: os três primeiros são o palpite que o analista vai substituir e o último é atalho para o que o corpo responde — copiá-los como leitura é o que produz evento `revisado=true` sem uma referência a `arquivo:linha`. Em `reclassificado-pendente`, o item e o bastão devem ser preservados.
3. Invoque uma instância do agent read-only do tier por partição, até o paralelismo publicado em `--cabecalho-onda`. O subagente é read-only sobre o repositório: não altera código, não executa comando, não chama outro agente e não escreve no overlay. A única escrita que ele faz é o envelope da própria partição, no caminho publicado em `envelope`.
4. Cada subagente lê integralmente as unidades atribuídas. Fragmento só é válido para unidade explicitamente oversized; símbolo individual oversized chega isolado e sinalizado. Cada símbolo rende um evento próprio, uma linha no envelope daquela partição; todo evento inclui `unidade_id`, `simbolo` e `hash`, enquanto `campanha_id`, `geracao_catalogo`, `agente` e `modelo` ficam no cabeçalho e são herdados, e `tipo`, `taxonomia` e `origem` o planner preenche; o analista grava com `harness_gravar_eventos`, que recusa na hora o evento inválido, e valida com `harness_validar_envelope` até `0 erro(s)` antes de entregar; `revisado=true` exige ao menos uma evidência com `arquivo:linha`, senão a unidade é retida; delegação ainda não concluída usa `revisado=false`.
5. Aplique cada envelope assim que voltar. O planner valida todas as linhas contra taxonomia, campanha, geração, unidade, tier, símbolo e hash atuais e decide **por unidade**: evento inválido retém a unidade dele, as outras entram. Geração ou campanha divergente, ou cabeçalho inválido, é do envelope inteiro: nada entra. Com saída `3`, redespache o mesmo analista com o relatório de erros para corrigir as linhas retidas e validar; depois aplique de novo. Normalização listada como aviso já foi aplicada e não justifica redespacho.
6. Antes do checkpoint, processe `escalonar_para_excepcional`: valide que veio de `claude-sonnet-5`, preserva provenance, contém `escalonado_por_modelo=claude-sonnet-5`, `motivo_escalonamento`, evidência e motivo permitido; invoque `mapear-excepcional` somente sobre os símbolos escalados. Não o execute em paralelo com a onda nem por falha operacional. O evento Opus deve preservar os dois metadados.
7. Se o excepcional ainda encontrar opções legítimas, aplique o portão humano; não escolha.
8. Antes de classificar integração dirigida, exija prova estruturada: HTTP requer chamada+endpoint ligados com rota/verbo comprovados; mensageria requer `publica-em` + `consome-de` para o mesmo canal. Literal isolado permanece `direcao=nao-comprovada`.
9. Cada partição produz o próprio envelope, em `.harness/eventos-<campanha_id>-onda-<indice>-p<particao>.jsonl`, e é aplicada por `python .harness/planejar_mapeamento.py --aplicar-eventos <esse arquivo>` tão logo volte e seja validada. O subagente grava o próprio arquivo, para que cada evento seja emitido uma única vez, pelo modelo que leu o código; o agente principal não redigita o conteúdo. Caminho fixo, escrita restrita a `.harness/`, e nunca append manual em `mapa-semantico.jsonl`.
10. Considere persistido somente o que o comando relatar como aplicado (`eventos aplicados: N`), sob `mapa-semantico.jsonl.lock`. Saída `0`: tudo entrou e o envelope foi apagado. Saída `3`: parte entrou e o envelope ficou só com as unidades retidas. Saída `2`: nada entrou; preserve a evidência, não marque símbolos e siga o passo 5.
11. **Só depois que todas as partições da onda estiverem aplicadas e não restar nenhum `.harness/eventos-*.jsonl`**, execute `python .harness/planejar_mapeamento.py` e `python .harness/arquitetura.py` e repita o preflight. Replanejar antes disso troca a campanha e invalida as partições que ainda não voltaram — foi o que fez uma onda redespachar tudo — e por isso o planner recusa.
12. Depois de onda forte, o replanejamento permanece obrigatório. Se forte permanecer, use a campanha nova.
13. Se geração, tier, unidade ou hash mudar, descarte a fotografia antiga.

Se custom agents não estiverem disponíveis, preserve campanha, tier, unidades, ondas, partições, custos estimados, alvos, máximos e provenance em fila manual; não troque capacidade, modelo ou contrato de persistência silenciosamente.

## Bastão médio → econômico

Médio e econômico rodam no mesmo modelo, então este bastão é registro de procedência e de fila, **não** uma segunda leitura: quem já abriu o corpo descreve a responsabilidade local ali mesmo, em vez de devolver o símbolo para outra passada. O nome antigo era "Sonnet → Haiku", quando a troca de tier implicava troca de modelo e obrigava reler.

Quando o analista constatar que DTO, model, entity, record, enum ou auxiliar não contém regra própria:

0. se ele **já leu o corpo** e é isso que está afirmando, o rebaixamento é direto: `tier=economico` com `revisado=true`, mesmo abaixo do `piso_tier` publicado no recorte. O piso é estimativa feita sem ler o corpo; a leitura é evidência mais forte, e o planner a honra, registrando em `motivo_tier` que o piso foi dispensado. Era daqui que vinha o laço que não fechava: o analista rebaixava como manda este contrato, o planner reaplicava o piso, o símbolo voltava à fila e a campanha seguinte pagava a mesma leitura de novo. Os passos abaixo valem para o caso em que o corpo **não** foi lido;
1. emite reclassificação `tier=economico`, `revisado=false`, preservando `campanha_id`, `geracao_catalogo` e `unidade_id`;
2. usa `resumo` para responsabilidade local;
3. inclui em `evidencias` os prefixos `responsabilidade-local:`, `dono-regra:`, `consumidor-produtor:` e `limite:` com símbolos e arquivo:linha;
4. rebaixa somente o símbolo, nunca todo o arquivo;
5. deixa o planner recolocar o item no econômico.

O econômico lê corpo e bastão. Se confirmar, materializa anotação estrutural e usa `revisado=true` somente no símbolo lido. Se encontrar regra, atributo contratual, invariante ou divergência, usa `revisado=false` e escala ao forte. Sem bastão, descreve apenas forma local e `uso não está no mapa`. Símbolos em `contexto_relacionado` nunca herdam revisão.

Testes com assert, exceção esperada, snapshot, `Verify`, ordenação ou caso parametrizado permanecem no médio ou sobem ao forte. Só scaffolding sem assert/invariante desce ao econômico.

## Escrita centralizada e transacional

O agente principal:

1. exige um envelope por partição em JSONL, com o cabeçalho na primeira linha contendo `schema_version`, `geracao_catalogo` e `campanha_id`, mais `agente` e `modelo` de quem emitiu, e um evento por linha seguinte; `schema_version` é `2`, o cabeçalho não contém `eventos` e o arquivo tem pelo menos um evento;
2. exige em todo evento textos não vazios `unidade_id`, `simbolo` e `hash`, mais os eixos julgados. `campanha_id`, `geracao_catalogo`, `agente` e `modelo` vêm do cabeçalho, e `tipo`, `taxonomia` e `origem` o planner preenche. Se vierem repetidos no evento, `campanha_id` e `geracao_catalogo` precisam coincidir;
3. deixa a validação com o planner, que junta todos os erros numa passada e aplica por unidade: um evento inválido retém só a unidade dele;
4. não abre nem acrescenta linhas manualmente em `mapa-semantico.jsonl`, e não escreve nada fora de `<repo>/.harness/`;
5. persiste somente por `python .harness/planejar_mapeamento.py --aplicar-eventos <envelope da partição>`; o planner revalida geração completa/HEAD/dirty e aplica, sob `mapa-semantico.jsonl.lock`, as unidades íntegras daquele envelope;
6. usa `revisado=true` somente para responsabilidade concluída após leitura do corpo atribuído;
7. usa `revisado=false` para promoção, rebaixamento, delegação ou reclassificação pendente;
8. valida os quatro prefixos do bastão antes de persistir delegação econômica Sonnet;
9. não deixa filho, clone, forma semelhante, relacionado, consumidor ou produtor herdar revisão;
10. atualiza documentos humanos somente com evidência e portão aplicável;
11. nunca edita gerados manualmente.

### Envelope canônico — JSONL, uma linha por evento

```text
{"schema_version":2,"geracao_catalogo":"<id>","campanha_id":"<id>","agente":"<agente>","modelo":"<modelo>"}
{"unidade_id":"<id>","simbolo":"<id assinado>","hash":"<sha256>", ...}
{"unidade_id":"<id>","simbolo":"<id assinado>","hash":"<sha256>", ...}
```

Formato JSONL não é estética: array JSON fechado obriga reescrever o arquivo a cada bloco, o que torna a emissão quadrática no número de eventos. Com uma linha por evento, acrescentar é append.

O cabeçalho tem as três chaves de provenance, mais `agente` e `modelo`, e **não contém `eventos`**: o planner rejeita o arquivo inteiro se contiver. Não existe array `eventos` no disco; ele só aparece depois, na memória do planner.

### Campos do evento: constante, provenance e eixo julgado

Confundir os três grupos é o defeito que mais retém unidade. Separe-os no prompt do subagente:

- **constantes do contrato**, que o analista **não escreve**: `agente` e `modelo` vão no cabeçalho, e o planner preenche em cada evento `tipo=classificacao`, `taxonomia` do plano e `origem=agente:<agente>`;
- **provenance**, que o orquestrador lê do handoff e inlineia no prompt, e o analista copia de lá **caractere por caractere**: `unidade_id`, `simbolo`, `hash`. O analista nunca abre o handoff para conferir; o planner compara por igualdade exata e um caractere alterado retém a unidade inteira;
- **eixos julgados** pelo modelo: `classe`, `risco`, `ambiguidade`, `impacto`, `confianca`, `tier`, `evidencias`, `resumo`, `revisado`.

`taxonomia` **não é eixo de julgamento**: é o identificador do contrato, e por isso o planner a grava sempre com o valor do plano. Se um evento trouxer outro valor — já aconteceu, com um valor de `classe` —, o planner corrige e registra aviso. É sinal de que o prompt do analista precisa de ajuste, não de edição manual do envelope.

Campos que o analista escreve: `unidade_id`, `simbolo`, `hash`, `classe`, `risco`, `ambiguidade`, `impacto`, `confianca`, `tier`, `evidencias`, `resumo`, `revisado` — e, em evento Opus, `escalonado_por_modelo` e `motivo_escalonamento`. Opcional: `quando`. O planner acrescenta `tipo`, `taxonomia`, `origem`, `agente`, `modelo`, `campanha_id` e `geracao_catalogo`. Qualquer outra chave é campo desconhecido e retém a unidade. Nome de campo e valor de domínio fechado com sinônimo conhecido (`origen`, `bajo`, `médio`) o planner normaliza pela tabela instalada em `.harness/dominio-mapeamento.json` e lista como aviso; palavra em espanhol no `resumo` também só gera aviso.

### Evento enxuto

O evento carrega **apenas o que foi julgado**. Nunca reafirme fato que o catálogo ou o handoff já publicam:

- `campanha_id` e `geracao_catalogo` ficam no cabeçalho, não no evento;
- não repita `arquivo`, `linha`, `parse_health` nem contexto relacionado: são fatos do plano, não julgamento do analista;
- `resumo` tem no máximo 240 caracteres e descreve responsabilidade, não narra o código;
- `evidencias` traz de 3 a 5 itens, cada um com até 90 caracteres, apontando `arquivo:linha` ou símbolo — sem colar trecho de código.

O orçamento de saída publicado em `saida_maxima_tokens` por partição pressupõe cerca de 1.000 caracteres por evento. Evento inflado estoura a onda; evento sem evidência é rejeitado. Os dois extremos são erro.

## Devolver um símbolo à fila

Classificação que se provou errada não se corrige editando o overlay — ele é append-only e só o planner escreve nele. Use:

```text
python .harness/planejar_mapeamento.py --reabrir <simbolo>
```

Acrescenta um evento `revisado=false` sob o lock, e o símbolo volta à fila na próxima republicação do plano. Leitura do corpo a partir daí é nova, não correção da anterior — o histórico fica.

## Decisão, erro e limite

- Exemplar, parser, código, build ou teste determinístico: resolva tecnicamente.
- Intenção, regra histórica, contrato externo ou opções legítimas: interrompa e aplique o portão de uma pergunta.
- Hash/provenance divergente, resposta parcial, erro de subagente, partição acima do máximo, envelope inválido ou falha na aplicação: zero eventos do envelope; não marque afetados, preserve checkpoint e pare.
- Unidade normal parcial ou fragmentada sem marca oversized: descarte a fotografia e replaneje.
- Falha de Sonnet não autoriza Opus como fallback.
- Esgotadas as ondas publicadas, encerre a campanha.
- `Pular` mantém decisão aberta.

## Encerramento

Informe campanha/tier/modelo, `geracao_catalogo`, ondas, partições, unidades, envelopes aplicados/rejeitados, revisados, custos estimados/alvos/máximos, unidades adiadas ou oversized, delegações Sonnet → Haiku, escalonamentos excepcionais e motivo, decisões, erros, checkpoint e próxima campanha. Quando filas de modelo estiverem vazias, atualize `panorama.md` com lacunas explícitas.
