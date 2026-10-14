#!/usr/bin/env python3
"""Mede a estrutura do código tocado: Clean Architecture (Microsoft) + SRP granular, em número.

Usado pelo `validar_entrega.py`, entre o build e os testes. Pela árvore sintática
(tree-sitter, os mesmos parsers do extrator) mede arquivo, tipo e método, e aplica:

Da Microsoft (Clean Architecture / eShopOnWeb e CQRS / eShopOnContainers):
- dependências apontam para dentro: domínio não usa aplicação, infraestrutura nem apresentação;
  aplicação não usa infraestrutura nem apresentação; apresentação só toca infraestrutura no
  composition root;
- command/query/DTO são "data structures that contain read-only data, and no behavior";
- o handler é a unidade de SRP; o controller só despacha;
- namespace por arquivo, batendo com a pasta (IDE0130).
Nossa, por cima (granularidade):
- métodos públicos por papel (0 para dado, 1 para handler/helper/service, vários com a mesma
  responsabilidade para repository/validator/extensions/controller/entidade);
- todo privado precisa ser alcançável a partir de um ponto de entrada da própria classe;
- limites de linhas, parâmetros e complexidade; um tipo por arquivo.

Novo x legado: arquivo NOVO cumpre tudo; arquivo existente acima do limite não é cobrado
(refatorar é escopo, decisão humana), mas não piora, e tipo/método/using novo cumpre as regras.
O legado não é parâmetro de nada: a régua é o princípio. Tudo ajustável em
`.harness/validacao.json` → "estrutura" (decisão humana); "estrutura": false desliga.
"""
from __future__ import annotations

import re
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
    "um_tipo_por_arquivo": True,
    "nome_arquivo_igual_tipo": True,
    "pasta_coerente_namespace": True,
    "privados_alcancaveis": True,
    "dados_imutaveis": True,
    "camadas": True,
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
# Composition root: único lugar da apresentação que pode ligar infraestrutura.
RE_COMPOSICAO = re.compile(r"(^|/)(Program|Startup)\.cs$|DependencyInjection|(^|[/.])IoC([/.]|$)|Module\.cs$|"
                           r"ServiceCollectionExtensions", re.I)

TIPOS_CS = {"class_declaration", "record_declaration", "interface_declaration", "struct_declaration", "enum_declaration"}
METODOS_CS = {"method_declaration", "constructor_declaration"}
DECISAO_CS = {"if_statement", "while_statement", "for_statement", "foreach_statement", "do_statement",
              "switch_section", "catch_clause", "conditional_expression", "switch_expression_arm"}
TIPOS_TS = {"class_declaration", "abstract_class_declaration", "interface_declaration", "enum_declaration"}
METODOS_TS = {"method_definition", "function_declaration"}
DECISAO_TS = {"if_statement", "for_statement", "for_in_statement", "while_statement", "do_statement",
              "switch_case", "catch_clause", "ternary_expression"}
OPERADORES_LOGICOS = {"&&", "||", "??"}
RE_IDENTIFICADOR = re.compile(r"\b[A-Za-z_]\w*\b")


class SemParser(Exception):
    pass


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


