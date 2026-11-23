"""Download de página individual via wget (subprocess).

Sem `-r` aqui: a "recursão" pelo site inteiro é decidida pelo orquestrador
(engine/site_enumerator.py), que enumera cada página primeiro e chama esta
função uma vez por página — igual à mesma lógica usada pra canais/playlists
do yt-dlp. Isso evita o wget travar/falhar no meio de um mirror gigante.
"""
from __future__ import annotations

from i18n import t

import re
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

from config import Config
from engine import antiblock, dashboard, progress

_WGET_SSL_FAIL = 5  # código de saída do wget: falha na verificação do certificado TLS
_BLOCKED_RE = re.compile(r"ERROR 429|429 Too Many Requests", re.IGNORECASE)
_BLOCKED_MSG = "HTTP 429 Too Many Requests (rate-limited) — o site limitou as requisições"  # traduzido na hora de usar (idioma ainda não carregado no import)


def build_wget_args(url: str, cfg: Config, insecure: bool = False) -> tuple[list[str], Path]:
    domain = urlparse(url).netloc or "site"
    dest_dir = Path(cfg.RootPath) / "sites" / domain

    args = [
        "wget",
        "-e", "robots=off",
        "-P", str(dest_dir),
        "-U", "Mozilla/5.0 (X11; Linux x86_64)",
        # Página individual + recursos dela (css/js/imagens) — sem recursão
        # pro resto do site, isso já foi decidido na enumeração.
        "-p", "-k", "--adjust-extension", "-nH", "-np",
    ]
    if insecure:
        args.append("--no-check-certificate")  # só depois de uma falha de certificado (ver download_site)
    if cfg.AntiBlock_Sleep:
        args += ["--wait", str(cfg.AntiBlock_Sleep), "--random-wait"]
    if cfg.AntiBlock_Proxy:
        args += [f"--execute=http_proxy={cfg.AntiBlock_Proxy}", f"--execute=https_proxy={cfg.AntiBlock_Proxy}"]
    args.append(url)
    return args, dest_dir


_SAVED_RE = re.compile(r"Saving to: [‘'\"](.+?)[’'\"]")


def _run_wget(args: list[str]) -> tuple[int, str | None, bool]:
    """Roda o wget. Devolve (código de saída, arquivo da PÁGINA salva, o site respondeu 429?).
    O wget baixa a página primeiro e os recursos dela (css/js/imagens) depois, então vale o
    PRIMEIRO "Saving to" — o último seria só um recurso, e a checagem aprovaria sem a página."""
    page_path: str | None = None
    blocked = False
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    for line in process.stdout:  # saída do wget não é mostrada
        if page_path is None:
            match = _SAVED_RE.search(line)
            if match:
                page_path = match.group(1)
        if _BLOCKED_RE.search(line):
            blocked = True
    process.wait()
    return process.returncode, page_path, blocked


def download_site(url: str, cfg: Config) -> tuple[bool, str]:
    """Uma página por vez, com pausa aleatória (AntiBlock_Sleep) desde a página anterior do
    mesmo domínio — o --wait do wget só vale DENTRO de uma página, e cada página é uma
    chamada separada. Ver _download_site."""
    with antiblock.spaced(f"site:{urlparse(url).netloc}", cfg):
        return _download_site(url, cfg)


def _download_site(url: str, cfg: Config) -> tuple[bool, str]:
    """Baixa uma única página, verifica se o arquivo foi salvo por completo,
    tenta de novo em caso de falha (bloqueio temporário é comum) — menos se o site
    respondeu 429: aí para na hora (insistir só piora o bloqueio).
    O certificado TLS é verificado; só se o wget acusar falha de certificado a página
    é repetida sem a verificação (muito site antigo/pessoal tem certificado vencido)."""
    from engine.verify import verify_site_page

    insecure = False
    attempts = 1 + max(0, cfg.RetryOnFail)
    last_error = t("falha desconhecida")

    for attempt in range(1, attempts + 1):
        progress.reset()
        step = progress.Step("download", "site")
        try:
            returncode, saved_path, blocked = _run_wget(build_wget_args(url, cfg, insecure)[0])
            if returncode == _WGET_SSL_FAIL and not insecure:
                insecure = True
                dashboard.note(t("        aviso: certificado do site inválido — repetindo sem verificar o certificado"))
                returncode, saved_path, blocked = _run_wget(build_wget_args(url, cfg, insecure)[0])
            if blocked:
                step.end(ok=False)
                return False, t(_BLOCKED_MSG)
            # wget retorna 8 quando o servidor respondeu com erro em algum
            # recurso da página (ex: um asset 404) — não trata como falha total
            if returncode not in (0, 8):
                step.end(ok=False)
                last_error = t("wget saiu com código {codigo}", codigo=returncode)
            else:
                step.end(ok=True)
                step = progress.Step("checagem")
                ok, verify_msg = verify_site_page(saved_path)
                step.end(ok=ok)
                if ok:
                    return True, verify_msg
                last_error = verify_msg
        except FileNotFoundError:
            step.end(ok=False)
            return False, t("wget não encontrado — rode a instalação de dependências primeiro")
        except Exception as exc:  # noqa: BLE001 — falha inesperada vira "tentar de novo"
            step.end(ok=False)
            last_error = t("Erro inesperado: {erro}", erro=exc)

        if attempt < attempts:
            time.sleep(min(30, 2 ** attempt))  # pausa crescente: bloqueio temporário não melhora martelando

    return False, last_error
