#!/usr/bin/env python3
"""Fragilidades fora do C#: TypeScript e JavaScript (Node, Angular, React, Vue, jQuery), páginas e templates.

Mesma régua do C#: cada chamada perigosa tem uma origem mínima. Valor fixo não é achado; entrada do usuário é `provado`;
parâmetro, banco ou outro serviço é `candidato`, para a leitura confirmar. Python e SQL ficam em `fragilidades_py.py`.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from pathlib import PurePosixPath
from typing import NamedTuple

import estrutura_codigo
import lista_fechada
from fragilidades import (CANDIDATO, CONFIG, DESCONHECIDA, ENTRADA, FIXO, GUARDADO, NOME_ORIGEM, PARAMETRO, PROVADO, Achado, de_teste, mascarar,
                          prazo_longo)
from fragilidades_config import e_marcador
from fragilidades_cs import (RE_CONFERE_ACESSO, RE_COOKIE_DE_SESSAO, RE_FALA_DE_CREDENCIAL, RE_LISTA_FECHADA, RE_NOME_SENSIVEL, RE_PARA_SEGREDO, RE_PARA_SENHA, RE_DURA_MAIS, RE_REPETICAO_ANINHADA, RE_SO_CONFERE)
from portas_cs import ANONIMO, ANONIMO_DECLARADO, PROTEGIDO, Porta, conferir_aviso
from regras_codigo import RE_PARECE_SQL

FUNCOES = {"function_declaration", "function_expression", "arrow_function", "method_definition", "generator_function_declaration", "generator_function"}
RE_ENTRADA_DO_SERVIDOR = re.compile(
    r"^(?:this\.)?(?:\w*[rR]eq(?:uest)?|ctx(?:\.req(?:uest)?)?|context\.req(?:uest)?|c\.req|event)\."
    r"(?:body|query|params?|headers?|cookies|signedCookies|payload|rawBody|url|originalUrl|files?|hostname|queryStringParameters|"
    r"multiValueQueryStringParameters|pathParameters|nextUrl|get\(|json\(|text\(|formData\()")
RE_ENTRADA_DO_NAVEGADOR = re.compile(
    r"^(?:(?:window|document|self|globalThis|this\.(?:window|document))\.)*location(?:\.(?:search|hash|href|pathname))?\b(?!\.(?:reload|assign|replace|origin|host))|"
    r"^(?:window\.)?document\.(?:URL|documentURI|referrer)\b|^window\.name$|(?:^|\.)(?:queryParams|queryParamMap|paramMap|fragment)\b|"
    r"snapshot\.(?:params|url)\b|^(?:this\.)?\$?route\.(?:query|params|hash)\b")
RE_CONFIG_TS = re.compile(r"^(?:process\.env|import\.meta\.env|(?:this\.)?_?(?:environment|config(?:uration|Service)?|settings|options?|opts|constants?)\b)", re.I)
RE_IDENTIDADE = re.compile(r"^(?:req|request|ctx|c)\.(?:user|auth|session|state\.user|get\(['\"]user)")
RE_SERVIDOR = re.compile(
    r"""['"](?:node:)?(?:fs(?:/promises)?|child_process|https?|net|vm|express|koa|fastify|hono|restify|@hapi/hapi|aws-lambda|nodemailer|next/server|@nestjs/[\w-]+|mongoose|sequelize|typeorm|knex|pg|mysql2?|mssql)['"]|"""
    r"\b(?:req|request|ctx)\.(?:body|query|params)\b|\bexports\.handler\b|\bexport\s+(?:const|async\s+function)\s+handler\b")
NEUTROS = re.compile(
    r"(?:^|\.)(?:encodeURIComponent|encodeURI|escape\w*|sanitize\w*|sanitizar\w*|DOMPurify\.sanitize|purify\w*|htmlEncode|encodeHTML|parseInt|parseFloat|Number|Boolean|BigInt|basename|extname|isNaN|"
    r"indexOf|includes|startsWith|endsWith|test|charCodeAt|getTime|toFixed|hash|digest|uuidv4|randomUUID)$|^(?:this\.)?(?:translate|translateService|i18n|\$?t)(?:\.(?:instant|get|stream|t))?$")
LEITURA = re.compile(r"(?:^|\.)(?:find\w*|query|get\w*|fetch\w*|load\w*|select\w*|read\w*|aggregate|execute|obter\w*|buscar\w*|consultar\w*|listar\w*|json|text|getItem)$")
COM_RETORNO_DO_RECEPTOR = {"subscribe", "then", "map", "tap", "forEach", "filter", "switchMap", "mergeMap", "concatMap", "flatMap", "find", "some", "every", "reduce", "catch", "pipe"}
DECORADOR_DE_ENTRADA = re.compile(r"^@(?:Body|Query|Param|Headers|Req|Request|UploadedFile|UploadedFiles|RawBody|Cookies|HostParam|Args)\b")
TRANSFORMA_TEXTO = {"replace", "replaceAll", "concat", "join", "trim", "trimStart", "trimEnd", "slice", "substring", "substr", "split", "toLowerCase", "toUpperCase", "padStart", "padEnd", "normalize",
                    "toString", "repeat", "at", "shift", "pop"}
RE_PROTEGE = re.compile(r"(?i)auth(?!ors?(?:\b|_|id\b|name))|jwt|isloggedin|requirelogin|protect|guard|verif(?:y|ica)|permiss(?!ionspolicy)|roles?\b|\bacl\b|signedin|logado|autentic|autoriz|credential|apikey|api_key|hmac|"
                        r"signature|deny")
RE_PROTEGE_TUDO = re.compile(  # app.use(x) sem caminho: aqui o nome precisa dizer que barra, não só citar login
    r"(?i)\b(?:is|require[sd]?|ensure|check|verify|validate|with|enforce)_?(?:auth(?:enticated|entication|orized|orization)?|jwt|token|login|loggedin|session|api_?key)\b|\bauthenticate\b|\bauthorize\b|"
    r"\b(?:auth|jwt|token|login)_?(?:guard|middleware|required|handler|check)\b|\b(?:express-?)?jwt\(|\bauth\(|\.protect\(|\bdenyAll\b|\b(?:autenticar?|autorizar?|"
    r"(?:verificar?|validar?|exigir?|exige|requer|checar?|conferir?|confere)_?(?:token|login|sess[aã]o|jwt|autentica(?:cao|ção|do)|acesso|usu[aá]rio(?:logado)?))\b")
RE_SO_PREPARA = re.compile(r"(?i)\.initialize\(|helmet|policy|cookie-?parser|\bsession\(|\bcors\b|logger|morgan")
RE_DENTRO_DO_ZIP = re.compile(r"(?i)(?:^|\.)\w*(?:entry|header)\.(?:path|fileName|entryName|name)$")