def medir(texto: str, linguagem: str) -> dict:
    src = texto.encode("utf-8")
    raiz = _parser(linguagem).parse(src).root_node
    cs = linguagem == "cs"
    tipos_alvo, metodos_alvo, decisoes = (TIPOS_CS, METODOS_CS, DECISAO_CS) if cs else (TIPOS_TS, METODOS_TS, DECISAO_TS)
    medida = {"linhas": len(texto.splitlines()), "tipos": [], "metodos": [], "namespaces": [], "usings": []}

    def visitar(no, dono: str | None, profundidade_tipo: int, namespace: str):
        if cs and no.type == "using_directive":
            nome = no.child_by_field_name("name") or next((c for c in no.children if c.type in ("qualified_name", "identifier")), None)
            if nome is not None and "static" not in _texto(no, src).split()[1:2]:
                medida["usings"].append(_texto(nome, src))
        if no.type in ("namespace_declaration", "file_scoped_namespace_declaration"):
            namespace = _texto(no.child_by_field_name("name"), src)
            medida["namespaces"].append(namespace)
        if no.type in tipos_alvo:
            nome = _texto(no.child_by_field_name("name"), src)
            corpo = no.child_by_field_name("body")
            publicos = sum(
                1 for m in (corpo.children if corpo is not None else [])
                if m.type in ("method_declaration", "method_definition")
                and _visibilidade(_modificadores(m, src, cs), cs) == "public"
                and _texto(m.child_by_field_name("name"), src) != "constructor")
            medida["tipos"].append({
                "nome": nome, "kind": no.type, "linha": no.start_point[0] + 1,
                "linhas": no.end_point[0] - no.start_point[0] + 1, "publicos": publicos,
                "topo": profundidade_tipo == 0, "namespace": namespace,
                "setters_publicos": _setters_publicos(corpo, src) if cs else []})
            for filho in no.children:
                visitar(filho, nome, profundidade_tipo + 1, namespace)
            return
        if no.type in metodos_alvo:
            nome = _texto(no.child_by_field_name("name"), src) or ("constructor" if "constructor" in no.type else "?")
            parametros = no.child_by_field_name("parameters")
            mods = _modificadores(no, src, cs)
            corpo_txt = _texto(no.child_by_field_name("body") or no, src)
            medida["metodos"].append({
                "nome": nome, "dono": dono, "linha": no.start_point[0] + 1,
                "linhas": no.end_point[0] - no.start_point[0] + 1,
                "parametros": sum(1 for p in (parametros.children if parametros is not None else [])
                                  if p.type in ("parameter", "required_parameter", "optional_parameter")),
                "complexidade": _complexidade(no, src, decisoes),
                "construtor": no.type == "constructor_declaration" or nome == "constructor",
                "visibilidade": _visibilidade(mods, cs),
                "override": "override" in mods or "abstract" in mods or "virtual" in mods,
                "identificadores": set(RE_IDENTIFICADOR.findall(corpo_txt)) - {nome}})
            return
        for filho in no.children:
            visitar(filho, dono, profundidade_tipo, namespace)

    visitar(raiz, None, 0, "")
    return medida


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


