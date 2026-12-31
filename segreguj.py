#!/usr/bin/env python3
"""A cheap model sorts a test inbox; a confidence threshold decides what a human sees.

Workshop script (AI Ninjas, 14.01.2027, 200IQ LABS). One file, Python 3.11+, no packages.

    python segreguj.py skrzynka                    # what is in the inbox, by category
    python segreguj.py mail demo-07 [--odpowiedzi odpowiedzi.jsonl]   # one email and its answer
    python segreguj.py prompt [--mail demo-07]     # the exact request for one email
    python segreguj.py uruchom [--limit N] [--out odpowiedzi.jsonl] [--prog 0.60]
    python segreguj.py wynik odpowiedzi.jsonl [--prog 0.70]   # saved answers, no network
    python segreguj.py progi odpowiedzi.jsonl [--progi 0.5 0.6 0.7 0.8]
    python segreguj.py porownaj odpowiedzi.jsonl odpowiedzi-jev.jsonl  # two runs side by side
    python segreguj.py klucz                       # only for --model jev: is the key set?

`python pokaz.py` walks through these commands step by step and explains each one.

Two models, one switch (`--model` of `prompt` and `uruchom`):

- `lokalny` (default): an open model run by Ollama on this computer. No account, no key, no
  fee, and nothing leaves the computer.
- `jev`: Jev by TypeSafe (`POST /v1/systemone`), paid. The key comes only from the
  environment variable TYPESAFE_API_KEY, set by whoever runs the script.

Both get the same questions about the same text: for every email only the sender, the
subject and the start of the body (at most SNIPPET_LIMIT characters), plus the prompt from
prompt.toml. The rest of the script speaks Jev's format; `to_local` and `from_local`
translate it for Ollama. The script reads no other key, no `.env` and no configuration file
besides prompt.toml.

Decision rule, the same as in the full tool (`tools/mail-triage/decide.py`):

- `auto`: the model's category is trusted and the email gets it;
- `niepewne`: a human looks at it — the confidence is below the threshold, or the category
  is noise while the guard flag (a human wrote this to me) is at or above its threshold;
- `blad`: no usable answer; the email is not sorted at all.

Saved answers use the decision format of `tools/mail-triage/classify.py`, so
`tools/mail-triage/evaluate.py --dostawca jev=odpowiedzi.jsonl --progi ...` reads them too.

Exit codes: 0 done (single failed emails are `blad` rows), 2 refused (Ollama not running, no
model, no key, key refused, rate limit past the retries, a bad input file or prompt), 130
interrupted with Ctrl+C.
A refused or interrupted run writes no answers file.
"""
from __future__ import annotations

import argparse
import email.utils
import html
import json
import math
import os
import re
import shutil
import statistics
import sys
import textwrap
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("segreguj.py potrzebuje Pythona 3.11 lub nowszego (moduł tomllib).")

import tomllib  # noqa: E402

HERE = Path(__file__).resolve().parent

API_URL = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-latest"
KEY_VAR = "TYPESAFE_API_KEY"
# USD per one million tokens. docs.typesafe.ai/models.md, read 2026-11-29:
# "You pay per input token. Output tokens are free."
PRICE_INPUT_USD = 0.042
PRICE_OUTPUT_USD = 0.0
PRICE_SOURCE = "cennik TypeSafe, odczyt 29.11.2026"

# The local model. Any other model from ollama.com/library works too: download it with
# `ollama pull <name>` and put its name here.
LOCAL_MODEL = "qwen3.5:4b"
LOCAL_URL = "http://127.0.0.1:11434/api/chat"
LOCAL_CONTEXT = 4096          # tokens: prompt + one email + the answer
LOCAL_ANSWER_TOKENS = 80      # the JSON answer takes about 30
LOCAL_KEEP_ALIVE = "30m"      # Ollama's own default unloads the model after 5 minutes
LOCAL_TIMEOUT_S = 180         # one email; about 12 s on a processor without a graphics card
LOCAL_LOAD_TIMEOUT_S = 600    # the very first answer after installing can take minutes
LETTERS = "ABCDEFGHIJ"        # category labels in the local request: one token each

DEFAULT_THRESHOLD = 0.60
DEFAULT_GUARD_THRESHOLD = 0.30
DEFAULT_SWEEP = (0.50, 0.60, 0.70, 0.80)
SNIPPET_LIMIT = 300
CONCURRENCY = 4

ROUTE_AUTO = "auto"
ROUTE_UNCERTAIN = "niepewne"
ROUTE_ERROR = "blad"
ROUTE_NAMES = {ROUTE_AUTO: "automat", ROUTE_UNCERTAIN: "do człowieka", ROUTE_ERROR: "błąd"}

CATEGORY_QUESTION = "kategoria"
STATE_TEMPLATE = "From: {sender}\nSubject: {subject}\nSnippet: {snippet}"
# Zero-width and soft-hyphen padding newsletters use to push the preheader out of the
# inbox preview. It carries nothing and costs tokens.
INVISIBLE_RE = re.compile("[­͏​-‏⁠-⁤﻿]")
KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
INBOX_FIELDS = ("id", "nadawca", "temat", "snippet")

REQUEST_TIMEOUT_S = 30
TRANSIENT_RETRIES = 3
TRANSIENT_PAUSE_S = 1.0
RATE_LIMIT_ATTEMPTS = 10
RETRY_AFTER_DEFAULT_S = 1.0
RETRY_AFTER_CAP_S = 60.0

EXIT_OK = 0
EXIT_REFUSED = 2
EXIT_INTERRUPTED = 130


class Refused(Exception):
    """Stop before (or instead of) writing anything: say what is missing and where."""


class MessageFailed(Exception):
    """One email got no usable answer. It becomes a `blad` row, never `niepewne`."""


# --- prompt ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Category:
    key: str
    name: str
    criterion: str
    noise: bool
    actionable: bool


@dataclass(frozen=True)
class Flag:
    key: str
    question: str


@dataclass(frozen=True)
class Prompt:
    instruction: str
    categories: tuple[Category, ...]
    flags: tuple[Flag, ...]
    guard_flag: str

    @property
    def category_keys(self) -> tuple[str, ...]:
        return tuple(c.key for c in self.categories)

    def category(self, key: str) -> Category:
        for cat in self.categories:
            if cat.key == key:
                return cat
        raise Refused(f"kategoria `{key}` nie istnieje w prompcie")

    @property
    def actionable_keys(self) -> set[str]:
        return {c.key for c in self.categories if c.actionable}


def _text(value, where: str) -> str:
    """Prompt texts are written across lines for reading; the model gets one line."""
    if not isinstance(value, str) or not value.strip():
        raise Refused(f"prompt: {where}: pusty tekst")
    return " ".join(value.split())


