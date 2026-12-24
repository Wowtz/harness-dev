---
inclusion: always
---
# Harness (pessoal, invisível ao repositório)

Se não existir `.harness/` na raiz deste workspace, ignore este arquivo inteiro.

`.harness/` (fora do git) guarda o mapa do repositório, gerado e curado. Você o consulta pelas **ferramentas do power harness** (`harness_*`), não lendo os arquivos. Se uma ferramenta responder "não sei qual repositório usar", chame `harness_preflight` sem argumentos; se persistir, `harness_usar(raiz=<pasta raiz do workspace>)` uma vez — nunca volte a ler `catalogo.md` à mão por causa disso. Detalhe de qualquer regra abaixo — inventário de arquivos, preflight à mão, `/mapear`, tabela de idioma, limites de estrutura — está em `.harness/referencia-harness.md`, com a mesma numeração: leia só a seção que precisar.

## Regras sempre ativas

### 0. Preflight comum dos gerados — por ferramenta
A primeira chamada de toda tarefa é `harness_preflight`. `obsoleto` ou `ausente`: não conclua nada em cima do gerado; diga o motivo. Envelope `eventos-*.jsonl` pendente vem antes de tudo. Regenerar é `extrair.py` → `planejar_mapeamento.py` → `arquitetura.py`, nessa ordem. Nunca confira geração abrindo `catalogo.json` ou `plano-mapeamento.json`. Sem o power: checklist §0 da referência.

**Do dia 1 de cada mês em diante**, o preflight e o validador (saída `5`) pedem `ATUALIZAR LISTA DE FRAGILIDADES DE CÓDIGO E CVEs`. Pergunte ao humano uma vez, antes de codar: atualizar agora (`python .harness/seguranca.py --atualizar`, menos de um minuto, só baixa arquivo público) ou deixar para amanhã (`--adiar --quem "<nome>"`), e rode o que ele escolher. Fora disso não pesquise CVE nem fragilidade on-line: a base local responde por `harness_seguranca` — tema, regra, CWE ou `pacote@versão`.

### 1. Mapa antes do código — qual ferramenta, e fatiar
- Tarefa toca uma **porta** (endpoint, consumer, job, evento): `harness_fluxo` primeiro. O roteiro é a lista de `arquivo:linha` em ordem de execução; leia só essas linhas.
- Sem porta: `harness_buscar` (o vocabulário expande sinônimos) → `harness_no` no que casou.
- Quem quebra: `harness_impacto` (salto 1 é contexto de edição; salto 2+ é só risco). Como se cria aqui: `harness_receita`. Onde dói: `harness_saude`. Índices de uma tabela: `harness_indices`.
- Abra só o `arquivo:linha` devolvido, numa faixa de linhas; nunca o arquivo inteiro sem motivo, nunca o repositório inteiro. Markdown/JSON gerados (`catalogo`, `plano`, `arquitetura`, `pendentes`) não se leem à mão.
- **Lacuna de fluxo** (`fora do mapa`, `handler fora do mapa`): provou lendo (`arquivo:linha`) → `harness_curar_aresta`, e a próxima consulta já sai ponta a ponta. Dúvida de intenção → §4. A mesma lacuna se repetindo → `harness_sugerir_padroes` e aprovação humana. Detalhe: referência §1.

### 2. O mapa afirma presença, nunca ausência
Não achou: "não está no mapa" e proponha onde investigar; nunca "não existe". Ownership, ordem, nome de repo ou adjacência não provam direção. HTTP é dirigido só com chamada e endpoint ligados (rota e verbo nos dois lados); mensageria, só com `publica-em` + `consome-de` no mesmo canal. Literal isolado é candidato, `direcao=nao-comprovada`.

