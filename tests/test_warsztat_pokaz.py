"""The guided tour: the keys, the way through the steps, and whether every screen fits the window."""
import io
import re
import shlex
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fragment  # noqa: E402
import pokaz  # noqa: E402
import segreguj as sg  # noqa: E402

PROMPT = sg.load_prompt(pokaz.HERE / "prompt.toml")
SAVED = pokaz.HERE / pokaz.SAVED


def keys(*names):
    left = list(names)
    return lambda: left.pop(0) if left else pokaz.QUIT


def in_process(command: str) -> int:
    """Run the command from the screen without a new process. `ollama` may not be installed."""
    _python, *words = shlex.split(command)
    return {"segreguj.py": sg.main, "fragment.py": fragment.main}.get(words[0], lambda _args: 0)(words[1:])


@pytest.fixture
def window(monkeypatch):
    monkeypatch.chdir(pokaz.HERE)
    monkeypatch.setenv("COLUMNS", str(pokaz.WINDOW[0]))
    monkeypatch.setenv("LINES", str(pokaz.WINDOW[1]))


def row(mail_id="demo-01", route="auto", kategoria="promo", pewnosc=0.9, powod=None, guard=0.0):
    return {"id": mail_id, "route": route, "kategoria": kategoria, "pewnosc": pewnosc, "powod": powod,
            "flagi": {PROMPT.guard_flag: guard}}


def test_the_backup_answers_match_the_inbox():
    rows = sg.read_answers(SAVED, PROMPT)
    assert {r["id"] for r in rows} == {m["id"] for m in sg.read_inbox(sg.default_file("probka.jsonl"))}
    assert all(r["dostawca"] == "lokalny" and r["route"] != sg.ROUTE_ERROR for r in rows)


