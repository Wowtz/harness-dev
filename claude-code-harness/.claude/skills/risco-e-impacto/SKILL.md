---
name: risco-e-impacto
description: Antes de mudar assinatura, rota, tópico, transversal ou símbolo com histórico de bug — quem depende (impacto) e onde dói (saúde por bugfix, hosts externos que falham). Use ao planejar mudança, revisar código ou avaliar o que quebra num repositório com .harness/.
---

# Risco e impacto

Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`. Sem `.harness/` na raiz, esta skill não se aplica.

1. `harness_saude` sem argumento — top portas por risco e hosts externos que mais falham. Confira a janela e a data no cabeçalho; se ausente, peça `python .harness/extrair.py --saude --dias 90`, que só usa o git.
2. `harness_saude` com o símbolo da tarefa. Saúde **alta** obriga duas coisas: um teste que reproduza o comportamento atual **antes** da primeira fatia, e `harness_impacto` obrigatório. Host externo alto obriga timeout, retry e fallback explícitos no plano.
3. `harness_impacto` com o símbolo — dependentes por peso: `1.0` contrato casado, `0.9` injeção ou herança, `0.4` nome de método (confira), `0.3` HTTP não casado.
4. **Transversal** (`harness_no` diz `TRANSVERSAL`) é o caso invertido: rode `harness_impacto` **antes** de qualquer coisa, porque quem atravessa é todo mundo. A anotação do transversal é a resposta; não abra o arquivo a menos que a tarefa seja alterar o próprio transversal.
5. Se a mudança tocar contrato, rota ou tópico/fila, rode `harness_impacto_federado` com a chave. Ownership federado só se sustenta no par topológico atual — `topologia-repos.json` **e** `.md`, ambos schema 2 e da geração corrente.

## Como ler o resultado

O impacto é **o que eu sei que quebra**, não tudo o que quebra. O grafo não enxerga outro repositório sem topologia, reflexão, configuração, string montada em runtime nem mensageria sem os dois lados comprovados. Diga isso na resposta em vez de deixar o silêncio parecer garantia.

**Contagem não é causa.** Saúde alta diz onde houve bugfix, não por quê. Para a causa, a evidência é o diff do branch citado; não afirme causa sem lê-lo.

Qualquer alteração de contrato, rota ou tópico exige impacto executado — mesmo quando a mudança parece aditiva, e mesmo quando o símbolo está classificado como reuso.
