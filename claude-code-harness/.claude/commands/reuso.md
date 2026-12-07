---
description: Dossie interativo antes de implementar
---

# /reuso — dossiê interativo antes de implementar

Entrada:
- `/reuso <tarefa em linguagem de negócio>` inicia um trabalho;
- `/reuso --continuar <slug> [complemento]` retoma um trabalho existente, inclusive descoberta vinda de `/impacto` ou `/implementar`;
- `/reuso --continuar <slug>` sobre trabalho `pendente`, sem complemento, abre a revisão e aprovação guiada — não exige editar Markdown manualmente.

Saída: dossiê fechado e decisão de aprovação conduzida no chat, sem tocar em código. Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`.

## Passo zero — bugfix ou feature
É a **primeira ação** de `/reuso <tarefa>`: antes de preflight, MCP, busca, leitura ou criação do trabalho, faça exatamente uma pergunta com `AskUserQuestion` e encerre o turno:
- **Bugfix** — corrigir comportamento errado de um fluxo que já existe.
- **Feature** — comportamento novo.

Pergunte sempre, mesmo quando a tarefa parecer óbvia; pode mostrar sua leitura como recomendação, mas ela não vale como resposta. `Pular` não é resposta: sem tipo, o trabalho não sai de `elaboracao`.

Com a resposta em mãos, crie o trabalho (passo 1 abaixo) já com `tipo: bugfix|feature`, a resposta literal, autor e data, e siga.

## Estado e retomada
1. Ao iniciar, derive slug estável e crie `trabalhos/<slug>.md` com `veredito: elaboracao`, `tipo`, tarefa original, critérios pedidos, ponto de retomada e seção `Decisões`.
2. Ao continuar, leia o trabalho primeiro. Preserve tarefa, evidências, fotografia e respostas. Complemento que mude comportamento, contrato, arquivos, risco, validação ou escopo retorna qualquer estado anterior a `elaboracao` e registra por quê.
3. Trabalho `cancelado` só pode ser reaberto por resposta humana explícita a uma pergunta de reabertura; se aceito, volta a `elaboracao`.
4. Para cada decisão humana, registre `decisão: aberta` antes de perguntar. Faça uma pergunta; nada entre ela e a resposta. Com a resposta em mãos, o primeiro passo é registrá-la (literal, autor/data, `respondida`); depois retome.
5. Dúvida mecânica/técnica não vira pergunta: resolva pelo exemplar, leitura limitada, parser, build ou teste e documente evidência.
6. `pendente` exige zero decisões/lacunas abertas, lista fechada de arquivos, fotografia técnica atual e cobertura integral dos critérios. É proibido manter `pendente` com "perguntas ao humano", alternativas, "confirmar depois", escolha delegada ao `/implementar` ou requisito obrigatório tratado como opcional.

## Preflight
1. Antes de usar catálogo, plano, deriva, arquitetura, topologia ou saúde, execute o preflight comum e compare o objeto de geração completo `{id, origem, head, dirty, catalogo_hash}`; igualdade apenas de `geração.id` ou HEAD não basta.
2. Se falhar, execute `python .harness/extrair.py` → `python .harness/planejar_mapeamento.py` → `python .harness/arquitetura.py` e repita o preflight.
3. Topologia federada só sustenta ownership como o par indivisível `topologia-repos.json` + `topologia-repos.md`, com JSON `schema_version=2` e geração local completa atual. Par ausente, parcial ou obsoleto significa ownership federado não avaliado.
4. Saúde só sustenta caracterização quando `saude.json` corresponde à geração local completa atual e atende à janela temporal. Caso contrário, registre `sem dados`.

## Via de consulta: MCP primeiro
O levantamento inteiro cabe nas ferramentas MCP do harness, que recortam no servidor e devolvem `arquivo:linha` e `hash`: `harness_preflight` (estado dos gerados), `harness_vocabulario` (sinônimos), `harness_buscar` (nós casados), `harness_no` (anotação, mapeamento e procedência), `harness_simbolo_plano` (`estado`, `tier`, `piso_tier`, evidências), `harness_receita` (exemplar canônico do papel; com `nome=` devolve o esqueleto do tipo novo), `harness_exemplo` (forma de referência do papel, com o que não fazer), `harness_arquitetura` seções 8 e 9 (regras do time e contratos por papel), `harness_regras`, `harness_fluxo`, `harness_impacto`/`harness_impacto_federado`, `harness_transversais`, `harness_saude`, `harness_topologia`, `harness_pendentes` e `harness_trabalhos`. Os Markdown equivalentes somam megabytes em repositório grande, e o dossiê precisa de algumas dezenas de linhas deles. O tamanho real é do seu repo; não presuma o de outro.

Alternativa declarada: sem a MCP do harness na sessão, diga isso em uma linha e faça o mesmo levantamento por grep nos Markdown gerados e pelos scripts. Nada no dossiê muda; muda o preço.

## Levantamento
1. Extraia termos e converta cada obrigação da tarefa num **critério de aceite com id** (`C1`, `C2`…) em EARS — seção **Critérios de aceite** do dossiê. Expanda termos com `harness_vocabulario` (alternativa: `vocabulario.md`).
2. Busque os termos com `harness_buscar` (alternativa: grep em `catalogo.md`). Liste nós casados e motivo.
3. Leia anotações e mapeamento dos nós com `harness_no`, e a procedência com `harness_simbolo_plano`. Marcador relevante (`[inferido]`, suspeito, hipótese, fora-do-mapa) passa pela classificação comum: confirme tecnicamente ou pergunte e pare. `[estrutural]` e `[igual a X]` não são decisão aberta, mas também não provam regra: exemplar canônico cuja única procedência é `estado=estrutural` descreve forma, não comportamento, e precisa de leitura antes de virar receita. `[igual a X]` transfere comportamento do exemplar `X`, nunca o contexto dele.
4. Consulte a receita do papel por `harness_receita <papel>` e as seções necessárias por `harness_arquitetura`; sem a MCP, execute `python .harness/arquitetura.py` e leia somente papéis envolvidos, decisões e saúde.
   - Precedência: canônico humano `OK` → receita → heurística apenas sem decisão anterior.
   - `STALE`/`REMOVIDO`: abra decisão, encaminhe revisão via `/arquitetura`, pergunte e pare; nunca faça fallback.
   - Saúde ausente/antiga/de outra geração = `sem dados`. Saúde alta atual inclui caracterização e `/impacto`.
4.1. **Consultas ao banco:** para cada consulta que o plano cria ou altera, `harness_indices <Entidade>` diz a chave, as FKs, as UKs e os índices da tabela e de onde vêm. Desconhecidos (ou só do modelo, sem snapshot, migração, SQL ou informado) e a consulta filtra ou ordena por coluna que não abre índice conhecido: **pergunte ao humano** FK, UK e índices — uma pergunta, com o SQL que os lista (o `harness_indices` traz), e encerre o turno; na resposta, grave em `.harness/indices-informados.json`. Nunca presuma índice.
5. Abra somente nós casados e exemplares. Para ultrapassar seis arquivos, mostre arquivos/custo, pergunte se amplia, restringe ou pula e encerre.
6. Para toda porta ou contrato, o fluxo forward é obrigatório — por `harness_fluxo`, que já prefere o curado de `fluxos-e2e.md`: identifique porta, sequência, contrato e limites. HTTP usa direção somente com chamada+endpoint ligados e rota/verbo comprovados nos dois lados. Mensageria usa direção somente com `publica-em` + `consome-de` para o mesmo canal; literal isolado identifica candidato e permanece `direcao=nao-comprovada`. Contrato sem dono relevante deve ser resolvido ou perguntado antes de fechar.
7. Use o par topológico schema 2 atual para ownership federado; não infira dono ou direção do resumo Markdown, nome do repo, adjacência ou literal.
8. Rode `harness_impacto` (alternativa: `extrair.py --impacto`) para **qualquer** alteração de contrato, rota ou tópico/fila, independentemente de estar em `Reusar`, `Estender` ou `Criar`. Rode também para cada `Estender`. Dependente, risco, arquivo fora do escopo ou limite federado relevante abre decisão antes de continuar.
9. Trate `dependentes_primeiro_nivel` da deriva como aviso e raio de impacto. Inclua os relevantes no impacto e na fotografia, sem converter backlog não tocado em fila humana.

## Bugfix: corrigir no lugar
Quando `tipo: bugfix`, o padrão é **consertar o fluxo que já existe**, não construir outro ao lado dele.
1. Localize a causa raiz em `símbolo@hash` e `arquivo:linha` do fluxo defeituoso (`harness_fluxo` da porta afetada). Sintoma sem causa localizada é lacuna.
2. A correção altera os arquivos desse fluxo. `Criar` só aceita arquivo de teste e os colaboradores que a reforma do arquivo tocado extrair (seção Desenho, item 4) — extrair responsabilidade do mesmo fluxo não é caminho paralelo.
3. É proibido criar classe, método, handler, rota, consumer ou fluxo paralelo e deixar o antigo como resíduo. Se a correção no lugar for de fato inviável, isso é decisão humana (portão 4.2): mostre a evidência de por que o conserto no lugar não serve e, na opção de criar, inclua no plano a **remoção ou migração do antigo** — arquivos, chamadores (`harness_impacto` do símbolo antigo) e testes antigos — dentro dos arquivos autorizados. Recomendação sua não substitui a resposta.
4. Inclua um **teste de regressão** que reproduz o defeito: precisa falhar antes da correção e passar depois.

## Desenho: Clean Architecture (Microsoft), SOLID, Clean Code, YAGNI e DRY — e o tocado sai reformado
O plano já nasce dividido, porque a lista de arquivos autorizados é fechada aqui. A forma segue a Microsoft (referência §12), não o legado; a receita do repositório diz onde fica e como se chama. Isto é régua, não sugestão.
1. Cada comportamento novo é um tipo com um papel: command/query/DTO (dado imutável, sem método), handler (1 ponto de entrada), validator (regras no pipeline, não no handler), repository/serviço de infraestrutura (atrás de uma interface do Core/Application). Um tipo por arquivo: command e handler são dois arquivos.
1.1. **Contrato do papel e esqueleto.** Para cada tipo novo, `harness_receita <papel> nome=<Novo>` devolve o esqueleto pela forma do exemplar canônico — arquivo, namespace, assinaturas e o **contrato ratificado** do papel (seção 8 do `arquitetura.md`: base, `sealed`, `record`) — e `harness_exemplo <papel>` a forma de referência com o que não fazer. Contrato ratificado é régua: o validador sai `6` sem ele. Papel que o repositório ainda não tem (worker, producer, consumer, job, outbox…) é decisão humana para introduzir; o exemplo é o norte da forma, não a autorização.
2. **Camadas e DIP:** o handler/serviço da aplicação recebe **interfaces** no construtor, nunca classe concreta da solução; a interface mora no Domain/Application, a implementação onde ela vive hoje (infra ou o projeto que a hospeda) e o registro interface → implementação vai para o composition root, por um método de extensão de registro da camada (`Add<Camada>`/`*Module`) chamado do `Program.cs` — não se cria projeto "IoC". O controller só monta o command e despacha.
3. **ISP e OCP:** interface pequena, uma por necessidade de quem a consome, nunca espelho da classe. `Estender` uma classe só quando o comportamento é da MESMA responsabilidade dela; responsabilidade nova vira colaborador novo, injetado por interface.
4. **Reforma dos arquivos tocados (obrigatória).** Todo arquivo de produção **existente** que o plano altera sai no padrão inteiro, não só a linha mudada. Rode `python .harness/estrutura_codigo.py <arquivos existentes do plano>` e leve o diagnóstico para a seção **Reforma** do dossiê — ele inclui as **regras de arquitetura** decididas pelo humano (seção 8 do `arquitetura.md`) que cada arquivo viola hoje, com o conserto de cada uma: cada ponto → desenho da correção (colaborador extraído, interface criada e registrada, privado morto removido, duplicação unificada) → arquivos que entram, inclusive chamadores (`harness_impacto`) quando a assinatura pública muda → teste de caracterização que trava o comportamento atual antes de mexer. Reforma não muda comportamento nem contrato público (rota, verbo, tópico, fila, forma serializada); se precisar mudar, é decisão humana.
5. **Exceção é do humano.** Reforma desproporcional à tarefa (ex.: arquivo de 2.000 linhas tocado por uma linha) não se resolve sozinho: mostre o custo medido pelo diagnóstico e faça a pergunta do portão 4.2 — **reformar tudo** (recomendado), **reformar parte e adiar o resto** ou **adiar**. A resposta vai para `## Exceções estruturais` (`reforma-adiada`, com quem e quando), que o validador lê. Sem resposta, o plano reforma. O mesmo vale para forma repetida por coincidência (`dry-coincidente`). E para regra de arquitetura num arquivo cujo conserto não cabe agora: `regra-adiada:<id>`, e o arquivo só não pode piorar naquela regra.
6. **YAGNI:** só entra o que um critério da tarefa ou a reforma pede — nada de parâmetro, flag, camada ou ponto de extensão "para o futuro". A interface existe porque o consumidor depende dela (DIP), não "para trocar depois".
7. **DRY:** antes de criar, `harness_buscar` pelo comportamento e, nos casados, os gêmeos (clones) que `harness_no` mostra; o que já existe se reusa ou se extrai para um lugar só. O validador compara a forma de cada método entregue com o catálogo inteiro.
8. Bugfix corrige no lugar (seção Bugfix) e a reforma do arquivo tocado vem depois do teste de regressão verde.
O `validar_entrega.py` mede isso no `/implementar` (saída `6`): arquivo tocado é medido pela régua inteira, igual a novo. Desenho que não divide ou não reforma volta como erro.

