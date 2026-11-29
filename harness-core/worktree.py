#!/usr/bin/env python3
"""Worktree por parte do /reuso-granular: partes do mesmo repositório em paralelo, sem dividir checkout.

Uso (sempre no checkout principal):
  python .harness/worktree.py criar <slug-parte> [--base <ref>] [--pasta <dir>]
  python .harness/worktree.py estado
  python .harness/worktree.py integrar <slug-raiz> [--onda <n>] [--simular]
  python .harness/worktree.py remover <slug-parte>

criar: worktree desanexado na base (padrão HEAD), em <pasta do repo>.worktrees/<slug>, fora do checkout principal
para o extrator e o git status dele não o enxergarem. Dentro, `.harness` vira junção (Windows) ou link simbólico para
o do principal, e o contrato do cliente que o git não versiona (`.claude/`, `CLAUDE.md`, `.mcp.json`, `.kiroignore`)
é ligado ou copiado. O registro vai para .harness/worktrees.json, e daí em diante a parte só escreve e valida lá.
Recusa: parte fora de `na-fila`/`aprovado`, raiz fora de `particionado`, mapa gerado em outro HEAD que não a base, ou
arquivo de parte de onda anterior ainda sem commit no principal (o worktree nasceria sem ele).

integrar: copia para o checkout principal, sem commit, o que cada parte `concluido` com worktree mudou em relação à
base. Antes de escrever, confere tudo: cada arquivo mudado está na lista da parte; nenhum mudou em duas partes; o
conteúdo no worktree é o entregue no --fechamento (trabalhos/<slug>.entrega.json); e o arquivo no principal está como
na base ou como na última integração. Qualquer falha recusa a integração inteira, sem cópia pela metade. Repetir
depois de uma rodada de descida substitui a cópia anterior.

remover: só com o principal já tendo o conteúdo do worktree. Desfaz as ligações antes do
`git worktree remove --force`, para nada seguir a junção até o .harness do principal.

Saída: 0 ok · 2 recusado (motivo na saída de erro).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import arvore_trabalhos as arvore  # noqa: E402
import validar_entrega  # noqa: E402

LIGADOS = (".harness", ".claude")
COPIADOS = ("CLAUDE.md", ".mcp.json", ".kiroignore")
ESTADOS_PARA_CRIAR = ("na-fila", "aprovado")
GUARDA_DO_HOOK = "[ -d .git ] || exit 0"
TAG_JUNCAO = 0xA0000003


class Recusa(Exception):
    pass


def git(cwd: Path, *args: str) -> str:
    processo = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=cwd, capture_output=True)
    if processo.returncode != 0:
        erro = processo.stderr.decode("utf-8", "replace").strip()[:400]
        raise Recusa(f"git {' '.join(args)} falhou: {erro}")
    return processo.stdout.decode("utf-8", "replace")


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def e_ligacao(caminho: Path) -> bool:
    try:
        estado = os.lstat(caminho)
    except OSError:
        return False
    return caminho.is_symlink() or getattr(estado, "st_reparse_tag", 0) == TAG_JUNCAO


def ligar(link: Path, alvo: Path) -> None:
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(alvo), str(link))
    else:
        link.symlink_to(alvo, target_is_directory=True)


def desligar(link: Path) -> None:
    if not e_ligacao(link):
        raise Recusa(f"{link} não é ligação: não apago pasta de verdade")
    if os.name == "nt":
        os.rmdir(link)
    else:
        link.unlink()


def garantir_exclude(principal: Path, nomes: list[str]) -> None:
    """Link simbólico não casa `pasta/` no exclude do git; o nome sem barra casa os dois."""
    comum = Path(git(principal, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    exclude = comum / "info" / "exclude"
    linhas = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
    faltando = [nome for nome in nomes if nome not in linhas]
    if faltando:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text("\n".join(linhas + faltando) + "\n", encoding="utf-8")


def aviso_de_hooks(principal: Path) -> list[str]:
    comum = Path(git(principal, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    velhos = []
    for nome in ("post-merge", "post-checkout", "post-rewrite"):
        hook = comum / "hooks" / nome
        texto = hook.read_text(encoding="utf-8", errors="replace") if hook.is_file() else ""
        if "kiro-harness-managed" in texto and GUARDA_DO_HOOK not in texto:
            velhos.append(nome)
    if not velhos:
        return []
    return [f"aviso: os hooks {', '.join(velhos)} são de um harness anterior e rodariam o pipeline dentro do worktree "
            "(que o recusa e grava falha-pipeline.md no .harness do principal). Reinstale o harness neste repositório."]


def onda(trabalho) -> int:
    try:
        return int(str(trabalho.onda).strip())
    except ValueError:
        return 0


def lista_da_parte(checkout: Path, pasta: Path, slug: str) -> list[str]:
    entradas = validar_entrega.arquivos_autorizados(pasta, slug)
    return [i["caminho"] for i in validar_entrega.classificar_autorizados(checkout, entradas)]


def exigir_principal(principal: Path) -> None:
    if arvore.em_worktree(principal):
        raise Recusa(f"rode no checkout principal ({arvore.checkout_principal(principal)}), não no worktree {principal}")


def criar(principal: Path, pasta: Path, slug: str, base_ref: str, pasta_destino: str | None) -> list[str]:
    todos = arvore.trabalhos(pasta)
    parte = todos.get(slug)
    if parte is None or parte.papel != "parte":
        raise Recusa(f"{slug} não é parte de árvore neste repositório (`papel: parte` em trabalhos/{slug}.md)")
    if parte.veredito not in ESTADOS_PARA_CRIAR:
        raise Recusa(f"a parte {slug} está em `{parte.veredito or '?'}`; o worktree nasce para implementar, com a parte "
                     "em `na-fila` ou `aprovado`")
    pai = arvore.pai_de(parte, todos)
    if pai is None or pai.veredito != "particionado":
        raise Recusa(f"o raiz {parte.pai or '?'} precisa estar `particionado` (está em "
                     f"`{pai.veredito if pai else 'ausente'}`)")
    registros = arvore.worktrees(pasta)
    if slug in registros:
        raise Recusa(f"a parte {slug} já tem worktree: {registros[slug].get('caminho')}")
    base = git(principal, "rev-parse", "--verify", f"{base_ref}^{{commit}}").strip()
    catalogo = pasta / "catalogo.json"
    try:
        head_do_mapa = (json.loads(catalogo.read_text(encoding="utf-8-sig")).get("geracao") or {}).get("head")
    except (OSError, ValueError):
        head_do_mapa = None
    if head_do_mapa != base:
        raise Recusa(f"o mapa foi gerado no HEAD {str(head_do_mapa)[:10]} e o worktree nasceria em {base[:10]}: rode o "
                     "pipeline no principal (extrair.py → planejar_mapeamento.py → arquitetura.py) e crie de novo")
    sujos = set(validar_entrega.alterados_no_repositorio(principal))
    anteriores = [p for p in arvore.partes_locais(pai, todos) if p.slug != slug and onda(p) < onda(parte)]
    sem_commit = sorted(sujos & {rel for p in anteriores for rel in lista_da_parte(principal, pasta, p.slug)})
    if sem_commit:
        raise Recusa("arquivo de parte de onda anterior ainda sem commit no principal, e o worktree nasce do commit: "
                     + ", ".join(sem_commit[:10]) + ". Commite a integração da onda anterior e crie de novo")
    destino = (Path(pasta_destino) if pasta_destino else principal.parent / f"{principal.name}.worktrees") / slug
    if destino.exists():
        raise Recusa(f"{destino} já existe")
    git(principal, "worktree", "add", "--detach", str(destino), base)
    ligados, copiados = [], []
    try:
        for nome in LIGADOS:
            if (principal / nome).is_dir() and not (destino / nome).exists():
                ligar(destino / nome, principal / nome)
                ligados.append(nome)
        for nome in COPIADOS:
            if (principal / nome).is_file() and not (destino / nome).exists():
                shutil.copyfile(principal / nome, destino / nome)
                copiados.append(nome)
        garantir_exclude(principal, ligados + copiados)
    except Exception:
        for nome in ligados:
            desligar(destino / nome)
        git(principal, "worktree", "remove", "--force", str(destino))
        raise
    registros[slug] = {"caminho": str(destino.resolve()), "base": base, "pai": parte.pai, "onda": parte.onda,
                       "criado": agora(), "ligados": ligados, "copiados": copiados, "integrado": {}}
    arvore.gravar_worktrees(pasta, registros)
    return [f"worktree da parte {slug}: {destino.resolve()} (base {base[:10]}, sem branch)",
            f"ligados: {', '.join(ligados) or 'nenhum'} · copiados: {', '.join(copiados) or 'nenhum'}",
            "abra a sessão da parte nessa pasta (Kiro: como workspace; Claude: `cd` nela e `claude`) e rode "
            f"`/reuso-granular --parte {slug}`"] + aviso_de_hooks(principal)


def mudados_no_worktree(worktree: Path, registro: dict) -> set[str]:
    proprios = set(registro.get("ligados") or []) | set(registro.get("copiados") or [])
    commitados = git(worktree, "diff", "--name-only", "-z", registro["base"], "HEAD").split("\0")
    mudados = set(validar_entrega.alterados_no_repositorio(worktree)) | {c for c in commitados if c}
    return {c for c in mudados if c not in proprios and c.split("/")[0] not in proprios}


def blob_na_base(principal: Path, base: str, rel: str) -> str | None:
    processo = subprocess.run(["git", "rev-parse", "--verify", "-q", f"{base}:{rel}"], cwd=principal, capture_output=True)
    if processo.returncode != 0:
        return None
    return processo.stdout.decode().strip() or None


def blob_do_arquivo(checkout: Path, rel: str) -> str | None:
    if not (checkout / rel).is_file():
        return None
    return git(checkout, "hash-object", "--", rel).strip()


def planejar_integracao(principal: Path, pasta: Path, partes: list, registros: dict) -> list[tuple[str, str, Path | None]]:
    plano: list[tuple[str, str, Path | None]] = []
    donos: dict[str, str] = {}
    for parte in partes:
        registro = registros[parte.slug]
        worktree = Path(registro["caminho"])
        if not worktree.is_dir():
            raise Recusa(f"o worktree de {parte.slug} não existe mais: {worktree}")
        mudados = mudados_no_worktree(worktree, registro)
        fora = sorted(mudados - set(lista_da_parte(worktree, pasta, parte.slug)))
        if fora:
            raise Recusa(f"{parte.slug} mudou arquivo fora da lista dela: {', '.join(fora[:10])}")
        marca = arvore.entrega(pasta, parte.slug)
        if marca is None or Path(marca.get("checkout", "")).resolve() != worktree.resolve():
            raise Recusa(f"{parte.slug} sem registro de entrega neste worktree: o --fechamento dela não passou lá")
        integrado = registro.get("integrado") or {}
        for rel in sorted(mudados | set(integrado)):
            if rel in donos:
                raise Recusa(f"{rel} mudou em {donos[rel]} e em {parte.slug}: cada arquivo tem uma dona só")
            donos[rel] = parte.slug
            if rel in mudados and marca["arquivos"].get(rel, "") != arvore.hash_conteudo(worktree / rel):
                raise Recusa(f"{rel} mudou em {parte.slug} depois do --fechamento: rode o fechamento dela de novo")
            no_principal = blob_do_arquivo(principal, rel)
            if no_principal != blob_na_base(principal, registro["base"], rel) and no_principal != integrado.get(rel, "-"):
                raise Recusa(f"{rel} mudou no checkout principal por fora da integração; resolva com o humano antes")
            plano.append((parte.slug, rel, worktree / rel if (worktree / rel).is_file() else None))
    return plano


def integrar(principal: Path, pasta: Path, slug_raiz: str, so_onda: str | None, simular: bool) -> list[str]:
    todos = arvore.trabalhos(pasta)
    raiz = todos.get(slug_raiz)
    if raiz is None or raiz.papel != "raiz" or raiz.veredito != "particionado":
        raise Recusa(f"{slug_raiz} precisa ser raiz `particionado` neste repositório")
    registros = arvore.worktrees(pasta)
    partes = [p for p in arvore.partes_locais(raiz, todos)
              if p.slug in registros and (so_onda is None or str(p.onda).strip() == so_onda)]
    if not partes:
        return [f"nenhuma parte de {slug_raiz} com worktree" + (f" na onda {so_onda}" if so_onda else "")
                + ": nada a integrar (parte sem worktree roda no próprio principal)"]
    pendentes = [f"{p.slug} ({p.veredito or '?'})" for p in partes if p.veredito != "concluido"]
    if pendentes:
        raise Recusa("parte com worktree ainda não concluída: " + ", ".join(pendentes))
    plano = planejar_integracao(principal, pasta, partes, registros)
    if simular:
        return [f"integraria {len(plano)} arquivo(s):"] + [f"- {rel} ← {slug}" + (" (apagado)" if origem is None else "")
                                                            for slug, rel, origem in plano]
    for slug, rel, origem in plano:
        destino = principal / rel
        if origem is None:
            destino.unlink(missing_ok=True)
        else:
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(origem, destino)
        registros[slug].setdefault("integrado", {})[rel] = blob_do_arquivo(principal, rel)
    for parte in partes:
        registros[parte.slug]["integrado_em"] = agora()
    arvore.gravar_worktrees(pasta, registros)
    return ([f"integrado(s) {len(plano)} arquivo(s) de {len(partes)} parte(s), sem commit, no checkout principal:"]
            + [f"- {rel} ← {slug}" + (" (apagado)" if origem is None else "") for slug, rel, origem in plano]
            + [f"agora: python .harness/validar_entrega.py --trabalho {slug_raiz} --unidade <onda-n-rk> [--fechamento]"])


def remover(principal: Path, pasta: Path, slug: str) -> list[str]:
    registros = arvore.worktrees(pasta)
    registro = registros.get(slug)
    if registro is None:
        raise Recusa(f"a parte {slug} não tem worktree registrado")
    worktree = Path(registro["caminho"])
    if worktree.is_dir():
        faltando = sorted(rel for rel in mudados_no_worktree(worktree, registro)
                          if arvore.hash_conteudo(worktree / rel) != arvore.hash_conteudo(principal / rel))
        if faltando:
            raise Recusa(f"o worktree de {slug} tem mudança que o principal não tem ({', '.join(faltando[:10])}): "
                         "integre antes (`python .harness/worktree.py integrar <slug-raiz>`); descartar é decisão do humano")
        for nome in registro.get("ligados") or []:
            if (worktree / nome).exists() or e_ligacao(worktree / nome):
                desligar(worktree / nome)
        for nome in registro.get("copiados") or []:
            copia = worktree / nome
            if copia.is_file() and arvore.hash_conteudo(copia) == arvore.hash_conteudo(principal / nome):
                copia.unlink()
        if any(e_ligacao(worktree / nome) for nome in LIGADOS):
            raise Recusa(f"ainda há ligação em {worktree}; não removo para não alcançar o .harness do principal")
        git(principal, "worktree", "remove", "--force", str(worktree))
    else:
        git(principal, "worktree", "prune")
    del registros[slug]
    arvore.gravar_worktrees(pasta, registros)
    return [f"worktree de {slug} removido ({worktree})"]


def estado(pasta: Path) -> list[str]:
    todos, registros = arvore.trabalhos(pasta), arvore.worktrees(pasta)
    if not registros:
        return ["nenhum worktree de parte registrado"]
    return [f"- {slug} · {getattr(todos.get(slug), 'veredito', '?') or '?'} · {r.get('caminho')} · base "
            f"{str(r.get('base'))[:10]} · {'existe' if Path(r.get('caminho', '')).is_dir() else 'AUSENTE'} · "
            f"integrado: {len(r.get('integrado') or {})} arquivo(s)" for slug, r in registros.items()]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="comando", required=True)
    c = sub.add_parser("criar")
    c.add_argument("parte")
    c.add_argument("--base", default="HEAD")
    c.add_argument("--pasta", default=None, help="pasta dos worktrees (padrão: <repo>.worktrees ao lado do repo)")
    sub.add_parser("estado")
    i = sub.add_parser("integrar")
    i.add_argument("raiz")
    i.add_argument("--onda", default=None)
    i.add_argument("--simular", action="store_true")
    r = sub.add_parser("remover")
    r.add_argument("parte")
    a = ap.parse_args()
    principal = arvore.raiz_do_script(__file__)
    pasta = principal / ".harness"
    try:
        exigir_principal(principal)
        if a.comando == "criar":
            linhas = criar(principal, pasta, a.parte, a.base, a.pasta)
        elif a.comando == "integrar":
            linhas = integrar(principal, pasta, a.raiz, a.onda, a.simular)
        elif a.comando == "remover":
            linhas = remover(principal, pasta, a.parte)
        else:
            linhas = estado(pasta)
    except (Recusa, validar_entrega.Ambiente) as exc:
        print(f"recusado: {exc}", file=sys.stderr)
        return 2
    print("\n".join(linhas))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
