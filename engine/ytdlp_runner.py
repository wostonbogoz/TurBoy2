"""Motor de download: yt-dlp como biblioteca Python (não como binário solto).

Cada link é processado individualmente (chamada isolada), com opções montadas
a partir da config atual e do tipo de URL já classificado.
"""
from __future__ import annotations

import glob
import os
import re
import time
from pathlib import Path

import yt_dlp

from audio_languages import name_of, pick_code
from config import Config
from i18n import t
from engine import antiblock, dashboard, progress
from engine.audiotracks import AudioTracksPP, MultiAudioSelector
from engine.naming import build_format_string, build_output_template, extract_video_id
from engine.verify import (
    _duration_of, embed_thumbnail_from_frame, has_embedded_thumbnail, label_cover,
    verify_duration_match, verify_media_file, verify_media_quick, verify_streams,
)
from tools import has_deno

# Detecção de bloqueio (429, limite de sessão, anti-bot, "giving up after") e de erro
# permanente: engine/antiblock.py (is_blocked / is_permanent).
#
# Antes o yt-dlp martelava a mesma tentativa instantaneamente pra sempre quando o servidor
# cortava a resposta, travando esse item (e o lote inteiro). Agora: teto de tentativas +
# pausa crescente entre elas — se ainda assim não resolver, o yt-dlp desiste ("giving up
# after") e a camada de cima para o lote em vez de ficar preso num item só.
MAX_RETRIES = 12


def _retry_backoff(n: int) -> float:
    """Pausa crescente entre tentativas: 1s, 2s, 4s, 8s, 16s, 30s, 30s...
    (nunca martela na hora, nunca passa de 30s por tentativa)."""
    return min(30, 2 ** n)


# Quando a lista de formatos do YouTube vem pobre (só 360p/480p: o cliente padrão falhou e caiu no formato 18),
# a extração é refeita com estes clientes, em ordem, ANTES de baixar. Desde o yt-dlp 2026.08.19 o
# `web_safari` não é mais padrão (por isso "default,web_safari" = padrão + web_safari).
LOW_QUALITY_CLIENTS = ("default,web_safari", "tv_samsung", "web_embedded", "mweb")
_LOW_RES = 720  # abaixo disto (e abaixo do limite pedido) a lista é tratada como suspeita


def _is_youtube(url: str) -> bool:
    u = url.lower()
    return "youtube.com" in u or "youtu.be" in u


def _is_tiktok(url: str) -> bool:
    return "tiktok.com" in url.lower()


def _res_of(fmts) -> int:
    """Maior resolução (menor lado, igual ao `res` do yt-dlp: vale p/ vertical e horizontal) entre os formatos com vídeo."""
    best = 0
    for f in fmts or []:
        if f.get("vcodec") in (None, "none"):
            continue
        w, h = f.get("width") or 0, f.get("height") or 0
        best = max(best, min(w, h) if w and h else (h or w))
    return best


def _fps_block(fmts, res_cap: int, fps_cap: int) -> tuple[int, float] | None:
    """(resolução, menor fps oferecido) se na MELHOR resolução dentro do limite pedido TODOS os formatos
    passam do teto de fps (ex.: teto 30 fps e o 1080p só existe em 60) — o item vira "incompleto" em vez de
    descer de resolução. None = há formato dentro do teto (ou fps desconhecido): baixa normalmente."""
    def res(f) -> int:
        w, h = f.get("width") or 0, f.get("height") or 0
        return min(w, h) if w and h else (h or w)

    videos = [f for f in fmts or [] if f.get("vcodec") not in (None, "none") and res(f) > 0]
    pool = [f for f in videos if res(f) <= res_cap] if res_cap else videos
    if not pool:
        pool = [f for f in videos if res(f) == min(res(v) for v in videos)] if videos else []
    if not pool:
        return None
    best = max(res(f) for f in pool)
    fps = [f.get("fps") or 0 for f in pool if res(f) == best]
    if not fps or min(fps) <= 0 or min(fps) <= fps_cap + 0.5:  # tolerância p/ 29.97 / 59.94
        return None
    return best, min(fps)


