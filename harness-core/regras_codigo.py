#!/usr/bin/env python3
"""Regras de arquitetura decididas pelo humano: registro, consulta e detectores.

O harness guardava só o que ele mesmo perguntava (`canonicos` e `respostas` em
decisoes-arquitetura.json). Regra livre decidida pelo time — "nada de service locator", "hora
sempre em UTC" — não tinha onde morar, e o validador não media nenhuma. Aqui ela ganha:

- registro: `decisoes-arquitetura.json` → "regras" {id: {id, titulo, escopo, detector, conserto,
  quem, data, ativa}}, gravado só por `arquitetura.py --regra ... --quem <nome>` depois de resposta
  humana explícita; regra sem `quem` humano é recusada;
- consulta: seção 8 do arquitetura.md, `harness_arquitetura` e `harness_regras_arquitetura` na MCP,
  e a seção Reforma do /reuso (via `estrutura_codigo.py <arquivos>`);
- medição: `validar_entrega.py` mede cada regra ativa no arquivo de produção novo ou tocado, inteiro,
  no mesmo regime do §12; exceção por arquivo é `regra-adiada:<id>` com decisão humana em
  "Exceções estruturais", e aí vale "não piora".

O detector vem de um catálogo FECHADO (DETECTORES): regra nova com detector fora dele é recusada —
o agente não inventa regra. Os detectores leem a árvore sintática do tree-sitter (os mesmos
parsers do extrator e da régua de estrutura), não texto: comentário e string não contam. Sem o
modelo semântico do compilador, o tipo de uma expressão não é conhecido; onde a regra fala de
tipo (Task, IServiceProvider, classe da solução), o detector usa o que a sintaxe prova — nome do
método, declaração local, catálogo do repositório — e o limite está anotado em cada um.

Contrato por papel (detector `contrato-papel`): o tipo cujo nome termina no sufixo do papel
(`Handler`, `Command`, `Repository`…) implementa uma das bases do contrato e é `sealed`/`record`
quando o contrato pede. O `arquitetura.py` PROPÕE o contrato pela convenção dominante do próprio
repositório (`propor_contratos`) e só o humano o ratifica (`--contrato <Sufixo> --quem <nome>`);
daí em diante ele é medido como qualquer regra. Sufixos sobrepostos (`CommandHandler` e `Handler`)
não se somam: vale o contrato do sufixo mais longo que casar com o nome.

Listas configuráveis em validacao.json → "regras" (mudar é decisão humana):
  "concreto_sufixos": sufixos de classe que não se instancia com `new` fora do composition root;
  "mensageria_sdks": namespaces de SDK de broker;
  "mensageria_pacote": globs dos arquivos do pacote de mensageria escolhido (onde o SDK é permitido);
  "erro_envelope": nomes do envelope de erro do projeto (padrão ValidationProblem/ProblemDetails) — o detector
                   `erro-sem-campo` aceita BadRequest/UnprocessableEntity/Conflict cujo argumento o cite;
  "erro_metodos_resposta": métodos de resposta HTTP de erro que precisam do envelope;
  "erro_metodos_sem_campo": métodos de notificação (AddError…) que, com um argumento só, não dizem o campo;
  "erro_metodos_validacao": nomes de método de validação que não podem devolver só texto.

Regra sem detector ("cobrada no plano"): `registrar(..., detector=None)` grava a regra do time antes de haver
medição; ela aparece na seção 8, no `--regras` e na Checagem da constituição, e o validador não a mede.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

DETECTORES = {
    "service-locator": "GetRequiredService/GetService/GetKeyedService, ou IServiceProvider no construtor "
                       "(composition root isento)",
    "concreto-instanciado": "new de classe da solução com sufixo de serviço (composition root isento)",
    "sync-over-async": ".Result, .Wait() ou GetAwaiter().GetResult() sobre Task/ValueTask",
    "httpclient-direto": "new HttpClient(",
    "catch-silencioso": "catch sem corpo ou só com comentário",
    "fire-and-forget": "Task.Run, Task.Factory.StartNew ou ThreadPool.QueueUserWorkItem soltos (não aguardados, não "
                       "atribuídos ou descartados com `_ =`)",
    "hora-local": "DateTime.Now ou DateTime.Today (hora local do servidor)",
    "dynamic": "tipo dynamic",
    "region": "#region",
    "mensageria-tecnologia": "using ou chamada de SDK de broker fora do pacote de mensageria escolhido",
    "contrato-papel": "tipo do papel (pelo sufixo) sem a base, o sealed ou o record do contrato ratificado",
    "erro-sem-campo": "erro de entrada sem identificar o campo: AddError(\"texto\") de um argumento só, Validate() que "
                      "devolve string, ou BadRequest/UnprocessableEntity/Conflict fora do envelope de erro do projeto",
    "token-de-cancelamento": "o estrito: tudo do token-descartado e mais o método assíncrono com I/O sem "
                             "CancellationToken (conserto muda a assinatura e sobe a cadeia; para código novo ou repo "
                             "que já adotou o token)",
    "token-descartado": "token que existe e não chega ao I/O: CancellationToken.None/default no lugar do recebido, "
                        "token não repassado ao I/O que o aceita, ou token guardado em campo (conserto local, sem "
                        "mudar assinatura)",
    "sql-concatenado": "SQL montado com interpolação, concatenação ou string.Format em FromSqlRaw/ExecuteSqlRaw/"
                       "SqlQueryRaw, Dapper, SqlCommand/CommandText ou SqlQuery/ExecuteSqlCommand do EF6: injeção de SQL",
    "escrita-dupla": "commit (SaveChanges) e publicação no broker no mesmo método sem outbox no repositório: cair entre "
                     "os dois deixa o banco e a mensagem divergentes",
    "transacao-com-retry": "BeginTransaction manual com EnableRetryOnFailure, fora de CreateExecutionStrategy().Execute: "
                           "o EF lança InvalidOperationException",
    "catch-morto-em-agregado": "catch de exceção de persistência (DbUpdateException, DbUpdateConcurrencyException, exceção "
                               "do provedor) cujo try só despacha um agregado (`_mediator.Send(<X>Aggregate…)`): o handler "
                               "base que captura a exceção e devolve nulo faz o catch — e o retry dentro dele — nunca rodar",
    "mock-agregado-lanca": "teste que faz o mediator lançar ao receber um agregado (Moq Setup/SetupSequence com Throws/"
                           "ThrowsAsync, NSubstitute Arg.Any com Throws ou When…Do(throw), FakeItEasy A<…>._ com Throws, "
                           "Returns(Task.FromException…)): prova um caminho que a implementação real nunca toma",
    "chave-unica-sob-filtro": "leitura ou gravação em lote pela chave de um índice único (First/Single/Any/Count/"
                              "ExecuteUpdate/ExecuteDelete…) de entidade cujo HasQueryFilter restringe além do escopo do "
                              "índice, sem IgnoreQueryFilters(): a linha que bloqueia a unicidade fica invisível e o INSERT "
                              "estoura o índice (23505, 2601/2627)",
    "filtro-global-sobrescrito": "segundo HasQueryFilter sem nome na mesma entidade: o EF Core guarda só o último e o "
                                 "anterior some sem aviso (soft delete que volta a aparecer, inquilino que vaza) — junte "
                                 "com && ou, no EF Core 10, dê nome a cada filtro",
    "estado-em-memoria": "processo, fila ou estado só na memória do processo: infraestrutura em memória fora de teste "
                         "(UseInMemoryDatabase, outbox/inbox em memória, saga InMemoryRepository, transporte UsingInMemory, "
                         "Hangfire em memória), fila em processo de vida longa (Channel.Create*, BlockingCollection) e "
                         "coleção mutável alterada depois de construída em serviço hospedado, singleton registrado ou "
                         "campo static — some ao reiniciar ou no deploy e cada instância tem o seu",
    "verificar-e-gravar": "escrita que depende de leitura feita em dois passos no mesmo DbSet ou repositório (Any/Count/"
                          "Exists* antes de Add/Adicionar/Insert, ou FirstOrDefault/Find/Get* com o Add dentro do if que "
                          "testa o resultado), sem upsert, trava ou tratamento da violação de unicidade: duas requisições "
                          "ao mesmo tempo passam pela verificação e as duas gravam — duplicata, soma perdida ou exceção",
    "pipeline-fora-de-ordem": "middleware do ASP.NET Core fora da ordem que a Microsoft exige, no mesmo método: "
                              "UseForwardedHeaders cedo; tratamento de exceção antes do resto; UseRouting explícito antes "
                              "de CORS, autorização e cache; CORS → autenticação → autorização → cache de saída; tempo "
                              "limite depois da exceção e do roteamento; limitador depois do roteamento (política por "
                              "endpoint) e da autenticação (partição por usuário); nada depois de UseEndpoints — o "
                              "middleware não vê o que precisa e falha calado",
    "limitador-sem-429": "AddRateLimiter com limitador por cliente (janela fixa, deslizante ou balde de tokens) sem "
                         "RejectionStatusCode: a rejeição sai 503, o padrão do .NET, que diz ao cliente e ao balanceador "
                         "que o servidor caiu, sem Retry-After",
    "telemetria-por-instancia": "new ActivitySource/new Meter fora de campo static ou de singleton registrado (em método, "
                                "propriedade calculada, objeto com escopo): cada criação fica na lista global até o "
                                "Dispose — vazamento e ouvinte em dobro; crie uma vez (static) ou, com DI, IMeterFactory",
}
SOLTOS = {"Task.Run", "System.Threading.Tasks.Task.Run", "Task.Factory.StartNew", "System.Threading.Tasks.Task.Factory.StartNew",
          "ThreadPool.QueueUserWorkItem", "ThreadPool.UnsafeQueueUserWorkItem", "System.Threading.ThreadPool.QueueUserWorkItem"}
# Detectores que só leem arquivo de teste (o validador os mede nos testes da lista; os outros, só na produção).
DETECTORES_DE_TESTE = ("mock-agregado-lanca",)
# Sufixos de papel que a inferência agrupa; o mais longo que casar decide (CommandHandler antes de Handler).
SUFIXOS_PAPEL = ["CommandHandler", "QueryHandler", "DomainEventHandler", "IntegrationEventHandler", "EventHandler",
                 "NotificationHandler", "Handler", "Command", "Query", "DomainEvent", "IntegrationEvent", "Event",
                 "Notification", "Consumer", "Producer", "Publisher", "Worker", "Job", "Validator", "Repository",
                 "Service", "Controller", "Endpoint", "Endpoints", "Behavior", "Behaviour", "Middleware", "Filter",
                 "Specification", "Mapper", "Profile", "Client", "Gateway", "Adapter", "Options", "Settings", "Dto",
                 "Request", "Response", "ViewModel", "Hub", "HealthCheck", "Factory", "Policy", "Configuration",
                 "Interceptor", "Seeder", "Module"]
MIN_MEMBROS_CONTRATO = 5
MIN_COBERTURA_CONTRATO = 0.7
BASE_DO_NOME = "I{Nome}"  # a classe implementa a interface com o próprio nome: PedidoService : IPedidoService
RE_TESTE_ARQUIVO = re.compile(r"(^|/)(tests?|__tests__|specs?)/|(^|/)[^/]*\.Tests?/|(?-i:Tests?\.cs)$", re.I)
CONFIG_PADRAO = {
    "concreto_sufixos": ["Service", "Repository", "Query", "Client", "Adapter", "Provider"],
    "mensageria_sdks": ["RabbitMQ.Client", "Amazon.SimpleNotificationService", "Amazon.SQS", "Confluent.Kafka"],
    "mensageria_pacote": [],
    "erro_metodos_sem_campo": ["AddError", "AddErro", "AddNotification", "AddNotificacao", "AdicionarErro",
                               "AdicionarNotificacao", "AddValidationError", "Notificar"],
    "erro_metodos_resposta": ["BadRequest", "UnprocessableEntity", "Conflict"],
    "erro_envelope": ["ValidationProblem", "ProblemDetails", "ValidationProblemDetails"],
    "erro_metodos_validacao": ["Validate", "Validar", "Valida", "ValidateInput"],
    "broker_receptores": ["bus", "publishendpoint", "sendendpoint", "producer", "produtor", "topic", "topico", "queue",
                          "fila", "sns", "sqs", "servicebus", "kafka", "rabbit", "channel", "canal", "cappublisher",
                          "eventbus", "mensageria", "broker"],
    "agregado_sufixos": ["Aggregate", "Agregado"],
    "persistencia_excecoes": ["DbUpdateException", "DbUpdateConcurrencyException", "DbException", "PostgresException",
                              "NpgsqlException", "SqlException", "MySqlException", "OracleException", "SqliteException"],
}
BROKER_METODOS = {"Publish", "PublishAsync", "Send", "SendAsync", "Produce", "ProduceAsync", "BasicPublish",
                  "BasicPublishAsync", "SendMessageAsync", "SendMessagesAsync", "PublishBatch", "PublishBatchAsync",
                  "Publicar", "PublicarAsync", "Enviar", "EnviarAsync"}
TIPOS_ASSINCRONOS = re.compile(r"^(?:System\.Threading\.Tasks\.)?(?:Task|ValueTask)(?:<.*>)?$|"
                               r"^(?:System\.Collections\.Generic\.)?IAsyncEnumerable<")
# Parâmetro que carrega o token: HttpContext (RequestAborted), ConsumeContext<T>, IJobExecutionContext e afins. Lista
# fechada: `CatalogContext` é DbContext do EF, não carrega token nenhum.
RE_CONTEXTO_COM_TOKEN = re.compile(r"^I?(?:Http|Consume|ServerCall|MessageHandler|JobExecution|Perform|EndpointFilterInvocation|"
                                   r"Action|ActionExecuting|ResourceExecuting|ResultExecuting|Exception|AuthorizationFilter|"
                                   r"HubCaller|HubInvocation|PageHandlerExecuting|Saga|BehaviorContext)Context$|"
                                   r"^IJobCancellationToken$|^PerformContext$")
ACEITAM_TOKEN = {
    "ToListAsync", "ToArrayAsync", "FirstAsync", "FirstOrDefaultAsync", "SingleAsync", "SingleOrDefaultAsync",
    "LastAsync", "LastOrDefaultAsync", "AnyAsync", "AllAsync", "CountAsync", "LongCountAsync", "SumAsync", "MinAsync",
    "MaxAsync", "AverageAsync", "ToDictionaryAsync", "ToHashSetAsync", "ContainsAsync", "ForEachAsync", "LoadAsync",
    "FindAsync", "SaveChangesAsync", "ExecuteUpdateAsync", "ExecuteDeleteAsync", "ExecuteSqlAsync", "ExecuteSqlRawAsync",
    "ExecuteSqlInterpolatedAsync", "BeginTransactionAsync", "CommitAsync", "RollbackAsync", "GetAsync", "PostAsync",
    "PutAsync", "DeleteAsync", "PatchAsync", "GetStringAsync", "GetStreamAsync", "GetByteArrayAsync",
    "GetFromJsonAsync", "PostAsJsonAsync", "PutAsJsonAsync", "PatchAsJsonAsync", "DeleteFromJsonAsync",
    "ReadAsStringAsync", "ReadFromJsonAsync", "ReadAsStreamAsync", "ReadAsByteArrayAsync", "ValidateAsync",
    "ValidateAndThrowAsync"}
RE_MENSAGEIRO = re.compile(r"(?i)mediat|sender|publisher|bus|endpoint")
DETECTORES_DE_TOKEN = ("token-de-cancelamento", "token-descartado")
# SQL bruto: o *Raw recebe string pronta — interpolar ou concatenar valor nele é injeção.
SQL_TEXTO_PRONTO = {"FromSqlRaw", "ExecuteSqlRaw", "ExecuteSqlRawAsync", "SqlQueryRaw"}
# Recebem FormattableString no EF Core: o $"" direto vira parâmetro; concatenar rebaixa a string (RawSqlString no EF
# Core 2/3). No EF6 (System.Data.Entity) SqlQuery/ExecuteSqlCommand só têm string: até o $"" é injeção.
SQL_FORMATAVEL = {"FromSql", "FromSqlInterpolated", "ExecuteSql", "ExecuteSqlAsync", "ExecuteSqlInterpolated",
                  "ExecuteSqlInterpolatedAsync", "SqlQuery", "ExecuteSqlCommand", "ExecuteSqlCommandAsync"}
SQL_EF6 = {"SqlQuery", "ExecuteSqlCommand", "ExecuteSqlCommandAsync"}
SQL_DAPPER_ADO = re.compile(r"^(?:Query|QueryAsync|QueryFirst\w*|QuerySingle\w*|QueryMultiple\w*|Execute|ExecuteAsync|"
                            r"ExecuteScalar\w*|ExecuteReader\w*)$")
COMANDOS_ADO = {"SqlCommand", "NpgsqlCommand", "MySqlCommand", "OracleCommand", "SqliteCommand", "SQLiteCommand",
                "OleDbCommand", "OdbcCommand", "SqlDataAdapter", "NpgsqlDataAdapter", "MySqlDataAdapter",
                "OracleDataAdapter"}
RE_PARECE_SQL = re.compile(r"(?i)\b(?:select|insert\s+into|update|delete\s+from|merge|exec|execute|from|where|values|"
                           r"join|order\s+by|group\s+by)\b")
LITERAIS_TEXTO = {"string_literal", "verbatim_string_literal", "raw_string_literal", "character_literal",
                  "integer_literal"}
RE_TOKEN_NO_ARGUMENTO = re.compile(r"CancellationToken|RequestAborted|stoppingToken|ConnectionAborted|ShutdownToken")
# No token-descartado (conserto local) o nome genérico só conta no receptor que certamente aceita o token: o
# GetAsync de um repositório do projeto pode não ter o parâmetro, e pôr o parâmetro já é mudar contrato.
RECEPTOR_QUE_ACEITA = (
    ({"GetAsync", "PostAsync", "PutAsync", "DeleteAsync", "PatchAsync", "GetStringAsync", "GetStreamAsync",
      "GetByteArrayAsync", "GetFromJsonAsync", "PostAsJsonAsync", "PutAsJsonAsync", "PatchAsJsonAsync",
      "DeleteFromJsonAsync"}, re.compile(r"(?i)http|client|cliente")),
    ({"ReadAsStringAsync", "ReadFromJsonAsync", "ReadAsStreamAsync", "ReadAsByteArrayAsync"}, re.compile(r"^Content$")),
    ({"BeginTransactionAsync"}, re.compile(r"^Database$")),
    ({"CommitAsync", "RollbackAsync"}, re.compile(r"(?i)transa")),
    ({"ValidateAsync", "ValidateAndThrowAsync"}, re.compile(r"(?i)validat|validad")),
    ({"Send", "Publish", "SendAsync", "PublishAsync"}, re.compile(r"(?i)mediat|sender|publishendpoint|sendendpoint|^_?bus$")),
)
# Receptor que é contrato do projeto (repositório, serviço, gerente): a assinatura dele decide, e mudá-la não é local.
RE_RECEPTOR_DO_PROJETO = re.compile(r"(?i)repo|reposit|service|servic|manager|gerenciador|gateway|facade|fachada|"
                                    r"provider|provedor|store$|eventbus")
_FATOS: dict[str, dict] = {}


def fatos_do_repositorio(raiz: Path | None) -> dict:
    """O que só o repositório inteiro responde: há outbox? o EF repete comandos (EnableRetryOnFailure)?

    `git grep` nos .cs, uma vez por raiz e por processo. Sem git, nada é afirmado (dicionário vazio)."""
    if raiz is None:
        return {}
    chave = str(Path(raiz).resolve())
    if chave in _FATOS:
        return _FATOS[chave]
    import subprocess
    def tem(padrao: str) -> bool:
        try:
            r = subprocess.run(["git", "grep", "-l", "-E", padrao, "--", "*.cs"], cwd=raiz, capture_output=True)
        except OSError:
            return False
        return r.returncode == 0 and bool(r.stdout.strip())
    def tem_juntos(*padroes: str) -> bool:
        argumentos = ["git", "grep", "-l", "-E", "--all-match"]
        for padrao in padroes:
            argumentos += ["-e", padrao]
        try:
            r = subprocess.run(argumentos + ["--", "*.cs"], cwd=raiz, capture_output=True)
        except OSError:
            return False
        return r.returncode == 0 and bool(r.stdout.strip())
    def trechos(padrao: str) -> str:
        try:
            return subprocess.run(["git", "grep", "-h", "-o", "-E", padrao, "--", "*.cs"], cwd=raiz, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace").stdout
        except OSError:
            return ""
    hubs = trechos(r"Hub(Context)?\s*<\s*(\w+\s*,\s*)?\w+\s*>")
    registros = trechos(r"(AddSingleton|AddHostedService)\s*<[^<>()]+>|AddSingleton\s*\(\s*typeof\s*\([^)]*\)\s*,\s*"
                        r"typeof\s*\(\s*[\w.]+")
    _FATOS[chave] = {
        "outbox": tem(r"AddEntityFrameworkOutbox|UseBusOutbox|EnableOutbox\(|AddMongoDbOutbox|UseEntityFrameworkOutbox|"
                      r"IntegrationEventLog|AddCap\(|ICapPublisher|AddOutbox|UseDurableOutbox|PersistMessagesWith"),
        "singletons": sorted({nome for trecho in registros.splitlines() if (nome := _implementacao_registrada(trecho))}),
        "retry_sql": tem(r"EnableRetryOnFailure"),
        "split_global": tem(r"UseQuerySplittingBehavior\(\s*QuerySplittingBehavior\.SplitQuery"),
        "notracking_global": tem(r"UseQueryTrackingBehavior\(\s*QueryTrackingBehavior\.NoTracking|"
                                 r"QueryTrackingBehavior\s*=\s*QueryTrackingBehavior\.NoTracking"),
        "clientes_signalr": sorted({m.group(1) for m in re.finditer(r"<\s*(?:\w+\s*,\s*)?(\w+)\s*>", hubs)
                                    if m.group(1).startswith("I")}),
        "metricas_global": tem(r"global\s+using\s+System\.Diagnostics\.Metrics\s*;"),
        "limite_por_endpoint": tem(r"RequireRateLimiting|EnableRateLimiting"),
        "limite_por_usuario": tem_juntos(r"RateLimitPartition|PartitionedRateLimiter",
                                         r"\.User\??\.(Identity|FindFirst|Claims|GetUserId|IsInRole)"),
    }
    return _FATOS[chave]


def _implementacao_registrada(trecho: str) -> str:
    """`AddSingleton<IX, X>`, `AddSingleton<X>`, `AddHostedService<X>` e `AddSingleton(typeof(IX), typeof(X)` → `X`."""
    _, separador, resto = trecho.partition("<") if "<" in trecho else trecho.partition("(")
    nomes = [n for n in re.findall(r"[\w.]+", resto) if n != "typeof"] if separador else []
    return nomes[-1].split(".")[-1] if nomes else ""


RE_RETORNO_TEXTO = re.compile(r"^(?:Task<|ValueTask<)?(?:string\??|(?:IEnumerable|IList|IReadOnlyList|IReadOnlyCollection|"
                              r"ICollection|List)<string\??>|string\[\])>?$")
ESCOPO_PADRAO = "**/*.cs"
RE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,59}$")
# Composition root: Program/Startup, *Module.cs, DependencyInjection, ServiceCollectionExtensions —
# o mesmo critério da régua de camadas. Dentro de qualquer arquivo, método `Add*` é registro.
RE_COMPOSICAO = re.compile(r"(^|/)(Program|Startup)\.cs$|DependencyInjection|(^|[/.])IoC([/.]|$)|Module\.cs$|"
                           r"ServiceCollectionExtensions", re.I)
LOCALIZADORES = {"GetRequiredService", "GetService", "GetKeyedService", "GetRequiredKeyedService", "GetServices"}
TIPOS_TAREFA = re.compile(r"^(System\.Threading\.Tasks\.)?(Task|ValueTask)(<.*>)?$")


class RegraInvalida(Exception):
    pass


# reforma: novo ou tocado, o arquivo inteiro cumpre (padrão). nao-piora: arquivo novo cumpre inteiro; existente
# tocado não pode aumentar as ocorrências — é o regime das regras recomendadas, que chegam num legado que já viola.
REGIMES = ("reforma", "nao-piora")
ARQUIVO_RECOMENDADAS = "regras-recomendadas.json"


# ---------------------------------------------------------------- registro
def _decisoes(pasta: Path) -> dict:
    caminho = pasta / "decisoes-arquitetura.json"
    if not caminho.exists():
        return {"canonicos": {}}
    return json.loads(caminho.read_text(encoding="utf-8-sig"))


def _gravar(pasta: Path, decisoes: dict) -> None:
    caminho = pasta / "decisoes-arquitetura.json"
    temporario = caminho.with_suffix(".json.tmp")
    temporario.write_text(json.dumps(decisoes, ensure_ascii=False, indent=1), encoding="utf-8")
    temporario.replace(caminho)


RE_NAO_E_PESSOA = re.compile(r"(?i)\?*|humano|(?:agente|kiro)\b.*|claude(?:\s+(?:code|ai|agent\w*|opus|sonnet|haiku)\b.*)?")


def e_pessoa(quem: str | None) -> bool:
    """O nome que assina uma decisão é de gente: `Claudete` é; `Claude` e `agente-x` não."""
    return not RE_NAO_E_PESSOA.fullmatch((quem or "").strip())


def _quem_humano(quem: str | None) -> str:
    quem = (quem or "").strip()
    if not e_pessoa(quem):
        raise RegraInvalida("regra de arquitetura é decisão humana: --quem <nome da pessoa que decidiu> é "
                            "obrigatório (nunca um agente)")
    return quem


def registrar(pasta: Path, id_regra: str, detector: str | None, titulo: str, conserto: str, quem: str | None,
              escopo: str | None = None, data: str | None = None, parametros: dict | None = None) -> dict:
    """Grava (ou substitui) a regra `id_regra`. Recusa detector fora do catálogo e regra sem `quem` humano.

    `detector=None` registra a regra como COBRADA NO PLANO: existe oficialmente em decisoes-arquitetura.json, aparece
    na seção 8, no `--regras` e na Checagem da constituição do /reuso, mas nenhum validador a mede ainda."""
    quem = _quem_humano(quem)
    parametros = dict(parametros or {})
    if detector == "contrato-papel":
        if not parametros.get("sufixos"):
            raise RegraInvalida("contrato de papel precisa do sufixo do papel (ex.: Handler)")
        if not (parametros.get("bases") or parametros.get("sealed") or parametros.get("record")):
            raise RegraInvalida("contrato de papel precisa de ao menos uma exigência: bases, sealed ou record")
    if parametros.get("regime", "reforma") not in REGIMES:
        raise RegraInvalida(f"regime '{parametros.get('regime')}' não existe; os regimes são: {', '.join(REGIMES)}")
    if parametros.get("regime") == "reforma":
        parametros.pop("regime")
    if not RE_ID.match(id_regra or ""):
        raise RegraInvalida("id da regra: minúsculas, dígitos e hífen (ex.: sem-service-locator)")
    if detector is not None and detector not in DETECTORES:
        raise RegraInvalida(f"detector '{detector}' não existe; os detectores são: {', '.join(DETECTORES)}")
    if not (titulo or "").strip() or not (conserto or "").strip():
        raise RegraInvalida("título e conserto são obrigatórios: o conserto é o que o agente aplica ao reformar")
    regra = {"id": id_regra, "titulo": titulo.strip(), "escopo": (escopo or ESCOPO_PADRAO).strip(),
             "detector": detector, "cobranca": "detector" if detector else "plano", "conserto": conserto.strip(), "quem": quem,
             "data": data or datetime.now(timezone.utc).strftime("%Y-%m-%d"), "ativa": True, **parametros}
    decisoes = _decisoes(pasta)
    decisoes.setdefault("regras", {})[id_regra] = regra
    _gravar(pasta, decisoes)
    return regra


def aplicar_recomendadas(pasta: Path, quem: str | None, recomendadas: dict | None = None) -> tuple[list[dict], list[str]]:
    """Registra as regras de `regras-recomendadas.json` em nome de `quem`. Nunca sobrescreve: id já registrado (ativa
    ou desativada) fica como está, e detector que outra regra já mede também — o token-descartado cede ao estrito.

    Devolve (registradas, mantidas com o motivo)."""
    quem = _quem_humano(quem)
    if recomendadas is None:
        caminho = pasta / ARQUIVO_RECOMENDADAS
        if not caminho.exists():
            raise RegraInvalida(f"{ARQUIVO_RECOMENDADAS} ausente em {pasta} — reinstale o harness")
        recomendadas = json.loads(caminho.read_text(encoding="utf-8-sig"))
    existentes = _decisoes(pasta).get("regras") or {}
    medidos = {r.get("detector") for r in existentes.values() if r.get("detector")}
    if "token-de-cancelamento" in medidos:
        medidos.add("token-descartado")
    registradas, mantidas = [], []
    for item in recomendadas.get("regras", []):
        if item["id"] in existentes:
            estado = "ativa" if existentes[item["id"]].get("ativa", True) else "desativada"
            mantidas.append(f"{item['id']}: já registrada ({estado}), mantida como está")
            continue
        if item["detector"] in medidos:
            mantidas.append(f"{item['id']}: o detector {item['detector']} já é medido por outra regra do time")
            continue
        regime = item.get("regime") or recomendadas.get("regime") or "reforma"
        registradas.append(registrar(pasta, item["id"], item["detector"], item["titulo"], item["conserto"], quem,
                                     item.get("escopo"), parametros={"regime": regime, "origem": "recomendada"}))
        medidos.add(item["detector"])
    return registradas, mantidas


def desativar(pasta: Path, id_regra: str, quem: str | None) -> dict:
    quem = _quem_humano(quem)
    decisoes = _decisoes(pasta)
    regra = decisoes.get("regras", {}).get(id_regra)
    if regra is None:
        raise RegraInvalida(f"regra '{id_regra}' não está registrada")
    regra.update({"ativa": False, "desativada_por": quem,
                  "desativada_em": datetime.now(timezone.utc).strftime("%Y-%m-%d")})
    _gravar(pasta, decisoes)
    return regra


def regras(pasta: Path, so_ativas: bool = True) -> list[dict]:
    try:
        todas = list((_decisoes(pasta).get("regras") or {}).values())
    except (OSError, json.JSONDecodeError):
        return []
    return [r for r in todas if r.get("detector") in DETECTORES and (r.get("ativa", True) or not so_ativas)]


def regras_do_plano(pasta: Path, so_ativas: bool = True) -> list[dict]:
    """Regras registradas sem detector: o plano e a Checagem da constituição as cobram; o validador não as mede."""
    try:
        todas = list((_decisoes(pasta).get("regras") or {}).values())
    except (OSError, json.JSONDecodeError):
        return []
    return [r for r in todas if r.get("cobranca") == "plano" and (r.get("ativa", True) or not so_ativas)]


def config_regras(config: dict | None, raiz: Path | None = None) -> dict:
    """Listas dos detectores (validacao.json → "regras" sobre o padrão) e, com a raiz, os fatos do repositório."""
    proprio = (config or {}).get("regras") or {}
    cfg = {chave: list(proprio.get(chave, padrao)) for chave, padrao in CONFIG_PADRAO.items()}
    if raiz is not None:
        cfg["_fatos"] = fatos_do_repositorio(raiz)
        cfg["_raiz"] = str(Path(raiz).resolve())
    return cfg


# ---------------------------------------------------------------- escopo
def _casa(caminho: str, padrao: str) -> bool:
    from fnmatch import fnmatchcase
    caminho, padrao = caminho.replace("\\", "/").removeprefix("./").lower(), padrao.replace("\\", "/").lower()
    variantes = {padrao}
    while padrao.startswith("**/"):
        padrao = padrao[3:]
        variantes.add(padrao)
    return any(fnmatchcase(caminho, v) for v in variantes)


def aplica(regra: dict, caminho: str) -> bool:
    escopos = [e.strip() for e in str(regra.get("escopo") or ESCOPO_PADRAO).split(",") if e.strip()]
    return caminho.lower().endswith(".cs") and any(_casa(caminho, e) for e in escopos)


# ---------------------------------------------------------------- contrato por papel
def forma_base(texto: str) -> str:
    """`Ns.IRequestHandler<CriarPedido, Result<Guid>>` → `IRequestHandler<,>`: nome simples e aridade genérica."""
    t = re.sub(r"\s+", "", texto or "").removeprefix("global::")
    if "<" not in t:
        return t.split(".")[-1]
    nome, argumentos = t.split("<", 1)
    profundidade, virgulas = 0, 0
    for c in argumentos[:-1]:
        profundidade += c == "<"
        profundidade -= c == ">"
        virgulas += c == "," and profundidade == 0
    return f"{nome.split('.')[-1]}<{',' * virgulas}>"


def sufixo_do_papel(nome: str, sufixos: list[str] | None = None) -> str | None:
    """O sufixo de papel mais longo que termina o nome (sem ser o nome inteiro)."""
    candidatos = [s for s in (sufixos or SUFIXOS_PAPEL) if nome.endswith(s) and nome != s]
    return max(candidatos, key=len) if candidatos else None


def _formas_das_bases(nome: str, bases: list[str]) -> set[str]:
    formas = {forma_base(b) for b in bases}
    if f"I{nome}" in formas:
        formas = (formas - {f"I{nome}"}) | {BASE_DO_NOME}
    return formas


def cumpre_contrato(nome: str, bases: list[str], declaracao: str, modificadores: list[str], contrato: dict) -> list[str]:
    """O que falta ao tipo para cumprir o contrato; vazio quando cumpre."""
    faltas = []
    exigidas = contrato.get("bases") or []
    if exigidas and not (_formas_das_bases(nome, bases) & set(exigidas)):
        faltas.append("base " + " ou ".join(b.replace(BASE_DO_NOME, f"I{nome}") for b in exigidas))
    if contrato.get("record") and declaracao != "record_declaration":
        faltas.append("record")
    if contrato.get("sealed") and declaracao == "class_declaration" and "sealed" not in modificadores:
        faltas.append("sealed")
    return faltas


def propor_contratos(nos: list[dict]) -> list[dict]:
    """Convenção dominante de cada papel no próprio repositório — proposta para o humano ratificar.

    Papel = sufixo do nome. Entra o tipo de produção C# de topo (classe, record, struct), nem abstrato
    nem estático, fora de teste e de código gerado. Proposta só com ≥5 membros e exigência que cobre
    ≥70% deles. Bases: toda forma presente em ≥10% dos membros (mínimo 2, até 4 alternativas) — um
    sufixo pode juntar papéis (`*Handler` de comando, de query e de evento) e cada um traz a sua base."""
    from estrutura_codigo import gerado
    tipos_por_id = {n["id"] for n in nos if n.get("tipo_declaracao_cs")}
    grupos: dict[str, list[dict]] = {}
    for n in nos:
        arquivo = (n.get("arquivo") or "").replace("\\", "/")
        if (n.get("lang") != "cs" or n.get("tipo_declaracao_cs") not in ("class_declaration", "record_declaration",
                                                                           "struct_declaration")
                or n.get("dono") in tipos_por_id or {"abstract", "static"} & set(n.get("modifiers") or [])
                or RE_TESTE_ARQUIVO.search(arquivo) or gerado(arquivo)):
            continue
        nome = re.sub(r"<.*$", "", n.get("nome") or n["id"].split(".")[-1])
        sufixo = sufixo_do_papel(nome)
        if sufixo:
            grupos.setdefault(sufixo, []).append({"nome": nome, "bases": n.get("bases") or [],
                                                  "declaracao": n["tipo_declaracao_cs"],
                                                  "modificadores": n.get("modifiers") or []})
    propostas = []
    for sufixo, membros in sorted(grupos.items()):
        if len(membros) < MIN_MEMBROS_CONTRATO:
            continue
        total = len(membros)
        formas = [_formas_das_bases(m["nome"], m["bases"]) for m in membros]
        contagem: dict[str, int] = {}
        for conjunto in formas:
            for forma in conjunto:
                contagem[forma] = contagem.get(forma, 0) + 1
        escolhidas, cobertos = [], set()
        for forma, quantos in sorted(contagem.items(), key=lambda x: (-x[1], x[0])):
            if quantos < max(2, total * 0.1) or len(escolhidas) == 4:
                break
            escolhidas.append(forma)
            cobertos |= {i for i, conjunto in enumerate(formas) if forma in conjunto}
        contrato: dict = {"sufixos": [sufixo]}
        if escolhidas and len(cobertos) / total >= MIN_COBERTURA_CONTRATO:
            contrato["bases"] = escolhidas
            contrato["cobertura_bases"] = round(len(cobertos) / total, 2)
        classes = [m for m in membros if m["declaracao"] == "class_declaration"]
        if classes and sum("sealed" in m["modificadores"] for m in classes) / len(classes) >= MIN_COBERTURA_CONTRATO:
            contrato["sealed"] = True
        if sum(m["declaracao"] == "record_declaration" for m in membros) / total >= MIN_COBERTURA_CONTRATO:
            contrato["record"] = True
        if not (contrato.get("bases") or contrato.get("sealed") or contrato.get("record")):
            continue
        fora = list(dict.fromkeys(m["nome"] for m in membros
                                  if cumpre_contrato(m["nome"], m["bases"], m["declaracao"], m["modificadores"], contrato)))
        propostas.append({**contrato, "sufixo": sufixo, "membros": total, "fora": fora})
    return propostas


def descrever_contrato(contrato: dict) -> str:
    partes = []
    if contrato.get("bases"):
        partes.append("implementa " + " ou ".join(f"`{b}`" for b in contrato["bases"]))
    if contrato.get("sealed"):
        partes.append("`sealed`")
    if contrato.get("record"):
        partes.append("`record`")
    return ", ".join(partes)


# ---------------------------------------------------------------- detectores
def _texto(no, src: bytes) -> str:
    return src[no.start_byte:no.end_byte].decode("utf-8", errors="replace") if no is not None else ""


def _nos(no):
    yield no
    for filho in no.children:
        yield from _nos(filho)


def _ancestrais(no):
    pai = no.parent
    while pai is not None:
        yield pai
        pai = pai.parent


def _metodo_que_contem(no):
    while no is not None and no.type not in ("method_declaration", "local_function_statement",
                                             "constructor_declaration", "property_declaration"):
        no = no.parent
    return no


def _nome_simples(tipo: str) -> str:
    return re.sub(r"<.*$", "", tipo).split(".")[-1].strip()


def _no_composition_root(no, src: bytes, composicao_arquivo: bool) -> bool:
    if composicao_arquivo:
        return True
    metodo = _metodo_que_contem(no)
    return metodo is not None and _texto(metodo.child_by_field_name("name"), src).startswith("Add")


def _linha(no) -> int:
    return no.start_point[0] + 1


def _tarefas_locais(metodo, src: bytes) -> set[str]:
    """Variáveis que a sintaxe prova serem Task/ValueTask: tipo declarado ou `= XAsync(...)`/`Task.Run(...)`."""
    nomes = set()
    if metodo is None:
        return nomes
    for no in _nos(metodo):
        if no.type == "variable_declaration":
            tipo = _texto(no.child_by_field_name("type"), src)
            for decl in (c for c in no.children if c.type == "variable_declarator"):
                valor = next((c for c in decl.children if c.type.endswith("expression")), None)
                if TIPOS_TAREFA.match(tipo) or (valor is not None and _e_tarefa(valor, src, set())):
                    nomes.add(_texto(decl.child_by_field_name("name"), src))
        elif no.type == "parameter" and TIPOS_TAREFA.match(_texto(no.child_by_field_name("type"), src)):
            nomes.add(_texto(no.child_by_field_name("name"), src))
    return nomes


def _e_tarefa(no, src: bytes, locais: set[str]) -> bool:
    if no.type == "invocation_expression":
        funcao = _texto(no.child_by_field_name("function"), src)
        nome = re.sub(r"<.*$", "", funcao).split(".")[-1]
        return nome.endswith("Async") or funcao in ("Task.Run", "Task.WhenAll", "Task.WhenAny", "Task.Delay",
                                                    "Task.FromResult")
    if no.type == "identifier":
        return _texto(no, src) in locais
    if no.type == "parenthesized_expression":
        return any(_e_tarefa(c, src, locais) for c in no.children)
    return False


def _parametros(metodo, src: bytes) -> list[tuple[str, str]]:
    lista = metodo.child_by_field_name("parameters")
    return [(_texto(p.child_by_field_name("type"), src), _texto(p.child_by_field_name("name"), src))
            for p in (lista.children if lista is not None else []) if p.type == "parameter"]


def _fontes_de_token(metodo, src: bytes) -> list[str]:
    """Nomes pelos quais o método alcança um token: parâmetro CancellationToken ou contexto que o carrega."""
    return [nome for tipo, nome in _parametros(metodo, src)
            if _nome_simples(tipo) == "CancellationToken" or RE_CONTEXTO_COM_TOKEN.search(_nome_simples(tipo))]


def _expressao_do_token(metodo, src: bytes) -> str:
    """Como escrever o token a repassar: o parâmetro, ou a propriedade do contexto que o carrega."""
    for tipo, nome in _parametros(metodo, src):
        simples = _nome_simples(tipo)
        if simples == "CancellationToken":
            return nome
        if RE_CONTEXTO_COM_TOKEN.search(simples):
            if simples == "HttpContext":
                return f"{nome}.RequestAborted"
            if simples == "IJobCancellationToken":
                return f"{nome}.ShutdownToken"
            return f"{nome}.CancellationToken"
    return "o token"


def _sem_token(metodo, src: bytes) -> str | None:
    nome = _texto(metodo.child_by_field_name("name"), src)
    modificadores = {_texto(c, src) for c in metodo.children if c.type == "modifier"}
    if "override" in modificadores or nome in ("Main", "DisposeAsync", "Dispose"):
        return None
    retorno = _texto(metodo.child_by_field_name("returns") or metodo.child_by_field_name("type"), src).replace(" ", "")
    if not TIPOS_ASSINCRONOS.match(retorno) or _fontes_de_token(metodo, src):
        return None
    corpo = metodo.child_by_field_name("body")
    if corpo is not None:
        # A renderização do Blazor é assíncrona, mas não tem token para receber.
        chamadas = [re.sub(r"<.*$", "", _texto(n.child_by_field_name("function"), src)) for n in _nos(corpo) if n.type == "invocation_expression"]
        de_tela = [c for c in chamadas if re.search(r"(?:Dispatcher\.InvokeAsync|RenderComponentAsync)$", c)]
        faz_io = any(c.endswith("Async") for c in chamadas if c not in de_tela) or \
            sum(n.type == "await_expression" for n in _nos(corpo)) > len(de_tela)
        if not faz_io:
            return None
    return (f"{nome} é assíncrono e faz I/O sem CancellationToken: receba o token como último parâmetro e repasse "
            "até o I/O (o token nasce na porta: action, consumer, job, worker)")


def _token_nao_repassado(no, src: bytes, estrito: bool = True) -> str | None:
    funcao = no.child_by_field_name("function")
    if funcao is None or funcao.type != "member_access_expression":
        return None
    nome = re.sub(r"<.*$", "", _texto(funcao.child_by_field_name("name"), src))
    receptor = _texto(funcao.child_by_field_name("expression"), src).split(".")[-1]
    if nome not in ACEITAM_TOKEN and not (nome in ("Send", "Publish", "SendAsync", "PublishAsync")
                                          and RE_MENSAGEIRO.search(receptor)):
        return None
    if not estrito and (RE_RECEPTOR_DO_PROJETO.search(receptor) or any(
            nome in nomes and not padrao.search(receptor) for nomes, padrao in RECEPTOR_QUE_ACEITA)):
        return None
    metodo = _metodo_que_contem(no)
    if metodo is None or metodo.type != "method_declaration":
        return None
    fontes = _fontes_de_token(metodo, src)
    if not fontes:
        return None
    argumentos = _texto(no.child_by_field_name("arguments"), src)
    if re.search(r"(?i)\b(?:cancel\w*|ct|token)\s*:\s*default\b", argumentos):
        return None  # o argumento já é acusado como token descartado
    if RE_TOKEN_NO_ARGUMENTO.search(argumentos) or any(re.search(rf"\b{re.escape(f)}\b", argumentos) for f in fontes):
        return None
    return f"token não repassado para {nome}: {_texto(no, src)[:70]} — passe {_expressao_do_token(metodo, src)}"


def _eh_nameof(no, src: bytes) -> bool:
    return no is not None and no.type == "invocation_expression" and \
        _texto(no.child_by_field_name("function"), src) == "nameof"


def _montagem(no, src: bytes, metodo, profundidade: int = 0) -> str | None:
    """'interpolação' / 'concatenação' / 'string.Format' quando a expressão monta texto com valor de fora; None se o
    texto é fixo (literal, nameof, Environment.NewLine) ou não dá para saber (parâmetro, campo, retorno de método)."""
    if no is None:
        return None
    t = no.type
    if t == "parenthesized_expression":
        return _montagem(no.named_children[0] if no.named_children else None, src, metodo, profundidade)
    if t == "interpolated_string_expression":
        valores = [next((v for v in c.named_children if v.type not in ("interpolation_brace", "interpolation_alignment_clause",
                                                                       "interpolation_format_clause")), None)
                   for c in no.children if c.type == "interpolation"]
        return "interpolação" if any(not _eh_nameof(v, src) for v in valores) else None
    if t == "binary_expression" and _texto(no.child_by_field_name("operator"), src) == "+":
        lados = [no.child_by_field_name("left"), no.child_by_field_name("right")]
        for lado in lados:
            if lado is None or lado.type in LITERAIS_TEXTO or _eh_nameof(lado, src) or \
                    _texto(lado, src).replace(" ", "") in ("Environment.NewLine", "System.Environment.NewLine"):
                continue
            if lado.type in ("binary_expression", "parenthesized_expression", "interpolated_string_expression"):
                interno = _montagem(lado, src, metodo, profundidade)
                if interno:
                    return interno
                continue
            return "concatenação"
        return None
    if t == "invocation_expression":
        funcao = _texto(no.child_by_field_name("function"), src).replace(" ", "")
        if funcao in ("string.Format", "String.Format", "System.String.Format", "string.Concat", "String.Concat"):
            return "string." + funcao.split(".")[-1]
        return None
    if t == "identifier" and metodo is not None and profundidade < 2:
        nome = _texto(no, src)
        corpo = metodo.child_by_field_name("body")
        for interno in (_nos(corpo) if corpo is not None else []):
            if interno.type == "variable_declarator" and _texto(interno.child_by_field_name("name"), src) == nome:
                declaracao = interno.parent
                tipo = _texto(declaracao.child_by_field_name("type"), src) if declaracao is not None else ""
                if _nome_simples(tipo) == "FormattableString":
                    return None
                filhos = list(interno.children)
                igual = next((i for i, c in enumerate(filhos) if c.type == "="), None)
                valor = filhos[igual + 1] if igual is not None and igual + 1 < len(filhos) else None
                if valor is not None and valor.type == "equals_value_clause":
                    valor = valor.named_children[0] if valor.named_children else None
                achado = _montagem(valor, src, metodo, profundidade + 1)
                if achado:
                    return f"{achado} em {nome}"
            elif interno.type == "assignment_expression" and _texto(interno.child_by_field_name("left"), src) == nome:
                operador = _texto(interno.child_by_field_name("operator"), src)
                direita = interno.child_by_field_name("right")
                if operador == "+=" and direita is not None and direita.type not in LITERAIS_TEXTO and \
                        not _eh_nameof(direita, src):
                    return f"{_montagem(direita, src, metodo, profundidade + 1) or 'concatenação'} em {nome}"
                achado = _montagem(direita, src, metodo, profundidade + 1) if operador == "=" else None
                if achado:
                    return f"{achado} em {nome}"
    return None


def _texto_sql(no, src: bytes, metodo) -> str:
    """Texto do SQL para conferir se parece SQL: o da expressão ou o da variável local que o guarda."""
    texto = _texto(no, src)
    if no is not None and no.type == "identifier" and metodo is not None:
        corpo = metodo.child_by_field_name("body")
        texto += " ".join(_texto(i, src) for i in (_nos(corpo) if corpo is not None else [])
                          if (i.type == "variable_declarator" and _texto(i.child_by_field_name("name"), src) == texto)
                          or (i.type == "assignment_expression" and _texto(i.child_by_field_name("left"), src) == texto))
    return texto


def _primeiro_argumento(no, src: bytes):
    lista = no.child_by_field_name("arguments")
    argumentos = [c for c in (lista.children if lista is not None else []) if c.type == "argument"]
    for argumento in argumentos:  # Dapper aceita sql: nomeado
        rotulo = next((c for c in argumento.children if c.type == "identifier"), None) \
            if any(c.type == ":" for c in argumento.children) else None
        if rotulo is not None and _texto(rotulo, src) in ("sql", "commandText", "cmdText"):
            return argumento.named_children[-1]
    return argumentos[0].named_children[-1] if argumentos and argumentos[0].named_children else None


def _so_nomes_do_projeto(no, src: bytes, fonte) -> bool:
    """O SQL só junta nome de tabela ou coluna que o projeto escreve: constante, configuração ou item de lista fechada."""
    alvo = no.child_by_field_name("right") if no.type == "assignment_expression" else _primeiro_argumento(no, src)
    achado = fonte.raiz.descendant_for_byte_range(alvo.start_byte, alvo.end_byte) if alvo is not None else None
    return achado is not None and fonte.so_nomes_do_projeto(achado)


def _sql_montado(no, src: bytes, ef6: bool) -> str | None:
    metodo = _metodo_que_contem(no)
    conserto = ("valor vira parâmetro: FromSql/SqlQuery/ExecuteSql com $\"\" no EF Core, @parametro no Dapper e no "
                "SqlCommand; nome de tabela ou coluna só de lista fechada, nunca do usuário")
    if no.type == "assignment_expression":
        esquerda = no.child_by_field_name("left")
        if esquerda is None or esquerda.type != "member_access_expression" or \
                _texto(esquerda.child_by_field_name("name"), src) != "CommandText":
            return None
        direita = no.child_by_field_name("right")
        operador = _texto(no.child_by_field_name("operator"), src)
        forma = _montagem(direita, src, metodo) or (
            "concatenação" if operador == "+=" and direita is not None and direita.type not in LITERAIS_TEXTO else None)
        return f"CommandText montado com {forma}: {conserto}" if forma else None
    if no.type == "object_creation_expression":
        tipo = _nome_simples(_texto(no.child_by_field_name("type"), src))
        if tipo not in COMANDOS_ADO:
            return None
        forma = _montagem(_primeiro_argumento(no, src), src, metodo)
        return f"new {tipo} com SQL montado por {forma}: {conserto}" if forma else None
    funcao = no.child_by_field_name("function")
    if funcao is None or funcao.type != "member_access_expression":
        return None
    nome = re.sub(r"<.*$", "", _texto(funcao.child_by_field_name("name"), src))
    argumento = _primeiro_argumento(no, src)
    if nome in SQL_TEXTO_PRONTO:
        forma = _montagem(argumento, src, metodo)
    elif nome in SQL_FORMATAVEL:
        forma = _montagem(argumento, src, metodo)
        if forma == "interpolação" and not (ef6 and nome in SQL_EF6):
            forma = None  # $"" direto vira FormattableString: o EF Core parametriza
    elif SQL_DAPPER_ADO.match(nome):
        forma = _montagem(argumento, src, metodo)
        if forma and not RE_PARECE_SQL.search(_texto_sql(argumento, src, metodo)):
            forma = None  # Execute/Query de outra coisa (estratégia, mediator): só conta texto com cara de SQL
    else:
        return None
    return f"{nome} com SQL montado por {forma}: {conserto}" if forma else None


# ---------------------------------------------------------------- despacho de agregado (catch morto, mock que lança)
LANCADORES_DE_MOCK = {"Throws", "ThrowsAsync", "ThrowsForAnyArgs", "ThrowsAsyncForAnyArgs"}
DEVOLVEDORES_DE_MOCK = {"Returns", "ReturnsAsync", "ReturnsLazily", "ReturnsForAnyArgs", "Do"}
RE_DEVOLVE_FALHA = re.compile(r"\bFromException\b|\bthrow\b")
RE_LOG = re.compile(r"(?i)(^|[._])log")


def _desembrulhar(no):
    """`await x`, `(x)` e `r = x` → x."""
    while no is not None and no.type in ("await_expression", "parenthesized_expression", "assignment_expression"):
        no = no.child_by_field_name("right") if no.type == "assignment_expression" else \
            (no.named_children[-1] if no.named_children else None)
    return no


def _sem_configure_await(no, src: bytes):
    while no is not None and no.type == "invocation_expression":
        funcao = no.child_by_field_name("function")
        if funcao is None or funcao.type != "member_access_expression" or \
                _texto(funcao.child_by_field_name("name"), src) != "ConfigureAwait":
            return no
        no = _desembrulhar(funcao.child_by_field_name("expression"))
    return no


def _tipo_da_variavel(metodo, nome: str, src: bytes) -> str:
    """Tipo que a sintaxe prova para a variável local ou o parâmetro `nome` (declarado ou `= new T(...)`)."""
    if metodo is None:
        return ""
    for no in _nos(metodo):
        if no.type == "parameter" and _texto(no.child_by_field_name("name"), src) == nome:
            return _texto(no.child_by_field_name("type"), src)
        if no.type == "variable_declaration":
            for decl in (c for c in no.children if c.type == "variable_declarator"):
                if _texto(decl.child_by_field_name("name"), src) != nome:
                    continue
                tipo = _texto(no.child_by_field_name("type"), src)
                if tipo != "var":
                    return tipo
                valor = next((c for c in decl.children if c.type == "object_creation_expression"), None)
                return _texto(valor.child_by_field_name("type"), src) if valor is not None else ""
    return ""


def _e_agregado(tipo: str, sufixos: list[str]) -> bool:
    nome = _nome_simples(tipo)
    return bool(nome) and any(nome.endswith(s) and nome != s for s in sufixos)


def _despacho_de_agregado(expressao, src: bytes, cfg: dict, metodo) -> str | None:
    """`await _mediator.Send(new XAggregate…, ct)` (com ConfigureAwait, atribuição ou return) → 'Send(XAggregate)'."""
    no = _sem_configure_await(_desembrulhar(expressao), src)
    if no is None or no.type != "invocation_expression":
        return None
    funcao = no.child_by_field_name("function")
    if funcao is None or funcao.type != "member_access_expression":
        return None
    nome_no = funcao.child_by_field_name("name")
    nome = re.sub(r"<.*$", "", _texto(nome_no, src))
    receptor = _texto(funcao.child_by_field_name("expression"), src).split(".")[-1]
    if nome not in ("Send", "SendAsync") or not RE_MENSAGEIRO.search(receptor):
        return None
    genericos = re.findall(r"<\s*([\w.]+)\s*>", _texto(nome_no, src))
    lista = no.child_by_field_name("arguments")
    argumento = next((c for c in (lista.named_children if lista is not None else []) if c.type == "argument"), None)
    valor = argumento.named_children[-1] if argumento is not None and argumento.named_children else None
    tipo = ""
    if valor is not None and valor.type == "object_creation_expression":
        tipo = _texto(valor.child_by_field_name("type"), src)
    elif valor is not None and valor.type == "identifier":
        tipo = _tipo_da_variavel(metodo, _texto(valor, src), src)
    elif valor is not None and valor.type == "cast_expression":
        tipo = _texto(valor.child_by_field_name("type"), src)
    candidatos = [tipo] + genericos
    achado = next((t for t in candidatos if _e_agregado(t, cfg.get("agregado_sufixos") or [])), None)
    return f"{nome}({_nome_simples(achado)})" if achado else None


def _neutro(instrucao, src: bytes, cfg: dict) -> bool:
    """Instrução que não lança exceção de persistência: log, return/break/continue vazios, flag com literal,
    montagem do próprio agregado."""
    t = instrucao.type
    if t in ("break_statement", "continue_statement", "empty_statement"):
        return True
    if t == "return_statement":
        return not instrucao.named_children
    if t == "expression_statement" and instrucao.named_children:
        expressao = instrucao.named_children[0]
        if expressao.type == "assignment_expression":
            direita = expressao.child_by_field_name("right")
            return direita is not None and direita.type.endswith("literal")
        if expressao.type == "invocation_expression":
            funcao = expressao.child_by_field_name("function")
            alvo = funcao.child_by_field_name("expression") if funcao is not None and \
                funcao.type == "member_access_expression" else None
            return alvo is not None and bool(RE_LOG.search(_texto(alvo, src)))
    if t == "local_declaration_statement":
        valores = [c for d in _nos(instrucao) if d.type == "variable_declarator" for c in d.children
                   if c.type.endswith("expression")]
        return bool(valores) and all(v.type == "object_creation_expression" and not any(
            n.type == "invocation_expression" for n in _nos(v)) and _e_agregado(
            _texto(v.child_by_field_name("type"), src), cfg.get("agregado_sufixos") or []) for v in valores)
    return False


def _so_despacha_agregado(bloco, src: bytes, cfg: dict, metodo) -> str | None:
    """O despacho, quando o bloco do try só despacha agregado (e faz o que não lança: log, montar o agregado)."""
    despachos = []
    for instrucao in (c for c in bloco.named_children if c.type != "comment"):
        expressao = None
        if instrucao.type in ("expression_statement", "return_statement") and instrucao.named_children:
            expressao = instrucao.named_children[0]
        elif instrucao.type == "local_declaration_statement":
            declaradores = [d for d in _nos(instrucao) if d.type == "variable_declarator"]
            valores = [c for c in (declaradores[0].children if len(declaradores) == 1 else [])
                       if c.type.endswith("expression")]
            expressao = valores[0] if valores else None
        despacho = _despacho_de_agregado(expressao, src, cfg, metodo) if expressao is not None else None
        if despacho:
            despachos.append(despacho)
        elif not _neutro(instrucao, src, cfg):
            return None
    return despachos[0] if despachos else None


def _excecao_de_persistencia(clausula, src: bytes, cfg: dict) -> str | None:
    """A exceção de persistência que o catch captura (pelo tipo ou pelo `when … is X`); None se não for dessas."""
    nomes = cfg.get("persistencia_excecoes") or []
    declaracao = next((c for c in clausula.children if c.type == "catch_declaration"), None)
    tipo = _nome_simples(_texto(declaracao.child_by_field_name("type"), src)) if declaracao is not None else ""
    if tipo in nomes:
        return tipo
    filtro = next((c for c in clausula.children if c.type == "catch_filter_clause"), None)
    if tipo in ("", "Exception") and filtro is not None:
        citada = next((n for n in nomes if re.search(rf"\b{n}\b", _texto(filtro, src))), None)
        if citada:
            return f"{tipo or 'Exception'} when … {citada}"
    return None


def _re_send_de_agregado_no_mock(sufixos: list[str]):
    alternativas = "|".join(re.escape(s) for s in sufixos) or "Aggregate"
    casador = (r"(?:It\s*\.\s*(?:IsAny|Is)|Arg\s*\.\s*(?:Compat\s*\.\s*)?(?:Any|Is)|A)\s*<\s*"
               rf"(?P<tipo>[\w.]*(?:{alternativas}))\s*>")
    return re.compile(r"\.\s*Send(?:Async)?\s*(?:<[^>()]*>)?\s*\(\s*" + casador)


def _mock_de_agregado_que_lanca(no, src: bytes, cfg: dict) -> str | None:
    funcao = no.child_by_field_name("function")
    if funcao is None or funcao.type != "member_access_expression":
        return None
    nome = re.sub(r"<.*$", "", _texto(funcao.child_by_field_name("name"), src))
    argumentos = _texto(no.child_by_field_name("arguments"), src)
    if nome not in LANCADORES_DE_MOCK and not (nome in DEVOLVEDORES_DE_MOCK and RE_DEVOLVE_FALHA.search(argumentos)):
        return None
    receptor = _texto(funcao.child_by_field_name("expression"), src)
    if nome == "Do" and not re.search(r"\bWhen\s*\(", receptor):
        return None
    sufixos = cfg.get("agregado_sufixos") or []
    casou = _re_send_de_agregado_no_mock(sufixos).search(receptor)
    tipo = casou.group("tipo") if casou else None
    if tipo is None:  # Send(agregado, …) com a variável declarada no teste
        variavel = re.search(r"\.\s*Send(?:Async)?\s*(?:<[^>()]*>)?\s*\(\s*(\w+)\s*[,)]", receptor)
        declarado = _tipo_da_variavel(_metodo_que_contem(no), variavel.group(1), src) if variavel else ""
        tipo = declarado if _e_agregado(declarado, sufixos) else None
    if tipo is None:
        return None
    return f"mediator lança ao receber {_nome_simples(tipo)} ({nome}): o handler real engole a exceção e nunca lança"


# ---------------------------------------------------------------- chave única sob filtro global
_INDICES: dict[tuple, tuple[dict, dict]] = {}


def _indices_do_repositorio(cfg: dict) -> tuple[dict, dict]:
    """(DbSets, índices conhecidos com o filtro de cada índice e os HasQueryFilter) do catálogo + informados.

    Lido uma vez por geração do catálogo e dos informados (o servidor MCP vive mais que uma extração)."""
    if "_indices" in cfg:
        return cfg["_indices"]
    raiz = cfg.get("_raiz")
    if not raiz:
        return {}, {}
    import consultas_codigo
    pasta = Path(raiz) / ".harness"
    marca = tuple((pasta / nome).stat().st_mtime_ns if (pasta / nome).exists() else 0
                  for nome in ("catalogo.json", consultas_codigo.ARQUIVO_INFORMADOS))
    if (raiz, marca) not in _INDICES:
        try:
            catalogo = json.loads((pasta / "catalogo.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            catalogo = {}
        _INDICES[(raiz, marca)] = (catalogo.get("dbsets") or {}, consultas_codigo.indices_conhecidos(catalogo, pasta))
    return _INDICES[(raiz, marca)]


def _chaves_sob_filtro(texto: str, cfg: dict) -> list[tuple[int, str]]:
    import consultas_codigo
    dbsets, conhecidos = _indices_do_repositorio(cfg)
    if not any(info.get("filtros_globais") for info in conhecidos.values()):
        return []
    achados = {}
    for consulta in consultas_codigo.consultas(texto, dbsets):
        mensagem = consultas_codigo.chave_sob_filtro(consulta, conhecidos)
        if mensagem:
            achados.setdefault(consulta["linha"], mensagem)
    return sorted(achados.items())


def _filtros_sobrescritos(texto: str, caminho: str) -> list[tuple[int, str]]:
    import consultas_codigo
    return [(f["linha"], f"HasQueryFilter de {f['entidade']} (`{f['condicao'][:80]}`) substitui o da linha "
                         f"{f['substitui']['linha']} (`{f['substitui']['condicao'][:80]}`), que deixa de valer")
            for f in consultas_codigo.filtros_sobrescritos(caminho, texto)]


INFRA_EM_MEMORIA = {
    "UseInMemoryDatabase": "EF Core InMemory fora de teste: não é banco (sem transação, sem restrição) e perde tudo ao "
                           "reiniciar",
    "AddInMemoryOutbox": "outbox em memória: segura a mensagem só enquanto o processo vive — não fecha com o commit nem "
                         "sobrevive ao restart",
    "UseInMemoryOutbox": "outbox em memória: segura a mensagem só enquanto o processo vive — não fecha com o commit nem "
                         "sobrevive ao restart",
    "UseInMemoryInboxOutbox": "inbox/outbox em memória: a deduplicação e a mensagem retida somem ao reiniciar",
    "InMemoryRepository": "saga com InMemoryRepository: a instância do processo some ao reiniciar e não é vista por outra "
                          "instância",
    "UsingInMemory": "transporte em memória: mensagem em trânsito some ao reiniciar e não sai do processo",
    "UseInMemoryStorage": "Hangfire em memória: job enfileirado ou agendado some ao reiniciar",
    "UseMemoryStorage": "Hangfire em memória: job enfileirado ou agendado some ao reiniciar",
}
TIPOS_EM_MEMORIA = {"InMemorySagaRepository": "saga em InMemorySagaRepository: a instância do processo some ao reiniciar"}
FILAS_EM_PROCESSO = {"CreateBounded", "CreateUnbounded", "CreateUnboundedPrioritized"}
COLECOES_MUTAVEIS = {"ConcurrentDictionary", "Dictionary", "ConcurrentQueue", "Queue", "ConcurrentBag", "ConcurrentStack",
                     "Stack", "List", "HashSet", "SortedDictionary", "SortedList", "SortedSet", "LinkedList",
                     "PriorityQueue", "BlockingCollection", "Collection", "ObservableCollection"}
MUTADORES = {"Add", "TryAdd", "AddOrUpdate", "TryUpdate", "Remove", "TryRemove", "Clear", "Enqueue", "Push", "Insert",
             "AddRange", "InsertRange", "RemoveAll", "RemoveAt", "RemoveRange", "RemoveWhere", "AddFirst", "AddLast"}
CHAVES_DE_REFLEXAO = {"Type", "MethodInfo", "PropertyInfo", "FieldInfo", "MemberInfo", "ConstructorInfo", "Assembly",
                      "ParameterInfo", "RuntimeTypeHandle"}
BASES_HOSPEDADAS = {"BackgroundService", "IHostedService", "IHostedLifecycleService"}
AVISO_ESTADO = ("some ao reiniciar ou no deploy, e cada instância tem o seu — estado de processo vai para o banco "
                "(cache reconstruível: registre a exceção)")


def _em_variavel_local(no) -> bool:
    for pai in _ancestrais(no):
        if pai.type == "local_declaration_statement":
            return True
        if pai.type in ("field_declaration", "property_declaration", "method_declaration", "constructor_declaration",
                        "local_function_statement", "lambda_expression", "return_statement", "argument"):
            return False
    return False


def _campo_alvo(expressao, src: bytes) -> str:
    """`_x`, `this._x` e `Classe._x` viram `_x`; qualquer outra expressão, ''."""
    if expressao is None:
        return ""
    if expressao.type == "identifier":
        return _texto(expressao, src)
    if expressao.type == "member_access_expression":
        dono = expressao.child_by_field_name("expression")
        if dono is not None and dono.type in ("this_expression", "identifier"):
            return _texto(expressao.child_by_field_name("name"), src)
    return ""


def _membros_de_colecao(classe, src: bytes) -> dict[str, tuple[object, str, bool]]:
    """{nome: (declaração, tipo, static)} dos campos e propriedades de coleção mutável (fora cache por tipo/reflexão)."""
    membros = {}
    corpo = next((c for c in classe.children if c.type == "declaration_list"), None)
    for membro in corpo.named_children if corpo is not None else []:
        modificadores = {_texto(c, src).strip() for c in membro.children if c.type == "modifier"}
        if "const" in modificadores:
            continue
        if membro.type == "field_declaration":
            declaracao = next((c for c in membro.named_children if c.type == "variable_declaration"), None)
            tipo = declaracao.child_by_field_name("type") if declaracao is not None else None
            nomes = [_texto(v.child_by_field_name("name"), src) for v in (declaracao.named_children if declaracao else [])
                     if v.type == "variable_declarator"]
        elif membro.type == "property_declaration":
            tipo = membro.child_by_field_name("type")
            nomes = [_texto(membro.child_by_field_name("name"), src)]
        else:
            continue
        tipo_txt = _texto(tipo, src)
        argumentos = re.search(r"<\s*([\w.]+)", tipo_txt)
        if _nome_simples(tipo_txt) not in COLECOES_MUTAVEIS or (
                argumentos and argumentos.group(1).split(".")[-1] in CHAVES_DE_REFLEXAO):
            continue
        for nome in nomes:
            membros[nome] = (membro, tipo_txt, "static" in modificadores)
    return membros


def _mutados_fora_do_construtor(classe, src: bytes, nomes: set[str]) -> set[str]:
    mutados = set()
    for no in _nos(classe):
        alvo = ""
        if no.type == "invocation_expression":
            funcao = no.child_by_field_name("function")
            if funcao is not None and funcao.type == "member_access_expression" and \
                    re.sub(r"<.*$", "", _texto(funcao.child_by_field_name("name"), src)) in MUTADORES:
                alvo = _campo_alvo(funcao.child_by_field_name("expression"), src)
        elif no.type in ("assignment_expression", "postfix_unary_expression", "prefix_unary_expression"):
            esquerda = no.child_by_field_name("left") if no.type == "assignment_expression" else \
                next((c for c in no.named_children), None)
            if esquerda is not None and esquerda.type == "element_access_expression":
                alvo = _campo_alvo(esquerda.child_by_field_name("expression"), src)
        if alvo in nomes and not any(a.type == "constructor_declaration" for a in _ancestrais(no)):
            mutados.add(alvo)
    return mutados


def _estado_em_memoria(raiz, src: bytes, fatos: dict) -> list[tuple[object, str]]:
    """Processo, fila ou estado que só existe na memória do processo: infraestrutura em memória fora de teste, fila em
    processo de vida longa (Channel, BlockingCollection) e coleção mutável em serviço de vida longa (hospedado,
    singleton registrado ou static) alterada depois de construída. Cache por tipo/reflexão e GetOrAdd não contam."""
    achados = []
    singletons = set(fatos.get("singletons") or [])
    for no in _nos(raiz):
        if no.type == "invocation_expression":
            funcao = no.child_by_field_name("function")
            nome = funcao.child_by_field_name("name") if funcao is not None and \
                funcao.type == "member_access_expression" else funcao
            nome_txt = re.sub(r"<.*$", "", _texto(nome, src)).strip()
            if nome_txt in INFRA_EM_MEMORIA:
                achados.append((no, f"{_texto(no, src)[:50]}: {INFRA_EM_MEMORIA[nome_txt]}"))
            elif nome_txt in FILAS_EM_PROCESSO and funcao.type == "member_access_expression" and \
                    _nome_simples(_texto(funcao.child_by_field_name("expression"), src)) == "Channel" and \
                    not _em_variavel_local(no):
                achados.append((no, f"{_texto(no, src)[:50]}: fila em memória de vida longa — o trabalho aceito e "
                                    "ainda não feito some ao reiniciar ou no deploy"))
        elif no.type == "object_creation_expression":
            tipo = _nome_simples(_texto(no.child_by_field_name("type"), src))
            if tipo in TIPOS_EM_MEMORIA:
                achados.append((no, f"{_texto(no, src)[:50]}: {TIPOS_EM_MEMORIA[tipo]}"))
            elif tipo == "BlockingCollection" and not _em_variavel_local(no):
                achados.append((no, f"{_texto(no, src)[:50]}: fila em memória de vida longa — o trabalho aceito e "
                                    "ainda não feito some ao reiniciar ou no deploy"))
        elif no.type in ("class_declaration", "record_declaration"):
            nome_classe = _texto(no.child_by_field_name("name"), src)
            bases = {_nome_simples(_texto(c, src)) for lista in no.children if lista.type == "base_list"
                     for c in lista.named_children}
            vida_longa = "serviço hospedado" if bases & BASES_HOSPEDADAS else \
                "singleton registrado" if nome_classe in singletons else ""
            todos = _membros_de_colecao(no, src)
            for nome, (membro, tipo, _) in todos.items():
                if _nome_simples(tipo) == "BlockingCollection" and not any(
                        d.type == "object_creation_expression" for d in _nos(membro)):
                    achados.append((membro, f"{nome} ({tipo}): fila em memória de vida longa — o trabalho aceito e ainda "
                                            "não feito some ao reiniciar ou no deploy"))
            membros = {nome: info for nome, info in todos.items() if (vida_longa or info[2])
                       and _nome_simples(info[1]) != "BlockingCollection"}
            for nome in sorted(_mutados_fora_do_construtor(no, src, set(membros))):
                membro, tipo, estatico = membros[nome]
                onde = "static" if estatico else vida_longa
                achados.append((membro, f"{nome} ({tipo}) em {nome_classe}, {onde}: estado mutável só em memória — "
                                        f"{AVISO_ESTADO}"))
    return achados


RE_VERIFICA_EXISTE = re.compile(r"^(Any|Count|LongCount|Exists?\w*|Existe\w*|JaExiste\w*)$")
RE_VERIFICA_OBTEM = re.compile(r"^(FirstOrDefault|SingleOrDefault|LastOrDefault|Find|(Get|Obter|Buscar|Procurar|Carregar)\w*)$")
RE_GRAVA = re.compile(r"^(Add|AddRange|Adicionar|Inserir|Insert|Incluir)$")
RE_ALVO_DE_BANCO = re.compile(r"(?i)(repo|repositor|store|dbset|context|contexto|^_?db$|^_?ctx$)")
RE_COLECAO_EM_MEMORIA = re.compile(r"^(I?List|I?Collection|IReadOnly\w+|I?Set|HashSet|SortedSet|I?Dictionary|Concurrent\w+|"
                                   r"IEnumerable|Queue|Stack|\w+\[\])\b")
RE_JA_ATOMICO = re.compile(r"(?i)on\s+conflict|\bmerge\b|holdlock|updlock|skip\s+locked|for\s+update|pg_advisory|"
                           r"sp_getapplock|IsolationLevel\.Serializable|upsert|23505|2627|2601|UniqueViolation|"
                           r"UniqueConstraint")
RE_SEMEADURA = re.compile(r"(?i)seed|initiali[sz]|inicializ|semea|popula|migrat")


RE_ARGUMENTO_TOKEN = re.compile(r"(?i)(cancellationToken\s*:\s*)?(\w*cancellationtoken\w*|ct|token|stoppingtoken|default|"
                                r"CancellationToken\.None)")


def _tem_argumento_util(argumentos, src: bytes) -> bool:
    return argumentos is not None and any(
        c.type == "argument" and not RE_ARGUMENTO_TOKEN.fullmatch(_texto(c, src).strip()) for c in argumentos.children)


def _nome_e_alvo(invocacao, src: bytes) -> tuple[str, str, bool]:
    """(método, alvo, tem_predicado): `_db.Clientes.Where(p).AnyAsync()` → ("Any", "_db.Clientes", True)."""
    funcao = invocacao.child_by_field_name("function")
    if funcao is None or funcao.type != "member_access_expression":
        return "", "", False
    nome = re.sub(r"(<.*)?$", "", _texto(funcao.child_by_field_name("name"), src))
    nome = nome[:-5] if nome.endswith("Async") else nome
    predicado = _tem_argumento_util(invocacao.child_by_field_name("arguments"), src)
    alvo = funcao.child_by_field_name("expression")
    while alvo is not None and alvo.type == "invocation_expression":
        interna = alvo.child_by_field_name("function")
        if interna is None or interna.type != "member_access_expression":
            break
        nome_interno = _texto(interna.child_by_field_name("name"), src)
        if nome_interno.startswith("Set<"):
            break
        if not nome_interno.startswith(("AsNoTracking", "AsTracking", "Include", "ThenInclude", "IgnoreQueryFilters",
                                        "AsSplitQuery", "AsSingleQuery", "OrderBy", "ThenBy", "Select", "TagWith")):
            predicado = predicado or _tem_argumento_util(alvo.child_by_field_name("arguments"), src)
        alvo = interna.child_by_field_name("expression")
    texto_alvo = re.sub(r"\s+", "", _texto(alvo, src)) if alvo is not None else ""
    return nome, re.sub(r"^this\.", "", texto_alvo), predicado


def _tipo_na_classe(no, nome: str, src: bytes) -> str:
    """Tipo do campo, propriedade ou parâmetro do construtor primário `nome` na classe que contém `no`."""
    classe = next((a for a in _ancestrais(no) if a.type in ("class_declaration", "record_declaration")), None)
    if classe is None:
        return ""
    for interno in _nos(classe):
        if interno.type == "parameter" and _texto(interno.child_by_field_name("name"), src) == nome:
            return _texto(interno.child_by_field_name("type"), src)
        if interno.type == "property_declaration" and _texto(interno.child_by_field_name("name"), src) == nome:
            return _texto(interno.child_by_field_name("type"), src)
        if interno.type == "variable_declaration" and interno.parent is not None and interno.parent.type == "field_declaration":
            if any(_texto(d.child_by_field_name("name"), src) == nome for d in interno.children if d.type == "variable_declarator"):
                return _texto(interno.child_by_field_name("type"), src)
    return ""


def _alvo_de_banco(alvo: str, no, metodo, src: bytes) -> bool:
    """O alvo é DbSet, contexto ou repositório — não coleção em memória."""
    if not alvo:
        return False
    raiz_do_alvo = alvo.split(".")[0]
    tipo = _tipo_da_variavel(metodo, raiz_do_alvo, src) or _tipo_na_classe(no, raiz_do_alvo, src)
    tipo_simples = _nome_simples(re.sub(r"<.*$", "", tipo))
    if tipo and RE_COLECAO_EM_MEMORIA.match(tipo.strip()) and "." not in alvo:
        return False
    if re.search(r"(Repository|Repositorio|Repositório|Repo|Store|DbSet|Context|Contexto)$", tipo_simples):
        return True
    if "Set<" in alvo:
        return True
    if "." in alvo:
        return bool(RE_ALVO_DE_BANCO.search(raiz_do_alvo)) or tipo_simples.endswith(("Context", "Contexto"))
    return not tipo and bool(RE_ALVO_DE_BANCO.search(alvo))


def _variavel_da_verificacao(invocacao, src: bytes) -> str:
    for ancestral in _ancestrais(invocacao):
        if ancestral.type == "variable_declarator":
            return _texto(ancestral.child_by_field_name("name"), src)
        if ancestral.type == "assignment_expression":
            return _texto(ancestral.child_by_field_name("left"), src).strip()
        if ancestral.type in ("expression_statement", "local_declaration_statement", "if_statement", "block"):
            return ""
    return ""


def _dentro_do_if_que_testa(gravacao, verificacao, variavel: str, src: bytes) -> bool:
    for ancestral in _ancestrais(gravacao):
        if ancestral.type != "if_statement":
            continue
        condicao = ancestral.child_by_field_name("condition")
        if condicao is None:
            continue
        if condicao.start_byte <= verificacao.start_byte < condicao.end_byte:
            return True
        if variavel and re.search(rf"(?<![\w.]){re.escape(variavel)}\b", _texto(condicao, src)):
            return True
    return False


def _verificar_e_gravar(raiz, src: bytes, caminho: str) -> list[tuple[object, str]]:
    if RE_SEMEADURA.search(caminho) or RE_COMPOSICAO.search(caminho.replace("\\", "/")):
        return []
    achados = []
    for metodo in (n for n in _nos(raiz) if n.type in ("method_declaration", "local_function_statement")):
        corpo = metodo.child_by_field_name("body")
        nome_metodo = _texto(metodo.child_by_field_name("name"), src)
        if corpo is None or RE_SEMEADURA.search(nome_metodo):
            continue
        texto_metodo = _texto(metodo, src)
        if RE_JA_ATOMICO.search(texto_metodo) or any(
                c.type == "catch_clause" and re.search(r"DbUpdateException|PostgresException|SqlException|"
                                                       r"UniqueConstraint|DuplicateKey", _texto(c, src))
                for c in _nos(corpo)):
            continue
        verificacoes, gravacoes = [], []
        for interno in _nos(corpo):
            if interno.type != "invocation_expression":
                continue
            nome, alvo, predicado = _nome_e_alvo(interno, src)
            if not alvo:
                continue
            if RE_GRAVA.match(nome):
                gravacoes.append((interno, alvo))
            elif RE_VERIFICA_EXISTE.match(nome) and (predicado or not nome.startswith(("Any", "Count", "LongCount"))):
                verificacoes.append((interno, alvo, "existe", nome))
            elif RE_VERIFICA_OBTEM.match(nome):
                verificacoes.append((interno, alvo, "obtem", nome))
        for gravacao, alvo_gravado in gravacoes:
            for verificacao, alvo_verificado, forma, nome in verificacoes:
                if verificacao.start_byte >= gravacao.start_byte or alvo_verificado != alvo_gravado:
                    continue
                if not _alvo_de_banco(alvo_gravado, gravacao, metodo, src):
                    continue
                if forma == "obtem" and not _dentro_do_if_que_testa(
                        gravacao, verificacao, _variavel_da_verificacao(verificacao, src), src):
                    continue
                achados.append((gravacao, f"{_texto(verificacao, src)[:70]} (linha {_linha(verificacao)}) decide "
                                          f"{_texto(gravacao, src)[:50]}: verificar e gravar sem comando atômico — "
                                          "duas requisições ao mesmo tempo passam pela verificação e as duas gravam"))
                break
    return achados


# Ordem do pipeline (Microsoft: Middleware order, CORS, cache de saída, limite de taxa, tempo limite, proxy). Cada linha:
# (deve vir antes, deve vir depois, condição, motivo) — acusa o "depois" chamado antes do "antes" no mesmo método.
EXCECAO_NO_PIPELINE = ("UseExceptionHandler", "UseDeveloperExceptionPage")
ORDEM_DO_PIPELINE = (
    (("UseForwardedHeaders",), ("UseHsts", "UseHttpsRedirection", "UseRouting", "UseCors", "UseAuthentication",
                                "UseAuthorization", "UseRateLimiter", "UseOutputCache", "UseResponseCaching"), None,
     "X-Forwarded-For/Proto só vale para quem vem depois: antes, HSTS e redirecionamento erram o esquema e a "
     "partição por IP junta todos no IP do proxy"),
    (EXCECAO_NO_PIPELINE, ("UseRouting", "UseCors", "UseAuthentication", "UseAuthorization", "UseRateLimiter",
                           "UseOutputCache", "UseResponseCaching", "UseAntiforgery", "UseSession"), None,
     "o tratamento de exceção vem cedo: o que roda antes dele lança sem passar por ele (sem ProblemDetails, sem log)"),
    (EXCECAO_NO_PIPELINE + ("UseRouting",), ("UseRequestTimeouts",), None,
     "o tempo limite vem depois da exceção e do roteamento: antes da exceção o estouro sai 499 e não 504; antes do "
     "roteamento o WithRequestTimeout do endpoint não vale"),
    (("UseRouting",), ("UseCors", "UseAuthorization", "UseOutputCache"), None,
     "com UseRouting explícito, CORS, autorização e cache de saída vêm depois dele: antes, não veem o endpoint e a "
     "política, o [Authorize] e o CacheOutput dele não valem"),
    (("UseCors",), ("UseAuthentication", "UseAuthorization", "UseResponseCaching", "UseOutputCache"), None,
     "CORS vem antes da autenticação, da autorização e do cache: o preflight (OPTIONS) não leva credencial e a resposta "
     "guardada sairia sem os cabeçalhos CORS"),
    (("UseAuthentication",), ("UseAuthorization", "UseOutputCache", "UseAntiforgery"), None,
     "a autenticação vem antes de quem usa o usuário: antes dela a autorização não tem usuário e o cache devolve a "
     "versão anônima para quem está logado"),
    (("UseAuthorization",), ("UseOutputCache", "UseAntiforgery"), None,
     "o cache de saída vem depois da autorização: entre autenticação e autorização a resposta guardada sai para quem "
     "não tem permissão, sem passar pela autorização"),
    (("UseRouting",), ("UseRateLimiter",), "limite-por-endpoint",
     "com política por endpoint (RequireRateLimiting, [EnableRateLimiting]) o UseRateLimiter vem depois do UseRouting "
     "explícito: antes, o endpoint não é visto e o limite não vale"),
    (("UseAuthentication",), ("UseRateLimiter",), "limite-por-usuario",
     "limite particionado por usuário vem depois da autenticação: antes, todos são anônimos e caem na mesma partição — "
     "um usuário esgota o limite de todos"),
    (("UseRouting", "UseCors", "UseAuthentication", "UseAuthorization", "UseRateLimiter", "UseRequestTimeouts",
      "UseOutputCache", "UseResponseCaching", "UseAntiforgery"), ("UseEndpoints",), None,
     "UseEndpoints executa o endpoint casado: o que vem depois dele não roda para rota casada"),
)
MIDDLEWARE_ORDENADOS = frozenset(nome for antes, depois, _, _ in ORDEM_DO_PIPELINE for nome in antes + depois)
ESCOPOS_DO_PIPELINE = ("method_declaration", "local_function_statement", "constructor_declaration", "lambda_expression",
                       "anonymous_method_expression", "accessor_declaration", "compilation_unit")
RE_LIMITE_POR_ENDPOINT = re.compile(r"RequireRateLimiting|EnableRateLimiting")
RE_USUARIO_NA_PARTICAO = re.compile(r"\.User\??\.(?:Identity|FindFirst|Claims|GetUserId|IsInRole)")
RE_LIMITADOR_POR_CLIENTE = re.compile(r"(?:Add|Get)(?:FixedWindow|SlidingWindow|TokenBucket)Limiter")
RE_REJEICAO_DEFINIDA = re.compile(r"RejectionStatusCode|Status429TooManyRequests|TooManyRequests|\b429\b")


def _chamadas(raiz, src: bytes, nomes) -> list[tuple[object, str]]:
    """(invocação, nome) das chamadas `x.Nome(...)`/`x.Nome<T>(...)` cujo nome está em `nomes`."""
    chamadas = []
    for no in _nos(raiz):
        if no.type != "invocation_expression":
            continue
        funcao = no.child_by_field_name("function")
        if funcao is not None and funcao.type == "member_access_expression":
            nome = re.sub(r"<.*$", "", _texto(funcao.child_by_field_name("name"), src)).strip()
            if nome in nomes:
                chamadas.append((no, nome))
    return chamadas


def _condicao_do_pipeline(condicao: str | None, raiz, src: bytes, texto: str, fatos: dict) -> bool:
    if condicao == "limite-por-endpoint":
        return bool(RE_LIMITE_POR_ENDPOINT.search(texto)) or bool(fatos.get("limite_por_endpoint"))
    if condicao == "limite-por-usuario":
        configuracoes = [_texto(no, src) for no, _ in _chamadas(raiz, src, {"AddRateLimiter"})]
        if configuracoes:
            return any(RE_USUARIO_NA_PARTICAO.search(c) for c in configuracoes)
        return bool(fatos.get("limite_por_usuario"))
    return True


def _ramos_do_preprocessador(texto: str) -> list[tuple]:
    """Ramo de #if/#elif/#else ativo em cada linha (índice 0 = linha 1): ramos diferentes do mesmo #if se excluem."""
    caminhos, pilha, grupos = [], [], 0
    for linha in texto.splitlines():
        diretiva = re.match(r"\s*#\s*(if|elif|else|endif)\b", linha)
        if diretiva and diretiva.group(1) == "if":
            grupos += 1
            pilha.append((grupos, 0))
        elif diretiva and pilha and diretiva.group(1) in ("elif", "else"):
            grupo, ramo = pilha.pop()
            pilha.append((grupo, ramo + 1))
        elif diretiva and pilha:
            pilha.pop()
        caminhos.append(tuple(pilha))
    return caminhos


