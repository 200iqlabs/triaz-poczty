#!/usr/bin/env python3
"""A guided tour of segreguj.py in the terminal, one step per key press.

    python pokaz.py                # the tour; Enter runs a step, Enter again goes on
    python pokaz.py --zapas        # no live run: saved answers from odpowiedzi-proba.jsonl
    python pokaz.py --od 9         # start at step 9
    python pokaz.py --sprawdz      # before a show: is the model there, is it fast enough
    python pokaz.py --prowadzacy   # with a clock, and the time of every step in czasy-pokazu.txt

Every step starts on a clean screen: a title, what will happen, the command. Enter runs it,
and under the output comes one thing to look at. The commands are the ones you can type
yourself; nothing is prepared in advance except the two files of saved answers.

Keys: Enter (or space, right arrow, Page Down) next · b back · s skip · o saved answers · q quit.
Ctrl+C during the live run stops it and the tour goes on with the saved answers.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import textwrap
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import segreguj as sg

HERE = Path(__file__).resolve().parent
LIVE = "odpowiedzi-pokaz.jsonl"     # written by the live run of this tour
SAVED = "odpowiedzi-proba.jsonl"    # a run made earlier: the backup
PAID = "odpowiedzi-jev.jsonl"       # the same inbox answered by the paid model
TIMES = "czasy-pokazu.txt"          # how long every step took, written with --prowadzacy
WINDOW = (110, 30)                  # every step but the live run fits a window of this size

ORANGE, CYAN, LIME = "\033[1;38;5;202m", "\033[1;38;5;45m", "\033[1;38;5;191m"
DIM, RESET = "\033[2m", "\033[0m"
UP = "\033[A"                       # to the empty line above the hint
CLEAR = "\033[H\033[2J\033[3J"      # with the scrollback: scrolling up must not bring back the last step


@dataclass(frozen=True)
class Step:
    minute: str                     # when it starts; the clock runs from the first step after the intro
    title: str
    what: str = ""                  # shown before the command runs
    what_saved: str = ""            # the same for the live step when it shows saved answers
    command: str = ""               # {odp}, {niepewny}, {bezpiecznik}, {przeoczony} are filled in at run time
    look: str = ""                  # shown under the output
    points: tuple[str, ...] = ()    # one line per key press, under the output if there is a command
    picture: str = ""               # printed as it is, above the points

    @property
    def live(self) -> bool:
        return self.command.startswith("python segreguj.py uruchom")


STEPS = (
    Step("0:00", "Tani model decyduje, człowiek zatwierdza", points=(
        "Mały, darmowy model na tym komputerze posegreguje 60 maili.",
        "Próg pewności rozstrzygnie, które maile idą automatem, a które czyta człowiek.",
        "Wynik porównamy z ocenami zrobionymi wcześniej, więc zobaczymy też, gdzie model się myli.",
        "Potem zrobisz to samo u siebie, za darmo i bez zakładania konta. Poczta zostaje na twoim komputerze.",
    ), look="Skrzynka jest zmyślona. Prawdziwej poczty tu nie ma."),
    Step("0:00", "Trzy myśli na start", points=(
        "Zacznij od pracy, którą robisz często i której wynik i tak sprawdzasz. Poczta spełnia oba warunki.",
        "Podziel role. Skrypt liczy, model ocenia, człowiek zatwierdza.",
        "Oddaj całość dopiero wtedy, gdy model zda sprawdzian na przykładach, które sprawdził człowiek.",
    ), look="Najpierw zobaczysz, z czego zbudowany jest taki sprawdzian, a potem puścimy go na żywo."),
    # How the test is built: the files, the data, the description, the code.
    Step("0:00", "Z czego składa się ten test", picture=r"""
  probka.jsonl ───┐
                  ├──►  segreguj.py  ◄──►  model na tym komputerze
  prompt.toml ────┘          │
                             ├──►  automat: mail dostaje kategorię
                             ├──►  człowiek: mail do przeczytania
                             │
  wzorzec.jsonl ─────────────┴──►  sprawdzian: ile decyzji było dobrych
