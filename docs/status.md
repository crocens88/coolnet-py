# DZIENNIK OPERACYJNY I STATUS PROJEKTU: COOLNET-PY

## 1. Organizacja pracy i aktywny schemat
* **Rola prowadząca:** `/boss` (architekt systemu i koordynator).
* **Rola wykonawcza kodu:** `/programista` (model Trzech Pamięci; Pre-Mortem przed kodowaniem, maks. 1 nowy moduł + testy `pytest`/`hypothesis` naraz, bramka `ruff` + `pytest` + `sync_map.py`, chronologiczny układ odpowiedzi z komendami PowerShell).
* **Rola weryfikacyjno-poprawkowa (QA):** `/tester` (zbiorcze sesje testowo-poprawkowe, naprawa usterek w istniejących plikach, testy integracyjne/akceptacyjne i odbiór kamieni milowych).
* **Architektura dokumentacji i strażnicy jakości:** Model „Trzech Pamięci + Zeszyty Tematyczne + AST Sync”:
  1. `docs/plan_ramowy.md` + **jeden aktywny** `docs/zeszyt_XX_*.md` (czysta logika i fizyka, zero nazw funkcji/klas; Zeszyty z zamkniętych etapów pozostają w archiwum i nie są załączane do kolejnych czatów).
  2. `docs/mapa_kodu.md` (twarda pamięć techniczna generowana i weryfikowana automatycznie ze źródeł przez `tools/sync_map.py`).
  3. `docs/status.md` (bieżący stan, rejestr decyzji ADR, lista zaległych poprawek i następny krok).
  4. Jednokomendowa bramka `.\scripts\check.ps1` (`ruff check .`, `pytest -q`, `python .\tools\sync_map.py --check` z kopiowaniem logu do schowka Windows).

---

## 2. Środowisko Użytkownika i stos technologiczny (POTWIERDZONE)
* **System operacyjny:** Windows 11 (terminal PowerShell w VS Code).
* **Katalog roboczy projektu:** `C:\Projekty\coolnet-py` (lokalne repozytorium Git zsynchronizowane z GitHub `origin/main`, poza OneDrive).
* **Środowisko uruchomieniowe:** `.venv` (`.\.venv\Scripts\Activate.ps1`), Python `3.14.7` (64-bit), Git `2.55.0.windows.3`.
* **Zainstalowane i zweryfikowane biblioteki:** `coolnet-0.1.0` (editable `pip install -e .` z punktem wejścia CLI `coolnet`), `CoolProp 8.1.0`, `numpy 2.5.5`, `pydantic`, `networkx`, `pytest`, `hypothesis 6.170.23`, `ruff`.

---

## 3. Postęp kamieni milowych (wg `plan_ramowy.md`)
* `[x]` **Etap M1:** Fundament, Właściwości Czynnika i Pojedynczy Odcinek w CLI *(W PEŁNI UKOŃCZONY I ODEBRANY W QA — tag `v0.1.0-m1`)*
  * `[x]` Dokumentacja koncepcyjna Etapu M1: `zeszyt_01` – `zeszyt_04` *(archiwalne)*.
  * `[x]` Moduły `core/` (`units.py`, `validation.py`, `thermo.py`, `secondary_fluids.py`, `offline_tables.py`, `hydraulics.py`, `pipe_solver.py`), `catalog/` (`models.py`, `losses.py`, `factory_data.py`, `repository.py`), `cli/` (`__init__.py`, `__main__.py`, `main.py`) oraz odbiór `tests/test_m1_acceptance.py`.