def _pipeline_fora_de_ordem(raiz, src: bytes, texto: str, fatos: dict) -> list[tuple[object, str]]:
    """Middleware chamado antes de outro que precisa vir antes dele, no mesmo método (ou nas instruções de topo) e em
    ramos de #if que podem estar ativos juntos."""
    ramos = _ramos_do_preprocessador(texto)

    def juntos(x, y) -> bool:
        ativo = dict(ramos[_linha(x) - 1] if _linha(x) <= len(ramos) else ())
        return all(ativo.get(grupo, ramo) == ramo for grupo, ramo in (ramos[_linha(y) - 1] if _linha(y) <= len(ramos) else ()))

    escopos: dict[tuple, dict[str, list]] = {}
    for no, nome in _chamadas(raiz, src, MIDDLEWARE_ORDENADOS):
        escopo = next((a for a in _ancestrais(no) if a.type in ESCOPOS_DO_PIPELINE), raiz)
        chave = (escopo.start_byte, escopo.end_byte, escopo.type)
        escopos.setdefault(chave, {}).setdefault(nome, []).append(no.child_by_field_name("function").child_by_field_name("name"))
    achados = []
    for chamadas in escopos.values():
        for antes, depois, condicao, motivo in ORDEM_DO_PIPELINE:
            pares = []
            for a in (a for a in antes if a in chamadas):
                for d in (d for d in depois if d in chamadas):
                    for chamada in chamadas[d]:
                        compativeis = [x for x in chamadas[a] if juntos(chamada, x)]
                        depois_dela = [x for x in compativeis if x.start_byte > chamada.start_byte]
                        if depois_dela and len(depois_dela) == len(compativeis):
                            pares.append((a, d, chamada, min(depois_dela, key=lambda x: x.start_byte)))
            if not pares or not _condicao_do_pipeline(condicao, raiz, src, texto, fatos):
                continue
            for a, d, chamada, outra in pares:
                achados.append((chamada, f"{d} (linha {_linha(chamada)}) antes de {a} (linha {_linha(outra)}): {motivo}"))
    return achados


