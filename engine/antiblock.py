"""Anti-bloqueio compartilhado: o pilar do projeto é NÃO ser barrado pelos servidores
em downloads de alto volume. Tudo que serve a mais de um módulo mora aqui:

  - opções de rede do yt-dlp (proxy, cookies, PO Token, impersonate...) — as MESMAS no
    download e na enumeração (antes a enumeração ignorava tudo isso, inclusive o proxy);
  - pausas entre requisições seguidas (spaced), com o ritmo da config (AntiBlock_Sleep);
  - detecção de bloqueio (429, limite de sessão, "confirme que não é um robô") e de
    erro permanente (vídeo privado/removido — repetir só gasta cota);
  - registro do bloqueio (`bloqueado_até`) e teto opcional de downloads por hora, gravados
    em .antiblock_state.json pra valer também depois de fechar e abrir o programa.
"""
from __future__ import annotations

import json
import os
import random
import time
from contextlib import contextmanager

import tools
from config import GEO_CODES, Config
from paths import STATE_DIR
from i18n import t

STATE_FILE = STATE_DIR / "antiblock_state.json"
BLOCK_SECONDS = 3600  # YouTube bloqueia a sessão/conta por até ~1h

# "giving up after": o yt-dlp desiste depois de esgotar as tentativas quando o servidor corta
# a resposta no meio — manifestação do mesmo bloqueio temporário.
_BLOCK_MARKS = (
    "rate-limited", "rate limited", "giving up after", "http error 429", "error 429",
    "too many requests", "not a bot", "ip address is blocked",
)
# Erros que repetir não resolve: só gastam cota.
_PERMANENT_MARKS = (
    "video unavailable", "this video is unavailable", "this video is not available",
    "private video", "video is private", "members-only", "members only", "join this channel",
    "has been removed", "removed by the uploader", "copyright", "has been terminated",
    "not available in your country", "blocked it in your country", "confirm your age",
    "unsupported url", "is not a valid url",
)

# Ficou True quando um bloqueio foi registrado nesta execução: os lotes em andamento
# consultam isso pra parar (ver main). reset_block_hit() zera no início de cada lote.
block_hit = False


def is_blocked(msg: str | None) -> bool:
    """O erro indica bloqueio/limite do servidor? Insistir só piora: o lote deve parar."""
    m = (msg or "").lower()
    return any(mark in m for mark in _BLOCK_MARKS)


def is_permanent(msg: str | None) -> bool:
    """O erro é definitivo (privado, removido, só pra membros, bloqueado no país)?"""
    m = (msg or "").lower()
    return any(mark in m for mark in _PERMANENT_MARKS)


# ── Estado em disco (bloqueio + downloads recentes) ───────────────────────────

def _load_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(state: dict) -> None:
    tmp = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
    try:
        tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(tmp, STATE_FILE)
    except OSError:
        pass  # só serve pra avisar/limitar; nunca derruba o download


def register_block(reason: str, seconds: int = BLOCK_SECONDS) -> None:
    """Anota que o servidor bloqueou: avisa se o usuário tentar retomar antes da hora."""
    global block_hit
    block_hit = True
    state = _load_state()
    state["blocked_until"] = time.time() + seconds
    state["reason"] = " ".join(str(reason).split())[:160]
    _save_state(state)


def reset_block_hit() -> None:
    global block_hit
    block_hit = False


def blocked_remaining() -> float:
    """Segundos que faltam pro bloqueio registrado acabar (0 = livre)."""
    return max(0.0, float(_load_state().get("blocked_until") or 0) - time.time())


def blocked_reason() -> str:
    return str(_load_state().get("reason") or "")


def fmt_minutes(seconds: float) -> str:
    return f"~{max(1, round(seconds / 60))} min"


# ── Ritmo: pausas e teto por hora ─────────────────────────────────────────────

def gap(cfg: Config, scale: float = 1.0) -> float:
    """Pausa aleatória entre requisições seguidas: [Sleep, 2×Sleep] × scale (Sleep = 0: sem pausa)."""
    s = cfg.AntiBlock_Sleep
    return random.uniform(s * scale, 2 * s * scale) if s > 0 else 0.0


_last_done: dict[str, float] = {}


@contextmanager
def spaced(key: str, cfg: Config, scale: float = 1.0):
    """Garante uma pausa aleatória desde o FIM da última operação da mesma `key`
    (a 1ª vez não espera). Use em volta de cada requisição/página de uma sequência."""
    last = _last_done.get(key)
    if last is not None:
        wait = last + gap(cfg, scale) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
    try:
        yield
    finally:
        _last_done[key] = time.monotonic()


def backoff_seconds(cfg: Config, attempt: int) -> float:
    """Pausa antes da tentativa seguinte do MESMO item: dobra a cada falha (1ª: Sleep..2×Sleep), teto 120 s."""
    base = cfg.AntiBlock_Sleep or 3
    return min(120.0, random.uniform(base, 2 * base) * 2 ** (attempt - 1))


