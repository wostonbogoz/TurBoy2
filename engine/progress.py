"""Acompanhamento por etapa: traduz os eventos do yt-dlp/wget/ffmpeg em andamento
para o menu (engine/dashboard.py) e guarda, nesta máquina, quanto cada etapa
demorou por segundo de mídia (turboy2-tempos.json) para estimar as próximas.
Só afeta o que é mostrado e o arquivo turboy2-tempos.json.
"""
from __future__ import annotations

import json
import statistics
import time

from paths import STATE_DIR
from engine import dashboard

HISTORY_FILE = STATE_DIR / "turboy2-tempos.json"
_MAX_SAMPLES = 30

# Pós-processadores do yt-dlp -> (rótulo mostrado, chave do histórico ou None)
_PP_LABELS = {
    "Merger": ("junção", None),
    "VideoRemuxer": ("contêiner", "remux"),
    "ExtractAudio": ("áudio mp3", "extract"),
    "Metadata": ("metadados", None),
    "ThumbnailsConvertor": ("miniatura", None),
    "EmbedThumbnail": ("capa", "thumb"),
    "FpsCap": ("fps", None),
    "MoveFiles": ("finalizando", None),
    "SubtitlesConvertor": ("legendas", None),
    "EmbedSubtitle": ("embutir legendas", None),
    "AudioTracks": ("trilhas de áudio", None),
}

_active: dict[str, Step] = {}                  # etapa em andamento, por nome interno
_files: dict[str, float] = {}                    # arquivo em download -> fração (0..1)
_history: dict[str, list[float]] | None = None


def _load() -> dict:
    global _history
    if _history is None:
        try:
            _history = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _history = {}
    return _history


def _record(key: str, seconds_per_media_second: float) -> None:
    samples = _load().setdefault(key, [])
    samples.append(seconds_per_media_second)
    del samples[:-_MAX_SAMPLES]
    try:
        HISTORY_FILE.write_text(json.dumps(_history, indent=2), encoding="utf-8")
    except OSError:
        pass  # o histórico só serve para estimar; nunca derruba o download


def estimate(key: str | None, media_s: float | None) -> float | None:
    """Tempo estimado (s) de uma etapa pelo histórico desta máquina; None se não houver histórico."""
    rates = _load().get(key) if key else None
    return statistics.median(rates) * media_s if rates and media_s else None


dashboard.set_estimator(estimate)


def media_seconds(info) -> float | None:
    """Duração do vídeo em segundos (base da estimativa). None se não souber."""
    try:
        value = float((info or {}).get("duration") or 0)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def planned_steps(cfg, site: bool = False) -> list[tuple[str, str | None]]:
    """Etapas esperadas para um item, na ordem em que acontecem: [(rótulo, chave do histórico)]."""
    if site or cfg.DownloadMode == "Site":
        return [("download", "site"), ("checagem", None)]
    steps: list[tuple[str, str | None]] = [("download", "download")]
    if cfg.DownloadMode == "Video":
        steps.append(_PP_LABELS["VideoRemuxer"])
    if cfg.DownloadMode == "MP3":
        steps.append(_PP_LABELS["ExtractAudio"])
    if cfg.EmbedMetadata:
        steps.append(_PP_LABELS["Metadata"])
    if cfg.EmbedThumbnail:
        if cfg.DownloadMode == "Video":
            steps.append(_PP_LABELS["ThumbnailsConvertor"])
        steps.append(_PP_LABELS["EmbedThumbnail"])
    steps.append(_PP_LABELS["MoveFiles"])
    steps += [("integridade", None), ("duração", None), ("faixas", None), ("checagem", "decode")]
    return steps


class Step:
    """Uma etapa: aparece no menu ao começar e fecha (verde/vermelho) em end()."""

    def __init__(self, label: str, key: str | None = None, media_s: float | None = None) -> None:
        self.label, self.key, self.media_s = label, key, media_s
        self.t0 = time.monotonic()
        item = dashboard.current()
        if item:
            item.begin(label, key, media_s)

    def end(self, ok: bool = True) -> float:
        elapsed = time.monotonic() - self.t0
        item = dashboard.current()
        if item:
            item.end(self.label, ok)
        if ok and self.key and self.media_s:
            _record(self.key, elapsed / self.media_s)
        return elapsed


def set_pct(label: str, pct: float) -> None:
    item = dashboard.current()
    if item:
        item.set_pct(label, pct)


def begin(name: str, label: str, key: str | None = None, media_s: float | None = None) -> None:
    if name not in _active:
        _active[name] = Step(label, key, media_s)


def finish(name: str, ok: bool = True) -> None:
    step = _active.pop(name, None)
    if step:
        step.end(ok)


def reset() -> None:
    """Início de cada tentativa: descarta etapas pendentes da tentativa anterior."""
    _active.clear()
    _files.clear()
    item = dashboard.current()
    if item:
        item.reset()


def download_hook(d: dict) -> None:
    """progress_hooks do yt-dlp: % do download (vídeo + áudio somados como um só)."""
    status = d.get("status")
    if status not in ("downloading", "finished") or not dashboard.current():
        return
    info = d.get("info_dict") or {}
    media_s = media_seconds(info)
    if media_s:
        dashboard.current().media_s = media_s
    begin("download", "download", "download", media_s)
    name = d.get("filename") or ""
    if status == "finished":
        _files[name] = 1.0
    else:
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        _files[name] = min(1.0, (d.get("downloaded_bytes") or 0) / total) if total else _files.get(name, 0.0)
    streams = max(len(info.get("requested_formats") or [None]), len(_files))
    set_pct("download", sum(_files.values()) * 100 / streams)


def finish_download(ok: bool) -> None:
    """Fim do download (antes do processamento, que tem etapas próprias)."""
    finish("download", ok)


def pp_hook(d: dict) -> None:
    """postprocessor_hooks do yt-dlp: cada etapa de processamento (converter, juntar, capa...)."""
    name = d.get("postprocessor") or ""
    status = d.get("status")
    if status == "started":
        finish("download", True)  # se ainda estava baixando, o download acabou aqui
        short = name.removeprefix("FFmpeg")  # yt-dlp informa o nome sem o prefixo
        label, key = _PP_LABELS.get(short, (name or "processando", None))
        begin(name, label, key, media_seconds(d.get("info_dict")))
    elif status == "finished":
        finish(name, True)
