#!/usr/bin/env python3
"""Detectores de fragilidade em C# e Razor (as portas da API ficam em `portas_cs.py`).

Lê a árvore sintática do tree-sitter, os mesmos parsers do extrator: comentário e string não contam. O que decide quase
todo achado é a ORIGEM do valor que chega ao ponto perigoso (`FonteCs.origem`): texto fixo e configuração não são
achado; entrada do usuário é; parâmetro de método e registro do banco são candidatos, que a exposição (quem chega ali,
calculado em `seguranca.py` pelo grafo do extrator) promove ou rebaixa. Sem o compilador, o tipo de uma expressão não é
conhecido: onde ele faz falta, vale o que a sintaxe prova (declaração local, campo da classe, `using` do arquivo).
"""
from __future__ import annotations

import re
from collections import defaultdict

import lista_fechada
import regras_codigo
from estrutura_codigo import _parser
from fragilidades import (CANDIDATO, CONFIG, DESCONHECIDA, ENTRADA, FIXO, GUARDADO, NOME_ORIGEM, PARAMETRO, PROVADO,
                          Achado, de_teste, mascarar, prazo_longo)

CHAMAVEIS = ("method_declaration", "local_function_statement", "constructor_declaration", "lambda_expression",
             "anonymous_method_expression", "property_declaration", "operator_declaration")
CLASSES = ("class_declaration", "record_declaration", "struct_declaration", "record_struct_declaration",
           "interface_declaration")
LITERAIS = {"string_literal", "verbatim_string_literal", "raw_string_literal", "character_literal", "integer_literal",
            "real_literal", "boolean_literal", "null_literal", "typeof_expression", "default_expression",
            "sizeof_expression"}
# Tipos que não carregam texto: não há como pôr ataque dentro de um Guid.
_SEM_CARGA = (r"(?:System\.)?(?:u?int|u?long|u?short|s?byte|bool|decimal|double|float|Int(?:16|32|64)|Guid|DateTime|DateTimeOffset|DateOnly|"
              r"TimeOnly|TimeSpan|CancellationToken|Version|Ulid|CultureInfo|RegionInfo)\??")
RE_TIPO_SEM_CARGA = re.compile(rf"^(?:{_SEM_CARGA}|(?!byte){_SEM_CARGA}\[\]\??|(?:IEnumerable|I?List|I?(?:ReadOnly)?Collection|IReadOnlyList|HashSet)"
                               rf"<{_SEM_CARGA}>\??)$")
RE_TIPO_DE_CONFIG = re.compile(r"IOptions|IConfiguration|IConfigurationSection|\w*(?:Options|Settings|Config|Configuration|"
                               r"Configuracao|Configuracoes|Parametros|Opcoes)\??$|I(?:Web)?HostEnvironment")
RE_NOME_DE_CONFIG = re.compile(r"(?i)^_?(?:options?|opcoes|settings?|config(?:uration|uracao)?|appsettings|env(?:ironment)?|"
                               r"hostingenvironment|webhostenvironment|constants?|constantes)$|(?:options|settings|config|opcoes)$")
RE_SERVICO_INJETADO = re.compile(r"^(?:I[A-Z]\w*|ILogger<.*|\w*(?:Context|Contexto|Service|Servico|Repository|Repositorio|Client|"
                                 r"Factory|Manager|Mediator|Bus|Hub|Accessor|Provider))\??(?:<.*)?$")
RE_REQUISICAO = re.compile(
    r"^(?:this\.|base\.)?(?:\w*[cC]ontext\w*[!?]?\.(?:HttpContext[!?]?\.)?|\w*[aA]ccessor[!?]?\.HttpContext[!?]?\.|HttpContext\.|"
    r"Context\.|filterContext\.|actionContext\.)?[rR]equest[!?]?\s*(?:\[|\.(?:Query|Form|Headers|Body|BodyReader|Cookies|RouteValues|"
    r"Path|QueryString|Params|Url|InputStream|RawUrl|UserAgent|UrlReferrer|Files|ReadForm|ReadFromJson|PathParameters|"
    r"QueryStringParameters|GetDisplayUrl|GetEncodedUrl|Host|Content))|^(?:this\.)?RouteData\b|^(?:this\.)?Request\b(?=\[)")
RE_TIPO_DE_REQUISICAO = re.compile(r"(?:^|\.)I?(?:Http|HttpListener|Owin)Request(?:Base|Data|Message|Wrapper)?\??$|^I?Request\??$|APIGateway|ApplicationLoadBalancer|FunctionUrl")
RE_MAPEAMENTO = re.compile(r"^Map(Get|Post|Put|Delete|Patch|Methods)$|^(?:Get|Post|Put|Delete|Patch)$")
RE_IDENTIDADE_ASSINADA = re.compile(r"^(?:this\.)?(?:\w*[cC]ontext\w*[!?]?\.|\w*[aA]ccessor[!?]?\.HttpContext[!?]?\.)?User\b")
TIPOS_QUE_CONVERTEM = {"int", "long", "short", "decimal", "double", "float", "bool", "Guid", "DateTime", "DateTimeOffset", "DateOnly",
                       "Enum", "Int32", "Int64", "byte", "TimeSpan", "Ulid"}
RE_LEITURA = re.compile(r"^(?:Get|Find|First|Single|Last|Load|Fetch|Obter|Obtem|Obtém|Buscar?|Consultar?|Recuperar?|Carregar?|Listar?|"
                        r"Query|Read|Receive|Send|Download|ToList|ToArray|Execute)")
# o que entra sai no resultado: juntar, trocar, decodificar, mapear. Nos outros métodos, só lendo o que devolvem
RE_LEVA_O_ARGUMENTO = re.compile(r"^(?:Append\w*|Concat|Union|Insert|Replace|Prepend|Add\w*|With\w*|Combine|Join|Format|Map|Adapt|Project\w*|Pad\w+|Coalesce|IfEmpty|"
                                 r"\w*(?:Decode|Encode|Escape|Unescape|Deserialize|Serialize|Base64|GetString|GetBytes|ToArray|ToString)\w*)$")
RE_ARQUIVO_DO_SISTEMA = re.compile(r"^(?:System\.IO\.)?(?:File|FileSystem|_?fileSystem(?:\.File)?)$")
LEITURA_FIXA = {"GetManifestResourceStream", "GetManifestResourceNames", "GetResourceString", "GetTempFileName", "GetRandomFileName",
                "GetTempPath", "GetCurrentDirectory", "NewGuid", "GetExecutingAssembly", "GetEntryAssembly", "GetHashCode", "nameof",
                "GetTableName", "GetSchema", "GetViewName", "GetColumnName", "GetSchemaQualifiedTableName", "GetDefaultTableName",  # modelo do EF
                "QuoteIdentifier", "DelimitIdentifier"}  # põe o nome entre aspas e dobra as que vierem dentro
LEITURA_DE_CONFIG = {"GetSection", "GetValue", "GetConnectionString", "GetEnvironmentVariable", "GetRequiredSection"}
NEUTROS_DE_CAMINHO = frozenset({"GetFileName", "GetFileNameWithoutExtension", "GetRandomFileName", "GetExtension", "GetInvalidFileNameChars",
                                "SanitizarNome", "SanitizeFileName"})
NEUTROS_DE_HTML = frozenset({"Encode", "HtmlEncode", "Sanitize", "Sanitizar", "SanitizeHtml", "HtmlAttributeEncode", "EscapeXml"})


RE_PARECE_SQL = regras_codigo.RE_PARECE_SQL


def _t(no, src: bytes) -> str:
    return src[no.start_byte:no.end_byte].decode("utf-8", errors="replace") if no is not None else ""


def _sem_generico(nome: str) -> str:
    return re.sub(r"<.*$", "", nome, flags=re.S).strip()