class FonteTs:
    """Um arquivo TypeScript ou JavaScript lido uma vez: nós por tipo, valores por escopo e a origem de cada expressão."""

    def __init__(self, caminho: str, texto: str, linha_base: int = 0):
        self.caminho, self.linha_base = caminho, linha_base
        self.src = texto.encode("utf-8", "replace")
        self.raiz = estrutura_codigo._parser("ts" if caminho.endswith((".ts", ".mts", ".cts")) else "tsx").parse(self.src).root_node
        self.nos: dict[str, list] = defaultdict(list)
        self.locais: dict[int, dict[str, list]] = defaultdict(lambda: defaultdict(list))
        self.campos: dict[str, list] = defaultdict(list)  # this.x = v
        self.servidor = bool(RE_SERVIDOR.search(texto))
        self.descompacta = bool(re.search(r"""['"](?:unzipper|adm-zip|yauzl|node-stream-zip|tar(?:-stream|-fs)?|decompress|jszip)['"]""", texto))
        self.texto, self.folga = texto, False
        self.conferencia = lista_fechada.EmTs(self)
        self._pares: dict[int, dict[str, object]] = {}
        pilha = [self.raiz]
        while pilha:
            no = pilha.pop()
            self.nos[no.type].append(no)
            pilha.extend(reversed(no.children))
        self._indexar()

    def t(self, no) -> str:
        return self.src[no.start_byte:no.end_byte].decode("utf-8", "replace") if no is not None else ""

    def linha(self, no) -> int:
        return no.start_point[0] + 1 + self.linha_base

    def sem_comentarios(self) -> str:
        """O código com o comentário trocado por espaço, na mesma linha de antes."""
        partes, fim = [], 0
        for c in sorted(self.nos["comment"], key=lambda c: c.start_byte):
            partes += [self.src[fim:c.start_byte], re.sub(rb"[^\n]", b" ", self.src[c.start_byte:c.end_byte])]
            fim = c.end_byte
        return b"".join([*partes, self.src[fim:]]).decode("utf-8", "replace")

    def funcao(self, no):
        atual = no.parent
        while atual is not None and atual.type not in FUNCOES:
            atual = atual.parent
        return atual

    def _nomes(self, padrao) -> list[str]:
        """Nomes que um padrão declara: `x`, `{ a, b: c }`, `[d]`, `x = 1`."""
        if padrao is None:
            return []
        if padrao.type in ("identifier", "shorthand_property_identifier_pattern"):
            return [self.t(padrao)]
        if padrao.type == "pair_pattern":
            return self._nomes(padrao.child_by_field_name("value"))
        if padrao.type in ("assignment_pattern", "object_assignment_pattern"):
            return self._nomes(padrao.child_by_field_name("left") or padrao.named_children[0])
        return [n for c in padrao.named_children for n in self._nomes(c)] if padrao.type in ("object_pattern", "array_pattern", "rest_pattern") else []

    def _indexar(self) -> None:
        for no in self.nos["variable_declarator"]:
            self._guardar(no, no.child_by_field_name("name"), no.child_by_field_name("value"))
        for no in self.nos["assignment_expression"] + self.nos["augmented_assignment_expression"]:
            esquerda, direita = no.child_by_field_name("left"), no.child_by_field_name("right")
            if esquerda.type == "member_expression" and self.t(esquerda).startswith("this."):
                self.campos[self.t(esquerda)[5:]].append(direita)
            else:
                self._guardar(no, esquerda, direita)
        for no in self.nos["for_in_statement"]:
            self._guardar(no, no.child_by_field_name("left"), no.child_by_field_name("right"))
        for no in self.nos["public_field_definition"]:
            if no.child_by_field_name("value") is not None:
                self.campos[self.t(no.child_by_field_name("name"))].append(no.child_by_field_name("value"))

    def _guardar(self, no, padrao, valor) -> None:
        funcao = self.funcao(no)
        for nome in self._nomes(padrao) if valor is not None else ():
            self.locais[funcao.id if funcao is not None else 0][nome].append(valor)

    def nome_da_chamada(self, no) -> str:
        """`this.http.get` de `this.http?.get<X>(…)`, sem espaço, `?.` nem `!`."""
        funcao = no.child_by_field_name("function") or no.child_by_field_name("constructor")
        return re.sub(r"\s+|\?(?=\.)|!(?=\.)", "", self.t(funcao))[-160:] if funcao is not None else ""

    def argumentos(self, no) -> list:
        lista = no.child_by_field_name("arguments")
        return [a for a in lista.named_children if a.type != "comment"] if lista is not None and lista.type == "arguments" else []

    def pares(self, objeto) -> dict[str, object]:
        if objeto is None or objeto.type != "object":
            return {}
        if objeto.id not in self._pares:  # cada par pergunta pelos irmãos: numa tradução de 5 mil chaves, refazer custaria 25 milhões de leituras
            pares = {self.t(p.child_by_field_name("key")).strip("'\""): p.child_by_field_name("value") for p in objeto.named_children if p.type == "pair"}
            self._pares[objeto.id] = pares | {self.t(p): p for p in objeto.named_children if p.type == "shorthand_property_identifier"}
        return self._pares[objeto.id]

    def texto_fixo(self, no) -> str | None:
        if no is None or no.type not in ("string", "template_string", "number", "true", "false", "null", "undefined"):
            return None
        return None if any(c.type == "template_substitution" for c in no.children) else self.t(no).strip("'\"`")

    def parametros(self, funcao) -> list[tuple[list[str], str, str]]:
        """[(nomes, tipo, decorador)] de cada parâmetro."""
        lista = funcao.child_by_field_name("parameters")
        if lista is None:
            sozinho = funcao.child_by_field_name("parameter")
            return [([self.t(sozinho)], "", "")] if sozinho is not None else []
        saida = []
        for p in lista.named_children:
            decorador = next((self.t(c) for c in p.children if c.type == "decorator"), "")
            saida.append((self._nomes(p.child_by_field_name("pattern") or p), self.t(p.child_by_field_name("type")), decorador))
        return saida

    def _do_parametro(self, funcao, nome: str, prof: int, vistos: frozenset) -> int | None:
        parametros = self.parametros(funcao)
        posicao = next((i for i, (nomes, _, _) in enumerate(parametros) if nome in nomes), None)
        if posicao is None:
            return None
        nomes, tipo, decorador = parametros[posicao]
        if DECORADOR_DE_ENTRADA.match(decorador):
            return ENTRADA
        responde = any(set(n) & {"res", "response", "reply"} for n, _, _ in parametros)
        if len(nomes) and nome in ("body", "query", "params", "headers", "cookies") and nome not in ("req", "request") and (responde or "Request" in tipo) and posicao == 0:
            return ENTRADA
        chamada = funcao.parent.parent if funcao.parent is not None and funcao.parent.type == "arguments" else None
        if chamada is not None and chamada.type == "call_expression" and posicao == 0:
            alvo = chamada.child_by_field_name("function")
            if alvo is not None and alvo.type == "member_expression" and self.t(alvo.child_by_field_name("property")) in COM_RETORNO_DO_RECEPTOR:
                return self.origem(alvo.child_by_field_name("object"), prof + 1, vistos)
        if chamada is not None and posicao == 1 and re.search(r"\.(?:map|filter|forEach|flatMap|some|every|find)$", self.nome_da_chamada(chamada)):
            return FIXO  # `ids.map((_, i) => …)`: o segundo é o índice
        return PARAMETRO

    def _do_nome(self, no, nome: str, prof: int, vistos: frozenset) -> int:
        if nome in vistos:
            return FIXO
        vistos, atual = vistos | {nome}, no
        while True:
            atual = self.funcao(atual)
            valores = self.locais.get(atual.id if atual is not None else 0, {}).get(nome)
            if valores:
                parametro = self._do_parametro(atual, nome, prof, vistos) if atual is not None else None
                return max([self.origem(v, prof + 1, vistos) for v in valores[:6]] + ([parametro] if parametro is not None else []))
            if atual is None:
                return CONFIG if nome.isupper() else DESCONHECIDA
            parametro = self._do_parametro(atual, nome, prof, vistos)
            if parametro is not None:
                return parametro

    def origem(self, no, prof: int = 0, vistos: frozenset = frozenset()) -> int:
        """De onde vem o valor da expressão, de FIXO a ENTRADA."""
        return self._conferido(no, self._de_onde(no, prof, vistos), self.folga)

    def _conferido(self, no, resultado: int, folga: bool) -> int:
        """A origem depois da conferência: item de lista fechada é texto do projeto; predicado de outro arquivo deixa dúvida."""
        if no is None or resultado <= CONFIG or no.type not in ("identifier", "member_expression", "subscript_expression"):
            return resultado
        return (resultado, min(resultado, PARAMETRO), FIXO)[self.conferencia.nivel(no, self.conferencia.texto(no), folga)]

    def _de_onde(self, no, prof: int, vistos: frozenset) -> int:
        if no is None or prof > 9:
            return DESCONHECIDA
        tipo = no.type
        if tipo in ("string", "number", "true", "false", "null", "undefined", "regex", "arrow_function", "function_expression", "class"):
            return FIXO
        if tipo == "template_string":
            return max((self.origem(c.named_children[0], prof + 1, vistos) for c in no.children if c.type == "template_substitution" and c.named_children), default=FIXO)
        if tipo == "binary_expression":
            if self.t(no.child_by_field_name("operator")) not in ("+", "||", "??", "&&"):
                return FIXO
            return max(self.origem(no.child_by_field_name("left"), prof + 1, vistos), self.origem(no.child_by_field_name("right"), prof + 1, vistos))
        if tipo in ("parenthesized_expression", "await_expression", "non_null_expression", "as_expression", "satisfies_expression", "spread_element", "yield_expression"):
            return self.origem(no.named_children[0], prof + 1, vistos) if no.named_children else DESCONHECIDA
        if tipo == "type_assertion":
            return self.origem(no.named_children[-1], prof + 1, vistos)
        if tipo == "ternary_expression":
            return max(self.origem(no.child_by_field_name("consequence"), prof + 1, vistos), self.origem(no.child_by_field_name("alternative"), prof + 1, vistos))
        if tipo in ("object", "array"):
            return max((self.origem(c.child_by_field_name("value") if c.type == "pair" else c, prof + 1, vistos) for c in no.named_children if c.type != "comment"), default=FIXO)
        if tipo in ("identifier", "shorthand_property_identifier"):
            return self._do_nome(no, self.t(no), prof, vistos)
        if tipo == "new_expression":
            return max((self.origem(a, prof + 1, vistos) for a in self.argumentos(no)), default=FIXO)
        texto = re.sub(r"\s+|\?(?=\.)|!(?=\.)", "", self.t(no))
        if RE_IDENTIDADE.match(texto):
            return CONFIG
        if RE_ENTRADA_DO_SERVIDOR.match(texto) or RE_ENTRADA_DO_NAVEGADOR.search(texto) and tipo != "call_expression" or self.descompacta and RE_DENTRO_DO_ZIP.search(texto):
            return ENTRADA
        if tipo == "call_expression":
            return self._da_chamada(no, prof, vistos)
        if RE_CONFIG_TS.match(texto):
            return CONFIG
        if tipo == "subscript_expression":
            return self.origem(no.child_by_field_name("object"), prof + 1, vistos)
        if tipo == "member_expression":
            objeto, nome = no.child_by_field_name("object"), self.t(no.child_by_field_name("property"))
            if nome in ("length", "size", "type", "status", "statusCode"):
                return FIXO
            if objeto.type == "this":
                valores = self.campos.get(nome)
                return max(self.origem(v, prof + 1, vistos | {f"this.{nome}"}) for v in valores[:6]) if valores and f"this.{nome}" not in vistos else DESCONHECIDA
            return self.origem(objeto, prof + 1, vistos)
        return DESCONHECIDA

    def _da_chamada(self, no, prof: int, vistos: frozenset) -> int:
        nome = self.nome_da_chamada(no)
        if NEUTROS.search(nome):
            return FIXO
        funcao, argumentos = no.child_by_field_name("function"), self.argumentos(no)
        simples = nome.rsplit(".", 1)[-1]
        if re.search(r"(?:^|\.)readFile(?:Sync)?$", nome):
            caminho = self.origem(argumentos[0], prof + 1, vistos) if argumentos else DESCONHECIDA
            return FIXO if caminho <= CONFIG else caminho
        if self.conferencia.filtra(no, self.folga):
            return FIXO
        if simples in ("map", "flatMap") and argumentos and argumentos[0].type == "arrow_function" and \
                (corpo := argumentos[0].child_by_field_name("body")) is not None and corpo.type != "statement_block":
            return self.origem(corpo, prof + 1, vistos)  # ids.map((_, i) => `$${i + 1}`): vale o que a projeção escreve
        do_objeto = funcao is not None and funcao.type == "member_expression"
        receptor = self.origem(funcao.child_by_field_name("object"), prof + 1, vistos) if do_objeto else DESCONHECIDA
        dos_argumentos = max((self.origem(a, prof + 1, vistos) for a in argumentos if a.type not in FUNCOES), default=FIXO)
        if re.fullmatch(r"(?:String|JSON|path|Buffer|Object|Array|decodeURIComponent|unescape|atob|btoa|_|lodash|qs|querystring|util|url|URL)(?:\.\w+)*", nome):
            return dos_argumentos  # sem parêntese no nome: em `String(req.query.x).split(",")` o valor está no receptor
        if simples in TRANSFORMA_TEXTO:
            return max(receptor, dos_argumentos)
        if simples == "format" and argumentos and "%I" in self.t(argumentos[0]) and not re.search(r"%(?:\d+\$)?s", self.t(argumentos[0])):
            return FIXO  # pg-format: %I põe o nome entre aspas e %L escapa o valor; só o %s entra cru
        if simples == "get" and do_objeto and receptor <= CONFIG:
            return receptor  # MAPA.get(chave): vale o que o mapa guarda
        if receptor >= PARAMETRO:
            return receptor  # params.get('x')
        if LEITURA.search(nome) and (simples not in ("get", "text", "json") or receptor == DESCONHECIDA) or dos_argumentos >= PARAMETRO:
            return GUARDADO  # leitura, ou função do projeto que recebeu o valor e pode ter conferido
        return max(receptor, dos_argumentos if do_objeto else DESCONHECIDA)

    def inicio(self, no, prof: int = 0) -> int:
        """Origem do começo do texto: em `${base}/x/${id}` quem escolhe o servidor é `base`."""
        return self._conferido(no, self._comeco(no, prof), True)

    def _comeco(self, no, prof: int) -> int:
        if no is None or prof > 6:
            return DESCONHECIDA
        if no.type == "template_string":
            for c in no.named_children:
                if c.type == "string_fragment" and self.t(c).strip():
                    return FIXO
                if c.type == "template_substitution" and c.named_children:
                    return self.inicio(c.named_children[0], prof + 1)
            return FIXO
        if no.type == "binary_expression" and self.t(no.child_by_field_name("operator")) == "+":
            return self.inicio(no.child_by_field_name("left"), prof + 1)
        if no.type == "object":  # axios({ url }) e request({ uri })
            pares = self.pares(no)
            return self.inicio(pares.get("url") or pares.get("uri") or pares.get("baseURL"), prof + 1)
        if no.type == "identifier":
            funcao = self.funcao(no)
            valores = self.locais.get(funcao.id if funcao is not None else 0, {}).get(self.t(no))
            if valores and not any(v.type == "identifier" and self.t(v) == self.t(no) for v in valores):
                return max(self.inicio(v, prof + 1) for v in valores[:5])
        return self.origem(no)

    def montado(self, no, prof: int = 0) -> bool:
        """O texto junta pedaços, direto ou pela variável local."""
        if no is None or prof > 3:
            return False
        if no.type == "template_string":
            return any(c.type == "template_substitution" for c in no.children)
        if no.type == "binary_expression":
            return self.t(no.child_by_field_name("operator")) == "+" and (no.child_by_field_name("left").type != "number")
        if no.type in ("parenthesized_expression", "as_expression", "await_expression", "non_null_expression"):
            return self.montado(no.named_children[0], prof + 1)
        if no.type == "identifier":
            funcao = self.funcao(no)
            return any(self.montado(v, prof + 1) for v in self.locais.get(funcao.id if funcao is not None else 0, {}).get(self.t(no), [])[:5])
        return no.type == "call_expression" and self.nome_da_chamada(no).endswith((".concat", ".join", "util.format"))

    def texto_montado(self, no, prof: int = 0) -> str:
        """O texto da expressão e, se for variável, o do que foi posto nela: para reconhecer SQL e HTML."""
        if no.type == "identifier" and prof < 3:
            funcao = self.funcao(no)
            return " ".join(self.texto_montado(v, prof + 1) for v in self.locais.get(funcao.id if funcao is not None else 0, {}).get(self.t(no), [])[:5])
        return self.t(no)

    def contexto(self, no) -> str:
        """Texto da função de fora que contém o nó: onde uma guarda apareceria."""
        funcao, atual = None, self.funcao(no)
        while atual is not None:
            funcao, atual = atual, self.funcao(atual)
        return self.t(funcao) if funcao is not None else self.texto

    def nomes_ao_redor(self, no) -> str:
        partes, atual = [], no
        while atual is not None:
            campo = {"variable_declarator": "name", "function_declaration": "name", "method_definition": "name", "public_field_definition": "name", "class_declaration": "name",
                     "assignment_expression": "left", "pair": "key"}.get(atual.type)
            if campo:
                partes.append(self.t(atual.child_by_field_name(campo)))
            atual = atual.parent
        return " ".join(partes)

    def achado(self, regra: str, no, detalhe: str, origem: int = -1, certeza: str | None = None, gravidade: str = "", trecho: str | None = None) -> Achado:
        return Achado(regra, self.caminho, self.linha(no), trecho or self.t(no), detalhe, certeza or (PROVADO if origem in (-1, ENTRADA) else CANDIDATO), gravidade, origem,
                      funcao=self.nome_da_funcao(no))

    def nome_da_funcao(self, no) -> str:
        """A função com nome mais externa que contém o trecho: `exports.enviar = () => (req, res) => …` é `enviar`."""
        nome, atual = "", no.parent
        while atual is not None:
            if atual.type in ("function_declaration", "method_definition", "generator_function_declaration"):
                nome = self.t(atual.child_by_field_name("name")) or nome
            elif atual.type == "variable_declarator" and self.t(atual.child_by_field_name("name")).isidentifier() and \
                    atual.child_by_field_name("value") is not None and atual.child_by_field_name("value").type in FUNCOES:
                nome = self.t(atual.child_by_field_name("name"))
            elif atual.type == "assignment_expression" and self.t(atual.child_by_field_name("left")).startswith(("exports.", "module.exports.")):
                nome = self.t(atual.child_by_field_name("left")).split(".")[-1]
            atual = atual.parent
        return nome