def _key(value, where: str) -> str:
    if not isinstance(value, str) or not KEY_RE.match(value):
        raise Refused(f"prompt: {where}: klucz `{value}` musi mieć postać [a-z][a-z0-9_]*")
    return value


def parse_prompt(raw: dict) -> Prompt:
    categories = []
    for i, entry in enumerate(raw.get("kategoria") or []):
        where = f"kategoria[{i}]"
        categories.append(Category(
            key=_key(entry.get("klucz"), where),
            name=str(entry.get("nazwa") or entry.get("klucz")),
            criterion=_text(entry.get("kryterium"), f"{where}.kryterium"),
            noise=bool(entry.get("szum", False)),
            actionable=bool(entry.get("do_dzialania", False)),
        ))
    if len(categories) < 2:
        raise Refused("prompt: potrzebne co najmniej dwie kategorie ([[kategoria]])")
    flags = [Flag(key=_key(e.get("klucz"), f"flaga[{i}]"), question=_text(e.get("pytanie"), f"flaga[{i}].pytanie"))
             for i, e in enumerate(raw.get("flaga") or [])]
    for what, keys in (("kategoria", [c.key for c in categories]), ("flaga", [f.key for f in flags])):
        if len(set(keys)) != len(keys):
            raise Refused(f"prompt: powtórzony klucz w [[{what}]]")
    if CATEGORY_QUESTION in {f.key for f in flags}:
        raise Refused(f"prompt: flaga nie może mieć klucza `{CATEGORY_QUESTION}` (to pytanie o kategorię)")
    guard = raw.get("bezpiecznik")
    if guard not in {f.key for f in flags}:
        raise Refused(f"prompt: `bezpiecznik = \"{guard}\"` nie jest kluczem żadnej flagi")
    return Prompt(
        instruction=_text(raw.get("instrukcja"), "instrukcja"),
        categories=tuple(categories),
        flags=tuple(flags),
        guard_flag=guard,
    )


def load_prompt(path: Path) -> Prompt:
    try:
        raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise Refused(f"nie mogę odczytać promptu {path}: {exc}") from None
    except tomllib.TOMLDecodeError as exc:
        raise Refused(f"prompt {path} nie jest poprawnym TOML: {exc}") from None
    return parse_prompt(raw)


# --- files -------------------------------------------------------------------------------

def default_file(name: str) -> Path:
    """Next to the script (the participant package), else the repository's demo copy."""
    local = HERE / name
    return local if local.exists() else HERE.parent / "demo" / name


def read_jsonl(path: Path, what: str) -> list[dict]:
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise Refused(f"nie mogę odczytać {what} {path}: {exc}") from None
    rows, seen = [], set()
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise Refused(f"{path}:{number}: wiersz nie jest JSON-em ({exc.msg})") from None
        if not isinstance(row, dict) or "id" not in row:
            raise Refused(f"{path}:{number}: wiersz bez `id`")
        if row["id"] in seen:
            raise Refused(f"{path}:{number}: `id` {row['id']} powtórzone")
        seen.add(row["id"])
        rows.append(row)
    return rows


def read_inbox(path: Path) -> list[dict]:
    rows = read_jsonl(path, "skrzynki")
    for row in rows:
        missing = [f for f in INBOX_FIELDS if f not in row]
        if missing:
            raise Refused(f"{path}: mail {row['id']} bez pól {', '.join(missing)}")
    if not rows:
        raise Refused(f"{path}: skrzynka jest pusta")
    return rows


def read_gold(path: Path | None, prompt: Prompt) -> dict[str, dict]:
    """The reference: categories set by a human. Optional — without it there is no test."""
    if path is None or not Path(path).exists():
        return {}
    gold = {r["id"]: r for r in read_jsonl(path, "wzorca")}
    for row in gold.values():
        if row.get("kategoria") not in prompt.category_keys:
            raise Refused(f"{path}: mail {row['id']} ma we wzorcu kategorię `{row.get('kategoria')}` spoza promptu")
    return gold


# --- request -----------------------------------------------------------------------------

def plain(value) -> str:
    """Mail previews come HTML-escaped (`&amp;`, `&#39;`) and padded with invisible
    characters. The model reads text, not markup. Control characters go too: a sender
    could use them to repaint the terminal."""
    text = html.unescape(str(value or ""))
    text = " ".join(INVISIBLE_RE.sub("", text).split())
    return "".join(char for char in text if unicodedata.category(char) not in ("Cc", "Cf"))


def build_state(message: dict) -> str:
    """The only text of an email that leaves the computer: sender, subject, start of body."""
    return STATE_TEMPLATE.format(
        sender=plain(message.get("nadawca")),
        subject=plain(message.get("temat")),
        snippet=plain(message.get("snippet"))[:SNIPPET_LIMIT],
    )


def build_body(message: dict, prompt: Prompt) -> dict:
    """The request body, built from named fields — never by copying the email row."""
    questions = {
        CATEGORY_QUESTION: {
            "type": "choice",
            "instructions": prompt.instruction,
            "criteria": {c.key: c.criterion for c in prompt.categories},
        }
    }
    for flag in prompt.flags:
        questions[flag.key] = {"type": "noul", "instructions": flag.question}
    return {"model": MODEL, "state": build_state(message), "questions": questions}


# --- transport ---------------------------------------------------------------------------

def urllib_transport(url: str, data: bytes, headers: dict, timeout: float):
    """POST and return (status, headers, body). HTTP errors are answers, not raises."""
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    # A company proxy must not get a request meant for this computer.
    local = url.startswith("http://127.0.0.1")
    opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({})] if local else []))
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read()


# Tests swap these for a scripted transport and a no-op sleep.
TRANSPORT = urllib_transport
SLEEP = time.sleep


def pause(seconds: float, stop: threading.Event | None) -> None:
    """Wait before a retry. A stopped run wakes up at once instead of sleeping on."""
    if stop is not None and SLEEP is time.sleep:
        stop.wait(seconds)
    else:
        SLEEP(seconds)


def _check_stop(stop: threading.Event | None) -> None:
    if stop is not None and stop.is_set():
        raise MessageFailed("przebieg przerwany")


def retry_after_seconds(headers: dict) -> float:
    raw = next((v for k, v in (headers or {}).items() if k.lower() == "retry-after"), None)
    if raw is None:
        return RETRY_AFTER_DEFAULT_S
    try:
        seconds = float(raw)
    except ValueError:
        try:
            seconds = email.utils.parsedate_to_datetime(raw).timestamp() - time.time()
        except (TypeError, ValueError):
            return RETRY_AFTER_DEFAULT_S
    return min(max(seconds, 0.0), RETRY_AFTER_CAP_S)


def _error_detail(body: bytes) -> str:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return body[:200].decode("utf-8", "replace").strip()
    if isinstance(payload, dict):
        for field in ("detail", "message"):
            if isinstance(payload.get(field), str):
                return payload[field][:200]
    return str(payload)[:200]


