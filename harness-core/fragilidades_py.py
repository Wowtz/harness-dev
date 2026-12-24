#!/usr/bin/env python3
"""Fragilidades em Python (Flask, FastAPI, Django, Lambda, scripts) e em SQL de banco (procedimento, permissão, usuário).

Python é lido pela árvore do próprio interpretador (`ast`), com o nome completo de cada chamada (`from jinja2 import
Template as T` continua sendo `jinja2.Template`). A régua de origem é a mesma do C# e do TypeScript.
"""
from __future__ import annotations

import ast
import re
import warnings
from collections import defaultdict
from typing import NamedTuple

from fragilidades import (CANDIDATO, CONFIG, DESCONHECIDA, ENTRADA, FIXO, GUARDADO, NOME_ORIGEM, PARAMETRO, PROVADO, Achado, de_teste, mascarar)
from fragilidades_config import e_marcador
from fragilidades_cs import RE_CONFERE_ACESSO, RE_NOME_SENSIVEL, RE_PARA_SEGREDO, RE_PARA_SENHA, RE_SO_CONFERE
from portas_cs import ANONIMO, ANONIMO_DECLARADO, PROTEGIDO, Porta
from regras_codigo import RE_PARECE_SQL

RE_ENTRADA = re.compile(r"^(?:flask\.request|bottle\.request|\w*request|req|self\.request|info\.context)\.(?:args|form|json|get_json|values|data|headers|cookies|files|GET|POST|META|body|"
                        r"query_params|path_params|query_string|url|full_path|path|view_args|stream|FILES|query|params)\b|^event(?:\.get)?$|^(?:sys\.stdin|input$)")
RE_ROTA = re.compile(r"(?:^|\.)(?:route|get|post|put|delete|patch|websocket|api_route|api_view|action)$")
RE_PROTEGE = re.compile(r"(?i)login_required|jwt_required|auth(?!ors?\b)|permission|requires_|token_required|roles?_|admin_required|protected|secured|current_user|verify_|api_?key|signature")
NEUTROS = re.compile(r"(?:^|\.)(?:int|float|bool|len|hash|escape|quote|quote_plus|urlencode|secure_filename|basename|clean|UUID|isdigit|isalnum|conditional_escape|quote_identifier|Identifier|Literal|hexdigest|digest|"
                     r"escape_string|format_html|sanitize\w*|sanitizar\w*)$")
TRANSFORMA_TEXTO = {"format", "join", "strip", "lstrip", "rstrip", "replace", "lower", "upper", "split", "encode", "decode", "title", "removeprefix", "removesuffix", "zfill", "get", "getlist", "pop", "read",
                    "copy", "items", "values", "dict", "model_dump", "json"}
LEITURA = re.compile(r"(?:^|\.)(?:fetch\w*|find\w*|get_\w+|load\w*|select\w*|execute|all|first|one|scalar\w*|obter\w*|buscar\w*|consultar\w*|listar\w*|get_object\w*|query\w*)$")


class Ponto(NamedTuple):
    chamada: re.Pattern   # nome completo, com os apelidos de import resolvidos
    argumento: int
    nomes: tuple[str, ...]
    regra: str
    frase: str
    minima: int
    media_ate: int = PARAMETRO
    guarda: str = ""


def _p(padrao, argumento, nomes, regra, frase, minima, **extra) -> Ponto:
    return Ponto(re.compile(padrao), argumento, tuple(nomes.split()), regra, frase, minima, **extra)


