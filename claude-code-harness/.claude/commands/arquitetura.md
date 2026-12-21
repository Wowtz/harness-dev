---
description: Como se faz aqui, com decisao humana registrada
---

# /arquitetura — "como se faz aqui?" (consulta; escreve só decisões, nunca código)

Fonte: `.harness/arquitetura.md`, GERADO por `python .harness/arquitetura.py` a partir do código real. Antes de usá-lo, execute o preflight comum de `CLAUDE.md`. Se faltar, estiver em outra geração completa ou o catálogo for mais novo, rode o script e repita o preflight.

**Consulte pela MCP primeiro.** `harness_preflight` decide se o gerado vale; `harness_arquitetura` devolve as seções pedidas (`secoes=0,1,3,4,7,8`; a 8 são as regras de arquitetura decididas) e `harness_receita <papel>` devolve a receita com exemplar, esqueleto e checklist, já recortados no servidor. O arquivo tem 486 KB: lê-lo inteiro para responder uma pergunta de 12 linhas é transporte puro. Escrita continua exclusivamente por `arquitetura.py --responder`/`--canonico`/`--regra`, que é onde a decisão humana fica registrada. Alternativa declarada, para sessão sem a MCP do harness: diga isso em uma linha e leia o Markdown gerado.

Topologia e saúde são opcionais. Topologia só vale como o par indivisível `topologia-repos.json` + `topologia-repos.md`, com JSON `schema_version=2` e geração local completa `{id, origem, head, dirty, catalogo_hash}` coincidente com a atual; o Markdown é resumo derivado da mesma publicação. Saúde só vale quando seu JSON traz a geração local completa atual; seu Markdown é resumo. Par topológico ausente/parcial/obsoleto não sustenta identidade multi-repo, ownership ou direção. Saúde ausente/obsoleta é `sem dados` e nunca escolhe pattern, tecnologia ou canônico.

Obedeça integralmente ao **Protocolo obrigatório de decisão humana** de `CLAUDE.md`. Neste comando, perguntar significa sempre: uma pergunta, nada entre ela e a resposta, e só gravar a resposta depois que o humano a der (com `AskUserQuestion` ela volta no mesmo turno).

## Loop de perguntas — coração do comando
Ao ser invocado sem argumento, depois do resumo, vá à seção 7 do arquivo e conduza o loop:
1. Escolha a primeira pergunta ainda aberta — ou a primeira respondida cuja evidência mudou.
2. Mostre a evidência, as opções e o efeito de cada escolha.
3. Faça exatamente uma pergunta (com `AskUserQuestion`, a resposta volta no mesmo turno; sem ela, encerre a resposta). Nada entre a pergunta e a resposta: não rode `--responder` antes dela.
4. Com a resposta em mãos, aceite a resposta explícita, `não sei` ou `pula`. Só então grave uma resposta efetiva com `python .harness/arquitetura.py --responder <chave> "<valor>" --quem <nome>`; `não sei`/`pula` não gravam escolha e mantêm a pergunta aberta.
5. Regenere o relatório, informe em uma linha o que foi registrado e prossiga até a próxima pergunta. Ao emitir a próxima, pare novamente.

Nunca grave sem resposta explícita e nunca responda pelo humano. Resposta gravada não é perguntada de novo em `/reuso` nem em `/explicar`. Ela volta em dois casos: revisão explícita via `/arquitetura` — uma decisão por turno — ou evidência alterada, marcada pelo arquivo.

## Três usos

### 1. Situar-se
`/arquitetura` sem argumento: resuma em até 12 linhas idioma dos identificadores e regra derivada; projetos e relações; DI e varredura; patterns com evidência; papéis com e sem receita. Só escreva direção de dependência quando a aresta estruturada a provar. HTTP dirigido exige uma chamada e um endpoint ligados por evidência estruturada, com rota e verbo comprovados nos dois lados. Mensageria dirigida exige `publica-em` + `consome-de` para o mesmo canal; literal isolado permanece `direcao=nao-comprovada`. Não abra código e não repita o arquivo. Depois, inicie o loop acima. Não agrupe perguntas.

A seção 0 responde "esta aplicação é o quê": linguagens, unidades implantáveis neste repo, portas de entrada e empacotamento. Monolito × microserviço não se decide num repo só: use somente o par topológico schema 2 atual gerado por `extrair.py --federar`. Se essa classificação for necessária e o par estiver ausente, parcial ou obsoleto, pergunte se o humano quer federar, trabalhar somente com a identidade local ou pular; encerre o turno.