def _res_block(fmts, res_cap: int) -> int | None:
    """Menor resolução oferecida se TODOS os vídeos candidatos passam do teto pedido (senão None).
    Candidatos = vídeos SEPARADOS (os que o seletor `bv+ba` usa); sem nenhum, qualquer formato com vídeo.
    O yt-dlp trata `res:N` como preferência e, sem nada <= N, pega o menor acima: aqui vira \"incompleto\"."""
    def res(f) -> int:
        w, h = f.get("width") or 0, f.get("height") or 0
        return min(w, h) if w and h else (h or w)

    videos = [f for f in fmts or [] if f.get("vcodec") not in (None, "none") and res(f) > 0]
    separate = [f for f in videos if f.get("acodec") in (None, "none")]
    pool = separate or videos
    if not res_cap or not pool:
        return None
    lowest = min(res(f) for f in pool)
    return lowest if lowest > res_cap else None


def _delivered(info) -> str:
    """Rótulo do que foi entregue, ex.: \"1080p60 avc1+opus\" (resolução pelo menor lado, igual ao teto)."""
    fmts = (info or {}).get("requested_formats") or [info or {}]
    video = next((f for f in fmts if f.get("vcodec") not in (None, "none")), None)
    audios = [f for f in fmts if f.get("acodec") not in (None, "none")]
    parts = []
    if video:
        h = _res_of([video])
        fps = video.get("fps")
        parts.append((f"{h}p" if h else "") + (str(round(fps)) if fps else ""))
        parts.append(str(video.get("vcodec")).split(".")[0])
    codecs = list(dict.fromkeys(str(a.get("acodec")).split(".")[0] for a in audios))
    label = " ".join(x for x in parts[:1] if x)
    vc = parts[1] if len(parts) > 1 else ""
    mix = "+".join(x for x in [vc, *codecs] if x)
    return f"{label} {mix}".strip()


class _SilentLogger:
    """Engole toda a saída do yt-dlp e dos auxiliares que ele chama (Deno, PO Token,
    impersonate, AtomicParsley, mutagen, ffmpeg...): quem mostra o andamento é o menu."""

    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


