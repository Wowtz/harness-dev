#!/usr/bin/env python3
"""Árvore de trabalhos do /reuso-granular: leitura única para o validador, os hooks, o MCP e o remover_criado.

Um trabalho pode ter `papel: raiz` (planeja e conduz o todo, não autoriza escrita de código) ou `papel: parte`
(dona exclusiva dos arquivos da lista dela, filha de um raiz pelo `pai:`).

Paralelo por arquivo, no mesmo checkout: várias partes ficam em `aprovado` ao mesmo tempo, cada uma escrevendo só
nos arquivos dela. O que impede uma sessão de escrever no arquivo de outra parte é o vínculo de sessão: o hook
`vinculo_sessao.py` (UserPromptSubmit) grava em `.harness/sessoes-arvore.json` que a sessão aberta com
`/reuso-granular --parte <slug>` é aquela parte, e o portão só libera a lista da parte para a sessão dela. A sessão
aberta com qualquer outra forma de `/reuso-granular` é do raiz.

Validação no fim: a parte valida só a estrutura dos arquivos dela (as irmãs estão escrevendo no mesmo checkout, e o
build de uma vê a outra pela metade). Build, estilo, testes, cobertura, critérios e escopo rodam no raiz, na
integração. O `--fechamento` de uma parte grava `trabalhos/<slug>.entrega.json` com o hash de cada arquivo dela; na
integração, arquivo de parte que mudou depois da entrega é escopo.

Uso por linha de comando (só leitura):
  python .harness/arvore_trabalhos.py status <slug-raiz>    # estado de cada parte, inclusive de outro repositório
  python .harness/arvore_trabalhos.py checar <slug-raiz>    # checagens da partição (saída 1 quando alguma falha)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

REGISTRO_SESSOES = "sessoes-arvore.json"
ESTADOS_DO_PAI_PARA_ESCREVER = ("particionado",)
ESTADOS_DO_PAI_PARA_VALIDAR = ("particionado", "concluido")
RE_SLUG = re.compile(r"^[\w.-]+$")
RE_DECISAO_ABERTA = re.compile(r"decis[aã]o:\s*aberta", re.IGNORECASE)
RE_CRITERIO = re.compile(r"\bC\d+\b")
RE_CAMINHO = re.compile(r"`([^`\n]+\.[A-Za-z0-9]{1,8})`|(?<![\w/.-])((?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]{1,8})\b")


@dataclass(frozen=True)
class Trabalho:
    slug: str
    texto: str
    veredito: str
    papel: str
    pai: str
    filhos: tuple[str, ...]
    onda: str
    ordem: str
    repositorio_pai: str
    repositorios: tuple[str, ...]
    pausado: str


def _valor(texto: str, campo: str) -> str:
    achado = re.search(rf"^\s*{re.escape(campo)}:\s*(.*?)\s*$", texto, flags=re.MULTILINE)
    return achado.group(1).strip(" `'\"") if achado else ""


def _primeira_palavra(valor: str) -> str:
    achado = re.match(r"[\w-]+", valor)
    return achado.group(0).lower() if achado else ""


def _itens(texto: str, campo: str) -> list[str]:
    linhas = texto.splitlines()
    for indice, linha in enumerate(linhas):
        achado = re.match(rf"^\s*{re.escape(campo)}:\s*(.*?)\s*$", linha)
        if not achado:
            continue
        valor = achado.group(1).strip()
        if valor:
            return [i.strip(" `'\"") for i in valor.strip("[]").split(",") if i.strip(" `'\"")]
        itens = []
        for seguinte in linhas[indice + 1:]:
            item = re.match(r"^\s*-\s+(.+?)\s*$", seguinte)
            if not item:
                break
            itens.append(item.group(1).strip(" `'\""))
        return itens
    return []


def _lista(texto: str, campo: str) -> tuple[str, ...]:
    itens = (i for bruto in _itens(texto, campo) for i in re.split(r"\s+", bruto))
    return tuple(dict.fromkeys(i for i in itens if i and RE_SLUG.match(i)))


def ler(caminho: Path) -> Trabalho:
    texto = caminho.read_text(encoding="utf-8", errors="replace")
    pausado = _valor(texto, "pausado")
    return Trabalho(
        slug=caminho.stem,
        texto=texto,
        veredito=_primeira_palavra(_valor(texto, "veredito")),
        papel=_primeira_palavra(_valor(texto, "papel")),
        pai=_valor(texto, "pai"),
        filhos=_lista(texto, "filhos"),
        onda=_valor(texto, "onda"),
        ordem=_valor(texto, "ordem"),
        repositorio_pai=_valor(texto, "repositorio-pai"),
        repositorios=tuple(_itens(texto, "repositorios")),
        pausado="" if pausado.lower() in ("", "nao", "não", "false") else pausado,
    )


def trabalhos(pasta: Path) -> dict[str, Trabalho]:
    """Todos os trabalhos de `.harness/trabalhos/`, por slug."""
    diretorio = pasta / "trabalhos"
    if not diretorio.is_dir():
        return {}
    return {p.stem: ler(p) for p in sorted(diretorio.glob("*.md")) if p.name != "README.md"}


def pai_de(trabalho: Trabalho, todos: dict[str, Trabalho]) -> Trabalho | None:
    if trabalho.pai in todos:
        return todos[trabalho.pai]
    if trabalho.pai and trabalho.repositorio_pai:
        caminho = Path(trabalho.repositorio_pai).expanduser() / ".harness" / "trabalhos" / f"{trabalho.pai}.md"
        if caminho.is_file():
            return ler(caminho)
    return None


def partes_locais(raiz_trabalho: Trabalho, todos: dict[str, Trabalho]) -> list[Trabalho]:
    """As partes vivas do raiz que moram neste repositório, na ordem de `filhos:`. Parte `cancelado` não entrega nada."""
    return [todos[s] for s in raiz_trabalho.filhos
            if s in todos and todos[s].papel == "parte" and todos[s].veredito != "cancelado"]


def irmas(trabalho: Trabalho, todos: dict[str, Trabalho]) -> list[Trabalho]:
    return [o for s, o in todos.items() if s != trabalho.slug and o.papel == "parte" and o.pai == trabalho.pai]


def raizes_ativas(todos: dict[str, Trabalho]) -> list[Trabalho]:
    return [t for t in todos.values() if t.papel == "raiz" and t.veredito not in ("concluido", "cancelado")]


# ---------------------------------------------------------------- vínculo de sessão
def _limpar_sessao(sessao: str | None) -> str:
    return re.sub(r"[^\w-]", "", str(sessao or ""))


def sessoes(pasta: Path) -> dict:
    try:
        dados = json.loads((pasta / REGISTRO_SESSOES).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return dados if isinstance(dados, dict) else {}


def vincular(pasta: Path, sessao: str, slug: str | None, papel: str) -> None:
    """Liga a sessão a uma parte (ou ao raiz). Uma parte tem uma sessão só: abrir de novo transfere o vínculo."""
    chave = _limpar_sessao(sessao)
    if not chave:
        return
    dados = {s: v for s, v in sessoes(pasta).items()
             if not (papel == "parte" and slug and v.get("papel") == "parte" and v.get("slug") == slug)}
    dados[chave] = {"papel": papel, "slug": slug, "quando": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    destino = pasta / REGISTRO_SESSOES
    provisorio = destino.with_name(destino.name + ".tmp")
    provisorio.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(provisorio, destino)


def vinculo(pasta: Path, sessao: str | None) -> dict | None:
    chave = _limpar_sessao(sessao)
    return sessoes(pasta).get(chave) if chave else None


def sessao_da_parte(pasta: Path, slug: str) -> str | None:
    for sessao, dados in sessoes(pasta).items():
        if dados.get("papel") == "parte" and dados.get("slug") == slug:
            return sessao
    return None


# ---------------------------------------------------------------- autoridade
def motivo_sem_autoridade(trabalho: Trabalho, pasta: Path, todos: dict[str, Trabalho] | None = None,
                          estados_do_pai: tuple[str, ...] = ESTADOS_DO_PAI_PARA_ESCREVER,
                          sessao: str | None = None, conferir_sessao: bool = False) -> str | None:
    """Por que este trabalho não autoriza escrita (ou não valida); None quando autoriza.

    Não olha o veredito do próprio trabalho: quem chama já filtrou `aprovado` ou `concluido`. Com `conferir_sessao`
    (o portão), a parte só autoriza a sessão ligada a ela."""
    todos = trabalhos(pasta) if todos is None else todos
    if trabalho.papel == "raiz":
        return (f"{trabalho.slug} é raiz: planeja a árvore e não autoriza escrita de código; quem autoriza é a parte "
                "dona do arquivo, na sessão dela")
    if trabalho.papel != "parte":
        return None
    pai = pai_de(trabalho, todos)
    if pai is None:
        return (f"a parte {trabalho.slug} aponta para o raiz `{trabalho.pai or '?'}`, que não foi encontrado "
                "(confira `pai:` e, se o raiz mora em outro repositório, `repositorio-pai:`)")
    if pai.veredito not in estados_do_pai:
        return (f"o raiz {pai.slug} está em `{pai.veredito or '?'}`; a parte {trabalho.slug} só vale com o raiz em "
                + " ou ".join(f"`{e}`" for e in estados_do_pai))
    if pai.pausado and estados_do_pai == ESTADOS_DO_PAI_PARA_ESCREVER:
        return f"o raiz {pai.slug} está pausado ({pai.pausado}); retome com /reuso-granular --retomar {pai.slug}"
    if pai.filhos and trabalho.slug not in pai.filhos:
        return f"a parte {trabalho.slug} não está em `filhos:` do raiz {pai.slug}"
    if conferir_sessao:
        dono = sessao_da_parte(pasta, trabalho.slug)
        atual = vinculo(pasta, sessao)
        if dono is None:
            return (f"a parte {trabalho.slug} ainda não tem sessão: abra uma com `/reuso-granular --parte "
                    f"{trabalho.slug}`, e só ela escreve nos arquivos da parte")
        if dono != _limpar_sessao(sessao):
            quem = (f"desta sessão é {atual.get('papel')} {atual.get('slug') or ''}".rstrip() if atual
                    else "esta sessão não está ligada a nenhuma parte")
            return (f"o arquivo é da parte {trabalho.slug}, que escreve só na sessão dela ({dono[:8]}…); o vínculo "
                    f"{quem}. Cada arquivo tem uma dona: peça à sessão da parte, ou mude a partição no raiz")
    return None


# ---------------------------------------------------------------- entrega
def hash_conteudo(caminho: Path) -> str | None:
    try:
        return hashlib.sha256(caminho.read_bytes()).hexdigest()
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None


def gravar_entrega(pasta: Path, slug: str, raiz: Path, caminhos: list[str]) -> Path:
    destino = pasta / "trabalhos" / f"{slug}.entrega.json"
    dados = {"slug": slug, "quando": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "arquivos": {rel: hash_conteudo(raiz / rel) for rel in caminhos}}
    destino.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destino


def entrega(pasta: Path, slug: str) -> dict | None:
    try:
        dados = json.loads((pasta / "trabalhos" / f"{slug}.entrega.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return dados if isinstance(dados, dict) and isinstance(dados.get("arquivos"), dict) else None


# ---------------------------------------------------------------- requisitos de estado (o que tem de estar provado)
# Um bugfix com o diff colado pelo humano chegou a `aprovado` sem causa raiz nem fluxo da porta, e a correção não
# corrigia (CL-573). Entrar em pendente/aprovado agora exige o atestado de `requisitos_trabalho.py`, que confere o
# trabalho contra o mapa; aqui fica só o que é barato (texto e atestado), lido pelo portão e pelo validador.
ESTADOS_COM_REQUISITOS = ("pendente", "aprovado", "particionado")
RE_SIMBOLO_HASH = re.compile(r"(?<![\w.@])([A-Za-z_][\w.]*)@([0-9a-f]{6,64})\b")
RE_PORTA = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\**porta\**:[ \t]*`?([^`\n]+?)`?[ \t]*$", re.IGNORECASE | re.MULTILINE)


def secao_inteira(texto: str, titulo: str) -> str:
    """Corpo da seção `#… <titulo>` até o próximo título de nível igual ou maior (subtítulos ficam dentro)."""
    achado = re.search(rf"^(#+)[ \t]*{titulo}\b.*$", texto, flags=re.MULTILINE | re.IGNORECASE)
    if not achado:
        return ""
    fim = re.search(rf"^#{{1,{len(achado.group(1))}}}[ \t]", texto[achado.end():], flags=re.MULTILINE)
    return texto[achado.end():achado.end() + fim.start()] if fim else texto[achado.end():]


def tipo_do_trabalho(texto: str) -> str:
    return _primeira_palavra(_valor(texto, "tipo"))


def portas(texto: str) -> list[str]:
    return list(dict.fromkeys(m.group(1).strip() for m in RE_PORTA.finditer(texto) if m.group(1).strip()))


def causas(texto: str) -> list[tuple[str, str]]:
    return list(dict.fromkeys(RE_SIMBOLO_HASH.findall(secao_inteira(texto, "Causa raiz"))))


def lacunas_estruturais(texto: str) -> list[str]:
    """O que falta no texto do trabalho, sem consultar o mapa. Bugfix (fora a parte de uma árvore, que herda a causa
    do raiz) precisa de `## Causa raiz` com `símbolo@hash` e de `porta:` — mesmo quando o humano colou o diff."""
    if tipo_do_trabalho(texto) != "bugfix" or _primeira_palavra(_valor(texto, "papel")) == "parte":
        return []
    faltas = []
    if not secao_inteira(texto, "Causa raiz").strip():
        faltas.append("bugfix sem `## Causa raiz` (sintoma, `símbolo@hash`, `arquivo:linha`, teste de regressão)")
    elif not causas(texto):
        faltas.append("`## Causa raiz` sem `símbolo@hash` do catálogo (harness_no do símbolo onde o defeito está)")
    if not portas(texto):
        faltas.append("bugfix sem `porta: <VERBO /rota | símbolo>` — a porta cujo harness_fluxo alcança a causa raiz")
    return faltas


def assinatura_requisitos(texto: str) -> str:
    """O que o atestado cobre: tipo, causa raiz, portas e arquivos autorizados. Mudou um deles, confira de novo."""
    partes = (tipo_do_trabalho(texto), secao_inteira(texto, "Causa raiz"), "\n".join(portas(texto)),
              secao_inteira(texto, "Arquivos autorizados"))
    return hashlib.sha256(re.sub(r"\s+", " ", "\x1f".join(partes)).strip().encode("utf-8")).hexdigest()[:16]


def carimbo_catalogo(pasta: Path) -> str:
    try:
        estado = (pasta / "catalogo.json").stat()
    except OSError:
        return ""
    return f"{estado.st_size}:{estado.st_mtime_ns}"


def gravar_atestado(pasta: Path, slug: str, texto: str, resumo: dict) -> Path:
    destino = pasta / "trabalhos" / f"{slug}.requisitos.json"
    dados = {"slug": slug, "quando": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "assinatura": assinatura_requisitos(texto), "catalogo": carimbo_catalogo(pasta), **resumo}
    destino.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destino


def motivo_para_estado(pasta: Path, slug: str, texto_novo: str, veredito_anterior: str) -> str | None:
    """Por que o trabalho não pode ENTRAR em pendente/aprovado/particionado agora; None quando pode."""
    novo = _primeira_palavra(_valor(texto_novo, "veredito"))
    if novo not in ESTADOS_COM_REQUISITOS or novo == veredito_anterior:
        return None
    if _primeira_palavra(_valor(texto_novo, "papel")) == "parte":
        return None
    comando = f"`python .harness/requisitos_trabalho.py {slug}`"
    faltas = lacunas_estruturais(texto_novo)
    if faltas:
        return (f"o trabalho {slug} não entra em `{novo}`: " + "; ".join(faltas)
                + f". Diff colado pelo humano não substitui levantamento, fluxo e fotografia. Complete e rode {comando}.")
    try:
        atestado = json.loads((pasta / "trabalhos" / f"{slug}.requisitos.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        atestado = None
    if not isinstance(atestado, dict):
        return f"o trabalho {slug} não entra em `{novo}` sem conferir os requisitos no mapa: rode {comando}"
    if atestado.get("assinatura") != assinatura_requisitos(texto_novo):
        return (f"o atestado de {slug} é de outra versão da causa raiz, das portas ou dos arquivos autorizados: "
                f"rode {comando} de novo")
    if atestado.get("catalogo") != carimbo_catalogo(pasta):
        return f"o catálogo mudou depois do atestado de {slug}: refaça a fotografia e rode {comando} de novo"
    return None


# ---------------------------------------------------------------- status e checagens (linha de comando)
def _secao(texto: str, titulo: str) -> str:
    achado = re.search(rf"^#+\s*{titulo}.*?$(.*?)(?=^#+\s|\Z)", texto, flags=re.MULTILINE | re.DOTALL | re.IGNORECASE)
    return achado.group(1) if achado else ""


def _versao_do_nucleo(repositorio: Path) -> str:
    try:
        return json.loads((repositorio / ".harness" / "nucleo.json").read_text(encoding="utf-8-sig")).get("versao", "?")
    except (OSError, json.JSONDecodeError):
        return "sem harness"


def _parte_em(repositorios: list[Path], slug: str) -> tuple[Path, Trabalho] | None:
    for repositorio in repositorios:
        caminho = repositorio / ".harness" / "trabalhos" / f"{slug}.md"
        if caminho.is_file():
            return repositorio, ler(caminho)
    return None


def arvore_completa(pasta: Path, slug_raiz: str) -> tuple[Trabalho, list[tuple[str, Path | None, Trabalho | None]]]:
    """(raiz, [(slug, repositório, parte)]) com as partes de outro repositório lidas pelos `repositorios:` do raiz."""
    todos = trabalhos(pasta)
    if slug_raiz not in todos or todos[slug_raiz].papel != "raiz":
        raise SystemExit(f"{slug_raiz} não é um raiz do /reuso-granular em {pasta / 'trabalhos'}")
    raiz = todos[slug_raiz]
    aqui = pasta.resolve().parent
    outros = [Path(r).expanduser() for r in raiz.repositorios if Path(r).expanduser().resolve() != aqui]
    linhas = []
    for slug in raiz.filhos:
        if slug in todos:
            linhas.append((slug, aqui, todos[slug]))
            continue
        achada = _parte_em(outros, slug)
        linhas.append((slug, achada[0], achada[1]) if achada else (slug, None, None))
    return raiz, linhas


def status(pasta: Path, slug_raiz: str) -> list[str]:
    raiz, linhas = arvore_completa(pasta, slug_raiz)
    aqui = pasta.resolve().parent
    saida = [f"raiz {raiz.slug}: {raiz.veredito or '?'}" + (f" · PAUSADO ({raiz.pausado})" if raiz.pausado else "")
             + f" · decisões abertas: {len(RE_DECISAO_ABERTA.findall(raiz.texto))}"]
    repos = {aqui} | {r.resolve() for _, r, _ in linhas if r}
    saida.append("versão do harness: " + "; ".join(f"{r.name} {_versao_do_nucleo(r)}" for r in sorted(repos)))
    if len({_versao_do_nucleo(r) for r in repos}) > 1:
        saida.append("ATENÇÃO: versões diferentes entre os repositórios; reinstale a mesma antes de abrir parte")
    saida.append("parte | repositório | veredito | onda | ordem | decisões abertas | sessão")
    for slug, repositorio, parte in linhas:
        if parte is None:
            saida.append(f"{slug} | não encontrada (liste o repositório em `repositorios:` do raiz) | ? | | | |")
            continue
        sessao = sessao_da_parte(repositorio / ".harness", slug) if repositorio else None
        saida.append(f"{slug} | {repositorio.name if repositorio else '?'} | {parte.veredito or '?'} | {parte.onda} | "
                     f"{parte.ordem} | {len(RE_DECISAO_ABERTA.findall(parte.texto))} | "
                     f"{sessao[:8] + '…' if sessao else 'sem sessão'}")
    saida += proximo_passo(raiz, linhas)
    return saida


def proximo_passo(raiz: Trabalho, linhas: list) -> list[str]:
    if raiz.pausado:
        return [f"próximo: /reuso-granular --retomar {raiz.slug}"]
    if raiz.veredito in ("elaboracao", "pendente"):
        return [f"próximo: portão do raiz (/reuso-granular --aprovar {raiz.slug}) — o raiz vem antes das partes"]
    vereditos = {slug: (parte.veredito if parte else "?") for slug, _, parte in linhas}
    pendentes = [s for s, v in vereditos.items() if v == "pendente"]
    if pendentes:
        return [f"próximo: portão das partes ({', '.join(pendentes)}) — /reuso-granular --aprovar {raiz.slug}"]
    sem_sessao = [s for s, v in vereditos.items() if v in ("na-fila", "aprovado", "elaboracao")]
    if sem_sessao:
        return [f"em andamento: {', '.join(sem_sessao)} — /reuso-granular --abrir {raiz.slug} abre ou retoma as sessões"]
    if vereditos and all(v in ("concluido", "cancelado") for v in vereditos.values()):
        return [f"próximo: /reuso-granular --integrar {raiz.slug}"]
    return []


def _caminhos_da_parte(pasta: Path, slug: str) -> list[str]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import validar_entrega
    try:
        return validar_entrega.arquivos_autorizados(pasta, slug)
    except validar_entrega.Ambiente:
        return []


def _no_head(repositorio: Path, caminho: str) -> bool:
    r = subprocess.run(["git", "cat-file", "-e", f"HEAD:{caminho}"], cwd=repositorio, capture_output=True)
    return r.returncode == 0


def checar(pasta: Path, slug_raiz: str) -> tuple[list[str], list[str]]:
    """(problemas, notas) das checagens da partição: dona única, tabela da Partição, critérios e acréscimos da regra 2."""
    raiz, linhas = arvore_completa(pasta, slug_raiz)
    problemas, notas = [], []
    listas: dict[str, list[str]] = {}
    for slug, repositorio, parte in linhas:
        if parte is None:
            problemas.append(f"{slug}: parte não encontrada neste repositório nem nos `repositorios:` do raiz")
            continue
        if parte.veredito == "cancelado":
            continue
        listas[slug] = [c.replace("\\", "/") for c in _caminhos_da_parte(repositorio / ".harness", slug)]
    donas: dict[str, list[str]] = {}
    for slug, caminhos in listas.items():
        for caminho in caminhos:
            donas.setdefault(caminho, []).append(slug)
    problemas += [f"arquivo com mais de uma dona: {c} em {', '.join(s)}" for c, s in sorted(donas.items()) if len(s) > 1]

    tabela: dict[str, str] = {}
    for linha in _secao(raiz.texto, "Parti[cç][aã]o").splitlines():
        caminhos = [(m.group(1) or m.group(2)).strip() for m in RE_CAMINHO.finditer(linha)]
        dona = next((s for s in raiz.filhos if re.search(rf"(?<![\w.-]){re.escape(s)}(?![\w.-])", linha)), None)
        if caminhos and dona:
            tabela[caminhos[0].replace("\\", "/")] = dona
    if not tabela:
        notas.append("Partição do raiz sem tabela `arquivo | parte` legível: confira à mão")
    else:
        for caminho, slug in sorted(tabela.items()):
            if slug in listas and caminho not in listas[slug]:
                problemas.append(f"Partição diz {caminho} → {slug}, mas a lista de {slug} não o tem")
        aqui = pasta.resolve().parent
        for slug, caminhos in listas.items():
            repositorio = next((r for s, r, _ in linhas if s == slug), aqui) or aqui
            for caminho in caminhos:
                if caminho in tabela:
                    continue
                if _no_head(repositorio, caminho):
                    problemas.append(f"{caminho} está na lista de {slug} e falta na Partição do raiz (arquivo existente "
                                     "só entra pelo raiz)")
                else:
                    notas.append(f"acréscimo da regra 2 a copiar para a Partição: {caminho} → {slug}")

    criterios = set(RE_CRITERIO.findall(_secao(raiz.texto, "Crit[eé]rios de aceit"))) | set(
        RE_CRITERIO.findall(_secao(raiz.texto, "Crit[eé]rios em outros reposit")))
    textos = {slug: parte.texto for slug, _, parte in linhas if parte is not None and parte.veredito != "cancelado"}
    for criterio in sorted(criterios, key=lambda c: int(c[1:])):
        if not any(re.search(rf"\b{criterio}\b", texto) for texto in textos.values()):
            problemas.append(f"critério {criterio} sem parte")
    if not criterios:
        notas.append("nenhum critério (C1…) encontrado no raiz")
    return problemas, notas


def main() -> int:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    argumentos = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    argumentos.add_argument("acao", choices=("status", "checar"))
    argumentos.add_argument("raiz", help="slug do trabalho raiz")
    opcoes = argumentos.parse_args()
    pasta = Path(__file__).resolve().parent
    if opcoes.acao == "status":
        print("\n".join(status(pasta, opcoes.raiz)))
        return 0
    problemas, notas = checar(pasta, opcoes.raiz)
    print("\n".join([f"PROBLEMA: {p}" for p in problemas] + [f"nota: {n}" for n in notas]
                    + [f"partição de {opcoes.raiz}: " + ("ok" if not problemas else f"{len(problemas)} problema(s)")]))
    return 1 if problemas else 0


if __name__ == "__main__":
    raise SystemExit(main())