class FonteCs:
    """Um arquivo C# parseado uma vez, com índice por tipo de nó e a análise de origem dos valores."""

    def __init__(self, caminho: str, texto: str, usings_globais: frozenset[str] = frozenset(), tfm: str = ""):
        self.caminho, self.texto, self.src, self.tfm = caminho, texto, texto.encode("utf-8"), tfm
        self.raiz = _parser("cs").parse(self.src).root_node
        self.usings = usings_globais | set(re.findall(r"^\s*(?:global\s+)?using\s+(?:static\s+)?([\w.]+)\s*;", texto, re.M))
        self.nos: dict[str, list] = defaultdict(list)
        pilha = [self.raiz]
        while pilha:
            no = pilha.pop()
            self.nos[no.type].append(no)
            pilha.extend(reversed(no.children))
        self._locais: dict[int, dict[str, list]] = {}
        self._trilhas: dict[tuple[int, int], tuple[int, frozenset]] = {}  # expressão → (origem, parâmetros de onde ela veio)
        self._trilha: set[str] = set()
        self._lendo: frozenset = frozenset()  # métodos do arquivo que estão sendo lidos agora
        self.conferencia = lista_fechada.EmCs(self)
        pedacos, fim = [], 0
        for c in sorted(self.nos["comment"], key=lambda n: n.start_byte):
            pedacos += [self.src[fim:c.start_byte], re.sub(rb"[^\n]", b" ", self.src[c.start_byte:c.end_byte])]
            fim = c.end_byte
        self.codigo = b"".join([*pedacos, self.src[fim:]]).decode("utf-8", errors="replace")  # comentário vira espaço

    # -------------------------------------------------- navegação
    def t(self, no) -> str:
        return _t(no, self.src)

    def linha(self, no) -> int:
        return no.start_point[0] + 1

    def ancestral(self, no, *tipos):
        no = no.parent
        while no is not None and no.type not in tipos:
            no = no.parent
        return no

    def metodo(self, no):
        """O método (ou função local) que contém o nó; a lambda de endpoint não conta como método."""
        return self.ancestral(no, "method_declaration", "local_function_statement", "constructor_declaration", "property_declaration")

    def classe(self, no):
        return self.ancestral(no, *CLASSES)

    def chamada(self, no) -> tuple[str, str]:
        """(receptor, método) de uma invocação: `a.b.C<T>(x)` → ("a.b", "C")."""
        funcao = no.child_by_field_name("function")
        if funcao is None:
            return "", ""
        if funcao.type == "member_access_expression":
            return self.t(funcao.child_by_field_name("expression")), _sem_generico(self.t(funcao.child_by_field_name("name")))
        if funcao.type == "conditional_access_expression":
            return self.t(funcao.child_by_field_name("condition")), _sem_generico(self.t(funcao).rpartition(".")[2])
        return "", _sem_generico(self.t(funcao))

    def argumentos(self, no) -> list[tuple[str, object]]:
        """[(nome ou "", valor)] dos argumentos de uma chamada ou criação."""
        lista = no.child_by_field_name("arguments") or next((c for c in no.children if c.type == "argument_list"), None)
        saida = []
        for a in (lista.children if lista is not None else []):
            if a.type == "argument" and a.named_children:
                rotulo = a.child_by_field_name("name") if any(c.type == ":" for c in a.children) else None
                saida.append((self.t(rotulo), a.named_children[-1]))
        return saida

    def argumento(self, no, indice: int, *nomes: str):
        argumentos = self.argumentos(no)
        for nome, valor in argumentos:
            if nome and nome in nomes:
                return valor
        posicionais = [v for n, v in argumentos if not n]
        return posicionais[indice] if indice < len(posicionais) else None

    def metodo_do_arquivo(self, nome: str):
        """Método ou função local declarados neste arquivo com esse nome (para seguir `callback += ValidaTudo`)."""
        return next((m for tipo in ("method_declaration", "local_function_statement") for m in self.nos[tipo]
                     if self.t(m.child_by_field_name("name")) == nome), None)

    def criacoes(self, *tipos: str):
        """(nó, tipo) de `new T(...)` e de `T x = new(...)`, com o tipo sem namespace nem genérico."""
        for no in self.nos["object_creation_expression"]:
            tipo = _sem_generico(self.t(no.child_by_field_name("type"))).split(".")[-1]
            if not tipos or tipo in tipos:
                yield no, tipo
        for no in self.nos["implicit_object_creation_expression"]:
            dono = self.ancestral(no, "variable_declaration", "property_declaration")
            tipo = _sem_generico(self.t(dono.child_by_field_name("type"))).split(".")[-1].rstrip("?") if dono is not None else ""
            if tipo and (not tipos or tipo in tipos):
                yield no, tipo

    def atribuicoes_de(self, no) -> dict[str, object]:
        """Propriedades que o inicializador de `new T { A = x }` preenche."""
        inicializador = no.child_by_field_name("initializer") or next((c for c in no.children if c.type == "initializer_expression"), None)
        return {self.t(a.child_by_field_name("left")): a.child_by_field_name("right")
                for a in (inicializador.named_children if inicializador is not None else []) if a.type == "assignment_expression"}

    def constante(self, no) -> str:
        """Texto do literal, direto ou por constante e variável com um valor só (`const int N = 1000`)."""
        if no is None:
            return ""
        if no.type != "identifier":
            return self.t(no)
        valores = self._valores_locais(self._raiz_do_escopo(no)).get(self.t(no)) or self._valor_do_campo(no, self.t(no))
        return self.t(valores[0]) if len(valores) == 1 and valores[0] is not None else self.t(no)

    def escrito_no_codigo(self, no) -> str | None:
        """PROVADO: o valor é literal (ou constante deste arquivo). CANDIDATO: vem de membro estático de outro arquivo."""
        if no is None or self.origem(no) != FIXO:
            return None
        externo = False
        for acesso in [no, *_descendentes(no, ("member_access_expression", "identifier"))]:
            texto = self.t(acesso)
            if acesso.type == "member_access_expression" and not re.search(r"Encoding\.|^Convert\b|^(?:System\.)?Text\b", texto) and \
                    (acesso.parent is None or acesso.parent.type != "invocation_expression" or
                     acesso.parent.child_by_field_name("function") != acesso):
                externo = True
        texto = self.constante(no) + self.t(no)
        for nome in re.findall(r"\b[A-Za-z_]\w*\b", self.t(no)):
            texto += " " + " ".join(self.t(v) for v in self._valores_locais(self._raiz_do_escopo(no)).get(nome, []) + self._valor_do_campo(no, nome) if v)
        tem_literal = re.search(r"\"[^\"{}]{4,}\"", texto)
        return PROVADO if tem_literal else CANDIDATO if externo else None

    def _raiz_do_escopo(self, no):
        externo, atual = None, no.parent
        while atual is not None and atual.type not in CLASSES:
            externo = atual if atual.type in CHAMAVEIS else externo
            atual = atual.parent
        return externo if externo is not None else self.raiz

    def _valor_do_campo(self, no, nome: str) -> list:
        classe = self.classe(no)
        corpo = classe.child_by_field_name("body") if classe is not None else None
        return [self.valor_declarado(d) for m in (corpo.children if corpo is not None else []) if m.type == "field_declaration"
                for d in _descendentes(m, ("variable_declarator",)) if self.t(d.child_by_field_name("name")) == nome]

    def valor_declarado(self, declarador):
        filhos = declarador.children
        igual = next((i for i, c in enumerate(filhos) if c.type == "="), None)
        return filhos[igual + 1] if igual is not None and igual + 1 < len(filhos) else None

    def atributos(self, no) -> list[str]:
        """Textos dos atributos do nó, sem os colchetes: `Authorize(Roles = "x")`."""
        return [self.t(a) for lista in no.children if lista.type == "attribute_list" for a in lista.children if a.type == "attribute"]

    def bases(self, classe) -> list[str]:
        lista = next((c for c in classe.children if c.type == "base_list"), None)
        return [self.t(c) for c in (lista.named_children if lista is not None else []) if c.type != "argument_list"]

    def parametros(self, chamavel) -> list[tuple[str, str, object]]:
        lista = chamavel.child_by_field_name("parameters") or next((c for c in chamavel.children if c.type in
                                                                    ("parameter_list", "implicit_parameter")), None)
        if lista is None:
            return []
        if lista.type in ("implicit_parameter", "identifier"):
            return [("", self.t(lista), lista)]
        return [(self.t(p.child_by_field_name("type")), self.t(p.child_by_field_name("name")), p)
                for p in lista.children if p.type == "parameter"]

    # -------------------------------------------------- de onde vem o valor
    def eh_porta(self, chamavel) -> bool:
        """O chamável recebe a requisição: action, handler de página, lambda de endpoint, hub, webmethod, Lambda da AWS."""
        if chamavel is None:
            return False
        if chamavel.type in ("lambda_expression", "anonymous_method_expression"):
            argumento = chamavel.parent
            invocacao = self.ancestral(argumento, "invocation_expression") if argumento is not None and argumento.type == "argument" else None
            return invocacao is not None and bool(RE_MAPEAMENTO.match(self.chamada(invocacao)[1]))
        if chamavel.type != "method_declaration":
            return False
        classe = self.classe(chamavel)
        if classe is None:
            return False
        nome, modificadores = self.t(chamavel.child_by_field_name("name")), {self.t(c) for c in chamavel.children if c.type == "modifier"}
        atributos = " ".join(self.atributos(chamavel))
        if "NonAction" in atributos:
            return False
        if re.search(r"\b(?:Http(?:Get|Post|Put|Delete|Patch)|WebMethod|OperationContract|Route|AcceptVerbs|LambdaFunction|"
                     r"RestApi|HttpApi)\b", atributos):
            return True
        nome_classe, bases = self.t(classe.child_by_field_name("name")), " ".join(self.bases(classe))
        tipos = " ".join(t for t, _, _ in self.parametros(chamavel))
        if "HttpTrigger" in self.t(chamavel.child_by_field_name("parameters")):
            return True
        if "static" in modificadores or "public" not in modificadores:
            devolve = self.t(chamavel.child_by_field_name("returns"))
            return ("APIGateway" in tipos and "Request" in tipos) or bool(re.search(r"\bIResult\b|\bResults<", devolve))
        if nome_classe.endswith("Controller") or "ControllerBase" in bases or re.search(r"\bController\b", bases):
            return "override" not in modificadores and "ActionFilter" not in bases
        if "PageModel" in bases:
            return bool(re.match(r"On(?:Get|Post|Put|Delete)", nome))
        return bool(re.search(r"\b(?:Hub|Endpoint(?:WithoutRequest)?)(?:<|$)", bases)) or "APIGateway" in tipos

    def _origem_do_parametro(self, tipo: str, no, chamavel, prof: int = 0, vistos: frozenset = frozenset()) -> int:
        atributos = self.t(no)[:200] if no.type == "parameter" else ""
        if RE_TIPO_SEM_CARGA.match(tipo) or self._limitado_pelo_atributo(no):
            return FIXO
        if "[FromServices]" in atributos or "[FromKeyedServices" in atributos:
            return DESCONHECIDA
        if RE_TIPO_DE_CONFIG.search(_sem_generico(tipo)) or tipo.startswith("IOptions"):
            return CONFIG
        if re.match(r"(?:\w+\.)*Claims?(?:Principal|Identity)", tipo):
            return CONFIG
        if self.eh_porta(chamavel):
            if re.search(r"\[From(?:Body|Query|Route|Form|Header)", atributos) or re.match(r"IForm|APIGateway", tipo):
                return ENTRADA
            return DESCONHECIDA if RE_SERVICO_INJETADO.match(tipo) else ENTRADA
        if chamavel.type in ("lambda_expression", "anonymous_method_expression"):
            invocacao = self.ancestral(chamavel, "invocation_expression")
            if invocacao is None:
                return DESCONHECIDA
            funcao = invocacao.child_by_field_name("function")
            if self.parametros(chamavel)[1:2] == [(tipo, self.t(no.child_by_field_name("name")), no)] and self.chamada(invocacao)[1] in ("Select", "Where"):
                return FIXO  # `itens.Select((item, indice) => …)`: o segundo é número
            if funcao is not None and funcao.type == "member_access_expression":
                return self.origem(funcao.child_by_field_name("expression"), prof=max(prof + 1, 3), vistos=vistos)
            return DESCONHECIDA
        return DESCONHECIDA if RE_SERVICO_INJETADO.match(tipo) and not tipo.startswith(("IEnumerable", "IList", "IReadOnly", "ICollection",
                                                                                       "IDictionary", "IForm")) else PARAMETRO

    def _limitado_pelo_atributo(self, no) -> bool:
        """`[AllowedValues("a", "b")]` ou `[RegularExpression(@"^\\w+$")]` no parâmetro, onde o ASP.NET recusa sozinho ou o código confere o ModelState."""
        texto = self.t(no) if no.type == "parameter" else ""
        if "AllowedValues(" not in texto and "RegularExpression(" not in texto or not re.search(r"\bApiController\b|ModelState\.IsValid|AddValidation\(", self.codigo):
            return False
        padrao = re.search(r'RegularExpression\(\s*@?"((?:[^"\\]|\\.)*)"', texto)
        return padrao is None or lista_fechada.so_nome(padrao.group(1), False, inteiro=True)

    def _valores_locais(self, escopo) -> dict[str, list]:
        """nome → valores atribuídos no escopo (declaração, atribuição, laço, `out var`, desconstrução)."""
        if escopo.id in self._locais:
            return self._locais[escopo.id]
        valores: dict[str, list] = defaultdict(list)
        pilha = [escopo]
        while pilha:
            no = pilha.pop()
            if no.type == "variable_declarator":
                valor = self.valor_declarado(no)
                nome = no.child_by_field_name("name")
                if valor is not None and nome is not None:
                    valores[self.t(nome)].append(valor)
                elif valor is not None:
                    for alvo in (n for c in no.children if c.type == "tuple_pattern" for n in c.named_children):
                        valores[self.t(alvo)].append(valor)
            elif no.type == "assignment_expression":
                esquerda = no.child_by_field_name("left")
                if esquerda is not None and (esquerda.type == "identifier" or re.fullmatch(r"[a-z_]\w*\.\w+", self.t(esquerda))):
                    valores[self.t(esquerda)].append(no.child_by_field_name("right"))
            elif no.type == "foreach_statement":
                valores[self.t(no.child_by_field_name("left"))].append(no.child_by_field_name("right"))
            elif no.type == "declaration_expression":
                invocacao = self.ancestral(no, "invocation_expression")
                if invocacao is not None:
                    valores[self.t(no.child_by_field_name("name"))].append(invocacao)
            elif no.type == "declaration_pattern":
                teste = self.ancestral(no, "is_pattern_expression", "switch_statement", "switch_expression")
                nome = no.child_by_field_name("name")
                if teste is not None and nome is not None and teste.named_children:
                    valores[self.t(nome)].append(teste.named_children[0])
            pilha.extend(c for c in no.children if c.type not in CLASSES or no is escopo)
        self._locais[escopo.id] = valores
        return valores

    def _do_membro(self, no, nome: str, prof: int, vistos: frozenset) -> int | None:
        """Campo, propriedade ou parâmetro do construtor primário da classe."""
        classe = self.classe(no)
        if classe is None:
            return None
        primario = next((c for c in classe.children if c.type == "parameter_list"), None)
        for p in (primario.children if primario is not None else []):
            if p.type == "parameter" and self.t(p.child_by_field_name("name")) == nome:
                tipo = self.t(p.child_by_field_name("type"))
                return CONFIG if RE_TIPO_DE_CONFIG.search(_sem_generico(tipo)) else DESCONHECIDA
        corpo = classe.child_by_field_name("body")
        for membro in (corpo.children if corpo is not None else []):
            if membro.type == "property_declaration" and self.t(membro.child_by_field_name("name")) == nome:
                atributos, tipo = " ".join(self.atributos(membro)), self.t(membro.child_by_field_name("type"))
                if "BindProperty" in atributos or re.search(r"\bFrom(?:Body|Query|Route|Form|Header)\b", atributos):
                    return ENTRADA
                if RE_TIPO_DE_CONFIG.search(_sem_generico(tipo)):
                    return CONFIG
                valor = membro.child_by_field_name("value")
                return self.origem(valor, prof=prof + 1, vistos=vistos) if valor is not None else DESCONHECIDA
            if membro.type == "field_declaration":
                declaracao = next((c for c in membro.children if c.type == "variable_declaration"), None)
                for d in (declaracao.children if declaracao is not None else []):
                    if d.type == "variable_declarator" and self.t(d.child_by_field_name("name")) == nome:
                        if RE_TIPO_DE_CONFIG.search(_sem_generico(self.t(declaracao.child_by_field_name("type")))):
                            return CONFIG
                        valor = self.valor_declarado(d)
                        return self.origem(valor, prof=prof + 1, vistos=vistos) if valor is not None else DESCONHECIDA
        return None

    def _do_nome(self, no, nome: str, neutros: frozenset, prof: int, vistos: frozenset) -> int:
        if nome in vistos or prof > 7:
            return DESCONHECIDA
        vistos = vistos | {nome}
        externo, chamavel = None, no.parent
        while chamavel is not None:
            if chamavel.type in CHAMAVEIS:
                for tipo, parametro, p in self.parametros(chamavel):
                    if parametro == nome:
                        if chamavel.type in ("method_declaration", "constructor_declaration", "local_function_statement"):
                            self._trilha.add(nome)
                        return self._origem_do_parametro(tipo, p, chamavel, prof, vistos)
                externo = chamavel
            if chamavel.type in CLASSES:
                break
            chamavel = chamavel.parent
        valores = self._valores_locais(externo if externo is not None else self.raiz).get(nome)
        if not valores and externo is not None and chamavel is None:  # lambda do Program.cs que usa variável de fora dela
            valores = self._valores_locais(self.raiz).get(nome)
        if valores:
            return max(self.origem(v, neutros, prof + 1, vistos) for v in valores[:6])
        do_membro = self._do_membro(no, nome, prof, vistos)
        if do_membro is not None:
            return do_membro
        if RE_NOME_DE_CONFIG.search(nome):
            return CONFIG
        return DESCONHECIDA

    def parametros_de(self, no) -> frozenset:
        """Os parâmetros do método que alimentam a expressão (depois de `origem`)."""
        if (no.start_byte, no.end_byte) not in self._trilhas:
            self.origem(no)
        return self._trilhas[(no.start_byte, no.end_byte)][1]

    def origem(self, no, neutros: frozenset = frozenset(), prof: int = 0, vistos: frozenset = frozenset()) -> int:
        """De onde vem o valor da expressão: FIXO … ENTRADA. `neutros` são as funções que tiram o risco deste uso."""
        if prof or no is None:
            return self._origem(no, neutros, prof, vistos)
        self._trilha = set()
        resultado = self._origem(no, neutros, 0, vistos)
        self._trilhas[(no.start_byte, no.end_byte)] = (resultado, frozenset(self._trilha))
        return resultado

    def _origem(self, no, neutros: frozenset, prof: int, vistos: frozenset) -> int:
        antes = set(self._trilha)
        return self._conferido(no, self._de_onde(no, neutros, prof, vistos), bool(neutros), antes)

    def _conferido(self, no, resultado: int, folga: bool, antes: set) -> int:
        """A origem depois da conferência: item de lista fechada é texto do projeto; predicado de outro arquivo deixa dúvida."""
        if no is None or resultado <= CONFIG or no.type not in ("identifier", "member_access_expression", "element_access_expression"):
            return resultado
        trilha, self._trilha = self._trilha, set()
        nivel = self.conferencia.nivel(no, self.t(no), folga)
        self._trilha = antes if nivel else trilha
        return (resultado, min(resultado, PARAMETRO), FIXO)[nivel]

    def _de_onde(self, no, neutros: frozenset, prof: int, vistos: frozenset) -> int:
        if no is None or prof > 9:
            return DESCONHECIDA
        tipo = no.type
        seguir = lambda filho: self.origem(filho, neutros, prof + 1, vistos)
        if tipo in LITERAIS:
            return FIXO
        if tipo in ("binary_expression",):
            operador = self.t(no.child_by_field_name("operator"))
            if operador in ("==", "!=", "<", ">", "<=", ">=", "&&", "||", "is"):
                return FIXO
            return max(seguir(no.child_by_field_name("left")), seguir(no.child_by_field_name("right")))
        if tipo == "interpolated_string_expression":
            valores = [next((v for v in c.named_children if not v.type.startswith("interpolation")), None)
                       for c in no.children if c.type == "interpolation"]
            return max((seguir(v) for v in valores if v is not None), default=FIXO)
        if tipo in ("parenthesized_expression", "await_expression", "postfix_unary_expression", "prefix_unary_expression",
                    "checked_expression", "ref_expression", "throw_expression"):
            return seguir(no.named_children[-1]) if no.named_children else DESCONHECIDA
        if tipo == "cast_expression":
            return FIXO if RE_TIPO_SEM_CARGA.match(self.t(no.child_by_field_name("type"))) else seguir(no.child_by_field_name("value"))
        if tipo == "as_expression":
            return seguir(no.child_by_field_name("left"))
        if tipo == "conditional_expression":
            return max(seguir(no.child_by_field_name("consequence")), seguir(no.child_by_field_name("alternative")))
        if tipo == "switch_expression":
            ramos = [r.named_children[-1] for r in no.named_children if r.type == "switch_expression_arm" and r.named_children]
            return max((seguir(r) for r in ramos if r.type != "throw_expression"), default=DESCONHECIDA)
        if tipo in ("identifier", "this_expression", "this"):
            return self._do_nome(no, self.t(no), neutros, prof, vistos) if tipo == "identifier" else DESCONHECIDA
        texto = self.t(no)
        if RE_REQUISICAO.match(texto) and not self._request_do_projeto(no):
            return ENTRADA
        if RE_IDENTIDADE_ASSINADA.match(texto):
            return CONFIG
        if tipo == "conditional_access_expression":
            return seguir(no.child_by_field_name("condition"))
        if tipo == "member_access_expression":
            return self._do_acesso(no, seguir, prof, vistos)
        if tipo == "element_access_expression":
            return seguir(no.child_by_field_name("expression"))
        if tipo == "invocation_expression":
            return self._da_invocacao(no, neutros, seguir)
        if tipo in ("object_creation_expression", "implicit_object_creation_expression", "anonymous_object_creation_expression"):
            if RE_TIPO_SEM_CARGA.match(self.t(no.child_by_field_name("type"))):
                return FIXO
            inicializador = no.child_by_field_name("initializer")
            valores = [v for _, v in self.argumentos(no)] + [a.child_by_field_name("right") for a in
                                                             (inicializador.named_children if inicializador is not None else [])
                                                             if a.type == "assignment_expression"]
            return max((seguir(v) for v in valores), default=FIXO)
        if tipo in ("collection_expression", "array_creation_expression", "implicit_array_creation_expression",
                    "initializer_expression", "collection_element", "expression_element", "spread_element"):
            return max((seguir(c) for c in no.named_children if c.type not in ("array_type", "predefined_type")), default=FIXO)
        return DESCONHECIDA

    def _request_do_projeto(self, no) -> bool:
        """`request.Path` em que `request` é comando do MediatR, DTO ou a chamada que o código monta para fora, e não a requisição que chegou."""
        while no.type != "identifier" and no.named_children:
            no = no.named_children[0]
        if self.t(no) != "request":
            return False
        if tipo := self._tipo_do_nome(no):
            return not RE_TIPO_DE_REQUISICAO.search(tipo)
        valores = self._valores_locais(self._raiz_do_escopo(no)).get("request")
        return bool(valores) and not any(re.search(r"(?:^|[.!?])Request[!?]?$", self.t(v)) for v in valores)

    def _do_acesso(self, no, seguir, prof: int, vistos: frozenset) -> int:
        base, nome = no.child_by_field_name("expression"), self.t(no.child_by_field_name("name"))
        if nome in ("Length", "Count", "HasValue", "Empty", "NewLine", "Ticks"):
            return FIXO
        if base is not None and base.type == "identifier":
            raiz = self.t(base)
            locais = self._valores_locais(self._raiz_do_escopo(base))
            criados = [v for v in locais.get(raiz, []) if "object_creation" in v.type]
            if criados:  # `var c = new X { P = v }` ou `c.P = v`: o que vale é a propriedade, não o objeto
                postos = locais.get(f"{raiz}.{nome}", []) + [a for a in (self.atribuicoes_de(v).get(nome) for v in criados) if a is not None]
                return max((seguir(v) for v in postos[:5]), default=CONFIG if RE_NOME_DE_CONFIG.search(raiz) else DESCONHECIDA)
            antes = frozenset(self._trilha)
            conhecido = self._do_nome(base, raiz, frozenset(), prof + 1, vistos)
            if raiz in self._trilha - antes:
                self._trilha = (self._trilha - {raiz}) | {f"{raiz}.{nome}"}  # a prova segue o campo, não o objeto inteiro
            if conhecido == ENTRADA and any(self._chama_metodo_do_projeto(v) for v in locais.get(raiz, [])):
                self._trilha.clear()  # `var r = Processar(modelo); r.Url`: o método pode ter conferido o valor, então não é prova
                return PARAMETRO
            if conhecido == DESCONHECIDA and raiz[:1].isupper() and not self._declarado(base, raiz):
                return FIXO  # membro estático de um tipo: constante, enum ou recurso do projeto
            if conhecido >= PARAMETRO and re.search(r"(?:^|[a-z])Id$", nome):
                return DESCONHECIDA  # quase sempre Guid ou número; sem o tipo, não se afirma
            return conhecido
        if base is not None and base.type == "predefined_type":
            return FIXO
        return seguir(base)

    def _chama_metodo_do_projeto(self, no) -> bool:
        while no is not None and no.type in ("await_expression", "parenthesized_expression", "postfix_unary_expression") and no.named_children:
            no = no.named_children[0]
        return no is not None and no.type == "invocation_expression" and self.chamada(no)[0] in ("", "this")

    def _declarado(self, no, nome: str) -> bool:
        classe = self.classe(no)
        if classe is None:
            return False
        corpo = classe.child_by_field_name("body")
        return any(m.type == "property_declaration" and self.t(m.child_by_field_name("name")) == nome
                   for m in (corpo.children if corpo is not None else []))

    def _da_invocacao(self, no, neutros: frozenset, seguir) -> int:
        receptor, nome = self.chamada(no)
        simples = receptor.split(".")[-1].rstrip("!?")
        argumentos = [v for _, v in self.argumentos(no)]
        if nome in neutros or nome in LEITURA_FIXA or (simples in TIPOS_QUE_CONVERTEM and re.match(r"(?:Try)?Parse", nome)):
            return FIXO
        if nome in LEITURA_DE_CONFIG or simples in ("Configuration", "configuration", "_configuration", "Environment"):
            return CONFIG
        funcao = no.child_by_field_name("function")
        base = funcao.child_by_field_name("expression") if funcao is not None and funcao.type == "member_access_expression" else None
        if RE_ARQUIVO_DO_SISTEMA.match(receptor) and nome.startswith(("Read", "Open")):
            caminho = seguir(argumentos[0]) if argumentos else DESCONHECIDA
            return FIXO if caminho <= CONFIG else caminho
        if nome == "ToString" and base is not None and base.type == "identifier":
            origem = seguir(base)
            return min(origem, DESCONHECIDA) if self._tipo_do_nome(base) not in ("string", "string?", "") else origem
        if simples in ("string", "String", "Path", "Uri", "Encoding", "Convert", "Regex", "JsonSerializer", "JsonConvert") or \
                receptor.endswith(("Encoding.UTF8", "Encoding.ASCII", "Encoding.Unicode")):
            return max((seguir(a) for a in argumentos), default=FIXO)
        trilha, self._trilha = self._trilha, set()
        filtrada = self.conferencia.filtra(no, bool(neutros))
        self._trilha = trilha
        if filtrada:
            return FIXO
        if nome in ("Select", "ConvertAll") and argumentos and argumentos[0].type == "lambda_expression" and \
                (corpo := argumentos[0].child_by_field_name("body")) is not None and corpo.type != "block":
            return seguir(corpo)  # `ids.Select((_, i) => $"@p{i}")`: vale o que a projeção escreve
        do_receptor = seguir(base) if base is not None else DESCONHECIDA
        if nome in ("TryGetValue", "GetValueOrDefault") and base is not None:  # vale o que o dicionário ou o cache guarda, não a chave
            return max(GUARDADO if do_receptor == DESCONHECIDA else do_receptor, seguir(argumentos[1]) if nome == "GetValueOrDefault" and len(argumentos) > 1 else FIXO)
        antes = set(self._trilha)
        dos_argumentos = max((seguir(a) for a in argumentos if a.type != "lambda_expression"), default=FIXO)
        if dos_argumentos >= PARAMETRO and not RE_LEVA_O_ARGUMENTO.match(nome) and not self._devolve_o_que_recebe(receptor, nome, argumentos):
            dos_argumentos, self._trilha = PARAMETRO, antes  # o método pode ter conferido, sorteado ou só consultado: não é prova
        if base is not None and do_receptor in (DESCONHECIDA, CONFIG) and RE_LEITURA.match(nome):
            return GUARDADO  # repositório, banco, HTTP ou mediator: o valor já estava guardado em algum lugar
        if base is None:
            return max(dos_argumentos, DESCONHECIDA)
        return max(do_receptor, dos_argumentos)

    def _devolve_o_que_recebe(self, receptor: str, nome: str, argumentos: list) -> bool:
        """`MontarCaminho(arquivo)`, deste mesmo arquivo, que devolve `Path.Combine(pasta, arquivo)`: o valor passou inteiro por ele."""
        metodo = self.metodo_do_arquivo(nome)
        if metodo is None or metodo.id in self._lendo or receptor not in ("", "this", self.t(self.classe(metodo).child_by_field_name("name")) if self.classe(metodo) is not None else ""):
            return False
        trilha, self._lendo = self._trilha, self._lendo | {metodo.id}
        try:
            entram = {p for (_, p, _), a in zip(self.parametros(metodo), argumentos) if self.origem(a, prof=1) >= PARAMETRO}
            for devolvido in self.conferencia.retornos(metodo):
                self._trilha = set()
                if self.origem(devolvido, prof=1) >= PARAMETRO and entram & {p.split(".")[0] for p in self._trilha}:
                    return True
            return False
        finally:
            self._trilha, self._lendo = trilha, self._lendo - {metodo.id}

    def origem_do_campo(self, no, campo: str) -> tuple[int, frozenset]:
        """(origem, parâmetros de onde vem) do que se entrega a um método que só lê `campo`. De `new X { A = a }` vale o que foi posto nele."""
        resultado, nomes, texto = self.origem(no), self.parametros_de(no), self.t(no)
        locais = self._valores_locais(self._raiz_do_escopo(no)) if campo else {}
        criados = [v for v in ([no] if no.type != "identifier" else locais.get(texto, [])) if campo and "object_creation" in v.type]
        if criados:
            postos = [a for v in criados if (a := self.atribuicoes_de(v).get(campo)) is not None] + locais.get(f"{texto}.{campo}", []) + \
                [a for v in criados for rotulo, a in self.argumentos(v) if campo.lower() == (rotulo or re.sub(r"\W+$", "", self.t(a)).split(".")[-1]).lower()]
            origens = [(self.origem(a), self.parametros_de(a)) for a in postos]
            maior = max((o for o, _ in origens), default=min(resultado, DESCONHECIDA))
            return maior, frozenset().union(*(ps for o, ps in origens if o == maior))
        return resultado, frozenset(f"{p}.{campo}" if campo and p == texto else p for p in nomes)

    def _tipo_local(self, no) -> str:
        """Tipo declarado (ou do `new`) da variável no começo da expressão `x.Y`."""
        nome = self.t(no).split(".")[0].rstrip("?!")
        for d in self.nos["variable_declarator"]:
            if self.t(d.child_by_field_name("name")) == nome and d.parent is not None:
                valor = self.valor_declarado(d)
                return self.t(d.parent.child_by_field_name("type")) + " " + (self.t(valor)[:60] if valor is not None else "")
        return self._tipo_do_nome(no) if no.type == "identifier" else ""

    def _tipo_do_nome(self, no) -> str:
        nome, atual = self.t(no), no.parent
        while atual is not None and atual.type not in CLASSES:
            if atual.type in CHAMAVEIS:
                for tipo, parametro, _ in self.parametros(atual):
                    if parametro == nome:
                        return tipo
            atual = atual.parent
        return ""

    def inicio(self, no, prof: int = 0) -> int:
        """Origem do COMEÇO do texto: em `$"{baseUrl}/x/{id}"` quem escolhe o servidor é `baseUrl`, não `id`."""
        return self._conferido(no, self._comeco(no, prof), True, set())

    def _comeco(self, no, prof: int) -> int:
        if no is None or prof > 6:
            return DESCONHECIDA
        if no.type == "interpolated_string_expression":
            for c in no.children:
                if c.type in ("string_content", "interpolated_string_text", "raw_string_content") and self.t(c).strip():
                    return FIXO
                if c.type == "interpolation":
                    return self.inicio(next((v for v in c.named_children if not v.type.startswith("interpolation")), None), prof + 1)
            return FIXO
        if no.type == "binary_expression" and self.t(no.child_by_field_name("operator")) == "+":
            return self.inicio(no.child_by_field_name("left"), prof + 1)
        if no.type in ("parenthesized_expression", "postfix_unary_expression", "await_expression") and no.named_children:
            return self.inicio(no.named_children[0], prof + 1)
        if no.type in ("object_creation_expression", "implicit_object_creation_expression"):
            valores = [v for _, v in self.argumentos(no)]
            if len(valores) > 1:  # new Uri(base, relativo): relativo absoluto vence a base
                return max(self.inicio(valores[0], prof + 1), self.inicio(valores[1], prof + 1))
            return self.inicio(valores[0], prof + 1) if valores else DESCONHECIDA
        if no.type == "invocation_expression":
            receptor, nome = self.chamada(no)
            argumentos = [v for _, v in self.argumentos(no)]
            if receptor in ("string", "String") and nome in ("Format", "Concat") and argumentos:
                formato = self.t(argumentos[0])
                if nome == "Format" and re.match(r'^\$?@?"\{0', formato) and len(argumentos) > 1:
                    return self.inicio(argumentos[1], prof + 1)
                return self.inicio(argumentos[0], prof + 1)
            if nome in ("Trim", "TrimEnd", "ToString", "Replace", "ToLower", "ToLowerInvariant"):
                funcao = no.child_by_field_name("function")
                return self.inicio(funcao.child_by_field_name("expression"), prof + 1) if funcao is not None and \
                    funcao.type == "member_access_expression" else self.origem(no)
            if nome in ("AddQueryString",) and argumentos:
                return self.inicio(argumentos[0], prof + 1)
        if no.type == "identifier":
            externo, atual = None, no.parent
            while atual is not None and atual.type not in CLASSES:
                externo = atual if atual.type in CHAMAVEIS else externo
                atual = atual.parent
            valores = self._valores_locais(externo if externo is not None else self.raiz).get(self.t(no))
            if valores and not any(self.t(v) == self.t(no) for v in valores):
                return max(self.inicio(v, prof + 1) for v in valores[:5])
        return self.origem(no)

    def so_nomes_do_projeto(self, no) -> bool:
        """Todo pedaço do SQL é constante, configuração ou item de lista fechada. Número, data e Guid não injetam, mas são valor: vão por parâmetro."""
        return self.origem(no) <= CONFIG and not any(self._e_valor(p) for p in self._pedacos(no))

    def _pedacos(self, no, prof: int = 0):
        """As expressões que entram no texto: `$"… {a} …" + b` → a, b, também pela variável local que guarda o texto."""
        dentro = None
        if no is None or prof > 6:
            return
        if no.type == "interpolated_string_expression":
            dentro = [v for c in no.children if c.type == "interpolation" for v in c.named_children[:3] if not v.type.startswith("interpolation")]
        elif no.type in ("binary_expression", "parenthesized_expression", "conditional_expression"):
            dentro = no.named_children[1 if no.type == "conditional_expression" else 0:]  # a condição escolhe, não entra no texto
        elif no.type == "invocation_expression" and self.chamada(no)[0] in ("string", "String"):
            dentro = [v for _, v in self.argumentos(no)]
        elif no.type == "identifier" and self.montado(no):
            dentro = self._valores_locais(self._raiz_do_escopo(no)).get(self.t(no))
        if dentro is None:
            yield no
        for parte in dentro or []:
            yield from self._pedacos(parte, prof + 1)

    def _e_valor(self, no, prof: int = 0) -> bool:
        """Número, data ou Guid: `id`, `id.ToString("N")`, `DateTime.Now`, `int.Parse(x)`, o item do laço sobre `int[]`."""
        texto = re.sub(r"\.ToString\([^()]*\)$", "", self.t(no))
        if re.match(rf"(?:{'|'.join(sorted(TIPOS_QUE_CONVERTEM - {'Enum'}))})\.", texto):
            return True
        if not re.fullmatch(r"\w+", texto) or no.type in LITERAIS or prof > 3:
            return False
        dono = no if no.type == "identifier" else next(iter(_descendentes(no, ("identifier",))), no)
        if RE_TIPO_SEM_CARGA.match(self._tipo_do_nome(dono)):
            return True
        return any(v is not None and v.type not in LITERAIS and
                   (v.parent is not None and v.parent.type == "variable_declarator" and RE_TIPO_SEM_CARGA.match(self.t(v.parent.parent.child_by_field_name("type")))
                    or self._e_valor(v, prof + 1)) for v in self._valores_locais(self._raiz_do_escopo(dono)).get(texto, []))

    def montado(self, no, prof: int = 0) -> bool:
        """O texto junta pedaços (interpolação, +, Format), direto ou pela variável local."""
        if no is None or prof > 3:
            return False
        if no.type == "interpolated_string_expression":
            return any(c.type == "interpolation" for c in no.children)
        if no.type == "binary_expression":
            return self.t(no.child_by_field_name("operator")) == "+"
        if no.type == "invocation_expression":
            return self.chamada(no) in (("string", "Format"), ("string", "Concat"), ("String", "Format"), ("String", "Concat"))
        if no.type == "identifier":
            metodo = self.metodo(no)
            valores = self._valores_locais(metodo if metodo is not None else self.raiz).get(self.t(no)) or []
            return any(self.montado(v, prof + 1) for v in valores[:5])
        return no.type == "parenthesized_expression" and bool(no.named_children) and self.montado(no.named_children[0], prof + 1)

    def contexto(self, no) -> str:
        """Texto do método que contém o nó, para procurar a guarda (IsLocalUrl, GetFullPath…)."""
        atual, alvo = no, None
        while atual is not None and atual.type not in CLASSES:
            if atual.type in CHAMAVEIS:
                alvo = atual
            atual = atual.parent
        return self.t(alvo) if alvo is not None else self.t(self.raiz)

    def nomes_ao_redor(self, no) -> str:
        """Nome da variável que recebe, do método e da classe: diz para que serve o valor."""
        partes, atual = [], no
        while atual is not None:
            if atual.type in ("variable_declarator", "method_declaration", "local_function_statement", "property_declaration", *CLASSES):
                partes.append(self.t(atual.child_by_field_name("name")))
            elif atual.type == "assignment_expression":
                partes.append(self.t(atual.child_by_field_name("left")))
            atual = atual.parent
        return " ".join(partes)

    def so_em_desenvolvimento(self, no) -> bool:
        """O nó só roda em desenvolvimento: dentro de `if (env.IsDevelopment())`, de `#if DEBUG` ou de `StartupDevelopment`."""
        atual = no
        while atual is not None:
            pai = atual.parent
            if pai is not None and pai.type in ("if_statement", "while_statement", "conditional_expression"):
                condicao_no = pai.child_by_field_name("condition")
                condicao = self.t(condicao_no)
                for nome in re.findall(r"(?<![.\w])[a-z]\w*(?![\w(.])", condicao):
                    valores = self._valores_locais(self._raiz_do_escopo(pai)).get(nome) or []
                    condicao += " " + " ".join(self.t(v)[:200] for v in valores[:2])
                no_senao = pai.child_by_field_name("alternative") == atual
                positivo = re.search(r"(?<!!)\b[\w.]*Is(?:Development|Local|Desenvolvimento)\w*\(|IsEnvironment\(\s*\"(?:Dev|Local|Homolog)|"
                                     r"EnvironmentName\s*==\s*[\w.\"]*Dev", condicao)
                negativo = re.search(r"!\s*[\w.]*(?:IsProduction|IsStaging|IsProducao)\(|EnvironmentName\s*!=\s*[\w.\"]*Prod", condicao)
                if condicao_no != atual and (positivo or negativo) and not no_senao:
                    return True
                if no_senao and re.search(r"(?<!!)\b[\w.]*IsProduction\(|!\s*[\w.]*IsDevelopment\(", condicao):
                    return True
            if atual.type == "preproc_if" and "DEBUG" in self.t(atual.child_by_field_name("condition")):
                return True
            if atual.type in CLASSES and re.search(r"Development$|^Dev", self.t(atual.child_by_field_name("name"))):
                return True
            atual = pai
        return False

    def tem_using(self, padrao: str) -> bool:
        return any(re.match(padrao, u) for u in self.usings)

    def achado(self, regra: str, no, detalhe: str, origem: int = -1, certeza: str | None = None, gravidade: str = "",
               trecho: str | None = None) -> Achado:
        if certeza is None:
            certeza = PROVADO if origem in (-1, ENTRADA) else CANDIDATO
        parametros: set[str] = set()
        if origem == PARAMETRO:
            dentro = [ps for (ini, fim), (o, ps) in self._trilhas.items() if no.start_byte <= ini and fim <= no.end_byte and o == origem]
            parametros = set().union(*dentro) if dentro else set(self._trilha)
        return Achado(regra, self.caminho, self.linha(no), trecho or self.t(no), detalhe, certeza, gravidade, origem,
                      parametros=tuple(sorted(parametros)))


