"""The workshop script on a scripted transport: no network, no key of anyone real.

Run from the repository root:  python -m pytest tools/mail-triage/warsztat -q
"""
from __future__ import annotations

import dataclasses
import json
import math
import sys
import threading
import time
from pathlib import Path

import pytest

WARSZTAT = Path(__file__).resolve().parent.parent
MAIL_TRIAGE = WARSZTAT.parent
REPO = MAIL_TRIAGE.parent.parent
if str(WARSZTAT) not in sys.path:
    sys.path.insert(0, str(WARSZTAT))
# The full tool, for the cross-checks. Appended, so it never shadows the script. Outside
# the repository (the participant package) those tests are skipped.
for extra in (MAIL_TRIAGE, REPO / "tools" / "demo-guard"):
    if extra.is_dir() and str(extra) not in sys.path:
        sys.path.append(str(extra))

import segreguj as sg  # noqa: E402

FAKE_KEY = "test-key-not-real-4711"


# --- doubles -----------------------------------------------------------------------------

def answer(category="do_odpowiedzi", p=0.9, flags=None, tokens=120) -> dict:
    """A provider response in the `/v1/systemone` shape."""
    flags = {"ma_termin": 0.1, "pieniadze": 0.1, "czlowiek_do_mnie": 0.9, **(flags or {})}
    keys = [c.key for c in sg.load_prompt(WARSZTAT / "prompt.toml").categories]
    rest = (1 - p) / (len(keys) - 1)
    body = {
        "model": "jev-latest",
        "answers": {
            "kategoria": {"choice": category, "probabilities": {k: (p if k == category else rest) for k in keys}},
            **{k: {"noul": v} for k, v in flags.items()},
        },
    }
    if tokens is not None:
        body["usage"] = {"input_tokens": tokens, "output_tokens": 0}
    return body


def ok(payload) -> tuple:
    return 200, {}, json.dumps(payload).encode("utf-8")


