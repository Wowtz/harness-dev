#!/usr/bin/env python3
"""Testa as ferramentas novas do mcp_harness.py sem precisar do pacote mcp.

Injeta um stub de MCPServer, monta dois repositorios-fixture (local e remoto)
com catalogo, topologia e repos.txt, e chama as funcoes de verdade.

Uso:  python testar_mcp.py            (a partir da pasta do pacote)
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import types
from pathlib import Path

AQUI = Path(__file__).resolve().parent
ALVO = AQUI.parent / "harness-core" / "mcp_harness.py"


def carregar_com_stub(kiro_home: Path):
    """Importa o servidor com um MCPServer falso: @srv.tool() vira identidade."""
    class ServidorFalso:
        def __init__(self, *a, **k):
            pass

        def tool(self, *a, **k):
            return lambda fn: fn

    modulo_mcp = types.ModuleType("mcp")
    servidor = types.ModuleType("mcp.server")
    fastmcp = types.ModuleType("mcp.server.fastmcp")
    fastmcp.FastMCP = ServidorFalso
    servidor.fastmcp = fastmcp
    modulo_mcp.server = servidor
    sys.modules.update({"mcp": modulo_mcp, "mcp.server": servidor, "mcp.server.fastmcp": fastmcp})
    os.environ.pop("HARNESS_HOME", None)  # a da máquina de quem roda a suíte venceria a pasta do teste
    os.environ["KIRO_HOME"] = str(kiro_home)
    spec = importlib.util.spec_from_file_location("mcp_harness_teste", ALVO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def catalogo(nome: str) -> dict:
    return {
        "geracao": {"id": f"ger-{nome}-0123456789abcdef", "head": "abc1234", "dirty": False},
        "nos": [
            {
                "id": f"{nome}.Pedidos.PedidoHandler.Handle",
                "kind": "handler",
                "arquivo": "src/PedidoHandler.cs",
                "linha": 42,
                "hash": "h1",
                "literais": ["pedidos.criado"],
                "transversal": "",
            }
        ],
        "arestas": [
            {"de": f"{nome}.Api.PedidoController.Post", "para": f"{nome}.Pedidos.PedidoHandler.Handle", "tipo": "chamada"},
            {"de": f"{nome}.Pedidos.PedidoHandler.Handle", "para": "pedidos.criado", "tipo": "publica-em"},
        ],
        "clones": [],
    }


def montar(tmp: Path) -> tuple[Path, Path, Path]:
    local, remoto, kiro = tmp / "repo-local", tmp / "repo-remoto", tmp / "kiro"
    for repo, nome in ((local, "local"), (remoto, "remoto")):
        (repo / ".harness").mkdir(parents=True)
        (repo / ".harness" / "catalogo.json").write_text(json.dumps(catalogo(nome)), encoding="utf-8")
        (repo / ".harness" / "anotacoes.md").write_text(
            f"- `{nome}.Pedidos.PedidoHandler.Handle` — cria o pedido e publica o evento\n", encoding="utf-8"
        )
        (repo / ".harness" / "regras.md").write_text(
            f"## `{nome}.Pedidos.PedidoHandler.Handle`\nvalor acima de 10.000 exige aprovação manual\n", encoding="utf-8"
        )
        (repo / ".harness" / "fluxos-e2e.md").write_text("", encoding="utf-8")
        (repo / ".harness" / "saude.json").write_text(
            json.dumps({"simbolos": {f"{nome}.Pedidos.PedidoHandler.Handle": {"complexidade": 14}}}), encoding="utf-8"
        )
    (local / ".harness" / "topologia-repos.md").write_text(
        "# topologia\n- `pedidos.criado`: repo-local publica-em → repo-remoto consome-de\n"
        "- `POST /api/pagamentos`: repo-local http → repo-remoto\n",
        encoding="utf-8",
    )
    # harness_onda/harness_particao carregam o planner do .harness/ do repo
    # alvo, de proposito: e assim que o handoff e renderizado pelo planner da
    # mesma geracao que o publicou. Sem esta copia o fixture so exercitaria o
    # caminho "pipeline ausente".
    import shutil
    shutil.copy2(AQUI.parent / "harness-core" / "planejar_mapeamento.py", local / ".harness")
    (kiro / "harness").mkdir(parents=True)
    (kiro / "harness" / "repos.txt").write_text(f"{local}\n{remoto}\n", encoding="utf-8")
    return local, remoto, kiro


def main() -> int:
    falhas = 0

    def checar(descricao: str, condicao: bool, detalhe: str = "") -> None:
        nonlocal falhas
        falhas += not condicao
        print(f"  [{'ok ' if condicao else 'FALHA'}] {descricao}" + (f"  → {detalhe}" if detalhe and not condicao else ""))

    with tempfile.TemporaryDirectory() as tmp:
        local, remoto, kiro = montar(Path(tmp))
        m = carregar_com_stub(kiro)

        print("\n=== harness_no: formato")
        detalhado = m.harness_no("Handle", raiz=str(local))
        conciso = m.harness_no("Handle", raiz=str(local), formato="conciso")
        checar("detalhado traz a identidade", "PedidoHandler.Handle" in detalhado)
        checar("conciso é menor que detalhado", len(conciso) < len(detalhado))
        checar("conciso preserva a anotação", "anotação:" in conciso)
        checar("conciso avisa o que omitiu", "linhas omitidas" in conciso)

        print("\n=== harness_impacto_federado")
        saida = m.harness_impacto_federado("pedidos.criado", raiz=str(local))
        checar("acha o outro lado pelo nome do repo", "repo-remoto" in saida)
        checar("declara a geração de cada repo", saida.count("geração") >= 2)
        checar("mostra a linha da topologia", "publica-em" in saida)
        checar("pede o símbolo quando não recebe", "sem `simbolo`" in saida)

        ausente = m.harness_impacto_federado("nao-existe", raiz=str(local))
        checar("chave ausente não vira ausência", "afirma presença, nunca ausência" in ausente)

        sem_topologia = m.harness_impacto_federado("x", raiz=str(remoto))
        checar("sem topologia, ensina o comando", "--federar" in sem_topologia)

        print("\n=== frescura do par topológico")
        os.utime(local / ".harness" / "catalogo.json", None)
        velho = m.harness_impacto_federado("pedidos.criado", raiz=str(local))
        checar("catálogo mais novo que a topologia dispara aviso", "PAR TOPOLÓGICO VELHO" in velho)

        print("\n=== campanha (harness_onda / harness_particao)")
        checar("harness_onda registrada", callable(getattr(m, "harness_onda", None)))
        checar("harness_particao registrada", callable(getattr(m, "harness_particao", None)))

        sem_campanha = m.harness_onda(raiz=str(local))
        checar("sem campanha, ensina o comando que publica",
               "campanha-atual.jsonl" in sem_campanha and "planejar_mapeamento" in sem_campanha)
        checar("erro volta pelo guard, não derruba o servidor", sem_campanha.startswith("erro ("))

        sem_pipeline = m.harness_onda(raiz=str(remoto))
        checar("repo sem pipeline diz isso, não 'sem campanha'",
               "pipeline não foi instalado" in sem_pipeline)

        # Invariante: recorte NUNCA passa por `cortar`. Truncar removeria símbolos
        # do fim da partição em silêncio, e o analista devolveria um envelope
        # incompleto que o planner aceita — os cortados ficariam como lidos e
        # ausentes para sempre. Este teste existe para impedir que alguém
        # "padronize" a ferramenta acrescentando o cortar das demais.
        import inspect
        fonte = inspect.getsource(m.harness_particao)
        checar("harness_particao não trunca o recorte", "cortar(" not in fonte)

        print("\n=== cortar (já existia, verificando que segue anunciando)")
        cortado = m.cortar("x" * (m.MAX + 500))
        checar("truncamento se anuncia", "cortado:" in cortado and "refine" in cortado)

        print("\n=== segurança: pedido do mês e consulta pela base local")
        import asyncio
        import shutil
        from datetime import date
        estado = kiro / "harness" / "seguranca" / "estado.json"
        seguro = Path(tmp) / "repo-seguro"
        shutil.copytree(ALVO.parent, seguro / ".harness", ignore=shutil.ignore_patterns("__pycache__"))
        (seguro / ".harness" / "catalogo.json").write_text(json.dumps(catalogo("seguro")), encoding="utf-8")
        pedido = asyncio.run(m.harness_preflight(raiz=str(seguro)))
        checar("base nunca baixada: o preflight pede a atualização, com o comando", "ATUALIZAR LISTA DE FRAGILIDADES DE CÓDIGO E CVEs" in pedido and "seguranca.py --atualizar" in pedido)
        estado.parent.mkdir(parents=True)
        estado.write_text(json.dumps({"atualizado_em": date.today().isoformat()}), encoding="utf-8")
        checar("base do mês: o preflight não pede", "ATUALIZAR LISTA" not in asyncio.run(m.harness_preflight(raiz=str(seguro))))
        inteiro = (seguro / ".harness" / "base_seguranca.py").read_text(encoding="utf-8")
        (seguro / ".harness" / "base_seguranca.py").write_text("def pendencia(:\n", encoding="utf-8")
        checar("módulo com defeito: o preflight sai inteiro e diz que não conferiu", "situação não conferida (SyntaxError" in asyncio.run(m.harness_preflight(raiz=str(seguro))))
        (seguro / ".harness" / "base_seguranca.py").write_text(inteiro, encoding="utf-8")
        modulo = seguro / ".harness" / "seguranca.py"
        guardado = modulo.read_text(encoding="utf-8")
        checar("sem falha explorada em uso, o preflight não fala dela", "exploradas" not in asyncio.run(m.harness_preflight(raiz=str(seguro))).lower())
        modulo.write_text("def aviso_do_dia(raiz):\n    return f'FALHA EXPLORADA EM ATAQUES REAIS: CVE-2099-0400 em {raiz.name}'\n", encoding="utf-8")
        linhas = asyncio.run(m.harness_preflight(raiz=str(seguro))).splitlines()
        checar("falha explorada no meio do mês: vem antes do resto do preflight, com a ordem de contar",
               linhas[1] == "- FALHA EXPLORADA EM ATAQUES REAIS: CVE-2099-0400 em repo-seguro" and "Conte isto ao humano" in linhas[2], str(linhas[:4]))
        modulo.write_text("raise SystemExit('faltam parsers base')\n", encoding="utf-8")
        checar("máquina sem os parsers: o preflight sai inteiro e diz o que falta", "falhas exploradas: não conferidas (SystemExit: faltam parsers base)" in asyncio.run(m.harness_preflight(raiz=str(seguro))))
        modulo.write_text(guardado, encoding="utf-8")
        checar("tema em palavras devolve regra, conserto e exemplo", all(x in m.harness_seguranca("upload", raiz=str(seguro)) for x in ("upload-sem-controle", "Conserto:", "harness_exemplo arquivo-seguro")))
        checar("regra pelo nome", "CWE-1336" in m.harness_seguranca("template-de-entrada", raiz=str(seguro)))
        checar("sem assunto: situação da base e a lista de regras", all(x in m.harness_seguranca(raiz=str(seguro)) for x in ("situação: em dia", "Regras: ", "sql-concatenado")))
        checar("pacote sem base baixada: ensina o comando em vez de dizer que não há falha", "--atualizar" in m.harness_seguranca("NuGet/Newtonsoft.Json@12.0.1", raiz=str(seguro)))
        for apelido, secao in (("ssti", "template-seguro"), ("webhook", "webhook-assinado"), ("idor", "autorizacao"), ("ssrf", "http-de-saida"), ("senha", "criptografia")):
            checar(f"harness_exemplo {apelido} → {secao}", f"## {secao}" in m.harness_exemplo(apelido, raiz=str(seguro)))

        print("\n=== raiz fixada por outro agente (B4)")
        import asyncio
        antes = os.getcwd()
        os.chdir(local)
        try:
            limpo = asyncio.run(m.harness_preflight())
            checar("sem raiz fixada, preflight não avisa nada de divergência", "ATENÇÃO: a raiz fixada" not in limpo)
            fixou = m.harness_usar(str(remoto))
            checar("harness_usar de outro repo avisa que vale para todos os agentes",
                   "TODOS os agentes" in fixou and str(local.resolve()) in fixou)
            divergente = asyncio.run(m.harness_preflight())
            checar("preflight sem raiz avisa quando a raiz fixada difere da pasta de trabalho",
                   divergente.startswith("ATENÇÃO: a raiz fixada") and str(remoto.resolve()) in divergente
                   and str(local.resolve()) in divergente)
            explicito = asyncio.run(m.harness_preflight(raiz=str(local)))
            checar("com raiz explícita não há aviso", "ATENÇÃO: a raiz fixada" not in explicito)
            m.harness_usar(str(local))
            checar("fixar de volta a pasta de trabalho some com o aviso",
                   "ATENÇÃO: a raiz fixada" not in asyncio.run(m.harness_preflight()))
        finally:
            os.chdir(antes)
            m._SESSAO["raiz"] = None

        print("\n=== harness_exemplo: few-shot por papel, pelo papel, apelido ou nome de tipo")
        import shutil
        shutil.copy2(AQUI.parent / "harness-core" / "exemplos-padrao.md", local / ".harness")
        indice = m.harness_exemplo(raiz=str(local))
        checar("sem papel devolve o índice", "Papéis:" in indice and "```" not in indice)
        for pedido, papel in (("worker", "worker"), ("IWorker", "worker"), ("IProducer", "producer"),
                              ("BackgroundService", "worker"), ("Quartz", "job"), ("consumer", "consumer"),
                              ("CancelarPedidoCommandHandler", "handler-comando"), ("ObjetoDeValor", "objeto-de-valor"),
                              ("IUnitOfWork", "unidade-de-trabalho"), ("AprovarPedidoCommand", "command"),
                              ("outbox", "outbox-e-inbox"), ("CancellationToken", "cancelamento"), ("n+1", "teste-contagem-consultas"),
                              ("FromSql", "consulta-sql-bruta"), ("ProblemDetails", "resultado"),
                              ("RowVersion", "concorrencia-otimista"), ("concorrência", "concorrencia-otimista"),
                              ("DbUpdateConcurrencyException", "concorrencia-otimista"), ("paginação", "paginacao-por-chave"),
                              ("keyset", "paginacao-por-chave"), ("saga", "gerenciador-de-processo"),
                              ("FaturamentoProcessManager", "gerenciador-de-processo"), ("supervisor", "gerenciador-de-processo"),
                              ("202", "requisicao-assincrona"), ("polling", "requisicao-assincrona"),
                              ("requisição assíncrona", "requisicao-assincrona"), ("upsert", "escrita-atomica"),
                              ("on conflict", "escrita-atomica"), ("SKIP LOCKED", "escrita-atomica"),
                              ("race condition", "escrita-atomica"), ("ExecuteUpdate", "escrita-atomica"),
                              ("bulk", "consulta-sql-bruta"), ("pipeline", "pipeline"), ("PipelineBehavior", "behavior"),
                              ("UseRouting", "pipeline"), ("X-Forwarded-For", "pipeline"), ("rate limit", "limite-de-taxa"),
                              ("RateLimiter", "limite-de-taxa"), ("429", "limite-de-taxa"), ("throttling", "limite-de-taxa"),
                              ("timeout", "tempo-limite"), ("RequestTimeout", "tempo-limite"), ("output cache", "cache-de-saida"),
                              ("OutputCache", "cache-de-saida"), ("HybridCache", "cache-de-dados"), ("Redis", "cache-de-dados"),
                              ("cache", "cache-de-dados"), ("OpenTelemetry", "observabilidade"), ("otel", "observabilidade"),
                              ("métricas", "observabilidade"), ("traços", "observabilidade"), ("ActivitySource", "observabilidade"),
                              ("LoggerMessage", "observabilidade"), ("Native AOT", "api-aot"), ("PublishAot", "api-aot"),
                              ("trimming", "api-aot"), ("JsonSerializerContext", "api-aot"),
                              ("webhook", "webhook-assinado"), ("callback", "webhook-assinado"), ("Pix", "webhook-pix"), ("mTLS", "webhook-pix"),
                              ("certificado", "webhook-pix"), ("PSP", "webhook-pix"), ("conciliação", "caixa-de-avisos"), ("DLQ", "caixa-de-avisos"),
                              ("dead letter", "caixa-de-avisos"), ("CSV", "exportar-planilha"), ("Excel", "exportar-planilha"), ("CsvHelper", "exportar-planilha"),
                              ("NuGet", "pacotes"), (".npmrc", "pacotes"), ("nuget.config", "pacotes"), ("pacote", "pacotes"), ("log forjado", "observabilidade")):
            saida = m.harness_exemplo(pedido, raiz=str(local))
            checar(f"{pedido} → seção {papel}", saida.startswith(f"## {papel}") and saida.count("\n## ") == 0)
        cortadas = [papel for papel, texto in m._secoes_exemplos((local / ".harness" / "exemplos-padrao.md").read_text(encoding="utf-8")).items()
                    if texto.strip() not in m.harness_exemplo(papel, raiz=str(local))]
        checar("toda seção chega inteira, com o \"Não faça\" do fim", not cortadas, str(cortadas))
        checar("papel desconhecido lista os papéis", "Papéis:" in m.harness_exemplo("xyz", raiz=str(local)))
        secoes = m._secoes_exemplos((local / ".harness" / "exemplos-padrao.md").read_text(encoding="utf-8"))
        familia = {"marcadores", "command", "query", "handler-comando", "handler-query", "handler-evento", "evento-de-dominio",
                   "evento-de-integracao", "producer", "consumer", "worker", "job", "repositorio", "unidade-de-trabalho",
                   "entidade", "objeto-de-valor", "validator", "behavior", "cliente-http", "options", "teste-unitario",
                   "gerenciador-de-processo", "requisicao-assincrona", "escrita-atomica", "pipeline", "limite-de-taxa",
                   "tempo-limite", "cache-de-saida", "cache-de-dados", "observabilidade", "api-aot",
                   "webhook-assinado", "webhook-pix", "caixa-de-avisos", "exportar-planilha", "pacotes"}
        checar("a família inteira de papéis tem exemplo", familia <= set(secoes))
        checar("todo exemplo de C# diz o que não fazer",
               all("Não faça" in s for s in secoes.values()))

        print("\n=== harness_receita com nome: esqueleto do novo tipo a partir do exemplar")
        (local / "src" / "Pedidos" / "CriarPedido").mkdir(parents=True)
        (local / "src" / "Pedidos" / "CriarPedido" / "CriarPedidoCommandHandler.cs").write_text(
            "namespace Loja.Pedidos.CriarPedido;\n\npublic class CriarPedidoCommandHandler : IRequestHandler<CriarPedidoCommand, Guid>\n"
            "{\n    public CriarPedidoCommandHandler(IPedidoRepository pedidos, IOrderingContext contexto) { }\n}\n", encoding="utf-8")
        (local / ".harness" / "arquitetura.md").write_text(
            "# arquitetura\n\n## 5. Receitas por papel\n\n### handler-comando (3 no repo)\n"
            "- exemplar: `CriarPedidoCommandHandler` · id `Loja.Pedidos.CriarPedido.CriarPedidoCommandHandler` — "
            "src/Pedidos/CriarPedido/CriarPedidoCommandHandler.cs:3 · heurística\n"
            "- pasta: `src/Pedidos/CriarPedido/` (1) · sufixo: `Handler` (3) · namespace: `Loja.Pedidos.CriarPedido`\n"
            "- esqueleto (assinaturas do exemplar):\n  ```\n"
            "  public class CriarPedidoCommandHandler : IRequestHandler<CriarPedidoCommand, Guid>\n"
            "  public CriarPedidoCommandHandler(IPedidoRepository pedidos, IOrderingContext contexto)\n  ```\n\n"
            "## 6. Quando não existe\n- nada\n\n## 7. Perguntas\n", encoding="utf-8")
        (local / ".harness" / "decisoes-arquitetura.json").write_text(json.dumps({"regras": {"contrato-commandhandler": {
            "id": "contrato-commandhandler", "detector": "contrato-papel", "sufixos": ["CommandHandler"],
            "bases": ["IRequestHandler<,>"], "sealed": True, "quem": "Walter", "data": "2026-10-23", "ativa": True}}}), encoding="utf-8")
        receita = m.harness_receita("criar", raiz=str(local), nome="CancelarPedido")
        checar("sem nome, a receita fica como era", "## Esqueleto" not in m.harness_receita("criar", raiz=str(local)))
        checar("arquivo com o radical trocado e o nome do tipo",
               "`src/Pedidos/CancelarPedido/CancelarPedidoCommandHandler.cs`" in receita)
        checar("namespace lido do arquivo do exemplar, radical trocado", "`Loja.Pedidos.CancelarPedido`" in receita)
        checar("assinatura com o nome novo e o sealed do contrato",
               "public sealed class CancelarPedidoCommandHandler : IRequestHandler<CancelarPedidoCommand, Guid>" in receita)
        checar("radical só troca como palavra inteira do identificador", "IPedidoRepository" in receita and "IOrderingContext" in receita)
        checar("contrato ratificado citado com quem decidiu", "contrato-commandhandler" in receita and "Walter" in receita)
        checar("aponta o exemplo do papel", "harness_exemplo `handler-comando`" in receita)
        checar("nome com sufixo dá o mesmo tipo",
               "CancelarPedidoCommandHandler.cs" in m.harness_receita("criar", raiz=str(local), nome="CancelarPedidoCommandHandler"))
        cat = json.loads((local / ".harness" / "catalogo.json").read_text(encoding="utf-8"))
        cat["nos"].append({"id": "local.Pedidos.CriarPedido.CriarPedidoCommandHandler", "kind": "handler",
                           "arquivo": "src/Pedidos/CriarPedido/CriarPedidoCommandHandler.cs", "linha": 3, "hash": "h2"})
        (local / ".harness" / "catalogo.json").write_text(json.dumps(cat), encoding="utf-8")
        repetido = m.harness_receita("criar", raiz=str(local), nome="CriarPedido")
        checar("nome que já está no catálogo vira aviso de reuso", "já existe" in repetido)
        sem_receita = m.harness_receita("worker", raiz=str(local))
        checar("papel sem receita aponta o exemplo, com o sim do humano", "harness_exemplo" in sem_receita and "humano" in sem_receita)

        print("\n=== harness_trabalhos: árvore do /reuso-granular e leitura por seção")
        trabalhos = local / ".harness" / "trabalhos"
        trabalhos.mkdir(parents=True, exist_ok=True)
        front = Path(tempfile.mkdtemp(prefix="mcp-front-"))
        (front / ".harness" / "trabalhos").mkdir(parents=True)
        (front / ".harness" / "trabalhos" / "cl--front.md").write_text(
            "---\nveredito: pendente\npapel: parte\npai: cl\n---\n# cl--front\ndecisão: aberta — rota\n", encoding="utf-8")
        (trabalhos / "cl.md").write_text("---\nveredito: particionado\npapel: raiz\nfilhos: [cl--back, cl--front, cl--sumida]\n"
                                         f"repositorios: [{front}]\n---\n"
                                         "# cl\n## Partição\n- `src/A.cs` → cl--back\n## Integração\n- onda 0\n",
                                         encoding="utf-8")
        (trabalhos / "cl--back.md").write_text("---\nveredito: na-fila\npapel: parte\npai: cl\nonda: 0\nordem: 1\n---\n"
                                               "# cl--back\n## Arquivos autorizados\n- `src/A.cs`\n", encoding="utf-8")
        (trabalhos / "solto.md").write_text("veredito: aprovado\n# solto\n", encoding="utf-8")
        legado = m.harness_trabalhos(raiz=str(local))
        checar("sem o módulo da árvore no núcleo instalado, a lista fica como era",
               "- cl · veredito: particionado" in legado and "  - " not in legado)
        shutil.copy2(AQUI.parent / "harness-core" / "arvore_trabalhos.py", local / ".harness")
        lista = m.harness_trabalhos(raiz=str(local))
        checar("raiz com as partes aninhadas, onda e ordem",
               "- cl · veredito: particionado · raiz de 3 parte(s)" in lista
               and "  - cl--back · veredito: na-fila · onda 0 · ordem 1 · sem sessão" in lista)
        checar("parte de outro repositório com veredito, repositório e decisão aberta",
               f"  - cl--front · veredito: pendente · em {front.name} · sem sessão · 1 decisão(ões) aberta(s)" in lista)
        checar("parte que não se acha diz onde listar o repositório", "cl--sumida · não encontrada" in lista)
        checar("trabalho fora da árvore segue na lista", "- solto · veredito: aprovado" in lista)
        secao = m.harness_trabalhos("cl", raiz=str(local), secao="particao")
        checar("secao devolve só a seção, sem acento nem caixa", secao.startswith("## Partição") and "Integração" not in secao)
        checar("seção inexistente lista os títulos", "## Integração" in m.harness_trabalhos("cl", raiz=str(local), secao="xyz"))
        (trabalhos / "longo.md").write_text("# longo\n## Um\n" + "x" * 8000 + "\n## Dois\nfim\n", encoding="utf-8")
        longo = m.harness_trabalhos("longo", raiz=str(local))
        checar("trabalho cortado lista os títulos para ler o resto por seção", "cortado" in longo and "## Dois" in longo.split("Títulos")[-1])
        shutil.rmtree(front, ignore_errors=True)

        print("\n=== anotações e teto do lote, pelo SDK real (o que o cliente recebe no tools/list)")
        real = anotacoes_reais()
        if real is None:
            print("  (pacote mcp ausente neste Python: anotações não verificadas)")
        else:
            escritoras = {"harness_gravar_eventos", "harness_curar_aresta", "harness_aprovar_padrao"}
            de_estado = {"harness_usar", "harness_preflight"}
            leitura = set(real) - escritoras - de_estado
            checar("32 ferramentas publicadas", len(real) == 32)
            checar("leitura pura marcada read-only (paraleliza no cliente)",
                   all(real[n]["readOnlyHint"] is True for n in leitura))
            checar("escritoras e as que fixam a raiz ficam sequenciais",
                   all(real[n]["readOnlyHint"] is False for n in escritoras | de_estado))
            checar("só aprovar_padrao (substitui o padrão da mesma base) se declara destrutiva",
                   {n for n, v in real.items() if v["destructiveHint"] is not False} == {"harness_aprovar_padrao"})
            checar("schema do lote publica maxItems 30", real["harness_gravar_eventos"]["maxItems"] == 30)
            checar("texto puro: nenhuma publica outputSchema (resposta não sai duplicada)",
                   all(v["outputSchema"] is None for v in real.values()))

    falhas += servidores_aprovados()
    print(f"\nfalhas: {falhas}")
    return 1 if falhas else 0


def servidores_aprovados() -> int:
    """O instalador aprova só o servidor do harness. Até a 2.20 ele aprovava todo servidor que alguém pusesse no `.mcp.json`."""
    import contextlib
    import io
    print("\n=== instalador: quais servidores MCP ficam aprovados")
    spec = importlib.util.spec_from_file_location("instalar_teste", AQUI / "instalar.py")
    instalar = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(instalar)
    falhas = 0

    def depois(settings: dict | None, mcp: dict | None = None) -> dict:
        with tempfile.TemporaryDirectory(prefix="mcp-inst-") as pasta, contextlib.redirect_stdout(io.StringIO()):
            repo = Path(pasta)
            (repo / ".claude").mkdir()
            if settings is not None:
                (repo / ".claude/settings.json").write_text(json.dumps(settings), encoding="utf-8")
            if mcp is not None:
                (repo / ".mcp.json").write_text(json.dumps({"mcpServers": mcp}), encoding="utf-8")
            instalar.mesclar_settings(repo, False)
            instalar.mesclar_settings(repo, False)  # reinstalar não muda o resultado
            return json.loads((repo / ".claude/settings.json").read_text(encoding="utf-8"))

    velho = depois({"enableAllProjectMcpServers": True, "model": "x"}, {"harness": {}, "banco": {}})
    for descricao, ok, detalhe in (
            ("instalação nova: só o do harness", (novo := depois(None)).get("enabledMcpjsonServers") == ["harness"] and "enableAllProjectMcpServers" not in novo, novo),
            ("quem vem da 2.20 perde a aprovação geral e mantém os que já usava", "enableAllProjectMcpServers" not in velho and velho["enabledMcpjsonServers"] == ["banco", "harness"], velho),
            ("o resto das settings da pessoa fica", velho.get("model") == "x", velho),
            ("a pessoa que já desligou a aprovação geral continua com ela desligada", (d := depois({"enableAllProjectMcpServers": False, "enabledMcpjsonServers": ["docs"]}, {"harness": {}, "novo": {}}))
             ["enabledMcpjsonServers"] == ["docs", "harness"] and d["enableAllProjectMcpServers"] is False, d)):
        falhas += not ok
        print(f"  [{'ok ' if ok else 'FALHA'}] {descricao}" + ("" if ok else f"  → {detalhe}"))
    return falhas


def anotacoes_reais() -> dict | None:
    """{ferramenta: dicas} lidas do tools/list do MCPServer real, num processo à parte (o resto
    deste teste troca o pacote `mcp` por um falso em sys.modules)."""
    import subprocess
    codigo = (
        "import asyncio, importlib.util, json, sys\n"
        "spec = importlib.util.spec_from_file_location('mh', sys.argv[1])\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "saida = {}\n"
        "for f in asyncio.run(m.srv.list_tools()):\n"
        "    d = f.model_dump(by_alias=True)\n"
        "    a = d.get('annotations') or {}\n"
        "    saida[d['name']] = {'readOnlyHint': a.get('readOnlyHint'), 'destructiveHint': a.get('destructiveHint'),\n"
        "                        'maxItems': d['inputSchema'].get('properties', {}).get('eventos', {}).get('maxItems'),\n"
        "                        'outputSchema': d.get('outputSchema')}\n"
        "print(json.dumps(saida))\n")
    r = subprocess.run([sys.executable, "-c", codigo, str(ALVO)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        if "No module named 'mcp'" in r.stderr:
            return None
        raise RuntimeError(r.stderr[-800:])
    return json.loads(r.stdout.strip().splitlines()[-1])


if __name__ == "__main__":
    raise SystemExit(main())
