# Ćwiczenie 3. Triaż twojej poczty

**Efekt:** nowe maile w twojej skrzynce dostają etykiety, a te, których model nie jest pewny,
czekają pod etykietą „Sprawdź”. **Czas:** około godziny, z czego pół godziny to twoje oceny.

## Czego potrzebujesz

- Ćwiczenia 1, czyli działającego modelu na komputerze.
- Agenta, który widzi pliki na twoim komputerze **i** twoją pocztę: Claude (aplikacja, zakładka
  Code, albo Claude Code w terminalu) z podłączonym konektorem Gmail. Konektor włączasz
  w ustawieniach Claude, w części z konektorami. Sam czat w przeglądarce nie wystarczy, bo nie
  uruchomi modelu na twoim komputerze.
- W ChatGPT potrzebujesz Codexa z dostępem do Gmaila. Tej drogi nie sprawdziliśmy. Jeśli agent
  nie potrafi nadać etykiety, zostaje ci lista z podziałem na etykiety.

Nie chcesz podłączać poczty? Przejdź do ostatniej części: to samo na zmyślonych mailach.

## Kto zobaczy twoją pocztę

- **Dostawca agenta** (Anthropic albo OpenAI), bo to agent pobiera maile. Prosimy go o nadawcę,
  temat i początek treści, ale konektor może mu oddać więcej.
- **Model oceniający** działa u ciebie i niczego nie wysyła. Z `--model jev` te trzy pola idą
  też do TypeSafe.

Poczty firmowej nie podłączaj bez zgody firmy.

## Krok 1. Próbka

Wklej agentowi:

```text
Przeczytaj AGENTS.md. Pobierz z mojego Gmaila próbkę 40 maili z ostatnich 60 dni i zapisz ją
w moja/proba.jsonl, jeden mail w wierszu: {"id", "nadawca", "temat", "snippet"}. "id" to
identyfikator wiadomości, nie wątku, a "snippet" to początek treści, najwyżej 300 znaków.
Weź 10 maili, na które odpisałem albo które wymagały ode mnie ruchu, a pozostałe 30 losowo ze
skrzynki odbiorczej. Wymieszaj kolejność. Nie oceniaj tych maili i nic nie zmieniaj w skrzynce.
Na koniec podaj tylko liczbę zapisanych maili.
```

## Krok 2. Opisz siebie

Skopiuj `cwiczenia/prompt-poprawiony.toml` do `moja/prompt.toml`. W polu `instrukcja` zamiast
Marka Wrony opisz po angielsku siebie: czym się zajmujesz i kto do ciebie pisze. Agent może to
przetłumaczyć.

## Krok 3. Twoje oceny

To robisz sam, zanim zobaczysz odpowiedzi modelu. Jeden mail, jedna cyfra, około 30 sekund:

```bash
python sedzia.py ocen --skrzynka moja/proba.jsonl --wzorzec moja/wzorzec.jsonl --prompt moja/prompt.toml
```

Możesz przerwać literą `q` i wrócić tą samą komendą.

## Krok 4. Egzamin

```bash
python segreguj.py uruchom --skrzynka moja/proba.jsonl --wzorzec moja/wzorzec.jsonl --prompt moja/prompt.toml --out moja/odpowiedzi.jsonl
python sedzia.py egzamin moja/odpowiedzi.jsonl --skrzynka moja/proba.jsonl --wzorzec moja/wzorzec.jsonl --prompt moja/prompt.toml --zapisz moja/certyfikat.json
```

- **Zdany:** masz certyfikat. Idź do kroku 5.
- **Niezdany:** obejrzyj przeoczone maile, popraw opis kategorii w `moja/prompt.toml` i powtórz
  krok 4. Po dwóch, trzech próbach przestań poprawiać i użyj triażu próbnego z kroku 5.

## Krok 5. Triaż nowych maili

```text
Przeczytaj AGENTS.md i zrób triaż mojej poczty:
1. Pobierz z Gmaila nieprzeczytane maile ze skrzynki odbiorczej z ostatnich 3 dni, które nie
   mają żadnej etykiety zaczynającej się od "Triaż". Zapisz je w moja/nowe.jsonl w tym samym
   formacie co moja/proba.jsonl.
2. Uruchom: python sedzia.py triaz --skrzynka moja/nowe.jsonl --prompt moja/prompt.toml --certyfikat moja/certyfikat.json --out moja/etykiety.jsonl
3. Pokaż mi wynik i zapytaj, czy nadać etykiety.
4. Po mojej zgodzie załóż brakujące etykiety i nadaj każdej wiadomości etykietę z pliku
   moja/etykiety.jsonl. Etykieta idzie na wiadomość, nie na wątek.
5. Napisz, ile etykiet nadałeś i czy któraś się nie udała.
```

Bez certyfikatu w punkcie 2 zamiast `--certyfikat moja/certyfikat.json` wpisz `--probny`.
Etykiety nazywają się wtedy „Triaż próbny/…” i są tylko podpowiedzią: przeglądasz wszystko.

## Krok 6. Na co dzień

- Prompt z kroku 5 wklejasz rano, kiedy chcesz przejrzeć pocztę.
- Przez pierwsze dwa tygodnie zaglądaj też pod „Newsletter”, „Powiadomienie” i „Promo”. Ważny
  mail w tym miejscu dopisz do `moja/proba.jsonl` i oceń, a potem powtórz egzamin.
- Certyfikat przestaje działać, gdy zmienisz prompt albo model. Tak ma być.

## To samo bez podłączania poczty

Certyfikat masz z ćwiczenia 2, a 20 nowych maili leży w `nowe.jsonl`:

```bash
python sedzia.py triaz --skrzynka nowe.jsonl --prompt cwiczenia/prompt-poprawiony.toml --certyfikat moja/certyfikat-demo.json --out moja/etykiety-demo.jsonl
```

Jeśli w ćwiczeniu 2 zdawałeś na własnym prompcie, podaj tu `moj-prompt.toml`.
