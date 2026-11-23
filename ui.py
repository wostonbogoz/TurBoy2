"""Menus e prompts do TurBoy2."""
from __future__ import annotations

import os
import re
import sys

from colorama import init as colorama_init

import textfmt
from colors import CYAN, GRAY, GREEN, ORANGE, PURPLE, RED, RESET, WHITE
import audio_languages
from i18n import LANGUAGES, language_label, set_language, t
from config import (
    AUDIO_BR_OPTIONS,
    AUDIO_HZ_OPTIONS,
    Config,
    FPS_OPTIONS,
    GEO_OPTIONS,
    IMPERSONATE_OPTIONS,
    PLAYER_CLIENT_OPTIONS,
    RES_OPTIONS,
    save_config,
)

colorama_init(autoreset=True)

C_TITLE = WHITE    # títulos e texto principal
C_DIM = GRAY       # rótulos e itens inativos
C_KEY = CYAN       # atalhos [1] [2] e molduras
C_INFO = ORANGE    # valores de configuração / em andamento
C_WARN = ORANGE    # avisos
C_OK = GREEN
C_OFF = RED
C_SEP = GRAY       # separador de campos nos menus

YES_KEYS = ("S", "Y")  # sim: S (pt-BR) ou Y (en-US) — aceitos nos dois idiomas
_KEY_RE = re.compile(r"^(\s*)\[(\w)\]")


def back_line() -> str:
    return f"{C_KEY}[X]{RESET}  {C_DIM}{textfmt.BACK} {t('Voltar')}{RESET}"


def _labels_width(names: list[str], gap: int) -> int:
    """Largura da coluna de rótulos alinhados: o maior texto traduzido + `gap` espaços."""
    return max(textfmt.width(t(n)) for n in names) + gap


def _row(shortcut: str, icon: str, name: str, width: int) -> str:
    """'[1]  📁 Pasta      : ' — rótulo traduzido e alinhado em `width` células."""
    return f"[{shortcut}]  {icon} {textfmt.pad(t(name), width)}: "


def sep(tight: bool = False) -> str:
    """Separador padrão '│' cinza entre campos de uma mesma linha (`tight`: 1 espaço de cada lado em vez de 2)."""
    return f" {C_SEP}│{RESET} " if tight else f"  {C_SEP}│{RESET}  "


def key(label: str) -> str:
    """Rótulo de menu: o atalho '[N]' fica ciano e o resto cinza."""
    match = _KEY_RE.match(label)
    if not match:
        return f"{C_DIM}{label}{RESET}"
    return f"{match.group(1)}{C_KEY}[{match.group(2)}]{RESET}{C_DIM}{label[match.end():]}{RESET}"


def orange_join(parts: list[str]) -> str:
    """Junta valores em laranja (C_INFO) usando o separador branco padrão entre eles."""
    return sep().join(f"{C_INFO}{p}{RESET}" for p in parts)


def _read_byte_ready(fd: int, timeout: float) -> bytes:
    """Próximo byte do terminal se chegar dentro de `timeout` s (b"" se não vier)."""
    import select

    if select.select([fd], [], [], timeout)[0]:
        return os.read(fd, 1)
    return b""


def _read_char(timeout: float | None = None) -> str:
    """Lê 1 tecla do terminal sem esperar por Enter. Setas/teclas de função (sequências ESC...) são
    ignoradas por inteiro (não viram "opções" soltas). Com `timeout`, devolve "" se nada for digitado."""
    import io as io_module
    import termios
    import tty

    try:
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
    except (termios.error, OSError, ValueError, io_module.UnsupportedOperation):
        # stdin não é um terminal interativo (ex: redirecionado) — cai pro input() padrão
        line = input()
        return line[:1] if line else "\r"
    try:
        tty.setcbreak(fd)  # mantém Ctrl+C funcionando (ao contrário de setraw)
        while True:
            raw = _read_byte_ready(fd, timeout) if timeout is not None else os.read(fd, 1)
            if not raw:
                return ""
            if raw == b"\x1b":
                seq = b""
                while (nxt := _read_byte_ready(fd, 0.05)):
                    seq += nxt
                if seq:
                    continue  # seta/tecla de função: descarta e espera a próxima tecla
                break  # ESC puro
            if raw[0] >= 0xC0:  # início de caractere UTF-8 multibyte: completa os bytes restantes
                raw += os.read(fd, 3 if raw[0] >= 0xF0 else 2 if raw[0] >= 0xE0 else 1)
            break
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    ch = raw.decode("utf-8", errors="ignore")
    if ch == "\x03":
        raise KeyboardInterrupt
    return ch


def read_menu_key(prompt: str | None = None) -> str:
    """Mostra o prompt e lê 1 tecla — a opção é ativada na hora, sem precisar de Enter."""
    print(prompt if prompt is not None else f"  {t('Opção')}: ", end="", flush=True)
    ch = _read_char()
    print(ch if ch not in ("\r", "\n", "") else "")
    if ch in ("\r", "\n"):
        return ""
    return ch.upper()


def pause_msg() -> str:
    return f"  [{t('Pressione qualquer tecla para continuar')}]"


def pause(msg: str | None = None) -> None:
    """Pausa aguardando 1 tecla qualquer (sem precisar de Enter)."""
    print(msg if msg is not None else pause_msg(), end="", flush=True)
    _read_char()
    print()


def field(label: str, value) -> str:
    """Rótulo cinza + valor laranja. Ex: 'Ytdlp: ' (cinza) + '[1.2.3]' (laranja)."""
    return f"{key(label)}{C_INFO}{value}{RESET}"


def bool_token(value: bool) -> str:
    """Token ON/OFF colorido: verde quando ativo, vermelho quando não."""
    color = C_OK if value else C_OFF
    return f"{color}{'ON' if value else 'OFF'}{RESET}"


def field_bool(label: str, value: bool) -> str:
    """Rótulo cinza + valor ON/OFF colorido (verde/vermelho)."""
    return f"{key(label)}{bool_token(value)}"


def clear_screen() -> None:
    os.system("clear")


