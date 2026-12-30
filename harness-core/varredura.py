#!/usr/bin/env python3
"""Varredura de um repositório inteiro: acha os repositórios raiz de uma pasta, lê cada arquivo uma vez e cruza o que viu.

Achado isolado engana. Um template montado com texto de parâmetro pode nunca receber entrada de fora, e um endpoint sem
login pode só devolver a versão. O que decide é o caminho entre os dois, e é isso que `varrer` procura: junta portas, grafo
de chamadas, configuração, dependências e histórico do git, e devolve um `Resultado` com a gravidade já ajustada pela
exposição.

Só lê. Nada é gravado no repositório varrido e nenhum código dele é executado. O git roda com monitor, hooks, conversores e
conferência de assinatura desligados, porque a configuração local de um clone pode mandar o git executar um programa.
"""
from __future__ import annotations

import contextlib
import functools
import os
import re
import sqlite3
import subprocess
import time
import traceback
from collections import Counter, OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath

import dependencias_codigo
import fragilidades_agente
import fragilidades_config
import fragilidades_cs
import fragilidades_py
import fragilidades_web
import portas_cs
from alcance_cs import Alcance
from arquitetura import _props_herdadas, plataforma_do_projeto
from fragilidades import (ALCANCAM, CANDIDATO, DESCONHECIDA, ENTRADA, EXECUTAM, PARAMETRO, PROVADO, REGRAS, Achado, dar_chaves, de_teste, marcar,
                          mascarar, ordem, pior, rebaixar)
from portas_cs import PROTEGIDO, ColetaCs, Porta

