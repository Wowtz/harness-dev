#!/usr/bin/env python3
"""Base local de fragilidades e CVEs: o que o harness sabe de segurança sem ir à internet a cada tarefa.

Uma vez por mês o humano roda `python .harness/seguranca.py --atualizar`. Este módulo baixa as fontes oficiais, guarda
tudo num SQLite por MÁQUINA (não por repositório) e responde offline até o mês seguinte. A partir do dia 1 a base do mês
anterior está vencida, e `pendencia()` devolve o pedido que o preflight, o hook de sessão e o portão mostram todo dia em
que alguém for escrever código, até a atualização rodar ou o humano adiar para o dia seguinte.

Uma lista não espera o mês: a do que está sendo explorado de verdade (CISA KEV). `atualizar_exploradas()` a baixa sozinha,
a cada algumas horas de uso, e busca na OSV o aviso de cada CVE dela que a base do mês ainda não conhece.

Só entra arquivo público, por HTTPS e de endereço fixo (FONTES). Nada do repositório sai: nem nome de pacote, nem
trecho, nem caminho. Por isso a OSV vem inteira (a consulta por API mandaria a lista de dependências da empresa).

Fontes:
- OSV (osv.dev): CVE/GHSA e pacote malicioso por ecossistema (NuGet, npm, PyPI, GitHub Actions; outros por opção);
- CISA KEV: o que está sendo explorado de verdade;  FIRST EPSS: chance de exploração em 30 dias;
- MITRE CWE: a lista de fragilidades de código, com as 25 mais perigosas do ano;
- OWASP: Top 10, API Security Top 10, ASVS e as folhas de consulta (Cheat Sheet Series);
- W3C (browser-specs): situação das especificações de segurança do navegador (CSP, SRI, Trusted Types…);
- Microsoft e Node.js: versões com suporte, fim de vida e CVEs corrigidas por versão do runtime;
- endoflife.date: fim de suporte de sistema, banco, runtime da AWS Lambda e framework de front (mantida pela comunidade,
  com a data tirada da página de cada fabricante).

Fonte que falha não apaga o que já havia: os dados antigos ficam e a falha aparece no relato. As ESSENCIAIS (OSV do que
os repositórios usam e KEV) precisam entrar para o mês contar como atualizado.
"""
from __future__ import annotations

import contextlib
import csv
import functools
import gzip
import io
import json
import os
import re
import shutil
import sqlite3
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

GITHUB = "https://raw.githubusercontent.com"
OSV = "https://osv-vulnerabilities.storage.googleapis.com"
EDICAO_TOP10 = 2025
EDICAO_API = 2023
ECOSSISTEMAS_PADRAO = ("NuGet", "npm", "PyPI", "GitHub Actions")
AGENTE = "harness-seguranca"  # genérico de propósito: a fonte não precisa saber quem baixa
LIMITE_BYTES = 900 * 1024 * 1024
TENTATIVAS = 3
VERSAO_ESQUEMA = 1
SEM_REDE = "HARNESS_SEM_REGISTRO"  # para a máquina sem saída: `1` desliga o que vai à internet sozinho, e a base local continua valendo

EXPLORADAS_VALEM = timedelta(hours=6)    # a CISA publica no meio da tarde daqui: quem abre de manhã e à tarde vê no mesmo dia
NOVA_TENTATIVA = timedelta(hours=1)
PRAZO_DAS_EXPLORADAS = 8                 # segundos: roda ao abrir a sessão, e a pessoa está esperando
INTERROMPIDA = "a conferência anterior não terminou"
JANELA_DO_AVISO = timedelta(days=30)     # o aviso que diz o pacote às vezes sai dias depois de a falha entrar na lista

TOP10_ARQUIVOS = (
    "A01_{e}-Broken_Access_Control.md", "A02_{e}-Security_Misconfiguration.md",
    "A03_{e}-Software_Supply_Chain_Failures.md", "A04_{e}-Cryptographic_Failures.md", "A05_{e}-Injection.md",
    "A06_{e}-Insecure_Design.md", "A07_{e}-Authentication_Failures.md",
    "A08_{e}-Software_or_Data_Integrity_Failures.md", "A09_{e}-Security_Logging_and_Alerting_Failures.md",
    "A10_{e}-Mishandling_of_Exceptional_Conditions.md")
API_ARQUIVOS = (
    "0xa1-broken-object-level-authorization.md", "0xa2-broken-authentication.md",
    "0xa3-broken-object-property-level-authorization.md", "0xa4-unrestricted-resource-consumption.md",
    "0xa5-broken-function-level-authorization.md", "0xa6-unrestricted-access-to-sensitive-business-flows.md",
    "0xa7-server-side-request-forgery.md", "0xa8-security-misconfiguration.md",
    "0xa9-improper-inventory-management.md", "0xaa-unsafe-consumption-of-apis.md")
CANAIS_DOTNET = ("5.0", "6.0", "7.0", "8.0", "9.0", "10.0", "11.0", "12.0")
PRODUTOS_COM_SUPORTE = (
    "ubuntu", "debian", "centos", "alpine-linux", "amazon-linux", "rocky-linux", "almalinux", "windows-server", "postgresql", "mysql", "mariadb", "mssqlserver",
    "mongodb", "redis", "valkey", "memcached", "rabbitmq", "apache-kafka", "zookeeper", "elasticsearch", "kibana", "nginx", "haproxy", "traefik", "tomcat",
    "keycloak", "grafana", "python", "php", "ruby", "go", "eclipse-temurin", "dotnetfx", "angular", "angularjs", "vue", "nextjs", "nuxt", "aws-lambda",
    "amazon-rds-postgresql", "amazon-rds-mysql", "amazon-aurora-postgresql", "amazon-eks")
GRUPOS_W3C = ("web application security", "web authentication", "federated identity")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS vuln(id TEXT PRIMARY KEY, eco TEXT, cve TEXT, apelidos TEXT, resumo TEXT, severidade TEXT,
    vetor TEXT, cwes TEXT, publicado TEXT, modificado TEXT);
CREATE TABLE IF NOT EXISTS afetado(eco TEXT, pacote TEXT, id TEXT, intervalos TEXT, versoes TEXT);
CREATE INDEX IF NOT EXISTS ix_afetado ON afetado(eco, pacote);
CREATE TABLE IF NOT EXISTS malicioso(eco TEXT, pacote TEXT, id TEXT, intervalos TEXT, versoes TEXT);
CREATE INDEX IF NOT EXISTS ix_malicioso ON malicioso(eco, pacote);
CREATE TABLE IF NOT EXISTS kev(cve TEXT PRIMARY KEY, incluido TEXT, resgate TEXT, nome TEXT);
CREATE TABLE IF NOT EXISTS epss(cve TEXT PRIMARY KEY, nota REAL, percentil REAL);
CREATE TABLE IF NOT EXISTS cwe(id INTEGER PRIMARY KEY, nome TEXT, abstracao TEXT, descricao TEXT, mitigacoes TEXT,
    linguagens TEXT, top25 INTEGER);
CREATE TABLE IF NOT EXISTS categoria(lista TEXT, codigo TEXT, titulo TEXT, prevencao TEXT, url TEXT,
    PRIMARY KEY(lista, codigo));
