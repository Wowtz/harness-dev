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
  python .harness/extrair.py --federar /repo1 /repo2 /repo3 /repo4 [--saida <HARNESS_HOME>/harness/federado]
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
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

try:
    from tree_sitter import Language, Parser
    import tree_sitter_c_sharp as ts_cs
    import tree_sitter_typescript as ts_ts
except ImportError as exc:
    sys.exit(f"faltam parsers base: pip install tree-sitter==0.26.0 tree-sitter-c-sharp==0.23.5 tree-sitter-typescript==0.23.2 ({exc})")
try:
    import tree_sitter_python as ts_python
except ImportError as exc:
    sys.exit(f"falta parser Python: pip install tree-sitter-python==0.25.0 ({exc})")
try:
    import tree_sitter_javascript as ts_javascript
except ImportError as exc:
    sys.exit(f"falta parser JavaScript: pip install tree-sitter-javascript==0.25.0 ({exc})")

try:
    from adaptadores import ContextoAdaptador, executar_adaptadores
except ImportError as exc:
    sys.exit(f"faltam adaptadores de extração ao lado de extrair.py: {exc}")

CS = Language(ts_cs.language())
TS = Language(ts_ts.language_typescript())
TSX = Language(ts_ts.language_tsx())
PYTHON = Language(ts_python.language())
JAVASCRIPT = Language(ts_javascript.language())

# `.claude` entra junto de `.kiro`: sao contratos de cliente, nao codigo do
# produto. Sem isso o extrator mapeava o proprio harness dentro do repo alvo.
IGNORAR_DIRS = {"bin", "obj", "node_modules", ".git", ".harness", ".kiro", ".claude", "dist",
                ".angular", "TestResults", "packages", ".vs", ".idea", "build", "out",
                "coverage", ".next", ".nuxt", "vendor", "target", "__pycache__", ".pytest_cache"}


def casa_harness() -> Path:
    """Registro fora do repositorio: topologia federada e repos.txt.

    Neutra de proposito. O nucleo serve mais de um cliente, e nenhum deles deve
    emprestar o nome para a camada compartilhada: instalar so um nao pode
    obrigar o usuario a ter a pasta do outro.

    Ordem: HARNESS_HOME -> KIRO_HOME (legado) -> `~/.harness`. Se `~/.kiro` ja
    existe e `~/.harness` nao, o antigo segue valendo ate alguem migrar.
    """
    env = os.environ.get("HARNESS_HOME") or os.environ.get("KIRO_HOME")
    if env:
        return Path(env).expanduser()
    nova, antiga = Path.home() / ".harness", Path.home() / ".kiro"
    return antiga if (antiga.exists() and not nova.exists()) else nova
ATRIB_HTTP = {"HttpGet": "GET", "HttpPost": "POST", "HttpPut": "PUT",
              "HttpDelete": "DELETE", "HttpPatch": "PATCH"}
TIPOS_MENSAGERIA = re.compile(r"(Consumer|Subscriber|Listener|Producer|Publisher)", re.I)
PALAVRA_MENSAGERIA = re.compile(r"(topic|tópico|queue|fila|exchange|routingkey|subject)", re.I)
URL_LITERAL = re.compile(r"^[\"'`]((?:https?://[^/\"'`]+)?/[^\"'`]*|(?:api|v\d)[^\"'`]*)[\"'`]$", re.I)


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


# ---------------------------------------------------------------- identidade estrutural do catálogo

def nome_no_catalogo(no: dict) -> str:
    """Nome declarado sem tentar desmontar IDs canônicos que podem conter pontos em tipos."""
    if no.get("nome"):
        return no["nome"]
    return no.get("id", "").rsplit(".", 1)[-1]


def id_base_no_catalogo(no: dict) -> str:
    """Identidade sem o sufixo de assinatura; para schemas antigos, é o próprio ID."""
    return no.get("id_base") or no.get("id", "")


def dono_no_catalogo(no: dict) -> str | None:
    """Dono estrutural do nó; o fallback existe somente para linguagens/índices legados."""
    if "dono" in no:
        return no.get("dono")
    ident = no.get("id", "")
    return ident.rsplit(".", 1)[0] if "." in ident else None


def localizacoes_no_catalogo(no: dict) -> list[dict]:
    declaracoes = no.get("declaracoes")
    if declaracoes:
        return declaracoes
    return [{"arquivo": no.get("arquivo"), "linha": no.get("linha"), "hash": no.get("hash")}]


def chaves_no_catalogo(no: dict) -> set[str]:
    """Chaves conservadoras para resolver arestas sintáticas sem interpretar o ID final."""
    ident, base, nome, dono = no.get("id", ""), id_base_no_catalogo(no), nome_no_catalogo(no), dono_no_catalogo(no)
    chaves = {x for x in (ident, base, nome) if x}
    if dono and nome:
        chaves.add(f"{nome_no_catalogo({'id': dono})}.{nome}")
    if base and "." in base:
        chaves.add(".".join(base.split(".")[-2:]))
    return chaves


# ---------------------------------------------------------------- C#

def _modificadores_cs(no, src: bytes) -> list[str]:
    return [texto(c, src).strip() for c in no.children if c.type == "modifier"]


def _aridade_generica_cs(no) -> int:
    lista = campo(no, "type_parameters")
    if lista is None:
        lista = next((c for c in no.children if c.type == "type_parameter_list"), None)
    return len(filhos(lista, "type_parameter")) if lista is not None else 0


def _tipo_cs_canonico(no, src: bytes, genericos_metodo: dict[str, str]) -> str:
    """Canonização sintática: preserva forma do tipo e remove apenas nomes de elementos de tupla."""
    if no is None:
        return "?"
    if no.type == "tuple_element":
        return _tipo_cs_canonico(campo(no, "type"), src, genericos_metodo)
    if no.type == "tuple_type":
        return "(" + ",".join(_tipo_cs_canonico(c, src, genericos_metodo)
                              for c in filhos(no, "tuple_element")) + ")"
    if not no.children:
        bruto = texto(no, src)
        return genericos_metodo.get(bruto, bruto)
    return "".join(_tipo_cs_canonico(c, src, genericos_metodo) for c in no.children)


def _parametros_metodo_cs(no, src: bytes, genericos_metodo: dict[str, str]) -> list[dict]:
    lista = campo(no, "parameters")
    if lista is None:
        return []
    parametros = []
    for p in filhos(lista, "parameter"):
        tipo_no, nome_no = campo(p, "type"), campo(p, "name")
        if tipo_no is None:
            continue
        mods = _modificadores_cs(p, src)
        parametros.append({
            "inicio": p.start_byte,
            "tipo": _tipo_cs_canonico(tipo_no, src, genericos_metodo),
            "tipo_original": texto(tipo_no, src),
            "nome": texto(nome_no, src) if nome_no is not None else "",
            "byref": any(m in ("ref", "out", "in") for m in mods),
        })
    # A gramática representa `params T[] nome` diretamente no parameter_list.
    tipo_direto, nome_direto = campo(lista, "type"), campo(lista, "name")
    if tipo_direto is not None and not any(x["inicio"] == tipo_direto.start_byte for x in parametros):
        parametros.append({
            "inicio": tipo_direto.start_byte,
            "tipo": _tipo_cs_canonico(tipo_direto, src, genericos_metodo),
            "tipo_original": texto(tipo_direto, src),
            "nome": texto(nome_direto, src) if nome_direto is not None else "",
            "byref": False,
        })
    return sorted(parametros, key=lambda x: x["inicio"])


def _nomes_genericos_cs(no, src: bytes) -> list[str]:
    parametros = campo(no, "type_parameters")
    if parametros is None:
        parametros = next((c for c in no.children if c.type == "type_parameter_list"), None)
    return ([texto(campo(tp, "name") or tp, src) for tp in filhos(parametros, "type_parameter")]
            if parametros is not None else [])


def _identidade_metodo_cs(no, src: bytes, dono: str,
                           genericos_tipo: dict[str, str] | None = None) -> tuple[str, str, str, str, list[dict], dict[str, str]]:
    nome_simples = texto(campo(no, "name"), src)
    nomes_genericos = _nomes_genericos_cs(no, src)
    # Parâmetros do tipo e do método ocupam espaços distintos, como na identidade CLR.
    genericos = dict(genericos_tipo or {})
    genericos.update({nome: f"!!{i}" for i, nome in enumerate(nomes_genericos)})
    explicita = next((c for c in no.children if c.type == "explicit_interface_specifier"), None)
    qualificador = _tipo_cs_canonico(explicita, src, genericos).rstrip(".") if explicita is not None else ""
    nome = f"{qualificador}.{nome_simples}" if qualificador else nome_simples
    parametros = _parametros_metodo_cs(no, src, genericos)
    tipos = [("byref:" if p["byref"] else "") + p["tipo"] for p in parametros]
    assinatura = f"{nome}`{len(nomes_genericos)}(" + ",".join(tipos) + ")"
    id_base = f"{dono}.{nome}"
    ident = id_base + "__sig_" + hashlib.sha256(assinatura.encode("utf-8")).hexdigest()[:12]
    return nome, id_base, assinatura, ident, parametros, genericos


def _identidade_construtor_cs(no, src: bytes, dono: str,
                               genericos_tipo: dict[str, str] | None = None) -> tuple[str, str, str, str, list[dict]]:
    nome = "constructor"
    genericos = dict(genericos_tipo or {})
    parametros = _parametros_metodo_cs(no, src, genericos)
    tipos = [("byref:" if p["byref"] else "") + p["tipo"] for p in parametros]
    assinatura = "constructor(" + ",".join(tipos) + ")"
    id_base = f"{dono}.{nome}"
    ident = id_base + "__sig_" + hashlib.sha256(assinatura.encode("utf-8")).hexdigest()[:12]
    return nome, id_base, assinatura, ident, parametros


def _identidade_indexer_cs(no, src: bytes, dono: str,
                            genericos_tipo: dict[str, str] | None = None) -> tuple[str, str, str, str, list[dict]]:
    genericos = dict(genericos_tipo or {})
    explicita = next((c for c in no.children if c.type == "explicit_interface_specifier"), None)
    qualificador = _tipo_cs_canonico(explicita, src, genericos).rstrip(".") if explicita is not None else ""
    nome = f"{qualificador}.this" if qualificador else "this"
    parametros = _parametros_metodo_cs(no, src, genericos)
    tipos = [("byref:" if p["byref"] else "") + p["tipo"] for p in parametros]
    assinatura = f"{nome}(" + ",".join(tipos) + ")"
    id_base = f"{dono}.{nome}"
    ident = id_base + "__sig_" + hashlib.sha256(assinatura.encode("utf-8")).hexdigest()[:12]
    return nome, id_base, assinatura, ident, parametros


def _inicializador_cs(no, src: bytes) -> str | None:
    valor = campo(no, "value") or campo(no, "initializer")
    if valor is None and no.type == "variable_declarator" and len(no.named_children) > 1:
        valor = no.named_children[-1]
    if valor is None or valor.type == "arrow_expression_clause":
        return None
    return texto(valor, src).strip()


def _tem_corpo_membro_cs(no) -> bool:
    if campo(no, "body") is not None:
        return True
    valor = campo(no, "value")
    if valor is not None and valor.type == "arrow_expression_clause":
        return True
    accessors = campo(no, "accessors")
    return bool(accessors is not None and any(
        campo(acessor, "body") is not None
        or any(filho.type in ("block", "arrow_expression_clause") for filho in acessor.children)
        for acessor in accessors.named_children
    ))


def _papeis_accessors_cs(no, src: bytes) -> list[str]:
    accessors_no = campo(no, "accessors")
    if accessors_no is None:
        return []
    papeis = []
    for accessor in accessors_no.named_children:
        papel = next((texto(c, src).strip() for c in accessor.children
                      if c.type in ("get", "set", "init", "add", "remove")), "")
        if papel:
            papeis.append(papel)
    ordem = {"get": 0, "set": 1, "init": 2, "add": 3, "remove": 4}
    return sorted(set(papeis), key=lambda p: (ordem.get(p, 99), p))


def _parametros_publicos_cs(parametros: list[dict]) -> list[dict]:
    return [{"nome": p["nome"], "tipo": p["tipo_original"], "byref": p["byref"]}
            for p in parametros]


def _construtor_somente_di_cs(no, src: bytes, parametros: list[dict]) -> bool:
    nomes = {p["nome"] for p in parametros if p.get("nome")}
    corpo = campo(no, "body")
    if not nomes or corpo is None:
        return False
    for instrucao in corpo.named_children:
        candidato = (instrucao.named_children[0]
                     if instrucao.type == "expression_statement" and instrucao.named_children else instrucao)
        if candidato.type not in {"assignment_expression", "assignment"}:
            return False
        direita = campo(candidato, "right") or campo(candidato, "value")
        esquerda = campo(candidato, "left")
        if direita is None or esquerda is None or texto(direita, src).strip() not in nomes:
            return False
        alvo = texto(esquerda, src).strip()
        if not re.fullmatch(r"(?:this\.)?[_A-Za-z]\w*", alvo):
            return False
    return True


def _contrato_partial_metodo_cs(no, src: bytes, genericos: dict[str, str],
                                 parametros: list[dict]) -> str:
    """Contrato estrito para não fundir declarações partial que o compilador não parearia."""
    retorno = campo(no, "returns") or campo(no, "type")
    retorno_canonico = _tipo_cs_canonico(retorno, src, genericos)
    mods_metodo = sorted(m for m in _modificadores_cs(no, src)
                         if m not in ("partial", "async", "extern"))
    lista = campo(no, "parameters")
    mods_parametros = []
    if lista is not None:
        for p in filhos(lista, "parameter"):
            mods_parametros.append(tuple(_modificadores_cs(p, src)))
        tipo_direto = campo(lista, "type")
        if tipo_direto is not None and len(mods_parametros) < len(parametros):
            diretos = [texto(c, src).strip() for c in lista.children
                       if c.start_byte < tipo_direto.start_byte and c.type in ("modifier", "params", "this", "scoped")]
            mods_parametros.append(tuple(diretos))
    constraints = [re.sub(r"\s+", "", _tipo_cs_canonico(c, src, genericos))
                   for c in no.children if c.type == "type_parameter_constraints_clause"]
    parametros_estritos = [
        {"tipo": p["tipo"], "mods": list(mods_parametros[i]) if i < len(mods_parametros) else []}
        for i, p in enumerate(parametros)
    ]
    return json.dumps({"retorno": retorno_canonico, "mods": mods_metodo,
                       "parametros": parametros_estritos, "constraints": constraints},
                      ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# ---------------------------------------------------------------- handler por base genérica e padrões aprovados
# Framework interno comum: o handler não implementa IRequestHandler<TCommand>
# direto, herda de uma base própria (ApplicationQueryCommandBase<TCommand, TResp>).
# Sem isto, todo fluxo parava em `mediator.Send` e o roteiro nunca chegava à regra.
RE_TIPO_MENSAGEM = re.compile(r"(?:Command|Query|Request|Notification|Event|Message)$")
RE_BASE_DE_HANDLER = re.compile(r"Handler|CommandBase|QueryBase|RequestBase|Consumer")
# Padrões aprovados pelo humano em .harness/padroes-fluxo.json: {"base": nome, "trata_argumento": n}.
# Carregados uma vez por extração, antes de visitar os arquivos.
PADROES_FLUXO: list[dict] = []


def argumentos_genericos(base: str) -> list[str]:
    """`Base<A<X>, B>` → ["A<X>", "B"], respeitando aninhamento."""
    inicio = base.find("<")
    if inicio < 0 or not base.rstrip().endswith(">"):
        return []
    miolo, args, atual, profundidade = base[inicio + 1:base.rstrip().rfind(">")], [], "", 0
    for ch in miolo:
        if ch == "<":
            profundidade += 1
        elif ch == ">":
            profundidade -= 1
        if ch == "," and profundidade == 0:
            args.append(atual.strip())
            atual = ""
            continue
        atual += ch
    if atual.strip():
        args.append(atual.strip())
    return args


def tratados_por_base(nome_classe: str, base: str) -> list[tuple[str, str]]:
    """(tipo tratado, origem) que uma base declara, além do IRequestHandler<> explícito."""
    nome_base = re.sub(r"<.*", "", base).split(".")[-1].strip()
    args = argumentos_genericos(base)
    achados = []
    for padrao in PADROES_FLUXO:
        if padrao.get("base") == nome_base:
            indice = int(padrao.get("trata_argumento", 1)) - 1
            if 0 <= indice < len(args):
                achados.append((re.sub(r"<.*", "", args[indice]).split(".")[-1], "padrao"))
    if achados:
        return achados
    if args and (nome_classe.endswith("Handler") or RE_BASE_DE_HANDLER.search(nome_base)):
        primeiro = re.sub(r"<.*", "", args[0]).split(".")[-1].strip()
        if RE_TIPO_MENSAGEM.search(primeiro):
            return [(primeiro, "base-generica")]
    return []


RE_INTERFACE_TRATADORA = re.compile(r"^(IRequestHandler|INotificationHandler|IStreamRequestHandler|IConsumer|IHandleMessages)$")


def _nome_simples(tipo: str) -> str:
    return re.sub(r"<.*", "", tipo).split(".")[-1].strip()


def tratados_pela_cadeia_generica(nos: list, arestas: list) -> list:
    """`X : AggregateHandlerBase<GravarAggregate, R>` com `AggregateHandlerBase<TA, TR> : IRequestHandler<TA, TR>` no
    catálogo: X trata GravarAggregate, qualquer que seja o sufixo da mensagem. A posição do parâmetro genérico é
    seguida pela cadeia de bases do próprio repositório; o que o sufixo (Command, Query…) não reconhece fica ligado."""
    genericas = {nome_no_catalogo(n): n for n in nos if n.get("parametros_genericos") and n.get("bases")}

    def posicao(base: dict, vistos: frozenset) -> int | None:
        parametros = base["parametros_genericos"]
        for b in base.get("bases") or []:
            nome, args = _nome_simples(b), [_nome_simples(a) for a in argumentos_genericos(b)]
            if RE_INTERFACE_TRATADORA.match(nome):
                return parametros.index(args[0]) if args and args[0] in parametros else None
            if nome in genericas and nome not in vistos:
                i = posicao(genericas[nome], vistos | {nome})
                if i is not None and i < len(args) and args[i] in parametros:
                    return parametros.index(args[i])
        return None

    ja = {(a["de"], a["para"]) for a in arestas if a["tipo"] == "trata"}
    novas = []
    for n in nos:
        for b in n.get("bases") or []:
            base = genericas.get(_nome_simples(b))
            args = argumentos_genericos(b)
            i = posicao(base, frozenset({_nome_simples(b)})) if base and args else None
            if i is None or i >= len(args) or args[i] in (n.get("parametros_genericos") or []):
                continue
            tratado = _nome_simples(args[i])
            if (n["id"], tratado) not in ja:
                ja.add((n["id"], tratado))
                novas.append({"de": n["id"], "para": tratado, "tipo": "trata", "origem": "cadeia-generica"})
    return novas


TIPOS_ARESTA_CURADA = {"chama", "trata-casada", "injeta", "http-casada", "publica-em", "consome-de"}
RE_METODO_TRATADOR = re.compile(r"^(Handle|HandleRequest|HandleAsync|HandleRequestAsync|Consume|ConsumeAsync|"
                                r"Execute|ExecuteAsync|Process|ProcessAsync)(__|$)")
NOME_ARESTAS_CURADAS = "arestas-curadas.jsonl"
NOME_PADROES_FLUXO = "padroes-fluxo.json"


def carregar_padroes_fluxo(pasta: Path) -> list[dict]:
    caminho = pasta / NOME_PADROES_FLUXO
    if not caminho.exists():
        return []
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        print(f"aviso: {NOME_PADROES_FLUXO} inválido, ignorado ({exc})", file=sys.stderr)
        return []
    return [p for p in (dados.get("padroes") or []) if isinstance(p, dict) and p.get("base")]


def aplicar_arestas_curadas(pasta: Path, nos: list[dict], arestas: list[dict]) -> list[dict]:
    """Liga o que o parser não enxerga (reflexão, DI por configuração, despacho indireto),
    a partir de `.harness/arestas-curadas.jsonl`, gravado por `curar_fluxo.py`.

    Cada ligação guarda o hash das duas pontas no momento da curadoria. Pontas
    inalteradas: a aresta entra no grafo, marcada `origem=curada`, e fluxo, impacto e
    detalhe do nó passam a vê-la. Ponta que mudou ou sumiu: a aresta NÃO entra e volta
    como suspeita, para reconfirmar — curadoria velha não pode mentir em silêncio.
    """
    caminho = pasta / NOME_ARESTAS_CURADAS
    if not caminho.exists():
        return []
    por_id = {n["id"]: n for n in nos}
    vigentes: dict[tuple, dict] = {}
    for linha in caminho.read_text(encoding="utf-8-sig").splitlines():
        if not linha.strip():
            continue
        try:
            item = json.loads(linha)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict) and {"de", "para", "tipo"} <= set(item):
            vigentes[(item["de"], item["para"], item["tipo"])] = item  # a última curadoria vale
    suspeitas = []
    for (de, para, tipo), item in vigentes.items():
        if item.get("removida"):
            continue
        origem_no, destino_no = por_id.get(de), por_id.get(para)
        motivo = None
        if tipo not in TIPOS_ARESTA_CURADA:
            motivo = f"tipo {tipo!r} não suportado"
        elif origem_no is None or destino_no is None:
            motivo = "uma das pontas não existe mais no catálogo"
        elif origem_no.get("hash") != item.get("hash_de") or destino_no.get("hash") != item.get("hash_para"):
            motivo = "o código de uma das pontas mudou desde a curadoria"
        if motivo:
            suspeitas.append({"de": de, "para": para, "tipo": tipo, "motivo": motivo,
                              "evidencia": item.get("evidencia")})
            continue
        arestas.append({"de": de, "para": para, "tipo": tipo, "origem": "curada",
                        "evidencia": item.get("evidencia")})
    return suspeitas


def recarregar_curadas(cat: dict, pasta: Path) -> None:
    """Consulta (--fluxo/--impacto) vê a curadoria feita DEPOIS da última extração:
    tira as curadas que o catálogo trouxe e reaplica o arquivo atual."""
    cat["arestas"] = [a for a in cat["arestas"] if a.get("origem") != "curada"]
    cat["arestas_curadas_suspeitas"] = aplicar_arestas_curadas(pasta, cat["nos"], cat["arestas"])


def _classificar_tipo_cs(tipo: str, nome: str, bases: list[str], atributos: list[str]) -> str:
    kind = {"class_declaration": "classe", "record_declaration": "record",
            "interface_declaration": "interface", "struct_declaration": "struct",
            "enum_declaration": "enum"}[tipo]
    eh_handler = any(re.match(r"(?:IRequestHandler|INotificationHandler|IStreamRequestHandler)(?:\s*<|$)", b)
                     for b in bases)
    eh_mensageria = (TIPOS_MENSAGERIA.search(nome)
                     or any(re.match(r"(?:IConsumer|IHandleMessages)(?:\s*<|$)", b) for b in bases)
                     or any(TIPOS_MENSAGERIA.search(b) for b in bases))
    if any(b.endswith("ControllerBase") or b.endswith("Controller") for b in bases) or "ApiController" in atributos:
        return "controller"
    if tipo == "interface_declaration":
        return kind
    if eh_handler or nome.endswith("Handler"):
        return "handler"
    if eh_mensageria:
        return "mensageria"
    if nome.endswith(("Repository", "Repositorio")):
        return "repositorio"
    if nome.endswith(("Service", "Servico", "UseCase")):
        return "servico"
    if nome.endswith(("Dto", "Request", "Response", "Command", "Query", "Event", "Message")):
        return "contrato"
    return kind


_TIPOS_CS_PRIMITIVOS = {
    "bool", "byte", "sbyte", "short", "ushort", "int", "uint", "long", "ulong",
    "float", "double", "decimal", "char", "string", "object", "void", "dynamic",
    "var", "Task", "ValueTask", "IEnumerable", "ICollection", "IList", "List",
    "Dictionary", "IReadOnlyCollection", "IReadOnlyList", "Nullable", "CancellationToken",
}


def _referencias_tipo_cs(tipo: str) -> list[str]:
    """Extrai nomes nominais conservadores de propriedades, parâmetros e retornos C#."""
    referencias = []
    for token in re.findall(r"(?:global::)?[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", tipo or ""):
        token = token.removeprefix("global::")
        simples = token.rsplit(".", 1)[-1]
        if simples not in _TIPOS_CS_PRIMITIVOS and not re.fullmatch(r"T[A-Z]\w*|T", simples):
            referencias.append(simples)
    return sorted(set(referencias))


def extrair_cs(caminho: Path, rel: str, src: bytes, nos: list, arestas: list, tree=None):
    if tree is None:
        tree = _parsear_fonte(src, "cs")

    def atributos(no):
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
        return next((a[0] for n, a in attrs if n == "Route" and a), None)

    def http(attrs):
        """(verbo, template). `[HttpPost]` sem template com `[Route("x")]` no mesmo método é a rota `x`: lido só do
        verbo, os três endpoints do WebhookController do CL-617 saíam todos como a rota da classe."""
        verbo = next(((ATRIB_HTTP[n], a[0] if a else "") for n, a in attrs if n in ATRIB_HTTP), None)
        if verbo and not verbo[1]:
            return verbo[0], rota(attrs) or ""
        return verbo

    def declaracao(no, h: str, parcial: bool, tem_corpo: bool | None = None):
        d = {"arquivo": rel, "linha": no.start_point[0] + 1, "hash": h, "partial": parcial}
        if tem_corpo is not None:
            d["tem_corpo"] = tem_corpo
        return d

    def visitar(no, ns: str, classe: str | None,
                genericos_tipo: dict[str, str] | None = None):
        t = no.type
        if t == "namespace_declaration":
            nome_ns = texto(campo(no, "name"), src)
            novo_ns = f"{ns}.{nome_ns}" if ns else nome_ns
            for c in no.children:
                visitar(c, novo_ns, classe, genericos_tipo)
            return
        if t == "compilation_unit":
            atual = ns
            for c in no.children:
                if c.type == "file_scoped_namespace_declaration":
                    atual = texto(campo(c, "name"), src)
                    continue
                visitar(c, atual, classe, genericos_tipo)
            return
        if t in ("class_declaration", "record_declaration", "interface_declaration",
                 "struct_declaration", "enum_declaration"):
            nome_bruto = texto(campo(no, "name"), src)
            nomes_genericos_tipo = _nomes_genericos_cs(no, src)
            aridade = len(nomes_genericos_tipo)
            nome_identidade = f"{nome_bruto}__arity_{aridade}" if aridade else nome_bruto
            nome = nome_bruto
            dono = classe or (ns or None)
            sym = f"{dono}.{nome_identidade}" if dono else nome_identidade
            genericos_dono = dict(genericos_tipo or {})
            deslocamento = len(genericos_dono)
            genericos_dono.update({nome_generico: f"!{deslocamento + i}"
                                    for i, nome_generico in enumerate(nomes_genericos_tipo)})
            attrs = atributos(no)
            atributos_nomes = [a for a, _ in attrs]
            bases = []
            for bl in filhos(no, "base_list"):
                bases.extend(texto(c, src) for c in bl.children if c.type not in (":", ","))
            corpo = texto(no, src)
            parcial = "partial" in _modificadores_cs(no, src)
            h = hash_corpo(corpo, nome_bruto)
            declarativo_tipo = t in ("interface_declaration", "enum_declaration")
            tem_corpo_tipo = not declarativo_tipo
            n = {"id": sym, "id_base": sym, "nome": nome, "dono": dono,
                 "kind": _classificar_tipo_cs(t, nome_bruto, bases, atributos_nomes),
                 "tipo_declaracao_cs": t, "aridade_generica": aridade, "lang": "cs", "arquivo": rel,
                 "linha": no.start_point[0] + 1, "hash": h, "forma": hash_forma(corpo), "tam": len(corpo),
                 "bases": bases, "rota": rota(attrs), "atributos": atributos_nomes,
                 "modifiers": _modificadores_cs(no, src), "tem_corpo": tem_corpo_tipo,
                 "declarativo": declarativo_tipo, "partial": parcial,
                 "declaracoes": [declaracao(no, h, parcial, tem_corpo_tipo)],
                 **_metadados_ast(no, src, "cs", tem_corpo=tem_corpo_tipo,
                                  declarativo=declarativo_tipo),
                 "_corpo": corpo}
            if nomes_genericos_tipo:
                n["parametros_genericos"] = list(nomes_genericos_tipo)
            if re.search(r"\b(Invoke|InvokeAsync)\s*\(\s*HttpContext\b", corpo):
                n["transversal"] = "middleware"
            for b in bases:
                arestas.append({"de": sym, "para": re.sub(r"<.*>", "", b), "tipo": "herda"})
                mg = re.match(r"(IRequestHandler|INotificationHandler|IConsumer|IHandleMessages|IStreamRequestHandler)\s*<\s*([\w.]+)", b)
                if mg:
                    arestas.append({"de": sym, "para": mg.group(2).split(".")[-1], "tipo": "trata"})
                else:
                    for tratado, origem in tratados_por_base(nome_bruto, b):
                        arestas.append({"de": sym, "para": tratado, "tipo": "trata", "origem": origem})
            transversais = {r"I(Stream)?PipelineBehavior|IRequest(Pre|Post)Processor|IRequestException(Handler|Action)\b": "pipeline",
                            r"IMiddleware": "middleware",
                            r"I(Async)?(Action|Result|Resource|Exception|Authorization)Filter": "filtro",
                            r"(Action|Result|Exception|Authorization)FilterAttribute": "filtro",
                            r"IExceptionHandler": "excecao", r"DelegatingHandler": "http-handler",
                            r"AuthorizationHandler": "autorizacao", r"IInterceptor": "interceptor",
                            r"(^|\.)ValueConverter\b": "conversor", r"(^|\.)JsonConverter(Factory)?\b": "conversor",
                            r"IHostedService|BackgroundService": "job", r"Profile$": "mapeamento",
                            r"AbstractValidator": "validacao",
                            r"I?(SaveChanges|DbCommand|DbConnection|DbTransaction|Materialization|QueryExpression)Interceptor":
                                "interceptor-ef",
                            r"IEndpointFilter": "filtro-endpoint", r"IStartupFilter": "startup",
                            r"IModelBinder(Provider)?$": "model-binder"}
            for b in bases:
                for padrao, rotulo in transversais.items():
                    if re.search(padrao, b):
                        n["transversal"] = rotulo
            tipos_usados = []
            for membro in no.children:
                tipo_membro = campo(membro, "type")
                if tipo_membro is None:
                    declaracao_variavel = next(
                        (filho for filho in membro.children if filho.type == "variable_declaration"),
                        None,
                    )
                    tipo_membro = campo(declaracao_variavel, "type") if declaracao_variavel else None
                if tipo_membro is not None:
                    tipos_usados.extend(_referencias_tipo_cs(texto(tipo_membro, src)))
            for parametro in _parametros_metodo_cs(no, src, genericos_dono):
                tipos_usados.extend(_referencias_tipo_cs(parametro["tipo_original"]))
            for tipo_usado in sorted(set(tipos_usados)):
                arestas.append({"de": sym, "para": tipo_usado, "tipo": "usa-tipo"})
            nos.append(n)
            for c in no.children:
                visitar(c, ns, sym, genericos_dono)
            return
        if t == "constructor_declaration" and classe:
            nome, id_base, assinatura, sym, parametros = _identidade_construtor_cs(
                no, src, classe, genericos_tipo,
            )
            corpo = texto(no, src)
            h = hash_corpo(corpo, texto(campo(no, "name"), src) if campo(no, "name") else None)
            tem_corpo = campo(no, "body") is not None
            declarativo = not tem_corpo
            somente_di = _construtor_somente_di_cs(no, src, parametros)
            metadados = _metadados_ast(
                no, src, "cs", tem_corpo=tem_corpo, declarativo=declarativo,
            )
            n = {
                "id": sym, "id_base": id_base, "nome": nome, "dono": classe,
                "assinatura": assinatura, "kind": "construtor", "lang": "cs",
                "arquivo": rel, "linha": no.start_point[0] + 1, "hash": h,
                "forma": hash_forma(corpo), "tam": len(corpo), "partial": False,
                "modifiers": _modificadores_cs(no, src),
                "parametros": _parametros_publicos_cs(parametros),
                "tem_corpo": tem_corpo, "declarativo": declarativo,
                "somente_di": somente_di,
                "metricas_construtor": {
                    "parametros": len(parametros),
                    "parametros_tipados": sum(bool(p.get("tipo_original")) for p in parametros),
                    "somente_di": int(somente_di),
                },
                "declaracoes": [declaracao(no, h, False, tem_corpo)],
                **metadados, "_corpo": corpo, "_tem_corpo": tem_corpo,
            }
            attrs = atributos(no)
            if attrs:
                n["atributos"] = [a for a, _ in attrs]
            nos.append(n)
            for parametro in parametros:
                tipo = parametro["tipo_original"]
                alvo_injecao = re.sub(r"<.*>", "", tipo)
                arestas.append({"de": classe, "para": alvo_injecao, "tipo": "injeta"})
                for tipo_usado in _referencias_tipo_cs(tipo):
                    arestas.append({"de": sym, "para": tipo_usado, "tipo": "usa-tipo"})
            for chamada in _chamadas_ast(no, src):
                arestas.append({"de": sym, "para": chamada, "tipo": "chama"})
            return
        if t == "property_declaration" and classe:
            nome_no = campo(no, "name")
            if nome_no is None:
                return
            nome_simples = texto(nome_no, src)
            explicita = next((c for c in no.children if c.type == "explicit_interface_specifier"), None)
            qualificador = (_tipo_cs_canonico(explicita, src, genericos_tipo or {}).rstrip(".")
                           if explicita is not None else "")
            nome = f"{qualificador}.{nome_simples}" if qualificador else nome_simples
            sym = f"{classe}.{nome}"
            corpo = texto(no, src)
            h = hash_corpo(corpo, nome_simples)
            tipo_no = campo(no, "type")
            tem_corpo = _tem_corpo_membro_cs(no)
            declarativo = not tem_corpo
            inicializador = _inicializador_cs(no, src)
            accessors = _papeis_accessors_cs(no, src)
            n = {
                "id": sym, "id_base": sym, "nome": nome, "dono": classe,
                "kind": "propriedade", "lang": "cs", "arquivo": rel,
                "linha": no.start_point[0] + 1, "hash": h, "forma": hash_forma(corpo),
                "tam": len(corpo), "tipo": texto(tipo_no, src) if tipo_no is not None else "",
                "modifiers": _modificadores_cs(no, src), "accessors": accessors,
                "tem_corpo": tem_corpo, "declarativo": declarativo,
                "declaracoes": [declaracao(no, h, False, tem_corpo)],
                **_metadados_ast(no, src, "cs", tem_corpo=tem_corpo,
                                 declarativo=declarativo),
                "_corpo": corpo,
            }
            if inicializador is not None:
                n["initializer"] = inicializador
            attrs = atributos(no)
            if attrs:
                n["atributos"] = [a for a, _ in attrs]
            nos.append(n)
            if tipo_no is not None:
                for tipo_usado in _referencias_tipo_cs(texto(tipo_no, src)):
                    arestas.append({"de": sym, "para": tipo_usado, "tipo": "usa-tipo"})
            for chamada in _chamadas_ast(no, src):
                arestas.append({"de": sym, "para": chamada, "tipo": "chama"})
            return
        if t in ("field_declaration", "event_field_declaration") and classe:
            variaveis = next((filho for filho in no.children if filho.type == "variable_declaration"), None)
            if variaveis is None:
                return
            tipo_no = campo(variaveis, "type")
            tipo_bruto = texto(tipo_no, src) if tipo_no is not None else ""
            mods = _modificadores_cs(no, src)
            attrs = atributos(no)
            for variavel in filhos(variaveis, "variable_declarator"):
                nome_no = campo(variavel, "name")
                if nome_no is None:
                    continue
                nome = texto(nome_no, src)
                sym = f"{classe}.{nome}"
                corpo = texto(variavel, src)
                h = hash_corpo(corpo, nome)
                inicializador = _inicializador_cs(variavel, src)
                n = {
                    "id": sym, "id_base": sym, "nome": nome, "dono": classe,
                    "kind": "evento" if t == "event_field_declaration" else "campo",
                    "lang": "cs", "arquivo": rel,
                    "linha": variavel.start_point[0] + 1, "hash": h,
                    "forma": hash_forma(corpo), "tam": len(corpo), "tipo": tipo_bruto,
                    "modifiers": mods, "readonly": "readonly" in mods,
                    "tem_corpo": False, "declarativo": True,
                    "declaracoes": [declaracao(variavel, h, False, False)],
                    **_metadados_ast(variavel, src, "cs", tem_corpo=False, declarativo=True),
                    "_corpo": corpo,
                }
                if attrs:
                    n["atributos"] = [a for a, _ in attrs]
                if inicializador is not None:
                    n["initializer"] = inicializador
                if t == "event_field_declaration":
                    n["event_field"] = True
                nos.append(n)
                for tipo_usado in _referencias_tipo_cs(tipo_bruto):
                    arestas.append({"de": sym, "para": tipo_usado, "tipo": "usa-tipo"})
                for chamada in _chamadas_ast(variavel, src):
                    arestas.append({"de": sym, "para": chamada, "tipo": "chama"})
            return
        if t == "indexer_declaration" and classe:
            nome, id_base, assinatura, sym, parametros = _identidade_indexer_cs(
                no, src, classe, genericos_tipo,
            )
            corpo = texto(no, src)
            h = hash_corpo(corpo)
            tipo_no = campo(no, "type")
            tem_corpo = _tem_corpo_membro_cs(no)
            declarativo = not tem_corpo
            attrs = atributos(no)
            n = {
                "id": sym, "id_base": id_base, "nome": nome, "dono": classe,
                "assinatura": assinatura, "kind": "indexer", "lang": "cs",
                "arquivo": rel, "linha": no.start_point[0] + 1, "hash": h,
                "forma": hash_forma(corpo), "tam": len(corpo),
                "tipo": texto(tipo_no, src) if tipo_no is not None else "",
                "parametros": _parametros_publicos_cs(parametros),
                "modifiers": _modificadores_cs(no, src),
                "accessors": _papeis_accessors_cs(no, src),
                "tem_corpo": tem_corpo, "declarativo": declarativo,
                "declaracoes": [declaracao(no, h, False, tem_corpo)],
                **_metadados_ast(no, src, "cs", tem_corpo=tem_corpo,
                                 declarativo=declarativo),
                "_corpo": corpo,
            }
            if attrs:
                n["atributos"] = [a for a, _ in attrs]
            nos.append(n)
            tipos_usados = ([texto(tipo_no, src)] if tipo_no is not None else [])
            tipos_usados.extend(p["tipo_original"] for p in parametros)
            for tipo_usado in sorted({r for bruto in tipos_usados for r in _referencias_tipo_cs(bruto)}):
                arestas.append({"de": sym, "para": tipo_usado, "tipo": "usa-tipo"})
            for chamada in _chamadas_ast(no, src):
                arestas.append({"de": sym, "para": chamada, "tipo": "chama"})
            return
        if t == "event_declaration" and classe:
            nome_no = campo(no, "name")
            if nome_no is None:
                return
            nome_simples = texto(nome_no, src)
            explicita = next((c for c in no.children if c.type == "explicit_interface_specifier"), None)
            qualificador = (_tipo_cs_canonico(explicita, src, genericos_tipo or {}).rstrip(".")
                           if explicita is not None else "")
            nome = f"{qualificador}.{nome_simples}" if qualificador else nome_simples
            sym = f"{classe}.{nome}"
            corpo = texto(no, src)
            h = hash_corpo(corpo, nome_simples)
            tipo_no = campo(no, "type")
            tem_corpo = _tem_corpo_membro_cs(no)
            declarativo = not tem_corpo
            attrs = atributos(no)
            n = {
                "id": sym, "id_base": sym, "nome": nome, "dono": classe,
                "kind": "evento", "lang": "cs", "arquivo": rel,
                "linha": no.start_point[0] + 1, "hash": h, "forma": hash_forma(corpo),
                "tam": len(corpo), "tipo": texto(tipo_no, src) if tipo_no is not None else "",
                "modifiers": _modificadores_cs(no, src),
                "accessors": _papeis_accessors_cs(no, src),
                "tem_corpo": tem_corpo, "declarativo": declarativo,
                "declaracoes": [declaracao(no, h, False, tem_corpo)],
                **_metadados_ast(no, src, "cs", tem_corpo=tem_corpo,
                                 declarativo=declarativo),
                "_corpo": corpo,
            }
            if attrs:
                n["atributos"] = [a for a, _ in attrs]
            nos.append(n)
            if tipo_no is not None:
                for tipo_usado in _referencias_tipo_cs(texto(tipo_no, src)):
                    arestas.append({"de": sym, "para": tipo_usado, "tipo": "usa-tipo"})
            for chamada in _chamadas_ast(no, src):
                arestas.append({"de": sym, "para": chamada, "tipo": "chama"})
            return
        if t == "method_declaration" and classe:
            nome, id_base, assinatura, sym, parametros, genericos = _identidade_metodo_cs(
                no, src, classe, genericos_tipo)
            nome_hash = texto(campo(no, "name"), src)
            attrs, corpo = atributos(no), texto(no, src)
            parcial = "partial" in _modificadores_cs(no, src)
            tem_corpo = campo(no, "body") is not None or any(c.type in ("block", "arrow_expression_clause") for c in no.children)
            h = hash_corpo(corpo, nome_hash)
            declarativo = not tem_corpo
            retorno_no = campo(no, "returns") or campo(no, "type")
            n = {"id": sym, "id_base": id_base, "nome": nome, "dono": classe,
                 "assinatura": assinatura, "kind": "metodo", "lang": "cs", "arquivo": rel,
                 "linha": no.start_point[0] + 1, "hash": h, "forma": hash_forma(corpo), "tam": len(corpo),
                 "tipo": texto(retorno_no, src) if retorno_no is not None else "",
                 "modifiers": _modificadores_cs(no, src),
                 "parametros": _parametros_publicos_cs(parametros),
                 "tem_corpo": tem_corpo, "declarativo": declarativo,
                 "partial": parcial, "declaracoes": [declaracao(no, h, parcial, tem_corpo)],
                 **_metadados_ast(no, src, "cs", tem_corpo=tem_corpo,
                                  declarativo=declarativo),
                 "_corpo": corpo, "_tem_corpo": tem_corpo,
                 "_contrato_partial": _contrato_partial_metodo_cs(no, src, genericos, parametros)}
            if attrs:
                n["atributos"] = [a for a, _ in attrs]
            contrato_http = http(attrs)
            if contrato_http:
                n.update({"kind": "endpoint", "http": contrato_http[0], "rota": contrato_http[1]})
                _mesclar_http_sinal(n, f"{contrato_http[0]} {contrato_http[1]}")
            if PALAVRA_MENSAGERIA.search(nome) or PALAVRA_MENSAGERIA.search(corpo[:200]):
                lits = re.findall(r'"([A-Za-z0-9_.\-]{4,})"', corpo)
                if lits:
                    n["literais"] = sorted(set(lits))[:6]
            nos.append(n)
            tipos_usados = []
            retorno_no = campo(no, "returns") or campo(no, "type")
            if retorno_no is not None:
                tipos_usados.extend(_referencias_tipo_cs(texto(retorno_no, src)))
            for parametro in parametros:
                tipos_usados.extend(_referencias_tipo_cs(parametro["tipo_original"]))
            for tipo_usado in sorted(set(tipos_usados)):
                arestas.append({"de": sym, "para": tipo_usado, "tipo": "usa-tipo"})
            for m in re.finditer(r"\b_?([a-z][A-Za-z0-9]*)\.([A-Z][A-Za-z0-9]*)\s*\(", corpo):
                arestas.append({"de": sym, "para": f"{m.group(1)}.{m.group(2)}", "tipo": "chama"})
            params = {p["nome"]: re.sub(r"<.*>", "", p["tipo_original"]).split(".")[-1]
                      for p in parametros if p["nome"]}
            tipos_locais = {**params, **_tipos_locais_cs(corpo)}
            for m in RE_DESPACHO_CS.finditer(corpo):
                if not RE_RECEPTOR_DESPACHO.search(m.group("receptor")):
                    continue  # _httpClient.SendAsync(request), _email.Send(msg): não é despacho de mensagem
                alvo = (m.group("novo") or tipos_locais.get(m.group("var") or "", "")).split(".")[-1]
                if alvo:
                    arestas.append({"de": sym, "para": alvo, "tipo": "despacha"})
            for m in RE_EVENTO_DOMINIO_CS.finditer(corpo):
                alvo = (m.group("novo") or tipos_locais.get(m.group("var") or "", "")).split(".")[-1]
                if alvo and (m.group("metodo") != "Raise" or alvo.endswith("Event")):
                    arestas.append({"de": sym, "para": alvo, "tipo": "despacha", "origem": "evento-de-dominio"})
            return
        for c in no.children:
            visitar(c, ns, classe, genericos_tipo)

    visitar(tree.root_node, "", None, {})


