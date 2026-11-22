"""Idiomas do TurBoy2: English (US) — padrão — e Português (Brasil).

O texto de origem do código é o próprio português: `t("Baixar URL")` devolve o texto no idioma ativo.
Em pt-BR devolve o original; em en-US busca a tradução em lang_en.EN (sem tradução, cai no original).
Só biblioteca padrão (e colors.py): o bootstrap usa este módulo antes do .venv existir.
"""
from __future__ import annotations

DEFAULT_LANGUAGE = "en-US"

# código -> (nome, sigla)
LANGUAGES: dict[str, tuple[str, str]] = {
    "en-US": ("English", "US"),
    "pt-BR": ("Português", "BR"),
}

# Mini bandeira desenhada com cores de fundo (emoji de bandeira não aparece em vários terminais Linux):
# três faixas (#RRGGBB, cor mais próxima na paleta de 256).
FLAGS: dict[str, tuple[tuple[str, int], ...]] = {
    "en-US": (("#3c3b6e", 61), ("#ffffff", 231), ("#b22234", 124)),
    "pt-BR": (("#009c3b", 28), ("#ffdf00", 220), ("#002776", 18)),
}

_current = DEFAULT_LANGUAGE


def normalize(code: object) -> str:
    """Código válido ou o padrão (config antiga/corrompida nunca derruba o programa)."""
    return code if isinstance(code, str) and code in LANGUAGES else DEFAULT_LANGUAGE


def set_language(code: object) -> None:
    global _current
    _current = normalize(code)


def language_label(code: str | None = None) -> str:
    """Mini bandeira colorida + 'English (US)' / 'Português (BR)'."""
    from colors import BG_RESET, bg_rgb

    code = normalize(code or _current)
    name, short = LANGUAGES[code]
    flag = "".join(f"{bg_rgb(hex_color, fb)}  " for hex_color, fb in FLAGS[code]) + BG_RESET
    return f"{flag} {name} ({short})"


def t(msg: str, /, **kwargs: object) -> str:
    """Texto no idioma ativo; `kwargs` preenchem os {campos} (só são aplicados quando informados)."""
    if _current != "pt-BR":
        from lang_en import EN

        msg = EN.get(msg, msg)
    return msg.format(**kwargs) if kwargs else msg