def post(body: dict, key: str, stop: threading.Event | None = None) -> tuple[dict, float]:
    """Send one request. Returns (parsed JSON, elapsed ms of the successful call).
    A set `stop` ends the retries: an interrupted run does not keep knocking."""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
               "Accept": "application/json"}
    transient = rate = 0
    while True:
        _check_stop(stop)
        started = time.monotonic()
        try:
            status, resp_headers, raw = TRANSPORT(API_URL, data, headers, REQUEST_TIMEOUT_S)
        except OSError as exc:  # timeouts and connection errors (URLError is an OSError)
            if transient < TRANSIENT_RETRIES:
                transient += 1
                pause(TRANSIENT_PAUSE_S, stop)
                continue
            raise MessageFailed(f"brak odpowiedzi po {TRANSIENT_RETRIES} ponowieniach ({exc.__class__.__name__})") from None
        elapsed_ms = (time.monotonic() - started) * 1000
        if status == 200:
            try:
                return json.loads(raw.decode("utf-8")), elapsed_ms
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise MessageFailed("odpowiedź 200 nie jest JSON-em") from None
        if status in (401, 403):
            raise Refused(f"TypeSafe odmówił klucza (HTTP {status}): sprawdź zmienną {KEY_VAR}")
        if status == 429:
            rate += 1
            if rate >= RATE_LIMIT_ATTEMPTS:
                raise Refused(f"limit zapytań (HTTP 429) {rate} razy z rzędu; spróbuj za chwilę")
            pause(retry_after_seconds(resp_headers), stop)
            continue
        if status == 408 or status >= 500:
            if transient < TRANSIENT_RETRIES:
                transient += 1
                pause(TRANSIENT_PAUSE_S, stop)
                continue
            raise MessageFailed(f"HTTP {status} po {TRANSIENT_RETRIES} ponowieniach: {_error_detail(raw)}")
        raise MessageFailed(f"HTTP {status}: {_error_detail(raw)}")


# --- the local model -----------------------------------------------------------------------

def _one_line(text: str) -> str:
    return " ".join(text.split())


def to_local(body: dict) -> dict:
    """A Jev request -> the same questions as one Ollama chat request.

    Jev returns a probability for every option. A chat model returns text, so the options
    get one-letter names and the probabilities are read from the letters the model
    considered at that place of the answer (`logprobs`). `format` holds it to the JSON shape.
    """
    category = body["questions"][CATEGORY_QUESTION]
    flags = [q for q in body["questions"].values() if q["type"] == "noul"]
    if len(category["criteria"]) > len(LETTERS):
        raise Refused(f"model lokalny obsługuje najwyżej {len(LETTERS)} kategorii")
    letters = LETTERS[: len(category["criteria"])]
    numbers = [str(n) for n in range(1, len(flags) + 1)]
    shape = ", ".join([f'"{CATEGORY_QUESTION}": "<letter>"'] + [f'"{n}": "<Y or N>"' for n in numbers])
    system = "\n".join([
        _one_line(category["instructions"]), "", "Categories:",
        *(f"{letter} = {key}: {_one_line(text)}" for letter, (key, text) in zip(letters, category["criteria"].items())),
        "", "Yes/no questions:",
        *(f"{n}. {_one_line(q['instructions'])}" for n, q in zip(numbers, flags)),
        "", f"Answer as JSON: {{{shape}}}. The category is one letter; the numbers answer the yes/no questions.",
    ])
    properties = {CATEGORY_QUESTION: {"type": "string", "enum": list(letters)},
                  **{n: {"type": "string", "enum": ["Y", "N"]} for n in numbers}}
    return {
        "model": LOCAL_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": body["state"]}],
        "format": {"type": "object", "properties": properties, "required": list(properties)},
        "stream": False, "think": False, "logprobs": True, "top_logprobs": 20, "keep_alive": LOCAL_KEEP_ALIVE,
        "options": {"temperature": 0, "presence_penalty": 0, "num_ctx": LOCAL_CONTEXT,
                    "num_predict": LOCAL_ANSWER_TOKENS},
    }


def _label(token) -> str:
    return str(token).strip(' "\n:,{}')


def _shares(position: dict, options: str) -> dict[str, float]:
    """How the model's probability splits between the options at one place of the answer."""
    mass = dict.fromkeys(options, 0.0)
    for candidate in position.get("top_logprobs") or [position]:
        label = _label(candidate["token"])
        if label in mass:
            mass[label] += math.exp(candidate["logprob"])
    total = sum(mass.values())
    if not total:
        raise MessageFailed("model lokalny nie wybrał żadnej z opcji")
    return {label: value / total for label, value in mass.items()}


def from_local(payload, body: dict) -> dict:
    """An Ollama answer -> the shape Jev answers in, so everything below reads one format."""
    keys = list(body["questions"][CATEGORY_QUESTION]["criteria"])
    flags = [k for k, q in body["questions"].items() if q["type"] == "noul"]
    letters = LETTERS[: len(keys)]
    try:
        labels = [(p, _label(p["token"])) for p in payload["logprobs"]]
        first = next(i for i, (_p, label) in enumerate(labels) if label and label in letters)
        yes_no = [p for p, label in labels[first + 1:] if label in ("Y", "N")]
        if len(yes_no) != len(flags):
            raise MessageFailed(f"model lokalny odpowiedział na {len(yes_no)} z {len(flags)} pytań tak/nie")
        shares = _shares(labels[first][0], letters)
        answers = {k: {"noul": _shares(p, "YN")["Y"]} for k, p in zip(flags, yes_no)}
    except (KeyError, TypeError, AttributeError, StopIteration):
        raise MessageFailed("model lokalny odpowiedział w nieznanym kształcie") from None
    probabilities = dict(zip(keys, shares.values()))
    choice = max(probabilities, key=probabilities.get)
    return {
        "model": payload.get("model") or LOCAL_MODEL,
        "answers": {CATEGORY_QUESTION: {"choice": choice, "probabilities": probabilities}, **answers},
        "usage": {"input_tokens": payload.get("prompt_eval_count"), "output_tokens": payload.get("eval_count")},
    }


