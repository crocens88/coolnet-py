# Status projektu CoolNet-Py

## 1. Cel, faza projektu i rygory architektoniczne
- **Aktualny rozdzial:** **Rozdzial II — Faza Alfa (`v0.6.0-alpha` -> `v0.9.0-alpha`)** po zamknieciu Fundamentu Pre-Alfa (`v0.5.0-prealpha`, Etapy M1-M5).
- **Cel Fazy Alfa:** Przeksztalcenie dzialajacego rdzenia w narzedzie inzynierskie z kartami parametrow technologicznych kazdego urzadzenia (P3), fizyka izolacji i punktem rosy (P4), automatycznym doborem srednic calej sieci (P2), ocena normowa EN 378 / F-gaz UE 2024/573 / PED (P5), skalowanym podkladem architektonicznym PNG/JPG z miarka (P14), szybkim inspektorem bez starego `gui_sandbox.py` (P11) oraz samodzielna paczka Windows `CoolNet.exe` (P13).
- **Zelazne zasady wykonawcze:**
  - **Limit rozmiaru pliku:** **<= 400 linii kodu** na kazdy nowy i rozbudowywany modul (cel 180-330 LOC).
  - **Headless-First + SI:** cala fizyka, izolacja, auto-sizing, normy i matematyka podkladu 2D w czystym Pythonie bez importow `tkinter`.
  - **Minimalizm w kodzie + Tryb Telegraf:** zero docstringow w nowych `.py`/testach, zero komentarzy w skryptach PowerShell, czysty ASCII w `.py` (wyjatki + 1-linijkowe `# FIX: ...` tylko przy nieoczywistych obejsciach), konwencja ASCII-PL w interfejsie UI.

## 2. Srodowisko i bramka jakosci
- **Repozytorium:** `crocens88/coolnet-py` (`main`, Trunk-Based Development).
- **Python / venv:** `.venv`, `ruff`, `pytest`, `hypothesis`.
- **Pelna bramka:** `.\scripts\check.ps1` (`ruff check .` + `pytest` + `python .\tools\sync_map.py --check`).
- **Mapa kodu AST:** `python .\tools\sync_map.py` -> `docs/mapa_kodu.md`.
- **Telemetria sesji LLM:** `.\scripts\llm_log.ps1`.
- **Higiena kontekstu do nowych czatow `/boss`:** zalaczaj `docs/status.md`, `docs/mapa_kodu.md` oraz `docs/zeszyt_09_alfa_inzynieria_i_podklad.md` (`docs/plan_ramowy.md` tylko przy zmianie etapu).

## 3. Postep kamieni milowych i plan fal (DAG) Fazy Alfa

### [DONE] Rozdzial I — Fundament Pre-Alfa (`v0.5.0-prealpha`)
- **[DONE] Etapy M1-M5:** silnik fizyki odcinka i dwufazy, solvery sieci drzewiastych, format `.coolnet.json` (v1) z `Undo/Redo`, GUI v2 (7 modulow Workbench Switcher, plotno CAD v2, BOM/OPEX); `539 passed, 0 warnings` (`50.32 s`).

### [IN PROGRESS] Rozdzial II — Faza Alfa (`docs/zeszyt_09_alfa_inzynieria_i_podklad.md`)
1. **[IN PROGRESS] Fala 1 (3 niezalezne moduly bezokienkowe — `/programista`, model `Sredni`):**
   - `[TODO] Krok A1.1 (P4):` `src/coolnet/core/thermal_insulation.py` + `tests/test_thermal_insulation.py` — fizyka izolacji cieplnej, zyski/straty $\dot{Q}_{\text{ot}}$, $T_{\text{pow}}$, punkt rosy Magnusa i dobor grubosci przeciwroszeniowej.
   - `[TODO] Krok A1.2 (P5):` `src/coolnet/core/compliance.py` + `tests/test_compliance.py` — normy EN 378-1 (A1/A2L/A2/A3, limity ladunku), F-gaz UE 2024/573 (t CO2e dla HFC + progi masowe kg dla HFO!) i kategoryzacja rurociagow PED 2014/68/UE (Wykresy 6, 7 i 9).
   - `[TODO] Krok A1.3 (P14-core):` `src/coolnet/ui/underlay_geometry.py` + `tests/test_underlay_geometry.py` — kalibracja 2-punktowa podkladu, transformacje swiat <-> piksel obrazu, bezpieczne wycinanie widocznego kadru (*viewport crop*) oraz miarka dlugosci $L\ [\text{m}]$.
2. **[TODO] Sesja A1-QA (P11 — `/tester`, model `Sredni`):**
   - Wydzielenie czystego bezokienkowego `src/coolnet/ui/quick_pipe_calc.py` (<= 280 LOC), przepiecie `module_panels.py` i `main_window.py`, **calkowite usuniecie `src/coolnet/gui_sandbox.py`** i starych testow sandboxa.
   - Wdrozenie aktualizacji in-place w `SchematicInspectorPanel` (`[PERF-M6-01]`) — zejscie z `10.45 s` ponizej `0.5 s` przy przelaczaniu jednostek.
   - Punkt kontrolny Git + push po zamknieciu Etapu A1.
