#!/usr/bin/env python3
"""
arquitetura.py — "como se faz AQUI": receitas geradas do código real, por papel. Arquivo único, ao lado de extrair.py.

  python .harness/arquitetura.py                # gera .harness/arquitetura.md
  python .harness/arquitetura.py --canonico handler-comando Laqus.App.Handlers.CriarOrdemHandler
                                                # decisão HUMANA: fixa o exemplar de um papel (grava em decisoes-arquitetura.json)
  python .harness/arquitetura.py --papeis       # lista os papéis reconhecidos e quantos membros cada um tem

O que sai em arquitetura.md (GERADO — não editar):
  1. Idioma dos identificadores (pt / en / misto) com contagem e exemplos — "métodos ficam em português"
  2. Projetos e camadas (.csproj → ProjectReference): quem referencia quem
  3. Composição/DI: onde se registra (composition root), interface → implementação, lifetime, o que é injetado sem registro
  4. Patterns presentes, com a evidência de cada um (MediatR, CQRS por nome, Repository, Event-driven, Jobs). Sem evidência = "não encontrado no que o extrator lê"
  5. RECEITAS por papel: endpoint, handler de comando, handler de query, consumer, job, repositório, cliente HTTP, serviço, Angular service/component.
     Cada receita = exemplar real (arquivo:linha) + esqueleto em nível de assinatura (sem corpo) + pasta/sufixo/nomes + onde registra + checklist "para criar um novo".
  6. Quando NÃO existe: intenção da task → receita que encaixa.

Decisão humana (decisoes-arquitetura.json) manda sobre a heurística: exemplar canônico fixado pelo humano é usado até que seu hash mude (vira stale, nunca sobrescrito).
"""
import argparse, json, re, sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
try:
    import extrair
except Exception as e:
    print(f"precisa do extrair.py na mesma pasta: {e}"); sys.exit(1)

# ---------------------------------------------------------------- idioma
PT = set("obter criar atualizar remover excluir buscar listar cadastrar consultar processar validar calcular liquidar registrar enviar receber gerar salvar carregar incluir alterar apagar pesquisar confirmar cancelar aprovar rejeitar emitir baixar subir ordem pedido posicao ativo investidor cliente conta usuario data valor quantidade preco taxa saldo movimento lancamento titulo carteira custodia liquidacao cotacao boleto pagamento recebimento nota fatura contrato empresa pessoa juridica fisica endereco documento arquivo relatorio resumo detalhe lista item codigo nome descricao tipo status situacao ativo inativo erro sucesso mensagem evento fila topico servico repositorio manipulador comando consulta requisicao resposta".split())
EN = set("get create update delete remove find list register query process validate calculate settle send receive generate save load include change search confirm cancel approve reject issue order position asset investor customer account user date value amount price rate balance movement entry title portfolio custody settlement quote invoice payment receipt note contract company person address document file report summary detail item code name description type status active inactive error success message event queue topic service repository handler command request response add set fetch build make run execute start stop try check has is can should".split())
FRAMEWORK = set("async task result dto controller base http get post put patch api model view id guid string int bool list ienumerable icollection cancellation token ct sender mediator bus consumer job worker background service hosted request handler query command notification event pipeline behavior middleware filter attribute exception options config configuration logger factory client json xml sql db context entity migration".split())

def tokens(nome: str):
    n = nome.split(".")[-1]
    n = re.sub(r"^I(?=[A-Z])", "", n)
    parts = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", n)
    return [p.lower() for p in parts if len(p) > 2]

def idioma(nos):
    c = Counter(); ex = defaultdict(list)
    for n in nos:
        if n["kind"] in ("contrato", "interface"): continue
        for t in tokens(n["id"]):
            if t in FRAMEWORK: continue
            if t in PT: c["pt"] += 1; len(ex["pt"]) < 6 and ex["pt"].append(f"`{n['id'].split('.')[-1]}`")
            elif t in EN: c["en"] += 1; len(ex["en"]) < 6 and ex["en"].append(f"`{n['id'].split('.')[-1]}`")
    tot = c["pt"] + c["en"]
    if tot < 8: return "unknown", c, ex
    r = c["pt"] / tot
    return ("pt" if r >= 0.7 else "en" if r <= 0.3 else "misto"), c, ex

# ---------------------------------------------------------------- csproj / DI (scan direto, sem executar nada)
RE_DI = re.compile(r"\.Add(Scoped|Transient|Singleton)\s*(?:<\s*([\w.]+)\s*(?:,\s*([\w.]+))?\s*>|\(\s*typeof\s*\(\s*([\w.<>]+)\s*\)\s*,\s*typeof\s*\(\s*([\w.<>]+)\s*\))")
RE_SCAN = re.compile(r"\.(AddMediatR|AddValidatorsFromAssembly|AddAutoMapper|Scan\(|RegisterAssemblyTypes|AddHttpClient\s*<\s*([\w.]+)|AddHostedService\s*<\s*([\w.]+)|AddDbContext\s*<\s*([\w.]+))")

