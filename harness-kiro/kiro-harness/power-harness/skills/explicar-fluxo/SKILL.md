---
name: explicar-fluxo
description: Responder "como funciona X?" com evidência — porta de entrada, roteiro de leitura por arquivo:linha, regras no caminho, saída, fronteira entre repositórios e o que está fora do mapa. Use para dúvidas de fluxo, endpoint, consumer ou regra de negócio.
---

# Explicar um fluxo (só leitura)

1. `harness_arquitetura` (0,1,4) — saiba o que a aplicação é antes de explicar um pedaço.
2. `harness_buscar` com os termos da pergunta → ache a porta (endpoint ou consumer). Portas: endpoint HTTP, consumer de tópico/fila, job.
3. `harness_fluxo` com a porta — devolve o roteiro (arquivo:linha por passo) e o bloco curado com `confianca: gerado|lido|humano`, `hipoteses:` e `fora-do-mapa:`.
4. Abra os arquivos **na ordem do roteiro, só nas linhas indicadas**, máximo 8. `(otimista)` = casamento por nome, confirme lendo. `(base-generica)`, `(padrao)` e `(curada)` dizem de onde veio a ligação.
4.1. Passo `fora do mapa` que você resolveu lendo, com prova `arquivo:linha`: `harness_curar_aresta` (`autor=agente:explicar`) antes de responder — a próxima pergunta já sai inteira.
5. `harness_regras` com os termos — regras já mapeadas no caminho; `[inferido]` é hipótese.
6. Fluxo chega em tópico publicado ou chamada HTTP para fora → `harness_topologia` com o literal/rota: diz em qual repo e símbolo continua, ou "só um repo cita" (pergunta para o time).
7. Responda: Entrada · Sequência · Regras no caminho · Saída/efeito · Fora do mapa (uma pergunta por item) · Confiança.
8. Ponto que não fecha lendo (PTAX, config, reflexão, tópico sem consumidor): 2–3 hipóteses com evidência e o que as derrubaria, e pare para o humano. A resposta dele vira ligação curada (`harness_curar_aresta`, `autor=humano:<nome>`), para o fluxo sair inteiro da próxima vez. Nunca escolha sozinho.
