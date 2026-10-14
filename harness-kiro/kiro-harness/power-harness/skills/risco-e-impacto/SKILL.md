---
name: risco-e-impacto
description: Antes de mudar assinatura, rota, tópico, transversal ou qualquer símbolo com histórico de bug — quem depende (impacto) e onde dói (saúde por bugfix, hosts externos que falham). Use em /reuso, /implementar e code review.
---

# Risco e impacto

1. `harness_saude` sem argumento — top portas por risco e hosts externos que mais falham (janela e data no cabeçalho; se ausente, peça `python .harness/extrair.py --saude --dias 90`, que só usa git).
2. `harness_saude` com o símbolo/porta da tarefa — `alto` obriga: teste que reproduz o comportamento atual ANTES da primeira fatia, e `harness_impacto` obrigatório. Host externo `alto` obriga timeout/retry/fallback explícitos no plano.
3. `harness_impacto` com o símbolo — dependentes por peso (1.0 contrato casado · 0.9 injeção/herança · 0.4 nome de método, confira · 0.3 http não casado). Leia como "o que EU SEI que quebra"; o texto final lista o que o grafo não vê (outros repos, reflexão, configuração, mensageria).
4. Transversal (`harness_no` diz `TRANSVERSAL`): alterar é o caso inverso do normal — `harness_impacto` primeiro, porque quem atravessa é todo mundo.
5. Contagem não é causa. Para "por quê", o diff do branch `bugfix/...` citado na saúde é a evidência; não afirme causa sem lê-lo.