# ---------------------------------------------------------------- injeção
# (motor, using que o identifica, receptor, métodos, posição do template, executa código?)
MOTORES = (
    ("RazorEngine", r"RazorEngine(?:$|\.Templating|\.Configuration|\.Compilation)", r"(?i)razor|service", {"RunCompile", "Compile", "Parse"}, 0, True),
    ("RazorLight", r"RazorLight", r"", {"CompileRenderStringAsync", "CompileRenderString"}, 1, True),
    ("RazorEngineCore", r"RazorEngineCore", r"(?i)razor|engine", {"Compile", "CompileAsync"}, 0, True),
    ("NVelocity", r"NVelocity", r"(?i)velocity|engine", {"Evaluate"}, 3, True),
    ("Scriban", r"Scriban", r"(?:^|\.)Template$", {"Parse", "ParseLiquid", "Evaluate", "EvaluateAsync"}, 0, False),
    ("DotLiquid", r"DotLiquid", r"(?:^|\.)Template$", {"Parse"}, 0, False),
    ("Fluid", r"Fluid", r"(?i)parser|FluidTemplate", {"Parse", "TryParse"}, 0, False),
    ("Handlebars.Net", r"HandlebarsDotNet", r"(?i)handlebars|^_?hbs$", {"Compile"}, 0, False),
    ("Cottle", r"Cottle", r"Document$", {"CreateDefault", "CreateCustom", "CreateNative"}, 0, False),
    ("FluentEmail", r"FluentEmail", r"", {"UsingTemplate"}, 0, True),
    ("Razor compilado em execução", r"Microsoft\.AspNetCore\.Razor\.Language", r"RazorSourceDocument$", {"Create"}, 0, True),
    ("SmartFormat", r"SmartFormat", r"(?i)smart", {"Format", "FormatInto"}, 0, False),
    ("Morestachio/Mustachio", r"Morestachio|Mustachio", r"Parser$", {"Parse", "ParseWithOptions"}, 0, False),
)
MOTORES_DE_CODIGO = (
    ("Roslyn (CSharpScript)", r"Microsoft\.CodeAnalysis", r"CSharpScript$", {"EvaluateAsync", "RunAsync", "Create"}, True),
    ("Jint", r"Jint", r"(?i)engine|jint", {"Execute", "Evaluate", "Invoke"}, False),
    ("ClearScript", r"Microsoft\.ClearScript", r"(?i)engine|v8|script", {"Execute", "Evaluate", "ExecuteCommand"}, True),
    ("PowerShell", r"System\.Management\.Automation", r"", {"AddScript", "InvokeScript"}, True),
    ("Dynamic Expresso", r"DynamicExpresso", r"(?i)interpret", {"Eval", "Parse", "ParseAsDelegate"}, False),
)
METODOS_DE_LINQ_DINAMICO = {"Where", "OrderBy", "ThenBy", "Select", "Any", "All", "GroupBy", "Count", "First", "FirstOrDefault", "SelectMany",
                            "Sum", "OrderByDescending"}


def _injecoes(f: FonteCs):
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        for motor, using, padrao, metodos, indice, executa in MOTORES:
            if nome not in metodos or not (f.tem_using(using) or re.match(using, receptor)) or not re.search(padrao, receptor):
                continue
            posicionais = [v for n, v in f.argumentos(no) if not n]
            if motor == "RazorEngine" and nome == "RunCompile" and len(posicionais) < 2:
                continue
            alvo = f.argumento(no, indice, "template", "templateSource", "content", "text", "templateContent", "source")
            if alvo is None:
                continue
            origem = f.origem(alvo)
            if origem <= CONFIG:
                continue
            poder = "roda C#/reflexão do servidor" if executa else "interpreta a linguagem do template"
            yield f.achado("template-de-entrada", no, f"{motor} ({poder}) recebe o template de: {NOME_ORIGEM[origem]}. "
                           "Confira quem grava ou envia esse texto.", origem,
                           gravidade="alta" if executa or origem >= GUARDADO else "media")
            break
        for motor, using, padrao, metodos, executa in MOTORES_DE_CODIGO:
            if nome in metodos and f.tem_using(using) and re.search(padrao, receptor):
                origem = f.origem(f.argumento(no, 0, "code", "script", "expressionText"))
                if origem > CONFIG:
                    yield f.achado("comando-do-sistema" if motor == "PowerShell" else "codigo-dinamico", no,
                                   f"{motor} executa texto vindo de: {NOME_ORIGEM[origem]}.", origem,
                                   gravidade="alta" if executa or origem == ENTRADA else "media")
        if nome in METODOS_DE_LINQ_DINAMICO and f.tem_using(r"System\.Linq\.Dynamic"):
            alvo = f.argumento(no, 0)
            if alvo is not None and "lambda" not in alvo.type and alvo.type != "anonymous_method_expression":
                origem = f.origem(alvo)
                if origem >= PARAMETRO:
                    yield f.achado("codigo-dinamico", no, f"Dynamic LINQ interpreta expressão vinda de: {NOME_ORIGEM[origem]}.", origem,
                                   gravidade="alta" if origem == ENTRADA else "media")
        if nome in ("GetType", "Load", "LoadFrom", "LoadFile", "CreateInstance", "CreateInstanceFrom") and \
                receptor.split(".")[-1] in ("Type", "Assembly", "Activator", "AssemblyLoadContext"):
            origem = f.origem(f.argumento(no, 0))
            if origem == ENTRADA:
                yield f.achado("codigo-dinamico", no, "Tipo ou assembly escolhido pelo texto da requisição.", origem)
        if nome in ("SelectNodes", "SelectSingleNode", "XPathSelectElement", "XPathSelectElements", "XPathEvaluate"):
            alvo = f.argumento(no, 0)
            origem = f.origem(alvo)
            if f.montado(alvo) and origem >= DESCONHECIDA:
                yield f.achado("ldap-xpath-concatenado", no, f"XPath montado com: {NOME_ORIGEM[origem]}.", origem,
                               gravidade="alta" if origem == ENTRADA else "media")
        if nome in ("GetItemQueryIterator", "GetItemQueryStreamIterator", "CreateDocumentQuery"):
            alvo = f.argumento(no, 0, "queryText", "sqlExpression")
            origem = f.origem(alvo)
            if alvo is not None and f.montado(alvo) and origem >= DESCONHECIDA:
                yield f.achado("nosql-concatenado", no, f"Consulta do Cosmos montada com: {NOME_ORIGEM[origem]}.", origem,
                               gravidade="alta" if origem >= GUARDADO else "media")
        if (nome == "Parse" and receptor.endswith("BsonDocument")) or (nome in ("Find", "FindAsync", "DeleteMany", "DeleteOne", "UpdateOne")
                                                                       and f.tem_using(r"MongoDB")):
            alvo = f.argumento(no, 0)
            origem = f.origem(alvo)
            if alvo is not None and f.montado(alvo) and origem >= DESCONHECIDA:
                yield f.achado("nosql-concatenado", no, f"Filtro montado com: {NOME_ORIGEM[origem]}.", origem,
                               gravidade="alta" if origem == ENTRADA else "media")
    for no in f.nos["object_creation_expression"]:
        tipo = _sem_generico(f.t(no.child_by_field_name("type"))).split(".")[-1]
        if tipo in ("JsonFilterDefinition", "BsonJavaScript", "QueryDefinition", "BsonJavaScriptWithScope"):
            alvo = f.argumento(no, 0)
            origem = f.origem(alvo)
            if f.montado(alvo) and origem >= DESCONHECIDA:
                yield f.achado("nosql-concatenado", no, f"Consulta montada com: {NOME_ORIGEM[origem]}.", origem)
        elif tipo in ("DirectorySearcher", "SearchRequest"):
            for _, alvo in f.argumentos(no):
                if f.montado(alvo) and "(" in f.t(alvo) and f.origem(alvo) >= DESCONHECIDA:
                    origem = f.origem(alvo)
                    yield f.achado("ldap-xpath-concatenado", no, f"Filtro LDAP montado com: {NOME_ORIGEM[origem]}.", origem)
        elif tipo == "XsltSettings" and "true" in [f.t(v) for _, v in f.argumentos(no)][1:2]:
            yield f.achado("codigo-dinamico", no, "XSLT com script ligado: a folha de estilo executa C#.", certeza=CANDIDATO)
        elif tipo == "Template" and f.tem_using(r"Antlr4?\.StringTemplate") and f.origem(f.argumento(no, 0)) > CONFIG:
            origem = f.origem(f.argumento(no, 0))
            yield f.achado("template-de-entrada", no, f"StringTemplate recebe o template de: {NOME_ORIGEM[origem]}.", origem)
    for no in f.nos["assignment_expression"]:
        nome = f.t(no.child_by_field_name("left")).split(".")[-1]
        direita = no.child_by_field_name("right")
        if nome in ("Filter", "Statement", "FilterExpression") and f.montado(direita) and \
                f.tem_using(r"System\.DirectoryServices|Novell|Amazon\.DynamoDB"):
            origem = f.origem(direita)
            if origem >= DESCONHECIDA:
                yield f.achado("ldap-xpath-concatenado" if nome == "Filter" else "nosql-concatenado", no,
                               f"{nome} montado com: {NOME_ORIGEM[origem]}.", origem)


