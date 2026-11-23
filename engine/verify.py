"""Verificação de integridade pós-download — garante que o arquivo foi puxado
por completo antes de marcar o item como concluído.
"""
from __future__ import annotations

from i18n import t

import hashlib
import json
import random
import re
import subprocess
from pathlib import Path

import tools
import contextlib


def verify_media_quick(filepath: str) -> tuple[bool, str, float]:
    """Checagem BARATA (sem decodificar): arquivo existe, não está vazio e o ffprobe lê
    duração > 0.5s. Devolve (ok, mensagem, duração)."""
    path = Path(filepath)
    try:
        if not path.exists() or path.stat().st_size == 0:
            return False, t("arquivo ausente ou vazio"), 0.0
    except OSError:
        return False, t("arquivo ausente ou vazio"), 0.0

    duration = _duration_of(str(path))
    if duration <= 0.5:
        # Vídeo/áudio real baixado do YouTube/TikTok não tem duração real abaixo
        # disso — valor tão baixo (ou ilegível) é sinal de arquivo corrompido/truncado.
        return False, t("duração suspeita ({duration:.3f}s) — arquivo corrompido/truncado", duration=duration), duration
    return True, f"OK ({duration:.1f}s)", duration


def verify_media_file(filepath: str) -> tuple[bool, str]:
    """Confere integridade em 2 camadas:
    1) verify_media_quick: ffprobe lê os metadados do container e confirma duração > 0.5s.
    2) ffmpeg decodifica o arquivo INTEIRO (todas as faixas de vídeo e áudio) — pega
       truncamento no final e também frames/áudio corrompidos no meio.
    """
    ok, msg, duration = verify_media_quick(filepath)
    if not ok:
        return False, msg

    ok, msg = _full_decode_check(Path(filepath), duration)
    if not ok:
        return False, msg
    return True, f"OK completo ({duration:.1f}s)" + (f" — {msg}" if msg else "")


# Falso alarme do FFmpeg 8.0.x: ao fim da leitura de áudio Opus (o do YouTube) o parser
# reclama de um pacote vazio, mesmo com o arquivo íntegro e o ffmpeg saindo com código 0.
# Corrigido no FFmpeg em nov/2025 (commit 618fc15e: "Fix spurious 'Error parsing Opus packet header'").
_OPUS_EOF_FALSE_ALARM = "Error parsing Opus packet header"


def _decode_errors(stderr: str, clean_exit: bool = False) -> list[str]:
    """Linhas de erro reais do ffmpeg. Aviso de marcação de tempo do muxer "null" (comum em
    .mkv com B-frames) não indica dado corrompido. Com `clean_exit` (ffmpeg terminou com
    código 0), o falso alarme do parser Opus também é descartado — com código ≠ 0 ele
    continua valendo como erro."""
    return [ln for ln in stderr.splitlines()
            if ln.strip() and "non monotonically increasing dts" not in ln
            and not (clean_exit and _OPUS_EOF_FALSE_ALARM in ln)]


def _full_decode_check(path: Path, duration: float) -> tuple[bool, str]:
    """Decodifica todas as faixas de vídeo (menos capa) e áudio até o fim. Erro de dados => reprova.
    Estourar o tempo NÃO reprova (máquina lenta não pode condenar arquivo bom): confere só o
    final do arquivo e devolve aviso."""
    ffmpeg = tools.ffmpeg_exe()
    try:
        dec = subprocess.run(
            [ffmpeg, "-v", "error", "-xerror", "-threads", "0", "-i", str(path),
             "-map", "0:V?", "-map", "0:a?", "-f", "null", "-"],
            capture_output=True, text=True, timeout=max(600.0, duration * 15),
        )
    except subprocess.TimeoutExpired:
        try:
            tail = subprocess.run(
                [ffmpeg, "-v", "error", "-sseof", f"-{min(3.0, duration)}", "-i", str(path), "-f", "null", "-"],
                capture_output=True, text=True, timeout=60,
            )
        except subprocess.TimeoutExpired:
            return False, t("tempo esgotado verificando integridade do arquivo")
        real = _decode_errors(tail.stderr, clean_exit=tail.returncode == 0)
        if tail.returncode != 0 or real:
            return False, t("final do arquivo corrompido/truncado: {detalhe}", detalhe=' '.join(real)[:200] or tail.returncode)
        return True, t("aviso: decodificação completa excedeu o tempo, só o final foi conferido")
    real = _decode_errors(dec.stderr, clean_exit=dec.returncode == 0)
    if dec.returncode != 0 or real:
        detail = " ".join(real)[:200] or t("código {n}", n=dec.returncode)
        return False, t("arquivo corrompido/truncado: {detalhe}", detalhe=detail)
    return True, ""