# Despacho de mensagem: `<receptor>.Send|Publish…(new X(…) | variável)`. O receptor tem de ser o
# mediator/barramento: sem esse portão, `_httpClient.SendAsync(request)` virava "despacha
# HttpRequestMessage". A variável se resolve pelo parâmetro ou pela declaração local
# (`var comando = new X(…)`, `X comando = …`) — o idioma dominante do .NET, que antes não ligava.
RE_DESPACHO_CS = re.compile(
    r"(?P<receptor>[\w.]+?)\s*\.\s*(?:Send|Publish|SendAsync|PublishAsync|Request|SendCommandAsync|PublishEventAsync|"
    r"Publicar|PublicarAsync|Enviar|EnviarAsync|Despachar|DespacharAsync)"
    r"\s*(?:<[^>]*>)?\s*\(\s*(?:new\s+(?P<novo>[\w.]+)|(?P<var>\w+)\b)")
RE_RECEPTOR_DESPACHO = re.compile(r"(?i)mediat|mediad|sender|publisher|publicad|bus\b|_bus|bus$|barramento|dispatch|"
                                  r"despach|messag|mensag|endpoint|session|commandprocessor|eventaggregator|context$")
# Evento de domínio levantado pela entidade; o mediator o publica no SaveChanges (guia de DDD da Microsoft).
RE_EVENTO_DOMINIO_CS = re.compile(
    r"(?:\b|\.)(?P<metodo>AddDomainEvent|RaiseDomainEvent|RegisterDomainEvent|Raise|AdicionarEventoDeDominio|"
    r"AdicionarEvento|RegistrarEventoDeDominio|RegistrarEvento)\s*\(\s*"
    r"(?:new\s+(?P<novo>[\w.]+)|(?P<var>\w+)\b)")
RE_DECLARACAO_LOCAL_CS = re.compile(
    r"\bvar\s+(?P<a>\w+)\s*=\s*new\s+(?P<ta>[\w.]+)"
    r"|\b(?P<tb>[A-Z][\w.]*)(?:<[^;=()]*>)?\??\s+(?P<b>[a-z_]\w*)\s*(?:=|;)"
    r"|\bvar\s+(?P<c>\w+)\s*=\s*(?P<tc>[A-Z]\w*(?:Command|Query|Event|Request|Notification|Message))\.\w+\s*\(")


def _tipos_locais_cs(corpo: str) -> dict[str, str]:
    """Variável local → tipo, pelo que a sintaxe do corpo prova (a última declaração vence)."""
    tipos = {}
    for m in RE_DECLARACAO_LOCAL_CS.finditer(corpo):
        nome = m.group("a") or m.group("b") or m.group("c")
        tipo = m.group("ta") or m.group("tb") or m.group("tc")
        if nome and tipo and tipo not in ("return", "await", "new"):
            tipos[nome] = re.sub(r"<.*$", "", tipo).split(".")[-1]
    return tipos


def _erro_colisao_cs(grupo: list[dict], motivo: str) -> RuntimeError:
    evidencias = []
    for n in sorted(grupo, key=lambda x: (x["arquivo"], x["linha"])):
        evidencias.append(f"{n['id']} | {n.get('assinatura', '-')} | {n['arquivo']}:{n['linha']}")
    return RuntimeError(motivo + ":\n  " + "\n  ".join(evidencias))


def _mesclar_sinais_cs(fragmentos: list[dict]) -> dict:
    sinais = _sinais_vazios()
    for n in fragmentos:
        atual = n.get("sinais", {})
        for chave in ("condicionais", "loops", "excecoes", "calculos", "literais", "chamadas"):
            sinais[chave] = sorted(set(sinais[chave]) | set(atual.get(chave, [])))
        for chave in ("http", "outros"):
            sinais["side_effects"][chave] = sorted(set(sinais["side_effects"][chave]) |
                                                      set(atual.get("side_effects", {}).get(chave, [])))
    return sinais


def _projeto_cs(raiz: Path, rel: str, cache: dict) -> str | None:
    """Nome do .csproj mais próximo acima do arquivo (o assembly dele)."""
    pasta = (raiz / rel).parent
    chave = str(pasta)
    if chave not in cache:
        achado = None
        atual = pasta
        while atual == raiz or raiz in atual.parents:
            projetos = sorted(atual.glob("*.csproj"))
            if projetos:
                achado = projetos[0].stem
                break
            atual = atual.parent
        cache[chave] = achado
    return cache[chave]


def desambiguar_tipos_entre_projetos(raiz: Path, nos: list[dict], arestas: list[dict],
                                     faixas: dict[str, tuple[int, int, int, int]]) -> None:
    """Mesmo nome qualificado em PROJETOS diferentes é tipo diferente (outro assembly), não colisão.

    O template de Clean Architecture põe `Microsoft.Extensions.DependencyInjection.DependencyInjection`
    em cada camada (Application, Infrastructure, Web) — o registro por camada que o §12 recomenda.
    Antes isso derrubava a extração inteira. Agora o id do tipo e de tudo que ele contém, naquele
    arquivo, ganha `@<Projeto>`, e as arestas que nasceram no arquivo acompanham."""
    tipos = defaultdict(list)
    for indice, n in enumerate(nos):
        if n.get("lang") == "cs" and n.get("tipo_declaracao_cs"):
            tipos[n["id"]].append(indice)
    cache: dict = {}
    for ident, indices in tipos.items():
        if len(indices) < 2 or all(nos[i].get("partial") for i in indices):
            continue
        projetos = {nos[i]["arquivo"]: _projeto_cs(raiz, nos[i]["arquivo"], cache) for i in indices}
        if None in projetos.values() or len(set(projetos.values())) != len(projetos):
            continue  # mesmo projeto (ou sem projeto): colisão de verdade, a consolidação decide
        for arquivo, projeto in projetos.items():
            novo = f"{ident}@{projeto}"
            renomear = lambda valor: (novo + valor[len(ident):]) if valor == ident or valor.startswith(ident + ".") else valor
            inicio_n, fim_n, inicio_a, fim_a = faixas.get(arquivo, (0, 0, 0, 0))
            for n in nos[inicio_n:fim_n]:
                if n["id"] == ident or n["id"].startswith(ident + "."):
                    n["id"] = renomear(n["id"])
                    n["id_base"] = renomear(n.get("id_base", n["id"]))
                    if n.get("dono"):
                        n["dono"] = renomear(n["dono"])
            for a in arestas[inicio_a:fim_a]:
                a["de"] = renomear(a["de"])


RE_COMPILACAO_CONDICIONAL = re.compile(r"^\s*(?://)?#if\b", re.MULTILINE)
RE_PASTA_DE_PLATAFORMA = re.compile(r"(^|/)Platforms/(Android|iOS|MacCatalyst|Windows|Tizen)/", re.IGNORECASE)


def _colisao_condicional(grupo: list[dict], raiz: Path | None) -> bool:
    """A mesma declaração duas vezes só é C# válido sob compilação condicional: `#if` (ou `//#if` de
    template do `dotnet new`) num dos arquivos, ou pastas de plataforma do MAUI (Platforms/iOS…)."""
    arquivos = {n["arquivo"] for n in grupo}
    if len(arquivos) == 1 or all(RE_PASTA_DE_PLATAFORMA.search(a.replace("\\", "/")) for a in arquivos):
        return True
    if raiz is None:
        return False
    for arquivo in arquivos:
        try:
            if RE_COMPILACAO_CONDICIONAL.search((raiz / arquivo).read_text(encoding="utf-8-sig", errors="replace")):
                return True
        except OSError:
            continue
    return False


def _primeira_declaracao(grupo: list[dict]) -> dict:
    alternativas = [f"{n['arquivo']}:{n['linha']}" for n in grupo[1:]]
    return {**grupo[0], "declaracao_condicional": True, "declaracoes_alternativas": alternativas}


def consolidar_nos_cs(nos: list[dict], raiz: Path | None = None) -> list[dict]:
    """Consolida partials depois de ler todos os arquivos e rejeita qualquer colisão semântica real.

    Colisão sob compilação condicional (`#if`, template, pasta de plataforma) não é real: fica a
    primeira declaração, com as alternativas anotadas, em vez de derrubar a extração inteira."""
    grupos, outros = defaultdict(list), []
    for n in nos:
        (grupos[n["id"]] if n.get("lang") == "cs" else outros).append(n)
    consolidados = []
    for ident, grupo in sorted(grupos.items()):
        grupo = sorted(grupo, key=lambda x: (x["arquivo"], x["linha"], x["hash"]))
        if len(grupo) > 1:
            eh_metodo = all(n["kind"] in ("metodo", "endpoint") for n in grupo)
            if eh_metodo:
                implementacoes = [n for n in grupo if n.get("_tem_corpo")]
                declaracoes = [n for n in grupo if not n.get("_tem_corpo")]
                contratos_partial = {n.get("_contrato_partial") for n in grupo}
                if (len(grupo) == 2 and all(n.get("partial") for n in grupo)
                        and len(implementacoes) == 1 and len(declaracoes) == 1
                        and len(contratos_partial) == 1):
                    base = dict(implementacoes[0])
                elif _colisao_condicional(grupo, raiz):
                    base = _primeira_declaracao(grupo)
                    grupo = grupo[:1]
                else:
                    raise _erro_colisao_cs(grupo, "colisão C# da mesma assinatura (não é definição+implementação partial legal)")
            elif not all(n.get("partial") for n in grupo) and _colisao_condicional(grupo, raiz):
                base = _primeira_declaracao(grupo)
                grupo = grupo[:1]
            else:
                if not all(n.get("partial") for n in grupo):
                    raise _erro_colisao_cs(grupo, "colisão C# de tipo; nem todas as declarações são partial")
                tipos = {n.get("tipo_declaracao_cs") for n in grupo}
                if len(tipos) != 1:
                    raise _erro_colisao_cs(grupo, "colisão C# de tipos de declaração incompatíveis")
                base = dict(grupo[0])
        else:
            base = dict(grupo[0])
        declaracoes = sorted({json.dumps(d, ensure_ascii=False, sort_keys=True): d
                              for n in grupo for d in n.get("declaracoes", [])}.values(),
                             key=lambda d: (d.get("arquivo", ""), d.get("linha", 0), d.get("hash", "")))
        base["declaracoes"] = declaracoes
        base["arquivo"], base["linha"] = declaracoes[0]["arquivo"], declaracoes[0]["linha"]
        for chave in ("bases", "atributos", "literais"):
            valores = [x for n in grupo for x in n.get(chave, [])]
            if valores:
                base[chave] = sorted(set(valores))
        base["sinais"] = _mesclar_sinais_cs(grupo)
        base["metricas_ast"] = _somar_metricas_ast([n.get("metricas_ast", {}) for n in grupo])
        base["tam"] = sum(n.get("tam", 0) for n in grupo)
        if len(grupo) > 1 and base.get("tipo_declaracao_cs"):
            corpos = [n.get("_corpo", "") for n in grupo]
            nome_hash = re.sub(r"`\d+$", "", nome_no_catalogo(base))
            base["hash"] = hash_corpo("\n".join(corpos), nome_hash)
            base["forma"] = hash_forma("\n".join(corpos))
            base["kind"] = _classificar_tipo_cs(base["tipo_declaracao_cs"], nome_hash,
                                                 base.get("bases", []), base.get("atributos", []))
            rotas_tipo = {n.get("rota") for n in grupo if n.get("rota") is not None}
            if len(rotas_tipo) > 1:
                raise _erro_colisao_cs(grupo, "partial type possui rotas-base conflitantes")
            if rotas_tipo:
                base["rota"] = next(iter(rotas_tipo))
        contratos = {(n.get("http"), n.get("rota")) for n in grupo if n.get("http")}
        if len(contratos) > 1:
            raise _erro_colisao_cs(grupo, "partial method possui contratos HTTP conflitantes")
        if contratos:
            base["kind"] = "endpoint"
            base["http"], base["rota"] = next(iter(contratos))
            _mesclar_http_sinal(base, f"{base['http']} {base['rota']}")
        base.pop("_corpo", None)
        base.pop("_tem_corpo", None)
        base.pop("_contrato_partial", None)
        consolidados.append(base)
    ids = [n["id"] for n in consolidados]
    if len(ids) != len(set(ids)):
        repetidos = sorted({i for i in ids if ids.count(i) > 1})
        raise RuntimeError("colisão interna após consolidação C#: " + "; ".join(
            f"{n['id']} @ {n['arquivo']}:{n['linha']} kind={n.get('kind')}" for n in consolidados if n["id"] in repetidos[:3]))
    return outros + consolidados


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

def _registro_por_contrato(contrato: str) -> str:
    """Registro de DI pela interface do transversal: `Add*<IContrato, Impl>`, `Add*<IContrato>(new Impl(...))`
    e a fábrica `Add*<IContrato>(sp => new Impl | (Impl)sp... | sp.GetRequiredService<Impl>())`."""
    fabrica = r"(?:new\s+([\w.]+)|\(\s*([\w.]+)\s*\)\s*\w|\w+\.GetRequiredService\s*<\s*([\w.]+))"
    return rf"\b{contrato}\s*(?:,\s*([\w.]+)\s*>|>\s*\(\s*(?:new\s+([\w.]+)|\w+\s*=>\s*{fabrica}))"


# Fábrica de lambda usada por AddHostedService/AddHttpMessageHandler: `x => new Impl`, `() => new Impl`, `(Impl)sp...`, GetRequiredService<Impl>.
_FABRICA_REG = r"\(\s*(?:\(\s*\)|\w+)\s*=>\s*(?:new\s+([\w.]+)|\(\s*([\w.]+)\s*\)\s*\w|\w+\.GetRequiredService\s*<\s*([\w.]+))"

RE_REG = [
    # (regex, tipo, escopo)  — grupo 1 = alvo (nome de tipo) quando houver
    (r"\.UseMiddleware\s*<\s*([\w.]+)", "middleware", "global"),
    (r"\.UseMiddleware\s*\(\s*typeof\s*\(\s*([\w.]+)", "middleware", "global"),
    (r"\.Use\s*\(\s*(?:async\s*)?\(", "middleware-inline", "global"),
    (r"\.Filters\.Add(?:Service)?\s*<\s*([\w.]+)", "filtro", "global"),
    (r"\.Filters\.Add(?:Service)?\s*\(\s*(?:new\s+|typeof\s*\(\s*)([\w.]+)", "filtro", "global"),
    (r"\[\s*(?:ServiceFilter|TypeFilter)(?:Attribute)?\s*\(\s*typeof\s*\(\s*([\w.]+)", "filtro", "atributo"),
    (r"Add(?:Transient|Scoped|Singleton)\s*\(\s*typeof\s*\(\s*I(?:Stream)?PipelineBehavior\s*<[^)]*\)\s*,\s*typeof\s*\(\s*([\w.]+)", "pipeline", "global"),
    (_registro_por_contrato(r"I(?:Stream)?PipelineBehavior\s*<.*>"), "pipeline", "global"),
    (r"\.Add(?:Open)?(?:Stream)?Behavior\s*(?:<\s*([\w.]+)|\(\s*typeof\s*\(\s*([\w.]+))", "pipeline", "global"),
    (r"\.Add(?:Open)?Request(?:Pre|Post)Processor\s*(?:<\s*([\w.]+)|\(\s*typeof\s*\(\s*([\w.]+))", "pipeline", "global"),
    (r"\.AddHostedService\s*(?:<\s*([\w.]+)|" + _FABRICA_REG + ")", "job", "global"),
    (_registro_por_contrato("IHostedService"), "job", "global"),
    (r"\.AddExceptionHandler\s*<\s*([\w.]+)", "excecao", "global"),
    (_registro_por_contrato("IExceptionHandler"), "excecao", "global"),
    (r"\.UseExceptionHandler\s*\(", "excecao-inline", "global"),
    (r"\.AddHttpMessageHandler\s*(?:<\s*([\w.]+)|" + _FABRICA_REG + ")", "http-handler", "cliente-http"),
    (r"\.AddMediatR\s*\(", "varredura:mediatr", "assembly"),
    (r"\.AddValidatorsFromAssembly", "varredura:validadores", "assembly"),
    (_registro_por_contrato(r"IValidator\s*<.*>"), "validacao", "di"),
    (r"\.AddAutoMapper\s*\(|\.AddMaps\s*\(", "varredura:automapper", "assembly"),
    (r"\.AddProfile\s*(?:<\s*([\w.]+)|\(\s*(?:new\s+|typeof\s*\(\s*)([\w.]+))", "mapeamento", "di"),
    (r"\.AddAuthorization\s*\(", "autorizacao", "global"),
    (_registro_por_contrato("IAuthorizationHandler"), "autorizacao", "global"),
    (r"\.AddEndpointFilter\s*(?:<\s*([\w.]+)|\(\s*new\s+([\w.]+))", "filtro-endpoint", "global"),
    (r"\.AddInterceptors\s*\(\s*(?:new\s+([\w.]+)|[^)]*?GetRequiredService\s*<\s*([\w.]+))", "interceptor-ef", "global"),
    (_registro_por_contrato(r"I(?:SaveChanges|DbCommand|DbConnection|DbTransaction|Materialization|QueryExpression|IdentityResolution)Interceptor"),
     "interceptor-ef", "global"),
    (r"\.InterceptedBy\s*\(\s*typeof\s*\(\s*([\w.]+)|\[\s*Intercept(?:Attribute)?\s*\(\s*typeof\s*\(\s*([\w.]+)", "interceptor", "di"),
    (_registro_por_contrato("IStartupFilter"), "startup", "global"),
    (r"ModelBinderProviders\.(?:Insert\s*\(\s*\d+\s*,|Add\s*\()\s*new\s+([\w.]+)", "model-binder", "global"),
    (r"\[\s*ModelBinder(?:Attribute)?\s*\(\s*(?:BinderType\s*=\s*)?typeof\s*\(\s*([\w.]+)|new\s+BinderTypeModelBinder\s*\(\s*typeof\s*\(\s*([\w.]+)",
     "model-binder", "atributo"),
    (r"\.Ha(?:s|ve)Conversion\s*(?:<\s*([A-Z][\w.]*)|\(\s*(?:new\s+|typeof\s*\(\s*)([\w.]+))", "conversor", "propriedade"),
    (r"\[\s*JsonConverter(?:Attribute)?\s*\(\s*typeof\s*\(\s*([\w.]+)", "conversor", "atributo"),
    (r"\.Converters\.Add\s*\(\s*new\s+([\w.]+)", "conversor", "global"),
]

# Uso direto: `new X(` ou `typeof(X)` fora do arquivo do próprio tipo prova que o transversal vive mesmo sem
# `Add*/Use*` — conversor passado por argumento ou em coleção, `ItemConverterType = typeof(X)`, binder instanciado.
RE_USO_DIRETO = re.compile(r"\bnew\s+(?:\w+\.)*([A-Z]\w*)\s*[({<]|\btypeof\s*\(\s*(?:\w+\.)*([A-Z]\w*)\s*[)<]")
RE_ARQUIVO_TESTE = re.compile(r"(^|/)(tests?|__tests__|specs?)/|(^|/)[^/]*\.Tests?/|(?-i:Tests?\.cs)$", re.I)

# MediatR registra por varredura (AddMediatR → RegisterServicesFromAssembly…) tudo que implementa estas
# interfaces — direto ou por uma base do próprio repositório (AggregateHandlerBase<T> : IRequestHandler<T, R>).
INTERFACES_MEDIATR = frozenset({
    "IRequestHandler", "INotificationHandler", "IStreamRequestHandler", "IPipelineBehavior", "IStreamPipelineBehavior",
    "IRequestPreProcessor", "IRequestPostProcessor", "IRequestExceptionHandler", "IRequestExceptionAction",
})

# O que o MECANISMO faz, independentemente de quem o escreveu. A presença do transversal sozinha não
# avisa que um ValidationBehavior interrompe o fluxo com 400 antes do handler: o efeito sim. O efeito
# específico daquele código (que regra valida, o que o filtro filtra) continua sendo anotação (§5).
EFEITO_TRANSVERSAL = {
    "pipeline": "roda em todo Send/Publish, antes e depois do handler: pode validar e interromper (400) antes dele, "
                "abrir transação, logar, repetir ou engolir a exceção e devolver resposta (IRequestExceptionHandler)",
    "middleware": "roda em toda requisição, na ordem de registro: pode responder sozinho e o endpoint nem roda",
    "filtro": "envolve a ação do controller: pode curto-circuitar, trocar a resposta ou engolir a exceção",
    "filtro-endpoint": "envolve o endpoint mínimo: pode validar, curto-circuitar ou trocar a resposta",
    "excecao": "decide o status e o corpo de todo erro não tratado — um 200 aqui esconde falha",
    "autorizacao": "decide 401/403 antes da ação rodar",
    "http-handler": "intercepta toda chamada do cliente HTTP: auth, log, retry ou troca de cabeçalho",
    "interceptor": "envolve as chamadas do serviço interceptado (proxy dinâmico): efeito antes e depois de cada método",
    "interceptor-ef": "intercepta o EF em toda gravação ou comando SQL: auditoria, soft delete ou eventos escondidos",
    "startup": "injeta middleware antes do pipeline do Program.cs: ordem invisível lendo o Program",
    "model-binder": "monta os parâmetros da ação antes do controller: o valor que chega pode não ser o do request",
    "conversor": "muda como o valor é gravado no banco ou serializado no JSON — é contrato",
    "validacao": "regras de entrada; com behavior de validação, reprova antes do handler",
    "job": "roda fora de requisição, no próprio agendamento, com o próprio escopo de DI",
    "mapeamento": "AutoMapper copia por nome: propriedade nova pode vazar para o DTO ou ficar sem valor em silêncio",
    "hub": "nó por onde muitos fluxos passam: bug aqui afeta todos",
}

# Armadilhas: configuração que muda o comportamento de MUITOS fluxos sem aparecer no caminho deles.
# (regex, tipo, efeito, como achar o alvo) — alvo: "entidade" (Entity<X> ou IEntityTypeConfiguration<X>),
# "dbcontext" (a classe DbContext do arquivo), "cliente-http" (AddHttpClient<X> do mesmo comando), "global".
ARMADILHAS_CS = [
    (r"\.HasQueryFilter\s*\(", "filtro-de-consulta", "entidade",
     "toda consulta de {alvo} sai filtrada (soft delete, tenant…): registro 'some' sem nada no fluxo; "
     "`IgnoreQueryFilters()` mostra tudo"),
    (r"\boverride\s+(?:async\s+)?(?:Task<int>|ValueTask<int>|int)\s+SaveChanges(?:Async)?\s*\(", "savechanges-sobrescrito",
     "dbcontext", "todo SaveChanges de {alvo} passa aqui: auditoria, eventos de domínio, soft delete ou carimbo de data "
                  "rodam escondidos no commit"),
    (r"QueryTrackingBehavior\.NoTracking\b", "sem-rastreamento-global", "dbcontext",
     "consultas não rastreadas por padrão: entidade carregada e alterada NÃO é salva sem Update/Attach"),
    (r"\.UseLazyLoadingProxies\s*\(", "lazy-loading", "dbcontext",
     "navegação carrega sob demanda: N+1 escondido em laço e exceção fora do contexto"),
    (r"\.EnableRetryOnFailure\s*\(", "retry-sql", "dbcontext",
     "o EF repete comandos em falha transitória: BeginTransaction manual precisa de CreateExecutionStrategy, senão lança"),
    (r"\.(?:AddStandardResilienceHandler|AddResilienceHandler|AddStandardHedgingHandler|AddPolicyHandler|"
     r"AddTransientHttpErrorPolicy)\s*\(", "resiliencia-http", "cliente-http",
     "a chamada HTTP de {alvo} repete em falha (retry/hedging/circuit breaker): POST não idempotente pode executar "
     "duas vezes, e o tempo total passa do timeout de uma tentativa"),
    (r"\bInvalidModelStateResponseFactory\s*=", "resposta-de-validacao", "global",
     "muda a resposta de erro de validação de modelo (400) de TODOS os endpoints de controller"),
    (r"\bSuppressModelStateInvalidFilter\s*=\s*true", "validacao-de-modelo-desligada", "global",
     "desliga o 400 automático: o controller recebe modelo inválido e precisa checar ModelState"),
    (r"\.(?:AddJsonOptions|ConfigureHttpJsonOptions)\s*\(|Configure<\s*(?:Microsoft\.AspNetCore\.Http\.Json\.)?JsonOptions\s*>",
     "serializacao-global", "global",
     "muda a serialização de todas as requisições e respostas (nomes, enums, nulos, datas): é contrato público"),
    (r"\bFallbackPolicy\s*=", "autorizacao-padrao", "global",
     "toda rota sem [AllowAnonymous] exige a política padrão: endpoint novo nasce protegido (ou aberto, se a política for nula)"),
    (r"\.(?:AddOutputCache|UseOutputCache|AddResponseCaching|UseResponseCaching)\s*\(", "cache-de-resposta", "global",
     "resposta pode vir do cache: dado alterado não aparece até expirar"),
    (r"\.(?:AddRateLimiter|UseRateLimiter)\s*\(", "limite-de-requisicoes", "global",
     "requisição acima do limite volta 429 antes do endpoint"),
]
TODOS_OS_CLIENTES_HTTP = "todos os clientes HTTP"
ESCOPO_ARMADILHA_HTTP = {"resposta-de-validacao", "validacao-de-modelo-desligada", "serializacao-global",
                         "autorizacao-padrao", "cache-de-resposta", "limite-de-requisicoes"}


def _alvo_armadilha(txt: str, pos: int, como: str) -> str:
    inicio = max(txt.rfind(";", 0, pos), txt.rfind("}", 0, pos), 0)
    comando = txt[inicio:pos]
    if como == "entidade":
        m = list(re.finditer(r"Entity\s*<\s*([\w.]+)\s*>", comando)) or \
            list(re.finditer(r"IEntityTypeConfiguration\s*<\s*([\w.]+)\s*>|EntityTypeBuilder\s*<\s*([\w.]+)\s*>", txt))
        return (m[-1].group(1) or m[-1].group(2) or "").split(".")[-1] if m else "(entidade não identificada)"
    if como == "dbcontext":
        m = re.search(r"class\s+(\w+)[^{;]*?:\s*[^{;]*?\b(?:Identity)?DbContext\b", txt) or \
            re.search(r"(?:AddDbContext|AddDbContextPool|AddDbContextFactory)\s*<\s*([\w.]+)", comando)
        return m.group(1).split(".")[-1] if m else "o DbContext"
    if como == "cliente-http":
        if "ConfigureHttpClientDefaults" in txt[max(0, pos - 600):pos]:
            return TODOS_OS_CLIENTES_HTTP
        m = list(re.finditer(r"AddHttpClient\s*<\s*([\w.]+)(?:\s*,\s*([\w.]+))?\s*>|AddHttpClient\s*\(\s*\"([^\"]+)\"", comando))
        if m:
            return (m[-1].group(1) or m[-1].group(3) or "").split(".")[-1]
        return "(cliente HTTP não identificado)"
    return "global"


def extrair_armadilhas(rel: str, src: bytes, armadilhas: list):
    txt = src.decode("utf-8", errors="replace")
    for rx, tipo, como, efeito in ARMADILHAS_CS:
        for m in re.finditer(rx, txt):
            alvo = _alvo_armadilha(txt, m.start(), como)
            linha = txt.count("\n", 0, m.start()) + 1
            armadilhas.append({"tipo": tipo, "alvo": alvo, "escopo": como, "arquivo": rel, "linha": linha,
                               "efeito": efeito.format(alvo=f"`{alvo}`"),
                               "trecho": txt.splitlines()[linha - 1].strip()[:140]})


