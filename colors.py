"""Paleta única do TurBoy2 (menu, progresso e dashboard usam só estas cores).

⚪ WHITE  títulos e texto principal      🩶 GRAY    rótulos, separadores, inativos
🔵 CYAN   cabeçalho, molduras, atalhos   🟣 PURPLE  grupos, seções, etapas
🟠 ORANGE em andamento, valores          🟢 GREEN   OK / ON
🔴 RED    erro / OFF
"""
from __future__ import annotations

import os

RESET = "\033[0m"


def rgb(hex_color: str, fallback_256: int) -> str:
    """Cor ANSI de #RRGGBB (24 bits); em terminal sem truecolor usa a cor mais próxima da paleta de 256."""
    if os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
        return f"\033[38;2;{r};{g};{b}m"
    return f"\033[38;5;{fallback_256}m"


def bg_rgb(hex_color: str, fallback_256: int) -> str:
    """Cor de FUNDO ANSI de #RRGGBB (24 bits); sem truecolor usa a cor mais próxima da paleta de 256."""
    if os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
        return f"\033[48;2;{r};{g};{b}m"
    return f"\033[48;5;{fallback_256}m"


BG_RESET = "\033[49m"  # volta só o fundo ao padrão (mantém a cor do texto que vem depois)

WHITE = rgb("#ffffff", 231)    # rgb(255, 255, 255)
GRAY = rgb("#808080", 244)     # rgb(128, 128, 128)
CYAN = rgb("#00bcd4", 38)      # rgb(0, 188, 212)
PURPLE = rgb("#9c27b1", 127)   # rgb(156, 39, 177)
ORANGE = rgb("#ff9800", 208)   # rgb(255, 152, 0)
GREEN = rgb("#099981", 36)     # rgb(9, 153, 129)
RED = rgb("#f23645", 203)      # rgb(242, 54, 69)