def verify_streams(filepath: str, expect_audio: bool | None = None, min_audio: int = 1) -> tuple[bool, str]:
    """Coerência das faixas (sem decodificar): há vídeo com pacotes; há áudio quando a fonte tem
    (`expect_audio=True`); há ao menos `min_audio` trilhas de áudio com pacotes; e o nº de frames bate com duração × fps (reprova só abaixo de 70%).
    Arquivo só de áudio (sem faixa de vídeo) passa — a checagem de vídeo não se aplica."""
    try:
        out = subprocess.run(
            [tools.ffprobe_exe(), "-v", "error", "-count_packets",
             "-show_entries", "stream=codec_type,nb_read_packets,avg_frame_rate,duration"
             ":stream_disposition=attached_pic:format=duration",
             "-of", "json", filepath],
            capture_output=True, text=True, timeout=900,
        )
        if out.returncode != 0:
            return False, f"ffprobe falhou: {out.stderr.strip()[:200]}"
        probe = json.loads(out.stdout or "{}")
        streams = probe.get("streams", [])
        fmt_dur = float((probe.get("format") or {}).get("duration") or 0)
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        return True, t("faixas não verificáveis — pulado")  # não condena arquivo por falha da própria checagem

    video = [st for st in streams if st.get("codec_type") == "video"
             and st.get("disposition", {}).get("attached_pic") != 1]
    audio = [st for st in streams if st.get("codec_type") == "audio"]

    def _pk(st: dict) -> int:
        try:
            return int(st.get("nb_read_packets") or 0)
        except ValueError:
            return 0

    if video and not any(_pk(v) > 0 for v in video):
        return False, t("faixa de vídeo sem nenhum quadro")
    if expect_audio and not any(_pk(a) > 0 for a in audio):
        return False, t("áudio ausente (a fonte tem áudio)")
    if min_audio > 1 and sum(1 for a in audio if _pk(a) > 0) < min_audio:
        return False, t("trilhas de áudio faltando (esperadas {esperadas}, no arquivo {no_arquivo})", esperadas=min_audio, no_arquivo=sum(1 for a in audio if _pk(a) > 0))
    if video:
        v = video[0]
        try:
            num, den = str(v.get("avg_frame_rate") or "0/1").split("/")
            fps = float(num) / float(den) if float(den) else 0.0
            dur = float(v.get("duration") or 0) or fmt_dur
        except (ValueError, ZeroDivisionError):
            fps = dur = 0.0
        if fps > 0 and dur > 1 and _pk(v) < 0.7 * fps * dur:
            return False, f"quadros faltando ({_pk(v)} de ~{int(fps * dur)} esperados)"
    return True, "faixas OK"


def verify_duration_match(
    filepath: str,
    expected_seconds: float,
    warn_threshold: float = 2.0,
    fail_threshold: float = 10.0,
) -> tuple[bool, str]:
    """2ª checagem: compara duração real do arquivo com a duração reportada pela fonte.

    Tolerâncias confirmadas por pesquisa (yt-dlp issues #3700, #7252):
    - ≤ 2s: normal — YouTube reporta duração inteira truncada, container
            armazena com fração de segundos; mp4/ffmpeg remux pode acrescentar
            ~1 frame extra; tudo isso é esperado e não indica truncamento.
    - 2–10s: AVISO — divergência atípica, logado mas arquivo mantido.
    - > 10s: FALHOU — truncamento real; item será re-tentado pelo RetryOnFail.
    """
    actual = _duration_of(str(filepath))

    if actual <= 0:
        return True, t("duração do arquivo não disponível — verificação pulada")

    diff = abs(actual - expected_seconds)
    h_actual  = _fmt_dur(actual)
    h_expected = _fmt_dur(expected_seconds)

    if diff <= warn_threshold:
        return True, t("duração OK  arquivo={a}  fonte={e}  diff={d:.1f}s", a=h_actual, e=h_expected, d=diff)
    if diff <= fail_threshold:
        return True, t("AVISO duração divergente  arquivo={a}  fonte={e}  diff={d:.1f}s", a=h_actual, e=h_expected, d=diff)
    return False, t("FALHOU duração divergente  arquivo={a}  fonte={e}  diff={d:.1f}s", a=h_actual, e=h_expected, d=diff)


