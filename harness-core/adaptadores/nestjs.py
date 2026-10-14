"""Detecção de controllers/providers NestJS baseada somente em decorators literais ou vazios."""
from __future__ import annotations

import re

from .contrato import (
    ContextoAdaptador,
    EndpointDetectado,
    ProviderDetectado,
    ResultadoAdaptador,
    iterar_nos,
    texto_no,
)


_VERBOS = {"Get": "GET", "Post": "POST", "Put": "PUT", "Delete": "DELETE", "Patch": "PATCH"}
_DEC_ROTA = re.compile(
    r"@(?P<nome>Controller|Get|Post|Put|Delete|Patch)\s*\(\s*"
    r"(?:(?P<q>['\"])(?P<rota>(?:\\.|[^\\'\"])*)(?P=q))?\s*\)"
)
_DEC_INJECTABLE = re.compile(r"@Injectable\s*\(")


def _decoradores(no, fonte: str) -> list[str]:
    candidatos = [
        texto_no(filho, fonte)
        for filho in getattr(no, "children", ())
        if getattr(filho, "type", "") == "decorator"
    ]
    pai = getattr(no, "parent", None)
    if pai is not None:
        irmaos = list(getattr(pai, "named_children", ()) or getattr(pai, "children", ()))
        try:
            indice = irmaos.index(no)
        except ValueError:
            indice = -1
        for anterior in reversed(irmaos[:indice] if indice >= 0 else []):
            if getattr(anterior, "type", "") != "decorator":
                break
            candidatos.append(texto_no(anterior, fonte))
    return list(dict.fromkeys(reversed(candidatos)))


def _nome(no, fonte: str) -> str:
    campo = no.child_by_field_name("name")
    return texto_no(campo, fonte) if campo is not None else ""


class AdaptadorNestJS:
    nome = "nestjs"

    def detectar(self, contexto: ContextoAdaptador) -> ResultadoAdaptador:
        fonte = contexto.fonte
        if "@nestjs/common" not in fonte:
            return ResultadoAdaptador()
        resultado = ResultadoAdaptador()
        for no in iterar_nos(contexto.raiz_ast):
            if getattr(no, "type", "") not in ("class_declaration", "abstract_class_declaration"):
                continue
            classe = _nome(no, fonte)
            if not classe:
                continue
            decoradores = _decoradores(no, fonte)
            if any(_DEC_INJECTABLE.search(d) for d in decoradores):
                resultado.providers.append(ProviderDetectado(
                    framework=self.nome,
                    classe=classe,
                    linha=no.start_point[0] + 1,
                    evidencia="@Injectable()",
                ))
            base = None
            evidencia_controller = ""
            for d in decoradores:
                m = _DEC_ROTA.search(d)
                if m and m.group("nome") == "Controller":
                    base = m.group("rota") or ""
                    evidencia_controller = m.group(0)
                    break
            if base is None:
                continue
            corpo = no.child_by_field_name("body")
            if corpo is None:
                continue
            for metodo in corpo.children:
                if getattr(metodo, "type", "") != "method_definition":
                    continue
                nome_metodo = _nome(metodo, fonte)
                for d in _decoradores(metodo, fonte):
                    m = _DEC_ROTA.search(d)
                    if not m or m.group("nome") not in _VERBOS:
                        continue
                    trecho_rota = m.group("rota") or ""
                    rota = "/".join(x.strip("/") for x in (base, trecho_rota) if x.strip("/"))
                    resultado.endpoints.append(EndpointDetectado(
                        framework=self.nome,
                        verbo=_VERBOS[m.group("nome")],
                        rota=rota,
                        linha=metodo.start_point[0] + 1,
                        classe=classe,
                        metodo=nome_metodo,
                        evidencia=f"{evidencia_controller} {m.group(0)}",
                    ))
        return resultado.ordenar()
