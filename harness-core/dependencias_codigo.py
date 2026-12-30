#!/usr/bin/env python3
"""O que o repositório instala, com a versão exata, e o que a base local sabe contra cada coisa.

Lê NuGet (project.assets.json, packages.lock.json, csproj com gestão central, packages.config, ferramentas), npm (os três
formatos de trava), yarn, pnpm, Python, GitHub Actions, biblioteca JavaScript copiada para a pasta pública ou puxada de CDN,
imagem base e versão da plataforma. Sem internet: a consulta é em `base_seguranca`. Um achado por pacote e versão, com os
projetos que o usam, por onde ele entrou e a versão que resolve todas as falhas dele.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict, deque
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path, PurePosixPath

import base_seguranca as base
from arquitetura import _props_herdadas, _resolver, _versoes_centrais
from fragilidades import CANDIDATO, PROVADO, Achado, de_teste, pior, rebaixar
from fragilidades_config import LIMITE_DE_TEXTO, _bloco_ao_redor, _item_de_yaml, interessa

RE_PROJETO = re.compile(r"\.(?:cs|vb|fs)proj$", re.I)
RE_PROJETO_DE_TESTE = re.compile(r"(?i)(?:tests?|testes?|specs?|benchmarks?)\.(?:cs|vb|fs)proj$|(?:^|/)(?:tests?|testes?)/")
RE_WEB_DO_FRAMEWORK = re.compile(r"(?i)349c5851-65df-11da-9384-00065b846f21|MSBuild\.SDK\.SystemWeb|Microsoft\.NET\.Sdk\.Web\b")
RE_APLICACAO = re.compile(r"(?i)Microsoft\.NET\.Sdk\.(?:Web|Worker)\b|<OutputType>\s*(?:Win)?Exe\b")  # roda por conta própria: biblioteca usa o runtime de quem a hospeda


@dataclass(frozen=True)
class Dependencia:
    eco: str
    nome: str
    versao: str
    arquivo: str
    linha: int = 1
    projeto: str = ""
    direta: bool = True
    dev: bool = False
    exata: bool = True   # False: menor versão que a faixa aceita (`^1.2`, sem arquivo de trava)
    via: str = ""        # dependência direta que trouxe esta
    tfm: str = ""


@dataclass
class Inventario:
    dependencias: list[Dependencia] = field(default_factory=list)
    plataformas: list[tuple[str, str, str, int, str]] = field(default_factory=list)  # (tipo, versão, arquivo, linha, projeto)
    achados: list[Achado] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


def _ler(caminho: Path) -> str:
    return caminho.read_text(encoding="utf-8-sig", errors="replace")


def _linha(texto: str, posicao: int) -> int:
    return texto.count("\n", 0, max(posicao, 0)) + 1


def _json(caminho: Path, inventario: Inventario, rel: str) -> dict:
    try:
        dados = json.loads(_ler(caminho))
        return dados if isinstance(dados, dict) else {}
    except ValueError:
        inventario.avisos.append(f"{rel}: JSON inválido, não analisado")
        return {}


def _menor(faixa: str) -> tuple[str, bool]:
    """(menor versão aceita pela faixa, é exata?) de `1.2.3`, `[1.2.3, )`, `^1.2.0`, `~1.2`, `1.*`, `>=1.2,<2`."""
    faixa = faixa.strip()
    numero = re.search(r"\d+(?:\.\d+)*(?:[-+][\w.]+)?", faixa)
    if not numero:
        return "", False
    exata = bool(re.fullmatch(r"\[?\s*=*\s*v?\d+(?:\.\d+)+(?:[-+][\w.-]+)?\s*\]?", faixa))
    return numero.group(0), exata


def _alcance_das_diretas(diretas, arestas: dict[str, set[str]]) -> dict[str, str]:
    """nome → dependência direta por onde ele entra (a mais próxima)."""
    raiz, fila = {d: d for d in diretas}, deque(diretas)
    while fila:
        atual = fila.popleft()
        for filho in arestas.get(atual, ()):
            if filho not in raiz:
                raiz[filho] = raiz[atual]
                fila.append(filho)
    return raiz


# ---------------------------------------------------------------- .NET
def _assets(caminho: Path, rel: str, projeto: str, inventario: Inventario, dev_do_projeto: bool, texto: str) -> list[Dependencia]:
    dados, saida = _json(caminho, inventario, rel), []
    linhas = {m.group(1).lower(): _linha(texto, m.start()) for m in re.finditer(r"<PackageReference\s+(?:Include|Update)=\"([^\"]+)\"", texto)}
    for alvo, pacotes in (dados.get("targets") or {}).items():
        if "/" in alvo:
            continue  # variante por RID: os mesmos pacotes
        quadros = (dados.get("project") or {}).get("frameworks") or {}
        tfm = next((q.get("targetAlias") or k for k, q in quadros.items() if k == alvo or _tfm_curto(alvo) == k), _tfm_curto(alvo))
        declaradas = next((q.get("dependencies") or {} for k, q in quadros.items() if k == tfm or _tfm_curto(alvo) == k), {})
        diretas = {n.lower(): n for n in declaradas}
        so_build = {n.lower() for n, d in declaradas.items() if isinstance(d, dict) and d.get("suppressParent") == "All"}
        arestas = {chave.split("/")[0].lower(): {n.lower() for n in (p.get("dependencies") or {})} for chave, p in pacotes.items()}
        raizes = _alcance_das_diretas(set(diretas), arestas)
        for chave, p in pacotes.items():
            if p.get("type") != "package":
                continue
            nome, _, versao = chave.partition("/")
            via = raizes.get(nome.lower(), "")
            saida.append(Dependencia("NuGet", nome, versao, rel, linhas.get(via, 1), projeto, nome.lower() in diretas, dev_do_projeto or via in so_build, True,
                                     "" if nome.lower() in diretas else diretas.get(via, ""), tfm))
    return saida


def _tfm_curto(alvo: str) -> str:
    """`.NETCoreApp,Version=v8.0` → net8.0; `.NETFramework,Version=v4.8` → net48."""
    achado = re.match(r"\.NET(CoreApp|Framework|Standard),Version=v([\d.]+)", alvo)
    if not achado:
        return alvo
    tipo, versao = achado.groups()
    if tipo == "Framework":
        return "net" + versao.replace(".", "")
    return ("net" if tipo == "CoreApp" and int(versao.split(".")[0]) >= 5 else "netcoreapp" if tipo == "CoreApp" else "netstandard") + versao


def _csproj(texto: str, herdado: str, centrais: dict[str, str]):
    """(pacote, versão bruta, linha, só de build) de cada PackageReference."""
    for m in re.finditer(r"<(?:PackageReference|GlobalPackageReference)\s+(?:Include|Update)=\"([^\"]+)\"([^>]*?)(/>|>(.*?)</(?:Global)?PackageReference>)", texto, re.S):
        nome, atributos, dentro = m.group(1), m.group(2), m.group(4) or ""
        versao = re.search(r"\bVersion(?:Override)?=\"([^\"]+)\"", atributos) or re.search(r"<Version(?:Override)?>\s*([^<]+?)\s*</", dentro)
        bruta = _resolver(versao.group(1), texto, herdado) if versao else centrais.get(nome, "")
        yield nome, bruta, _linha(texto, m.start()), bool(re.search(r"PrivateAssets=\"all\"|<PrivateAssets>\s*all", atributos + dentro, re.I))


def _dotnet(raiz: Path, arquivos: list[str], inventario: Inventario) -> None:
    centrais = {k: _resolver(v, *[_ler(raiz / a) for a in arquivos if PurePosixPath(a).name.startswith("Directory.") and a.endswith(".props")])
                for k, v in _versoes_centrais(raiz).items()}
    sem_restauracao, no_iis = [], set()
    for rel in arquivos:
        caminho, nome_do_arquivo = raiz / rel, PurePosixPath(rel).name
        if RE_PROJETO.search(rel):
            projeto, texto, herdado, teste = PurePosixPath(rel).stem, _ler(caminho), _props_herdadas(caminho, raiz), bool(RE_PROJETO_DE_TESTE.search(rel))
            tfms = re.search(r"<TargetFrameworks?>\s*([^<]+?)\s*<", texto) or re.search(r"<TargetFrameworks?>\s*([^<]+?)\s*<", herdado) or \
                re.search(r"<TargetFrameworkVersion>\s*(v[\d.]+)\s*<", texto)
            alvos = [t for t in re.split(r"[;\s]+", _resolver(tfms.group(1), texto, herdado)) if t] if tfms else []
            alvos = ["net" + t[1:].replace(".", "") if re.fullmatch(r"v[\d.]+", t) else t for t in alvos]
            for tfm in alvos:
                inventario.plataformas.append(("tfm", tfm, rel, _linha(texto, texto.find("TargetFramework")), projeto))
                if re.match(r"net(?:coreapp)?\d+\.\d", tfm) and RE_APLICACAO.search(texto):
                    inventario.plataformas.append(("dotnet", tfm, rel, _linha(texto, texto.find("TargetFramework")), projeto))
                if re.match(r"net[234]\d", tfm) and RE_WEB_DO_FRAMEWORK.search(texto):
                    no_iis.add(str(PurePosixPath(rel).parent))
                    inventario.plataformas.append(("iis", tfm, rel, _linha(texto, texto.find("TargetFramework")), projeto))
            restaurado, trava = caminho.parent / "obj" / "project.assets.json", caminho.parent / "packages.lock.json"
            if restaurado.is_file():
                inventario.dependencias += _assets(restaurado, rel, projeto, inventario, teste, texto)
            elif trava.is_file():
                for alvo, pacotes in (_json(trava, inventario, rel).get("dependencies") or {}).items():
                    inventario.dependencias += [Dependencia("NuGet", n, d["resolved"], str(PurePosixPath(rel).parent / "packages.lock.json"), 1, projeto, d.get("type") == "Direct",
                                                            teste, tfm=_tfm_curto(alvo)) for n, d in pacotes.items() if d.get("resolved")]
            else:
                diretos = 0
                for nome, bruta, linha, so_build in _csproj(texto, herdado, centrais):
                    versao, exata = _menor(bruta)
                    if versao:
                        diretos += 1
                        inventario.dependencias.append(Dependencia("NuGet", nome, versao, rel, linha, projeto, True, teste or so_build, exata, tfm=alvos[0] if alvos else ""))
                if diretos:
                    sem_restauracao.append(projeto)
        elif nome_do_arquivo.lower() == "packages.config":
            texto = _ler(caminho)
            for m in re.finditer(r"<package\s+[^>]*?/>", texto):
                atributos = dict(re.findall(r"(\w+)=\"([^\"]*)\"", m.group(0)))
                if atributos.get("id") and atributos.get("version"):
                    inventario.dependencias.append(Dependencia("NuGet", atributos["id"], atributos["version"], rel, _linha(texto, m.start()), PurePosixPath(rel).parent.name,
                                                               True, atributos.get("developmentDependency") == "true", tfm=atributos.get("targetFramework", "net48")))
        elif nome_do_arquivo in ("Directory.Build.props", "Directory.Build.targets"):
            texto = _ler(caminho)
            for nome, bruta, linha, so_build in _csproj(texto, "", centrais):
                versao, exata = _menor(bruta)
                if versao:
                    inventario.dependencias.append(Dependencia("NuGet", nome, versao, rel, linha, nome_do_arquivo, True, so_build, exata))
        elif nome_do_arquivo == "dotnet-tools.json":
            for nome, dados in (_json(caminho, inventario, rel).get("tools") or {}).items():
                inventario.dependencias.append(Dependencia("NuGet", nome, dados.get("version", ""), rel, 1, "ferramentas", True, True))
        elif nome_do_arquivo.lower() == "web.config" and str(PurePosixPath(rel).parent) not in no_iis and \
                (m := re.search(r"<(?:compilation|httpRuntime)\b[^>]*\btargetFramework=\"([234][\d.]*)\"", texto := _ler(caminho))):  # site sem projeto
            inventario.plataformas.append(("iis", "net" + m.group(1).replace(".", ""), rel, _linha(texto, m.start()), PurePosixPath(rel).parent.name or raiz.name))
        elif nome_do_arquivo == "global.json" and (sdk := (_json(caminho, inventario, rel).get("sdk") or {}).get("version")):
            inventario.plataformas.append(("sdk", sdk, rel, 1, "SDK"))
    if sem_restauracao:
        inventario.avisos.append(f"{len(sem_restauracao)} projeto(s) .NET sem `obj/project.assets.json`: só as dependências diretas foram vistas. Rode `dotnet restore` e varra de "
                                 f"novo para incluir as transitivas ({', '.join(sem_restauracao[:4])}{'…' if len(sem_restauracao) > 4 else ''}).")


# ---------------------------------------------------------------- npm, yarn e pnpm
def _trava_npm(caminho: Path, rel: str, inventario: Inventario) -> list[Dependencia]:
    dados, saida, projeto = _json(caminho, inventario, rel), [], str(PurePosixPath(rel).parent)
    pacotes = dados.get("packages")
    if pacotes:
        raizes_do_repo = [p for k, p in pacotes.items() if "node_modules" not in k]
        diretas = {n for p in raizes_do_repo for grupo in ("dependencies", "devDependencies", "optionalDependencies") for n in (p.get(grupo) or {})}
        arestas: dict[str, set[str]] = defaultdict(set)
        for chave, p in pacotes.items():
            arestas[chave.rpartition("node_modules/")[2]] |= set(p.get("dependencies") or {}) | set(p.get("optionalDependencies") or {})
        origem = _alcance_das_diretas(diretas, arestas)
        for chave, p in pacotes.items():
            if "node_modules/" not in chave or p.get("link") or not p.get("version"):
                continue
            nome = p.get("name") or chave.rpartition("node_modules/")[2]
            saida.append(Dependencia("npm", nome, p["version"], rel, 1, projeto, nome in diretas and chave.count("node_modules/") == 1, bool(p.get("dev") or p.get("devOptional")),
                                     via="" if nome in diretas else origem.get(nome, "")))
            if str(p.get("resolved", "")).startswith("http://"):
                inventario.achados.append(Achado("origem-de-pacote-insegura", rel, 1, f"{nome} {p['version']}", f"Baixado por http: {p['resolved']}"))
        return saida
    pilha = [(dados.get("dependencies") or {}, True)]
    while pilha:
        grupo, topo = pilha.pop()
        for nome, p in grupo.items():
            if p.get("version") and re.match(r"\d", p["version"]):
                saida.append(Dependencia("npm", nome, p["version"], rel, 1, projeto, topo and not p.get("requires"), bool(p.get("dev"))))
            pilha.append((p.get("dependencies") or {}, False))
    return saida


RE_ENTRADA_DO_YARN = re.compile(r"(?m)^\"?((?:@[^@/\s\"]+/)?[^@\s\"]+)@[^\n]*:\n((?:[ \t]+[^\n]*\n?)+)")
RE_ENTRADA_DO_PNPM = re.compile(r"(?m)^  '?/?((?:@[^@/\s']+/)?[^@/\s']+)[@/](\d[^\s:'(_]*)[^\n]*:(?: \{\})?\n((?:    [^\n]*\n)*)")


def _nomes_do_bloco(corpo: str, recuo: str) -> set[str]:
    """Os pacotes listados em `dependencies:` e `optionalDependencies:` de uma entrada da trava."""
    return {n for bloco in re.finditer(rf"(?m)^{recuo}(?:optionalD|d)ependencies:\n((?:{recuo} +[^\n]*\n?)*)", corpo)
            for n in re.findall(r"(?m)^\s+[\"']?((?:@[^/\s\"']+/)?[^@:\s\"']+)", bloco.group(1))}


def _trava_yarn(texto: str, rel: str) -> tuple[list[Dependencia], dict[str, set[str]]]:
    projeto, saida, arestas = str(PurePosixPath(rel).parent), [], defaultdict(set)
    for m in RE_ENTRADA_DO_YARN.finditer(texto):
        versao = re.search(r"(?m)^[ \t]+version:?[ \t]+\"?([^\"\s]+)", m.group(2))
        if m.group(1) != "__metadata" and versao and not versao.group(1).startswith("0.0.0-use.local"):
            arestas[m.group(1)] |= _nomes_do_bloco(m.group(2), "  ")
            saida.append(Dependencia("npm", m.group(1), versao.group(1), rel, _linha(texto, m.start()), projeto, False))
    return saida, arestas


def _trava_pnpm(texto: str, rel: str) -> tuple[list[Dependencia], dict[str, set[str]]]:
    projeto, saida, arestas = str(PurePosixPath(rel).parent), [], defaultdict(set)
    for m in RE_ENTRADA_DO_PNPM.finditer(texto):
        arestas[m.group(1)] |= _nomes_do_bloco(m.group(3), "    ")
        if "resolution:" in m.group(3):  # `snapshots:` repete os nomes só com as ligações
            saida.append(Dependencia("npm", m.group(1), m.group(2), rel, _linha(texto, m.start()), projeto, False, "dev: true" in m.group(3)))
    return saida, arestas


def _npm(raiz: Path, arquivos: list[str], inventario: Inventario) -> None:
    travas = {str(PurePosixPath(a).parent): a for a in arquivos if PurePosixPath(a).name in ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml")}
    manifestos = {}
    for rel in arquivos:
        if PurePosixPath(rel).name == "package.json" and "/node_modules/" not in f"/{rel}":
            manifestos[str(PurePosixPath(rel).parent)] = (rel, _json(raiz / rel, inventario, rel))
    for pasta, rel in travas.items():
        texto = _ler(raiz / rel)
        if rel.endswith(".json"):
            encontradas = _trava_npm(raiz / rel, rel, inventario)
        else:
            encontradas, arestas = _trava_yarn(texto, rel) if rel.endswith("yarn.lock") else _trava_pnpm(texto, rel)
            declaradas = [m for p, (_, m) in manifestos.items() if p == pasta or pasta == "." or p.startswith(pasta + "/")]
            producao, dev = ({n for m in declaradas for n in (m.get(g) or {})} for g in ("dependencies", "devDependencies"))
            de_producao, quem_trouxe = _alcance_das_diretas(producao, arestas), _alcance_das_diretas(producao | dev, arestas)
            encontradas = [replace(d, direta=d.nome in producao | dev, dev=d.dev or bool(quem_trouxe.get(d.nome)) and d.nome not in de_producao,
                                   via="" if d.nome in producao | dev else de_producao.get(d.nome) or quem_trouxe.get(d.nome, "")) for d in encontradas]
        inventario.dependencias += encontradas
    for pasta, (rel, manifesto) in manifestos.items():
        if (no := (manifesto.get("engines") or {}).get("node")) and (maior := re.search(r"\d+", no)):
            inventario.plataformas.append(("node", maior.group(0), rel, 1, pasta))
        declaradas = {g: manifesto.get(g) or {} for g in ("dependencies", "devDependencies")}
        for pacote, produto in FRENTE.items():
            if maior := re.match(r"[\^~>=v\s]*(\d+)", str(declaradas["dependencies"].get(pacote, ""))):
                inventario.plataformas.append(("frente", f"{produto}|{maior.group(1)}", rel, 1, pasta))
        coberto = any(pasta == p or p == "." or pasta.startswith(p + "/") for p in travas)
        if coberto or not any(declaradas.values()):
            continue
        texto = _ler(raiz / rel)
        inventario.achados.append(Achado("sem-arquivo-de-trava", rel, 1, "package.json sem trava", "Nenhum package-lock.json, yarn.lock ou pnpm-lock.yaml versionado para ele."))
        for grupo, itens in declaradas.items():
            for nome, faixa in itens.items():
                versao, _ = _menor(faixa) if re.match(r"[\^~>=v\d]", str(faixa)) else ("", False)
                if versao:
                    inventario.dependencias.append(Dependencia("npm", nome, versao, rel, _linha(texto, texto.find(f'"{nome}"')), pasta, True, grupo == "devDependencies", False))


# ---------------------------------------------------------------- Python, GitHub Actions, imagens e JavaScript copiado
def _python(raiz: Path, arquivos: list[str], inventario: Inventario) -> None:
    for rel in arquivos:
        nome, projeto = PurePosixPath(rel).name, str(PurePosixPath(rel).parent)
        if re.fullmatch(r"(?i)[\w.-]*requirements[\w.-]*\.(?:txt|in)", nome) or re.search(r"(?i)(?:^|/)requirements/[\w.-]+\.txt$", rel):
            for i, linha in enumerate(_ler(raiz / rel).splitlines(), 1):
                if m := re.match(r"\s*([A-Za-z0-9][\w.-]*)\s*(?:\[[^\]]*\])?\s*(==|>=|~=|===)\s*([\w.!+-]+)", linha):
                    inventario.dependencias.append(Dependencia("PyPI", m.group(1), m.group(3), rel, i, projeto, True, bool(re.search(r"(?i)dev|test", nome)), "==" in m.group(2)))
        elif nome in ("poetry.lock", "uv.lock", "pdm.lock"):
            texto = _ler(raiz / rel)
            for m in re.finditer(r"(?m)^\[\[package\]\]\s*\nname = \"([^\"]+)\"\s*\nversion = \"([^\"]+)\"((?:\n(?!\[\[)[^\n]*)*)", texto):
                inventario.dependencias.append(Dependencia("PyPI", m.group(1), m.group(2), rel, _linha(texto, m.start()), projeto, False, 'category = "dev"' in m.group(3)))
        elif nome == "Pipfile.lock":
            for grupo, itens in _json(raiz / rel, inventario, rel).items():
                if grupo in ("default", "develop"):
                    inventario.dependencias += [Dependencia("PyPI", n, d["version"].lstrip("="), rel, 1, projeto, True, grupo == "develop") for n, d in itens.items() if d.get("version")]


def _acoes(raiz: Path, arquivos: list[str], inventario: Inventario) -> None:
    for rel in arquivos:
        if re.search(r"(?:^|/)\.github/(?:workflows|actions)/.*\.ya?ml$|(?:^|/)action\.ya?ml$", rel):
            texto = _ler(raiz / rel)
            for m in re.finditer(r"(?m)^\s*(?:-\s*)?uses:\s*[\"']?([\w.-]+/[\w.-]+)[\w./-]*@([\w./-]+)[\"']?[ \t]*(?:#\s*v?([\d.]+))?", texto):
                versao = m.group(3) or m.group(2).lstrip("v")
                if re.fullmatch(r"\d+(?:\.\d+)+", versao):
                    inventario.dependencias.append(Dependencia("GitHub Actions", m.group(1), versao, rel, _linha(texto, m.start(1)), "pipeline"))


def _imagens(raiz: Path, arquivos: list[str], inventario: Inventario) -> None:
    for rel in arquivos:
        nome = PurePosixPath(rel).name
        if re.search(r"(?i)^(?:[\w.-]*\.)?dockerfile", nome):
            texto = _ler(raiz / rel)
            argumentos = dict(re.findall(r"(?im)^\s*ARG\s+(\w+)=(\S+)", texto))
            achadas = [(m.group(1), m.start(1)) for m in re.finditer(r"(?im)^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", texto)]
        elif re.search(r"(?i)\.ya?ml$", nome):
            texto, argumentos = _ler(raiz / rel), {}
            achadas = [(m.group(1), m.start(1)) for m in re.finditer(r"(?m)^\s*(?:-\s*)?image:\s*[\"']?([\w./-]+:[\w.-]+)", texto)]
        elif nome == ".nvmrc" and (maior := re.search(r"\d+", _ler(raiz / rel))):
            inventario.plataformas.append(("node", maior.group(0), rel, 1, str(PurePosixPath(rel).parent)))
            continue
        else:
            continue
        for bruta, posicao in achadas:
            imagem = re.sub(r"\$\{?(\w+)(?::-[^}]*)?\}?", lambda v: argumentos.get(v.group(1), v.group(0)), bruta).split("@")[0]
            repositorio, _, etiqueta = imagem.rpartition(":") if ":" in imagem.split("/")[-1] else (imagem, "", "")
            if etiqueta:
                inventario.plataformas.append(("imagem", f"{repositorio}:{etiqueta}", rel, _linha(texto, posicao), nome))


def _nuvem(raiz: Path, arquivos: list[str], inventario: Inventario) -> None:
    """Runtime da Lambda, motor do RDS e versão do EKS declarados em Terraform, CloudFormation, SAM ou Serverless."""
    for rel in arquivos:
        if not re.search(r"(?i)\.(?:tf|ya?ml|json|template)$", rel) or not interessa(rel) or (raiz / rel).stat().st_size > LIMITE_DE_TEXTO:
            continue
        texto = _ler(raiz / rel)
        bloco = _item_de_yaml if re.search(r"(?i)\.ya?ml$", rel) else _bloco_ao_redor
        for m in re.finditer(r"(?i)\bruntime[\"']?\s*[:=]\s*[\"']?((?:dotnet(?:core)?[\d.]+\d|dotnet\d+|nodejs\d+\.x|python\d\.\d+|java\d+(?:\.al2)?|ruby\d\.\d|go1\.x))\b", texto):
            inventario.plataformas.append(("produto", f"aws-lambda|{m.group(1).lower()}|Lambda {m.group(1)}", rel, _linha(texto, m.start()), PurePosixPath(rel).name))
        for m in re.finditer(r"(?i)\bengine[\"']?\s*[:=]\s*[\"']?(postgres|aurora-postgresql|mysql)\b", texto):
            if versao := re.search(r"(?i)\bengine_?version[\"']?\s*[:=]\s*[\"']?(\d+(?:\.\d+)*)", bloco(texto, m.start())):
                inventario.plataformas.append(("produto", f"{BANCOS_GERENCIADOS[m.group(1).lower()]}|{versao.group(1)}|RDS {m.group(1)} {versao.group(1)}", rel, _linha(texto, m.start()),
                                               PurePosixPath(rel).name))
        for m in re.finditer(r"(?s)\"aws_eks_cluster\"\s+\"\w+\"\s*\{.{0,1500}?\n\s*version\s*=\s*\"(1\.\d+)\"|\bcluster_version\s*=\s*\"(1\.\d+)\"", texto):
            versao = m.group(1) or m.group(2)
            inventario.plataformas.append(("produto", f"amazon-eks|{versao}|EKS {versao}", rel, _linha(texto, m.end()), PurePosixPath(rel).name))


# nome do arquivo ou do banner → pacote no npm
BIBLIOTECAS = {"jquery": "jquery", "jquery-ui": "jquery-ui", "jquery.ui": "jquery-ui", "bootstrap": "bootstrap", "bootstrap.bundle": "bootstrap", "angular": "angular", "angularjs": "angular",
               "moment": "moment", "moment-with-locales": "moment", "lodash": "lodash", "lodash.core": "lodash", "underscore": "underscore", "handlebars": "handlebars", "knockout": "knockout",
               "vue": "vue", "react-dom": "react-dom", "axios": "axios", "purify": "dompurify", "dompurify": "dompurify", "ckeditor": "ckeditor4", "tinymce": "tinymce", "summernote": "summernote",
               "select2": "select2", "jquery.validate": "jquery-validation", "jquery-validate": "jquery-validation", "backbone": "backbone", "swagger-ui": "swagger-ui-dist", "mustache": "mustache",
               "bootstrap-table": "bootstrap-table", "bootstrap-select": "bootstrap-select", "datatables": "datatables.net", "jquery.datatables": "datatables.net", "highcharts": "highcharts",
               "chart": "chart.js", "quill": "quill", "marked": "marked", "showdown": "showdown", "pdf": "pdfjs-dist", "prism": "prismjs", "socket.io": "socket.io-client", "less": "less",
               "twitter-bootstrap": "bootstrap", "jqueryui": "jquery-ui", "angular.js": "angular", "moment.js": "moment", "lodash.js": "lodash", "handlebars.js": "handlebars"}
RE_ARQUIVO_JS = re.compile(r"(?i)^([a-z][\w.-]*?)(?:[-.](\d+\.\d+(?:\.\d+)?(?:-[\w.]+)?))?(?:\.slim)?(?:\.min)?\.js$")
RE_BANNER = re.compile(r"(?i)(jQuery UI|jQuery Validation|jQuery|Bootstrap|AngularJS|moment\.js|lodash|Underscore\.js|handlebars|Knockout|Vue\.js|DOMPurify|axios|Backbone\.js|Select2|TinyMCE|Mustache)"
                       r"[^\n]{0,60}?\bv?(\d+\.\d+\.\d+)")
RE_VERSAO_NO_CORPO = re.compile(r"(?i)(?:@version|version\s*[:=]\s*[\"']?|\bv)\s*(\d+\.\d+\.\d+)")
RE_CDN = re.compile(r"https?:(?://)(?:cdnjs\.cloudflare\.com/ajax/libs/([\w.-]+)/([\d.]+[\w.-]*)/|(?:cdn\.jsdelivr\.net/npm|unpkg\.com)/((?:@[\w-]+/)?[\w.-]+)@(\d[\w.-]*)|"
                    r"code\.jquery\.com/(jquery|ui)[-/](\d+\.\d+\.\d+)|(?:maxcdn|stackpath|netdna)\.bootstrapcdn\.com/(bootstrap)/([\d.]+)|ajax\.(?:googleapis|aspnetcdn)\.com/ajax/(?:libs/)?"
                    r"([\w.]+)/(\d+\.\d+(?:\.\d+)?))", re.I)


def _javascript_copiado(raiz: Path, arquivos: list[str], inventario: Inventario) -> None:
    vistos = set()
    for rel in arquivos:
        nome = PurePosixPath(rel).name
        if nome.endswith(".js") and "/node_modules/" not in f"/{rel}" and (m := RE_ARQUIVO_JS.match(nome)) and m.group(1).lower() in BIBLIOTECAS:
            pacote, versao = BIBLIOTECAS[m.group(1).lower()], m.group(2)
            if not versao or versao.count(".") < 2:
                cabeca = _ler(raiz / rel)[:1500]
                banner = RE_BANNER.search(cabeca) or RE_VERSAO_NO_CORPO.search(cabeca)
                versao = banner.group(banner.lastindex) if banner else ""
            if versao and (pacote, versao) not in vistos:
                vistos.add((pacote, versao))
                inventario.dependencias.append(Dependencia("npm", pacote, versao, rel, 1, "biblioteca copiada para o repositório"))
        elif re.search(r"(?i)\.(?:cshtml|html?|aspx|ascx|master|razor|vue)$", nome):
            texto = _ler(raiz / rel)
            for m in RE_CDN.finditer(texto) if "http" in texto else ():
                nome_cdn, versao = next(((m.group(i), m.group(i + 1)) for i in range(1, 10, 2) if m.group(i)), ("", ""))
                pacote = "jquery-ui" if nome_cdn == "ui" else BIBLIOTECAS.get(nome_cdn.lower(), nome_cdn)
                if (pacote, versao) not in vistos and re.match(r"\d+\.\d+", versao):
                    vistos.add((pacote, versao))
                    inventario.dependencias.append(Dependencia("npm", pacote, versao, rel, _linha(texto, m.start()), "script de CDN"))
        elif nome == "libman.json":
            for item in _json(raiz / rel, inventario, rel).get("libraries") or []:
                nome_lib, _, versao = str(item.get("library", "")).rpartition("@")
                if nome_lib and re.match(r"\d", versao):
                    inventario.dependencias.append(Dependencia("npm", BIBLIOTECAS.get(nome_lib.lower(), nome_lib), versao, rel, 1, "libman"))


def coletar(raiz: Path, arquivos: list[str]) -> Inventario:
    """`arquivos`: caminhos relativos com `/`. O project.assets.json é lido do disco mesmo sem estar no git."""
    inventario = Inventario()
    uteis = [a for a in arquivos if (raiz / a).is_file()]
    for leitor in (_dotnet, _npm, _python, _acoes, _imagens, _nuvem, _javascript_copiado):
        leitor(raiz, uteis, inventario)
    return inventario


# ---------------------------------------------------------------- avaliação
# Pacotes que o runtime do .NET moderno já traz: em execução vale a versão dele, não a do pacote.
DA_PLATAFORMA = re.compile(r"^System\.(?:Net\.Http|Net\.Security|Text\.RegularExpressions|Text\.Json|Text\.Encodings\.Web|Private\.Uri|Security\.Cryptography\.X509Certificates|"
                           r"Security\.Cryptography\.Algorithms|IO\.(?:Packaging|Pipelines|Compression)|Net\.WebSockets|Net\.Sockets|Formats\.Asn1|Collections\.Immutable)$|"
                           r"^Microsoft\.NETCore\.(?:App|Jit)$|^Microsoft\.AspNetCore\.App$", re.I)
# nome da imagem → produto na tabela de fim de suporte (.NET e Node têm fonte própria)
IMAGENS = {"alpine": "alpine-linux", "amazonlinux": "amazon-linux", "rockylinux": "rocky-linux", "postgres": "postgresql", "postgis": "postgresql", "mongo": "mongodb",
           "kafka": "apache-kafka", "golang": "go", "openjdk": "eclipse-temurin", "temurin": "eclipse-temurin", "redis-stack": "redis", "opensearch": "",
           **{n: n for n in ("ubuntu", "debian", "centos", "almalinux", "mysql", "mariadb", "redis", "valkey", "memcached", "rabbitmq", "zookeeper", "elasticsearch", "kibana", "nginx", "haproxy",
                             "traefik", "tomcat", "keycloak", "grafana", "python", "php", "ruby", "eclipse-temurin")}}
FRENTE = {"@angular/core": "angular", "angular": "angularjs", "vue": "vue", "next": "nextjs", "nuxt": "nuxt"}
BANCOS_GERENCIADOS = {"postgres": "amazon-rds-postgresql", "aurora-postgresql": "amazon-aurora-postgresql", "mysql": "amazon-rds-mysql"}


def _texto_das_falhas(falhas: list[dict]) -> str:
    nomes = [v["cve"] or v["id"] for v in falhas]
    pior_delas = falhas[0]
    kev = [v["cve"] for v in falhas if v["kev"]]
    risco = max((v["epss"] or 0 for v in falhas), default=0)
    return (f"{len(falhas)} falha(s) conhecida(s): {', '.join(nomes[:5])}{'…' if len(nomes) > 5 else ''}. " +
            (f"Explorada em ataques reais (CISA KEV): {', '.join(kev[:3])}. " if kev else "") +
            (f"Chance de exploração em 30 dias: {risco:.0%} (EPSS). " if risco >= 0.1 else "") +
            (f"A pior: {pior_delas['resumo'].rstrip('.')}. " if pior_delas["resumo"] else ""))


def _agrupadas(dependencias: list[Dependencia]) -> list[tuple[list[Dependencia], bool]]:
    """Um grupo por pacote e versão, com o uso principal na frente, e se em execução quem vale é a plataforma, não o pacote."""
    grupos: dict[tuple[str, str, str], list[Dependencia]] = defaultdict(list)
    for d in dependencias:
        grupos[(d.eco, base.nome_pacote(d.eco, d.nome), d.versao)].append(d)
    ordenados = [sorted(usos, key=lambda d: (d.dev, not d.direta, d.arquivo)) for usos in grupos.values()]
    return [(usos, usos[0].eco == "NuGet" and bool(DA_PLATAFORMA.match(usos[0].nome)) and all(re.match(r"net(?:coreapp[3-9]|[5-9]\.|\d\d\.)", d.tfm) for d in usos)) for usos in ordenados]


def _pacotes(con: sqlite3.Connection, dependencias: list[Dependencia]) -> list[Achado]:
    achados = []
    for usos, da_plataforma in _agrupadas(dependencias):
        principal, dev, exata = usos[0], all(d.dev for d in usos), any(d.exata for d in usos)
        eco, versao = principal.eco, principal.versao
        falhas = base.vulnerabilidades(con, eco, principal.nome, versao)
        if not falhas:
            continue
        rotulo = f"{principal.nome} {versao}"
        projetos = sorted({d.projeto for d in usos if d.projeto and d.projeto != "."})
        onde = f"Usado por {', '.join(projetos[:5])}{f' e mais {len(projetos) - 5}' if len(projetos) > 5 else ''}. " if projetos else ""
        via = f"Chega por `{principal.via}`. " if principal.via and not principal.direta else ""
        if falhas[0]["malicioso"]:
            achados.append(Achado("pacote-malicioso", principal.arquivo, principal.linha, rotulo, f"{falhas[0]['resumo']} ({falhas[0]['id']}). {onde}", PROVADO if exata else CANDIDATO))
            continue
        gravidade = pior(*(v["severidade"] or "media" for v in falhas))
        if any(v["kev"] for v in falhas):
            gravidade = "critica"
        elif max((v["epss"] or 0 for v in falhas), default=0) >= 0.5:
            gravidade = pior(gravidade, "alta")
        if da_plataforma:
            gravidade = "baixa"
        elif dev:
            gravidade = rebaixar(gravidade, 2 if gravidade != "critica" else 1)
        corrigida = base.maior_correcao(eco, falhas)
        conserto = f"Versão que resolve todas: {corrigida}. " if corrigida else "Ainda não há versão que resolva todas: troque o pacote ou isole o uso. "
        nota = "Em execução vale a versão do runtime do .NET, não a do pacote: mantenha o runtime atualizado. " if da_plataforma else \
            "Só em desenvolvimento ou build. " if dev else ""
        nota += "" if exata else "Versão mínima da faixa, sem arquivo de trava. "
        achados.append(Achado("pacote-vulneravel", principal.arquivo, principal.linha, rotulo, (_texto_das_falhas(falhas) + conserto + via + onde + nota).strip(),
                              PROVADO if exata and not da_plataforma else CANDIDATO, gravidade))
    return achados


def _data(iso: str) -> str:
    return "/".join(reversed(iso.split("-"))) if iso else ""


def _plataformas(con: sqlite3.Connection, plataformas: list[tuple[str, str, str, int, str]], hoje: date) -> list[Achado]:
    grupos: dict[tuple[str, str], list[tuple[str, int, str]]] = defaultdict(list)
    for tipo, versao, arquivo, linha, projeto in plataformas:
        if tipo == "imagem":
            repositorio, _, etiqueta = versao.rpartition(":")
            nome = repositorio.split("/")[-1].lower()
            numero = re.match(r"(\d+(?:\.\d+)*)", etiqueta)
            if "/dotnet/" in f"/{repositorio}" and nome in ("aspnet", "runtime", "runtime-deps", "sdk") and numero:
                partes = numero.group(1).split(".")
                grupos[(".NET", ".".join(partes[:2]) if len(partes) > 1 else f"{partes[0]}.0")].append((arquivo, linha, f"imagem {nome}:{etiqueta}"))
                if len(partes) > 2 and (cves := base.cves_do_runtime(con, ".".join(partes[:2]), numero.group(1))):
                    grupos[("remendo", f"{numero.group(1)}|{len(cves)}|{', '.join(cves[-3:])}")].append((arquivo, linha, f"imagem {nome}:{etiqueta}"))
            elif nome == "node" and numero:
                grupos[("Node", numero.group(1).split(".")[0])].append((arquivo, linha, f"imagem node:{etiqueta}"))
            elif produto := "mssqlserver" if repositorio.endswith("mssql/server") else IMAGENS.get(nome, ""):
                grupos[("produto", f"{produto}|{re.split(r'[-_]', etiqueta)[0]}|imagem {nome}:{etiqueta}")].append((arquivo, linha, nome))
        elif tipo == "tfm":
            if m := re.match(r"net(?:coreapp)?(\d+\.\d+)", versao):
                grupos[(".NET", m.group(1))].append((arquivo, linha, projeto))
            elif m := re.fullmatch(r"net([234]\d{1,2})", versao.split("-")[0]):
                numero = ".".join(m.group(1)) if m.group(1) != "40" else "4.0"
                grupos[("produto", f"dotnetfx|{numero}|.NET Framework {numero}")].append((arquivo, linha, projeto))
        elif tipo == "sdk":
            grupos[(".NET", ".".join(versao.split(".")[:2]))].append((arquivo, linha, "global.json"))
        elif tipo == "node":
            grupos[("Node", versao)].append((arquivo, linha, projeto))
        elif tipo == "frente":
            grupos[("produto", f"{versao}|{versao.replace('|', ' ')}")].append((arquivo, linha, projeto))
        elif tipo == "produto":
            grupos[(tipo, versao)].append((arquivo, linha, projeto))
    achados = []
    for (tipo, versao), usos in sorted(grupos.items()):
        arquivo, linha, _ = min(usos, key=lambda u: (de_teste(u[0]), u[0]))
        quem = ", ".join(sorted({u[2] for u in usos if u[2] != "."})[:6])
        so_teste = all(de_teste(u[0]) or RE_PROJETO_DE_TESTE.search(u[0]) for u in usos)
        gravidade = "baixa" if so_teste else ""
        if tipo == "remendo":
            instalada, total, exemplos = versao.split("|")
            achados.append(Achado("plataforma-sem-suporte", arquivo, linha, f"imagem .NET {instalada}", f"Imagem presa numa versão com {total} CVE(s) já corrigida(s) depois ({exemplos}). "
                                  f"Use a etiqueta do canal (`8.0`) ou atualize a cada mês. {quem}.", PROVADO, "alta"))
        elif tipo == "produto":
            produto, numero, rotulo = versao.split("|")
            suporte = base.suporte_de(con, produto, numero, hoje)
            if suporte and suporte["vencido"]:
                so_local = all(re.search(r"(?i)compose[\w.-]*\.ya?ml$", u[0]) for u in usos)
                achados.append(Achado("plataforma-sem-suporte", arquivo, linha, rotulo, f"Sem correção de segurança{' desde ' + _data(suporte['fim']) if suporte['fim'] else ''}. Em uso por: {quem}.",
                                      PROVADO, gravidade or ("media" if so_local or produto in FRENTE.values() else "")))
        else:
            suporte = base.suporte_dotnet(con, versao, hoje) if tipo == ".NET" else base.suporte_node(con, versao, hoje)
            if suporte and suporte["vencido"]:
                achados.append(Achado("plataforma-sem-suporte", arquivo, linha, f"{tipo} {versao}", f"Sem correção de segurança desde {_data(suporte['fim'])}. Em uso por: {quem}.", PROVADO, gravidade))
    return achados


PLATAFORMAS = {  # qual → (como aparece, o que são as aplicações, o que o código não mostra)
    "iis": (".NET Framework no IIS", "em ASP.NET do .NET Framework", "se o servidor já recebeu a correção, que vale para o servidor inteiro, com os outros sites dele"),
    "dotnet": ("runtime do .NET", "em .NET", "a versão do runtime que está no ar: a imagem publicada antes da correção continua com a falha, mesmo com a etiqueta do canal")}


def _aplicacoes(plataformas: list[tuple[str, str, str, int, str]], qual: str) -> list[tuple[str, int, str]]:
    return sorted({(arquivo, linha, projeto) for tipo, _, arquivo, linha, projeto in plataformas if tipo == qual and not de_teste(arquivo) and not RE_PROJETO_DE_TESTE.search(arquivo)})


def _servidor(con: sqlite3.Connection, plataformas: list[tuple[str, str, str, int, str]], hoje: date) -> list[Achado]:
    """Aplicação cuja plataforma tem falha explorada no último ano. Um achado por plataforma em cada repositório."""
    achados = []
    for qual, (rotulo, quais, nao_mostra) in PLATAFORMAS.items():
        usos = _aplicacoes(plataformas, qual)
        if not usos or not (exploradas := base.exploradas_na_plataforma(con, qual, hoje)):
            continue
        nova, nomes = exploradas[0], list(dict.fromkeys(projeto for _, _, projeto in usos))
        recente = nova["incluido"] >= f"{hoje - timedelta(days=180):%Y-%m-%d}"
        achados.append(Achado("servidor-com-falha-explorada", usos[0][0], usos[0][1], f"{rotulo}: {nova['cve']}",
                              f"{len(nomes)} aplicação(ões) {quais}: {', '.join(nomes[:6])}{f' e mais {len(nomes) - 6}' if len(nomes) > 6 else ''}. {nova['cve']} está no catálogo da CISA de falhas "
                              f"exploradas desde {_data(nova['incluido'])}{', com uso em ransomware' if nova['resgate'] == 'Known' else ''}. O código não mostra {nao_mostra}." +
                              (f" Do último ano também: {', '.join(x['cve'] for x in exploradas[1:4])}." if exploradas[1:] else ""), CANDIDATO, "critica" if recente else "alta"))
    return achados


def resumo(inventario: Inventario) -> dict:
    """O que a ficha do repositório guarda para o aviso de falha explorada (exploradas.py): pacote por versão e aplicações por plataforma."""
    return {"pacotes": [[usos[0].eco, usos[0].nome, usos[0].versao, usos[0].arquivo, all(d.dev for d in usos), any(d.exata for d in usos)]
                        for usos, da_plataforma in _agrupadas(inventario.dependencias) if not da_plataforma],
            **{qual: list(dict.fromkeys(projeto for _, _, projeto in _aplicacoes(inventario.plataformas, qual))) for qual in PLATAFORMAS}}


def avaliar(con: sqlite3.Connection, inventario: Inventario, hoje: date | None = None) -> list[Achado]:
    hoje = hoje or date.today()
    return inventario.achados + _pacotes(con, inventario.dependencias) + _plataformas(con, inventario.plataformas, hoje) + _servidor(con, inventario.plataformas, hoje)