RE_CRIA_COMANDO_SQL = re.compile(r"^(?:Sql|Sqlite|SQLite|Npgsql|MySql|Oracle|OleDb|Odbc|SqlCe|Fb|DB2|Snowflake|ClickHouse|Hana)"
                                 r"(?:Command|DataAdapter|Script|BatchCommand)$|^CommandDefinition$")
RE_AJUDANTE_SQL = re.compile(r"(?:Sql|Sqlite|MySql|Oracle|Db|Npgsql)Helper$|(?:^|\.)(?:SqlMapper|RelationalDatabaseFacadeExtensions|OrmLite\w+Api)$")
METODOS_DE_ORM = (
    (r"NHibernate", {"CreateQuery", "CreateSQLQuery", "CreateFilter", "CreateFilterAsync", "Delete", "DeleteAsync", "GetNamedQuery"}),
    (r"ServiceStack\.OrmLite", {"Select", "SelectAsync", "SelectLazy", "SelectNonDefaults", "Single", "SingleAsync", "Scalar", "ScalarAsync",
                                "Column", "ColumnAsync", "ColumnLazy", "ColumnDistinct", "Lookup", "Dictionary", "Exists", "SqlList", "SqlColumn",
                                "SqlScalar", "ExecuteNonQuery", "ExecuteSql"}),
    (r"Dapper|System\.Data|Microsoft\.Data|MySql|Npgsql|Oracle", {"Query", "QueryAsync", "QueryFirst", "QueryFirstAsync", "QueryFirstOrDefault",
     "QueryFirstOrDefaultAsync", "QuerySingle", "QuerySingleAsync", "QuerySingleOrDefault", "QuerySingleOrDefaultAsync", "QueryMultiple",
     "QueryMultipleAsync", "Execute", "ExecuteAsync", "ExecuteScalar", "ExecuteScalarAsync", "ExecuteReader", "ExecuteReaderAsync",
     "QueryUnbufferedAsync"}),
)
RE_NOME_DE_SQL = re.compile(r"(?i)sql|query|consulta|comando|command|where|filtro")


def _sql_de_outras_bibliotecas(f: FonteCs, no, tipo: str = "") -> tuple[object, str]:
    """(argumento com o SQL montado, onde) para o que a regra de estrutura não cobre: ORMs, ajudantes e `new(...)`."""
    if tipo:
        candidatos = [f.argumento(no, 0, "cmdText", "commandText", "selectCommandText")] if RE_CRIA_COMANDO_SQL.match(tipo) else []
        nome = f"new {tipo}"
    else:
        receptor, nome = f.chamada(no)
        ajudante = RE_AJUDANTE_SQL.search(receptor)
        simples = nome.removesuffix("Async")
        if not ajudante and not any((nome in metodos or simples in metodos) and f.tem_using(using) for using, metodos in METODOS_DE_ORM) and \
                not (nome == "ExecuteSqlCommand" and len(f.argumentos(no)) > 1):
            return None, ""
        candidatos = [v for _, v in f.argumentos(no)]
    for valor in candidatos:
        if valor is None or not f.montado(valor):
            continue
        texto = f.t(valor) + " " + " ".join(f.t(v)[:400] for v in f._valores_locais(f._raiz_do_escopo(valor)).get(f.t(valor), [])[:3])
        if tipo or RE_PARECE_SQL.search(texto) or RE_NOME_DE_SQL.search(re.sub(r"\"[^\"]*\"", "", texto)):
            return valor, nome
    return None, ""


def _sql(f: FonteCs):
    ef6 = f.tem_using(r"System\.Data\.Entity$")
    nos = [(n, "") for tipo in ("invocation_expression", "assignment_expression") for n in f.nos[tipo]] + list(f.criacoes())
    for no, tipo in nos:
        mensagem = regras_codigo._sql_montado(no, f.src, ef6) if no.type != "implicit_object_creation_expression" else None
        if mensagem:
            alvo = no.child_by_field_name("right") if no.type == "assignment_expression" else regras_codigo._primeiro_argumento(no, f.src)
            onde = mensagem.split(":")[0]
        elif no.type == "assignment_expression":
            continue
        else:
            alvo, onde = _sql_de_outras_bibliotecas(f, no, tipo)
            if alvo is None:
                continue
            onde += " com SQL montado"
        origem = f.origem(alvo)
        if origem <= CONFIG:
            continue  # nome de tabela de configuração ou constante: não é entrada
        yield f.achado("sql-concatenado", no, f"{onde}; o valor vem de: {NOME_ORIGEM[origem]}.", origem,
                       gravidade="alta" if origem >= GUARDADO else "media")


def _comandos(f: FonteCs):
    for no in f.nos["object_creation_expression"] + f.nos["invocation_expression"]:
        if no.type == "invocation_expression":
            receptor, nome = f.chamada(no)
            if not (receptor.split(".")[-1] == "Process" and re.match(r"(?:Start|Run)(?:AndForget|AndCaptureText)?(?:Async)?$", nome)):
                continue
        elif _sem_generico(f.t(no.child_by_field_name("type"))).split(".")[-1] != "ProcessStartInfo":
            continue
        argumentos = f.argumentos(no)
        nomeados = [v for n, v in argumentos if n in ("fileName", "arguments")]
        posicionais = [v for n, v in argumentos if not n]
        valores = [v for v in nomeados + posicionais[:1 if len(posicionais) == 4 else 2]
                   if "object_creation" not in v.type and "ProcessStartInfo" not in f._tipo_do_nome(v)]
        inicializador = no.child_by_field_name("initializer")
        valores += [a.child_by_field_name("right") for a in (inicializador.named_children if inicializador is not None else [])
                    if a.type == "assignment_expression" and f.t(a.child_by_field_name("left")) in ("FileName", "Arguments")]
        yield from _avaliar_comando(f, no, valores)
    for no in f.nos["assignment_expression"]:
        esquerda = no.child_by_field_name("left")
        if esquerda is not None and esquerda.type == "member_access_expression" and \
                re.search(r"(?:StartInfo|[pP]si|[iI]nfo|[pP]rocess\w*)\.(?:Arguments|FileName)$", f.t(esquerda)):
            yield from _avaliar_comando(f, no, [no.child_by_field_name("right")])


def _avaliar_comando(f: FonteCs, no, valores: list):
    origem = max((f.origem(v) for v in valores), default=FIXO)
    if origem >= PARAMETRO or (origem >= DESCONHECIDA and any(f.montado(v) for v in valores)):
        yield f.achado("comando-do-sistema", no, f"Executável ou argumento montado com: {NOME_ORIGEM[origem]}.", origem,
                       gravidade="alta" if origem >= PARAMETRO else "media")


TIPOS_QUE_DESSERIALIZAM_TUDO = {"BinaryFormatter", "NetDataContractSerializer", "SoapFormatter", "LosFormatter", "ObjectStateFormatter"}


def _desserializacao(f: FonteCs):
    for no in f.nos["object_creation_expression"]:
        tipo = _sem_generico(f.t(no.child_by_field_name("type"))).split(".")[-1]
        if tipo in TIPOS_QUE_DESSERIALIZAM_TUDO:
            yield f.achado("desserializacao-insegura", no, f"{tipo} instancia o tipo que o conteúdo pedir; não existe uso seguro com dado de "
                           "fora.")
        elif tipo == "JavaScriptSerializer" and f.argumentos(no):
            yield f.achado("desserializacao-insegura", no, "JavaScriptSerializer com TypeResolver aceita o tipo escolhido pelo JSON.")
        elif tipo in ("XmlSerializer", "DataContractSerializer") and re.search(r"Type\.GetType\(", f.t(no)):
            origem = f.origem(f.argumento(no, 0))
            yield f.achado("desserializacao-insegura", no, "O tipo a desserializar é escolhido por um nome em texto.", max(origem, DESCONHECIDA))
    for no in f.nos["member_access_expression"]:
        texto = f.t(no)
        if re.fullmatch(r"(?:\w+\.)*TypeNameHandling\.(?:All|Auto|Objects|Arrays)", texto):
            com_filtro = "SerializationBinder" in f.contexto(no)
            yield f.achado("desserializacao-insegura", no.parent if no.parent is not None and no.parent.type == "assignment_expression" else no,
                           "O JSON escolhe a classe pelo campo `$type`" + (", com SerializationBinder: confira se a lista é fechada." if com_filtro
                                                                           else "."),
                           certeza=CANDIDATO if com_filtro else PROVADO, gravidade="media" if com_filtro else "alta")
        elif re.search(r"MessagePackSerializer\.Typeless|TypelessContractlessStandardResolver", texto) and \
                (no.parent is None or no.parent.type != "member_access_expression"):
            yield f.achado("desserializacao-insegura", no, "MessagePack sem tipo fixo cria a classe que o conteúdo pedir.")


def _xml(f: FonteCs):
    antigo = bool(re.match(r"net(?:20|30|35|40|403|45|451)(?:-|$)", f.tfm))  # antes do 4.5.2 o resolvedor vinha ligado
    for no in f.nos["assignment_expression"]:
        nome, direita = f.t(no.child_by_field_name("left")).split(".")[-1], no.child_by_field_name("right")
        valor = f.t(direita)
        if (nome == "DtdProcessing" and valor.endswith("DtdProcessing.Parse")) or (nome == "ProhibitDtd" and valor == "false"):
            externo = antigo and not re.search(r"XmlResolver\s*=\s*null", f.contexto(no))
            yield f.achado("xml-com-entidade-externa", no, "DTD ligado: o XML aponta para arquivo e endereço interno." if externo else
                           "DTD ligado: entidade aninhada consome memória; com XmlResolver definido, lê arquivo e endereço interno.",
                           gravidade="alta" if externo else "media")
        elif nome == "XmlResolver" and re.search(r"XmlUrlResolver|XmlSecureResolver", valor + f._tipo_local(direita) if direita is not None and
                                                 direita.type == "identifier" else valor):
            yield f.achado("xml-com-entidade-externa", no, "O leitor busca entidade e esquema no arquivo ou URL que o próprio XML indica.")
    if antigo:
        for no, tipo in f.criacoes("XmlDocument", "XmlTextReader", "XPathDocument", "XmlDataDocument"):
            if not re.search(r"XmlResolver\s*=\s*null|ProhibitDtd\s*=\s*true|DtdProcessing\.Prohibit", f.contexto(no)):
                yield f.achado("xml-com-entidade-externa", no, f"No {f.tfm}, {tipo} resolve entidade externa por padrão.", certeza=CANDIDATO)


METODOS_HTTP = {"GetAsync", "PostAsync", "PutAsync", "DeleteAsync", "PatchAsync", "GetStringAsync", "GetStreamAsync", "GetByteArrayAsync",
                "GetFromJsonAsync", "PostAsJsonAsync", "PutAsJsonAsync", "PatchAsJsonAsync", "DeleteFromJsonAsync", "DownloadString",
                "DownloadStringAsync", "DownloadStringTaskAsync", "DownloadData", "DownloadDataTaskAsync", "DownloadFile", "DownloadFileTaskAsync",
                "UploadString", "UploadData", "OpenRead", "OpenReadTaskAsync"}
RE_CLIENTE_HTTP = re.compile(r"(?i)http|client|cliente|^wc$|webclient")
RE_GUARDA_DE_HOST = re.compile(r"\.Host\b[^;\n]{0,80}(?:==|Equals|Contains|EndsWith)|(?:Contains|IsMatch|ContainsKey)\([^;\n]{0,60}\.Host\b|"
                               r"(?i:allowed|permitid|whitelist|allowlist)\w*")


def _saida_http(f: FonteCs):
    alvos = []
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if nome in METODOS_HTTP and RE_CLIENTE_HTTP.search(receptor):
            alvos.append((no, f.argumento(no, 0, "requestUri", "address")))
        elif nome == "Create" and receptor.split(".")[-1] in ("WebRequest", "HttpWebRequest"):
            alvos.append((no, f.argumento(no, 0)))
    for no in f.nos["object_creation_expression"]:
        tipo = _sem_generico(f.t(no.child_by_field_name("type"))).split(".")[-1]
        if tipo == "HttpRequestMessage":
            alvos.append((no, f.argumento(no, 1, "requestUri")))
        elif tipo in ("RestClient", "RestClientOptions"):
            alvos.append((no, f.argumento(no, 0, "baseUrl")))
    for no, alvo in alvos:
        if alvo is None or f.argumentos(no)[0][1].type == "lambda_expression":
            continue
        origem = f.inicio(alvo)
        if origem in (ENTRADA, PARAMETRO) and not RE_GUARDA_DE_HOST.search(f.contexto(no)):
            yield f.achado("requisicao-para-url-de-entrada", no, f"O endereço chamado começa por: {NOME_ORIGEM[origem]}.", origem,
                           gravidade="alta" if origem == ENTRADA else "media")


METODOS_DE_ARQUIVO = re.compile(r"^(?:Read|Write|Append|Open|Create|Delete|Copy|Move|Replace)\w*$")
RE_GUARDA_DE_CAMINHO = re.compile(r"GetFullPath[\s\S]{0,600}StartsWith|StartsWith[\s\S]{0,600}GetFullPath|GetInvalidFileNameChars|"
                                  r"(?i:sanitiz\w*(?:file|nome|path)|IsValidFileName)")
RE_FLUXO = re.compile(r"(?:^|\.)(?:Body|\w*Stream)$|Stream\w*\([^()]*\)$|\.Open\w*\(\)$|^new \w*Stream\(|^(?:System\.IO\.)?File\.Open")  # o conteúdo, não o caminho


def _caminhos(f: FonteCs):
    alvos = []
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        simples = receptor.split(".")[-1]
        if (simples in ("File", "Directory") or re.search(r"(?i)_?fileSystem\.(?:File|Directory)$", receptor)) and METODOS_DE_ARQUIVO.match(nome):
            alvos.append((no, f.argumento(no, 0, "path", "sourceFileName")))
        elif nome in ("PhysicalFile", "SendFileAsync") or (nome in ("File", "PhysicalFile", "VirtualFile") and simples in ("Results", "TypedResults")):
            alvo = f.argumento(no, 0, "path", "physicalPath")
            tipo = (f._tipo_do_nome(alvo) or f._tipo_local(alvo)) if alvo is not None and alvo.type == "identifier" else ""
            if not re.search(r"byte\[\]|Stream|ReadOnlyMemory", tipo) and not re.search(r"(?i)bytes|stream|buffer|content|conteudo", f.t(alvo)):
                alvos.append((no, alvo))
        elif nome == "ExtractToFile" and receptor and not RE_GUARDA_DE_CAMINHO.search(f.contexto(no)) and \
                re.search(r"\b(?:FullName|Key)\b", f.contexto(no)) and not re.search(r"Path\.GetFileName\(", f.contexto(no)):
            yield f.achado("caminho-de-entrada", no, "O nome dentro do zip decide onde gravar (`../` sai da pasta): zip slip.",
                           certeza=PROVADO, gravidade="alta")
    for no in f.nos["object_creation_expression"]:
        tipo = f.t(no.child_by_field_name("type")).split(".")[-1]
        if tipo in ("FileStream", "StreamReader", "StreamWriter", "FileInfo", "DirectoryInfo", "PhysicalFileResult"):
            alvo = f.argumento(no, 0, "path", "fileName")
            if alvo is not None and not RE_FLUXO.search(f.t(alvo)) and not (alvo.type == "identifier" and "Stream" in (f._tipo_do_nome(alvo) or f._tipo_local(alvo))):
                alvos.append((no, alvo))
    conferem = {f.t(m.child_by_field_name("name")) for m in f.nos["method_declaration"] if RE_GUARDA_DE_CAMINHO.search(f.t(m))}
    for no, alvo in alvos:
        if alvo is None or RE_GUARDA_DE_CAMINHO.search(f.contexto(no)) or any(re.search(rf"(?<![\w.]){re.escape(n)}\(", f.contexto(no)) for n in conferem):
            continue
        origem = f.origem(alvo, NEUTROS_DE_CAMINHO)
        if origem in (ENTRADA, PARAMETRO):
            yield f.achado("caminho-de-entrada", no, f"O caminho é montado com: {NOME_ORIGEM[origem]}, sem `Path.GetFileName` nem conferência "
                           "da pasta base.", origem, gravidade="alta" if origem == ENTRADA else "baixa")


def _saidas_html(f: FonteCs):
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        simples = receptor.split(".")[-1]
        if nome in ("Redirect", "RedirectPermanent", "RedirectPreserveMethod", "RedirectToUrl") and simples in ("", "this", "Results", "TypedResults",
                                                                                                               "Response"):
            origem = f.inicio(f.argumento(no, 0, "url"))
            if origem in (ENTRADA, PARAMETRO) and not re.search(r"IsLocalUrl|IsWellFormedOriginalString|LocalRedirect", f.contexto(no)):
                yield f.achado("redirecionamento-aberto", no, f"O destino vem de: {NOME_ORIGEM[origem]}, sem `Url.IsLocalUrl`.", origem)
        elif nome in ("Content", "Text") and any("text/html" in f.t(v).lower() for _, v in f.argumentos(no)):
            origem = f.origem(f.argumento(no, 0, "content"), NEUTROS_DE_HTML)
            if origem >= GUARDADO:
                yield f.achado("html-sem-escape", no, f"HTML devolvido com valor de: {NOME_ORIGEM[origem]}, sem escape.", origem,
                               gravidade="alta" if origem == ENTRADA else "media")
        elif nome == "Raw" and simples == "Html":
            origem = f.origem(f.argumento(no, 0), NEUTROS_DE_HTML)
            if origem >= DESCONHECIDA:
                yield f.achado("html-sem-escape", no, f"Html.Raw desliga o escape de: {NOME_ORIGEM[origem]}.", origem, gravidade="media")
    for no in f.nos["object_creation_expression"] + f.nos["cast_expression"]:
        tipo = f.t(no.child_by_field_name("type")).split(".")[-1]
        if tipo in ("MarkupString", "HtmlString"):
            alvo = no.child_by_field_name("value") if no.type == "cast_expression" else f.argumento(no, 0)
            origem = f.origem(alvo, NEUTROS_DE_HTML)
            if origem >= DESCONHECIDA:
                yield f.achado("html-sem-escape", no, f"{tipo} desliga o escape de: {NOME_ORIGEM[origem]}.", origem, gravidade="media")


