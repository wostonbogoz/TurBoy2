"""Bootstrap Linux — roda ANTES de qualquer import de biblioteca externa.

Só usa a biblioteca padrão. Na primeira execução:
  1. instala via apt o que faltar (python3-venv, ffmpeg, wget) — pede a senha do sudo;
  2. cria o ambiente virtual .venv ao lado do main.py;
  3. relança o programa dentro do .venv;
  4. dentro do .venv, instala o requirements.txt (só reinstala se o arquivo mudar).
Nas execuções seguintes, só relança no .venv (instantâneo).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import contextlib

from i18n import t
from paths import DATA_DIR, PACKAGED, STATE_DIR

ROOT = Path(__file__).resolve().parent
VENV = DATA_DIR / "venv"
VENV_PY = VENV / "bin" / "python"
REQUIREMENTS = ROOT / "requirements.txt"
STAMP = VENV / ".requirements.sha256"
SHORTCUT_NAME = "turboy2"
_SHORTCUT_MARK = "# TurBoy2 launcher"
GLOBAL_BIN = Path("/usr/local/bin")  # já está no PATH de qualquer terminal (não depende de login/.bashrc)
_LEGACY_NAME = "clidownconvert"  # nome antigo do comando (versões até v57)
_LEGACY_MARK = "# CLIDownConvert launcher"
_LEGACY_STAMP = STATE_DIR / "legacy_cmd_tentativa"  # sudo negado: não pergunta de novo por 24h
_GLOBAL_STAMP = STATE_DIR / "global_cmd_tentativa"  # sudo negado/falhou: não pergunta de novo por 24h
_ENV_FLAG = "TURBOY2_BOOTSTRAPPED"
_INSTALLED_ENV = "TURBOY2_INSTALLED_NOW"  # {"apt": [...], "pip": [...]} instalado NESTA execução (sobrevive ao relançamento no .venv)


def _note_installed(kind: str, items: list[str]) -> None:
    try:
        data = json.loads(os.environ.get(_INSTALLED_ENV) or "{}")
    except ValueError:
        data = {}
    data.setdefault(kind, []).extend(i for i in items if i not in data.get(kind, []))
    os.environ[_INSTALLED_ENV] = json.dumps(data)


def installed_now() -> dict[str, list[str]]:
    """O que a preparação inicial instalou nesta execução: {"apt": [...], "pip": [...]} (vazio = nada)."""
    try:
        data = json.loads(os.environ.get(_INSTALLED_ENV) or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _requirement_names() -> list[str]:
    names = []
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            names.append(re.split(r"[\[<>=!~ ;]", line, 1)[0])
    return names


def _die(msg: str) -> None:
    print("\n  " + t("ERRO: {msg}", msg=msg))
    sys.exit(1)


def _in_project_venv() -> bool:
    return Path(sys.prefix).resolve() == VENV.resolve()


def _apt_install(packages: list[str]) -> bool:
    """apt visível (sem esconder a saída) para o pedido de senha do sudo aparecer.

    Existe separado do _apt_install de tools.py de propósito: o bootstrap roda ANTES do .venv,
    só com a biblioteca padrão, e tools.py importa `requests` (externa) — não dá pra reutilizá-lo aqui."""
    if not packages:
        return True
    print("  " + t("Instalando pacotes do sistema (pede a senha do sudo): {pacotes}", pacotes=" ".join(packages)))
    cmd = ["apt-get", "install", "-y", *packages]
    if os.geteuid() != 0:
        cmd = ["sudo", *cmd]
    try:
        return subprocess.run(cmd).returncode == 0
    except FileNotFoundError:
        return False


def _system_packages_missing() -> list[str]:
    missing = []
    if importlib.util.find_spec("ensurepip") is None or importlib.util.find_spec("venv") is None:
        missing.append("python3-venv")
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        missing.append("ffmpeg")
    if not shutil.which("wget"):
        missing.append("wget")
    return missing


def _create_venv() -> None:
    print("  " + t("Criando ambiente virtual (.venv)..."))
    result = subprocess.run([sys.executable, "-m", "venv", str(VENV)])
    if result.returncode != 0 or not VENV_PY.exists():
        shutil.rmtree(VENV, ignore_errors=True)
        _die(t("não consegui criar o .venv. Rode: sudo apt install python3-venv  e tente de novo."))


def _requirements_hash() -> str:
    return hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()


def _install_requirements() -> None:
    current = _requirements_hash()
    try:
        if STAMP.read_text().strip() == current:
            return
    except OSError:
        pass
    print("  " + t("Instalando bibliotecas Python (primeira execução, pode demorar)..."))
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
         "-r", str(REQUIREMENTS)]
    )
    if result.returncode != 0:
        _die(t("falha ao instalar o requirements.txt (veja a mensagem do pip acima)."))
    STAMP.write_text(current)
    _note_installed("pip", _requirement_names())


def ensure() -> None:
    if not sys.platform.startswith("linux"):
        _die(t("o TurBoy2 agora roda somente no Linux."))

    if _in_project_venv():
        _install_requirements()
        return

    if os.environ.get(_ENV_FLAG):
        _die(t("não consegui entrar no .venv do projeto (relançamento falhou)."))

    missing = _system_packages_missing()
    if missing and PACKAGED:  # o .deb declara essas dependências: faltando, é pacote quebrado (nada de apt aqui)
        _die(t("faltam pacotes do sistema ({pacotes}). Rode: sudo apt install --reinstall turboy2", pacotes=" ".join(missing)))
    if missing and _apt_install(missing):
        _note_installed("apt", missing)
    elif missing:
        if "python3-venv" in missing:
            _die(t("não consegui instalar o python3-venv. Rode: sudo apt install python3-venv"))
        print("  " + t("AVISO: pacotes do sistema não instalados (ffmpeg/wget). Instale depois com: sudo apt install ffmpeg wget"))

    if not VENV_PY.exists():
        _create_venv()

    os.environ[_ENV_FLAG] = "1"
    os.execv(str(VENV_PY), [str(VENV_PY), str(ROOT / "main.py"), *sys.argv[1:]])


def _write_launcher(target: Path, content: str) -> str:
    """Grava o atalho em ~/.local/bin. Devolve "igual" (nada mudou), "criado" (novo/atualizado) ou
    "erro" (já mostrou o aviso). Nunca sobrescreve arquivo que não seja nosso (sem a marca)."""
    try:
        if target.exists():
            current = target.read_text(encoding="utf-8", errors="replace")
            if current == content:
                return "igual"
            if _SHORTCUT_MARK not in current:
                print("  " + t("AVISO: {alvo} já existe e não é do TurBoy2 — comando não criado.", alvo=target))
                return "erro"
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{SHORTCUT_NAME}.tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.chmod(0o755)
        os.replace(tmp, target)
    except OSError as exc:
        print("  " + t("AVISO: não consegui criar o comando `{cmd}` ({erro}).", cmd=SHORTCUT_NAME, erro=exc))
        return "erro"
    return "criado"


def _ensure_global_link(target: Path) -> bool:
    """Link /usr/local/bin/turboy2 -> atalho de ~/.local/bin: funciona na hora, em qualquer
    terminal. Pede a senha do sudo uma única vez; as versões novas só reescrevem o atalho de
    ~/.local/bin (o link continua valendo). Nunca toca num arquivo que não seja nosso."""
    link = GLOBAL_BIN / SHORTCUT_NAME
    try:
        if link.is_symlink():
            if os.readlink(link) == str(target):
                return True
            if link.exists() and _SHORTCUT_MARK not in link.read_text(encoding="utf-8", errors="replace"):
                print("  " + t("AVISO: {alvo} já existe e não é do TurBoy2 — comando global não criado.", alvo=link))
                return False
        elif link.exists():
            print("  " + t("AVISO: {alvo} já existe e não é do TurBoy2 — comando global não criado.", alvo=link))
            return False
        if time.time() - _GLOBAL_STAMP.stat().st_mtime < 24 * 3600:
            return False  # tentativa recente falhou/foi negada
    except FileNotFoundError:
        pass  # sem marca de tentativa recente
    except OSError:
        return False
    print("  " + t("Criando o comando global `{cmd}` (pede a senha do sudo uma única vez)...", cmd=SHORTCUT_NAME))
    cmd = ["ln", "-sfn", str(target), str(link)]
    if os.geteuid() != 0:
        cmd = ["sudo", *cmd]
    try:
        ok = subprocess.run(cmd).returncode == 0
    except FileNotFoundError:
        ok = False
    if ok:
        _GLOBAL_STAMP.unlink(missing_ok=True)
        print("  " + t("Comando global pronto: {alvo}", alvo=link))
        return True
    with contextlib.suppress(OSError):
        _GLOBAL_STAMP.write_text(str(time.time()))
    print("  " + t("AVISO: comando global não criado; volto a tentar em 24h. Enquanto isso use: {alvo}", alvo=target))
    return False


def _remove_legacy_shortcut() -> None:
    """Apaga o comando antigo `clidownconvert` (só se for nosso: tem a marca antiga). O link global
    em /usr/local/bin pode pedir sudo (1x; se negado, tenta de novo só em 24h)."""
    user_file = Path.home() / ".local" / "bin" / _LEGACY_NAME
    try:
        if user_file.is_file() and _LEGACY_MARK in user_file.read_text(encoding="utf-8", errors="replace"):
            user_file.unlink()
    except OSError:
        pass
    link = GLOBAL_BIN / _LEGACY_NAME
    try:
        if not link.is_symlink() or _LEGACY_NAME not in os.readlink(link):
            return  # não existe, ou não é o nosso link
        try:
            link.unlink()
            return
        except PermissionError:
            pass
        if time.time() - _LEGACY_STAMP.stat().st_mtime < 24 * 3600:
            return
    except FileNotFoundError:
        pass  # sem marca de tentativa recente
    except OSError:
        return
    cmd = ["rm", "-f", str(link)]
    if os.geteuid() != 0:
        cmd = ["sudo", *cmd]
    try:
        ok = subprocess.run(cmd).returncode == 0
    except FileNotFoundError:
        ok = False
    if ok:
        _LEGACY_STAMP.unlink(missing_ok=True)
        return
    with contextlib.suppress(OSError):
        _LEGACY_STAMP.write_text(str(time.time()))


_MENU_MARK = "# TurBoy2 menu entry"
_ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def _copy_if_different(src: Path, dst: Path) -> bool:
    """Copia o arquivo só se o destino não existir ou for diferente. True = gravou algo."""
    data = src.read_bytes()
    if dst.is_file() and dst.read_bytes() == data:
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return True


def ensure_menu_entry(launcher: Path) -> None:
    """Instalação pelo código: coloca o TurBoy2 no menu de aplicativos do Ubuntu (atalho .desktop +
    ícones em ~/.local/share, só do usuário, sem sudo). Usa os arquivos de packaging/ desta pasta.
    Silencioso quando nada muda; nunca derruba o programa. Não toca num .desktop que não seja nosso."""
    src_desktop = ROOT / "packaging" / "turboy2.desktop"
    icons_src = ROOT / "packaging" / "icons"
    if not src_desktop.is_file() or not icons_src.is_dir():
        return
    share = Path.home() / ".local" / "share"
    desktop = share / "applications" / "turboy2.desktop"
    try:
        lines = []
        for line in src_desktop.read_text(encoding="utf-8").splitlines():
            if line.startswith("Exec="):
                line = f'Exec="{launcher}"'
            lines.append(line)
        content = f"{_MENU_MARK} (gerado automaticamente; não edite)\n" + "\n".join(lines) + "\n"
        if desktop.is_file():
            current = desktop.read_text(encoding="utf-8", errors="replace")
            if _MENU_MARK not in current:
                return  # arquivo do usuário/outro pacote: não mexe
        else:
            current = ""
        changed = current != content
        if changed:
            desktop.parent.mkdir(parents=True, exist_ok=True)
            desktop.write_text(content, encoding="utf-8")
        hicolor = share / "icons" / "hicolor"
        for n in _ICON_SIZES:
            icon = icons_src / f"turboy2_{n}.png"
            if icon.is_file():
                changed |= _copy_if_different(icon, hicolor / f"{n}x{n}" / "apps" / "turboy2.png")
        svg = icons_src / "turboy2.svg"
        if svg.is_file():
            changed |= _copy_if_different(svg, hicolor / "scalable" / "apps" / "turboy2.svg")
        if changed:
            for cmd in (["update-desktop-database", "-q", str(desktop.parent)],
                        ["gtk-update-icon-cache", "-q", "-f", "-t", str(hicolor)]):
                with contextlib.suppress(OSError, subprocess.SubprocessError):
                    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            print("  " + t("Ícone do TurBoy2 adicionado ao menu de aplicativos."))
    except OSError:
        pass  # menu é um extra: nunca impede o uso do programa


def ensure_shortcut() -> None:
    """Deixa o programa chamável de qualquer pasta: cria (ou atualiza) o atalho `turboy2` em
    ~/.local/bin apontando para o main.py desta pasta e um link global em /usr/local/bin (sudo 1x).
    Automático e silencioso quando nada muda. Rodar uma versão nova religa o comando nela. Nunca
    derruba o programa se não conseguir gravar."""
    if PACKAGED:  # o comando `turboy2` é do pacote (/usr/bin/turboy2)
        return
    bin_dir = Path.home() / ".local" / "bin"
    target = bin_dir / SHORTCUT_NAME
    content = (
        "#!/bin/sh\n"
        f"{_SHORTCUT_MARK} (gerado automaticamente; não edite)\n"
        f"exec python3 {shlex.quote(str(ROOT / 'main.py'))} \"$@\"\n"
    )
    _remove_legacy_shortcut()
    status = _write_launcher(target, content)
    if status == "erro":
        return
    if status == "criado":
        print("  " + t("Comando `{cmd}` pronto: {alvo}", cmd=SHORTCUT_NAME, alvo=target))
    ensure_menu_entry(target)
    if not _ensure_global_link(target) and status == "criado" and str(bin_dir) not in os.environ.get("PATH", "").split(os.pathsep):
        print("  " + t("Para usá-lo de qualquer pasta sem o caminho completo: faça logout/login (ou rode: source ~/.profile)."))