class _ErrorTrackingYDL(yt_dlp.YoutubeDL):
    """Guarda a última mensagem de erro — com ignoreerrors=True o yt-dlp só
    reporta o erro (não levanta), e o motivo real se perderia."""

    last_error: str | None = None
    sub_keys: list[str] = []      # idiomas de legenda pedidos (chaves de audio_languages), em ordem
    sub_notes: list[str] = []     # avisos sobre legendas (falha ao baixar)
    sub_missing: list[str] = []   # aviso "sem legenda no idioma" (não aparece no TikTok)
    low_res_below: int = 0        # >0: se a MELHOR resolução oferecida for menor que isto, não baixa (o chamador troca de cliente)
    low_best: int = 0             # resolução que disparou o aviso acima (0 = lista boa)
    res_cap: int = 0              # limite de resolução pedido (0 = sem limite)
    fps_cap: int = 0              # >0: limite de fps pedido; acima dele a MELHOR resolução vira "incompleto"
    res_blocked: int | None = None  # menor resolução oferecida quando TUDO passa do teto de resolução ("incompleto")
    fps_blocked: tuple[int, float] | None = None  # (resolução, fps) que disparou o "incompleto"
    excluded_ids: tuple[str, ...] = ()  # format_ids já descartados neste item (não contam no teto de fps)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.sub_keys, self.sub_notes, self.sub_missing = [], [], []

    def process_video_result(self, info_dict, download=True):
        dashboard.set_title(info_dict.get("title"))  # título real já na extração (antes do download)
        if download and self.low_res_below:
            best = _res_of(info_dict.get("formats"))
            if 0 < best < self.low_res_below:
                self.low_best = best
                download = False  # lista pobre: nada é baixado, o chamador refaz com outro cliente
        if download and self.res_cap:
            usable = [f for f in info_dict.get("formats") or [] if f.get("format_id") not in self.excluded_ids]
            self.res_blocked = _res_block(usable, self.res_cap)
            if self.res_blocked:
                download = False  # só existe acima do teto de resolução: não baixa (o chamador marca "incompleto")
        if download and self.fps_cap:
            usable = [f for f in info_dict.get("formats") or [] if f.get("format_id") not in self.excluded_ids]
            self.fps_blocked = _fps_block(usable, self.res_cap, self.fps_cap)
            if self.fps_blocked:
                download = False  # só existe acima do teto de fps: não baixa (o chamador marca "incompleto")
        return super().process_video_result(info_dict, download)

    def report_error(self, message, *args, **kwargs):
        self.last_error = str(message)
        return super().report_error(message, *args, **kwargs)

    def report_warning(self, message, only_once=False):
        if "Unable to download video subtitles" in str(message):  # 429 etc.: o vídeo segue sem a legenda
            self.sub_notes.append(t("legenda não baixada ({motivo})", motivo=str(message)[-90:]))
        return super().report_warning(message, only_once)

    def process_subtitles(self, video_id, normal_subtitles, automatic_captions):
        """Só as legendas dos idiomas pedidos, na ordem pedida: manual do criador ou automática no
        idioma do próprio vídeo. A TRADUÇÃO automática nunca entra (dispara erro 429 do YouTube)."""
        if not self.sub_keys:
            return super().process_subtitles(video_id, normal_subtitles, automatic_captions)
        manual = normal_subtitles or {}
        auto = {code: fmts for code, fmts in (automatic_captions or {}).items()
                if not any("tlang=" in (f.get("url") or "") for f in fmts)}
        picked_manual: dict = {}
        picked_auto: dict = {}
        codes: list[str] = []
        missing: list[str] = []
        for key in self.sub_keys:
            code = pick_code(key, manual)
            if code:
                picked_manual[code] = manual[code]
            else:
                code = pick_code(key, auto)
                if code:
                    picked_auto[code] = auto[code]
            if code and code not in codes:
                codes.append(code)
            elif not code:
                missing.append(t(name_of(key)))
        if missing:
            self.sub_missing.append(t("sem legenda em: {idiomas}", idiomas=", ".join(missing)))
        if not codes:
            return None
        self.params["subtitleslangs"] = [re.escape(c) for c in codes]
        return super().process_subtitles(video_id, picked_manual, picked_auto)


def _postprocessors(cfg: Config) -> list[dict]:
    pps: list[dict] = []
    if cfg.DownloadMode == "Video":
        # Download nativo, sem recodificar: todo vídeo termina em .mkv só copiando os streams
        # (pula o que já saiu em mkv). Cobre o que não passa por mesclagem (ex.: TikTok).
        pps.append({"key": "FFmpegVideoRemuxer", "preferedformat": "mkv"})
        if cfg.Subtitles and cfg.SubtitleLanguages:
            # Legendas viram SRT e entram no MKV (os .srt soltos são apagados depois de embutir)
            pps.append({"key": "FFmpegSubtitlesConvertor", "format": "srt"})
            pps.append({"key": "FFmpegEmbedSubtitle", "already_have_subtitle": False})
    if cfg.DownloadMode == "MP3":
        pps.append(
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": cfg.MP3_Bitrate,
            }
        )
    if cfg.EmbedMetadata:
        pps.append({"key": "FFmpegMetadata", "add_metadata": True})
    if cfg.EmbedThumbnail and cfg.DownloadMode != "Site":
        if cfg.DownloadMode == "Video":
            # O Explorer não mostra capa WebP em MKV — JPG é o formato aceito.
            pps.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg"})
        pps.append({"key": "EmbedThumbnail"})
    return pps