def print_header(subtitle: str = "", icon: str = textfmt.HOME) -> None:
    clear_screen()
    text = f"{textfmt.APP}{textfmt.BOLT} TurBoy2 {textfmt.BOLT}{textfmt.APP}  │  {icon} {subtitle}"
    inner = max(58, textfmt.width(text) + 4)
    print(f"{C_KEY}{'⣿' * (inner + 2)}")
    print(f"⣿  {C_TITLE}{textfmt.pad(text, inner - 2)}{C_KEY}⣿")
    print(f"{'⣿' * (inner + 2)}{RESET}\n")


def onoff_inline(label: str, value: bool, last: bool = False) -> None:
    """Item dentro de uma linha com vários campos separados por '│' (compacto).
    Não adiciona indentação própria — quem chama indenta 1x no início da linha.
    """
    lbl = f"{label}: " if label else ""
    print(field_bool(lbl, value), end="\n" if last else sep(tight=True))


def prompt_choice(title: str, options: list[str], current: str | None = None) -> int:
    print(f"\n  {textfmt.ASK} {C_TITLE}{title}{RESET}")
    for i, opt in enumerate(options, 1):
        marker = textfmt.HERE if opt == current else "  "
        color = C_OK if opt == current else C_TITLE
        print(f"  {marker} {C_KEY}[{i}]{RESET} {color}{t(opt)}{RESET}")
    print(f"     {back_line()}")
    while True:
        raw = read_menu_key(f"  {t('Escolha')}: ")
        if not raw or raw == "X":
            return -1
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return int(raw) - 1
        print(f"  {C_OFF}{textfmt.ERR} {t('Opção inválida.')}{RESET}")


def prompt_bool_menu(label: str, current: bool) -> bool:
    status = "ON" if current else "OFF"
    color = C_OK if current else C_OFF
    print(f"\n  {textfmt.ASK} {C_TITLE}{label}{RESET}  {C_DIM}[{color}{status}{RESET}{C_DIM}]{RESET}")
    print(f"  {C_KEY}[1]{RESET} {C_OK}{t('Ativar')}{RESET}   {C_KEY}[2]{RESET} {C_OFF}{t('Desativar')}{RESET}   {back_line()}")
    r = read_menu_key(f"  {t('Escolha')}: ")
    if r == "1":
        return True
    if r == "2":
        return False
    return current


def prompt_path(label: str, current: str) -> str:
    print(f"\n  {textfmt.FOLDER} {C_TITLE}{label}{RESET}")
    print(f"  {C_DIM}{t('Atual')}: {C_INFO}{current}{RESET}")
    r = input(f"  {t('Novo caminho (Enter mantém)')}: ").strip()
    return r if r else current


def prompt_int(label: str, current: int) -> int:
    r = input(f"  {label} [{current}]: ").strip()
    if r.isdigit():
        return int(r)
    return current


_URL_RE = re.compile(r"https?://[^\s\"'<>]+")


def extract_url(line: str) -> str | None:
    """Primeira URL http(s) da linha (None se não tiver) — ignora texto em volta e linhas sem link."""
    match = _URL_RE.search(line)
    return match.group(0).rstrip(".,;)") if match else None


def prompt_links_with_dates(is_single_fn) -> list[tuple[str, str | None]] | None:
    """Coleta URLs uma a uma. Após cada playlist/canal, pergunta filtro de data.
    Retorna [(url, date_filter|None), ...] ou None se o usuário cancelar."""
    print(f"\n  {textfmt.LINK} {C_TITLE}{t('Digite as URLs uma por linha.')}{RESET}")
    print(f"  {C_DIM}{t('[Enter] em linha vazia = confirmar e iniciar │ [X] = voltar')}{RESET}\n")
    result: list[tuple[str, str | None]] = []
    while True:
        line = input("  URL: ").strip()
        if not line:
            break
        if line.lower() == "x":
            return None
        url = extract_url(line)
        if not url:
            continue
        # Detecta se é individual (sem filtro de data) ou playlist/canal
        if is_single_fn(url):
            result.append((url, None))
            print(f"  {C_DIM}  → {textfmt.VIDEO} {t('individual (sem filtro de data)')}{RESET}")
        else:
            print(f"  {C_DIM}  → {textfmt.GROUP} {t('playlist/canal detectado')}{RESET}")
            df = prompt_date_filter()
            result.append((url, df))
    return result


def prompt_desligar() -> bool:
    r = read_menu_key(f"  {C_WARN}{t('Desligar computador após downloads? [N]/S')}: {RESET}")
    return r in YES_KEYS


def prompt_date_filter() -> str | None:
    """Pergunta se quer filtrar por data. Retorna a data inicial (YYYYMMDD) ou None.
    Só vale a partir dela: nada anterior é baixado (nem nas atualizações futuras)."""
    from datetime import datetime, date

    r = read_menu_key(f"  {C_WARN}{t('Baixar só a partir de uma data? [N]/S')}: {RESET}")
    if r not in YES_KEYS:
        return None

    def _parse(raw: str) -> date | None:
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%Y%m%d"):
            try:
                return datetime.strptime(raw.strip(), fmt).date()
            except ValueError:
                continue
        return None

    while True:
        raw = input(f"  {C_WARN}{t('A partir de (DD/MM/AAAA)')}: {RESET}").strip()
        d_start = _parse(raw)
        if d_start:
            break
        print(f"  {C_OFF}{t('Data inválida. Use DD/MM/AAAA.')}{RESET}")

    print(f"  {C_DIM}{t('A partir de')} {C_INFO}{d_start.strftime('%d/%m/%Y')}{RESET}\n")
    return d_start.strftime("%Y%m%d")


# ------------------------------------------------------------------
# Bloco de status do menu principal (paridade com Show-MainMenu)
# ------------------------------------------------------------------
def _fmt_version(v: str | None) -> str:
    if not v:
        return f"{C_OFF}[OFF]{RESET}"
    short = t(v.strip().splitlines()[0]).split(" (")[0].rstrip(", ")[:24]  # "deno 2.9.8 (stable, release…)" -> "deno 2.9.8"
    return f"{C_INFO}[{short}]{RESET}"


