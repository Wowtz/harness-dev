---
description: Feature grande ou emergencial dividida em partes que rodam em paralelo, cada sessão nos seus arquivos, com validação completa no fim
---
# /reuso-granular — um raiz que planeja, abre e conduz partes em paralelo; validação completa no fim

Para feature grande, emergencial ou que exige paralelismo, às vezes em mais de um repositório. É esporádico e tem mais
permissão que o fluxo normal: o raiz abre e acompanha as sessões das partes e grava trabalho em todos os repositórios
da árvore. As partes escrevem ao mesmo tempo, no mesmo checkout, cada uma só nos arquivos dela. Nenhuma parte entrega
uma coisa completa sozinha; o todo é validado no fim, na integração.

Entrada:
- `/reuso-granular <tarefa em linguagem de negócio>` inicia um raiz.
- `/reuso-granular --continuar <slug-raiz> [complemento]` planeja o raiz: levantamento, forma, partição, contrato e briefs, até `pendente`.
- `/reuso-granular --aprovar <slug-raiz>` faz o próximo portão pendente: **o do raiz primeiro**, depois o das partes.
- `/reuso-granular --abrir <slug-raiz>` abre ou retoma as sessões da vez e registra o id de cada uma.
- `/reuso-granular --sincronizar <slug-raiz>` traz para o raiz o que as partes decidiram e acrescentaram, e roda as checagens da partição.
- `/reuso-granular --status <slug-raiz>` só lê: estado de cada parte (inclusive de outro repositório), decisões abertas, sessões, versão do harness por repositório e o próximo passo.
- `/reuso-granular --responder <slug-parte> <decisão>` leva à parte uma decisão respondida no raiz.
- `/reuso-granular --pausar <slug-raiz>` e `--retomar <slug-raiz>` param e retomam a árvore inteira.
- `/reuso-granular --parte <slug-parte>` é a sessão de uma parte (planejamento ou implementação, conforme o estado dela).
- `/reuso-granular --integrar <slug-raiz>` integra e valida uma onda e, depois da última, o todo.

`--sincronizar`, `--abrir` e `--status` o raiz roda sozinho, sem perguntar. `--aprovar`, `--responder` e o fim de
`--integrar` dependem sempre de resposta humana. Valem o **Protocolo obrigatório de decisão humana**, o **Preflight
comum dos gerados** e o portão de escrita de `CLAUDE.md`, e o `/reuso` inteiro, exceto onde este comando diz outra coisa.
Toda pergunta é uma só, com `AskUserQuestion`; com a resposta em mãos, o primeiro passo é registrá-la.

## Vocabulário
- **Raiz**: o trabalho que planeja e conduz o todo. Não escreve código.
- **Parte**: o trabalho de um pedaço, dona exclusiva dos arquivos da lista dela.
- **Sessão da parte**: a sessão do Claude Code em que se digitou `/reuso-granular --parte <slug>`. O hook de vínculo a liga àquela parte; abrir a mesma parte em outra sessão transfere o vínculo (uma parte tem um escritor só).
- **Geração do meio**: a sessão que planeja uma parte. **Folha**: a sessão que a implementa.
- **Onda**: partes que podem ser escritas ao mesmo tempo. A onda seguinte começa com a anterior integrada.

