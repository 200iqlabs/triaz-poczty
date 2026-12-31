# Testowa skrzynka

60 zmyślonych maili, które dostał Marek Wrona, właściciel małej firmy robiącej strony
i oprogramowanie dla klientów. Marek, jego firma i wszyscy nadawcy są wymyśleni.

Każdy mail ma pierwowzór w prawdziwej skrzynce firmowej z października 2026. Kopia ma tę samą
kategorię i te same flagi, ten sam język, ten sam rodzaj nadawcy i ten sam sygnał, po którym
człowiek rozpoznaje, o co chodzi. Nazwy, adresy i brzmienie są nowe, a adresy leżą wyłącznie
w domenach `example.com`, `example.org` i `example.net`. Skrypt kontrolny sprawdza, że z
oryginału nie zostało nic: nazwa nadawcy ani firmy, numer telefonu, konta czy faktury, kwota,
link ani pięć tych samych słów z rzędu.

Pierwowzory pobrał Claude podłączony do Gmaila: nadawcę, temat i początek treści. Część maili
wylosował, a resztę wziął spośród oznaczonych jako ważne, osobistych i takich, na które właściciel
odpisał, żeby w próbce były też sprawy do działania. Proporcje kategorii nie są więc takie jak
w całej skrzynce.

## Pliki

| Plik | Co zawiera |
|---|---|
| `probka.jsonl` | skrzynka: jeden mail w wierszu, cztery pola: `id`, `nadawca`, `temat`, `snippet` |
| `wzorzec.jsonl` | ocena każdego maila, z którą porównujemy model: `kategoria`, `flagi`, `przejrzane` |

`snippet` to początek treści, taki jak w podglądzie skrzynki pocztowej, najwyżej 228 znaków.
Skrypt pokazuje modelowi tylko nadawcę, temat i ten początek. Pełnej treści w pliku nie ma.

## Kategorie

Każdy mail dostaje dokładnie jedną kategorię. Pełne kryteria, które czyta model, stoją
w `prompt.toml`.

| Kategoria | Maili | O co chodzi | Szum | Do działania |
|---|---|---|---|---|
| `do_odpowiedzi` | 2 | ktoś napisał do Marka i czeka na odpowiedź | | tak |
| `do_zrobienia` | 4 | trzeba coś zrobić poza odpisaniem: zapłacić, potwierdzić, poprawić konto | | tak |
| `do_wiadomosci` | 7 | ważne dla Marka, ale bez ruchu: potwierdzenie, stan sprawy, rachunek pobrany automatycznie | | |
| `newsletter` | 4 | treści do czytania później, wysyłane do listy subskrybentów | tak | |
| `powiadomienie` | 20 | automat z systemu: logowanie, nieudane wdrożenie, kalendarz, kopia formularza ze strony klienta | tak | |
| `promo` | 23 | marketing i sprzedaż wysyłane masowo, także zaproszenia na wydarzenia | tak | |

**Do działania** jest 6 maili: `demo-02` i `demo-56` (do odpowiedzi) oraz `demo-07`, `demo-17`,
`demo-52` i `demo-53` (do zrobienia). To one niosą najważniejszą liczbę sprawdzianu:
**złapane do działania**. Mail do działania jest złapany, gdy model dał mu kategorię do działania
albo gdy trafił do człowieka. Nie jest złapany, gdy wylądował automatem w szumie albo gdy
model nie odpowiedział. Najdroższy błąd segregacji to sprawa do zrobienia schowana między promocjami.

## Flagi

Flaga to osobne pytanie tak/nie, a model odpowiada na nie prawdopodobieństwem „tak” od 0 do 1.

| Flaga | Maili z „tak” we wzorcu | Pytanie |
|---|---|---|
| `ma_termin` | 11 | czy mail niesie datę albo termin, który Marek musi dotrzymać |
| `pieniadze` | 6 | czy chodzi o fakturę, płatność albo rozliczenie |
| `czlowiek_do_mnie` | 5 | czy napisał to człowiek osobiście do Marka |

