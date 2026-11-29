---
description: Executar um plano aprovado
---

# /implementar — executar um plano aprovado

Pré-condição: existe exatamente um `trabalhos/<slug>.md` aplicável com `veredito: aprovado`. Se houver mais de um candidato, pergunte qual e encerre. Estados `elaboracao`, `pendente`, `cancelado` e `concluido` não autorizam escrita.

Se o trabalho estiver `pendente`, não mande o humano editar Markdown: indique `/reuso --continuar <slug>` para abrir a revisão e aprovação guiada. Sem aprovado, pare.

Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`.

## Via de consulta: MCP primeiro
Antes de abrir código, o que você precisa saber vem das ferramentas MCP do harness: `harness_trabalhos <slug>` (o dossiê e o bastão), `harness_preflight` (geração, HEAD, dirty, envelope pendente), `harness_no` e `harness_simbolo_plano` (anotação, mapeamento, `estado` e hash atual — é assim que se revalida `símbolo@hash` da fotografia sem abrir arquivo), `harness_receita` (o exemplar canônico a reproduzir; `nome=<Novo>` devolve o esqueleto do tipo novo), `harness_exemplo` (forma de referência do papel), `harness_impacto`, `harness_regras`, `harness_transversais` e `harness_saude`. Só depois se abre arquivo autorizado — e abrir arquivo aqui é para **escrever**, não para entender o entorno.

Alternativa declarada: sem a MCP do harness na sessão, diga isso em uma linha e revalide pelos gerados e pelos scripts. A exigência de revalidar todos os `símbolo@hash` não muda.

## Revalidação anterior ao código
1. Leia o trabalho e sua seção **Fotografia técnica** antes de abrir qualquer código. Trabalho aprovado sem fotografia completa volta a `elaboracao` e deve passar por `/reuso --continuar <slug>`.
2. Execute o preflight comum. Compare o objeto de geração completo atual `{id, origem, head, dirty, catalogo_hash}` com a fotografia; igualdade apenas de `geração.id` ou HEAD não basta.
3. Se a geração completa for igual, valide ainda os estados de exemplar, contrato, impacto e saúde usados. Se a fotografia usou topologia, exija juntos `topologia-repos.json` + `topologia-repos.md`, JSON `schema_version=2` e gerações completas atuais; par parcial invalida a fotografia.
4. Se qualquer campo da geração mudou, revalide deterministicamente **todos** os `símbolo@hash` da tabela — nós, exemplares, contratos e impactos —, todas as provas topológicas usadas e a lista completa de arquivos autorizados. Não use amostragem, nome simples ou equivalência presumida.
5. Registre o resultado da comparação no trabalho. Mudança sem efeito no comportamento, contrato, rota/tópico, risco, validação, ownership ou arquivos pode prosseguir com evidência determinística.
6. Qualquer divergência relevante de hash, símbolo, arquivo autorizado, exemplar, fluxo, contrato, impacto, topologia, saúde ou ownership invalida a aprovação: preserve-a no histórico, altere para `veredito: elaboracao`, registre evidência/ponto de retomada e encaminhe `/reuso --continuar <slug>`. Não abra código nem implemente antes da nova aprovação.

## Procedimento
1. Confirme que não há `decisão: aberta`, "confirmar depois", alternativa sem resposta, critério obrigatório tratado como opcional, critério sem validação ou arquivo não fechado. Inconsistência em aprovado invalida a aprovação conforme a revalidação acima. O plano é a lista fechada de arquivos autorizados. Trabalho sem `tipo` ou sem **Matriz de testes** também volta a `elaboracao` via `/reuso --continuar <slug>`.
2. Não abra arquivo para entender o entorno: use dossiê/anotações e, quando a unidade estiver numa porta, o roteiro de `harness_fluxo` — leia só as linhas dele que caem nos arquivos autorizados. Abra somente arquivos autorizados e exemplar validados pela fotografia. Transversal apenas quando alvo explícito.
3. Saúde alta só vale se o relatório atual coincidir com a geração completa da fotografia; faça caracterização antes da primeira fatia e após cada uma. Host externo: cliente canônico com timeout/retry/log.
4. Se houver receita, consulte-a por `harness_receita` (alternativa: rode `arquitetura.py`). `STALE`/`REMOVIDO`/preferência necessária invalida aprovação e retorna a `/reuso --continuar <slug>`.
4.1. **Tipo novo nasce do esqueleto.** Para cada arquivo criado, `harness_receita <papel> nome=<Novo>` devolve arquivo, namespace e assinaturas pela forma do canônico, já com o contrato ratificado do papel (`sealed`, `record`, base); escreva a partir dele, e aviso `já existe` é reuso, não criação (descoberta: `aprovado → elaboracao`). Papel sem receita que o dossiê autorizou introduzir segue `harness_exemplo <papel>`, inclusive o "Não faça".
5. Ao estender, reproduza canônico. Divergência de comportamento/escopo é decisão humana; divergência mecânica inevitável recebe justificativa.
5.1. **Tocou, reformou** (CLAUDE.md §12). Em arquivo existente, nesta ordem: (a) o teste de caracterização da seção **Reforma**, verde contra o código atual; (b) a reforma desenhada no dossiê — colaboradores extraídos, interfaces no Domain/Application com registro no composition root, privado morto removido, duplicação unificada —, sem mudar comportamento nem contrato público, com a caracterização ainda verde; (c) só então a mudança pedida, já no código reformado. Primeiro deixe a mudança fácil, depois faça a mudança fácil. Reforma que não está no dossiê, ou que pede arquivo fora da lista, é descoberta: `aprovado → elaboracao`.
6. **Cascata, não fatias.** Escreva a unidade inteira — produção, os testes da **Matriz de testes** (todos os tipos listados para cada arquivo, não só unitário) e DI/rota — e só então valide **uma vez**:
   `python .harness/validar_entrega.py --trabalho <slug> --unidade <unidade>` (na primeira validação da unidade, acrescente `--nova-unidade`).
   O script roda build → estrutura → estilo (o formatador e o lint do próprio repositório — `dotnet format`, eslint, prettier — só nos arquivos tocados, com a configuração do time) → os testes dos arquivos de teste da lista (segundos) → a bateria completa → cobertura dos arquivos autorizados, para no primeiro estágio que falhar e imprime só os erros, cada um com `arquivo:linha` e o trecho de código em volta. **Não** rode `dotnet build`, `dotnet test`, `ng`, `jest` ou `tsc` soltos, nem leia o console bruto: compilar a cada trecho e ler a saída inteira é o laço que queima token. Saída: `0` verde · `1` build · `2` teste · `3` cobertura · `4` teto de rodadas · `5` ambiente (inclui `TEMPO ESGOTADO`: a rodada não conta no teto — suba `timeout_segundos` em `validacao.json` ou use `--timeout <s>` e repita sem `--nova-unidade`) · `6` estrutura ou estilo · `7` escopo (arquivo alterado fora da lista de todo trabalho aprovado: pare e faça uma pergunta — escrita sua é descoberta de escopo, `aprovado → elaboracao`; mudança anterior do humano ele declara em `Alterações alheias`; nunca reverta por conta própria) · `8` rastreio (só no `--fechamento`: critério de aceite sem teste autorizado que cite o id, ou plano de porta HTTP/validação de entrada sem `## Contrato de erro` completo).