### 2. "Como se cria um X aqui?"
Devolva a receita daquele papel: exemplar (arquivo:linha), esqueleto de assinaturas, pasta/sufixo/namespace, registro e checklist. Com o nome do tipo novo, `harness_receita <papel> nome=<Novo>` devolve o esqueleto dele já com arquivo, namespace e o contrato ratificado do papel.
- Se o humano pedir o corpo, abra somente o exemplar.
- Mais de uma tecnologia e nenhuma preferência humana válida: aplique o portão, uma pergunta por turno. Não escolha pela heurística ou pela saúde.
- Tecnologia pedida que o repo não possui: mostre exemplar próximo e diferenças (pacote, composition root, contrato, retry), recomende reuso da tecnologia existente e pergunte se é para introduzir mesmo. Encerre o turno.
- Papel sem receita: diga "não há exemplar deste papel neste repo", mostre a forma de referência (`harness_exemplo <papel>`) como norte, nunca como autorização, e pergunte, com alternativas, se deve federar/procurar em outro repo, consultar o time ou pular. Encerre o turno.
- Pattern com `sinais parciais`, canônico `STALE` ou `REMOVIDO`: nunca avance como se estivesse resolvido; faça a pergunta correspondente e pare.

### 3. Fixar o canônico
Quando o humano disser "usa Foo como exemplar":
1. mostre papel, símbolo, evidência e o que muda;
2. pergunte se confirma e encerre o turno;
3. somente após `sim` explícito rode `python .harness/arquitetura.py --canonico <papel> <símbolo> --quem <nome>` e regenere.

Se o corpo do exemplar mudou (`STALE`), pergunte se reconfirma o mesmo; se foi removido (`REMOVIDO`), pergunte qual ação tomar. Nunca troque sozinho.

O argumento `<símbolo>` deve preferencialmente ser o ID exato assinado. `id_base` ou `nome` são atalhos aceitos somente quando identificam um único membro daquele papel. Se o comando reportar ambiguidade, mostre os IDs exatos candidatos, peça que o humano escolha um deles e encerre o turno; nunca selecione o primeiro.

### 4. Registrar regra de arquitetura do time
Quando o humano decidir uma regra para valer em todo arquivo de produção tocado ("nada de service locator", "hora sempre em UTC"):
1. mapeie para **um** detector do catálogo — `service-locator`, `concreto-instanciado`, `sync-over-async`, `httpclient-direto`, `catch-silencioso`, `fire-and-forget`, `hora-local`, `dynamic`, `region`, `mensageria-tecnologia`, `erro-sem-campo`, `token-de-cancelamento`, `token-descartado`, `escrita-dupla`, `transacao-com-retry`, `sql-concatenado`, `verificar-e-gravar`, `catch-morto-em-agregado`, `chave-unica-sob-filtro`, `filtro-global-sobrescrito`, `estado-em-memoria`, `pipeline-fora-de-ordem`, `limitador-sem-429`, `telemetria-por-instancia`, `mock-agregado-lanca` (este mede arquivo de teste) (`python .harness/arquitetura.py --regras` lista; `contrato-papel` nasce só de `--contrato`). Regra que nenhum detector mede **pode** ser registrada como **cobrada no plano** (`--cobrada-no-plano`, no lugar de `--detector`): existe oficialmente em `decisoes-arquitetura.json`, aparece na seção 8 e o `/reuso` a confere na Checagem da constituição, mas o validador ainda não a mede — diga isso ao humano. Nunca invente detector;
2. mostre id, título, detector, escopo (padrão `**/*.cs`), regime (`reforma`, o padrão: tocado cumpre inteiro; ou `nao-piora`: novo cumpre inteiro e tocado não aumenta as ocorrências — o indicado quando o inventário é grande), o conserto que o agente aplicará e o inventário de quem viola hoje (`harness_regras_arquitetura` com `inventario=true`, ou `python .harness/estrutura_codigo.py --regras --inventario`); pergunte se confirma e encerre o turno;
3. somente após `sim` explícito: `python .harness/arquitetura.py --regra <id> (--detector <d> | --cobrada-no-plano) --titulo "<título>" --conserto "<conserto>" [--escopo "<globs>"] [--nao-piora] --quem <nome>`. Sem `--quem` com o nome da pessoa, o script recusa. Desativar é `--desativar-regra <id> --quem <nome>`, também só com resposta humana.