def _ask_ollama(request: dict, timeout: float, stop: threading.Event | None = None) -> dict:
    data = json.dumps(request, ensure_ascii=False).encode("utf-8")
    failures = 0
    while True:
        _check_stop(stop)
        try:
            status, _headers, raw = TRANSPORT(LOCAL_URL, data, {"Content-Type": "application/json"}, timeout)
        except OSError as exc:
            if isinstance(getattr(exc, "reason", exc), TimeoutError):
                raise MessageFailed(f"model lokalny nie odpowiedział w {timeout:.0f} s") from None
            raise Refused("Ollama nie odpowiada na tym komputerze: uruchom ją z menu Start "
                          "(instalacja: https://ollama.com/download)") from None
        if status == 200:
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise MessageFailed("odpowiedź 200 nie jest JSON-em") from None
        if status == 404:
            raise Refused(f"Ollama nie ma modelu {LOCAL_MODEL}: pobierz go poleceniem `ollama pull {LOCAL_MODEL}`")
        failures += 1
        if status < 500 or failures > TRANSIENT_RETRIES:
            raise MessageFailed(f"Ollama: HTTP {status}: {_error_detail(raw)}")
        pause(TRANSIENT_PAUSE_S, stop)


def post_local(body: dict, _key: str | None = None, stop: threading.Event | None = None) -> tuple[dict, float]:
    """The same contract as `post`, answered by the model on this computer."""
    request = to_local(body)
    started = time.monotonic()
    payload = _ask_ollama(request, LOCAL_TIMEOUT_S, stop)
    return from_local(payload, body), (time.monotonic() - started) * 1000


def load_local_model() -> None:
    """Load the model before the first email, so a missing Ollama or model refuses the run
    at once and the wait is not counted as the first email's time.

    It is unloaded first. Ollama reuses parts of earlier requests, and that moves the
    confidence by a few hundredths: from a fresh start the same inbox on the same computer
    gives the same numbers every time. Costs about 5 seconds."""
    unload = {"model": LOCAL_MODEL, "messages": [], "stream": False, "keep_alive": 0}
    request = {"model": LOCAL_MODEL, "messages": [{"role": "user", "content": "OK?"}], "stream": False,
               "think": False, "keep_alive": LOCAL_KEEP_ALIVE,
               "options": {"num_ctx": LOCAL_CONTEXT, "num_predict": 1}}
    outcome: list[BaseException | None] = []

    def work() -> None:
        try:
            _ask_ollama(unload, LOCAL_TIMEOUT_S)
            _ask_ollama(request, LOCAL_LOAD_TIMEOUT_S)
            outcome.append(None)
        except BaseException as exc:
            outcome.append(exc)

    # In a daemon thread, so Ctrl+C works while the model is still loading.
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    while thread.is_alive():
        thread.join(0.1)
    if isinstance(outcome[0], MessageFailed):
        raise Refused(str(outcome[0]))
    if outcome[0] is not None:
        raise outcome[0]


@dataclass(frozen=True)
class Engine:
    name: str           # the value of --model, saved with every answer as `dostawca`
    model: str
    concurrency: int
    send: Callable[..., tuple[dict, float]]


def engine(name: str) -> Engine:
    if name == "jev":
        return Engine("jev", MODEL, CONCURRENCY, post)
    return Engine("lokalny", LOCAL_MODEL, 1, post_local)  # one model, one email at a time


ENGINE_NAMES = ("lokalny", "jev")


# --- answer and decision -----------------------------------------------------------------

def _is_probability(value) -> bool:
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value) and 0 <= value <= 1)


def parse_answer(payload, prompt: Prompt) -> dict:
    """A provider response -> {kategoria, pewnosc, prawdopodobienstwa, flagi, tokeny_wejscia}.
    Anything incomplete or out of range is MessageFailed, never a guess."""
    if not isinstance(payload, dict) or not isinstance(payload.get("answers"), dict):
        raise MessageFailed("odpowiedź bez obiektu `answers`")
    answers = payload["answers"]
    cell = answers.get(CATEGORY_QUESTION)
    if not isinstance(cell, dict):
        raise MessageFailed(f"brak odpowiedzi na pytanie `{CATEGORY_QUESTION}`")
    choice = cell.get("choice")
    if choice not in prompt.category_keys:
        raise MessageFailed(f"kategoria `{choice}` spoza promptu")
    probs = cell.get("probabilities")
    if not isinstance(probs, dict) or choice not in probs:
        raise MessageFailed("brak prawdopodobieństwa wybranej kategorii")
    for key, value in probs.items():
        if key not in prompt.category_keys or not _is_probability(value):
            raise MessageFailed(f"zła wartość prawdopodobieństwa `{key}`: {value}")
    flags = {}
    for flag in prompt.flags:
        value = (answers.get(flag.key) or {}).get("noul") if isinstance(answers.get(flag.key), dict) else None
        if not _is_probability(value):
            raise MessageFailed(f"flaga `{flag.key}`: brak albo zła wartość ({value})")
        flags[flag.key] = float(value)
    usage = payload.get("usage")
    tokens = usage.get("input_tokens") if isinstance(usage, dict) else None
    if isinstance(tokens, bool) or not isinstance(tokens, int):
        tokens = None
    return {
        "kategoria": choice,
        "pewnosc": float(probs[choice]),
        "prawdopodobienstwa": {k: float(v) for k, v in probs.items()},
        "flagi": flags,
        "tokeny_wejscia": tokens,
    }


def _below(value: float, threshold: float) -> str:
    """0.597 rounds to 0.60, and "0.60 < 0.60" would look like a mistake."""
    return f"{value:.2f}" if f"{value:.2f}" != f"{threshold:.2f}" else f"{value:.4f}"


def decide(prompt: Prompt, answer: dict, threshold: float, guard_threshold: float) -> dict:
    """Where the email goes. The same rule as tools/mail-triage/decide.py."""
    category = prompt.category(answer["kategoria"])
    confidence = answer["pewnosc"]
    guard = answer["flagi"].get(prompt.guard_flag, 0.0)
    if confidence < threshold:
        route, reason = ROUTE_UNCERTAIN, f"pewność {_below(confidence, threshold)} < {threshold:.2f}"
    elif category.noise and guard >= guard_threshold:
        flag = f"{prompt.guard_flag} {guard:.2f} ≥ {guard_threshold:.2f}"
        route, reason = ROUTE_UNCERTAIN, f"bezpiecznik: {flag} przy kategorii szumu"
    else:
        route, reason = ROUTE_AUTO, None
    return {"route": route, "kategoria": category.key, "powod": reason}


def redecide(rows: list[dict], prompt: Prompt, threshold: float, guard_threshold: float) -> list[dict]:
    """Saved answers routed again under other thresholds. No new requests."""
    out = []
    for row in rows:
        if row.get("route") == ROUTE_ERROR or row.get("pewnosc") is None:
            out.append(row)
            continue
        answer = {"kategoria": row["kategoria"], "pewnosc": row["pewnosc"], "flagi": row.get("flagi") or {}}
        out.append({**row, **decide(prompt, answer, threshold, guard_threshold)})
    return out


