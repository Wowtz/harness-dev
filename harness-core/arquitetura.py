#!/usr/bin/env python3
"""
arquitetura.py — "como se faz AQUI": receitas geradas do código real, por papel. Arquivo único, ao lado de extrair.py.

  python .harness/arquitetura.py                # gera .harness/arquitetura.md
  python .harness/arquitetura.py --canonico handler-comando Laqus.App.Handlers.CriarOrdemHandler
                                                # decisão HUMANA: fixa o exemplar de um papel (grava em decisoes-arquitetura.json)
  python .harness/arquitetura.py --papeis       # lista os papéis reconhecidos e quantos membros cada um tem
  python .harness/arquitetura.py --regra sem-service-locator --detector service-locator \
      --titulo "Nada de service locator" --conserto "receba a interface no construtor" --quem Walter
                                                # decisão HUMANA: regra de arquitetura medida pelo validar_entrega.py
                                                # (--nao-piora: arquivo existente tocado só não pode aumentar as ocorrências)
  python .harness/arquitetura.py --regras-recomendadas --quem Walter
                                                # registra regras-recomendadas.json (regime não piora; nunca sobrescreve)
  python .harness/arquitetura.py --desativar-regra <id> --quem <nome>
  python .harness/arquitetura.py --regras       # lista as regras registradas e os detectores que existem
  python .harness/arquitetura.py --contrato Handler --quem Walter [--bases "IRequestHandler<,>|I{Nome}"] [--sealed sim] [--record sim]
                                                # decisão HUMANA: ratifica o contrato de um papel (proposto na seção 9)

O que sai em arquitetura.md (GERADO — não editar):
  0. Identidade e plataforma: unidades implantáveis, linguagens, o C# de cada projeto (TFM → versão padrão, ou LangVersion),
     LangVersion latest/preview ou acima do TFM, e as versões dos pacotes que decidem que recurso se pode usar
  1. Idioma dos identificadores (pt / en / misto) com contagem e exemplos — "métodos ficam em português"
  2. Projetos e camadas (.csproj → ProjectReference): quem referencia quem
  3. Composição/DI: onde se registra (composition root), interface → implementação, lifetime, o que é injetado sem registro
  4. Patterns presentes, com a evidência de cada um (MediatR, CQRS por nome, Repository, Event-driven, Jobs). Sem evidência = "não encontrado no que o extrator lê"
  5. RECEITAS por papel: endpoint, handler de comando, handler de query, consumer, job, repositório, cliente HTTP, serviço, Angular service/component.
     Cada receita = exemplar real (arquivo:linha) + esqueleto em nível de assinatura (sem corpo) + pasta/sufixo/nomes + onde registra + checklist "para criar um novo".
  6. Quando NÃO existe: intenção da task → receita que encaixa.

  8. Regras de arquitetura decididas pelo humano (decisoes-arquitetura.json → regras), com o conserto de cada uma.
  9. Contratos por papel: a convenção dominante de cada sufixo (bases, sealed, record), proposta para ratificar.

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
    import planejar_mapeamento as planejador
except Exception as e:
    print(f"precisa de extrair.py e planejar_mapeamento.py na mesma pasta: {e}"); sys.exit(1)

# ---------------------------------------------------------------- idioma
PT = set("obter criar atualizar remover excluir buscar listar cadastrar consultar processar validar calcular liquidar registrar enviar receber gerar salvar carregar incluir alterar apagar pesquisar confirmar cancelar aprovar rejeitar emitir baixar subir ordem pedido posicao ativo investidor cliente conta usuario data valor quantidade preco taxa saldo movimento lancamento titulo carteira custodia liquidacao cotacao boleto pagamento recebimento nota fatura contrato empresa pessoa juridica fisica endereco documento arquivo relatorio resumo detalhe lista item codigo nome descricao tipo status situacao ativo inativo erro sucesso mensagem evento fila topico servico repositorio manipulador comando consulta requisicao resposta".split())
EN = set("get create update delete remove find list register query process validate calculate settle send receive generate save load include change search confirm cancel approve reject issue order position asset investor customer account user date value amount price rate balance movement entry title portfolio custody settlement quote invoice payment receipt note contract company person address document file report summary detail item code name description type status active inactive error success message event queue topic service repository handler command request response add set fetch build make run execute start stop try check has is can should".split())
FRAMEWORK = set("async task result dto controller base http get post put patch api model view id guid string int bool list ienumerable icollection cancellation token ct sender mediator bus consumer job worker background service hosted request handler query command notification event pipeline behavior middleware filter attribute exception options config configuration logger factory client json xml sql db context entity migration".split())


def eh_metodo_cs(no):
    return no.get("lang") == "cs" and no.get("kind") in (
        "metodo", "endpoint", "construtor", "indexer",
    )


def nome_no(no):
    if eh_metodo_cs(no):
        return no["nome"]
    return no.get("nome") or no.get("id", "").split(".")[-1]


def dono_no(no):
    if eh_metodo_cs(no):
        return no["dono"]
    if "dono" in no:
        return no.get("dono") or ""
    ident = no.get("id", "")
    return ident.rsplit(".", 1)[0] if "." in ident else ""


def id_base_no(no):
    if eh_metodo_cs(no):
        return no["id_base"]
    return no.get("id_base") or no.get("id", "")


def pertence_ao_dono(no, dono):
    return dono_no(no) == dono


def tokens(nome: str):
    n = nome
    n = re.sub(r"^I(?=[A-Z])", "", n)
    parts = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", n)
    return [p.lower() for p in parts if len(p) > 2]

def idioma(nos):
    c = Counter(); ex = defaultdict(list)
    for n in nos:
        if n["kind"] in ("contrato", "interface"): continue
        nome = nome_no(n)
        for t in tokens(nome):
            if t in FRAMEWORK: continue
            if t in PT: c["pt"] += 1; len(ex["pt"]) < 6 and ex["pt"].append(f"`{nome}`")
            elif t in EN: c["en"] += 1; len(ex["en"]) < 6 and ex["en"].append(f"`{nome}`")
    tot = c["pt"] + c["en"]
    if tot < 8: return "unknown", c, ex
    r = c["pt"] / tot
    return ("pt" if r >= 0.7 else "en" if r <= 0.3 else "misto"), c, ex

# ---------------------------------------------------------------- csproj / DI (scan direto, sem executar nada)
RE_DI = re.compile(r"\.Add(Scoped|Transient|Singleton)\s*(?:<\s*([\w.]+)\s*(?:,\s*([\w.]+))?\s*>|\(\s*typeof\s*\(\s*([\w.<>]+)\s*\)\s*,\s*typeof\s*\(\s*([\w.<>]+)\s*\))")
RE_SCAN = re.compile(r"\.(AddMediatR|AddValidatorsFromAssembly|AddAutoMapper|Scan\(|RegisterAssemblyTypes|AddHttpClient\s*<\s*([\w.]+)|AddHostedService\s*<\s*([\w.]+)|AddDbContext\s*<\s*([\w.]+))")

# C# padrão de cada TFM (Microsoft, "Configure C# language version"): mudar o TFM muda o C#; versão acima da do TFM
# "não é suportada" e `latest` muda de máquina para máquina.
CSHARP_DO_TFM = (("net11", "15"), ("net10", "14"), ("net9", "13"), ("net8", "12"), ("net7", "11"), ("net6", "10"),
                 ("net5", "9"), ("netcoreapp3", "8"), ("netstandard2.1", "8"), ("netstandard", "7.3"), ("netcoreapp", "7.3"),
                 ("net4", "7.3"), ("net3", "7.3"), ("net2", "7.3"))
PACOTES_DE_PLATAFORMA = (("EF Core", r"Microsoft\.EntityFrameworkCore(\.\w+)*$|Npgsql\.EntityFrameworkCore\.PostgreSQL$|"
                                     r"Pomelo\.EntityFrameworkCore\.MySql$"),
                         ("MassTransit", r"MassTransit$|MassTransit\.\w+"), ("MediatR", r"MediatR$"),
                         ("Hangfire", r"Hangfire(\.\w+)*$"), ("Quartz", r"Quartz(\.\w+)*$"), ("Wolverine", r"WolverineFx(\.\w+)*$"),
                         ("NServiceBus", r"NServiceBus(\.\w+)*$"), ("FluentValidation", r"FluentValidation(\.\w+)*$"),
                         ("AutoMapper", r"AutoMapper(\.\w+)*$"), ("Polly", r"Polly(\.\w+)*$|Microsoft\.Extensions\.Http\.Resilience$"),
                         ("HybridCache", r"Microsoft\.Extensions\.Caching\.Hybrid$"), ("Newtonsoft.Json", r"Newtonsoft\.Json$"),
                         ("Dapper", r"Dapper$"), ("OpenTelemetry", r"OpenTelemetry(\.\w+)*$"),
                         ("Redis", r"StackExchange\.Redis$|Microsoft\.Extensions\.Caching\.StackExchangeRedis$|"
                                   r"Microsoft\.AspNetCore\.OutputCaching\.StackExchangeRedis$"))
# Propriedades que ligam o analisador de AOT/trimming no build (Microsoft, "Introduction to AOT warnings" e "Prepare
# .NET libraries for trimming"): com qualquer uma em true, aviso IL2xxx/IL3xxx aponta onde o binário publicado pode quebrar.
PROPRIEDADES_AOT = ("PublishAot", "IsAotCompatible", "PublishTrimmed", "IsTrimmable", "EnableAotAnalyzer", "EnableTrimAnalyzer")
RE_PROJETO_DE_TESTE = re.compile(r"(Tests?|Specs?)$")
RE_PACOTE_DE_TESTE = re.compile(r"Microsoft\.NET\.Test\.Sdk$|xunit(\.v3)?$|NUnit$|MSTest(\.\w+)*$|TUnit$", re.I)
# Licença que muda a partir de uma versão maior (verificada no .nuspec/LICENSE.md publicado no nuget.org).
LICENCA_A_PARTIR = {"MediatR": (13, "RPL-1.5 ou comercial"), "AutoMapper": (15, "RPL-1.5 ou comercial"),
                    "MassTransit": (9, "comercial")}


def _maior(versao: str) -> int:
    m = re.match(r"\[?\s*(\d+)", versao or "")
    return int(m.group(1)) if m else 0


def _propriedade(txt: str, nome: str) -> str:
    m = re.search(rf"<{nome}(?:\s[^>]*)?>\s*([^<]*?)\s*</{nome}>", txt)
    return m.group(1) if m else ""


def _props_herdadas(p: Path, raiz: Path) -> str:
    """Texto do Directory.Build.props e do Directory.Packages.props mais próximos acima do .csproj (o MSBuild importa
    os dois sozinho; há repositório que declara o TFM no segundo)."""
    textos = []
    for nome in ("Directory.Build.props", "Directory.Packages.props"):
        for pasta in [p.parent, *p.parent.parents]:
            alvo = pasta / nome
            if alvo.is_file():
                textos.append(alvo.read_text(encoding="utf-8", errors="replace"))
                break
            if pasta == raiz:
                break
    return "\n".join(textos)


def _resolver(valor: str, *textos: str) -> str:
    """`$(Propriedade)` simples trocado pelo valor declarado no .csproj ou nos props (um nível)."""
    def troca(m):
        return next((v for texto in textos if (v := _propriedade(texto, m.group(1))) and "$(" not in v), m.group(0))
    return re.sub(r"\$\((\w+)\)", troca, valor or "")


def _versoes_centrais(raiz: Path) -> dict[str, str]:
    """Directory.Packages*.props (gestão central de pacotes, com os importados por TFM): {pacote: versão}."""
    versoes = {}
    for alvo in sorted(raiz.rglob("Directory.Packages*.props")):
        if any(x in alvo.parts for x in ("bin", "obj", "node_modules", ".git", ".harness")):
            continue
        texto = alvo.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r'<PackageVersion\s+Include="([^"]+)"\s+Version="([^"]+)"', texto):
            versoes.setdefault(m.group(1), m.group(2))
    return versoes


def csharp_padrao(tfm: str) -> str:
    tfm = tfm.strip().lower()
    return next((versao for prefixo, versao in CSHARP_DO_TFM if tfm.startswith(prefixo)), "?")


def plataforma_do_projeto(txt: str, herdado: str) -> dict:
    """TFM(s), LangVersion, Nullable e o C# que o compilador aceita (o .csproj manda sobre o Directory.Build.props)."""
    valor = lambda nome: _resolver(_propriedade(txt, nome) or _propriedade(herdado, nome), txt, herdado)
    tfms = [x for x in re.split(r"[;\s]+", valor("TargetFrameworks") or valor("TargetFramework")) if x]
    lang = valor("LangVersion")
    padroes = sorted({csharp_padrao(x) for x in tfms if "$(" not in x}, key=lambda v: [int(n) for n in v.split(".")] if v != "?" else [0])
    menor = padroes[0] if padroes else "?"
    return {"tfms": tfms, "langversion": lang, "nullable": valor("Nullable"),
            "csharp": lang if re.fullmatch(r"\d+(\.\d+)?", lang or "") else menor,
            "csharp_origem": "LangVersion" if re.fullmatch(r"\d+(\.\d+)?", lang or "") else "padrão do TFM",
            "aot": [nome for nome in PROPRIEDADES_AOT if valor(nome).lower() == "true"],
            "invariante": valor("InvariantGlobalization").lower() == "true",
            "json_reflexao": valor("JsonSerializerIsReflectionEnabledByDefault").lower()}


