# Status projektu CoolNet-Py

## 1. Cel, faza projektu i rygory architektoniczne
- **Aktualny rozdzial:** **Rozdzial II — Faza Alfa (`v0.6.0-alpha` -> `v0.9.0-alpha`)** po zamknieciu Fundamentu Pre-Alfa (`v0.5.0-prealpha`, Etapy M1-M5).
- **Cel Fazy Alfa:** Karty parametrow technologicznych kazdego urzadzenia (P3), fizyka izolacji i punkt rosy (P4), automatyczny dobor srednic calej sieci (P2), ocena normowa EN 378 / F-gaz UE 2024/573 / PED (P5), skalowany podklad architektoniczny PNG/JPG z miarka (P14), szybki inspektor bez `gui_sandbox.py` (P11) oraz samodzielna paczka Windows `CoolNet.exe` (P13).
- **Zelazne zasady wykonawcze:**
  - **Miekka wskazowka rozmiaru pliku:** orientacyjnie ~200-400 linii kodu (bez sztucznego dzielenia ani sciskania spojnych modulow; twardy limit dotyczy wylacznie `ruff E501 <= 100`).
  - **Headless-First + SI:** cala fizyka, izolacja, auto-sizing, normy i matematyka podkladu 2D w czystym Pythonie bez importow `tkinter`; zakaz odwrotnej zaleznosci `project/ -> ui/`.
  - **Minimalizm w kodzie + Tryb Telegraf:** zero docstringow w nowych `.py`/testach, zero komentarzy w skryptach PowerShell, czysty ASCII w `.py` (wyjatki + 1-linijkowe `# FIX: ...` tylko przy nieoczywistych obejsciach), konwencja ASCII-PL w UI, odczyt wycinkowy duzych plikow (>300 linii).

## 2. Srodowisko i bramka jakosci
- **Repozytorium:** `crocens88/coolnet-py` (`main`, Trunk-Based Development).
- **Pelna bramka:** `.\scripts\check.ps1` (`ruff check .` + `pytest -q -n 4 --dist worksteal` + `python .\tools\sync_map.py --check`).
- **Mapa kodu AST:** `python .\tools\sync_map.py` -> `docs/mapa_kodu.md`.
- **Higiena kontekstu do nowych czatow `/boss`:** zalaczaj `docs/status.md`, `docs/mapa_kodu.md` oraz `docs/zeszyt_09_alfa_inzynieria_i_podklad.md`.

## 3. Postep kamieni milowych i plan fal (DAG) Fazy Alfa

### [DONE] Rozdzial I — Fundament Pre-Alfa (`v0.5.0-prealpha`)
- **[DONE] Etapy M1-M5:** rdzen fizyki odcinka i dwufazy, solvery sieci drzewiastych, `.coolnet.json` (v1) z `Undo/Redo`, GUI v2 (7 modulow Workbench Switcher, plotno CAD v2, BOM/OPEX).

### [IN PROGRESS] Rozdzial II — Faza Alfa (`docs/zeszyt_09_alfa_inzynieria_i_podklad.md`)
1. **[DONE] Etap A1 (Fala 1 + Sesja A1-QA):**
   - `[DONE]` `core/thermal_insulation.py`, `core/compliance.py`, `ui/underlay_geometry.py`.
   - `[DONE]` Wydzielenie `ui/quick_pipe_calc.py`, usuniecie `gui_sandbox.py` (`[CLEAN-A1-01]`) oraz aktualizacja in-place w `SchematicInspectorPanel` (`[PERF-M6-01]`).
2. **[DONE] Etap A2 — Karty parametrow, izolacja i auto-dobor sieci (Fala 2 + Sesje A2-QA-1/A2-QA-2):**
   - `[DONE]` `project/element_params.py`, `core/network_sizing.py`, `core/thermo.py` (`[FIX-A2-03]`).
   - `[DONE]` Schemat `PROJECT_SCHEMA_VERSION = 2` (`models.py`, `persistence.py`, `runner.py`, `bom_opex.py`).
   - `[DONE]` `ui/engineering_cards.py` (in-place) + integracja z `SchematicInspectorPanel` (`[INTEG-A2-02a]`).
   - `[DONE]` `auto_size_project_zone_si` (`runner.py`) + przycisk `Auto-dobor sieci` z `Undo/Redo` w `main_window.py` (`[INTEG-A2-02b]`, `643 passed`).
3. **[PAUSED] Etap A3B — Widok zgodnosci normowej EN 378 / F-gaz / PED:**
   - `[DONE] Krok A3B.1:` `src/coolnet/ui/compliance_panel.py`.
   - `[PAUSED] Krok A3B.2 (`/gui-dev`, `Sredni`):` wpiecie `ComplianceModulePanel` w `main_window.py` + `module_panels.py`.