# ---------------------------------------------------------------- chamadas que executam, abrem ou mostram o que recebem
class Ponto(NamedTuple):
    chamada: re.Pattern
    argumento: int
    regra: str
    frase: str
    minima: int
    servidor: bool = True   # só existe em código que roda no servidor
    pelo_inicio: bool = False
    guarda: str = ""        # texto na função que mostra a conferência
    media_ate: int = PARAMETRO  # até esta origem a gravidade é média


def _p(padrao: str, *resto, **extra) -> Ponto:
    return Ponto(re.compile(padrao), *resto, **extra)


_MOTORES = r"(?:[hH]andlebars|hbs|[hH]ogan|swig|dust|doT|dot|[eE]ta|ejs|pug|jade|nunjucks|njk|[tT]wig|[vV]elocity|[mM]ustache|liquid|marko|edge|[sS]quirrelly|[sS]qrl|artTemplate|\w*[tT]emplateEngine)"
PONTOS = (
    _p(rf"(?:^|\.){_MOTORES}(?:Env|Engine|\.default)?\.(?:compile|template|renderString|renderStringAsync|precompile|parseAndRender(?:Sync)?|parse|fromString|compileClient|renderInline)$", 0,
       "template-de-entrada", "O motor de template compila texto vindo de", GUARDADO, media_ate=FIXO),
    _p(r"(?:^|\.)(?:ejs|pug|jade|[eE]ta|[mM]ustache|[vV]elocity|[hH]ogan|[sS]quirrelly|[sS]qrl|[tT]wig)\.render$", 0, "template-de-entrada", "O motor de template compila texto vindo de", GUARDADO,
       media_ate=FIXO),
    _p(r"^(?:env|environment|\w*[nN]unjucks\w*)\.renderString$", 0, "template-de-entrada", "O Nunjucks compila texto vindo de", GUARDADO, media_ate=FIXO),
    _p(r"^(?:_|lodash|underscore)\.template$|^lodashTemplate$", 0, "template-de-entrada", "O `template` do lodash gera JavaScript com texto vindo de", GUARDADO, media_ate=FIXO),
    _p(r"^mjml(?:2html|2Html)?$", 0, "template-de-entrada", "O MJML aceita `mj-include`, que lê arquivo do servidor; o texto vem de", GUARDADO),
    _p(r"^(?:(?:window|globalThis|global)\.)?eval$|^(?:safeEval|notevil|execScript)$", 0, "codigo-dinamico", "`eval` executa texto vindo de", DESCONHECIDA, servidor=False),
    _p(r"^vm2?\.(?:runInNewContext|runInContext|runInThisContext|compileFunction)$", 0, "codigo-dinamico", "`vm` não isola: o código roda com o processo. O texto vem de", GUARDADO),
    _p(r"(?:^|\.)(?:nodeSerialize|serialize|serializer)\.unserialize$|^unserialize$", 0, "desserializacao-insegura", "`unserialize` executa função escondida no texto. Ele vem de", GUARDADO),
    _p(r"^(?:child_process|cp|childProcess|shell|shelljs)\.(?:exec|execSync)$|^(?:execSync|execAsync|execPromise|execaCommand|execaCommandSync)$|^execa\.command(?:Sync)?$", 0, "comando-do-sistema",
       "O shell recebe comando com valor de", DESCONHECIDA),
    _p(r"(?:^|\.)insertAdjacentHTML$", 1, "html-sem-escape", "HTML da página recebe texto de", GUARDADO, servidor=False),
    _p(r"^(?:window\.)?document\.write(?:ln)?$|\.createContextualFragment$", 0, "html-sem-escape", "HTML da página recebe texto de", GUARDADO, servidor=False),
    _p(r"^(?:\$|jQuery)\(.*\)(?:\.\w+\([^)]*\))*\.html$", 0, "html-sem-escape", "`.html()` do jQuery recebe", PARAMETRO, servidor=False),
    _p(r"(?:^|\.)bypassSecurityTrust(?:Html|Script|Style|Url|ResourceUrl)$", 0, "html-sem-escape", "O sanitizador do Angular foi desligado para", CONFIG, servidor=False),
    _p(r"^(?:fs|fsp|fse|fsExtra|fsPromises|promises|fs\.promises)\.(?:readFile|createReadStream|writeFile|createWriteStream|appendFile|unlink|rm|rmdir|rename|copyFile|cp|readdir|stat|access|open|"
       r"mkdir|outputFile|remove|move|copy)(?:Sync)?$", 0, "caminho-de-entrada", "O caminho do arquivo vem de", ENTRADA,
       guarda=r"startsWith\(|includes\(\s*['\"]\.\.|\.basename\(|path\.relative\("),
    _p(r"(?:^|\.)(?:res|response|reply)(?:\.\w+\([^)]*\))*\.(?:sendFile|sendfile|download)$", 0, "caminho-de-entrada", "O arquivo enviado é escolhido por", PARAMETRO,
       guarda=r"startsWith\(|includes\(\s*['\"](?:\.\.|/)|\.basename\(|root\s*:"),
    _p(r"^(?:res|response|reply)(?:\.\w+\([^)]*\))*\.render$", 0, "caminho-de-entrada", "O nome da página renderizada vem de", ENTRADA),
    _p(r"^(?:axios|got|fetch|nodeFetch|node_fetch|request|needle|superagent|https?|undici|ky|(?:this\.)?\w*[hH]ttp(?:Service|Client)?)(?:\.(?:get|post|put|delete|patch|head|request|stream|fetch|all))?$", 0,
       "requisicao-para-url-de-entrada", "O endereço chamado pelo servidor começa por", PARAMETRO, pelo_inicio=True,
       guarda=r"\.(?:hostname|host|origin)\b[^;\n]{0,60}(?:===?|includes|endsWith|has\()|(?:includes|has|test)\([^;\n]{0,60}\.(?:hostname|host|origin)\b"),
    _p(r"(?:^|\.)page\.goto$", 0, "requisicao-para-url-de-entrada", "O navegador do servidor abre endereço que começa por", PARAMETRO, pelo_inicio=True),
    _p(r"(?:^|\.)page\.setContent$|^(?:pdf|htmlPdf|html_pdf|wkhtmltopdf)(?:\.create|\.generatePdf)?$|(?:^|\.)generatePdf$", 0, "html-para-documento", "O gerador de documento abre HTML vindo de", GUARDADO),
    _p(r"(?:^|\.)(?:res|response|reply|ctx)(?:\.\w+\([^)]*\))*\.redirect$", -1, "redirecionamento-aberto", "O destino do redirecionamento vem de", PARAMETRO, pelo_inicio=True,
       guarda=r"startsWith\(\s*['\"]/|\.(?:hostname|host|origin)\b[^;\n]{0,60}(?:===?|includes)|isSafe|isLocal|allowlist|whitelist"),
    _p(r"^(?:(?:window|document|self|top|parent)\.)*location\.(?:assign|replace)$|^window\.open$", 0, "redirecionamento-aberto", "A página navega para endereço que vem de", ENTRADA, servidor=False,
       pelo_inicio=True, guarda=r"startsWith\(\s*['\"]/|\.(?:hostname|host|origin)\b[^;\n]{0,60}(?:===?|includes)"),
)
METODOS_SQL = re.compile(r"\.(?:query|execute|raw|unsafe|\$queryRawUnsafe|\$executeRawUnsafe|exec|run|all|each|prepare|whereRaw|orderByRaw|havingRaw|selectRaw|joinRaw|fromRaw|groupByRaw|literal|"
                         r"batch|createQueryRunner|manyOrNone|oneOrNone|any|none|one|many)$")


