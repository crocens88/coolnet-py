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
- [ ] **Etap M4 / Zeszyt 07 (Plik projektu, wersjonowanie schematu i historia Undo/Redo)** — w przygotowaniu.

## 4. Rejestr decyzji architektonicznych (ADR)
- **ADR-001 (Układ SI w rdzeniu):** Cała warstwa `src/coolnet/core/` operuje wyłącznie w podstawowych jednostkach SI (`Pa`, `K`, `m`, `kg/s`, `J/kg`, `W`).
- **ADR-002 (Cache stanu HEOS w `thermo.py`):** Wewnętrzny bufor `_STATE_CACHE` przechowujący instancje `CP.AbstractState("HEOS", fluid)` (czyszczony przez `clear_thermo_cache()`) oraz ciśnieniowy fallback dolnej granicy nasycenia w `refrigeration_diag.py` dla mieszanin zeotropowych `.mix`.
- **ADR-003 (Podział solvera sieci na 4 bezstanowe warstwy):** Rozdzielenie walidacji grafu (`network_topology`), bilansu masy/entalpii (`network_balance`), iteracyjnego solvera ciśnień R-1/R-2/Z-1/Z-2 (`network_solver`) oraz analizy ścieżki krytycznej i ładunku (`network_diagnostics`).

## 5. Rejestr odłożonych usterek dla Testera
- *(Brak — lista wyczyszczona po odbiorze Etapu M3).*

## 6. Następny krok
1. Zapisać punkt kontrolny Git dla zamkniętego Etapu M3 (`feat(m3): complete zone network solver and diagnostics (Zeszyt 06)`).
2. Opracować i zapisać specyfikację koncepcyjną `docs/zeszyt_07_projekt_i_trwalosc.md` przed pierwszym zleceniem kodowym Etapu M4.