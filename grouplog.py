"""Log estruturado por grupo (canal/playlist/vídeos-individuais/site) — serve de
mapa pra saber o que já foi baixado com sucesso e o que falhou, e permite
retomar os itens com erro depois sem precisar colar os links de novo.

Um arquivo .log (JSON) por grupo, direto na pasta raiz ({RootPath}):
  - Nome-Do-Canal.log
  - Nome-Da-Playlist.log
  - Videos-Individuais.log   (vídeos avulsos, fora de canal/playlist)
  - dominio.com.log          (páginas de site)

Os logs ficam em memória durante o lote e vão pro disco de forma atômica
(arquivo temporário + os.replace), no máximo a cada _FLUSH_EVERY_S segundos —
reescrever o JSON inteiro a cada item era O(n²) em canais grandes.
Quem lê os logs direto do disco chama flush_all() antes (ver _iter_logs).
"""
from __future__ import annotations

import atexit
import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path

from config import Config
from i18n import t
from engine.naming import extract_video_id, resolve_output_dir, sanitize_folder_name

INDIVIDUAL_LOG_NAME = "Individuais"

_IMAGE_SUFFIXES = {".webp", ".jpg", ".jpeg", ".png"}
_FLUSH_EVERY_S = 5.0

_cache: dict[Path, dict] = {}
_dirty: set[Path] = set()
_last_flush = 0.0
_last_cfg: Config | None = None


# ── Caminhos ──────────────────────────────────────────────────────────────────

def _log_dir(cfg: Config) -> Path:
    d = Path(cfg.RootPath)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _log_path(cfg: Config, name: str) -> Path:
    safe = sanitize_folder_name(name, cfg.KeepEmojis) if name else INDIVIDUAL_LOG_NAME
    return _log_dir(cfg) / f"{safe}.log"


def to_logged_path(cfg: Config, filepath: str) -> str:
    """Caminho como é gravado no log: RELATIVO à pasta raiz quando o arquivo está
    dentro dela (assim a biblioteca pode ser movida de lugar sem quebrar o log)."""
    if not filepath or not os.path.isabs(filepath):
        return filepath
    root = os.path.abspath(cfg.RootPath)
    ab = os.path.abspath(filepath)
    if ab.startswith(root + os.sep):
        return os.path.relpath(ab, root)
    return filepath


def resolve_logged_path(cfg: Config, stored: str | None) -> str | None:
    """Inverso de to_logged_path: relativo → absoluto sob a pasta raiz atual.
    Caminho absoluto (logs antigos) é devolvido como está."""
    if not stored or os.path.isabs(stored):
        return stored
    return os.path.join(os.path.abspath(cfg.RootPath), stored)


def _relativize_paths(cfg: Config, data: dict) -> None:
    for item in (data.get("items") or {}).values():
        specs = item.get("specs") or {}
        if specs.get("arquivo_path"):
            specs["arquivo_path"] = to_logged_path(cfg, specs["arquivo_path"])


# ── Leitura/gravação (cache em memória + gravação atômica) ────────────────────