""", points=(
        "probka.jsonl: dane testowe, 60 maili.",
        "prompt.toml: opis kategorii i pytania, czyli tekst, który czyta model.",
        "wzorzec.jsonl: dobre odpowiedzi do tych 60 maili. Model ich nie widzi.",
        "segreguj.py: program. Czyta maile, pyta model, stosuje próg i porównuje wynik ze wzorcem.",
    ), look="Każdy z tych plików otworzysz w zwykłym notatniku. Zaraz zajrzymy do wszystkich czterech."),
    Step("0:01", "Skąd są te maile", points=(
        "W październiku Claude, podłączony do Gmaila, pobrał 60 maili z prawdziwej skrzynki firmowej: "
        "nadawcę, temat i początek treści.",
        "Część była wylosowana, a część to maile ważne albo takie, na które właściciel odpisał. "
        "Dzięki temu są tu też sprawy do załatwienia.",
        "Każdy dostał zmyślony odpowiednik: ten sam rodzaj sprawy i nadawcy, ten sam język, inne nazwy i inna treść.",
        "Osobny skrypt sprawdził, że nie zostały prawdziwe nazwy, telefony, kwoty ani linki.",
        "Na co dzień te same trzy pola przychodzą prosto ze skrzynki. Dziś program czyta je z pliku.",
    ), look="Treść jest zmyślona, ale każdy z tych maili ma pierwowzór w prawdziwej skrzynce."),
    Step("0:02", "Dane testowe: jeden mail w dwóch plikach",
         "Jeden wiersz pliku to jeden mail. Numer łączy mail z jego dobrą odpowiedzią. "
         "fragment.py tylko wyświetla kawałek pliku.",
         command="python fragment.py probka.jsonl:demo-07 wzorzec.jsonl:demo-07",
         points=(
             "Próbka: nadawca, temat i początek treści. Tyle samo widać na liście maili w skrzynce.",
             "Wzorzec: kategoria i trzy odpowiedzi tak albo nie. Zrobił go większy model na pełnej treści maili.",
             "przejrzane: true znaczy, że odpowiedź sprawdził człowiek. Tak jest przy 22 mailach, "
             "w tym przy wszystkich do działania.",
         ),
         look="Dobra odpowiedź to: do zrobienia. Okres próbny sam zamieni się w płatny, jeśli nikt go nie anuluje."),
    Step("0:04", "Dane testowe: cała skrzynka",
         "Wszystkie 60 maili, policzone według wzorca.",
         command="python segreguj.py skrzynka",
         look="Tylko 6 maili z 60 wymaga działania. Najdroższy błąd to taki mail schowany wśród powiadomień i promocji."),
    Step("0:05", "prompt.toml: opis jednej kategorii",
         "Takich opisów jest sześć, po jednym na kategorię. Są po angielsku, bo taką wersję zmierzyliśmy.",
         command="python fragment.py prompt.toml:do_zrobienia",
         points=(
             "kryterium: to czyta model. Stoi tu na przykład, że rachunek opłacany automatycznie nie jest zadaniem.",
             "do_dzialania = true: w sprawdzianie taki mail liczy się jako ważny.",
         ),
         look="Tu siedzi wiedza o firmie. Gdy u ciebie jest inaczej, zmieniasz zdanie w tym pliku, a program zostaje bez zmian."),
    Step("0:06", "prompt.toml: trzy pytania",
         "Do opisu kategorii dochodzą trzy pytania, na które model odpowiada tak albo nie.",
         command="python segreguj.py prompt --mail demo-07 --tylko pytania",
         look="Model odpowiada jedną literą i trzy razy Y albo N. Trzecie pytanie, czy napisał to człowiek, to nasz bezpiecznik."),
    Step("0:07", "segreguj.py: co z maila trafia do modelu",
         "Ten fragment składa tekst, który model dostaje o każdym mailu.",
         command="python fragment.py segreguj.py:SNIPPET_LIMIT segreguj.py:STATE_TEMPLATE segreguj.py:build_state",
         points=(
             "Trzy pola: nadawca, temat i początek treści, najwyżej 300 znaków.",
             "plain zamienia kody w rodzaju &amp; na zwykłe znaki i usuwa znaki niewidoczne.",
         ),
         look="Tu ustalasz, ile model wie o mailu. Reszta wiadomości do niego nie trafia."),
    Step("0:08", "segreguj.py: skąd bierze się pewność",
         "Kategorie mają litery od A do F. Zanim model napisze literę, liczy prawdopodobieństwo każdej z nich.",
         command="python fragment.py segreguj.py:_shares",
         points=(
             "Pętla zbiera prawdopodobieństwa liter, które model brał pod uwagę.",
             "Ostatni wiersz dzieli je przez sumę. Udział wybranej litery to pewność.",
         ),
         look="Pewność mówi, jak bardzo model waha się między kategoriami. Czy ma rację, sprawdza dopiero wzorzec."),
    Step("0:09", "segreguj.py: kto podejmuje decyzję",
         "Model podał kategorię i pewność. O tym, co stanie się z mailem, decyduje ten fragment.",
         command="python fragment.py segreguj.py:decide",
         points=(
             "if: pewność poniżej progu 0,60. Mail czyta człowiek.",
             "elif: szum, który mógł napisać człowiek (0,30 albo więcej). To bezpiecznik i też czyta go człowiek.",
             "else: każdy inny mail dostaje kategorię automatem.",
         ),
         look="Oba progi ustawiasz ty, a nie model."),
    Step("0:10", "segreguj.py: kiedy ważny mail jest bezpieczny",
         "Na koniec program porównuje decyzje ze wzorcem. Najważniejsza zasada dotyczy 6 maili do działania.",
         command="python fragment.py segreguj.py:is_caught",
         points=(
             "Mail trafił do człowieka: jest bezpieczny.",
             "Model sam dał mu kategorię do działania: też jest bezpieczny.",
         ),
         look="W każdym innym przypadku ważny mail przepadł i program wypisze jego numer."),
    Step("0:11", "Model ocenia całą skrzynkę",
         "Model oceni teraz 60 maili, jeden po drugim. Na tym komputerze trwa to 2–3 minuty. Internet nie jest potrzebny.",
         what_saved="Model ocenił te 60 maili wcześniej, tym samym programem. Tu czytamy zapisane odpowiedzi.",
         command=f"python segreguj.py uruchom --out {LIVE}",
         look="Na dole stoi wynik. Pierwsza liczba do zapamiętania: ile z 6 ważnych maili złapaliśmy."),
    Step("0:14", "Te maile czyta człowiek",
         "Tylko te, których model nie oddał automatem. W nawiasie stoi powód.",
         command="python segreguj.py wynik {odp} --pokaz czlowiek",
         look="Są dwa powody: model nie był pewny albo zadziałał bezpiecznik."),
    Step("0:15", "Model się waha",
         "Mail, przy którym model wybrał złą kategorię, ale nie był jej pewny.",
         command="python segreguj.py mail {niepewny} --odpowiedzi {odp}",
         look="Model się pomylił i sam pokazał, że nie jest pewny. Dlatego mail trafił do człowieka. Tak ma działać próg."),
    Step("0:16", "Bezpiecznik",
         "Mail, który według modelu jest szumem, ale mógł go napisać człowiek.",
         command="python segreguj.py mail {bezpiecznik} --odpowiedzi {odp}",
         look="Model jest pewny i ma rację, a mail i tak czyta człowiek, bo brzmi, jakby ktoś napisał go osobiście. "
              "Wolę przeczytać jeden taki mail za dużo, niż przegapić klienta."),
    Step("0:17", "Model jest pewny i się myli",
         "Ważny mail, który przeszedł automatem w złe miejsce.",
         command="python segreguj.py mail {przeoczony} --odpowiedzi {odp}",
         look="To najdroższy błąd. Ktoś musi się tym zająć, a model był pewny, że nie trzeba nic robić, "
              "więc próg go przepuścił."),
    Step("0:18", "Ile kosztuje wyższy próg",
         "Te same odpowiedzi modelu, zmienia się tylko próg. Model nie jest pytany drugi raz.",
         command="python segreguj.py progi {odp} --progi 0.5 0.6 0.7 0.8 0.9 0.95 0.99",
         look="Czytasz coraz więcej, a ważnych maili przybywa powoli. "
              "Wybierz najniższy próg, przy którym zgadzasz się na ostatnią kolumnę."),
    Step("0:19", "Czego próg nie naprawi", points=(
        "Próg chroni przed modelem, który się waha.",
        "Przed modelem, który jest pewny i się myli, próg nie chroni.",
        "Wtedy poprawiasz opis kategorii, pokazujesz modelowi więcej treści albo bierzesz lepszy model.",
    ), look="Czy pomogło, powie ten sam sprawdzian, puszczony jeszcze raz."),
    Step("0:20", "Ten sam sprawdzian na płatnym modelu",
         "Te same maile i ten sam opis kategorii. Jev, płatny model w sieci, odpowiedział wcześniej, a tu czytamy zapisany plik.",
         command=f"python segreguj.py porownaj {{odp}} {PAID}",
         look="Darmowy model trzyma pocztę na twoim komputerze. Płatny dostaje ją przez sieć. "
         "Resztę rozstrzygają liczby z tabeli, najlepiej policzone na twoich mailach."),
    Step("0:22", "Teraz ty: co zainstalować", points=(
        "Repozytorium z tym pokazem: github.com/200iqlabs/triaz-poczty",
        "Python 3.11 albo nowszy: python.org",
        "Ollama, darmowy program do uruchamiania modeli: ollama.com/download",
        f"Model, około 3,3 GB. W terminalu wpisz: ollama pull {sg.LOCAL_MODEL}",
    ), look="Na laptopie bez karty graficznej jeden mail może trwać kilkanaście sekund, więc zacznij od pięciu."),
    Step("0:23", "Czy model jest na miejscu",
         "Lista modeli pobranych na ten komputer.",
         command="ollama list",
         look=f"Gdy widzisz tu {sg.LOCAL_MODEL}, możesz zaczynać."),
    Step("0:24", "Teraz ty: pierwsze komendy", points=(
        "python pokaz.py  → ten sam pokaz, krok po kroku",
        "python segreguj.py uruchom --limit 5  → pierwsze pięć maili",
        "folder cwiczenia  → egzamin dla modelu, a potem triaż twojej poczty",
    ), look="Każde ćwiczenie ma gotowy prompt do wklejenia w Claude albo ChatGPT."),
    Step("0:25", "Pytania"),
)


# --- keys ------------------------------------------------------------------------------------

NEXT, BACK, SKIP, OFFLINE, QUIT = "next", "back", "skip", "offline", "quit"
KEYS = {"\r": NEXT, "\n": NEXT, " ": NEXT, "b": BACK, "s": SKIP, "o": OFFLINE, "q": QUIT, "\x03": QUIT, "\x04": QUIT}


def read_key() -> str:
    """One key press, without Enter after it. A pipe instead of a keyboard gives its characters."""
    if not sys.stdin.isatty():
        char = sys.stdin.read(1)
        return KEYS.get(char.lower(), "") if char else QUIT
    if os.name == "nt":
        import msvcrt
        while msvcrt.kbhit():       # keys pressed while a command was running do not count
            msvcrt.getwch()
        char = msvcrt.getwch()
        if char in "\x00\xe0":      # arrows and a presenter's remote send two characters
            return {"M": NEXT, "Q": NEXT, "K": BACK, "I": BACK}.get(msvcrt.getwch(), "")
        return KEYS.get(char.lower(), "")
    import termios
    import tty
    fd = sys.stdin.fileno()
    before = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        termios.tcflush(fd, termios.TCIFLUSH)
        char = os.read(fd, 8).decode("utf-8", "ignore")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, before)
    return {"\x1b[C": NEXT, "\x1b[6~": NEXT, "\x1b[D": BACK, "\x1b[5~": BACK}.get(char) or KEYS.get(char[:1].lower(), "")


# --- which emails to show ----------------------------------------------------------------------

def pick_examples(rows: list[dict], gold: dict[str, dict], prompt: sg.Prompt) -> dict[str, str]:
    """The emails behind the three stories, chosen from this run, so the text under them is true
    whatever the model answered. A story without an email is left out."""
    def wrong(row: dict) -> bool:
        return row["id"] in gold and gold[row["id"]]["kategoria"] != row["kategoria"]

    def important(row: dict) -> bool:
        return row["id"] in gold and gold[row["id"]]["kategoria"] in prompt.actionable_keys

    unsure = [r for r in rows if r["route"] == sg.ROUTE_UNCERTAIN]
    guarded = [r for r in unsure if str(r["powod"]).startswith("bezpiecznik") and r["id"] in gold and not wrong(r)]
    hesitant = [r for r in unsure if str(r["powod"]).startswith("pewność") and wrong(r)]
    missed = [r for r in rows if r["route"] == sg.ROUTE_AUTO and important(r) and not sg.is_caught(r, prompt)]
    found = {
        "niepewny": max(hesitant, key=important, default=None),
        "bezpiecznik": max(guarded, key=lambda r: r["pewnosc"], default=None),
        "przeoczony": max(missed, key=lambda r: r["pewnosc"], default=None),
    }
    return {name: row["id"] for name, row in found.items() if row}


# --- the tour ------------------------------------------------------------------------------------

def available(steps=STEPS) -> tuple[Step, ...]:
    """Without the paid model's answers there is no comparison step, and no gap in the numbers."""
    return tuple(s for s in steps if PAID not in s.command or (HERE / PAID).exists())