def _limitador_sem_429(raiz, src: bytes, texto: str) -> list[tuple[object, str]]:
    """AddRateLimiter com limitador por cliente configurado ali e nenhum status de rejeição no arquivo (sai 503)."""
    if RE_REJEICAO_DEFINIDA.search(texto):
        return []
    achados = []
    for no, _ in _chamadas(raiz, src, {"AddRateLimiter"}):
        argumentos = no.child_by_field_name("arguments")
        if argumentos is None or not any(d.type in ("lambda_expression", "anonymous_method_expression")
                                         for d in _nos(argumentos)):
            continue
        if RE_LIMITADOR_POR_CLIENTE.search(_texto(argumentos, src)):
            achados.append((no, "AddRateLimiter sem RejectionStatusCode: a rejeição sai 503 (Service Unavailable), que "
                                "diz ao cliente e ao balanceador que o servidor caiu, sem Retry-After — "
                                "RejectionStatusCode = StatusCodes.Status429TooManyRequests e OnRejected com Retry-After"))
    return achados


def _mensagem_despachada(criacao, src: bytes) -> bool:
    """`sender.Send(new ObterPedidoQuery(id))`: a mensagem despachada (CQRS) é dado, não serviço instanciado."""
    argumento = criacao.parent
    chamada = argumento.parent.parent if argumento is not None and argumento.type == "argument" and \
        argumento.parent is not None else None
    if chamada is None or chamada.type != "invocation_expression":
        return False
    funcao = chamada.child_by_field_name("function")
    nome = funcao.child_by_field_name("name") if funcao is not None and funcao.type == "member_access_expression" else funcao
    return re.sub(r"<.*$", "", _texto(nome, src)).strip() in BROKER_METODOS


