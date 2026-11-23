"""Enumeração de itens individuais de canal/playlist — sem baixar nada.

O TurBoy2 nunca entrega uma URL de canal/playlist inteira pro yt-dlp baixar
de uma vez (lotes grandes falham no meio com frequência). Em vez disso,
enumera cada vídeo individualmente aqui e baixa um a um em ytdlp_runner.
"""
from __future__ import annotations

from i18n import t

import time
from urllib.parse import urlsplit

import yt_dlp

from engine import antiblock

# Quantas tentativas EXTRAS fazer quando a listagem do TikTok vier incompleta
# (ver _enumerate_media_core / enumerate_media mais abaixo) e quanto esperar
# entre elas.
_TIKTOK_LISTING_RETRIES = 2
_TIKTOK_LISTING_RETRY_DELAY = 4

# Nomes de ABA de canal do YouTube (a URL termina exatamente nisso, sem mais
# nada depois) — usado pra distinguir "isto é uma aba" de "isto é um vídeo".
# Checar pela FORMA da URL é mais confiável que confiar no ie_key devolvido
# pelo yt-dlp: no modo flat, entradas aninhadas (aba dentro do link raiz do
# canal) às vezes vêm sem ie_key preenchido do jeito esperado.
_CHANNEL_TAB_NAMES = {
    "videos", "streams", "shorts", "playlists", "community", "releases", "podcasts",
}


def _is_channel_tab_url(u: str) -> bool:
    """True só quando a URL é a ABA inteira (".../@canal/videos"), nunca um
    vídeo específico (".../watch?v=X", ".../shorts/X" com ID depois)."""
    last_segment = urlsplit(u).path.rstrip("/").rsplit("/", 1)[-1]
    return last_segment in _CHANNEL_TAB_NAMES


def _start_ts(start: str) -> float:
    """YYYYMMDD (data inicial) -> epoch UTC do início desse dia."""
    from datetime import datetime, timezone
    return datetime.strptime(start, "%Y%m%d").replace(tzinfo=timezone.utc).timestamp()


def _make_date_match_filter(start_ts: float):
    """match_filter do yt-dlp. A listagem rápida só traz 'timestamp' (aproximado,
    nunca MAIS ANTIGO que a data real), então 'timestamp < início' => o vídeo é
    com certeza anterior ao período (é rejeitado e some de info['entries']). Sem timestamp: deixa passar."""
    def _filter(info, **_):
        ts = info.get("timestamp")
        if ts is not None and ts < start_ts:
            return t("fora do período (anterior ao início)")
        return None
    return _filter


def _ts_uncertainty_days(ts: float) -> int:
    """Margem máxima de erro do timestamp aproximado ('há N dias/semanas/meses/anos')."""
    age_days = (time.time() - ts) / 86400
    if age_days < 7:
        return 1
    if age_days < 30:
        return 7
    if age_days < 365:
        return 31
    return 366


def _exact_upload_ts(url: str, cfg) -> float | None:
    """Data exata de upload (epoch UTC) de 1 vídeo; None se não conseguir."""
    from datetime import datetime, timezone
    try:
        opts = {
            "quiet": True, "no_warnings": True, "skip_download": True,
            "ignoreerrors": True, "noplaylist": True, "logger": _ErrorCollector(),
            **antiblock.network_opts(cfg, url, downloading=False),
        }
        # 1 extração completa por vídeo de borda: com pausa entre elas (cota do servidor)
        with antiblock.spaced("enum-exact", cfg, 0.3), yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False, process=False)
        d = (info or {}).get("upload_date")
        if d:
            return datetime.strptime(d, "%Y%m%d").replace(tzinfo=timezone.utc).timestamp()
        ts = (info or {}).get("timestamp")
        return float(ts) if ts is not None else None
    except Exception:  # noqa: BLE001 — yt-dlp/extractor de terceiro: sem data = None
        return None


def _refine_by_date(items: list[dict], date_from: str, cfg) -> list[dict]:
    """Aplica a data inicial de verdade: descarta o que está com certeza antes dela e
    consulta a data exata só dos itens de borda (onde o timestamp aproximado é ambíguo)."""
    start_ts = _start_ts(date_from)
    kept = []
    for it in items:
        ts = it.pop("ts", None)
        if ts is None:
            kept.append(it)
            continue
        if ts < start_ts:
            continue  # com certeza anterior
        lo = ts - _ts_uncertainty_days(ts) * 86400  # data real está em [lo, ts]
        if lo < start_ts:  # borda ambígua -> data exata
            exact = _exact_upload_ts(it["url"], cfg)
            if exact is not None and exact < start_ts:
                continue
        kept.append(it)
    return kept