## O que o harness garante sozinho
Confira pela saída dele; não repita à mão.
- Portão: o raiz não autoriza escrita de código. A parte autoriza com o raiz `particionado` e não pausado, **só para a sessão dela e só nos arquivos dela**; arquivo de outra parte é recusado na hora. Várias partes `aprovado` ao mesmo tempo no mesmo checkout é o normal.
- Portão: a sessão do raiz grava `trabalhos/*.md` nos repositórios listados em `repositorios:` do raiz (cria partes, leva respostas, sincroniza). Código, gerados e registros por script de lá continuam fechados.
- Validador: a parte valida **só a estrutura** dos arquivos dela, porque as irmãs estão escrevendo no mesmo checkout e dois builds ao mesmo tempo disputam `obj/` e `bin/`. O `--fechamento` verde da parte grava `trabalhos/<slug-parte>.entrega.json`.
- Validador: o raiz valida a união das partes locais com build, estrutura, consultas, estilo, testes, cobertura, critérios e escopo. Arquivo de parte que mudou depois da entrega é escopo. O `--fechamento` do raiz exige toda parte local `concluido`. Arquivo listado por duas partes para tudo (saída `5`).
- `python .harness/arvore_trabalhos.py checar <slug-raiz>`: dona única, tabela da **Partição** contra as listas das partes, todo critério com parte, acréscimos da regra 2 a copiar. `status <slug-raiz>`: a árvore inteira, com as partes de outro repositório lidas pelos `repositorios:` do raiz.
- `harness_trabalhos` sem slug mostra a árvore (veredito, onda, ordem, sessão, decisões abertas, partes de outro repositório); com `secao=` lê só uma seção.
- Telemetria por `python .harness/telemetria.py`; falha nunca para o trabalho.

## Permissões e limites
- O raiz **abre e gerencia as sessões** das partes com a ferramenta de sessões do app (abrir sessão numa pasta com um prompt e um modelo, mandar mensagem, ver o estado). Sem a ferramenta, mostra o brief e o humano abre.
- O raiz lê qualquer repositório da árvore e roda nele os scripts do harness (status, checagem, validação de integração).
- Só o humano aprova e decide. Aprovar em lote é permitido, mas é resposta explícita a uma pergunta.
- Commit, push e PR/MR são do raiz, a pedido do humano, por `python .harness/enviar.py` (§10), e só de onda integrada: antes disso ele recusa os arquivos das partes. Parte não envia.
- Cada trabalho mora em `.harness/trabalhos/` do repositório dos arquivos dele. A parte nunca escreve no raiz nem em outra parte; o raiz escreve nas partes só o que este comando manda (criação, respostas, estado).
- Antes de abrir parte num repositório, confira a versão do harness (`status` mostra): versões diferentes entre os repositórios param a abertura até o humano reinstalar.

## Passo zero
Só em `/reuso-granular <tarefa>`, igual ao `/reuso`: a primeira ação é uma pergunta com `AskUserQuestion` (Bugfix / Feature). As partes herdam o `tipo` do raiz. Em bugfix, "corrigir no lugar" vale para a árvore inteira: nenhuma parte cria fluxo paralelo.

## Estado e tamanho do raiz
1. `trabalhos/<slug-raiz>.md` tem `veredito`, `tipo`, `papel: raiz`, `geracoes: 2|3`, `filhos: [<slug-parte>, …]` (todas, inclusive de outro repositório), `repositorios: [<caminho>, …]` (os outros repositórios da árvore) e, quando pausado, `pausado: <quem> | <data> | <motivo>`.
2. **O raiz começa por `## Estado atual`**, curto (até ~60 linhas): veredito, onda em curso, tabela `parte | repositório | veredito | sessão`, decisões abertas e próximo passo. Depois vêm as seções do dossiê do `/reuso`, mais **Forma da árvore**, **Partição**, **Contrato entre partes**, **Critérios em outros repositórios**, **Arquivos em outros repositórios**, **Briefs de partida**, **Sessões**, **Aprovação das partes** e **Integração**.
3. **Histórico fora do raiz.** Decisão respondida já aplicada, rodada de integração encerrada e sincronização antiga vão para `trabalhos/historico/<slug-raiz>.md` (só acrescente). O raiz guarda o que vale agora; leia-o por seção (`harness_trabalhos <slug> secao=estado`), nunca inteiro sem motivo.
4. Cada parte é `trabalhos/<slug-raiz>--<parte>.md`, com `papel: parte`, `pai: <slug-raiz>`, `repositorio-pai: <caminho>` (quando o raiz mora em outro repositório), `onda: <n>`, `geracao-do-meio: sim|nao`, `modelo-planejamento` (com geração do meio), `modelo-implementacao` e as seções do dossiê do `/reuso`, com a lista fechada dela em `## Arquivos autorizados`.
5. Raiz: `elaboracao → pendente → particionado → concluido` (`cancelado` é terminal). `particionado` é o aprovado do raiz e não autoriza código.
6. Parte: `elaboracao → pendente → na-fila → aprovado → concluido` (`cancelado` é terminal). `na-fila` espera a onda dela; as partes de uma onda passam juntas a `aprovado`. Rodada de descida devolve parte `concluido` a `na-fila` ou a `elaboracao`.
7. Parte que volta a `elaboracao` por descoberta de escopo (arquivo existente, contrato ou critério fora dela) devolve o raiz a `elaboracao`. Decisão local que cabe nos arquivos da parte não devolve.
8. O raiz não tem `## Arquivos autorizados`: a lista dele é a das partes. `Critérios de aceite` aparece uma vez, como título da própria seção.