def _consultas_codigo():
    """consultas_codigo.py da MESMA pasta (mesma geração do núcleo); None em instalação antiga, sem o módulo."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import consultas_codigo
    except ImportError:
        return None
    return consultas_codigo


def catalogo_de_indices(raiz: Path, mapeaveis: list, inventario: list) -> tuple[dict, dict, list]:
    """(índices por entidade — com o filtro de cada índice e os HasQueryFilter —, DbSets, navegações de coleção) lidos do
    snapshot do EF, da configuração, de atributos, de migrações (inclusive o SQL bruto delas), dos .sql e das
    propriedades `ICollection<Item> Itens` das classes."""
    modulo = _consultas_codigo()
    if modulo is None:
        return {}, {}, []
    entradas, dbsets, colecoes = [], {}, set()
    for _p, lang, src, rel, _arvore in mapeaveis:
        if lang != "cs":
            continue
        texto = src.decode("utf-8", errors="replace")
        if "DbSet" in texto:
            dbsets.update(modulo.dbsets_do_fonte(texto))
        if "<" in texto and hasattr(modulo, "colecoes_do_fonte"):
            colecoes |= modulo.colecoes_do_fonte(texto)
        if re.search(r"HasKey|HasIndex|HasAlternateKey|ToTable|HasOne|\[\s*Index\s*\(|\[\s*Key\s*\]|migrationBuilder|BuildModel|"
                     r"HasQueryFilter", texto):
            entradas += modulo.indices_do_fonte(rel, texto)
    for item in inventario:
        if item["caminho"].lower().endswith(".sql"):
            try:
                texto = (raiz / item["caminho"]).read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
            entradas += modulo.indices_do_fonte(item["caminho"], texto)
    return modulo.consolidar_indices(entradas, dbsets), dbsets, sorted(colecoes)


def armadilhas_no_fluxo(cat: dict, origem: str, passos: list) -> list[dict]:
    """Armadilhas que tocam este fluxo: as globais de HTTP numa porta HTTP; a de entidade, DbContext ou
    cliente HTTP quando algum passo (ou a classe dele) usa ou injeta o alvo."""
    armadilhas = cat.get("armadilhas") or []
    if not armadilhas:
        return []
    ids = {n["id"]: n for n in cat["nos"]}
    no_fluxo = {origem} | {p[1] for p in passos}
    donos = {dono_no_catalogo(ids[i]) for i in no_fluxo if i in ids}
    alvos_usados = {a["para"].split(".")[-1] for a in cat["arestas"]
                    if a["tipo"] in ("usa-tipo", "injeta") and (a["de"] in no_fluxo or a["de"] in donos)}
    alvos_usados |= {i.split(".")[-2] for i in no_fluxo if i.count(".") >= 1}
    eh_http = bool(ids.get(origem, {}).get("http"))
    usa_cliente_http = any(p[2].startswith("http") for p in passos) or any(
        x in ("HttpClient", "IHttpClientFactory") or x.endswith("Client") for x in alvos_usados)
    achadas = []
    for a in armadilhas:
        if a["tipo"] in ESCOPO_ARMADILHA_HTTP:
            if eh_http:
                achadas.append(a)
        elif a["alvo"] == TODOS_OS_CLIENTES_HTTP:
            if usa_cliente_http:
                achadas.append(a)
        elif a["alvo"] in alvos_usados:
            achadas.append(a)
    return achadas

def extrair_registros(rel: str, src: bytes, registros: list):
    txt = src.decode("utf-8", errors="replace")
    for i, linha in enumerate(txt.splitlines(), 1):
        for rx, tipo, escopo in RE_REG:
            m = re.search(rx, linha)
            if m:
                alvo = next((g for g in m.groups() if g), None)
                registros.append({"tipo": tipo, "alvo": (alvo or "").split(".")[-1].split("<")[0], "arquivo": rel, "linha": i, "escopo": escopo,
                                  "trecho": linha.strip()[:140]})


def extrair_usos_diretos(rel: str, src: bytes, usos: dict):
    """Até dois arquivos de produção e dois de teste por tipo, com a primeira linha em que ele é instanciado ou citado por typeof."""
    lado = "teste" if RE_ARQUIVO_TESTE.search(rel.replace("\\", "/")) else "producao"
    vistos = set()
    for i, linha in enumerate(src.decode("utf-8", errors="replace").splitlines(), 1):
        for m in RE_USO_DIRETO.finditer(linha):
            nome = m.group(1) or m.group(2)
            if nome not in vistos:
                vistos.add(nome)
                lista = usos.setdefault(nome, {"producao": [], "teste": []})[lado]
                if len(lista) < 2:
                    lista.append({"arquivo": rel, "linha": i, "trecho": linha.strip()[:140]})


def _uso_direto(n: dict, usos: dict, filhos: dict) -> dict | None:
    """Prova de uso de um transversal sem registro: herdado por outro tipo, ou `new`/`typeof` fora do próprio corpo
    (em outro arquivo, ou no mesmo arquivo antes da declaração — o que vem depois pode ser o próprio singleton)."""
    nome = nome_no_catalogo(n)
    herdeiros = [f for f in filhos.get(nome, []) if f is not n]
    if herdeiros:
        f = herdeiros[0]
        return {"tipo": "base", "arquivo": f["arquivo"], "linha": f["linha"], "trecho": f"{nome_no_catalogo(f)} : {nome}",
                "escopo": f"base de {len(herdeiros)} tipo(s) do repositório: a herança é o uso"}
    achados = usos.get(nome) or {}
    so_teste = "uso direto SÓ EM TESTE (new/typeof): em produção ninguém registra nem instancia"
    if RE_ARQUIVO_TESTE.search(n["arquivo"].replace("\\", "/")):
        so_teste = "uso direto no teste (new/typeof)"
    for lado, escopo in (("producao", "uso direto (new/typeof), sem registro global"), ("teste", so_teste)):
        for u in achados.get(lado, []):
            if u["arquivo"] != n["arquivo"] or u["linha"] < n["linha"]:
                return {"tipo": "uso-direto", "escopo": escopo, **u}
    return None


def _nomes_das_bases(n: dict) -> set:
    return {re.sub(r"<.*>", "", str(b)).strip().split(".")[-1] for b in n.get("bases") or []}


def _implementadores(nos: list, interfaces: frozenset) -> set:
    """ids dos tipos que implementam uma das interfaces, direto ou por uma cadeia de bases do catálogo (ponto fixo por nome)."""
    com_bases = [(n, _nomes_das_bases(n)) for n in nos if n.get("bases")]
    alcancados = set(interfaces)
    mudou = True
    while mudou:
        mudou = False
        for n, bases in com_bases:
            if nome_no_catalogo(n) not in alcancados and bases & alcancados:
                alcancados.add(nome_no_catalogo(n))
                mudou = True
    return {n["id"] for n, bases in com_bases if bases & alcancados}


def ligar_registros(cat: dict):
    """liga cada transversal ao(s) ponto(s) onde é registrado; marca os não registrados; ordem = ordem de execução na pipeline.
    Filtros por atributo em controller/endpoint viram escopo local. Handler do MediatR (direto ou por base) fica ligado à
    varredura do AddMediatR; hub (achado por grau) nunca é "não registrado"; `new X(`/`typeof(X)` em outro arquivo é uso direto."""
    nos = cat["nos"]; regs = cat.get("registros", []); usos = cat.pop("usos_diretos", None) or {}
    por_nome = defaultdict(list)
    for n in nos:
        por_nome[nome_no_catalogo(n)].append(n)
    # atributos de filtro aplicados localmente: [X] ou [ServiceFilter(typeof(X))] em controller/endpoint
    tipos_filtro = {nome_no_catalogo(n) for n in nos if n.get("transversal") in ("filtro", "autorizacao")}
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
            ident = f"{r['arquivo']}:{r['linha']}:{r['tipo']}"
            trecho = r["trecho"]
            nos.append({
                "id": ident, "id_base": ident, "nome": r["tipo"], "dono": "cs.inline",
                "kind": "classe", "lang": "cs", "arquivo": r["arquivo"], "linha": r["linha"],
                "hash": hash_corpo(trecho), "forma": hash_forma(trecho), "tam": len(trecho),
                "transversal": r["tipo"].replace("-inline", ""), "inline": True,
                "registros": [{"tipo": r["tipo"], "arquivo": r["arquivo"], "linha": r["linha"],
                               "escopo": "global", "trecho": trecho}],
                **_metadados_regex(),
            })
    varreduras = [r for r in regs if r["tipo"].startswith("varredura")]
    cat["varreduras"] = varreduras
    mediatr = [r for r in varreduras if r["tipo"] == "varredura:mediatr"][:1]
    if mediatr:
        tratadores = _implementadores(nos, INTERFACES_MEDIATR)
        for n in nos:
            if not n.get("registros") and n["id"] in tratadores:
                n["registros"] = [{"tipo": "varredura:mediatr", "arquivo": mediatr[0]["arquivo"], "linha": mediatr[0]["linha"],
                                   "escopo": "assembly (varredura)", "trecho": mediatr[0]["trecho"]}]
    filhos = defaultdict(list)
    for n in nos:
        for b in _nomes_das_bases(n):
            filhos[b].append(n)
    for n in nos:
        if n.get("transversal") == "hub":
            continue        # achado por grau: muitos chegam nele, e isso prova uso — "não registrado" seria falso
        if n.get("transversal") and not n.get("registros"):
            v = {"pipeline": "varredura:mediatr", "validacao": "varredura:validadores", "mapeamento": "varredura:automapper"}.get(n["transversal"])
            if v and any(r["tipo"] == v for r in varreduras):
                n["registros"] = [{"tipo": v, "arquivo": r["arquivo"], "linha": r["linha"], "escopo": "assembly (varredura)", "trecho": r["trecho"]}
                                  for r in varreduras if r["tipo"] == v][:1]
            elif uso := _uso_direto(n, usos, filhos):
                n["registros"] = [uso]
            else:
                n["nao_registrado"] = True


# ---------------------------------------------------------------- deriva

def carregar_json(p: Path):
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def anotacoes_por_simbolo(fonte: Path | str, regras_texto: str | None = None) -> dict:
    """Lê anotações de um Path ou de texto já migrado, sem exigir publicação intermediária."""
    out = {}
    if isinstance(fonte, Path):
        linhas = fonte.read_text(encoding="utf-8").splitlines() if fonte.exists() else []
        if regras_texto is None:
            pr = fonte.parent / "regras.md"
            regras_texto = pr.read_text(encoding="utf-8") if pr.exists() else ""
    else:
        linhas = fonte.splitlines()
        regras_texto = regras_texto or ""
    for ln in linhas:
        m = re.match(r"^\s*-\s*`([^`]+)`\s*[—-]+\s*(.*)$", ln)
        if m:
            out[m.group(1).strip()] = m.group(2).strip()
    for ln in regras_texto.splitlines():
        m = re.match(r"^##\s+`?([^`\s]+)`?\s*$", ln)
        if m and m.group(1) not in out:
            out[m.group(1)] = "(regras em regras.md)"
    return out


class ErroMigracaoAmbigua(RuntimeError):
    pass


class MigradorIdentidade:
    """Resolve referências do catálogo anterior sem escolher overloads por heurística silenciosa."""
    def __init__(self, antigo: dict | None, novo: dict):
        self.antigo = antigo or {"nos": []}
        self.novo = novo
        self.antigos_por_id = defaultdict(list)
        self.novos_por_id = defaultdict(list)
        self.novos_por_base = defaultdict(list)
        self.novos_por_hash = defaultdict(list)
        self.novos_por_arquivo_nome = defaultdict(list)
        for n in self.antigo.get("nos", []):
            self.antigos_por_id[n.get("id", "")].append(n)
        for n in novo.get("nos", []):
            self.novos_por_id[n.get("id", "")].append(n)
            self.novos_por_base[id_base_no_catalogo(n)].append(n)
            self.novos_por_arquivo_nome[(n.get("arquivo", ""), nome_no_catalogo(n))].append(n)
            hashes = {n.get("hash")} | {d.get("hash") for d in localizacoes_no_catalogo(n)}
            for valor in hashes - {None, ""}:
                self.novos_por_hash[valor].append(n)

    @staticmethod
    def _tem_hash(no: dict, valor: str | None) -> bool:
        return bool(valor) and (no.get("hash") == valor or any(d.get("hash") == valor for d in localizacoes_no_catalogo(no)))

    @staticmethod
    def _tem_local(no: dict, arquivo: str | None, linha: int | None) -> bool:
        if not arquivo:
            return False
        locais = [d for d in localizacoes_no_catalogo(no) if d.get("arquivo") == arquivo]
        return any(d.get("linha") == linha for d in locais) if linha is not None else bool(locais)

    @staticmethod
    def _kind_compativel(kind_antigo: str | None, kind_novo: str | None) -> bool:
        if not kind_antigo or kind_antigo == kind_novo:
            return True
        return {kind_antigo, kind_novo} == {"handler", "mensageria"}

    def candidatos_no_antigo(self, antigo: dict, hash_hint: str | None = None,
                              contexto: dict | None = None) -> list[dict]:
        contexto = contexto or {}
        ident = antigo.get("id", "")
        base_antiga = id_base_no_catalogo(antigo)
        diretos = (self.novos_por_id.get(ident, []) + self.novos_por_base.get(ident, [])
                   + self.novos_por_base.get(base_antiga, []))
        candidatos = list({n["id"]: n for n in diretos}.values())
        hash_esperado = hash_hint or antigo.get("hash")
        if not candidatos and hash_esperado:
            # Rename real: o hash de corpo apaga o próprio nome. Restringir por contrato evita
            # converter clones homônimos em rename silencioso.
            candidatos = list({n["id"]: n for n in self.novos_por_hash.get(hash_esperado, [])}.values())
            linguagem, kind = antigo.get("lang"), antigo.get("kind")
            candidatos = [n for n in candidatos
                           if (not linguagem or n.get("lang") == linguagem)
                           and (not kind or n.get("kind") == kind)]
            assinatura_antiga = antigo.get("assinatura")
            if assinatura_antiga:
                contrato_antigo = assinatura_antiga[assinatura_antiga.find("`"):] \
                    if "`" in assinatura_antiga else assinatura_antiga
                por_contrato = []
                for n in candidatos:
                    assinatura_nova = n.get("assinatura", "")
                    contrato_novo = assinatura_nova[assinatura_nova.find("`"):] \
                        if "`" in assinatura_nova else assinatura_nova
                    if contrato_novo == contrato_antigo:
                        por_contrato.append(n)
                candidatos = por_contrato
        arquivo = contexto.get("arquivo") or antigo.get("arquivo")
        if not candidatos and arquivo:
            candidatos = list({
                n["id"]: n
                for n in self.novos_por_arquivo_nome.get(
                    (arquivo, nome_no_catalogo(antigo)), []
                )
            }.values())
            linguagem, kind = antigo.get("lang"), antigo.get("kind")
            candidatos = [n for n in candidatos
                           if (not linguagem or n.get("lang") == linguagem)
                           and self._kind_compativel(kind, n.get("kind"))]
        if not candidatos:
            return []
        por_hash = [n for n in candidatos if self._tem_hash(n, hash_esperado)]
        if por_hash:
            candidatos = por_hash
        linha = contexto.get("linha") if "linha" in contexto else antigo.get("linha")
        por_local = [n for n in candidatos if self._tem_local(n, arquivo, linha)]
        if por_local:
            candidatos = por_local
        elif arquivo:
            por_arquivo = [n for n in candidatos if self._tem_local(n, arquivo, None)]
            if por_arquivo:
                candidatos = por_arquivo
        verbo = (contexto.get("http") or antigo.get("http") or "").upper()
        rota = contexto.get("rota") or antigo.get("rota_completa") or antigo.get("rota")
        if verbo or rota:
            por_contrato = [n for n in candidatos
                            if (not verbo or (n.get("http") or "").upper() == verbo)
                            and (not rota or rotas_casam(rota, n.get("rota_completa") or n.get("rota") or ""))]
            if por_contrato:
                candidatos = por_contrato
        return sorted(candidatos, key=lambda n: (n["id"], n.get("arquivo", ""), n.get("linha", 0)))

    def resolver_no_antigo(self, antigo: dict, estrito: bool = False) -> dict | None:
        candidatos = self.candidatos_no_antigo(antigo)
        if len(candidatos) == 1:
            return candidatos[0]
        if estrito and candidatos:
            self._falhar(antigo.get("id", ""), candidatos)
        return None

    def resolver(self, referencia: str, hash_hint: str | None = None,
                 contexto: dict | None = None, relevante: bool = True) -> str | None:
        atuais = self.novos_por_id.get(referencia, [])
        if len(atuais) == 1:
            return atuais[0]["id"]
        antigos = self.antigos_por_id.get(referencia, [])
        if not antigos:
            return None
        candidatos = {}
        for antigo in antigos:
            for n in self.candidatos_no_antigo(antigo, hash_hint, contexto):
                candidatos[n["id"]] = n
        lista = sorted(candidatos.values(), key=lambda n: n["id"])
        if len(lista) == 1:
            return lista[0]["id"]
        if relevante and lista:
            self._falhar(referencia, lista)
        return None

    @staticmethod
    def _falhar(referencia: str, candidatos: list[dict]):
        linhas = []
        for n in candidatos:
            locais = ", ".join(f"{d.get('arquivo')}:{d.get('linha')}" for d in localizacoes_no_catalogo(n))
            linhas.append(f"{n['id']} | {n.get('assinatura', '-')} | {locais}")
        raise ErroMigracaoAmbigua(f"referência ambígua `{referencia}`; candidatos:\n  " + "\n  ".join(linhas))


def _hash_estado(estado: dict, secao: str, simbolo: str) -> str | None:
    entrada = (estado.get(secao, {}) or {}).get(simbolo, {})
    return (entrada.get("h", {}) or {}).get(simbolo)


def _migrar_referencias_em_crase(texto_original: str, migrador: MigradorIdentidade,
                                  hints: dict[str, str] | None = None,
                                  contexto: dict | None = None) -> str:
    hints = hints or {}
    def trocar(m):
        ref = m.group(1)
        novo = migrador.resolver(ref, hints.get(ref), contexto, relevante=True)
        return f"`{novo or ref}`"
    return re.sub(r"`([^`]+)`", trocar, texto_original)


def migrar_estado_docs(estado: dict, migrador: MigradorIdentidade) -> dict:
    novo_estado = {}
    for secao, entradas in (estado or {}).items():
        if not isinstance(entradas, dict):
            novo_estado[secao] = entradas
            continue
        destino = {}
        for chave, entrada in entradas.items():
            if not isinstance(entrada, dict):
                destino[chave] = entrada
                continue
            hashes = entrada.get("h", {}) or {}
            nova_chave = migrador.resolver(chave, hashes.get(chave), relevante=True) or chave
            nova_entrada = json.loads(json.dumps(entrada, ensure_ascii=False))
            novos_hashes = {}
            for ref, valor in hashes.items():
                novo_ref = migrador.resolver(ref, valor, relevante=True) or ref
                if novo_ref in novos_hashes and novos_hashes[novo_ref] != valor:
                    raise ErroMigracaoAmbigua(f"estado-docs conflitante ao fundir `{ref}` em `{novo_ref}`")
                novos_hashes[novo_ref] = valor
            nova_entrada["h"] = novos_hashes
            if nova_chave in destino and destino[nova_chave] != nova_entrada:
                raise ErroMigracaoAmbigua(f"estado-docs possui entradas incompatíveis para `{nova_chave}`")
            destino[nova_chave] = nova_entrada
        novo_estado[secao] = destino
    for secao in ("anot", "regras", "fluxos"):
        novo_estado.setdefault(secao, {})
    return novo_estado


def migrar_anotacoes(texto_original: str, estado_antigo: dict, migrador: MigradorIdentidade) -> str:
    linhas = []
    for linha in texto_original.splitlines(keepends=True):
        m = re.match(r"^(\s*-\s*)`([^`]+)`(\s*[—-]+\s*)(.*?)(\r?\n)?$", linha)
        if not m:
            linhas.append(_migrar_referencias_em_crase(linha, migrador))
            continue
        antigo = m.group(2)
        novo = migrador.resolver(antigo, _hash_estado(estado_antigo, "anot", antigo), relevante=True) or antigo
        resto = _migrar_referencias_em_crase(m.group(4), migrador)
        linhas.append(f"{m.group(1)}`{novo}`{m.group(3)}{resto}{m.group(5) or ''}")
    return "".join(linhas)


def migrar_regras(texto_original: str, estado_antigo: dict, migrador: MigradorIdentidade) -> str:
    hints = {s: _hash_estado(estado_antigo, "regras", s) for s in (estado_antigo.get("regras", {}) or {})}
    linhas = []
    for linha in texto_original.splitlines(keepends=True):
        m = re.match(r"^(##\s+)([^`\r\n]+?)(\s*)(\r?\n)?$", linha)
        if m:
            antigo = m.group(2).strip()
            novo = migrador.resolver(antigo, hints.get(antigo), relevante=True)
            if novo:
                linha = f"{m.group(1)}{novo}{m.group(3)}{m.group(4) or ''}"
        linhas.append(_migrar_referencias_em_crase(linha, migrador, hints))
    return "".join(linhas)


def _blocos_markdown_preservados(texto_original: str) -> tuple[str, list[tuple[str, str]]]:
    partes = re.split(r"(?m)^##\s+", texto_original)
    cabecalho = partes[0]
    blocos = []
    for parte in partes[1:]:
        hdr, sep, corpo = parte.partition("\n")
        blocos.append((hdr, corpo if sep else ""))
    return cabecalho, blocos


def migrar_fluxos(texto_original: str, estado_antigo: dict, migrador: MigradorIdentidade) -> str:
    cabecalho, blocos = _blocos_markdown_preservados(texto_original)
    saida = [cabecalho.rstrip("\r\n")]
    for hdr, corpo in blocos:
        confianca = re.search(r"(?m)^confianca:\s*(\w+)", corpo)
        if confianca and confianca.group(1) == "gerado":
            saida.append(f"## {hdr}\n{corpo.rstrip()}")
            continue
        refs = re.findall(r"`([^`]+)`", hdr + "\n" + corpo)
        principal = refs[0] if refs else ""
        estado_fluxo = (estado_antigo.get("fluxos", {}) or {}).get(principal, {})
        hints = estado_fluxo.get("h", {}) if isinstance(estado_fluxo, dict) else {}
        contrato = re.search(r"\b(GET|POST|PUT|DELETE|PATCH)\s+([^\s—]+)", hdr, re.I)
        contexto = {"http": contrato.group(1), "rota": contrato.group(2)} if contrato else {}
        novo_hdr = _migrar_referencias_em_crase(hdr, migrador, hints, contexto)
        novo_corpo = _migrar_referencias_em_crase(corpo, migrador, hints, contexto)
        saida.append(f"## {novo_hdr}\n{novo_corpo.rstrip()}")
    return "\n\n".join(saida).rstrip() + "\n"


def _migrar_objeto_json(valor, migrador: MigradorIdentidade, hash_contexto: str | None = None):
    if isinstance(valor, list):
        return [_migrar_objeto_json(x, migrador, hash_contexto) for x in valor]
    if not isinstance(valor, dict):
        if isinstance(valor, str):
            direto = migrador.resolver(valor, hash_contexto, relevante=True)
            return direto or _migrar_referencias_em_crase(valor, migrador)
        return valor
    hash_local = valor.get("hash") if isinstance(valor.get("hash"), str) else hash_contexto
    novo = {}
    for chave, item in valor.items():
        nova_chave = migrador.resolver(chave, hash_local, relevante=True) or chave
        novo[nova_chave] = _migrar_objeto_json(item, migrador, hash_local)
    return novo


def migrar_mapa_semantico(texto_original: str, migrador: MigradorIdentidade) -> str:
    linhas = []
    for numero, linha in enumerate(texto_original.splitlines(), 1):
        if not linha.strip():
            linhas.append("")
            continue
        try:
            evento = json.loads(linha)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"mapa-semantico.jsonl inválido na linha {numero}: {exc}") from exc
        try:
            evento = _migrar_objeto_json(evento, migrador, evento.get("hash") if isinstance(evento, dict) else None)
        except ErroMigracaoAmbigua:
            # Referência antiga com mais de um candidato: não adivinhar. O evento fica com o id
            # antigo; se o símbolo sumiu do catálogo, arquivar_orfaos o guarda no arquivo.
            print(f"[extrair] overlay: evento da linha {numero} mantido sem migrar (referência ambígua)",
                  file=sys.stderr, flush=True)
        linhas.append(json.dumps(evento, ensure_ascii=False, separators=(",", ":")))
    return "\n".join(linhas) + ("\n" if texto_original.endswith(("\n", "\r")) else "")


ARQUIVO_ORFAOS = "mapa-semantico.arquivado.jsonl"


def arquivar_orfaos(mapa_txt: str, arquivo_txt: str, cat: dict) -> tuple[str, str | None, int, int]:
    """Tira do overlay ativo os eventos de símbolo ausente do catálogo e devolve os que voltaram.

    Não apaga leitura paga: o evento sai do overlay, mas fica no arquivo até `--podar-arquivo`.
    Evento de símbolo presente com outro hash fica no overlay, porque um revert o reativa.
    """
    ids = {n["id"] for n in cat["nos"]}
    pares = {(n["id"], n.get("hash")) for n in cat["nos"]}
    ativas: list[str] = []
    orfas: list[str] = []
    chaves_ativas: set[tuple] = set()
    for linha in mapa_txt.splitlines():
        if not linha.strip():
            continue
        evento = json.loads(linha)
        simbolo = evento.get("simbolo") if isinstance(evento, dict) else None
        if simbolo is not None and simbolo not in ids:
            orfas.append(linha)
            continue
        ativas.append(linha)
        if simbolo is not None:
            chaves_ativas.add((simbolo, evento.get("hash")))
    guardadas = [linha for linha in arquivo_txt.splitlines() if linha.strip()]
    vistas = set(guardadas)
    restantes: list[str] = []
    restauradas = 0
    for linha in guardadas:
        try:
            evento = json.loads(linha)
        except json.JSONDecodeError:
            restantes.append(linha)
            continue
        chave = (evento.get("simbolo"), evento.get("hash")) if isinstance(evento, dict) else None
        if chave in pares and chave not in chaves_ativas:
            ativas.append(linha)
            chaves_ativas.add(chave)
            restauradas += 1
        else:
            restantes.append(linha)
    novas = [linha for linha in orfas if linha not in vistas]
    restantes.extend(novas)
    novo_mapa = "\n".join(ativas) + "\n" if ativas else ""
    novo_arquivo = "\n".join(restantes) + "\n" if restantes else ("" if arquivo_txt else None)
    return novo_mapa, novo_arquivo, len(novas), restauradas


def podar_arquivo_orfaos(caminho: Path, manter: int) -> None:
    """Corta o arquivo de órfãos para os últimos `manter` eventos (append-only: posição = idade)."""
    if manter < 0:
        sys.exit("--podar-arquivo: N deve ser >= 0")
    if not caminho.exists():
        print("arquivo de órfãos ausente: nada a podar")
        return
    linhas = [linha for linha in caminho.read_text(encoding="utf-8").splitlines() if linha.strip()]
    cortadas = max(0, len(linhas) - manter)
    if cortadas == 0:
        print(f"arquivo de órfãos com {len(linhas)} evento(s): nada a podar")
        return
    mantidas = linhas[cortadas:]
    escrever_atomico(caminho, "\n".join(mantidas) + "\n" if mantidas else "")
    print(f"arquivo de órfãos podado: {cortadas} evento(s) cortado(s), {len(mantidas)} mantido(s)")


def migrar_decisoes(texto_original: str, migrador: MigradorIdentidade) -> str:
    try:
        objeto = json.loads(texto_original)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"decisoes-arquitetura.json inválido: {exc}") from exc
    return json.dumps(_migrar_objeto_json(objeto, migrador), ensure_ascii=False, indent=1) + "\n"


def calcular_deriva(antigo: dict | None, novo: dict, anot: dict,
                     migrador: MigradorIdentidade | None = None) -> dict:
    d = {"sumidos": [], "novos": [], "corpo_mudou": [], "renames": [], "anotacoes_orfas": [],
         "anotacoes_suspeitas": []}
    novos_por_id = {n["id"]: n for n in novo["nos"]}
    casados_novos = set()
    if antigo:
        antigos = antigo.get("nos", [])
        for velho in antigos:
            try:
                atual = migrador.resolver_no_antigo(velho, estrito=True) if migrador else novos_por_id.get(velho["id"])
            except ErroMigracaoAmbigua:
                # Renomeio ambíguo (ex.: propriedade removida com irmãs do mesmo formato):
                # não adivinhar. O nó antigo conta como sumido; o overlay dele fica órfão
                # e o símbolo volta para a fila, sem atribuição errada.
                print(f"[extrair] deriva: renomeio ambíguo tratado como sumido: {velho['id']}",
                      file=sys.stderr, flush=True)
                atual = None
            if atual:
                casados_novos.add(atual["id"])
                if velho["id"] != atual["id"] and not any(r["de"] == velho["id"] and r["para"] == atual["id"] for r in d["renames"]):
                    d["renames"].append({"de": velho["id"], "para": atual["id"]})
                if velho.get("hash") != atual.get("hash") and atual["id"] not in d["corpo_mudou"]:
                    d["corpo_mudou"].append(atual["id"])
            else:
                d["sumidos"].append(velho["id"])
        d["novos"] = [i for i in novos_por_id if i not in casados_novos]
    for sym in anot:
        if sym not in novos_por_id:
            d["anotacoes_orfas"].append(sym)
        elif sym in d["corpo_mudou"]:
            d["anotacoes_suspeitas"].append(sym)
    for chave in d:
        if isinstance(d[chave], list) and chave != "renames":
            d[chave] = sorted(set(d[chave]))
    return d


# ---------------------------------------------------------------- impacto

PESO = {"http-casada": 1.0, "trata-casada": 1.0, "injeta": 0.9, "herda": 0.9, "chama": 0.4, "http": 0.3, "despacha": 0.3}


def indice_impacto(cat: dict) -> tuple[dict, dict]:
    """Índice reverso reaproveitável: idêntico ao que `impacto` construía por chamada."""
    ids = {n["id"]: n for n in cat["nos"]}
    entrada = defaultdict(list)
    for a in cat["arestas"]:
        para = a["para"]
        entrada[para].append(a)
        if para not in ids:
            partes = para.split(".")
            entrada[partes[-1]].append(a)
            if len(partes) >= 2:
                entrada[".".join(partes[-2:])].append(a)
    return ids, entrada


def impacto(cat: dict, alvo: str, profundidade: int, indice=None):
    """Quem depende do alvo, usando identidade estrutural para não interpretar assinaturas como caminho.

    `indice` permite reaproveitar o índice reverso entre chamadas; sem ele o
    comportamento é o mesmo de antes, construindo o índice na hora.
    """
    ids, entrada = indice if indice is not None else indice_impacto(cat)
    fila = [(alvo, 1.0, 0)]
    visto = {}

    def empurrar(de, w, prof, tipo):
        if de == alvo:
            return
        if de not in visto or visto[de][0] < w:
            visto[de] = (w, prof, tipo)
            fila.append((de, w, prof))

    while fila:
        no_id, peso, prof = fila.pop(0)
        if prof >= profundidade:
            continue
        no = ids.get(no_id)
        chaves = chaves_no_catalogo(no) if no else {no_id, no_id.split(".")[-1]}
        for chave in chaves:
            for a in entrada.get(chave, []):
                if a["tipo"] == "chama" and no and no.get("kind") not in ("metodo", "endpoint", "funcao", "chamada-http"):
                    continue
                empurrar(a["de"], peso * PESO.get(a["tipo"], 0.3), prof + 1, a["tipo"])
        pai = dono_no_catalogo(no) if no else None
        if pai in ids and pai != no_id:
            empurrar(pai, peso * 0.9, prof + 1, "contem")
    return sorted(visto.items(), key=lambda kv: -kv[1][0])


def resolver_entrada(cat: dict, termo: str):
    """Aceita ID final/base, contrato HTTP ou nome/sufixo estrutural de símbolo."""
    nos = cat["nos"]
    ids = {n["id"]: n for n in nos}
    if termo in ids:
        return [termo]
    t = termo.strip()
    verbo, _, rota = t.partition(" ") if t.split(" ")[0].upper() in VERBOS_HTTP else ("", "", t)
    rota_n = normalizar_rota(rota).strip("/") if rota else ""
    achados = []
    for n in nos:
        if n["kind"] == "endpoint" and rota_n:
            rc = (n.get("rota_completa") or "").strip("/")
            if (not verbo or n.get("http") == verbo.upper()) and (rc == rota_n or rc.endswith("/" + rota_n) or rota_n.endswith("/" + rc)):
                achados.append(n["id"])
    if not achados and not verbo:
        achados = [n["id"] for n in nos
                   if t in chaves_no_catalogo(n) or id_base_no_catalogo(n).endswith("." + t)]
    return sorted(set(achados))


GRAU_TRANSVERSAL_CRITICO = 50
KINDS_MEMBRO = frozenset({"metodo", "construtor", "funcao", "endpoint", "propriedade", "campo", "chamada-http"})
RE_EVIDENCIA_ANOTACAO = re.compile(r"[\w./\\-]+\.\w{1,6}:\d+")


def anotacao_curada(texto: str | None) -> bool:
    """Anotação que vale como resposta para transversal crítico: cita onde o efeito está (arquivo:linha)."""
    return bool(texto and RE_EVIDENCIA_ANOTACAO.search(texto))


def tipos_e_bases(cat: dict, inicio: list) -> tuple[set, list]:
    """(ids dos tipos alcançados, transversais entre eles): os tipos de `inicio` (nós; membro conta pelo dono) e as
    bases de cada um, direto ou herdadas — é na base que mora o try/catch, a transação ou o retry que envolve o fluxo."""
    ids = {n["id"]: n for n in cat["nos"]}
    tipos_por_nome = defaultdict(list)
    for n in cat["nos"]:
        if n.get("kind") not in KINDS_MEMBRO:
            tipos_por_nome[nome_no_catalogo(n)].append(n)
    vistos, achados, pilha = set(), {}, []
    for n in inicio:
        if n.get("transversal"):
            achados[n["id"]] = n
        tipo = ids.get(dono_no_catalogo(n) or "") if n.get("kind") in KINDS_MEMBRO else n
        if tipo:
            pilha.append(tipo)
    while pilha:
        tipo = pilha.pop()
        if tipo["id"] in vistos:
            continue
        vistos.add(tipo["id"])
        if tipo.get("transversal"):
            achados[tipo["id"]] = tipo
        for nome in _nomes_das_bases(tipo):
            pilha += [b for b in tipos_por_nome.get(nome, []) if b["id"] not in vistos]
    return vistos, sorted(achados.values(), key=lambda n: (-n.get("grau_entrada", 0), n["id"]))


def transversais_no_fluxo(cat: dict, passos: list) -> tuple[set, list]:
    """(tipos alcançados, transversais atravessados): os passos, as bases dos tipos do caminho e, quando o fluxo
    despacha, os behaviors do pipeline — tudo que roda no caminho sem aparecer como passo."""
    ids = {n["id"]: n for n in cat["nos"]}
    por_nome = defaultdict(list)
    for n in cat["nos"]:
        if n.get("kind") not in KINDS_MEMBRO:
            por_nome[nome_no_catalogo(n)].append(n)
    inicio = []
    for _, no_id, via, *_ in passos:
        if no_id in ids:
            inicio.append(ids[no_id])
        elif via.startswith("herda"):
            inicio += por_nome.get(no_id.split(".")[-1], [])
    tipos, transversais = tipos_e_bases(cat, inicio)
    if any(via.startswith(("trata", "despacha")) for _, _, via, *_ in passos):
        ja = {n["id"] for n in transversais}
        transversais += [n for n in cat["nos"] if n.get("transversal") == "pipeline" and n["id"] not in ja]
    return tipos, transversais


def lacunas_de_transversal(transversais: list, anot: dict) -> list:
    """Transversais críticos (grau ≥ 50) sem anotação curada: lacuna bloqueante do /reuso que passe por eles."""
    return [n for n in transversais
            if n.get("grau_entrada", 0) >= GRAU_TRANSVERSAL_CRITICO and not anotacao_curada(anot.get(n["id"]))]


def linhas_transversais_no_fluxo(cat: dict, passos: list, pasta: Path, limite: int = 25) -> list:
    _, transversais = transversais_no_fluxo(cat, passos)
    if not transversais:
        return []
    anot = anotacoes_por_simbolo(pasta / "anotacoes.md")
    L = ["", "## Transversais no caminho (rodam sem aparecer como passo; a anotação é a resposta — sem ela, leia o arquivo:linha)"]
    for t in transversais[:limite]:
        a = anot.get(t["id"])
        L.append(f"- `{t['id']}` [{t['transversal']} · grau {t.get('grau_entrada', 0)}] — {t.get('arquivo')}:{t.get('linha')} — "
                 + (f"anotação: {a}" if a else "**sem anotação**"))
    if len(transversais) > limite:
        L.append(f"- … mais {len(transversais) - limite} (harness_transversais)")
    criticas = lacunas_de_transversal(transversais, anot)
    if criticas:
        L += ["", f"## LACUNA BLOQUEANTE — transversal de grau ≥ {GRAU_TRANSVERSAL_CRITICO} sem anotação curada"]
        L += [f"- `{t['id']}` ({t['transversal']}, grau {t.get('grau_entrada', 0)}) — leia {t.get('arquivo')}:{t.get('linha')} "
              "(o tipo inteiro: ele envolve todo fluxo que passa por aqui) e grave em `anotacoes.md`: "
              f"- `{t['id']}` — [transversal] <efeito: o que captura, engole, transaciona, repete ou devolve> "
              "(<arquivo>:<linha>)" for t in criticas]
        L.append("Sem essa anotação, o /reuso que passe por aqui não sai de `elaboracao` "
                 "(`python .harness/requisitos_trabalho.py <slug>` recusa e o portão não deixa gravar `pendente`).")
    return L


def fluxo(cat: dict, origem: str, profundidade: int):
    """Caminho forward; resolução fraca usa chaves estruturais, nunca fatias do ID assinado."""
    ids = {n["id"]: n for n in cat["nos"]}
    saida = defaultdict(list)
    for a in cat["arestas"]:
        saida[a["de"]].append(a)
    # Chegar na CLASSE do handler não basta: a regra está no método que trata a
    # mensagem. Ao entrar num handler, o roteiro desce até esse método.
    metodos_tratadores = defaultdict(list)
    for n in cat["nos"]:
        if n.get("kind") in ("metodo", "funcao") and RE_METODO_TRATADOR.match(nome_no_catalogo(n) or ""):
            metodos_tratadores[dono_no_catalogo(n)].append(n["id"])
    http_resolvidos = defaultdict(set)
    for a in cat["arestas"]:
        if a["tipo"] != "http-casada":
            continue
        endpoint = ids.get(a["para"])
        if endpoint:
            http_resolvidos[a["de"]].add(((endpoint.get("http") or "").upper(),
                                           normalizar_rota(endpoint.get("rota_completa") or "")))
    metodos_por_chave = defaultdict(list)
    for n in ids.values():
        if n.get("kind") in ("metodo", "endpoint", "funcao", "chamada-http"):
            for chave in chaves_no_catalogo(n):
                metodos_por_chave[chave].append(n["id"])
    for chave in metodos_por_chave:
        metodos_por_chave[chave] = sorted(set(metodos_por_chave[chave]))
    passos, visto, fila = [], {origem}, [(origem, 0, "entrada")]
    while fila:
        no_id, prof, via = fila.pop(0)
        n = ids.get(no_id)
        passos.append((prof, no_id, via, (n or {}).get("arquivo"), (n or {}).get("linha"), (n or {}).get("literais", [])))
        if prof >= profundidade:
            continue
        candidatos = list(saida.get(no_id, []))
        pai = dono_no_catalogo(n) if n else None
        if pai in ids:
            candidatos += [a for a in saida.get(pai, []) if a["tipo"] == "injeta"]
        for a in candidatos:
            alvo = a["para"]
            if a["tipo"] == "http":
                verbo, _, rota = alvo.partition(" ")
                if (verbo.upper(), normalizar_rota(rota)) in http_resolvidos.get(a["de"], set()):
                    continue
            if a["tipo"] == "chama":
                chaves = [alvo, alvo.split(".")[-1]]
                resolvidos = sorted({c for chave in chaves for c in metodos_por_chave.get(chave, [])})
                for c in resolvidos[:4]:
                    if c not in visto:
                        visto.add(c)
                        fila.append((c, prof + 1, "chama" + ("?" if len(resolvidos) > 1 else "")
                                     + (f" ({a['origem']})" if a.get("origem") else "")))
                if not resolvidos:
                    passos.append((prof + 1, alvo, "chama (fora do mapa)", None, None, []))
            elif a["tipo"] in ("injeta", "http", "http-casada", "herda", "trata-casada",
                               "publica-em", "consome-de"):
                if alvo not in visto:
                    visto.add(alvo)
                    via = a["tipo"] + (f" ({a['origem']})" if a.get("origem") else "")
                    fila.append((alvo, prof + 1, via))
                    if a["tipo"] == "trata-casada":
                        for metodo in metodos_tratadores.get(alvo, []):
                            if metodo not in visto:
                                visto.add(metodo)
                                fila.append((metodo, prof + 1, "trata (método)"))
            elif a["tipo"] == "despacha" and not any(x["tipo"] == "trata-casada" and x["de"] == no_id
                                                        for x in saida.get(no_id, [])):
                passos.append((prof + 1, f"despacha {alvo}", "despacha (handler fora do mapa)", None, None, []))
    return passos


# ---------------------------------------------------------------- saúde: churn, correções, acoplamento temporal, erros de produção

RE_FIX = re.compile(r"\b(fix|bug|hotfix|corrig|correç|ajust|erro|falha|revert)\w*", re.I)
RE_BRANCH_FIX = re.compile(r"\b(bugfix|hotfix|fix)/", re.I)
RE_BRANCH_FEAT = re.compile(r"\b(feature|feat)/", re.I)

def _executar_git(raiz: Path, *args, timeout=120) -> tuple[int | None, str]:
    import subprocess
    try:
        processo = subprocess.run(
            ["git", *args], cwd=raiz, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
        return processo.returncode, processo.stdout
    except Exception:
        return None, ""


def _git(raiz: Path, *args, timeout=120) -> str:
    codigo, stdout = _executar_git(raiz, *args, timeout=timeout)
    return stdout if codigo == 0 else ""


def hash_catalogo_canonico(cat: dict) -> str:
    """Identidade do conteúdo técnico; metadados de execução não participam do hash."""
    canonico = {chave: valor for chave, valor in cat.items()
                if chave not in {"quando", "raiz", "geracao"}}
    serializado = json.dumps(
        canonico, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(serializado.encode("utf-8")).hexdigest()


def construir_geracao(cat: dict, raiz: Path) -> dict:
    catalogo_hash = hash_catalogo_canonico(cat)
    codigo_repo, dentro_repo = _executar_git(raiz, "rev-parse", "--is-inside-work-tree")
    git_disponivel = codigo_repo == 0 and dentro_repo.strip().lower() == "true"
    head = None
    dirty = None
    if git_disponivel:
        codigo_head, head_stdout = _executar_git(raiz, "rev-parse", "HEAD")
        if codigo_head == 0 and head_stdout.strip():
            head = head_stdout.strip()
        codigo_status, status_stdout = _executar_git(
            raiz, "status", "--porcelain=v1", "--untracked-files=all", "--", ".",
            ":(exclude).harness/**", ":(exclude).harness-staging-*/**",
            ":(exclude).harness-retiring-*/**",
        )
        dirty = bool(status_stdout) if codigo_status == 0 else None
    return {
        "id": f"sha256:{catalogo_hash}",
        "origem": "git" if git_disponivel else "catalogo",
        "head": head,
        "dirty": dirty,
        "catalogo_hash": catalogo_hash,
    }


def _inventario_por_caminho(cat: dict | None) -> dict[str, dict]:
    return {
        item["caminho"]: item
        for item in (cat or {}).get("inventario_arquivos", [])
        if isinstance(item, dict) and item.get("caminho")
    }


def _mudancas_git(raiz: Path, head_anterior: str | None,
                   head_atual: str | None) -> list[dict]:
    if not head_anterior or not head_atual or head_anterior == head_atual:
        return []
    codigo, stdout = _executar_git(
        raiz, "-c", "core.quotepath=false", "diff", "--name-status",
        "--find-renames", head_anterior, head_atual, "--", ".",
        ":(exclude).harness/**", ":(exclude).harness-staging-*/**",
        ":(exclude).harness-retiring-*/**",
    )
    if codigo != 0:
        return []
    mudancas = []
    estados = {"A": "adicionado", "D": "removido", "M": "modificado",
               "T": "modificado", "U": "modificado", "C": "adicionado"}
    for linha in stdout.splitlines():
        partes = linha.split("\t")
        if len(partes) < 2 or not partes[0]:
            continue
        codigo_estado = partes[0][0].upper()
        if codigo_estado == "R" and len(partes) >= 3:
            mudancas.append({"estado": "renomeado", "de": partes[1].replace("\\", "/"),
                             "para": partes[2].replace("\\", "/")})
        elif codigo_estado in estados:
            caminho = partes[-1].replace("\\", "/")
            mudancas.append({"estado": estados[codigo_estado], "caminho": caminho})
    return mudancas


def calcular_arquivos_tocados(antigo: dict | None, novo: dict, raiz: Path,
                               geracao_atual: dict) -> tuple[list[dict], list[dict]]:
    """Une o intervalo Git ao delta final do inventário; o inventário é o fallback autoritativo."""
    inventario_antigo = _inventario_por_caminho(antigo)
    inventario_novo = _inventario_por_caminho(novo)
    head_anterior = ((antigo or {}).get("geracao") or {}).get("head")
    mudancas_git = _mudancas_git(raiz, head_anterior, geracao_atual.get("head")) \
        if geracao_atual.get("origem") == "git" else []

    renames: dict[tuple[str, str], dict] = {}
    for mudanca in mudancas_git:
        if mudanca["estado"] != "renomeado":
            continue
        par = (mudanca["de"], mudanca["para"])
        renames[par] = {"de": par[0], "para": par[1], "origens": {"git"}}

    antigos_somente = set(inventario_antigo) - set(inventario_novo)
    novos_somente = set(inventario_novo) - set(inventario_antigo)
    por_hash_antigo, por_hash_novo = defaultdict(list), defaultdict(list)
    for caminho in antigos_somente:
        valor = inventario_antigo[caminho].get("hash")
        if valor:
            por_hash_antigo[valor].append(caminho)
    for caminho in novos_somente:
        valor = inventario_novo[caminho].get("hash")
        if valor:
            por_hash_novo[valor].append(caminho)
    for valor in sorted(set(por_hash_antigo) & set(por_hash_novo)):
        origens, destinos = sorted(por_hash_antigo[valor]), sorted(por_hash_novo[valor])
        if len(origens) == 1 and len(destinos) == 1:
            par = (origens[0], destinos[0])
            renames.setdefault(par, {"de": par[0], "para": par[1], "origens": set()})
            renames[par]["origens"].add("catalogo")

    caminhos_renomeados = {caminho for par in renames for caminho in par}
    tocados: dict[str, dict] = {}

    def registrar(caminho: str, estado: str, origem: str) -> None:
        if caminho in caminhos_renomeados:
            return
        item = tocados.setdefault(caminho, {
            "caminho": caminho,
            "estado": estado,
            "hash_anterior": inventario_antigo.get(caminho, {}).get("hash"),
            "hash_atual": inventario_novo.get(caminho, {}).get("hash"),
            "origens": set(),
        })
        item["origens"].add(origem)
        if origem == "catalogo":
            item["estado"] = estado

    for mudanca in mudancas_git:
        if mudanca["estado"] != "renomeado":
            registrar(mudanca["caminho"], mudanca["estado"], "git")
    for caminho in sorted(set(inventario_antigo) & set(inventario_novo)):
        if inventario_antigo[caminho].get("hash") != inventario_novo[caminho].get("hash"):
            registrar(caminho, "modificado", "catalogo")
    for caminho in sorted(antigos_somente):
        registrar(caminho, "removido", "catalogo")
    for caminho in sorted(novos_somente):
        registrar(caminho, "adicionado", "catalogo")

    renames_saida = []
    for (origem, destino), item in sorted(renames.items()):
        renames_saida.append({
            "de": origem,
            "para": destino,
            "hash_anterior": inventario_antigo.get(origem, {}).get("hash"),
            "hash_atual": inventario_novo.get(destino, {}).get("hash"),
            "origens": sorted(item["origens"]),
        })
        tocados[destino] = {
            "caminho": destino,
            "caminho_anterior": origem,
            "estado": "renomeado",
            "hash_anterior": inventario_antigo.get(origem, {}).get("hash"),
            "hash_atual": inventario_novo.get(destino, {}).get("hash"),
            "origens": sorted(item["origens"]),
        }
    tocados_saida = []
    for item in sorted(tocados.values(), key=lambda x: (x["caminho"], x.get("caminho_anterior", ""))):
        pronto = dict(item)
        if isinstance(pronto.get("origens"), set):
            pronto["origens"] = sorted(pronto["origens"])
        tocados_saida.append(pronto)
    return tocados_saida, renames_saida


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
        diff = _git(raiz, "diff", "-U0", "--no-color", "--diff-filter=AM", a, b, "--",
                    "*.cs", "*.ts", "*.tsx", "*.py", "*.js", "*.jsx", "*.mjs", "*.cjs")
        arq = None
        for ln in diff.splitlines():
            if ln.startswith("+++ b/"):
                arq = ln[6:].strip().replace("\\", "/")
            elif ln.startswith("@@") and arq:
                m = re.search(r"\+(\d+)(?:,(\d+))?", ln)
                if m: u["hunks"].append((arq, int(m.group(1)), int(m.group(2) or 1)))
    return unidades, metodo


def atribuir_hunks(cat: dict, unidades: list) -> dict:
    """Atribui hunks às localizações físicas e sobe ao dono estrutural do membro."""
    por_arq = defaultdict(list)
    ids = {n["id"]: n for n in cat["nos"]}
    for n in cat["nos"]:
        for local in localizacoes_no_catalogo(n):
            if local.get("arquivo") and local.get("linha") is not None:
                por_arq[local["arquivo"]].append((local["linha"], n["id"]))
    for a in por_arq:
        por_arq[a] = sorted(set(por_arq[a]))
    import bisect
    contagem = defaultdict(lambda: {"bugfix": 0, "feature": 0, "outro": 0, "msgs": []})
    for u in unidades:
        tocados = set()
        for arq, linha, _n in u["hunks"]:
            lst = por_arq.get(arq)
            if not lst:
                continue
            i = bisect.bisect_right(lst, (linha, "\uffff")) - 1
            if i >= 0:
                simbolo = lst[i][1]
                tocados.add(simbolo)
                dono = dono_no_catalogo(ids.get(simbolo, {}))
                if dono in ids:
                    tocados.add(dono)
        for sym in tocados:
            contagem[sym][u["tipo"]] += 1
            if u["tipo"] == "bugfix" and len(contagem[sym]["msgs"]) < 5:
                contagem[sym]["msgs"].append(u["msg"][:70])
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
        if culpados:
            L.append("  onde os bugfixes caíram: " + ", ".join(
                f"`{nome_no_catalogo(ids.get(c, {'id': c}))}`×{bug(c)}"
                for c in sorted(culpados, key=lambda c: -bug(c))[:4]))
        if erros_exc.get(n["id"]): L.append("  exceções: " + "; ".join(f"{k} ×{v}" for k, v in sorted(erros_exc[n["id"]].items(), key=lambda x: -x[1])[:3]))
    # --- 2) por classe / handler
    L += ["", "## 2. Por classe e handler — a unidade de regra (com MediatR, um handler = um comando), top 25"]
    classes = [(n, bug(n["id"]), feat(n["id"])) for n in cat["nos"] if n["kind"] not in ("metodo", "endpoint", "contrato", "interface") and bug(n["id"])]
    for n, b, f in sorted(classes, key=lambda x: -x[1])[:25]:
        mets = [(m["id"], bug(m["id"])) for m in cat["nos"]
                if m["kind"] in ("metodo", "endpoint") and dono_no_catalogo(m) == n["id"] and bug(m["id"])]
        L.append(f"- `{n['id']}` [{n.get('transversal') or n['kind']}] — bugfixes {b}, features {f}" + (" · **transversal: bug aqui afeta todos**" if n.get("transversal") else ""))
        if mets:
            L.append("  métodos: " + ", ".join(
                f"`{nome_no_catalogo(ids.get(m, {'id': m}))}`×{c}"
                for m, c in sorted(mets, key=lambda x: -x[1])[:5]))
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
    tags = {"portas": {}, "hosts": {}, "janela_dias": dias, "quando": quando,
            "geracao": cat.get("geracao")}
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
    L += ["", "## Como usar",
          "- `/reuso` cita a tag da porta (seção 1) e dos símbolos com ≥2 bugfixes (seção 2) para cada nó do dossiê: `alto` = teste antes, plano menor, `/impacto` obrigatório.",
          "- Seção 2 responde 'qual handler dói'; seção 3 responde 'a dor está em regra de negócio ou em encanamento' — se 2 está cheia e 3 vazia, os bugs não são de regra.",
          "- Fluxo que sobe de posição entre duas janelas depois de correções em OUTRO fluxo = migração de bug; o par aparece em Acoplamento temporal.",
          "- Política por porta (rate limit, retry, alerta) decide-se por esta lista, não por intuição."]
    return "\n".join(L) + "\n", json.dumps(tags, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- estado persistente, fluxos, pendentes

NEGOCIO = ("controller", "endpoint", "handler", "mensageria", "servico", "repositorio")
RE_BLOCO = re.compile(r"^##\s+(.*)$", re.M)
RE_SIM_HDR = re.compile(r"`([^`]+)`")

def nos_de_negocio(cat: dict) -> list:
    ids = {n["id"]: n for n in cat["nos"]}
    out = []
    for n in cat["nos"]:
        if n["kind"] in NEGOCIO or n.get("transversal"):
            out.append(n)
        elif n["kind"] == "metodo":
            pai = ids.get(dono_no_catalogo(n))
            if pai and pai["kind"] in ("handler", "servico", "mensageria", "repositorio"):
                out.append(n)
    prio = {k: i for i, k in enumerate(NEGOCIO + ("metodo",))}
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


def sincronizar_textos_migrados_estado(estado: dict, anot: dict, regras_texto: str,
                                       fluxos_texto: str) -> dict:
    """Atualiza só o hash textual após reescrever IDs; hashes de código confirmados permanecem antigos."""
    est = json.loads(json.dumps(estado, ensure_ascii=False))
    fontes = {"anot": anot,
              "regras": {k: corpo for k, (_hdr, corpo) in ler_blocos(regras_texto).items()},
              "fluxos": {k: corpo for k, (_hdr, corpo) in ler_blocos(fluxos_texto).items()}}
    for secao, valores in fontes.items():
        for simbolo, conteudo in valores.items():
            if simbolo in est.get(secao, {}):
                est[secao][simbolo]["t"] = h_txt(conteudo)
    return est


def atualizar_estado(pasta: Path, cat: dict, anot: dict, confirmar: str | None,
                     estado_inicial: dict | None = None, regras_texto: str | None = None,
                     fluxos_texto: str | None = None) -> tuple[dict, dict]:
    """Calcula estado e suspeitas em memória; a publicação pertence exclusivamente ao commit final."""
    ids = {n["id"]: n["hash"] for n in cat["nos"]}
    est = json.loads(json.dumps(estado_inicial, ensure_ascii=False)) if estado_inicial is not None \
        else (carregar_json(pasta / "estado-docs.json") or {"anot": {}, "regras": {}, "fluxos": {}})
    for chave in ("anot", "regras", "fluxos"):
        est.setdefault(chave, {})
    if regras_texto is None:
        regras_texto = (pasta / "regras.md").read_text(encoding="utf-8") if (pasta / "regras.md").exists() else ""
    if fluxos_texto is None:
        fluxos_texto = (pasta / "fluxos-e2e.md").read_text(encoding="utf-8") if (pasta / "fluxos-e2e.md").exists() else ""
    regras = ler_blocos(regras_texto)
    fluxos = ler_blocos(fluxos_texto)
    susp = {"anot": [], "regras": [], "fluxos": []}

    def passo(chave, sym, conteudo, hashes: dict):
        atual = est[chave].get(sym)
        th = h_txt(conteudo)
        if confirmar in ("todos", sym) or (confirmar and confirmar in hashes) or atual is None or atual.get("t") != th:
            est[chave][sym] = {"t": th, "h": hashes}
            return
        if any(atual.get("h", {}).get(k) != v for k, v in hashes.items() if k in atual.get("h", {})) or \
           any(k not in atual.get("h", {}) for k in hashes):
            susp[chave].append(sym)

    for sym, conteudo in anot.items():
        if sym in ids and not conteudo.startswith("(regras"):
            passo("anot", sym, conteudo, {sym: ids[sym]})
    for sym, (_hdr, corpo) in regras.items():
        if sym in ids:
            passo("regras", sym, corpo, {sym: ids[sym]})
    for porta, (hdr, corpo) in fluxos.items():
        m = re.search(r"^confianca:\s*(\w+)", corpo, re.M)
        if m and m.group(1) == "gerado":
            continue
        refs = {x: ids[x] for x in set(RE_SIM_HDR.findall(hdr + "\n" + corpo)) if x in ids}
        if refs:
            passo("fluxos", porta, corpo, refs)
    for chave, vivos in (("anot", anot), ("regras", regras), ("fluxos", fluxos)):
        for k in list(est[chave]):
            if k not in vivos:
                del est[chave][k]
    return est, susp


def esqueleto_fluxo(cat: dict, n: dict, topologia: str) -> str:
    ids = {x["id"]: x for x in cat["nos"]}
    if n["kind"] == "mensageria" and not n.get("literais"):
        n = dict(n, literais=sorted({l for m in cat["nos"] if dono_no_catalogo(m) == n["id"]
                                    for l in m.get("literais", [])}))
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
    ctrl = dono_no_catalogo(n)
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


def semear_fluxos(pasta: Path, cat: dict, topologia: str,
                  texto_anterior: str | None = None) -> tuple[str, int]:
    """Reconstrói em memória os gerados e preserva somente blocos lidos/humanos."""
    pf = pasta / "fluxos-e2e.md"
    cabecalho_padrao = (
        "# Fluxos ponta a ponta\n\n"
        "Um bloco por porta de entrada. `confianca:` gerado (parser) → lido (agente confirmou lendo) → humano (você confirmou/escreveu).\n"
        "`(otimista)` = casamento por nome, não lido. `[humano]` no passo = escrito por você. `hipoteses:` = alternativas registradas para ponto incerto. `fora-do-mapa:` = limite declarado (terminal; não vira pendência)."
    )
    if texto_anterior is None:
        texto_anterior = pf.read_text(encoding="utf-8") if pf.exists() else cabecalho_padrao
    cabecalho = RE_BLOCO.split(texto_anterior, maxsplit=1)[0].rstrip() or cabecalho_padrao
    existentes = ler_blocos(texto_anterior)
    portas = {n["id"]: n for n in cat["nos"] if n["kind"] in ("endpoint", "mensageria")}

    preservados, confirmados_atuais = [], set()
    for simbolo, (hdr, corpo) in existentes.items():
        achado = re.search(r"^confianca:\s*(\w+)", corpo, re.M)
        confianca = achado.group(1) if achado else "lido"
        if confianca == "gerado":
            continue
        if simbolo in portas:
            confirmados_atuais.add(simbolo)
        else:
            if not hdr.startswith("[REMOVIDO] "):
                hdr = "[REMOVIDO] " + hdr
            if not re.search(r"^estado:\s*removido do catálogo atual\s*$", corpo, re.M):
                corpo = "estado: removido do catálogo atual\n" + corpo
        preservados.append(f"## {hdr}\n{corpo.strip()}\n")

    gerados = [esqueleto_fluxo(cat, n, topologia)
               for n in sorted(portas.values(), key=lambda x: (x["kind"], x.get("rota_completa") or x["id"]))
               if n["id"] not in confirmados_atuais]
    blocos = preservados + gerados
    novo_texto = cabecalho + ("\n\n" + "\n".join(blocos).rstrip() if blocos else "") + "\n"
    return novo_texto, sum(1 for simbolo in portas if simbolo not in existentes)


def grupos_clones(cat: dict, anot: dict, min_tam: int = 120) -> list:
    """grupos de métodos/endpoints com o mesmo hash_forma (≥2 membros, corpo ≥ min_tam chars para excluir getters triviais).
    Cada grupo: membros, quantos já têm anotação, exemplar sugerido (o anotado; senão o mais referenciado; senão o primeiro)."""
    por_forma = defaultdict(list)
    for n in cat["nos"]:
        if n["kind"] in ("metodo", "endpoint") and n.get("forma") and n.get("tam", 0) >= min_tam:
            por_forma[n["forma"]].append(n)
    _registrar_progresso(
        "clones: agrupando por forma",
        detalhe=f"formas={len(por_forma)} candidatos={sum(len(v) for v in por_forma.values())}",
        forcar=True,
    )
    ref = defaultdict(int)
    # O conjunto de IDs é invariante do laço; construí-lo por aresta custava
    # O(arestas × nós) e dominava a geração de pendentes em repositórios grandes.
    ids_catalogo = {n["id"] for n in cat["nos"]}
    for a in cat["arestas"]:
        ref[a["para"]] += 1
        if a["para"] not in ids_catalogo:
            ref[a["para"].split(".")[-1]] += 1
    _registrar_progresso(
        "clones: referencias contadas", detalhe=f"chaves_ref={len(ref)}", forcar=True,
    )
    grupos = []
    for forma, membros in por_forma.items():
        if len(membros) < 2:
            continue
        anotados = [m for m in membros if m["id"] in anot]
        exemplar = (anotados or sorted(membros, key=lambda m: -sum(ref[k] for k in chaves_no_catalogo(m))))[0]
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
        if EFEITO_TRANSVERSAL.get(k):
            L.append(f"efeito do mecanismo: {EFEITO_TRANSVERSAL[k]}")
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
    armadilhas = cat.get("armadilhas") or []
    L += ["", f"## Armadilhas ({len(armadilhas)}) — configuração que muda muitos fluxos sem aparecer no caminho deles", "",
          "Efeito do MECANISMO, detectado no código; o que aquela configuração específica faz (qual filtro, qual retry) "
          "vai para `anotacoes.md` com `[transversal]`. `harness_fluxo` mostra as que tocam cada fluxo.", ""]
    for a in sorted(armadilhas, key=lambda x: (x["tipo"], x["arquivo"], x["linha"])):
        alvo = "" if a["alvo"] == "global" else f" · alvo `{a['alvo']}`"
        L.append(f"- **{a['tipo']}**{alvo} — {a['arquivo']}:{a['linha']} · `{a['trecho']}`")
        L.append(f"  efeito: {a['efeito']}")
    if not armadilhas:
        L.append("- nenhuma detectada (HasQueryFilter, SaveChanges sobrescrito, resiliência HTTP, JSON global…)")
    return "\n".join(L) + "\n"


def render_pendentes(cat: dict, anot: dict, d: dict, susp: dict, pasta: Path, quando: str,
                     fluxos_texto: str | None = None) -> str:
    negocio = nos_de_negocio(cat)
    _registrar_progresso(
        "pendentes: nos de negocio selecionados", detalhe=f"negocio={len(negocio)}",
        forcar=True,
    )
    clones = grupos_clones(cat, anot)
    _registrar_progresso(
        "pendentes: grupos de clones prontos", detalhe=f"grupos={len(clones)}",
        forcar=True,
    )
    cat["clones"] = clones
    sem_anot = [n for n in negocio if n["id"] not in anot]
    if fluxos_texto is None:
        fluxos_texto = (pasta / "fluxos-e2e.md").read_text(encoding="utf-8") if (pasta / "fluxos-e2e.md").exists() else ""
    fluxos = ler_blocos(fluxos_texto)
    portas = [n for n in cat["nos"] if n["kind"] in ("endpoint", "mensageria")]
    conf = {}
    for porta, (hdr, corpo) in fluxos.items():
        m = re.search(r"^confianca:\s*(\w+)", corpo, re.M)
        conf[porta] = m.group(1) if m else "lido"
    abaixo = [n for n in portas if conf.get(n["id"], "gerado") in ("gerado", "suspeito")]
    orfas = d.get("anotacoes_orfas", [])
    tot = len(negocio); totp = len(portas)
    anotados = tot - len(sem_anot)
    fluxos_lidos = totp - len(abaixo)
    cobertura_nos = 100 * anotados // tot if tot else 0
    cobertura_fluxos = 100 * fluxos_lidos // totp if totp else 0
    L = [f"# Pendentes — GERADO {quando} (lista de trabalho do /mapear e do /topo; regenerado a cada extração e a cada pull)", "",
         "## Cobertura",
         f"- nós de negócio anotados: {anotados}/{tot} ({cobertura_nos}%)",
         f"- fluxos com confianca ≥ lido: {fluxos_lidos}/{totp} ({cobertura_fluxos}%)",
         f"- suspeitos (texto igual, código mudou — persistente até reler): regras {len(susp['regras'])} · anotações {len(susp['anot'])} · fluxos {len(susp['fluxos'])} · órfãs {len(orfas)}",
         "- cobertura semântica por procedência (lido · herdado · estrutural · determinístico · pendente) e **marco de suficiência**: veja `plano-mapeamento.md`, seção *Cobertura semântica*. Não é repetida aqui porque este arquivo é escrito antes do planner, na mesma extração, e o número sairia da geração anterior.",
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
    identicos_qtd = sum(1 for g in clones if g["identicos"])
    L += ["", f"## Grupos de métodos iguais ({len(clones)}, {identicos_qtd} com corpo idêntico) — anote o EXEMPLAR",
          f"- **idênticos ({identicos_qtd})**: mesmo hash de corpo. Depois que o exemplar for lido, o planner herda os demais sozinho (`estado: herdado`, campo `herdado_de`); não leia nem anote um por um.",
          f"- **mesma forma ({len(clones) - identicos_qtd})**: nomes/literais diferentes, hash diferente. Aqui a herança não é automática: use `[igual a X]` na anotação quando de fato for o mesmo comportamento.",
          "(também é achado de manutenção: N cópias do mesmo bloco = N lugares para corrigir o mesmo bug)"]
    for g in clones[:40]:
        marca = "idênticos" if g["identicos"] else "mesma forma"
        L.append(f"- exemplar `{g['exemplar']}` — {len(g['membros'])} membros ({marca}, {len(g['anotados'])} anotados): " +
                 ", ".join(f"`{m}`" for m in g["membros"] if m != g["exemplar"])[:600])
    if not clones:
        L.append("- nenhum")
    L += ["", f"## Sem anotação ({len(sem_anot)}) — ordem de prioridade; o /mapear consome a campanha publicada pelo planner, sem limite fixo de símbolos, em ondas de até quatro partições limitadas pelo orçamento estimado do tier. `≈ X` = igual ao exemplar X: não leia, herde."]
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
    ordem = ["controller", "endpoint", "handler", "mensageria", "servico", "repositorio", "contrato",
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


def render_deriva(d: dict, quando: str, geracao_anterior: dict | None = None,
                   geracao_atual: dict | None = None) -> str:
    geracao_anterior = geracao_anterior or {}
    geracao_atual = geracao_atual or {}
    L = [f"# Deriva — {quando}", "", "## Geração",
         f"- origem atual: `{geracao_atual.get('origem') or 'catálogo'}`",
         f"- HEAD anterior: `{geracao_anterior.get('head') or 'indisponível'}`",
         f"- HEAD atual: `{geracao_atual.get('head') or 'indisponível'}`",
         f"- working tree dirty: `{geracao_atual.get('dirty')}`",
         f"- catálogo: `{geracao_atual.get('catalogo_hash') or 'indisponível'}`", ""]
    vazio = True
    arquivos_tocados = d.get("arquivos_tocados", [])
    if arquivos_tocados:
        vazio = False
        L.append(f"## Arquivos tocados ({len(arquivos_tocados)})")
        for item in arquivos_tocados:
            anterior = f" ← `{item['caminho_anterior']}`" if item.get("caminho_anterior") else ""
            origens = "+".join(item.get("origens", [])) or "catálogo"
            L.append(f"- `{item['caminho']}`{anterior} — {item['estado']} ({origens})")
        L.append("")
    renames_arquivos = d.get("renames_arquivos", [])
    if renames_arquivos:
        L.append(f"## Renames de arquivo ({len(renames_arquivos)})")
        L += [f"- `{r['de']}` → `{r['para']}` ({'+'.join(r.get('origens', [])) or 'catálogo'})"
              for r in renames_arquivos]
        L.append("")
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


# ---------------------------------------------------------------- extração v2 multi-linguagem

EXTENSOES_FONTE = {
    ".cs": "cs", ".ts": "ts", ".tsx": "tsx", ".py": "py",
    ".js": "js", ".jsx": "jsx", ".mjs": "js", ".cjs": "js",
}
VERBOS_HTTP = {"GET", "POST", "PUT", "DELETE", "PATCH"}


class BloqueioExclusivoExtracao:
    """Mesmo lock transacional do overlay, mantido do snapshot ao fim da publicação."""

    def __init__(self, pasta: Path):
        self.caminho = pasta / "mapa-semantico.jsonl.lock"
        self._criado = False
        self._identidade: tuple[int, int] | None = None

    def _remover_se_criador(self) -> None:
        """Nunca remove um lock que tenha sido substituído depois desta instância criá-lo."""
        try:
            if not self._criado or self._identidade is None:
                return
            try:
                atual = os.stat(self.caminho, follow_symlinks=False)
            except FileNotFoundError:
                return
            identidade_atual = (atual.st_dev, atual.st_ino)
            if identidade_atual == self._identidade:
                self.caminho.unlink()
        finally:
            self._criado = False
            self._identidade = None

    def __enter__(self):
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        try:
            descritor = os.open(self.caminho, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as exc:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from lock_transacional import liberar_se_orfao
            removido, motivo = liberar_se_orfao(self.caminho)
            if not removido:
                raise RuntimeError(
                    f"extração abortada sem escrever: lock transacional ativo em {self.caminho}: {motivo}"
                ) from exc
            print(f"aviso: {motivo}", file=sys.stderr)
            return self.__enter__()
        except OSError as exc:
            raise RuntimeError(
                f"não foi possível criar lock exclusivo {self.caminho}: {exc}"
            ) from exc
        criado = os.fstat(descritor)
        self._criado = True
        self._identidade = (criado.st_dev, criado.st_ino)
        try:
            quando = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            os.write(descritor, f"pid={os.getpid()} quando={quando}\n".encode("utf-8"))
            os.fsync(descritor)
        except Exception:
            self._remover_se_criador()
            raise
        finally:
            os.close(descritor)
        return self

    def __exit__(self, _tipo, _valor, _traceback):
        self._remover_se_criador()
        return False


def escrever_atomico(caminho: Path, conteudo: str) -> None:
    """Grava no mesmo diretório e publica por os.replace, sem backup/estado paralelo."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", delete=False,
                                         dir=caminho.parent, prefix=f".{caminho.name}.", suffix=".tmp") as f:
            temporario = Path(f.name)
            f.write(conteudo)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporario, caminho)
    finally:
        if temporario is not None and temporario.exists():
            temporario.unlink()


