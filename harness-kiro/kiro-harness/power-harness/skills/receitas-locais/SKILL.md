---
name: receitas-locais
description: '"Como se cria um X aqui?" — receitas derivadas do código real (endpoint, handler de comando/query, consumer, job, repositório, cliente HTTP, Angular) com exemplar, esqueleto, registro, idioma e decisão humana. Use ao planejar ou implementar qualquer coisa nova.'
---

# Receitas locais (arquitetura.md via @harness)

1. `harness_arquitetura` (seções 0,1,3,4,7) — identidade, idioma dos identificadores (pt/en/misto → a regra de nomes), DI/composition root, patterns com evidência, perguntas já respondidas pelo humano. ~30 linhas; não releia o arquivo.
2. `harness_receita` com o papel (`handler-comando`, `consumer`, `job`, `repositorio`, …) ou a intenção (`criar`, `consultar`, `mensagem`, `background`, `persistir`, `externo`, `tela`). Devolve exemplar real (arquivo:linha), esqueleto de assinaturas, pasta/sufixo/namespace, onde registra, checklist "para criar um novo", variantes por tecnologia e o canônico se o humano fixou. Com `nome=<Novo>`, acrescenta o esqueleto do tipo novo: arquivo e namespace com o radical trocado, assinaturas, o contrato ratificado do papel e aviso se o tipo já existe. A forma de referência do papel (few-shot com "Não faça") vem de `harness_exemplo <papel>`.
3. Papel sem receita → "não há exemplar deste papel neste repo": pergunte ao humano ou olhe `harness_topologia`; nunca invente o padrão.
4. Mais de uma tecnologia no papel (ex.: Kafka e MassTransit) e nenhuma preferência respondida → pergunte qual, ou use a resposta gravada. Tecnologia que a task pede e o repo não tem → mostre o exemplar mais próximo, o que muda, e **peça confirmação antes de introduzir**.
5. Siga a receita literalmente: idioma, pasta, sufixo, interface, registro. Desvio = uma linha de justificativa no arquivo de trabalho.
5.1. **A receita diz onde e como nomear; a forma vem da Microsoft, de SOLID, Clean Code, YAGNI e DRY** (`harness.md` §12). Clean Architecture e CQRS como no eShopOnWeb/eShopOnContainers e no template ardalis/CleanArchitecture: command/query/DTO imutável e sem método, handler com um ponto de entrada, validator no pipeline, dependências para dentro, construtor recebendo interface (registro no composition root), interface pequena, nada "para o futuro", nada repetido — antes de escrever, `harness_buscar` pelo comportamento e os gêmeos de `harness_no`. Exemplar do repo que viola isso ensina a pasta e o registro, nunca o formato. Uma responsabilidade por tipo, um tipo por arquivo. O `validar_entrega.py` mede (saída `6`; tabela em `.harness/referencia-harness.md` §12).
5.2. **Tocou, reformou.** Arquivo existente que o plano altera sai no padrão inteiro, inclusive o exemplar se ele for tocado. `python .harness/estrutura_codigo.py <arquivos>` mostra o que cada um precisa; isso vira a seção **Reforma** do `/reuso`. Adiar a reforma é decisão humana, nunca sua.
6. Código recém-escrito não vira canônico sozinho — sugira `python .harness/arquitetura.py --canonico <papel> <símbolo>` e espere o sim.