def _fmt_dur(seconds: float) -> str:
    """Formata segundos como H:MM:SS."""
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def verify_site_page(filepath: str | None) -> tuple[bool, str]:
    if not filepath:
        return False, t("wget não reportou arquivo salvo")
    path = Path(filepath)
    if not path.exists() or path.stat().st_size == 0:
        return False, t("arquivo ausente ou vazio")
    return True, f"OK ({path.stat().st_size} bytes)"


# ── Checksum ──────────────────────────────────────────────────────────────────

def calculate_checksum(filepath: str, algo: str = "sha256") -> str | None:
    """Calcula o checksum do arquivo em blocos (suporta arquivos grandes).
    Retorna o hex digest ou None se o arquivo não existir / erro.
    """
    path = Path(filepath)
    if not path.exists():
        return None
    h = hashlib.new(algo)
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):  # 1 MB por vez
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def verify_checksum(filepath: str, expected: str, algo: str = "sha256") -> tuple[bool, str]:
    """Compara o checksum atual do arquivo com o valor esperado armazenado no log.

    Antes do re-download: se o arquivo existir e o checksum bater → está íntegro,
    não precisa baixar de novo.
    """
    actual = calculate_checksum(filepath, algo)
    if actual is None:
        return False, t("arquivo ausente — checksum não calculável")
    if actual.lower() == expected.lower():
        return True, f"checksum OK  {algo.upper()}={actual[:16]}..."
    return False, (
        f"checksum FALHOU  {algo.upper()} esperado={expected[:16]}...  "
        f"obtido={actual[:16]}..."
    )


# ── Reconhecimento de lixo de download (a varredura em si: grouplog.sweep_leftovers) ──

JUNK_SUFFIXES = (".part", ".ytdl")
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".avi", ".mov", ".flv", ".ts", ".m4v", ".wmv"}
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wav", ".wma"}
MEDIA_EXTS = VIDEO_EXTS | AUDIO_EXTS


def fmt_size(size_bytes: int) -> str:
    return (
        f"{size_bytes / 1_073_741_824:.2f} GB" if size_bytes >= 1_073_741_824 else
        f"{size_bytes / 1_048_576:.1f} MB" if size_bytes >= 1_048_576 else
        f"{size_bytes / 1024:.1f} KB"
    )


def _is_fragment_leftover(path: Path) -> bool:
    """Reconhece as faixas de vídeo/áudio separadas que o yt-dlp baixa pra
    depois juntar (ex.: "titulo.f137.mp4", "titulo.f140.m4a") — se ainda
    estão soltas na pasta, é porque a mesclagem nunca terminou.
    """
    return re.search(r"\.(f\d+|vp9_tmp|thumb_tmp(\.orig\d*)?)\.\w+$", path.name) is not None


# ── Capa (thumbnail) embutida ─────────────────────────────────────────────────
# Regra: a capa OFICIAL do vídeo (WebP, JPG ou PNG) é sempre mantida. O frame do
# próprio vídeo só entra quando NÃO existe capa nenhuma.

