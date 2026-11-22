"""Idiomas de trilhas de áudio que o usuário pode marcar (Configurações > Vídeo > Trilhas De Áudio).

Lista = idiomas da dublagem automática do YouTube (support.google.com/youtube/answer/15569972).
A chave é salva na config; a ordem da lista na config é a ordem das trilhas no arquivo.
Só biblioteca padrão (usado pela config e pela interface).
"""
from __future__ import annotations

# (chave, nome em português — traduzido em lang_en.py). Ordem = ordem de exibição.
LANGUAGES: tuple[tuple[str, str], ...] = (
    ("pt", "Português"), ("en", "Inglês"), ("es", "Espanhol"), ("fr", "Francês"), ("de", "Alemão"),
    ("it", "Italiano"), ("ja", "Japonês"), ("ko", "Coreano"), ("ru", "Russo"), ("ar", "Árabe"),
    ("hi", "Hindi"), ("bn", "Bengali"), ("id", "Indonésio"), ("nl", "Holandês"), ("pl", "Polonês"),
    ("tr", "Turco"), ("uk", "Ucraniano"), ("ro", "Romeno"), ("he", "Hebraico"), ("fa", "Persa (Farsi)"),
    ("ur", "Urdu"), ("pa", "Punjabi"), ("ta", "Tâmil"), ("te", "Telugu"), ("ml", "Malaiala"),
    ("th", "Tailandês"), ("vi", "Vietnamita"), ("sw", "Suaíli"), ("zh", "Chinês"),
    ("zh-hant", "Chinês (Tradicional)"),
)

KEYS = tuple(key for key, _ in LANGUAGES)
_NAMES = dict(LANGUAGES)

# códigos que o YouTube usa de forma antiga/alternativa
_ALIASES = {"iw": "he", "in": "id"}
# variante preferida quando o vídeo tem mais de uma do mesmo idioma
PREFERRED_VARIANT = {"pt": "pt-br", "en": "en-us", "es": "es-us"}
_TRADITIONAL = ("hant", "tw", "hk")


def name_of(key: str) -> str:
    return _NAMES[key]


def normalize_list(value: object) -> list[str]:
    """Lista válida (só chaves conhecidas, sem repetir, na ordem salva); qualquer outra coisa vira vazio."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, str) and item in _NAMES and item not in out:
            out.append(item)
    return out


def pick_code(key: str, codes) -> str | None:
    """Entre os códigos de idioma disponíveis, o que vale para `key` (a variante preferida, senão o 1º)."""
    found = [c for c in codes if matches(key, c)]
    wanted = PREFERRED_VARIANT.get(key)
    return next((c for c in found if c.lower() == wanted), found[0] if found else None)


def matches(key: str, language_code: str | None) -> bool:
    """O código de idioma de uma faixa (ex.: 'pt-BR', 'zh-Hant', 'iw') pertence a esta chave?"""
    code = (language_code or "").strip().lower().replace("_", "-")
    if not code:
        return False
    base = code.split("-")[0]
    base = _ALIASES.get(base, base)
    if base == "zh":
        traditional = any(part in code for part in _TRADITIONAL)
        return traditional if key == "zh-hant" else (key == "zh" and not traditional)
    return key == base
