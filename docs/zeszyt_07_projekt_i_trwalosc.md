# Zeszyt 07: Model Projektu Wielostrefowego, Trwałość (.coolnet.json), Wersjonowanie i Historia Undo/Redo (Etap M4)

## 1. Cel i rola w systemie
Warstwa projektu i trwałości spina niezależne obliczenia pojedynczych stref rurociągowych (Etap M3) w spójny dokument inżynierski **Projektu CoolNet**, umożliwiający bezpieczny zapis na dysk, odczyt z automatyczną migracją starszych wersji schematu, izolację od zmian w zewnętrznych katalogach materiałowych oraz deterministyczną obsługę historii operacji użytkownika (`Undo / Redo`).

Cała reprezentacja domenowa w warstwie modelu projektu i trwałości zachowuje ścisły układ jednostek **SI** (`Pa`, `K`, `m`, `kg/s`, `J/kg`, `W`), pozostawiając konwersję na jednostki prezentacyjne (`bar`, `°C`, `mm`, `m³/h`, `kW`) wyłącznie warstwie interfejsu użytkownika.

---

## 2. Architektura koncepcyjna i podział odpowiedzialności (Matryca Czarnych Skrzynek)

### Obszar 1: Kontener Projektu Wielostrefowego i niezmienniczość domenowa
- **Dane wejściowe i jednostki:**
  - Metadane projektu: unikalny identyfikator projektu, nazwa, autor/inżynier, opis, znaczniki czasu utworzenia i ostatniej modyfikacji (UTC ISO-8601), domyślne preferencje prezentacji.
  - Zbiór nazwanych i uporządkowanych **Stref Sieciowych** (np. *Ssanie niskotemperaturowe*, *Tłoczenie*, *Linia cieczowa*, *Obieg glikolu*), z których każda przechowuje:
    - unikalny identyfikator strefy, nazwę wyświetlaną i typ strefy ciśnienia,
    - czynnik chłodniczy lub specyfikację nośnika wtórnego,
    - pełną definicję grafu (węzły z rolami i rzędnymi, krawędzie z długościami, spadkami, armaturą lokalną, zmianami przekroju, współczynnikiem $\zeta_{\text{dod}}$ i zyskiem/stratą ciepła $\dot{Q}_{\text{ot}}$),
    - **zamrożoną migawkę parametrów rury** przypisaną do każdej krawędzi (średnica zewnętrzna, grubość ścianki, średnica wewnętrzna, chropowatość, gęstość materiału, ciśnienie dopuszczalne, niezgodności czynników) — zapewniającą pełną powtarzalność obliczeń po latach, nawet jeśli użytkownik zmodyfikuje lub usunie pozycję z globalnego katalogu rur,
    - konfigurację warunków brzegowych dla wybranego wariantu obliczeniowego strefy (`R-1`, `R-2`, `Z-1`, `Z-2`), tryb obciążenia częściowego, tolerancje zbieżności oraz opcjonalne nadpisania kryteriów projektowych strefy.
- **Dane wyjściowe i gwarancje:**
  - Niemutowalny (lub kopiowalny przez jawne operacje domenowe) stan dokumentu projektu gwarantujący unikalność identyfikatorów stref oraz integralność referencyjną wewnątrz każdej strefy.
  - Czysta projekcja dowolnej strefy projektu na zwalidowane wejście do solvera sieciowego oraz diagnostyki strefowej, z opcjonalnym buforowaniem ostatnich wyników obliczeń wyłącznie jako danych pochodnych (niezapisywanych jako źródło prawdy w pliku projektu lub wyraźnie oznaczonych jako pamięć podręczna do przeliczenia).
- **Mechanizm wewnętrzny:**
  - Projekt stanowi drzewo niezmiennych wartości (*value objects* / niemutowalne rekordy): każda modyfikacja węzła, krawędzi, rury lub warunku brzegowego tworzy nową wersję stanu projektu bez mutacji w miejscu, co eliminuje błędy współdzielenia referencji w stosie `Undo / Redo`.
- **Sytuacje brzegowe i awaryjne:**
  - Projekt pusty (0 stref) jest poprawnym stanem początkowym nowego dokumentu.
  - Próba dodania strefy o zduplikowanym identyfikatorze lub niepoprawnej strukturze jest odrzucana czytelnym błędem domenowym przed modyfikacją stanu.
  - Niezgodność czynnika chłodniczego z listą wykluczeń na zamrożonej migawce rury jest wykrywana walidacją projektową przed lub w trakcie przeliczenia strefy.

### Obszar 2: Format pliku `.coolnet.json`, serializacja deterministyczna i migracje schematu
- **Dane wejściowe i jednostki:**
  - Obiekt stanu Projektu CoolNet (przy zapisie) lub surowy strumień tekstowy / plik JSON w kodowaniu UTF-8 (przy odczycie).
- **Dane wyjściowe i gwarancje:**
  - Plik `.coolnet.json` o jawnej strukturze:
    - `format`: stały znacznik identyfikujący format (`"coolnet-project"`),
    - `schema_version`: dodatnia liczba całkowita określająca wersję schematu danych (bieżąca wersja: `1`),
    - `metadata`: słownik metadanych projektu,
    - `zones`: deterministycznie uporządkowana lista obiektów stref w jednostkach SI.
  - Gwarancja bezstratnej odwracalności (*round-trip*): `odczyt(zapis(projekt)) == projekt` z zachowaniem wszystkich wartości liczbowych `float`, struktur krotek/list i flag logicznych.
  - Gwarancja zapisu atomowego na dysk (zapis do pliku tymczasowego w tym samym katalogu + `fsync` + atomowa podmiana `os.replace`), chroniąca przed uszkodzeniem pliku projektu przy awarii zasilania lub przerwaniu procesu.