def build_ydl_opts(
    cfg: Config,
    folder_name: str | None = None,
    index: int | None = None,
    total: int | None = None,
    date_filter: str | None = None,
    url: str = "",
) -> dict:
    opts: dict = {
        "format": build_format_string(cfg),
        "outtmpl": build_output_template(cfg, folder_name, index, total),
        "postprocessors": _postprocessors(cfg),
        "postprocessor_hooks": [progress.pp_hook],
        # Cada chamada baixa exatamente 1 vídeo — canais/playlists já foram
        # enumerados item a item antes de chegar aqui (ver engine/enumerate.py).
        "noplaylist": True,
        "ignoreerrors": True,
        "logger": _SilentLogger(),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,  # o andamento é mostrado pelo menu (engine/dashboard.py)
        "restrictfilenames": not cfg.KeepEmojis,
    }
    if cfg.DownloadMode == "Video":
        # Trilhas: original + idiomas marcados, na ordem (ligado ao YoutubeDL em download_one)
        opts["format"] = MultiAudioSelector(opts["format"], cfg.AudioLanguages)
        if cfg.Subtitles and cfg.SubtitleLanguages:
            opts.update(writesubtitles=True, writeautomaticsub=True, subtitlesformat="srt/best")
    if cfg.EmbedThumbnail and cfg.DownloadMode != "Site":
        # Sem isso, o postprocessor EmbedThumbnail não tem imagem pra embutir
        # (--embed-thumbnail na CLI ativa isso sozinho; pela API Python não).
        opts["writethumbnail"] = True
        # Prioriza AtomicParsley sobre mutagen pra embutir a capa em mp4/m4a
        # (mutagen continua instalado pra outros postprocessors do yt-dlp,
        # ex.: tags de áudio ogg/opus/flac). Se o AtomicParsley não existir,
        # o próprio yt-dlp já cai pro método via ffmpeg sozinho.
        opts.setdefault("compat_opts", []).append("embed-thumbnail-atomicparsley")

    # date_filter: aplicado só na enumeração (a data exata por vídeo custaria 1 consulta cada).

    if cfg.DownloadMode == "Video":
        opts["merge_output_format"] = "mkv"  # mescla direto em MKV, sem recodificar
        # Limites como TETO preferido, igual à resolução: "res:N" / "fps:N" escolhem o MAIOR valor <= N
        # (60 → se não houver, 30 → se não houver, o menor existente), nativamente, sem conversão.
        # `res` usa o menor lado (vertical e horizontal). Na MESMA res+fps a maior taxa de bits vence
        # (o AV1 do YouTube vinha com pouca taxa e saía pixelado); o codec só desempata.
        res_key = f"res:{cfg.MaxResolution}" if cfg.MaxResolution.isdigit() else "res"
        fps_key = f"fps:{cfg.MaxFPS}" if cfg.MaxFPS.isdigit() else "fps"
        # `proto` antes de `br`: o tbr dos formatos HLS (m3u8) é só uma ESTIMATIVA do manifesto (o pico),
        # bem acima da taxa real — no teste real o 270 "4824k" baixou o mesmo tamanho do 137 "2383k" DASH.
        # Na mesma res+fps, https (taxa real) vem antes; só então a maior taxa decide.
        if _is_tiktok(url):
            opts["format_sort"] = [res_key, fps_key, "proto", "br", "vcodec:h265"]
        else:
            opts["format_sort"] = [res_key, fps_key, "proto", "br", "vcodec:av01"]

    if cfg.DownloadMode == "MP3" and (cfg.MP3_Hz != "Padrao" or cfg.MP3_Normalize):
        audio_args: list[str] = []
        if cfg.MP3_Hz != "Padrao":
            audio_args += ["-ar", cfg.MP3_Hz]
        if cfg.MP3_Normalize:
            # yt-dlp não tem um postprocessor nativo de loudness — aplicamos
            # o filtro de normalização (EBU R128, single-pass) direto no
            # ffmpeg via postprocessor_args, na mesma passada da conversão.
            audio_args += ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"]
        opts.setdefault("postprocessor_args", {})["FFmpegExtractAudio"] = audio_args

    # Proxy, cookies, PO Token, impersonate, Deno, geo e pausas: engine/antiblock.py
    # (as mesmas opções valem na enumeração).
    opts.update(antiblock.network_opts(cfg, url))

    # Retries internos de fragmento — resolve pedaço corrompido/interrompido
    # sem descartar o progresso já baixado (mais eficiente que reiniciar o
    # vídeo inteiro, que é o que o nosso retry por item faz). Teto (não mais
    # infinito) + pausa crescente entre tentativas — ver MAX_RETRIES/
    # _retry_backoff acima.
    opts["retries"] = MAX_RETRIES
    opts["fragment_retries"] = MAX_RETRIES
    opts["retry_sleep_functions"] = {"http": _retry_backoff, "fragment": _retry_backoff}
    opts["skip_unavailable_fragments"] = False
    # Reconecta automaticamente streams HLS/DASH que caem no meio (evita
    # vídeo cortado por instabilidade momentânea de rede).
    opts["external_downloader_args"] = {
        "ffmpeg_i": ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
    }

    return opts