* `[x]` **Etap M2:** Specyfika Chłodnicza, Diagnostyka Inżynierska i Dwufaza *(W PEŁNI UKOŃCZONY I ODEBRANY W QA — `ruff check .` czyste, 289/289 testów `pytest` + `hypothesis` na zielono, `sync_map.py --check` czyste, CLI bez `RuntimeWarning` — tag `v0.2.0-m2`)*
  * `[x]` Dokumentacja koncepcyjna Etapu M2: `docs/zeszyt_05_kryteria_chlodnicze_i_dwufaza.md` *(archiwalny po zamknięciu M2)*.
  * `[x]` **Zadanie M2.0 (`tools/sync_map.py` + `tests/test_sync_map.py`, `scripts/check.ps1`, `hypothesis`):** automatyczny generator/strażnik AST pliku `docs/mapa_kodu.md` oraz jednokomendowa bramka testowa.
  * `[x]` **Zadanie M2.1 (`core/cycle_balance.py` + `test_cycle_balance.py`):** bilans mocy chłodniczej parownika i strumień masy czynnika (`SUBCRITICAL_DX`, `TRANSCRITICAL_DX`, `PUMPED_RECIRCULATION`).
  * `[x]` **Zadanie M2.2 (`core/refrigeration_diag.py` + `test_refrigeration_diag.py`):** dokładne $\Delta T_{\text{sat}}$ z poślizgiem *glide*, zapas dochłodzenia i próg *flash gasu* $p_{\text{flash}}$, limity prędkości oraz porywanie oleju wg Wallisa w poziomach i pionach (w tym obciążenie częściowe).
  * `[x]` **Zadanie M2.3 (`core/pipe_sizing.py` + `test_pipe_sizing.py`):** automatyczny dobór średnicy rury z typoszeregu migawek katalogowych, detekcja dominacji słupa hydrostatycznego oraz dobór podwójnego pionu (*double riser*).
  * `[x]` **Zadanie M2.4 (`core/two_phase.py` + `test_two_phase.py`):** hydraulika i hydrostatyka przepływu dwufazowego (udział pustek Rouhaniego-Axelssona, spadek tarciowy Müllera-Steinhagena i Hecka, dyskretyzacja i człon przyspieszenia pędu).
  * `[x]` **Odbiór QA Etapu M2 (`tests/test_m2_acceptance.py`, `pyproject.toml`, `cli/__init__.py`, `cli/__main__.py`):** usunięcie `RuntimeWarning` przez PEP 562, dodanie skryptu `coolnet` i `python -m coolnet.cli`, 5 przekrojowych scenariuszy akceptacyjnych End-to-End (A–E) wraz z niezmiennikiem `hypothesis`.
* `[ ]` **Etap M3:** Sieci Rozgałęzione, Solver Strefowy i Plik Projektu *(NASTĘPNY ETAP)*
  * `[ ]` Dokumentacja koncepcyjna: `docs/zeszyt_06_topologia_i_solver_sieci.md` oraz `docs/zeszyt_07_projekt_i_historia_zmian.md`.
  * `[ ]` Reprezentacja grafu strefy ciśnienia i walidacja topologiczna (`networkx`).
  * `[ ]` Bilansowanie strumieni masy i entalpii mieszania w węzłach rozgałęźnych.
  * `[ ]` Solver propagacji ciśnień w układach drzewiastych z pętlą zbieżności gęstości i wyznaczaniem ścieżki krytycznej.
  * `[ ]` Samowystarczalny format zapisu/odczytu projektu (wersjonowanie, migracje, szablony, historia Undo/Redo).
  * `[ ]` Zestaw sieci referencyjnych, raport tabelaryczny w CLI oraz odbiór QA Etapu M3.
* `[ ]` **Etap M4:** Aplikacja Okienkowa i Interaktywne Płótno Schematu
* `[ ]` **Etap M5:** Raportowanie, Zestawienia Materiałowe, Kalibracja i Dystrybucja

**Aktywny Zeszyt Tematyczny:** brak — do opracowania na starcie Etapu M3 (`docs/zeszyt_06_topologia_i_solver_sieci.md`).

### Rejestr odłożonych poprawek na kolejną sesję QA:
* *(brak — rejestr czysty po odbiorze Etapu M2)*

---

## 4. Rejestr Decyzji Architektonicznych (ADR — nie odwracać bez zgody Użytkownika)
* **ADR-001 (Separacja logiki od detali kodu):** Plany i Zeszyty Tematyczne nie zawierają żadnych nazw funkcji, klas ani struktur kodu.
* **ADR-002 (Ochrona kontekstu przez Zeszyty Tematyczne i Zasadę Jednorazowego Zeszytu):** Szczegółowe rozbicie koncepcyjne realizowane jest w 8 osobnych Zeszytach Tematycznych (`Z01`–`Z08`); po zamknięciu kamienia milowego jego Zeszyty trafiają do archiwum i nie są załączane w kolejnych czatach.
* **ADR-003 (Korekta zakresu Etapu M1):** Odczyt właściwości czynników oraz katalog rur i armatury włączono do Etapu M1.
* **ADR-004 (Niezależne strefy ciśnienia przed pełnym obiegiem):** Silnik sieciowy liczy niezależne strefy rurociągowe przy zadanych warunkach brzegowych.
* **ADR-005 (Samowystarczalność projektu i dwuwarstwowy katalog):** Baza fabryczna rur/armatury jest oddzielona od elementów użytkownika, a projekt zapisuje pełny *snapshot* parametrów fizycznych.
* **ADR-006 (Jednostki metryczne w wersji bazowej):** Obsługa SI oraz metrycznych jednostek warsztatowych (`bar(a)`, `bar(g)`, `°C`, `mm`, `kg/h`, `m3/h`, `kW`, domyślnie $p_{\text{atm}} = 101\,325\text{ Pa}$).
* **ADR-007 (Woda i glikole włączone do M1, bez solanek):** Obsługa czynników chłodniczych (w tym zeotropowych i transkrytycznego $\text{CO}_2$) oraz wody i wodnych roztworów `MEG`/`MPG`.
* **ADR-008 (Izolacja katalogu projektu od chmury OneDrive):** Repozytorium utrzymywane w `C:\Projekty\coolnet-py`.
* **ADR-009 (Automatyczna pamięć techniczna AST i testy własnościowe `hypothesis`):** Plik `docs/mapa_kodu.md` jest generowany i weryfikowany deterministycznie skryptem `tools/sync_map.py`, a wszystkie moduły obliczeniowe od Etapu M2 wzwyż muszą posiadać niezmienniki fizyczne/logiczne weryfikowane przez `hypothesis` (`@settings(deadline=None)`).

