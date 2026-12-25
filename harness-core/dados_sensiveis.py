#!/usr/bin/env python3
"""Dado sensível em texto e em nome de arquivo: o que não sai da máquina por commit, push, PR, MR ou ferramenta externa.

A credencial vem do detector da varredura (`fragilidades_config`). Aqui entra o resto da família: hash de senha, sal e chave
solta em hexadecimal; client ID, tenant e chave de telemetria; conta, endereço e recurso de nuvem; dado pessoal (LGPD, art. 5º);
arquivo que não se versiona; caminho com o usuário da máquina.

O que segura o falso positivo: dígito verificador (CPF, CNPJ, cartão, PIS), o nome ao lado do valor, e os valores que são
fictícios por convenção — os mesmos que a mensagem manda usar no lugar do dado de verdade. O que nenhuma expressão regular
vê (nome, endereço, saúde, valor de contrato, print com dado) está em `NAO_SE_VE`, para quem lê o diff.

Só texto entra e só achado sai: quem fala com o git é o `enviar.py`; quem usa isto no hook é o portão.
"""
from __future__ import annotations

import base64
import re
import struct
from collections.abc import Callable
from dataclasses import dataclass, field

import fragilidades_config as configuracao
from fragilidades import de_teste, mascarar

CREDENCIAL, HASH, IDENTIFICADOR, INFRA, PESSOAL, ARQUIVO, HARNESS, AUTOR = (
    "credencial", "hash", "identificador", "infraestrutura", "dado pessoal", "arquivo", "harness", "autor do commit")
CONSERTOS = {
    CREDENCIAL: "Tire do arquivo e leia de variável de ambiente, user-secrets ou cofre. Se já saiu desta máquina alguma vez, troque a credencial: apagar não basta.",
    HASH: "Hash de senha se quebra fora do sistema, e sal, pepper e chave de HMAC são segredo. Leia da configuração do ambiente, ou calcule no próprio teste.",
    IDENTIFICADOR: "Leia da configuração do ambiente. Sozinho não abre nada, mas diz a quem ataca onde tentar.",
    INFRA: "Leia da configuração do ambiente: conta, endereço e nome de recurso são o mapa de quem procura uma entrada.",
    PESSOAL: "Troque por dado fictício, que a conferência aceita: CPF 529.982.247-25, CNPJ 11.222.333/0001-81, cartão 4111 1111 1111 1111, (11) 98765-4321, nome@example.com.",
    ARQUIVO: "Tire do commit (`git reset -- <arquivo>`) e ponha no .gitignore.",
    HARNESS: "O harness é invisível para o time: tire o arquivo do commit, ou a menção do texto.",
    AUTOR: "O endereço vai gravado em cada commit e não sai mais. Pergunte à pessoa qual usar (`git config user.email`).",
}
NAO_SE_VE = ("nome completo, endereço, dado de saúde, salário, valor de contrato, lista de clientes, print ou foto com dado na tela, link interno, detalhe de falha ainda aberta")

# Não são de ninguém: publicados como exemplo pela Receita, pelas bandeiras, pelos provedores de pagamento e pela AWS.
FICTICIOS = {
    "52998224725", "11144477735", "12345678909", "39053344705", "98765432100", "00000000191",
    "11222333000181", "11444777000161", "12345678000195", "00000000000191", "12ABC34501DE35",
    "4111111111111111", "4242424242424242", "4012888888881881", "4000000000000002", "4000056655665556", "4235647728025682", "5555555555554444", "5105105105105100",
    "5200828282828210", "2223003122003222", "5031433215406351", "378282246310005", "371449635398431", "6011111111111117", "6011000990139424", "30569309025904",
    "38520000023237", "3530111333300000", "3566002020360505", "111122223333", "444455556666",
    "4BF92F3577B34DA6A3CE929D0E0E4736", "D41D8CD98F00B204E9800998ECF8427E", "DA39A3EE5E6B4B0D3255BFEF95601890AFD80709",
    "E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855", "AAD3B435B51404EEAAD3B435B51404EE", "31D6CFE0D16AE931B73C59D7E0C089C0",
}
_SEQUENCIAS = ("0123456789" * 4, "9876543210" * 4, "0123456789abcdef" * 5, "1234567890abcdef" * 5 + "0", "1234567890abcdef0", "fedcba9876543210" * 3, "abcdefghijklmnopqrstuvwxyz" * 2)
RE_GERADO = re.compile(r"(?i)\.(?:cd|rtf)$|(?:^|/)(?:package-lock\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|packages\.lock\.json|project\.assets\.json|poetry\.lock|uv\.lock|"
                       r"Pipfile\.lock|composer\.lock|Cargo\.lock|Gemfile\.lock|go\.sum|\.terraform\.lock\.hcl)$|\.min\.(?:js|css)$|\.(?:js|css)\.map$|\.svg$")
RE_DE_AUTORIA = re.compile(r"(?i)(?:^|/)(?:LICEN[CS]E|NOTICE|COPYING|AUTHORS|CONTRIBUTORS|CODE_OF_CONDUCT|THIRD[-_]?PARTY)[\w.-]*$|(?:^|/)\.mailmap$|(?:^|/)(?:wwwroot/lib|node_modules|vendor|bower_components|packages)/")


@dataclass(frozen=True)
class Dado:
    familia: str
    tipo: str
    linha: int
    valor: str = field(repr=False)

    @property
    def mascarado(self) -> str:
        return self.valor if self.familia in (ARQUIVO, HARNESS, AUTOR) else mascarar(self.valor)