CREATE TABLE IF NOT EXISTS cwe_categoria(cwe INTEGER, lista TEXT, codigo TEXT);
CREATE TABLE IF NOT EXISTS asvs(id TEXT PRIMARY KEY, capitulo TEXT, secao TEXT, nivel INTEGER, texto TEXT);
CREATE TABLE IF NOT EXISTS folha(nome TEXT PRIMARY KEY, titulo TEXT, texto TEXT);
CREATE TABLE IF NOT EXISTS w3c(sigla TEXT PRIMARY KEY, titulo TEXT, situacao TEXT, url TEXT);
CREATE TABLE IF NOT EXISTS dotnet(canal TEXT PRIMARY KEY, fase TEXT, tipo TEXT, fim TEXT, ultima TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS dotnet_versao(canal TEXT, versao TEXT, data TEXT, cves TEXT, sdks TEXT);
CREATE TABLE IF NOT EXISTS node(canal TEXT PRIMARY KEY, fim TEXT, codinome TEXT);
CREATE TABLE IF NOT EXISTS suporte(produto TEXT, ciclo TEXT, rotulo TEXT, codinome TEXT, fim TEXT, vencido INTEGER,
    PRIMARY KEY(produto, ciclo));
CREATE TABLE IF NOT EXISTS node_vuln(cve TEXT, vulneravel TEXT, corrigida TEXT, descricao TEXT);
"""


def casa_harness() -> Path:
    """Pasta da máquina, a mesma de extrair.py e mcp_harness.py (o teste garante): HARNESS_HOME → KIRO_HOME →
    `~/.harness`; `~/.kiro` vale enquanto for a única que existe."""
    env = os.environ.get("HARNESS_HOME") or os.environ.get("KIRO_HOME")
    if env:
        return Path(env).expanduser()
    nova, antiga = Path.home() / ".harness", Path.home() / ".kiro"
    return antiga if (antiga.exists() and not nova.exists()) else nova


def pasta_base() -> Path:
    return casa_harness() / "harness" / "seguranca"


def arquivo_base() -> Path:
    return pasta_base() / "base.sqlite"


def arquivo_estado() -> Path:
    return pasta_base() / "estado.json"


def arquivo_exploradas() -> Path:
    return pasta_base() / "exploradas.json"


def guardar(caminho: Path, texto: str) -> Path:
    """Escreve inteiro ou não escreve, e só o dono lê: relatório de falha é mapa para o atacante."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    parcial = caminho.with_name(f"{caminho.name}.{os.getpid()}.parcial")
    parcial.write_text(texto, encoding="utf-8")
    if os.name == "posix":
        os.chmod(caminho.parent, 0o700)
        os.chmod(parcial, 0o600)
    for tentativa in range(5):
        try:
            os.replace(parcial, caminho)
            break
        except PermissionError:  # no Windows, outra sessão lendo o arquivo neste instante
            if tentativa == 4:
                raise
            time.sleep(0.05)
    return caminho


def ler_json(caminho: Path) -> dict:
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8-sig"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- estado e lembrete mensal

def ler_estado() -> dict:
    return ler_json(arquivo_estado())


def gravar_estado(estado: dict) -> None:
    guardar(arquivo_estado(), json.dumps(estado, ensure_ascii=False, indent=1))


def _data(texto) -> date | None:
    try:
        return date.fromisoformat(str(texto)[:10])
    except ValueError:
        return None


def vencida(estado: dict | None = None, hoje: date | None = None) -> bool:
    """Vencida desde o dia 1 do mês seguinte ao da última atualização completa."""
    estado, hoje = ler_estado() if estado is None else estado, hoje or date.today()
    ultima = _data(estado.get("atualizado_em"))
    return ultima is None or (ultima.year, ultima.month) < (hoje.year, hoje.month)


def adiada_hoje(estado: dict | None = None, hoje: date | None = None) -> bool:
    estado, hoje = ler_estado() if estado is None else estado, hoje or date.today()
    return _data((estado.get("adiado") or {}).get("em")) == hoje


def adiar(quem: str, motivo: str = "", hoje: date | None = None) -> dict:
    """O humano responde "hoje não": vale só para hoje; amanhã o pedido volta."""
    if not (quem or "").strip():
        raise ValueError("adiar é decisão humana: informe --quem <nome>")
    estado = ler_estado()
    estado["adiado"] = {"em": (hoje or date.today()).isoformat(), "quem": quem.strip(), "motivo": motivo.strip()}
    gravar_estado(estado)
    return estado["adiado"]


COMANDO_ATUALIZAR = "python .harness/seguranca.py --atualizar"


def pendencia(hoje: date | None = None) -> str | None:
    """O pedido do mês, ou None quando a base está em dia ou o humano já adiou hoje."""
    estado, hoje = ler_estado(), hoje or date.today()
    if not vencida(estado, hoje) or adiada_hoje(estado, hoje):
        return None
    ultima = _data(estado.get("atualizado_em"))
    situacao = f"última atualização em {ultima:%d/%m/%Y}" if ultima else "nunca foi baixada nesta máquina"
    return (f"ATUALIZAR LISTA DE FRAGILIDADES DE CÓDIGO E CVEs ({situacao}). Peça ao humano agora, antes de codar: "
            f"rodar `{COMANDO_ATUALIZAR}` (menos de 1 minuto numa conexão comum, só baixa arquivo público) ou adiar até amanhã com "
            "`python .harness/seguranca.py --adiar --quem <nome>`.")


# ---------------------------------------------------------------- baixar

class FonteFalhou(Exception):
    pass


@dataclass
class Fonte:
    nome: str
    titulo: str
    urls: dict[str, str]  # arquivo local → endereço
    carregar: object = None
    minimo: int = 1
    opcionais: tuple[str, ...] = ()  # arquivos cuja falta não reprova a fonte
    extras: dict = field(default_factory=dict)


@functools.cache
def _tls() -> ssl.SSLContext:
    return ssl.create_default_context()


def _baixar(url: str, destino: Path, ate: float | None = None) -> None:
    """Um arquivo por HTTPS, com repetição e tamanho máximo. Com `ate` (no relógio de `time.monotonic`), uma tentativa só,
    comprimida e dentro do prazo. A verificação de certificado nunca é desligada."""
    if not url.startswith("https://"):
        raise FonteFalhou(f"endereço sem HTTPS recusado: {url}")
    ultimo, com_prazo = "", ate is not None
    for tentativa in range(1 if com_prazo else TENTATIVAS):
        if tentativa:
            time.sleep(2 ** tentativa)
        try:
            pedido = urllib.request.Request(url, headers={"User-Agent": AGENTE, "Accept-Encoding": "gzip" if com_prazo else "identity"})
            espera = min(5.0, max(0.5, ate - time.monotonic())) if com_prazo else 60
            with urllib.request.urlopen(pedido, timeout=espera, context=_tls()) as resposta, destino.open("wb") as saida:
                if not resposta.geturl().startswith("https://"):
                    raise FonteFalhou("a fonte redirecionou para endereço sem HTTPS")
                comprimida = resposta.headers.get("Content-Encoding") == "gzip"
                corpo = gzip.GzipFile(fileobj=resposta) if comprimida else resposta
                esperado, lido = 0 if comprimida else int(resposta.headers.get("Content-Length") or 0), 0
                while bloco := corpo.read(1 << (16 if com_prazo else 20)):
                    lido += len(bloco)
                    if lido > LIMITE_BYTES:
                        raise FonteFalhou("arquivo maior que o limite")
                    if com_prazo and time.monotonic() > ate:
                        raise FonteFalhou("a rede está lenta e o prazo acabou")
                    saida.write(bloco)
                if esperado and lido < esperado:
                    raise OSError(f"transferência cortada ({lido} de {esperado} bytes)")
                return
        except urllib.error.HTTPError as erro:
            ultimo = f"HTTP {erro.code}"
            if erro.code in (400, 401, 403, 404, 410):
                break
        except (OSError, ValueError, EOFError, zlib.error) as erro:
            ultimo = str(getattr(erro, "reason", None) or erro)
            if "CERTIFICATE_VERIFY_FAILED" in ultimo:
                ultimo += (" — se a rede da empresa inspeciona TLS, aponte SSL_CERT_FILE para o certificado raiz dela; a "
                           "verificação não é desligada")
                break
    raise FonteFalhou(ultimo or "sem resposta")


def _json(caminho: Path):
    try:
        return json.loads(caminho.read_text(encoding="utf-8-sig"))
    except ValueError as erro:
        inicio = caminho.read_bytes()[:200].lstrip().lower()
        if inicio.startswith((b"<!doctype", b"<html")):
            raise FonteFalhou("veio uma página HTML no lugar do arquivo (proxy ou portal da rede)") from erro
        raise FonteFalhou(f"JSON inválido ({erro})") from erro


def _zip(caminho: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(caminho)
    except zipfile.BadZipFile as erro:
        raise FonteFalhou("o arquivo não é um zip (proxy ou portal da rede no lugar da fonte?)") from erro


# ---------------------------------------------------------------- carregar cada fonte

SEVERIDADES = {"CRITICAL": "critica", "HIGH": "alta", "MODERATE": "media", "MEDIUM": "media", "LOW": "baixa"}


def nome_pacote(eco: str, nome: str) -> str:
    """Nome como o ecossistema compara: NuGet e Actions sem caixa, PyPI pela PEP 503, npm como está."""
    if eco in ("NuGet", "GitHub Actions"):
        return nome.lower()
    return re.sub(r"[-_.]+", "-", nome).lower() if eco == "PyPI" else nome


def _linhas_da_osv(aviso: dict, eco: str) -> tuple[tuple | None, list[tuple]]:
    """O que o aviso diz deste ecossistema: (linha de `vuln`, None quando é pacote malicioso; linhas de `afetado` ou `malicioso`)."""
    ident, malicioso, linhas = aviso["id"], aviso["id"].startswith("MAL-"), []
    for afetado in aviso.get("affected") or []:
        alvo = afetado.get("package") or {}
        if (alvo.get("ecosystem") or "").split(":")[0] != eco:
            continue
        eventos = [r["events"] for r in afetado.get("ranges") or [] if r.get("type") != "GIT"]
        versoes = afetado.get("versions") or []
        linhas.append((eco, nome_pacote(eco, alvo["name"]), ident, json.dumps(eventos), json.dumps(versoes) if versoes and (malicioso or not eventos) else ""))
    if malicioso:
        return None, linhas
    especifico, apelidos = aviso.get("database_specific") or {}, aviso.get("aliases") or []
    cve = ident if ident.startswith("CVE-") else next((a for a in apelidos if a.startswith("CVE-")), "")
    return (ident, eco, cve, " ".join(apelidos), (aviso.get("summary") or aviso.get("details") or "")[:300], SEVERIDADES.get(str(especifico.get("severity") or "").upper(), ""),
            next((s.get("score", "") for s in aviso.get("severity") or []), ""), " ".join(especifico.get("cwe_ids") or []), (aviso.get("published") or "")[:10], (aviso.get("modified") or "")[:10]), linhas


def _carregar_osv(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    eco = fonte.extras["eco"]
    vulns, afetados, maliciosos = [], [], []
    with _zip(arquivos["all.zip"]) as pacote:
        for item in pacote.infolist():
            if not item.filename.endswith(".json"):
                continue
            aviso = json.loads(pacote.read(item))
            if aviso.get("withdrawn"):
                continue
            vuln, linhas = _linhas_da_osv(aviso, eco)
            if vuln is None:
                maliciosos += linhas
            else:
                vulns.append(vuln)
                afetados += linhas
    if len(vulns) + len(maliciosos) < fonte.minimo:
        raise FonteFalhou(f"só {len(vulns)} avisos: arquivo incompleto")
    for tabela in ("vuln", "afetado", "malicioso"):
        con.execute(f"DELETE FROM {tabela} WHERE eco = ?", (eco,))
    con.executemany("INSERT OR REPLACE INTO vuln VALUES (?,?,?,?,?,?,?,?,?,?)", vulns)
    con.executemany("INSERT INTO afetado VALUES (?,?,?,?,?)", afetados)
    con.executemany("INSERT INTO malicioso VALUES (?,?,?,?,?)", maliciosos)
    return len(vulns) + len(maliciosos)


def _carregar_kev(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    linhas = [(v["cveID"], v.get("dateAdded", ""), v.get("knownRansomwareCampaignUse", ""), v.get("vulnerabilityName", ""))
              for v in _json(arquivos["kev.json"]).get("vulnerabilities", [])]
    if len(linhas) < fonte.minimo:
        raise FonteFalhou(f"só {len(linhas)} itens: arquivo incompleto")
    con.execute("DELETE FROM kev")
    con.executemany("INSERT OR REPLACE INTO kev VALUES (?,?,?,?)", linhas)
    return len(linhas)


def _carregar_epss(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    try:
        texto = gzip.decompress(arquivos["epss.csv.gz"].read_bytes()).decode("utf-8")
    except OSError as erro:
        raise FonteFalhou(f"arquivo comprimido inválido ({erro})") from erro
    dados = csv.DictReader(linha for linha in io.StringIO(texto) if not linha.startswith("#"))
    linhas = [(d["cve"], float(d["epss"]), float(d["percentile"])) for d in dados]
    if len(linhas) < fonte.minimo:
        raise FonteFalhou(f"só {len(linhas)} notas: arquivo incompleto")
    con.execute("DELETE FROM epss")
    con.executemany("INSERT OR REPLACE INTO epss VALUES (?,?,?)", linhas)
    return len(linhas)


def _sem_marcacao(elemento) -> str:
    return re.sub(r"\s+", " ", " ".join(elemento.itertext())).strip() if elemento is not None else ""


def _carregar_cwe(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    from xml.etree import ElementTree
    with _zip(arquivos["cwe.zip"]) as pacote:
        conteudo = pacote.read(next(n for n in pacote.namelist() if n.endswith(".xml")))
    if b"<!DOCTYPE" in conteudo[:4096] or b"<!ENTITY" in conteudo:
        raise FonteFalhou("XML com DTD recusado")
    raiz = ElementTree.fromstring(conteudo)
    ns = {"c": raiz.tag.partition("}")[0].lstrip("{")}
    mais_perigosas: dict[int, int] = {}
    visoes = [(int(m.group(1)), v) for v in raiz.iterfind("c:Views/c:View", ns)
              if (m := re.search(r"\b(20\d\d) CWE Top 25", v.get("Name", "")))]
    if visoes:
        _, visao = max(visoes, key=lambda par: par[0])
        mais_perigosas = {int(m.get("CWE_ID")): ordem for ordem, m in
                          enumerate(visao.iterfind("c:Members/c:Has_Member", ns), 1)}
    linhas = []
    for fraqueza in raiz.iterfind("c:Weaknesses/c:Weakness", ns):
        if fraqueza.get("Status") in ("Deprecated", "Obsolete"):
            continue
        mitigacoes = []
        for m in fraqueza.iterfind("c:Potential_Mitigations/c:Mitigation", ns):
            fases = "/".join(_sem_marcacao(f) for f in m.iterfind("c:Phase", ns))
            mitigacoes.append(f"{fases}: {_sem_marcacao(m.find('c:Description', ns))}"[:600])
        linguagens = [x.get("Name") or x.get("Class") or "" for x in
                      fraqueza.iterfind("c:Applicable_Platforms/c:Language", ns)]
        ident = int(fraqueza.get("ID"))
        linhas.append((ident, fraqueza.get("Name"), fraqueza.get("Abstraction"),
                       _sem_marcacao(fraqueza.find("c:Description", ns)), "\n".join(mitigacoes[:8]),
                       ", ".join(linguagens), mais_perigosas.get(ident)))
    if len(linhas) < fonte.minimo:
        raise FonteFalhou(f"só {len(linhas)} fragilidades: arquivo incompleto")
    con.execute("DELETE FROM cwe")
    con.executemany("INSERT OR REPLACE INTO cwe VALUES (?,?,?,?,?,?,?)", linhas)
    return len(linhas)


def _secao(texto: str, titulo: str) -> str:
    achado = re.search(rf"^#+\s*(?:{titulo})\b.*?$(.*?)(?=^#{{1,2}}\s|\Z)", texto, re.I | re.M | re.S)
    return re.sub(r"\n{3,}", "\n\n", achado.group(1)).strip() if achado else ""


def _carregar_lista_owasp(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    lista, base = fonte.extras["lista"], fonte.extras["base"]
    categorias, ligacoes = [], []
    for nome, caminho in sorted(arquivos.items()):
        texto = caminho.read_text(encoding="utf-8", errors="replace")
        cabecalho = re.search(r"^#\s*(A(?:PI)?\d+):(\d{4})\s*[-–]?\s*(.+?)\s*(?:!\[|\{|$)", texto, re.M)
        if not cabecalho:
            raise FonteFalhou(f"{nome}: título da categoria não reconhecido")
        codigo = f"{cabecalho.group(1)}:{cabecalho.group(2)}"
        categorias.append((lista, codigo, cabecalho.group(3).strip(), _secao(texto, r"How [Tt]o [Pp]revent")[:4000],
                           base + nome))
        ligacoes += [(cwe, lista, codigo) for cwe in sorted({int(n) for n in re.findall(r"CWE-(\d+)", texto)})]
    if len(categorias) < fonte.minimo:
        raise FonteFalhou(f"só {len(categorias)} categorias")
    con.execute("DELETE FROM categoria WHERE lista = ?", (lista,))
    con.execute("DELETE FROM cwe_categoria WHERE lista = ?", (lista,))
    con.executemany("INSERT INTO categoria VALUES (?,?,?,?,?)", categorias)
    con.executemany("INSERT INTO cwe_categoria VALUES (?,?,?)", ligacoes)
    return len(categorias)


def _carregar_asvs(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    linhas = [(r["req_id"], r["chapter_name"], r["section_name"], int(r.get("L") or 0), r["req_description"])
              for r in _json(arquivos["asvs.json"]).get("requirements", [])]
    if len(linhas) < fonte.minimo:
        raise FonteFalhou(f"só {len(linhas)} requisitos: arquivo incompleto")
    con.execute("DELETE FROM asvs")
    con.executemany("INSERT OR REPLACE INTO asvs VALUES (?,?,?,?,?)", linhas)
    return len(linhas)


def _carregar_folhas(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    linhas = []
    with _zip(arquivos["folhas.zip"]) as pacote:
        for nome in pacote.namelist():
            achado = re.search(r"/cheatsheets/([\w-]+?)(?:_Cheat_Sheet)?\.md$", nome)
            if achado:
                texto = pacote.read(nome).decode("utf-8", "replace")
                titulo = re.search(r"^#\s*(.+)$", texto, re.M)
                linhas.append((achado.group(1), titulo.group(1).strip() if titulo else achado.group(1), texto))
    if len(linhas) < fonte.minimo:
        raise FonteFalhou(f"só {len(linhas)} folhas: arquivo incompleto")
    con.execute("DELETE FROM folha")
    con.executemany("INSERT OR REPLACE INTO folha VALUES (?,?,?)", linhas)
    return len(linhas)


def _carregar_w3c(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    linhas = []
    for e in _json(arquivos["w3c.json"]):
        if any(g.get("name", "").lower().startswith(GRUPOS_W3C) for g in e.get("groups") or []) and \
                e.get("standing") == "good":
            publicada = e.get("release") or e.get("nightly") or {}
            linhas.append((e["shortname"], e["title"], publicada.get("status", ""), publicada.get("url") or e["url"]))
    if len(linhas) < fonte.minimo:
        raise FonteFalhou(f"só {len(linhas)} especificações de segurança")
    con.execute("DELETE FROM w3c")
    con.executemany("INSERT OR REPLACE INTO w3c VALUES (?,?,?,?)", linhas)
    return len(linhas)


def _carregar_dotnet(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    canais = [(c["channel-version"], c.get("support-phase", ""), c.get("release-type", ""), c.get("eol-date") or "",
               c.get("latest-runtime") or c.get("latest-release", ""), c.get("latest-release-date", ""))
              for c in _json(arquivos["indice.json"]).get("releases-index", [])]
    if len(canais) < fonte.minimo:
        raise FonteFalhou(f"só {len(canais)} canais")
    versoes = []
    for nome, caminho in arquivos.items():
        if nome == "indice.json":
            continue
        dados = _json(caminho)
        for r in dados.get("releases", []):
            runtime = (r.get("runtime") or {}).get("version") or r.get("release-version", "")
            sdks = [s.get("version", "") for s in r.get("sdks") or ([r["sdk"]] if r.get("sdk") else [])]
            versoes.append((dados.get("channel-version"), runtime, r.get("release-date", ""),
                            " ".join(c["cve-id"] for c in r.get("cve-list") or []), " ".join(sdks)))
    con.execute("DELETE FROM dotnet")
    con.executemany("INSERT OR REPLACE INTO dotnet VALUES (?,?,?,?,?,?)", canais)
    if versoes:
        con.execute("DELETE FROM dotnet_versao")
        con.executemany("INSERT INTO dotnet_versao VALUES (?,?,?,?,?)", versoes)
    return len(canais)


def _carregar_node(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    canais = [(k.lstrip("v"), v.get("end", ""), v.get("codename", "")) for k, v in _json(arquivos["calendario.json"]).items()]
    falhas = [(" ".join(v.get("cve") or []), v.get("vulnerable", ""), v.get("patched", ""), v.get("description")
               or v.get("overview", "")[:200]) for v in _json(arquivos["falhas.json"]).values()]
    if len(canais) < fonte.minimo:
        raise FonteFalhou(f"só {len(canais)} canais")
    con.execute("DELETE FROM node")
    con.execute("DELETE FROM node_vuln")
    con.executemany("INSERT OR REPLACE INTO node VALUES (?,?,?)", canais)
    con.executemany("INSERT INTO node_vuln VALUES (?,?,?,?)", falhas)
    return len(canais) + len(falhas)


def _carregar_suporte(con: sqlite3.Connection, arquivos: dict[str, Path], fonte: Fonte) -> int:
    """Cada arquivo é um produto: cabeçalho YAML com a lista `releases:` (ciclo, rótulo, codinome e fim do suporte)."""
    linhas = []
    for nome, caminho in arquivos.items():
        corpo = caminho.read_text(encoding="utf-8", errors="replace").partition("\nreleases:")[2].split("\n---")[0]
        for bloco in re.split(r"(?m)^\s*-\s+(?=releaseCycle:)", corpo)[1:]:
            campos = {k: v.strip().strip("\"'") for k, v in re.findall(r"(?m)^\s*(releaseCycle|releaseLabel|codename|eol|eoas):[ \t]*([^#\n]*)", bloco)}
            # na Lambda, a correção para no fim do suporte padrão; o `eol` dela é quando a AWS bloqueia a atualização da função
            fim = campos.get("eoas" if nome == "aws-lambda.md" else "eol") or campos.get("eol", "")
            linhas.append((nome.removesuffix(".md"), campos["releaseCycle"].lower(), campos.get("releaseLabel", "").lower(), campos.get("codename", "").lower(),
                           fim if _data(fim) else "", int(fim == "true")))
    if len(linhas) < fonte.minimo:
        raise FonteFalhou(f"só {len(linhas)} versões: arquivo incompleto")
    con.execute("DELETE FROM suporte")
    con.executemany("INSERT OR REPLACE INTO suporte VALUES (?,?,?,?,?,?)", linhas)
    return len(linhas)


def fontes(ecossistemas=ECOSSISTEMAS_PADRAO) -> list[Fonte]:
    lista = [Fonte(f"osv-{eco}", f"OSV · {eco}", {"all.zip": f"{OSV}/{eco.replace(' ', '%20')}/all.zip"}, _carregar_osv,
                   minimo={"NuGet": 1000, "npm": 5000, "PyPI": 5000, "GitHub Actions": 20}.get(eco, 100),
                   extras={"eco": eco}) for eco in ecossistemas]
    top10, api = f"{GITHUB}/OWASP/Top10/master/{EDICAO_TOP10}/docs/en/", \
        f"{GITHUB}/OWASP/API-Security/master/editions/{EDICAO_API}/en/"
    notas = f"{GITHUB}/dotnet/core/main/release-notes"
    return lista + [
        Fonte("kev", "CISA KEV · explorados de verdade",
              {"kev.json": f"{GITHUB}/cisagov/kev-data/main/known_exploited_vulnerabilities.json"}, _carregar_kev, minimo=1000),
        Fonte("epss", "FIRST EPSS · chance de exploração",
              {"epss.csv.gz": "https://epss.empiricalsecurity.com/epss_scores-current.csv.gz"}, _carregar_epss, minimo=100000),
        Fonte("cwe", "MITRE CWE · fragilidades de código",
              {"cwe.zip": "https://cwe.mitre.org/data/xml/cwec_latest.xml.zip"}, _carregar_cwe, minimo=600),
        Fonte("owasp-top10", f"OWASP Top 10 {EDICAO_TOP10}",
              {n: top10 + n for n in (a.format(e=EDICAO_TOP10) for a in TOP10_ARQUIVOS)}, _carregar_lista_owasp, minimo=10,
              extras={"lista": f"top10-{EDICAO_TOP10}", "base": top10}),
        Fonte("owasp-api", f"OWASP API Security Top 10 {EDICAO_API}", {n: api + n for n in API_ARQUIVOS},
              _carregar_lista_owasp, minimo=10, extras={"lista": f"api-{EDICAO_API}", "base": api}),
        Fonte("owasp-asvs", "OWASP ASVS 5.0",
              {"asvs.json": f"{GITHUB}/OWASP/ASVS/master/5.0/docs_en/"
                            "OWASP_Application_Security_Verification_Standard_5.0.0_en.flat.json"}, _carregar_asvs, minimo=200),
        Fonte("owasp-folhas", "OWASP Cheat Sheet Series",
              {"folhas.zip": "https://codeload.github.com/OWASP/CheatSheetSeries/zip/refs/heads/master"}, _carregar_folhas,
              minimo=60),
        Fonte("w3c", "W3C · segurança do navegador", {"w3c.json": f"{GITHUB}/w3c/browser-specs/main/index.json"},
              _carregar_w3c, minimo=8),
        Fonte("dotnet", ".NET · suporte e correções do runtime",
              {"indice.json": f"{notas}/releases-index.json", **{f"{c}.json": f"{notas}/{c}/releases.json"
                                                                 for c in CANAIS_DOTNET}},
              _carregar_dotnet, minimo=5, opcionais=tuple(f"{c}.json" for c in CANAIS_DOTNET)),
        Fonte("node", "Node.js · suporte e correções",
              {"calendario.json": f"{GITHUB}/nodejs/Release/main/schedule.json",
               "falhas.json": f"{GITHUB}/nodejs/security-wg/main/vuln/core/index.json"}, _carregar_node, minimo=5),
        Fonte("suporte", "endoflife.date · fim de suporte de sistema, banco, Lambda e front",
              {f"{p}.md": f"{GITHUB}/endoflife-date/endoflife.date/master/products/{p}.md" for p in PRODUTOS_COM_SUPORTE},
              _carregar_suporte, minimo=200, opcionais=tuple(f"{p}.md" for p in PRODUTOS_COM_SUPORTE)),
    ]


def essenciais(ecossistemas=ECOSSISTEMAS_PADRAO) -> set[str]:
    return {f"osv-{eco}" for eco in ecossistemas} | {"kev"}


# ---------------------------------------------------------------- atualizar

def abrir(caminho: Path | None = None, escrita: bool = False, espera: float = 60) -> sqlite3.Connection:
    caminho = caminho or arquivo_base()
    if not escrita:
        if not caminho.is_file():
            raise FileNotFoundError(f"base de segurança ausente: rode `{COMANDO_ATUALIZAR}`")
        con = sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
    else:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(caminho, timeout=espera)
        con.executescript(ESQUEMA)
        con.execute(f"PRAGMA user_version = {VERSAO_ESQUEMA}")
    con.row_factory = sqlite3.Row
    return con


def _obter(fonte: Fonte, pasta: Path, origem: Path | None) -> dict[str, Path]:
    """Os arquivos da fonte: baixados, ou lidos de `origem/<fonte>/` (máquina sem internet, e os testes)."""
    destino = pasta / re.sub(r"[^\w-]", "_", fonte.nome)
    destino.mkdir(parents=True, exist_ok=True)
    prontos = {}
    for nome, url in fonte.urls.items():
        alvo = destino / nome
        try:
            if origem is not None:
                local = origem / fonte.nome / nome
                if not local.is_file():
                    raise FonteFalhou(f"falta {local}")
                shutil.copyfile(local, alvo)
            else:
                _baixar(url, alvo)
            prontos[nome] = alvo
        except FonteFalhou as erro:
            if nome not in fonte.opcionais:
                raise FonteFalhou(f"{url.split('/')[2] if origem is None else 'pasta local'}: {erro}") from erro
    return prontos


def atualizar(ecossistemas=ECOSSISTEMAS_PADRAO, origem: Path | None = None, avisar=None, hoje: date | None = None,
              so: set[str] | None = None) -> dict:
    """Baixa e regrava cada fonte. Devolve {fonte: {situacao, itens, antes, erro}}; só marca o mês com as essenciais.
    Com `origem`, só as fontes que têm pasta lá: as outras ficam como estão (completa o que a rede não deixou baixar)."""
    avisar = avisar or (lambda texto: None)
    hoje = hoje or date.today()
    estado = ler_estado()
    anteriores = estado.get("fontes") or {}
    escolhidas = [f for f in fontes(ecossistemas) if (so is None or f.nome in so) and (origem is None or (origem / f.nome).is_dir())]
    pasta_base().mkdir(parents=True, exist_ok=True)
    provisoria = Path(tempfile.mkdtemp(prefix="baixando-", dir=pasta_base()))
    resultado: dict[str, dict] = {}
    try:
        with contextlib.closing(abrir(escrita=True)) as con, ThreadPoolExecutor(max_workers=4) as fila:
            pedidos = [(f, fila.submit(_obter, f, provisoria, origem)) for f in escolhidas]
            for numero, (fonte, pedido) in enumerate(pedidos, 1):
                antes = (anteriores.get(fonte.nome) or {}).get("itens")
                try:
                    arquivos = pedido.result()
                    with con:
                        itens = fonte.carregar(con, arquivos, fonte)
                    resultado[fonte.nome] = {"situacao": "ok", "em": hoje.isoformat(), "itens": itens, "antes": antes}
                    novos = f" ({itens - antes:+d} desde {anteriores[fonte.nome].get('em')})" if antes else ""
                    avisar(f"  [{numero}/{len(pedidos)}] {fonte.titulo}: {itens}{novos}")
                except (FonteFalhou, sqlite3.Error, KeyError, StopIteration, ValueError, TypeError) as erro:
                    motivo = f"{erro}" if isinstance(erro, FonteFalhou) else f"formato inesperado ({erro.__class__.__name__}: {erro})"
                    resultado[fonte.nome] = {**(anteriores.get(fonte.nome) or {}), "situacao": "falhou", "erro": motivo[:300]}
                    avisar(f"  [{numero}/{len(pedidos)}] {fonte.titulo}: NÃO ATUALIZADA — {motivo[:200]}")
                finally:
                    shutil.rmtree(provisoria / re.sub(r"[^\w-]", "_", fonte.nome), ignore_errors=True)
    finally:
        shutil.rmtree(provisoria, ignore_errors=True)
    estado["fontes"] = {**anteriores, **resultado}
    necessarias = essenciais(ecossistemas)
    if all((estado["fontes"].get(n) or {}).get("situacao") == "ok" and
           (_data(estado["fontes"][n].get("em")) or date.min) >= hoje.replace(day=1) for n in necessarias):
        estado["atualizado_em"] = hoje.isoformat()
        estado.pop("adiado", None)
    gravar_estado(estado)
    return resultado


# ---------------------------------------------------------------- o que está sendo explorado, sem esperar o mês
def _momento(texto) -> datetime | None:
    try:
        return datetime.fromisoformat(str(texto))
    except ValueError:
        return None


def ha_menos_de(texto, quanto: timedelta, agora: datetime) -> bool:
    quando = _momento(texto)
    return quando is not None and timedelta(0) <= agora - quando < quanto


def atualizar_exploradas(forcar: bool = False, agora: datetime | None = None) -> dict:
    """Baixa sozinha a lista da CISA e, na OSV, o aviso de cada CVE dela que a base do mês ainda não conhece: sem ele não se
    sabe que pacote a falha atinge. O ciclo do mês não muda. Devolve o estado: `em`, a última vez que deu certo, e `erro`, da
    última tentativa. Só saem daqui números de CVE, os da lista inteira: nada conta o que os repositórios usam."""
    agora, estado = agora or datetime.now(), ler_json(arquivo_exploradas())
    if not arquivo_base().is_file() or os.environ.get(SEM_REDE) == "1":
        return estado
    if not forcar and (ha_menos_de(estado.get("em"), EXPLORADAS_VALEM, agora) or ha_menos_de(estado.get("tentou"), NOVA_TENTATIVA, agora)):
        baixando_agora = estado.get("erro") == INTERROMPIDA and ha_menos_de(estado["tentou"], timedelta(seconds=2 * PRAZO_DAS_EXPLORADAS), agora)
        return estado | {"erro": ""} if baixando_agora else estado  # outra sessão abriu junto
    ate, momento, fonte = time.monotonic() + PRAZO_DAS_EXPLORADAS, agora.isoformat(timespec="seconds"), next(f for f in fontes() if f.nome == "kev")
    # marca antes de sair à rede: se este processo for cortado, o próximo não repete a espera logo em seguida
    estado |= {"tentou": momento, "erro": INTERROMPIDA}
    guardar(arquivo_exploradas(), json.dumps(estado, ensure_ascii=False))
    try:
        with tempfile.TemporaryDirectory(prefix="exploradas-") as pasta, contextlib.closing(abrir(escrita=True, espera=PRAZO_DAS_EXPLORADAS)) as con:
            lista = {nome: Path(pasta) / nome for nome in fonte.urls}
            for nome, url in fonte.urls.items():
                _baixar(url, lista[nome], ate)
            with con:
                fonte.carregar(con, lista, fonte)
            _avisos_das_exploradas(con, Path(pasta), ate, agora.date())
        estado |= {"em": momento, "erro": ""}
    except (FonteFalhou, sqlite3.Error, OSError, KeyError, ValueError, TypeError) as erro:
        estado["erro"] = str(erro)[:200]
    guardar(arquivo_exploradas(), json.dumps(estado, ensure_ascii=False))
    return estado


def _avisos_das_exploradas(con: sqlite3.Connection, pasta: Path, ate: float, hoje: date) -> None:
    """Do CVE ao pacote: o registro do CVE na OSV traz os apelidos GHSA, e o aviso GHSA de cada ecossistema traz pacote e versões.
    O que não couber no prazo, ou ainda não tiver aviso, é perguntado na próxima vez."""
    desde = min(_data(ler_estado().get("atualizado_em")) or hoje, hoje) - JANELA_DO_AVISO
    conhecidas = {r["cve"] for r in con.execute("SELECT DISTINCT v.cve FROM vuln v JOIN kev k ON k.cve = v.cve")}
    novas = [r["cve"] for r in con.execute("SELECT cve FROM kev WHERE incluido >= ? ORDER BY incluido DESC", (desde.isoformat(),)) if r["cve"] not in conhecidas]

    def perguntar(caminho: str) -> dict:
        if time.monotonic() > ate:
            return {}
        alvo = pasta / re.sub(r"\W", "_", caminho)
        try:
            _baixar(f"{OSV}/{urllib.parse.quote(caminho)}", alvo, ate)
            return _json(alvo)
        except FonteFalhou:
            return {}

    def do_cve(cve: str) -> list[tuple[str, str, dict]]:
        apelidos = [a for a in perguntar(f"GIT/{cve}.json").get("aliases") or [] if a.startswith("GHSA-")]
        return [(cve, eco, aviso) for apelido in apelidos for eco in ECOSSISTEMAS_PADRAO if (aviso := perguntar(f"{eco}/{apelido}.json")) and not aviso.get("withdrawn")]

    with ThreadPoolExecutor(max_workers=8) as fila:
        achados = [x for do_mesmo in fila.map(do_cve, novas) for x in do_mesmo]
    with con:
        for cve, eco, aviso in achados:
            vuln, linhas = _linhas_da_osv(aviso, eco)
            con.execute("DELETE FROM afetado WHERE eco = ? AND id = ?", (eco, aviso["id"]))
            con.execute("INSERT OR REPLACE INTO vuln VALUES (?,?,?,?,?,?,?,?,?,?)", (*vuln[:2], cve, *vuln[3:]))
            con.executemany("INSERT INTO afetado VALUES (?,?,?,?,?)", linhas)


# ---------------------------------------------------------------- comparar versões

RE_PEP440 = re.compile(r"^v?(?:(?P<epoca>\d+)!)?(?P<num>\d+(?:\.\d+)*)(?:[-_.]?(?P<pre>a|b|c|rc|alpha|beta|pre|preview)"
                       r"[-_.]?(?P<npre>\d*))?(?P<post>[-_.]?(?:post|rev|r)[-_.]?(?P<npost>\d*)|-(?P<npost2>\d+))?"
                       r"(?P<dev>[-_.]?dev[-_.]?(?P<ndev>\d*))?(?:\+.*)?$", re.I)


def _chave_semver(versao: str) -> tuple:
    limpa = versao.strip().lstrip("vV=").split("+")[0]
    nucleo, _, pre = limpa.partition("-")
    numeros = [int(n) if n.isdigit() else 0 for n in re.split(r"\.", nucleo)][:6]
    numeros += [0] * (6 - len(numeros))
    identificadores = tuple((0, int(p), "") if p.isdigit() else (1, 0, p.lower()) for p in pre.split(".")) if pre else ()
    return tuple(numeros), 0 if pre else 1, identificadores


def _chave_pep440(versao: str) -> tuple:
    achado = RE_PEP440.match(versao.strip())
    if not achado:
        return (0, (0,), 0, (0, 0), 0, 0)
    numeros = [int(n) for n in achado["num"].split(".")]
    while len(numeros) > 1 and numeros[-1] == 0:
        numeros.pop()
    fase = {"a": 0, "alpha": 0, "b": 1, "beta": 1}.get((achado["pre"] or "").lower(), 2)
    so_dev = achado["dev"] is not None and not achado["pre"] and achado["post"] is None
    pre = (-1, 0) if so_dev else (fase, int(achado["npre"] or 0)) if achado["pre"] else (9, 0)
    post = -1 if achado["post"] is None else int(achado["npost"] or achado["npost2"] or 0)
    dev = 10 ** 9 if achado["dev"] is None else int(achado["ndev"] or 0)
    return (int(achado["epoca"] or 0), tuple(numeros), 0, pre, post, dev)


def chave_versao(eco: str, versao: str) -> tuple:
    return _chave_pep440(versao) if eco == "PyPI" else _chave_semver(versao)


def _no_intervalo(eco: str, versao: str, eventos: list[dict]) -> tuple[bool, str]:
    """(afetada, versão que corrige) pela regra da OSV: percorre os eventos em ordem de versão."""
    alvo, afetada, corrige = chave_versao(eco, versao), False, ""
    def ordem(evento):
        tipo, valor = next(iter(evento.items()))
        minimo = valor == "0"
        return (0 if minimo else 1, () if minimo else chave_versao(eco, valor), 0 if tipo == "introduced" else 1)
    for evento in sorted(eventos, key=ordem):
        tipo, valor = next(iter(evento.items()))
        if tipo == "introduced":
            if valor == "0" or alvo >= chave_versao(eco, valor):
                afetada, corrige = True, ""
        elif tipo == "fixed":
            if alvo >= chave_versao(eco, valor):
                afetada = False
            elif afetada and not corrige:
                corrige = valor
        elif tipo == "last_affected" and alvo > chave_versao(eco, valor):
            afetada = False
    return afetada, corrige


def avaliar_afetado(eco: str, versao: str, intervalos: str, versoes: str) -> tuple[bool, str]:
    exatas = json.loads(versoes) if versoes else []
    if exatas and any(chave_versao(eco, v) == chave_versao(eco, versao) for v in exatas):
        return True, ""
    for eventos in json.loads(intervalos or "[]"):
        afetada, corrige = _no_intervalo(eco, versao, eventos)
        if afetada:
            return True, corrige
    return False, ""


# ---------------------------------------------------------------- consultar

ORDEM_SEVERIDADE = {"critica": 0, "alta": 1, "media": 2, "": 2, "baixa": 3}


def vulnerabilidades(con: sqlite3.Connection, eco: str, pacote: str, versao: str) -> list[dict]:
    """O que se sabe de `pacote@versao`, já sem repetição (o mesmo CVE sai pela GHSA e pela PYSEC), pior primeiro."""
    nome, achados = nome_pacote(eco, pacote), {}
    for linha in con.execute("SELECT id, intervalos, versoes FROM malicioso WHERE eco = ? AND pacote = ?", (eco, nome)):
        if avaliar_afetado(eco, versao, linha["intervalos"], linha["versoes"])[0]:
            return [{"id": linha["id"], "cve": "", "severidade": "critica", "resumo": "PACOTE MALICIOSO: publicado para "
                     "roubar credencial ou abrir porta na máquina que instala", "corrigida": "", "malicioso": True, "cwes": "CWE-506",
                     "kev": "", "epss": None, "publicado": ""}]
    for linha in con.execute("SELECT v.*, a.intervalos, a.versoes FROM afetado a JOIN vuln v ON v.id = a.id "
                             "WHERE a.eco = ? AND a.pacote = ?", (eco, nome)):
        afetada, corrige = avaliar_afetado(eco, versao, linha["intervalos"], linha["versoes"])
        if not afetada:
            continue
        chave = linha["cve"] or linha["id"]
        kev = con.execute("SELECT incluido, resgate FROM kev WHERE cve = ?", (linha["cve"],)).fetchone()
        nota = con.execute("SELECT nota FROM epss WHERE cve = ?", (linha["cve"],)).fetchone()
        novo = {"id": linha["id"], "cve": linha["cve"], "severidade": linha["severidade"], "resumo": linha["resumo"],
                "corrigida": corrige, "malicioso": False, "cwes": linha["cwes"], "kev": kev["incluido"] if kev else "",
                "epss": nota["nota"] if nota else None, "publicado": linha["publicado"]}
        velho = achados.get(chave)
        if velho is None:
            achados[chave] = novo
        else:  # a GHSA traz severidade e CWE; a PYSEC, às vezes, só o intervalo
            for campo, valor in novo.items():
                velho[campo] = velho[campo] or valor
    return sorted(achados.values(), key=lambda v: (not v["kev"], ORDEM_SEVERIDADE.get(v["severidade"], 2), v["id"]))


def maior_correcao(eco: str, achados: list[dict]) -> str:
    """A menor versão que resolve todos: o máximo das primeiras correções. Vazio se alguma não tem correção."""
    if not achados or any(not v["corrigida"] for v in achados):
        return ""
    return max((v["corrigida"] for v in achados), key=lambda x: chave_versao(eco, x))


def suporte_dotnet(con: sqlite3.Connection, canal: str, hoje: date | None = None) -> dict | None:
    """{canal, fim, vencido, ultima} de `net8.0`/`8.0`; None quando a base não conhece."""
    linha = con.execute("SELECT * FROM dotnet WHERE canal = ?", (canal,)).fetchone()
    if linha is None:
        return None
    fim = _data(linha["fim"])
    return {"canal": canal, "fim": linha["fim"], "ultima": linha["ultima"], "tipo": linha["tipo"],
            "vencido": linha["fase"] == "eol" or (fim is not None and fim < (hoje or date.today()))}


def cves_do_runtime(con: sqlite3.Connection, canal: str, versao: str) -> list[str]:
    """CVEs corrigidas no canal DEPOIS de `versao` (runtime ou SDK): o que falta nesta máquina ou imagem."""
    linhas = con.execute("SELECT versao, sdks, cves FROM dotnet_versao WHERE canal = ?", (canal,)).fetchall()
    atual = next((r["versao"] for r in linhas if versao in r["sdks"].split()), versao)
    chave = _chave_semver(atual)
    return sorted({c for r in linhas if _chave_semver(r["versao"]) > chave for c in r["cves"].split()})


def suporte_node(con: sqlite3.Connection, maior: str, hoje: date | None = None) -> dict | None:
    linha = con.execute("SELECT * FROM node WHERE canal = ?", (maior,)).fetchone()
    if linha is None:
        return None
    fim = _data(linha["fim"])
    return {"canal": maior, "fim": linha["fim"], "vencido": fim is not None and fim < (hoje or date.today())}


def suporte_de(con: sqlite3.Connection, produto: str, versao: str, hoje: date | None = None) -> dict | None:
    """{ciclo, fim, vencido} de `postgresql` 12.7, `debian` buster, `mssqlserver` 2019. Etiqueta que flutua (`redis:7`) vale pelo
    ciclo mais novo que ela cobre."""
    try:
        linhas = [dict(r) for r in con.execute("SELECT * FROM suporte WHERE produto = ?", (produto,))]
    except sqlite3.OperationalError:
        return None  # base baixada antes desta fonte existir: entra na próxima atualização
    alvo = versao.lower().lstrip("v")
    exatas = [r for r in linhas if alvo == r["ciclo"] or alvo.startswith((r["ciclo"] + ".", r["ciclo"] + "-")) or alvo in r["codinome"].split()
              or re.match(rf"{re.escape(alvo)}\b", r["rotulo"])]
    cobertas = [r for r in linhas if r["ciclo"].startswith(alvo + ".")]
    if not exatas and not cobertas:
        return None
    r = max(exatas, key=lambda x: (len(x["ciclo"].split("-")[0]), x["fim"])) if exatas else max(cobertas, key=lambda x: (not x["vencido"] and not x["fim"], x["fim"]))
    fim = _data(r["fim"])
    return {"ciclo": r["ciclo"], "fim": r["fim"], "vencido": bool(r["vencido"]) or (fim is not None and fim < (hoje or date.today()))}


def exploradas_por_pacote(con: sqlite3.Connection) -> dict[tuple[str, str], list[dict]]:
    """{(ecossistema, pacote): falhas que a CISA registrou como exploradas}. São poucas: cruzar com tudo o que os repositórios
    usam é uma consulta a dicionário."""
    mapa: dict[tuple[str, str], list[dict]] = {}
    for r in con.execute("SELECT k.cve, k.nome, k.incluido, k.resgate, a.eco, a.pacote, a.intervalos, a.versoes FROM kev k JOIN vuln v ON v.cve = k.cve JOIN afetado a ON a.id = v.id"):
        mapa.setdefault((r["eco"], r["pacote"]), []).append(dict(r))
    return mapa


def marca_da_base() -> str:
    """Muda quando a base passa a responder outra coisa: a atualização do mês, ou uma falha explorada que entrou no meio dele."""
    if not arquivo_base().is_file():
        return ""
    with contextlib.closing(abrir()) as con:
        partes = con.execute("SELECT (SELECT count(*) FROM kev), (SELECT max(incluido) FROM kev), (SELECT count(*) FROM vuln)").fetchone()
    return "|".join(map(str, (*partes, ler_estado().get("atualizado_em"))))


# A plataforma pelo nome com que a CISA a registra: o pacote não mostra, e um item pode ser das duas
DA_PLATAFORMA = {"iis": re.compile(r"(?i)^Microsoft\b.*(?:\.NET Framework|\bASP\.NET\b(?! Core)|Internet Information|\bIIS\b)"),
                 "dotnet": re.compile(r"(?i)^Microsoft\b.*(?:\bASP\.NET Core\b|(?<!ASP)\.NET Core\b|(?<!ASP)\.NET\b(?! (?:Core|Framework)\b))")}


def exploradas_na_plataforma(con: sqlite3.Connection, qual: str, hoje: date | None = None, dias: int = 365) -> list[dict]:
    """Falhas do .NET Framework e do IIS (`iis`) ou do .NET moderno (`dotnet`) que a CISA registrou como exploradas no último ano,
    a mais nova primeiro. A correção é a atualização do servidor ou da imagem, e o código não mostra se ela foi instalada."""
    desde = f"{(hoje or date.today()) - timedelta(days=dias):%Y-%m-%d}"
    return [dict(r) for r in con.execute("SELECT * FROM kev WHERE incluido >= ? ORDER BY incluido DESC, cve DESC", (desde,)) if DA_PLATAFORMA[qual].search(r["nome"])]


def descrever_cwe(con: sqlite3.Connection, numero: int) -> dict | None:
    linha = con.execute("SELECT * FROM cwe WHERE id = ?", (numero,)).fetchone()
    return dict(linha) if linha else None


def categorias_do_cwe(con: sqlite3.Connection, numero: int) -> list[str]:
    return [f"{r['codigo']} {r['titulo']}" for r in con.execute(
        "SELECT c.codigo, c.titulo FROM cwe_categoria x JOIN categoria c ON c.lista = x.lista AND c.codigo = x.codigo "
        "WHERE x.cwe = ? ORDER BY c.lista DESC, c.codigo", (numero,))]


def resumo_do_estado(hoje: date | None = None) -> list[str]:
    estado, hoje = ler_estado(), hoje or date.today()
    ultima = _data(estado.get("atualizado_em"))
    linhas = [f"base de segurança: {arquivo_base()}",
              "situação: " + ("em dia" if not vencida(estado, hoje) else "VENCIDA" if ultima else "NUNCA BAIXADA")
              + (f" (última atualização completa: {ultima:%d/%m/%Y})" if ultima else "")]
    if adiada_hoje(estado, hoje):
        linhas.append(f"adiada hoje por {estado['adiado'].get('quem')}: o pedido volta amanhã")
    exploradas = ler_json(arquivo_exploradas())
    if exploradas:
        em = _momento(exploradas.get("em"))
        linhas.append("falhas exploradas (CISA), baixada sozinha: " + (f"conferida em {em:%d/%m/%Y às %H:%M}" if em else "nunca conferida")
                      + (f" · a última tentativa falhou: {exploradas['erro']}" if exploradas.get("erro") else ""))
    for nome, info in sorted((estado.get("fontes") or {}).items()):
        linhas.append(f"- {nome}: {info.get('itens', 0)} itens de {info.get('em', '—')}"
                      + (f" · última tentativa falhou: {info.get('erro')}" if info.get("situacao") != "ok" else ""))
    return linhas


if __name__ == "__main__":
    print("\n".join(resumo_do_estado()))
    sys.exit(0)