- **Mechanizm wewnętrzny i rejestr migracji:**
  - Serializacja odrzuca przed zapisem wartości niefizyczne (`NaN`, `Inf`, `-Inf`), rzucając błąd integralności danych zamiast zapisywać niepoprawny JSON (`allow_nan=False`).
  - Deserializacja przebiega dwuetapowo:
    1. Parsowanie JSON i weryfikacja nagłówka (`format`, `schema_version`). Jeśli `schema_version` jest wyższa niż obsługiwana przez bieżącą wersję aplikacji — natychmiastowy komunikat błędu kompatybilności w przód (bez zgadywania pól).
    2. Uruchomienie sekwencyjnego potoku migracji $v \to v+1 \to \dots \to v_{\text{bieżąca}}$ na słowniku surowych danych przed walidacją typów, a następnie ścisła rekonstrukcja i walidacja domenowa wszystkich pól i jednostek.
- **Sytuacje brzegowe i awaryjne:**
  - Uszkodzona składnia JSON, brak wymaganych pól, błędne typy (np. `bool` w miejscu `float` lub `int`), wartości `NaN`/`Inf`, ujemne długości/średnice czy nieznane wyliczenia są przechwytywane i zgłaszane dedykowanym wyjątkiem warstwy trwałości ze wskazaniem ścieżki błędnego pola.

### Obszar 3: Deterministyczny silnik historii operacji (`Undo / Redo`) i poleceń domenowych
- **Dane wejściowe i jednostki:**
  - Początkowy stan Projektu CoolNet oraz sekwencja atomowych operacji domenowych (np. dodanie/usunięcie/edycja strefy, dodanie/usunięcie/przesunięcie węzła, dodanie/usunięcie/zmiana rury lub armatury na krawędzi, zmiana warunków brzegowych, operacje wsadowe zgrupowane w jedną transakcję).
- **Dane wyjściowe i gwarancje:**
  - Deterministyczny zarządca historii zapewniający:
    - stan bieżący projektu, flagę `is_dirty` (czy obecny stan różni się od ostatniego punktu zapisu na dysk),
    - `can_undo`, `can_redo` oraz listy opisów kroków historii do wyświetlenia w interfejsie (np. *„Zmiana średnicy odcinka E-02”*),
    - ścisły niezmiennik odwracalności: wykonanie operacji $op$, a następnie `undo()`, przywraca stan identyczny z początkowym; wykonanie `redo()` przywraca stan dokładnie po operacji $op$.
- **Mechanizm wewnętrzny:**
  - Oparcie na niemutowalnych migawkach stanu projektu (*Memento / Immutable State Stack*): dzięki lekkości struktur danych sieci (kilkadziesiąt–kilkaset elementów w pamięci) przechowywanie stosu `undo_stack` oraz `redo_stack` z ograniczoną maksymalną głębokością (domyślnie np. 100 kroków) eliminuje ryzyko rozjechania się odwrotnych operacji przy złożonych kaskadach (np. usunięcie węzła wraz z przyległymi krawędziami i przeliczeniem warunków brzegowych).
  - Wykonanie nowej operacji po cofnięciu (`undo`) czyści `redo_stack`.
  - Wsparcie dla **transakcji grupowych** (np. automatyczne zwymiarowanie całej strefy lub wklejenie poddrzewa rejestruje się jako pojedynczy krok na stosie `Undo`).
  - Śledzenie punktu zapisu (`saved_state_id` / porównanie stanu bieżącego ze stanem z chwili ostatniego `mark_saved()`), dzięki czemu cofnięcie wszystkich zmian aż do stanu zapisanego na dysku automatycznie zeruje flagę `is_dirty`.
- **Sytuacje brzegowe i awaryjne:**
  - Wywołanie `undo()` przy pustym stosie `undo_stack` lub `redo()` przy pustym `redo_stack` jest bezpiecznie odrzucane dedykowanym wyjątkiem stanu historii (bez mutacji projektu).
  - Nieudana operacja domenowa (rzucony błąd walidacji) nie modyfikuje stanu bieżącego ani stosów `undo` / `redo` i nie ustawia flagi `is_dirty`.

---

## 3. Kryteria odbioru Etapu M4 (Zeszyt 07)
1. Pełna bezstratność zapisu i odczytu (`round-trip`) dowolnego projektu wielostrefowego w formacie `.coolnet.json` zweryfikowana testami własnościowymi `hypothesis`.
2. Poprawna obsługa migracji wersji schematu (od testowego schematu `v0` do `v1`) oraz odrzucenie nieobsługiwanej wersji przyszłej (`v999`) i uszkodzonych plików.
3. Atomowy zapis pliku na dysk (brak utraty poprzedniego poprawnego pliku w razie błędu serializacji przed podmianą).
4. Ścisła odwracalność stosu `Undo / Redo`, poprawność transakcji grupowych oraz dokładne śledzenie flagi `is_dirty` względem punktu zapisu.
5. Zero zależności warstwy trwałości i modelu projektu od bibliotek GUI (`PySide6` / `tkinter`) ani bezpośrednich wywołań `CoolProp`.