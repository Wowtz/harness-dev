#!/usr/bin/env python3
"""Fragilidades fora do código: credencial versionada, configuração, contêiner, nuvem (IaC), pipeline e nginx.

Tudo por texto e por bloco (sem depender de parser de YAML ou HCL, que a máquina pode não ter). Credencial é a parte que
mais engana: valor de exemplo, referência a cofre e senha do banco local não são o achado que importa, então o valor passa
por `e_marcador` e o servidor da conexão diz se é ambiente de verdade. O valor nunca sai inteiro: `Achado` mascara.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import date, datetime, timezone
from pathlib import PurePosixPath

from fragilidades import CANDIDATO, PROVADO, RE_TOKENS, Achado, de_teste, marcar, mascarar, prazo_longo, rebaixar

LIMITE_DE_TEXTO = 1_500_000
RE_NAO_LER = re.compile(r"(?i)(?:^|/)(?:node_modules|bin|obj|dist|public/build|\.git|vendor|coverage|wwwroot/lib|bower_components|packages/[\w.-]+?\.\d+\.\d+[\w.-]*)/|"
                        r"\.min\.(?:js|css)$|\.map$|(?:^|/)(?:package-lock\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|packages\.lock\.json|"
                        r"project\.assets\.json|poetry\.lock|uv\.lock|Pipfile\.lock|composer\.lock|Cargo\.lock)$|"
                        r"\.(?:png|jpe?g|gif|ico|svg|webp|pdf|docx?|xlsx?|pptx?|zip|rar|7z|gz|tar|nupkg|dll|exe|so|dylib|pdb|woff2?|ttf|eot|otf|mp[34]|avi|"
                        r"snk|bin|dat|db|sqlite|mdf|ldf|bak|class|jar|pyc|resx|designer\.cs)$")

# ---------------------------------------------------------------- credencial
PALAVRAS_SECRETAS = {"senha", "password", "passwd", "pwd", "pass", "passphrase", "secret", "segredo", "token", "apikey", "credential", "credencial", "senhas",
                     "clientsecret", "secretkey", "accesskey", "privatekey", "authtoken", "accesstoken"}
PARES_SECRETOS = {("api", "key"), ("access", "key"), ("account", "key"), ("private", "key"), ("signing", "key"), ("secret", "key"), ("jwt", "key"),
                  ("encryption", "key"), ("security", "key"), ("master", "key"), ("shared", "key"), ("auth", "key"), ("chave", "api"), ("chave", "secreta"),
                  ("chave", "privada"), ("chave", "acesso"), ("chave", "assinatura"), ("subscription", "key"), ("hash", "key"), ("crypto", "key")}
RE_PALAVRAS = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
RE_MARCADOR = re.compile(
    r"^\W*$|^[$#%{<\[(]|\$\{|#\{|\{\{|\$\(|^__\w+__$|^(.)\1{2,}$|^\*|^(?:vault|arn|ssm|secretsmanager|aws|azure|kv|env|file|op|sops|enc)[:.]|^(?:var|data|local|module|random_\w+|"
    r"aws_\w+|process|os|env|config|settings|Environment|Configuration|builder|secrets?|this|self|options?|request|args?|params?)[.\[]|^!(?:Ref|Sub|GetAtt|ImportValue)|"
    r"^/(?:run|etc|var|mnt|opt|app|home)/|^@Microsoft\.KeyVault|(?i:^(?:null|none|nil|true|false|string|undefined|empty|vazio|change_?-?me\w*|todo|tbd|n/?a|dummy|fake|"
    r"placeholder|sample|example|exemplo|insert.*|replace.*|enter[ _-].*|put[ _-].*|set[ _-].*|x{3,}|\.{3,}|redacted|masked|secret|segredo|token|password-?here|"
    r".*(?:your|seu|sua|minha?|my)[-_ ]?(?:strong|super|own|client|api|secret|senha|password|token|key|chave|access|account|pass).*|"
    r".*(?:[-_ ]here|[-_ ]aqui|placeholder|example(?:key)?|exemplo|changeme)|<.*>|test|teste|testing|abc123|foo|bar|foobar|valor|value|key|chave|senha-?aqui|dev|local)$)")
SENHAS_PADRAO = {"password", "senha", "admin", "root", "postgres", "123456", "1234", "12345678", "guest", "sa", "mysql", "oracle", "sqlserver", "mongo", "redis", "minio",
                 "minioadmin", "rabbitmq", "elastic", "changeit", "p@ssw0rd", "passw0rd", "pass", "admin123", "senha123", "master", "test", "teste", "docker", "user"}
RE_HOST_LOCAL = re.compile(r"(?i)^(?:tcp:)?(?:localhost|127\.0\.0\.1|0\.0\.0\.0|::1|\.|\(local(?:db)?\)|\.\\|host\.docker\.internal|"
                           # nome curto só é contêiner quando tem cara de serviço do compose; `SQLPROD01` é servidor da rede
                           r"(?-i:(?:[a-z0-9]+[-_])*(?:db|database|banco|sql|sqlserver|sql-server|sqldata|mssql|postgres|postgresql|pgsql|pg|mysql|mariadb|mongo|mongodb|redis|cache|"
                           r"rabbitmq|rabbit|kafka|broker|elasticsearch|elastic|localstack|minio|seq|keycloak|oracle|memcached|eventbus)(?:[-_]?\d|[-_](?:dev|local|test|teste|data|server))?))(?:[\\:,]|$)")
RE_CONEXAO = re.compile(r"(?i)\b(?:server|host|data\s*source|address|addr|user\s*id|uid|username|database|initial\s*catalog)\s*=\s*[^;\"'\r\n]{1,200};")
PALAVRAS_DE_SEGREDO = ("senha", "pass", "pwd", "secret", "segredo", "token", "key", "chave", "credenc")  # sem nenhuma, não há chave nem conexão a olhar
RE_TRADUCAO = re.compile(r"(?i)(?:^|/)(?:i18n|locales?|lang|languages?|translations?|traducoes|messages)/|(?:^|/)[a-z]{2}(?:[-_][a-z]{2})?\.json$")
RE_SENHA_NA_CONEXAO = re.compile(r"(?i)(?<![\w-])(?:password|pwd)\s*=\s*(?:&quot;((?:(?!&quot;)[^\"\r\n])*)&quot;|'([^'\r\n]*)'|((?:&(?!quot;)|[^;\"'<>&\r\n])*))")
RE_PAR_NO_VALOR = re.compile(r"(?i)[\"'>;]\s*(password|pwd|senha|credential|secret|api_?key|token|auth)\s*=\s*([^;\"'<>\s]{6,})")
RE_HOST_NA_CONEXAO = re.compile(r"(?i)\b(?:server|host|data\s*source|address|addr)\s*=\s*([^;\"']+)")
RE_USUARIO_NA_CONEXAO = re.compile(r"(?i)\b(?:user\s*id|uid|username|user)\s*=\s*([^;\"']+)")
SUPERUSUARIOS = {"sa", "root", "postgres", "sys", "system", "admin", "administrator", "sysadmin", "master", "dba"}
RE_URL_COM_SENHA = re.compile(r"(?i)\b([a-z][a-z0-9+.-]{1,20})://([^\s/:@\"'<>]*):([^\s/@\"'<>]+)@([^\s/\"'?<>]+)")
RE_CHAVE_PRIVADA = re.compile(r"-----BEGIN ((?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?)PRIVATE KEY(?: BLOCK)?-----(?=[\s\\n]*[A-Za-z0-9+/=\\]{20,})")
# (âncoras literais, padrão, o que é, gravidade): a âncora poupa a expressão regular; RE_TOKENS cobre os mesmos formatos para mascarar
CREDENCIAIS = (
    (("AKIA", "ABIA", "ACCA"), re.compile(r"\b(?:AKIA|ABIA|ACCA)[A-Z0-9]{16}\b"), "Chave de acesso da AWS", "critica"),
    (("ASIA",), re.compile(r"\bASIA[A-Z0-9]{16}\b"), "Chave temporária da AWS", "media"),
    (("secret", "Secret", "SECRET"), re.compile(r"(?i)aws_?secret_?(?:access_?)?key[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9/+]{40})(?![A-Za-z0-9/+=])"), "Chave secreta da AWS", "critica"),
    (("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"), re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgithub_pat_\w{40,}"), "Token do GitHub", "critica"),
    (("glpat-", "gldt-", "glrt-", "gloas-", "glptt-", "glcbt-", "glimt-", "glagent-", "glsoat-", "glffct-", "glft-", "GR1348941"),
     re.compile(r"\bgl(?:pat|dt|rt|oas|ptt|cbt|imt|agent|soat|ffct|ft)-[\w-]{18,}|\bGR1348941[\w-]{20}"), "Token do GitLab", "critica"),
    (("ATATT3", "ATBB"), re.compile(r"\bATATT3[\w=-]{50,}|\bATBB[A-Za-z0-9]{28,}"), "Token da Atlassian ou do Bitbucket", "critica"),
    (("xox", "xapp-"), re.compile(r"\bxox[abeoprs]-\d[\w-]{15,}|\bxapp-\d-[A-Z0-9]+-\d+-\w{20,}"), "Token do Slack", "critica"),
    (("hooks.slack.com", "webhook.office.com", "/api/webhooks/"), re.compile(r"https://hooks\.slack\.com/services/T\w+/B\w+/\w{16,}|https://(?:\w+\.)?webhook\.office\.com/webhookb2/[\w@-]+/|https://discord(?:app)?\.com/api/webhooks/\d+/[\w-]+"),
     "Webhook de mensageria (quem tem a URL publica no canal)", "media"),
    (("k_live_",), re.compile(r"\b[sr]k_live_[A-Za-z0-9]{16,}|\bak_live_[A-Za-z0-9]{16,}"), "Chave de produção de pagamento", "critica"),
    (("k_test_",), re.compile(r"\b[sr]k_test_[A-Za-z0-9]{16,}"), "Chave de teste de pagamento", "baixa"),
    (("whsec_",), re.compile(r"\bwhsec_[A-Za-z0-9+/=]{24,}"), "Segredo de assinatura de webhook", "alta"),
    (("APP_USR-",), re.compile(r"\bAPP_USR-\d{10,}-\d{6}-[a-f0-9]{32}-\d+"), "Token de produção do Mercado Pago", "critica"),
    (("$aact_",), re.compile(r"\$aact_(?:prod_)?[A-Za-z0-9+/=:]{40,}"), "Chave do Asaas", "critica"),
    (("SG.",), re.compile(r"\bSG\.[\w-]{16,}\.[\w-]{30,}"), "Chave do SendGrid", "critica"),
    (("key-",), re.compile(r"\bkey-[0-9a-f]{32}\b"), "Chave do Mailgun", "critica"),
    (("npm_",), re.compile(r"\bnpm_[A-Za-z0-9]{36}\b"), "Token do npm", "critica"),
    (("pypi-AgEI", "rubygems_", "dckr_pat_", "dckr_oat_"), re.compile(r"\bpypi-AgEI[\w-]{50,}|\brubygems_[a-f0-9]{48}\b|\bdckr_[po]at_[\w-]{20,}"), "Token de repositório de pacotes", "critica"),
    (("AKCp", "cmVmd"), re.compile(r"\bAKCp[A-Za-z0-9]{69}\b|\bcmVmd[A-Za-z0-9]{59}\b"), "Token do Artifactory", "critica"),
    (("oy2",), re.compile(r"\boy2[a-z0-9]{43}\b"), "Chave do nuget.org", "critica"),
    (("AIza",), re.compile(r"\bAIza[\w-]{35}\b"), "Chave de API do Google", "media"),
    (("GOCSPX-",), re.compile(r"\bGOCSPX-[\w-]{28}\b"), "Client secret do Google", "critica"),
    (("Q~",), re.compile(r"(?<![\w~.-])[\w~.]{3}\dQ~[\w~.-]{31,34}(?![\w~.-])"), "Client secret do Entra ID (Azure)", "critica"),
    (("ya29.",), re.compile(r"\bya29\.[\w-]{60,}"), "Token do Google", "alta"),
    (("sk-", "ABSK", "hf_", "pplx-"), re.compile(r"\bsk-(?:ant|proj|svcacct|admin)-[\w-]{30,}|\bsk-[A-Za-z0-9]{48}\b|\bABSK[A-Za-z0-9+/]{100,}={0,2}|\bhf_[A-Za-z]{34}\b|\bpplx-[A-Za-z0-9]{48}\b"),
     "Chave de modelo de IA", "critica"),
    (("hvs.", "hvb."), re.compile(r"\bhv[sb]\.[\w-]{40,}"), "Token do Vault", "critica"),
    ((".atlasv1.", "pul-", "dop_v1_", "doo_v1_", "dor_v1_", "HRKU-", "pscale_"), re.compile(
        r"\b[A-Za-z0-9]{14}\.atlasv1\.[\w=-]{60,}|\bpul-[a-f0-9]{40}\b|\bdo[opr]_v1_[a-f0-9]{64}\b|\bHRKU-[\w-]{50,}|\bpscale_(?:tkn|pw|oauth)_[\w=.-]{32,}"), "Token de provedor de nuvem", "critica"),
    (("glsa_", "glc_", "sntrys_", "sntryu_", "dt0c01."), re.compile(
        r"\bglsa_[A-Za-z0-9]{32}_[A-Fa-f0-9]{8}\b|\bglc_[A-Za-z0-9+/]{32,}|\bsntrys_eyJ[\w+/=]{40,}|\bsntryu_[a-f0-9]{64}\b|\bdt0c01\.[A-Za-z0-9]{24}\.[A-Za-z0-9]{64}\b"), "Token de monitoramento", "alta"),
    (("squ_", "sqp_", "sqa_", "API-", "PMAK-"), re.compile(r"\bsq[upa]_[a-f0-9]{40}\b|\bAPI-[A-Z0-9]{26}\b|\bPMAK-[a-f0-9]{24}-[a-f0-9]{34}\b"), "Token de ferramenta do time (SonarQube, Octopus, Postman)", "alta"),
    (("shpat_", "shpca_", "shppa_", "shpss_", "sq0atp-", "sq0csp-", "xkeysib-"), re.compile(r"\bshp(?:at|ca|pa|ss)_[a-fA-F0-9]{32}\b|\bsq0(?:atp|csp)-[\w-]{22,}|\bxkeysib-[a-f0-9]{64}-\w{16}"),
     "Token de loja, pagamento ou e-mail", "critica"),
    (("-us",), re.compile(r"\b[a-f0-9]{32}-us\d{1,2}\b"), "Chave do Mailchimp", "critica"),
    (("SK",), re.compile(r"\bSK[0-9a-f]{32}\b"), "Chave da Twilio", "alta"),
    (("lin_api_", "ntn_"), re.compile(r"\blin_api_[A-Za-z0-9]{40}\b|\bntn_\d{11}[A-Za-z0-9]{35}\b"), "Token do Linear ou do Notion", "alta"),
    # chave privada sem o cabeçalho PEM: o começo do DER em base64 é sempre o mesmo
    (("IBADANBgkqhkiG9w0BAQEFAASC", "IBAAKC", "AgEAMBMGByqGSM49", "AgEAMBAGByqGSM49"), re.compile(
        r"(?<![\w+/])MI[\w+/]{2,6}IBADANBgkqhkiG9w0BAQEFAASC[\w+/=]{40,}|(?<![\w+/])MII[\w+/]{2,4}IBAAKC[\w+/=]{60,}|(?<![\w+/])MI[\w+/]{1,3}AgEAMB[AM]GByqGSM49[\w+/=]{40,}"),
     "Chave privada sem cabeçalho", "critica"),
    (("dapi",), re.compile(r"\bdapi[a-f0-9]{32}\b"), "Token do Databricks", "critica"),
    (("NRAK-", "NRII-"), re.compile(r"\bNRAK-[A-Z0-9]{27}\b|\bNRII-[\w-]{32}"), "Chave do New Relic", "alta"),
    ((":AA",), re.compile(r"\b\d{8,10}:AA[\w-]{33}\b"), "Token de bot do Telegram", "alta"),
    (("AccountKey=", "accountkey="), re.compile(r"(?i)\bAccountKey=([A-Za-z0-9+/]{60,}={0,2})"), "Chave de conta do Azure Storage", "critica"),
    (("SharedAccessKey=",), re.compile(r"(?i)\bSharedAccessKey=([A-Za-z0-9+/]{30,}={0,2})"), "Chave de acesso compartilhado do Azure", "critica"),
    (("sig=",), re.compile(r"(?i)[?&]sig=[A-Za-z0-9%]{40,}"), "Assinatura SAS do Azure", "alta"),
)
RE_JWT = re.compile(r"\beyJ[\w-]{8,}\.(eyJ[\w-]{8,})\.[\w-]{16,}")
RE_DECLARA = re.compile(
    r"""(?x)
    ["']?(?<![A-Za-z_])(?P<chave>[A-Za-z_][\w.:-]{1,200})["']?\s*(?:=>|:=|[:=])\s*(?P<aspas>["'])(?P<valor>[^"'\r\n]{3,300})(?P=aspas)        # chave: "valor", chave = 'valor'
    |<add\s+(?:key|name)="(?P<chave_xml>[^"]+)"\s+(?:value|connectionString)="(?P<valor_xml>[^"]*)"
    |<(?P<chave_tag>[A-Za-z][\w.-]{2,60})>(?P<valor_tag>[^<>\r\n]{3,300})</(?P=chave_tag)>""")
RE_DECLARA_SOLTA = re.compile(r"^\s*(?:-\s*|export\s+|ENV\s+|ARG\s+|set\s+)?(?P<chave>[A-Za-z_][\w.-]{1,80})\s*[:=]\s*(?P<valor>[^\s\"'#][^\r\n#]{2,300}?)\s*(?:#.*)?$")
RE_SENHA_EM_SQL = re.compile(r"(?i)\b(?:identified\s+by|with\s+password\s*=?|password\s+(?=')|passwordtext\s*=)\s*N?['\"]([^'\"]{4,})['\"]")
RE_ARQUIVO_SOLTO = re.compile(r"(?i)(?:^|/)(?:\.env[\w.-]*|[\w.-]*\.(?:env|properties|ini|conf|cfg|tfvars|toml)|Dockerfile[\w.-]*|credentials|\.pgpass|\.netrc)$|\.ya?ml$")
RE_CODIGO = re.compile(r"(?i)\.(?:cs|vb|ts|tsx|js|jsx|mjs|cjs|py|java|kt|go|rb|php|ps1|psm1|sh|bat|cmd|cshtml|razor|html?|vue)$")
RE_AMBIENTE_LOCAL = re.compile(r"(?i)(?:^|[/._-])(?:development|desenvolvimento|local|localhost|docker-compose[\w.-]*|compose|launchsettings|example|exemplo|sample|template|dist|"
                               r"dev|debug|test|teste|tests)(?:[/._-]|$)")
RE_MODELO_LOCAL = re.compile(r"(?i)^(?:\.env|(?:app|local|user)?settings|config|secrets?|application|values|(?:docker-)?compose)")
RE_DOCUMENTO = re.compile(r"(?i)\.(?:md|txt|rst|adoc)$")
RE_ARQUIVO_PROIBIDO = (
    (re.compile(r"(?i)\.(?:pfx|p12|jks|keystore|ppk)$"), "Arquivo com chave privada no repositório", "alta"),
    (re.compile(r"(?i)(?:^|/)id_(?:rsa|dsa|ecdsa|ed25519)$"), "Chave SSH privada no repositório", "critica"),
    (re.compile(r"(?i)\.tfstate(?:\.backup)?$"), "Estado do Terraform no repositório: guarda senha e chave em texto", "critica"),
    (re.compile(r"(?i)(?:^|/)\.(?:git-credentials|pgpass|netrc|dockercfg)$|(?:^|/)\.aws/credentials$|(?:^|/)kubeconfig$|\.kdbx$"), "Arquivo de credencial no repositório", "critica"),
    (re.compile(r"(?i)\.(?:bak|dmp|mdf)$|(?:^|/)(?:dump|backup)[\w.-]*\.sql$"), "Cópia de segurança no repositório (banco, configuração ou código antigo)", "alta"),
)


def palavras_da_chave(chave: str) -> list[str]:
    return [p.lower() for p in RE_PALAVRAS.findall(chave.split(":")[-1].split(".")[-1])]


def chave_secreta(chave: str) -> bool:
    palavras = palavras_da_chave(chave)
    return bool(palavras) and not {"public", "publica", "label", "title", "mandatory", "placeholder", "hint", "cancellation"} & set(palavras) and (palavras[-1] in PALAVRAS_SECRETAS or tuple(palavras[-2:]) in PARES_SECRETOS)


def e_marcador(valor: str) -> bool:
    return bool(RE_MARCADOR.search(valor.strip()))


def tem_cara_de_segredo(valor: str) -> bool:
    """Tem cara de segredo, não de nome: letras com números ou símbolos, sem espaço."""
    return len(valor) >= 8 and " " not in valor and bool(re.search(r"[A-Za-z]", valor)) and bool(re.search(r"\d|[^\w.\-:/]", valor)) and \
        not re.fullmatch(r"(?:https?|wss?)://\S+|[\w.-]+\.(?:json|xml|txt|pem|key|crt|pfx|cs|ts|js|html?)|\d{4}-\d\d-\d\d.*|v?\d+(?:\.\d+)+\w*", valor)


def _linha(texto: str, posicao: int) -> int:
    return texto.count("\n", 0, posicao) + 1


def de_ambiente_local(caminho: str) -> bool:
    """Exemplo, desenvolvimento ou teste, pelo nome. `template.yaml` (SAM), `serverless.template` (Lambda em .NET) e
    `default.conf.template` (nginx) vão para produção: ali a palavra "template" não quer dizer exemplo."""
    nome = PurePosixPath(caminho).name
    if not RE_MODELO_LOCAL.search(nome):
        nome = re.sub(r"(?i)(?:^|\.)(?:template|tpl)(?=\.(?:ya?ml|json)$|$)", "", nome)
    return bool(RE_AMBIENTE_LOCAL.search(nome))


def _ajustar(caminho: str, gravidade: str, certeza: str, generico: bool = False) -> tuple[str, str]:
    """Ambiente local, teste e documento pesam menos: a credencial provavelmente não abre nada de produção."""
    if de_teste(caminho) or RE_DOCUMENTO.search(caminho):
        return rebaixar(gravidade, 2), CANDIDATO
    if de_ambiente_local(caminho) or "/.devcontainer/" in f"/{caminho}":
        return rebaixar(gravidade, 1 + generico), CANDIDATO
    if generico and "/.github/" in f"/{caminho}":
        return rebaixar(gravidade), CANDIDATO
    return gravidade, certeza


def _validade_do_jwt(corpo: str) -> tuple[str, str]:
    """(gravidade, frase) pelo `exp` do token gravado: vencido não é achado; sem validade abre para sempre."""
    try:
        dados = json.loads(base64.urlsafe_b64decode(corpo + "=" * (-len(corpo) % 4)))
        validade = dados.get("exp")
    except (ValueError, AttributeError):
        return "", ""
    if validade is None:
        return "alta", "token JWT sem validade: abre para sempre"
    try:
        quando = datetime.fromtimestamp(float(validade), timezone.utc).date()
    except (ValueError, OverflowError, OSError):
        return "", ""
    return ("critica", f"token JWT válido até {quando:%d/%m/%Y}") if quando >= date.today() else ("", "")


def _corpo_da_chave(depois: str) -> str:
    """Começo do conteúdo da chave privada, sem quebra, aspas nem escape: identifica a chave onde quer que esteja escrita."""
    return re.sub(r"\\[rn]|[\s\"'+,\\]", "", depois)[:40]


def segredos(caminho: str, texto: str, valores: dict[str, str] | None = None) -> list[Achado]:
    """`valores` recebe marca → valor cru, só para quem compara com o que já está publicado; `Achado` nunca o leva."""
    achados: list[Achado] = []
    usados: list[tuple[int, int]] = []

    def novo(posicao: int, fim: int, trecho: str, detalhe: str, gravidade: str, certeza: str = PROVADO, generico: bool = False, valor: str = ""):
        if any(a < fim and posicao < b for a, b in usados):
            return
        usados.append((posicao, fim))
        gravidade, certeza = _ajustar(caminho, gravidade, certeza, generico)
        cru = valor or texto[posicao:fim]
        if valores is not None:
            valores[marcar(cru)] = cru
        achados.append(Achado("segredo-no-codigo", caminho, _linha(texto, posicao), trecho, detalhe, certeza, gravidade, marca=marcar(cru)))

    for m in RE_CHAVE_PRIVADA.finditer(texto):
        cifrada = "ENCRYPTED" in m.group(1)
        novo(m.start(), m.end(), m.group(0), "Chave privada" + (" cifrada" if cifrada else "") + " no repositório.", "media" if cifrada else "critica", valor=_corpo_da_chave(texto[m.end():m.end() + 300]))
    for ancoras, padrao, nome, gravidade in CREDENCIAIS:
        for m in padrao.finditer(texto) if any(a in texto for a in ancoras) else ():
            valor = m.group(1) if padrao.groups else m.group(0)
            if "EXAMPLE" not in valor and not re.fullmatch(r"(.)\1+", valor[-8:]):
                novo(m.start(), m.end(), f"{nome}: {mascarar(valor)}", f"{nome} gravada no arquivo.", gravidade, valor=valor)
    for m in RE_JWT.finditer(texto) if "eyJ" in texto else ():
        gravidade, frase = _validade_do_jwt(m.group(1))
        if gravidade:
            novo(m.start(), m.end(), mascarar(m.group(0)), f"{frase[0].upper()}{frase[1:]}.", gravidade)
    for m in RE_URL_COM_SENHA.finditer(texto) if "://" in texto and "@" in texto else ():
        esquema, usuario, senha, host = m.groups()
        if not e_marcador(senha) and "." + senha.lower() not in (".password", ".senha", ".pass", ".pwd"):
            local = bool(RE_HOST_LOCAL.match(host))
            novo(m.start(), m.end(), f"{esquema}://{usuario}:{mascarar(senha)}@{host}", f"Senha na URL de conexão ({esquema}).", "baixa" if local else "critica", CANDIDATO if local else PROVADO,
                 valor=senha)
    vistas = set()
    for m in RE_CONEXAO.finditer(texto):
        inicio, fim = texto.rfind("\n", 0, m.start()) + 1, texto.find("\n", m.end())
        if not RE_SENHA_NA_CONEXAO.search(texto, inicio, fim if fim > 0 else len(texto)):  # conexão em várias linhas, dentro das aspas
            abre, fecha = max(texto.rfind('"', max(0, m.start() - 800), m.start()), inicio), texto.find('"', m.end(), m.end() + 800)
            inicio, fim = (abre, fecha) if fecha > 0 and RE_SENHA_NA_CONEXAO.search(texto, abre, fecha) else (inicio, fim)
        if inicio not in vistas:
            vistas.add(inicio)
            achados += _conexao(caminho, texto, inicio, texto[inicio:fim if fim > 0 else len(texto)], novo)
    baixo = texto.lower()
    if not any(p in baixo for p in PALAVRAS_DE_SEGREDO) or de_teste(caminho) or RE_DOCUMENTO.search(caminho) or RE_TRADUCAO.search(caminho):
        return achados  # `senha = "abc"` em teste, manual ou tradução não abre nada; as credenciais de formato conhecido já foram vistas
    solto, codigo = bool(RE_ARQUIVO_SOLTO.search(caminho)), bool(RE_CODIGO.search(caminho))
    pares = [] if codigo else [(m.start(1), m.end(), m.group(1), m.group(2)) for m in RE_PAR_NO_VALOR.finditer(texto)]
    declaracoes = pares + [(m.start(), m.end(), m.group("chave") or m.group("chave_xml") or m.group("chave_tag") or "", m.group("valor") or m.group("valor_xml") or m.group("valor_tag") or "")
                   for m in RE_DECLARA.finditer(texto)]
    if solto:
        posicao = 0
        for linha in texto.splitlines(keepends=True):
            if m := RE_DECLARA_SOLTA.match(linha):
                declaracoes.append((posicao + m.start("chave"), posicao + m.end("valor"), m.group("chave"), m.group("valor")))
            posicao += len(linha)
    for inicio, fim, chave, valor in declaracoes:
        if not chave_secreta(chave) or e_marcador(valor) or RE_CONEXAO.search(valor):
            continue
        valor, senha = valor.strip(), palavras_da_chave(chave)[-1] in ("senha", "password", "passwd", "pwd", "pass", "passphrase")
        if codigo and (not tem_cara_de_segredo(valor) or re.search(r"[\s{}()]", valor)):
            continue
        padrao = valor.lower() in SENHAS_PADRAO
        if not codigo and not padrao and not (tem_cara_de_segredo(valor) or (senha and len(valor) >= 4 and not re.search(r"\s", valor))):
            continue
        novo(inicio, fim, f"{chave} = \"{mascarar(valor)}\"", f"`{chave}` tem valor fixo" + (" e é senha padrão, a primeira que um ataque testa." if padrao else "."),
             "media" if padrao else "critica" if not codigo or senha or len(valor) >= 16 else "alta", CANDIDATO if padrao or codigo else PROVADO, True, "" if padrao else valor)
    if caminho.lower().endswith(".sql"):
        for m in RE_SENHA_EM_SQL.finditer(texto):
            if not e_marcador(m.group(1)):
                novo(m.start(), m.end(), m.group(0), "Senha de usuário do banco no script.", "critica", valor=m.group(1))
    return achados


def _conexao(caminho: str, texto: str, inicio: int, linha: str, novo) -> list[Achado]:
    m, host, usuario = RE_SENHA_NA_CONEXAO.search(linha), RE_HOST_NA_CONEXAO.search(linha), RE_USUARIO_NA_CONEXAO.search(linha)
    senha = next((g for g in m.groups() if g), "").strip() if m else None
    achados, onde, mostra = [], _linha(texto, inicio + len(linha) - len(linha.lstrip())), linha.strip()
    mostra = mostra.replace(senha, mascarar(senha)) if senha else mostra
    local = bool(host and RE_HOST_LOCAL.match(host.group(1).strip()))
    if senha and not e_marcador(senha):
        novo(inicio, inicio + len(linha), mostra, "Senha do banco na string de conexão" + (" (servidor local)." if local else "."), "baixa" if local else "critica",
             CANDIDATO if local else PROVADO, valor=senha)
    elif senha == "" and usuario and not local and not re.match(r"[\"']{1,3}\s*(?:\+|&|,|\.)|\{", linha[m.end():]) and not re.search(r"(?i)(?:integrated|trusted)[_ ]?(?:security|connection)\s*=\s*(?:true|yes|sspi)", linha):
        achados.append(Achado("senha-fraca", caminho, onde, mostra, "Conexão com o banco sem senha.", CANDIDATO, "alta"))
    if usuario and usuario.group(1).strip().lower() in SUPERUSUARIOS and not local and host and not e_marcador(host.group(1)):
        achados.append(Achado("banco-com-superusuario", caminho, onde, mostra, f"A aplicação entra no banco como `{usuario.group(1).strip()}`.", CANDIDATO))
    if not local and re.search(r"(?i)\btrust\s*server\s*certificate\s*=\s*true", linha):
        achados.append(Achado("tls-sem-validacao", caminho, onde, mostra, "Conexão com o banco aceita qualquer certificado.", CANDIDATO, "media"))
    elif not local and re.search(r"(?i)\bencrypt\s*=\s*(?:false|no|optional)|\bssl\s*mode\s*=\s*(?:disable|allow|prefer|none)", linha):
        achados.append(Achado("trafego-sem-cifra", caminho, onde, mostra, "Conexão com o banco sem TLS.", CANDIDATO))
    return achados


def arquivo_proibido(caminho: str) -> Achado | None:
    """Arquivo que não devia estar versionado, só pelo nome (o conteúdo é binário ou não interessa)."""
    for padrao, detalhe, gravidade in RE_ARQUIVO_PROIBIDO:
        if padrao.search(caminho):
            gravidade, certeza = _ajustar(caminho, gravidade, CANDIDATO)
            return Achado("segredo-no-codigo", caminho, 1, PurePosixPath(caminho).name, f"{detalhe}.", certeza, gravidade)
    return None


# ---------------------------------------------------------------- padrões de uma linha, por tipo de arquivo
# (arquivo, regra, padrão, detalhe, gravidade ou "" para a da regra, certeza)
_XML_DE_CONFIG = re.compile(r"(?i)\.config$")
_APPSETTINGS = re.compile(r"(?i)(?:^|/)(?:appsettings|settings|config|configuration)[\w.-]*\.(?:json|ya?ml)$|\.env[\w.-]*$|\.properties$|/(?:values|deployment|configmap)[\w.-]*\.ya?ml$")
_IMPLANTACAO = re.compile(r"(?i)^(?!.*\.github/).*(?:Dockerfile|\.ya?ml$|\.tf(?:vars)?$|Production|Prod\b|\.env$|web\.release\.config$)")
_DOCKERFILE = re.compile(r"(?i)(?:^|/)(?:[\w.-]*\.)?Dockerfile[\w.-]*$")
_YAML = re.compile(r"(?i)\.ya?ml$")
_NGINX = re.compile(r"(?i)nginx[\w./-]*\.(?:conf|template|tpl)[\w.]*$|\.nginx$|(?:^|/)(?:sites-(?:available|enabled)|conf\.d)/|(?:^|/)default\.conf(?:\.template)?$")
_SCRIPT = re.compile(r"(?i)Dockerfile|\.(?:sh|ps1|bat|cmd|ya?ml)$|Jenkinsfile")
_NPMRC, _NUGET = re.compile(r"(?i)(?:^|/)\.(?:npmrc|yarnrc(?:\.yml)?)$"), re.compile(r"(?i)(?:^|/)nuget\.config$")
_MSBUILD = re.compile(r"(?i)\.(?:csproj|props|targets|vbproj)$")
P, C = PROVADO, CANDIDATO
LINHAS = tuple((arquivo, regra, re.compile(padrao, re.I | re.M), detalhe, gravidade, certeza) for arquivo, regra, padrao, detalhe, gravidade, certeza in (
    # ASP.NET clássico
    (_XML_DE_CONFIG, "configuracao-de-depuracao", r"<compilation\b[^>]*\bdebug=\"true\"[^>]*>", "Compilação em depuração.", "", P),
    (_XML_DE_CONFIG, "configuracao-de-depuracao", r"<customErrors\b[^>]*\bmode=\"Off\"[^>]*>", "Erro completo para qualquer visitante.", "", P),
    (_XML_DE_CONFIG, "configuracao-de-depuracao", r"<trace\b[^>]*\benabled=\"true\"[^>]*>", "trace.axd mostra requisições, cookies e sessão.", "", P),
    (_XML_DE_CONFIG, "configuracao-de-depuracao", r"<httpErrors\b[^>]*\berrorMode=\"Detailed\"[^>]*>", "IIS mostra o erro detalhado.", "", P),
    (_XML_DE_CONFIG, "configuracao-de-depuracao", r"\bincludeExceptionDetailInFaults=\"true\"", "O serviço WCF devolve a pilha.", "", P),
    (_XML_DE_CONFIG, "contencao-do-iis-desligada", r"\bvalidateRequest=\"false\"", "Aceita HTML e script no formulário.", "", P),
    (_XML_DE_CONFIG, "contencao-do-iis-desligada", r"\benableViewStateMac=\"false\"", "ViewState sem assinatura: vira execução de código.", "critica", P),
    (_XML_DE_CONFIG, "contencao-do-iis-desligada", r"<machineKey\b[^>]*\bvalidationKey=\"[0-9A-F]{40,}[^>]*>", "machineKey no repositório: quem a tem forja ViewState e cookie e executa "
     "código no servidor. Troque a chave.", "critica", P),
    (_XML_DE_CONFIG, "contencao-do-iis-desligada", r"\brequestValidationMode=\"[0-3](?:\.\d+)?\"", "Validação de requisição antiga: só confere parte da entrada.", "media", P),
    (_XML_DE_CONFIG, "contencao-do-iis-desligada", r"\bviewStateEncryptionMode=\"Never\"", "ViewState legível no navegador.", "baixa", P),
    (_XML_DE_CONFIG, "cookie-fragil", r"\bhttpOnlyCookies=\"false\"", "Script da página lê o cookie.", "", P),
    (_XML_DE_CONFIG, "cookie-fragil", r"<forms\b[^>]*\brequireSSL=\"false\"[^>]*>|<httpCookies\b[^>]*\brequireSSL=\"false\"[^>]*>", "Cookie vai em http.", "", P),
    (_XML_DE_CONFIG, "cookie-fragil", r"<forms\b[^>]*\bprotection=\"(?:None|Encryption|Validation)\"[^>]*>", "Cookie de login sem cifra ou sem assinatura.", "alta", P),
    (_XML_DE_CONFIG, "cookie-fragil", r"<sessionState\b[^>]*\bcookieless=\"(?:true|UseUri|AutoDetect)\"[^>]*>", "A sessão viaja na URL.", "", P),
    (_XML_DE_CONFIG, "pasta-publicada", r"<directoryBrowse\b[^>]*\benabled=\"true\"[^>]*>", "IIS lista os arquivos da pasta.", "", P),
    (_XML_DE_CONFIG, "painel-aberto", r"allowRemoteAccess=\"(?:1|true|yes|on)\"|<add\b[^>]*key=\"elmah\.mvc\.requiresAuthentication\"[^>]*value=\"false\"", "Elmah aberto para acesso remoto.", "", P),
    (_XML_DE_CONFIG, "cors-aberto", r"<add\b[^>]*name=\"Access-Control-Allow-Origin\"[^>]*value=\"\*\"[^>]*>", "CORS com `*` no IIS.", "", P),
    (_XML_DE_CONFIG, "trafego-sem-cifra", r"<security\b[^>]*\bmode=\"None\"[^>]*>", "Binding do WCF sem segurança.", "", C),
    (_XML_DE_CONFIG, "tls-antigo", r"Switch\.System\.(?:Net\.DontEnableSchUseStrongCrypto|ServiceModel\.DisableUsingServicePointManagerSecurityProtocols)=true", "Volta ao TLS antigo.", "", P),
    (_XML_DE_CONFIG, "limite-desligado", r"\bmaxAllowedContentLength=\"(?:4294967295|2147483647|[1-9]\d{9,})\"|\bmaxRequestLength=\"[1-9]\d{6,}\"", "Requisição de até "
     "gigabytes.", "", P),
    # configuração moderna
    (_APPSETTINGS, "configuracao-de-depuracao", r"[\"']?(?:DetailedErrors|IncludeErrorDetail|EnableSensitiveDataLogging|ShowPII)[\"']?\s*[:=]\s*[\"']?true", "Detalhe de erro ou dado sensível ligado.", "", P),
    (_APPSETTINGS, "tls-sem-validacao", r"[\"']?[\w.:]*(?:IgnoreSsl\w*|SkipSsl\w*|IgnoreCertificate\w*|AllowInvalidCertificate\w*|EnableSslCertificateVerification|ssl\.endpoint\.identification|"
     r"VerifySsl|ValidateCertificate)[\"']?\s*[:=]\s*[\"']?(?P<v>true|false)", "Certificado sem conferência na configuração.", "", C),
    (_APPSETTINGS, "trafego-sem-cifra", r"[\"']?[\w.:]*security[._]?protocol[\"']?\s*[:=]\s*[\"']?(?:plaintext|sasl_?plaintext)\b", "Kafka sem TLS.", "", C),
    (_IMPLANTACAO, "configuracao-de-depuracao", r"(?:ASPNETCORE|DOTNET)_ENVIRONMENT[\"']?\s*[:=,]?\s*(?:value\s*[:=]\s*)?[\"']?Development\b", "Ambiente de desenvolvimento na implantação: "
     "liga página de erro e Swagger.", "alta", C),
    (_IMPLANTACAO, "configuracao-de-depuracao", r"\b(?:NODE_ENV)[\"']?\s*[:=]\s*[\"']?development\b|\bFLASK_DEBUG\s*=\s*1|\bDJANGO_DEBUG\s*=\s*True", "Modo de desenvolvimento na implantação.", "", C),
    # contêiner
    (_DOCKERFILE, "container-fragil", r"^\s*ADD\s+https?://\S+", "Baixa arquivo na construção sem conferir a soma.", "", P),
    (_DOCKERFILE, "container-fragil", r"^\s*EXPOSE\s+(?:22|2375|3389)\b", "Expõe porta de administração.", "", P),
    (_SCRIPT, "container-fragil", r"\b(?:curl|wget)\b[^|\n]*https?://[^|\n]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b", "Executa script baixado sem conferir.", "", P),
    (_SCRIPT, "tls-sem-validacao", r"\bcurl\b[^\n|;&]*\s(?:-k|--insecure)\b|\bwget\b[^\n|;&]*--no-check-certificate|NODE_TLS_REJECT_UNAUTHORIZED\W+0\b|GIT_SSL_NO_VERIFY\W+(?:1|true)|"
     r"strict-ssl\s+false|--trusted-host\s|-SkipCertificateCheck\b", "Baixa ou chama sem conferir o certificado.", "", P),
    (_DOCKERFILE, "container-fragil", r"^\s*RUN\b.*\bchmod\s+(?:-R\s+)?0?777\b", "Qualquer usuário do contêiner escreve nesse caminho.", "baixa", P),
    (_YAML, "container-fragil", r"^\s*privileged:\s*[\"']?true", "Contêiner privilegiado: controla a máquina.", "alta", P),
    (_YAML, "container-fragil", r"/var/run/docker\.sock", "docker.sock montado: quem entra no contêiner controla a máquina.", "alta", P),
    (_YAML, "container-fragil", r"^\s*(?:hostNetwork|hostPID|hostIPC):\s*true|^\s*network_mode:\s*[\"']?host|^\s*allowPrivilegeEscalation:\s*true|^\s*runAsUser:\s*0\b|^\s*runAsNonRoot:\s*false",
     "Contêiner com acesso de máquina ou de root.", "", P),
    (_YAML, "container-fragil", r"^\s*-\s*[\"']?(?:SYS_ADMIN|NET_ADMIN|SYS_PTRACE|ALL)[\"']?\s*$", "Capacidade do kernel concedida ao contêiner.", "", C),
    (_YAML, "nuvem-aberta", r"^\s*name:\s*cluster-admin\s*$", "Conta ligada ao papel cluster-admin.", "", C),
    # nuvem em YAML/JSON (CloudFormation, SAM, Serverless)
    (re.compile(r"(?i)\.(?:ya?ml|json|template)$"), "nuvem-aberta", r"[\"']?(?:AuthType|FunctionUrlAuthType)[\"']?\s*:\s*[\"']?NONE\b", "URL de Lambda sem autenticação.", "alta", P),
    (re.compile(r"(?i)\.(?:ya?ml|json|template)$"), "nuvem-aberta", r"[\"']?PubliclyAccessible[\"']?\s*:\s*[\"']?true", "Banco acessível pela internet.", "critica", P),
    (re.compile(r"(?i)\.(?:ya?ml|json|template)$"), "nuvem-aberta", r"[\"']?AccessControl[\"']?\s*:\s*[\"']?PublicRead(?:Write)?\b", "Bucket público.", "critica", P),
    (re.compile(r"(?i)\.(?:ya?ml|json|template)$"), "nuvem-aberta", r"[\"']?HttpTokens[\"']?\s*:\s*[\"']?optional\b", "IMDSv1 ligado: SSRF lê a credencial da máquina.", "alta", P),
    # nginx
    (_NGINX, "pasta-publicada", r"^\s*autoindex\s+on\b", "Lista os arquivos da pasta.", "", P),
    (_NGINX, "tls-antigo", r"^\s*ssl_protocols\b[^;]*\b(?:SSLv[23]|TLSv1(?:\.1)?(?=[\s;]))[^;]*;", "Aceita TLS antigo.", "", P),
    (_NGINX, "tls-sem-validacao", r"^\s*proxy_ssl_verify\s+off\b", "Não confere o certificado do serviço de trás.", "media", P),
    (_NGINX, "limite-desligado", r"^\s*client_max_body_size\s+0\s*;", "Sem limite de tamanho.", "", P),
    (_NGINX, "requisicao-para-url-de-entrada", r"^\s*proxy_pass\s+(?:https?://)?\$(?:arg_\w+|http_\w+|request_uri|uri|cookie_\w+|1)\b[^;]*;", "O destino do proxy sai da requisição.", "critica", P),
    (_NGINX, "cors-aberto", r"^\s*add_header\s+[\"']?Access-Control-Allow-Origin[\"']?\s+[\"']?(?:\*|\$http_origin)", "CORS aberto no nginx.", "", P),
    (_NGINX, "identidade-por-cabecalho", r"^\s*proxy_set_header\s+X-(?:User|Usuario|Tenant|Role)[\w-]*\s+\$http_x_", "Repassa a identidade que veio do cliente.", "", P),
    # pacotes
    (_NPMRC, "origem-de-pacote-insegura", r"^\s*strict-ssl\s*=\s*false|^\s*(?:@[\w-]+:)?registry\s*[=:]\s*[\"']?http://", "Registro de pacotes sem TLS conferido.", "", P),
    (_NUGET, "origem-de-pacote-insegura", r"value=\"http://[^\"]+\"|allowInsecureConnections=\"true\"", "Fonte de pacotes por http.", "", P),
    (_MSBUILD, "origem-de-pacote-insegura", r"<NuGetAudit>\s*false|<NoWarn>[^<]*NU190[1-4]", "Aviso de pacote vulnerável silenciado no build.", "", P),
    (_MSBUILD, "desserializacao-insegura", r"<EnableUnsafeBinaryFormatterSerialization>\s*true", "BinaryFormatter religado no projeto.", "", P),
    (_MSBUILD, "sem-arquivo-de-trava", r"<Package(?:Reference|Version)\b[^>]*\bVersion=\"[^\"]*\*[^\"]*\"", "Versão flutuante: o build pega a publicada há uma hora, inclusive a do invasor.", "", P),
    # arquivo de política de outro domínio
    (re.compile(r"(?i)crossdomain\.xml$|clientaccesspolicy\.xml$"), "cors-aberto", r"(?:domain|uri)=\"\*\"", "Política que libera qualquer domínio.", "", P),
))
del P, C


def _por_linha(caminho: str, texto: str) -> list[Achado]:
    achados = []
    for arquivo, regra, padrao, detalhe, gravidade, certeza in LINHAS:
        if not arquivo.search(caminho):
            continue
        for m in padrao.finditer(texto):
            inicio = texto.rfind("\n", 0, m.start() + 1) + 1 if texto[m.start():m.start() + 1] != "\n" else m.start() + 1
            linha = texto[inicio:(texto.find("\n", m.end()) + len(texto) + 1) % (len(texto) + 1) or len(texto)]
            if re.match(r"\s*(?:#|//|<!--|--|;)", linha) or _em_comentario_xml(texto, m.start()):
                continue
            if "v" in padrao.groupindex:  # chaves que "ignoram" querem false; chaves que "conferem" querem true
                ignora = re.search(r"(?i)ignore|skip|allow", m.group(0))
                if (m.group("v").lower() == "true") != bool(ignora):
                    continue
            grave = gravidade or ""
            if de_ambiente_local(caminho) or de_teste(caminho):
                if regra in ("configuracao-de-depuracao", "trafego-sem-cifra", "tls-sem-validacao"):
                    continue
                grave = "baixa"
            achados.append(Achado(regra, caminho, _linha(texto, m.start() + len(m.group(0)) - len(m.group(0).lstrip())), m.group(0), detalhe, certeza, grave))
    return achados


def _em_comentario_xml(texto: str, posicao: int) -> bool:
    abre = texto.rfind("<!--", 0, posicao)
    return abre >= 0 and texto.find("-->", abre, posicao) < 0


# ---------------------------------------------------------------- certificado do cliente na borda
# A mesma escolha (pedir o certificado e atender quem não manda) tem um nome em cada borda.
# (padrão, detalhe, gravidade, certeza, regra, o que no arquivo mostra que alguém confere depois)
RE_FALA_DE_MTLS = re.compile(r"(?i)ssl_?verify_?client|tls-verify-client|PeerAuthentication|OPTIONAL_MUTUAL|clientAuthType|\bverify\s+optional|SslNegotiateCert|ClientCertificateMode|"
                             r"client_?cert(?:ificate)?_?mode|mutual_?(?:tls_?)?authentication|certificateValidationMode")
_SO_PEDE = "atende também quem não manda certificado"
CERTIFICADO_NA_BORDA = tuple((re.compile(padrao, re.I | re.M), detalhe, gravidade, certeza, regra, re.compile(confere, re.I) if confere else None)
                             for padrao, detalhe, gravidade, certeza, regra, confere in (
    (r"^\s*ssl_verify_client\s+optional_no_ca\s*;", "O nginx pede o certificado e não confere quem o emitiu.", "alta", PROVADO, "mtls-sem-efeito", r"\$ssl_client_(?:verify|fingerprint)"),
    (r"^\s*ssl_verify_client\s+optional\s*;", f"O nginx {_SO_PEDE}.", "alta", PROVADO, "mtls-sem-efeito", r"\$ssl_client_verify"),
    (r"^\s*SSLVerifyClient\s+optional(?:_no_ca)?\b", f"O Apache {_SO_PEDE}.", "alta", PROVADO, "mtls-sem-efeito", r"SSL_CLIENT_(?:VERIFY|S_DN|M_SERIAL)|SSLRequire\b"),
    (r"^\s*bind\b[^\n]*\bverify\s+optional\b", f"O HAProxy {_SO_PEDE}.", "alta", PROVADO, "mtls-sem-efeito", r"ssl_c_(?:used|verify|s_dn|sha1)|ssl_fc_has_crt"),
    (r"auth-tls-verify-client[\"']?\s*:\s*[\"']?(?:optional(?:_no_ca)?|off)\b", f"O ingress {_SO_PEDE}.", "alta", CANDIDATO, "mtls-sem-efeito", None),
    (r"\bclientAuthType[\"']?\s*[:=]\s*[\"']?(?:Request|RequireAny)ClientCert\b", "O Traefik pede o certificado e não confere quem o emitiu.", "alta", PROVADO, "mtls-sem-efeito", None),
    (r"\bclientAuthType[\"']?\s*[:=]\s*[\"']?VerifyClientCertIfGiven\b", f"O Traefik {_SO_PEDE}.", "alta", PROVADO, "mtls-sem-efeito", None),
    (r"^kind:\s*PeerAuthentication\b(?:(?!^---)[\s\S])*?\bmode:\s*[\"']?(?:PERMISSIVE|DISABLE)\b", "A malha aceita chamada sem certificado entre os serviços: `PERMISSIVE` é para a migração.",
     "media", CANDIDATO, "mtls-sem-efeito", None),
    (r"^\s*mode:\s*[\"']?OPTIONAL_MUTUAL\b", f"O gateway do Istio {_SO_PEDE}.", "media", CANDIDATO, "mtls-sem-efeito", None),
    (r"\bsslFlags=\"(?![^\"]*SslRequireCert)[^\"]*SslNegotiateCert[^\"]*\"", f"O IIS {_SO_PEDE}: falta `SslRequireCert`.", "media", CANDIDATO, "mtls-sem-efeito", None),
    (r"\"ClientCertificateMode\"\s*:\s*\"(?:Allow|Delay)Certificate\"", f"O Kestrel {_SO_PEDE}: confira se a aplicação recusa.", "media", CANDIDATO, "mtls-sem-efeito", None),
    (r"\bclient_?cert(?:ificate)?_?mode[\"']?\s*[:=]\s*[\"']?Optional(?:InteractiveUser)?\b", f"O App Service {_SO_PEDE}: confira se a aplicação recusa.", "media", CANDIDATO, "mtls-sem-efeito", None),
    (r"\bmutual_authentication\s*\{[^{}]*\bmode\s*=\s*\"passthrough\"|\bMutualAuthentication[\"']?\s*:[^\n]*\n?[^\n]*\n?[^\n]*\bMode[\"']?\s*:\s*[\"']?passthrough\b",
     "O balanceador repassa qualquer certificado, no cabeçalho `X-Amzn-Mtls-Clientcert`: quem confere a cadeia e o titular tem de ser a aplicação.", "media", CANDIDATO, "mtls-sem-efeito", None),
    (r"\bmutual_tls_authentication\s*\{|\bMutualTlsAuthentication[\"']?\s*:", "O mTLS vale no domínio próprio; o endereço padrão da API (`execute-api`) continua atendendo sem certificado. Desligue-o "
     "(`disable_execute_api_endpoint`, `DisableExecuteApiEndpoint`).", "alta", CANDIDATO, "mtls-sem-efeito", r"disable_?execute_?api_?endpoint[\"']?\s*[:=]\s*[\"']?true"),
    (r"<clientCertificate>(?:(?!</clientCertificate>)[\s\S])*?certificateValidationMode=\"None\"", "O WCF não confere o certificado do cliente.", "alta", PROVADO, "mtls-sem-efeito", None),
    (r"<serviceCertificate>(?:(?!</serviceCertificate>)[\s\S])*?certificateValidationMode=\"None\"", "O WCF não confere o certificado do servidor.", "alta", PROVADO, "tls-sem-validacao", None),
))
# o provedor do Pix deixa cadastrar o aviso sem mTLS: vale em qualquer arquivo, inclusive no código e no script de cadastro
RE_CADASTRO_SEM_MTLS = re.compile(r"(?i)x-skip-mtls-checking[\"']?\]?\s*(?:[:=,]|=>)\s*[\"']?true\b|\bvalidate_?mtls[\"']?\]?\s*(?:[:=]|=>)\s*[\"']?false\b")


def _certificado_na_borda(caminho: str, texto: str) -> list[Achado]:
    achados = []

    def novo(m: re.Match, detalhe: str, gravidade: str, certeza: str, regra: str = "mtls-sem-efeito", trecho: str = "") -> None:
        fim = m.end() if "\n" not in m.group(0).strip() else m.start() + len(m.group(0).rstrip())
        inicio = texto.rfind("\n", 0, fim) + 1  # a linha do valor: em YAML e XML o bloco começa bem antes
        linha = texto[inicio:(texto.find("\n", fim) + len(texto) + 1) % (len(texto) + 1) or len(texto)]
        if not re.match(r"\s*(?:#|//|<!--|--|;|\*)", linha) and not _em_comentario_xml(texto, fim - 1):
            gravidade, certeza = _ajustar(caminho, gravidade, certeza)
            achados.append(Achado(regra, caminho, _linha(texto, inicio), trecho or linha.strip(), detalhe, certeza, gravidade))

    documento = bool(RE_DOCUMENTO.search(caminho))
    if not documento and not RE_CODIGO.search(caminho) and RE_FALA_DE_MTLS.search(texto):
        for padrao, detalhe, gravidade, certeza, regra, confere in CERTIFICADO_NA_BORDA:
            for m in padrao.finditer(texto):
                if confere and (visto := [v for v in confere.finditer(texto)]):
                    if not all(re.search(r"\b(?:proxy_set_header|fastcgi_param|uwsgi_param|grpc_set_header|log_format)\s[^;{}\n]*$", texto[max(0, v.start() - 200):v.start()]) for v in visto):
                        continue
                    novo(m, f"{detalhe[:-1]}, e só repassa o resultado: confira se a aplicação recusa quando não é `SUCCESS`.", "media", CANDIDATO, regra)
                else:
                    novo(m, detalhe, gravidade, certeza, regra)
    if not documento and "mtls" in texto.lower():
        for m in RE_CADASTRO_SEM_MTLS.finditer(texto):
            novo(m, "O aviso do Pix está cadastrado sem mTLS: quem descobre o endereço manda um aviso falso. Se for exceção, registre o motivo e compense: origem do provedor na borda, segredo no "
                    "endereço e consulta na API antes de liberar.", "alta", CANDIDATO, trecho=m.group(0))
    return achados


# ---------------------------------------------------------------- prazo de sessão e de token na configuração
RE_PRAZO = re.compile(r"""^\s*(?:-\s*)?["']?(?P<chave>[\w.:-]*(?:expir\w*|lifetime|validade|dura[cç][aã]o|duration|timeout|ttl|max_?age)[\w.-]*)["']?\s*[:=]\s*["']?"""
                      r"""(?:(?P<dias>\d+)\.\d\d:\d\d(?::\d\d)?|(?P<valor>\d+(?:\.\d+)?)\s*(?P<unidade>[a-z]*))["']?\s*,?\s*$""", re.I | re.M)
RE_DE_ACESSO = re.compile(r"(?i)jwt|token|bearer|access|acesso|sess(?:ion|ao|ão)|auth|login|identity|cookie")
RE_DE_OUTRA_COISA = re.compile(r"(?i)refresh|renov|remember|lembrar|reset|confirm|e-?mail|cache|lock|cert|http|request|sql|command|connect|signed|sas|url|upload|retry|circuit|redis|otp|code|codigo|invite|convite|clock")
_UNIDADES = ((re.compile(r"(?i)milli|ms\b|milis"), 1 / 60_000), (re.compile(r"(?i)segundo|second|secs?\b|segs?\b"), 1 / 60), (re.compile(r"(?i)minut|mins?\b"), 1),
             (re.compile(r"(?i)hora|hour|hrs?\b"), 60), (re.compile(r"(?i)dias?\b|days?\b|dias|days"), 1440))


def _pai(texto: str, posicao: int) -> str:
    """Nome da chave que contém a posição: `"Jwt": {`, no JSON, ou a linha de recuo menor, no YAML."""
    if (abre := texto.rfind("{", 0, posicao)) >= 0 and _fim_do_bloco(texto, abre) > posicao:
        m = re.search(r"([\w.:-]+)[\"']?\s*[:=]\s*$", texto[max(0, abre - 90):abre])
        return m.group(1) if m else ""
    linhas = texto[:posicao].splitlines()
    atual = texto[texto.rfind("\n", 0, posicao) + 1:posicao + 80]
    recuo = len(atual) - len(atual.lstrip())
    return next((x.strip() for x in reversed(linhas[-60:]) if x.strip() and len(x) - len(x.lstrip()) < recuo), "")


def _sessao_na_config(caminho: str, texto: str) -> list[Achado]:
    achados = []

    def novo(onde: int, trecho: str, sujeito: str, minutos: float, teto: int) -> None:
        if minutos > teto:
            frase, certeza, gravidade = prazo_longo(sujeito, minutos)
            gravidade, certeza = _ajustar(caminho, gravidade, certeza)
            achados.append(Achado("sessao-longa", caminho, _linha(texto, onde), trecho, frase, certeza, gravidade))

    if _XML_DE_CONFIG.search(caminho):
        for m in re.finditer(r"<(?:forms|sessionState)\b[^>]*\btimeout=\"(\d+)\"[^>]*>", texto, re.I):
            if not _em_comentario_xml(texto, m.start()):
                novo(m.start(), m.group(0), "A sessão", int(m.group(1)), 1440)
        return achados
    for m in RE_PRAZO.finditer(texto):
        onde = f"{_pai(texto, m.start('chave'))} {m.group('chave')}"
        if not RE_DE_ACESSO.search(onde) or RE_DE_OUTRA_COISA.search(onde):
            continue
        if m.group("dias"):
            minutos = int(m.group("dias")) * 1440
        else:
            escrita = {"d": "days", "h": "hours", "m": "minutes", "s": "seconds"}.get((m.group("unidade") or "").lower(), m.group("unidade")) or re.sub(r"(?<=[a-z])(?=[A-Z])|_", " ", m.group("chave"))
            vale = next((v for padrao, v in _UNIDADES if padrao.search(escrita)), 0)
            minutos = float(m.group("valor")) * vale
        sessao = re.search(r"(?i)sess|cookie", onde) and not re.search(r"(?i)token|jwt", onde)
        novo(m.start("chave"), m.group(0), "A sessão" if sessao else "O token de acesso", minutos, 43_200 if sessao else 1440)
    return achados


# ---------------------------------------------------------------- Dockerfile
RE_IMAGEM_SEM_ROOT = re.compile(r"(?i)chiseled|nonroot|distroless|unprivileged|rootless|\bscratch\b")


def _dockerfile(caminho: str, texto: str) -> list[Achado]:
    achados, etapas = [], []
    argumentos = dict(re.findall(r"(?im)^\s*ARG\s+(\w+)=(\S+)", texto))
    for i, linha in enumerate(texto.splitlines(), 1):
        if m := re.match(r"(?i)\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", linha):
            imagem = re.sub(r"\$\{?(\w+)(?::-[^}]*)?\}?", lambda v: argumentos.get(v.group(1), v.group(0)), m.group(1))
            etapas.append({"imagem": imagem, "nome": (m.group(2) or "").lower(), "linha": i, "usuario": None})
            nome_da_imagem = imagem.split("/")[-1]
            if imagem.lower() not in {e["nome"] for e in etapas[:-1]} and imagem.lower() != "scratch" and "$" not in imagem and "@sha256" not in imagem and \
                    (":" not in nome_da_imagem or nome_da_imagem.endswith(":latest")):
                achados.append(Achado("container-fragil", caminho, i, linha, "Imagem sem versão fixa: cada build pode trazer outra.", gravidade="baixa"))
        elif (m := re.match(r"(?i)\s*USER\s+(\S+)", linha)) and etapas:
            etapas[-1]["usuario"] = m.group(1)
    if etapas and not any(re.match(r"(?i)\s*(?:ENTRYPOINT|CMD)\b", x) for x in texto.splitlines()):
        return achados  # imagem de build ou ferramenta
    if etapas:
        final, usuario, imagem = etapas[-1], etapas[-1]["usuario"], etapas[-1]["imagem"]
        vistos = set()
        while usuario is None and imagem.lower() not in vistos:  # etapa que herda de outra do mesmo arquivo
            vistos.add(imagem.lower())
            anterior = next((e for e in etapas if e["nome"] and e["nome"] == imagem.lower()), None)
            if anterior is None:
                break
            usuario, imagem = anterior["usuario"], anterior["imagem"]
        if (usuario is None and not RE_IMAGEM_SEM_ROOT.search(imagem)) or (usuario or "").split(":")[0].lower() in ("root", "0"):
            achados.append(Achado("container-fragil", caminho, final["linha"], f"FROM {final['imagem']}",
                                  "O contêiner final roda como root: falta `USER` (nas imagens .NET 8+, `USER $APP_UID`)."))
    return achados


# ---------------------------------------------------------------- nuvem: Terraform, CloudFormation e política IAM
PORTAS_SENSIVEIS = {21: "FTP", 22: "SSH", 23: "Telnet", 445: "SMB", 1433: "SQL Server", 1521: "Oracle", 2375: "Docker", 2379: "etcd", 3306: "MySQL", 3389: "RDP",
                    5432: "PostgreSQL", 5601: "Kibana", 5672: "RabbitMQ", 6379: "Redis", 6443: "Kubernetes", 8500: "Consul", 9092: "Kafka", 9200: "Elasticsearch",
                    10250: "kubelet", 11211: "Memcached", 15672: "RabbitMQ (painel)", 27017: "MongoDB"}
RE_MUNDO = re.compile(r"0\.0\.0\.0/0|::/0")


def _fim_do_bloco(texto: str, abre: int) -> int:
    """Posição do `}` que fecha o `{` em `abre`, sem contar os que estão entre aspas."""
    nivel, i, aspas = 0, abre, False
    while i < len(texto):
        c = texto[i]
        if c == '"' and texto[i - 1] != "\\":
            aspas = not aspas
        elif not aspas and c == "{":
            nivel += 1
        elif not aspas and c == "}":
            nivel -= 1
            if nivel == 0:
                return i
        elif c == "\n":
            aspas = False
        i += 1
    return len(texto)


def _bloco_ao_redor(texto: str, posicao: int) -> str:
    """O `{…}` mais interno que contém a posição (JSON e HCL)."""
    nivel, i = 0, posicao
    while i > 0:
        i -= 1
        if texto[i] == "}":
            nivel += 1
        elif texto[i] == "{":
            if nivel == 0:
                return texto[i:_fim_do_bloco(texto, i) + 1]
            nivel -= 1
    return texto


def _item_de_yaml(texto: str, posicao: int) -> str:
    """O item de lista ou mapa do YAML em volta da posição: linhas com recuo igual ou maior que o do pai."""
    linhas, alvo = texto.splitlines(), _linha(texto, posicao) - 1
    recuo = lambda s: len(s) - len(s.lstrip(" -"))
    base, inicio = recuo(linhas[alvo]), alvo
    while inicio > 0 and (not linhas[inicio].strip() or recuo(linhas[inicio]) >= base) and not (linhas[inicio].lstrip().startswith("- ") and recuo(linhas[inicio]) <= base):
        inicio -= 1
    fim = alvo + 1
    while fim < len(linhas) and (not linhas[fim].strip() or (recuo(linhas[fim]) >= base and not (linhas[fim].lstrip().startswith("- ") and recuo(linhas[fim]) <= base))):
        fim += 1
    return "\n".join(linhas[inicio:fim])


def _porta_aberta(caminho: str, linha: int, trecho: str, de: str, ate: str, protocolo: str) -> Achado | None:
    if protocolo.strip("\"' ").lower() in ("-1", "all") or (de in ("0", "-1") and ate in ("65535", "-1", "0")):
        return Achado("nuvem-aberta", caminho, linha, trecho, "Todas as portas abertas para a internet.", gravidade="critica")
    if not (de.isdigit() and ate.isdigit()):
        return Achado("nuvem-aberta", caminho, linha, trecho, "Entrada aberta para a internet; confira a porta.", CANDIDATO, "media")
    inicio, fim = int(de), int(ate)
    sensiveis = [f"{p} ({n})" for p, n in PORTAS_SENSIVEIS.items() if inicio <= p <= fim]
    if sensiveis:
        return Achado("nuvem-aberta", caminho, linha, trecho, f"Aberto para a internet: {', '.join(sensiveis[:5])}.", gravidade="critica")
    if inicio == fim and inicio in (80, 443):
        return None
    return Achado("nuvem-aberta", caminho, linha, trecho, f"Portas {inicio} a {fim} abertas para a internet." if inicio != fim else f"Porta {inicio} aberta para a internet.",
                  CANDIDATO, "media")


def _valor(corpo: str, nome: str) -> str:
    achado = re.search(rf"(?m)^\s*[\"']?{nome}[\"']?\s*[=:]\s*[\"']?([^\"'\n,#]+)", corpo)
    return achado.group(1).strip() if achado else ""


def _terraform(caminho: str, texto: str) -> list[Achado]:
    achados = []
    blocos = []
    for m in re.finditer(r'(?m)^\s*resource\s+"([^"]+)"\s+"([^"]+)"\s*\{', texto):
        blocos.append((m.group(1), m.group(2), _linha(texto, m.start(1)), m.end() - 1, texto[m.end():_fim_do_bloco(texto, m.end() - 1)]))

    def novo(linha, trecho, detalhe, gravidade="", certeza=PROVADO, regra="nuvem-aberta"):
        achados.append(Achado(regra, caminho, linha, trecho, detalhe, certeza, gravidade))

    protegidos = {alvo for tipo, _, _, _, corpo in blocos if tipo == "aws_s3_bucket_public_access_block" and "false" not in corpo
                  for alvo in re.findall(r"aws_s3_bucket\.(\w+)", corpo)}
    for tipo, nome, linha, abre, corpo in blocos:
        rotulo, da_linha = f"{tipo}.{nome}", lambda pos: _linha(texto, abre + 1 + pos)
        if tipo in ("aws_security_group", "aws_default_security_group"):
            for m in re.finditer(r"\bingress\s*(?:=\s*\[?\s*)?\{", corpo):
                entrada = corpo[m.end():_fim_do_bloco(corpo, m.end() - 1)]
                if RE_MUNDO.search(entrada) and (a := _porta_aberta(caminho, da_linha(m.start()), rotulo, _valor(entrada, "from_port"), _valor(entrada, "to_port"), _valor(entrada, "protocol"))):
                    achados.append(a)
        elif tipo in ("aws_security_group_rule", "aws_vpc_security_group_ingress_rule") and RE_MUNDO.search(corpo) and _valor(corpo, "type") != "egress":
            if a := _porta_aberta(caminho, linha, rotulo, _valor(corpo, "from_port"), _valor(corpo, "to_port"), _valor(corpo, "protocol") or _valor(corpo, "ip_protocol")):
                achados.append(a)
        elif tipo in ("aws_s3_bucket", "aws_s3_bucket_acl"):
            if m := re.search(r"\bacl\s*=\s*\"(public-read(?:-write)?|authenticated-read|website)\"", corpo):
                novo(da_linha(m.start()), f"{rotulo}: {m.group(0)}", "Bucket público" + (" com gravação." if "write" in m.group(1) else "."), "critica")
            elif tipo == "aws_s3_bucket" and nome not in protegidos:
                novo(linha, rotulo, "Bucket sem `aws_s3_bucket_public_access_block` neste arquivo.", "baixa", CANDIDATO)
        elif tipo == "aws_s3_bucket_public_access_block" and (m := re.search(r"\b(?:block|ignore|restrict)_public_\w+\s*=\s*false", corpo)):
            novo(da_linha(m.start()), f"{rotulo}: {m.group(0)}", "Bloqueio de acesso público desligado.", "alta")
        elif tipo in ("aws_db_instance", "aws_rds_cluster", "aws_rds_cluster_instance", "aws_redshift_cluster", "aws_dms_replication_instance", "aws_docdb_cluster", "aws_neptune_cluster"):
            if m := re.search(r"\bpublicly_accessible\s*=\s*true", corpo):
                novo(da_linha(m.start()), rotulo, "Banco acessível pela internet.", "critica")
            if re.search(r"\b(?:storage_)?encrypted\s*=\s*false", corpo) or (tipo in ("aws_db_instance", "aws_rds_cluster") and "storage_encrypted" not in corpo and "replicate_source_db" not in corpo):
                novo(linha, rotulo, "Banco sem cifra no disco.", "media", CANDIDATO, "cripto-fraca")
        elif tipo in ("aws_instance", "aws_launch_template", "aws_launch_configuration"):
            if not re.search(r"\bhttp_tokens\s*=\s*\"required\"|http_endpoint\s*=\s*\"disabled\"", corpo):
                novo(linha, rotulo, "IMDSv1 aceito (falta exigir IMDSv2, `http_tokens` em required): um SSRF lê a credencial da máquina.", "alta", CANDIDATO)
        elif tipo == "aws_lambda_function_url" and re.search(r"authorization_type\s*=\s*\"NONE\"", corpo):
            novo(linha, rotulo, "URL de Lambda sem autenticação.", "alta")
        elif tipo == "aws_api_gateway_method" and re.search(r"\bauthorization\s*=\s*\"NONE\"", corpo) and _valor(corpo, "http_method") != "OPTIONS" and \
                not re.search(r"api_key_required\s*=\s*true", corpo):
            novo(linha, rotulo, "Rota do API Gateway sem autorizador.", "alta", CANDIDATO)
        elif tipo == "aws_apigatewayv2_route" and not re.search(r"authorization_type\s*=\s*\"(?:JWT|AWS_IAM|CUSTOM)\"", corpo):
            novo(linha, rotulo, "Rota do API Gateway sem autorizador.", "alta", CANDIDATO)
        elif tipo == "aws_eks_cluster" and not re.search(r"endpoint_public_access\s*=\s*false", corpo) and (RE_MUNDO.search(corpo) or "public_access_cidrs" not in corpo):
            novo(linha, rotulo, "API do Kubernetes aberta para a internet.", "alta", CANDIDATO)
        elif tipo in ("aws_elasticache_replication_group", "aws_elasticache_cluster") and not re.search(r"transit_encryption_enabled\s*=\s*true", corpo):
            novo(linha, rotulo, "Redis sem TLS.", "media", CANDIDATO, "trafego-sem-cifra")
        elif tipo == "aws_msk_cluster" and re.search(r"client_broker\s*=\s*\"(?:PLAINTEXT|TLS_PLAINTEXT)\"", corpo):
            novo(linha, rotulo, "Kafka aceita conexão sem TLS.", "media", PROVADO, "trafego-sem-cifra")
        elif tipo in ("aws_lb_listener", "aws_alb_listener") and re.search(r"\bprotocol\s*=\s*\"HTTP\"", corpo) and "redirect" not in corpo:
            novo(linha, rotulo, "Balanceador atende em http sem redirecionar.", "media", CANDIDATO, "trafego-sem-cifra")
        elif tipo == "aws_iam_access_key":
            novo(linha, rotulo, "Chave de acesso de usuário criada pelo Terraform: fica no arquivo de estado.", "media", CANDIDATO)
        elif re.search(r"iam_(?:role|user|group)_policy_attachment", tipo) and re.search(r"AdministratorAccess|PowerUserAccess", corpo):
            novo(linha, rotulo, "Papel com acesso de administrador.", "alta")
        if m := re.search(r"minimum_protocol_version\s*=\s*\"(?:SSLv3|TLSv1(?:_2016|\.1_2016)?)\"|ssl_policy\s*=\s*\"ELBSecurityPolicy-(?:2015|2016|TLS-1-[01])", corpo):
            novo(da_linha(m.start()), f"{rotulo}: {m.group(0)}", "Aceita TLS antigo.", "", PROVADO, "tls-antigo")
        if m := re.search(r"viewer_protocol_policy\s*=\s*\"allow-all\"", corpo):
            novo(da_linha(m.start()), f"{rotulo}: {m.group(0)}", "CloudFront entrega em http.", "", PROVADO, "trafego-sem-cifra")
    return achados


RE_ACAO_TOTAL = re.compile(r"[\"']?\bactions?[\"']?\s*[:=]\s*\[?\s*[\"']?(\*|(?:iam|sts|kms|secretsmanager|ssm|s3|ec2|lambda|dynamodb|sqs|sns|rds|logs):\*)[\"']?", re.I)
RE_PRINCIPAL_TOTAL = re.compile(r"[\"']?Principal[\"']?\s*[:=]\s*(?:[\"']\*[\"']|\*\s*$|\{\s*[\"']?(?:AWS|Service)[\"']?\s*[:=]\s*\[?\s*[\"']\*[\"'])|^\s*identifiers\s*=\s*\[\s*\"\*\"\s*\]", re.I | re.M)


def _politicas(caminho: str, texto: str) -> list[Achado]:
    """Política IAM ou de recurso, em JSON, HCL ou YAML, no arquivo que for."""
    achados, yaml = [], bool(_YAML.search(caminho))
    bloco_de = (lambda p: _item_de_yaml(texto, p)) if yaml else (lambda p: _bloco_ao_redor(texto, p))
    vistos = set()
    for m in RE_ACAO_TOTAL.finditer(texto):
        bloco = bloco_de(m.start(1))
        if re.search(r"(?i)effect[\"']?\s*[:=]\s*[\"']?deny", bloco) or not re.search(r"(?i)[\"']?\bresources?[\"']?\s*[:=]\s*\[?\s*(?:-\s*)?[\"']?\*[\"']?", bloco):
            continue
        acao, linha = m.group(1), _linha(texto, m.start(1))
        if (linha, acao) not in vistos and not re.search(r"(?i)\bprincipal", bloco):
            vistos.add((linha, acao))
            total = acao == "*"
            achados.append(Achado("nuvem-aberta", caminho, linha, m.group(0), "Política que permite tudo em tudo: qualquer falha na aplicação vira a conta inteira." if total else
                                  f"`{acao}` em qualquer recurso.", gravidade="alta" if total or acao.split(":")[0].lower() in ("iam", "sts", "kms", "secretsmanager") else "media"))
    for m in RE_PRINCIPAL_TOTAL.finditer(texto):
        bloco = bloco_de(m.start())
        externo = _bloco_ao_redor(texto, texto.rfind("{", 0, m.start())) if not yaml and re.search(r"identifiers", m.group(0)) else bloco
        if re.search(r"(?i)effect[\"']?\s*[:=]\s*[\"']?deny", externo) or re.search(r"(?i)\bcondition\b", externo):
            continue
        assume = re.search(r"(?i)sts:AssumeRole\b", externo)
        achados.append(Achado("nuvem-aberta", caminho, _linha(texto, m.start()), m.group(0),
                              "Qualquer conta da AWS assume este papel." if assume else "Política com `Principal: *` e sem condição: qualquer um usa o recurso.",
                              gravidade="critica" if assume else "alta", certeza=PROVADO if assume else CANDIDATO))
    return achados


RE_LOGIN_SOCIAL = re.compile(r"(?i)cognito|accounts\.google\.com|graph\.facebook\.com|www\.amazon\.com|appleid")


def _confianca_oidc(caminho: str, texto: str) -> list[Achado]:
    """Papel da AWS que o pipeline assume com o token do GitHub (ou de outro emissor): quem o assume é o que o `sub` deixa."""
    achados, yaml = [], bool(_YAML.search(caminho))
    for m in re.finditer(r"(?i)sts:AssumeRoleWithWebIdentity", texto):
        bloco = _item_de_yaml(texto, m.start()) if yaml else _bloco_ao_redor(texto, m.start())
        if not re.search(r"(?i)federated", bloco) or RE_LOGIN_SOCIAL.search(bloco) or re.search(r"(?i)effect[\"']?\s*[:=]\s*[\"']?deny", bloco):
            continue
        do_github = "githubusercontent" in texto
        repos = re.findall(r"\brepo:([^\"'\s,\]]+)", bloco)
        if not re.search(r":sub\b", bloco):
            novo = ("Falta a condição no `sub`: " + ("qualquer repositório do GitHub assume este papel." if do_github else "qualquer identidade desse emissor assume este papel."), "critica" if do_github else "alta", PROVADO)
        elif solto := next((r for r in repos if re.match(r"\*|[^/]*\*[^/]*/|[^/]+/\*", r)), None):
            novo = (f"`repo:{solto}`: " + ("qualquer repositório do GitHub assume este papel." if solto.startswith("*") else "qualquer repositório da organização, de qualquer branch, assume este papel."),
                    "critica" if solto.startswith("*") else "media", PROVADO if solto.startswith("*") else CANDIDATO)
        elif solto := next((r for r in repos if r.endswith(":*")), None):
            novo = (f"`repo:{solto}`: qualquer branch, tag ou PR do repositório assume este papel. Prenda ao `main` (`:ref:refs/heads/main`) ou ao ambiente (`:environment:producao`).", "baixa", CANDIDATO)
        else:
            continue
        achados.append(Achado("nuvem-aberta", caminho, _linha(texto, m.start()), m.group(0), novo[0], novo[2], novo[1]))
    return achados


def _cloudformation(caminho: str, texto: str) -> list[Achado]:
    achados, yaml = [], bool(_YAML.search(caminho))
    for m in re.finditer(r"[\"']?\bCidrIp(?:v6)?[\"']?\s*:\s*[\"']?(?:0\.0\.0\.0/0|::/0)", texto):
        bloco = _item_de_yaml(texto, m.start()) if yaml else _bloco_ao_redor(texto, m.start())
        antes = texto[max(0, m.start() - 1200):m.start()]
        if antes.rfind("SecurityGroupEgress") > antes.rfind("SecurityGroupIngress"):
            continue
        if a := _porta_aberta(caminho, _linha(texto, m.start()), m.group(0), _valor(bloco, "FromPort"), _valor(bloco, "ToPort"), _valor(bloco, "IpProtocol")):
            achados.append(a)
    if re.search(r"(?im)^(?:service|provider)\s*:", texto) and re.search(r"(?im)^functions\s*:", texto):  # Serverless Framework
        for m in re.finditer(r"(?m)^(\s*)-\s*(?:http|httpApi)\s*:(.*)$", texto):
            bloco = _item_de_yaml(texto, m.start(2))
            if "authorizer" not in bloco and not re.search(r"private:\s*true", bloco):
                achados.append(Achado("nuvem-aberta", caminho, _linha(texto, m.start(1)), m.group(0), "Rota do API Gateway sem autorizador.", CANDIDATO, "alta"))
    return achados


def _segredo_do_kubernetes(caminho: str, texto: str) -> list[Achado]:
    achados = []
    for documento in re.finditer(r"(?ms)^kind:\s*Secret\s*$.*?(?=^---|\Z)", texto):
        for m in re.finditer(r"(?m)^\s{2,}([\w.-]+):\s*[\"']?([A-Za-z0-9+/]{8,}={0,2})[\"']?\s*$", documento.group(0)):
            if m.group(1) in ("name", "namespace", "type", "app"):
                continue
            try:
                valor = base64.b64decode(m.group(2), validate=True).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                continue
            if valor.isprintable() and not e_marcador(valor):
                achados.append(Achado("segredo-no-codigo", caminho, _linha(texto, documento.start() + m.start(1)), f"{m.group(1)} = \"{mascarar(valor)}\"",
                                      "Secret do Kubernetes no repositório: base64 não é cifra.", gravidade=_ajustar(caminho, "critica", PROVADO)[0]))
    return achados


# ---------------------------------------------------------------- pipeline
RE_TEXTO_DE_FORA = re.compile(
    r"\$\{\{[^}]*\bgithub\.(?:head_ref|event\.(?:issue\.(?:title|body)|pull_request\.(?:title|body|head\.(?:ref|label))|comment\.body|review\.body|review_comment\.body|"
    r"discussion\.(?:title|body)|head_commit\.(?:message|author\.(?:name|email))|commits\b|workflow_run\.(?:head_branch|display_title)))[^}]*\}\}")
RE_MACRO_DO_AZURE = re.compile(r"\$\((?:Build\.SourceBranch(?:Name)?|Build\.SourceVersionMessage|System\.PullRequest\.SourceBranch|Build\.RequestedFor)\)")


def _blocos_de_script(texto: str):
    """(linha, texto) de cada `run:`/`script:` do YAML, em uma linha ou em bloco `|`."""
    linhas, i = texto.splitlines(), 0
    while i < len(linhas):
        m = re.match(r"^(\s*(?:-\s*)?)(?:run|script|bash|pwsh|powershell|inlineScript)\s*:\s*(.*)$", linhas[i])
        i += 1
        if not m:
            continue
        inicio, corpo, recuo = i, [m.group(2)], len(m.group(1).replace("-", " "))
        while i < len(linhas) and (not linhas[i].strip() or len(linhas[i]) - len(linhas[i].lstrip()) > recuo):
            corpo.append(linhas[i])
            i += 1
        yield inicio, corpo


RE_INSTALA_SEM_TRAVA = re.compile(r"(?<![\w-])npm\s+(?:install|i)(?:\s+--?[\w-]+(?:=\S+)?)*\s*(?=$|&&|;|\||\\)")


def _instala_sem_trava(caminho: str, numeradas) -> list[Achado]:
    """`npm install` sem pacote, no pipeline ou na imagem: reescreve a trava em vez de obedecer a ela."""
    for n, linha in numeradas:
        if (m := RE_INSTALA_SEM_TRAVA.search(linha)) and not re.search(r"(?:^|\s)(?:-g|--global|--package-lock-only)\b|^\s*#", linha):
            return [Achado("sem-arquivo-de-trava", caminho, n, m.group(0), "`npm install` pode trocar as versões da trava: use `npm ci`.")]
    return []


def _pipeline(caminho: str, texto: str) -> list[Achado]:
    achados = _instala_sem_trava(caminho, [(inicio + n, linha) for inicio, corpo in _blocos_de_script(texto) for n, linha in enumerate(corpo)])
    github = ".github/" in caminho
    for inicio, corpo in _blocos_de_script(texto):
        for n, linha in enumerate(corpo):
            if m := RE_TEXTO_DE_FORA.search(linha) if github else RE_MACRO_DO_AZURE.search(linha):
                achados.append(Achado("pipeline-injetavel", caminho, inicio + n, linha, f"`{m.group(0)}` é colado no script antes de rodar."))
    if github:
        alvo = re.search(r"(?m)^\s*(?:pull_request_target|workflow_run)\b", texto)
        if alvo and (m := re.search(r"ref:\s*\$\{\{\s*(?:github\.event\.(?:pull_request\.head\.(?:sha|ref)|workflow_run\.head_(?:sha|branch))|github\.head_ref)[^}]*\}\}", texto)):
            achados.append(Achado("pipeline-injetavel", caminho, _linha(texto, m.start()), m.group(0), "`pull_request_target` com o código do fork: ele roda com os segredos do repositório.",
                                  gravidade="critica"))
        if m := re.search(r"(?m)^\s*permissions:\s*write-all", texto):
            achados.append(Achado("pipeline-injetavel", caminho, _linha(texto, m.start()) + 1 * m.group(0).startswith("\n"), m.group(0).strip(), "O pipeline pode escrever em tudo.", CANDIDATO, "media"))
        soltas = [(m.group(1), _linha(texto, m.start(1))) for m in re.finditer(r"(?m)^\s*(?:-\s*)?uses:\s*[\"']?([\w.-]+/[\w./-]+@[\w./-]+)", texto)
                  if not re.search(r"@[0-9a-f]{40}$", m.group(1)) and not m.group(1).startswith(("actions/", "github/"))]
        if m := re.search(r"(?m)^\s*aws-access-key-id:\s*\$\{\{\s*secrets\.[^}]*\}\}", texto):
            achados.append(Achado("nuvem-aberta", caminho, _linha(texto, texto.find("aws-access-key-id", m.start())), m.group(0).strip(), "Chave fixa da AWS no pipeline: quem a leva entra na conta até "
                                  "alguém revogar. Troque por OIDC (`role-to-assume`), com o `sub` preso ao repositório e ao ambiente.", CANDIDATO, "baixa"))
        if soltas:
            achados.append(Achado("acao-sem-versao-fixa", caminho, soltas[0][1], ", ".join(sorted({s for s, _ in soltas}))[:170],
                                  f"{len(soltas)} ação(ões) de terceiro presa(s) a tag ou branch, que muda(m) sem aviso."))
    return achados


def _jenkins(caminho: str, texto: str) -> list[Achado]:
    return [Achado("pipeline-injetavel", caminho, _linha(texto, m.start()), m.group(0), "O Groovy cola o valor no comando antes do shell; use aspas simples e variável de ambiente.", CANDIDATO)
            for m in re.finditer(r"\b(?:sh|bat|powershell)\s*\(?\s*\"(?:\"\")?[^\"\n]*\$\{?(?:params\.\w+|env\.(?:CHANGE_\w+|BRANCH_NAME|GIT_BRANCH|gitlab\w+))[^\"\n]*\"", texto)]


# ---------------------------------------------------------------- nginx e nuget
def _nginx(caminho: str, texto: str) -> list[Achado]:
    achados = []
    for m in re.finditer(r"location\s+(?!~|=|\^~)(/[^\s{]*[^/\s{])\s*\{([^{}]*)\}", texto):
        if alias := re.search(r"\balias\s+([^;]*/)\s*;", m.group(2)):
            achados.append(Achado("caminho-de-entrada", caminho, _linha(texto, m.start()), f"location {m.group(1)} {{ alias {alias.group(1)}; }}",
                                  f"`{m.group(1)}../` sai da pasta: a rota não termina em `/` e o alias termina."))
    return achados


def _nuget(caminho: str, texto: str) -> list[Achado]:
    fontes = re.findall(r"<add\s+key=\"([^\"]+)\"\s+value=\"(https?://[^\"]+)\"", texto)
    privadas = [n for n, u in fontes if "nuget.org" not in u]
    if privadas and (len(fontes) > len(privadas) or "<clear" not in texto) and "packageSourceMapping" not in texto:
        return [Achado("origem-de-pacote-insegura", caminho, _linha(texto, texto.find("packageSources")), "packageSources: " + ", ".join(n for n, _ in fontes),
                       "Fonte privada e nuget.org misturadas sem `packageSourceMapping`: o build aceita o pacote do invasor com o nome do seu.", PROVADO)]
    return []


# ---------------------------------------------------------------- entrada
def interessa(caminho: str) -> bool:
    return not RE_NAO_LER.search(caminho)


def analisar(caminho: str, texto: str) -> list[Achado]:
    """Todos os achados de configuração de um arquivo de texto (qualquer extensão que `interessa`)."""
    if len(texto) > LIMITE_DE_TEXTO or "\0" in texto[:2000]:
        return []
    achados = segredos(caminho, texto) + _por_linha(caminho, texto) + _certificado_na_borda(caminho, texto)
    baixo = caminho.lower()
    if _DOCKERFILE.search(caminho):
        achados += _dockerfile(caminho, texto) + _instala_sem_trava(caminho, enumerate(texto.splitlines(), 1))
    if baixo.endswith(".tf"):
        achados += _terraform(caminho, texto)
    if baixo.endswith((".tf", ".json", ".yml", ".yaml", ".template")):
        if RE_ACAO_TOTAL.search(texto) or RE_PRINCIPAL_TOTAL.search(texto):
            achados += _politicas(caminho, texto)
        achados += _confianca_oidc(caminho, texto)
    if baixo.endswith((".yml", ".yaml", ".json", ".template")):
        achados += _cloudformation(caminho, texto) + _segredo_do_kubernetes(caminho, texto)
    if baixo.endswith((".yml", ".yaml")) and (re.search(r"(?i)\.github/(?:workflows|actions)/|azure-pipelines|pipelines?/|\.gitlab-ci|bitbucket-pipelines", caminho)):
        achados += _pipeline(caminho, texto)
    if "jenkinsfile" in baixo:
        achados += _jenkins(caminho, texto)
    if _APPSETTINGS.search(caminho) or _XML_DE_CONFIG.search(caminho):
        achados += _sessao_na_config(caminho, texto)
    if _NGINX.search(caminho):
        achados += _nginx(caminho, texto)
    if _NUGET.search(caminho):
        achados += _nuget(caminho, texto)
    vistos, unicos = set(), []
    for a in achados:
        if (a.regra, a.linha, a.detalhe) not in vistos:
            vistos.add((a.regra, a.linha, a.detalhe))
            unicos.append(a)
    return unicos


def chave_sem_corpo(linha: str) -> bool:
    """`-----BEGIN PRIVATE KEY-----` sozinho na linha: o conteúdo está na próxima."""
    achado = re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----", linha)
    return bool(achado) and len(_corpo_da_chave(linha[achado.end():])) < 20


def segredos_de_linha(texto: str, caminho: str = "") -> list[tuple[str, str, str, str]]:
    """[(o que é, valor mascarado, gravidade, marca)] para o histórico do git: formatos que não deixam dúvida e, em arquivo
    de configuração, a chave com nome de segredo."""
    achados = []

    def novo(nome: str, valor: str, gravidade: str):
        achados.append((nome, mascarar(valor), gravidade, marcar(valor)))

    for ancoras, padrao, nome, gravidade in CREDENCIAIS:
        for m in padrao.finditer(texto) if any(a in texto for a in ancoras) else ():
            valor = m.group(1) if padrao.groups else m.group(0)
            if "EXAMPLE" not in valor and gravidade in ("critica", "alta") and not re.fullmatch(r"(.)\1+", valor[-8:]):
                novo(nome, valor, gravidade)
    if (m := RE_CHAVE_PRIVADA.search(texto)) and "ENCRYPTED" not in m.group(1):
        achados.append(("Chave privada", "-----BEGIN PRIVATE KEY", "critica", marcar(_corpo_da_chave(texto[m.end():]))))
    m, host = RE_SENHA_NA_CONEXAO.search(texto) if RE_CONEXAO.search(texto) else None, RE_HOST_NA_CONEXAO.search(texto)
    senha = next((g for g in m.groups() if g), "").strip() if m else ""
    if senha and not e_marcador(senha) and senha.lower() not in SENHAS_PADRAO and host and not RE_HOST_LOCAL.match(host.group(1).strip()) and not e_marcador(host.group(1)):
        novo("Senha de banco na conexão", senha, "critica")
    for m in RE_URL_COM_SENHA.finditer(texto):
        if not e_marcador(m.group(3)) and m.group(3).lower() not in SENHAS_PADRAO and not RE_HOST_LOCAL.match(m.group(4)) and not m.group(4).endswith(("example.com", "example.org")):
            novo(f"Senha na URL ({m.group(1)})", m.group(3), "critica")
    if not achados and (_APPSETTINGS.search(caminho) or _XML_DE_CONFIG.search(caminho)) and not de_ambiente_local(caminho):
        for m in [*RE_DECLARA.finditer(texto), *RE_DECLARA_SOLTA.finditer(texto)]:
            grupos = m.groupdict()
            chave = grupos.get("chave") or grupos.get("chave_xml") or grupos.get("chave_tag") or ""
            valor = (grupos.get("valor") or grupos.get("valor_xml") or grupos.get("valor_tag") or "").strip()
            if chave_secreta(chave) and tem_cara_de_segredo(valor) and not e_marcador(valor) and not RE_CONEXAO.search(valor) and valor.lower() not in SENHAS_PADRAO:
                novo(f"Valor de `{chave}`", valor, "critica")
                break
    return achados


assert RE_TOKENS  # o mascaramento de `Achado` depende dele; se sair de lá, este arquivo tem de saber