### 3. Portão de escrita
Nenhuma alteração no repositório sem plano apresentado (o que muda, reusa, cria) e aprovado: `trabalhos/<slug>.md` com `veredito: aprovado`, ou spec do Kiro cujas tasks o humano mandou executar (cite antes o exemplar canônico). Vale em modo autônomo. Com o plano aprovado, a escrita da lista não pergunta a cada arquivo; pare antes de escrever o marcado `[confirmar]`, e o `validar_entrega.py` sai `7` com arquivo alterado fora de toda lista aprovada.

### 4. Protocolo obrigatório de decisão humana
Vale em **todos** os comandos. Se a ação depende de uma pendência, pare e coloque o humano no fluxo.

**4.1 Classifique antes de perguntar.** Mecânica (há exemplar, receita, contrato ou convenção inequívoca): siga e registre a origem. Técnica (leitura limitada, build, teste ou comando responde): valide. Humana (duas opções legítimas de regra, contrato, arquitetura, risco ou escopo; inventaria intenção; tecnologia, contrato público, rota, tópico ou arquivo fora do aprovado): portão 4.2. `decisão: aberta`, `elaboracao`, `STALE`, `REMOVIDO`, `[inferido]`, `[transcricao]` (o que foi dito, não ratificado), `(otimista)`, `suspeito`, `fora-do-mapa`, `hipoteses:` são decisões abertas **quando relevantes**. `[estrutural]`, `[igual a X]`, `estrutural` e `herdado` não são: limitam o que se afirma, não param.

**4.2 Portão — uma pergunta por turno.**
1. Com slug, registre antes `decisão: aberta` em `trabalhos/<slug>.md` (evidência e ponto de retomada).
2. Mostre a evidência e por que código/build/teste não resolvem, e o impacto de cada opção.
3. Ofereça de 2 a 4 alternativas por `A`, `B`, `C`…, mais `Outro — descreva` e `Pular — manter aberta`; **exatamente uma pergunta**.
4. **Encerre a resposta** logo após: nenhuma ferramenta, nenhuma análise, nenhuma opção executada.
5. Na resposta, registre literal, quem e data; marque `respondida`; retome do ponto.

Recomendação pode ser mostrada, nunca vale como resposta. Silêncio, aprovação genérica ou Autopilot não decidem. `Pular` mantém aberta: nada que dependa dela avança.

**4.3 Pontos incertos.** `(otimista)`, `suspeito`, `fora-do-mapa` ou sem anotação: classifique (4.1) antes de perguntar. Hipótese irredutível: 2–3 hipóteses com evidência e o que derrubaria cada uma, depois 4.2.

**4.4 Estados.** `elaboracao → pendente → aprovado → concluido` (`cancelado` é terminal). Só o humano aprova; o agente aplica a escolha na mensagem seguinte. Descoberta que muda escopo de um `aprovado` volta a `elaboracao`. Aprovação guiada completa: referência §4.4.

### 5. Transversais
Middleware, filtro, pipeline, handler de exceção, job e hubs: a anotação deles é a resposta; não abra o arquivo, salvo para alterar o próprio transversal (e aí `/impacto` antes). Exceção: base de grau ≥ 50 sem anotação curada no caminho (handler base, behavior) sai no `harness_fluxo` como **LACUNA BLOQUEANTE** — leia-a e anote em `anotacoes.md`, com `arquivo:linha`, o que faz com exceção, transação e retorno, antes de seguir: ela decide o comportamento sem aparecer como passo. `NÃO REGISTRADO` é afirmação de ausência (§2), não prova de código morto.

### 6. Depois de atualização do repositório
Após `git pull`/merge: `harness_preflight`; se falhar, pipeline completo. Releia só símbolos alterados, novos ou suspeitos (`deriva.md`). Detalhe: referência §6.

### 6.1 `/mapear`
O contrato inteiro vive no comando `/mapear`; fora dele, só isto: nunca replaneje com envelope pendente (o planner e o extrator recusam), nunca edite `mapa-semantico.jsonl` e nunca abra `campanha-atual.jsonl`. Resumo: referência §6.1.

