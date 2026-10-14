#!/usr/bin/env python3
"""
extrair.py — extração determinística de topologia (.NET + Angular).

Não usa modelo. Lê o repositório com tree-sitter e escreve:
  .harness/catalogo.json   máquina: nós, arestas, hash de corpo (fonte de verdade)
  .harness/catalogo.md     leitura: índice compacto para o agente casar por termo
  .harness/deriva.md       o que mudou desde a última extração (nós sumidos,
                           novos, corpo alterado, renames por hash, anotações órfãs)

Uso:
  python .harness/extrair.py                 # extrai a partir da raiz do repo
  python .harness/extrair.py --raiz C:\\repo  # raiz explícita
  python .harness/extrair.py --impacto Ns.Classe.Metodo [--profundidade 2]
  python .harness/extrair.py --saude [--dias 90] [--logs erros.csv]
      hotspots: churn × correções × grau de entrada por símbolo/porta (git log); acoplamento temporal entre arquivos
      (o "corrigi A e B piorou"); transversais com churn; e, com --logs, erros de produção casados por rota.
      CSV esperado (cabeçalho obrigatório, ordem livre): data,rota,verbo,status,correlation_id,excecao[,direcao,destino]
        direcao = entrada|saida · destino = host/rota de terceiro (para "quais APIs externas mais falham")
      Também grava saude.json: tag alto|medio|baixo por porta e por host — o /reuso e o /implementar leem daqui.
  python .harness/extrair.py --confirmar Ns.Classe.Metodo | --confirmar todos
      marca anotação/regra/fluxo daquele símbolo como relidos contra o código atual (tira de "suspeito")
  python .harness/extrair.py --fluxo "POST api/pessoas-juridicas" | --fluxo Ns.Classe.Metodo [--profundidade 4]
      caminho FORWARD a partir de um endpoint/consumer/método: o que ele chama, o que injeta, o que publica.
      Sai com arquivo:linha de cada passo — é o roteiro de leitura do /explicar.
  python .harness/extrair.py --federar /repo1 /repo2 /repo3 /repo4 [--saida ~/.kiro/harness/federado]
      junta os catálogos de vários repos pelo identificador de contrato (rota HTTP, tópico/fila):
      quem fala com quem, sem arquivo global mantido à mão. Rode a extração em cada repo antes.
  python .harness/extrair.py --so-deriva     # só compara, não regrava

Âncora sem tocar no código: caminho qualificado do símbolo + hash do corpo.
Linha e arquivo são informativos, nunca identidade.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

try:
    from tree_sitter import Language, Parser
    import tree_sitter_c_sharp as ts_cs
    import tree_sitter_typescript as ts_ts
except ImportError:
    sys.exit("faltam parsers: pip install tree-sitter tree-sitter-c-sharp tree-sitter-typescript")

CS = Language(ts_cs.language())
TS = Language(ts_ts.language_typescript())

IGNORAR_DIRS = {"bin", "obj", "node_modules", ".git", ".harness", ".kiro", "dist",
                ".angular", "TestResults", "packages", ".vs", ".idea"}
ATRIB_HTTP = {"HttpGet": "GET", "HttpPost": "POST", "HttpPut": "PUT",
              "HttpDelete": "DELETE", "HttpPatch": "PATCH"}
TIPOS_MENSAGERIA = re.compile(r"(Consumer|Handler|Subscriber|Listener|Producer|Publisher)", re.I)
PALAVRA_MENSAGERIA = re.compile(r"(topic|tópico|queue|fila|exchange|routingkey|subject)", re.I)
URL_LITERAL = re.compile(r"^[\"'`](/?(api|v\d)[^\"'`]*)[\"'`]$")


# ---------------------------------------------------------------- utilidades

def texto(no, src: bytes) -> str:
    return src[no.start_byte:no.end_byte].decode("utf-8", errors="replace")


def hash_forma(corpo: str) -> str:
    """clone tipo-2: mesmo esqueleto com nomes/literais diferentes. Identificadores → ID, strings/números → LIT,
    comentários removidos. Dois métodos com o mesmo hash_forma fazem 'a mesma coisa com outros nomes'."""
    c = re.sub(r"//[^\n]*|/\*.*?\*/", " ", corpo, flags=re.S)
    c = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`', "LIT", c)
    c = re.sub(r"\b\d+(?:\.\d+)?[fFdDmMlL]?\b", "LIT", c)
    c = re.sub(r"\b[A-Za-z_@$][\w$]*\b", "ID", c)
    c = re.sub(r"\s+", " ", c).strip()
    return hashlib.sha256(c.encode("utf-8")).hexdigest()[:12]


def hash_corpo(corpo: str, nome: str | None = None) -> str:
    # normaliza espaço para que reformatação não vire "mudança";
    # apaga o próprio nome para que rename preserve o hash (detector de rename)
    if nome:
        corpo = re.sub(r"\b" + re.escape(nome) + r"\b", "§", corpo)
    norm = re.sub(r"\s+", " ", corpo).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]


def filhos(no, tipo):
    return [c for c in no.children if c.type == tipo]


def campo(no, nome):
    return no.child_by_field_name(nome)


def arquivos(raiz: Path):
    for dirpath, dirnames, filenames in os.walk(raiz):
        dirnames[:] = [d for d in dirnames if d not in IGNORAR_DIRS and not d.startswith(".")]
        for f in filenames:
            p = Path(dirpath) / f
            if f.endswith(".cs") and not f.endswith((".g.cs", ".Designer.cs", ".AssemblyInfo.cs")):
                yield p, "cs"
            elif f.endswith(".ts") and not f.endswith((".spec.ts", ".d.ts")):
                yield p, "ts"


# ---------------------------------------------------------------- C#

def extrair_cs(caminho: Path, rel: str, src: bytes, nos: list, arestas: list):
    tree = Parser(CS).parse(src)

    def atributos(no):
        """lista de (nome, [args]) dos attribute_list irmãos-precedentes do nó"""
        out = []
        for al in filhos(no, "attribute_list"):
            for at in filhos(al, "attribute"):
                nome = texto(campo(at, "name"), src) if campo(at, "name") else texto(at.children[0], src)
                args = []
                for aal in filhos(at, "attribute_argument_list"):
                    for a in filhos(aal, "attribute_argument"):
                        args.append(texto(a, src).strip('"'))
                out.append((nome.split(".")[-1], args))
        return out

    def rota(attrs):
        for n, a in attrs:
            if n in ("Route",) and a:
                return a[0]
        return None

    def http(attrs):
        for n, a in attrs:
            if n in ATRIB_HTTP:
                return ATRIB_HTTP[n], (a[0] if a else "")
        return None

    def visitar(no, ns: str, classe: str | None):
        t = no.type
        if t == "namespace_declaration":
            nome = texto(campo(no, "name"), src)
            novo_ns = f"{ns}.{nome}" if ns else nome
            for c in no.children:
                visitar(c, novo_ns, classe)
            return
        if t == "compilation_unit":
            atual = ns
            for c in no.children:
                if c.type == "file_scoped_namespace_declaration":
                    atual = texto(campo(c, "name"), src)  # vale para os irmãos seguintes
                    continue
                visitar(c, atual, classe)
            return
        if t in ("class_declaration", "record_declaration", "interface_declaration",
                 "struct_declaration", "enum_declaration"):
            nome = texto(campo(no, "name"), src)
            sym = f"{ns}.{nome}" if ns else nome
            attrs = atributos(no)
            bases = []
            for bl in filhos(no, "base_list"):
                for c in bl.children:
                    if c.type not in (":", ","):
                        bases.append(texto(c, src))
            kind = {"class_declaration": "classe", "record_declaration": "record",
                    "interface_declaration": "interface", "struct_declaration": "struct",
                    "enum_declaration": "enum"}[t]
            # classificação mais fina por base/atributo/nome — determinística
            eh_interface = t == "interface_declaration"
            if any(b.endswith("ControllerBase") or b.endswith("Controller") for b in bases) \
                    or any(n == "ApiController" for n, _ in attrs):
                kind = "controller"
            elif eh_interface:
                pass
            elif TIPOS_MENSAGERIA.search(nome) or any(TIPOS_MENSAGERIA.search(b) for b in bases):
                kind = "mensageria"
            elif nome.endswith(("Repository", "Repositorio")):
                kind = "repositorio"
            elif nome.endswith(("Service", "Servico", "UseCase", "Handler")):
                kind = "servico"
            elif nome.endswith(("Dto", "Request", "Response", "Command", "Query", "Event", "Message")):
                kind = "contrato"
            corpo = texto(no, src)
            nos.append({"id": sym, "kind": kind, "lang": "cs", "arquivo": rel,
                        "linha": no.start_point[0] + 1, "hash": hash_corpo(corpo, nome), "forma": hash_forma(corpo), "tam": len(corpo),
                        "bases": bases, "rota": rota(attrs), "atributos": [a for a, _ in attrs]})
            # middleware por CONVENÇÃO (sem interface): método Invoke/InvokeAsync(HttpContext, ...) — detectado pela forma, não pelo nome
            if re.search(r"\b(Invoke|InvokeAsync)\s*\(\s*HttpContext\b", corpo) and not nos[-1].get("transversal"):
                nos[-1]["transversal"] = "middleware"
            for b in bases:
                arestas.append({"de": sym, "para": re.sub(r"<.*>", "", b), "tipo": "herda"})
                mg = re.match(r"(IRequestHandler|INotificationHandler|IConsumer|IHandleMessages|IStreamRequestHandler)\s*<\s*([\w.]+)", b)
                if mg:
                    # este tipo TRATA o request/mensagem X: aresta 'trata' — resolve dispatch de mediator/bus
                    arestas.append({"de": sym, "para": mg.group(2).split(".")[-1], "tipo": "trata"})
            TRANSV = {r"IPipelineBehavior": "pipeline", r"IMiddleware": "middleware", r"I(Async)?(Action|Result|Resource|Exception|Authorization)Filter": "filtro",
                      r"(Action|Result|Exception|Authorization)FilterAttribute": "filtro", r"IExceptionHandler": "excecao", r"DelegatingHandler": "http-handler",
                      r"AuthorizationHandler": "autorizacao", r"IInterceptor": "interceptor", r"ValueConverter": "conversor", r"JsonConverter": "conversor",
                      r"IHostedService|BackgroundService": "job", r"Profile$": "mapeamento", r"AbstractValidator": "validacao"}
            for b in bases:
                for pat, rot in TRANSV.items():
                    if re.search(pat, b):
                        nos[-1]["transversal"] = rot
            for c in no.children:
                visitar(c, ns, sym)
            return
        if t == "constructor_declaration" and classe:
            pl = campo(no, "parameters")
            if pl:
                for p in filhos(pl, "parameter"):
                    tp = campo(p, "type")
                    if tp:
                        arestas.append({"de": classe, "para": re.sub(r"<.*>", "", texto(tp, src)),
                                        "tipo": "injeta"})
            return
        if t == "method_declaration" and classe:
            nome = texto(campo(no, "name"), src)
            sym = f"{classe}.{nome}"
            attrs = atributos(no)
            corpo = texto(no, src)
            h = http(attrs)
            n = {"id": sym, "kind": "metodo", "lang": "cs", "arquivo": rel,
                 "linha": no.start_point[0] + 1, "hash": hash_corpo(corpo, nome), "forma": hash_forma(corpo), "tam": len(corpo)}
            if attrs:
                n["atributos"] = [a for a, _ in attrs]
            if h:
                n["kind"] = "endpoint"
                n["http"] = h[0]
                n["rota"] = h[1]
            # literais que parecem tópico/fila dentro de métodos de mensageria
            if PALAVRA_MENSAGERIA.search(nome) or PALAVRA_MENSAGERIA.search(corpo[:200]):
                lits = re.findall(r'"([A-Za-z0-9_.\-]{4,})"', corpo)
                if lits:
                    n["literais"] = sorted(set(lits))[:6]
            nos.append(n)
            # chamadas simples: identificador(.método) — arestas fracas, peso baixo
            for m in re.finditer(r"\b_?([a-z][A-Za-z0-9]*)\.([A-Z][A-Za-z0-9]*)\s*\(", corpo):
                arestas.append({"de": sym, "para": f"{m.group(1)}.{m.group(2)}", "tipo": "chama"})
            # despacho por tipo (MediatR/bus): Send(new X(...)) | Publish(new X) | Send(param) com param tipado
            params = {}
            pl = campo(no, "parameters")
            if pl:
                for pp in filhos(pl, "parameter"):
                    tp, nm = campo(pp, "type"), campo(pp, "name")
                    if tp and nm:
                        params[texto(nm, src)] = re.sub(r"<.*>", "", texto(tp, src)).split(".")[-1]
            for m in re.finditer(r"\.(Send|Publish|SendAsync|PublishAsync|Request)\s*(?:<[^>]*>)?\s*\(\s*(?:new\s+([\w.]+)|([\w]+)\b)", corpo):
                alvo = (m.group(2) or params.get(m.group(3) or "", "")).split(".")[-1]
                if alvo:
                    arestas.append({"de": sym, "para": alvo, "tipo": "despacha"})
            return
        for c in no.children:
            visitar(c, ns, classe)

    visitar(tree.root_node, "", None)


# ---------------------------------------------------------------- registros (onde transversais são ligados)

RE_HOST = re.compile(r"https?://([\w.\-]+(?::\d+)?)(/[\w./\-{}]*)?")
HOSTS_IGNORAR = ("w3.org", "schemas.", "xmlsoap", "nuget.org", "github.com", "microsoft.com", "localhost", "127.0.0.1", "example.com", "json-schema")

def extrair_hosts(rel: str, src: bytes, hosts: list):
    txt = src.decode("utf-8", errors="replace")
    for i, linha in enumerate(txt.splitlines(), 1):
        for m in RE_HOST.finditer(linha):
            h = m.group(1).lower()
            if any(x in h for x in HOSTS_IGNORAR):
                continue
            nome = re.search(r"AddHttpClient\s*(?:<\s*([\w.]+)\s*>|\(\s*\"([^\"]+)\")", linha)
            hosts.append({"host": h, "caminho": m.group(2) or "", "arquivo": rel, "linha": i,
                          "cliente": (nome.group(1) or nome.group(2)) if nome else "", "trecho": linha.strip()[:120]})
    # cliente nomeado sem URL na mesma linha (URL vem de config): registra o nome mesmo assim
    for i, linha in enumerate(txt.splitlines(), 1):
        m = re.search(r"AddHttpClient\s*(?:<\s*([\w.]+)\s*>|\(\s*\"([^\"]+)\")", linha)
        if m and not RE_HOST.search(linha):
            hosts.append({"host": "(url em configuração)", "caminho": "", "arquivo": rel, "linha": i,
                          "cliente": m.group(1) or m.group(2), "trecho": linha.strip()[:120]})

RE_REG = [
    # (regex, tipo, escopo)  — grupo 1 = alvo (nome de tipo) quando houver
    (r"\.UseMiddleware\s*<\s*([\w.]+)", "middleware", "global"),
    (r"\.UseMiddleware\s*\(\s*typeof\s*\(\s*([\w.]+)", "middleware", "global"),
    (r"\.Use\s*\(\s*(?:async\s*)?\(", "middleware-inline", "global"),
    (r"\.Filters\.Add\s*<\s*([\w.]+)", "filtro", "global"),
    (r"\.Filters\.Add\s*\(\s*(?:new\s+|typeof\s*\(\s*)([\w.]+)", "filtro", "global"),
    (r"Add(?:Transient|Scoped|Singleton)\s*\(\s*typeof\s*\(\s*IPipelineBehavior\s*<[^)]*\)\s*,\s*typeof\s*\(\s*([\w.]+)", "pipeline", "global"),
    (r"\.Add(?:Open)?Behavior\s*(?:<\s*([\w.]+)|\(\s*typeof\s*\(\s*([\w.]+))", "pipeline", "global"),
    (r"\.AddHostedService\s*<\s*([\w.]+)", "job", "global"),
    (r"\.AddExceptionHandler\s*<\s*([\w.]+)", "excecao", "global"),
    (r"\.UseExceptionHandler\s*\(", "excecao-inline", "global"),
    (r"\.AddHttpMessageHandler\s*<\s*([\w.]+)", "http-handler", "cliente-http"),
    (r"\.AddMediatR\s*\(", "varredura:mediatr", "assembly"),
    (r"\.AddValidatorsFromAssembly", "varredura:validadores", "assembly"),
    (r"\.AddAutoMapper\s*\(", "varredura:automapper", "assembly"),
    (r"\.AddAuthorization\s*\(|\.AddSingleton\s*<\s*IAuthorizationHandler\s*,\s*([\w.]+)", "autorizacao", "global"),
]

def extrair_registros(rel: str, src: bytes, registros: list):
    txt = src.decode("utf-8", errors="replace")
    for i, linha in enumerate(txt.splitlines(), 1):
        for rx, tipo, escopo in RE_REG:
            m = re.search(rx, linha)
            if m:
                alvo = next((g for g in m.groups() if g), None)
                registros.append({"tipo": tipo, "alvo": (alvo or "").split(".")[-1].split("<")[0], "arquivo": rel, "linha": i, "escopo": escopo,
                                  "trecho": linha.strip()[:140]})


def ligar_registros(cat: dict):
    """liga cada transversal ao(s) ponto(s) onde é registrado; marca os não registrados; ordem = ordem de execução na pipeline.
    Filtros por atributo em controller/endpoint viram escopo local."""
    nos = cat["nos"]; regs = cat.get("registros", [])
    por_nome = defaultdict(list)
    for n in nos:
        por_nome[n["id"].split(".")[-1]].append(n)
    # atributos de filtro aplicados localmente: [X] ou [ServiceFilter(typeof(X))] em controller/endpoint
    tipos_filtro = {n["id"].split(".")[-1] for n in nos if n.get("transversal") in ("filtro", "autorizacao")}
    for n in nos:
        for a in n.get("atributos", []):
            base = a[:-9] if a.endswith("Attribute") else a
            for cand in dict.fromkeys((a, base, a + "Attribute")):
                if cand in tipos_filtro:
                    regs.append({"tipo": "filtro", "alvo": cand, "arquivo": n["arquivo"], "linha": n["linha"],
                                 "escopo": f"{'endpoint' if n['kind'] == 'endpoint' else 'controller'} {n['id']}", "trecho": f"[{a}]"})
                    break
    ordem = defaultdict(int)
    for r in regs:
        if r["alvo"]:
            for n in por_nome.get(r["alvo"], []):
                n.setdefault("registros", []).append({k: r[k] for k in ("tipo", "arquivo", "linha", "escopo", "trecho")})
                if not n.get("transversal"):
                    n["transversal"] = r["tipo"]        # registrado como transversal mesmo sem interface conhecida
                if r["escopo"] == "global":
                    ordem[r["tipo"]] += 1
                    n["ordem_pipeline"] = ordem[r["tipo"]]
        elif r["tipo"].endswith("-inline"):
            nos.append({"id": f"{r['arquivo']}:{r['linha']}:{r['tipo']}", "kind": "classe", "lang": "cs", "arquivo": r["arquivo"], "linha": r["linha"],
                        "hash": hash_corpo(r["trecho"]), "transversal": r["tipo"].replace("-inline", ""), "inline": True,
                        "registros": [{"tipo": r["tipo"], "arquivo": r["arquivo"], "linha": r["linha"], "escopo": "global", "trecho": r["trecho"]}]})
    varreduras = [r for r in regs if r["tipo"].startswith("varredura")]
    cat["varreduras"] = varreduras
    for n in nos:
        if n.get("transversal") and not n.get("registros"):
            v = {"pipeline": "varredura:mediatr", "validacao": "varredura:validadores", "mapeamento": "varredura:automapper"}.get(n["transversal"])
            if v and any(r["tipo"] == v for r in varreduras):
                n["registros"] = [{"tipo": v, "arquivo": r["arquivo"], "linha": r["linha"], "escopo": "assembly (varredura)", "trecho": r["trecho"]}
                                  for r in varreduras if r["tipo"] == v][:1]
            else:
                n["nao_registrado"] = True


# ---------------------------------------------------------------- TypeScript / Angular

def extrair_ts(caminho: Path, rel: str, src: bytes, nos: list, arestas: list):
    tree = Parser(TS).parse(src)

    def decoradores(no):
        out = []
        for d in filhos(no, "decorator"):
            ce = d.children[-1] if d.children else None
            if ce is not None and ce.type == "call_expression":
                out.append(texto(campo(ce, "function"), src))
            elif ce is not None:
                out.append(texto(ce, src).lstrip("@"))
        return out

    def visitar(no, classe: str | None):
        t = no.type
        if t == "export_statement":
            for c in no.children:
                visitar(c, classe)
            return
        if t in ("class_declaration", "abstract_class_declaration"):
            nome = texto(campo(no, "name"), src)
            # decoradores ficam como irmãos anteriores dentro do export_statement/pai
            decs = []
            pai = no.parent
            if pai is not None:
                decs = decoradores(pai) + decoradores(no)
            kind = "classe"
            if "Component" in decs:
                kind = "component"
            elif "Injectable" in decs:
                kind = "servico"
            elif "NgModule" in decs:
                kind = "module"
            elif "Pipe" in decs or "Directive" in decs:
                kind = "directive"
            sym = f"ng.{nome}"
            corpo = texto(no, src)
            nos.append({"id": sym, "kind": kind, "lang": "ts", "arquivo": rel,
                        "linha": no.start_point[0] + 1, "hash": hash_corpo(corpo, nome), "forma": hash_forma(corpo), "tam": len(corpo)})
            corpo_no = campo(no, "body")
            if corpo_no is not None:
                for m in corpo_no.children:
                    if m.type == "method_definition":
                        nome_m = texto(campo(m, "name"), src)
                        if nome_m == "constructor":
                            pl = campo(m, "parameters")
                            if pl:
                                for p in pl.children:
                                    if p.type in ("required_parameter", "optional_parameter"):
                                        tp = campo(p, "type")
                                        if tp:
                                            arestas.append({"de": sym, "tipo": "injeta",
                                                            "para": "ng." + texto(tp, src).lstrip(": ").strip()})
                            continue
                        msym = f"{sym}.{nome_m}"
                        mc = texto(m, src)
                        n = {"id": msym, "kind": "metodo", "lang": "ts", "arquivo": rel,
                             "linha": m.start_point[0] + 1, "hash": hash_corpo(mc, nome_m), "forma": hash_forma(mc), "tam": len(mc)}
                        urls = []
                        for mm in re.finditer(r"\.(get|post|put|delete|patch)\s*(<[^>]*>)?\s*\(\s*([^,)]+)", mc):
                            arg = mm.group(3).strip()
                            if arg.startswith("`"):
                                arg = '"' + re.sub(r"\$\{[^}]*\}", "{x}", arg.strip("`")) + '"'
                            u = URL_LITERAL.match(arg)
                            if u:
                                urls.append(f"{mm.group(1).upper()} {u.group(1)}")
                            elif "`" in arg or "+" in arg or "${" in arg:
                                urls.append(f"{mm.group(1).upper()} {arg[:60]}")
                        if urls:
                            n["kind"] = "chamada-http"
                            n["urls"] = sorted(set(urls))
                            for u in urls:
                                arestas.append({"de": msym, "para": u, "tipo": "http"})
                        nos.append(n)
            return
        for c in no.children:
            visitar(c, classe)

    visitar(tree.root_node, None)


# ---------------------------------------------------------------- junção HTTP ↔ endpoint

def rotas_casam(a: str, b: str) -> bool:
    """casamento tolerante entre rotas normalizadas: sufixo comum ≥ 2 segmentos, '*' casa qualquer segmento."""
    a, b = a.strip("/"), b.strip("/")
    if a == b:
        return True
    sa, sb = a.split("/"), b.split("/")
    n = min(len(sa), len(sb))
    if n < 2:
        return False
    sa, sb = sa[-n:], sb[-n:]
    return all(x == y or x == "*" or y == "*" for x, y in zip(sa, sb))


def normalizar_rota(rota: str | None) -> str:
    if not rota:
        return ""
    r = rota.strip().strip("/").lower()
    r = re.sub(r"\[controller\]", "{controller}", r)
    r = re.sub(r"\{[^}]*\}", "{x}", r)
    return r


def juntar_http(nos: list, arestas: list):
    """casa chamada Angular (verbo + url) com endpoint .NET (verbo + rota) — join por contrato."""
    endpoints = defaultdict(list)
    controllers = {n["id"]: n for n in nos if n["kind"] == "controller"}
    for n in nos:
        if n["kind"] != "endpoint":
            continue
        classe = n["id"].rsplit(".", 1)[0]
        base = controllers.get(classe, {}).get("rota") or ""
        nome_ctrl = classe.rsplit(".", 1)[-1].replace("Controller", "").lower()
        rota = (base + "/" + (n.get("rota") or "")).replace("{controller}", nome_ctrl)
        rota = rota.replace("[controller]", nome_ctrl)
        chave = (n["http"], normalizar_rota(rota))
        endpoints[chave].append(n["id"])
        n["rota_completa"] = "/" + normalizar_rota(rota)
    casadas = 0
    for a in list(arestas):
        if a["tipo"] != "http":
            continue
        verbo, _, url = a["para"].partition(" ")
        url_n = normalizar_rota(url)
        # tolera prefixo de host/baseUrl: tenta sufixos
        partes = url_n.split("/")
        alvo = None
        for i in range(len(partes)):
            cand = "/".join(partes[i:])
            if (verbo, cand) in endpoints:
                alvo = endpoints[(verbo, cand)][0]
                break
        if alvo:
            arestas.append({"de": a["de"], "para": alvo, "tipo": "http-casada"})
            casadas += 1
    return casadas


# ---------------------------------------------------------------- deriva

def carregar_json(p: Path):
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def anotacoes_por_simbolo(p: Path) -> dict:
    """anotacoes.md: linhas '- `Simbolo` — texto'. Chave = símbolo."""
    out = {}
    for ln in (p.read_text(encoding="utf-8").splitlines() if p.exists() else []):
        m = re.match(r"^\s*-\s*`([^`]+)`\s*[—-]+\s*(.*)$", ln)
        if m:
            out[m.group(1).strip()] = m.group(2).strip()
    # regras.md (mesma pasta): cabeçalhos '## Simbolo' também são anotações — corpo mudou → regras suspeitas
    pr = p.parent / "regras.md"
    if pr.exists():
        for ln in pr.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^##\s+`?([\w.<>]+)`?\s*$", ln)
            if m and m.group(1) not in out:
                out[m.group(1)] = "(regras em regras.md)"
    return out


def calcular_deriva(antigo: dict | None, novo: dict, anot: dict) -> dict:
    d = {"sumidos": [], "novos": [], "corpo_mudou": [], "renames": [], "anotacoes_orfas": [],
         "anotacoes_suspeitas": []}
    novos_por_id = {n["id"]: n for n in novo["nos"]}
    if antigo:
        antigos_por_id = {n["id"]: n for n in antigo["nos"]}
        hash_antigo = defaultdict(list)
        for n in antigo["nos"]:
            hash_antigo[n["hash"]].append(n["id"])
        for i, n in novos_por_id.items():
            if i not in antigos_por_id:
                # mesmo corpo com outro nome = rename provável
                cands = [c for c in hash_antigo.get(n["hash"], []) if c not in novos_por_id]
                if cands:
                    d["renames"].append({"de": cands[0], "para": i})
                else:
                    d["novos"].append(i)
            elif antigos_por_id[i]["hash"] != n["hash"]:
                d["corpo_mudou"].append(i)
        renomeados = {r["de"] for r in d["renames"]}
        for i in antigos_por_id:
            if i not in novos_por_id and i not in renomeados:
                d["sumidos"].append(i)
    for sym in anot:
        if sym not in novos_por_id:
            d["anotacoes_orfas"].append(sym)
        elif sym in d["corpo_mudou"]:
            d["anotacoes_suspeitas"].append(sym)
    return d


# ---------------------------------------------------------------- impacto

PESO = {"http-casada": 1.0, "trata-casada": 1.0, "injeta": 0.9, "herda": 0.9, "chama": 0.4, "http": 0.3, "despacha": 0.3}


def impacto(cat: dict, alvo: str, profundidade: int):
    """quem depende de `alvo`: caminha arestas de trás pra frente, profundidade limitada,
    peso multiplicativo por tipo (alcançabilidade transitiva crua superestima).
    Casamento por sufixo: arestas 'chama' guardam campo.Metodo, não o tipo — logo o
    casamento é pelo nome do método e superestima de propósito (peso baixo compensa)."""
    ids = {n["id"] for n in cat["nos"]}
    entrada = defaultdict(list)
    for a in cat["arestas"]:
        para = a["para"]
        partes = para.split(".")
        for k in {para, partes[-1], ".".join(partes[-2:])}:
            entrada[k].append(a)
    fila = [(alvo, 1.0, 0)]
    visto = {}

    def empurrar(de, w, prof, tipo):
        if de == alvo:
            return
        if de not in visto or visto[de][0] < w:
            visto[de] = (w, prof, tipo)
            fila.append((de, w, prof))

    while fila:
        no, peso, prof = fila.pop(0)
        if prof >= profundidade:
            continue
        partes = no.split(".")
        chaves = {no, partes[-1]}
        if len(partes) >= 2:
            chaves.add(".".join(partes[-2:]))
        for k in chaves:
            for a in entrada.get(k, []):
                # aresta 'chama' casa por nome de método: exige que o alvo seja método
                if a["tipo"] == "chama" and no.rsplit(".", 1)[0] not in ids:
                    continue
                empurrar(a["de"], peso * PESO.get(a["tipo"], 0.3), prof + 1, a["tipo"])
        # quem depende da classe depende do método: sobe um nível
        pai = no.rsplit(".", 1)[0] if "." in no else None
        if pai in ids and pai != no:
            empurrar(pai, peso * 0.9, prof + 1, "contem")
    return sorted(visto.items(), key=lambda kv: -kv[1][0])


def resolver_entrada(cat: dict, termo: str):
    """aceita id qualificado, 'VERBO /rota', só '/rota', ou sufixo de símbolo."""
    nos = cat["nos"]
    ids = {n["id"]: n for n in nos}
    if termo in ids:
        return [termo]
    t = termo.strip()
    verbo, _, rota = t.partition(" ") if t.split(" ")[0].upper() in ("GET","POST","PUT","DELETE","PATCH") else ("", "", t)
    rota_n = normalizar_rota(rota).strip("/") if rota else ""
    achados = []
    for n in nos:
        if n["kind"] == "endpoint" and rota_n:
            rc = (n.get("rota_completa") or "").strip("/")
            if (not verbo or n.get("http") == verbo.upper()) and (rc == rota_n or rc.endswith("/" + rota_n) or rota_n.endswith("/" + rc)):
                achados.append(n["id"])
    if not achados and not verbo:
        achados = [n["id"] for n in nos if n["id"].endswith("." + t) or n["id"] == t]
    return achados


def fluxo(cat: dict, origem: str, profundidade: int):
    """caminho forward: BFS pelas arestas de saída; prefere contratos HTTP casados sem esconder os que ficaram sem dono."""
    ids = {n["id"]: n for n in cat["nos"]}
    saida = defaultdict(list)
    for a in cat["arestas"]:
        saida[a["de"]].append(a)
    http_resolvidos = defaultdict(set)
    for a in cat["arestas"]:
        if a["tipo"] != "http-casada":
            continue
        endpoint = ids.get(a["para"])
        if endpoint:
            http_resolvidos[a["de"]].add((endpoint.get("http", "").upper(), normalizar_rota(endpoint.get("rota_completa") or "")))
    metodos_por_sufixo = defaultdict(list)
    for i in ids:
        partes = i.split(".")
        metodos_por_sufixo[partes[-1]].append(i)
        if len(partes) >= 2:
            metodos_por_sufixo[".".join(partes[-2:])].append(i)
    passos, visto, fila = [], {origem}, [(origem, 0, "entrada")]
    while fila:
        no, prof, via = fila.pop(0)
        n = ids.get(no)
        passos.append((prof, no, via, (n or {}).get("arquivo"), (n or {}).get("linha"), (n or {}).get("literais", [])))
        if prof >= profundidade:
            continue
        candidatos = list(saida.get(no, []))
        # métodos da classe herdam as injeções da classe (construtor)
        pai = no.rsplit(".", 1)[0]
        if pai in ids:
            candidatos += [a for a in saida.get(pai, []) if a["tipo"] == "injeta"]
        for a in candidatos:
            alvo = a["para"]
            if a["tipo"] == "http":
                verbo, _, rota = alvo.partition(" ")
                if (verbo.upper(), normalizar_rota(rota)) in http_resolvidos.get(a["de"], set()):
                    continue
            if a["tipo"] == "chama":
                # campo.Metodo → resolve para símbolos que terminam assim; se ambíguo, lista todos com marca
                cands = metodos_por_sufixo.get(alvo, []) or metodos_por_sufixo.get(alvo.split(".")[-1], [])
                for c in cands[:4]:
                    if c not in visto:
                        visto.add(c); fila.append((c, prof + 1, "chama" + ("?" if len(cands) > 1 else "")))
                if not cands:
                    passos.append((prof + 1, alvo, "chama (fora do mapa)", None, None, []))
            elif a["tipo"] in ("injeta", "http", "http-casada", "herda", "trata-casada"):
                if alvo not in visto:
                    visto.add(alvo); fila.append((alvo, prof + 1, a["tipo"]))
            elif a["tipo"] == "despacha" and not any(x["tipo"] == "trata-casada" and x["de"] == no for x in saida.get(no, [])):
                passos.append((prof + 1, f"despacha {alvo}", "despacha (handler fora do mapa)", None, None, []))
    return passos


# ---------------------------------------------------------------- saúde: churn, correções, acoplamento temporal, erros de produção

RE_FIX = re.compile(r"\b(fix|bug|hotfix|corrig|correç|ajust|erro|falha|revert)\w*", re.I)
RE_BRANCH_FIX = re.compile(r"\b(bugfix|hotfix|fix)/", re.I)
RE_BRANCH_FEAT = re.compile(r"\b(feature|feat)/", re.I)

def _git(raiz: Path, *args, timeout=120) -> str:
    import subprocess
    try:
        return subprocess.run(["git", *args], cwd=raiz, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout).stdout
    except Exception as e:
        print(f"[aviso] git {' '.join(args[:2])} falhou: {e}", file=sys.stderr); return ""


def git_mudancas(raiz: Path, dias: int) -> tuple[list, str]:
    """Unidades de mudança na janela, cada uma com tipo (bugfix|feature|outro) e os trechos alterados por linha:
       [{"id", "msg", "tipo", "hunks": [(arquivo, linha_inicial_no_novo, n_linhas)]}]
    Método 1 (forte): merges no first-parent com nome de branch (bugfix/, feature/) → diff do merge inteiro.
    Método 2 (fallback, squash/rebase sem merge): commit a commit, tipo pela mensagem (bugfix/ no texto, ou palavra fix/bug/...).
    Retorna também qual método foi usado, para o relatório ser honesto sobre a confiança."""
    merges = _git(raiz, "log", f"--since={dias} days ago", "--first-parent", "--merges", "--pretty=format:%H%x1f%s%x1f%b")
    unidades = []
    for ln in merges.splitlines():
        if "\x1f" not in ln: continue
        h, sub, body = (ln.split("\x1f") + ["", ""])[:3]
        msg = sub + " " + body
        if RE_BRANCH_FIX.search(msg): tipo = "bugfix"
        elif RE_BRANCH_FEAT.search(msg): tipo = "feature"
        else: continue
        unidades.append({"id": h, "msg": sub, "tipo": tipo, "range": f"{h}^1..{h}"})
    metodo = "por branch (merge commits com bugfix/ ou feature/)"
    if len(unidades) < 3:
        metodo = "por mensagem de commit (fallback: sem merges nomeados suficientes; squash/rebase?)"
        unidades = []
        for ln in _git(raiz, "log", f"--since={dias} days ago", "--no-merges", "--pretty=format:%H%x1f%s").splitlines():
            if "\x1f" not in ln: continue
            h, sub = ln.split("\x1f", 1)
            tipo = "bugfix" if (RE_BRANCH_FIX.search(sub) or RE_FIX.search(sub)) else "feature" if RE_BRANCH_FEAT.search(sub) else "outro"
            unidades.append({"id": h, "msg": sub, "tipo": tipo, "range": f"{h}^..{h}"})
    for u in unidades:
        u["hunks"] = []
        a, _, b = u["range"].partition("..")
        diff = _git(raiz, "diff", "-U0", "--no-color", "--diff-filter=AM", a, b, "--", "*.cs", "*.ts")
        arq = None
        for ln in diff.splitlines():
            if ln.startswith("+++ b/"):
                arq = ln[6:].strip().replace("\\", "/")
            elif ln.startswith("@@") and arq:
                m = re.search(r"\+(\d+)(?:,(\d+))?", ln)
                if m: u["hunks"].append((arq, int(m.group(1)), int(m.group(2) or 1)))
    return unidades, metodo


def atribuir_hunks(cat: dict, unidades: list) -> dict:
    """hunk (arquivo, linha) → símbolo cujo início é o maior ≤ linha no mesmo arquivo (aproximação: nós têm linha inicial, não final).
       Devolve por símbolo: {"bugfix": n, "feature": n, "outro": n, "unidades_bugfix": set(msgs)}."""
    por_arq = defaultdict(list)
    for n in cat["nos"]:
        por_arq[n["arquivo"]].append((n["linha"], n["id"]))
    for a in por_arq: por_arq[a].sort()
    import bisect
    contagem = defaultdict(lambda: {"bugfix": 0, "feature": 0, "outro": 0, "msgs": []})
    for u in unidades:
        tocados = set()
        for arq, linha, n in u["hunks"]:
            lst = por_arq.get(arq)
            if not lst: continue
            i = bisect.bisect_right(lst, (linha, "\uffff")) - 1
            if i >= 0:
                tocados.add(lst[i][1])
                cls = lst[i][1].rsplit(".", 1)[0]     # o dono (classe) também é tocado
                if any(x[1] == cls for x in lst): tocados.add(cls)
        for sym in tocados:
            contagem[sym][u["tipo"]] += 1
            if u["tipo"] == "bugfix" and len(contagem[sym]["msgs"]) < 5: contagem[sym]["msgs"].append(u["msg"][:70])
    return contagem


def ler_logs_csv(caminho: Path) -> list:
    import csv
    with caminho.open(encoding="utf-8", errors="replace", newline="") as f:
        rd = csv.DictReader(f)
        return [{k.strip().lower(): (v or "").strip() for k, v in r.items()} for r in rd]


def render_saude(cat: dict, raiz: Path, dias: int, logs: list | None, quando: str) -> str:
    unidades, metodo = git_mudancas(raiz, dias)
    cont = atribuir_hunks(cat, unidades)
    ids = {n["id"]: n for n in cat["nos"]}
    n_bug = sum(1 for u in unidades if u["tipo"] == "bugfix"); n_feat = sum(1 for u in unidades if u["tipo"] == "feature")
    # co-mudança por arquivo em bugfixes
    co = defaultdict(int)
    for u in unidades:
        if u["tipo"] != "bugfix": continue
        arqs = sorted({h[0] for h in u["hunks"]})
        if 1 < len(arqs) <= 12:
            for i in range(len(arqs)):
                for j in range(i + 1, len(arqs)): co[(arqs[i], arqs[j])] += 1
    mapeados = {n["arquivo"] for n in cat["nos"]}
    erros_porta = defaultdict(int); erros_exc = defaultdict(lambda: defaultdict(int)); sem_dono = defaultdict(int)
    if logs:
        portas = [(n, (n.get("http") or "").upper(), (n.get("rota_completa") or "").strip("/")) for n in cat["nos"] if n["kind"] == "endpoint"]
        for r in logs:
            if r.get("direcao", "entrada").lower() != "entrada": continue
            st = r.get("status", "")
            if not (st.startswith("5") or r.get("excecao")): continue
            rota = normalizar_rota(r.get("rota", "")).strip("/"); verbo = r.get("verbo", "").upper()
            alvo = [n for n, v, rc in portas if rc and (not verbo or v == verbo) and rotas_casam(rota, rc)]
            if alvo:
                erros_porta[alvo[0]["id"]] += 1
                if r.get("excecao"): erros_exc[alvo[0]["id"]][r["excecao"][:80]] += 1
            else: sem_dono[f"{verbo} {rota}"] += 1
    def bug(sym): return cont[sym]["bugfix"] if sym in cont else 0
    def feat(sym): return cont[sym]["feature"] if sym in cont else 0
    # --- 1) por porta (e2e): soma dos símbolos do fluxo
    linhas = []
    for n in cat["nos"]:
        if n["kind"] not in ("endpoint", "mensageria"): continue
        syms = {n["id"]} | {no for _, no, _, _, _, _ in fluxo(cat, n["id"], 3) if no in ids}
        b = sum(bug(x) for x in syms); f = sum(feat(x) for x in syms); err = erros_porta.get(n["id"], 0)
        score = (1 + b) * (1 + f / 4) * (1 + err) * (1 + n.get("grau_entrada", 0) / 5)
        linhas.append((score, n, b, f, err, sorted(x for x in syms if bug(x))))
    linhas.sort(key=lambda x: -x[0])
    L = [f"# Saúde — GERADO {quando} · janela {dias} dias · {n_bug} bugfixes, {n_feat} features ({metodo})" + (f" · {len(logs)} linhas de log" if logs else " · sem logs de produção (--logs)"), "",
         "Leia como **onde olhar primeiro**, não como veredito. Atribuição por LINHA: cada trecho alterado num bugfix é creditado ao símbolo que o contém (aproximação pelo início do símbolo).",
         "Score da porta = (1+bugfixes no fluxo) × (1+features/4) × (1+erros prod) × (1+grau/5). Feature alta sem bugfix = área viva, não doente.", "",
         "## 1. Por porta de entrada — o fluxo inteiro (e2e), top 25"]
    for score, n, b, f, err, culpados in linhas[:25]:
        rot = f"{n.get('http', '')} {n.get('rota_completa', '')}".strip() or ", ".join(n.get("literais", []))
        L.append(f"- **{score:.1f}** `{n['id']}` ({rot}) — bugfixes {b}, features {f}, erros prod {err}, grau {n.get('grau_entrada', 0)}")
        if culpados: L.append("  onde os bugfixes caíram: " + ", ".join(f"`{c.split('.')[-2]}.{c.split('.')[-1]}`×{bug(c)}" for c in sorted(culpados, key=lambda c: -bug(c))[:4]))
        if erros_exc.get(n["id"]): L.append("  exceções: " + "; ".join(f"{k} ×{v}" for k, v in sorted(erros_exc[n["id"]].items(), key=lambda x: -x[1])[:3]))
    # --- 2) por classe / handler
    L += ["", "## 2. Por classe e handler — a unidade de regra (com MediatR, um handler = um comando), top 25"]
    classes = [(n, bug(n["id"]), feat(n["id"])) for n in cat["nos"] if n["kind"] not in ("metodo", "endpoint", "contrato", "interface") and bug(n["id"])]
    for n, b, f in sorted(classes, key=lambda x: -x[1])[:25]:
        mets = [(m["id"], bug(m["id"])) for m in cat["nos"] if m["kind"] in ("metodo", "endpoint") and m["id"].startswith(n["id"] + ".") and bug(m["id"])]
        L.append(f"- `{n['id']}` [{n.get('transversal') or n['kind']}] — bugfixes {b}, features {f}" + (" · **transversal: bug aqui afeta todos**" if n.get("transversal") else ""))
        if mets: L.append("  métodos: " + ", ".join(f"`{m.split('.')[-1]}`×{c}" for m, c in sorted(mets, key=lambda x: -x[1])[:5]))
        for msg in cont[n["id"]]["msgs"][:3]: L.append(f"  · {msg}")
    if not classes: L.append("- nenhuma classe tocada por bugfix na janela")
    # --- 3) por regra de negócio (símbolos com bloco em regras.md)
    L += ["", "## 3. Por regra de negócio — símbolos que têm bloco em regras.md"]
    pr = raiz / ".harness" / "regras.md"
    regras = ler_blocos(pr.read_text(encoding="utf-8")) if pr.exists() else {}
    rl = [(sym, bug(sym), feat(sym)) for sym in regras if sym in ids and bug(sym)]
    for sym, b, f in sorted(rl, key=lambda x: -x[1])[:25]:
        L.append(f"- `{sym}` — bugfixes {b}, features {f} · regras: " + " / ".join(re.findall(r"^- \[(\w+)\]", regras[sym][1], re.M)[:4]))
    if not regras: L.append("- regras.md vazio ainda (o /mapear preenche); esta seção só faz sentido depois")
    elif not rl: L.append("- nenhuma regra mapeada foi tocada por bugfix na janela — ou os bugs estão fora das regras (encanamento), ou as regras ainda não cobrem onde dói")
    # --- 4) acoplamento temporal
    L += ["", "## 4. Acoplamento temporal — arquivos alterados JUNTOS em bugfixes (o 'corrigi A, B piorou')",
          "Par sem aresta no catálogo = dependência escondida (config, convenção, copy-paste, contrato implícito)."]
    tem_aresta = set()
    for a in cat["arestas"]:
        fa, fb = ids.get(a["de"], {}).get("arquivo"), ids.get(a["para"], {}).get("arquivo")
        if fa and fb: tem_aresta.add(tuple(sorted((fa, fb))))
    pares = sorted([(k, v) for k, v in co.items() if v >= 2 and (k[0] in mapeados or k[1] in mapeados)], key=lambda x: -x[1])
    for (a, b), v in pares[:25]:
        L.append(f"- `{a}` + `{b}` — juntos em {v} bugfixes" + ("" if tuple(sorted((a, b))) in tem_aresta else " · **sem aresta no mapa**"))
    if not pares: L.append("- nenhum par com ≥2 co-mudanças em bugfixes na janela")
    # --- 5) transversais
    L += ["", "## 5. Transversais tocados por bugfix (mudança aqui afeta todos os fluxos)"]
    tr = [(n, bug(n["id"])) for n in cat["nos"] if n.get("transversal") and bug(n["id"])]
    for n, b in sorted(tr, key=lambda x: -x[1])[:15]: L.append(f"- `{n['id']}` [{n['transversal']}] — bugfixes {b}")
    if not tr: L.append("- nenhum")
    if logs:
        L += ["", "## Erros de produção sem porta no mapa (rota não casou com nenhum endpoint)"]
        L += [f"- `{k}` ×{v}" for k, v in sorted(sem_dono.items(), key=lambda x: -x[1])[:20]] or ["- nenhum"]
    # APIs externas: estático (hosts no código) + erros de saída nos logs (direcao=saida, destino=host)
    L += ["", "## APIs externas que este repo tenta bater (estático: URLs no código; dinâmico: erros de saída nos logs)"]
    por_host = defaultdict(lambda: {"locais": [], "clientes": set(), "erros": 0, "exc": defaultdict(int)})
    for h in cat.get("hosts", []):
        por_host[h["host"]]["locais"].append(f"{h['arquivo']}:{h['linha']}")
        if h["cliente"]: por_host[h["host"]]["clientes"].add(h["cliente"])
    if logs:
        for r in logs:
            if r.get("direcao", "").lower() == "saida" and r.get("destino"):
                st = r.get("status", "")
                if st.startswith(("5", "4")) or r.get("excecao"):
                    d = r["destino"].lower()
                    chave = next((h for h in por_host if h in d or d in h), d)
                    por_host[chave]["erros"] += 1
                    if r.get("excecao"): por_host[chave]["exc"][r["excecao"][:60]] += 1
    for h, st in sorted(por_host.items(), key=lambda x: (-x[1]["erros"], x[0])):
        cli = f" · clientes: {', '.join(sorted(st['clientes']))}" if st["clientes"] else ""
        L.append(f"- `{h}` — erros de saída {st['erros']}{cli} · usado em {len(st['locais'])} lugar(es): {', '.join(st['locais'][:4])}")
        if st["exc"]: L.append("  exceções: " + "; ".join(f"{k} ×{v}" for k, v in sorted(st["exc"].items(), key=lambda x: -x[1])[:3]))
    if not por_host: L.append("- nenhuma URL externa no código (chamadas via config/serviço de descoberta? confira appsettings)")
    # saude.json: tag simples por porta e por host, lida pelo /reuso e /implementar
    tags = {"portas": {}, "hosts": {}, "janela_dias": dias, "quando": quando}
    if linhas:
        top = linhas[0][0] or 1
        for score, n, b, f, err, culpados in linhas:
            nivel = "alto" if score >= top * 0.5 and (b or err) else "medio" if (b or err) else "baixo"
            tags["portas"][n["id"]] = {"saude": nivel, "score": round(score, 1), "bugfixes": b, "features": f, "erros_prod": err, "onde": culpados[:4]}
        for sym, c in cont.items():
            if c["bugfix"] >= 2 and sym in ids:
                tags.setdefault("simbolos", {})[sym] = {"bugfixes": c["bugfix"], "features": c["feature"]}
    for h, st in por_host.items():
        tags["hosts"][h] = {"saude": "alto" if st["erros"] >= 5 else "medio" if st["erros"] else "sem-dado", "erros_saida": st["erros"], "clientes": sorted(st["clientes"])}
    (raiz / ".harness" / "saude.json").write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
    L += ["", "## Como usar",
          "- `/reuso` cita a tag da porta (seção 1) e dos símbolos com ≥2 bugfixes (seção 2) para cada nó do dossiê: `alto` = teste antes, plano menor, `/impacto` obrigatório.",
          "- Seção 2 responde 'qual handler dói'; seção 3 responde 'a dor está em regra de negócio ou em encanamento' — se 2 está cheia e 3 vazia, os bugs não são de regra.",
          "- Fluxo que sobe de posição entre duas janelas depois de correções em OUTRO fluxo = migração de bug; o par aparece em Acoplamento temporal.",
          "- Política por porta (rate limit, retry, alerta) decide-se por esta lista, não por intuição."]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- estado persistente, fluxos, pendentes

NEGOCIO = ("controller", "endpoint", "mensageria", "servico", "repositorio")
RE_BLOCO = re.compile(r"^##\s+(.*)$", re.M)
RE_SIM_HDR = re.compile(r"`([\w.<>]+)`")

def nos_de_negocio(cat: dict) -> list:
    ids = {n["id"]: n for n in cat["nos"]}
    out = []
    for n in cat["nos"]:
        if n["kind"] in NEGOCIO or n.get("transversal"):
            out.append(n)
        elif n["kind"] == "metodo":
            pai = ids.get(n["id"].rsplit(".", 1)[0])
            if pai and pai["kind"] in ("servico", "mensageria", "repositorio"):
                out.append(n)
    prio = {k: i for i, k in enumerate(NEGOCIO + ("metodo",))}
    # transversais primeiro: são o conhecimento mais reusado — uma leitura serve a centenas de fluxos
    return sorted(out, key=lambda n: (0 if n.get("transversal") else 1, prio.get(n["kind"], 9), n["id"]))


def ler_blocos(texto: str) -> dict:
    """'## cabeçalho' → corpo até o próximo '##'. Chave = último símbolo em crase do cabeçalho, senão o cabeçalho."""
    out = {}
    partes = RE_BLOCO.split(texto)
    for i in range(1, len(partes), 2):
        hdr, corpo = partes[i].strip(), partes[i + 1] if i + 1 < len(partes) else ""
        m = RE_SIM_HDR.findall(hdr)
        out[(m[-1] if m else hdr)] = (hdr, corpo.strip())
    return out


def h_txt(t: str) -> str:
    return hashlib.sha1(re.sub(r"\s+", " ", t).strip().encode()).hexdigest()[:12]


def atualizar_estado(pasta: Path, cat: dict, anot: dict, confirmar: str | None) -> dict:
    """estado-docs.json guarda, por texto escrito, o hash do código no momento em que o texto foi escrito/confirmado.
    Texto igual + código diferente = SUSPEITO, e continua suspeito em toda extração futura até o texto mudar
    ou `--confirmar`. Sem isto, dois pulls seguidos apagariam a suspeita sem ninguém ter relido."""
    ids = {n["id"]: n["hash"] for n in cat["nos"]}
    pe = pasta / "estado-docs.json"
    est = carregar_json(pe) or {"anot": {}, "regras": {}, "fluxos": {}}
    regras = ler_blocos((pasta / "regras.md").read_text(encoding="utf-8")) if (pasta / "regras.md").exists() else {}
    fluxos = ler_blocos((pasta / "fluxos-e2e.md").read_text(encoding="utf-8")) if (pasta / "fluxos-e2e.md").exists() else {}
    susp = {"anot": [], "regras": [], "fluxos": []}

    def passo(chave, sym, texto, hashes: dict):
        atual = est[chave].get(sym)
        th = h_txt(texto)
        if confirmar in ("todos", sym) or (confirmar and confirmar in hashes) or atual is None or atual.get("t") != th:
            est[chave][sym] = {"t": th, "h": hashes}       # texto novo/editado/confirmado: assume lido agora
            return
        if any(atual["h"].get(k) != v for k, v in hashes.items() if k in atual["h"]) or \
           any(k not in atual["h"] for k in hashes):
            susp[chave].append(sym)

    for sym, texto in anot.items():
        if sym in ids and not texto.startswith("(regras"):
            passo("anot", sym, texto, {sym: ids[sym]})
    for sym, (hdr, corpo) in regras.items():
        if sym in ids:
            passo("regras", sym, corpo, {sym: ids[sym]})
    for porta, (hdr, corpo) in fluxos.items():
        m = re.search(r"^confianca:\s*(\w+)", corpo, re.M)
        if m and m.group(1) == "gerado":
            continue                                        # esqueleto gerado não é texto escrito
        refs = {x: ids[x] for x in set(RE_SIM_HDR.findall(hdr + "\n" + corpo)) if x in ids}
        if refs:
            passo("fluxos", porta, corpo, refs)
    # limpa estado de textos que sumiram
    for chave, vivos in (("anot", anot), ("regras", regras), ("fluxos", fluxos)):
        for k in list(est[chave]):
            if k not in vivos:
                del est[chave][k]
    pe.write_text(json.dumps(est, ensure_ascii=False, indent=1), encoding="utf-8")
    return susp


def esqueleto_fluxo(cat: dict, n: dict, topologia: str) -> str:
    ids = {x["id"]: x for x in cat["nos"]}
    if n["kind"] == "mensageria" and not n.get("literais"):
        n = dict(n, literais=sorted({l for m in cat["nos"] if m["id"].startswith(n["id"] + ".") for l in m.get("literais", [])}))
    titulo = f"{n['http']} {n['rota_completa']}" if n.get("http") else f"consumer {', '.join(n.get('literais', [])) or n['id']}"
    L = [f"## {titulo} — `{n['id']}`", "confianca: gerado",
         f"1. {'Cliente → ' + titulo if n.get('http') else 'Mensagem → ' + titulo}",
         f"2. `{n['id']}` — {n['arquivo']}:{n['linha']}"]
    k = 3
    atravessa = []
    saidas = [a for a in cat["arestas"] if a["de"] == n["id"] or a["de"].startswith(n["id"] + ".")]
    tem_despacho = any(a["tipo"] == "despacha" for a in saidas)
    if tem_despacho:
        atravessa += [x["id"] for x in cat["nos"] if x.get("transversal") == "pipeline"]   # behaviors envolvem todo despacho
    ctrl = n["id"].rsplit(".", 1)[0]
    for x in cat["nos"]:
        for r in x.get("registros", []):
            if r["escopo"].endswith(" " + n["id"]) or r["escopo"].endswith(" " + ctrl):
                atravessa.append(x["id"] + f" (filtro local: {r['trecho']})")
    for prof, no, via, arq, lin, lits in fluxo(cat, n["id"], 3)[1:9]:
        if via in ("injeta", "herda"):
            continue
        if via.startswith("chama (fora") and tem_despacho and re.search(r"\.(Send|Publish|SendAsync|PublishAsync)$", no):
            continue                                            # o despacho já virou passo pelo handler casado
        if ids.get(no, {}).get("transversal"):
            atravessa.append(no); continue                      # hub: cita, não vira passo
        loc = f" — {arq}:{lin}" if arq else ""
        pub = f" · publica/consome `{', '.join(lits)}`" if lits else ""
        mark = "" if via in ("trata-casada", "http-casada") else "(otimista) "
        L.append(f"{k}. {mark}`{no}`{loc}{pub}"); k += 1
    if atravessa:
        atravessa = list(dict.fromkeys(atravessa))
        L.append(f"atravessa: " + ", ".join(f"`{x}`" for x in atravessa) + "  (transversais — anotados uma vez em anotacoes.md; não reler)")
    for lit in n.get("literais", []):
        if topologia and lit in topologia:
            L.append(f"{k}. → continua em outro repo (ver `topologia-repos.md`: `{lit}`)"); k += 1
    L.append(f"{k}. (otimista) retorna resposta / efeito — confirmar lendo")
    L.append("hipoteses:")
    L.append("fora-do-mapa:")
    return "\n".join(L) + "\n"


def semear_fluxos(pasta: Path, cat: dict, topologia: str) -> int:
    """acrescenta ao fluxos-e2e.md um esqueleto (confianca: gerado) para cada porta sem entrada. Nunca toca no que existe."""
    pf = pasta / "fluxos-e2e.md"
    texto = pf.read_text(encoding="utf-8") if pf.exists() else \
        "# Fluxos ponta a ponta\n\nUm bloco por porta de entrada. `confianca:` gerado (parser) → lido (agente confirmou lendo) → humano (você confirmou/escreveu).\n`(otimista)` = casamento por nome, não lido. `[humano]` no passo = escrito por você. `hipoteses:` = alternativas registradas para ponto incerto. `fora-do-mapa:` = limite declarado (terminal; não vira pendência).\n"
    existentes = ler_blocos(texto)
    novos = [n for n in cat["nos"] if n["kind"] in ("endpoint", "mensageria") and n["id"] not in existentes]
    if novos:
        texto = texto.rstrip("\n") + "\n\n" + "\n".join(esqueleto_fluxo(cat, n, topologia) for n in
                 sorted(novos, key=lambda x: (x["kind"], x.get("rota_completa") or x["id"])))
    pf.write_text(texto, encoding="utf-8")
    return len(novos)


def grupos_clones(cat: dict, anot: dict, min_tam: int = 120) -> list:
    """grupos de métodos/endpoints com o mesmo hash_forma (≥2 membros, corpo ≥ min_tam chars para excluir getters triviais).
    Cada grupo: membros, quantos já têm anotação, exemplar sugerido (o anotado; senão o mais referenciado; senão o primeiro)."""
    por_forma = defaultdict(list)
    for n in cat["nos"]:
        if n["kind"] in ("metodo", "endpoint") and n.get("forma") and n.get("tam", 0) >= min_tam:
            por_forma[n["forma"]].append(n)
    ref = defaultdict(int)
    for a in cat["arestas"]:
        ref[a["para"]] += 1; ref[a["para"].split(".")[-1]] += 1
    grupos = []
    for forma, membros in por_forma.items():
        if len(membros) < 2:
            continue
        anotados = [m for m in membros if m["id"] in anot]
        exemplar = (anotados or sorted(membros, key=lambda m: -ref[m["id"].split(".")[-1]]))[0]
        grupos.append({"forma": forma, "exemplar": exemplar["id"], "membros": [m["id"] for m in membros],
                       "anotados": [m["id"] for m in anotados], "identicos": len({m["hash"] for m in membros}) == 1})
    return sorted(grupos, key=lambda g: -len(g["membros"]))


def render_transversais(cat: dict, anot: dict, quando: str) -> str:
    """transversais.md: arquivo PERMANENTE (não é fila). O que atravessa muitos fluxos, por que é transversal, e a anotação.
    Regra para agentes: nunca abrir estes arquivos ao mapear/implementar quem os usa — a anotação é a resposta."""
    trans = sorted([n for n in cat["nos"] if n.get("transversal")], key=lambda n: (n["transversal"], -n.get("grau_entrada", 0)))
    L = [f"# Transversais — GERADO {quando} (permanente; regenerado a cada extração)", "",
         "**Ordem** = ordem de registro global = ordem de execução na pipeline (middleware: primeiro registrado, primeiro a rodar na entrada e último na saída; behaviors idem).",
         "Nós que muitos fluxos atravessam. Detectados por **tipo** (pipeline, middleware, filtro, handler de exceção, job, validador, conversor — o framework invoca, ninguém chama)",
         "ou por **grau** (top 2% em chamadores, ou ≥ 8). Anotar UMA vez; fluxos citam em `atravessa:`; quem os usa não os descreve.",
         "Editar aqui não adianta — a anotação mora em `anotacoes.md` com a tag `[transversal]`.", ""]
    por = defaultdict(list)
    for n in trans:
        por[n["transversal"]].append(n)
    for k, ns in por.items():
        L.append(f"## {k} ({len(ns)})")
        for n in sorted(ns, key=lambda x: (x.get("ordem_pipeline") or 99, x["id"])):
            a = anot.get(n["id"])
            cab = f"- `{n['id']}` — {n['arquivo']}:{n['linha']} · grau {n.get('grau_entrada', 0)}"
            if n.get("ordem_pipeline"):
                cab += f" · **ordem {n['ordem_pipeline']}**"
            L.append(cab)
            for r in n.get("registros", []):
                L.append(f"  registrado em {r['arquivo']}:{r['linha']} · escopo: {r['escopo']} · `{r['trecho']}`")
            if n.get("nao_registrado"):
                L.append("  **NÃO REGISTRADO** — não achei `Use*/Add*/Filters.Add/[atributo]` para este tipo: código morto, registro por reflexão, ou padrão que o extrator não conhece (anote em erros-extrator.md)")
            L.append(f"  {a}" if a else "  _(sem anotação — está na fila do /mapear)_")
        L.append("")
    if cat.get("varreduras"):
        L.append("## Registros por varredura de assembly (ativa TUDO do tipo, mesmo com nome esquisito)")
        L += [f"- {r['tipo']} em {r['arquivo']}:{r['linha']} · `{r['trecho']}`" for r in cat["varreduras"]]
        L.append("")
    if not trans:
        L.append("- nenhum detectado (se o repo tem middleware/behaviors e não apareceram, anote em erros-extrator.md)")
    return "\n".join(L) + "\n"


def render_pendentes(cat: dict, anot: dict, d: dict, susp: dict, pasta: Path, quando: str) -> str:
    negocio = nos_de_negocio(cat)
    clones = grupos_clones(cat, anot)
    cat["clones"] = clones
    sem_anot = [n for n in negocio if n["id"] not in anot]
    fluxos = ler_blocos((pasta / "fluxos-e2e.md").read_text(encoding="utf-8")) if (pasta / "fluxos-e2e.md").exists() else {}
    portas = [n for n in cat["nos"] if n["kind"] in ("endpoint", "mensageria")]
    conf = {}
    for porta, (hdr, corpo) in fluxos.items():
        m = re.search(r"^confianca:\s*(\w+)", corpo, re.M)
        conf[porta] = m.group(1) if m else "lido"
    abaixo = [n for n in portas if conf.get(n["id"], "gerado") in ("gerado", "suspeito")]
    orfas = d.get("anotacoes_orfas", [])
    tot = len(negocio) or 1; totp = len(portas) or 1
    L = [f"# Pendentes — GERADO {quando} (lista de trabalho do /mapear e do /topo; regenerado a cada extração e a cada pull)", "",
         "## Cobertura",
         f"- nós de negócio anotados: {tot - len(sem_anot)}/{tot} ({100 * (tot - len(sem_anot)) // tot}%)",
         f"- fluxos com confianca ≥ lido: {totp - len(abaixo)}/{totp} ({100 * (totp - len(abaixo)) // totp}%)",
         f"- suspeitos (texto igual, código mudou — persistente até reler): regras {len(susp['regras'])} · anotações {len(susp['anot'])} · fluxos {len(susp['fluxos'])} · órfãs {len(orfas)}",
         "",
         f"## Regras suspeitas ({len(susp['regras'])}) — PRIORIDADE ZERO: regra escrita sobre método cujo corpo mudou. Reler; depois `--confirmar <símbolo>` ou editar o texto"]
    L += [f"- `{x}`" for x in susp["regras"]] or ["- nenhuma"]
    L += ["", f"## Fluxos suspeitos ({len(susp['fluxos'])}) — algum símbolo do fluxo mudou de corpo"]
    L += [f"- `{x}`" for x in susp["fluxos"]] or ["- nenhum"]
    L += ["", f"## Anotações suspeitas ({len(susp['anot'])})"] + ([f"- `{x}`" for x in susp["anot"]] or ["- nenhuma"])
    L += ["", f"## Anotações órfãs ({len(orfas)}) — símbolo sumiu ou foi renomeado"] + ([f"- `{x}`" for x in orfas] or ["- nenhuma"])
    trans = [n for n in cat["nos"] if n.get("transversal")]
    trans_sem = [n for n in trans if n["id"] not in anot]
    L += ["", f"## Transversais sem anotação ({len(trans_sem)}) — PRIMEIRO da fila: uma leitura serve a todos os fluxos. Lista completa e permanente em `transversais.md`"]
    L += [f"- `{n['id']}` [{n.get('transversal')}, grau {n.get('grau_entrada', 0)}] — {n['arquivo']}:{n['linha']}" for n in trans_sem] or ["- nenhum"]
    em_clone = {m: g for g in clones for m in g["membros"]}
    L += ["", f"## Grupos de métodos iguais ({len(clones)}) — mesma forma, nomes/literais diferentes. Anote o EXEMPLAR; os demais herdam com `[igual a X]`",
          "(também é achado de manutenção: N cópias do mesmo bloco = N lugares para corrigir o mesmo bug)"]
    for g in clones[:40]:
        marca = "idênticos" if g["identicos"] else "mesma forma"
        L.append(f"- exemplar `{g['exemplar']}` — {len(g['membros'])} membros ({marca}, {len(g['anotados'])} anotados): " +
                 ", ".join(f"`{m}`" for m in g["membros"] if m != g["exemplar"])[:600])
    if not clones:
        L.append("- nenhum")
    L += ["", f"## Sem anotação ({len(sem_anot)}) — ordem de prioridade; o /mapear pega daqui, 20 por vez. `≈ X` = igual ao exemplar X: não leia, herde."]
    def linha(n):
        g = em_clone.get(n["id"])
        ex = f" ≈ `{g['exemplar']}`" if g and g["exemplar"] != n["id"] else (" (exemplar de grupo)" if g else "")
        return f"- `{n['id']}` [{n['kind']}] — {n['arquivo']}:{n['linha']}{ex}"
    L += [linha(n) for n in sem_anot] or ["- nenhum"]
    L += ["", f"## Fluxos abaixo de lido ({len(abaixo)}) — esqueleto em fluxos-e2e.md; confirmar lendo e trocar `confianca: lido`"]
    L += [f"- `{n['id']}` — {(n.get('http') or '') + ' ' + (n.get('rota_completa') or ', '.join(n.get('literais', [])))} (confianca: {conf.get(n['id'], 'gerado')})" for n in abaixo] or ["- nenhum"]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- render

def render_md(cat: dict, deriva: dict, anot: dict) -> str:
    L = []
    L.append("# Catálogo — GERADO, não editar")
    L.append(f"_extraído em {cat['quando']} · {len(cat['nos'])} nós · {len(cat['arestas'])} arestas · "
             f"{cat['http_casadas']} chamadas Angular casadas com endpoints .NET_")
    L.append("")
    L.append("Anotações de negócio vão em `anotacoes.md` (chave = símbolo). Sinônimos em `lexico.md`.")
    L.append("Regra: **o que não está aqui não é ausência — é lacuna do mapa. Investigue.**")
    L.append("")
    por_kind = defaultdict(list)
    for n in cat["nos"]:
        por_kind[n["kind"]].append(n)
    ordem = ["controller", "endpoint", "mensageria", "servico", "repositorio", "contrato",
             "component", "chamada-http", "module", "directive", "interface", "classe",
             "record", "struct", "enum", "metodo"]
    for k in ordem + sorted(set(por_kind) - set(ordem)):
        if k not in por_kind:
            continue
        L.append(f"## {k} ({len(por_kind[k])})")
        for n in sorted(por_kind[k], key=lambda x: x["id"]):
            extra = ""
            if n.get("http"):
                extra = f" `{n['http']} {n.get('rota_completa', '')}`"
            if n.get("urls"):
                extra = " " + ", ".join(f"`{u}`" for u in n["urls"])
            if n.get("literais"):
                extra += " lit:" + ",".join(n["literais"])
            if n.get("bases"):
                extra += " :" + ",".join(n["bases"])
            a = f" — {anot[n['id']]}" if n["id"] in anot else ""
            L.append(f"- `{n['id']}`{extra} · {n['arquivo']}:{n['linha']} [{n['hash']}]{a}")
        L.append("")
    inj = [a for a in cat["arestas"] if a["tipo"] == "injeta"]
    if inj:
        L.append("## injeção (de → para)")
        agrup = defaultdict(list)
        for a in inj:
            agrup[a["de"]].append(a["para"])
        for de in sorted(agrup):
            L.append(f"- `{de}` → {', '.join(sorted(set(agrup[de])))}")
        L.append("")
    cas = [a for a in cat["arestas"] if a["tipo"] == "http-casada"]
    if cas:
        L.append("## Angular → .NET (casadas por verbo+rota)")
        for a in cas:
            L.append(f"- `{a['de']}` → `{a['para']}`")
        L.append("")
    return "\n".join(L)


def render_deriva(d: dict, quando: str) -> str:
    L = [f"# Deriva — {quando}", ""]
    vazio = True
    for chave, titulo in [("sumidos", "Nós que sumiram"), ("novos", "Nós novos"),
                          ("corpo_mudou", "Corpo mudou (hash)"), ("anotacoes_orfas",
                          "Anotações órfãs — símbolo não existe mais"),
                          ("anotacoes_suspeitas", "Anotações suspeitas — corpo mudou, texto pode estar velho")]:
        if d[chave]:
            vazio = False
            L.append(f"## {titulo} ({len(d[chave])})")
            ren = {r["de"]: r["para"] for r in d["renames"]}
            for x in d[chave]:
                sufixo = f" → provável novo nome `{ren[x]}` (mover a anotação)" if chave == "anotacoes_orfas" and x in ren else ""
                L.append(f"- `{x}`{sufixo}")
            L.append("")
    if d["renames"]:
        vazio = False
        L.append(f"## Renames prováveis (mesmo corpo, outro nome) ({len(d['renames'])})")
        L += [f"- `{r['de']}` → `{r['para']}`" for r in d["renames"]]
        L.append("")
    if vazio:
        L.append("Sem deriva desde a última extração.")
    return "\n".join(L)


# ---------------------------------------------------------------- main

def federar(repos: list, saida: Path):
    """join por contrato entre catálogos de repos distintos — cada repo afirma só o próprio lado."""
    cats = {}
    for r in repos:
        r = Path(r).resolve()
        c = carregar_json(r / ".harness" / "catalogo.json")
        if not c:
            print(f"[aviso] {r.name}: sem .harness/catalogo.json — rode a extração nele primeiro", file=sys.stderr)
            continue
        cats[r.name] = c
    endpoints = defaultdict(list)   # (verbo, rota) -> [(repo, id)]
    for repo, c in cats.items():
        for n in c["nos"]:
            if n["kind"] == "endpoint" and n.get("rota_completa"):
                endpoints[(n["http"], n["rota_completa"].strip("/"))].append((repo, n["id"]))
    topicos = defaultdict(set)      # literal -> {(repo, id)}
    for repo, c in cats.items():
        for n in c["nos"]:
            for lit in n.get("literais", []):
                topicos[lit].add((repo, n["id"]))
    http_linhas, sem_dono, resumo = [], [], defaultdict(int)
    for repo, c in cats.items():
        for a in c["arestas"]:
            if a["tipo"] != "http":
                continue
            verbo, _, url = a["para"].partition(" ")
            partes = normalizar_rota(url).split("/")
            alvo = None
            for i in range(len(partes)):
                alvo = endpoints.get((verbo, "/".join(partes[i:])))
                if alvo:
                    break
            if not alvo:
                sem_dono.append(f"- `{repo}` · `{a['de']}` chama `{a['para']}` — sem dono em nenhum repo mapeado (sistema externo? repo faltando?)")
                continue
            for (rb, idb) in alvo:
                if rb != repo:
                    http_linhas.append(f"- `{repo}` → `{rb}` · `{a['de']}` → `{idb}` (`{a['para']}`)")
                    resumo[(repo, rb)] += 1
    msg_linhas = []
    for lit, partes in sorted(topicos.items()):
        repos_l = sorted({r for r, _ in partes})
        if len(repos_l) > 1:
            msg_linhas.append(f"- `{lit}` · " + ", ".join(f"`{r}`:`{i}`" for r, i in sorted(partes)))
            for x in repos_l:
                for y in repos_l:
                    if x != y:
                        resumo[(x, y)] += 0
        else:
            msg_linhas.append(f"- `{lit}` · só `{repos_l[0]}` cita — o outro lado está fora do mapa (pergunte a quem consome/publica)")
    saida.mkdir(parents=True, exist_ok=True)
    out = saida / "topologia-repos.md"
    linhas = ["# Topologia entre repositórios — GERADO (join por identificador de contrato)", "",
              f"_repos: {', '.join(cats)} · {datetime.now(timezone.utc):%Y-%m-%d %H:%MZ}_", "",
              "Cada repo afirma só o próprio lado; a junção é pela rota HTTP (verbo + caminho) ou pelo literal de tópico/fila.",
              "**Afirma presença, não completude.** Chamada sem dono e tópico com um lado só são exatamente as perguntas a fazer para pessoas.", "",
              "## Resumo repo → repo (chamadas HTTP casadas)"]
    linhas += [f"- `{a}` → `{b}`: {n}" for (a, b), n in sorted(resumo.items())] or ["- nenhuma aresta casada"]
    linhas += ["", "## HTTP entre repos"] + (http_linhas or ["- nenhuma"])
    linhas += ["", "## Mensageria (tópicos/filas por literal)"] + (msg_linhas or ["- nenhum literal encontrado"])
    linhas += ["", "## Chamadas sem dono"] + (sem_dono or ["- nenhuma"])
    out.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    # cópia em cada repo: o agente só enxerga o workspace aberto, então a junção precisa estar dentro dele
    for r in repos:
        h = Path(r).resolve() / ".harness"
        if h.exists():
            (h / "topologia-repos.md").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print(f"{len(cats)} repos · {len(http_linhas)} arestas http entre repos · {len(topicos)} literais · {len(sem_dono)} chamadas sem dono\n{out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raiz", default=None)
    ap.add_argument("--federar", nargs="+", default=None)
    ap.add_argument("--saida", default=None)
    ap.add_argument("--impacto", default=None)
    ap.add_argument("--fluxo", default=None)
    ap.add_argument("--saude", action="store_true")
    ap.add_argument("--dias", type=int, default=90)
    ap.add_argument("--logs", default=None)
    ap.add_argument("--confirmar", default=None, help="símbolo (ou 'todos'): marca o texto escrito como relido contra o código atual")
    ap.add_argument("--profundidade", type=int, default=2)
    ap.add_argument("--so-deriva", action="store_true")
    args = ap.parse_args()

    if args.federar:
        federar(args.federar, Path(args.saida).expanduser() if args.saida else Path.home() / ".kiro" / "harness" / "federado")
        return

    raiz = Path(args.raiz).resolve() if args.raiz else Path(__file__).resolve().parent.parent
    pasta = raiz / ".harness"
    pasta.mkdir(exist_ok=True)
    p_json = pasta / "catalogo.json"

    if args.saude:
        cat = carregar_json(raiz / ".harness" / "catalogo.json")
        if not cat:
            print("sem catalogo.json — rode a extração primeiro"); return
        logs = ler_logs_csv(Path(args.logs)) if args.logs else None
        md = render_saude(cat, raiz, args.dias, logs, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ"))
        (raiz / ".harness" / "saude.md").write_text(md, encoding="utf-8")
        print(md.split("\n\n")[0] + f"\n→ {raiz / '.harness' / 'saude.md'}")
        return

    if args.fluxo:
        cat = carregar_json(raiz / ".harness" / "catalogo.json")
        if not cat:
            print("sem catalogo.json — rode a extração primeiro"); return
        origens = resolver_entrada(cat, args.fluxo)
        if not origens:
            print(f"não achei entrada para '{args.fluxo}'. Tente 'VERBO /rota', um sufixo de símbolo, ou grep no catalogo.md"); return
        if len(origens) > 1:
            print("ambíguo — escolha um:"); [print("  " + o) for o in origens]; return
        print(f"# Fluxo forward a partir de `{origens[0]}` (profundidade {args.profundidade})\n")
        print("Roteiro de leitura: abra os arquivos NESTA ordem, só nas linhas indicadas. `chama?` = casamento ambíguo por nome; `fora do mapa` = alvo não catalogado.\n")
        for prof, no, via, arq, lin, lits in fluxo(cat, origens[0], args.profundidade):
            loc = f" — {arq}:{lin}" if arq else ""
            lit = f"  publica/consome: {', '.join(lits)}" if lits else ""
            print(f"{'  ' * prof}- [{via}] `{no}`{loc}{lit}")
        print("\nO fluxo termina onde o grafo termina: consumidor de tópico em outro repo, reflexão, configuração e SQL não aparecem aqui.")
        return

    if args.impacto:
        cat = carregar_json(p_json)
        if not cat:
            sys.exit("sem catálogo — rode a extração primeiro")
        res = impacto(cat, args.impacto, args.profundidade)
        print(f"# Impacto de `{args.impacto}` (profundidade {args.profundidade})")
        if not res:
            print("nenhum dependente encontrado no grafo — isso NÃO prova ausência; confira reflexão, "
                  "configuração e consumidores fora deste repositório")
        for de, (w, prof, tipo) in res:
            print(f"- {w:.2f} · {de}  ({tipo}, prof {prof})")
        return

    nos, arestas = [], []
    registros = []
    hosts = []
    total = 0
    for p, lang in arquivos(raiz):
        total += 1
        try:
            src = p.read_bytes()
        except Exception:
            continue
        rel = str(p.relative_to(raiz)).replace("\\", "/")
        (extrair_cs if lang == "cs" else extrair_ts)(p, rel, src, nos, arestas)
        if lang == "cs":
            extrair_registros(rel, src, registros)
        extrair_hosts(rel, src, hosts)
    quando = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    cat = {"quando": quando, "raiz": str(raiz), "arquivos": total, "nos": nos, "arestas": arestas, "registros": registros, "hosts": hosts}
    cat["http_casadas"] = juntar_http(nos, arestas)
    # despacha X → quem trata X (aresta 'trata-casada', peso alto): resolve mediator/bus por tipo do request
    tratadores = defaultdict(list)
    for a in arestas:
        if a["tipo"] == "trata":
            tratadores[a["para"]].append(a["de"])
    for a in list(arestas):
        if a["tipo"] == "despacha":
            for h in tratadores.get(a["para"], []):
                arestas.append({"de": a["de"], "para": h, "tipo": "trata-casada"})
    # hubs: grau de entrada alto = transversal (log pipeline, base class, helper usado por todos). Anotar uma vez, nunca reler.
    grau = defaultdict(int)
    ids = {n["id"] for n in nos}
    sufixo = defaultdict(list)
    for i in ids:
        sufixo[i.split(".")[-1]].append(i); sufixo[".".join(i.split(".")[-2:])].append(i)
    for a in arestas:
        alvos = [a["para"]] if a["para"] in ids else sufixo.get(a["para"], [])
        for t in alvos[:3]:
            grau[t] += 1
    if grau:
        limiar = max(8, sorted(grau.values())[-max(1, len(grau) // 50)])   # top 2% ou ≥8
        for n in nos:
            n["grau_entrada"] = grau.get(n["id"], 0)
            if n["grau_entrada"] >= limiar and not n.get("transversal"):
                n["transversal"] = "hub"
    ligar_registros(cat)

    anot = anotacoes_por_simbolo(pasta / "anotacoes.md")
    antigo = carregar_json(p_json)
    d = calcular_deriva(antigo, cat, anot)
    (pasta / "deriva.md").write_text(render_deriva(d, quando), encoding="utf-8")
    topo_txt = (pasta / "topologia-repos.md").read_text(encoding="utf-8") if (pasta / "topologia-repos.md").exists() else ""
    semeados = semear_fluxos(pasta, cat, topo_txt)
    susp = atualizar_estado(pasta, cat, anot, args.confirmar)
    (pasta / "pendentes.md").write_text(render_pendentes(cat, anot, d, susp, pasta, quando), encoding="utf-8")
    (pasta / "transversais.md").write_text(render_transversais(cat, anot, quando), encoding="utf-8")
    if not args.so_deriva:
        p_json.write_text(json.dumps(cat, ensure_ascii=False, indent=1), encoding="utf-8")
        (pasta / "catalogo.md").write_text(render_md(cat, d, anot), encoding="utf-8")
    print(f"{total} arquivos · {len(nos)} nós · {len(arestas)} arestas · "
          f"{cat['http_casadas']} casadas · deriva: {len(d['sumidos'])} sumidos, {len(d['novos'])} novos, "
          f"{len(d['corpo_mudou'])} alterados, {len(d['renames'])} renames, "
          f"{len(d['anotacoes_orfas'])} anotações órfãs, {len(d['anotacoes_suspeitas'])} suspeitas · "
          f"pendentes: {len([n for n in nos_de_negocio(cat) if n['id'] not in anot])} sem anotação, "
          f"suspeitos r{len(susp['regras'])}/a{len(susp['anot'])}/f{len(susp['fluxos'])}, fluxos semeados {semeados} (ver pendentes.md)")


if __name__ == "__main__":
    main()
