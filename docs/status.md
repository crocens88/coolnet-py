# Status projektu: CoolNet

## 1. Cel projektu
Aplikacja inżynierska w Pythonie 3.12+ do obliczeń hydraulicznych, termodynamicznych oraz doboru i diagnostyki instalacji chłodniczych oraz obiegów wtórnych w ścisłym układzie SI.

## 2. Środowisko i narzędzia jakości
- **OS / powłoka:** Windows / PowerShell + VS Code
- **Python:** 3.12+ (`.venv`)
- **Bramka jakości:** `.\scripts\check.ps1` (`ruff check .`, `pytest`, `python .\tools\sync_map.py --check`)
- **Testy własnościowe:** `pytest` + `hypothesis`

## 3. Postęp kamieni milowych
- [x] **Etap M1 (Fundament SI, katalogi, termodynamika, ciecze wtórne)** — ukończony i odebrany.
- [x] **Etap M2 (Hydraulika jednofazowa, przepływ dwufazowy, diagnostyka strefowa)** — ukończony i odebrany.
- [x] **Etap M3 / Zeszyt 06 (Topologia, bilans, solver i diagnostyka rozgałęzionej sieci strefy)** — ukończony i odebrany (`342 passed`, `ruff=0`, `sync_map=0`):
  - `src/coolnet/core/network_topology.py` (`tests/test_network_topology.py`)
  - `src/coolnet/core/network_balance.py` (`tests/test_network_balance.py`)
  - `src/coolnet/core/network_solver.py` (`tests/test_network_solver.py`)
  - `src/coolnet/core/network_diagnostics.py` (`tests/test_network_diagnostics.py`)
  - `tests/test_m3_acceptance.py` (testy integracyjne i akceptacyjne end-to-end)
- [ ] **Etap M4 / Zeszyt 07 (Model projektu wielostrefowego, trwałość `.coolnet.json`, autozapis, szablony, Undo/Redo i raport CLI sieci)** — Zeszyt 07 zatwierdzony, plan realizacji:
  - [ ] Krok 4.1 (`Programista`): `src/coolnet/project/models.py` + `tests/test_project_models.py` (niemutowalne drzewo projektu wielostrefowego SI, preferencje i $p_{\text{atm}}$, geometria 2D, walidacja Poziomu A, kaskadowe operacje edycyjne)
  - [ ] Krok 4.2 (`Programista`): `src/coolnet/project/persistence.py` + `tests/test_project_persistence.py` (serializacja `.coolnet.json`, potok migracji `v0 -> v1`, zapis atomowy, autozapis awaryjny *sidecar*)
  - [ ] Krok 4.3 (`Programista`): `src/coolnet/project/history.py` + `tests/test_project_history.py` (stos `Undo / Redo` z identyfikatorami rewizji, detekcja *no-op*, wycofywane transakcje grupowe, śledzenie `is_dirty`)
  - [ ] Krok 4.4 (`Programista`): `src/coolnet/project/runner.py` + `tests/test_project_runner.py` (mostek obliczeniowy Poziomu B do silnika M3 z izolacją błędów między strefami oraz szablony fabryczne i układy referencyjne)
  - [ ] Krok 4.5 (`Tester`): eksport `src/coolnet/project/__init__.py`, rozbudowa `src/coolnet/cli/main.py` o raport tabelaryczny projektu sieciowego oraz testy akceptacyjne `tests/test_m4_acceptance.py`

## 4. Rejestr decyzji architektonicznych (ADR)
- **ADR-001 (Układ SI w rdzeniu):** Cała warstwa `src/coolnet/core/` operuje wyłącznie w podstawowych jednostkach SI (`Pa`, `K`, `m`, `kg/s`, `J/kg`, `W`).
- **ADR-002 (Cache stanu HEOS w `thermo.py`):** Wewnętrzny bufor `_STATE_CACHE` przechowujący instancje `CP.AbstractState("HEOS", fluid)` (czyszczony przez `clear_thermo_cache()`) oraz ciśnieniowy fallback dolnej granicy nasycenia w `refrigeration_diag.py` dla mieszanin zeotropowych `.mix`.
- **ADR-003 (Podział solvera sieci na 4 bezstanowe warstwy):** Rozdzielenie walidacji grafu (`network_topology`), bilansu masy/entalpii (`network_balance`), iteracyjnego solvera ciśnień R-1/R-2/Z-1/Z-2 (`network_solver`) oraz analizy ścieżki krytycznej i ładunku (`network_diagnostics`).
- **ADR-004 (Architektura pakietu `coolnet.project` — Zeszyt 07):**
  1. Dwupoziomowa walidacja: Poziom A (integralność dokumentowa i referencyjna przy każdej edycji, dopuszczająca zapisywanie szkiców w trakcie rysowania) oddzielony od Poziomu B (gotowość obliczeniowa i kompatybilność chemiczna rur w `runner.py`).
  2. Gotowość schematu `v1` pod przyszłe GUI (Zeszyt 08): opcjonalne współrzędne 2D na węzłach i punkty trasy na krawędziach oraz zapis lokalnego $p_{\text{atm}}$ w preferencjach projektu bez naruszania czystości warstwy `core`.
  3. Śledzenie stanu zapisu w `Undo / Redo` za pomocą monotonicznego `revision_id` z filtracją zmian pozornych (*no-op*) oraz atomowy autozapis poboczny (`.autosave.json`) niezerujący flagi `is_dirty`.

## 5. Rejestr odłożonych usterek dla Testera
- *(Brak — lista wyczyszczona po odbiorze Etapu M3).*

## 6. Następny krok
1. Potwierdzić zieloną bramkę `.\scripts\check.ps1` i punkt kontrolny Git dla dokumentacji startowej Etapu M4.
2. Wystawić `ZLECENIE DLA PROGRAMISTY` na Krok 4.1: `src/coolnet/project/models.py` oraz `tests/test_project_models.py`.