def scan_projetos(raiz: Path):
    projs, roots, regs, scans, dbctx = [], [], [], [], []
    ign = {"bin", "obj", "node_modules", ".git", ".harness", "dist", "packages"}
    for p in raiz.rglob("*"):
        if any(x in p.parts for x in ign) or not p.is_file(): continue
        rel = str(p.relative_to(raiz)).replace("\\", "/")
        if p.suffix == ".csproj":
            txt = p.read_text(encoding="utf-8", errors="replace")
            refs = [Path(r.replace("\\", "/")).stem for r in re.findall(r'ProjectReference\s+Include="([^"]+)"', txt)]
            pk = re.findall(r'PackageReference\s+Include="([^"]+)"', txt)
            projs.append({"nome": p.stem, "arquivo": rel, "referencia": refs, "pacotes": pk,
                          "executavel": bool(re.search(r"<OutputType>\s*Exe|Microsoft\.NET\.Sdk\.Web", txt))})
        elif p.suffix == ".cs" and re.search(r"(Program|Startup|DependencyInjection|ServiceCollectionExtensions|Modulo|Module|Extensions)\.cs$", rel):
            txt = p.read_text(encoding="utf-8", errors="replace")
            if "IServiceCollection" in txt or "WebApplication" in txt or "builder.Services" in txt:
                roots.append(rel)
                for i, ln in enumerate(txt.splitlines(), 1):
                    for m in RE_DI.finditer(ln):
                        life = m.group(1).lower()
                        a, b = (m.group(2), m.group(3)) if m.group(2) else (m.group(4), m.group(5))
                        contrato, impl = (a, b) if b else (None, a)
                        regs.append({"contrato": (contrato or "").split(".")[-1], "impl": impl.split(".")[-1].split("<")[0], "lifetime": life, "arquivo": rel, "linha": i})
                    m = RE_SCAN.search(ln)
                    if m:
                        scans.append({"o_que": m.group(1).rstrip("(<").split("<")[0].strip(), "arquivo": rel, "linha": i, "trecho": ln.strip()[:110]})
                        if m.group(4): dbctx.append(m.group(4))
    return projs, roots, regs, scans, dbctx

# ---------------------------------------------------------------- tecnologia (variantes dentro de um papel)
TECS = [
    ("mensageria", "Kafka",       r"Confluent\.Kafka|KafkaProducer|KafkaConsumer|ProduceAsync|ConsumeResult"),
    ("mensageria", "MassTransit", r"MassTransit|ConsumeContext|IPublishEndpoint|ISendEndpoint"),
    ("mensageria", "RabbitMQ",    r"RabbitMQ\.Client|IModel|BasicPublish|QueueDeclare"),
    ("mensageria", "SQS/SNS",     r"AmazonSQS|AmazonSimpleNotification|ReceiveMessageAsync|PublishAsync\(new PublishRequest"),
    ("mensageria", "Azure SB",    r"ServiceBusClient|ServiceBusProcessor|ServiceBusSender"),
    ("mensageria", "MediatR (in-process)", r"INotificationHandler|IPublisher|_mediator\.Publish"),
    ("repositorio", "EF Core",    r"DbContext|DbSet<|\.SaveChangesAsync|AsNoTracking"),
    ("repositorio", "Dapper",     r"Dapper|QueryAsync|ExecuteAsync\(\s*\"|IDbConnection"),
    ("repositorio", "MongoDB",    r"IMongoCollection|IMongoDatabase|BsonDocument|FilterDefinition"),
    ("repositorio", "DynamoDB",   r"IAmazonDynamoDB|DynamoDBContext|QueryRequest"),
    ("repositorio", "Redis",      r"IConnectionMultiplexer|IDatabase\b|StringSetAsync"),
    ("repositorio", "ADO.NET",    r"SqlConnection|SqlCommand|IDataReader"),
    ("job", "HostedService",      r"BackgroundService|IHostedService|ExecuteAsync\(CancellationToken"),
    ("job", "Hangfire",           r"Hangfire|RecurringJob|BackgroundJob\.Enqueue"),
    ("job", "Quartz",             r"Quartz|IJob\b|IJobDetail|ITrigger"),
    ("cliente-http", "Refit",     r"Refit|\[Get\(|\[Post\("),
    ("cliente-http", "HttpClient", r"HttpClient|IHttpClientFactory|GetAsync\(|PostAsync\("),
    ("cliente-http", "Polly",     r"Polly|WaitAndRetry|CircuitBreaker"),
    ("endpoint", "Minimal API",   r"app\.Map(Get|Post|Put|Delete)"),
    ("endpoint", "MVC Controller", r"ControllerBase|ApiController"),
]

ALIAS_PAPEL = {"consumer": "mensageria", "handler-evento": "mensageria"}

def tecnologias(raiz: Path, cat, R):
    """lê o arquivo de cada membro (uma vez por arquivo) e marca a tecnologia por regex de API, não por nome."""
    cache = {}
    def txt(rel):
        if rel not in cache:
            try: cache[rel] = (raiz / rel).read_text(encoding="utf-8", errors="replace")
            except Exception: cache[rel] = ""
        return cache[rel]
    fora = defaultdict(set)   # papel -> tecnologias vistas em QUALQUER lugar do repo (mesmo sem membro)
    for papel, membros in R.items():
        for m in membros:
            t = txt(m["arquivo"])
            alvo = ALIAS_PAPEL.get(papel, papel)
            achadas = [tec for p, tec, rx in TECS if p == alvo and re.search(rx, t)]
            if alvo == "mensageria" and "Kafka" in achadas: achadas = [x for x in achadas if x != "MassTransit"]
            m["tecs"] = sorted(set(achadas))
            for x in m["tecs"]: fora[papel].add(x)
    return fora