## Levantamento do raiz (`<tarefa>` e `--continuar`)
Faça o levantamento completo do `/reuso`: preflight, vocabulário, busca, nós, procedência, receitas, fluxo forward de toda porta, impacto de todo contrato, matriz de testes e reforma medida por `estrutura_codigo.py` (teste fica fora da régua, como no validador). O raiz precisa enxergar o todo para dividir.
Tarefa que atravessa repositórios: `harness_topologia` e `harness_repos`, e o outro repositório pelas mesmas ferramentas com `raiz=`. Repositório sem harness vai para **Não está no mapa**. Abra o raiz no repositório dono do contrato (o back, quando o front consome o back) e liste os outros em `repositorios:`.

## Forma da árvore (com números)
Registre em **Forma da árvore** `N_arquivos`, `N_partes` e, por parte: repositório, onda, arquivos, arquivos que o raiz ainda não abriu, decisões locais abertas, reforma ainda não desenhada, portas e contratos tocados.
1. **Sem árvore** quando `N_arquivos ≤ 8` ou `N_partes = 1`: retire `papel`, `geracoes`, `filhos` e `repositorios`, escreva `## Arquivos autorizados` no próprio trabalho e siga o `/reuso`.
2. **A parte desce direto para a folha** quando o raiz consegue escrevê-la no formato completo do `/reuso`, sem decisão local aberta e sem abrir arquivo além dos que já abriu.
3. **A parte ganha geração do meio** com mais de seis arquivos a abrir, decisão local ou reforma acima da régua não desenhada. Parte em outro repositório também.
4. `geracoes: 2` sem geração do meio; `geracoes: 3` com alguma.
5. **Modelo por papel**, com o motivo: raiz no mais forte (hoje Opus); geração do meio no médio (hoje Sonnet); folha no menor (hoje Haiku) só quando a parte traz, para cada tipo novo, o esqueleto de `harness_receita <papel> nome=<Novo>` **ou, sem receita para o papel, o exemplar do repositório (`arquivo:linha`) ou o `harness_exemplo` com a forma escrita**; para cada arquivo estendido, o exemplar; e para cada critério, o caso de teste. Faltando um deles, a folha roda no médio.
6. **Paralelo é o padrão.** Partes da mesma onda rodam juntas, em qualquer repositório. Divida para paralelizar: o número de partes por onda é o paralelismo que a feature ganha.
7. A forma é decisão humana só na fronteira; fora disso é mecânica: siga e registre.

