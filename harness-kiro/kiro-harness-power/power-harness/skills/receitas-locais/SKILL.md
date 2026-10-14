---
name: receitas-locais
description: "Como se cria um X aqui?" — receitas derivadas do código real (endpoint, handler de comando/query, consumer, job, repositório, cliente HTTP, Angular) com exemplar, esqueleto, registro, idioma e decisão humana. Use ao planejar ou implementar qualquer coisa nova.
---

# Receitas locais (arquitetura.md via @harness)

1. `harness_arquitetura` (seções 0,1,3,4,7) — identidade, idioma dos identificadores (pt/en/misto → a regra de nomes), DI/composition root, patterns com evidência, perguntas já respondidas pelo humano. ~30 linhas; não releia o arquivo.
2. `harness_receita` com o papel (`handler-comando`, `consumer`, `job`, `repositorio`, …) ou a intenção (`criar`, `consultar`, `mensagem`, `background`, `persistir`, `externo`, `tela`). Devolve exemplar real (arquivo:linha), esqueleto de assinaturas, pasta/sufixo/namespace, onde registra, checklist "para criar um novo", variantes por tecnologia e o canônico se o humano fixou.
3. Papel sem receita → "não há exemplar deste papel neste repo": pergunte ao humano ou olhe `harness_topologia`; nunca invente o padrão.
4. Mais de uma tecnologia no papel (ex.: Kafka e MassTransit) e nenhuma preferência respondida → pergunte qual, ou use a resposta gravada. Tecnologia que a task pede e o repo não tem → mostre o exemplar mais próximo, o que muda, e **peça confirmação antes de introduzir**.
5. Siga a receita literalmente: idioma, pasta, sufixo, interface, registro. Desvio = uma linha de justificativa no arquivo de trabalho.
6. Código recém-escrito não vira canônico sozinho — sugira `python .harness/arquitetura.py --canonico <papel> <símbolo>` e espere o sim.
