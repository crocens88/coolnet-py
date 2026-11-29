# Status projektu: CoolNet

## 1. Cel projektu
Aplikacja inżynierska w Pythonie 3.12+ do obliczeń hydraulicznych, termodynamicznych oraz doboru i diagnostyki instalacji chłodniczych oraz obiegów wtórnych w ścisłym układzie SI.

## 2. Środowisko i narzędzia jakości
- **OS / powłoka:** Windows / PowerShell + VS Code
- **Python:** 3.12+ (`.venv`)
- **Toolkit GUI:** wbudowany `tkinter` + `ttk` (styl surowy, prosty i funkcjonalny, zero zewnętrznych zależności okienkowych)
- **Zdalne repozytorium GitHub:** `origin` -> `https://github.com/crocens88/coolnet-py.git` (model Trunk-Based `main`, tagi `v0.X.0-mX`)
- **Bramka jakości:** `.\scripts\check.ps1` (`ruff check .`, `pytest`, `python .\tools\sync_map.py --check`)
- **Testy własnościowe:** `pytest` + `hypothesis`

## 3. Postęp kamieni milowych
- [x] **Etap M1 (Fundament SI, katalogi, termodynamika, ciecze wtórne)** — ukończony i odebrany (`v0.1.0-m1`).
- [x] **Etap M2 (Hydraulika jednofazowa, przepływ dwufazowy, diagnostyka strefowa)** — ukończony i odebrany (`v0.2.0-m2`).
- [x] **Etap M3 / Zeszyt 06 (Topologia, bilans, solver i diagnostyka rozgałęzionej sieci strefy)** — ukończony i odebrany (`342 passed`, `v0.3.0-m3`).
- [x] **Etap M4 / Zeszyt 07 (Model projektu wielostrefowego, trwałość `.coolnet.json`, autozapis, szablony, Undo/Redo i raport CLI sieci)** — ukończony i odebrany (`414 passed in 23.44s`, `v0.4.0-m4`).
- [ ] **Etap M5 / Zeszyt 08 — część GUI (`tkinter` + `ttk`, proste i funkcjonalne okno robocze, płótno schematu, jednostki w locie i diagnostyka)** — Zeszyt 08 zatwierdzony, plan realizacji w falach (DAG):
  - **Fala 1 (równoległa — 3 niezależne bezokienkowe moduły fundamentowe UI) — UKOŃCZONA (`458 passed`):**
    - [x] Krok 5.1 (`Programista`, model `Średni`): `src/coolnet/ui/canvas_geometry.py` + `tests/test_ui_canvas_geometry.py` (kamera 2D, zoom względem kursora, fit-to-view, siatka, hit-testing węzłów/łamanych, routing ortogonalny L/Z, podział łamanej i detekcja zakrętów 90°)
    - [x] Krok 5.3 (`Programista`, model `Średni`): `src/coolnet/ui/unit_presenter.py` + `tests/test_ui_unit_presenter.py` (dwukierunkowy adapter jednostek w locie z lokalnym p_atm i rozdziałem T od dT, ochrona bit-po-bicie przed dryfem zaokrągleń, modele tabel/etykiet/dymków i 4-poziomowa klasyfikacja wizualna diagnostyki)
    - [x] Krok 5.4 (`Programista`, model `Średni`): `src/coolnet/ui/calc_coordinator.py` + `tests/test_ui_calc_coordinator.py` (wielowątkowy koordynator obliczeń w tle spięty z revision_id, odrzucanie przestarzałych rewizji, cache klucza fizycznego strefy i indeks Centrum Diagnostyki)
  - **Fala 2 (równoległa — edycja graficzna i kontroler sesji):**
    - [ ] Krok 5.2 (`Programista`, model `Średni`): `src/coolnet/ui/graph_editing.py` + `tests/test_ui_graph_editing.py` (przecinanie rury nowym węzłem w proporcji alfa z zachowaniem niezmienników L/dz/Q i liczby kształtek, przesuwanie pojedyncze/grupowe, usuwanie grupowe, jawna synchronizacja kolan 90°, auto-układ 2D drzewa)
    - [ ] Krok 5.5 (`Programista`, model `Średni`): `src/coolnet/ui/session_controller.py` + `tests/test_ui_session_controller.py` (bezokienkowy kontroler sesji łączący Undo/Redo, transakcje edycyjne, zmianę jednostek w locie, koordynator obliczeń, nawigację diagnostyczną oraz autozapis/odzyskiwanie `.coolnet.autosave.json`)
  - **Fala 3 (prosta powłoka okienkowa `tkinter` + `ttk`):**
    - [ ] Krok 5.6 (`Programista`, model `Średni`): `src/coolnet/ui/canvas_widget.py` + `tests/test_ui_canvas_widget.py` (funkcjonalny widżet `tk.Canvas` — siatka, węzły, rury ortogonalne, kolory diagnostyki, ścieżka krytyczna, zaznaczanie i przeciąganie)
    - [ ] Krok 5.7 (`Programista`, model `Średni`): `src/coolnet/ui/main_window.py` + `tests/test_ui_main_window.py` (główne okno `ttk.PanedWindow` / `ttk.Notebook`: pasek narzędzi, inspektor właściwości, tabela `ttk.Treeview`, Centrum Diagnostyki i zakładka szybkiego kalkulatora odcinka)
  - **Fala 4 (integracja pakietu/CLI i odbiór QA):**
    - [ ] Krok 5.8 (`Tester`, model `Średni`): `src/coolnet/ui/__init__.py`, integracja CLI startu GUI, profilowanie czasu testów i testy akceptacyjne `tests/test_m5_acceptance.py`
