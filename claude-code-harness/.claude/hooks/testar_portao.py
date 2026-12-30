#!/usr/bin/env python3
"""Testa o portao rodando o hook de verdade, como o Claude Code o roda.

Monta um repositorio-fixture temporario com trabalhos em varios estados e manda
JSON pelo stdin do hook. Criterio: codigo 2 bloqueia, 0 libera.

Uso:  python .claude/hooks/testar_portao.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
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
    ("liberar dado sensível pergunta ao humano", "Bash", {"command": 'python .harness/enviar.py liberar a1b2c3d4 --quem "Ana" --motivo "valor de teste"'}, "ask"),
    ("push para ramo compartilhado pergunta ao humano", "PowerShell", {"command": "python .harness/enviar.py push --direto"}, "ask"),
    ("push para ramo compartilhado em duas linhas pergunta", "Bash", {"command": "python .harness/enviar.py push \\\n  --direto"}, "ask"),
    ("push de ramo de trabalho não pergunta pelo portão", "Bash", {"command": "python .harness/enviar.py push"}, None),
    ("abrir MR não pergunta pelo portão", "Bash", {"command": "python .harness/enviar.py mr --titulo x --corpo-de .harness/mr.md"}, None),
]


CASOS = [
    # (descricao, ferramenta, argumentos, bloqueio esperado)
    ("escrita autorizada por trabalho aprovado", "Write", {"file_path": "src/Program.cs"}, False),
    ("arquivo fora da lista do trabalho aprovado", "Write", {"file_path": "src/Outro.cs"}, True),
    ("arquivo de trabalho apenas pendente", "Edit", {"file_path": "src/Fila.cs"}, True),
    ("mesmo nome da lista, em outra pasta", "Write", {"file_path": "worker/Program.cs"}, True),
    ("mesmo nome da lista, na raiz", "Write", {"file_path": "Program.cs"}, True),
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
    ("shell: python -c que grava", "Bash", {"command": 'python -c "open(\'a.cs\',\'w\')"'}, True),
    ("shell: IO.File", "Bash", {"command": "[IO.File]::WriteAllText('a.cs','x')"}, True),
    ("shell: escrita depois de comando legítimo", "Bash", {"command": "git status && cp /tmp/x src/Program.cs"}, True),
    ("gerado: relatório de segurança", "Write", {"file_path": ".harness/seguranca.md"}, True),
    ("shell: atualizar a lista do mês", "Bash", {"command": "python .harness/seguranca.py --atualizar"}, False),
    ("shell: adiar com o nome de quem adiou", "Bash", {"command": 'python .harness/seguranca.py --adiar --quem "Ana" --motivo "reunião > 1h"'}, False),
    ("shell: varrer uma pasta de repositórios", "Bash", {"command": 'python .harness/seguranca.py --pasta "C:\\Repos"'}, False),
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
    ("índices informados pelo humano: o agente grava a resposta", "Write", {"file_path": ".harness/indices-informados.json"}, False),
    ("consultas verificadas: só o validador grava", "Write", {"file_path": ".harness/consultas-verificadas.jsonl"}, True),
    ("consultas verificadas: nem por Edit", "Edit", {"file_path": ".harness/consultas-verificadas.jsonl"}, True),
    ("shell: curadoria pelo script", "PowerShell",
     {"command": "python .harness/curar_fluxo.py --de A --para B --tipo chama --evidencia X.cs:1 --autor agente:t"}, False),
    ("shell: validação em cascata", "PowerShell",
     {"command": "python .harness/validar_entrega.py --trabalho x --unidade y --nova-unidade"}, False),
    # B11: heredoc é dado; saída descartada não grava arquivo
    ("heredoc: mensagem com trailer <noreply@...> não é redirecionamento, e citar open('x','w') nela não é código", "Bash",
     {"command": "python .harness/enviar.py commit -F - src/a.cs <<'EOF'\nTroca o open('x','w') por fila\n\nCo-Authored-By: Claude <noreply@anthropic.com>\nEOF"}, False),
    ("heredoc: python lendo o script do stdin, só análise, com > e >= no corpo", "Bash",
     {"command": "python - <<'EOF'\nimport json\nprint(len('abc') > 2, 3 >= 1)\nEOF"}, False),
    ("heredoc: python do stdin que abre arquivo para escrita continua barrado", "Bash",
     {"command": "python - <<'EOF'\nopen('src/Program.cs', 'w').write('x')\nEOF"}, True),
    ("heredoc: python do stdin com write_text continua barrado", "Bash",
     {"command": "python3 - <<'EOF'\nfrom pathlib import Path\nPath('a.cs').write_text('x')\nEOF"}, True),
    # CL-617: aspas aninhadas, código inline julgado pelo conteúdo, prefixo de comando
    ("aspas aninhadas: busca só de leitura com \"$(grep -E \"<[^>]*>\" ...)\" passa", "Bash",
     {"command": 'for f in $(git grep -l Coleta); do n="$(grep -cE "class <[^>]*Coleta" "$f")"; echo "$f $n"; done'}, False),
    ("aspas aninhadas: $( ) dentro de aspas que redireciona continua barrado", "Bash",
     {"command": 'x="$(echo "a" > src/Program.cs)"'}, True),
    ("python -c só de leitura passa", "Bash",
     {"command": 'python -c "import json; print(json.load(open(\'.harness/catalogo.json\')))"'}, False),
    ("python -c que chama outro programa é barrado", "Bash",
     {"command": 'python -c "import subprocess; subprocess.run([\'cp\', \'a\', \'b\'])"'}, True),
    ("variável antes de python -c que grava não escapa", "Bash", {"command": 'FOO=1 python -c "open(\'a.cs\',\'w\')"'}, True),
    ("variável antes de cp não escapa", "Bash", {"command": "FOO=1 cp src/a.cs src/b.cs"}, True),
    ("xargs cp é barrado", "Bash", {"command": "git ls-files | xargs cp -t /tmp/x"}, True),
    ("find -exec mv é barrado", "Bash", {"command": "find . -name '*.cs' -exec mv {} /tmp/x ;"}, True),
    ("bash -c julgado pelo conteúdo: leitura passa", "Bash", {"command": 'bash -c "git status && grep -n x src"'}, False),
    ("bash -c julgado pelo conteúdo: redirecionamento barrado", "Bash", {"command": 'bash -c "echo x > src/a.cs"'}, True),
    ("heredoc python que chama os.system é barrado", "Bash",
     {"command": "python3 - <<'EOF'\nimport os\nos.system('cp a b')\nEOF"}, True),
    ("telemetria por script passa", "Bash",
     {"command": 'python .harness/telemetria.py task="CL-617 (parte, implementação)" reuso=sim perguntas=2'}, False),
    ("telemetria.jsonl é conhecimento humano", "Write", {"file_path": ".harness/telemetria-tarefas.jsonl"}, False),
    ("heredoc: bash do stdin com redirecionamento no corpo é barrado", "Bash",
     {"command": "bash <<'EOF'\necho x > src/Program.cs\nEOF"}, True),
    ("heredoc: cat > arquivo <<EOF continua barrado", "Bash",
     {"command": "cat > src/Program.cs <<'EOF'\nx\nEOF"}, True),
    ("saída descartada: dotnet build 2>/dev/null", "Bash", {"command": "dotnet build 2>/dev/null"}, False),
    ("saída descartada: >/dev/null 2>&1", "Bash", {"command": "dotnet test >/dev/null 2>&1"}, False),
    ("saída para arquivo continua barrada mesmo com /dev/null no mesmo comando", "Bash",
     {"command": "dotnet test >/dev/null && echo x > src/Program.cs"}, True),
    # comando de escrita em qualquer posição de rodar, não só no começo da linha
    ("cp na segunda linha é barrado", "Bash", {"command": "git status\ncp a b"}, True),
    ("cp dentro de for é barrado", "Bash", {"command": "for f in *; do cp $f /x; done"}, True),
    ("cp depois de & é barrado", "Bash", {"command": "sleep 1 & cp a b"}, True),
    ("cp em subshell é barrado", "Bash", {"command": "x=$(cp a b)"}, True),
    ("cp depois de comentário com apóstrofo é barrado", "Bash", {"command": "# it's a copy\ncp a b"}, True),
    ("comentário que cita cp passa", "Bash", {"command": "git status # cp a b"}, False),
    ("cp pelo caminho inteiro é barrado", "Bash", {"command": "/bin/cp a b"}, True),
    ("cp depois de timeout é barrado", "Bash", {"command": "timeout 60 cp a b"}, True),
    ("cp por bash -lc é barrado", "Bash", {"command": 'bash -lc "cp a b"'}, True),
    ("cp por eval é barrado", "Bash", {"command": "eval 'cp a b'"}, True),
    ("Copy-Item por powershell -NoProfile -Command é barrado", "Bash", {"command": 'powershell -NoProfile -ExecutionPolicy Bypass -Command "Copy-Item a b"'}, True),
    ("powershell -File com opções passa", "Bash", {"command": "powershell -NoProfile -ExecutionPolicy Bypass -File tools\\\\build.ps1 -Raiz x"}, False),
    ("script do repositório com nome de comando passa", "Bash", {"command": "./scripts/copy x y"}, False),
    ("bloco @'…'@ do PowerShell é texto", "PowerShell", {"command": "python .harness/enviar.py commit -m @'\nTira o Copy-Item\n\nnão use d'água\ncp a b\ngit push\n'@ src/a.cs"}, False),
    ("bloco @'…'@ entregue ao python é código", "PowerShell", {"command": "@'\nopen('src/x.cs','w').write('x')\n'@ | python -"}, True),
    ("Copy-Item atribuído a variável é barrado", "PowerShell", {"command": "$r = Copy-Item a b"}, True),
    ("python -X utf8 -c que grava é barrado", "Bash", {"command": "python -X utf8 -c \"open('src/x.cs','w').write('x')\""}, True),
    ("python - com argumento: o heredoc é o script", "Bash", {"command": "python3 - src/x.cs <<'EOF'\nimport sys\nopen(sys.argv[1],'w').write('x')\nEOF"}, True),
    ("opção -c do programa não é código", "Bash", {"command": "python -m pytest -c pytest.ini && node cli.js -e prod"}, False),
    ("2>&1 não é separador", "Bash", {"command": "dotnet test 2>&1 | tail -5"}, False),
    # envio: um caminho só
    ("git commit direto", "Bash", {"command": "git commit -m 'ajusta'"}, True),
    ("git commit direto com heredoc", "Bash", {"command": "git commit -F - <<'EOF'\nMensagem\nEOF"}, True),
    ("git push direto", "Bash", {"command": "git push origin HEAD"}, True),
    ("git push no PowerShell", "PowerShell", {"command": "& git push"}, True),
    ("git com opção antes do verbo", "Bash", {"command": 'git -C "../api" -c user.name=x --no-pager push'}, True),
    ("git add && commit && push", "Bash", {"command": "git add -A && git commit -m x && git push"}, True),
    ("git push na segunda linha", "Bash", {"command": "git status\ngit push"}, True),
    ("git push com a linha continuada", "Bash", {"command": "git \\\n  push"}, True),
    ("git push dentro de for", "Bash", {"command": "for r in a b; do git push $r; done"}, True),
    ("git push por bash -c", "Bash", {"command": 'bash -c "git push"'}, True),
    ("git push pelo caminho inteiro do git.exe", "PowerShell", {"command": '& "C:\\Program Files\\Git\\bin\\git.exe" push origin HEAD'}, True),
    ("git push com a saída numa variável", "PowerShell", {"command": "$r = git push 2>&1"}, True),
    ("git push por powershell -NoProfile -Command", "Bash", {"command": 'powershell -NoProfile -Command "git push"'}, True),
    ("gh com o repositório antes do verbo", "Bash", {"command": "gh --repo loja/api pr create --fill"}, True),
    ("gh pr create direto", "Bash", {"command": "gh pr create --title x --body y"}, True),
    ("glab mr create direto", "PowerShell", {"command": "glab mr create --title x"}, True),
    ("git stash push não é envio", "Bash", {"command": "git stash push -m x"}, False),
    ("ajuda do git push passa", "Bash", {"command": "git push --help"}, False),
    ("texto que cita git push passa", "Bash", {"command": 'git log --grep "git push" && grep -rn "git commit" docs'}, False),
    ("commit pelo enviar.py", "Bash", {"command": 'python .harness/enviar.py commit -m "tira o git push do script" src/Program.cs'}, False),
    ("push pelo enviar.py", "PowerShell", {"command": "python .harness/enviar.py push"}, False),
    ("PR pelo enviar.py", "Bash", {"command": 'python .harness/enviar.py pr --titulo "Frete" --corpo-de .harness/trabalhos/pr.md'}, False),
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
    depois = rodar_hook("deteccao_escrita.py", {"tool_name": "Bash", "session_id": "s1"}, raiz)
    checar("compactação não absorve o que a sessão já alterou", depois.returncode == 2 and "Compacta.cs" in depois.stderr)
    rodar_hook("estado_sessao.py", {"source": "resume", "session_id": "s1"}, raiz)
    checar("retomada da mesma sessão também mantém a fotografia",
           "Compacta.cs" in rodar_hook("deteccao_escrita.py", {"tool_name": "Bash", "session_id": "s1"}, raiz).stderr)
    rodar_hook("estado_sessao.py", {"source": "startup", "session_id": "s2"}, raiz)
    checar("sessão nova refaz a fotografia",
           "Compacta.cs" not in rodar_hook("deteccao_escrita.py", {"tool_name": "Bash", "session_id": "s2"}, raiz).stderr)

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
    foto = json.loads((repo / ".harness" / ".sessao-baseline-f1.json").read_text(encoding="utf-8"))["sujos"]
    checar("fotografia guarda o 1º caminho inteiro, com acento e o destino da renomeação",
           foto == sorted(["src/0.cs", "src/a.cs", "src/Conciliação.cs", "src/novo.cs"]))
    checar("o que o humano já tinha alterado não vira alarme",
           rodar_hook("deteccao_escrita.py", {"tool_name": "Bash", "session_id": "f1"}, repo).returncode == 0)
    (repo / ".harness" / "trabalhos" / "t.md").write_text(
        "veredito: aprovado\n\n## Arquivos autorizados\n### Produção\n- `src/X.cs`\n\n"
        "## Fora do escopo\n- não altere `src/appsettings.json`\n", encoding="utf-8")
    (repo / "src" / "X.cs").write_text("// autorizado\n", encoding="utf-8")
    checar("detecção lê a lista com subtítulo como o portão (arquivo autorizado não alarma)",
           rodar_hook("deteccao_escrita.py", {"tool_name": "Write", "session_id": "f1"}, repo).returncode == 0)
    (repo / "src" / "appsettings.json").write_text("{}\n", encoding="utf-8")
    fora = rodar_hook("deteccao_escrita.py", {"tool_name": "Bash", "session_id": "f1"}, repo)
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
           rodar_hook("deteccao_escrita.py", {"tool_name": "Write", "session_id": "f1"}, repo).returncode == 0)
    (repo / "src" / "vencimentos" / "Intruso.cs").write_text("// fora da lista\n", encoding="utf-8")
    intruso = rodar_hook("deteccao_escrita.py", {"tool_name": "Bash", "session_id": "f1"}, repo)
    checar("arquivo novo fora da lista, dentro da mesma pasta, alarma sozinho",
           intruso.returncode == 2 and "Intruso.cs" in intruso.stderr and "Calculadora.cs" not in intruso.stderr)

    print("\n=== trabalho concluído antes do commit (B2) e bugfix concluído no meio de outro (B3)")
    (repo / "src" / "vencimentos" / "Intruso.cs").unlink()
    (repo / ".harness" / "trabalhos" / "t.md").write_text(
        "veredito: concluido\n\n## Arquivos autorizados\n- `src/X.cs`\n"
        + "".join(f"- `{rel}`\n" for rel in novos), encoding="utf-8")
    checar("concluído sem commit continua autorizando os arquivos dele",
           rodar_hook("deteccao_escrita.py", {"tool_name": "Write", "session_id": "f1"}, repo).returncode == 0)
    (repo / ".harness" / "trabalhos" / "bug.md").write_text(
        "veredito: concluido\n\n## Arquivos autorizados\n- `src/Conciliação.cs`\n- `src/Corrigido.cs`\n", encoding="utf-8")
    (repo / ".harness" / "trabalhos" / "t.md").write_text(
        "veredito: aprovado\n\n## Arquivos autorizados\n- `src/X.cs`\n"
        + "".join(f"- `{rel}`\n" for rel in novos), encoding="utf-8")
    (repo / "src" / "Corrigido.cs").write_text("// bugfix concluído no meio de outro trabalho\n", encoding="utf-8")
    meio = rodar_hook("deteccao_escrita.py", {"tool_name": "Write", "session_id": "f1"}, repo)
    checar("arquivo do bugfix concluído não vira alarme no trabalho aprovado em andamento",
           meio.returncode == 0 and "Corrigido.cs" not in meio.stderr)
    (repo / ".harness" / "trabalhos" / "bug.md").write_text("veredito: cancelado\n\n- `src/Corrigido.cs`\n", encoding="utf-8")
    checar("trabalho cancelado não autoriza",
           "Corrigido.cs" in rodar_hook("deteccao_escrita.py", {"tool_name": "Write", "session_id": "f1"}, repo).stderr)
    return falhas


def testar_citacao() -> int:
    """Como um caminho da lista aprovada casa com o arquivo que se quer escrever."""
    sys.path.insert(0, str(HOOK.parent))
    from portao_escrita import cita
    print("\n=== lista aprovada: qual arquivo cada entrada autoriza")
    casos = {  # (o que a lista traz, o arquivo): autoriza?
        ("- `src/Api/Program.cs`", "src/Api/Program.cs"): True, ("- `src/Api/Program.cs`", "src/Worker/Program.cs"): False, ("- `web/package.json`", "package.json"): False,
        ("- `web/package.json`", "api/package.json"): False, ("- `package.json`", "package.json"): True, ("- `./package.json`", "package.json"): True, ("- `src/Loja.csproj`", "src/Loja.cs"): False,
        ("- `src/Loja.cs.bak`", "src/Loja.cs"): False, ("- `MeuPedido.cs`", "src/Pedido.cs"): False, ("- `Pedidos/Criar.cs`", "src/App/Pedidos/Criar.cs"): True, ("- `Pedidos/Criar.cs`", "src/App/Notas/Criar.cs"): False,
        ("- `…/Pedidos/Criar.cs`", "src/App/Pedidos/Criar.cs"): True, ("- `.../Criar.cs`", "src/App/Pedidos/Criar.cs"): True, ("- Criar.cs", "src/App/Pedidos/Criar.cs"): True, ("- **src/a.ts**: ajusta", "src/a.ts"): True,
        ("- [src/a.ts](src/a.ts)", "src/a.ts"): True, ("- src/a.ts:12, src/b.ts.", "src/b.ts"): True, ("- `C:/Repo/loja/src/a.ts`", "src/a.ts"): True, ("- `/home/ana/loja/package.json`", "package.json"): True,
        ("- `src/Meu Projeto/A.cs`", "src/Meu Projeto/A.cs"): True, ("- `app/pedidos/[id]/page.tsx`", "app/pedidos/[id]/page.tsx"): True, ("- `app/pedidos/[id]/page.tsx`", "app/notas/[id]/page.tsx"): False,
        ("- `loja-api/src/a.ts`", "src/a.ts"): True, ("- `.github/workflows/build.yml`", ".github/workflows/build.yml"): True, ("- `.github/workflows/build.yml`", "outro/workflows/build.yml"): False}
    erradas = [k for k, espera in casos.items() if cita(k[0], k[1], k[1].rsplit("/", 1)[-1]) != espera]
    print(f"  [{'FALHA' if erradas else 'ok '}] {len(casos)} entradas: o mesmo nome em outra pasta não é autorizado" + (f"  → {erradas}" if erradas else ""))
    return int(bool(erradas))


def testar_extras() -> int:
    """B11 (pasta temporária da sessão), B12 (remover criado) e B15 (outro repositório)."""
    import os
    falhas = 0

    def checar(descricao: str, condicao: bool, detalhe: str = "") -> None:
        nonlocal falhas
        falhas += not condicao
        print(f"  [{'ok ' if condicao else 'FALHA'}] {descricao}" + (f"  → {detalhe}" if detalhe and not condicao else ""))

    def hook(ferramenta: str, argumentos: dict, raiz: Path, extra_env: dict | None = None, sessao: str = "s-teste"):
        payload = json.dumps({"tool_name": ferramenta, "tool_input": argumentos, "cwd": str(raiz), "session_id": sessao})
        return subprocess.run([sys.executable, str(HOOK)], input=payload, env={**os.environ, **(extra_env or {})}, **UTF8)

    print("\n=== pasta temporária da sessão, outro repositório e remoção do criado (B11, B15, B12)")
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as fora:
        raiz, outra = Path(tmp) / "repo", Path(tmp) / "outro"
        montar_fixture(raiz)
        (outra / ".harness" / "trabalhos").mkdir(parents=True)
        scratch = Path(tempfile.gettempdir()) / "claude-teste" / "projeto" / "s-teste" / "scratchpad"
        scratch.mkdir(parents=True, exist_ok=True)
        try:
            r = hook("Write", {"file_path": str(scratch / "analise.py")}, raiz)
            checar("Write na pasta temporária da sessão passa", r.returncode == 0 and "pasta temporaria da sessao" in r.stdout,
                   r.stderr[-200:])
            checar("Write em outra sessão (outro id) continua barrado",
                   hook("Write", {"file_path": str(scratch / "x.py")}, raiz, sessao="outra").returncode == 2)
            checar("Write em /tmp qualquer continua barrado", hook("Write", {"file_path": str(Path(fora) / "x.py")}, raiz).returncode == 2)
            checar("redirecionamento para a pasta temporária (caminho absoluto) passa",
                   hook("Bash", {"command": f"dotnet test > {scratch}/saida.log"}, raiz).returncode == 0)
            checar("redirecionamento para o repositório continua barrado",
                   hook("Bash", {"command": f"dotnet test > {raiz}/src/Program.cs"}, raiz).returncode == 2)
            checar("pasta declarada em HARNESS_PASTA_TEMP também vale",
                   hook("Write", {"file_path": str(Path(fora) / "y.txt")}, raiz, {"HARNESS_PASTA_TEMP": fora}).returncode == 0)
            config = {"CLAUDE_CONFIG_DIR": fora}
            memoria = Path(fora) / "projects" / "-repo" / "memory" / "notas.md"
            r = hook("Write", {"file_path": str(memoria)}, raiz, config)
            checar("memória do Claude Code (projects/<projeto>/memory) passa", r.returncode == 0 and "memoria" in r.stdout,
                   r.stderr[-200:])
            checar("o resto da pasta do Claude Code continua barrado",
                   hook("Write", {"file_path": str(Path(fora) / "projects" / "-repo" / "x.jsonl")}, raiz, config).returncode == 2
                   and hook("Write", {"file_path": str(Path(fora) / "settings.json")}, raiz, config).returncode == 2)
        finally:
            import shutil as _sh
            _sh.rmtree(Path(tempfile.gettempdir()) / "claude-teste", ignore_errors=True)

        alvo = outra / ".harness" / "trabalhos" / "dossie.md"
        r = hook("Write", {"file_path": str(alvo)}, raiz)
        checar("escrita em OUTRO repositório com harness: recusa e manda abrir sessão lá",
               r.returncode == 2 and "OUTRO repositorio" in r.stderr and "Abra uma sessao" in r.stderr
               and "HARNESS_RAIZES_ADICIONAIS" in r.stderr, r.stderr[-300:])
        r = hook("Write", {"file_path": str(alvo)}, raiz, {"HARNESS_RAIZES_ADICIONAIS": str(outra)})
        checar("raiz adicional declarada pelo humano: o dossiê do outro repositório passa", r.returncode == 0, r.stderr[-300:])
        r = hook("Write", {"file_path": str(outra / "src" / "X.cs")}, raiz, {"HARNESS_RAIZES_ADICIONAIS": str(outra)})
        checar("raiz adicional não libera código sem trabalho aprovado lá", r.returncode == 2, r.stderr[-300:])

        for comando in (["git", "init", "-q"], ["git", "add", "-A"],
                        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(comando, cwd=raiz, capture_output=True)
        harness = raiz / ".harness"
        shutil_copy = __import__("shutil").copy2
        shutil_copy(Path(__file__).resolve().parents[3] / "harness-core" / "remover_criado.py", harness / "remover_criado.py")
        shutil_copy(Path(__file__).resolve().parents[3] / "harness-core" / "validar_entrega.py", harness / "validar_entrega.py")
        shutil_copy(Path(__file__).resolve().parents[3] / "harness-core" / "arvore_trabalhos.py", harness / "arvore_trabalhos.py")
        (raiz / "src" / "Criado.cs").write_text("// criado nesta unidade\n", encoding="utf-8")
        (raiz / "src" / "Pasta").mkdir()
        (raiz / "src" / "Pasta" / "Novo.cs").write_text("// criado nesta unidade\n", encoding="utf-8")
        (raiz / "src" / "Sensivel.cs").write_text("// criado\n", encoding="utf-8")
        (raiz / "src" / "Escondido.cs").write_text("// criado e não listado\n", encoding="utf-8")
        (harness / "trabalhos" / "ajuste-taxa.md").write_text(
            "veredito: aprovado\n\n## Arquivos autorizados\n- `src/Program.cs`\n- `src/Criado.cs`\n- `src/Pasta/Novo.cs`\n"
            "- `src/Sensivel.cs` [confirmar]\n", encoding="utf-8")

        def remover(*args: str):
            return subprocess.run([sys.executable, str(harness / "remover_criado.py"), *args], cwd=raiz, **UTF8)

        r = remover("src/Criado.cs", "--simular")
        checar("remover_criado --simular não apaga", r.returncode == 0 and (raiz / "src/Criado.cs").exists() and "removeria" in r.stdout,
               r.stdout + r.stderr)
        r = remover("src/Criado.cs")
        checar("arquivo criado, autorizado e nunca rastreado é removido", r.returncode == 0 and not (raiz / "src/Criado.cs").exists(),
               r.stdout + r.stderr)
        r = remover("src/Pasta/Novo.cs")
        checar("remove também a pasta que ficou vazia", r.returncode == 0 and not (raiz / "src/Pasta").exists(), r.stdout)
        r = remover("src/Program.cs")
        checar("arquivo rastreado pelo git: recusa (reverter é decisão do humano)",
               r.returncode == 2 and "rastreado" in r.stdout and (raiz / "src/Program.cs").exists(), r.stdout)
        r = remover("src/Escondido.cs")
        checar("arquivo que nenhum trabalho lista: recusa", r.returncode == 2 and "nenhum trabalho" in r.stdout
               and (raiz / "src/Escondido.cs").exists(), r.stdout)
        r = remover("src/Sensivel.cs")
        checar("arquivo [confirmar]: o humano decide", r.returncode == 2 and "[confirmar]" in r.stdout
               and (raiz / "src/Sensivel.cs").exists(), r.stdout)
        r = remover(".harness/trabalhos/ajuste-taxa.md")
        checar(".harness/ não se apaga por aqui", r.returncode == 2 and (harness / "trabalhos/ajuste-taxa.md").exists(), r.stdout)
        r = remover(str(Path(tmp) / "outro" / "x.cs"))
        checar("fora do repositório: recusa", r.returncode == 2 and "fora do repositório" in r.stdout, r.stdout)
        checar("o portão não barra o script (rodar python .harness/ é livre)",
               hook("Bash", {"command": "python .harness/remover_criado.py src/Criado.cs --trabalho ajuste-taxa"}, raiz).returncode == 0)
    return falhas


def testar_arvore() -> int:
    """Árvore do /reuso-granular: partes em paralelo no mesmo checkout, cada sessão presa aos arquivos da sua parte."""
    import os
    import shutil
    falhas = 0

    def checar(descricao: str, condicao: bool, detalhe: str = "") -> None:
        nonlocal falhas
        falhas += not condicao
        print(f"  [{'ok ' if condicao else 'FALHA'}] {descricao}" + (f"  → {detalhe}" if detalhe and not condicao else ""))

    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}

    def hook(ferramenta: str, argumentos: dict, cwd: Path, sessao: str | None = None):
        payload = json.dumps({"tool_name": ferramenta, "tool_input": argumentos, "cwd": str(cwd), "session_id": sessao})
        return subprocess.run([sys.executable, str(HOOK)], input=payload, env=env, **UTF8)

    def escrever(cwd: Path, alvo: Path, sessao: str | None = None):
        return hook("Write", {"file_path": str(alvo)}, cwd, sessao)

    def digitar(cwd: Path, prompt: str, sessao: str):
        payload = json.dumps({"prompt": prompt, "cwd": str(cwd), "session_id": sessao})
        return subprocess.run([sys.executable, str(HOOK.parent / "vinculo_sessao.py")], input=payload, env=env, **UTF8)

    print("\n=== árvore do /reuso-granular (raiz, partes em paralelo, vínculo de sessão, pausa, outro repositório)")
    nucleo = Path(__file__).resolve().parents[3] / "harness-core"
    with tempfile.TemporaryDirectory() as tmp:
        principal, front = Path(tmp) / "repo", Path(tmp) / "front"
        for repo in (principal, front):
            (repo / "src").mkdir(parents=True)
            (repo / ".harness" / "trabalhos").mkdir(parents=True)
        for nome in ("A.cs", "B.cs", "Solto.cs"):
            (principal / "src" / nome).write_text("// x\n", encoding="utf-8")
        h = principal / ".harness"
        t = h / "trabalhos"
        shutil.copy2(nucleo / "arvore_trabalhos.py", h / "arvore_trabalhos.py")

        def parte(slug: str, veredito: str, arquivo: str) -> None:
            (t / f"{slug}.md").write_text(f"---\nveredito: {veredito}\npapel: parte\npai: cl\nonda: 0\n---\n"
                                          f"## Arquivos autorizados\n- `{arquivo}`\n", encoding="utf-8")

        def raiz_em(veredito: str, pausado: str = "") -> None:
            (t / "cl.md").write_text(f"---\nveredito: {veredito}\npapel: raiz\nfilhos: [cl--a, cl--b, cl--front]\n"
                                     f"repositorios: [{front}]\n" + (f"pausado: {pausado}\n" if pausado else "")
                                     + "---\n## Arquivos autorizados\n- `src/A.cs`\n- `src/B.cs`\n", encoding="utf-8")

        raiz_em("aprovado")
        parte("cl--a", "na-fila", "src/A.cs")
        parte("cl--b", "na-fila", "src/B.cs")
        r = escrever(principal, principal / "src/B.cs", "sb")
        checar("raiz em `aprovado` com a lista não autoriza: quem autoriza é a parte",
               r.returncode == 2 and "na-fila" in r.stderr, r.stderr[-300:])
        raiz_em("particionado")
        parte("cl--a", "aprovado", "src/A.cs")
        parte("cl--b", "aprovado", "src/B.cs")
        r = escrever(principal, principal / "src/A.cs", "sa")
        checar("parte `aprovado` sem sessão ligada não escreve, e o motivo diz como abrir",
               r.returncode == 2 and "/reuso-granular --parte cl--a" in r.stderr, r.stderr[-300:])
        r = digitar(principal, "/reuso-granular --parte cl--a", "sa")
        checar("o hook liga a sessão à parte e avisa", r.returncode == 0 and "parte cl--a" in r.stdout, r.stdout + r.stderr)
        digitar(principal, "/reuso-granular --parte cl--b", "sb")
        r = escrever(principal, principal / "src/A.cs", "sa")
        checar("sessão da parte escreve o arquivo dela", r.returncode == 0, r.stderr[-300:])
        checar("ao mesmo tempo, a sessão da irmã escreve o dela (paralelo no mesmo checkout)",
               escrever(principal, principal / "src/B.cs", "sb").returncode == 0)
        r = escrever(principal, principal / "src/B.cs", "sa")
        checar("e não o arquivo da irmã", r.returncode == 2 and "da parte cl--b" in r.stderr, r.stderr[-300:])
        checar("sessão sem vínculo também não", escrever(principal, principal / "src/A.cs", "outra").returncode == 2)
        digitar(principal, "/reuso-granular --parte cl--a", "sa2")
        checar("abrir a parte em outra sessão transfere o vínculo: um escritor por parte",
               escrever(principal, principal / "src/A.cs", "sa2").returncode == 0
               and escrever(principal, principal / "src/A.cs", "sa").returncode == 2)
        raiz_em("particionado", pausado="Ana 2026-11-29, reinstalação")
        r = escrever(principal, principal / "src/A.cs", "sa2")
        checar("raiz pausado trava as partes", r.returncode == 2 and "pausado" in r.stderr, r.stderr[-300:])
        raiz_em("elaboracao")
        r = escrever(principal, principal / "src/A.cs", "sa2")
        checar("raiz de volta a `elaboracao` trava a parte", r.returncode == 2 and "particionado" in r.stderr,
               r.stderr[-300:])
        raiz_em("particionado")
        for nome, motivo in (("sessoes-arvore.json", "vínculo"), ("trabalhos/cl--a.entrega.json", "--fechamento")):
            r = escrever(principal, h / nome, "sa2")
            checar(f".harness/{nome} só muda pelo script", r.returncode == 2 and motivo in r.stderr, r.stderr[-300:])
        (t / "solto.md").write_text("veredito: aprovado\n## Arquivos autorizados\n- `src/Solto.cs`\n", encoding="utf-8")
        checar("trabalho fora da árvore segue autorizando qualquer sessão",
               escrever(principal, principal / "src/Solto.cs", "qualquer").returncode == 0)

        alvo = front / ".harness" / "trabalhos" / "cl--front.md"
        r = escrever(principal, alvo, "sa2")
        checar("sessão de parte não grava trabalho em outro repositório", r.returncode == 2 and "OUTRO" in r.stderr,
               r.stderr[-300:])
        digitar(principal, "/reuso-granular --continuar cl", "sr")
        r = escrever(principal, alvo, "sr")
        checar("sessão do raiz grava trabalho no repositório listado em `repositorios:`", r.returncode == 0, r.stderr[-300:])
        checar("mas não código de lá", escrever(principal, front / "src" / "x.ts", "sr").returncode == 2)
        checar("nem registro por script de lá",
               escrever(principal, front / ".harness" / "trabalhos" / "cl--front.entrega.json", "sr").returncode == 2)
        checar("nem código deste repositório", escrever(principal, principal / "src/A.cs", "sr").returncode == 2)

        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import estado_sessao
        checar("fotografia da sessão: uma por sessão (várias rodam no mesmo checkout)",
               estado_sessao.arquivo_baseline(principal, "sa").name == ".sessao-baseline-sa.json"
               and estado_sessao.arquivo_baseline(principal).name == ".sessao-baseline.json")

        (h / "arvore_trabalhos.py").unlink()
        r = escrever(principal, principal / "src/A.cs", "sa2")
        checar("sem o módulo da árvore no núcleo, parte não autoriza (falha fechada)", r.returncode == 2, r.stderr[-300:])
    return falhas


def testar_requisitos() -> int:
    """CL-573: bugfix com diff colado chegou a `aprovado` sem causa raiz nem fluxo da porta. Entrar em pendente/aprovado
    exige o atestado do requisitos_trabalho.py; bugfix aprovado sem causa não autoriza escrita."""
    import importlib.util
    import os
    import shutil
    falhas = 0

    def checar(descricao: str, condicao: bool, detalhe: str = "") -> None:
        nonlocal falhas
        falhas += not condicao
        print(f"  [{'ok ' if condicao else 'FALHA'}] {descricao}" + (f"  → {detalhe}" if detalhe and not condicao else ""))

    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}

    def hook(ferramenta: str, argumentos: dict, cwd: Path):
        payload = json.dumps({"tool_name": ferramenta, "tool_input": argumentos, "cwd": str(cwd)})
        return subprocess.run([sys.executable, str(HOOK)], input=payload, env=env, **UTF8)

    print("\n=== requisitos de estado do trabalho (causa raiz, porta e atestado)")
    nucleo = Path(__file__).resolve().parents[3] / "harness-core"
    with tempfile.TemporaryDirectory() as tmp:
        raiz = Path(tmp)
        (raiz / "src").mkdir()
        (raiz / "src" / "CacheInfoService.cs").write_text("// x\n", encoding="utf-8")
        h = raiz / ".harness"
        t = h / "trabalhos"
        t.mkdir(parents=True)
        shutil.copy2(nucleo / "arvore_trabalhos.py", h / "arvore_trabalhos.py")
        (h / "catalogo.json").write_text("{}", encoding="utf-8")
        spec = importlib.util.spec_from_file_location("arvore_requisitos_teste", h / "arvore_trabalhos.py")
        arvore = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = arvore
        spec.loader.exec_module(arvore)

        diff_colado =("veredito: elaboracao\ntipo: bugfix\n\n## Tarefa\naplica o diff colado:\n```diff\n"
                       "+ catch (DbUpdateException) { await RetentarAsync(); }\n```\n\n"
                       "## Arquivos autorizados\n- `src/CacheInfoService.cs`\n")
        alvo = t / "fix-cacheinfo.md"
        alvo.write_text(diff_colado, encoding="utf-8")
        r = hook("Write", {"file_path": str(alvo), "content": diff_colado.replace("elaboracao", "pendente")}, raiz)
        checar("bugfix com diff colado e sem causa raiz não entra em pendente", r.returncode == 2
               and "Causa raiz" in r.stderr and "porta:" in r.stderr, r.stderr[-300:])

        com_causa = diff_colado + ("\n## Causa raiz\n- sintoma: 23505 em IX_CacheInfos_Chave_Ativa\n"
                                   "- `Cadastro.CacheInfos.CacheInfoQuery.GetAtivoPorChave@3f2a9c1b7d4e` — "
                                   "CacheInfoQuery.cs:42\n- porta: POST /api/cadastros\n")
        alvo.write_text(com_causa, encoding="utf-8")
        pendente = com_causa.replace("veredito: elaboracao", "veredito: pendente")
        r = hook("Write", {"file_path": str(alvo), "content": pendente}, raiz)
        checar("com causa e porta, mas sem atestado do mapa, não entra em pendente",
               r.returncode == 2 and "requisitos_trabalho.py fix-cacheinfo" in r.stderr, r.stderr[-300:])

        arvore.gravar_atestado(h, "fix-cacheinfo", pendente, {"tipo": "bugfix"})
        r = hook("Write", {"file_path": str(alvo), "content": pendente}, raiz)
        checar("com atestado da mesma versão, entra em pendente", r.returncode == 0, r.stderr[-300:])
        r = hook("Edit", {"file_path": str(alvo), "old_string": "veredito: elaboracao", "new_string": "veredito: pendente"}, raiz)
        checar("Edit que leva a pendente é julgado pelo texto resultante", r.returncode == 0, r.stderr[-300:])

        outra_causa = pendente.replace("GetAtivoPorChave@3f2a9c1b7d4e", "GetPorChave@99aa88bb77cc")
        r = hook("Write", {"file_path": str(alvo), "content": outra_causa}, raiz)
        checar("causa raiz mudada depois do atestado pede conferir de novo", r.returncode == 2
               and "outra versão" in r.stderr, r.stderr[-300:])

        (h / "catalogo.json").write_text('{"nos": []}', encoding="utf-8")
        r = hook("Write", {"file_path": str(alvo), "content": pendente}, raiz)
        checar("catálogo regenerado depois do atestado pede conferir de novo", r.returncode == 2
               and "catálogo mudou" in r.stderr, r.stderr[-300:])

        alvo.write_text(pendente.replace("veredito: pendente", "veredito: aprovado"), encoding="utf-8")
        r = hook("Edit", {"file_path": str(alvo), "old_string": "## Tarefa", "new_string": "## Tarefa\n- decisão: respondida"}, raiz)
        checar("editar trabalho já aprovado sem mudar o veredito não pede atestado", r.returncode == 0, r.stderr[-300:])
        r = hook("Write", {"file_path": str(raiz / "src" / "CacheInfoService.cs")}, raiz)
        checar("bugfix aprovado com causa e porta autoriza o arquivo da lista", r.returncode == 0, r.stderr[-300:])

        alvo.write_text(diff_colado.replace("elaboracao", "aprovado"), encoding="utf-8")
        r = hook("Write", {"file_path": str(raiz / "src" / "CacheInfoService.cs")}, raiz)
        checar("bugfix aprovado à mão, só com o diff colado, não autoriza escrita", r.returncode == 2
               and "fix-cacheinfo" in r.stderr and "Causa raiz" in r.stderr, r.stderr[-400:])

        r = hook("Write", {"file_path": str(t / "fix-cacheinfo.requisitos.json"), "content": "{}"}, raiz)
        checar("atestado não se escreve à mão", r.returncode == 2 and "requisitos_trabalho.py" in r.stderr, r.stderr[-300:])

        feature = "veredito: elaboracao\ntipo: feature\n\n## Arquivos autorizados\n- `src/CacheInfoService.cs`\n"
        (t / "nova.md").write_text(feature, encoding="utf-8")
        r = hook("Write", {"file_path": str(t / "nova.md"), "content": feature.replace("elaboracao", "pendente")}, raiz)
        checar("feature também confere o mapa antes de pendente (transversal crítico sem anotação)",
               r.returncode == 2 and "requisitos_trabalho.py nova" in r.stderr, r.stderr[-300:])
        r = hook("Write", {"file_path": str(t / "nova.md"), "content": feature.replace("elaboracao", "cancelado")}, raiz)
        checar("cancelar não pede atestado", r.returncode == 0, r.stderr[-300:])
    return falhas


def testar_lembrete() -> int:
    """Pedido mensal: com a lista vencida, código não se escreve; dossiê, comando e leitura seguem livres."""
    import os
    import shutil
    from datetime import date, timedelta
    falhas = 0
    nucleo = HOOK.parents[3] / "harness-core" / "base_seguranca.py"
    print("\n=== lista de fragilidades e CVEs do mês")
    if not nucleo.is_file():
        print("  (fora do repositório do harness: base_seguranca.py não está aqui, não verificado)")
        return 0

    def checar(descricao: str, ok: bool, detalhe: str = "") -> None:
        nonlocal falhas
        falhas += not ok
        print(f"  [{'ok ' if ok else 'FALHA'}] {descricao}" + (f"  → {detalhe}" if detalhe and not ok else ""))

    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as casa:
        raiz = Path(tmp)
        montar_fixture(raiz)
        (raiz / ".harness" / "catalogo.json").write_text('{"geracao": {"id": "ger-1", "head": "", "dirty": false}}', encoding="utf-8")
        estado = Path(casa) / "harness" / "seguranca" / "estado.json"
        env = {**{k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}, "HARNESS_HOME": casa}

        def portao(ferramenta: str, argumentos: dict) -> tuple[int, str]:
            r = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"tool_name": ferramenta, "tool_input": argumentos, "cwd": str(raiz)}), env=env, **UTF8)
            return r.returncode, r.stderr

        def situacao(dados: dict | None) -> None:
            estado.parent.mkdir(parents=True, exist_ok=True)
            estado.unlink(missing_ok=True) if dados is None else estado.write_text(json.dumps(dados), encoding="utf-8")

        codigo = ("Write", {"file_path": "src/Program.cs"})
        checar("instalação sem o módulo de segurança: o portão não muda", portao(*codigo)[0] == 0)
        shutil.copy2(nucleo, raiz / ".harness")
        saida, erro = portao(*codigo)
        checar("nunca atualizada: escrita em código espera, e a recusa traz o comando", saida == 2 and "ATUALIZAR LISTA DE FRAGILIDADES DE CÓDIGO E CVEs" in erro and "seguranca.py --atualizar" in erro and "--adiar" in erro, erro)
        checar("o dossiê do trabalho não espera", portao("Write", {"file_path": ".harness/trabalhos/novo.md"})[0] == 0)
        checar("o próprio comando de atualizar não espera", portao("Bash", {"command": "python .harness/seguranca.py --atualizar"})[0] == 0)
        checar("nem o de ver as falhas exploradas", portao("Bash", {"command": "python .harness/seguranca.py --exploradas"})[0] == 0)
        hoje, mes_passado = date.today(), date.today().replace(day=1) - timedelta(days=1)
        situacao({"atualizado_em": hoje.isoformat()})
        checar("atualizada neste mês: escreve", portao(*codigo)[0] == 0)
        situacao({"atualizado_em": mes_passado.isoformat()})
        checar("atualizada no último dia do mês passado: vencida desde o dia 1", portao(*codigo)[0] == 2)

        def abrir_sessao() -> str:
            return subprocess.run([sys.executable, str(HOOK.parent / "estado_sessao.py")], input=json.dumps({"cwd": str(raiz)}), env=env, **UTF8).stdout

        checar("a sessão já começa com o pedido", "ATUALIZAR LISTA DE FRAGILIDADES" in (inicio := abrir_sessao()), inicio[-300:])
        situacao({"atualizado_em": mes_passado.isoformat(), "adiado": {"em": hoje.isoformat(), "quem": "Ana"}})
        checar("adiada hoje por uma pessoa: escreve", portao(*codigo)[0] == 0)
        situacao({"atualizado_em": mes_passado.isoformat(), "adiado": {"em": (hoje - timedelta(days=1)).isoformat(), "quem": "Ana"}})
        checar("adiada ontem: pede de novo", portao(*codigo)[0] == 2)
        print("\n=== falha explorada no meio do mês, na abertura da sessão")
        situacao({"atualizado_em": hoje.isoformat()})
        subprocess.run(["git", "init", "-q"], cwd=raiz, capture_output=True)
        script, fotografia = raiz / ".harness" / "seguranca.py", raiz / ".harness" / ".sessao-baseline.json"
        (raiz / ".harness" / "exploradas.py").write_text("", encoding="utf-8")

        def com_script(corpo: str) -> str:
            script.write_text(corpo, encoding="utf-8")
            fotografia.unlink(missing_ok=True)
            return abrir_sessao()

        inicio = com_script("")
        checar("nada a contar: o preflight sai como sempre, em texto", inicio.startswith("## preflight do harness") and "EXPLORADA" not in inicio, inicio[-300:])
        aviso = "FALHA EXPLORADA EM ATAQUES REAIS:\n- CVE-2099-0400 · não corrigida: painel 14.1.0 (corrige em 14.2.25)."
        inicio = com_script(f"import sys\nprint({aviso!r} if sys.argv[1:] == ['--exploradas', '--breve'] else 'pedido errado')\n")
        try:
            dados = json.loads(inicio)
        except ValueError:
            dados = {}
        saida = dados.get("hookSpecificOutput") or {}
        contexto = saida.get("additionalContext", "")
        checar("havendo aviso, a pessoa também o vê, com acento", dados.get("systemMessage") == aviso and saida.get("hookEventName") == "SessionStart", inicio[-400:])
        checar("e o modelo recebe o preflight inteiro, com o aviso na frente e a ordem de contar", aviso in contexto and "contando isto ao humano" in contexto and 0 < contexto.index("CVE-2099-0400") < contexto.index("geração"), contexto[-400:])
        inicio = com_script("import sys\nsys.exit('faltam parsers base')\n")
        checar("se a conferência falhar, a sessão abre e diz por quê", inicio.startswith("## preflight") and "NÃO CONFERIDAS (RuntimeError: faltam parsers base)" in inicio, inicio[-300:])
        checar("a fotografia da sessão não depende dela", fotografia.is_file())
        script.write_text("import time\ntime.sleep(20)\n", encoding="utf-8")
        sys.path.insert(0, str(HOOK.parent))
        import estado_sessao
        prazo, estado_sessao.PRAZO, comeco = estado_sessao.PRAZO, 0, time.monotonic()
        try:
            estado_sessao.falhas_exploradas(raiz)
            cortou = False
        except subprocess.TimeoutExpired:
            cortou = time.monotonic() - comeco < 10
        finally:
            estado_sessao.PRAZO = prazo
        checar("rede lenta não segura a abertura além do prazo do gancho", cortou and prazo < 20)
        script.unlink()
        (raiz / ".harness" / "exploradas.py").unlink()

        (raiz / ".harness" / "base_seguranca.py").write_text("def pendencia(:\n", encoding="utf-8")
        checar("defeito no módulo do lembrete não impede ninguém de escrever", portao(*codigo)[0] == 0)
        checar("mas a sessão diz que a lista não foi conferida", "NÃO CONFERIDA (SyntaxError" in (inicio := abrir_sessao()), inicio[-300:])
    return falhas


def testar_publicacao() -> int:
    """Texto que sai por fora do `enviar.py` (comentário, API, MCP) passa pelo mesmo detector."""
    import shutil
    falhas = 0
    nucleo = HOOK.parents[3] / "harness-core"
    print("\n=== texto publicado por gh, glab, API e MCP")
    if not (nucleo / "enviar.py").is_file():
        print("  (fora do repositório do harness: enviar.py não está aqui, não verificado)")
        return 0
    senha, token = "Vz" + "7#q8Rk2mT", "gl" + "pat-" + "x7Kq2mZ9pL4vT8wN3cR6"
    with tempfile.TemporaryDirectory() as tmp:
        raiz = Path(tmp) / "repo"
        (raiz / ".harness").mkdir(parents=True)
        for modulo in ("enviar", "dados_sensiveis", "fragilidades", "fragilidades_config", "base_seguranca"):
            shutil.copy2(nucleo / f"{modulo}.py", raiz / ".harness")
        subprocess.run(["git", "init", "-q", "."], cwd=raiz, capture_output=True)
        (raiz / "corpo.md").write_text(f"Ambiente de teste\n\nsenha: {senha}\n", encoding="utf-8")
        (raiz / "limpo.md").write_text("Ajusta o frete.\n", encoding="utf-8")
        (raiz / ".harness/pr.md").write_text("Ajusta o frete.\n", encoding="utf-8")
        sha = "3f2a" * 9 + "c1d2"
        casos = [
            ("comentário limpo passa", "Bash", {"command": 'gh pr comment 3 --body "Ajustei o frete."'}, False),
            ("comentário com senha é barrado", "Bash", {"command": f'gh pr comment 3 --body "senha: {senha}"'}, True),
            ("comentário lido de arquivo é conferido", "Bash", {"command": "gh issue create --title Erro --body-file corpo.md"}, True),
            ("arquivo limpo passa", "Bash", {"command": "gh issue create --title Erro --body-file limpo.md"}, False),
            ("texto guardado em .harness/ passa: só o conteúdo sai", "Bash", {"command": "gh pr edit 3 --body-file .harness/pr.md && python .harness/enviar.py push"}, False),
            ("arquivo que não se lê não sai", "Bash", {"command": "gh issue create --title Erro --body-file sumiu.md"}, True),
            ("texto pelo heredoc é conferido", "Bash", {"command": f"gh issue create --title Erro --body-file - <<'EOF'\nsenha: {senha}\nEOF"}, True),
            ("texto pelo heredoc limpo passa", "Bash", {"command": "gh issue create --title Erro --body-file - <<'EOF'\nAjusta o frete.\nEOF"}, False),
            ("texto por $(cat arquivo) é conferido", "Bash", {"command": 'gh pr comment 3 --body "$(cat corpo.md)"'}, True),
            ("repositório antes do verbo também é conferido", "Bash", {"command": f'gh -R loja/api issue create --title x --body "senha: {senha}"'}, True),
            ("nota de MR com token é barrada", "PowerShell", {"command": f'glab mr note 3 -m "use {token}"'}, True),
            ("MR por curl, com o token escrito, é barrado", "Bash", {"command": f"curl -X POST -H 'PRIVATE-TOKEN: {token}' https://gitlab.invalid/api/v4/projects/1/merge_requests"}, True),
            ("a mesma chamada com o token na variável passa", "Bash", {"command": 'curl -X POST -H "PRIVATE-TOKEN: $TOKEN" https://gitlab.invalid/api/v4/projects/1/merge_requests'}, False),
            ("leitura pela API passa", "Bash", {"command": f"gh api repos/loja/api/commits/{sha}"}, False),
            ("curl para outro lugar não é assunto daqui", "Bash", {"command": "curl http://localhost:5000/health"}, False),
            ("MCP: PR limpo passa", "mcp__github__create_pull_request", {"title": "Frete", "body": "Ajusta o frete.", "head": "feature/frete"}, False),
            ("MCP: PR com menção ao harness é barrado", "mcp__github__create_pull_request", {"title": "Frete", "body": "ver .harness/trabalhos/frete.md"}, True),
            ("MCP: arquivo enviado com senha é barrado", "mcp__github__push_files", {"files": [{"path": "src/appsettings.json", "content": f'{{"Password": "{senha}"}}'}]}, True),
            ("MCP: arquivo de ambiente é barrado pelo nome", "mcp__github__create_or_update_file", {"path": ".env", "content": "A=1"}, True),
            ("MCP: sha do commit nos argumentos passa", "mcp__github__create_or_update_file", {"path": "src/a.cs", "content": "class A { }", "sha": sha, "commit_id": sha}, False),
            ("MCP: senha em argumento com nome é barrada", "mcp__jira__addComment", {"issue": "X-1", "comentario": "ok", "password": senha}, True),
            ("MCP: leitura não é conferida", "mcp__github__get_file_contents", {"path": "src/a.cs", "ref": token}, False),
            ("MCP do harness fica de fora", "mcp__harness__add_nota", {"texto": f"senha: {senha}"}, False),
            ("MCP de agenda não é assunto daqui", "mcp__calendar__create_event", {"attendees": ["maria@lojacentral-7k2q.com.br"]}, False),
        ]
        for descricao, ferramenta, argumentos, barra in casos:
            payload = json.dumps({"tool_name": ferramenta, "tool_input": argumentos, "cwd": str(raiz)})
            processo = subprocess.run([sys.executable, str(HOOK)], input=payload, env={**os.environ, "HARNESS_HOME": str(Path(tmp) / "casa")}, **UTF8)
            ok = processo.returncode == (2 if barra else 0) and senha not in processo.stderr and token not in processo.stderr and "falhou" not in processo.stderr
            falhas += not ok
            print(f"  [{'ok ' if ok else 'FALHA'}] {descricao}" + ("" if ok else f"  → {processo.returncode} {processo.stderr[:600]}"))
        for descricao, ferramenta, argumentos, esperada in [
            ("juntar o PR pergunta ao humano", "Bash", {"command": "git status && gh pr merge 3 --squash"}, "ask"),
            ("juntar o MR pergunta ao humano", "PowerShell", {"command": "glab -R loja/api mr merge 3 --yes"}, "ask"),
            ("aprovar o PR pergunta ao humano", "Bash", {"command": "bash -lc 'gh pr review 3 --approve'"}, "ask"),
            ("juntar por MCP pergunta ao humano", "mcp__github__merge_pull_request", {"pullNumber": 3}, "ask"),
            ("abrir MR por MCP não é juntar", "mcp__gitlab__create_merge_request", {"title": "x"}, None),
        ]:
            obtida = decisao(ferramenta, argumentos, raiz)
            falhas += obtida != esperada
            print(f"  [{'ok ' if obtida == esperada else 'FALHA'}] {obtida or 'sem decisão':10} | {descricao}")
    return falhas


# O que o registro público responderia; endereço fora daqui é pacote que não existe, e `fora-do-ar` não responde.
REGISTRO_DE_MENTIRA = '''


def _pedir(url):
    nome = url.split("/index.json")[0].rsplit("/", 1)[-1].split("text=")[-1].split("packageid:")[-1]
    if nome == "fora-do-ar":
        raise SemRegistro("tempo esgotado")
    antigas = {"zod": ["4.1.0", {}], "rxjs": ["7.8.2", {}], "antigo": ["2.88.2", {"deprecated": "sem manutenção"}]}
    if "nuget" in url:
        if nome.lower() != "csvhelper":
            return None
        folha = {"catalogEntry": {"version": "33.1.0", "published": "2025-06-01T00:00:00Z", "listed": True}}
        return {"data": [{"id": "CsvHelper", "totalDownloads": 9000000}]} if "query" in url else {"items": [{"lower": "33.1.0", "upper": "33.1.0", "items": [folha]}]}
    if nome not in antigas:
        return None
    versao, extra = antigas[nome]
    if "search" in url:
        return {"objects": [{"package": {"name": nome}, "downloads": {"weekly": 9000000}}]}
    return {"dist-tags": {"latest": versao}, "time": {"created": "2015-01-01T00:00:00Z", versao: "2025-01-01T00:00:00Z"}, "versions": {versao: extra}}
'''


def testar_pacotes() -> int:
    """Pacote novo é conferido antes de instalar e antes de entrar no arquivo de pacotes. Nada aqui usa a rede."""
    import shutil
    from datetime import date
    falhas = 0
    nucleo = HOOK.parents[3] / "harness-core"
    print("\n=== pacote novo")
    if not (nucleo / "pacote_novo.py").is_file():
        print("  (fora do repositório do harness: pacote_novo.py não está aqui, não verificado)")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        raiz, casa = Path(tmp) / "repo", Path(tmp) / "casa"
        (raiz / ".harness/trabalhos").mkdir(parents=True)
        (raiz / ".harness/trabalhos/pacotes.md").write_text("veredito: aprovado\naprovação: Ana | 2026-12-28 | portão guiado\n\n## Arquivos autorizados\n- `web/package.json`\n- `src/Loja.csproj`\n", encoding="utf-8")
        (raiz / "web/node_modules/.bin").mkdir(parents=True)
        (raiz / "web/node_modules/.bin/tsc").write_text("x", encoding="utf-8")
        (raiz / "web/package.json").write_text('{"dependencies": {"rxjs": "~7.8.0"}}', encoding="utf-8")
        (raiz / "src").mkdir()
        (raiz / "src/Loja.csproj").write_text("<Project>\n<ItemGroup>\n</ItemGroup>\n</Project>", encoding="utf-8")
        subprocess.run(["git", "init", "-q", "."], cwd=raiz, capture_output=True)
        (casa / "harness/seguranca").mkdir(parents=True)
        (casa / "harness/seguranca/estado.json").write_text(json.dumps({"atualizado_em": date.today().isoformat()}), encoding="utf-8")
        env = {**{k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "HARNESS_SEM_REGISTRO")}, "HARNESS_HOME": str(casa)}

        def portao(ferramenta: str, argumentos: dict, **extra) -> tuple[str, str]:
            payload = json.dumps({"tool_name": ferramenta, "tool_input": argumentos, "cwd": str(raiz)})
            r = subprocess.run([sys.executable, str(HOOK)], input=payload, env={**env, **extra}, **UTF8)
            efeito = json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}
            return "recusa" if r.returncode == 2 else {"ask": "pergunta", "allow": "libera"}.get(efeito.get("permissionDecision"), "passa"), r.stderr + str(efeito.get("permissionDecisionReason", ""))

        def caso(descricao: str, espera: str, ferramenta: str, argumentos: dict, frase: str = "", **extra) -> None:
            nonlocal falhas
            veio, texto = portao(ferramenta, argumentos, **extra)
            ok = veio == espera and frase in texto
            falhas += not ok
            print(f"  [{'ok ' if ok else 'FALHA'}] {veio:8} | {descricao}" + ("" if ok else f"  → esperado {espera}: {texto[:400]}"))

        inventado = {"command": "npm install loja-que-ninguem-fez"}
        caso("instalação sem o conferidor: o portão não muda", "passa", "Bash", inventado)
        shutil.copy2(nucleo / "base_seguranca.py", raiz / ".harness")
        (raiz / ".harness/pacote_novo.py").write_text((nucleo / "pacote_novo.py").read_text(encoding="utf-8") + REGISTRO_DE_MENTIRA, encoding="utf-8")
        editar = lambda arquivo, velho, novo: {"file_path": arquivo, "old_string": velho, "new_string": novo}
        referencia = lambda nome, versao: editar("src/Loja.csproj", "</ItemGroup>", f'<PackageReference Include="{nome}" Version="{versao}" />\n</ItemGroup>')
        for linha in (
                ("build e teste não consultam nada", "passa", "Bash", {"command": "dotnet build && dotnet test"}), ("npm ci usa a trava, não traz nada novo", "passa", "Bash", {"command": "npm ci"}),
                ("npx de ferramenta que o projeto já instalou", "passa", "Bash", {"command": "cd web && npx tsc --noEmit"}), ("pacote conhecido", "passa", "Bash", {"command": "npm install zod"}),
                ("pacote que o repositório já usa", "passa", "Bash", {"command": "npm i rxjs"}), ("nome que não existe", "recusa", "Bash", inventado, "não existe no registro do npm"),
                ("nome que não existe, no PowerShell, pelo caminho do programa", "recusa", "PowerShell", {"command": "C:\\nodejs\\npm.cmd install loja-que-ninguem-fez"}, "não existe"),
                ("dotnet add com nome que não existe", "recusa", "PowerShell", {"command": "dotnet add .\\src\\Loja.csproj package Loja.Que.Ninguem.Fez"}, "não existe no nuget.org"),
                ("o bom não salva o inventado do mesmo comando", "recusa", "Bash", {"command": "npm install zod loja-que-ninguem-fez"}), ("abandonado pelo autor: pessoa decide", "pergunta", "Bash", {"command": "npm i antigo"}, "abandonada"),
                ("registro fora do ar: pessoa decide", "pergunta", "Bash", {"command": "npm i fora-do-ar"}, "não consegui consultar"),
                ("nome dentro de texto que não roda", "passa", "Bash", {"command": "cat <<'EOF'\nnpm install loja-que-ninguem-fez\nEOF"}), ("o mesmo texto entregue ao bash", "recusa", "Bash", {"command": "bash <<'EOF'\nnpm install loja-que-ninguem-fez\nEOF"}),
                ("echo do comando", "passa", "Bash", {"command": "echo 'npm install loja-que-ninguem-fez'"}),
                ("package.json reescrito com nome que não existe", "recusa", "Write", {"file_path": "web/package.json", "content": '{"dependencies": {"rxjs": "~7.8.0", "loja-que-ninguem-fez": "^1.0.0"}}'}),
                ("package.json com pacote conhecido", "libera", "Edit", editar("web/package.json", '"rxjs": "~7.8.0"', '"rxjs": "~7.8.0", "zod": "^4.0.0"')),
                ("package.json: mudar só um script não consulta nada", "libera", "Edit", editar("web/package.json", "{", '{"scripts": {"build": "ng build"}, ')),
                ("csproj com pacote conhecido", "libera", "Edit", referencia("CsvHelper", "33.1.0")), ("csproj com versão que não existe", "recusa", "Edit", referencia("CsvHelper", "33.9.7"), "a versão 33.9.7 não existe"),
                ("arquivo fora da lista do trabalho: recusado antes de consultar", "recusa", "Write", {"file_path": "outro/package.json", "content": "{}"}, "trabalho")):
            caso(*linha)
        caso("desligado na máquina, instala sem consultar", "passa", "Bash", inventado, HARNESS_SEM_REGISTRO="1")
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

        # o Python do Windows lê o pipe na página de código do sistema, e o Claude Code escreve UTF-8: "Í" e aspas curvas têm byte que o cp1252 não conhece
        for hook in sorted(HOOK.parent.glob("*.py")):
            if hook.name == Path(__file__).name:
                continue
            payload = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(raiz / "x.md"), "content": "ÍNDICE Á “x”"}, "prompt": "ÍNDICE", "cwd": str(raiz)}, ensure_ascii=False)
            processo = subprocess.run([sys.executable, str(hook)], input=payload.encode("utf-8"), capture_output=True, env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0", "CLAUDE_PROJECT_DIR": str(raiz)})
            ok = b"Unicode" not in processo.stderr and b"Traceback" not in processo.stderr
            falhas += not ok
            print(f"  [{'ok ' if ok else 'FALHA'}] {hook.name} lê acento com o Python do Windows" + ("" if ok else f"  → {processo.stderr.decode('utf-8', 'replace')[:300]}"))

        # portao quebrado deve negar, nao liberar
        processo = subprocess.run([sys.executable, str(HOOK)], input="{nao e json", **UTF8)
        ok = processo.returncode == 2
        falhas += not ok
        print(f"  [{'ok ' if ok else 'FALHA'}] falha fechada | entrada invalida nega escrita")

        falhas += testar_sessao(raiz)

    falhas += testar_citacao()
    falhas += testar_extras()
    falhas += testar_arvore()
    falhas += testar_requisitos()
    falhas += testar_lembrete()
    falhas += testar_publicacao()
    falhas += testar_pacotes()
    print(f"\nfalhas: {falhas}")
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
