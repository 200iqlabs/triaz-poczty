# Tani model decyduje, człowiek zatwierdza

Segregacja poczty tanim modelem: najpierw na zmyślonej skrzynce, potem na twojej. Materiał do
warsztatu w społeczności AI Ninjas, 14.01.2027 · 200IQ LABS.

## Zacznij tutaj

| Ćwiczenie | Co masz na końcu | Czego trzeba |
|---|---|---|
| [1. Uruchom demo u siebie](cwiczenia/1-demo.md) | pokaz z warsztatu działa na twoim komputerze | Python i Ollama, za darmo |
| [2. Egzamin dla modelu](cwiczenia/2-egzamin.md) | wiesz, czy modelowi wolno oddać pocztę i przy jakim progu | jak wyżej |
| [3. Triaż twojej poczty](cwiczenia/3-triaz.md) | nowe maile dostają etykiety, a wątpliwe czekają na ciebie | Claude z konektorem Gmail; bez niego to samo na zmyślonych mailach |

Każde ćwiczenie ma gotowy prompt do wklejenia i komendy do uruchomienia ręcznie. Agent, który
otworzy to repozytorium, czyta zasady z `AGENTS.md`: niczego nie wysyła i nie kasuje.

## Jak to działa

Skrypt bierze 60 zmyślonych maili i o każdy pyta mały model językowy, który działa na twoim
komputerze: bez konta, bez opłat i bez wysyłania poczty gdziekolwiek. Model wybiera kategorię
i mówi, jak jest jej pewny. Potem **próg pewności** rozstrzyga: mail z pewnością co najmniej
0,60 dostaje kategorię automatem, reszta idzie do człowieka. Na koniec skrypt porównuje decyzje
ze wzorcem, czyli z ocenami zrobionymi wcześniej na pełnej treści (to jest **sprawdzian**).

Najszybciej poznasz całość, uruchamiając prowadzony pokaz, ten sam co na warsztacie:

```bash
python pokaz.py
```

Pokaz zaczyna od budowy testu: jakie są pliki, skąd wzięły się maile i co robią najważniejsze
fragmenty programu. Potem puszcza całą skrzynkę przez model. Każdy krok mówi, co się zaraz stanie,
uruchamia jedną komendę i pokazuje, na co patrzeć. Enter idzie dalej, `b` wraca, `q` kończy. Bez zainstalowanego modelu użyj `python pokaz.py --zapas`:
pokaz weźmie odpowiedzi zapisane w paczce.

Jedną opcją przełączysz go na płatny model w sieci (Jev z TypeSafe) i na tym samym sprawdzianie
zobaczysz, za co się tam płaci.

## Co jest w paczce

| Plik | Do czego |
|---|---|
| `pokaz.py` | prowadzony pokaz w terminalu, krok po kroku |
| `segreguj.py` | skrypt, jeden plik, bez dodatkowych pakietów |
| `fragment.py` | wyświetla kawałek pliku z numerami wierszy; pokaz używa go do omówienia kodu |
| `prompt.toml` | prompt, czyli tekst, który model dostaje obok każdego maila: instrukcja, kryteria kategorii, pytania flag |
| `probka.jsonl`, `wzorzec.jsonl` | testowa skrzynka i wzorzec, czyli oceny, z którymi porównujemy |
| `sedzia.py` | twoje oceny (`ocen`), egzamin dla modelu (`egzamin`) i etykiety dla nowych maili (`triaz`) |
| `cwiczenia/` | trzy ćwiczenia krok po kroku i `prompt-poprawiony.toml`, z którym darmowy model zdaje egzamin |
| `nowe.jsonl`, `nowe-wzorzec.jsonl` | 20 nowych zmyślonych maili z ocenami, na sprawdzian po poprawkach |
| `odpowiedzi-proba.jsonl` | odpowiedzi modelu lokalnego na całą skrzynkę, zapisane wcześniej |
| `odpowiedzi-poprawione.jsonl`, `odpowiedzi-nowe.jsonl` | to samo z poprawionym promptem: 60 maili i 20 nowych |
| `odpowiedzi-jev.jsonl` | odpowiedzi płatnego modelu Jev na te same 60 maili |
| `AGENTS.md`, `CLAUDE.md` | zasady dla agenta, który pracuje w tym folderze |
| `skrzynka.md` | opis skrzynki: kategorie, flagi, skąd wzorzec, pułapki, jak użyć własnej poczty |
| `tests/` | testy skryptu na podstawionym połączeniu, bez sieci |