class Tour:
    def __init__(self, steps=STEPS, offline: bool = False, presenter: bool = False,
                 read=read_key, run=None, clock=time.monotonic):
        self.steps, self.offline, self.presenter, self.read, self.clock = steps, offline, presenter, read, clock
        self.run = run or run_command
        self.started: float | None = None
        self.spent: dict[int, float] = {}
        self.last = 0
        self.live_done = False      # going back to the live step shows its result, without another run

    # What a command needs, filled in when its step comes up.

    @property
    def read_saved(self) -> bool:
        return self.offline or self.live_done

    def answers(self) -> str:
        return LIVE if not self.offline and (HERE / LIVE).exists() else SAVED

    def fill(self, step: Step) -> str:
        """The command ready to run. Empty when this run has nothing to show here."""
        if step.live and self.read_saved:
            return f"python segreguj.py wynik {self.answers()}" if (HERE / self.answers()).exists() else ""
        if "{" not in step.command:
            return step.command
        name = self.answers()
        if not (HERE / name).exists():
            return ""
        prompt = sg.load_prompt(HERE / "prompt.toml")
        gold = sg.read_gold(sg.default_file("wzorzec.jsonl"), prompt)
        rows = sg.redecide(sg.read_answers(HERE / name, prompt), prompt, sg.DEFAULT_THRESHOLD, sg.DEFAULT_GUARD_THRESHOLD)
        values = {"odp": name, **pick_examples(rows, gold, prompt)}
        try:
            return step.command.format(**values)
        except KeyError:
            return ""

    # The screen.

    def say(self, text: str, color: str = "") -> None:
        width = min(shutil.get_terminal_size(WINDOW).columns - 1, 120)
        for line in textwrap.wrap(text, width, subsequent_indent="  ", break_long_words=False):
            print(f"{color}{line}{RESET}" if color else line)

    def header(self, index: int, step: Step) -> None:
        print(CLEAR, end="")
        self.say(f"{index + 1}/{len(self.steps)} · {step.title}", ORANGE)
        print()

    def wait(self, step: Step, hint: str, allowed: tuple[str, ...]) -> str:
        if self.presenter:
            minutes, seconds = divmod(int(self.clock() - (self.started or self.clock())), 60)
            hint += f" · zegar {minutes}:{seconds:02d}, plan {step.minute}"
        print(f"\n{DIM}{hint}{RESET}", end="", flush=True)
        while (key := self.read()) not in allowed:
            pass
        print("\r\033[K", end="", flush=True)
        return key

    def play_points(self, step: Step) -> str:
        """The points one by one, then the line to remember. Under a command they stand close together."""
        close = bool(step.command or step.picture)
        if step.picture:
            print(step.picture.strip("\n") + "\n")
        for number, point in enumerate(step.points):
            if number:
                key = self.wait(step, "Enter dalej · b wstecz · q koniec", (NEXT, BACK, SKIP, QUIT))
                if key != NEXT:
                    return NEXT if key == SKIP else key
                if close:
                    print(UP, end="")
            self.say(f"• {point}")
        if step.look:
            if step.points:
                print()
            self.say(f"▶ {step.look}", LIME)
        return self.wait(step, "Enter dalej · b wstecz · q koniec", (NEXT, BACK, QUIT))

    def play_command(self, step: Step, command: str) -> str:
        self.say(step.what_saved if step.live and self.read_saved else step.what)
        print()
        self.say(f"> {command}", CYAN)
        key = self.wait(step, "Enter uruchom · s pomiń · b wstecz · o zapisane odpowiedzi · q koniec",
                        (NEXT, SKIP, BACK, OFFLINE, QUIT))
        if key == OFFLINE:
            self.offline = True
            return OFFLINE
        if key != NEXT:
            return key
        code = self.run(command)
        print()
        if code != 0:
            if step.live:
                self.offline = True
                self.say(f"Przebieg nie doszedł do końca. Dalej pokazuję odpowiedzi zapisane wcześniej ({SAVED}).", LIME)
            else:
                self.say("Komenda się nie udała. Przejdź dalej.", LIME)
        else:
            self.live_done = self.live_done or step.live
            return self.play_points(step)
        return self.wait(step, "Enter dalej · b wstecz · q koniec", (NEXT, BACK, QUIT))

    def go(self, start: int = 0) -> None:
        index, direction = start, 1
        self.started = self.clock()
        while 0 <= index < len(self.steps):
            step, entered = self.steps[index], self.clock()
            command = self.fill(step) if step.command else ""
            if step.command and not command:    # nothing to show here: go on the way we were going
                index = max(0, index + direction)
                continue
            self.last = index
            self.header(index, step)
            key = self.play_command(step, command) if command else self.play_points(step)
            self.spent[index] = self.spent.get(index, 0.0) + self.clock() - entered
            if key == QUIT:
                break
            if key == OFFLINE:
                continue
            direction = -1 if key == BACK else 1
            index = max(0, index + direction)
        print(RESET)

    def report(self) -> str:
        lines = ["krok\tplan\tsekundy\ttytuł"]
        lines += [f"{i + 1}\t{self.steps[i].minute}\t{seconds:.0f}\t{self.steps[i].title}"
                  for i, seconds in sorted(self.spent.items())]
        total = sum(self.spent.values())
        return "\n".join([*lines, f"razem\t\t{total:.0f}\t{int(total // 60)} min {int(total % 60)} s"]) + "\n"


