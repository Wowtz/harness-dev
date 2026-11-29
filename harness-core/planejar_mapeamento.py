#!/usr/bin/env python3
"""Planeja a leitura semântica do catálogo técnico por capacidade de modelo.

O programa é determinístico fora do campo ``quando``. Ele não modifica o
catálogo nem documentos humanos: lê sinais técnicos e um overlay append-only e
publica plano, relatório de reclassificações e telemetria operacional.

Uso:
  python .harness/planejar_mapeamento.py
  python .harness/planejar_mapeamento.py --raiz C:\\repo
  python .harness/planejar_mapeamento.py --raiz C:\\repo --sem-telemetria
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = 2
TAXONOMIA_PADRAO = "mapeamento-semantico-v2"
CLASSES = (
    "regra", "orquestracao", "integracao", "transformacao", "estado",
    "estrutura", "auxiliar", "ruido", "desconhecido",
)
TIERS = ("forte", "medio", "economico", "deterministico")
NIVEIS = ("alto", "medio", "baixo")
CONFIANCAS = ("deterministico", "lido", "humano")
CAMPOS_EVENTO_OBRIGATORIOS = frozenset({
    "tipo", "simbolo", "hash", "taxonomia", "classe", "risco",
    "ambiguidade", "impacto", "confianca", "origem", "tier",
    "evidencias", "resumo", "revisado",
})
CAMPOS_EVENTO_OPCIONAIS = frozenset({
    "quando", "modelo", "agente", "campanha_id", "geracao_catalogo",
    "unidade_id", "escalonado_por_modelo", "motivo_escalonamento",
})
# Campos de domínio fechado → (grupo de sinônimos em dominio-mapeamento.json,
# valores canônicos). Só estes são normalizados: texto livre nunca é reescrito.
CAMPOS_DOMINIO_FECHADO = {
    "classe": ("classe", CLASSES), "tier": ("tier", TIERS),
    "risco": ("niveis", NIVEIS), "ambiguidade": ("niveis", NIVEIS),
    "impacto": ("niveis", NIVEIS), "confianca": ("confianca", CONFIANCAS),
}
# Cabeçalho do envelope: além das três chaves de provenance, pode trazer quem
# emitiu. O planner herda daqui os campos constantes de cada evento, para que o
# modelo não precise redigitar 144 vezes o que não é julgamento dele.
CABECALHO_ENVELOPE_OBRIGATORIO = frozenset({"schema_version", "geracao_catalogo", "campanha_id"})
CABECALHO_ENVELOPE_OPCIONAL = frozenset({"agente", "modelo"})
NOME_DOMINIO = "dominio-mapeamento.json"
# Saída de --aplicar-eventos quando parte das unidades entrou e parte voltou
# ao envelope para correção. 2 continua sendo "nada aplicado".
CODIGO_SAIDA_PARCIAL = 3
TIPOS_ESTRUTURA = {
    "contrato", "interface", "record", "struct", "enum", "type", "schema",
}
TIPOS_INTEGRACAO = {
    "endpoint", "chamada-http", "mensageria", "repositorio", "consumer",
}
TIPOS_ORQUESTRACAO = {
    "controller", "component", "entrypoint", "module", "directive", "handler",
}
TIPOS_CONTAINER = {
    "classe", "record", "interface", "struct", "enum", "type", "controller",
    "handler", "mensageria", "repositorio", "servico", "contrato", "component",
    "module", "modulo", "directive", "schema",
}
TIPOS_CONTAINER_COM_AGREGADO = {
    "classe", "record", "interface", "struct", "enum", "type", "controller",
    "handler", "mensageria", "repositorio", "servico", "contrato", "component",
    "module", "directive",
}
TIPOS_MEMBRO_DECLARATIVO = {
    "campo", "propriedade", "evento", "assinatura", "interface", "record", "struct",
    "enum", "type", "contrato", "schema",
}
TIPOS_CS_ASSINADOS = {"metodo", "endpoint", "construtor", "indexer"}
LINGUAGENS_ECMA = {"ts", "tsx", "js", "jsx", "mjs", "cjs"}
CHAVES_SINAIS = {
    "condicionais", "loops", "excecoes", "calculos", "literais", "chamadas",
    "side_effects",
}
METRICAS_AST_SOMAVEIS = (
    "condicionais", "loops", "excecoes", "throws", "calculos", "operadores",
    "operadores_booleanos", "literais", "chamadas", "awaits", "yields",
    "retornos", "atribuicoes", "complexidade_ciclomatica", "tem_corpo",
    "declarativo",
)
CHAVES_METRICAS_AST = set(METRICAS_AST_SOMAVEIS) | {
    "profundidade_controle", "origem", "side_effects",
}
ORIGENS_METRICAS_AST = {"ast", "regex", "mista"}
CHAVES_PARSE_HEALTH = {"origem", "ok", "has_error", "errors", "missing"}
ORDEM_CAPACIDADE_TIER = {
    "deterministico": 0, "economico": 1, "medio": 2, "forte": 3,
}
CAMPOS_GERACAO = {"id", "origem", "head", "dirty", "catalogo_hash"}
MARCADORES_INCERTOS = re.compile(
    r"\[(?:inferido)\]|\b(?:STALE|REMOVIDO|suspeit[oa]|otimista|fora-do-mapa)\b",
    re.IGNORECASE,
)


class ErroPlanejamento(ValueError):
    """Entrada incompatível com o contrato do planejador."""


def agora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_PROGRESSO_INICIO: float | None = None
_PROGRESSO_ULTIMO = 0.0
_PROGRESSO_INTERVALO_SEGUNDOS = 5.0


def _registrar_progresso(
    etapa: str, atual: int | None = None, total: int | None = None,
    detalhe: str | None = None, *, forcar: bool = False,
) -> None:
    """Emite heartbeat limitado no stderr sem alterar os artefatos gerados."""
    import time

    global _PROGRESSO_INICIO, _PROGRESSO_ULTIMO
    instante = time.monotonic()
    if _PROGRESSO_INICIO is None:
        _PROGRESSO_INICIO = instante
    if not forcar and instante - _PROGRESSO_ULTIMO < _PROGRESSO_INTERVALO_SEGUNDOS:
        return
    _PROGRESSO_ULTIMO = instante
    decorrido = max(0, int(instante - _PROGRESSO_INICIO))
    horas, resto = divmod(decorrido, 3600)
    minutos, segundos = divmod(resto, 60)
    partes = [f"[planner +{horas:02d}:{minutos:02d}:{segundos:02d}] {etapa}"]
    if atual is not None and total is not None:
        percentual = 100.0 if total == 0 else min(100.0, max(0.0, atual * 100.0 / total))
        partes.append(f"{atual}/{total} ({percentual:.1f}%)")
    if detalhe:
        partes.append(detalhe)
    print(" | ".join(partes), file=sys.stderr, flush=True)


def ler_json(caminho: Path, obrigatorio: bool = True) -> Any:
    if not caminho.exists():
        if obrigatorio:
            raise ErroPlanejamento(f"arquivo obrigatório ausente: {caminho}")
        return None
    try:
        return json.loads(caminho.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ErroPlanejamento(f"JSON inválido em {caminho}: {exc}") from exc


def ler_texto(caminho: Path) -> str:
    try:
        return caminho.read_text(encoding="utf-8-sig") if caminho.exists() else ""
    except OSError as exc:
        raise ErroPlanejamento(f"não foi possível ler {caminho}: {exc}") from exc


class BloqueioExclusivoPlanejamento:
    """Compartilha o lock transacional do overlay com o extrator."""

    def __init__(self, pasta: Path):
        self.caminho = pasta / "mapa-semantico.jsonl.lock"
        self._criado = False
        self._identidade: tuple[int, int] | None = None

    def _remover_se_criador(self) -> None:
        """Nunca remove um lock que tenha sido substituído após sua criação."""
        try:
            if not self._criado or self._identidade is None:
                return
            try:
                atual = os.stat(self.caminho, follow_symlinks=False)
            except FileNotFoundError:
                return
            if (atual.st_dev, atual.st_ino) == self._identidade:
                self.caminho.unlink()
        finally:
            self._criado = False
            self._identidade = None

    def __enter__(self):
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        try:
            descritor = os.open(
                self.caminho, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600,
            )
        except FileExistsError as exc:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from lock_transacional import liberar_se_orfao
            removido, motivo = liberar_se_orfao(self.caminho)
            if not removido:
                raise ErroPlanejamento(
                    "planejamento abortado sem escrever: lock transacional ativo em "
                    f"{self.caminho}: {motivo}"
                ) from exc
            print(f"aviso: {motivo}", file=sys.stderr)
            return self.__enter__()
        except OSError as exc:
            raise ErroPlanejamento(
                f"não foi possível criar lock exclusivo {self.caminho}: {exc}"
            ) from exc
        criado = os.fstat(descritor)
        self._criado = True
        self._identidade = (criado.st_dev, criado.st_ino)
        try:
            os.write(
                descritor,
                f"pid={os.getpid()} quando={agora()}\n".encode("utf-8"),
            )
            os.fsync(descritor)
        except Exception:
            self._remover_se_criador()
            raise
        finally:
            os.close(descritor)
        return self

    def __exit__(self, _tipo, _valor, _traceback):
        self._remover_se_criador()
        return False


def _ordem_publicacao(caminho: Path) -> tuple[int, str]:
    """Telemetria é sempre o último destino publicado no lote."""
    return (int(caminho.name == "telemetria-mapeamento.jsonl"), str(caminho))


def validar_plano_publicacao(conteudos: dict[Path, str]) -> None:
    for caminho, conteudo in conteudos.items():
        if not isinstance(conteudo, str):
            raise ErroPlanejamento(f"conteúdo não textual para {caminho}")
        try:
            if caminho.name.endswith(".json"):
                json.loads(conteudo)
            elif caminho.name.endswith(".jsonl"):
                for numero, linha in enumerate(conteudo.splitlines(), 1):
                    if linha.strip():
                        json.loads(linha)
        except json.JSONDecodeError as exc:
            raise ErroPlanejamento(
                f"{caminho.name} inválido antes da publicação: {exc}"
            ) from exc


def publicar_lote_atomico(conteudos: dict[Path, str]) -> None:
    """Prepara o lote e restaura todos os destinos se qualquer replace falhar."""
    temporarios: dict[Path, Path] = {}
    anteriores: dict[Path, bytes | None] = {}
    publicados: list[Path] = []
    try:
        for caminho, conteudo in sorted(conteudos.items(), key=lambda item: _ordem_publicacao(item[0])):
            caminho.parent.mkdir(parents=True, exist_ok=True)
            anteriores[caminho] = caminho.read_bytes() if caminho.exists() else None
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="", delete=False,
                dir=caminho.parent, prefix=f".{caminho.name}.", suffix=".tmp",
            ) as arquivo:
                arquivo.write(conteudo)
                arquivo.flush()
                os.fsync(arquivo.fileno())
                temporarios[caminho] = Path(arquivo.name)
        for caminho in sorted(temporarios, key=_ordem_publicacao):
            os.replace(temporarios[caminho], caminho)
            publicados.append(caminho)
        temporarios.clear()
    except Exception as exc:
        erro_rollback: Exception | None = None
        for caminho in reversed(publicados):
            try:
                anterior = anteriores[caminho]
                if anterior is None:
                    caminho.unlink(missing_ok=True)
                else:
                    with tempfile.NamedTemporaryFile(
                        mode="wb", delete=False, dir=caminho.parent,
                        prefix=f".{caminho.name}.", suffix=".rollback",
                    ) as arquivo:
                        arquivo.write(anterior)
                        arquivo.flush()
                        os.fsync(arquivo.fileno())
                        restauracao = Path(arquivo.name)
                    os.replace(restauracao, caminho)
            except Exception as rollback_exc:  # pragma: no cover - falha operacional extrema
                erro_rollback = rollback_exc
                break
        if erro_rollback is not None:
            raise ErroPlanejamento(
                f"falha ao publicar lote ({exc}) e ao restaurar rollback ({erro_rollback})"
            ) from erro_rollback
        raise ErroPlanejamento(f"falha ao publicar lote; saídas restauradas: {exc}") from exc
    finally:
        for temporario in temporarios.values():
            temporario.unlink(missing_ok=True)


def acrescentar_linha_jsonl(conteudo: str, evento: dict[str, Any]) -> str:
    if conteudo and not conteudo.endswith("\n"):
        conteudo += "\n"
    linha = json.dumps(evento, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return conteudo + linha + "\n"


def _executar_git(raiz: Path, *args: str, timeout: int = 120) -> tuple[int | None, str]:
    import subprocess

    try:
        processo = subprocess.run(
            ["git", *args], cwd=raiz, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
        return processo.returncode, processo.stdout
    except Exception:
        return None, ""


def hash_catalogo_canonico(catalogo: dict[str, Any]) -> str:
    canonico = {
        chave: valor for chave, valor in catalogo.items()
        if chave not in {"quando", "raiz", "geracao"}
    }
    serializado = json.dumps(
        canonico, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(serializado.encode("utf-8")).hexdigest()


def construir_geracao(catalogo: dict[str, Any], raiz: Path) -> dict[str, Any]:
    catalogo_hash = hash_catalogo_canonico(catalogo)
    codigo_repo, dentro_repo = _executar_git(
        raiz, "rev-parse", "--is-inside-work-tree",
    )
    git_disponivel = codigo_repo == 0 and dentro_repo.strip().lower() == "true"
    head: str | None = None
    dirty: bool | None = None
    if git_disponivel:
        codigo_head, head_stdout = _executar_git(raiz, "rev-parse", "HEAD")
        if codigo_head == 0 and head_stdout.strip():
            head = head_stdout.strip()
        codigo_status, status_stdout = _executar_git(
            raiz, "status", "--porcelain=v1", "--untracked-files=all", "--", ".",
            ":(exclude).harness/**", ":(exclude).harness-staging-*/**",
            ":(exclude).harness-retiring-*/**",
        )
        dirty = bool(status_stdout) if codigo_status == 0 else None
    return {
        "id": f"sha256:{catalogo_hash}",
        "origem": "git" if git_disponivel else "catalogo",
        "head": head,
        "dirty": dirty,
        "catalogo_hash": catalogo_hash,
    }


def validar_metadados_geracao(geracao: Any, contexto: str) -> dict[str, Any]:
    if not isinstance(geracao, dict) or set(geracao) != CAMPOS_GERACAO:
        recebidas = sorted(geracao) if isinstance(geracao, dict) else type(geracao).__name__
        raise ErroPlanejamento(
            f"{contexto}: geracao deve conter exatamente {sorted(CAMPOS_GERACAO)}; "
            f"recebido {recebidas}"
        )
    catalogo_hash = geracao.get("catalogo_hash")
    if not isinstance(catalogo_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", catalogo_hash):
        raise ErroPlanejamento(
            f"{contexto}: geracao.catalogo_hash deve ser SHA-256 hexadecimal"
        )
    esperado_id = f"sha256:{catalogo_hash}"
    if geracao.get("id") != esperado_id:
        raise ErroPlanejamento(
            f"{contexto}: geracao.id incoerente; esperado {esperado_id!r}"
        )
    origem = geracao.get("origem")
    if origem not in {"git", "catalogo"}:
        raise ErroPlanejamento(f"{contexto}: geracao.origem deve ser git ou catalogo")
    head, dirty = geracao.get("head"), geracao.get("dirty")
    if origem == "git":
        if not isinstance(head, str) or not head.strip():
            raise ErroPlanejamento(
                f"{contexto}: geracao.head é obrigatório quando Git está disponível"
            )
        if not isinstance(dirty, bool):
            raise ErroPlanejamento(
                f"{contexto}: geracao.dirty deve ser booleano quando Git está disponível"
            )
    elif head is not None or dirty is not None:
        raise ErroPlanejamento(
            f"{contexto}: geracao.head e geracao.dirty devem ser null em origem catalogo"
        )
    return copy.deepcopy(geracao)


def validar_geracao_atual(
    catalogo_bruto: dict[str, Any], raiz: Path, contexto: str,
) -> dict[str, Any]:
    geracao = validar_metadados_geracao(catalogo_bruto.get("geracao"), contexto)
    esperada = construir_geracao(catalogo_bruto, raiz)
    if geracao != esperada:
        divergencias = ", ".join(
            f"{campo}: catálogo={geracao.get(campo)!r}, atual={esperada.get(campo)!r}"
            for campo in sorted(CAMPOS_GERACAO)
            if geracao.get(campo) != esperada.get(campo)
        )
        raise ErroPlanejamento(
            f"{contexto}: geração diverge do catálogo/repositório atual ({divergencias}); "
            "execute extrair.py antes de planejar"
        )
    return geracao


def validar_modelos(config: Any, caminho: Path) -> dict[str, Any]:
    if not isinstance(config, dict) or config.get("schema_version") != SCHEMA:
        raise ErroPlanejamento(f"{caminho}: schema_version deve ser {SCHEMA}")
    taxonomia = config.get("taxonomia")
    if not isinstance(taxonomia, str) or not taxonomia.strip():
        raise ErroPlanejamento(f"{caminho}: taxonomia ausente")
    if config.get("ordem") != list(TIERS):
        raise ErroPlanejamento(f"{caminho}: ordem deve ser {list(TIERS)}")
    tiers = config.get("tiers")
    if not isinstance(tiers, dict) or set(tiers) != set(TIERS):
        raise ErroPlanejamento(f"{caminho}: tiers inválidos")
    # `modelos-mapeamento.json` é CONFIGURAÇÃO, não checksum do código.
    #
    # Antes cada campo exigia igualdade exata com uma constante daqui, então
    # qualquer ajuste de paralelismo, orçamento ou modelo falhava até alguém
    # editar Python também. Arquivo que parece config e não aceita edição é
    # armadilha: o operador tenta, quebra, e a mensagem mostra o dicionário
    # inteiro como se tudo estivesse errado.
    #
    # Agora vale forma e faixa. As constantes seguem como PADRÃO RECOMENDADO e
    # geram aviso quando divergem, para a deriva ficar visível sem travar.
    # O que continua sendo erro duro é contrato, não afinação:
    #   - `deterministico` não chama modelo e tem orçamento zero;
    #   - alvo nunca acima do máximo;
    #   - Opus só por escalonamento Sonnet, e nunca concorrente;
    #   - saída por partição no máximo 64.000, que é o teto de emissão do modelo:
    #     acima disso o envelope trunca e a ingestão zero-ou-todos rejeita inteiro.
    avisos_config: list[str] = []

    def _int_faixa(valor: Any, nome: str, minimo: int, maximo: int) -> int:
        if isinstance(valor, bool) or not isinstance(valor, int):
            raise ErroPlanejamento(f"{caminho}: {nome} deve ser inteiro, recebido {valor!r}")
        if not minimo <= valor <= maximo:
            raise ErroPlanejamento(
                f"{caminho}: {nome} deve estar entre {minimo} e {maximo}, recebido {valor}"
            )
        return valor

    def _avisar(nome: str, atual: Any, recomendado: Any) -> None:
        if atual != recomendado:
            avisos_config.append(f"{nome}={atual!r} (recomendado {recomendado!r})")

    excepcional = config.get("escalonamento_excepcional")
    if not isinstance(excepcional, dict):
        raise ErroPlanejamento(f"{caminho}: escalonamento_excepcional inválido")
    faltando = {"agente", "modelo", "acionamento", "concorrente",
                "contexto_tokens_alvo", "contexto_tokens_maximo"} - set(excepcional)
    if faltando:
        raise ErroPlanejamento(
            f"{caminho}: escalonamento_excepcional sem {sorted(faltando)}"
        )
    if excepcional["acionamento"] != "somente-escalonamento-sonnet":
        raise ErroPlanejamento(
            f"{caminho}: escalonamento_excepcional.acionamento deve ser "
            "'somente-escalonamento-sonnet' — Opus nunca é fallback operacional"
        )
    if excepcional["concorrente"] is not False:
        raise ErroPlanejamento(
            f"{caminho}: escalonamento_excepcional.concorrente deve ser false — "
            "o excepcional é sequencial e não ocupa uma quinta partição"
        )
    if not isinstance(excepcional["modelo"], str) or not excepcional["modelo"].strip():
        raise ErroPlanejamento(f"{caminho}: escalonamento_excepcional.modelo vazio")
    exc_alvo = _int_faixa(excepcional["contexto_tokens_alvo"],
                          "escalonamento_excepcional.contexto_tokens_alvo", 1, 1_000_000)
    exc_max = _int_faixa(excepcional["contexto_tokens_maximo"],
                         "escalonamento_excepcional.contexto_tokens_maximo", 1, 1_000_000)
    if exc_alvo > exc_max:
        raise ErroPlanejamento(
            f"{caminho}: escalonamento_excepcional.contexto_tokens_alvo ({exc_alvo}) "
            f"acima do máximo ({exc_max})"
        )
    for campo, recomendado in EXCEPCIONAL_ESPERADO.items():
        if campo in excepcional:
            _avisar(f"escalonamento_excepcional.{campo}", excepcional[campo], recomendado)
    modelos_esperados = dict(MODELOS_POR_TIER)
    # A razão medida entre contexto e saída deste trabalho é ~3:1 (cerca de 1.030
    # tokens de leitura por símbolo contra 333 de emissão). Com a saída em 48.000
    # a partição alcança 144 símbolos, que pedem ~150.000 de contexto; o alvo
    # anterior de 120.000 passaria a ser o novo gargalo. Acima de 200.000 não há
    # ganho: a saída volta a limitar antes, e 200.000 é o teto de janela do Haiku.
    alvos_esperados = {
        tier: alvo for tier, (alvo, _) in CONTEXTO_TOKENS_POR_TIER.items()
    }
    maximos_esperados = {
        tier: maximo for tier, (_, maximo) in CONTEXTO_TOKENS_POR_TIER.items()
    }
    # Paralelismo por tier: Haiku custa cerca de um quinto do Sonnet na entrada e
    # tem o maior teto de throughput da linha, então sustenta mais leitores
    # simultâneos. Janela de contexto não entra nessa conta — ela é por invocação,
    # não compartilhada entre partições concorrentes.
    paralelismos_esperados = PARALELISMO_POR_TIER
    for tier in TIERS:
        valor = tiers[tier]
        if not isinstance(valor, dict):
            raise ErroPlanejamento(f"{caminho}: configuração de {tier} inválida")
        modelo = valor.get("modelo")
        alvo = valor.get("contexto_tokens_alvo")
        maximo = valor.get("contexto_tokens_maximo")
        if "lote" in valor:
            raise ErroPlanejamento(f"{caminho}: {tier}.lote não deve ser publicado")
        if tier == "deterministico":
            # Invariante de contrato: não chama modelo, então não tem orçamento
            # nem leitores. Zero aqui não é afinação.
            if modelo is not None:
                raise ErroPlanejamento(
                    f"{caminho}: deterministico deve usar modelo=null"
                )
            for campo, recebido in (("contexto_tokens_alvo", alvo),
                                    ("contexto_tokens_maximo", maximo),
                                    ("paralelismo", valor.get("paralelismo"))):
                if recebido != 0:
                    raise ErroPlanejamento(
                        f"{caminho}: deterministico.{campo} deve ser 0 "
                        f"(não chama modelo), recebido {recebido!r}"
                    )
        else:
            if not isinstance(modelo, str) or not modelo.strip():
                raise ErroPlanejamento(f"{caminho}: {tier}.modelo deve ser texto não vazio")
            alvo = _int_faixa(alvo, f"{tier}.contexto_tokens_alvo", 1, 1_000_000)
            maximo = _int_faixa(maximo, f"{tier}.contexto_tokens_maximo", 1, 1_000_000)
            if alvo > maximo:
                raise ErroPlanejamento(
                    f"{caminho}: {tier}.contexto_tokens_alvo ({alvo}) acima do "
                    f"máximo ({maximo}) — o alvo é onde a partição fecha, o máximo é a reserva"
                )
            # Teto de 20 leitores: guarda contra estourar rate limit e transformar
            # a onda em fila de retry. Não há ganho de throughput além disso.
            _int_faixa(valor.get("paralelismo"), f"{tier}.paralelismo", 1, 20)
        _avisar(f"{tier}.modelo", modelo, modelos_esperados[tier])
        _avisar(f"{tier}.contexto_tokens_alvo", alvo, alvos_esperados[tier])
        _avisar(f"{tier}.contexto_tokens_maximo", maximo, maximos_esperados[tier])
        _avisar(f"{tier}.paralelismo", valor.get("paralelismo"), paralelismos_esperados[tier])
    execucao = config.get("execucao")
    # Leitura não governa o relógio: quem governa é a emissão de eventos, e a
    # partição fecha também por orçamento de saída. O valor mora em
    # `EXECUCAO_ESPERADA`; 48.000 e não 64.000 porque o teto de emissão dos
    # modelos é 64.000 e envelope truncado é rejeitado inteiro pela ingestão
    # zero-ou-todos — a margem contra o corte deixa de ser luxo com 144 símbolos.
    if not isinstance(execucao, dict):
        raise ErroPlanejamento(f"{caminho}: execucao inválida")
    faltando = set(EXECUCAO_ESPERADA) - set(execucao)
    if faltando:
        raise ErroPlanejamento(f"{caminho}: execucao sem {sorted(faltando)}")
    extras = set(execucao) - set(EXECUCAO_ESPERADA)
    if extras:
        raise ErroPlanejamento(f"{caminho}: execucao com campos desconhecidos {sorted(extras)}")
    # `execucao.paralelismo` é piso, usado só quando nenhum tier tem fila; quem
    # manda na onda é `tiers.<tier>.paralelismo`.
    _int_faixa(execucao["paralelismo"], "execucao.paralelismo", 1, 20)
    _int_faixa(execucao["chars_por_token_estimado"], "execucao.chars_por_token_estimado", 1, 10)
    _int_faixa(execucao["chars_por_evento_estimado"], "execucao.chars_por_evento_estimado", 100, 10_000)
    # 64.000 é o teto de emissão do modelo, não um número escolhido: acima disso o
    # envelope trunca e a ingestão zero-ou-todos rejeita a partição inteira.
    _int_faixa(execucao["saida_tokens_maximo_particao"],
               "execucao.saida_tokens_maximo_particao", 1_000, 64_000)
    for campo, recomendado in EXECUCAO_ESPERADA.items():
        _avisar(f"execucao.{campo}", execucao[campo], recomendado)
    if avisos_config:
        print(
            f"[aviso] {caminho.name} fora do padrão recomendado: "
            + "; ".join(avisos_config),
            file=sys.stderr, flush=True,
        )
    return config


def eh_membro_cs_assinado(no: dict[str, Any]) -> bool:
    return no.get("lang") == "cs" and no.get("kind") in TIPOS_CS_ASSINADOS


def eh_identidade_assinada(no: dict[str, Any]) -> bool:
    return eh_membro_cs_assinado(no) or (
        no.get("lang") in {"ts", "tsx"} and "assinatura" in no
    )


def validar_texto(objeto: dict[str, Any], campo: str, contexto: str) -> str:
    valor = objeto.get(campo)
    if not isinstance(valor, str) or not valor.strip():
        raise ErroPlanejamento(f"{contexto}: {campo} deve ser texto não vazio")
    return valor


def validar_inteiro_nao_negativo(objeto: dict[str, Any], campo: str, contexto: str) -> int:
    valor = objeto.get(campo)
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
        raise ErroPlanejamento(f"{contexto}: {campo} deve ser inteiro não negativo")
    return valor


def validar_inteiro_positivo(objeto: dict[str, Any], campo: str, contexto: str) -> int:
    valor = objeto.get(campo)
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        raise ErroPlanejamento(f"{contexto}: {campo} deve ser inteiro positivo")
    return valor


def erro_catalogo_ast(contexto: str, detalhe: str) -> ErroPlanejamento:
    return ErroPlanejamento(
        f"{contexto}: {detalhe}; catálogo AST-first schema 2 obrigatório — "
        "execute extrair.py antes de planejar"
    )


def validar_sinais(valor: Any, contexto: str) -> dict[str, Any]:
    if not isinstance(valor, dict) or set(valor) != CHAVES_SINAIS:
        recebidas = sorted(valor) if isinstance(valor, dict) else type(valor).__name__
        raise erro_catalogo_ast(
            contexto,
            f"sinais deve conter exatamente {sorted(CHAVES_SINAIS)}; recebido {recebidas}",
        )
    for campo in CHAVES_SINAIS - {"side_effects"}:
        itens = valor[campo]
        if not isinstance(itens, list) or not all(isinstance(item, str) for item in itens):
            raise erro_catalogo_ast(
                contexto, f"sinais.{campo} deve ser lista de textos",
            )
    side_effects = valor["side_effects"]
    if not isinstance(side_effects, dict) or set(side_effects) != {"http", "outros"}:
        raise erro_catalogo_ast(
            contexto, "sinais.side_effects deve conter exatamente http e outros",
        )
    for campo in ("http", "outros"):
        itens = side_effects[campo]
        if not isinstance(itens, list) or not all(isinstance(item, str) for item in itens):
            raise erro_catalogo_ast(
                contexto, f"sinais.side_effects.{campo} deve ser lista de textos",
            )
    return copy.deepcopy(valor)


def metricas_ast_vazias(origem: str = "ast") -> dict[str, Any]:
    return {
        "condicionais": 0,
        "loops": 0,
        "excecoes": 0,
        "throws": 0,
        "calculos": 0,
        "operadores": 0,
        "operadores_booleanos": 0,
        "literais": 0,
        "chamadas": 0,
        "awaits": 0,
        "yields": 0,
        "retornos": 0,
        "atribuicoes": 0,
        "profundidade_controle": 0,
        "complexidade_ciclomatica": 0,
        "tem_corpo": 0,
        "declarativo": 0,
        "origem": origem,
        "side_effects": {"http": 0, "outros": 0},
    }


def validar_metricas_ast(valor: Any, contexto: str) -> dict[str, Any]:
    if not isinstance(valor, dict) or set(valor) != CHAVES_METRICAS_AST:
        recebidas = sorted(valor) if isinstance(valor, dict) else type(valor).__name__
        raise erro_catalogo_ast(
            contexto,
            f"metricas_ast deve conter exatamente {sorted(CHAVES_METRICAS_AST)}; "
            f"recebido {recebidas}",
        )
    for campo in (*METRICAS_AST_SOMAVEIS, "profundidade_controle"):
        numero = valor[campo]
        if isinstance(numero, bool) or not isinstance(numero, int) or numero < 0:
            raise erro_catalogo_ast(
                contexto, f"metricas_ast.{campo} deve ser inteiro não negativo",
            )
    if valor["origem"] not in ORIGENS_METRICAS_AST:
        raise erro_catalogo_ast(
            contexto,
            f"metricas_ast.origem deve ser uma de {sorted(ORIGENS_METRICAS_AST)}",
        )
    side_effects = valor["side_effects"]
    if not isinstance(side_effects, dict) or set(side_effects) != {"http", "outros"}:
        raise erro_catalogo_ast(
            contexto, "metricas_ast.side_effects deve conter exatamente http e outros",
        )
    for campo in ("http", "outros"):
        numero = side_effects[campo]
        if isinstance(numero, bool) or not isinstance(numero, int) or numero < 0:
            raise erro_catalogo_ast(
                contexto,
                f"metricas_ast.side_effects.{campo} deve ser inteiro não negativo",
            )
    return copy.deepcopy(valor)


def somar_metricas_ast(metricas: list[dict[str, Any]]) -> dict[str, Any]:
    origens = {atual["origem"] for atual in metricas}
    origem = next(iter(origens)) if len(origens) == 1 else "mista" if origens else "ast"
    total = metricas_ast_vazias(origem)
    for atual in metricas:
        for campo in METRICAS_AST_SOMAVEIS:
            total[campo] += atual[campo]
        total["profundidade_controle"] = max(
            total["profundidade_controle"], atual["profundidade_controle"],
        )
        for campo in ("http", "outros"):
            total["side_effects"][campo] += atual["side_effects"][campo]
    return total


def validar_parse_health(valor: Any, contexto: str) -> dict[str, Any]:
    if not isinstance(valor, dict) or set(valor) != CHAVES_PARSE_HEALTH:
        recebidas = sorted(valor) if isinstance(valor, dict) else type(valor).__name__
        raise erro_catalogo_ast(
            contexto,
            f"parse_health deve conter exatamente {sorted(CHAVES_PARSE_HEALTH)}; "
            f"recebido {recebidas}",
        )
    if valor["origem"] != "tree-sitter":
        raise erro_catalogo_ast(
            contexto, "parse_health.origem deve ser tree-sitter",
        )
    if type(valor["ok"]) is not bool or type(valor["has_error"]) is not bool:
        raise erro_catalogo_ast(
            contexto, "parse_health.ok e has_error devem ser booleanos",
        )
    for campo in ("errors", "missing"):
        numero = valor[campo]
        if isinstance(numero, bool) or not isinstance(numero, int) or numero < 0:
            raise erro_catalogo_ast(
                contexto, f"parse_health.{campo} deve ser inteiro não negativo",
            )
    if (valor["errors"] or valor["missing"]) and not valor["has_error"]:
        raise erro_catalogo_ast(
            contexto, "parse_health conta erro/missing sem has_error=true",
        )
    return copy.deepcopy(valor)


def validar_identidade_assinada(no: dict[str, Any], contexto: str) -> dict[str, str]:
    nome = validar_texto(no, "nome", contexto)
    dono = validar_texto(no, "dono", contexto)
    id_base = validar_texto(no, "id_base", contexto)
    assinatura = validar_texto(no, "assinatura", contexto)
    id_base_esperado = f"{dono}.{nome}"
    if id_base != id_base_esperado:
        raise ErroPlanejamento(
            f"{contexto}: id_base deve ser dono + '.' + nome; "
            f"esperado {id_base_esperado!r}, recebido {id_base!r}"
        )
    digest = hashlib.sha256(assinatura.encode("utf-8")).hexdigest()[:12]
    id_esperado = f"{id_base}__sig_{digest}"
    if no["id"] != id_esperado:
        raise ErroPlanejamento(
            f"{contexto}: id incompatível com a assinatura; "
            f"esperado {id_esperado!r}, recebido {no['id']!r}"
        )
    return {
        "nome": nome,
        "dono": dono,
        "id_base": id_base,
        "assinatura": assinatura,
        "digest": digest,
    }


def validar_identidade_ecma(no: dict[str, Any], contexto: str) -> None:
    if no.get("lang") not in LINGUAGENS_ECMA:
        return
    if no.get("kind") == "endpoint" and str(no.get("id", "")).startswith("node."):
        return
    nome = validar_texto(no, "nome", contexto)
    dono = validar_texto(no, "dono", contexto)
    id_base = validar_texto(no, "id_base", contexto)
    esperado_base = f"{dono}.{nome}"
    if id_base != esperado_base:
        raise ErroPlanejamento(
            f"{contexto}: identidade ECMA inválida; id_base esperado {esperado_base!r}"
        )
    if "assinatura" in no:
        if no.get("lang") not in {"ts", "tsx"}:
            raise ErroPlanejamento(
                f"{contexto}: assinatura ECMA só é válida para TS/TSX"
            )
        no.update(validar_identidade_assinada(no, contexto))
    elif no["id"] != esperado_base:
        raise ErroPlanejamento(
            f"{contexto}: identidade ECMA inválida; id esperado {esperado_base!r}"
        )


def projetar_saude_parse_no(
    no: dict[str, Any], inventario: dict[str, dict[str, Any]], contexto: str,
) -> dict[str, Any]:
    caminhos = {no["arquivo"]}
    declaracoes = no.get("declaracoes", [])
    if declaracoes is not None and not isinstance(declaracoes, list):
        raise erro_catalogo_ast(contexto, "declaracoes deve ser lista quando presente")
    for indice, declaracao in enumerate(declaracoes or [], 1):
        if not isinstance(declaracao, dict):
            raise erro_catalogo_ast(
                contexto, f"declaracoes[{indice}] deve ser objeto",
            )
        caminho = declaracao.get("arquivo")
        if not isinstance(caminho, str) or not caminho.strip():
            raise erro_catalogo_ast(
                contexto, f"declaracoes[{indice}].arquivo deve ser texto não vazio",
            )
        caminhos.add(caminho)
    fontes = []
    for caminho in sorted(caminhos):
        fonte = inventario.get(caminho)
        if fonte is None:
            raise erro_catalogo_ast(
                contexto, f"arquivo {caminho!r} do nó não consta do inventário",
            )
        if fonte["estado"] == "ignorado":
            raise erro_catalogo_ast(
                contexto, f"nó referencia fonte ignorada {caminho!r}",
            )
        fontes.append({
            "caminho": caminho,
            "estado": fonte["estado"],
            "parse_health": copy.deepcopy(fonte["parse_health"]),
        })
    suspeitas = [fonte["caminho"] for fonte in fontes if fonte["estado"] == "suspeito"]
    return {
        "estado": "suspeito" if suspeitas else "integro",
        "arquivos": fontes,
        "fontes_suspeitas": suspeitas,
    }


def validar_agregados_ast_dos_filhos(nos: list[dict[str, Any]]) -> None:
    por_id = {no["id"]: no for no in nos}
    filhos: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for no in nos:
        dono = no.get("dono")
        if isinstance(dono, str) and dono in por_id:
            filhos[dono].append(no)
    memo: dict[str, dict[str, Any]] = {}
    visitando: set[str] = set()

    def agregado(simbolo: str) -> dict[str, Any]:
        if simbolo in memo:
            return memo[simbolo]
        if simbolo in visitando:
            raise erro_catalogo_ast(
                f"catalogo.json: nó {simbolo}", "ciclo de ownership no catálogo",
            )
        visitando.add(simbolo)
        parcelas: list[dict[str, Any]] = []
        for filho in filhos.get(simbolo, []):
            parcelas.append(filho["metricas_ast"])
            parcelas.append(agregado(filho["id"]))
        visitando.remove(simbolo)
        memo[simbolo] = somar_metricas_ast(parcelas)
        return memo[simbolo]

    for no in nos:
        publicado = no.get("metricas_ast_agregadas_dos_filhos")
        if no["kind"].lower() in TIPOS_CONTAINER_COM_AGREGADO and publicado is None:
            raise erro_catalogo_ast(
                f"catalogo.json: nó {no['id']}",
                "metricas_ast_agregadas_dos_filhos é obrigatório para containers",
            )
        if publicado is not None and publicado != agregado(no["id"]):
            raise erro_catalogo_ast(
                f"catalogo.json: nó {no['id']}",
                "metricas_ast_agregadas_dos_filhos diverge da soma do ownership",
            )


def normalizar_catalogo(catalogo: Any) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(catalogo, dict):
        raise ErroPlanejamento("catalogo.json deve conter um objeto")
    if catalogo.get("schema_version") != SCHEMA:
        raise ErroPlanejamento(f"catalogo.json: schema_version deve ser {SCHEMA}")
    campos_ast_raiz = {
        "arquivos", "fontes_mapeadas", "fontes_suspeitas",
        "metricas_ast_agregadas", "inventario_arquivos", "geracao",
    }
    ausentes_ast = campos_ast_raiz - set(catalogo)
    if ausentes_ast:
        raise erro_catalogo_ast(
            "catalogo.json", f"faltam campos AST-first {sorted(ausentes_ast)}",
        )
    quando = validar_texto(catalogo, "quando", "catalogo.json")
    raiz = validar_texto(catalogo, "raiz", "catalogo.json")
    nos_brutos = catalogo.get("nos")
    arestas_brutas = catalogo.get("arestas")
    inventario_bruto = catalogo.get("inventario_arquivos")
    if not isinstance(nos_brutos, list):
        raise ErroPlanejamento("catalogo.json: nos deve ser lista")
    if not isinstance(arestas_brutas, list):
        raise ErroPlanejamento("catalogo.json: arestas deve ser lista")
    if not isinstance(inventario_bruto, list):
        raise erro_catalogo_ast("catalogo.json", "inventario_arquivos deve ser lista")

    inventario: list[dict[str, Any]] = []
    inventario_por_caminho: dict[str, dict[str, Any]] = {}
    estados: Counter[str] = Counter()
    for indice, bruto in enumerate(inventario_bruto, 1):
        contexto = f"catalogo.json: inventário {indice}"
        if not isinstance(bruto, dict):
            raise erro_catalogo_ast(contexto, "entrada deve ser objeto")
        obrigatorios = {
            "caminho", "hash", "linguagem", "estado", "motivo",
            "parse_health", "metricas_ast",
        }
        ausentes = obrigatorios - set(bruto)
        if ausentes:
            raise erro_catalogo_ast(contexto, f"faltam campos {sorted(ausentes)}")
        caminho = validar_texto(bruto, "caminho", contexto)
        if not isinstance(bruto.get("hash"), str):
            raise erro_catalogo_ast(contexto, "hash deve ser texto, inclusive vazio em falha de leitura")
        for campo in ("linguagem", "estado", "motivo"):
            validar_texto(bruto, campo, contexto)
        if caminho in inventario_por_caminho:
            raise ErroPlanejamento(
                f"catalogo.json: caminho duplicado no inventário: {caminho}"
            )
        estado = bruto["estado"]
        if estado not in {"mapeado", "suspeito", "ignorado"}:
            raise erro_catalogo_ast(contexto, f"estado inválido {estado!r}")
        health = validar_parse_health(bruto["parse_health"], contexto)
        metricas = validar_metricas_ast(bruto["metricas_ast"], contexto)
        if estado in {"mapeado", "suspeito"} and health["ok"] != (not health["has_error"]):
            raise erro_catalogo_ast(
                contexto, "parse_health.ok deve ser o inverso de has_error",
            )
        if estado == "mapeado" and (not health["ok"] or health["has_error"]):
            raise erro_catalogo_ast(contexto, "fonte mapeada sem parse íntegro")
        if estado == "suspeito" and (health["ok"] or not health["has_error"]):
            raise erro_catalogo_ast(contexto, "fonte suspeita sem falha explícita")
        if estado == "ignorado" and (
            health["ok"] or health["has_error"]
            or health["errors"] or health["missing"]
        ):
            raise erro_catalogo_ast(
                contexto, "fonte ignorada não pode declarar parse executado/erro AST",
            )
        if bruto["linguagem"] == "sem-parser" and estado != "ignorado":
            raise erro_catalogo_ast(contexto, "fonte sem parser deve permanecer ignorada")
        item = copy.deepcopy(bruto)
        item["parse_health"] = health
        item["metricas_ast"] = metricas
        inventario.append(item)
        inventario_por_caminho[caminho] = item
        estados[estado] += 1

    contadores_esperados = {
        "arquivos": len(inventario),
        "fontes_mapeadas": estados["mapeado"],
        "fontes_suspeitas": estados["suspeito"],
    }
    for campo, esperado in contadores_esperados.items():
        valor = catalogo.get(campo)
        if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
            raise erro_catalogo_ast(
                "catalogo.json", f"{campo} deve ser inteiro não negativo",
            )
        if valor != esperado:
            raise erro_catalogo_ast(
                "catalogo.json", f"{campo}={valor}; esperado {esperado}",
            )
    agregado_raiz = validar_metricas_ast(
        catalogo.get("metricas_ast_agregadas"), "catalogo.json",
    )
    agregado_esperado = somar_metricas_ast([
        item["metricas_ast"] for item in inventario
        if item["estado"] in {"mapeado", "suspeito"}
    ])
    if agregado_raiz != agregado_esperado:
        raise erro_catalogo_ast(
            "catalogo.json",
            "metricas_ast_agregadas diverge da soma das fontes mapeadas/suspeitas",
        )

    nos: list[dict[str, Any]] = []
    ids: set[str] = set()
    campos_universais = {
        "id", "id_base", "nome", "dono", "kind", "lang", "arquivo",
        "linha", "hash", "forma", "tam", "sinais", "metricas_ast",
    }
    for indice, bruto in enumerate(nos_brutos, 1):
        contexto_indice = f"catalogo.json: nó {indice}"
        if not isinstance(bruto, dict):
            raise erro_catalogo_ast(contexto_indice, "nó deve ser objeto")
        ausentes = campos_universais - set(bruto)
        if ausentes:
            raise erro_catalogo_ast(
                contexto_indice, f"faltam campos universais {sorted(ausentes)}",
            )
        simbolo = validar_texto(bruto, "id", contexto_indice)
        contexto = f"catalogo.json: nó {simbolo}"
        for campo in ("id_base", "nome", "kind", "lang", "arquivo", "hash", "forma"):
            validar_texto(bruto, campo, contexto)
        dono = bruto.get("dono")
        if dono is not None and (not isinstance(dono, str) or not dono.strip()):
            raise erro_catalogo_ast(contexto, "dono deve ser texto não vazio ou null")
        validar_inteiro_positivo(bruto, "linha", contexto)
        validar_inteiro_nao_negativo(bruto, "tam", contexto)
        if simbolo in ids:
            raise ErroPlanejamento(f"catalogo.json: id duplicado: {simbolo}")
        no = copy.deepcopy(bruto)
        no["sinais"] = validar_sinais(no["sinais"], contexto)
        no["metricas_ast"] = validar_metricas_ast(no["metricas_ast"], contexto)
        sintetico_regex = no["id"].startswith("node.") or bool(no.get("inline"))
        if sintetico_regex and no.get("origem") != "regex":
            raise erro_catalogo_ast(
                contexto, "nó sintético regex deve declarar origem=regex",
            )
        if no.get("origem") in {"ast", "regex"} and (
            no["metricas_ast"]["origem"] != no["origem"]
        ):
            raise erro_catalogo_ast(
                contexto, "origem do nó diverge de metricas_ast.origem",
            )
        if no.get("origem") == "regex" and (
            no["metricas_ast"] != metricas_ast_vazias("regex")
        ):
            raise erro_catalogo_ast(
                contexto, "nó regex não pode publicar métricas AST não observadas",
            )
        if "metricas_ast_agregadas_dos_filhos" in no:
            no["metricas_ast_agregadas_dos_filhos"] = validar_metricas_ast(
                no["metricas_ast_agregadas_dos_filhos"], contexto,
            )
        if eh_membro_cs_assinado(no):
            no.update(validar_identidade_assinada(no, contexto))
        validar_identidade_ecma(no, contexto)
        no["saude_parse"] = projetar_saude_parse_no(
            no, inventario_por_caminho, contexto,
        )
        nos.append(no)
        ids.add(simbolo)

    validar_agregados_ast_dos_filhos(nos)

    arestas: list[dict[str, Any]] = []
    for indice, bruto in enumerate(arestas_brutas, 1):
        contexto = f"catalogo.json: aresta {indice}"
        if not isinstance(bruto, dict):
            raise ErroPlanejamento(f"{contexto} não é objeto")
        for campo in ("de", "para", "tipo"):
            validar_texto(bruto, campo, contexto)
        arestas.append(copy.deepcopy(bruto))

    try:
        geracao = validar_metadados_geracao(catalogo.get("geracao"), "catalogo.json")
    except ErroPlanejamento as exc:
        raise erro_catalogo_ast("catalogo.json", str(exc)) from exc
    normalizado = copy.deepcopy(catalogo)
    normalizado.update({
        "schema_version": SCHEMA,
        "quando": quando,
        "raiz": raiz,
        "geracao": geracao,
        "metricas_ast_agregadas": agregado_raiz,
        "nos": sorted(nos, key=lambda no: (no["id"], no["arquivo"], no["linha"])),
        "arestas": sorted(arestas, key=lambda aresta: (aresta["de"], aresta["tipo"], aresta["para"])),
        "inventario_arquivos": sorted(inventario, key=lambda item: item["caminho"]),
    })
    return normalizado, []


def validar_meta_overlay(
    objeto: Any, linha: int, taxonomia: str,
    origem: str = "mapa-semantico.jsonl",
) -> None:
    if not isinstance(objeto, dict):
        raise ErroPlanejamento(f"{origem} linha {linha}: objeto esperado")
    permitidas = {"tipo", "schema_version", "taxonomia", "descricao", "quando"}
    extras = set(objeto) - permitidas
    if extras:
        raise ErroPlanejamento(f"{origem} linha {linha}: campos desconhecidos {sorted(extras)}")
    if objeto.get("tipo") != "meta" or objeto.get("schema_version") != SCHEMA:
        raise ErroPlanejamento(f"{origem} linha {linha}: meta schema 2 obrigatória")
    if objeto.get("taxonomia") != taxonomia:
        raise ErroPlanejamento(f"{origem} linha {linha}: taxonomia incompatível")
    for campo in ("descricao", "quando"):
        if campo in objeto and (not isinstance(objeto[campo], str) or not objeto[campo].strip()):
            raise ErroPlanejamento(f"{origem} linha {linha}: {campo} deve ser texto não vazio")


def validar_evento_overlay(
    objeto: Any, linha: int, taxonomia: str,
    origem: str = "mapa-semantico.jsonl",
) -> dict[str, Any]:
    """Valida um evento no formato do overlay.

    `origem` é o arquivo que de fato contém a linha citada. Sem ela, a recusa de
    um envelope ainda não aplicado apontava `mapa-semantico.jsonl`, mandando quem
    fosse corrigir abrir o arquivo errado — e o overlay nem pode ser editado à
    mão. O defeito estava no envelope, que é onde o analista ainda pode mexer.
    """
    if not isinstance(objeto, dict):
        raise ErroPlanejamento(f"{origem} linha {linha}: objeto esperado")
    obrigatorios = CAMPOS_EVENTO_OBRIGATORIOS
    opcionais = CAMPOS_EVENTO_OPCIONAIS
    ausentes = obrigatorios - set(objeto)
    extras = set(objeto) - obrigatorios - opcionais
    if ausentes:
        raise ErroPlanejamento(f"{origem} linha {linha}: faltam campos {sorted(ausentes)}")
    if extras:
        raise ErroPlanejamento(f"{origem} linha {linha}: campos desconhecidos {sorted(extras)}")
    if objeto.get("tipo") != "classificacao":
        raise ErroPlanejamento(f"{origem} linha {linha}: tipo deve ser classificacao")
    if objeto.get("taxonomia") != taxonomia:
        raise ErroPlanejamento(f"{origem} linha {linha}: taxonomia incompatível")
    validacoes = (
        ("classe", CLASSES), ("risco", NIVEIS), ("ambiguidade", NIVEIS),
        ("impacto", NIVEIS), ("confianca", CONFIANCAS), ("tier", TIERS),
    )
    for campo, valores in validacoes:
        if objeto.get(campo) not in valores:
            raise ErroPlanejamento(
                f"{origem} linha {linha}: {campo} deve ser um de {list(valores)}"
            )
    for campo in ("simbolo", "hash", "origem", "resumo"):
        if not isinstance(objeto.get(campo), str) or not objeto[campo].strip():
            raise ErroPlanejamento(f"{origem} linha {linha}: {campo} deve ser texto não vazio")
    evidencias = objeto.get("evidencias")
    if not isinstance(evidencias, list) or not evidencias or not all(
        isinstance(x, str) and x.strip() for x in evidencias
    ):
        raise ErroPlanejamento(f"{origem} linha {linha}: evidencias deve ser lista de textos")
    for campo in (
        "quando", "agente", "campanha_id", "geracao_catalogo", "unidade_id",
        "escalonado_por_modelo", "motivo_escalonamento",
    ):
        if campo in objeto and (not isinstance(objeto[campo], str) or not objeto[campo].strip()):
            raise ErroPlanejamento(f"{origem} linha {linha}: {campo} deve ser texto não vazio")
    if "modelo" in objeto and objeto["modelo"] is not None and (
        not isinstance(objeto["modelo"], str) or not objeto["modelo"].strip()
    ):
        raise ErroPlanejamento(f"{origem} linha {linha}: modelo deve ser texto não vazio ou null")
    if objeto.get("modelo") == "claude-opus-5":
        esperados_opus = {
            "agente": "mapear-excepcional",
            "escalonado_por_modelo": "claude-sonnet-5",
        }
        for campo, esperado in esperados_opus.items():
            if objeto.get(campo) != esperado:
                raise ErroPlanejamento(
                    f"{origem} linha {linha}: evento Opus exige "
                    f"{campo}={esperado!r}"
                )
        motivo = objeto.get("motivo_escalonamento")
        if not isinstance(motivo, str) or not motivo.strip():
            raise ErroPlanejamento(
                f"{origem} linha {linha}: evento Opus exige "
                "motivo_escalonamento não vazio"
            )
    if not isinstance(objeto.get("revisado"), bool):
        raise ErroPlanejamento(f"{origem} linha {linha}: revisado deve ser booleano")
    return copy.deepcopy(objeto)


def ler_overlay(caminho: Path, taxonomia: str) -> tuple[list[dict[str, Any]], list[str]]:
    if not caminho.exists():
        raise ErroPlanejamento(f"overlay obrigatório ausente: {caminho}")
    eventos: list[dict[str, Any]] = []
    avisos: list[str] = []
    encontrou_meta = False
    for numero, linha in enumerate(caminho.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not linha.strip():
            continue
        try:
            objeto = json.loads(linha)
        except json.JSONDecodeError as exc:
            raise ErroPlanejamento(f"mapa-semantico.jsonl linha {numero}: JSON inválido: {exc.msg}") from exc
        if not encontrou_meta:
            validar_meta_overlay(objeto, numero, taxonomia)
            encontrou_meta = True
            continue
        eventos.append(validar_evento_overlay(objeto, numero, taxonomia))
    if not encontrou_meta:
        raise ErroPlanejamento("mapa-semantico.jsonl: primeira linha não vazia deve ser meta")
    contagem = Counter((e["simbolo"], e["hash"]) for e in eventos)
    for (simbolo, corpo_hash), total in sorted(contagem.items()):
        if total > 1:
            avisos.append(
                f"Overlay possui {total} eventos para {simbolo}@{corpo_hash}; o último evento prevalece."
            )
    return eventos, avisos


def validar_cabecalho_envelope(objeto: Any) -> dict[str, Any]:
    """Cabeçalho do envelope: provenance obrigatória e, opcionalmente, quem emitiu.

    `agente` e `modelo` no cabeçalho existem para o planner preencher os campos
    constantes de cada evento. Antes, o modelo redigitava `origem`, `modelo` e
    `agente` em todo evento, e foi num desses campos, que não são julgamento de
    ninguém, que apareceu `"origen"` e derrubou a partição.
    """
    contexto = "--aplicar-eventos"
    if not isinstance(objeto, dict):
        raise ErroPlanejamento(f"{contexto}: envelope deve ser objeto JSON")
    chaves = set(objeto) - {"eventos"}
    ausentes = CABECALHO_ENVELOPE_OBRIGATORIO - chaves
    extras = chaves - CABECALHO_ENVELOPE_OBRIGATORIO - CABECALHO_ENVELOPE_OPCIONAL
    if ausentes:
        raise ErroPlanejamento(f"{contexto}: cabeçalho sem campos {sorted(ausentes)}")
    if extras:
        raise ErroPlanejamento(f"{contexto}: cabeçalho com campos desconhecidos {sorted(extras)}")
    if objeto.get("schema_version") != SCHEMA:
        raise ErroPlanejamento(f"{contexto}: schema_version deve ser {SCHEMA}")
    for campo in ("geracao_catalogo", "campanha_id", *sorted(CABECALHO_ENVELOPE_OPCIONAL & chaves)):
        if not isinstance(objeto.get(campo), str) or not objeto[campo].strip():
            raise ErroPlanejamento(f"{contexto}: {campo} deve ser texto não vazio")
    return {campo: objeto[campo] for campo in chaves}


def validar_envelope_eventos(objeto: Any) -> dict[str, Any]:
    """Envelope JSON inteiro (formato legado, não JSONL): cabeçalho e lista de eventos.

    A validação de cada evento acontece depois, uma linha por vez, em
    `analisar_envelope`, que junta todos os defeitos em vez de parar no primeiro.
    """
    cabecalho = validar_cabecalho_envelope(objeto)
    eventos = objeto.get("eventos")
    if not isinstance(eventos, list) or not eventos:
        raise ErroPlanejamento("--aplicar-eventos: eventos deve ser lista não vazia")
    return {**cabecalho, "eventos": copy.deepcopy(eventos)}


# Unidade de uma linha que nem chegou a ser JSON válido. Sem isto, um evento com
# vírgula faltando não teria dono, e a unidade dele seria aplicada incompleta.
RE_UNIDADE_BRUTA = re.compile(r'"unidade_id"\s*:\s*"([^"]+)"')
# Âncora no código: nome de arquivo com extensão seguido de :linha (Pedido.cs:42,
# src/app/x.component.ts:10). Só vale para envelope novo; o overlay já gravado
# não é revalidado por ela.
RE_ARQUIVO_LINHA = re.compile(r"[\w\-./\\]+\.[A-Za-z0-9]{1,6}:\d+")


def ler_envelope_linhas(caminho: Path) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
    """Cabeçalho validado, sua linha original e uma entrada por evento.

    Não para na primeira linha quebrada. Cada entrada traz o número da linha real
    no arquivo, o texto original, o objeto (ou `None`) e o erro de JSON, para que
    a recusa cite todas as linhas de uma vez e o envelope residual preserve o
    texto que o analista vai corrigir.
    """
    if caminho.suffix.lower() != ".jsonl":
        envelope = validar_envelope_eventos(ler_json(caminho))
        cabecalho = {k: v for k, v in envelope.items() if k != "eventos"}
        entradas = [
            {"linha": indice, "texto": json.dumps(evento, ensure_ascii=False),
             "objeto": evento, "erro": None}
            for indice, evento in enumerate(envelope["eventos"], 1)
        ]
        return cabecalho, json.dumps(cabecalho, ensure_ascii=False), entradas
    numeradas = [
        (numero, linha)
        for numero, linha in enumerate(ler_texto(caminho).splitlines(), 1)
        if linha.strip()
    ]
    if not numeradas:
        raise ErroPlanejamento(f"--aplicar-eventos: {caminho} está vazio")
    try:
        cabecalho_bruto = json.loads(numeradas[0][1])
    except json.JSONDecodeError as exc:
        raise ErroPlanejamento(
            f"--aplicar-eventos: cabeçalho JSONL inválido em {caminho}: {exc}"
        ) from exc
    if isinstance(cabecalho_bruto, dict) and "eventos" in cabecalho_bruto:
        raise ErroPlanejamento(
            "--aplicar-eventos: cabeçalho JSONL não deve conter eventos; use uma linha por evento"
        )
    cabecalho = validar_cabecalho_envelope(cabecalho_bruto)
    entradas: list[dict[str, Any]] = []
    for numero, linha in numeradas[1:]:
        try:
            objeto, erro = json.loads(linha), None
        except json.JSONDecodeError as exc:
            objeto, erro = None, f"JSON inválido: {exc.msg} (coluna {exc.colno})"
        entradas.append({"linha": numero, "texto": linha, "objeto": objeto, "erro": erro})
    if not entradas:
        raise ErroPlanejamento(f"--aplicar-eventos: {caminho} não tem nenhum evento")
    return cabecalho, numeradas[0][1], entradas


def _sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).strip().lower()


def carregar_dominio(pasta: Path) -> dict[str, Any]:
    """Tabela de normalização instalada. Ausente, nada é normalizado."""
    dominio = ler_json(pasta / NOME_DOMINIO, obrigatorio=False)
    if dominio is None:
        return {}
    if not isinstance(dominio, dict):
        raise ErroPlanejamento(f"{NOME_DOMINIO} deve conter um objeto")
    return dominio


def normalizar_evento_bruto(
    evento: dict[str, Any], dominio: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Corrige, de forma determinística, o que tem uma única leitura possível.

    Nome de campo com acento ou em espanhol/inglês (`evidências`, `origen`) e
    valor de domínio fechado fora da grafia canônica (`bajo`, `médio`, `Alto`).
    Cada correção vira aviso. Texto livre nunca é reescrito, e valor que não
    casa com nenhum sinônimo segue adiante para a validação recusar.
    """
    avisos: list[str] = []
    conhecidos = CAMPOS_EVENTO_OBRIGATORIOS | CAMPOS_EVENTO_OPCIONAIS
    sinonimos_campo = {
        _sem_acento(k): v for k, v in (dominio.get("campos_sinonimos") or {}).items()
        if isinstance(k, str) and v in conhecidos
    }
    normalizado: dict[str, Any] = {}
    for chave, valor in evento.items():
        destino = chave
        if isinstance(chave, str) and chave not in conhecidos:
            base = _sem_acento(chave)
            destino = base if base in conhecidos else sinonimos_campo.get(base, chave)
        if destino != chave and (destino in evento or destino in normalizado):
            destino = chave  # os dois nomes presentes: a validação acusa o extra
        if destino != chave:
            avisos.append(f"campo {chave!r} → {destino!r}")
        normalizado[destino] = valor

    sinonimos_valor = {
        grupo: {_sem_acento(k): v for k, v in mapa.items() if isinstance(k, str)}
        for grupo, mapa in (dominio.get("valores_sinonimos") or {}).items()
        if isinstance(mapa, dict)
    }
    for campo, (grupo, validos) in CAMPOS_DOMINIO_FECHADO.items():
        valor = normalizado.get(campo)
        if not isinstance(valor, str) or valor in validos:
            continue
        base = _sem_acento(valor)
        canonico = base if base in validos else sinonimos_valor.get(grupo, {}).get(base)
        if canonico in validos:
            avisos.append(f"{campo} {valor!r} → {canonico!r}")
            normalizado[campo] = canonico

    revisado = normalizado.get("revisado")
    if isinstance(revisado, str) and revisado.strip().lower() in ("true", "false"):
        normalizado["revisado"] = revisado.strip().lower() == "true"
        avisos.append(f"revisado {revisado!r} → {normalizado['revisado']}")
    evidencias = normalizado.get("evidencias")
    if isinstance(evidencias, str) and evidencias.strip():
        normalizado["evidencias"] = [evidencias]
        avisos.append("evidencias texto → lista de um item")
    return normalizado, avisos