def sleep_field(cfg: Config) -> str:
    """'Sleep: 5s' — em vermelho com aviso quando 0 (sem pausa entre downloads = risco alto de bloqueio)."""
    if cfg.AntiBlock_Sleep == 0:
        return f"{C_DIM}Sleep: {RESET}{C_OFF}0s {textfmt.WARN} {t('sem pausa')}{RESET}"
    return field("Sleep: ", f"{cfg.AntiBlock_Sleep}s")


def limit_field(cfg: Config) -> str:
    return field(f"{t('Teto/h')}: ", cfg.AntiBlock_MaxPerHour if cfg.AntiBlock_MaxPerHour else t("sem"))


def print_tools_status(cfg: Config) -> None:
    import tools

    v = tools.get_tool_versions()

    def row(*items: tuple[str, str]) -> str:
        return sep().join(f"{C_DIM}{t(name)}: {RESET}{_fmt_version(v[k])}" for name, k in items)

    icon = textfmt.TOOLS
    print(f"  {icon} " + row(("Ytdlp", "yt-dlp"), ("Ffmpeg/Ffprobe", "ffmpeg"), ("Wget", "wget")))
    print(f"  {icon} " + row(("Deno", "deno"), ("PO Token", "pot_provider"), ("Impersonate", "curl_cffi")))
    print(f"  {icon} " + row(("AtomicParsley", "atomicparsley"), ("Mutagen", "mutagen")))
    print(f"  {icon} " + row(("Miniaturas", "thumbnailer"), ("AV1", "av1"), ("Mediainfo", "mediainfo"), ("Aria2", "aria2")))
    print()


def print_mode_status(cfg: Config) -> None:
    """Linha logo abaixo do header: idioma ativo (bandeira + nome + sigla) e modo atual (Download/Converter)."""
    print(f"  {C_TITLE}{language_label()}{RESET}{sep(tight=True)}"
          f"{textfmt.SWITCH} {C_DIM}{t('Modo')}: {RESET}{C_OK}{t(cfg.AppMode)}{RESET}\n")


def _value(value: str) -> str:
    """Valor de configuração exibido: 'Maximo'/'Padrao'/'Brasil' são códigos internos — só o texto muda."""
    return t(value)


def print_config_summary(cfg: Config) -> None:
    print(f"  {textfmt.FOLDER} {field(t('Pasta') + ': ', cfg.RootPath)}\n")
    print(f"  🧱 {field_bool(t('Estrutura De Pastas') + ': ', cfg.FileSystem)}")
    print(f"  🎯 {field(t('Modo De Download') + ': ', _value(cfg.DownloadMode))}\n")

    tsep = sep(tight=True)
    print(f"  {textfmt.VIDEO} {field(t('Resolução Máxima') + ': ', _value(cfg.MaxResolution))}"
          f"{tsep}{field(t('FPS Máximo') + ': ', _value(cfg.MaxFPS))}"
          f"{tsep}{field(t('Trilhas De Áudio') + ': ', _audio_summary(cfg))}"
          f"{tsep}{_subs_field(cfg)}")
    norm_lbl = t("Volume Normalizado") if cfg.MP3_Normalize else t("Volume Não Normalizado")
    print(f"  {textfmt.AUDIO} {field('Hz: ', _value(cfg.MP3_Hz))}{tsep}{field('Br: ', f'{_value(cfg.MP3_Bitrate)}k')}"
          f"{tsep}{C_INFO}{norm_lbl}{RESET}")
    print(f"  {textfmt.SITE} {C_DIM}{t('Recursivo')}: {RESET}", end="")
    onoff_inline("", cfg.SiteRecursive)
    onoff_inline("Backup", cfg.SiteBackup, last=True)
    print()

    print(f"  {textfmt.FILE} {C_DIM}{t('Canal')}: {RESET}", end="")
    onoff_inline("", cfg.UseChannel)
    onoff_inline(t("Numeração"), cfg.UseIndex)
    onoff_inline(t("Data"), cfg.UseDate)
    onoff_inline(t("Separador"), cfg.UseSeparator)
    onoff_inline(t("Colchetes"), cfg.UseBrackets)
    onoff_inline("Meta", cfg.EmbedMetadata)
    onoff_inline(t("Capa"), cfg.EmbedThumbnail, last=True)
    print()

    import tools

    parts = []
    if tools.has_impersonate():
        parts.append(field("Impersonate: ", cfg.AntiBlock_Impersonate))
    parts.append(field("Geo: ", _value(cfg.AntiBlock_GeoBypass)))
    parts.append(sleep_field(cfg))
    if cfg.AntiBlock_MaxPerHour:
        parts.append(limit_field(cfg))
    parts.append(field_bool("Proxy: ", bool(cfg.AntiBlock_Proxy)))
    if tools.has_bgutil_pot():
        parts.append(field_bool("PO Token: ", cfg.AntiBlock_UsePOT))
    parts.append(field_bool("Cookies: ", cfg.AntiBlock_UseCookies))
    cookies_logged_in, _ = tools.check_firefox_youtube_tiktok_login()
    parts.append(field_bool("Firefox: ", cfg.AntiBlock_UseCookies and cookies_logged_in))
    if cfg.AntiBlock_PlayerClient != "Auto":
        parts.append(field("Player: ", cfg.AntiBlock_PlayerClient))
    print(f"  {textfmt.SHIELD} " + tsep.join(parts))
    print()


