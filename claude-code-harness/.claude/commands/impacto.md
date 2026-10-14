---
description: Quem quebra se isto mudar
---

# /impacto — quem quebra se isto mudar

Entradas:
- `/impacto <símbolo ou termo>` — análise independente;
- `/impacto --slug <slug> <símbolo ou termo>` — análise vinculada a um trabalho;
- se nenhum slug vier, procure o símbolo/termo somente entre os trabalhos ativos, por `harness_trabalhos` (alternativa: grep em `trabalhos/*.md`). Associe automaticamente apenas se houver exatamente um candidato inequívoco; com vários, pergunte qual e encerre o turno.

Direção dos dois lados: `harness_impacto` olha para trás (quem depende do símbolo); `harness_fluxo` olha para frente (o que a porta executa). Para mudança numa porta ou num handler, rode os dois: o fluxo diz o que a mudança atravessa, o impacto diz quem sente. Salto 1 do impacto é o contexto de edição; salto 2+ é risco, não leitura. Lacuna `fora do mapa` no caminho é limite declarado do impacto — feche-a com `harness_curar_aresta` quando provar lendo.

Obedeça ao **Protocolo obrigatório de decisão humana** e ao **Preflight comum dos gerados** de `CLAUDE.md`.

## Antes da análise
1. Execute o preflight comum. Se catálogo/plano/deriva estiverem inconsistentes em schema ou no objeto de geração completo `{id, origem, head, dirty, catalogo_hash}`, rode `python .harness/extrair.py` → `python .harness/planejar_mapeamento.py` → `python .harness/arquitetura.py` e repita o preflight antes de analisar.
2. Resolva termo pelo catálogo; nunca invente símbolo.
3. Use a federação somente como o par indivisível `topologia-repos.json` + `topologia-repos.md`, com JSON `schema_version=2` e geração local completa atual. Par ausente, parcial ou obsoleto limita a análise ao grafo local; o Markdown é resumo derivado da mesma publicação.
4. Se houver slug, leia seu estado e decisões relevantes.
5. Se o trabalho estiver em `elaboracao` com decisão aberta da qual o impacto depende, não contorne a entrevista. Pergunte uma opção e pare:
   - continuar somente a análise, sem alterar o trabalho;
   - voltar ao mesmo slug por `/reuso --continuar <slug>`;
   - informar outro slug;
   - pular/parar.
6. Trabalho `concluido` é histórico: não o complemente. Pergunte se a análise é independente ou se deve nascer outro `/reuso`.

## Via de consulta: MCP primeiro
`harness_impacto <simbolo>` devolve os dependentes já recortados, com peso, tipo e `arquivo:linha`; `harness_impacto_federado <chave> <simbolo>` faz o mesmo cruzando o par topológico; `harness_buscar`/`harness_no` resolvem o termo em símbolo sem abrir o catálogo; `harness_simbolo_plano` devolve `estado`, `herdado_de` e procedência, que o passo 7 exige; `harness_trabalhos <slug>` lê o dossiê. Alternativa declarada, quando a MCP do harness não estiver na sessão: diga isso em uma linha e use `extrair.py --impacto` e grep nos Markdown gerados.

## Análise local e federada
1. Rode `harness_impacto <simbolo> profundidade=2`, ou `python .harness/extrair.py --impacto <símbolo> --profundidade 2` sem a MCP. Use profundidade 3 somente se pedido ou autorizado após explicar o aumento de escopo.
2. Interprete pesos: 1.0 = contrato/tipo casado, quebra certa; ~0.8–0.9 = injeção/herança, provável; ≤0.4 = casamento por nome/heurística, possível falso positivo. Confirme ≤0.4 abrindo só o arquivo indicado; se ultrapassar limite de leitura, pergunte e pare.
3. Liste dependentes locais por peso, tipo, origem e arquivo. Não transforme hipótese em certeza.
4. Cruze a saída local com o JSON topológico schema 2 atual usando somente evidência estruturada por símbolo/hash ou integrações comprovadas. Separe no resultado:
   - relações HTTP dirigidas: exigem uma chamada e um endpoint ligados, com rota e verbo comprovados nos dois lados;
   - mensageria dirigida: exige `publica-em` e `consome-de` para o mesmo canal;
   - literal isolado de tópico/fila: identifica participação/candidato, nunca direção, e permanece `direcao=nao-comprovada`;
   - relações federadas sem direção comprovada: registre como `relação federada — direção não comprovada`;
   - ownership: informe separadamente; ownership não prova direção.
5. Não infira direção por ordem de listagem, nome de repo, sequência de board, presença em topologia, adjacência, literal ou peso.
6. `dependentes_primeiro_nivel` da deriva é aviso/raio de impacto. Inclua-o com sua origem sem transformar nó não tocado em fila humana nem em quebra certa.
7. A procedência publicada no plano muda o raio e precisa aparecer no resultado:
   - `estado=herdado` (campo `herdado_de`) significa corpo com hash idêntico ao do exemplar. Se a mudança é de comportamento, todo o grupo é candidato à mesma correção, nos dois sentidos — mexer no exemplar ou em qualquer cópia. Liste como **raio de manutenção**, não como quebra certa: cada cópia é editada por conta própria;
   - `estado=estrutural` afirma apenas forma e contrato. Não esconde comportamento, mas também não foi lido;
   - `estado=pendente` no caminho é lacuna de leitura declarada, nunca ausência de dependente. Diga isso em vez de omitir o nó.

## Disclaimer obrigatório
Feche sempre com:

> Fora do grafo/federação atual: repositórios ausentes ou com topologia obsoleta, reflexão, configuração dinâmica e contratos sem aresta comprovada podem não aparecer. HTTP só é dirigido com chamada+endpoint ligados e rota/verbo comprovados; mensageria só é dirigida com `publica-em` + `consome-de` para o mesmo canal. Literal isolado permanece `direcao=nao-comprovada`. O mapa afirma presença, nunca ausência.

## Devolução ao `/reuso`
Se vinculado a um slug, compare o resultado com `Reusar`, `Estender`, `Criar`, `Fotografia técnica`, `Arquivos autorizados` e `Decisões`.

Se o impacto revelar decisão, dependente, contrato, teste, arquivo ou risco não coberto, **não edite o dossiê silenciosamente**. Mostre a diferença e faça exatamente uma pergunta:
- **A.** Prosseguir somente com a análise de impacto, sem mudar o trabalho.
- **B.** Complementar o slug encontrado.
- **C.** Informar outro slug.
- **D.** Parar.
- **Outro/Pular.** Conforme protocolo comum.

Encerre o turno. Se o humano escolher complementar, forneça e aguarde a invocação explícita:
`/reuso --continuar <slug> "incorporar impacto de <símbolo>: <resumo>"`

O `/impacto` nunca promove veredito, nunca amplia arquivos autorizados e nunca altera plano aprovado. A complementação ocorre somente no novo `/reuso`, que volta a `elaboracao` e exige nova aprovação.