Od czego zacząć czytanie `segreguj.py`: `build_state` składa tekst, który model dostaje o mailu,
`_shares` liczy pewność, `decide` rozstrzyga, czy mail idzie automatem, a `is_caught` mówi, kiedy
ważny mail jest bezpieczny. Każdą funkcję wyświetlisz osobno: `python fragment.py segreguj.py:decide`.

## Czego trzeba

1. **Python 3.11 albo nowszy.** Sprawdzisz to komendą `python --version`.
2. **Ollama**, darmowy program, który uruchamia modele na twoim komputerze (Windows, macOS,
   Linux): <https://ollama.com/download>. Instalator dla Windows ma około 2 GB. Po instalacji
   Ollama działa w tle.
3. **Model.** Pobierasz go raz, około 3,3 GB:

   ```bash
   ollama pull qwen3.5:4b
   ```

Model zajmuje około 3 GB pamięci. Na karcie graficznej z 6 GB pamięci jeden mail trwa około
2,5 sekundy, czyli cała skrzynka 2–3 minuty. Na samym procesorze zmierzyliśmy około 12 sekund na
mail (mocny komputer stacjonarny), więc na laptopie zacznij od `--limit 5`. Bez Ollamy też
poćwiczysz: `wynik` i `progi` liczą z gotowego pliku `odpowiedzi-proba.jsonl` i nie potrzebują modelu.

## Komendy

```bash
python segreguj.py skrzynka                     # co jest w skrzynce, według wzorca
python segreguj.py prompt --mail demo-07        # dokładnie to, co dostanie model dla jednego maila
python segreguj.py uruchom --limit 1            # pierwszy mail: sprawdzenie, że model działa
python segreguj.py uruchom                      # cała skrzynka, odpowiedzi w odpowiedzi.jsonl
python segreguj.py wynik odpowiedzi.jsonl --prog 0.70   # wynik przy innym progu, bez nowych zapytań
python segreguj.py progi odpowiedzi.jsonl       # tabela kilku progów na tych samych odpowiedziach
python segreguj.py mail demo-53 --odpowiedzi odpowiedzi.jsonl   # jeden mail i odpowiedź modelu z bliska
python segreguj.py porownaj odpowiedzi.jsonl odpowiedzi-2.jsonl # dwa przebiegi obok siebie
```

`wynik` i `progi` liczą z zapisanego pliku i nie pytają modelu, więc próg zmienisz dowolnie
wiele razy bez czekania. Kategorie i pewność się nie zmieniają, zmienia się tylko to,
co idzie automatem, a co do człowieka.

Inne opcje: `--model` (`lokalny` albo `jev`), `--skrzynka`, `--wzorzec`, `--prompt` (inne pliki), `--prog` (próg pewności),
`--bezpiecznik` (próg flagi-bezpiecznika), `--out` (gdzie zapisać odpowiedzi).
`python segreguj.py uruchom --help` pokazuje wszystkie.

## Co dostaje model i co wychodzi z twojego komputera

O każdym mailu model wie tylko tyle:

- nadawca, temat i najwyżej 300 pierwszych znaków treści;
- prompt z `prompt.toml`.

`prompt --mail <id>` pokazuje całe zapytanie dla wybranego maila. Model lokalny odpowiada na
twoim komputerze i nic z niego nie wychodzi. Z opcją `--model jev` to samo zapytanie idzie do
`https://api.typesafe.ai/v1/systemone`, z twoim kluczem w nagłówku.

Skrypt mówi formatem Jev, a dla modelu lokalnego tłumaczy zapytanie i odpowiedź (`to_local`
i `from_local` w `segreguj.py`): kategorie dostają litery, a pewność to prawdopodobieństwo, jakie
model dał każdej literze. Dzięki temu próg, sprawdzian i tabela progów są wspólne dla obu.