class _Coleta:
    """Guarda cada valor uma vez: o primeiro detector que o reconhece dá o nome."""

    def __init__(self, texto: str):
        self.texto, self.dados, self._usados = texto, [], []

    def novo(self, inicio: int, fim: int, familia: str, tipo: str) -> None:
        if inicio < fim and not any(a < fim and inicio < b for a, b in self._usados):
            self._usados.append((inicio, fim))
            self.dados.append(Dado(familia, tipo, self.texto.count("\n", 0, inicio) + 1, self.texto[inicio:fim]))

    def linha_de(self, posicao: int) -> str:
        fim = self.texto.find("\n", posicao)
        return self.texto[self.texto.rfind("\n", 0, posicao) + 1:fim if fim >= 0 else len(self.texto)]


# ---------------------------------------------------------------- fictício × gerado por máquina
def _corrida(grupo: str) -> bool:
    return len(set(grupo)) == 1 or any(grupo in s for s in _SEQUENCIAS)


def ficticio(valor: str) -> bool:
    """Valor de exemplo: publicado como tal, um caractere repetido, sequência do teclado ou um pedaço que se repete."""
    nucleo = re.sub(r"[^0-9A-Za-z]", "", valor)
    grupos = re.findall(r"[0-9a-z]+", valor.lower())
    grupos = [g for g in grupos if re.search(r"\d", g)] or grupos
    quartos = [nucleo[i:i + 4] for i in range(0, len(nucleo), 4)]
    return not nucleo or nucleo.upper() in FICTICIOS or len(set(nucleo.lower())) <= 2 or all(map(_corrida, grupos)) or bool(re.fullmatch(r"(.{1,8})\1+", nucleo)) or \
        (len(nucleo) >= 16 and all(len(set(q)) == 1 for q in quartos))


RE_GUID = r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}"


def gerado(valor: str) -> bool:
    """Letra e número que se alternam, GUID ou hexadecimal longo: ninguém digitou isto. Nome legível (`loja-web-2`) não é."""
    if len(valor) < 10 or re.search(r"\s", valor) or ficticio(valor):
        return False
    tipos = ["0" if c.isdigit() else "a" if c.islower() else "A" for c in valor if c.isalnum()]
    trocas = sum(a != b for a, b in zip(tipos, tipos[1:]))  # sorteado troca de tipo em 6 de cada 10 letras; nome em CamelCase, em 3 ou 4
    return bool(re.fullmatch(RE_GUID + r"|[0-9a-fA-F]{16,}|\d{8,}", valor)) or len(re.findall(r"[A-Za-z](?=\d)|\d(?=[A-Za-z])", valor)) >= 3 or ("0" in tipos and len(tipos) >= 16 and trocas >= 0.45 * len(tipos))


# ---------------------------------------------------------------- por formato: (âncoras, padrão com o valor no grupo 1, o que é)
def _tabela(*linhas):
    return tuple((ancoras, re.compile(padrao), tipo) for ancoras, padrao, tipo in linhas)


