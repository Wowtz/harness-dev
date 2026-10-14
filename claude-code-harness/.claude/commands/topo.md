---
description: Sincronizacao incremental orientada pela deriva
---

# /topo — sincronização incremental orientada pela deriva

`extrair.py` ainda pode reparsear o repositório inteiro por correção; `deriva.json` decide o que mudou e o que merece atenção. Obedeça ao protocolo de decisão humana e ao preflight comum de `CLAUDE.md`. Depois de emitir uma pergunta, não execute ferramenta nem continue até a resposta.

## Via de consulta: MCP primeiro
`harness_preflight` resolve o passo 1 inteiro em uma chamada — geração, HEAD, dirty, marcador de falha e envelope pendente — sem abrir JSON de dezenas de megabytes. Para a fila tocada, `harness_no` e `harness_simbolo_plano` dão anotação, procedência e hash atual de cada símbolo; `harness_pendentes`, `harness_regras`, `harness_receita` e `harness_impacto` dão o resto. `deriva.json` continua sendo a fonte do que mudou. Alternativa declarada, sem a MCP do harness na sessão: diga isso em uma linha e leia os gerados.

## Verificar a geração

1. Execute o preflight comum (por `harness_preflight`, ou lendo os gerados) sobre `catalogo.json`, `deriva.json` e `plano-mapeamento.json`: sem marcador de falha e com igualdade do objeto de geração completo `{id, origem, head, dirty, catalogo_hash}`. Quando `origem=git`, HEAD e dirty observados devem coincidir; quando `origem=catalogo`, `head` e `dirty` são `null`.
2. Se estiver atual, apenas leia os gerados; não rode pipeline por rotina.
3. Se houver falha, geração ausente, obsoleta ou inconsistente, execute em sequência `python .harness/extrair.py`, `python .harness/planejar_mapeamento.py` e `python .harness/arquitetura.py`. Só prossiga após sucesso completo, remoção do marcador e novo preflight.
4. Leia `deriva.json` como fonte estruturada e `deriva.md` como resumo. Reporte geração anterior/atual, origem Git ou catálogo, HEAD/dirty, arquivos tocados, deltas de símbolos e `dependentes_primeiro_nivel` separadamente.
5. Se usar topologia federada para ownership ou raio entre repositórios, exija o par indivisível `topologia-repos.json` + `topologia-repos.md`, valide `schema_version=2` no JSON e sua geração local completa contra a atual. Par ausente, parcial ou obsoleto limita a análise ao local; o Markdown é apenas resumo derivado da mesma publicação.

## Escopo incremental

A fila humana considera somente itens **tocados** publicados em `deriva.json`. Não semeie backlog geral, não abra fila geral de anotações e não proponha vocabulário fora dos nós tocados nesta geração.

`dependentes_primeiro_nivel` é aviso e raio de impacto dos itens tocados:
- reporte origem, relação, peso, tipo e direção somente quando comprovada;
- use-o para apontar validações, contratos ou fluxos potencialmente afetados;
- não marque o dependente como tocado, não retire sua revisão, não o releia automaticamente e não transforme backlog não tocado em fila humana;
- ownership ou adjacência não provam direção; HTTP exige chamada+endpoint ligados, com rota e verbo comprovados; mensageria dirigida exige `publica-em` + `consome-de` para o mesmo canal; literal isolado permanece `direcao=nao-comprovada`;
- para aprofundar um dependente, encaminhe `/impacto` ou um comando explícito.

Monte a fila humana dos **tocados** nesta prioridade:

1. exemplar canônico `REMOVIDO` tocado;
2. exemplar canônico `STALE` tocado;
3. regra ou anotação suspeita cujo símbolo/arquivo foi tocado;
4. rename provável de arquivo ou símbolo tocado;
5. erro de extração relevante em arquivo tocado;
6. inferência necessária para nó tocado ainda sem descrição confirmada.

Ausência de item nessa fila encerra `/topo`; dependentes N1 continuam no relatório como aviso, e backlog sem relação com a deriva permanece para `/mapear` ou comando explícito.

## Uma decisão por turno

Pegue somente o primeiro item tocado. Mostre geração, arquivo/símbolo, hash anterior/atual quando houver, evidência, impacto e 2–4 alternativas, além de Outro e Pular. Faça exatamente uma pergunta e encerre imediatamente. Na resposta seguinte, aplique somente a decisão respondida, registre-a no artefato humano apropriado e recalcule a fila tocada.

- `STALE`: reconfirmar o exemplar, revisar via `/arquitetura` ou manter aberto.
- `REMOVIDO`: escolher novo exemplar via `/arquitetura`, bloquear o papel ou manter aberto; nunca faça fallback.
- Rename provável: mover referência somente após confirmação humana quando afetar identidade curada.
- Suspeita tocada: mostrar texto e delta; reconfirmar, revisar ou manter aberta.
- Erro de extração: registrar evidência em `erros-extrator.md`; não inferir o conteúdo perdido.
- Nó tocado sem descrição: proponha linha exata marcada `[inferido]`; grave sem a marca somente após confirmação.

## Anotação já escrita, código mudou

Texto humano continua válido até alguém reler contra o corpo atual. Quando a deriva tocar um símbolo cuja anotação você conferiu e ainda descreve o código:

```text
python .harness/extrair.py --confirmar <simbolo>
```

`--confirmar todos` vale para a fila inteira, e só use depois de ter lido cada uma — a marca afirma releitura, não intenção de reler.

Para inspecionar o que mudou sem republicar o catálogo, existe `python .harness/extrair.py --so-deriva`. Ele deixa o catálogo na geração anterior enquanto a deriva avança, e o preflight exige as duas iguais: serve para olhar, nunca como preparação para `/mapear` ou `/reuso`.

`Pular` mantém o item aberto. Não edite gerado: `catalogo.*`, `deriva.*`, `pendentes.*`, `plano-mapeamento.*`, `campanha-atual.jsonl`, `reclassificacoes.md`, `transversais.md`, `estado-docs.json`, `arquitetura.md`, `eventos-*.jsonl` e `eventos-orfaos.md`. `mapa-semantico.jsonl` é append-only e só o planner escreve nele. `transcricoes/*.md` é fonte humana: não reescreva, não resuma e não reordene, porque as citações âncora já gravadas apontam para blocos daquele arquivo. Ao esvaziar a fila tocada, informe confirmados, pulados, abertos, avisos N1 e frescura/limites da topologia; não acrescente semeadura ou vocabulário geral.