# ---------------------------------------------------------------- papéis
def papeis(cat, regs):
    ids = {n["id"]: n for n in cat["nos"]}
    trata = defaultdict(list)
    for a in cat["arestas"]:
        if a["tipo"] == "trata": trata[a["de"]].append(a["para"])
    injeta_http = {a["de"] for a in cat["arestas"] if a["tipo"] == "injeta" and re.search(r"HttpClient|IHttpClientFactory", a["para"])}
    impl_de = defaultdict(list)
    for a in cat["arestas"]:
        if a["tipo"] == "herda" and a["para"].startswith("I") and a["para"][1:2].isupper(): impl_de[a["de"]].append(a["para"])
    herda = defaultdict(list)
    for a in cat["arestas"]:
        if a["tipo"] == "herda": herda[a["de"]].append(a["para"])
    literais = {n["id"]: n.get("literais", []) for n in cat["nos"]}
    def bases_de(sym):
        return herda.get(sym, []) + [b for m in cat["nos"] if m["id"].startswith(sym + ".") for b in herda.get(m["id"], [])]
    R = defaultdict(list)
    for n in cat["nos"]:
        k, sym, nome = n["kind"], n["id"], n["id"].split(".")[-1]
        if n.get("inline"): continue
        if n.get("lang") == "ts":
            if k == "servico": R["angular-service"].append(n)
            elif k == "component": R["angular-component"].append(n)
            continue
        if k == "endpoint": R["endpoint"].append(n)
        elif k == "controller": R["controller"].append(n)
        elif any(b.startswith("IRequestHandler") or b.startswith("IStreamRequestHandler") for b in bases_de(sym)) and sym in trata:
            req = trata[sym][0]
            R["handler-query" if re.search(r"Query|Consulta|Busca|Listar|Obter", req) else "handler-comando"].append(n)
        elif any(b.startswith("INotificationHandler") for b in bases_de(sym)): R["handler-evento"].append(n)
        elif any(re.match(r"I(Consumer|HandleMessages|MessageHandler)|Consumer$|Listener$", b) for b in bases_de(sym)) or (k == "mensageria" and (literais.get(sym) or any(literais.get(m["id"]) for m in cat["nos"] if m["id"].startswith(sym + ".")))):
            R["consumer"].append(n)
        elif k == "mensageria" and nome.endswith("Handler"): R["servico"].append(n)      # Handler sem request/mensagem casada: só um serviço
        elif k == "mensageria": R["consumer"].append(n)
        elif n.get("transversal") == "job": R["job"].append(n)
        elif k == "repositorio" and any(b.endswith(("Repository", "Repositorio")) for b in impl_de.get(sym, [])): R["repositorio"].append(n)
        elif k == "repositorio" and not impl_de.get(sym) and k != "interface": R["repositorio"].append(n)
        elif sym in injeta_http or nome.endswith(("Client", "Cliente", "Gateway", "Integracao", "Integration")): R["cliente-http"].append(n)
        elif k == "servico": R["servico"].append(n)
    return R, impl_de

# ---------------------------------------------------------------- exemplar + esqueleto
def esqueleto(raiz: Path, n, max_linhas=60):
    """nível de assinatura: atributos, declaração, construtor, assinaturas públicas. Nunca corpo."""
    try:
        linhas = (raiz / n["arquivo"]).read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return []
    ini = max(0, n["linha"] - 1); out = []; prof = 0; viu_classe = False
    for ln in linhas[ini: ini + 400]:
        s = ln.strip()
        if not viu_classe:
            if s.startswith("[") or re.match(r"(public|internal|sealed|abstract|partial|export|@)", s): out.append(re.sub(r"\s*\{.*$", "", s)[:140])
            if re.search(r"\b(class|record|interface)\b|export\s+class", s):
                viu_classe = True
                prof = s.count("{") - s.count("}")
                resto = s.split("{", 1)[1] if "{" in s else ""
                for m in re.finditer(r"(public|protected|internal)\s+[^;{]*?\w+\s*\([^)]*\)", resto): out.append(m.group(0).strip()[:140])
            continue
        prof += s.count("{") - s.count("}")
        if prof <= 1 and (re.match(r"(public|protected|internal|private readonly|private)\s", s) or s.startswith("[") or re.match(r"(async\s+)?\w+\s*\([^)]*\)\s*(:\s*\w+)?\s*\{?$", s) and not s.startswith(("if", "for", "return"))):
            if not s.endswith("}") or "=>" in s:
                out.append(re.sub(r"\s*\{.*$", " { ... }", s)[:140] if "{" in s and "=>" not in s else s[:140])
        if len(out) >= max_linhas: break
        if prof <= 0 and viu_classe and s.endswith("}"): break
    return out