GERADORES_DE_DOCUMENTO = {"ConvertHtmlString": 0, "RenderHtmlAsPdf": 0, "RenderHtmlAsPdfAsync": 0, "SetContentAsync": 0, "ConvertToPdf": 0,
                          "GeneratePdf": 0, "GetPDF": 0, "GetByteArray": 0, "ConvertHtml": 0, "ConvertHtmlToPdf": 0, "RenderHtmlAsPdfDocument": 0,
                          "ParseXHtml": 2, "GeneratePdfFromHtml": 0}
RE_USING_DE_DOCUMENTO = r"DinkToPdf|SelectPdf|IronPdf|PuppeteerSharp|Microsoft\.Playwright|Wkhtmltopdf|iText|iTextSharp|NReco|OpenHtmlToPdf|" \
                        r"TheArtOfDev|HtmlRenderer|Syncfusion|EvoPdf|HiQPdf|Winnovative|Rotativa|WkHtmlToPdf|Haukcode"


def _documentos(f: FonteCs):
    if not f.tem_using(RE_USING_DE_DOCUMENTO):
        return
    alvos = [(no, f.argumento(no, GERADORES_DE_DOCUMENTO[f.chamada(no)[1]], "html", "htmlString")) for no in f.nos["invocation_expression"]
             if f.chamada(no)[1] in GERADORES_DE_DOCUMENTO]
    alvos += [(no, no.child_by_field_name("right")) for no in f.nos["assignment_expression"]
              if f.t(no.child_by_field_name("left")).split(".")[-1] == "HtmlContent"]
    for no, alvo in alvos:
        origem = f.origem(alvo, NEUTROS_DE_HTML)
        if alvo is not None and origem >= GUARDADO:
            yield f.achado("html-para-documento", no, f"O gerador de documento recebe HTML de: {NOME_ORIGEM[origem]}. Confira se há escape e se o "
                           "motor alcança a rede.", origem, gravidade="alta" if origem == ENTRADA else "media")


# ---------------------------------------------------------------- criptografia, TLS, identidade
RE_PARA_SENHA = re.compile(r"(?i)senha|passw|pwd|credenc")
RE_PARA_SEGREDO = re.compile(r"(?i)token|senha|passw|otp|\bpin\b|codigo(?:de)?(?:verif|valid|confirm|acesso|segur)|verificationcode|resetcode|secret|"
                             r"segredo|salt|nonce|apikey|chave(?:de)?acesso|voucher|convite")
RE_ASSINA = re.compile(r"(?i)assinat|signature|hmac|token|sign(?:ed|ing)?\b")
RE_SO_CONFERE = re.compile(r"(?i)etag|checksum|cache|fingerprint|gravatar|conteudo|contenthash|hashdo?arquivo|filehash|dedup|bucket|shard|versao")
ALGORITMOS_FRACOS = {"MD5", "SHA1", "DES", "TripleDES", "RC2", "MD5CryptoServiceProvider", "SHA1Managed", "SHA1CryptoServiceProvider",
                     "DESCryptoServiceProvider", "TripleDESCryptoServiceProvider", "RC2CryptoServiceProvider", "HMACMD5", "RIPEMD160Managed",
                     "SHA1Cng", "MD5Cng", "RIPEMD160", "HMACRIPEMD160", "TripleDESCng"}
HASHES_RAPIDOS = {"SHA256", "SHA384", "SHA512", "SHA256Managed", "SHA512Managed", "HMACSHA256", "HMACSHA512"}
RE_ALGORITMO_POR_NOME = re.compile(r"^(?:System\.Security\.Cryptography\.)?(MD5|SHA-?1|DES|3DES|TripleDES|RC2)(?:CryptoServiceProvider)?$", re.I)
CHAVES_CURTAS = {"RSA": 2048, "RSACryptoServiceProvider": 2048, "RSACng": 2048, "RSAOpenSsl": 2048, "DSA": 2048, "DSACryptoServiceProvider": 2048,
                 "DSACng": 2048}


def _numero(f: FonteCs, no) -> int | None:
    """Valor inteiro do literal ou da constante; `100_000 - 1` vale o que a conta dá."""
    texto = re.sub(r"[_\s()]", "", f.constante(no)) if no is not None else ""
    achado = re.fullmatch(r"(\d+)(?:([-+*])(\d+))?", texto)
    if not achado:
        return None
    a, operador, b = int(achado.group(1)), achado.group(2), int(achado.group(3) or 0)
    return a if not operador else a - b if operador == "-" else a + b if operador == "+" else a * b


def _criptografia(f: FonteCs):
    vistos = set()
    usos = [(no, tipo) for no, tipo in f.criacoes()]
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        simples = receptor.split(".")[-1]
        if nome in ("Create", "HashData", "HashDataAsync", "TryHashData", "HmacData", "HmacDataAsync", "CreateFromName"):
            primeiro = f.constante(f.argumento(no, 0)).strip('$@"')
            por_nome = RE_ALGORITMO_POR_NOME.match(primeiro) if simples in ("HashAlgorithm", "SymmetricAlgorithm", "CryptoConfig", "HMAC",
                                                                             "KeyedHashAlgorithm") else None
            usos.append((no, por_nome.group(1).upper().replace("-", "").replace("3DES", "TripleDES") if por_nome else simples))
        if simples in CHAVES_CURTAS and nome == "Create":
            yield from _tamanho_da_chave(f, no, simples, f.argumento(no, 0))
        if (simples == "Rfc2898DeriveBytes" and nome == "Pbkdf2") or (simples == "KeyDerivation" and nome == "Pbkdf2"):
            yield from _derivacao(f, no)
        if nome == "Encrypt" and re.search(r"(?i)rsa", receptor) and "false" in [f.constante(v) for _, v in f.argumentos(no)][1:]:
            yield f.achado("cripto-fraca", no, "RSA com preenchimento PKCS#1 v1.5: o erro de decifragem revela o conteúdo (Bleichenbacher). Use OAEP.")
    for no, tipo in f.criacoes():
        if tipo in CHAVES_CURTAS:
            yield from _tamanho_da_chave(f, no, tipo, f.argumento(no, 0))
        elif tipo == "Rfc2898DeriveBytes":
            yield from _derivacao(f, no)
    for no in f.nos["member_access_expression"]:
        texto = f.t(no)
        if re.fullmatch(r"(?:\w+\.)*HashAlgorithmName\.(?:MD5|SHA1)", texto) and not _dentro_de_comparacao(no):
            usos.append((no, texto.split(".")[-1]))
        elif re.fullmatch(r"(?:\w+\.)*CipherMode\.ECB", texto):
            yield f.achado("cripto-fraca", no, "ECB: blocos iguais cifram igual e revelam o conteúdo.", gravidade="alta")
        elif re.fullmatch(r"(?:\w+\.)*RSAEncryptionPadding\.Pkcs1", texto):
            yield f.achado("cripto-fraca", no, "RSA com preenchimento PKCS#1 v1.5: o erro de decifragem revela o conteúdo (Bleichenbacher). Use OAEP.")
    for no, tipo in usos:
        if tipo not in ALGORITMOS_FRACOS and tipo not in HASHES_RAPIDOS:
            continue
        nomes, chave = f.nomes_ao_redor(no) + " " + " ".join(f.t(v)[:60] for _, v in f.argumentos(no)), (f.linha(no), tipo)
        if chave in vistos:
            continue
        vistos.add(chave)
        if RE_PARA_SENHA.search(nomes) and not re.search(r"(?i)chave|encrypt|cript|decrypt", nomes) and "DES" not in tipo and "RC2" not in tipo:
            yield f.achado("senha-com-hash-rapido", no, f"{tipo} em código de senha.", certeza=PROVADO if tipo in ALGORITMOS_FRACOS else CANDIDATO)
        elif tipo in ALGORITMOS_FRACOS:
            confere = RE_SO_CONFERE.search(nomes) and not RE_ASSINA.search(nomes)
            grave = "DES" in tipo or "RC2" in tipo or bool(RE_ASSINA.search(nomes))
            yield f.achado("cripto-fraca", no, f"{tipo}" + (" parece só conferir igualdade de conteúdo: troque quando tocar." if confere else
                           " protege assinatura ou token." if RE_ASSINA.search(nomes) else " em uso."),
                           certeza=PROVADO if grave else CANDIDATO, gravidade="baixa" if confere else "alta" if grave else "media")
    for no in f.nos["assignment_expression"]:
        nome, direita = f.t(no.child_by_field_name("left")).split(".")[-1], no.child_by_field_name("right")
        if nome == "IV" and (re.match(r"new\s+byte\s*\[\s*\d+\s*\]\s*$", f.t(direita)) or
                             (f.origem(direita) == FIXO and re.search(r"GetBytes|new\s+byte|FromBase64|FromHex|\{|\[", f.t(direita)) and
                              not re.search(r"RandomNumberGenerator|\.GetBytes\(\s*\w*(?:iv|IV)\w*\s*\)|\.Fill\(", f.contexto(no)))):
            yield f.achado("cripto-fraca", no, "IV fixo: mensagens iguais cifram igual.", gravidade="alta")
        elif nome == "Key" and f.origem(direita) == FIXO and re.search(r"GetBytes\(\s*\$?@?\"|FromBase64String\(\s*\"|FromHexString\(\s*\"", f.t(direita)):
            yield f.achado("segredo-no-codigo", no, "Chave de cifra escrita no código.")
        elif nome == "KeySize" and (tamanho := _numero(f, direita)) is not None and tamanho in (512, 768, 1024) and \
                re.search(r"(?i)(?<!ec)(?:rsa|dsa)", f.t(no) + " " + f._tipo_local(no.child_by_field_name("left"))):
            yield f.achado("cripto-fraca", no, f"Chave assimétrica de {tamanho} bits.", gravidade="alta")
        elif nome == "IterationCount" and (total := _numero(f, direita)) is not None and total < 100_000:
            yield f.achado("senha-com-hash-rapido", no, f"PasswordHasher com {total} iterações; o OWASP pede 600.000 com SHA-256.", gravidade="media")
        elif nome == "CompatibilityMode" and re.search(r"IdentityV2$", f.t(direita)):
            yield f.achado("senha-com-hash-rapido", no, "PasswordHasher no modo do Identity 2: PBKDF2-SHA1 com 1.000 iterações.", gravidade="media")


def _tamanho_da_chave(f: FonteCs, no, tipo: str, argumento):
    tamanho = _numero(f, argumento)
    if tamanho is not None and tamanho < CHAVES_CURTAS[tipo]:
        yield f.achado("cripto-fraca", no, f"{tipo} de {tamanho} bits.", gravidade="alta")
    elif argumento is None and tipo in ("RSACryptoServiceProvider", "DSACryptoServiceProvider") and \
            re.search(r"\b(?:Export\w*|ToXmlString)\(", f.contexto(no)) and not re.search(r"\b(?:Import\w*|FromXmlString)\(", f.contexto(no)):
        yield f.achado("cripto-fraca", no, f"{tipo} sem tamanho gera chave de 1024 bits.", gravidade="alta", certeza=CANDIDATO)


def _derivacao(f: FonteCs, no):
    argumentos = f.argumentos(no)
    nomeado = next((v for n, v in argumentos if n in ("iterations", "iterationCount")), None)
    posicionais = [v for n, v in argumentos if not n]
    if nomeado is not None:
        total = _numero(f, nomeado)
    elif no.type == "invocation_expression" and f.chamada(no)[0].endswith("KeyDerivation"):
        total = _numero(f, posicionais[3]) if len(posicionais) > 3 else None
    else:
        total = next((x for x in (_numero(f, v) for v in posicionais[2:]) if x is not None), None)
        if total is None and no.type != "invocation_expression" and len(argumentos) <= 2:
            total = 1000  # construtor sem iterações: o padrão antigo
    if total is not None and total < 100_000:
        yield f.achado("senha-com-hash-rapido", no, f"PBKDF2 com {total} iterações; o OWASP pede 600.000 com SHA-256.", gravidade="media")


def _aleatorio(f: FonteCs):
    for no in f.nos["object_creation_expression"] + f.nos["member_access_expression"]:
        if (no.type == "object_creation_expression" and f.t(no.child_by_field_name("type")).split(".")[-1] == "Random") or \
                (no.type == "member_access_expression" and re.fullmatch(r"(?:System\.)?Random\.Shared", f.t(no))):
            nomes = f.nomes_ao_redor(no)
            if RE_PARA_SEGREDO.search(nomes) and not re.search(r"(?i)CancellationToken|tokenizer|TokenCount", nomes):
                culpado = next((n for n in nomes.split() if RE_PARA_SEGREDO.search(n)), "")
                yield f.achado("aleatorio-previsivel", no, f"Random usado em `{culpado}`, que tem nome de segredo.")


def _dentro_de_comparacao(no) -> bool:
    for ancestral in _subindo(no):
        if ancestral.type in ("binary_expression", "is_pattern_expression", "case_switch_label", "constant_pattern", "switch_expression_arm"):
            operador = ancestral.child_by_field_name("operator")
            return operador is None or operador.type in ("==", "!=")
        if ancestral.type not in ("parenthesized_expression", "member_access_expression", "cast_expression"):
            return False
    return False


def _so_devolve(f: FonteCs, chamavel, valor: str = "true") -> bool:
    """Todo caminho do método, função local ou lambda devolve o mesmo literal, sem lançar."""
    corpo = chamavel.child_by_field_name("body") or (chamavel.named_children[-1] if chamavel.named_children else None)
    if corpo is None:
        return False
    if corpo.type == "arrow_expression_clause":
        corpo = corpo.named_children[0]
    limpo = lambda no: re.sub(r"[()\s;]", "", f.t(no))
    if corpo.type != "block":
        return limpo(corpo) == valor
    devolucoes = {limpo(r)[len("return"):] for r in _descendentes(corpo, ("return_statement",))}
    return devolucoes == {valor} and not any(True for _ in _descendentes(corpo, ("throw_statement", "throw_expression")))


def _aceita_tudo(f: FonteCs, no, prof: int = 0) -> bool:
    if no is None or prof > 3:
        return False
    if no.type in ("lambda_expression", "anonymous_method_expression"):
        return _so_devolve(f, no)
    if "DangerousAcceptAnyServerCertificateValidator" in f.t(no):
        return True
    if no.type in ("object_creation_expression", "parenthesized_expression", "cast_expression", "implicit_object_creation_expression"):
        valores = [v for _, v in f.argumentos(no)] or no.named_children[-1:]
        return any(_aceita_tudo(f, v, prof + 1) for v in valores)
    if no.type in ("identifier", "member_access_expression"):
        nome = f.t(no).split(".")[-1]
        metodo = f.metodo_do_arquivo(nome)
        if metodo is not None:
            return _so_devolve(f, metodo)
        valores = f._valores_locais(f._raiz_do_escopo(no)).get(nome, []) if no.type == "identifier" else []
        return len(valores) == 1 and _aceita_tudo(f, valores[0], prof + 1)
    return False


def _tls(f: FonteCs):
    for no in f.nos["assignment_expression"]:
        nome, direita = f.t(no.child_by_field_name("left")).split(".")[-1], no.child_by_field_name("right")
        if re.search(r"Certificate\w*ValidationCallback$|^ServerCertificateValidator$", nome) and _aceita_tudo(f, direita):
            so_dev = f.so_em_desenvolvimento(no)
            yield f.achado("tls-sem-validacao", no, "A conferência do certificado devolve sempre verdadeiro" +
                           (", só em desenvolvimento." if so_dev else "."), gravidade="baixa" if so_dev else "alta")
        elif nome == "TrustServerCertificate" and f.t(direita) == "true" and not f.so_em_desenvolvimento(no):
            yield f.achado("tls-sem-validacao", no, "A conexão com o banco aceita qualquer certificado.", gravidade="media")
        elif nome == "EnableSsl" and f.t(direita) == "false" and not f.so_em_desenvolvimento(no):
            yield f.achado("trafego-sem-cifra", no, "Servidor de e-mail sem TLS: usuário, senha e mensagem passam abertos.")
        elif nome in ("BaseAddress", "ServiceUrl", "Authority", "BaseUrl"):
            endereco = re.search(r"\"(http://(?!localhost|127\.|\[::1\]|0\.0\.0\.0|\+|\*|host\.docker)[^\"]+)\"", f.t(direita))
            if endereco and not f.so_em_desenvolvimento(no):
                yield f.achado("trafego-sem-cifra", no, "Serviço chamado por http.", certeza=PROVADO if "." in endereco.group(1) else CANDIDATO)
    for no, tipo in f.criacoes("SslStream", "RemoteCertificateValidationCallback"):
        valores = [v for _, v in f.argumentos(no)]
        if any(_aceita_tudo(f, v) for v in (valores[2:3] if tipo == "SslStream" else valores[:1])):
            yield f.achado("tls-sem-validacao", no, "A conferência do certificado devolve sempre verdadeiro.")
    vistos = set()
    for no in f.nos["member_access_expression"]:
        achado = re.fullmatch(r"(?:\w+\.)*(?:SslProtocols|SecurityProtocolType)\.(Ssl2|Ssl3|Tls|Tls11|Default)", f.t(no))
        if achado and f.linha(no) not in vistos and not _dentro_de_comparacao(no) and \
                not re.search(r"~|&=", "".join(f.t(a)[:40] for a in list(_subindo(no))[:4] if a.type in ("prefix_unary_expression",
                                                                                                         "assignment_expression"))):
            vistos.add(f.linha(no))
            yield f.achado("tls-antigo", no, f"Habilita {achado.group(1)}.")


RE_DE_QUEM_E_O_CERTIFICADO = re.compile(r"Thumbprint|GetCertHash|\.Subject\b|SubjectName|\.Issuer\b|IssuerName|SerialNumber|GetNameInfo|RawCertData|RawData|\.Fail\(|EventsType|CustomTrustStore|"
                                        r"CustomRootTrust|\bX509Chain\b|\.Verify\(")


