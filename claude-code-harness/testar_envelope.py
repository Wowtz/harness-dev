#!/usr/bin/env python3
"""Teste de ponta a ponta da ingestão de envelopes do /mapear, num repositório sintético.

Monta um repo C# pequeno num diretório temporário, instala o núcleo de
`harness-core/` na `.harness/` dele, roda extrair → planejar de verdade e
exercita, com os defeitos que já aconteceram em campanha real:

- validação que lista TODOS os erros de uma vez (--validar-eventos), sem escrever;
- normalização determinística (bajo→baixo, Médio→medio, origen→origem) e
  preenchimento das constantes pelo planner;
- `revisado=true` sem nenhuma evidência arquivo:linha é recusado (mapa fabricado);
- aplicação por unidade: as íntegras entram, as com defeito ficam no envelope;
- planner e extrator recusam rodar com envelope pendente, e o escape funciona;
- ferramentas MCP harness_validar_envelope e harness_gravar_eventos, e a
  paridade entre o schema da ferramenta e o domínio do planner;
- impacto separado por salto;
- avaliar_mapeamento.py contra um gabarito.

Não toca em nenhum repositório real. Uso: python testar_envelope.py
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import typing
from pathlib import Path

NUCLEO = Path(__file__).resolve().parent.parent / "harness-core"
UTF8 = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"}
falhas = 0

for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


def checar(descricao: str, condicao: bool, detalhe: str = "") -> None:
    global falhas
    falhas += not condicao
    print(f"  [{'ok ' if condicao else 'FALHA'}] {descricao}" + (f"  → {detalhe}" if detalhe and not condicao else ""))


SERVICO = '''namespace Loja.{ns}
{{
    public class {nome}Service
    {{
        public decimal Calcular{nome}(decimal valor, int quantidade)
        {{
            if (valor < 0) throw new System.ArgumentException("valor");
            if (quantidade <= 0) throw new System.InvalidOperationException("quantidade");
            var total = valor * quantidade;
            if (total > 1000) total = total * 0.9m;
            return total;
        }}

        public bool Validar{nome}(string codigo, decimal limite)
        {{
            if (string.IsNullOrWhiteSpace(codigo)) throw new System.ArgumentException("codigo");
            if (limite > 5000 && codigo.StartsWith("X")) return false;
            return codigo.Length > 3;
        }}
    }}
}}
'''


MEDIATR = '''namespace Loja.Mediacao
{
    public interface IMediator { object Send(object pedido); }
    public abstract class CommandHandlerBase<TCmd, TResp> { protected abstract TResp HandleRequest(TCmd comando); }
    public abstract class TarefaBase<TPedido> { public abstract void Execute(TPedido pedido); }

    public class CriarPedidoCommand { public decimal Valor { get; set; } }

    public class CriarPedidoCommandHandler : CommandHandlerBase<CriarPedidoCommand, bool>
    {
        protected override bool HandleRequest(CriarPedidoCommand comando)
        {
            if (comando.Valor <= 0) throw new System.ArgumentException("valor");
            return comando.Valor > 100;
        }
    }
}
'''

# Lacuna que se repete: handlers que não se chamam *Handler e herdam de uma base
# que a heurística não reconhece. Só um padrão aprovado liga os três.
TAREFA = '''namespace Loja.Mediacao
{{
    public class Exportar{n}Pedido {{ }}

    public class Exportar{n}Processor : TarefaBase<Exportar{n}Pedido>
    {{
        public override void Execute(Exportar{n}Pedido pedido)
        {{
            if (pedido == null) throw new System.ArgumentNullException(nameof(pedido));
        }}
    }}
}}
'''

CONTROLLER = '''namespace Loja.Api
{
    [Microsoft.AspNetCore.Mvc.Route("api/pedidos")]
    public class PedidosController : Microsoft.AspNetCore.Mvc.ControllerBase
    {
        private readonly Loja.Mediacao.IMediator _mediator;
        public PedidosController(Loja.Mediacao.IMediator mediator) { _mediator = mediator; }

        [Microsoft.AspNetCore.Mvc.HttpPost]
        public object Criar(decimal valor) => _mediator.Send(new Loja.Mediacao.CriarPedidoCommand { Valor = valor });

        [Microsoft.AspNetCore.Mvc.HttpGet("relatorio")]
        public object Relatorio() => _mediator.Send(new Loja.Mediacao.ExportarRelatorioPedido());

        [Microsoft.AspNetCore.Mvc.HttpGet("nota")]
        public object Nota() => _mediator.Send(new Loja.Mediacao.ExportarNotaPedido());

        [Microsoft.AspNetCore.Mvc.HttpGet("etiqueta")]
        public object Etiqueta() => _mediator.Send(new Loja.Mediacao.ExportarEtiquetaPedido());
    }
}
'''

# Idiomas do eShop: comando passado por variável local, evento de domínio levantado pela entidade
# e um SendAsync de HttpClient que NÃO é despacho de mensagem.
APROVACAO = '''namespace Loja.Aprovacao
{
    public class AprovarPedidoCommand : IRequest<bool> { public AprovarPedidoCommand(int id) { Id = id; } public int Id { get; } }
    public class PedidoAprovado : INotification { public PedidoAprovado(int id) { Id = id; } public int Id { get; } }

    public class Pedido
    {
        public int Id { get; private set; }
        public void Aprovar()
        {
            var evento = new PedidoAprovado(Id);
            AddDomainEvent(evento);
        }
        private void AddDomainEvent(object evento) { }
    }

    public class AprovarPedidoCommandHandler : IRequestHandler<AprovarPedidoCommand, bool>
    {
        public bool Handle(AprovarPedidoCommand comando)
        {
            var pedido = new Pedido();
            pedido.Aprovar();
            return true;
        }
    }

    public class PedidoAprovadoHandler : INotificationHandler<PedidoAprovado>
    {
        public void Handle(PedidoAprovado evento)
        {
            if (evento.Id <= 0) throw new System.ArgumentException("id");
        }
    }

    [Microsoft.AspNetCore.Mvc.Route("api/aprovacoes")]
    public class AprovacoesController : Microsoft.AspNetCore.Mvc.ControllerBase
    {
        private readonly Loja.Mediacao.IMediator _mediator;
        private readonly System.Net.Http.HttpClient _httpClient;
        public AprovacoesController(Loja.Mediacao.IMediator mediator, System.Net.Http.HttpClient httpClient)
        { _mediator = mediator; _httpClient = httpClient; }

        [Microsoft.AspNetCore.Mvc.HttpPost]
        public object Aprovar(int id)
        {
            var comando = new AprovarPedidoCommand(id);
            return _mediator.Send(comando);
        }

        [Microsoft.AspNetCore.Mvc.HttpGet("externo")]
        public object Externo(System.Net.Http.HttpRequestMessage request) => _httpClient.SendAsync(request);

        [Microsoft.AspNetCore.Mvc.HttpPost]
        [Microsoft.AspNetCore.Mvc.Route("rejeicoes/{provedorId}")]
        public object Rejeitar(int provedorId) => provedorId;
    }
}
'''

# Armadilhas: configuração que muda muitos fluxos sem aparecer no caminho deles.
INFRA = '''namespace Loja.Infra
{
    public class LojaDbContext : DbContext
    {
        protected override void OnModelCreating(ModelBuilder modelBuilder)
        {
            modelBuilder.Entity<Loja.Aprovacao.Pedido>().HasQueryFilter(p => p.Id > 0);
        }

        public override int SaveChanges()
        {
            return base.SaveChanges();
        }
    }

    public class AuditoriaInterceptor : SaveChangesInterceptor { }

    public class PedidoRepository
    {
        private readonly LojaDbContext _contexto;
        public PedidoRepository(LojaDbContext contexto) { _contexto = contexto; }
        public Loja.Aprovacao.Pedido Obter(int id) => _contexto.Find(id);
    }

    public class CobrancaService
    {
        private readonly IPagamentoClient _cliente;
        public CobrancaService(IPagamentoClient cliente) { _cliente = cliente; }
        public object Cobrar(decimal valor) => _cliente.Pagar(valor);
    }
}
'''

PROGRAMA = '''var builder = WebApplication.CreateBuilder(args);
builder.Services.AddControllers().AddJsonOptions(o => { });
builder.Services.AddHttpClient<IPagamentoClient, PagamentoClient>()
    .AddStandardResilienceHandler();
builder.Services.AddDbContext<Loja.Infra.LojaDbContext>(o => o.AddInterceptors(new Loja.Infra.AuditoriaInterceptor()));
builder.Services.ConfigureHttpClientDefaults(http =>
{
    http.AddStandardResilienceHandler();
});
var app = builder.Build();
app.Run();
'''


def montar_repo(raiz: Path) -> None:
    src = raiz / "src" / "Loja"
    src.mkdir(parents=True)
    for nome in ("Pedido", "Pagamento", "Estoque", "Frete"):
        (src / f"{nome}Service.cs").write_text(SERVICO.format(ns=nome + "s", nome=nome), encoding="utf-8")
    (src / "Mediacao.cs").write_text(MEDIATR, encoding="utf-8")
    for n in ("Relatorio", "Nota", "Etiqueta"):
        (src / f"Exportar{n}Processor.cs").write_text(TAREFA.format(n=n), encoding="utf-8")
    (src / "PedidosController.cs").write_text(CONTROLLER, encoding="utf-8")
    (src / "Aprovacao.cs").write_text(APROVACAO, encoding="utf-8")
    (src / "Infra.cs").write_text(INFRA, encoding="utf-8")
    (src / "Program.cs").write_text(PROGRAMA, encoding="utf-8")
    (src / "Dados").mkdir()
    (src / "Dados" / "LojaDadosContext.cs").write_text(
        "namespace Loja.Dados\n{\n    public class LojaDadosContext : DbContext\n    {\n"
        "        public DbSet<Loja.Aprovacao.Pedido> Pedidos { get; set; }\n        public DbSet<Fatura> Faturas { get; set; }\n"
        "        public DbSet<Cupom> Cupons { get; set; }\n    }\n}\n", encoding="utf-8")
    (src / "Dados" / "LojaDadosContextModelSnapshot.cs").write_text(
        "namespace Loja.Dados.Migrations\n{\n    partial class LojaDadosContextModelSnapshot : ModelSnapshot\n    {\n"
        "        protected override void BuildModel(ModelBuilder modelBuilder)\n        {\n"
        "            modelBuilder.Entity(\"Loja.Aprovacao.Pedido\", b =>\n                {\n                    b.HasKey(\"Id\");\n"
        "                    b.HasIndex(\"ClienteId\");\n                    b.ToTable(\"Pedidos\");\n                });\n"
        "        }\n    }\n}\n", encoding="utf-8")
    (raiz / "db").mkdir()
    (raiz / "db" / "faturas.sql").write_text("CREATE TABLE [dbo].[Faturas] ([Id] INT NOT NULL PRIMARY KEY, [Numero] INT);\n"
                                            "CREATE UNIQUE INDEX [UX_Faturas_Numero] ON [dbo].[Faturas] ([Numero]);\n",
                                            encoding="utf-8")
    (src / "Loja.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework>'
        "</PropertyGroup></Project>\n", encoding="utf-8")
    shutil.copytree(NUCLEO, raiz / ".harness", ignore=shutil.ignore_patterns("__pycache__"))
    for comando in (["git", "init", "-q"], ["git", "add", "-A", "src"],
                    ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
        subprocess.run(comando, cwd=raiz, **UTF8)
    (raiz / ".git" / "info" / "exclude").write_text(".harness/\n", encoding="utf-8")


BASE_AGREGADO = '''namespace Framework.Core.Domain.Aggregates.Handlers
{
    public abstract class AggregateHandlerBase<TAggregate, TResult> : IRequestHandler<TAggregate, TResult>
        where TAggregate : IRequest<TResult>
    {
        private readonly IValidationHandler _validacao;
        protected AggregateHandlerBase(IValidationHandler validacao) { _validacao = validacao; }

        public async Task<TResult> Handle(TAggregate request, CancellationToken cancellationToken)
        {
            try
            {
                return await Executar(request, cancellationToken);
            }
            catch (Exception ex)
            {
                _validacao.Add(ex.Message);
                return default;
            }
        }

        protected abstract Task<TResult> Executar(TAggregate request, CancellationToken cancellationToken);
    }
}
'''

HANDLER_AGREGADO = '''namespace Cadastro.Svc.Domain.{n}s
{{
    public class Gravar{n}Aggregate : IRequest<{n}> {{ public string Chave {{ get; set; }} }}

    public class Gravar{n}AggregateHandler : AggregateHandlerBase<Gravar{n}Aggregate, {n}>
    {{
        public Gravar{n}AggregateHandler(IValidationHandler validacao) : base(validacao) {{ }}
        protected override Task<{n}> Executar(Gravar{n}Aggregate request, CancellationToken cancellationToken)
            => Task.FromResult(new {n}());
    }}
}}
'''

FAMILIA_REGISTRO = '''namespace Cadastro.Svc.Infra
{
    public class AuditoriaInterceptor : SaveChangesInterceptor { }
    public class MigracaoHostedService : BackgroundService { }
    public class FilaEventos : IFilaEventos, IHostedService { }
    public class MoedaConverter : ValueConverter<Moeda, decimal> { }
    public class DataJsonConverter : JsonConverter<DateOnly> { }
    public class CorConverter : IValueConverter { }
    public class AutoAutorizaStartupFilter : IStartupFilter { }
    public class DonoAuthorizationHandler : AuthorizationHandler<DonoRequirement> { }
    public class EsquecidoMiddleware : IMiddleware { }
    public class LogExcecaoHandler : IRequestExceptionHandler<GravarCacheInfoAggregate, CacheInfo, Exception> { }
    public class CacheInfoGravadaHandler : INotificationHandler<CacheInfoGravada> { }
    public class Contrato { [JsonConverter(typeof(DataJsonConverter))] public DateOnly Inicio { get; set; } }
    public class ContratoConfiguration : IEntityTypeConfiguration<Contrato>
    {
        public void Configure(EntityTypeBuilder<Contrato> builder) => builder.Property(x => x.Valor).HasConversion(new MoedaConverter());
    }
}
'''

PROGRAMA_CADASTRO = '''var builder = WebApplication.CreateBuilder(args);
builder.Services.AddMediatR(cfg => cfg.RegisterServicesFromAssembly(typeof(Program).Assembly));
builder.Services.AddScoped<ISaveChangesInterceptor, AuditoriaInterceptor>();
builder.Services.AddHostedService(sp => new MigracaoHostedService(sp));
builder.Services.AddSingleton<IHostedService>(sp => (FilaEventos)sp.GetRequiredService<IFilaEventos>());
builder.Services.AddSingleton<IStartupFilter>(new AutoAutorizaStartupFilter());
builder.Services.AddScoped<IAuthorizationHandler, DonoAuthorizationHandler>();
var app = builder.Build();
app.Run();
'''


CONVERSORES_USO = '''namespace Cadastro.Svc.Domain
{
    public abstract class DataBaseConverter : JsonConverter { }
    public class DataIsoConverter : DataBaseConverter { }
    public class DocumentoConverter : JsonConverter { }
    public class TipoConverter : JsonConverter { }
    public class SoNoTesteConverter : JsonConverter { }
    public class SingletonConverter : JsonConverter
    {
        public static readonly SingletonConverter Instancia = new SingletonConverter();
    }
}
'''

SERIALIZACAO_USO = '''namespace Cadastro.Svc.Domain
{
    public class Serializacao
    {
        [JsonProperty(ItemConverterType = typeof(TipoConverter))]
        public string[] Tipos { get; set; }

        public string Serializar(object valor) => JsonConvert.SerializeObject(valor, new DocumentoConverter());
    }
}
'''

CONVERSORES_TESTE = '''namespace Cadastro.Svc.Tests
{
    public class ConversoresTests
    {
        [Fact]
        public void Serializa() => JsonConvert.SerializeObject(1, new SoNoTesteConverter());
    }
}
'''


def registros_do_extrator() -> None:
    """C1 (CL-573): base de agregado ligada ao MediatR por varredura não pode sair "NÃO REGISTRADO", nem hub achado por grau;
    e a família de registros que o extrator não reconhecia (por interface, por fábrica, conversor por propriedade/atributo)."""
    print("=== registro por varredura do MediatR e família de registros (CL-573)")
    raiz = Path(tempfile.mkdtemp(prefix="harness-registros-"))
    try:
        base = raiz / "library" / "Framework" / "Core" / "Domain" / "Aggregates" / "Handlers"
        base.mkdir(parents=True)
        (base / "AggregateHandlerBase.cs").write_text(BASE_AGREGADO, encoding="utf-8")
        src = raiz / "source" / "Cadastro.Svc.Domain"
        src.mkdir(parents=True)
        nomes = ("CacheInfo", "Cliente", "Endereco", "Contato", "Documento", "Telefone", "Email", "Banco",
                 "Conta", "Perfil", "Acesso", "Empresa")
        for n in nomes:
            (src / f"{n}Handlers.cs").write_text(HANDLER_AGREGADO.format(n=n), encoding="utf-8")
        (src / "Infra.cs").write_text(FAMILIA_REGISTRO, encoding="utf-8")
        (src / "Program.cs").write_text(PROGRAMA_CADASTRO, encoding="utf-8")
        (src / "Conversores.cs").write_text(CONVERSORES_USO, encoding="utf-8")
        (src / "Serializacao.cs").write_text(SERIALIZACAO_USO, encoding="utf-8")
        testes = raiz / "source" / "Cadastro.Svc.Tests"
        testes.mkdir(parents=True)
        (testes / "ConversoresTests.cs").write_text(CONVERSORES_TESTE, encoding="utf-8")
        shutil.copytree(NUCLEO, raiz / ".harness", ignore=shutil.ignore_patterns("__pycache__"))
        for comando in (["git", "init", "-q"], ["git", "add", "-A", "library", "source"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, **UTF8)
        r = subprocess.run([sys.executable, str(raiz / ".harness" / "extrair.py")], cwd=raiz, **UTF8)
        checar("extrair.py roda no repo com base de agregado", r.returncode == 0, r.stderr[-400:])
        if r.returncode:
            return
        cat = json.loads((raiz / ".harness" / "catalogo.json").read_text(encoding="utf-8"))
        por_nome = {}
        for n in cat["nos"]:
            if n.get("kind") != "metodo":
                por_nome.setdefault(n.get("nome"), n)
        aggr = por_nome.get("AggregateHandlerBase") or {}
        checar("AggregateHandlerBase é hub pelo grau", aggr.get("transversal") == "hub" and aggr.get("grau_entrada", 0) >= 8,
               json.dumps({k: aggr.get(k) for k in ("transversal", "grau_entrada")}))
        checar("AggregateHandlerBase fica ligado à varredura do AddMediatR (C1)",
               [g.get("tipo") for g in aggr.get("registros", [])] == ["varredura:mediatr"] and not aggr.get("nao_registrado"),
               json.dumps(aggr.get("registros")))
        transversais = (raiz / ".harness" / "transversais.md").read_text(encoding="utf-8")
        trecho = transversais[transversais.find("AggregateHandlerBase"):][:400]
        checar("transversais.md não diz NÃO REGISTRADO para a base de agregado",
               "AggregateHandlerBase" in transversais and "NÃO REGISTRADO" not in trecho.split("\n- `")[0], trecho)
        handler = por_nome.get("GravarCacheInfoAggregateHandler") or {}
        checar("handler concreto herda o registro da varredura",
               [g.get("tipo") for g in handler.get("registros", [])] == ["varredura:mediatr"], json.dumps(handler.get("registros")))
        checar("INotificationHandler também fica ligado à varredura",
               bool((por_nome.get("CacheInfoGravadaHandler") or {}).get("registros")))
        excecao = por_nome.get("LogExcecaoHandler") or {}
        checar("IRequestExceptionHandler é transversal de pipeline, ligado à varredura",
               excecao.get("transversal") == "pipeline" and bool(excecao.get("registros")) and not excecao.get("nao_registrado"),
               json.dumps({k: excecao.get(k) for k in ("transversal", "registros", "nao_registrado")}))
        ligados = ("AuditoriaInterceptor", "MigracaoHostedService", "FilaEventos", "MoedaConverter", "DataJsonConverter",
                   "AutoAutorizaStartupFilter", "DonoAuthorizationHandler")
        soltos = [x for x in ligados if (por_nome.get(x) or {}).get("nao_registrado") or not (por_nome.get(x) or {}).get("registros")]
        checar("registro por interface, por fábrica e conversor por propriedade/atributo são reconhecidos", not soltos, str(soltos))
        checar("IValueConverter (binding de XAML) não é conversor do banco",
               not (por_nome.get("CorConverter") or {}).get("transversal"), json.dumps(por_nome.get("CorConverter", {}).get("transversal")))
        checar("controle: middleware nunca ligado continua NÃO REGISTRADO",
               bool((por_nome.get("EsquecidoMiddleware") or {}).get("nao_registrado")))
        hubs_soltos = [n["id"] for n in cat["nos"] if n.get("transversal") == "hub" and n.get("nao_registrado")]
        checar("nenhum hub sai como NÃO REGISTRADO", not hubs_soltos, str(hubs_soltos[:5]))
        prova = lambda nome: [(g.get("tipo"), g.get("escopo", "")[:30], g.get("arquivo", "").rsplit("/", 1)[-1])
                              for g in (por_nome.get(nome) or {}).get("registros", [])]
        checar("base abstrata herdada por outro tipo não é código morto (prova: a herança)",
               [x[0] for x in prova("DataBaseConverter")] == ["base"] and not (por_nome.get("DataBaseConverter") or {}).get("nao_registrado"),
               str(prova("DataBaseConverter")))
        checar("conversor passado por argumento (`new X()` em outro arquivo) é uso direto",
               [(x[0], x[1].startswith("uso direto (new/typeof)"), x[2]) for x in prova("DocumentoConverter")]
               == [("uso-direto", True, "Serializacao.cs")],
               str(prova("DocumentoConverter")))
        checar("conversor citado por `typeof(X)` em outro arquivo é uso direto",
               [x[0] for x in prova("TipoConverter")] == ["uso-direto"], str(prova("TipoConverter")))
        checar("conversor de produção usado só no teste vem avisado como SÓ EM TESTE",
               any("SÓ EM TESTE" in g.get("escopo", "") for g in (por_nome.get("SoNoTesteConverter") or {}).get("registros", [])),
               str(prova("SoNoTesteConverter")))
        checar("controle: o singleton do próprio corpo não prova uso — continua NÃO REGISTRADO",
               bool((por_nome.get("SingletonConverter") or {}).get("nao_registrado")), str(prova("SingletonConverter")))
        bloco = transversais[transversais.find("`Cadastro.Svc.Domain.DocumentoConverter`"):][:400]
        checar("transversais.md mostra onde o conversor é usado", "Serializacao.cs:" in bloco and "uso direto" in bloco, bloco[:300])
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


CONTROLLER_CADASTRO = '''namespace Cadastro.Svc.Api
{
    [ApiController]
    [Route("api/cadastros")]
    public class CadastrosController : ControllerBase
    {
        private readonly ICacheInfoService _servico;
        public CadastrosController(ICacheInfoService servico) { _servico = servico; }

        [HttpPost]
        public Task Processar(string chave, CancellationToken cancellationToken) => _servico.GravarAsync(chave, cancellationToken);
    }
}
'''

SERVICO_CACHEINFO = '''namespace Cadastro.Svc.Application.CacheInfos.Services
{
    public interface ICacheInfoService { Task GravarAsync(string chave, CancellationToken cancellationToken); }

    public class CacheInfoService : ICacheInfoService
    {
        private readonly IMediator _mediator;
        public CacheInfoService(IMediator mediator) { _mediator = mediator; }

        public async Task GravarAsync(string chave, CancellationToken cancellationToken)
        {
            try
            {
                await _mediator.Send(new GravarCacheInfoAggregate { Chave = chave }, cancellationToken);
            }
            catch (DbUpdateException)
            {
                await _mediator.Send(new GravarCacheInfoAggregate { Chave = chave }, cancellationToken);
            }
        }
    }
}
'''


def requisitos_do_bugfix() -> None:
    """C2/C3 (CL-573): base de grau ≥ 50 sem anotação no fluxo é lacuna bloqueante; bugfix sem causa raiz no mapa e
    sem porta não entra em pendente — o diff colado não substitui levantamento, fluxo e fotografia."""
    print("=== requisitos do trabalho: causa raiz, fluxo da porta e transversal crítico (CL-573)")
    raiz = Path(tempfile.mkdtemp(prefix="harness-requisitos-"))
    try:
        base = raiz / "library" / "Framework" / "Core" / "Domain" / "Aggregates" / "Handlers"
        base.mkdir(parents=True)
        (base / "AggregateHandlerBase.cs").write_text(BASE_AGREGADO, encoding="utf-8")
        dominio = raiz / "source" / "Cadastro.Svc.Domain"
        dominio.mkdir(parents=True)
        for n in ["CacheInfo"] + [f"Item{i:02d}" for i in range(54)]:
            (dominio / f"{n}Handlers.cs").write_text(HANDLER_AGREGADO.format(n=n), encoding="utf-8")
        servicos = raiz / "source" / "Cadastro.Svc.Application" / "CacheInfos" / "Services"
        servicos.mkdir(parents=True)
        (servicos / "CacheInfoService.cs").write_text(SERVICO_CACHEINFO, encoding="utf-8")
        api = raiz / "source" / "Cadastro.Svc.Api"
        api.mkdir(parents=True)
        (api / "CadastrosController.cs").write_text(CONTROLLER_CADASTRO, encoding="utf-8")
        (api / "Program.cs").write_text(PROGRAMA_CADASTRO, encoding="utf-8")
        pasta = raiz / ".harness"
        shutil.copytree(NUCLEO, pasta, ignore=shutil.ignore_patterns("__pycache__"))
        for comando in (["git", "init", "-q"], ["git", "add", "-A", "library", "source"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, **UTF8)

        def py(script: str, *args: str):
            return subprocess.run([sys.executable, str(pasta / script), *args], cwd=raiz, **UTF8)

        r = py("extrair.py")
        checar("extrair.py roda no repo do CL-573", r.returncode == 0, r.stderr[-400:])
        if r.returncode:
            return
        cat = json.loads((pasta / "catalogo.json").read_text(encoding="utf-8"))
        aggr = next(n for n in cat["nos"] if n.get("nome") == "AggregateHandlerBase")
        servico = next(n for n in cat["nos"] if n["id"].endswith("CacheInfoService.GravarAsync") or
                       n["id"].split("__sig_")[0].endswith("CacheInfoService.GravarAsync"))
        fora = next(n for n in cat["nos"] if n.get("nome") == "GravarItem07AggregateHandler")
        checar("handler de *Aggregate fica ligado à mensagem pela cadeia genérica (não pelo sufixo)",
               any(a["tipo"] == "trata" and a["para"] == "GravarCacheInfoAggregate" and a.get("origem") == "cadeia-generica"
                   for a in cat["arestas"]))

        fluxo = py("extrair.py", "--fluxo", "POST /api/cadastros", "--profundidade", "6").stdout
        checar("harness_fluxo mostra a base no caminho como transversal sem anotação",
               "## Transversais no caminho" in fluxo and "AggregateHandlerBase" in fluxo and "**sem anotação**" in fluxo,
               fluxo[-900:])
        checar("harness_fluxo sinaliza LACUNA BLOQUEANTE para a base de grau ≥ 50",
               "## LACUNA BLOQUEANTE" in fluxo and aggr["id"] in fluxo.split("## LACUNA BLOQUEANTE")[-1], fluxo[-600:])

        trabalhos = pasta / "trabalhos"
        trabalhos.mkdir(exist_ok=True)
        lista = "\n## Arquivos autorizados\n- `source/Cadastro.Svc.Application/CacheInfos/Services/CacheInfoService.cs`\n"
        so_diff = ("veredito: elaboracao\ntipo: bugfix\n\n## Tarefa\naplica o diff colado:\n```diff\n"
                   "+ catch (DbUpdateException) { retry }\n```\n" + lista)
        (trabalhos / "fix-cacheinfo.md").write_text(so_diff, encoding="utf-8")
        r = py("requisitos_trabalho.py", "fix-cacheinfo")
        checar("bugfix só com o diff colado: requisitos recusa (sem causa raiz nem porta)",
               r.returncode == 1 and "Causa raiz" in r.stdout and "porta:" in r.stdout, r.stdout[-500:])
        v = py("validar_entrega.py", "--trabalho", "fix-cacheinfo")
        checar("validar_entrega recusa implementar bugfix sem causa raiz (saída 8, sem gastar rodada)",
               v.returncode == 8 and "CAUSA RAIZ" in v.stdout, (v.stdout + v.stderr)[-500:])

        def trabalho(simbolo: str, valor: str) -> str:
            return so_diff.replace(lista, "") + (f"\n## Causa raiz\n- sintoma: 23505 em IX_CacheInfos_Chave_Ativa\n"
                                                 f"- `{simbolo}@{valor}` — o retry nunca roda\n"
                                                 "- porta: POST /api/cadastros\n" + lista)

        (trabalhos / "fix-cacheinfo.md").write_text(trabalho(servico["id"], servico["hash"]), encoding="utf-8")
        r = py("requisitos_trabalho.py", "fix-cacheinfo")
        checar("com causa e porta, a base de grau ≥ 50 sem anotação no fluxo ainda bloqueia",
               r.returncode == 1 and aggr["id"] in r.stdout and "sem anotação curada" in r.stdout, r.stdout[-600:])

        anotacoes = pasta / "anotacoes.md"
        antes = anotacoes.read_text(encoding="utf-8") if anotacoes.exists() else ""
        anotacoes.write_text(antes + f"\n- `{aggr['id']}` — [transversal] base sem efeito descrito\n", encoding="utf-8")
        r = py("requisitos_trabalho.py", "fix-cacheinfo")
        checar("anotação sem arquivo:linha não é curada: continua bloqueando", r.returncode == 1, r.stdout[-300:])
        anotacoes.write_text(antes + f"\n- `{aggr['id']}` — [transversal] Handle captura TODA exceção, registra no "
                             "IValidationHandler e devolve default: quem chama nunca vê a exceção "
                             "(AggregateHandlerBase.cs:16)\n", encoding="utf-8")
        r = py("requisitos_trabalho.py", "fix-cacheinfo")
        checar("com a anotação curada, o trabalho passa e o atestado é gravado",
               r.returncode == 0 and (trabalhos / "fix-cacheinfo.requisitos.json").is_file(), r.stdout[-500:])

        hook = NUCLEO.parent / "claude-code-harness" / ".claude" / "hooks" / "portao_escrita.py"
        texto = (trabalhos / "fix-cacheinfo.md").read_text(encoding="utf-8")
        payload = json.dumps({"tool_name": "Write", "cwd": str(raiz), "tool_input": {
            "file_path": str(trabalhos / "fix-cacheinfo.md"), "content": texto.replace("elaboracao", "pendente")}})
        env = {k: x for k, x in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
        h = subprocess.run([sys.executable, str(hook)], input=payload, env=env, **UTF8)
        checar("portão deixa entrar em pendente com o atestado do mapa", h.returncode == 0, h.stderr[-300:])

        (trabalhos / "fix-cacheinfo.md").write_text(trabalho(servico["id"], "000000000000"), encoding="utf-8")
        r = py("requisitos_trabalho.py", "fix-cacheinfo")
        checar("hash da causa raiz que não confere com o catálogo é lacuna", r.returncode == 1 and "hash atual" in r.stdout,
               r.stdout[-300:])
        (trabalhos / "fix-cacheinfo.md").write_text(trabalho(fora["id"], fora["hash"]), encoding="utf-8")
        r = py("requisitos_trabalho.py", "fix-cacheinfo")
        checar("causa raiz fora do fluxo da porta é lacuna", r.returncode == 1 and "não está no fluxo" in r.stdout,
               r.stdout[-300:])
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


SERVICO_CL573 = """using MediatR;
using Microsoft.EntityFrameworkCore;

