"""Classificação individual de cada link: mídia (yt-dlp) ou site genérico (wget).

Usa os extractors nativos do yt-dlp (fonte de verdade oficial) em vez de uma lista
de domínios mantida manualmente — qualquer site novo suportado pelo yt-dlp é
reconhecido automaticamente, sem precisar tocar neste código.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import yt_dlp.extractor as ytdlp_extractors

_extractors = None


def _get_extractors():
    global _extractors
    if _extractors is None:
        _extractors = ytdlp_extractors.gen_extractors()
    return _extractors


@dataclass
class Classification:
    kind: str          # "media" | "site"
    extractor: str      # nome do extractor do yt-dlp (ou "generic")
    url_type: str        # "single" | "channel" | "playlist" (só relevante p/ media)


@lru_cache(maxsize=4096)  # a mesma URL é classificada várias vezes (menu, lote, grupo)
def classify_link(url: str) -> Classification:
    from engine.naming import detect_url_type

    for extractor in _get_extractors():
        if extractor.IE_NAME.lower() == "generic":
            continue
        try:
            if extractor.suitable(url):
                return Classification("media", extractor.IE_NAME, detect_url_type(url))
        except Exception:  # noqa: BLE001 — extractor de terceiro: qualquer falha = ignora este extractor
            continue
    return Classification("site", "generic", "site")