## Plano de testes (feature e bugfix)
1. **Tipos praticados.** Levante todos os tipos de teste que a aplicação já faz, com evidência: projetos `*Tests`/`*.Tests`/`*.spec.ts`, frameworks (xUnit/NUnit/MSTest, Jest/Karma/Jasmine, Cypress/Playwright), integração (`WebApplicationFactory`, Testcontainers, banco em memória), contrato, snapshot/`Verify`, e2e, e os comandos que o CI roda (`azure-pipelines*.yml`, `.github/workflows`, `package.json` scripts, `*.runsettings`). Ler esses arquivos de configuração é levantamento técnico e não conta no limite de seis arquivos de código.
2. **Matriz de testes.** Para **cada** arquivo de produção alterado ou criado: `arquivo → tipo de teste → arquivo de teste → caso(s) → critérios (C1…) → comando`. Todos os tipos praticados entram. Um tipo só fica fora com evidência de que não alcança aquele arquivo (ex.: e2e só do front, arquivo é backend), escrita na matriz e visível no portão de aprovação.
2.1. **Critério → teste.** Todo critério de aceite tem ao menos um teste autorizado que cita o id dele numa string: xUnit `[Trait("Criterio", "C1")]`, NUnit `[Category("C1")]`, MSTest `[TestCategory("C1")]`, `DisplayName = "C1: …"`, Jest/Jasmine `it('C1: …')`. O `validar_entrega.py --fechamento` sai `8` com critério sem teste que o cite.
2.2. **Consulta → teste de contagem.** Cada consulta criada ou alterada que lista ou percorre itens tem um teste de contagem de comandos 1 × 10 (`harness_exemplo teste-contagem-consultas`): o número de comandos ao banco com 1 e com 10 itens é o mesmo. É a prova de "livre de N+1" da seção **Consultas**.
2.3. **Concorrência e paginação → teste da borda.** Comando que altera agregado editado por mais de um (dois usuários, usuário e job) tem token de concorrência e um teste do conflito — versão lida antiga vira `409`, nunca grava por cima (`harness_exemplo concorrencia-otimista`); listagem de tabela que cresce sem limite pagina por chave e o teste cobre a virada de página com empate na coluna de ordenação (`harness_exemplo paginacao-por-chave`). Token novo e índice novo são migração: decisão humana.
3. **Caracterização antes da reforma.** Cada arquivo existente da seção **Reforma** tem teste que trava o comportamento atual (entrada → saída, efeitos e exceções do que vai ser movido), escrito e verde antes de mexer na estrutura. Ele entra na matriz.
4. **Cobertura mínima de 90% de linhas por arquivo** alterado ou criado, medida pela ferramenta que o repo já usa (coverlet/`--collect:"XPlat Code Coverage"`, `ng test --code-coverage`, `jest --coverage`). Registre também ramos. Ferramenta de cobertura ausente no repo é tecnologia nova: decisão humana. Arquivo legado cujo alcance de 90% exigiria testar muito além da tarefa também é decisão humana; nunca rebaixe a meta sozinho.
5. Todo arquivo de teste (novo ou alterado) entra na lista fechada de **Arquivos autorizados** — o portão de escrita recusa o que não estiver lá.

