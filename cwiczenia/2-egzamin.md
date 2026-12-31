# Ćwiczenie 2. Egzamin dla modelu (certyfikacja sędziego)

**Efekt:** wiesz, czy modelowi wolno oddać pocztę i przy jakim progu. **Czas:** 20 minut na
zmyślonych mailach. Model gra tu rolę sędziego: wydaje werdykt o każdym mailu. Zanim mu
zaufasz, sam musi zdać egzamin.

## Zasady

Ustalasz je przed egzaminem. Model zdaje, gdy przy jakimś progu jednocześnie:

- żaden ważny mail nie zginął (ważny to `do_odpowiedzi` albo `do_zrobienia`);
- co najmniej 90% decyzji automatu zgadza się z oceną człowieka;
- człowiek czyta najwyżej połowę maili.

Próbka musi mieć co najmniej 5 ważnych maili. Zasady stoją na początku `sedzia.py`.

## Krok 1. Model oblewa

```bash
python sedzia.py egzamin odpowiedzi-proba.jsonl
```

Zapisane odpowiedzi darmowego modelu nie zdają przy żadnym progu. Zobacz, co przegapił:

```bash
python segreguj.py wynik odpowiedzi-proba.jsonl --pokaz przeoczone
python segreguj.py mail demo-52 --odpowiedzi odpowiedzi-proba.jsonl
```

## Krok 2. Poprawiasz opis, nie model

Skopiuj `prompt.toml` do `moj-prompt.toml` i dopisz w kryterium `do_zrobienia`, jakie maile tam
należą. Pisz o rodzaju maila, nie o tym jednym. Nasza wersja leży w
`cwiczenia/prompt-poprawiony.toml`, ale najpierw spróbuj sam.

```bash
python segreguj.py uruchom --prompt moj-prompt.toml --out odpowiedzi-moje.jsonl
python sedzia.py egzamin odpowiedzi-moje.jsonl --prompt moj-prompt.toml --zapisz moja/certyfikat-demo.json
```

Bez modelu na komputerze użyj naszych odpowiedzi:

```bash
python sedzia.py egzamin odpowiedzi-poprawione.jsonl --prompt cwiczenia/prompt-poprawiony.toml --zapisz moja/certyfikat-demo.json
```

Jedno zdanie więcej w opisie i ten sam darmowy model zdaje przy progu 0,85.

## Krok 3. Nowe maile

Opis poprawialiśmy, patrząc na pomyłki, więc wynik na tych samych mailach jest zawyżony. Uczciwy
sprawdzian to maile, których nie widzieliśmy przy poprawianiu. Próg jest już ustalony:

```bash
python segreguj.py uruchom --skrzynka nowe.jsonl --wzorzec nowe-wzorzec.jsonl --prompt cwiczenia/prompt-poprawiony.toml --out odpowiedzi-moje-nowe.jsonl
python sedzia.py egzamin odpowiedzi-moje-nowe.jsonl --skrzynka nowe.jsonl --wzorzec nowe-wzorzec.jsonl --prompt cwiczenia/prompt-poprawiony.toml --prog 0.85
```

Bez modelu: w drugiej komendzie podaj `odpowiedzi-nowe.jsonl`.

## Z agentem

```text
Przeczytaj AGENTS.md i cwiczenia/2-egzamin.md. Przeprowadź mnie przez to ćwiczenie krok po
kroku: uruchamiaj komendy, a po każdej powiedz prostym językiem, co wyszło. Przy poprawianiu
opisu kategorii najpierw zapytaj mnie, co ja uważam za ważny mail, i dopiero potem zaproponuj
zdanie. Nie pokazuj mi od razu pliku prompt-poprawiony.toml.
```

## Co warto zapamiętać

- Egzamin zdaje **model razem z opisem i progiem**. Zmieniasz jedno z nich, powtarzasz egzamin.
- Sześć ważnych maili to mało. Komplet 6 z 6 nie znaczy, że model nigdy żadnego nie zgubi;
  `egzamin` wypisuje, ile może gubić naprawdę.
- Płatny Jev na tych samych mailach zdaje bez żadnej poprawki:
  `python sedzia.py egzamin odpowiedzi-jev.jsonl`.