def _modificadores(no, src: bytes) -> set[str]:
    return {_texto(c, src).strip() for c in no.children if c.type == "modifier"}


def _tipo_criado(criacao, src: bytes) -> str:
    """Tipo do `new X(...)`; no `new(...)`, o da declaração, propriedade ou campo que recebe o valor."""
    if criacao.type == "object_creation_expression":
        return _nome_simples(_texto(criacao.child_by_field_name("type"), src))
    for ancestral in _ancestrais(criacao):
        if ancestral.type in ("variable_declaration", "property_declaration"):
            return _nome_simples(_texto(ancestral.child_by_field_name("type"), src))
        if ancestral.type == "assignment_expression":
            return _nome_simples(_tipo_na_classe(criacao, _campo_alvo(ancestral.child_by_field_name("left"), src), src))
        if ancestral.type in ("argument", "return_statement", "expression_statement", "lambda_expression"):
            return ""
    return ""


def _atribuido_a_static(criacao, dono, src: bytes) -> bool:
    """`_fonte ??= new(...)` / `_fonte = new(...)` com `_fonte` static no tipo: inicialização preguiçosa, uma vez."""
    atribuicao = next((a for a in _ancestrais(criacao) if a.type in ("assignment_expression", "expression_statement",
                                                                     "local_declaration_statement")), None)
    if atribuicao is None or atribuicao.type != "assignment_expression":
        return False
    alvo = _campo_alvo(atribuicao.child_by_field_name("left"), src)
    corpo = next((c for c in dono.children if c.type == "declaration_list"), None)
    for membro in corpo.named_children if corpo is not None else []:
        if membro.type == "field_declaration":
            declaracao = next((c for c in membro.named_children if c.type == "variable_declaration"), None)
            nomes = [_texto(v.child_by_field_name("name"), src) for v in (declaracao.named_children if declaracao else [])
                     if v.type == "variable_declarator"]
        elif membro.type == "property_declaration":
            nomes = [_texto(membro.child_by_field_name("name"), src)]
        else:
            continue
        if alvo in nomes:
            return "static" in _modificadores(membro, src)
    return False