## Jak czytać wynik

Każdy mail to jeden wiersz: decyzja (`automat` albo `do człowieka`), kategoria, pewność
i temat. Znak ✓ znaczy, że kategoria zgadza się ze wzorcem; przy ✗ stoi kategoria ze wzorca.
Przy mailu skierowanym do człowieka stoi powód: za niska pewność albo bezpiecznik.

Podsumowanie podaje:

- ile maili poszło automatem, ile do człowieka i ile skończyło się błędem;
- **trafnie automatem**: ile decyzji automatu zgadza się ze wzorcem;
- **złapane do działania**: ile z 6 maili, które wymagają ruchu, nie zginęło w szumie
  (dostały kategorię do działania albo trafiły do człowieka). Przeoczone skrypt wypisuje z nazwy;
- tokeny, koszt i czas odpowiedzi. Token to kawałek tekstu, zwykle część słowa; dostawcy modeli
  w sieci biorą opłatę od tokenów.

Twoje liczby mogą się trochę różnić od pokazanych na warsztacie: ten sam model na innym komputerze
podaje minimalnie inną pewność i mail tuż przy progu potrafi zmienić stronę. Na tym samym komputerze
kolejne przebiegi dają te same liczby, bo skrypt przed każdym ładuje model od nowa.

## Płatny model: Jev

Potrzebne tylko do porównania. Konto zakładasz w konsoli (<https://console.typesafe.ai/login>),
a klucz na stronie <https://console.typesafe.ai/keys>; zanim zaczniesz, sprawdź w konsoli, czy
trzeba doładować konto. Klucz wpisujesz do zmiennej środowiskowej w tym samym oknie terminala:

```powershell
$env:TYPESAFE_API_KEY = Read-Host -MaskInput "Klucz TypeSafe"
```

```bash
read -rs TYPESAFE_API_KEY && export TYPESAFE_API_KEY
```

Klucz zostaje tylko w tym oknie i znika po jego zamknięciu. Skrypt czyta go wyłącznie z tej
zmiennej, nigdy go nie wypisuje i nie zapisuje do żadnego pliku.

```bash
python segreguj.py klucz                                              # czy klucz jest ustawiony (bez pokazywania go)
python segreguj.py uruchom --model jev --out odpowiedzi-jev.jsonl     # ta sama skrzynka, płatny model
```

Jev kosztuje 0,042 USD za milion tokenów wejścia, a odpowiedzi są bezpłatne (cennik TypeSafe,
odczyt 29.11.2026; sprawdź aktualny na <https://docs.typesafe.ai/models.md>). W naszym pomiarze
60 maili zajęło około 56 tysięcy tokenów, czyli około 0,002 USD za całą skrzynkę i około
0,04 USD za 1000 maili. Skrypt liczy koszt na nowo z każdego przebiegu. Model lokalny kosztuje
0 USD, płacisz czasem swojego komputera.

## Co jeszcze sprawdzić

1. **Próg.** `python segreguj.py progi odpowiedzi-proba.jsonl --progi 0.6 0.7 0.8 0.9 0.95 0.99`:
   ile maili czyta człowiek za każdy złapany ważny mail?
2. **Język.** Przetłumacz prompt na polski i powtórz egzamin.
3. **Inny model.** Pobierz model z <https://ollama.com/library> (`ollama pull <nazwa>`), wpisz go
   w `LOCAL_MODEL` na początku `segreguj.py` i powtórz egzamin.

## Testy

```bash
python -m pip install pytest
python -m pytest tests -q
```

Testy podstawiają połączenie z modelem, więc nie potrzebują klucza i nic nie kosztują.
Kilka testów porównuje skrypt z pełnym narzędziem, z którego powstał; poza tamtym
repozytorium są pomijane.

## Licencja

MIT, plik `LICENSE`. Możesz używać, zmieniać i rozpowszechniać, także komercyjnie, z zachowaniem informacji o autorze.
