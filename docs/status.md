# Status projektu CoolNet-Py

## 1. Cel, faza projektu i rygory architektoniczne
- **Aktualny rozdzial:** **Rozdzial II — Faza Alfa (`v0.6.0-alpha` -> `v0.9.0-alpha`)** po zamknieciu Fundamentu Pre-Alfa (`v0.5.0-prealpha`, Etapy M1-M5).
- **Cel Fazy Alfa:** Karty parametrow technologicznych kazdego urzadzenia (P3), fizyka izolacji i punkt rosy (P4), automatyczny dobor srednic calej sieci (P2), ocena normowa EN 378 / F-gaz UE 2024/573 / PED (P5), skalowany podklad architektoniczny PNG/JPG z miarka (P14), szybki inspektor bez `gui_sandbox.py` (P11) oraz samodzielna paczka Windows `CoolNet.exe` (P13).
- **Zelazne zasady wykonawcze:**
  - **Miekka wskazowka rozmiaru pliku:** orientacyjnie ~200-400 linii kodu (bez sztucznego dzielenia ani sciskania spojnych modulow; twardy limit dotyczy wylacznie `ruff E501 <= 100`).
  - **Headless-First + SI:** cala fizyka, izolacja, auto-sizing, normy i matematyka podkladu 2D w czystym Pythonie bez importow `tkinter`.
  - **Minimalizm w kodzie + Tryb Telegraf:** zero docstringow w nowych `.py`/testach, zero komentarzy w skryptach PowerShell, czysty ASCII w `.py` (wyjatki + 1-linijkowe `# FIX: ...` tylko przy nieoczywistych obejsciach), konwencja ASCII-PL w UI, brak samowolnego profilowania `--durations` w QA bez wyraznej komendy.

## 2. Srodowisko i bramka jakosci
- **Repozytorium:** `crocens88/coolnet-py` (`main`, Trunk-Based Development).
- **Pelna bramka:** `.\scripts\check.ps1` (`ruff check .` + `pytest -q -n auto --dist worksteal` + `python .\tools\sync_map.py --check`).
- **Mapa kodu AST:** `python .\tools\sync_map.py` -> `docs/mapa_kodu.md`.
- **Higiena kontekstu do nowych czatow `/boss`:** zalaczaj `docs/status.md`, `docs/mapa_kodu.md` oraz `docs/zeszyt_09_alfa_inzynieria_i_podklad.md`.

## 3. Postep kamieni milowych i plan fal (DAG) Fazy Alfa

### [DONE] Rozdzial I — Fundament Pre-Alfa (`v0.5.0-prealpha`)
- **[DONE] Etapy M1-M5:** rdzen fizyki odcinka i dwufazy, solvery sieci drzewiastych, `.coolnet.json` (v1) z `Undo/Redo`, GUI v2 (7 modulow Workbench Switcher, plotno CAD v2, BOM/OPEX).

### [IN PROGRESS] Rozdzial II — Faza Alfa (`docs/zeszyt_09_alfa_inzynieria_i_podklad.md`)
1. **[DONE] Etap A1 (Fala 1 + Sesja A1-QA):**
   - `[DONE]` `core/thermal_insulation.py`, `core/compliance.py`, `ui/underlay_geometry.py`.
   - `[DONE]` Wydzielenie `ui/quick_pipe_calc.py`, usuniecie `gui_sandbox.py` (`[CLEAN-A1-01]`) oraz aktualizacja in-place w `SchematicInspectorPanel` (`[PERF-M6-01]`).
2. **[DONE] Fala 2 — Karty parametrow elementow i silnik auto-doboru sieci:**
   - `[DONE] Krok A2.1 (P3 + P4):` `src/coolnet/project/element_params.py` + `tests/test_element_params.py`.
   - `[DONE] Krok A3.1 (P2):` `src/coolnet/core/network_sizing.py` + `tests/test_network_sizing.py`.