def _extract_final_filepath(info: dict) -> str | None:
    """Descobre o caminho real do arquivo final (pós-conversão/postprocessing)."""
    if not info:
        return None
    for rd in info.get("requested_downloads") or []:
        path = rd.get("filepath") or rd.get("_filename")
        if path:
            return path
    return info.get("filepath") or info.get("_filename")


def _cleanup_failed_download(filepath: str) -> bool:
    """Apaga o arquivo que falhou na verificação de integridade e todos os seus
    resquícios: fragmentos .part/.ytdl e as faixas de vídeo/áudio separadas que
    o yt-dlp baixa pra depois juntar (.fNNN.ext), quando a mesclagem falha ou o
    processo é interrompido no meio. Vale pra YouTube e TikTok (mesmo pipeline).

    Retorna True só se TUDO que foi encontrado realmente saiu do disco. Um arquivo que o ffmpeg/EmbedThumbnail acabou de escrever pode
    ficar com o handle preso por um instante — tenta remover algumas vezes
    com pausa curta antes de desistir, em vez de só uma tentativa (sem isso,
    o arquivo corrompido ficava intocado e a PRÓXIMA tentativa via "has
    already been downloaded" reaproveitava ele pra sempre, nunca rebaixando).
    """
    path = Path(filepath)
    stem = path.stem  # nome sem a última extensão (ex.: "titulo" de "titulo.mp4")
    pattern = glob.escape(str(path.parent)) + os.sep + f"{glob.escape(stem)}.*"
    all_removed = True
    for leftover in glob.glob(pattern):
        removed = False
        for tentativa in range(5):
            try:
                os.remove(leftover)
                removed = True
                break
            except FileNotFoundError:
                removed = True  # já não existe mais — nada a fazer, sem conflito
                break
            except OSError:
                time.sleep(0.3 * (tentativa + 1))
        if not removed:
            all_removed = False
    return all_removed


_STOP = object()  # sinal interno: não deu pra apagar o arquivo ruim — insistir não adianta