6.0. **Rodada de correção: só os errados.** Corrija **todos** os itens do relatório numa passada só e valide de novo. Leia apenas o trecho que o relatório já mostra; se faltar contexto, abra só aquele método (leitura com início e limite de linhas), nunca o arquivo inteiro nem teste que passou. Não mude assinatura, contrato nem o método raiz para o erro sumir: isso é mudança de escopo e volta a `elaboracao`. Saída `6` (estrutura) se corrige reformando conforme a receita e o dossiê — nunca afrouxando limite, nunca escrevendo exceção em `Exceções estruturais` por conta própria: exceção é resposta humana ao portão 4.2. Estilo (saída `6`, bloco `estilo fora da configuração do time`) se corrige com o formatador do repositório no próprio arquivo (`dotnet format --include <arquivo>`, `npx eslint --fix <arquivo>`, `npx prettier --write <arquivo>`), nunca mudando `.editorconfig` ou a configuração do lint.
6.0.1. **Arquivo criado por engano na unidade** (novo, nunca commitado, listado no trabalho): `python .harness/remover_criado.py <arquivo> [--trabalho <slug>]` — o `rm` é negado e o Write não apaga. Recusa arquivo rastreado pelo git, `[confirmar]` e o que nenhum trabalho lista: aí é pergunta ao humano.
6.1. **Bugfix:** escreva primeiro o teste de regressão e valide com `python .harness/validar_entrega.py --trabalho <slug> --unidade <unidade> --nova-unidade --sem-cobertura`: a saída 2 com esse teste reprovado pelo motivo do defeito, já na etapa dos testes da lista, é a prova, registrada no trabalho, e conta como rodada 1 (o arquivo de produção ainda intocado não é medido). Só então corrija, no próprio fluxo; com o teste verde, faça a reforma do arquivo tocado prevista no dossiê e valide de novo, uma vez. Não crie caminho paralelo — colaborador extraído pela reforma e previsto no dossiê não é caminho paralelo. Se a correção no lugar se mostrar inviável, isso é descoberta: `aprovado → elaboracao`.
7. **Teto de rodadas.** O script conta as validações da unidade e recusa a 4ª (saída `4`; o teto é `teto_rodadas` em `.harness/validacao.json`, padrão 3). Bateu no teto, ou o mesmo erro voltou em duas rodadas seguidas: pare, mostre os erros da última rodada, o que tentou, a hipótese e as alternativas; faça uma pergunta e encerre. `--nova-unidade` só no início de uma unidade nova, nunca para fugir do teto. Ampliação de escopo retorna a `elaboracao`.
8. Ponto local relevante incerto: resolva tecnicamente ou registre decisão e pare; nunca implemente por cima de hipótese.