- [ ] **Etap M6 / Zeszyt 08 — część wykonawcza (Zestawienie materiałowe BOM, eksporty SVG/CSV/HTML-do-druku, walidacja krzyżowa i paczka `.exe`)** — zaplanowany po odbiorze Etapu M5.

## 4. Rejestr decyzji architektonicznych (ADR)
- **ADR-001 (Układ SI w rdzeniu):** Cała warstwa `src/coolnet/core/` operuje wyłącznie w podstawowych jednostkach SI (`Pa`, `K`, `m`, `kg/s`, `J/kg`, `W`).
- **ADR-002 (Cache stanu HEOS w `thermo.py`):** Wewnętrzny bufor `_STATE_CACHE` dla `CP.AbstractState("HEOS", fluid)` oraz ciśnieniowy fallback dolnej granicy nasycenia w `refrigeration_diag.py`.
- **ADR-003 (Podział solvera sieci na 4 bezstanowe warstwy):** `network_topology`, `network_balance`, `network_solver`, `network_diagnostics`.
- **ADR-004 (Architektura pakietu `coolnet.project` — Zeszyt 07):** Walidacja Poziom A vs Poziom B, współrzędne 2D i lokalne `p_atm` w schemacie `v1`, `revision_id` w `Undo/Redo` oraz autozapis `.coolnet.autosave.json`.
- **ADR-005 (Leniwe ładowanie `CoolProp` w warstwie `core`):** Odroczenie inicjalizacji C++ `CoolProp` do pierwszego wywołania obliczeniowego.
- **ADR-006 (Architektura Headless-First warstwy `coolnet.ui` i wybór `tkinter` + `ttk` — Zeszyt 08):**
  1. Cała matematyka płótna 2D, routing ortogonalny, przecinanie rur z zachowaniem niezmienników długości/rzędnych/kształtek, konwersja jednostek w locie bez dryfu zaokrągleń oraz koordynator obliczeń w tle powstają jako bezokienkowe moduły w czystym Pythonie testowane w `pytest` + `hypothesis`.
  2. Przesuwanie elementów na płótnie 2D nie nadpisuje fizycznej długości $L$ ani $\Delta z$, a zakręty $90^\circ$ trasy 2D aktualizują kolana wyłącznie na jawne żądanie użytkownika.
  3. Zestawienie BOM grupuje armaturę z wymiarem rury macierzystej i stosuje epsilonową ochronę `ceil` ($10^{-12}$).
  4. Powłoka okienkowa w Fali 3 wykorzystuje wyłącznie standardowy `tkinter` + `ttk` w stylu prostym i funkcjonalnym (bez zewnętrznych frameworków GUI i bez zbędnych ozdobników).

## 5. Rejestr odłożonych usterek dla Testera
- *(Brak).*

## 6. Następny krok
1. Zrealizować równoległą **Falę 2** Etapu M5 — Kroki **5.2** (`graph_editing.py`) oraz **5.5** (`session_controller.py`), odebrać oba raporty i wystawić Falę 3 (`canvas_widget.py` + `main_window.py`).