## Dossiê obrigatório
- **Tarefa e estado**: tarefa, `tipo` (bugfix/feature), complementos e ponto de retomada.
- **Causa raiz** (só bugfix): sintoma, `símbolo@hash`, `arquivo:linha`, teste de regressão e confirmação de que nenhum fluxo novo foi criado — ou a decisão respondida que autorizou, com o plano de remoção do antigo.
- **Matriz de testes**: tipos praticados com evidência, matriz por arquivo e comando de cobertura com a meta de 90% por arquivo.
- **Critérios de aceite** (`## Critérios de aceite`): um por linha, com id e em EARS — `- C1: QUANDO <gatilho>, O SISTEMA DEVE <resposta>`; variantes `ENQUANTO <estado>, …`, `SE <condição indesejada>, ENTÃO O SISTEMA DEVE …`, `ONDE <recurso opcional>, …` e `O SISTEMA DEVE …` para o que vale sempre. Um comportamento observável e testável por critério; "e"/"ou" escondendo dois vira dois. O id não muda depois da aprovação (o teste o cita); critério removido deixa o id vago, nunca reusado.
- **Cobertura dos critérios**: `C1 → evidência/alteração → teste que cita C1 → validação`. Nenhum critério pode ficar opcional, implícito ou sem teste/check.
- **Decisões**: abertas/respondidas com evidência, resposta, autor e data.
- **Reusar / Estender / Criar**: mudança exata, receita, exemplar, origem, estado e saúde; para cada arquivo criado, a responsabilidade única dele em uma frase.
- **Reforma**: para cada arquivo de produção existente da lista, o diagnóstico de `estrutura_codigo.py` (ou "já está no padrão") — régua e regras de arquitetura violadas, com o conserto —, o desenho de cada correção, os arquivos e chamadores que ela traz e o teste de caracterização.
- **Exceções estruturais** (`## Exceções estruturais`): só com decisão humana respondida — `` `arquivo` — reforma-adiada|dry-coincidente — motivo — decisão: quem data``. Vazia é o normal.
- **Contrato de erro** (`## Contrato de erro`, obrigatório quando o plano cria ou toca porta HTTP — controller, endpoint, consumer que responde — ou validação de entrada — validator, `ModelState`, `AddError`): como o cliente descobre qual campo falhou. Uma linha cada: **formato** da resposta de erro (o envelope do projeto, ex.: `ProblemDetails`/`ValidationProblemDetails`, e não texto solto), **campo** (como cada erro identifica a propriedade do corpo que falhou — nunca só uma mensagem), **código estável** (identificador que o front e os testes usam, que não muda com o texto), **status HTTP** de cada caso (400/404/409/422…) e **o que o front faz** com isso (onde mostra, em qual campo foca, o que traduz). Sem a seção o `validar_entrega.py --fechamento` sai `8`; no dossiê é lacuna e impede `pendente`. Mudança num contrato de erro já público (campo, código, status) é contrato: decisão humana.
- **Consultas** (`## Consultas`, obrigatória quando o plano cria ou altera consulta ao banco que filtre ou ordene por coluna sem índice conhecido, ou em tabela de índices desconhecidos): por `Classe.Metodo`, um subtítulo com **índices** usados (do `harness_indices` ou informados pelo humano), **N+1** (o teste de contagem 1 × 10), **SQL gerado** (`ToQueryString()`) e **LINQ × SQL bruto** — os dois medidos com os mesmos dados (plano de execução, leituras lógicas, tempo) e a escolha. Índice novo é migração e SQL bruto muda o padrão do repositório: as duas são decisão humana (portão 4.2). Consulta já verificada e não alterada não entra. Sem o registro, o `validar_entrega.py --fechamento` sai `8`.
- **Consistência e cancelamento** (`## Consistência e cancelamento`, obrigatória quando o plano junta unidade de trabalho e mensageria — commit e publicação, ou consumo): onde a **transação** fecha; até onde o **CancellationToken** vale (até o commit; depois dele, nada obrigatório no token da requisição); **outbox e idempotência** (a mensagem não se perde nem duplica o efeito); e **saga** — as quatro condições respondidas: muda estado em mais de um agregado ou serviço; há passo remoto; falha posterior exige compensar passo anterior; espera evento externo ou prazo. As quatro juntas pedem saga (introduzir é decisão humana); faltou uma, basta agregado por transação + evento de domínio + outbox. Sem a seção, o `--fechamento` sai `8`.
- **Checagem da constituição** (`## Checagem da constituição`): uma linha por princípio — `princípio | passa / não passa / não se aplica | evidência (arquivo, desenho ou comando)`. Princípios: camadas com dependência para dentro; um papel por tipo e um tipo por arquivo; DIP (interface no construtor); ISP e OCP; DDD (invariante na entidade, objeto de valor, outro agregado por Id); KISS e YAGNI (nada além dos critérios); DRY (comportamento buscado, gêmeos vistos); sem comentário; idioma do repositório (§11); contrato público inalterado ou decidido; testes (matriz, 90%, critério → teste); o **contrato de erro** (porta HTTP ou validação de entrada: seção completa e envelope do projeto), **cancelamento** (token da porta até o I/O, válido até o commit), **consultas** (sem N+1, filtro sargável, índice conhecido ou perguntado, LINQ × SQL bruto medido quando tunada), **consistência** (outbox, idempotência, saga avaliada), e cada **regra de arquitetura** ativa e cada **contrato por papel** ratificado da seção 8 do `arquitetura.md`, uma linha por id — inclusive as regras **cobradas no plano** (sem detector: o validador não as mede, então a evidência da linha é a única garantia). `não passa` só sai corrigindo o desenho ou com exceção humana respondida em `Exceções estruturais`; `não se aplica` diz por quê.
- **Não está no mapa**: termo e investigação; bloqueio impede finalização.
- **Impacto**: por símbolo, contrato/rota/tópico, dependentes de primeiro nível e limites fora do grafo/federação.
- **Arquivos autorizados**: lista fechada, já dividida por responsabilidade e incluindo tudo o que a reforma cria, altera ou remove (seção Desenho). **Um caminho completo por linha, relativo à raiz, entre crases** (agrupar por subtítulo ou rótulo, como `### Produção`/`### Testes`, pode) — sem abreviação (só o nome, `…/`, `{A,B}`, "mesma pasta"): o portão e o validador leem esta lista, e entrada abreviada ou ambígua faz o validador acusar ou parar. Arquivo que o humano quer revisar antes de ser escrito (contrato público, composition root, configuração compartilhada, código de outro time) leva `[confirmar]` na própria linha — pergunte na aprovação quais são; só esses param a implementação, o resto da lista é escrito sem pedir licença.
- **Alterações alheias** (opcional): arquivos que já estavam alterados antes do trabalho e não fazem parte dele, um caminho por linha, declarados pelo humano. O `validar_entrega.py` sai `7` com qualquer arquivo alterado fora das listas aprovadas e fora desta seção.
- **Validação**: comando e asserção que comprovam cada critério.
- **Fotografia técnica**:
  - objeto de geração completo `{id, origem, head, dirty, catalogo_hash}` do catálogo/plano/deriva e estado observado de HEAD/dirty;
  - estado de ambos os arquivos do par topológico, `schema_version=2` e gerações completas dos repos; estado e geração completa da saúde, quando usados;
  - tabela obrigatória `papel | símbolo@hash | arquivo | evidência`, cobrindo **todo nó, exemplar, contrato e item de impacto** que sustenta o plano, inclusive portas e dependentes relevantes;
  - fluxo forward obrigatório de cada porta/contrato, com rota+verbo ou tópico/fila, sequência e direção apenas quando comprovada; use `direcao=nao-comprovada` nos demais casos;
  - ownership federado sustentado pelo par topológico atual e limites não avaliados;
  - lista fechada dos arquivos autorizados vinculada aos símbolos/contratos que justificam cada arquivo.