Regras recomendadas: o instalador com `--quem`/`-Quem` já registra em nome de quem instala as 14 de `regras-recomendadas.json` (`sem-token-descartado`, `sem-sql-concatenado`, `transacao-na-estrategia`, `sem-sync-over-async`, `sem-catch-silencioso`, `sem-fire-and-forget`, `sem-httpclient-direto`, `sem-escrita-dupla`, `sem-estado-em-memoria`, `sem-filtro-global-sobrescrito`, `sem-verificar-e-gravar`, `pipeline-na-ordem`, `limitador-responde-429`, `sem-telemetria-por-instancia`), todas em não piora — confira com `python .harness/arquitetura.py --regras`. Se não estão lá (instalou sem `--quem`, ou só o Kiro), ofereça registrá-las e, com o sim do humano e o nome dele: `python .harness/arquitetura.py --regras-recomendadas --quem <nome>` (idempotente: nunca sobrescreve regra registrada, ativa ou desativada). `token-de-cancelamento` (o estrito: todo método assíncrono com I/O recebe o token) fica para o time decidir à parte. Complemento que é do time, no `.editorconfig`: `dotnet_diagnostic.CA2016.severity = warning` (e CA1068, CA1849, CA2100, CA2254; xUnit1051 nos testes) — a etapa de estilo passa a cobrar; mudar o `.editorconfig` também é decisão humana.

A regra aparece na seção 8 do `arquitetura.md`, em `harness_arquitetura` e na seção Reforma do `/reuso`, e o `validar_entrega.py` a mede (saída `6`) em todo arquivo novo ou tocado. Exceção por arquivo é `regra-adiada:<id>` em `Exceções estruturais`, com decisão humana. Listas dos detectores (`concreto_sufixos`, `mensageria_sdks`, `mensageria_pacote`, e do `erro-sem-campo`: `erro_envelope`, `erro_metodos_resposta`, `erro_metodos_sem_campo`, `erro_metodos_validacao`) ficam em `validacao.json` → `"regras"`; mudar é decisão humana. O `erro-sem-campo` só vale com o envelope de erro do projeto configurado (`erro_envelope`): pergunte qual é antes de registrar.

### 5. Ratificar contrato por papel
A seção 9 do `arquitetura.md` propõe, pela convenção dominante do próprio repositório, o contrato de cada papel (`*Handler`, `*Command`, `*Consumer`, `*Worker`, `*Producer`, `*Job`, `*Repository`…): as bases que os membros implementam, `sealed` e `record` quando a maioria já é, a cobertura e quem está fora hoje. Para cada proposta, uma por turno:
1. mostre sufixo, quantos membros, o que o contrato exige (`harness_arquitetura` seção 9) e quem está fora hoje — o que vira reforma quando for tocado;
2. pergunte se ratifica como está, ajusta (bases, `sealed`, `record`) ou pula, e encerre o turno;
3. só após resposta explícita: `python .harness/arquitetura.py --contrato <Sufixo> [--bases "IRequestHandler<,>|I{Nome}"] [--sealed sim|nao] [--record sim|nao] --quem <nome>` — sem as opções, vale a proposta. `I{Nome}` é a interface com o nome do próprio tipo.

O contrato vira a regra `contrato-<sufixo>` na seção 8: o `validar_entrega.py` mede todo tipo do papel em arquivo novo ou tocado (saída `6`), o esqueleto de `harness_receita … nome=` já sai conforme, e a exceção por arquivo é `regra-adiada:contrato-<sufixo>` com decisão humana. Não ratifique interface onde ela é cerimônia: entidade, objeto de valor, DTO, command, query e options são dados, sem interface; controller também não; serviço interno com uma implementação só, que não cruza camada nem precisa de dublê em teste, também não — interface espelho da classe é o oposto do ISP.

## Regras
- Idioma `pt`: tudo novo em português; `misto`: siga a pasta/namespace de destino. Nunca renomeie existente.
- Pattern parcial ou não encontrado não autoriza introdução; é decisão humana quando a tarefa depender dele.
- Ownership, nome de repo, ordem de listagem ou adjacência não provam direção.
- Este comando não toca código e só grava decisões explícitas em `decisoes-arquitetura.json`.
- Telemetria: `data | arquitetura: <pergunta> | arquivos abertos: N | perguntas a pessoas: N`.