@pytest.mark.parametrize("number", [i for i, s in enumerate(pokaz.STEPS) if not s.live and pokaz.PAID not in s.command])
def test_every_step_fits_the_window(window, capsys, number):
    step = pokaz.STEPS[number]
    tour = pokaz.Tour((step,), offline=True, presenter=True, run=in_process, read=keys(*[pokaz.NEXT] * 12))
    tour.go()
    out = capsys.readouterr().out
    assert not step.command or f"> {tour.fill(step)[:30]}" in out
    assert "Komenda się nie udała" not in out
    screen = out.split(pokaz.CLEAR)[1]
    # A hint is wiped when the key comes, so only the last one takes a line.
    screen = re.sub(r"\n[^\n]*\r\033\[K\033\[A", "", screen)
    screen = re.sub(r"\n[^\n]*\r\033\[K", "\n", screen)
    lines = re.sub(r"\033\[[0-9;]*m", "", screen).rstrip().split("\n")
    height = sum(max(1, -(-len(line) // pokaz.WINDOW[0])) for line in lines) + 2
    assert height <= pokaz.WINDOW[1], "\n".join(lines)


def test_back_and_forth(capsys):
    steps = tuple(pokaz.Step("0:00", name, points=("x",)) for name in "ABC")
    tour = pokaz.Tour(steps, read=keys(pokaz.NEXT, pokaz.NEXT, pokaz.BACK, pokaz.QUIT))
    tour.go()
    assert re.findall(r"\d/3 · (\w)", capsys.readouterr().out) == ["A", "B", "C", "B"]
    assert tour.last == 1


def test_a_failed_live_run_goes_on_with_the_saved_answers(window, capsys):
    live = next(s for s in pokaz.STEPS if s.live)
    after = next(s for s in pokaz.STEPS if "--pokaz czlowiek" in s.command)
    seen = []
    tour = pokaz.Tour((live, after), run=lambda c: seen.append(c) or 130 * (len(seen) == 1),
                      read=keys(*[pokaz.NEXT] * 4))
    tour.go()
    assert tour.offline
    assert seen == [live.command, f"python segreguj.py wynik {pokaz.SAVED} --pokaz czlowiek"]
    assert "odpowiedzi zapisane wcześniej" in capsys.readouterr().out


def test_o_switches_the_live_step_to_the_saved_answers(window, capsys):
    live = next(s for s in pokaz.STEPS if s.live)
    seen = []
    pokaz.Tour((live,), run=lambda c: seen.append(c) or 0, read=keys(pokaz.OFFLINE, pokaz.NEXT, pokaz.NEXT)).go()
    assert seen == [f"python segreguj.py wynik {pokaz.SAVED}"]
    assert live.what_saved[:40] in capsys.readouterr().out


def test_going_back_to_the_live_step_does_not_run_the_model_again(tmp_path, monkeypatch, capsys):
    live = next(s for s in pokaz.STEPS if s.live)
    monkeypatch.setattr(pokaz, "HERE", tmp_path)
    seen = []

    def run(command):
        seen.append(command)
        (tmp_path / pokaz.LIVE).write_text("", encoding="utf-8")
        return 0

    pokaz.Tour((live, pokaz.Step("0:32", "B", points=("x",))), run=run,
               read=keys(pokaz.NEXT, pokaz.NEXT, pokaz.BACK, pokaz.NEXT, pokaz.QUIT)).go()
    assert seen == [live.command, f"python segreguj.py wynik {pokaz.LIVE}"]


def test_a_step_with_nothing_to_show_is_passed_in_both_directions(monkeypatch, capsys):
    steps = (pokaz.Step("0:00", "A", points=("x",)), pokaz.Step("0:01", "B", command="python nic {przeoczony}"),
             pokaz.Step("0:02", "C", points=("x",)))
    tour = pokaz.Tour(steps, read=keys(pokaz.NEXT, pokaz.BACK, pokaz.QUIT))
    monkeypatch.setattr(tour, "fill", lambda step: "")
    tour.go()
    assert re.findall(r"\d/3 · (\w)", capsys.readouterr().out) == ["A", "C", "A"]


def test_no_comparison_step_without_the_paid_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(pokaz, "HERE", tmp_path)
    assert not any(pokaz.PAID in s.command for s in pokaz.available())
    (tmp_path / pokaz.PAID).write_text("", encoding="utf-8")
    assert pokaz.available() == pokaz.STEPS


def test_examples_fit_the_text_under_them():
    gold = {f"demo-0{n}": {"kategoria": k} for n, k in
            enumerate(("promo", "do_zrobienia", "do_zrobienia", "promo", "do_wiadomosci", "do_zrobienia"), 1)}
    rows = [
        row("demo-01", "niepewne", "promo", 0.95, "bezpiecznik: x 0.70 ≥ 0.30 przy kategorii szumu", 0.7),
        row("demo-02", "niepewne", "promo", 0.50, "pewność 0.50 < 0.60"),
        row("demo-03", "auto", "powiadomienie", 0.99),
        row("demo-04", "niepewne", "newsletter", 0.40, "pewność 0.40 < 0.60"),
        # The guard caught it, but the model was wrong: "the model is right" would be false here.
        row("demo-05", "niepewne", "promo", 0.99, "bezpiecznik: x 0.90 ≥ 0.30 przy kategorii szumu", 0.9),
        row("demo-06", "auto", "do_odpowiedzi", 1.0),   # another category for action is not a missed email
    ]
    assert pokaz.pick_examples(rows, gold, PROMPT) == {
        "niepewny": "demo-02", "bezpiecznik": "demo-01", "przeoczony": "demo-03"}
    assert pokaz.pick_examples([], gold, PROMPT) == {}


def test_only_the_presenter_sees_the_clock(capsys):
    step = pokaz.Step("0:22", "A", points=("x",))
    pokaz.Tour((step,), read=keys(pokaz.NEXT)).go()
    assert "zegar" not in capsys.readouterr().out
    tour = pokaz.Tour((step,), presenter=True, read=keys(pokaz.NEXT), clock=iter(range(0, 100, 5)).__next__)
    tour.go()
    assert "plan 0:22" in capsys.readouterr().out
    assert tour.report().splitlines()[1].startswith("1\t0:22\t")


def test_a_pipe_gives_keys_and_its_end_stops_the_tour(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("\nBx"))
    assert [pokaz.read_key() for _ in range(4)] == [pokaz.NEXT, pokaz.BACK, "", pokaz.QUIT]