namespace Cadastro.Svc.Application.CacheInfos.Services
{
    public interface ICacheInfoService { Task GravarAsync(string chave, string valor, CancellationToken cancellationToken); }

    public class CacheInfoService : ICacheInfoService
    {
        private readonly IMediator _mediator;
        private readonly ICacheInfoQuery _consulta;

        public CacheInfoService(IMediator mediator, ICacheInfoQuery consulta)
        {
            _mediator = mediator;
            _consulta = consulta;
        }

        public async Task GravarAsync(string chave, string valor, CancellationToken cancellationToken)
        {
            var atual = await _consulta.GetAtivoPorChave(chave, cancellationToken);
            if (atual is not null)
                await _mediator.Send(new DescartarCacheInfoAggregate { Id = atual.Id }, cancellationToken);
            try
            {
                await _mediator.Send(new GravarCacheInfoAggregate { Chave = chave, Valor = valor }, cancellationToken);
            }
            catch (DbUpdateException)
            {
                await _mediator.Send(new GravarCacheInfoAggregate { Chave = chave, Valor = valor }, cancellationToken);
            }
        }
    }
}
"""

TESTE_DESCARTE_CL573 = """namespace Cadastro.Svc.Tests.UnitTests.CacheInfos
{
    public class CacheInfoServiceDescarteTests
    {
        private readonly Mock<IMediator> _mediator = new();
        private readonly Mock<ICacheInfoQuery> _consulta = new();

        [Fact]
        [Trait("Criterio", "C1")]
        public async Task Repete_a_gravacao_quando_a_chave_ativa_ja_existe()
        {
            _mediator.SetupSequence(m => m.Send(It.IsAny<GravarCacheInfoAggregate>(), It.IsAny<CancellationToken>()))
                .ThrowsAsync(new DbUpdateException("23505"))
                .ReturnsAsync(new CacheInfo());
            var servico = new CacheInfoService(_mediator.Object, _consulta.Object);
            await servico.GravarAsync("k", "v", CancellationToken.None);
            _mediator.Verify(m => m.Send(It.IsAny<GravarCacheInfoAggregate>(), It.IsAny<CancellationToken>()), Times.Exactly(2));
        }
    }
}
"""

CONSULTA_CL573 = """namespace Cadastro.Svc.Queries.CacheInfos
{
    public class CacheInfoQuery : ICacheInfoQuery
    {
        private readonly DataContext _context;
        public CacheInfoQuery(DataContext context) { _context = context; }

        public async Task<CacheInfo> GetAtivoPorChave(string chave, CancellationToken cancellationToken)
        {
            return await _context.CacheInfos.AsNoTracking()
                .FirstOrDefaultAsync(c => c.Chave == chave && c.EstaAtivo, cancellationToken);
        }
    }
}
"""

CONTEXTO_CL573 = """namespace Cadastro.Svc.Infra.Data
{
    public class DataContext : DbContext
    {
        private readonly IAcessoUsuario _acesso;
        public DataContext(DbContextOptions<DataContext> options, IAcessoUsuario acesso) : base(options) { _acesso = acesso; }

        public DbSet<CacheInfo> CacheInfos { get; set; }

        protected override void OnModelCreating(ModelBuilder modelBuilder)
        {
            modelBuilder.ApplyConfigurationsFromAssembly(typeof(DataContext).Assembly);
            modelBuilder.Entity<CacheInfo>().HasQueryFilter(c => c.EstaAtivo && _acesso.EmpresasPermitidas.Contains(c.EmpresaId));
        }
    }
}
"""

CONFIGURACAO_CL573 = """namespace Cadastro.Svc.Infra.Data.Configurations
{
    public class CacheInfoConfiguration : IEntityTypeConfiguration<CacheInfo>
    {
        public void Configure(EntityTypeBuilder<CacheInfo> builder)
        {
            builder.ToTable("CacheInfos");
            builder.HasKey(c => c.Id);
            builder.HasIndex(c => c.Chave).IsUnique().HasFilter("\\"EstaAtivo\\" = true").HasDatabaseName("IX_CacheInfos_Chave_Ativa");
        }
    }
}
"""

ENTIDADE_CL573 = """namespace Cadastro.Svc.Domain.CacheInfos
{
    public class CacheInfo
    {
        public Guid Id { get; private set; }
        public string Chave { get; private set; }
        public string Valor { get; private set; }
        public bool EstaAtivo { get; private set; }
        public Guid EmpresaId { get; private set; }
    }

    public class GravarCacheInfoAggregate : IRequest<CacheInfo> { public string Chave { get; set; } public string Valor { get; set; } }
    public class DescartarCacheInfoAggregate : IRequest<CacheInfo> { public Guid Id { get; set; } }
}
"""


def na_linha(texto: str, marcador: str, linha: int) -> str:
    """Empurra o texto com linhas em branco até `marcador` cair em `linha` — as mesmas do cadastro.svc."""
    atual = texto[:texto.index(marcador)].count("\n") + 1
    assert atual <= linha, (marcador, atual)
    return "\n" * (linha - atual) + texto


def detectores_do_cl573() -> None:
    """C4/C5/C6 (CL-573) no repositório com a forma do cadastro.svc antes da correção: o inventário das regras r11/r12 e
    da regra de teste acusa os arquivos e linhas da validação; sem a regra r12, a régua de consultas avisa."""
    print("=== detectores do CL-573: catch morto, mock que lança, chave única sob filtro")
    raiz = Path(tempfile.mkdtemp(prefix="harness-cl573-"))
    try:
        base = raiz / "library" / "Framework" / "Core" / "Domain" / "Aggregates" / "Handlers"
        base.mkdir(parents=True)
        (base / "AggregateHandlerBase.cs").write_text(BASE_AGREGADO, encoding="utf-8")
        arquivos = {
            "source/Cadastro.Svc.Application/CacheInfos/Services/CacheInfoService.cs":
                na_linha(SERVICO_CL573, "catch (DbUpdateException)", 36),
            "source/Cadastro.Svc.Tests/UnitTests/CacheInfos/CacheInfoServiceDescarteTests.cs": TESTE_DESCARTE_CL573,
            "source/Cadastro.Svc.Queries/CacheInfos/CacheInfoQuery.cs": na_linha(CONSULTA_CL573, "return await _context", 42),
            "source/Cadastro.Svc.Infra/Data/DataContext.cs": na_linha(CONTEXTO_CL573, "modelBuilder.Entity<CacheInfo>()", 151),
            "source/Cadastro.Svc.Infra/Data/Configurations/CacheInfoConfiguration.cs": CONFIGURACAO_CL573,
            "source/Cadastro.Svc.Domain/CacheInfos/CacheInfo.cs": ENTIDADE_CL573,
            "source/Cadastro.Svc.Api/Program.cs": PROGRAMA_CADASTRO,
        }
        for rel, texto in arquivos.items():
            (raiz / rel).parent.mkdir(parents=True, exist_ok=True)
            (raiz / rel).write_text(texto, encoding="utf-8")
        pasta = raiz / ".harness"
        shutil.copytree(NUCLEO, pasta, ignore=shutil.ignore_patterns("__pycache__"))
        for comando in (["git", "init", "-q"], ["git", "add", "-A", "library", "source"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, **UTF8)
        (raiz / ".git" / "info" / "exclude").write_text(".harness/\n", encoding="utf-8")

        def py(script: str, *args: str):
            return subprocess.run([sys.executable, str(pasta / script), *args], cwd=raiz, **UTF8)

        def no_validador(codigo: str) -> str:
            r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, '.harness'); "
                                "import validar_entrega as v; from pathlib import Path; raiz = Path('.').resolve()\n"
                                + codigo], cwd=raiz, **UTF8)
            return r.stdout + r.stderr

        r = py("extrair.py")
        checar("extrair.py roda no repo com a forma do cadastro.svc", r.returncode == 0, r.stderr[-400:])
        if r.returncode:
            return
        cat = json.loads((pasta / "catalogo.json").read_text(encoding="utf-8"))
        info = (cat.get("indices") or {}).get("CacheInfo") or {}
        checar("catálogo guarda o filtro do índice único e o HasQueryFilter da entidade",
               any(i.get("filtro") == '"EstaAtivo" = true' and i.get("unico") for i in info.get("indices") or [])
               and any(g.get("linha") == 151 and "EmpresaId" in g.get("colunas", []) for g in info.get("filtros_globais") or []),
               json.dumps(info, ensure_ascii=False)[:600])

        nova = "source/Cadastro.Svc.Queries/CacheInfos/CacheInfoPorChaveQuery.cs"
        (raiz / nova).write_text(CONSULTA_CL573.replace("class CacheInfoQuery", "class CacheInfoPorChaveQuery"),
                                 encoding="utf-8")
        saida = no_validador(f"v_, _p, _r, notas = v.etapa_consultas(raiz, ['{nova}'])\nprint('\\n'.join(notas))")
        checar("sem a regra r12, a régua de consultas avisa a leitura pela chave única sob o filtro de acesso",
               "ATENÇÃO — leitura pela chave de índice único sob filtro global" in saida and "DataContext.cs:151" in saida,
               saida[-600:])
        (raiz / nova).unlink()

        regras = (("r11", "catch-morto-em-agregado", "Retry de persistência fora do handler do agregado"),
                  ("r12", "chave-unica-sob-filtro", "Leitura de idempotência ignora o filtro de acesso"),
                  ("r13", "mock-agregado-lanca", "Teste não faz o agregado lançar"))
        for id_regra, detector, titulo in regras:
            r = py("arquitetura.py", "--regra", id_regra, "--detector", detector, "--titulo", titulo,
                   "--conserto", "trate pelo resultado do agregado; leia com IgnoreQueryFilters()", "--quem", "Fulana")
            checar(f"regra {id_regra} registrada com o detector {detector}", f"regra {id_regra} gravada" in r.stdout,
                   (r.stdout + r.stderr)[-300:])
        inventario = py("estrutura_codigo.py", "--regras", "--inventario").stdout
        secoes = {m.group(1): m.group(2) for m in re.finditer(r"^## (r1\d) — .*?\n(.*?)(?=^## |\Z)", inventario, re.M | re.S)}
        checar("C4: r11 acusa CacheInfoService.cs:36",
               "- source/Cadastro.Svc.Application/CacheInfos/Services/CacheInfoService.cs: 1 ocorrência(s) — linhas 36"
               in secoes.get("r11", ""), inventario[-900:])
        checar("C6: r12 acusa CacheInfoQuery.cs:42",
               "- source/Cadastro.Svc.Queries/CacheInfos/CacheInfoQuery.cs: 1 ocorrência(s) — linhas 42"
               in secoes.get("r12", ""), inventario[-900:])
        checar("C5: a regra de teste acusa CacheInfoServiceDescarteTests.cs",
               "- source/Cadastro.Svc.Tests/UnitTests/CacheInfos/CacheInfoServiceDescarteTests.cs: 1 ocorrência(s)"
               in secoes.get("r13", ""), inventario[-900:])

        servico, teste = list(arquivos)[:2]
        for rel in (servico, teste):
            (raiz / rel).write_text((raiz / rel).read_text(encoding="utf-8") + "\n", encoding="utf-8")
        saida = no_validador(f"violacoes, notas = v.etapa_estrutura(raiz, ['{servico}'], {{}}, {{}}, ['{teste}'])\n"
                             "print('\\n'.join(f\"{x['arquivo']}:{x['linha']} {x['titulo']}\" for x in violacoes))\n"
                             "print('\\n'.join(notas))")
        checar("validador reprova o catch morto no serviço tocado (r11)",
               re.search(r"CacheInfoService\.cs:36 regra r11 .*catch \(DbUpdateException\) em volta de "
                         r"Send\(GravarCacheInfoAggregate\)", saida) is not None, saida[-900:])
        checar("validador mede o teste tocado e reprova o mock que lança (r13)",
               re.search(r"CacheInfoServiceDescarteTests\.cs:\d+ regra r13 .*GravarCacheInfoAggregate \(ThrowsAsync\)", saida)
               is not None and "regras de teste (r13)" in saida, saida[-900:])

        corrigido = SERVICO_CL573.replace("""            try
            {
                await _mediator.Send(new GravarCacheInfoAggregate { Chave = chave, Valor = valor }, cancellationToken);
            }
            catch (DbUpdateException)
            {
                await _mediator.Send(new GravarCacheInfoAggregate { Chave = chave, Valor = valor }, cancellationToken);
            }""", """            var gravado = await _mediator.Send(new GravarCacheInfoAggregate { Chave = chave, Valor = valor }, cancellationToken);
            if (gravado is null)
                throw new CacheInfoNaoGravadoException(chave);""")
        (raiz / servico).write_text(corrigido, encoding="utf-8")
        consulta = "source/Cadastro.Svc.Queries/CacheInfos/CacheInfoQuery.cs"
        (raiz / consulta).write_text(CONSULTA_CL573.replace("AsNoTracking()", "AsNoTracking().IgnoreQueryFilters()"),
                                     encoding="utf-8")
        saida = no_validador(f"violacoes, notas = v.etapa_estrutura(raiz, ['{servico}', '{consulta}'], {{}}, {{}}, [])\n"
                             "print('\\n'.join(x['titulo'] for x in violacoes))")
        checar("depois da correção (resultado do agregado, IgnoreQueryFilters) r11 e r12 ficam quietos",
               "regra r11" not in saida and "regra r12" not in saida, saida[-600:])
    finally:
        shutil.rmtree(raiz, ignore_errors=True)


def main() -> int:
    """A pasta pessoal do harness é trocada por uma temporária com a base do mês em dia: nada da máquina é lido nem escrito."""
    from datetime import date
    casa = Path(tempfile.mkdtemp(prefix="harness-casa-"))
    os.environ["HARNESS_HOME"] = str(casa)
    (casa / "harness" / "seguranca").mkdir(parents=True)
    (casa / "harness" / "seguranca" / "estado.json").write_text(json.dumps({"atualizado_em": date.today().isoformat()}), encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="harness-envelope-"))
    try:
        registros_do_extrator()
        requisitos_do_bugfix()
        detectores_do_cl573()
        return executar(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(casa, ignore_errors=True)


def executar(raiz: Path) -> int:
    pasta = raiz / ".harness"
    montar_repo(raiz)

    def py(script: str, *args: str):
        return subprocess.run([sys.executable, str(pasta / script), *args], cwd=raiz, **UTF8)

    print("=== pipeline no repo sintético")
    for etapa in ("extrair.py", "planejar_mapeamento.py"):
        r = py(etapa)
        checar(f"{etapa} roda", r.returncode == 0, r.stderr[-400:])
        if r.returncode:
            return 1
    recorte = py("planejar_mapeamento.py", "--prompt-particao", "1").stdout
    cabecalho = json.loads(re.search(r'^\s*(\{"schema_version".*\})\s*$', recorte, re.M).group(1))
    envelope = raiz / re.search(r"envelope \(grave exatamente aqui\): (\S+)", recorte).group(1)
    # As unidades se espalham pelas partições (paralelismo). O planner exige que a
    # unidade seja da campanha, não da partição, então o teste junta todas.
    recortes, indice = [recorte], 2
    while True:
        r = py("planejar_mapeamento.py", "--prompt-particao", str(indice))
        if r.returncode:
            break
        recortes.append(r.stdout)
        indice += 1
    por_unidade: dict[str, list] = {}
    for texto in recortes:
        for u, s, h, arq, lin in re.findall(
                r"unidade_id: (\S+)\n\s+simbolo:\s+(\S+)\n\s+hash:\s+(\S+)\n\s+em:\s+(\S+):(\d+)", texto):
            por_unidade.setdefault(u, []).append((s, h, f"{Path(arq).name}:{lin}"))
    # Os casos plantam defeitos no 1º e 2º símbolo da unidade: só servem unidades com 2+.
    unidades = [u for u in por_unidade if len(por_unidade[u]) >= 2]
    checar("campanha com ao menos 4 unidades", len(unidades) >= 4, str(len(unidades)))
    checar("cabeçalho do recorte traz agente e modelo", {"agente", "modelo"} <= set(cabecalho))
    checar("recorte avisa a regra do arquivo:linha", "revisado=true exige" in recorte)
    if len(unidades) < 4:
        return 1
    A, B, C, D = unidades[:4]

    def evento(u, s, h, ancora, **extra):
        base = {"unidade_id": u, "simbolo": s, "hash": h, "classe": "regra", "risco": "medio",
                "ambiguidade": "baixo", "impacto": "medio", "confianca": "lido", "tier": "forte",
                "evidencias": [f"{ancora} valida entrada e lança exceção", "regra de desconto acima de 1000"],
                "resumo": "Calcula e valida valores do domínio, lido no teste.", "revisado": True}
        base.update(extra)
        return base

    linhas = [json.dumps(cabecalho, ensure_ascii=False)]
    for i, (s, h, anc) in enumerate(por_unidade[A]):
        ev = evento(A, s, h, anc)
        if i == 0:
            ev.update(risco="bajo", impacto="Médio", taxonomia="estrutura",
                      resumo="Devuelve el total con los descuentos del archivo.")
            ev["origen"] = "agente:mapear-forte"
        linhas.append(json.dumps(ev, ensure_ascii=False))
    for i, (s, h, anc) in enumerate(por_unidade[B]):
        linha = json.dumps(evento(B, s, h, anc), ensure_ascii=False)
        linhas.append(linha.replace('"classe":', '"modelo":"classe":', 1) if i == 0 else linha)
    for i, (s, h, anc) in enumerate(por_unidade[C]):
        ev = evento(C, s, h, anc)
        if i == 0:
            ev["classe"] = "consulta"
        if i == 1:
            ev["evidencias"] = ["copiado do palpite do planner", "sem âncora nenhuma"]
        linhas.append(json.dumps(ev, ensure_ascii=False))
    for i, (s, h, anc) in enumerate(por_unidade[D]):
        linhas.append(json.dumps(evento(D, s, "000000000000" if i == 0 else h, anc), ensure_ascii=False))
    envelope.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    overlay = pasta / "mapa-semantico.jsonl"
    linhas_overlay = len(overlay.read_text(encoding="utf-8").splitlines())
    bytes_envelope = envelope.read_bytes()

    print("\n=== --validar-eventos: todos os erros de uma vez, sem escrever")
    r = py("planejar_mapeamento.py", "--validar-eventos", str(envelope))
    checar("sai com 2", r.returncode == 2, r.stdout[-300:] + r.stderr[-300:])
    checar("lista os 4 erros", "erros (4)" in r.stdout, r.stdout[:400])
    checar("JSON inválido", "JSON inválido" in r.stdout)
    checar("classe fora do domínio", "classe deve ser um de" in r.stdout)
    checar("mapa fabricado recusado", "revisado=true exige" in r.stdout)
    checar("hash não atual", "não é atual" in r.stdout)
    for trecho in ("'bajo' → 'baixo'", "'Médio' → 'medio'", "'origen' → 'origem'",
                   "taxonomia 'estrutura'", "espanhol"):
        checar(f"normaliza/avisa {trecho}", trecho in r.stdout)
    checar("não escreveu no envelope", envelope.read_bytes() == bytes_envelope)
    checar("não escreveu no overlay", len(overlay.read_text(encoding="utf-8").splitlines()) == linhas_overlay)

    print("\n=== hook SubagentStop: o analista não devolve envelope com erro")
    hook = Path(__file__).resolve().parent / ".claude" / "hooks" / "validar_envelope_analista.py"
    env_hook = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    env_hook["PYTHONIOENCODING"] = "utf-8"
    agente = f"teste-{raiz.name}"

    pasta_transcripts = Path(tempfile.mkdtemp(prefix="harness-transcripts-"))  # fora do repo: não o suja

    def transcript(nome: str, usos: list) -> Path:
        caminho = pasta_transcripts / f"{nome}.jsonl"
        linhas_t = [json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"t{i}", "name": n, "input": entrada}]}}) for i, (n, entrada) in enumerate(usos)]
        caminho.write_text("\n".join(linhas_t) + "\n", encoding="utf-8")
        return caminho

    def parar(caminho_transcript: Path, agente_id: str):
        entrada = {"hook_event_name": "SubagentStop", "cwd": str(raiz), "agent_id": agente_id,
                   "agent_type": "mapear-forte", "agent_transcript_path": str(caminho_transcript),
                   "stop_hook_active": False}
        return subprocess.run([sys.executable, str(hook)], input=json.dumps(entrada), cwd=raiz, env=env_hook, **UTF8)

    gravou = transcript("analista", [("mcp__harness__harness_gravar_eventos",
                                      {"envelope": str(envelope.relative_to(raiz)), "agente": "mapear-forte",
                                       "modelo": "claude-sonnet-5", "eventos": []})])
    r = parar(gravou, agente)
    checar("hook segura o analista com envelope errado (2)", r.returncode == 2, r.stdout[-300:] + r.stderr[-300:])
    checar("hook devolve ao analista os 3 erros corrigíveis", "corrija (3)" in r.stderr and envelope.name in r.stderr,
           r.stderr[:400])
    checar("hook separa o hash não atual como replanejar", "devolva `replanejar` com estes (1)" in r.stderr
           and "não é atual" in r.stderr.split("replanejar` com estes")[-1], r.stderr[:600])
    checar("hook manda corrigir com Edit, não reenviar", "com Edit no próprio envelope" in r.stderr)
    checar("segunda tentativa ainda segura", parar(gravou, agente).returncode == 2)
    checar("terceira libera: nunca prende em laço", parar(gravou, agente).returncode == 0)
    pelo_write = transcript("analista-write", [("Write", {"file_path": str(envelope), "content": "..."})])
    checar("envelope gravado por Write também é validado", parar(pelo_write, agente + "-w").returncode == 2)
    # Só hash não atual: reescrever a linha não resolve, o analista devolve `replanejar` e sai.
    so_hash = pasta / "eventos-teste-so-hash.jsonl"
    s0, h0, a0 = por_unidade[A][0]
    so_hash.write_text(json.dumps(cabecalho, ensure_ascii=False) + "\n"
                       + json.dumps(evento(A, s0, "000000000000", a0), ensure_ascii=False) + "\n", encoding="utf-8")
    r = py("planejar_mapeamento.py", "--validar-eventos", str(so_hash))
    checar("envelope só com hash velho é erro de linha", r.returncode == 2 and "não é atual" in r.stdout,
           r.stdout[-300:] + r.stderr[-300:])
    pelo_hash = transcript("analista-hash", [("Write", {"file_path": str(so_hash), "content": "..."})])
    checar("só hash não atual não segura o analista", parar(pelo_hash, agente + "-h").returncode == 0)
    so_hash.unlink()
    sem_envelope = transcript("analista-sem", [("mcp__harness__harness_no", {"simbolo": "X"})])
    checar("analista que não gravou envelope sai livre", parar(sem_envelope, agente + "-s").returncode == 0)
    checar("hook não escreveu no envelope", envelope.read_bytes() == bytes_envelope)

    print("\n=== com envelope pendente, planner e extrator recusam")
    r = py("planejar_mapeamento.py")
    checar("planner recusa (2)", r.returncode == 2 and envelope.name in r.stderr, r.stderr[-300:])
    r = py("extrair.py")
    checar("extrator recusa (2)", r.returncode == 2 and envelope.name in r.stderr, r.stderr[-300:])
    r = py("extrair.py", "--impacto", por_unidade[A][1][0])
    checar("consulta --impacto não é travada", r.returncode == 0, r.stderr[-300:])
    # O método tem ao menos o dono (a classe) como dependente de salto 1.
    checar("impacto separado por salto", "## salto 1" in r.stdout, r.stdout[:300])

    print("\n=== --aplicar-eventos parcial")
    r = py("planejar_mapeamento.py", "--aplicar-eventos", str(envelope))
    checar("sai com 3", r.returncode == 3, r.stdout[-300:] + r.stderr[-300:])
    novos = [json.loads(l) for l in overlay.read_text(encoding="utf-8").splitlines()[linhas_overlay:]]
    checar("só a unidade A entrou", {e["unidade_id"] for e in novos} == {A})
    checar("todos os eventos de A", len(novos) == len(por_unidade[A]))
    primeiro = next(e for e in novos if e["simbolo"] == por_unidade[A][0][0])
    checar("risco normalizado", primeiro["risco"] == "baixo")
    checar("origem/agente/modelo herdados", primeiro.get("origem") == "agente:mapear-forte"
           and primeiro.get("agente") == "mapear-forte" and bool(primeiro.get("modelo")))
    checar("taxonomia constante", primeiro["taxonomia"] == "mapeamento-semantico-v2")
    residual = envelope.read_text(encoding="utf-8").splitlines()
    esperado = 1 + sum(len(por_unidade[u]) for u in (B, C, D))
    checar("residual = cabeçalho + B, C, D", len(residual) == esperado, f"{len(residual)} != {esperado}")

    print("\n=== MCP: validar, paridade do schema e gravação estruturada")
    spec = importlib.util.spec_from_file_location("mcp_teste", pasta / "mcp_harness.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    pm = m._planner(pasta)
    saida = m.harness_validar_envelope(str(envelope), raiz=str(raiz))
    checar("harness_validar_envelope lista os 4 erros", "erros (4)" in saida, saida[:300])
    campos = m.EventoMapa.model_fields
    for campo, dominio in (("classe", pm.CLASSES), ("tier", pm.TIERS), ("risco", pm.NIVEIS),
                           ("confianca", pm.CONFIANCAS)):
        checar(f"schema da ferramenta = domínio do planner: {campo}",
               set(typing.get_args(campos[campo].annotation)) == set(dominio))
    try:
        m.EventoMapa(**evento(A, "x", "y", "Pedido.cs:1", risco="bajo"))
        checar("schema recusa 'bajo' antes de chegar ao planner", False)
    except Exception:
        checar("schema recusa 'bajo' antes de chegar ao planner", True)

    # corrige o residual e reaplica: tudo entra, envelope some
    corrigidas = [residual[0]]
    for linha in residual[1:]:
        ev = json.loads(linha.replace('"modelo":"classe":', '"classe":'))
        if ev.get("classe") == "consulta":
            ev["classe"] = "regra"
        if not any(re.search(r"\.\w+:\d+", x) for x in ev["evidencias"]):
            ev["evidencias"] = [next(a for s, _, a in por_unidade[ev["unidade_id"]] if s == ev["simbolo"])]
        if ev["hash"] == "000000000000":
            ev["hash"] = next(h for s, h, _ in por_unidade[D] if s == ev["simbolo"])
        corrigidas.append(json.dumps(ev, ensure_ascii=False))
    envelope.write_text("\n".join(corrigidas) + "\n", encoding="utf-8")
    r = py("planejar_mapeamento.py", "--aplicar-eventos", str(envelope))
    checar("reaplicado sai com 0", r.returncode == 0, r.stdout[-300:] + r.stderr[-300:])
    checar("envelope apagado", not envelope.exists())
    total = len(overlay.read_text(encoding="utf-8").splitlines()) - linhas_overlay
    checar("overlay recebeu as 4 unidades", total == sum(len(por_unidade[u]) for u in (A, B, C, D)), str(total))

    print("\n=== saída em UTF-8 mesmo com o console em cp1252 (B14)")
    for script in ("extrair.py", "planejar_mapeamento.py", "arquitetura.py", "saude.py"):
        r = subprocess.run([sys.executable, str(raiz / ".harness" / script), "--help"], cwd=raiz, capture_output=True,
                           env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
        try:
            r.stdout.decode("utf-8")
            utf8 = True
        except UnicodeDecodeError:
            utf8 = False
        checar(f"{script} imprime UTF-8 sob cp1252 (sem acento quebrado)", r.returncode == 0 and utf8,
               r.stdout[:120].decode("cp1252", "replace"))
    r = py("estrutura_codigo.py", "--regras")
    checar("regras sem acento quebrado", "Ã" not in r.stdout and "�" not in r.stdout, r.stdout[:200])

    gravar = envelope.with_name(envelope.name.replace("-p1.jsonl", "-p9.jsonl"))
    (s0, h0, a0), (s1, h1, _a1) = por_unidade[A][0], por_unidade[A][1]
    saida = m.harness_gravar_eventos(
        str(gravar), "mapear-forte", "claude-sonnet-5",
        [m.EventoMapa(**evento(A, s0, h0, a0)),
         m.EventoMapa(**evento(A, s1, h1, "x", evidencias=["sem âncora"]))],
        raiz=str(raiz))
    checar("gravar_eventos aceita o válido e recusa o fabricado", "gravados: 1 · recusados: 1" in saida, saida[:400])
    conteudo = gravar.read_text(encoding="utf-8").splitlines() if gravar.exists() else []
    checar("envelope criado com cabeçalho agente/modelo",
           len(conteudo) == 2 and json.loads(conteudo[0]).get("agente") == "mapear-forte")
    saida = m.harness_gravar_eventos(str(gravar), "mapear-forte", "claude-sonnet-5",
                                     [m.EventoMapa(**evento(A, s0, h0, a0))], raiz=str(raiz))
    checar("gravar_eventos recusa duplicado", "gravados: 0 · recusados: 1" in saida, saida[:300])
    r = py("planejar_mapeamento.py", "--validar-eventos", str(gravar))
    checar("o que a ferramenta gravou passa na validação", r.returncode == 0, r.stdout[-300:])
    checar("gravar_eventos recusa caminho fora de eventos-*",
           m.harness_gravar_eventos(str(pasta / "anotacoes.md"), "a", "b", [], raiz=str(raiz)).startswith("recusado"))

    print("\n=== escape deliberado com envelope pendente")
    r = py("extrair.py", "--ignorar-envelopes-pendentes")
    checar("extrator com --ignorar-envelopes-pendentes roda", r.returncode == 0, r.stderr[-300:])
    r = py("planejar_mapeamento.py", "--ignorar-envelopes-pendentes")
    checar("planner com --ignorar-envelopes-pendentes roda", r.returncode == 0, r.stderr[-300:])
    gravar.unlink(missing_ok=True)

    print("\n=== avaliar_mapeamento.py")
    gabarito = [{"simbolo": s, "hash": h, "classe": "regra", "tier": "forte"} for s, h, _ in por_unidade[A]]
    gabarito[0]["tier"] = "deterministico"
    (pasta / "gabarito-mapeamento.jsonl").write_text(
        "\n".join(json.dumps(g, ensure_ascii=False) for g in gabarito) + "\n", encoding="utf-8")
    r = py("avaliar_mapeamento.py")
    checar("avaliação roda", r.returncode == 0, r.stderr[-300:])
    checar("mede o modelo que gravou", "claude-sonnet-5 (mapear-forte)" in r.stdout, r.stdout[:400])
    checar("aponta tier acima do gabarito", "deterministico→forte" in r.stdout, r.stdout[-400:])
    r = py("avaliar_mapeamento.py", "--sugerir", "3")
    checar("--sugerir imprime rascunho", r.returncode == 0 and '"nota": "RASCUNHO' in r.stdout, r.stderr[-300:])

    print("\n=== envelope vazio (partição abortada antes do 1º byte) não trava nada")
    vazio = pasta / "eventos-campanha-abortada-onda-1-p2.jsonl"
    vazio.write_bytes(b"")
    r = py("extrair.py")
    checar("extrator roda com envelope vazio", r.returncode == 0, r.stderr[-300:])
    r = py("planejar_mapeamento.py")
    checar("planner roda com envelope vazio", r.returncode == 0, r.stderr[-300:])
    checar("preflight MCP não acusa envelope vazio",
           "envelope pendente" not in asyncio.run(m.harness_preflight(raiz=str(raiz))))
    vazio.write_text('{"schema_version":2}\n', encoding="utf-8")
    r = py("planejar_mapeamento.py")
    checar("com conteúdo, volta a travar", r.returncode == 2, r.stderr[-300:])
    vazio.unlink()

    print("\n=== lock transacional órfão (CL-617, 26/11)")
    trava = pasta / "mapa-semantico.jsonl.lock"
    morto = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
    trava.write_text(f"pid={morto.stdout.strip()} quando=2026-11-26T10:00:00Z\n", encoding="utf-8")
    r = py("extrair.py")
    checar("lock de processo que já terminou é removido e a extração segue",
           r.returncode == 0 and "lock órfão removido" in r.stderr and not trava.exists(), r.stderr[-300:])
    trava.write_text(f"pid={os.getpid()} quando=2026-11-26T10:00:00Z\n", encoding="utf-8")
    r = py("planejar_mapeamento.py")
    checar("lock de processo vivo continua travando, e diz como liberar",
           r.returncode != 0 and "ainda está vivo" in (r.stdout + r.stderr) and trava.exists(), (r.stdout + r.stderr)[-300:])
    trava.unlink()

    print("\n=== fluxo pelo MediatR: base genérica, padrão aprovado e ligação curada")
    r = py("extrair.py", "--fluxo", "POST /api/pedidos")
    checar("handler por base genérica é ligado", "trata-casada (base-generica)" in r.stdout, r.stdout[-600:])
    checar("o roteiro desce até o método que trata", "trata (método)" in r.stdout and "HandleRequest" in r.stdout,
           r.stdout[-600:])
    r = py("extrair.py", "--fluxo", "GET /api/pedidos/relatorio")
    checar("lacuna sem padrão continua aberta", "handler fora do mapa" in r.stdout, r.stdout[-400:])
    r = py("curar_fluxo.py", "--sugerir-padroes")
    checar("sugere o padrão da lacuna repetida", "base TarefaBase · argumento 1 · 3 handler(s)" in r.stdout, r.stdout)
    r = py("curar_fluxo.py", "--padrao-base", "TarefaBase", "--trata-argumento", "1", "--aprovado-por", "agente:x")
    checar("agente não aprova padrão", r.returncode == 2 and "recusado" in r.stdout, r.stdout)
    r = py("curar_fluxo.py", "--padrao-base", "TarefaBase", "--trata-argumento", "1", "--aprovado-por", "Walter")
    checar("humano aprova padrão", r.returncode == 0, r.stdout + r.stderr)
    r = py("extrair.py")
    checar("extração com padrão roda", r.returncode == 0, r.stderr[-300:])
    r = py("extrair.py", "--fluxo", "GET /api/pedidos/relatorio")
    checar("padrão aprovado fecha a lacuna", "trata-casada (padrao)" in r.stdout and "Execute" in r.stdout,
           r.stdout[-600:])

    catalogo = json.loads((pasta / "catalogo.json").read_text(encoding="utf-8"))
    ids = {n["id"] for n in catalogo["nos"]}
    rejeitar = [n for n in catalogo["nos"] if n["id"].startswith("Loja.Aprovacao.AprovacoesController.Rejeitar")]
    checar("[HttpPost] sem template com [Route] no método: a rota é a do método (webhook do CL-617)",
           rejeitar and rejeitar[0].get("kind") == "endpoint" and rejeitar[0].get("rota") == "rejeicoes/{provedorId}",
           str(rejeitar[:1]))
    r = py("extrair.py", "--fluxo", "POST /api/aprovacoes/rejeicoes/{provedorId}")
    checar("e o fluxo acha a rota completa", "Rejeitar" in r.stdout and "não encontr" not in r.stdout.lower(), r.stdout[-400:])
    arestas = catalogo["arestas"]
    checar("MediatR: comando passado por variável local liga ao handler",
           any(a["tipo"] == "trata-casada" and a["de"].startswith("Loja.Aprovacao.AprovacoesController.Aprovar")
               and a["para"].startswith("Loja.Aprovacao.AprovarPedidoCommandHandler") for a in arestas),
           str([a for a in arestas if a["de"].startswith("Loja.Aprovacao.AprovacoesController.Aprovar")][:6]))
    checar("MediatR: HttpClient.SendAsync não vira despacho",
           not any(a["tipo"] == "despacha" and a["para"] == "HttpRequestMessage" for a in arestas))
    checar("evento de domínio liga a entidade ao INotificationHandler, marcado como evento de domínio",
           any(a["tipo"] == "trata-casada" and a["de"].startswith("Loja.Aprovacao.Pedido.Aprovar")
               and a["para"].startswith("Loja.Aprovacao.PedidoAprovadoHandler") and a.get("origem") == "evento-de-dominio"
               for a in arestas), str([a for a in arestas if a["de"].startswith("Loja.Aprovacao.Pedido.Aprovar")][:6]))
    r = py("extrair.py", "--fluxo", "POST /api/aprovacoes")
    checar("fluxo do endpoint chega ao handler do comando", "AprovarPedidoCommandHandler" in r.stdout, r.stdout[-600:])
    checar("armadilha global de HTTP aparece no fluxo do endpoint",
           "Armadilhas no caminho" in r.stdout and "serializacao-global" in r.stdout, r.stdout[-600:])
    armadilhas = {a["tipo"]: a for a in catalogo.get("armadilhas", [])}
    checar("armadilhas detectadas com alvo: filtro de consulta na entidade, SaveChanges no DbContext, retry no cliente",
           armadilhas.get("filtro-de-consulta", {}).get("alvo") == "Pedido"
           and armadilhas.get("savechanges-sobrescrito", {}).get("alvo") == "LojaDbContext"
           and any(a["tipo"] == "resiliencia-http" and a["alvo"] == "IPagamentoClient" for a in catalogo.get("armadilhas", [])),
           str(list(armadilhas.values()))[:600])
    interceptor = next((n for n in catalogo["nos"] if n["id"].startswith("Loja.Infra.AuditoriaInterceptor")), {})
    checar("interceptor do EF é transversal (não só o IInterceptor do Castle)", interceptor.get("transversal") == "interceptor-ef",
           str(interceptor.get("transversal")))
    r = py("extrair.py", "--fluxo", "PedidoRepository.Obter")
    checar("fluxo que lê a entidade mostra o filtro de consulta e o SaveChanges sobrescrito",
           "filtro-de-consulta" in r.stdout and "savechanges-sobrescrito" in r.stdout and "serializacao-global" not in r.stdout,
           r.stdout[-700:])
    r = py("extrair.py", "--fluxo", "CobrancaService.Cobrar")
    checar("fluxo que usa o cliente HTTP mostra o retry", "resiliencia-http" in r.stdout, r.stdout[-600:])
    checar("resiliência em ConfigureHttpClientDefaults vale para todos os clientes HTTP",
           any(a["tipo"] == "resiliencia-http" and a["alvo"] == "todos os clientes HTTP" for a in catalogo.get("armadilhas", [])))
    transversais_md = (pasta / "transversais.md").read_text(encoding="utf-8")
    checar("transversais.md traz o efeito do mecanismo e a seção de armadilhas",
           "efeito do mecanismo:" in transversais_md and "## Armadilhas (" in transversais_md
           and "IgnoreQueryFilters" in transversais_md, transversais_md[-800:])
    relatorio = next(i for i in ids if i.startswith("Loja.Api.PedidosController.Relatorio"))
    frete = next(i for i in ids if i.startswith("Loja.Fretes.FreteService.CalcularFrete"))
    r = py("curar_fluxo.py", "--de", relatorio, "--para", frete, "--tipo", "chama",
           "--evidencia", "sem âncora", "--autor", "agente:teste")
    checar("curadoria exige arquivo:linha", r.returncode == 2 and "arquivo:linha" in r.stdout, r.stdout)
    r = py("curar_fluxo.py", "--de", relatorio, "--para", frete, "--tipo", "chama",
           "--evidencia", "PedidosController.cs:14 calcula o frete por reflexão", "--autor", "agente:teste")
    checar("curadoria com evidência grava", r.returncode == 0, r.stdout + r.stderr)
    r = py("extrair.py", "--fluxo", "GET /api/pedidos/relatorio")
    checar("ligação curada vale na hora, sem reextrair", "chama (curada)" in r.stdout and "CalcularFrete" in r.stdout,
           r.stdout[-600:])
    frete_cs = raiz / "src" / "Loja" / "FreteService.cs"
    frete_cs.write_text(frete_cs.read_text(encoding="utf-8").replace("total * 0.9m", "total * 0.8m"), encoding="utf-8")
    r = py("extrair.py")
    checar("código mudou: extração avisa curada suspeita", "arestas curadas suspeitas: 1" in r.stdout, r.stdout[-400:])
    r = py("curar_fluxo.py", "--listar-suspeitas")
    checar("suspeita listada com o motivo", "mudou desde a curadoria" in r.stdout, r.stdout)
    r = py("extrair.py", "--fluxo", "GET /api/pedidos/relatorio")
    checar("ligação suspeita sai do fluxo", "chama (curada)" not in r.stdout, r.stdout[-400:])
    saida = m.harness_curar_aresta(relatorio, frete, "chama", "sem âncora", "agente:teste", raiz=str(raiz))
    checar("MCP: curadoria recusa sem arquivo:linha", saida.startswith("recusado"), saida)
    saida = m.harness_aprovar_padrao("Outra", 1, "agente:teste", raiz=str(raiz))
    checar("MCP: agente não aprova padrão", saida.startswith("recusado"), saida)

    print("\n=== regras de arquitetura: registro, arquitetura.md (seção 8) e MCP")
    py("planejar_mapeamento.py")
    regra = ["--regra", "utc", "--detector", "hora-local", "--titulo", "Hora em UTC", "--conserto", "use DateTime.UtcNow"]
    r = py("arquitetura.py", *regra)
    checar("regra sem --quem é recusada", r.returncode == 2 and "recusado" in r.stdout, r.stdout[-300:] + r.stderr[-300:])
    r = py("arquitetura.py", *regra[:3], "inventado", *regra[4:], "--quem", "Walter")
    checar("detector fora do catálogo é recusado", r.returncode == 2 and "não existe" in r.stdout, r.stdout[-300:])
    r = py("arquitetura.py", *regra, "--quem", "Walter")
    checar("regra com quem humano grava e regenera arquitetura.md", "regra utc gravada" in r.stdout,
           r.stdout[-400:] + r.stderr[-400:])
    md = (pasta / "arquitetura.md").read_text(encoding="utf-8")
    checar("arquitetura.md traz a regra na seção 8, com o conserto", "## 8. Regras de arquitetura" in md
           and "`utc` — **Hora em UTC**" in md and "conserto: use DateTime.UtcNow" in md, md[-800:])
    saida = m.harness_arquitetura(raiz=str(raiz))
    checar("harness_arquitetura mostra as regras sem pedir a seção", "Hora em UTC" in saida, saida[-400:])
    saida = m.harness_regras_arquitetura(raiz=str(raiz))
    checar("harness_regras_arquitetura lista a regra e o conserto", "utc: Hora em UTC" in saida
           and "conserto: use DateTime.UtcNow" in saida, saida)
    r = py("arquitetura.py", "--contrato", "Service", "--bases", "I{Nome}", "--sealed", "sim")
    checar("contrato sem --quem é recusado", r.returncode == 2 and "recusado" in r.stdout, r.stdout[-300:])
    r = py("arquitetura.py", "--contrato", "Service", "--bases", "I{Nome}", "--sealed", "sim", "--quem", "Walter")
    checar("contrato ratificado vira regra e regenera arquitetura.md",
           "contrato do papel Service gravado como regra contrato-service" in r.stdout, r.stdout[-400:] + r.stderr[-400:])
    md = (pasta / "arquitetura.md").read_text(encoding="utf-8")
    checar("arquitetura.md: contrato na seção 8 e seção 9 de propostas", "`contrato-service` — **Contrato do papel Service**" in md
           and "## 9. Contratos por papel" in md, md[-900:])
    r = py("arquitetura.py", "--regra", "erro-com-campo", "--titulo", "Erro de entrada com campo",
           "--conserto", "toda resposta de erro identifica o campo", "--quem", "Walter")
    checar("regra sem detector nem --cobrada-no-plano é recusada", r.returncode == 2 and "--cobrada-no-plano" in r.stdout,
           r.stdout[-300:])
    r = py("arquitetura.py", "--regra", "erro-com-campo", "--cobrada-no-plano", "--titulo", "Erro de entrada com campo",
           "--conserto", "toda resposta de erro identifica o campo", "--quem", "Walter")
    checar("regra cobrada no plano é gravada e regenera arquitetura.md", "cobrada no plano" in r.stdout and r.returncode == 0,
           r.stdout[-300:] + r.stderr[-300:])
    md = (pasta / "arquitetura.md").read_text(encoding="utf-8")
    checar("arquitetura.md: seção 8 mostra a regra cobrada no plano sem detector",
           "`erro-com-campo` — **Erro de entrada com campo** · **cobrada no plano**" in md, md[-900:])
    checar("harness_regras_arquitetura lista a cobrada no plano", "erro-com-campo" in m.harness_regras_arquitetura(raiz=str(raiz))
           and "cobrada no plano (sem medição)" in m.harness_regras_arquitetura(raiz=str(raiz)))
    r = py("arquitetura.py", "--regras")
    checar("arquitetura.py --regras lista o erro-sem-campo entre os detectores e a regra do plano",
           "erro-sem-campo" in r.stdout and "erro-com-campo: Erro de entrada com campo · cobrada no plano" in r.stdout, r.stdout[-500:])
    saida = m.harness_regras_arquitetura(raiz=str(raiz), inventario=True)
    checar("inventário do contrato lista os *Service fora dele", "## contrato-service" in saida
           and "PedidoService.cs: 1 ocorrência(s)" in saida, saida[-700:])
    relogio = raiz / "src" / "Loja" / "Relogio.cs"
    relogio.write_text("namespace Loja;\n\npublic class Relogio\n{\n    public System.DateTime Agora() => System.DateTime.Now;\n}\n",
                       encoding="utf-8")
    saida = m.harness_regras_arquitetura(raiz=str(raiz), inventario=True)
    checar("harness_regras_arquitetura(inventario) lista quem viola hoje", "src/Loja/Relogio.cs: 1 ocorrência(s)" in saida,
           saida[-500:])
    relogio.unlink()

    print("\n=== exemplar da receita não é quem viola regra ativa (B10)")
    violador = raiz / "src" / "Loja" / "AaaCriarCommandHandler.cs"
    violador.write_text(
        "namespace Loja.Aaa\n{\n    public class AaaCriarCommand : IRequest<bool> { }\n\n"
        "    public class AaaCriarCommandHandler : IRequestHandler<AaaCriarCommand, bool>\n    {\n"
        "        private readonly System.IServiceProvider _sp;\n"
        "        public AaaCriarCommandHandler(System.IServiceProvider sp) { _sp = sp; }\n"
        "        public bool Handle(AaaCriarCommand comando)\n        {\n"
        "            var repo = _sp.GetRequiredService<IAaaRepo>();\n            return repo != null;\n        }\n    }\n}\n",
        encoding="utf-8")
    (raiz / "src" / "Loja" / "ZetaCriarCommandHandler.cs").write_text(
        "namespace Loja.Zeta\n{\n    public class ZetaCriarCommand : IRequest<bool> { }\n\n"
        "    public class ZetaCriarCommandHandler : IRequestHandler<ZetaCriarCommand, bool>\n    {\n"
        "        private readonly IAaaRepo _repo;\n"
        "        public ZetaCriarCommandHandler(IAaaRepo repo) { _repo = repo; }\n"
        "        public bool Handle(ZetaCriarCommand comando) { return _repo != null; }\n    }\n}\n", encoding="utf-8")
    py("extrair.py")
    py("planejar_mapeamento.py")
    py("arquitetura.py")
    exemplar = lambda: re.search(r"### handler-comando.*?- exemplar: `([^`]+)`(.*?)\n", (pasta / "arquitetura.md").read_text(encoding="utf-8"), re.S)
    checar("sem regra de service-locator, o primeiro por ordem é o exemplar", exemplar() and exemplar().group(1) == "AaaCriarCommandHandler",
           str(exemplar() and exemplar().group(1)))
    r = py("arquitetura.py", "--regra", "sl", "--detector", "service-locator", "--titulo", "Sem service locator",
           "--conserto", "injete a interface no construtor", "--quem", "Walter")
    atual = exemplar()
    checar("com a regra ativa, o handler que usa GetRequiredService deixa de ser o exemplar",
           atual and atual.group(1) != "AaaCriarCommandHandler" and "descartado(s) por violar regra" in atual.group(2),
           str(atual and atual.groups()) + r.stdout[-300:])
    saida = m.harness_receita("handler-comando", raiz=str(raiz))
    checar("harness_receita devolve o exemplar que cumpre a regra", "AaaCriarCommandHandler" not in saida.split("- pasta")[0],
           saida[:500])
    violador.unlink()
    (raiz / "src" / "Loja" / "ZetaCriarCommandHandler.cs").unlink()

    print("\n=== receitas para os papéis sem porta (CL-617): enumeração, mapeador e função pura")
    papeis = raiz / "src" / "Loja" / "Papeis.cs"
    papeis.write_text(
        "namespace Loja.Papeis\n{\n    public enum SituacaoPedido { Aberto, Pago }\n\n"
        "    public class PedidoMapper\n    {\n        public string Mapear(int id) => id.ToString();\n    }\n\n"
        "    public static class Arredondamento\n    {\n        public static decimal DuasCasas(decimal v) => decimal.Round(v, 2);\n    }\n\n"
        "    public static class DependencyInjection\n    {\n        public static int AddLoja(this int s) => s;\n    }\n}\n",
        encoding="utf-8")
    py("extrair.py")
    py("planejar_mapeamento.py")
    py("arquitetura.py")
    receitas = {papel: m.harness_receita(papel, raiz=str(raiz)) for papel in ("enum", "mapper", "funcao-pura")}
    checar("harness_receita tem receita para enum, mapper e funcao-pura",
           "SituacaoPedido" in receitas["enum"] and "PedidoMapper" in receitas["mapper"]
           and "Arredondamento" in receitas["funcao-pura"], str({k: v[:120] for k, v in receitas.items()}))
    checar("classe estática de registro não vira função pura", "DependencyInjection" not in receitas["funcao-pura"],
           receitas["funcao-pura"][:300])
    papeis.unlink()
    py("extrair.py")
    py("planejar_mapeamento.py")
    py("arquitetura.py")

    print("\n=== catálogo de índices (snapshot, .sql, DbSets) e harness_indices")
    catalogo = json.loads((pasta / "catalogo.json").read_text(encoding="utf-8"))
    indices = catalogo.get("indices") or {}
    checar("extrator monta DbSets e índices: Pedido pelo snapshot, Fatura pelo .sql",
           catalogo.get("dbsets", {}).get("Faturas") == "Fatura" and indices.get("Pedido", {}).get("fontes") == ["snapshot"]
           and [i["colunas"] for i in indices.get("Fatura", {}).get("indices", [])] == [["Numero"]], str(indices)[:400])
    saida = m.harness_indices("Pedido", raiz=str(raiz))
    checar("harness_indices mostra chave, índices e colunas que abrem índice", "chave: Id" in saida and "ClienteId" in saida
           and "fontes: snapshot" in saida, saida)
    saida = m.harness_indices("Cupom", raiz=str(raiz))
    checar("entidade sem informação: manda perguntar ao humano e traz o SQL que lista os índices",
           "DESCONHECIDOS" in saida and "pergunte ao humano" in saida and "sys.indexes" in saida and "pg_indexes" in saida, saida[:300])
    saida = m.harness_indices(raiz=str(raiz))
    checar("resumo aponta as entidades com DbSet sem nenhuma informação", "sem nenhuma informação de índice" in saida
           and "Cupom" in saida, saida)
    (pasta / "indices-informados.json").write_text(json.dumps({"Cupom": {"tabela": "Cupons", "chave": ["Codigo"],
                                                                        "indices": [{"colunas": ["Validade"]}],
                                                                        "fonte": "Walter 2026-12-06"}}), encoding="utf-8")
    saida = m.harness_indices("Cupom", raiz=str(raiz))
    checar("o que o humano informou passa a ser conhecido", "chave: Codigo" in saida and "informado" in saida, saida)
    (pasta / "indices-informados.json").unlink()

    print("\n=== regras recomendadas: o instalador registra em nome de quem instala, regime não piora")
    r = py("arquitetura.py", "--regras-recomendadas")
    checar("regras recomendadas sem --quem são recusadas", r.returncode == 2 and "recusado" in r.stdout,
           r.stdout[-300:] + r.stderr[-300:])
    r = py("arquitetura.py", "--regras-recomendadas", "--quem", "agente:claude")
    checar("regras recomendadas em nome de agente são recusadas", r.returncode == 2 and "recusado" in r.stdout,
           r.stdout[-300:])
    r = py("arquitetura.py", "--regras-recomendadas", "--quem", "Walter")
    recomendadas = json.loads((NUCLEO / "regras-recomendadas.json").read_text(encoding="utf-8"))["regras"]
    checar(f"as {len(recomendadas)} recomendadas registradas em regime não piora e arquitetura.md regenerado",
           r.returncode == 0 and r.stdout.count("registrada (") == len(recomendadas)
           and r.stdout.count("regime nao-piora") == len(recomendadas) and "arquitetura.md:" in r.stdout,
           r.stdout[-700:] + r.stderr[-300:])
    md = (pasta / "arquitetura.md").read_text(encoding="utf-8")
    checar("arquitetura.md: seção 8 mostra o regime não piora", "`sem-sql-concatenado` — **SQL nunca montado com valor**" in md
           and "regime **não piora**" in md, md[-900:])
    r = py("arquitetura.py", "--desativar-regra", "sem-fire-and-forget", "--quem", "Walter")
    r = py("arquitetura.py", "--regras-recomendadas", "--quem", "Ana")
    checar("aplicar de novo não sobrescreve nada (a desativada continua desativada)",
           r.returncode == 0 and not any("registrada (" in linha and "já registrada" not in linha
                                         for linha in r.stdout.splitlines())
           and r.stdout.count("mantida como está") == len(recomendadas)
           and "sem-fire-and-forget: já registrada (desativada)" in r.stdout, r.stdout[-700:])
    decisoes = json.loads((pasta / "decisoes-arquitetura.json").read_text(encoding="utf-8"))["regras"]
    checar("quem fica sendo quem decidiu primeiro, com a origem recomendada",
           decisoes["sem-sql-concatenado"]["quem"] == "Walter" and decisoes["sem-sql-concatenado"]["origem"] == "recomendada"
           and decisoes["sem-fire-and-forget"]["ativa"] is False, str(decisoes.get("sem-sql-concatenado")))
    r = py("arquitetura.py", "--regra", "sem-region", "--detector", "region", "--nao-piora", "--titulo", "Sem #region",
           "--conserto", "divida a classe", "--quem", "Walter")
    checar("--regra --nao-piora grava o regime", r.returncode == 0 and "regime nao-piora" in r.stdout, r.stdout[-300:])
    r = py("arquitetura.py", "--regra", "x-plano", "--cobrada-no-plano", "--nao-piora", "--titulo", "t", "--conserto", "c",
           "--quem", "Walter")
    checar("--nao-piora em regra do plano é recusado", r.returncode == 2 and "--nao-piora" in r.stdout, r.stdout[-300:])
    r = py("arquitetura.py", "--regras")
    checar("--regras mostra o regime de cada regra", "sem-region: Sem #region · detector region · escopo **/*.cs · "
           "regime nao-piora" in r.stdout and "utc: Hora em UTC · detector hora-local · escopo **/*.cs · regime reforma"
           in r.stdout, r.stdout[:900])
    for id_regra in [x["id"] for x in recomendadas] + ["sem-region"]:
        py("arquitetura.py", "--desativar-regra", id_regra, "--quem", "Walter")

    print("\n=== power: servidor fora do repo descobre a raiz pela pasta aberta")
    resultados = asyncio.run(sessao_power(pasta / "mcp_harness.py", raiz))
    checar("sem raiz, a busca ensina o caminho em vez de mandar ler à mão",
           "harness_preflight sem argumentos" in resultados["antes"], resultados["antes"][:300])
    checar("preflight sem argumentos descobre o repo", "descoberta pelo workspace" in resultados["preflight"],
           resultados["preflight"][:300])
    checar("depois disso as ferramentas funcionam sem raiz", "acertos" in resultados["depois"], resultados["depois"][:300])

    print(f"\nfalhas: {falhas}")
    return 1 if falhas else 0


async def sessao_power(servidor: Path, raiz: Path) -> dict:
    """Simula o power do Kiro: servidor rodando na pasta do power, cliente informando a pasta aberta."""
    import warnings
    from mcp import ClientSession, StdioServerParameters, types
    from mcp.client.stdio import stdio_client
    fora = Path(tempfile.mkdtemp(prefix="power-"))
    shutil.copy2(servidor, fora / "mcp_harness.py")

    async def raizes(_contexto):
        return types.ListRootsResult(roots=[types.Root(uri=raiz.resolve().as_uri(), name="repo")])

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            parametros = StdioServerParameters(command=sys.executable, args=[str(fora / "mcp_harness.py")],
                                               cwd=str(fora), env={**os.environ, "HARNESS_HOME": str(fora)})
            async with stdio_client(parametros) as (leitura, escrita):
                async with ClientSession(leitura, escrita, list_roots_callback=raizes) as sessao:
                    await sessao.initialize()
                    antes = await sessao.call_tool("harness_buscar", {"termos": "pedido"})
                    preflight = await sessao.call_tool("harness_preflight", {})
                    depois = await sessao.call_tool("harness_buscar", {"termos": "pedido", "limite": 2})
        return {"antes": antes.content[0].text, "preflight": preflight.content[0].text, "depois": depois.content[0].text}
    finally:
        shutil.rmtree(fora, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