def classify_one(message: dict, prompt: Prompt, key: str | None, threshold: float, guard_threshold: float,
                 stop: threading.Event, by: Engine | None = None) -> dict | None:
    by = by or engine("jev")
    if stop.is_set():
        return None
    record = {"id": message["id"]}
    try:
        payload, elapsed_ms = by.send(build_body(message, prompt), key, stop)
        answer = parse_answer(payload, prompt)
    except MessageFailed as exc:
        return {**record, "route": ROUTE_ERROR, "przyczyna": str(exc)}
    except Refused:
        stop.set()
        raise
    return {
        **record,
        **decide(prompt, answer, threshold, guard_threshold),
        "pewnosc": answer["pewnosc"],
        "prawdopodobienstwa": answer["prawdopodobienstwa"],
        "flagi": answer["flagi"],
        "tokeny_wejscia": answer["tokeny_wejscia"],
        "tokeny_wyjscia": 0,
        "czas_ms": round(elapsed_ms, 1),
        "model": payload.get("model") or by.model,
        "dostawca": by.name,
    }


def classify_all(inbox: list[dict], prompt: Prompt, key: str | None, threshold: float, guard_threshold: float,
                 on_row=None, by: Engine | None = None) -> list[dict]:
    """Every email, a few at a time; rows come back (and are shown) in inbox order.

    The workers are daemon threads and the main thread waits in short steps, so Ctrl+C
    stops the run at once: nothing new is sent, retries end, and the interpreter does not
    wait for requests still in flight. A refusal (key, rate limit) stops it the same way.
    """
    by = by or engine("jev")
    stop = threading.Event()
    results: list[dict | None] = [None] * len(inbox)
    done = [threading.Event() for _ in inbox]
    failures: list[BaseException] = []
    pending = list(range(len(inbox)))
    lock = threading.Lock()

    def worker() -> None:
        while not stop.is_set():
            with lock:
                if not pending:
                    return
                index = pending.pop(0)
            try:
                results[index] = classify_one(inbox[index], prompt, key, threshold, guard_threshold, stop, by)
            except BaseException as exc:  # a refusal, or a bug: either way the run stops
                failures.append(exc)
                stop.set()
            finally:
                done[index].set()

    workers = [threading.Thread(target=worker, daemon=True) for _ in range(min(by.concurrency, len(inbox)))]
    for thread in workers:
        thread.start()
    rows = []
    try:
        for index in range(len(inbox)):
            while not done[index].wait(0.1):
                if failures or not any(t.is_alive() for t in workers):
                    break
            if failures or results[index] is None:
                break
            rows.append(results[index])
            if on_row:
                on_row(results[index])
    except BaseException:
        stop.set()
        raise
    if failures:
        raise failures[0]
    return rows


# --- numbers -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Summary:
    total: int
    auto: int
    uncertain: int
    errors: int
    graded: int              # rows that have a reference
    auto_graded: int
    auto_correct: int
    actionable: int
    caught: int
    missed: tuple[str, ...]  # actionable by the reference, but sorted into noise or failed
    input_tokens: int | None
    answered: int
    median_ms: float | None
    model: str
    local: bool              # answered on this computer: no fee

    @property
    def cost_usd(self) -> float | None:
        if self.local:
            return 0.0
        if self.input_tokens is None:
            return None
        return self.input_tokens * PRICE_INPUT_USD / 1_000_000

    @property
    def cost_per_1000(self) -> float | None:
        if self.cost_usd is None or not self.answered:
            return None
        return self.cost_usd / self.answered * 1000


def is_caught(row: dict, prompt: Prompt) -> bool:
    """Is an email that needs action safe? An error is not: nobody will see that email."""
    if row["route"] == ROUTE_UNCERTAIN:
        return True
    return row["route"] == ROUTE_AUTO and row["kategoria"] in prompt.actionable_keys


def summarise(rows: list[dict], gold: dict[str, dict], prompt: Prompt) -> Summary:
    """The same counting as tools/mail-triage/evaluate.py."""
    actionable_keys = prompt.actionable_keys
    auto = uncertain = errors = graded = auto_graded = auto_correct = actionable = caught = 0
    missed, tokens, times = [], [], []
    answered = [r for r in rows if r["route"] != ROUTE_ERROR]
    for row in rows:
        route = row["route"]
        auto += route == ROUTE_AUTO
        uncertain += route == ROUTE_UNCERTAIN
        errors += route == ROUTE_ERROR
        ref = gold.get(row["id"])
        if ref is not None:
            graded += 1
            if route == ROUTE_AUTO:
                auto_graded += 1
                auto_correct += row["kategoria"] == ref["kategoria"]
            if ref["kategoria"] in actionable_keys:
                actionable += 1
                if is_caught(row, prompt):
                    caught += 1
                else:
                    missed.append(row["id"])
        if row.get("czas_ms") is not None:
            times.append(row["czas_ms"])
    if answered and all(r.get("tokeny_wejscia") is not None for r in answered):
        tokens = sum(r["tokeny_wejscia"] for r in answered)
    else:
        tokens = None
    return Summary(
        total=len(rows), auto=auto, uncertain=uncertain, errors=errors, graded=graded,
        auto_graded=auto_graded, auto_correct=auto_correct, actionable=actionable, caught=caught,
        missed=tuple(missed), input_tokens=tokens, answered=len(answered),
        median_ms=statistics.median(times) if times else None,
        model=(answered[0].get("model") if answered else None) or "—",
        # Answers saved before the local model existed carry no `dostawca`: they are Jev's.
        local=bool(answered) and all(r.get("dostawca") == "lokalny" for r in answered),
    )


# --- output ------------------------------------------------------------------------------

def _pct(num: int, den: int) -> str:
    return f"{num / den:.0%}" if den else "—"


def _usd(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.4f} USD" if value < 0.1 else f"{value:.2f} USD"


def _short(text: str, width: int) -> str:
    text = plain(text)
    return text if len(text) <= width else text[: width - 1] + "…"


def row_line(row: dict, message: dict | None, gold: dict[str, dict], prompt: Prompt) -> str:
    """One email in one line: the subject gives up its length so that the line fits the window."""
    title = (message or {}).get("temat", "")
    subject = _short(title, 48)
    route = row["route"]
    if route == ROUTE_ERROR:
        return f"{row['id']:<9} {'błąd':<13} {'':<14} {'':>4}     {subject}  ({row.get('przyczyna')})"
    ref = gold.get(row["id"])
    mark = ""
    if ref is not None:
        mark = "✓" if row["kategoria"] == ref["kategoria"] else f"✗ wzorzec: {ref['kategoria']}"
    if route == ROUTE_UNCERTAIN:
        reason = re.sub(r"^bezpiecznik: \S+ (\S+ ≥ \S+) .*$", r"bezpiecznik \1", str(row["powod"]))
        mark = f"{mark}  ({reason})".lstrip()
    head = f"{row['id']:<9} {ROUTE_NAMES[route]:<13} {row['kategoria']:<14} {row['pewnosc']:.2f}  "
    room = shutil.get_terminal_size((160, 30)).columns - 1 - len(head) - len(mark) - 2
    return f"{head}{_short(title, max(12, min(48, room)))}  {mark}".rstrip()


