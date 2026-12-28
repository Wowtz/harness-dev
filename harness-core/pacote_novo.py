"""Pacote que o repositório ainda não usa: existe mesmo? desde quando? alguém usa? é o nome certo?

O modelo de IA inventa nome de pacote que parece certo, e há quem registre esses nomes à espera. E o pacote popular invadido
fica algumas horas no ar antes de alguém tirar. As duas coisas aparecem no registro público, em um pedido.

Fora o `--atualizar`, este é o único ponto do harness que usa a rede, e manda só o nome do pacote, como o gerenciador faria.
Pacote que o repositório já usa, ou que o nuget.config ou o .npmrc mapeiam para fonte privada, não é consultado.

O portão chama antes de instalar e de gravar o arquivo de pacotes; o validador, no que a mudança trouxe; e a pessoa ou o
agente, com `seguranca.py --pacote npm/<nome>`.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import shlex
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import base_seguranca as base

NOVO, RECENTE = timedelta(days=30), timedelta(hours=72)
POUCO_USO = {"npm": (500, "por semana"), "NuGet": (5_000, "no total")}
PRAZO, PRAZO_TOTAL, LIMITE_BYTES = 6, 12, 60 << 20  # segundos: o gancho do Claude Code é cortado aos 20
SITE = {"NuGet": "nuget.org", "npm": "registro do npm", "PyPI": "PyPI"}
DESLIGA = "HARNESS_SEM_REGISTRO"  # para a máquina sem saída: `1` pula a consulta, e a base local continua valendo
BOM, DUVIDA, RECUSA = "bom", "duvida", "recusa"


@dataclass
class Parecer:
    eco: str
    nome: str
    versao: str = ""
    nivel: str = BOM
    motivos: list[str] = field(default_factory=list)
    escolhida: str = ""  # a versão que o gerenciador traria para o que foi pedido
    fatos: str = ""      # o que o registro mostra: desde quando existe, a versão atual, quanto se usa

    def pesar(self, nivel: str, motivo: str) -> None:
        self.nivel = max(self.nivel, nivel, key=[BOM, DUVIDA, RECUSA].index)
        self.motivos.append(motivo)

    def __str__(self) -> str:
        return f"{self.eco}/{self.nome}{f'@{self.versao}' if self.versao else ''}: {'; '.join(self.motivos) or 'sem ressalva'}"


class SemRegistro(Exception):
    pass


# ---------------------------------------------------------------- registro público
def _pedir(url: str) -> dict | None:
    """O JSON do endereço, ou None quando ele não existe. A verificação de certificado nunca é desligada."""
    pedido = urllib.request.Request(url, headers={"User-Agent": base.AGENTE, "Accept": "application/json", "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(pedido, timeout=PRAZO, context=ssl.create_default_context()) as resposta:
            bruto = resposta.read(LIMITE_BYTES)
            return json.loads(gzip.decompress(bruto) if bruto[:2] == b"\x1f\x8b" else bruto)
    except urllib.error.HTTPError as erro:
        if erro.code == 404:
            return None
        raise SemRegistro(f"HTTP {erro.code}") from erro
    except (OSError, ValueError, EOFError) as erro:
        raise SemRegistro(str(getattr(erro, "reason", None) or erro)[:120]) from erro


def _quando(texto) -> datetime | None:
    """Data do registro; o NuGet guarda 1900 na versão que o autor tirou da lista."""
    try:
        data = datetime.fromisoformat(re.sub(r"(\.\d{1,6})\d*", r"\1", str(texto)).replace("Z", "+00:00"))
    except ValueError:
        return None
    return None if data.year < 1990 else data if data.tzinfo else data.replace(tzinfo=timezone.utc)


@dataclass
class Ficha:
    versoes: dict[str, datetime | None]     # versão → quando saiu
    atual: str = ""                         # a que o gerenciador pegaria sem versão pedida
    criado: datetime | None = None
    usos: int | None = None                 # na unidade de POUCO_USO; None quando o registro não conta
    abandonadas: dict[str, str] = field(default_factory=dict)   # versão → recado do autor
    com_script: set[str] = field(default_factory=set)
    retirado: bool = False


def _npm(nome: str, versao: str) -> Ficha | None:
    dados = _pedir(f"https://registry.npmjs.org/{urllib.parse.quote(nome, safe='@')}")
    if not dados or not dados.get("versions"):
        return None
    etiquetas = dados.get("dist-tags") or {}
    ficha = Ficha({v: _quando(dados.get("time", {}).get(v)) for v in dados["versions"]}, etiquetas.get(versao) or etiquetas.get("latest", ""), _quando(dados.get("time", {}).get("created")))
    ficha.abandonadas = {v: str(m["deprecated"]) for v, m in dados["versions"].items() if m.get("deprecated")}
    ficha.com_script = {v for v, m in dados["versions"].items() if m.get("hasInstallScript") or {"preinstall", "install", "postinstall"} & set(m.get("scripts") or {})}
    ficha.retirado = "security" in ficha.atual and "security holding package" in str(dados["versions"].get(ficha.atual, {}).get("description", ""))
    try:
        achados = (_pedir(f"https://registry.npmjs.org/-/v1/search?size=5&text={urllib.parse.quote(nome)}") or {}).get("objects") or []
        ficha.usos = next((o["downloads"]["weekly"] for o in achados if o.get("package", {}).get("name") == nome and o.get("downloads")), None)
    except SemRegistro:
        pass
    return ficha


def _nuget(nome: str, versao: str) -> Ficha | None:
    raiz = _pedir(f"https://api.nuget.org/v3/registration5-gz-semver2/{urllib.parse.quote(nome.lower())}/index.json")
    if not raiz or not raiz.get("items"):
        return None
    chave, paginas = (lambda v: base.chave_versao("NuGet", v)), raiz["items"]
    quer = {0, len(paginas) - 1} | {i for i, p in enumerate(paginas) if versao and chave(p["lower"]) <= chave(versao) <= chave(p["upper"])}
    entradas = [folha["catalogEntry"] for i in sorted(quer) for folha in (paginas[i].get("items") or (_pedir(paginas[i]["@id"]) or {}).get("items") or [])]
    ficha = Ficha({e["version"].split("+")[0]: _quando(e.get("published")) for e in entradas})
    na_lista = [e["version"].split("+")[0] for e in entradas if e.get("listed", True) and _quando(e.get("published"))]
    ficha.atual = max([v for v in na_lista if "-" not in v] or na_lista, key=chave, default="")
    ficha.criado = min((d for d in ficha.versoes.values() if d), default=None)
    ficha.abandonadas = {e["version"].split("+")[0]: str(e["deprecation"].get("message") or "o autor abandonou") for e in entradas if e.get("deprecation")}
    try:
        achados = (_pedir(f"https://azuresearch-usnc.nuget.org/query?prerelease=true&semVerLevel=2.0.0&take=1&q=packageid:{urllib.parse.quote(nome)}") or {}).get("data") or []
        ficha.usos = next((d["totalDownloads"] for d in achados if d.get("id", "").lower() == nome.lower()), None)
    except SemRegistro:
        pass
    return ficha


def _pypi(nome: str, versao: str) -> Ficha | None:
    dados = _pedir(f"https://pypi.org/pypi/{urllib.parse.quote(nome)}/json")
    if not dados or not any((dados.get("releases") or {}).values()):
        return None
    versoes = {v: min((q for a in arquivos if (q := _quando(a.get("upload_time_iso_8601")))), default=None) for v, arquivos in dados["releases"].items() if arquivos}
    return Ficha(versoes, dados.get("info", {}).get("version", ""), min((d for d in versoes.values() if d), default=None),
                 abandonadas={v: "o autor retirou" for v, arquivos in dados["releases"].items() if arquivos and all(a.get("yanked") for a in arquivos)})


REGISTROS = {"npm": _npm, "NuGet": _nuget, "PyPI": _pypi}


# ---------------------------------------------------------------- o que o repositório já diz
def _ja_usa(raiz: Path, eco: str, nome: str, versao: str, no_commit: bool) -> bool:
    """O nome está num arquivo de pacotes do repositório. Com versão pedida, ela também: subir de versão é mudança.
    `no_commit`: olha o último commit, e não a árvore, onde o pacote novo já aparece."""
    padrao, onde = {"NuGet": (rf'(Include|id|Update)="{re.escape(nome)}"', ("*.csproj", "*.vbproj", "*.fsproj", "*.props", "*.targets", "*packages.config")),
                    "npm": (rf'"{re.escape(nome)}"\s*:', ("*package.json",)),
                    "PyPI": (rf"^\s*[\"']?{re.escape(nome)}([^A-Za-z0-9_.-]|$)", ("*requirements*.txt", "*pyproject.toml"))}[eco]
    try:
        feito = subprocess.run(["git", "--no-pager", "-C", str(raiz), "grep", *([] if no_commit else ["--untracked"]), "-h", "-i", "-E", "-e", padrao, *(["HEAD"] if no_commit else []), "--", *onde],
                               capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    linhas = feito.stdout.decode("utf-8", "replace")
    return bool(linhas) and (not versao or versao in linhas)


def _privada(raiz: Path, eco: str, nome: str) -> tuple[str, bool]:
    """(fonte privada de onde este pacote vem, há fonte privada configurada?), pelo nuget.config e pelo .npmrc."""
    if eco == "npm":
        texto = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in (raiz / ".npmrc", Path.home() / ".npmrc") if p.is_file())
        escopo = nome.split("/")[0] if nome.startswith("@") else ""
        dono = re.search(rf"(?m)^\s*{re.escape(escopo)}:registry\s*=\s*(\S+)", texto) if escopo else None
        geral = re.search(r"(?m)^\s*registry\s*=\s*(\S+)", texto)
        return (dono.group(1) if dono and "registry.npmjs.org" not in dono.group(1) else "", bool(geral and "registry.npmjs.org" not in geral.group(1)))
    if eco != "NuGet":
        return "", bool(os.environ.get("PIP_INDEX_URL") or os.environ.get("PIP_EXTRA_INDEX_URL"))
    texto = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted(raiz.glob("[nN]u[gG]et.[cC]onfig")))
    enderecos = dict(re.findall(r'<add\s+key="([^"]+)"\s+value="([^"]+)"', texto))
    privadas = {k for k, v in enderecos.items() if v.startswith(("http", "\\\\")) and "nuget.org" not in v}
    melhor = ("", "")
    for fonte, corpo in re.findall(r'(?s)<packageSource\s+key="([^"]+)"\s*>(.*?)</packageSource>', texto):
        for molde in re.findall(r'<package\s+pattern="([^"]+)"', corpo):
            casa = nome.lower().startswith(molde[:-1].lower()) if molde.endswith("*") else nome.lower() == molde.lower()
            if casa and len(molde) >= len(melhor[1]):
                melhor = (fonte, molde)
    return melhor[0] if melhor[0] in privadas else "", bool(privadas)


# ---------------------------------------------------------------- nome parecido com outro
def _quase_igual(a: str, b: str) -> bool:
    """Uma letra a mais, a menos, trocada ou fora de ordem; ou só a pontuação diferente."""
    if a == b:
        return False
    if re.sub(r"[-_.]", "", a) == re.sub(r"[-_.]", "", b):
        return True
    if abs(len(a) - len(b)) > 1 or min(len(a), len(b)) < 4:
        return False
    i = next((n for n, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a[i + 1:] == b[i + 1:] or a[i + 1:] == b[i:] or a[i:] == b[i + 1:] or (a[i + 2:] == b[i + 2:] and a[i:i + 2] == b[i:i + 2][::-1])


def _parecido(con, eco: str, nome: str) -> str:
    """Pacote conhecido (tem falha publicada, logo tem uso) com nome quase igual."""
    alvo = base.nome_pacote(eco, nome)
    return next((linha[0] for linha in con.execute("SELECT DISTINCT pacote FROM afetado WHERE eco = ? AND length(pacote) BETWEEN ? AND ?", (eco, len(alvo) - 2, len(alvo) + 2))
                 if _quase_igual(alvo, linha[0])), "")


# ---------------------------------------------------------------- parecer
def _ha(intervalo: timedelta) -> str:
    horas = intervalo.total_seconds() / 3600
    return f"há {max(horas, 1):.0f} hora(s)" if horas < 48 else f"há {horas / 24:.0f} dias"


def _fatos(eco: str, ficha: Ficha) -> str:
    saiu = ficha.versoes.get(ficha.atual)
    usos = f"{ficha.usos:,} downloads {POUCO_USO[eco][1]}".replace(",", ".") if ficha.usos is not None and eco in POUCO_USO else ""
    return ", ".join(x for x in (f"existe desde {ficha.criado:%d/%m/%Y}" if ficha.criado else "", f"a versão atual é a {ficha.atual}" + (f", de {saiu:%d/%m/%Y}" if saiu else "") if ficha.atual else "", usos) if x)


def _tem_falha(eco: str, nome: str, versao: str) -> bool:
    if not base.arquivo_base().is_file():
        return False
    with closing(base.abrir()) as con:
        return bool(base.vulnerabilidades(con, eco, nome, versao))


def _escolhida(eco: str, pedida: str, ficha: Ficha) -> tuple[str, bool]:
    """(a versão que o gerenciador traria, foi pedida exata?). Para `^4.0.0` é a mais nova que cabe; vazia, nenhuma atende."""
    m = re.fullmatch(r"(\^|~=|~|=*)\s*v?(\d+(?:\.\d+)*)(\.[xX*])?([-+][\w.+-]+|[a-z]+\d*)?", pedida.strip())
    if not m:
        return ficha.atual, False  # `latest`, `>=2 <4`, nada pedido
    sinal, numeros, chave = m.group(1), m.group(2).split("."), lambda v: base.chave_versao(eco, v)
    if not sinal.strip("=") and not m.group(3) and (eco != "npm" or len(numeros) > 2):
        return next((v for v in ficha.versoes if chave(v) == chave(pedida.strip().lstrip("="))), ""), True
    n = {"^": next((i for i, x in enumerate(numeros) if x != "0"), len(numeros) - 1) + 1, "~": min(2, len(numeros)), "~=": max(1, len(numeros) - 1)}.get(sinal, len(numeros))
    cabem = [v for v in ficha.versoes if v.split(".")[:n] == numeros[:n] and (m.group(4) or re.fullmatch(r"[\d.]+", v))]
    return ficha.atual if ficha.atual in cabem else max(cabem, key=chave, default=ficha.atual if eco == "NuGet" else ""), False


def _pela_ficha(p: Parecer, ficha: Ficha, agora: datetime) -> bool:
    """Junta ao parecer o que o registro mostra. Devolve se o pacote é pouco conhecido."""
    site = SITE[p.eco]
    if ficha.retirado:
        p.pesar(RECUSA, "a segurança do npm tirou o pacote do ar e pôs um vazio no lugar")
        return False
    p.fatos, (versao, exata) = _fatos(p.eco, ficha), _escolhida(p.eco, p.versao, ficha)
    p.escolhida = versao
    if not versao:
        p.pesar(RECUSA, (f"a versão {p.versao} não existe" if exata else f"nenhuma versão atende a {p.versao}") + f" no {site}; a atual é a {ficha.atual or '?'}")
        return False
    if (saiu := ficha.versoes.get(versao)) and agora - saiu < RECENTE:
        antigas = [v for v, d in ficha.versoes.items() if d and agora - d >= RECENTE and re.fullmatch(r"[\d.]+", v)]
        madura = max(antigas, key=lambda v: base.chave_versao(p.eco, v), default="")
        corrige = bool(madura) and _tem_falha(p.eco, p.nome, madura) and not _tem_falha(p.eco, p.nome, versao)
        p.pesar(RECUSA if madura and not exata and not corrige else DUVIDA,
                f"a versão {versao} saiu {_ha(agora - saiu)}, e versão invadida costuma ser descoberta nos primeiros três dias" +
                (f"; ela corrige falha conhecida da {madura}" if corrige else f": peça a {madura} exata" if madura else ""))
    if versao in ficha.abandonadas:
        p.pesar(DUVIDA, f"o autor marcou a versão {versao} como abandonada: {ficha.abandonadas[versao][:120]}")
    novo = bool(ficha.criado) and agora - ficha.criado < NOVO
    minimo, unidade = POUCO_USO.get(p.eco, (0, ""))
    pouco = ficha.usos is not None and ficha.usos < minimo
    if novo:
        p.pesar(DUVIDA, f"o pacote foi criado {_ha(agora - ficha.criado)}")
    if pouco:
        p.pesar(DUVIDA, f"só {ficha.usos} download(s) {unidade}")
    if (novo or pouco) and versao in ficha.com_script:
        p.motivos.append("e roda um script ao instalar")
    return novo or pouco or (bool(ficha.criado) and agora - ficha.criado < 6 * NOVO) or (ficha.usos is None and len(ficha.versoes) < 5)


def _pela_base(p: Parecer, pouco_conhecido: bool) -> None:
    versao = p.escolhida or (p.versao if re.match(r"v?\d", p.versao) else "")
    with closing(base.abrir()) as con:
        falhas = base.vulnerabilidades(con, p.eco, p.nome, versao or "0")
        if falhas and falhas[0]["malicioso"]:
            p.pesar(RECUSA, "a base marca como malicioso: rouba credencial ou abre porta na máquina que instala")
        elif falhas and versao:
            corrige = base.maior_correcao(p.eco, falhas)
            perto = bool(corrige) and corrige.split(".")[0] == versao.lstrip("vV").split(".")[0]  # mesma versão maior: trocar não custa nada
            p.pesar(RECUSA if perto else DUVIDA, f"{len(falhas)} falha(s) conhecida(s) na {versao}" + (f": peça a {corrige}, que corrige" if corrige else ", sem versão que corrija"))
        if pouco_conhecido and (outro := _parecido(con, p.eco, p.nome)):
            p.pesar(DUVIDA, f"o nome é quase igual ao de `{outro}`, que é outro pacote")


def conferir(eco: str, nome: str, versao: str = "", raiz: Path | None = None, agora: datetime | None = None, contra: str = "arvore") -> Parecer:
    """`contra` diz o que já conta como usado: o que está na `arvore`, no último `commit` ou `nada`, quando alguém pergunta do pacote."""
    p, raiz, ficha = Parecer(eco, nome, versao), raiz or Path.cwd(), None
    if contra != "nada" and _ja_usa(raiz, eco, nome, versao, contra == "commit"):
        return p
    fonte, ha_privada = _privada(raiz, eco, nome)
    if fonte:
        p.motivos.append(f"vem da fonte privada `{fonte}`")
        return p
    pouco_conhecido = False
    if os.environ.get(DESLIGA) != "1":
        try:
            ficha = REGISTROS[eco](nome, versao)
            if ficha is None:
                p.pesar(DUVIDA if ha_privada else RECUSA, f"não existe no {SITE[eco]}" + (": só siga se for pacote interno" if ha_privada else ". Nome inventado é registrado por invasor: ache o certo na documentação do projeto"))
            else:
                pouco_conhecido = _pela_ficha(p, ficha, agora or datetime.now(timezone.utc))
        except (SemRegistro, KeyError, TypeError, AttributeError) as erro:
            p.pesar(DUVIDA, f"não consegui consultar o {SITE[eco]} ({erro}): confira o nome e a data na página do pacote")
    if p.nivel != RECUSA and base.arquivo_base().is_file():
        _pela_base(p, pouco_conhecido)
    return p


def conferir_todos(pacotes, raiz: Path | None = None, contra: str = "arvore") -> list[Parecer]:
    """Ao mesmo tempo e com prazo: quem não respondeu a tempo vira pergunta, e não espera."""
    pacotes, prontos, fim = list(dict.fromkeys(pacotes)), {}, time.monotonic() + PRAZO_TOTAL
    linhas = [threading.Thread(target=lambda x=x: prontos.update({x: conferir(*x, raiz=raiz, contra=contra)}), daemon=True) for x in pacotes]
    for linha in linhas:
        linha.start()
    for linha in linhas:
        linha.join(max(0.0, fim - time.monotonic()))
    return [prontos.get(x) or Parecer(*x, DUVIDA, [f"o {SITE[x[0]]} não respondeu a tempo: confira o nome e a data na página do pacote"]) for x in pacotes]


# ---------------------------------------------------------------- o comando que instala
_COM_VALOR = {
    "NuGet": {"-v", "--version", "-version", "-s", "--source", "-source", "-f", "--framework", "--package-directory", "--tool-path", "--tool-manifest", "--add-source", "--configfile", "-configfile",
              "-a", "--arch", "--project", "--file", "--verbosity", "-outputdirectory", "-projectname"},
    "npm": {"-w", "--workspace", "--prefix", "--registry", "--tag", "--omit", "--include", "--loglevel", "-C", "--dir", "--cwd", "--filter", "-F", "--before", "--min-release-age", "-c", "--call"},
    "PyPI": {"-i", "--index-url", "--extra-index-url", "-t", "--target", "-r", "--requirement", "-c", "--constraint", "-e", "--editable", "--python", "-p", "--index", "--group", "-G", "--optional",
             "-f", "--find-links", "--trusted-host", "--prefix", "--root", "--platform", "--python-version", "--only-binary", "--no-binary", "--proxy", "--timeout", "--extra"}}
_PACOTE_NO_VALOR = {"npm": {"-p", "--package"}, "PyPI": {"--from", "--with"}, "NuGet": set()}
_CASCAS = {"bash", "sh", "zsh", "pwsh", "powershell", "cmd"}


def _simples(comando: str, barra_escapa: bool):
    """Cada comando simples da linha, em palavras. Aspas sem fechar: corta do jeito bruto. No PowerShell a barra invertida é
    só um caractere e a crase continua a linha; no bash, a crase roda um comando."""
    comando = re.sub(r"\\\r?\n" if barra_escapa else r"`\r?\n", " ", comando).replace("\n", " ; ")
    if barra_escapa:
        comando = comando.replace("`", " ; ")
    try:
        leitor = shlex.shlex(comando, posix=True, punctuation_chars=";&|()")
        leitor.whitespace_split, leitor.commenters = True, ""
        leitor.escape = leitor.escape if barra_escapa else ""
        palavras = list(leitor)
    except ValueError:
        palavras = re.sub(r"([;&|()\n]+)", r" \1 ", comando).split()
    atual: list[str] = []
    for palavra in [*palavras, ";"]:
        if set(palavra) <= set(";&|()"):
            if atual:
                yield atual
            atual = []
        else:
            atual.append(palavra)


def _posicionais(eco: str, palavras: list[str]) -> tuple[list[str], list[str], str]:
    """(posicionais, pacotes dados por opção, versão dada por opção)."""
    soltos, por_opcao, versao, i = [], [], "", 0
    while i < len(palavras):
        p = palavras[i]
        nome, igual, valor = p.partition("=") if p.startswith("-") else (p, "", "")
        opcao = nome if nome in _COM_VALOR[eco] | _PACOTE_NO_VALOR[eco] else nome.lower()
        if p == "--":
            soltos += palavras[i + 1:]
            break
        if p.startswith("-"):
            if opcao in _COM_VALOR[eco] | _PACOTE_NO_VALOR[eco]:
                if not igual:
                    i += 1
                    valor = palavras[i] if i < len(palavras) else ""
                por_opcao += [valor] if opcao in _PACOTE_NO_VALOR[eco] else []
                versao = valor if eco == "NuGet" and opcao in ("-v", "--version", "-version") else versao
        else:
            soltos.append(p)
        i += 1
    return soltos, por_opcao, versao


def _pedido(eco: str, texto: str, versao: str = "") -> tuple[str, str, str] | None:
    """`@escopo/nome@1.2`, `nome==1.2`, `Nome@1.2`. Pasta, endereço, git e variável não são nome de pacote."""
    if re.search(r"[$%*<>{}\\]|://|^[.~/]|\.(?:tgz|whl|zip|nupkg|gz)$|^(?:git|file|link|workspace|github|portal)[:+]", texto) and not re.match(r"^[\w.-]+(?:\[[^\]]*\])?\s*[<>~!=]", texto):
        return None
    if eco == "npm":
        texto = texto.split("@npm:", 1)[-1]
        m = re.fullmatch(r"(@[\w.-]+/[\w.-]+|[\w.-]+)(?:@(.+))?", texto)
        return (eco, m.group(1), m.group(2) or "") if m else None
    if eco == "PyPI":
        m = re.match(r"([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?\s*(?:(===?|~=|@)\s*([\w.+!*-]+))?", texto)
        return (eco, m.group(1), ("~=" if m.group(2) == "~=" else "") + (m.group(3) or "")) if m else None
    m = re.fullmatch(r"([\w.-]+)(?:(?:@|::)([\w.+-]+))?", texto)
    return (eco, m.group(1), m.group(2) or versao) if m else None


def _instalado(nome: str, pastas) -> bool:
    """O `npx tsc` do projeto que já tem o `tsc` em node_modules roda o dele, e não baixa nada."""
    return any(next(pasta.glob(f"{meio}node_modules/.bin/{nome}"), None) for pasta in pastas for meio in ("", "*/", "*/*/")) if re.fullmatch(r"[\w.-]+", nome) else False


def _um_comando(palavras: list[str], pastas=()) -> list[tuple[str, str, str]]:
    while palavras and (re.fullmatch(r"\w+=.*|sudo|env|command|time|exec|nohup|call|then|do|else|!", palavras[0], re.S)):
        palavras = palavras[1:]
    if not palavras:
        return []
    programa = re.sub(r"\.(?:cmd|exe|bat|ps1)$", "", PurePosixPath(palavras[0].replace("\\", "/")).name.lower())
    resto = palavras[1:]
    if programa in _CASCAS:
        n = next((i for i, p in enumerate(resto) if re.fullmatch(r"(?i)-\w*c|-c\w*|/c", p)), None)
        dentro = resto[n + 1:] if n is not None else []
        return do_comando(dentro[0] if len(dentro) == 1 else shlex.join(dentro), programa in ("bash", "sh", "zsh"), pastas) if dentro else []
    if re.fullmatch(r"py(?:thon[\d.]*)?", programa) and "-m" in resto[:3]:
        resto = resto[resto.index("-m") + 1:]
        programa, resto = (resto[0].lower() if resto else ""), resto[1:]
    eco = "npm" if programa in ("npm", "npx", "pnpm", "pnpx", "yarn", "bun", "bunx", "ng") else "NuGet" if programa in ("dotnet", "dnx", "nuget", "install-package") else \
        "PyPI" if re.fullmatch(r"pip[\d.]*|pipx|uvx?|poetry|pdm", programa) else ""
    if not eco:
        return []
    soltos, por_opcao, versao = _posicionais(eco, resto)
    if programa == "yarn" and soltos[:1] == ["workspace"]:  # `yarn workspace web add zod`
        soltos = soltos[2:]
    baixos = [s.lower() for s in soltos]
    acao = baixos[0] if baixos else ""
    um_so = lambda lista: por_opcao or lista[:1]
    alvos: list[str] = []
    if programa in ("npx", "bunx", "pnpx", "uvx", "dnx", "install-package"):
        alvos = [a for a in um_so(soltos) if not (programa in ("npx", "bunx") and _instalado(a, pastas))]
    elif programa == "ng" or (programa == "pipx" and acao in ("install", "run")):
        alvos = um_so(soltos[1:]) if acao in ("add", "install", "run") else []
    elif eco == "npm":
        if acao in ("create", "init", "innit") and len(soltos) > 1:  # `npm create vite` roda o `create-vite`
            nome, _, etiqueta = soltos[1].lstrip("@").partition("@")
            escopo, barra, base_nome = nome.partition("/") if soltos[1].startswith("@") else ("", "", nome)
            alvos = [(f"@{escopo}/create{'-' + base_nome if barra else ''}" if escopo else f"create-{base_nome}") + (f"@{etiqueta}" if etiqueta else "")]
        elif acao in ("exec", "x", "dlx"):
            alvos = [a for a in um_so(soltos[1:]) if acao == "dlx" or not _instalado(a, pastas)]
        elif acao in ("install", "i", "add", "in", "ins", "inst", "isntall", "it", "install-test") or baixos[:2] == ["global", "add"]:
            alvos = soltos[2 if acao == "global" else 1:]
    elif eco == "PyPI":
        inicio = 2 if baixos[:2] in (["pip", "install"], ["tool", "install"], ["tool", "run"]) else 1 if acao in ("install", "add", "download") else 0
        alvos = (um_so(soltos[2:]) if baixos[:2] == ["tool", "run"] else [*por_opcao, *soltos[inicio:]]) if inicio else []
    elif programa == "nuget":
        alvos = soltos[1:2] if acao == "install" else []
    elif acao == "add" and "package" in baixos:
        alvos = soltos[baixos.index("package") + 1:][:1]
    elif baixos[:2] == ["package", "add"] or (acao == "tool" and baixos[1:2] and baixos[1] in ("install", "execute", "exec")) or baixos[:2] == ["new", "install"]:
        alvos = soltos[2:3]
    return [p for a in alvos if a and (p := _pedido(eco, a, versao))]


def do_comando(comando: str, barra_escapa: bool = True, pastas=()) -> list[tuple[str, str, str]]:
    """(ecossistema, pacote, versão) de cada pacote que o comando traz pelo nome. `npm ci` e `dotnet restore` não trazem nada novo."""
    return list(dict.fromkeys(p for palavras in _simples(comando, barra_escapa) for p in _um_comando(palavras, pastas)))


# ---------------------------------------------------------------- o arquivo de pacotes que mudou
RE_DE_PACOTES = re.compile(r"(?i)\.(?:cs|vb|fs)proj$|\.(?:props|targets)$|(?:^|/)(?:packages\.config|package\.json|dotnet-tools\.json|requirements[\w.-]*\.txt)$")


def do_arquivo(caminho: str, texto: str) -> dict[tuple[str, str], tuple[str, int]]:
    """{(ecossistema, pacote): (versão, linha)} das dependências diretas escritas no arquivo."""
    nome, achados = PurePosixPath(caminho).name.lower(), {}
    linha_de = lambda posicao: texto.count("\n", 0, max(posicao, 0)) + 1
    if nome in ("package.json", "dotnet-tools.json"):
        try:
            dados = json.loads(texto)
        except ValueError:
            return {}
        if not isinstance(dados, dict):
            return {}
        grupos = [("NuGet", dados.get("tools"))] if nome == "dotnet-tools.json" else [("npm", dados.get(g)) for g in ("dependencies", "devDependencies", "optionalDependencies")]
        for eco, grupo in grupos:
            for pacote, valor in grupo.items() if isinstance(grupo, dict) else ():
                valor = str(valor.get("version", "") if isinstance(valor, dict) else valor)
                if pedido := _pedido(eco, f"{pacote}@{valor}" if eco == "npm" and valor.startswith("npm:") else pacote):
                    if not re.search(r"://|^(?:file|link|workspace|git|github|portal|catalog):|^[\w.-]+/[\w.-]+", valor) or valor.startswith("npm:"):
                        achados[pedido[:2]] = (pedido[2] or ("" if valor.startswith("npm:") else valor), linha_de(texto.find(f'"{pacote}"')))
        return achados
    if nome.endswith(".txt"):
        for i, linha in enumerate(texto.splitlines(), 1):
            if re.match(r"\s*[A-Za-z0-9]", linha) and (pedido := _pedido("PyPI", linha.split("#")[0].split(";")[0].strip())):
                achados[pedido[:2]] = (pedido[2], i)
        return achados
    for m in re.finditer(r'<(?:PackageReference|PackageVersion|GlobalPackageReference|PackageDownload|package)\b([^>]*)>', texto):
        pacote, versao = re.search(r'\b(?:Include|id)="([\w.-]+)"', m.group(1)), re.search(r'(?i)\bversion="\[?(\d[\w.-]*)', m.group(1))
        if pacote:
            achados[("NuGet", pacote.group(1))] = (versao.group(1) if versao else "", linha_de(m.start()))
    return achados


def mudou_no_arquivo(caminho: str, antes: str, depois: str) -> dict[tuple[str, str, str], int]:
    """{(ecossistema, pacote, versão): linha} do que o arquivo passou a pedir: nome novo ou versão trocada."""
    velhos = do_arquivo(caminho, antes)
    return {(*nome, versao): linha for nome, (versao, linha) in do_arquivo(caminho, depois).items() if velhos.get(nome, (None,))[0] != versao}


def da_mudanca(raiz: Path, arquivos) -> list[tuple[Parecer, str, int]]:
    """(parecer, arquivo, linha) de cada pacote que a árvore de trabalho traz e o último commit não tinha."""
    onde: dict[tuple[str, str, str], tuple[str, int]] = {}
    for arquivo in sorted(a for a in arquivos if RE_DE_PACOTES.search(a) and (raiz / a).is_file()):
        velho = subprocess.run(["git", "--no-pager", "-C", str(raiz), "show", f"HEAD:{arquivo}"], capture_output=True, timeout=20)
        for pacote, linha in mudou_no_arquivo(arquivo, velho.stdout.decode("utf-8-sig", "replace") if velho.returncode == 0 else "",
                                              (raiz / arquivo).read_text(encoding="utf-8-sig", errors="replace")).items():
            onde.setdefault(pacote, (arquivo, linha))
    return [(p, *onde[(p.eco, p.nome, p.versao)]) for p in conferir_todos(onde, raiz, "commit") if p.nivel != BOM]
