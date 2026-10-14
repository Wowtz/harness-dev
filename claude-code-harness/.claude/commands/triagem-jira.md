---
description: Qual ticket vale pegar agora
---

# /triagem-jira — qual ticket vale pegar agora

Triagem Jira estritamente somente leitura, cruzada com o mapa local. Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`, mas não crie trabalho nem faça pergunta obrigatória: entregue o relatório e o comando de handoff para o humano decidir se quer invocá-lo.

## Entradas
- `/triagem-jira` — usa os boards configurados, na ordem principal → secundário;
- `/triagem-jira --board <id>` — restringe a um board configurado;
- `/triagem-jira --projeto <key>` — usa explicitamente o fallback por projeto, sem atribuir itens a boards;
- `/triagem-jira --max <N>` — mostra no máximo `N` itens, padrão `10`, intervalo `1..50`.

As três flags são combináveis. `--board` deve ser numérico e existir em `jira.md`; `--projeto` deve ser uma chave simples (`A-Z`, `0-9`, `_`) e coincidir com o projeto do board quando ambos forem usados. Argumento inválido mostra o uso e encerra sem consulta.

## Invariantes de segurança
1. Use somente ferramentas Jira de leitura: busca JQL, leitura de issue/projeto e busca de conteúdo quando necessária.
2. É proibido criar ou editar issue, comentário, worklog ou link; atribuir responsável; alterar campo; ou executar transição. Nunca peça aprovação para fazê-lo dentro deste comando.
3. Não altere código, configuração, mapa, `jira.md`, topologia ou `trabalhos/*.md`.
4. Não exponha credencial, token ou configuração OAuth. `jira.md` não contém segredos.

## Configuração, geração e escopo
1. Leia `.harness/jira.md`. Se faltar ou contiver `PREENCHER`, diga o campo pendente e encerre. A configuração tem dono humano.
2. Execute o preflight comum antes de usar o mapa, comparando schema e o objeto de geração completo `{id, origem, head, dirty, catalogo_hash}`. Como o comando é read-only, não regenere silenciosamente: geração local inconsistente limita o cruzamento e deve ser declarada.
3. Consulte o mapa pela MCP do harness antes de explorar qualquer arquivo do repositório: `harness_preflight` para o passo 2, `harness_vocabulario` e `harness_buscar` para casar termo com nó, `harness_no` e `harness_simbolo_plano` para o que se sabe de cada nó, `harness_saude` e `harness_impacto` para risco e raio. A triagem lê dezenas de candidatos: grepar `catalogo.md` (3,0 MB) por candidato é exatamente o gasto que a MCP evita. Alternativa declarada, sem a MCP do harness na sessão: diga isso em uma linha e leia `.harness/catalogo.md` e `.harness/vocabulario.md` de forma dirigida. A triagem não autoriza varredura de código em nenhum dos dois caminhos.
4. `principal` e `secundario` em `jira.md` definem somente a ordem operacional. Não significam upstream/downstream.
5. Upstream é, em geral, descoberta/refino antes do compromisso de entrega; downstream é execução/entrega depois do compromisso. Só classifique um board assim quando nome, filtro ou decisão humana registrada o disser. Nunca infira pelo ID, pela ordem ou por colunas isoladas.
6. Escopo exato de board exige JQL registrado ou ferramenta Jira que devolva explicitamente o filtro/JQL. URL, ID e busca textual não provam pertencimento.
7. Sem JQL/metadado de nenhum board, a invocação sem flags pode usar fallback por projeto somente se habilitado. Marque `projeto (fallback; não equivale aos boards)` e nunca atribua item a um board.
8. `--board` é estrito: se o filtro do ID não estiver acessível, informe a limitação e encerre sem fallback silencioso. `--projeto` solicita o fallback explicitamente.

## Consulta Jira
1. Para cada board elegível, execute seu JQL sem alterar a semântica. Na ausência de escopo de board e com fallback autorizado, use `project = "<KEY>" AND statusCategory != Done ORDER BY priority DESC, created ASC`.
2. Busque no máximo 50 candidatos por consulta, deduplique pela chave e preserve todas as origens comprovadas. Em duplicidade, o board principal vence apenas no desempate de apresentação.
3. Obtenha primeiro chave, resumo, descrição, tipo, status, prioridade, responsável, criação/atualização, labels e componentes. Leia comentários e detalhes adicionais somente dos candidatos que sobreviverem ao corte preliminar.
4. Item concluído/cancelado é inelegível. Item atribuído ou em desenvolvimento/teste pode aparecer como contexto, mas não deve ser recomendado para `pegar` sem evidência explícita de abandono ou pedido do humano.

## Cruzamento com o repositório
Para cada candidato preliminar:
1. Extraia termos verificáveis: símbolo, rota, verbo, tipo, domínio, tópico/fila e repo citado.
2. Expanda somente por `harness_vocabulario` e procure com `harness_buscar` (alternativa: `vocabulario.md` e grep em `catalogo.md`). Abra apenas arquivos dos nós casados se confirmação técnica for indispensável e dentro do limite normal.
3. Sem casamento, escreva **não está no mapa** e indique onde investigar; nunca conclua que a funcionalidade não existe.
4. Só use `saude.json` quando ele corresponder à geração local completa atual e estiver dentro da janela temporal; `saude.md` é resumo. Saúde ausente/obsoleta = `sem dados`, nunca risco zero. Deriva, fluxos e anotações também devem corresponder à geração local aplicável.
5. Não afirme causa de bug sem diff/código. Casamento do mapa indica área provável, não autoria nem causa.

## Ownership federado
1. Consulte topologia somente como o par indivisível `topologia-repos.json` + `topologia-repos.md`; o JSON deve ter `schema_version=2`, gerações completas atuais e é a fonte estruturada. O Markdown é resumo derivado da mesma publicação.
2. Par ausente, parcial ou obsoleto resulta em `repositório sugerido: não avaliado`; não sustenta `pegar` por ownership nem `encaminhar`.
3. Recomende repo por HTTP somente quando uma chamada e um endpoint estiverem ligados por evidência estruturada, com rota e verbo comprovados nos dois lados; símbolo assinado único também pode comprovar ownership, não direção.
4. Em mensageria, literal de tópico/fila identifica somente participação/candidato. `encaminhar` por direção exige `publica-em` + `consome-de` para o mesmo canal; sem o par de arestas use `direcao=nao-comprovada`.
5. Nome de repo citado no Jira sem casamento federado é `citado, não validado`; não vira recomendação.
6. Múltiplos donos, chamada sem endpoint casado, mensageria sem direção provada ou casamento geral resultam em `ownership não confirmado`.
7. Ownership não prova direção; ordem, nome, adjacência e literal também não.

## Ranking e veredito
Ordene lexicograficamente, sem inventar pontuação:
1. elegibilidade de status e responsável;
2. prioridade Jira e, no empate, maior idade;
3. evidência atual de ownership local ou federado;
4. casamento catálogo/vocabulário;
5. saúde atual, deriva e impacto observáveis;
6. prontidão: critério reproduzível, dependências e lacunas.

Atribua exatamente um veredito:
- **pegar** — aberto, disponível, ownership sustentado por evidência atual e informação suficiente para iniciar o dossiê;
- **aguardar** — atribuído/em execução, bloqueado, escopo de board não comprovado, gerado necessário obsoleto ou evidência insuficiente;
- **encaminhar** — ownership de outro repo sustentado pelo par topológico schema 2 atual e, quando depender de direção, pelas provas explícitas correspondentes.

## Saída obrigatória
1. **Escopo e limitações** — site, projeto, boards comprovados ou fallback, data, geração completa local e estados da topologia/saúde.
2. **Shortlist** — chave, resumo, origem, status, prioridade, responsável, idade, evidência no mapa, saúde, repo e veredito; limite `--max`.
3. **Recomendação** — no máximo um item `pegar`, com razões e lacunas. Se nenhum for seguro, diga isso.
4. **Exclusões relevantes** — itens altos descartados e motivo.
5. **Handoff** — somente com item `pegar`, mostre sem executar: `/reuso <KEY> <resumo em linguagem de negócio>`.
6. **Garantia read-only** — declare que nenhuma mutação Jira nem escrita local foi realizada.

Nunca invoque `/reuso` automaticamente, nunca crie slug e nunca transforme triagem em aprovação de implementação.