def render_summary(s: Summary, threshold: float, guard_threshold: float, rows: list[dict],
                   gold: dict[str, dict]) -> str:
    lines = [
        "",
        f"Wynik: {s.total} maili · model {s.model}{' na tym komputerze' if s.local else ''} · próg pewności {threshold:.2f} · bezpiecznik {guard_threshold:.2f}",
        f"  automatem:     {s.auto:>3}",
        f"  do człowieka:  {s.uncertain:>3}  ({_pct(s.uncertain, s.total)})",
        f"  błędy:         {s.errors:>3}",
    ]
    if s.graded:
        lines += [
            "",
            f"Sprawdzian na wzorcu ({s.graded} maili ocenionych wcześniej):",
            f"  trafnie automatem:      {s.auto_correct} z {s.auto_graded} ({_pct(s.auto_correct, s.auto_graded)})",
            f"  złapane do działania:   {s.caught} z {s.actionable} "
            "(kategoria do działania automatem albo do człowieka)",
        ]
        by_id = {r["id"]: r for r in rows}
        for msg_id in s.missed:
            r = by_id[msg_id]
            seen = "błąd" if r["route"] == ROUTE_ERROR else f"{r['kategoria']} {r['pewnosc']:.2f}"
            lines.append(f"  przeoczone: {msg_id} (model: {seen}; wzorzec: {gold[msg_id]['kategoria']})")
    if s.local:
        lines += ["", "Koszt: 0 USD, model działa na tym komputerze i nic z niego nie wychodzi."]
        if s.input_tokens is not None:
            lines.append(f"  {s.input_tokens} tokenów wejścia za {s.answered} maili")
        if s.median_ms is not None:
            lines.append(f"  mediana czasu odpowiedzi: {round(s.median_ms)} ms")
        return "\n".join(lines)
    lines += ["", "Koszt (" + PRICE_SOURCE + f": {PRICE_INPUT_USD} USD za 1 mln tokenów wejścia, wyjście bez opłat):"]
    if s.input_tokens is None:
        lines.append("  — (odpowiedzi bez liczby tokenów)")
    else:
        lines += [
            f"  {s.input_tokens} tokenów wejścia za {s.answered} maili = {_usd(s.cost_usd)}",
            f"  na 1000 maili: {_usd(s.cost_per_1000)}",
        ]
    if s.median_ms is not None:
        lines.append(f"  mediana czasu odpowiedzi: {round(s.median_ms)} ms")
    return "\n".join(lines)


def render_sweep(rows: list[dict], gold: dict[str, dict], prompt: Prompt, thresholds: list[float],
                 current: float, guard_threshold: float) -> str:
    table = [("Próg", "Automatem", "Trafnie automatem", "Do człowieka", "Złapane do działania")]
    for t in thresholds:
        s = summarise(redecide(rows, prompt, t, guard_threshold), gold, prompt)
        marker = " ←" if abs(t - current) < 1e-9 else ""
        accuracy = f"{s.auto_correct}/{s.auto_graded}" if s.graded else "—"
        caught = f"{s.caught}/{s.actionable}" if s.graded else "—"
        table.append((f"{t:.2f}{marker}", str(s.auto), accuracy, f"{s.uncertain} ({_pct(s.uncertain, s.total)})", caught))
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    lines = ["| " + " | ".join(f"{cell:<{w}}" for cell, w in zip(row, widths)) + " |" for row in table]
    lines.insert(1, "|" + "|".join("-" * (w + 2) for w in widths) + "|")
    return "\n".join([f"Te same odpowiedzi modelu, zmienia się tylko próg pewności (bezpiecznik {guard_threshold:.2f}).",
                      "", *lines])


def show(rows: list[dict], inbox: list[dict], gold: dict[str, dict], prompt: Prompt,
         threshold: float, guard_threshold: float) -> None:
    by_id = {m["id"]: m for m in inbox}
    for row in rows:
        print(row_line(row, by_id.get(row["id"]), gold, prompt))
    print(render_summary(summarise(rows, gold, prompt), threshold, guard_threshold, rows, gold))


def wrapped(text: str, indent: str = "") -> str:
    """Whole words at the end of a line, whatever the width of the terminal."""
    width = min(shutil.get_terminal_size((100, 30)).columns - 1, 120)
    return textwrap.fill(text, width, initial_indent="", subsequent_indent=indent, break_long_words=False)


def render_mail(message: dict, ref: dict | None, row: dict | None, prompt: Prompt) -> str:
    """One email the way the model sees it, then the reference category and the model's answer."""
    lines = [
        f"{message['id']}",
        wrapped(f"  Od:     {plain(message['nadawca'])}", " " * 10),
        wrapped(f"  Temat:  {plain(message['temat'])}", " " * 10),
        wrapped(f"  Treść:  {plain(message['snippet'])[:SNIPPET_LIMIT]}", " " * 10),
        "",
    ]
    if ref is not None:
        lines.append(f"  Wzorzec:   {ref['kategoria']}")
    if row is None:
        return "\n".join(lines).rstrip()
    if row["route"] == ROUTE_ERROR:
        return "\n".join([*lines, f"  Model:     błąd ({row.get('przyczyna')})"])
    mark = "" if ref is None else "  ✓" if ref["kategoria"] == row["kategoria"] else "  ✗"
    lines += [f"  Model:     {row['kategoria']}, pewność {row['pewnosc']:.2f}{mark}",
              f"  Decyzja:   {ROUTE_NAMES[row['route']]}" + (f" ({row['powod']})" if row.get("powod") else ""), ""]
    ranked = sorted((row.get("prawdopodobienstwa") or {}).items(), key=lambda kv: -kv[1])
    if len(ranked) > 4:     # the three that matter, and what is left for the others
        ranked = ranked[:3] + [("pozostałe", sum(value for _key_, value in ranked[3:]))]
    for key, value in ranked:
        lines.append(f"  {key:<17} {value:.2f}  {'█' * round(value * 40)}".rstrip())
    guard = (row.get("flagi") or {}).get(prompt.guard_flag)
    if guard is not None:
        lines.append("")
        lines.append(f"  {prompt.guard_flag + '?':<17} {guard:.2f}  {'█' * round(guard * 40)}  ← bezpiecznik")
    return "\n".join(lines)