## Fechamento e aprovação guiada
Quando o levantamento parecer fechado:
1. Reexecute o preflight e confirme que a **Fotografia técnica** ainda representa a geração completa, HEAD/dirty e o par topológico atuais.
2. Releia a tarefa original linha por linha e confronte com **Cobertura dos critérios**, fotografia, arquivos e validação.
3. Procure contradições como `obrigatório` × `opcional`, comparer/contrato diferente do código, "confirmar", "sugestão" ou asserção que não prova o requisito. Isso é lacuna técnica: volte a `elaboracao` e resolva; não ofereça aprovação.
4. Confirme que toda alteração de contrato/rota/tópico teve impacto executado e que toda porta/contrato tem fluxo forward. Lacuna impede `pendente`.
4.1. Confirme que `tipo` está respondido, que todo arquivo de produção alterado/criado aparece na **Matriz de testes** com todos os tipos praticados (ou exclusão justificada) e meta de 90%, e que os arquivos de teste estão nos autorizados. Em bugfix, `Criar` com arquivo que não é teste nem colaborador extraído pela reforma, sem decisão respondida e plano de remoção do antigo, é lacuna.
4.2. Confirme que todo arquivo de produção existente da lista tem diagnóstico e reforma desenhada com teste de caracterização — ou exceção humana registrada em `Exceções estruturais`. Arquivo tocado sem uma das duas é lacuna; exceção escrita por você, sem resposta humana, também.
4.2.1. Confirme que, se o plano cria ou toca porta HTTP ou validação de entrada, existe `## Contrato de erro` com formato, campo, código estável, status HTTP e o que o front faz; falta de qualquer item é lacuna.
4.2.2. Confirme que cada consulta criada ou alterada que depende de índice está em `## Consultas` com os quatro itens, que índice desconhecido foi perguntado (resposta em `indices-informados.json`), e que plano com unidade de trabalho e mensageria tem `## Consistência e cancelamento` com o checklist de saga respondido. Falta de qualquer um é lacuna.
4.3. Confirme que toda obrigação virou critério com id e em EARS, que cada critério tem teste na **Matriz de testes** que cita o id, e que a **Checagem da constituição** cobre todo princípio, regra ativa e contrato ratificado, sem `não passa` fora de exceção humana. Falta de qualquer um é lacuna.
5. Com zero lacunas, altere `elaboracao → pendente`, registre telemetria com `python .harness/telemetria.py` (campos em `.harness/telemetria.md`; falha de telemetria nunca para o trabalho) e apresente uma revisão compacta: tipo, comportamento, critérios de aceite (EARS), causa raiz (bugfix), decisões, impacto, reforma (o que cada arquivo tocado ganha), checagem da constituição, fotografia técnica, arquivos, cobertura dos critérios, matriz de testes e comandos de validação.
6. Faça exatamente uma pergunta com `AskUserQuestion` (as 4 opções abaixo como botões; sem a ferramenta, em texto com as letras) e encerre:
   - **A. Aprovar** — autorizar promoção para `aprovado`.
   - **B. Solicitar ajustes** — voltar a `elaboracao`; o humano descreve o ajuste.
   - **C. Manter pendente** — não alterar estado.
   - **D. Cancelar** — registrar `cancelado`.
   - **Outro** — a ferramenta já oferece; **Pular** equivale a C.

Com a resposta em mãos, aplique apenas a escolha humana:
- **A:** escreva `veredito: aprovado` e `aprovação: <quem> | <data> | portão guiado`; não implemente; informe o comando `/implementar`.
- **B:** escreva `veredito: elaboracao`, registre o ajuste e retome. Se veio apenas `B`, pergunte qual ajuste e pare.
- **C/Pular:** mantenha `pendente` e encerre sem promover.
- **D:** escreva `veredito: cancelado`, autor/data e encerre.

Invocar `/reuso --continuar <slug>` em dossiê já `pendente` executa primeiro essa revisão de cobertura e fotografia e, se íntegra, apresenta o mesmo portão. O agente nunca escolhe por conta própria; porém pode e deve editar o veredito após a resposta explícita, evitando que o humano precise abrir o arquivo.

Telemetria conta perguntas realmente feitas/respondidas, inclusive o portão de aprovação.
