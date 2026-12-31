"""The exam and the triage, on saved answers and a scripted model: no network, no mailbox."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

WARSZTAT = Path(__file__).resolve().parent.parent
if str(WARSZTAT) not in sys.path:
    sys.path.insert(0, str(WARSZTAT))

import sedzia  # noqa: E402
import segreguj as sg  # noqa: E402

PROMPT = WARSZTAT / "prompt.toml"
LOCAL = WARSZTAT / "odpowiedzi-proba.jsonl"
PAID = WARSZTAT / "odpowiedzi-jev.jsonl"


def jsonl(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return path


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def mail(i: str) -> dict:
    return {"id": i, "nadawca": "a@example.com", "temat": f"Temat {i}", "snippet": "Treść"}


def certificate(path: Path, **changes) -> Path:
    cert = {"data": "2027-01-14", "dostawca": "lokalny", "model": sg.LOCAL_MODEL, "prog": 0.9, "bezpiecznik": 0.3,
            "prompt_sha256": sedzia.prompt_hash(PROMPT), **changes}
    path.write_text(json.dumps(cert), encoding="utf-8")
    return path


def fake_model(monkeypatch, answers: dict[str, tuple[str, float]], model: str = sg.LOCAL_MODEL) -> None:
    def classify_all(inbox, prompt, key, threshold, guard, on_row=None, by=None):
        rows = []
        for m in inbox:
            category, p = answers[m["id"]]
            answer = {"kategoria": category, "pewnosc": p, "flagi": {}}
            rows.append({"id": m["id"], **sg.decide(prompt, answer, threshold, guard), "pewnosc": p, "model": model})
        return rows
    monkeypatch.setattr(sg, "load_local_model", lambda: None)
    monkeypatch.setattr(sg, "classify_all", classify_all)


def test_the_local_model_fails_and_leaves_no_certificate(tmp_path, capsys):
    cert = tmp_path / "c.json"
    assert sedzia.main(["egzamin", str(LOCAL), "--zapisz", str(cert)]) == sedzia.EXIT_FAILED
    assert "NIEZDANY" in capsys.readouterr().out
    assert not cert.exists()


def test_the_paid_model_passes_and_the_certificate_holds_its_threshold(tmp_path):
    cert = tmp_path / "c.json"
    assert sedzia.main(["egzamin", str(PAID), "--zapisz", str(cert)]) == 0
    saved = json.loads(cert.read_text(encoding="utf-8"))
    prompt = sg.load_prompt(PROMPT)
    gold = sg.read_gold(sg.default_file("wzorzec.jsonl"), prompt)
    rows = sg.read_answers(PAID, prompt)
    at = lambda t: sedzia.failures(sg.summarise(sg.redecide(rows, prompt, t, 0.3), gold, prompt))  # noqa: E731
    assert at(saved["prog"]) == []
    assert all(at(t) for t in sedzia.THRESHOLDS if t < saved["prog"])
    assert saved["dostawca"] == "jev"


def test_too_few_important_emails_is_no_exam(tmp_path, capsys):
    inbox = jsonl(tmp_path / "s.jsonl", [mail("m1")])
    gold = jsonl(tmp_path / "w.jsonl", [{"id": "m1", "kategoria": "promo"}])
    rows = jsonl(tmp_path / "o.jsonl", [{"id": "m1", "route": "auto", "kategoria": "promo", "pewnosc": 1.0}])
    code = sedzia.main(["egzamin", str(rows), "--skrzynka", str(inbox), "--wzorzec", str(gold)])
    assert code == sg.EXIT_REFUSED
    assert "ważnych maili jest 0" in capsys.readouterr().err


def test_an_ungraded_email_stops_the_exam(tmp_path, capsys):
    gold = read(sg.default_file("wzorzec.jsonl"))[1:]
    assert sedzia.main(["egzamin", str(PAID), "--wzorzec", str(jsonl(tmp_path / "w.jsonl", gold))]) == sg.EXIT_REFUSED
    assert "nie ma oceny" in capsys.readouterr().err


def test_grading_resumes_and_marks_a_human(tmp_path, monkeypatch):
    inbox = jsonl(tmp_path / "s.jsonl", [mail("m1"), mail("m2")])
    gold = tmp_path / "moja" / "w.jsonl"
    typed = iter(["9", "1", "q", "2"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(typed))
    args = ["ocen", "--skrzynka", str(inbox), "--wzorzec", str(gold)]
    assert sedzia.main(args) == 0
    assert [r["id"] for r in read(gold)] == ["m1"]
    assert sedzia.main(args) == 0
    assert read(gold) == [{"id": "m1", "kategoria": "do_odpowiedzi", "przejrzane": True},
                          {"id": "m2", "kategoria": "do_zrobienia", "przejrzane": True}]


def test_triage_gives_each_email_one_label_and_doubt_goes_to_a_human(tmp_path, monkeypatch):
    fake_model(monkeypatch, {"m1": ("do_zrobienia", 0.95), "m2": ("promo", 0.85), "m3": ("promo", 0.99)})
    inbox = jsonl(tmp_path / "n.jsonl", [mail("m1"), mail("m2"), mail("m3")])
    out = tmp_path / "e.jsonl"
    cert = certificate(tmp_path / "c.json")
    assert sedzia.main(["triaz", "--skrzynka", str(inbox), "--certyfikat", str(cert), "--out", str(out)]) == 0
    assert {r["id"]: r["etykieta"] for r in read(out)} == {
        "m1": "Triaż/Do zrobienia", "m2": "Triaż/Sprawdź", "m3": "Triaż/Promo"}


@pytest.mark.parametrize("changes, model, message", [
    ({"prompt_sha256": "0" * 64}, sg.LOCAL_MODEL, "prompt zmienił się"),
    ({"model": "inny:1b"}, sg.LOCAL_MODEL, "powtórz egzamin"),
    ({}, "inny:1b", "powtórz egzamin"),
])
def test_a_stale_certificate_sorts_nothing(tmp_path, monkeypatch, capsys, changes, model, message):
    fake_model(monkeypatch, {"m1": ("promo", 0.99)}, model)
    inbox = jsonl(tmp_path / "n.jsonl", [mail("m1")])
    out = tmp_path / "e.jsonl"
    cert = certificate(tmp_path / "c.json", **changes)
    assert sedzia.main(["triaz", "--skrzynka", str(inbox), "--certyfikat", str(cert), "--out", str(out)]) == sg.EXIT_REFUSED
    assert message in capsys.readouterr().err
    assert not out.exists()


def test_no_certificate_no_triage(tmp_path, capsys):
    inbox = jsonl(tmp_path / "n.jsonl", [mail("m1")])
    assert sedzia.main(["triaz", "--skrzynka", str(inbox), "--certyfikat", str(tmp_path / "brak.json")]) == sg.EXIT_REFUSED
    assert "nie ma certyfikatu" in capsys.readouterr().err


def test_a_trial_never_uses_the_labels_of_a_certified_run(tmp_path, monkeypatch, capsys):
    fake_model(monkeypatch, {"m1": ("do_zrobienia", 0.95), "m2": ("promo", 0.85)})
    inbox = jsonl(tmp_path / "n.jsonl", [mail("m1"), mail("m2")])
    out = tmp_path / "e.jsonl"
    assert sedzia.main(["triaz", "--skrzynka", str(inbox), "--probny", "--out", str(out)]) == 0
    assert [r["etykieta"] for r in read(out)] == ["Triaż próbny/Do zrobienia", "Triaż próbny/Sprawdź"]
    assert "bez certyfikatu" in capsys.readouterr().out


def test_the_corrected_prompt_lets_the_free_model_pass(tmp_path):
    """The story of exercise 2: one more sentence in one criterion, the same emails and rules."""
    fixed = WARSZTAT / "cwiczenia" / "prompt-poprawiony.toml"
    answers = WARSZTAT / "odpowiedzi-poprawione.jsonl"
    assert sedzia.main(["egzamin", str(answers), "--prompt", str(fixed), "--zapisz", str(tmp_path / "c.json")]) == 0
    new = ["--skrzynka", str(WARSZTAT / "nowe.jsonl"), "--wzorzec", str(WARSZTAT / "nowe-wzorzec.jsonl")]
    held = ["egzamin", str(WARSZTAT / "odpowiedzi-nowe.jsonl"), *new, "--prompt", str(fixed), "--prog", "0.85"]
    assert sedzia.main(held) == 0       # new emails, the threshold already fixed
    before, after = sg.load_prompt(PROMPT), sg.load_prompt(fixed)
    assert [a.key for b, a in zip(before.categories, after.categories) if a != b] == ["do_zrobienia"]
    assert (before.instruction, before.flags) == (after.instruction, after.flags)