class Scripted:
    """Each call pops the next response (or raises it). For one-email runs."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, data, headers, timeout):
        self.calls.append({"url": url, "body": json.loads(data), "headers": headers})
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class ByState:
    """Answers by what was asked, so concurrent requests stay deterministic."""

    def __init__(self, respond):
        self.respond = respond
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, url, data, headers, timeout):
        body = json.loads(data)
        with self.lock:
            self.calls.append({"url": url, "body": body, "headers": headers})
        return self.respond(body)


@pytest.fixture
def prompt() -> sg.Prompt:
    return sg.load_prompt(WARSZTAT / "prompt.toml")


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(sg, "SLEEP", slept.append)
    return slept


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv(sg.KEY_VAR, FAKE_KEY)


def mail(**overrides) -> dict:
    row = {"id": "demo-01", "nadawca": "Ola <ola@example.com>", "temat": "Pytanie o wycenę",
           "snippet": "Dzień dobry, czy prześle Pan wycenę do piątku?"}
    row.update(overrides)
    return row


def write_jsonl(path: Path, rows) -> Path:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return path


# --- what leaves the computer ------------------------------------------------------------

def test_request_carries_only_sender_subject_and_start_of_body(prompt):
    message = mail(snippet="x" * 500, url="https://mail.example.com/t/1", data="2026-01-01",
                   tresc="pełna treść, której nie wolno wysłać", watek="t-9")
    body = sg.build_body(message, prompt)
    sent = json.dumps(body, ensure_ascii=False)
    assert body["state"] == "From: Ola <ola@example.com>\nSubject: Pytanie o wycenę\nSnippet: " + "x" * sg.SNIPPET_LIMIT
    for value in ("mail.example.com/t/1", "2026-01-01", "pełna treść", "t-9"):
        assert value not in sent
    assert set(body) == {"model", "state", "questions"}


def test_state_is_cleaned_like_the_full_tool(prompt):
    message = mail(temat="Tom &amp; Jerry&#39;s", snippet="Hello​­  world\n\nagain﻿")
    state = sg.build_state(message)
    assert "Subject: Tom & Jerry's" in state
    assert state.endswith("Snippet: Hello world again")


def test_body_has_the_shape_and_criteria_of_the_full_tool(prompt):
    client = pytest.importorskip("client")
    tc = pytest.importorskip("triage_common")
    cfg = tc.load_config()
    gmail = cfg.mailbox("gmail")
    message = mail()
    ours = sg.build_body(message, prompt)
    theirs = client.build_body(message, cfg, cfg.provider_spec("jev"), gmail)
    assert ours["model"] == theirs["model"]
    assert ours["state"] == theirs["state"]
    assert list(ours["questions"]) == list(theirs["questions"])
    # The measured texts: criteria and flag questions word for word. Only the
    # instruction (who owns the inbox) is the workshop's own.
    assert ours["questions"]["kategoria"]["criteria"] == theirs["questions"]["kategoria"]["criteria"]
    for flag in prompt.flags:
        assert ours["questions"][flag.key] == theirs["questions"][flag.key]
    assert ours["questions"]["kategoria"]["instructions"] != theirs["questions"]["kategoria"]["instructions"]
    assert {c.key for c in prompt.categories if c.noise} == {c.key for c in cfg.categories if c.noise}
    assert prompt.actionable_keys == {c.key for c in cfg.categories if c.actionable}
    assert prompt.guard_flag == cfg.guard_flag


def test_prompt_names_nobody_real(prompt):
    demo_guard = pytest.importorskip("demo_guard", reason="tools/demo-guard poza paczką uczestnika")
    texts = [prompt.instruction] + [c.criterion for c in prompt.categories] + [f.question for f in prompt.flags]
    forbidden = demo_guard.forbidden_tokens(REPO)
    found = sorted({t for text in texts for t in demo_guard.find_tokens(text, forbidden)})
    assert found == []


# --- the key -----------------------------------------------------------------------------

def test_key_goes_only_into_the_header_and_never_into_output(tmp_path, monkeypatch, capsys, key):
    inbox = write_jsonl(tmp_path / "probka.jsonl", [mail()])
    transport = Scripted(ok(answer()))
    monkeypatch.setattr(sg, "TRANSPORT", transport)
    out = tmp_path / "odp.jsonl"
    assert sg.main(["uruchom", "--model", "jev", "--skrzynka", str(inbox), "--wzorzec", str(tmp_path / "brak.jsonl"),
                    "--out", str(out)]) == 0
    assert transport.calls[0]["headers"]["Authorization"] == f"Bearer {FAKE_KEY}"
    assert transport.calls[0]["url"] == sg.API_URL
    printed = capsys.readouterr()
    assert FAKE_KEY not in printed.out + printed.err
    assert FAKE_KEY not in out.read_text(encoding="utf-8")


def test_missing_key_refuses_before_any_request(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(sg.KEY_VAR, raising=False)
    transport = Scripted()
    monkeypatch.setattr(sg, "TRANSPORT", transport)
    out = tmp_path / "odp.jsonl"
    code = sg.main(["uruchom", "--model", "jev", "--skrzynka", str(write_jsonl(tmp_path / "p.jsonl", [mail()])), "--out", str(out)])
    assert code == sg.EXIT_REFUSED
    assert transport.calls == []
    assert not out.exists()
    assert sg.KEY_VAR in capsys.readouterr().err


def test_klucz_says_whether_the_key_is_set_but_not_what_it_is(monkeypatch, capsys):
    monkeypatch.delenv(sg.KEY_VAR, raising=False)
    assert sg.main(["klucz"]) == sg.EXIT_REFUSED
    assert "brak" in capsys.readouterr().out
    monkeypatch.setenv(sg.KEY_VAR, FAKE_KEY)
    assert sg.main(["klucz"]) == 0
    shown = capsys.readouterr().out
    assert "jest" in shown and FAKE_KEY not in shown


def test_prompt_command_shows_the_request_without_the_key(capsys, key):
    assert sg.main(["prompt", "--model", "jev", "--mail", "demo-07"]) == 0
    shown = capsys.readouterr().out
    assert FAKE_KEY not in shown
    assert '"state": "From: ' in shown


# --- transport ---------------------------------------------------------------------------

def test_rate_limit_waits_retry_after_then_succeeds(prompt, monkeypatch, no_sleep):
    transport = Scripted((429, {"Retry-After": "3"}, b""), (429, {}, b""), ok(answer()))
    monkeypatch.setattr(sg, "TRANSPORT", transport)
    payload, _ = sg.post(sg.build_body(mail(), prompt), FAKE_KEY)
    assert payload["answers"]["kategoria"]["choice"] == "do_odpowiedzi"
    assert no_sleep == [3.0, sg.RETRY_AFTER_DEFAULT_S]


def test_retry_after_is_capped():
    assert sg.retry_after_seconds({"retry-after": "9999"}) == sg.RETRY_AFTER_CAP_S


def test_rate_limit_past_the_attempts_refuses_the_run(prompt, monkeypatch):
    monkeypatch.setattr(sg, "TRANSPORT", Scripted(*[(429, {}, b"")] * sg.RATE_LIMIT_ATTEMPTS))
    with pytest.raises(sg.Refused):
        sg.post(sg.build_body(mail(), prompt), FAKE_KEY)


def test_server_errors_and_timeouts_are_retried_then_become_one_error_row(prompt, monkeypatch):
    transport = Scripted(TimeoutError("timed out"), (503, {}, b"{}"), (500, {}, b"{}"), (502, {}, b'{"detail": "down"}'))
    monkeypatch.setattr(sg, "TRANSPORT", transport)
    row = sg.classify_one(mail(), prompt, FAKE_KEY, 0.6, 0.3, threading.Event())
    assert row["route"] == sg.ROUTE_ERROR
    assert "502" in row["przyczyna"] and "down" in row["przyczyna"]
    assert len(transport.calls) == sg.TRANSIENT_RETRIES + 1


def test_ctrl_c_stops_the_run_at_once(prompt, monkeypatch):
    """Plan B on stage: an interrupted run must not sit through the remaining emails."""
    def slow(body):
        time.sleep(0.05)
        return ok(answer())

    transport = ByState(slow)
    monkeypatch.setattr(sg, "TRANSPORT", transport)
    inbox = [mail(id=f"demo-{i:02d}", temat=f"Temat {i}") for i in range(1, 61)]

    def interrupt(row):
        raise KeyboardInterrupt

    started = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        sg.classify_all(inbox, prompt, FAKE_KEY, 0.6, 0.3, on_row=interrupt)
    assert time.monotonic() - started < 1.0
    time.sleep(0.2)  # let in-flight requests land, then nothing new may follow
    sent = len(transport.calls)
    time.sleep(0.2)
    assert len(transport.calls) == sent < 20


def test_stopped_run_does_not_retry(prompt, monkeypatch):
    stop = threading.Event()

    def fail_then_stop(url, data, headers, timeout):
        stop.set()
        return 503, {}, b"{}"

    calls = []
    monkeypatch.setattr(sg, "TRANSPORT", lambda *a: calls.append(1) or fail_then_stop(*a))
    with pytest.raises(sg.MessageFailed, match="przerwany"):
        sg.post(sg.build_body(mail(), prompt), FAKE_KEY, stop)
    assert len(calls) == 1


def test_interrupted_command_exits_130_and_writes_nothing(tmp_path, monkeypatch, key, capsys):
    def boom(url, data, headers, timeout):
        raise KeyboardInterrupt

    monkeypatch.setattr(sg, "TRANSPORT", boom)
    out = tmp_path / "odp.jsonl"
    inbox = write_jsonl(tmp_path / "p.jsonl", [mail()])
    assert sg.main(["uruchom", "--model", "jev", "--skrzynka", str(inbox), "--out", str(out)]) == sg.EXIT_INTERRUPTED
    assert not out.exists()
    assert "przerwane" in capsys.readouterr().err


def test_refused_key_stops_the_run_and_writes_nothing(tmp_path, monkeypatch, key):
    inbox = write_jsonl(tmp_path / "p.jsonl", [mail(id=f"demo-{i:02d}") for i in range(1, 6)])
    monkeypatch.setattr(sg, "TRANSPORT", ByState(lambda body: (401, {}, b'{"detail": "bad key"}')))
    out = tmp_path / "odp.jsonl"
    assert sg.main(["uruchom", "--model", "jev", "--skrzynka", str(inbox), "--out", str(out)]) == sg.EXIT_REFUSED
    assert not out.exists()


# --- answer and decision -----------------------------------------------------------------

@pytest.mark.parametrize("payload, needle", [
    ({"nope": 1}, "answers"),
    (answer(category="spam"), "spoza promptu"),
    ({**answer(), "answers": {**answer()["answers"], "pieniadze": {"noul": 1.7}}}, "pieniadze"),
    ({**answer(), "answers": {k: v for k, v in answer()["answers"].items() if k != "ma_termin"}}, "ma_termin"),
])
def test_incomplete_answer_is_an_error_not_a_guess(prompt, payload, needle):
    with pytest.raises(sg.MessageFailed, match=needle):
        sg.parse_answer(payload, prompt)


def test_answer_without_token_count_still_routes(prompt):
    parsed = sg.parse_answer(answer(tokens=None), prompt)
    assert parsed["tokeny_wejscia"] is None and parsed["kategoria"] == "do_odpowiedzi"


@pytest.mark.parametrize("category, p, guard, route", [
    ("do_odpowiedzi", 0.59, 0.9, sg.ROUTE_UNCERTAIN),   # below the threshold
    ("do_odpowiedzi", 0.60, 0.9, sg.ROUTE_AUTO),        # at the threshold is enough
    ("promo", 0.95, 0.30, sg.ROUTE_UNCERTAIN),          # noise, but a human may have written it
    ("promo", 0.95, 0.29, sg.ROUTE_AUTO),
    ("do_wiadomosci", 0.95, 0.9, sg.ROUTE_AUTO),        # the guard only watches noise
])
def test_threshold_and_guard(prompt, category, p, guard, route):
    parsed = sg.parse_answer(answer(category=category, p=p, flags={"czlowiek_do_mnie": guard}), prompt)
    assert sg.decide(prompt, parsed, 0.60, 0.30)["route"] == route


def test_reason_never_shows_a_number_below_itself(prompt):
    parsed = sg.parse_answer(answer(p=0.5996), prompt)
    assert sg.decide(prompt, parsed, 0.60, 0.30)["powod"] == "pewność 0.5996 < 0.60"


def test_decide_matches_the_full_tool(prompt):
    decide = pytest.importorskip("decide")
    tc = pytest.importorskip("triage_common")
    cfg = tc.load_config()
    for category in prompt.category_keys:
        for p in (0.4, 0.6, 0.61, 0.9):
            for guard in (0.0, 0.3, 0.8):
                result = {"kategoria": category, "pewnosc": p, "flagi": {"czlowiek_do_mnie": guard}}
                assert sg.decide(prompt, result, cfg.confidence_threshold, cfg.guard_threshold)["route"] \
                    == decide.decide(cfg, result)["route"]


# --- a whole run, its numbers and the offline commands -----------------------------------

def demo_files() -> tuple[Path, Path]:
    return sg.default_file("probka.jsonl"), sg.default_file("wzorzec.jsonl")


def scripted_model(gold: dict[str, dict]):
    """A made-up model: right on most emails, sure of itself on some wrong ones."""
    by_state = {}
    for msg in sg.read_inbox(demo_files()[0]):
        by_state[sg.build_state(msg)] = msg["id"]
    ids = sorted(gold)

    def respond(body):
        msg_id = by_state[body["state"]]
        n = ids.index(msg_id)
        category = gold[msg_id]["kategoria"]
        if n % 7 == 3:
            category = "promo" if category != "promo" else "newsletter"
        p = (0.95, 0.72, 0.55, 0.81, 0.64)[n % 5]
        guard = 0.8 if gold[msg_id]["kategoria"] in ("do_odpowiedzi", "do_zrobienia") else 0.05
        if n == 11:
            return 500, {}, b"{}"
        return ok(answer(category=category, p=p, flags={"czlowiek_do_mnie": guard}, tokens=900 + n))

    return respond


@pytest.fixture
def demo_run(tmp_path, monkeypatch, key, prompt):
    inbox, gold_path = demo_files()
    gold = sg.read_gold(gold_path, prompt)
    transport = ByState(scripted_model(gold))
    monkeypatch.setattr(sg, "TRANSPORT", transport)
    out = tmp_path / "odpowiedzi.jsonl"
    assert sg.main(["uruchom", "--model", "jev", "--out", str(out)]) == 0
    return out, gold, transport


def test_run_sends_one_request_per_email_and_keeps_inbox_order(demo_run):
    out, gold, transport = demo_run
    rows = sg.read_jsonl(out, "odpowiedzi")
    inbox = sg.read_inbox(demo_files()[0])
    assert [r["id"] for r in rows] == [m["id"] for m in inbox]
    assert len(transport.calls) == len(inbox) + sg.TRANSIENT_RETRIES  # one email kept failing
    assert sum(r["route"] == sg.ROUTE_ERROR for r in rows) == 1


def test_summary_counts_and_cost(prompt):
    rows = [
        {"id": "a", "route": "auto", "kategoria": "do_odpowiedzi", "pewnosc": 0.9, "tokeny_wejscia": 1000, "czas_ms": 10},
        {"id": "b", "route": "auto", "kategoria": "promo", "pewnosc": 0.9, "tokeny_wejscia": 1000, "czas_ms": 30},
        {"id": "c", "route": "niepewne", "kategoria": "promo", "pewnosc": 0.5, "tokeny_wejscia": 1000, "czas_ms": 20},
        {"id": "d", "route": "blad", "przyczyna": "x"},
    ]
    gold = {"a": {"kategoria": "do_odpowiedzi"}, "b": {"kategoria": "do_zrobienia"},
            "c": {"kategoria": "do_zrobienia"}, "d": {"kategoria": "do_odpowiedzi"}}
    s = sg.summarise(rows, gold, prompt)
    assert (s.auto, s.uncertain, s.errors) == (2, 1, 1)
    assert (s.auto_correct, s.auto_graded) == (1, 2)
    assert (s.caught, s.actionable, s.missed) == (2, 4, ("b", "d"))
    assert s.input_tokens == 3000 and s.answered == 3
    assert s.cost_usd == pytest.approx(3000 * 0.042 / 1e6)
    assert s.cost_per_1000 == pytest.approx(1000 * 0.042 / 1e6 * 1000)
    assert s.median_ms == 20


def test_numbers_match_evaluate_on_the_same_answers(demo_run, prompt):
    evaluate = pytest.importorskip("evaluate")
    tc = pytest.importorskip("triage_common")
    out, gold, _ = demo_run
    rows = sg.read_jsonl(out, "odpowiedzi")
    cfg = tc.load_config()
    for threshold in (0.5, 0.6, 0.7, 0.8):
        ours = sg.summarise(sg.redecide(rows, prompt, threshold, 0.30), gold, prompt)
        cfg_t = dataclasses.replace(cfg, confidence_threshold=threshold)
        theirs = evaluate.measure("jev", gold, evaluate.rerouted({r["id"]: r for r in rows}, cfg_t), cfg)
        assert (ours.auto, ours.auto_correct, ours.uncertain, ours.errors) == \
            (theirs.auto, theirs.auto_correct, theirs.uncertain, theirs.errors)
        assert (ours.caught, ours.actionable) == (theirs.caught, theirs.actionable)
        assert ours.cost_usd == pytest.approx(theirs.cost_usd)


def test_evaluate_cli_reads_the_saved_answers(demo_run, tmp_path, capsys):
    evaluate = pytest.importorskip("evaluate")
    out, _, _ = demo_run
    inbox, gold_path = demo_files()
    report = tmp_path / "raport.md"
    code = evaluate.main(["--skrzynka", "gmail", "--probka", str(inbox), "--wzorzec", str(gold_path),
                          "--dostawca", f"jev={out}", "--progi", "0.50,0.60,0.70", "--out", str(report)])
    assert code == 0 and report.exists()


def test_wynik_and_progi_work_offline(demo_run, monkeypatch, capsys):
    out, _, transport = demo_run
    calls = len(transport.calls)
    capsys.readouterr()
    assert sg.main(["wynik", str(out), "--prog", "0.70"]) == 0
    shown = capsys.readouterr().out
    assert "próg pewności 0.70" in shown and "na 1000 maili" in shown
    assert sg.main(["progi", str(out), "--progi", "0.5", "0.6", "0.9"]) == 0
    table = capsys.readouterr().out
    assert "| 0.60 ← |" in table and "| 0.90   |" in table
    assert len(transport.calls) == calls


def test_higher_threshold_sends_more_to_a_human(demo_run, prompt):
    out, gold, _ = demo_run
    rows = sg.read_jsonl(out, "odpowiedzi")
    sent = [sg.summarise(sg.redecide(rows, prompt, t, 0.3), gold, prompt).uncertain for t in (0.5, 0.6, 0.7, 0.8, 0.9)]
    assert sent == sorted(sent) and sent[0] < sent[-1]


# --- the local model ---------------------------------------------------------------------

def ollama_answer(letter="A", yes=(0.1, 0.1, 0.9), p=0.9, rest="B", **extra) -> dict:
    """An Ollama chat answer: the JSON text cut into tokens, with the options it weighed."""
    def token(value, options=None):
        options = options or {value: 1.0}
        return {"token": value, "logprob": math.log(options[value]),
                "top_logprobs": [{"token": t, "logprob": math.log(x)} for t, x in options.items()]}

    out = [token('{"'), token("k"), token("ategoria"), token('": "'), token(letter, {letter: p, rest: 1 - p})]
    for n, share in enumerate(yes, 1):
        out += [token('", "'), token(str(n)), token('": "'),
                token("Y" if share >= 0.5 else "N", {"Y": share, "N": 1 - share})]
    out.append(token('"}'))
    return {"model": sg.LOCAL_MODEL, "logprobs": out, "prompt_eval_count": 670, "eval_count": len(out), **extra}


@pytest.fixture
def no_key(monkeypatch):
    monkeypatch.delenv(sg.KEY_VAR, raising=False)


def local_run(tmp_path, monkeypatch, transport, rows=None, *options):
    monkeypatch.setattr(sg, "TRANSPORT", transport)
    out = tmp_path / "odp.jsonl"
    inbox = write_jsonl(tmp_path / "p.jsonl", rows or [mail()])
    code = sg.main(["uruchom", "--skrzynka", str(inbox), "--wzorzec", str(tmp_path / "brak.jsonl"),
                    "--out", str(out), *options])
    return code, out


def test_local_request_asks_the_same_questions_and_stays_on_this_computer(prompt):
    body = sg.build_body(mail(), prompt)
    request = sg.to_local(body)
    system, user = (m["content"] for m in request["messages"])
    assert user == body["state"]
    assert sg._one_line(prompt.instruction) in system
    for letter, category in zip(sg.LETTERS, prompt.categories):
        assert f"{letter} = {category.key}: {sg._one_line(category.criterion)}" in system
    for n, flag in enumerate(prompt.flags, 1):
        assert f"{n}. {sg._one_line(flag.question)}" in system
    assert request["model"] == sg.LOCAL_MODEL and request["think"] is False and request["stream"] is False
    assert sg.LOCAL_URL.startswith("http://127.0.0.1:")


def test_local_answer_becomes_the_jev_shape(prompt):
    body = sg.build_body(mail(), prompt)
    payload = sg.from_local(ollama_answer("B", yes=(0.8, 0.2, 0.05), p=0.7, rest="F"), body)
    parsed = sg.parse_answer(payload, prompt)
    assert parsed["kategoria"] == prompt.category_keys[1]
    assert parsed["pewnosc"] == pytest.approx(0.7, abs=1e-3)
    assert [parsed["flagi"][f.key] for f in prompt.flags] == pytest.approx([0.8, 0.2, 0.05], abs=1e-3)
    assert parsed["tokeny_wejscia"] == 670


def test_local_confidence_is_shared_only_between_the_options(prompt):
    """Tokens that are not an option (a quote, a word) must not lower the confidence."""
    answer = ollama_answer("A", p=0.6, rest="B")
    answer["logprobs"][4]["top_logprobs"] = [{"token": t, "logprob": math.log(x)}
                                             for t, x in ((" A", 0.3), ("B", 0.1), ("Hello", 0.5), ("Y", 0.1))]
    payload = sg.from_local(answer, sg.build_body(mail(), prompt))
    assert payload["answers"]["kategoria"]["probabilities"][prompt.category_keys[0]] == pytest.approx(0.75)


@pytest.mark.parametrize("payload", [
    {}, {"logprobs": None}, {"logprobs": []}, [], {"logprobs": [{"token": "?", "logprob": -1.0}]},
    ollama_answer(yes=(0.9,)),
])
def test_unreadable_local_answer_is_an_error_not_a_guess(prompt, payload):
    with pytest.raises(sg.MessageFailed):
        sg.from_local(payload, sg.build_body(mail(), prompt))


def test_local_run_needs_no_key_and_costs_nothing(tmp_path, monkeypatch, capsys, no_key):
    transport = ByState(lambda body: ok(ollama_answer()))
    code, out = local_run(tmp_path, monkeypatch, transport, [mail(), mail(id="demo-02")])
    assert code == 0
    assert {c["url"] for c in transport.calls} == {sg.LOCAL_URL}
    assert all("Authorization" not in c["headers"] for c in transport.calls)
    assert len(transport.calls) == 4  # a fresh load (unload, load), then one request per email
    assert transport.calls[0]["body"]["keep_alive"] == 0
    rows = sg.read_jsonl(out, "odpowiedzi")
    assert [r["dostawca"] for r in rows] == ["lokalny", "lokalny"]
    shown = capsys.readouterr().out
    assert sg.LOCAL_MODEL in shown and "Koszt: 0 USD" in shown
    assert sg.MODEL not in shown and "TypeSafe" not in shown
    assert sg.main(["wynik", str(out), "--skrzynka", str(tmp_path / "p.jsonl"),
                    "--wzorzec", str(tmp_path / "brak.jsonl")]) == 0
    assert "Koszt: 0 USD" in capsys.readouterr().out


def test_local_run_asks_one_email_at_a_time(tmp_path, monkeypatch, no_key):
    active, most = [], []

    def respond(body):
        active.append(1)
        most.append(len(active))
        time.sleep(0.01)
        active.pop()
        return ok(ollama_answer())

    rows = [mail(id=f"demo-{i:02d}") for i in range(1, 7)]
    assert local_run(tmp_path, monkeypatch, ByState(respond), rows)[0] == 0
    assert max(most) == 1


def test_one_bad_local_answer_is_one_error_row(tmp_path, monkeypatch, no_key):
    def respond(body):
        broken = any("Zepsuty" in m["content"] for m in body["messages"])
        return ok({"logprobs": []} if broken else ollama_answer())

    code, out = local_run(tmp_path, monkeypatch, ByState(respond), [mail(), mail(id="demo-02", temat="Zepsuty")])
    assert code == 0
    assert [r["route"] == sg.ROUTE_ERROR for r in sg.read_jsonl(out, "odpowiedzi")] == [False, True]


@pytest.mark.parametrize("response, needle", [
    (ConnectionRefusedError("refused"), "uruchom ją"),
    ((404, {}, b'{"error": "model not found"}'), "ollama pull"),
    (TimeoutError("timed out"), "nie odpowiedział"),
])
def test_local_model_not_ready_refuses_before_the_first_email(tmp_path, monkeypatch, capsys, no_key, response, needle):
    code, out = local_run(tmp_path, monkeypatch, Scripted(response))
    assert code == sg.EXIT_REFUSED and not out.exists()
    assert needle in capsys.readouterr().err


def test_ctrl_c_while_the_local_model_answers_writes_nothing(tmp_path, monkeypatch, capsys, no_key):
    calls = []

    def boom(url, data, headers, timeout):
        calls.append(url)
        if len(calls) <= 2:  # the model loads, the first email is interrupted
            return ok(ollama_answer())
        raise KeyboardInterrupt

    code, out = local_run(tmp_path, monkeypatch, boom)
    assert code == sg.EXIT_INTERRUPTED and not out.exists()
    assert "przerwane" in capsys.readouterr().err


def test_prompt_command_shows_what_the_local_model_gets(prompt, capsys, no_key):
    assert sg.main(["prompt", "--mail", "demo-07"]) == 0
    shown = capsys.readouterr().out
    message = next(m for m in sg.read_inbox(demo_files()[0]) if m["id"] == "demo-07")
    system, user = (m["content"] for m in sg.to_local(sg.build_body(message, prompt))["messages"])
    assert system in shown and user in shown and sg.LOCAL_URL in shown


def test_answers_saved_before_the_local_model_still_count_as_jev(prompt):
    row = {"id": "a", "route": "auto", "kategoria": "promo", "pewnosc": 0.9, "tokeny_wejscia": 1000,
           "czas_ms": 10, "model": "jev-latest"}
    s = sg.summarise([row], {}, prompt)
    assert not s.local and s.cost_usd == pytest.approx(1000 * 0.042 / 1e6)


# --- inputs ------------------------------------------------------------------------------

def test_demo_files_load_and_gold_uses_only_prompt_categories(prompt):
    inbox, gold_path = demo_files()
    assert len(sg.read_inbox(inbox)) == 60
    gold = sg.read_gold(gold_path, prompt)
    assert len(gold) == 60
    assert sum(r["kategoria"] in prompt.actionable_keys for r in gold.values()) == 6


def test_bad_inputs_are_refused(tmp_path, prompt):
    broken = tmp_path / "b.jsonl"
    broken.write_text('{"id": "a", "nadawca": "x", "temat": "y"}\n', encoding="utf-8")
    with pytest.raises(sg.Refused, match="snippet"):
        sg.read_inbox(broken)
    dup = write_jsonl(tmp_path / "d.jsonl", [mail(), mail()])
    with pytest.raises(sg.Refused, match="powtórzone"):
        sg.read_inbox(dup)
    with pytest.raises(sg.Refused, match="bezpiecznik"):
        sg.parse_prompt({"instrukcja": "x", "bezpiecznik": "nie_ma",
                         "kategoria": [{"klucz": "a", "kryterium": "x"}, {"klucz": "b", "kryterium": "y"}],
                         "flaga": [{"klucz": "f", "pytanie": "z"}]})


# --- views used by the guided tour ---------------------------------------------------------

SAVED_RUN = str(sg.HERE / "odpowiedzi-proba.jsonl")


def test_porownaj_puts_two_runs_side_by_side(tmp_path, capsys):
    paid = [{**r, "dostawca": "jev", "model": "jev-1"} for r in sg.read_jsonl(Path(SAVED_RUN), "odpowiedzi")]
    other = write_jsonl(tmp_path / "platny.jsonl", paid)
    assert sg.main(["porownaj", SAVED_RUN, str(other)]) == 0
    out = capsys.readouterr().out
    assert "na tym komputerze" in out and "w sieci, u dostawcy" in out
    cost = next(line for line in out.splitlines() if "Koszt" in line)
    assert "0 USD" in cost and "0.0281 USD" in cost   # 40189 tokens at 0.042 USD per million, per 1000 emails


def test_porownaj_refuses_different_emails(tmp_path, capsys):
    other = write_jsonl(tmp_path / "inne.jsonl", sg.read_jsonl(Path(SAVED_RUN), "odpowiedzi")[:5])
    assert sg.main(["porownaj", SAVED_RUN, str(other)]) == sg.EXIT_REFUSED
    assert "na inne maile" in capsys.readouterr().err


def test_a_mail_nobody_answered_is_refused(tmp_path, capsys):
    one = write_jsonl(tmp_path / "jeden.jsonl", sg.read_jsonl(Path(SAVED_RUN), "odpowiedzi")[:1])
    assert sg.main(["mail", "demo-53", "--odpowiedzi", str(one)]) == sg.EXIT_REFUSED
    assert "demo-53" in capsys.readouterr().err


def test_plain_drops_terminal_control_characters():
    hostile = "Faktura\x1b[2J\x1b]0;tytul\x07 &#27;[31m\x9b1m\u202eabc"
    cleaned = sg.plain(hostile)
    assert not any(char in cleaned for char in "\x1b\x07\x9b\u202e")
    assert cleaned.startswith("Faktura")
    assert sg.plain("Zażółć  gęślą\n jaźń &amp; 5 €") == "Zażółć gęślą jaźń & 5 €"