HASHES = _tabela(
    (("$2",), r"(\$2[abxy]?\$\d\d\$[./A-Za-z0-9]{53})", "Hash de senha (bcrypt)"),
    (("$argon2",), r"(\$argon2(?:id|i|d)\$v=\d+\$m=\d+,t=\d+,p=\d+\$[\w+/=]+(?:\$[\w+/=]+)?)", "Hash de senha (Argon2)"),
    (("$1$", "$5$", "$6$", "$7$", "$y$", "$apr1$", "$P$", "$S$", "$scrypt$"), r"(\$(?:1|5|6|7|y|apr1|P|S|scrypt)\$[./A-Za-z0-9=$,+]{20,})", "Hash de senha (crypt)"),
    (("bkdf2",), r"(?i)(\$?pbkdf2[-_]sha\d+\$\d+\$[\w./+=]+\$[\w./+=]+)", "Hash de senha (PBKDF2)"),
    (("AQAAAA",), r"\b(AQAAAA[EI]AA[\w+/]{60,}={0,2})", "Hash de senha (ASP.NET Identity)"),
    (("SHA", "ssha"), r"(?i)(\{S?SHA(?:224|256|384|512)?\}[A-Za-z0-9+/]{20,}={0,2})", "Hash de senha (LDAP)"),
    (("SCRAM-SHA",), r"(SCRAM-SHA-(?:1|256)\$\d+:[^\s'\"]{20,})", "Hash de senha (PostgreSQL)"),
    (("0x01", "0x02"), r"\b(0x0[12]00[0-9A-Fa-f]{40,})", "Hash de senha (SQL Server)"),
    (("aad3b435", "AAD3B435"), r"(?i)\b(aad3b435b51404eeaad3b435b51404ee:[0-9a-f]{32})", "Hash de senha (NTLM)"),
)
IDENTIFICADORES = _tabela(
    ((".apps.googleusercontent.com",), r"\b(\d{6,}-\w{20,}\.apps\.googleusercontent\.com)\b", "Client ID do Google"),
    (("login.microsoftonline", "login.windows", "sts.windows"), rf"(?:login\.microsoftonline\.com|login\.windows\.net|sts\.windows\.net)/({RE_GUID})", "Tenant da Microsoft (Entra ID)"),
    (("client", "Client", "app_id", "appId"), r"(?i)[?&](?:client_?id|app_?id)=([\w.%-]{8,})", "Client ID na URL"),
    (("nstrumentation",), rf"(?i)instrumentation_?key=({RE_GUID})", "Chave do Application Insights"),
    (("-1_", "-2_", "-3_", "-4_", "-5_"), r"\b((?:af|ap|ca|eu|il|me|mx|sa|us)(?:-gov)?-(?:central|(?:north|south)(?:east|west)?|east|west)-\d_[A-Za-z0-9]{9})\b", "User pool do Cognito"),
    (("AC",), r"\b(AC[0-9a-f]{32})\b", "Conta da Twilio"),
    (("https://",), r"https://([0-9a-f]{32})(?::[0-9a-f]{32})?@[\w.-]+/\d+", "DSN do Sentry"),
)
INFRAESTRUTURA = _tabela(
    (("arn:aws",), r"\barn:aws[\w-]*:[\w-]*:[\w-]*:(\d{12}):", "Conta da AWS"),
    ((".dkr.ecr.",), r"\b(\d{12})\.dkr\.ecr\.", "Conta da AWS (registro de imagens)"),
    (("amazonaws.com",), r"\bsqs[\w.-]*\.amazonaws\.com(?:\.cn)?/(\d{12})/", "Conta da AWS (fila SQS)"),
    (("signin.aws",), r"\b([\w-]+)\.signin\.aws\.amazon\.com", "Conta da AWS (login)"),
    (("amazonaws.com",), r"(?i)\b((?:[\w-]+\.)+(?:rds|cache|es|aoss|kafka|execute-api|elb|redshift|docdb|neptune|memorydb|mq|compute(?:-1)?)\.(?:[\w-]+\.)?amazonaws\.com)\b", "Endereço de recurso da AWS"),
    (("amazonaws.com",), r"(?i)\b([a-z0-9][\w-]*(?:\.[\w-]+)*)\.s3(?:[.-][\w-]+)*\.amazonaws\.com", "Bucket do S3"),
    (("amazonaws.com",), r"(?i)(?<![\w.-])s3(?:[.-][\w-]+)*\.amazonaws\.com/([a-z0-9][\w.-]{2,62})", "Bucket do S3"),
    ((".on.aws", "cloudfront.net"), r"\b([a-z0-9]{20,}\.lambda-url\.[\w-]+\.on\.aws|d[0-9a-z]{12,13}\.cloudfront\.net)\b", "Endereço de recurso da AWS"),
    (("vpc-", "subnet-", "sg-", "igw-", "rtb-", "eni-", "vol-", "snap-", "nat-", "acl-", "eipalloc-", "tgw-", "vpce-", "lt-", "pcx-", "i-"),
     r"(?<![\w-])((?:vpc|subnet|sg|igw|rtb|eni|vol|snap|nat|acl|eipalloc|tgw|vpce|lt|pcx|i)-(?:[0-9a-f]{17}|[0-9a-f]{8}))(?![\w-])", "Recurso da AWS"),
    ((".windows.net", ".azure.", "azurecr.io"), r"(?i)\b([\w-]+\.(?:database\.windows\.net|vault\.azure\.net|(?:blob|queue|table|file|dfs)\.core\.windows\.net|servicebus\.windows\.net|redis\.cache\.windows\.net|"
     r"documents\.azure\.com|(?:postgres|mysql)\.database\.azure\.com|search\.windows\.net|openai\.azure\.com|azurecr\.io))\b", "Endereço de recurso do Azure"),
    (("gserviceaccount.com",), r"\b([\w-]+@[\w-]+\.iam\.gserviceaccount\.com)\b", "Conta de serviço do Google"),
    ((".run.app", "cloudfunctions.net", "firebaseio.com"), r"\b([\w-]+(?:\.[\w-]+)*\.(?:run\.app|cloudfunctions\.net|firebaseio\.com))\b", "Endereço de recurso do Google Cloud"),
    (("://",), r"(?i)\b[a-z][a-z0-9+.:-]{1,20}://(?:[^\s/@\"'<>]*@)?((?:[\w-]+\.)+(?:internal|intranet|corp|lan|local|localdomain))(?=[:/\s\"'`\])>,;?]|$)", "Endereço interno"),
)
RE_NOME_DE_EXEMPLO = re.compile(r"(?i)^(?:host\.docker|metadata\.google|localhost\.|my|your|meu|seu|x{3,})|example|exemplo|contoso|fabrikam|northwind|adventure-?works")
RE_SERVIDOR_NA_CONEXAO = re.compile(r"(?i)\b(?:server|data\s*source|host|address|addr)\s*=\s*(?:tcp:)?([\w.-]+)(?:[\\\\,:][\w\\]+)?\s*;(?=[^\"'\r\n]*\b(?:database|initial\s*catalog|user|uid|port|integrated|trusted|service)\b)")
RE_IP = re.compile(r"(?<![\d.\w-])(?<![^/]/)((?:\d{1,3}\.){3}\d{1,3})(?![\d.\w-]|(?<=\.0)/\d)")  # faixa de rede (`10.0.1.0/24`) não aponta para máquina nenhuma
IPS_CONHECIDOS = {"8.8.8.8", "8.8.4.4", "1.1.1.1", "1.0.0.1", "9.9.9.9", "208.67.222.222", "208.67.220.220", "169.254.169.254", "169.254.170.2", "10.0.2.2", "10.0.0.1", "192.168.0.1", "192.168.1.1",
                  "172.17.0.1", "192.168.99.100", "10.0.0.0", "172.16.0.0", "192.168.0.0"}
