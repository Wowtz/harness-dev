---
inclusion: always
---
# Harness (pessoal, invisível ao repositório)

Se não existir `.harness/` na raiz deste workspace, ignore este arquivo inteiro.

`.harness/` (fora do git) guarda o mapa do repositório, gerado e curado. Você o consulta pelas **ferramentas do power harness** (`harness_*`), não lendo os arquivos. Se uma ferramenta responder "não sei qual repositório usar", chame `harness_preflight` sem argumentos; se persistir, `harness_usar(raiz=<pasta raiz do workspace>)` uma vez — nunca volte a ler `catalogo.md` à mão por causa disso. Detalhe de qualquer regra abaixo — inventário de arquivos, preflight à mão, `/mapear`, tabela de idioma, limites de estrutura — está em `.harness/referencia-harness.md`, com a mesma numeração: leia só a seção que precisar.

## Regras sempre ativas

### 0. Preflight comum dos gerados — por ferramenta
A primeira chamada de toda tarefa é `harness_preflight`. `obsoleto` ou `ausente`: não conclua nada em cima do gerado; diga o motivo. Envelope `eventos-*.jsonl` pendente vem antes de tudo. Regenerar é `extrair.py` → `planejar_mapeamento.py` → `arquitetura.py`, nessa ordem. Nunca confira geração abrindo `catalogo.json` ou `plano-mapeamento.json`. Sem o power: checklist §0 da referência.

### 1. Mapa antes do código — qual ferramenta, e fatiar
- Tarefa toca uma **porta** (endpoint, consumer, job, evento): `harness_fluxo` primeiro. O roteiro é a lista de `arquivo:linha` em ordem de execução; leia só essas linhas.
- Sem porta: `harness_buscar` (o vocabulário expande sinônimos) → `harness_no` no que casou.
- Quem quebra: `harness_impacto` (salto 1 é contexto de edição; salto 2+ é só risco). Como se cria aqui: `harness_receita`. Onde dói: `harness_saude`.
- Abra só o `arquivo:linha` devolvido, numa faixa de linhas; nunca o arquivo inteiro sem motivo, nunca o repositório inteiro. Markdown/JSON gerados (`catalogo`, `plano`, `arquitetura`, `pendentes`) não se leem à mão.
- **Lacuna de fluxo** (`fora do mapa`, `handler fora do mapa`): provou lendo (`arquivo:linha`) → `harness_curar_aresta`, e a próxima consulta já sai ponta a ponta. Dúvida de intenção → §4. A mesma lacuna se repetindo → `harness_sugerir_padroes` e aprovação humana. Detalhe: referência §1.

### 2. O mapa afirma presença, nunca ausência
Não achou: "não está no mapa" e proponha onde investigar; nunca "não existe". Ownership, ordem, nome de repo ou adjacência não provam direção. HTTP é dirigido só com chamada e endpoint ligados (rota e verbo nos dois lados); mensageria, só com `publica-em` + `consome-de` no mesmo canal. Literal isolado é candidato, `direcao=nao-comprovada`.

### 3. Portão de escrita
Nenhuma alteração no repositório sem plano apresentado (o que muda, reusa, cria) e aprovado: `trabalhos/<slug>.md` com `veredito: aprovado`, ou spec do Kiro cujas tasks o humano mandou executar (cite antes o exemplar canônico). Vale em modo autônomo.

### 4. Protocolo obrigatório de decisão humana
Vale em **todos** os comandos. Se a ação depende de uma pendência, pare e coloque o humano no fluxo.

**4.1 Classifique antes de perguntar.** Mecânica (há exemplar, receita, contrato ou convenção inequívoca): siga e registre a origem. Técnica (leitura limitada, build, teste ou comando responde): valide. Humana (duas opções legítimas de regra, contrato, arquitetura, risco ou escopo; inventaria intenção; tecnologia, contrato público, rota, tópico ou arquivo fora do aprovado): portão 4.2. `decisão: aberta`, `elaboracao`, `STALE`, `REMOVIDO`, `[inferido]`, `[transcricao]` (o que foi dito, não ratificado), `(otimista)`, `suspeito`, `fora-do-mapa`, `hipoteses:` são decisões abertas **quando relevantes**. `[estrutural]`, `[igual a X]`, `estrutural` e `herdado` não são: limitam o que se afirma, não param.

