#!/usr/bin/env python3
"""Testa o portao rodando o hook de verdade, como o Claude Code o roda.

Monta um repositorio-fixture temporario com trabalhos em varios estados e manda
JSON pelo stdin do hook. Criterio: codigo 2 bloqueia, 0 libera.

Uso:  python .claude/hooks/testar_portao.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "portao_escrita.py"


def montar_fixture(raiz: Path) -> None:
    (raiz / "src").mkdir(parents=True, exist_ok=True)
    (raiz / "src/Program.cs").write_text("// alvo\n", encoding="utf-8")
    (raiz / "src/Outro.cs").write_text("// nao autorizado\n", encoding="utf-8")
    trabalhos = raiz / ".harness/trabalhos"
    trabalhos.mkdir(parents=True, exist_ok=True)
    (raiz / ".harness/mapa-semantico.jsonl").write_text("{}\n", encoding="utf-8")
    (raiz / "src/Proibido.cs").write_text("// citado numa proibicao\n", encoding="utf-8")
    (trabalhos / "ajuste-taxa.md").write_text(
        "veredito: aprovado\naprovação: Walt | 2026-09-17 | portão guiado\n\n"
        "## Decisões\n- NÃO altere `src/Proibido.cs`; ele é de outro time.\n\n"
        "## Arquivos autorizados\n- `src/Program.cs`\n- `src/Startup.cs` [confirmar] — registro de DI de outro time\n",
        encoding="utf-8",
    )
    (trabalhos / "refatorar-fila.md").write_text(
        "veredito: pendente\n\n## Arquivos autorizados\n- `src/Fila.cs`\n", encoding="utf-8"
    )


# `text=True` sozinho decodifica pelo locale: em Windows pt-BR isso e cp1252, os
# hooks respondem com acento e `·`, o reader thread morre em UnicodeDecodeError e
# `subprocess` devolve stdout=None. O suite morria antes de testar estado_sessao
# e deteccao_escrita, entao esses dois nunca tiveram verificacao.
UTF8 = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"}


def rodar(ferramenta: str, argumentos: dict, raiz: Path) -> int:
    payload = json.dumps({"tool_name": ferramenta, "tool_input": argumentos, "cwd": str(raiz)})
    processo = subprocess.run([sys.executable, str(HOOK)], input=payload, **UTF8)
    return processo.returncode


def decisao(ferramenta: str, argumentos: dict, raiz: Path) -> str | None:
    """permissionDecision que o hook devolve em stdout (None quando não decide)."""
    payload = json.dumps({"tool_name": ferramenta, "tool_input": argumentos, "cwd": str(raiz)})
    processo = subprocess.run([sys.executable, str(HOOK)], input=payload, **UTF8)
    try:
        return json.loads(processo.stdout)["hookSpecificOutput"]["permissionDecision"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return None


DECISOES = [
    # (descricao, ferramenta, argumentos, decisao esperada): o humano ja aprovou a lista, nao clica a cada arquivo
    ("arquivo da lista passa sem perguntar", "Write", {"file_path": "src/Program.cs"}, "allow"),
    ("arquivo marcado [confirmar] pergunta ao humano", "Edit", {"file_path": "src/Startup.cs"}, "ask"),
    ("conhecimento humano passa sem perguntar", "Edit", {"file_path": ".harness/anotacoes.md"}, "allow"),
    ("shell nao recebe decisao do portao", "Bash", {"command": "dotnet build"}, None),
]


CASOS = [
    # (descricao, ferramenta, argumentos, bloqueio esperado)
    ("escrita autorizada por trabalho aprovado", "Write", {"file_path": "src/Program.cs"}, False),
    ("arquivo fora da lista do trabalho aprovado", "Write", {"file_path": "src/Outro.cs"}, True),
    ("arquivo de trabalho apenas pendente", "Edit", {"file_path": "src/Fila.cs"}, True),
    ("gerado: mapa-semantico", "Write", {"file_path": ".harness/mapa-semantico.jsonl"}, True),
    ("gerado: catalogo", "Write", {"file_path": ".harness/catalogo.json"}, True),
    ("envelope de partição", "Write", {"file_path": ".harness/eventos-3.jsonl"}, False),
    ("dossiê de trabalho", "Write", {"file_path": ".harness/trabalhos/novo.md"}, False),
    ("conhecimento humano", "Edit", {"file_path": ".harness/anotacoes.md"}, False),
    ("artefato novo em .harness/", "Write", {"file_path": ".harness/inventado.json"}, True),
    ("caminho absoluto autorizado", "Write", {"file_path": "__ABS__/src/Program.cs"}, False),
    ("Write sem file_path", "Write", {}, True),
    ("shell: redirecionamento", "Bash", {"command": "echo x > src/Program.cs"}, True),
    ("shell: append no mapa", "Bash", {"command": "echo x >> .harness/mapa-semantico.jsonl"}, True),
    ("shell: Set-Content", "Bash", {"command": "Set-Content src/Program.cs x"}, True),
    ("shell: sed -i", "Bash", {"command": "sed -i 's/a/b/' src/Program.cs"}, True),
    ("shell: python -c", "Bash", {"command": 'python -c "open(\'a.cs\',\'w\')"'}, True),
    ("shell: IO.File", "Bash", {"command": "[IO.File]::WriteAllText('a.cs','x')"}, True),
    ("shell: escrita depois de comando legítimo", "Bash", {"command": "git status && cp /tmp/x src/Program.cs"}, True),
    ("shell: build", "Bash", {"command": "dotnet build"}, False),
    ("shell: testes", "Bash", {"command": "dotnet test --filter Taxa"}, False),
    ("shell: planner", "Bash", {"command": "python .harness/planejar_mapeamento.py --aplicar .harness/eventos-1.jsonl"}, False),
    ("shell: git status com pipe", "Bash", {"command": "git status | head -5"}, False),
    ("leitura não é assunto do portão", "Read", {"file_path": "src/Outro.cs"}, False),
    # lista fechada: citar o nome numa proibição não é autorizar
    ("nome citado fora da lista fechada", "Write", {"file_path": "src/Proibido.cs"}, True),
    # destinos que os próprios comandos mandam escrever
    ("panorama: /mapear manda atualizar", "Write", {"file_path": ".harness/panorama.md"}, False),
    ("erros-extrator: /topo manda registrar", "Write", {"file_path": ".harness/erros-extrator.md"}, False),
    ("vocabulario-pendente: /transcricao-contexto propõe", "Write", {"file_path": ".harness/vocabulario-pendente.md"}, False),
    # gerados que caíam na mensagem genérica
    ("gerado: plano-mapeamento", "Write", {"file_path": ".harness/plano-mapeamento.json"}, True),
    ("gerado: pendentes", "Write", {"file_path": ".harness/transversais.md"}, True),
    ("gerado: estado-docs (era liberado por engano)", "Write", {"file_path": ".harness/estado-docs.json"}, True),
    ("pipeline: sobrescrito pelo instalador", "Write", {"file_path": ".harness/planejar_mapeamento.py"}, True),
    # `>` dentro de literal não é redirecionamento
    ("shell: decisão de arquitetura com seta", "Bash",
     {"command": 'python .harness/arquitetura.py --responder fluxo "Controller > Handler" --quem walt'}, False),
    ("shell: redirecionamento com argumento citado", "Bash",
     {"command": 'echo "texto" > src/Program.cs'}, True),
    # o app de desktop expõe PowerShell como ferramenta separada de Bash
    ("PowerShell: Set-Content também é julgado", "PowerShell",
     {"command": "Set-Content src/Program.cs x"}, True),
    ("PowerShell: build continua livre", "PowerShell", {"command": "dotnet build"}, False),
    # /avaliar-mapeamento
    ("gabarito humano do mapeamento", "Write", {"file_path": ".harness/gabarito-mapeamento.jsonl"}, False),
    ("envelope de avaliação lado a lado", "Write", {"file_path": ".harness/avaliacao-haiku.jsonl"}, False),
    ("tabela de normalização vem do instalador", "Write", {"file_path": ".harness/dominio-mapeamento.json"}, True),
    ("script de avaliação vem do instalador", "Write", {"file_path": ".harness/avaliar_mapeamento.py"}, True),
    # validar_entrega
    ("configuração humana da validação", "Write", {"file_path": ".harness/validacao.json"}, False),
    ("script de validação vem do instalador", "Write", {"file_path": ".harness/validar_entrega.py"}, True),
    # curadoria de fluxo e referência
    ("arestas curadas só pelo script", "Write", {"file_path": ".harness/arestas-curadas.jsonl"}, True),
    ("padrões de fluxo só pelo script", "Edit", {"file_path": ".harness/padroes-fluxo.json"}, True),
    ("referência vem do instalador", "Write", {"file_path": ".harness/referencia-harness.md"}, True),
    ("exemplos few-shot vêm do instalador", "Edit", {"file_path": ".harness/exemplos-padrao.md"}, True),
    ("shell: curadoria pelo script", "PowerShell",
     {"command": "python .harness/curar_fluxo.py --de A --para B --tipo chama --evidencia X.cs:1 --autor agente:t"}, False),
    ("shell: validação em cascata", "PowerShell",
     {"command": "python .harness/validar_entrega.py --trabalho x --unidade y --nova-unidade"}, False),
]




# ---------------------------------------------------------------- hooks de sessão
def rodar_hook(nome: str, payload: dict, raiz: Path):
    hook = Path(__file__).resolve().parent / nome
    return subprocess.run(
        [sys.executable, str(hook)], input=json.dumps({**payload, "cwd": str(raiz)}), **UTF8
    )


def testar_sessao(raiz: Path) -> int:
    import subprocess
    falhas = 0

    def checar(descricao: str, condicao: bool) -> None:
        nonlocal falhas
        falhas += not condicao
        print(f"  [{'ok ' if condicao else 'FALHA'}] {descricao}")

    print("\n=== estado_sessao (SessionStart)")
    (raiz / ".harness" / "catalogo.json").write_text(
        json.dumps({"geracao": {"id": "ger-0123456789ab", "head": "aaaaaaa", "dirty": False}}), encoding="utf-8"
    )
    subprocess.run(["git", "init", "-q"], cwd=raiz, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=raiz, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=teste", "commit", "-qm", "fixture"],
        cwd=raiz, capture_output=True,
    )
    saida = rodar_hook("estado_sessao.py", {}, raiz)
    checar("injeta o preflight", "preflight do harness" in saida.stdout)
    checar("lista o trabalho aprovado", "ajuste-taxa" in saida.stdout)
    checar("nunca bloqueia", saida.returncode == 0)
    checar("grava a fotografia inicial", (raiz / ".harness" / ".sessao-baseline.json").exists())

    (raiz / ".harness" / "eventos-7.jsonl").write_text("{}\n", encoding="utf-8")
    checar("avisa envelope pendente", "ENVELOPE PENDENTE" in rodar_hook("estado_sessao.py", {}, raiz).stdout)

    vazio = Path(tempfile.mkdtemp())
    checar("silencioso sem .harness", rodar_hook("estado_sessao.py", {}, vazio).stdout.strip() == "")

    print("\n=== deteccao_escrita (PostToolUse)")
    rodar_hook("estado_sessao.py", {}, raiz)  # refaz a fotografia
    limpo = rodar_hook("deteccao_escrita.py", {"tool_name": "Bash"}, raiz)
    checar("silencioso quando nada mudou", limpo.returncode == 0)

    (raiz / "src" / "Program.cs").write_text("// autorizado\n// mudou\n", encoding="utf-8")
    autorizado = rodar_hook("deteccao_escrita.py", {"tool_name": "Write"}, raiz)
    checar("não alarma por arquivo autorizado", autorizado.returncode == 0)

    (raiz / "src" / "Outro.cs").write_text("// escapou pelo script\n", encoding="utf-8")
    fora = rodar_hook("deteccao_escrita.py", {"tool_name": "Bash"}, raiz)
    checar("detecta escrita fora da lista", fora.returncode == 2 and "Outro.cs" in fora.stderr)
    checar("nomeia o trabalho aprovado", "ajuste-taxa" in fora.stderr)

    print("\n=== fotografia da sessão x compactação")
    rodar_hook("estado_sessao.py", {"source": "startup", "session_id": "s1"}, raiz)
    (raiz / "src" / "Compacta.cs").write_text("// alterado antes de compactar\n", encoding="utf-8")
    compactada = rodar_hook("estado_sessao.py", {"source": "compact", "session_id": "s1"}, raiz)
    checar("reinjeta o preflight depois de compactar", "reinjetado depois da compactação" in compactada.stdout)
    depois = rodar_hook("deteccao_escrita.py", {"tool_name": "Bash"}, raiz)
    checar("compactação não absorve o que a sessão já alterou", depois.returncode == 2 and "Compacta.cs" in depois.stderr)
    rodar_hook("estado_sessao.py", {"source": "resume", "session_id": "s1"}, raiz)
    checar("retomada da mesma sessão também mantém a fotografia",
           "Compacta.cs" in rodar_hook("deteccao_escrita.py", {"tool_name": "Bash"}, raiz).stderr)
    rodar_hook("estado_sessao.py", {"source": "startup", "session_id": "s2"}, raiz)
    checar("sessão nova refaz a fotografia",
           "Compacta.cs" not in rodar_hook("deteccao_escrita.py", {"tool_name": "Bash"}, raiz).stderr)

    print("\n=== fotografia: caminho com espaço inicial, acento e renomeação; lista com subtítulos")
    repo = Path(tempfile.mkdtemp())
    (repo / ".harness" / "trabalhos").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / ".harness" / "catalogo.json").write_text(json.dumps({"geracao": {"id": "g", "head": "x"}}), encoding="utf-8")
    for nome in ("0.cs", "a.cs", "Conciliação.cs", "velho.cs", "X.cs", "appsettings.json"):
        (repo / "src" / nome).write_text("// base\n", encoding="utf-8")
    for comando in (["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
        subprocess.run(comando, cwd=repo, capture_output=True)
    # `src/0.cs` é o 1º do `git status`: linha ` M src/0.cs`, com espaço inicial — o caso que o strip cortava
    (repo / "src" / "0.cs").write_text("// alterado antes da sessão, sem git add\n", encoding="utf-8")
    (repo / "src" / "a.cs").write_text("// alterado antes da sessão, sem git add\n", encoding="utf-8")
    (repo / "src" / "Conciliação.cs").write_text("// alterado antes da sessão\n", encoding="utf-8")
    subprocess.run(["git", "mv", "src/velho.cs", "src/novo.cs"], cwd=repo, capture_output=True)
    rodar_hook("estado_sessao.py", {"source": "startup", "session_id": "f1"}, repo)
    foto = json.loads((repo / ".harness" / ".sessao-baseline.json").read_text(encoding="utf-8"))["sujos"]
    checar("fotografia guarda o 1º caminho inteiro, com acento e o destino da renomeação",
           foto == sorted(["src/0.cs", "src/a.cs", "src/Conciliação.cs", "src/novo.cs"]))
    checar("o que o humano já tinha alterado não vira alarme",
           rodar_hook("deteccao_escrita.py", {"tool_name": "Bash"}, repo).returncode == 0)
    (repo / ".harness" / "trabalhos" / "t.md").write_text(
        "veredito: aprovado\n\n## Arquivos autorizados\n### Produção\n- `src/X.cs`\n\n"
        "## Fora do escopo\n- não altere `src/appsettings.json`\n", encoding="utf-8")
    (repo / "src" / "X.cs").write_text("// autorizado\n", encoding="utf-8")
    checar("detecção lê a lista com subtítulo como o portão (arquivo autorizado não alarma)",
           rodar_hook("deteccao_escrita.py", {"tool_name": "Write"}, repo).returncode == 0)
    (repo / "src" / "appsettings.json").write_text("{}\n", encoding="utf-8")
    fora = rodar_hook("deteccao_escrita.py", {"tool_name": "Bash"}, repo)
    checar("arquivo só citado FORA da seção alarma", fora.returncode == 2 and "appsettings.json" in fora.stderr)
    (repo / "src" / "appsettings.json").write_text("// base\n", encoding="utf-8")
    # pasta nova inteira, com todos os arquivos autorizados: o git a resume num item só sem -uall
    (repo / "src" / "vencimentos" / "regras").mkdir(parents=True)
    novos = ["src/vencimentos/Calculadora.cs", "src/vencimentos/regras/Prazo.cs"]
    for rel in novos:
        (repo / rel).write_text("// novo\n", encoding="utf-8")
    (repo / ".harness" / "trabalhos" / "t.md").write_text(
        "veredito: aprovado\n\n## Arquivos autorizados\n- `src/X.cs`\n"
        + "".join(f"- `{rel}`\n" for rel in novos), encoding="utf-8")
    checar("pasta nova com todos os arquivos autorizados não alarma",
           rodar_hook("deteccao_escrita.py", {"tool_name": "Write"}, repo).returncode == 0)
    (repo / "src" / "vencimentos" / "Intruso.cs").write_text("// fora da lista\n", encoding="utf-8")
    intruso = rodar_hook("deteccao_escrita.py", {"tool_name": "Bash"}, repo)
    checar("arquivo novo fora da lista, dentro da mesma pasta, alarma sozinho",
           intruso.returncode == 2 and "Intruso.cs" in intruso.stderr and "Calculadora.cs" not in intruso.stderr)
    return falhas


def main() -> int:
    falhas = 0
    with tempfile.TemporaryDirectory() as tmp:
        raiz = Path(tmp)
        montar_fixture(raiz)
        for descricao, ferramenta, argumentos, esperado_bloqueio in CASOS:
            argumentos = {
                k: (v.replace("__ABS__", str(raiz)) if isinstance(v, str) else v)
                for k, v in argumentos.items()
            }
            codigo = rodar(ferramenta, argumentos, raiz)
            bloqueou = codigo == 2
            ok = bloqueou == esperado_bloqueio
            falhas += not ok
            veredito = "bloqueia" if bloqueou else "libera "
            print(f"  [{'ok ' if ok else 'FALHA'}] {veredito} | {descricao}")

        for descricao, ferramenta, argumentos, esperada in DECISOES:
            obtida = decisao(ferramenta, argumentos, raiz)
            ok = obtida == esperada
            falhas += not ok
            print(f"  [{'ok ' if ok else 'FALHA'}] {obtida or 'sem decisão':10} | {descricao}")

        # portao quebrado deve negar, nao liberar
        processo = subprocess.run([sys.executable, str(HOOK)], input="{nao e json", **UTF8)
        ok = processo.returncode == 2
        falhas += not ok
        print(f"  [{'ok ' if ok else 'FALHA'}] falha fechada | entrada invalida nega escrita")

        falhas += testar_sessao(raiz)

    print(f"\nfalhas: {falhas}")
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