def _pontos(f: FonteTs):
    for no in f.nos["call_expression"]:
        nome, argumentos = f.nome_da_chamada(no), f.argumentos(no)
        if not nome or not argumentos:
            continue
        if nome == "exec" and "child_process" in f.texto:
            nome = "child_process.exec"
        for p in PONTOS:
            if (p.servidor and not f.servidor) or not p.chamada.search(nome):
                continue
            alvo = argumentos[p.argumento] if -len(argumentos) <= p.argumento < len(argumentos) else None
            if alvo is None or alvo.type in FUNCOES:
                continue
            f.folga = p.regra in ("caminho-de-entrada", "html-sem-escape", "redirecionamento-aberto")  # onde `-` e `.` não fazem mal
            origem = f.inicio(alvo) if p.pelo_inicio else f.origem(alvo)
            f.folga = False
            if origem < p.minima or origem == FIXO or (p.guarda and re.search(p.guarda, f.contexto(no))):
                continue
            yield f.achado(p.regra, no, f"{p.frase}: {NOME_ORIGEM[origem]}.", origem, gravidade="media" if origem <= p.media_ate else "")
            break
        if METODOS_SQL.search(nome) and f.servidor and f.montado(argumentos[0]) and RE_PARECE_SQL.search(f.texto_montado(argumentos[0])):
            origem = f.origem(argumentos[0])
            if origem >= DESCONHECIDA:
                yield f.achado("sql-concatenado", no, f"SQL montado com: {NOME_ORIGEM[origem]}.", origem, gravidade="" if origem >= GUARDADO else "media")
        if re.search(r"(?:^|\.)(?:spawn|spawnSync|execFile|execFileSync)$", nome) and re.search(r"\bshell\s*:\s*true", f.t(argumentos[-1])):
            origem = max(f.origem(a) for a in argumentos[:-1]) if len(argumentos) > 1 else FIXO
            if origem >= DESCONHECIDA:
                yield f.achado("comando-do-sistema", no, f"`shell: true` com valor de: {NOME_ORIGEM[origem]}.", origem)
        if nome in ("require", "import") and f.servidor and f.origem(argumentos[0]) == ENTRADA:
            yield f.achado("codigo-dinamico", no, "Módulo escolhido pelo texto da requisição.", ENTRADA)
    for no in f.nos["new_expression"]:
        nome, argumentos = f.nome_da_chamada(no), f.argumentos(no)
        if nome in ("Function", "vm.Script", "VMScript", "AsyncFunction") and argumentos:
            origem = f.origem(argumentos[-1] if nome.endswith("Function") else argumentos[0])
            if origem >= DESCONHECIDA:
                yield f.achado("codigo-dinamico", no, f"`{nome}` executa texto vindo de: {NOME_ORIGEM[origem]}.", origem, gravidade="media" if origem < PARAMETRO else "")
        elif nome == "RegExp" and argumentos and f.servidor and f.origem(argumentos[0]) == ENTRADA:
            yield f.achado("regex-catastrofica", no, "A expressão regular vem da entrada do usuário: uma linha trava o servidor.", ENTRADA)
        elif nome.endswith("SafeString") and argumentos and f.origem(argumentos[0]) >= GUARDADO:
            yield f.achado("html-sem-escape", no, f"`SafeString` desliga o escape de: {NOME_ORIGEM[f.origem(argumentos[0])]}.", f.origem(argumentos[0]), gravidade="media")


def _opcoes_do_motor(f: FonteTs):
    """`res.render('x', req.body)`: a requisição escreve nas opções do motor (`settings`, `layout`), que rodam código ou leem arquivo."""
    for no in f.nos["call_expression"]:
        nome, argumentos = f.nome_da_chamada(no), f.argumentos(no)
        if re.search(r"^(?:res|response|reply)\.(?:render|view)$|^ejs\.render(?:File)?$", nome) and len(argumentos) > 1:
            alvo = argumentos[1]
            inteiro = alvo if alvo.type != "object" else next((c for c in alvo.named_children if c.type == "spread_element"), None)
            texto = re.sub(r"^\.\.\.", "", f.t(inteiro)) if inteiro is not None else ""
            if re.fullmatch(r"\(?(?:req|request|ctx\.request)\.(?:body|query|params)\)?", texto):
                yield f.achado("template-de-entrada", no, f"`{texto}` inteiro vai para o template: quem chama define `layout` e `settings` do motor.", ENTRADA)


# ---------------------------------------------------------------- página
RE_CONTEM_HTML = re.compile(r"<\s*[a-zA-Z/!]")


def _pagina(f: FonteTs):
    for no in f.nos["assignment_expression"]:
        esquerda, direita = re.sub(r"\s+|\?(?=\.)", "", f.t(no.child_by_field_name("left"))), no.child_by_field_name("right")
        if re.search(r"\.(?:innerHTML|outerHTML|srcdoc)$", esquerda):
            origem = f.origem(direita)
            if origem >= DESCONHECIDA:
                yield f.achado("html-sem-escape", no, f"`{esquerda.rsplit('.', 1)[-1]}` recebe texto de: {NOME_ORIGEM[origem]}.", origem, gravidade="" if origem == ENTRADA else "media")
        elif re.search(r"^(?:(?:window|document|self|top|parent|this\.(?:window|document))\.)*location(?:\.href)?$", esquerda):
            if f.inicio(direita) == ENTRADA and not re.search(r"startsWith\(\s*['\"]/|\.(?:hostname|host|origin)\b[^;\n]{0,60}(?:===?|includes)", f.contexto(no)) and \
                    not re.search(r"^(?:window\.)?location\b", f.t(direita)):
                yield f.achado("redirecionamento-aberto", no, "A página navega para endereço vindo da URL: leva a outro site e aceita `javascript:`.", ENTRADA)
        elif re.search(r"^(?:window\.)?document\.cookie$", esquerda) and re.search(r"(?i)token|jwt|session|sess[aã]o|auth|senha", f.t(direita)):
            yield f.achado("token-no-navegador", no, "Cookie de sessão gravado por JavaScript não pode ser HttpOnly: qualquer script da página lê.")
        elif "NODE_TLS_REJECT_UNAUTHORIZED" in esquerda and (f.texto_fixo(direita) or "") == "0":
            yield f.achado("tls-sem-validacao", no, "O processo inteiro aceita qualquer certificado.")
        elif re.search(r"(?:localStorage|sessionStorage)\.\w*(?:token|jwt|senha|password)\w*$", esquerda, re.I):
            yield f.achado("token-no-navegador", no, "Credencial guardada onde qualquer script da página lê.")
    for no in f.nos["jsx_attribute"]:
        if f.t(no).startswith("dangerouslySetInnerHTML"):
            valor = next((v for o in _dentro(no, "object") for k, v in f.pares(o).items() if k == "__html"), None)
            origem = f.origem(valor)
            if origem >= DESCONHECIDA:
                yield f.achado("html-sem-escape", no, f"`dangerouslySetInnerHTML` recebe texto de: {NOME_ORIGEM[origem]}.", origem, gravidade="" if origem == ENTRADA else "media")
    for no in f.nos["call_expression"]:
        nome, argumentos = f.nome_da_chamada(no), f.argumentos(no)
        primeiro = f.texto_fixo(argumentos[0]) if argumentos else None
        if re.search(r"(?:^|\.)(?:localStorage|sessionStorage|\w*[sS]torage(?:Service)?)\.(?:setItem|set|store|save)$", nome) and len(argumentos) > 1 and \
                re.search(r"(?i)token|jwt|senha|passw|credenc|secret", primeiro if primeiro is not None else f.t(argumentos[0])):
            senha = re.search(r"(?i)senha|passw", primeiro or f.t(argumentos[0]))
            yield f.achado("token-no-navegador", no, "Senha guardada no navegador." if senha else "Credencial guardada onde qualquer script da página lê: um XSS leva a sessão.", gravidade="alta" if senha else "")
        elif re.search(r"(?i)(?:^|\.)cookies?(?:Service)?\.(?:set|put)$", nome) and primeiro and RE_COOKIE_DE_SESSAO.search(primeiro) and not f.servidor:
            yield f.achado("token-no-navegador", no, "Cookie de sessão gravado por JavaScript não pode ser HttpOnly: qualquer script da página lê.")
        elif nome.endswith("addEventListener") and primeiro == "message" and len(argumentos) > 1:
            corpo = f.t(argumentos[1]) if argumentos[1].type in FUNCOES else ""
            if corpo and not re.search(r"\.origin\b|\.source\b", corpo):
                yield f.achado("mensagem-sem-origem", no, "Aceita mensagem de qualquer janela: falta conferir `event.origin`.", trecho=f"{nome}('message', …)")
        elif nome.endswith("postMessage") and len(argumentos) > 1 and f.texto_fixo(argumentos[1]) == "*" and not re.search(r"(?i)worker|port\b", nome):
            sensivel = re.search(r"(?i)token|senha|password|jwt|auth", f.t(argumentos[0]))
            yield f.achado("mensagem-sem-origem", no, "Mensagem enviada para qualquer destino (`*`).", certeza=PROVADO if sensivel else CANDIDATO, gravidade="" if sensivel else "baixa")
        elif f.servidor and re.search(r"^(?:res|response|reply)(?:\.\w+\([^)]*\))*\.(?:send|end|write)$", nome) and argumentos and f.montado(argumentos[0]) and \
                RE_CONTEM_HTML.search(f.texto_montado(argumentos[0])) and f.origem(argumentos[0]) == ENTRADA:
            yield f.achado("html-sem-escape", no, "A resposta em HTML repete a entrada do usuário sem escape.", ENTRADA)
    if re.search(r"implements\s+HttpInterceptor|HttpInterceptorFn", f.texto) and re.search(r"Authorization|Bearer|x-api-key", f.texto) and "clone(" in f.texto and \
            not re.search(r"\.url(?:WithParams)?\b", f.texto):
        no = next((c for c in f.nos["call_expression"] if f.nome_da_chamada(c).endswith(".clone")), f.raiz)
        yield f.achado("token-no-navegador", no, "O interceptador anexa a credencial a toda requisição, também à de outro domínio: confira a URL antes.", certeza=CANDIDATO)