RE_LINHA_DE_VERSAO = re.compile(r"(?i)vers[aã]o|version|assembly|culture=|\bsdk\b|nuget|package")
RE_HEX = re.compile(r"(?<![\w@+.-])(?:[0-9a-f]{32,128}|[0-9A-F]{32,128})(?![\w+=.-])")
RE_BASE64_DE_CHAVE = re.compile(r"(?<=[\"'`>])(?=[^\"'`<]{0,60}\d)(?=[^\"'`<]{0,60}[A-Z])(?=[^\"'`<]{0,60}[a-z])((?:[A-Za-z0-9+/]{22}==|[A-Za-z0-9+/]{27}=|[A-Za-z0-9+/]{43}=|[A-Za-z0-9+/]{86}==))(?=[\"'`<])")
RE_ANTES_DE_HEX_INOFENSIVO = re.compile(r"(?i)(?:sha\d*|md5|integrity|checksum|commits?|revs?|revision|refs?|trees?|blobs?|raw|compare|uses|etag|content_?hash|trace_?(?:id|parent)?|span_?id|sum)(?:_?id)?[\"'`]?[\s:=/@#-]*[\"'`]?$")
RE_AUTORIZACAO = re.compile(r"(?i)\bauthorization[\"'`]?\]?\s*[:=,(]\s*[\"'`]?\s*(basic|bearer|token)\s+([\w=~@.+/-]{12,})")
RE_COOKIE = re.compile(r"(?i)(?<![\w.])(?:\.AspNetCore\.[\w.]+|ASP\.NET_SessionId|\.ASPXAUTH|JSESSIONID|PHPSESSID|connect\.sid|_gitlab_session|session_?id|laravel_session)=([\w%.+/-]{16,}=*)")
RE_CAMINHO_DO_USUARIO = re.compile(r"(?i)\b[a-z]:(?:\\+|/)users(?:\\+|/)([\w.-]+)(?=[\\/])|(?<![\w.])/(?:home|Users)/([\w.-]+)/(?=(?:Desktop|Documents|Documentos|Downloads|projetos|projects|repos?|source|src|code|dev|workspace|git|"
                                   r"work|\.\w+)(?:/|\b))")
USUARIOS_GENERICOS = {"public", "default", "all", "shared", "user", "usuario", "username", "seu-usuario", "your-user", "youruser", "app", "appuser", "node", "ubuntu", "runner", "runneradmin", "vscode", "root", "git",
                      "jenkins", "circleci", "coder", "dotnet", "nonroot", "container", "containeradministrator", "containeruser", "vsts", "azureuser", "ec2-user", "admin", "administrator", "example", "exemplo", "fulano",
                      "dev", "developer", "test", "teste", "deploy", "www", "me", "name", "nome"}


# ---------------------------------------------------------------- dado pessoal
def _modulo_11(digitos: list[int], pesos: list[int]) -> int:
    resto = sum(d * p for d, p in zip(digitos, pesos)) % 11
    return 0 if resto < 2 else 11 - resto


def e_cpf(valor: str) -> bool:
    d = [int(c) for c in re.sub(r"\D", "", valor)]
    return len(d) == 11 and len(set(d)) > 1 and d[9] == _modulo_11(d, list(range(10, 1, -1))) and d[10] == _modulo_11(d, list(range(11, 1, -1)))


def e_cnpj(valor: str) -> bool:
    """Também o alfanumérico (Receita, 2026): cada caractere vale o código ASCII menos 48, e o módulo 11 não mudou."""
    nucleo = re.sub(r"[^0-9A-Za-z]", "", valor).upper()
    if len(nucleo) != 14 or not nucleo[12:].isdigit() or len(set(nucleo)) == 1:
        return False
    d, pesos = [ord(c) - 48 for c in nucleo], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    return d[12] == _modulo_11(d, pesos[1:]) and d[13] == _modulo_11(d, pesos)


def e_cartao(valor: str) -> bool:
    d = [int(c) for c in re.sub(r"\D", "", valor)]
    return 14 <= len(d) <= 16 and d[0] in (2, 3, 4, 5, 6) and sum(x if i % 2 == 0 else sum(divmod(2 * x, 10)) for i, x in enumerate(reversed(d))) % 10 == 0


def e_pis(valor: str) -> bool:
    d = [int(c) for c in re.sub(r"\D", "", valor)]
    return len(d) == 11 and len(set(d)) > 1 and d[10] == _modulo_11(d, [3, 2, 9, 8, 7, 6, 5, 4, 3, 2])


