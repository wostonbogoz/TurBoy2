"""Gerenciamento de configuração do TurBoy2."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from audio_languages import normalize_list
from i18n import normalize
from paths import CONFIG_DIR

CONFIG_FILE = CONFIG_DIR / "turboy2-config.json"


def _default_root() -> str:
    return str(Path.home() / "Downloads")


@dataclass
class Config:
    RootPath: str = field(default_factory=_default_root)
    AppMode: str = "Download"             # "Download" | "Converter"
    AudioLanguages: list[str] = field(default_factory=list)  # Vídeo: dublagens além da original, em ordem
    Subtitles: bool = False               # Vídeo: embute legendas no MKV (OFF por padrão)
    SubtitleLanguages: list[str] = field(default_factory=list)  # idiomas das legendas, em ordem
    Language: str = "en-US"               # "en-US" | "pt-BR"
    MaxResolution: str = "1080"
    MaxFPS: str = "60"
    DownloadMode: str = "Video"          # Video | Audio Original | MP3 | Site
    MP3_Hz: str = "48000"
    MP3_Bitrate: str = "320"
    MP3_Normalize: bool = True
    FileSystem: bool = True
    UseChannel: bool = True
    UseIndex: bool = False
    UseDate: bool = True
    UseSeparator: bool = True
    KeepEmojis: bool = False
    UseBrackets: bool = False
    EmbedMetadata: bool = True
    EmbedThumbnail: bool = True
    SiteRecursive: bool = True
    SiteBackup: bool = True
    SiteMaxDepth: int = 5
    SiteMaxPages: int = 200
    RetryOnFail: int = 3
    AntiBlock_Impersonate: str = "Chrome"
    AntiBlock_GeoBypass: str = "US"
    AntiBlock_Sleep: int = 5              # base das pausas (s); 0 = SEM pausa (risco alto de bloqueio)
    AntiBlock_MaxPerHour: int = 0         # teto de downloads por hora (0 = sem teto)
    AntiBlock_Proxy: str = ""
    AntiBlock_UseDeno: bool = True
    AntiBlock_UsePOT: bool = True
    AntiBlock_UseCookies: bool = True   # ON = usa cookies do Firefox (se logado) pro YouTube/TikTok
    AntiBlock_PlayerClient: str = "Auto"      # Auto | default | android | ios | web | tv


RES_OPTIONS = ["Maximo", "4320", "2160", "1440", "1080", "720", "480", "360"]
FPS_OPTIONS = ["Maximo", "60", "30", "24"]
AUDIO_HZ_OPTIONS = ["Padrao", "48000", "44100", "22050"]
AUDIO_BR_OPTIONS = ["Padrao", "320", "256", "192", "128", "96", "64"]
GEO_OPTIONS = ["OFF", "Brasil", "US", "UK", "Germany", "Japan", "Canada", "Australia"]
# Código ISO 3166-1 alpha-2 que o yt-dlp espera em geo_bypass_country (o nome cortado em 2 letras errava
# Germany->GE, Japan->JA, UK->UK).
GEO_CODES = {"Brasil": "BR", "US": "US", "UK": "GB", "Germany": "DE", "Japan": "JP", "Canada": "CA", "Australia": "AU"}
IMPERSONATE_OPTIONS = ["None", "Chrome", "Edge", "Safari"]
PLAYER_CLIENT_OPTIONS = ["Auto", "default", "android", "ios", "web", "tv"]


def load_config() -> Config:
    defaults = Config()
    if not CONFIG_FILE.exists():
        return defaults
    try:
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return defaults

    merged = asdict(defaults)
    changed = False
    for key in merged:
        if key in raw:
            merged[key] = raw[key]
        else:
            changed = True
    merged["Language"] = normalize(merged["Language"])
    merged["AudioLanguages"] = normalize_list(merged["AudioLanguages"])
    merged["SubtitleLanguages"] = normalize_list(merged["SubtitleLanguages"])
    cfg = Config(**merged)
    if changed:
        save_config(cfg)
    return cfg


def save_config(cfg: Config) -> None:
    CONFIG_FILE.write_text(
        json.dumps(asdict(cfg), indent=2, ensure_ascii=False), encoding="utf-8"
    )
