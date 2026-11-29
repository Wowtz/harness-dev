#!/usr/bin/env python3
"""Árvore de trabalhos do /reuso-granular e o checkout de cada parte.

Um trabalho pode ter `papel: raiz` (planeja o todo e não autoriza escrita) ou `papel: parte` (dona exclusiva da
lista dela, filha de um raiz pelo `pai:`). Este módulo é a leitura única dessa árvore para o validador, os hooks do
Claude, o remover_criado, o worktree.py e o servidor MCP: cada um decidia sozinho o que um veredito valia.

Checkout: `.harness/` fica fora do git e existe só no checkout principal. O worktree de uma parte (criado por
`worktree.py criar`) recebe uma junção `.harness` para o do principal. Por isso "estou num worktree" é o `.harness`
resolver para outra pasta, e não um comando git. Parte com worktree registrado em `.harness/worktrees.json` escreve
e valida só lá; parte sem registro, só no principal.

Entrega: o `validar_entrega.py --fechamento` verde de uma parte grava `trabalhos/<slug>.entrega.json` com o hash de
cada arquivo da lista. Uma irmã que roda depois no mesmo checkout vê esses arquivos alterados; eles só passam pela
saída 7 enquanto o conteúdo for o entregue.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

REGISTRO_WORKTREES = "worktrees.json"
ESTADOS_DO_PAI_PARA_ESCREVER = ("particionado",)
ESTADOS_DO_PAI_PARA_VALIDAR = ("particionado", "concluido")
RE_SLUG = re.compile(r"^[\w.-]+$")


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


def _valor(texto: str, campo: str) -> str:
    achado = re.search(rf"^\s*{re.escape(campo)}:\s*(.*?)\s*$", texto, flags=re.MULTILINE)
    return achado.group(1).strip(" `'\"") if achado else ""


def _primeira_palavra(valor: str) -> str:
    achado = re.match(r"[\w-]+", valor)
    return achado.group(0).lower() if achado else ""


def _lista(texto: str, campo: str) -> tuple[str, ...]:
    linhas = texto.splitlines()
    for indice, linha in enumerate(linhas):
        achado = re.match(rf"^\s*{re.escape(campo)}:\s*(.*?)\s*$", linha)
        if not achado:
            continue
        itens = re.split(r"[,\s]+", achado.group(1).strip().strip("[]")) if achado.group(1).strip() else []
        if not itens:
            for seguinte in linhas[indice + 1:]:
                item = re.match(r"^\s*-\s+(\S+)", seguinte)
                if not item:
                    break
                itens.append(item.group(1))
        limpos = (item.strip(" `'\"[]") for item in itens)
        return tuple(dict.fromkeys(item for item in limpos if item and RE_SLUG.match(item)))
    return ()


def ler(caminho: Path) -> Trabalho:
    texto = caminho.read_text(encoding="utf-8", errors="replace")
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


def raiz_do_script(arquivo: str) -> Path:
    """O checkout de onde o script foi chamado. `resolve()` atravessaria a junção `.harness` até o principal."""
    return Path(arquivo).absolute().parent.parent.resolve()


def checkout_principal(raiz: Path) -> Path:
    try:
        return (raiz / ".harness").resolve().parent
    except OSError:
        return raiz.resolve()


def em_worktree(raiz: Path) -> bool:
    return checkout_principal(raiz) != raiz.resolve()


def worktrees(pasta: Path) -> dict:
    try:
        dados = json.loads((pasta / REGISTRO_WORKTREES).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return dados if isinstance(dados, dict) else {}


def gravar_worktrees(pasta: Path, dados: dict) -> None:
    destino = pasta / REGISTRO_WORKTREES
    provisorio = destino.with_name(destino.name + ".tmp")
    provisorio.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(provisorio, destino)


def checkout_da(pasta: Path, slug: str) -> Path:
    """Onde a parte escreve e valida: o worktree registrado ou, sem registro, o checkout principal."""
    caminho = (worktrees(pasta).get(slug) or {}).get("caminho")
    return Path(caminho).resolve() if caminho else pasta.resolve().parent


def slug_do_worktree(pasta: Path, raiz: Path) -> str | None:
    aqui = raiz.resolve()
    for slug, registro in worktrees(pasta).items():
        if registro.get("caminho") and Path(registro["caminho"]).resolve() == aqui:
            return slug
    return None


def motivo_sem_autoridade(trabalho: Trabalho, pasta: Path, raiz: Path, todos: dict[str, Trabalho] | None = None,
                          estados_do_pai: tuple[str, ...] = ESTADOS_DO_PAI_PARA_ESCREVER) -> str | None:
    """Por que este trabalho não autoriza nem valida arquivo neste checkout; None quando autoriza.

    Não olha o veredito do próprio trabalho: quem chama já filtrou `aprovado` ou `concluido`."""
    todos = trabalhos(pasta) if todos is None else todos
    aqui = raiz.resolve()
    if trabalho.papel == "raiz":
        return (f"{trabalho.slug} é raiz: planeja a árvore e não autoriza escrita; quem autoriza é a parte dona "
                "do arquivo")
    if trabalho.papel != "parte":
        if em_worktree(raiz):
            return (f"{aqui} é worktree de parte: só a parte ligada a ele escreve e valida aqui, e "
                    f"{trabalho.slug} não é parte")
        return None
    pai = pai_de(trabalho, todos)
    if pai is None:
        return (f"a parte {trabalho.slug} aponta para o raiz `{trabalho.pai or '?'}`, que não foi encontrado "
                "(confira `pai:` e, se o raiz mora em outro repositório, `repositorio-pai:`)")
    if pai.veredito not in estados_do_pai:
        return (f"o raiz {pai.slug} está em `{pai.veredito or '?'}`; a parte {trabalho.slug} só vale com o raiz em "
                + " ou ".join(f"`{e}`" for e in estados_do_pai))
    if pai.filhos and trabalho.slug not in pai.filhos:
        return f"a parte {trabalho.slug} não está em `filhos:` do raiz {pai.slug}"
    dono = checkout_da(pasta, trabalho.slug)
    if dono != aqui:
        return f"a parte {trabalho.slug} está ligada ao checkout {dono}; escreva e valide lá"
    rivais = sorted(o.slug for o in irmas(trabalho, todos)
                    if o.veredito == "aprovado" and checkout_da(pasta, o.slug) == aqui)
    if rivais:
        return (f"outra parte de {trabalho.pai} está em `aprovado` neste mesmo checkout ({', '.join(rivais)}): no "
                "mesmo checkout roda uma parte por vez; para rodar junto, cada uma precisa do próprio worktree")
    return None


def hash_conteudo(caminho: Path) -> str | None:
    try:
        return hashlib.sha256(caminho.read_bytes()).hexdigest()
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None


def gravar_entrega(pasta: Path, slug: str, raiz: Path, caminhos: list[str]) -> Path:
    destino = pasta / "trabalhos" / f"{slug}.entrega.json"
    dados = {"slug": slug, "checkout": str(raiz.resolve()),
             "quando": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "arquivos": {rel: hash_conteudo(raiz / rel) for rel in caminhos}}
    destino.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destino


def entrega(pasta: Path, slug: str) -> dict | None:
    try:
        dados = json.loads((pasta / "trabalhos" / f"{slug}.entrega.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return dados if isinstance(dados, dict) and isinstance(dados.get("arquivos"), dict) else None


def recusar_em_worktree(arquivo: str, o_que: str) -> None:
    """Sai com 2 quando o script foi chamado de um worktree de parte, pela junção `.harness`."""
    try:
        chamado, dono = raiz_do_script(arquivo), Path(arquivo).resolve().parent.parent
    except OSError:
        return
    if chamado != dono:
        print(f"recusado: {o_que} só roda no checkout principal ({dono}). {chamado} é worktree de parte: o mapa, as "
              "curadorias e as decisões são do repositório, e o worktree os lê pela junção `.harness`. Integre a "
              "parte (`python .harness/worktree.py integrar <slug-raiz>`) e rode no principal.", file=sys.stderr)
        raise SystemExit(2)