def completar_constantes_evento(
    evento: dict[str, Any], cabecalho: dict[str, Any], taxonomia: str,
) -> list[str]:
    """Preenche o que é constante do contrato, não julgamento do analista.

    `tipo` e `taxonomia` têm um único valor possível: são sempre gravados com
    ele, e a divergência vira aviso em vez de derrubar a unidade. `agente` e
    `modelo` vêm do cabeçalho quando o evento não os traz, e `origem` deriva de
    `agente`.
    """
    avisos: list[str] = []
    for campo, esperado in (("tipo", "classificacao"), ("taxonomia", taxonomia)):
        atual = evento.get(campo)
        if atual != esperado:
            if atual is not None:
                avisos.append(f"{campo} {atual!r} → {esperado!r} (constante do contrato)")
            evento[campo] = esperado
    for campo in sorted(CABECALHO_ENVELOPE_OPCIONAL):
        if campo not in evento and campo in cabecalho:
            evento[campo] = cabecalho[campo]
    agente = evento.get("agente")
    if "origem" not in evento and isinstance(agente, str) and agente.strip():
        evento["origem"] = f"agente:{agente}"
    return avisos


def avisos_idioma(evento: dict[str, Any], dominio: dict[str, Any]) -> list[str]:
    """Palavras em espanhol no resumo. Só avisa: texto livre não é recusado."""
    palavras = {
        _sem_acento(p) for p in (dominio.get("palavras_espanhol") or []) if isinstance(p, str)
    }
    resumo = evento.get("resumo")
    if not palavras or not isinstance(resumo, str):
        return []
    achadas = sorted({
        base for base in (_sem_acento(p) for p in re.findall(r"[^\W\d_]+", resumo))
        if base in palavras
    })
    return [f"resumo com palavra(s) em espanhol: {', '.join(achadas)}"] if achadas else []


