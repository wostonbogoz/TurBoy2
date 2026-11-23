"""Instalação e atualização de dependências externas.

Roda a cada início do programa (main.check_updates):
  - pacotes Python (pip):  yt-dlp, mutagen, curl_cffi
  - pacotes do sistema (apt): ffmpeg, wget, miniaturas, mediainfo, aria2 (ver SYSTEM_PACKAGES)
  - binários do GitHub:    deno, bgutil-pot (PO Token), AtomicParsley

yt-dlp NÃO é binário solto: é usado como biblioteca Python (pip install yt-dlp),
o que permite plugar o bgutil-ytdlp-pot-provider diretamente.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import requests

from i18n import t
from paths import BIN_DIR, CACHE_DIR, DATA_DIR, PACKAGED, STATE_DIR

# ffmpeg/ffprobe/wget: instalados pelo apt e usados direto do PATH.
# Deno: baixado do GitHub para ~/.deno/bin (sem sudo, sem editar rc do shell).
DENO_EXE = Path.home() / ".deno" / "bin" / "deno"
DENO_REPO_API = "https://api.github.com/repos/denoland/deno/releases/latest"
BGUTIL_POT_EXE = BIN_DIR / "bgutil-pot"
BGUTIL_POT_REPO_API = "https://api.github.com/repos/jim60105/bgutil-ytdlp-pot-provider-rs/releases/latest"
BGUTIL_PLUGIN_DIR = Path.home() / "yt-dlp-plugins" / "bgutil-ytdlp-pot-provider"
ATOMICPARSLEY_EXE = BIN_DIR / "AtomicParsley"
ATOMICPARSLEY_REPO_API = "https://api.github.com/repos/wez/atomicparsley/releases/latest"

# Tag do release instalado de cada binário baixado do GitHub (pra saber se há versão nova).
_VERSIONS_FILE = DATA_DIR / "tool_versions.json"

# Falhas esperadas ao consultar/baixar/instalar algo do GitHub.
_NET_ERRORS = (requests.RequestException, ValueError, KeyError)


class ChecksumError(Exception):
    """O arquivo baixado não bate com o sha256 publicado pelo GitHub."""


_DOWNLOAD_ERRORS = (requests.RequestException, OSError, zipfile.BadZipFile, ChecksumError)


class UpdateResult(NamedTuple):
    ok: bool
    detail: str
    changed: bool = False  # True se instalou/atualizou alguma coisa


# ----------------------------------------------------------------
# Cache de checagens caras (versões das ferramentas, login do Firefox).
# O menu principal é redesenhado o tempo todo; sem cache cada redesenho
# rodava vários "<tool> --version" e relia o banco de cookies do Firefox.
# ----------------------------------------------------------------
_CACHE: dict[str, tuple[float, object]] = {}


def _cached(key: str, ttl: float, fn: Callable[[], object], refresh: bool = False):
    now = time.monotonic()
    hit = _CACHE.get(key)
    if hit and not refresh and now - hit[0] < ttl:
        return hit[1]
    value = fn()
    _CACHE[key] = (now, value)
    return value


def invalidate_cache() -> None:
    """Descarta o cache — chamado depois de instalar/atualizar qualquer coisa."""
    _CACHE.clear()


def get_arch() -> str:
    """Arquitetura real do SO ('x64' | 'x86' | 'arm64') — usada antes de baixar
    qualquer binário, pra nunca puxar um build incompatível.
    """
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64", "x64"):
        return "x64"
    if machine in ("arm64", "aarch64"):
        return "arm64"
    if machine in ("x86", "i386", "i686"):
        return "x86"
    return "x64"  # fallback razoável (maioria absoluta dos PCs atuais)


def _which(name: str) -> str | None:
    return shutil.which(name)


def ffmpeg_exe() -> str:
    """Caminho do ffmpeg no PATH (ou só o nome, se não achar)."""
    return _which("ffmpeg") or "ffmpeg"


def ffprobe_exe() -> str:
    """Caminho do ffprobe no PATH (ou só o nome, se não achar)."""
    return _which("ffprobe") or "ffprobe"


def _short(text: str, limit: int = 90) -> str:
    """Última linha não vazia, cortada — mensagem curta pra mostrar ao usuário."""
    lines = [ln.strip() for ln in str(text).splitlines() if ln.strip()]
    last = lines[-1] if lines else "erro desconhecido"
    return last if len(last) <= limit else last[: limit - 1] + "…"


def _pip(args: list[str], timeout: int = 180) -> tuple[bool, str]:
    """Roda pip (do venv do projeto) com os args dados. Devolve (ok, saída de erro/aviso)."""
    cmd = [sys.executable, "-m", "pip"] + args
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, t("tempo esgotado")
    if result.returncode == 0:
        return True, result.stderr or ""  # pip pode sair com 0 e só avisar que não alcançou o PyPI
    output = result.stderr or result.stdout or ""
    detail = [ln for ln in output.splitlines() if ln.strip()]
    return False, "\n      ".join(detail[-8:]) if detail else t("erro desconhecido")


def _pkg_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _asset_digest(asset: dict) -> str | None:
    """sha256 que o GitHub publica em cada asset de release ('sha256:<hex>')."""
    digest = asset.get("digest") or ""
    return digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else None


def _download(url: str, dest: Path, expected_sha256: str | None = None) -> None:
    """Baixa `url` em `dest`. Se `expected_sha256` vier, confere o arquivo e,
    se não bater, apaga e levanta ChecksumError (nunca deixa binário suspeito).
    """
    sha = hashlib.sha256()
    with requests.get(url, stream=True, timeout=120, headers={"User-Agent": "Mozilla/5.0"}) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 16):
                f.write(chunk)
                sha.update(chunk)
    if expected_sha256 is None:
        print("      " + t("aviso: {arquivo} sem checksum publicado — não foi possível verificar", arquivo=dest.name))
    elif sha.hexdigest() != expected_sha256:
        dest.unlink(missing_ok=True)
        raise ChecksumError(
            t("sha256 de {arquivo} não confere (esperado {esperado}…, veio {recebido}…)",
              arquivo=dest.name, esperado=expected_sha256[:12], recebido=sha.hexdigest()[:12])
        )


def _extract_zip_member(zip_path: Path, member_suffix: str, dest: Path) -> bool:
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            if name.rsplit("/", 1)[-1] == member_suffix:
                with zf.open(name) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
                return True
    return False


def _latest_release(api_url: str) -> dict:
    r = requests.get(api_url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    return r.json()


def _load_versions() -> dict[str, str]:
    try:
        data = json.loads(_VERSIONS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_version(key: str, tag: str) -> None:
    data = _load_versions()
    data[key] = tag
    try:
        _VERSIONS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError as exc:
        print("      " + t("aviso: não consegui gravar {arquivo} ({erro})", arquivo=_VERSIONS_FILE.name, erro=exc))


def _github_sync(
    key: str,
    api_url: str,
    installed: bool,
    install: Callable[[dict], bool],
    system_copy: bool = False,
) -> UpdateResult:
    """Instala (se faltar) ou atualiza (se o release do GitHub for mais novo) um
    binário. `install(release)` baixa e troca o binário de forma atômica, então
    uma falha no meio nunca estraga a versão que já funcionava.
    """
    if not installed and system_copy:
        return UpdateResult(True, t("usando a versão do sistema (não gerenciada pelo programa)"))
    try:
        release = _latest_release(api_url)
    except _NET_ERRORS as exc:
        if installed:
            return UpdateResult(False, t("não consegui checar atualização ({erro}) — mantida a atual", erro=_short(exc)))
        return UpdateResult(False, t("não instalado e sem acesso ao GitHub ({erro})", erro=_short(exc)))

    tag = release.get("tag_name") or ""
    current = _load_versions().get(key)
    if installed and tag and current == tag:
        return UpdateResult(True, f"{t('já estava atualizado')} ({tag})")
    if not install(release):
        return UpdateResult(False, t("falha ao atualizar — mantida a versão atual") if installed else t("falha ao instalar"))
    if tag:
        _save_version(key, tag)
    if installed:
        return UpdateResult(True, f"{t('atualizado')} {current or t('versão anterior')} -> {tag}", changed=True)
    return UpdateResult(True, f"{t('instalado')} {tag}", changed=True)


# ----------------------------------------------------------------
# pacotes Python (pip): yt-dlp, mutagen, curl_cffi
# ----------------------------------------------------------------
def update_pip_package(pkg: str, *extra: str, spec: str | None = None) -> UpdateResult:
    """`pip install --upgrade` (instala se faltar). Falha rápida se estiver sem rede.
    `spec` = o que passar ao pip quando difere do nome do pacote (ex.: "yt-dlp[default]")."""
    old = _pkg_version(pkg)
    ok, detail = _pip(["install", "--upgrade", "--retries", "1", "--timeout", "8", *extra, spec or pkg])
    if not ok:
        keep = t("mantida a versão {v}", v=old) if old else t("não instalado")
        return UpdateResult(False, t("não consegui atualizar ({erro}) — {mantida}", erro=_short(detail), mantida=keep))
    new = _pkg_version(pkg) or t("desconhecida")
    if old is not None and ("Could not fetch URL" in detail or "Failed to establish" in detail or "Retrying" in detail):
        # sem rede o pip só avisa e sai com 0 — não dá pra dizer que está "atualizado"
        return UpdateResult(False, t("sem acesso ao PyPI, não foi possível checar atualização — mantida a versão {v}", v=old))
    if old is None:
        return UpdateResult(True, f"{t('instalado')} {new}", changed=True)
    if new != old:
        return UpdateResult(True, f"{t('atualizado')} {old} -> {new}", changed=True)
    return UpdateResult(True, f"{t('já estava atualizado')} ({new})")


def update_ytdlp() -> UpdateResult:
    # O YouTube muda o streaming com frequência (SABR) e cada correção sai em
    # releases novas — yt-dlp sempre atualizado evita downloads quebrados.
    # [default] traz o yt-dlp-ejs (solver de desafios JS do YouTube) na versão que combina
    # com o yt-dlp — recomendado pela wiki do yt-dlp pra instalação via pip (requer Deno >= 2.3).
    return update_pip_package("yt-dlp", spec="yt-dlp[default]")


def update_mutagen() -> UpdateResult:
    # Lib que embute a capa quando o AtomicParsley não está disponível.
    return update_pip_package("mutagen")


# Faixa de curl_cffi que o yt-dlp aceita (yt_dlp/networking/_curlcffi.py: 0.10.x a 0.16.x). Usada só como
# plano B quando a última versão do PyPI ainda não é suportada pelo yt-dlp instalado (ele a desativa sem avisar).
_CURL_CFFI_COMPAT = "curl_cffi>=0.10,<0.17"
_IMPERSONATE_PROBE = "import yt_dlp.networking._curlcffi"


def _impersonate_ok_in_new_process() -> bool:
    """O yt-dlp consegue usar o curl_cffi instalado? (processo novo: ignora o que este já importou)"""
    try:
        result = subprocess.run([sys.executable, "-c", _IMPERSONATE_PROBE], capture_output=True, timeout=60)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return result.returncode == 0


def update_curl_cffi() -> UpdateResult:
    # Necessário pro "impersonate" do yt-dlp. --only-binary evita tentar compilar
    # (precisa de Rust/gcc) — se não houver wheel pronta, falha rápido.
    res = update_pip_package("curl_cffi", "--only-binary=:all:")
    if not res.ok or _impersonate_ok_in_new_process():
        return res
    # Instalou, mas o yt-dlp não aceita essa versão: cai para a faixa compatível.
    fix = update_pip_package("curl_cffi", "--only-binary=:all:", spec=_CURL_CFFI_COMPAT)
    if fix.ok and _impersonate_ok_in_new_process():
        return UpdateResult(True, t("a última versão ainda não é aceita pelo yt-dlp — ajustado: {detalhe} (reinicie o programa)", detalhe=fix.detail), changed=True)
    return UpdateResult(False, t("curl_cffi instalado, mas o yt-dlp não o aceita ({detalhe})", detalhe=fix.detail))


# ----------------------------------------------------------------
# pacotes do sistema (apt)
# ----------------------------------------------------------------
# pacote -> executáveis que provam que está instalado (vazio = confere via dpkg).
SYSTEM_PACKAGES: dict[str, tuple[str, ...]] = {
    "ffmpeg": ("ffmpeg", "ffprobe"),
    "wget": ("wget",),
    "ffmpegthumbnailer": (),          # miniaturas de vídeo no gerenciador de arquivos
    "gst-video-thumbnailer": (),
    "gst-audio-thumbnailer": (),
    "gstreamer1.0-libav": (),         # decodificadores (AV1 etc.) para o GNOME/miniaturas
    "gstreamer1.0-plugins-bad": (),
    "mediainfo": ("mediainfo",),
    "aria2": ("aria2c",),
}
_THUMBNAIL_PACKAGES = ("ffmpegthumbnailer", "gst-video-thumbnailer", "gst-audio-thumbnailer")
_APT_ENV = {**os.environ, "LC_ALL": "C"}
_APT_UPDATE_STAMP = STATE_DIR / "apt_update_stamp"
_APT_UPDATE_TTL = 24 * 3600  # apt update no máximo 1x por dia (pede sudo)


def _sudo(cmd: list[str]) -> list[str]:
    return cmd if os.geteuid() == 0 else ["sudo", *cmd]


def _apt_run(cmd: list[str]) -> bool:
    """apt com a saída visível, pro pedido de senha do sudo aparecer."""
    try:
        return subprocess.run(_sudo(cmd)).returncode == 0
    except FileNotFoundError:
        return False


def _apt_install(*packages: str, upgrade_only: bool = False) -> bool:
    cmd = ["apt-get", "install", "-y"]
    if upgrade_only:
        cmd.append("--only-upgrade")
    return _apt_run([*cmd, *packages])


def _dpkg_installed(pkg: str) -> bool:
    try:
        out = subprocess.run(
            ["dpkg-query", "-W", "-f=${Status}", pkg], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and out.stdout.strip().endswith("installed") and "not-installed" not in out.stdout


def _is_installed(pkg: str) -> bool:
    exes = SYSTEM_PACKAGES.get(pkg, ())
    return all(_which(e) for e in exes) if exes else _dpkg_installed(pkg)


def _apt_available(pkg: str) -> bool:
    """O pacote existe no apt (cache local)? Sem root."""
    try:
        out = subprocess.run(
            ["apt-cache", "policy", pkg], capture_output=True, text=True, timeout=15, env=_APT_ENV
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return any(ln.strip().startswith("Candidate:") and "(none)" not in ln for ln in out.stdout.splitlines())


def _apt_update_due() -> bool:
    try:
        return time.time() - _APT_UPDATE_STAMP.stat().st_mtime > _APT_UPDATE_TTL
    except OSError:
        return True


def _apt_update() -> bool:
    """`apt-get update` (pede sudo). Só marca como feito se deu certo (offline = tenta de novo)."""
    print("      " + t("atualizando a lista do apt (pede sudo)..."))
    ok = _apt_run(["apt-get", "update"])
    if ok:
        with contextlib.suppress(OSError):
            _APT_UPDATE_STAMP.touch()
    return ok


def _refresh_thumbnails() -> None:
    """Miniaturas antigas (sem capa) ficam em cache: limpa e reinicia o Nautilus, se houver."""
    shutil.rmtree(Path.home() / ".cache" / "thumbnails", ignore_errors=True)
    if _which("nautilus"):
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["nautilus", "-q"], capture_output=True, timeout=10)


_THUMBNAILER_FILE = "ffmpegthumbnailer.thumbnailer"


def _ensure_cover_thumbnailer() -> bool:
    """Faz o gerenciador de arquivos usar a CAPA embutida como miniatura do vídeo.

    O gerador padrão do Ubuntu (ffmpegthumbnailer) tira um quadro do vídeo e ignora a
    capa; a opção -m manda preferir a capa. Cria/ajusta uma cópia só do usuário em
    ~/.local/share/thumbnailers (sem sudo, sem mexer no arquivo do sistema).
    Devolve True se mudou algo (aí o cache de miniaturas precisa ser limpo).
    """
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    user_file = data_home / "thumbnailers" / _THUMBNAILER_FILE
    system_file = Path("/usr/share/thumbnailers") / _THUMBNAILER_FILE
    source = user_file if user_file.exists() else system_file  # respeita ajustes do usuário
    try:
        lines = source.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False  # ffmpegthumbnailer não instalado (ou sem permissão de leitura)

    changed = False
    for i, line in enumerate(lines):
        if line.startswith("Exec=") and "-m" not in line.split():
            lines[i] = f"{line.rstrip()} -m"
            changed = True
    if not changed:
        return False
    try:
        user_file.parent.mkdir(parents=True, exist_ok=True)
        user_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        return False
    return True


def _pending_upgrades(installed: list[str]) -> list[str] | None:
    """Pacotes com versão nova no apt (simulação sem root). None = não deu pra checar."""
    try:
        sim = subprocess.run(
            ["apt-get", "-s", "--only-upgrade", "install", *installed],
            capture_output=True, text=True, timeout=30, env=_APT_ENV,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if sim.returncode != 0:
        return None
    return [ln.split()[1] for ln in sim.stdout.splitlines() if ln.startswith("Inst ") and len(ln.split()) > 1]


def update_system_tools() -> UpdateResult:
    """Instala o que faltar, atualiza o que tiver versão nova. O sudo só é pedido
    quando há algo a fazer (a checagem de upgrade é simulada, sem root).
    """
    if PACKAGED:  # instalado pelo .deb: o apt (Depends/Recommends do pacote) cuida dos pacotes do sistema
        notes = [t("gerenciados pelo pacote (apt)")]
        if _ensure_cover_thumbnailer():
            _refresh_thumbnails()
            notes.append(t("miniaturas com a capa embutida ativadas"))
        return UpdateResult(True, "; ".join(notes))
    absent = [p for p in SYSTEM_PACKAGES if not _is_installed(p)]
    wanted = [p for p in absent if _apt_available(p)]
    notes: list[str] = []
    changed = False
    ok = True

    if (wanted or _apt_update_due()) and _apt_update():
        wanted = [p for p in absent if _apt_available(p)]  # lista nova pode ter mais pacotes
    unavailable = [p for p in absent if p not in wanted]

    if wanted:
        done = _apt_install(*wanted)
        ok = ok and done
        changed = changed or done
        notes.append((t("instalado") + ": " if done else t("não consegui instalar") + ": ") + ", ".join(wanted))
        if done and any(p in _THUMBNAIL_PACKAGES for p in wanted):
            _refresh_thumbnails()
            notes.append(t("cache de miniaturas limpo"))

    if _ensure_cover_thumbnailer():
        _refresh_thumbnails()
        notes.append(t("miniaturas com a capa embutida ativadas"))

    installed = [p for p in SYSTEM_PACKAGES if _is_installed(p) and _dpkg_installed(p)]
    pending = _pending_upgrades(installed) if installed else []
    if pending is None:
        notes.append(t("não foi possível checar atualizações no apt"))
    elif pending:
        print("      " + t("atualização disponível no apt ({n} pacote(s)) — pedindo sudo...", n=len(pending)))
        done = _apt_install(*installed, upgrade_only=True)
        ok = ok and done
        changed = changed or done
        notes.append(t("atualizados via apt") if done else t("não consegui atualizar via apt (senha/sudo?)"))
    elif not wanted:
        notes.append(t("já estavam atualizados"))
    if unavailable:
        notes.append(t("indisponíveis neste apt") + ": " + ", ".join(unavailable))
    return UpdateResult(ok, "; ".join(notes), changed=changed)


# ----------------------------------------------------------------
# deno (solver de assinatura JS do YouTube)
# ----------------------------------------------------------------
def _install_deno(release: dict) -> bool:
    arch = get_arch()
    deno_targets = {"x64": "x86_64-unknown-linux-gnu", "arm64": "aarch64-unknown-linux-gnu"}
    if arch not in deno_targets:
        print("      " + t("deno: sem build oficial pra {arq} — instale manualmente", arq=arch))
        return False
    zip_name = f"deno-{deno_targets[arch]}.zip"
    asset = next((a for a in release.get("assets", []) if a["name"] == zip_name), None)
    if not asset:
        print("      " + t("deno: {arquivo} não encontrado no release mais recente", arquivo=zip_name))
        return False

    tmp_zip = CACHE_DIR / "_deno.zip"
    new_exe = DENO_EXE.with_name("deno.new")
    try:
        _download(asset["browser_download_url"], tmp_zip, _asset_digest(asset))
        DENO_EXE.parent.mkdir(parents=True, exist_ok=True)
        if not _extract_zip_member(tmp_zip, "deno", new_exe):
            return False
        new_exe.chmod(0o755)
        os.replace(new_exe, DENO_EXE)  # troca atômica: o deno antigo só some se o novo estiver pronto
        return True
    except _DOWNLOAD_ERRORS as exc:
        print("      " + t("deno: falha ao baixar/instalar -> {erro}", erro=exc))
        return False
    finally:
        tmp_zip.unlink(missing_ok=True)
        new_exe.unlink(missing_ok=True)


def update_deno() -> UpdateResult:
    return _github_sync(
        "deno", DENO_REPO_API, installed=DENO_EXE.exists(), install=_install_deno,
        system_copy=bool(_which("deno")),
    )


# ----------------------------------------------------------------
# PO Token provider — binário Rust standalone (jim60105/bgutil-ytdlp-pot-provider-rs).
# Modo "script": o yt-dlp chama o binário 1x por vídeo pra gerar o token —
# sem precisar manter servidor/Docker/Node.js rodando.
# ----------------------------------------------------------------
def _disable_http_provider() -> None:
    """Remove o provider HTTP do plugin bgutil-pot.

    Só usamos o modo CLI/script (chamada isolada por vídeo via cli_path/
    script_path em ytdlp_runner.py) — nunca subimos o servidor HTTP. Com o
    provider HTTP registrado, o yt-dlp tenta ele primeiro em todo download e
    solta o aviso "Error reaching GET http://127.0.0.1:4416/ping" à toa,
    mesmo com o download funcionando normalmente via CLI. Removendo o
    arquivo, só o provider CLI fica registrado.
    """
    http_provider = BGUTIL_PLUGIN_DIR / "yt_dlp_plugins" / "extractor" / "getpot_bgutil_http.py"
    http_provider.unlink(missing_ok=True)


def _remove_old_pot_package() -> None:
    """Remove o pacote pip antigo (TypeScript/servidor) se estiver instalado,
    pra evitar seus providers (bgutil:http, bgutil:script-node/deno)
    conflitando com o nosso binário Rust.
    """
    if _pkg_version("bgutil-ytdlp-pot-provider") is None:
        return
    ok, detail = _pip(["uninstall", "-y", "bgutil-ytdlp-pot-provider"])
    if not ok:
        print("      " + t("aviso: não consegui remover o plugin antigo -> {erro}", erro=detail))
        return
    # pip às vezes não limpa os arquivos soltos do namespace yt_dlp_plugins
    # (namespace package) — remove manualmente os que sobrarem, se houver.
    try:
        import yt_dlp_plugins.extractor as ext
        ext_dir = Path(next(iter(ext.__path__)))
        for stray in ext_dir.glob("getpot_bgutil*.py"):
            stray.unlink(missing_ok=True)
    except (ImportError, StopIteration, OSError):
        pass


def has_bgutil_pot() -> bool:
    return BGUTIL_POT_EXE.exists() and BGUTIL_PLUGIN_DIR.exists()


def _install_bgutil_pot(release: dict) -> bool:
    arch = get_arch()
    os_tag = "linux"
    arch_tags = {"x64": ("x86_64", "amd64", "x64"), "arm64": ("aarch64", "arm64"), "x86": ("x86", "i686")}
    wanted_arch = arch_tags.get(arch, ("x86_64",))
    assets = release.get("assets", [])

    def _matches_binary(name: str) -> bool:
        lname = name.lower()
        if lname.endswith((".zip", ".sha256", ".asc", ".sig")):
            return False
        if os_tag not in lname:
            return False
        return any(tag in lname for tag in wanted_arch)

    def _matches_plugin_zip(name: str) -> bool:
        lname = name.lower()
        return lname.endswith(".zip") and "provider-rs" in lname

    bin_asset = next((a for a in assets if _matches_binary(a["name"])), None)
    plugin_asset = next((a for a in assets if _matches_plugin_zip(a["name"])), None)
    if not bin_asset:
        print("      " + t("bgutil-pot: nenhum binário encontrado pra {alvo}", alvo=f"{os_tag}/{arch}"))
        return False
    if not plugin_asset:
        print("      " + t("bgutil-pot: plugin do yt-dlp (.zip) não encontrado no release"))
        return False

    new_bin = BGUTIL_POT_EXE.with_name("bgutil-pot.new")
    tmp_zip = CACHE_DIR / "_bgutil_plugin.zip"
    try:
        _download(bin_asset["browser_download_url"], new_bin, _asset_digest(bin_asset))
        new_bin.chmod(0o755)
        _download(plugin_asset["browser_download_url"], tmp_zip, _asset_digest(plugin_asset))
        BGUTIL_PLUGIN_DIR.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp_zip) as zf:
            zf.extractall(BGUTIL_PLUGIN_DIR)
        _disable_http_provider()
        os.replace(new_bin, BGUTIL_POT_EXE)  # troca atômica, por último
        return True
    except _DOWNLOAD_ERRORS as exc:
        print("      " + t("bgutil-pot: falha ao baixar/instalar -> {erro}", erro=exc))
        return False
    finally:
        tmp_zip.unlink(missing_ok=True)
        new_bin.unlink(missing_ok=True)


def update_bgutil_pot() -> UpdateResult:
    _remove_old_pot_package()  # sempre limpa o plugin antigo (TypeScript)
    result = _github_sync("bgutil_pot", BGUTIL_POT_REPO_API, installed=has_bgutil_pot(), install=_install_bgutil_pot)
    if has_bgutil_pot():
        _disable_http_provider()  # cobre instalações feitas por versões antigas do instalador
    return result


# ----------------------------------------------------------------
# AtomicParsley — usado pelo EmbedThumbnail do yt-dlp em mp4/m4a/mov.
# Sem ele (e sem mutagen), o yt-dlp cai pro método via ffmpeg, que funciona
# mas às vezes a capa não aparece como "cover" em alguns players (ver aviso
# no próprio código do yt-dlp). Preferimos AtomicParsley > ffmpeg.
# ----------------------------------------------------------------
def has_atomicparsley() -> bool:
    return ATOMICPARSLEY_EXE.exists() or bool(_which("AtomicParsley")) or bool(_which("atomicparsley"))


def _install_atomicparsley(release: dict) -> bool:
    zip_name = "AtomicParsleyLinux.zip"
    asset = next((a for a in release.get("assets", []) if a["name"] == zip_name), None)
    if not asset:
        print("      " + t("AtomicParsley: {arquivo} não encontrado no release mais recente", arquivo=zip_name))
        return False

    tmp_zip = CACHE_DIR / "_atomicparsley.zip"
    new_exe = ATOMICPARSLEY_EXE.with_name("AtomicParsley.new")
    try:
        _download(asset["browser_download_url"], tmp_zip, _asset_digest(asset))
        if not _extract_zip_member(tmp_zip, "AtomicParsley", new_exe):
            return False
        new_exe.chmod(0o755)
        os.replace(new_exe, ATOMICPARSLEY_EXE)
        return True
    except _DOWNLOAD_ERRORS as exc:
        print("      " + t("AtomicParsley: falha ao baixar/extrair -> {erro}", erro=exc))
        return False
    finally:
        tmp_zip.unlink(missing_ok=True)
        new_exe.unlink(missing_ok=True)


def update_atomicparsley() -> UpdateResult:
    return _github_sync(
        "atomicparsley", ATOMICPARSLEY_REPO_API, installed=ATOMICPARSLEY_EXE.exists(),
        install=_install_atomicparsley,
        system_copy=bool(_which("AtomicParsley") or _which("atomicparsley")),
    )


# ----------------------------------------------------------------
# Execução das atualizações
# ----------------------------------------------------------------
# Pacotes Python: se algum mudar, o programa precisa reiniciar (o yt-dlp antigo já
# está carregado na memória) — ver main.check_updates.
PIP_STEPS: list[tuple[str, Callable[[], UpdateResult]]] = [
    ("yt-dlp", update_ytdlp),
    ("mutagen", update_mutagen),
    ("curl_cffi (impersonate)", update_curl_cffi),
]
TOOL_STEPS: list[tuple[str, Callable[[], UpdateResult]]] = [
    ("pacotes do sistema (apt)", update_system_tools),
    ("deno", update_deno),
    ("PO Token (bgutil-pot)", update_bgutil_pot),
    ("AtomicParsley", update_atomicparsley),
]


def run_updates(
    steps: list[tuple[str, Callable[[], UpdateResult]]],
    report: Callable[[str, UpdateResult], None] | None = None,
) -> bool:
    """Roda cada passo e avisa o resultado via `report`. Devolve True se algo mudou."""
    changed = False
    for label, fn in steps:
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001 — um passo que falha não pode impedir os demais
            result = UpdateResult(False, t("erro inesperado: {erro}", erro=exc))
        if report:
            report(label, result)
        changed = changed or result.changed
    invalidate_cache()
    return changed


# ----------------------------------------------------------------
# Versões instaladas (painel do menu)
# ----------------------------------------------------------------
def _bin_version(path_or_name: str, version_flag: str = "--version") -> str | None:
    try:
        out = subprocess.run(
            [path_or_name, version_flag], capture_output=True, text=True, timeout=10,
            env={**os.environ, "LC_ALL": "C", "LANGUAGE": "C"},
        )
        return (out.stdout or out.stderr).strip().splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def _collect_tool_versions() -> dict[str, str | None]:
    import yt_dlp

    versions: dict[str, str | None] = {}
    versions["yt-dlp"] = getattr(yt_dlp.version, "__version__", None)

    ffmpeg_path = _which("ffmpeg")
    versions["ffmpeg"] = _bin_version(ffmpeg_path) if ffmpeg_path else None

    wget_path = _which("wget")
    versions["wget"] = _bin_version(wget_path) if wget_path else None

    deno_path = str(DENO_EXE) if DENO_EXE.exists() else (_which("deno") or "")
    versions["deno"] = _bin_version(deno_path) if deno_path else None

    if has_bgutil_pot():
        versions["pot_provider"] = _bin_version(str(BGUTIL_POT_EXE)) or "instalado"
    else:
        versions["pot_provider"] = None

    cffi = _pkg_version("curl_cffi")
    versions["curl_cffi"] = f"{cffi} {t('incompatível')}" if cffi and not has_impersonate() else cffi
    versions["atomicparsley"] = "instalado" if has_atomicparsley() else None
    versions["thumbnailer"] = "instalado" if all(_dpkg_installed(p) for p in _THUMBNAIL_PACKAGES) else None
    versions["av1"] = "instalado" if _dpkg_installed("gstreamer1.0-libav") else None
    mediainfo = _which("mediainfo")
    versions["mediainfo"] = (_bin_version(mediainfo, "--Version") or "instalado") if mediainfo else None
    aria2 = _which("aria2c")
    versions["aria2"] = _bin_version(aria2) if aria2 else None
    versions["mutagen"] = _pkg_version("mutagen")

    return versions


def get_tool_versions(refresh: bool = False) -> dict[str, str | None]:
    """Versões/labels das ferramentas usadas (em cache; `refresh=True` força reler)."""
    return _cached("tool_versions", 300, _collect_tool_versions, refresh)


def _impersonate_usable() -> bool:
    try:
        importlib.import_module("yt_dlp.networking._curlcffi")   # ImportError se o curl_cffi faltar ou for versão não aceita
        return True
    except Exception:
        return False


def has_impersonate() -> bool:
    """curl_cffi instalado E aceito pelo yt-dlp (só ter o módulo não basta: versão fora da faixa = alvo indisponível)."""
    return bool(_cached("impersonate", 300, _impersonate_usable))


def has_deno() -> bool:
    return DENO_EXE.exists() or bool(_which("deno"))


def _check_firefox_login() -> tuple[bool, str]:
    try:
        import yt_dlp.cookies as ck
        jar = ck.extract_cookies_from_browser("firefox")
    except FileNotFoundError:
        return False, t("Firefox não encontrado neste PC")
    except Exception as exc:  # noqa: BLE001 — sonda de status: qualquer falha do yt-dlp vira "OFF", nunca derruba o menu
        return False, t("não foi possível ler os cookies do Firefox ({erro})", erro=exc)

    domains = {c.domain.lstrip(".") for c in jar}
    has_youtube = any(d.endswith("youtube.com") or d.endswith("google.com") for d in domains)
    has_tiktok = any(d.endswith("tiktok.com") for d in domains)

    if has_youtube and has_tiktok:
        return True, t("Firefox logado no YouTube e no TikTok")
    if has_youtube:
        return False, t("Firefox logado só no YouTube — falta logar no TikTok também")
    if has_tiktok:
        return False, t("Firefox logado só no TikTok — falta logar no YouTube também")
    return False, t("Firefox instalado, mas sem login no YouTube nem no TikTok")


def check_firefox_youtube_tiktok_login(refresh: bool = False) -> tuple[bool, str]:
    """Verifica de verdade (não só se o cookies.sqlite existe) se o Firefox
    tem sessão logada no YouTube e no TikTok — é isso que garante a redução
    de bloqueio, não só ter o navegador instalado. Em cache por 30 s
    (`refresh=True` força reler).
    """
    return _cached("firefox_login", 30, _check_firefox_login, refresh)


def has_firefox_cookies() -> bool:
    """Atalho booleano de check_firefox_youtube_tiktok_login()."""
    ok, _ = check_firefox_youtube_tiktok_login()
    return ok
