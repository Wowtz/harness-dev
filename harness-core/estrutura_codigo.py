#!/usr/bin/env python3
"""Mede a estrutura do código tocado: Clean Architecture (Microsoft), SOLID, Clean Code, YAGNI e DRY, em número.

Usado pelo `validar_entrega.py`, entre o build e os testes. Pela árvore sintática
(tree-sitter, os mesmos parsers do extrator) mede arquivo, tipo e método, e aplica:

Da Microsoft (Clean Architecture / eShopOnWeb e CQRS / eShopOnContainers):
- dependências apontam para dentro: domínio não usa aplicação, infraestrutura nem apresentação;
  aplicação não usa infraestrutura nem apresentação; apresentação só toca infraestrutura no
  composition root;
- command/query/DTO são "data structures that contain read-only data, and no behavior";
- o handler é a unidade de SRP; o controller só despacha;
- namespace por arquivo, batendo com a pasta (IDE0130).
SOLID, Clean Code, YAGNI e DRY, por cima:
- S: métodos públicos por papel (0 para dado, 1 para handler/helper/service, vários com a mesma
  responsabilidade para repository/validator/extensions/controller/entidade); um tipo por arquivo;
- I: interface enxuta (limite de membros) — uma por necessidade do cliente;
- D: na aplicação e na apresentação, o construtor recebe abstração, nunca classe concreta;
- Clean Code: limites de linhas, parâmetros e complexidade por método, tipo e arquivo;
- YAGNI: todo privado precisa ser alcançável a partir de um ponto de entrada da própria classe;
- DRY: método com a mesma forma (clone tipo 2) de outro do repositório ou do próprio diff.

Arquivo NOVO e arquivo TOCADO cumprem a régua inteira: tocar é reformar (padrão
`"legado": "reformar"`). Arquivo tocado só volta ao regime antigo — acima do limite não é
cobrado, mas não piora — por decisão humana registrada no trabalho (`reforma-adiada`) ou,
para o repositório inteiro, `"legado": "nao_piorar"` em `.harness/validacao.json` → "estrutura".
Namespace de arquivo existente não é cobrado: mudar namespace quebra quem usa (é contrato).
O legado não é parâmetro de nada: a régua é o princípio. "estrutura": false desliga.

Diagnóstico de reforma (para o /reuso dimensionar o plano antes de tocar no código):
  python .harness/estrutura_codigo.py <arquivo> [<arquivo> ...]
mede cada arquivo existente como se ele já tivesse sido tocado — a régua inteira, DRY contra o
catálogo incluído — e lista o que precisa mudar para ele sair no padrão.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

LIMITES_PADRAO = {
    "arquivo_linhas": 300,
    "tipo_linhas": 250,
    "tipo_metodos_publicos": 10,
    "metodo_linhas": 40,
    "metodo_parametros": 5,
    "metodo_complexidade": 10,
    "controller_acao_linhas": 15,
    "controller_acao_complexidade": 3,
    "interface_membros": 7,
    "dry_min_caracteres": 400,
    "um_tipo_por_arquivo": True,
    "nome_arquivo_igual_tipo": True,
    "pasta_coerente_namespace": True,
    "privados_alcancaveis": True,
    "dados_imutaveis": True,
    "camadas": True,
    "dependencias_abstratas": True,
    "dry": True,
}

# Papel pelo sufixo do nome do tipo; o primeiro que casar vale. `publicos`: métodos públicos
# permitidos (construtor não conta); None = limite geral `tipo_metodos_publicos`.
PAPEIS_PADRAO = [
    {"papel": "dado", "sufixos": ["Command", "Query", "Request", "Event", "Notification", "Dto", "DTO",
                                  "Response", "ViewModel", "Message"], "publicos": 0},
    {"papel": "tratador", "sufixos": ["Handler", "Consumer", "Job", "UseCase", "Processor", "Behavior"], "publicos": 1},
    {"papel": "servico", "sufixos": ["Helper", "Service"], "publicos": 1},
    {"papel": "controller", "sufixos": ["Controller"], "publicos": None},
    {"papel": "multiplo", "sufixos": ["Repository", "Repositorio", "Validator", "Extensions", "Extension",
                                      "Mapper", "Profile", "Client", "Specification"], "publicos": None},
]

# Camada pelo segmento de namespace/projeto. Ajustável em validacao.json → estrutura.camadas_nomes.
CAMADAS_PADRAO = {
    "dominio": ["Domain", "Dominio", "Core"],
    "aplicacao": ["Application", "Aplicacao"],
    "infraestrutura": ["Infrastructure", "Infraestructure", "Infraestrutura", "Infra", "Data", "Persistence",
                       "Persistencia", "FileManager", "SignatureManager", "MessageBroker", "EmailSender",
                       "EventPublisher", "DocumentCreator", "DocumentOcr", "DocumentInfoReader"],
    "apresentacao": ["Api", "Web", "Presentation", "Apresentacao", "Bff"],
}
# Quem cada camada NÃO pode usar (dentro da própria solução).
PROIBIDO = {
    "dominio": {"aplicacao", "infraestrutura", "apresentacao"},
    "aplicacao": {"infraestrutura", "apresentacao"},
    "apresentacao": {"infraestrutura"},
    "infraestrutura": {"apresentacao"},
}
# Camadas cujo construtor recebe abstração (DIP). Infra implementa as abstrações e pode
# receber concreto (DbContext, SDK); domínio recebe value objects e entidades.
CAMADAS_DIP = {"aplicacao", "apresentacao"}
# Concretos que entram por construtor sem violar DIP: infraestrutura do runtime, delegates
# e valores. Ajustável em validacao.json → estrutura.dip_concretos_permitidos.
DIP_CONCRETOS_PADRAO = ["HttpClient", "CancellationToken", "TimeProvider", "RequestDelegate", "Func", "Action",
                        "Lazy", "Guid", "DateTime", "DateTimeOffset", "TimeSpan", "Uri", "ActivitySource", "Meter"]
# Configuração tipada injetada direto (POCO de opções) é dado, não comportamento.
RE_CONFIGURACAO = re.compile(r"(Options|Settings|Configuration|Config|Configuracao|Configuracoes|Opcoes)$")
RE_INTERFACE = re.compile(r"^I[A-Z]")
# Composition root: único lugar da apresentação que pode ligar infraestrutura.
RE_COMPOSICAO = re.compile(r"(^|/)(Program|Startup)\.cs$|DependencyInjection|(^|[/.])IoC([/.]|$)|Module\.cs$|"
                           r"ServiceCollectionExtensions", re.I)

TIPOS_CS = {"class_declaration", "record_declaration", "interface_declaration", "struct_declaration", "enum_declaration"}
METODOS_CS = {"method_declaration", "constructor_declaration"}
MEMBROS_INTERFACE_CS = {"method_declaration", "property_declaration", "event_field_declaration", "event_declaration",
                        "indexer_declaration"}
DECISAO_CS = {"if_statement", "while_statement", "for_statement", "foreach_statement", "do_statement",
              "switch_section", "catch_clause", "conditional_expression", "switch_expression_arm"}
TIPOS_TS = {"class_declaration", "abstract_class_declaration", "interface_declaration", "enum_declaration"}
METODOS_TS = {"method_definition", "function_declaration"}
DECISAO_TS = {"if_statement", "for_statement", "for_in_statement", "while_statement", "do_statement",
              "switch_case", "catch_clause", "ternary_expression"}
OPERADORES_LOGICOS = {"&&", "||", "??"}
RE_IDENTIFICADOR = re.compile(r"\b[A-Za-z_]\w*\b")

_hash_forma = None


class SemParser(Exception):
    pass


class SemForma(Exception):
    """O DRY precisa do `hash_forma` do extrator ao lado; sem ele, só o DRY fica de fora."""


def _parser(linguagem: str):
    try:
        from tree_sitter import Language, Parser
        if linguagem == "cs":
            import tree_sitter_c_sharp as ts_cs
            return Parser(Language(ts_cs.language()))
        import tree_sitter_typescript as ts_ts
        return Parser(Language(ts_ts.language_tsx() if linguagem == "tsx" else ts_ts.language_typescript()))
    except ImportError as exc:
        raise SemParser(f"tree-sitter indisponível ({exc}); pip install -r .harness/requirements.txt")


def forma(corpo: str) -> str:
    """A forma (clone tipo 2) do extrator: a mesma função, para casar com `catalogo.json`."""
    global _hash_forma
    if _hash_forma is None:
        pasta = str(Path(__file__).resolve().parent)
        if pasta not in sys.path:
            sys.path.insert(0, pasta)
        try:
            from extrair import hash_forma
        except (ImportError, SystemExit) as exc:
            raise SemForma(f"extrair.py indisponível ao lado de estrutura_codigo.py ({exc})")
        _hash_forma = hash_forma
    return _hash_forma(corpo)


def _forma_do(m: dict) -> str:
    if "forma" not in m:
        m["forma"] = forma(m["texto"])
    return m["forma"]


def linguagem_de(caminho: str) -> str | None:
    return {".cs": "cs", ".ts": "ts", ".tsx": "tsx"}.get(Path(caminho).suffix.lower())


def _texto(no, src: bytes) -> str:
    return src[no.start_byte:no.end_byte].decode("utf-8", errors="replace") if no is not None else ""


def _modificadores(no, src: bytes, cs: bool) -> set[str]:
    tipo = "modifier" if cs else "accessibility_modifier"
    return {_texto(c, src) for c in no.children if c.type == tipo}


def _visibilidade(mods: set[str], cs: bool) -> str:
    for v in ("public", "protected", "internal", "private"):
        if v in mods:
            return v
    return "private" if cs else "public"


def _complexidade(no, src: bytes, decisoes: set[str]) -> int:
    total, pilha = 1, [no]
    while pilha:
        atual = pilha.pop()
        if atual.type in decisoes:
            total += 1
        elif atual.type == "binary_expression":
            operador = atual.child_by_field_name("operator")
            if operador is not None and _texto(operador, src) in OPERADORES_LOGICOS:
                total += 1
        pilha.extend(atual.children)
    return total


def _setters_publicos(corpo, src: bytes) -> list[str]:
    """Propriedades públicas com `set` acessível (sem private/protected/init)."""
    nomes = []
    for membro in (corpo.children if corpo is not None else []):
        if membro.type != "property_declaration" or "public" not in _modificadores(membro, src, True):
            continue
        acessores = next((c for c in membro.children if c.type == "accessor_list"), None)
        for acessor in (acessores.children if acessores is not None else []):
            if acessor.type != "accessor_declaration":
                continue
            palavra = _texto(acessor, src).strip()
            if re.match(r"^(\[[^\]]*\]\s*)*set\b", palavra):  # `set` sem modificador = público
                nomes.append(_texto(membro.child_by_field_name("name"), src))
    return nomes


def _nome_tipo_base(no, src: bytes) -> str | None:
    """`ILogger<T>` → ILogger, `Foo.Bar` → Bar, `Baz?` → Baz; primitivo, array e tupla → None."""
    if no is None:
        return None
    if no.type == "identifier":
        return _texto(no, src)
    if no.type == "generic_name":
        return next((_texto(c, src) for c in no.children if c.type == "identifier"), None)
    if no.type in ("qualified_name", "alias_qualified_name"):
        return _nome_tipo_base(no.child_by_field_name("name"), src)
    if no.type == "nullable_type":
        return _nome_tipo_base(no.child_by_field_name("type") or next(iter(no.named_children), None), src)
    return None


def _dependencias(parametros, src: bytes) -> list[dict]:
    deps = []
    for p in (parametros.children if parametros is not None else []):
        if p.type != "parameter":
            continue
        nome = _nome_tipo_base(p.child_by_field_name("type"), src)
        if nome:
            deps.append({"tipo": nome, "linha": p.start_point[0] + 1})
    return deps


def _genericos(no, src: bytes) -> set[str]:
    lista = next((c for c in no.children if c.type == "type_parameter_list"), None)
    return {_texto(c.child_by_field_name("name"), src) for c in (lista.children if lista is not None else [])
            if c.type == "type_parameter"}


def medir(texto: str, linguagem: str) -> dict:
    src = texto.encode("utf-8")
    raiz = _parser(linguagem).parse(src).root_node
    cs = linguagem == "cs"
    tipos_alvo, metodos_alvo, decisoes = (TIPOS_CS, METODOS_CS, DECISAO_CS) if cs else (TIPOS_TS, METODOS_TS, DECISAO_TS)
    medida = {"linhas": len(texto.splitlines()), "tipos": [], "metodos": [], "namespaces": [], "usings": []}

    def visitar(no, tipo: dict | None, profundidade_tipo: int, namespace: str):
        if cs and no.type == "using_directive":
            nome = no.child_by_field_name("name") or next((c for c in no.children if c.type in ("qualified_name", "identifier")), None)
            if nome is not None and "static" not in _texto(no, src).split()[1:2]:
                medida["usings"].append(_texto(nome, src))
        if no.type in ("namespace_declaration", "file_scoped_namespace_declaration"):
            nome_ns = _texto(no.child_by_field_name("name"), src)
            # `namespace A { namespace B { ... } }` é A.B, não só B
            namespace = f"{namespace}.{nome_ns}" if namespace and no.type == "namespace_declaration" else nome_ns
            medida["namespaces"].append(namespace)
        if no.type in tipos_alvo:
            nome = _texto(no.child_by_field_name("name"), src)
            corpo = no.child_by_field_name("body")
            interface = no.type == "interface_declaration"
            publicos = sum(
                1 for m in (corpo.children if corpo is not None else [])
                if m.type in ("method_declaration", "method_definition")
                and _visibilidade(_modificadores(m, src, cs), cs) == "public"
                and _texto(m.child_by_field_name("name"), src) != "constructor")
            primario = next((c for c in no.children if c.type == "parameter_list"), None) if cs else None
            novo_tipo = {
                "nome": nome, "kind": no.type, "linha": no.start_point[0] + 1,
                "linhas": no.end_point[0] - no.start_point[0] + 1, "publicos": publicos,
                "topo": profundidade_tipo == 0, "namespace": namespace,
                "setters_publicos": _setters_publicos(corpo, src) if cs else [],
                "membros": sum(1 for m in (corpo.children if corpo is not None else [])
                               if m.type in MEMBROS_INTERFACE_CS) if cs and interface else 0,
                "dependencias": _dependencias(primario, src) if primario is not None else [],
                "genericos": _genericos(no, src) if cs else set()}
            medida["tipos"].append(novo_tipo)
            for filho in no.children:
                visitar(filho, novo_tipo, profundidade_tipo + 1, namespace)
            return
        if no.type in metodos_alvo:
            nome = _texto(no.child_by_field_name("name"), src) or ("constructor" if "constructor" in no.type else "?")
            parametros = no.child_by_field_name("parameters")
            mods = _modificadores(no, src, cs)
            construtor = no.type == "constructor_declaration" or nome == "constructor"
            # Membro de interface e implementação explícita (`void IFoo.Bar()`) não têm modificador
            # e são ponto de entrada público; o padrão `private` do C# os tomava por privado morto.
            em_interface = tipo is not None and tipo["kind"] == "interface_declaration"
            explicito = cs and any(c.type == "explicit_interface_specifier" for c in no.children)
            visibilidade = "public" if em_interface or explicito else _visibilidade(mods, cs)
            texto_no = _texto(no, src)
            corpo_txt = _texto(no.child_by_field_name("body") or no, src)
            if cs and construtor and tipo is not None:
                tipo["dependencias"] += _dependencias(parametros, src)
            medida["metodos"].append({
                "nome": nome, "dono": tipo["nome"] if tipo else None, "linha": no.start_point[0] + 1,
                "linhas": no.end_point[0] - no.start_point[0] + 1,
                "parametros": sum(1 for p in (parametros.children if parametros is not None else [])
                                  if p.type in ("parameter", "required_parameter", "optional_parameter")),
                "complexidade": _complexidade(no, src, decisoes),
                "construtor": construtor,
                "visibilidade": visibilidade,
                "override": "override" in mods or "abstract" in mods or "virtual" in mods,
                "texto": texto_no, "tam": len(texto_no),
                "identificadores": set(RE_IDENTIFICADOR.findall(corpo_txt)) - {nome}})
            return
        for filho in no.children:
            visitar(filho, tipo, profundidade_tipo, namespace)
            # `namespace X;` (file-scoped) vale para os IRMÃOS seguintes, não para filhos do nó
            if filho.type == "file_scoped_namespace_declaration":
                namespace = _texto(filho.child_by_field_name("name"), src)

    visitar(raiz, None, 0, "")
    return medida


# Nós que viram instrução executável: corpo de método, acessor, lambda, função, instrução de nível
# superior (Program.cs sem classe, main.ts). Inicializador de campo/propriedade fica de fora: é dado.
CORPOS_EXECUTAVEIS = {"block", "arrow_expression_clause", "statement_block", "arrow_function", "function_expression",
                      "lambda_expression", "anonymous_method_expression", "global_statement", "expression_statement"}


def tem_codigo_executavel(texto: str, linguagem: str) -> bool:
    """False para arquivo só de declarações (interface, enum, record posicional, tipo TS)."""
    pilha = [_parser(linguagem).parse(texto.encode("utf-8")).root_node]
    while pilha:
        no = pilha.pop()
        if no.type in CORPOS_EXECUTAVEIS:
            return True
        if no.type != "ambient_declaration":  # `declare global/module` (typings.d.ts) não gera JS
            pilha.extend(no.children)
    return False


def papel_de(nome_tipo: str, papeis: list[dict]) -> dict | None:
    return next((p for p in papeis if any(nome_tipo.endswith(s) for s in p["sufixos"])), None)


def camada_do_segmento(segmento: str, nomes: dict) -> str | None:
    return next((camada for camada, lista in nomes.items() if segmento in lista), None)


def projeto_do_arquivo(caminho_norm: str, namespace: str) -> tuple[str, str | None]:
    """(raiz da solução, segmento de camada) pelo PROJETO, não por qualquer segmento do namespace.

    O projeto é a pasta do caminho cujo nome é prefixo do namespace
    (`source/GestorDocumentos.Svc.Application/...` → `GestorDocumentos.Svc.Application`).
    Sem pasta assim, cai no namespace até o 3º segmento. Procurar o nome de camada em
    qualquer posição errava: `...Svc.Facade.SignatureManager` não é infraestrutura, é a
    abstração (Facade) que a aplicação deve usar.
    """
    for pasta in caminho_norm.split("/")[:-1]:
        if "." in pasta and (namespace == pasta or namespace.startswith(pasta + ".")):
            partes = pasta.split(".")
            return ".".join(partes[:-1]), partes[-1]
    partes = namespace.split(".")
    return (".".join(partes[:2]), partes[2]) if len(partes) >= 3 else ("", None)


def _chave_metodo(m: dict) -> tuple:
    return (m["dono"], m["nome"], m["parametros"])


def _sem_bom(texto: str | None) -> str | None:
    return texto[1:] if texto and texto.startswith("﻿") else texto


def intocado(atual: str, anterior: str | None) -> bool:
    return anterior is not None and _sem_bom(atual) == _sem_bom(anterior)


def reformar_por_padrao(limites: dict | None) -> bool:
    return (limites or {}).get("legado", "reformar") != "nao_piorar"


def avaliar(caminho: str, atual: str, anterior: str | None, limites: dict,
            reformar: bool | None = None, agora: dict | None = None, antes: dict | None = None) -> list[dict]:
    """Violações estruturais de um arquivo de produção.

    `anterior=None` = arquivo novo. Arquivo existente igual ao anterior não foi tocado e não é
    cobrado. Tocado com `reformar` (padrão) cumpre a régua inteira, como o novo; sem `reformar`
    (decisão humana), só não pode piorar. `agora`/`antes`: medidas já feitas, para não reparsear.
    """
    linguagem = linguagem_de(caminho)
    if not linguagem or intocado(atual, anterior):
        return []
    cfg = limites or {}
    L = {**LIMITES_PADRAO, **{k: v for k, v in cfg.items() if k in LIMITES_PADRAO}}
    papeis = cfg.get("papeis") or PAPEIS_PADRAO
    camadas_nomes = cfg.get("camadas_nomes") or CAMADAS_PADRAO
    concretos_ok = set(cfg.get("dip_concretos_permitidos") or DIP_CONCRETOS_PADRAO)
    cs = linguagem == "cs"
    agora = agora or medir(atual, linguagem)
    if antes is None and anterior is not None:
        antes = medir(anterior, linguagem)
    novo = anterior is None
    if reformar is None:
        reformar = reformar_por_padrao(cfg)
    # Régua cheia (novo ou tocado em reforma): nada do anterior serve de desconto.
    base = None if novo or reformar else antes
    estado = "novo" if novo else "tocado"
    caminho_norm = caminho.replace("\\", "/")
    v: list[dict] = []

    def violar(linha: int, titulo: str):
        v.append({"arquivo_rel": caminho, "linha": linha, "titulo": titulo})

    def excede(atual_valor: int, anterior_valor: int | None, limite: int) -> bool:
        return atual_valor > limite and (anterior_valor is None or atual_valor > anterior_valor)

    # ---- arquivo
    if base is None and agora["linhas"] > L["arquivo_linhas"]:
        violar(1, f"arquivo {estado} com {agora['linhas']} linhas (limite {L['arquivo_linhas']}): divida por responsabilidade")
    elif base is not None and agora["linhas"] > L["arquivo_linhas"] and agora["linhas"] > base["linhas"]:
        violar(1, f"arquivo acima do limite cresceu: {base['linhas']} → {agora['linhas']} linhas (limite "
                  f"{L['arquivo_linhas']}); o que é novo vai para um arquivo próprio")

    # ---- tipos e papéis
    tipos_antes = {t["nome"]: t for t in (base or {}).get("tipos", [])}
    for t in agora["tipos"]:
        velho = tipos_antes.get(t["nome"])
        if excede(t["linhas"], velho["linhas"] if velho else None, L["tipo_linhas"]):
            violar(t["linha"], (f"tipo {t['nome']} acima do limite cresceu: {velho['linhas']} → {t['linhas']} linhas"
                                if velho else f"tipo {t['nome']} com {t['linhas']} linhas")
                   + f" (limite {L['tipo_linhas']}): responsabilidade demais — o novo vai para um colaborador")
        if cs and t["kind"] == "interface_declaration":
            if excede(t["membros"], velho["membros"] if velho else None, L["interface_membros"]):
                violar(t["linha"], f"interface {t['nome']} com {t['membros']} membros (limite {L['interface_membros']}): "
                                   "segregue por necessidade de quem usa (ISP) — a grande pode herdar as pequenas "
                                   "sem quebrar ninguém")
            continue
        if not cs or t["kind"] == "enum_declaration":
            continue
        papel = papel_de(t["nome"], papeis)
        limite_pub = papel["publicos"] if papel and papel.get("publicos") is not None else L["tipo_metodos_publicos"]
        if excede(t["publicos"], velho["publicos"] if velho else None, limite_pub):
            if papel and papel["papel"] == "dado":
                violar(t["linha"], f"{t['nome']} é dado (command/query/DTO): sem comportamento, mas tem "
                                   f"{t['publicos']} método(s) público(s) — a lógica vai para o handler")
            else:
                rotulo = f"papel {papel['papel']}" if papel else "limite geral"
                violar(t["linha"], f"{t['nome']} com {t['publicos']} métodos públicos ({rotulo}: máximo {limite_pub}); "
                                   "cada ponto de entrada a mais é outra responsabilidade — vira outra classe")
        if L["dados_imutaveis"] and papel and papel["papel"] == "dado":
            novos_setters = [s for s in t["setters_publicos"] if not velho or s not in velho["setters_publicos"]]
            if novos_setters:
                violar(t["linha"], f"{t['nome']} é dado e deve ser imutável: use `init` ou record em vez de "
                                   f"`set` público ({', '.join(novos_setters)})")

    # ---- métodos
    metodos_antes = {_chave_metodo(m): m for m in (base or {}).get("metodos", [])}
    papel_por_tipo = {t["nome"]: papel_de(t["nome"], papeis) for t in agora["tipos"]}
    for m in agora["metodos"]:
        velho = metodos_antes.get(_chave_metodo(m))
        nome = f"{m['dono'] + '.' if m['dono'] else ''}{m['nome']}"
        for metrica, limite, rotulo in (("linhas", L["metodo_linhas"], "linhas"),
                                        ("parametros", L["metodo_parametros"], "parâmetros"),
                                        ("complexidade", L["metodo_complexidade"], "de complexidade")):
            if excede(m[metrica], velho[metrica] if velho else None, limite):
                if velho:
                    violar(m["linha"], f"método {nome} acima do limite piorou: {velho[metrica]} → {m[metrica]} "
                                       f"{rotulo} (limite {limite})")
                else:
                    violar(m["linha"], f"método {nome} com {m[metrica]} {rotulo} (limite {limite})")
        papel = papel_por_tipo.get(m["dono"])
        if cs and papel and papel["papel"] == "controller" and m["visibilidade"] == "public" and not m["construtor"]:
            for metrica, limite, rotulo in (("linhas", L["controller_acao_linhas"], "linhas"),
                                            ("complexidade", L["controller_acao_complexidade"], "de complexidade")):
                if excede(m[metrica], velho[metrica] if velho else None, limite):
                    violar(m["linha"], f"ação {nome} com {m[metrica]} {rotulo} (limite {limite}): controller só "
                                       "despacha para o MediatR; regra vai para o handler")

    # ---- YAGNI: privados alcançáveis a partir de um ponto de entrada da própria classe
    if cs and L["privados_alcancaveis"]:
        por_dono: dict[str, list[dict]] = {}
        for m in agora["metodos"]:
            por_dono.setdefault(m["dono"], []).append(m)
        for dono, metodos in por_dono.items():
            privados = {m["nome"] for m in metodos if m["visibilidade"] == "private" and not m["construtor"] and not m["override"]}
            if not privados:
                continue
            alcancados, fila = set(), [m for m in metodos if m["nome"] not in privados]
            while fila:
                atual_m = fila.pop()
                for alvo in atual_m["identificadores"] & privados:
                    if alvo not in alcancados:
                        alcancados.add(alvo)
                        fila.extend(x for x in metodos if x["nome"] == alvo)
            nomes_antes = {m["nome"] for m in (base or {}).get("metodos", []) if m["dono"] == dono}
            for m in metodos:
                if m["nome"] in privados and m["nome"] not in alcancados and m["nome"] not in nomes_antes:
                    violar(m["linha"], f"privado {dono}.{m['nome']} não é usado por nenhum ponto de entrada da classe: "
                                       "é outra responsabilidade (extraia) ou código morto (remova)")

    # ---- camadas (só dependências da própria solução) e DIP
    camada = None
    if cs and agora["namespaces"]:
        raiz_solucao, segmento = projeto_do_arquivo(caminho_norm, agora["namespaces"][0])
        camada = camada_do_segmento(segmento, camadas_nomes) if segmento else None
        composicao = bool(RE_COMPOSICAO.search(caminho_norm))
        if L["camadas"] and camada and raiz_solucao:
            usings_antes = set((base or {}).get("usings", []))
            for u in agora["usings"]:
                if u in usings_antes or not u.startswith(raiz_solucao + "."):
                    continue
                # a camada do using é o projeto dele: o segmento logo depois da raiz da solução
                alvo = camada_do_segmento(u[len(raiz_solucao) + 1:].split(".")[0], camadas_nomes)
                if alvo in PROIBIDO.get(camada, set()) and not (camada == "apresentacao" and composicao):
                    violar(1, f"camada {camada} não pode depender de {alvo} (using {u}): dependências apontam "
                              "para dentro — dependa de uma interface do Core/Application")
        if L["dependencias_abstratas"] and camada in CAMADAS_DIP and not composicao:
            deps_antes = {(t["nome"], d["tipo"]) for t in (base or {}).get("tipos", []) for d in t["dependencias"]}
            for t in agora["tipos"]:
                papel = papel_por_tipo.get(t["nome"])
                if t["kind"] not in ("class_declaration", "record_declaration") or (papel and papel["papel"] == "dado"):
                    continue
                for d in t["dependencias"]:
                    tipo = d["tipo"]
                    if (RE_INTERFACE.match(tipo) or tipo in concretos_ok or tipo in t["genericos"]
                            or RE_CONFIGURACAO.search(tipo) or (t["nome"], tipo) in deps_antes):
                        continue
                    violar(d["linha"], f"{t['nome']} recebe a classe concreta {tipo} no construtor: dependa de uma "
                                       "abstração (DIP) — interface no Domain/Application, implementação onde ela "
                                       "vive, registro no composition root")

    # ---- nome e um tipo por arquivo: novo e tocado (mover/renomear o ARQUIVO não muda contrato C#)
    if base is None and cs:
        topo = [t for t in agora["tipos"] if t["topo"]]
        nome_arquivo = Path(caminho).stem
        if L["nome_arquivo_igual_tipo"] and topo and nome_arquivo not in {t["nome"] for t in topo}:
            violar(topo[0]["linha"], f"arquivo {Path(caminho).name} não tem tipo com o mesmo nome "
                                     f"(tipos: {', '.join(t['nome'] for t in topo)})")
        if L["um_tipo_por_arquivo"] and len(topo) > 1:
            violar(topo[1]["linha"], f"{len(topo)} tipos no mesmo arquivo ({', '.join(t['nome'] for t in topo)}): "
                                     "um por arquivo — command e handler em arquivos separados")
    # ---- namespace x pasta: só arquivo novo (mudar namespace existente quebra quem usa: é contrato)
    if novo and cs and L["pasta_coerente_namespace"] and agora["namespaces"]:
        pasta = Path(caminho_norm).parent.name
        ultimo = agora["namespaces"][0].split(".")[-1]
        if pasta and ultimo.lower() != pasta.lower():
            violar(1, f"namespace {agora['namespaces'][0]} não termina na pasta '{pasta}' (IDE0130)")
    return v


def duplicacoes(entregas: list[dict], catalogo_nos: list[dict], limites: dict) -> list[dict]:
    """DRY: método de arquivo novo/tocado com a mesma forma de outro — do repositório (catálogo) ou do diff.

    `entregas`: [{"rel", "agora", "antes", "reformar", "isento"}]. Em arquivo sem reforma só conta o
    método novo ou alterado. O catálogo de outros arquivos vale como estava na última extração;
    os arquivos entregues entram pela medida atual, nunca pelo catálogo (que os viu antes da mudança).
    """
    cfg = limites or {}
    L = {**LIMITES_PADRAO, **{k: v for k, v in cfg.items() if k in LIMITES_PADRAO}}
    if not L["dry"]:
        return []
    papeis = cfg.get("papeis") or PAPEIS_PADRAO
    minimo = L["dry_min_caracteres"]
    entregues = {e["rel"].replace("\\", "/") for e in entregas}
    no_repo: dict[str, dict] = {}
    for n in catalogo_nos:
        if (n.get("kind") == "metodo" and n.get("forma") and n.get("tam", 0) >= minimo
                and (n.get("arquivo") or "").replace("\\", "/") not in entregues):
            no_repo.setdefault(n["forma"], n)
    v, vistos = [], {}
    for e in entregas:
        papel_por_tipo = {t["nome"]: papel_de(t["nome"], papeis) for t in e["agora"]["tipos"]}
        antes = {_chave_metodo(m): m for m in (e["antes"] or {}).get("metodos", [])}
        for m in e["agora"]["metodos"]:
            papel = papel_por_tipo.get(m["dono"])
            if (m["construtor"] or m["tam"] < minimo
                    or (papel and papel["papel"] == "controller" and m["visibilidade"] == "public")):
                continue
            nome = f"{m['dono'] + '.' if m['dono'] else ''}{m['nome']}"
            aqui = f"{e['rel']}:{m['linha']}"
            mesmo = vistos.get(_forma_do(m))
            vistos.setdefault(m["forma"], (nome, aqui))
            velho = antes.get(_chave_metodo(m))
            if e["isento"] or (not e["reformar"] and velho is not None and _forma_do(velho) == m["forma"]):
                continue
            if mesmo:
                outro, onde = mesmo
            elif m["forma"] in no_repo:
                n = no_repo[m["forma"]]
                outro, onde = n.get("nome") or n["id"], f"{n.get('arquivo')}:{n.get('linha')}"
            else:
                continue
            v.append({"arquivo_rel": e["rel"], "linha": m["linha"],
                      "titulo": f"método {nome} tem a mesma forma de {outro} ({onde}): reuse o que existe ou "
                                "extraia o comum (DRY); forma igual por coincidência, sem conhecimento comum, "
                                "é exceção humana `dry-coincidente` no trabalho"})
    return v


def diagnosticar(raiz: Path, arquivos: list[str]) -> list[str]:
    """Relatório de reforma: o que cada arquivo existente precisa para sair no padrão."""
    pasta = raiz / ".harness"
    try:
        config = json.loads((pasta / "validacao.json").read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        config = {}
    limites = config.get("estrutura") if isinstance(config.get("estrutura"), dict) else {}
    entregas, por_arquivo, linhas = [], {}, []
    for rel in arquivos:
        alvo = raiz / rel
        linguagem = linguagem_de(rel)
        if not linguagem or not alvo.is_file():
            linhas.append(f"- {rel}: ignorado ({'não existe' if linguagem else 'linguagem sem régua'})")
            continue
        texto = alvo.read_text(encoding="utf-8-sig", errors="replace")
        agora, vazio = medir(texto, linguagem), medir("", linguagem)
        # anterior vazio e não None: tocado (régua inteira), mas namespace existente é contrato
        por_arquivo[rel] = avaliar(rel, texto, "", limites, reformar=True, agora=agora, antes=vazio)
        entregas.append({"rel": rel, "agora": agora, "antes": None, "reformar": True, "isento": False})
    try:
        from validar_entrega import nos_do_catalogo
        catalogo = nos_do_catalogo(pasta) or []
        for v in duplicacoes(entregas, catalogo, limites):
            por_arquivo[v["arquivo_rel"]].append(v)
    except SemForma as exc:
        linhas.append(f"- DRY não avaliado ({exc})")
    for rel, violacoes in por_arquivo.items():
        if not violacoes:
            linhas.append(f"- {rel}: já está no padrão")
            continue
        linhas.append(f"## {rel} — {len(violacoes)} ponto(s) para sair no padrão")
        linhas += [f"- {rel}:{v['linha']}: {v['titulo']}" for v in sorted(violacoes, key=lambda x: x["linha"])]
    return linhas


def main() -> int:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    ap = argparse.ArgumentParser(description="Diagnóstico de reforma: o que cada arquivo existente precisa para "
                                             "sair no padrão (a mesma régua do /implementar, saída 6).")
    ap.add_argument("arquivos", nargs="+", help="caminhos relativos à raiz do repositório")
    ap.add_argument("--raiz", default=None)
    args = ap.parse_args()
    raiz = Path(args.raiz).resolve() if args.raiz else Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        print("\n".join(diagnosticar(raiz, [a.replace("\\", "/") for a in args.arquivos])))
    except SemParser as exc:
        print(f"não foi possível medir: {exc}")
        return 5
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
