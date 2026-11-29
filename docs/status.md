# Status projektu: CoolNet

## 1. Cel projektu
Aplikacja inżynierska w Pythonie 3.12+ do obliczeń hydraulicznych, termodynamicznych oraz doboru i diagnostyki instalacji chłodniczych oraz obiegów wtórnych w ścisłym układzie SI.

## 2. Środowisko i narzędzia jakości
- **OS / powłoka:** Windows / PowerShell + VS Code
- **Python:** 3.12+ (`.venv`)
- **Zdalne repozytorium GitHub:** `origin` -> `https://github.com/crocens88/coolnet-py.git` (model Trunk-Based `main`, tagi `v0.X.0-mX`)
- **Bramka jakości:** `.\scripts\check.ps1` (`ruff check .`, `pytest`, `python .\tools\sync_map.py --check`)
- **Testy własnościowe:** `pytest` + `hypothesis`

## 3. Postęp kamieni milowych
- [x] **Etap M1 (Fundament SI, katalogi, termodynamika, ciecze wtórne)** — ukończony i odebrany (`v0.1.0-m1`).
- [x] **Etap M2 (Hydraulika jednofazowa, przepływ dwufazowy, diagnostyka strefowa)** — ukończony i odebrany (`v0.2.0-m2`).
- [x] **Etap M3 / Zeszyt 06 (Topologia, bilans, solver i diagnostyka rozgałęzionej sieci strefy)** — ukończony i odebrany (`342 passed`, `v0.3.0-m3`):
  - `src/coolnet/core/network_topology.py` (`tests/test_network_topology.py`)
  - `src/coolnet/core/network_balance.py` (`tests/test_network_balance.py`)
  - `src/coolnet/core/network_solver.py` (`tests/test_network_solver.py`)
  - `src/coolnet/core/network_diagnostics.py` (`tests/test_network_diagnostics.py`)
  - `tests/test_m3_acceptance.py`
- [x] **Etap M4 / Zeszyt 07 (Model projektu wielostrefowego, trwałość `.coolnet.json`, autozapis, szablony, Undo/Redo i raport CLI sieci)** — ukończony i odebrany (`414 passed in 23.44s`, `ruff=0`, `sync_map=0`, `v0.4.0-m4`):
  - `src/coolnet/project/models.py` (`tests/test_project_models.py`)
  - `src/coolnet/project/persistence.py` (`tests/test_project_persistence.py`)
  - `src/coolnet/project/history.py` (`tests/test_project_history.py`)
  - `src/coolnet/project/runner.py` (`tests/test_project_runner.py`)
  - `src/coolnet/project/templates.py` (`tests/test_project_templates.py`)
  - `src/coolnet/project/__init__.py` (jawny leniwy eksport PEP 562 — 55 symboli)
  - `src/coolnet/cli/main.py` (`tests/test_cli.py`) — raport tabelaryczny projektu sieciowego
  - `tests/test_m4_acceptance.py` — testy akceptacyjne end-to-end i izolacja ładowania CoolProp
- [ ] **Etap M5 / Zeszyt 08 (Aplikacja okienkowa GUI, interaktywne płótno schematu i wizualizacja diagnostyki)** — oczekuje na opracowanie Zeszytu 08 (`docs/zeszyt_08_interfejs_plotno_i_raporty.md`) oraz planu fal (DAG).
- [ ] **Etap M6 (Raportowanie PDF/CSV, zestawienie materiałowe BOM, walidacja krzyżowa i dystrybucja wykonywalna)** — zaplanowany po odbiorze GUI.

## 4. Rejestr decyzji architektonicznych (ADR)
- **ADR-001 (Układ SI w rdzeniu):** Cała warstwa `src/coolnet/core/` operuje wyłącznie w podstawowych jednostkach SI (`Pa`, `K`, `m`, `kg/s`, `J/kg`, `W`).
- **ADR-002 (Cache stanu HEOS w `thermo.py`):** Wewnętrzny bufor `_STATE_CACHE` przechowujący instancje `CP.AbstractState("HEOS", fluid)` (czyszczony przez `clear_thermo_cache()`) oraz ciśnieniowy fallback dolnej granicy nasycenia w `refrigeration_diag.py` dla mieszanin zeotropowych `.mix`.
- **ADR-003 (Podział solvera sieci na 4 bezstanowe warstwy):** Rozdzielenie walidacji grafu (`network_topology`), bilansu masy/entalpii (`network_balance`), iteracyjnego solvera ciśnień R-1/R-2/Z-1/Z-2 (`network_solver`) oraz analizy ścieżki krytycznej i ładunku (`network_diagnostics`).
- **ADR-004 (Architektura pakietu `coolnet.project` — Zeszyt 07):**
  1. Dwupoziomowa walidacja: Poziom A (integralność dokumentowa i referencyjna przy każdej edycji, dopuszczająca zapisywanie szkiców w trakcie rysowania) oddzielony od Poziomu B (gotowość obliczeniowa i kompatybilność chemiczna rur w `runner.py`).
  2. Gotowość schematu `v1` pod przyszłe GUI (Zeszyt 08): opcjonalne współrzędne 2D na węzłach i punkty trasy na krawędziach oraz zapis lokalnego $p_{\text{atm}}$ w preferencjach projektu bez naruszania czystości warstwy `core`.
  3. Śledzenie stanu zapisu w `Undo / Redo` za pomocą monotonicznego `revision_id` z filtracją zmian pozornych (*no-op*) oraz atomowy autozapis poboczny (`.autosave.json`) niezerujący flagi `is_dirty`.
- **ADR-005 (Leniwe ładowanie `CoolProp` w warstwie `core`):** W `thermo.py`, `pipe_solver.py` oraz `secondary_fluids.py` odroczono ładowanie natywnej biblioteki C++ `CoolProp` do pierwszego wywołania obliczeniowego (`_LazyCoolPropProxy` / `_LazyPropsSI`), dzięki czemu import pakietu `coolnet.project` i operacje dokumentowe nie ponoszą narzutu inicjalizacji `CoolProp`.

## 5. Rejestr odłożonych usterek dla Testera
- *(Brak — lista wyczyszczona po odbiorze Etapu M4).*

## 6. Następny krok
1. Opracować i zapisać czysto koncepcyjny **Zeszyt 08 (`docs/zeszyt_08_interfejs_plotno_i_raporty.md`)** dla Etapu M5 (wybór stosu GUI, ergonomia płótna schematu, obliczanie w tle, konwersja jednostek w locie, wizualizacja diagnostyki).
2. Rozpisać plan realizacji Etapu M5 na fale zależności (DAG) z doborem modeli (`NEON` / `Średni` / `Carbon`) i rozpocząć kodowanie od Fali 1.