def _contexto_aplicacao(pasta: Path, raiz: Path, cabecalho: dict[str, Any]) -> dict[str, Any]:
    """O que a validação de cada evento precisa, lido uma vez.

    Divergência aqui — geração, campanha, plano — é do envelope inteiro, não de
    uma linha: continua recusando tudo, porque o envelope foi feito sobre outra
    fotografia.
    """
    catalogo_bruto = ler_json(pasta / "catalogo.json")
    if not isinstance(catalogo_bruto, dict):
        raise ErroPlanejamento("catalogo.json deve conter um objeto")
    catalogo, _ = normalizar_catalogo(catalogo_bruto)
    validar_geracao_atual(catalogo_bruto, raiz, "catalogo.json na aplicação de eventos")
    plano = ler_json(pasta / "plano-mapeamento.json")
    if not isinstance(plano, dict) or plano.get("schema_version") != SCHEMA:
        raise ErroPlanejamento("plano-mapeamento.json deve estar no schema 2")
    taxonomia = (plano.get("taxonomia") or {}).get("id")
    if not isinstance(taxonomia, str) or not taxonomia.strip():
        raise ErroPlanejamento("plano-mapeamento.json: taxonomia.id ausente")

    geracao_catalogo = catalogo["geracao"]
    geracao_plano = validar_metadados_geracao(
        plano.get("geracao_catalogo"), "plano-mapeamento.json",
    )
    if geracao_plano != geracao_catalogo:
        raise ErroPlanejamento(
            "geração completa divergente entre catálogo e plano: "
            f"catalogo={geracao_catalogo!r}, plano={geracao_plano!r}"
        )
    if cabecalho["geracao_catalogo"] != geracao_catalogo["id"]:
        raise ErroPlanejamento(
            "geração divergente entre catálogo e envelope: "
            f"catalogo={geracao_catalogo['id']!r}, "
            f"envelope={cabecalho['geracao_catalogo']!r}"
        )

    campanha = plano.get("campanha")
    if not isinstance(campanha, dict) or campanha.get("estado") != "pronta":
        raise ErroPlanejamento("plano-mapeamento.json: campanha não está pronta")
    if campanha.get("id") != cabecalho["campanha_id"]:
        raise ErroPlanejamento(
            "campanha divergente entre plano e envelope: "
            f"plano={campanha.get('id')!r}, envelope={cabecalho['campanha_id']!r} — "
            "o plano foi regenerado depois do despacho; a leitura deste envelope "
            "não pode mais ser aplicada"
        )
    unidades_campanha = campanha.get("unidades")
    simbolos_campanha = campanha.get("simbolos")
    if not isinstance(unidades_campanha, list) or not all(
        isinstance(item, str) and item for item in unidades_campanha
    ):
        raise ErroPlanejamento("plano-mapeamento.json: campanha.unidades inválida")
    if not isinstance(simbolos_campanha, list) or not all(
        isinstance(item, str) and item for item in simbolos_campanha
    ):
        raise ErroPlanejamento("plano-mapeamento.json: campanha.simbolos inválida")

    unidades_lista = plano.get("unidades_leitura")
    if not isinstance(unidades_lista, list):
        raise ErroPlanejamento("plano-mapeamento.json: unidades_leitura deve ser lista")
    unidades_por_id: dict[str, dict[str, Any]] = {}
    for indice, unidade in enumerate(unidades_lista, 1):
        if not isinstance(unidade, dict) or not isinstance(unidade.get("id"), str):
            raise ErroPlanejamento(f"plano-mapeamento.json: unidade {indice} inválida")
        if unidade["id"] in unidades_por_id:
            raise ErroPlanejamento(f"plano-mapeamento.json: unidade duplicada {unidade['id']}")
        unidades_por_id[unidade["id"]] = unidade
    faltantes = sorted(set(unidades_campanha) - set(unidades_por_id))
    if faltantes:
        raise ErroPlanejamento(
            "plano-mapeamento.json: campanha referencia unidades ausentes: "
            + ", ".join(faltantes)
        )
    return {
        "catalogo_bruto": catalogo_bruto,
        "taxonomia": taxonomia,
        "geracao_id": geracao_catalogo["id"],
        "nos": {no["id"]: no for no in catalogo["nos"]},
        "simbolos_campanha": set(simbolos_campanha),
        "unidades_campanha": set(unidades_campanha),
        "unidades_por_id": unidades_por_id,
    }


def _validar_evento_envelope(
    bruto: Any, numero: int, ctx: dict[str, Any], cabecalho: dict[str, Any],
    dominio: dict[str, Any], rotulo: str,
) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(bruto, dict):
        raise ErroPlanejamento(f"{rotulo} linha {numero}: evento deve ser objeto JSON")
    evento, avisos = normalizar_evento_bruto(bruto, dominio)
    avisos += completar_constantes_evento(evento, cabecalho, ctx["taxonomia"])
    for campo in ("campanha_id", "geracao_catalogo"):
        if campo in evento and evento[campo] != cabecalho[campo]:
            raise ErroPlanejamento(
                f"{rotulo} linha {numero}: {campo} diverge do cabeçalho do envelope"
            )
        evento[campo] = cabecalho[campo]
    for campo in ("unidade_id", "simbolo", "hash"):
        if not isinstance(evento.get(campo), str) or not evento[campo].strip():
            raise ErroPlanejamento(
                f"{rotulo} linha {numero}: {campo} é obrigatório e deve ser texto não vazio"
            )
    evento = validar_evento_overlay(evento, numero, ctx["taxonomia"], origem=rotulo)
    simbolo, corpo_hash, unidade_id = evento["simbolo"], evento["hash"], evento["unidade_id"]
    no = ctx["nos"].get(simbolo)
    if no is None or no.get("hash") != corpo_hash:
        raise ErroPlanejamento(
            f"{rotulo} linha {numero}: símbolo/hash não é atual: {simbolo}@{corpo_hash}"
        )
    if simbolo not in ctx["simbolos_campanha"]:
        raise ErroPlanejamento(f"{rotulo} linha {numero}: símbolo fora da campanha: {simbolo}")
    if unidade_id not in ctx["unidades_campanha"]:
        raise ErroPlanejamento(
            f"{rotulo} linha {numero}: unidade {unidade_id} não pertence à campanha"
        )
    if evento["revisado"] is True and not any(
        RE_ARQUIVO_LINHA.search(evidencia) for evidencia in evento["evidencias"]
    ):
        # Leitura declarada sem uma única âncora no código é o "mapa fabricado":
        # eixos copiados do palpite do planner com assinatura de leitura.
        raise ErroPlanejamento(
            f"{rotulo} linha {numero}: revisado=true exige ao menos uma evidência "
            f"com arquivo:linha (ex.: Pedido.cs:42) em {simbolo}"
        )
    pares = ctx["unidades_por_id"][unidade_id].get("simbolo_hashes")
    if not isinstance(pares, list) or not all(isinstance(par, dict) for par in pares):
        raise ErroPlanejamento(f"plano-mapeamento.json: simbolo_hashes inválido em {unidade_id}")
    if (simbolo, corpo_hash) not in {(par.get("simbolo"), par.get("hash")) for par in pares}:
        raise ErroPlanejamento(
            f"{rotulo} linha {numero}: {simbolo}@{corpo_hash} não pertence à unidade {unidade_id}"
        )
    return evento, avisos + avisos_idioma(evento, dominio)


def analisar_envelope(
    entradas: list[dict[str, Any]], ctx: dict[str, Any], cabecalho: dict[str, Any],
    dominio: dict[str, Any], rotulo: str,
) -> dict[str, Any]:
    """Valida todas as linhas e decide o que entra, por unidade.

    Junta **todos** os defeitos numa passada: parar no primeiro obrigava uma
    tentativa por defeito, e uma partição de 144 eventos com três erros custava
    três idas e voltas ao analista. A unidade é a menor coisa aplicada: ela foi
    lida junta e é julgada junta, então um evento ruim segura a unidade dele
    inteira, e só ela.
    """
    erros: list[dict[str, Any]] = []
    avisos: list[str] = []
    validos: list[tuple[int, dict[str, Any]]] = []
    rejeitadas: set[str] = set()
    sem_dono: list[int] = []
    vistos: dict[tuple[str, str], int] = {}
    for entrada in entradas:
        numero, bruto = entrada["linha"], entrada["objeto"]
        unidade = bruto.get("unidade_id") if isinstance(bruto, dict) else None
        if not isinstance(unidade, str) or not unidade.strip():
            achado = RE_UNIDADE_BRUTA.search(entrada["texto"])
            unidade = achado.group(1) if achado else None
        simbolo = bruto.get("simbolo") if isinstance(bruto, dict) else None
        try:
            if entrada["erro"]:
                raise ErroPlanejamento(f"{rotulo} linha {numero}: {entrada['erro']}")
            evento, avisos_evento = _validar_evento_envelope(
                bruto, numero, ctx, cabecalho, dominio, rotulo,
            )
            chave = (evento["simbolo"], evento["hash"])
            if chave in vistos:
                raise ErroPlanejamento(
                    f"{rotulo} linha {numero}: evento duplicado para "
                    f"{chave[0]}@{chave[1]} (primeira ocorrência na linha {vistos[chave]})"
                )
            vistos[chave] = numero
        except ErroPlanejamento as exc:
            erros.append({
                "linha": numero, "unidade_id": unidade,
                "simbolo": simbolo if isinstance(simbolo, str) else None,
                "erro": str(exc),
            })
            if unidade:
                rejeitadas.add(unidade)
            else:
                sem_dono.append(numero)
            continue
        avisos.extend(f"linha {numero}: {aviso}" for aviso in avisos_evento)
        validos.append((numero, evento))
    aplicaveis = [ev for _, ev in validos if ev["unidade_id"] not in rejeitadas]
    residuais = sorted(
        [e["linha"] for e in erros]
        + [numero for numero, ev in validos if ev["unidade_id"] in rejeitadas]
    )
    return {
        "aplicaveis": aplicaveis,
        "erros": erros,
        "avisos": avisos,
        "unidades_aplicadas": sorted({ev["unidade_id"] for ev in aplicaveis}),
        "unidades_rejeitadas": sorted(rejeitadas),
        "linhas_sem_unidade": sem_dono,
        "linhas_residuais": residuais,
    }


