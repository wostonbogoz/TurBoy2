"""Pastas do TurBoy2 (só biblioteca padrão: o bootstrap importa isto ANTES do .venv).

O código fica somente-leitura (APP_DIR, ex.: /usr/lib/turboy2 quando instalado pelo .deb); tudo o
que o programa grava vai para as pastas padrão do usuário (XDG):

  CONFIG_DIR  ~/.config/turboy2        turboy2-config.json
  DATA_DIR    ~/.local/share/turboy2   venv/, bin/ (bgutil-pot, AtomicParsley), tool_versions.json
  STATE_DIR   ~/.local/state/turboy2   tempos, estado anti-bloqueio, selos de checagem, crash.log
  CACHE_DIR   ~/.cache/turboy2         downloads temporários (zips)

PACKAGED = instalado pelo pacote .deb (arquivo `PACKAGED` ao lado do main.py): o apt cuida das
dependências do sistema e do comando `turboy2`, então o programa não mexe nisso.
"""
from __future__ import annotations

import contextlib
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PACKAGED = (APP_DIR / "PACKAGED").is_file()


def _xdg(env: str, fallback: str) -> Path:
    base = os.environ.get(env)
    return (Path(base) if base and os.path.isabs(base) else Path.home() / fallback) / "turboy2"


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config")
DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share")
STATE_DIR = _xdg("XDG_STATE_HOME", ".local/state")
CACHE_DIR = _xdg("XDG_CACHE_HOME", ".cache")
BIN_DIR = DATA_DIR / "bin"
VENV_DIR = DATA_DIR / "venv"

for _d in (CONFIG_DIR, DATA_DIR, STATE_DIR, CACHE_DIR, BIN_DIR):
    with contextlib.suppress(OSError):
        _d.mkdir(parents=True, exist_ok=True)

# Onde cada arquivo ficava até a v74 (ao lado do main.py) -> onde fica agora. Migração única, sem perder dados.
_MIGRATE = {
    "turboy2-config.json": CONFIG_DIR / "turboy2-config.json",
    "clidown-config.json": CONFIG_DIR / "turboy2-config.json",      # v57 e anteriores
    "turboy2-tempos.json": STATE_DIR / "turboy2-tempos.json",
    "clidown-tempos.json": STATE_DIR / "turboy2-tempos.json",       # v57 e anteriores
    ".antiblock_state.json": STATE_DIR / "antiblock_state.json",
    ".tool_versions.json": DATA_DIR / "tool_versions.json",
    ".update_stamp": STATE_DIR / "update_stamp",
    ".apt_update_stamp": STATE_DIR / "apt_update_stamp",
    "bgutil-pot": BIN_DIR / "bgutil-pot",
    "AtomicParsley": BIN_DIR / "AtomicParsley",
}


def migrate_old_files() -> None:
    """Move os arquivos da pasta do código (versões até v74) para as pastas novas, se ainda não existem lá."""
    for old_name, new in _MIGRATE.items():
        old = APP_DIR / old_name
        with contextlib.suppress(OSError):
            if old.is_file() and not new.exists():
                old.replace(new)


migrate_old_files()