def render_main_menu(cfg: Config) -> None:
    print_header(t("Menu Principal"))
    print(f"  {textfmt.BOLT} {C_KEY}{t('Baixe tudo.')}{RESET} {PURPLE}{t('Sem bloqueios.')}{RESET} "
          f"{GREEN}{t('Sem corrupção.')}{RESET} {textfmt.BOLT}\n")
    print_mode_status(cfg)
    print_tools_status(cfg)
    print_config_summary(cfg)
    mode_on = C_OK if cfg.AppMode == "Download" else C_OFF
    conv_on = C_OK if cfg.AppMode == "Converter" else C_OFF
    print(f"  {C_KEY}[1]{RESET}  {textfmt.LINK} {C_TITLE}{t('Baixar URL')}{RESET}")
    print(f"  {C_KEY}[2]{RESET}  {textfmt.LIST} {C_TITLE}{t('Baixar Lista De URLs (.txt)')}{RESET}")
    print(f"  {C_KEY}[3]{RESET}  {textfmt.SWITCH} {mode_on}{t('Download')}{RESET} {C_SEP}│{RESET} {conv_on}{t('Converter')}{RESET}")
    print(f"  {C_KEY}[4]{RESET}  {textfmt.TOOLS} {C_TITLE}{t('Configurações')}{RESET}")
    print(f"  {C_KEY}[5]{RESET}  {textfmt.BOX} {C_TITLE}{t('Gerenciamento E Instalações')}{RESET}")
    print(f"  {C_KEY}[X]{RESET}  {textfmt.EXIT} {C_DIM}{t('Sair')}{RESET}\n")


# ------------------------------------------------------------------
# Menu de configurações (paridade com Show-ConfigMenu + submenus)
# ------------------------------------------------------------------
def _build_example_name(cfg: Config) -> str:
    o, c = ("[", "]") if cfg.UseBrackets else ("", "")
    sep = "_" if cfg.UseSeparator else ""
    prefix = ""
    if cfg.UseIndex:
        prefix += f"{o}1125{c}{sep}"
    if cfg.UseDate:
        prefix += f"{o}2024-03-15{c}{sep}"
    if cfg.UseChannel:
        prefix += f"{o}{t('Canal')}{c}{sep}"
    return f"{prefix}{o}{t('Titulo')}{c}.mkv"


def _pick_option(label: str, options: list[str], current: str) -> str | None:
    """Menu de escolha: devolve a opção escolhida, ou None se a pessoa cancelou."""
    idx = prompt_choice(label, options, current)
    return options[idx] if idx >= 0 else None


def _arquivo_summary(cfg: Config) -> str:
    """Resumo colorido das opções de nome de arquivo ligadas ('Nenhum' se todas desligadas)."""
    parts = []
    if cfg.UseIndex:
        parts.append(t("Numeração"))
    if cfg.UseDate:
        parts.append(t("Data"))
    if cfg.UseChannel:
        parts.append(t("Canal"))
    if cfg.KeepEmojis:
        parts.append("Emojis")
    if cfg.UseSeparator:
        parts.append(t("Separador"))
    if cfg.UseBrackets:
        parts.append(t("Colchetes"))
    if cfg.EmbedMetadata:
        parts.append("Meta")
    if cfg.EmbedThumbnail:
        parts.append(t("Capa"))
    return orange_join(parts) if parts else f"{C_INFO}{t('Nenhum')}{RESET}"


def _antibloqueio_groups(cfg: Config) -> tuple[list[str], list[str]]:
    """Resumo do Anti-Bloqueio em duas linhas (grupo 1: rede/ritmo; grupo 2: sessão/cookies)."""
    import tools

    group1 = []
    if tools.has_impersonate():
        group1.append(field("Impersonate: ", cfg.AntiBlock_Impersonate))
    group1.append(field("Geo: ", _value(cfg.AntiBlock_GeoBypass)))
    group1.append(sleep_field(cfg))
    if cfg.AntiBlock_MaxPerHour:
        group1.append(limit_field(cfg))
    group1.append(field_bool("Proxy: ", bool(cfg.AntiBlock_Proxy)))

    group2 = []
    if tools.has_bgutil_pot():
        group2.append(field_bool("PO Token: ", cfg.AntiBlock_UsePOT))
    group2.append(field_bool("Cookies: ", cfg.AntiBlock_UseCookies))
    if cfg.AntiBlock_PlayerClient != "Auto":
        group2.append(field("Player: ", cfg.AntiBlock_PlayerClient))
    cookies_logged_in, _ = tools.check_firefox_youtube_tiktok_login()
    group2.append(field_bool("Firefox: ", cfg.AntiBlock_UseCookies and cookies_logged_in))
    return group1, group2


def _render_config_menu(cfg: Config) -> None:
    print_header(t("Configurações"), "🔧")
    w = _labels_width(["Pasta", "Estrutura De Pastas", "Modo De Download", "Video", "MP3", "Site",
                       "Estrutura Dos Arquivos", "Anti-Bloqueio", "Idioma"], 2)
    norm_label = t("Volume Normalizado") if cfg.MP3_Normalize else t("Volume Não Normalizado")
    site_rec_lbl = t("Recursivo (Baixar site inteiro)") if cfg.SiteRecursive else t("Apenas página inicial")
    site_bak_lbl = t("Backup: Sim") if cfg.SiteBackup else t("Backup: Não")
    arq_sum = _arquivo_summary(cfg)

    print(f"  {field(_row('1', '📁', 'Pasta', w), cfg.RootPath)}")
    print(f"  {field_bool(_row('2', '🧱', 'Estrutura De Pastas', w), cfg.FileSystem)}")
    print(f"  {field(_row('3', '🎯', 'Modo De Download', w), _value(cfg.DownloadMode))}")
    print(f"  {key(_row('4', '🎬', 'Video', w))}"
          + orange_join([f"{_value(cfg.MaxResolution)}p", f"{_value(cfg.MaxFPS)}fps"])
          + sep() + field(t("Trilhas De Áudio") + ": ", _audio_summary(cfg))
          + sep() + _subs_field(cfg))
    print(f"  {key(_row('5', '🎵', 'MP3', w))}"
          + orange_join([f"{_value(cfg.MP3_Hz)}hz", f"{_value(cfg.MP3_Bitrate)}kbps", norm_label]))
    print(f"  {field(_row('6', '🌐', 'Site', w), site_rec_lbl)}{sep()}{C_INFO}{site_bak_lbl}{RESET}")
    print(f"  {field(_row('7', '📝', 'Estrutura Dos Arquivos', w), arq_sum)}")

    anti_group1, anti_group2 = _antibloqueio_groups(cfg)
    anti_head = f"  [A]  🚦 {textfmt.pad(t('Anti-Bloqueio'), w)}"
    print(f"  {key(_row('A', '🚦', 'Anti-Bloqueio', w))}" + sep().join(anti_group1))
    print(f"{' ' * textfmt.width(anti_head)}{C_DIM}: {RESET}" + sep().join(anti_group2))
    print(f"  {key(_row('L', '🌐', 'Idioma', w))}{C_INFO}{language_label()}{RESET}")
    print(f"\n  {back_line()}\n")


