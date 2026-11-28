# DZIENNIK OPERACYJNY I STATUS PROJEKTU: COOLNET-PY

## 1. Organizacja pracy i aktywny schemat
* **Rola prowadząca:** `/boss` (architekt systemu i koordynator).
* **Rola wykonawcza kodu:** `/programista` (model Trzech Pamięci; maks. 1 nowy moduł + testy naraz, limit 150–250 linii kodu, bramka `ruff` + `pytest`, komendy PowerShell tworzące katalogi/pliki i otwierające je w VS Code).
* **Rola weryfikacyjno-poprawkowa (QA):** `/tester` (zbiorcze sesje testowo-poprawkowe, naprawa usterek w istniejących plikach, testy integracyjne i odbiór kamieni milowych).
* **Architektura dokumentacji:** Model „Trzech Pamięci + Zeszyty Tematyczne”:
  1. `docs/plan_ramowy.md` + aktywny `docs/zeszyt_XX_*.md` (czysta logika i fizyka, zero nazw funkcji/klas).
  2. `docs/mapa_kodu.md` (twarda dokumentacja wyłącznie ukończonego kodu).
  3. `docs/status.md` (bieżący stan, rejestr decyzji ADR, lista zaległych poprawek i następny krok).

---

## 2. Środowisko Użytkownika i stos technologiczny (POTWIERDZONE)
* **System operacyjny:** Windows 11 (terminal PowerShell w VS Code).
* **Katalog roboczy projektu:** `C:\Projekty\coolnet-py` (lokalne repozytorium Git zsynchronizowane z GitHub `origin/main`, poza OneDrive).
* **Środowisko uruchomieniowe:** `.venv` (`.\.venv\Scripts\Activate.ps1`), Python `3.14.7` (64-bit), Git `2.55.0.windows.3`.
* **Zainstalowane i zweryfikowane biblioteki:** `coolnet-0.1.0` (editable `pip install -e .`), `CoolProp 8.1.0`, `numpy 2.5.5`, `pydantic`, `networkx`, `pytest`, `ruff`.

---

## 3. Postęp kamieni milowych (wg `plan_ramowy.md`)
* `[x]` **Etap M1:** Fundament, Właściwości Czynnika i Pojedynczy Odcinek w CLI *(W PEŁNI UKOŃCZONY I ODEBRANY W QA — `ruff check .` czyste, 227/227 testów `pytest` na zielono, 4/4 próby ruchowe CLI zaliczone)*
  * `[x]` Dokumentacja koncepcyjna Etapu M1: `zeszyt_01` – `zeszyt_04`.
  * `[x]` **Zadania M1.1 – M1.2 (`units.py`, `validation.py`):** konwersja jednostek SI i bramka walidacji *(Zeszyt 01 ukończony)*.
  * `[x]` **Zadania M1.3 – M1.5 (`thermo.py`, `secondary_fluids.py`, `offline_tables.py`):** czynniki chłodnicze (w tym fallback `.mix` dla `R448A`/`R449A`/`R452A` w CoolProp 8.1.0), woda/glikole `MEG`/`MPG` i karty tablicowe PCHIP *(Zeszyt 02 ukończony)*.
  * `[x]` **Zadania M1.6 – M1.9 (`catalog/models.py`, `losses.py`, `factory_data.py`, `repository.py`):** dwuwarstwowy katalog 6 materiałów, 66 rur, 17 kształtek/zaworów i migawki *snapshot* *(Zeszyt 03 ukończony)*.
  * `[x]` **Zadanie M1.10 (`core/hydraulics.py` + `test_hydraulics.py`):** kinematyka, $\text{Re}$, ciągłe $C^1$ tarcie $\lambda$, zwężki/rozszerzenia Crane TP-410 i hydrostatyka odcinka elementarnego.
  * `[x]` **Zadanie M1.11 (`core/pipe_solver.py` + `test_pipe_solver.py`):** pełny solver odcinka jednofazowego z dyskretyzacją gazu ($N \in [5, 100]$), przyspieszeniem $\Delta p_{\text{acc}}$, trybem wstecznym (metoda siecznych do $0.1\text{ Pa}$), detekcją *flash gasu* i zdławienia $\text{Ma} > 0.8$ *(Zeszyt 04 ukończony)*.
  * `[x]` **Zadanie M1.12 (`cli/__init__.py`, `cli/main.py` + `test_cli.py`) oraz odbiór QA (`tests/test_m1_acceptance.py`):** interfejs CLI (`pipes`, `fittings`, `calc`), 5 testów jednostkowych CLI + 11 testów odbiorczych End-to-End (Scenariusze A–F).
* `[~]` **Etap M2:** Specyfika Chłodnicza, Diagnostyka Inżynierska i Dwufaza *(W TRAKCIE REALIZACJI)*
  * `[x]` Dokumentacja koncepcyjna Etapu M2: `docs/zeszyt_05_kryteria_chlodnicze_i_dwufaza.md`.
  * `[ ]` **Zadanie M2.1 (`core/cycle_balance.py` + `test_cycle_balance.py`):** bilans mocy chłodniczej parownika i wyznaczanie strumienia masy czynnika w obiegu podkrytycznym i transkrytycznym.
  * `[ ]` **Zadanie M2.2 (`core/refrigeration_diag.py` + `test_refrigeration_diag.py`):** dokładne $\Delta T_{\text{sat}}$, zapas dochłodzenia, prędkości porywania oleju w poziomach i pionach oraz limity prędkości maksymalnej.
  * `[ ]` **Zadanie M2.3 (`core/pipe_sizing.py` + `test_pipe_sizing.py`):** automatyczny dobór średnicy rury z typoszeregu katalogowego i detekcja podwójnego pionu (*double riser*).
  * `[ ]` **Zadanie M2.4 (`core/two_phase.py` + `test_two_phase.py`):** przepływ dwufazowy ciecz–para (korelacja Müllera-Steinhagena i Hecka oraz udział pustek Rouhaniego-Axelssona).
