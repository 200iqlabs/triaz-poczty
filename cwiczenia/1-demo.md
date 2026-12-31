# Ćwiczenie 1. Uruchom demo u siebie

**Efekt:** ten sam pokaz co na warsztacie, na twoim komputerze. **Czas:** 15 minut i pobieranie
około 5 GB. Bez konta i bez opłat.

## Z agentem (Claude Code albo Codex)

Otwórz w agencie pusty folder i wklej:

```text
Pobierz repozytorium https://github.com/200iqlabs/triaz-poczty do tego folderu i przeczytaj
README.md oraz AGENTS.md. Potem przygotuj mój komputer do demo:
1. Sprawdź, czy mam Pythona 3.11 lub nowszego i Ollamę. Jeśli czegoś brakuje, powiedz, skąd
   to pobrać, i poczekaj, aż zainstaluję.
2. Pobierz model: ollama pull qwen3.5:4b
3. Uruchom: python segreguj.py uruchom --limit 5
Na koniec powiedz mi prostymi słowami, co model zrobił z tymi pięcioma mailami i ile trwał
jeden mail. Pokaz (python pokaz.py) uruchomię sam w terminalu.
```

## Ręcznie

1. Pobierz repozytorium: zielony przycisk **Code**, potem **Download ZIP**. Rozpakuj i otwórz
   w tym folderze terminal.
2. Zainstaluj Pythona (<https://www.python.org/downloads/>) i Ollamę (<https://ollama.com/download>).
3. Uruchom po kolei:

   ```bash
   ollama pull qwen3.5:4b
   python segreguj.py uruchom --limit 5
   python pokaz.py
   ```

Na Macu i Linuksie zamiast `python` bywa `python3`.

## Gdy coś nie działa

- **Jeden mail trwa kilkanaście sekund.** Komputer liczy bez karty graficznej. Użyj
  `python pokaz.py --zapas`: pokaz weźmie zapisane odpowiedzi.
- **„Ollama nie odpowiada”.** Uruchom aplikację Ollama i spróbuj jeszcze raz.
