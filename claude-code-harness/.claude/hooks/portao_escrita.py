#!/usr/bin/env python3
"""Portao de escrita do harness, como hook PreToolUse do Claude Code.

Diferenca em relacao a regra estatica do Kiro: aqui o criterio deixa de ser
"alguem clicou em permitir" e passa a ser "existe trabalho aprovado que lista
este arquivo". O hook tambem fecha os canais de escrita pelo shell, inclusive
redirecionamento, que lista de comandos nao alcanca.

Contrato: recebe JSON em stdin, sai com 0 (libera) ou 2 (bloqueia, com o motivo
em stderr, que volta para o agente). Qualquer erro inesperado tambem bloqueia:
portao que falha, falha fechado.

Escrita que o portao julga (arquivo da lista aprovada, conhecimento humano em .harness/) sai
com `permissionDecision: allow` em stdout: o humano ja aprovou a lista, entao nao clica "allow"
a cada arquivo de uma reforma de centenas. A unica escrita que volta a perguntar e a de arquivo
marcado `[confirmar]` na linha da lista — o humano escolhe, na aprovacao, os arquivos sensiveis.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import tempfile
from pathlib import Path

# Windows resolve stdout/stderr pelo locale (cp1252 em pt-BR), e o motivo do
# bloqueio tem acento. Sem isto o texto chega ao agente em bytes que nao sao
# UTF-8 valido — e foi isso que quebrou testar_portao.py com stdout=None.
for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

FERRAMENTAS_DE_ESCRITA = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

# `Bash` e o nome no Claude Code CLI; o app de desktop expoe tambem `PowerShell`
# como ferramenta separada. Julgar so `Bash` deixava o canal de shell inteiro
# passar por fora do portao onde as duas existem.
FERRAMENTAS_DE_SHELL = {"Bash", "PowerShell"}

# Gerados: reconstruidos pelo pipeline. Escrita por agente e sempre erro.
#
# A lista precisa ser COMPLETA, nao apenas suficiente para bloquear. Quem nao
# esta aqui tambem e recusado, mas pela mensagem generica de artefato
# desconhecido — que manda "acrescente-o ao portao antes de escrever". Para um
# gerado, esse conselho abre o caminho de corromper plano e catalogo.
GERADOS = {
    "mapa-semantico.jsonl",
    "mapa-semantico.arquivado.jsonl",
    "catalogo.json",
    "catalogo.md",
    "plano-mapeamento.json",
    "plano-mapeamento.md",
    "campanha-atual.jsonl",
    "deriva.json",
    "deriva.md",
    "arquitetura.md",
    "saude.json",
    "saude.md",
    "saude-historico.json",
    "saude-historico.md",
    "topologia-repos.json",
    "topologia-repos.md",
    "pendentes.md",
    "transversais.md",
    "reclassificacoes.md",
    "eventos-orfaos.md",
    "falha-pipeline.md",
    "decisoes-arquitetura.json",
    # Produzido por extrair.py junto do catalogo; /topo ja o lista como gerado
    # que nao se edita. Estava na lista livre, entao o portao contradizia o
    # contrato e deixava passar.
    "estado-docs.json",
}

# Contrato e codigo do pipeline: o instalador os sobrescreve a cada publicacao,
# entao editar aqui e trabalho perdido. Bloqueia com o motivo certo.
DO_INSTALADOR = {
    "taxonomia-mapeamento.md",
    "modelos-mapeamento.json",
    "dominio-mapeamento.json",
    "referencia-harness.md",
    "exemplos-padrao.md",
    "checklist-sessao.md",
    "telemetria.md",
    "requirements.txt",
}

# Curadoria de fluxo: dado humano/agente, mas só entra validado pelo script, que
# confere que as pontas existem e grava o hash de cada uma. Editar à mão produziria
# ligação sem hash, que nunca viraria suspeita quando o código mudasse.
SO_POR_SCRIPT = {"arestas-curadas.jsonl", "padroes-fluxo.json"}

# Árvore do /reuso-granular: o registro diz em que worktree cada parte escreve, e a entrega
# é o hash do que a parte entregou no --fechamento. Escritos à mão, liberariam escrita
# de outra parte ou esconderiam arquivo de irmã alterado depois da entrega.
POR_SCRIPT_DA_ARVORE = (
    (re.compile(r"^worktrees\.json$"), "`python .harness/worktree.py criar|remover|integrar`"),
    (re.compile(r"^trabalhos/[^/]+\.entrega\.json$"), "`python .harness/validar_entrega.py --fechamento` verde"),
)
RE_VEREDITO_APROVADO = re.compile(r"^\s*veredito:\s*aprovado\s*$", flags=re.MULTILINE)
RE_PAPEL_DA_ARVORE = re.compile(r"^\s*papel:\s*(raiz|parte)\b", flags=re.MULTILINE)

# Conhecimento humano e overlay: escrita livre dentro de .harness/.
#
# Espelha PIPELINE_SEMENTE do instalador (menos mapa-semantico.jsonl, que e
# overlay e so o planner toca). Divergir das duas listas foi o que bloqueava
# panorama.md, que /mapear manda atualizar no Encerramento.
PADROES_LIVRES = (
    re.compile(r"^eventos[-\w.]*\.jsonl$"),
    re.compile(r"^trabalhos/"),
    re.compile(r"^transcricoes/"),
    re.compile(r"^(anotacoes|regras|fluxos-e2e|vocabulario|jira|panorama)\.md$"),
    # Destinos que os comandos mandam escrever: /topo registra erro de extracao
    # em erros-extrator.md e /transcricao-contexto propoe vocabulario-pendente.md.
    re.compile(r"^(erros-extrator|vocabulario-pendente)\.md$"),
    re.compile(r"^telemetria[-\w.]*\.jsonl$"),
    # /avaliar-mapeamento: gabarito humano e envelopes da rodada lado a lado.
    # O prefixo `avaliacao-` e não `eventos-` é de propósito: envelope `eventos-*`
    # pendente trava o replanejamento, e avaliação nunca é aplicada ao mapa.
    re.compile(r"^gabarito-mapeamento\.jsonl$"),
    # validar_entrega.py: comandos fixados pelo humano quando a detecção não basta.
    re.compile(r"^validacao\.json$"),
    re.compile(r"^avaliacao-[\w.-]+\.jsonl$"),
)

# Escrita pelo shell: o portao nao consegue julgar o alvo, entao recusa o canal.
COMANDOS_DE_ESCRITA = re.compile(
    r"""(?ix)
    ^(
      set-content | add-content | clear-content | out-file | tee-object |
      new-item | copy-item | move-item | rename-item |
      cp | mv | tee | truncate | dd | install |
      sed\s+-i | perl\s+-[a-z]*i |
      python3?\s+-c | py\s+-c | node\s+-e | perl\s+-e | ruby\s+-e |
      bash\s+-c | sh\s+-c | zsh\s+-c | cmd\s+/[ck] |
      powershell\s+-(c|command) | pwsh\s+-(c|command) |
      invoke-expression | iex
    )\b
    """
)
REDIRECIONAMENTO = re.compile(r"(?<![0-9<>])>{1,2}(?!&)")
DOTNET_IO = re.compile(r"(?i)\[(system\.)?io\.file\]::")
SEPARADORES = re.compile(r";|&&|\|\||\|")


LITERAL = re.compile(r"'[^']*'|\"[^\"]*\"")
HEREDOC = re.compile(r"<<-?\s*(?P<q>['\"]?)(?P<tag>[A-Za-z_]\w*)(?P=q)")
# Saída descartada não grava arquivo: `>/dev/null`, `2>/dev/null`, `&>/dev/null`, `>NUL`.
SAIDA_DESCARTADA = re.compile(r"(?i)\d*&?>>?\s*(?:/dev/null|nul)\b")
ALVO_DE_REDIRECIONAMENTO = re.compile(r"(?<![0-9<>])>{1,2}\s*([^\s;&|<>]+)")
INTERPRETADORES_DE_SCRIPT = {"python", "python3", "py", "node", "ruby", "perl"}
INTERPRETADORES_DE_SHELL = {"bash", "sh", "zsh"}
# Script lido do stdin (`python - <<EOF`) e comando de escrita de arquivo dentro dele: o corpo é código, não dado.
ESCRITA_EM_SCRIPT = re.compile(
    r"open\([^)]*['\"][wax+]b?['\"]|\.write_text\(|\.write_bytes\(|\.write\(|writeFile|appendFile|createWriteStream|"
    r"shutil\.(?:copy|copy2|copyfile|move|rmtree|copytree)|os\.(?:remove|rename|replace|unlink|rmdir|makedirs|mkdir|"
    r"truncate)|\.unlink\(|\.mkdir\(|\.rename\(|\.touch\(|File\.(?:Write|Append|Delete|Copy|Move)|"
    r"Set-Content|Add-Content|Out-File|Remove-Item|\bFileUtils\b|File\.(?:open|write|delete)")


class Bloqueio(Exception):
    pass


def sem_literais(comando: str) -> str:
    """Esvazia strings entre aspas antes de procurar canal de escrita.

    `>` dentro de argumento citado nao redireciona nada, mas casava o padrao e
    bloqueava trabalho legitimo: gravar decisao de arquitetura com
    `--responder fluxo "Controller > Handler > Repo"` era recusado como
    "escrita pelo shell", e em dominio de arquitetura a seta e a forma natural
    de descrever fluxo. Esvaziar (em vez de remover) preserva as posicoes, entao
    `echo "x" > f` continua com o `>` visivel e segue bloqueado.
    """
    return LITERAL.sub(lambda m: m.group(0)[0] * 2, comando)


def segmentos(comando: str) -> list[str]:
    return [p.strip() for p in SEPARADORES.split(comando) if p.strip()]


def separar_heredocs(comando: str) -> tuple[str, list[tuple[str, str]]]:
    """(comando sem os corpos dos heredocs, [(linha do comando que os abre, corpo)]).

    O corpo de `git commit -F - <<'EOF'` é a mensagem, e o de `cat <<'EOF'` é texto: dado, não comando. Lê-lo como
    shell recusava `<noreply@...>` num trailer ("redirecionamento") e `a > b` num script de análise. O que o portão
    julga é a linha que abre o heredoc; o corpo só é lido de novo quando é código (interpretador)."""
    saida, corpos, pendentes = [], [], []
    for linha in comando.split("\n"):
        if pendentes:
            if linha.strip() == pendentes[0]:
                pendentes.pop(0)
            else:
                corpos[-len(pendentes)] = (corpos[-len(pendentes)][0], corpos[-len(pendentes)][1] + linha + "\n")
            continue
        saida.append(linha)
        for marca in HEREDOC.finditer(linha):
            pendentes.append(marca["tag"])
            corpos.append((linha, ""))
    return "\n".join(saida), corpos


def interpretador_da_linha(linha: str) -> str:
    """Primeiro comando do segmento que abre o heredoc, sem caminho nem extensão (`/usr/bin/python3` → python3)."""
    for segmento in segmentos(sem_literais(linha)):
        if "<<" in segmento:
            for palavra in segmento.split():
                if "=" in palavra and not palavra.startswith("-"):
                    continue
                return re.sub(r"\.exe$", "", Path(palavra).name.lower())
    return ""


def pastas_temporarias(entrada: dict) -> list[Path]:
    """Pasta temporária da SESSÃO (scratchpad): `<tmp>/claude-*/<projeto>/<sessão>/scratchpad` e as que o humano declara
    em HARNESS_PASTA_TEMP. Escrever ali não altera o repositório; o que o repositório sofrer por script lá gravado a
    detecção depois da escrita (PostToolUse) acusa."""
    pastas = [Path(p) for p in os.environ.get("HARNESS_PASTA_TEMP", "").split(os.pathsep) if p]
    sessao = re.sub(r"[^\w-]", "", str(entrada.get("session_id") or ""))
    if sessao:
        for base in {Path(tempfile.gettempdir()), Path("/tmp")}:
            if base.is_dir():
                pastas += [p for p in base.glob(f"claude-*/*/{sessao}/scratchpad") if p.is_dir()]
    return [p.resolve() for p in pastas]


def dentro_de(alvo: Path, pastas: list[Path]) -> bool:
    try:
        resolvido = alvo.resolve()
    except OSError:
        return False
    return any(resolvido == p or p in resolvido.parents for p in pastas)


def resolver_raiz(cwd: Path, alvo: Path | None) -> Path:
    """Raiz do repositorio: a pasta que CONTEM `.harness/`, nao o diretorio da sessao.

    Tomar o cwd como raiz era o defeito que bloqueava tudo quando a sessao estava dentro
    de `.harness/`: ali `raiz/.harness` vira `.harness/.harness`, nenhum caminho casa a
    lista livre, `trabalhos/` deixa de ser encontrado e ate a busca por trabalho aprovado
    olha na pasta errada. O agente recebia "rode /reuso" para um problema de diretorio, e
    concluia que o portao estava quebrado.

    Procura na ordem: CLAUDE_PROJECT_DIR, o cwd, e a pasta do proprio alvo — subindo os
    ancestrais de cada um. Sem achar, devolve o cwd e o portao segue fechando por falta
    de trabalho aprovado, que e o comportamento seguro.
    """
    candidatos = []
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        candidatos.append(Path(env))
    candidatos.append(cwd)
    if alvo is not None:
        candidatos.append(alvo if alvo.is_dir() else alvo.parent)
    for base in candidatos:
        try:
            base = base.resolve()
        except OSError:
            continue
        for p in (base, *base.parents):
            if (p / ".harness").is_dir():
                return p
    return cwd


def relativo_ao_harness(alvo: Path, raiz: Path) -> str | None:
    try:
        relativo = alvo.resolve().relative_to((raiz / ".harness").resolve())
    except (ValueError, OSError):
        return None
    return relativo.as_posix()


_ARVORES: dict[str, object] = {}


def carregar_arvore(raiz: Path):
    """O `arvore_trabalhos.py` do núcleo instalado neste repositório (a leitura única da árvore), ou None sem ele."""
    caminho = raiz / ".harness" / "arvore_trabalhos.py"
    chave = str(caminho)
    if chave not in _ARVORES:
        modulo = None
        if caminho.is_file():
            nome = f"arvore_trabalhos_portao_{len(_ARVORES)}"
            spec = importlib.util.spec_from_file_location(nome, caminho)
            modulo = importlib.util.module_from_spec(spec)
            sys.modules[nome] = modulo
            spec.loader.exec_module(modulo)
        _ARVORES[chave] = modulo
    return _ARVORES[chave]


def trabalhos_aprovados(raiz: Path) -> list[Path]:
    """Trabalhos `aprovado` que autorizam escrita NESTE checkout.

    Árvore do /reuso-granular: o raiz nunca autoriza; a parte autoriza com o raiz `particionado`, só no checkout
    ligado a ela e sem irmã `aprovado` no mesmo checkout; no worktree de uma parte, só ela. Sem o módulo da árvore no
    núcleo instalado, trabalho com `papel:` não autoriza nada (falha fechada)."""
    pasta = raiz / ".harness" / "trabalhos"
    if not pasta.is_dir():
        return []
    arvore = carregar_arvore(raiz)
    todos = arvore.trabalhos(raiz / ".harness") if arvore else {}
    aprovados = []
    for arquivo in pasta.glob("*.md"):
        texto = arquivo.read_text(encoding="utf-8", errors="replace")
        if not RE_VEREDITO_APROVADO.search(texto):
            continue
        if arvore is None:
            if RE_PAPEL_DA_ARVORE.search(texto):
                continue
        elif arquivo.stem in todos and arvore.motivo_sem_autoridade(todos[arquivo.stem], raiz / ".harness", raiz, todos):
            continue
        aprovados.append(arquivo)
    return aprovados


def motivo_da_arvore(alvo: Path, raiz: Path) -> str | None:
    """Por que o trabalho da árvore que lista este arquivo não o libera aqui (estado da parte, raiz, checkout)."""
    arvore = carregar_arvore(raiz)
    if arvore is None:
        return None
    caminho, nome = _caminho_e_nome(alvo, raiz)
    pasta = raiz / ".harness"
    todos = arvore.trabalhos(pasta)
    motivos = []
    for trabalho in todos.values():
        texto = trabalho.texto.replace("\\", "/")
        if not cita(lista_fechada(texto) or texto, caminho, nome):
            continue
        if trabalho.papel == "parte" and trabalho.veredito != "aprovado":
            motivos.append(f"a parte {trabalho.slug} está em `{trabalho.veredito or '?'}` e só escreve em `aprovado`, "
                           "na vez dela")
            continue
        if trabalho.papel not in ("raiz", "parte") and not RE_VEREDITO_APROVADO.search(texto):
            continue
        motivo = arvore.motivo_sem_autoridade(trabalho, pasta, raiz, todos)
        if motivo:
            motivos.append(motivo)
    return "; ".join(motivos) or None


RE_TITULO_ARQUIVOS = re.compile(r"^(?P<recuo>[ \t]*)(?P<marca>#*)[\s>*-]*\**\s*Arquivos\s+autorizados\b", re.IGNORECASE)
RE_TITULO_MD = re.compile(r"^\s*(#+)\s")
RE_ROTULO_BULLET = re.compile(r"^(?P<recuo>[ \t]*)[-*]\s+\*\*")


def secao_arquivos(texto: str) -> str | None:
    """Corpo da secao `Arquivos autorizados`, com subtitulos, grupos e caminhos na linha do titulo.

    Vai do resto da linha do titulo ate o proximo titulo `#` de nivel igual ou maior (titulo em
    `#`) ou ate o proximo `- **Rotulo**` com recuo menor ou igual (titulo em bullet). Parar no
    primeiro subtitulo ou bullet em negrito, como antes, lia vazia a lista "dividida por
    responsabilidade" (`### Producao` / `### Testes`). MESMA FUNCAO em portao_escrita.py e em
    validar_entrega.py: o portao e o validador precisam ler a mesma lista (teste garante).
    """
    linhas = texto.splitlines()
    for i, linha in enumerate(linhas):
        titulo = RE_TITULO_ARQUIVOS.match(linha)
        if titulo:
            break
    else:
        return None
    nivel, recuo = len(titulo["marca"]), len(titulo["recuo"].expandtabs(4))
    corpo = [linha[titulo.end():]]
    for linha in linhas[i + 1:]:
        cabecalho = RE_TITULO_MD.match(linha)
        if cabecalho and (not nivel or len(cabecalho[1]) <= nivel):
            break
        rotulo = RE_ROTULO_BULLET.match(linha)
        if not nivel and rotulo and len(rotulo["recuo"].expandtabs(4)) <= recuo:
            break
        corpo.append(linha)
    return "\n".join(corpo)


def lista_fechada(texto: str) -> str | None:
    """A secao `Arquivos autorizados` do dossie, quando existir.

    O contrato de /reuso exige que o trabalho traga uma LISTA FECHADA de
    arquivos. Casar o nome no documento inteiro nao e lista fechada: um dossie
    que diga "nao altere `appsettings.json`" passava a AUTORIZAR appsettings.json,
    porque o nome aparece ali. Restringir a secao resolve, e o fallback para o
    documento inteiro existe so para nao invalidar trabalho aprovado antes desta
    regra — ali a semantica antiga continua valendo.
    """
    corpo = (secao_arquivos(texto) or "").strip()
    return corpo or None


def cita(texto: str, caminho: str, nome: str) -> bool:
    return bool(
        caminho in texto
        or re.search(rf"(^|[\s`\"'(/]){re.escape(nome)}([\s`\"',)]|$)", texto)
    )


RE_CONFIRMAR = re.compile(r"\[confirmar\]", re.IGNORECASE)


def _caminho_e_nome(alvo: Path, raiz: Path) -> tuple[str, str]:
    try:
        return alvo.resolve().relative_to(raiz.resolve()).as_posix(), alvo.name
    except ValueError:
        return alvo.as_posix(), alvo.name


def autorizado_por_trabalho(alvo: Path, raiz: Path) -> Path | None:
    caminho, nome = _caminho_e_nome(alvo, raiz)
    for trabalho in trabalhos_aprovados(raiz):
        texto = trabalho.read_text(encoding="utf-8", errors="replace").replace("\\", "/")
        escopo = lista_fechada(texto) or texto
        if cita(escopo, caminho, nome):
            return trabalho
    return None


def pede_confirmacao(alvo: Path, raiz: Path, trabalho: Path) -> bool:
    """A linha da lista que cita o arquivo traz `[confirmar]`: o humano quer ver esta escrita."""
    caminho, nome = _caminho_e_nome(alvo, raiz)
    texto = trabalho.read_text(encoding="utf-8", errors="replace").replace("\\", "/")
    escopo = lista_fechada(texto) or texto
    return any(RE_CONFIRMAR.search(linha) for linha in escopo.splitlines() if cita(linha, caminho, nome))


def outro_repositorio(alvo: Path, raiz: Path) -> Path | None:
    """A raiz de OUTRO repositório com harness que contém o alvo (nunca a própria)."""
    try:
        base = alvo.resolve()
    except OSError:
        return None
    for p in (base, *base.parents):
        if (p / ".harness").is_dir():
            return None if p == raiz.resolve() else p
    return None


def raizes_adicionais() -> list[Path]:
    """Raízes que o HUMANO declarou em HARNESS_RAIZES_ADICIONAIS (variável de ambiente dele, não arquivo do repositório:
    o agente escreve em validacao.json, e uma raiz que ele mesmo pudesse acrescentar não seria portão)."""
    return [Path(p).resolve() for p in os.environ.get("HARNESS_RAIZES_ADICIONAIS", "").split(os.pathsep) if p]


def julgar_escrita(alvo: Path, raiz: Path, temporarias: list[Path] | None = None) -> tuple[str, str]:
    """(decisao, motivo) da escrita liberada: `allow`, ou `ask` para arquivo `[confirmar]`. Recusa levanta Bloqueio."""
    if temporarias and dentro_de(alvo, temporarias):
        return "allow", "portao do harness: pasta temporaria da sessao (fora do repositorio, nao o altera)"
    # `.harness/` antes de "outro repositorio": no worktree de uma parte, `.harness` e uma juncao para o
    # do checkout principal, e o alvo resolvido cairia la, como se fosse outro repositorio.
    dentro = relativo_ao_harness(alvo, raiz)
    outra = outro_repositorio(alvo, raiz) if dentro is None else None
    if outra is not None:
        if outra in raizes_adicionais():
            return julgar_escrita(alvo, outra, temporarias)
        raise Bloqueio(
            f"{alvo} pertence a OUTRO repositorio com harness ({outra}); o portao desta sessao so libera a raiz dela ({raiz}). "
            f"Abra uma sessao do Claude Code em {outra} e faca la o /reuso ou a escrita (o portao dela le a lista dela), "
            "ou o humano declara essa pasta em HARNESS_RAIZES_ADICIONAIS (variavel de ambiente de quem abriu a sessao)."
        )
    if dentro is not None:
        for padrao, script in POR_SCRIPT_DA_ARVORE:
            if padrao.search(dentro):
                raise Bloqueio(f".harness/{dentro} so muda por {script}: e a arvore do /reuso-granular, e escrito a "
                               "mao liberaria escrita de outra parte.")
        nome = Path(dentro).name
        if nome in GERADOS:
            raise Bloqueio(
                f"{dentro} e GERADO pelo pipeline. Rode o script que o produz; "
                "evento de overlay entra pelo planner, nunca por escrita direta."
            )
        if nome in SO_POR_SCRIPT:
            raise Bloqueio(
                f"{dentro} só muda pelo script que valida e guarda o hash das pontas: "
                "`python .harness/curar_fluxo.py` (ou harness_curar_aresta / harness_aprovar_padrao)."
            )
        if nome in DO_INSTALADOR or nome.endswith(".py"):
            raise Bloqueio(
                f"{dentro} vem do instalador e e sobrescrito na proxima publicacao. "
                "Defeito do harness nao se conserta de dentro deste repositorio: nao procure o "
                "harness-core nem grave correcao fora daqui. Registre no trabalho a saida e a "
                "evidencia como `decisao: aberta` e pare; o conserto e no repositorio do harness, "
                "seguido de reinstalacao."
            )
        if any(padrao.search(dentro) for padrao in PADROES_LIVRES):
            return "allow", f"portao do harness: .harness/{dentro} e conhecimento humano"
        raise Bloqueio(
            f".harness/{dentro} nao e conhecimento humano conhecido pelo portao. "
            "Se for GERADO ou do pipeline, nao escreva: rode o script que o produz. "
            "So acrescente ao portao se for um artefato humano novo, e declare por que."
        )
    trabalho = autorizado_por_trabalho(alvo, raiz)
    if trabalho is None:
        try:
            alvo.resolve().relative_to(raiz.resolve())
            onde = str(alvo)
        except (ValueError, OSError):
            # Inclusive pasta temporaria: script gravado fora do repo e executado depois
            # alteraria o repo sem passar por este portao.
            onde = (f"{alvo} (fora do repositorio: o portao nao libera escrita fora dele, "
                    "nem em pasta temporaria)")
        da_arvore = motivo_da_arvore(alvo, raiz)
        raise Bloqueio(
            f"escrita em {onde} sem trabalho aprovado que autorize este arquivo. "
            f"Raiz do repositorio: {raiz}. "
            + (f"Arvore do /reuso-granular: {da_arvore}. " if da_arvore else "")
            + "Rode /reuso ate `veredito: aprovado` com a lista fechada de arquivos e depois /implementar."
        )
    if pede_confirmacao(alvo, raiz, trabalho):
        return "ask", (f"portao do harness: {alvo.name} esta marcado [confirmar] em trabalhos/{trabalho.name}; "
                       "o humano revisa esta escrita")
    return "allow", f"portao do harness: autorizado por trabalhos/{trabalho.name}"


def julgar_shell(comando: str, temporarias: list[Path] | None = None) -> None:
    sem_corpos, corpos = separar_heredocs(comando)
    for segmento in segmentos(SAIDA_DESCARTADA.sub(" ", sem_literais(sem_corpos))):
        alvos = ALVO_DE_REDIRECIONAMENTO.findall(segmento)
        so_temporarios = bool(alvos) and bool(temporarias) and all(
            Path(a).is_absolute() and dentro_de(Path(a), temporarias) for a in alvos)
        if DOTNET_IO.search(segmento) or (REDIRECIONAMENTO.search(segmento) and not so_temporarios):
            raise Bloqueio(
                "escrita em arquivo pelo shell (redirecionamento ou IO.File). "
                "Use Write/Edit: so eles passam pelo portao. Redirecionar para /dev/null, para a pasta temporaria da "
                "sessao (caminho absoluto) ou para heredoc sem alvo de arquivo e liberado."
            )
        if COMANDOS_DE_ESCRITA.match(segmento):
            raise Bloqueio(
                f"comando de escrita pelo shell bloqueado: {segmento.split()[0]}. Use Write/Edit."
            )
    for linha, corpo in corpos:
        interprete = interpretador_da_linha(linha)
        if interprete in INTERPRETADORES_DE_SHELL:
            julgar_shell(corpo, temporarias)
        elif interprete in INTERPRETADORES_DE_SCRIPT and (achado := ESCRITA_EM_SCRIPT.search(corpo)):
            raise Bloqueio(
                f"o script lido do stdin ({interprete}) grava ou apaga arquivo (`{achado.group(0)}`): o portao nao "
                "julga o alvo. Leia e analise por heredoc a vontade; para escrever, use Write/Edit."
            )


def main() -> int:
    try:
        entrada = json.load(sys.stdin)
        ferramenta = entrada.get("tool_name", "")
        argumentos = entrada.get("tool_input") or {}
        cwd = Path(entrada.get("cwd") or ".")
        if ferramenta in FERRAMENTAS_DE_ESCRITA:
            caminho = argumentos.get("file_path") or argumentos.get("notebook_path")
            if not caminho:
                raise Bloqueio(f"{ferramenta} sem file_path: portao nao consegue julgar o alvo.")
            alvo = Path(caminho)
            alvo = alvo if alvo.is_absolute() else cwd / alvo
            decisao, motivo = julgar_escrita(alvo, resolver_raiz(cwd, alvo), pastas_temporarias(entrada))
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decisao,
                                                     "permissionDecisionReason": motivo}}, ensure_ascii=False))
        elif ferramenta in FERRAMENTAS_DE_SHELL:
            julgar_shell(argumentos.get("command", ""), pastas_temporarias(entrada))
        return 0
    except Bloqueio as erro:
        print(f"portao do harness: {erro}", file=sys.stderr)
        return 2
    except Exception as erro:  # falha fechada: portao quebrado nao libera escrita
        print(f"portao do harness falhou ({erro.__class__.__name__}: {erro}); escrita negada", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