def _onde_a_telemetria_nasce(criacao, src: bytes, singletons: set[str]) -> str:
    """'' quando a fonte nasce uma vez por processo; senão, onde ela se repete."""
    dono = next((a for a in _ancestrais(criacao) if a.type in ("class_declaration", "record_declaration",
                                                               "struct_declaration")), None)
    if dono is None:
        return ""
    nome_dono = _texto(dono.child_by_field_name("name"), src)
    bases = {_nome_simples(_texto(c, src)) for lista in dono.children if lista.type == "base_list"
             for c in lista.named_children}
    uma_vez = "static" in _modificadores(dono, src) or nome_dono in singletons or bool(bases & BASES_HOSPEDADAS)
    por_instancia = f"{nome_dono} não é singleton registrado nem serviço hospedado: cada instância cria a sua"
    for ancestral in _ancestrais(criacao):
        if ancestral.type == "field_declaration":
            return "" if uma_vez or "static" in _modificadores(ancestral, src) else f"campo de instância — {por_instancia}"
        if ancestral.type == "property_declaration":
            if any(c.type in ("arrow_expression_clause", "accessor_list") and c.start_byte <= criacao.start_byte < c.end_byte
                   for c in ancestral.children):
                return f"propriedade {_texto(ancestral.child_by_field_name('name'), src)} cria outra a cada leitura"
            return "" if uma_vez or "static" in _modificadores(ancestral, src) else \
                f"propriedade de instância — {por_instancia}"
        if ancestral.type == "constructor_declaration":
            return "" if uma_vez or "static" in _modificadores(ancestral, src) else f"construtor — {por_instancia}"
        if ancestral.type == "method_declaration":
            nome_metodo = _texto(ancestral.child_by_field_name("name"), src)
            registro = nome_metodo.startswith("Add") and re.search(r"IServiceCollection|\.Services\b",
                                                                    _texto(ancestral, src))
            if registro or _atribuido_a_static(criacao, dono, src):
                return ""
            return f"método {nome_metodo}: cada chamada cria outra"
    return ""