def _apply_config_choice(cfg: Config, choice: str) -> Config:
    """Executa a opção escolhida no menu de configurações (os submenus devolvem o cfg novo)."""
    if choice == "1":
        cfg.RootPath = prompt_path(t("Pasta Raiz") + ":", cfg.RootPath)
    elif choice == "2":
        cfg.FileSystem = prompt_bool_menu(t("Estrutura De Pastas") + ":", cfg.FileSystem)
    elif choice == "3":
        mode = _pick_option(t("Modo De Download") + ":", ["Video", "Audio Original", "MP3", "Site"], cfg.DownloadMode)
        if mode is not None:
            cfg.DownloadMode = mode
    elif choice == "4":
        cfg = menu_video(cfg)
    elif choice == "5":
        cfg = menu_mp3(cfg)
    elif choice == "6":
        cfg = menu_site(cfg)
    elif choice == "7":
        cfg = menu_arquivo(cfg)
    elif choice == "A":
        cfg = menu_antibloqueio(cfg)
    elif choice == "L":
        cfg = menu_idioma(cfg)
    return cfg


def menu_config(cfg: Config) -> Config:
    while True:
        _render_config_menu(cfg)
        choice = read_menu_key()
        if not choice or choice == "X":
            return cfg
        cfg = _apply_config_choice(cfg, choice)
        save_config(cfg)


def menu_video(cfg: Config) -> Config:
    while True:
        print_header(f"{t('Configurações')} > {t('Vídeo')}", "🎬")
        w = _labels_width(["Resolução Máxima", "FPS Máximo", "Trilhas De Áudio"], 1)
        print(f"  {field(_row('1', '📏', 'Resolução Máxima', w), _value(cfg.MaxResolution))}")
        print(f"  {field(_row('2', '⏩', 'FPS Máximo', w), _value(cfg.MaxFPS))}")
        print(f"  {field(_row('3', '🎧', 'Trilhas De Áudio', w), _audio_summary(cfg))}{sep()}{_subs_field(cfg)}")
        print(f"\n  {back_line()}\n")
        choice = read_menu_key()
        if not choice or choice == "X":
            return cfg
        if choice == "1":
            idx = prompt_choice(t("Resolução Máxima") + ":", RES_OPTIONS, cfg.MaxResolution)
            if idx >= 0:
                cfg.MaxResolution = RES_OPTIONS[idx]
        elif choice == "2":
            idx = prompt_choice(t("FPS Máximo") + ":", FPS_OPTIONS, cfg.MaxFPS)
            if idx >= 0:
                cfg.MaxFPS = FPS_OPTIONS[idx]
        elif choice == "3":
            cfg = menu_audio_tracks(cfg)
        save_config(cfg)


def _names_summary(keys: list[str]) -> str:
    """'Português, Inglês' (até 3) ou '5 idiomas'."""
    if len(keys) <= 3:
        return ", ".join(t(audio_languages.name_of(k)) for k in keys)
    return t("{n} idiomas", n=len(keys))


def _audio_summary(cfg: Config) -> str:
    """'Original' ou 'Original + Português, Inglês' (com muitos idiomas, só a contagem)."""
    if not cfg.AudioLanguages:
        return t("Original")
    return "Original + " + _names_summary(cfg.AudioLanguages)


def _subs_field(cfg: Config) -> str:
    """'Legendas: OFF' (vermelho, como as outras opções) ou 'Legendas: Português, Inglês'."""
    label = t("Legendas") + ": "
    if not cfg.Subtitles:
        return field_bool(label, False)
    return field(label, _names_summary(cfg.SubtitleLanguages) if cfg.SubtitleLanguages else t("Nenhum"))


def _toggle(keys: list[str], key: str) -> None:
    if key in keys:
        keys.remove(key)
    else:
        keys.append(key)


def _read_track_command() -> str:
    """Comando do menu de trilhas. T/L/X agem na hora (1 tecla, sem ENTER). S sozinho liga/desliga as
    legendas. Número: digita o código (1a 3a 1s...) e confirma com ENTER."""
    print(f"  {t('Número')}: ", end="", flush=True)
    ch = _read_char()
    if ch in ("\r", "\n", "\x1b"):
        print()
        return ""
    ch = ch.upper()
    if ch in ("T", "L", "X"):
        print(ch)
        return ch
    if ch == "S":
        print(ch)
        return ch
    print(ch, end="", flush=True)
    return (ch + input()).strip().upper()


def _track_cell(cfg: Config, i: int, name_w: int) -> str:
    """Uma linha da grade de idiomas: marcas de áudio/legenda (com a ordem), códigos e nome."""
    key, name = audio_languages.LANGUAGES[i]
    order = cfg.AudioLanguages.index(key) + 2 if key in cfg.AudioLanguages else 0
    mark = f"{C_OK}[{order:>2}]{RESET}" if order else f"{C_DIM}[  ]{RESET}"
    if cfg.Subtitles:
        sorder = cfg.SubtitleLanguages.index(key) + 1 if key in cfg.SubtitleLanguages else 0
        mark += " " + (f"{C_OK}[{sorder:>2}]{RESET}" if sorder else f"{C_DIM}[  ]{RESET}")
    color = C_TITLE if order or (cfg.Subtitles and key in cfg.SubtitleLanguages) else C_DIM
    codes = f"{C_KEY}{f'{i + 1}a':<3}{RESET}" + (f" {ORANGE}{f'{i + 1}s':<3}{RESET}" if cfg.Subtitles else "")
    return f"{mark} {codes} {color}{textfmt.pad(t(name), name_w)}{RESET}"