3. **[TODO] Etap A2 — Karty parametrow technologicznych elementow i integracja izolacji (P3 + P4):**
   - `Fala 2 (`Carbon`/`Sredni`):` `src/coolnet/project/element_params.py` (karty parametrow dla Parownika, Sprezarki, Skraplacza/Gas Coolera, Trojnika/Redukcji, Zaworu, Rury z blokada srednicy i izolacja + translator $\dot{Q}_0, t_0, t_k, \eta_{is} \to \dot{m}, h, \dot{Q}_{\text{ot}}$) oraz `src/coolnet/ui/element_inspector_defs.py` (definicje pol UI <= 320 LOC).
   - `Sesja A2-QA (`/tester`, `Sredni`):` migracja schematu projektu `v1 -> v2` w `models.py` / `persistence.py` / `runner.py` / `bom_opex.py` + podpiecie kart parametrow w `SchematicInspectorPanel`.
4. **[TODO] Etap A3 — Automatyczny dobor srednic sieci i panel normowy (P2 + P5):**
   - `Fala 3 (`Carbon`/`Sredni`):` `src/coolnet/core/network_sizing.py` (auto-dobor calego drzewa z poszanowaniem klodki `lock_diameter`, budzetem $\Delta T_{\text{sat}}$ i *double riser*) + `src/coolnet/ui/compliance_panel.py` (widok norm EN 378 / F-gaz / PED <= 300 LOC).
   - `Sesja A3-QA (`/tester`, `Sredni`):` integracja przycisku `Auto-dobor sieci` (przez `Undo/Redo`) i zakladki/modulu `Normy PED/EN378` w `main_window.py`.
5. **[TODO] Etap A4 — Renderer podkladu PNG/JPG (`Pillow`) i miarka na plotnie (P14):**
   - `Fala 4 (`Sredni`):` dodanie `Pillow` do `pyproject.toml`, modul `src/coolnet/ui/underlay_renderer.py` (<= 260 LOC, bufor kadru + krycie + kalibracja + miarka) i integracja z `SchematicCanvasV2`.
6. **[TODO] Etap A5 — Dystrybucja Standalone Windows `CoolNet.exe` (P13):**
   - `Fala 5 (`Sredni`):` konfiguracja `PyInstaller` (`coolnet.spec` + `scripts/build_exe.ps1` z binariami `CoolProp` i `Pillow`), test dymny `.exe` oraz wydanie `v0.9.0-alpha`.

### [BACKLOG] Przyszle rozdzialy (zapisane w `docs/plan_ramowy.md`)
- **Rozdzial III — Faza Beta (`v1.0.0`):** eksporty SVG/PNG/CSV i raporty HTML/PDF (B1/P1), eksport CAD `.DXF` (B2/P7), menedzer katalogu uzytkownika w GUI (B3/P8), walidacja krzyzowa Benchmark Suite (B4/P12).
- **Rozdzial IV — Generacja `v2.0+`:** dobor zaworow rozpreznych TEV/EEV (V2.1/P6), sprzezenie wielostrefowe z wykresem $\log(p)\text{-}h$ (V2.2/P9), sezonowy OPEX klimatyczny (V2.3/P10).

## 4. Rejestr aktywnych zadan dla Testera (na najblizsza Sesje A1-QA)
1. **[CLEAN-A1-01] Calkowite usuniecie `src/coolnet/gui_sandbox.py`:** wydzielic czysta logike formularza szybkiego odcinka do `src/coolnet/ui/quick_pipe_calc.py` (<= 280 LOC), przepiac `module_panels.py` i `main_window.py`, usunac `gui_sandbox.py` oraz jego stare testy okienkowe.
2. **[PERF-M6-01] Aktualizacja in-place w `SchematicInspectorPanel`:** przy zmianie jednostek lub wartosci tego samego trybu/elementu aktualizowac istniejace `StringVar` i etykiety jednostek bez niszczenia i budowania od zera widzetow `ttk`.

## 5. Rejestr decyzji architektonicznych (ADR)
- **ADR-M5-01 .. ADR-M5-03:** Workbench Switcher (ASCII-PL), podzial edytora schematu v2, telemetria `scripts/llm_log.ps1`.
- **ADR-A1-01 (Koniec Pre-Alfy, limit <= 400 LOC i kasacja `gui_sandbox.py`):** Zamkniecie M1-M5 tagiem `v0.5.0-prealpha`; narzucenie limitu <= 400 linii na plik; usuniecie `gui_sandbox.py` i wdrozenie in-place update w inspektorze przed rozbudowa kart elementow.
- **ADR-A2-01 (Karty parametrow technologicznych i schemat v2):** Kazdy element na schemacie otrzymuje dedykowana karte parametrow inzynierskich (w tym moc $\dot{Q}_0$, $\eta_{is}$, izolacje i klodke srednicy `lock_diameter`) z migracja `v1 -> v2`.
- **ADR-A4-01 (`Pillow` + Viewport Crop dla podkladow PNG/JPG):** Obsluga podkladow rastrowych przez `Pillow` z wycinaniem widocznego kadru przed skalowaniem, chroniaca pamiec RAM przy wysokim powikszeniu.

## 6. Dokladny nastepny krok
1. Odebrac 3 raporty z **Fali 1** (`thermal_insulation.py`, `compliance.py`, `underlay_geometry.py`).
2. Wystawic `ZLECENIE DLA TESTERA` na **Sesje A1-QA** (kasacja `gui_sandbox.py` + naprawa `[PERF-M6-01]` + pelna bramka na Fali 1).