GIT = ("git", "--no-pager", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-c", "log.showSignature=false")
PASTAS_DE_WORKTREE = {"wt", "wts", "worktree", "worktrees", ".worktrees", ".wt", ".wts"}
PASTAS_SEM_REPOSITORIO = {"node_modules", "bin", "obj", "dist", "packages", "vendor", "venv", ".venv", "__pycache__", "$recycle.bin", "system volume information",
                          "windows", "program files", "program files (x86)", "programdata", "appdata"}
RE_DO_HARNESS = re.compile(r"^(?:\.harness|\.kiro|\.claude|\.cursor|\.specify)/|^(?:CLAUDE|AGENTS)\.md$")
RE_GERADO = re.compile(r"(?i)(?:^|/)(?:migrations|obj|bin|generated|connected services|service references)/|\.(?:g|g\.i|designer|generated)\.cs$|modelsnapshot\.cs$|(?:^|/)reference\.cs$")
SEM_LEITOR = {".vb": "VB.NET", ".fs": "F#", ".java": "Java", ".kt": "Kotlin", ".php": "PHP", ".go": "Go", ".rb": "Ruby", ".swift": "Swift", ".dart": "Dart", ".scala": "Scala", ".rs": "Rust",
              ".cpp": "C++", ".c": "C", ".pas": "Delphi", ".cls": "VB6", ".bas": "VB6", ".frm": "VB6", ".pks": "PL/SQL", ".pkb": "PL/SQL"}
LINGUAS = {".cs": "C#", ".cshtml": "Razor", ".razor": "Razor", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".vue": "Vue",
           ".html": "HTML", ".aspx": "ASP.NET clássico", ".ascx": "ASP.NET clássico", ".py": "Python", ".sql": "SQL", ".tf": "Terraform", ".yml": "YAML", ".yaml": "YAML"}
RE_CLIENTE = re.compile(r"(?i)<Use(?:Maui|WPF|WindowsForms)>\s*true|Microsoft\.NET\.Sdk\.BlazorWebAssembly|Xamarin\.(?:Forms|Android|iOS)|<OutputType>\s*WinExe")
SO_DE_SERVIDOR = {"requisicao-para-url-de-entrada", "regex-catastrofica", "caminho-de-entrada", "limite-desligado"}
IMPLICITOS = frozenset({"System", "System.Collections.Generic", "System.IO", "System.Linq", "System.Net.Http", "System.Threading", "System.Threading.Tasks"})
IMPLICITOS_DA_WEB = IMPLICITOS | {"System.Net.Http.Json", "Microsoft.AspNetCore.Builder", "Microsoft.AspNetCore.Hosting", "Microsoft.AspNetCore.Http", "Microsoft.AspNetCore.Routing",
                                  "Microsoft.Extensions.Configuration", "Microsoft.Extensions.DependencyInjection", "Microsoft.Extensions.Hosting", "Microsoft.Extensions.Logging"}
# alcançadas sem login, viram críticas; as outras duas listas sobem um degrau
CRITICAS_SE_ABERTAS = (EXECUTAM | ALCANCAM) - {"upload-sem-controle"}
ALTAS_SE_ABERTAS = {"upload-sem-controle", "email-de-entrada", "escrita-em-massa", "html-sem-escape", "nuvem-aberta", "resposta-com-dado-sensivel"}
SEGUIR = CRITICAS_SE_ABERTAS | ALTAS_SE_ABERTAS | {"redirecionamento-aberto", "regex-catastrofica", "html-para-documento"}
# saída em JSON escapa a quebra de linha e o código de cor: não há linha a forjar
RE_LOG_EM_JSON = re.compile(r"AddJsonConsole|CompactJsonFormatter|\bJsonFormatter\b|EcsTextFormatter|FormatterName[\"']?\s*:\s*[\"']json|format\.json\(\)|['\"](?:nestjs-)?pino['\"]|['\"]bunyan['\"]|"
                            r"pythonjsonlogger|JSONRenderer")
ANCORAS_DO_LOG_EM_JSON = ("JsonConsole", "JsonFormatter", "TextFormatter", "FormatterName", "format.json", "pino", "bunyan", "pythonjsonlogger", "JSONRenderer")
RE_IDENTIFICA = re.compile(r"(?i)^(?:id|\w+id|codigo|numero|cpf|cnpj|documento|guid|uuid|protocolo|chave)$")


def _identidade(nome: str, remoto: str) -> str:
    """A mesma para todo clone do repositório: é a chave dos vereditos, da ficha e da comparação com a varredura anterior."""
    return re.sub(r"^(?:\w+://|[\w.-]+@)|\.git$", "", remoto).replace(":", "/").lower() or nome.lower()


@dataclass
class Repositorio:
    raiz: Path
    nome: str
    remoto: str = ""          # endereço sem usuário nem senha
    credencial: str = ""      # senha ou token gravado no endereço do remoto

    @property
    def identidade(self) -> str:
        return _identidade(self.nome, self.remoto)


@dataclass
class Resultado:
    nome: str
    raiz: str
    remoto: str = ""
    ramo: str = ""
    commit: str = ""
    arquivos: int = 0
    linguas: Counter = field(default_factory=Counter)
    achados: list[Achado] = field(default_factory=list)
    portas: list[Porta] = field(default_factory=list)
    sem_leitor: Counter = field(default_factory=Counter)
    falhou_ler: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    segundos: float = 0.0
    erro: str = ""
    usa: dict = field(default_factory=dict)  # dependencias_codigo.resumo: vai para a ficha do repositório

    @property
    def identidade(self) -> str:
        return _identidade(self.nome, self.remoto)


# ---------------------------------------------------------------- git e pasta
def _git(raiz: Path, *argumentos: str, prazo: int = 60) -> str | None:
    try:
        feito = subprocess.run([*GIT, "-C", str(raiz), *argumentos], capture_output=True, timeout=prazo, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    return feito.stdout.decode("utf-8", "replace") if feito.returncode == 0 else None


def _pasta_do_git(pasta: Path) -> Path:
    """No clone é o `.git`; no worktree o `.git` é um arquivo que aponta para a pasta do clone principal, onde está o `config`."""
    marca = pasta / ".git"
    try:
        if not marca.is_file():
            return marca
        propria = pasta / marca.read_text(encoding="utf-8", errors="replace").partition("gitdir:")[2].strip()
        comum = propria / "commondir"
        return (propria / comum.read_text(encoding="utf-8", errors="replace").strip()).resolve() if comum.is_file() else propria
    except OSError:
        return marca


def _remoto(do_git: Path) -> tuple[str, str]:
    """(endereço sem credencial, credencial) do `origin`, lido do arquivo: não precisa do git instalado."""
    try:
        texto = (do_git / "config").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", ""
    achado = re.search(r'\[remote "origin"\][^\[]*?\n\s*url\s*=\s*(\S+)', texto) or re.search(r"\n\s*url\s*=\s*(\S+)", texto)
    if not achado:
        return "", ""
    credencial = re.match(r"\w+://([^/@]*)@", achado.group(1))
    segredo = credencial.group(1).rpartition(":")[2] if credencial and (":" in credencial.group(1) or len(credencial.group(1)) >= 20) else ""
    return re.sub(r"(://)[^/@]*@", r"\1", achado.group(1)), segredo


def _e_o_harness(pasta: Path) -> bool:
    return (pasta / "harness-core" / "nucleo.json").is_file()


def repositorio(pasta: Path) -> Repositorio:
    """No worktree, nome e remoto são os do clone principal: o que se decidiu num lugar vale no outro."""
    do_git = _pasta_do_git(pasta)
    remoto, credencial = _remoto(do_git)
    dono = do_git.parent if do_git.name == ".git" else pasta
    return Repositorio(pasta, dono.resolve().name, remoto, credencial)


def repositorios(pasta: Path, profundidade: int = 4) -> tuple[list[Repositorio], list[tuple[str, str]]]:
    """(repositórios raiz da pasta, [(o que ficou de fora, motivo)]). Worktree, submódulo e segundo clone não são raiz."""
    achados, fora = [], []

    def descer(atual: Path, nivel: int) -> None:
        marca = atual / ".git"
        if marca.is_file():
            fora.append((str(atual), "worktree ou submódulo (o .git é um arquivo)"))
            return
        if marca.is_dir():
            if _e_o_harness(atual):
                fora.append((str(atual), "é o próprio harness"))
            else:
                achados.append(repositorio(atual))
            return
        if nivel >= profundidade:
            return
        try:
            filhas = sorted((e for e in os.scandir(atual) if e.is_dir(follow_symlinks=False)), key=lambda e: e.name.lower())
        except OSError as erro:
            fora.append((str(atual), f"sem acesso ({erro.__class__.__name__})"))
            return
        for filha in filhas:
            nome = filha.name.lower()
            if nome in PASTAS_DE_WORKTREE:
                fora.append((filha.path, "pasta de worktrees"))
            elif nome not in PASTAS_SEM_REPOSITORIO and not (nome.startswith(".") and not (Path(filha.path) / ".git").exists()):
                descer(Path(filha.path), nivel + 1)

    descer(pasta, 0)
    por_remoto: dict[str, list[Repositorio]] = defaultdict(list)
    for r in achados:
        por_remoto[re.sub(r"^(?:\w+://|[\w.-]+@)|\.git$", "", r.remoto).replace(":", "/").lower() or str(r.raiz)].append(r)
    raizes = []
    for clones in por_remoto.values():
        do_remoto = re.sub(r"\.git$", "", clones[0].remoto).rpartition("/")[2].lower()
        clones.sort(key=lambda r: (r.nome.lower() != do_remoto, len(r.raiz.parts), len(r.nome)))
        raizes.append(clones[0])
        fora += [(str(r.raiz), f"outro clone de {clones[0].nome}") for r in clones[1:]]
    return sorted(raizes, key=lambda r: r.nome.lower()), fora


def arquivos_de(raiz: Path) -> tuple[list[str], str]:
    """(caminhos relativos com `/`, aviso): o que o git conhece mais o que ainda não foi adicionado, sem o ignorado."""
    if (saida := _git(raiz, "ls-files", "-co", "--exclude-standard", "-z")) is not None:
        return sorted({a for a in saida.split("\0") if a}), ""
    lista = []
    for pasta, filhas, nomes in os.walk(raiz):
        filhas[:] = [f for f in filhas if f.lower() not in {"node_modules", "bin", "obj", "dist", ".git", ".vs", "venv", ".venv", "__pycache__"} and not (Path(pasta) / f / ".git").exists()]
        lista += [(Path(pasta) / n).relative_to(raiz).as_posix() for n in nomes]
    return sorted(lista), "o git não respondeu nesta pasta: a lista de arquivos veio do disco e pode incluir arquivo ignorado"


def o_que_usa(raiz: Path) -> dict:
    """Só as dependências, sem ler o código: rápido o bastante para a abertura da sessão."""
    return dependencias_codigo.resumo(dependencias_codigo.coletar(raiz, [a for a in arquivos_de(raiz)[0] if not RE_DO_HARNESS.match(a)]))


def _ler(caminho: Path) -> str | None:
    """Texto do arquivo, ou None para binário, enorme ou inacessível. Fonte antigo em Windows-1252 é lido como tal."""
    try:
        if caminho.stat().st_size > fragilidades_config.LIMITE_DE_TEXTO:
            return None
        bruto = caminho.read_bytes()
    except OSError:
        return None
    if bruto[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return bruto.decode("utf-16", "replace")
    if b"\0" in bruto[:4000]:
        return None
    try:
        return bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        return bruto.decode("cp1252", "replace")


def fotografia(raiz: Path, destino: Path, commit: str = "HEAD") -> list[str] | None:
    """Os arquivos do commit escritos em `destino`, sem tocar no índice nem na árvore e sem filtro do git. None sem commit."""
    lista = _git(raiz, "ls-tree", "-r", "-l", "-z", commit)
    if lista is None:
        return None
    alvos = []
    for linha in lista.split("\0"):
        dados, _, caminho = linha.partition("\t")
        partes = dados.split()
        if len(partes) == 4 and partes[1] == "blob" and partes[0] != "120000" and int(partes[3]) <= fragilidades_config.LIMITE_DE_TEXTO and fragilidades_config.interessa(caminho):
            alvos.append((partes[2], caminho))
    feito = subprocess.run([*GIT, "-C", str(raiz), "cat-file", "--batch"], input="".join(f"{sha}\n" for sha, _ in alvos).encode(), capture_output=True, timeout=300)
    posicao, bruto = 0, feito.stdout
    for _, caminho in alvos:
        fim = bruto.index(b"\n", posicao)
        tamanho = int(bruto[posicao:fim].split()[-1])
        arquivo = destino / caminho
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_bytes(bruto[fim + 1:fim + 1 + tamanho])
        posicao = fim + 2 + tamanho
    return sorted(caminho for _, caminho in alvos)


# ---------------------------------------------------------------- projetos .NET
@dataclass
class Projeto:
    arquivo: str
    pasta: str
    referencias: set[str] = field(default_factory=set)
    tfm: str = ""
    usings: frozenset[str] = frozenset()
    cliente: bool = False

    @property
    def nome(self) -> str:
        return PurePosixPath(self.arquivo).stem or "."


def _projetos(raiz: Path, arquivos: list[str]) -> dict[str, Projeto]:
    projetos = {}
    for rel in arquivos:
        if not rel.lower().endswith(".csproj") or (texto := _ler(raiz / rel)) is None:
            continue
        pasta, herdado = PurePosixPath(rel).parent, _props_herdadas(raiz / rel, raiz)
        referencias = {os.path.normpath(f"{pasta}/{r.replace(chr(92), '/')}").replace("\\", "/") for r in re.findall(r'ProjectReference\s+Include="([^"$]+)"', texto)}
        tfms = plataforma_do_projeto(texto, herdado)["tfms"]
        classico = re.search(r"<TargetFrameworkVersion>\s*v([\d.]+)", texto)
        usings = {u for u in re.findall(r'<Using\s+Include="([\w.]+)"', texto + herdado)}
        if re.search(r"<ImplicitUsings>\s*(?:enable|true)", texto + herdado, re.I):
            usings |= IMPLICITOS_DA_WEB if "Sdk.Web" in texto else IMPLICITOS
        projetos[rel] = Projeto(rel, "" if str(pasta) == "." else str(pasta), referencias, tfms[0] if tfms else f"net{classico.group(1).replace('.', '')}" if classico else "",
                                frozenset(usings), bool(RE_CLIENTE.search(texto)))
    return projetos


def _projeto_de(rel: str, por_pasta: dict[str, str]) -> str:
    pasta = str(PurePosixPath(rel).parent)
    while pasta not in (".", ""):
        if pasta in por_pasta:
            return por_pasta[pasta]
        pasta = str(PurePosixPath(pasta).parent)
    return por_pasta.get("", "")


# ---------------------------------------------------------------- C#: portas, grafo e exposição
class _LeitorDeCs:
    """Parse sob demanda dos arquivos que o caminho atravessa, com os últimos em memória."""

    def __init__(self, raiz: Path, projeto_de, limite: int = 160):
        self.raiz, self.projeto_de, self.limite, self.guardados, self.codigos = raiz, projeto_de, limite, OrderedDict(), {}

    def __call__(self, rel: str) -> fragilidades_cs.FonteCs:
        if rel in self.guardados:
            self.guardados.move_to_end(rel)
        else:
            p = self.projeto_de(rel)
            self.guardados[rel] = fragilidades_cs.FonteCs(rel, _ler(self.raiz / rel) or "", p.usings, p.tfm)
            if len(self.guardados) > self.limite:
                self.guardados.popitem(last=False)
        return self.guardados[rel]

    def codigo(self, rel: str) -> str:
        """O texto sem comentários. Cabe guardar o de todos: quem só procura uma palavra não precisa da árvore."""
        if rel not in self.codigos:
            self.codigos[rel] = self(rel).codigo
        return self.codigos[rel]


@contextlib.contextmanager
def _sem_derrubar(resultado: Resultado, rel: str):
    """O arquivo que o leitor não entende fica anotado, e a varredura segue com os outros."""
    try:
        yield
    except (RecursionError, ValueError, AttributeError, TypeError, KeyError, IndexError) as erro:
        resultado.falhou_ler.append(f"{rel} ({erro.__class__.__name__}: {erro})"[:200])


@contextlib.contextmanager
def _etapa(resultado: Resultado, nome: str):
    """A etapa que quebra não leva as seguintes; o nome dela vai para o relatório."""
    try:
        yield
    except Exception as erro:
        onde = traceback.extract_tb(erro.__traceback__)[-1]
        resultado.erro = "; ".join(filter(None, [resultado.erro, f"{nome}: {erro.__class__.__name__}: {erro} ({Path(onde.filename).name}:{onde.lineno})"]))


def _csharp(raiz: Path, arquivos: list[str], textos_cs: list[str], resultado: Resultado) -> None:
    projetos = _projetos(raiz, arquivos)
    por_pasta = {p.pasta: rel for rel, p in projetos.items()}
    vazio = Projeto("", "")
    projeto_de = lambda rel: projetos.get(_projeto_de(rel, por_pasta), vazio)
    globais: dict[str, set[str]] = defaultdict(set)
    for rel in textos_cs:
        nome = PurePosixPath(rel).name.lower()
        if "using" in nome or "import" in nome or nome in ("program.cs", "startup.cs"):
            globais[projeto_de(rel).arquivo] |= set(re.findall(r"^\s*global\s+using\s+(?:static\s+)?([\w.]+)\s*;", _ler(raiz / rel) or "", re.M))
    for rel, novos in globais.items():
        if rel in projetos:
            projetos[rel].usings |= novos
    leitor = _LeitorDeCs(raiz, projeto_de)
    coletas: dict[str, list[ColetaCs]] = defaultdict(list)
    achados: list[Achado] = []
    for rel in textos_cs:
        if de_teste(rel) or RE_GERADO.search(rel):
            continue
        with _sem_derrubar(resultado, rel):
            texto, projeto = _ler(raiz / rel) or "", projeto_de(rel)
            fonte = fragilidades_cs.FonteCs(rel, texto, projeto.usings, projeto.tfm)
            novos = fragilidades_cs.analisar(rel, texto, fonte=fonte)
            achados += [a for a in novos if not (projeto.cliente and a.regra in SO_DE_SERVIDOR)]
            coletas[projeto.arquivo].append(portas_cs.coletar(fonte))
            leitor.codigos[rel] = fonte.codigo
    if not coletas:
        return
    juntas = [c for lista in coletas.values() for c in lista]
    entidades, sensiveis, classes, tratam = set(), {}, {}, defaultdict(set)
    for c in juntas:
        entidades |= c.entidades
        sensiveis.update(c.sensiveis)
        for nome, (atributos, bases) in c.classes.items():
            antes = classes.get(nome, ([], []))
            classes[nome] = (antes[0] + atributos, antes[1] + bases)
        for mensagem, donos in c.tratam.items():
            tratam[mensagem] |= donos
    resolvidos = portas_cs.resolver(coletas, {rel: p.referencias & set(coletas) for rel, p in projetos.items()})
    portas = [p for lista, _ in resolvidos.values() for p in lista if not de_teste(p.arquivo)]
    alcance = Alcance([m for c in juntas for m in c.metodos], classes, tratam, portas, leitor)
    confirma_noutro_lugar = functools.cache(lambda: any(portas_cs.confirma_o_pagamento(leitor.codigo(a)) for a in {m.arquivo for m in alcance.metodos} if not de_teste(a)))
    for p in portas:
        if p.recebe_aviso:
            with _sem_derrubar(resultado, p.arquivo):
                portas_cs.conferir_aviso(p, alcance.texto_alcancado(p), confirma_noutro_lugar)
    com_portas = sorted({p.arquivo for p in portas})
    for rel in com_portas:
        with _sem_derrubar(resultado, rel):
            achados += fragilidades_cs._dono_da_escrita(leitor(rel), entidades)
    for a in achados:
        if a.regra in SEGUIR:
            with _sem_derrubar(resultado, a.arquivo):  # sem o caminho, o achado continua valendo
                _expor(a, alcance.caminhos(a), bool(portas))
    com_filtro = any(c.filtro_de_dono for c in juntas)
    for rel, (do_projeto, fatos) in resolvidos.items():
        nome = projetos[rel].nome if rel in projetos else resultado.nome
        achados += portas_cs.avaliar(nome, do_projeto, fatos, entidades, sensiveis)
        if not com_filtro:
            achados += _objeto_sem_dono(nome, do_projeto, alcance)
    resultado.achados += achados
    resultado.portas += [p for p in portas if p.tipo != "fixo"]


def _expor(a: Achado, caminhos: list, tem_portas: bool) -> None:
    """Ajusta gravidade e certeza pelo caminho entre a porta e o trecho, e escreve a cadeia para o relatório."""
    if not caminhos:
        if tem_portas and a.regra in CRITICAS_SE_ABERTAS and DESCONHECIDA <= a.origem <= PARAMETRO:
            a.gravidade = rebaixar(a.gravidade)
            a.detalhe += " Nenhum endpoint do código chega aqui: confira job, fila ou outro repositório."
        return
    melhor = next((c for c in caminhos if c.provado and c.porta.aberta), None) or next((c for c in caminhos if c.provado), None) or \
        next((c for c in caminhos if c.porta.aberta), caminhos[0])
    a.portas = list(dict.fromkeys(c.porta.assinatura for c in caminhos if c.provado == melhor.provado and c.porta.aberta == melhor.porta.aberta))
    a.caminho = [f"{melhor.porta.assinatura} ({melhor.porta.acesso})", *(melhor.passos or (melhor.porta.nome,))]
    if a.regra not in {r for c in caminhos for r in c.porta.alcanca}:
        for c in caminhos:
            if c.porta.aberta:
                c.porta.alcanca.append(a.regra)
    if not melhor.provado:
        return
    a.certeza, base = PROVADO, REGRAS[a.regra].gravidade
    if melhor.porta.aberta:
        a.gravidade = "critica" if a.regra in CRITICAS_SE_ABERTAS else pior(a.gravidade, "alta") if a.regra in ALTAS_SE_ABERTAS else pior(a.gravidade, base)
    elif a.regra in EXECUTAM | ALCANCAM:
        a.gravidade = pior(a.gravidade, base)


def _objeto_sem_dono(projeto: str, portas: list[Porta], alcance: Alcance) -> list[Achado]:
    """Endpoint com login que recebe id e não consulta quem é o usuário em nenhum método que alcança (IDOR)."""
    suspeitas = []
    for p in portas:
        if p.acesso != PROTEGIDO or p.tipo != "endpoint" or re.search(r"Roles|Policy|Permiss|Scope|Admin", p.motivo):
            continue
        if not (any(RE_IDENTIFICA.match(x) for x in p.parametros) or re.search(r"\{\*?(?:id|\w+id|cpf|cnpj|codigo|documento)\b", p.rota, re.I)):
            continue
        metodos = alcance.alcancados(p)
        if metodos and not any(alcance.metodos[i].fala_do_usuario for i in metodos):
            suspeitas.append(p)
    if not suspeitas:
        return []
    lista = "; ".join(p.assinatura for p in suspeitas[:10]) + (f"; e mais {len(suspeitas) - 10}" if len(suspeitas) > 10 else "")
    return [Achado("objeto-sem-dono", suspeitas[0].arquivo, suspeitas[0].linha, f"{projeto}: {lista}",
                   f"{len(suspeitas)} endpoint(s) com login recebem id e nenhum método que eles alcançam olha quem é o usuário. Entre com uma conta e peça o id de outra: se vier, é falha.",
                   CANDIDATO, "alta" if any(p.verbo != "GET" for p in suspeitas) else "media", portas=[p.assinatura for p in suspeitas])]


# ---------------------------------------------------------------- Node e Python: ligação pela função
def _expor_por_funcao(achados: list[Achado], portas: list[Porta]) -> None:
    """Fora do C# não há grafo: vale o trecho dentro da rota ou dentro da função que a rota nomeia."""
    por_nome: dict[str, list[Porta]] = defaultdict(list)
    por_arquivo: dict[str, list[Porta]] = defaultdict(list)
    for p in portas:
        por_arquivo[p.arquivo].append(p)
        for nome in {p.nome, *p.grupo.split()}:
            por_nome[nome].append(p)
    for a in achados:
        ligadas = [p for p in por_arquivo.get(a.arquivo, []) if p.linha <= a.linha <= max(p.linha_final, p.linha)] or \
            [p for p in por_nome.get(a.funcao, []) if a.funcao and a.funcao not in ("função", "handler", "index", "default")]
        if not ligadas or a.regra not in SEGUIR:
            continue
        porta = next((p for p in ligadas if p.aberta), ligadas[0])
        a.portas = list(dict.fromkeys(p.assinatura for p in ligadas if p.aberta == porta.aberta))
        a.caminho = [f"{porta.assinatura} ({porta.acesso})", a.funcao or porta.nome]
        if porta.aberta and a.regra not in porta.alcanca:
            porta.alcanca.append(a.regra)
        if a.origem == ENTRADA and porta.aberta:
            a.gravidade = "critica" if a.regra in CRITICAS_SE_ABERTAS else pior(a.gravidade, "alta") if a.regra in ALTAS_SE_ABERTAS else a.gravidade


def _avaliar_rotas(portas: list[Porta], nome: str) -> list[Achado]:
    """Rotas de Node e Python sem proteção à vista. A decisão pode estar em outro arquivo: fica como candidato."""
    abertas = [p for p in portas if p.acesso == portas_cs.ANONIMO and portas_cs.RE_ALTERA.match(p.verbo.replace("ANY", "POST")) and
               not portas_cs.RE_PORTA_DE_LOGIN.search(p.rota + p.nome) and not portas_cs.RE_PORTA_INOFENSIVA.search(p.rota) and not portas_cs.RE_PORTA_DE_AVISO.search(p.rota + p.nome)]
    por_arquivo: dict[str, list[Porta]] = defaultdict(list)
    for p in abertas:
        por_arquivo[p.arquivo].append(p)
    achados = []
    for arquivo, grupo in por_arquivo.items():
        lista = "; ".join(p.assinatura for p in grupo[:8]) + (f"; e mais {len(grupo) - 8}" if len(grupo) > 8 else "")
        achados.append(Achado("endpoint-sem-autenticacao", arquivo, grupo[0].linha, f"{nome}: {lista}", f"{len(grupo)} rota(s) que alteram dado sem middleware de login à vista; "
                              "confira o que é aplicado antes delas.", CANDIDATO, "alta", portas=[p.assinatura for p in grupo]))
    avisos = [p for p in portas if p.recebe_aviso and (p.aberta or p.confere_assinatura)]
    return achados + [a for p in avisos[:20] for a in portas_cs.avaliar_aviso(p, "Recebe aviso de fora e não vi a assinatura ser conferida neste arquivo.")]


# ---------------------------------------------------------------- histórico do git
_ANCORAS = re.compile("|".join(sorted({re.escape(a) for ancoras, *_ in fragilidades_config.CREDENCIAIS for a in ancoras} | {
    "PRIVATE KEY", "://", *(f"(?i:{p})" for p in ("password", "senha", "pwd", "secret", "token", "api_?key", "chave", "credential"))})))
_FORA_DO_HISTORICO = tuple(f":(exclude,glob)**/{p}" for p in ("*.lock", "package-lock.json", "packages.lock.json", "pnpm-lock.yaml", "yarn.lock", "*.min.js", "*.map", "*.svg", "*.csproj",
                                                               "node_modules/**", "wwwroot/lib/**", "*.designer.cs", "*.Designer.cs"))


def historico(raiz: Path, atuais: set[str], prazo: float) -> tuple[list[Achado], str]:
    """Credencial que já saiu do código e continua no histórico. `atuais`: marcas das que ainda estão no código."""
    comando = [*GIT, "-C", str(raiz), "log", "--all", "--no-ext-diff", "--no-textconv", "--no-color", "-p", "-U0", "--diff-filter=AM", "--format=%x00%h %as", "--", ".", *_FORA_DO_HISTORICO]
    try:
        processo = subprocess.Popen(comando, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"})
    except OSError:
        return [], "histórico do git não lido: o git não está instalado"
    fim, commit, dia, arquivo, pendente, vistos, achados, cortado = time.monotonic() + prazo, "", "", "", "", set(), {}, False
    try:
        for numero, bruta in enumerate(processo.stdout):
            if numero % 2000 == 0 and time.monotonic() > fim:
                cortado = True
                break
            if bruta[:1] == b"\0":
                commit, _, dia = bruta[1:].decode("utf-8", "replace").strip().partition(" ")
            elif bruta[:4] == b"+++ ":
                arquivo = bruta[6:].decode("utf-8", "replace").strip().strip('"')
            elif bruta[:1] == b"+" and len(bruta) < 4000:
                linha, pendente = pendente + bruta[1:].decode("utf-8", "replace"), ""
                if not _ANCORAS.search(linha) or linha in vistos:
                    continue
                if fragilidades_config.chave_sem_corpo(linha) and len(linha) < 200:
                    pendente = linha
                    continue
                vistos.add(linha)
                if de_teste(arquivo) or fragilidades_config.RE_DOCUMENTO.search(arquivo) or RE_DO_HARNESS.match(arquivo):
                    continue
                for nome, mascarado, gravidade, marca in fragilidades_config.segredos_de_linha(linha, arquivo):
                    if marca not in atuais:
                        achados[marca] = (nome, mascarado, gravidade, arquivo, commit, dia)  # o log vem do mais novo para o mais velho: fica o commit que criou
    finally:
        processo.kill()
        processo.stdout.close()
        processo.wait()
    lista = [Achado("segredo-no-codigo", arquivo, 0, f"{nome}: {mascarado}", f"{nome} saiu do código e continua no histórico: gravada em {'/'.join(reversed(dia.split('-')))} (commit {commit}). "
                    "Quem tem um clone tem a credencial: confira se foi revogada.", PROVADO, gravidade, marca=marca)
             for marca, (nome, mascarado, gravidade, arquivo, commit, dia) in achados.items()]
    return lista, f"histórico do git lido só até {'/'.join(reversed(dia.split('-')))} (prazo de {prazo:.0f} s): rode de novo com --historico-segundos maior" if cortado and dia else ""


# ---------------------------------------------------------------- um repositório
def _um_log_forjado_so(resultado: Resultado, em_json: bool) -> None:
    """O conserto é um só por aplicação, o formato da saída: um achado aponta, os outros arquivos entram na conta."""
    forjados = sorted((a for a in resultado.achados if a.regra == "log-forjado"), key=lambda a: (a.arquivo, a.linha))
    if forjados and (em_json or len(forjados) > 1):
        resultado.achados = [a for a in resultado.achados if a.regra != "log-forjado"]
    if len(forjados) > 1 and not em_json:
        forjados[0].detalhe += f" Mais {len(forjados) - 1} arquivo(s) fazem o mesmo, e o conserto é um só: o formato da saída."
        resultado.achados.append(forjados[0])


def varrer(repo: Repositorio, con: sqlite3.Connection | None, prazo_do_historico: float = 0, hoje: date | None = None, arquivos: list[str] | None = None) -> Resultado:
    inicio, raiz = time.monotonic(), repo.raiz
    resultado = Resultado(repo.nome, str(raiz), repo.remoto)
    with _etapa(resultado, "leitura"):  # um repositório estranho não pode derrubar a varredura dos outros
        _varrer(repo, raiz, con, prazo_do_historico, hoje or date.today(), resultado, arquivos)
    dar_chaves(resultado.achados)
    resultado.achados.sort(key=ordem)
    resultado.segundos = round(time.monotonic() - inicio, 1)
    return resultado


def _varrer(repo: Repositorio, raiz: Path, con, prazo_do_historico: float, hoje: date, resultado: Resultado, arquivos: list[str] | None) -> None:
    resultado.ramo = (_git(raiz, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    resultado.commit = (_git(raiz, "log", "-1", "--format=%h de %as") or "").strip()
    arquivos, aviso = (arquivos, "") if arquivos is not None else arquivos_de(raiz)
    for rel in arquivos:  # antes do corte abaixo: `.claude/`, `.cursor/` e `.kiro/` saem do resto, mas mandam no agente
        if fragilidades_agente.interessa(rel) and (texto := _ler(raiz / rel)) is not None:
            with _sem_derrubar(resultado, rel):
                resultado.achados += fragilidades_agente.analisar(rel, texto) + (fragilidades_config.segredos(rel, texto) if RE_DO_HARNESS.match(rel) else [])
    arquivos = [a for a in arquivos if not RE_DO_HARNESS.match(a)]
    resultado.avisos += [aviso] if aviso else []
    if repo.credencial:
        resultado.achados.append(Achado("segredo-no-codigo", ".git/config", 1, f"origin com credencial {mascarar(repo.credencial)}", "Token ou senha no endereço do remoto desta máquina: quem lê a "
                                        "pasta entra no repositório. Revogue e use o gerenciador de credenciais do git.", PROVADO, "alta", marca=marcar(repo.credencial)))
    codigo_cs, fora_do_cs, rotas, log_em_json = [], [], [], False
    for rel in arquivos:
        if proibido := fragilidades_config.arquivo_proibido(rel):
            resultado.achados.append(proibido)
        extensao = PurePosixPath(rel).suffix.lower()
        if not fragilidades_config.interessa(rel) or not (raiz / rel).is_file() or (texto := _ler(raiz / rel)) is None:
            continue
        resultado.arquivos += 1
        log_em_json = log_em_json or (any(a in texto for a in ANCORAS_DO_LOG_EM_JSON) and bool(RE_LOG_EM_JSON.search(texto)))
        if lingua := LINGUAS.get(extensao):
            resultado.linguas[lingua] += 1
        elif lingua := SEM_LEITOR.get(extensao):
            resultado.sem_leitor[lingua] += 1
        with _sem_derrubar(resultado, rel):
            resultado.achados += fragilidades_config.analisar(rel, texto)
            if not fragilidades_agente.interessa(rel):
                resultado.achados += fragilidades_agente.invisiveis(rel, texto)
            if extensao == ".cs":
                codigo_cs.append(rel)
            elif extensao == ".py":
                novos, portas = fragilidades_py.analisar_py(rel, texto)
                fora_do_cs, rotas = fora_do_cs + novos, rotas + portas
            elif extensao == ".sql":
                resultado.achados += fragilidades_py.analisar_sql(rel, texto)
            elif extensao in fragilidades_web.CODIGO or extensao in fragilidades_web.MARCACAO:
                novos, portas = fragilidades_web.analisar(rel, texto)
                fora_do_cs, rotas = fora_do_cs + novos, rotas + portas
                if extensao in (".cshtml", ".razor"):
                    resultado.achados += fragilidades_cs.analisar_razor(rel, texto)
    _expor_por_funcao(fora_do_cs, rotas)
    resultado.achados += fora_do_cs + _avaliar_rotas(rotas, resultado.nome)
    resultado.portas += rotas
    if codigo_cs:
        with _etapa(resultado, "C#"):
            _csharp(raiz, arquivos, codigo_cs, resultado)
    _um_log_forjado_so(resultado, log_em_json)
    if con is not None:
        with _etapa(resultado, "dependências"):
            inventario = dependencias_codigo.coletar(raiz, arquivos)
            resultado.achados += dependencias_codigo.avaliar(con, inventario, hoje)
            resultado.avisos += inventario.avisos
            resultado.usa = dependencias_codigo.resumo(inventario)
    if prazo_do_historico and (raiz / ".git").exists():
        with _etapa(resultado, "histórico do git"):
            novos, aviso = historico(raiz, {a.marca for a in resultado.achados if a.marca}, prazo_do_historico)
            resultado.achados += novos
            resultado.avisos += [aviso] if aviso else []