# (padrão com o valor no grupo 1, confere o dígito, palavra que a linha precisa ter, o que é)
PESSOAIS = (
    (re.compile(r"(?<![\d.])(\d{3}\.\d{3}\.\d{3}-\d{2})(?!\d)"), e_cpf, None, "CPF"),
    (re.compile(r"(?<![\w.,/:+-])(\d{11})(?![\w.,/:-])"), e_cpf, None, "CPF"),
    (re.compile(r"(?<![\w.])([0-9A-Z]{2}\.[0-9A-Z]{3}\.[0-9A-Z]{3}/[0-9A-Z]{4}-\d{2})(?!\d)"), e_cnpj, None, "CNPJ"),
    (re.compile(r"(?<![\w.,/:+-])(\d{8}00\d{4})(?![\w.,/:-])"), e_cnpj, None, "CNPJ"),
    (re.compile(r"(?<![\w.-])(\d{4}([ -])\d{4}\2\d{4}\2\d{4}|\d{4}([ -])\d{6}\3\d{4,5})(?![\w-])"), e_cartao, None, "Número de cartão"),
    (re.compile(r"(?<![\w.,/:+-])(\d{14,16})(?![\w.,/:-])"), e_cartao, re.compile(r"(?i)card|cart[aã]o|\bpan\b|cr[eé]dit|d[eé]bit|\bvisa\b|\bmaster|\bamex\b|\belo\b"), "Número de cartão"),
    (re.compile(r"(?<![\d.])(\d{3}\.\d{5}\.\d{2}-\d)(?!\d)"), e_pis, None, "PIS"),
    (re.compile(r"(?<![\w(+-])((?:\+?55[ -]?)?(?:\([1-9]\d\)|[1-9]\d)[ -]?9\d{4}[ -]\d{4}|(?:\+?55[ -]?)?\([1-9]\d\)[ -]?[2-5]\d{3}[ -]\d{4})(?!\d)"), None, None, "Telefone"),
    (re.compile(r"(?i)\b(?:cvv2?|cvc2?|card_?code|codigo_?de_?seguranca)[\"'`]?\]?\s*[:=,(]\s*[\"'`]?(\d{3,4})\b"), None, None, "Código de segurança do cartão"),
    (re.compile(r"(?i)\b(?:conta_?(?:corrente|poupanca|bancaria)|numero_?(?:da_?)?conta|agencia|bank_?account(?:_?number)?|routing_?number)[\"'`]?\]?\s*[:=,(]\s*[\"'`]?([\d.-]{4,20}[\dXx])\b"), None, None, "Conta bancária"),
)
RE_EMAIL = re.compile(r"(?<![\w.+/:@-])([A-Za-z0-9][\w.+-]*@(?:[A-Za-z0-9-]+\.)+(?:[a-z]{2,24}|[A-Z]{2,24}))(?![\w@-])")
RE_EMAIL_FICTICIO = re.compile(
    r"(?i)^(?:no-?reply|nao-?responda|donotreply|contato|contact|suporte|support|info|admin|help|ajuda|hello|ola|atendimento|sac|vendas|sales|security|seguranca|dpo|privacidade|privacy|devops|infra|ti|git|user|usuario|email|nome|name|seu|your)[\w.+-]*@|"
    r"@(?:[\w-]+\.)*(?:example|exemplo|test|teste|testing|mock|fake|dummy|sample|email|mail|dominio|domain|empresa|company|acme|contoso|fabrikam|northwind|adventure-works|foo|bar|loja|site|host|server|servidor|localhost|x|y)(?:\.\w+)+$|"
    r"\.(?:test|invalid|example|localhost|local|png|jpe?g|gif|svg|webp|ico|js|ts|css|scss|json|html?|md|cs|dll|exe|zip|so)$|@users\.noreply\.github\.com$|@(?:sentry|ingest)\.")
RE_E_MAIL_DE_PROVEDOR_PESSOAL = re.compile(r"(?i)@(?:gmail|googlemail|hotmail|outlook|live|msn|yahoo|ymail|icloud|me|mac|proton(?:mail)?|pm|aol|gmx|uol|bol|terra|ig|globo|r7|zipmail)\.(?:com?|net|me)(?:\.br)?$")
RE_DOCUMENTO_POR_NOME = re.compile(r"(?i)^(?:(?:numero|nr|num|n)_?)?(?:do_?)?(rg|cnh|pis|pasep|nis|nit|cns|cartao_?sus|passaporte|passport|titulo_?(?:de_?)?eleitor|ctps)(?:_?(?:numero|number))?$")


# ---------------------------------------------------------------- por nome: o que está ao lado do valor diz o que ele é
RE_PAR = re.compile(r"""(?P<chave>[A-Za-z_][\w.:-]{1,80})["'`]?\]?\s*(?:=>|:=|[:=,(])\s*@?\$?(?P<aspas>["'`])(?P<valor>[^"'`\r\n]{4,400})(?P=aspas)""")
RE_PAR_EM_PROSA = re.compile(
    r"""(?ix)\b(?P<chave>senha|password|passwd|pwd|token|secret|segredo|(?:api|access|secret|private)[ _-]?key|chave[ _-](?:de[ _-])?(?:api|acesso|secreta|privada|pix)|client[ _-]?(?:id|secret)|tenant(?:[ _-]?id)?|
    (?:app|application|subscription|merchant)[ _-]?id|hash|salt|pepper|rg|cnh|pis|cns|passaporte)\b["'`*_\s]{0,4}(?::|=|->|→|\bé\b|\bis\b)\s*["'`*_]{0,3}(?P<valor>[^\s"'`<>|,;]{6,300})""")
RE_NOME_DE_ALGORITMO = re.compile(r"(?i)^(?:pbkdf2|sha|md5|bcrypt|argon2|aes|rsa|hmac|oauth2?|base64|utf|jwt|ed25519|[rhep]s(?:256|384|512))[\w/.-]*$")
IDS = {("client", "id"), ("app", "id"), ("application", "id"), ("tenant", "id"), ("directory", "id"), ("subscription", "id"), ("pool", "id"), ("merchant", "id"), ("consumer", "key"), ("instrumentation", "key"),
       ("connector", "id"), ("workspace", "id"), ("site", "key"), ("key", "id")}