* `[ ]` **Etap M3:** Sieci Rozgałęzione, Solver Strefowy i Plik Projektu
* `[ ]` **Etap M4:** Aplikacja Okienkowa i Interaktywne Płótno Schematu
* `[ ]` **Etap M5:** Raportowanie, Zestawienia Materiałowe, Kalibracja i Dystrybucja

**Aktywny Zeszyt Tematyczny:** `docs/zeszyt_05_kryteria_chlodnicze_i_dwufaza.md`.

### Rejestr odłożonych poprawek na sesję testowo-poprawkową Etapu M2:
1. *(Nieblokujące)* Uporządkowanie ostrzeżenia `RuntimeWarning` z `runpy` przy wywołaniu `python -m coolnet.cli.main ...` (dodanie punktu wejścia `[project.scripts]` `coolnet = "coolnet.cli.main:run_cli"` w `pyproject.toml` lub utworzenie `src/coolnet/cli/__main__.py`).

---

## 4. Rejestr Decyzji Architektonicznych (ADR — nie odwracać bez zgody Użytkownika)
* **ADR-001 (Separacja logiki od detali kodu):** Plany i Zeszyty Tematyczne nie zawierają żadnych nazw funkcji, klas ani struktur kodu.
* **ADR-002 (Ochrona kontekstu przez Zeszyty Tematyczne):** Szczegółowe rozbicie koncepcyjne realizowane jest w 8 osobnych Zeszytach Tematycznych (`Z01`–`Z08`).
* **ADR-003 (Korekta zakresu Etapu M1):** Odczyt właściwości czynników oraz katalog rur i armatury włączono do Etapu M1.
* **ADR-004 (Niezależne strefy ciśnienia przed pełnym obiegiem):** Silnik sieciowy liczy niezależne strefy rurociągowe przy zadanych warunkach brzegowych.
* **ADR-005 (Samowystarczalność projektu i dwuwarstwowy katalog):** Baza fabryczna rur/armatury jest oddzielona od elementów użytkownika, a projekt zapisuje pełny *snapshot* parametrów fizycznych.
* **ADR-006 (Jednostki metryczne w wersji bazowej):** Obsługa SI oraz metrycznych jednostek warsztatowych (`bar(a)`, `bar(g)`, `°C`, `mm`, `kg/h`, `m3/h`, `kW`, domyślnie $p_{\text{atm}} = 101\,325\text{ Pa}$).
* **ADR-007 (Woda i glikole włączone do M1, bez solanek):** Obsługa czynników chłodniczych (w tym zeotropowych i transkrytycznego $\text{CO}_2$) oraz wody i wodnych roztworów `MEG`/`MPG`.
* **ADR-008 (Izolacja katalogu projektu od chmury OneDrive):** Repozytorium utrzymywane w `C:\Projekty\coolnet-py`.

---

## 5. NASTĘPNY KROK (Instrukcja kontynuacji prac)
1. Zapis punktu kontrolnego Git zamykającego Etap M1 (`v0.1.0-m1`).
2. Realizacja i odbiór od `/programista` kodu **Zadania M2.1** (`src/coolnet/core/cycle_balance.py` + `tests/test_cycle_balance.py`).
3. Wystawienie kolejnych zleceń Etapu M2: **M2.2** (`refrigeration_diag.py`), **M2.3** (`pipe_sizing.py`) i **M2.4** (`two_phase.py`).
4. Po zakończeniu serii kodowej Etapu M2 — przeprowadzenie zbiorczej sesji testowo-poprawkowej z `/tester` (`ruff check .`, `pytest`, punkt wejścia CLI oraz walidacja krzyżowa z kalkulatorami branżowymi).

---

## 6. Historia sesji
* **Sesja 0 – 0.5:** Wybór stosu technologicznego i architektury „Trzech Pamięci + Zeszyty Tematyczne”.
* **Sesja 1:** Konfiguracja `C:\Projekty\coolnet-py`, zatwierdzenie Zeszytów 01–04 oraz wdrożenie Zadań M1.1–M1.3 (`units.py`, `validation.py`, `thermo.py`).
* **Sesja 2:** Wdrożenie Zadania M1.4 (`secondary_fluids.py`; 105 testów na zielono).
* **Sesja 3:** Synchronizacja z GitHubem (`origin/main`) i wdrożenie Zadania M1.5 (`offline_tables.py` — zamknięcie Zeszytu 02).
* **Sesja 4:** Pełne wdrożenie Zeszytu 03: Zadania M1.6–M1.9 (`catalog/models.py`, `losses.py`, `factory_data.py`, `repository.py`; 184 testy na zielono).
* **Sesja 5:** Wdrożenie Zeszytu 04: Zadania M1.10 (`hydraulics.py`, 203 testy) i M1.11 (`pipe_solver.py`, 211 testów na zielono), punkt kontrolny Git (`v0.1.0-m1-code`), opracowanie `zeszyt_05_kryteria_chlodnicze_i_dwufaza.md` i start Etapu M2.
* **Sesja 6:** Odtworzenie Zadania M1.12 (`cli/__init__.py`, `cli/main.py`, `test_cli.py`), pełny odbiór QA Etapu M1 z `/tester` (naprawa `E501` w `repository.py`, fallback `.mix` w `thermo.py` dla `R448A`/`R449A`/`R452A`, dodanie `tests/test_m1_acceptance.py`; `ruff` czyste, 227/227 testów `pytest` na zielono, próby CLI zaliczone) i zamknięcie Etapu M1 (`v0.1.0-m1`).