## Partição (zero arquivo com duas donas)
1. **Cada arquivo autorizado pertence a exatamente uma parte.** Teste vai com o arquivo de produção que testa.
2. **Arquivo de ponto único** (composition root, `DbContext`, migration, catálogo de enum, mapeamento compartilhado, configuração, rotas do front) tem uma dona só; as outras recebem o que ele expõe pelo **Contrato entre partes**. Prefira dá-lo a uma parte pequena da onda 0, ou à última onda.
3. **Agrupe por acoplamento, não por camada.** Pelo `harness_impacto`, arquivos com dependente de primeiro nível em comum e mudança na mesma assinatura ficam na mesma parte.
4. **Ondas.** Parte que precisa de um tipo existente para compilar (interface, DTO, enum, coluna) entra na onda seguinte à da dona, ou a criação do tipo vira parte própria na onda 0. Consumir só contrato escrito (rota, verbo, JSON) não pede onda seguinte.
5. **Critérios.** Ids (`C1`…) únicos no raiz; todo critério pertence a ao menos uma parte, com o mesmo id e texto. Critério que depende dos dois lados vira dois, um por repositório.
6. Arquivo que duas partes precisam editar de verdade junta as duas partes em uma. Não vira exceção.
7. A **Partição** do raiz tem a tabela `| arquivo | parte |` de todo arquivo; `## Arquivos em outros repositórios`, as listas das partes de lá.
8. **Checagens por script**, a cada sincronização: `python .harness/arvore_trabalhos.py checar <slug-raiz>`. O contrato entre partes (todo elemento compartilhado com dona e onda) é conferência sua.

## Contrato entre partes
Uma linha por elemento compartilhado: `elemento | parte dona | partes consumidoras | forma exata (assinatura, campos e tipos, rota+verbo, JSON com casing) | critérios | onda`. Inclui o contrato com o front e o `## Contrato de erro` do raiz. A consumidora implementa contra a forma escrita aqui, mesmo antes de a dona terminar, e não a redesenha; divergência é escopo e volta ao raiz. Elemento público novo é decisão humana.

## Briefs de partida
Para cada sessão, em **Briefs de partida**: slug, sessão (planejamento ou implementação), repositório (pasta), onda, modelo e motivo, o prompt exato (`/reuso-granular --parte <slug-parte>`), de que partes depende e que onda precisa estar integrada, e, para parte de outro repositório, o que a sessão precisa para criar o trabalho (lista, critérios, linhas do contrato, nós e fotografia que o raiz levantou). O raiz pode criar ele mesmo o trabalho da parte no outro repositório.

## Aprovação (`--aprovar`)
1. **Ordem: o raiz pendente vem antes de qualquer parte.** Com raiz e partes pendentes ao mesmo tempo, a pergunta deste turno é o portão do raiz.
2. O raiz fecha como o `/reuso` (zero lacunas, critérios em EARS, cobertura dos critérios, matriz, reforma, contrato de erro, constituição, fotografia, e em bugfix causa raiz com `porta:`) mais `arvore_trabalhos.py checar` limpo, o atestado `python .harness/requisitos_trabalho.py <slug-raiz>` (sem ele o raiz não entra em `pendente` nem `particionado`; as partes herdam a causa do raiz), a **Forma da árvore** com os números e um brief por sessão.
3. **Portão do raiz** (uma pergunta): Aprovar raiz e partição / Solicitar ajustes / Manter pendente / Cancelar. Aprovar o raiz não aprova parte nenhuma. Registrada a resposta: `veredito: particionado`, `aprovação: <quem> | <data> | portão do raiz`; crie as partes (as que descem direto, completas e `pendente`; as de geração do meio, em `elaboracao`), inclusive as de outro repositório.
4. **Portão das partes** (uma pergunta, com parte `pendente` e o raiz já `particionado`): revisão compacta de cada uma (lista, acréscimos da regra 2, critérios, reforma, matriz, modelo) e: Aprovar todas / Aprovar estas e ajustar aquelas / Manter pendentes. Registre em **Aprovação das partes** `slug | resposta literal | quem | data`; nas partes aprovadas, `veredito: na-fila` e a linha `aprovação:`. Parte a ajustar volta a `elaboracao`.

