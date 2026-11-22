"""Menu dinâmico do lote.

    📺 [23] Fofinhos                                        <- grupo (canal/playlist/individuais)
    🎬 [1/23] caramelo   │  50% ⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿ │ 2h:10m   <- item + barra principal
       📥 download       │  45% ⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿ │ 1m:30s   <- uma barra por etapa
       🔄 conversão      │   5% ⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿ │ 1h:17m

Enquanto roda, o bloco do item é redesenhado no mesmo lugar (barras ⣿: fundo branco, parte feita laranja em progresso; etapa que
passa fica verde, que falha fica vermelha). Quando o item termina, o bloco vira UMA linha verde ✅ (OK)
ou vermelha ❌ (erro; nesse caso ficam abaixo dela só as etapas que falharam). No fim do grupo: OK, ERROR
e tempo total. Cores só da paleta de colors.py; larguras medidas em células (textfmt.py) por causa dos emojis.

Só cuida do que é impresso — não conhece yt-dlp, wget nem ffmpeg.
"""
from __future__ import annotations

import shutil
import sys
import threading
import time

from colors import GRAY, GREEN, ORANGE, PURPLE, RED, RESET, WHITE
import textfmt
from i18n import t
from textfmt import ANSI_RE as _ANSI, cut as _cut, fit as _fit_text, pad as _pad

# Cores das barras de progresso
BAR_RUN = ORANGE   # em progresso
BAR_OK = GREEN     # OK
BAR_ERR = RED      # erro
BAR_WIDTH = 24   # células da barra (sem espaços entre elas)
_SEP = f" {GRAY}│{RESET} "   # separador de colunas
_TICK_S = 0.5      # redesenho periódico (etapas sem % nativo avançam pelo tempo)
_MIN_GAP_S = 0.1   # limite de redesenho por evento de progresso

_lock = threading.RLock()
_current: Item | None = None
_ticker_started = False


def _no_estimate(key, media_s):  # substituído por progress.py (histórico de tempos)
    return None


_estimator = _no_estimate


def set_estimator(fn) -> None:
    global _estimator
    _estimator = fn


def current() -> Item | None:
    return _current


def set_title(text: str | None) -> None:
    """Mostra o título real do vídeo no item em andamento (no lugar da URL)."""
    item = _current
    if item and text:
        item.set_label(text)


def note(text: str) -> None:
    """Imprime um aviso sem quebrar o bloco em andamento."""
    item = _current
    if item:
        item.note(text)
    else:
        print(text)


def abort() -> None:
    """Ctrl+C: fecha o bloco em andamento (como erro) para não deixar a tela quebrada."""
    if _current:
        _current.finish(False, "interrompido")


