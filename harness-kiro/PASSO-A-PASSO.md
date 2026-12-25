# Passo a passo literal — do zero até o dia a dia

Regra deste arquivo: cada passo diz **onde você digita** (PowerShell ou chat do Kiro), **o que digita**, **o que precisa existir antes**, e **o que você deve ver depois**. Se o que você vê é diferente, pare e me mande o print.

Convenção: `PS>` = janela do PowerShell normal (NÃO como administrador). `Kiro>` = caixa de chat do Kiro IDE com o repo aberto.

---

## PARTE 0 — Uma vez só na vida: preparar a máquina

**0.1 Python instalado?**
`PS> python --version`
Deve mostrar `Python 3.10` ou maior. Se der "não reconhecido": instale de python.org marcando "Add python to PATH", feche e abra o PowerShell de novo.

**0.2 Git instalado?**
`PS> git --version`
Deve mostrar uma versão. Se não, instale o Git for Windows.

**0.3 Descompactar a ferramenta fora dos repos.**
Crie `C:\Ferramentas\` e descompacte `kiro-harness.zip` lá. Resultado esperado: `C:\Ferramentas\kiro-harness\instalar.ps1` existe.
Não coloque dentro de nenhum repositório.

**0.4 Desbloquear o script (só porque veio de download).**
`PS> Unblock-File C:\Ferramentas\kiro-harness\instalar.ps1`
Não mostra nada. Isso é normal.

---

## PARTE 1 — Uma vez por repositório: instalar

Precisa antes: o repositório clonado no disco (tem uma pasta `.git` dentro).

**1.1 Rodar o instalador.**
```
PS> cd C:\Ferramentas\kiro-harness
PS> .\instalar.ps1 -Repo C:\Repos\NOME-DO-REPO
```
O que ele faz sozinho: cria `C:\Users\SEU-USUARIO\.kiro\steering\` com os comandos; cria `C:\Repos\NOME-DO-REPO\.harness\`; instala os parsers Python; roda a primeira extração; imprime o `git status`.

**1.2 O que você deve ver no final:** uma linha parecida com
`N arquivos · N nós · N arestas · N casadas · deriva: ...` e depois `ok. git status deve estar limpo:` sem nada listado embaixo.

**1.3 Conferir (três comandos, os três devem dar certo):**
```
PS> dir $HOME\.kiro\steering
```
Deve listar: `angular.md arquitetura.md dotnet.md explicar.md harness.md impacto.md implementar.md mapear.md reuso.md saude.md topo.md`.
```
PS> dir C:\Repos\NOME-DO-REPO\.harness
```
Deve listar: `catalogo.md catalogo.json deriva.md anotacoes.md regras.md fluxos-e2e.md panorama.md vocabulario.md telemetria.md extrair.py trabalhos\`.
```
PS> cd C:\Repos\NOME-DO-REPO
PS> git status --short
```
Não pode aparecer `.harness`. Se aparecer, rode: `Add-Content .git\info\exclude ".harness/"` e confira de novo.

**1.4 Repita 1.1 a 1.3 para cada repositório.** Se for um monorepo (um `.git` só com várias aplicações dentro), é uma instalação só, na raiz.

**1.5 Abra o `catalogo.md` do repo no Bloco de Notas** e olhe. Você já vê, sem ter gasto um token de modelo: os controllers, cada endpoint com verbo e rota completa, os consumers com os tópicos, os serviços, e a seção "Angular → .NET" com as chamadas casadas. Isso é o parser, não o agente.

---

## PARTE 2 — Uma vez, depois de instalar em todos: juntar os repos

Precisa antes: Parte 1 feita em todos os repos. **Pule esta parte se for monorepo.**

**2.1 Rodar a federação** (pode ser de dentro de qualquer repo instalado):
```
PS> python C:\Repos\repo-a\.harness\extrair.py --federar C:\Repos\repo-a C:\Repos\repo-b C:\Repos\repo-c C:\Repos\repo-d
```
**2.2 O que você deve ver:** `4 repos · N arestas http entre repos · N literais · N chamadas sem dono` e um caminho terminando em `federado\topologia-repos.md`.

**2.3 Abra esse arquivo.** Tem quatro seções: resumo repo→repo (quantas chamadas), HTTP entre repos (qual método Angular bate em qual controller de qual repo), mensageria (tópico que aparece em mais de um repo, ou "só um lado cita"), e chamadas sem dono. **As duas últimas são a lista das perguntas que só uma pessoa responde.** Guarde.

---

## PARTE 3 — Uma vez por repo: mapear tudo (gasta token, é o mandato)

Precisa antes: Parte 1 no repo. Kiro IDE instalado. Modelo Sonnet selecionado.

**3.1 Abrir o repo no Kiro.** File → Open Folder → `C:\Repos\NOME-DO-REPO`. **Um repo por janela.** Não abra os quatro juntos.

**3.2 Conferir que os comandos existem.** No chat, digite só `/`. Deve aparecer uma lista com `mapear`, `reuso`, `implementar`, `topo`, `impacto`. Se não aparecer nada disso: o instalador rodou como administrador (a pasta foi para o usuário errado) — rode de novo em PowerShell normal — ou você está na CLI e não no IDE.

**3.3 Escolher o modelo.** No seletor de modelo do chat, Sonnet.

**3.4 Digitar:**
`Kiro> /mapear`
Só isso. Enter.

**3.5 O que acontece:** ele roda o extrator, abre `.harness\pendentes.md` (a lista exata do que falta, gerada pelo parser), pega os **20 primeiros**, lê, escreve, e termina com "lote concluído · cobertura X% · faltam N · envie `/mapear` para o próximo lote".
**Uma invocação = um lote.** Um turno do Kiro não aguenta 40 lotes de uma vez; por isso é você que manda `/mapear` de novo até a cobertura chegar a 100%. Não tem risco de repetir nem de pular: o `pendentes.md` é recalculado pelo parser a cada rodada, então o que já foi anotado some da lista sozinho. Quando a lista zerar, ele escreve o `panorama.md`.
**Fluxos:** o parser semeia em `fluxos-e2e.md` um bloco por endpoint e consumer com `confianca: gerado` (rota → controller → o que chama → tópico, com arquivo:linha). O `/mapear` edita o bloco no lugar depois de ler e troca para `confianca: lido`. Você pode editar qualquer bloco à mão e pôr `confianca: humano` — é o nível máximo e só você põe. Cobertura de fluxo está no `pendentes.md`; `gerado` não conta.
**Um nó é lido uma vez.** Se A chama B e B já está anotado, o `/mapear` não abre B — usa a linha de `anotacoes.md`. Vale para qualquer chamador. **Transversais** têm arquivo próprio e permanente, `transversais.md` — não é fila, é arquitetura. O parser detecta por **tipo** (middleware, filtro de ação, behavior de pipeline, handler de exceção, `BackgroundService`, validador, conversor, profile de mapeamento — coisas que o framework invoca e ninguém chama, por isso grau 0 não as pegaria) e por **grau** (helper ou base class que muitos chamam). Para cada um ele mostra **onde está registrado** (`Program.cs:7 · app.UseMiddleware<X>()`), o **escopo** (global, um controller, um endpoint, ou "assembly por varredura" — o `AddMediatR`/`AddValidatorsFromAssembly` ativa tudo do tipo mesmo com nome esquisito) e a **ordem** de execução na pipeline. Middleware por convenção — classe sem interface, só com `InvokeAsync(HttpContext…)` — é detectado pela forma, e `app.Use(async (ctx, next) => …)` inline vira um nó com o próprio trecho. O que implementa interface de transversal mas **não aparece registrado em lugar nenhum** sai marcado `NÃO REGISTRADO`: código morto ou registro que o extrator não conhece — os dois valem uma pergunta. No `pendentes.md` só aparecem os que ainda não têm anotação, e entram primeiro na fila. O `/mapear` anota **uma vez só** com a tag `[transversal]`; nenhum comando abre esses arquivos ao trabalhar em quem os atravessa. Alterar um transversal é o caso inverso: `/impacto` antes, porque quem atravessa é todo mundo. Fluxos citam em `atravessa:`; ninguém descreve o log de novo em 300 handlers.
**MediatR / bus:** o parser resolve `_mediator.Send(new X(...))` e `Send(cmd)` (parâmetro tipado) para o handler que implementa `IRequestHandler<X,...>` — aresta `trata-casada`, peso 1.0, entra no fluxo como passo confirmado. Vale para `INotificationHandler<X>` e `IConsumer<X>` (MassTransit). Send de tipo que nenhum handler trata aparece como "handler fora do mapa".
**Métodos iguais:** o parser agrupa métodos que têm o mesmo esqueleto mesmo com nomes e textos diferentes (25 controllers com o mesmo `Obter`, por exemplo) e escolhe um exemplar. No `pendentes.md` eles aparecem como `≈ exemplar`. O `/mapear` lê só o exemplar e herda a anotação para os outros com `[igual a X]` e `[gemeos: N]` — um grupo de 12 custa uma leitura. Gêmeos na mesma camada e domínio (dois serviços com a mesma regra) ganham `[rever]`: candidato a extrair; você decide. Os grupos também vão para o `panorama.md` como dívida técnica: N cópias = N lugares para corrigir o mesmo bug.
**Sim: rode `/mapear` até a cobertura chegar a 100% nas duas linhas.** Depois disso, só o que mudar volta para a lista.

**3.6 Quando terminar, ele escreve o `panorama.md`.** Abra:
`C:\Repos\NOME-DO-REPO\.harness\panorama.md`
Leia nesta ordem: (1) o que a aplicação faz, (2) fluxos principais, (3) regras por domínio, (4) **Lacunas** — essa é a lista de perguntas para o time, já escritas.

**3.7 Depois abra `regras.md`** no mesmo lugar. Cada regra tem o símbolo dono, a condição copiada do código em crase, e a explicação. O que estiver marcado `[inferido]` o agente deduziu de nome de variável — trate como hipótese até alguém confirmar.

**3.8 Corrigir o vocabulário — obrigatório, 20 minutos.** Abra `.harness\vocabulario.md`. Ele veio com termos genéricos de custódia que EU chutei. Troque pelos termos que apareceram de verdade no `panorama.md` e no `regras.md`. Regra: cada termo tem um nome canônico e a lista de sinônimos que o código usa (`ordem — order, pedido, boleta`). Salve.

**3.9 Copiar o vocabulário corrigido para os outros repos:**
`PS> copy C:\Repos\repo-a\.harness\vocabulario.md C:\Repos\repo-b\.harness\vocabulario.md` (e c, d).

**3.10 Repita 3.1 a 3.7 nos outros repos.** Com o vocabulário certo, o resultado sai melhor.

**3.11 Depois de todos mapeados, rode a Parte 2 de novo** — os tópicos ficaram mais completos e a federação melhora.

---

## PARTE 4 — Dia a dia: toda tarefa que mexe em código

Precisa antes: Parte 1 no repo (Parte 3 ajuda, mas não é obrigatória).

A ordem é sempre a mesma, quatro comandos. Se você prefere o fluxo nativo de specs do Kiro (requirements → design → tasks), pode: o `harness.md` está sempre ligado e trata a spec cujas tasks você mandou executar como plano aprovado — mas exige que o agente cite o exemplar canônico do catálogo antes da primeira task. O `/reuso` continua sendo o jeito mais barato de chegar a esse plano, porque ele parte do mapa e não da descrição.

### 4.1 `/reuso` — ANTES de escrever qualquer linha
`Kiro> /reuso preciso de um endpoint que devolva as posições bloqueadas de um investidor`
(escreva a tarefa em português de negócio, na mesma linha do comando)

**O que ele faz:** busca os termos no catálogo, lê as anotações, abre só os arquivos casados (se precisar de mais de 6, pergunta), roda o `--impacto` no que vai alterar.
**O que você vê:** um dossiê com cinco blocos — **Reusar** (já existe), **Estender** (alterar, e o quê), **Criar** (não existe; e qual exemplar do catálogo imitar), **Não está no mapa** (termos que não casaram; onde olhar), **Impacto**.
**E ele PARA.** Não escreve código. Isso é o portão. O dossiê fica salvo em `.harness\trabalhos\NOME-DA-TAREFA.md` com `veredito: pendente`.

### 4.2 Você aprova (ou não)
Abra `.harness\trabalhos\NOME-DA-TAREFA.md`. Leia o plano. Se concorda, troque a linha `veredito: pendente` por `veredito: aprovado` e salve. Se não concorda, escreva no chat o que mudar e chame `/reuso` de novo.

### 4.3 `/implementar` — só depois do aprovado
`Kiro> /implementar`
**Precisa antes:** o arquivo de trabalho com `veredito: aprovado`. Sem isso ele recusa e manda você para o `/reuso` — de propósito.
**O que ele faz:** toca só os arquivos listados no plano; implementa em fatias que compilam (esqueleto → lógica → teste → registro no DI/rota), rodando `dotnet build`/`ng build` entre cada fatia; se um erro persiste após 2 tentativas, para e devolve a hipótese em vez de tentar às cegas.
**Tecnologia nova:** se a task introduz algo que o repo não tinha (primeiro RabbitMQ, primeiro Dapper), o `/reuso` escreve isso no dossiê e pergunta antes — reusar o que existe ou somar mais uma? Aprovado, o `/implementar` regenera o `arquitetura.md` no fechamento: a receita nova aparece sozinha, a tecnologia vira variante do papel, e a pergunta "qual a preferida para coisas novas" reabre para você responder. **Você não precisa rodar o `arquitetura.py` à mão** — ele roda no fechamento do `/implementar`, no `/topo` e no hook de `git pull`. O que nunca é automático é a decisão: preferência e exemplar canônico só por resposta sua.
**Fechamento documental (ele faz, você confere):** antes de dizer concluído, ele atualiza `anotacoes.md` (símbolos criados/alterados), `regras.md` (se mexeu em condição) e `fluxos-e2e.md` (fluxos que passam pelo que tocou, `confianca: lido`), roda o extrator e confere que nada do que tocou ficou suspeito. Quem muda o código atualiza o texto — no mesmo turno.
**Ponto incerto no meio:** se a implementação depende de um passo `(otimista)` ou de fluxo não confirmado, ele **para** e te dá 2–3 hipóteses de como aquilo funciona, cada uma com a evidência (arquivo:linha) e o que a derrubaria. Você escolhe uma ou escreve a sua. A resposta vai para o fluxo como `[humano]`; as descartadas ficam em `hipoteses:` — na próxima vez ele não parte do zero.
**O que você vê:** o código, `veredito: concluído`, e a linha `bastão: o que ficou pronto | o que falta | o que assumi sem confirmar`. Leia o "assumi sem confirmar".

### 4.3b Commit, push e PR/MR — conferidos
`Kiro> pode commitar e abrir o PR`
**O que ele faz:** confere o que vai subir (credencial, hash, client id, endereço de nuvem, dado pessoal, arquivo que não se versiona), faz o commit só dos arquivos da tarefa, o push do ramo de trabalho e abre o PR ou MR. Achou algo, ele **para** e mostra a linha, com o valor mascarado: ou conserta, ou você libera dizendo por quê. Nunca envia à força, e direto para a `main` só com o seu sim.
**O que continua com você:** passar o olho no diff atrás de nome de cliente, endereço, salário, valor de contrato e print com dado na tela. Nenhum programa reconhece isso sozinho.

### 4.4 `/topo` — depois de mexer no código
`Kiro> /topo`
**O que ele faz:** roda o extrator, lê o `deriva.md` e propõe: mover anotação de símbolo renomeado, reconferir anotação de corpo que mudou, anotar os nós novos que você tocou. **Ele propõe, você aprova cada uma.** Nunca reescreve sozinho.
Também rode `/topo` no começo do dia se colegas commitaram — o mapa acompanha o código deles sem que eles saibam que ele existe.

### 4.4b Depois de `git pull` — o que acontece sozinho e o que você chama
O instalador deixou um hook local em `.git\hooks\post-merge` (não é versionado; ninguém vê). Todo `git pull` ou merge roda o parser e regenera `catalogo.md`, `deriva.md`, `fluxos-esqueleto.md` e **`pendentes.md`** sem modelo, em segundos. **Nada é relido pela IA nesse momento.**
**Suspeito é persistente.** Quando alguém muda um método que tem anotação, regra ou fluxo escrito, o item fica "suspeito" em `pendentes.md` — e continua assim em todos os pulls seguintes até você (ou o agente) reler e editar o texto, ou rodar `python .harness\extrair.py --confirmar <símbolo>`. Não some sozinho.
O `pendentes.md` é o anti-bola-de-neve: primeira linha é a cobertura (nós anotados X%, portas com fluxo Y%, regras suspeitas N). Se o número caiu depois do pull, alguém adicionou endpoint ou serviço — está na lista, com arquivo e linha. Regra suspeita = alguém mexeu num método que tem regra escrita: reler antes de confiar.
Quando você abrir o Kiro, o `harness.md` manda o agente ler só a `deriva.md` e tocar apenas os símbolos listados como alterados, novos, renomeados ou suspeitos. Se quiser que ele atualize as anotações/regras desses símbolos, chame `/topo` — ele propõe item a item; você aprova. Se não quiser gastar, não chame: o catálogo já está atualizado pelo parser e o `/reuso` já enxerga o código novo.
Conferir que o hook existe: `dir C:\Repos\NOME-DO-REPO\.git\hooks\post-merge`.

### 4.4c `/explicar` — "como funciona isso?" sem querer codar nada
`Kiro> /explicar como funciona o cadastro de pessoa jurídica com PTAX?`
**O que ele faz:** acha a porta de entrada (endpoint ou tópico) pelo vocabulário e pelo catálogo, roda o roteiro de leitura (`--fluxo`, que devolve a árvore do que aquele endpoint chama, com arquivo e linha), abre os arquivos **nessa ordem e só nessas linhas** (para em 8), e responde com: entrada e objeto recebido, sequência de nós, regras no caminho com a condição citada, saída/efeito, e **fora do mapa** (o que ele não consegue ver — com a pergunta a fazer).
**Não escreve código.** Se leu regra que não estava em `regras.md`, pergunta se grava. É a pergunta "como bato na clearing" respondida com arquivo e linha.
**Entre repositórios:** o agente só enxerga o repo aberto. Quando o fluxo chega num tópico publicado ou numa chamada HTTP para fora, ele consulta `.harness\topologia-repos.md` (cópia que o `--federar` deixa em cada repo) e diz *em qual repo e em qual símbolo* o fluxo continua — e te manda abrir aquele repo e rodar `/explicar <tópico>` lá. Se o tópico aparece num repo só, isso vira pergunta em "fora do mapa". Por isso a Parte 2 importa: sem `--federar`, o `/explicar` para na fronteira sem saber para onde apontar.
Também funciona direto no terminal, sem modelo, se você só quer o roteiro: `python .harness\extrair.py --fluxo "POST /api/pessoas-juridicas" --profundidade 4`.

### 4.4c-bis `/arquitetura` — "como se faz aqui?"
```
PS> python .harness\arquitetura.py
```
Sem modelo. Lê o catálogo, os `.csproj` e o `Program.cs`/`Startup` e escreve `arquitetura.md`: (1) **idioma dos identificadores** — pt/en/misto, com contagem e a regra derivada ("novos métodos em português"); (2) projetos e quem referencia quem; (3) onde a DI é registrada, interface → implementação, lifetime, o que é injetado sem registro (e se há varredura tipo `AddMediatR`); (4) patterns presentes **com evidência** — Mediator, CQRS por nome, Repository, Event-driven, Jobs, camadas — ou "sinais parciais"/"não encontrado no que o extrator lê"; (5) **uma receita por papel** — endpoint, handler de comando, handler de query, consumer, job, repositório, cliente HTTP, serviço, Angular — cada uma com exemplar real (arquivo:linha), esqueleto só de assinaturas, pasta/sufixo/namespace, onde registra, e a checklist "para criar um novo"; (6) intenção da task → receita ("reagir a mensagem → consumer"; se não existe exemplar: pergunte, não invente).
Seção 0 diz **o que esta aplicação é**: linguagens, quantas unidades implantáveis há neste repo, portas de entrada, Dockerfile. Monolito × microserviço não se decide num repo só — para isso é o `topologia-repos.md` do `--federar`.
Quando um papel tem **mais de uma tecnologia** (Kafka e MassTransit; EF e Dapper), sai uma receita por tecnologia, com exemplar de cada, e uma pergunta: qual é a preferida para coisas novas.
Seção 7 são as **perguntas que só uma pessoa responde** — domínio rico ou anêmico, regra de dependência entre camadas, praxe de teste, tecnologia preferida, e cada pattern com "sinais parciais". O `/arquitetura` conduz isso como um loop de uma pergunta por vez e grava cada resposta (`--responder`). Respondido não é perguntado de novo no `/reuso` nem no `/explicar`; volta se você rodar `/arquitetura` para revisar, ou se a evidência mudar.
No chat: `/arquitetura` resume e conduz o loop; `/arquitetura como crio um job` devolve a receita; "usa o `Foo` como exemplar de handler" → ele confirma e grava a **decisão humana** em `decisoes-arquitetura.json` (ou você: `python .harness\arquitetura.py --canonico handler-comando CriarOrdemHandler`). Decisão manda sobre a heurística; se o exemplar mudar de corpo, vira STALE e pede reconfirmação — nunca é trocado sozinho.
O `/reuso` usa a receita como ESTENDER do dossiê e escreve "por que este exemplar"; o `/implementar` confere que não está STALE e segue a receita; o `/topo` avisa se um canônico ficou STALE.

### 4.4d Saúde — onde está dando bug, e quais terceiros mais falham
```
PS> python .harness\extrair.py --saude --dias 90
```
Sem acesso a nada: usa o `git log`. Como o time usa `bugfix/` e `feature/` nos branches, ele classifica cada **merge** pelo nome do branch (sinal forte; palavra na mensagem é só fallback para squash) e atribui cada trecho alterado ao **símbolo exato, por linha** — não "o arquivo foi tocado", mas "`CustodiaService.Liquidar` levou 2 bugfixes, LAQ-101 e LAQ-102". Gera `saude.md` com três granularidades do mesmo dado: (1) por porta de entrada — o fluxo e2e inteiro; (2) por classe/handler — com MediatR, um handler é uma regra; (3) por regra de negócio — os símbolos que têm bloco no `regras.md`. Se (2) está cheia e (3) vazia, os bugs não são de regra, são de encanamento. Mais: pares de arquivos alterados juntos em bugfixes (o "corrigi A e B piorou"), transversais com bugfix, e **APIs externas que o código tenta bater** (URLs e `AddHttpClient`). E `saude.json` com tag `alto|medio|baixo` por porta, por símbolo com ≥2 bugfixes, e por host.
No chat, `/saude` lê o relatório e traduz em frases de negócio + três perguntas para o time. Não abre código. **O `/reuso` e o `/implementar` leem essa tag sozinhos**: nó `alto` exige teste antes e `/impacto`; host `alto` exige timeout/retry/fallback no plano.
Com logs de produção: `python .harness\coletar_cloudwatch.py --grupo /aws/ecs/SUA-API --dias 7 --saida erros.csv` (precisa de credencial AWS e `pip install boto3`; o script é esqueleto — confira 5 linhas contra o log real e ajuste os nomes de campo) e depois `--saude --logs erros.csv`. Aí o ranking ganha erros reais por endpoint e os terceiros ganham contagem de falha de saída.
Repita a cada duas semanas e compare: porta que sobe no ranking depois de correções em outra porta é migração de bug, e o par aparece em "acoplamento temporal".

### 4.5 `/impacto` — quando for mudar contrato, rota, tópico ou assinatura
`Kiro> /impacto Laqus.Api.Services.CustodiaService.Liquidar`
**O que você vê:** os dependentes em ordem de peso. `1.0` = chamada HTTP casada (quebra certa). `0.9` = injeção/herança (quebra provável). `0.4` = casado só por nome de método (**pode ser falso positivo; confirme abrindo o arquivo**). E sempre a frase final "fora do grafo: outros repositórios, reflexão, configuração, mensageria" — não é enfeite; é o limite real.

### 4.6 Uma linha na telemetria
Ele registra sozinho em `.harness\telemetria.md`. A coluna que interessa é **perguntas a pessoas**. Se uma tarefa exigiu 3 perguntas, escreva 3. Em duas semanas, esse número é o argumento.

---

## PARTE 5 — Coisas que não são comando, mas você precisa saber

- **`harness.md`** está sempre ligado, sem você chamar. É ele que obriga o agente a consultar o catálogo antes de abrir arquivos, proíbe escrever sem plano, proíbe inventar rota/tópico, exige build, manda commit, push e PR/MR pelo envio conferido e proíbe mencionar `.harness` neles. Se você abrir um repo sem `.harness\`, ele se desliga sozinho.
- **`dotnet.md` / `angular.md`** ligam sozinhos quando o arquivo aberto é `.cs` ou `.ts`. Convenções de reuso por stack.
- **Não edite** `catalogo.md`, `catalogo.json`, `deriva.md`. São gerados; a próxima extração sobrescreve. Achou erro do parser? Anote em `.harness\erros-extrator.md`.
- **Edite** `vocabulario.md` sempre que um termo de negócio novo aparecer. É o único arquivo que quebra sem avisar.

---

## PARTE 6 — Quando der errado

| Você vê | Faça |
|---|---|
| `instalar.ps1 não pode ser carregado` | `Unblock-File .\instalar.ps1` e rode de novo |
| `python não é reconhecido` | instale Python com "Add to PATH"; feche e abra o PowerShell |
| `dir $HOME\.kiro\steering` vazio | rodou como administrador; rode de novo em PowerShell normal |
| `/` no chat não mostra os comandos | mesma causa acima, ou está no Kiro CLI (use o IDE) |
| `.harness` aparece no `git status` | `Add-Content .git\info\exclude ".harness/"` |
| `/implementar` recusa | falta `veredito: aprovado` no arquivo em `trabalhos\` |
| `--impacto` diz "nenhum dependente" | não é prova de ausência; olhe outros repos, reflexão, config |
| o agente escreveu comentário no código | `harness.md` não carregou — confira o `dir` acima |
| erro de `tree_sitter` ao rodar `extrair.py` | `python -m pip install tree-sitter tree-sitter-c-sharp tree-sitter-typescript` |

Qualquer outra coisa: print da tela inteira, com o comando que você digitou visível.
