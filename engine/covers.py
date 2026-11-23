"""Capa oficial do YouTube: busca só a imagem, direto no servidor de miniaturas
(i.ytimg.com) — sem yt-dlp, sem cookies e sem consultar a API do vídeo, então não
pesa na cota que o YouTube controla.
"""
from __future__ import annotations

from i18n import t

import urllib.error
import urllib.request
from pathlib import Path

THUMB_BASE = "https://i.ytimg.com/vi"

# Só tamanhos 16:9 de verdade. sddefault/hqdefault são 4:3 com tarjas pretas em cima
# e embaixo — ficariam piores que o frame do vídeo, então não são usados.
_CANDIDATES = ("maxresdefault.jpg", "hq720.jpg")
_MIN_BYTES = 4096  # abaixo disso é o quadradinho cinza de "imagem indisponível"


def fetch_official_thumbnail(video_id: str, dest: Path, timeout: float = 20.0) -> tuple[bool, str]:
    """Baixa a miniatura oficial pra `dest` (JPEG). Devolve (ok, qual_arquivo | motivo).
    Quando o motivo começa com 'sem acesso', a rede falhou (não adianta insistir)."""
    for name in _CANDIDATES:
        url = f"{THUMB_BASE}/{video_id}/{name}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                continue  # esse tamanho não existe pra esse vídeo — tenta o próximo
            return False, t("erro HTTP {codigo}", codigo=exc.code)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return False, t("sem acesso ao servidor de miniaturas: {erro}", erro=exc)
        if len(data) >= _MIN_BYTES and data[:3] == b"\xff\xd8\xff":
            try:
                dest.write_bytes(data)
            except OSError as exc:
                return False, t("não conseguiu gravar a imagem: {erro}", erro=exc)
            return True, name
    return False, t("nenhuma miniatura oficial em alta resolução disponível")