def publicar_lote_atomico(conteudos: dict[Path, str]) -> None:
    """Prepara todos os temporários antes do primeiro replace e restaura o lote se uma publicação falhar."""
    temporarios, anteriores, publicados = {}, {}, []
    try:
        for caminho, conteudo in sorted(conteudos.items(), key=lambda x: str(x[0])):
            caminho.parent.mkdir(parents=True, exist_ok=True)
            anteriores[caminho] = caminho.read_bytes() if caminho.exists() else None
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", delete=False,
                                             dir=caminho.parent, prefix=f".{caminho.name}.", suffix=".tmp") as f:
                f.write(conteudo)
                f.flush()
                os.fsync(f.fileno())
                temporarios[caminho] = Path(f.name)
        for caminho in sorted(temporarios, key=str):
            os.replace(temporarios[caminho], caminho)
            publicados.append(caminho)
        temporarios.clear()
    except Exception:
        for caminho in reversed(publicados):
            anterior = anteriores[caminho]
            if anterior is None:
                try:
                    caminho.unlink()
                except FileNotFoundError:
                    pass
            else:
                with tempfile.NamedTemporaryFile("wb", delete=False, dir=caminho.parent,
                                                 prefix=f".{caminho.name}.", suffix=".rollback") as f:
                    f.write(anterior)
                    f.flush()
                    os.fsync(f.fileno())
                    restauracao = Path(f.name)
                os.replace(restauracao, caminho)
        raise
    finally:
        for temporario in temporarios.values():
            if temporario.exists():
                temporario.unlink()


def validar_plano_publicacao(conteudos: dict[Path, str]) -> None:
    for caminho, conteudo in conteudos.items():
        if not isinstance(conteudo, str):
            raise TypeError(f"conteúdo não textual para {caminho}")
        if caminho.name.endswith(".json"):
            json.loads(conteudo)
        elif caminho.name.endswith(".jsonl"):
            for numero, linha in enumerate(conteudo.splitlines(), 1):
                if linha.strip():
                    try:
                        json.loads(linha)
                    except json.JSONDecodeError as exc:
                        raise RuntimeError(f"{caminho.name} inválido na linha {numero}: {exc}") from exc


_PROGRESSO_INICIO: float | None = None
_PROGRESSO_ULTIMO = 0.0
_PROGRESSO_INTERVALO_SEGUNDOS = 5.0


def _registrar_progresso(
    etapa: str, atual: int | None = None, total: int | None = None,
    detalhe: str | None = None, *, forcar: bool = False,
) -> None:
    """Heartbeat limitado no stderr; não altera nenhum artefato gerado."""
    import time

    global _PROGRESSO_INICIO, _PROGRESSO_ULTIMO
    instante = time.monotonic()
    if _PROGRESSO_INICIO is None:
        _PROGRESSO_INICIO = instante
    if not forcar and instante - _PROGRESSO_ULTIMO < _PROGRESSO_INTERVALO_SEGUNDOS:
        return
    _PROGRESSO_ULTIMO = instante
    decorrido = max(0, int(instante - _PROGRESSO_INICIO))
    horas, resto = divmod(decorrido, 3600)
    minutos, segundos = divmod(resto, 60)
    partes = [f"[extrair +{horas:02d}:{minutos:02d}:{segundos:02d}] {etapa}"]
    if atual is not None and total is not None:
        percentual = 100.0 if total == 0 else min(100.0, max(0.0, atual * 100.0 / total))
        partes.append(f"{atual}/{total} ({percentual:.1f}%)")
    if detalhe:
        partes.append(detalhe)
    print(" | ".join(partes), file=sys.stderr, flush=True)


def _linguagem_do_arquivo(nome: str) -> str | None:
    baixo = nome.lower()
    for extensao, linguagem in sorted(EXTENSOES_FONTE.items(), key=lambda x: -len(x[0])):
        if baixo.endswith(extensao):
            return linguagem
    return None


def _motivo_ignorado(nome: str, linguagem: str) -> str | None:
    baixo = nome.lower()
    if linguagem == "cs" and baixo.endswith((".g.cs", ".generated.cs", ".designer.cs", ".assemblyinfo.cs")):
        return "gerado C#"
    if baixo.endswith((".d.ts", ".d.tsx")):
        return "declaration TypeScript"
    if linguagem in ("js", "jsx") and baixo.endswith(".min.js"):
        return "gerado/minificado JavaScript"
    if re.search(r"\.(generated|gen)\.(ts|tsx|js|jsx|mjs|cjs|py)$", baixo):
        return "gerado"
    return None