---

## 5. NASTĘPNY KROK (Instrukcja kontynuacji prac)
1. Zapis punktu kontrolnego Git zamykającego Etap M2 (`v0.2.0-m2`).
2. Otwarcie czystego czatu `/boss` z załączonymi 3 plikami (`docs/status.md`, `docs/mapa_kodu.md`, `docs/plan_ramowy.md`) i opracowanie **Zeszytu Tematycznego 06 (`docs/zeszyt_06_topologia_i_solver_sieci.md`)**.
3. Rozbicie Etapu M3 na zadania kodowe (`M3.1`–`M3.x`) dla `/programista` (graf topologiczny i walidacja, bilans węzłowy masy/entalpii, solver drzewiasty ze ścieżką krytyczną, a następnie Zeszyt 07 i serializacja/Undo-Redo projektu).

---

## 6. Historia sesji
* **Sesja 0 – 0.5:** Wybór stosu technologicznego i architektury „Trzech Pamięci + Zeszyty Tematyczne”.
* **Sesja 1:** Konfiguracja `C:\Projekty\coolnet-py`, zatwierdzenie Zeszytów 01–04 oraz wdrożenie Zadań M1.1–M1.3 (`units.py`, `validation.py`, `thermo.py`).
* **Sesja 2:** Wdrożenie Zadania M1.4 (`secondary_fluids.py`; 105 testów na zielono).
* **Sesja 3:** Synchronizacja z GitHubem (`origin/main`) i wdrożenie Zadania M1.5 (`offline_tables.py` — zamknięcie Zeszytu 02).
* **Sesja 4:** Pełne wdrożenie Zeszytu 03: Zadania M1.6–M1.9 (`catalog/models.py`, `losses.py`, `factory_data.py`, `repository.py`; 184 testy na zielono).
* **Sesja 5:** Wdrożenie Zeszytu 04: Zadania M1.10 (`hydraulics.py`, 203 testy) i M1.11 (`pipe_solver.py`, 211 testów na zielono), punkt kontrolny Git (`v0.1.0-m1-code`).
* **Sesja 6:** Odtworzenie Zadania M1.12 (`cli/__init__.py`, `cli/main.py`, `test_cli.py`), pełny odbiór QA Etapu M1 z `/tester` (`ruff` czyste, 227/227 testów `pytest`, próby CLI) i zamknięcie Etapu M1 (`v0.1.0-m1`).
* **Sesja 7:** Opracowanie `docs/zeszyt_05_kryteria_chlodnicze_i_dwufaza.md`, modernizacja warsztatu zespołu (instalacja `hypothesis 6.170.23`, wdrożenie `tools/sync_map.py`, `scripts/check.ps1`, aktualizacja skilli `boss`/`programista`/`tester`), pełna realizacja Zadań M2.0–M2.4 (`sync_map.py`, `cycle_balance.py`, `refrigeration_diag.py`, `pipe_sizing.py`, `two_phase.py`) oraz odbiór QA Etapu M2 z `/tester` (`pyproject.toml` `[project.scripts]`, `cli/__main__.py`, PEP 562 w `cli/__init__.py`, `tests/test_m2_acceptance.py`; `ruff` czyste, 289/289 testów `pytest` + `hypothesis`, `sync_map.py --check` czyste) i zamknięcie Etapu M2 (`v0.2.0-m2`).