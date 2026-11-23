"""Enumeração de páginas de um site — sem baixar nada.

Mesma filosofia de engine/enumerate.py: o TurBoy2 lista todas as páginas do
mesmo domínio primeiro (BFS respeitando profundidade/limite configurados) e
só depois baixa uma por uma via engine/site_cloner. Isso substitui o `wget -r`
monolítico, que costuma travar/falhar no meio de sites grandes.
"""
from __future__ import annotations

from i18n import t

import re
import shutil
from collections import deque
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests

from config import Config
from engine import antiblock

_HREF_RE = re.compile(r'href=["\']([^"\'#]+)', re.IGNORECASE)
_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"}
# Links pra arquivos que não são página: nem entram na lista (wget -p serve pra página + recursos dela).
_NON_PAGE_EXTS = {
    ".pdf", ".zip", ".rar", ".7z", ".gz", ".tar", ".exe", ".deb", ".iso", ".apk",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".bmp",
    ".mp4", ".mkv", ".webm", ".avi", ".mov", ".mp3", ".wav", ".flac", ".ogg",
    ".css", ".js", ".json", ".xml", ".woff", ".woff2", ".ttf", ".eot",
}


def _host(netloc: str) -> str:
    return netloc.lower().removeprefix("www.")


def _is_page_url(url: str) -> bool:
    return Path(urlparse(url).path).suffix.lower() not in _NON_PAGE_EXTS


def enumerate_site_pages(start_url: str, max_depth: int, max_pages: int, cfg: Config) -> list[str]:
    """BFS restrito ao mesmo domínio. Retorna lista de URLs de páginas HTML.
    Pausa aleatória entre as requisições (AntiBlock_Sleep); se o site responder 429, para na hora."""
    domain = _host(urlparse(start_url).netloc)
    seen: set[str] = {start_url}
    queue: deque[tuple[str, int]] = deque([(start_url, 0)])
    pages: list[str] = []

    while queue and len(pages) < max_pages:
        url, depth = queue.popleft()
        if depth >= max_depth:
            pages.append(url)  # na borda: entra na lista sem abrir (o wget busca a página)
            continue
        try:
            # stream: o corpo só é lido se for HTML (não baixa pdf/zip/vídeo à toa)
            with antiblock.spaced(f"enum-site:{domain}", cfg, 0.3), \
                    requests.get(url, headers=_HEADERS, timeout=15, stream=True) as resp:
                if resp.status_code == 429:
                    antiblock.register_block(f"HTTP 429 Too Many Requests (rate-limited) em {domain}")
                    break  # o site pediu pra parar: insistir só piora; devolve o que já achou
                resp.raise_for_status()
                if "html" not in resp.headers.get("Content-Type", "").lower():
                    if url == start_url:
                        pages.append(url)
                    continue
                text = resp.text
        except requests.RequestException:
            pages.append(url)  # não conseguiu abrir: o wget tenta (e registra o erro no log)
            continue
        pages.append(url)

        for href in _HREF_RE.findall(text):
            absolute = urljoin(url, href).split("#")[0]
            if _host(urlparse(absolute).netloc) != domain or not _is_page_url(absolute):
                continue
            if absolute not in seen and len(seen) < max_pages * 3:
                seen.add(absolute)
                queue.append((absolute, depth + 1))

    return pages


def backup_domain(start_url: str, cfg: Config) -> tuple[bool, str]:
    """Compacta a pasta do domínio baixado em .zip (stdlib puro, sem 7z)."""
    domain = urlparse(start_url).netloc or "site"
    dest_dir = Path(cfg.RootPath) / "sites" / domain
    if not dest_dir.exists():
        return False, t("pasta do site não encontrada")
    archive_base = str(dest_dir)  # shutil adiciona .zip
    try:
        shutil.make_archive(archive_base, "zip", root_dir=dest_dir)
        return True, f"{archive_base}.zip"
    except OSError as exc:
        return False, t("erro ao compactar: {erro}", erro=exc)