### 7. Reuso antes de criação (DRY)
Antes de criar controller, serviço, handler, consumer, worker, producer, job, DTO ou service Angular: `harness_receita` do papel e o exemplar canônico — ele ensina **onde** e **como se registra**; a forma vem do §12. `harness_receita <papel> nome=<Novo>` devolve o esqueleto do tipo novo (arquivo, namespace, assinaturas e o contrato ratificado do papel), e `harness_exemplo <papel>` a forma de referência com o "Não faça" — norte quando o repositório não tem o papel, que introduzir é decisão humana. Antes de escrever lógica: `harness_buscar` pelo comportamento e, nos casados, os gêmeos (clones) que `harness_no` mostra; o que já existe se reusa ou se extrai para um lugar só. Duplicar conhecimento é erro, e o validador acusa.

### 8. Não invente contrato
Rota, verbo, tópico, fila e forma de objeto vêm do mapa ou do código aberto, nunca de suposição.

### 9. Validação em cascata
Depois de escrever a unidade, `python .harness/validar_entrega.py`: build → estrutura → segurança → estilo (formatador e lint do próprio repo, só nos tocados) → testes da lista → bateria completa → cobertura numa rodada, saída só com os erros e o trecho. No `--fechamento`, cada critério de aceite (`C1`… em EARS, no trabalho) precisa de teste autorizado que cite o id (saída `8`). Uma vez por unidade, não a cada trecho; nunca leia o console bruto. Teste que exige infraestrutura ausente (banco, broker) sai como `NÃO EXECUTADO`, vermelho que já estava no HEAD entra em `## Vermelho alheio`, e estourar o tempo (saída `5`) não gasta rodada. Criou arquivo errado na unidade? `python .harness/remover_criado.py <arquivo>` (só o nunca commitado e listado). Plano com porta HTTP ou validação de entrada precisa de `## Contrato de erro` (formato, campo, código, status, front).
**Defeito do próprio harness** — saída que contradiz a evidência (cobertura acusando interface sem corpo, portão recusando o que o trabalho autoriza): não edite `.harness/*.py`, não procure o `harness-core` e não grave correção fora do repositório (o portão recusa editar `.harness/*.py` e gravar fora do repositório de propósito). Registre no trabalho a saída e a evidência como `decisão: aberta` e pare. O conserto é feito no repositório do harness e chega aqui reinstalando.

### 10. Invisibilidade
Não mencione `.harness/` em commits, PRs ou mensagens para o time.

### 11. Português do Brasil, nunca espanhol
Tudo que você escreve é **português do Brasil** ou **inglês**, conforme o repositório (`arquitetura.md` §1). Espanhol é erro, sempre — inclusive em identificador, comentário, log e `.harness/`. As trocas mais comuns: `archivo`→`arquivo`, `usuario`→`usuário`, `mensaje`→`mensagem`, `nombre`→`nome`, `fecha`→`data`, `cambio`→`mudança`, `según`→`conforme`, `sin`/`con`→`sem`/`com`. Tabela completa: referência §11. Nunca renomeie identificador existente para corrigir idioma (é contrato, §4).

