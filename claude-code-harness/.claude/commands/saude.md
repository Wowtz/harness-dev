---
description: Onde doi, e se a dor e regra ou encanamento
---

# /saude — onde dói, e se a dor é regra ou encanamento

Leitura, sem código. Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`.

## Pré-condição
1. Execute o preflight comum sobre catálogo/plano/deriva e compare o objeto de geração completo `{id, origem, head, dirty, catalogo_hash}`.
2. `saude.json` é a fonte estruturada e `saude.md` é resumo. Só cruze saúde com símbolos, fluxos, topologia ou anotações quando a geração local completa registrada na saúde coincidir com a atual, inclusive HEAD/dirty quando `origem=git`.
3. O relatório deve existir e ter até 14 dias. Ausente, antigo ou de outra geração completa é `sem dados` e não sustenta causa, risco, comparação ou prioridade.
4. Se faltar/estiver antigo ou obsoleto, mostre o comando exato `python .harness/extrair.py --saude --dias 90 [--logs erros.csv]`, pergunte se deve executá-lo agora, trabalhar com dados antigos explicitamente rotulados ou parar; encerre o turno.
5. Se o humano escolher dados antigos, identifique geração, HEAD, dirty, data e limite em toda conclusão; não os misture com o mapa atual.
6. Topologia só participa de cruzamento entre repos como o par indivisível `topologia-repos.json` + `topologia-repos.md`, com JSON `schema_version=2` e gerações completas atuais. Par ausente, parcial ou obsoleto não prova ownership nem direção.

## Via de consulta: MCP primeiro
`harness_saude` devolve o topo já cruzado com o mapa, e `harness_saude <simbolo>` o recorte de um símbolo; `harness_preflight` diz se o relatório é da geração atual; `harness_no`, `harness_fluxo`, `harness_regras` e `harness_transversais` completam o cruzamento das portas sem abrir código nem Markdown inteiro. Alternativa declarada, sem a MCP do harness na sessão: diga isso em uma linha, leia `saude.json` e use `saude.md` como resumo.

## Procedimento
1. Leia a saúde por `harness_saude` (alternativa: `saude.json`, com `saude.md` para apresentação); não abra código.
2. Para as cinco primeiras portas, cruze fluxos e anotações da mesma geração e diga o que cada fluxo faz e onde bugfixes caíram.
3. Seção 2 × 3: classe também na seção 3 aponta incidência em símbolo com regra catalogada; liste as regras. Só na seção 2 aponta encanamento. Não afirme causa.
4. Par sem aresta: formule hipóteses. Abrir os dois arquivos é ampliação de leitura; pergunte uma vez se o humano quer confirmar, manter hipótese ou pular, e pare.
5. Transversal com bugfix: mostre quantos fluxos atravessa.
6. HTTP só recebe direção com chamada+endpoint ligados e rota/verbo comprovados nos dois lados. Mensageria só recebe direção com `publica-em` + `consome-de` para o mesmo canal; literal isolado permanece `direcao=nao-comprovada`, mesmo quando canal e ownership forem conhecidos.

## Loop humano de triagem
Prepare internamente até três perguntas para o time, priorizadas por risco e com símbolo/número de bugfixes. Não mostre três de uma vez.
1. Mostre achado, geração completa e evidência da primeira.
2. Ofereça alternativas de investigação/priorização, mais Outro/Pular.
3. Faça uma pergunta e encerre o turno.
4. Após a resposta, registre-a somente onde o humano autorizar e passe à próxima em outro turno.

Se uma resposta virar proposta de mudança, não implemente nem altere plano: ofereça `/reuso <tarefa>` em pergunta separada. Se houver slug relacionado, ofereça `/reuso --continuar <slug>`.

Proibido afirmar causa sem diff/código, usar saúde de outra geração como atual ou comparar janelas sem os dois relatórios. Telemetria inclui perguntas efetivamente feitas/respondidas.