def _dentro(no, tipo: str):
    pilha = [no]
    while pilha:
        atual = pilha.pop()
        if atual.type == tipo:
            yield atual
        pilha.extend(atual.children)


# ---------------------------------------------------------------- criptografia, sessão, transporte e configuração
RE_HASH_FRACO = re.compile(r"^(?:md[245]|sha-?1|ripemd|rmd160)$", re.I)
RE_CIFRA_FRACA = re.compile(r"(?i)ecb|^(?:des|rc[24]|bf|blowfish|cast|idea|seed)\b")


def _protecoes(f: FonteTs):
    for no in f.nos["call_expression"]:
        nome, argumentos = f.nome_da_chamada(no), f.argumentos(no)
        simples, primeiro = nome.rsplit(".", 1)[-1], f.texto_fixo(argumentos[0]) if argumentos else None
        if simples == "createHash" or re.fullmatch(r"(?:CryptoJS\.)?(?:MD5|SHA1|SHA256|md5|sha1)", nome):
            algoritmo, ao_redor = (primeiro or "") if simples == "createHash" else simples, f.nomes_ao_redor(no) + " " + f.t(no.parent.parent if no.parent is not None else no)[:200]
            fraco = bool(RE_HASH_FRACO.match(algoritmo))
            if RE_PARA_SENHA.search(ao_redor):
                yield f.achado("senha-com-hash-rapido", no, f"Senha guardada com {algoritmo or 'hash simples'}: uma GPU testa bilhões por segundo.", certeza=CANDIDATO)
            elif fraco and not RE_SO_CONFERE.search(ao_redor):
                yield f.achado("cripto-fraca", no, f"{algoritmo} não protege contra quem forja o conteúdo.", certeza=CANDIDATO)
        elif simples in ("createCipher", "createDecipher"):
            yield f.achado("cripto-fraca", no, f"`{simples}` deriva a chave com MD5 e sem IV; use `createCipheriv` com aes-256-gcm.")
        elif simples in ("createCipheriv", "createDecipheriv") and argumentos:
            if primeiro and RE_CIFRA_FRACA.search(primeiro):
                yield f.achado("cripto-fraca", no, f"Cifra {primeiro}: repete blocos ou já foi quebrada.")
            elif simples == "createCipheriv" and len(argumentos) > 2 and re.search(r"^Buffer\.alloc\(", f.texto_montado(argumentos[2])) or \
                    len(argumentos) > 2 and simples == "createCipheriv" and f.texto_fixo(argumentos[2]):
                yield f.achado("cripto-fraca", no, "IV fixo: a mesma mensagem gera sempre a mesma cifra.")
        elif re.fullmatch(r"CryptoJS\.(?:DES|TripleDES|RC4|Rabbit)\.(?:encrypt|decrypt)", nome):
            yield f.achado("cripto-fraca", no, f"{nome.split('.')[1]} já foi quebrada.")
        elif re.search(r"(?:^|\.)pbkdf2(?:Sync)?$", nome) and len(argumentos) > 2 and (voltas := f.texto_fixo(argumentos[2])) and voltas.isdigit() and int(voltas) < 100_000:
            yield f.achado("senha-com-hash-rapido", no, f"PBKDF2 com {voltas} voltas; a OWASP pede 600.000 com SHA-256.", gravidade="media")
        elif re.search(r"(?i)bcrypt\w*\.(?:hash|genSalt)(?:Sync)?$", nome) and argumentos and (custo := f.texto_fixo(argumentos[-1] if simples.startswith("hash") else argumentos[0])) and \
                custo.isdigit() and int(custo) < 10:
            yield f.achado("senha-com-hash-rapido", no, f"bcrypt com custo {custo}; o mínimo é 10.", gravidade="media")
        elif nome == "Math.random" and RE_PARA_SEGREDO.search(f.nomes_ao_redor(no)):
            yield f.achado("aleatorio-previsivel", no, f"`Math.random` gera {f.nomes_ao_redor(no).split()[0]}: dá para prever o próximo.", certeza=CANDIDATO)
        elif re.fullmatch(r"(?:jwt|jsonwebtoken|JWT|jws)\.verify", nome) and len(argumentos) > 1:
            chave = f.texto_fixo(argumentos[1])
            if chave is not None and (chave in ("", "null", "undefined") or argumentos[1].type in ("null", "undefined")):
                yield f.achado("jwt-frouxo", no, "Token verificado sem chave: qualquer um assina o seu.", gravidade="critica")
        elif re.fullmatch(r"(?:jwt|jsonwebtoken|JWT|this\.jwtService|jwtService)\.decode", nome) and f.servidor:
            yield f.achado("jwt-frouxo", no, "`decode` não confere a assinatura: se decide acesso, qualquer um forja.", certeza=CANDIDATO, gravidade="media")
        elif nome in ("expressJwt", "expressjwt", "jwt") and "express-jwt" in f.texto and argumentos and "algorithms" not in f.t(argumentos[0]):
            yield f.achado("jwt-frouxo", no, "Falta `algorithms`: um token HS256 assinado com a chave pública passa.", certeza=CANDIDATO)
        elif nome in ("app.enable", "app.set") and primeiro == "trust proxy" and (nome == "app.enable" or len(argumentos) > 1 and f.t(argumentos[1]) == "true"):
            yield f.achado("proxy-confiado", no, "Confia no IP que qualquer cliente escreve em X-Forwarded-For: limite por IP e lista de IP deixam de valer.")
        if re.search(r"(?:^|\.)(?:createHmac|sign|cookieParser|expressJwt|session)$", nome) and f.servidor:
            segredo = argumentos[1] if simples in ("createHmac", "sign") and len(argumentos) > 1 else argumentos[0] if argumentos and simples == "cookieParser" else \
                f.pares(argumentos[0]).get("secret") if argumentos else None
            valor = f.texto_fixo(segredo) if segredo is not None else None
            if valor and segredo.type in ("string", "template_string") and len(valor) >= 4 and not e_marcador(valor):
                yield f.achado("segredo-no-codigo", no, f"A chave que assina está no código: {mascarar(valor)}. Quem lê o repositório forja sessão.",
                               trecho=f"{nome}(…, \"{mascarar(valor)}\")", gravidade="critica")
        if simples == "cors" and nome in ("cors", "fastifyCors", "koaCors") and not argumentos or nome.endswith(".enableCors") and not argumentos:
            yield f.achado("cors-aberto", no, "`cors()` sem opções aceita qualquer origem.")
        elif re.search(r"\.(?:setHeader|set|header|append)$", nome) and primeiro and primeiro.lower() == "access-control-allow-origin" and len(argumentos) > 1:
            reflete = f.origem(argumentos[1]) == ENTRADA
            if reflete or f.texto_fixo(argumentos[1]) == "*":
                yield f.achado("cors-aberto", no, "Devolve a origem de quem chama: qualquer site passa." if reflete else "Aceita qualquer origem.", gravidade="alta" if reflete else "")
        elif re.search(r"(?:^|\.)(?:res|response|reply)(?:\.\w+\([^)]*\))*\.(?:cookie|setCookie)$", nome) and primeiro and RE_COOKIE_DE_SESSAO.search(primeiro):
            opcoes = f.t(argumentos[2]) if len(argumentos) > 2 else ""
            falta = [a for a in ("httpOnly", "secure") if not re.search(rf"\b{a}\s*:\s*(?!false)", opcoes)]
            if falta and not re.match(r"^[A-Za-z_][\w.]*$", opcoes):
                yield f.achado("cookie-fragil", no, f"Cookie de sessão `{primeiro}` sem {' e '.join(falta)}.")
        elif nome in ("errorhandler", "errorHandler", "errorHandler.default") and re.search(r"['\"]errorhandler['\"]", f.texto) and not re.search(r"NODE_ENV|development", f.contexto(no)):
            yield f.achado("erro-exposto", no, "Middleware de desenvolvimento: devolve a pilha de erros a quem chama.")
        elif nome in ("serveIndex", "serve_index"):
            yield f.achado("pasta-publicada", no, "Lista os arquivos da pasta para qualquer visitante.")
        elif nome in ("express.static", "serveStatic", "koaStatic") and (primeiro in (".", "./", "/", "..") or argumentos and f.t(argumentos[0]) in ("__dirname", "process.cwd()")):
            yield f.achado("pasta-publicada", no, "Publica a raiz do projeto: código, configuração e chaves.", gravidade="alta")
        elif re.search(r"^(?:res|response|reply)(?:\.\w+\([^)]*\))*\.(?:send|json|end)$", nome) and argumentos and re.search(r"\b(?:err|error|e|erro|exception)\.stack\b", f.t(argumentos[0])):
            yield f.achado("erro-exposto", no, "Devolve a pilha de erros a quem chama.")
        elif re.search(r"^(?:console|logger|log|winston|(?:this\.)?_?logger)\.(?:log|info|debug|warn|error|verbose|trace)$", nome):
            for a in argumentos:
                nomes = [x for x in ([a] + [c.named_children[0] for c in a.children if c.type == "template_substitution" and c.named_children]) if x.type in ("identifier", "member_expression")]
                culpado = next((f.t(x) for x in nomes if RE_NOME_SENSIVEL.search(f.t(x).rsplit(".", 1)[-1])), "")
                if culpado:
                    yield f.achado("dado-sensivel-no-log", no, f"`{culpado}` vai para o log.")
                    break
    yield from _pares(f)


def _guardas(f: FonteTs):
    """Conferência de acesso que libera quando dá erro: `return true` ou `next()` no `catch`, e o erro do `verify` ignorado."""
    if not f.servidor:
        return
    for captura in f.nos["catch_clause"]:
        funcao = f.funcao(captura)
        if funcao is None:
            continue
        pai, corpo = funcao.parent, re.sub(r"\s+", " ", f.t(captura.child_by_field_name("body")))
        nome = f.t(funcao.child_by_field_name("name") or (pai.child_by_field_name("name") if pai is not None and pai.type == "variable_declarator" else None))
        if RE_CONFERE_ACESSO.search(nome) and re.search(r"\breturn true\b|Promise\.resolve\(true\)", corpo):
            yield f.achado("autorizacao-falha-aberta", captura, f"`{nome}` devolve autorizado quando dá erro.", trecho=corpo[:120])
        elif any("next" in nomes for nomes, _, _ in f.parametros(funcao)) and re.search(r"\bnext\(\s*\)", corpo) and RE_FALA_DE_CREDENCIAL.search(nome + f.t(captura.parent.child_by_field_name("body"))):
            yield f.achado("autorizacao-falha-aberta", captura, "A conferência da credencial dá erro e `next()` é chamado mesmo assim. Confira se a rota recusa a requisição sem usuário.",
                           certeza=CANDIDATO, trecho=corpo[:120])
    for no in f.nos["call_expression"]:
        retorno = f.argumentos(no)[-1:]
        if re.fullmatch(r"(?:jwt|jsonwebtoken|JWT)\.verify", f.nome_da_chamada(no)) and retorno and retorno[0].type in FUNCOES and (parametros := f.parametros(retorno[0])) and parametros[0][0]:
            erro, corpo = parametros[0][0][0], f.t(retorno[0].child_by_field_name("body"))
            if not re.search(rf"\b{re.escape(erro)}\b", corpo) and "next(" in corpo:
                yield f.achado("autorizacao-falha-aberta", no, f"O erro da verificação (`{erro}`) é ignorado: token inválido segue adiante.", certeza=CANDIDATO)