def fmt(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    total = int(round(seconds))
    if total < 60:
        return f"{total}s"
    minutes, sec = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m:{sec:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h:{minutes:02d}m"


def _width() -> int:
    return shutil.get_terminal_size((100, 24)).columns


def _ticker() -> None:
    while True:
        time.sleep(_TICK_S)
        with _lock:
            if _current:
                _current.render(force=True)


class _Step:
    def __init__(self, label: str, key: str | None, media_s: float | None) -> None:
        self.label, self.key, self.media_s = label, key, media_s
        self.t0 = time.monotonic()
        self.t1: float | None = None
        self.status = "run"            # run | ok | fail
        self.pct: float | None = None  # % informado pela fonte (None = desconhecido)

    def elapsed(self) -> float:
        return (self.t1 or time.monotonic()) - self.t0

    def est(self) -> float | None:
        """Tempo total estimado da etapa (None = ainda não dá para saber)."""
        if self.status != "run":
            return self.elapsed()
        if self.pct and self.pct >= 1:
            return self.elapsed() * 100 / self.pct
        if self.key and self.media_s:
            return _estimator(self.key, self.media_s)
        return None

    def pct_now(self) -> float | None:
        if self.status == "ok":
            return 100.0
        if self.status == "fail":
            return None
        if self.pct is not None:
            return min(99.0, self.pct)
        est = self.est()
        return min(99.0, self.elapsed() * 100 / est) if est else None


class Item:
    def __init__(self, group: Group, index: int, label: str, planned) -> None:
        self.group, self.index, self.label = group, index, label
        self.planned = list(planned)   # [(rótulo, chave_do_histórico|None)] na ordem de execução
        self.media_s: float | None = None
        self.steps: dict[str, _Step] = {}
        self.t0 = time.monotonic()
        self._drawn = 0
        self._last = 0.0
        self._live = sys.stdout.isatty()

    # ── ciclo de vida ────────────────────────────────────────────────────────
    def start(self) -> Item:
        global _current, _ticker_started
        with _lock:
            _current = self
            if self._live and not _ticker_started:
                _ticker_started = True
                threading.Thread(target=_ticker, daemon=True).start()
            self.render(force=True)
        return self

    def begin(self, label: str, key: str | None = None, media_s: float | None = None) -> None:
        with _lock:
            self.steps[label] = _Step(label, key, media_s or self.media_s)
            self.render(force=True)

    def set_pct(self, label: str, pct: float) -> None:
        with _lock:
            step = self.steps.get(label)
            if step and step.status == "run":
                step.pct = pct
                self.render()

    def set_label(self, text: str) -> None:
        """Troca o nome mostrado (URL → título real) assim que o yt-dlp o descobre."""
        text = " ".join(text.split())
        with _lock:
            if text and text != self.label:
                self.label = text
                self.render(force=True)

    def end(self, label: str, ok: bool) -> None:
        with _lock:
            step = self.steps.get(label)
            if step and step.status == "run":
                step.t1 = time.monotonic()
                step.status = "ok" if ok else "fail"
                self.render(force=True)

    def reset(self) -> None:
        """Nova tentativa do mesmo item: recomeça o quadro de etapas."""
        with _lock:
            self.steps.clear()
            self.render(force=True)

    def note(self, text: str) -> None:
        with _lock:
            self._erase()
            print(text, flush=True)
            self.render(force=True)

    def finish(self, ok: bool, msg: str = "", label: str | None = None, partial: bool = False) -> float:
        """Fecha o item: o bloco vira uma linha verde (ok), laranja (incompleto: `partial`) ou vermelha (erro).
        Devolve a duração."""
        global _current
        with _lock:
            elapsed = time.monotonic() - self.t0
            self._erase()
            if _current is self:
                _current = None
            title = label or self.label
            mark, color = (textfmt.PARTIAL, ORANGE) if partial else (textfmt.OK, GREEN) if ok else (textfmt.ERR, RED)
            tail = f" ({msg})" if ok and msg else (f" — {msg}" if msg else "")
            head = f"{mark} [{self.index}/{self.group.total}] "
            suffix = f" {fmt(elapsed)}"
            room = max(10, _width() - textfmt.width(head) - len(suffix) - 1)
            body = _cut(title + tail, room)
            print(f"{mark} {color}[{self.index}/{self.group.total}] {body}{suffix}{RESET}", flush=True)
            if not ok and not partial:   # erro: some o resto do bloco, ficam só as etapas que falharam
                for step in self.steps.values():
                    if step.status == "fail":
                        print(_fit(self._step_row(step, " " * textfmt.width(head))), flush=True)
            self.group.count(ok, partial)
            return elapsed

    def discard(self) -> None:
        """Fecha o bloco sem registrar resultado (conferência que não virou OK nem erro do item)."""
        global _current
        with _lock:
            self._erase()
            if _current is self:
                _current = None

    # ── desenho ──────────────────────────────────────────────────────────────
    def _erase(self) -> None:
        if self._live and self._drawn:
            sys.stdout.write(f"\033[{self._drawn}F\033[J")
            self._drawn = 0

    def render(self, force: bool = False) -> None:
        if not self._live:
            return
        now = time.monotonic()
        if not force and now - self._last < _MIN_GAP_S:
            return
        self._last = now
        lines = self._lines()
        out = f"\033[{self._drawn}F" if self._drawn else ""
        out += "".join(f"\033[2K{line}\n" for line in lines) + "\033[J"
        sys.stdout.write(out)
        sys.stdout.flush()
        self._drawn = len(lines)

    def _main_numbers(self) -> tuple[float, float | None]:
        """(% principal, tempo total estimado ou None se alguma etapa ainda não tem estimativa)."""
        names = [label for label, _ in self.planned]
        last_started = max((i for i, n in enumerate(names) if n in self.steps), default=-1)
        pct_sum, est_sum, unknown = 0.0, 0.0, False
        for i, (label, key) in enumerate(self.planned):
            step = self.steps.get(label)
            if step:
                pct_sum += step.pct_now() or 0.0
                est = step.est()
                if est is None and key is None:
                    est = 0.0   # etapa curta, sem histórico por natureza
            elif i < last_started:
                pct_sum += 100.0   # etapa que não precisou rodar
                est = 0.0
            else:
                est = _estimator(key, self.media_s) if key and self.media_s else (0.0 if key is None else None)
            if est is None:
                unknown = True
            else:
                est_sum += est
        for label, step in self.steps.items():
            if label not in names:   # etapa extra (ex.: junção, capa por frame)
                est = step.est()
                if est is None and step.key is None:
                    est = 0.0
                if est is None:
                    unknown = True
                else:
                    est_sum += est
        pct = pct_sum / len(self.planned) if self.planned else 0.0
        return min(99.0, pct), (None if unknown else est_sum)

    def _row(self, prefix: str, icon: str, name: str, name_color: str, pct_txt: str, color: str, bar: str, time_txt: str) -> str:
        name_w = max(10, min(40, _width() - len(f"[{self.index}/{self.group.total}] ") - 50))
        return (f"{prefix}{icon} {name_color}{_pad(_cut(name, name_w), name_w)}{RESET}{_SEP}"
                f"{color}{pct_txt:>4}{RESET} {bar}{_SEP}{GRAY}{time_txt}{RESET}")

    def _step_row(self, step: _Step, indent: str) -> str:
        icon = textfmt.step_icon(step.label)
        if step.status == "ok":
            return self._row(indent, icon, t(step.label), PURPLE, "100%", BAR_OK, _bar(100, BAR_OK), fmt(step.elapsed()))
        if step.status == "fail":
            return self._row(indent, icon, t(step.label), PURPLE, t("ERRO"), BAR_ERR, _bar(100, BAR_ERR), fmt(step.elapsed()))
        pct = step.pct_now()
        pct_txt = "?" if pct is None else f"{int(pct)}%"
        return self._row(indent, icon, t(step.label), PURPLE, pct_txt, BAR_RUN, _bar(pct, BAR_RUN), fmt(step.est()))

    def _lines(self) -> list[str]:
        head = f"[{self.index}/{self.group.total}] "
        indent = " " * len(head)   # o ícone da etapa fica sob o ícone do item
        main_pct, main_est = self._main_numbers()
        lines = [self._row(f"{WHITE}{head}{RESET}", textfmt.VIDEO, self.label, WHITE, f"{int(main_pct)}%",
                           BAR_RUN, _bar(main_pct, BAR_RUN), fmt(main_est))]
        lines += [self._step_row(step, indent) for step in self.steps.values()]
        return [_fit(ln) for ln in lines]


def _fit(line: str) -> str:
    """Corta a linha na largura do terminal (em células); se passar, perde a cor."""
    return _fit_text(line, _width() - 1)


_DOT = "⣿"   # único caractere da barra; o que muda é só a cor


def _bar(pct: float | None, color: str) -> str:
    """Barra de BAR_WIDTH células só com ⣿ (Braille preenchido): fundo branco; a parte feita na cor do
    estado (laranja = progresso, verde = ok, vermelho = erro). Sem % conhecido: um trecho de
    3 células vai e volta pelo fundo (mostra que está vivo)."""
    if pct is None:
        span = BAR_WIDTH - 3
        tick = int(time.monotonic() * 6) % (2 * span)
        pos = tick if tick <= span else 2 * span - tick
        return f"{WHITE}{_DOT * pos}{color}{_DOT * 3}{WHITE}{_DOT * (span - pos)}{RESET}"
    filled = max(0, min(BAR_WIDTH, int(BAR_WIDTH * pct / 100)))
    return f"{color}{_DOT * filled}{WHITE}{_DOT * (BAR_WIDTH - filled)}{RESET}"


class Group:
    """Um canal, uma playlist, um site ou o conjunto de vídeos individuais."""

    def __init__(self, name: str, total: int) -> None:
        self.name, self.total = name or t("(sem nome)"), total
        self.ok = self.fail = self.partial = 0
        self.t0 = time.monotonic()
        print(f"\n{textfmt.GROUP} {PURPLE}[{total}] {WHITE}{self.name}{RESET}", flush=True)

    def item(self, index: int, label: str, planned=()) -> Item:
        return Item(self, index, label, planned).start()

    def skip(self, index: int, label: str, msg: str) -> None:
        """Item que não precisa baixar (já existe): vira direto a linha verde."""
        Item(self, index, label, ()).finish(True, msg)

    def count(self, ok: bool, partial: bool = False) -> None:
        if partial:
            self.partial += 1
        elif ok:
            self.ok += 1
        else:
            self.fail += 1

    def summary(self) -> tuple[int, int, int]:
        elapsed = time.monotonic() - self.t0
        print(f"\n{textfmt.DONE} {PURPLE}[{self.total}] {WHITE}{self.name}{RESET}{_SEP}"
              f"{textfmt.OK} {GREEN}OK: {self.ok}{RESET}{_SEP}"
              f"{textfmt.PARTIAL} {ORANGE}INCOMPLETE: {self.partial}{RESET}{_SEP}"
              f"{textfmt.ERR} {RED}ERROR: {self.fail}{RESET}{_SEP}"
              f"{textfmt.CLOCK} {GRAY}{t('Tempo total')}: {ORANGE}{fmt(elapsed)}{RESET}", flush=True)
        return self.ok, self.fail, self.partial


class Status:
    """Linha viva (mesmo desenho das barras) para fases sem etapas: nome | % [barra] | tempo | detalhe.
    Sem % conhecido a barra anda "de um lado pro outro" (fase viva); com `progress()` mostra o % real.
    Redesenha a cada _TICK_S. Sem `always`, só aparece se a fase passar de 1 s (fases instantâneas
    não poluem a tela). Fora de terminal (log/pipe) não redesenha: só imprime a linha final."""

    def __init__(self, label: str, always: bool = False) -> None:
        self.label, self.always = label, always
        self._detail = ""
        self._pct: float | None = None
        self._t0 = time.monotonic()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._drawn = False
        self._live = sys.stdout.isatty()

    def detail(self, text: str) -> None:
        self._detail = " ".join(_ANSI.sub("", str(text)).split())

    def progress(self, n: int, total: int, text: str = "") -> None:
        """Item n de total (n começa a ser processado agora): % real da fase."""
        self._pct = max(0.0, min(99.0, (n - 1) * 100 / total)) if total else None
        self.detail(f"[{n}/{total}] {text}")

    def _draw(self) -> None:
        pct = self._pct
        name_w = max(10, min(40, _width() - 54))
        pct_txt = "?" if pct is None else f"{int(pct)}%"
        row = (f"  {textfmt.SEARCH} {PURPLE}{_pad(_cut(self.label, name_w), name_w)}{RESET}{_SEP}"
               f"{BAR_RUN}{pct_txt:>4}{RESET} {_bar(pct, BAR_RUN)}{_SEP}{GRAY}{fmt(time.monotonic() - self._t0)}{RESET}")
        room = _width() - 1 - textfmt.width(row) - 3
        if self._detail and room > 8:
            row += f"{_SEP}{GRAY}{_cut(self._detail, room)}{RESET}"
        sys.stdout.write("\r\033[K" + _fit(row))
        sys.stdout.flush()
        self._drawn = True

    def _run(self) -> None:
        if not self.always and self._stop.wait(1.0):
            return
        while True:
            self._draw()
            if self._stop.wait(_TICK_S):
                return

    def __enter__(self) -> Status:
        if self._live:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *_exc) -> bool:
        self._stop.set()
        if self._thread:
            self._thread.join()
        if self._drawn:
            sys.stdout.write("\r\033[K")
        elapsed = time.monotonic() - self._t0
        if self.always or elapsed >= 1.0:
            print(f"  {textfmt.OK} {GREEN}{self.label}{RESET} {GRAY}{fmt(elapsed)}{RESET}", flush=True)
        return False


def status(label: str, always: bool = False) -> Status:
    return Status(label, always)