## Abrir as sessões (`--abrir`)
1. `status` primeiro: raiz `particionado`, não pausado, mesma versão do harness nos repositórios da vez.
2. **A vez:** a onda mais baixa ainda não integrada. Partes dela em `na-fila` passam a `aprovado` (registre a troca), e todas abrem juntas. Partes em `elaboracao` abrem para planejamento.
3. Para cada parte da vez sem sessão viva: abra uma sessão na pasta do repositório dela, no modelo do brief, com o prompt `/reuso-granular --parte <slug-parte>`. Registre em **Sessões** `parte | repositório | sessão | modelo | aberta em`. Sessão viva já registrada: retome mandando a mensagem, não abra outra.
4. Acompanhe pela ferramenta de sessões e por `status`. Sessão que parou numa pergunta ao humano: mostre a pergunta ao humano; não responda por ele.

## Sessão da parte (`--parte <slug-parte>`)
1. Leia o raiz por seção (`harness_trabalhos <slug-raiz> secao=...`): estado atual, critérios da parte, **Contrato entre partes**, **Partição**. Raiz fora de `particionado` ou pausado: diga e pare.
2. Parte de outro repositório ainda sem trabalho: crie `trabalhos/<slug-parte>.md` aqui, a partir do brief, em `elaboracao`.
3. Modelo diferente do brief: diga em uma linha e siga.
4. Pelo estado:
   - `elaboracao` (planejamento): siga o texto do `/reuso` instalado como `--continuar <slug-parte>`, com as Regras da parte, até `pendente`, sem o portão de aprovação dele. Encerre indicando `/reuso-granular --aprovar <slug-raiz>` no raiz.
   - `pendente`: se **Aprovação das partes** do raiz já a aprova, escreva `na-fila` e a linha `aprovação:` e siga; senão, indique o portão no raiz e encerre.
   - `na-fila`: a onda dela ainda não abriu. Diga qual onda falta integrar e encerre.
   - `aprovado` (implementação): siga o `/implementar` instalado como `/implementar <slug-parte>`, com as Regras da parte. O validador roda só a estrutura nesta parte; não tente build nem testes aqui.
   - `concluido`: finding de integração ainda não aplicado nesta parte vira a primeira unidade; senão, mostre o bastão.

## Regras da parte
1. A parte não acrescenta arquivo existente à lista. Arquivo existente fora dela, contrato diferente do **Contrato entre partes** ou critério que não cabe nela é escopo: `decisão: aberta` na parte, volte a `elaboracao` e pare.
2. No planejamento, arquivo **novo** (ausente no HEAD) entra na lista dela sem voltar ao raiz se ficar numa pasta onde a parte já tem arquivo, nenhuma outra parte o listar e registrá-lo não exigir editar ponto único de outra parte. O `checar` mostra o acréscimo ao raiz.
3. Decisão que só afeta arquivos da parte é perguntada na sessão dela e fica nela. Decisão que afeta contrato, outra parte ou a partição sobe: `decisão: aberta` na parte, e pare; o raiz a pega no `--sincronizar`.
4. **O arquivo da irmã pode estar pela metade.** Código que usa um elemento do **Contrato entre partes** implementa contra a forma escrita, não contra o que está no disco agora.
5. A folha termina com o `/implementar` no checkout dela: `--fechamento` com saída `0` (estrutura e entrega), `veredito: concluido` e bastão (pronto | falta | assumido). Arquivo da parte alterado depois do fechamento invalida a entrega: rode o `--fechamento` de novo.
6. Fechamento sem pipeline: a parte não roda `extrair.py` nem `arquitetura.py` (as irmãs ainda escrevem); lacuna de fluxo vira nota na parte. O pipeline roda na integração.

