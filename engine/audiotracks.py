"""Trilhas de áudio do vídeo: a original (sempre a 1ª) + as dublagens que o usuário marcou, na ordem marcada.

Idioma marcado que o vídeo não tem é pulado. Áudio-descrição e variantes DRC (mesmo áudio, só mais
comprimido) nunca entram. Fontes sem idioma por faixa (ex.: TikTok) seguem com um único áudio.

Não faz requisição extra de formatos: usa a lista que o yt-dlp já extraiu; cada dublagem só soma
o download da sua faixa.
"""
from __future__ import annotations

import os

import yt_dlp
from yt_dlp.utils import ISO639Utils

from audio_languages import PREFERRED_VARIANT, matches


def _is_audio_only(fmt: dict) -> bool:
    return fmt.get("vcodec") in (None, "none") and fmt.get("acodec") not in (None, "none")


def _note(fmt: dict) -> str:
    return str(fmt.get("format_note") or "").lower()


def _is_extra_variant(fmt: dict) -> bool:
    """Áudio-descrição (para cegos) e DRC não entram como trilha de idioma."""
    return "descriptive" in _note(fmt) or "drc" in str(fmt.get("format_id") or "").lower() or "drc" in _note(fmt)


def pick_audio_tracks(base_audio: dict, formats: list[dict], languages: list[str]) -> list[dict]:
    """[original, idioma 1, idioma 2...] na ordem de `languages`; `formats` vem do pior para o melhor."""
    candidates = [f for f in reversed(formats) if _is_audio_only(f) and f.get("language")
                  and not _is_extra_variant(f)]
    flagged = [f for f in candidates if "original" in _note(f)]
    original = flagged[0] if flagged else base_audio
    original_lang = original.get("language")

    tracks = [original]
    for key in languages:
        pool = [f for f in candidates if f["language"] != original_lang and matches(key, f["language"])]
        if not pool:
            continue  # o vídeo não tem esse idioma
        wanted = PREFERRED_VARIANT.get(key)
        chosen = next((f for f in pool if f["language"].lower() == wanted), pool[0])  # pool: melhor primeiro
        if chosen not in tracks:
            tracks.append(chosen)
    return tracks


class MultiAudioSelector:
    """`format` do yt-dlp (função): escolhe vídeo+áudio como o seletor normal e depois acerta as trilhas."""

    def __init__(self, spec: str, languages: list[str]) -> None:
        self._spec = spec
        self._languages = list(languages)
        self._ydl: yt_dlp.YoutubeDL | None = None
        self._base = None

    def bind(self, ydl: yt_dlp.YoutubeDL) -> None:
        self._ydl = ydl
        self._base = ydl.build_format_selector(self._spec)

    def __call__(self, ctx: dict):
        for fmt in self._base(ctx):
            try:
                yield self._with_all_tracks(fmt, ctx)
            except Exception:  # noqa: BLE001 — a seleção extra nunca derruba o download: cai no formato normal
                yield fmt

    def _with_all_tracks(self, fmt: dict, ctx: dict) -> dict:
        requested = fmt.get("requested_formats")
        if not requested:
            return fmt  # formato único (ex.: já com áudio): nada a somar
        audios = [f for f in requested if _is_audio_only(f)]
        if len(audios) != 1:
            return fmt
        tracks = pick_audio_tracks(audios[0], ctx.get("formats") or [], self._languages)
        if len(tracks) == 1 and tracks[0] is audios[0]:
            return fmt  # só a original e o seletor normal já pegou ela
        videos = [f for f in requested if f is not audios[0]]
        spec = "+".join(str(f["format_id"]) for f in [*videos, *tracks])
        ydl = self._ydl
        previous = ydl.params.get("allow_multiple_audio_streams")
        ydl.params["allow_multiple_audio_streams"] = True  # só para montar esta junção
        try:
            merged = next(iter(ydl.build_format_selector(spec)(ctx)), None)
        finally:
            ydl.params["allow_multiple_audio_streams"] = previous
        return merged or fmt


class AudioTracksPP(yt_dlp.postprocessor.FFmpegPostProcessor):
    """Arruma as trilhas do arquivo final (só copia, sem recodificar): a 1ª (original) é a padrão e as
    outras não, e nenhuma legenda é padrão; cada uma leva o seu idioma (garante mesmo com o 'Metadados' desligado)."""

    def run(self, info: dict):
        audios = [f for f in info.get("requested_formats") or [] if f.get("acodec") not in (None, "none")]
        subs = bool(info.get("requested_subtitles"))
        if len(audios) < 2 and not subs:
            return [], info
        path = info["filepath"]
        root, ext = os.path.splitext(path)
        tmp = f"{root}.lang{ext}"
        opts = ["-map", "0", "-c", "copy"]
        for i, fmt in enumerate(audios if len(audios) > 1 else []):
            code = self._code(fmt.get("language"))
            if code:
                opts += [f"-metadata:s:a:{i}", f"language={code}"]
            opts += [f"-disposition:a:{i}", "default" if i == 0 else "0"]
        if subs:
            opts += ["-disposition:s", "0"]  # nenhuma legenda forçada como padrão no player
        self.run_ffmpeg(path, tmp, opts)
        os.replace(tmp, path)
        return [], info

    @staticmethod
    def _code(lang: str | None) -> str:
        low = (lang or "").lower()
        if not low:
            return ""
        return low if len(low) == 3 else ISO639Utils.short2long(low.split("-")[0]) or low
