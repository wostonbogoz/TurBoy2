"""TurBoy2 — entrypoint e orquestração.

O TurBoy2 nunca entrega um lote (canal/playlist inteiro, site inteiro) direto
pro yt-dlp/wget de uma vez — isso costuma falhar no meio. Em vez disso, cada
link é primeiro ENUMERADO (lista de vídeos individuais / lista de páginas) e
só então baixado item a item, com verificação e retry por item.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import i18n
from config import load_config, save_config
from i18n import t
from paths import STATE_DIR

i18n.set_language(load_config().Language)  # antes do bootstrap, que já imprime mensagens

import bootstrap

bootstrap.ensure()  # Linux: venv + dependências, antes dos imports externos
bootstrap.ensure_shortcut()  # comando `turboy2` em qualquer pasta (automático)

import grouplog
import tools
import textfmt
import ui
from engine import antiblock, dashboard, naming
from engine.classify import classify_link
from engine.site_cloner import download_site
from engine import progress
from engine.verify import calculate_checksum, ffprobe_json, fmt_size, verify_checksum
from engine.ytdlp_runner import download_one
import contextlib


def _shutdown_computer() -> None:
    """Desliga o PC: `shutdown` (root/polkit), depois `systemctl poweroff`, depois sudo sem senha."""
    for cmd in (["shutdown", "-h", "now"], ["systemctl", "poweroff"], ["sudo", "-n", "shutdown", "-h", "now"]):
        try:
            if subprocess.run(cmd, capture_output=True).returncode == 0:
                return
        except OSError:
            continue
    print(f"  {t('Não consegui desligar o computador (sem permissão) — desligue manualmente.')}")


def _probe_container(specs: dict, filepath: str, fmt: dict) -> None:
    """Formato/container, bitrate total e duração (do `format` do ffprobe)."""
    specs["arquivo_formato"] = Path(filepath).suffix.lstrip(".")
    specs["arquivo_container"] = fmt.get("format_name", "")
    total_br = int(fmt.get("bit_rate") or 0)
    if total_br:
        specs["arquivo_bitrate_total"] = f"{total_br // 1000} kbps"

    dur = float(fmt.get("duration") or 0)
    if dur > 0:
        h, rem = divmod(int(dur), 3600)
        m, s = divmod(rem, 60)
        specs["duracao_segundos"] = round(dur, 2)
        specs["duracao"] = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _probe_video(specs: dict, streams: list) -> None:
    """Codec, resolução, fps e bitrate do 1º stream de vídeo."""
    for st in streams:
        if st.get("codec_type") != "video":
            continue
        specs["video_codec"] = st.get("codec_name", "")
        w, h = st.get("width"), st.get("height")
        if w and h:
            specs["video_resolucao"] = f"{w}x{h}"
        rfr = st.get("r_frame_rate", "")
        if rfr and "/" in rfr:
            num, den = rfr.split("/")
            specs["video_fps"] = round(int(num) / int(den), 2) if int(den) else 0
        vbr = int(st.get("bit_rate") or 0)
        if vbr:
            specs["video_bitrate"] = f"{vbr // 1000} kbps"
        return


def _probe_audio(specs: dict, streams: list) -> None:
    """Codec, taxa, canais, layout e bitrate do 1º stream de áudio."""
    for st in streams:
        if st.get("codec_type") != "audio":
            continue
        specs["audio_codec"] = st.get("codec_name", "")
        specs["audio_hz"] = st.get("sample_rate", "")
        specs["audio_canais"] = st.get("channels", "")
        specs["audio_layout"] = st.get("channel_layout", "")
        abr = int(st.get("bit_rate") or 0)
        if abr:
            specs["audio_bitrate"] = f"{abr // 1000} kbps"
        return


def _build_specs(cfg, filepath: str | None = None, date_filter=None) -> dict:
    """Snapshot completo: configurações usadas + todos os detalhes do arquivo resultante."""
    specs: dict = {
        # ── Configurações usadas no download ──────────────────────────────
        "config_modo":       cfg.DownloadMode,
        "config_resolucao":  cfg.MaxResolution,
        "config_fps":        cfg.MaxFPS,
        "config_mp3_hz":     cfg.MP3_Hz,
        "config_mp3_br":     cfg.MP3_Bitrate,
        "config_mp3_norm":   cfg.MP3_Normalize,
    }

    # ── Filtro de data ────────────────────────────────────────────────────
    if date_filter:  # data inicial (YYYYMMDD)
        specs["config_data_inicio"]  = date_filter
        specs["config_data_periodo"] = f"a partir de {date_filter[6:8]}/{date_filter[4:6]}/{date_filter[:4]}"

    if not filepath:
        return specs

    specs["arquivo_path"] = filepath

    try:
        specs["arquivo_tamanho_bytes"] = Path(filepath).stat().st_size
        specs["arquivo_tamanho"] = fmt_size(specs["arquivo_tamanho_bytes"])
    except OSError:
        pass

    # Checksum SHA-256 para verificação de integridade futura
    chk = calculate_checksum(filepath)
    if chk:
        specs["checksum_sha256"] = chk

    data = ffprobe_json(
        filepath,
        "format=duration,bit_rate,format_name:"
        "stream=codec_type,codec_name,width,height,r_frame_rate,bit_rate,"
        "sample_rate,channels,channel_layout",
        timeout=30,
    )
    if data is None:
        return specs  # sem ffprobe/metadados legíveis: segue só com o que já foi coletado

    try:
        fmt = data.get("format", {})
        streams = data.get("streams", [])
        _probe_container(specs, filepath, fmt)
        _probe_video(specs, streams)
        _probe_audio(specs, streams)
    except (ValueError, TypeError, ArithmeticError):
        pass  # metadados ilegíveis: segue só com o que já foi coletado

    return specs


def _cfg_from_specs(cfg, specs: dict):
    """Cria uma cópia do cfg aplicando as specs originais do log para re-download."""
    from dataclasses import replace
    mapping = {
        "config_modo":      "DownloadMode",
        "config_resolucao": "MaxResolution",
        "config_fps":       "MaxFPS",
        "config_mp3_hz":    "MP3_Hz",
        "config_mp3_br":    "MP3_Bitrate",
        "config_mp3_norm":  "MP3_Normalize",
    }
    if specs.get("incompleto"):  # ficou incompleto pelo teto de fps/resolução: tenta de novo com a config ATUAL
        mapping = {k: v for k, v in mapping.items() if k not in ("config_fps", "config_resolucao")}
    overrides = {dst: specs[src] for src, dst in mapping.items() if src in specs}
    return replace(cfg, **overrides) if overrides else cfg


def _stop_on_block(msg: str | None, remaining: int | None = None) -> bool:
    """O erro é bloqueio/limite do servidor (429, cota, anti-bot)? Então registra o bloqueio
    (avisa se tentar retomar cedo) e devolve True: o chamador PARA o lote — insistir só piora."""
    if not antiblock.is_blocked(msg):
        return False
    antiblock.register_block(msg or "")
    print(f"\n  {textfmt.STOP} {ui.C_OFF}{t('O servidor limitou/bloqueou as requisições (cota excedida, 429 ou verificação anti-bot).')}{ui.RESET}")
    if remaining is not None:
        print(f"     {ui.C_INFO}{t("Lote interrompido — {n} item(ns) restante(s) ficaram 'pendente' no log.", n=remaining)}{ui.RESET}")
    print(f"     {ui.C_DIM}{t('Aguarde {tempo} (dica: Gerenciamento > Reset Wifi/IP) e use '
                          '\'Retomar links com erro dos logs\' (Enter sem link).', tempo=antiblock.fmt_minutes(antiblock.BLOCK_SECONDS))}{ui.RESET}")
    return True


def _proceed_despite_block() -> bool:
    """Há bloqueio recente registrado? Avisa e pergunta (padrão: não) antes de bater no servidor de novo."""
    left = antiblock.blocked_remaining()
    if left <= 0:
        return True
    print(f"\n  {ui.C_WARN}{textfmt.WARN} " + t("Bloqueio recente ({motivo}) — faltam {tempo} pra liberar. Tentar agora pode estender o bloqueio.",
          motivo=antiblock.blocked_reason() or t("limite do servidor"), tempo=antiblock.fmt_minutes(left)) + ui.RESET)
    return ui.read_menu_key(f"  {ui.C_WARN}{t('Continuar mesmo assim? [N]/S')}: {ui.RESET}") in ui.YES_KEYS


_sleep_warned = False


def _warn_no_sleep(cfg) -> None:
    """AntiBlock_Sleep = 0 desliga as pausas: avisa (1x por execução) — é a maior causa de bloqueio."""
    global _sleep_warned
    if cfg.AntiBlock_Sleep == 0 and not _sleep_warned:
        _sleep_warned = True
        print(f"\n  {ui.C_OFF}{textfmt.WARN} {t('Sleep = 0: SEM pausa entre downloads/páginas — risco alto de bloqueio. Ajuste em Configurações > Anti-Bloqueio.')}{ui.RESET}")


def _purge_failed(cfg, folder_name, url) -> None:
    """Falhou: apaga na hora qualquer resquício (qualquer extensão) com o ID do vídeo."""
    try:
        removed = grouplog.purge_by_url(cfg, folder_name, url)
    except Exception as exc:  # noqa: BLE001 — limpeza é best-effort, não derruba o lote
        print("        (" + t("aviso: falha ao limpar resquícios: {erro}", erro=exc) + ")")
        return
    if removed:
        print("        " + t("limpou {n} resquício(s) (ID: {id})", n=len(removed), id=naming.extract_video_id(url)))


def _log_result(cfg, group_name, url, success, msg, title, filepath, date_filter, partial=False) -> None:
    """Registra o resultado de 1 item no log do grupo (specs do arquivo incluídas): ok, falhou ou
    incompleto (só existe acima do teto de fps — o re-download usa a config ATUAL, ver _cfg_from_specs).
    Falha de log nunca derruba o lote."""
    try:
        specs = _build_specs(cfg, filepath if success else None, date_filter=date_filter)
        if partial:
            specs["incompleto"] = True
        grouplog.update_item(cfg, group_name, url, "incompleto" if partial else "ok" if success else "falhou",
                             title, msg, specs)
    except Exception as exc:  # noqa: BLE001 — falha de log não derruba o lote
        print("  (" + t("aviso: falha ao registrar log desse item: {erro}", erro=exc) + ")")


def _log_page(cfg, group_name, page, success, msg) -> None:
    """Registra no log o resultado de 1 página de site. Falha de log nunca derruba o lote."""
    try:
        grouplog.update_item(cfg, group_name, page, "ok" if success else "falhou", None, msg)
    except Exception as exc:  # noqa: BLE001 — falha de log não derruba o lote
        print("  (" + t("aviso: falha ao registrar log dessa página: {erro}", erro=exc) + ")")


class _DiskCheck:
    """Mostra a conferência de um arquivo já no disco com o mesmo bloco de barras do download
    (integridade, checagem, checksum), na posição real do item. Usado por
    grouplog.reconcile_item / recover_item_from_disk."""

    STEPS = [("integridade", None), ("checagem", "decode"), ("checksum", "checksum")]

    def __init__(self, group, index: int, label: str) -> None:
        self.group, self.index, self.label = group, index, label
        self.view = None

    def start(self, n: int, total: int, name: str) -> None:
        self.view = self.group.item(self.index, self.label, self.STEPS)

    def result(self, ok: bool) -> None:
        view, self.view = self.view, None
        if view is None:
            return
        if ok:
            view.finish(True, t("recuperado do disco (arquivo íntegro)"))
        else:
            view.discard()  # sem aviso: o item segue direto pro download, na mesma posição


def _skip_done(cfg, group, i: int, label: str, url: str, path: Path, mp4_junk: list[Path]) -> bool:
    """Item 'ok' no log: pulado sem consultar a plataforma, mas (sem rede) embute a capa que faltar e
    apaga .mp4 residual do mesmo ID (modo Video). False se o arquivo ficou inválido ao embutir a capa
    — aí o item segue o fluxo normal (conferência no disco / rebaixar)."""
    if grouplog.lacks_cover(cfg, path, cfg.DownloadMode):
        view = group.item(i, label, ())
        if not grouplog.ensure_cover(cfg, path, cfg.DownloadMode, url):
            view.discard()
            return False
        view.finish(True, t("já baixado (capa embutida)"))
    else:
        group.skip(i, label, t("já baixado"))
    for name in grouplog.drop_mp4_leftovers(mp4_junk, naming.extract_video_id(url), path):
        print("  (" + t("lixo removido: {nome}", nome=name) + ")")
    return True


def process_media_link(url: str, classification, cfg, date_filter=None, single_urls=None) -> tuple[int, int, int]:
    from engine.enumerate import enumerate_media

    if single_urls or classification.url_type == "single":
        items = [{"url": u, "title": None} for u in (single_urls or [url])]
        folder_name = "Individuais"
        group_name  = "Individuais"
    else:
        print()
        with dashboard.status(t("enumerando itens ({extrator})", extrator=classification.extractor), always=True) as st:
            items, meta = enumerate_media(url, cfg, date_filter=date_filter, on_detail=st.detail)
        if meta.get("error"):
            print("  " + t("FALHOU ao enumerar {url}: {erro}", url=url, erro=meta["error"]))
            _stop_on_block(meta["error"])
            return 0, 1, 0
        folder_name = (
            meta.get("playlist_title") if classification.url_type == "playlist" else meta.get("channel")
        )
        group_name = folder_name or ""

    if not items:
        print("  " + t("Nenhum item encontrado em {url}", url=url))
        return 0, 0, 0

    done = grouplog.done_paths(cfg, group_name)
    grouplog.init_group(cfg, group_name, url, classification.url_type, len(items), items, date_from=date_filter)

    # Reconciliação local (sem rede): dentro do laço 1..N, item por item, casa o que já existe no
    # disco (pelo ID do vídeo) contra o que não está 'ok' no log — cobre .log apagado/perdido.
    # Listagem da pasta feita uma vez só; a ordem de exibição é sempre a cronológica.
    disk_files = grouplog.group_files(cfg, folder_name)
    mp4_junk = [p for p in disk_files if p.suffix.lower() == ".mp4"] if cfg.DownloadMode == "Video" else []

    group = dashboard.Group(group_name, len(items))
    planned = progress.planned_steps(cfg)
    for i, item in enumerate(items, 1):
        label = item.get("title") or item["url"]
        if item["url"] in done and _skip_done(cfg, group, i, label, item["url"], done[item["url"]], mp4_junk):
            continue
        if disk_files and grouplog.reconcile_item(
            cfg, group_name, folder_name, item, disk_files, reporter=_DiskCheck(group, i, label),
        ):
            continue
        antiblock.pace(cfg)  # teto opcional de downloads por hora
        view = group.item(i, label, planned)
        try:
            success, msg, filepath, partial = download_one(
                item["url"], cfg, folder_name=folder_name, index=i, total=len(items),
                date_filter=date_filter,
            )
        except Exception as exc:  # noqa: BLE001 — falha inesperada em 1 item não derruba o lote
            success, msg, filepath, partial = False, t("Erro inesperado: {erro}", erro=exc), None, False
        if not success and not partial:
            _purge_failed(cfg, folder_name, item["url"])
        # título: usa o da enumeração; se None (download individual),
        # deriva do nome do arquivo baixado (stem sem extensão)
        shown = view.label if view.label != item["url"] else None  # título real achado na extração
        title = item.get("title") or shown or (Path(filepath).stem if filepath else None)
        view.finish(success, "" if success else msg, title, partial=partial)
        _log_result(cfg, group_name, item["url"], success, msg, title, filepath, date_filter, partial)
        if success and filepath:  # rebaixado como .mkv: o .mp4 antigo do mesmo ID é lixo
            for name in grouplog.drop_mp4_leftovers(mp4_junk, naming.extract_video_id(item["url"]), Path(filepath)):
                print("  (" + t("lixo removido: {nome}", nome=name) + ")")
        if not success and not partial and _stop_on_block(msg, len(items) - i):
            break
    return group.summary()


def process_site_link(url: str, cfg) -> tuple[int, int, int]:
    from urllib.parse import urlparse

    from engine.site_enumerator import backup_domain, enumerate_site_pages

    domain = urlparse(url).netloc or "site"

    if cfg.SiteRecursive:
        print(f"\n  {textfmt.SITE} {ui.C_DIM}{t("enumerando páginas do site")} {ui.C_INFO}{domain}{ui.C_DIM}...{ui.RESET}")
        pages = enumerate_site_pages(url, cfg.SiteMaxDepth, cfg.SiteMaxPages, cfg)
    else:
        pages = [url]

    # páginas registradas como 'pendente': se o lote parar por bloqueio, a retomada acha o resto
    grouplog.init_group(cfg, domain, url, "site", len(pages), [{"url": p, "title": None} for p in pages])
    if antiblock.block_hit:  # o site respondeu 429 já na enumeração
        print(f"\n  {textfmt.STOP} {ui.C_OFF}{t("{dominio} limitou as requisições durante a enumeração — nenhuma página baixada.", dominio=domain)}{ui.RESET}")
        print(f"     {ui.C_DIM}{t("Aguarde {tempo} e use 'Retomar links com erro dos logs' (Enter sem link).", tempo=antiblock.fmt_minutes(antiblock.BLOCK_SECONDS))}{ui.RESET}")
        return 0, 1, 0

    group = dashboard.Group(domain, len(pages))
    planned = progress.planned_steps(cfg, site=True)
    for i, page in enumerate(pages, 1):
        view = group.item(i, page, planned)
        try:
            success, msg = download_site(page, cfg)
        except Exception as exc:  # noqa: BLE001 — falha inesperada em 1 página não derruba o lote
            success, msg = False, t("Erro inesperado: {erro}", erro=exc)
        view.finish(success, "" if success else msg)
        _log_page(cfg, domain, page, success, msg)
        if not success and _stop_on_block(msg, len(pages) - i):
            break

    if cfg.SiteBackup and group.ok > 0:
        backed_up, info = backup_domain(url, cfg)
        color = ui.C_OK if backed_up else ui.C_OFF
        print(f"\n  {textfmt.BACKUP} {ui.C_DIM}backup: {color}{'OK' if backed_up else t('falhou')}{ui.RESET} {ui.C_DIM}-> {ui.C_INFO}{info}{ui.RESET}")

    return group.summary()


def _build_plan(links, cfg) -> tuple[list, list[str]]:
    """Cada canal/playlist/site é um grupo; os vídeos individuais viram UM grupo "Individuais"
    (na posição do primeiro deles). Devolve (plano, lista_dos_individuais)."""
    plan: list = []
    singles: list[str] = []
    for item in links:
        # Aceita tanto (url, date_filter) quanto url simples (lote de arquivo)
        url, date_filter = item if isinstance(item, tuple) else (item, None)
        url = naming.strip_youtube_time(url)  # &t=66s e afins: baixa sempre o vídeo completo
        classification = classify_link(url)
        is_site = classification.kind == "site" or cfg.DownloadMode == "Site"
        if not is_site and classification.url_type == "single":
            if not singles:
                plan.append(singles)
            singles.append(url)
            continue
        plan.append((url, date_filter, not isinstance(item, tuple), classification, is_site))
    return plan, singles


def _run_plan_entry(entry, singles: list[str], cfg) -> tuple[int, int, int]:
    """Processa um item do plano. Devolve (ok, falhas, incompletos)."""
    if entry is singles:
        return process_media_link(singles[0], classify_link(singles[0]), cfg, single_urls=singles)
    url, date_filter, is_plain, classification, is_site = entry
    # Para lote de arquivo (.txt): pergunta data aqui se for playlist/canal
    if date_filter is None and is_plain and classification.url_type != "single":
        date_filter = ui.prompt_date_filter()
    if is_site:
        return process_site_link(url, cfg)
    return process_media_link(url, classification, cfg, date_filter=date_filter)


def _print_grand_total(ok: int, partial: int, fail: int) -> None:
    print(f"\n{textfmt.DONE} {ui.C_TITLE}{t("Total geral")}{ui.RESET}{ui.sep()}"
          f"{textfmt.OK} {ui.C_OK}OK: {ok}{ui.RESET}{ui.sep()}"
          f"{textfmt.PARTIAL} {ui.C_WARN}INCOMPLETE: {partial}{ui.RESET}{ui.sep()}"
          f"{textfmt.ERR} {ui.C_OFF}ERROR: {fail}{ui.RESET}")


def process_links(links, cfg, desligar: bool = False) -> None:
    antiblock.reset_block_hit()
    _warn_no_sleep(cfg)
    # Limpa lixo de sessões anteriores (interrompidas, crash, etc.) antes de começar —
    # só nas pastas dos grupos dos logs e só o que leva ID de vídeo registrado.
    pre_removed = grouplog.sweep_leftovers(cfg)
    if pre_removed:
        print(f"\n  {textfmt.CLEAN} {ui.C_DIM}{t("Limpeza")}: {ui.C_INFO}{len(pre_removed)}{ui.C_DIM} {t("resquício(s) de download(s) anterior(es) removido(s).")}{ui.RESET}")

    plan, singles = _build_plan(links, cfg)

    total_ok, total_fail, total_partial = 0, 0, 0
    for n, entry in enumerate(plan, 1):
        ok, fail, part = _run_plan_entry(entry, singles, cfg)
        total_ok += ok
        total_fail += fail
        total_partial += part
        if antiblock.block_hit:  # bloqueio: os próximos grupos bateriam no mesmo servidor
            if n < len(plan):
                print(f"\n  {textfmt.WARN} {ui.C_WARN}{t("{n} link(s)/grupo(s) restante(s) NÃO foram iniciados (bloqueio) — adicione-os de novo depois do intervalo.", n=len(plan) - n)}{ui.RESET}")
            break

    # Limpeza final — garante que nenhum resquício sobra depois do lote.
    post_removed = grouplog.sweep_leftovers(cfg)
    if post_removed:
        print(f"\n  {textfmt.CLEAN} {ui.C_DIM}{t("Limpeza final")}: {ui.C_INFO}{len(post_removed)}{ui.C_DIM} {t("resquício(s) removido(s).")}{ui.RESET}")

    if len(plan) > 1:
        _print_grand_total(total_ok, total_partial, total_fail)

    _finish(desligar)


def _retry_failed_items(cfg, failed: list) -> None:
    """Rebaixa os itens com erro/ausentes dos logs, cada um com as specs originais."""
    antiblock.reset_block_hit()
    _warn_no_sleep(cfg)
    group = dashboard.Group(t("Retomada"), len(failed))

    for i, (url, group_name, specs) in enumerate(failed, 1):
        label = f"{url}  ({group_name or grouplog.INDIVIDUAL_LOG_NAME})"
        retry_cfg = _cfg_from_specs(cfg, specs)

        # Antes de re-baixar: verificar se o arquivo já existe e está íntegro
        stored_path     = grouplog.resolve_logged_path(cfg, specs.get("arquivo_path"))
        stored_checksum = specs.get("checksum_sha256")
        if (stored_path and stored_checksum and Path(stored_path).exists()
                and not grouplog.is_stale_video(retry_cfg.DownloadMode, stored_path)):
            chk_ok, _chk_msg = verify_checksum(stored_path, stored_checksum)
            if chk_ok:
                grouplog.update_item(cfg, group_name, url, "ok", None,
                                     t("arquivo já íntegro (checksum OK)"), specs)
                group.skip(i, label, t("arquivo já íntegro"))
                continue

        # Restaura filtro de data original do log (se existir)
        saved_df = specs.get("config_data_inicio")

        classification = classify_link(url)
        is_site = classification.kind == "site" or retry_cfg.DownloadMode == "Site"
        if not is_site:
            # log atrasado (queda de energia): arquivo íntegro no disco -> marca 'ok', não rebaixa
            if grouplog.recover_item_from_disk(cfg, group_name, url, specs, retry_cfg.DownloadMode,
                                               reporter=_DiskCheck(group, i, label)):
                continue
            antiblock.pace(cfg)  # teto opcional de downloads por hora
        view = group.item(i, label, progress.planned_steps(retry_cfg, site=is_site))

        filepath = None
        title = None
        partial = False
        try:
            if is_site:
                success, msg = download_site(url, retry_cfg)
            else:
                folder = group_name or grouplog.INDIVIDUAL_LOG_NAME
                grouplog.purge_by_url(cfg, folder, url)  # resquícios antes de rebaixar
                # mesma posição/total da enumeração original: a numeração do nome não muda na retomada
                pos, total, logged_title = grouplog.item_position(cfg, group_name, url)
                success, msg, filepath, partial = download_one(url, retry_cfg, folder_name=folder, index=pos,
                                                               total=total, date_filter=saved_df)
                title = logged_title or (Path(filepath).stem if filepath else None)
                if not success and not partial:
                    _purge_failed(cfg, folder, url)
        except Exception as exc:  # noqa: BLE001 — falha inesperada em 1 item não derruba o lote
            success, msg = False, t("Erro inesperado: {erro}", erro=exc)
            if not is_site:
                _purge_failed(cfg, group_name or grouplog.INDIVIDUAL_LOG_NAME, url)

        view.finish(success, "" if success else msg, partial=partial)
        _log_result(retry_cfg, group_name, url, success, msg, title, filepath, saved_df, partial)
        if not success and not partial and _stop_on_block(msg, len(failed) - i):
            break

    group.summary()


def _finish(desligar: bool) -> None:
    """Fim de um fluxo: grava os logs pendentes e desliga o PC (se pedido) ou pausa."""
    grouplog.flush_all()
    if desligar:
        print(f"  {t('Desligando computador...')}")
        time.sleep(2)
        _shutdown_computer()
    else:
        ui.pause("\n" + ui.pause_msg())


def _ask_yes(question: str) -> bool:
    return ui.read_menu_key(f"\n  {ui.C_WARN}{question} [{t('S/n')}]: {ui.RESET}") in ("", *ui.YES_KEYS)


class _BlockGate:
    """Bloqueio recente: pergunta 1x só, na 1ª ação que bate no servidor."""

    def __init__(self) -> None:
        self._answer: bool | None = None

    def proceed(self) -> bool:
        if self._answer is None:
            self._answer = _proceed_despite_block()
        return self._answer


def _sync_report_library(cfg) -> None:
    """Confere os logs (caminhos/arquivos) e imprime o resumo."""
    ui.print_header(t("Sincronizar Com Os Logs"))
    with dashboard.status(t("conferindo os logs e os arquivos baixados"), always=True) as st:
        res = grouplog.sync_library(
            cfg, on_progress=st.progress)
    print("  " + t("{checados} arquivo(s) conferido(s) — {religados} caminho(s) religado(s), "
                    "{atualizados} referência(s) atualizada(s), {corrompidos} corrompido(s).",
                    checados=res["checados"], religados=res["religados"],
                    atualizados=res["atualizados"], corrompidos=res["corrompidos"]))
    for line in res["problemas"]:
        print(f"    - {line}")


def _sync_ask_failed(cfg, gate: _BlockGate) -> tuple[list, bool]:
    """Lista o que falhou/sumiu e pergunta se tenta de novo. Devolve (lista, quer_baixar)."""
    with dashboard.status(t("procurando itens com erro ou ausentes")):
        failed = grouplog.find_failed_urls(cfg)
    if not failed:
        print("\n  " + t("Nenhum item com erro ou ausente."))
        return failed, False
    print("\n  " + t("{n} item(ns) com erro ou ausente(s):", n=len(failed)))
    for url, group, _specs in failed[:15]:
        print(f"    - {group or grouplog.INDIVIDUAL_LOG_NAME}: {url}")
    if len(failed) > 15:
        print("    " + t("... e mais {n}", n=len(failed) - 15))
    return failed, _ask_yes(t("Tentar baixar de novo?")) and gate.proceed()


def _sync_ask_new(cfg, gate: _BlockGate) -> tuple[list[dict], bool]:
    """Procura itens novos nas origens e pergunta se baixa. Devolve (origens_com_novos, quer_baixar)."""
    def show_progress(i, total, name):
        print(f"\r  [{i}/{total}]: {name[:60]:<60}", end="", flush=True)

    if not (_ask_yes(t("Buscar vídeos/páginas novos nos canais, playlists e sites?")) and gate.proceed()):
        return [], False
    print("\n  " + t("Procurando itens novos (do jeito que foram baixados)..."))
    updates, stop = grouplog.find_updates(cfg, on_progress=show_progress)
    print()
    for u in updates:
        if u["error"]:
            print("    - " + t("{grupo} ({tipo}): FALHOU ao enumerar — {erro}", grupo=u["group"], tipo=u["kind"], erro=u["error"][:120]))
        else:
            print("    - " + t("{grupo} ({tipo}): {n} novo(s)", grupo=u["group"], tipo=u["kind"], n=len(u["new"])))
    if stop:
        print(f"  {stop}")
    if not updates:
        print("  " + t("Nenhum canal/playlist/site nos logs."))
    with_new = [u for u in updates if u["new"]]
    total_new = sum(len(u["new"]) for u in with_new)
    want_new = False
    if with_new and not antiblock.block_hit:  # busca bloqueada: não oferece baixar agora
        want_new = _ask_yes(t("Baixar os {n} item(ns) novo(s)?", n=total_new)) and gate.proceed()
    return with_new, want_new


def sync_from_logs(cfg) -> None:
    """Enter sem URL: confere os logs (caminhos/arquivos), lista o que falhou ou sumiu e o que
    há de novo nas origens (canal/playlist/site, só a partir da data inicial pedida)."""
    gate = _BlockGate()
    _sync_report_library(cfg)
    failed, want_failed = _sync_ask_failed(cfg, gate)
    with_new, want_new = _sync_ask_new(cfg, gate)

    if not (want_failed or want_new):
        ui.pause("\n" + ui.pause_msg())
        return
    desligar = ui.prompt_desligar()
    if want_failed:
        _retry_failed_items(cfg, failed)
    if want_new:
        _download_updates(cfg, with_new, desligar)  # encerra: desliga o PC ou pausa
    else:
        _finish(desligar)


def menu_baixar_url(cfg) -> None:
    ui.print_header(t("Download"))
    links_with_dates = ui.prompt_links_with_dates(
        lambda u: classify_link(u).url_type == "single"
    )
    if links_with_dates is None:
        return
    if not links_with_dates:
        sync_from_logs(cfg)
        return
    print("  " + t("{n} URLs encontradas.", n=len(links_with_dates)))
    if not _proceed_despite_block():
        return
    desligar = ui.prompt_desligar()
    process_links(links_with_dates, cfg, desligar)


def menu_baixar_lista(cfg) -> None:
    ui.print_header(t("Download Em Lote"))
    txt_path = input(f"  {t('Caminho Do Arquivo .txt')}: ").strip().strip('"')
    if not txt_path:
        return
    path = Path(txt_path).expanduser()
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines() if path.is_file() else None
    except OSError:
        lines = None
    if lines is None:
        print("  " + t("Caminho inválido (não é um arquivo legível)."))
        ui.pause("\n" + ui.pause_msg())
        return
    # 1ª URL de cada linha; linhas em branco, comentadas (#) ou sem link são ignoradas
    links = [u for u in (ui.extract_url(ln) for ln in lines if not ln.lstrip().startswith("#")) if u]
    print("  " + t("{n} URLs encontradas.", n=len(links)))
    if not links:
        ui.pause("\n" + ui.pause_msg())
        return
    if not _proceed_despite_block():
        return
    desligar = ui.prompt_desligar()
    process_links(links, cfg, desligar)


_RESTART_FLAG = "TURBOY2_RESTARTED"


def _print_update(label: str, result) -> None:
    print(f"  {'OK' if result.ok else t('FALHOU')}: {t(label)} — {result.detail}")


_UPDATE_STAMP = STATE_DIR / "update_stamp"
_UPDATE_TTL_S = 24 * 3600  # checagem de atualizações no máximo 1x a cada 24h


def _updates_due() -> bool:
    """Precisa checar agora? Sim se passou o TTL desde a última checagem 100% OK, ou se
    falta um essencial (ffmpeg/wget) — aí instala sem esperar. Manual: Gerenciamento > Dependências."""
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe") and shutil.which("wget")):
        return True
    try:
        return time.time() - _UPDATE_STAMP.stat().st_mtime > _UPDATE_TTL_S
    except OSError:
        return True


def _print_preparation(done_now: dict, first_run: bool) -> None:
    """O que a preparação inicial (bootstrap) acabou de instalar, e o aviso de primeira instalação."""
    if done_now:
        print("  " + t("Preparação inicial (já feita agora):"))
        if done_now.get("apt"):
            print("    " + t("instalado via apt: {pacotes}", pacotes=", ".join(done_now["apt"])))
        if done_now.get("pip"):
            print("    " + t("instalado via pip: {pacotes} (+ dependências)", pacotes=", ".join(done_now["pip"])))
        print()
    if first_run:
        print("  " + t("Baixando e instalando o que falta. Depois que tudo estiver instalado, as próximas execuções só conferem atualizações.") + "\n")


def _update_reporter(done_now: dict, failed: list[str]):
    """Callback de run_updates: imprime cada passo e acumula os que falharam em `failed`."""
    def report(label: str, result) -> None:
        # Pacotes que a preparação inicial acabou de instalar não são "já atualizados": são instalados agora.
        one, many = t("já estava atualizado"), t("já estavam atualizados")
        if result.ok and result.detail.startswith((one, many)) and done_now:
            if done_now.get("pip") and label in {name for name, _ in tools.PIP_STEPS}:
                result = result._replace(detail=result.detail.replace(one, t("instalado agora (preparação inicial)"), 1))
            elif done_now.get("apt") and label == "pacotes do sistema (apt)":
                result = result._replace(detail=result.detail.replace(many, t("instalados agora (preparação inicial)"), 1))
        _print_update(label, result)
        if not result.ok:
            failed.append(label)
    return report


def check_updates() -> None:
    """Mantém yt-dlp, mutagen, curl_cffi, pacotes apt, deno, PO Token e AtomicParsley na
    versão mais nova, no máximo 1x a cada 24h (só conta como feita se TUDO deu certo:
    sem internet, tenta de novo no próximo início e segue com o que já está instalado).
    """
    if not _updates_due():
        return
    first_run = not _UPDATE_STAMP.exists()  # só some depois de uma checagem 100% OK: até lá é "instalação"
    ui.print_header(t("Instalando Componentes") if first_run else t("Verificando Atualizações"))
    done_now = bootstrap.installed_now()
    _print_preparation(done_now, first_run)
    failed: list[str] = []
    report = _update_reporter(done_now, failed)

    py_changed = tools.run_updates(tools.PIP_STEPS, report)
    if py_changed and not os.environ.get(_RESTART_FLAG):
        # O yt-dlp antigo já está carregado na memória: reinicia pra usar o novo.
        print("\n  " + t("Pacotes Python atualizados — reiniciando para carregar as versões novas..."))
        os.environ[_RESTART_FLAG] = "1"
        os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
    tool_changed = tools.run_updates(tools.TOOL_STEPS, report)
    if not failed:
        with contextlib.suppress(OSError):
            _UPDATE_STAMP.touch()
    if py_changed or tool_changed or failed:
        time.sleep(1.2)


def menu_converter(cfg) -> None:
    from engine.converter import scan_media_files, convert_file
    ui.print_header(t("Converter"))
    folder = Path(cfg.RootPath)
    print("  " + t("Pasta") + f": {folder}\n")
    if not folder.exists():
        print("  " + t("Pasta não encontrada: {pasta}", pasta=folder))
        ui.pause()
        return

    files = scan_media_files(folder)
    if not files:
        print("  " + t("Nenhum arquivo de mídia encontrado."))
        ui.pause()
        return

    out_root = folder / "_Convertidos"
    print("  " + t("Saída") + f": {out_root}\n")
    desligar = ui.prompt_desligar()

    group = dashboard.Group(folder.name, len(files))
    for i, src in enumerate(files, 1):
        view = group.item(i, src.name, [("conversão", "convert")])
        success, msg = convert_file(src, cfg, out_root)
        view.finish(success, msg if not success or msg.startswith("já") else "")

    group.summary()
    _finish(desligar)


def _download_updates(cfg, updates: list[dict], desligar: bool = False) -> None:
    """Baixa só os itens novos achados na verificação: mídia (canal/playlist) pelo fluxo normal,
    que pula o que já está baixado; páginas novas de site uma a uma."""
    antiblock.reset_block_hit()
    _warn_no_sleep(cfg)
    planned = progress.planned_steps(cfg, site=True)
    for u in (x for x in updates if x["kind"] == "site"):
        pages = [it["url"] for it in u["new"]]
        group = dashboard.Group(u["group"], len(pages))
        for i, page in enumerate(pages, 1):
            view = group.item(i, page, planned)
            try:
                success, msg = download_site(page, cfg)
            except Exception as exc:  # noqa: BLE001 — falha inesperada em 1 página não derruba o lote
                success, msg = False, t("Erro inesperado: {erro}", erro=exc)
            view.finish(success, "" if success else msg)
            _log_page(cfg, u["group"], page, success, msg)
            if not success and _stop_on_block(msg, len(pages) - i):
                break
        group.summary()
        if antiblock.block_hit:
            break
    media = [(u["source_url"], u["date_filter"]) for u in updates if u["kind"] != "site"]
    if antiblock.block_hit:
        media = []  # bloqueio: não bate no servidor de novo agora
    if media:
        process_links(media, cfg, desligar)  # encerra: desliga o PC ou pausa
    else:
        _finish(desligar)


def main() -> None:
    cfg = load_config()
    check_updates()

    while True:
        ui.render_main_menu(cfg)
        choice = ui.read_menu_key()
        if not choice:
            continue
        if choice == "1":
            if cfg.AppMode == "Converter":
                menu_converter(cfg)
            else:
                menu_baixar_url(cfg)
        elif choice == "2":
            if cfg.AppMode == "Download":
                menu_baixar_lista(cfg)
        elif choice == "3":
            # Toggle Download ↔ Converter
            cfg.AppMode = "Converter" if cfg.AppMode == "Download" else "Download"
            save_config(cfg)
        elif choice == "4":
            cfg = ui.menu_config(cfg)
        elif choice == "5":
            ui.menu_management()
        elif choice == "X":
            save_config(cfg)
            print(f"  {textfmt.APP} " + t("Até mais.") + f" {textfmt.BOLT}")
            break


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        dashboard.abort()
        print("\n" + t("Interrompido pelo usuário."))
    except Exception:  # noqa: BLE001 — último recurso: grava crash.log em vez de fechar mudo
        import traceback
        tb = traceback.format_exc()
        crash_log = STATE_DIR / "crash.log"
        with contextlib.suppress(OSError):
            crash_log.write_text(tb, encoding="utf-8")
        print(f"\n{tb}")
        print("  " + t("ERRO INESPERADO — o programa ia fechar sozinho aqui, sem aviso."))
        print("  " + t("Detalhes salvos em: {arquivo}", arquivo=crash_log))
        input("\n  " + t("Pressione ENTER pra sair..."))