def escolher_exemplar(membros, anot, saude, decisoes, papel):
    dec = decisoes.get("canonicos", {}).get(papel)
    ids = {m["id"]: m for m in membros}
    if dec:
        escolhido = ids.get(dec["id"])
        if escolhido is None:
            return None, f"canônico REMOVIDO — `{dec['id']}` não está mais neste papel; escolha humana necessária"
        if escolhido["hash"] == dec["hash"]:
            return escolhido, "canônico (decisão humana)"
        return escolhido, "canônico STALE — corpo mudou desde a decisão; reconfirme com --canonico"
    def score(m):
        s = 0
        if m["id"] in anot: s += 3
        if m.get("registros") or m.get("transversal") is None: s += 1
        if m.get("nao_registrado"): s -= 3
        sd = saude.get("simbolos", {}).get(m["id"]) or saude.get("portas", {}).get(m["id"])
        if sd and (sd.get("bugfixes", 0) >= 2 or sd.get("saude") == "alto"): s -= 2
        t = m.get("tam", 0); s += 1 if 300 <= t <= 4000 else 0
        return (-s, m["id"])
    m = sorted(membros, key=score)[0]
    return m, "heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico"

def convencoes(membros):
    pastas = Counter("/".join(m["arquivo"].split("/")[:-1]) for m in membros)
    sufixos = Counter()
    for m in membros:
        n = m["id"].split(".")[-1]
        mm = re.search(r"(Controller|Handler|Service|Servico|Repository|Repositorio|Consumer|Job|Worker|Client|Cliente|Command|Query|Comando|Consulta)$", n)
        sufixos[mm.group(1) if mm else "(sem sufixo)"] += 1
    ns = Counter(".".join(m["id"].split(".")[:-1]) for m in membros)
    return pastas.most_common(2), sufixos.most_common(2), ns.most_common(2)

# ---------------------------------------------------------------- patterns (só com evidência do grafo)
def patterns(cat, R, regs, scans, projs):
    P = []
    ar = cat["arestas"]
    n_desp = sum(1 for a in ar if a["tipo"] == "despacha"); n_trat = sum(1 for a in ar if a["tipo"] == "trata-casada")
    if n_trat: P.append(("Mediator (MediatR)", "presente", f"{n_desp} despachos, {n_trat} casados com handler; registro: " + (", ".join(f"{s['arquivo']}:{s['linha']}" for s in scans if s["o_que"] == "AddMediatR") or "não achei AddMediatR — por varredura em outro lugar?")))
    elif n_desp: P.append(("Mediator", "sinais parciais", f"{n_desp} Send/Publish sem handler casado — handlers em outro repo, ou tipo não reconhecido"))
    if R["handler-comando"] and R["handler-query"]: P.append(("CQRS (por separação Command/Query)", "presente", f"{len(R['handler-comando'])} handlers de comando, {len(R['handler-query'])} de query — separação por NOME; leitura/escrita em bancos distintos não avaliada"))
    elif R["handler-comando"] or R["handler-query"]: P.append(("CQRS", "não encontrado", "handlers existem mas sem separação comando/query pelo nome"))
    rep_if = [r for r in regs if r["contrato"].endswith(("Repository", "Repositorio"))]
    if R["repositorio"] and rep_if: P.append(("Repository", "presente", f"{len(R['repositorio'])} implementações, {len(rep_if)} registradas interface→impl (ex.: {rep_if[0]['contrato']} → {rep_if[0]['impl']} em {rep_if[0]['arquivo']}:{rep_if[0]['linha']})"))
    elif R["repositorio"]: P.append(("Repository", "sinais parciais", f"{len(R['repositorio'])} classes com sufixo, mas não achei registro interface→implementação — resolvido por varredura, ou acoplado direto"))
    lit = {l for n in cat["nos"] for l in n.get("literais", [])}
    if lit and R["consumer"]: P.append(("Event-driven (mensageria)", "presente", f"{len(lit)} tópicos/filas literais, {len(R['consumer'])} consumers; ver `topologia-repos.md` para o outro lado"))
    elif lit: P.append(("Event-driven", "sinais parciais", f"publica {len(lit)} literais mas nenhum consumer neste repo"))
    if R["job"]: P.append(("Jobs/Workers", "presente", f"{len(R['job'])} ({', '.join(j['id'].split('.')[-1] for j in R['job'][:4])}); registro em " + (", ".join(f"{s['arquivo']}:{s['linha']}" for s in scans if s["o_que"] == "AddHostedService") or "ver transversais.md")))
    nomes = {p["nome"].lower() for p in projs}
    camadas = [c for c in ("domain", "dominio", "application", "aplicacao", "infrastructure", "infra", "api", "web") if any(c in n for n in nomes)]
    if len(camadas) >= 3: P.append(("Camadas (Clean/Onion-like)", "sinais parciais", f"projetos nomeados por camada: {', '.join(camadas)}. Direção de dependência na seção 2 — nome de projeto sozinho não prova a regra de dependência"))
    if not P: P.append(("(nenhum)", "não encontrado", "no que o extrator lê. Não significa ausência."))
    return P

