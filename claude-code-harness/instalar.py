#!/usr/bin/env python3
"""Instalador da camada Claude Code do harness.

Publica CLAUDE.md, .claude/** e .mcp.json num repositorio alvo, preservando o
que e do operador e mantendo o harness invisivel ao repositorio. Tambem publica
o codigo do pipeline em .harness/ (de harness-core/, sempre atualizado);
conhecimento humano e overlay (mapa-semantico.jsonl) so entram se faltarem.

Regras herdadas do instalar.ps1 do Kiro:
  - contrato (CLAUDE.md, commands, agents, skills) e sempre substituido pela
    versao do pacote, e cada substituicao e anunciada nominalmente;
  - conhecimento humano e configuracao do operador nunca sao sobrescritos;
  - o portao e pre-condicao: se o teste do hook falhar, nada e publicado.

Uso:
  python instalar.py --repo C:\\caminho\\do\\repo --extrair   # instala e roda o pipeline inteiro
  python instalar.py --repo . --simular                   # mostra o que faria, sem escrever
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CONTRATO = ["CLAUDE.md", ".claude/agents", ".claude/commands", ".claude/skills", ".claude/hooks"]
SONDA = ".claude/agents/sonda-harness.md"
# .harness/: codigo e contrato (sempre atualizado); conhecimento humano e semente (so se faltar).
PIPELINE_CODIGO = ["*.py", "adaptadores/*.py", "requirements.txt", "modelos-mapeamento.json",
                   "dominio-mapeamento.json", "referencia-harness.md", "exemplos-padrao.md",
                   "taxonomia-mapeamento.md", "checklist-sessao.md", "telemetria.md", "regras-recomendadas.json",
                   # o carimbo vai junto: e ele que o proximo instalador le para
                   # decidir se pode publicar ou se rebaixaria o que ja esta la
                   "nucleo.json"]
PIPELINE_SEMENTE = ["anotacoes.md", "regras.md", "fluxos-e2e.md", "vocabulario.md", "jira.md",
                    "panorama.md", "mapa-semantico.jsonl"]
PIPELINE_PASTAS = ["trabalhos", "transcricoes"]
# Código que saiu do núcleo: apagado da instalação para não parecer que ainda vale.
OBSOLETOS_DO_NUCLEO = ["worktree.py"]
PUBLICAR_SONDA = False
EXCLUDES = [".harness/", "CLAUDE.md", ".claude/", ".mcp.json"]


class Erro(Exception):
    pass


def etapa(texto: str) -> None:
    print(f"\n== {texto}")


# Os testes respondem com acento; `text=True` sozinho decodifica pelo locale
# (cp1252 em Windows pt-BR) e derruba a captura com UnicodeDecodeError — o que
# abortava a instalacao inteira por um problema de console, nao de portao.
CAPTURA_UTF8 = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace",
                "env": {**os.environ, "PYTHONIOENCODING": "utf-8"}}


def testar_portao() -> None:
    teste = AQUI / ".claude/hooks/testar_portao.py"
    if not teste.exists():
        raise Erro("teste do portao ausente no pacote; instalacao abortada")
    processo = subprocess.run([sys.executable, str(teste)], **CAPTURA_UTF8)
    if processo.returncode != 0:
        print(processo.stdout, processo.stderr, sep="\n")
        raise Erro("portao de escrita falhou; nada foi publicado")
    print("  portao e hooks de sessao: todos os casos passaram")
    teste_mcp = AQUI / "testar_mcp.py"
    if teste_mcp.exists():
        processo = subprocess.run([sys.executable, str(teste_mcp)], **CAPTURA_UTF8)
        if processo.returncode != 0:
            print(processo.stdout, processo.stderr, sep="\n")
            raise Erro("testes do servidor MCP falharam; nada foi publicado")
        print("  servidor MCP: todos os casos passaram")


def publicar_arquivo(origem: Path, destino: Path, simular: bool) -> str:
    if destino.exists() and destino.read_bytes() == origem.read_bytes():
        return "inalterado"
    estado = "atualizado (versao divergente substituida)" if destino.exists() else "publicado"
    if not simular:
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(origem, destino)
    return estado


def publicar_contrato(repo: Path, simular: bool) -> None:
    for alvo in CONTRATO:
        origem = AQUI / alvo
        if origem.is_file():
            estado = publicar_arquivo(origem, repo / alvo, simular)
            print(f"  {alvo}: {estado}")
            continue
        if not origem.is_dir():
            continue
        for arquivo in sorted(origem.rglob("*")):
            if arquivo.is_dir() or "__pycache__" in arquivo.parts:
                continue
            relativo = arquivo.relative_to(AQUI)
            if relativo.as_posix() == SONDA and not PUBLICAR_SONDA:
                alvo_sonda = repo / SONDA
                if alvo_sonda.exists():
                    if not simular:
                        alvo_sonda.unlink()
                    print(f"  {SONDA}: removido (diagnostico concluido; use --sonda para republicar)")
                continue
            estado = publicar_arquivo(arquivo, repo / relativo, simular)
            if estado != "inalterado":
                print(f"  {relativo.as_posix()}: {estado}")


def interpretador() -> str:
    """O Python que rodou o instalador, que e onde o pip instalou as dependencias.

    O pacote diz `python`, mas o `python` do PATH pode ser outro interpretador (sem
    tree-sitter nem mcp), o atalho da Microsoft Store ou nem existir; hook que nao sobe e
    portao que nao fecha, e servidor MCP que nao sobe deixa o agente sem mapa. Sem
    resolve(): o python de um venv e link para o do sistema, e seguir o link perde o venv.
    Barras normais: o mesmo texto vale no bash (Git Bash no Windows) e no cmd.
    """
    return Path(sys.executable).absolute().as_posix()


def fixar_interpretador_nos_hooks(hooks: dict) -> dict:
    """Copia de `hooks` com `python <script>` trocado pelo interpretador do instalador, entre aspas."""
    def trocar(no):
        if isinstance(no, dict):
            return {k: (f'"{interpretador()}" {v[len("python "):]}'
                        if k == "command" and isinstance(v, str) and v.startswith("python ") else trocar(v))
                    for k, v in no.items()}
        if isinstance(no, list):
            return [trocar(v) for v in no]
        return no
    return trocar(hooks)


def _servidores_do_projeto(repo: Path) -> list[str]:
    try:
        return list(json.loads((repo / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        return []


def mesclar_settings(repo: Path, simular: bool) -> None:
    """permissions e hooks vem do pacote; o resto das settings do operador fica."""
    origem = json.loads((AQUI / ".claude/settings.json").read_text(encoding="utf-8"))
    origem["hooks"] = fixar_interpretador_nos_hooks(origem.get("hooks", {}))
    destino = repo / ".claude/settings.json"
    if destino.exists():
        try:
            atual = json.loads(destino.read_text(encoding="utf-8"))
        except json.JSONDecodeError as erro:
            raise Erro(f"{destino} nao e JSON valido ({erro}); resolva a mao antes de reinstalar")
        resultado = {**atual, **{k: origem[k] for k in ("permissions", "hooks")}}
        aprovados = {*atual.get("enabledMcpjsonServers", []), *origem["enabledMcpjsonServers"]}
        if atual.get("enableAllProjectMcpServers") is True:
            # Ate a 2.20 o harness ligava esta chave, e qualquer servidor que alguem pusesse no .mcp.json
            # entrava sem perguntar. Os que ja estao la continuam aprovados; o proximo pergunta.
            del resultado["enableAllProjectMcpServers"]
            aprovados |= set(_servidores_do_projeto(repo))
        resultado["enabledMcpjsonServers"] = sorted(aprovados)
        estado = "inalterado" if resultado == atual else "permissions e hooks atualizados"
    else:
        resultado = origem
        estado = "publicado"
    if not simular and estado != "inalterado":
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(json.dumps(resultado, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"  .claude/settings.json: {estado}")


def publicar_mcp(repo: Path, simular: bool) -> None:
    origem = json.loads((AQUI / ".mcp.json").read_text(encoding="utf-8"))
    for servidor in origem["mcpServers"].values():
        if servidor.get("command") == "python":
            servidor["command"] = interpretador()
    destino = repo / ".mcp.json"
    atual = {}
    if destino.exists():
        try:
            atual = json.loads(destino.read_text(encoding="utf-8"))
        except json.JSONDecodeError as erro:
            raise Erro(f"{destino} nao e JSON valido ({erro})")
    servidores = {**atual.get("mcpServers", {}), **origem["mcpServers"]}
    resultado = {**atual, "mcpServers": servidores}
    estado = "inalterado" if resultado == atual else ("atualizado" if atual else "publicado")
    if not simular and estado != "inalterado":
        destino.write_text(json.dumps(resultado, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"  .mcp.json: {estado} (servidor 'harness')")


def configurar_exclude(repo: Path, simular: bool) -> None:
    exclude = repo / ".git/info/exclude"
    if not exclude.parent.is_dir():
        print("  aviso: repo sem .git/info; invisibilidade nao configurada")
        return
    linhas = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
    faltando = [e for e in EXCLUDES if e not in linhas]
    if faltando and not simular:
        exclude.write_text("\n".join(linhas + faltando) + "\n", encoding="utf-8")
    print(f"  .git/info/exclude: {'ja continha tudo' if not faltando else 'acrescentado ' + ', '.join(faltando)}")


def versao_tupla(texto: str) -> tuple:
    return tuple(int(p) for p in str(texto).split(".") if p.isdigit())


def nucleo_local() -> Path:
    """O nucleo compartilhado. Fonte unica, sem copia local.

    O pipeline nao pertence a este pacote: e a camada agnostica que o Claude
    Code, o Kiro e qualquer outro cliente consomem. Manter uma copia aqui era o
    que fazia os dois instaladores divergirem e a ordem de instalacao importar,
    entao a copia foi removida de proposito — duas fontes editaveis voltam a
    divergir por conta, e a ausencia e o que torna a fonte unica um fato em vez
    de uma disciplina.
    """
    nucleo = AQUI.parent / "harness-core"
    if nucleo.is_dir():
        return nucleo
    raise Erro(
        f"nucleo nao encontrado em {nucleo}. O pipeline vive em harness-core/, "
        "ao lado deste pacote; sem ele nao ha o que instalar."
    )


def pode_publicar_nucleo(template: Path, destino: Path) -> tuple[bool, str]:
    """Nunca rebaixa: instalar um cliente nao pode quebrar o outro.

    Sem esta checagem a regra era ultimo-a-escrever-vence, e instalar o Kiro
    depois do Claude removia flags e ferramentas que o contrato do Claude ja
    usava. Com o carimbo, o mais novo vence independentemente da ordem — e um
    terceiro cliente que respeite o mesmo carimbo entra sem quebrar ninguem.
    """
    meu = template / "nucleo.json"
    dele = destino / "nucleo.json"
    if not meu.exists():
        return True, "sem carimbo no pacote; publicando"
    # utf-8-SIG, nao utf-8: PowerShell 5.1 grava UTF-8 COM BOM, e o carimbo pode
    # ter passado por ele. Lido como utf-8 puro, o BOM levanta JSONDecodeError e
    # a guarda cairia no ramo "ilegivel" — rebaixando em silencio justamente no
    # cenario mais comum do Windows, que e o que ela existe para impedir.
    minha = versao_tupla(json.loads(meu.read_text(encoding="utf-8-sig")).get("versao", "0"))
    if not dele.exists():
        return True, f"nucleo {'.'.join(map(str, minha))} (nenhum instalado)"
    try:
        instalada = versao_tupla(json.loads(dele.read_text(encoding="utf-8-sig")).get("versao", "0"))
    except Exception as erro:
        # Falha fechada, como o portao: sem saber a versao instalada, publicar e
        # um rebaixamento as cegas. Preserva e manda o humano resolver.
        return False, (f"carimbo instalado ilegivel ({erro.__class__.__name__}); PRESERVADO. "
                       "Conserte ou apague .harness/nucleo.json para reinstalar o pipeline.")
    if instalada > minha:
        return False, (f"nucleo instalado {'.'.join(map(str, instalada))} e mais novo que o do pacote "
                       f"{'.'.join(map(str, minha))}; PRESERVADO (rebaixar quebraria o outro cliente)")
    return True, f"nucleo {'.'.join(map(str, minha))} (instalado: {'.'.join(map(str, instalada))})"


def instalar_pipeline(repo: Path, simular: bool) -> None:
    """Constroi .harness/ a partir do nucleo compartilhado."""
    template = nucleo_local()
    publicar, motivo = pode_publicar_nucleo(template, repo / ".harness")
    print(f"  harness-core: {motivo}")
    if not publicar:
        return
    destino = repo / ".harness"
    novos = atualizados = preservados = 0
    for padrao in PIPELINE_CODIGO:
        for origem in sorted(template.glob(padrao)):
            estado = publicar_arquivo(origem, destino / origem.relative_to(template), simular)
            novos += estado == "publicado"
            atualizados += estado.startswith("atualizado")
    for nome in PIPELINE_SEMENTE:
        origem, alvo = template / nome, destino / nome
        if not origem.exists():
            continue
        if alvo.exists():
            preservados += 1
            continue
        publicar_arquivo(origem, alvo, simular)
        novos += 1
    for nome in PIPELINE_PASTAS:
        if not simular:
            (destino / nome).mkdir(parents=True, exist_ok=True)
    for nome in OBSOLETOS_DO_NUCLEO:
        if (destino / nome).is_file():
            if not simular:
                (destino / nome).unlink()
            print(f"  .harness/{nome}: removido (saiu do núcleo)")
    print(f"  .harness/: {novos} novo(s), {atualizados} atualizado(s), {preservados} preservado(s) "
          "(conhecimento humano nunca e sobrescrito)")


def instalar_dependencias(repo: Path, simular: bool) -> None:
    req = repo / ".harness" / "requirements.txt"
    if simular or not req.exists():
        print("  dependencias: (simulacao)" if simular else "  dependencias: requirements.txt ausente")
        return
    for extra in ([], ["--break-system-packages"]):
        processo = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "-r", str(req), *extra],
            capture_output=True, text=True,
        )
        if processo.returncode == 0:
            print("  dependencias: tree-sitter, parsers e mcp ok")
            return
    print(f"  aviso: pip falhou; rode a mao: \"{interpretador()}\" -m pip install -r .harness/requirements.txt")


def compilar_pipeline(repo: Path, simular: bool) -> None:
    if simular:
        return
    alvos = [str(x) for x in sorted((repo / ".harness").glob("*.py"))]
    alvos += [str(x) for x in sorted((repo / ".harness" / "adaptadores").glob("*.py"))]
    processo = subprocess.run([sys.executable, "-m", "py_compile", *alvos], capture_output=True, text=True)
    if processo.returncode != 0:
        raise Erro(f"pipeline nao compila: {processo.stderr.strip()[:400]}")
    print(f"  pipeline: {len(alvos)} modulos compilam")


PIPELINE = [
    ("extrair.py", "extraindo (tree-sitter varre o repo; pode demorar)"),
    ("planejar_mapeamento.py", "planejando o mapeamento"),
    ("arquitetura.py", "derivando arquitetura e receitas"),
]


def construir_mapa(repo: Path, simular: bool) -> None:
    """Roda o pipeline INTEIRO com cwd na raiz: os scripts varrem do diretorio atual.

    Os tres, nao so o `extrair.py`. A secao 0 do contrato exige que catalogo,
    plano e deriva tenham a MESMA geracao completa; extrair sozinho publica
    catalogo novo contra plano velho (ou ausente, na primeira instalacao), e o
    preflight recusa isso na primeira coisa que o agente tentar. Instalar e sair
    com o preflight quebrado nao e instalar.
    """
    if simular:
        return
    for nome, mensagem in PIPELINE:
        script = repo / ".harness" / nome
        if not script.exists():
            raise Erro(f"{nome} nao foi publicado em .harness/; pipeline incompleto")
        print(f"  {mensagem}...")
        # `text=True` sozinho decodifica pelo locale: em Windows pt-BR isso e
        # cp1252, e os scripts respondem com acento. A captura morre em
        # UnicodeDecodeError DEPOIS de tudo ja instalado, que e o pior momento.
        processo = subprocess.run(
            [sys.executable, str(script)], cwd=repo, **CAPTURA_UTF8
        )
        cauda = (processo.stdout or processo.stderr or "").strip().splitlines()[-4:]
        for linha in cauda:
            print(f"    {linha}")
        if processo.returncode != 0:
            raise Erro(
                f"{nome} falhou (codigo {processo.returncode}); a cola esta instalada, "
                "mas o mapa nao foi construido. Rode o pipeline na raiz do repo."
            )
    catalogo = repo / ".harness" / "catalogo.json"
    if catalogo.exists():
        dados = json.loads(catalogo.read_text(encoding="utf-8-sig"))
        geracao = str((dados.get("geracao") or {}).get("id", "?"))[:12]
        print(f"  catalogo: {len(dados.get('nos', []))} nos · geracao {geracao}")


def aplicar_regras_recomendadas(repo: Path, quem: str, simular: bool) -> None:
    """Registra as regras recomendadas em nome de quem instala (decisão humana: o nome é dele, nunca do agente).

    Quem decide é `arquitetura.py --regras-recomendadas`: idempotente, nunca sobrescreve regra registrada (ativa ou
    desativada) e regenera arquitetura.md quando já há catálogo. Falhar aqui não desfaz a instalação."""
    if simular:
        print(f"  (simulacao) registraria as regras recomendadas em nome de {quem}")
        return
    script = repo / ".harness" / "arquitetura.py"
    processo = subprocess.run([sys.executable, str(script), "--regras-recomendadas", "--quem", quem], cwd=repo,
                              **CAPTURA_UTF8)
    for linha in (processo.stdout or "").strip().splitlines():
        print(f"    {linha}")
    if processo.returncode != 0:
        ultima = ((processo.stderr or "").strip().splitlines() or [""])[-1]
        print(f"  aviso: regras recomendadas com falha (codigo {processo.returncode}) {ultima}".rstrip())
        print("  rode de novo na raiz do repo: python .harness/arquitetura.py --regras-recomendadas --quem <seu nome>")
        return
    try:
        analisadores = json.loads((repo / ".harness" / "regras-recomendadas.json").read_text(encoding="utf-8-sig"))
        trecho = analisadores.get("analisadores", {}).get("editorconfig") or []
    except (OSError, json.JSONDecodeError):
        trecho = []
    if trecho:
        print("  analisadores do .NET que cobrem o mesmo terreno no build (mudam o repo do time: aplicar e decisao do time):")
        for linha in trecho:
            print(f"      {linha}")


def registrar_repo(repo: Path, simular: bool) -> None:
    """repos.txt e o fallback multi-repo do servidor MCP. O caminho tem 'kiro' no nome
    por historia; e so uma pasta, e nao exige o Kiro instalado."""
    casa = Path(os.environ.get("KIRO_HOME", Path.home() / ".kiro")) / "harness"
    registro = casa / "repos.txt"
    linhas = registro.read_text(encoding="utf-8").splitlines() if registro.exists() else []
    if str(repo) in [l.strip() for l in linhas]:
        print(f"  {registro}: ja registrado")
        return
    if not simular:
        casa.mkdir(parents=True, exist_ok=True)
        registro.write_text("\n".join([*linhas, str(repo)]).strip() + "\n", encoding="utf-8")
    print(f"  {registro}: repo registrado")


def main() -> int:
    # Console cp1252 não codifica tudo que os scripts imprimem; exibir nunca pode derrubar a instalação.
    for fluxo in (sys.stdout, sys.stderr):
        if hasattr(fluxo, "reconfigure"):
            fluxo.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="instala a camada Claude Code do harness")
    parser.add_argument("--repo", required=True, help="raiz do repositorio alvo")
    parser.add_argument("--simular", action="store_true", help="nao escreve nada")
    parser.add_argument("--extrair", action="store_true",
                        help="roda o pipeline completo na raiz do repo ao final — extrair, "
                             "planejar_mapeamento e arquitetura, nessa ordem (pode demorar)")
    parser.add_argument("--sonda", action="store_true",
                        help="publica o agente-sonda de diagnostico; sem a flag, ele e removido do destino")
    parser.add_argument("--quem", default="",
                        help="seu nome: registra as regras recomendadas (regras-recomendadas.json, regime nao piora) "
                             "como decisao sua; regra ja registrada nunca e sobrescrita")
    parser.add_argument("--sem-regras", action="store_true", help="com --quem: nao registra as regras recomendadas")
    args = parser.parse_args()
    repo = Path(args.repo).resolve()
    if not repo.is_dir():
        raise Erro(f"repositorio inexistente: {repo}")

    print(f"alvo: {repo}{'  (SIMULACAO)' if args.simular else ''}")
    global PUBLICAR_SONDA
    PUBLICAR_SONDA = args.sonda
    etapa("pre-condicao: portao de escrita")
    testar_portao()
    etapa("publicando contrato (CLAUDE.md, commands, agents, skills, hooks)")
    publicar_contrato(repo, args.simular)
    etapa("configuracao do operador")
    mesclar_settings(repo, args.simular)
    publicar_mcp(repo, args.simular)
    etapa("invisibilidade")
    configurar_exclude(repo, args.simular)
    etapa("pipeline deterministico (.harness/)")
    instalar_pipeline(repo, args.simular)
    instalar_dependencias(repo, args.simular)
    compilar_pipeline(repo, args.simular)
    registrar_repo(repo, args.simular)
    if args.extrair:
        construir_mapa(repo, args.simular)
    quem = args.quem.strip()
    if quem and not args.sem_regras:
        etapa(f"regras de arquitetura recomendadas (decisao de {quem})")
        aplicar_regras_recomendadas(repo, quem, args.simular)
    etapa("pronto")
    if not quem and not args.sem_regras:
        print("  regras recomendadas: nao registradas (falta --quem <seu nome>). Para registrar depois:")
        print("       python .harness/arquitetura.py --regras-recomendadas --quem <seu nome>")
    if not args.extrair:
        print("  1) na RAIZ do repo, nesta ordem (ou use --extrair aqui, que faz os tres):")
        print("       python .harness/extrair.py")
        print("       python .harness/planejar_mapeamento.py")
        print("       python .harness/arquitetura.py")
        print("     os tres, sempre: o preflight exige catalogo, plano e deriva na mesma geracao")
        print("  2) abra o Claude Code na raiz do repo   (/mapear, /reuso, /implementar)")
    else:
        print("  abra o Claude Code na raiz do repo; /mapear, /reuso e /implementar ficam disponiveis")
    print("  seguranca, uma vez por mes: python .harness/seguranca.py --atualizar   (varredura: /seguranca; falha ja usada em ataque avisa sozinha)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Erro as erro:
        print(f"\nfalhou: {erro}", file=sys.stderr)
        raise SystemExit(1)