IDS_JUNTOS = {"clientid", "appid", "tenantid", "tenant", "subscriptionid", "merchantid", "consumerkey", "instrumentationkey", "userpoolid", "workspaceid"}
DE_HASH = {"hash", "salt", "pepper", "hmac", "assinatura", "signature", "thumbprint", "passwordhash", "senhahash"}
HASH_INOFENSIVO = {"content", "integrity", "file", "arquivo", "commit", "git", "chunk", "asset", "cache", "route", "etag", "script", "style", "block", "lock", "build", "bundle", "image", "imagem", "layer", "package", "deploy",
                   "version", "versao", "source", "schema", "migration", "template", "output", "path", "metadata", "code"}


def _por_nome(chave: str, valor: str, so_formato: bool) -> tuple[str, str] | None:
    """(família, o que é) de um valor pelo nome que ele tem no código, na configuração ou no texto."""
    chave = re.sub(r"[ -]", "_", chave.split(":")[-1].split(".")[-1])
    palavras = configuracao.palavras_da_chave(chave)
    if not palavras or configuracao.e_marcador(valor) or ficticio(valor) or RE_NOME_DE_ALGORITMO.match(valor):
        return None
    if tuple(palavras[-2:]) in IDS or palavras[-1] in IDS_JUNTOS or (len(palavras) == 1 and chave.lower() in IDS_JUNTOS):
        return (IDENTIFICADOR, f"`{chave}`") if gerado(valor) else None
    if ("security", "stamp") == tuple(palavras[-2:]) or (DE_HASH & set(palavras) and not HASH_INOFENSIVO & set(palavras)):
        longo = len(valor) >= 16 and not re.search(r"[\s(){}]", valor) and bool(re.search(r"\d|=$", valor)) and not re.search(r"\w\.\w+\.\w", valor)
        return (HASH, f"`{chave}`") if longo else None
    if RE_DOCUMENTO_POR_NOME.match(chave):
        return (PESSOAL, f"`{chave}`") if len(re.sub(r"\D", "", valor)) >= 6 else None
    if "pix" in palavras and re.fullmatch(RE_GUID, valor):
        return PESSOAL, "Chave PIX"
    if not so_formato and configuracao.chave_secreta(chave) and configuracao.tem_cara_de_segredo(valor) and re.search(r"\d", valor) and not re.search(r"[\s{}()]", valor) and valor.lower() not in configuracao.SENHAS_PADRAO:
        return CREDENCIAL, f"`{chave}`"
    return None


def _credenciais_por_formato(c: _Coleta) -> None:
    """Chave que se reconhece pelo desenho, em qualquer arquivo."""
    texto = c.texto
    for ancoras, padrao, nome, _ in configuracao.CREDENCIAIS:
        for m in padrao.finditer(texto) if any(a in texto for a in ancoras) else ():
            grupo = 1 if padrao.groups else 0
            if "EXAMPLE" not in m.group(grupo) and not ficticio(m.group(grupo)[-12:]):
                c.novo(*m.span(grupo), CREDENCIAL, nome)
    for m in configuracao.RE_JWT.finditer(texto) if "eyJ" in texto else ():
        if "eyJzdWIiOiIxMjM0NTY3ODkwIi" not in m.group(0):  # o exemplo do jwt.io (sub 1234567890)
            c.novo(*m.span(), CREDENCIAL, "Token JWT (vencido ainda traz os dados de quem entrou)")


def _credenciais(c: _Coleta, caminho: str) -> None:
    texto, local = c.texto, bool(configuracao.RE_AMBIENTE_LOCAL.search(caminho.rpartition("/")[2]))
    _credenciais_por_formato(c)
    valores: dict[str, str] = {}
    for a in configuracao.segredos(caminho, texto, valores):
        valor = valores.get(a.marca, "")
        if a.regra != "segredo-no-codigo" or a.gravidade == "baixa" or len(valor) < 4 or re.fullmatch(r"object:\d+|(?i:\w*goes_?here)", valor) or valor.lower() in configuracao.SENHAS_PADRAO or (local and ficticio(valor)):
            continue
        inicio = texto.find(valor)
        if inicio >= 0:
            c.novo(inicio, inicio + len(valor), CREDENCIAL, a.detalhe.rstrip("."))
        elif "Chave privada" in a.detalhe:  # o valor é o corpo da chave sem as quebras de linha
            c.dados.append(Dado(CREDENCIAL, "Chave privada", a.linha, valor))
    for m in RE_AUTORIZACAO.finditer(texto):
        valor = m.group(2)
        if m.group(1).lower() == "basic":
            try:
                usuario = base64.b64decode(valor + "=" * (-len(valor) % 4), validate=True).decode("utf-8", "replace").lower()
            except ValueError:
                continue
            if ":" not in usuario or re.fullmatch(r"(?:user\w*|usuario|test\w*|admin|aladdin|foo|username):(?:pass\w*|senha|test\w*|admin|open sesame|bar)?", usuario):
                continue
        elif configuracao.e_marcador(valor) or not gerado(valor):
            continue
        c.novo(*m.span(2), CREDENCIAL, "Cabeçalho Authorization")
    for m in RE_COOKIE.finditer(texto):
        if not configuracao.e_marcador(m.group(1)) and gerado(m.group(1)):
            c.novo(*m.span(1), CREDENCIAL, "Cookie de sessão")