PONTOS = (
    _p(r"^jinja2\.(?:Template|sandbox\.\w+\.from_string)$|(?i:env\w*(?:\(\))?|jinja\w*|engine\w*|templates?)\.from_string$|^flask\.render_template_string$|^mako\.template\.Template$|^django\.template\.Template$|^tornado\.template\.Template$|"
       r"^chameleon\.PageTemplate$|^genshi\.template\.\w+Template$", 0, "source text template", "template-de-entrada", "O motor de template compila texto vindo de", GUARDADO, media_ate=FIXO),
    _p(r"^(?:builtins\.)?(?:eval|exec)$", 0, "source", "codigo-dinamico", "O Python executa texto vindo de", GUARDADO),
    _p(r"^(?:builtins\.)?(?:compile|__import__)$|^importlib\.import_module$", 0, "source name", "codigo-dinamico", "O Python carrega ou executa o que vem de", ENTRADA),
    _p(r"^os\.(?:system|popen)$|^(?:commands|subprocess)\.(?:getoutput|getstatusoutput)$|^asyncio\.create_subprocess_shell$", 0, "cmd command", "comando-do-sistema", "O shell recebe comando com valor de", DESCONHECIDA),
    _p(r"^(?:c?[pP]ickle|dill|cloudpickle|joblib|pandas|shelve|marshal)\.(?:loads?|read_pickle|open|Unpickler)$|^jsonpickle\.decode$|^torch\.load$", 0, "file data buf s f", "desserializacao-insegura",
       "O formato executa código ao abrir, e o conteúdo vem de", GUARDADO),
    _p(r"^markupsafe\.Markup$|^flask\.Markup$|^django\.utils\.(?:safestring\.mark_safe|html\.mark_safe)$|(?:^|\.)mark_safe$", 0, "s", "html-sem-escape", "Escape desligado para texto de", DESCONHECIDA),
    _p(r"^(?:flask|django\.shortcuts|starlette\.responses|fastapi\.responses|django\.http)\.(?:redirect|RedirectResponse|HttpResponseRedirect)$", 0, "location url to", "redirecionamento-aberto",
       "O destino do redirecionamento vem de", ENTRADA, guarda=r"url_has_allowed_host|is_safe_url|urlparse|netloc|startswith\(\s*['\"]/"),
    _p(r"^(?:requests|httpx|urllib3?|aiohttp|session|client)(?:\.request)?(?:\.\w*[sS]ession)?\.(?:get|post|put|delete|patch|head|request|urlopen|Request|stream)$", 0, "url", "requisicao-para-url-de-entrada",
       "O endereço chamado começa por", PARAMETRO, guarda=r"\.(?:hostname|netloc)\b"),
    _p(r"^(?:builtins\.|io\.|codecs\.)?open$|^os\.(?:remove|unlink|rename|listdir|makedirs|rmdir)$|^shutil\.\w+$|^flask\.(?:send_file|send_from_directory)$|^(?:starlette|fastapi)\.responses\.FileResponse$", 0,
       "file filename path path_or_file", "caminho-de-entrada", "O caminho do arquivo vem de", ENTRADA, guarda=r"secure_filename|basename|realpath|resolve\(\)|commonpath|is_relative_to|safe_join"),
)


