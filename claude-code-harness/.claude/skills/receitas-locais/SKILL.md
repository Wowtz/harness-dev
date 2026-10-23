---
name: receitas-locais
description: "Como se cria um X aqui?" — receita derivada do código real (endpoint, handler de comando ou query, consumer, job, repositório, cliente HTTP, serviço Angular) com exemplar canônico, esqueleto, onde registrar e qual idioma usar. Use ao planejar ou implementar qualquer coisa nova num repositório com .harness/.
---

# Receitas locais

Reuso antes de criação: o padrão deste repositório está no código dele, não no seu repertório. Obedeça ao **Protocolo obrigatório de decisão humana** de `CLAUDE.md`. Sem `.harness/` na raiz, esta skill não se aplica.

1. `harness_arquitetura` seções `0,1,3,4,7` — identidade, **idioma dos identificadores**, composition root, patterns com evidência e as perguntas que o humano já respondeu. São ~30 linhas; não releia o arquivo inteiro.
2. `harness_receita` com o papel (`handler-comando`, `consumer`, `job`, `repositorio`, …) ou a intenção (`criar`, `consultar`, `mensagem`, `background`, `persistir`, `externo`, `tela`). Devolve exemplar real com `arquivo:linha`, esqueleto de assinaturas, pasta, sufixo, namespace, onde se registra e o checklist para criar um novo. Com `nome=<Novo>`, acrescenta o esqueleto do tipo novo: arquivo e namespace com o radical trocado, assinaturas, o contrato ratificado do papel e aviso se o tipo já existe. A forma de referência do papel (few-shot com "Não faça") vem de `harness_exemplo <papel>`.
3. Siga a receita literalmente: idioma, pasta, sufixo, interface, registro. Desvio mecânico inevitável recebe uma linha de justificativa; desvio de comportamento ou escopo é decisão humana.
4. **A receita diz onde e como nomear; a forma vem da Microsoft, de SOLID, Clean Code, YAGNI e DRY** (`CLAUDE.md` §12). Clean Architecture e CQRS como no eShopOnWeb/eShopOnContainers e no template ardalis/CleanArchitecture: command/query/DTO imutável e sem método, handler com um ponto de entrada, validator no pipeline, dependências para dentro, construtor recebendo interface (registro no composition root), interface pequena, nada "para o futuro", nada repetido — antes de escrever, `harness_buscar` pelo comportamento e os gêmeos de `harness_no`. Exemplar do repo que viola isso ensina a pasta e o registro, nunca o formato. Uma responsabilidade por tipo, um tipo por arquivo. O `validar_entrega.py` mede (saída `6`; tabela em `.harness/referencia-harness.md` §12).
5. **Tocou, reformou.** Arquivo existente que o plano altera sai no padrão inteiro, inclusive o exemplar se ele for tocado. `python .harness/estrutura_codigo.py <arquivos>` mostra o que cada um precisa; isso vira a seção **Reforma** do `/reuso`. Adiar a reforma é decisão humana, nunca sua.

## Quando parar e perguntar

- **Papel sem receita**: "não há exemplar deste papel neste repo". Não invente o padrão — pergunte, ou veja se outro repositório o tem por `harness_topologia`.
- **Mais de uma tecnologia no papel** e nenhuma preferência registrada: pergunte qual, ou use a resposta já gravada em `harness_arquitetura` seção 7.
- **Tecnologia que a tarefa pede e o repo não tem**: mostre o exemplar mais próximo, o que muda, e peça confirmação **antes** de introduzir.
- **Canônico `STALE` ou `REMOVIDO`**: abra decisão e encaminhe `/arquitetura`. Nunca faça fallback silencioso para a heurística.

Precedência: canônico fixado pelo humano → receita derivada → heurística, e a heurística só quando não houver decisão anterior.

## Idioma não é escolha sua

É fato do repositório, publicado em `harness_arquitetura` seção 1. `pt` nomeia em português, `en` em inglês, `misto` segue a pasta e o namespace de destino — não a média do repositório. Espanhol é erro sempre. Na dúvida, espelhe um símbolo vizinho do mesmo papel na mesma pasta.

**Nunca renomeie identificador existente** para corrigir idioma: símbolo publicado quebra quem chama, então é mudança de contrato e exige decisão humana.
