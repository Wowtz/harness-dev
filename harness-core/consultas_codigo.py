#!/usr/bin/env python3
"""consultas_codigo.py — consultas ao banco no código C#: catálogo de índices, N+1, filtro não-sargável, filtro sem
índice e o registro das consultas verificadas.

Regra do time (/reuso e validar_entrega): consulta criada ou alterada passa pela checagem; aprovada no fechamento,
entra em `.harness/consultas-verificadas.jsonl` com o hash da expressão e o dos índices das tabelas que ela usa.
Tocar o arquivo de novo só refaz a checagem da consulta que mudou — ou da verificada cujos índices mudaram depois.
N+1 é do método: só o método criado ou alterado é medido, porque o laço que repete a consulta nasce no chamador.

Sem modelo semântico do compilador, a sintaxe (tree-sitter) prova o que dá:
- consulta é uma cadeia LINQ que termina num operador que vai ao banco (ToListAsync, FirstOrDefaultAsync, Count…) e
  começa num DbSet do catálogo (`_context.Pedidos`, `Set<Pedido>()`) ou passa por operador do EF (AsNoTracking,
  Include, FromSql…) ou termina num operador assíncrono do EF. Lista em memória não é consulta;
- N+1 é acesso a dado (consulta, `SaveChanges`, método de leitura de repositório) dentro do corpo de `foreach`/`for` ou
  de lambda de iteração (`Select`, `ForEach`, `Parallel.ForEach`). `while`/`do` ficam de fora: paginação e polling
  são laços legítimos;
- não-sargável é função ou cálculo sobre a coluna no filtro (`x.Nome.ToLower() == …`, `Contains` → `LIKE '%x%'`,
  `x.Data.Year`): o banco não usa o índice mesmo quando ele existe;
- índice vem do catálogo (snapshot do EF, configuração fluente, [Index], migração, CREATE INDEX em .sql) e do que o
  humano informou em `.harness/indices-informados.json`. Entidade sem nenhuma informação de índice é DESCONHECIDA:
  o agente pergunta ao humano (FK, UK, índices) antes de tunar — nunca presume.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ARQUIVO_VERIFICADAS = "consultas-verificadas.jsonl"
ARQUIVO_INFORMADOS = "indices-informados.json"

TERMINAIS_ASSINCRONOS = {
    "ToListAsync", "ToArrayAsync", "FirstAsync", "FirstOrDefaultAsync", "SingleAsync", "SingleOrDefaultAsync",
    "LastAsync", "LastOrDefaultAsync", "AnyAsync", "AllAsync", "CountAsync", "LongCountAsync", "SumAsync", "MinAsync",
    "MaxAsync", "AverageAsync", "ToDictionaryAsync", "ToHashSetAsync", "ContainsAsync", "ForEachAsync", "LoadAsync",
    "ExecuteUpdateAsync", "ExecuteDeleteAsync", "FindAsync", "AsAsyncEnumerable"}
TERMINAIS_SINCRONOS = {
    "ToList", "ToArray", "First", "FirstOrDefault", "Single", "SingleOrDefault", "Last", "LastOrDefault", "Any", "All",
    "Count", "LongCount", "Sum", "Min", "Max", "Average", "ToDictionary", "ToHashSet", "Find", "Load", "ExecuteUpdate",
    "ExecuteDelete"}
TERMINAIS = TERMINAIS_ASSINCRONOS | TERMINAIS_SINCRONOS
# Terminal assíncrono que só o EF tem: sozinho, já prova consulta. LoadAsync/ForEachAsync existem fora do EF
# (`JObject.LoadAsync` do Newtonsoft) e só contam com outro sinal.
ASSINCRONOS_DO_EF = TERMINAIS_ASSINCRONOS - {"LoadAsync", "ForEachAsync", "AsAsyncEnumerable", "ContainsAsync"}
OPERADORES_EF = {
    "AsNoTracking", "AsNoTrackingWithIdentityResolution", "AsTracking", "Include", "ThenInclude", "AsSplitQuery",
    "AsSingleQuery", "IgnoreQueryFilters", "IgnoreAutoIncludes", "TagWith", "TagWithCallSite"}
SQL_BRUTO = {"FromSql", "FromSqlRaw", "FromSqlInterpolated", "SqlQuery", "SqlQueryRaw"}
DE_ENTIDADE = {"Set", "Query"}
PREDICADOS = {nome for base in ("Where", "First", "FirstOrDefault", "Single", "SingleOrDefault", "Last",
                                "LastOrDefault", "Any", "All", "Count", "LongCount")
              for nome in (base, base + "Async")}
ORDENACAO = {"OrderBy", "OrderByDescending", "ThenBy", "ThenByDescending"}
PAGINACAO = {"Skip", "Take"}
NAO_SARGAVEIS_METODO = {"ToLower", "ToUpper", "ToLowerInvariant", "ToUpperInvariant", "Trim", "TrimStart", "TrimEnd",
                        "Substring", "Replace", "ToString", "Contains", "EndsWith", "IndexOf", "PadLeft", "PadRight"}
SARGAVEIS_METODO = {"StartsWith", "Equals", "CompareTo"}
NAO_SARGAVEIS_PROPRIEDADE = {"Year", "Month", "Day", "Hour", "Minute", "Second", "DayOfWeek", "DayOfYear", "Length",
                             "TimeOfDay"}
ARITMETICOS = {"+", "-", "*", "/", "%"}
COMPARACOES = {"==", "!=", "<", ">", "<=", ">="}
LACOS = {"foreach_statement", "for_statement"}
ITERADORES = {"Select", "SelectMany", "ForEach", "ForEachAsync"}
FRONTEIRAS = {"method_declaration", "constructor_declaration", "local_function_statement", "class_declaration",
              "record_declaration", "struct_declaration", "property_declaration"}
RE_RECEPTOR_CONTEXTO = re.compile(r"(?i)^(?:this\.)?_?(?:db|ctx|context|contexto|dbcontext|database|banco)$|"
                                  r"(?:Context|Contexto)$")
RE_RECEPTOR_DADOS = re.compile(r"(?i)(repo|reposit|context|contexto|^_?db$|dbcontext|session|sessao|conex|connection|"
                               r"consulta|quer(?:y|ies)|dao|store|uow|unitofwork|unidade)")
RE_VERBO_LEITURA = re.compile(r"^(Obter|Buscar|Listar|Consultar|Carregar|Get|Find|List|Query|Load|Fetch|Read|Ler|"
                              r"Pesquisar|Existe|Exists|Contar|Count|Retornar|Recuperar|Selecionar|Select|Any|First|"
                              r"Single)")
DAPPER = re.compile(r"^(Query|QueryAsync|QueryFirst\w*|QuerySingle\w*|QueryMultiple\w*|ExecuteScalar\w*)$")
DIVISAO = {"AsSplitQuery", "AsSingleQuery"}
SEM_RASTREIO = {"AsNoTracking", "AsNoTrackingWithIdentityResolution", "AsTracking"}  # AsTracking: rastrear foi escolha
PROJECOES = {"Select", "SelectMany", "GroupBy", "Join", "GroupJoin", "ProjectTo", "ProjectToType"}
# Terminal que não materializa entidade (agregado, existência, escrita em lote) ou que rastreia por definição (Find).
SEM_ENTIDADE = {nome for base in ("Any", "All", "Count", "LongCount", "Sum", "Min", "Max", "Average", "Contains",
                                  "ExecuteUpdate", "ExecuteDelete", "Find", "Load")
                for nome in (base, base + "Async")}
COLECAO_EM_MEMORIA = {"ToList", "ToListAsync", "ToArray", "ToArrayAsync", "ToHashSet", "ToHashSetAsync",
                      "AsAsyncEnumerable"}
FRONTEIRA_MEMORIA = {"AsEnumerable"}  # daqui em diante a cadeia roda na aplicação
CONTAGEM = {"Count", "CountAsync", "LongCount", "LongCountAsync"}
# (operador, literal) que pergunta "existe?" com contagem; o literal à esquerda tem o operador espelhado antes.
EXISTENCIA = {(">", "0"), ("!=", "0"), (">=", "1"), ("==", "0"), ("<", "1"), ("<=", "0")}
ESPELHO = {"<": ">", ">": "<", "<=": ">=", ">=": "<=", "==": "==", "!=": "!="}
FILTRO_INCLUIDO = {"Where", "OrderBy", "OrderByDescending", "ThenBy", "ThenByDescending", "Skip", "Take"}
RE_LADO_LEITURA = re.compile(r"(QueryHandler|ConsultaHandler|Queries|Consultas|QueryService|ConsultaService|"
                             r"ReadRepository|ReadOnlyRepository|RepositorioDeLeitura|RepositorioLeitura|Leitura|"
                             r"Relatorio|Relatorios|Report|Reports|ReadModel|Projection|Projecao)$")
RE_PROPRIEDADE_COLECAO = re.compile(
    r"\b(?:I?(?:Collection|List|Enumerable|ReadOnlyCollection|ReadOnlyList|Set|ReadOnlySet)|HashSet|SortedSet|"
    r"ObservableCollection)\s*<\s*([\w.]+)\s*\??\s*>\s*\??\s+(\w+)\s*(?:\{|=>)")
ELEMENTO_PRIMITIVO = {"string", "int", "long", "short", "byte", "bool", "decimal", "double", "float", "char", "guid",
                      "datetime", "datetimeoffset", "dateonly", "timeonly", "timespan", "object", "uint", "ulong",
                      "ushort", "sbyte", "int16", "int32", "int64", "boolean", "single"}
RE_ESPACO = re.compile(r"\s+")


# ---------------------------------------------------------------- árvore
def _parser():
    from estrutura_codigo import _parser as parser
    return parser("cs")


def _texto(no, src: bytes) -> str:
    return src[no.start_byte:no.end_byte].decode("utf-8", errors="replace") if no is not None else ""


def _nos(no):
    pilha = [no]
    while pilha:
        atual = pilha.pop()
        yield atual
        pilha.extend(reversed(atual.children))


def _nome_do_metodo(funcao, src: bytes) -> tuple[str, str]:
    """(nome, argumento de tipo) de `x.Metodo<T>` ou `Metodo<T>`."""
    no = funcao.child_by_field_name("name") if funcao.type == "member_access_expression" else funcao
    if no is None:
        return "", ""
    if no.type == "generic_name":
        identificador = next((c for c in no.children if c.type == "identifier"), None)
        argumentos = next((c for c in no.children if c.type == "type_argument_list"), None)
        tipo = _texto(argumentos, src).strip("<> ") if argumentos is not None else ""
        return _texto(identificador, src), tipo.split(".")[-1]
    return _texto(no, src), ""


def cadeia(no, src: bytes) -> tuple[object, list[tuple[str, str, object]]]:
    """(raiz, passos) da cadeia que termina em `no`; passo = (tipo "metodo"|"membro", nome, nó). Da esquerda à direita."""
    passos, atual = [], no
    while atual is not None:
        if atual.type == "invocation_expression":
            funcao = atual.child_by_field_name("function")
            if funcao is None:
                break
            nome, _ = _nome_do_metodo(funcao, src)
            passos.append(("metodo", nome, atual))
            if funcao.type != "member_access_expression":
                atual = None
                break
            atual = funcao.child_by_field_name("expression")
        elif atual.type == "member_access_expression":
            passos.append(("membro", _texto(atual.child_by_field_name("name"), src), atual))
            atual = atual.child_by_field_name("expression")
        elif atual.type == "parenthesized_expression":
            atual = next((c for c in atual.children if c.type not in ("(", ")")), None)
        else:
            break
    passos.reverse()
    return atual, passos


def _contexto(no, src: bytes) -> tuple[str, str]:
    """(classe, método) que contém o nó; `<topo>` em instrução de nível superior."""
    metodo, classe = "", ""
    pai = no.parent
    while pai is not None:
        if not metodo and pai.type in ("method_declaration", "local_function_statement", "constructor_declaration",
                                       "property_declaration"):
            metodo = _texto(pai.child_by_field_name("name"), src) or pai.type
        if pai.type in ("class_declaration", "record_declaration", "struct_declaration", "interface_declaration"):
            classe = _texto(pai.child_by_field_name("name"), src)
            break
        pai = pai.parent
    return classe, metodo or "<topo>"


def _parametros_da_lambda(lambda_no, src: bytes) -> set[str]:
    parametros = lambda_no.child_by_field_name("parameters")
    if parametros is None:
        return set()
    if parametros.type == "implicit_parameter":
        return {_texto(parametros, src)}
    return {_texto(p.child_by_field_name("name"), src) for p in parametros.children if p.type == "parameter"}


def _lambdas(invocacao):
    lista = invocacao.child_by_field_name("arguments")
    for argumento in (lista.children if lista is not None else []):
        if argumento.type == "argument":
            for filho in argumento.children:
                if filho.type == "lambda_expression":
                    yield filho


def _colunas_e_funcoes(lambda_no, src: bytes) -> tuple[list[str], list[tuple[int, str]]]:
    """(colunas `p.X` usadas, ocorrências não-sargáveis) no corpo da lambda."""
    parametros = _parametros_da_lambda(lambda_no, src)
    corpo = lambda_no.child_by_field_name("body")
    colunas, ruins = [], []
    if corpo is None or not parametros:
        return colunas, ruins
    for no in _nos(corpo):
        if no.type != "member_access_expression":
            continue
        base = no.child_by_field_name("expression")
        if base is None or base.type != "identifier" or _texto(base, src) not in parametros:
            continue
        coluna = _texto(no.child_by_field_name("name"), src)
        pai = no.parent
        if pai is not None and pai.type == "member_access_expression" and pai.child_by_field_name("expression") == no:
            nome = _texto(pai.child_by_field_name("name"), src)
            chamado = pai.parent is not None and pai.parent.type == "invocation_expression"
            if chamado and nome in NAO_SARGAVEIS_METODO:
                ruins.append((pai.start_point[0] + 1, f"{_texto(pai.parent, src)} — função sobre a coluna {coluna}"))
                colunas.append(coluna)
            elif chamado and nome in SARGAVEIS_METODO:
                colunas.append(coluna)
            elif not chamado and nome in NAO_SARGAVEIS_PROPRIEDADE:
                ruins.append((pai.start_point[0] + 1, f"{_texto(pai, src)} — função sobre a coluna {coluna}"))
                colunas.append(coluna)
            continue  # navegação (p.Cliente.Nome) ou método de coleção (p.Itens.Any): não é coluna desta tabela
        colunas.append(coluna)
        if pai is not None and pai.type == "binary_expression" and _texto(pai.child_by_field_name("operator"), src) in ARITMETICOS:
            avo = pai.parent
            while avo is not None and avo.type == "parenthesized_expression":
                avo = avo.parent
            if avo is not None and avo.type == "binary_expression" and \
                    _texto(avo.child_by_field_name("operator"), src) in COMPARACOES:
                ruins.append((pai.start_point[0] + 1, f"{_texto(pai, src)} — cálculo sobre a coluna {coluna}"))
        argumento = pai if pai is not None and pai.type == "argument" else None
        chamada = argumento.parent.parent if argumento is not None and argumento.parent is not None else None
        if chamada is not None and chamada.type == "invocation_expression":
            funcao = _texto(chamada.child_by_field_name("function"), src)
            if re.match(r"^(Convert|Math)\.|^string\.(Concat|Format|Join)$", funcao):
                ruins.append((chamada.start_point[0] + 1, f"{_texto(chamada, src)} — função sobre a coluna {coluna}"))
            elif funcao.endswith("Functions.Like"):
                literal = re.search(r",\s*[@$]?\"(%[^\"]*)\"", _texto(chamada, src))
                if literal:
                    ruins.append((chamada.start_point[0] + 1, f"{_texto(chamada, src)} — LIKE começando com % na coluna {coluna}"))
    return list(dict.fromkeys(colunas)), ruins


# ---------------------------------------------------------------- consultas
def _eh_consulta(raiz, passos: list, src: bytes, dbsets: dict | None) -> tuple[bool, str | None, str | None, bool]:
    """(é consulta ao banco, entidade, dbset, sql bruto).

    Vai ao banco quando a cadeia passa por operador do EF, termina num operador assíncrono do EF, começa num DbSet do
    catálogo acessado por um contexto, ou começa em `Set<T>()`. Sem catálogo de DbSets, só os dois primeiros valem:
    `context.User.Claims.First(...)` num middleware não é consulta."""
    metodos = [nome for tipo, nome, _ in passos if tipo == "metodo"]
    entidade, dbset, acesso = None, None, None
    membros = []
    for tipo, nome, no in passos:
        if tipo == "metodo" and nome in DE_ENTIDADE:
            _, argumento = _nome_do_metodo(no.child_by_field_name("function"), src)
            entidade = argumento or None
            break
        if tipo == "membro":
            membros.append((nome, no))
    if entidade is None and membros:
        dbset, acesso = next(((n, no) for n, no in membros if n in (dbsets or {})), membros[0])
        entidade = (dbsets or {}).get(dbset)
    receptor = _texto(raiz, src) if raiz is not None else ""
    chamada_estatica = raiz is not None and raiz.type == "identifier" and receptor[:1].isupper() and len(passos) == 1
    do_ef = bool(set(metodos) & (OPERADORES_EF | SQL_BRUTO)) or bool(
        metodos and metodos[-1] in ASSINCRONOS_DO_EF and not chamada_estatica)
    dono_do_dbset = _texto(acesso.child_by_field_name("expression"), src) if acesso is not None else ""
    de_dbset = dbset is not None and dbset in (dbsets or {}) and bool(RE_RECEPTOR_CONTEXTO.search(dono_do_dbset))
    por_set = any(n in DE_ENTIDADE for n in metodos) and entidade is not None
    if not (do_ef or de_dbset or por_set):
        return False, None, None, False
    if dbset == "Database":
        entidade, dbset = None, None
    return True, entidade, dbset, bool(set(metodos) & SQL_BRUTO)


def _navegacoes_incluidas(passos: list, src: bytes) -> list[str]:
    """Caminhos de navegação carregados por Include/ThenInclude ("Itens", "Itens.Fotos"), sem repetição."""
    caminhos, atual = [], []
    for tipo, nome, passo in passos:
        if tipo != "metodo" or nome not in ("Include", "ThenInclude"):
            continue
        segmentos = []
        lista = passo.child_by_field_name("arguments")
        argumento = next((c for c in (lista.children if lista is not None else []) if c.type == "argument"), None)
        valor = argumento.named_children[-1] if argumento is not None and argumento.named_children else None
        if valor is not None and valor.type == "lambda_expression":
            corpo = valor.child_by_field_name("body")
            while corpo is not None and corpo.type == "invocation_expression":  # Include filtrado: o.Itens.Where(...)
                funcao = corpo.child_by_field_name("function")
                if funcao is None or funcao.type != "member_access_expression" or \
                        _texto(funcao.child_by_field_name("name"), src) not in FILTRO_INCLUIDO:
                    break
                corpo = funcao.child_by_field_name("expression")
            while corpo is not None and corpo.type == "member_access_expression":
                segmentos.insert(0, _texto(corpo.child_by_field_name("name"), src))
                corpo = corpo.child_by_field_name("expression")
        elif valor is not None and valor.type in ("string_literal", "verbatim_string_literal"):
            segmentos = [x for x in _texto(valor, src).strip('@"').split(".") if x]
        elif valor is not None and valor.type == "invocation_expression" and \
                _texto(valor.child_by_field_name("function"), src) == "nameof":
            segmentos = [_texto(valor, src)[len("nameof("):-1].split(".")[-1].strip()]
        if not segmentos:
            continue
        atual = (atual if nome == "ThenInclude" else []) + segmentos
        for i in range(1, len(atual) + 1):
            caminho = ".".join(atual[:i])
            if caminho not in caminhos:
                caminhos.append(caminho)
    return caminhos


def _lado_de_leitura(no, src: bytes, classe: str) -> bool:
    """Consulta do lado de leitura: classe de query/relatório, ou método que recebe uma *Query/*Consulta."""
    if RE_LADO_LEITURA.search(classe or ""):
        return True
    pai = no.parent
    while pai is not None and pai.type not in ("method_declaration", "local_function_statement"):
        pai = pai.parent
    parametros = pai.child_by_field_name("parameters") if pai is not None else None
    primeiro = next((p for p in (parametros.children if parametros is not None else []) if p.type == "parameter"), None)
    tipo = re.sub(r"<.*$", "", _texto(primeiro.child_by_field_name("type"), src) if primeiro is not None else "")
    return bool(re.search(r"(Query|Consulta)$", tipo.split(".")[-1]))


def _subir_resultado(no):
    """O nó que carrega o resultado da consulta: sobe por await e parênteses."""
    atual = no
    while atual.parent is not None and atual.parent.type in ("await_expression", "parenthesized_expression"):
        atual = atual.parent
    return atual


def _contagem_para_existir(no, src: bytes) -> bool:
    resultado = _subir_resultado(no)
    comparacao = resultado.parent
    if comparacao is None or comparacao.type != "binary_expression":
        return False
    operador = _texto(comparacao.child_by_field_name("operator"), src)
    esquerda, direita = comparacao.child_by_field_name("left"), comparacao.child_by_field_name("right")
    if esquerda == resultado:
        return (operador, _texto(direita, src).strip()) in EXISTENCIA
    return (ESPELHO.get(operador, operador), _texto(esquerda, src).strip()) in EXISTENCIA


def _operacao_em_memoria(invocacao, src: bytes) -> str | None:
    funcao = invocacao.child_by_field_name("function") if invocacao is not None else None
    if invocacao is None or invocacao.type != "invocation_expression" or funcao is None or \
            funcao.type != "member_access_expression":
        return None
    nome, _ = _nome_do_metodo(funcao, src)
    com_lambda = any(True for _ in _lambdas(invocacao))
    if (nome in PREDICADOS and com_lambda) or nome in ORDENACAO or nome in PAGINACAO:
        return nome
    return None


def _filtro_em_memoria(no, passos: list, src: bytes, terminal: str) -> str | None:
    """O que filtra, ordena ou pagina depois que a consulta já trouxe as linhas: depois do AsEnumerable, encadeado
    no resultado do ToList, ou na variável que guardou o resultado, no mesmo método."""
    passou = False
    for tipo, nome_passo, passo in passos:
        if tipo != "metodo":
            continue
        if nome_passo in FRONTEIRA_MEMORIA:
            passou = True
            continue
        feito = _operacao_em_memoria(passo, src) if passou else None
        if feito:
            return f"{feito} depois do AsEnumerable"
    if terminal not in COLECAO_EM_MEMORIA:
        return None
    resultado = _subir_resultado(no)
    acesso = resultado.parent
    if acesso is not None and acesso.type == "member_access_expression" and acesso.child_by_field_name("expression") == resultado:
        feito = _operacao_em_memoria(acesso.parent, src)
        if feito:
            return f"{feito} sobre o resultado do {terminal}"
    declarador = resultado.parent
    if declarador is not None and declarador.type == "variable_declarator":
        variavel = _texto(declarador.child_by_field_name("name"), src)
        corpo = _corpo_do_metodo(declarador)
        for interno in (_nos(corpo) if corpo is not None else []):
            if interno.type != "invocation_expression" or interno.start_byte < declarador.end_byte:
                continue
            funcao = interno.child_by_field_name("function")
            if funcao is not None and funcao.type == "member_access_expression" and \
                    _texto(funcao.child_by_field_name("expression"), src) == variavel:
                feito = _operacao_em_memoria(interno, src)
                if feito:
                    return f"{feito} em {variavel}, que guardou o resultado do {terminal}"
    return None


ESCOPOS_DE_METODO = ("method_declaration", "local_function_statement", "constructor_declaration")


def _corpo_do_metodo(no):
    metodo = no.parent
    while metodo is not None and metodo.type not in ESCOPOS_DE_METODO:
        metodo = metodo.parent
    return metodo.child_by_field_name("body") if metodo is not None else None


def _valor_inicial(declarador):
    filhos = list(declarador.children)
    igual = next((i for i, c in enumerate(filhos) if c.type == "="), None)
    valor = filhos[igual + 1] if igual is not None and igual + 1 < len(filhos) else None
    if valor is not None and valor.type == "equals_value_clause":
        valor = valor.named_children[0] if valor.named_children else None
    return valor


def _sem_envoltorio(no):
    while no is not None and no.type in ("cast_expression", "parenthesized_expression"):
        no = no.child_by_field_name("value") if no.type == "cast_expression" else next(iter(no.named_children), None)
    return no


def _composicao(no, raiz, src: bytes, profundidade: int = 0) -> tuple[object, list, str]:
    """Consulta montada numa variável local do método: `var q = db.Pedidos.Where(...)`, `if (...) q = q.Where(...)`
    e o terminal em `q`. Devolve (raiz, passos, texto) do que a variável acumulou antes do terminal — o inicializador
    e cada reatribuição, em ordem (filtro condicional conta: é coluna que o banco pode receber); (None, [], "") quando
    a raiz não é variável local, ou quando o que ela guarda já foi materializado (ToList: aí é memória)."""
    if raiz is None or raiz.type != "identifier" or profundidade > 2:
        return None, [], ""
    nome = _texto(raiz, src)
    corpo = _corpo_do_metodo(no)
    origem, passos, partes = None, [], []
    for interno in (_nos(corpo) if corpo is not None else []):
        if interno.start_byte >= no.start_byte:
            break
        if interno.type == "variable_declarator" and _texto(interno.child_by_field_name("name"), src) == nome:
            valor = _valor_inicial(interno)
        elif interno.type == "assignment_expression" and _texto(interno.child_by_field_name("left"), src) == nome \
                and _texto(interno.child_by_field_name("operator"), src) == "=":
            valor = interno.child_by_field_name("right")
        else:
            continue
        if valor is None:
            continue
        r, p = cadeia(_sem_envoltorio(valor), src)
        if r is not None and r.type == "identifier" and _texto(r, src) == nome:
            passos += p
        else:
            anterior, previos, _ = _composicao(valor, r, src, profundidade + 1)
            origem, passos = (anterior, previos + p) if anterior is not None else (r, list(p))
        partes.append(_texto(valor, src))
    if origem is None or any(tipo == "metodo" and n in TERMINAIS for tipo, n, _ in passos):
        return None, [], ""
    return origem, passos, ";".join(partes)


def consultas(texto: str, dbsets: dict | None = None) -> list[dict]:
    """Toda consulta ao banco do arquivo: método, linha, texto normalizado, hash, entidade, colunas filtradas e
    ordenadas, paginação, ocorrências não-sargáveis e as formas que custam caro (Include de coleções, leitura
    rastreada, contagem para saber se existe, filtro depois de trazer as linhas)."""
    src = texto.encode("utf-8")
    raiz_arvore = _parser().parse(src).root_node
    achadas = []
    for no in _nos(raiz_arvore):
        if no.type != "invocation_expression":
            continue
        funcao = no.child_by_field_name("function")
        if funcao is None or funcao.type != "member_access_expression":
            continue
        nome, _ = _nome_do_metodo(funcao, src)
        if nome not in TERMINAIS:
            continue
        raiz, passos = cadeia(no, src)
        anteriores = [n for tipo, n, _ in passos[:-1] if tipo == "metodo"]
        if any(n in TERMINAIS for n in anteriores):
            continue  # depois do primeiro terminal a cadeia está em memória; o terminal de dentro é a consulta
        eh, entidade, dbset, sql = _eh_consulta(raiz, passos, src, dbsets)
        composta, texto_previo = False, ""
        if not (entidade or dbset):
            origem, previos, texto_previo = _composicao(no, raiz, src)
            composta = origem is not None and any(_eh_consulta(origem, previos + passos, src, dbsets)[1:3])
            if composta:
                raiz, passos = origem, previos + passos
                eh, entidade, dbset, sql = _eh_consulta(raiz, passos, src, dbsets)
        if not eh:
            continue
        filtros, ordem, ruins = [], [], []
        no_banco = []
        for tipo, metodo, passo in passos:
            if tipo != "metodo":
                continue
            if metodo in FRONTEIRA_MEMORIA:
                break  # depois do AsEnumerable nada é SQL: não conta como filtro nem como função sobre coluna
            no_banco.append(metodo)
            for lambda_no in _lambdas(passo):
                colunas, nao_sarg = _colunas_e_funcoes(lambda_no, src)
                if metodo in PREDICADOS:
                    filtros += colunas
                    ruins += nao_sarg
                elif metodo in ORDENACAO:
                    ordem += colunas
        classe, metodo = _contexto(no, src)
        normalizado = RE_ESPACO.sub("", (texto_previo if composta else "") + _texto(no, src))
        paginada = any(n in PAGINACAO for n in no_banco)
        # só a cadeia que nasce no DbSet mostra o rastreio: `repositorio.FirstOrDefaultAsync(spec)` decide no spec
        rastreada = bool(dbset or entidade) and not (set(no_banco) & (SEM_RASTREIO | PROJECOES)) and \
            nome not in SEM_ENTIDADE
        em_memoria = None if (filtros or paginada) else _filtro_em_memoria(no, passos, src, nome)
        achadas.append({
            "dono": classe, "metodo": metodo, "linha": no.start_point[0] + 1, "texto": _texto(no, src)[:300],
            "hash": hashlib.sha256(normalizado.encode("utf-8")).hexdigest()[:16], "entidade": entidade,
            "dbset": dbset, "sql_bruto": sql, "filtros": list(dict.fromkeys(filtros)),
            "ordem": list(dict.fromkeys(ordem)), "paginada": paginada, "terminal": nome, "nao_sargavel": ruins,
            "includes": _navegacoes_incluidas(passos, src), "divisao": bool(set(no_banco) & DIVISAO),
            "rastreada": rastreada, "lado_leitura": _lado_de_leitura(no, src, classe),
            "contagem_existencia": nome in CONTAGEM and _contagem_para_existir(no, src),
            "em_memoria": em_memoria, "ignora_filtros": _ignorados_na_cadeia(passos, src)})
    return achadas


def _nome_de_filtro(no, src: bytes) -> dict | None:
    """Elemento do `IgnoreQueryFilters([...])`: texto (ou `nameof`) é o nome; constante só a execução conhece o valor."""
    if no.type in ("string_literal", "verbatim_string_literal"):
        return {"nome": _literal(_texto(no, src)), "literal": True}
    if no.type == "invocation_expression" and _texto(no.child_by_field_name("function"), src) == "nameof":
        return {"nome": re.findall(r"\w+", _texto(no, src))[-1], "literal": True}
    if no.type in ("identifier", "member_access_expression"):
        return {"nome": _texto(no, src).split(".")[-1].strip(), "literal": False}
    return None


def _ignorados_na_cadeia(passos, src: bytes):
    """False sem IgnoreQueryFilters; True com ele sem argumento (desliga todos) ou com lista que só a execução conhece;
    EF Core 10 `IgnoreQueryFilters(["Nome", Filtros.Outro])` → os nomes, que desligam só esses filtros."""
    resultado = False
    for tipo, metodo, passo in passos:
        if tipo != "metodo" or metodo != "IgnoreQueryFilters":
            continue
        lista = passo.child_by_field_name("arguments")
        argumentos = [a for a in (lista.children if lista is not None else []) if a.type == "argument"]
        if not argumentos:
            return True
        elementos = []
        for argumento in argumentos:
            valor = argumento.named_children[-1] if argumento.named_children else None
            inicial = valor.child_by_field_name("initializer") if valor is not None else None
            conteiner = valor if valor is not None and valor.type == "collection_expression" else inicial
            if conteiner is None and valor is not None and valor.type == "implicit_array_creation_expression":
                conteiner = next((f for f in valor.named_children if f.type == "initializer_expression"), None)
            if conteiner is None:
                return True
            for item in conteiner.named_children:
                no = item.named_children[0] if item.type in ("collection_element", "expression_element") and \
                    item.named_children else item
                if no.type == "expression_element" and no.named_children:
                    no = no.named_children[0]
                nome = _nome_de_filtro(no, src)
                if nome is None:
                    return True
                elementos.append(nome)
        resultado = (resultado or []) + elementos
    return resultado


def colecoes_do_fonte(texto: str) -> set[str]:
    """Nomes de propriedade cujo tipo é coleção de classe (ICollection<Item> Itens): candidatos a navegação."""
    return {nome for elemento, nome in RE_PROPRIEDADE_COLECAO.findall(texto)
            if elemento.split(".")[-1].lower() not in ELEMENTO_PRIMITIVO}


def formas_caras(consulta: dict, colecoes: set[str] | None, fatos: dict | None = None) -> list[str]:
    """Mensagens do que a consulta faz de caro e tem conserto no próprio código. `colecoes` vem do catálogo
    (None: catálogo antigo, a explosão cartesiana não é avaliada); `fatos` diz o que vale no repositório inteiro."""
    fatos = fatos or {}
    onde = f"{consulta['dono']}.{consulta['metodo']}".strip(".")
    achados = []
    if colecoes is not None and not consulta.get("divisao") and not fatos.get("split_global"):
        carregadas = [c for c in consulta.get("includes", []) if c.split(".")[-1] in colecoes]
        if len(carregadas) >= 2:
            achados.append(f"explosão cartesiana em {onde}: Include de {len(carregadas)} coleções ({', '.join(carregadas)}) "
                           "numa consulta só — o JOIN multiplica as linhas; AsSplitQuery() ou projete (Select) só o que "
                           "a tela usa")
    if consulta.get("rastreada") and consulta.get("lado_leitura") and not fatos.get("notracking_global"):
        achados.append(f"leitura rastreada em {onde}: o lado de leitura materializa entidade com change tracking — "
                       "AsNoTracking() ou projete para DTO (Select)")
    if consulta.get("contagem_existencia"):
        achados.append(f"contagem para saber se existe em {onde}: {consulta['terminal']} percorre todas as linhas — "
                       f"{'AnyAsync' if consulta['terminal'].endswith('Async') else 'Any'}() para no primeiro")
    if consulta.get("em_memoria"):
        achados.append(f"filtro em memória em {onde}: {consulta['em_memoria']} — o banco devolveu a tabela inteira e o "
                       "filtro rodou na aplicação; mova o Where/OrderBy/Take para antes do ToList")
    return achados


def consultas_alteradas(atual: list[dict], anterior: list[dict] | None) -> list[dict]:
    """Consultas criadas ou alteradas: o hash da expressão não existia na versão anterior do arquivo."""
    antes = {c["hash"] for c in (anterior or [])}
    return [c for c in atual if c["hash"] not in antes]


# ---------------------------------------------------------------- N+1
def _no_corpo_de_laco(no, src: bytes, dbsets: dict | None) -> str | None:
    """'laço' / 'iteração' / 'paralelo' quando o nó roda uma vez por item; None fora de laço."""
    filho, pai = no, no.parent
    while pai is not None and pai.type not in FRONTEIRAS:
        if pai.type in LACOS:
            corpo = pai.child_by_field_name("body")
            if corpo is not None and corpo.start_byte <= no.start_byte < corpo.end_byte:
                return "laço"
        if pai.type == "lambda_expression" and filho == pai.child_by_field_name("body"):
            argumento = pai.parent
            chamada = argumento.parent.parent if argumento is not None and argumento.parent is not None else None
            if chamada is not None and chamada.type == "invocation_expression":
                funcao = chamada.child_by_field_name("function")
                nome, _ = _nome_do_metodo(funcao, src) if funcao is not None else ("", "")
                texto_funcao = _texto(funcao, src)
                raiz, passos = cadeia(chamada, src)
                em_consulta = _eh_consulta(raiz, passos, src, dbsets)[0] if nome in ITERADORES else False
                if texto_funcao.startswith("Parallel."):
                    return "paralelo"
                if nome in ITERADORES and not em_consulta:
                    acima = chamada.parent
                    while acima is not None and acima.type in ("argument", "argument_list"):
                        acima = acima.parent
                    if acima is not None and acima.type == "invocation_expression" and \
                            _texto(acima.child_by_field_name("function"), src).endswith("WhenAll"):
                        return "paralelo"
                    return "iteração"
        filho, pai = pai, pai.parent
    return None


def _acesso_a_dados(no, src: bytes, dbsets: dict | None) -> str | None:
    """'consulta' / 'savechanges' / 'repositorio' quando a invocação vai ao banco; None caso contrário."""
    funcao = no.child_by_field_name("function")
    if funcao is None:
        return None
    nome, _ = _nome_do_metodo(funcao, src)
    if nome in ("SaveChanges", "SaveChangesAsync"):
        return "savechanges"
    if funcao.type != "member_access_expression":
        return None
    if nome in TERMINAIS:
        raiz, passos = cadeia(no, src)
        anteriores = [n for tipo, n, _ in passos[:-1] if tipo == "metodo"]
        if not any(n in TERMINAIS for n in anteriores) and _eh_consulta(raiz, passos, src, dbsets)[0]:
            return "consulta"
        return None
    receptor = _texto(funcao.child_by_field_name("expression"), src).split(".")[-1]
    if DAPPER.match(nome) and re.search(r"(?i)conn|conex|connection|^_?db$", receptor):
        return "consulta"
    if nome in ("Commit", "CommitAsync", "Salvar", "SalvarAsync", "SaveAsync") and \
            re.search(r"(?i)uow|unitofwork|unidade|context|contexto|^_?db$", receptor):
        return "savechanges"
    if nome in ("Send", "SendAsync") and re.search(r"(?i)mediat|sender", receptor) and \
            re.search(r"\w(?:Query|Consulta)\b", _texto(no.child_by_field_name("arguments"), src)):
        return "repositorio"
    aguardada = no.parent is not None and no.parent.type == "await_expression"
    if aguardada and RE_RECEPTOR_DADOS.search(receptor) and RE_VERBO_LEITURA.match(nome):
        return "repositorio"
    return None


MENSAGENS_N1 = {
    "consulta": "consulta ao banco {onde} (N+1): traga tudo numa consulta só — `Where(x => ids.Contains(x.Id))`, "
                "projeção com a navegação ou `Include` ao carregar para alterar",
    "repositorio": "leitura de dado (repositório ou query no mediator) {onde} (N+1): peça a lista de uma vez "
                   "(método ou query que recebe os ids)",
    "savechanges": "SaveChanges {onde}: um commit por comando — junte as mudanças e salve uma vez no fim",
}


def n_mais_um(texto: str, metodos: set[tuple[str, str]] | None = None,
              dbsets: dict | None = None) -> list[tuple[int, str]]:
    """[(linha, mensagem)] de acesso a dado repetido por item. `metodos`: só os (classe, método) criados ou alterados."""
    src = texto.encode("utf-8")
    raiz = _parser().parse(src).root_node
    achados = {}
    for no in _nos(raiz):
        if no.type != "invocation_expression":
            continue
        tipo = _acesso_a_dados(no, src, dbsets)
        if tipo is None:
            continue
        if metodos is not None and _contexto(no, src) not in metodos:
            continue
        onde = _no_corpo_de_laco(no, src, dbsets)
        if onde is None:
            continue
        descricao = {"laço": "dentro de laço", "iteração": "dentro de Select/ForEach (um por item)",
                     "paralelo": "em paralelo (Task.WhenAll/Parallel) sobre o mesmo contexto — além do N+1, o DbContext "
                                 "não aceita duas operações ao mesmo tempo"}[onde]
        mensagem = MENSAGENS_N1[tipo].format(onde=descricao)
        achados.setdefault(no.start_point, f"{mensagem}: {RE_ESPACO.sub(' ', _texto(no, src))[:120]}")
    return [(linha + 1, mensagem) for (linha, _), mensagem in sorted(achados.items())]


MEMBROS_COM_CODIGO = ("method_declaration", "constructor_declaration", "local_function_statement", "property_declaration")


def metodos_alterados(atual: str, anterior: str | None) -> set[tuple[str, str]]:
    """(classe, método) cujo texto mudou ou que não existia; arquivo novo devolve todos.

    Código fora de método (inicializador de campo, instrução de nível superior) entra como `<topo>` da classe e conta
    como alterado quando o que sobra do arquivo, tirados os métodos, mudou."""
    def textos(fonte: str) -> dict[tuple[str, str], str]:
        src = fonte.encode("utf-8")
        resultado: dict[tuple[str, str], str] = {}
        faixas, classes = [], {""}
        for no in _nos(_parser().parse(src).root_node):
            if no.type in MEMBROS_COM_CODIGO:
                chave = (_contexto(no, src)[0], _texto(no.child_by_field_name("name"), src) or no.type)
                resultado[chave] = resultado.get(chave, "") + RE_ESPACO.sub("", _texto(no, src))
                faixas.append((no.start_byte, no.end_byte))
            elif no.type in ("class_declaration", "record_declaration", "struct_declaration"):
                classes.add(_texto(no.child_by_field_name("name"), src))
        resto, inicio = [], 0
        for comeco, fim in sorted(faixas):
            if comeco >= inicio:
                resto.append(src[inicio:comeco])
                inicio = fim
        resto.append(src[inicio:])
        corpo_topo = RE_ESPACO.sub("", b"".join(resto).decode("utf-8", errors="replace"))
        for classe in classes:
            resultado[(classe, "<topo>")] = corpo_topo
        return resultado
    agora = textos(atual)
    antes = textos(anterior) if anterior is not None else {}
    return {chave for chave, corpo in agora.items() if antes.get(chave) != corpo}


# ---------------------------------------------------------------- índices: leitura das fontes
def _bloco(texto: str, abre: int) -> tuple[int, int]:
    """(início, fim) do bloco cujo `{` está em `abre`, pela contagem de chaves."""
    profundidade = 0
    for i in range(abre, len(texto)):
        if texto[i] == "{":
            profundidade += 1
        elif texto[i] == "}":
            profundidade -= 1
            if profundidade == 0:
                return abre, i
    return abre, len(texto)


def _parenteses(texto: str, abre: int) -> str:
    profundidade = 0
    for i in range(abre, len(texto)):
        if texto[i] == "(":
            profundidade += 1
        elif texto[i] == ")":
            profundidade -= 1
            if profundidade == 0:
                return texto[abre + 1:i]
    return texto[abre + 1:]


def _colunas_do_argumento(argumento: str) -> list[str]:
    """Colunas de `"A", "B"`, `nameof(X.A)`, `x => x.A` ou `x => new { x.A, x.B }`."""
    literais = re.findall(r"\"(\w+)\"", argumento)
    nomes = re.findall(r"nameof\(\s*(?:[\w.]+\.)?(\w+)\s*\)", argumento)
    lambda_m = re.match(r"\s*\(?\s*(\w+)\s*\)?\s*=>(.*)$", argumento, re.S)
    lambdas = re.findall(rf"\b{re.escape(lambda_m.group(1))}\.(\w+)", lambda_m.group(2)) if lambda_m else []
    return list(dict.fromkeys(lambdas or nomes or literais))


def _linha(texto: str, pos: int) -> int:
    return texto.count("\n", 0, pos) + 1


def _sem_blocos_aninhados(corpo: str) -> str:
    """Tira os blocos de tipo próprio (OwnsOne/OwnsMany e afins) de dentro do bloco da entidade."""
    resultado, i = [], 0
    for m in re.finditer(r"=>\s*\{", corpo):
        if m.start() < i:
            continue
        inicio, fim = _bloco(corpo, m.end() - 1)
        resultado.append(corpo[i:m.start()])
        i = fim + 1
    resultado.append(corpo[i:])
    return "".join(resultado)


def _comandos(corpo: str, objeto: str) -> list[tuple[str, str]]:
    """[(comando, texto do comando)] de `objeto.Comando(...)...;` num bloco."""
    comandos = []
    for m in re.finditer(rf"\b{re.escape(objeto)}\s*\.\s*(\w+)\s*\(", corpo):
        fim = corpo.find(";", m.end())
        comandos.append((m.group(1), corpo[m.start():fim if fim > 0 else len(corpo)]))
    return comandos


def _do_snapshot(rel: str, texto: str) -> list[dict]:
    entradas = []
    for m in re.finditer(r"\.Entity\(\s*\"([\w.#]+)\"\s*,\s*(\w+)\s*=>\s*\{", texto):
        if "#" in m.group(1):
            continue
        entidade, objeto = m.group(1).split(".")[-1], m.group(2)
        inicio, fim = _bloco(texto, m.end() - 1)
        corpo = _sem_blocos_aninhados(texto[inicio + 1:fim])
        linha = _linha(texto, m.start())
        for comando, trecho in _comandos(corpo, objeto):
            argumento = _parenteses(trecho, trecho.find("("))
            colunas = re.findall(r"\"(\w+)\"", argumento)
            if comando == "HasKey" and colunas:
                entradas.append({"entidade": entidade, "tipo": "chave", "colunas": colunas})
            elif comando == "HasIndex" and colunas:
                nome = re.search(r"HasDatabaseName\(\s*\"([^\"]+)\"", trecho)
                entradas.append({"entidade": entidade, "tipo": "indice", "colunas": colunas,
                                 "unico": ".IsUnique()" in trecho.replace(" ", ""),
                                 "nome": nome.group(1) if nome else None, **_filtro_do_indice(trecho)})
            elif comando == "HasAlternateKey" and colunas:
                entradas.append({"entidade": entidade, "tipo": "uk", "colunas": colunas})
            elif comando == "ToTable" and colunas:
                entradas.append({"entidade": entidade, "tipo": "tabela", "tabela": colunas[0]})
            elif comando in ("HasOne", "HasMany"):
                fk = re.search(r"HasForeignKey\(\s*([^)]*)\)", trecho)
                alvo = re.findall(r"\"([\w.]+)\"", argumento)
                if fk:
                    cols = re.findall(r"\"(\w+)\"", fk.group(1))
                    if comando == "HasOne" and cols:
                        entradas.append({"entidade": entidade, "tipo": "fk", "colunas": cols, "indexado": False,
                                         "para": alvo[0].split(".")[-1] if alvo else None})
                    elif comando == "HasMany" and cols and alvo:
                        entradas.append({"entidade": alvo[0].split(".")[-1], "tipo": "fk", "colunas": cols,
                                         "indexado": False, "para": entidade})
        for entrada in entradas:
            entrada.setdefault("fonte", "snapshot")
            entrada.setdefault("arquivo", rel)
            entrada.setdefault("linha", linha)
    return entradas


def _entidade_no_ponto(texto: str, pos: int) -> str | None:
    anteriores = list(re.finditer(r"Entity\s*<\s*([\w.]+)\s*>", texto[:pos]))
    if anteriores:
        return anteriores[-1].group(1).split(".")[-1]
    m = re.search(r"(?:IEntityTypeConfiguration|EntityTypeBuilder)\s*<\s*([\w.]+)\s*>", texto)
    return m.group(1).split(".")[-1] if m else None


def _literal(literal: str) -> str:
    """Conteúdo de um literal C# (`"..."` com `\\"` ou `@"..."` com `""`)."""
    if literal.startswith("@"):
        return literal[2:-1].replace('""', '"')
    return re.sub(r"\\(.)", r"\1", literal[1:-1])


def _filtro_do_indice(trecho: str) -> dict:
    """{"filtro": condição} do `.HasFilter("...")` do índice; vazio sem filtro (ou com HasFilter(null))."""
    m = re.search(r"\.HasFilter\s*\(\s*(@?\"(?:[^\"\\]|\\.|\"\")*\")\s*\)", trecho)
    return {"filtro": _literal(m.group(1))} if m else {}


RE_PARAMETRO_DE_TIPO = re.compile(r"^T(?:[A-Z]\w*)?$")


def _filtros_globais(rel: str, texto: str) -> list[dict]:
    """`HasQueryFilter(x => ...)` por entidade: a condição e as colunas que ela usa (`x.Coluna`, EF.Property)."""
    entradas = []
    for m in re.finditer(r"\.HasQueryFilter\s*\(", texto):
        entidade = _entidade_no_ponto(texto, m.start())
        if not entidade or RE_PARAMETRO_DE_TIPO.match(entidade):
            continue  # filtro montado para um T genérico: a entidade só o código em execução diz
        bruto = _parenteses(texto, m.end() - 1)
        nome_m = RE_NOME_DO_FILTRO.match(bruto)  # EF 10: filtro nomeado
        argumento = bruto[nome_m.end():] if nome_m else bruto
        lambda_m = re.match(r"\s*\(?\s*(?:[\w.<>]+\s+)?(\w+)\s*\)?\s*=>(.*)$", argumento, re.S)
        corpo = lambda_m.group(2) if lambda_m else argumento
        colunas = []
        if lambda_m:
            parametro = re.escape(lambda_m.group(1))
            colunas = re.findall(rf"\b{parametro}\s*\.\s*(\w+)", corpo) + re.findall(
                rf"EF\s*\.\s*Property\s*<[^>]*>\s*\(\s*{parametro}\s*,\s*\"(\w+)\"", corpo)
        entrada = {"entidade": entidade, "tipo": "filtro-global", "condicao": RE_ESPACO.sub(" ", corpo).strip()[:200],
                   "colunas": list(dict.fromkeys(colunas)), "fonte": "configuracao", "arquivo": rel,
                   "linha": _linha(texto, m.start())}
        if nome_m:
            entrada.update(_nome_declarado(nome_m.group(1)))
        entradas.append(entrada)
    return entradas


RE_NOME_DO_FILTRO = re.compile(r'\s*(@?"(?:[^"\\]|\\.|"")*"|nameof\s*\(\s*[\w.]+\s*\)|[A-Za-z_][\w.]*)\s*,')


def _nome_declarado(expressao: str) -> dict:
    """{"nome", "nome_literal"} do primeiro argumento do `HasQueryFilter("Nome", ...)` do EF Core 10."""
    if expressao.lstrip("@").startswith('"'):
        return {"nome": _literal(expressao), "nome_literal": True}
    if expressao.startswith("nameof"):
        return {"nome": re.findall(r"\w+", expressao)[-1], "nome_literal": True}
    return {"nome": expressao.split(".")[-1], "nome_literal": False}


def filtros_sobrescritos(rel: str, texto: str) -> list[dict]:
    """HasQueryFilter sem nome que vem depois de outro, sem nome, na mesma entidade do mesmo arquivo: o EF Core guarda só
    o último (a documentação: "overwrites any previous filter"), e o anterior some sem aviso."""
    vistos, achados = {}, []
    for filtro in _filtros_globais(rel, texto):
        if filtro.get("nome"):
            continue
        anterior = vistos.get(filtro["entidade"])
        if anterior:
            achados.append({**filtro, "substitui": anterior})
        vistos[filtro["entidade"]] = filtro
    return achados


def _da_configuracao(rel: str, texto: str) -> list[dict]:
    entradas = []
    for m in re.finditer(r"\.(HasKey|HasIndex|HasAlternateKey|ToTable|HasOne)\s*(?:<\s*([\w.]+)\s*>)?\s*\(", texto):
        comando, generico = m.group(1), m.group(2)
        entidade = _entidade_no_ponto(texto, m.start())
        if not entidade:
            continue
        argumento = _parenteses(texto, m.end() - 1)
        fim = texto.find(";", m.end())
        trecho = texto[m.start():fim if fim > 0 else len(texto)]
        base = {"entidade": entidade, "fonte": "configuracao", "arquivo": rel, "linha": _linha(texto, m.start())}
        if comando == "ToTable":
            nome = re.search(r"\"(\w+)\"", argumento)
            if nome:
                entradas.append({**base, "tipo": "tabela", "tabela": nome.group(1)})
            continue
        if comando == "HasOne":
            fk = re.search(r"\.HasForeignKey\s*(?:<\s*([\w.]+)\s*>)?\s*\(", trecho)
            if fk:
                colunas = _colunas_do_argumento(_parenteses(trecho, fk.end() - 1))
                dono = (fk.group(1) or entidade).split(".")[-1]
                if colunas:
                    entradas.append({**base, "entidade": dono, "tipo": "fk", "colunas": colunas, "indexado": True})
            continue
        colunas = _colunas_do_argumento(argumento)
        if not colunas:
            continue
        tipo = {"HasKey": "chave", "HasIndex": "indice", "HasAlternateKey": "uk"}[comando]
        nome = re.search(r"HasDatabaseName\(\s*\"([^\"]+)\"", trecho)
        entradas.append({**base, "tipo": tipo, "colunas": colunas,
                         "unico": ".IsUnique(" in trecho.replace(" ", ""), "nome": nome.group(1) if nome else None,
                         **_filtro_do_indice(trecho)})
    for m in re.finditer(r"\[\s*Index\s*\(([^\]]*)\)\s*\]", texto):
        classe = re.search(r"\bclass\s+(\w+)", texto[m.end():])
        colunas = re.findall(r"nameof\(\s*(?:[\w.]+\.)?(\w+)\s*\)", m.group(1)) or re.findall(r"\"(\w+)\"", m.group(1))
        if classe and colunas:
            entradas.append({"entidade": classe.group(1), "tipo": "indice", "colunas": colunas,
                             "unico": bool(re.search(r"IsUnique\s*=\s*true", m.group(1))), "nome": None,
                             "fonte": "atributo", "arquivo": rel, "linha": _linha(texto, m.start())})
    for m in re.finditer(r"\[\s*Key\s*\]\s*(?:\[[^\]]*\]\s*)*(?:public|internal|protected|private)[^{;=]*?\b(\w+)\s*\{", texto):
        classes = list(re.finditer(r"\bclass\s+(\w+)", texto[:m.start()]))
        if classes:
            entradas.append({"entidade": classes[-1].group(1), "tipo": "chave", "colunas": [m.group(1)],
                             "fonte": "atributo", "arquivo": rel, "linha": _linha(texto, m.start())})
    return entradas


def _da_migracao(rel: str, texto: str) -> list[dict]:
    entradas = []
    for m in re.finditer(r"\.(CreateIndex|DropIndex|CreateTable)\s*\(", texto):
        argumento = _parenteses(texto, m.end() - 1)
        base = {"fonte": "migracao", "arquivo": rel, "linha": _linha(texto, m.start())}
        tabela = re.search(r"\btable\s*:\s*\"(\w+)\"", argumento)
        nome = re.search(r"\bname\s*:\s*\"(\w+)\"", argumento)
        if m.group(1) == "CreateIndex" and tabela:
            uma = re.search(r"\bcolumn\s*:\s*\"(\w+)\"", argumento)
            varias = re.search(r"\bcolumns\s*:\s*new\s*(?:\w+\s*)?\[\]\s*\{([^}]*)\}", argumento)
            colunas = re.findall(r"\"(\w+)\"", varias.group(1)) if varias else ([uma.group(1)] if uma else [])
            if colunas:
                filtro = re.search(r"\bfilter\s*:\s*(@?\"(?:[^\"\\]|\\.|\"\")*\")", argumento)
                entradas.append({**base, "tabela": tabela.group(1), "tipo": "indice", "colunas": colunas,
                                 "unico": bool(re.search(r"unique\s*:\s*true", argumento)),
                                 "nome": nome.group(1) if nome else None,
                                 **({"filtro": _literal(filtro.group(1))} if filtro else {})})
        elif m.group(1) == "DropIndex" and nome:
            entradas.append({**base, "tabela": tabela.group(1) if tabela else None, "tipo": "remove-indice",
                             "nome": nome.group(1)})
        elif m.group(1) == "CreateTable" and nome:
            chave = re.search(r"\.PrimaryKey\(\s*\"[^\"]*\"\s*,\s*(\w+)\s*=>\s*(?:new\s*\{([^}]*)\}|\w+\.(\w+))", argumento)
            if chave:
                colunas = re.findall(r"\.(\w+)", chave.group(2)) if chave.group(2) else [chave.group(3)]
                entradas.append({**base, "tabela": nome.group(1), "tipo": "chave", "colunas": colunas})
    return entradas


def _limpar_nome_sql(nome: str) -> str:
    return nome.replace("[", "").replace("]", "").replace('"', "").replace("`", "").split(".")[-1]


def _colunas_sql(lista: str) -> list[str]:
    return [_limpar_nome_sql(c.strip().split()[0]) for c in lista.split(",") if c.strip()]


def _do_sql(rel: str, texto: str) -> list[dict]:
    entradas = []
    base = lambda pos: {"fonte": "sql", "arquivo": rel, "linha": _linha(texto, pos)}
    for m in re.finditer(r"(?is)CREATE\s+(UNIQUE\s+)?(?:CLUSTERED\s+|NONCLUSTERED\s+)?INDEX\s+(?:CONCURRENTLY\s+)?"
                         r"(?:IF\s+NOT\s+EXISTS\s+)?([\[\]\"`\w.]+)\s+ON\s+(?:ONLY\s+)?([\[\]\"`\w.]+)\s*(?:USING\s+\w+\s*)?"
                         r"\(([^)]*)\)(?:\s*INCLUDE\s*\([^)]*\))?"
                         r"(?:\s*WHERE\s+(.+?)(?=\s*(?:;|\bGO\b|\bWITH\s*\(|\"\s*\)|\n\s*\n|$)))?", texto):
        entradas.append({**base(m.start()), "tabela": _limpar_nome_sql(m.group(3)), "tipo": "indice",
                         "colunas": _colunas_sql(m.group(4)), "unico": bool(m.group(1)),
                         "nome": _limpar_nome_sql(m.group(2)),
                         **({"filtro": re.sub(r"\s+", " ", m.group(5)).strip()} if m.group(5) else {})})
    for m in re.finditer(r"(?is)DROP\s+INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+EXISTS\s+)?([\[\]\"`\w.]+)", texto):
        entradas.append({**base(m.start()), "tipo": "remove-indice", "nome": _limpar_nome_sql(m.group(1))})
    for m in re.finditer(r"(?is)CREATE\s+TABLE\s+([\[\]\"`\w.]+)\s*\(", texto):
        tabela = _limpar_nome_sql(m.group(1))
        corpo = _parenteses(texto, m.end() - 1)
        for pk in re.finditer(r"(?is)PRIMARY\s+KEY\s*(?:CLUSTERED|NONCLUSTERED)?\s*\(([^)]*)\)", corpo):
            entradas.append({**base(m.start()), "tabela": tabela, "tipo": "chave", "colunas": _colunas_sql(pk.group(1))})
        for coluna in re.finditer(r"(?im)^\s*([\[\]\"`\w]+)\s+[^,\n]*\bPRIMARY\s+KEY\b(?!\s*\()", corpo):
            entradas.append({**base(m.start()), "tabela": tabela, "tipo": "chave",
                             "colunas": [_limpar_nome_sql(coluna.group(1))]})
        for uk in re.finditer(r"(?is)\bUNIQUE\s*(?:CLUSTERED|NONCLUSTERED)?\s*\(([^)]*)\)", corpo):
            entradas.append({**base(m.start()), "tabela": tabela, "tipo": "uk", "colunas": _colunas_sql(uk.group(1))})
        for fk in re.finditer(r"(?is)FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+([\[\]\"`\w.]+)", corpo):
            entradas.append({**base(m.start()), "tabela": tabela, "tipo": "fk", "colunas": _colunas_sql(fk.group(1)),
                             "indexado": False, "para": _limpar_nome_sql(fk.group(2))})
    for m in re.finditer(r"(?is)ALTER\s+TABLE\s+([\[\]\"`\w.]+)\s+ADD\s+(?:CONSTRAINT\s+[\[\]\"`\w]+\s+)?"
                         r"(PRIMARY\s+KEY|UNIQUE|FOREIGN\s+KEY)\s*(?:CLUSTERED|NONCLUSTERED)?\s*\(([^)]*)\)", texto):
        tipo = {"PRIMARY": "chave", "UNIQUE": "uk", "FOREIGN": "fk"}[m.group(2).split()[0].upper()]
        entrada = {**base(m.start()), "tabela": _limpar_nome_sql(m.group(1)), "tipo": tipo,
                   "colunas": _colunas_sql(m.group(3))}
        if tipo == "fk":
            entrada["indexado"] = False
        entradas.append(entrada)
    return entradas


def indices_do_fonte(rel: str, texto: str) -> list[dict]:
    """Entradas de índice de um arquivo: snapshot do EF, configuração fluente/atributo, migração ou SQL."""
    if rel.lower().endswith(".sql"):
        return _do_sql(rel, texto)
    if "ModelSnapshot" in rel or ("BuildModel(" in texto and "modelBuilder.Entity(\"" in texto):
        return _do_snapshot(rel, texto)
    entradas = []
    if "migrationBuilder" in texto:
        entradas += _da_migracao(rel, texto)
        if re.search(r"(?i)\b(CREATE|DROP)\s+(UNIQUE\s+)?INDEX\b", texto):  # migrationBuilder.Sql("CREATE UNIQUE INDEX ...")
            entradas += _do_sql(rel, texto.replace('\\"', '"').replace('""', '"'))
    if re.search(r"HasKey|HasIndex|HasAlternateKey|ToTable|HasOne|\[\s*Index\s*\(|\[\s*Key\s*\]", texto):
        entradas += _da_configuracao(rel, texto)
    if "HasQueryFilter" in texto:
        entradas += _filtros_globais(rel, texto)
    return entradas


def dbsets_do_fonte(texto: str) -> dict[str, str]:
    """{propriedade DbSet: entidade} de `DbSet<Pedido> Pedidos`."""
    return {m.group(2): m.group(1).split(".")[-1]
            for m in re.finditer(r"\bDbSet\s*<\s*([\w.]+)\s*>\s+(\w+)\s*(?:\{|=>)", texto)}


# ---------------------------------------------------------------- índices: consolidação e consulta
def _vazio(entidade: str) -> dict:
    return {"tabela": None, "chave": [], "indices": [], "uks": [], "fks": [], "fontes": []}


def consolidar_indices(entradas: list[dict], dbsets: dict[str, str]) -> dict[str, dict]:
    """{entidade: {tabela, chave, indices, uks, fks, fontes}}. Com snapshot, migração não conta (o snapshot é o estado
    final; migração antiga traria índice já removido)."""
    tem_snapshot = any(e["fonte"] == "snapshot" for e in entradas)
    validas = [e for e in entradas if not (tem_snapshot and e["fonte"] == "migracao")]
    tabelas: dict[str, str] = {}
    for e in validas:
        if e.get("tipo") == "tabela" and e.get("entidade"):
            tabelas[e["tabela"].lower()] = e["entidade"]
    for nome_dbset, entidade in dbsets.items():
        tabelas.setdefault(nome_dbset.lower(), entidade)
    for entidade in set(dbsets.values()):
        tabelas.setdefault(entidade.lower(), entidade)
    removidos = {e["nome"] for e in validas if e.get("tipo") == "remove-indice" and e.get("nome")}
    resultado: dict[str, dict] = {}
    for e in sorted(validas, key=lambda x: (x.get("arquivo") or "", x.get("linha") or 0)):
        entidade = e.get("entidade") or tabelas.get((e.get("tabela") or "").lower()) or \
            (f"tabela:{e['tabela']}" if e.get("tabela") else None)
        if not entidade or e.get("tipo") == "remove-indice":
            continue
        info = resultado.setdefault(entidade, _vazio(entidade))
        if e.get("tipo") == "filtro-global":  # condição do HasQueryFilter, não fonte de índice
            info.setdefault("filtros_globais", []).append(
                {campo: e[campo] for campo in ("condicao", "colunas", "arquivo", "linha", "nome", "nome_literal") if campo in e})
            continue
        if e["fonte"] not in info["fontes"]:
            info["fontes"].append(e["fonte"])
        if e.get("tipo") == "tabela":
            info["tabela"] = e["tabela"]
        elif e.get("tabela") and not info["tabela"]:
            info["tabela"] = e["tabela"]
        if e.get("tipo") == "chave":
            info["chave"] = e["colunas"]
        elif e.get("tipo") == "indice" and not (e.get("nome") and e["nome"] in removidos):
            item = {"colunas": e["colunas"], "unico": bool(e.get("unico")), "nome": e.get("nome"), "fonte": e["fonte"],
                    **({"filtro": e["filtro"]} if e.get("filtro") else {})}
            igual = next((i for i in info["indices"] if i["colunas"] == item["colunas"]), None)
            if igual is None:
                info["indices"].append(item)
            else:  # a mesma coluna por duas fontes: o que uma sabe (único, filtro, nome) a outra herda
                igual["unico"] = igual["unico"] or item["unico"]
                for campo in ("filtro", "nome"):
                    if item.get(campo) and not igual.get(campo):
                        igual[campo] = item[campo]
        elif e.get("tipo") == "uk":
            if all(u["colunas"] != e["colunas"] for u in info["uks"]):
                info["uks"].append({"colunas": e["colunas"], "fonte": e["fonte"]})
        elif e.get("tipo") == "fk":
            if all(f["colunas"] != e["colunas"] for f in info["fks"]):
                info["fks"].append({"colunas": e["colunas"], "para": e.get("para"),
                                    "indexado": bool(e.get("indexado")), "fonte": e["fonte"]})
    for entidade, info in resultado.items():
        if not info["tabela"]:
            info["tabela"] = next((nome for nome, alvo in dbsets.items() if alvo == entidade), None)
    return resultado


def indices_informados(pasta: Path) -> dict[str, dict]:
    """O que o humano informou (FK, UK, índices) em `.harness/indices-informados.json`, no mesmo formato do catálogo."""
    try:
        dados = json.loads((pasta / ARQUIVO_INFORMADOS).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {entidade: info for entidade, info in dados.items() if isinstance(info, dict) and not entidade.startswith("_")}


def indices_conhecidos(catalogo: dict | None, pasta: Path | None) -> dict[str, dict]:
    """Catálogo + informados pelo humano. O informado soma ao catálogo e entra nas fontes como `informado`."""
    conhecidos = {e: json.loads(json.dumps(i)) for e, i in ((catalogo or {}).get("indices") or {}).items()}
    for entidade, info in (indices_informados(pasta) if pasta is not None else {}).items():
        alvo = conhecidos.setdefault(entidade, _vazio(entidade))
        alvo["tabela"] = info.get("tabela") or alvo.get("tabela")
        if info.get("chave"):
            alvo["chave"] = list(info["chave"])
        for campo in ("indices", "uks", "fks"):
            for item in info.get(campo) or []:
                colunas = item.get("colunas") or []
                if colunas and all(x["colunas"] != colunas for x in alvo[campo]):
                    alvo[campo].append({**item, "fonte": "informado"})
        for filtro in info.get("filtros_globais") or []:  # HasQueryFilter que o extrator não vê (montado em laço)
            if isinstance(filtro, dict) and filtro.get("condicao"):
                alvo.setdefault("filtros_globais", []).append({"condicao": filtro["condicao"],
                                                               "colunas": list(filtro.get("colunas") or []),
                                                               "arquivo": filtro.get("arquivo") or ARQUIVO_INFORMADOS,
                                                               "linha": filtro.get("linha") or 0,
                                                               **({"nome": filtro["nome"], "nome_literal": True}
                                                                  if filtro.get("nome") else {})})
        alvo["fontes"] = list(dict.fromkeys(alvo.get("fontes", []) + [f"informado: {info.get('fonte', '?')}"]))
    return conhecidos


def lideres(entidade: str, info: dict) -> list[str]:
    """Colunas que abrem algum índice (a primeira coluna é a que o banco usa para buscar)."""
    colunas = list(info.get("chave") or [])[:1] or ["Id", f"{entidade}Id"]
    colunas += [i["colunas"][0] for i in info.get("indices") or [] if i.get("colunas")]
    colunas += [u["colunas"][0] for u in info.get("uks") or [] if u.get("colunas")]
    colunas += [f["colunas"][0] for f in info.get("fks") or [] if f.get("colunas") and f.get("indexado")]
    return list(dict.fromkeys(colunas))


def _sem_indice(info: dict | None) -> bool:
    """Nada sabido dos índices (a entidade pode estar no catálogo só pelo HasQueryFilter)."""
    return not info or not any(info.get(campo) for campo in ("chave", "indices", "uks", "fks"))


def hash_indices(info: dict | None) -> str:
    if _sem_indice(info):
        return ""
    forma = {"chave": info.get("chave") or [], "indices": sorted(tuple(i["colunas"]) for i in info.get("indices") or []),
             "uks": sorted(tuple(u["colunas"]) for u in info.get("uks") or []),
             "fks": sorted((tuple(f["colunas"]), bool(f.get("indexado"))) for f in info.get("fks") or [])}
    return hashlib.sha256(json.dumps(forma, sort_keys=True).encode("utf-8")).hexdigest()[:16]


FONTES_CONFIAVEIS = ("snapshot", "migracao", "sql", "informado")


def confiavel(info: dict) -> bool:
    """O índice do banco só é conhecido de verdade pelo snapshot do EF, pela migração, pelo SQL do repositório ou pelo
    humano. Configuração fluente e atributo sozinhos descrevem o modelo, não o banco: índice criado à mão no banco não
    aparece neles — aí falta de índice vira pergunta, não afirmação."""
    return any(str(f).startswith(FONTES_CONFIAVEIS) for f in info.get("fontes") or [])


def avaliar_indices(consulta: dict, conhecidos: dict[str, dict]) -> dict | None:
    """None quando não há o que perguntar; senão {tipo, mensagem} — `indices-desconhecidos` ou `sem-indice`."""
    if consulta["sql_bruto"] or not consulta["entidade"]:
        return None
    filtros, ordem = consulta["filtros"], consulta["ordem"]
    if not filtros and not (ordem and consulta["paginada"]):
        return None
    entidade = consulta["entidade"]
    info = conhecidos.get(entidade)
    if _sem_indice(info):
        return {"tipo": "indices-desconhecidos",
                "mensagem": f"índices de {entidade} desconhecidos (FK, UK, índices): pergunte ao humano e grave a "
                            f"resposta em .harness/{ARQUIVO_INFORMADOS} antes de tunar — filtro em "
                            f"{', '.join(filtros or ordem)}"}
    abre = {c.lower() for c in lideres(entidade, info)}
    coberto = (any(c.lower() in abre for c in filtros) if filtros else ordem[0].lower() in abre)
    if not coberto and not confiavel(info):
        return {"tipo": "indices-desconhecidos",
                "mensagem": f"índices de {entidade} só conhecidos pelo modelo (configuração/atributo), não pelo banco: "
                            f"confirme com o humano FK, UK e índices antes de tunar — filtro em "
                            f"{', '.join(filtros or ordem)}; grave a resposta em .harness/{ARQUIVO_INFORMADOS}"}
    if filtros and not coberto:
        return {"tipo": "sem-indice",
                "mensagem": f"filtro em {entidade}.{', '.join(filtros)} sem índice que comece por essa coluna "
                            f"(conhecidos: {', '.join(sorted(abre)) or 'nenhum'})"}
    if not filtros and ordem and ordem[0].lower() not in abre:
        return {"tipo": "sem-indice",
                "mensagem": f"ordenação paginada em {entidade}.{ordem[0]} sem índice que comece por essa coluna"}
    return None


# ---------------------------------------------------------------- chave única sob filtro global
# Terminais que leem ou gravam "a linha da chave": o que decide INSERT/UPSERT (existe? qual é?) e a gravação em lote
# que desativa a anterior. ToList fica de fora: listar pela chave sob o filtro de acesso é o comportamento pedido.
TERMINAIS_DE_CHAVE = {nome for base in ("First", "FirstOrDefault", "Single", "SingleOrDefault", "Last", "LastOrDefault",
                                        "Any", "Count", "LongCount", "ExecuteUpdate", "ExecuteDelete")
                      for nome in (base, base + "Async")}
PALAVRAS_SQL = {"and", "or", "not", "is", "null", "true", "false", "in", "like", "between", "exists", "select", "from",
                "where", "coalesce", "isnull", "lower", "upper", "cast", "as", "bit", "boolean", "int", "integer", "text",
                "varchar", "nvarchar"}


def _coluna(nome: str) -> str:
    """`EstaAtivo`, `"EstaAtivo"`, `[esta_ativo]` → `estaativo`: propriedade e coluna (snake_case) se comparam."""
    return re.sub(r"[^a-z0-9]", "", nome.lower())


def colunas_do_filtro_sql(filtro: str | None) -> set[str]:
    nomes = re.findall(r"[A-Za-z_]\w*", re.sub(r"'[^']*'", "", filtro or ""))
    return {_coluna(n) for n in nomes if n.lower() not in PALAVRAS_SQL}


def chave_sob_filtro(consulta: dict, conhecidos: dict[str, dict]) -> str | None:
    """Mensagem quando a consulta busca pela chave de um índice único (ou UK) de entidade cujo HasQueryFilter restringe
    colunas que o escopo do índice não restringe, sem IgnoreQueryFilters(); None quando não é o caso."""
    if consulta.get("ignora_filtros") is True or consulta.get("sql_bruto") or not consulta.get("entidade") or \
            consulta.get("terminal") not in TERMINAIS_DE_CHAVE:
        return None
    info = conhecidos.get(consulta["entidade"]) or {}
    globais = _filtros_ativos(info.get("filtros_globais") or [], consulta.get("ignora_filtros"))
    if not globais:
        return None
    filtradas = {_coluna(c) for c in consulta.get("filtros") or []}
    unicos = [i for i in info.get("indices") or [] if i.get("unico")] + list(info.get("uks") or [])
    for indice in unicos:
        colunas = {_coluna(c) for c in indice.get("colunas") or []}
        if not colunas or not colunas <= filtradas:
            continue
        escopo = colunas | colunas_do_filtro_sql(indice.get("filtro"))
        alem = list(dict.fromkeys(c for g in globais for c in g.get("colunas") or [] if _coluna(c) not in escopo))
        if not alem and any(not g.get("colunas") for g in globais):
            alem = ["condição sem coluna reconhecida"]
        if not alem:
            continue
        nome = indice.get("nome") or f"({', '.join(indice['colunas'])})"
        onde = ", ".join(f"{Path(g['arquivo']).name}:{g['linha']}" for g in globais[:2])
        escopo_indice = f"só vale onde {indice['filtro']}" if indice.get("filtro") else "vale na tabela inteira"
        return (f"{consulta['entidade']} por {consulta['terminal']} na chave única {nome} sob HasQueryFilter ({onde}) "
                f"que restringe também {', '.join(alem)}; o índice {escopo_indice} — a linha que bloqueia a "
                "unicidade fica invisível")
    return None


def _filtros_ativos(globais: list[dict], ignorados) -> list[dict]:
    """Os filtros globais que o `IgnoreQueryFilters` da consulta deixa ligados. Sem argumento desliga todos; com nomes
    (EF Core 10) desliga os nomeados — sem nome, só o sem argumento desliga. Nome que casa com o declarado (texto com
    texto, constante com constante) é aquele filtro; o que não casa e é de outra espécie (texto × constante) pode ser
    qualquer filtro da outra espécie: o valor só a execução diz, e no escuro não se acusa."""
    if ignorados is True:
        return []
    if not ignorados:
        return list(globais)
    mesmo = lambda item, filtro: item.get("literal") == filtro.get("nome_literal", True) and item.get("nome") == filtro["nome"]
    nomeados = [g for g in globais if g.get("nome")]
    resolvidos = [i for i in ignorados if any(mesmo(i, g) for g in nomeados)]
    soltos = [i for i in ignorados if i not in resolvidos]
    return [g for g in globais if not g.get("nome") or not (
        any(mesmo(i, g) for i in resolvidos) or any(i.get("literal") != g.get("nome_literal", True) for i in soltos))]


CONSERTO_CHAVE_SOB_FILTRO = ("leitura que decide INSERT/UPSERT (ou a gravação em lote que desativa a anterior) desliga o "
                             "filtro que esconde a linha e repete na mão só o escopo do índice (ex.: EstaAtivo) — no EF Core "
                             "10, filtro nomeado e IgnoreQueryFilters([\"NomeDoFiltro\"]) desligam só aquele e mantêm o de "
                             "inquilino; antes do 10, IgnoreQueryFilters() desliga todos e o escopo de acesso volta na mão; "
                             "listagem para o usuário continua sob o filtro")


# ---------------------------------------------------------------- registro das verificadas
def verificadas(pasta: Path) -> dict[tuple[str, str], dict]:
    """{(arquivo, hash): registro mais recente}."""
    resultado = {}
    try:
        linhas = (pasta / ARQUIVO_VERIFICADAS).read_text(encoding="utf-8").splitlines()
    except OSError:
        return resultado
    for linha in linhas:
        try:
            registro = json.loads(linha)
        except json.JSONDecodeError:
            continue
        if isinstance(registro, dict) and registro.get("arquivo") and registro.get("hash"):
            resultado[(registro["arquivo"], registro["hash"])] = registro
    return resultado


def registrar_verificadas(pasta: Path, registros: list[dict]) -> int:
    if not registros:
        return 0
    data = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with (pasta / ARQUIVO_VERIFICADAS).open("a", encoding="utf-8") as arquivo:
        for registro in registros:
            arquivo.write(json.dumps({**registro, "data": registro.get("data") or data}, ensure_ascii=False) + "\n")
    return len(registros)
