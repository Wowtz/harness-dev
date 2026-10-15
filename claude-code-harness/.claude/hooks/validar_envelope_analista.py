#!/usr/bin/env python3
"""Envelope validado antes de o analista de /mapear devolver (hook SubagentStop).

O contrato manda o analista chamar `harness_validar_envelope` até `0 erro(s)` antes de
encerrar. Instrução em prosa depende do modelo lembrar; quando ele esquecia, o orquestrador
recebia saída 3 no `--aplicar-eventos` e tinha de devolver as linhas retidas a outro despacho.
Aqui a validação é mecanismo: o hook acha, no transcript do PRÓPRIO subagente
(`agent_transcript_path`), os envelopes que ele gravou, roda a mesma validação do planner
(`--validar-eventos`) e, havendo erro de linha, impede o encerramento: a lista de erros volta
ao mesmo subagente como próxima instrução, e ele corrige com o contexto que já tem.

Só erro de linha bloqueia. Erro operacional do planner (geração ou campanha divergente,
`.harness` ilegível) não é corrigível pelo analista: libera, e o orquestrador trata. Cada
subagente é bloqueado no máximo `MAX_BLOQUEIOS` vezes, para nunca prender um analista em laço.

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

for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

MAX_BLOQUEIOS = 2
MAX_RELATORIO = 6000
RE_ENVELOPE = re.compile(r"(^|[\\/])eventos-[^\\/]*\.jsonl$")
FERRAMENTAS_DE_ARQUIVO = {"Write", "Edit", "MultiEdit"}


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


def erros_de_linha(raiz: Path, envelope: Path) -> str | None:
    """Relatório da validação quando há erro que o analista corrige; None quando está limpo ou não é dele."""
    if not envelope.is_file() or not envelope.read_text(encoding="utf-8-sig", errors="replace").strip():
        return None
    r = subprocess.run([sys.executable, str(raiz / ".harness" / "planejar_mapeamento.py"), "--validar-eventos",
                        str(envelope)], cwd=raiz, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=110, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    # Relatório com "erros (N)" é defeito de linha; sem relatório é falha operacional do planner.
    if r.returncode == 2 and r.stdout.lstrip().startswith("validação:"):
        return r.stdout.strip()
    return None


def contar_bloqueio(agente: str) -> int:
    """Quantas vezes este subagente já foi segurado; o arquivo some com a pasta temporária."""
    arquivo = Path(tempfile.gettempdir()) / "harness-hooks" / f"analista-{re.sub(r'[^\w.-]', '_', agente)}.json"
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
        relatorio = erros_de_linha(raiz, envelope)
        if relatorio:
            relatorios.append(f"### {envelope.name}\n{relatorio}")
    if not relatorios:
        return 0
    if contar_bloqueio(entrada.get("agent_id") or "sem-id") > MAX_BLOQUEIOS:
        return 0  # já foi devolvido o bastante: o orquestrador recebe a saída 3 e decide
    texto = "\n\n".join(relatorios)
    if len(texto) > MAX_RELATORIO:
        texto = texto[:MAX_RELATORIO] + "\n… (cortado; rode harness_validar_envelope para a lista inteira)"
    print("Ainda não devolva: o envelope tem erro que só você, que leu o código, corrige. Corrija TODAS as "
          "linhas abaixo (reenvie só as corrigidas por harness_gravar_eventos), rode harness_validar_envelope "
          f"até `0 erro(s)` e só então encerre.\n\n{texto}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as erro:  # falha aberta: o --aplicar-eventos do orquestrador segue sendo o portão
        print(f"validação do envelope pelo hook falhou ({erro.__class__.__name__}: {erro}); encerramento liberado",
              file=sys.stderr)
        raise SystemExit(0)
