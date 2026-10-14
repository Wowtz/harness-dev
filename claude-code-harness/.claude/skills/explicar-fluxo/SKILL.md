---
name: explicar-fluxo
description: Responder "como funciona X?" com evidência — porta de entrada, roteiro de leitura por arquivo:linha, regras no caminho, saída, fronteira entre repositórios e o que está fora do mapa. Use para dúvida de fluxo, endpoint, consumer, job ou regra de negócio num repositório com .harness/.
---

# Explicar um fluxo (só leitura)

Não altera nada. Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`. Sem `.harness/` na raiz, esta skill não se aplica.

1. `harness_preflight` primeiro. Gerado obsoleto não sustenta explicação.
2. `harness_arquitetura` seções `0,1,4` — saiba o que a aplicação é antes de explicar um pedaço dela.
3. `harness_buscar` com os termos da pergunta, expandidos por `harness_vocabulario`, para achar a **porta**: endpoint HTTP, consumer de tópico/fila, ou job.
4. `harness_fluxo` com a porta — devolve o roteiro com `arquivo:linha` por passo e o bloco curado com confiança, hipóteses e fora-do-mapa.
5. Abra os arquivos **na ordem do roteiro e só nas linhas indicadas**, no máximo 8. Passo marcado `(otimista)` é casamento por nome: confirme lendo antes de afirmar. `(base-generica)`, `(padrao)` e `(curada)` dizem de onde veio a ligação; `(curada)` foi provada por alguém com `arquivo:linha`.
5.1. Passo `fora do mapa` ou `handler fora do mapa` que você resolveu lendo, com prova `arquivo:linha`: grave com `harness_curar_aresta` (`autor=agente:explicar`) antes de responder — a próxima pergunta sobre este fluxo já sai inteira. Se precisou perguntar ao humano, a resposta dele vira a curadoria (`autor=humano:<nome>`).
6. `harness_regras` com os termos — regras já mapeadas no caminho. `[inferido]` é hipótese, não regra vigente.
7. Se o fluxo cruzar repositório, `harness_topologia` e `harness_impacto_federado`. Par topológico ausente ou obsoleto significa fronteira não avaliada, não fronteira inexistente.

## Formato da resposta

Responda nesta ordem, e não pule a última linha:

**Entrada** · **Sequência** (arquivo:linha por passo) · **Regras no caminho** · **Saída ou efeito** · **Fora do mapa** · **Confiança**

## Prova de direção

Direção não se infere de nome, adjacência, ordem de listagem nem literal solto.

- HTTP só é dirigido com chamada e endpoint ligados por evidência estruturada, rota e verbo comprovados dos dois lados.
- Mensageria só é dirigida com `publica-em` e `consome-de` para o mesmo canal.
- Literal isolado comprova participação ou candidato, e permanece `direcao=nao-comprovada`.

## Ponto incerto

Se a explicação depender de uma hipótese irredutível, apresente 2–3 hipóteses com evidência (`arquivo:linha`, tipo, literal) e o que derrubaria cada uma. Faça exatamente uma pergunta e encerre o turno.