def render_inbox(inbox: list[dict], gold: dict[str, dict], prompt: Prompt) -> str:
    """The inbox by the reference categories: how much is noise, how little needs action."""
    ids = [m["id"] for m in inbox]
    lines = [f"Skrzynka: {len(ids)} maili", ""]
    if not gold:
        return "\n".join([*lines, "Bez wzorca nie ma podziału na kategorie."])
    for cat in prompt.categories:
        count = sum(gold[i]["kategoria"] == cat.key for i in ids if i in gold)
        note = "  ← do działania" if cat.actionable else "  szum" if cat.noise else ""
        lines.append(f"  {cat.name:<15} {count:>3}  {'█' * count}{note}")
    by_id = {m["id"]: m for m in inbox}
    action = [i for i in ids if i in gold and gold[i]["kategoria"] in prompt.actionable_keys]
    lines += ["", f"Do działania: {len(action)} z {len(ids)}"]
    lines += [f"  {i}  {gold[i]['kategoria']:<14} {_short(by_id[i]['temat'], 60)}" for i in action]
    return "\n".join(lines)


def render_comparison(names: list[str], results: list[Summary]) -> str:
    """Two saved runs on the same emails, one column each."""
    def of(num: int, den: int) -> str:
        return f"{num} z {den}" if den else "—"

    table = [
        ("", [_short(n, 26) for n in names]),
        ("Model", [s.model for s in results]),
        ("Gdzie działa", ["na tym komputerze" if s.local else "w sieci, u dostawcy" for s in results]),
        ("Automatem", [str(s.auto) for s in results]),
        ("Trafnie automatem", [of(s.auto_correct, s.auto_graded) for s in results]),
        ("Do człowieka", [str(s.uncertain) for s in results]),
        ("Błędy", [str(s.errors) for s in results]),
        ("Złapane do działania", [of(s.caught, s.actionable) for s in results]),
        ("Przeoczone", [", ".join(s.missed) or "—" for s in results]),
        ("Czas na mail", ["—" if s.median_ms is None else f"{s.median_ms / 1000:.1f} s" for s in results]),
        ("Koszt 1000 maili", ["0 USD" if s.local else _usd(s.cost_per_1000) for s in results]),
    ]
    width = max(len(cell) for _label_, cells in table for cell in cells) + 3
    return "\n".join(f"  {label:<21} " + "".join(f"{cell:<{width}}" for cell in cells).rstrip()
                     for label, cells in table)