def scan_projetos(raiz: Path):
    projs, roots, regs, scans, dbctx = [], [], [], [], []
    ign = {"bin", "obj", "node_modules", ".git", ".harness", "dist", "packages"}
    centrais = _versoes_centrais(raiz)
    for p in raiz.rglob("*"):
        if any(x in p.parts for x in ign) or not p.is_file(): continue
        rel = str(p.relative_to(raiz)).replace("\\", "/")
        if p.suffix == ".csproj":
            txt = p.read_text(encoding="utf-8", errors="replace")
            refs = [Path(r.replace("\\", "/")).stem for r in re.findall(r'ProjectReference\s+Include="([^"]+)"', txt)]
            pk = re.findall(r'PackageReference\s+Include="([^"]+)"', txt)
            versoes = {m.group(1): m.group(2) for m in re.finditer(
                r'PackageReference\s+Include="([^"]+)"\s+Version="([^"]+)"', txt)}
            versoes.update({m.group(1): m.group(2) for m in re.finditer(
                r'PackageReference\s+Include="([^"]+)"\s*>\s*<Version>\s*([^<]+?)\s*</Version>', txt)})
            for pacote in pk:
                if pacote not in versoes and pacote in centrais:
                    versoes[pacote] = centrais[pacote]
            herdado = _props_herdadas(p, raiz)
            versoes = {pacote: _resolver(v, txt, herdado) for pacote, v in versoes.items()}
            projs.append({"nome": p.stem, "arquivo": rel, "referencia": refs, "pacotes": pk, "versoes": versoes,
                          "plataforma": plataforma_do_projeto(txt, herdado),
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
    # Handlers que tratam a mensagem por herança de uma base do framework interno
    # (ApplicationQueryCommandBase<TCommand,…>) e não por IRequestHandler<> explícito.
    trata_por_base = set()
    for a in cat["arestas"]:
        if a["tipo"] == "trata":
            trata[a["de"]].append(a["para"])
            if a.get("origem") in ("base-generica", "padrao"):
                trata_por_base.add(a["de"])
    injeta_http = {a["de"] for a in cat["arestas"] if a["tipo"] == "injeta" and re.search(r"HttpClient|IHttpClientFactory", a["para"])}
    impl_de = defaultdict(list)
    for a in cat["arestas"]:
        if a["tipo"] == "herda" and a["para"].startswith("I") and a["para"][1:2].isupper(): impl_de[a["de"]].append(a["para"])
    herda = defaultdict(list)
    for a in cat["arestas"]:
        if a["tipo"] == "herda": herda[a["de"]].append(a["para"])
    literais = {n["id"]: n.get("literais", []) for n in cat["nos"]}
    # pertence_ao_dono é igualdade exata de dono: indexa uma vez em vez de
    # varrer todos os nós para cada símbolo consultado.
    membros_por_dono = defaultdict(list)
    for m in cat["nos"]:
        membros_por_dono[dono_no(m)].append(m)
    cache_bases = {}
    def bases_de(sym):
        bases = cache_bases.get(sym)
        if bases is None:
            bases = herda.get(sym, []) + [
                b for m in membros_por_dono.get(sym, ())
                for b in herda.get(m["id"], [])
            ]
            cache_bases[sym] = bases
        return bases
    R = defaultdict(list)
    for n in cat["nos"]:
        k, sym, nome = n["kind"], n["id"], nome_no(n)
        if n.get("inline"): continue
        if n.get("lang") == "ts":
            if k == "servico": R["angular-service"].append(n)
            elif k == "component": R["angular-component"].append(n)
            continue
        declaracao = n.get("tipo_declaracao_cs")
        if k == "endpoint": R["endpoint"].append(n)
        elif k == "controller": R["controller"].append(n)
        # Papéis sem porta, que a folha do /reuso-granular cria e não tinham receita (CL-617): enumeração, mapeador
        # e função pura (classe estática). Classificados antes do `servico`, que lhes dava a forma errada.
        elif declaracao == "enum_declaration": R["enum"].append(n)
        elif declaracao in ("class_declaration", "record_declaration") and re.search(
                r"(Mapper|Mapeador|Mapping|Profile|Converter|Conversor|Assembler)$", nome): R["mapper"].append(n)
        elif declaracao == "class_declaration" and "static" in (n.get("modifiers") or []) and not re.search(
                r"DependencyInjection|ServiceCollection|Registro|Module|Startup|Program", nome): R["funcao-pura"].append(n)
        elif sym in trata and (sym in trata_por_base or any(
                b.startswith("IRequestHandler") or b.startswith("IStreamRequestHandler") for b in bases_de(sym))):
            req = trata[sym][0]
            R["handler-query" if re.search(r"Query|Consulta|Busca|Listar|Obter", req) else "handler-comando"].append(n)
        elif any(b.startswith("INotificationHandler") for b in bases_de(sym)): R["handler-evento"].append(n)
        elif any(re.match(r"I(Consumer|HandleMessages|MessageHandler)|Consumer$|Listener$", b) for b in bases_de(sym)) or (k == "mensageria" and (literais.get(sym) or any(literais.get(m["id"]) for m in membros_por_dono.get(sym, ())))):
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

RE_PASTA_COMPARTILHADA = re.compile(
    r"(^|/)(library|libs?|shared|common|framework|vendor|third[-_]?party|packages|node_modules)(/|$)", re.I)


LIMITE_EXEMPLARES_VERIFICADOS = 40


def violador_de_regras(raiz: Path):
    """`viola(membro)` → ids das regras de arquitetura e contratos ativos que o arquivo do membro descumpre hoje.

    None quando não há regra ativa (ou regras_codigo.py não veio com o núcleo): aí todo candidato serve."""
    try:
        import regras_codigo
    except ImportError:
        return None
    ativas = regras_codigo.regras(AQUI)
    if not ativas:
        return None
    try:
        config = json.loads((AQUI / "validacao.json").read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        config = {}
    cfg, tipos, cache = regras_codigo.config_regras(config, raiz), regras_codigo.tipos_do_catalogo(AQUI), {}

    def viola(membro) -> list[str]:
        rel = membro.get("arquivo") or ""
        if rel not in cache:
            try:
                texto = (raiz / rel).read_text(encoding="utf-8-sig", errors="replace")
                cache[rel] = sorted(regras_codigo.violacoes(texto, rel, ativas, cfg, tipos))
            except (OSError, ValueError):
                cache[rel] = []
        return cache[rel]
    return viola


def escolher_exemplar(membros, anot, saude, decisoes, papel, viola=None):
    dec = decisoes.get("canonicos", {}).get(papel)
    ids = {m["id"]: m for m in membros}
    if dec:
        escolhido = ids.get(dec["id"])
        if escolhido is None:
            return None, f"canônico REMOVIDO — `{dec['id']}` não está mais neste papel; escolha humana necessária"
        violadas = viola(escolhido) if viola else []
        aviso = (f" — ATENÇÃO: hoje viola {', '.join(violadas)}; copie só a forma de registro e de pasta, e reforme o resto"
                 if violadas else "")
        if escolhido["hash"] == dec["hash"]:
            return escolhido, "canônico (decisão humana)" + aviso
        return escolhido, "canônico STALE — corpo mudou desde a decisão; reconfirme com --canonico" + aviso
    def score(m):
        s = 0
        if m["id"] in anot: s += 3
        if m.get("registros") or m.get("transversal") is None: s += 1
        if m.get("nao_registrado"): s -= 3
        sd = saude.get("simbolos", {}).get(m["id"]) or saude.get("portas", {}).get(m["id"])
        if sd and (sd.get("bugfixes", 0) >= 2 or sd.get("saude") == "alto"): s -= 2
        t = m.get("tam", 0); s += 1 if 300 <= t <= 4000 else 0
        # Exemplar é o que se copia ao criar código NESTE serviço. Biblioteca
        # compartilhada segue outras convenções; e o desempate por id em ordem
        # alfabética fazia `Cadastro.Lib…` ganhar de `GestorDocumentos…`.
        if RE_PASTA_COMPARTILHADA.search((m.get("arquivo") or "").replace("\\", "/")): s -= 4
        return (-s, m["id"])
    ordenados = sorted(membros, key=score)
    base = "heurística (anotado, registrado, sem bugfix recente, tamanho médio) — fixe com --canonico"
    if viola:
        descartados = []
        for m in ordenados[:LIMITE_EXEMPLARES_VERIFICADOS]:
            violadas = viola(m)
            if not violadas:
                return m, base + (f"; {len(descartados)} candidato(s) mais bem pontuado(s) descartado(s) por violar regra ou "
                                  f"contrato ativo ({', '.join(sorted({r for _, rs in descartados for r in rs}))})"
                                  if descartados else "")
            descartados.append((m, violadas))
        if descartados:
            return ordenados[0], (base + f" — ATENÇÃO: nenhum dos {len(descartados)} melhores candidatos cumpre as regras e "
                                         f"contratos ativos ({', '.join(descartados[0][1])}); reforme antes de copiar a forma")
    return ordenados[0], base

def convencoes(membros, exemplar=None):
    """Pasta e namespace dominantes; no empate vence o do exemplar (sem isso, a ordem de inserção punha
    `templates/` à frente da pasta onde o código vivo mora)."""
    def primeiro(contagem, preferido):
        return sorted(contagem.items(), key=lambda par: (-par[1], par[0] != preferido))[:2]
    pastas = Counter("/".join(m["arquivo"].split("/")[:-1]) for m in membros)
    sufixos = Counter()
    for m in membros:
        n = nome_no(m)
        mm = re.search(r"(Controller|Handler|Service|Servico|Repository|Repositorio|Consumer|Job|Worker|Client|Cliente|Command|Query|Comando|Consulta)$", n)
        sufixos[mm.group(1) if mm else "(sem sufixo)"] += 1
    ns = Counter(dono_no(m) for m in membros)
    pasta_ex = "/".join(exemplar["arquivo"].split("/")[:-1]) if exemplar else None
    ns_ex = dono_no(exemplar) if exemplar else None
    return primeiro(pastas, pasta_ex), sufixos.most_common(2), primeiro(ns, ns_ex)


def resolver_canonico(membros, referencia):
    """Resolve ID exato primeiro; atalhos só valem quando identificam um membro único."""
    exato = next((m for m in membros if m["id"] == referencia), None)
    if exato is not None:
        return exato, []
    candidatos = {
        m["id"]: m for m in membros
        if id_base_no(m) == referencia or nome_no(m) == referencia
    }
    if len(candidatos) == 1:
        return next(iter(candidatos.values())), []
    return None, sorted(candidatos)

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
    if R["job"]: P.append(("Jobs/Workers", "presente", f"{len(R['job'])} ({', '.join(nome_no(j) for j in R['job'][:4])}); registro em " + (", ".join(f"{s['arquivo']}:{s['linha']}" for s in scans if s["o_que"] == "AddHostedService") or "ver transversais.md")))
    nomes = {p["nome"].lower() for p in projs}
    camadas = [c for c in ("domain", "dominio", "application", "aplicacao", "infrastructure", "infra", "api", "web") if any(c in n for n in nomes)]
    if len(camadas) >= 3: P.append(("Camadas (Clean/Onion-like)", "sinais parciais", f"projetos nomeados por camada: {', '.join(camadas)}. Direção de dependência na seção 2 — nome de projeto sozinho não prova a regra de dependência"))
    if not P: P.append(("(nenhum)", "não encontrado", "no que o extrator lê. Não significa ausência."))
    return P

def plataforma(projs) -> list[str]:
    """Linhas da seção 0: o C# que cada grupo de projetos compila, o que pede atenção no LangVersion e as versões dos
    pacotes que decidem o que se pode usar (EF Core 10 traz filtro nomeado e LeftJoin; o 8 não)."""
    if not projs:
        return []
    grupos = defaultdict(list)
    for p in projs:
        info = p.get("plataforma") or {}
        chave = (", ".join(info.get("tfms") or ["TFM não declarado"]), info.get("csharp", "?"), info.get("csharp_origem", ""))
        grupos[chave].append(p["nome"])
    L = ["- plataforma (use recurso de linguagem e de biblioteca só até a versão do projeto — §12.1 da referência):"]
    for (tfms, csharp, origem), nomes in sorted(grupos.items(), key=lambda kv: -len(kv[1])):
        L.append(f"  - `{tfms}` → **C# {csharp}** ({origem}) em {len(nomes)} projeto(s): "
                 + ", ".join(f"`{n}`" for n in sorted(nomes)[:6]) + (" …" if len(nomes) > 6 else ""))
    soltas, acima = defaultdict(list), []
    for p in projs:
        lang = ((p.get("plataforma") or {}).get("langversion") or "").lower()
        if lang in ("latest", "preview", "latestmajor", "default"):
            soltas[lang].append(p["nome"])
        elif re.fullmatch(r"\d+(\.\d+)?", lang):
            padroes = [csharp_padrao(x) for x in (p.get("plataforma") or {}).get("tfms") or []]
            if padroes and all(v != "?" for v in padroes) and float(lang) > min(float(v) for v in padroes):
                acima.append(f"`{p['nome']}` ({lang})")
    for lang, nomes in soltas.items():
        L.append(f"  - `LangVersion` = `{lang}` em {len(nomes)} projeto(s) ({', '.join(f'`{n}`' for n in sorted(nomes)[:4])}"
                 f"{' …' if len(nomes) > 4 else ''}): a Microsoft desaconselha — `latest` muda de máquina para máquina e "
                 "`preview` liga recurso sem suporte; o C# acima é o do TFM, e fixar o número é decisão do time")
    if acima:
        L.append(f"  - `LangVersion` acima do C# do TFM em {', '.join(acima[:4])}: \"não é suportado\" (Microsoft) — "
                 "recurso que depende do runtime pode compilar e falhar")
    achados, licencas = [], []
    for rotulo, padrao in PACOTES_DE_PLATAFORMA:
        versoes = sorted({v for p in projs for nome, v in (p.get("versoes") or {}).items() if re.match(padrao, nome)})
        if versoes:
            achados.append(f"{rotulo} {'/'.join(versoes[:3])}")
        if rotulo in LICENCA_A_PARTIR and any(_maior(v) >= LICENCA_A_PARTIR[rotulo][0] for v in versoes):
            licencas.append(f"{rotulo} {LICENCA_A_PARTIR[rotulo][0]}+ é {LICENCA_A_PARTIR[rotulo][1]}")
    if achados:
        L.append("  - pacotes: " + " · ".join(achados))
    if licencas:
        L.append(f"  - licença: {'; '.join(licencas)} — confirme com o time que há licença; subir, ficar ou trocar é decisão humana")
    return L + _linhas_de_aot(projs)


def _nomes(projs, limite=4) -> str:
    nomes = sorted(p["nome"] for p in projs)
    return ", ".join(f"`{n}`" for n in nomes[:limite]) + (" …" if len(nomes) > limite else "")


def _linhas_de_aot(projs) -> list[str]:
    """AOT/trimming e InvariantGlobalization mudam o que o código pode usar; o teste de integração padrão não enxerga
    a falta da reflexão (o binário nativo falha e o teste passa)."""
    L = []
    aot = [p for p in projs if (p.get("plataforma") or {}).get("aot")]
    if aot:
        ligadas = sorted({nome for p in aot for nome in p["plataforma"]["aot"]}, key=PROPRIEDADES_AOT.index)
        L.append(f"  - AOT/trimming em {_nomes(aot)} ({', '.join(ligadas)}): JSON só por `JsonSerializerContext` registrado, "
                 "sem reflexão nem varredura de assembly em tempo de execução; aviso IL2xxx/IL3xxx em arquivo tocado "
                 "reprova o build no validador — `harness_exemplo api-aot`")
        nomes_aot = {p["nome"] for p in aot}
        testes = [p for p in projs if (RE_PROJETO_DE_TESTE.search(p["nome"])
                                       or any(RE_PACOTE_DE_TESTE.match(x) for x in p.get("pacotes") or []))
                  and nomes_aot & set(p.get("referencia") or [])
                  and (p.get("plataforma") or {}).get("json_reflexao") != "false"]
        if testes:
            L.append(f"  - teste de projeto AOT sem `JsonSerializerIsReflectionEnabledByDefault` = `false` em {_nomes(testes)}: "
                     "o `WebApplicationFactory` roda com reflexão e passa com tipo fora do `JsonSerializerContext`, "
                     "enquanto o binário nativo responde 500 em todos os endpoints (provado) — a chave vai no projeto de teste")
        apps = {p["nome"] for p in aot if {"PublishAot", "PublishTrimmed"} & set(p["plataforma"]["aot"])}
        por_nome, sem_analisador, visitados, pendentes = {p["nome"]: p for p in projs}, [], set(apps), list(apps)
        while pendentes:
            for ref in por_nome.get(pendentes.pop(), {}).get("referencia") or []:
                if ref in visitados or ref not in por_nome:
                    continue
                visitados.add(ref)
                pendentes.append(ref)
                if not (por_nome[ref].get("plataforma") or {}).get("aot"):
                    sem_analisador.append(por_nome[ref])
        if sem_analisador:
            L.append(f"  - biblioteca do app AOT sem `IsAotCompatible` em {_nomes(sem_analisador)}: o analisador não roda nela "
                     "no build, e o aviso só aparece no `dotnet publish` (provado) — ligar a chave é decisão humana")
    invariantes = [p for p in projs if (p.get("plataforma") or {}).get("invariante")]
    if invariantes:
        L.append(f"  - `InvariantGlobalization` em {_nomes(invariantes)}: culturas desligadas — moeda sai `¤1,234.50`, data "
                 "`12/21/2026`, e `new CultureInfo(\"pt-BR\")` lança `CultureNotFoundException` (provado no .NET 10); "
                 "formatar por cultura pede desligar a chave, decisão humana")
    return L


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
            "portas": sum(len(R.get(k, [])) for k in ("endpoint", "consumer")),
            "jobs": len(R.get("job", []))}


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

def _render_topologia_schema2(topologia):
    resumo = Counter(
        (aresta["origem"]["repo"], aresta["destino"]["repo"])
        for aresta in topologia["http"]
    )
    linhas = [
        "# Topologia entre repositórios — GERADO (join por identificador de contrato)",
        "", f"_gerado em {topologia['quando']}_", "",
        "Cada repo afirma só o próprio lado. HTTP casado tem direção; citação de canal de mensageria não tem.",
        "**Afirma presença, não completude.** Chamada sem dono e canal com um lado só continuam perguntas para pessoas.",
        "", "## Repositórios e gerações",
    ]
    for repo in topologia["repos"]:
        geracao = repo.get("geracao") or {}
        linhas.append(
            f"- `{repo['nome']}` · raiz `{repo['raiz']}` · geração "
            f"`{geracao.get('id') or 'ausente'}` · HEAD `{geracao.get('head') or 'ausente'}`"
        )
    linhas += ["", "## Resumo repo → repo (HTTP dirigido)"]
    linhas += [
        f"- `{origem}` → `{destino}`: {total}"
        for (origem, destino), total in sorted(resumo.items())
    ] or ["- nenhuma aresta casada"]
    linhas += ["", "## HTTP entre repos — direção comprovada pela chamada"]
    linhas += [
        f"- `{aresta['origem']['repo']}` → `{aresta['destino']['repo']}` · "
        f"`{aresta['origem']['simbolo']}` → `{aresta['destino']['simbolo']}` "
        f"(`{aresta['contrato']['chamada']}`)"
        for aresta in topologia["http"]
    ] or ["- nenhuma"]
    direcionadas = topologia["mensageria"]["arestas_direcionadas"]
    canais = topologia["mensageria"]["canais"]
    linhas += ["", "## Mensageria — direção comprovada somente por arestas explícitas"]
    linhas += [
        f"- `{aresta['identificador']}` · `{aresta['origem']['repo']}`:"
        f"`{aresta['origem']['simbolo']}` → `{aresta['destino']['repo']}`:"
        f"`{aresta['destino']['simbolo']}`"
        for aresta in direcionadas
    ] or ["- nenhuma aresta publica-em + consome-de comprovada"]
    linhas += ["", "## Mensageria — participação sem direção"]
    linhas += [
        f"- `{canal['identificador']}` · "
        + ", ".join(
            f"`{participante['repo']}`:`{participante['simbolo']}`"
            for participante in canal["participantes"]
        )
        + " · **não prova direção**"
        for canal in canais
    ] or ["- nenhum identificador encontrado"]
    linhas += ["", "## Chamadas HTTP sem dono"]
    linhas += [
        f"- `{chamada['origem']['repo']}` · `{chamada['origem']['simbolo']}` chama "
        f"`{chamada['contrato']['chamada']}` — sem dono em nenhum repo mapeado "
        "(sistema externo? repo faltando?)"
        for chamada in topologia["chamadas_http_sem_dono"]
    ] or ["- nenhuma"]
    return "\n".join(linhas) + "\n"


def carregar_topologia_semantica(
    pasta: Path, raiz: Path, cat, catalogo_bruto=None,
):
    caminho_json = pasta / "topologia-repos.json"
    caminho_md = pasta / "topologia-repos.md"
    existe_json, existe_md = caminho_json.exists(), caminho_md.exists()
    if not existe_json and not existe_md:
        return {"estado": "ausente"}, ""
    if existe_json != existe_md:
        ausente = caminho_md.name if existe_json else caminho_json.name
        return None, f"par topológico incompleto: {ausente} ausente"
    try:
        topologia = json.loads(caminho_json.read_text(encoding="utf-8-sig"))
        markdown = caminho_md.read_text(encoding="utf-8-sig")
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"par topológico ilegível ou inválido: {exc}"
    if not isinstance(topologia, dict) or topologia.get("schema_version") != 2:
        return None, "topologia-repos.json não está no schema 2"
    try:
        repo_local, erro = extrair._repo_topologia_atual(
            topologia, raiz,
            catalogo_bruto if isinstance(catalogo_bruto, dict) else cat,
        )
        if erro:
            raise RuntimeError(erro)
        if repo_local is None:
            raise RuntimeError("repositório local ausente da topologia")

        catalogos = {}
        for repo in topologia.get("repos", []):
            nome = repo["nome"]
            raiz_repo = Path(repo["raiz"]).resolve()
            if extrair._raiz_comparavel(raiz_repo) == extrair._raiz_comparavel(raiz):
                catalogo_repo = cat
            else:
                bruto = json.loads(
                    (raiz_repo / ".harness" / "catalogo.json").read_text(
                        encoding="utf-8-sig"
                    )
                )
                catalogo_repo, _ = planejador.normalizar_catalogo(bruto)
                planejador.validar_geracao_atual(
                    bruto, raiz_repo, f"catálogo federado {nome}",
                )
            geracao_topologia = planejador.validar_metadados_geracao(
                repo.get("geracao"), f"topologia: repo {nome}",
            )
            if geracao_topologia != catalogo_repo["geracao"]:
                raise RuntimeError(
                    f"topologia: repo {nome}: geração diverge do catálogo AST-first atual"
                )
            catalogos[nome] = catalogo_repo

        nos_por_repo = {
            repo: {no["id"]: no for no in catalogo["nos"]}
            for repo, catalogo in catalogos.items()
        }
        arestas_por_repo = {
            repo: {
                (aresta.get("de"), aresta.get("tipo"), aresta.get("para"))
                for aresta in catalogo["arestas"]
            }
            for repo, catalogo in catalogos.items()
        }

        for indice, aresta in enumerate(topologia.get("http", []), 1):
            origem, destino = aresta["origem"], aresta["destino"]
            evidencia = aresta.get("evidencia")
            if evidencia != {
                "tipo": "http", "de": origem["simbolo"],
                "para": aresta.get("contrato", {}).get("chamada"),
            }:
                raise RuntimeError(f"topologia: http[{indice}] sem evidência HTTP exata")
            prova = (evidencia["de"], "http", evidencia["para"])
            if prova not in arestas_por_repo[origem["repo"]]:
                raise RuntimeError(f"topologia: http[{indice}] não existe no catálogo de origem")
            contrato = extrair._contrato_http_federado(evidencia["para"])
            if aresta.get("contrato") != contrato:
                raise RuntimeError(f"topologia: http[{indice}].contrato diverge da chamada")
            no_destino = nos_por_repo[destino["repo"]][destino["simbolo"]]
            rota_destino = extrair.normalizar_rota(no_destino.get("rota_completa") or "")
            partes = extrair.normalizar_rota(contrato["rota"]).split("/")
            rotas_compativeis = {"/".join(partes[posicao:]) for posicao in range(len(partes))}
            if (
                no_destino.get("kind") != "endpoint"
                or str(no_destino.get("http") or "").upper() != contrato["verbo"]
                or rota_destino not in rotas_compativeis
            ):
                raise RuntimeError(f"topologia: http[{indice}] não casa com o endpoint destino")

        direcionadas = topologia.get("mensageria", {}).get("arestas_direcionadas", [])
        for indice, aresta in enumerate(direcionadas, 1):
            identificador = aresta.get("identificador")
            origem, destino = aresta["origem"], aresta["destino"]
            evidencia_esperada = {
                "publica-em": {
                    "tipo": "publica-em", "de": origem["simbolo"], "para": identificador,
                },
                "consome-de": {
                    "tipo": "consome-de", "de": destino["simbolo"], "para": identificador,
                },
            }
            if aresta.get("evidencia") != evidencia_esperada:
                raise RuntimeError(
                    f"topologia: mensageria.arestas_direcionadas[{indice}] sem prova bilateral"
                )
            if (
                (origem["simbolo"], "publica-em", identificador)
                not in arestas_por_repo[origem["repo"]]
                or (destino["simbolo"], "consome-de", identificador)
                not in arestas_por_repo[destino["repo"]]
            ):
                raise RuntimeError(
                    f"topologia: mensageria.arestas_direcionadas[{indice}] não existe nos catálogos"
                )

        for indice, canal in enumerate(topologia.get("mensageria", {}).get("canais", []), 1):
            identificador = canal.get("identificador")
            if not isinstance(identificador, str) or not identificador:
                raise RuntimeError(f"topologia: mensageria.canais[{indice}] sem identificador")
            for participante in canal.get("participantes", []):
                repo, simbolo = participante["repo"], participante["simbolo"]
                no = nos_por_repo[repo][simbolo]
                prova_literal = identificador in no.get("literais", [])
                prova_aresta = any(
                    (simbolo, tipo, identificador) in arestas_por_repo[repo]
                    for tipo in ("publica-em", "consome-de")
                )
                if not prova_literal and not prova_aresta:
                    raise RuntimeError(
                        f"topologia: canal {identificador!r} sem prova no participante {repo}:{simbolo}"
                    )

        markdown_esperado = _render_topologia_schema2(topologia)
        if markdown != markdown_esperado:
            raise RuntimeError(
                "topologia-repos.md diverge da renderização canônica de topologia-repos.json"
            )
    except (
        KeyError, TypeError, ValueError, OSError, json.JSONDecodeError,
        RuntimeError, planejador.ErroPlanejamento,
    ) as exc:
        return None, f"topologia schema 2 inválida ou stale: {exc}"

    return {
        "estado": "valida",
        "repo_local": repo_local["nome"],
        "repos": len(topologia["repos"]),
        "http_dirigido": len(topologia["http"]),
        "mensageria_dirigida": len(topologia["mensageria"]["arestas_direcionadas"]),
        "canais_nao_comprovados": len(topologia["mensageria"]["canais"]),
        "http_sem_dono": len(topologia["chamadas_http_sem_dono"]),
    }, ""


def carregar_plano_semantico(pasta: Path):
    """Carrega somente o plano publicado; classificação continua no planejador."""
    caminho = pasta / "plano-mapeamento.json"
    if not caminho.exists():
        return None, "plano-mapeamento.json ausente"
    try:
        plano = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"plano-mapeamento.json inválido: {exc}"
    if not isinstance(plano, dict) or plano.get("schema_version") != 2:
        return None, "plano-mapeamento.json não está no schema 2"
    if not isinstance(plano.get("itens"), list):
        return None, "plano-mapeamento.json sem lista de itens"
    return plano, ""


def validar_alinhamento_plano(cat, plano, catalogo_bruto=None):
    """Exige o contrato AST-first atual do planner, cobertura e hashes integrais."""
    if not isinstance(cat, dict) or cat.get("schema_version") != 2:
        return "catalogo.json não está no schema 2"
    if not isinstance(plano, dict) or plano.get("schema_version") != 2:
        return "plano-mapeamento.json não está no schema 2"

    def incompatibilidade(detalhe):
        return (
            "plano-mapeamento.json incompatível com o planner atual: "
            f"{detalhe}; regenere-o com planejar_mapeamento.py"
        )

    def inteiro_nao_negativo(valor):
        return not isinstance(valor, bool) and isinstance(valor, int) and valor >= 0

    try:
        geracao_catalogo = planejador.validar_metadados_geracao(
            cat.get("geracao"), "catalogo.json",
        )
        geracao_plano = planejador.validar_metadados_geracao(
            plano.get("geracao_catalogo"), "plano-mapeamento.json",
        )
    except planejador.ErroPlanejamento as exc:
        return incompatibilidade(str(exc))
    if geracao_plano != geracao_catalogo:
        return incompatibilidade(
            "plano.geracao_catalogo deve ser integralmente igual a catalogo.geracao "
            f"({geracao_plano!r} != {geracao_catalogo!r})"
        )
    origem_hash = catalogo_bruto if isinstance(catalogo_bruto, dict) else cat
    hash_atual = planejador.hash_catalogo_canonico(origem_hash)
    if geracao_catalogo["catalogo_hash"] != hash_atual:
        return incompatibilidade(
            "catalogo.geracao.catalogo_hash diverge do conteúdo técnico canônico "
            f"({geracao_catalogo['catalogo_hash']!r} != {hash_atual!r})"
        )

    nos_atuais = {
        no["id"]: no for no in cat.get("nos", [])
        if isinstance(no, dict) and isinstance(no.get("id"), str)
    }
    atuais = {simbolo: no.get("hash") for simbolo, no in nos_atuais.items()}
    # Forma do contexto vem do planner, fonte única. `resumo_vizinho` é o oitavo
    # campo e não entra na identidade da aresta (ver `_representacao_contexto`),
    # porque depende do overlay, que esta validação não lê.
    campos_contexto = set(planejador.CAMPOS_CONTEXTO_RELACIONADO)
    indice_resolucao = planejador._indice_resolucao_arestas(nos_atuais)

    # Resolve o grafo uma única vez e indexa por extremidade. Antes, cada
    # unidade validada percorria todas as arestas do catálogo.
    arestas_resolvidas = []
    for aresta in cat.get("arestas", []):
        origem, resolucao_origem = planejador._resolver_endpoint_aresta(
            aresta.get("de"), nos_atuais, indice_resolucao,
        )
        destino, resolucao_destino = planejador._resolver_endpoint_aresta(
            aresta.get("para"), nos_atuais, indice_resolucao,
        )
        if origem is None or destino is None:
            continue
        arestas_resolvidas.append((
            origem, destino, str(aresta.get("tipo") or ""),
            resolucao_origem, resolucao_destino,
        ))
    arestas_por_simbolo = defaultdict(list)
    for posicao, (origem, destino, _tipo, _ro, _rd) in enumerate(arestas_resolvidas):
        arestas_por_simbolo[origem].append(posicao)
        if destino != origem:
            arestas_por_simbolo[destino].append(posicao)

    def contextos_permitidos(simbolos_principais):
        # Só arestas incidentes aos símbolos principais podem gerar candidato;
        # o resultado é idêntico ao da varredura completa.
        principais = set(simbolos_principais)
        permitidos = {}
        vistas = set()
        for simbolo in principais:
            for posicao in arestas_por_simbolo.get(simbolo, ()):
                if posicao in vistas:
                    continue
                vistas.add(posicao)
                origem, destino, tipo, resolucao_origem, resolucao_destino = (
                    arestas_resolvidas[posicao]
                )
                candidatos = []
                if origem in principais and destino not in principais:
                    candidatos.append(planejador._objeto_contexto_aresta(
                        destino, "saida", tipo, origem, destino,
                        resolucao_origem, resolucao_destino, nos_atuais,
                    ))
                if destino in principais and origem not in principais:
                    candidatos.append(planejador._objeto_contexto_aresta(
                        origem, "entrada", tipo, origem, destino,
                        resolucao_origem, resolucao_destino, nos_atuais,
                    ))
                for candidato in candidatos:
                    permitidos[planejador._representacao_contexto(candidato)] = candidato
        return permitidos

    def erro_contexto_relacionado(
        valor, caminho, simbolos_principais=None, contextos_esperados=None,
    ):
        if not isinstance(valor, list):
            return f"{caminho} deve ser lista"
        permitidos = (
            contextos_permitidos(simbolos_principais)
            if simbolos_principais is not None else None
        )
        esperados = (
            {planejador._representacao_contexto(item) for item in contextos_esperados}
            if contextos_esperados is not None else None
        )
        for indice, contexto in enumerate(valor):
            item = f"{caminho}[{indice}]"
            if not isinstance(contexto, dict):
                return f"{item} deve ser objeto"
            if set(contexto) != campos_contexto:
                return (
                    f"{item} deve conter exatamente os oito campos "
                    "simbolo, hash, direcao, tipo_aresta, peso, origem, motivo "
                    "e resumo_vizinho"
                )
            for campo in ("simbolo", "hash", "tipo_aresta", "origem", "motivo"):
                if not isinstance(contexto.get(campo), str) or not contexto[campo].strip():
                    return f"{item}.{campo} deve ser texto não vazio"
            # Vazio é o caso normal: só vizinho já lido tem resumo a transportar.
            if not isinstance(contexto.get("resumo_vizinho"), str):
                return f"{item}.resumo_vizinho deve ser texto, vazio quando não há leitura"
            if contexto.get("direcao") not in ("entrada", "saida"):
                return f"{item}.direcao deve ser entrada ou saida"
            peso = contexto.get("peso")
            if isinstance(peso, bool) or not isinstance(peso, (int, float)) or peso < 0:
                return f"{item}.peso deve ser número não negativo"
            simbolo = contexto["simbolo"]
            if simbolo not in atuais:
                return f"{item}.simbolo está fora do catálogo atual: {simbolo}"
            if contexto["hash"] != atuais[simbolo]:
                return f"{item}.hash diverge do catálogo atual para {simbolo}"
            representacao = planejador._representacao_contexto(contexto)
            if permitidos is not None and representacao not in permitidos:
                return (
                    f"{item} não corresponde a uma aresta resolvida do catálogo "
                    "com direção, tipo_aresta, peso, origem e motivo comprovados"
                )
            if esperados is not None and representacao not in esperados:
                return f"{item} não pertence ao contexto das unidades da partição"
        if contextos_esperados is not None and valor != contextos_esperados:
            return f"{caminho} diverge da união estável dos contextos das unidades"
        return None

    campos_limite_simbolos_legados = {
        "alvo_simbolos", "limite_simbolos", "limite_simbolos_particao",
        "maximo_simbolos", "maximo_simbolos_particao", "lote_simbolos",
    }

    def primeiro_campo_legado(valor, caminho):
        if isinstance(valor, dict):
            for campo, filho in valor.items():
                nome = str(campo).lower()
                if "chars" in nome or nome in campos_limite_simbolos_legados:
                    return f"{caminho}.{campo}"
                achado = primeiro_campo_legado(filho, f"{caminho}.{campo}")
                if achado:
                    return achado
        elif isinstance(valor, list):
            for indice, filho in enumerate(valor):
                achado = primeiro_campo_legado(filho, f"{caminho}[{indice}]")
                if achado:
                    return achado
        return None

    ordem_tiers = ["forte", "medio", "economico", "deterministico"]
    modelos_esperados = dict(planejador.MODELOS_POR_TIER)
    contextos_esperados = dict(planejador.CONTEXTO_TOKENS_POR_TIER)

    modelos = plano.get("modelos")
    if not isinstance(modelos, dict):
        return incompatibilidade("modelos deve ser objeto")
    if modelos.get("ordem") != ordem_tiers:
        return incompatibilidade(f"modelos.ordem deve ser {ordem_tiers}")
    execucao_esperada = dict(planejador.EXECUCAO_ESPERADA)
    if modelos.get("execucao") != execucao_esperada:
        esperado = ", ".join(f"{k}={v}" for k, v in execucao_esperada.items())
        return incompatibilidade(
            f"modelos.execucao deve conter exatamente {esperado}"
        )

    tiers = modelos.get("tiers")
    if not isinstance(tiers, dict) or set(tiers) != set(ordem_tiers):
        return incompatibilidade(
            "modelos.tiers deve conter exatamente forte, medio, economico e deterministico"
        )
    for tier in ordem_tiers:
        dados = tiers[tier]
        if not isinstance(dados, dict):
            return incompatibilidade(f"modelos.tiers.{tier} deve ser objeto")
        alvo, maximo = contextos_esperados[tier]
        if dados.get("modelo") != modelos_esperados[tier]:
            return incompatibilidade(
                f"modelos.tiers.{tier}.modelo deve ser {modelos_esperados[tier]!r}"
            )
        if (
            dados.get("contexto_tokens_alvo") != alvo
            or dados.get("contexto_tokens_maximo") != maximo
        ):
            return incompatibilidade(
                f"modelos.tiers.{tier} deve publicar orçamento em tokens {alvo}/{maximo}"
            )
        campo_legado = primeiro_campo_legado(dados, f"modelos.tiers.{tier}")
        if "lote" in dados or campo_legado:
            detalhe = f"campo legado {campo_legado}" if campo_legado else "campo legado lote"
            return incompatibilidade(f"modelos.tiers.{tier} publicou {detalhe}")

    excepcional_esperado = dict(planejador.EXCEPCIONAL_ESPERADO)
    if modelos.get("escalonamento_excepcional") != excepcional_esperado:
        return incompatibilidade(
            "modelos.escalonamento_excepcional deve publicar todos os campos de "
            "mapear-excepcional/Opus com orçamento 120000/150000 tokens"
        )

    campanha = plano.get("campanha")
    unidades = plano.get("unidades_leitura")
    filas = plano.get("filas")
    if not isinstance(campanha, dict):
        return incompatibilidade("campanha deve ser objeto")
    if not isinstance(unidades, list):
        return incompatibilidade("unidades_leitura deve ser lista")
    if not isinstance(filas, dict) or set(filas) != set(ordem_tiers):
        return incompatibilidade(
            "filas deve ser objeto com forte, medio, economico e deterministico"
        )

    for raiz, valor in (
        ("campanha", campanha), ("unidades_leitura", unidades), ("filas", filas),
    ):
        campo_legado = primeiro_campo_legado(valor, raiz)
        if campo_legado:
            return incompatibilidade(f"campo legado de chars/limite de símbolos: {campo_legado}")

    for tier in ordem_tiers:
        fila = filas[tier]
        if not isinstance(fila, dict):
            return incompatibilidade(f"filas.{tier} deve ser objeto")
        alvo, maximo = contextos_esperados[tier]
        if (
            fila.get("contexto_alvo_tokens") != alvo
            or fila.get("limite_contexto_tokens") != maximo
        ):
            return incompatibilidade(
                f"filas.{tier} deve publicar orçamento em tokens {alvo}/{maximo}"
            )
        if fila.get("modelo") != modelos_esperados[tier]:
            return incompatibilidade(f"filas.{tier}.modelo é incompatível")
        if not inteiro_nao_negativo(fila.get("total")):
            return incompatibilidade(f"filas.{tier}.total deve ser inteiro não negativo")
        for campo in ("proximo_lote", "simbolos", "resolvidos"):
            if not isinstance(fila.get(campo), list):
                return incompatibilidade(f"filas.{tier}.{campo} deve ser lista")

    unidades_por_id = {}
    for indice, unidade in enumerate(unidades):
        contexto = f"unidades_leitura[{indice}]"
        if not isinstance(unidade, dict):
            return incompatibilidade(f"{contexto} deve ser objeto")
        unidade_id = unidade.get("id")
        if not isinstance(unidade_id, str) or not unidade_id.strip():
            return incompatibilidade(f"{contexto}.id deve ser texto não vazio")
        if unidade_id in unidades_por_id:
            return incompatibilidade(f"{contexto}.id duplicado: {unidade_id}")
        unidades_por_id[unidade_id] = unidade
        tier = unidade.get("tier")
        if tier not in ordem_tiers[:-1]:
            return incompatibilidade(f"{contexto}.tier é inválido")
        alvo, maximo = contextos_esperados[tier]
        for campo, esperado in (
            ("contexto_alvo_tokens", alvo),
            ("limite_contexto_tokens", maximo),
        ):
            if unidade.get(campo) != esperado:
                return incompatibilidade(f"{contexto}.{campo} deve ser {esperado}")
        if not inteiro_nao_negativo(unidade.get("contexto_estimado_tokens")):
            return incompatibilidade(
                f"{contexto}.contexto_estimado_tokens deve ser inteiro não negativo"
            )
        saida_unidade_esperada = planejador.custo_saida_tokens(
            unidade.get("quantidade_simbolos") or 0,
            execucao_esperada["chars_por_evento_estimado"],
            execucao_esperada["chars_por_token_estimado"],
        )
        if unidade.get("saida_estimada_tokens") != saida_unidade_esperada:
            return incompatibilidade(
                f"{contexto}.saida_estimada_tokens deve ser {saida_unidade_esperada} "
                "para a quantidade de símbolos publicada"
            )
        simbolos_unidade = unidade.get("simbolos")
        if not isinstance(simbolos_unidade, list) or not all(
            isinstance(simbolo, str) and simbolo in atuais
            for simbolo in simbolos_unidade
        ):
            return incompatibilidade(
                f"{contexto}.simbolos deve conter apenas símbolos do catálogo atual"
            )
        erro_contexto = erro_contexto_relacionado(
            unidade.get("contexto_relacionado"),
            f"{contexto}.contexto_relacionado",
            simbolos_principais=simbolos_unidade,
        )
        if erro_contexto:
            return incompatibilidade(erro_contexto)

    for campo in ("unidades", "simbolos", "ondas"):
        if not isinstance(campanha.get(campo), list):
            return incompatibilidade(f"campanha.{campo} deve ser lista")

    primeiro_tier = next(
        (tier for tier in ordem_tiers[:-1] if filas[tier]["total"] > 0),
        None,
    )
    if campanha.get("tier") != primeiro_tier:
        return incompatibilidade(
            "campanha.tier deve ser o primeiro tier não vazio segundo filas "
            f"(esperado {primeiro_tier!r})"
        )
    # Paralelismo é por tier, não constante: Haiku custa uma fração do Sonnet na
    # entrada e sustenta mais leitores simultâneos. Validar contra o tier ativo,
    # nunca contra um literal.
    paralelismo_esperado = (
        planejador.PARALELISMO_POR_TIER[primeiro_tier]
        if primeiro_tier
        else planejador.EXECUCAO_ESPERADA["paralelismo"]
    )
    if campanha.get("paralelismo") != paralelismo_esperado:
        return incompatibilidade(
            f"campanha.paralelismo deve ser {paralelismo_esperado} "
            f"para o tier {primeiro_tier!r}"
        )
    alvo_campanha, maximo_campanha = (
        contextos_esperados[primeiro_tier] if primeiro_tier else (None, None)
    )
    if (
        campanha.get("contexto_alvo_tokens_particao") != alvo_campanha
        or campanha.get("limite_contexto_tokens_particao") != maximo_campanha
    ):
        return incompatibilidade(
            "campanha deve publicar o orçamento em tokens do tier ativo"
        )
    if campanha.get("saida_maxima_tokens_particao") != execucao_esperada[
        "saida_tokens_maximo_particao"
    ]:
        return incompatibilidade(
            "campanha deve publicar o orçamento de saída por partição"
        )
    for indice_onda, onda in enumerate(campanha["ondas"]):
        contexto_onda = f"campanha.ondas[{indice_onda}]"
        if not isinstance(onda, dict):
            return incompatibilidade(f"{contexto_onda} deve ser objeto")
        if not isinstance(onda.get("particoes"), list):
            return incompatibilidade(f"{contexto_onda}.particoes deve ser lista")
        for indice_particao, particao in enumerate(onda["particoes"]):
            contexto_particao = f"{contexto_onda}.particoes[{indice_particao}]"
            if not isinstance(particao, dict):
                return incompatibilidade(f"{contexto_particao} deve ser objeto")
            for campo, esperado in (
                ("contexto_alvo_tokens", alvo_campanha),
                ("limite_contexto_tokens", maximo_campanha),
            ):
                if particao.get(campo) != esperado:
                    return incompatibilidade(f"{contexto_particao}.{campo} deve ser {esperado}")
            saida_maxima = execucao_esperada["saida_tokens_maximo_particao"]
            if particao.get("saida_maxima_tokens") != saida_maxima:
                return incompatibilidade(
                    f"{contexto_particao}.saida_maxima_tokens deve ser {saida_maxima}"
                )
            saida_esperada = planejador.custo_saida_tokens(
                particao.get("quantidade_simbolos") or 0,
                execucao_esperada["chars_por_evento_estimado"],
                execucao_esperada["chars_por_token_estimado"],
            )
            if particao.get("saida_estimada_tokens") != saida_esperada:
                return incompatibilidade(
                    f"{contexto_particao}.saida_estimada_tokens deve ser {saida_esperada}"
                )
            excede_saida = particao.get("excede_saida")
            if not isinstance(excede_saida, bool) or excede_saida != (
                saida_esperada > saida_maxima
            ):
                return incompatibilidade(
                    f"{contexto_particao}.excede_saida diverge do custo e máximo publicados"
                )
            if excede_saida and (particao.get("quantidade_simbolos") or 0) != 1:
                return incompatibilidade(
                    f"{contexto_particao} acima do máximo de saída deve ter um único símbolo"
                )
            if not inteiro_nao_negativo(particao.get("contexto_estimado_tokens")):
                return incompatibilidade(
                    f"{contexto_particao}.contexto_estimado_tokens deve ser inteiro não negativo"
                )
            unidades_particao = particao.get("unidades")
            if not isinstance(unidades_particao, list) or not all(
                isinstance(unidade_id, str) and unidade_id in unidades_por_id
                for unidade_id in unidades_particao
            ):
                return incompatibilidade(
                    f"{contexto_particao}.unidades referencia unidade ausente"
                )
            # União em uma única passada: acumular par a par reserializava
            # todo o conjunto já deduplicado a cada unidade da partição.
            contextos_esperados = planejador._uniao_contextos_estavel(*[
                unidades_por_id[unidade_id].get("contexto_relacionado", [])
                for unidade_id in unidades_particao
            ])
            erro_contexto = erro_contexto_relacionado(
                particao.get("contexto_relacionado"),
                f"{contexto_particao}.contexto_relacionado",
                contextos_esperados=contextos_esperados,
            )
            if erro_contexto:
                return incompatibilidade(erro_contexto)

    itens = plano.get("itens", [])
    vistos = {}
    for indice, item in enumerate(itens, 1):
        if not isinstance(item, dict) or not isinstance(item.get("simbolo"), str):
            return f"plano-mapeamento.json item {indice} inválido"
        simbolo = item["simbolo"]
        if simbolo in vistos:
            return f"plano-mapeamento.json contém símbolo duplicado: {simbolo}"
        vistos[simbolo] = item.get("hash")
    if set(vistos) != set(atuais):
        omitidos = sorted(set(atuais) - set(vistos))
        extras = sorted(set(vistos) - set(atuais))
        detalhe = []
        if omitidos:
            detalhe.append("omitidos: " + ", ".join(omitidos[:8]))
        if extras:
            detalhe.append("fora do catálogo: " + ", ".join(extras[:8]))
        return "plano não cobre exatamente o catálogo atual (" + "; ".join(detalhe) + ")"
    divergentes = sorted(simbolo for simbolo, corpo_hash in atuais.items() if vistos[simbolo] != corpo_hash)
    if divergentes:
        return "plano diverge dos hashes atuais: " + ", ".join(divergentes[:8])

    for item in itens:
        simbolo = item["simbolo"]
        no = nos_atuais[simbolo]
        for campo in ("kind", "lang", "arquivo", "linha"):
            if item.get(campo) != no.get(campo):
                return incompatibilidade(
                    f"itens[{simbolo}].{campo} diverge do catálogo atual"
                )
        if planejador.eh_identidade_assinada(no):
            for campo in ("nome", "dono", "id_base", "assinatura", "digest"):
                if item.get(campo) != no.get(campo):
                    return incompatibilidade(
                        f"itens[{simbolo}].{campo} diverge da identidade assinada"
                    )
        if item.get("saude_parse") != no.get("saude_parse"):
            return incompatibilidade(
                f"itens[{simbolo}].saude_parse diverge da projeção AST do catálogo"
            )
        if item.get("metricas_ast_local") != no.get("metricas_ast"):
            return incompatibilidade(
                f"itens[{simbolo}].metricas_ast_local diverge de catalogo.metricas_ast"
            )
        metricas_filhos_esperadas = (
            no.get(
                "metricas_ast_agregadas_dos_filhos",
                planejador.metricas_ast_vazias(),
            )
            if no.get("kind", "").lower() in planejador.TIPOS_CONTAINER
            else None
        )
        if item.get("metricas_ast_filhos") != metricas_filhos_esperadas:
            return incompatibilidade(
                f"itens[{simbolo}].metricas_ast_filhos diverge do agregado por ownership"
            )
        if not isinstance(item.get("motivo_tier"), str) or not item["motivo_tier"].strip():
            return incompatibilidade(f"itens[{simbolo}].motivo_tier ausente")
        evidencias = item.get("evidencias")
        prefixos = ("parse:", "ast.local:", "estrutura:", "grafo:", "tier:")
        if not isinstance(evidencias, list) or any(
            not any(isinstance(evidencia, str) and evidencia.startswith(prefixo)
                    for evidencia in evidencias)
            for prefixo in prefixos
        ):
            return incompatibilidade(
                f"itens[{simbolo}].evidencias não contém todos os eixos AST-first"
            )
        if no.get("kind", "").lower() in planejador.TIPOS_CONTAINER and not any(
            isinstance(evidencia, str) and evidencia.startswith("ast.filhos:")
            for evidencia in evidencias
        ):
            return incompatibilidade(
                f"itens[{simbolo}].evidencias não contém ast.filhos"
            )

    inventario_cat = cat.get("inventario_arquivos")
    inventario_plano = plano.get("inventario_arquivos")
    if not isinstance(inventario_cat, list) or not isinstance(inventario_plano, list):
        return "catálogo e plano devem conter inventario_arquivos"
    inventario_esperado = planejador.montar_inventario(cat, itens)
    if inventario_plano != inventario_esperado:
        return incompatibilidade(
            "inventário do plano diverge integralmente do catálogo AST-first "
            "(parse_health, metricas_ast ou campos de planejamento)"
        )
    return ""


def pipeline_posterior_ao_marcador(pasta: Path) -> bool:
    """Só permite limpar a falha se extração e plano foram republicados depois dela."""
    marcador = pasta / "falha-pipeline.md"
    catalogo = pasta / "catalogo.json"
    plano = pasta / "plano-mapeamento.json"
    if not marcador.exists():
        return False
    try:
        falha_ns = marcador.stat().st_mtime_ns
        catalogo_ns = catalogo.stat().st_mtime_ns
        plano_ns = plano.stat().st_mtime_ns
    except OSError:
        return False
    return falha_ns < catalogo_ns <= plano_ns


def secao_topologia(topologia, erro_topologia):
    L = ["", "## 8. Topologia federada schema 2", ""]
    if erro_topologia:
        L += [
            f"- **indisponível:** {erro_topologia}",
            "- a arquitetura local permanece válida, mas nenhuma relação entre repositórios deve ser inferida até refederar o par JSON+MD.",
        ]
    elif not topologia or topologia.get("estado") == "ausente":
        L += [
            "- sem federação publicada neste repositório.",
            "- ausência no par topológico não prova ausência de dependências externas.",
        ]
    else:
        L += [
            f"- repo local: `{topologia['repo_local']}` · repos validados: {topologia['repos']}",
            f"- HTTP dirigido com chamada+endpoint comprovados: {topologia['http_dirigido']}",
            f"- mensageria dirigida por `publica-em` + `consome-de`: {topologia['mensageria_dirigida']}",
            f"- canais literais sem direção comprovada: {topologia['canais_nao_comprovados']}",
            f"- chamadas HTTP sem dono no mapa federado: {topologia['http_sem_dono']}",
        ]
    return L


def secao_planejamento(cat, plano, erro_plano):
    L = ["", "## 9. Plano de leitura semântica (consumo determinístico)", ""]
    if plano is None:
        L += [f"- **indisponível:** {erro_plano}",
              "- rode `python .harness/planejar_mapeamento.py` depois da extração; este gerador não classifica símbolos nem chama modelo."]
        return L
    atuais = {n["id"]: n for n in cat.get("nos", [])}
    validos, hashes_divergentes, fora = [], [], []
    vistos = set()
    for item in plano["itens"]:
        if not isinstance(item, dict) or not isinstance(item.get("simbolo"), str):
            continue
        simbolo = item["simbolo"]
        if simbolo in vistos:
            continue
        vistos.add(simbolo)
        no = atuais.get(simbolo)
        if no is None:
            fora.append(simbolo)
        elif item.get("hash") != no.get("hash"):
            hashes_divergentes.append(simbolo)
        else:
            validos.append(item)
    omitidos = sorted(set(atuais) - vistos)
    revisados = [i for i in validos if i.get("estado") == "revisado"]
    herdados = [i for i in validos if i.get("estado") == "herdado"]
    estruturais = [i for i in validos if i.get("estado") == "estrutural"]
    overlay = [i for i in revisados if str(i.get("origem", "")).startswith("overlay:")]
    deterministas_pendentes = [
        i for i in validos
        if i.get("tier") == "deterministico" and i.get("estado") == "reclassificado-pendente"
    ]
    deterministas_resolvidos = [
        i for i in validos
        if i.get("tier") == "deterministico" and i.get("estado") != "reclassificado-pendente"
    ]
    L += [
        f"- plano: `{plano.get('taxonomia', {}).get('id', '?')}` · gerado {plano.get('quando', '?')}",
        f"- validade contra o catálogo atual: **{len(validos)}/{len(atuais)} nós** · por estado: lidos {len(revisados)} · herdados {len(herdados)} · estruturais {len(estruturais)} · overlay aplicado {len(overlay)}",
        f"- por tier determinístico (agrupamento diferente, inclui os {len(estruturais)} estruturais): resolvidos {len(deterministas_resolvidos)} · pendentes {len(deterministas_pendentes)}",
        "- `lido` é corpo lido; `herdado` afirma comportamento por hash idêntico ao exemplar (campo `herdado_de`); `estrutural` afirma só o contrato materializado pelo parser. Nenhum dos dois últimos se passa por leitura.",
    ]
    semantica = plano.get("cobertura_semantica")
    if isinstance(semantica, dict) and isinstance(semantica.get("buckets"), dict):
        buckets = semantica["buckets"]
        L.append(
            "- cobertura semântica publicada pelo plano: "
            + " · ".join(
                f"{nome} {buckets.get(nome, 0)}"
                for nome in ("lido", "herdado", "estrutural", "deterministico", "pendente")
            )
            + f" · resolvido {semantica.get('resolvido', 0)}/{semantica.get('total', 0)}"
            f" ({semantica.get('percentual_resolvido', 0)}%)"
        )
        suficiencia = semantica.get("suficiencia")
        if isinstance(suficiencia, dict):
            estado_marco = "atingido" if suficiencia.get("atingido") else "não atingido"
            L.append(
                f"- marco de suficiência (âncoras de tier forte): **{estado_marco}** — "
                f"{suficiencia.get('resolvidas', 0)}/{suficiencia.get('total', 0)} "
                f"({suficiencia.get('percentual', 0)}%) · pendentes "
                f"{suficiencia.get('pendentes', 0)}; com ele fechado, medio e economico "
                "são varredura opcional, não pedágio."
            )
    if hashes_divergentes or fora or omitidos:
        L.append("- **não use as classificações divergentes:** rode novamente `planejar_mapeamento.py` antes do próximo lote.")
        if hashes_divergentes:
            L.append("  - corpo alterado: " + ", ".join(f"`{x}`" for x in sorted(hashes_divergentes)[:12]))
        if fora:
            L.append("  - símbolo fora do catálogo atual: " + ", ".join(f"`{x}`" for x in sorted(fora)[:12]))
        if omitidos:
            L.append("  - nó atual ausente do plano: " + ", ".join(f"`{x}`" for x in omitidos[:12]))
    modelos = plano.get("modelos", {}) if isinstance(plano.get("modelos"), dict) else {}
    ordem = modelos.get("ordem") if isinstance(modelos.get("ordem"), list) else ["forte", "medio", "economico", "deterministico"]
    tiers_cfg = modelos.get("tiers", {}) if isinstance(modelos.get("tiers"), dict) else {}
    filas = plano.get("filas", {}) if isinstance(plano.get("filas"), dict) else {}
    campanha = plano.get("campanha", {}) if isinstance(plano.get("campanha"), dict) else {}
    validos_por_simbolo = {item["simbolo"]: item for item in validos}
    L += ["", "### Próxima campanha publicada"]
    for tier in ordem:
        cfg = tiers_cfg.get(tier, {}) if isinstance(tiers_cfg.get(tier), dict) else {}
        fila = filas.get(tier, {}) if isinstance(filas.get(tier), dict) else {}
        modelo = cfg.get("modelo") or "sem modelo"
        alvo = fila.get("contexto_alvo_tokens", cfg.get("contexto_tokens_alvo", 0))
        maximo = fila.get("limite_contexto_tokens", cfg.get("contexto_tokens_maximo", 0))
        if tier == "deterministico":
            L.append(
                f"- **{tier}** · resolvidos {len(deterministas_resolvidos)} por sinais técnicos · "
                f"pendentes indiretos {len(deterministas_pendentes)}; nenhuma chamada de modelo"
            )
            for item in sorted(
                deterministas_pendentes,
                key=lambda i: (i.get("posicao", 10**9), i["simbolo"]),
            ):
                L.append(
                    f"  - `{item['simbolo']}` — **reclassificado-pendente**; "
                    f"exige leitura/reclassificação · {item.get('arquivo', '')}:{item.get('linha', 0)}"
                )
            continue
        publicados = fila.get("proximo_lote", [])
        if not isinstance(publicados, list):
            publicados = []
        proximos = [
            validos_por_simbolo[simbolo] for simbolo in publicados
            if simbolo in validos_por_simbolo
        ]
        pendentes = fila.get("total")
        if not isinstance(pendentes, int):
            pendentes = sum(
                1 for item in validos
                if item.get("tier") == tier
                and item.get("estado") not in planejador.ESTADOS_RESOLVIDOS
            )
        ativa = campanha.get("tier") == tier
        estado_campanha = (
            f"campanha publicada com {len(proximos)} símbolo(s), "
            f"{len(campanha.get('unidades', []))} unidade(s) e "
            f"{len(campanha.get('ondas', []))} onda(s)"
            if ativa else "aguarda a conclusão do primeiro tier pendente"
        )
        L.append(
            f"- **{tier}** · `{modelo}` · pendentes {pendentes} · {estado_campanha} · "
            f"orçamento por partição alvo {alvo}, máximo {maximo} tokens; sem limite fixo de símbolos"
        )
        for item in proximos:
            L.append(
                f"  - `{item['simbolo']}` — {item.get('classe', '?')} · "
                f"risco {item.get('risco', '?')} · impacto {item.get('impacto', '?')} · "
                f"{item.get('arquivo', '')}:{item.get('linha', 0)}"
            )
    coberturas = plano.get("coberturas", {})
    if isinstance(coberturas, dict):
        L += ["", "### Coberturas reportadas pelo plano"]
        for eixo, valor in coberturas.items():
            if isinstance(valor, dict):
                L.append(f"- {eixo.replace('_', ' ')}: {valor.get('atual', 0)}/{valor.get('total', 0)} ({valor.get('percentual', 0)}%)")
    avisos = plano.get("avisos", [])
    if isinstance(avisos, list) and avisos:
        L += ["", f"### Avisos do plano ({len(avisos)})"] + [f"- {x}" for x in avisos[:10]]
    return L


def render(
    cat, raiz, R, impl_de, regs, roots, scans, projs, dbctx, anot, saude,
    decisoes, quando, fora, plano=None, erro_plano="", topologia=None,
    erro_topologia="",
):
    L = [f"# Arquitetura — como se faz AQUI · GERADO {quando} (não editar; decisões humanas em decisoes-arquitetura.json)", "",
         "Receitas derivadas do código real deste repositório. Cada receita aponta um exemplar (arquivo:linha) e mostra só assinaturas — o corpo você lê no arquivo.",
         "Estado de cada pattern: presente = evidência no grafo · sinais parciais = nome/pasta sem relação confirmada · não encontrado = no que o extrator lê, não no mundo.", ""]
    # 0 identidade
    idt = identidade(cat, projs, roots, R, raiz)
    L += ["## 0. Identidade desta aplicação",
          f"- linguagens: " + ", ".join(f"{k} ({v} nós)" for k, v in idt["linguagens"].most_common()),
          f"- forma: **{idt['forma']}** — {idt['evidencia']}",
          f"- portas de entrada externas: {idt['portas']} (endpoints + consumers)"]
    if idt["jobs"]:
        L.append(f"- jobs/workers: {idt['jobs']} (execução interna ou agendada; não contam como porta externa)")
    if idt["docker"]: L.append(f"- empacotamento: {', '.join(f'`{d}`' for d in idt['docker'])}")
    L += plataforma(projs)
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
    viola = violador_de_regras(raiz)
    L += ["## 5. Receitas por papel — \"para criar um novo X aqui\"", ""]
    ordem = ["endpoint", "handler-comando", "handler-query", "handler-evento", "consumer", "job", "repositorio", "cliente-http", "servico", "mapper", "enum", "funcao-pura", "angular-service", "angular-component"]
    for papel in ordem:
        membros = R.get(papel, [])
        if not membros: continue
        ex, como = escolher_exemplar(membros, anot, saude, decisoes, papel, viola)
        pastas, sufixos, nss = convencoes(membros, ex)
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
                melhor, _ = escolher_exemplar(mm, anot, saude, decisoes, f"{papel}:{t}", viola)
                L.append(f"  - **{t}** ({len(mm)}): exemplar `{nome_no(melhor)}` · id `{melhor['id']}` — {melhor['arquivo']}:{melhor['linha']}")
        L.append(f"- exemplar: `{nome_no(ex)}` · id `{ex['id']}` — {ex['arquivo']}:{ex['linha']} · {como}")
        if ex["id"] in anot: L.append(f"  faz: {anot[ex['id']]}")
        L.append(f"- pasta: {', '.join(f'`{p}/` ({c})' for p, c in pastas)} · sufixo: {', '.join(f'`{s}` ({c})' for s, c in sufixos)} · namespace: {', '.join(f'`{n}`' for n, _ in nss[:1])}")
        if impl_de.get(ex["id"]): L.append(f"- implementa: {', '.join(f'`{i}`' for i in impl_de[ex['id']])}")
        rg = [r for r in regs if ex.get("lang") == "cs" and (r["impl"] == nome_no(ex) or r["contrato"] in impl_de.get(ex["id"], []))]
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
            chk.append("crie o request (Command/Query) no mesmo lugar dos existentes; o handler segue a MESMA forma do "
                       "exemplar (IRequestHandler<Request, Resposta> ou a base do framework que ele herda)")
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
    L += ["", "## 8. Regras de arquitetura (decisão humana; medidas pelo validar_entrega.py em todo arquivo novo ou tocado)", ""]
    ativas = [r for r in (decisoes.get("regras") or {}).values() if r.get("ativa", True)]
    if ativas:
        for r in sorted(ativas, key=lambda x: x["id"]):
            cobranca = f"detector `{r['detector']}`" if r.get("detector") else "**cobrada no plano** (sem medição: o /reuso a confere na Checagem da constituição)"
            regime = (" · regime **não piora** (arquivo novo cumpre inteiro; existente tocado não aumenta as ocorrências)"
                      if r.get("regime") == "nao-piora" else "")
            L.append(f"- `{r['id']}` — **{r['titulo']}** · {cobranca} · escopo `{r.get('escopo', '**/*.cs')}`{regime} "
                     f"· {r.get('quem', '?')} em {r.get('data', '?')}")
            L.append(f"  conserto: {r['conserto']}")
        L.append("- exceção por arquivo: `regra-adiada:<id>` em `Exceções estruturais` do trabalho, com decisão humana "
                 "(o arquivo só não pode piorar naquela regra). Inventário de quem viola hoje: "
                 "`python .harness/estrutura_codigo.py --regras --inventario`.")
    else:
        L.append("- nenhuma. Regra decidida pelo time entra por `python .harness/arquitetura.py --regra <id> --detector <d> "
                 "--titulo \"...\" --conserto \"...\" --quem <nome>`, só depois da resposta humana explícita.")
    L += ["", "## 9. Contratos por papel (convenção dominante do repositório; vira regra só quando o humano ratifica)", ""]
    import regras_codigo
    ratificados = {s for r in (decisoes.get("regras") or {}).values()
                   if r.get("detector") == "contrato-papel" and r.get("ativa", True) for s in r.get("sufixos") or []}
    propostas = regras_codigo.propor_contratos(cat["nos"])
    for proposta in propostas:
        estado = "✔ ratificado (seção 8)" if proposta["sufixo"] in ratificados else (
            f"ratifique: `python .harness/arquitetura.py --contrato {proposta['sufixo']} --quem <nome>`")
        fora = (f" · fora do contrato hoje ({len(proposta['fora'])}): {', '.join(proposta['fora'][:6])}"
                f"{' …' if len(proposta['fora']) > 6 else ''}") if proposta["fora"] else ""
        L.append(f"- `*{proposta['sufixo']}` ({proposta['membros']} tipos): {regras_codigo.descrever_contrato(proposta)}"
                 f"{fora} · {estado}")
    if not propostas:
        L.append("- nenhuma convenção dominante (papel com ≥5 tipos e exigência cumprida por ≥70% deles).")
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
    L += secao_topologia(topologia, erro_topologia)
    L += secao_planejamento(cat, plano, erro_plano)
    return "\n".join(L) + "\n"

def main():
    for _fluxo in (sys.stdout, sys.stderr):
        try:
            _fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--canonico", nargs=2, metavar=("PAPEL", "SIMBOLO"))
    ap.add_argument("--quem", default="humano")
    ap.add_argument("--papeis", action="store_true")
    ap.add_argument("--responder", nargs=2, metavar=("CHAVE", "VALOR"))
    ap.add_argument("--regra", metavar="ID", help="registra regra de arquitetura (decisão humana; exige --quem)")
    ap.add_argument("--detector", help="um dos detectores de regras_codigo.DETECTORES")
    ap.add_argument("--cobrada-no-plano", action="store_true",
                    help="registra a regra sem detector: o /reuso a cobra no plano e o validador ainda não a mede")
    ap.add_argument("--titulo")
    ap.add_argument("--conserto")
    ap.add_argument("--escopo", default=None, help="globs separados por vírgula (padrão **/*.cs)")
    ap.add_argument("--nao-piora", action="store_true",
                    help="com --regra: arquivo novo cumpre inteiro; existente tocado só não pode aumentar as ocorrências")
    ap.add_argument("--regras-recomendadas", action="store_true",
                    help="registra as regras de regras-recomendadas.json em nome de --quem (nunca sobrescreve)")
    ap.add_argument("--desativar-regra", metavar="ID")
    ap.add_argument("--regras", action="store_true", help="lista regras registradas e detectores disponíveis")
    ap.add_argument("--contrato", metavar="SUFIXO", help="ratifica o contrato do papel (decisão humana; exige --quem)")
    ap.add_argument("--bases", help="bases aceitas, separadas por | (ex.: IRequestHandler<,>|I{Nome}); padrão: a proposta")
    ap.add_argument("--sealed", choices=("sim", "nao"))
    ap.add_argument("--record", choices=("sim", "nao"))
    a = ap.parse_args()
    raiz = AQUI.parent
    import regras_codigo
    if a.regras:
        for r in regras_codigo.regras(AQUI, so_ativas=False):
            print(f"{r['id']}: {r['titulo']} · detector {r['detector']} · escopo {r.get('escopo')} · "
                  f"regime {r.get('regime', 'reforma')} · "
                  f"{'ativa' if r.get('ativa', True) else 'desativada'} · {r.get('quem')} {r.get('data')}")
        for r in regras_codigo.regras_do_plano(AQUI, so_ativas=False):
            print(f"{r['id']}: {r['titulo']} · cobrada no plano (sem detector) · escopo {r.get('escopo')} · "
                  f"{'ativa' if r.get('ativa', True) else 'desativada'} · {r.get('quem')} {r.get('data')}")
        print("detectores: " + "; ".join(f"{k} ({v})" for k, v in regras_codigo.DETECTORES.items()))
        return
    if a.contrato:
        quem = a.quem if any(arg == "--quem" or arg.startswith("--quem=") for arg in sys.argv[1:]) else None
        try:
            catalogo_contrato = json.loads((AQUI / "catalogo.json").read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            catalogo_contrato = {"nos": []}
        proposta = next((p for p in regras_codigo.propor_contratos(catalogo_contrato.get("nos", []))
                         if p["sufixo"] == a.contrato), {})
        contrato = {"sufixos": [a.contrato],
                    "bases": [b.strip() for b in a.bases.split("|") if b.strip()] if a.bases else proposta.get("bases", []),
                    "sealed": (a.sealed == "sim") if a.sealed else bool(proposta.get("sealed")),
                    "record": (a.record == "sim") if a.record else bool(proposta.get("record"))}
        try:
            r = regras_codigo.registrar(AQUI, f"contrato-{a.contrato.lower()}", "contrato-papel",
                                        f"Contrato do papel {a.contrato}",
                                        f"todo *{a.contrato} de produção: {regras_codigo.descrever_contrato(contrato)}",
                                        quem, a.escopo, parametros=contrato)
        except regras_codigo.RegraInvalida as exc:
            print(f"recusado: {exc}")
            sys.exit(2)
        print(f"contrato do papel {a.contrato} gravado como regra {r['id']}: {regras_codigo.descrever_contrato(contrato)}"
              f" ({r['quem']} {r['data']})")
        if not (AQUI / "catalogo.json").exists():
            return
    if a.regras_recomendadas:
        quem = a.quem if any(arg == "--quem" or arg.startswith("--quem=") for arg in sys.argv[1:]) else None
        try:
            registradas, mantidas = regras_codigo.aplicar_recomendadas(AQUI, quem)
        except (regras_codigo.RegraInvalida, OSError, json.JSONDecodeError) as exc:
            print(f"recusado: {exc}")
            sys.exit(2)
        for r in registradas:
            print(f"regra {r['id']} registrada ({r['detector']}, regime {r.get('regime', 'reforma')}, {r['quem']} {r['data']})")
        for linha in mantidas:
            print(f"regra {linha}")
        if registradas:
            print("desligar uma: python .harness/arquitetura.py --desativar-regra <id> --quem <nome>")
        if not registradas or not (AQUI / "catalogo.json").exists():
            if registradas:
                print("arquitetura.md sai com as regras na próxima geração (sem catalogo.json agora); o validador já as mede")
            return
    if a.regra or a.desativar_regra:
        # --quem tem padrão "humano" nas outras decisões; regra exige o nome explícito de quem decidiu
        quem = a.quem if any(arg == "--quem" or arg.startswith("--quem=") for arg in sys.argv[1:]) else None
        try:
            if a.regra:
                if not a.detector and not a.cobrada_no_plano:
                    raise regras_codigo.RegraInvalida(
                        "informe --detector <d> (medida pelo validador) ou --cobrada-no-plano (sem medição, só no plano)")
                if a.detector and a.cobrada_no_plano:
                    raise regras_codigo.RegraInvalida("--detector e --cobrada-no-plano não andam juntos")
                if a.nao_piora and a.cobrada_no_plano:
                    raise regras_codigo.RegraInvalida("--nao-piora vale para regra medida (--detector), não para a do plano")
                r = regras_codigo.registrar(AQUI, a.regra, a.detector, a.titulo, a.conserto, quem, a.escopo,
                                            parametros={"regime": "nao-piora"} if a.nao_piora else None)
                print(f"regra {r['id']} gravada em decisoes-arquitetura.json "
                      f"({r['detector'] or 'cobrada no plano'}, regime {r.get('regime', 'reforma')}, "
                      f"{r['quem']} {r['data']})")
            else:
                regras_codigo.desativar(AQUI, a.desativar_regra, quem)
                print(f"regra {a.desativar_regra} desativada")
        except regras_codigo.RegraInvalida as exc:
            print(f"recusado: {exc}")
            sys.exit(2)
        if not (AQUI / "catalogo.json").exists():
            print("arquitetura.md sai com a regra na próxima geração (sem catalogo.json agora); o validador já a mede")
            return
    caminho_catalogo = AQUI / "catalogo.json"
    if not caminho_catalogo.exists():
        print("sem catalogo.json — rode python .harness/extrair.py antes")
        sys.exit(1)
    try:
        catalogo_bruto = json.loads(caminho_catalogo.read_text(encoding="utf-8-sig"))
        cat, _ = planejador.normalizar_catalogo(catalogo_bruto)
        planejador.validar_geracao_atual(
            catalogo_bruto, raiz, "catalogo.json antes de gerar arquitetura",
        )
    except (OSError, json.JSONDecodeError, planejador.ErroPlanejamento) as exc:
        print(f"catalogo.json AST-first inválido ou stale: {exc}", file=sys.stderr)
        sys.exit(1)
    plano, erro_plano = carregar_plano_semantico(AQUI)
    if plano is not None:
        erro_alinhamento = validar_alinhamento_plano(cat, plano, catalogo_bruto)
        if erro_alinhamento:
            plano, erro_plano = None, erro_alinhamento
    topologia, erro_topologia = carregar_topologia_semantica(
        AQUI, raiz, cat, catalogo_bruto,
    )
    anot = extrair.anotacoes_por_simbolo(AQUI / "anotacoes.md")
    saude = json.loads((AQUI / "saude.json").read_text(encoding="utf-8")) if (AQUI / "saude.json").exists() else {}
    pd = AQUI / "decisoes-arquitetura.json"
    decisoes = json.loads(pd.read_text(encoding="utf-8")) if pd.exists() else {"canonicos": {}}
    projs, roots, regs, scans, dbctx = scan_projetos(raiz)
    R, impl_de = papeis(cat, regs)
    fora = tecnologias(raiz, cat, R)
    decisoes.setdefault("respostas", {})
    if a.papeis:
        for p, ms in R.items(): print(f"{p}: {len(ms)}  ex.: {', '.join(nome_no(m) for m in ms[:5])}")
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
        membros = R.get(papel, [])
        m, candidatos = resolver_canonico(membros, sym)
        if m is None and candidatos:
            ids_exatos = ", ".join(f"`{identificador}`" for identificador in candidatos)
            print(
                f"'{sym}' é ambíguo no papel '{papel}'; use um ID exato. "
                f"Candidatos: {ids_exatos}"
            )
            sys.exit(2)
        if m is None:
            print(
                f"'{sym}' não corresponde a ID exato, id_base ou nome único "
                f"no papel '{papel}'. Papéis: {', '.join(k for k in R if R[k])}"
            )
            sys.exit(2)
        decisoes["canonicos"][papel] = {"id": m["id"], "hash": m["hash"], "quando": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "quem": a.quem}
        pd.write_text(json.dumps(decisoes, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"canônico de {papel}: {m['id']} (hash {m['hash']}) — gravado em decisoes-arquitetura.json")
    quando = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    md = render(
        cat, raiz, R, impl_de, regs, roots, scans, projs, dbctx, anot, saude,
        decisoes, quando, fora, plano, erro_plano, topologia, erro_topologia,
    )
    extrair.escrever_atomico(AQUI / "arquitetura.md", md)
    if plano is not None and not erro_plano and pipeline_posterior_ao_marcador(AQUI):
        (AQUI / "falha-pipeline.md").unlink(missing_ok=True)
    ab = sum(1 for q in perguntas(cat, R, patterns(cat, R, regs, scans, projs), fora, decisoes["respostas"], projs) if not q["resposta"] or q["obsoleta"])
    print(f"arquitetura.md: {sum(1 for k in R if R[k])} papéis, {len(regs)} registros DI, {len(projs)} projetos, {ab} perguntas em aberto -> {AQUI / 'arquitetura.md'}")
    if erro_topologia:
        print(f"topologia federada indisponível: {erro_topologia}", file=sys.stderr)
    if erro_plano:
        print(f"plano semântico inválido: {erro_plano}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