def _read_file(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_atomic(path: Path, data: dict) -> bool:
    """Grava o JSON num .tmp e troca pelo original num passo só: uma queda no meio
    da gravação nunca deixa o log pela metade. Log é best-effort: devolve False se falhar."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except (OSError, TypeError):
        with suppress(OSError):
            tmp.unlink()
        return False


def _load(cfg: Config, name: str) -> dict:
    path = _log_path(cfg, name)
    if path not in _cache:
        _cache[path] = _read_file(path)
    return _cache[path]


def _save(cfg: Config, name: str, data: dict, now: bool = False) -> None:
    global _last_cfg
    _last_cfg = cfg
    path = _log_path(cfg, name)
    _cache[path] = data
    _dirty.add(path)
    if now or time.monotonic() - _last_flush >= _FLUSH_EVERY_S:
        flush_all()


def flush_all() -> None:
    """Grava no disco todos os logs com alteração pendente."""
    global _last_flush
    _last_flush = time.monotonic()
    if _last_cfg is None:
        return
    for path in list(_dirty):
        data = _cache.get(path)
        if data is None:
            _dirty.discard(path)
            continue
        _relativize_paths(_last_cfg, data)
        if _write_atomic(path, data):
            _dirty.discard(path)


atexit.register(flush_all)  # saída normal ou Ctrl+C: nada pendente fica pra trás


def _iter_logs(cfg: Config) -> Iterator[tuple[Path, dict]]:
    """Todos os .log da pasta raiz, já com o que estava pendente em memória gravado."""
    flush_all()
    for f in sorted(_log_dir(cfg).glob("*.log")):
        data = _read_file(f)
        if data:
            yield f, data


# ── Itens do grupo ────────────────────────────────────────────────────────────

def init_group(
    cfg: Config, name: str, source_url: str, kind: str, total: int, items: list[dict] | None = None,
    date_from: str | None = None,
) -> None:
    """Cria/atualiza o cabeçalho do log do grupo antes de começar a baixar os itens.
    Registra todos os itens enumerados como 'pendente' (sem sobrescrever os já
    registrados) — se o lote parar no meio, a retomada pelo log acha o restante.
    """
    data = _load(cfg, name)
    now = datetime.now().isoformat(timespec="seconds")
    data.setdefault("source_url", source_url)
    data.setdefault("kind", kind)
    data.setdefault("name", name or INDIVIDUAL_LOG_NAME)
    data.setdefault("created_at", now)
    data["total"] = total
    data["date_from"] = date_from  # data inicial pedida (YYYYMMDD) ou None: nada anterior é baixado
    data["updated_at"] = now
    registered = data.setdefault("items", {})
    for it in items or []:
        registered.setdefault(it["url"], {
            "title": it.get("title"),
            "status": "pendente",
            "detail": "",
            "attempted_at": None,
            "specs": {},
        })
    _save(cfg, name, data, now=True)


def is_stale_video(mode: str | None, path: str | Path) -> bool:
    """Modo Video: o arquivo final é sempre .mkv. Qualquer outro (ex.: .mp4 de build antiga) marcado 'ok'
    no log conta como NÃO baixado e é baixado de novo."""
    return mode == "Video" and Path(path).suffix.lower() != ".mkv"


def done_paths(cfg: Config, name: str) -> dict[str, Path]:
    """URL -> arquivo das URLs do grupo já baixadas com sucesso e cujo arquivo ainda existe (no modo
    Video, só se for .mkv — ver is_stale_video) — podem ser puladas sem nenhuma requisição à plataforma (poupa a cota)."""
    done: dict[str, Path] = {}
    for url, item in _load(cfg, name).get("items", {}).items():
        path = resolve_logged_path(cfg, (item.get("specs") or {}).get("arquivo_path"))
        if item.get("status") == "ok" and path and Path(path).exists() and not is_stale_video(cfg.DownloadMode, path):
            done[url] = Path(path)
    return done


def item_position(cfg: Config, name: str, url: str) -> tuple[int | None, int | None, str | None]:
    """(posição 1-based, total, título) do item no log do grupo — a ordem em que foi
    enumerado. Usado pra rebaixar um item com o MESMO número no nome. (None, None, None) se não achar."""
    data = _load(cfg, name)
    items = data.get("items") or {}
    for pos, key in enumerate(items, 1):
        if key == url:
            return pos, data.get("total") or len(items), (items[key] or {}).get("title")
    return None, None, None


def update_item(
    cfg: Config,
    name: str,
    url: str,
    status: str,
    title: str | None,
    detail: str,
    specs: dict | None = None,
) -> None:
    """Atualiza o status de 1 item (ok/falhou) no log do grupo."""
    data = _load(cfg, name)
    data.setdefault("name", name or INDIVIDUAL_LOG_NAME)
    data.setdefault("items", {})
    data["items"][url] = {
        "title": title,
        "status": status,
        "detail": detail,
        "attempted_at": datetime.now().isoformat(timespec="seconds"),
        "specs": specs or {},
    }
    data["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _save(cfg, name, data)


# ── Arquivos do grupo no disco (por ID do vídeo) ──────────────────────────────

def group_files(cfg: Config, folder: str | None) -> list[Path]:
    """Arquivos da pasta do grupo (listagem única — sem glob por item)."""
    out_dir = Path(resolve_output_dir(cfg, folder))
    if not out_dir.is_dir():
        return []
    try:
        return sorted(p for p in out_dir.iterdir() if p.is_file())
    except OSError:
        return []


def _expected_exts(mode: str | None) -> set[str] | None:
    """Extensões do arquivo FINAL de cada modo (None = sem exigência, ex.: Site). Um arquivo de
    outra extensão com o ID no nome é intermediário (ex.: .mp4 antes da conversão p/ .mkv)."""
    from engine.verify import AUDIO_EXTS

    return {"Video": {".mkv"}, "MP3": {".mp3"}, "Audio Original": AUDIO_EXTS | {".webm"}}.get(mode or "")


def _find_intact(files: list[Path], vid: str, exts: set[str] | None = None) -> Path | None:
    """Arquivo de MÍDIA íntegro (não é fragmento) com o ID do vídeo no nome (ou None).
    Com `exts`, só aceita arquivo de uma dessas extensões (o formato final esperado).
    As etapas (integridade, checagem) aparecem no bloco do item atual, como no download."""
    from engine import progress
    from engine.verify import MEDIA_EXTS, _is_fragment_leftover, verify_media_file, verify_media_quick

    for p in files:
        if not (vid in p.name and p.suffix.lower() in MEDIA_EXTS and (exts is None or p.suffix.lower() in exts)
                and not _is_fragment_leftover(p)):
            continue
        step = progress.Step("integridade")
        quick_ok, _msg, duration = verify_media_quick(str(p))
        step.end(ok=quick_ok)
        if not quick_ok:
            continue
        step = progress.Step("checagem", "decode", duration or None)
        full_ok = verify_media_file(str(p))[0]
        step.end(ok=full_ok)
        if full_ok:
            return p
    return None


@contextmanager
def _checksum_step(path: Path):
    """Etapa 'checksum' (SHA-256) no bloco do item atual, com estimativa pelo histórico."""
    from engine import progress
    from engine.verify import _duration_of

    step = progress.Step("checksum", "checksum", _duration_of(str(path)) or None)
    try:
        yield
    finally:
        step.end(ok=True)


def lacks_cover(cfg: Config, path: Path, mode: str | None) -> bool:
    """Vídeo (modo Video, EmbedThumbnail ligado) sem nenhuma capa embutida? Só lê o ffprobe, sem rede."""
    from engine.verify import VIDEO_EXTS, has_embedded_thumbnail

    return bool(cfg.EmbedThumbnail and mode == "Video" and path.suffix.lower() in VIDEO_EXTS
                and not has_embedded_thumbnail(str(path)))


def ensure_cover(cfg: Config, path: Path, mode: str | None, url: str) -> bool:
    """Embute a capa num vídeo íntegro que está sem (oficial pelo servidor de miniaturas, que não gasta
    cota do YouTube; senão um frame do próprio vídeo — mesma regra do download). Falha ao obter a
    capa só AVISA (o arquivo segue bom). Como a capa reescreve o arquivo, ele é conferido de novo:
    False só se ficou inválido depois de embutir. Sem capa a embutir: True sem fazer nada."""
    from engine import dashboard, progress
    from engine.verify import _duration_of, embed_thumbnail_from_frame, verify_media_file

    if not lacks_cover(cfg, path, mode):
        return True
    duration = _duration_of(str(path)) or None
    step = progress.Step("capa (frame)", "thumb", duration)
    ok, reason = embed_thumbnail_from_frame(str(path), extract_video_id(url))
    step.end(ok=ok)
    if not ok:
        dashboard.note("        " + t("aviso: capa não embutida ({motivo})", motivo=reason))
        return True
    step = progress.Step("checagem", "decode", duration)
    full_ok = verify_media_file(str(path))[0]
    step.end(ok=full_ok)
    return full_ok


def drop_mp4_leftovers(files: list[Path], vid: str | None, keep: Path) -> list[str]:
    """Modo Video: o .mkv é o arquivo final; um .mp4 com o mesmo ID na pasta é resíduo e é apagado.
    Só age se `keep` (o .mkv do item) existe — nunca apaga a única cópia. Devolve os nomes apagados."""
    if not vid or keep.suffix.lower() != ".mkv" or not keep.exists():
        return []
    removed: list[str] = []
    for p in files:
        if p.suffix.lower() == ".mp4" and vid in p.name:
            try:
                p.unlink()
                removed.append(p.name)
            except OSError:  # inclui "já não existe" (outra limpeza chegou primeiro)
                pass
    return removed


def reconcile_item(
    cfg: Config,
    name: str,
    folder_name: str | None,
    item: dict,
    files: list[Path],
    reporter=None,
) -> bool:
    """Recupera 1 item 'perdido' sem consultar o YouTube: casa o ID do vídeo (tirado da URL,
    sem rede — ver naming.extract_video_id) contra os arquivos já listados da pasta do grupo
    (`files`, vindos de group_files — listagem única, feita antes do laço). Cobre o caso de o
    .log ter sido apagado/perdido ou de o item constar como 'falhou' com arquivo íntegro no
    disco: o arquivo passa pela mesma checagem de integridade do fluxo normal e o item é
    marcado 'ok' direto no log, sem gastar cota de request. Chamado dentro do laço 1..N,
    para o re-download mostrar os itens na ordem cronológica. True se recuperou.
    """
    from engine.verify import calculate_checksum

    exts = _expected_exts(cfg.DownloadMode)
    url = item["url"]
    vid = item.get("id") or extract_video_id(url)
    if not (vid and any(vid in p.name and (exts is None or p.suffix.lower() in exts) for p in files)):
        return False  # nenhum arquivo candidato: nada a conferir (e nada a mostrar na tela)

    if reporter:
        reporter.start(1, 1, item.get("title") or url)
    found = _find_intact(files, vid, exts)
    if found and not ensure_cover(cfg, found, cfg.DownloadMode, url):
        found = None  # ficou inválido ao embutir a capa: segue o fluxo de rebaixar
    if found:
        with _checksum_step(found):
            specs = {"arquivo_path": str(found), "checksum_sha256": calculate_checksum(str(found))}
        update_item(cfg, name, url, "ok", item.get("title"),
                    t("recuperado do disco (log reconstruído, sem consultar o YouTube)"), specs)
        if cfg.DownloadMode == "Video":
            drop_mp4_leftovers(files, vid, found)
    if reporter:
        reporter.result(bool(found))
    return bool(found)


def recover_item_from_disk(
    cfg: Config, name: str, url: str, specs: dict | None = None, mode: str | None = None, reporter=None,
) -> bool:
    """Retomada pelo log: se o arquivo do item já está na pasta do grupo E passa na conferência
    completa de integridade (_find_intact: não é fragmento, ffprobe + decodificação inteira) e
    está no formato final do modo do item (`mode`; ex.: .mkv no modo Video — um .mp4 intermediário,
    de uma conversão que não terminou, não conta), marca 'ok' no log (mantendo as specs originais) e devolve True — nada é apagado nem rebaixado.
    Vale também para item marcado 'falhou' (mesma regra do re-download normal). Cobre o log que
    ficou pra trás numa queda de energia. Sem arquivo íntegro: False (segue o fluxo normal de rebaixar)."""
    item = (_load(cfg, name).get("items") or {}).get(url) or {}
    vid = extract_video_id(url)
    exts = _expected_exts(mode or cfg.DownloadMode)
    files = group_files(cfg, name or INDIVIDUAL_LOG_NAME)
    if not (vid and any(vid in p.name and (exts is None or p.suffix.lower() in exts) for p in files)):
        return False  # nenhum arquivo candidato: nada a conferir (e nada a mostrar na tela)
    if reporter:
        reporter.start(1, 1, item.get("title") or url)
    found = _find_intact(files, vid, exts)
    if found and not ensure_cover(cfg, found, mode or cfg.DownloadMode, url):
        found = None  # ficou inválido ao embutir a capa: segue o fluxo de rebaixar
    if found:
        new_specs = dict(specs or {})
        new_specs["arquivo_path"] = str(found)
        with _checksum_step(found):
            _apply_fingerprint(new_specs, str(found))
        update_item(cfg, name, url, "ok", item.get("title"),
                    t("recuperado do disco (arquivo íntegro, log atrasado)"), new_specs)
        if (mode or cfg.DownloadMode) == "Video":
            drop_mp4_leftovers(files, vid, found)
    if reporter:
        reporter.result(bool(found))
    return bool(found)


def purge_by_url(cfg: Config, folder_name: str | None, url: str) -> list[str]:
    """Apaga QUALQUER arquivo no disco que bata com o ID do vídeo dessa URL —
    não importa a extensão (.mkv, .mp4, .webm, .part, .temp.mp4, etc.). Usado
    antes de rebaixar um item que falhou: sem isso, um resquício corrompido
    de uma tentativa anterior é reaproveitado ("has already been downloaded")
    e o item nunca é baixado de verdade do zero.
    Insiste bastante pra apagar (até 10x, com pausa crescente) — o arquivo
    pode estar com o handle preso por um instante depois do ffmpeg mexer
    nele; aqui, diferente de no meio de um download, não tem pressa.
    Retorna a lista dos arquivos realmente apagados.
    """
    vid = extract_video_id(url)
    if not vid:
        return []

    removed: list[str] = []
    for leftover in (p for p in group_files(cfg, folder_name) if vid in p.name):
        for tentativa in range(10):
            try:
                leftover.unlink()
                removed.append(str(leftover))
                break
            except FileNotFoundError:
                break  # já não existe mais (outra limpeza chegou primeiro) — nada a fazer, sem conflito
            except OSError:
                time.sleep(0.5 * (tentativa + 1))
    return removed


# ── Conferência dos logs ──────────────────────────────────────────────────────

def _apply_fingerprint(specs: dict, filepath: str) -> bool:
    """Grava no specs o tamanho e o checksum ATUAIS do arquivo (referência pra
    detectar mudança/dano nas próximas checagens). Não faz I/O de log."""
    from engine.verify import calculate_checksum, fmt_size
    try:
        size = Path(filepath).stat().st_size
    except OSError:
        return False
    specs["arquivo_tamanho_bytes"] = size
    specs["arquivo_tamanho"] = fmt_size(size)
    chk = calculate_checksum(filepath)
    if chk:
        specs["checksum_sha256"] = chk
    return True


def sync_library(cfg: Config, on_progress=None) -> dict:
    """Confere os itens 'ok' dos logs SEM apagar nada e sem decodificar à toa:
      - caminho do log não existe (pasta movida/renomeada) → acha o arquivo íntegro pelo ID
        na pasta atual e religa o log;
      - tamanho diferente do registrado → decodifica: íntegro = atualiza a referência;
        corrompido/truncado = marca 'falhou' (entra na lista de baixar de novo).
    Arquivo ausente de vez não é marcado aqui: find_failed_urls já o lista."""
    from engine.verify import verify_media_file

    stats = {"checados": 0, "religados": 0, "atualizados": 0, "corrompidos": 0,
             "ausentes": 0, "problemas": []}
    def _eligible(item: dict) -> bool:
        specs = item.get("specs") or {}
        return item.get("status") == "ok" and bool(specs.get("arquivo_path")) and specs.get("config_modo") != "Site"

    logs = [(f, d) for f, d in _iter_logs(cfg) if d.get("kind") != "site"]
    total = sum(1 for _f, d in logs for it in (d.get("items") or {}).values() if _eligible(it))
    for f, data in logs:
        group_name = data.get("name") or f.stem
        files = group_files(cfg, group_name or INDIVIDUAL_LOG_NAME)
        changed = False
        for url, item in (data.get("items") or {}).items():
            specs = item.get("specs") or {}
            if not _eligible(item):
                continue
            stats["checados"] += 1
            if on_progress:
                on_progress(stats["checados"], total, item.get("title") or url)
            try:
                path = Path(resolve_logged_path(cfg, specs["arquivo_path"]))
                verified = False
                if not path.exists():
                    vid = extract_video_id(url)
                    found = _find_intact(files, vid) if vid else None
                    if not found:
                        stats["ausentes"] += 1
                        continue
                    path, verified, changed = found, True, True
                    specs["arquivo_path"] = str(found)
                    stats["religados"] += 1
                recorded = specs.get("arquivo_tamanho_bytes")
                if recorded is None or recorded == path.stat().st_size:
                    continue
                ok, msg = (True, "") if verified else verify_media_file(str(path))
                changed = True
                if ok:
                    _apply_fingerprint(specs, str(path))  # íntegro, só mudou: reatualiza a referência
                    stats["atualizados"] += 1
                else:
                    item.update(status="falhou", detail=t("conferência: arquivo corrompido/incompleto: {detalhe}", detalhe=" ".join(msg.split())),
                                attempted_at=datetime.now().isoformat(timespec="seconds"))
                    stats["corrompidos"] += 1
            except Exception as exc:  # noqa: BLE001 — 1 item com problema não impede conferir os outros
                stats["problemas"].append(f"{url}  ({exc})")
        if changed:
            data["updated_at"] = datetime.now().isoformat(timespec="seconds")
            _relativize_paths(cfg, data)
            _cache.pop(f, None)  # o disco é a verdade daqui pra frente
            _dirty.discard(f)
            _write_atomic(f, data)
    return stats


def find_failed_urls(cfg: Config) -> list[tuple[str, str, dict]]:
    """Varre a pasta raiz ({RootPath}) e retorna [(url, nome_do_grupo, specs), ...] a rebaixar:
    itens com status != 'ok', itens marcados 'ok' cujo arquivo não existe mais no
    diretório (apagado, movido, etc.) — o log dizer 'ok' não garante que o arquivo
    real ainda está lá — e itens de modo Video cujo arquivo não é .mkv.
    """
    results: list[tuple[str, str, dict]] = []
    for f, data in _iter_logs(cfg):
        group_name = data.get("name") or f.stem
        files: list[Path] | None = None  # listagem da pasta do grupo, só se algum item precisar
        for url, item in data.get("items", {}).items():
            specs = item.get("specs") or {}
            if item.get("status") != "ok":
                results.append((url, group_name, specs))
                continue
            arquivo_path = resolve_logged_path(cfg, specs.get("arquivo_path"))
            mode = specs.get("config_modo")
            if arquivo_path and Path(arquivo_path).exists():
                if is_stale_video(mode, arquivo_path):
                    results.append((url, group_name, specs))  # Video com arquivo que não é .mkv: rebaixa
                continue
            if data.get("kind") == "site":
                continue  # site não tem ID de vídeo
            vid = extract_video_id(url)
            if files is None:
                files = group_files(cfg, group_name or INDIVIDUAL_LOG_NAME)
            if not (vid and _find_intact(files, vid, _expected_exts("Video") if mode == "Video" else None)):
                results.append((url, group_name, specs))
    return results


def find_updates(cfg: Config, on_progress=None) -> tuple[list[dict], str]:
    """Procura itens novos em cada origem, do jeito que foi baixada (canal, playlist ou
    site): enumera de novo só a lista (sem baixar nada) e compara com o log. Reaplica o
    filtro de data do download original. Vídeo individual não tem o que atualizar.
    Retorna (grupos, aviso_de_parada); cada grupo: group, kind, source_url, date_filter,
    new (lista de {url, title}), error. Para na hora se a plataforma limitar a cota."""
    from engine import antiblock
    from engine.enumerate import enumerate_media
    from engine.site_enumerator import enumerate_site_pages

    antiblock.reset_block_hit()
    groups: list[tuple[str, str, str, dict]] = []
    for f, data in _iter_logs(cfg):
        if data.get("kind") in ("channel", "playlist", "site") and data.get("source_url"):
            groups.append((data.get("name") or f.stem, data["kind"], data["source_url"], data))

    updates: list[dict] = []
    for n, (name, kind, src, data) in enumerate(groups, 1):
        if on_progress:
            on_progress(n, len(groups), name)
        items_log = data.get("items") or {}
        if "date_from" in data:
            df = data["date_from"]
        else:  # logs antigos: a data inicial só estava registrada nos itens
            df = next((sp["config_data_inicio"] for sp in ((i.get("specs") or {}) for i in items_log.values())
                       if sp.get("config_data_inicio")), None)
        entry = {"group": name, "kind": kind, "source_url": src, "date_filter": df, "new": [], "error": ""}
        try:
            if kind == "site":
                pages = enumerate_site_pages(src, cfg.SiteMaxDepth, cfg.SiteMaxPages, cfg) if cfg.SiteRecursive else [src]
                found = [{"url": u, "title": None} for u in pages]
            else:
                found, meta = enumerate_media(src, cfg, date_filter=df)
                if meta.get("error"):
                    entry["error"] = str(meta["error"])
            entry["new"] = [it for it in found if it["url"] not in items_log] if not entry["error"] else []
        except Exception as exc:  # noqa: BLE001 — 1 fonte com problema não impede checar as outras
            entry["error"] = t("erro inesperado: {erro}", erro=exc)
        updates.append(entry)
        if antiblock.block_hit or (entry["error"] and antiblock.is_blocked(entry["error"])):
            antiblock.register_block(entry["error"] or "bloqueio durante a busca de novos")
            return updates, t("O servidor limitou as requisições (cota/429/anti-bot) — busca interrompida; tente de novo em ~1h.")
    return updates, ""


# ── Resquícios de download interrompido ───────────────────────────────────────

def _has_known_id(name: str, ids: set[str], lengths: set[int]) -> bool:
    """O nome contém o ID de algum vídeo dos logs? (janelas do tamanho dos IDs + busca em set)"""
    return any(name[i:i + n] in ids for n in lengths for i in range(len(name) - n + 1))


def sweep_leftovers(cfg: Config) -> list[str]:
    """Apaga resquícios de download interrompido — SÓ nas pastas dos grupos registrados nos
    logs e SÓ o que leva o ID de um vídeo registrado neles:
      - fragmentos .part/.ytdl e faixas separadas nunca mescladas (.fNNN.ext, .thumb_tmp);
      - miniaturas soltas (.webp/.jpg/.png) SEM vídeo/áudio pronto com o mesmo nome.
    Arquivo seu — ou download parcial de outro programa (ex.: .part do Firefox) — nunca é tocado.
    Devolve a lista dos caminhos apagados."""
    from engine.verify import JUNK_SUFFIXES, MEDIA_EXTS, _is_fragment_leftover

    ids: set[str] = set()
    dirs: set[str] = {resolve_output_dir(cfg, None)}
    for f, data in _iter_logs(cfg):
        if data.get("kind") == "site":
            continue
        dirs.add(resolve_output_dir(cfg, data.get("name") or f.stem))
        for url in (data.get("items") or {}):
            vid = extract_video_id(url)
            if vid:
                ids.add(vid)
    if not ids:
        return []
    lengths = {len(v) for v in ids}

    removed: list[str] = []
    for folder in dirs:
        try:
            files = [p for p in Path(folder).iterdir() if p.is_file()]
        except OSError:
            continue
        finished = {p.stem for p in files if p.suffix.lower() in MEDIA_EXTS and not _is_fragment_leftover(p)}
        for p in files:
            ext = p.suffix.lower()
            junk = ext in JUNK_SUFFIXES or _is_fragment_leftover(p) or (ext in _IMAGE_SUFFIXES and p.stem not in finished)
            if junk and _has_known_id(p.name, ids, lengths):
                try:
                    p.unlink()
                    removed.append(str(p))
                except OSError:
                    pass
    return removed
