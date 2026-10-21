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

Listas configuráveis em validacao.json → "regras" (mudar é decisão humana):
  "concreto_sufixos": sufixos de classe que não se instancia com `new` fora do composition root;
  "mensageria_sdks": namespaces de SDK de broker;
  "mensageria_pacote": globs dos arquivos do pacote de mensageria escolhido (onde o SDK é permitido).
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
    "fire-and-forget": "Task.Run( não aguardado nem atribuído",
    "hora-local": "DateTime.Now",
    "dynamic": "tipo dynamic",
    "region": "#region",
    "mensageria-tecnologia": "using ou chamada de SDK de broker fora do pacote de mensageria escolhido",
}
CONFIG_PADRAO = {
    "concreto_sufixos": ["Service", "Repository", "Query", "Client", "Adapter", "Provider"],
    "mensageria_sdks": ["RabbitMQ.Client", "Amazon.SimpleNotificationService", "Amazon.SQS", "Confluent.Kafka"],
    "mensageria_pacote": [],
}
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


def _quem_humano(quem: str | None) -> str:
    quem = (quem or "").strip()
    if not quem or quem.lower() in ("humano", "?") or quem.lower().startswith(("agente", "claude", "kiro")):
        raise RegraInvalida("regra de arquitetura é decisão humana: --quem <nome da pessoa que decidiu> é "
                            "obrigatório (nunca um agente)")
    return quem


def registrar(pasta: Path, id_regra: str, detector: str, titulo: str, conserto: str, quem: str | None,
              escopo: str | None = None, data: str | None = None) -> dict:
    """Grava (ou substitui) a regra `id_regra`. Recusa detector fora do catálogo e regra sem `quem` humano."""
    quem = _quem_humano(quem)
    if not RE_ID.match(id_regra or ""):
        raise RegraInvalida("id da regra: minúsculas, dígitos e hífen (ex.: sem-service-locator)")
    if detector not in DETECTORES:
        raise RegraInvalida(f"detector '{detector}' não existe; os detectores são: {', '.join(DETECTORES)}")
    if not (titulo or "").strip() or not (conserto or "").strip():
        raise RegraInvalida("título e conserto são obrigatórios: o conserto é o que o agente aplica ao reformar")
    regra = {"id": id_regra, "titulo": titulo.strip(), "escopo": (escopo or ESCOPO_PADRAO).strip(),
             "detector": detector, "conserto": conserto.strip(), "quem": quem,
             "data": data or datetime.now(timezone.utc).strftime("%Y-%m-%d"), "ativa": True}
    decisoes = _decisoes(pasta)
    decisoes.setdefault("regras", {})[id_regra] = regra
    _gravar(pasta, decisoes)
    return regra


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


def config_regras(config: dict | None) -> dict:
    proprio = (config or {}).get("regras") or {}
    return {chave: list(proprio.get(chave, padrao)) for chave, padrao in CONFIG_PADRAO.items()}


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


# ---------------------------------------------------------------- detectores
def _texto(no, src: bytes) -> str:
    return src[no.start_byte:no.end_byte].decode("utf-8", errors="replace") if no is not None else ""


def _nos(no):
    yield no
    for filho in no.children:
        yield from _nos(filho)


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


def detectar(texto: str, caminho: str, detector: str, cfg: dict | None = None,
             tipos_da_solucao: set[str] | None = None) -> list[tuple[int, str]]:
    """[(linha, trecho)] das ocorrências de `detector` no arquivo C#. Comentário e string não contam."""
    from estrutura_codigo import _parser
    cfg = cfg or config_regras(None)
    src = texto.encode("utf-8")
    raiz = _parser("cs").parse(src).root_node
    composicao = bool(RE_COMPOSICAO.search(caminho.replace("\\", "/")))
    achados: dict[tuple[int, int], str] = {}  # posição no fonte → trecho: duas na mesma linha contam duas

    def achar(no, trecho: str | None = None):
        achados.setdefault(no.start_point, (trecho or _texto(no, src)).replace("\n", " ")[:120])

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
                    and not _no_composition_root(no, src, composicao)):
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
            if _texto(no.child_by_field_name("function"), src) in ("Task.Run", "System.Threading.Tasks.Task.Run") and \
                    no.parent is not None and no.parent.type == "expression_statement":
                achar(no)
        elif detector == "hora-local" and t == "member_access_expression":
            if _texto(no, src) in ("DateTime.Now", "System.DateTime.Now"):
                achar(no)
        elif detector == "dynamic" and t == "identifier" and _texto(no, src) == "dynamic":
            pai = no.parent
            campo = pai.field_name_for_child(list(pai.children).index(no)) if pai is not None else None
            if campo in ("type", "returns") or (pai is not None and pai.type in ("type_argument_list", "array_type",
                                                                                 "nullable_type", "cast_expression")):
                achar(no, f"dynamic em {_texto(pai, src)[:80]}")
        elif detector == "region" and t == "preproc_region":
            achar(no, _texto(no, src).strip())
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
    cfg = cfg or config_regras(None)
    return {r["id"]: achados for r in lista_regras if aplica(r, caminho)
            and (achados := detectar(texto, caminho, r["detector"], cfg, tipos_da_solucao))}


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