def avaliar(caminho: str, atual: str, anterior: str | None, limites: dict) -> list[dict]:
    """Violações estruturais de um arquivo de produção. `anterior=None` = arquivo novo."""
    linguagem = linguagem_de(caminho)
    if not linguagem:
        return []
    cfg = limites or {}
    L = {**LIMITES_PADRAO, **{k: v for k, v in cfg.items() if k in LIMITES_PADRAO}}
    papeis = cfg.get("papeis") or PAPEIS_PADRAO
    camadas_nomes = cfg.get("camadas_nomes") or CAMADAS_PADRAO
    cs = linguagem == "cs"
    agora = medir(atual, linguagem)
    antes = medir(anterior, linguagem) if anterior is not None else None
    novo = antes is None
    caminho_norm = caminho.replace("\\", "/")
    v: list[dict] = []

    def violar(linha: int, titulo: str):
        v.append({"arquivo_rel": caminho, "linha": linha, "titulo": titulo})

    def piorou(atual_valor: int, anterior_valor: int | None, limite: int) -> bool:
        return atual_valor > limite and (anterior_valor is None or atual_valor > anterior_valor)

    # ---- arquivo
    if novo and agora["linhas"] > L["arquivo_linhas"]:
        violar(1, f"arquivo novo com {agora['linhas']} linhas (limite {L['arquivo_linhas']}): divida por responsabilidade")
    elif not novo and agora["linhas"] > L["arquivo_linhas"] and agora["linhas"] > antes["linhas"]:
        violar(1, f"arquivo acima do limite cresceu: {antes['linhas']} → {agora['linhas']} linhas (limite "
                  f"{L['arquivo_linhas']}); o que é novo vai para um arquivo próprio")

    # ---- tipos e papéis
    tipos_antes = {t["nome"]: t for t in (antes or {}).get("tipos", [])}
    for t in agora["tipos"]:
        velho = tipos_antes.get(t["nome"])
        if piorou(t["linhas"], velho["linhas"] if velho else None, L["tipo_linhas"]):
            violar(t["linha"], (f"tipo {t['nome']} acima do limite cresceu: {velho['linhas']} → {t['linhas']} linhas"
                                if velho else f"tipo {t['nome']} com {t['linhas']} linhas")
                   + f" (limite {L['tipo_linhas']}): responsabilidade demais — o novo vai para um colaborador")
        if not cs or t["kind"] in ("interface_declaration", "enum_declaration"):
            continue
        papel = papel_de(t["nome"], papeis)
        limite_pub = papel["publicos"] if papel and papel.get("publicos") is not None else L["tipo_metodos_publicos"]
        if piorou(t["publicos"], velho["publicos"] if velho else None, limite_pub):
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
    metodos_antes = {_chave_metodo(m): m for m in (antes or {}).get("metodos", [])}
    papel_por_tipo = {t["nome"]: papel_de(t["nome"], papeis) for t in agora["tipos"]}
    for m in agora["metodos"]:
        velho = metodos_antes.get(_chave_metodo(m))
        nome = f"{m['dono'] + '.' if m['dono'] else ''}{m['nome']}"
        for metrica, limite, rotulo in (("linhas", L["metodo_linhas"], "linhas"),
                                        ("parametros", L["metodo_parametros"], "parâmetros"),
                                        ("complexidade", L["metodo_complexidade"], "de complexidade")):
            if piorou(m[metrica], velho[metrica] if velho else None, limite):
                if velho:
                    violar(m["linha"], f"método {nome} acima do limite piorou: {velho[metrica]} → {m[metrica]} "
                                       f"{rotulo} (limite {limite})")
                else:
                    violar(m["linha"], f"método {nome} com {m[metrica]} {rotulo} (limite {limite})")
        papel = papel_por_tipo.get(m["dono"])
        if cs and papel and papel["papel"] == "controller" and m["visibilidade"] == "public" and not m["construtor"]:
            for metrica, limite, rotulo in (("linhas", L["controller_acao_linhas"], "linhas"),
                                            ("complexidade", L["controller_acao_complexidade"], "de complexidade")):
                if piorou(m[metrica], velho[metrica] if velho else None, limite):
                    violar(m["linha"], f"ação {nome} com {m[metrica]} {rotulo} (limite {limite}): controller só "
                                       "despacha para o MediatR; regra vai para o handler")

    # ---- privados alcançáveis a partir de um ponto de entrada da própria classe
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
            nomes_antes = {m["nome"] for m in (antes or {}).get("metodos", []) if m["dono"] == dono}
            for m in metodos:
                if m["nome"] in privados and m["nome"] not in alcancados and (novo or m["nome"] not in nomes_antes):
                    violar(m["linha"], f"privado {dono}.{m['nome']} não é usado por nenhum ponto de entrada da classe: "
                                       "é outra responsabilidade (extraia) ou código morto (remova)")

    # ---- camadas (só dependências da própria solução)
    if cs and L["camadas"] and agora["namespaces"]:
        raiz_solucao, segmento = projeto_do_arquivo(caminho_norm, agora["namespaces"][0])
        camada = camada_do_segmento(segmento, camadas_nomes) if segmento else None
        if camada and raiz_solucao:
            usings_antes = set((antes or {}).get("usings", []))
            composicao = bool(RE_COMPOSICAO.search(caminho_norm))
            for u in agora["usings"]:
                if u in usings_antes or not u.startswith(raiz_solucao + "."):
                    continue
                # a camada do using é o projeto dele: o segmento logo depois da raiz da solução
                alvo = camada_do_segmento(u[len(raiz_solucao) + 1:].split(".")[0], camadas_nomes)
                if alvo in PROIBIDO.get(camada, set()) and not (camada == "apresentacao" and composicao):
                    violar(1, f"camada {camada} não pode depender de {alvo} (using {u}): dependências apontam "
                              "para dentro — dependa de uma interface do Core/Application")

    # ---- nome, pasta e um tipo por arquivo: só arquivo novo (renomear legado é contrato)
    if novo and cs:
        topo = [t for t in agora["tipos"] if t["topo"]]
        nome_arquivo = Path(caminho).stem
        if L["nome_arquivo_igual_tipo"] and topo and nome_arquivo not in {t["nome"] for t in topo}:
            violar(topo[0]["linha"], f"arquivo {Path(caminho).name} não tem tipo com o mesmo nome "
                                     f"(tipos: {', '.join(t['nome'] for t in topo)})")
        if L["um_tipo_por_arquivo"] and len(topo) > 1:
            violar(topo[1]["linha"], f"{len(topo)} tipos no mesmo arquivo ({', '.join(t['nome'] for t in topo)}): "
                                     "um por arquivo — command e handler em arquivos separados")
        if L["pasta_coerente_namespace"] and agora["namespaces"]:
            pasta = Path(caminho_norm).parent.name
            ultimo = agora["namespaces"][0].split(".")[-1]
            if pasta and ultimo.lower() != pasta.lower():
                violar(1, f"namespace {agora['namespaces'][0]} não termina na pasta '{pasta}' (IDE0130)")
    return v