def identidade(cat, projs, roots, R, raiz: Path):
    langs = Counter(n.get("lang") for n in cat["nos"] if n.get("lang"))
    exe = [p for p in projs if p["executavel"]]
    docker = [str(p.relative_to(raiz)).replace("\\", "/") for p in raiz.rglob("*") if p.is_file() and p.name.lower() in ("dockerfile", "docker-compose.yml", "docker-compose.yaml") and ".harness" not in p.parts][:6]
    if len(exe) >= 2:
        forma, ev = "múltiplas unidades implantáveis neste repo", f"{len(exe)} projetos executáveis: {', '.join(p['nome'] for p in exe)}"
    elif len(exe) == 1:
        forma, ev = "uma unidade implantável (serviço único neste repo)", f"executável: `{exe[0]['nome']}`; {len(projs)-1} projeto(s) de biblioteca"
    else:
        forma, ev = "não determinado", "nenhum .csproj executável encontrado"
    nota = ("**Monolito × microserviço não se decide neste repo.** Este repo é uma unidade; se há outras, elas estão nos outros repositórios — "
            "veja `topologia-repos.md` (gerado por `extrair.py --federar`): lá aparece quantos serviços existem e como conversam.")
    return {"linguagens": langs, "forma": forma, "evidencia": ev, "docker": docker, "nota": nota,
            "portas": sum(len(R.get(k, [])) for k in ("endpoint", "consumer", "job"))}


# ---------------------------------------------------------------- render
def perguntas(cat, R, patts, fora, respostas, projs):
    """o que o grafo NÃO decide e muda a implementação. Pergunta some quando respondida; volta se a evidência mudar."""
    Q = []
    def add(chave, texto, opcoes, ev):
        r = respostas.get(chave)
        Q.append({"chave": chave, "pergunta": texto, "opcoes": opcoes, "evidencia": ev,
                  "resposta": r["valor"] if r else None, "quando": r["quando"] if r else None,
                  "obsoleta": bool(r) and r.get("ev") not in (None, ev)})
    for papel in ("mensageria-tec", "repositorio", "job", "cliente-http"):
        pass
    # 1. domínio rico × anêmico (DDD): o grafo vê forma, não intenção
    ricos = [n for n in cat["nos"] if n["kind"] == "classe" and not n.get("transversal") and re.search(r"\.(Dominio|Domain|Entidades|Entities|Model)\.", n["id"])]
    ev = f"{len(ricos)} classes em namespace de domínio; serviços de aplicação: {len(R.get('servico', []))}"
    add("dominio-rico", "O domínio é **rico** (regra dentro da entidade) ou **anêmico** (entidade só com dados, regra no serviço/handler)?",
        ["rico", "anemico", "misto"], ev)
    # 2. variante de tecnologia por papel, quando há mais de uma
    for papel, tecs in sorted(fora.items()):
        if len(tecs) > 1:
            add(f"tec-{papel}", f"Este repo usa mais de uma tecnologia para **{papel}**: {', '.join(sorted(tecs))}. Qual é a preferida para coisas NOVAS?",
                sorted(tecs) + ["depende do caso"], ", ".join(sorted(tecs)))
    # 3. camadas nomeadas sem regra confirmada
    if any(re.search(r"(Dominio|Domain|Application|Aplicacao|Infra)", p["nome"], re.I) for p in projs):
        refs = "; ".join(f"{p['nome']}→{','.join(p['referencia']) or '∅'}" for p in projs)
        add("regra-camadas", "Há projetos nomeados por camada. Existe **regra de dependência** obrigatória (ex.: Domínio não referencia Infra) que devo respeitar ao criar coisas novas?",
            ["sim, domínio não depende de infra", "sim, outra regra", "não há regra formal"], refs)
    # 4. testes
    tem_teste = any(re.search(r"(Tests?|Spec)$", p["nome"]) for p in projs)
    add("testes", "Coisa nova precisa vir com teste? De que tipo?", ["unitário obrigatório", "integração obrigatório", "só quando tocar regra", "não é praxe"],
        f"projetos de teste: {'sim' if tem_teste else 'nenhum encontrado'}")
    # 5. patterns com sinais parciais viram pergunta
    for nome, estado, evp in patts:
        if estado == "sinais parciais":
            add(f"pattern-{nome.split()[0].lower()}", f"**{nome}** aparece com sinais parciais. É um padrão adotado aqui, algo em migração, ou legado a não imitar?",
                ["adotado", "em migração", "legado — não imitar"], evp)
    return Q


INTENCOES = [("criar / alterar / remover algo", "handler-comando", "endpoint"), ("consultar / listar / obter", "handler-query", "endpoint"),
             ("reagir a mensagem de fila/tópico", "consumer", None), ("rodar em background / agendado", "job", None),
             ("acessar/persistir dados", "repositorio", None), ("chamar sistema externo", "cliente-http", None),
             ("lógica de aplicação reutilizável", "servico", None), ("tela / chamada do front", "angular-service", "angular-component")]