def _por_formato(c: _Coleta) -> None:
    for familia, tabela in ((HASH, HASHES), (IDENTIFICADOR, IDENTIFICADORES), (INFRA, INFRAESTRUTURA)):
        for ancoras, padrao, tipo in tabela:
            for m in padrao.finditer(c.texto) if any(a in c.texto for a in ancoras) else ():
                if familia == HASH or not (configuracao.e_marcador(m.group(1)) or ficticio(m.group(1)) or RE_NOME_DE_EXEMPLO.search(m.group(1))):
                    c.novo(*m.span(1), familia, tipo)
    for m in RE_SERVIDOR_NA_CONEXAO.finditer(c.texto):
        nome = m.group(1)
        if re.search(r"\.[a-z]|[a-z].*\d", nome, re.IGNORECASE) and not configuracao.RE_HOST_LOCAL.match(nome) and not RE_NOME_DE_EXEMPLO.search(nome) and not configuracao.e_marcador(nome):
            c.novo(*m.span(1), INFRA, "Servidor de banco")
    for m in RE_IP.finditer(c.texto):
        octetos = [int(o) for o in m.group(1).split(".")]
        if max(octetos) > 255 or m.group(1) in IPS_CONHECIDOS or octetos[0] in (0, 127, 255) or octetos[0] >= 224 or m.group(1).startswith(("192.0.2.", "198.51.100.", "203.0.113.", "2.5.", "169.254.")) or RE_LINHA_DE_VERSAO.search(c.linha_de(m.start())):
            continue
        interno = octetos[0] == 10 or octetos[:2] == [192, 168] or (octetos[0] == 172 and 16 <= octetos[1] <= 31)
        if interno or max(octetos) >= 32:  # `4.8.0.1` é versão; endereço público quase sempre tem um octeto alto
            c.novo(*m.span(1), INFRA, "IP interno" if interno else "IP de servidor ou de pessoa")
    for m in RE_CAMINHO_DO_USUARIO.finditer(c.texto):
        grupo = 1 if m.group(1) else 2
        if m.group(grupo).lower() not in USUARIOS_GENERICOS:
            c.novo(*m.span(grupo), INFRA, "Usuário da máquina no caminho")


def _pessoais(c: _Coleta, caminho: str) -> None:
    for padrao, confere, palavra, tipo in PESSOAIS:
        for m in padrao.finditer(c.texto):
            valor = m.group(1)
            digitos = re.sub(r"\D", "", valor)
            if ficticio(valor) or (confere and not confere(valor)) or (palavra and not palavra.search(c.linha_de(m.start()))):
                continue
            if tipo == "Telefone" and _corrida(digitos[-8:-4]) and _corrida(digitos[-4:]):
                continue
            c.novo(*m.span(1), PESSOAL, tipo)
    if not RE_DE_AUTORIA.search(caminho):
        for m in RE_EMAIL.finditer(c.texto) if "@" in c.texto else ():
            if not RE_EMAIL_FICTICIO.search(m.group(1)):
                c.novo(*m.span(1), PESSOAL, "E-mail")


def procurar(texto: str, caminho: str = "", conhecido: Callable[[str], bool] = lambda valor: False) -> list[Dado]:
    """Os dados sensíveis do texto, em ordem de linha. Sem `caminho` é texto solto: mensagem de commit, título, corpo de PR ou
    argumento de ferramenta. `conhecido` diz se um hexadecimal é objeto do git deste repositório (hash de commit não é segredo)."""
    c = _Coleta(texto)
    if RE_GERADO.search(caminho):  # hash e número à vontade; chave de formato conhecido e senha no endereço vazam do mesmo jeito
        _credenciais_por_formato(c)
        for m in configuracao.RE_URL_COM_SENHA.finditer(texto) if "://" in texto and "@" in texto else ():
            if not configuracao.e_marcador(m.group(3)) and gerado(m.group(3)):
                c.novo(*m.span(3), CREDENCIAL, "Senha no endereço")
        return sorted(c.dados, key=lambda d: d.linha)
    codigo, prosa, teste = bool(configuracao.RE_CODIGO.search(caminho)), not caminho or bool(configuracao.RE_DOCUMENTO.search(caminho)), de_teste(caminho)
    _credenciais(c, caminho)
    _por_formato(c)
    _pessoais(c, caminho)
    pares = [(m, "valor", m.group("chave")) for m in RE_PAR.finditer(texto)]
    for m in configuracao.RE_DECLARA.finditer(texto):
        for sufixo in ("_xml", "_tag"):
            if m.group("chave" + sufixo) and m.group("valor" + sufixo):
                pares.append((m, "valor" + sufixo, m.group("chave" + sufixo)))
    if prosa:
        pares += [(m, "valor", m.group("chave")) for m in RE_PAR_EM_PROSA.finditer(texto)]
    elif not codigo:
        posicao = 0
        for linha in texto.splitlines(keepends=True):
            if m := configuracao.RE_DECLARA_SOLTA.match(linha):
                if achado := _por_nome(m.group("chave"), m.group("valor").strip(), teste):
                    c.novo(posicao + m.start("valor"), posicao + m.end("valor"), *achado)
            posicao += len(linha)
    for m, grupo, chave in pares:
        if achado := _por_nome(chave, m.group(grupo).strip(), teste):
            c.novo(*m.span(grupo), *achado)
    for m in RE_HEX.finditer(texto):
        valor, antes = m.group(0), texto[max(0, m.start() - 24):m.start()]
        if len(valor) in (32, 40, 48, 56, 64, 96, 128) and not ficticio(valor) and not RE_ANTES_DE_HEX_INOFENSIVO.search(antes) and not (len(valor) in (40, 64) and conhecido(valor)):
            c.novo(*m.span(), HASH, "Hash ou chave em hexadecimal")
    for m in RE_BASE64_DE_CHAVE.finditer(texto) if "=" in texto else ():
        if not ficticio(m.group(1)) and not RE_ANTES_DE_HEX_INOFENSIVO.search(texto[max(0, m.start() - 24):m.start()]):
            c.novo(*m.span(1), HASH, "Hash ou chave em base64")
    return sorted(c.dados, key=lambda d: d.linha)