4. **[DONE] Etap A4 — Wgrywanie i wyswietlanie podkladu PNG/JPG pod plotnem (`718 passed`):**
   - `[DONE] Fala 1 / A4.1:` `ProjectUnderlaySI` w `project/models.py` + serializacja wstecznie zgodna z v2 w `project/persistence.py` + wykluczenie `underlay` z `zone_physics_signature` w `ui/calc_coordinator.py`.
   - `[DONE] Fala 1 / A4.2:` `src/coolnet/ui/underlay_renderer.py` + `tests/test_underlay_renderer.py` (`Pillow`, viewport crop, `opacity`, cache + `master=canvas` dla `PhotoImage`).
   - `[DONE] Fala 2 / A4.3:` integracja w `ui/schematic_canvas_v2.py` i `ui/main_window.py` (podklad pod siatka + pasek `Podklad PNG/JPG`, `Pokaz/Ukryj`, `Krycie`, `Usun podklad` z `Undo/Redo`).
   - `[DONE] Fala 3 / A4-QA:` pelna bramka `718 passed`, naprawa `master=canvas` pod `pytest-xdist`, test E2E otwierania `.coolnet.json` z brakujacym plikiem PNG.
   - `[DEFERRED] Krok A4.4 (opcjonalny):` dwupunktowa kalibracja skali mysza na plotnie i narzedzie miarki `MEASURE_RULER` z przepisywaniem `L`.
5. **[TODO] Etap A5 — Dystrybucja Standalone Windows `CoolNet.exe` (`PyInstaller` + test dymny + wydanie `v0.9.0-alpha`).**

## 4. Rejestr odlozonych zadan
1. **[PARKED — opcjonalne po Alfie] Propozycje optymalizacji `ADR-perf-1..3`:** cache `(fluid, p, s)` i lepkosci zeotropow w `thermo.py`, wczesne odcinanie par `double_riser` w `pipe_sizing.py`/`network_sizing.py`, `canvas.move(...)` zamiast pelnego `redraw()` przy drag w `canvas_widget.py`. Nie blokuja Fazy Alfa.
2. **[DEFERRED] Krok A4.4:** interaktywna kalibracja 2-punktowa podkladu i miarka dlugosci `MEASURE_RULER` (matematyka juz istnieje w `ui/underlay_geometry.py`).
3. **[PAUSED] Krok A3B.2:** wpiecie gotowego `ComplianceModulePanel` w `main_window.py` i `module_panels.py`.

## 5. Rejestr decyzji architektonicznych (ADR)
- **ADR-A1-01:** Zamkniecie Pre-Alfy (`v0.5.0-prealpha`), usuniecie `gui_sandbox.py` na rzecz `ui/quick_pipe_calc.py` i in-place update w inspektorze.
- **ADR-A2-01:** Dedykowane karty parametrow technologicznych dla 7 klas obiektow oraz `network_sizing.py` w czystym `core/` operujacy na `ZoneNetworkSolverInputSI` i zbiorze `locked_edge_ids`.
- **ADR-A2-02:** Schemat projektu v2 (`engineering` w `Zone`/`Node`/`Edge` z pelna migracja `v0/v1 -> v2`), rownolegla bramka `pytest-xdist` (`-n 4 --dist worksteal`) i odroczenie mikro-optymalizacji `ADR-perf-1..3`.
- **ADR-A2-03:** Wydzielenie `ui/engineering_cards.py` jako niezaleznego komponentu in-place oraz bezokienkowego mostka `auto_size_project_zone_si` w `project/runner.py`.
- **ADR-A4-01:** Obsluga podkladow PNG/JPG przez `Pillow` z wycinaniem widocznego kadru (*viewport crop*).
- **ADR-A4-02:** Metadane podkladu przechowywane w `ProjectZoneSI.underlay: ProjectUnderlaySI | None = None` w `project/models.py` (z mapowaniem 1:1 do `ui/underlay_geometry.UnderlaySpec2D`), aby nie tworzyc cyklu `project/ -> ui/`; podzial Etapu A4 na podstawowe wgrywanie/wyswietlanie (A4.1-A4.3) oraz odlozona kalibracje 2-punktowa i miarke (A4.4).

## 6. Dokladny nastepny krok
- Wybor kolejnego zadania przed wydaniem `v0.9.0-alpha`:
  1. **Krok A3B.2 (`/gui-dev`, `Sredni`):** wpiecie gotowego `ComplianceModulePanel` w `main_window.py` + `module_panels.py` (domkniecie norm EN 378 / F-gaz / PED w GUI).
  2. **Krok A4.4 (`/gui-dev`, `Sredni`):** dwupunktowa kalibracja skali podkladu na plotnie + narzedzie miarki `MEASURE_RULER` z przepisywaniem `L`.
  3. **Etap A5 (`/programista` + `/tester`, `Sredni`):** paczka standalone Windows `CoolNet.exe` (`PyInstaller` + test dymny).