def render(cat, raiz, R, impl_de, regs, roots, scans, projs, dbctx, anot, saude, decisoes, quando, fora):
    L = [f"# Arquitetura — como se faz AQUI · GERADO {quando} (não editar; decisões humanas em decisoes-arquitetura.json)", "",
         "Receitas derivadas do código real deste repositório. Cada receita aponta um exemplar (arquivo:linha) e mostra só assinaturas — o corpo você lê no arquivo.",
         "Estado de cada pattern: presente = evidência no grafo · sinais parciais = nome/pasta sem relação confirmada · não encontrado = no que o extrator lê, não no mundo.", ""]
    # 0 identidade
    idt = identidade(cat, projs, roots, R, raiz)
    L += ["## 0. Identidade desta aplicação",
          f"- linguagens: " + ", ".join(f"{k} ({v} nós)" for k, v in idt["linguagens"].most_common()),
          f"- forma: **{idt['forma']}** — {idt['evidencia']}",
          f"- portas de entrada: {idt['portas']} (endpoints + consumers + jobs)"]
    if idt["docker"]: L.append(f"- empacotamento: {', '.join(f'`{d}`' for d in idt['docker'])}")
    L += [f"- {idt['nota']}", ""]
    # 1 idioma
    lang, c, ex = idioma(cat["nos"])
    L += ["## 1. Idioma dos identificadores", f"- **{lang}** — tokens pt: {c['pt']}, en: {c['en']}" + (f" · ex. pt: {', '.join(ex['pt'][:4])}" if ex["pt"] else "") + (f" · ex. en: {', '.join(ex['en'][:4])}" if ex["en"] else ""),
          {"pt": "- Regra derivada: **novos métodos, classes e campos de negócio em português**; sufixos de framework (Controller, Handler, Async) ficam como o código já usa.",
           "en": "- Regra derivada: **identificadores de negócio em inglês**.", "misto": "- Misto: siga o idioma do namespace/pasta onde a coisa nova vai morar (veja os exemplares abaixo); não 'corrija' o existente.",
           "unknown": "- Evidência insuficiente (poucos identificadores de negócio reconhecidos) — confirme com o time."}[lang], ""]
    # 2 projetos
    L += ["## 2. Projetos e camadas (.csproj → ProjectReference)"]
    if projs:
        for p in sorted(projs, key=lambda x: x["nome"]):
            L.append(f"- `{p['nome']}`{' (executável)' if p['executavel'] else ''} → {', '.join(f'`{r}`' for r in p['referencia']) or '(sem referências)'}")
        pk = Counter(x for p in projs for x in p["pacotes"] if re.search(r"MediatR|MassTransit|Kafka|Rabbit|Hangfire|Quartz|EntityFramework|Dapper|Refit|Polly|FluentValidation|AutoMapper|Serilog|OpenTelemetry", x))
        if pk: L.append("- pacotes que definem estilo: " + ", ".join(f"`{k}`" for k, _ in pk.most_common(12)))
    else: L.append("- nenhum .csproj encontrado (Angular puro? ou pastas ignoradas)")
    L.append("")
    # 3 DI
    L += ["## 3. Composição e DI"]
    L.append("- composition root(s): " + (", ".join(f"`{r}`" for r in roots) or "não achei Program/Startup com IServiceCollection"))
    for s in scans[:10]: L.append(f"- varredura/registro em bloco: `{s['o_que']}` em {s['arquivo']}:{s['linha']}")
    if dbctx: L.append(f"- DbContext: {', '.join(f'`{d}`' for d in dbctx)}")
    if regs:
        life = Counter(r["lifetime"] for r in regs)
        L.append(f"- registros explícitos: {len(regs)} ({', '.join(f'{k}: {v}' for k, v in life.most_common())}). Exemplos:")
        for r in regs[:8]: L.append(f"  - `{r['contrato'] or '(sem contrato)'}` → `{r['impl']}` [{r['lifetime']}] — {r['arquivo']}:{r['linha']}")
    injetados = {a["para"] for a in cat["arestas"] if a["tipo"] == "injeta"}
    registrados = {r["contrato"] for r in regs} | {r["impl"] for r in regs}
    tem_scan = bool(scans)
    sem = sorted(x for x in injetados if x.startswith("I") and x not in registrados and not re.match(r"I(Logger|Mediator|Bus|Publish|Configuration|HttpClientFactory|Mapper|Options|ServiceProvider|MemoryCache|DistributedCache|Validator)", x))
    if sem: L.append(f"- injetados sem registro explícito ({len(sem)}): " + ", ".join(f"`{x}`" for x in sem[:10]) + (" — provavelmente por varredura (acima)" if tem_scan else " — **confirme onde são registrados**"))
    L.append("")
    # 4 patterns
    patts = patterns(cat, R, regs, scans, projs)
    L += ["## 4. Patterns presentes (com evidência)"]
    for nome, estado, ev in patts: L.append(f"- **{nome}** — {estado}. {ev}")
    dec_resp = decisoes.get("respostas", {})
    if dec_resp.get("dominio-rico"): L.append(f"- **DDD / domínio** — respondido pelo humano: **{dec_resp['dominio-rico']['valor']}** ({dec_resp['dominio-rico']['quando']})")
    else: L.append("- **DDD / domínio rico × anêmico** — o grafo não decide isso (forma, não intenção). Pergunta aberta na seção 7.")
    L.append("")
    # 5 receitas
    L += ["## 5. Receitas por papel — \"para criar um novo X aqui\"", ""]
    ordem = ["endpoint", "handler-comando", "handler-query", "handler-evento", "consumer", "job", "repositorio", "cliente-http", "servico", "angular-service", "angular-component"]
    for papel in ordem:
        membros = R.get(papel, [])
        if not membros: continue
        ex, como = escolher_exemplar(membros, anot, saude, decisoes, papel)
        pastas, sufixos, nss = convencoes(membros)
        tecs_papel = sorted({t for m in membros for t in m.get("tecs", [])})
        L.append(f"### {papel} ({len(membros)} no repo)" + (f" · tecnologias: {', '.join(tecs_papel)}" if tecs_papel else ""))
        if ex is None:
            L.append(f"- **receita bloqueada:** {como}")
            L.append(f"- decisão preservada: escolha explicitamente outro exemplar com `python .harness/arquitetura.py --canonico {papel} <símbolo>`")
            L.append("")
            continue
        if len(tecs_papel) > 1:
            pref = dec_resp.get(f"tec-{papel}")
            L.append(f"- **mais de uma tecnologia aqui.** " + (f"Preferida para coisas novas (humano): **{pref['valor']}**." if pref else "Nenhuma preferência registrada — pergunta aberta na seção 7.") + " Receita por tecnologia:")
            for t in tecs_papel:
                mm = [m for m in membros if t in m.get("tecs", [])]
                melhor, _ = escolher_exemplar(mm, anot, saude, decisoes, f"{papel}:{t}")
                L.append(f"  - **{t}** ({len(mm)}): exemplar `{melhor['id']}` — {melhor['arquivo']}:{melhor['linha']}")
        L.append(f"- exemplar: `{ex['id']}` — {ex['arquivo']}:{ex['linha']} · {como}")
        if ex["id"] in anot: L.append(f"  faz: {anot[ex['id']]}")
        L.append(f"- pasta: {', '.join(f'`{p}/` ({c})' for p, c in pastas)} · sufixo: {', '.join(f'`{s}` ({c})' for s, c in sufixos)} · namespace: {', '.join(f'`{n}`' for n, _ in nss[:1])}")
        if impl_de.get(ex["id"]): L.append(f"- implementa: {', '.join(f'`{i}`' for i in impl_de[ex['id']])}")
        rg = [r for r in regs if ex.get("lang") == "cs" and (r["impl"] == ex["id"].split(".")[-1] or r["contrato"] in impl_de.get(ex["id"], []))]
        if rg: L.append(f"- registrado em: " + ", ".join(f"{r['arquivo']}:{r['linha']} [{r['lifetime']}]" for r in rg))
        elif ex.get("registros"): L.append("- registrado em: " + ", ".join(f"{r['arquivo']}:{r['linha']} ({r['escopo']})" for r in ex["registros"]))
        elif tem_scan and papel in ("handler-comando", "handler-query", "servico"): L.append("- registro: por varredura (ver seção 3) — não precisa registrar à mão")
        elif papel not in ("endpoint", "angular-service", "angular-component"): L.append("- registro: **não achei** — confirme antes de criar um novo")
        sk = esqueleto(raiz, ex)
        if sk:
            L.append("- esqueleto (assinaturas do exemplar):"); L.append("  ```"); L += [f"  {s}" for s in sk[:18]]; L.append("  ```")
        # checklist
        chk = [f"crie em `{pastas[0][0]}/` com sufixo `{sufixos[0][0]}`" if pastas and sufixos[0][0] != "(sem sufixo)" else f"crie em `{pastas[0][0] if pastas else '?'}/`"]
        if impl_de.get(ex["id"]): chk.append(f"implemente `{impl_de[ex['id']][0]}` (e crie a interface ao lado, se for contrato novo)")
        if papel in ("handler-comando", "handler-query"):
            chk.append("crie o request (Command/Query) no mesmo lugar dos existentes; o handler implementa `IRequestHandler<Request, Resposta>`")
            chk.append("chame por `_mediator.Send(new SeuComando(...))` a partir do endpoint — o parser liga os dois pelo tipo")
        if rg: chk.append(f"registre como o exemplar: {rg[0]['arquivo']}:{rg[0]['linha']} [{rg[0]['lifetime']}]")
        elif tem_scan and papel in ("handler-comando", "handler-query", "servico", "repositorio"): chk.append("registro por varredura: nada a fazer, mas confirme rodando")
        if papel == "endpoint": chk.append("atributo de rota e verbo iguais aos vizinhos do mesmo controller; DTO de entrada/saída no mesmo padrão")
        if papel == "consumer": chk.append("tópico/fila como literal (o parser lê) — nunca só em config")
        if papel == "job": chk.append("registre com `AddHostedService<>` (ou o que o exemplar usa) senão fica NÃO REGISTRADO")
        chk.append(f"nomes em **{lang}** conforme seção 1; depois `/topo` e anotação")
        L.append("- para criar um novo: " + " → ".join(chk))
        L.append("")
    # 6 intenção → receita
    L += ["## 6. Quando não existe: intenção da task → receita"]
    for txt, p1, p2 in INTENCOES:
        alvo = [p for p in (p1, p2) if p and R.get(p)]
        L.append(f"- {txt} → " + (", ".join(f"receita **{p}**" for p in alvo) if alvo else f"não há exemplar de `{p1}` neste repo — **pergunte antes de inventar o padrão**; olhe os outros repos (`--federar`)"))
    # 7 perguntas
    Q = perguntas(cat, R, patts, fora, dec_resp, projs)
    abertas = [q for q in Q if not q["resposta"] or q["obsoleta"]]
    L += ["", f"## 7. Perguntas que só uma pessoa responde ({len(abertas)} em aberto de {len(Q)})", "",
          "Responda no chat com `/arquitetura` ou grave direto: `python .harness/arquitetura.py --responder <chave> \"<valor>\"`.",
          "Resposta gravada não é perguntada de novo — volta a aparecer se a evidência mudar, ou quando você rodar `/arquitetura` para revisar.", ""]
    for q in Q:
        if q["resposta"] and not q["obsoleta"]:
            L.append(f"- ✔ `{q['chave']}` — **{q['resposta']}** ({q['quando']})")
        else:
            L.append(f"- ❓ `{q['chave']}` — {q['pergunta']}" + (" · **evidência mudou desde a resposta anterior, reconfirme**" if q["obsoleta"] else ""))
            L.append(f"  opções: {' | '.join(q['opcoes'])} · evidência: {q['evidencia'][:160]}")
    L += ["", "## Decisões humanas", ""]
    if decisoes.get("canonicos"):
        for papel, d in decisoes["canonicos"].items():
            atual = next((m for m in R.get(papel, []) if m["id"] == d["id"]), None)
            if atual is None:
                estado = "REMOVIDO — escolha humana necessária"
            elif atual["hash"] != d["hash"]:
                estado = "STALE — corpo mudou; reconfirme"
            else:
                estado = "OK"
            L.append(f"- {papel}: `{d['id']}` fixado em {d['quando']} por {d.get('quem', '?')} — **{estado}**")
    else: L.append("- nenhuma. Fixe exemplares com `python .harness/arquitetura.py --canonico <papel> <símbolo>` ou via `/arquitetura`.")
    return "\n".join(L) + "\n"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--canonico", nargs=2, metavar=("PAPEL", "SIMBOLO"))
    ap.add_argument("--quem", default="humano")
    ap.add_argument("--papeis", action="store_true")
    ap.add_argument("--responder", nargs=2, metavar=("CHAVE", "VALOR"))
    a = ap.parse_args()
    raiz = AQUI.parent
    cat = json.loads((AQUI / "catalogo.json").read_text(encoding="utf-8")) if (AQUI / "catalogo.json").exists() else None
    if not cat: print("sem catalogo.json — rode python .harness/extrair.py antes"); sys.exit(1)
    anot = extrair.anotacoes_por_simbolo(AQUI / "anotacoes.md")
    saude = json.loads((AQUI / "saude.json").read_text(encoding="utf-8")) if (AQUI / "saude.json").exists() else {}
    pd = AQUI / "decisoes-arquitetura.json"
    decisoes = json.loads(pd.read_text(encoding="utf-8")) if pd.exists() else {"canonicos": {}}
    projs, roots, regs, scans, dbctx = scan_projetos(raiz)
    R, impl_de = papeis(cat, regs)
    fora = tecnologias(raiz, cat, R)
    decisoes.setdefault("respostas", {})
    if a.papeis:
        for p, ms in R.items(): print(f"{p}: {len(ms)}  ex.: {', '.join(m['id'].split('.')[-1] for m in ms[:5])}")
        return
    if a.responder:
        chave, valor = a.responder
        patts_tmp = patterns(cat, R, regs, scans, projs)
        validas = {q["chave"] for q in perguntas(cat, R, patts_tmp, fora, decisoes["respostas"], projs)}
        if chave not in validas:
            print(f"chave '{chave}' não é uma pergunta aberta. Válidas: {', '.join(sorted(validas))}"); sys.exit(2)
        ev = next(q["evidencia"] for q in perguntas(cat, R, patts_tmp, fora, decisoes["respostas"], projs) if q["chave"] == chave)
        decisoes["respostas"][chave] = {"valor": valor, "quando": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "quem": a.quem, "ev": ev}
        pd.write_text(json.dumps(decisoes, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{chave} = {valor} — gravado")

    if a.canonico:
        papel, sym = a.canonico
        m = next((x for x in R.get(papel, []) if x["id"] == sym or x["id"].endswith("." + sym)), None)
        if not m: print(f"'{sym}' não é membro do papel '{papel}'. Papéis: {', '.join(k for k in R if R[k])}"); sys.exit(2)
        decisoes["canonicos"][papel] = {"id": m["id"], "hash": m["hash"], "quando": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "quem": a.quem}
        pd.write_text(json.dumps(decisoes, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"canônico de {papel}: {m['id']} (hash {m['hash']}) — gravado em decisoes-arquitetura.json")
    quando = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    md = render(cat, raiz, R, impl_de, regs, roots, scans, projs, dbctx, anot, saude, decisoes, quando, fora)
    (AQUI / "arquitetura.md").write_text(md, encoding="utf-8")
    ab = sum(1 for q in perguntas(cat, R, patterns(cat, R, regs, scans, projs), fora, decisoes["respostas"], projs) if not q["resposta"] or q["obsoleta"])
    print(f"arquitetura.md: {sum(1 for k in R if R[k])} papéis, {len(regs)} registros DI, {len(projs)} projetos, {ab} perguntas em aberto → {AQUI / 'arquitetura.md'}")

if __name__ == "__main__":
    main()