def run_command(command: str) -> int:
    """Run the command that is on the screen. Ctrl+C stops the command, not the tour."""
    words = shlex.split(command)
    if words[0] == "python":
        words[0] = sys.executable
    environment = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
    try:
        child = subprocess.Popen(words, cwd=HERE, env=environment, stdin=subprocess.DEVNULL)
    except OSError as exc:
        print(f"nie mogę uruchomić {words[0]}: {exc}")
        return 1
    stopped = False
    while True:
        try:
            code = child.wait()
            return 130 if stopped else code
        except KeyboardInterrupt:
            stopped = True


# --- before a show ---------------------------------------------------------------------------------

def check() -> int:
    """Everything the tour needs, one line each. Returns 0 when the live run is safe to start."""
    good = True

    def line(ok: bool, text: str, needed: bool = True) -> None:
        nonlocal good
        good = good and (ok or not needed)
        print(f"  {'OK ' if ok else 'BRAK' if needed else 'uwaga'}  {text}")

    size = shutil.get_terminal_size((0, 0))
    line(size.columns >= WINDOW[0] and size.lines >= WINDOW[1],
         f"okno {size.columns} × {size.lines} znaków (potrzebne {WINDOW[0]} × {WINDOW[1]})", False)
    for name, what in ((SAVED, "odpowiedzi na wypadek awarii"), (PAID, "odpowiedzi płatnego modelu do porównania")):
        there = (HERE / name).exists()
        line(there, f"{what}: {name}" + ("" if there else " (brak pliku)"), False)
    try:
        sg.load_local_model()
        prompt = sg.load_prompt(HERE / "prompt.toml")
        message = sg.read_inbox(sg.default_file("probka.jsonl"))[0]
        payload, elapsed = sg.post_local(sg.build_body(message, prompt))
        sg.parse_answer(payload, prompt)
        line(True, f"model {sg.LOCAL_MODEL} odpowiada, jeden mail trwa {elapsed / 1000:.1f} s")
        with urllib.request.urlopen(sg.LOCAL_URL.replace("/api/chat", "/api/ps"), timeout=10) as response:
            loaded = json.load(response)["models"]
        model = next((m for m in loaded if m["name"] == sg.LOCAL_MODEL), None)
        share = model["size_vram"] / model["size"] if model else 0
        line(share >= 0.99, f"model liczy na karcie graficznej w {share:.0%}", False)
        if elapsed > 6000:
            line(False, "to za wolno na pokaz na żywo: zamknij programy, które zajmują kartę, albo użyj --zapas", False)
    except (sg.Refused, sg.MessageFailed, OSError) as exc:
        line(False, f"model lokalny: {exc}")
    print("\nMożna zaczynać." if good else "\nNa żywo się nie uda. Pokaz bez modelu: python pokaz.py --zapas")
    return 0 if good else 1