def _render_audio_tracks(cfg: Config) -> None:
    langs = audio_languages.LANGUAGES
    rows = (len(langs) + 1) // 2
    print_header(f"{t('Configurações')} > {t('Vídeo')} > {t('Trilhas De Áudio')} + {t('Legendas')}", "🎧")
    print(f"  {C_DIM}{t('Áudio: digite número + a (ex.: 1a 3a) para marcar/desmarcar a trilha. A ordem das marcas é a ordem no arquivo.')}{RESET}")
    print(f"  {C_DIM}{t('Legendas: [S] liga/desliga; com elas ligadas, digite número + s (ex.: 1s 3s) para marcar a legenda.')}{RESET}")
    print(f"  {C_DIM}{t('Vários de uma vez: 1a 3a 1s. Idioma que o vídeo não tem é pulado.')}{RESET}\n")
    print(f"  {C_KEY}[S]{RESET} {_subs_field(cfg)}\n")
    head = f"  {C_DIM}{t('Áudio')} {t('Leg.')}{RESET}" if cfg.Subtitles else f"  {C_DIM}{t('Áudio')}{RESET}"
    print(head)
    sub_cell = f"{C_DIM}[  ]{RESET} " if cfg.Subtitles else ""
    print(f"  {C_OK}[ 1]{RESET} {sub_cell.replace('[  ]', '    ')}{C_TITLE}★ {t('Original')}{RESET} {C_DIM}({t('sempre a primeira')}){RESET}\n")
    name_w = max(textfmt.width(t(name)) for _, name in langs)
    for r in range(rows):
        right = f"   {_track_cell(cfg, r + rows, name_w)}" if r + rows < len(langs) else ""
        print(f"  {_track_cell(cfg, r, name_w)}{right}")
    print(f"\n  {C_KEY}[T]{RESET} {t('Todos')}   {C_KEY}[L]{RESET} {t('Limpar (só a Original)')}   {back_line()}\n")


def _apply_track_command(cfg: Config, raw: str) -> bool:
    """Executa o comando do menu de trilhas. False = comando inválido (nada a salvar)."""
    if raw == "S":
        cfg.Subtitles = not cfg.Subtitles
        return True
    if raw == "T":
        cfg.AudioLanguages = list(audio_languages.KEYS)
        if cfg.Subtitles:
            cfg.SubtitleLanguages = list(audio_languages.KEYS)
        return True
    if raw == "L":
        cfg.AudioLanguages = []
        cfg.SubtitleLanguages = []
        return True
    langs = audio_languages.LANGUAGES
    tokens = raw.replace(",", " ").split()
    valid = all(re.fullmatch(r"\d+[AS]?", tok) and 1 <= int(tok.rstrip("AS")) <= len(langs) for tok in tokens)
    if not valid:
        print(f"  {C_OFF}{t('Opção inválida.')}{RESET}")
        pause()
        return False
    if any(tok.endswith("S") for tok in tokens) and not cfg.Subtitles:
        print(f"  {C_OFF}{t('Legendas está OFF — digite S para ligar.')}{RESET}")
        pause()
        return False
    for tok in tokens:
        key = langs[int(tok.rstrip("AS")) - 1][0]
        _toggle(cfg.SubtitleLanguages if tok.endswith("S") else cfg.AudioLanguages, key)
    return True


def menu_audio_tracks(cfg: Config) -> Config:
    """Trilhas de áudio + legendas. A ordem das marcas é a ordem no arquivo. A Original é sempre a 1ª
    (fixa); sem marcas só ela. Legendas: OFF por padrão; ligadas, ganham a sua coluna (digite o número + s)."""
    while True:
        _render_audio_tracks(cfg)
        raw = _read_track_command()
        if raw in ("", "X"):
            return cfg
        if _apply_track_command(cfg, raw):
            save_config(cfg)


def menu_mp3(cfg: Config) -> Config:
    while True:
        print_header(f"{t('Configurações')} > MP3", "🎵")
        w = _labels_width(["Sample Rate (Hz)", "Bitrate (kbps)", "Normalizar Volume"], 0)
        print(f"  {field(_row('1', '🔊', 'Sample Rate (Hz)', w), _value(cfg.MP3_Hz))}")
        print(f"  {field(_row('2', '📊', 'Bitrate (kbps)', w), _value(cfg.MP3_Bitrate))}")
        print(f"  {field_bool(_row('3', '📢', 'Normalizar Volume', w), cfg.MP3_Normalize)}")
        print(f"\n  {back_line()}\n")
        choice = read_menu_key()
        if not choice or choice == "X":
            return cfg
        if choice == "1":
            idx = prompt_choice("Sample Rate (Hz):", AUDIO_HZ_OPTIONS, cfg.MP3_Hz)
            if idx >= 0:
                cfg.MP3_Hz = AUDIO_HZ_OPTIONS[idx]
        elif choice == "2":
            idx = prompt_choice("Bitrate (kbps):", AUDIO_BR_OPTIONS, cfg.MP3_Bitrate)
            if idx >= 0:
                cfg.MP3_Bitrate = AUDIO_BR_OPTIONS[idx]
        elif choice == "3":
            cfg.MP3_Normalize = prompt_bool_menu(t("Normalizar Volume") + ":", cfg.MP3_Normalize)
        save_config(cfg)


def menu_site(cfg: Config) -> Config:
    while True:
        print_header(f"{t('Configurações')} > Site", "🌐")
        w = _labels_width(["Modo Recursivo", "Fazer Backup", "Profundidade Máxima", "Máximo De Páginas",
                           "Tentativas Por Item Em Falha"], 1)
        print(f"  {field_bool(_row('1', '🔁', 'Modo Recursivo', w), cfg.SiteRecursive)}")
        print(f"       {C_DIM}({t('ON = Enumera e baixa todas as páginas do domínio, uma a uma | OFF = Apenas a página informada')}){RESET}")
        print(f"  {field_bool(_row('2', '💾', 'Fazer Backup', w), cfg.SiteBackup)}")
        print(f"       {C_DIM}({t('ON = Compactar em .zip após baixar | OFF = Manter descompactado')}){RESET}")
        print(f"  {field(_row('3', '🧭', 'Profundidade Máxima', w), cfg.SiteMaxDepth)}")
        print(f"  {field(_row('4', '📃', 'Máximo De Páginas', w), cfg.SiteMaxPages)}")
        print(f"  {field(_row('5', '🔄', 'Tentativas Por Item Em Falha', w), cfg.RetryOnFail)}")
        print(f"\n  {back_line()}\n")
        choice = read_menu_key()
        if not choice or choice == "X":
            return cfg
        if choice == "1":
            cfg.SiteRecursive = prompt_bool_menu(t("Modo Recursivo") + ":", cfg.SiteRecursive)
        elif choice == "2":
            cfg.SiteBackup = prompt_bool_menu(t("Fazer Backup") + ":", cfg.SiteBackup)
        elif choice == "3":
            cfg.SiteMaxDepth = prompt_int(t("Profundidade máxima"), cfg.SiteMaxDepth)
        elif choice == "4":
            cfg.SiteMaxPages = prompt_int(t("Máximo de páginas"), cfg.SiteMaxPages)
        elif choice == "5":
            cfg.RetryOnFail = prompt_int(t("Tentativas extras por item em falha"), cfg.RetryOnFail)
        save_config(cfg)