def _pares(f: FonteTs):
    for no in f.nos["pair"]:
        chave, valor = f.t(no.child_by_field_name("key")).strip("'\""), no.child_by_field_name("value")
        texto = f.t(valor)
        irmaos = f.pares(no.parent)
        if chave == "rejectUnauthorized" and texto == "false" and f.t(irmaos.get("requestCert")) == "true":
            if not re.search(r"\.authorized\b", f.texto):
                yield f.achado("mtls-sem-efeito", no, "Pede o certificado do cliente e atende mesmo quem não manda ou manda um inválido: nada aqui confere `socket.authorized`.")
        elif chave in ("rejectUnauthorized", "strictSSL") and texto == "false":
            yield f.achado("tls-sem-validacao", no, "Aceita qualquer certificado: quem está na rede lê e altera a conversa.")
        elif chave == "$where":
            origem = f.origem(valor)
            if origem >= DESCONHECIDA:
                yield f.achado("nosql-concatenado", no, f"`$where` executa JavaScript no banco com texto de: {NOME_ORIGEM[origem]}.", origem, gravidade="alta")
        elif chave == "noent" and texto == "true":
            yield f.achado("xml-com-entidade-externa", no, "O leitor de XML abre entidade externa: lê arquivo do servidor e chama rede interna.")
        elif chave == "origin" and ("credentials" in irmaos or "methods" in irmaos or re.search(r"(?i)cors", f.t(no.parent.parent)[:80])):
            aceita_tudo = texto in ("true", "'*'", '"*"') or re.search(r"(?:callback|cb|done)\(\s*null\s*,\s*true\s*\)", texto) and not re.search(r"\bif\b|\?|indexOf|includes|&&", texto)
            if aceita_tudo:
                com_credencial = f.t(irmaos.get("credentials")) == "true"
                yield f.achado("cors-aberto", no.parent, "Qualquer site chama a API" + (" com a sessão do usuário." if com_credencial else "."), gravidade="alta" if com_credencial else "")
        elif chave == "algorithms" and re.search(r"['\"]none['\"]", texto, re.I):
            yield f.achado("jwt-frouxo", no, "Aceita token sem assinatura (`none`).", gravidade="critica")
        elif chave == "ignoreExpiration" and texto == "true":
            yield f.achado("jwt-frouxo", no, "Token vencido continua valendo.")
        elif chave == "cookie" and valor is not None and valor.type == "object" and re.search(r"(?:httpOnly|secure)\s*:\s*false", texto):
            yield f.achado("cookie-fragil", no, "Cookie da sessão sem HttpOnly ou Secure.")
        elif chave in ("to", "html", "from") and f.servidor and re.search(r"(?i)mail|ses|smtp", f.texto) and {"to", "subject", "html", "text"} & set(irmaos) - {chave}:
            origem = f.origem(valor)
            if origem == ENTRADA:
                yield f.achado("email-de-entrada", no, f"`{chave}` do e-mail vem da requisição.", origem)
        elif valor is not None and valor.type == "string" and re.match(r"^['\"]http://(?!localhost|127\.|0\.0\.0\.0|\[::1|\w+:\d|www\.w3\.org|schemas\.)[\w.-]+\.[a-z]{2,}", texto) and \
                re.search(r"(?i)url|uri|endpoint|host|api|server|base", chave):
            yield f.achado("trafego-sem-cifra", no, "Serviço chamado por http.", certeza=CANDIDATO)
    for no in f.nos["template_string"]:
        if (m := re.search(r"[?&](token|access_token|api_?key|password|senha|secret|jwt|auth)=\$\{", f.t(no), re.I)) and "otpauth:" not in f.t(no):
            yield f.achado("segredo-na-url", no, f"`{m.group(1)}` na URL fica em log, histórico e cabeçalho Referer.")


# ---------------------------------------------------------------- validade do token e da sessão
_MINUTOS = {"ms": 1 / 60_000, "s": 1 / 60, "m": 1, "h": 60, "d": 1440, "w": 10_080, "y": 525_600}
RE_DURACAO = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(ms|[smhdwy])?[a-z]*\s*$", re.I)


def _minutos(f: FonteTs, no, do_numero: float) -> float:
    """Minutos de `'30d'`, de `60 * 60 * 24` ou da constante com isso; 0 quando vem de fora do código. `do_numero`: quanto vale o número sem unidade."""
    if no is None:
        return 0
    texto = f.t(no)
    if no.type == "identifier":
        texto = next(iter(re.findall(rf"\b{re.escape(texto)}\s*(?::\s*\w+\s*)?=\s*([^;\n]+)", f.texto)), "").strip()
    if re.fullmatch(r"[\d\s*_.()]*\d[\d\s*_.()]*", texto):
        return math.prod(float(n) for n in re.findall(r"\d+(?:\.\d+)?", texto.replace("_", ""))) * do_numero
    m = RE_DURACAO.match(texto.strip("'\"`"))
    return float(m.group(1)) * _MINUTOS[(m.group(2) or "ms").lower()] if m else 0


def _validade(f: FonteTs):
    if re.search(r"jsonwebtoken|\bjwt\b|\bJwt(?:Module|Service)\b|SignJWT", f.texto):
        for no in f.nos["pair"]:
            if f.t(no.child_by_field_name("key")).strip("'\"") == "expiresIn" and not RE_DURA_MAIS.search(f.nomes_ao_redor(no) + f.t(no.parent.parent)):
                yield from _passou_do_teto(f, no, "O token de acesso", _minutos(f, no.child_by_field_name("value"), 1 / 60), 1440)
        for no in f.nos["call_expression"]:
            nome, argumentos = f.nome_da_chamada(no), f.argumentos(no)
            opcoes = next((a for a in argumentos[2:3] if a.type not in FUNCOES), None)
            if re.fullmatch(r"(?:jwt|jsonwebtoken|JWT)\.sign", nome) and argumentos and (opcoes is None or opcoes.type == "object" and "..." not in f.t(opcoes)) and \
                    not re.search(r"expiresIn|\bexp\b", f.t(no)) and not re.search(r"\bexp\s*[:=]", f.contexto(no)):
                literal = argumentos[0].type == "object" and "..." not in f.t(argumentos[0])
                yield f.achado("sessao-longa", no, "O token nunca vence: falta `expiresIn`.", certeza=PROVADO if literal else CANDIDATO, gravidade="alta", trecho=f"{nome}({f.t(argumentos[0])[:60]}, …)")
        for no in f.nos["new_expression"]:
            if not f.nome_da_chamada(no).endswith("SignJWT"):
                continue
            topo = no
            while topo.parent is not None and topo.parent.type in ("member_expression", "call_expression"):
                topo = topo.parent
            vence = next((c for c in _dentro(topo, "call_expression") if f.nome_da_chamada(c).endswith("setExpirationTime")), None)
            if vence is None and ".sign" in f.t(topo):
                yield f.achado("sessao-longa", no, "O token nunca vence: falta `setExpirationTime`.", certeza=CANDIDATO, gravidade="alta")
            elif vence is not None and f.argumentos(vence) and not RE_DURA_MAIS.search(f.nomes_ao_redor(no)):
                yield from _passou_do_teto(f, vence, "O token de acesso", _minutos(f, f.argumentos(vence)[0], 0), 1440, f.t(f.argumentos(vence)[0]))
    for no in f.nos["pair"] if f.servidor else ():
        if f.t(no.child_by_field_name("key")) != "maxAge" or RE_DURA_MAIS.search(f.nomes_ao_redor(no)):
            continue
        dona = no.parent
        while dona is not None and dona.type not in ("call_expression", *FUNCOES):
            dona = dona.parent
        nome, argumentos = (f.nome_da_chamada(dona), f.argumentos(dona)) if dona is not None and dona.type == "call_expression" else ("", [])
        if re.fullmatch(r"session|cookieSession|expressSession", nome) or nome.endswith((".cookie", ".setCookie")) and argumentos and RE_COOKIE_DE_SESSAO.search(f.texto_fixo(argumentos[0]) or ""):
            yield from _passou_do_teto(f, no, "A sessão", _minutos(f, no.child_by_field_name("value"), 1 / 60_000), 43_200)


def _passou_do_teto(f: FonteTs, no, sujeito: str, minutos: float, teto: int, trecho: str = ""):
    if minutos > teto:
        frase, certeza, gravidade = prazo_longo(sujeito, minutos)
        yield f.achado("sessao-longa", no, frase, certeza=certeza, gravidade=gravidade, trecho=trecho)


# ---------------------------------------------------------------- planilha e log
RE_ESCREVE_CSV = re.compile(r"\bunparse\(|\.exportCSV\(|\.exportDataAsCsv\(|\bsheet_to_csv\(|\bjson2csv\(|['\"](?:csv-stringify|@fast-csv/format|json2csv|@json2csv/|csv-writer|json-2-csv|export-to-csv)|"
                            r"\bcsv\.(?:format|write\w*)\(|(?:Blob\(|[cC]ontent-?[tT]ype)[^;]{0,200}?text/csv")
RE_TRATA_FORMULA_TS = re.compile(r"(?i)escapeFormulae|escape_formulas|escapeFormulas|preventCsvInjection|exportFunction|processCellCallback|f[oó]rmula|(?:sanitiz|neutraliz|escap|limpa)\w*(?:csv|cell|c[eé]lula|campo)|"
                                 r"\[=\+|\['='\s*,")


def _planilha(f: FonteTs):
    if not RE_ESCREVE_CSV.search(f.texto) or RE_TRATA_FORMULA_TS.search(f.texto):
        return
    codigo = f.sem_comentarios()
    m = RE_ESCREVE_CSV.search(codigo)
    if m and ("text/csv" not in m.group(0) or ".join(" in codigo):
        inicio = codigo.rfind("\n", 0, m.start()) + 1
        yield Achado("formula-em-planilha", f.caminho, codigo.count("\n", 0, m.start()) + 1 + f.linha_base, codigo[inicio:].split("\n", 1)[0].strip(),
                     "O CSV leva o texto como veio, e a planilha executa o que começa com `=`, `+`, `-` ou `@`. Confira se alguma coluna leva texto digitado por alguém e ligue a opção da biblioteca "
                     "(`escapeFormulae`, `escape_formulas`, `escapeFormulas`, `preventCsvInjection`; no PrimeNG, `exportFunction`).", CANDIDATO)


