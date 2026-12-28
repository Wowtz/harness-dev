#!/usr/bin/env python3
"""As portas de uma aplicação .NET e quem consegue entrar em cada uma.

`coletar` lê um arquivo e devolve endpoints (controller, minimal API, FastEndpoints, Razor Page, hub, gRPC, GraphQL, ASMX,
Azure Function, Lambda) e os fatos de autenticação que ele mostra. `resolver` junta os arquivos: herança de `[Authorize]`
pela classe base, política padrão do host, filtro global, grupo mapeado com `RequireAuthorization` em outro arquivo e
middleware próprio que responde 401. `avaliar` transforma isso em achados. Porta sem proteção à vista é "sem login" até onde
o código mostra: a rede pode fechá-la, e isso o relatório manda confirmar.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

from alcance_cs import RE_TRATADOR, Metodo, coletar_metodos
from fragilidades import CANDIDATO, PROVADO, Achado, de_teste
from fragilidades_cs import CHAMAVEIS, FonteCs, _sem_generico

VERBOS = {"HttpGet": "GET", "HttpPost": "POST", "HttpPut": "PUT", "HttpDelete": "DELETE", "HttpPatch": "PATCH"}
RE_ATRIBUTO_DE_ACESSO = re.compile(
    r"(?i)^(?:\w+\.)*(?!AllowAnonymous)\w*(?:authoriz|autoriz|permiss|autentic|authenticat|requirescope|requiredscope|requires?claim|apikey|"
    r"hasrole|logado|clientcert|basicauth|jwtauth|tokenauth)\w*|^(?:Service|Type)Filter\w*\(.*(?:auth|autentic|permiss|apikey|token)")
RE_ANONIMO = re.compile(r"^(?:\w+\.)*AllowAnonymous")
ANONIMO, ANONIMO_DECLARADO, PROPRIO, PROTEGIDO = "sem login", "aberto de propósito", "conferir", "protegido"
RE_AUTORIZACAO_COMENTADA = re.compile(
    r"^[ \t]*//+[ \t]*(\[\s*(?:\w*Authorize|Autoriz\w*|ServiceFilter\(.*(?i:auth))[^\n]*|\.RequireAuthorization\([^\n]*|[^\n]*\bUse(?:Authentication|Authorization)\(\)"
    r"[^\n]*|[^\n]*AuthorizeFilter[^\n]*|[^\n]*FallbackPolicy[^\n]*)", re.M)

# Portas que nascem abertas: o risco delas é outro (tentativa sem limite, remetente falso).
RE_PORTA_DE_LOGIN = re.compile(r"(?i)log[io]n|signin|sign-in|autentic|authenticat|\btoken\b|connect/|oauth|refresh|forgot|esqueci|recuper|reset|redefin|"
                               r"password|senha|\botp\b|2fa|mfa|verificar?-?codigo|verify-?code|validar?-?codigo|sms|register|registrar|signup|"
                               r"cadastro/novo|primeiro-?acesso|convite")
RE_PORTA_INOFENSIVA = re.compile(r"(?i)health|\bhc\b|liveness|readiness|alive|ready|\bping\b|version|versao|status$|metrics|favicon|robots|"
                                 r"log-?(?:out|off)|sign-?out|\bsair$|/(?:error|erro|privacy|privacidade|terms|termos|about|sobre|access-?denied|lockout)$")
RE_PORTA_DE_AVISO = re.compile(r"(?i)webhook|callback|postback|notificac\w*/|notify|hook\b|\bipn\b|retorno[-_/]?(?:pix|boleto|pagamento|cobranca|banc)|event-?grid")
# O que o aviso de fora precisa além da assinatura. Cada padrão só diz que o assunto aparece no que a porta alcança; se está certo, a leitura mostra.
RE_ASSINATURA_DO_AVISO = re.compile(r"(?i)hmac|signature|assinatura|FixedTimeEquals|ConstructEvent|x-hub")
RE_HORA_DO_AVISO = re.compile(r"(?i)toler[aâ]n|timestamp|unixtime|\bskew|ConstructEvent|svix|standard_?webhooks|TimeSpan\.From|Date\.now\(|\btime\.time\(|x-hub")  # o GitHub não manda hora assinada
RE_AVISO_REPETIDO = re.compile(r"(?i)idempot|duplicad|duplicat|replay|repetid|\bja_?(?:process|receb|trat|exist)\w*|already|on\s+conflict|\b(?:23505|2601|2627|P2002|11000)\b|UniqueConstraint|"
                               r"DbUpdateException|IntegrityError|TryAdd|NotExists|\bnx\b|setnx|inbox|\bmerge\s+into|\b(?:Any|Exists?)(?:Async)?\(|get_or_create|insert\s+(?:or\s+)?ignore")
RE_CONFERE_NO_PROVEDOR = re.compile(
    r"(?i)\.(?:GetAsync|GetFromJsonAsync|GetStringAsync|GetByteArrayAsync|GetStreamAsync|SendAsync|GetJsonAsync|ExecuteGetAsync)\b|HttpMethod\.Get|RestRequest|\bretrieve\w*\(|PaymentIntentService|\baxios\b|"
    r"\bfetch\(|\bgot\(|requests\.get|\bhttpx\b|\b(?:Consult|Obter|Obt[eé]m|Buscar?|Confirm|Confer|Verific|Get|Fetch)\w*(?:Provedor|Banco|Psp|Cobranca|Pix|Pagamento|Payment|Charge|Transac|Transfer|Situacao|Status)\w*\(|"
    r"\b\w*(?:provedor|paymentprovider|gateway|psp|client|api)\.(?:Consult|Obter|Obt[eé]m|Buscar?|Confirm|Get|Fetch|Find)\w*\(")
RE_COMPARA_O_VALOR = re.compile(r"(?i)\b\w*(?:valor|amount|total)\w*\s*(?:[!=]=|is not)|[!=]=\s*(?:\w+\.)*\w*(?:valor|amount|total)|\b\w*(?:valor|amount|total)\w*\.(?:Equals|CompareTo)\(")
RE_AVISO_DE_DINHEIRO = re.compile(r"(?i)pix(?!el)|pagament|payment|cobran[cç]a|boleto|\bcharge|invoice|\bfatura|transfer[eê]nc|\bpaid\b|\bpag[oa]\b|end_?to_?end_?id|\btxid\b|refund|estorn|mercado_?pago|stripe|"
                                  r"pagseguro|pagbank|gerencianet|efipay|asaas|iugu|cielo|pagar_?me|adyen|paypal|creditar|saldo")
_REFAZ = r"(?:JsonSerializer\.Serialize\w*|JsonConvert\.SerializeObject|JSON\.stringify|json\.dumps)\("
RE_REFEITO = re.compile(r"\b(\w+)\s*=\s*[^;=\n]{0,160}" + _REFAZ)
_CALCULA, _ASSINATURA = r"(?:ComputeHash|HashData|\.update|hmac\.new)\w*\(", r"(?i:\b[\w.]*(?:assin|signat|hmac)\w*(?:\.\w+)?\()"
RE_CONFERE_ASSINATURA = re.compile(r"(?i)hmac|signature|assinatura|FixedTimeEquals|ConstructEvent|x-hub|verify\w*\(|valida\w*(?:token|chave|assin)|"
                                   r"api[-_]?key|secret|segredo")
RE_ALTERA = re.compile(r"^(?:POST|PUT|DELETE|PATCH|HUB|SOAP|GRPC|GRAPHQL)")
RE_CAMPO_SENSIVEL = re.compile(r"(?i)^(?:\w*(?:senha|password|passwd)\w*|\w*(?:salt|secret|segredo)|(?:refresh|reset|access|api)_?(?:token|key)|token|"
                               r"cvv|pin|chave_?(?:api|privada|secreta)|private_?key|security_?stamp)$")
RE_PARAMETRO_SECRETO = re.compile(r"(?i)^(?:senha|password|passwd|pwd|secret|segredo|api_?key|chave_?api|access_?token|cvv|pin)$")


@dataclass
class Porta:
    verbo: str
    rota: str
    arquivo: str
    linha: int
    nome: str                        # método ou manipulador
    classe: str = ""
    acesso: str = ANONIMO
    motivo: str = ""
    tipo: str = "endpoint"           # endpoint | pagina | hub | grpc | graphql | asmx | lambda | function
    grupo: str = ""                  # método de extensão que contém o Map*, para achar quem o chama
    parametros: list[str] = field(default_factory=list)
    linha_final: int = 0
    comentada: int = 0               # linha em que a proteção está comentada
    confere_assinatura: bool = False
    falta: list[str] = field(default_factory=list)    # aviso de fora: o que não aparece no que ele alcança
    limitada: bool = False           # [EnableRateLimiting] ou RequireRateLimiting
    devolve: list[str] = field(default_factory=list)
    alcanca: list[str] = field(default_factory=list)  # regras dos achados que esta porta alcança (seguranca.py)

    @property
    def assinatura(self) -> str:
        return f"{self.verbo} {self.rota}".strip()

    @property
    def aberta(self) -> bool:
        return self.acesso in (ANONIMO, ANONIMO_DECLARADO)

    @property
    def recebe_aviso(self) -> bool:
        """Outro sistema chama aqui para contar que algo aconteceu."""
        return bool(RE_PORTA_DE_AVISO.search(f"{self.rota} {self.nome}") and RE_ALTERA.match(self.verbo.replace("ANY", "POST")))


@dataclass
class FatosCs:
    """O que um projeto (ou o host dele) mostra sobre a proteção das portas."""
    autentica: bool = False
    politica_padrao: bool = False
    filtro_global: bool = False
    controllers_protegidos: bool = False
    paginas_protegidas: bool = False
    limite_de_taxa: bool = False
    cookie: bool = False
    html: bool = False
    csp: bool = False
    hsts: bool = False
    host: bool = False
    certificado: bool = False                               # pede certificado do cliente (mTLS)
    middlewares: set[str] = field(default_factory=set)      # classes de middleware que respondem 401/403
    usados: set[str] = field(default_factory=set)           # nomes citados em UseMiddleware<X> / UseX
    comentada: tuple[str, int, str] | None = None           # (arquivo, linha, texto) de UseAuthentication comentado
    PROTEGEM = ("autentica", "politica_padrao", "filtro_global", "controllers_protegidos", "paginas_protegidas", "limite_de_taxa", "cookie", "csp", "hsts")

    def juntar(self, outro: "FatosCs") -> "FatosCs":
        for campo in self.__dataclass_fields__:
            a, b = getattr(self, campo), getattr(outro, campo)
            setattr(self, campo, a | b if isinstance(a, set) else a or b)
        return self

    @property
    def middleware_proprio(self) -> str:
        return next((m for m in sorted(self.middlewares) if m in self.usados or f"Use{re.sub(r'Middleware$', '', m)}" in self.usados), "")


@dataclass
class ColetaCs:
    arquivo: str = ""
    classes: dict[str, tuple[list[str], list[str]]] = field(default_factory=dict)  # nome → (atributos, bases)
    sensiveis: dict[str, list[str]] = field(default_factory=dict)                  # classe → propriedades de segredo sem [JsonIgnore]
    portas: list[Porta] = field(default_factory=list)
    entidades: set[str] = field(default_factory=set)
    grupos: dict[str, bool] = field(default_factory=dict)                          # MapX → chamado já protegido
    fatos: FatosCs = field(default_factory=FatosCs)
    extensoes: dict[str, FatosCs] = field(default_factory=dict)                    # AddX/UseX/MapX → o que ele liga
    metodos: list[Metodo] = field(default_factory=list)
    tratam: dict[str, set[str]] = field(default_factory=dict)                      # mensagem → classes que a tratam
    filtro_de_dono: bool = False                                                   # HasQueryFilter por usuário ou inquilino


# ---------------------------------------------------------------- coleta de um arquivo
def _rota_do_atributo(atributo: str) -> str:
    achado = re.search(r"\(\s*(?:template\s*:\s*|Name\s*=\s*\"[^\"]*\"\s*,\s*)?@?\"([^\"]*)\"", atributo)
    return achado.group(1) if achado else ""


def _juntar_rota(base: str, rota: str, classe: str, acao: str) -> str:
    inteira = rota.lstrip("~") if rota.startswith(("/", "~/")) else "/".join(p.strip("/") for p in (base, rota) if p.strip("/"))
    inteira = re.sub(r"(?i)\[action\]", re.sub(r"Async$", "", acao), inteira)
    return "/" + re.sub(r"(?i)\[controller\]", re.sub(r"Controller$", "", classe), inteira).strip("/")


def _fatos_do_texto(t: str) -> FatosCs:
    fatos = FatosCs()
    fatos.host = bool(re.search(r"\bWebApplication\.Create|\bUseStartup<|\bWebHost\.|\bIApplicationBuilder\b|HttpConfiguration\b|HttpApplication\b", t))
    fatos.autentica = bool(re.search(r"\bAdd(?:Authentication|JwtBearer|OpenIdConnect|MicrosoftIdentity\w*|Identity(?:Core|Server|ApiEndpoints)?|"
                                     r"OpenIddict|CognitoIdentity|Negotiate|Certificate|ApiKey\w*|Keycloak\w*|AuthenticationSchemes?)\b|"
                                     r"\bUse(?:JwtBearerAuthentication|OAuth\w*|CookieAuthentication|OpenIdConnectAuthentication|Cognito\w*)\(|"
                                     r"\bAddAuthenticationJwtBearer\(|\bUseAuthentication\(", t))
    fatos.politica_padrao = bool(re.search(r"\bSetFallbackPolicy\(|\bFallbackPolicy\s*=(?!\s*null)", t))
    fatos.filtro_global = bool(re.search(r"Filters\.Add(?:<\w*Authoriz\w*>\(|\(\s*new\s+(?:\w+\.)*\w*Authoriz\w*)|\bfilters\.Add\(\s*new\s+(?:\w+\.)*\w*Authoriz\w*|"
                                         r"\bAuthorizeFilter\b", t))
    fatos.controllers_protegidos = bool(re.search(r"\bMap(?:Controllers|ControllerRoute|DefaultControllerRoute)\((?:[^()]|\([^()]*\))*\)\s*"
                                                  r"(?:\.\w+\((?:[^()]|\([^()]*\))*\)\s*)*\.RequireAuthorization\(", t))
    fatos.paginas_protegidas = bool(re.search(r"\bAuthorizeFolder\(\s*\"/\"|\bMapRazorPages\(\)\s*\.RequireAuthorization\(|"
                                              r"\bMapRazorComponents<\w+>\(\)[\s\S]{0,200}\.RequireAuthorization\(", t))
    fatos.limite_de_taxa = bool(re.search(r"\bAddRateLimiter\(|\bUseIpRateLimiting\(|\bUseClientRateLimiting\(|\bUseRateLimiter\(|\bEnableRateLimiting\b", t))
    fatos.cookie = bool(re.search(r"\bAddCookie\(|\bAddIdentity\w*[<(]|\bAddDefaultIdentity<|\bAddOpenIdConnect\(|\bCookieAuthentication\b|\bAddSession\(", t))
    fatos.html = bool(re.search(r"\bAdd(?:ControllersWithViews|RazorPages|ServerSideBlazor|RazorComponents|Mvc)\(|\bMap(?:FallbackToFile|RazorPages)\(|\bUseSpa\(", t))
    fatos.csp = bool(re.search(r"Content-Security-Policy|\bUseCsp\(|\bUseSecurityHeaders\(|ContentSecurityPolicy", t))
    fatos.hsts = bool(re.search(r"\bUseHsts\(|Strict-Transport-Security|\bUseSecurityHeaders\(", t))
    fatos.certificado = bool(re.search(r"CertificateAuthenticationDefaults|\.AddCertificate\(|ClientCertificateMode\.|GetClientCertificateAsync|Connection\.ClientCertificate", t))
    fatos.usados = {u.split(".")[-1] for u in re.findall(r"\bUseMiddleware<\s*([\w.]+)|\.((?:Use|Add|Map|Configure)[A-Z]\w+)\s*[(<]", t) for u in u if u}
    return fatos


def _fatos(f: FonteCs) -> FatosCs:
    fatos = _fatos_do_texto(f.codigo)
    for classe in f.nos["class_declaration"]:
        texto = f.t(classe)
        if re.search(r"\bInvoke(?:Async)?\s*\(\s*HttpContext\b|\bDelegatingHandler\b|\bIEndpointFilter\b|IAsyncActionFilter|ActionFilterAttribute|"
                     r"IAsyncAuthorizationFilter|IAuthorizationFilter", texto[:6000]) and \
                re.search(r"\b(?:401|403)\b|Status40[13]\w+|Unauthorized\w*[(;]|Forbid\w*\(|HttpStatusCode\.(?:Unauthorized|Forbidden)", texto):
            fatos.middlewares.add(f.t(classe.child_by_field_name("name")))
    for m in RE_AUTORIZACAO_COMENTADA.finditer(f.texto):
        if re.search(r"UseAuthentication|UseAuthorization|AuthorizeFilter|FallbackPolicy", m.group(1)):
            fatos.comentada = (f.caminho, f.texto.count("\n", 0, m.start(1)) + 1, m.group(1).strip()[:120])
            break
    return fatos


def coletar(f: FonteCs) -> ColetaCs:
    coleta = ColetaCs(f.caminho, fatos=_fatos(f))
    coleta.entidades = {m.split(".")[-1] for m in re.findall(r"\bDbSet\s*<\s*([\w.]+)\s*>", f.codigo)}
    coleta.metodos = coletar_metodos(f)
    coleta.filtro_de_dono = bool(re.search(r"HasQueryFilter\([^;]{0,300}(?i:tenant|usuario|user|inquilino|empresa|cliente)", f.codigo))
    for tipo in ("class_declaration", "record_declaration"):
        for classe in f.nos[tipo]:
            nome = f.t(classe.child_by_field_name("name"))
            atributos, bases = f.atributos(classe), [_sem_generico(b).split(".")[-1] for b in f.bases(classe)]
            for base in f.bases(classe):
                if tratada := RE_TRATADOR.match(base):
                    coleta.tratam.setdefault(tratada.group(1), set()).add(nome)
            anteriores = coleta.classes.get(nome, ([], []))
            coleta.classes[nome] = (anteriores[0] + atributos, anteriores[1] + bases)
            segredos = [n for n, attrs in _propriedades(f, classe) if RE_CAMPO_SENSIVEL.match(n) and not re.search(r"JsonIgnore|IgnoreDataMember|"
                                                                                                                  r"SwaggerIgnore", attrs)]
            if segredos:
                coleta.sensiveis[nome] = segredos
            coleta.portas += _portas_da_classe(f, classe, nome, atributos, bases)
    coleta.portas += _portas_mapeadas(f, coleta)
    for metodo in f.nos["method_declaration"]:
        nome = f.t(metodo.child_by_field_name("name"))
        if re.match(r"(?:Use|Add|Map|Configure)[A-Z]", nome):
            corpo = f.codigo.encode("utf-8")[metodo.start_byte:metodo.end_byte].decode("utf-8", errors="replace") if f.codigo.isascii() else f.t(metodo)
            coleta.extensoes[nome] = _fatos_do_texto(corpo).juntar(coleta.extensoes.get(nome, FatosCs()))
    comentadas = [f.texto.count("\n", 0, m.start(1)) + 1 for m in RE_AUTORIZACAO_COMENTADA.finditer(f.texto)
                  if not re.search(r"UseAuth|AuthorizeFilter|FallbackPolicy", m.group(1))]
    for c in comentadas:  # comentário colado no método: vale para o primeiro endpoint depois dele
        if depois := [p for p in coleta.portas if 0 <= p.linha - c <= 12]:
            primeira = min(p.linha for p in depois)
            for porta in (p for p in depois if p.linha == primeira):
                porta.comentada = c
    return coleta


def _propriedades(f: FonteCs, classe):
    corpo = classe.child_by_field_name("body")
    for m in (corpo.children if corpo is not None else []):
        if m.type == "property_declaration" and "public" in {f.t(c) for c in m.children if c.type == "modifier"}:
            yield f.t(m.child_by_field_name("name")), " ".join(f.atributos(m))
    primario = next((c for c in classe.children if c.type == "parameter_list"), None)
    if classe.type == "record_declaration" and primario is not None:
        for p in (c for c in primario.children if c.type == "parameter"):
            yield f.t(p.child_by_field_name("name")), f.t(p)


def _acesso_pelos_atributos(da_classe: list[str], do_metodo: list[str]) -> tuple[str, str]:
    protege = next((a for a in do_metodo if RE_ATRIBUTO_DE_ACESSO.match(a)), None)
    protege_classe = next((a for a in da_classe if RE_ATRIBUTO_DE_ACESSO.match(a)), None)
    if any(RE_ANONIMO.match(a) for a in da_classe):
        return ANONIMO_DECLARADO, "[AllowAnonymous] na classe" + (f" anula [{protege[:50]}] do método" if protege else "")
    if any(RE_ANONIMO.match(a) for a in do_metodo):
        return ANONIMO_DECLARADO, "[AllowAnonymous]"
    if protege or protege_classe:
        return PROTEGIDO, f"[{(protege or protege_classe)[:60]}]"
    return ANONIMO, ""


def _tipos_devolvidos(f: FonteCs, metodo, atributos: list[str]) -> list[str]:
    texto = f.t(metodo.child_by_field_name("returns")) if metodo.type == "method_declaration" else ""
    texto += " ".join(a for a in atributos if "ProducesResponseType" in a)
    comuns = {"Task", "ValueTask", "ActionResult", "IActionResult", "IEnumerable", "List", "IReadOnlyList", "ICollection", "IList", "IResult", "Results", "Ok",
              "NotFound", "NoContent", "BadRequest", "typeof", "ProducesResponseType", "StatusCodes", "Created", "IAsyncEnumerable", "string", "int", "bool"}
    return [t for t in re.findall(r"[A-Za-z_]\w*", texto) if t not in comuns and t[:1].isupper()]


def _portas_da_classe(f: FonteCs, classe, nome: str, atributos: list[str], bases: list[str]):
    controlador = nome.endswith("Controller") or any(b in ("Controller", "ControllerBase", "ApiController", "ODataController") or
                                                     b.endswith("Controller") for b in bases)
    hub, pagina = any(b == "Hub" for b in bases), "PageModel" in bases
    fast = next((b for b in bases if re.fullmatch(r"Endpoint(?:WithoutRequest|WithMapping)?|Ep", b)), None)
    corpo = classe.child_by_field_name("body")
    if "abstract" in {f.t(c) for c in classe.children if c.type == "modifier"} or corpo is None:
        return
    if fast:
        texto = f.t(corpo)
        rota = re.search(r"\b(Get|Post|Put|Delete|Patch)\(\s*\$?\"([^\"]+)\"", texto)
        if rota:
            aberto = "AllowAnonymous(" in texto
            yield Porta(rota.group(1).upper(), "/" + rota.group(2).lstrip("/"), f.caminho, f.linha(classe), "HandleAsync", nome,
                        ANONIMO_DECLARADO if aberto else PROTEGIDO, "AllowAnonymous()" if aberto else "FastEndpoints exige login por padrão",
                        linha_final=classe.end_point[0] + 1, limitada="Throttle(" in texto, confere_assinatura=bool(RE_CONFERE_ASSINATURA.search(texto)))
        return
    rota_base = next((_rota_do_atributo(a) for a in atributos if re.match(r"(?:\w+\.)*Route(?:Prefix)?\b", a)), "")
    for metodo in (m for m in corpo.children if m.type == "method_declaration"):
        do_metodo, acao = f.atributos(metodo), f.t(metodo.child_by_field_name("name"))
        simples = [re.match(r"(?:\w+\.)*(\w+)", a).group(1) for a in do_metodo]
        verbos = [(VERBOS[v], _rota_do_atributo(a)) for v, a in zip(simples, do_metodo) if v in VERBOS]
        servico, texto_metodo = "WebMethod" in simples, f.t(metodo)
        lambda_aws = any("APIGateway" in t and "Request" in t for t, _, _ in f.parametros(metodo)) or "LambdaFunction" in simples
        gatilho = re.search(r"\[\s*HttpTrigger\(\s*AuthorizationLevel\.(\w+)([^\]]*)\]", texto_metodo[:1500])
        if not (servico or lambda_aws or gatilho or ((controlador or hub or pagina) and f.eh_porta(metodo))):
            continue
        acesso, motivo = _acesso_pelos_atributos(atributos, do_metodo)
        comum = dict(arquivo=f.caminho, linha=f.linha(metodo.child_by_field_name("name")), nome=acao, classe=nome, acesso=acesso, motivo=motivo,
                     parametros=[n for _, n, _ in f.parametros(metodo)], linha_final=metodo.end_point[0] + 1,
                     confere_assinatura=bool(RE_CONFERE_ASSINATURA.search(texto_metodo)), devolve=_tipos_devolvidos(f, metodo, do_metodo),
                     limitada=any(a.startswith("EnableRateLimiting") for a in do_metodo + atributos))
        if gatilho:
            nivel = gatilho.group(1)
            rota = re.search(r"Route\s*=\s*\"([^\"]*)\"", gatilho.group(2))
            verbos_do_gatilho = re.findall(r"\"(get|post|put|delete|patch)\"", gatilho.group(2), re.I) or ["get/post"]
            yield Porta("/".join(v.upper() for v in verbos_do_gatilho), "/api/" + (rota.group(1) if rota else acao), tipo="function",
                        **{**comum, "acesso": ANONIMO if nivel == "Anonymous" and acesso != PROTEGIDO else PROTEGIDO,
                           "motivo": f"AuthorizationLevel.{nivel}"})
        elif hub:
            yield Porta("HUB", f"{nome}.{acao}", tipo="hub", **comum)
        elif servico:
            yield Porta("SOAP", f"{nome}.{acao}", tipo="asmx", **comum)
        elif lambda_aws and not controlador:
            yield Porta("LAMBDA", f"{nome}.{acao}", tipo="lambda", **{**comum, "acesso": PROPRIO, "motivo": "quem autoriza é o API Gateway"})
        elif pagina:
            yield Porta(re.match(r"On(Get|Post|Put|Delete)", acao).group(1).upper(), "/" + re.sub(r"(?:Page)?Model$", "", nome), tipo="pagina", **comum)
        else:
            rota_propria = next((_rota_do_atributo(a) for a in do_metodo if re.match(r"(?:\w+\.)*Route\b", a)), "")
            for verbo, rota in verbos or [("GET/POST", "")]:
                convencional = not (rota or rota_propria or rota_base)
                yield Porta(verbo, f"/{re.sub(r'Controller$', '', nome)}/{acao}" if convencional else
                            _juntar_rota(rota_base, rota or rota_propria, nome, acao), **comum)


def _cadeia(f: FonteCs, no) -> tuple[list[tuple[str, object]], object]:
    """Chamadas encadeadas em torno de `no`, da raiz até o fim da instrução, e a expressão raiz."""
    dentro, atual = [], no
    while atual is not None and atual.type == "invocation_expression":
        dentro.append((f.chamada(atual)[1], atual))
        funcao = atual.child_by_field_name("function")
        atual = funcao.child_by_field_name("expression") if funcao is not None and funcao.type == "member_access_expression" else None
    raiz, fora, externo = atual, [], no
    while externo.parent is not None and externo.parent.type == "member_access_expression" and externo.parent.parent is not None and \
            externo.parent.parent.type == "invocation_expression":
        externo = externo.parent.parent
        fora.append((f.chamada(externo)[1], externo))
    return list(reversed(dentro)) + fora, raiz


def _protecao(f: FonteCs, cadeia) -> str | None:
    nomes = [n for n, _ in cadeia]
    if "AllowAnonymous" in nomes:
        return ANONIMO_DECLARADO
    return PROTEGIDO if any(n in ("RequireAuthorization", "RequireScope", "RequireRole") or
                            (n in ("AddEndpointFilter", "WithMetadata") and re.search(r"(?i)auth|apikey|token|autentic", f.t(no)[-400:]))
                            for n, no in cadeia) else None


def _portas_mapeadas(f: FonteCs, coleta: ColetaCs):
    grupos: dict[tuple[int, str], tuple[bool, str]] = {}

    def chave(no, nome: str) -> tuple[int, str]:
        dono = f.metodo(no)
        return (dono.id if dono is not None else 0), nome

    def do_grupo(raiz, cadeia) -> tuple[bool, str]:
        herdado, prefixo = grupos.get(chave(raiz, f.t(raiz)), (False, "")) if raiz is not None and raiz.type == "identifier" else (False, "")
        for nome, no in cadeia:
            if nome == "MapGroup":
                valor = f.argumento(no, 0)
                if valor is not None and valor.type in ("this", "this_expression"):
                    dona = f.classe(no)
                    prefixo += "/api/" + (f.t(dona.child_by_field_name("name")) if dona is not None else "")
                else:
                    texto = f.constante(valor).strip('$@"') if valor is not None else ""
                    prefixo += "/" + texto.strip("/") if re.fullmatch(r"[\w/{}:.\-?*]*", texto) else "/…"
        return herdado, prefixo

    for declarador in f.nos["variable_declarator"]:
        valor = f.valor_declarado(declarador)
        if valor is not None and valor.type == "invocation_expression":
            cadeia, raiz = _cadeia(f, valor)
            if any(n in ("MapGroup", "NewVersionedApi") for n, _ in cadeia):
                herdado, prefixo = do_grupo(raiz, cadeia)
                grupos[chave(declarador, f.t(declarador.child_by_field_name("name")))] = (herdado or _protecao(f, cadeia) == PROTEGIDO, prefixo)
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if nome == "RequireAuthorization" and re.fullmatch(r"\w+", receptor):
            grupos[chave(no, receptor)] = (True, grupos.get(chave(no, receptor), (False, ""))[1])
    metodos = {f.t(m.child_by_field_name("name")): m for m in f.nos["method_declaration"]}
    for no in f.nos["invocation_expression"]:
        receptor, nome = f.chamada(no)
        if re.match(r"^(?:Map|Add)[A-Z]\w+$", nome) and receptor and not re.match(
                r"^Map(?:Get|Post|Put|Delete|Patch|Methods|Group|Hub|Controllers?|Fallback|Razor|Health|Default|Metrics|Prometheus|Static|Open|Swagger|Grpc|"
                r"GraphQL|Scalar|Area|When)|^Add(?!\w*(?:Endpoint|Route|Api))", nome):
            cadeia, raiz = _cadeia(f, no)
            do_pai = grupos.get(chave(raiz, f.t(raiz)), (False, ""))[0] if raiz is not None else False
            protegido = _protecao(f, cadeia) == PROTEGIDO or do_pai
            coleta.grupos[nome] = coleta.grupos.get(nome, True) and protegido
        verbo = re.match(r"^Map(Get|Post|Put|Delete|Patch|Methods|Hub|GrpcService|GraphQL|Fallback)$", nome)
        if not verbo or (verbo.group(1) == "Fallback" and not f.argumentos(no)) or f.so_em_desenvolvimento(no):
            continue
        dentro = f.metodo(no)
        if dentro is not None and dentro.type == "method_declaration" and re.match(r"^Map(?:Get|Post|Put|Delete|Patch|Methods)$",
                                                                                  f.t(dentro.child_by_field_name("name"))):
            continue  # atalho do projeto em volta do MapX: a porta é quem chama o atalho
        cadeia, raiz = _cadeia(f, no)
        posicao = next(i for i, (_, n) in enumerate(cadeia) if n.id == no.id)
        proprio = _protecao(f, cadeia[posicao:])
        herdado, prefixo = do_grupo(raiz, cadeia[:posicao])
        protegido = herdado or _protecao(f, cadeia[:posicao]) == PROTEGIDO
        argumentos = f.argumentos(no)
        rota = next((f.t(v).strip('$@"') for _, v in argumentos if v.type in ("string_literal", "verbatim_string_literal", "interpolated_string_expression")), "")
        manipulador = next((v for _, v in reversed(argumentos) if v.type in ("lambda_expression", "anonymous_method_expression", "identifier",
                                                                             "member_access_expression")), None)
        nome_manipulador = f.t(manipulador).split(".")[-1] if manipulador is not None and manipulador.type in ("identifier", "member_access_expression") else ""
        do_metodo = metodos.get(nome_manipulador)
        alvo = do_metodo if do_metodo is not None else manipulador
        atributos = f.atributos(alvo) if alvo is not None else []
        if proprio is None and any(RE_ANONIMO.match(a) for a in atributos):
            proprio = ANONIMO_DECLARADO
        elif proprio is None and any(RE_ATRIBUTO_DE_ACESSO.match(a) for a in atributos):
            proprio = PROTEGIDO
        acesso = proprio or (PROTEGIDO if protegido else ANONIMO)
        tipo = {"Hub": "hub", "GrpcService": "grpc", "GraphQL": "graphql"}.get(verbo.group(1), "endpoint")
        generico = re.search(r"<\s*([\w.]+)", f.t(no.child_by_field_name("function")).rpartition(nome)[2])
        texto_alvo = f.t(alvo) if alvo is not None else ""
        politica = next((f.t(f.argumentos(n)[0][1]) for nome_da_chamada, n in cadeia if nome_da_chamada == "RequireAuthorization" and f.argumentos(n)), "")
        if manipulador is not None and manipulador.type == "lambda_expression" and re.fullmatch(
                r"\(\s*\)\s*=>\s*(?:(?:Typed)?Results\.(?:Redirect|LocalRedirect|Ok|NoContent|Text)\(\s*(?:\"[^\"]*\")?\s*\)|\"[^\"]*\")", texto_alvo.strip()):
            acesso, tipo = "resposta fixa", "fixo"
        yield Porta({"hub": "HUB", "grpc": "GRPC", "graphql": "GRAPHQL"}.get(tipo, verbo.group(1).upper()),
                    "/" + "/".join(p.strip("/") for p in (prefixo, rota or ("graphql" if tipo == "graphql" else "")) if p.strip("/")) if tipo != "grpc" else
                    (generico.group(1) if generico else ""), f.caminho, f.linha(alvo) if do_metodo is not None else f.linha(no),
                    nome_manipulador or "lambda", generico.group(1).split(".")[-1] if generico and tipo in ("hub", "grpc", "graphql") else "", acesso,
                    ("RequireAuthorization" + (f"(Policy: {politica})" if politica else "")) if acesso == PROTEGIDO else "AllowAnonymous" if acesso == ANONIMO_DECLARADO else "", tipo,
                    f.t(dentro.child_by_field_name("name")) if dentro is not None and dentro.type == "method_declaration" else "",
                    [n for _, n, _ in f.parametros(alvo)] if alvo is not None and alvo.type in CHAMAVEIS else [],
                    alvo.end_point[0] + 1 if alvo is not None else 0, confere_assinatura=bool(RE_CONFERE_ASSINATURA.search(texto_alvo)),
                    limitada=any(n == "RequireRateLimiting" for n, _ in cadeia),
                    devolve=_tipos_devolvidos(f, do_metodo, atributos) if do_metodo is not None else [])


# ---------------------------------------------------------------- junta os arquivos
def _fatos_completos(projeto: str, coletas: dict[str, list[ColetaCs]], referencias: dict[str, set[str]]) -> FatosCs:
    """Os fatos do projeto e os que ele liga chamando `AddX()`/`UseX()` dos projetos que referencia."""
    fatos = FatosCs()
    for c in coletas.get(projeto, []):
        fatos.juntar(c.fatos)
    extensoes: dict[str, FatosCs] = {}
    alcance, pilha = set(), [projeto]
    while pilha:
        atual = pilha.pop()
        if atual in alcance:
            continue
        alcance.add(atual)
        pilha += referencias.get(atual, set())
        for c in coletas.get(atual, []):
            fatos.middlewares |= c.fatos.middlewares
            if atual != projeto:
                for nome, f in c.extensoes.items():
                    extensoes[nome] = f if nome not in extensoes else FatosCs().juntar(extensoes[nome]).juntar(f)
    seguidos: set[str] = set()
    while novos := (fatos.usados & extensoes.keys()) - seguidos:
        for nome in novos:
            seguidos.add(nome)
            fatos.usados |= extensoes[nome].usados
            for campo in FatosCs.PROTEGEM:
                setattr(fatos, campo, getattr(fatos, campo) or getattr(extensoes[nome], campo))
    return fatos


def resolver(coletas: dict[str, list[ColetaCs]], referencias: dict[str, set[str]]) -> dict[str, tuple[list[Porta], FatosCs]]:
    """{projeto: (portas com o acesso final, fatos do host)}. `referencias`: projeto → projetos que ele referencia."""
    classes: dict[str, tuple[list[str], list[str]]] = {}
    grupos: dict[str, bool] = {}
    for lista in coletas.values():
        for c in lista:
            for nome, (atributos, bases) in c.classes.items():
                antes = classes.get(nome, ([], []))
                classes[nome] = (antes[0] + atributos, antes[1] + bases)
            for nome, protegido in c.grupos.items():
                grupos[nome] = grupos.get(nome, True) and protegido
    completos = {projeto: _fatos_completos(projeto, coletas, referencias) for projeto in coletas}
    hospeda: dict[str, set[str]] = defaultdict(set)
    for projeto in coletas:
        pilha, vistos = list(referencias.get(projeto, set())), set()
        while pilha:
            atual = pilha.pop()
            if atual not in vistos:
                vistos.add(atual)
                pilha += referencias.get(atual, set())
                if completos[projeto].host:
                    hospeda[atual].add(projeto)

    def herdados(nome: str, vistos: frozenset = frozenset()) -> list[str]:
        if nome in vistos or nome not in classes:
            return []
        atributos, bases = classes[nome]
        return atributos + [a for b in bases for a in herdados(b, vistos | {nome})]

    def final(p: Porta, host: FatosCs) -> tuple[str, str]:
        da_base = herdados(p.classe) if p.classe else []
        if any(RE_ANONIMO.match(a) for a in da_base):
            return ANONIMO_DECLARADO, "[AllowAnonymous] na classe base"
        if any(RE_ATRIBUTO_DE_ACESSO.match(a) for a in da_base):
            return PROTEGIDO, "[Authorize] herdado da classe base"
        if host.politica_padrao and host.autentica:
            return PROTEGIDO, "política padrão exige login"
        if (host.filtro_global or host.controllers_protegidos) and p.tipo == "endpoint" and p.classe:
            return PROTEGIDO, "filtro global" if host.filtro_global else "MapControllers().RequireAuthorization()"
        if host.paginas_protegidas and p.tipo == "pagina":
            return PROTEGIDO, "pasta de páginas protegida"
        if p.grupo and grupos.get(p.grupo):
            return PROTEGIDO, f"{p.grupo}() mapeado com RequireAuthorization"
        if host.middleware_proprio:
            return PROPRIO, f"{host.middleware_proprio} responde 401: confira se cobre esta rota"
        return ANONIMO, ""

    saida = {}
    for projeto, lista in coletas.items():
        portas = [p for c in lista for p in c.portas]
        # biblioteca: valem os hosts que a usam, e vence o que protege menos
        hosts = [completos[h] for h in sorted(hospeda[projeto])] if hospeda[projeto] and not completos[projeto].autentica else [completos[projeto]]
        for p in (p for p in portas if p.acesso == ANONIMO):
            p.acesso, p.motivo = min((final(p, h) for h in hosts), key=lambda r: (ANONIMO, ANONIMO_DECLARADO, PROPRIO, PROTEGIDO).index(r[0]))
        saida[projeto] = (portas, hosts[0])
    return saida


# ---------------------------------------------------------------- aviso de fora (webhook)
def confirma_o_pagamento(codigo: str) -> bool:
    """Busca o pagamento no provedor e compara o valor: é o que faz o consumidor de quem só guarda o aviso na porta."""
    return bool(RE_CONFERE_NO_PROVEDOR.search(codigo) and RE_COMPARA_O_VALOR.search(codigo))


def _assina_o_refeito(texto: str) -> bool:
    """O HMAC sai do objeto transformado de novo em JSON. Método a método, que o mesmo nome noutro método é outra variável."""
    for posicao, bloco in enumerate(texto.split("\f")):
        if not RE_ASSINATURA_DO_AVISO.search(bloco):
            continue
        refeito = "|".join([_REFAZ, *sorted({rf"\b{re.escape(m.group(1))}\b" for m in RE_REFEITO.finditer(bloco)})])
        # na própria porta vale também entregar o texto refeito a quem confere: `AssinaturaValida(JsonSerializer.Serialize(aviso), …)`
        if re.search(rf"(?:{_CALCULA}{'' if posicao else '|' + _ASSINATURA})[^;\n]{{0,240}}(?:{refeito})", bloco):
            return True
    return False


def conferir_aviso(p: Porta, texto: str, confirma_depois: Callable[[], bool] = lambda: False) -> None:
    """Pergunta ao código que a porta alcança (`texto`, sem comentários) se ele trata o que todo aviso de fora precisa. `confirma_depois` olha o resto do projeto."""
    p.confere_assinatura = p.confere_assinatura or bool(RE_ASSINATURA_DO_AVISO.search(texto))
    if p.confere_assinatura and _assina_o_refeito(texto):
        p.falta.append("a assinatura é calculada sobre o JSON refeito, não sobre os bytes recebidos: um espaço ou campo desconhecido a mais já muda o resultado")
    if p.confere_assinatura and not RE_HORA_DO_AVISO.search(texto):
        p.falta.append("não vi conferência da hora do envio (um aviso capturado vale para sempre)")
    if not RE_AVISO_REPETIDO.search(texto):
        p.falta.append("não vi recusa de aviso repetido (id do evento com índice único)")
    if RE_AVISO_DE_DINHEIRO.search(f"{p.rota} {p.nome} {texto}") and not RE_CONFERE_NO_PROVEDOR.search(texto) and not confirma_depois():
        p.falta.append("fala de dinheiro e não vi busca de valor e situação na API do provedor antes do efeito")


def avaliar_aviso(p: Porta, sem_assinatura: str) -> list[Achado]:
    resto = "; ".join(p.falta)
    if sem_assinatura and not p.confere_assinatura:
        return [_achado("webhook-sem-assinatura", p, sem_assinatura + (f" Além disso, {resto}." if resto else ""), certeza=CANDIDATO)]
    if not p.falta:
        return []
    return [_achado("webhook-incompleto", p, f"{resto[0].upper()}{resto[1:]}. Confira no que ele chama e no consumidor da fila.", certeza=CANDIDATO,
                    gravidade="alta" if "dinheiro" in resto else "media")]


# ---------------------------------------------------------------- achados
def _achado(regra: str, p: Porta, detalhe: str, **extra) -> Achado:
    return Achado(regra, p.arquivo, p.linha, extra.pop("trecho", p.assinatura), detalhe, portas=[p.assinatura], **extra)


def avaliar(projeto: str, portas: list[Porta], fatos: FatosCs, entidades: set[str], sensiveis: dict[str, list[str]]) -> list[Achado]:
    achados: list[Achado] = []
    portas = [p for p in portas if not de_teste(p.arquivo) and p.tipo != "fixo"]
    if not portas:
        return achados
    comuns = [p for p in portas if not RE_PORTA_INOFENSIVA.search(p.rota)]
    abertas = [p for p in comuns if p.acesso == ANONIMO]
    sem_nada = not fatos.autentica and not fatos.middleware_proprio and not any(p.acesso == PROTEGIDO for p in portas)
    if sem_nada and abertas:
        p = next((x for x in abertas if RE_ALTERA.match(x.verbo)), abertas[0])
        lista = "; ".join(x.assinatura for x in abertas[:12]) + (f"; e mais {len(abertas) - 12}" if len(abertas) > 12 else "")
        comentada = f" A autenticação está comentada em {fatos.comentada[0]}:{fatos.comentada[1]}." if fatos.comentada else ""
        if marcadas := [x for x in abertas if x.comentada]:
            comentada += f" {len(marcadas)} endpoint(s) têm o [Authorize] comentado (o primeiro em {marcadas[0].arquivo}:{marcadas[0].comentada})."
        achados.append(Achado("api-sem-autenticacao", p.arquivo, p.linha, projeto,
                              f"{len(abertas)} endpoints e nenhuma autenticação no código do projeto.{comentada} Rotas: {lista}.",
                              PROVADO, "alta", portas=[x.assinatura for x in abertas]))
    else:
        por_classe: dict[tuple[str, str], list[Porta]] = defaultdict(list)
        for p in abertas:
            if not RE_PORTA_DE_LOGIN.search(p.rota + p.nome) and not RE_PORTA_DE_AVISO.search(p.rota + p.nome):
                por_classe[(p.arquivo, p.classe or p.grupo)].append(p)
        for (arquivo, classe), grupo in por_classe.items():
            altera, comentada = [p for p in grupo if RE_ALTERA.match(p.verbo)], [p for p in grupo if p.comentada]
            p = (comentada or altera or grupo)[0]
            lista = "; ".join(x.assinatura for x in grupo[:8]) + (f"; e mais {len(grupo) - 8}" if len(grupo) > 8 else "")
            achados.append(Achado("endpoint-sem-autenticacao", arquivo, p.linha, f"{classe or p.nome}: {lista}",
                                  (f"A proteção está comentada na linha {p.comentada}. " if comentada else "") +
                                  f"{len(grupo)} endpoint(s) sem [Authorize], política padrão ou filtro à vista" +
                                  (f", {len(altera)} altera(m) dado." if altera else "."), PROVADO,
                                  "alta" if altera or comentada else "media", portas=[x.assinatura for x in grupo]))
        if abertas and fatos.autentica and not fatos.politica_padrao:
            primeira = next((p for p in portas if p.acesso == PROTEGIDO), portas[0])
            achados.append(Achado("sem-politica-padrao", primeira.arquivo, primeira.linha, projeto,
                                  f"O projeto autentica, mas {len(abertas)} de {len(portas)} endpoints dependem de alguém lembrar do [Authorize]."))
    for p in portas:
        if p.acesso == ANONIMO_DECLARADO and "anula" in p.motivo:
            achados.append(_achado("autorizacao-ignorada", p, f"{p.motivo}: qualquer um chama."))
        elif p.acesso == ANONIMO_DECLARADO and RE_ALTERA.match(p.verbo) and not RE_PORTA_DE_LOGIN.search(p.rota + p.nome) and \
                not RE_PORTA_DE_AVISO.search(p.rota + p.nome) and not RE_PORTA_INOFENSIVA.search(p.rota):
            achados.append(_achado("endpoint-sem-autenticacao", p, f"{p.motivo}: aberto de propósito e altera dado ou dispara ação; confirme o motivo.",
                                   certeza=CANDIDATO, gravidade="media"))
        if p.recebe_aviso and (p.aberta or fatos.certificado and re.search(r"(?i)webhook|postback|callback", p.rota)):
            achados += avaliar_aviso(p, "Recebe aviso de fora e nem o método nem o que ele chama confere assinatura." if p.aberta else "")
        if p.verbo.startswith("GET") and (secretos := [x for x in p.parametros if RE_PARAMETRO_SECRETO.match(x)]):
            achados.append(_achado("segredo-na-url", p, f"`{secretos[0]}` vai na URL."))
        elif p.verbo.startswith("GET") and re.search(r"(?i)\{cpf\b", p.rota):
            achados.append(_achado("segredo-na-url", p, "CPF na URL fica no log de acesso (dado pessoal, LGPD).", gravidade="baixa"))
        for tipo in p.devolve:
            campos = sensiveis.get(tipo, [])
            if tipo in entidades and campos:
                achados.append(_achado("resposta-com-dado-sensivel", p, f"Devolve a entidade `{tipo}`, que tem {', '.join(campos[:4])}."))
                break
            senhas = [c for c in campos if re.search(r"(?i)senha|password|salt|secret|segredo|cvv|pin$", c)]
            if tipo not in entidades and senhas:
                achados.append(_achado("resposta-com-dado-sensivel", p, f"`{tipo}` tem {', '.join(senhas[:4])}; confira se sai preenchido.",
                                       certeza=CANDIDATO, gravidade="media"))
                break
    tentativas = [p for p in portas if p.aberta and RE_PORTA_DE_LOGIN.search(p.rota + p.nome) and p.verbo.startswith(("POST", "GET/POST", "PUT"))
                  and not p.limitada]
    if tentativas and not fatos.limite_de_taxa:
        achados.append(Achado("sem-limite-de-tentativas", tentativas[0].arquivo, tentativas[0].linha, "; ".join(p.assinatura for p in tentativas[:6]),
                              "Nenhum limitador no código do projeto; confira se o gateway ou o WAF limita por conta e por IP.", CANDIDATO,
                              portas=[p.assinatura for p in tentativas]))
    if fatos.html and fatos.host and not fatos.csp:
        p = portas[0]
        achados.append(Achado("cabecalhos-de-seguranca", p.arquivo, p.linha, projeto, "O projeto serve página e não define Content-Security-Policy" +
                              ("" if fatos.hsts else " nem HSTS") + "; confira se o nginx ou o CloudFront acrescenta.", CANDIDATO))
    return achados