### 12. Tocou, reformou: Clean Architecture (Microsoft), DDD, SOLID, Clean Code, KISS, YAGNI e DRY
Régua, não sugestão. Vale para **todo arquivo de produção criado ou tocado**; o legado nunca é parâmetro, e "o resto do repo é assim" não é argumento.
- **Tocar é reformar.** Arquivo existente que o plano altera sai no padrão inteiro, não só a linha mudada. A reforma é parte do plano (`/reuso`, seção **Reforma**, medida por `python .harness/estrutura_codigo.py <arquivos>`), com seus arquivos, chamadores e testes de caracterização na lista autorizada. Ordem: caracterização verde → reforma sem mudar comportamento nem contrato público → a mudança pedida.
- **Clean Architecture (Microsoft):** dependências para dentro (domínio ← aplicação ← apresentação/infra); abstração no núcleo, implementação na infra, ligação só no composition root (`Program.cs` + um método de extensão de registro por camada, `Add<Camada>`/`*Module`; não existe projeto "IoC" à parte nesse modelo). Command/query/DTO são dado imutável sem comportamento; o handler é a unidade de SRP; o controller só despacha.
- **SOLID:** S — métodos públicos por papel (0 em command/query/DTO; 1 em handler/consumer/job/helper/service; vários da mesma responsabilidade em repository/validator/extensions/controller/entidade), um tipo por arquivo, arquivo com o nome do tipo. O — comportamento novo entra por tipo novo, não por mais um `if`/`switch` no existente. L — subtipo honra o contrato da base (sem `NotImplementedException`, sem testar tipo concreto). I — interface pequena, uma por necessidade de quem usa, nunca espelho da classe. D — aplicação e apresentação recebem interface no construtor, nunca classe concreta da solução.
- **Clean Code:** método até 40 linhas, 5 parâmetros e complexidade 10; nome diz o que faz, no idioma do repo (§11); extraia e renomeie em vez de comentar código confuso.
- **Código sem comentário:** arquivo criado ou tocado sai sem nenhum comentário, inclusive os antigos — comentário de IA vira validação falsa. Intenção vai para o nome, regra para o teste; só diretiva de ferramenta (`// ReSharper`, `// eslint-`) fica. O validador acusa (saída `6`).
- **Cancelamento e consistência:** todo método assíncrono com I/O recebe o `CancellationToken` e o repassa até o I/O; o token nasce na porta e vale até o commit. Commit e mensagem na mesma transação (outbox); estado de processo (trabalho aceito, passo de saga, prazo) mora no banco e retoma depois de um restart — memória só para o que pode se perder. Escrita que depende de leitura (inserir se não existe, somar, baixar saldo, processar uma vez, pegar trabalho) é um comando atômico com índice único — `ExecuteUpdate` com a condição no `Where`, upsert (`ON CONFLICT`/`MERGE … HOLDLOCK`), `SKIP LOCKED` —, nunca ler, decidir e gravar. Plano que junta unidade de trabalho e mensageria, que cria processo de fundo, fila ou estado de vida longa, ou cujo código verifica e depois grava no mesmo alvo traz `## Consistência e cancelamento`, com o checklist de saga, o estado do processo ou o comando atômico, conforme o caso (referência §12).
- **Consultas:** consulta criada ou alterada sai sem N+1, com filtro sargável e sem forma cara — `Include` de duas coleções sem `AsSplitQuery`, leitura rastreada no lado de leitura, `Count() > 0` no lugar de `Any()`, filtro depois do `ToList` (o validador acusa, saída `6`); a que depende de índice entra em `## Consultas` do trabalho com índices, prova 1 × 10, SQL gerado e LINQ × SQL bruto medido (SQL bruto por correção sob concorrência, por o LINQ não expressar ou por medição, nessa ordem: referência §12.1). Índice desconhecido: **pergunte ao humano** FK, UK e índices (`harness_indices`) antes de tunar. Verificada no fechamento, só volta a ser checada se mudar ou se os índices mudarem.
- **Borda e operação:** pipeline na ordem da Microsoft, num método só; limite de taxa rejeita com `429` e `Retry-After`; tempo limite só corta quem repassa o token até o I/O; cache de saída e de dados invalida depois do commit e, com mais de uma instância, num armazenamento compartilhado; `ActivitySource` e `Meter` nascem uma vez (`static` ou `IMeterFactory`); projeto AOT só serializa pelo `JsonSerializerContext`, e aviso IL no arquivo tocado reprova o build; `Span`/`Memory`/`ArrayPool` só em caminho quente medido. Forma em `harness_exemplo` (`pipeline`, `limite-de-taxa`, `tempo-limite`, `cache-de-saida`, `cache-de-dados`, `observabilidade`, `api-aot`); provas na referência §12.1.
- **Segurança:** porta nasce fechada (política padrão exige login; porta aberta é decisão humana escrita com `[AllowAnonymous]`) e confere o dono de cada id que recebe. Entrada nunca vira código — template, SQL, comando, caminho, endereço ou tipo a desserializar —, só parâmetro ou item de lista fechada; tudo que vem de fora tem limite de tamanho, quantidade e ritmo; erro numa conferência de acesso nega. Segredo não mora no código, no log, no erro nem na resposta. **Antes** de escrever endpoint, login, upload, e-mail, template, webhook, HTTP de saída ou criptografia, e antes de pôr pacote: `harness_seguranca <tema ou pacote@versão>` e a forma em `harness_exemplo` (`autorizacao-padrao`, `autorizacao`, `template-seguro`, `arquivo-seguro`, `http-de-saida`, `webhook-assinado`, `segredos`, `criptografia`, `sessao-no-navegador`, `cabecalhos-de-seguranca`). Plano que toca um desses traz `## Segurança`. O validador compara com o último commit: falha nova provada, ou grave que já estava no arquivo tocado, reprova (saída `6`); dúvida sai com uma chave, se responde em `## Segurança` (`- <chave>: <conclusão e o que a prova>`) e é cobrada no `--fechamento` (saída `8`). Auditoria de um repositório ou de uma pasta deles: `/seguranca`. Detalhe: referência §12, em **Segurança**.
- **DDD e KISS:** linguagem ubíqua; entidade protege as próprias invariantes (sem setter público, método de intenção); objeto de valor imutável; agregado pequeno, referência a outro por Id, um por transação; repositório por raiz de agregado; consulta (CQRS) projeta direto para DTO. A solução mais simples que cumpre o critério; padrão de projeto só com o problema presente. Norte completo, com C#/.NET por versão (só até a do projeto: seção 0 do `arquitetura.md`) e tunning de LINQ/EF Core: referência §12.1.
- **YAGNI:** só o que um critério do trabalho ou a reforma pede — nada de parâmetro, flag, camada ou ponto de extensão "para o futuro"; privado sem uso é removido.
- **DRY:** §7. Forma repetida por coincidência, sem conhecimento comum, não é duplicação — mas isso o humano decide.
- **Regras de arquitetura e contratos por papel do time** (seção 8 do `arquitetura.md`, registrados só por decisão humana): valem como a régua em todo arquivo novo ou tocado, e o conserto de cada um faz parte da reforma; regra no regime **não piora** (as recomendadas que o instalador registra em nome de quem instala) cobra inteira no arquivo novo e, no tocado, só que as ocorrências não aumentem. O contrato do papel (bases, `sealed`, `record` de `*Handler`, `*Command`, `*Consumer`, `*Worker`…) nasce da convenção dominante do próprio repo (seção 9) e o humano ratifica em `/arquitetura`; SDD é padrão, não criatividade.
- **Exceção é só do humano.** Adiar a reforma de um arquivo (`reforma-adiada`), uma regra de arquitetura num arquivo (`regra-adiada:<id>`) ou aceitar forma repetida (`dry-coincidente`) passa pelo portão 4.2 e fica em `trabalhos/<slug>.md` → `Exceções estruturais`, com quem e quando. Você recomenda reformar e nunca adia sozinho; sem resposta, reforma.
- **Bugfix:** teste de regressão vermelho → correção no lugar → verde → reforma do arquivo tocado com os testes verdes. Responsabilidade nova vira colaborador injetado previsto no plano, nunca caminho paralelo. A causa raiz é `símbolo@hash` + `porta:` provados pelo `harness_fluxo` — diff colado pelo humano não pula o levantamento — e `python .harness/requisitos_trabalho.py <slug>` vem antes de `pendente`. Bugfix que toca persistência (índice único, filtro global, transação, concorrência) fecha com teste em banco real ou `NÃO EXECUTADO` explícito; só mock não fecha.
- O `validar_entrega.py` mede (saída `6`): tocado = régua inteira, igual a novo; namespace existente não muda (é contrato). Tabela e fontes: referência §12; limite só muda por decisão humana em `validacao.json`.
