# Status projektu CoolNet-Py

## 1. Cel, faza projektu i rygory architektoniczne
- **Aktualny rozdzial:** **Rozdzial II — Faza Alfa (`v0.6.0-alpha` -> `v0.8.0-alpha`) — ZAMKNIETY ZESZYT 09** (bez paczki `.exe`).
- **Cel Fazy Alfa (Zeszyt 09):** Karty parametrow technologicznych kazdego urzadzenia (P3), fizyka izolacji i punkt rosy (P4), automatyczny dobor srednic calej sieci (P2), ocena normowa EN 378 / F-gaz UE 2024/573 / PED (P5), skalowany podklad architektoniczny PNG/JPG/PDF z kalibracja 2-pkt i miarka (P14) oraz szybki inspektor in-place bez `gui_sandbox.py` (P11).
- **Zelazne zasady wykonawcze:**
  - **Miekka wskazowka rozmiaru pliku:** orientacyjnie ~200-400 linii kodu (bez sztucznego dzielenia ani sciskania spojnych modulow; twardy limit dotyczy wylacznie `ruff E501 <= 100`).
  - **Headless-First + SI:** cala fizyka, izolacja, auto-sizing, normy i matematyka podkladu 2D w czystym Pythonie bez importow `tkinter`; zakaz odwrotnej zaleznosci `project/ -> ui/`.
  - **Minimalizm w kodzie + Tryb Telegraf:** zero docstringow w nowych `.py`/testach, zero komentarzy w skryptach PowerShell, czysty ASCII w `.py` (wyjatki + 1-linijkowe `# FIX: ...` tylko przy nieoczywistych obejsciach), konwencja ASCII-PL w UI, odczyt wycinkowy duzych plikow (>300 linii).

## 2. Srodowisko i bramka jakosci
- **Repozytorium:** `crocens88/coolnet-py` (`main`, Trunk-Based Development).
- **Pelna bramka:** `.\scripts\check.ps1` (`ruff check .` + `pytest -q -n 4 --dist worksteal` + `python .\tools\sync_map.py --check`).
- **Mapa kodu AST:** `python .\tools\sync_map.py` -> `docs/mapa_kodu.md`.
- **Higiena kontekstu do nowych czatow `/boss`:** zalaczaj `docs/status.md`, `docs/mapa_kodu.md` oraz `docs/plan_ramowy.md` (przy planowaniu kolejnego rozdzialu/zeszytu).

## 3. Postep kamieni milowych i plan fal (DAG)

### [DONE] Rozdzial I — Fundament Pre-Alfa (`v0.5.0-prealpha`)
- **[DONE] Etapy M1-M5:** rdzen fizyki odcinka i dwufazy, solvery sieci drzewiastych, `.coolnet.json` (v1) z `Undo/Redo`, GUI v2 (7 modulow Workbench Switcher, plotno CAD v2, BOM/OPEX).

### [DONE] Rozdzial II — Faza Alfa / Zeszyt 09 (`v0.8.0-alpha`, `766 passed`)
1. **[DONE] Etap A1 (Fala 1 + Sesja A1-QA):** `core/thermal_insulation.py`, `core/compliance.py`, `ui/underlay_geometry.py`, `ui/quick_pipe_calc.py`, usuniecie `gui_sandbox.py`, in-place update w `SchematicInspectorPanel`.
2. **[DONE] Etap A2 (Fala 2 + Sesje A2-QA):** `project/element_params.py`, `core/network_sizing.py`, schemat `PROJECT_SCHEMA_VERSION = 2` z migracja `v0/v1 -> v2`, `ui/engineering_cards.py` (in-place), `auto_size_project_zone_si` + przycisk `Auto-dobor sieci` z `Undo/Redo`.
3. **[DONE] Etap A3B:** `src/coolnet/ui/compliance_panel.py` + integracja `ComplianceModulePanel` (EN 378 / F-gaz UE 2024/573 / PED 2014/68/UE).
4. **[DONE] Etap A4 (A4.1-A4.4):** `ProjectUnderlaySI`, `ui/underlay_renderer.py` (PNG/JPG/PDF przez `Pillow` + `pypdfium2`, viewport crop <= 4096 px), kalibracja 2-punktowa (`CALIBRATE_UNDERLAY`), miarka wielopunktowa (`MEASURE_RULER`) z przepisywaniem `L` i `Undo/Redo`, odpornosc na brakujacy plik obrazu.
5. **[DONE] Odbior QA Zeszytu 09:** `tests/test_qa_zeszyt09_acceptance.py` + pelna bramka `766 passed`, `ruff=0`, `sync_map=0`.

## 4. Rejestr odlozonych zadan
1. **[DEFERRED] Etap A5 — Dystrybucja Standalone Windows `CoolNet.exe` (`v0.9.0-alpha`):** `PyInstaller` + test dymny (swiadomie wylaczone z Zeszytu 09).
2. **[PARKED — opcjonalne] Propozycje optymalizacji `ADR-perf-1..3`:** cache `(fluid, p, s)` i lepkosci zeotropow w `thermo.py`, wczesne odcinanie par `double_riser` w `pipe_sizing.py`/`network_sizing.py`, `canvas.move(...)` przy drag w `canvas_widget.py`.

## 5. Rejestr decyzji architektonicznych (ADR)
- **ADR-A1-01:** Zamkniecie Pre-Alfy (`v0.5.0-prealpha`), usuniecie `gui_sandbox.py` na rzecz `ui/quick_pipe_calc.py` i in-place update w inspektorze.
- **ADR-A2-01:** Dedykowane karty parametrow technologicznych dla 7 klas obiektow oraz `network_sizing.py` w czystym `core/` operujacy na `ZoneNetworkSolverInputSI` i zbiorze `locked_edge_ids`.
- **ADR-A2-02:** Schemat projektu v2 (`engineering` w `Zone`/`Node`/`Edge` z pelna migracja `v0/v1 -> v2`), rownolegla bramka `pytest-xdist` (`-n 4 --dist worksteal`) i odroczenie mikro-optymalizacji `ADR-perf-1..3`.
- **ADR-A2-03:** Wydzielenie `ui/engineering_cards.py` jako niezaleznego komponentu in-place oraz bezokienkowego mostka `auto_size_project_zone_si` w `project/runner.py`.
- **ADR-A4-01:** Obsluga podkladow PNG/JPG/PDF przez `Pillow` + `pypdfium2` z wycinaniem widocznego kadru (*viewport crop*).
- **ADR-A4-02:** Metadane podkladu przechowywane w `ProjectZoneSI.underlay: ProjectUnderlaySI | None = None` w `project/models.py` (z mapowaniem 1:1 do `ui/underlay_geometry.UnderlaySpec2D`), bez cyklu `project/ -> ui/`.

## 6. Dokladny nastepny krok
- Zeszyt 09 (`v0.8.0-alpha`) zamkniety. Wybor kolejnego kierunku:
  1. Otwarcie **Rozdzialu III (kolejny Zeszyt Tematyczny)** na podstawie `docs/plan_ramowy.md`.
  2. Realizacja odlozonego **Etapu A5 (`CoolNet.exe` / `v0.9.0-alpha`)**.