class _ErrorCollector:
    """Logger mudo pro yt-dlp (quiet=True já suprime stdout normal), mas guarda
    as mensagens de erro reais — com ignoreerrors=True elas não viram exceção
    e seriam perdidas, deixando só um 'info is None' genérico sem motivo.
    """

    def __init__(self, on_detail=None) -> None:
        self.errors: list[str] = []
        self._on_detail = on_detail  # recebe a última mensagem do yt-dlp (progresso na tela)

    def debug(self, msg: str) -> None:
        if self._on_detail:
            self._on_detail(msg)

    def info(self, msg: str) -> None:
        if self._on_detail:
            self._on_detail(msg)

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        self.errors.append(msg)


_TIKTOK_SECUID_MSG = (
    "TikTok não deixou extrair o ID interno desse perfil (secUid). "
    "Causas comuns: perfil privado sem a sessão logada seguir a conta, "
    "embed desativado pelo dono, ou o Firefox estava aberto durante o "
    "download (feche o Firefox e tente de novo — o cookie fica travado "
    "com ele aberto). Alternativa: pegue um link de vídeo desse perfil "
    "e use 'tiktokuser:CHANNEL_ID' (o ID aparece na URL do vídeo)."
)


def _friendly_enumerate_error(raw_errors: list[str]) -> str:
    joined = " | ".join(raw_errors)
    if "secondary user id" in joined.lower():
        return t(_TIKTOK_SECUID_MSG)
    return joined or t("yt-dlp não retornou informações para esse link")


def _flat_entry_url(e: dict) -> str | None:
    """URL baixável de uma entrada da listagem rápida (None = entrada inutilizável)."""
    entry_url = e.get("url") or e.get("webpage_url")
    ie_key = (e.get("ie_key") or "").lower()
    if not entry_url and e.get("id") and ie_key == "youtube":
        entry_url = f"https://www.youtube.com/watch?v={e['id']}"
    if not entry_url:
        return None
    # extract_flat às vezes devolve só o ID (não uma URL completa)
    if not entry_url.startswith("http"):
        if ie_key != "youtube":
            return None
        entry_url = f"https://www.youtube.com/watch?v={entry_url}"
    return entry_url


def _dedupe_items(items: list[dict]) -> list[dict]:
    """Um vídeo pode aparecer em mais de uma aba (ex.: live encerrada listada em "Lives" e
    também em "Vídeos") — sem isso viraria item duplicado."""
    seen: set[str] = set()
    deduped = []
    for item in items:
        key = item.get("id") or item["url"]
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _flat_opts(url: str, cfg, date_filter: str | None, collector: _ErrorCollector) -> dict:
    opts = {
        "extract_flat": "in_playlist",
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
        "logger": collector,
        # proxy, cookies, PO Token, impersonate, geo e pausa entre requisições: as MESMAS do download
        **antiblock.network_opts(cfg, url, downloading=False),
    }
    if date_filter:
        # Ver _make_date_match_filter / _refine_by_date: o 'daterange' do yt-dlp não
        # funciona na listagem rápida (ela não traz upload_date, só timestamp).
        start_ts = _start_ts(date_filter)
        opts["match_filter"] = _make_date_match_filter(start_ts)
        # Sem break_on_reject: no modo API ele levanta exceção e descarta a lista inteira.
        # A listagem rápida é leve (só páginas), então varrer o canal todo é aceitável.
        opts.setdefault("extractor_args", {}).setdefault("youtubetab", {})["approximate_date"] = [""]
    return opts


def _fetch_flat_info(url: str, cfg, opts: dict, collector: _ErrorCollector) -> tuple[dict | None, dict | None]:
    """Uma extração rápida. Devolve (info, None) ou (None, {"error": mensagem})."""
    try:
        # pausa entre listagens seguidas (abas do canal, canais em sequência)
        with antiblock.spaced("enum-req", cfg, 0.3), yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as exc:
        return None, {"error": _friendly_enumerate_error([str(exc)] + collector.errors)}
    except Exception as exc:  # noqa: BLE001 — extractor de terceiro: devolve o erro em vez de derrubar
        return None, {"error": t("Erro inesperado ao enumerar: {erro}", erro=exc)}
    if info is None:
        return None, {"error": _friendly_enumerate_error(collector.errors)}
    return info, None


