# Status projektu CoolNet-Py

## 1. Cel, faza projektu i rygory architektoniczne
- **Aktualny rozdzial:** **Rozdzial II — Faza Alfa (`v0.6.0-alpha` -> `v0.9.0-alpha`)** po zamknieciu Fundamentu Pre-Alfa (`v0.5.0-prealpha`, Etapy M1-M5).
- **Cel Fazy Alfa:** Karty parametrow technologicznych kazdego urzadzenia (P3), fizyka izolacji i punkt rosy (P4), automatyczny dobor srednic calej sieci (P2), ocena normowa EN 378 / F-gaz UE 2024/573 / PED (P5), skalowany podklad architektoniczny PNG/JPG z miarka (P14), szybki inspektor bez `gui_sandbox.py` (P11) oraz samodzielna paczka Windows `CoolNet.exe` (P13).
- **Zelazne zasady wykonawcze:**
  - **Miekka wskazowka rozmiaru pliku:** orientacyjnie ~200-400 linii kodu (bez sztucznego dzielenia ani sciskania spojnych modulow).
  - **Headless-First + SI:** cala fizyka, izolacja, auto-sizing, normy i matematyka podkladu 2D w czystym Pythonie bez importow `tkinter`.
  - **Minimalizm w kodzie + Tryb Telegraf:** zero docstringow w nowych `.py`/testach, zero komentarzy w skryptach PowerShell, czysty ASCII w `.py` (wyjatki + 1-linijkowe `# FIX: ...` tylko przy nieoczywistych obejsciach), konwencja ASCII-PL w UI, brak samowolnego profilowania `--durations` w QA bez wyraznej komendy.

## 2. Srodowisko i bramka jakosci
- **Repozytorium:** `crocens88/coolnet-py` (`main`, Trunk-Based Development).
- **Pelna bramka:** `.\scripts\check.ps1` (`ruff check .` + `pytest -q` + `python .\tools\sync_map.py --check`).
- **Mapa kodu AST:** `python .\tools\sync_map.py` -> `docs/mapa_kodu.md`.
- **Higiena kontekstu do nowych czatow `/boss`:** zalaczaj `docs/status.md`, `docs/mapa_kodu.md` oraz `docs/zeszyt_09_alfa_inzynieria_i_podklad.md`.

## 3. Postep kamieni milowych i plan fal (DAG) Fazy Alfa

### [DONE] Rozdzial I — Fundament Pre-Alfa (`v0.5.0-prealpha`)
- **[DONE] Etapy M1-M5:** rdzen fizyki odcinka i dwufazy, solvery sieci drzewiastych, `.coolnet.json` (v1) z `Undo/Redo`, GUI v2 (7 modulow Workbench Switcher, plotno CAD v2, BOM/OPEX).

### [IN PROGRESS] Rozdzial II — Faza Alfa (`docs/zeszyt_09_alfa_inzynieria_i_podklad.md`)
1. **[DONE] Etap A1 (Fala 1 + Sesja A1-QA):**
   - `[DONE]` `core/thermal_insulation.py`, `core/compliance.py`, `ui/underlay_geometry.py`.
   - `[DONE]` Wydzielenie `ui/quick_pipe_calc.py`, calkowite usuniecie `gui_sandbox.py` (`[CLEAN-A1-01]`) oraz aktualizacja in-place w `SchematicInspectorPanel` (`[PERF-M6-01]`).
2. **[IN PROGRESS] Fala 2 — Karty parametrow elementow i silnik auto-doboru sieci:**
   - `[DONE] Krok A2.1 (P3 + P4):` `src/coolnet/project/element_params.py` + `tests/test_element_params.py` (12 testow `pytest` + `hypothesis`, karty 7 klas obiektow, serializacja JSON, translatory SI).
   - `[IN PROGRESS] Krok A3.1 (P2):` `src/coolnet/core/network_sizing.py` + `tests/test_network_sizing.py` — odblokowano Pre-Mortem, oczekuje na raport koncowy od `/programista`.
3. **[TODO] Sesja A2-QA (`/tester`, model `Sredni`):**
   - Migracja schematu projektu `v1 -> v2` w `project/models.py`, `project/persistence.py`, `project/runner.py` i `ui/bom_opex.py`.
   - Podpiecie kart parametrow technologicznych w `SchematicInspectorPanel` oraz akcji `Auto-dobor sieci` w GUI (`Undo/Redo`).
   - Poprawka bisekcji zeotropowej w `core/thermo.py` (`[FIX-A2-03]`).
4. **[TODO] Etap A3B — Widok zgodnosci normowej EN 378 / F-gaz / PED (`ui/compliance_panel.py` + integracja z `main_window.py`).**
5. **[TODO] Etap A4 — Renderer podkladu PNG/JPG (`Pillow`) i miarka na plotnie (`ui/underlay_renderer.py` + integracja z `SchematicCanvasV2`).**
6. **[TODO] Etap A5 — Dystrybucja Standalone Windows `CoolNet.exe` (`PyInstaller` + test dymny + wydanie `v0.9.0-alpha`).**

## 4. Rejestr odlozonych zadan na Sesje A2-QA
1. **[INTEG-A2-01]** Osadzenie struktur z `element_params.py` w `ProjectZoneSI` / `ProjectNodeSI` / `ProjectEdgeSI` (schemat `PROJECT_SCHEMA_VERSION = 2` z pelna migracja `v0/v1 -> v2`) i automatyczne przeliczanie kart w `runner.py`.
2. **[INTEG-A2-02]** Rozbudowa `SchematicInspectorPanel` (z zachowaniem szybkiego odswiezania in-place!) o edycje pol kart urzadzen, izolacji rury i klodki srednicy + przycisk `Auto-dobor sieci`.
3. **[FIX-A2-03]** `src/coolnet/core/thermo.py`: w `saturation_from_temperature_si` dla mieszanin zeotropowych (`R448A.mix`) obnizyc gorny kraniec bisekcji cisnieniowej ponizej strefy niestabilnej `0.99 * p_crit` (lub uzyc bezpiecznego przedzialu po `saturation_from_pressure_si`), a nastepnie uproscic obejscie `# FIX` w `element_params.py`.

## 5. Rejestr decyzji architektonicznych (ADR)
- **ADR-A1-01:** Zamkniecie Pre-Alfy (`v0.5.0-prealpha`), usuniecie `gui_sandbox.py` na rzecz `ui/quick_pipe_calc.py` i in-place update w inspektorze.
- **ADR-A2-01:** Dedykowane karty parametrow technologicznych dla 7 klas obiektow oraz `network_sizing.py` w czystym `core/` operujacy na `ZoneNetworkSolverInputSI` i zbiorze `locked_edge_ids`.
- **ADR-A4-01:** Obsluga podkladow PNG/JPG przez `Pillow` z wycinaniem widocznego kadru (*viewport crop*).

## 6. Dokladny nastepny krok
1. W nowym czacie `/boss` zweryfikowac i ewentualnie zaktualizowac skille `boss`, `tester`, `programista` (scisle pojedynczo!).
2. Odebrac raport z **Kroku A3.1** (`network_sizing.py`) lub wystawic go ponownie, jesli nie zostal domkniety.
3. Wystawic `ZLECENIE DLA TESTERA` na **Sesje A2-QA** (`[INTEG-A2-01]`, `[INTEG-A2-02]`, `[FIX-A2-03]`).