# ---------------------------------------------------------------- arquivo que não se versiona, pelo nome
ARQUIVOS = tuple((re.compile(padrao), tipo) for padrao, tipo in (
    (r"(?i)(?:^|/)\.env(?:\.(?!example|exemplo|sample|template|dist|defaults?|schema)[\w.-]+)?$|(?<=\w)\.env$", "Arquivo de ambiente"),
    (r"(?i)\.(?:pfx|p12|p8|key|jks|keystore|bks|ppk|snk|gpg|pgp|keytab|mobileprovision|ovpn)$|(?:^|/)id_(?:rsa|dsa|ecdsa|ed25519)$|(?:^|/)key-[0-9a-f-]{36}\.xml$", "Chave ou certificado com chave"),
    (r"(?i)(?:^|/)(?:\.git-credentials|\.pgpass|pgpass\.conf|[._]netrc|\.dockercfg|\.htpasswd|\.s3cfg|\.boto|\.my\.cnf|kubeconfig|credentials(?:\.json|\.csv)?|[\w-]*accessKeys\.csv|secrets?\.(?:json|ya?ml|toml)|"
     r"client_secret[\w.-]*\.json|service[-_]?account[\w.-]*\.json|token\.json|storageState\.json|cypress\.env\.json|http-client\.private\.env\.json)$|(?:^|/)\.(?:aws|azure|kube|docker|ssh|gnupg)/|"
     r"(?:^|/)playwright/\.auth/|\.(?:kdbx?|agilekeychain|1pux|publishsettings)$", "Arquivo de credencial"),
    (r"(?i)\.tfstate(?:\.[\w.-]+)?$|\.tfplan$|(?:^|/)\.terraform/", "Estado do Terraform (guarda senha em texto)"),
    (r"(?i)\.(?:bak|dmp|mdf|ldf|ndf|bacpac|sqlite3?|db3?|mdb|accdb|dump|rdb)$|\.sql\.(?:gz|zip|bz2)$|(?:^|/)(?:dump|backup|bkp|export)[\w.-]*\.(?:sql|csv|json|xml|txt)$", "Cópia ou exportação de banco"),
    (r"(?i)\.(?:log|har|saz|pcapng?|cap|binlog|etl|nettrace|mdmp|hprof)$|(?:^|/)(?:test-results|playwright-report)/|(?:^|/)trace\.zip$", "Registro ou captura de execução (traz token, cookie e variável de ambiente)"),
    (r"(?i)(?:^|/)(?:\.\w*history|ConsoleHost_history\.txt)$", "Histórico de terminal"),
    (r"(?i)\.(?:user|suo|rdp|rdg)$|(?:^|/)\.vs/|(?:^|/)\.idea/(?:workspace\.xml|dataSources|httpRequests|shelf|webServers|sshConfigs)", "Configuração desta máquina"),
    (r"(?i)\.postman_(?:environment|globals)\.json$|(?:^|/)insomnia[\w.-]*\.(?:json|ya?ml)$", "Ambiente do Postman ou do Insomnia"),
    (r"(?i)\.(?:msg|eml|pst|ost|mbox)$", "E-mail exportado"),
    (r"(?i)\.(?:xls[xmb]?|ods|docx?|odt|rtf|pptx?|pdf|zip|rar|7z|t?gz|tar|bz2|parquet|avro)$", "Planilha, documento ou pacote (a conferência não lê por dentro)"),
))
RE_BINARIO_COMUM = re.compile(r"(?i)\.(?:png|jpe?g|gif|ico|cur|webp|avif|bmp|svg|woff2?|ttf|eot|otf|mp[34]|webm|wav|ogg)$")


def arquivo(caminho: str) -> Dado | None:
    """O arquivo que não devia subir, só pelo nome."""
    if caminho.startswith(".harness/") or "/.harness/" in caminho:
        return Dado(HARNESS, "Arquivo do harness", 0, caminho)
    return next((Dado(ARQUIVO, tipo, 0, caminho) for padrao, tipo in ARQUIVOS if padrao.search(caminho)), None)


def tem_gps(conteudo: bytes) -> bool:
    """Imagem com a coordenada de onde foi tirada: o EXIF do JPEG e do PNG guarda o bloco GPS (0x8825) com a latitude (2)."""
    for marca in (b"Exif\0\0", b"eXIf"):
        inicio = conteudo.find(marca)
        if inicio < 0:
            continue
        tiff = conteudo[inicio + len(marca):inicio + len(marca) + 65536]
        ordem = {b"II*\0": "<", b"MM\0*": ">"}.get(tiff[:4])
        try:
            def campos(posicao: int) -> dict[int, int]:
                quantos = struct.unpack_from(ordem + "H", tiff, posicao)[0]
                return {tag: valor for tag, _, _, valor in (struct.unpack_from(ordem + "HHII", tiff, posicao + 2 + 12 * i) for i in range(quantos))}
            if ordem and 2 in campos(campos(struct.unpack_from(ordem + "I", tiff, 4)[0])[0x8825]):
                return True
        except (struct.error, KeyError):
            continue
    return b"exif:GPSLatitude" in conteudo