def main(argv=None) -> int:
    sg.utf8_console()
    parser = argparse.ArgumentParser(prog="pokaz.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--zapas", action="store_true", help=f"bez przebiegu na żywo, z pliku {SAVED}")
    parser.add_argument("--od", type=int, default=1, metavar="KROK", help="zacznij od tego kroku")
    parser.add_argument("--sprawdz", action="store_true", help="sprawdź przed pokazem, czy wszystko działa")
    parser.add_argument("--prowadzacy", action="store_true",
                        help=f"pokaż zegar i zapisz czas każdego kroku w {TIMES}")
    args = parser.parse_args(argv)
    steps = available()
    if not 1 <= args.od <= len(steps):
        parser.error(f"kroki są od 1 do {len(steps)}")
    if os.name == "nt":
        os.system("")   # a fixed empty command: a side effect turns on colours in the old Windows console
    if args.sprawdz:
        return check()
    if args.od == 1:
        (HERE / LIVE).unlink(missing_ok=True)   # the last tour's own answers
    tour = Tour(steps, offline=args.zapas, presenter=args.prowadzacy)
    try:
        tour.go(args.od - 1)
    except KeyboardInterrupt:
        print(RESET)
    finally:
        if args.prowadzacy:
            (HERE / TIMES).write_text(tour.report(), encoding="utf-8")
    if tour.last < len(steps) - 1:
        options = (" --zapas" if tour.offline else "") + (" --prowadzacy" if args.prowadzacy else "")
        print(f"Wrócisz do tego miejsca komendą: python pokaz.py --od {tour.last + 1}{options}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