def ffprobe_json(filepath: str, show_entries: str, timeout: float = 20) -> dict | None:
    """Roda o ffprobe com `-show_entries` e devolve o JSON (None se não conseguiu ler)."""
    try:
        out = subprocess.run(
            [tools.ffprobe_exe(), "-v", "error", "-show_entries", show_entries, "-of", "json", filepath],
            capture_output=True, text=True, timeout=timeout,
        )
        if out.returncode != 0:
            return None
        return json.loads(out.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None


def _probe_streams(filepath: str) -> list[dict] | None:
    """Lista os streams do arquivo (None se o ffprobe não conseguiu ler)."""
    data = ffprobe_json(
        filepath,
        "stream=index,codec_type,codec_name,width,height:stream_disposition=attached_pic:stream_tags=filename,mimetype",
    )
    return None if data is None else data.get("streams", [])


def _tag(st: dict, key: str) -> str:
    for k, v in (st.get("tags") or {}).items():
        if k.lower() == key:
            return str(v)
    return ""


def _is_cover(st: dict) -> bool:
    """O stream é uma imagem de capa? (stream attached_pic de MP4/MKV, ou anexo de MKV)"""
    if st.get("disposition", {}).get("attached_pic") == 1:
        return True
    name, mime = _tag(st, "filename").lower(), _tag(st, "mimetype").lower()
    if st.get("codec_type") == "attachment":
        return mime.startswith("image/") or name.startswith("cover")
    codec = (st.get("codec_name") or "").lower()
    return st.get("codec_type") == "video" and codec in ("mjpeg", "png", "webp", "bmp") and name.startswith("cover")


def has_embedded_thumbnail(filepath: str) -> bool:
    """True se o vídeo tem QUALQUER imagem de capa embutida (WebP, JPG ou PNG)."""
    streams = _probe_streams(filepath)
    return bool(streams) and any(_is_cover(st) for st in streams)


def _set_cover(path: Path, image: Path, mime: str, filename: str) -> tuple[bool, str]:
    """Embute `image` como capa do vídeo, SUBSTITUINDO qualquer capa que já exista.
    MKV: anexo (-attach). MP4/outros: faixa de imagem com disposição attached_pic."""
    streams = _probe_streams(str(path))
    if streams is None:
        return False, t("não conseguiu ler os streams do arquivo")
    drop = [st["index"] for st in streams if _is_cover(st)]
    kept = [st for st in streams if st["index"] not in drop]
    temp_out = path.parent / f"{path.stem}.thumb_tmp{path.suffix}"
    base = [tools.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(path)]
    drops = [a for idx in drop for a in ("-map", f"-0:{idx}")]
    try:
        if path.suffix.lower() in (".mkv", ".mka"):
            n = len(kept)  # índice do anexo novo na saída
            cmd = [*base, "-map", "0", *drops, "-attach", str(image),
                   f"-metadata:s:{n}", f"mimetype={mime}", f"-metadata:s:{n}", f"filename={filename}",
                   f"-metadata:s:{n}", f"title={COVER_TITLE}", "-c", "copy", str(temp_out)]
        else:
            n_video = sum(1 for st in kept if st.get("codec_type") == "video")
            cmd = [*base, "-i", str(image), "-map", "0", *drops, "-map", "1", "-c", "copy",
                   f"-disposition:v:{n_video}", "attached_pic", f"-metadata:s:v:{n_video}", f"title={COVER_TITLE}",
                   str(temp_out)]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if out.returncode != 0 or not temp_out.exists() or temp_out.stat().st_size == 0:
            return False, t("não conseguiu embutir: {detalhe}", detalhe=' '.join(out.stderr.split())[-300:])
        try:
            temp_out.replace(path)
        except OSError as exc:
            return False, t("não conseguiu substituir o arquivo (em uso?): {erro}", erro=exc)
        return True, "capa embutida"
    except subprocess.TimeoutExpired:
        return False, "tempo esgotado embutindo a capa"
    finally:
        if temp_out.exists() and temp_out != path:
            with contextlib.suppress(OSError):
                temp_out.unlink()


COVER_TITLE = "Capa"


def label_cover(filepath: str) -> bool:
    """Dá o título "Capa" à imagem de capa que o ffmpeg deixou como FAIXA de vídeo (depois de um regravar
    do MKV, como o das trilhas de áudio/legendas, o anexo vira "Trilha 2" no VLC — sem nome nem idioma).
    Só copia os streams (sem recodificar). Capa que ainda é anexo (attached_pic) não aparece como faixa
    e não é mexida. Devolve False só se a regravação falhou (o arquivo original fica intacto)."""
    path = Path(filepath)
    if path.suffix.lower() not in (".mkv", ".mka"):
        return True
    data = ffprobe_json(
        filepath, "stream=index,codec_type,codec_name:stream_disposition=attached_pic:stream_tags=filename,mimetype,title")
    todo = [st["index"] for st in (data or {}).get("streams", [])
            if _is_cover(st) and st.get("codec_type") == "video"
            and st.get("disposition", {}).get("attached_pic") != 1 and _tag(st, "title") != COVER_TITLE]
    if not todo:
        return True
    temp_out = path.parent / f"{path.stem}.thumb_tmp{path.suffix}"
    cmd = [tools.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(path), "-map", "0", "-c", "copy"]
    for idx in todo:
        cmd += [f"-metadata:s:{idx}", f"title={COVER_TITLE}"]
    try:
        out = subprocess.run([*cmd, str(temp_out)], capture_output=True, text=True, timeout=600)
        if out.returncode != 0 or not temp_out.exists() or temp_out.stat().st_size == 0:
            return False
        temp_out.replace(path)
        return True
    except (subprocess.TimeoutExpired, OSError):
        return False
    finally:
        if temp_out.exists():
            with contextlib.suppress(OSError):
                temp_out.unlink()


def _embed_official_cover(path: Path, video_id: str) -> tuple[bool, str]:
    """Tenta a capa oficial (servidor de miniaturas). Pula vídeo vertical (Shorts)."""
    from engine import covers
    streams = _probe_streams(str(path)) or []
    main = next((st for st in streams if st.get("codec_type") == "video"
                 and st.get("disposition", {}).get("attached_pic") != 1), None)
    if main and (main.get("height") or 0) > (main.get("width") or 0):
        return False, t("vídeo vertical")
    tmp = path.parent / f"{path.stem}.thumb_tmp.orig.jpg"
    try:
        ok, info = covers.fetch_official_thumbnail(video_id, tmp)
        if not ok:
            return False, info
        return _set_cover(path, tmp, "image/jpeg", "cover_official.jpg")
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def embed_thumbnail_from_frame(filepath: str, video_id: str | None = None) -> tuple[bool, str]:
    """Só pra vídeo SEM capa nenhuma. Com `video_id`, tenta antes a capa oficial; se não
    der, tira 1 frame (20%–80%, aleatório) do próprio vídeo e embute como 'cover_frame.jpg' (marca que
    é um frame, pra poder trocar pela oficial depois). Se já tem capa, não mexe em nada."""
    path = Path(filepath)
    if path.suffix.lower() not in VIDEO_EXTS:
        return False, t("não é vídeo (áudio não tem frame pra extrair)")
    streams = _probe_streams(filepath)
    if streams is None:
        # Não conseguiu ler os streams: não dá pra saber se já há capa — não mexe.
        return False, t("não conseguiu ler os streams — capa não alterada")
    if any(_is_cover(st) for st in streams):
        return True, t("já tem capa — mantida")

    if video_id:
        ok, msg = _embed_official_cover(path, video_id)
        if ok:
            return True, "capa oficial embutida"

    duration = _duration_of(filepath)
    if not duration:
        return False, t("não conseguiu ler metadados do arquivo")
    # Ponto aleatório entre 20% e 80%: evita vinheta/encerramento e frames iguais entre vídeos.
    frame_time = duration * random.uniform(0.2, 0.8)
    frame_path = path.parent / f"{path.stem}.thumb_tmp.jpg"
    try:
        out = subprocess.run(
            [tools.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-ss", str(frame_time),
             "-i", str(path), "-frames:v", "1", "-q:v", "3", str(frame_path)],
            capture_output=True, text=True, timeout=30,
        )
        if out.returncode != 0 or not frame_path.exists() or frame_path.stat().st_size == 0:
            return False, t("não conseguiu extrair frame: {detalhe}", detalhe=' '.join(out.stderr.split())[-300:])
        ok, msg = _set_cover(path, frame_path, "image/jpeg", "cover_frame.jpg")
        return (True, t("thumbnail gerada a partir do próprio vídeo e embutida")) if ok else (False, msg)
    except subprocess.TimeoutExpired:
        return False, "tempo esgotado extraindo o frame"
    finally:
        with contextlib.suppress(OSError):
            frame_path.unlink()


# ── Utilitários de leitura (ffprobe) ──────────────────────────────────────────

def _duration_of(filepath: str) -> float:
    try:
        out = subprocess.run(
            [tools.ffprobe_exe(), "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", filepath],
            capture_output=True, text=True, timeout=20,
        )
        return float((out.stdout or "0").strip() or 0)
    except (subprocess.TimeoutExpired, ValueError):
        return 0.0