def pace(cfg: Config) -> None:
    """Teto opcional de downloads por hora (AntiBlock_MaxPerHour; 0 = sem teto). Conta também
    os downloads de execuções anteriores. Atingido o teto, espera abrir vaga (Ctrl+C interrompe)."""
    cap = int(cfg.AntiBlock_MaxPerHour or 0)
    if cap <= 0:
        return
    state = _load_state()
    now = time.time()
    recent = sorted(ts for ts in state.get("recent", []) if now - ts < 3600)
    if len(recent) >= cap:
        wait = recent[len(recent) - cap] + 3600 - now
        print("\n  " + t("Teto de {n} download(s)/hora atingido — aguardando {tempo} (Ctrl+C interrompe)...",
                         n=cap, tempo=fmt_minutes(wait)), flush=True)
        time.sleep(max(0.0, wait))
        now = time.time()
        recent = [ts for ts in recent if now - ts < 3600]
    recent.append(now)
    state["recent"] = recent
    _save_state(state)


# ── Opções de rede do yt-dlp (download E enumeração) ──────────────────────────

def _impersonate_opts(cfg: Config, is_tiktok: bool) -> dict:
    # TikTok exige impersonation de browser (senão cai em "Unable to extract universal data
    # for rehydration"): garantido independente da config do usuário, desde que o yt-dlp consiga usar o curl_cffi.
    if not (tools.has_impersonate() and (cfg.AntiBlock_Impersonate != "None" or is_tiktok)):
        return {}
    target = cfg.AntiBlock_Impersonate if cfg.AntiBlock_Impersonate != "None" else "Chrome"
    try:
        from yt_dlp.networking.impersonate import ImpersonateTarget
        return {"impersonate": ImpersonateTarget.from_str(target.lower())}
    except (ImportError, ValueError):
        return {}  # alvo inválido: segue sem impersonate em vez de quebrar


def _pacing_opts(cfg: Config, downloading: bool) -> dict:
    """Pausas do yt-dlp: entre downloads (só ao baixar) e entre requisições de extração."""
    if not cfg.AntiBlock_Sleep:
        return {}
    opts: dict = {}
    if downloading:
        opts["sleep_interval"] = cfg.AntiBlock_Sleep
        opts["max_sleep_interval"] = cfg.AntiBlock_Sleep * 2
        opts["sleep_interval_subtitles"] = cfg.AntiBlock_Sleep  # legendas também são requisições
    # Pausa entre requisições de extração (mesmo valor do preset "-t sleep" do yt-dlp)
    # — reduz o consumo da cota de requisições do YouTube.
    opts["sleep_interval_requests"] = 0.75
    return opts


def _extractor_args(cfg: Config, is_tiktok: bool) -> dict:
    """Argumentos por extractor: API do TikTok, cliente do YouTube e provedor de PO Token."""
    extractor_args: dict = {}
    if is_tiktok:
        # Hostname alternativo da API do TikTok — evita o bloqueio de bot que causa o erro
        # "rehydration" (workaround documentado na comunidade).
        extractor_args.setdefault("tiktok", {}).setdefault("api_hostname", ["api16-normal-c-useast1a.tiktokv.com"])
    if cfg.AntiBlock_PlayerClient != "Auto":
        extractor_args.setdefault("youtube", {})["player_client"] = [cfg.AntiBlock_PlayerClient]
    if cfg.AntiBlock_UsePOT and tools.has_bgutil_pot():
        # Modo script do bgutil-pot (binário Rust standalone): chama o binário 1x por vídeo,
        # sem servidor/Docker/Node.js. A chave do provider "script" faz o plugin rebaixar o
        # aviso do provider http (127.0.0.1:4416) pra debug (comportamento documentado do plugin).
        extractor_args.setdefault("youtubepot-bgutilcli", {})["cli_path"] = [str(tools.BGUTIL_POT_EXE)]
        extractor_args.setdefault("youtubepot-bgutilscript", {})["script_path"] = [str(tools.BGUTIL_POT_EXE)]
    return extractor_args


def network_opts(cfg: Config, url: str = "", downloading: bool = True) -> dict:
    """Opções anti-bloqueio do yt-dlp. `downloading=False` (enumeração): sem a pausa entre
    downloads, só a pausa entre requisições."""
    is_tiktok = "tiktok.com" in url.lower()
    opts: dict = _impersonate_opts(cfg, is_tiktok)

    geo = GEO_CODES.get(cfg.AntiBlock_GeoBypass)
    if geo:  # "OFF" (ou valor antigo/desconhecido no json) = sem geo bypass
        opts["geo_bypass_country"] = geo
    opts.update(_pacing_opts(cfg, downloading))
    if cfg.AntiBlock_Proxy:
        opts["proxy"] = cfg.AntiBlock_Proxy

    if cfg.AntiBlock_UseDeno and tools.has_deno():
        # js_runtimes é a opção real (nível raiz): dict {runtime: {config}}, não lista de strings.
        opts["js_runtimes"] = {"deno": {"path": str(tools.DENO_EXE) if tools.DENO_EXE.exists() else None}}
        # O script EJS (challenge solver) vem no pacote yt-dlp-ejs (requirements: yt-dlp[default]);
        # isto é só o plano B (baixa do GitHub) se o pacote faltar ou estiver defasado.
        opts["remote_components"] = ["ejs:github"]

    if cfg.AntiBlock_UseCookies and tools.has_firefox_cookies():
        # sem Firefox instalado/logado nos DOIS sites: segue sem cookies (anônimo) — já avisado na tela.
        opts["cookiesfrombrowser"] = ("firefox",)

    extractor_args = _extractor_args(cfg, is_tiktok)
    if extractor_args:
        opts["extractor_args"] = extractor_args
    return opts