def inventariar_arquivos(raiz: Path) -> tuple[list[dict], list[tuple[Path, str, bytes, str, object]]]:
    """Lê e parseia cada fonte suportada uma vez; a árvore acompanha a fonte até o extrator."""
    inventario, mapeaveis = [], []
    for dirpath, dirnames, filenames in os.walk(raiz):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORAR_DIRS and not d.startswith("."))
        for nome in sorted(filenames):
            linguagem_detectada = _linguagem_do_arquivo(nome)
            linguagem = linguagem_detectada or "sem-parser"
            caminho = Path(dirpath) / nome
            rel = str(caminho.relative_to(raiz)).replace("\\", "/")
            motivo_politica = (_motivo_ignorado(nome, linguagem_detectada)
                               if linguagem_detectada else None)
            if not linguagem_detectada:
                extensao = caminho.suffix.lower() or "sem extensão"
                motivo_politica = f"sem parser para {extensao}"
            parse_health = {
                "origem": "tree-sitter", "ok": False, "has_error": False,
                "errors": 0, "missing": 0,
            }
            metricas_arquivo = _metricas_ast_vazias()
            tree = src = None
            arquivo_hash = ""
            motivo = motivo_politica
            estado = "ignorado" if motivo_politica else "mapeado"
            try:
                src = caminho.read_bytes()
                arquivo_hash = hashlib.sha256(src).hexdigest()
            except Exception as exc:
                motivo = f"falha de leitura: {type(exc).__name__}"
                estado = "suspeito" if linguagem_detectada and motivo_politica is None else "ignorado"
                if estado == "suspeito":
                    parse_health["has_error"] = True
            if linguagem_detectada and motivo_politica is None and src is not None:
                try:
                    tree = _parsear_fonte(src, linguagem_detectada)
                    parse_health = _saude_parse(tree)
                    metricas_arquivo = _analisar_ast(
                        tree.root_node, src, linguagem_detectada, bloquear_escopos=False,
                    )[1]
                    if parse_health["has_error"]:
                        estado = "suspeito"
                        motivo = ("parse parcial tree-sitter: "
                                  f"ERROR={parse_health['errors']}, missing={parse_health['missing']}")
                    else:
                        estado = "mapeado"
                        motivo = "fonte suportada"
                except Exception as exc:
                    estado = "suspeito"
                    motivo = f"falha de parse tree-sitter: {type(exc).__name__}"
                    parse_health = {
                        "origem": "tree-sitter", "ok": False, "has_error": True,
                        "errors": 0, "missing": 0,
                    }
            inventario.append({
                "caminho": rel,
                "hash": arquivo_hash,
                "linguagem": linguagem,
                "estado": estado,
                "motivo": motivo or "fonte suportada",
                "parse_health": parse_health,
                "metricas_ast": metricas_arquivo,
            })
            if (linguagem_detectada and estado in {"mapeado", "suspeito"}
                    and src is not None and tree is not None):
                mapeaveis.append((caminho, linguagem_detectada, src, rel, tree))
    inventario.sort(key=lambda x: x["caminho"])
    mapeaveis.sort(key=lambda x: x[3])
    return inventario, mapeaveis


def arquivos(raiz: Path):
    """Compatibilidade interna: entrega somente fontes efetivamente mapeadas, já ordenadas."""
    _, mapeaveis = inventariar_arquivos(raiz)
    for caminho, linguagem, _src, _rel, _tree in mapeaveis:
        yield caminho, linguagem


_GRAMATICAS = {
    "cs": CS,
    "ts": TS,
    "tsx": TSX,
    "py": PYTHON,
    "js": JAVASCRIPT,
    "jsx": JAVASCRIPT,
    "mjs": JAVASCRIPT,
    "cjs": JAVASCRIPT,
}

_ESCOPO_AST = {
    "class_declaration", "abstract_class_declaration", "class_definition",
    "record_declaration", "interface_declaration", "struct_declaration", "enum_declaration",
    "type_alias_declaration", "method_declaration", "method_definition", "method_signature",
    "call_signature", "construct_signature", "constructor_declaration", "property_declaration",
    "property_signature", "field_declaration", "event_field_declaration", "event_declaration",
    "indexer_declaration", "public_field_definition", "field_definition", "function_definition",
    "function_declaration", "generator_function_declaration", "local_function_statement", "lambda",
    "lambda_expression", "arrow_function", "function_expression", "anonymous_method_expression",
}
_COMENTARIOS_AST = {"comment", "line_comment", "block_comment", "documentation_comment"}
_STRINGS_AST = {
    "string", "string_literal", "verbatim_string_literal", "raw_string_literal",
    "interpolated_string_expression", "template_string", "concatenated_string",
}
_LITERAIS_AST = {
    "integer", "integer_literal", "real_literal", "float", "number", "character_literal",
    "true", "false", "null", "none", "none_literal",
}
_CHAMADAS_AST = {
    "call", "call_expression", "invocation_expression", "object_creation_expression", "new_expression",
}
_CONDICIONAIS_AST = {
    "if_statement": "if", "elif_clause": "if", "else_clause": "else",
    "switch_statement": "switch/match", "switch_expression": "switch/match",
    "match_statement": "switch/match", "conditional_expression": "ternario",
    "ternary_expression": "ternario",
}
_LOOPS_AST = {
    "for_statement": "for", "for_in_statement": "for", "for_of_statement": "for",
    "foreach_statement": "foreach", "while_statement": "while", "do_statement": "do",
}
_EXCECOES_AST = {
    "try_statement": "try", "catch_clause": "catch/except", "except_clause": "catch/except",
    "throw_statement": "throw/raise", "throw_expression": "throw/raise",
    "raise_statement": "throw/raise", "finally_clause": "finally",
}
_THROWS_AST = {"throw_statement", "throw_expression", "raise_statement"}
_AWAITS_AST = {"await", "await_expression"}
_YIELDS_AST = {"yield", "yield_expression", "yield_statement"}
_RETORNOS_AST = {"return_statement"}
_ATRIBUICOES_AST = {
    "assignment", "assignment_expression", "augmented_assignment", "augmented_assignment_expression",
}
_CALCULOS_AST = {
    "binary_expression", "binary_operator", "boolean_operator", "comparison_operator",
    "unary_expression", "unary_operator", "update_expression", "augmented_assignment",
    "augmented_assignment_expression",
}
_OPERADORES_AST = {
    "+", "-", "*", "/", "%", "==", "!=", "<", ">", "<=", ">=", "&&", "||", "!", "not",
    "and", "or", "&", "|", "^", "<<", ">>", "??", "**", "//", "+=", "-=", "*=", "/=", "%=",
}
_OPERADORES_BOOLEANOS_AST = {"&&", "||", "!", "not", "and", "or", "??"}
_DECISOES_COMPLEXIDADE_AST = (
    set(_CONDICIONAIS_AST) - {"else_clause"}
) | set(_LOOPS_AST) | {"catch_clause", "except_clause"}
_CONTROLE_AST = set(_CONDICIONAIS_AST) | set(_LOOPS_AST) | {
    "try_statement", "catch_clause", "except_clause", "finally_clause",
}
_METRICAS_AST_SOMAVEIS = (
    "condicionais", "loops", "excecoes", "throws", "calculos", "operadores",
    "operadores_booleanos", "literais", "chamadas", "awaits", "yields", "retornos",
    "atribuicoes", "complexidade_ciclomatica", "tem_corpo", "declarativo",
)
_ORIGENS_METRICAS_AST = {"ast", "regex", "mista"}


def _parsear_fonte(src: bytes, linguagem: str):
    gramatica = _GRAMATICAS.get(linguagem)
    if gramatica is None:
        raise ValueError(f"sem gramática tree-sitter para {linguagem!r}")
    return Parser(gramatica).parse(src)


def _saude_parse(tree) -> dict:
    erros = ausentes = 0
    pilha = [tree.root_node]
    while pilha:
        atual = pilha.pop()
        erros += int(atual.type == "ERROR")
        ausentes += int(bool(getattr(atual, "is_missing", False)))
        pilha.extend(atual.children)
    has_error = bool(tree.root_node.has_error or erros or ausentes)
    return {
        "origem": "tree-sitter",
        "ok": not has_error,
        "has_error": has_error,
        "errors": erros,
        "missing": ausentes,
    }


def _eh_docstring_ast(no, linguagem: str | None) -> bool:
    if linguagem != "py" or no.type not in _STRINGS_AST:
        return False
    expressao = no.parent
    if expressao is None or expressao.type != "expression_statement" or not expressao.named_children:
        return False
    if expressao.named_children[0].start_byte != no.start_byte:
        return False
    bloco = expressao.parent
    if bloco is None or bloco.type not in ("module", "block"):
        return False
    primeiro = next((filho for filho in bloco.named_children
                     if filho.type not in _COMENTARIOS_AST), None)
    if primeiro is None or primeiro.start_byte != expressao.start_byte:
        return False
    return bloco.type == "module" or (bloco.parent is not None and bloco.parent.type in {
        "class_definition", "function_definition",
    })


def _eh_escopo_filho_ast(raiz_ast, atual, filho) -> bool:
    if filho.type in _ESCOPO_AST:
        return True
    # Atribuições no corpo imediato de classe Python são campos publicados separadamente.
    if (raiz_ast.type == "class_definition" and atual.type == "block"
            and filho.type == "expression_statement" and filho.named_children):
        candidato = filho.named_children[0]
        esquerda = campo(candidato, "left") if candidato.type == "assignment" else None
        return bool(esquerda is not None and esquerda.type == "identifier")
    return False


def _iter_ast_sem_ruido(raiz_ast, bloquear_escopos: bool = True,
                         linguagem: str | None = None,
                         com_profundidade_controle: bool = False):
    pilha = [(raiz_ast, True, 0)]
    while pilha:
        atual, eh_raiz, profundidade_pai = pilha.pop()
        if atual.type in _COMENTARIOS_AST or _eh_docstring_ast(atual, linguagem):
            continue
        profundidade = profundidade_pai + int(atual.type in _CONTROLE_AST)
        yield (atual, profundidade) if com_profundidade_controle else atual
        if atual.type in _STRINGS_AST:
            # O literal conta uma vez; fragmentos internos não são novos literais.
            continue
        filhos_atuais = []
        for filho in atual.children:
            if bloquear_escopos and _eh_escopo_filho_ast(raiz_ast, atual, filho):
                continue
            filhos_atuais.append((filho, False, profundidade))
        pilha.extend(reversed(filhos_atuais))


def _estado_corpo_ast(no) -> tuple[bool, bool]:
    declarativos = {
        "interface_declaration", "type_alias_declaration", "enum_declaration",
        "property_signature", "method_signature", "call_signature", "construct_signature",
        "field_declaration", "event_field_declaration", "public_field_definition", "field_definition",
        "assignment",
    }
    if no.type in declarativos:
        return False, True
    if no.type in {"program", "module", "compilation_unit"}:
        return True, False
    if no.type in {
        "class_declaration", "abstract_class_declaration", "class_definition", "record_declaration",
        "struct_declaration",
    }:
        return campo(no, "body") is not None, False
    if no.type in {
        "function_definition", "function_declaration", "generator_function_declaration",
        "method_definition", "method_declaration", "constructor_declaration", "local_function_statement",
        "lambda", "lambda_expression", "arrow_function", "function_expression", "anonymous_method_expression",
    }:
        tem = campo(no, "body") is not None or any(
            filho.type in ("block", "statement_block", "arrow_expression_clause") for filho in no.children
        )
        return tem, not tem
    if no.type in {"property_declaration", "indexer_declaration", "event_declaration"}:
        valor = campo(no, "value")
        accessors = campo(no, "accessors")
        tem = bool(valor is not None and valor.type == "arrow_expression_clause")
        if accessors is not None:
            tem = tem or any(
                campo(acessor, "body") is not None
                or any(filho.type in ("block", "arrow_expression_clause") for filho in acessor.children)
                for acessor in accessors.named_children
            )
        return tem, not tem
    tem = campo(no, "body") is not None
    return tem, not tem


def _metricas_ast_vazias(origem: str = "ast") -> dict:
    return {
        "condicionais": 0,
        "loops": 0,
        "excecoes": 0,
        "throws": 0,
        "calculos": 0,
        "operadores": 0,
        "operadores_booleanos": 0,
        "literais": 0,
        "chamadas": 0,
        "awaits": 0,
        "yields": 0,
        "retornos": 0,
        "atribuicoes": 0,
        "profundidade_controle": 0,
        "complexidade_ciclomatica": 0,
        "tem_corpo": 0,
        "declarativo": 0,
        "origem": origem,
        "side_effects": {"http": 0, "outros": 0},
    }


def _normalizar_metricas_ast(metricas: dict | None) -> dict:
    metricas = metricas or {}
    origem = metricas.get("origem", "ast")
    base = _metricas_ast_vazias(origem if origem in _ORIGENS_METRICAS_AST else "ast")
    for chave in _METRICAS_AST_SOMAVEIS:
        base[chave] = int(metricas.get(chave, 0) or 0)
    base["profundidade_controle"] = int(metricas.get("profundidade_controle", 0) or 0)
    side = metricas.get("side_effects") or {}
    base["side_effects"] = {
        "http": int(side.get("http", 0) or 0),
        "outros": int(side.get("outros", 0) or 0),
    }
    return base


def _somar_metricas_ast(metricas: list[dict]) -> dict:
    normalizadas = [_normalizar_metricas_ast(atual) for atual in metricas]
    origens = {atual["origem"] for atual in normalizadas}
    total = _metricas_ast_vazias(next(iter(origens)) if len(origens) == 1 else "mista" if origens else "ast")
    for atual in normalizadas:
        for chave in _METRICAS_AST_SOMAVEIS:
            total[chave] += atual[chave]
        total["profundidade_controle"] = max(
            total["profundidade_controle"], atual["profundidade_controle"],
        )
        for chave in ("http", "outros"):
            total["side_effects"][chave] += atual["side_effects"][chave]
    return total


def _nome_chamada_ast(no, src: bytes) -> str:
    if no.type in ("object_creation_expression", "new_expression"):
        tipo = campo(no, "type") or campo(no, "constructor")
        return f"new {texto(tipo, src)}" if tipo is not None else "new"
    funcao = campo(no, "function") or campo(no, "expression")
    if funcao is None:
        funcao = next((filho for filho in no.named_children
                       if filho.type not in ("argument_list", "arguments")), None)
    return texto(funcao, src).strip() if funcao is not None else ""


def _argumentos_ast(no):
    argumentos = campo(no, "arguments")
    if argumentos is None:
        argumentos = next((filho for filho in no.children
                           if filho.type in ("argument_list", "arguments")), None)
    if argumentos is None:
        return []
    saida = []
    for argumento in argumentos.named_children:
        valor = campo(argumento, "expression") or campo(argumento, "value")
        saida.append(valor or argumento)
    return saida


def _literal_ast(no, src: bytes) -> str | None:
    if no is None:
        return None
    bruto = texto(no, src).strip()
    if no.type in _STRINGS_AST:
        if no.type == "template_string":
            bruto = re.sub(r"\$\{.*?\}", "{x}", bruto, flags=re.S)
        return bruto.strip("\"'`")[:160]
    return None


def _operador_ast(no, src: bytes) -> str:
    operador = campo(no, "operator")
    if operador is not None:
        return texto(operador, src).strip()
    for filho in no.children:
        bruto = texto(filho, src).strip()
        if filho.type in _OPERADORES_AST or bruto in _OPERADORES_AST:
            return bruto
    return no.type


def _eh_atribuicao_ast(no) -> bool:
    if no.type in _ATRIBUICOES_AST:
        return campo(no, "right") is not None or campo(no, "value") is not None
    if no.type == "variable_declarator":
        return len(no.named_children) > 1
    if no.type in {"public_field_definition", "field_definition"}:
        return campo(no, "value") is not None
    if no.type == "property_declaration":
        valor = campo(no, "value")
        return valor is not None and valor.type != "arrow_expression_clause"
    return False


def _tem_corpo_executavel_ast(no) -> bool:
    if no.type in {"program", "module", "compilation_unit"}:
        return True
    if no.type not in {
        "function_definition", "function_declaration", "generator_function_declaration",
        "method_definition", "method_declaration", "constructor_declaration", "local_function_statement",
        "lambda", "lambda_expression", "arrow_function", "function_expression", "anonymous_method_expression",
        "property_declaration", "indexer_declaration", "event_declaration",
    }:
        return False
    return _estado_corpo_ast(no)[0]


def _analisar_ast(raiz_ast, src: bytes, linguagem: str,
                  bloquear_escopos: bool = True) -> tuple[dict, dict]:
    sinais = {
        "condicionais": [], "loops": [], "excecoes": [], "calculos": [],
        "literais": [], "chamadas": [],
        "side_effects": {"http": [], "outros": []},
    }
    metricas = _metricas_ast_vazias("ast")
    tem_corpo, declarativo = _estado_corpo_ast(raiz_ast)
    metricas["tem_corpo"] = int(tem_corpo)
    metricas["declarativo"] = int(declarativo)
    metricas["complexidade_ciclomatica"] = int(_tem_corpo_executavel_ast(raiz_ast))
    for atual, profundidade in _iter_ast_sem_ruido(
            raiz_ast, bloquear_escopos, linguagem, com_profundidade_controle=True):
        tipo = atual.type
        metricas["profundidade_controle"] = max(metricas["profundidade_controle"], profundidade)
        if tipo in _CONDICIONAIS_AST:
            sinais["condicionais"].append(_CONDICIONAIS_AST[tipo])
            metricas["condicionais"] += 1
        if tipo in _LOOPS_AST:
            sinais["loops"].append(_LOOPS_AST[tipo])
            metricas["loops"] += 1
        if tipo in _EXCECOES_AST:
            sinais["excecoes"].append(_EXCECOES_AST[tipo])
            metricas["excecoes"] += 1
        if tipo in _THROWS_AST:
            metricas["throws"] += 1
        if tipo in _CALCULOS_AST:
            operador = _operador_ast(atual, src)
            sinais["calculos"].append(operador)
            metricas["calculos"] += 1
            metricas["operadores"] += 1
            if tipo == "boolean_operator" or operador in _OPERADORES_BOOLEANOS_AST:
                metricas["operadores_booleanos"] += 1
        if tipo in _LITERAIS_AST or tipo in _STRINGS_AST:
            sinais["literais"].append(texto(atual, src)[:120])
            metricas["literais"] += 1
        if tipo in _AWAITS_AST and not (
                atual.parent is not None and atual.parent.type in _AWAITS_AST):
            metricas["awaits"] += 1
        if tipo in _YIELDS_AST and not (
                atual.parent is not None and atual.parent.type in _YIELDS_AST):
            metricas["yields"] += 1
        if tipo in _RETORNOS_AST:
            metricas["retornos"] += 1
        if _eh_atribuicao_ast(atual):
            metricas["atribuicoes"] += 1
        if tipo in _DECISOES_COMPLEXIDADE_AST:
            metricas["complexidade_ciclomatica"] += 1
        if tipo == "boolean_operator" or (tipo in _CALCULOS_AST and _operador_ast(atual, src) in _OPERADORES_BOOLEANOS_AST):
            metricas["complexidade_ciclomatica"] += 1
        if tipo not in _CHAMADAS_AST:
            continue
        nome = _nome_chamada_ast(atual, src)
        if not nome:
            continue
        sinais["chamadas"].append(nome)
        metricas["chamadas"] += 1
        nome_normalizado = nome.lower().replace("new ", "")
        ultimo = nome_normalizado.rsplit(".", 1)[-1]
        eh_http = (nome_normalizado == "fetch" or nome_normalizado.startswith("axios.")
                   or nome_normalizado == "axios")
        if eh_http:
            valor = _literal_ast((_argumentos_ast(atual) or [None])[0], src)
            sinais["side_effects"]["http"].append(valor or nome)
            metricas["side_effects"]["http"] += 1
        if re.search(r"(?:save|insert|update|delete|remove|write|send|publish|commit|execute|emit)(?:async)?$",
                     ultimo, re.I):
            sinais["side_effects"]["outros"].append(nome)
            metricas["side_effects"]["outros"] += 1
    for chave in ("condicionais", "loops", "excecoes", "calculos", "literais", "chamadas"):
        sinais[chave] = sorted(set(sinais[chave]))[:80 if chave == "chamadas" else 40]
    for chave in ("http", "outros"):
        sinais["side_effects"][chave] = sorted(set(sinais["side_effects"][chave]))[:40]
    return sinais, metricas


def _metadados_ast(no, src: bytes, linguagem: str,
                   bloquear_escopos: bool = True,
                   tem_corpo: bool | None = None,
                   declarativo: bool | None = None) -> dict:
    sinais, metricas = _analisar_ast(no, src, linguagem, bloquear_escopos)
    if tem_corpo is not None:
        metricas["tem_corpo"] = int(tem_corpo)
    if declarativo is not None:
        metricas["declarativo"] = int(declarativo)
    return {"origem": "ast", "sinais": sinais, "metricas_ast": metricas}


def extrair_sinais(corpo: str, linguagem: str, tree=None, no=None,
                   src: bytes | None = None) -> dict:
    """Resume uma árvore já parseada; o pipeline nunca reparsa texto ou fragmentos."""
    bruto = src if src is not None else corpo.encode("utf-8")
    if no is not None:
        return _analisar_ast(no, bruto, linguagem, True)[0]
    if tree is not None:
        return _analisar_ast(tree.root_node, bruto, linguagem, False)[0]
    raise ValueError("extrair_sinais exige tree ou no AST já parseado")


def extrair_metricas_ast(corpo: str, linguagem: str, tree=None, no=None,
                         src: bytes | None = None) -> dict:
    """Mede uma árvore já parseada; o pipeline nunca reparsa texto ou fragmentos."""
    bruto = src if src is not None else corpo.encode("utf-8")
    if no is not None:
        return _analisar_ast(no, bruto, linguagem, True)[1]
    if tree is not None:
        return _analisar_ast(tree.root_node, bruto, linguagem, False)[1]
    raise ValueError("extrair_metricas_ast exige tree ou no AST já parseado")


def _sinais_vazios() -> dict:
    return {
        "condicionais": [], "loops": [], "excecoes": [], "calculos": [],
        "literais": [], "chamadas": [], "side_effects": {"http": [], "outros": []},
    }


def _metadados_regex() -> dict:
    """Metadados neutros para nós sintéticos: evidência regex não é apresentada como AST."""
    return {
        "origem": "regex",
        "sinais": _sinais_vazios(),
        "metricas_ast": _metricas_ast_vazias("regex"),
    }


def _registrar_origem_complementar(no: dict, origem: str) -> None:
    no["origens_complementares"] = sorted(
        set(no.get("origens_complementares", [])) | {origem}
    )


def _mesclar_http_sinal(no: dict, valor: str) -> None:
    sinais = no.setdefault("sinais", _sinais_vazios())
    side = sinais.setdefault("side_effects", {"http": [], "outros": []})
    side["http"] = sorted(set(side.get("http", [])) | {valor})


def _modulo(rel: str) -> str:
    sem_ext = re.sub(r"\.(?:tsx?|jsx?|mjs|cjs|py)$", "", rel, flags=re.I)
    return re.sub(r"[^A-Za-z0-9_]+", ".", sem_ext).strip(".") or "raiz"


def _descendentes_escopo(no, bloquear_escopos=True):
    for filho in no.children:
        if bloquear_escopos and filho.type in ("function_definition", "class_definition", "decorated_definition",
                                                "function_declaration", "generator_function_declaration",
                                                "class_declaration", "abstract_class_declaration", "method_definition",
                                                "arrow_function", "function_expression"):
            continue
        yield filho
        yield from _descendentes_escopo(filho, bloquear_escopos)


def _chamadas_ast(no, src: bytes) -> list[str]:
    out = []
    for atual in _descendentes_escopo(no):
        if atual.type == "call":
            fn = campo(atual, "function")
        elif atual.type == "call_expression":
            fn = campo(atual, "function")
        else:
            continue
        if fn is not None:
            out.append(texto(fn, src))
    return sorted(set(out))


def _decoradores_python(decorated, src: bytes) -> list[str]:
    return [texto(c, src).strip() for c in decorated.children if c.type == "decorator"]


def _receptores_http_python(raiz_ast, src: bytes) -> tuple[set[str], set[str]]:
    tem_fastapi = tem_flask = False
    for no in raiz_ast.children:
        if no.type not in ("import_statement", "import_from_statement"):
            continue
        bruto = texto(no, src)
        tem_fastapi = tem_fastapi or bool(re.match(r"\s*(?:from\s+fastapi\b|import\s+fastapi\b)", bruto))
        tem_flask = tem_flask or bool(re.match(r"\s*(?:from\s+flask\b|import\s+flask\b)", bruto))
    fastapi, flask = set(), set()

    def visitar(no):
        if no.type == "assignment":
            esquerda, direita = campo(no, "left"), campo(no, "right")
            if esquerda is not None and direita is not None:
                receptor = texto(esquerda, src).strip()
                construtor = re.match(r"(?:(?:fastapi|flask)\.)?(FastAPI|APIRouter|Flask|Blueprint)\s*\(", texto(direita, src).strip())
                if re.fullmatch(r"[A-Za-z_]\w*", receptor) and construtor:
                    if tem_fastapi and construtor.group(1) in ("FastAPI", "APIRouter"):
                        fastapi.add(receptor)
                    if tem_flask and construtor.group(1) in ("Flask", "Blueprint"):
                        flask.add(receptor)
        for filho in no.children:
            visitar(filho)

    visitar(raiz_ast)
    return fastapi, flask


def _endpoints_python(decoradores: list[str], receptores_fastapi: set[str], receptores_flask: set[str]) -> list[tuple[str, str, str]]:
    out = []
    receptores = receptores_fastapi | receptores_flask
    for dec in decoradores:
        m = re.search(r"@(?P<receptor>[A-Za-z_]\w*)\.(?P<verbo>get|post|put|delete|patch)\s*\(\s*(['\"])(.*?)\3", dec, re.I | re.S)
        if m and m.group("receptor") in receptores:
            out.append((m.group("verbo").upper(), m.group(4), dec[:180]))
            continue
        m = re.search(r"@(?P<receptor>[A-Za-z_]\w*)\.(?P<decorator>route|api_route)\s*\(\s*(['\"])(.*?)\3(?P<rest>.*)\)", dec, re.I | re.S)
        if not m:
            continue
        receptor, decorator = m.group("receptor"), m.group("decorator").lower()
        if decorator == "route" and receptor not in receptores_flask:
            continue
        if decorator == "api_route" and receptor not in receptores_fastapi:
            continue
        metodos = re.search(r"methods\s*=\s*[\[(]([^\])]+)[\])]", m.group("rest"), re.I | re.S)
        if not metodos:
            continue
        for verbo in re.findall(r"['\"](GET|POST|PUT|DELETE|PATCH)['\"]", metodos.group(1), re.I):
            out.append((verbo.upper(), m.group(4), dec[:180]))
    return sorted(set(out))


def extrair_python(caminho: Path, rel: str, src: bytes, nos: list, arestas: list, tree=None):
    if tree is None:
        tree = _parsear_fonte(src, "py")
    modulo = f"py.{_modulo(rel)}"
    fonte = src.decode("utf-8", errors="replace")
    receptores_fastapi, receptores_flask = _receptores_http_python(tree.root_node, src)
    nos.append({"id": modulo, "id_base": modulo, "nome": _modulo(rel), "dono": "py",
                "kind": "modulo", "lang": "py", "arquivo": rel, "linha": 1,
                "hash": hash_corpo(fonte), "forma": hash_forma(fonte), "tam": len(fonte),
                "tem_corpo": True, "declarativo": False,
                **_metadados_ast(tree.root_node, src, "py", tem_corpo=True, declarativo=False)})

    def adicionar_chamadas(origem: str, corpo_no):
        for chamada in _chamadas_ast(corpo_no, src):
            arestas.append({"de": origem, "para": chamada, "tipo": "chama"})

    campos_python: dict[str, dict] = {}
    propriedades_python: dict[str, dict] = {}

    def adicionar_campo(no_campo, nome: str, dono: str, *, tipo: str | None = None,
                        inicializador: str | None = None, declarativo: bool = True,
                        dataclass_field: bool = False) -> None:
        if not nome:
            return
        sym = f"{dono}.{nome}"
        corpo = texto(no_campo, src)
        h = hash_corpo(corpo, nome)
        declaracao = {"arquivo": rel, "linha": no_campo.start_point[0] + 1, "hash": h,
                      "tem_corpo": False, "declarativo": declarativo}
        existente = campos_python.get(sym)
        if existente is not None:
            if not any(d["linha"] == declaracao["linha"] for d in existente["declaracoes"]):
                existente["declaracoes"].append(declaracao)
            if tipo and not existente.get("tipo"):
                existente["tipo"] = tipo
            if inicializador is not None and "initializer" not in existente:
                existente["initializer"] = inicializador
                if declarativo:
                    existente["default"] = inicializador
            existente["dataclass_field"] = bool(existente.get("dataclass_field") or dataclass_field)
            existente["declarativo"] = bool(existente.get("declarativo") or declarativo)
            return
        n = {
            "id": sym, "id_base": sym, "nome": nome, "dono": dono,
            "kind": "campo", "lang": "py", "arquivo": rel,
            "linha": no_campo.start_point[0] + 1, "hash": h, "forma": hash_forma(corpo),
            "tam": len(corpo), "tipo": tipo or "", "annotated": bool(tipo),
            "dataclass_field": dataclass_field, "tem_corpo": False,
            "declarativo": declarativo, "declaracoes": [declaracao],
            **_metadados_ast(no_campo, src, "py", tem_corpo=False, declarativo=declarativo),
        }
        if inicializador is not None:
            n["initializer"] = inicializador
            if declarativo:
                n["default"] = inicializador
        campos_python[sym] = n
        nos.append(n)

    def campo_de_atribuicao(no_atribuicao, dono: str, somente_self: bool = False,
                            dataclass_field: bool = False) -> None:
        if no_atribuicao.type not in ("assignment", "named_expression"):
            return
        esquerda = campo(no_atribuicao, "left") or campo(no_atribuicao, "name")
        if esquerda is None:
            return
        tipo_no = campo(no_atribuicao, "type")
        direita = campo(no_atribuicao, "right") or campo(no_atribuicao, "value")
        tipo = texto(tipo_no, src).strip() if tipo_no is not None else None
        inicializador = texto(direita, src).strip() if direita is not None else None
        bruto = texto(esquerda, src).strip()
        if somente_self:
            m = re.fullmatch(r"self\.([A-Za-z_]\w*)", bruto)
            if m:
                adicionar_campo(no_atribuicao, m.group(1), dono, tipo=tipo,
                                inicializador=inicializador, declarativo=False)
        elif re.fullmatch(r"[A-Za-z_]\w*", bruto):
            adicionar_campo(no_atribuicao, bruto, dono, tipo=tipo,
                            inicializador=inicializador, declarativo=True,
                            dataclass_field=dataclass_field and tipo is not None)

    def papel_propriedade(decoradores_atuais: list[str]) -> str | None:
        for decorador in decoradores_atuais:
            bruto = decorador.lstrip("@").split("(", 1)[0].strip()
            if bruto == "property" or bruto.endswith(".getter"):
                return "get"
            if bruto.endswith(".setter"):
                return "set"
            if bruto.endswith(".deleter"):
                return "del"
        return None

    def visitar(no, escopo: str, classe: str | None = None, decoradores: list[str] | None = None):
        if no.type == "decorated_definition":
            decs = _decoradores_python(no, src)
            definicao = next((c for c in no.children if c.type in ("class_definition", "function_definition")), None)
            if definicao is not None:
                visitar(definicao, escopo, classe, decs)
            return
        if no.type == "class_definition":
            nome_no = campo(no, "name")
            if nome_no is None:
                return
            nome = texto(nome_no, src)
            sym = f"{escopo}.{nome}"
            corpo = texto(no, src)
            bases = []
            supers = campo(no, "superclasses")
            if supers is not None:
                bases = [x.strip() for x in texto(supers, src).strip("()").split(",") if x.strip()]
            decoradores_classe = decoradores or []
            eh_dataclass = any(
                re.fullmatch(r"@?(?:dataclasses\.)?dataclass(?:\(.*\))?", d.strip(), re.S)
                for d in decoradores_classe
            )
            nos.append({"id": sym, "id_base": sym, "nome": nome, "dono": escopo,
                        "kind": "classe", "lang": "py", "arquivo": rel,
                        "linha": no.start_point[0] + 1, "hash": hash_corpo(corpo, nome), "forma": hash_forma(corpo),
                        "tam": len(corpo), "bases": bases, "decorators": decoradores_classe,
                        "dataclass": eh_dataclass, "tem_corpo": True, "declarativo": False,
                        **_metadados_ast(no, src, "py", tem_corpo=True, declarativo=False)})
            for base in bases:
                arestas.append({"de": sym, "para": base, "tipo": "herda"})
            corpo_no = campo(no, "body")
            if corpo_no is not None:
                for filho in corpo_no.children:
                    candidato = (filho.named_children[0]
                                 if filho.type == "expression_statement" and filho.named_children else filho)
                    campo_de_atribuicao(candidato, sym, dataclass_field=eh_dataclass)
                    visitar(filho, sym, sym)
            return
        if no.type == "function_definition":
            nome_no = campo(no, "name")
            if nome_no is None:
                return
            nome = texto(nome_no, src)
            sym = f"{escopo}.{nome}"
            corpo = texto(no, src)
            decoradores_atuais = decoradores or []
            papel = papel_propriedade(decoradores_atuais) if classe else None
            kind = ("propriedade" if papel else "construtor"
                    if classe and nome in {"__init__", "__new__"}
                    else "metodo" if classe else "funcao")
            h = hash_corpo(corpo, nome)
            n = {"id": sym, "id_base": sym, "nome": nome, "dono": escopo,
                 "kind": kind, "lang": "py", "arquivo": rel,
                 "linha": no.start_point[0] + 1, "hash": h, "forma": hash_forma(corpo),
                 "tam": len(corpo), "decorators": decoradores_atuais,
                 "tem_corpo": True, "declarativo": False,
                 **_metadados_ast(no, src, "py", tem_corpo=True, declarativo=False)}
            if classe and nome in {"__init__", "__new__"}:
                n["protocolo_construcao"] = nome
            if papel:
                n["declaracoes"] = [{"arquivo": rel, "linha": no.start_point[0] + 1,
                                      "hash": h, "papel": papel}]
                n["accessors"] = [papel]
                n["_corpos_propriedade_python"] = {papel: corpo}
            endpoints = ([] if papel else
                         _endpoints_python(decoradores_atuais, receptores_fastapi, receptores_flask))
            if endpoints:
                verbo, rota, evidencia = endpoints[0]
                n.update({"kind": "endpoint", "http": verbo, "rota": rota,
                          "rota_completa": "/" + normalizar_rota(rota)})
                _mesclar_http_sinal(n, f"{verbo} {rota}")
            if papel and sym in propriedades_python:
                base = propriedades_python[sym]
                if papel in base["accessors"]:
                    raise RuntimeError(f"propriedade Python duplicada `{sym}` ({papel}) em {rel}:{no.start_point[0] + 1}")
                ordem_accessor = {"get": 0, "set": 1, "del": 2}
                base["accessors"].append(papel)
                base["accessors"].sort(key=lambda p: (ordem_accessor.get(p, 99), p))
                base["declaracoes"].extend(n["declaracoes"])
                base["decorators"] = sorted(set(base.get("decorators", [])) | set(decoradores_atuais))
                base["_corpos_propriedade_python"][papel] = corpo
                corpos = base["_corpos_propriedade_python"]
                composto = "\n".join(corpos[p] for p in ("get", "set", "del") if p in corpos)
                base["hash"] = hash_corpo(composto, nome)
                base["forma"] = hash_forma(composto)
                base["tam"] += n["tam"]
                base["sinais"] = _mesclar_sinais_ecma([base, n])
                base["metricas_ast"] = _somar_metricas_ast([base.get("metricas_ast", {}), n.get("metricas_ast", {})])
                n = base
            else:
                nos.append(n)
                if papel:
                    propriedades_python[sym] = n
            for indice, (verbo, rota, evidencia) in enumerate(endpoints[1:], 1):
                copia = dict(n)
                sufixo = f"{verbo.lower()}-{hashlib.sha1((rota + str(indice)).encode()).hexdigest()[:8]}"
                copia["id"] = f"{sym}#{sufixo}"
                copia["id_base"] = copia["id"]
                copia["nome"] = f"{nome}#{sufixo}"
                copia["http"], copia["rota"] = verbo, rota
                copia["rota_completa"] = "/" + normalizar_rota(rota)
                metadados_copia = _metadados_ast(no, src, "py")
                copia["sinais"] = metadados_copia["sinais"]
                copia["metricas_ast"] = metadados_copia["metricas_ast"]
                _mesclar_http_sinal(copia, f"{verbo} {rota}")
                nos.append(copia)
            adicionar_chamadas(sym, no)
            corpo_no = campo(no, "body")
            if corpo_no is not None:
                if classe and nome == "__init__":
                    for atual in _descendentes_escopo(corpo_no):
                        campo_de_atribuicao(atual, classe, somente_self=True)
                for filho in corpo_no.children:
                    if filho.type in ("decorated_definition", "function_definition", "class_definition"):
                        visitar(filho, sym, classe)
            return
        for filho in no.children:
            visitar(filho, escopo, classe)

    visitar(tree.root_node, modulo)
    for propriedade in propriedades_python.values():
        propriedade.pop("_corpos_propriedade_python", None)
        propriedade["declaracoes"] = sorted(
            propriedade.get("declaracoes", []),
            key=lambda d: (d.get("arquivo", ""), d.get("linha", 0), d.get("papel", "")),
        )
    adicionar_chamadas(modulo, tree.root_node)
    for no in tree.root_node.children:
        bruto = texto(no, src)
        if no.type in ("import_statement", "import_from_statement"):
            alvos = []
            if no.type == "import_from_statement":
                m = re.match(r"from\s+([.\w]+)\s+import\b", bruto)
                if m:
                    alvos.append(m.group(1))
            else:
                m = re.match(r"import\s+(.+)", bruto)
                if m:
                    alvos += [x.strip().split(" as ")[0] for x in m.group(1).split(",")]
            for alvo in sorted(set(alvos)):
                arestas.append({"de": modulo, "para": alvo, "tipo": "importa"})
        if no.type == "if_statement" and re.search(r"__name__\s*==\s*(['\"])__main__\1|(['\"])__main__\2\s*==\s*__name__", bruto):
            sym = f"{modulo}.__main__"
            nos.append({"id": sym, "id_base": sym, "nome": "__main__", "dono": modulo,
                        "kind": "entrypoint", "lang": "py", "arquivo": rel,
                        "linha": no.start_point[0] + 1, "hash": hash_corpo(bruto), "forma": hash_forma(bruto),
                        "tam": len(bruto), **_metadados_ast(no, src, "py")})
            adicionar_chamadas(sym, no)