`czlowiek_do_mnie` jest też **bezpiecznikiem**. Gdy model daje kategorię szumu, a na tej fladze
ma co najmniej 0,30, mail idzie do człowieka mimo wysokiej pewności. Chroni to przed człowiekiem
schowanym w szumie, na przykład klientem piszącym z adresu, który wygląda jak automat.

## Skąd wzorzec

Wzorzec ustalono na pełnych wiadomościach z pierwowzoru, nie na samym podglądzie. Najpierw każdy
mail ocenił model językowy (Claude), czytając cały wątek. Potem właściciel skrzynki przejrzał
22 maile: wszystkie do działania i te, przy których modele odpowiadały inaczej niż pierwsza
ocena. Mają one `przejrzane: true`. Pozostałe 38 to ocena modelu, której człowiek nie
poprawiał. W kopii pole `uzasadnienie` jest puste.

Wzorzec wie więc więcej niż model na warsztacie, który widzi tylko początek treści. Część
pomyłek wynika właśnie z tego i dobrze jest je widzieć.

## Pułapki

- **`demo-53` „Weryfikacja”.** Mail testowy, który sprawdza, czy rekordy pocztowe domeny firmy
  są ustawione poprawnie. Wygląda jak powiadomienie, ale ktoś musi sprawdzić wynik, więc
  wzorzec liczy go jako do zrobienia. W pomiarze z października Jev, płatny model w sieci, uznał
  go za powiadomienie z pewnością 0,80, więc próg 0,60 go nie złapał. Był to jedyny przeoczony
  mail do działania. Model lokalny myli się tu tak samo i jest jeszcze pewniejszy siebie.
- **Kopie formularzy** (`demo-32`, `33`, `35`, `36`, `37`, „Nowa rejestracja od …”). Brzmią,
  jakby pisał człowiek, ale to kopie zgłoszeń ze strony zrobionej dla klienta. Kryterium
  powiadomienia w `prompt.toml` wymienia je wprost.
- **Prelegent czy uczestnik.** Przypomnienie o webinarze, na który Marek się zapisał
  (`demo-55`), jest do wiadomości. Zaproszenie do poprowadzenia kolejnego webinaru (`demo-04`)
  wzorzec liczy jako promo.
- **Rachunek pobrany automatycznie** (`demo-40`) jest do wiadomości: nic nie trzeba płacić.
  Koniec okresu próbnego, po którym ruszy płatna subskrypcja, jeśli jej nie anulujesz
  (`demo-07`), jest do zrobienia.
- **Mail przekazany z adresu samego Marka** (`demo-17`, po hiszpańsku, z dopiskiem „FYI”)
  wzorzec liczy jako do zrobienia, a nie do odpowiedzi: przyszły nowe dane projektu i trzeba
  je wprowadzić, a nie odpisywać.
- **Inne języki.** Większość maili jest po polsku albo po angielsku, pojedyncze po hiszpańsku,
  niemiecku i włosku.

## Własna skrzynka

Skrypt czyta każdy plik w tym samym formacie, więc możesz sprawdzić go na swojej poczcie:

1. Zapisz kilkadziesiąt maili jako `moja.jsonl`, jeden w wierszu:
   `{"id": "m-01", "nadawca": "…", "temat": "…", "snippet": "…"}`.
2. Sam oceń każdy mail i zapisz `moj-wzorzec.jsonl`: `{"id": "m-01", "kategoria": "do_zrobienia"}`.
   Bez wzorca skrypt też działa, ale nie policzy sprawdzianu.
3. W `prompt.toml` opisz siebie w `instrukcja` zamiast Marka. Kategorie możesz zmienić; `szum`
   i `do_dzialania` mówią skryptowi, jak je liczyć.
4. `python segreguj.py uruchom --skrzynka moja.jsonl --wzorzec moj-wzorzec.jsonl`

Z modelem lokalnym twoja poczta nie wychodzi z komputera. Z opcją `--model jev` nadawca, temat
i początek treści każdego maila idą do dostawcy modelu, więc nie wysyłaj tam maili, których
autorzy by sobie tego nie życzyli.