def write_rows(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


# --- commands ----------------------------------------------------------------------------

def read_key() -> str:
    key = os.environ.get(KEY_VAR, "").strip()
    if not key:
        raise Refused(
            f"brak klucza: ustaw zmienną {KEY_VAR} (PowerShell: $env:{KEY_VAR} = \"…\", "
            f"bash: export {KEY_VAR}=…). Klucz zakładasz w konsoli TypeSafe. "
            "Bez klucza i opłat działa model na tym komputerze: --model lokalny."
        )
    return key


def cmd_klucz(args) -> int:
    present = bool(os.environ.get(KEY_VAR, "").strip())
    print(f"{KEY_VAR}: {'jest' if present else 'brak'}")
    return EXIT_OK if present else EXIT_REFUSED


def cmd_prompt(args) -> int:
    prompt = load_prompt(args.prompt)
    inbox = read_inbox(args.skrzynka)
    message = inbox[0] if args.mail is None else _message(inbox, args.mail)
    body = build_body(message, prompt)
    if args.tylko:
        # The same text the local model gets, one part at a time.
        system, user = (m["content"] for m in to_local(body)["messages"])
        instruction, categories, questions, answer = system.split("\n\n")
        parts = {"mail": [user], "kategorie": [instruction, categories], "pytania": [questions, answer]}
        lines = "\n\n".join(parts[args.tylko]).split("\n")
        print("\n".join(wrapped(line, "    " if re.match(r"(\w =|\d\.) ", line) else "") for line in lines))
        return EXIT_OK
    if args.model == "jev":
        print(f"POST {API_URL}")
        print(f"Authorization: Bearer <klucz z {KEY_VAR}>")
        print(json.dumps(body, ensure_ascii=False, indent=2))
        return EXIT_OK
    request = to_local(body)
    system, user = (m["content"] for m in request.pop("messages"))
    print(f"POST {LOCAL_URL}  (ten komputer, bez klucza)")
    print(f"\n--- instrukcja, ta sama dla każdego maila ---\n{system}")
    print(f"\n--- mail {message['id']} ---\n{user}")
    print(f"\n--- ustawienia ---\n{json.dumps(request, ensure_ascii=False)}")
    return EXIT_OK


def _message(inbox: list[dict], mail_id: str) -> dict:
    message = next((m for m in inbox if m["id"] == mail_id), None)
    if message is None:
        raise Refused(f"w skrzynce nie ma maila {mail_id}")
    return message


def cmd_skrzynka(args) -> int:
    prompt = load_prompt(args.prompt)
    print(render_inbox(read_inbox(args.skrzynka), read_gold(args.wzorzec, prompt), prompt))
    return EXIT_OK


def cmd_mail(args) -> int:
    row = None
    if args.odpowiedzi is None:
        prompt = load_prompt(args.prompt)
        inbox, gold = read_inbox(args.skrzynka), read_gold(args.wzorzec, prompt)
    else:
        prompt, inbox, rows, gold = _saved(args)
        row = next((r for r in redecide(rows, prompt, args.prog, args.bezpiecznik) if r["id"] == args.id), None)
        if row is None:
            raise Refused(f"w {args.odpowiedzi} nie ma odpowiedzi na mail {args.id}")
    print(render_mail(_message(inbox, args.id), gold.get(args.id), row, prompt))
    return EXIT_OK


def cmd_uruchom(args) -> int:
    prompt = load_prompt(args.prompt)
    inbox = read_inbox(args.skrzynka)
    gold = read_gold(args.wzorzec, prompt)
    if args.limit is not None:
        inbox = inbox[: args.limit]
    by = engine(args.model)
    by_id = {m["id"]: m for m in inbox}
    if by.name == "jev":
        key = read_key()
        print(f"Wysyłam {len(inbox)} maili do {by.model}: z każdego tylko nadawca, temat i początek treści.\n")
    else:
        key = None
        print(f"Ładuję model {by.model} do pamięci…", flush=True)
        load_local_model()
        print(f"Segreguję {len(inbox)} maili na tym komputerze: nic z niego nie wychodzi.\n", flush=True)
    rows = classify_all(inbox, prompt, key, args.prog, args.bezpiecznik, by=by,
                        on_row=lambda r: print(row_line(r, by_id.get(r["id"]), gold, prompt), flush=True))
    write_rows(args.out, rows)
    print(render_summary(summarise(rows, gold, prompt), args.prog, args.bezpiecznik, rows, gold))
    print(f"\nOdpowiedzi zapisane w {args.out}: `wynik` i `progi` liczą z nich bez nowych zapytań.")
    return EXIT_OK


def read_answers(path: Path, prompt: Prompt) -> list[dict]:
    rows = read_jsonl(path, "odpowiedzi")
    for row in rows:
        if row.get("route") not in ROUTE_NAMES:
            raise Refused(f"{path}: mail {row['id']} bez poprawnego pola `route`")
        if row["route"] != ROUTE_ERROR and row.get("kategoria") not in prompt.category_keys:
            raise Refused(f"{path}: mail {row['id']} ma kategorię spoza promptu")
    return rows


def _saved(args) -> tuple[Prompt, list[dict], list[dict], dict[str, dict]]:
    prompt = load_prompt(args.prompt)
    inbox = read_inbox(args.skrzynka)
    gold = read_gold(args.wzorzec, prompt)
    return prompt, inbox, read_answers(args.odpowiedzi, prompt), gold


def cmd_wynik(args) -> int:
    prompt, inbox, rows, gold = _saved(args)
    rows = redecide(rows, prompt, args.prog, args.bezpiecznik)
    if args.pokaz == "wszystko":
        show(rows, inbox, gold, prompt, args.prog, args.bezpiecznik)
        return EXIT_OK
    summary = summarise(rows, gold, prompt)
    if args.pokaz == "podsumowanie":
        print(render_summary(summary, args.prog, args.bezpiecznik, rows, gold).lstrip("\n"))
        return EXIT_OK
    chosen = [r for r in rows if (r["route"] == ROUTE_UNCERTAIN if args.pokaz == "czlowiek" else r["id"] in summary.missed)]
    by_id = {m["id"]: m for m in inbox}
    for row in chosen:
        print(row_line(row, by_id.get(row["id"]), gold, prompt))
    what = "do człowieka" if args.pokaz == "czlowiek" else "przeoczone do działania"
    print(f"\nRazem {what}: {len(chosen)} z {summary.total}")
    return EXIT_OK


def cmd_porownaj(args) -> int:
    prompt = load_prompt(args.prompt)
    gold = read_gold(args.wzorzec, prompt)
    files = [args.pierwszy, args.drugi]
    runs = [redecide(read_answers(f, prompt), prompt, args.prog, args.bezpiecznik) for f in files]
    if {r["id"] for r in runs[0]} != {r["id"] for r in runs[1]}:
        raise Refused(f"{files[0]} i {files[1]} mają odpowiedzi na inne maile, więc nie da się ich porównać")
    print(render_comparison([f.name for f in files], [summarise(rows, gold, prompt) for rows in runs]))
    return EXIT_OK


def cmd_progi(args) -> int:
    prompt, _inbox, rows, gold = _saved(args)
    for t in args.progi:
        if not 0.0 <= t <= 1.0:
            raise Refused(f"próg {t} spoza zakresu 0–1")
    print(render_sweep(rows, gold, prompt, args.progi, args.prog, args.bezpiecznik))
    return EXIT_OK


def _probability(value: str) -> float:
    number = float(value)
    if not 0.0 <= number <= 1.0:
        raise argparse.ArgumentTypeError(f"wartość z przedziału 0–1, nie {value}")
    return number


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="segreguj.py", description=__doc__.split("\n\n")[0])
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--skrzynka", type=Path, default=default_file("probka.jsonl"),
                        help="plik skrzynki (JSONL: id, nadawca, temat, snippet)")
    common.add_argument("--wzorzec", type=Path, default=default_file("wzorzec.jsonl"),
                        help="oceny człowieka (JSONL: id, kategoria, flagi); bez pliku nie ma sprawdzianu")
    common.add_argument("--prompt", type=Path, default=HERE / "prompt.toml")
    common.add_argument("--prog", type=_probability, default=DEFAULT_THRESHOLD, help="próg pewności")
    common.add_argument("--bezpiecznik", type=_probability, default=DEFAULT_GUARD_THRESHOLD,
                        help="próg flagi-bezpiecznika przy kategoriach szumu")
    choice = argparse.ArgumentParser(add_help=False)
    choice.add_argument("--model", choices=ENGINE_NAMES, default="lokalny",
                        help=f"lokalny: {LOCAL_MODEL} przez Ollama, za darmo (domyślnie); jev: płatny, z kluczem")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("klucz", help=f"tylko dla --model jev: czy zmienna {KEY_VAR} jest ustawiona (bez wartości)"
                   ).set_defaults(func=cmd_klucz)

    p = sub.add_parser("prompt", parents=[common, choice], help="zapytanie dla jednego maila, tak jak idzie do modelu")
    p.add_argument("--mail", default=None, help="id maila (domyślnie pierwszy)")
    p.add_argument("--tylko", choices=("mail", "kategorie", "pytania"), default=None,
                   help="jedna część tekstu, który dostaje model")
    p.set_defaults(func=cmd_prompt)

    p = sub.add_parser("skrzynka", parents=[common], help="co jest w skrzynce, według wzorca")
    p.set_defaults(func=cmd_skrzynka)

    p = sub.add_parser("mail", parents=[common], help="jeden mail, a z --odpowiedzi także odpowiedź modelu")
    p.add_argument("id")
    p.add_argument("--odpowiedzi", type=Path, default=None, help="plik zapisany przez `uruchom`")
    p.set_defaults(func=cmd_mail)

    p = sub.add_parser("uruchom", parents=[common, choice], help="segregacja skrzynki przez model")
    p.add_argument("--limit", type=int, default=None, help="tylko pierwsze N maili")
    p.add_argument("--out", type=Path, default=Path("odpowiedzi.jsonl"), help="gdzie zapisać odpowiedzi")
    p.set_defaults(func=cmd_uruchom)

    p = sub.add_parser("wynik", parents=[common], help="wynik z zapisanych odpowiedzi, bez sieci")
    p.add_argument("odpowiedzi", type=Path)
    p.add_argument("--pokaz", choices=("wszystko", "czlowiek", "przeoczone", "podsumowanie"), default="wszystko",
                   help="tylko część wyniku")
    p.set_defaults(func=cmd_wynik)

    p = sub.add_parser("porownaj", parents=[common], help="dwa zapisane przebiegi obok siebie, bez sieci")
    p.add_argument("pierwszy", type=Path)
    p.add_argument("drugi", type=Path)
    p.set_defaults(func=cmd_porownaj)

    p = sub.add_parser("progi", parents=[common], help="przegląd progów na zapisanych odpowiedziach, bez sieci")
    p.add_argument("odpowiedzi", type=Path)
    p.add_argument("--progi", type=_probability, nargs="+", default=list(DEFAULT_SWEEP))
    p.set_defaults(func=cmd_progi)
    return parser.parse_args(argv)


def utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv=None) -> int:
    utf8_console()
    args = parse_args(argv)
    try:
        return args.func(args)
    except Refused as exc:
        print(f"odmowa: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except KeyboardInterrupt:
        print()
        print("przerwane: nic nie zapisałem. Zapisane wcześniej odpowiedzi pokaże "
              "`python segreguj.py wynik <plik>`.", file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
