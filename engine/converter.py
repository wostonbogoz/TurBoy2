"""Conversão local de arquivos de mídia usando os parâmetros da config atual.

Scan recursivo automático: se a pasta contiver subpastas, todos os arquivos
de mídia são encontrados independente de profundidade.
Saída: {RootPath}/_Convertidos/ preservando a estrutura de subpastas.
"""
from __future__ import annotations

from i18n import t

import os
import re
import subprocess
import threading
from pathlib import Path

import tools
from engine import progress
from engine.verify import MEDIA_EXTS, VIDEO_EXTS, _duration_of
_FFMPEG_PROGRESS = re.compile(r"^(frame|fps|stream_\S+|bitrate|total_size|out_time\S*|dup_frames|drop_frames|speed|progress)=")
_TIMEOUT_S = 3600


def scan_media_files(folder: Path) -> list[Path]:
    """Retorna todos os arquivos de mídia na pasta (recursivo automático)."""
    return sorted(
        p for p in folder.rglob("*")
        if p.is_file() and p.suffix.lower() in MEDIA_EXTS
        and "_Convertidos" not in p.parts  # evita reprocessar saída anterior
    )


def _output_path(src: Path, cfg, out_root: Path, is_video: bool) -> Path:
    """Caminho de saída preservando a estrutura de subpastas (vídeo → .mkv, áudio → .mp3)."""
    try:
        rel = src.relative_to(cfg.RootPath)
    except ValueError:
        rel = Path(src.name)
    return out_root / rel.with_suffix(".mkv" if is_video else ".mp3")


def _ffmpeg_cmd(src: Path, tmp: Path, cfg, is_video: bool) -> list[str]:
    """Comando do ffmpeg: vídeo → h264 com resolução/fps máximos da config; áudio → mp3."""
    ff = tools.ffmpeg_exe()
    # -progress pipe:1 → o ffmpeg informa o ponto atual em stdout (alimenta a barra); só erros no resto
    quiet = ["-nostdin", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1"]
    if is_video:
        vf_parts = []
        if cfg.MaxResolution != "Maximo":
            vf_parts.append(f"scale=-2:'min({cfg.MaxResolution},ih)'")
        if cfg.MaxFPS != "Maximo":
            vf_parts.append(f"fps={cfg.MaxFPS}")
        vf = ["-vf", ",".join(vf_parts)] if vf_parts else []
        return [
            ff, "-y", *quiet, "-i", str(src),
            "-c:v", "libx264", "-crf", "17", "-preset", "medium",
            *vf,
            "-c:a", "aac", "-b:a", "192k",
            str(tmp),
        ]
    # "Padrao" = não força: o ffmpeg usa o padrão dele (não pode ir literal pro comando)
    br = ["-b:a", f"{cfg.MP3_Bitrate}k"] if cfg.MP3_Bitrate != "Padrao" else []
    hz = ["-ar", cfg.MP3_Hz] if cfg.MP3_Hz != "Padrao" else []
    return [ff, "-y", *quiet, "-i", str(src), "-c:a", "libmp3lame", *br, *hz, str(tmp)]


def _run_ffmpeg(cmd: list[str], duration: float | None, tmp: Path, dst: Path) -> tuple[bool, str]:
    """Roda o ffmpeg alimentando a barra, com relógio de timeout; no sucesso renomeia tmp → dst."""
    step = progress.Step("conversão", "convert", duration)
    errors: list[str] = []
    timer: threading.Timer | None = None
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        # relógio independente da saída: mata o ffmpeg mesmo se ele travar sem imprimir nada
        timer = threading.Timer(_TIMEOUT_S, proc.kill)
        timer.daemon = True
        timer.start()
        for line in proc.stdout:
            line = line.strip()
            if line.startswith(("out_time_us=", "out_time_ms=")) and duration:
                try:  # apesar do nome, out_time_ms vem em microssegundos
                    progress.set_pct("conversão", int(line.partition("=")[2]) / 1_000_000 * 100 / duration)
                except ValueError:
                    pass
            elif line and not _FFMPEG_PROGRESS.match(line):
                errors = (errors + [line])[-5:]
        proc.wait()
        timed_out = not timer.is_alive() and proc.returncode != 0
        ok = proc.returncode == 0
        if ok:
            try:
                os.replace(tmp, dst)
            except OSError as exc:
                ok, errors = False, [t("não consegui gravar o arquivo final: {erro}", erro=exc)]
        step.end(ok=ok)
        if ok:
            return True, f"OK → {dst.name}"
        if timed_out:
            return False, "FALHOU: timeout (> 1h)"
        return False, f"FALHOU: {errors[-1] if errors else 'erro desconhecido'}"
    except (OSError, subprocess.SubprocessError) as exc:
        step.end(ok=False)
        return False, f"FALHOU: {exc}"
    finally:
        if timer:
            timer.cancel()
        tmp.unlink(missing_ok=True)  # falha/interrupção: nada de arquivo parcial largado


def convert_file(src: Path, cfg, out_root: Path) -> tuple[bool, str]:
    """Converte um arquivo aplicando os parâmetros da config atual.

    Vídeo → h264/mkv com resolução e fps máximos da config.
    Áudio → mp3 com hz e bitrate da config.
    Retorna (sucesso, mensagem).
    """
    is_video = src.suffix.lower() in VIDEO_EXTS
    dst = _output_path(src, cfg, out_root, is_video)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        return True, t("já convertido — pulado")
    # Converte num arquivo temporário e só renomeia no sucesso: uma interrupção nunca deixa
    # um arquivo pela metade com o nome final (que seria pulado como "já convertido").
    tmp = dst.with_name(f"{dst.stem}.converting{dst.suffix}")
    cmd = _ffmpeg_cmd(src, tmp, cfg, is_video)
    return _run_ffmpeg(cmd, _duration_of(str(src)) or None, tmp, dst)