def _mtls(f: FonteCs):
    """O certificado do cliente que o servidor pede e não confere: aceita qualquer um, aceita a falta dele ou só olha se veio."""
    pelo_certificado = "CertificateAuthenticationDefaults" in f.codigo or f.tem_using(r"Microsoft\.AspNetCore\.Authentication\.Certificate")
    confere = bool(RE_DE_QUEM_E_O_CERTIFICADO.search(f.codigo))
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if nome == "AllowAnyClientCertificate":
            yield f.achado("mtls-sem-efeito", no, "O Kestrel aceita qualquer certificado, até um feito em casa.", certeza=CANDIDATO if confere or pelo_certificado else PROVADO,
                           gravidade="baixa" if f.so_em_desenvolvimento(no) else "alta", trecho="AllowAnyClientCertificate()")
        elif nome == "AddCertificate" and pelo_certificado and not confere:
            yield f.achado("mtls-sem-efeito", no, "Entra qualquer certificado emitido por autoridade em que o servidor confia: falta conferir de quem ele é, em `OnCertificateValidated`, ou aceitar só a "
                           "autoridade do parceiro (`CustomTrustStore`).", certeza=CANDIDATO, trecho="AddCertificate(…)")
        elif nome == "AddCertificateForwarding" and not re.search(r"UseWhen\([^;]*RemoteIpAddress[^;]*UseCertificateForwarding", f.codigo):
            yield f.achado("identidade-por-cabecalho", no, "O certificado do cliente chega por cabeçalho: confira se o proxy apaga o que vem de fora e se só ele alcança o serviço.", certeza=CANDIDATO,
                           gravidade="media", trecho="AddCertificateForwarding(…)")
    for no in f.nos["assignment_expression"]:
        esquerda, valor = f.t(no.child_by_field_name("left")), f.t(no.child_by_field_name("right"))
        nome = esquerda.split(".")[-1]
        if nome == "ClientCertificateValidation" and _aceita_tudo(f, no.child_by_field_name("right")):
            yield f.achado("mtls-sem-efeito", no, "A conferência do certificado do cliente devolve sempre verdadeiro.", gravidade="baixa" if f.so_em_desenvolvimento(no) else "alta")
        elif nome == "AllowedCertificateTypes" and re.search(r"\b(?:All|SelfSigned)\b", valor) and not confere:
            yield f.achado("mtls-sem-efeito", no, "Aceita certificado autoassinado sem conferir de quem é: qualquer um faz o próprio.", gravidade="baixa" if f.so_em_desenvolvimento(no) else "alta")
        elif nome == "RevocationMode" and valor.endswith("NoCheck") and pelo_certificado:
            yield f.achado("mtls-sem-efeito", no, "Certificado revogado continua entrando.", certeza=CANDIDATO, gravidade="baixa")
        elif nome == "CertificateValidationMode" and valor.endswith(".None"):
            do_cliente = "ClientCertificate" in esquerda
            yield f.achado("mtls-sem-efeito" if do_cliente else "tls-sem-validacao", no, f"O WCF não confere o certificado do {'cliente' if do_cliente else 'servidor'}.",
                           gravidade="baixa" if f.so_em_desenvolvimento(no) else "alta")
    for no in f.nos["member_access_expression"]:
        texto = f.t(no)
        if re.search(r"\bClientCertificateMode\.(?:Allow|Delay)Certificate$", texto) and not pelo_certificado and not re.search(r"\.ClientCertificate\b|GetClientCertificate", f.codigo):
            yield f.achado("mtls-sem-efeito", no, "Pede o certificado e deixa passar quem não manda; nada neste arquivo confere depois.", certeza=CANDIDATO, gravidade="media")
        elif re.search(r"(?:Connection|Request)\.ClientCertificate$", texto) and _so_pergunta_se_veio(f, no):
            yield f.achado("mtls-sem-efeito", no, "Só confere se veio um certificado, não de quem ele é.", certeza=CANDIDATO)


def _so_pergunta_se_veio(f: FonteCs, no) -> bool:
    """O valor só é comparado com nulo: nenhum campo dele é lido, nem ele é passado adiante."""
    dono = f.ancestral(no, "variable_declarator")
    nome = f.t(dono.child_by_field_name("name")) if dono is not None else f.t(no)
    contexto = f.contexto(no)
    if dono is not None:
        contexto = contexto.replace(f.t(dono), "")
    usos = len(re.findall(rf"(?<![\w.]){re.escape(nome)}(?!\w)", contexto))
    nulos = len(re.findall(rf"(?<![\w.]){re.escape(nome)}\s*(?:[=!]=\s*null|is\s+(?:not\s+)?null|is\s*(?:not\s*)?\{{\s*\}})|null\s*[=!]=\s*{re.escape(nome)}(?!\w)", contexto))
    return usos == nulos > 0


# Dura mais de propósito: renovação e "lembrar este aparelho". E não é sessão: licença, convite e descadastro.
RE_DURA_MAIS = re.compile(r"(?i)refresh|renov|remember|lembrar|persist|licen[sc]|invit|convite|unsubscri|descadastr")
_MINUTOS = {"Seconds": 1 / 60, "Minutes": 1, "Hours": 60, "Days": 1440, "Months": 43200, "Years": 525600}


def _minutos(f: FonteCs, no) -> float:
    """Duração de `TimeSpan.FromDays(30)`, `UtcNow.AddHours(8)` ou `new TimeSpan(30, 0, 0, 0)`; 0 quando vem de fora do código."""
    texto = f.constante(no)
    if m := re.search(r"\b(?:From|Add)(Seconds|Minutes|Hours|Days|Months|Years)\(\s*([\w.]+)\s*\)", texto):
        valor = m.group(2)
        if not valor[:1].isdigit():
            valor = next((f.t(v) for v in f._valores_locais(f._raiz_do_escopo(no)).get(valor, []) + f._valor_do_campo(no, valor) if v is not None), "")
        return float(valor) * _MINUTOS[m.group(1)] if re.fullmatch(r"\d+(?:\.\d+)?", valor) else 0
    if m := re.search(r"TimeSpan\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(,)?", texto):
        dias, horas, minutos = map(int, m.groups()[:3]) if m.group(4) else (0, int(m.group(1)), int(m.group(2)))
        return dias * 1440 + horas * 60 + minutos
    return 0


def _validade(f: FonteCs):
    """Quanto tempo vale o que se rouba: token acima de um dia, sessão acima de 30 (o teto do NIST para acesso de um fator só)."""
    alvos = []
    for no in f.nos["assignment_expression"]:
        nome, criacao = f.t(no.child_by_field_name("left")).split(".")[-1], f.ancestral(no, "object_creation_expression", "implicit_object_creation_expression")
        tipo = f.t(criacao.child_by_field_name("type")).split(".")[-1] if criacao is not None else ""
        if nome == "Expires" and (tipo == "SecurityTokenDescriptor" or not tipo and re.search(r"(?i)descriptor|tokenDesc", f.t(no.child_by_field_name("left")))):
            alvos.append((no, no.child_by_field_name("right"), "O token de acesso", 1440))
        elif nome in ("ExpireTimeSpan", "ExpiresUtc"):
            alvos.append((no, no.child_by_field_name("right"), "A sessão", 43200))
        elif nome == "TokenLifespan":
            alvos.append((no, no.child_by_field_name("right"), "O link de confirmação ou de troca de senha", 1440))
    for no, _ in f.criacoes("JwtSecurityToken"):
        if (expira := next((v for n, v in f.argumentos(no) if n == "expires"), None)) is not None:
            alvos.append((no, expira, "O token de acesso", 1440))
    for no in f.nos["invocation_expression"]:
        if f.chamada(no)[1] == "ExpirationTime" and "Jwt" in f.contexto(no):
            alvos.append((no, f.argumento(no, 0), "O token de acesso", 1440))
    for no, valor, sujeito, teto in alvos:
        minutos = _minutos(f, valor)
        chamada = f.ancestral(no, "invocation_expression")  # `Configure<TwoFactorRememberTokenProviderOptions>(o => …)`, `AddCookie("TwoFactorRememberMe", o => …)`
        nomes = f.nomes_ao_redor(no) + (f" {f.t(chamada.child_by_field_name('function'))} {f.t(f.argumento(chamada, 0))[:80]}" if chamada is not None else "")
        if minutos > teto and not RE_DURA_MAIS.search(nomes) and not f.so_em_desenvolvimento(no):
            frase, certeza, gravidade = prazo_longo(sujeito, minutos)
            yield f.achado("sessao-longa", no, frase, certeza=certeza, gravidade=gravidade, trecho=f.t(valor))


def _jwt(f: FonteCs):
    renova = re.compile(r"(?i)refresh|expir|renov|vencid")
    for no in f.nos["assignment_expression"]:
        nome, direita = f.t(no.child_by_field_name("left")).split(".")[-1], no.child_by_field_name("right")
        valor = f.t(direita)
        if valor == "false" and nome in ("RequireSignedTokens", "ValidateLifetime", "ValidateAudience", "ValidateIssuer", "RequireExpirationTime"):
            if nome in ("ValidateLifetime", "RequireExpirationTime") and renova.search(f.nomes_ao_redor(no)):
                continue  # renovação lê o token vencido de propósito
            so_dev = f.so_em_desenvolvimento(no)
            gravidade = "critica" if nome == "RequireSignedTokens" else "alta" if nome in ("ValidateLifetime", "RequireExpirationTime") else "media"
            yield f.achado("jwt-frouxo", no, {"RequireSignedTokens": "Aceita token sem assinatura: qualquer um fabrica.",
                                              "ValidateLifetime": "Token vencido continua valendo.",
                                              "RequireExpirationTime": "Aceita token sem validade.",
                                              "ValidateAudience": "Aceita token emitido para outra API do mesmo provedor.",
                                              "ValidateIssuer": "Aceita token de outro emissor que use a mesma chave."}[nome] +
                           (" Só em desenvolvimento." if so_dev else ""), gravidade="baixa" if so_dev else gravidade)
        elif nome in ("SignatureValidator", "SignatureValidatorUsingConfiguration") and re.search(r"new\s+(?:\w+\.)*(?:JwtSecurityToken|JsonWebToken)\s*\(|"
                                                                                                 r"Read(?:Jwt|JsonWeb)?Token\(", valor):
            yield f.achado("jwt-frouxo", no, "O validador só lê o token e devolve: a assinatura nunca é conferida.", gravidade="critica")
        elif nome == "RequireHttpsMetadata" and valor == "false" and not f.so_em_desenvolvimento(no):
            yield f.achado("jwt-frouxo", no, "As chaves do provedor podem vir por http: quem está na rede troca a chave.", gravidade="media")
    for no in f.nos["member_access_expression"]:
        if re.fullmatch(r"(?:\w+\.)*SecurityAlgorithms\.None", f.t(no)) and not _dentro_de_comparacao(no):
            yield f.achado("jwt-frouxo", no, "Algoritmo `none`: token sem assinatura.", gravidade="critica")
    for no, _ in f.criacoes("SymmetricSecurityKey"):
        alvo = f.argumento(no, 0)
        certeza = f.escrito_no_codigo(alvo) if "RandomNumberGenerator" not in f.contexto(no) else None
        if certeza:
            yield f.achado("segredo-no-codigo", no, "Chave que assina o JWT escrita no código: quem a tem fabrica token de qualquer usuário."
                           if certeza == PROVADO else "A chave do JWT vem de um membro estático: confira se o valor está escrito no código.",
                           certeza=certeza, gravidade="critica" if certeza == PROVADO else "alta")
    biblioteca_jwt = f.tem_using(r"JWT(?:$|\.)")
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if biblioteca_jwt and nome in ("Decode", "DecodeToObject"):
            funcao = no.child_by_field_name("function")
            base = funcao.child_by_field_name("expression") if funcao.type == "member_access_expression" else None
            cadeia = f.t(no) + (" " + " ".join(f.t(v) for v in f._valores_locais(f._raiz_do_escopo(base)).get(f.t(base), []))
                                if base is not None and base.type == "identifier" else "")
            argumentos = f.argumentos(no)
            construtor = "JwtBuilder" in cadeia or "WithSecret" in cadeia or "WithAlgorithm" in cadeia
            sem_conferir = any((n == "verify" and f.constante(v) == "false") for n, v in argumentos) or \
                (len(argumentos) >= 3 and f.constante(argumentos[2][1]) == "false") or (len(argumentos) == 1 and not construtor and
                                                                                       not receptor.endswith("Extensions")) or \
                (construtor and not re.search(r"MustVerifySignature\(\)|WithVerifySignature\(\s*true", cadeia))
            if sem_conferir and re.search(r"(?i)decoder|jwt|builder|^$|^\w+$", receptor.split("\n")[0]):
                certo = construtor or "(" not in receptor
                yield f.achado("jwt-frouxo", no, "JWT.Net lê o token sem conferir a assinatura.", gravidade="critica" if certo else "alta",
                               certeza=PROVADO if certo else CANDIDATO, trecho=f.t(no)[-160:])
        elif nome in ("ReadJwtToken", "ReadToken", "ReadJsonWebToken") and re.search(r"(?i)handler|jwt", receptor) and \
                not re.search(r"ValidateToken(?:Async)?\(|AddJwtBearer|TokenValidationParameters", f.texto):
            yield f.achado("jwt-frouxo", no, "Lê o token sem validar a assinatura; confira se decide acesso com ele.", certeza=CANDIDATO,
                           gravidade="media")


RE_COOKIE_DE_SESSAO = re.compile(r"(?i)token|session|sess[aã]o|auth|jwt|refresh|login|identidade")


def _sessao(f: FonteCs):
    for no in f.nos["assignment_expression"]:
        nome, valor = f.t(no.child_by_field_name("left")).split(".")[-1], f.t(no.child_by_field_name("right"))
        if f.so_em_desenvolvimento(no):
            continue
        if (nome == "HttpOnly" and valor == "false") or (nome == "SecurePolicy" and valor.endswith(".None")) or \
                (nome == "Secure" and valor == "false" and "Cookie" in f.contexto(no)):
            yield f.achado("cookie-fragil", no, f"{nome} = {valor}.")
        elif nome == "SameSite" and valor.endswith("SameSiteMode.None"):
            yield f.achado("cookie-fragil", no, "O cookie vai em requisição de outro site; confira se precisa e se há antiforgery.",
                           certeza=CANDIDATO)
        elif nome == "RequiredLength" and valor.isdigit() and int(valor) < 8:
            yield f.achado("senha-fraca", no, f"Senha mínima de {valor} caracteres.")
        elif nome == "ShowPII" and valor == "true":
            yield f.achado("dado-sensivel-no-log", no, "ShowPII põe o conteúdo do token no log.")
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if nome in ("PasswordSignInAsync", "CheckPasswordSignInAsync"):
            argumentos = f.argumentos(no)
            bloqueio = next((f.t(v) for n, v in argumentos if n == "lockoutOnFailure"), f.t(argumentos[-1][1]) if argumentos else "")
            if bloqueio == "false":
                yield f.achado("senha-fraca", no, "Tentativa errada não conta para bloqueio da conta.")
        elif nome == "Append" and receptor.endswith("Cookies"):
            argumentos = f.argumentos(no)
            chave = f.constante(argumentos[0][1]) if argumentos else ""
            if RE_COOKIE_DE_SESSAO.search(chave + (f.t(argumentos[0][1]) if argumentos else "")):
                yield from _opcoes_do_cookie(f, no, argumentos[2][1] if len(argumentos) > 2 else None, f"{receptor}.Append({chave}, …)", chave)
    for no, _ in f.criacoes("HttpCookie"):
        if RE_COOKIE_DE_SESSAO.search(f.constante(f.argumento(no, 0))):
            yield from _opcoes_do_cookie(f, no, no, f.t(no)[:80], f.constante(f.argumento(no, 0)))


def _opcoes_do_cookie(f: FonteCs, no, opcoes, trecho: str, nome_do_cookie: str = ""):
    """HttpOnly e Secure ligados no inicializador ou depois, na mesma variável. O cookie do token antifalsificação é feito para o script ler."""
    if opcoes is not None and opcoes.type == "identifier":
        nome = f.t(opcoes)
        criacao = next((v for v in f._valores_locais(f._raiz_do_escopo(opcoes)).get(nome, []) if "creation" in v.type), None)
        if criacao is None:
            return  # veio de fora do método: não dá para afirmar
        opcoes = criacao
    ligados = set()
    if opcoes is not None:
        ligados = {k for k, v in f.atribuicoes_de(opcoes).items() if f.t(v) not in ("false",)}
        dono = f.ancestral(opcoes, "variable_declarator")
        variavel = f.t(dono.child_by_field_name("name")) if dono is not None else ""
        if variavel:
            ligados |= set(re.findall(rf"\b{re.escape(variavel)}\??\.(HttpOnly|Secure)\s*=\s*(?!false)", f.contexto(opcoes)))
    faltam = [p for p in ("HttpOnly", "Secure") if p not in ligados and not (p == "HttpOnly" and re.search(r"(?i)xsrf|csrf|antiforgery", nome_do_cookie))]
    if faltam:
        yield f.achado("cookie-fragil", no, f"Cookie de sessão sem {' nem '.join(faltam)}" +
                       (" (confira se o web.config liga em httpCookies)." if "HttpCookie" in trecho else "."), trecho=trecho)


