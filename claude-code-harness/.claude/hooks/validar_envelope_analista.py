#!/usr/bin/env python3
"""Envelope validado antes de o analista de /mapear devolver (hook SubagentStop).

O contrato manda o analista chamar `harness_validar_envelope` até `0 erro(s)` antes de
encerrar. Instrução em prosa depende do modelo lembrar; quando ele esquecia, o orquestrador
recebia saída 3 no `--aplicar-eventos` e tinha de devolver as linhas retidas a outro despacho.
Aqui a validação é mecanismo: o hook acha, no transcript do PRÓPRIO subagente
(`agent_transcript_path`), os envelopes que ele gravou, roda a mesma validação do planner
(`--validar-eventos`) e, havendo erro de linha, impede o encerramento: a lista de erros volta
ao mesmo subagente como próxima instrução, e ele corrige com o contexto que já tem.

Só erro de linha que o texto corrige bloqueia. Hash não atual e símbolo ou unidade fora da
campanha não se corrigem no texto (o contrato manda devolver `replanejar`), e erro operacional do
planner (geração ou campanha divergente, `.harness` ilegível) também não é do analista: os dois
liberam, e o orquestrador trata. Cada subagente é bloqueado no máximo `MAX_BLOQUEIOS` vezes, para
nunca prender um analista em laço.

Contrato do Claude Code: JSON em stdin; saída 0 libera, 2 bloqueia com o motivo em stderr,
que volta ao subagente. Falha aberta: erro deste hook não prende ninguém, porque o portão de
verdade continua sendo o `--aplicar-eventos` do orquestrador.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

for _fluxo in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

MAX_BLOQUEIOS = 2
MAX_RELATORIO = 6000
RE_ENVELOPE = re.compile(r"(^|[\\/])eventos-[^\\/]*\.jsonl$")
FERRAMENTAS_DE_ARQUIVO = {"Write", "Edit", "MultiEdit"}
# Erros que reescrever a linha não resolve: o catálogo mudou ou o símbolo não é desta campanha.
NAO_SE_CORRIGEM_NO_TEXTO = ("símbolo/hash não é atual", "símbolo fora da campanha", "não pertence à campanha")


def raiz_do_harness(cwd: Path) -> Path | None:
    for base in (Path(os.environ["CLAUDE_PROJECT_DIR"]) if os.environ.get("CLAUDE_PROJECT_DIR") else None, cwd):
        if base is None:
            continue
        for p in (base.resolve(), *base.resolve().parents):
            if (p / ".harness" / "planejar_mapeamento.py").is_file():
                return p
    return None


def chamadas(no):
    """Todo bloco `tool_use` do transcript, em qualquer profundidade do JSON."""
    if isinstance(no, dict):
        if no.get("type") == "tool_use":
            yield no
        for valor in no.values():
            yield from chamadas(valor)
    elif isinstance(no, list):
        for valor in no:
            yield from chamadas(valor)


def envelopes_gravados(transcript: Path, raiz: Path) -> list[Path]:
    """Envelopes que ESTE subagente gravou: pela ferramenta MCP ou, no recuo, por Write/Edit."""
    pasta = (raiz / ".harness").resolve()
    vistos: list[Path] = []
    for linha in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            registro = json.loads(linha)
        except json.JSONDecodeError:
            continue
        for uso in chamadas(registro):
            nome, entrada = uso.get("name") or "", uso.get("input") or {}
            if nome.endswith("harness_gravar_eventos"):
                alvo = entrada.get("envelope")
            elif nome in FERRAMENTAS_DE_ARQUIVO:
                alvo = entrada.get("file_path")
            else:
                continue
            if not alvo or not RE_ENVELOPE.search(str(alvo)):
                continue
            caminho = Path(alvo).expanduser()
            caminho = (caminho if caminho.is_absolute() else raiz / caminho).resolve()
            if caminho.parent == pasta and caminho not in vistos:
                vistos.append(caminho)
    return vistos


def erros_de_linha(raiz: Path, envelope: Path) -> tuple[list[str], list[str]]:
    """Erros do envelope separados em (corrigíveis pelo analista, que pedem `replanejar`).

    Vazio nos dois quando está limpo ou quando o planner falhou por motivo operacional."""
    if not envelope.is_file() or not envelope.read_text(encoding="utf-8-sig", errors="replace").strip():
        return [], []
    r = subprocess.run([sys.executable, str(raiz / ".harness" / "planejar_mapeamento.py"), "--validar-eventos",
                        str(envelope)], cwd=raiz, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=110, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    # Relatório com "erros (N)" é defeito de linha; sem relatório é falha operacional do planner.
    if r.returncode != 2 or not r.stdout.lstrip().startswith("validação:"):
        return [], []
    corrigiveis, replanejar, na_lista = [], [], False
    for linha in r.stdout.splitlines():
        if linha.startswith("erros ("):
            na_lista = True
        elif na_lista and linha.startswith("  - "):
            (replanejar if any(m in linha for m in NAO_SE_CORRIGEM_NO_TEXTO) else corrigiveis).append(linha)
        elif na_lista:
            break
    return corrigiveis, replanejar


def contar_bloqueio(agente: str) -> int:
    """Quantas vezes este subagente já foi segurado; o arquivo some com a pasta temporária."""
    arquivo = Path(tempfile.gettempdir()) / "harness-hooks" / ("analista-" + re.sub(r"[^\w.-]", "_", agente) + ".json")
    try:
        atual = json.loads(arquivo.read_text(encoding="utf-8")).get("bloqueios", 0)
    except (OSError, json.JSONDecodeError):
        atual = 0
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(json.dumps({"bloqueios": atual + 1}), encoding="utf-8")
    return atual + 1


def main() -> int:
    entrada = json.load(sys.stdin)
    raiz = raiz_do_harness(Path(entrada.get("cwd") or "."))
    transcript = Path(entrada.get("agent_transcript_path") or "").expanduser()
    if raiz is None or not transcript.is_file():
        return 0
    relatorios = []
    for envelope in envelopes_gravados(transcript, raiz):
        corrigiveis, replanejar = erros_de_linha(raiz, envelope)
        if corrigiveis:
            partes = [f"### {envelope.name}", f"corrija ({len(corrigiveis)}):", *corrigiveis]
            if replanejar:
                partes += [f"não se corrigem no texto — devolva `replanejar` com estes ({len(replanejar)}):",
                           *replanejar]
            relatorios.append("\n".join(partes))
    if not relatorios:
        return 0
    if contar_bloqueio(entrada.get("agent_id") or "sem-id") > MAX_BLOQUEIOS:
        return 0  # já foi devolvido o bastante: o orquestrador recebe a saída 3 e decide
    texto = "\n\n".join(relatorios)
    if len(texto) > MAX_RELATORIO:
        texto = texto[:MAX_RELATORIO] + "\n… (cortado; rode harness_validar_envelope para a lista inteira)"
    # harness_gravar_eventos recusa símbolo que já está no envelope: a linha errada se corrige no lugar.
    print("Ainda não devolva: o envelope tem erro que só você, que leu o código, corrige. Corrija cada linha "
          "apontada em \"corrija\" com Edit no próprio envelope — só a linha, sem reenviar por "
          "harness_gravar_eventos, que recusa símbolo já gravado —, rode harness_validar_envelope até sobrarem só "
          f"os erros de `replanejar` (ou nenhum) e então encerre.\n\n{texto}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as erro:  # falha aberta: o --aplicar-eventos do orquestrador segue sendo o portão
        print(f"validação do envelope pelo hook falhou ({erro.__class__.__name__}: {erro}); encerramento liberado",
              file=sys.stderr)
        raise SystemExit(0)