## Sincronização (`--sincronizar`)
1. Leia cada parte (`status`; de outro repositório pelos `repositorios:`). Copie para o raiz as decisões que subiram, os estados e os acréscimos da regra 2 na tabela da **Partição**; atualize **Estado atual** e mova o que já foi aplicado para o histórico.
2. Rode `python .harness/arvore_trabalhos.py checar <slug-raiz>`. Problema, ou parte que voltou a `elaboracao` por escopo, devolve o raiz a `elaboracao`.
3. Decisão que subiu é pergunta ao humano no raiz (protocolo 4.2); a resposta volta à parte por `--responder`.

## Responder (`--responder <slug-parte> <decisão>`)
Com a resposta registrada no raiz, escreva na parte, na decisão aberta correspondente: `respondida: <resposta literal> | <quem> | <data> | origem: <slug-raiz> → <título da decisão no raiz>`. A parte confere a origem lendo o raiz. Mande mensagem à sessão da parte, se viva, para retomar.

## Pausar e retomar
- `--pausar <slug-raiz>`: escreva `pausado: <quem> | <data> | <motivo>` no raiz e avise as sessões vivas. O portão para de liberar os arquivos de toda parte da árvore.
- `--retomar <slug-raiz>`: preflight e `status` em todos os repositórios (versão do harness igual, mapa em dia), releia a fotografia técnica do raiz contra o código atual e mostre o que mudou; sem divergência, retire `pausado:`. Divergência que muda contrato, arquivos ou escopo volta o raiz a `elaboracao`.

## Integração (`--integrar <slug-raiz>`, no repositório do raiz)
1. Toda parte da onda `concluido`, em cada repositório (`status`). Faltando alguma, diga qual e encerre.
2. **Repositório do raiz.** Onda intermediária: `python .harness/validar_entrega.py --trabalho <slug-raiz> --unidade onda-<n>-r<k>`; os arquivos das ondas seguintes ainda não existem e saem como nota. Última onda: `--unidade integracao-r<k> --fechamento`, até a saída `0`. `--nova-unidade` só na primeira validação de cada `k`. Verde: pipeline (`extrair.py` → `planejar_mapeamento.py` → `arquitetura.py`).
3. **Outros repositórios.** O raiz roda lá `python <repositório>/.harness/validar_entrega.py --raiz <repositório> --trabalho <uma parte de lá> --integracao` (com `--fechamento` na última onda): integra as partes daquele repositório com a cascata completa.
4. **Contrato entre repositórios.** Com os pipelines em dia, toda linha do contrato que cruza repositórios aparece ligada no mapa (HTTP: rota e verbo nos dois lados; mensageria: `publica-em` + `consome-de`). Sem ligação, leia os dois lados no `arquivo:linha` e registre a prova.
5. Cada erro vai para a parte dona do arquivo. Registre em **Integração** `parte | rodada | saída e trecho | destino` (`na-fila` para correção na lista, `elaboracao` para escopo, e o raiz volta junto) e reabra só as sessões atingidas.
6. No máximo três rodadas de descida por parte; na quarta, replaneje a parte ou a partição e pergunte ao humano.
7. Onda verde: registre `onda <n> integrada | data | comando | saída` e ofereça ao humano o commit dos arquivos da onda (§10); feito o commit, rode o pipeline de novo, porque o HEAD mudou. Abra a onda seguinte com `--abrir`. Última onda verde: `veredito: concluido` no raiz.

## Encerrar
Bastão no raiz: pronto por parte | o que falta | o que foi assumido sem confirmar. Telemetria, uma linha por sessão, com `python .harness/telemetria.py`: as partes usam `task="<slug-parte>" papel=parte sessao=planejamento|implementacao modelo=<m> rodadas_descida=<n>` além dos campos do `/reuso` e do `/implementar`; o raiz, `task="<slug-raiz>" papel=raiz geracoes=<n> partes=<n> ondas=<n> modelos=<lista> perguntas=<total da árvore>`. Esses números calibram as regras de forma.
