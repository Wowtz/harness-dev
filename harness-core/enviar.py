#!/usr/bin/env python3
"""Commit, push e PR/MR do agente, sempre conferidos: dado sensível não sai da máquina.

O portão recusa `git commit`, `git push`, `gh pr create` e `glab mr create` diretos, porque um hook lê o comando antes de ele
rodar: em `git add x && git commit && git push` ainda não há commit nenhum para conferir. Aqui a conferência acontece entre
um passo e outro, sobre o que de fato vai:

  conferir [ARQUIVO…]                      o que subiria e o que impede; `--texto -` confere um texto solto
  commit -m "título" [-m "corpo"] ARQUIVO… só os arquivos nomeados; `-F arquivo` (ou `-F -`) lê a mensagem
  push [--direto]                          todo commit que o remoto ainda não tem, no ramo de trabalho
  pr | mr --titulo "…" --corpo-de ARQUIVO  push e abertura do PR (GitHub) ou MR (GitLab); [--base RAMO] [--rascunho]
  liberar CHAVE|ARQUIVO… --quem "Nome" --motivo "…"  uma pessoa decidiu que aquele achado, ou os daquele arquivo, podem subir

O push confere cada commit novo, inclusive os feitos à mão: um segredo posto num commit e tirado no seguinte vai junto no
histórico. Vai o SHA conferido, nunca o nome do ramo, e nunca à força. Valor que já está no remoto não barra (não é novo),
mas aparece. O que uma pessoa libera fica na pasta pessoal do harness, por repositório, só com a marca do valor.

Saída: 0 feito · 1 dado sensível ou recusa · 2 uso errado · 3 o git, o `gh` ou o `glab` recusou.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cached_property, partial
from pathlib import Path
from urllib.parse import quote, urlencode

import dados_sensiveis as dados
from dados_sensiveis import ARQUIVO, AUTOR, CONSERTOS, HARNESS, NAO_SE_VE, Dado

GIT = ("git", "-c", "core.quotePath=false", "-c", "log.showSignature=false")
DIFERENCA = ("--unified=0", "--no-color", "--no-ext-diff", "--no-textconv", "--submodule=short", "-M", "--src-prefix=a/", "--dst-prefix=b/")
ARVORE_VAZIA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
LIMITE = 5_000_000
RE_COMPARTILHADO = re.compile(r"(?i)^(?:main|master|trunk|dev|develop(?:ment|er)?|homolog\w*|hml|uat|stag(?:e|ing)|qa|(?:pre-?)?prod(?:uc[aã]o|ução|uction)?|releases?(?:[/-].+)?)$")
RE_TRECHO = re.compile(r"^(@@+) (.+?) \1")
RE_MENCAO = re.compile(r"(?<![\w-])\.harness\b")
RE_ASSINATURA = re.compile(r"(?im)^(?:co-authored|signed-off|reviewed|acked|tested|reported|suggested|helped)-by:.*$")
RE_ENDERECO_DA_MAQUINA = re.compile(r"(?i)@(?:[^.@]*|.*\.(?:local|localdomain|lan|internal|\(none\)))$")
EM_CURSO = {"MERGE_HEAD": "merge", "CHERRY_PICK_HEAD": "cherry-pick", "REVERT_HEAD": "revert", "rebase-merge": "rebase", "rebase-apply": "rebase"}


class Recusa(Exception):
    """O envio não segue; o texto diz por quê e o que fazer."""

    def __init__(self, texto: str, codigo: int = 1):
        super().__init__(texto)
        self.codigo = codigo


@dataclass
class Mudanca:
    """O que um arquivo ganhou: as linhas novas, com o número de cada uma nele."""
    commit: str
    arquivo: str
    novo: bool = False
    apagado: bool = False
    binario: bool = False
    linhas: list[tuple[int, str]] = field(default_factory=list)


@dataclass(frozen=True)
class Achado:
    dado: Dado
    onde: str
    commit: str = ""


# ---------------------------------------------------------------- git
def _nome(bruto: str) -> str:
    """O caminho como o git o escreve: entre aspas e com escape só quando tem aspas, barra invertida ou controle."""
    if not bruto.startswith('"'):
        return bruto.rstrip("\t")
    return re.sub(r"\\(.)", lambda m: {"t": "\t", "n": "\n"}.get(m.group(1), m.group(1)), bruto.strip()[1:-1])


def _nome_no_cabecalho(linha: str) -> str:
    """`diff --cc X` ou `diff --git a/X b/X`: sem linha `+++` (arquivo vazio, binário), é a única a dizer o nome."""
    _, tipo, resto = linha.split(" ", 2)
    if tipo != "--git":
        return _nome(resto)
    citado = re.search(r' ("b/(?:\\.|[^"\\])*")$', resto)
    return _nome(citado.group(1))[2:] if citado else resto[len(resto) // 2 + 3:]


def _literais(nomes: Iterable[str]) -> list[str]:
    """`src/[id].tsx` é um nome, não um curinga."""
    return [f":(top,literal){n}" for n in nomes]


@dataclass
class Repo:
    raiz: Path
    pasta_git: Path

    def git(self, *argumentos: str, entrada: str | None = None) -> str | None:
        """A saída do git, ou None quando ele responde erro."""
        feito = subprocess.run([*GIT, "-C", str(self.raiz), *argumentos], capture_output=True, input=None if entrada is None else entrada.encode("utf-8"))
        return feito.stdout.decode("utf-8", "replace") if feito.returncode == 0 else None

    def lista(self, *argumentos: str, entrada: str | None = None) -> list[str]:
        return [p for p in (self.git(*argumentos, entrada=entrada) or "").split("\0") if p]

    def valor(self, *argumentos: str) -> str:
        return (self.git(*argumentos) or "").strip()

    @cached_property
    def ramo(self) -> str:
        return self.valor("symbolic-ref", "--short", "-q", "HEAD")

    @cached_property
    def remoto(self) -> str:
        for chave in (f"branch.{self.ramo}.pushRemote", "remote.pushDefault", f"branch.{self.ramo}.remote"):
            if (nome := self.valor("config", "--get", chave)) and nome != ".":
                return nome
        nomes = self.valor("remote").split()
        return "origin" if "origin" in nomes else nomes[0] if nomes else ""

    @cached_property
    def url(self) -> str:
        return self.valor("remote", "get-url", "--push", self.remoto) if self.remoto else ""

    @cached_property
    def ramos_do_remoto(self) -> list[str]:
        prefixo = f"refs/remotes/{self.remoto}/"
        return [r[len(prefixo):] for r in self.valor("for-each-ref", "--format=%(refname)", prefixo).splitlines() if not r.endswith("/HEAD")] if self.remoto else []

    @cached_property
    def principal(self) -> str:
        """O ramo principal do remoto: o que ele declara, ou o primeiro de nome conhecido."""
        declarado = self.valor("symbolic-ref", "-q", f"refs/remotes/{self.remoto}/HEAD").rpartition(f"/{self.remoto}/")[2]
        return declarado or next((r for r in ("main", "master", "develop", "trunk") if r in self.ramos_do_remoto), "")

    @cached_property
    def referencias(self) -> list[str]:
        """O que já está publicado, para comparar: o ramo principal e este ramo, como o remoto os tem."""
        return [f"refs/remotes/{self.remoto}/{r}" for r in dict.fromkeys((self.principal, self.base, self.ramo)) if r in self.ramos_do_remoto]

    @cached_property
    def base(self) -> str:
        """O ramo compartilhado de onde este saiu: o que tem menos commits de distância até aqui."""
        candidatos = [r for r in self.ramos_do_remoto if (r == self.principal or RE_COMPARTILHADO.match(r)) and r != self.ramo][:40]
        distancia = {r: int(self.valor("rev-list", "--count", f"refs/remotes/{self.remoto}/{r}..HEAD") or 1_000_000) for r in candidatos}
        return min(candidatos, key=lambda r: (distancia[r], r != self.principal), default=self.principal)

    @cached_property
    def do_harness(self) -> bool:
        """O repositório do próprio harness pode falar dele."""
        return (self.raiz / "harness-core" / "nucleo.json").is_file()

    @cached_property
    def em_curso(self) -> str:
        return next((nome for arquivo, nome in EM_CURSO.items() if (self.pasta_git / arquivo).exists()), "")

    def compartilhado(self, ramo: str) -> bool:
        return ramo == self.principal or bool(RE_COMPARTILHADO.match(ramo))

    @cached_property
    def _objetos(self) -> subprocess.Popen:
        return subprocess.Popen([*GIT, "-C", str(self.raiz), "cat-file", "--batch-check"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def objeto(self, valor: str) -> bool:
        """O hexadecimal é um commit, árvore ou arquivo deste repositório. Um processo só responde por todos: arquivo com mil hashes não abre mil."""
        try:
            self._objetos.stdin.write(f"{valor}\n".encode())
            self._objetos.stdin.flush()
            return b" missing" not in (self._objetos.stdout.readline() or b" missing")
        except OSError:  # fora de um repositório o processo já saiu
            return False

    def mudancas(self, *argumentos: str) -> Iterator[Mudanca]:
        """Lê a saída de `git diff` ou `git log -p`, inclusive a combinada dos merges, arquivo por arquivo."""
        processo = subprocess.Popen([*GIT, "-C", str(self.raiz), argumentos[0], *DIFERENCA, *argumentos[1:]], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        atual, commit, velho, novo, numero = None, "", [], 0, 0
        for bruta in processo.stdout:
            linha = bruta.decode("utf-8", "replace").rstrip("\r\n")
            if atual and (novo > 0 or any(v > 0 for v in velho)):  # dentro do trecho: uma coluna por pai
                colunas = linha[:len(velho)]
                if linha.startswith("\\"):
                    continue
                if "-" in colunas:
                    velho = [v - (c == "-") for v, c in zip(velho, colunas)]
                    continue
                if colunas == "+" * len(velho):
                    atual.linhas.append((numero, linha[len(velho):]))
                velho = [v - (c != "+") for v, c in zip(velho, colunas)]
                novo, numero = novo - 1, numero + 1
            elif linha.startswith("\x01"):
                if atual:
                    yield atual
                atual, commit = None, linha[1:]
            elif linha.startswith("diff --"):
                if atual:
                    yield atual
                atual = Mudanca(commit, _nome_no_cabecalho(linha))
            elif not atual:
                continue
            elif m := RE_TRECHO.match(linha):
                faixas = [(int(f[1:].partition(",")[0]), int(f.partition(",")[2] or 1)) for f in m.group(2).split()]
                velho, (numero, novo) = [quantas for _, quantas in faixas[:-1]], faixas[-1]
            elif linha.startswith("+++ ") and linha != "+++ /dev/null":
                atual.arquivo = _nome(linha[4:])[2:]
            elif linha.startswith(("rename to ", "copy to ")):
                atual.arquivo, atual.novo = _nome(linha.partition(" to ")[2]), True
            elif linha.startswith("new file mode"):
                atual.novo = True
            elif linha.startswith("deleted file mode"):
                atual.apagado = True
            elif linha.startswith(("Binary files ", "GIT binary patch")):
                atual.binario = True
        if atual:
            yield atual
        processo.wait()


def abrir(pasta: Path | None = None) -> Repo:
    try:
        feito = subprocess.run(["git", "-C", str(pasta or Path.cwd()), "rev-parse", "--show-toplevel", "--absolute-git-dir"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as erro:
        raise Recusa(f"O git não está no PATH ({erro}).", 3) from erro
    if feito.returncode:
        raise Recusa("Esta pasta não é um repositório git.", 2)
    raiz, pasta_git = feito.stdout.splitlines()[:2]
    return Repo(Path(raiz), Path(pasta_git))


# ---------------------------------------------------------------- conferência
def _texto_do_binario(conteudo: bytes) -> str | None:
    """Script gerado pelo SQL Server Management Studio é UTF-16, e o git o trata como binário."""
    return conteudo.decode("utf-16", "replace") if conteudo[:2] in (b"\xff\xfe", b"\xfe\xff") else None


def _examinar(repo: Repo, m: Mudanca) -> Iterable[Dado]:
    proibido = dados.arquivo(m.arquivo)
    if proibido and not (proibido.familia == HARNESS and repo.do_harness):
        yield proibido
    linhas = m.linhas
    if m.binario:
        conteudo = _conteudo(repo, m)
        texto = _texto_do_binario(conteudo)
        if texto is None:
            comum = dados.RE_BINARIO_COMUM.search(m.arquivo)
            if comum and dados.tem_gps(conteudo):
                yield Dado(ARQUIVO, "Foto com a coordenada de onde foi tirada (tire o EXIF)", 0, m.arquivo)
            elif not comum and not proibido:
                yield Dado(ARQUIVO, "Binário, que a conferência não lê por dentro", 0, m.arquivo)
            return
        linhas = list(enumerate(texto.split("\n"), 1))
    texto = "\n".join(linha for _, linha in linhas)
    if len(texto) > LIMITE:
        yield Dado(ARQUIVO, "Grande demais para conferir por dentro", 0, m.arquivo)
        return
    for d in dados.procurar(texto, m.arquivo, repo.objeto):
        yield replace(d, linha=linhas[d.linha - 1][0])
    if not repo.do_harness:
        yield from (Dado(HARNESS, "Menção ao harness", numero, ".harness") for numero, linha in linhas if RE_MENCAO.search(linha))


def _conteudo(repo: Repo, m: Mudanca) -> bytes:
    if m.commit:
        return subprocess.run([*GIT, "-C", str(repo.raiz), "cat-file", "blob", f"{m.commit}:{m.arquivo}"], capture_output=True).stdout
    try:
        return (repo.raiz / m.arquivo).read_bytes()
    except OSError:
        return b""


def _nao_rastreado(repo: Repo, nome: str) -> Mudanca:
    m = Mudanca("", nome, novo=True)
    conteudo = _conteudo(repo, m)
    m.binario = b"\0" in conteudo[:8000]
    if not m.binario:
        m.linhas = [(i, linha.rstrip("\r")) for i, linha in enumerate(conteudo.decode("utf-8", "replace").split("\n"), 1)]
    return m


def conferir_mudancas(repo: Repo, mudancas: Iterable[Mudanca]) -> list[Achado]:
    achados, novos = [], {}
    for m in mudancas:
        if m.apagado:
            continue
        vistos = [Achado(d, m.arquivo, m.commit) for d in _examinar(repo, m)]
        achados += vistos
        if m.novo and not any(a.dado.linha == 0 for a in vistos):
            novos[m.arquivo] = m.commit
    if novos:  # `git add -f` põe no commit o que o .gitignore ou o exclude desta máquina deixam de fora
        for nome in repo.lista("check-ignore", "--no-index", "-z", "--stdin", entrada="\0".join(novos)):
            achados.append(Achado(Dado(ARQUIVO, "O .gitignore (ou o .git/info/exclude) o deixa de fora", 0, nome), nome, novos.get(nome, "")))
    return achados


def conferir_texto(repo: Repo, texto: str, onde: str, commit: str = "") -> list[Achado]:
    achados = [Achado(d, onde, commit) for d in dados.procurar(RE_ASSINATURA.sub("", texto), "", repo.objeto)]
    if not repo.do_harness:
        achados += [Achado(Dado(HARNESS, "Menção ao harness", i, ".harness"), onde, commit) for i, linha in enumerate(texto.split("\n"), 1) if RE_MENCAO.search(linha)]
    return achados


def _conferir_autor(repo: Repo, email: str, onde: str, commit: str = "") -> list[Achado]:
    tipo = "E-mail pessoal" if dados.RE_E_MAIL_DE_PROVEDOR_PESSOAL.search(email) else "E-mail com o nome desta máquina" if RE_ENDERECO_DA_MAQUINA.search(email) else ""
    if not tipo or (repo.remoto and repo.valor("log", f"--remotes={repo.remoto}", "-1", "--fixed-strings", f"--author=<{email}>", "--format=%H")):
        return []
    return [Achado(Dado(AUTOR, tipo, 0, email), onde, commit)]


def _ja_publicados(repo: Repo, achados: list[Achado]) -> set[Achado]:
    """O que o remoto já tem: não é este envio que expõe. Valor curto só conta no mesmo arquivo, para `837` não casar em qualquer lugar."""
    if not achados or not repo.referencias:
        return set()
    por_nome = {a for a in achados if a.dado.familia in (ARQUIVO, HARNESS) and a.dado.linha == 0}
    caminhos = {c for r in repo.referencias for c in repo.lista("ls-tree", "-r", "-z", "--name-only", r)} if por_nome else set()
    publicados = {a for a in por_nome if a.onde in caminhos}
    outros = [a for a in achados if a not in por_nome and a.dado.familia not in (AUTOR, HARNESS) and "\n" not in a.dado.valor]
    longos = {a.dado.valor for a in outros if len(a.dado.valor) >= 8}
    no_remoto = set()
    for referencia in repo.referencias if longos else ():
        no_remoto |= set((repo.git("grep", "-I", "-h", "-o", "-F", "-f", "-", referencia, entrada="\n".join(sorted(longos)) + "\n") or "").split("\n"))
    for a in outros:
        valor = a.dado.valor
        if valor in no_remoto or (len(valor) >= 8 and any(valor in v for v in no_remoto)) or \
                (len(valor) < 8 and any(valor in (repo.git("show", f"{r}:{a.onde}") or "") for r in repo.referencias)):
            publicados.add(a)
    return publicados


# ---------------------------------------------------------------- o que uma pessoa liberou
class Registro:
    """Por repositório, na pasta pessoal: o que foi liberado e o que está esperando. Guarda a marca com sal, nunca o valor."""

    def __init__(self, repo: Repo):
        from base_seguranca import casa_harness
        identidade = re.sub(r"^\w+://|^[\w.-]+@|(?<=/)[^/@]*@|\.git$", "", repo.url).replace(":", "/").lower() or str(repo.raiz.resolve()).lower()
        nome = re.sub(r"[^\w.-]+", "-", identidade)[-60:].strip("-")
        self.caminho = casa_harness() / "harness" / "envio" / f"{nome}-{hashlib.sha256(identidade.encode()).hexdigest()[:8]}.json"
        try:
            self.conteudo = json.loads(self.caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.conteudo = {}
        self.conteudo.setdefault("sal", os.urandom(16).hex())
        self.liberados, self.pendentes = self.conteudo.setdefault("liberados", {}), self.conteudo.setdefault("pendentes", {})

    def chave(self, dado: Dado) -> str:
        return hmac.new(bytes.fromhex(self.conteudo["sal"]), f"{dado.familia}\0{dado.valor}".encode(), "sha256").hexdigest()[:8]

    def gravar(self) -> None:
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        parcial = self.caminho.with_name(f"{self.caminho.name}.{os.getpid()}.parcial")
        parcial.write_text(json.dumps(self.conteudo, ensure_ascii=False, indent=1), encoding="utf-8")
        if os.name == "posix":
            os.chmod(parcial, 0o600)
        os.replace(parcial, self.caminho)


def _linha_do_achado(a: Achado) -> str:
    onde = f"linha {a.dado.linha}" if a.dado.linha else "o arquivo" if a.dado.familia in (ARQUIVO, HARNESS) else "o endereço"
    valor = "" if a.dado.valor in (a.onde, ".harness") else f": {a.dado.mascarado}"
    return f"  {onde} · {a.dado.familia} · {a.dado.tipo}{valor}"


def _agrupados(achados: list[Achado], registro: Registro, limite: int = 60, com_chave: bool = True) -> list[str]:
    """Por arquivo, uma vez cada valor. Massa de dados com cem deles mostra os primeiros e conta o resto."""
    grupos: dict[tuple[str, str], dict[str, Achado]] = {}
    for a in achados:
        grupos.setdefault((a.commit, a.onde), {}).setdefault(registro.chave(a.dado), a)
    linhas, mostrados = [], 0
    for quantos, ((commit, onde), valores) in enumerate(grupos.items()):
        if mostrados >= limite:
            return [*linhas, f"… e mais {len(grupos) - quantos} arquivo(s) com achado"]
        linhas.append((f"commit {commit[:9]} · " if commit else "") + onde)
        visiveis = list(valores.items())[:len(valores) if len(valores) <= 12 else 8]
        linhas += [_linha_do_achado(a) + (f"  [{chave}]" if com_chave else "") for chave, a in visiveis]
        if resto := Counter(a.dado.tipo for a in list(valores.values())[len(visiveis):]):
            linhas.append(f"  … e mais {resto.total()} aqui: " + ", ".join(f"{n} de {tipo}" for tipo, n in resto.most_common(5)))
        mostrados += len(visiveis)
    return linhas


def julgar(repo: Repo, achados: list[Achado]) -> tuple[bool, str]:
    """(pode seguir, o que mostrar). Barra o que é novo e ninguém liberou."""
    if not achados:
        return True, ""
    registro = Registro(repo)
    abertos = [a for a in achados if registro.chave(a.dado) not in registro.liberados]
    publicados = _ja_publicados(repo, abertos)
    barrados = [a for a in abertos if a not in publicados]
    linhas = []
    if barrados:
        registro.pendentes.clear()
        for a in barrados:
            registro.pendentes.setdefault(registro.chave(a.dado), {"o_que": a.dado.tipo, "onde": {}})["onde"][a.onde] = 1
        registro.gravar()
        linhas += [f"Dado sensível: {len(registro.pendentes)} achado(s). Nada saiu desta máquina.", "", *_agrupados(barrados, registro), "", "O que fazer"]
        linhas += [f"- {familia}: {conserto}" for familia, conserto in CONSERTOS.items() if any(a.dado.familia == familia for a in barrados)]
        if commits := list(dict.fromkeys(a.commit[:9] for a in barrados if a.commit)):
            linhas.append(f"- O histórico vai junto: corrigir num commit novo não tira o valor de {', '.join(commits[:4])}. `git reset --soft {_ponto_de_volta(repo)}` desfaz os commits que "
                          "ainda não subiram e mantém a mudança; corrija e faça o commit de novo.")
        alvo = " ".join(registro.pendentes) if len(registro.pendentes) <= 6 else "<chave>…"
        linhas.append(f"- Alarme falso, ou a pessoa decidiu que pode subir: mostre o achado a ela e, com o sim, `python {_este()} liberar {alvo} --quem \"<nome dela>\" --motivo \"<por quê>\"`."
                      + ("" if len(registro.pendentes) <= 6 else " O nome do arquivo no lugar da chave libera os valores que estão nele agora; o que entrar depois volta a perguntar."))
    if publicados:
        linhas += [*([""] if linhas else []), "Já estava no remoto (não barra, mas continua exposto; avise a pessoa):", *_agrupados([a for a in abertos if a in publicados], registro, 15, com_chave=False)]
    return not barrados, "\n".join(linhas)


def motivo_do_texto(raiz: Path, partes: Iterable[tuple[str, str, bool]]) -> str | None:
    """Para o portão: por que este texto (comentário de PR, issue, arquivo enviado por MCP) não pode sair, ou None.
    Cada parte: onde está, o texto e se é o conteúdo de um arquivo com esse caminho."""
    try:
        repo = abrir(raiz)
    except Recusa:  # fora de um repositório o texto sai do mesmo jeito: confere sem ter com o que comparar
        repo = Repo(raiz, raiz / ".git")
    achados = []
    for onde, texto, arquivo in partes:
        if arquivo:
            achados += conferir_mudancas(repo, [Mudanca("", onde, novo=True, linhas=list(enumerate(texto.split("\n"), 1)))])
        else:
            achados += conferir_texto(repo, texto, onde)
    segue, texto = julgar(repo, achados)
    return None if segue else texto


# ---------------------------------------------------------------- comandos
def _este() -> str:
    caminho = Path(__file__).resolve()
    return ".harness/enviar.py" if caminho.parent.name == ".harness" else str(caminho)


def _ponto_de_volta(repo: Repo) -> str:
    """Até onde desfazer: o último commit que o remoto já tem."""
    referencias = [f"refs/remotes/{repo.remoto}/{r}" for r in (repo.ramo, repo.base) if r in repo.ramos_do_remoto]
    return next((repo.valor("merge-base", "HEAD", r)[:9] for r in referencias), "") or "<commit anterior ao primeiro>"


def _entrada() -> str:
    bruto = sys.stdin.buffer.read()
    try:
        return bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        return bruto.decode("cp1252", "replace")


def _ler_texto(partes: list[str] | None, arquivo: str | None) -> str:
    if arquivo == "-":
        return _entrada().strip()
    if arquivo:
        try:
            return Path(arquivo).read_text(encoding="utf-8-sig", errors="replace").strip()
        except OSError as erro:
            raise Recusa(f"Não li {arquivo}: {erro.strerror}.", 2) from erro
    return "\n\n".join(partes or []).strip()


def _pedidos(repo: Repo, argumentos: list[str]) -> list[str]:
    """Os arquivos nomeados, relativos à raiz. Pasta e curinga não valem: o commit leva só o que alguém disse que leva."""
    nomes = []
    for argumento in argumentos:
        caminho = Path(argumento) if Path(argumento).is_absolute() else Path.cwd() / argumento
        inteiro = Path(os.path.normpath(caminho))
        try:
            relativo = inteiro.relative_to(repo.raiz).as_posix()
        except ValueError:
            try:
                relativo = inteiro.parent.resolve().joinpath(inteiro.name).relative_to(repo.raiz.resolve()).as_posix()
            except ValueError as erro:
                raise Recusa(f"{argumento} está fora deste repositório.", 2) from erro
        if inteiro.is_dir() and (relativo == "." or not (inteiro / ".git").exists()):  # a pasta de um submódulo é um item só
            dentro = [n for n in _mudados(repo) if relativo == "." or n.startswith(relativo + "/")]
            raise Recusa(f"{argumento} é uma pasta. Nomeie os arquivos" + (": " + " ".join(dentro[:30]) if dentro else "; nela não há mudança."), 2)
        nomes.append(relativo)
    return list(dict.fromkeys(nomes))


def _mudados(repo: Repo) -> list[str]:
    """Todo arquivo diferente do último commit, inclusive o que ainda não está no git."""
    itens, nomes = iter(repo.lista("status", "--porcelain", "-z", "--untracked-files=all")), []
    for item in itens:
        nomes.append(item[3:])
        if item[0] in "RC":  # o nome de origem vem no campo seguinte
            nomes.append(next(itens))
    return nomes


def _da_arvore(repo: Repo, nomes: list[str]) -> Iterator[Mudanca]:
    """As mudanças ainda não commitadas dos arquivos nomeados."""
    ponto = "HEAD" if repo.git("rev-parse", "--verify", "-q", "HEAD") else ARVORE_VAZIA
    if not nomes:
        return
    soltos = set(repo.lista("ls-files", "--others", "--exclude-standard", "-z", "--", *_literais(nomes)))
    yield from repo.mudancas("diff", ponto, "--", *_literais(n for n in nomes if n not in soltos)) if len(soltos) < len(nomes) else ()
    yield from (_nao_rastreado(repo, n) for n in nomes if n in soltos)


def _falta_fechar(t, pai) -> str:
    """O que ainda falta para os arquivos deste trabalho poderem ir a commit, ou nada."""
    if pai and pai.veredito == "particionado":  # quem valida a parte por inteiro é a integração da onda dela
        onda = (re.match(r"\d+", t.onda) or [""])[0]
        integrada = onda and re.search(rf"(?im)^[\s|*`-]*onda\s+{onda}\s+integrada\b", pai.texto)
        return "" if integrada or t.veredito == "cancelado" else f"a onda {onda or 'da parte'} de `{pai.slug}` ainda não foi integrada. Integre antes: `/reuso-granular --integrar {pai.slug}`."
    if t.veredito != "aprovado" or t.papel == "raiz":
        return ""
    return f"o trabalho está `aprovado`, ainda em curso. Feche antes: `python .harness/validar_entrega.py --trabalho {t.slug} --unidade fechamento --fechamento` até a saída 0, e o trabalho em `concluido`."


def _trabalho_aberto(repo: Repo, nomes: list[str]) -> None:
    """O validador compara os arquivos com o último commit: commitar no meio do trabalho esconderia dele a mudança."""
    pasta = repo.raiz / ".harness"
    if not (pasta / "trabalhos").is_dir():
        return
    import arvore_trabalhos
    import validar_entrega
    todos = arvore_trabalhos.trabalhos(pasta)
    for t in todos.values():
        falta = _falta_fechar(t, arvore_trabalhos.pai_de(t, todos) if t.papel == "parte" else None)
        if not falta:
            continue
        try:
            comuns = sorted(set(nomes) & set(validar_entrega.arquivos_autorizados(pasta, t.slug)))
        except validar_entrega.Ambiente:
            continue
        if comuns:
            raise Recusa(f"{', '.join(comuns[:5])}{' …' if len(comuns) > 5 else ''} {'são' if len(comuns) > 1 else 'é'} do trabalho `{t.slug}`, e o validador compara com o último commit: um commit agora "
                         f"esconderia dele a mudança. Neste momento, {falta}")


def _alem_do_remoto(repo: Repo, sha: str) -> list[str]:
    return [sha, "--not", f"--remotes={repo.remoto}"] if repo.remoto else [sha]


def _novos_commits(repo: Repo, sha: str) -> list[tuple[str, str, str]]:
    """(sha, e-mail do autor, mensagem) de cada commit que o remoto não tem, do mais antigo ao mais novo."""
    bruto = repo.git("log", "--reverse", "--format=%H%x00%ae%x00%B%x01", *_alem_do_remoto(repo, sha))
    if bruto is None:
        raise Recusa("Não há commit neste ramo ainda.", 2)
    return [tuple(c.strip("\n").split("\0", 2)) for c in bruto.split("\x01") if c.strip()]


def _conferir_commits(repo: Repo, sha: str, novos: list[tuple[str, str, str]]) -> list[Achado]:
    if not novos:
        return []
    achados = conferir_mudancas(repo, repo.mudancas("log", "--reverse", "--cc", "--format=%x01%H", *_alem_do_remoto(repo, sha)))
    autores = {}
    for commit, email, mensagem in novos:
        achados += conferir_texto(repo, mensagem, "mensagem do commit", commit)
        autores.setdefault(email, commit)
    for email, commit in autores.items():
        achados += _conferir_autor(repo, email, "autor do commit", commit)
    return achados + conferir_texto(repo, repo.ramo, "nome do ramo")


def _rodar(comando: list[str], raiz: Path, entrada: str | None = None) -> tuple[int, str]:
    """(código, saída inteira). Sem terminal: quem não consegue se autenticar falha na hora em vez de esperar uma senha."""
    feito = subprocess.run(comando, cwd=raiz, input=None if entrada is None else entrada.encode("utf-8"), stdin=subprocess.DEVNULL if entrada is None else None,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1", "NO_PROMPT": "1"})
    return feito.returncode, feito.stdout.decode("utf-8", "replace").strip()


def conferir(repo: Repo, opcoes: argparse.Namespace) -> int:
    if opcoes.texto:
        segue, relato = julgar(repo, conferir_texto(repo, _ler_texto(None, opcoes.texto), "texto"))
        print(relato or "Nenhum dado sensível no texto.")
        return 0 if segue else 1
    nomes = _pedidos(repo, opcoes.arquivos) if opcoes.arquivos else _mudados(repo)
    achados = conferir_mudancas(repo, _da_arvore(repo, nomes))
    novos = []
    if repo.git("rev-parse", "--verify", "-q", "HEAD") and not opcoes.arquivos:
        sha = repo.valor("rev-parse", "HEAD")
        novos = _novos_commits(repo, sha)
        achados += _conferir_commits(repo, sha, novos)
    segue, relato = julgar(repo, achados)
    print(relato or "Nenhum dado sensível.")
    print(f"\nConferidos: {len(nomes)} arquivo(s) mudado(s)" + (f" e {len(novos)} commit(s) que o remoto não tem." if novos else "."))
    print(f"O que nenhuma conferência vê, e só a leitura do diff pega: {NAO_SE_VE}.")
    if titulos := repo.valor("log", "-5", "--no-merges", "--format=%s", *repo.referencias[:1]).splitlines():
        print("Mensagens deste repositório, para seguir o padrão: " + " | ".join(titulos))
    modelos = [m for m in repo.lista("ls-files", "-z") if re.search(r"(?i)(?:^|/)pull_request_template(?:/[^/]+)?(?:\.md)?$|^\.gitlab/merge_request_templates/.+\.md$", m)]
    if modelos:
        print(f"Modelo de PR/MR a preencher: {', '.join(modelos[:4])}")
    return 0 if segue else 1


def commitar(repo: Repo, opcoes: argparse.Namespace) -> int:
    mensagem = _ler_texto(opcoes.mensagem, opcoes.arquivo_da_mensagem)
    if not mensagem:
        raise Recusa("Falta a mensagem: -m \"título\" [-m \"corpo\"], ou -F arquivo.", 2)
    nomes = _pedidos(repo, opcoes.arquivos)
    if conflitos := repo.lista("diff", "--name-only", "--diff-filter=U", "-z"):
        if pendentes := [c for c in conflitos if c not in nomes]:
            raise Recusa(f"O {repo.em_curso or 'merge'} tem conflito aberto em {', '.join(pendentes[:8])}. Resolva e nomeie esses arquivos também.")
        if marcados := [c for c in conflitos if re.search(rb"(?m)^(?:<{7}|>{7}) ", _conteudo(repo, Mudanca("", c)))]:
            raise Recusa(f"Ainda há marca de conflito em {', '.join(marcados[:8])}.")
    if not nomes and not repo.em_curso:
        raise Recusa("Nomeie os arquivos do commit. Mudados agora: " + (" ".join(_mudados(repo)[:40]) or "nenhum."), 2)
    if ignorados := repo.lista("check-ignore", "-z", "--stdin", entrada="\0".join(nomes)) if nomes else []:
        raise Recusa(f"{', '.join(ignorados[:8])}: o .gitignore (ou o .git/info/exclude) deixa de fora, e o commit também.")
    mudados = _mudados(repo)
    if iguais := [n for n in nomes if n not in mudados]:
        raise Recusa(f"Sem mudança desde o último commit: {', '.join(iguais[:8])}.", 2)
    _trabalho_aberto(repo, nomes)
    # no meio de um merge o git só aceita o commit inteiro: entra tudo o que está preparado, então tudo é conferido
    levados = list(dict.fromkeys(nomes + repo.lista("diff", "--cached", "--name-only", "-z"))) if repo.em_curso else nomes
    autor = re.match(r".*<(.*)> \d+ ", repo.valor("var", "GIT_AUTHOR_IDENT"))
    achados = conferir_mudancas(repo, _da_arvore(repo, levados)) + conferir_texto(repo, mensagem, "mensagem do commit") + (_conferir_autor(repo, autor.group(1), "autor do commit") if autor else [])
    segue, relato = julgar(repo, achados)
    if relato:
        print(relato)
    if not segue:
        return 1
    codigo, saida = _rodar(["git", "add", "-A", "--", *_literais(nomes)], repo.raiz) if nomes else (0, "")
    if not codigo:
        codigo, saida = _rodar(["git", "commit", "-F", "-", *(() if repo.em_curso else ("--", *_literais(nomes)))], repo.raiz, mensagem + "\n")
    if codigo:
        print(f"O git não fez o commit:\n{saida[-3000:]}")
        return 3
    sobra = _mudados(repo)
    print(f"Commit {repo.valor('rev-parse', '--short', 'HEAD')} em {repo.ramo or 'HEAD solto'}: {mensagem.splitlines()[0]}\n  " + "\n  ".join(levados[:40]) + ("\n  …" if len(levados) > 40 else ""))
    if sobra:
        print(f"Ficou fora do commit: {', '.join(sobra[:12])}{' …' if len(sobra) > 12 else ''}")
    if repo.ramo and repo.compartilhado(repo.ramo):
        print(f"`{repo.ramo}` é compartilhado: antes do push, leve o commit para um ramo de trabalho (`git switch -c <nome>`).")
    return 0


def _empurrar(repo: Repo, direto: bool = False, opcoes_do_servidor: Iterable[str] = ()) -> tuple[int, str, bool]:
    """(código, saída do git, se foi algo). Confere cada commit novo e manda exatamente o SHA conferido."""
    if not repo.ramo:
        raise Recusa("HEAD solto, sem ramo: `git switch -c <nome>` antes de enviar.")
    if not repo.remoto:
        raise Recusa("Este repositório não tem remoto: `git remote add origin <endereço>`.")
    if repo.compartilhado(repo.ramo) and not direto:
        raise Recusa(f"`{repo.ramo}` é compartilhado: o caminho é um ramo de trabalho e um PR/MR (`git switch -c <nome>`; os commits vão junto). Se a pessoa quer mesmo enviar direto, `push --direto`.")
    if repo.em_curso:
        raise Recusa(f"Há um {repo.em_curso} pela metade: termine antes de enviar.")
    sha = repo.valor("rev-parse", "HEAD")
    novos = _novos_commits(repo, sha)
    segue, relato = julgar(repo, _conferir_commits(repo, sha, novos))
    if relato:
        print(relato)
    if not segue:
        return 1, "", False
    if repo.valor("rev-parse", "-q", "--verify", f"refs/remotes/{repo.remoto}/{repo.ramo}") == sha:
        return 0, "", False
    codigo, saida = _rodar(["git", "push", "--no-follow-tags", *(f"--push-option={o}" for o in opcoes_do_servidor), repo.remoto, f"{sha}:refs/heads/{repo.ramo}"], repo.raiz)
    if codigo:
        print(f"O remoto recusou o push:\n{saida[-3000:]}")
        if re.search(r"(?i)non-fast-forward|fetch first|stale info|\[rejected\]", saida):
            print(f"Alguém enviou para `{repo.ramo}` antes: `git fetch` e `git merge {repo.remoto}/{repo.ramo}`, e envie de novo. O envio à força é da pessoa, no terminal dela.")
        return 3, saida, False
    for chave, valor in (("remote", repo.remoto), ("merge", f"refs/heads/{repo.ramo}")):
        repo.git("config", f"branch.{repo.ramo}.{chave}", valor)
    print(f"Enviado: {len(novos)} commit(s) em {repo.remoto}/{repo.ramo} ({sha[:9]}).")
    return 0, saida, True


def enviar(repo: Repo, opcoes: argparse.Namespace) -> int:
    codigo, saida, foi = _empurrar(repo, opcoes.direto)
    if codigo:
        return codigo
    if not foi:
        print(f"Nada a enviar: {repo.remoto}/{repo.ramo} já tem tudo.")
    for link in re.findall(r"https?://\S+", saida):
        print(f"  {link}")
    return 0


def _hospedagem(url: str, tipo: str) -> tuple[str, str, str]:
    """(serviço, página do repositório, caminho) a partir do endereço do remoto."""
    m = re.match(r"(?:(\w+)://)?(?:[^@/]*@)?([^:/]+)(:\d+(?=/))?[:/]+(.+?)(?:\.git)?/?$", url)
    if not m:
        return "", "", ""
    host, caminho = m.group(2).lower(), m.group(4)
    if "dev.azure" in host or "visualstudio" in host:
        partes = [p for p in caminho.split("/") if p not in ("v3", "_git", "DefaultCollection")]
        partes = partes if "dev.azure" in host else [host.split(".")[0], *partes]
        return "azure", f"https://dev.azure.com/{'/'.join(partes[:2])}/_git/{partes[-1]}", caminho
    servico = "bitbucket" if "bitbucket" in host else "gitlab" if "gitlab" in host else "github" if "github" in host else "gitlab" if tipo == "mr" else "github"
    if "." not in host:  # apelido do ~/.ssh/config
        host = {"bitbucket": "bitbucket.org", "gitlab": "gitlab.com", "github": "github.com"}[servico]
    elif (m.group(1) or "").startswith("http"):  # a porta do SSH não é a da página
        host += m.group(3) or ""
    return servico, f"https://{host}/{caminho}", caminho


def _link(servico: str, pagina: str, ramo: str, base: str, titulo: str, corpo: str) -> str:
    """A página de abertura já preenchida; corpo grande demais para um endereço fica de fora."""
    corpo = corpo if len(quote(corpo)) < 6000 else ""
    if servico == "gitlab":
        campos = {"merge_request[source_branch]": ramo, "merge_request[target_branch]": base, "merge_request[title]": titulo, "merge_request[description]": corpo}
        return f"{pagina}/-/merge_requests/new?{urlencode({c: v for c, v in campos.items() if v})}"
    if servico == "azure":
        return f"{pagina}/pullrequestcreate?{urlencode({'sourceRef': ramo, 'targetRef': base})}"
    if servico == "bitbucket":
        return f"{pagina}/pull-requests/new?{urlencode({'source': ramo, 'dest': base})}"
    return f"{pagina}/compare/{quote(base)}...{quote(ramo)}?{urlencode({c: v for c, v in {'quick_pull': '1', 'title': titulo, 'body': corpo}.items() if v})}"


def propor(repo: Repo, opcoes: argparse.Namespace) -> int:
    nome = opcoes.comando.upper()
    titulo, corpo = (opcoes.titulo or "").strip(), _ler_texto(opcoes.corpo, opcoes.corpo_de)
    if not titulo or "\n" in titulo or not corpo:
        raise Recusa(f"O {nome} precisa de --titulo (uma linha) e de --corpo ou --corpo-de ARQUIVO.", 2)
    if repo.ramo and repo.compartilhado(repo.ramo):
        raise Recusa(f"Você está no `{repo.ramo}`: o {nome} sai de um ramo de trabalho (`git switch -c <nome>`; os commits vão junto).")
    base = opcoes.base or repo.base
    if not base:
        raise Recusa("Não sei para que ramo propor: diga --base.", 2)
    referencia = f"refs/remotes/{repo.remoto}/{base}"
    if opcoes.base and base not in repo.ramos_do_remoto:
        raise Recusa(f"O remoto não tem o ramo `{base}`. Tem: {', '.join(repo.ramos_do_remoto[:12])}.", 2)
    if repo.valor("rev-list", "--count", f"{referencia}..HEAD") == "0":
        raise Recusa(f"Este ramo não tem commit além de `{base}`: não há o que propor.")
    segue, relato = julgar(repo, conferir_texto(repo, titulo, f"título do {nome}") + conferir_texto(repo, corpo, f"corpo do {nome}"))
    if relato:
        print(relato)
    if not segue:
        return 1
    servico, pagina, _ = _hospedagem(repo.url, opcoes.comando)
    programa = {"github": "gh", "gitlab": "glab"}.get(servico, "")
    programa = programa and shutil.which(programa) or ""
    pelo_push = servico == "gitlab" and not programa and len(corpo) < 50_000
    escape = corpo.replace("\r", "").replace("\n", "\\n")
    codigo, saida, foi = _empurrar(repo, opcoes_do_servidor=(
        "merge_request.create", f"merge_request.target={base}", f"merge_request.title={titulo}", f"merge_request.description={escape}", *(("merge_request.draft",) if opcoes.rascunho else ())) if pelo_push else ())
    if codigo:
        return codigo
    if fora := _mudados(repo):
        print(f"Mudado e fora do {nome}: {', '.join(fora[:12])}{' …' if len(fora) > 12 else ''}")
    links = re.findall(r"https?://\S*merge_requests/\d+", saida)
    if pelo_push and foi and links:
        print(f"{nome} aberto para `{base}`: {links[0]}")
        return 0
    if programa:
        rascunho = ("--draft",) if opcoes.rascunho else ()
        comando = [programa, "pr", "create", "--head", repo.ramo, "--base", base, "--title", titulo, "--body-file", "-", *rascunho] if servico == "github" else \
            [programa, "mr", "create", "--source-branch", repo.ramo, "--target-branch", base, "--title", titulo, "--description", corpo, "--yes", *rascunho]
        codigo, saida = _rodar(comando, repo.raiz, corpo if servico == "github" else None)
        if not codigo:
            print(f"{nome} aberto para `{base}`: {(re.findall(r'https?://[^ ]+', saida) or [saida])[-1]}")
            return 0
        if existente := re.search(r"already exists[\s\S]*?(https?://\S+)", saida):
            print(f"O {nome} deste ramo já existia e recebeu os commits: {existente.group(1)}")
            return 0
        print(f"O `{Path(programa).stem}` não abriu o {nome}: {saida[-1500:]}")
    if not pagina:
        print(f"O ramo subiu, mas não reconheci o endereço do remoto para montar o link do {nome}.")
        return 3
    print(f"O ramo subiu. Falta a pessoa abrir o {nome} para `{base}` por este link, já preenchido:\n  {_link(servico, pagina, repo.ramo, base, titulo, corpo)}")
    return 3 if programa else 0


def liberar(repo: Repo, opcoes: argparse.Namespace) -> int:
    from regras_codigo import e_pessoa
    quem, motivo = opcoes.quem.strip(), opcoes.motivo.strip()
    if not e_pessoa(quem):
        raise Recusa("Liberar é decisão de uma pessoa: diga o nome dela em --quem.", 2)
    if len(motivo) < 10:
        raise Recusa("Diga em --motivo por que o valor pode subir.", 2)
    registro = Registro(repo)
    pedidas = {p: [p] if p in registro.pendentes else [c for c, x in registro.pendentes.items() if p.replace("\\", "/") in x["onde"]] for p in opcoes.chaves}
    if estranhas := [p for p, chaves in pedidas.items() if not chaves]:
        raise Recusa(f"Fora da última conferência: {', '.join(estranhas)}. Só se libera o que ela mostrou.", 2)
    for pedido, chaves in pedidas.items():
        tipos = Counter(registro.pendentes[c]["o_que"] for c in chaves if c in registro.pendentes)
        for chave in chaves:
            if x := registro.pendentes.pop(chave, None):
                registro.liberados[chave] = {"o_que": f"{x['o_que']} em {', '.join(x['onde'])}", "quem": quem, "motivo": motivo, "em": f"{date.today():%Y-%m-%d}"}
        print(f"{pedido} liberado por {quem}: " + (", ".join(f"{n} de {tipo}" for tipo, n in tipos.items()) if len(chaves) > 1 else registro.liberados[chaves[0]]["o_que"]) + ".")
    registro.gravar()
    return 0


def main(argumentos: list[str] | None = None) -> int:
    for fluxo in (sys.stdout, sys.stderr):
        if hasattr(fluxo, "reconfigure"):
            fluxo.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Commit, push e PR/MR, sempre conferidos: dado sensível não sai da máquina.")
    acoes = p.add_subparsers(dest="comando", required=True, parser_class=partial(argparse.ArgumentParser, allow_abbrev=False))  # `--dir` passaria pela pergunta do portão
    a = acoes.add_parser("conferir", help="mostra o que subiria e o que impede")
    a.add_argument("arquivos", nargs="*"), a.add_argument("--texto", metavar="ARQUIVO", help="confere só este texto (`-` lê da entrada)")
    a = acoes.add_parser("commit", help="commit só dos arquivos nomeados")
    a.add_argument("arquivos", nargs="*")
    a.add_argument("-m", "--mensagem", "--message", action="append", help="título; repita para o corpo"), a.add_argument("-F", "--arquivo-da-mensagem", "--file", metavar="ARQUIVO")
    a = acoes.add_parser("push", help="envia o ramo de trabalho")
    a.add_argument("--direto", action="store_true", help="envia para um ramo compartilhado, com o sim da pessoa")
    for nome, ajuda in (("pr", "envia o ramo e abre o PR"), ("mr", "envia o ramo e abre o MR")):
        a = acoes.add_parser(nome, help=ajuda)
        a.add_argument("-t", "--titulo", "--title"), a.add_argument("-b", "--corpo", "--body", "--description", action="append"), a.add_argument("-F", "--corpo-de", "--body-file", metavar="ARQUIVO")
        a.add_argument("-B", "--base", "--target-branch", help="ramo de destino (padrão: aquele de onde este saiu)"), a.add_argument("-d", "--rascunho", "--draft", action="store_true")
    a = acoes.add_parser("liberar", help="uma pessoa decidiu que o achado pode subir")
    a.add_argument("chaves", nargs="+"), a.add_argument("--quem", required=True), a.add_argument("--motivo", required=True)
    opcoes = p.parse_args(argumentos)
    try:
        return {"conferir": conferir, "commit": commitar, "push": enviar, "pr": propor, "mr": propor, "liberar": liberar}[opcoes.comando](abrir(), opcoes)
    except Recusa as recusa:
        print(recusa)
        return recusa.codigo


if __name__ == "__main__":
    sys.exit(main())