# ---------------------------------------------------------------- configuração da aplicação
def _aplicacao(f: FonteCs):
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        instrucao = None
        if nome == "AllowAnyOrigin":
            yield f.achado("cors-aberto", no, "Qualquer site lê as respostas; aceitável só em API pública sem cookie.", certeza=CANDIDATO,
                           trecho="AllowAnyOrigin()")
        elif nome == "SetIsOriginAllowed" and _aceita_tudo(f, f.argumento(no, 0)):
            cadeia = f.t(f.ancestral(no, "expression_statement", "lambda_expression", "local_declaration_statement") or no)
            credencial = "AllowCredentials" in cadeia
            yield f.achado("cors-aberto", no, "Aceita qualquer origem" + (" com credencial: o site do invasor age como a vítima." if credencial
                                                                         else "."), gravidade="alta" if credencial else "media",
                           trecho="SetIsOriginAllowed(_ => true)")
        elif nome == "WithOrigins" and any(f.constante(v).strip('"@') == "*" for _, v in f.argumentos(no)):
            yield f.achado("cors-aberto", no, "WithOrigins(\"*\") libera todos os sites.")
        elif nome in ("Add", "Append", "AddHeader", "AppendHeader", "TryAdd", "Set") and len(f.argumentos(no)) >= 2:
            yield from _cabecalho_cors(f, no, f.argumentos(no)[0][1], f.argumentos(no)[1][1])
        elif nome in ("UseSwagger", "UseSwaggerUI", "MapOpenApi", "MapScalarApiReference", "UseSwaggerGen", "MapGrpcReflectionService") and \
                not f.so_em_desenvolvimento(no):
            instrucao = f.t(f.ancestral(no, "expression_statement") or no)
            if "RequireAuthorization" not in instrucao and nome != "UseSwaggerUI" and nome != "MapScalarApiReference":
                yield f.achado("documentacao-exposta", no, "Publicado em todos os ambientes, até onde este arquivo mostra.", certeza=CANDIDATO,
                               trecho=f"{nome}(…)")
        elif nome in ("UseDeveloperExceptionPage", "UseDatabaseErrorPage", "UseMigrationsEndPoint", "UseBrowserLink") and \
                not f.so_em_desenvolvimento(no):
            yield f.achado("erro-exposto", no, "Página de erro com pilha, código e consulta fora do bloco de desenvolvimento.", gravidade="alta")
        elif nome == "EnableSensitiveDataLogging" and not f.so_em_desenvolvimento(no) and f.t(f.argumento(no, 0)) in ("", "true"):
            yield f.achado("dado-sensivel-no-log", no, "O EF grava no log os valores das consultas.", certeza=CANDIDATO)
        elif nome == "Clear" and re.search(r"Known(?:Networks|IPNetworks|Proxies)$", receptor):
            yield f.achado("proxy-confiado", no, "Lista de proxies apagada: aceita `X-Forwarded-*` de quem chamar.", certeza=CANDIDATO)
        elif nome.startswith("PersistKeysTo") and "ProtectKeysWith" not in f.texto:
            yield f.achado("chave-sem-protecao", no, "Chaves gravadas sem cifra.", trecho=f"{nome}(…)")
        elif nome in ("UseHangfireDashboard", "MapHangfireDashboard"):
            opcoes = re.sub(r"\s+", " ", f.t(no))
            if re.search(r"Authorization = (?:\[ ?\]|new List<\w+>\(\)|Array\.Empty|Enumerable\.Empty|null|new IDashboardAuthorizationFilter\[0\]|"
                         r"new\[\] ?\{ ?\})", opcoes):
                yield f.achado("painel-aberto", no, "Painel do Hangfire sem filtro de acesso.", trecho=f"{nome}(… Authorization vazio)")
        elif nome in ("UseElmah", "UseCrystalQuartz", "UseQuartzmin", "MapCrystalQuartz", "UseHealthChecksUI", "MapHealthChecksUI", "UseMiniProfiler",
                      "UseGlimpse", "UseRin", "UseCAPDashboard") and not f.so_em_desenvolvimento(no):
            cadeia = f.t(f.ancestral(no, "expression_statement") or no)
            if "RequireAuthorization" not in cadeia and "ResultsAuthorize" not in f.texto:
                yield f.achado("painel-aberto", no, "Painel publicado; confira quem consegue abrir.", certeza=CANDIDATO, trecho=f"{nome}(…)",
                               gravidade="media" if "Health" in nome else "alta")
        elif nome == "DisableAntiforgery":
            yield f.achado("csrf-desligado", no, "Antiforgery desligado neste endpoint.", certeza=CANDIDATO, gravidade="baixa",
                           trecho="DisableAntiforgery()")
        elif nome in ("UseDirectoryBrowser", "AddDirectoryBrowser") and nome != "AddDirectoryBrowser" and not f.so_em_desenvolvimento(no):
            yield f.achado("pasta-publicada", no, "Lista os arquivos da pasta para quem abrir a URL.")
        elif nome == "Add" and receptor.endswith("Filters") and "IgnoreAntiforgeryToken" in f.t(no):
            yield f.achado("csrf-desligado", no, "Antiforgery desligado para a aplicação inteira; importa se o login for por cookie.", certeza=CANDIDATO)
    for no in f.nos["assignment_expression"]:
        esquerda, direita = f.t(no.child_by_field_name("left")), no.child_by_field_name("right")
        nome, valor = esquerda.split(".")[-1], f.t(direita)
        if (nome in ("MaxRequestBodySize", "MaxAllowedContentLength") and valor in ("null", "int.MaxValue", "long.MaxValue")) or \
                (nome in ("MultipartBodyLengthLimit", "ValueLengthLimit", "MaxReceiveMessageSize", "MaximumReceiveMessageSize") and
                 (valor.endswith(".MaxValue") or valor == "null")):
            yield f.achado("limite-desligado", no, f"{nome} = {valor}.")
        elif nome in ("IncludeExceptionDetailInFaults", "DetailedErrors", "EnableDetailedErrors", "IncludeExceptionDetails") and valor == "true" and \
                not f.so_em_desenvolvimento(no):
            yield f.achado("erro-exposto", no, f"{nome} ligado fora do bloco de desenvolvimento.")
        elif nome in ("EnableDirectoryBrowsing", "ServeUnknownFileTypes") and valor == "true" and not f.so_em_desenvolvimento(no):
            yield f.achado("pasta-publicada", no, "Lista os arquivos da pasta." if nome == "EnableDirectoryBrowsing" else
                           "Serve arquivo de qualquer extensão, inclusive .config, .bak e .json.")
        elif nome == "FileProvider" and re.search(r"new\s+PhysicalFileProvider\(\s*(?:Directory\.GetCurrentDirectory\(\)|[\w.]*ContentRootPath|"
                                                  r"AppContext\.BaseDirectory|\"/\"|@?\"[A-Za-z]:\\\\?\")\s*\)", valor):
            yield f.achado("pasta-publicada", no, "A raiz da aplicação vira pasta pública: appsettings.json incluído.", gravidade="alta")
        elif "Access-Control-Allow-Origin" in esquerda or "AccessControlAllowOrigin" in esquerda:
            yield from _cabecalho_cors(f, no, no.child_by_field_name("left"), direita)
    for no, tipo in f.criacoes("CorsPolicyBuilder", "EnableCorsAttribute"):
        if f.constante(f.argumento(no, 0)).strip('"@') == "*":
            yield f.achado("cors-aberto", no, f"{tipo}(\"*\") libera todos os sites.")
    for no in f.nos["attribute"]:
        nome = f.t(no.child_by_field_name("name")).split(".")[-1]
        if nome in ("DisableRequestSizeLimit", "DisableRequestSizeLimitAttribute"):
            yield f.achado("limite-desligado", no, "Endpoint aceita corpo de qualquer tamanho.")
        elif nome in ("IgnoreAntiforgeryToken", "IgnoreAntiforgeryTokenAttribute") and not re.search(r"Error\w*\.cs(?:html\.cs)?$", f.caminho):
            yield f.achado("csrf-desligado", no, "Antiforgery desligado; importa se o login for por cookie.", certeza=CANDIDATO)
        elif nome == "ValidateInput" and "false" in f.t(no):
            yield f.achado("contencao-do-iis-desligada", no, "ValidateInput(false): aceita HTML e script no formulário.", certeza=CANDIDATO,
                           gravidade="media")
        elif nome == "EnableCors" and re.search(r"origins\s*:\s*\"\*\"|\(\s*\"\*\"\s*,", f.t(no)):
            yield f.achado("cors-aberto", no, "EnableCors com origem `*` libera todos os sites.")


def _cabecalho_cors(f: FonteCs, no, nome, valor):
    if not re.search(r"Access-Control-Allow-Origin|AccessControlAllowOrigin", f.t(nome) + f.constante(nome)):
        return
    texto = f.constante(valor)
    if re.search(r"\"\*\"", texto) or re.search(r"\"\*\"", f.t(valor)):
        yield f.achado("cors-aberto", no, "Cabeçalho CORS escrito à mão com `*`.", certeza=CANDIDATO)
    elif f.origem(valor) == ENTRADA and not re.search(r"Contains\(|(?i:allowed|permitid|whitelist)", f.contexto(no)):
        yield f.achado("cors-aberto", no, "Devolve a própria origem de quem chama: vale como liberar todos os sites, com credencial.", gravidade="alta")


# ---------------------------------------------------------------- o que o invasor procura e a lista comum não cobre
RE_CABECALHO_DE_IDENTIDADE = re.compile(r"(?i)^x[-_]?(?:\w+[-_])*(?:user|usuario|username|userid|login|email|role|roles|perfil|admin|tenant|tenantid|"
                                        r"cpf|cnpj|documento|account|conta|client[-_]?id|cliente[-_]?id|customer|impersonat\w*|claims?|groups?|sub)"
                                        r"(?:[-_]?(?:id|name|nome|key|code|codigo))?$")
RE_CABECALHO_DE_CERTIFICADO = re.compile(r"(?i)^(?:x-arr-clientcert|x-ssl-cert|x-ssl-client-[\w-]+|ssl-client-[\w-]+|x-client-cert[\w-]*|x-forwarded-client-cert|x-amzn-mtls-clientcert[\w-]*|client-cert(?:-chain)?)$")
RE_CABECALHO_DE_IP = re.compile(r"(?i)^(?:x-forwarded-for|x-real-ip|x-original-(?:url|for|host)|x-client-ip|true-client-ip|cf-connecting-ip)$")


def _identidade(f: FonteCs):
    usos = []
    for no in f.nos["element_access_expression"]:
        if re.search(r"Headers$", f.t(no.child_by_field_name("expression"))):
            argumento = next(_descendentes(no.child_by_field_name("subscript"), ("argument",)), None)
            usos.append((no, argumento.named_children[-1] if argumento is not None and argumento.named_children else None))
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if receptor.endswith("Headers") and nome in ("TryGetValue", "GetValues", "GetValueOrDefault", "Get", "GetCommaSeparatedValues"):
            usos.append((no, f.argumento(no, 0)))
    for no in f.nos["attribute"]:
        if re.match(r"FromHeader", f.t(no.child_by_field_name("name"))):
            literal = next(_descendentes(no, ("string_literal",)), None)
            usos.append((no, literal))
    for no, chave in usos:
        cabecalho = f.constante(chave).strip('$@"') if chave is not None else ""
        if "Response" in f.t(no)[:60]:
            continue
        if RE_CABECALHO_DE_IDENTIDADE.match(cabecalho):
            tenant = bool(re.search(r"(?i)tenant|client", cabecalho))
            yield f.achado("identidade-por-cabecalho", no, f"`{cabecalho}` vem de quem chama; confira se o serviço só é alcançado pelo gateway e se "
                           "ele apaga o cabeçalho de fora.", certeza=CANDIDATO, gravidade="media" if tenant else "alta")
        elif RE_CABECALHO_DE_CERTIFICADO.match(cabecalho):
            yield f.achado("identidade-por-cabecalho", no, f"O certificado do cliente vem do `{cabecalho}`, e certificado é público: quem chega aqui sem passar pelo proxy escreve o cabeçalho. Confira se o "
                           "proxy apaga o que vem de fora e se só ele alcança o serviço.", certeza=CANDIDATO)
        elif RE_CABECALHO_DE_IP.match(cabecalho) and re.search(r"(?i)allow|permit|whitelist|blocked|bloque|autoriz|authoriz|isinternal|interno",
                                                               f.nomes_ao_redor(no)):
            yield f.achado("proxy-confiado", no, f"Decide acesso pelo `{cabecalho}`, que quem chama escolhe.", gravidade="alta")


def _configuracao_exposta(f: FonteCs):
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if nome == "GetDebugView" or (nome == "GetEnvironmentVariables" and receptor.endswith("Environment")) or \
                (nome == "AsEnumerable" and re.search(r"(?i)configuration$|^_?config$", receptor)):
            porta = next((a for a in _subindo(no) if a.type in CHAMAVEIS and f.eh_porta(a)), None)
            if porta is not None:
                yield f.achado("configuracao-exposta", no, "O endpoint devolve a configuração inteira.", certeza=PROVADO if nome == "GetDebugView" or
                               re.search(r"return|=>|Ok\(|Json\(", f.t(porta)) else CANDIDATO)
            elif re.search(r"(?i)log|console", f.t(f.ancestral(no, "expression_statement") or no)[:80]):
                yield f.achado("dado-sensivel-no-log", no, "Todas as variáveis de ambiente ou a configuração inteira vão para o log.", gravidade="alta")




def _emails(f: FonteCs):
    """Envio em que destinatário E texto vêm de fora: serve para golpe com o domínio da empresa."""
    for metodo in f.nos["method_declaration"] + f.nos["lambda_expression"]:
        texto = f.t(metodo)
        if len(texto) > 20_000 or not re.search(r"MailMessage|SendEmail|SendGrid|MimeMessage|SmtpClient|EmailMessage|CreateSingleEmail|IsBodyHtml", texto):
            continue
        if metodo.type == "lambda_expression" and f.metodo(metodo) is not None and not f.eh_porta(metodo):
            continue
        destino = conteudo = FIXO
        onde = None
        for no in _descendentes(metodo, ("object_creation_expression", "invocation_expression", "assignment_expression", "implicit_object_creation_expression")):
            if no.type == "assignment_expression":
                nome, valor = f.t(no.child_by_field_name("left")).split(".")[-1], no.child_by_field_name("right")
                if nome in ("ToAddresses", "To"):
                    destino = max(destino, f.origem(valor))
                elif nome in ("Body", "HtmlBody", "Html", "HtmlContent", "Text"):
                    conteudo, onde = max(conteudo, f.origem(valor)), onde or no
            elif no.type == "invocation_expression":
                receptor, nome = f.chamada(no)
                if nome in ("Add", "AddTo", "AddTos") and re.search(r"(?:\bTo|ToAddresses)$|[mM](?:sg|ail|essage)", receptor) and f.argumentos(no):
                    destino = max(destino, f.origem(f.argumentos(no)[0][1]))
                elif nome == "CreateSingleEmail":
                    valores = [v for _, v in f.argumentos(no)]
                    destino, conteudo = max(destino, f.origem(valores[1]) if len(valores) > 1 else FIXO), max([conteudo] + [f.origem(v) for v in valores[3:]])
                    onde = onde or no
                elif nome in ("Send", "SendMailAsync", "SendAsync") and re.search(r"(?i)smtp", receptor) and len(f.argumentos(no)) == 4:
                    valores = [v for _, v in f.argumentos(no)]
                    destino, conteudo, onde = max(destino, f.origem(valores[1])), max(conteudo, f.origem(valores[3])), onde or no
            elif _sem_generico(f.t(no.child_by_field_name("type"))).split(".")[-1] == "MailMessage" and len(f.argumentos(no)) in (2, 4):
                valores = [v for _, v in f.argumentos(no)]
                destino = max(destino, f.origem(valores[1]))
                if len(valores) == 4:
                    conteudo, onde = max(conteudo, f.origem(valores[3])), onde or no
        if onde is not None and destino >= PARAMETRO and conteudo >= PARAMETRO:
            origem = min(destino, conteudo)
            yield f.achado("email-de-entrada", onde, f"Destinatário e corpo vêm de: {NOME_ORIGEM[origem]}. Confira se o corpo é escapado e quem pode "
                           "chamar.", origem, certeza=CANDIDATO)


def _nuvem(f: FonteCs):
    for no in f.nos["member_access_expression"]:
        texto = f.t(no)
        if re.fullmatch(r"(?:\w+\.)*S3CannedACL\.(?:PublicRead|PublicReadWrite|AuthenticatedRead)", texto):
            yield f.achado("nuvem-aberta", no, f"Objeto do S3 gravado como {texto.split('.')[-1]}: qualquer um baixa pela URL.")
        elif re.fullmatch(r"(?:\w+\.)*PublicAccessType\.(?:Blob|BlobContainer|Container)", texto):
            yield f.achado("nuvem-aberta", no, "Contêiner de blob aberto para leitura anônima.")
    for no, tipo in f.criacoes("BasicAWSCredentials", "SessionAWSCredentials"):
        origem = f.origem(f.argumento(no, 1))
        if origem == FIXO:
            yield f.achado("segredo-no-codigo", no, "Credencial da AWS escrita no código.")
        elif origem == CONFIG:
            yield f.achado("nuvem-aberta", no, "Chave fixa da AWS na configuração: não vence e vaza inteira. Na AWS, use o papel IAM da tarefa ou da "
                           "função (cadeia padrão de credenciais).", certeza=CANDIDATO, gravidade="media")
    for no, tipo in f.criacoes("GetPreSignedUrlRequest"):
        validade = f.t(f.atribuicoes_de(no).get("Expires"))
        achado = re.search(r"Add(Years|Months|Days|Hours)\(\s*(\d+)", validade)
        if achado and (achado.group(1) in ("Years", "Months") or (achado.group(1) == "Days" and int(achado.group(2)) >= 2)):
            yield f.achado("nuvem-aberta", no, f"URL assinada do S3 vale por {achado.group(2)} {achado.group(1).lower()}: quem recebe o link baixa sem login.",
                           gravidade="media")
    for no, tipo in f.criacoes("GetObjectRequest", "GetPreSignedUrlRequest", "DeleteObjectRequest"):
        chave = f.atribuicoes_de(no).get("Key")
        if chave is not None and f.origem(chave, NEUTROS_DE_CAMINHO) == ENTRADA and f.inicio(chave) == ENTRADA:
            yield f.achado("objeto-sem-dono", no, "A chave do objeto no S3 vem inteira de quem chama: dá para pedir qualquer arquivo do bucket.",
                           certeza=CANDIDATO, gravidade="alta", origem=ENTRADA)


EXCECOES_GENERICAS = {"Exception", "System.Exception", "SqlException", "DbException", "DbUpdateException", "NpgsqlException", "IOException",
                      "HttpRequestException", "NullReferenceException", "AggregateException", ""}
RESPOSTAS = {"BadRequest", "StatusCode", "Problem", "Ok", "Json", "Content", "WriteAsync", "WriteAsJsonAsync", "ObjectResult", "InternalServerError",
             "Conflict", "UnprocessableEntity", "NotFound", "Fail", "Text"}


# Nome de quem decide se a requisição passa, nas três linguagens
RE_CONFERE_ACESSO = re.compile(r"(?i)authoriz|autoriz|permiss|validat\w*(?:token|sign|api_?key|key)|valida\w*(?:token|assinatura|chave)|tokenvalid|has_?access|tem_?acesso|pode_?acessar|"
                               r"handlerequirement|authenticat|autentic|verif\w*(?:token|assinatura|signature)|canactivate|check_?(?:auth|access|token)")
RE_FALA_DE_CREDENCIAL = re.compile(r"(?i)token|api_?-?key|assinatura|signature|jwt|autentic|authenticat|autoriz|authoriz|credenc|credential")
RE_RECUSA = re.compile(r"\bResult\s*=|\bthrow\b|\bFail\(|\bForbid|\bChallenge|Unauthorized|StatusCode\s*=")


def _segue_apesar_do_erro(f: FonteCs, captura, metodo, nome_metodo: str, corpo: str):
    """Filtro que engole o erro sem recusar, e middleware que chama o próximo passo dentro do `catch`."""
    tentativa = captura.parent
    if nome_metodo in ("OnAuthorization", "OnAuthorizationAsync"):
        antes, depois = f.src[metodo.start_byte:tentativa.start_byte].decode("utf-8", "replace"), f.src[tentativa.end_byte:metodo.end_byte].decode("utf-8", "replace")
        if not RE_RECUSA.search(corpo) and not RE_RECUSA.search(antes) and (re.search(r"\breturn\b", corpo) or not RE_RECUSA.search(depois)):
            yield f.achado("autorizacao-falha-aberta", captura, f"`{nome_metodo}` engole o erro sem pôr `Result`: a requisição segue como autorizada.", trecho=corpo[:120])
    elif nome_metodo in ("Invoke", "InvokeAsync") and re.search(r"\b_?next\w*(?:\.Invoke)?\(", corpo) and \
            RE_FALA_DE_CREDENCIAL.search(f.t(f.classe(captura).child_by_field_name("name")) + f.t(tentativa.child_by_field_name("body"))):
        yield f.achado("autorizacao-falha-aberta", captura, "A conferência da credencial dá erro e o próximo passo é chamado mesmo assim. Confira se quem vem depois recusa a requisição sem usuário.",
                       certeza=CANDIDATO, trecho=corpo[:120])


def _erros(f: FonteCs):
    for captura in f.nos["catch_clause"]:
        declaracao = next((c for c in captura.children if c.type == "catch_declaration"), None)
        tipo = f.t(declaracao.child_by_field_name("type")) if declaracao is not None else ""
        nome = f.t(declaracao.child_by_field_name("name")) if declaracao is not None else ""
        metodo = f.metodo(captura)
        nome_metodo = f.t(metodo.child_by_field_name("name")) if metodo is not None else ""
        corpo = re.sub(r"\s+", " ", f.t(captura.child_by_field_name("body")))
        if metodo is not None and f.classe(captura) is not None:
            yield from _segue_apesar_do_erro(f, captura, metodo, nome_metodo, corpo)
        if RE_CONFERE_ACESSO.search(nome_metodo) and \
                re.search(r"return (?:true|Task\.FromResult\(true\)|new ValueTask<bool>\(true\)|ValueTask\.FromResult\(true\)|"
                          r"AuthenticateResult\.Success|AuthorizationResult\.Success)|\.Succeed\(", corpo):
            yield f.achado("autorizacao-falha-aberta", captura, f"`{nome_metodo}` devolve autorizado quando dá erro.", trecho=corpo[:120])
        if not nome:
            continue
        porta = next((a for a in _subindo(captura) if a.type in CHAMAVEIS and f.eh_porta(a)), None)
        responde = porta is not None or nome_metodo in ("InvokeAsync", "Invoke", "TryHandleAsync", "OnException", "OnExceptionAsync",
                                                        "HandleExceptionAsync")
        if not responde:
            continue
        for chamada in _descendentes(captura, ("invocation_expression", "object_creation_expression")):
            metodo_chamado = f.chamada(chamada)[1] if chamada.type == "invocation_expression" else \
                f.t(chamada.child_by_field_name("type")).split(".")[-1]
            if metodo_chamado not in RESPOSTAS:
                continue
            argumentos = f.t(chamada.child_by_field_name("arguments"))
            tudo = re.search(rf"\b{re.escape(nome)}\.(?:ToString\(\)|StackTrace|InnerException)|\(\s*{re.escape(nome)}\s*\)", argumentos)
            mensagem = re.search(rf"\b{re.escape(nome)}\.Message\b", argumentos)
            if tudo or (mensagem and tipo in EXCECOES_GENERICAS):
                yield f.achado("erro-exposto", chamada, "A resposta leva a pilha do erro." if tudo else
                               f"A resposta leva a mensagem de `{tipo or 'qualquer exceção'}`, que cita tabela, caminho e servidor.",
                               gravidade="media" if tudo else "baixa", certeza=PROVADO)
                break


