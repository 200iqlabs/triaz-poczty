#!/usr/bin/env python3
"""Certify the model that sorts your mail, then let it sort new mail.

    python sedzia.py ocen  --skrzynka moja/proba.jsonl --wzorzec moja/wzorzec.jsonl
    python segreguj.py uruchom --skrzynka moja/proba.jsonl --wzorzec moja/wzorzec.jsonl --out moja/odpowiedzi.jsonl
    python sedzia.py egzamin moja/odpowiedzi.jsonl --skrzynka moja/proba.jsonl --wzorzec moja/wzorzec.jsonl --zapisz moja/certyfikat.json
    python sedzia.py triaz --skrzynka moja/nowe.jsonl --certyfikat moja/certyfikat.json --out moja/etykiety.jsonl

`ocen` shows one email at a time and asks a human for the category, before anyone sees what
the model said. `egzamin` looks for the lowest confidence threshold at which the model passes
the rules below, and writes a certificate. `triaz` sorts new mail with exactly the model,
prompt and thresholds from the certificate, and writes one label per email. Without a
certificate there is `triaz --probny`: the same work under a different label name, so nobody
mistakes a suggestion for a sorted inbox. It never touches
a mailbox: labels are applied by whoever reads the file (see cwiczenia/3-triaz.md).

Exit codes: 0 done (also: exam passed), 1 exam failed, 2 refused, 130 interrupted.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import sys
from pathlib import Path

import segreguj as sg

# The rules of the exam. Change them before the exam, not after you have seen the result.
MIN_ACTIONABLE = 5          # fewer important emails than this prove nothing
MIN_AUTO_CORRECT = 0.90     # share of automatic decisions that agree with the human
MAX_HUMAN = 0.50            # above this the model saves too little reading
THRESHOLDS = tuple(t / 100 for t in range(50, 100, 5)) + (0.99,)

LABEL_ROOT = "Triaż"
TRIAL_ROOT = "Triaż próbny"
CHECK = "Sprawdź"
TRIAL_THRESHOLD = 0.90
EXIT_FAILED = 1


# --- the exam ----------------------------------------------------------------------------

def failures(s: sg.Summary) -> list[str]:
    """Which rules this result breaks. Empty: passed."""
    out = []
    if s.caught < s.actionable:
        out.append(f"przeoczone ważne: {', '.join(s.missed)}")
    if not s.auto_graded or s.auto_correct / s.auto_graded < MIN_AUTO_CORRECT:
        out.append(f"trafnie automatem {sg._pct(s.auto_correct, s.auto_graded)}, a trzeba {MIN_AUTO_CORRECT:.0%}")
    if s.uncertain / s.total > MAX_HUMAN:
        out.append(f"do człowieka {s.uncertain / s.total:.0%}, a wolno {MAX_HUMAN:.0%}")
    if s.errors:
        out.append(f"maile bez odpowiedzi modelu: {s.errors}")
    return out


def possible_miss_rate(caught: int) -> float:
    """With `caught` out of `caught` important emails safe, the true share of missed ones
    can still be this high (95% one-sided bound)."""
    return 1 - 0.05 ** (1 / caught)


def find_threshold(rows, gold, prompt, guard: float, thresholds=THRESHOLDS) -> tuple[float | None, list[tuple[float, sg.Summary, list[str]]]]:
    """The lowest threshold that passes, and every threshold tried."""
    tried = []
    for threshold in thresholds:
        s = sg.summarise(sg.redecide(rows, prompt, threshold, guard), gold, prompt)
        tried.append((threshold, s, failures(s)))
    return next((t for t, _s, broken in tried if not broken), None), tried


def prompt_hash(path: Path) -> str:
    # Line endings differ between systems; the text the model reads does not.
    return hashlib.sha256(Path(path).read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def cmd_egzamin(args) -> int:
    prompt = sg.load_prompt(args.prompt)
    inbox = sg.read_inbox(args.skrzynka)
    gold = sg.read_gold(args.wzorzec, prompt)
    rows = sg.read_answers(args.odpowiedzi, prompt)
    ids = {m["id"] for m in inbox}
    if {r["id"] for r in rows} != ids:
        raise sg.Refused(f"{args.odpowiedzi} nie ma odpowiedzi na dokładnie te maile, które są w {args.skrzynka}")
    if ids - gold.keys():
        raise sg.Refused(f"{len(ids - gold.keys())} maili nie ma oceny we wzorcu {args.wzorzec}: dokończ `sedzia.py ocen`")
    important = sum(gold[i]["kategoria"] in prompt.actionable_keys for i in ids)
    if important < MIN_ACTIONABLE:
        raise sg.Refused(f"ważnych maili jest {important}, a do egzaminu trzeba co najmniej {MIN_ACTIONABLE}: "
                         "dobierz do próbki maile, na które odpisałeś albo które wymagały ruchu")
    engines = {r.get("dostawca") for r in rows if r["route"] != sg.ROUTE_ERROR}
    models = {r.get("model") for r in rows if r["route"] != sg.ROUTE_ERROR}
    if len(engines) != 1 or len(models) != 1 or not engines <= set(sg.ENGINE_NAMES):
        raise sg.Refused(f"{args.odpowiedzi}: odpowiedzi muszą pochodzić od jednego modelu, z komendy `uruchom`")

    threshold, tried = find_threshold(
        rows, gold, prompt, args.bezpiecznik, THRESHOLDS if args.prog is None else (args.prog,))
    print(f"Egzamin: {len(ids)} maili, w tym {important} ważnych · model {next(iter(models))}\n")
    print("  Próg   Ważne złapane   Trafnie automatem   Do człowieka   Wynik")
    for t, s, broken in tried:
        caught = f"{s.caught} z {s.actionable}"
        correct = f"{s.auto_correct} z {s.auto_graded} ({sg._pct(s.auto_correct, s.auto_graded)})"
        print(f"  {t:.2f}   {caught:<15} {correct:<19} {sg._pct(s.uncertain, s.total):<14} {'nie' if broken else 'ZDANY'}")
    unchecked = sum(not gold[i].get("przejrzane") for i in ids)
    if unchecked:
        print(f"\nUwaga: {unchecked} ocen we wzorcu nie sprawdził człowiek.")

    if threshold is None:
        best = min(tried, key=lambda x: (len(x[1].missed), len(x[2])))
        print(f"\nNIEZDANY. Najbliżej było przy progu {best[0]:.2f}:")
        for broken in best[2]:
            print(f"  - {broken}")
        print("\nCo zmienić: opis kategorii w prompt.toml, model albo dane, które widzi. Potem jeszcze raz `uruchom` i egzamin.")
        if args.zapisz and args.zapisz.exists():
            print(f"Uwaga: {args.zapisz} pochodzi z wcześniejszego egzaminu. Ten go nie zmienił.")
        return EXIT_FAILED

    print(f"\nZDANY przy progu {threshold:.2f}.")
    print(f"To mała próba: przy {important} ważnych mailach bez pomyłki model może w praktyce gubić "
          f"nawet {possible_miss_rate(important):.0%} ważnych. Dlatego przez pierwsze tygodnie sprawdzaj też to, co poszło automatem.")
    if args.zapisz:
        certificate = {
            "data": datetime.date.today().isoformat(),
            "dostawca": next(iter(engines)),
            "model": next(iter(models)),
            "prog": threshold,
            "bezpiecznik": args.bezpiecznik,
            "prompt_sha256": prompt_hash(args.prompt),
            "maili": len(ids),
            "waznych": important,
        }
        args.zapisz.parent.mkdir(parents=True, exist_ok=True)
        args.zapisz.write_text(json.dumps(certificate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Certyfikat zapisany w {args.zapisz}.")
    return sg.EXIT_OK


# --- a human grades ----------------------------------------------------------------------

def cmd_ocen(args) -> int:
    prompt = sg.load_prompt(args.prompt)
    inbox = sg.read_inbox(args.skrzynka)
    gold = sg.read_gold(args.wzorzec, prompt)
    todo = [m for m in inbox if m["id"] not in gold]
    if not todo:
        print(f"Wszystkie {len(inbox)} maili ma już ocenę w {args.wzorzec}.")
        return sg.EXIT_OK
    args.wzorzec.parent.mkdir(parents=True, exist_ok=True)
    menu = "\n".join(f"  {n}  {c.name}{'  (ważny)' if c.actionable else ''}"
                     for n, c in enumerate(prompt.categories, start=1))
    print(f"Do oceny: {len(todo)} z {len(inbox)}. Cyfra i Enter, q kończy. Każda ocena zapisuje się od razu.")
    for number, message in enumerate(todo, start=1):
        print(f"\n[{number}/{len(todo)}] {sg.render_mail(message, None, None, prompt)}\n\n{menu}")
        while True:
            try:
                choice = input("> ").strip().lower()
            except EOFError:
                choice = "q"
            if choice == "q":
                print(f"\nZostało {len(todo) - number + 1}. Ta sama komenda zacznie od następnego.")
                return sg.EXIT_OK
            if choice.isdecimal() and 1 <= int(choice) <= len(prompt.categories):
                break
            print(f"Wpisz cyfrę od 1 do {len(prompt.categories)} albo q.")
        row = {"id": message["id"], "kategoria": prompt.categories[int(choice) - 1].key, "przejrzane": True}
        with args.wzorzec.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"\nGotowe. Oceny są w {args.wzorzec}.")
    return sg.EXIT_OK


# --- new mail ----------------------------------------------------------------------------

def read_certificate(path: Path, prompt_path: Path) -> dict:
    try:
        cert = json.loads(Path(path).read_text(encoding="utf-8"))
        engine, model = cert["dostawca"], cert["model"]
        thresholds = float(cert["prog"]), float(cert["bezpiecznik"])
        digest = cert["prompt_sha256"]
    except OSError:
        raise sg.Refused(f"nie ma certyfikatu {path}: najpierw model musi zdać `sedzia.py egzamin`") from None
    except (ValueError, KeyError, TypeError):
        raise sg.Refused(f"{path} nie jest certyfikatem z `sedzia.py egzamin`") from None
    if engine not in sg.ENGINE_NAMES or not all(0 <= t <= 1 for t in thresholds):
        raise sg.Refused(f"{path} nie jest certyfikatem z `sedzia.py egzamin`")
    if digest != prompt_hash(prompt_path):
        raise sg.Refused("prompt zmienił się od egzaminu, więc certyfikat nie obowiązuje: powtórz `uruchom` i `egzamin`")
    if engine == "lokalny" and model != sg.LOCAL_MODEL:
        raise sg.Refused(f"certyfikat ma {model}, a skrypt używa {sg.LOCAL_MODEL}: powtórz egzamin")
    return cert


def label(row: dict, prompt: sg.Prompt, root: str = LABEL_ROOT) -> str:
    """One label per email. Anything the model is not trusted with goes to a human."""
    name = prompt.category(row["kategoria"]).name if row["route"] == sg.ROUTE_AUTO else CHECK
    return f"{root}/{name}"


def cmd_triaz(args) -> int:
    prompt = sg.load_prompt(args.prompt)
    if args.probny:
        by = sg.engine(args.model)
        cert = {"dostawca": by.name, "model": None, "prog": TRIAL_THRESHOLD, "bezpiecznik": sg.DEFAULT_GUARD_THRESHOLD}
        root, basis = TRIAL_ROOT, "bez certyfikatu: to tylko podpowiedzi, przejrzyj wszystko"
    else:
        cert = read_certificate(args.certyfikat, args.prompt)
        root, basis = LABEL_ROOT, f"certyfikat z {cert.get('data')}"
    inbox = sg.read_inbox(args.skrzynka)
    by = sg.engine(cert["dostawca"])
    if by.name == "jev":
        key = sg.read_key()
        print(f"Wysyłam {len(inbox)} maili do {by.model}: z każdego tylko nadawca, temat i początek treści.")
    else:
        key = None
        print(f"Ładuję model {by.model} do pamięci…", flush=True)
        sg.load_local_model()
    rows = sg.classify_all(inbox, prompt, key, cert["prog"], cert["bezpiecznik"], by=by)
    changed = {r["model"] for r in rows if r["route"] != sg.ROUTE_ERROR} - {cert["model"]}
    if changed and not args.probny:
        raise sg.Refused(f"odpowiada {', '.join(sorted(changed))}, a certyfikat ma {cert['model']}: powtórz egzamin")
    by_id = {m["id"]: m for m in inbox}
    order = [f"{root}/{c.name}" for c in prompt.categories if c.actionable] + [f"{root}/{CHECK}"]
    order += [f"{root}/{c.name}" for c in prompt.categories if not c.actionable]
    labels = [{"id": r["id"], "etykieta": label(r, prompt, root), "powod": r.get("powod") or r.get("przyczyna")} for r in rows]
    sg.write_rows(args.out, labels)
    print(f"\nTriaż: {len(rows)} maili · {cert['model'] or by.model} · próg {cert['prog']:.2f} · {basis}")
    for name in order:
        chosen = [r for r in labels if r["etykieta"] == name]
        if chosen:
            print(f"\n{name}: {len(chosen)}")
            for r in chosen:
                mail = by_id[r["id"]]
                print(f"  {sg._short(mail['temat'], 60)}  ·  {sg._short(mail['nadawca'], 40)}")
    print(f"\nEtykiety zapisane w {args.out}. W skrzynce nic się jeszcze nie zmieniło.")
    return sg.EXIT_OK


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="sedzia.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    prompt = argparse.ArgumentParser(add_help=False)
    prompt.add_argument("--prompt", type=Path, default=sg.HERE / "prompt.toml")

    p = sub.add_parser("ocen", parents=[prompt], help="oceniasz maile sam, po jednym")
    p.add_argument("--skrzynka", type=Path, required=True)
    p.add_argument("--wzorzec", type=Path, required=True, help="tu zapisują się twoje oceny")
    p.set_defaults(func=cmd_ocen)

    p = sub.add_parser("egzamin", parents=[prompt], help="czy model zdaje i przy jakim progu")
    p.add_argument("odpowiedzi", type=Path, help="plik zapisany przez `segreguj.py uruchom`")
    p.add_argument("--skrzynka", type=Path, default=sg.default_file("probka.jsonl"))
    p.add_argument("--wzorzec", type=Path, default=sg.default_file("wzorzec.jsonl"))
    p.add_argument("--bezpiecznik", type=sg._probability, default=sg.DEFAULT_GUARD_THRESHOLD)
    p.add_argument("--prog", type=sg._probability, default=None,
                   help="sprawdź tylko ten próg: egzamin na nowych mailach, z progiem z certyfikatu")
    p.add_argument("--zapisz", type=Path, default=None, help="gdzie zapisać certyfikat, gdy model zda")
    p.set_defaults(func=cmd_egzamin)

    p = sub.add_parser("triaz", parents=[prompt], help="nowe maile, model z certyfikatu")
    p.add_argument("--skrzynka", type=Path, required=True)
    how = p.add_mutually_exclusive_group(required=True)
    how.add_argument("--certyfikat", type=Path, help="z `egzamin --zapisz`; model i próg bierze stąd")
    how.add_argument("--probny", action="store_true", help="bez zdanego egzaminu: podpowiedzi pod inną nazwą etykiet")
    p.add_argument("--model", choices=sg.ENGINE_NAMES, default="lokalny", help="tylko z --probny")
    p.add_argument("--out", type=Path, default=Path("etykiety.jsonl"))
    p.set_defaults(func=cmd_triaz)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    sg.utf8_console()
    args = parse_args(argv)
    try:
        return args.func(args)
    except sg.Refused as exc:
        print(f"odmowa: {exc}", file=sys.stderr)
        return sg.EXIT_REFUSED
    except KeyboardInterrupt:
        print("\nprzerwane.", file=sys.stderr)
        return sg.EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