def _telemetria_por_instancia(raiz, src: bytes, texto: str, caminho: str, fatos: dict) -> list[tuple[object, str]]:
    if RE_COMPOSICAO.search(caminho.replace("\\", "/")):
        return []
    metricas = "System.Diagnostics.Metrics" in texto or bool(fatos.get("metricas_global"))
    singletons = set(fatos.get("singletons") or [])
    achados = []
    for no in _nos(raiz):
        if no.type not in ("object_creation_expression", "implicit_object_creation_expression"):
            continue
        tipo = _tipo_criado(no, src)
        if tipo not in ("ActivitySource", "Meter") or (tipo == "Meter" and not metricas):
            continue
        onde = _onde_a_telemetria_nasce(no, src, singletons)
        if onde:
            achados.append((no, f"{_texto(no, src)[:60]}: {onde} — a fonte fica na lista global até o Dispose "
                                f"(vazamento) e o ouvinte recebe uma por criação; "
                                + ("crie uma vez em campo static" if tipo == "ActivitySource" else
                                   "com DI, receba IMeterFactory e crie o Meter no construtor; sem DI, campo static")))
    return achados


def detectar(texto: str, caminho: str, detector: str, cfg: dict | None = None,
             tipos_da_solucao: set[str] | None = None, regra: dict | None = None) -> list[tuple[int, str]]:
    """[(linha, trecho)] das ocorrências de `detector` no arquivo C#. Comentário e string não contam."""
    from estrutura_codigo import _parser
    cfg = cfg or config_regras(None)
    teste = bool(RE_TESTE_ARQUIVO.search(caminho.replace("\\", "/")))
    if (detector in DETECTORES_DE_TESTE) != teste:
        return []  # mock só existe no teste; o resto da régua é da produção
    if detector == "chave-unica-sob-filtro":
        return [(linha, trecho[:240]) for linha, trecho in _chaves_sob_filtro(texto, cfg)]
    if detector == "filtro-global-sobrescrito":
        return _filtros_sobrescritos(texto, caminho) if "HasQueryFilter" in texto else []
    if (detector == "pipeline-fora-de-ordem" and sum(nome in texto for nome in MIDDLEWARE_ORDENADOS) < 2) or \
            (detector == "limitador-sem-429" and "AddRateLimiter" not in texto) or \
            (detector == "telemetria-por-instancia" and not re.search(r"\b(?:ActivitySource|Meter)\b", texto)):
        return []
    src = texto.encode("utf-8")
    raiz = _parser("cs").parse(src).root_node
    composicao = bool(RE_COMPOSICAO.search(caminho.replace("\\", "/")))
    achados: dict[tuple[int, int], str] = {}  # posição no fonte → trecho: duas na mesma linha contam duas

    def achar(no, trecho: str | None = None):
        achados.setdefault(no.start_point, (trecho or _texto(no, src)).replace("\n", " ")[:120])

    fatos = cfg.get("_fatos") or {}
    if detector in DETECTORES_DE_TOKEN and (teste or composicao):
        return []
    if detector == "estado-em-memoria":
        return sorted({(_linha(no), trecho.replace("\n", " ")[:240]) for no, trecho in _estado_em_memoria(raiz, src, fatos)})
    if detector == "verificar-e-gravar":
        return sorted({(_linha(no), trecho.replace("\n", " ")[:240]) for no, trecho in _verificar_e_gravar(raiz, src, caminho)})
    if detector == "pipeline-fora-de-ordem":
        return sorted({(_linha(no), trecho[:240]) for no, trecho in _pipeline_fora_de_ordem(raiz, src, texto, fatos)})
    if detector == "limitador-sem-429":
        return sorted({(_linha(no), trecho[:240]) for no, trecho in _limitador_sem_429(raiz, src, texto)})
    if detector == "telemetria-por-instancia":
        return sorted({(_linha(no), trecho.replace("\n", " ")[:240])
                       for no, trecho in _telemetria_por_instancia(raiz, src, texto, caminho, fatos)})
    ef6 = detector == "sql-concatenado" and re.search(r"^\s*using\s+System\.Data\.Entity\s*;", texto, re.M) is not None
    fonte = None  # o leitor de origem dos valores, criado só quando há SQL montado

    for no in _nos(raiz):
        t = no.type
        if detector == "service-locator":
            if t == "invocation_expression":
                funcao = no.child_by_field_name("function")
                nome = funcao.child_by_field_name("name") if funcao is not None and funcao.type == "member_access_expression" else None
                nome_txt = re.sub(r"<.*$", "", _texto(nome, src))
                if nome_txt in LOCALIZADORES and not _no_composition_root(no, src, composicao):
                    achar(no)
            elif t == "parameter" and not composicao:
                pai = no.parent.parent if no.parent is not None else None
                if (pai is not None and pai.type in ("constructor_declaration", "class_declaration", "record_declaration")
                        and _nome_simples(_texto(no.child_by_field_name("type"), src)) == "IServiceProvider"):
                    achar(no, f"IServiceProvider no construtor: {_texto(no, src)}")
        elif detector == "concreto-instanciado" and t == "object_creation_expression":
            nome = _nome_simples(_texto(no.child_by_field_name("type"), src))
            if (nome != "HttpClient" and any(nome.endswith(s) for s in cfg["concreto_sufixos"])
                    and (tipos_da_solucao is None or nome in tipos_da_solucao)
                    and not _no_composition_root(no, src, composicao) and not _mensagem_despachada(no, src)):
                achar(no)
        elif detector == "sync-over-async":
            if t == "member_access_expression" and _texto(no.child_by_field_name("name"), src) == "Result":
                if no.parent is not None and no.parent.type == "invocation_expression" and \
                        no.parent.child_by_field_name("function") == no:
                    continue  # x.Result(...) é método, não a propriedade da Task
                if _e_tarefa(no.child_by_field_name("expression"), src, _tarefas_locais(_metodo_que_contem(no), src)):
                    achar(no)
            elif t == "invocation_expression":
                funcao = no.child_by_field_name("function")
                if funcao is None or funcao.type != "member_access_expression":
                    continue
                nome = _texto(funcao.child_by_field_name("name"), src)
                alvo = funcao.child_by_field_name("expression")
                if nome == "GetResult" and alvo is not None and alvo.type == "invocation_expression" and \
                        _texto(alvo.child_by_field_name("function"), src).endswith("GetAwaiter"):
                    achar(no)
                elif nome == "Wait" and _e_tarefa(alvo, src, _tarefas_locais(_metodo_que_contem(no), src)):
                    achar(no)
        elif detector == "httpclient-direto":
            if t == "object_creation_expression" and _nome_simples(_texto(no.child_by_field_name("type"), src)) == "HttpClient":
                achar(no)
            elif t == "implicit_object_creation_expression":
                declaracao = no.parent.parent if no.parent is not None else None
                if declaracao is not None and declaracao.type == "variable_declaration" and \
                        _nome_simples(_texto(declaracao.child_by_field_name("type"), src)) == "HttpClient":
                    achar(no, f"HttpClient = {_texto(no, src)}")
        elif detector == "catch-silencioso" and t == "catch_clause":
            corpo = no.child_by_field_name("body")
            if corpo is not None and not [c for c in corpo.named_children if c.type != "comment"]:
                achar(no, _texto(no, src).split("{")[0].strip() + " { }")
        elif detector == "fire-and-forget" and t == "invocation_expression":
            pai = no.parent
            descartado = pai is not None and pai.type == "assignment_expression" and \
                _texto(pai.child_by_field_name("left"), src).strip() == "_" and \
                pai.parent is not None and pai.parent.type == "expression_statement"
            if re.sub(r"<[^()]*>", "", _texto(no.child_by_field_name("function"), src)) in SOLTOS and pai is not None and \
                    (pai.type == "expression_statement" or descartado):
                achar(no)
        elif detector == "hora-local" and t == "member_access_expression":
            if _texto(no, src) in ("DateTime.Now", "System.DateTime.Now", "DateTime.Today", "System.DateTime.Today"):
                achar(no)
        elif detector == "dynamic" and t == "identifier" and _texto(no, src) == "dynamic":
            pai = no.parent
            campo = pai.field_name_for_child(list(pai.children).index(no)) if pai is not None else None
            if campo in ("type", "returns") or (pai is not None and pai.type in ("type_argument_list", "array_type",
                                                                                 "nullable_type", "cast_expression")):
                achar(no, f"dynamic em {_texto(pai, src)[:80]}")
        elif detector == "erro-sem-campo":
            if t == "invocation_expression":
                funcao = _texto(no.child_by_field_name("function"), src)
                nome = re.sub(r"<.*$", "", funcao).split(".")[-1]
                lista = no.child_by_field_name("arguments")
                argumentos = [c for c in (lista.children if lista is not None else []) if c.type == "argument"]
                if nome in cfg["erro_metodos_sem_campo"] and len(argumentos) == 1:
                    achar(no, f"{nome} sem campo: {_texto(no, src)}")
                elif nome in cfg["erro_metodos_resposta"]:
                    corpo = " ".join(_texto(a, src) for a in argumentos)
                    if not any(envelope in corpo for envelope in cfg["erro_envelope"]):
                        achar(no, f"{nome} fora do envelope de erro: {_texto(no, src)}")
            elif t == "method_declaration" and _texto(no.child_by_field_name("name"), src) in cfg["erro_metodos_validacao"]:
                retorno = _texto(no.child_by_field_name("returns"), src).replace(" ", "")
                saida_texto = any(
                    p.type == "parameter" and any(m.type == "modifier" and _texto(m, src) == "out" for m in p.children)
                    and _texto(p.child_by_field_name("type"), src).replace(" ", "") in ("string", "string?")
                    for p in (no.child_by_field_name("parameters").children if no.child_by_field_name("parameters") else []))
                if RE_RETORNO_TEXTO.match(retorno) or saida_texto:
                    achar(no.child_by_field_name("name") or no, f"{_texto(no.child_by_field_name('name'), src)} devolve só texto "
                                                                "de erro, sem o campo")
        elif detector in DETECTORES_DE_TOKEN:
            if t == "method_declaration":
                if detector == "token-descartado":
                    continue  # método sem token é contrato: só o estrito cobra
                dono = no.parent.parent if no.parent is not None else None
                if dono is not None and dono.type == "interface_declaration" and \
                        _texto(dono.child_by_field_name("name"), src) in (fatos.get("clientes_signalr") or []):
                    continue  # cliente tipado do SignalR: o protocolo não leva CancellationToken
                problema = _sem_token(no, src)
                if problema:
                    achar(no.child_by_field_name("name") or no, problema)
            elif t == "argument":
                rotulo = next((c for c in no.children if c.type == "identifier"), None) \
                    if any(c.type == ":" for c in no.children) else None
                valor = _texto(no.named_children[-1], src).replace(" ", "") if no.named_children else ""
                nomeado = rotulo is not None and re.search(r"(?i)cancel|^ct$|token", _texto(rotulo, src))
                if valor in ("CancellationToken.None", "System.Threading.CancellationToken.None",
                             "default(CancellationToken)") or (nomeado and valor == "default"):
                    metodo = _metodo_que_contem(no)
                    if metodo is None or _texto(metodo.child_by_field_name("name"), src) != "Main":
                        achar(no, f"token descartado ({_texto(no, src)}): o cancelamento de quem chamou não chega aqui — "
                                  "repasse o token recebido")
            elif t in ("field_declaration", "property_declaration"):
                tipo = no.child_by_field_name("type") if t == "property_declaration" else next(
                    (c.child_by_field_name("type") for c in no.children if c.type == "variable_declaration"), None)
                if _nome_simples(_texto(tipo, src)) == "CancellationToken":
                    achar(no, f"token guardado em campo ({_texto(no, src).strip()[:60]}): token é do chamador e da "
                              "chamada — receba por parâmetro, nunca guarde")
            elif t == "invocation_expression":
                faltou = _token_nao_repassado(no, src, estrito=detector == "token-de-cancelamento")
                if faltou:
                    achar(no, faltou)
        elif detector == "escrita-dupla" and t == "method_declaration" and not fatos.get("outbox"):
            commit = publicacao = None
            corpo = no.child_by_field_name("body")
            for interno in (_nos(corpo) if corpo is not None else []):
                if interno.type != "invocation_expression":
                    continue
                funcao = interno.child_by_field_name("function")
                if funcao is None or funcao.type != "member_access_expression":
                    continue
                nome = re.sub(r"<.*$", "", _texto(funcao.child_by_field_name("name"), src))
                receptor = _texto(funcao.child_by_field_name("expression"), src).split(".")[-1].lower()
                if nome in ("SaveChanges", "SaveChangesAsync") or (
                        nome in ("Commit", "CommitAsync") and re.search(r"uow|unitofwork|unidade|context|contexto", receptor)):
                    commit = commit or interno
                elif nome in BROKER_METODOS and any(r in receptor for r in cfg.get("broker_receptores", [])):
                    publicacao = publicacao or interno
            if commit is not None and publicacao is not None:
                achar(no.child_by_field_name("name") or no,
                      f"{_texto(no.child_by_field_name('name'), src)}: commit ({_texto(commit, src)[:40]}) e publicação "
                      f"({_texto(publicacao, src)[:40]}) no mesmo método, sem outbox no repositório")
        elif detector == "transacao-com-retry" and t == "invocation_expression":
            funcao = no.child_by_field_name("function")
            nome = _texto(funcao.child_by_field_name("name"), src) if funcao is not None and \
                funcao.type == "member_access_expression" else ""
            metodo = _metodo_que_contem(no)
            auxiliar = metodo is not None and _texto(metodo.child_by_field_name("name"), src).startswith("BeginTransaction")
            if nome in ("BeginTransaction", "BeginTransactionAsync") and not auxiliar and (
                    fatos.get("retry_sql") or "EnableRetryOnFailure" in texto):
                dentro_da_estrategia = any(
                    a.type == "invocation_expression" and re.search(
                        r"(?i)(strateg|estrateg).*\.(Execute|ExecuteAsync|ExecuteInTransaction|ExecuteInTransactionAsync)$|"
                        r"CreateExecutionStrategy\(\)\.(Execute|ExecuteAsync)",
                        _texto(a.child_by_field_name("function"), src) or "")
                    for a in _ancestrais(no))
                if not dentro_da_estrategia:
                    achar(no, f"{_texto(no, src)[:60]} com EnableRetryOnFailure fora de "
                              "CreateExecutionStrategy().ExecuteAsync(...)")
        elif detector == "sql-concatenado" and t in ("invocation_expression", "object_creation_expression",
                                                     "assignment_expression"):
            problema = _sql_montado(no, src, ef6)
            if problema and fonte is None:
                from fragilidades_cs import FonteCs  # aqui para não fechar o círculo: fragilidades_cs importa este módulo
                fonte = FonteCs(caminho, texto)
            if problema and not _so_nomes_do_projeto(no, src, fonte):
                achar(no, problema)
        elif detector == "catch-morto-em-agregado" and t == "try_statement":
            corpo = no.child_by_field_name("body")
            despacho = _so_despacha_agregado(corpo, src, cfg, _metodo_que_contem(no)) if corpo is not None else None
            for clausula in (c for c in no.children if c.type == "catch_clause") if despacho else ():
                capturada = _excecao_de_persistencia(clausula, src, cfg)
                if capturada:
                    achar(clausula, f"catch ({capturada}) em volta de {despacho}: o handler base engole a exceção — "
                                    "nunca roda")
        elif detector == "mock-agregado-lanca" and t == "invocation_expression":
            problema = _mock_de_agregado_que_lanca(no, src, cfg)
            if problema:
                achar(no, problema)
        elif detector == "region" and t == "preproc_region":
            achar(no, _texto(no, src).strip())
        elif detector == "contrato-papel" and t in ("class_declaration", "record_declaration", "struct_declaration"):
            if regra is None or any(a.type in ("class_declaration", "record_declaration", "struct_declaration",
                                               "interface_declaration") for a in _ancestrais(no)):
                continue
            modificadores = [_texto(c, src).strip() for c in no.children if c.type == "modifier"]
            nome = _texto(no.child_by_field_name("name"), src)
            todos_sufixos = cfg.get("_sufixos_contratos") or regra.get("sufixos") or []
            if {"abstract", "static"} & set(modificadores) or sufixo_do_papel(nome, todos_sufixos) not in regra["sufixos"]:
                continue
            bases = [_texto(c, src) for lista in no.children if lista.type == "base_list"
                     for c in lista.children if c.type not in (":", ",")]
            faltas = cumpre_contrato(nome, bases, t, modificadores, regra)
            if faltas:
                achar(no.child_by_field_name("name") or no, f"{nome} sem {', '.join(faltas)}")
        elif detector == "mensageria-tecnologia" and t in ("using_directive", "qualified_name"):
            if t == "qualified_name" and no.parent is not None and no.parent.type in ("using_directive", "qualified_name"):
                continue  # o using e o nome qualificado mais externo já respondem
            nome = _texto(no, src).replace("using", "").replace("static", "").strip(" ;")
            nome = nome.split("=")[-1].strip()
            if any(nome == sdk or nome.startswith(sdk + ".") for sdk in cfg["mensageria_sdks"]) and \
                    not any(_casa(caminho, p) for p in cfg["mensageria_pacote"]):
                achar(no)
    return [(linha + 1, trecho) for (linha, _), trecho in sorted(achados.items())]


