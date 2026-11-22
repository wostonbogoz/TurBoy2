"""Classificação de URL, format string do yt-dlp e template de nomes de arquivo."""
from __future__ import annotations

import re

from config import Config


def detect_url_type(url: str) -> str:
    if re.search(r"/channel/|/@|/user/|/c/", url) and not re.search(r"watch\?|/video/", url):
        return "channel"
    if "list=" in url and "watch?v=" not in url:
        return "playlist"
    if "playlist" in url and "watch?v=" not in url:
        return "playlist"
    if re.search(r"tiktok\.com/@[^/]+/?$", url):
        return "channel"
    return "single"


_YT_TIME_PARAMS = {"t", "start", "time_continue"}


def strip_youtube_time(url: str) -> str:
    """Link de YouTube com marca de tempo (`&t=66s`, `?start=66`, `#t=66s`) vira o link do vídeo completo.
    Só tira os parâmetros de tempo; `v=`, `list=` etc. ficam. Outros sites passam intactos."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    parts = urlsplit(url.strip())
    host = parts.netloc.lower()
    if not (host.endswith("youtube.com") or host.endswith("youtu.be") or host.endswith("youtube-nocookie.com")):
        return url
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                       if k.lower() not in _YT_TIME_PARAMS], safe="/")
    fragment = "" if parts.fragment.lower().startswith(("t=", "start=")) else parts.fragment
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, fragment))


def build_format_string(cfg: Config, exclude_ids: tuple[str, ...] = ()) -> str | None:
    if cfg.DownloadMode == "Video":
        # Sem filtro de altura/fps aqui: os limites de resolução e fps vão no format_sort
        # ("res:N", "fps:N" — ver ytdlp_runner.build_ydl_opts). `[height<=N]` comparava a ALTURA
        # total e descartava vídeo vertical (1080x1920 tem altura 1920 → caía para 540p);
        # `res` usa o menor lado e vale para vertical e horizontal.
        # `exclude_ids`: formatos que já falharam (ex.: bytevc1 do TikTok que vem sem áudio).
        # `bv+ba` (vídeo SÓ de vídeo + áudio SÓ de áudio) vem primeiro: um formato já com áudio (HLS 96, 18, 22)
        # ganharia na taxa de bits total (inclui o áudio), viria com UMA trilha de áudio fixa (às vezes uma
        # dublagem, ex.: espanhol num vídeo brasileiro) e perderia as dublagens marcadas. Só se não houver
        # formato separado cai para `bv*` / `b`.
        ex = "".join(f"[format_id!={i}]" for i in exclude_ids)
        return f"bv{ex}+ba/bv*{ex}+ba/b{ex}"

    if cfg.DownloadMode in ("Audio Original", "MP3"):
        return "ba/b"
    return None  # Site


def build_output_template(
    cfg: Config,
    folder_name: str | None = None,
    index: int | None = None,
    total: int | None = None,
) -> str:
    root = cfg.RootPath
    date = "%(upload_date>%Y-%m-%d)s"
    channel = "%(channel)s"
    title = "%(title)s"
    ext = "%(ext)s"

    if not cfg.FileSystem:
        return f"{root}/%(title)s [%(id)s].%(ext)s"

    o, c = ("[", "]") if cfg.UseBrackets else ("", "")
    sep = "_" if cfg.UseSeparator else ""

    # Índice calculado aqui (não %(autonumber)s do yt-dlp): cada vídeo é
    # baixado numa chamada isolada, então o autonumber do yt-dlp sempre
    # reiniciaria em 1. A largura do padding acompanha o total de itens
    # (376 itens -> 001..376 | 1790 itens -> 0001..1790).
    if index is not None and total is not None and total > 0:
        width = len(str(total))
        index_token = f"{index:0{width}d}"
    else:
        index_token = "%(autonumber)s"

    prefix = ""
    if cfg.UseIndex:
        prefix += f"{o}{index_token}{c}{sep}"
    if cfg.UseDate:
        prefix += f"{o}{date}{c}{sep}"
    if cfg.UseChannel:
        prefix += f"{o}{channel}{c}{sep}"

    prefix_single = ""
    if cfg.UseDate:
        prefix_single += f"{o}{date}{c}{sep}"
    if cfg.UseChannel:
        prefix_single += f"{o}{channel}{c}{sep}"

    # "[%(id)s]" (respeitando UseBrackets) no fim: permite reconhecer um
    # arquivo já baixado batendo o ID (tirado da URL, sem tocar na rede)
    # contra o nome, mesmo que o .log de gerenciamento do grupo tenha se
    # perdido — ver grouplog.reconcile_item.
    file_named = f"{prefix}{o}{title}{c}{sep}{o}%(id)s{c}.{ext}"
    file_single = f"{prefix_single}{o}{title}{c}{sep}{o}%(id)s{c}.{ext}"

    # Cada download é isolado (sem contexto de playlist): a pasta já veio resolvida
    # na enumeração (nome real do canal/playlist, não a macro do yt-dlp). Sem nome
    # (canal sem título), cai em "videos". Usa a mesma restrição do restrictfilenames
    # pra manter emojis fora da pasta também quando KeepEmojis=OFF.
    if folder_name:
        return f"{root}/{sanitize_folder_name(folder_name, cfg.KeepEmojis)}/{file_named}"
    return f"{root}/{_UNNAMED_FOLDER}/{file_single}"


_UNNAMED_FOLDER = "videos"


def sanitize_folder_name(name: str, keep_emojis: bool = True) -> str:
    from yt_dlp.utils import sanitize_filename

    return sanitize_filename(name, restricted=not keep_emojis) or "Sem_Titulo"


_YOUTUBE_ID_RE = re.compile(r"(?:[?&]v=|/shorts/|youtu\.be/|/embed/)([A-Za-z0-9_-]{11})")
_TIKTOK_ID_RE = re.compile(r"tiktok(?:v)?\.com/.*?/video/(\d+)")


def extract_video_id(url: str) -> str | None:
    """Tira o ID do vídeo direto da URL (regex, sem request nenhuma) — usado pra
    reconhecer arquivos já baixados no disco quando o .log de gerenciamento do
    grupo foi perdido (ver grouplog.reconcile_item). Cobre YouTube e TikTok,
    que é onde esse cenário acontece hoje; outros sites simplesmente não casam
    (None) e caem no fluxo normal (consulta a plataforma pra saber se já baixou).
    """
    m = _YOUTUBE_ID_RE.search(url) or _TIKTOK_ID_RE.search(url)
    return m.group(1) if m else None


def resolve_output_dir(cfg: Config, folder_name: str | None) -> str:
    """Só a PASTA onde os arquivos de um grupo caem — mesma regra usada dentro
    do template completo em build_output_template, isolada aqui pra permitir
    checar o disco (reconciliação local, sem rede) sem montar o template inteiro.
    """
    if not cfg.FileSystem:
        return cfg.RootPath
    return f"{cfg.RootPath}/{sanitize_folder_name(folder_name, cfg.KeepEmojis) if folder_name else _UNNAMED_FOLDER}"