class FontePy:
    def __init__(self, caminho: str, texto: str):
        self.caminho, self.texto = caminho, texto
        self.src, self.inicios = texto.encode("utf-8", "replace"), [0]
        for linha in self.src.splitlines(keepends=True):
            self.inicios.append(self.inicios[-1] + len(linha))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.raiz = ast.parse(texto)
        self.apelidos: dict[str, str] = {}
        self.pai: dict[ast.AST, ast.AST] = {}
        self.locais: dict[ast.AST, dict[str, list]] = defaultdict(lambda: defaultdict(list))
        self.nos: dict[type, list] = defaultdict(list)
        for no in ast.walk(self.raiz):
            self.nos[type(no)].append(no)
            for filho in ast.iter_child_nodes(no):
                self.pai[filho] = no
        for no in self.nos[ast.Import]:
            for a in no.names:
                self.apelidos[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        for no in self.nos[ast.ImportFrom]:
            for a in no.names:
                self.apelidos[a.asname or a.name] = f"{no.module or ''}.{a.name}".strip(".")
        for no in self.nos[ast.Assign]:
            for alvo in no.targets:
                self._guardar(no, alvo, no.value)
        for no in self.nos[ast.AnnAssign] + self.nos[ast.AugAssign] + self.nos[ast.NamedExpr]:
            if no.value is not None:
                self._guardar(no, no.target, no.value)
        for no in self.nos[ast.For] + self.nos[ast.AsyncFor]:
            self._guardar(no, no.target, no.iter)
        for no in self.nos[ast.withitem]:
            if no.optional_vars is not None:
                self._guardar(no, no.optional_vars, no.context_expr)

    def funcao(self, no):
        atual = self.pai.get(no)
        while atual is not None and not isinstance(atual, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            atual = self.pai.get(atual)
        return atual

    def _guardar(self, no, alvo, valor) -> None:
        for n in ast.walk(alvo):
            if isinstance(n, ast.Name):
                self.locais[self.funcao(no)][n.id].append(valor)

    def nome(self, no) -> str:
        """`jinja2.Template` para `T(…)`, `cursor.execute` para `self.cursor.execute(…)`."""
        if isinstance(no, ast.Name):
            return self.apelidos.get(no.id, no.id)
        if isinstance(no, ast.Attribute):
            base = self.nome(no.value)
            return f"{base}.{no.attr}" if base else no.attr
        return self.nome(no.func) + "()" if isinstance(no, ast.Call) else ""

    def t(self, no) -> str:
        if no is None or not hasattr(no, "lineno"):
            return ast.unparse(no) if isinstance(no, ast.AST) else ""
        return self.src[self.inicios[no.lineno - 1] + no.col_offset:self.inicios[no.end_lineno - 1] + no.end_col_offset].decode("utf-8", "replace")

    def argumento(self, no: ast.Call, indice: int, nomes: tuple[str, ...]):
        return no.args[indice] if len(no.args) > indice else next((k.value for k in no.keywords if k.arg in nomes), None)

    def decoradores(self, funcao) -> list[str]:
        return [self.t(d) for d in getattr(funcao, "decorator_list", [])]

    def e_rota(self, funcao) -> bool:
        return any(isinstance(d, ast.Call) and RE_ROTA.search(self.nome(d.func)) and d.args for d in getattr(funcao, "decorator_list", []))

    def _do_parametro(self, funcao, nome: str) -> int | None:
        argumentos = funcao.args
        todos = argumentos.posonlyargs + argumentos.args + argumentos.kwonlyargs + [a for a in (argumentos.vararg, argumentos.kwarg) if a]
        if nome not in [a.arg for a in todos]:
            return None
        if nome in ("self", "cls"):
            return DESCONHECIDA
        padroes = dict(zip([a.arg for a in argumentos.args[len(argumentos.args) - len(argumentos.defaults):]], argumentos.defaults))
        if "Depends" in self.t(padroes[nome]) if nome in padroes else False:
            return CONFIG
        tipo = next((self.t(a.annotation) for a in todos if a.arg == nome and a.annotation is not None), "")
        if re.match(r"^(?:int|float|bool|UUID|uuid\.UUID|date|datetime)\b", tipo):
            return FIXO
        return ENTRADA if self.e_rota(funcao) or nome == "event" and "context" in [a.arg for a in todos] else PARAMETRO

    def origem(self, no, prof: int = 0, vistos: frozenset = frozenset()) -> int:
        if no is None or prof > 9:
            return DESCONHECIDA
        seguir = lambda filho: self.origem(filho, prof + 1, vistos)
        if isinstance(no, (ast.Constant, ast.Lambda, ast.Compare)):
            return FIXO
        if isinstance(no, ast.JoinedStr):
            return max((seguir(v.value) for v in no.values if isinstance(v, ast.FormattedValue)), default=FIXO)
        if isinstance(no, ast.BinOp):
            return max(seguir(no.left), seguir(no.right))
        if isinstance(no, ast.BoolOp):
            return max(seguir(v) for v in no.values)
        if isinstance(no, ast.IfExp):
            return max(seguir(no.body), seguir(no.orelse))
        if isinstance(no, (ast.Tuple, ast.List, ast.Set)):
            return max((seguir(e) for e in no.elts), default=FIXO)
        if isinstance(no, ast.Dict):
            return max((seguir(v) for v in no.values), default=FIXO)
        if isinstance(no, (ast.Await, ast.Starred, ast.FormattedValue)):
            return seguir(no.value)
        if isinstance(no, ast.Name):
            if no.id in vistos:
                return FIXO
            vistos, funcao = vistos | {no.id}, self.funcao(no)
            while True:
                valores = self.locais.get(funcao, {}).get(no.id, [])
                parametro = self._do_parametro(funcao, no.id) if funcao is not None else None
                if valores or parametro is not None:
                    return max([self.origem(v, prof + 1, vistos) for v in valores[:6]] + ([parametro] if parametro is not None else []))
                if funcao is None:
                    return ENTRADA if RE_ENTRADA.match(self.nome(no)) else CONFIG if no.id.isupper() else DESCONHECIDA
                funcao = self.funcao(funcao)
        nome = self.nome(no.func if isinstance(no, ast.Call) else no)
        if RE_ENTRADA.match(nome):
            return ENTRADA
        if isinstance(no, ast.Attribute):
            if re.match(r"^(?:settings|config|os\.environ|app\.config|current_app\.config)\b", nome):
                return CONFIG
            return seguir(no.value)
        if isinstance(no, ast.Subscript):
            return CONFIG if self.nome(no.value).startswith(("os.environ", "settings")) else seguir(no.value)
        if isinstance(no, ast.Call):
            if NEUTROS.search(nome):
                return FIXO
            dos_argumentos = max((seguir(a) for a in no.args + [k.value for k in no.keywords]), default=FIXO)
            if nome.startswith(("os.getenv", "os.environ")):
                return CONFIG
            if nome in ("open", "builtins.open", "pathlib.Path") or nome.endswith((".read_text", ".read_bytes")):
                return FIXO if dos_argumentos <= CONFIG else dos_argumentos
            if isinstance(no.func, ast.Attribute):
                receptor = seguir(no.func.value)
                if no.func.attr in TRANSFORMA_TEXTO or receptor >= PARAMETRO:
                    return max(receptor, dos_argumentos if no.func.attr in TRANSFORMA_TEXTO else FIXO)
                if LEITURA.search(nome) or dos_argumentos >= PARAMETRO:
                    return GUARDADO
                return max(receptor, dos_argumentos)
            return dos_argumentos if nome in ("str", "bytes", "list", "dict", "tuple", "sorted", "reversed", "repr") or nome.startswith(("json.", "urllib.parse.", "base64.", "os.path.", "textwrap.")) else \
                GUARDADO if LEITURA.search(nome) or dos_argumentos >= PARAMETRO else DESCONHECIDA
        return DESCONHECIDA

    def inicio(self, no, prof: int = 0) -> int:
        """Origem do começo do texto: quem escolhe o servidor."""
        if isinstance(no, ast.JoinedStr) and no.values:
            primeiro = no.values[0]
            return FIXO if isinstance(primeiro, ast.Constant) else self.inicio(primeiro.value, prof + 1)
        if isinstance(no, ast.BinOp):
            return self.inicio(no.left, prof + 1)
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and no.func.attr == "format" and isinstance(no.func.value, ast.Constant):
            return self.origem(no) if str(no.func.value.value).startswith("{") else FIXO
        if isinstance(no, ast.Name) and prof < 5 and (valores := self.locais.get(self.funcao(no), {}).get(no.id)):
            return max(self.inicio(v, prof + 1) for v in valores[:5])
        return self.origem(no)

    def montado(self, no, prof: int = 0) -> bool:
        if isinstance(no, ast.JoinedStr):
            return any(isinstance(v, ast.FormattedValue) for v in no.values)
        if isinstance(no, ast.BinOp):
            return isinstance(no.op, (ast.Add, ast.Mod))
        if isinstance(no, ast.Call):
            return isinstance(no.func, ast.Attribute) and no.func.attr in ("format", "join")
        return isinstance(no, ast.Name) and prof < 3 and any(self.montado(v, prof + 1) for v in self.locais.get(self.funcao(no), {}).get(no.id, [])[:5])

    def texto_montado(self, no, prof: int = 0) -> str:
        if isinstance(no, ast.Name) and prof < 3:
            return " ".join(self.texto_montado(v, prof + 1) for v in self.locais.get(self.funcao(no), {}).get(no.id, [])[:5])
        return self.t(no)

    def contexto(self, no) -> str:
        funcao = self.funcao(no)
        return self.t(funcao) if funcao is not None else self.texto

    def nomes_ao_redor(self, no) -> str:
        partes, atual = [], no
        while atual is not None:
            if isinstance(atual, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                partes.append(atual.name)
            elif isinstance(atual, ast.Assign):
                partes += [self.t(a) for a in atual.targets]
            elif isinstance(atual, ast.keyword) and atual.arg:
                partes.append(atual.arg)
            atual = self.pai.get(atual)
        return " ".join(partes)

    def achado(self, regra: str, no, detalhe: str, origem: int = -1, certeza: str | None = None, gravidade: str = "", trecho: str = "") -> Achado:
        return Achado(regra, self.caminho, no.lineno, trecho or self.t(no), detalhe, certeza or (PROVADO if origem in (-1, ENTRADA) else CANDIDATO), gravidade, origem)


def _chamadas(f: FontePy):
    for no in f.nos[ast.Call]:
        nome = f.nome(no.func)
        chaves = {k.arg: k.value for k in no.keywords if k.arg}
        verdade = lambda c: isinstance(chaves.get(c), ast.Constant) and chaves[c].value is True
        falso = lambda c: isinstance(chaves.get(c), ast.Constant) and chaves[c].value is False
        for p in PONTOS:
            if not p.chamada.search(nome):
                continue
            alvo = f.argumento(no, p.argumento, p.nomes)
            origem = (f.inicio(alvo) if p.regra in ("requisicao-para-url-de-entrada", "redirecionamento-aberto") else f.origem(alvo)) if alvo is not None else FIXO
            if origem >= p.minima and origem != FIXO and not (p.guarda and re.search(p.guarda, f.contexto(no))):
                yield f.achado(p.regra, no, f"{p.frase}: {NOME_ORIGEM[origem]}.", origem, gravidade="media" if origem <= p.media_ate else "")
            break
        if nome.startswith(("subprocess.", "asyncio.create_subprocess")) and verdade("shell") and no.args and f.origem(no.args[0]) >= DESCONHECIDA:
            origem = f.origem(no.args[0])
            yield f.achado("comando-do-sistema", no, f"`shell=True` com valor de: {NOME_ORIGEM[origem]}.", origem)
        if re.search(r"(?:^|\.)(?:execute|executemany|executescript|raw|text|read_sql(?:_query)?|extra|RawSQL)$", nome) and no.args and f.montado(no.args[0]) and RE_PARECE_SQL.search(f.texto_montado(no.args[0])):
            origem = f.origem(no.args[0])
            if origem >= DESCONHECIDA:
                yield f.achado("sql-concatenado", no, f"SQL montado com: {NOME_ORIGEM[origem]}.", origem, gravidade="" if origem >= GUARDADO else "media")
        if nome == "yaml.load" and not re.search(r"Safe", f.t(chaves.get("Loader")) if "Loader" in chaves else f.t(no.args[1]) if len(no.args) > 1 else ""):
            yield f.achado("desserializacao-insegura", no, "`yaml.load` sem SafeLoader cria qualquer objeto Python: use `yaml.safe_load`.", certeza=CANDIDATO)
        if falso("verify") and re.match(r"^(?:requests|httpx|aiohttp)|(?:session|client)", nome, re.I) or nome in ("ssl._create_unverified_context",) or falso("verify_ssl"):
            yield f.achado("tls-sem-validacao", no, "Aceita qualquer certificado: quem está na rede lê e altera a conversa.")
        if nome in ("jwt.decode", "jose.jwt.decode") and (re.search(r"verify_signature['\"]?\s*:\s*False", f.t(no)) or falso("verify") or re.search(r"['\"]none['\"]", f.t(no), re.I)):
            yield f.achado("jwt-frouxo", no, "O token é aceito sem conferir a assinatura: qualquer um forja.", gravidade="critica")
        if re.match(r"^hashlib\.(?:md5|sha1|sha256|sha512|new)$|^Crypto(?:dome)?\.Hash\.(?:MD5|SHA1)", nome) and not falso("usedforsecurity"):
            ao_redor = f.nomes_ao_redor(no) + " " + " ".join(f.t(a) for a in no.args)
            if RE_PARA_SENHA.search(ao_redor):
                yield f.achado("senha-com-hash-rapido", no, f"Senha guardada com {nome.split('.')[-1]}: uma GPU testa bilhões por segundo.", certeza=CANDIDATO)
            elif re.search(r"md5|sha1$|MD5|SHA1", nome) and not RE_SO_CONFERE.search(ao_redor):
                yield f.achado("cripto-fraca", no, f"{nome.split('.')[-1]} não protege contra quem forja o conteúdo.", certeza=CANDIDATO, gravidade="baixa")
        if re.match(r"^Crypto(?:dome)?\.Cipher\.(?:DES3?|ARC[24]|Blowfish|CAST)\.new$", nome) or "MODE_ECB" in f.t(no) and nome.endswith(".new"):
            yield f.achado("cripto-fraca", no, "Cifra já quebrada ou que repete blocos (ECB).")
        if re.match(r"^random\.(?:random|randint|choice|choices|sample|randrange|getrandbits)$", nome) and RE_PARA_SEGREDO.search(f.nomes_ao_redor(no)):
            yield f.achado("aleatorio-previsivel", no, "O módulo `random` é previsível: use `secrets`.", certeza=CANDIDATO)
        if nome.endswith(".run") and verdade("debug") and re.search(r"flask|Flask|uvicorn", f.texto):
            yield f.achado("erro-exposto", no, "Depurador do Flask ligado: a página de erro executa Python de quem abrir.", gravidade="alta")
        if re.match(r"^flask_cors\.(?:CORS|cross_origin)$", nome) and not ({"origins", "resources"} & set(chaves)):
            yield f.achado("cors-aberto", no, "CORS sem lista de origens aceita qualquer site.", gravidade="alta" if verdade("supports_credentials") else "")
        if nome.endswith("add_middleware") and "CORSMiddleware" in f.t(no) and re.search(r"allow_origins\s*=\s*\[\s*['\"]\*", f.t(no)):
            yield f.achado("cors-aberto", no, "Aceita qualquer origem.", gravidade="alta" if verdade("allow_credentials") else "")
        if nome.startswith(("lxml.etree.XMLParser",)) and (verdade("resolve_entities") or falso("no_network")) or nome in ("xml.sax.make_parser", "xml.dom.pulldom.parse") and f.origem(no.args[0] if no.args else None) == ENTRADA:
            yield f.achado("xml-com-entidade-externa", no, "O leitor de XML abre entidade externa: use `defusedxml`.")
        if nome in ("jinja2.Environment",) and not re.search(r"autoescape\s*=\s*(?!False)", f.t(no)) and re.search(r"\.html|text/html", f.texto):
            yield f.achado("html-sem-escape", no, "O Jinja2 puro não escapa HTML: falta `autoescape`.", certeza=CANDIDATO, gravidade="media")
        if nome == "tempfile.mktemp":
            yield f.achado("caminho-de-entrada", no, "`mktemp` devolve nome que outro processo pode criar antes: use `NamedTemporaryFile`.", gravidade="baixa")
        if re.search(r"(?:^|\.)(?:logging|logger|log)\.(?:debug|info|warning|error|exception|critical)$|^print$", nome):
            culpado = next((f.t(x) for a in no.args for x in ([a] if isinstance(a, (ast.Name, ast.Attribute)) else [v.value for v in getattr(a, "values", []) if isinstance(v, ast.FormattedValue)])
                            if isinstance(x, (ast.Name, ast.Attribute)) and RE_NOME_SENSIVEL.search(f.t(x).rsplit(".", 1)[-1])), "")
            if culpado:
                yield f.achado("dado-sensivel-no-log", no, f"`{culpado}` vai para o log.")
    for no in f.nos[ast.Assign]:
        alvo, valor = f.t(no.targets[0]), no.value
        if alvo == "DEBUG" and isinstance(valor, ast.Constant) and valor.value is True and re.search(r"INSTALLED_APPS|MIDDLEWARE", f.texto):
            yield f.achado("configuracao-de-depuracao", no, "Django com DEBUG: a página de erro mostra configuração e código.")
        elif alvo == "ALLOWED_HOSTS" and re.search(r"['\"]\*['\"]", f.t(valor)):
            yield f.achado("configuracao-de-depuracao", no, "`ALLOWED_HOSTS` aceita qualquer nome: link de senha pode apontar para o site do atacante.", gravidade="baixa")
        elif alvo in ("CORS_ORIGIN_ALLOW_ALL", "CORS_ALLOW_ALL_ORIGINS") and isinstance(valor, ast.Constant) and valor.value is True:
            yield f.achado("cors-aberto", no, "Aceita qualquer origem.")
        elif alvo in ("SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE", "SESSION_COOKIE_HTTPONLY") and isinstance(valor, ast.Constant) and valor.value is False:
            yield f.achado("cookie-fragil", no, f"`{alvo}` desligado.")


def _guardas(f: FontePy):
    for no in f.nos[ast.ExceptHandler]:
        funcao = f.funcao(no)
        if isinstance(funcao, (ast.FunctionDef, ast.AsyncFunctionDef)) and RE_CONFERE_ACESSO.search(funcao.name) and \
                any(isinstance(r, ast.Return) and isinstance(r.value, ast.Constant) and r.value.value is True for r in ast.walk(no)):
            yield f.achado("autorizacao-falha-aberta", no, f"`{funcao.name}` devolve autorizado quando dá erro.")


def _rotas(f: FontePy):
    """Flask, FastAPI e DRF: rota, verbo e o decorador ou `Depends` que a protege."""
    do_roteador = bool(re.search(r"(?:FastAPI|APIRouter|Blueprint)\([^)]*dependencies\s*=\s*\[[^\]]*(?:auth|user|token|jwt)|before_request|DEFAULT_PERMISSION_CLASSES", f.texto, re.I))
    for funcao in f.nos[ast.FunctionDef] + f.nos[ast.AsyncFunctionDef]:
        for d in funcao.decorator_list:
            if not (isinstance(d, ast.Call) and RE_ROTA.search(f.nome(d.func)) and d.args and isinstance(d.args[0], ast.Constant) and str(d.args[0].value).startswith("/")):
                continue
            metodo = f.nome(d.func).rsplit(".", 1)[-1]
            metodos = re.findall(r"['\"]([A-Z]+)['\"]", next((f.t(k.value) for k in d.keywords if k.arg == "methods"), "")) or (["GET"] if metodo in ("route", "api_route") else [metodo.upper()])
            assinatura = " ".join(x for x in f.decoradores(funcao) if x != f.t(d)) + " " + ast.unparse(funcao.args)
            aberta = "AllowAny" in assinatura
            protege = re.search(r"[\w.]*(?:" + RE_PROTEGE.pattern.replace("(?i)", "") + r")\w*", assinatura, re.I)
            yield Porta("/".join(metodos), str(d.args[0].value), f.caminho, funcao.lineno, funcao.name, "", ANONIMO_DECLARADO if aberta else PROTEGIDO if protege or do_roteador else ANONIMO,
                        protege.group(0) if protege else "", linha_final=funcao.end_lineno or funcao.lineno)


def analisar_py(caminho: str, texto: str) -> tuple[list[Achado], list[Porta]]:
    if de_teste(caminho):
        return [], []
    try:
        f = FontePy(caminho, texto)
    except (SyntaxError, ValueError, RecursionError):
        return [], []  # Python 2 ou arquivo quebrado: `seguranca.py` conta como não analisado
    achados, vistos = [], set()
    for a in (*_chamadas(f), *_guardas(f)):
        if (a.regra, a.linha, a.trecho) not in vistos:
            vistos.add((a.regra, a.linha, a.trecho))
            achados.append(a)
    return achados, list(_rotas(f))


# ---------------------------------------------------------------- SQL de banco
RE_EXECUTA_TEXTO = re.compile(r"(?i)\bexec(?:ute)?\s*\(\s*([^)]{1,400})\)|\bsp_executesql\s+(?:@stmt\s*=\s*)?(N?@?\w+)|\bexecute\s+(?!function\b|procedure\b|on\b|as\b)((?:'|\w+\s*\|\||format\s*\(|v_|l_|_?sql|query)[^;]{0,500});|"
                              r"\bprepare\s+\w+\s+from\s+(@?\w+)")
RE_NEUTRO_SQL = re.compile(r"(?i)\bquotename\s*\(|\bquote_ident\s*\(|\bquote_literal\s*\(|\bquote_nullable\s*\(")


def _concatena(texto: str, expressao: str) -> bool:
    """A expressão junta texto fixo com variável, direto ou na variável que ela executa."""
    junta = re.compile(r"(?:'\s*(?:\+|\|\|)\s*(?!(?:cast|convert|str)\s*\()@?[a-z_]\w*)|(?:@?[a-z_]\w*\s*(?:\+|\|\|)\s*N?')|\bconcat\s*\([^)]*@?\w+|\bformat\s*\([^;]*%s", re.I)
    if junta.search(expressao):
        return not RE_NEUTRO_SQL.search(expressao)
    if re.fullmatch(r"\s*N?@?\w+\s*", expressao):
        nome = re.escape(expressao.strip())
        for m in re.finditer(rf"(?is)(?:\bset\s+|\bselect\s+|\bdeclare\s+)?{nome}(?:\s+\w+(?:\([^)]*\))?)?\s*(?:\+?=|:=)\s*(.{{1,1500}}?)(?:;|\bexec|\bset\s+@|\bdeclare\b|\Z)", texto):
            if junta.search(m.group(1)) and not RE_NEUTRO_SQL.search(m.group(1)):
                return True
    return False


def analisar_sql(caminho: str, texto: str) -> list[Achado]:
    if de_teste(caminho) or len(texto) > 3_000_000:
        return []
    sem_comentario = re.sub(r"--[^\n]*|/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), texto, flags=re.S)
    achados = []

    def novo(regra, posicao, trecho, detalhe, certeza=PROVADO, gravidade=""):
        achados.append(Achado(regra, caminho, texto.count("\n", 0, posicao) + 1, trecho, detalhe, certeza, gravidade))

    if re.search(r"(?i)\b(?:procedure|function|trigger|do\s+\$)", sem_comentario):
        for m in RE_EXECUTA_TEXTO.finditer(sem_comentario):
            expressao = next((g for g in m.groups() if g), "")
            if _concatena(sem_comentario, expressao):
                novo("sql-concatenado", m.start(), m.group(0), "O procedimento monta SQL com o parâmetro e executa: a injeção passa mesmo quando a aplicação parametriza. Use sp_executesql com parâmetros ou "
                     "`EXECUTE … USING`, e QUOTENAME ou `%I` para nome de tabela.", CANDIDATO, "alta")
    for padrao, regra, detalhe, certeza, gravidade in (
            (r"xp_cmdshell'?\s*,\s*1|\bxp_cmdshell\s+(?!')", "comando-do-sistema", "O banco executa comando do Windows: uma injeção de SQL vira controle do servidor.", PROVADO, "alta"),
            (r"'(?:Ole Automation Procedures|Ad Hoc Distributed Queries)'\s*,\s*1", "nuvem-aberta", "Recurso do SQL Server que lê arquivo e rede a partir de uma injeção.", PROVADO, "media"),
            (r"\bset\s+trustworthy\s+on\b", "banco-com-superusuario", "`TRUSTWORTHY ON` deixa o dono do banco virar sysadmin.", PROVADO, "alta"),
            (r"\bgrant\s+(?:all(?:\s+privileges)?|control|execute|select|insert|update|delete)\b[^;]{0,300}?\bto\s+(?:public|\[public\]|guest)\b", "banco-com-superusuario", "Permissão para todo usuário do banco.",
             PROVADO, "media"),
            (r"\b(?:sp_addrolemember\s+N?'db_owner'|alter\s+role\s+\[?db_owner\]?\s+add\s+member|sp_addsrvrolemember[^;\n]*sysadmin|alter\s+server\s+role\s+\[?sysadmin\]?\s+add\s+member)[^;\n]*|"
             r"\b(?:create|alter)\s+(?:role|user)\b[^;]{0,300}?\bsuperuser\b", "banco-com-superusuario", "Conta com poder total no banco: se for a da aplicação, uma injeção leva tudo.", CANDIDATO, "")):
        for m in re.finditer(padrao, sem_comentario, re.I | re.S):
            novo(regra, m.start(), m.group(0), detalhe, certeza, gravidade)
    for m in re.finditer(r"(?i)\b(?:password\s*=?|identified\s+(?:with\s+\w+\s+)?by|encrypted\s+password)\s*N?'([^'\n]{4,})'", sem_comentario):
        if not e_marcador(m.group(1)) and not re.match(r"^(?:md5[0-9a-f]{32}|SCRAM-|\$2)", m.group(1)) and re.search(r"(?i)\b(?:login|user|role)\b", sem_comentario[max(0, m.start() - 200):m.start()]):
            novo("segredo-no-codigo", m.start(), m.group(0).replace(m.group(1), mascarar(m.group(1))), "Senha de usuário do banco no script.", CANDIDATO, "alta")
    return achados