RE_NOME_SENSIVEL = re.compile(r"(?i)^_?(?:\w*(?:senha|password|passwd|pwd)|\w*secret|segredo|(?:access|refresh|bearer|auth|id)_?token|token|jwt|"
                              r"authorization|api_?key|chave_?api|cvv|cvc|numero_?cart[aã]o|card_?number|connection_?string|private_?key)$")
METODOS_DE_LOG = re.compile(r"^(?:Log(?:Trace|Debug|Information|Warning|Error|Critical)?|Information|Warning|Error|Debug|Fatal|Verbose|Info|Warn|"
                            r"WriteLine|Trace)$")


def _registros(f: FonteCs):
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if not METODOS_DE_LOG.match(nome) or not (re.match(r"Log[A-Z]", nome) or re.search(r"(?i)log|console|trace", receptor)):
            continue
        for alvo in _descendentes(no, ("identifier",)):
            texto = f.t(alvo)
            pai = alvo.parent
            if not RE_NOME_SENSIVEL.match(texto) or (pai is not None and pai.type == "member_access_expression" and
                                                     pai.child_by_field_name("expression") == alvo):
                continue
            if texto == nome or f._tipo_do_nome(alvo) == "CancellationToken" or (texto.lower() == "token" and "ancellation" in f.contexto(no)[:400]):
                continue
            yield f.achado("dado-sensivel-no-log", no, f"`{texto}` vai para o log.", certeza=PROVADO)
            break


def _log_forjado(f: FonteCs):
    """Texto da requisição montado dentro da mensagem de log. Um por arquivo: o conserto é a saída em JSON, não linha a linha."""
    if re.search(r"AddJsonConsole|CompactJsonFormatter|JsonFormatter|EcsTextFormatter", f.codigo):
        return
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if METODOS_DE_LOG.match(nome) and (re.match(r"Log[A-Z]", nome) or re.search(r"(?i)log|console|trace", receptor)):
            montado = next((v for _, v in f.argumentos(no) if f.montado(v)), None)
            if montado is not None and f.origem(montado) == ENTRADA and not re.search(r"Replace\([^)]{0,20}\\[rn]|ReplaceLineEndings|IsControl", f.contexto(no)):
                yield f.achado("log-forjado", no, "A mensagem leva texto da requisição como veio.", certeza=CANDIDATO)
                return


RE_TRATA_FORMULA = re.compile(r"(?i)InjectionOptions|f[oó]rmula|(?:sanitiz|neutraliz|escap|limpa)\w*(?:csv|c[eé]lula|cell|campo|planilha|excel)|'='\s*(?:or|,)|\"=\+-@|\[=\+")


def _planilha(f: FonteCs):
    for no in f.nos["assignment_expression"]:
        nome = f.t(no.child_by_field_name("left")).split(".")[-1]
        if nome in ("FormulaA1", "FormulaR1C1", "Formula") and (origem := f.origem(no.child_by_field_name("right"))) >= PARAMETRO:
            yield f.achado("formula-em-planilha", no, f"A célula recebe como fórmula um texto que vem de: {NOME_ORIGEM[origem]}.", origem, certeza=CANDIDATO, gravidade="alta" if origem == ENTRADA else "")
    if RE_TRATA_FORMULA.search(f.codigo):
        return
    escritor = next((no for no, _ in f.criacoes("CsvWriter")), None) if f.tem_using(r"CsvHelper") else None
    a_mao = next((no for no in f.nos["string_literal"] if re.fullmatch(r"\"(?:text|application)/(?:csv|comma-separated-values)[^\"]*\"", f.t(no))), None)
    if escritor is not None:
        yield f.achado("formula-em-planilha", escritor, "O CsvHelper grava a fórmula como veio (`InjectionOptions` começa em `None`). Confira se alguma coluna leva texto digitado por alguém.", certeza=CANDIDATO)
    elif a_mao is not None and re.search(r"\bAppend(?:Line|Join|Format)?\(|[sS]tring\.Join\(|\bWriteLine(?:Async)?\(", f.codigo):
        yield f.achado("formula-em-planilha", a_mao, "CSV montado à mão, sem tratar texto que começa com `=`, `+`, `-` ou `@`. Confira se alguma coluna leva texto digitado por alguém.", certeza=CANDIDATO)


RE_LISTA_FECHADA = re.compile(r"(?i)\.Contains(?:Key)?\(|TryGetValue|\bswitch\b|allowed|permitid|whitelist|allowlist|Sieve\(")


RE_USA_A_PROPRIEDADE = re.compile(r"\bExpression\.|OrderBy|ThenBy|\.Where\(|[GS]etValue\(")  # ler um atributo da propriedade não mostra nem muda dado


def _filtro_do_cliente(f: FonteCs):
    """O nome do campo por onde filtrar ou ordenar vem de quem chama, e com ele a coluna que a resposta esconde."""
    vistos = set()
    for no in f.nos["attribute"]:
        nome, texto = _sem_generico(f.t(no.child_by_field_name("name"))).split(".")[-1].removesuffix("Attribute"), f.t(no)
        if nome == "EnableQuery" and nome not in vistos and not re.search(r"Allowed\w+\s*=|MaxNodeCount", texto):
            vistos.add(nome)
            yield f.achado("filtro-do-cliente", no, "OData aberto a qualquer opção: `$filter` e `$orderby` alcançam toda propriedade do EDM, inclusive as de `$expand`. Confira se há campo que não deveria sair e se "
                           "há limite de página.", certeza=CANDIDATO)
        elif nome in ("UseFiltering", "UseSorting") and nome not in vistos and not re.search(r"<|typeof|Type\s*=|Scope\s*=", texto):
            vistos.add(nome)
            yield f.achado("filtro-do-cliente", no, "O HotChocolate monta o filtro com todas as propriedades da entidade, inclusive as que o tipo de saída esconde. Informe um tipo de filtro só com as que a tela usa.",
                           certeza=CANDIDATO)
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if re.fullmatch(r"Apply(?:Filtering|Ordering|FilteringOrderingPaging|FilteringAndOrdering|OrderingAndPaging)|Gridify(?:Queryable|Async)?", nome) and f.tem_using(r"Gridify") and \
                len(f.argumentos(no)) < 2 and "Mapper" not in f.codigo and "Gridify" not in vistos:
            vistos.add("Gridify")
            yield f.achado("filtro-do-cliente", no, "O Gridify sem mapeador aceita filtrar por qualquer propriedade da entidade.", certeza=CANDIDATO)
            continue
        campo = f.argumento(no, 1) if nome in ("Property", "PropertyOrField") and receptor.split(".")[-1] in ("EF", "Expression") else \
            f.argumento(no, 0) if nome == "GetProperty" and receptor.startswith("typeof(") and RE_USA_A_PROPRIEDADE.search(f.contexto(no)) else None
        if campo is not None and (origem := f.origem(campo)) >= PARAMETRO and not RE_LISTA_FECHADA.search(f.contexto(no)):
            yield f.achado("filtro-do-cliente", no, f"O nome da propriedade vem de: {NOME_ORIGEM[origem]}, sem lista fechada neste método.", origem, certeza=CANDIDATO)


def _comparacoes(f: FonteCs):
    segredo = re.compile(r"(?i)(?:signature|assinatura|hmac|api_?key|chave_?(?:api|acesso)|secret|segredo)$")
    mestra = re.compile(r"(?i)^_?\w*(?:senha|password|passwd|pwd|api_?key|secret|segredo|token|pin)$")
    pares = [(no, no.child_by_field_name("left"), no.child_by_field_name("right")) for no in f.nos["binary_expression"]
             if f.t(no.child_by_field_name("operator")) == "=="]
    for no in f.nos["invocation_expression"]:
        funcao, valor = no.child_by_field_name("function"), f.argumento(no, 0)
        if f.chamada(no)[1] == "Equals" and funcao.type == "member_access_expression" and valor is not None:
            pares.append((no, funcao.child_by_field_name("expression"), valor))
    for no, a, b in pares:
        for lado, outro in ((a, b), (b, a)):
            if lado is None or outro is None or outro.type not in ("string_literal", "verbatim_string_literal"):
                continue
            literal = f.t(outro).strip('@"')
            if mestra.match(f.t(lado).split(".")[-1].rstrip("!?")) and len(literal) >= 4 and re.search(r"[\d\W]|[a-z][A-Z]", literal) and \
                    not re.match(r"(?i)^(?:bearer|basic|null|undefined|\*+|<.*>|\{.*\})$", literal):
                yield f.achado("segredo-no-codigo", no, "Compara com senha ou chave escrita no código: quem lê o repositório entra.",
                               trecho=f"{f.t(lado)} == \"{mascarar(literal)}\"")
    for no in f.nos["binary_expression"]:
        if f.t(no.child_by_field_name("operator")) not in ("==", "!="):
            continue
        lados = [no.child_by_field_name("left"), no.child_by_field_name("right")]
        nomes = [f.t(x).split(".")[-1].strip("()!") for x in lados]
        if any(segredo.search(n) for n in nomes) and all(x is not None and x.type not in LITERAIS for x in lados) and \
                not any(n in ("Empty", "null") or n[:1].isdigit() for n in nomes) and "FixedTimeEquals" not in f.contexto(no):
            yield f.achado("comparacao-de-segredo", no, "Comparação que para no primeiro caractere diferente.", certeza=CANDIDATO)


RE_REPETICAO_ANINHADA = re.compile(r"\((?:\?:)?(?:[^()\\]|\\.)*[+*](?:[^()\\]|\\.)*\)[+*{]|\(\.\*\)[+*]|\((?:[^()|\\]|\\.)+\|(?:[^()|\\]|\\.)+\)[+*]\$?$")


def _expressoes_regulares(f: FonteCs):
    if "REGEX_DEFAULT_MATCH_TIMEOUT" in f.texto:
        return
    for no in f.nos["object_creation_expression"] + f.nos["invocation_expression"]:
        if no.type == "object_creation_expression":
            if f.t(no.child_by_field_name("type")).split(".")[-1] != "Regex":
                continue
            padrao = f.argumento(no, 0, "pattern")
        else:
            receptor, nome = f.chamada(no)
            if receptor.split(".")[-1] != "Regex" or nome not in ("IsMatch", "Match", "Matches", "Replace", "Split"):
                continue
            padrao = f.argumento(no, 1, "pattern")
        texto = f.t(no)
        if padrao is None or re.search(r"TimeSpan|NonBacktracking|matchTimeout", texto):
            continue
        origem = f.origem(padrao, frozenset({"Escape"}))
        if origem == ENTRADA:
            yield f.achado("regex-catastrofica", no, "O usuário escreve a expressão regular.", origem, gravidade="alta")
        elif origem == FIXO and padrao.type in LITERAIS and RE_REPETICAO_ANINHADA.search(f.t(padrao)):
            yield f.achado("regex-catastrofica", no, "Repetição dentro de repetição, sem tempo limite.", certeza=CANDIDATO)


def _uploads(f: FonteCs):
    for metodo in f.nos["method_declaration"] + f.nos["lambda_expression"]:
        arquivos = [nome for tipo, nome, _ in f.parametros(metodo) if re.match(r"IFormFile|IFormFileCollection|List<IFormFile>|HttpPostedFile", tipo)]
        if not arquivos or not f.eh_porta(metodo):
            continue
        corpo = f.t(metodo)
        if re.search(r"CopyTo|OpenReadStream|SaveAs|InputStream", corpo) and \
                not re.search(r"\.Length\s*(?:>|<|==)|ContentType|GetExtension|(?i:valid\w*\()|RequestSizeLimit", corpo):
            yield f.achado("upload-sem-controle", metodo.child_by_field_name("name") or metodo, "Recebe arquivo e não confere tamanho, extensão nem tipo "
                           "neste método.", certeza=CANDIDATO)


def _dono_da_escrita(f: FonteCs, entidades: set[str]):
    if not entidades:
        return
    for metodo in f.nos["method_declaration"] + f.nos["lambda_expression"]:
        if not f.eh_porta(metodo):
            continue
        for tipo, nome, no in f.parametros(metodo):
            simples = re.sub(r"^JsonPatchDocument<(\w+)>$", r"\1", tipo.rstrip("?"))
            if simples in entidades and "FromServices" not in f.t(no):
                yield f.achado("escrita-em-massa", no, f"`{simples}` é entidade do banco (DbSet): todo campo dela pode vir no corpo.", ENTRADA)


def _subindo(no):
    no = no.parent
    while no is not None:
        yield no
        no = no.parent


def _descendentes(no, tipos):
    pilha = list(reversed(no.children))
    while pilha:
        atual = pilha.pop()
        if atual.type in tipos:
            yield atual
        pilha.extend(reversed(atual.children))


def _filtro_de_painel(f: FonteCs):
    for classe in f.nos["class_declaration"]:
        if any("IDashboardAuthorizationFilter" in b or "IDashboardAsyncAuthorizationFilter" in b for b in f.bases(classe)):
            corpo = re.sub(r"\s+", " ", f.t(classe.child_by_field_name("body")))
            if re.search(r"Authorize\w*\([^)]*\) ?(?:=> ?(?:true|Task\.FromResult\(true\));|\{ ?return (?:true|Task\.FromResult\(true\)); ?\})", corpo):
                yield f.achado("painel-aberto", classe.child_by_field_name("name"), "O filtro do painel do Hangfire autoriza todo mundo.")


DETECTORES = (_injecoes, _sql, _comandos, _desserializacao, _xml, _saida_http, _caminhos, _saidas_html, _documentos, _criptografia, _aleatorio, _tls,
              _mtls, _jwt, _validade, _sessao, _aplicacao, _erros, _registros, _log_forjado, _planilha, _filtro_do_cliente, _comparacoes, _expressoes_regulares, _uploads, _filtro_de_painel, _identidade,
              _configuracao_exposta, _emails, _nuvem)
# Sem nenhuma destas palavras não há o que detectar: o arquivo nem é parseado (a maioria dos DTOs e entidades).
RE_VALE_PARSEAR = re.compile(
    r"Controller|\bMap(?:Get|Post|Put|Delete|Patch|Hub|Group|Methods)\b|Razor|Scriban|Liquid|Fluid|Handlebars|Velocity|CSharpScript|Jint|ClearScript|"
    r"AddScript|Dynamic|Assembly|Activator|SelectNodes|SelectSingleNode|XPath|Bson|QueryDefinition|DirectorySearcher|SearchRequest|Sql|Query|Execute|"
    r"CommandText|Process|Formatter|TypeNameHandling|JavaScriptSerializer|XmlSerializer|Typeless|Dtd|XmlResolver|HttpClient|WebClient|WebRequest|"
    r"RestClient|HttpRequestMessage|Async\(|File|Directory|Stream(?:Reader|Writer)|Redirect|text/html|Html|MarkupString|Pdf|MD5|SHA|DES|RC2|CipherMode|"
    r"\bIV\b|RSA|Rfc2898|Random|Certificate|SslProtocols|SecurityProtocol|Validate|Signature|RequireHttps|ReadJwt|ReadToken|SymmetricSecurityKey|"
    r"Cookie|HttpOnly|RequiredLength|ShowPII|PasswordSignIn|AllowAnyOrigin|SetIsOriginAllowed|WithOrigins|Swagger|OpenApi|DeveloperExceptionPage|"
    r"SensitiveDataLogging|Known|PersistKeys|Hangfire|Elmah|Quartz|Antiforgery|MaxRequestBody|BodyLengthLimit|DetailedErrors|ExceptionDetail|"
    r"DisableRequestSize|ValidateInput|catch|Log|Console|signature|assinatura|apiKey|Regex|IFormFile|Hub\b|PageModel|WebMethod|ServiceContract|"
    r"Endpoint|ICarterModule|APIGateway|Headers|FromHeader|GetDebugView|EnvironmentVariables|Mail|SendGrid|S3|AWSCredentials|KeySize|IterationCount|"
    r"KeyDerivation|JwtBuilder|JWT|PublicAccessType|DirectoryBrows|FileProvider|EnableSsl|BaseAddress|assword|enha\b|DbSet|Csv|/csv|Formula|UseFiltering|UseSorting|Gridify|"
    r"EF\.Property|Expression\.Property|\.GetProperty\(|Expire|Lifespan")


def analisar(caminho: str, texto: str, usings_globais: frozenset[str] = frozenset(), entidades: set[str] | None = None,
             fonte: FonteCs | None = None, tfm: str = "") -> list[Achado]:
    """Achados do arquivo C#, sem olhar o resto do repositório. Arquivo de teste não é analisado (o segredo é, à parte)."""
    if de_teste(caminho) or (fonte is None and not RE_VALE_PARSEAR.search(texto)):
        return []
    fonte = fonte or FonteCs(caminho, texto, usings_globais, tfm)
    achados, vistos = [], set()
    for detector in DETECTORES:
        for a in detector(fonte):
            if (a.regra, a.linha, a.trecho) not in vistos:
                vistos.add((a.regra, a.linha, a.trecho))
                achados.append(a)
    achados += _dono_da_escrita(fonte, entidades or set())
    return achados


# ---------------------------------------------------------------- Razor
def analisar_razor(caminho: str, texto: str) -> list[Achado]:
    achados = []
    for padrao, regra, detalhe in (
            (r"@?Html\.Raw\(\s*(?![\"@$])([^)\n]*)\)?", "html-sem-escape", "Html.Raw desliga o escape do Razor"),
            (r"\(\s*MarkupString\s*\)\s*(?![\"@$])([\w.()!]+)|new\s+MarkupString\(\s*(?![\"@$])([^)\n]+)\)", "html-sem-escape",
             "MarkupString desliga o escape do Blazor")):
        for m in re.finditer(padrao, texto):
            valor = next((g for g in m.groups() if g), "")
            if re.search(r"(?i)sanitiz|encode|JsonSerializer|Json\.Serialize|Localizer|L\[|Resources?\.", valor) or not valor.strip():
                continue
            achados.append(Achado(regra, caminho, texto.count("\n", 0, m.start()) + 1, m.group(0), f"{detalhe}; confira de onde vem `{valor.strip()[:60]}`.",
                                  CANDIDATO, "media", DESCONHECIDA))
    return achados