def _log_forjado(f: FonteTs):
    if not f.servidor or re.search(r"['\"](?:pino|bunyan)['\"]|format\.json\(", f.texto):
        return
    for no in f.nos["call_expression"]:
        if re.search(r"^(?:console|logger|log|winston|(?:this\.)?_?logger)\.(?:log|info|debug|warn|error|verbose|trace)$", f.nome_da_chamada(no)):
            montado = next((a for a in f.argumentos(no) if f.montado(a)), None)
            if montado is not None and f.origem(montado) == ENTRADA:
                yield f.achado("log-forjado", no, "A mensagem leva texto da requisição como veio.", certeza=CANDIDATO)
                return


# ---------------------------------------------------------------- dados
RE_REQUISICAO_INTEIRA = re.compile(r"^\(?(?:req|request|ctx\.request|ctx|event)\.(?:query|body|params|queryStringParameters)\)?(?:\s+as\s.+)?$", re.S)


def _leva_a_requisicao(f: FonteTs, no) -> bool:
    """O valor é a requisição inteira: `req.query`, `{ ...req.query }` ou a variável que a guarda."""
    if no is None:
        return False
    if no.type == "object":
        return any(RE_REQUISICAO_INTEIRA.match(re.sub(r"^\.\.\.", "", f.t(c))) for c in no.named_children if c.type == "spread_element")
    if no.type == "identifier":
        funcao = f.funcao(no)
        valores = f.locais[funcao.id if funcao is not None else 0].get(f.t(no), [])
        return len(valores) == 1 and valores[0].type != "identifier" and _leva_a_requisicao(f, valores[0])
    return bool(RE_REQUISICAO_INTEIRA.match(f.t(no)))


def _filtro_do_cliente(f: FonteTs):
    if not f.servidor:
        return
    for no in f.nos["pair"]:
        chave, valor = f.t(no.child_by_field_name("key")).strip("'\""), no.child_by_field_name("value")
        if chave == "where" and _leva_a_requisicao(f, valor):
            yield f.achado("filtro-do-cliente", no, "O filtro inteiro vem da requisição: dá para filtrar por senha, token ou papel, mesmo que a resposta não os mostre.", ENTRADA)
        elif chave in ("orderBy", "order", "sort") and re.search(r"\b(?:req|request)\.(?:query|body)\b", f.t(valor)) and not re.search(r"\.includes\(|\.has\(|\?|" + RE_LISTA_FECHADA.pattern.replace("(?i)", ""),
                                                                                                                                     f.contexto(no)):
            yield f.achado("filtro-do-cliente", no, "Quem chama escolhe a coluna da ordenação, sem lista fechada nesta função.", certeza=CANDIDATO)
    for no in f.nos["call_expression"]:
        nome, argumentos = f.nome_da_chamada(no), f.argumentos(no)
        if argumentos and re.search(r"(?i)(?:^|\.)prisma\.\w+\.(?:find\w+|count|aggregate|groupBy|update\w*|delete\w*|upsert)$", nome):
            if _leva_a_requisicao(f, argumentos[0]):
                yield f.achado("filtro-do-cliente", no, "A consulta inteira do Prisma vem da requisição: `include` e `select` trazem tabelas que a tela não mostra.", ENTRADA, gravidade="alta")
                continue
            for chave, valor in f.pares(f.pares(argumentos[0]).get("where")).items():
                if re.match(r"^(?:req|request)\.(?:body|query)\.\w+$", f.t(valor)):
                    yield f.achado("filtro-do-cliente", no, f"`{chave}` aceita objeto: `{{\"not\": \"\"}}` ou `{{\"startsWith\": \"a\"}}` na requisição vira operador do Prisma. Converta com `String(…)`.", ENTRADA,
                                   gravidade="alta" if re.search(r"(?i)token|senha|password|secret|codigo|code|otp|pin", chave) else "")
                    break
        elif argumentos and re.search(r"(?:^|\.)(?:where|andWhere|filter)$", nome) and "knex" in f.texto and _leva_a_requisicao(f, argumentos[0]):
            yield f.achado("filtro-do-cliente", no, "O filtro inteiro vem da requisição: dá para filtrar por qualquer coluna da tabela.", ENTRADA)


def _dados(f: FonteTs):
    if not f.servidor:
        return
    mongo = re.search(r"(?i)mongo|marsdb|nedb", f.texto)
    for no in f.nos["call_expression"]:
        nome, argumentos = f.nome_da_chamada(no), f.argumentos(no)
        if not argumentos:
            continue
        if re.search(r"create(?:Hmac|Hash|Sign|Verify)\(", nome):
            continue  # createHmac(…).update(req.body) resume o corpo, não grava registro
        simples, corpo = nome.rsplit(".", 1)[-1], re.compile(r"^(?:\{\s*\.\.\.)?(?:req|request|ctx\.request)\.body(?:\s*\})?$")
        if simples in ("create", "build", "update", "updateOne", "updateMany", "insert", "insertOne", "insertMany", "findByIdAndUpdate", "findOneAndUpdate", "upsert", "bulkCreate"):
            if any(corpo.match(f.t(a).strip()) for a in argumentos):
                yield f.achado("escrita-em-massa", no, "O corpo da requisição inteiro vira registro: quem chama escolhe qualquer campo.", ENTRADA)
        elif nome in ("Object.assign", "_.merge", "lodash.merge", "_.defaultsDeep", "_.extend", "merge", "deepmerge") and any(corpo.match(f.t(a).strip()) for a in argumentos[1:]):
            yield f.achado("escrita-em-massa", no, "Mistura o corpo da requisição num objeto do servidor: qualquer campo, inclusive `__proto__`.", ENTRADA)
        if mongo and simples in ("find", "findOne", "update", "updateOne", "updateMany", "deleteOne", "deleteMany", "remove", "count", "countDocuments", "findOneAndUpdate"):
            if _leva_a_requisicao(f, argumentos[0]):
                yield f.achado("nosql-concatenado", no, "O filtro inteiro vem da requisição: aceita qualquer campo e operador, como `$where` e `$regex`.", ENTRADA)
            for chave, valor in f.pares(argumentos[0]).items():
                if valor is not None and re.match(r"^(?:req|request)\.(?:body|query)\b", f.t(valor)):
                    yield f.achado("nosql-concatenado", no, f"`{chave}` aceita objeto: `{{\"$ne\": null}}` na requisição casa com tudo. Converta com `String(…)`.", ENTRADA)
                    break
    for no in f.nos["regex"]:
        if RE_REPETICAO_ANINHADA.search(f.t(no)):
            yield f.achado("regex-catastrofica", no, "Repetição dentro de repetição: um texto preparado trava o processo.", certeza=CANDIDATO)


DETECTORES = (_pontos, _opcoes_do_motor, _pagina, _protecoes, _validade, _guardas, _planilha, _log_forjado, _filtro_do_cliente, _dados)
RE_VALE_PARSEAR = re.compile(
    r"innerHTML|outerHTML|srcdoc|insertAdjacentHTML|document\.write|bypassSecurity|dangerouslySet|\beval\b|Function\(|\bvm2?\.|child_process|exec\w*\(|spawn|\.query|\.raw|Raw|\$where|execute|"
    r"compile\(|render\w*\(|template\(|mjml|parseAndRender|localStorage|sessionStorage|[cC]ookie|postMessage|['\"]message['\"]|createHash|createHmac|createCipher|CryptoJS|md5|Math\.random|pbkdf2|bcrypt|"
    r"jwt|canActivate|\bnext\(|\.sign\(|rejectUnauthorized|strictSSL|TLS_REJECT|cors|Access-Control|redirect|location|window\.open|sendFile|download\(|readFile|createReadStream|writeFile|unlink|axios|fetch\(|request\(|got\(|"
    r"https?\.|page\.|sendMail|noent|serveIndex|express\.static|errorhandler|\.stack\b|console\.|logger|req\.body|unserialize|HttpInterceptor|http://|[?&](?:token|senha|password)=|RegExp|"
    r"@(?:Get|Post|Put|Delete|Patch|All)\(|\.(?:get|post|put|delete|patch|all)\(|\.html\(|[cC][sS][vV]|unparse|expiresIn|SignJWT|\bwhere\s*:|orderBy|requestCert")
RE_NAO_LER = re.compile(r"(?i)\.min\.|\.bundle\.|\.d\.ts$|(?:^|/)(?:node_modules|dist|vendor|bower_components|coverage|\.angular|\.next|storybook-static|public/build)/|(?:^|/)wwwroot/lib/|[.-]\d+\.\d+\.\d+.*\.js$")


def _embutido(texto: str) -> bool:
    """Pacote já compilado (uma linha enorme): não é código do time."""
    return len(texto) > 600_000 or any(len(linha) > 5_000 for linha in texto.splitlines()[:200])


def analisar_ts(caminho: str, texto: str, linha_base: int = 0) -> tuple[list[Achado], list[Porta]]:
    if de_teste(caminho) or RE_NAO_LER.search(caminho) or not RE_VALE_PARSEAR.search(texto) or _embutido(texto):
        return [], []
    f, achados, vistos = FonteTs(caminho, texto, linha_base), [], set()
    for detector in DETECTORES:
        for a in detector(f):
            if (a.regra, a.linha, a.trecho) not in vistos:
                vistos.add((a.regra, a.linha, a.trecho))
                achados.append(a)
    rotas = list(_rotas(f))
    for p in (p for p in rotas if p.recebe_aviso):
        conferir_aviso(p, f.sem_comentarios())
    return achados, rotas


# ---------------------------------------------------------------- rotas de Node
def _rotas(f: FonteTs):
    if re.search(r"""['"](?:express|koa-router|@koa/router|fastify|hono|restify)['"]|[rR]outer\(""", f.texto):
        yield from _rotas_do_express(f)
    if "@Controller" in f.texto:
        yield from _rotas_do_nest(f)
    if re.search(r"(?:^|/)(?:app|pages)/(?:.*/)?api/|(?:^|/)app/.*/route\.[jt]s$", f.caminho):
        for no in f.nos["export_statement"]:
            for m in re.finditer(r"^export\s+(?:default\s+)?(?:async\s+)?(?:function|const)\s+(GET|POST|PUT|PATCH|DELETE|handler)\b", f.t(no)):
                acesso = PROTEGIDO if RE_PROTEGE.search(f.t(no)) else ANONIMO
                yield Porta("ANY" if m.group(1) == "handler" else m.group(1), "/" + re.sub(r"^.*?(?:app|pages)/|/?(?:route|index)?\.[jt]sx?$", "", f.caminho), f.caminho, f.linha(no), m.group(1), "", acesso,
                            "", linha_final=no.end_point[0] + 1)