## Descoberta durante implementação
- Dentro do aprovado e coerente com a fotografia: valide e continue.
- Nova regra, contrato, tecnologia, risco, arquivo ou divergência de fotografia: `aprovado → elaboracao`, preserve o histórico, registre evidência e encaminhe `/reuso --continuar <slug>` para nova cobertura e aprovação guiada.

## Fechamento
- atualize anotações, regras e fluxos dos símbolos tocados;
- execute o pipeline completo, nesta ordem: `python .harness/extrair.py` → `python .harness/planejar_mapeamento.py` → `python .harness/arquitetura.py`;
- repita o preflight comum e só prossiga após sucesso completo, remoção de `falha-pipeline.md` e confirmação da geração completa/pares atuais;
- confira pendências e `dependentes_primeiro_nivel` relevantes sem transformar backlog não tocado em fila humana;
- tecnologia nova/preferência/canônico: conduza uma pergunta por turno; nunca fixe sozinho;
- execute cada validação ligada aos critérios do dossiê;
- valide com `validar_entrega.py --trabalho <slug> --unidade fechamento --fechamento` até a saída `0` — `--nova-unidade` só na primeira rodada do fechamento, nunca nas seguintes (o teto do passo 7 vale aqui); o `--fechamento` exige que todo arquivo da lista exista ou tenha sido removido e copie para o trabalho a tabela de cobertura que ele imprime (`arquivo | linhas % | ramos % | status`). Ele cobre build e todos os testes da solução ou do projeto, inclusive integração; tipo da Matriz que ele não executa (e2e, por exemplo) roda à parte, uma vez, no fechamento. Arquivo alterado ou criado abaixo de 90% de linhas: escreva os testes que faltam para as linhas que o relatório lista, todos numa rodada, dentro dos arquivos de teste autorizados; se precisar de arquivo de teste fora da lista, volte a `elaboracao`. Não conclua abaixo da meta sem decisão humana respondida. Saída `8` (rastreio): escreva o teste que falta para cada critério listado, citando o id, dentro dos testes autorizados; critério que não se deixa testar é descoberta e volta a `elaboracao`;
- **resíduo:** confira que nada substituído ficou órfão — método, classe, rota, handler, arquivo ou teste antigo sem chamador (`harness_impacto` no símbolo antigo). Em bugfix, resíduo encontrado é defeito da entrega: remova dentro do autorizado ou volte a `elaboracao`.
- **reforma:** todo arquivo de produção existente tocado saiu no padrão (o `validar_entrega.py` o lista em `reforma:`), ou consta em `Exceções estruturais` com decisão humana; nenhuma exceção sem resposta registrada.

Quando tudo estiver completo, altere para `veredito: concluido` e registre:
`bastão: o que ficou pronto | o que falta | o que foi explicitamente pulado`.

Depois rode `/topo` e registre a telemetria com `python .harness/telemetria.py` (campos em `.harness/telemetria.md`; falha de telemetria nunca para o trabalho). Nunca conclua enquanto critério aprovado estiver sem comprovação.

## Quando parar — e só então

O plano aprovado é a autorização: o portão libera sem perguntar cada arquivo da lista, e você segue unidade após unidade. Pare e coloque o humano no fluxo (§4, uma pergunta) **somente** em:
- decisão de arquitetura, ou qualquer decisão humana do §4.1 (regra, contrato, tecnologia, risco, escopo);
- arquivo marcado `[confirmar]` na lista — o portão pergunta antes de escrevê-lo; mostre o que vai mudar nele;
- descoberta de escopo (arquivo, regra ou contrato fora do plano) e saída `7` do validador;
- teto de rodadas (passo 7).

Fora disso não peça licença nem confirmação: a defesa contra a deriva é mecânica — uma unidade por vez, `validar_entrega.py` ao fechar cada uma e o resultado registrado no trabalho. Compactação no meio do caminho não perde o fio: o hook de início reinjeta geração, HEAD, dirty, pendências e o trabalho aprovado.