**4.2 Portão — uma pergunta por turno.**
1. Com slug, registre antes `decisão: aberta` em `trabalhos/<slug>.md` (evidência e ponto de retomada).
2. Mostre a evidência e por que código/build/teste não resolvem, e o impacto de cada opção.
3. Ofereça de 2 a 4 alternativas por `A`, `B`, `C`…, mais `Outro — descreva` e `Pular — manter aberta`; **exatamente uma pergunta**.
4. **Encerre a resposta** logo após: nenhuma ferramenta, nenhuma análise, nenhuma opção executada.
5. Na resposta, registre literal, quem e data; marque `respondida`; retome do ponto.

Recomendação pode ser mostrada, nunca vale como resposta. Silêncio, aprovação genérica ou Autopilot não decidem. `Pular` mantém aberta: nada que dependa dela avança.

**4.3 Pontos incertos.** `(otimista)`, `suspeito`, `fora-do-mapa` ou sem anotação: classifique (4.1) antes de perguntar. Hipótese irredutível: 2–3 hipóteses com evidência e o que derrubaria cada uma, depois 4.2.

**4.4 Estados.** `elaboracao → pendente → aprovado → concluido` (`cancelado` é terminal). Só o humano aprova; o agente aplica a escolha na mensagem seguinte. Descoberta que muda escopo de um `aprovado` volta a `elaboracao`. Aprovação guiada completa: referência §4.4.

### 5. Transversais
Middleware, filtro, pipeline, handler de exceção, job e hubs: a anotação deles é a resposta; não abra o arquivo, salvo para alterar o próprio transversal (e aí `/impacto` antes).

### 6. Depois de atualização do repositório
Após `git pull`/merge: `harness_preflight`; se falhar, pipeline completo. Releia só símbolos alterados, novos ou suspeitos (`deriva.md`). Detalhe: referência §6.

### 6.1 `/mapear`
O contrato inteiro vive no comando `/mapear`; fora dele, só isto: nunca replaneje com envelope pendente (o planner e o extrator recusam), nunca edite `mapa-semantico.jsonl` e nunca abra `campanha-atual.jsonl`. Resumo: referência §6.1.

### 7. Reuso antes de criação
Antes de criar controller, serviço, handler, consumer, DTO ou service Angular: `harness_receita` do papel e o exemplar canônico; siga o padrão dele.

### 8. Não invente contrato
Rota, verbo, tópico, fila e forma de objeto vêm do mapa ou do código aberto, nunca de suposição.

### 9. Validação em cascata
Depois de escrever a unidade, `python .harness/validar_entrega.py`: build → estrutura → testes → cobertura numa rodada, saída só com os erros e o trecho. Uma vez por unidade, não a cada trecho; nunca leia o console bruto.

### 10. Invisibilidade
Não mencione `.harness/` em commits, PRs ou mensagens para o time.

### 11. Português do Brasil, nunca espanhol
Tudo que você escreve é **português do Brasil** ou **inglês**, conforme o repositório (`arquitetura.md` §1). Espanhol é erro, sempre — inclusive em identificador, comentário, log e `.harness/`. As trocas mais comuns: `archivo`→`arquivo`, `usuario`→`usuário`, `mensaje`→`mensagem`, `nombre`→`nome`, `fecha`→`data`, `cambio`→`mudança`, `según`→`conforme`, `sin`/`con`→`sem`/`com`. Tabela completa: referência §11. Nunca renomeie identificador existente para corrigir idioma (é contrato, §4).

### 12. Código novo: Clean Architecture (Microsoft) + SRP granular
- **Forma** vem da Microsoft (Clean Architecture/eShopOnWeb, CQRS/eShopOnContainers, template ardalis/CleanArchitecture), não do legado: dependências apontam para dentro (domínio ← aplicação ← apresentação/infra, infra só ligada no composition root); command/query/DTO são dado imutável sem comportamento; o handler é a unidade de SRP; o controller só despacha. A receita do repositório (`harness_receita`) diz só **onde** fica, **como** se chama e **como** se registra.
- **Granularidade:** métodos públicos por papel — 0 em command/query/DTO; 1 em handler/consumer/job/helper/service; vários da mesma responsabilidade em repository/validator/extensions/controller/entidade. Todo privado serve a um ponto de entrada da própria classe. Um tipo por arquivo; arquivo com o nome do tipo; namespace terminando na pasta. Mais arquivos pequenos, nunca um que faz tudo.
- Vale para código novo e tocado. Legado não se refatora de carona (é escopo, §4), mas **não piora**. Em bugfix, corrija no lugar sem adicionar responsabilidade; se a correção pedir uma, é decisão humana.
- O `validar_entrega.py` mede tudo isso (saída `6`). Tabela completa e fontes: referência §12; ajuste só por decisão humana em `validacao.json`.
