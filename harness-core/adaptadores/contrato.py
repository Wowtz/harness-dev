"""Contrato estável para adaptadores de frameworks HTTP Node/TypeScript."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True, order=True)
class EndpointDetectado:
    framework: str
    verbo: str
    rota: str
    linha: int
    receptor: str = ""
    handler: str = ""
    classe: str = ""
    metodo: str = ""
    evidencia: str = ""


@dataclass(frozen=True, order=True)
class ProviderDetectado:
    framework: str
    classe: str
    linha: int
    evidencia: str


@dataclass
class ResultadoAdaptador:
    endpoints: list[EndpointDetectado] = field(default_factory=list)
    providers: list[ProviderDetectado] = field(default_factory=list)

    def estender(self, outro: "ResultadoAdaptador") -> None:
        self.endpoints.extend(outro.endpoints)
        self.providers.extend(outro.providers)

    def ordenar(self) -> "ResultadoAdaptador":
        self.endpoints = sorted(set(self.endpoints))
        self.providers = sorted(set(self.providers))
        return self


@dataclass(frozen=True)
class ContextoAdaptador:
    arquivo: str
    linguagem: str
    fonte: str
    raiz_ast: Any


class Adaptador(Protocol):
    nome: str

    def detectar(self, contexto: ContextoAdaptador) -> ResultadoAdaptador:
        """Retorna somente achados sustentados por literais/decorators no arquivo."""
        ...


def iterar_nos(no: Any):
    yield no
    for filho in getattr(no, "children", ()):
        yield from iterar_nos(filho)


def texto_no(no: Any, fonte: str) -> str:
    return fonte.encode("utf-8")[no.start_byte:no.end_byte].decode("utf-8", errors="replace")


def linha_de_offset(fonte: str, offset: int) -> int:
    return fonte.count("\n", 0, offset) + 1
