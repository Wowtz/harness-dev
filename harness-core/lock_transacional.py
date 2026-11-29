"""Lock transacional do mapa (`mapa-semantico.jsonl.lock`): o que fazer quando ele já existe.

O extrator e o planner gravam `pid=<n> quando=<data>` no lock. Lock de processo que já terminou (queda, Ctrl+C,
sessão encerrada) travava o pipeline até alguém apagá-lo à mão (CL-617, 26/11). Agora ele é removido sozinho; lock
de processo vivo, ou sem pid legível, continua travando, com a mensagem de como liberar com segurança.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

RE_PID = re.compile(r"pid=(\d+)")


def processo_vivo(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        alca = kernel.OpenProcess(0x1000, False, pid)
        if not alca:
            return kernel.GetLastError() == 5
        try:
            codigo = ctypes.c_ulong()
            kernel.GetExitCodeProcess(alca, ctypes.byref(codigo))
            return codigo.value == 259
        finally:
            kernel.CloseHandle(alca)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def liberar_se_orfao(caminho: Path) -> tuple[bool, str]:
    """(removido, explicação). Remove só o lock cujo processo dono comprovadamente terminou."""
    try:
        conteudo = caminho.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return True, "o lock sumiu enquanto era lido"
    except OSError as exc:
        return False, f"lock ilegível ({exc})"
    achado = RE_PID.search(conteudo)
    if not achado:
        return False, (f"lock sem pid ({conteudo.strip()[:80] or 'vazio'}). Se nenhum extrair.py ou "
                       f"planejar_mapeamento.py estiver rodando neste repositório, apague {caminho.name}")
    pid = int(achado.group(1))
    if processo_vivo(pid):
        return False, (f"o processo {pid} que o criou ainda está vivo ({conteudo.strip()}). Espere ele terminar; se "
                       f"tiver certeza de que não é extrair.py nem planejar_mapeamento.py, apague {caminho.name}")
    try:
        if caminho.read_text(encoding="utf-8", errors="replace") == conteudo:
            caminho.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        return False, f"lock órfão do processo {pid}, mas não consegui removê-lo ({exc})"
    return True, f"lock órfão removido: o processo {pid} que o criou não existe mais ({conteudo.strip()})"