def _rotas_do_express(f: FonteTs):
    usos = []  # (linha, prefixos) de cada app.use que protege
    for no in f.nos["call_expression"]:
        nome, argumentos = f.nome_da_chamada(no), f.argumentos(no)
        if re.search(r"(?:^|\.)(?:app|server|api|fastify|\w*[rR]outer|\w*[aA]pp)\.(?:use|addHook|register)$", nome) and argumentos:
            prefixos = [f.texto_fixo(x) or "" for x in (argumentos[0].named_children if argumentos[0].type == "array" else argumentos[:1])]
            if any((RE_PROTEGE if all(prefixos) else RE_PROTEGE_TUDO).search(texto := re.sub(r"(['\"`]).*?\1", "", f.t(a))[:200]) and not RE_SO_PREPARA.search(texto) for a in argumentos):
                usos.append((f.linha(no), prefixos))
    for no in f.nos["call_expression"]:
        m = re.search(r"(?:^|\.)(?:app|server|api|fastify|\w*[rR]outer|\w*[aA]pp)(?:\.route\(['\"`]([^'\"`]+)['\"`]\)(?:\.\w+\(.*\))*)?\.(get|post|put|delete|patch|all)$", f.nome_da_chamada(no), re.S)
        argumentos = f.argumentos(no)
        if not m or not argumentos:
            continue
        rota = m.group(1) or f.texto_fixo(argumentos[0]) or (f.t(argumentos[0]) if argumentos[0].type in ("regex", "array") else "")
        meio = argumentos if m.group(1) else argumentos[1:]
        if not rota or not meio or not (rota.startswith(("/", "*")) or argumentos[0].type in ("regex", "array")) or meio[-1].type in ("string", "object", "template_string", "number"):
            continue
        manipulador = meio[-1]
        interno = f.t(manipulador) if manipulador.type in FUNCOES else ""
        protege = next((f.t(a)[:60] for a in meio[:-1] if RE_PROTEGE.search(f.t(a))), "") or \
            next((f"use na linha {linha}" for linha, prefixos in usos if linha < f.linha(no) and any(rota.startswith(x.rstrip("*")) for x in prefixos)), "") or \
            (re.search(r"\b(?:req|request)\.(?:user|isAuthenticated|session\.user)\b", interno) or [""])[0]
        nomes = [n for a in meio if a.type in ("identifier", "member_expression", "call_expression") for n in re.findall(r"([\w$]+)(?=\(|$)", re.sub(r"\s", "", f.t(a)))]
        yield Porta(m.group(2).upper().replace("ALL", "ANY"), rota, f.caminho, f.linha(no), nomes[-1] if nomes else "função", "", PROTEGIDO if protege else ANONIMO, protege, grupo=" ".join(nomes),
                    linha_final=no.end_point[0] + 1 + f.linha_base)


def _rotas_do_nest(f: FonteTs):
    for classe in f.nos["class_declaration"]:
        da_classe = [f.t(c) for no in (classe, classe.parent) if no is not None for c in no.children if c.type == "decorator"]
        base = next((re.search(r"""@Controller\(\s*(?:\{[^}]*path\s*:\s*)?['"`]([^'"`]*)""", d) for d in da_classe if d.startswith("@Controller")), None)
        if not any(d.startswith("@Controller") for d in da_classe):
            continue
        corpo, pendentes = classe.child_by_field_name("body"), []
        for membro in corpo.named_children if corpo is not None else ():
            if membro.type == "decorator":
                pendentes.append(f.t(membro))
                continue
            verbo = next((re.match(r"@(Get|Post|Put|Delete|Patch|All)\(\s*(?:['\"`]([^'\"`]*))?", d) for d in pendentes if re.match(r"@(?:Get|Post|Put|Delete|Patch|All)\(", d)), None)
            if membro.type == "method_definition" and verbo:
                aberta = next((d for d in pendentes + da_classe if re.match(r"@(?:Public|SkipAuth|AllowAnonymous|NoAuth|IsPublic)\b", d)), "")
                protege = next((d for d in pendentes + da_classe if RE_PROTEGE.search(d) and not d.startswith("@Controller")), "")
                yield Porta(verbo.group(1).upper().replace("ALL", "ANY"), "/" + "/".join(x.strip("/") for x in (base.group(1) if base else "", verbo.group(2) or "") if x), f.caminho, f.linha(membro),
                            f.t(membro.child_by_field_name("name")), f.t(classe.child_by_field_name("name")), ANONIMO_DECLARADO if aberta else PROTEGIDO if protege else ANONIMO, aberta or protege,
                            linha_final=membro.end_point[0] + 1)
            pendentes = []


# ---------------------------------------------------------------- páginas e templates
RE_SCRIPT_QUE_MUDA = re.compile(r"(?i)googletagmanager|google-analytics|gstatic|recaptcha|hcaptcha|maps\.google|js\.stripe|facebook|hotjar|clarity\.ms|segment\.|newrelic|datadog|intercom|zendesk|"
                                r"hs-scripts|zdassets|youtube|cloudflareinsights|applicationinsights|msecnd|blip\.ai|tawk\.to")
PADROES = (  # (extensões, regra, padrão, detalhe, certeza, gravidade)
    (r"ejs$", "html-sem-escape", r"<%-\s*(?!\s*(?:include|body|contentFor|partial)\b)([^%]+?)\s*%>", "`<%-` escreve sem escape", CANDIDATO, "media"),
    (r"(?:hbs|handlebars|mustache)$", "html-sem-escape", r"\{\{\{\s*(?!body\b|>|yield)([^}]+?)\s*\}\}\}", "`{{{ }}}` escreve sem escape", CANDIDATO, "media"),
    (r"(?:vue|html)$", "html-sem-escape", r"\bv-html=\"([^\"]+)\"", "`v-html` escreve sem escape", CANDIDATO, "media"),
    (r"(?:pug|jade)$", "html-sem-escape", r"!\{([^}]+)\}|^\s*[\w.#-]*!=\s*(.+)$", "`!{ }` e `!=` escrevem sem escape", CANDIDATO, "media"),
    (r"(?:html?|j2|jinja2?|jinja)$", "html-sem-escape", r"\{\{\s*([^}|]+?)\s*\|\s*safe\b[^}]*\}\}|\{%-?\s*autoescape\s+(false|off)\b", "`|safe` ou `autoescape false` escreve sem escape", CANDIDATO, "media"),
    (r"(?:aspx|ascx|master|asp)$", "html-sem-escape", r"<%=\s*(Request(?:\.(?:QueryString|Form|Params|Cookies))?\s*[\[(][^%]*?)\s*%>", "A página repete a entrada do usuário sem escape", PROVADO, "alta"),
    (r"(?:aspx|ascx|master)$", "html-sem-escape", r"<%#\s*((?:Eval|Bind)\([^%]*?\))\s*%>", "`<%# %>` escreve sem escape; use `<%#: %>`", CANDIDATO, "media"),
    (r"(?:aspx|ascx|master)$", "contencao-do-iis-desligada", r"(?i)\b(ValidateRequest|EnableViewStateMac|EnableEventValidation)\s*=\s*\"false\"", "Proteção da página desligada", PROVADO, ""),
    (r"(?:html?|cshtml|aspx|ascx|master|razor|vue|ejs|hbs|pug)$", "trafego-sem-cifra", r"<(?:script|iframe|form)\b[^>]*?\b(?:src|action)=[\"'](http://(?!localhost|127\.)[^\"']+)", "Conteúdo carregado ou enviado por http",
     PROVADO, "alta"),
)
RE_SCRIPT_EXTERNO = re.compile(r"<script\b([^>]*?)\bsrc=[\"']((?:https:)?//[^\"']+)[\"']([^>]*)>", re.I)
RE_SCRIPT_NA_PAGINA = re.compile(r"<script\b(?![^>]*\bsrc=)(?![^>]*type=[\"'](?:text/(?:template|x-|html)|application/(?:ld\+)?json|importmap))[^>]*>(.*?)</script>", re.I | re.S)


def _linha(texto: str, posicao: int) -> int:
    return texto.count("\n", 0, posicao) + 1


def analisar_marcacao(caminho: str, texto: str) -> tuple[list[Achado], list[Porta]]:
    if de_teste(caminho) or RE_NAO_LER.search(caminho) or _embutido(texto):
        return [], []
    achados, extensao = [], PurePosixPath(caminho).suffix.lower().lstrip(".")
    for extensoes, regra, padrao, detalhe, certeza, gravidade in PADROES:
        if re.match(extensoes, extensao):
            for m in re.finditer(padrao, texto, re.M):
                valor = next((g for g in m.groups() if g), "")
                if not re.search(r"(?i)sanitiz|encode|escape|JSON\.stringify|tojson", valor):
                    achados.append(Achado(regra, caminho, _linha(texto, m.start()), m.group(0), f"{detalhe}{f'; confira de onde vem `{valor.strip()[:60]}`' if certeza == CANDIDATO else ''}.", certeza,
                                          gravidade, ENTRADA if certeza == PROVADO and regra == "html-sem-escape" else DESCONHECIDA))
    for m in RE_SCRIPT_EXTERNO.finditer(texto):
        if "integrity" not in m.group(1) + m.group(3) and not RE_SCRIPT_QUE_MUDA.search(m.group(2)):
            achados.append(Achado("script-externo-sem-integridade", caminho, _linha(texto, m.start()), m.group(0), f"`{re.sub(r'^(?:https:)?//', '', m.group(2)).split('/')[0]}` pode trocar o arquivo sem ninguém ver.",
                                  PROVADO))
    if (m := re.search(r"=\"[^\"]*\b\w+\.exportCSV\([^\"]*\"", texto)) and "exportFunction" not in texto:
        achados.append(Achado("formula-em-planilha", caminho, _linha(texto, m.start()), m.group(0)[1:], "O `exportCSV` do PrimeNG só dobra as aspas: o texto que começa com `=`, `+`, `-` ou `@` vira fórmula. Trate a "
                              "coluna de texto em `[exportFunction]`.", CANDIDATO))
    portas = []
    for m in RE_SCRIPT_NA_PAGINA.finditer(texto):
        if RE_VALE_PARSEAR.search(m.group(1)) and not _embutido(m.group(1)):
            novos, _ = analisar_ts(re.sub(r"\.\w+$", ".js", caminho), m.group(1), _linha(texto, m.start(1)) - 1)
            for a in novos:
                a.arquivo = caminho
            achados += novos
    return achados, portas


CODIGO = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"}
MARCACAO = {".html", ".htm", ".cshtml", ".razor", ".vue", ".ejs", ".hbs", ".handlebars", ".mustache", ".pug", ".jade", ".aspx", ".ascx", ".master", ".asp", ".j2", ".jinja", ".jinja2"}


def analisar(caminho: str, texto: str) -> tuple[list[Achado], list[Porta]]:
    extensao = PurePosixPath(caminho).suffix.lower()
    if extensao in CODIGO:
        return analisar_ts(caminho, texto)
    return analisar_marcacao(caminho, texto) if extensao in MARCACAO else ([], [])