def aplicar_eventos_transacional(
    pasta: Path, caminho_envelope: Path, raiz: Path, somente_validar: bool = False,
) -> dict[str, Any]:
    """Valida o envelope inteiro e publica no overlay as unidades íntegras.

    As unidades com defeito ficam no próprio envelope, reescrito só com as
    linhas delas (texto original, para o analista corrigir no lugar), e o
    resumo lista cada erro. Nada aplicado deixa o envelope intacto.

    `somente_validar` é a mesma análise sem escrever nada e sem o lock: é o que
    o analista roda antes de entregar, e três partições validando ao mesmo
    tempo não podem disputar o lock exclusivo do overlay.
    """
    raiz = raiz.resolve()
    pasta = pasta.resolve()
    caminho_envelope = caminho_envelope.resolve()
    if not pasta.is_dir():
        raise ErroPlanejamento(f"diretório .harness ausente: {pasta}")
    cabecalho, linha_cabecalho, entradas = ler_envelope_linhas(caminho_envelope)
    dominio = carregar_dominio(pasta)
    # Nome curto quando o envelope está no lugar publicado: o caminho absoluto
    # repetido em cada erro empurrava a mensagem útil para fora da linha.
    rotulo = (
        caminho_envelope.name if caminho_envelope.parent == pasta else str(caminho_envelope)
    )

    def resumir(analise: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        return {
            "eventos": len(analise["aplicaveis"]),
            "unidades": len(analise["unidades_aplicadas"]),
            "eventos_rejeitados": len(analise["linhas_residuais"]),
            "unidades_rejeitadas": analise["unidades_rejeitadas"],
            "linhas_sem_unidade": analise["linhas_sem_unidade"],
            "erros": analise["erros"],
            "avisos": analise["avisos"],
            "campanha_id": cabecalho["campanha_id"],
            "geracao_catalogo": ctx["geracao_id"],
        }

    if somente_validar:
        ctx = _contexto_aplicacao(pasta, raiz, cabecalho)
        return resumir(analisar_envelope(entradas, ctx, cabecalho, dominio, rotulo), ctx)

    overlay = pasta / "mapa-semantico.jsonl"
    with BloqueioExclusivoPlanejamento(pasta):
        ctx = _contexto_aplicacao(pasta, raiz, cabecalho)
        ler_overlay(overlay, ctx["taxonomia"])
        analise = analisar_envelope(entradas, ctx, cabecalho, dominio, rotulo)
        resumo = resumir(analise, ctx)
        if not analise["aplicaveis"]:
            return resumo
        novo_overlay = ler_texto(overlay)
        for evento in analise["aplicaveis"]:
            novo_overlay = acrescentar_linha_jsonl(novo_overlay, evento)
        conteudos = {overlay: novo_overlay}
        validar_plano_publicacao(conteudos)
        validar_geracao_atual(
            ctx["catalogo_bruto"], raiz,
            "catalogo.json imediatamente antes de publicar eventos",
        )
        publicar_lote_atomico(conteudos)
        if analise["linhas_residuais"]:
            por_linha = {entrada["linha"]: entrada["texto"] for entrada in entradas}
            residual = "\n".join(
                [linha_cabecalho] + [por_linha[n] for n in analise["linhas_residuais"]]
            ) + "\n"
            # Sem validar_plano_publicacao: o residual carrega de propósito as
            # linhas quebradas, que é exatamente o que o analista vai corrigir.
            publicar_lote_atomico({caminho_envelope: residual})
        return resumo


def render_resultado_envelope(resumo: dict[str, Any], somente_validar: bool) -> str:
    """Relatório único para o orquestrador e para o analista: todos os erros juntos."""
    L: list[str] = []
    if somente_validar:
        L.append(
            f"validação: {resumo['eventos']} evento(s) em {resumo['unidades']} unidade(s) "
            f"aplicáveis · {resumo['eventos_rejeitados']} evento(s) com defeito ou retidos"
            f" · {len(resumo['erros'])} erro(s)"
        )
    else:
        L.append(
            f"eventos aplicados: {resumo['eventos']} evento(s), {resumo['unidades']} "
            f"unidade(s) · campanha {resumo['campanha_id']} · geração {resumo['geracao_catalogo']}"
        )
        if resumo["eventos_rejeitados"]:
            L.append(
                f"retidos no envelope para correção: {resumo['eventos_rejeitados']} evento(s) de "
                f"{len(resumo['unidades_rejeitadas'])} unidade(s)"
                + (f" e {len(resumo['linhas_sem_unidade'])} linha(s) sem unidade identificável"
                   if resumo["linhas_sem_unidade"] else "")
            )
    if resumo["erros"]:
        L.append("")
        L.append(f"erros ({len(resumo['erros'])}) — corrija todos antes de reenviar:")
        for erro in resumo["erros"]:
            L.append(f"  - {erro['erro']}")
    if resumo["avisos"]:
        L.append("")
        L.append(f"normalizações e avisos ({len(resumo['avisos'])}) — já aplicados, nada a corrigir:")
        L.extend(f"  - {aviso}" for aviso in resumo["avisos"][:60])
        if len(resumo["avisos"]) > 60:
            L.append(f"  … e mais {len(resumo['avisos']) - 60}")
    return "\n".join(L)


def reabrir_simbolo(pasta: Path, simbolo: str, raiz: Path) -> dict[str, Any]:
    """Devolve um símbolo já revisado à fila, pelo mesmo caminho transacional.

    Leitura parcial acontece: o analista declara no próprio resumo que só viu
    parte do corpo, e o símbolo fica `revisado=true` sem ter sido lido inteiro.
    Antes daqui não havia saída — `--aplicar-eventos` recusa símbolo fora da
    campanha corrente, e o overlay é append-only e proibido de edição manual.
    A reabertura é um evento como qualquer outro: mesmo arquivo, mesmo lock,
    mesma validação. Muda só `revisado`, que é o que decide a fila.
    """
    raiz = raiz.resolve()
    pasta = pasta.resolve()
    if not pasta.is_dir():
        raise ErroPlanejamento(f"diretório .harness ausente: {pasta}")
    overlay = pasta / "mapa-semantico.jsonl"
    with BloqueioExclusivoPlanejamento(pasta):
        catalogo_bruto = ler_json(pasta / "catalogo.json")
        if not isinstance(catalogo_bruto, dict):
            raise ErroPlanejamento("catalogo.json deve conter um objeto")
        catalogo, _ = normalizar_catalogo(catalogo_bruto)
        validar_geracao_atual(
            catalogo_bruto, raiz, "catalogo.json na reabertura de símbolo",
        )
        plano = ler_json(pasta / "plano-mapeamento.json")
        if not isinstance(plano, dict) or plano.get("schema_version") != SCHEMA:
            raise ErroPlanejamento("plano-mapeamento.json deve estar no schema 2")
        taxonomia = (plano.get("taxonomia") or {}).get("id")
        if not isinstance(taxonomia, str) or not taxonomia.strip():
            raise ErroPlanejamento("plano-mapeamento.json: taxonomia.id ausente")
        eventos, _ = ler_overlay(overlay, taxonomia)

        no = {n["id"]: n for n in catalogo["nos"]}.get(simbolo)
        if no is None:
            raise ErroPlanejamento(
                f"--reabrir: {simbolo} não está no catálogo atual; confira o "
                "símbolo qualificado exatamente como o mapa o publica"
            )
        ultimo = None
        for evento in eventos:
            if evento["simbolo"] == simbolo and evento["hash"] == no["hash"]:
                ultimo = evento
        if ultimo is None:
            raise ErroPlanejamento(
                f"--reabrir: não há evento de overlay para {simbolo}@{no['hash']}; "
                "sem leitura registrada no hash atual não há o que reabrir"
            )
        if not ultimo["revisado"]:
            raise ErroPlanejamento(
                f"--reabrir: {simbolo} já está com revisado=false, ou seja, já "
                "está na fila"
            )
        quando = agora()
        novo = {
            campo: copy.deepcopy(ultimo[campo])
            for campo in (
                "tipo", "simbolo", "hash", "taxonomia", "classe", "risco",
                "ambiguidade", "impacto", "confianca", "tier", "evidencias",
                "resumo",
            )
        }
        # A provenance da campanha antiga não é reaproveitada: este evento não
        # veio de partição nenhuma, e herdar `campanha_id`/`unidade_id` faria o
        # overlay afirmar leitura que não houve. `modelo` e o par de
        # escalonamento saem pelo mesmo motivo.
        novo["origem"] = "reabertura-manual"
        novo["quando"] = quando
        novo["geracao_catalogo"] = catalogo["geracao"]["id"]
        novo["revisado"] = False
        novo["evidencias"] = list(novo["evidencias"]) + [
            f"reabertura: leitura anterior devolvida à fila em {quando} "
            f"(origem anterior {ultimo['origem']})"
        ]
        novo = validar_evento_overlay(novo, 1, taxonomia, origem="--reabrir")

        conteudos = {overlay: acrescentar_linha_jsonl(ler_texto(overlay), novo)}
        validar_plano_publicacao(conteudos)
        validar_geracao_atual(
            catalogo_bruto, raiz,
            "catalogo.json imediatamente antes de publicar a reabertura",
        )
        publicar_lote_atomico(conteudos)
        return {
            "simbolo": simbolo,
            "hash": no["hash"],
            "tier": novo["tier"],
            "origem_anterior": ultimo["origem"],
        }


def parsear_anotacoes(texto: str) -> dict[str, str]:
    resultado: dict[str, str] = {}
    for linha in texto.splitlines():
        achado = re.match(r"^\s*-\s*`([^`]+)`\s*[—-]+\s*(.*)$", linha)
        if achado:
            resultado[achado.group(1).strip()] = achado.group(2).strip()
    return resultado


def parsear_blocos(texto: str) -> dict[str, str]:
    partes = re.split(r"^##\s+(.+?)\s*$", texto, flags=re.MULTILINE)
    resultado: dict[str, str] = {}
    for indice in range(1, len(partes), 2):
        cabecalho = partes[indice].strip()
        corpo = partes[indice + 1].strip() if indice + 1 < len(partes) else ""
        simbolos = re.findall(r"`([^`]+)`", cabecalho)
        chave = simbolos[-1] if simbolos else cabecalho
        resultado[chave] = corpo
    return resultado


def documentos(pasta: Path) -> dict[str, Any]:
    anotacoes = parsear_anotacoes(ler_texto(pasta / "anotacoes.md"))
    regras = parsear_blocos(ler_texto(pasta / "regras.md"))
    fluxos = parsear_blocos(ler_texto(pasta / "fluxos-e2e.md"))
    estado = ler_json(pasta / "estado-docs.json", obrigatorio=False)
    if not isinstance(estado, dict):
        estado = {}
    confiaveis_anot = {
        simbolo for simbolo, texto in anotacoes.items() if not MARCADORES_INCERTOS.search(texto)
    }
    confiaveis_regras = {
        simbolo for simbolo, texto in regras.items() if texto and not MARCADORES_INCERTOS.search(texto)
    }
    fluxos_lidos: set[str] = set()
    for chave, corpo in fluxos.items():
        if re.search(r"^confianca:\s*(?:lido|humano)\s*$", corpo, re.MULTILINE):
            fluxos_lidos.add(chave)
            fluxos_lidos.update(re.findall(r"`([^`]+)`", chave + "\n" + corpo))
    return {
        "anotacoes": anotacoes,
        "regras": regras,
        "fluxos": fluxos,
        "estado": estado,
        "anotacoes_confiaveis": confiaveis_anot,
        "regras_confiaveis": confiaveis_regras,
        "fluxos_lidos": fluxos_lidos,
    }


def indice_grafo(catalogo: dict[str, Any]) -> dict[str, Any]:
    ids = {n["id"] for n in catalogo["nos"]}
    entrada: defaultdict[str, int] = defaultdict(int)
    saida: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    filhos: defaultdict[str, list[str]] = defaultdict(list)
    formas: Counter[str] = Counter()
    por_arquivo: defaultdict[str, list[str]] = defaultdict(list)
    for no in catalogo["nos"]:
        por_arquivo[no["arquivo"]].append(no["id"])
        if no.get("forma"):
            formas[str(no["forma"])] += 1
        dono = no.get("dono")
        if isinstance(dono, str) and dono:
            filhos[dono].append(no["id"])
        elif not eh_identidade_assinada(no) and "." in no["id"]:
            filhos[no["id"].rsplit(".", 1)[0]].append(no["id"])
    for aresta in catalogo["arestas"]:
        saida[aresta["de"]].append(aresta)
        if aresta["para"] in ids:
            entrada[aresta["para"]] += 1
    return {
        "entrada": entrada, "saida": saida, "filhos": filhos,
        "formas": formas, "por_arquivo": por_arquivo,
        "nos_por_id": {no["id"]: no for no in catalogo["nos"]},
    }


def nivel_por_valor(valor: int, medio: int, alto: int) -> str:
    if valor >= alto:
        return "alto"
    if valor >= medio:
        return "medio"
    return "baixo"


def dominio_de(no: dict[str, Any]) -> str:
    arquivo = str(no.get("arquivo", "")).replace("\\", "/")
    partes = [p for p in arquivo.split("/") if p]
    if len(partes) >= 2:
        return "/".join(partes[:2]).lower()
    simbolo = no["id"].split(".")
    return ".".join(simbolo[:2]).lower() if len(simbolo) >= 2 else simbolo[0].lower()


def sinais_teste(no: dict[str, Any]) -> tuple[bool, bool, bool, list[str]]:
    """Projeta o sinal de teste publicado pelo extrator sem inferir regra pelo nome."""
    teste = no.get("teste")
    if not isinstance(teste, dict):
        return False, False, False, []
    marcadores = teste.get("marcadores")
    if not isinstance(marcadores, list):
        marcadores = []
    marcadores = [str(item) for item in marcadores if str(item).strip()]
    eh_teste = bool(teste.get("arquivo") or marcadores)
    comportamental = eh_teste and bool(teste.get("comportamental"))
    scaffolding = eh_teste and bool(teste.get("scaffolding")) and not comportamental
    return eh_teste, comportamental, scaffolding, marcadores


def _valor_semantico_relevante(valor: Any) -> bool:
    if valor is None or valor is False:
        return False
    if isinstance(valor, str):
        return bool(valor.strip())
    if isinstance(valor, (list, tuple, set, dict)):
        return bool(valor)
    return True


def _metadados_estruturais_relevantes(no: dict[str, Any]) -> list[str]:
    relevantes = []
    for campo in (
        "default", "initializer", "optional", "nullable", "nullability",
        "decorators", "atributos", "attributes",
    ):
        if campo not in no:
            continue
        valor = no[campo]
        relevante = (
            valor is not None and (not isinstance(valor, str) or bool(valor.strip()))
            if campo in {"default", "initializer"}
            else _valor_semantico_relevante(valor)
        )
        if relevante:
            relevantes.append(campo)
    tipo = no.get("tipo")
    if isinstance(tipo, str) and (
        "?" in tipo or re.search(
            r"\b(?:Nullable|Optional)\s*[<\[]|\b(?:None|null|undefined)\b",
            tipo, re.IGNORECASE,
        )
    ):
        relevantes.append("nullability:tipo")
    parametros = no.get("parametros")
    if isinstance(parametros, list):
        for parametro in parametros:
            if not isinstance(parametro, dict):
                continue
            if "default" in parametro:
                valor_default = parametro["default"]
                if valor_default is not None and (
                    not isinstance(valor_default, str) or bool(valor_default.strip())
                ):
                    relevantes.append("parametros.default")
            if parametro.get("opcional") is True or parametro.get("optional") is True:
                relevantes.append("parametros.optional")
            tipo_parametro = parametro.get("tipo")
            if isinstance(tipo_parametro, str) and (
                "?" in tipo_parametro or re.search(
                    r"\b(?:Nullable|Optional)\s*[<\[]|\b(?:None|null|undefined)\b",
                    tipo_parametro, re.IGNORECASE,
                )
            ):
                relevantes.append("parametros.nullability")
    return sorted(set(relevantes))


def _metricas_tem_execucao(metricas: dict[str, Any]) -> bool:
    return bool(
        metricas["condicionais"]
        or metricas["loops"]
        or metricas["excecoes"]
        or metricas["throws"]
        or metricas["calculos"]
        or metricas["operadores"]
        or metricas["operadores_booleanos"]
        or metricas["chamadas"]
        or metricas["awaits"]
        or metricas["yields"]
        or metricas["atribuicoes"]
        or metricas["side_effects"]["http"]
        or metricas["side_effects"]["outros"]
    )


def _descendentes_no(simbolo: str, grafo: dict[str, Any]) -> list[dict[str, Any]]:
    resultado: list[dict[str, Any]] = []
    vistos: set[str] = set()
    pilha = list(reversed(sorted(grafo["filhos"].get(simbolo, []))))
    while pilha:
        atual = pilha.pop()
        if atual in vistos:
            continue
        vistos.add(atual)
        no = grafo["nos_por_id"].get(atual)
        if no is not None:
            resultado.append(no)
        pilha.extend(reversed(sorted(grafo["filhos"].get(atual, []))))
    return resultado


def _eh_declarativo_puro(no: dict[str, Any]) -> bool:
    metricas = no["metricas_ast"]
    return bool(
        metricas["declarativo"]
        and not metricas["tem_corpo"]
        and (
            no["kind"].lower() in TIPOS_MEMBRO_DECLARATIVO
            or no["kind"].lower() in TIPOS_ESTRUTURA
            or no["kind"].lower() in {"metodo", "construtor", "indexer"}
        )
    )


def _eh_construtor_somente_di(no: dict[str, Any]) -> bool:
    return no["kind"].lower() == "construtor" and no.get("somente_di") is True


def _estrutura_no_sem_execucao(no: dict[str, Any]) -> bool:
    metricas = no["metricas_ast"]
    hard_behavior = bool(
        metricas["condicionais"]
        or metricas["loops"]
        or metricas["excecoes"]
        or metricas["throws"]
        or metricas["awaits"]
        or metricas["yields"]
        or metricas["side_effects"]["http"]
        or metricas["side_effects"]["outros"]
    )
    if hard_behavior:
        return False
    kind = no["kind"].lower()
    if kind not in TIPOS_CONTAINER and not _eh_declarativo_puro(no):
        return False
    metadados = _metadados_estruturais_relevantes(no)
    comportamento_declarativo = bool(
        metricas["calculos"] or metricas["operadores"]
        or metricas["operadores_booleanos"] or metricas["chamadas"]
        or metricas["atribuicoes"]
    )
    return not comportamento_declarativo or bool(metadados)


def _estrutura_sem_execucao(
    no: dict[str, Any], descendentes: list[dict[str, Any]],
) -> bool:
    if not _estrutura_no_sem_execucao(no):
        return False
    for filho in descendentes:
        if _eh_construtor_somente_di(filho):
            continue
        if _estrutura_no_sem_execucao(filho):
            continue
        return False
    return True


def _resumo_metricas(prefixo: str, metricas: dict[str, Any]) -> str:
    side = metricas["side_effects"]
    return (
        f"{prefixo}: condicionais={metricas['condicionais']}, loops={metricas['loops']}, "
        f"throws={metricas['throws']}, calculos={metricas['calculos']}, "
        f"chamadas={metricas['chamadas']}, awaits={metricas['awaits']}, "
        f"yields={metricas['yields']}, atribuicoes={metricas['atribuicoes']}, "
        f"side_effects=http:{side['http']}/outros:{side['outros']}, "
        f"origem={metricas['origem']}"
    )


_METRICAS_COMPORTAMENTO = (
    "condicionais", "loops", "excecoes", "throws", "calculos",
    "operadores_booleanos", "chamadas", "awaits", "yields", "atribuicoes",
)


def _metricas_inertes(metricas: Any) -> bool:
    """Verdadeiro quando nenhuma métrica indica comportamento executável."""
    if not isinstance(metricas, dict):
        return False
    if any(int(metricas.get(chave) or 0) for chave in _METRICAS_COMPORTAMENTO):
        return False
    efeitos = metricas.get("side_effects") or {}
    return not (int(efeitos.get("http") or 0) or int(efeitos.get("outros") or 0))


# Um inicializador é uma atribuição e, quando constrói valor, também uma chamada.
# `= 1` e `= new(...)` caem nas duas métricas sem existir comportamento algum.
_METRICAS_COMPORTAMENTO_SEM_INITIALIZER = tuple(
    chave for chave in _METRICAS_COMPORTAMENTO
    if chave not in ("chamadas", "atribuicoes")
)


def _metricas_inertes_declarativas(metricas: Any) -> bool:
    """Inércia para membro declarativo sem corpo.

    Só é chamada depois de `tem_corpo` falso e `declarativo` verdadeiro. Nesse
    ponto não existe corpo executável, então `chamadas` e `atribuicoes` só podem
    vir do inicializador — que é dado, não comportamento. É a mesma tolerância
    que `_estrutura_no_sem_execucao` já aplica quando há metadado; aqui ela
    apenas deixa de discordar dela.

    Todas as outras métricas continuam bloqueando, inclusive side effects: um
    inicializador que chame rede ou mute estado externo permanece na fila.
    """
    if not isinstance(metricas, dict):
        return False
    if any(
        int(metricas.get(chave) or 0)
        for chave in _METRICAS_COMPORTAMENTO_SEM_INITIALIZER
    ):
        return False
    efeitos = metricas.get("side_effects") or {}
    return not (int(efeitos.get("http") or 0) or int(efeitos.get("outros") or 0))


def _pode_materializar_estrutural(
    no: dict[str, Any], metricas_local: Any, metricas_filhos: Any,
    eh_container: bool, saude_parse: Any, risco: str, impacto: str,
    classe: str = "",
) -> bool:
    """Guardas da poda determinística; qualquer dúvida mantém o símbolo na fila.

    1. sem corpo e declarativo; as métricas locais podem conter apenas o
       inicializador, nunca comportamento (ver `_metricas_inertes_declarativas`);
    2. container só entra se o agregado dos filhos for inerte pelo critério
       estrito, senão a poda cegaria comportamento que vive nos membros;
    3. parse suspeito nunca é materializado;
    4. risco alto nunca é materializado, porque é onde errar custa mais caro.
       Impacto alto, por outro lado, **não** bloqueia: impacto é grau de entrada,
       isto é, quantos símbolos apontam para este. Popularidade não é
       comportamento. Um símbolo sem corpo não tem comportamento próprio a
       cegar; o contexto de uso vive em quem o consome, e se a mesma entidade
       significasse coisas diferentes entre consumidores isso seria quebra de
       SRP no código, não lacuna do mapa;
    5. `classe=regra` nunca é materializado: mesmo sem comportamento local, é
       onde errar custa mais caro, então a leitura continua paga.
    """
    if not isinstance(metricas_local, dict):
        return False
    if metricas_local.get("tem_corpo") or not metricas_local.get("declarativo"):
        return False
    if not _metricas_inertes_declarativas(metricas_local):
        return False
    if eh_container and not _metricas_inertes(metricas_filhos):
        return False
    if isinstance(saude_parse, dict) and saude_parse.get("ok") is False:
        return False
    # `impacto` permanece na assinatura por compatibilidade das chamadas, mas
    # deliberadamente não bloqueia: ver item 4 do docstring.
    if risco == "alto":
        return False
    if classe == "regra":
        return False
    return True


def _resumo_estrutural(no: dict[str, Any]) -> str:
    """Descreve o contrato declarativo a partir do que o extrator já provou.

    Carrega tipo, nullability, default, opcionalidade, acessores e atributos:
    é onde vive o contrato de DTO, e é o que `/reuso` precisa para avaliar
    mudança de contrato. Nunca afirma significado de negócio.
    """
    partes: list[str] = []
    kind = str(no.get("kind") or "símbolo")
    nome = str(no.get("nome") or str(no.get("id", "")).rsplit(".", 1)[-1])
    dono = no.get("dono")
    cabeca = f"{kind} `{nome}`"
    if isinstance(dono, str) and dono.strip():
        cabeca += f" de `{dono}`"
    partes.append(cabeca)
    tipo = no.get("tipo")
    if isinstance(tipo, str) and tipo.strip():
        partes.append(f"tipo {tipo.strip()}")
    if no.get("optional") is True:
        partes.append("opcional")
    if no.get("readonly") is True:
        partes.append("somente leitura")
    if no.get("parameter_property") is True:
        partes.append("propriedade de parâmetro")
    for campo, rotulo in (("default", "default"), ("initializer", "inicializador")):
        valor = no.get(campo)
        if isinstance(valor, str) and valor.strip():
            # O inicializador chega com a indentação e as quebras de linha do
            # código-fonte. Sem colapsar o espaço em branco, o truncamento se
            # gasta em recuo: `new(\n            Score...` consumia 60
            # caracteres para revelar quase nada. Compactado, o mesmo limite
            # alcança os argumentos, que é onde vive o contrato do membro.
            # Corta antes de dividir: `split()` num inicializador de vários KB
            # alocaria a lista inteira de palavras para depois jogar quase tudo
            # fora. 600 caracteres de folga já cobrem os 160 finais.
            compacto = " ".join(valor[:600].split())
            partes.append(f"{rotulo} {compacto[:160]}")
            break
    for campo, rotulo in (
        ("accessors", "acessores"), ("decorators", "decorators"),
        ("atributos", "atributos"), ("modifiers", "modificadores"),
    ):
        valores = no.get(campo)
        if isinstance(valores, list) and valores:
            itens = ", ".join(str(v)[:40] for v in valores[:4])
            partes.append(f"{rotulo} [{itens}]")
    texto = "Estrutural (determinístico): " + " · ".join(partes)
    return texto[:400]


def classificar(no: dict[str, Any], grafo: dict[str, Any], docs: dict[str, Any]) -> dict[str, Any]:
    simbolo = no["id"]
    nome = str(no.get("nome") or simbolo.split(".")[-1])
    kind = no["kind"].lower()
    metricas_local = no["metricas_ast"]
    eh_container = kind in TIPOS_CONTAINER
    metricas_filhos = (
        no.get("metricas_ast_agregadas_dos_filhos", metricas_ast_vazias())
        if eh_container else metricas_ast_vazias()
    )
    metricas_avaliadas = somar_metricas_ast(
        [metricas_local, metricas_filhos] if eh_container else [metricas_local]
    )
    descendentes = _descendentes_no(simbolo, grafo) if eh_container else []
    estrutura_pura = _estrutura_sem_execucao(no, descendentes)
    somente_di = _eh_construtor_somente_di(no)
    participantes_estrutura = [no, *descendentes] if estrutura_pura else [no]
    metadados_estrutura = sorted({
        campo
        for participante in participantes_estrutura
        for campo in _metadados_estruturais_relevantes(participante)
    })

    condicionais = metricas_avaliadas["condicionais"]
    loops = metricas_avaliadas["loops"]
    calculos = metricas_avaliadas["calculos"]
    operadores = metricas_avaliadas["operadores"]
    excecoes = metricas_avaliadas["excecoes"]
    throws = metricas_avaliadas["throws"]
    chamadas = metricas_avaliadas["chamadas"]
    awaits = metricas_avaliadas["awaits"]
    yields = metricas_avaliadas["yields"]
    atribuicoes = metricas_avaliadas["atribuicoes"]
    efeitos_http = metricas_avaliadas["side_effects"]["http"]
    efeitos_outros = metricas_avaliadas["side_effects"]["outros"]
    tam = int(no.get("tam") or 0)
    grau = max(int(no.get("grau_entrada") or 0), grafo["entrada"].get(simbolo, 0))
    saidas = grafo["saida"].get(simbolo, [])
    tipos_saida = {aresta["tipo"] for aresta in saidas}
    alvos_saida = " ".join(aresta["para"] for aresta in saidas)
    filhos = grafo["filhos"].get(simbolo, [])
    filhos_impactantes = [
        grafo["nos_por_id"][filho]
        for filho in filhos
        if filho in grafo["nos_por_id"]
        and not _eh_construtor_somente_di(grafo["nos_por_id"][filho])
        and not _estrutura_no_sem_execucao(grafo["nos_por_id"][filho])
    ]
    forma_repetida = bool(
        no.get("forma") and grafo["formas"].get(str(no["forma"]), 0) > 1
    )
    tem_doc = simbolo in docs["anotacoes_confiaveis"] or simbolo in docs["regras_confiaveis"]
    eh_teste, teste_comportamental, teste_scaffolding, marcadores_teste = sinais_teste(no)
    saude_parse = copy.deepcopy(no["saude_parse"])
    parse_suspeito = saude_parse["estado"] == "suspeito"

    evidencias: list[str] = [
        "parse:estado=" + saude_parse["estado"]
        + f", fontes={len(saude_parse['arquivos'])}"
        + (
            ", suspeitas=" + ",".join(saude_parse["fontes_suspeitas"])
            if saude_parse["fontes_suspeitas"] else ""
        ),
        _resumo_metricas("ast.local", metricas_local),
    ]
    if eh_container:
        evidencias.append(_resumo_metricas("ast.filhos", metricas_filhos))
    evidencias.append(
        f"estrutura:kind={kind}, container={str(eh_container).lower()}, "
        f"declarativo={str(_eh_declarativo_puro(no)).lower()}, "
        f"pura={str(estrutura_pura).lower()}, somente_di={str(somente_di).lower()}"
    )
    if metadados_estrutura:
        evidencias.append(
            "estrutura:metadados-semanticos=" + ",".join(metadados_estrutura)
        )
    if forma_repetida:
        evidencias.append("estrutura:forma-sintatica-repetida")
    if tem_doc:
        evidencias.append("estrutura:documentacao-confiavel-referencia-o-simbolo")
    if eh_teste:
        papel_teste = "contrato-executavel" if teste_comportamental else (
            "scaffolding" if teste_scaffolding else "teste-a-confirmar"
        )
        marcador = ", marcadores=" + ",".join(marcadores_teste[:8]) if marcadores_teste else ""
        evidencias.append(f"estrutura:teste={papel_teste}{marcador}")

    nome_regra = bool(re.search(
        r"valid|calcul|prec|tax|saldo|limite|eleg|permit|regra|policy|decid|liquid|aprova|rejeita",
        nome, re.IGNORECASE,
    ))
    nome_transformacao = bool(re.search(
        r"mapper|mapping|convert|transform|serializ|normaliz|adapt|project|traduz",
        nome, re.IGNORECASE,
    ))
    nome_estado = bool(re.search(
        r"entity|entidade|aggregate|agregado|state|estado|context$|model$",
        nome, re.IGNORECASE,
    ))
    nome_auxiliar = bool(re.search(
        r"helper|util|extension|factory|builder|wrapper|constant|constants",
        nome, re.IGNORECASE,
    ))
    nome_integracao = bool(re.search(
        r"(?:ApiClient|HttpClient|RestClient|SoapClient|ExternalClient|Gateway|Integracao|Integration|Adapter|Repository|Repositorio|Consumer|Producer)$",
        nome, re.IGNORECASE,
    ))
    controle = condicionais + loops
    regra_observada = bool(
        not estrutura_pura and (
            controle or calculos or throws or kind == "validacao"
            or no.get("transversal") == "validacao" or teste_comportamental
        )
    )
    integracao_observada = bool(
        efeitos_http or "http" in tipos_saida or "http-casada" in tipos_saida
        or re.search(r"https?://|queue|topic|fila|topico", alvos_saida, re.IGNORECASE)
    )
    integracao_sugerida = kind in TIPOS_INTEGRACAO or nome_integracao
    estrutura_sugerida = kind in TIPOS_ESTRUTURA or bool(re.search(
        r"(?:Dto|Request|Response|Command|Query|Event|Message|Options|Config)$", nome
    ))
    trivial = not _metricas_tem_execucao(metricas_avaliadas) and tam <= 180

    candidatos: set[str] = set()
    if regra_observada or nome_regra:
        candidatos.add("regra")
    if estrutura_sugerida:
        candidatos.add("estrutura")
    if integracao_observada or integracao_sugerida:
        candidatos.add("integracao")
    if nome_transformacao or no.get("transversal") in {"mapeamento", "conversor"}:
        candidatos.add("transformacao")
    if nome_estado and kind not in {"interface", "contrato"}:
        candidatos.add("estado")
    if kind in TIPOS_ORQUESTRACAO or no.get("transversal") in {
        "pipeline", "middleware", "filtro", "job", "excecao", "autorizacao",
        "interceptor",
    }:
        candidatos.add("orquestracao")
    if teste_scaffolding or nome_auxiliar or (
        kind in {"funcao", "metodo", "classe"} and trivial
    ):
        candidatos.add("auxiliar")
    if kind in {"modulo", "module"} and trivial and not filhos:
        candidatos.add("ruido")

    if regra_observada:
        classe = "regra"
    elif integracao_observada or integracao_sugerida:
        classe = "integracao"
    elif nome_transformacao or no.get("transversal") in {"mapeamento", "conversor"}:
        classe = "transformacao"
    elif kind in TIPOS_ORQUESTRACAO or no.get("transversal") in {
        "pipeline", "middleware", "filtro", "job", "excecao", "autorizacao",
        "interceptor",
    }:
        classe = "orquestracao"
    elif nome_estado and kind not in {"interface", "contrato"}:
        classe = "estado"
    elif estrutura_sugerida:
        classe = "estrutura"
    elif teste_scaffolding or nome_auxiliar or (
        kind in {"funcao", "metodo", "classe"} and trivial
    ):
        classe = "auxiliar"
    elif kind in {"modulo", "module"} and trivial and not filhos:
        classe = "ruido"
    elif nome_regra:
        classe = "regra"
    else:
        classe = "desconhecido"

    impacto_valor = grau + len(filhos_impactantes) + len(saidas)
    if kind in {"endpoint", "mensageria", "entrypoint"}:
        impacto_valor += 3
    if no.get("transversal"):
        impacto_valor += 6
    impacto = nivel_por_valor(impacto_valor, 3, 8)
    evidencias.append(
        f"grafo:entrada={grau}, saidas={len(saidas)}, filhos={len(filhos)}, "
        f"filhos_impactantes={len(filhos_impactantes)}, "
        f"impacto_valor={impacto_valor}, impacto={impacto}"
    )
    if no.get("transversal"):
        evidencias.append(f"grafo:transversal={no['transversal']}")

    ambiguidade_valor = len(candidatos)
    if classe == "desconhecido":
        ambiguidade_valor += 3
    if tam == 0:
        ambiguidade_valor += 1
    if estrutura_pura:
        ambiguidade_valor = max(0, ambiguidade_valor - 1)
    ambiguidade = nivel_por_valor(ambiguidade_valor, 2, 4)

    atribuicao_estado = bool(
        atribuicoes and not estrutura_pura and not somente_di
    )
    getter_calculado = bool(
        "get" in no.get("accessors", [])
        and (calculos or operadores or chamadas or controle)
    )
    validacao_ou_throw = bool(
        throws or kind == "validacao" or no.get("transversal") == "validacao"
    )
    comportamento_ast = bool(
        not estrutura_pura and not somente_di and (
            getter_calculado or validacao_ou_throw or controle or excecoes
            or efeitos_http or efeitos_outros or awaits or yields
            or atribuicao_estado or calculos or chamadas
        )
    )

    risco_valor = 0
    risco_valor += min(controle, 4)
    risco_valor += 3 if validacao_ou_throw else 0
    risco_valor += 2 if (efeitos_http or efeitos_outros) else 0
    risco_valor += 1 if (awaits or yields) else 0
    risco_valor += 1 if atribuicao_estado else 0
    risco_valor += 1 if calculos else 0
    risco_valor += 2 if integracao_observada else 0
    risco_valor += 2 if metricas_avaliadas["complexidade_ciclomatica"] >= 5 else 0
    risco_valor += 2 if impacto == "alto" else 1 if impacto == "medio" else 0
    risco_valor += 1 if parse_suspeito else 0
    risco = nivel_por_valor(risco_valor, 2, 6)

    materializado = False
    if parse_suspeito:
        piso_tier = "forte" if risco == "alto" or impacto == "alto" else "medio"
        tier = piso_tier
        motivo_tier = (
            f"parse suspeito impõe piso {piso_tier}; risco={risco}, impacto={impacto}"
        )
    elif teste_comportamental or comportamento_ast:
        piso_tier = "forte" if risco == "alto" or impacto == "alto" else "medio"
        tier = piso_tier
        origem_piso = "teste comportamental" if teste_comportamental else "comportamento AST"
        motivo_tier = (
            f"{origem_piso} impõe piso {piso_tier}; risco={risco}, impacto={impacto}"
        )
    elif somente_di and impacto == "baixo":
        piso_tier = "deterministico"
        tier = "deterministico"
        motivo_tier = "construtor somente_di íntegro e de baixo impacto"
    elif somente_di:
        piso_tier = "medio" if impacto == "alto" else "economico"
        tier = piso_tier
        motivo_tier = (
            f"construtor somente_di íntegro, mas impacto {impacto} impede resolução determinística"
        )
    elif estrutura_pura:
        # A ordem das ramificações é preservada; o que muda é que leitura
        # econômica só é paga quando a estrutura não descreve o contrato.
        pode_materializar = _pode_materializar_estrutural(
            no, metricas_local, metricas_filhos, eh_container, saude_parse,
            risco, impacto, classe,
        )
        if metadados_estrutura:
            piso_tier = "economico"
            if pode_materializar:
                tier = "deterministico"
                materializado = True
                motivo_tier = (
                    "metadado declarativo integralmente conhecido pelo extrator: "
                    "descrição materializada sem leitura de modelo"
                )
            else:
                tier = "economico"
                motivo_tier = (
                    "estrutura declarativa com metadado/default/nullability/optionalidade/"
                    "decorator/atributo/initializer relevante"
                )
        elif impacto == "baixo":
            piso_tier = "deterministico"
            tier = "deterministico"
            motivo_tier = "estrutura/container/membro declarativo puro, íntegro e de baixo impacto"
        elif impacto == "medio":
            piso_tier = "economico"
            if pode_materializar:
                tier = "deterministico"
                materializado = True
                motivo_tier = (
                    "estrutura pura de impacto médio sem comportamento: "
                    "descrição materializada sem leitura de modelo"
                )
            else:
                tier = "economico"
                motivo_tier = "estrutura pura com impacto médio requer revisão econômica"
        else:
            # Impacto alto aqui é apenas grau de entrada. Se o extrator já
            # provou que o símbolo é declarativo inerte, o contrato está
            # inteiro no parser e não existe corpo para ler: materializa em vez
            # de pagar leitura por popularidade.
            piso_tier = "medio"
            if pode_materializar:
                tier = "deterministico"
                materializado = True
                motivo_tier = (
                    "estrutura pura de alto impacto sem comportamento: "
                    "descrição materializada sem leitura de modelo"
                )
            else:
                tier = "medio"
                motivo_tier = (
                    "estrutura pura de alto impacto com contrato não "
                    "integralmente extraído pelo parser requer leitura"
                )
    elif teste_scaffolding:
        piso_tier = "economico"
        tier = "economico"
        motivo_tier = "scaffolding de teste requer leitura econômica"
    elif eh_teste:
        piso_tier = "medio"
        tier = "medio"
        motivo_tier = "teste sem contrato comportamental inequívoco requer Sonnet"
    elif impacto == "alto" or risco == "alto":
        piso_tier = "medio"
        tier = "medio"
        motivo_tier = "alto risco/impacto sem piso comportamental requer Sonnet"
    else:
        piso_tier = "deterministico"
        # O piso já disse que nada aqui exige modelo. Se o símbolo é declarativo
        # inerte, a estrutura extraída descreve o contrato por inteiro e a
        # anotação é materializada sem gastar leitura.
        if _pode_materializar_estrutural(
            no, metricas_local, metricas_filhos, eh_container, saude_parse,
            risco, impacto, classe,
        ):
            tier = "deterministico"
            materializado = True
            motivo_tier = (
                "declarativo sem comportamento: descrição materializada da estrutura"
            )
        else:
            tier = "economico"
            motivo_tier = "símbolo não trivial sem comportamento de piso requer leitura econômica"

    evidencias.append(f"tier:{tier} — {motivo_tier}")
    resumo_materializado = ""
    estado = "deterministico" if tier == "deterministico" else "pendente"
    if tem_doc:
        estado = "documentado" if tier == "deterministico" else "revisao-pendente"
    if materializado:
        # Estado próprio: sai da fila de modelo sem se passar por `revisado`.
        estado = "estrutural"
        resumo_materializado = _resumo_estrutural(no)
        evidencias.append(f"estrutura:materializado — {resumo_materializado}")
    pesos_tier = {"forte": 4000, "medio": 3000, "economico": 2000, "deterministico": 1000}
    pesos_nivel = {"alto": 300, "medio": 150, "baixo": 0}
    pontuacao = (
        pesos_tier[tier] + pesos_nivel[risco] + pesos_nivel[ambiguidade]
        + pesos_nivel[impacto] + min(tam // 50, 100) + min(grau * 5, 100)
    )
    return {
        "classe": classe,
        "tier": tier,
        "piso_tier": piso_tier,
        "motivo_piso_tecnico": motivo_tier,
        "motivo_tier": motivo_tier,
        "risco": risco,
        "ambiguidade": ambiguidade,
        "impacto": impacto,
        "confianca": "deterministico",
        "origem": "materializacao-estrutural" if materializado else "heuristica-ast",
        "estado": estado,
        "evidencias": evidencias,
        "evidencias_tecnicas": list(evidencias),
        "resumo": (
            resumo_materializado if materializado
            else f"Triagem determinística AST-first: {classe}; requer tier {tier}."
        ),
        "pontuacao": pontuacao,
        "dominio": dominio_de(no),
        "saude_parse": saude_parse,
        "metricas_ast_local": copy.deepcopy(metricas_local),
        "metricas_ast_filhos": copy.deepcopy(metricas_filhos) if eh_container else None,
    }


def aplicar_heranca_por_hash(
    catalogo: dict[str, Any], itens: list[dict[str, Any]], avisos: list[str],
) -> int:
    """Herda comportamento de exemplar já lido quando o corpo é idêntico.

    Vale somente para grupo de clones cujo `identicos` é verdadeiro, isto é,
    todos os membros compartilham o mesmo hash de corpo. Ler um deles é ler os
    outros — isso é fato, não inferência. A herança afirma **comportamento**;
    contexto próprio não é afirmado, porque o mesmo corpo pode viver em donos
    diferentes. Se o corpo do exemplar mudar, o hash muda e a herança cai
    sozinha na geração seguinte.
    """
    clones = catalogo.get("clones") or []
    if not clones:
        return 0
    itens_por_id = {item["simbolo"]: item for item in itens}
    herdados = 0
    for grupo in clones:
        if not isinstance(grupo, dict) or grupo.get("identicos") is not True:
            continue
        exemplar_id = grupo.get("exemplar")
        exemplar = itens_por_id.get(exemplar_id) if isinstance(exemplar_id, str) else None
        if exemplar is None or exemplar.get("estado") != "revisado":
            continue
        hash_exemplar = exemplar.get("hash")
        if not isinstance(hash_exemplar, str) or not hash_exemplar:
            continue
        for membro_id in grupo.get("membros", []):
            if membro_id == exemplar_id:
                continue
            item = itens_por_id.get(membro_id)
            if item is None or item.get("hash") != hash_exemplar:
                continue
            if item.get("estado") in {"revisado", "reclassificado-pendente", "herdado"}:
                continue
            item["estado"] = "herdado"
            item["herdado_de"] = f"{exemplar_id}@{hash_exemplar}"
            item["confianca"] = "deterministico"
            item["origem"] = "heranca-hash-identico"
            item["resumo"] = (
                f"Herdado: corpo idêntico a `{exemplar_id}` (hash {hash_exemplar[:12]}); "
                "mesmo comportamento, contexto próprio não afirmado."
            )[:240]
            item["evidencias"] = [
                *item.get("evidencias", []),
                f"heranca:igual a {exemplar_id}@{hash_exemplar[:12]}",
            ]
            herdados += 1
    if herdados:
        avisos.append(
            f"herança por hash idêntico aplicada a {herdados} símbolo(s) a partir de "
            "exemplar já revisado"
        )
    return herdados


def aplicar_overlay(
    catalogo: dict[str, Any], eventos: list[dict[str, Any]],
    itens: list[dict[str, Any]], avisos: list[str],
) -> None:
    nos = {no["id"]: no for no in catalogo["nos"]}
    ultimos: dict[tuple[str, str], dict[str, Any]] = {}
    for evento in eventos:
        ultimos[(evento["simbolo"], evento["hash"])] = evento
    por_simbolo: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for evento in eventos:
        por_simbolo[evento["simbolo"]].append(evento)
    itens_por_id = {item["simbolo"]: item for item in itens}

    for simbolo, historico in sorted(por_simbolo.items()):
        no = nos.get(simbolo)
        if no is None:
            avisos.append(f"Overlay referencia símbolo fora do catálogo atual: {simbolo}.")
            continue
        evento = ultimos.get((simbolo, no["hash"]))
        if evento is None:
            hashes = sorted({item["hash"] for item in historico})
            avisos.append(
                f"Overlay de {simbolo} não corresponde ao hash atual {no['hash']}; "
                f"hashes registrados: {', '.join(hashes)}."
            )
            continue
        item = itens_por_id[simbolo]
        anterior = {
            eixo: item[eixo]
            for eixo in ("classe", "tier", "risco", "ambiguidade", "impacto")
        }
        tier_solicitado = evento["tier"]
        for eixo in ("classe", "tier", "risco", "ambiguidade", "impacto", "confianca"):
            item[eixo] = evento[eixo]
        item["origem"] = f"overlay:{evento['origem']}"
        item["estado"] = "revisado" if evento["revisado"] else "reclassificado-pendente"
        tecnicas = [
            evidencia for evidencia in item.get("evidencias_tecnicas", [])
            if not evidencia.startswith("tier:")
        ]
        item["evidencias"] = list(evento["evidencias"]) + tecnicas
        item["resumo"] = evento["resumo"]
        piso = item["piso_tier"]
        abaixo_do_piso = ORDEM_CAPACIDADE_TIER[item["tier"]] < ORDEM_CAPACIDADE_TIER[piso]
        # O piso é estimativa técnica feita SEM ler o corpo. Quando o corpo foi
        # lido, a leitura é a evidência mais forte que existe sobre o símbolo, e
        # reaplicar o piso descartaria leitura já paga: o analista rebaixava o
        # DTO/enum como manda o contrato, o planner devolvia à fila e a campanha
        # seguinte pagava de novo. Com `revisado=true` o rebaixamento é honrado
        # e o piso dispensado fica registrado. Sem leitura, o piso continua de pé.
        dispensou_piso = abaixo_do_piso and evento["revisado"]
        violou_piso = abaixo_do_piso and not evento["revisado"]
        if violou_piso:
            item["tier"] = piso
            item["estado"] = "reclassificado-pendente"
            detalhe_piso = (
                f"overlay tentou {tier_solicitado}, mas piso técnico {piso} foi reaplicado: "
                f"{item['motivo_piso_tecnico']}"
            )
            item["motivo_tier"] = detalhe_piso
            item["evidencias"].append(f"tier:{detalhe_piso}")
            avisos.append(f"{simbolo}: {detalhe_piso}.")
        elif dispensou_piso:
            detalhe_piso = (
                f"overlay {evento['origem']} definiu {item['tier']} com o corpo lido; "
                f"piso técnico {piso} dispensado pela leitura: "
                f"{item['motivo_piso_tecnico']}"
            )
            item["motivo_tier"] = detalhe_piso
            item["evidencias"].append(f"tier:{detalhe_piso}")
        else:
            item["motivo_tier"] = (
                f"overlay {evento['origem']} definiu {item['tier']}; piso técnico {piso}: "
                f"{item['motivo_piso_tecnico']}"
            )
            item["evidencias"].append(f"tier:{item['motivo_tier']}")
        item["overlay"] = {
            campo: copy.deepcopy(evento[campo])
            for campo in (
                "origem", "modelo", "agente", "escalonado_por_modelo",
                "motivo_escalonamento",
            )
            if campo in evento
        }
        mudancas = [
            f"{eixo} {anterior[eixo]}→{item[eixo]}"
            for eixo in anterior if anterior[eixo] != item[eixo]
        ]
        if violou_piso:
            mudancas.append(f"tier solicitado {tier_solicitado} bloqueado pelo piso {piso}")
        elif dispensou_piso:
            mudancas.append(f"tier {tier_solicitado} abaixo do piso {piso}, honrado por leitura")
        if mudancas:
            item["motivo_reclassificacao"] = "; ".join(mudancas)
        pesos_tier = {
            "forte": 4000, "medio": 3000, "economico": 2000,
            "deterministico": 1000,
        }
        item["pontuacao"] = pesos_tier[item["tier"]] + 900


def ordenar_forte_diverso(itens: list[dict[str, Any]]) -> list[dict[str, Any]]:
    base = sorted(itens, key=lambda i: (not i.get("tocado", False), -i["pontuacao"], i["simbolo"]))
    escolhidos: list[dict[str, Any]] = []
    restantes = list(base)
    dominios: set[str] = set()
    arquivos: set[str] = set()
    while restantes:
        prioridade_tocada = restantes[0].get("tocado", False)
        indice = next((
            i for i, item in enumerate(restantes)
            if item.get("tocado", False) == prioridade_tocada
            and item["dominio"] not in dominios and item["arquivo"] not in arquivos
        ), None)
        if indice is None:
            indice = next((
                i for i, item in enumerate(restantes)
                if item.get("tocado", False) == prioridade_tocada
                and item["arquivo"] not in arquivos
            ), None)
        if indice is None:
            indice = 0
        item = restantes.pop(indice)
        escolhidos.append(item)
        dominios.add(item["dominio"])
        arquivos.add(item["arquivo"])
    return escolhidos


def ordenar_itens(itens: list[dict[str, Any]], config: dict[str, Any]) -> list[dict[str, Any]]:
    por_tier: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in itens:
        por_tier[item["tier"]].append(item)
    resultado: list[dict[str, Any]] = []
    for tier in config["ordem"]:
        grupo = por_tier[tier]
        if tier == "forte":
            grupo = ordenar_forte_diverso(grupo)
        else:
            grupo = sorted(
                grupo,
                key=lambda i: (not i.get("tocado", False), -i["pontuacao"], i["simbolo"]),
            )
        resultado.extend(grupo)
    for posicao, item in enumerate(resultado, 1):
        item["posicao"] = posicao
        item["modelo"] = config["tiers"][item["tier"]]["modelo"]
    return resultado


def percentual(atual: int, total: int) -> dict[str, int]:
    return {
        "atual": atual,
        "total": total,
        "percentual": round(atual * 100 / total) if total else 0,
    }


def montar_inventario(
    catalogo: dict[str, Any], itens: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    nos_por_arquivo = Counter(item["arquivo"] for item in itens)
    resultado: list[dict[str, Any]] = []
    for bruto in catalogo["inventario_arquivos"]:
        item = copy.deepcopy(bruto)
        caminho = item["caminho"]
        quantidade = nos_por_arquivo.get(caminho, 0)
        item["nos"] = quantidade
        item["estado_planejamento"] = "triado" if quantidade else "preservado"
        if quantidade:
            item["motivo_planejamento"] = f"{quantidade} nó(s) técnico(s) incluído(s) no plano"
        else:
            motivo = item.get("motivo") or item.get("estado") or "sem nó técnico"
            item["motivo_planejamento"] = f"inventariado sem nó: {motivo}"
        resultado.append(item)
    return resultado


def montar_coberturas(
    itens: list[dict[str, Any]], inventario: list[dict[str, Any]], docs: dict[str, Any],
) -> dict[str, dict[str, int]]:
    revisados = {i["simbolo"] for i in itens if i["estado"] == "revisado"}
    regras = [i for i in itens if i["classe"] == "regra"]
    contratos = [
        i for i in itens
        if i["classe"] in ("integracao", "estrutura")
        or i["kind"] in TIPOS_INTEGRACAO | TIPOS_ESTRUTURA
    ]
    portas = [i for i in itens if i["kind"] in ("endpoint", "mensageria", "entrypoint")]
    ruidos_nos = [i for i in itens if i["classe"] == "ruido"]
    ruidos_arquivos = [i for i in inventario if i["nos"] == 0]
    regras_feitas = {
        i["simbolo"] for i in regras
        if i["simbolo"] in revisados or i["simbolo"] in docs["regras_confiaveis"]
    }
    contratos_feitos = {
        i["simbolo"] for i in contratos
        if i["simbolo"] in revisados or i["simbolo"] in docs["anotacoes_confiaveis"]
    }
    fluxos_feitos = {
        i["simbolo"] for i in portas if i["simbolo"] in docs["fluxos_lidos"]
    }
    return {
        "inventario": percentual(len(inventario), len(inventario)),
        "triagem": percentual(len(itens), len(itens)),
        "revisao_semantica": percentual(len(revisados), len(itens)),
        "regras": percentual(len(regras_feitas), len(regras)),
        "contratos_integracoes": percentual(len(contratos_feitos), len(contratos)),
        "fluxos": percentual(len(fluxos_feitos), len(portas)),
        "ruidos": percentual(len(ruidos_nos) + len(ruidos_arquivos), len(ruidos_nos) + len(ruidos_arquivos)),
    }


ESTADOS_RESOLVIDOS = ("revisado", "herdado", "estrutural")


def _item_pendente(item: dict[str, Any]) -> bool:
    if item["tier"] == "deterministico":
        return item["estado"] == "reclassificado-pendente"
    # `revisado` é leitura de modelo; `herdado` é corpo idêntico já lido;
    # `estrutural` é contrato materializado. Nenhum deles volta para a fila.
    return item["estado"] not in ESTADOS_RESOLVIDOS


BUCKETS_SEMANTICOS = ("lido", "herdado", "estrutural", "deterministico", "pendente")


def bucket_semantico(item: dict[str, Any]) -> str:
    """Classifica o item em exatamente um bucket de procedência.

    Os buckets são exaustivos e mutuamente exclusivos, então a soma fecha com o
    total de itens. `lido` é leitura de corpo por modelo ou humano; `herdado` é
    corpo idêntico a exemplar lido; `estrutural` é contrato materializado do
    parser; `deterministico` é o que sinais técnicos resolveram sem materializar
    resumo; `pendente` é o que ainda exige leitura.
    """
    estado = item["estado"]
    if estado == "revisado":
        return "lido"
    if estado == "herdado":
        return "herdado"
    if estado == "estrutural":
        return "estrutural"
    return "pendente" if _item_pendente(item) else "deterministico"


def montar_cobertura_semantica(itens: list[dict[str, Any]]) -> dict[str, Any]:
    """Publica cobertura por procedência e o marco de suficiência do tier forte.

    O marco existe para separar o que dá utilidade ao mapa do que é varredura:
    com as âncoras de tier forte resolvidas, `/explicar`, `/impacto` e `/reuso`
    já respondem sobre o que decide comportamento. O resto da fila é escolha,
    não pedágio.
    """
    total = len(itens)
    buckets = {nome: 0 for nome in BUCKETS_SEMANTICOS}
    por_tier: dict[str, dict[str, Any]] = {
        tier: {nome: 0 for nome in BUCKETS_SEMANTICOS} for tier in TIERS
    }
    for item in itens:
        bucket = bucket_semantico(item)
        buckets[bucket] += 1
        por_tier[item["tier"]][bucket] += 1
    for tier, contagem in por_tier.items():
        soma = sum(contagem[nome] for nome in BUCKETS_SEMANTICOS)
        contagem["total"] = soma
        contagem["resolvido"] = soma - contagem["pendente"]
        contagem["percentual_resolvido"] = (
            100 * contagem["resolvido"] // soma if soma else 0
        )
    resolvido = total - buckets["pendente"]
    forte = por_tier["forte"]
    return {
        "total": total,
        "buckets": buckets,
        "resolvido": resolvido,
        "percentual_resolvido": 100 * resolvido // total if total else 0,
        "percentual_lido": 100 * buckets["lido"] // total if total else 0,
        "por_tier": por_tier,
        "suficiencia": {
            "criterio": (
                "âncoras de tier forte resolvidas por leitura, herança de corpo "
                "idêntico ou materialização estrutural"
            ),
            "total": forte["total"],
            "resolvidas": forte["resolvido"],
            "pendentes": forte["pendente"],
            "percentual": forte["percentual_resolvido"],
            "atingido": forte["pendente"] == 0,
            "significado": (
                "com o marco atingido o mapa já responde comportamento de risco; "
                "medio e economico passam a ser varredura opcional, não pedágio"
            ),
        },
    }


def carregar_deriva_atual(pasta: Path, catalogo: dict[str, Any], avisos: list[str]) -> dict[str, Any]:
    deriva = ler_json(pasta / "deriva.json", obrigatorio=False)
    if not isinstance(deriva, dict):
        avisos.append("deriva.json ausente ou inválida; prioridade incremental não foi aplicada.")
        return {}
    geracao_catalogo = (catalogo.get("geracao") or {}).get("id")
    geracao_deriva = ((deriva.get("geracao") or {}).get("atual") or {}).get("id")
    if geracao_catalogo and geracao_deriva != geracao_catalogo:
        avisos.append("deriva.json pertence a outra geração; prioridade incremental não foi aplicada.")
        return {}
    return deriva


def simbolos_tocados(deriva: dict[str, Any], catalogo: dict[str, Any]) -> set[str]:
    if not isinstance(deriva, dict):
        return set()
    simbolos = deriva.get("simbolos")
    arquivos = deriva.get("arquivos")
    tem_indices = isinstance(simbolos, dict) and isinstance(arquivos, dict) \
        and "tocados" in simbolos and "tocados" in arquivos
    if tem_indices:
        simbolos_lista = simbolos.get("tocados")
        arquivos_lista = arquivos.get("tocados")
        if not isinstance(simbolos_lista, list) or not all(isinstance(x, str) for x in simbolos_lista):
            raise ErroPlanejamento("deriva.json: simbolos.tocados deve ser lista de textos")
        if not isinstance(arquivos_lista, list) or not all(isinstance(x, str) for x in arquivos_lista):
            raise ErroPlanejamento("deriva.json: arquivos.tocados deve ser lista de textos")
        tocados = set(simbolos_lista)
        arquivos_tocados = set(arquivos_lista)
    else:
        arquivos_tocados = {
            item["caminho"] for item in deriva.get("arquivos_tocados", [])
            if isinstance(item, dict) and isinstance(item.get("caminho"), str)
        }
        tocados = {
            simbolo for chave in ("novos", "corpo_mudou")
            for simbolo in deriva.get(chave, []) if isinstance(simbolo, str)
        }
        tocados.update(
            item["para"] for item in deriva.get("renames", [])
            if isinstance(item, dict) and isinstance(item.get("para"), str)
        )
    tocados.update(
        no["id"] for no in catalogo["nos"]
        if no.get("arquivo") in arquivos_tocados
        or any(d.get("arquivo") in arquivos_tocados for d in no.get("declaracoes", []))
    )
    ids_atuais = {no["id"] for no in catalogo["nos"]}
    return tocados & ids_atuais


_KINDS_NAO_ANCORA = ("metodo", "funcao", "endpoint", "chamada-http", "entrypoint")


def _ancora_unidade(
    no: dict[str, Any], indice_arquivo: dict[str, dict[str, Any]],
) -> tuple[str, tuple[str, ...]]:
    """Âncora da unidade por consulta indexada, sem varrer o arquivo inteiro."""
    linguagem = str(no.get("lang", "")).lower()
    arquivo = no["arquivo"]
    if linguagem == "cs":
        dono_id = no.get("dono") or no["id"]
        dono = indice_arquivo.get(dono_id)
        declaracoes = (dono or no).get("declaracoes", [])
        arquivos = {arquivo} | {d.get("arquivo") for d in declaracoes if d.get("arquivo")}
        if len(arquivos) > 1:
            # Classe `partial` vive em mais de um arquivo e precisa continuar em
            # uma única unidade lógica; aqui o dono segue sendo a âncora.
            return f"cs:{dono_id}", tuple(sorted(arquivos))
        # Caso comum: o arquivo é a âncora, não o dono. Em C# o padrão local põe
        # `Command`, `CommandHandler`, `Request` e `Response` no mesmo arquivo;
        # com o dono como âncora eles viravam unidades separadas e o arquivo
        # entrava no contexto mais de uma vez. O desenho aprovado em
        # `trabalhos/acelerar-mapeamento-harness.md` previa `arquivo + dono`, e
        # só o dono havia entrado. TS/JS/Python já usavam o arquivo na chave.
        return f"cs:{arquivo}", (arquivo,)
    # Só um prefixo delimitado por ponto pode satisfazer
    # `no["id"].startswith(candidato + ".")`; o mais longo vence, como no max().
    ancora = arquivo
    maior = -1
    for candidato in (*_prefixos_ancestrais(no["id"]), no["id"]):
        vizinho = indice_arquivo.get(candidato)
        if vizinho is None or vizinho.get("kind") in _KINDS_NAO_ANCORA:
            continue
        if len(candidato) > maior:
            maior = len(candidato)
            ancora = candidato
    return f"{linguagem}:{arquivo}:{ancora}", (arquivo,)


def _arquivos_dos_simbolos(simbolos: list[str], nos_por_id: dict[str, dict[str, Any]]) -> list[str]:
    arquivos = set()
    for simbolo in simbolos:
        no = nos_por_id[simbolo]
        if no.get("arquivo"):
            arquivos.add(no["arquivo"])
        arquivos.update(
            declaracao["arquivo"] for declaracao in no.get("declaracoes", [])
            if declaracao.get("arquivo")
        )
    return sorted(arquivos)


# ---------------------------------------------------------------- contrato publicado
# Fonte única dos limites e da forma do contexto. `arquitetura.py` e os
# instaladores importam estas constantes em vez de repetir os números.
# Antes o mesmo valor vivia em quatro lugares e o conjunto de campos em três:
# mudar um só fazia os outros reprovarem o artefato recém-gerado, com mensagem
# que apontava para o lugar errado. Validar o artefato em disco contra a
# constante do código atual continua detectando plano velho — que é o objetivo
# dessas checagens — sem exigir que o número seja reescrito em cada consumidor.
CAMPOS_CONTEXTO_RELACIONADO = frozenset({
    "simbolo", "hash", "direcao", "tipo_aresta", "peso", "origem", "motivo",
    "resumo_vizinho",
})

EXECUCAO_ESPERADA = {
    # Piso, não teto: quem manda é `tiers.<tier>.paralelismo` (ver
    # `_montar_campanha`, que só cai aqui quando não há tier com fila). Fica em 3
    # para coincidir com `PARALELISMO_POR_TIER` e não deixar um fallback mais
    # agressivo que a campanha real.
    "paralelismo": 3,
    "chars_por_token_estimado": 3,
    "chars_por_evento_estimado": 1000,
    "saida_tokens_maximo_particao": 48000,
}

CONTEXTO_TOKENS_POR_TIER = {
    "forte": (160000, 200000),
    "medio": (160000, 200000),
    "economico": (160000, 200000),
    "deterministico": (0, 0),
}

PARALELISMO_POR_TIER = {
    "forte": 3, "medio": 3, "economico": 3, "deterministico": 0,
}

# Fonte única do modelo por tier. Estava duplicado literalmente em
# `validar_modelos`, em `arquitetura.py` e no validador embutido dos dois
# instaladores; quando o médio passou a Haiku, as cópias divergiram e o
# instalador começou a rejeitar o próprio template que ele mesmo publica.
MODELOS_POR_TIER = {
    "forte": "claude-sonnet-5",
    "medio": "claude-haiku-4.5",
    "economico": "claude-haiku-4.5",
    "deterministico": None,
}

EXCEPCIONAL_ESPERADO = {
    "agente": "mapear-excepcional",
    "modelo": "claude-opus-5",
    "acionamento": "somente-escalonamento-sonnet",
    "concorrente": False,
    "contexto_tokens_alvo": 120000,
    "contexto_tokens_maximo": 150000,
}

_CAMPOS_IDENTIDADE_CONTEXTO = (
    "simbolo", "hash", "direcao", "tipo_aresta", "peso", "origem", "motivo",
)


def _representacao_contexto(contexto: dict[str, Any]) -> str:
    """Chave de identidade da aresta de contexto, sem o resumo do vizinho.

    `resumo_vizinho` descreve o estado de leitura do vizinho, não a aresta. Ele
    muda quando aquele símbolo é lido, enquanto a aresta continua a mesma — e
    `arquitetura.py` revalida reconstruindo o contexto a partir do catálogo, sem
    acesso ao overlay. Se o resumo entrasse na chave, a comparação nunca fecharia.
    """
    return json.dumps(
        {
            campo: contexto[campo]
            for campo in _CAMPOS_IDENTIDADE_CONTEXTO
            if campo in contexto
        },
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )


def _uniao_contextos_estavel(
    *listas: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    vistos: set[str] = set()
    resultado: list[dict[str, Any]] = []
    for lista in listas:
        for contexto in lista:
            chave = _representacao_contexto(contexto)
            if chave not in vistos:
                vistos.add(chave)
                resultado.append(contexto)
    return resultado


_BASE_PAYLOAD_CHARS = len(json.dumps(
    {"simbolos": [], "contexto_relacionado": []},
    ensure_ascii=False, separators=(",", ":"),
))
_CACHE_JSON_SIMBOLO: dict[tuple[Any, ...], str] = {}
_CACHE_CHARS_CONTEXTO: dict[str, int] = {}
_CACHE_PREFIXOS: dict[str, tuple[str, ...]] = {}


def _prefixos_ancestrais(identificador: str) -> tuple[str, ...]:
    """Prefixos delimitados por ponto: os únicos ancestrais possíveis do ID."""
    prefixos = _CACHE_PREFIXOS.get(identificador)
    if prefixos is None:
        prefixos = tuple(
            identificador[:posicao]
            for posicao, caractere in enumerate(identificador)
            if caractere == "."
        )
        _CACHE_PREFIXOS[identificador] = prefixos
    return prefixos


def _json_metadado_simbolo(no: dict[str, Any]) -> str:
    """Serializa o metadado do símbolo uma única vez por identidade."""
    chave = (no["id"], no["hash"], no["arquivo"], no["linha"])
    serializado = _CACHE_JSON_SIMBOLO.get(chave)
    if serializado is None:
        serializado = json.dumps(
            {"simbolo": no["id"], "hash": no["hash"], "arquivo": no["arquivo"],
             "linha": no["linha"]},
            ensure_ascii=False, separators=(",", ":"),
        )
        _CACHE_JSON_SIMBOLO[chave] = serializado
    return serializado


def _chars_json_contexto(contexto: dict[str, Any], chave: str) -> int:
    tamanho = _CACHE_CHARS_CONTEXTO.get(chave)
    if tamanho is None:
        tamanho = len(json.dumps(
            contexto, ensure_ascii=False, separators=(",", ":"),
        ))
        _CACHE_CHARS_CONTEXTO[chave] = tamanho
    return tamanho


class _DeltaContexto:
    """Inclusão avaliada e ainda não confirmada em um acumulador."""

    __slots__ = (
        "simbolos", "contextos", "ids", "contar", "descontar",
        "chars_simbolos", "chars_contextos", "corpos_chars",
    )

    def __init__(self) -> None:
        self.simbolos: list[str] = []
        self.contextos: list[tuple[str, dict[str, Any]]] = []
        self.ids: list[str] = []
        self.contar: list[str] = []
        self.descontar: list[str] = []
        self.chars_simbolos = 0
        self.chars_contextos = 0
        self.corpos_chars = 0


class _AcumuladorContexto:
    """Custo contextual exato mantido incrementalmente.

    Publica os mesmos símbolos, contextos e tokens da montagem integral, mas
    avalia cada candidato pelo delta: nada de reconstruir listas, deduplicar
    tudo outra vez ou reserializar o payload inteiro por tentativa.

    Invariantes:
      * ``simbolos`` e ``contextos`` preservam a ordem de primeira ocorrência;
      * ``contados`` é uma anticadeia: nenhum corpo contado é descendente de
        outro corpo contado;
      * ``corpos_chars`` é a soma de ``tam`` apenas das raízes contadas.
    """

    __slots__ = (
        "nos_por_id", "chars_por_token", "simbolos", "simbolos_vistos",
        "contextos", "contextos_vistos", "ids_corpos", "contados",
        "descendentes_presentes", "corpos_chars", "chars_simbolos",
        "chars_contextos",
    )

    def __init__(
        self, nos_por_id: dict[str, dict[str, Any]], chars_por_token: int,
    ) -> None:
        self.nos_por_id = nos_por_id
        self.chars_por_token = chars_por_token
        self.simbolos: list[str] = []
        self.simbolos_vistos: set[str] = set()
        self.contextos: list[dict[str, Any]] = []
        self.contextos_vistos: set[str] = set()
        self.ids_corpos: set[str] = set()
        self.contados: set[str] = set()
        self.descendentes_presentes: defaultdict[str, set[str]] = defaultdict(set)
        self.corpos_chars = 0
        self.chars_simbolos = 0
        self.chars_contextos = 0

    def _tam(self, identificador: str) -> int:
        return int(self.nos_por_id[identificador].get("tam") or 0)

    def _tokens(
        self, corpos: int, chars_simbolos: int, total_simbolos: int,
        chars_contextos: int, total_contextos: int,
    ) -> int:
        total = (
            corpos + _BASE_PAYLOAD_CHARS
            + chars_simbolos + max(0, total_simbolos - 1)
            + chars_contextos + max(0, total_contextos - 1)
        )
        return (total + self.chars_por_token - 1) // self.chars_por_token

    def custo(self) -> int:
        return self._tokens(
            self.corpos_chars, self.chars_simbolos, len(self.simbolos),
            self.chars_contextos, len(self.contextos),
        )

    def custo_com(self, delta: _DeltaContexto) -> int:
        return self._tokens(
            self.corpos_chars + delta.corpos_chars,
            self.chars_simbolos + delta.chars_simbolos,
            len(self.simbolos) + len(delta.simbolos),
            self.chars_contextos + delta.chars_contextos,
            len(self.contextos) + len(delta.contextos),
        )

    def preparar(
        self, simbolos: Any = (), contextos: Any = (),
    ) -> _DeltaContexto:
        """Mede a inclusão sem alterar o estado; permite descartar o delta."""
        delta = _DeltaContexto()
        vistos_simbolos: set[str] = set()
        for simbolo in simbolos:
            if simbolo in self.simbolos_vistos or simbolo in vistos_simbolos:
                continue
            vistos_simbolos.add(simbolo)
            delta.simbolos.append(simbolo)
            delta.chars_simbolos += len(
                _json_metadado_simbolo(self.nos_por_id[simbolo])
            )
        vistos_contextos: set[str] = set()
        for contexto in contextos:
            chave = _representacao_contexto(contexto)
            if chave in self.contextos_vistos or chave in vistos_contextos:
                continue
            vistos_contextos.add(chave)
            delta.contextos.append((chave, contexto))
            delta.chars_contextos += _chars_json_contexto(contexto, chave)
        ids_novos: set[str] = set()
        for identificador in delta.simbolos:
            if identificador not in self.ids_corpos and identificador not in ids_novos:
                ids_novos.add(identificador)
                delta.ids.append(identificador)
        for _, contexto in delta.contextos:
            relacionado = contexto["simbolo"]
            if relacionado not in self.ids_corpos and relacionado not in ids_novos:
                ids_novos.add(relacionado)
                delta.ids.append(relacionado)
        for identificador in delta.ids:
            coberto = any(
                prefixo in self.ids_corpos or prefixo in ids_novos
                for prefixo in _prefixos_ancestrais(identificador)
            )
            if not coberto:
                delta.contar.append(identificador)
                delta.corpos_chars += self._tam(identificador)
        descontar: set[str] = set()
        for identificador in delta.ids:
            presentes = self.descendentes_presentes.get(identificador)
            if not presentes:
                continue
            descontar.update(presentes & self.contados)
        for presente in descontar:
            delta.descontar.append(presente)
            delta.corpos_chars -= self._tam(presente)
        return delta

    def confirmar(self, delta: _DeltaContexto) -> None:
        if delta.simbolos:
            self.simbolos.extend(delta.simbolos)
            self.simbolos_vistos.update(delta.simbolos)
            self.chars_simbolos += delta.chars_simbolos
        for chave, contexto in delta.contextos:
            self.contextos_vistos.add(chave)
            self.contextos.append(contexto)
        self.chars_contextos += delta.chars_contextos
        for identificador in delta.ids:
            self.ids_corpos.add(identificador)
            for prefixo in _prefixos_ancestrais(identificador):
                self.descendentes_presentes[prefixo].add(identificador)
        if delta.descontar:
            self.contados.difference_update(delta.descontar)
        if delta.contar:
            self.contados.update(delta.contar)
        self.corpos_chars += delta.corpos_chars

    def adicionar(self, simbolos: Any = (), contextos: Any = ()) -> int:
        self.confirmar(self.preparar(simbolos, contextos))
        return self.custo()

    def dados(self) -> dict[str, Any]:
        return {
            "simbolos": list(self.simbolos),
            "quantidade_simbolos": len(self.simbolos),
            "contexto_relacionado": list(self.contextos),
            "contexto_estimado_tokens": self.custo(),
        }


def _custo_contexto_tokens(
    simbolos: list[str], nos_por_id: dict[str, dict[str, Any]],
    chars_por_token_estimado: int,
    contexto_relacionado: list[dict[str, Any]] | None = None,
) -> int:
    """Custo canônico de uma leitura; entradas já vêm deduplicadas."""
    acumulador = _AcumuladorContexto(nos_por_id, chars_por_token_estimado)
    return acumulador.adicionar(simbolos, contexto_relacionado or ())


def custo_saida_tokens(
    quantidade_simbolos: int, chars_por_evento_estimado: int,
    chars_por_token_estimado: int,
) -> int:
    """Custo de emissão: um evento por símbolo, estimado deterministicamente.

    A leitura é prefill e é rápida; a emissão é decodificação e é o que define
    a duração de uma onda. Sem este orçamento, uma partição equilibrada por
    leitura pode conter símbolos pequenos em excesso e demorar demais.
    """
    total_chars = max(0, int(quantidade_simbolos)) * chars_por_evento_estimado
    return (total_chars + chars_por_token_estimado - 1) // chars_por_token_estimado


def _fragmentar_unidade(
    unidade: dict[str, Any], nos_por_id: dict[str, dict[str, Any]],
    itens_por_id: dict[str, dict[str, Any]], config: dict[str, Any],
) -> list[dict[str, Any]]:
    alvo = config["tiers"][unidade["tier"]]["contexto_tokens_alvo"]
    maximo = config["tiers"][unidade["tier"]]["contexto_tokens_maximo"]
    chars_por_token = config["execucao"]["chars_por_token_estimado"]
    chars_por_evento = config["execucao"]["chars_por_evento_estimado"]
    saida_maxima = config["execucao"]["saida_tokens_maximo_particao"]
    simbolos = unidade["simbolos"]
    custo_unidade = _custo_contexto_tokens(simbolos, nos_por_id, chars_por_token)
    saida_unidade = custo_saida_tokens(len(simbolos), chars_por_evento, chars_por_token)
    # Oversized é qualquer um dos dois orçamentos. Só o de leitura não basta:
    # unidade com muitos símbolos pequenos cabe no contexto e ainda assim obriga
    # a partição a escrever mais eventos do que o orçamento de saída permite,
    # o que estouraria a onda e quebraria o invariante de partição.
    unidade_original_oversized = custo_unidade > maximo or saida_unidade > saida_maxima
    fragmentos: list[list[str]] = []
    if not unidade_original_oversized:
        fragmentos.append(simbolos)
    else:
        atual: list[str] = []
        acumulador = _AcumuladorContexto(nos_por_id, chars_por_token)
        for simbolo in simbolos:
            delta = acumulador.preparar((simbolo,))
            custo = acumulador.custo_com(delta)
            saida_com = custo_saida_tokens(
                len(atual) + 1, chars_por_evento, chars_por_token,
            )
            if atual and (custo > maximo or saida_com > saida_maxima):
                fragmentos.append(atual)
                atual = [simbolo]
                acumulador = _AcumuladorContexto(nos_por_id, chars_por_token)
                acumulador.adicionar((simbolo,))
            else:
                acumulador.confirmar(delta)
                atual.append(simbolo)
        if atual:
            fragmentos.append(atual)
    saida = []
    total_partes = len(fragmentos)
    for indice, membros in enumerate(fragmentos, 1):
        custo = _custo_contexto_tokens(membros, nos_por_id, chars_por_token)
        fragmento = dict(unidade)
        if total_partes > 1:
            fragmento["id"] = f"{unidade['id']}-parte-{indice}"
            fragmento["parte_de"] = unidade["id"]
            fragmento["indice_parte"] = indice
            fragmento["total_partes"] = total_partes
        fragmento.update({
            "arquivos": _arquivos_dos_simbolos(membros, nos_por_id),
            "simbolos": membros,
            "simbolo_hashes": [
                {"simbolo": simbolo, "hash": nos_por_id[simbolo]["hash"]}
                for simbolo in membros
            ],
            "quantidade_simbolos": len(membros),
            "contexto_estimado_tokens": custo,
            "contexto_alvo_tokens": alvo,
            "limite_contexto_tokens": maximo,
            "saida_estimada_tokens": custo_saida_tokens(
                len(membros), chars_por_evento, chars_por_token,
            ),
            "unidade_original_oversized": unidade_original_oversized,
            "contexto_original_estimado_tokens": custo_unidade,
            # Publicado junto do custo de contexto porque a fragmentação pode ter
            # sido motivada só pelo orçamento de saída; sem este número o
            # validador não consegue distinguir fragmento legítimo de arbitrário.
            "saida_original_estimada_tokens": saida_unidade,
            "excede_alvo": custo > alvo,
            "excede_orcamento": custo > maximo,
            "tocado": any(itens_por_id[simbolo].get("tocado", False) for simbolo in membros),
            "contexto_relacionado": [],
            "unidades_relacionadas": [],
        })
        saida.append(fragmento)
    return saida


def _sufixo_chave(valor: str) -> str:
    return valor.rsplit(".", 1)[-1]


def _indice_resolucao_arestas(
    nos_por_id: dict[str, dict[str, Any]],
) -> dict[str, set[str]]:
    indice: defaultdict[str, set[str]] = defaultdict(set)
    for simbolo, no in nos_por_id.items():
        valores = {
            simbolo,
            no.get("id_base"),
            no.get("nome"),
            no.get("sufixo"),
            _sufixo_chave(simbolo),
        }
        if isinstance(no.get("id_base"), str):
            valores.add(_sufixo_chave(no["id_base"]))
        for valor in valores:
            if isinstance(valor, str) and valor.strip():
                indice[valor].add(simbolo)
    return indice


def _resolver_endpoint_aresta(
    referencia: Any, nos_por_id: dict[str, dict[str, Any]],
    indice: dict[str, set[str]],
) -> tuple[str | None, str | None]:
    if not isinstance(referencia, str) or not referencia.strip():
        return None, None
    if referencia in nos_por_id:
        return referencia, "exata"
    candidatos: set[str] = set()
    for chave in {referencia, _sufixo_chave(referencia)}:
        candidatos.update(indice.get(chave, set()))
    if len(candidatos) == 1:
        return next(iter(candidatos)), "conservadora"
    return None, None


def _resolver_com_memo(
    referencia: Any, nos_por_id: dict[str, dict[str, Any]],
    indice: dict[str, set[str]], memo: dict[str, tuple[str | None, str | None]],
) -> tuple[str | None, str | None]:
    """Resolve cada referência textual uma única vez por execução."""
    if not isinstance(referencia, str):
        return None, None
    resultado = memo.get(referencia)
    if resultado is None:
        resultado = _resolver_endpoint_aresta(referencia, nos_por_id, indice)
        memo[referencia] = resultado
    return resultado


def _peso_aresta(tipo: str) -> float:
    if tipo in ("http-casada", "trata-casada"):
        return 1.0
    if tipo in ("injeta", "herda"):
        return 0.9
    if tipo == "chama":
        return 0.4
    if tipo in ("http", "despacha"):
        return 0.3
    return 0.3


_ESTADOS_COM_COMPORTAMENTO_LIDO = ("revisado", "herdado")
_LIMITE_RESUMO_VIZINHO = 200


def _resumo_vizinho_lido(
    simbolo: str, itens_por_id: dict[str, dict[str, Any]] | None,
) -> str:
    """Resumo de vizinho cujo corpo já foi lido, para transporte lateral.

    O tier forte paga a leitura e guarda o resultado no overlay, mas o vizinho
    que trabalha ao lado só recebia um ponteiro (`simbolo` + `tipo_aresta`) e
    tinha de redescobrir o entorno. Aqui esse entendimento viaja junto.

    Só estado com corpo efetivamente lido entra: `revisado` (corpo lido) e
    `herdado` (corpo idêntico a exemplar lido). `estrutural` e `deterministico`
    descrevem forma, não comportamento, e não reduzem a ambiguidade que motiva
    o transporte — ficariam de fora mesmo se fossem baratos, e não são: juntos
    passam de sete mil símbolos.
    """
    if not itens_por_id:
        return ""
    item = itens_por_id.get(simbolo)
    if not item or item.get("estado") not in _ESTADOS_COM_COMPORTAMENTO_LIDO:
        return ""
    resumo = str(item.get("resumo") or "").strip()
    if not resumo:
        return ""
    limite = _LIMITE_RESUMO_VIZINHO
    return " ".join(resumo[: limite * 3].split())[:limite]


def _objeto_contexto_aresta(
    simbolo: str, direcao: str, tipo: str, origem: str, destino: str,
    resolucao_origem: str, resolucao_destino: str,
    nos_por_id: dict[str, dict[str, Any]],
    itens_por_id: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    # `resumo_vizinho` é campo próprio, e não sufixo do `motivo`: `arquitetura.py`
    # reconstrói o contexto a partir do catálogo e compara `motivo` por igualdade
    # exata, então texto anexado ali quebra a validação. Campo separado é também o
    # desenho honesto — o resumo é dado estruturado, não justificativa.
    return {
        "simbolo": simbolo,
        "hash": nos_por_id[simbolo]["hash"],
        "direcao": direcao,
        "tipo_aresta": tipo,
        "peso": _peso_aresta(tipo),
        "origem": origem,
        "motivo": (
            f"{origem} → {destino} via {tipo}; resolução "
            f"{resolucao_origem} na origem e {resolucao_destino} no destino"
        ),
        "resumo_vizinho": _resumo_vizinho_lido(simbolo, itens_por_id),
    }


_METRICAS_RAMIFICACAO = ("condicionais", "loops", "throws", "excecoes")


def rebaixar_medio_com_apoio_lateral(
    catalogo: dict[str, Any], itens: list[dict[str, Any]], avisos: list[str],
) -> int:
    """Move para o econômico o médio que não tem ramificação e tem apoio ao lado.

    O piso médio nasce de `comportamento_ast`, que inclui `chamadas` — então
    delegação pura (`return _servico.Faz()`) cai no Sonnet mesmo sem decisão
    alguma no corpo. Medindo a fila, relaxar por complexidade não rende quase
    nada: quem tem ramificação também tem regra, risco ou impacto alto. O que
    rende é o apoio lateral, porque o resumo do vizinho já lido resolve
    justamente a ambiguidade de contexto que produziu `risco=medio`.

    Critério, todo ele conservador:

    - nada de ramificação, exceção ou throw, somando local e filhos;
    - `classe=regra` nunca desce, mesmo sem comportamento;
    - impacto alto nunca desce;
    - `risco=baixo` desce direto; `risco=medio` desce só com vizinho já lido;
    - símbolo tocado por overlay não desce: a decisão do agente prevalece;
    - teste comportamental não desce, por decisão registrada em
      `trabalhos/otimizar-modelos-mapper.md`.

    Roda depois de `aplicar_overlay` e `aplicar_heranca_por_hash`, porque só aí
    se sabe quem foi lido de fato.
    """
    lidos = {
        item["simbolo"]
        for item in itens
        if item.get("estado") in _ESTADOS_COM_COMPORTAMENTO_LIDO
    }
    if not lidos:
        return 0
    # `de` e `para` são referências textuais: o destino frequentemente chega como
    # nome ou sufixo, não como id. Exigir igualdade estrita descarta quase toda a
    # vizinhança — foi o que produziu zero apoio na primeira tentativa. A mesma
    # resolução conservadora usada em `_ligar_unidades` é aplicada aqui.
    nos_por_id = {no["id"]: no for no in catalogo["nos"]}
    indice_resolucao = _indice_resolucao_arestas(nos_por_id)
    memo: dict[str, tuple[str | None, str | None]] = {}
    vizinhos: defaultdict[str, set[str]] = defaultdict(set)
    for aresta in catalogo.get("arestas", ()):
        de, _ = _resolver_com_memo(aresta.get("de"), nos_por_id, indice_resolucao, memo)
        para, _ = _resolver_com_memo(aresta.get("para"), nos_por_id, indice_resolucao, memo)
        if de is None or para is None:
            continue
        vizinhos[de].add(para)
        vizinhos[para].add(de)

    rebaixados = 0
    for item in itens:
        if item.get("tier") != "medio" or not _item_pendente(item):
            continue
        if item.get("overlay") or item.get("classe") == "regra":
            continue
        if item.get("impacto") == "alto" or item.get("risco") == "alto":
            continue
        if "teste comportamental" in str(item.get("motivo_tier") or ""):
            continue
        local = item.get("metricas_ast_local") or {}
        filhos = item.get("metricas_ast_filhos") or {}
        if any(
            int(local.get(chave) or 0) + int(filhos.get(chave) or 0)
            for chave in _METRICAS_RAMIFICACAO
        ):
            continue
        # `.get` e não indexação: `vizinhos` é defaultdict, e indexar símbolo sem
        # aresta criaria entrada vazia para cada item da fila só para consultá-la.
        proximos = vizinhos.get(item["simbolo"])
        apoio = bool(proximos) and not proximos.isdisjoint(lidos)
        if item.get("risco") == "medio" and not apoio:
            continue
        item["tier"] = "economico"
        item["piso_tier"] = "economico"
        motivo = (
            "sem ramificação, sem regra e sem impacto alto: leitura econômica basta"
        )
        if apoio:
            motivo += "; vizinho já lido dá o contexto que sustentava o risco"
        item["motivo_tier"] = motivo
        item["motivo_reclassificacao"] = (
            "rebaixado de medio para economico por ausência de ramificação"
            + (" com apoio lateral" if apoio else "")
        )
        rebaixados += 1

    if rebaixados:
        avisos.append(
            f"{rebaixados} símbolo(s) do médio rebaixado(s) ao econômico por "
            "ausência de ramificação e apoio de vizinho já lido"
        )
    return rebaixados


def _ligar_unidades(
    unidades: list[dict[str, Any]], catalogo: dict[str, Any],
    nos_por_id: dict[str, dict[str, Any]], config: dict[str, Any],
    itens_por_id: dict[str, dict[str, Any]] | None = None,
) -> None:
    unidade_por_id = {unidade["id"]: unidade for unidade in unidades}
    unidade_por_simbolo = {
        simbolo: unidade["id"] for unidade in unidades for simbolo in unidade["simbolos"]
    }
    simbolos_por_unidade = {
        unidade["id"]: set(unidade["simbolos"]) for unidade in unidades
    }
    memo_resolucao: dict[str, tuple[str | None, str | None]] = {}
    relacionadas: defaultdict[str, set[str]] = defaultdict(set)
    contexto: defaultdict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    indice_resolucao = _indice_resolucao_arestas(nos_por_id)
    arestas = catalogo["arestas"]
    total_arestas = len(arestas)
    _registrar_progresso(
        "resolvendo arestas entre unidades", 0, total_arestas,
        f"unidades={len(unidades)}", forcar=True,
    )
    for indice_aresta, aresta in enumerate(arestas, 1):
        if indice_aresta % 250 == 0 or indice_aresta == total_arestas:
            _registrar_progresso(
                "resolvendo arestas entre unidades",
                indice_aresta, total_arestas,
                f"unidades={len(unidades)}",
            )
        origem, resolucao_origem = _resolver_com_memo(
            aresta.get("de"), nos_por_id, indice_resolucao, memo_resolucao,
        )
        destino, resolucao_destino = _resolver_com_memo(
            aresta.get("para"), nos_por_id, indice_resolucao, memo_resolucao,
        )
        if origem is None or destino is None:
            continue
        tipo = str(aresta.get("tipo") or "")
        unidade_origem = unidade_por_simbolo.get(origem)
        unidade_destino = unidade_por_simbolo.get(destino)
        if (
            unidade_origem
            and destino not in simbolos_por_unidade[unidade_origem]
        ):
            objeto = _objeto_contexto_aresta(
                destino, "saida", tipo, origem, destino,
                resolucao_origem, resolucao_destino, nos_por_id, itens_por_id,
            )
            contexto[unidade_origem][_representacao_contexto(objeto)] = objeto
        if (
            unidade_destino
            and origem not in simbolos_por_unidade[unidade_destino]
        ):
            objeto = _objeto_contexto_aresta(
                origem, "entrada", tipo, origem, destino,
                resolucao_origem, resolucao_destino, nos_por_id, itens_por_id,
            )
            contexto[unidade_destino][_representacao_contexto(objeto)] = objeto
        if unidade_origem and unidade_destino and unidade_origem != unidade_destino:
            relacionadas[unidade_origem].add(unidade_destino)
            relacionadas[unidade_destino].add(unidade_origem)
    por_unidade_original: defaultdict[str, list[str]] = defaultdict(list)
    for unidade in unidades:
        por_unidade_original[unidade.get("parte_de", unidade["id"])].append(unidade["id"])
    for partes in por_unidade_original.values():
        for atual in partes:
            relacionadas[atual].update(outra for outra in partes if outra != atual)
    chars_por_token = config["execucao"]["chars_por_token_estimado"]
    total_unidades = len(unidade_por_id)
    _registrar_progresso(
        "selecionando contexto das unidades", 0, total_unidades,
        f"arestas={total_arestas}", forcar=True,
    )
    for indice_unidade, (unidade_id, unidade) in enumerate(
        unidade_por_id.items(), 1,
    ):
        if indice_unidade % 10 == 0 or indice_unidade == total_unidades:
            _registrar_progresso(
                "selecionando contexto das unidades",
                indice_unidade, total_unidades,
                f"candidatos={len(contexto[unidade_id])}",
            )
        unidade["unidades_relacionadas"] = sorted(relacionadas[unidade_id])
        selecionado: list[dict[str, Any]] = []
        alvo = unidade["contexto_alvo_tokens"]
        # A chave do dicionário já é a representação canônica: ordenar por
        # (-peso, representação) sem reserializar cada candidato.
        candidatos = sorted(
            contexto[unidade_id].items(),
            key=lambda par: (-par[1]["peso"], par[0]),
        )
        acumulador = _AcumuladorContexto(nos_por_id, chars_por_token)
        acumulador.adicionar(unidade["simbolos"])
        for _, objeto in candidatos:
            delta = acumulador.preparar((), (objeto,))
            if acumulador.custo_com(delta) <= alvo:
                acumulador.confirmar(delta)
                selecionado.append(objeto)
        unidade["contexto_relacionado"] = selecionado
        unidade["contexto_estimado_tokens"] = acumulador.custo()
        unidade["excede_alvo"] = unidade["contexto_estimado_tokens"] > alvo
        unidade["excede_orcamento"] = (
            unidade["contexto_estimado_tokens"] > unidade["limite_contexto_tokens"]
        )
    _registrar_progresso(
        "contexto das unidades concluido", total_unidades, total_unidades,
        f"arestas={total_arestas}", forcar=True,
    )


def montar_unidades_leitura(
    catalogo: dict[str, Any], itens: list[dict[str, Any]], config: dict[str, Any],
) -> list[dict[str, Any]]:
    nos_por_id = {no["id"]: no for no in catalogo["nos"]}
    itens_por_id = {item["simbolo"]: item for item in itens}
    por_arquivo: defaultdict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for no in catalogo["nos"]:
        por_arquivo[no["arquivo"]].setdefault(no["id"], no)
    grupos: defaultdict[tuple[str, str, tuple[str, ...]], list[dict[str, Any]]] = defaultdict(list)
    for item in itens:
        if not _item_pendente(item) or item["tier"] == "deterministico":
            continue
        no = nos_por_id[item["simbolo"]]
        ancora, arquivos = _ancora_unidade(no, por_arquivo[no["arquivo"]])
        grupos[(item["tier"], ancora, arquivos)].append(item)
    unidades_base: list[dict[str, Any]] = []
    for (tier, ancora, arquivos), membros in grupos.items():
        membros.sort(key=lambda item: item["posicao"])
        chave = json.dumps(
            {"tier": tier, "ancora": ancora, "arquivos": arquivos},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        )
        unidade_id = "leitura-" + hashlib.sha256(chave.encode("utf-8")).hexdigest()[:16]
        unidades_base.append({
            "id": unidade_id,
            "tier": tier,
            "modelo": config["tiers"][tier]["modelo"],
            "ancora": ancora,
            "arquivos": list(arquivos),
            "simbolos": [item["simbolo"] for item in membros],
            "simbolo_hashes": [
                {"simbolo": item["simbolo"], "hash": item["hash"]} for item in membros
            ],
            "quantidade_simbolos": len(membros),
            "tocado": any(item.get("tocado", False) for item in membros),
            "posicao": min(item["posicao"] for item in membros),
        })
    unidades: list[dict[str, Any]] = []
    unidades_ordenadas = sorted(
        unidades_base,
        key=lambda u: (TIERS.index(u["tier"]), not u["tocado"], u["posicao"], u["id"]),
    )
    total_unidades_base = len(unidades_ordenadas)
    _registrar_progresso(
        "dimensionando unidades de leitura", 0, total_unidades_base,
        f"grupos={len(grupos)}", forcar=True,
    )
    for indice_unidade, unidade in enumerate(unidades_ordenadas, 1):
        if indice_unidade % 10 == 0 or indice_unidade == total_unidades_base:
            _registrar_progresso(
                "dimensionando unidades de leitura",
                indice_unidade, total_unidades_base,
                f"fragmentos={len(unidades)}",
            )
        unidades.extend(_fragmentar_unidade(unidade, nos_por_id, itens_por_id, config))
    _registrar_progresso(
        "unidades dimensionadas", total_unidades_base, total_unidades_base,
        f"unidades={len(unidades)}", forcar=True,
    )
    _ligar_unidades(unidades, catalogo, nos_por_id, config, itens_por_id)
    return sorted(
        unidades,
        key=lambda u: (TIERS.index(u["tier"]), not u["tocado"], u["posicao"],
                       u.get("indice_parte", 0), u["id"]),
    )


def _afinidade_com_particao(unidade: dict[str, Any], particao: dict[str, Any]) -> int:
    relacionadas = set(unidade.get("unidades_relacionadas", []))
    return sum(1 for unidade_id in particao["unidades"] if unidade_id in relacionadas)


def _dados_contexto_particao(
    unidades_ids: list[str], unidades_por_id: dict[str, dict[str, Any]],
    nos_por_id: dict[str, dict[str, Any]], chars_por_token: int,
) -> dict[str, Any]:
    acumulador = _AcumuladorContexto(nos_por_id, chars_por_token)
    for unidade_id in unidades_ids:
        unidade = unidades_por_id[unidade_id]
        acumulador.adicionar(
            unidade["simbolos"], unidade.get("contexto_relacionado", ()),
        )
    return acumulador.dados()


def _cabe_na_particao(
    unidade: dict[str, Any], particao: dict[str, Any],
    unidades_por_id: dict[str, dict[str, Any]],
    nos_por_id: dict[str, dict[str, Any]], chars_por_token: int,
) -> bool:
    if unidade["excede_orcamento"] or particao["excede_orcamento"]:
        return False
    dados = _dados_contexto_particao(
        particao["unidades"] + [unidade["id"]], unidades_por_id,
        nos_por_id, chars_por_token,
    )
    return dados["contexto_estimado_tokens"] <= particao["limite_contexto_tokens"]


def _adicionar_a_particao(
    unidade: dict[str, Any], particao: dict[str, Any],
    unidades_por_id: dict[str, dict[str, Any]],
    nos_por_id: dict[str, dict[str, Any]], chars_por_token: int,
) -> None:
    particao["unidades"].append(unidade["id"])
    dados = _dados_contexto_particao(
        particao["unidades"], unidades_por_id, nos_por_id, chars_por_token,
    )
    particao.update(dados)
    particao["excede_alvo"] = (
        particao["contexto_estimado_tokens"] > particao["contexto_alvo_tokens"]
    )
    particao["excede_orcamento"] = (
        particao["contexto_estimado_tokens"] > particao["limite_contexto_tokens"]
    )


def _nova_particao(indice: int, alvo_contexto: int, limite_contexto: int) -> dict[str, Any]:
    return {
        "indice": indice,
        "unidades": [],
        "simbolos": [],
        "quantidade_simbolos": 0,
        "contexto_estimado_tokens": 0,
        "contexto_alvo_tokens": alvo_contexto,
        "limite_contexto_tokens": limite_contexto,
        "contexto_relacionado": [],
        "excede_alvo": False,
        "excede_orcamento": False,
    }


class _ParticaoEmMontagem:
    """Partição com estado incremental; publica exatamente os campos de sempre."""

    __slots__ = ("publica", "acumulador", "unidades", "chars_por_evento", "saida_maxima")

    def __init__(
        self, indice: int, alvo_contexto: int, limite_contexto: int,
        nos_por_id: dict[str, dict[str, Any]], chars_por_token: int,
        chars_por_evento: int, saida_maxima: int,
    ) -> None:
        self.publica = _nova_particao(indice, alvo_contexto, limite_contexto)
        self.acumulador = _AcumuladorContexto(nos_por_id, chars_por_token)
        self.unidades: set[str] = set()
        self.chars_por_evento = chars_por_evento
        self.saida_maxima = saida_maxima
        self.publica["saida_maxima_tokens"] = saida_maxima
        self.publica["saida_estimada_tokens"] = 0
        self.publica["excede_saida"] = False
        # As listas publicadas são as próprias do acumulador: nenhuma cópia
        # por inclusão, e a ordem de primeira ocorrência é preservada.
        self.publica["simbolos"] = self.acumulador.simbolos
        self.publica["contexto_relacionado"] = self.acumulador.contextos

    def _saida(self, quantidade_simbolos: int) -> int:
        return custo_saida_tokens(
            quantidade_simbolos, self.chars_por_evento,
            self.acumulador.chars_por_token,
        )

    def avaliar(
        self, unidade: dict[str, Any],
    ) -> tuple[bool, _DeltaContexto | None]:
        if unidade["excede_orcamento"] or self.publica["excede_orcamento"]:
            return False, None
        if self.publica["excede_saida"]:
            return False, None
        delta = self.acumulador.preparar(
            unidade["simbolos"], unidade.get("contexto_relacionado", ()),
        )
        cabe_leitura = (
            self.acumulador.custo_com(delta)
            <= self.publica["limite_contexto_tokens"]
        )
        # Símbolos principais novos definem quantos eventos a mais serão emitidos.
        simbolos_depois = len(self.acumulador.simbolos) + len(delta.simbolos)
        cabe_saida = self._saida(simbolos_depois) <= self.saida_maxima
        # Unidade que sozinha já estoura a saída não pode ser adiada para sempre:
        # entra numa partição vazia e é publicada como excedente sinalizado.
        if not cabe_saida and not self.acumulador.simbolos:
            cabe_saida = True
        return (cabe_leitura and cabe_saida), delta

    def adicionar(
        self, unidade: dict[str, Any], delta: _DeltaContexto | None = None,
    ) -> None:
        if delta is None:
            delta = self.acumulador.preparar(
                unidade["simbolos"], unidade.get("contexto_relacionado", ()),
            )
        self.acumulador.confirmar(delta)
        self.publica["unidades"].append(unidade["id"])
        self.unidades.add(unidade["id"])
        custo = self.acumulador.custo()
        quantidade = len(self.acumulador.simbolos)
        saida = self._saida(quantidade)
        self.publica["quantidade_simbolos"] = quantidade
        self.publica["contexto_estimado_tokens"] = custo
        self.publica["saida_estimada_tokens"] = saida
        self.publica["excede_saida"] = saida > self.saida_maxima
        self.publica["excede_alvo"] = custo > self.publica["contexto_alvo_tokens"]
        self.publica["excede_orcamento"] = (
            custo > self.publica["limite_contexto_tokens"]
        )

    def afinidade(self, relacionadas: frozenset[str]) -> int:
        return len(self.unidades & relacionadas)


def _montar_ondas_adaptativas(
    unidades: list[dict[str, Any]], paralelismo: int,
    alvo_contexto: int, limite_contexto: int,
    nos_por_id: dict[str, dict[str, Any]], chars_por_token: int,
    chars_por_evento: int = 1000, saida_maxima: int = 48000,
) -> list[dict[str, Any]]:
    restantes = list(unidades)
    relacionadas_por_unidade = {
        unidade["id"]: frozenset(unidade.get("unidades_relacionadas", ()))
        for unidade in unidades
    }
    ondas = []
    total_unidades = len(restantes)
    indice_onda = 0
    concluidas = 0
    _registrar_progresso(
        "montando ondas adaptativas", 0, total_unidades,
        f"paralelismo={paralelismo}", forcar=True,
    )
    while restantes:
        indice_onda += 1
        total_nesta_onda = len(restantes)
        particoes: list[_ParticaoEmMontagem] = []
        adiadas: list[dict[str, Any]] = []
        for indice_unidade, unidade in enumerate(restantes, 1):
            if indice_unidade == 1 or indice_unidade % 25 == 0:
                _registrar_progresso(
                    "montando ondas adaptativas", concluidas, total_unidades,
                    f"onda={indice_onda} avaliando={indice_unidade}/{total_nesta_onda} "
                    f"particoes={len(particoes)}",
                )
            relacionadas_unidade = relacionadas_por_unidade[unidade["id"]]
            candidatas: list[tuple[_ParticaoEmMontagem, _DeltaContexto]] = []
            for particao in particoes:
                cabe, delta = particao.avaliar(unidade)
                if cabe and delta is not None:
                    candidatas.append((particao, delta))
            afins = [
                par for par in candidatas
                if par[0].afinidade(relacionadas_unidade) > 0
            ]
            delta_escolhido: _DeltaContexto | None
            if afins:
                destino, delta_escolhido = min(
                    afins,
                    key=lambda par: (-par[0].afinidade(relacionadas_unidade),
                                     par[0].publica["contexto_estimado_tokens"],
                                     par[0].publica["quantidade_simbolos"],
                                     par[0].publica["indice"]),
                )
            elif len(particoes) < paralelismo:
                destino = _ParticaoEmMontagem(
                    len(particoes) + 1, alvo_contexto, limite_contexto,
                    nos_por_id, chars_por_token, chars_por_evento, saida_maxima,
                )
                particoes.append(destino)
                delta_escolhido = None
            elif candidatas:
                destino, delta_escolhido = min(
                    candidatas,
                    key=lambda par: (par[0].publica["contexto_estimado_tokens"],
                                     par[0].publica["quantidade_simbolos"],
                                     par[0].publica["indice"]),
                )
            else:
                adiadas.append(unidade)
                continue
            destino.adicionar(unidade, delta_escolhido)
        if not particoes:
            unidade = adiadas.pop(0)
            particao = _ParticaoEmMontagem(
                1, alvo_contexto, limite_contexto, nos_por_id, chars_por_token,
                chars_por_evento, saida_maxima,
            )
            particao.adicionar(unidade)
            particoes.append(particao)
        ondas.append({"particoes": [particao.publica for particao in particoes]})
        restantes = adiadas
        concluidas = total_unidades - len(restantes)
        _registrar_progresso(
            "montando ondas adaptativas", concluidas, total_unidades,
            f"onda={indice_onda} pronta particoes={len(particoes)} "
            f"adiadas={len(restantes)}",
            forcar=not restantes,
        )
    return ondas


def montar_campanha(
    unidades: list[dict[str, Any]], config: dict[str, Any], geracao: dict[str, Any],
    avisos: list[str], nos_por_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    tier = next((t for t in config["ordem"][:-1] if any(u["tier"] == t for u in unidades)), None)
    # O paralelismo passa a ser do tier da campanha; `execucao.paralelismo` segue
    # como piso para quando não há fila de modelo. Uma campanha atende um tier só,
    # então não existe mistura de leitores com paralelismos diferentes na mesma onda.
    paralelismo = config["execucao"]["paralelismo"]
    if tier is not None:
        paralelismo = config["tiers"][tier].get("paralelismo") or paralelismo
    if tier is None:
        return {
            "id": None, "tier": None, "modelo": None, "estado": "sem-fila-de-modelo",
            "contexto_alvo_tokens_particao": None,
            "limite_contexto_tokens_particao": None,
            "paralelismo": paralelismo, "quantidade_simbolos": 0,
            "saida_maxima_tokens_particao": config["execucao"]["saida_tokens_maximo_particao"],
            "unidades": [], "simbolos": [], "ondas": [],
            "excede_alvo": False, "excede_orcamento": False, "excede_saida": False,
        }
    alvo_contexto = config["tiers"][tier]["contexto_tokens_alvo"]
    limite_contexto = config["tiers"][tier]["contexto_tokens_maximo"]
    escolhidas = [u for u in unidades if u["tier"] == tier]
    ondas = _montar_ondas_adaptativas(
        escolhidas, paralelismo, alvo_contexto, limite_contexto, nos_por_id,
        config["execucao"]["chars_por_token_estimado"],
        config["execucao"]["chars_por_evento_estimado"],
        config["execucao"]["saida_tokens_maximo_particao"],
    ) if escolhidas else []
    for indice, onda in enumerate(ondas, 1):
        onda["indice"] = indice
        onda["unidades"] = [
            unidade_id for particao in onda["particoes"] for unidade_id in particao["unidades"]
        ]
        onda["simbolos"] = [
            simbolo for particao in onda["particoes"] for simbolo in particao["simbolos"]
        ]
        onda["quantidade_simbolos"] = len(onda["simbolos"])
        onda["contexto_estimado_tokens"] = sum(
            particao["contexto_estimado_tokens"] for particao in onda["particoes"]
        )
        onda["excede_alvo"] = any(
            particao["excede_alvo"] for particao in onda["particoes"]
        )
        onda["excede_orcamento"] = any(
            particao["excede_orcamento"] for particao in onda["particoes"]
        )
        onda["saida_estimada_tokens"] = sum(
            particao["saida_estimada_tokens"] for particao in onda["particoes"]
        )
        onda["excede_saida"] = any(
            particao["excede_saida"] for particao in onda["particoes"]
        )
        onda["checkpoint"] = {
            # "Após persistir" era lido como "após cada partição": o orquestrador
            # replanejava no meio da onda e as outras partições viravam lixo.
            "apos_persistir": (
                "só depois que TODAS as partições da onda foram aplicadas e não "
                "resta nenhum .harness/eventos-*.jsonl: executar "
                "planejar_mapeamento.py e arquitetura.py"
            ),
            "replanejar_obrigatorio": tier == "forte",
        }
    unidades_campanha = [
        unidade_id for onda in ondas for unidade_id in onda["unidades"]
    ]
    unidades_por_id = {unidade["id"]: unidade for unidade in escolhidas}
    simbolos = [
        simbolo for unidade_id in unidades_campanha
        for simbolo in unidades_por_id[unidade_id]["simbolos"]
    ]
    semente = json.dumps(
        {"geracao": geracao.get("id"), "tier": tier, "simbolos": simbolos,
         "unidades": unidades_campanha, "contexto_alvo_tokens": alvo_contexto,
         "limite_contexto_tokens": limite_contexto},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return {
        "id": "campanha-" + hashlib.sha256(semente.encode("utf-8")).hexdigest()[:16],
        "tier": tier,
        "modelo": config["tiers"][tier]["modelo"],
        "estado": "pronta",
        "contexto_alvo_tokens_particao": alvo_contexto,
        "limite_contexto_tokens_particao": limite_contexto,
        "saida_maxima_tokens_particao": config["execucao"]["saida_tokens_maximo_particao"],
        "paralelismo": paralelismo,
        "quantidade_simbolos": len(simbolos),
        "unidades": unidades_campanha,
        "simbolos": simbolos,
        "ondas": ondas,
        "excede_alvo": any(onda["excede_alvo"] for onda in ondas),
        "excede_orcamento": any(onda["excede_orcamento"] for onda in ondas),
        "excede_saida": any(onda["excede_saida"] for onda in ondas),
    }


def montar_filas(
    itens: list[dict[str, Any]], config: dict[str, Any], campanha: dict[str, Any],
) -> dict[str, Any]:
    filas: dict[str, Any] = {}
    for tier in config["ordem"]:
        classificados = [i for i in itens if i["tier"] == tier]
        pendentes = [i for i in classificados if _item_pendente(i)]
        resolvidos = [i for i in classificados if not _item_pendente(i)]
        proximo = campanha["simbolos"] if campanha["tier"] == tier else []
        filas[tier] = {
            "modelo": config["tiers"][tier]["modelo"],
            "contexto_alvo_tokens": config["tiers"][tier]["contexto_tokens_alvo"],
            "limite_contexto_tokens": config["tiers"][tier]["contexto_tokens_maximo"],
            "classificados": len(classificados),
            "total": len(pendentes),
            "concluidos": len(resolvidos),
            "proximo_lote": proximo,
            "simbolos": [i["simbolo"] for i in pendentes],
            "resolvidos": [i["simbolo"] for i in resolvidos],
        }
    return filas


def comparar_planos(anterior: Any, itens: list[dict[str, Any]]) -> list[dict[str, str]]:
    if not isinstance(anterior, dict) or anterior.get("schema_version") != SCHEMA:
        return []
    anteriores = {
        item.get("simbolo"): item for item in anterior.get("itens", [])
        if isinstance(item, dict) and isinstance(item.get("simbolo"), str)
    }
    mudancas: list[dict[str, str]] = []
    eixos = ("classe", "tier", "risco", "ambiguidade", "impacto")
    for item in itens:
        velho = anteriores.get(item["simbolo"])
        if not velho:
            continue
        detalhes = [
            f"{eixo}: {velho.get(eixo)} → {item[eixo]}"
            for eixo in eixos if velho.get(eixo) != item[eixo]
        ]
        if detalhes:
            if velho.get("hash") != item["hash"]:
                detalhes.insert(0, "corpo alterado")
            mudancas.append({"simbolo": item["simbolo"], "mudancas": "; ".join(detalhes)})
    return mudancas


def render_reclassificacoes(mudancas: list[dict[str, str]], quando: str) -> str:
    linhas = [
        "# Reclassificações semânticas — GERADO, não editar",
        f"_execução: {quando}_",
        "",
        "Compara os eixos semânticos do mesmo símbolo entre o plano anterior e o atual; mudança de corpo é indicada quando também altera a decisão.",
        "",
    ]
    if not mudancas:
        linhas.append("- Nenhuma mudança comparável de classe, tier, risco, ambiguidade ou impacto.")
    else:
        for mudanca in mudancas:
            linhas.append(f"- `{mudanca['simbolo']}` — {mudanca['mudancas']}")
    return "\n".join(linhas) + "\n"


def render_plano(plano: dict[str, Any]) -> str:
    campanha = plano["campanha"]
    execucao = plano["modelos"]["execucao"]
    linhas = [
        "# Plano de mapeamento semântico — GERADO, não editar",
        f"_schema {plano['schema_version']} · {plano['quando']} · taxonomia `{plano['taxonomia']['id']}`_",
        "",
        "O catálogo técnico permanece a fonte de identidade. Este plano decide ordem, capacidade e unidades de leitura.",
        "",
        "## Modelos e limites",
        "",
        f"Execução: **até {execucao['paralelismo']} partições por onda** · estimativa local: **ceil(chars / {execucao['chars_por_token_estimado']}) tokens**, incluindo payload JSON · sem limite fixo de símbolos.",
        f"Opus excepcional: `{plano['modelos']['escalonamento_excepcional']['agente']}` / "
        f"`{plano['modelos']['escalonamento_excepcional']['modelo']}`, somente após escalonamento Sonnet e fora das partições · "
        f"alvo {plano['modelos']['escalonamento_excepcional']['contexto_tokens_alvo']} · "
        f"máximo {plano['modelos']['escalonamento_excepcional']['contexto_tokens_maximo']} tokens.",
        "",
        "| tier | modelo | alvo tokens | máximo tokens | fila |",
        "|---|---|---:|---:|---:|",
    ]
    for tier in plano["modelos"]["ordem"]:
        dados = plano["modelos"]["tiers"][tier]
        modelo = dados["modelo"] or "sem modelo"
        linhas.append(
            f"| {tier} | `{modelo}` | {dados['contexto_tokens_alvo']} | "
            f"{dados['contexto_tokens_maximo']} | {plano['filas'][tier]['total']} |"
        )
    linhas += ["", "## Campanha pronta", ""]
    if campanha["tier"] is None:
        linhas.append("- nenhuma fila de modelo pendente")
    else:
        linhas.append(
            f"- `{campanha['id']}` · tier **{campanha['tier']}** · modelo `{campanha['modelo']}` · "
            f"{campanha['quantidade_simbolos']} símbolos pendentes do tier · "
            f"{len(campanha['unidades'])} unidade(s) · {len(campanha['ondas'])} onda(s) · "
            f"alvo/máximo por partição {campanha['contexto_alvo_tokens_particao']}/"
            f"{campanha['limite_contexto_tokens_particao']} tokens"
        )
        for onda in campanha["ondas"]:
            linhas.append(
                f"- onda {onda['indice']}: {onda['quantidade_simbolos']} símbolo(s), "
                f"{len(onda['unidades'])} unidade(s), {len(onda['particoes'])} partição(ões) read-only · "
                f"contexto estimado {onda['contexto_estimado_tokens']} tokens"
            )
            for particao in onda["particoes"]:
                excesso_alvo = " · acima do alvo" if particao["excede_alvo"] else ""
                excesso = " · **excede orçamento (símbolo único)**" if particao["excede_orcamento"] else ""
                linhas.append(
                    f"  - partição {particao['indice']}: {particao['quantidade_simbolos']} símbolo(s) · "
                    f"contexto {particao['contexto_estimado_tokens']}/"
                    f"{particao['contexto_alvo_tokens']}/"
                    f"{particao['limite_contexto_tokens']} tokens (estimado/alvo/máximo)"
                    f"{excesso_alvo}{excesso} · "
                    + ", ".join(f"`{u}`" for u in particao["unidades"])
                )
    linhas += ["", "## Unidades prontas da campanha", ""]
    unidades = {u["id"]: u for u in plano["unidades_leitura"]}
    for unidade_id in campanha["unidades"]:
        unidade = unidades[unidade_id]
        toque = " · tocada" if unidade["tocado"] else ""
        fragmento = (
            f" · fragmento {unidade['indice_parte']}/{unidade['total_partes']} "
            f"de `{unidade['parte_de']}`"
            if "parte_de" in unidade else ""
        )
        origem_oversized = (
            " · origem oversized · custo original "
            f"{unidade['contexto_original_estimado_tokens']} tokens"
            if unidade["unidade_original_oversized"] else ""
        )
        excesso_alvo = " · acima do alvo" if unidade["excede_alvo"] else ""
        excesso = " · excede orçamento" if unidade["excede_orcamento"] else ""
        linhas.append(
            f"- `{unidade_id}` — {unidade['quantidade_simbolos']} símbolo(s){toque}"
            f"{fragmento}{origem_oversized} · "
            f"contexto {unidade['contexto_estimado_tokens']}/"
            f"{unidade['contexto_alvo_tokens']}/"
            f"{unidade['limite_contexto_tokens']} tokens (estimado/alvo/máximo)"
            f"{excesso_alvo}{excesso} · "
            f"{', '.join(unidade['arquivos'])} · âncora `{unidade['ancora']}`"
        )
        if unidade["contexto_relacionado"]:
            linhas.append("  - contexto relacionado: " + ", ".join(
                f"`{contexto['simbolo']}` ({contexto['direcao']} "
                f"{contexto['tipo_aresta']}, peso {contexto['peso']})"
                for contexto in unidade["contexto_relacionado"]
            ))
        linhas.extend(f"  - `{par['simbolo']}`@`{par['hash']}`" for par in unidade["simbolo_hashes"])
    if not campanha["unidades"]:
        linhas.append("- nenhuma")
    semantica = plano["cobertura_semantica"]
    significados = {
        "lido": "corpo lido por modelo ou humano",
        "herdado": "corpo idêntico a exemplar lido (`herdado_de`)",
        "estrutural": "contrato materializado pelo parser",
        "deterministico": "resolvido por sinais técnicos, sem resumo materializado",
        "pendente": "ainda exige leitura",
    }
    total_semantica = semantica["total"] or 1
    linhas += [
        "", "## Cobertura semântica (procedência)", "",
        "Buckets exaustivos e exclusivos: a soma fecha com o total de itens. "
        "Só `lido` é leitura de corpo; os demais afirmam menos e dizem o quanto.",
        "", "| bucket | símbolos | % do total | o que afirma |", "|---|---:|---:|---|",
    ]
    for nome in BUCKETS_SEMANTICOS:
        quantidade = semantica["buckets"][nome]
        linhas.append(
            f"| {nome} | {quantidade} | {100 * quantidade // total_semantica}% "
            f"| {significados[nome]} |"
        )
    linhas.append(
        f"| **resolvido** | **{semantica['resolvido']}** "
        f"| **{semantica['percentual_resolvido']}%** | tudo que não está pendente |"
    )
    linhas += ["", "| tier | total | lido | herdado | estrutural | determinístico | pendente | resolvido |",
               "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for tier in plano["modelos"]["ordem"]:
        contagem = semantica["por_tier"][tier]
        linhas.append(
            f"| {tier} | {contagem['total']} | {contagem['lido']} | {contagem['herdado']} "
            f"| {contagem['estrutural']} | {contagem['deterministico']} "
            f"| {contagem['pendente']} | {contagem['percentual_resolvido']}% |"
        )
    suficiencia = semantica["suficiencia"]
    marca = "**atingido**" if suficiencia["atingido"] else "não atingido"
    linhas += [
        "", "### Marco de suficiência", "",
        f"- critério: {suficiencia['criterio']}",
        f"- estado: {marca} — {suficiencia['resolvidas']}/{suficiencia['total']} "
        f"({suficiencia['percentual']}%) · pendentes {suficiencia['pendentes']}",
        f"- {suficiencia['significado']}",
    ]
    if not suficiencia["atingido"] and campanha["tier"] == "forte":
        linhas.append(
            f"- a campanha publicada cobre {campanha['quantidade_simbolos']} símbolo(s) "
            f"em {len(campanha['ondas'])} onda(s); é o caminho mais curto até o marco"
        )
    linhas += ["", "## Coberturas", "", "| eixo | atual | total | cobertura |", "|---|---:|---:|---:|"]
    for eixo, valor in plano["coberturas"].items():
        linhas.append(f"| {eixo.replace('_', ' ')} | {valor['atual']} | {valor['total']} | {valor['percentual']}% |")
    linhas += ["", "## Próxima campanha", ""]
    for tier in plano["modelos"]["ordem"]:
        fila = plano["filas"][tier]
        modelo = fila["modelo"] or "sem modelo"
        linhas.append(
            f"### {tier} — {modelo} · alvo/máximo "
            f"{fila['contexto_alvo_tokens']}/{fila['limite_contexto_tokens']} tokens"
        )
        if tier == "deterministico" and fila["simbolos"]:
            linhas.append(
                f"- {fila['total']} reclassificação(ões) indireta(s) pendente(s); "
                "não foram resolvidas por sinais técnicos e exigem leitura/reclassificação."
            )
            linhas.extend(f"- `{simbolo}`" for simbolo in fila["simbolos"])
        elif fila["proximo_lote"]:
            linhas.append(
                f"- campanha publicada com todos os {len(fila['proximo_lote'])} "
                "símbolo(s) pendentes deste tier; sem limite fixo de símbolos"
            )
            linhas.extend(f"- `{simbolo}`" for simbolo in fila["proximo_lote"])
        elif tier == "deterministico" and fila["concluidos"]:
            linhas.append(f"- {fila['concluidos']} item(ns) resolvidos por sinais técnicos; nenhuma chamada de modelo.")
        elif fila["total"]:
            linhas.append("- aguarda a conclusão do primeiro tier pendente; não integra a campanha atual")
        else:
            linhas.append("- fila vazia")
        linhas.append("")
    linhas += ["## Filas completas", ""]
    por_id = {item["simbolo"]: item for item in plano["itens"]}
    for tier in plano["modelos"]["ordem"]:
        fila = plano["filas"][tier]
        linhas.append(f"### {tier} (pendentes {fila['total']} · resolvidos {fila['concluidos']})")
        if tier == "deterministico":
            simbolos = fila["simbolos"] + fila["resolvidos"]
        else:
            simbolos = fila["simbolos"]
        for simbolo in simbolos:
            item = por_id[simbolo]
            estado = f" · estado {item['estado']}" if tier == "deterministico" else ""
            linhas.append(
                f"- {item['posicao']}. `{simbolo}` — {item['classe']} · risco {item['risco']} · "
                f"ambiguidade {item['ambiguidade']} · impacto {item['impacto']}{estado} · "
                f"motivo tier: {item['motivo_tier']} · {item['arquivo']}:{item['linha']}"
            )
        if not simbolos:
            linhas.append("- fila vazia")
        linhas.append("")
    linhas += ["## Inventário integral", ""]
    for item in plano["inventario_arquivos"]:
        linhas.append(
            f"- `{item['caminho']}` — {item['estado_planejamento']} · {item['motivo_planejamento']}"
        )
    linhas += ["", "## Avisos", ""]
    linhas.extend(f"- {aviso}" for aviso in plano["avisos"])
    if not plano["avisos"]:
        linhas.append("- nenhum")
    return "\n".join(linhas) + "\n"


# ---------------------------------------------------------------------------
# O handoff transporta o que o analista NÃO consegue derivar, e nada além.
#
# A régua não é estética. O handoff é lido para montar o prompt de cada
# partição, e todo byte aqui é byte que alguém carrega antes de despachar.
# Num handoff real de 127 unidades e 432 símbolos ele chegou a 865 KB
# (~288.000 tokens estimados) — mais que a janela útil de trabalho. Passando
# disso, o transporte estoura, entra compactação de contexto no meio da
# campanha, e o que foi lido some e é relido. Foi assim que uma onda passou de
# dez minutos sem classificar nada.
#
# Por isso o critério de cada campo é: o analista consegue obter isto de graça?
# Se sim, fica fora. Ele vai abrir o código da unidade de qualquer forma.
# ---------------------------------------------------------------------------

# Campos de `simbolos[]` publicados no handoff. Ficam de fora, por medição:
#
#   - `evidencias` (34% do peso de `simbolos`), `resumo` (7%) e `motivo_tier`
#     (8%): são a classificação PRELIMINAR do planner, exatamente o que o
#     analista vai substituir pela dele. Transportar para descartar é o pior
#     negócio possível, e pior que isso é o analista copiá-las como se fossem
#     leitura — foi o que produziu evento com `revisado=true` sem uma única
#     referência a `arquivo:linha`.
#   - `metricas_ast_local` e `metricas_ast_filhos` (19% somados): contador de
#     branch, await, throw e chamada é atalho de triagem, e o analista lê o
#     corpo inteiro da unidade de todo jeito. Não dá para publicá-las pela
#     metade: o contrato diz que contador ausente significa zero, então um
#     bloco truncado não economiza, mente.
CAMPOS_SIMBOLO_HANDOFF = (
    "tier", "classe", "estado", "risco", "ambiguidade", "impacto",
    # O piso é o que o planner estimou sem ler o corpo. Publicá-lo é o que
    # permite ao analista rebaixar com consciência: antes ele rebaixava o
    # DTO/enum como manda o contrato sem saber que havia piso, e só descobria
    # quando o símbolo reaparecia na fila da campanha seguinte.
    "piso_tier", "motivo_piso_tecnico",
    "arquivo", "linha", "kind", "lang", "tocado",
)

# Campos de `contexto_relacionado[]` publicados no handoff. `origem`, `motivo` e
# `hash` ficam de fora:
#
#   - `origem` é o outro lado da aresta e é SEMPRE derivável. Com
#     `direcao=entrada` ele é idêntico a `simbolo`; com `direcao=saida` ele é um
#     símbolo da própria unidade, já listado em `simbolos`. Em 592 itens de um
#     handoff real, 100% caíram nesses dois casos, ao custo de 74 KB.
#   - `motivo`, depois de cortado o prefixo derivável, sobra só a qualificação
#     da resolução. Nos mesmos 592 itens havia UM valor distinto, repetido 592
#     vezes, a 37 KB: `resolução exata na origem e conservadora no destino`.
#   - `hash` do vizinho não serve para nada aqui. O analista não emite evento
#     para o vizinho, e hash existe para comparar por igualdade exata o símbolo
#     que ele classifica.
CAMPOS_CONTEXTO_HANDOFF = (
    "simbolo", "direcao", "tipo_aresta", "peso", "resumo_vizinho",
)


def _contexto_enxuto(contexto: Any) -> list[dict[str, Any]]:
    """Projeta o contexto nos campos que carregam informação nova.

    `resumo_vizinho` vazio é omitido em vez de publicado como string vazia:
    metade dos itens de um handoff real não tinha vizinho lido, e chave vazia
    custa bytes para afirmar nada. Ausência significa "vizinho ainda não lido",
    que é exatamente o que o contrato já diz.
    """
    if not isinstance(contexto, list):
        return []
    enxuto: list[dict[str, Any]] = []
    for item in contexto:
        if not isinstance(item, dict):
            continue
        copia = {
            campo: copy.deepcopy(item[campo])
            for campo in CAMPOS_CONTEXTO_HANDOFF if campo in item
        }
        if not copia.get("resumo_vizinho"):
            copia.pop("resumo_vizinho", None)
        enxuto.append(copia)
    return enxuto


def _saude_parse_unidade(itens_da_unidade: list[dict[str, Any]]) -> dict[str, Any]:
    """Consolida a saúde de parse por unidade em vez de repetir por símbolo.

    Todos os símbolos de uma unidade vivem nos mesmos arquivos, então o bloco
    era idêntico dezenas de vezes no mesmo handoff. Aqui ele aparece uma vez, com
    a união dos arquivos deduplicada por caminho; o símbolo carrega apenas
    `parse_suspeito` quando divergir do íntegro.
    """
    arquivos: dict[str, Any] = {}
    estados: set[str] = set()
    suspeitas: list[Any] = []
    for item in itens_da_unidade:
        saude = item.get("saude_parse")
        if not isinstance(saude, dict):
            continue
        estados.add(str(saude.get("estado")))
        for arquivo in saude.get("arquivos") or []:
            if isinstance(arquivo, dict) and arquivo.get("caminho"):
                arquivos.setdefault(arquivo["caminho"], copy.deepcopy(arquivo))
        for suspeita in saude.get("fontes_suspeitas") or []:
            if suspeita not in suspeitas:
                suspeitas.append(copy.deepcopy(suspeita))
    estado = "integro" if estados == {"integro"} else next(
        (e for e in sorted(estados) if e != "integro"), "integro"
    )
    consolidado: dict[str, Any] = {
        "estado": estado,
        "arquivos": list(arquivos.values()),
    }
    if suspeitas:
        consolidado["fontes_suspeitas"] = suspeitas
    return consolidado


def montar_handoff_campanha(plano: dict[str, Any], quando: str) -> list[dict[str, Any]]:
    """Publica a onda corrente como linhas JSONL, com índice de ranges.

    O plano completo é grande por contrato — cobre todo nó e todo arquivo. Este
    recorte carrega exatamente o que uma onda precisa, e a forma importa tanto
    quanto o conteúdo: a linha 1 é o cabeçalho com o índice `partição → range de
    linhas`, e cada linha seguinte é uma unidade de leitura inteira.

    Isso existe para que ninguém varra o arquivo. O orquestrador lê só a linha 1
    e despacha cada partição com o seu range; o subagente abre exatamente as
    linhas dele. Antes, sem índice, achar a última partição custava atravessar o
    arquivo todo em blocos, e o orquestrador — que precisa sobreviver à campanha
    inteira — carregava o handoff completo no contexto.
    """
    campanha = plano["campanha"]
    itens = {item["simbolo"]: item for item in plano["itens"]}
    unidades = {u["id"]: u for u in plano["unidades_leitura"]}
    ondas = campanha.get("ondas") or []
    onda = copy.deepcopy(ondas[0]) if ondas else None
    cabecalho: dict[str, Any] = {
        "schema_version": SCHEMA,
        "quando": quando,
        "geracao_catalogo": copy.deepcopy(plano["geracao_catalogo"]),
        "campanha_id": campanha["id"],
        # Projeção da taxonomia do próprio plano, para o recorte publicar o
        # domínio de cada eixo sem lista escrita à mão no código: envelope
        # inteiro já foi rejeitado por `confianca="gerado"` e `classe="consulta"`,
        # valores que o analista inventou porque ninguém lhe disse os válidos.
        "taxonomia": copy.deepcopy(plano["taxonomia"]),
        "tier": campanha["tier"],
        "modelo": campanha["modelo"],
        "estado": campanha["estado"],
        "paralelismo": campanha["paralelismo"],
        "contexto_alvo_tokens_particao": campanha["contexto_alvo_tokens_particao"],
        "limite_contexto_tokens_particao": campanha["limite_contexto_tokens_particao"],
        "saida_maxima_tokens_particao": campanha.get("saida_maxima_tokens_particao"),
        "ondas_na_campanha": len(ondas),
        # Contrato de leitura do próprio arquivo, para o consumidor não precisar
        # inferir a forma nem reabrir o que já foi resolvido aqui.
        "formato": {
            "linhas": "uma unidade de leitura por linha, a partir da linha 2",
            "indice": "onda.particoes[*].linha_inicial e linha_final",
            "provenance_herdada": ["campanha_id", "geracao_catalogo"],
            "saude_parse": "publicada por unidade; símbolo traz parse_suspeito quando divergir",
            # Este arquivo não precisa ser aberto para despachar uma partição:
            # o comando abaixo devolve o recorte já pronto para o prompt.
            "recorte_por_particao": (
                "python .harness/planejar_mapeamento.py --prompt-particao <indice>"
            ),
            "campos_fora_por_design": (
                "evidencias, resumo, motivo_tier e metricas_ast_* do símbolo, e "
                "origem, motivo e hash do contexto: preliminares do planner ou "
                "deriváveis. O analista lê o corpo da unidade."
            ),
        },
        "onda": None,
        # Um envelope por partição, aplicado assim que a partição volta. O
        # caminho exato vai em cada partição; aqui fica só a forma do comando.
        "envelope_por_particao": True,
        "envelope_padrao": ".harness/eventos-<campanha_id>-onda-<indice>-p<particao>.jsonl",
        "comando_aplicacao": (
            "python .harness/planejar_mapeamento.py --aplicar-eventos <envelope da partição>"
        ),
    }
    if onda is None:
        return [cabecalho]
    # `campanha_id`, `geracao_catalogo` e `saude_parse` saem do símbolo: os dois
    # primeiros são herdados do cabeçalho, o terceiro sobe para a unidade. O que
    # sobra está em CAMPOS_SIMBOLO_HANDOFF, com o motivo de cada corte.
    campos_item = CAMPOS_SIMBOLO_HANDOFF
    linhas_unidades: list[dict[str, Any]] = []
    particoes = []
    # A linha 1 é o cabeçalho, então a primeira unidade cai na linha 2.
    proxima_linha = 2
    for particao in onda.get("particoes", []):
        ids_particao: list[str] = []
        linha_inicial = proxima_linha
        for unidade_id in particao.get("unidades", []):
            unidade = unidades[unidade_id]
            itens_da_unidade = [itens[s] for s in unidade["simbolos"]]
            simbolos = []
            for simbolo in unidade["simbolos"]:
                item = itens[simbolo]
                registro: dict[str, Any] = {
                    "simbolo": simbolo,
                    "hash": item["hash"],
                    "unidade_id": unidade_id,
                }
                registro.update({
                    campo: copy.deepcopy(item[campo])
                    for campo in campos_item if campo in item
                })
                saude_simbolo = item.get("saude_parse")
                if (
                    isinstance(saude_simbolo, dict)
                    and saude_simbolo.get("estado") != "integro"
                ):
                    registro["parse_suspeito"] = True
                simbolos.append(registro)
            linhas_unidades.append({
                "particao": particao["indice"],
                "id": unidade_id,
                "tier": unidade["tier"],
                "modelo": unidade["modelo"],
                "ancora": unidade["ancora"],
                "arquivos": list(unidade["arquivos"]),
                "quantidade_simbolos": unidade["quantidade_simbolos"],
                "contexto_estimado_tokens": unidade["contexto_estimado_tokens"],
                "contexto_alvo_tokens": unidade["contexto_alvo_tokens"],
                "limite_contexto_tokens": unidade["limite_contexto_tokens"],
                "saida_estimada_tokens": unidade["saida_estimada_tokens"],
                "excede_alvo": unidade["excede_alvo"],
                "excede_orcamento": unidade["excede_orcamento"],
                "unidade_original_oversized": unidade["unidade_original_oversized"],
                **({"parte_de": unidade["parte_de"],
                    "indice_parte": unidade["indice_parte"],
                    "total_partes": unidade["total_partes"]}
                   if "parte_de" in unidade else {}),
                "saude_parse": _saude_parse_unidade(itens_da_unidade),
                "contexto_relacionado": _contexto_enxuto(
                    unidade["contexto_relacionado"]
                ),
                "simbolos": simbolos,
            })
            ids_particao.append(unidade_id)
            proxima_linha += 1
        particoes.append({
            "indice": particao["indice"],
            "quantidade_simbolos": particao["quantidade_simbolos"],
            "contexto_estimado_tokens": particao["contexto_estimado_tokens"],
            "contexto_alvo_tokens": particao["contexto_alvo_tokens"],
            "limite_contexto_tokens": particao["limite_contexto_tokens"],
            "saida_estimada_tokens": particao["saida_estimada_tokens"],
            "saida_maxima_tokens": particao["saida_maxima_tokens"],
            "excede_alvo": particao["excede_alvo"],
            "excede_orcamento": particao["excede_orcamento"],
            "excede_saida": particao["excede_saida"],
            "envelope": (
                f".harness/eventos-{campanha['id']}-onda-{onda['indice']}"
                f"-p{particao['indice']}.jsonl"
            ),
            # O range é o índice: leia estas linhas e nada mais.
            "linha_inicial": linha_inicial,
            "linha_final": proxima_linha - 1,
            "unidades": ids_particao,
        })
    cabecalho["onda"] = {
        "indice": onda["indice"],
        "quantidade_simbolos": onda["quantidade_simbolos"],
        "contexto_estimado_tokens": onda["contexto_estimado_tokens"],
        "saida_estimada_tokens": onda["saida_estimada_tokens"],
        "excede_alvo": onda["excede_alvo"],
        "excede_orcamento": onda["excede_orcamento"],
        "excede_saida": onda["excede_saida"],
        "checkpoint": copy.deepcopy(onda["checkpoint"]),
        "particoes": particoes,
    }
    return [cabecalho, *linhas_unidades]


NOME_HANDOFF = "campanha-atual.jsonl"


def carregar_handoff_campanha(pasta: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Devolve (cabeçalho, unidades) do handoff publicado.

    Erro aqui é sempre de operação, não de dado: handoff ausente significa que o
    planner não rodou, e handoff de outra forma significa pipeline pela metade.
    Nos dois casos a mensagem diz o comando que resolve.
    """
    caminho = pasta / NOME_HANDOFF
    if not caminho.exists():
        raise ErroPlanejamento(
            f"{NOME_HANDOFF} ausente em {pasta} — rode "
            "`python .harness/planejar_mapeamento.py` para publicar a onda"
        )
    linhas = [
        linha for linha in caminho.read_text(encoding="utf-8").splitlines()
        if linha.strip()
    ]
    if not linhas:
        raise ErroPlanejamento(f"{NOME_HANDOFF} está vazio")
    try:
        cabecalho = json.loads(linhas[0])
    except json.JSONDecodeError as exc:
        raise ErroPlanejamento(f"{NOME_HANDOFF} linha 1 não é JSON válido: {exc}") from exc
    if not isinstance(cabecalho, dict) or cabecalho.get("schema_version") != SCHEMA:
        raise ErroPlanejamento(f"{NOME_HANDOFF} não está no schema {SCHEMA}")
    unidades: list[dict[str, Any]] = []
    for numero, linha in enumerate(linhas[1:], 2):
        try:
            unidades.append(json.loads(linha))
        except json.JSONDecodeError as exc:
            raise ErroPlanejamento(
                f"{NOME_HANDOFF} linha {numero} não é JSON válido: {exc}"
            ) from exc
    return cabecalho, unidades


def _rotulo_saude_parse(saude: Any) -> str:
    """Resume a saúde de parse da unidade em uma linha.

    O bloco completo lista cada arquivo com detalhe do parser. Para decidir
    leitura basta o estado e, quando não for íntegro, o que está suspeito — o
    resto seria transporte de novo.
    """
    if not isinstance(saude, dict):
        return "não medida"
    estado = saude.get("estado") or "?"
    if estado == "integro":
        return "íntegro"
    fontes = saude.get("fontes_suspeitas") or []
    detalhe = f" · suspeitas: {len(fontes)}" if fontes else ""
    return f"{estado}{detalhe} — parse suspeito nunca é econômico/determinístico"


def _taxonomia_do_recorte(
    cabecalho: dict[str, Any], pasta: Path | None,
) -> dict[str, Any]:
    """Domínio dos eixos para o recorte, sempre projetado do plano.

    O handoff já é publicação do plano, então o cabeçalho é a via barata. O
    fallback existe só para handoff publicado antes deste campo: lê a taxonomia
    de `plano-mapeamento.json`. Em nenhum dos dois caminhos há lista de valores
    escrita à mão aqui — mudar a taxonomia no plano muda o recorte.
    """
    taxonomia = cabecalho.get("taxonomia")
    if isinstance(taxonomia, dict) and taxonomia:
        return taxonomia
    if pasta is not None:
        plano = ler_json(pasta / "plano-mapeamento.json", obrigatorio=False)
        if isinstance(plano, dict) and isinstance(plano.get("taxonomia"), dict):
            return plano["taxonomia"]
    return {}


def render_cabecalho_onda(cabecalho: dict[str, Any]) -> str:
    """Emite o resumo da onda corrente, pronto para o orquestrador despachar.

    Existe porque ler o handoff é negado por configuração, e com razão: a linha 1
    embute a lista de ids de unidade de cada partição mais `linha_inicial`/
    `linha_final`, então "leia só a linha 1" nunca foi cabeçalho enxuto. O que o
    orquestrador de fato precisa — tier, modelo, paralelismo, quantas partições
    e o checkpoint — é extração determinística, e determinística é do Python.

    Nada por unidade sai daqui, e o índice de linhas tampouco: publicá-lo
    convidaria de volta o recorte à mão que `--prompt-particao` existe para
    eliminar.
    """
    geracao = cabecalho.get("geracao_catalogo") or {}
    onda = cabecalho.get("onda")
    L: list[str] = [
        f"# campanha {cabecalho.get('campanha_id')} · estado {cabecalho.get('estado')}",
        f"# tier {cabecalho.get('tier')} · modelo {cabecalho.get('modelo')} · "
        f"paralelismo {cabecalho.get('paralelismo')}",
        f"# geração {geracao.get('id')} · origem {geracao.get('origem')} · "
        f"head {geracao.get('head')} · dirty {geracao.get('dirty')}",
        f"# {cabecalho.get('ondas_na_campanha')} onda(s) na campanha",
        "",
        "orçamento por partição: leitura alvo "
        f"{cabecalho.get('contexto_alvo_tokens_particao')} · máximo "
        f"{cabecalho.get('limite_contexto_tokens_particao')} · saída máxima "
        f"{cabecalho.get('saida_maxima_tokens_particao')} tokens estimados",
    ]
    if not isinstance(onda, dict):
        L.append("")
        L.append("nenhuma onda publicada: não há trabalho de modelo pendente")
        return "\n".join(L)
    particoes = onda.get("particoes") or []
    L.extend([
        "",
        f"## onda {onda.get('indice')} · {len(particoes)} partição(ões) · "
        f"{onda.get('quantidade_simbolos')} símbolo(s)",
        f"estimado: leitura {onda.get('contexto_estimado_tokens')} · saída "
        f"{onda.get('saida_estimada_tokens')} tokens",
    ])
    for bandeira, aviso in (
        ("excede_alvo", "a onda excede o ALVO de leitura"),
        ("excede_orcamento", "a onda excede o MÁXIMO de leitura"),
        ("excede_saida", "a onda excede o orçamento de SAÍDA"),
    ):
        if onda.get(bandeira):
            L.append(f"ATENÇÃO: {aviso}")
    L.extend([
        "",
        "partições (recorte de cada uma: `harness_particao <indice>` pela MCP, "
        "ou `--prompt-particao <indice>` pelo planner):",
    ])
    for particao in particoes:
        marcas = [
            marca for bandeira, marca in (
                ("excede_alvo", "excede-alvo"),
                ("excede_orcamento", "excede-máximo"),
                ("excede_saida", "excede-saída"),
            ) if particao.get(bandeira)
        ]
        sufixo = f" · ATENÇÃO: {', '.join(marcas)}" if marcas else ""
        L.append(
            f"  {particao.get('indice')}: {particao.get('quantidade_simbolos')} "
            f"símbolo(s) · leitura {particao.get('contexto_estimado_tokens')} · "
            f"saída {particao.get('saida_estimada_tokens')} tokens · envelope "
            f"{particao.get('envelope')}{sufixo}"
        )
    checkpoint = onda.get("checkpoint") or {}
    L.extend([
        "",
        "checkpoint:",
        f"  ao fechar a onda: {checkpoint.get('apos_persistir')}",
        f"  replanejar obrigatório: {checkpoint.get('replanejar_obrigatorio')}",
        "",
        f"aplicação: {cabecalho.get('comando_aplicacao')}",
    ])
    return "\n".join(L)


def render_prompt_particao(
    cabecalho: dict[str, Any], unidades: list[dict[str, Any]], indice: int,
    pasta: Path | None = None,
) -> str:
    """Emite o recorte de UMA partição, pronto para colar no prompt do analista.

    Existe para tirar o orquestrador do caminho dos dados. Antes, ele abria o
    handoff inteiro e recopiava cada partição à mão: com 865 KB de arquivo, isso
    são ~288.000 tokens atravessando o contexto de quem só precisa despachar
    três subagentes. A ferramenta de leitura corta em bytes enquanto o agente
    pede em linhas, então ele nem conseguia acertar o range de primeira — media
    vinte leituras do mesmo arquivo, estourava a janela, sofria compactação e
    relia. O recorte é determinístico; então quem o faz é o Python.

    `simbolo` e `hash` saem verbatim, um por linha, porque o planner os compara
    por igualdade exata contra o catálogo na hora de aplicar o envelope: um
    caractere alterado rejeita o evento e retém a unidade inteira dele.
    """
    onda = cabecalho.get("onda") or {}
    particoes = onda.get("particoes") or []
    alvo = next((p for p in particoes if p.get("indice") == indice), None)
    if alvo is None:
        disponiveis = ", ".join(str(p.get("indice")) for p in particoes) or "nenhuma"
        raise ErroPlanejamento(
            f"partição {indice} não existe na onda corrente; disponíveis: {disponiveis}"
        )
    ids = list(alvo.get("unidades") or [])
    por_id = {u.get("id"): u for u in unidades}
    faltando = [i for i in ids if i not in por_id]
    if faltando:
        raise ErroPlanejamento(
            f"{NOME_HANDOFF} não publicou {len(faltando)} unidade(s) da partição "
            f"{indice}: {', '.join(faltando[:3])} — republique o plano"
        )
    geracao = (cabecalho.get("geracao_catalogo") or {}).get("id")
    L: list[str] = [
        f"# Partição {indice} de {len(particoes)} · onda {onda.get('indice')} de "
        f"{cabecalho.get('ondas_na_campanha')} · campanha {cabecalho.get('campanha_id')}",
        f"# tier {cabecalho.get('tier')} · modelo {cabecalho.get('modelo')} · "
        f"geração {geracao}",
        f"# {len(ids)} unidade(s) · {alvo.get('quantidade_simbolos')} símbolo(s)",
        "",
        f"envelope (grave exatamente aqui): {alvo.get('envelope')}",
        "cabeçalho do envelope, primeira linha, copie exatamente:",
        f'  {{"schema_version":{SCHEMA},"geracao_catalogo":"{geracao}",'
        f'"campanha_id":"{cabecalho.get("campanha_id")}",'
        f'"agente":"mapear-{cabecalho.get("tier")}","modelo":"{cabecalho.get("modelo")}"}}',
        "não escreva nos eventos (o planner preenche pelo cabeçalho): "
        "tipo, taxonomia, origem, agente, modelo, campanha_id, geracao_catalogo",
        "cada evento: unidade_id, simbolo, hash, classe, risco, ambiguidade, "
        "impacto, confianca, tier, evidencias, resumo, revisado",
        "revisado=true exige ao menos uma evidência com arquivo:linha (ex.: Pedido.cs:42)",
        "antes de entregar: valide o envelope com `harness_validar_envelope` "
        "quando a ferramenta estiver disponível (sem ela, o orquestrador valida "
        "com --validar-eventos e devolve a lista); corrija TODAS as linhas "
        "listadas de uma vez e valide de novo até 0 erro(s)",
        "",
        f"orçamento de leitura: alvo {alvo.get('contexto_alvo_tokens')} · "
        f"máximo {alvo.get('limite_contexto_tokens')} tokens estimados "
        f"(estimado para esta partição: {alvo.get('contexto_estimado_tokens')})",
        f"orçamento de saída: máximo {alvo.get('saida_maxima_tokens')} tokens "
        f"estimados (estimado: {alvo.get('saida_estimada_tokens')})",
    ]
    for bandeira, aviso in (
        ("excede_alvo", "esta partição excede o ALVO de leitura"),
        ("excede_orcamento", "esta partição excede o MÁXIMO de leitura: devolva `replanejar`"),
        ("excede_saida", "esta partição excede o orçamento de SAÍDA"),
    ):
        if alvo.get(bandeira):
            L.append(f"ATENÇÃO: {aviso}")
    taxonomia = _taxonomia_do_recorte(cabecalho, pasta)
    if taxonomia:
        L.append("")
        L.append(
            "valores aceitos pelo overlay (taxonomia "
            f"{taxonomia.get('id')}), em português e sem acento — qualquer outro "
            "retém a UNIDADE inteira para correção:"
        )
        for eixo, chave in (
            ("classe", "classes"), ("tier", "tiers"),
            ("risco/ambiguidade/impacto", "niveis"), ("confianca", "confiancas"),
        ):
            valores = taxonomia.get(chave) or []
            if valores:
                L.append(f"  {eixo}: {', '.join(str(v) for v in valores)}")
    L.append("")
    L.append("Não abra o handoff. Tudo que você precisa está abaixo; o que você")
    L.append("abre é o CÓDIGO, pelo arquivo:linha de cada símbolo.")
    for ordem, unidade_id in enumerate(ids, 1):
        unidade = por_id[unidade_id]
        L.append("")
        L.append(f"## unidade {unidade_id}  ({ordem}/{len(ids)})")
        L.append(f"   âncora: {unidade.get('ancora')}")
        L.append(f"   arquivos: {', '.join(unidade.get('arquivos') or [])}")
        L.append(f"   saúde de parse: {_rotulo_saude_parse(unidade.get('saude_parse'))}")
        if unidade.get("unidade_original_oversized"):
            L.append(
                f"   FRAGMENTO de unidade oversized: parte "
                f"{unidade.get('indice_parte')} de {unidade.get('total_partes')} "
                f"de {unidade.get('parte_de')}"
            )
        contexto = unidade.get("contexto_relacionado") or []
        if contexto:
            L.append("   contexto relacionado (não transfere revisão; não marque `revisado` por ele):")
            for c in contexto:
                resumo = c.get("resumo_vizinho")
                sufixo = f" — {resumo}" if resumo else " — (vizinho ainda não lido)"
                L.append(
                    f"     - {c.get('simbolo')} [{c.get('direcao')} "
                    f"{c.get('tipo_aresta')}, peso {c.get('peso')}]{sufixo}"
                )
        simbolos = unidade.get("simbolos") or []
        L.append(f"   símbolos ({len(simbolos)}) — copie simbolo e hash caractere por caractere:")
        for s in simbolos:
            L.append(f"     - unidade_id: {unidade_id}")
            L.append(f"       simbolo:    {s.get('simbolo')}")
            L.append(f"       hash:       {s.get('hash')}")
            L.append(
                f"       em:         {s.get('arquivo')}:{s.get('linha')} "
                f"[{s.get('kind')}/{s.get('lang')}]"
            )
            preliminar = " ".join(
                f"{campo}={s.get(campo)}"
                for campo in ("tier", "classe", "risco", "ambiguidade", "impacto", "estado")
                if s.get(campo) is not None
            )
            L.append(f"       preliminar do planner (você julga de novo): {preliminar}")
            piso = s.get("piso_tier")
            if piso:
                L.append(
                    f"       piso técnico: {piso} — {s.get('motivo_piso_tecnico')}"
                )
                L.append(
                    "       o piso é estimado SEM ler o corpo: rebaixar abaixo "
                    "dele é aceito quando você marca revisado=true"
                )
            if s.get("parse_suspeito"):
                L.append("       PARSE SUSPEITO: não classifique como econômico/determinístico")
            if s.get("tocado"):
                L.append("       tocado pela deriva desde o último plano")
    L.append("")
    return "\n".join(L) + "\n"


def construir_plano(
    pasta: Path, catalogo: dict[str, Any], config: dict[str, Any],
    eventos: list[dict[str, Any]], avisos: list[str], quando: str,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    docs = documentos(pasta)
    grafo = indice_grafo(catalogo)
    deriva = carregar_deriva_atual(pasta, catalogo, avisos)
    tocados = simbolos_tocados(deriva, catalogo)
    itens: list[dict[str, Any]] = []
    total_nos = len(catalogo["nos"])
    _registrar_progresso(
        "classificando simbolos", 0, total_nos,
        f"arestas={len(catalogo['arestas'])}", forcar=True,
    )
    for indice_no, no in enumerate(catalogo["nos"], 1):
        decisao = classificar(no, grafo, docs)
        item = {
            "simbolo": no["id"],
            "hash": no["hash"],
            "kind": no["kind"],
            "lang": no["lang"],
            "arquivo": no["arquivo"],
            "linha": no["linha"],
            "tocado": no["id"] in tocados,
            **decisao,
        }
        if eh_identidade_assinada(no):
            item.update({
                campo: no[campo]
                for campo in ("nome", "dono", "id_base", "assinatura", "digest")
            })
        itens.append(item)
        if indice_no % 100 == 0 or indice_no == total_nos:
            _registrar_progresso(
                "classificando simbolos", indice_no, total_nos,
                f"itens={len(itens)}",
            )
    _registrar_progresso(
        "classificacao concluida", total_nos, total_nos,
        f"itens={len(itens)}", forcar=True,
    )
    _registrar_progresso(
        "aplicando overlay e ordenando itens",
        detalhe=f"eventos={len(eventos)}", forcar=True,
    )
    aplicar_overlay(catalogo, eventos, itens, avisos)
    # Depois do overlay: a herança só existe quando o exemplar já foi lido.
    aplicar_heranca_por_hash(catalogo, itens, avisos)
    # E depois da herança: o apoio lateral também depende de saber quem foi lido.
    rebaixar_medio_com_apoio_lateral(catalogo, itens, avisos)
    itens = ordenar_itens(itens, config)
    inventario = montar_inventario(catalogo, itens)
    coberturas = montar_coberturas(itens, inventario, docs)
    cobertura_semantica = montar_cobertura_semantica(itens)
    _registrar_progresso(
        "montando unidades de leitura",
        detalhe=f"itens={len(itens)} inventario={len(inventario)}", forcar=True,
    )
    unidades = montar_unidades_leitura(catalogo, itens, config)
    _registrar_progresso(
        "montando campanha",
        detalhe=f"unidades={len(unidades)}", forcar=True,
    )
    campanha = montar_campanha(
        unidades, config, catalogo.get("geracao", {}), avisos,
        {no["id"]: no for no in catalogo["nos"]},
    )
    _registrar_progresso(
        "campanha concluida",
        detalhe=f"tier={campanha.get('tier')} ondas={len(campanha.get('ondas', []))}",
        forcar=True,
    )
    filas = montar_filas(itens, config, campanha)
    anterior = ler_json(pasta / "plano-mapeamento.json", obrigatorio=False)
    mudancas = comparar_planos(anterior, itens)
    plano = {
        "schema_version": SCHEMA,
        "taxonomia": {
            "id": config["taxonomia"],
            "classes": list(CLASSES),
            "tiers": list(TIERS),
            "niveis": list(NIVEIS),
            "confiancas": list(CONFIANCAS),
        },
        "quando": quando,
        "geracao_catalogo": copy.deepcopy(catalogo.get("geracao", {})),
        "modelos": copy.deepcopy(config),
        "campanha": campanha,
        "unidades_leitura": unidades,
        "coberturas": coberturas,
        "cobertura_semantica": cobertura_semantica,
        "filas": filas,
        "itens": itens,
        "inventario_arquivos": inventario,
        "avisos": sorted(set(avisos)),
    }
    return plano, mudancas


def envelopes_pendentes(pasta: Path) -> list[Path]:
    """Envelopes com conteúdo. Arquivo vazio é rastro de partição abortada antes
    de gravar o primeiro byte: não há leitura paga a proteger, e travar o
    pipeline por ele era falso positivo."""
    return sorted(p for p in pasta.glob("eventos-*.jsonl") if p.stat().st_size > 0 and p.read_text(
        encoding="utf-8-sig", errors="replace").strip())


def executar(
    raiz: Path, sem_telemetria: bool, pasta: Path | None = None,
    ignorar_envelopes_pendentes: bool = False,
) -> dict[str, Any]:
    raiz = raiz.resolve()
    pasta = pasta.resolve() if pasta is not None else raiz / ".harness"
    if not pasta.is_dir():
        raise ErroPlanejamento(f"diretório .harness ausente em {raiz}")
    # Replanejar troca a campanha, e envelope de campanha antiga é recusado na
    # aplicação: a leitura de modelo já paga se perde. Era o que acontecia quando
    # o orquestrador replanejava depois de cada partição, no meio da onda.
    pendentes = envelopes_pendentes(pasta)
    if pendentes and not ignorar_envelopes_pendentes:
        raise ErroPlanejamento(
            f"{len(pendentes)} envelope(s) pendente(s): "
            + ", ".join(p.name for p in pendentes[:5])
            + (" …" if len(pendentes) > 5 else "")
            + ". Replanejar agora mudaria a campanha e jogaria fora essa leitura. "
            "Aplique cada um com --aplicar-eventos (e corrija o que ficar retido); "
            "só se for lixo de onda abortada, rode de novo com "
            "--ignorar-envelopes-pendentes"
        )
    _registrar_progresso(
        "inicio do planejamento",
        detalhe=f"raiz={raiz} harness={pasta}", forcar=True,
    )
    with BloqueioExclusivoPlanejamento(pasta):
        config = validar_modelos(
            ler_json(pasta / "modelos-mapeamento.json"),
            pasta / "modelos-mapeamento.json",
        )
        catalogo_bruto = ler_json(pasta / "catalogo.json")
        if not isinstance(catalogo_bruto, dict):
            raise ErroPlanejamento("catalogo.json deve conter um objeto")
        catalogo, avisos_catalogo = normalizar_catalogo(catalogo_bruto)
        validar_geracao_atual(
            catalogo_bruto, raiz, "catalogo.json no início do planejamento",
        )
        eventos, avisos_overlay = ler_overlay(
            pasta / "mapa-semantico.jsonl", config["taxonomia"],
        )
        _registrar_progresso(
            "entradas validadas",
            detalhe=(
                f"nos={len(catalogo['nos'])} arestas={len(catalogo['arestas'])} "
                f"eventos={len(eventos)}"
            ),
            forcar=True,
        )
        quando = agora()
        plano, mudancas = construir_plano(
            pasta, catalogo, config, eventos,
            avisos_catalogo + avisos_overlay, quando,
        )
        _registrar_progresso(
            "serializando plano",
            detalhe=f"itens={len(plano['itens'])} unidades={len(plano['unidades_leitura'])}",
            forcar=True,
        )
        conteudos = {
            pasta / "plano-mapeamento.json": (
                json.dumps(plano, ensure_ascii=False, indent=2) + "\n"
            ),
            pasta / "plano-mapeamento.md": render_plano(plano),
            pasta / "reclassificacoes.md": render_reclassificacoes(mudancas, quando),
            # JSONL compacto e sem indentação: o handoff é lido por range de
            # linhas, e indentar multiplicava o arquivo por whitespace que
            # ninguém consome.
            pasta / "campanha-atual.jsonl": "".join(
                json.dumps(linha, ensure_ascii=False, separators=(",", ":")) + "\n"
                for linha in montar_handoff_campanha(plano, quando)
            ),
        }
        if not sem_telemetria:
            evento_telemetria = {
                "schema_version": SCHEMA,
                "tipo": "execucao-planejamento",
                "quando": quando,
                "geracao_catalogo": plano["geracao_catalogo"]["id"],
                "itens": len(plano["itens"]),
                "inventario": len(plano["inventario_arquivos"]),
                "filas": {
                    tier: {
                        "pendentes": plano["filas"][tier]["total"],
                        "contexto_alvo_tokens": plano["filas"][tier]["contexto_alvo_tokens"],
                        "limite_contexto_tokens": plano["filas"][tier]["limite_contexto_tokens"],
                    }
                    for tier in TIERS
                },
                "estimativa": {
                    "chars_por_token_estimado": plano["modelos"]["execucao"]["chars_por_token_estimado"],
                },
                "campanha": {
                    "id": plano["campanha"]["id"],
                    "tier": plano["campanha"]["tier"],
                    "simbolos": plano["campanha"]["quantidade_simbolos"],
                    "ondas": len(plano["campanha"]["ondas"]),
                    "contexto_alvo_tokens_particao": plano["campanha"]["contexto_alvo_tokens_particao"],
                    "limite_contexto_tokens_particao": plano["campanha"]["limite_contexto_tokens_particao"],
                    "contexto_estimado_tokens": sum(
                        onda["contexto_estimado_tokens"]
                        for onda in plano["campanha"]["ondas"]
                    ),
                    "excede_alvo": any(
                        onda["excede_alvo"] for onda in plano["campanha"]["ondas"]
                    ),
                    "excede_orcamento": any(
                        onda["excede_orcamento"] for onda in plano["campanha"]["ondas"]
                    ),
                },
                "avisos": len(plano["avisos"]),
            }
            caminho_telemetria = pasta / "telemetria-mapeamento.jsonl"
            conteudos[caminho_telemetria] = acrescentar_linha_jsonl(
                ler_texto(caminho_telemetria), evento_telemetria,
            )
        _registrar_progresso(
            "validando e publicando artefatos",
            detalhe=f"arquivos={len(conteudos)}", forcar=True,
        )
        validar_plano_publicacao(conteudos)
        validar_geracao_atual(
            catalogo_bruto, raiz,
            "catalogo.json imediatamente antes de publicar o plano",
        )
        publicar_lote_atomico(conteudos)
        _registrar_progresso(
            "planejamento concluido",
            detalhe=f"arquivos={len(conteudos)}", forcar=True,
        )
        return plano


def main() -> int:
    for _fluxo in (sys.stdout, sys.stderr):
        try:
            _fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
    parser = argparse.ArgumentParser(
        description="Gera plano semântico schema 2 a partir do catálogo técnico."
    )
    parser.add_argument(
        "--raiz", default=None,
        help="raiz do repositório; por padrão usa o pai do diretório deste script",
    )
    parser.add_argument(
        "--harness-dir", default=None,
        help="diretório de entrada/saída; uso interno do instalador atômico",
    )
    parser.add_argument(
        "--sem-telemetria", action="store_true",
        help="não acrescenta evento em telemetria-mapeamento.jsonl",
    )
    parser.add_argument(
        "--aplicar-eventos", metavar="ARQUIVO",
        help=(
            "valida o envelope inteiro, acrescenta atomicamente ao overlay as "
            "unidades íntegras e deixa no envelope só as unidades com defeito, "
            "listando todos os erros; não regenera o plano. Saída 0 = tudo "
            f"aplicado, {CODIGO_SAIDA_PARCIAL} = parcial, 2 = nada aplicado"
        ),
    )
    parser.add_argument(
        "--validar-eventos", metavar="ARQUIVO",
        help=(
            "mesma validação de --aplicar-eventos, sem escrever nada e sem lock; "
            "lista todos os erros de uma vez. Saída 0 = sem erros, 2 = com erros"
        ),
    )
    parser.add_argument(
        "--ignorar-envelopes-pendentes", action="store_true",
        help=(
            "regenera o plano mesmo com .harness/eventos-*.jsonl pendente. O "
            "envelope pendente deixa de poder ser aplicado: use só para descartar "
            "de propósito o lixo de uma onda abortada"
        ),
    )
    parser.add_argument(
        "--prompt-particao", metavar="INDICE", type=int,
        help=(
            "imprime o recorte da partição da onda corrente, pronto para o "
            "prompt do analista; leitura pura, não regenera nada"
        ),
    )
    parser.add_argument(
        "--cabecalho-onda", action="store_true",
        help=(
            "imprime o resumo da onda corrente — tier, modelo, paralelismo, "
            "partições, orçamentos e checkpoint; leitura pura, não regenera nada"
        ),
    )
    parser.add_argument(
        "--saida", metavar="ARQUIVO", default=None,
        help=(
            "com --prompt-particao, grava o recorte neste arquivo, que precisa "
            "ficar dentro de .harness/, e imprime só o caminho"
        ),
    )
    parser.add_argument(
        "--reabrir", metavar="SIMBOLO", default=None,
        help=(
            "devolve à fila um símbolo já revisado, acrescentando ao overlay um "
            "evento revisado=false sob o lock; não regenera o plano"
        ),
    )
    argumentos = parser.parse_args()
    raiz = Path(argumentos.raiz).expanduser().resolve() if argumentos.raiz else Path(__file__).resolve().parent.parent
    pasta = Path(argumentos.harness_dir).expanduser().resolve() if argumentos.harness_dir else None
    try:
        if argumentos.saida is not None and argumentos.prompt_particao is None:
            raise ErroPlanejamento("--saida só vale junto de --prompt-particao")
        if argumentos.cabecalho_onda:
            if argumentos.prompt_particao is not None:
                raise ErroPlanejamento(
                    "--cabecalho-onda e --prompt-particao são consultas distintas; "
                    "rode uma de cada vez"
                )
            pasta_handoff = pasta if pasta is not None else raiz / ".harness"
            cabecalho, _ = carregar_handoff_campanha(pasta_handoff)
            print(render_cabecalho_onda(cabecalho))
            return 0
        if argumentos.prompt_particao is not None:
            # Leitura pura: o recorte é determinístico, então não faz sentido o
            # orquestrador transportar o handoff no contexto para produzi-lo.
            pasta_handoff = pasta if pasta is not None else raiz / ".harness"
            cabecalho, unidades = carregar_handoff_campanha(pasta_handoff)
            recorte = render_prompt_particao(
                cabecalho, unidades, argumentos.prompt_particao, pasta_handoff,
            )
            if argumentos.saida is not None:
                # Recorte pequeno volta inline pelo stdout e o orquestrador
                # acaba recopiando o texto para o prompt — o transporte que o
                # arquivo existe para evitar. Escrita confinada a .harness/,
                # como todo o resto que este script publica.
                destino = Path(argumentos.saida).expanduser()
                if not destino.is_absolute():
                    destino = pasta_handoff / destino
                destino = destino.resolve()
                pasta_resolvida = pasta_handoff.resolve()
                if pasta_resolvida not in destino.parents:
                    raise ErroPlanejamento(
                        f"--saida precisa ficar dentro de {pasta_resolvida}: "
                        f"{destino}"
                    )
                destino.parent.mkdir(parents=True, exist_ok=True)
                destino.write_text(recorte, encoding="utf-8", newline="\n")
                print(destino)
                return 0
            # UTF-8 nos bytes, sem depender do codepage do console. Esta saída é
            # colada no prompt de um subagente: acento virando mojibake no meio
            # de uma instrução é ruído que o modelo tenta interpretar.
            fluxo = getattr(sys.stdout, "buffer", None)
            if fluxo is not None:
                fluxo.write(recorte.encode("utf-8"))
                fluxo.flush()
            else:
                sys.stdout.write(recorte)
            return 0
        if argumentos.reabrir is not None:
            pasta_reabertura = pasta if pasta is not None else raiz / ".harness"
            resumo_reabertura = reabrir_simbolo(
                pasta_reabertura, argumentos.reabrir, raiz,
            )
            print(
                f"símbolo reaberto: {resumo_reabertura['simbolo']}@"
                f"{resumo_reabertura['hash']} · tier {resumo_reabertura['tier']} "
                f"· origem anterior {resumo_reabertura['origem_anterior']} — "
                "rode `python .harness/planejar_mapeamento.py` para vê-lo na fila"
            )
            return 0
        if argumentos.validar_eventos is not None:
            caminho_envelope = Path(argumentos.validar_eventos).expanduser().resolve()
            pasta_validacao = pasta if pasta is not None else raiz / ".harness"
            resumo = aplicar_eventos_transacional(
                pasta_validacao, caminho_envelope, raiz, somente_validar=True,
            )
            print(render_resultado_envelope(resumo, somente_validar=True))
            return 2 if resumo["erros"] else 0
        if argumentos.aplicar_eventos is not None:
            caminho_envelope = Path(argumentos.aplicar_eventos).expanduser().resolve()
            pasta_aplicacao = pasta if pasta is not None else raiz / ".harness"
            resumo = aplicar_eventos_transacional(pasta_aplicacao, caminho_envelope, raiz)
            print(render_resultado_envelope(resumo, somente_validar=False))
            if resumo["eventos"] == 0:
                # Nada entrou: o envelope fica como estava, com todos os erros listados.
                return 2
            if resumo["eventos_rejeitados"]:
                # Parte entrou; o envelope foi reescrito só com o que falta corrigir.
                return CODIGO_SAIDA_PARCIAL
            if (caminho_envelope.parent == pasta_aplicacao.resolve()
                    and caminho_envelope.name.startswith("eventos-")):
                try:
                    caminho_envelope.unlink()
                except OSError as exc:
                    print(f"aviso: envelope aplicado, mas não foi apagado ({exc})",
                          file=sys.stderr, flush=True)
            return 0
        plano = executar(
            raiz, argumentos.sem_telemetria, pasta,
            ignorar_envelopes_pendentes=argumentos.ignorar_envelopes_pendentes,
        )
    except KeyboardInterrupt:
        print(
            "planejamento interrompido pelo usuario (Ctrl+C); codigo de saida 130",
            file=sys.stderr, flush=True,
        )
        return 130
    except ErroPlanejamento as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2
    totais = ", ".join(f"{tier}={plano['filas'][tier]['total']}" for tier in TIERS)
    print(
        f"plano schema {SCHEMA}: {len(plano['itens'])} símbolos, "
        f"{len(plano['inventario_arquivos'])} arquivos · {totais}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