def _decoradores_ecma(no, src: bytes) -> list[str]:
    out = []
    for atual in (no, no.parent):
        if atual is None:
            continue
        for filho in atual.children:
            if filho.type == "decorator":
                out.append(texto(filho, src).strip())
    return list(dict.fromkeys(out))


def _decoradores_metodo_ecma(no, src: bytes) -> list[str]:
    """Decorators do próprio método e irmãos contíguos imediatamente anteriores no class_body."""
    diretos = [texto(filho, src).strip() for filho in no.children if filho.type == "decorator"]
    anteriores = []
    pai = no.parent
    if pai is not None and pai.type == "class_body":
        irmaos = list(pai.children)
        indice = irmaos.index(no)
        for irmao in reversed(irmaos[:indice]):
            if irmao.type != "decorator":
                break
            anteriores.append(texto(irmao, src).strip())
        anteriores.reverse()
    return list(dict.fromkeys(anteriores + diretos))


def _papel_accessor_ast_ecma(no) -> str | None:
    """A gramática expõe get/set como tokens filhos diretos de method_definition."""
    if no.type != "method_definition":
        return None
    papeis = [filho.type for filho in no.children if filho.type in ("get", "set")]
    if len(papeis) > 1:
        raise RuntimeError(f"accessor ECMA inválido na linha {no.start_point[0] + 1}: tokens {papeis}")
    return papeis[0] if papeis else None


def _nome_no(no, src: bytes) -> str:
    n = campo(no, "name") or campo(no, "property")
    return texto(n, src) if n is not None else ""


def _clientes_http_ecma(fonte: str, raiz_ast=None, src: bytes | None = None,
                         linguagem: str = "ts") -> set[str]:
    """Descobre clientes em AST já parseada, nunca em comentários, strings ou novo parse."""
    if raiz_ast is None:
        raise ValueError("_clientes_http_ecma exige raiz AST já parseada")
    bruto = src if src is not None else fonte.encode("utf-8")
    clientes = set()
    nos_ast = list(_iter_ast_sem_ruido(raiz_ast, bloquear_escopos=False))
    tem_angular_http = any(
        no.type == "import_statement" and
        re.search(r"from\s*['\"]@angular/common/http['\"]", texto(no, bruto))
        for no in nos_ast
    )
    for no in nos_ast:
        trecho = texto(no, bruto)
        if no.type == "import_statement":
            m = re.search(r"import\s+([A-Za-z_$][\w$]*)\s+from\s*['\"]axios['\"]", trecho)
            if m:
                clientes.add(m.group(1))
            continue
        if tem_angular_http and no.type in ("required_parameter", "optional_parameter"):
            m = re.search(r"(?:^|\s)([A-Za-z_$][\w$]*)\s*\??\s*:\s*HttpClient\b", trecho)
            if m:
                clientes.update({m.group(1), f"this.{m.group(1)}"})
            continue
        if no.type != "variable_declarator":
            continue
        nome_no, valor_no = campo(no, "name"), campo(no, "value")
        if nome_no is None or valor_no is None:
            continue
        nome, valor = texto(nome_no, bruto), texto(valor_no, bruto).strip()
        if re.fullmatch(r"require\(\s*['\"]axios['\"]\s*\)", valor):
            clientes.add(nome)
            continue
        m = re.fullmatch(r"([A-Za-z_$][\w$]*)\.create\s*\(.*\)", valor, re.S)
        if m and m.group(1) in clientes:
            clientes.add(nome)
    return clientes


def _urls_ecma(corpo: str, clientes_http: set[str], no=None,
                src: bytes | None = None, linguagem: str = "ts") -> list[str]:
    """Extrai contratos HTTP de AST já parseada; texto em comentário/string não participa."""
    if no is None:
        raise ValueError("_urls_ecma exige nó AST já parseado")
    bruto = src if src is not None else corpo.encode("utf-8")
    urls = []
    for chamada in _iter_ast_sem_ruido(no, bloquear_escopos=True):
        if chamada.type != "call_expression":
            continue
        funcao = campo(chamada, "function")
        if funcao is None:
            continue
        nome_funcao = texto(funcao, bruto).strip()
        argumentos = _argumentos_ast(chamada)
        if nome_funcao == "fetch":
            if len(argumentos) < 2:
                continue
            metodo = re.search(
                r"\bmethod\s*:\s*(['\"])(GET|POST|PUT|DELETE|PATCH)\1",
                texto(argumentos[1], bruto), re.I,
            )
            rota = _literal_ast(argumentos[0], bruto)
            if metodo and rota is not None:
                urls.append(f"{metodo.group(2).upper()} {rota}")
            continue
        if "." not in nome_funcao:
            continue
        receptor, verbo = nome_funcao.rsplit(".", 1)
        if receptor not in clientes_http or verbo.lower() not in {"get", "post", "put", "delete", "patch"}:
            continue
        if not argumentos:
            continue
        rota = _literal_ast(argumentos[0], bruto)
        if rota is None and argumentos[0].type in ("binary_expression", "template_string"):
            rota = re.sub(r"\$\{.*?\}", "{x}", texto(argumentos[0], bruto), flags=re.S)[:60]
        if rota is not None:
            urls.append(f"{verbo.upper()} {rota}")
    return sorted(set(urls))


def _nome_tipo_injetado_ecma(no, src: bytes) -> str:
    """Reduz somente referências de tipo inequivocamente nominais ao nome sintático simples."""
    bruto = texto(no, src).lstrip(": ").strip()
    nominal = re.fullmatch(
        r"(?P<nome>(?:[A-Za-z_$][\w$]*\.)*[A-Za-z_$][\w$]*)"
        r"(?:\s*<.*>)?(?:\s*\[\s*\])?",
        bruto,
        re.S,
    )
    return nominal.group("nome").rsplit(".", 1)[-1] if nominal else bruto


_MODIFICADORES_ECMA = {
    "public", "private", "protected", "readonly", "static", "abstract",
    "declare", "override", "accessor", "async",
}


def _modificadores_ecma(no, src: bytes) -> list[str]:
    modificadores = []
    for filho in no.children:
        bruto = texto(filho, src).strip()
        if filho.type in _MODIFICADORES_ECMA or filho.type == "accessibility_modifier" or bruto in _MODIFICADORES_ECMA:
            modificadores.append(bruto)
    return list(dict.fromkeys(x for x in modificadores if x))


def _tipo_ecma(no, src: bytes) -> str:
    tipo_no = campo(no, "type")
    if tipo_no is None:
        tipo_no = next((filho for filho in no.children if filho.type == "type_annotation"), None)
    return texto(tipo_no, src).lstrip(": ").strip() if tipo_no is not None else ""


def _valor_ecma(no, src: bytes) -> str | None:
    valor = campo(no, "value") or campo(no, "right")
    if valor is None:
        padrao = campo(no, "pattern") or campo(no, "name")
        if padrao is not None and padrao.type in ("assignment_pattern", "required_parameter", "optional_parameter"):
            valor = campo(padrao, "right") or campo(padrao, "value")
    return texto(valor, src).strip() if valor is not None else None


def _nome_parametro_ecma(no, src: bytes) -> str:
    candidato = campo(no, "pattern") or campo(no, "name") or campo(no, "left")
    if candidato is None and no.type in {
        "identifier", "shorthand_property_identifier_pattern", "rest_pattern",
        "object_pattern", "array_pattern", "assignment_pattern",
    }:
        candidato = no
    if candidato is not None and candidato.type == "assignment_pattern":
        candidato = campo(candidato, "left") or candidato
    if candidato is None:
        candidato = next((filho for filho in no.named_children if filho.type in {
            "identifier", "shorthand_property_identifier_pattern", "rest_pattern",
            "object_pattern", "array_pattern", "assignment_pattern",
        }), None)
    bruto = texto(candidato, src).strip() if candidato is not None else ""
    bruto = re.sub(r"^(?:public|private|protected|readonly|override)\s+", "", bruto)
    return bruto.rstrip("?").strip()


def _parametros_ecma(no, src: bytes) -> list[dict]:
    lista = campo(no, "parameters")
    if lista is None:
        lista = next((filho for filho in no.children
                      if filho.type in ("formal_parameters", "parameters")), None)
    if lista is None:
        return []
    parametros = []
    ignorar = {"type_annotation", "type_parameters", "comment"}
    for parametro in lista.named_children:
        if parametro.type in ignorar:
            continue
        nome = _nome_parametro_ecma(parametro, src)
        tipo = _tipo_ecma(parametro, src)
        modificadores = _modificadores_ecma(parametro, src)
        bruto = texto(parametro, src).strip()
        opcional = parametro.type == "optional_parameter" or any(
            filho.type == "?" or texto(filho, src).strip() == "?" for filho in parametro.children
        )
        rest = parametro.type == "rest_pattern" or nome.startswith("...") or bruto.startswith("...")
        propriedade = bool(set(modificadores) & {"public", "private", "protected", "readonly"})
        parametros.append({
            "inicio": parametro.start_byte,
            "nome": nome.removeprefix("..."),
            "tipo": tipo,
            "opcional": opcional,
            "rest": rest,
            "modifiers": modificadores,
            "parameter_property": propriedade,
            "default": _valor_ecma(parametro, src),
            "_no": parametro,
        })
    return sorted(parametros, key=lambda p: p["inicio"])


def _parametros_publicos_ecma(parametros: list[dict]) -> list[dict]:
    saida = []
    for parametro in parametros:
        item = {chave: parametro[chave] for chave in (
            "nome", "tipo", "opcional", "rest", "modifiers", "parameter_property",
        )}
        if parametro.get("default") is not None:
            item["default"] = parametro["default"]
        saida.append(item)
    return saida


def _nomes_genericos_ecma(no, src: bytes) -> list[str]:
    lista = campo(no, "type_parameters")
    if lista is None:
        lista = next((filho for filho in no.children if filho.type == "type_parameters"), None)
    if lista is None:
        return []
    nomes = []
    for parametro in lista.named_children:
        nome_no = campo(parametro, "name")
        if nome_no is None:
            nome_no = next((filho for filho in parametro.named_children
                            if filho.type in ("type_identifier", "identifier")), None)
        if nome_no is not None:
            nomes.append(texto(nome_no, src).strip())
    return nomes


def _tipo_ecma_canonico(tipo: str, genericos: dict[str, str]) -> str:
    canonico = re.sub(r"\s+", "", tipo or "?")
    for nome in sorted(genericos, key=len, reverse=True):
        canonico = re.sub(rf"(?<![\w$]){re.escape(nome)}(?![\w$])", genericos[nome], canonico)
    return canonico or "?"


def _identidade_callable_ecma(no, src: bytes, dono: str, nome: str,
                               linguagem: str) -> tuple[str, str, list[dict]]:
    parametros = _parametros_ecma(no, src)
    nomes_genericos = _nomes_genericos_ecma(no, src)
    genericos = {nome_generico: f"!{indice}"
                 for indice, nome_generico in enumerate(nomes_genericos)}
    tipos = []
    for parametro in parametros:
        tipo = _tipo_ecma_canonico(parametro["tipo"], genericos)
        prefixos = ("rest:" if parametro["rest"] else "") + ("optional:" if parametro["opcional"] else "")
        tipos.append(prefixos + tipo)
    assinatura = f"{nome}`{len(nomes_genericos)}(" + ",".join(tipos) + ")"
    id_base = f"{dono}.{nome}"
    if linguagem in ("ts", "tsx"):
        ident = id_base + "__sig_" + hashlib.sha256(assinatura.encode("utf-8")).hexdigest()[:12]
    else:
        ident = id_base
    return ident, assinatura, parametros


def _separar_tipos_ecma(bruto: str) -> list[str]:
    itens, inicio, profundidade = [], 0, 0
    pares = {"<": ">", "(": ")", "[": "]", "{": "}"}
    fechamentos = set(pares.values())
    for indice, caractere in enumerate(bruto):
        if caractere in pares:
            profundidade += 1
        elif caractere in fechamentos:
            profundidade = max(0, profundidade - 1)
        elif caractere == "," and profundidade == 0:
            item = bruto[inicio:indice].strip()
            if item:
                itens.append(item)
            inicio = indice + 1
    item = bruto[inicio:].strip()
    if item:
        itens.append(item)
    return itens


def _heritanca_ecma(no, src: bytes) -> tuple[list[str], list[str]]:
    bases, interfaces = [], []
    heritage = next((filho for filho in no.children if filho.type == "class_heritage"), None)
    candidatos = heritage.children if heritage is not None else no.children
    for clausula in candidatos:
        if clausula.type not in ("extends_clause", "extends_type_clause", "implements_clause"):
            continue
        bruto = texto(clausula, src).strip()
        if clausula.type in ("extends_clause", "extends_type_clause"):
            bruto = re.sub(r"^extends\s+", "", bruto).strip()
            bases.extend(_separar_tipos_ecma(bruto))
        else:
            bruto = re.sub(r"^implements\s+", "", bruto).strip()
            interfaces.extend(_separar_tipos_ecma(bruto))
    return list(dict.fromkeys(bases)), list(dict.fromkeys(interfaces))


def _membros_enum_ecma(no, src: bytes) -> list[dict]:
    corpo = campo(no, "body") or next((filho for filho in no.children
                                       if filho.type == "enum_body"), None)
    if corpo is None:
        return []
    membros = []
    for membro in corpo.named_children:
        nome_no = campo(membro, "name") or campo(membro, "left")
        valor_no = campo(membro, "value") or campo(membro, "right")
        if nome_no is None and membro.type in ("property_identifier", "identifier", "string"):
            nome_no = membro
        nome = texto(nome_no, src).strip() if nome_no is not None else texto(membro, src).split("=", 1)[0].strip()
        if not nome:
            continue
        item = {"nome": nome}
        if valor_no is not None:
            item["valor"] = texto(valor_no, src).strip()
        elif "=" in texto(membro, src):
            item["valor"] = texto(membro, src).split("=", 1)[1].strip()
        membros.append(item)
    return membros


def _aplicar_adaptadores(rel: str, linguagem: str, src: bytes, tree, nos: list, arestas: list) -> None:
    fonte = src.decode("utf-8", errors="replace")
    resultado = executar_adaptadores(ContextoAdaptador(rel, linguagem, fonte, tree.root_node))
    modulo = _modulo(rel)
    por_id = {n["id"]: n for n in nos if n.get("arquivo") == rel}
    por_nome = defaultdict(list)
    for n in por_id.values():
        por_nome[n.get("nome") or nome_no_catalogo(n)].append(n)
    for provider in resultado.providers:
        for n in por_nome.get(provider.classe, []):
            n["kind"] = "servico"
            n["framework"] = provider.framework
            _registrar_origem_complementar(n, f"framework:{provider.framework}")
            n.setdefault("decorators", []).append("@Injectable()")
    for achado in resultado.endpoints:
        contrato = f"{achado.verbo} /{normalizar_rota(achado.rota)}"
        if achado.framework == "nestjs":
            classe = next((n for n in nos if n.get("arquivo") == rel and n["id"].split(".")[-1] == achado.classe
                            and n["kind"] not in ("metodo", "endpoint")), None)
            if classe:
                classe["kind"] = "controller"
                classe["framework"] = achado.framework
                _registrar_origem_complementar(classe, f"framework:{achado.framework}")
            candidatos_alvo = [
                n for n in nos
                if n.get("arquivo") == rel
                and n.get("nome") == achado.metodo
                and nome_no_catalogo({"id": n.get("dono", "")}) == achado.classe
            ]
            alvo = (sorted(candidatos_alvo, key=lambda n: (
                not bool(n.get("tem_corpo")), n.get("linha", 0), n.get("id", ""),
            ))[0] if candidatos_alvo else None)
            if alvo:
                alvo.update({"kind": "endpoint", "http": achado.verbo, "rota": achado.rota,
                             "rota_completa": "/" + normalizar_rota(achado.rota), "framework": achado.framework})
                _registrar_origem_complementar(alvo, f"framework:{achado.framework}")
                _mesclar_http_sinal(alvo, contrato)
            continue
        digest = hashlib.sha1(f"{achado.framework}:{achado.verbo}:{achado.rota}:{achado.handler}:{achado.linha}".encode()).hexdigest()[:10]
        sym = f"node.{modulo}.endpoint.{achado.verbo.lower()}.{digest}"
        evidencia = achado.evidencia
        dono = f"node.{modulo}.endpoint"
        nome = f"{achado.verbo} {achado.rota}"
        n = {"id": sym, "id_base": sym, "nome": nome, "dono": dono,
             "kind": "endpoint", "lang": linguagem, "arquivo": rel, "linha": achado.linha,
             "hash": hash_corpo(evidencia), "forma": hash_forma(evidencia), "tam": len(evidencia),
             "http": achado.verbo, "rota": achado.rota, "rota_completa": "/" + normalizar_rota(achado.rota),
             "framework": achado.framework, **_metadados_regex()}
        _mesclar_http_sinal(n, contrato)
        nos.append(n)
        if achado.handler and achado.handler != "<inline>":
            handler_nome = achado.handler.split(".")[-1]
            candidatos = sorted((x["id"] for x in nos if x.get("arquivo") == rel and x["id"].split(".")[-1] == handler_nome))
            arestas.append({"de": sym, "para": candidatos[0] if candidatos else achado.handler, "tipo": "chama"})


def extrair_ecmascript(caminho: Path, rel: str, src: bytes, nos: list, arestas: list,
                       linguagem: str, tree=None):
    if tree is None:
        tree = _parsear_fonte(src, linguagem)
    fonte = src.decode("utf-8", errors="replace")
    clientes_http = _clientes_http_ecma(fonte, tree.root_node, src, linguagem)
    prefixo = "ts" if linguagem in ("ts", "tsx") else "js"
    modulo_rel = _modulo(rel)
    modulo = f"{prefixo}.{modulo_rel}"
    nos.append({"id": modulo, "id_base": modulo, "nome": modulo_rel, "dono": prefixo,
                "kind": "modulo", "lang": linguagem, "arquivo": rel, "linha": 1,
                "hash": hash_corpo(fonte), "forma": hash_forma(fonte), "tam": len(fonte),
                "tem_corpo": True, "declarativo": False,
                **_metadados_ast(tree.root_node, src, linguagem,
                                  tem_corpo=True, declarativo=False)})

    def adicionar_chamadas(origem: str, no):
        for chamada in _chamadas_ast(no, src):
            arestas.append({"de": origem, "para": chamada, "tipo": "chama"})

    ordinais_callback: defaultdict[tuple[str, str], int] = defaultdict(int)

    def escopo_callback(no, escopo: str) -> str:
        """Distingue callbacks lexicais sem usar linha, título do teste ou hash do corpo."""
        argumentos = no.parent if no.parent is not None and no.parent.type == "arguments" else None
        chamada = argumentos.parent if argumentos is not None else None
        funcao = (campo(chamada, "function")
                  if chamada is not None and chamada.type == "call_expression" else None)
        callee = texto(funcao, src).strip() if funcao is not None else "anonymous"
        nome_interno = _nome_no(no, src) if no.type == "function_expression" else ""
        nome_base = nome_interno or callee
        argumentos_nomeados = list(argumentos.named_children) if argumentos is not None else [no]
        indice_argumento = next(
            (indice for indice, argumento in enumerate(argumentos_nomeados)
             if argumento.start_byte == no.start_byte and argumento.end_byte == no.end_byte),
            0,
        )
        descritor = f"{nome_base}|arg:{indice_argumento}"
        chave = (escopo, descritor)
        ordinal = ordinais_callback[chave]
        ordinais_callback[chave] += 1
        legivel = re.sub(r"[^A-Za-z0-9_$]+", "_", nome_base).strip("_")[:40] or "anonymous"
        digest = hashlib.sha256(descritor.encode("utf-8")).hexdigest()[:12]
        return f"{escopo}.__scope_{legivel}_{digest}_{ordinal}"

    def escopo_tipo_literal(no, escopo: str) -> str:
        """Identidade de literal de tipo anônimo derivada do conteúdo, nunca da posição.

        Duas ocorrências textualmente iguais no mesmo escopo produzem o mesmo ID e
        são consolidadas como um nó com várias `declaracoes`; formas diferentes
        produzem nós distintos.
        """
        corpo = texto(no, src)
        membros = [
            _nome_no(membro, src) for membro in no.children
            if membro.type in ("property_signature", "method_signature")
        ]
        legivel = re.sub(
            r"[^A-Za-z0-9_$]+", "_", "_".join(m for m in membros if m),
        ).strip("_")[:40] or "literal"
        digest = hashlib.sha256(corpo.encode("utf-8")).hexdigest()[:12]
        return f"{escopo}.__tipo_{legivel}_{digest}"

    def adicionar_tipo_literal_ecma(no, escopo: str):
        sym = escopo_tipo_literal(no, escopo)
        nome = sym.rsplit(".", 1)[-1]
        corpo = texto(no, src)
        n = {
            "id": sym, "id_base": sym, "nome": nome, "dono": escopo,
            "kind": "type", "lang": linguagem, "arquivo": rel,
            "linha": no.start_point[0] + 1, "hash": hash_corpo(corpo, nome),
            "forma": hash_forma(corpo), "tam": len(corpo), "bases": [],
            "implements": [], "decorators": [],
            "tipo_declaracao_ecma": no.type, "aridade_generica": 0,
            "genericos": [], "tem_corpo": False, "declarativo": True,
            "tipo_literal_anonimo": True,
            "declaracoes": [{"arquivo": rel, "linha": no.start_point[0] + 1,
                               "hash": hash_corpo(corpo, nome), "tem_corpo": False,
                               "declarativo": True}],
            **_metadados_ast(no, src, linguagem, tem_corpo=False, declarativo=True),
        }
        nos.append(n)
        return n

    def adicionar_funcao(no, nome: str, escopo: str, classe: bool = False,
                         decoradores: list[str] | None = None,
                         kind_forcado: str | None = None,
                         declarativo_forcado: bool | None = None):
        if not nome:
            return None
        papel_accessor = _papel_accessor_ast_ecma(no)
        ident, assinatura, parametros = _identidade_callable_ecma(
            no, src, escopo, nome, linguagem,
        )
        id_base = f"{escopo}.{nome}"
        if papel_accessor:
            ident = id_base
        corpo = texto(no, src)
        tem_corpo, declarativo = _estado_corpo_ast(no)
        if declarativo_forcado is not None:
            declarativo = declarativo_forcado
            tem_corpo = not declarativo_forcado
        n = {"id": ident, "id_base": id_base, "nome": nome, "dono": escopo,
             "kind": kind_forcado or ("metodo" if classe else "funcao"),
             "lang": linguagem, "arquivo": rel,
             "linha": no.start_point[0] + 1, "hash": hash_corpo(corpo, nome),
             "forma": hash_forma(corpo), "tam": len(corpo),
             "parametros": _parametros_publicos_ecma(parametros),
             "tem_corpo": tem_corpo, "declarativo": declarativo,
             "declaracoes": [{"arquivo": rel, "linha": no.start_point[0] + 1,
                               "hash": hash_corpo(corpo, nome), "tem_corpo": tem_corpo,
                               "declarativo": declarativo}],
             **_metadados_ast(no, src, linguagem, tem_corpo=tem_corpo,
                              declarativo=declarativo)}
        if linguagem in ("ts", "tsx") and not papel_accessor:
            n["assinatura"] = assinatura
            n["aridade_generica"] = len(_nomes_genericos_ecma(no, src))
        retorno = _tipo_ecma(no, src)
        if retorno:
            n["tipo"] = retorno
        if decoradores:
            n["decorators"] = list(decoradores)
        if papel_accessor:
            n.update({
                "decorators": list(decoradores or []),
                "declaracoes": [{"arquivo": rel, "linha": no.start_point[0] + 1,
                                  "hash": n["hash"], "papel": papel_accessor,
                                  "tem_corpo": tem_corpo, "declarativo": declarativo}],
                "_corpo_accessor_ecma": corpo, "_papel_accessor_ecma": papel_accessor,
            })
        urls = _urls_ecma(corpo, clientes_http, no=no, src=src, linguagem=linguagem)
        if urls:
            n["kind"] = "chamada-http"
            n["urls"] = urls
            for u in urls:
                arestas.append({"de": ident, "para": u, "tipo": "http"})
                _mesclar_http_sinal(n, u)
        nos.append(n)
        adicionar_chamadas(ident, no)
        return n

    # Campo estático e campo de instância (ou parameter property) podem ter o mesmo nome em TS.
    homonimos_estaticos: dict[str, set[str]] = {}

    def adicionar_campo_ecma(no, escopo: str, nome: str | None = None,
                              *, parameter_property: bool = False,
                              kind_forcado: str = "campo"):
        nome = nome or _nome_no(no, src)
        if not nome:
            return None
        sym = f"{escopo}.{nome}"
        corpo = texto(no, src)
        modificadores = _modificadores_ecma(no, src)
        assinatura_homonimo = None
        if ("static" in modificadores and linguagem in ("ts", "tsx")
                and nome in homonimos_estaticos.get(escopo, ())):
            assinatura_homonimo = f"{nome}`static"
            sym = f"{sym}__sig_{hashlib.sha256(assinatura_homonimo.encode('utf-8')).hexdigest()[:12]}"
        tipo = _tipo_ecma(no, src)
        inicializador = _valor_ecma(no, src)
        decoradores = _decoradores_metodo_ecma(no, src)
        n = {
            "id": sym, "id_base": f"{escopo}.{nome}", "nome": nome, "dono": escopo,
            "kind": kind_forcado, "lang": linguagem, "arquivo": rel,
            "linha": no.start_point[0] + 1, "hash": hash_corpo(corpo, nome),
            "forma": hash_forma(corpo), "tam": len(corpo), "tipo": tipo,
            "modifiers": modificadores, "readonly": "readonly" in modificadores,
            "optional": (no.type in {"property_signature", "optional_parameter"}
                         and "?" in [texto(c, src).strip() for c in no.children]),
            "parameter_property": parameter_property,
            "tem_corpo": False, "declarativo": True,
            "declaracoes": [{"arquivo": rel, "linha": no.start_point[0] + 1,
                               "hash": hash_corpo(corpo, nome), "tem_corpo": False,
                               "declarativo": True}],
            **_metadados_ast(no, src, linguagem, tem_corpo=False, declarativo=True),
        }
        if assinatura_homonimo:
            n["assinatura"] = assinatura_homonimo
        if decoradores:
            n["decorators"] = decoradores
        if inicializador is not None:
            n["initializer"] = inicializador
            n["default"] = inicializador
        nos.append(n)
        adicionar_chamadas(sym, no)
        return n

    def adicionar_assinatura_ecma(no, escopo: str):
        if no.type == "property_signature":
            n = adicionar_campo_ecma(no, escopo, kind_forcado="propriedade")
        else:
            nome = _nome_no(no, src)
            if no.type == "call_signature":
                nome = "call"
            elif no.type == "construct_signature":
                nome = "new"
            kind = ("construtor" if no.type == "construct_signature"
                    or (no.type == "method_signature" and nome == "constructor")
                    else "assinatura" if no.type == "call_signature" else "metodo")
            n = adicionar_funcao(
                no, nome, escopo, classe=no.type == "method_signature",
                kind_forcado=kind, declarativo_forcado=True,
            )
        if n is not None:
            n["tipo_assinatura_ecma"] = no.type
        return n

    def adicionar_tipo_ecma(no, escopo: str, kind: str):
        nome = _nome_no(no, src)
        if not nome:
            return None
        dono = escopo
        decs = _decoradores_ecma(no, src) if no.type in ("class_declaration", "abstract_class_declaration") else []
        nomes_dec = {re.sub(r"^@", "", d).split("(", 1)[0].split(".")[-1] for d in decs}
        if kind == "classe":
            if "Component" in nomes_dec:
                kind = "component"
            elif "Injectable" in nomes_dec:
                kind = "servico"
            elif "NgModule" in nomes_dec:
                kind = "module"
            elif nomes_dec & {"Pipe", "Directive"}:
                kind = "directive"
        eh_angular = (kind in {"component", "servico", "module", "directive"}
                      and "@angular/" in fonte)
        if eh_angular:
            dono = f"ng.{modulo_rel}"
        sym = f"{dono}.{nome}"
        corpo = texto(no, src)
        bases, interfaces = _heritanca_ecma(no, src)
        tem_corpo = no.type in ("class_declaration", "abstract_class_declaration")
        declarativo = not tem_corpo
        genericos = _nomes_genericos_ecma(no, src)
        n = {
            "id": sym, "id_base": sym, "nome": nome, "dono": dono,
            "kind": kind, "lang": linguagem, "arquivo": rel,
            "linha": no.start_point[0] + 1, "hash": hash_corpo(corpo, nome),
            "forma": hash_forma(corpo), "tam": len(corpo), "bases": bases,
            "implements": interfaces, "decorators": decs,
            "tipo_declaracao_ecma": no.type, "aridade_generica": len(genericos),
            "genericos": genericos, "tem_corpo": tem_corpo,
            "declarativo": declarativo,
            "declaracoes": [{"arquivo": rel, "linha": no.start_point[0] + 1,
                               "hash": hash_corpo(corpo, nome), "tem_corpo": tem_corpo,
                               "declarativo": declarativo}],
            **_metadados_ast(no, src, linguagem, tem_corpo=tem_corpo,
                             declarativo=declarativo),
        }
        if no.type == "type_alias_declaration":
            valor = campo(no, "value")
            if valor is None:
                valor = next((filho for filho in reversed(no.named_children)
                              if filho is not campo(no, "name")
                              and filho.type != "type_parameters"), None)
            n["tipo"] = texto(valor, src).strip() if valor is not None else ""
        if no.type == "enum_declaration":
            n["membros"] = _membros_enum_ecma(no, src)
        nos.append(n)
        for base in bases:
            arestas.append({"de": sym, "para": base, "tipo": "herda"})
        for interface in interfaces:
            arestas.append({"de": sym, "para": interface, "tipo": "herda"})
        return n, eh_angular

    def visitar(no, escopo: str):
        if no.type in ("arrow_function", "function_expression"):
            novo_escopo = escopo_callback(no, escopo)
            for filho in no.children:
                visitar(filho, novo_escopo)
            return
        if no.type == "interface_declaration":
            adicionado = adicionar_tipo_ecma(no, escopo, "interface")
            if adicionado is not None:
                interface_no, _ = adicionado
                corpo_interface = campo(no, "body") or next(
                    (filho for filho in no.children if filho.type == "object_type"), None,
                )
                if corpo_interface is not None:
                    for membro in corpo_interface.children:
                        visitar(membro, interface_no["id"])
            return
        if no.type == "object_type":
            # Corpo direto de interface/alias já tem identidade nomeada; só literal
            # anônimo (assinatura, cast, genérico, anotação, união) ganha escopo próprio.
            pai = no.parent
            if pai is not None and pai.type in (
                "interface_declaration", "type_alias_declaration",
            ):
                for filho in no.children:
                    visitar(filho, escopo)
                return
            literal = adicionar_tipo_literal_ecma(no, escopo)
            for filho in no.children:
                visitar(filho, literal["id"])
            return
        if no.type == "type_alias_declaration":
            adicionado = adicionar_tipo_ecma(no, escopo, "type")
            if adicionado is not None:
                tipo_no, _ = adicionado
                for filho in no.children:
                    if filho is not campo(no, "name"):
                        visitar(filho, tipo_no["id"])
            return
        if no.type == "enum_declaration":
            adicionar_tipo_ecma(no, escopo, "enum")
            return
        if no.type in ("property_signature", "method_signature",
                       "call_signature", "construct_signature"):
            adicionar_assinatura_ecma(no, escopo)
            return
        if no.type in ("class_declaration", "abstract_class_declaration"):
            adicionado = adicionar_tipo_ecma(no, escopo, "classe")
            if adicionado is None:
                return
            classe_no, eh_angular = adicionado
            sym = classe_no["id"]
            corpo_no = campo(no, "body")
            if corpo_no is not None:
                estaticos_classe: set[str] = set()
                instancia_classe: set[str] = set()
                for membro in corpo_no.children:
                    if membro.type == "method_definition":
                        if _nome_no(membro, src) == "constructor":
                            for parametro in _parametros_ecma(membro, src):
                                if parametro["parameter_property"] and parametro["nome"]:
                                    instancia_classe.add(parametro["nome"])
                    elif membro.type in ("public_field_definition", "field_definition"):
                        nome_campo = _nome_no(membro, src)
                        if nome_campo:
                            alvo_conjunto = (estaticos_classe if "static" in _modificadores_ecma(membro, src)
                                             else instancia_classe)
                            alvo_conjunto.add(nome_campo)
                homonimos_estaticos[sym] = estaticos_classe & instancia_classe
                for membro in corpo_no.children:
                    if membro.type == "method_definition":
                        nome_m = _nome_no(membro, src)
                        eh_construtor = nome_m == "constructor"
                        funcao = adicionar_funcao(
                            membro, nome_m, sym, True,
                            _decoradores_metodo_ecma(membro, src),
                            kind_forcado="construtor" if eh_construtor else None,
                        )
                        if funcao is None:
                            continue
                        if eh_construtor:
                            parametros = _parametros_ecma(membro, src)
                            for parametro in parametros:
                                tipo_bruto = parametro["tipo"]
                                if tipo_bruto:
                                    alvo = (_nome_tipo_injetado_ecma(
                                        campo(parametro["_no"], "type"), src,
                                    ) if eh_angular and campo(parametro["_no"], "type") is not None
                                        else f"{prefixo}.{modulo_rel}.{tipo_bruto}")
                                    if alvo:
                                        arestas.append({"de": sym, "tipo": "injeta", "para": alvo})
                                if parametro["parameter_property"] and parametro["nome"]:
                                    adicionar_campo_ecma(
                                        parametro["_no"], sym, parametro["nome"],
                                        parameter_property=True,
                                    )
                        corpo_metodo = campo(membro, "body")
                        if corpo_metodo is not None:
                            for filho in corpo_metodo.children:
                                visitar(filho, funcao["id"])
                        continue
                    if membro.type in ("public_field_definition", "field_definition"):
                        adicionar_campo_ecma(membro, sym)
                        continue
                    if membro.type in ("property_signature", "method_signature",
                                       "call_signature", "construct_signature"):
                        adicionar_assinatura_ecma(membro, sym)
                        continue
                    visitar(membro, sym)
            return
        if no.type in ("function_declaration", "generator_function_declaration"):
            funcao = adicionar_funcao(no, _nome_no(no, src), escopo)
            corpo_funcao = campo(no, "body")
            if funcao is not None and corpo_funcao is not None:
                for filho in corpo_funcao.children:
                    visitar(filho, funcao["id"])
            return
        if no.type == "variable_declarator":
            valor = campo(no, "value")
            nome = campo(no, "name")
            if valor is not None and nome is not None and valor.type in ("arrow_function", "function_expression"):
                funcao = adicionar_funcao(valor, texto(nome, src), escopo)
                corpo_funcao = campo(valor, "body")
                if funcao is not None and corpo_funcao is not None:
                    for filho in corpo_funcao.children:
                        visitar(filho, funcao["id"])
                return
        for filho in no.children:
            visitar(filho, escopo)

    visitar(tree.root_node, modulo)
    adicionar_chamadas(modulo, tree.root_node)
    for no in tree.root_node.children:
        bruto = texto(no, src)
        if no.type == "import_statement":
            m = re.search(r"\bfrom\s*(['\"])(.*?)\1|\bimport\s*(['\"])(.*?)\3", bruto)
            if m:
                arestas.append({"de": modulo, "para": m.group(2) or m.group(4), "tipo": "importa"})
    for m in re.finditer(r"\brequire\s*\(\s*(['\"])(.*?)\1\s*\)", fonte):
        arestas.append({"de": modulo, "para": m.group(2), "tipo": "importa"})
    _aplicar_adaptadores(rel, linguagem, src, tree, nos, arestas)


def extrair_ts(caminho: Path, rel: str, src: bytes, nos: list, arestas: list, tree=None):
    extrair_ecmascript(caminho, rel, src, nos, arestas, "ts", tree=tree)


def _erro_colisao_accessor_ecma(grupo: list[dict], motivo: str) -> RuntimeError:
    evidencias = []
    for n in sorted(grupo, key=lambda x: (x.get("arquivo", ""), x.get("linha", 0), x.get("lang", ""))):
        papel = n.get("_papel_accessor_ecma") or "metodo-comum"
        evidencias.append(f"{n.get('id')} | {n.get('lang')} | {n.get('kind')} | {papel} | "
                          f"{n.get('arquivo')}:{n.get('linha')}")
    return RuntimeError(motivo + ":\n  " + "\n  ".join(evidencias))


