# DZIENNIK OPERACYJNY I STATUS PROJEKTU: COOLNET-PY

## 1. Organizacja pracy i aktywny schemat
* **Rola prowadząca:** `boss` (wg instrukcji w pliku `boss.md`).
* **Rola wykonawcza kodu:** `/programista` (w osobnym czacie, maks. 1 plik/zlecenie naraz, 150–250 linii kodu).
* **Architektura dokumentacji:** Model „Trzech Pamięci + Zeszyty Tematyczne”:
  1. `plan_ramowy.md` + aktywny `zeszyt_XX_*.md` (czysta logika i fizyka, zero nazw funkcji/klas).
  2. `mapa_kodu.md` (twarda dokumentacja wyłącznie ukończonego i przetestowanego kodu).
  3. `status.md` (bieżący stan, rejestr decyzji ADR i następny krok).

---

## 2. Środowisko Użytkownika i stos technologiczny
* **Edytor:** VS Code (zainstalowany).
* **System operacyjny:** **DO POTWIERDZENIA na starcie Sesji 1** (Windows / Linux / macOS).
* **Python (docelowo 3.12+) oraz Git:** **DO WERYFIKACJI na starcie Sesji 1**.
* **Zamrożony stos bibliotek:** Python 3.12+, `CoolProp`, `networkx`, `pydantic`, `SQLite` + `JSON`, `PySide6` (dopiero od Etapu M4), `pytest`, `ruff`.

---

## 3. Postęp kamieni milowych (wg `plan_ramowy.md`)
* `[ ]` **Etap M1:** Fundament, Właściwości Czynnika i Pojedynczy Odcinek w CLI *(PRZYGOTOWANIE DO STARTU)*
* `[ ]` **Etap M2:** Specyfika Chłodnicza, Diagnostyka Inżynierska i Dwufaza
* `[ ]` **Etap M3:** Sieci Rozgałęzione, Solver Strefowy i Plik Projektu
* `[ ]` **Etap M4:** Aplikacja Okienkowa i Interaktywne Płótno Schematu
* `[ ]` **Etap M5:** Raportowanie, Zestawienia Materiałowe, Kalibracja i Dystrybucja

**Aktywny Zeszyt Tematyczny:** Brak (do utworzenia w pierwszym kroku: `zeszyt_01_jednostki_i_walidacja.md` równolegle ze sprawdzeniem środowiska).

---

## 4. Rejestr Decyzji Architektonicznych (ADR — nie odwracać bez zgody Użytkownika)
* **ADR-001 (Separacja logiki od detali kodu):** Plany i Zeszyty Tematyczne nie zawierają żadnych nazw funkcji, klas ani struktur kodu. Decyzje o nazewnictwie w kodzie zapadają tuż przed zleceniem dla Programisty i trafiają do `mapa_kodu.md` po przejściu testów.
* **ADR-002 (Ochrona kontekstu przez Zeszyty Tematyczne):** Szczegółowe rozbicie koncepcyjne realizowane jest w 8 osobnych Zeszytach Tematycznych (`Z01`–`Z08`). Do bieżącej rozmowy załączany jest tylko aktualnie realizowany zeszyt.
* **ADR-003 (Korekta zakresu Etapu M1):** Odczyt podstawowych właściwości termodynamicznych czynników chłodniczych oraz katalog rur i armatury wchodzą już do Etapu M1, tak aby kalkulator pojedynczego odcinka w konsoli liczył realne czynniki i rury bez ręcznego przepisywania lepkości i gęstości z tablic.
* **ADR-004 (Niezależne strefy ciśnienia przed pełnym obiegiem):** Silnik sieciowy liczy niezależne strefy rurociągowe (ssawna, tłoczna, cieczowa, skropliny) przy zadanych warunkach brzegowych. Nie mieszamy w podstawowym solverze sieciowym równoważenia zamkniętego obiegu termodynamicznego ze sprężarką i skraplaczem.
* **ADR-005 (Samowystarczalność projektu i dwuwarstwowy katalog):** Baza fabryczna rur/armatury jest oddzielona od elementów użytkownika, a każdy projekt kopiuje pełne parametry fizyczne użytych elementów do własnego pliku.

---

## 5. NASTĘPNY KROK (Instrukcja startowa dla roli `boss` w kolejnej wiadomości)
Po wywołaniu roli `boss`:
1. Potwierdź krótko objęcie obowiązków na bazie nowej struktury dokumentów.
2. Zapytaj Użytkownika o **system operacyjny** (Windows / Linux / macOS) oraz czy ma już zainstalowany Python i Git (aby dopasować komendy terminala do przygotowania środowiska).
3. Zaproponuj decyzję organizacyjną na start Etapu M1: czy najpierw wspólnie rozpisujemy na drobny mak **Zeszyt 01 (`zeszyt_01_jednostki_i_walidacja.md`)**, a w międzyczasie stawiamy wirtualne środowisko Pythona w VS Code, czy wolisz najpierw rozpisać koncepcyjnie komplet czterech zeszytów Etapu M1 (`Z01`–`Z04`), zanim napiszemy pierwszą linijkę kodu.

---

## 6. Historia sesji
* **Sesja 0:** Wybór stosu technologicznego i wstępny szkic projektu.
* **Sesja 0.5 (Reorganizacja architektury pracy):** Przejście na model „Trzech Pamięci + Zeszyty Tematyczne” (1+2), utworzenie roli `boss.md`, oczyszczonego `plan_ramowy.md` (z poprawką M1/M2 i stref ciśnienia), pustego rejestru `mapa_kodu.md` oraz nowego `status.md` z sekcją ADR.