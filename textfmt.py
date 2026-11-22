"""Texto em terminal: largura em células (emojis ocupam 2) e ícones padronizados.

Usa `wcwidth` quando instalado; sem ele, cai num cálculo próprio (unicodedata) — nunca derruba o programa.
Só emojis de largura 2 "nativa" são usados (😎 📁 ✅ ...): são os que os terminais desenham de forma igual.
"""
from __future__ import annotations

import re
import unicodedata

try:
    from wcwidth import wcswidth as _wcswidth
except ImportError:  # pragma: no cover - fallback sem a dependência
    _wcswidth = None

ANSI_RE = re.compile(r"\033\[[0-9;]*[A-Za-z]")

# Ícones (todos com largura 2)
OK, ERR, WARN, PARTIAL = "✅", "❌", "🚧", "🟠"
APP, HOME, TOOLS, BACK, EXIT, ASK, HERE = "🤖", "🏠", "🔧", "🔙", "🚪", "❓", "👉"
FOLDER, VIDEO, AUDIO, SITE, FILE, SHIELD, CLOCK = "📁", "🎬", "🎵", "🌐", "📝", "🚦", "🕒"
GROUP, DONE, LINK, LIST, SWITCH, BOX, SEARCH = "📺", "🏁", "🔗", "📃", "🔄", "🧰", "🔍"
CLEAN, BACKUP, STOP = "🧹", "💾", "⛔"
BOLT = "⚡"  # raio do TurBoy2 (par do robô 🤖 do logo)

# Ícone por rótulo de etapa (engine/progress.py); etapa desconhecida usa DEFAULT_STEP_ICON
DEFAULT_STEP_ICON = "🔸"
STEP_ICONS = {
    "download": "📥", "conversão": "🔄", "contêiner": "📦", "áudio mp3": "🎵", "junção": "🔗",
    "metadados": "📝", "miniatura": "📷", "capa": "🎨", "fps": "🎬", "finalizando": "🏁",
    "integridade": "🔒", "duração": "⏳", "faixas": "🎼", "checagem": "🔍",
    "legendas": "💬", "embutir legendas": "📎", "trilhas de áudio": "🎧",
    "capa (frame)": "📸", "checksum": "🔑",
}


def _char_width(ch: str) -> int:
    if unicodedata.combining(ch) or ch in "\u200d\ufe0f":
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def width(text: str) -> int:
    """Largura visível em células (ignora cores ANSI)."""
    plain = ANSI_RE.sub("", text)
    if _wcswidth:
        w = _wcswidth(plain)
        if w >= 0:
            return w
    return sum(_char_width(c) for c in plain)


def pad(text: str, size: int) -> str:
    """Completa com espaços até `size` células (o `:<N` do Python conta caracteres, não células)."""
    return text + " " * max(0, size - width(text))


def trunc(text: str, size: int) -> str:
    """Corta o texto simples em `size` células, sem reticências."""
    out, used = [], 0
    for ch in text:
        w = _char_width(ch) if not _wcswidth else max(0, _wcswidth(ch))
        if used + w > size:
            break
        out.append(ch)
        used += w
    return "".join(out)


def cut(text: str, size: int) -> str:
    """Corta com reticências quando passa de `size` células."""
    return text if width(text) <= size else trunc(text, max(1, size - 1)) + "…"


def fit(line: str, size: int) -> str:
    """Linha com cor: se passar de `size` células, perde a cor e é cortada (o corte conta só o texto visível)."""
    return line if width(line) <= size else trunc(ANSI_RE.sub("", line), size)


def step_icon(label: str) -> str:
    return STEP_ICONS.get(label, DEFAULT_STEP_ICON)