def _mesclar_sinais_ecma(fragmentos: list[dict]) -> dict:
    sinais = _sinais_vazios()
    for n in fragmentos:
        atuais = n.get("sinais", {})
        for chave in ("condicionais", "loops", "excecoes", "calculos", "literais", "chamadas"):
            sinais[chave] = sorted(set(sinais[chave]) | set(atuais.get(chave, [])))
        for chave in ("http", "outros"):
            sinais["side_effects"][chave] = sorted(set(sinais["side_effects"][chave]) |
                                                       set(atuais.get("side_effects", {}).get(chave, [])))
    return sinais


def _mesclar_listas_ecma(base: dict, fragmentos: list[dict]) -> None:
    chaves = {chave for n in fragmentos for chave, valor in n.items() if isinstance(valor, list)}
    for chave in sorted(chaves - {"accessors", "declaracoes"}):
        itens = [item for n in fragmentos for item in n.get(chave, [])]
        unicos = {json.dumps(item, ensure_ascii=False, sort_keys=True): item for item in itens}
        if unicos:
            base[chave] = [unicos[k] for k in sorted(unicos)]


def consolidar_nos_ecma(nos: list[dict]) -> list[dict]:
    """Marca overloads e une somente getter+setter; qualquer outra colisão permanece explícita."""
    overloads = defaultdict(list)
    for n in nos:
        if n.get("lang") in {"ts", "tsx"} and n.get("assinatura"):
            overloads[(n.get("lang"), n.get("id_base"))].append(n)
    for grupo in overloads.values():
        if len(grupo) > 1:
            for n in grupo:
                n["overload"] = True
                n["overload_count"] = len(grupo)

    ids_accessors = {n["id"] for n in nos if n.get("_papel_accessor_ecma")}
    if not ids_accessors:
        return consolidar_declaracoes_identicas_ecma(nos)
    grupos, outros = defaultdict(list), []
    for n in nos:
        if n["id"] in ids_accessors:
            grupos[n["id"]].append(n)
        else:
            outros.append(n)
    consolidados = []
    ordem_papel = {"get": 0, "set": 1}
    for ident, grupo in sorted(grupos.items()):
        accessors = [n for n in grupo if n.get("_papel_accessor_ecma")]
        if len(accessors) != len(grupo):
            raise _erro_colisao_accessor_ecma(
                grupo, "colisão ECMA mistura accessor e método comum com o mesmo ID")
        contratos = {(n.get("lang"), n.get("dono"), n.get("arquivo")) for n in grupo}
        if len(contratos) != 1:
            raise _erro_colisao_accessor_ecma(
                grupo, "accessors ECMA com o mesmo ID cruzam linguagem, classe/dono ou arquivo")
        papeis = [n["_papel_accessor_ecma"] for n in grupo]
        if len(grupo) > 1 and not (len(grupo) == 2 and sorted(papeis) == ["get", "set"]):
            raise _erro_colisao_accessor_ecma(
                grupo, "grupo accessor ECMA não é exatamente um getter e um setter complementares")

        por_linha = sorted(grupo, key=lambda x: (x.get("arquivo", ""), x.get("linha", 0),
                                                  ordem_papel[x["_papel_accessor_ecma"]]))
        canonicos = sorted(grupo, key=lambda x: ordem_papel[x["_papel_accessor_ecma"]])
        base = dict(por_linha[0])
        declaracoes = sorted(
            {json.dumps(d, ensure_ascii=False, sort_keys=True): d
             for n in grupo for d in n.get("declaracoes", [])}.values(),
            key=lambda d: (d.get("arquivo", ""), d.get("linha", 0), d.get("papel", ""), d.get("hash", "")))
        corpo_composto = "\n".join(n["_corpo_accessor_ecma"] for n in canonicos)
        nome_hash = base.get("nome") or nome_no_catalogo(base)
        base.update({
            "kind": "metodo",
            "arquivo": declaracoes[0]["arquivo"], "linha": declaracoes[0]["linha"],
            "declaracoes": declaracoes, "accessors": sorted(set(papeis), key=ordem_papel.get),
            "hash": hash_corpo(corpo_composto, nome_hash), "forma": hash_forma(corpo_composto),
            "tam": sum(n.get("tam", 0) for n in grupo),
            "sinais": _mesclar_sinais_ecma(grupo),
            "metricas_ast": _somar_metricas_ast([n.get("metricas_ast", {}) for n in grupo]),
        })
        _mesclar_listas_ecma(base, grupo)
        base.pop("_corpo_accessor_ecma", None)
        base.pop("_papel_accessor_ecma", None)
        consolidados.append(base)
    return consolidar_declaracoes_identicas_ecma(outros + consolidados)


def consolidar_declaracoes_identicas_ecma(nos: list[dict]) -> list[dict]:
    """Une declarações repetidas e textualmente idênticas do mesmo símbolo ECMA.

    Cobre dois fatos legítimos do TypeScript: declaration merging (a mesma
    interface declarada mais de uma vez) e literal de tipo anônimo repetido com
    a mesma forma no mesmo escopo. Colisão entre corpos diferentes continua
    explícita e é rejeitada adiante.
    """
    grupos, outros = defaultdict(list), []
    for n in nos:
        if n.get("lang") in {"ts", "tsx", "js", "jsx", "mjs", "cjs"}:
            grupos[n["id"]].append(n)
        else:
            outros.append(n)
    consolidados = []
    for _ident, grupo in sorted(grupos.items()):
        if len(grupo) == 1:
            consolidados.append(grupo[0])
            continue
        identico = len({
            (n.get("kind"), n.get("dono"), n.get("lang"), n.get("hash"), n.get("forma"))
            for n in grupo
        }) == 1
        if not identico:
            # Colisão real: preserva os nós para o erro com evidência do catálogo.
            consolidados.extend(grupo)
            continue
        ordenado = sorted(grupo, key=lambda x: (x.get("arquivo", ""), x.get("linha", 0)))
        base = dict(ordenado[0])
        declaracoes = sorted(
            {json.dumps(d, ensure_ascii=False, sort_keys=True): d
             for n in grupo for d in n.get("declaracoes", [])}.values(),
            key=lambda d: (d.get("arquivo", ""), d.get("linha", 0), d.get("hash", "")),
        )
        base["declaracoes"] = declaracoes
        base["arquivo"], base["linha"] = declaracoes[0]["arquivo"], declaracoes[0]["linha"]
        # Corpos idênticos: somar tamanho ou métrica inflaria custo e sinal.
        base["tam"] = max(n.get("tam", 0) for n in grupo)
        base["sinais"] = _mesclar_sinais_ecma(grupo)
        _mesclar_listas_ecma(base, grupo)
        base["declaracoes"] = declaracoes
        consolidados.append(base)
    return outros + consolidados


def normalizar_rota(rota: str | None) -> str:
    if not rota:
        return ""
    r = rota.strip().strip("\"'`")
    r = re.sub(r"^https?://[^/]+", "", r, flags=re.I)
    r = r.split("?", 1)[0].split("#", 1)[0]
    r = re.sub(r"/+", "/", r).strip("/").lower()
    r = re.sub(r"\[controller\]", "{controller}", r)
    r = re.sub(r"(^|/):[a-z_$][\w$-]*", r"\1{x}", r, flags=re.I)
    r = re.sub(r"\{[^}]*\}", "{x}", r)
    return r


def rotas_casam(a: str, b: str) -> bool:
    a, b = normalizar_rota(a), normalizar_rota(b)
    if a == b:
        return True
    sa, sb = a.split("/") if a else [], b.split("/") if b else []
    n = min(len(sa), len(sb))
    if n < 2:
        return False
    return all(x == y or x in ("*", "{x}") or y in ("*", "{x}") for x, y in zip(sa[-n:], sb[-n:]))


def juntar_http(nos: list, arestas: list):
    """Casa chamadas front/client com endpoints de qualquer backend pelo contrato verbo+rota."""
    controllers = {n["id"]: n for n in nos if n["kind"] == "controller"}
    endpoints = []
    for n in sorted((x for x in nos if x["kind"] == "endpoint"), key=lambda x: x["id"]):
        rota_pronta = n.get("rota_completa")
        if rota_pronta:
            rota = normalizar_rota(rota_pronta)
        else:
            classe = dono_no_catalogo(n)
            controller = controllers.get(classe, {})
            base = controller.get("rota") or ""
            nome_ctrl = nome_no_catalogo(controller or {"id": classe or ""}).replace("Controller", "").lower()
            rota = normalizar_rota((base + "/" + (n.get("rota") or "")).replace("{controller}", nome_ctrl).replace("[controller]", nome_ctrl))
        n["rota_completa"] = "/" + rota
        endpoints.append((n.get("http", "").upper(), rota, n["id"]))

    def qualidade_casamento(url: str, rota_endpoint: str) -> int:
        partes = url.split("/") if url else []
        if any("/".join(partes[i:]) == rota_endpoint for i in range(len(partes))):
            return 2
        return 1 if rotas_casam(url, rota_endpoint) else 0

    casadas = 0
    for a in sorted((x for x in arestas if x["tipo"] == "http"), key=lambda x: (x["de"], x["para"])):
        verbo, _, url = a["para"].partition(" ")
        url_n = normalizar_rota(url)
        candidatos = []
        for v, rota, endpoint_id in endpoints:
            qualidade = qualidade_casamento(url_n, rota) if v == verbo.upper() else 0
            if qualidade:
                candidatos.append((qualidade, len(rota.split("/")), endpoint_id))
        if candidatos:
            alvo = sorted(candidatos, key=lambda x: (-x[0], -x[1], x[2]))[0][2]
            arestas.append({"de": a["de"], "para": alvo, "tipo": "http-casada"})
            casadas += 1
    return casadas


def _normalizar_sinais(sinais: dict) -> dict:
    base = _sinais_vazios()
    base.update(sinais or {})
    for chave in ("condicionais", "loops", "excecoes", "calculos", "literais", "chamadas"):
        base[chave] = sorted(set(base.get(chave, [])))
    side = base.get("side_effects") or {}
    base["side_effects"] = {"http": sorted(set(side.get("http", []))), "outros": sorted(set(side.get("outros", [])))}
    return base


def _sinalizar_teste_no(no: dict) -> None:
    """Publica evidência objetiva de teste; classificação semântica fica no planner."""
    arquivo = str(no.get("arquivo", "")).replace("\\", "/").lower()
    nome = str(no.get("nome") or nome_no_catalogo(no))
    atributos = [str(x) for x in no.get("atributos", [])]
    decoradores = [str(x) for x in no.get("decorators", [])]
    chamadas = [str(x) for x in no.get("sinais", {}).get("chamadas", [])]
    eh_arquivo = bool(
        re.search(r"(?:^|/)(?:test|tests|spec|specs)(?:/|$)", arquivo)
        or re.search(r"(?:^|[._-])(?:spec|test)s?\.(?:cs|tsx?|jsx?|mjs|cjs|py)$", arquivo)
        or re.search(r"(?:Test|Tests|Spec|Specs)$", nome)
    )
    marcadores_atributo = [
        valor for valor in atributos + decoradores
        if re.search(
            r"(?:^|[.@])(?:Fact|Theory|Test|TestCase|TestMethod|DataTestMethod|"
            r"TestFixture|InlineData|MemberData|ClassData|pytest\.mark)(?:Attribute)?(?:$|\W)",
            valor, re.IGNORECASE,
        )
    ]
    marcadores_chamada = [
        valor for valor in chamadas
        if re.search(
            r"(?:^|\.)(?:Assert\w*|Expect|Should\w*|Verify\w*|MatchSnapshot|"
            r"ToMatchSnapshot|Throws?|Raises|describe|it|test)$",
            valor, re.IGNORECASE,
        )
    ]
    marcadores = sorted(set(marcadores_atributo + marcadores_chamada))
    comportamentais = [
        valor for valor in marcadores
        if re.search(
            r"(?:Assert|Expect|Should|Verify|Snapshot|Throws?|Raises|Fact|Theory|"
            r"TestCase|TestMethod|InlineData|MemberData|ClassData)",
            valor, re.IGNORECASE,
        )
    ]
    eh_teste = eh_arquivo or bool(marcadores)
    scaffolding = bool(
        eh_teste and not comportamentais
        and re.search(r"(?:Fixture|Builder|Mother|Mock|Fake|Stub|TestData|DataFactory)$", nome, re.IGNORECASE)
    )
    if eh_teste:
        no["teste"] = {
            "arquivo": eh_arquivo,
            "comportamental": bool(comportamentais),
            "scaffolding": scaffolding,
            "marcadores": marcadores,
        }


def agregar_metricas_ast_por_ownership(nos: list[dict]) -> None:
    """Agrega descendentes por `dono` sem contaminar a métrica AST local do tipo."""
    tipos = {
        "classe", "record", "interface", "struct", "enum", "type", "controller", "handler",
        "mensageria", "repositorio", "servico", "contrato", "component", "module", "directive",
    }
    por_id = {n["id"]: n for n in nos}
    filhos_por_dono = defaultdict(list)
    for n in nos:
        if n.get("dono") in por_id:
            filhos_por_dono[n["dono"]].append(n)
    memo, visitando = {}, set()

    def metricas_descendentes(ident: str) -> dict:
        if ident in memo:
            return memo[ident]
        if ident in visitando:
            raise RuntimeError(f"ciclo de ownership no catálogo envolvendo {ident}")
        visitando.add(ident)
        parcelas = []
        for filho in filhos_por_dono.get(ident, []):
            parcelas.append(filho["metricas_ast"])
            parcelas.append(metricas_descendentes(filho["id"]))
        visitando.remove(ident)
        memo[ident] = _somar_metricas_ast(parcelas)
        return memo[ident]

    for n in nos:
        if n.get("kind") in tipos:
            n["metricas_ast_agregadas_dos_filhos"] = metricas_descendentes(n["id"])


def _validar_metricas_ast(metricas: object, contexto: str) -> None:
    esperadas = set(_metricas_ast_vazias())
    if not isinstance(metricas, dict) or set(metricas) != esperadas:
        raise RuntimeError(f"{contexto}: metricas_ast deve ter exatamente {sorted(esperadas)}")
    for chave in (*_METRICAS_AST_SOMAVEIS, "profundidade_controle"):
        valor = metricas[chave]
        if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
            raise RuntimeError(f"{contexto}: métrica {chave} deve ser inteiro não negativo")
    if metricas["origem"] not in _ORIGENS_METRICAS_AST:
        raise RuntimeError(
            f"{contexto}: metricas_ast.origem deve ser uma de {sorted(_ORIGENS_METRICAS_AST)}"
        )
    side = metricas["side_effects"]
    if not isinstance(side, dict) or set(side) != {"http", "outros"}:
        raise RuntimeError(f"{contexto}: metricas_ast.side_effects inválido")
    for chave in ("http", "outros"):
        valor = side[chave]
        if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
            raise RuntimeError(f"{contexto}: métrica side_effects.{chave} deve ser inteiro não negativo")


def _validar_sinais(sinais: object, contexto: str) -> None:
    chaves = {"condicionais", "loops", "excecoes", "calculos", "literais", "chamadas", "side_effects"}
    if not isinstance(sinais, dict) or set(sinais) != chaves:
        raise RuntimeError(f"{contexto}: sinais deve ter exatamente {sorted(chaves)}")
    for chave in chaves - {"side_effects"}:
        if not isinstance(sinais[chave], list) or not all(isinstance(x, str) for x in sinais[chave]):
            raise RuntimeError(f"{contexto}: sinais.{chave} deve ser lista de textos")
    side = sinais["side_effects"]
    if not isinstance(side, dict) or set(side) != {"http", "outros"}:
        raise RuntimeError(f"{contexto}: sinais.side_effects inválido")
    for chave in ("http", "outros"):
        if not isinstance(side[chave], list) or not all(isinstance(x, str) for x in side[chave]):
            raise RuntimeError(f"{contexto}: sinais.side_effects.{chave} deve ser lista de textos")


def _validar_inventario_catalogo(cat: dict) -> None:
    inventario = cat.get("inventario_arquivos")
    if not isinstance(inventario, list):
        raise RuntimeError("inventario_arquivos deve ser lista")
    caminhos = []
    estados = defaultdict(int)
    chaves_health = {"origem", "ok", "has_error", "errors", "missing"}
    for item in inventario:
        contexto = f"inventário {item.get('caminho') if isinstance(item, dict) else '?'}"
        if not isinstance(item, dict):
            raise RuntimeError(f"{contexto}: entrada inválida")
        for chave in ("caminho", "hash", "linguagem", "estado", "motivo", "parse_health", "metricas_ast"):
            if chave not in item:
                raise RuntimeError(f"{contexto}: campo obrigatório ausente: {chave}")
        if not isinstance(item["caminho"], str) or not item["caminho"]:
            raise RuntimeError(f"{contexto}: caminho inválido")
        caminhos.append(item["caminho"])
        estado = item["estado"]
        if estado not in {"mapeado", "suspeito", "ignorado"}:
            raise RuntimeError(f"{contexto}: estado inválido: {estado!r}")
        estados[estado] += 1
        if not isinstance(item["motivo"], str) or not item["motivo"]:
            raise RuntimeError(f"{contexto}: motivo explícito obrigatório")
        health = item["parse_health"]
        if not isinstance(health, dict) or set(health) != chaves_health:
            raise RuntimeError(f"{contexto}: parse_health deve ter exatamente {sorted(chaves_health)}")
        if health["origem"] != "tree-sitter":
            raise RuntimeError(f"{contexto}: parse_health.origem inválida")
        if type(health["ok"]) is not bool or type(health["has_error"]) is not bool:
            raise RuntimeError(f"{contexto}: parse_health ok/has_error devem ser booleanos")
        for chave in ("errors", "missing"):
            valor = health[chave]
            if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
                raise RuntimeError(f"{contexto}: parse_health.{chave} inválido")
        if (health["errors"] or health["missing"]) and not health["has_error"]:
            raise RuntimeError(f"{contexto}: contagem de erro sem has_error")
        if estado in {"mapeado", "suspeito"} and health["ok"] != (not health["has_error"]):
            raise RuntimeError(f"{contexto}: parse_health.ok deve ser o inverso de has_error")
        if estado == "mapeado" and (not health["ok"] or health["has_error"]):
            raise RuntimeError(f"{contexto}: fonte mapeada com parse não íntegro")
        if estado == "suspeito" and (health["ok"] or not health["has_error"]):
            raise RuntimeError(f"{contexto}: fonte suspeita sem falha explícita")
        if item["linguagem"] == "sem-parser" and estado != "ignorado":
            raise RuntimeError(f"{contexto}: fonte sem parser deve permanecer ignorada")
        _validar_metricas_ast(item["metricas_ast"], contexto)
    if len(caminhos) != len(set(caminhos)):
        raise RuntimeError("inventario_arquivos contém caminhos duplicados")
    esperados = {
        "arquivos": len(inventario),
        "fontes_mapeadas": estados["mapeado"],
        "fontes_suspeitas": estados["suspeito"],
    }
    for chave, esperado in esperados.items():
        if cat.get(chave) != esperado:
            raise RuntimeError(f"{chave}={cat.get(chave)!r}; esperado {esperado}")
    agregado = _somar_metricas_ast([
        item["metricas_ast"] for item in inventario
        if item["estado"] in {"mapeado", "suspeito"}
    ])
    _validar_metricas_ast(cat.get("metricas_ast_agregadas"), "cat.metricas_ast_agregadas")
    if cat["metricas_ast_agregadas"] != agregado:
        raise RuntimeError("cat.metricas_ast_agregadas diverge da soma única das fontes suportadas")


def ordenar_deduplicar_catalogo(cat: dict) -> None:
    _validar_inventario_catalogo(cat)
    ids_cs = []
    linguagens_ecma = {"ts", "tsx", "js", "jsx", "mjs", "cjs"}
    for n in cat.get("nos", []):
        if not isinstance(n, dict):
            raise RuntimeError("nó do catálogo deve ser objeto")
        contexto = f"nó {n.get('id', '?')} em {n.get('arquivo', '?')}:{n.get('linha', '?')}"
        campos = ("id", "id_base", "nome", "dono", "kind", "lang", "arquivo", "linha",
                  "hash", "forma", "tam", "sinais", "metricas_ast")
        faltantes_universais = [chave for chave in campos if chave not in n]
        if faltantes_universais:
            raise RuntimeError(f"{contexto}: campos universais ausentes: {faltantes_universais}")
        for chave in ("id", "id_base", "nome", "kind", "lang", "arquivo", "hash", "forma"):
            if not isinstance(n[chave], str) or not n[chave]:
                raise RuntimeError(f"{contexto}: {chave} deve ser texto não vazio")
        if n["dono"] is not None and (not isinstance(n["dono"], str) or not n["dono"]):
            raise RuntimeError(f"{contexto}: dono deve ser texto não vazio ou null")
        if isinstance(n["linha"], bool) or not isinstance(n["linha"], int) or n["linha"] < 1:
            raise RuntimeError(f"{contexto}: linha deve ser inteiro positivo")
        if isinstance(n["tam"], bool) or not isinstance(n["tam"], int) or n["tam"] < 0:
            raise RuntimeError(f"{contexto}: tam deve ser inteiro não negativo")
        n["sinais"] = _normalizar_sinais(n["sinais"])
        _validar_sinais(n["sinais"], contexto)
        _validar_metricas_ast(n["metricas_ast"], contexto)
        if "metricas_ast_agregadas_dos_filhos" in n:
            _validar_metricas_ast(n["metricas_ast_agregadas_dos_filhos"], contexto)
        eh_sintetico_regex = n["id"].startswith("node.") or bool(n.get("inline"))
        if eh_sintetico_regex and n.get("origem") != "regex":
            raise RuntimeError(f"{contexto}: nó sintético regex deve declarar origem='regex'")
        if n.get("origem") in {"ast", "regex"} and n["metricas_ast"]["origem"] != n["origem"]:
            raise RuntimeError(f"{contexto}: origem do nó e de metricas_ast divergem")
        if n.get("origem") == "regex" and n["metricas_ast"] != _metricas_ast_vazias("regex"):
            raise RuntimeError(f"{contexto}: nó regex não pode fingir métricas AST")
        _sinalizar_teste_no(n)
        for chave in ("bases", "atributos", "decorators", "urls", "literais", "origens_complementares"):
            if isinstance(n.get(chave), list):
                n[chave] = sorted(set(n[chave]))
        if isinstance(n.get("declaracoes"), list):
            n["declaracoes"] = sorted(n["declaracoes"], key=lambda d: (d.get("arquivo", ""), d.get("linha", 0), d.get("hash", "")))
        if isinstance(n.get("registros"), list):
            n["registros"] = sorted(n["registros"], key=lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True))
        if n.get("lang") == "cs":
            ids_cs.append(n["id"])
            if n.get("kind") in ("metodo", "endpoint", "construtor", "indexer"):
                faltantes = [k for k in ("nome", "dono", "id_base", "assinatura") if not n.get(k)]
                esperado = id_base_no_catalogo(n) + "__sig_" + hashlib.sha256(n.get("assinatura", "").encode("utf-8")).hexdigest()[:12]
                if faltantes or n["id"] != esperado:
                    raise RuntimeError(f"identidade C# inválida em {n.get('arquivo')}:{n.get('linha')}: "
                                       f"faltantes={faltantes}, id={n['id']}, esperado={esperado}")
        if n.get("lang") in linguagens_ecma:
            eh_endpoint_sintetico = n.get("kind") == "endpoint" and n.get("id", "").startswith("node.")
            if not eh_endpoint_sintetico:
                faltantes = [k for k in ("nome", "dono", "id_base") if not n.get(k)]
                base_esperada = f"{n.get('dono')}.{n.get('nome')}" if not faltantes else None
                assinatura = n.get("assinatura")
                if assinatura:
                    if n.get("lang") not in {"ts", "tsx"}:
                        raise RuntimeError(f"assinatura ECMA só é válida para TS/TSX em {contexto}")
                    id_esperado = base_esperada + "__sig_" + hashlib.sha256(
                        assinatura.encode("utf-8")
                    ).hexdigest()[:12] if base_esperada else None
                else:
                    id_esperado = base_esperada
                modulo_angular = f"ng.{_modulo(n.get('arquivo', ''))}."
                angular_invalido = n.get("id", "").startswith("ng.") and not n["id"].startswith(modulo_angular)
                if (faltantes or n.get("id_base") != base_esperada
                        or n.get("id") != id_esperado or angular_invalido):
                    raise RuntimeError(f"identidade ECMA inválida em {n.get('arquivo')}:{n.get('linha')}: "
                                       f"faltantes={faltantes}, id={n.get('id')}, "
                                       f"id_base={n.get('id_base')}, esperado={id_esperado}")
    if len(ids_cs) != len(set(ids_cs)):
        repetidos = sorted(i for i in set(ids_cs) if ids_cs.count(i) > 1)
        raise RuntimeError("IDs C# duplicados após consolidação: " + ", ".join(repetidos))

    def unicos(itens):
        vistos, out = set(), []
        for item in sorted(itens, key=lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True)):
            chave = json.dumps(item, ensure_ascii=False, sort_keys=True)
            if chave not in vistos:
                vistos.add(chave)
                out.append(item)
        return out
    cat["nos"] = sorted(unicos(cat.get("nos", [])), key=lambda x: (x.get("id", ""), x.get("arquivo", ""), x.get("linha", 0), x.get("kind", ""), json.dumps(x, ensure_ascii=False, sort_keys=True)))
    por_id = defaultdict(list)
    for n in cat["nos"]:
        por_id[n.get("id", "")].append(n)
    duplicados = {ident: grupo for ident, grupo in por_id.items() if len(grupo) > 1}
    if duplicados:
        evidencias = []
        for ident, grupo in sorted(duplicados.items()):
            for n in sorted(grupo, key=lambda x: (x.get("lang", ""), x.get("kind", ""),
                                                   x.get("arquivo", ""), x.get("linha", 0))):
                evidencias.append(f"id={ident} | lang={n.get('lang')} | kind={n.get('kind')} | "
                                  f"arquivo={n.get('arquivo')} | linha={n.get('linha')}")
        raise RuntimeError("IDs duplicados no catálogo após deduplicação JSON exata:\n  " + "\n  ".join(evidencias))
    cat["arestas"] = sorted(unicos(cat.get("arestas", [])), key=lambda x: (x.get("de", ""), x.get("tipo", ""), x.get("para", ""), json.dumps(x, ensure_ascii=False, sort_keys=True)))
    cat["inventario_arquivos"] = sorted(cat.get("inventario_arquivos", []), key=lambda x: x["caminho"])
    for chave in ("registros", "hosts", "varreduras", "clones"):
        if isinstance(cat.get(chave), list):
            cat[chave] = unicos(cat[chave])


# ---------------------------------------------------------------- main

def _referencia_federada(repo: str, no: dict | None, simbolo: str | None = None) -> dict:
    no = no or {}
    return {
        "repo": repo,
        "simbolo": no.get("id") or simbolo,
        "hash": no.get("hash"),
        "arquivo": no.get("arquivo"),
        "linha": no.get("linha"),
    }


def _contrato_http_federado(chamada: str) -> dict:
    verbo, _, url = chamada.partition(" ")
    rota = normalizar_rota(url)
    return {
        "verbo": verbo.upper(),
        "rota": "/" + rota if rota else "",
        "chamada": chamada,
    }