class _ItemDownload:
    """Estado e etapas do download de UM link (ver download_one).

    Fluxo de cada tentativa: preparar → extrair/baixar → (lista pobre? troca de cliente)
    → (só acima do teto de fps? incompleto) → integridade → duração → faixas → capa →
    checagem final. Falhou: limpa os restos e tenta de novo (pausa crescente).
    """

    def __init__(self, url: str, cfg: Config, folder_name: str | None, index: int | None,
                 total: int | None, date_filter: str | None) -> None:
        self.url = url
        self.cfg = cfg
        self.opts = build_ydl_opts(cfg, folder_name, index, total, date_filter, url)
        self.excluded_formats: list[str] = []  # format_ids que já falharam neste item (ver _accept)
        self.applied_exclusions = 0
        # Nome do .temp.EXT que o yt-dlp usa durante o download (só vira o nome final depois que
        # TUDO termina). Sem isso, um download que falha no meio deixaria esse arquivo (e seus
        # fragmentos) largado na pasta, já que os pontos de falha nunca conheceriam o nome.
        self.tracked_files: set[str] = set()
        self.opts["progress_hooks"] = [self._track_filename, progress.download_hook]

        self.cap = int(cfg.MaxResolution) if cfg.MaxResolution.isdigit() else 4320
        self.low_floor = min(self.cap, _LOW_RES)  # melhor resolução abaixo disto = lista suspeita
        # Só no YouTube, em modo Vídeo e com o cliente em "Auto" (cliente escolhido à mão é respeitado).
        self.clients: list[str | None] = [None]
        if cfg.DownloadMode == "Video" and _is_youtube(url) and cfg.AntiBlock_PlayerClient == "Auto":
            self.clients += list(LOW_QUALITY_CLIENTS)
        self.client_idx = 0
        self.attempts = 1 + max(0, cfg.RetryOnFail) + len(self.clients) - 1
        self.last_error = t("falha desconhecida")

    def _track_filename(self, d: dict) -> None:
        fn = d.get("filename")
        if fn:
            self.tracked_files.add(fn)

    # ---- pós-processamento de um arquivo já baixado -------------------------------------

    def _ensure_thumbnail(self, filepath: str) -> None:
        """Só roda depois que o arquivo JÁ passou na integridade e só se a capa oficial da
        plataforma (via yt-dlp) falhou — se já tem capa embutida, não mexe em nada."""
        if not (self.cfg.EmbedThumbnail and self.cfg.DownloadMode != "Site"):
            return
        # Best-effort: não derruba o download bom, mas AVISA o motivo e tenta mais uma vez.
        reason = "desconhecido"
        try:
            if has_embedded_thumbnail(filepath):
                return
            for _ in range(2):
                step = progress.Step("capa (frame)", "thumb", _duration_of(filepath) or None)
                ok, reason = embed_thumbnail_from_frame(filepath, extract_video_id(self.url))
                step.end(ok=ok)
                if ok:
                    return
                time.sleep(2)
        except Exception as exc:  # noqa: BLE001 — capa é best-effort, nunca invalida um download bom
            reason = t("erro inesperado: {erro}", erro=exc)
        dashboard.note("        " + t("aviso: capa não embutida ({motivo})", motivo=reason))

    def _expects_audio(self, info) -> bool | None:
        """True se a fonte tem áudio (então o arquivo final TEM que ter); None se não dá pra saber."""
        if not info or self.cfg.DownloadMode == "Site":
            return None
        fmts = info.get("requested_formats") or [info]
        return True if any((f.get("acodec") not in (None, "none")) for f in fmts) else None

    @staticmethod
    def _audio_tracks(info) -> int:
        """Quantas trilhas de áudio o arquivo final precisa ter (1 quando não dá pra saber)."""
        fmts = (info or {}).get("requested_formats") or []
        return max(1, sum(1 for f in fmts if f.get("acodec") not in (None, "none")))

    def _exclude_tiktok_silent_format(self, msg: str, info) -> None:
        """Bug do TikTok (yt-dlp #16950): alguns formatos bytevc1 dizem ter áudio mas vêm sem.
        Esse formato sai da seleção e a próxima tentativa pega o melhor dos restantes."""
        if not (_is_tiktok(self.url) and ("áudio ausente" in msg or t("áudio ausente") in msg)):
            return
        for f in (info or {}).get("requested_formats") or [info or {}]:
            fid = f.get("format_id")
            if fid and f.get("vcodec") not in (None, "none") and fid not in self.excluded_formats:
                self.excluded_formats.append(fid)

    def _reject(self, filepath: str, msg: str):
        """Reprovou: apaga o arquivo ruim e deixa o retry seguir (None). Se não der pra apagar
        (em uso?), devolve _STOP: a próxima tentativa só reaproveitaria o mesmo arquivo ruim."""
        self.last_error = msg
        if not _cleanup_failed_download(filepath):
            self.last_error = msg + t(" — e não consegui apagar o arquivo corrompido (apague manualmente): {caminho}", caminho=filepath)
            return _STOP
        return None

    def _accept(self, filepath: str, ok_msg: str, info):
        """Camadas finais depois da integridade+duração: coerência das faixas → capa →
        conferência completa do arquivo FINAL (a capa reescreve o arquivo com ffmpeg).
        Devolve (True, msg, caminho) se aprovado, _STOP ou None (ver _reject)."""
        step = progress.Step("faixas")
        s_ok, s_msg = verify_streams(filepath, self._expects_audio(info), self._audio_tracks(info))
        step.end(ok=s_ok)
        if s_ok:
            self._ensure_thumbnail(filepath)
            label_cover(filepath)  # capa que virou "Trilha 2" no player ganha o título "Capa" (best-effort)
            step = progress.Step("checagem", "decode", _duration_of(filepath) or None)
            s_ok, s_msg = verify_media_file(filepath)
            step.end(ok=s_ok)
            if s_ok:
                delivered = _delivered(info) if self.cfg.DownloadMode == "Video" else ""
                return True, f"{ok_msg} | " + t("entregue: {qualidade}", qualidade=delivered) if delivered else ok_msg, filepath
            s_msg = t("arquivo corrompido depois de embutir a capa: {detalhe}", detalhe=s_msg)
        self._exclude_tiktok_silent_format(s_msg, info)
        return self._reject(filepath, s_msg)

    def _expected_duration(self, info) -> float | None:
        if not info or self.cfg.DownloadMode == "Site":
            return None
        raw = info.get("duration") or (
            info.get("entries", [{}])[0].get("duration") if info.get("entries") else None
        )
        try:
            return float(raw) if raw else None
        except (TypeError, ValueError):
            return None

    def _validate(self, filepath: str, info):
        """Integridade barata (existe, duração legível) → duração esperada → _accept. A
        decodificação COMPLETA roda uma vez só, no arquivo final (depois da capa)."""
        step = progress.Step("integridade")
        ok, verify_msg, _dur = verify_media_quick(filepath)
        step.end(ok=ok)
        if not ok:
            return self._reject(filepath, verify_msg)
        expected = self._expected_duration(info)
        if not expected:
            return self._accept(filepath, verify_msg, info)
        step = progress.Step("duração")
        dur_ok, dur_msg = verify_duration_match(filepath, expected)
        step.end(ok=dur_ok)
        if not dur_ok:
            return self._reject(filepath, dur_msg)
        return self._accept(filepath, dur_msg, info)

    # ---- uma tentativa -------------------------------------------------------------------

    def _begin_attempt(self) -> None:
        self.tracked_files.clear()  # só os arquivos desta tentativa
        progress.reset()
        client = self.clients[self.client_idx]
        if client:
            self.opts.setdefault("extractor_args", {}).setdefault("youtube", {})["player_client"] = client.split(",")
        if len(self.excluded_formats) != self.applied_exclusions:  # formato que falhou sai da seleção
            spec = build_format_string(self.cfg, tuple(self.excluded_formats))
            self.opts["format"] = MultiAudioSelector(spec, self.cfg.AudioLanguages)
            self.applied_exclusions = len(self.excluded_formats)

    def _extract(self):
        cfg, opts = self.cfg, self.opts
        with _ErrorTrackingYDL(opts) as ydl:
            # Último cliente da lista: baixa o que vier (nada mais a tentar).
            ydl.low_res_below = self.low_floor if self.client_idx < len(self.clients) - 1 else 0
            ydl.res_cap = int(cfg.MaxResolution) if cfg.MaxResolution.isdigit() else 0
            ydl.fps_cap = int(cfg.MaxFPS) if cfg.DownloadMode == "Video" and cfg.MaxFPS.isdigit() else 0
            ydl.excluded_ids = tuple(self.excluded_formats)
            if isinstance(opts["format"], MultiAudioSelector):
                opts["format"].bind(ydl)
                ydl.add_post_processor(AudioTracksPP(ydl), when="post_process")
                if cfg.Subtitles:
                    ydl.sub_keys = list(cfg.SubtitleLanguages)
            info = ydl.extract_info(self.url, download=True)
        return ydl, info

    @staticmethod
    def _deno_hint() -> str:
        return "" if has_deno() else " " + t("(Deno não instalado)")

    def _next_client(self, ydl) -> None:
        """Lista de formatos pobre: nada foi baixado → o próximo cliente refaz a extração."""
        self.client_idx += 1
        self.last_error = f"qualidade baixa ({ydl.low_best}p)"
        progress.finish_download(ok=False)
        dashboard.note("        " + t(
            "aviso: veio só {altura}p (limite pedido: {limite}p){dica} — refazendo com o cliente {cliente}",
            altura=ydl.low_best, limite=self.cap, dica=self._deno_hint(), cliente=self.clients[self.client_idx]))
        time.sleep(antiblock.gap(self.cfg, 0.5))  # pausa curta: é uma extração a mais no mesmo vídeo

    def _warn_low_res(self, info) -> None:
        low_h = _res_of(info.get("requested_formats") or [info]) if self.cfg.DownloadMode == "Video" else 0
        if 0 < low_h < self.low_floor:  # já tentou todos os clientes: salva e avisa
            dashboard.note("        " + t(
                "aviso: vídeo salvo em {altura}p (limite pedido: {limite}p){dica} — a fonte só ofereceu essa qualidade",
                altura=low_h, limite=self.cap, dica=self._deno_hint()))

    def _after_extract(self, ydl, info):
        """Devolve o resultado final (4-tupla), _STOP, ou None (tentativa falhou: segue o retry)."""
        if ydl.res_blocked:  # só existe acima do teto de resolução: nada baixado, item "incompleto"
            progress.finish_download(ok=False)
            return False, t("só existe {altura}p ou mais (limite: {limite}p) — não baixado",
                            altura=ydl.res_blocked, limite=self.cfg.MaxResolution), None, True
        if ydl.fps_blocked:  # só existe acima do teto de fps: nada baixado, item "incompleto" (não é erro)
            progress.finish_download(ok=False)
            res_b, fps_b = ydl.fps_blocked
            return False, t("só existe {altura}p a {fps} fps (limite: {limite} fps) — não baixado",
                            altura=res_b, fps=round(fps_b), limite=self.cfg.MaxFPS), None, True
        missing = [] if _is_tiktok(self.url) else ydl.sub_missing  # TikTok não tem legenda por idioma: aviso inútil
        for note in dict.fromkeys([*ydl.sub_notes, *missing]):  # legenda nunca derruba o vídeo: só avisa
            dashboard.note("        " + t("aviso: {texto}", texto=note))
        progress.finish_download(ok=info is not None)
        filepath = _extract_final_filepath(info)
        if not filepath:
            self.last_error = ydl.last_error or t("yt-dlp não reportou o arquivo final")
            return None
        self._warn_low_res(info)
        res = self._validate(filepath, info)
        return (*res, False) if isinstance(res, tuple) else res

    def run(self) -> tuple[bool, str, str | None, bool]:
        cfg = self.cfg
        for attempt in range(self.attempts):
            self._begin_attempt()
            try:
                ydl, info = self._extract()
                if ydl.low_best:
                    self._next_client(ydl)
                    continue
                outcome = self._after_extract(ydl, info)
                if outcome is _STOP:
                    break
                if outcome:
                    return outcome
            except yt_dlp.utils.DownloadError as exc:
                self.last_error = str(exc) or f"DownloadError ({type(exc).__name__})"
            except Exception as exc:  # noqa: BLE001 — falha inesperada não deve derrubar o lote
                self.last_error = t("Erro inesperado: {erro}", erro=exc if str(exc) else type(exc).__name__)

            # Só chega aqui quando a tentativa falhou: limpa qualquer .temp.EXT/fragmento que ela
            # tenha deixado, mesmo sem ter gerado um filepath final.
            for leftover in self.tracked_files:
                _cleanup_failed_download(leftover)

            if antiblock.is_blocked(self.last_error):
                break  # bloqueio/cota: repetir agora só gasta mais cota (e piora o bloqueio)
            if antiblock.is_permanent(self.last_error):
                break  # privado/removido/só pra membros...: repetir não resolve, só gasta cota
            if attempt < self.attempts - 1:
                time.sleep(antiblock.backoff_seconds(cfg, attempt + 1))  # pausa crescente entre tentativas
        return False, self.last_error, None, False


def download_one(
    url: str,
    cfg: Config,
    folder_name: str | None = None,
    index: int | None = None,
    total: int | None = None,
    date_filter: str | None = None,
) -> tuple[bool, str, str | None, bool]:
    """Baixa um único link, verifica integridade e tenta de novo em caso de falha.
    Retorna (sucesso, mensagem, filepath_do_arquivo_baixado, incompleto). `incompleto` = True quando o
    vídeo só existe acima do teto de fps pedido: nada foi baixado e não é erro (sucesso = False).
    """
    return _ItemDownload(url, cfg, folder_name, index, total, date_filter).run()
