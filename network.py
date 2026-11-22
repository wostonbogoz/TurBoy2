"""Detecção do IP do roteador (gateway padrão) e abertura da página de admin.

Sem libs compiladas — parse nativo do sistema (ip route, /proc/net/route).
Objetivo: permitir ao usuário resetar o wifi/renovar o IP público pra evitar
bloqueios/limites de download impostos pelas plataformas.
"""
from __future__ import annotations

import re
import subprocess
import webbrowser
import contextlib


def get_gateway_ip() -> str | None:
    return _gateway_unix()


def _gateway_unix() -> str | None:
    # 1) tenta comando `ip route` (iproute2)
    try:
        out = subprocess.check_output(["ip", "route"], text=True)
        match = re.search(r"default via (\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})", out)
        if match:
            return match.group(1)
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass

    # 2) fallback: parse /proc/net/route
    try:
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                fields = line.strip().split()
                if len(fields) >= 3 and fields[1] == "00000000":
                    hex_gw = fields[2]
                    octets = [str(int(hex_gw[i : i + 2], 16)) for i in (6, 4, 2, 0)]
                    return ".".join(octets)
    except (OSError, IndexError, ValueError):
        pass

    # 3) fallback: comando `route -n` (net-tools)
    try:
        out = subprocess.check_output(["route", "-n"], text=True)
        for line in out.splitlines():
            if line.startswith("0.0.0.0"):
                parts = line.split()
                if len(parts) >= 2:
                    return parts[1]
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass

    return None


ROUTER_RESET_INSTRUCTIONS = """
Como resetar o wifi/IP no roteador (passo a passo geral):

1. A página do roteador foi aberta no navegador (ou acesse manualmente: {gateway}).
2. Login padrão mais comum: admin/admin, admin/password ou em branco.
   (Se não souber, veja a etiqueta atrás do roteador.)
3. Procure por uma destas opções no menu (nomes variam por fabricante):
   - "Reboot" / "Reiniciar" / "Restart" -> reinicia o roteador (troca o IP na maioria dos casos)
   - "Release/Renew WAN IP" / "Renovar IP WAN" -> força um novo IP sem reiniciar tudo
   - "Disconnect/Connect" (em modo PPPoE) -> derruba e reconecta a sessão, trocando o IP
4. Aguarde 30-60s após reiniciar antes de tentar baixar novamente.

Isso troca o IP público da conexão, o que costuma resolver bloqueios/limites de
download temporários impostos por plataformas (YouTube, TikTok etc).
"""


def open_router_page() -> tuple[bool, str | None]:
    gateway = get_gateway_ip()
    if not gateway:
        return False, None
    with contextlib.suppress(webbrowser.Error, OSError):
        webbrowser.open(f"http://{gateway}")
    return True, gateway