def _raiz_comparavel(valor) -> str | None:
    try:
        return os.path.normcase(str(Path(valor).resolve())) if valor else None
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def _validar_metadados_geracao(geracao: object, contexto: str) -> dict:
    if not isinstance(geracao, dict):
        raise RuntimeError(f"{contexto}: geracao deve ser objeto")
    catalogo_hash = geracao.get("catalogo_hash")
    if not isinstance(catalogo_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", catalogo_hash):
        raise RuntimeError(f"{contexto}: geracao.catalogo_hash deve ser SHA-256 hexadecimal")
    esperado_id = f"sha256:{catalogo_hash}"
    if geracao.get("id") != esperado_id:
        raise RuntimeError(
            f"{contexto}: geracao.id incoerente; esperado {esperado_id!r}"
        )
    origem = geracao.get("origem")
    if origem not in ("git", "catalogo"):
        raise RuntimeError(f"{contexto}: geracao.origem deve ser git ou catalogo")
    head, dirty = geracao.get("head"), geracao.get("dirty")
    if origem == "git":
        if not isinstance(head, str) or not head.strip():
            raise RuntimeError(f"{contexto}: geracao.head é obrigatório quando Git está disponível")
        if not isinstance(dirty, bool):
            raise RuntimeError(f"{contexto}: geracao.dirty deve ser booleano quando Git está disponível")
    elif head is not None or dirty is not None:
        raise RuntimeError(
            f"{contexto}: geracao.head e geracao.dirty devem ser null sem Git"
        )
    return geracao


def _validar_catalogo_federacao(raiz: Path, cat: object) -> dict[str, dict]:
    contexto = f"catálogo federado {raiz}"
    if not isinstance(cat, dict):
        raise RuntimeError(f"{contexto}: objeto JSON esperado")
    if cat.get("schema_version") != 2:
        raise RuntimeError(f"{contexto}: schema_version deve ser 2")
    nos, arestas = cat.get("nos"), cat.get("arestas")
    if not isinstance(nos, list) or not isinstance(arestas, list):
        raise RuntimeError(f"{contexto}: nos e arestas devem ser listas")
    por_id: dict[str, dict] = {}
    for indice, no in enumerate(nos, 1):
        if not isinstance(no, dict):
            raise RuntimeError(f"{contexto}: nó {indice} deve ser objeto")
        ident, corpo_hash = no.get("id"), no.get("hash")
        if not isinstance(ident, str) or not ident.strip():
            raise RuntimeError(f"{contexto}: nó {indice} sem id")
        if not isinstance(corpo_hash, str) or not corpo_hash.strip():
            raise RuntimeError(f"{contexto}: nó {ident!r} sem hash")
        if ident in por_id:
            raise RuntimeError(f"{contexto}: id de nó duplicado {ident!r}")
        por_id[ident] = no
    for indice, aresta in enumerate(arestas, 1):
        if not isinstance(aresta, dict):
            raise RuntimeError(f"{contexto}: aresta {indice} deve ser objeto")
        for campo in ("de", "para", "tipo"):
            if not isinstance(aresta.get(campo), str) or not aresta[campo].strip():
                raise RuntimeError(f"{contexto}: aresta {indice} sem {campo}")
        if aresta["de"] not in por_id:
            raise RuntimeError(
                f"{contexto}: aresta {indice} referencia origem ausente {aresta['de']!r}"
            )
    geracao = _validar_metadados_geracao(cat.get("geracao"), contexto)
    esperada = construir_geracao(cat, raiz)
    for campo in ("id", "origem", "head", "dirty", "catalogo_hash"):
        if geracao.get(campo) != esperada.get(campo):
            raise RuntimeError(
                f"{contexto}: geracao.{campo} diverge do catálogo/repositório atual "
                f"(catálogo={geracao.get(campo)!r}, atual={esperada.get(campo)!r})"
            )
    return por_id


def _validar_referencia_topologia(
    referencia: object, contexto: str, repos: set[str],
    nos_por_repo: dict[str, dict[str, dict]],
) -> None:
    if not isinstance(referencia, dict):
        raise RuntimeError(f"{contexto}: referência deve ser objeto")
    repo, simbolo = referencia.get("repo"), referencia.get("simbolo")
    if not isinstance(repo, str) or repo not in repos:
        raise RuntimeError(f"{contexto}: repo ausente ou desconhecido {repo!r}")
    for campo in ("simbolo", "hash", "arquivo"):
        if not isinstance(referencia.get(campo), str) or not referencia[campo].strip():
            raise RuntimeError(f"{contexto}: referência sem {campo}")
    if not isinstance(referencia.get("linha"), int) or referencia["linha"] < 1:
        raise RuntimeError(f"{contexto}: referência sem linha válida")
    if repo not in nos_por_repo:
        return
    no = nos_por_repo[repo].get(simbolo)
    if no is None:
        raise RuntimeError(f"{contexto}: símbolo {repo}:{simbolo} ausente no catálogo")
    for campo_no, campo_ref in (("hash", "hash"), ("arquivo", "arquivo"), ("linha", "linha")):
        if no.get(campo_no) != referencia.get(campo_ref):
            raise RuntimeError(
                f"{contexto}: {campo_ref} diverge para {repo}:{simbolo} "
                f"(catálogo={no.get(campo_no)!r}, referência={referencia.get(campo_ref)!r})"
            )


def _validar_referencias_topologia(
    topologia: dict, repos: set[str], nos_por_repo: dict[str, dict[str, dict]],
) -> None:
    http = topologia.get("http")
    if not isinstance(http, list):
        raise RuntimeError("topologia: http deve ser lista")
    for indice, aresta in enumerate(http, 1):
        if not isinstance(aresta, dict) or aresta.get("direcao") != "origem-para-destino":
            raise RuntimeError(f"topologia: http[{indice}] sem direção comprovada")
        _validar_referencia_topologia(
            aresta.get("origem"), f"topologia: http[{indice}].origem", repos, nos_por_repo,
        )
        _validar_referencia_topologia(
            aresta.get("destino"), f"topologia: http[{indice}].destino", repos, nos_por_repo,
        )

    mensageria = topologia.get("mensageria")
    if not isinstance(mensageria, dict):
        raise RuntimeError("topologia: mensageria deve ser objeto")
    direcionadas = mensageria.get("arestas_direcionadas")
    canais = mensageria.get("canais")
    if not isinstance(direcionadas, list) or not isinstance(canais, list):
        raise RuntimeError(
            "topologia: mensageria.arestas_direcionadas e mensageria.canais devem ser listas"
        )
    for indice, aresta in enumerate(direcionadas, 1):
        if not isinstance(aresta, dict) or aresta.get("direcao") != "origem-para-destino":
            raise RuntimeError(
                f"topologia: mensageria.arestas_direcionadas[{indice}] sem direção comprovada"
            )
        _validar_referencia_topologia(
            aresta.get("origem"),
            f"topologia: mensageria.arestas_direcionadas[{indice}].origem",
            repos, nos_por_repo,
        )
        _validar_referencia_topologia(
            aresta.get("destino"),
            f"topologia: mensageria.arestas_direcionadas[{indice}].destino",
            repos, nos_por_repo,
        )
    for indice, canal in enumerate(canais, 1):
        if not isinstance(canal, dict) or canal.get("direcao") != "nao-comprovada":
            raise RuntimeError(
                f"topologia: mensageria.canais[{indice}] deve manter direção nao-comprovada"
            )
        participantes = canal.get("participantes")
        if not isinstance(participantes, list):
            raise RuntimeError(
                f"topologia: mensageria.canais[{indice}].participantes deve ser lista"
            )
        for participante_indice, participante in enumerate(participantes, 1):
            _validar_referencia_topologia(
                participante,
                f"topologia: mensageria.canais[{indice}].participantes[{participante_indice}]",
                repos, nos_por_repo,
            )

    sem_dono = topologia.get("chamadas_http_sem_dono")
    if not isinstance(sem_dono, list):
        raise RuntimeError("topologia: chamadas_http_sem_dono deve ser lista")
    for indice, chamada in enumerate(sem_dono, 1):
        if not isinstance(chamada, dict):
            raise RuntimeError(f"topologia: chamadas_http_sem_dono[{indice}] deve ser objeto")
        _validar_referencia_topologia(
            chamada.get("origem"),
            f"topologia: chamadas_http_sem_dono[{indice}].origem",
            repos, nos_por_repo,
        )


def _repo_topologia_atual(topologia: dict, raiz: Path, cat: dict) -> tuple[dict | None, str | None]:
    if topologia.get("schema_version") != 2:
        return None, "schema diferente de 2"
    try:
        repos = topologia.get("repos")
        if not isinstance(repos, list) or not all(isinstance(repo, dict) for repo in repos):
            raise RuntimeError("topologia: repos deve ser lista de objetos")
        raiz_local = _raiz_comparavel(raiz)
        nomes: set[str] = set()
        raizes: set[str] = set()
        nos_por_repo: dict[str, dict[str, dict]] = {}
        correspondentes: list[dict] = []
        for indice, repo in enumerate(repos, 1):
            nome = repo.get("nome")
            if not isinstance(nome, str) or not nome.strip() or nome in nomes:
                raise RuntimeError(f"topologia: repos[{indice}].nome ausente ou duplicado")
            raiz_repo = _raiz_comparavel(repo.get("raiz"))
            if raiz_repo is None or raiz_repo in raizes:
                raise RuntimeError(f"topologia: repos[{indice}].raiz inválida ou duplicada")
            geracao_topologia = _validar_metadados_geracao(
                repo.get("geracao"), f"topologia: repo {nome}",
            )
            if raiz_repo == raiz_local:
                catalogo_atual = cat
                correspondentes.append(repo)
            else:
                caminho_catalogo = Path(repo["raiz"]) / ".harness" / "catalogo.json"
                try:
                    catalogo_atual = json.loads(
                        caminho_catalogo.read_text(encoding="utf-8-sig")
                    )
                except (OSError, json.JSONDecodeError) as exc:
                    raise RuntimeError(
                        f"topologia: catálogo atual de {nome} indisponível ou inválido: {exc}"
                    ) from exc
            nos_por_repo[nome] = _validar_catalogo_federacao(Path(repo["raiz"]), catalogo_atual)
            geracao_atual = catalogo_atual["geracao"]
            for campo in ("id", "origem", "head", "dirty", "catalogo_hash"):
                if geracao_topologia.get(campo) != geracao_atual.get(campo):
                    raise RuntimeError(
                        f"topologia: repo {nome}: geracao.{campo} divergiu "
                        f"(catálogo={geracao_atual.get(campo)!r}, "
                        f"topologia={geracao_topologia.get(campo)!r})"
                    )
            nomes.add(nome)
            raizes.add(raiz_repo)
        if len(correspondentes) != 1:
            return None, f"raiz local aparece {len(correspondentes)} vez(es)"
        repo_local = correspondentes[0]
        _validar_referencias_topologia(topologia, nomes, nos_por_repo)
        return repo_local, None
    except RuntimeError as exc:
        return None, str(exc)


def federar(repos: list, saida: Path):
    """Join por contrato; JSON preserva evidência e só afirma direção quando ela é explícita."""
    cats, raizes, por_id = {}, {}, {}
    for r in repos:
        r = Path(r).resolve()
        caminho_catalogo = r / ".harness" / "catalogo.json"
        if not caminho_catalogo.exists():
            print(
                f"[aviso] {r.name}: sem .harness/catalogo.json — rode a extração nele primeiro",
                file=sys.stderr,
            )
            continue
        try:
            c = json.loads(caminho_catalogo.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"catálogo federado inválido em {caminho_catalogo}: {exc}") from exc
        if r.name in cats and raizes[r.name] != r:
            raise RuntimeError(f"nomes de repositório duplicados na federação: {r.name}")
        por_id[r.name] = _validar_catalogo_federacao(r, c)
        cats[r.name], raizes[r.name] = c, r

    quando = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    endpoints = defaultdict(list)
    for repo, c in cats.items():
        for n in c.get("nos", []):
            if n.get("kind") == "endpoint" and n.get("rota_completa"):
                chave = ((n.get("http") or "").upper(), normalizar_rota(n["rota_completa"]))
                endpoints[chave].append((repo, n))

    topicos = defaultdict(set)
    explicitas = defaultdict(lambda: {"publica-em": [], "consome-de": []})
    for repo, c in cats.items():
        for n in c.get("nos", []):
            for lit in n.get("literais", []):
                topicos[lit].add((repo, n["id"]))
        for a in c.get("arestas", []):
            if a.get("tipo") not in ("publica-em", "consome-de"):
                continue
            canal = a.get("para")
            no = por_id[repo].get(a.get("de"))
            if not canal or not no:
                continue
            topicos[canal].add((repo, no["id"]))
            explicitas[canal][a["tipo"]].append({
                "participante": _referencia_federada(repo, no),
                "evidencia": {"tipo": a["tipo"], "de": a.get("de"), "para": canal},
            })

    http, sem_dono, resumo = [], [], defaultdict(int)
    for repo, c in cats.items():
        for a in c.get("arestas", []):
            if a.get("tipo") != "http":
                continue
            chamada = a.get("para", "")
            contrato = _contrato_http_federado(chamada)
            partes = normalizar_rota(contrato["rota"]).split("/")
            alvos = None
            for i in range(len(partes)):
                alvos = endpoints.get((contrato["verbo"], "/".join(partes[i:])))
                if alvos:
                    break
            origem = _referencia_federada(repo, por_id[repo].get(a.get("de")), a.get("de"))
            evidencia = {"tipo": "http", "de": a.get("de"), "para": chamada}
            if not alvos:
                sem_dono.append({"origem": origem, "contrato": contrato, "evidencia": evidencia})
                continue
            for repo_destino, no_destino in alvos:
                if repo_destino == repo:
                    continue
                http.append({
                    "origem": origem,
                    "destino": _referencia_federada(repo_destino, no_destino),
                    "contrato": contrato,
                    "direcao": "origem-para-destino",
                    "evidencia": evidencia,
                })
                resumo[(repo, repo_destino)] += 1

    arestas_mensageria = []
    for canal, lados in sorted(explicitas.items()):
        for publicacao in lados["publica-em"]:
            for consumo in lados["consome-de"]:
                arestas_mensageria.append({
                    "identificador": canal,
                    "origem": publicacao["participante"],
                    "destino": consumo["participante"],
                    "direcao": "origem-para-destino",
                    "evidencia": {
                        "publica-em": publicacao["evidencia"],
                        "consome-de": consumo["evidencia"],
                    },
                })
    arestas_mensageria = list({
        json.dumps(a, ensure_ascii=False, sort_keys=True): a for a in arestas_mensageria
    }.values())

    canais = []
    motivo = ("O mesmo identificador citado por símbolos só comprova participação; "
              "publicador e consumidor não são inferidos sem arestas explícitas publica-em/consome-de.")
    for identificador, partes in sorted(topicos.items()):
        participantes = [_referencia_federada(repo, por_id[repo].get(simbolo), simbolo)
                         for repo, simbolo in sorted(partes)]
        canais.append({
            "identificador": identificador,
            "tipo": "desconhecido",
            "direcao": "nao-comprovada",
            "motivo": motivo,
            "participantes": participantes,
        })

    http.sort(key=lambda a: (a["origem"]["repo"], a["destino"]["repo"],
                             a["origem"]["simbolo"] or "", a["destino"]["simbolo"] or "",
                             a["contrato"]["chamada"]))
    sem_dono.sort(key=lambda a: (a["origem"]["repo"], a["origem"]["simbolo"] or "",
                                  a["contrato"]["chamada"]))
    arestas_mensageria.sort(key=lambda a: (a["identificador"], a["origem"]["repo"],
                                            a["origem"]["simbolo"] or "", a["destino"]["repo"],
                                            a["destino"]["simbolo"] or ""))
    topologia = {
        "schema_version": 2,
        "quando": quando,
        "repos": [{"nome": repo, "raiz": str(raizes[repo]), "geracao": cats[repo].get("geracao")}
                  for repo in sorted(cats)],
        "http": http,
        "mensageria": {"canais": canais, "arestas_direcionadas": arestas_mensageria},
        "chamadas_http_sem_dono": sem_dono,
    }
    _validar_referencias_topologia(topologia, set(cats), por_id)

    linhas = ["# Topologia entre repositórios — GERADO (join por identificador de contrato)", "",
              f"_gerado em {quando}_", "",
              "Cada repo afirma só o próprio lado. HTTP casado tem direção; citação de canal de mensageria não tem.",
              "**Afirma presença, não completude.** Chamada sem dono e canal com um lado só continuam perguntas para pessoas.", "",
              "## Repositórios e gerações"]
    for repo in topologia["repos"]:
        geracao = repo.get("geracao") or {}
        linhas.append(f"- `{repo['nome']}` · raiz `{repo['raiz']}` · geração `{geracao.get('id') or 'ausente'}` · HEAD `{geracao.get('head') or 'ausente'}`")
    linhas += ["", "## Resumo repo → repo (HTTP dirigido)"]
    linhas += [f"- `{a}` → `{b}`: {n}" for (a, b), n in sorted(resumo.items())] or ["- nenhuma aresta casada"]
    linhas += ["", "## HTTP entre repos — direção comprovada pela chamada"]
    linhas += [f"- `{a['origem']['repo']}` → `{a['destino']['repo']}` · `{a['origem']['simbolo']}` → `{a['destino']['simbolo']}` (`{a['contrato']['chamada']}`)"
               for a in http] or ["- nenhuma"]
    linhas += ["", "## Mensageria — direção comprovada somente por arestas explícitas"]
    linhas += [f"- `{a['identificador']}` · `{a['origem']['repo']}`:`{a['origem']['simbolo']}` → `{a['destino']['repo']}`:`{a['destino']['simbolo']}`"
               for a in arestas_mensageria] or ["- nenhuma aresta publica-em + consome-de comprovada"]
    linhas += ["", "## Mensageria — participação sem direção"]
    linhas += [f"- `{c['identificador']}` · " + ", ".join(f"`{p['repo']}`:`{p['simbolo']}`" for p in c["participantes"]) + " · **não prova direção**"
               for c in canais] or ["- nenhum identificador encontrado"]
    linhas += ["", "## Chamadas HTTP sem dono"]
    linhas += [f"- `{a['origem']['repo']}` · `{a['origem']['simbolo']}` chama `{a['contrato']['chamada']}` — sem dono em nenhum repo mapeado (sistema externo? repo faltando?)"
               for a in sem_dono] or ["- nenhuma"]
    md = "\n".join(linhas) + "\n"
    js = json.dumps(topologia, ensure_ascii=False, indent=1)

    saida.mkdir(parents=True, exist_ok=True)
    destinos = [saida] + [Path(r).resolve() / ".harness" for r in repos
                          if (Path(r).resolve() / ".harness").exists()]
    vistos = set()
    for destino in destinos:
        chave = _raiz_comparavel(destino)
        if chave in vistos:
            continue
        vistos.add(chave)
        plano = {destino / "topologia-repos.md": md, destino / "topologia-repos.json": js}
        validar_plano_publicacao(plano)
        publicar_lote_atomico(plano)
    print(f"{len(cats)} repos · {len(http)} arestas http entre repos · {len(canais)} canais · "
          f"{len(arestas_mensageria)} arestas de mensageria comprovadas · {len(sem_dono)} chamadas sem dono\n"
          f"{saida / 'topologia-repos.md'}\n{saida / 'topologia-repos.json'}")


def _main_impl():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raiz", default=None)
    ap.add_argument("--harness-dir", default=None, help="diretório de saída/estado; uso interno do instalador atômico")
    ap.add_argument("--federar", nargs="+", default=None)
    ap.add_argument("--saida", default=None)
    ap.add_argument("--impacto", default=None)
    ap.add_argument("--fluxo", default=None)
    ap.add_argument("--saude", action="store_true")
    ap.add_argument("--dias", type=int, default=90)
    ap.add_argument("--logs", default=None)
    ap.add_argument("--confirmar", default=None, help="símbolo (ou 'todos'): marca o texto escrito como relido contra o código atual")
    ap.add_argument("--profundidade", type=int, default=2)
    ap.add_argument("--so-deriva", action="store_true",
                    help="publica só deriva.md/deriva.json e pula catálogo, fluxos, pendentes e "
                         "transversais. ATENÇÃO: deixa o catálogo na geração anterior enquanto a "
                         "deriva avança, e o preflight exige as duas iguais — serve para inspecionar "
                         "o que mudou, nunca antes de planejar ou mapear")
    ap.add_argument("--podar-arquivo", nargs="?", type=int, const=2000, default=None, metavar="N",
                    help="corta o arquivo de eventos órfãos para os últimos N (padrão 2000) e sai, sem extrair")
    ap.add_argument("--ignorar-envelopes-pendentes", action="store_true",
                    help="extrai mesmo com .harness/eventos-*.jsonl pendente; o envelope deixa de poder "
                         "ser aplicado. Use só para descartar de propósito lixo de onda abortada")
    args = ap.parse_args()

    if args.federar:
        federar(args.federar, Path(args.saida).expanduser() if args.saida else casa_harness() / "harness" / "federado")
        return

    raiz = Path(args.raiz).resolve() if args.raiz else Path(__file__).resolve().parent.parent
    pasta = Path(args.harness_dir).resolve() if args.harness_dir else raiz / ".harness"
    p_json = pasta / "catalogo.json"

    if args.podar_arquivo is not None:
        podar_arquivo_orfaos(pasta / ARQUIVO_ORFAOS, args.podar_arquivo)
        return

    if args.saude:
        cat = carregar_json(p_json)
        if not cat:
            print("sem catalogo.json — rode a extração primeiro")
            return
        logs = ler_logs_csv(Path(args.logs)) if args.logs else None
        md, tags = render_saude(cat, raiz, args.dias, logs, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ"))
        plano_saude = {pasta / "saude.md": md, pasta / "saude.json": tags}
        validar_plano_publicacao(plano_saude)
        publicar_lote_atomico(plano_saude)
        print(md.split("\n\n")[0] + f"\n→ {pasta / 'saude.md'}")
        return

    if args.fluxo:
        cat = carregar_json(p_json)
        if not cat:
            print("sem catalogo.json — rode a extração primeiro")
            return
        recarregar_curadas(cat, pasta)
        origens = resolver_entrada(cat, args.fluxo)
        if not origens:
            print(f"não achei entrada para '{args.fluxo}'. Tente 'VERBO /rota', um sufixo de símbolo, ou grep no catalogo.md")
            return
        if len(origens) > 1:
            print("ambíguo — escolha um:")
            [print("  " + o) for o in origens]
            return
        print(f"# Fluxo forward a partir de `{origens[0]}` (profundidade {args.profundidade})\n")
        print("Roteiro de leitura: abra os arquivos NESTA ordem, só nas linhas indicadas. `chama?` = casamento ambíguo por nome; `fora do mapa` = alvo não catalogado.\n")
        passos_fluxo = fluxo(cat, origens[0], args.profundidade)
        for prof, no, via, arq, lin, lits in passos_fluxo:
            loc = f" — {arq}:{lin}" if arq else ""
            lit = f"  publica/consome: {', '.join(lits)}" if lits else ""
            print(f"{'  ' * prof}- [{via}] `{no}`{loc}{lit}")
        armadilhas_fluxo = armadilhas_no_fluxo(cat, origens[0], passos_fluxo)
        if armadilhas_fluxo:
            print("\n## Armadilhas no caminho (efeito do mecanismo; não aparecem nos passos acima)")
            for a in armadilhas_fluxo:
                print(f"- **{a['tipo']}** — {a['arquivo']}:{a['linha']}: {a['efeito']}")
        for linha in linhas_transversais_no_fluxo(cat, passos_fluxo, pasta):
            print(linha)
        print("\nO fluxo termina onde o grafo termina: consumidor de tópico em outro repo, reflexão, configuração e SQL não aparecem aqui.")
        return

    if args.impacto:
        cat = carregar_json(p_json)
        if not cat:
            sys.exit("sem catálogo — rode a extração primeiro")
        recarregar_curadas(cat, pasta)
        candidatos_alvo = resolver_entrada(cat, args.impacto)
        alvo = candidatos_alvo[0] if len(candidatos_alvo) == 1 else args.impacto
        res = impacto(cat, alvo, args.profundidade)
        print(f"# Impacto de `{alvo}` (profundidade {args.profundidade})")
        if not res:
            print("nenhum dependente encontrado no grafo — isso NÃO prova ausência; confira reflexão, configuração e consumidores fora deste repositório")
        # Separado por salto, como recomenda o RepoGraph: 1 salto é o contexto que
        # ajuda a editar; 2+ saltos colados como contexto pioraram o resultado lá.
        # Aqui o salto 2 continua listado inteiro, porque para risco ele conta.
        diretos = [(de, v) for de, v in res if v[1] <= 1]
        indiretos = [(de, v) for de, v in res if v[1] > 1]
        if diretos:
            print(f"\n## salto 1 — {len(diretos)} dependente(s) direto(s): é o contexto para editar")
        for de, (w, prof, tipo) in diretos:
            print(f"- {w:.2f} · {de}  ({tipo}, prof {prof})")
        if indiretos:
            print(f"\n## salto 2+ — {len(indiretos)} dependente(s) indireto(s): dimensionam o risco; "
                  "não os abra como contexto de edição, salvo se a mudança atravessar o salto 1")
        for de, (w, prof, tipo) in indiretos:
            print(f"- {w:.2f} · {de}  ({tipo}, prof {prof})")

        caminho_topologia = pasta / "topologia-repos.json"
        if caminho_topologia.exists():
            topologia = carregar_json(caminho_topologia)
            repo_local, obsolescencia = _repo_topologia_atual(topologia or {}, raiz, cat)
            if obsolescencia:
                print(f"\n[aviso] topologia federada obsoleta ou inválida ({obsolescencia}); arquivo ignorado")
            else:
                nome_repo = repo_local["nome"]
                http_federado = [a for a in topologia.get("http", [])
                                  if ((a.get("origem") or {}).get("repo") == nome_repo
                                      and (a.get("origem") or {}).get("simbolo") == alvo)
                                  or ((a.get("destino") or {}).get("repo") == nome_repo
                                      and (a.get("destino") or {}).get("simbolo") == alvo)]
                print("\n## HTTP federado dirigido envolvendo o alvo")
                if not http_federado:
                    print("- nenhum")
                for a in http_federado:
                    origem, destino, contrato = a["origem"], a["destino"], a["contrato"]
                    print(f"- `{origem['repo']}`:`{origem['simbolo']}` → "
                          f"`{destino['repo']}`:`{destino['simbolo']}` (`{contrato['chamada']}`)")

                mensageria = topologia.get("mensageria") or {}
                arestas_mensageria = [
                    aresta for aresta in mensageria.get("arestas_direcionadas", [])
                    if (
                        (aresta.get("origem") or {}).get("repo") == nome_repo
                        and (aresta.get("origem") or {}).get("simbolo") == alvo
                    ) or (
                        (aresta.get("destino") or {}).get("repo") == nome_repo
                        and (aresta.get("destino") or {}).get("simbolo") == alvo
                    )
                ]
                print("\n## Mensageria federada dirigida envolvendo o alvo")
                if not arestas_mensageria:
                    print("- nenhuma")
                for aresta in arestas_mensageria:
                    origem, destino = aresta["origem"], aresta["destino"]
                    print(
                        f"- `{aresta.get('identificador')}` · "
                        f"`{origem['repo']}`:`{origem['simbolo']}` → "
                        f"`{destino['repo']}`:`{destino['simbolo']}`"
                    )

                canais = [c for c in mensageria.get("canais", [])
                          if any(p.get("repo") == nome_repo and p.get("simbolo") == alvo
                                 for p in c.get("participantes", []))]
                print("\n## Canais de mensageria em que o alvo participa sem direção comprovada")
                if not canais:
                    print("- nenhum")
                for canal in canais:
                    outros = [f"{p.get('repo')}:{p.get('simbolo')}" for p in canal.get("participantes", [])
                              if not (p.get("repo") == nome_repo and p.get("simbolo") == alvo)]
                    print(f"- `{canal.get('identificador')}` · participantes relacionados: "
                          f"{', '.join(f'`{p}`' for p in outros) if outros else 'nenhum outro mapeado'} · **não prova direção**")
                print("Canais compartilhados comprovam participação, nunca direção; apenas arestas explícitas publica-em/consome-de aparecem como mensageria dirigida.")
        print("\nLimite: o grafo local e as relações federadas atuais afirmam somente dependências mapeadas; "
              "canais de mensageria sem aresta explícita não provam direção, e reflexão, configuração, SQL, "
              "sistemas externos ou repositórios ausentes podem não aparecer.")
        return

    # Padrões de fluxo aprovados pelo humano valem para esta extração inteira.
    PADROES_FLUXO[:] = carregar_padroes_fluxo(pasta)

    # Snapshot integral anterior: nenhuma função de geração escreve antes do plano final validado.
    nomes_estado = ("catalogo.json", "estado-docs.json", "anotacoes.md", "regras.md", "fluxos-e2e.md",
                    "mapa-semantico.jsonl", "decisoes-arquitetura.json", "topologia-repos.md",
                    "topologia-repos.json")
    anteriores_texto = {}
    existentes = {}
    for nome in nomes_estado:
        caminho = pasta / nome
        existentes[nome] = caminho.exists()
        anteriores_texto[nome] = caminho.read_text(encoding="utf-8") if caminho.exists() else ""
    try:
        antigo = json.loads(anteriores_texto["catalogo.json"]) if anteriores_texto["catalogo.json"] else None
        estado_antigo = json.loads(anteriores_texto["estado-docs.json"]) if anteriores_texto["estado-docs.json"] else {"anot": {}, "regras": {}, "fluxos": {}}
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"estado anterior inválido; nada foi escrito: {exc}") from exc

    nos, arestas, registros, hosts, armadilhas = [], [], [], [], []
    usos_diretos: dict = {}
    inventario, mapeaveis = inventariar_arquivos(raiz)
    total_inventario = len(inventario)
    fontes_mapeadas = sum(item["estado"] == "mapeado" for item in inventario)
    fontes_suspeitas = sum(item["estado"] == "suspeito" for item in inventario)
    total_mapeaveis = len(mapeaveis)
    _registrar_progresso(
        "extraindo simbolos por arquivo", 0, total_mapeaveis,
        f"inventario={total_inventario}", forcar=True,
    )
    faixas_por_arquivo: dict[str, tuple[int, int, int, int]] = {}
    for indice_fonte, (p, lang, src, rel, tree) in enumerate(mapeaveis, 1):
        if lang == "cs":
            inicio_nos, inicio_arestas = len(nos), len(arestas)
            extrair_cs(p, rel, src, nos, arestas, tree=tree)
            faixas_por_arquivo[rel] = (inicio_nos, len(nos), inicio_arestas, len(arestas))
            extrair_registros(rel, src, registros)
            extrair_usos_diretos(rel, src, usos_diretos)
            extrair_armadilhas(rel, src, armadilhas)
        elif lang == "py":
            extrair_python(p, rel, src, nos, arestas, tree=tree)
        else:
            extrair_ecmascript(p, rel, src, nos, arestas, lang, tree=tree)
        extrair_hosts(rel, src, hosts)
        _registrar_progresso(
            "extraindo simbolos por arquivo", indice_fonte, total_mapeaveis,
            f"nos={len(nos)} arestas={len(arestas)} atual={rel}",
        )
    _registrar_progresso(
        "consolidando declaracoes", total_mapeaveis, total_mapeaveis,
        f"nos={len(nos)} arestas={len(arestas)}", forcar=True,
    )
    desambiguar_tipos_entre_projetos(raiz, nos, arestas, faixas_por_arquivo)
    nos = consolidar_nos_cs(nos, raiz)
    nos = consolidar_nos_ecma(nos)
    condicionais = [n for n in nos if n.get("declaracao_condicional")]
    if condicionais:
        print(f"aviso: {len(condicionais)} declaração(ões) C# repetida(s) sob compilação condicional (#if, template, "
              f"plataforma); valeu a primeira de cada — ex.: {condicionais[0]['id']} ({condicionais[0]['arquivo']})")
    _registrar_progresso(
        "montando catalogo e grafo", detalhe=f"nos={len(nos)} arestas={len(arestas)}",
        forcar=True,
    )
    quando = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    cat = {"schema_version": 2, "quando": quando, "raiz": str(raiz), "arquivos": total_inventario,
           "fontes_mapeadas": fontes_mapeadas, "fontes_suspeitas": fontes_suspeitas,
           "inventario_arquivos": inventario,
           "metricas_ast_agregadas": _somar_metricas_ast([
               item["metricas_ast"] for item in inventario
               if item["estado"] in {"mapeado", "suspeito"}
           ]),
           "nos": nos, "arestas": arestas, "registros": registros, "hosts": hosts, "armadilhas": armadilhas,
           "usos_diretos": usos_diretos}
    cat["indices"], cat["dbsets"], cat["colecoes"] = catalogo_de_indices(raiz, mapeaveis, inventario)
    _registrar_progresso("casando chamadas HTTP com endpoints", forcar=True)
    cat["http_casadas"] = juntar_http(nos, arestas)

    # Despacho para interface (IRequest, IBaseRequest) ou classe base abstrata (IntegrationEvent) é
    # polimórfico: o alvo real só se sabe em tempo de execução. Silêncio vence ligação errada.
    tipos_cs = defaultdict(list)
    for n in nos:
        if n.get("tipo_declaracao_cs"):
            tipos_cs[nome_no_catalogo(n)].append(n)

    def polimorfico(alvo: str) -> bool:
        declarados = tipos_cs.get(alvo)
        if not declarados:
            return bool(re.match(r"I[A-Z]", alvo))
        return all(t.get("tipo_declaracao_cs") == "interface_declaration" or "abstract" in (t.get("modifiers") or [])
                   for t in declarados)

    arestas[:] = [a for a in arestas if not (a["tipo"] == "despacha" and polimorfico(a["para"]))]
    arestas += tratados_pela_cadeia_generica(nos, arestas)
    tratadores = defaultdict(list)
    for a in arestas:
        if a["tipo"] == "trata":
            tratadores[a["para"]].append((a["de"], a.get("origem")))
    for a in list(arestas):
        if a["tipo"] == "despacha":
            for handler, origem in tratadores.get(a["para"], []):
                casada = {"de": a["de"], "para": handler, "tipo": "trata-casada"}
                if a.get("origem") or origem:
                    casada["origem"] = a.get("origem") or origem
                arestas.append(casada)
    cat["arestas_curadas_suspeitas"] = aplicar_arestas_curadas(pasta, nos, arestas)

    _registrar_progresso(
        "calculando grau de entrada e transversais",
        detalhe=f"arestas={len(arestas)}", forcar=True,
    )
    grau = defaultdict(int)
    por_id = {n["id"]: n for n in nos}
    indice = defaultdict(list)
    for n in nos:
        for chave in chaves_no_catalogo(n):
            indice[chave].append(n["id"])
    for chave in indice:
        indice[chave] = sorted(set(indice[chave]))
    for a in arestas:
        if a["para"] in por_id:
            alvos = [a["para"]]
        else:
            alvos = indice.get(a["para"], []) or indice.get(a["para"].split(".")[-1], [])
        # `indice` já foi ordenado e deduplicado acima; refazer sorted(set(...))
        # por aresta custava O(bucket log bucket) em nomes curtos muito populares.
        for alvo in alvos[:3]:
            grau[alvo] += 1
    if grau:
        limiar = max(8, sorted(grau.values())[-max(1, len(grau) // 50)])
        for n in nos:
            n["grau_entrada"] = grau.get(n["id"], 0)
            if n["grau_entrada"] >= limiar and not n.get("transversal"):
                n["transversal"] = "hub"
    _registrar_progresso(
        "ligando registros de DI", detalhe=f"registros={len(registros)}", forcar=True,
    )
    ligar_registros(cat)
    _registrar_progresso("agregando metricas AST por ownership", forcar=True)
    agregar_metricas_ast_por_ownership(cat["nos"])
    _registrar_progresso("ordenando e deduplicando catalogo", forcar=True)
    ordenar_deduplicar_catalogo(cat)
    nos, arestas = cat["nos"], cat["arestas"]

    _registrar_progresso(
        "migrando identidade de documentos preservados",
        detalhe=f"nos_anteriores={len((antigo or {}).get('nos', []))}", forcar=True,
    )
    migrador = MigradorIdentidade(antigo, cat)
    estado_migrado = migrar_estado_docs(estado_antigo, migrador)
    anotacoes_txt = migrar_anotacoes(anteriores_texto["anotacoes.md"], estado_antigo, migrador)
    regras_txt = migrar_regras(anteriores_texto["regras.md"], estado_antigo, migrador)
    fluxos_migrados = migrar_fluxos(anteriores_texto["fluxos-e2e.md"], estado_antigo, migrador) \
        if anteriores_texto["fluxos-e2e.md"] else ""
    _registrar_progresso("migrando overlay semantico e decisoes", forcar=True)
    mapa_txt = migrar_mapa_semantico(anteriores_texto["mapa-semantico.jsonl"], migrador) \
        if existentes["mapa-semantico.jsonl"] else None
    arquivo_orfaos_txt = None
    if mapa_txt is not None:
        caminho_arquivo = pasta / ARQUIVO_ORFAOS
        anterior_arquivo = caminho_arquivo.read_text(encoding="utf-8") if caminho_arquivo.exists() else ""
        mapa_txt, arquivo_orfaos_txt, n_arquivados, n_restaurados = arquivar_orfaos(
            mapa_txt, anterior_arquivo, cat)
        _registrar_progresso(
            "arquivando overlay orfao",
            detalhe=f"arquivados={n_arquivados} restaurados={n_restaurados}", forcar=True)
    decisoes_txt = migrar_decisoes(anteriores_texto["decisoes-arquitetura.json"], migrador) \
        if existentes["decisoes-arquitetura.json"] else None

    _registrar_progresso("calculando deriva", forcar=True)
    anot = anotacoes_por_simbolo(anotacoes_txt, regras_txt)
    d = calcular_deriva(antigo, cat, anot, migrador)
    _registrar_progresso("semeando fluxos e estado documental", forcar=True)
    fluxos_txt, semeados = semear_fluxos(pasta, cat, anteriores_texto["topologia-repos.md"], fluxos_migrados)
    estado_migrado = sincronizar_textos_migrados_estado(estado_migrado, anot, regras_txt, fluxos_txt)
    estado_novo, susp = atualizar_estado(pasta, cat, anot, args.confirmar, estado_migrado, regras_txt, fluxos_txt)
    _registrar_progresso("montando pendentes e clones", forcar=True)
    pendentes_txt = render_pendentes(cat, anot, d, susp, pasta, quando, fluxos_txt)
    ordenar_deduplicar_catalogo(cat)
    nos, arestas = cat["nos"], cat["arestas"]

    geracao_anterior = (antigo or {}).get("geracao")
    geracao_atual = construir_geracao(cat, raiz)
    cat["geracao"] = geracao_atual
    arquivos_tocados, renames_arquivos = calcular_arquivos_tocados(
        antigo, cat, raiz, geracao_atual,
    )
    d["arquivos_tocados"] = arquivos_tocados
    d["renames_arquivos"] = renames_arquivos
    caminhos_tocados = sorted({
        item["caminho"] for item in arquivos_tocados if item.get("caminho")
    })
    ids_atuais = {no["id"] for no in cat["nos"]}
    simbolos_tocados = set(d["novos"]) | set(d["corpo_mudou"])
    simbolos_tocados.update(
        rename["para"] for rename in d["renames"] if rename.get("para") in ids_atuais
    )
    simbolos_tocados.update(
        no["id"] for no in cat["nos"]
        if no.get("arquivo") in caminhos_tocados
        or any(declaracao.get("arquivo") in caminhos_tocados
               for declaracao in no.get("declaracoes", []))
    )
    simbolos_tocados_atuais = sorted(simbolos_tocados & ids_atuais)
    nos_por_id = {no["id"]: no for no in cat["nos"]}
    arestas_locais_exatas = {
        (aresta.get("de"), aresta.get("para"), aresta.get("tipo"))
        for aresta in cat["arestas"]
    }
    dependentes_primeiro_nivel = []
    _registrar_progresso(
        "calculando dependentes de primeiro nivel", 0, len(simbolos_tocados_atuais),
        f"arestas={len(cat['arestas'])}", forcar=True,
    )
    # Índice reverso construído uma vez: antes cada símbolo tocado reconstruía
    # o índice completo de nós e arestas dentro de `impacto`.
    indice_reverso = indice_impacto(cat)
    for posicao_alvo, simbolo_alvo in enumerate(simbolos_tocados_atuais, 1):
        if posicao_alvo % 100 == 0 or posicao_alvo == len(simbolos_tocados_atuais):
            _registrar_progresso(
                "calculando dependentes de primeiro nivel",
                posicao_alvo, len(simbolos_tocados_atuais),
                f"pares={len(dependentes_primeiro_nivel)}",
            )
        alvo_no = nos_por_id[simbolo_alvo]
        for dependente, (peso, _profundidade, tipo) in impacto(
            cat, simbolo_alvo, 1, indice=indice_reverso,
        ):
            dependente_no = nos_por_id.get(dependente, {})
            direcao = (
                "origem-para-destino"
                if (dependente, simbolo_alvo, tipo) in arestas_locais_exatas
                else "nao-comprovada"
            )
            dependentes_primeiro_nivel.append({
                "simbolo_alvo": simbolo_alvo,
                "hash_alvo": alvo_no.get("hash"),
                "dependente": dependente,
                "hash_dependente": dependente_no.get("hash"),
                "origem": dependente,
                "direcao": direcao,
                "peso": peso,
                "tipo": tipo,
                "arquivo": dependente_no.get("arquivo"),
                "linha": dependente_no.get("linha"),
            })
    dependentes_primeiro_nivel.sort(
        key=lambda item: (item["simbolo_alvo"], -item["peso"], item["dependente"], item["tipo"]))
    deriva_json = {
        "schema_version": 2,
        "quando": quando,
        "geracao": {
            "anterior": geracao_anterior,
            "atual": geracao_atual,
        },
        "arquivos": {"tocados": caminhos_tocados},
        "simbolos": {"tocados": simbolos_tocados_atuais},
        "dependentes_primeiro_nivel": dependentes_primeiro_nivel,
        **d,
    }
    plano = {
        pasta / "deriva.md": render_deriva(d, quando, geracao_anterior, geracao_atual),
        pasta / "deriva.json": json.dumps(deriva_json, ensure_ascii=False, indent=1),
    }
    if not args.so_deriva:
        plano.update({
            p_json: json.dumps(cat, ensure_ascii=False, indent=1),
            pasta / "catalogo.md": render_md(cat, d, anot),
            pasta / "fluxos-e2e.md": fluxos_txt,
            pasta / "estado-docs.json": json.dumps(estado_novo, ensure_ascii=False, indent=1),
            pasta / "pendentes.md": pendentes_txt,
            pasta / "transversais.md": render_transversais(cat, anot, quando),
        })
        if existentes["anotacoes.md"]:
            plano[pasta / "anotacoes.md"] = anotacoes_txt
        if existentes["regras.md"]:
            plano[pasta / "regras.md"] = regras_txt
        if mapa_txt is not None:
            plano[pasta / "mapa-semantico.jsonl"] = mapa_txt
            if arquivo_orfaos_txt is not None:
                plano[pasta / ARQUIVO_ORFAOS] = arquivo_orfaos_txt
        if decisoes_txt is not None:
            plano[pasta / "decisoes-arquitetura.json"] = decisoes_txt
    _registrar_progresso(
        "serializando e publicando artefatos", detalhe=f"arquivos={len(plano)}",
        forcar=True,
    )
    validar_plano_publicacao(plano)
    publicar_lote_atomico(plano)
    _registrar_progresso("extracao concluida", forcar=True)

    print(f"{total_inventario} arquivos ({fontes_mapeadas} fontes mapeadas, {fontes_suspeitas} suspeitas) · {len(nos)} nós · {len(arestas)} arestas · "
          f"{cat['http_casadas']} casadas · deriva: {len(d['sumidos'])} sumidos, {len(d['novos'])} novos, "
          f"{len(d['corpo_mudou'])} alterados, {len(d['renames'])} renames, "
          f"{len(d['anotacoes_orfas'])} anotações órfãs, {len(d['anotacoes_suspeitas'])} suspeitas · "
          f"pendentes: {len([n for n in nos_de_negocio(cat) if n['id'] not in anot])} sem anotação, "
          f"suspeitos r{len(susp['regras'])}/a{len(susp['anot'])}/f{len(susp['fluxos'])}, fluxos semeados {semeados} (ver pendentes.md)")
    curadas_suspeitas = cat.get("arestas_curadas_suspeitas") or []
    if curadas_suspeitas:
        print(f"arestas curadas suspeitas: {len(curadas_suspeitas)} — o código de uma ponta mudou ou sumiu; "
              "reconfirme com `python .harness/curar_fluxo.py --listar-suspeitas`")


def main():
    for _fluxo in (sys.stdout, sys.stderr):
        try:
            _fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    argv = sys.argv[1:]
    comandos_sem_extracao = {"--federar", "--impacto", "--fluxo", "--saude", "--help", "-h"}
    if any(arg in comandos_sem_extracao or any(arg.startswith(opcao + "=")
                                               for opcao in comandos_sem_extracao)
           for arg in argv):
        return _main_impl()
    caminhos = argparse.ArgumentParser(add_help=False)
    caminhos.add_argument("--raiz", default=None)
    caminhos.add_argument("--harness-dir", default=None)
    conhecidos, _desconhecidos = caminhos.parse_known_args(argv)
    raiz = Path(conhecidos.raiz).resolve() if conhecidos.raiz else Path(__file__).resolve().parent.parent
    pasta = Path(conhecidos.harness_dir).resolve() if conhecidos.harness_dir else raiz / ".harness"
    # Extrair troca a geração do catálogo, e envelope de geração antiga é recusado
    # na aplicação: a leitura de modelo já paga se perde. O planner já recusava;
    # o extrator rodado sozinho escapava. --so-deriva não toca o catálogo, e
    # --podar-arquivo/--confirmar não extraem, então não são travados.
    sem_troca_de_geracao = {"--so-deriva", "--podar-arquivo", "--confirmar"}
    if not any(arg.split("=")[0] in sem_troca_de_geracao for arg in argv) \
            and "--ignorar-envelopes-pendentes" not in argv:
        # Vazio é rastro de partição abortada antes do primeiro byte: nada a proteger.
        pendentes = sorted(p for p in pasta.glob("eventos-*.jsonl")
                           if p.stat().st_size > 0 and p.read_text(encoding="utf-8-sig", errors="replace").strip())
        if pendentes:
            print(
                f"erro: {len(pendentes)} envelope(s) pendente(s): "
                + ", ".join(p.name for p in pendentes[:5]) + (" …" if len(pendentes) > 5 else "")
                + ". Extrair agora mudaria a geração do catálogo e jogaria fora essa leitura. "
                "Aplique cada um com `planejar_mapeamento.py --aplicar-eventos`; só se for lixo "
                "de onda abortada, rode de novo com --ignorar-envelopes-pendentes",
                file=sys.stderr,
            )
            sys.exit(2)
    with BloqueioExclusivoExtracao(pasta):
        return _main_impl()


if __name__ == "__main__":
    main()