def menu_arquivo(cfg: Config) -> Config:
    while True:
        print_header(f"{t('Configurações')} > {t('Estrutura Dos Arquivos')}", "📝")
        w = _labels_width(["Numeração", "Data", "Canal", "Emojis", "Separador", "Colchetes", "Metadados", "Capa"], 1)
        print(f"  {field_bool(_row('1', '🔢', 'Numeração', w), cfg.UseIndex)}")
        print(f"  {field_bool(_row('2', '📅', 'Data', w), cfg.UseDate)}")
        print(f"  {field_bool(_row('3', '📺', 'Canal', w), cfg.UseChannel)}")
        print(f"  {field_bool(_row('4', '😀', 'Emojis', w), cfg.KeepEmojis)}")
        print(f"  {field_bool(_row('5', '➖', 'Separador', w), cfg.UseSeparator)}")
        print(f"  {field_bool(_row('6', '📎', 'Colchetes', w), cfg.UseBrackets)}")
        print(f"  {field_bool(_row('7', '🧾', 'Metadados', w), cfg.EmbedMetadata)}")
        print(f"  {field_bool(_row('8', '🎨', 'Capa', w), cfg.EmbedThumbnail)}")
        print(f"\n  {field(t('Exemplo') + ': ', _build_example_name(cfg))}")
        print(f"\n  {back_line()}\n")
        choice = read_menu_key()
        if not choice or choice == "X":
            return cfg
        mapping = {
            "1": "UseIndex", "2": "UseDate", "3": "UseChannel", "4": "KeepEmojis",
            "5": "UseSeparator", "6": "UseBrackets", "7": "EmbedMetadata", "8": "EmbedThumbnail",
        }
        labels = {
            "1": t("Numeração") + ":", "2": t("Data") + ":", "3": t("Canal") + ":", "4": "Emojis:",
            "5": t("Separador") + ":", "6": t("Colchetes") + ":", "7": t("Metadados") + ":", "8": t("Capa") + ":",
        }
        if choice in mapping:
            attr = mapping[choice]
            setattr(cfg, attr, prompt_bool_menu(labels[choice], getattr(cfg, attr)))
        save_config(cfg)


def _render_antibloqueio_menu(cfg: Config) -> None:
    import tools

    print_header(f"{t('Configurações')} > {t('Anti-Bloqueio')}", "🚦")
    w = _labels_width(["Impersonate", "Geo Bypass", "Sleep (s)", "Proxy", "Usar Deno", "Usar PO Token (YouTube)",
                       "Cookies (YouTube/TikTok)", "Player Client (YouTube)", "Teto De Downloads Por Hora"], 1)
    print(f"  {field(_row('1', '🎭', 'Impersonate', w), cfg.AntiBlock_Impersonate)}")
    print(f"  {field(_row('2', '🌍', 'Geo Bypass', w), _value(cfg.AntiBlock_GeoBypass))}")
    print(f"  {field(_row('3', '😴', 'Sleep (s)', w), cfg.AntiBlock_Sleep)}"
          f"  {C_DIM}({t('pausa base entre downloads/páginas; 0 = sem pausa')}){RESET}")
    print(f"  {field(_row('4', '🔌', 'Proxy', w), cfg.AntiBlock_Proxy or t('(nenhum)'))}")
    print(f"  {field_bool(_row('5', '🦕', 'Usar Deno', w), cfg.AntiBlock_UseDeno)}")
    print(f"  {field_bool(_row('6', '🔑', 'Usar PO Token (YouTube)', w), cfg.AntiBlock_UsePOT)}")
    print(f"  {field_bool(_row('7', '🍪', 'Cookies (YouTube/TikTok)', w), cfg.AntiBlock_UseCookies)}")
    logged_in, status_msg = tools.check_firefox_youtube_tiktok_login(refresh=True)
    status_color = C_OK if logged_in else C_OFF
    print(f"       {status_color}{status_msg}.{RESET}")
    if not logged_in:
        print(f"       {C_DIM}{t('Instale o Firefox e faça login no youtube.com e no tiktok.com (fora de aba anônima) pra esse recurso funcionar.')}{RESET}")
    print(f"  {field(_row('8', '🎮', 'Player Client (YouTube)', w), cfg.AntiBlock_PlayerClient)}")
    print(f"  {field(_row('9', '📈', 'Teto De Downloads Por Hora', w), cfg.AntiBlock_MaxPerHour or t('sem teto'))}"
          f"  {C_DIM}({t('YouTube: ~300/h sem conta, ~2000/h com conta; 0 = sem teto')}){RESET}")
    if cfg.AntiBlock_Sleep == 0:
        print(f"       {C_OFF}{textfmt.WARN} {t('Sleep = 0: sem pausa entre downloads — risco alto de bloqueio.')}{RESET}")
    print(f"\n  {back_line()}\n")