def violacoes(texto: str, caminho: str, lista_regras: list[dict], cfg: dict | None = None,
              tipos_da_solucao: set[str] | None = None) -> dict[str, list[tuple[int, str]]]:
    """{id da regra: [(linha, trecho)]} das regras que se aplicam ao arquivo."""
    cfg = dict(cfg or config_regras(None))
    cfg["_sufixos_contratos"] = sorted({s for r in lista_regras if r.get("detector") == "contrato-papel"
                                        for s in r.get("sufixos") or []})
    return {r["id"]: achados for r in lista_regras if aplica(r, caminho)
            and (achados := detectar(texto, caminho, r["detector"], cfg, tipos_da_solucao, r))}


def tipos_do_catalogo(pasta: Path) -> set[str] | None:
    """Nomes de classe da solução (catalogo.json); None sem catálogo — aí todo sufixo casado conta."""
    try:
        nos = json.loads((pasta / "catalogo.json").read_text(encoding="utf-8")).get("nos", [])
    except (OSError, json.JSONDecodeError):
        return None
    return {n.get("nome") or n["id"].split(".")[-1] for n in nos if n.get("kind") == "classe" and n.get("lang") == "cs"}


def inventario(raiz: Path, arquivos: list[str], lista_regras: list[dict], cfg: dict,
               tipos_da_solucao: set[str] | None) -> dict[str, list[tuple[str, list[int]]]]:
    """{id da regra: [(arquivo, [linhas])]} de quem viola hoje. Não reprova nada."""
    resultado: dict[str, list[tuple[str, list[int]]]] = {r["id"]: [] for r in lista_regras}
    for rel in arquivos:
        try:
            texto = (raiz / rel).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for id_regra, achados in violacoes(texto, rel, lista_regras, cfg, tipos_da_solucao).items():
            resultado[id_regra].append((rel, [linha for linha, _ in achados]))
    return resultado