def _collect_entries(entries, cfg, date_filter: str | None, visited: set[str], on_detail) -> list[dict]:
    result: list[dict] = []
    for e in entries:
        if not e:
            continue
        entry_url = _flat_entry_url(e)
        if not entry_url:
            continue

        if _is_channel_tab_url(entry_url):
            # Link raiz do canal (sem /videos): o YouTube devolve as ABAS
            # (Vídeos/Shorts/Lives) como entradas, não os vídeos em si — cada
            # uma é uma sub-listagem própria. Entra em cada aba de verdade
            # (mais 1 request leve por aba, ainda sem gastar cota de vídeo)
            # em vez de tratar a aba inteira como se fosse 1 item baixável.
            # _visited evita reprocessar a mesma aba 2x / loop entre abas.
            sub_items, _ = _enumerate_media_core(entry_url, cfg, date_filter=date_filter, _visited=visited,
                                                 on_detail=on_detail)
            result.extend(sub_items)
            continue

        result.append({"url": entry_url, "title": e.get("title"), "id": e.get("id"),
                       "ts": e.get("timestamp")})
    return result


def _finish_root(result: list[dict], cfg, date_filter: str | None) -> list[dict]:
    """Só na chamada raiz: tira duplicados e aplica o filtro de data (ou descarta o "ts")."""
    result = _dedupe_items(result)
    if date_filter:
        return _refine_by_date(result, date_filter, cfg)
    for it in result:
        it.pop("ts", None)
    return result


def _enumerate_media_core(
    url: str, cfg, date_filter: str | None = None, _visited: set[str] | None = None, on_detail=None
) -> tuple[list[dict], dict]:
    """Faz a enumeração em si (1 passada, com expansão recursiva de abas de
    canal — ver _is_channel_tab_url). Usada por enumerate_media (que adiciona
    o retry de listagem incompleta do TikTok por cima, só na chamada raiz).

    entradas: [{"url": ..., "title": ..., "id": ...}, ...]  ("id" pode vir None
    fora do YouTube — sem custo extra, já vem do mesmo request de enumeração)
    meta: {"channel": nome_do_canal, "playlist_title": nome_da_playlist}
    Nunca levanta exceção — em caso de falha na extração, retorna ([], {"error": msg}).
    """
    is_root_call = _visited is None
    if _visited is None:
        _visited = set()
    if url in _visited:
        return [], {}  # já enumerado nesta chamada — evita loop entre abas
    _visited.add(url)

    collector = _ErrorCollector(on_detail)
    info, error = _fetch_flat_info(url, cfg, _flat_opts(url, cfg, date_filter, collector), collector)
    if error:
        return [], error

    meta = {
        "channel": info.get("channel") or info.get("uploader") or info.get("title"),
        "playlist_title": info.get("title"),
    }

    entries = info.get("entries")
    if entries is None:
        # Não tem a chave "entries" nem vazia -> não era playlist/aba/canal de
        # fato, resolveu direto pra 1 vídeo (ex: link resolveu direto pro vídeo).
        # OBS: isso é diferente de entries=[] (aba existe mas está vazia, ex.:
        # canal sem Shorts) — esse caso cai direto na coleta abaixo e retorna [].
        single_url = info.get("webpage_url") or info.get("url") or url
        return [{"url": single_url, "title": info.get("title"), "id": info.get("id")}], meta

    result = _collect_entries(entries, cfg, date_filter, _visited, on_detail)
    if is_root_call:
        result = _finish_root(result, cfg, date_filter)
    return result, meta


def enumerate_media(url: str, cfg, date_filter: str | None = None, on_detail=None) -> tuple[list[dict], dict]:
    """Ponto de entrada público — mesmo retorno de _enumerate_media_core,
    com 1 reforço extra pro TikTok: a listagem de um perfil às vezes volta
    incompleta na 1ª tentativa (ex.: canal com 2000 vídeos só acha 700) e só
    fica completa na 2ª/3ª — então, só na chamada raiz e só pra TikTok,
    insiste mais algumas vezes enquanto o número de itens encontrados ainda
    estiver crescendo (e fica com o maior resultado obtido)."""
    # pausa entre enumerações seguidas (ex.: vários canais na fila, "buscar novos" nos logs)
    with antiblock.spaced("enum", cfg):
        items, meta = _enumerate_media_core(url, cfg, date_filter, on_detail=on_detail)

    if "tiktok.com" in url.lower() and not meta.get("error"):
        for _ in range(_TIKTOK_LISTING_RETRIES):
            if on_detail:
                on_detail(f"listagem do TikTok pode estar incompleta ({len(items)} itens) — conferindo de novo")
            time.sleep(_TIKTOK_LISTING_RETRY_DELAY)
            retry_items, retry_meta = _enumerate_media_core(url, cfg, date_filter, on_detail=on_detail)
            if len(retry_items) <= len(items):
                break  # não cresceu mais -> estabilizou, não insiste à toa
            items, meta = retry_items, retry_meta

    return items, meta