def _apply_antibloqueio_choice(cfg: Config, choice: str) -> None:
    """Executa a opção escolhida no menu Anti-Bloqueio (altera o cfg no lugar)."""
    picks = {  # tecla → (título do menu, atributo da config, opções)
        "1": ("Impersonate:", "AntiBlock_Impersonate", IMPERSONATE_OPTIONS),
        "2": ("Geo Bypass:", "AntiBlock_GeoBypass", GEO_OPTIONS),
        "8": ("Player Client:", "AntiBlock_PlayerClient", PLAYER_CLIENT_OPTIONS),
    }
    if choice in picks:
        label, attr, options = picks[choice]
        value = _pick_option(label, options, getattr(cfg, attr))
        if value is not None:
            setattr(cfg, attr, value)
    elif choice == "3":
        cfg.AntiBlock_Sleep = prompt_int(t("Sleep entre downloads (s)"), cfg.AntiBlock_Sleep)
    elif choice == "4":
        cfg.AntiBlock_Proxy = input(f"  {t('Proxy (vazio = nenhum)')}: ").strip()
    elif choice == "5":
        cfg.AntiBlock_UseDeno = prompt_bool_menu(t("Usar Deno") + ":", cfg.AntiBlock_UseDeno)
    elif choice == "6":
        cfg.AntiBlock_UsePOT = prompt_bool_menu(t("Usar PO Token") + ":", cfg.AntiBlock_UsePOT)
    elif choice == "7":
        cfg.AntiBlock_UseCookies = prompt_bool_menu(t("Usar Cookies Do Firefox") + ":", cfg.AntiBlock_UseCookies)
    elif choice == "9":
        cfg.AntiBlock_MaxPerHour = prompt_int(t("Teto de downloads por hora (0 = sem teto)"), cfg.AntiBlock_MaxPerHour)


def menu_antibloqueio(cfg: Config) -> Config:
    while True:
        _render_antibloqueio_menu(cfg)
        choice = read_menu_key()
        if not choice or choice == "X":
            return cfg
        _apply_antibloqueio_choice(cfg, choice)
        save_config(cfg)


def menu_idioma(cfg: Config) -> Config:
    """Escolha do idioma (bandeira + nome + sigla). Aplica na hora e já fica salvo na configuração."""
    import tools

    codes = list(LANGUAGES)
    labels = [language_label(c) for c in codes]
    idx = prompt_choice("Idioma / Language:", labels, language_label(cfg.Language))
    if idx >= 0 and codes[idx] != cfg.Language:
        cfg.Language = codes[idx]
        set_language(cfg.Language)
        tools.invalidate_cache()  # textos em cache (ex.: status do Firefox) saem no idioma novo
    return cfg


# ------------------------------------------------------------------
# Menu de gerenciamento e instalações (paridade com Show-ManagementMenu)
# ------------------------------------------------------------------
def menu_management() -> None:
    import tools

    while True:
        print_header(t("Gerenciamento E Instalações"), "🧰")
        v = tools.get_tool_versions()

        print(f"  {C_KEY}[1]{RESET}  {textfmt.BOX} {C_TITLE}{t('Dependências / Atualizações')}{RESET}")
        print(f"       {C_DIM}Ytdlp {_fmt_version(v['yt-dlp'])}{RESET}{sep()}"
              f"{C_DIM}Ffmpeg/Ffprobe {_fmt_version(v['ffmpeg'])}{RESET}")
        print(f"       {C_DIM}Wget {_fmt_version(v['wget'])}{RESET}{sep()}"
              f"{C_DIM}Deno {_fmt_version(v['deno'])}{RESET}{sep()}"
              f"{C_DIM}PO Token {_fmt_version(v['pot_provider'])}{RESET}{sep()}"
              f"{C_DIM}Impersonate {_fmt_version(v['curl_cffi'])}{RESET}")
        print(f"       {C_DIM}AtomicParsley {_fmt_version(v['atomicparsley'])}{RESET}{sep()}"
              f"{C_DIM}Mutagen {_fmt_version(v['mutagen'])}{RESET}")
        print(f"       {C_DIM}{t('Miniaturas')} {_fmt_version(v['thumbnailer'])}{RESET}{sep()}"
              f"{C_DIM}AV1 {_fmt_version(v['av1'])}{RESET}{sep()}"
              f"{C_DIM}Mediainfo {_fmt_version(v['mediainfo'])}{RESET}{sep()}"
              f"{C_DIM}Aria2 {_fmt_version(v['aria2'])}{RESET}\n")

        print(f"  {C_KEY}[2]{RESET}  📡 {C_TITLE}{t('Reset Wifi/IP')}{RESET}\n")

        print(f"  {back_line()}\n")
        choice = read_menu_key()
        if not choice or choice == "X":
            return
        if choice == "1":
            menu_deps()
        elif choice == "2":
            menu_reset_wifi()


def menu_deps() -> None:
    import tools

    print_header(t("Dependências / Atualizações"), "📦")
    v = tools.get_tool_versions(refresh=True)
    for name, ver in v.items():
        print(f"  {textfmt.OK if ver else textfmt.ERR} {C_DIM}{name}: {RESET}"
              f"{C_INFO if ver else C_OFF}{ver or t('não instalado')}{RESET}")
    r = read_menu_key(f"\n  {C_WARN}{t('Instalar/atualizar tudo agora? [S/n]')}: {RESET}")
    if r == "" or r in YES_KEYS:
        def report(label, res):
            color = C_OK if res.ok else C_OFF
            print(f"  {textfmt.OK if res.ok else textfmt.ERR} {color}{'OK' if res.ok else t('FALHOU')}{RESET} {C_DIM}{t(label)}:{RESET} {res.detail}")

        if tools.run_updates(tools.PIP_STEPS + tools.TOOL_STEPS, report):
            print(f"\n  {C_WARN}{t('Algo foi atualizado — reinicie o programa para usar as versões novas.')}{RESET}")
    pause("\n" + pause_msg())


def menu_reset_wifi() -> None:
    import network

    print_header(t("Reset Wifi / IP"), "📡")
    found, gateway = network.open_router_page()
    if not found:
        print(f"  {C_OFF}{t('Não foi possível detectar o IP do roteador automaticamente.')}{RESET}")
        print(f"  {t('Verifique se está conectado à rede e tente novamente.')}")
    else:
        print(t(network.ROUTER_RESET_INSTRUCTIONS).format(gateway=gateway))
    pause("\n" + pause_msg())