3. **[DONE] Sesja A2-QA-1 + Infrastruktura `pytest-xdist`:**
   - `[DONE]` `[FIX-A2-03]` Poprawka bisekcji zeotropowej i resetu przyblizenia VLE w `core/thermo.py` + uproszczenie `element_params.py`.
   - `[DONE]` `[INTEG-A2-01]` Schemat `PROJECT_SCHEMA_VERSION = 2` (`project/models.py`, `project/persistence.py` z migracja `v0/v1 -> v2`), przeliczanie kart w `project/runner.py`, izolacja w `ui/bom_opex.py`, `tests/test_project_v2_migration.py`.
   - `[DONE]` `pytest-xdist` (`-n auto --dist worksteal`) w `pyproject.toml` i `scripts/check.ps1`, `_SAT_T_CACHE` w `thermo.py`, fix tolerancji `GEOM_POINT_EPS` w `ui/canvas_geometry.py` (625 testow ~42 s).
4. **[TODO] Sesja A2-QA-2 (`/tester`, model `Sredni`):**
   - `[INTEG-A2-02]` Podpiecie kart parametrow technologicznych, izolacji i klodki srednicy w `SchematicInspectorPanel` (z zachowaniem in-place!) oraz akcji `Auto-dobor sieci` w GUI (`Undo/Redo`).
5. **[TODO] Etap A3B — Widok zgodnosci normowej EN 378 / F-gaz / PED (`ui/compliance_panel.py` + integracja z `main_window.py`).**
6. **[TODO] Etap A4 — Renderer podkladu PNG/JPG (`Pillow`) i miarka na plotnie (`ui/underlay_renderer.py` + integracja z `SchematicCanvasV2`).**
7. **[TODO] Etap A5 — Dystrybucja Standalone Windows `CoolNet.exe` (`PyInstaller` + test dymny + wydanie `v0.9.0-alpha`).**

## 4. Rejestr odlozonych zadan
1. **[INTEG-A2-02] (na Sesje A2-QA-2):** Rozbudowa `SchematicInspectorPanel` (z zachowaniem szybkiego odswiezania in-place!) o edycje pol kart urzadzen (`engineering`), izolacji rury i klodki srednicy + przycisk `Auto-dobor sieci` wywolujacy `size_zone_network_si` jako pojedyncza transakcje `Undo/Redo`.
2. **[PARKED — opcjonalne po Alfie] Propozycje optymalizacji `ADR-perf-1..3`:** cache `(fluid, p, s)` i lepkosci zeotropow w `thermo.py`, wczesne odcinanie par `double_riser` w `pipe_sizing.py`/`network_sizing.py`, `canvas.move(...)` zamiast pelnego `redraw()` przy drag w `canvas_widget.py`. Nie blokuja Fazy Alfa.

## 5. Rejestr decyzji architektonicznych (ADR)
- **ADR-A1-01:** Zamkniecie Pre-Alfy (`v0.5.0-prealpha`), usuniecie `gui_sandbox.py` na rzecz `ui/quick_pipe_calc.py` i in-place update w inspektorze.
- **ADR-A2-01:** Dedykowane karty parametrow technologicznych dla 7 klas obiektow oraz `network_sizing.py` w czystym `core/` operujacy na `ZoneNetworkSolverInputSI` i zbiorze `locked_edge_ids`.
- **ADR-A2-02:** Schemat projektu v2 (`engineering` w `Zone`/`Node`/`Edge` z pelna migracja `v0/v1 -> v2`), rownolegla bramka `pytest-xdist` (`-n auto --dist worksteal`) i odroczenie mikro-optymalizacji `ADR-perf-1..3`.
- **ADR-A4-01:** Obsluga podkladow PNG/JPG przez `Pillow` z wycinaniem widocznego kadru (*viewport crop*).

## 6. Dokladny nastepny krok
1. W nowym czacie `/boss` zsynchronizowac ewentualne drobne roznice w skillu `boss` (`pytest-xdist` + limit 2-3 plikow w zleceniach dla `/tester`).
2. Wystawic `ZLECENIE DLA TESTERA` na **Sesje A2-QA-2** (`[INTEG-A2-02]`: podpiecie kart `engineering`, izolacji, klodki i przycisku `Auto-dobor sieci` w GUI).
3. Po odbiorze Sesji A2-QA-2 rozpoczac **Etap A3B** (`ui/compliance_panel.py`).