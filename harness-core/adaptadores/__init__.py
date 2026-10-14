"""Registry extensível dos adaptadores HTTP suportados."""
from __future__ import annotations

from .contrato import ContextoAdaptador, ResultadoAdaptador
from .express import AdaptadorExpress
from .fastify import AdaptadorFastify
from .nestjs import AdaptadorNestJS


ADAPTADORES = (AdaptadorExpress(), AdaptadorFastify(), AdaptadorNestJS())


def executar_adaptadores(contexto: ContextoAdaptador) -> ResultadoAdaptador:
    resultado = ResultadoAdaptador()
    for adaptador in ADAPTADORES:
        resultado.estender(adaptador.detectar(contexto))
    return resultado.ordenar()


__all__ = ["ADAPTADORES", "ContextoAdaptador", "ResultadoAdaptador", "executar_adaptadores"]
