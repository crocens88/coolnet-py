# Status projektu: CoolNet

## 1. Cel projektu
Aplikacja inżynierska w Pythonie 3.12+ do obliczeń hydraulicznych, termodynamicznych, ekonomicznych (BOM/CAPEX/OPEX) oraz interaktywnego projektowania i diagnostyki instalacji chłodniczych oraz obiegów wtórnych w ścisłym układzie SI.

## 2. Środowisko i narzędzia jakości
- **OS / powłoka:** Windows / PowerShell + VS Code (obsługa HiDPI `SetProcessDpiAwareness`)
- **Python:** 3.12+ (`.venv`)
- **Toolkit GUI:** wbudowany `tkinter` + `ttk` (styl wysoki kontrast, `Segoe UI` + `Consolas`, 100% ASCII-PL, modularny `Workbench Switcher`)
- **Zdalne repozytorium GitHub:** `origin` -> `https://github.com/crocens88/coolnet-py.git` (model Trunk-Based `main`, tagi `v0.X.0-mX`)
- **Bramka jakości:** `.\scripts\check.ps1` (`ruff check .`, `pytest`, `python .\tools\sync_map.py --check`)
- **Testy własnościowe:** `pytest` + `hypothesis`

## 3. Postęp kamieni milowych
- [x] **Etap M1 (Fundament SI, katalogi, termodynamika, ciecze wtórne)** — ukończony (`v0.1.0-m1`).
- [x] **Etap M2 (Hydraulika jednofazowa, przepływ dwufazowy, diagnostyka strefowa)** — ukończony (`v0.2.0-m2`).
- [x] **Etap M3 / Zeszyt 06 (Topologia, bilans, solver i diagnostyka sieci strefy)** — ukończony (`342 passed`, `v0.3.0-m3`).
- [x] **Etap M4 / Zeszyt 07 (Model projektu wielostrefowego, trwałość `.coolnet.json`, autozapis, szablony, Undo/Redo i CLI sieci)** — ukończony (`414 passed`, `v0.4.0-m4`).
- [ ] **Etap M5 / Zeszyt 08 — GUI v2 (Wersja Modułowa: Workbench Switcher, Edytor Schematu v2 i 6 zintegrowanych modułów):**
  - **Fala 1 i Fala 2 (fundament bezokienkowy UI) — UKOŃCZONE (`473 passed`, commit `0769b73`):**
    - [x] `canvas_geometry.py`, `unit_presenter.py`, `calc_coordinator.py`, `graph_editing.py`, `session_controller.py`
  - **Prototyp GUI v1 — UKOŃCZONY i zdiagnozowany (`495 passed`):**
    - [x] `canvas_widget.py`, `main_window.py` (baza pod przebudowę do GUI v2)
  - **Fala 3A (równoległa — bezokienkowe silniki modułów GUI v2, Quick-Fix, BOM/OPEX i geometrii skośnej):**
    - [ ] Krok 5.6a (`Programista`, `Średni`): `src/coolnet/ui/bom_opex.py` + `tests/test_ui_bom_opex.py` (cennik `data/price_catalog.json` + CSV, GWP/`t CO2e`, otuliny, BOM/CAPEX i porównanie `OPEX / SPBT`)
    - [ ] Krok 5.6b (`Programista`, `Średni`): `src/coolnet/ui/workbench_helpers.py` + `tests/test_ui_workbench_helpers.py` (słownik `ASCII-PL`, kąty `Shift=45°`, bezkolizyjne etykiety 2-liniowe, `dp_calkowite`, `PoC Quick-Fix`, akcje PPM/palety, kalkulatory `Czynnik CoolProp` i `Armatura Kv/zeta/Leq`)
  - **Fala 3B (równoległa — widoki modułów i edytor schematu v2 `tkinter` + `ttk`):**
    - [ ] Krok 5.7a (`Programista`, `Średni`): `src/coolnet/ui/module_panels.py` + `tests/test_ui_module_panels.py` (panele `Start`, `Szybki odcinek`, `Czynnik`, `Armatura`, `BOM i Wycena`, `OPEX`)
    - [ ] Krok 5.7b (`Programista`, `Carbon`): `src/coolnet/ui/schematic_editor_v2.py` + `tests/test_ui_schematic_editor_v2.py` (płótno CAD v2, paleta, menu PPM, wektorowe symbole chłodnicze, Inspektor strefy/elementu z Quick-Fix, tabele sortowalne ze statusami `OK/OSTRZ/ALARM`)
  - **Fala 4 (integracja powłoki Workbench, trwałość offsetów/symboli, CLI i odbiór QA):**
    - [ ] Krok 5.8 (`Tester`, `Średni`): rozszerzenie `.coolnet.json` o `label_offset` i `symbol_kind`, przepięcie `main_window.py` na `Workbench Switcher` + HiDPI + jednostki na pasku statusu, `src/coolnet/ui/__init__.py`, CLI GUI i `tests/test_m5_acceptance.py`
- [ ] **Etap M6 (Eksporty SVG/CSV/HTML-do-druku, walidacja krzyżowa i paczka `.exe`)** — po odbiorze Etapu M5.

## 4. Rejestr decyzji architektonicznych (ADR)
- **ADR-001 .. ADR-005:** Układ SI w rdzeniu, cache HEOS i leniwe ładowanie `CoolProp`, 4-warstwowy solver sieci, schemat projektu `v1` z `Undo/Redo` i autozapisem.
- **ADR-006 (Headless-First warstwy `coolnet.ui`):** Cała matematyka płótna, konwersja jednostek bez dryfu zaokrągleń, koordynator obliczeń w tle oraz silniki kalkulatorów/BOM/OPEX są odcięte od `tkinter`.
- **ADR-007 (Wiążąca Specyfikacja UX/UI — Wersja Modułowa GUI v2):**
  1. **Must-Have (wdrażane teraz):** `tkinter`+`ttk` z HiDPI i fontami `Segoe UI`/`Consolas`; SDI (1 otwarty projekt wielostrefowy); 100% konwencja `ASCII-PL` w UI; lewy pionowy `Workbench Switcher` (7 modułów: `Start`, `Siec`, `Szybki odcinek`, `Czynnik`, `Armatura`, `BOM i Wycena`, `OPEX`) zamiast górnego `Notebook`; nawigacja CAD (`MMB`/`Spacja+LPM` = PAN, kółko = ZOOM, `F`/2xMMB = Dopasuj, `Esc` = Zaznacz, brak przycisków `PAN`/`SPLIT_EDGE` na pasku); rury skośne z `Shift = 0°/45°/90°`; zwijana lewa paleta elementów + menu PPM; wektorowe symbole chłodnicze i przełącznik kolorów `Alarm/Strefa`; 2-liniowe bezkolizyjne etykiety rur z przesuwalnym offsetem `(dx, dy)` i `dp_calkowite`; `PoC Quick-Fix` sąsiedniej średnicy przez Undo/Redo; Inspektor bez pustego stanu (parametry aktywnej strefy); konfiguracja jednostek na klikalnym pasku statusu; tabele read-only ze sortowaniem i statusami `OK/OSTRZ/ALARM`; edytowalny cennik `data/price_catalog.json`.
  2. **Nice-to-Have (kolejne iteracje):** migracja powłoki na `PySide6/Qt`, wykres `log(p)-h` i prosty cykl COP, edycja inline w tabelach, wyszukiwarka pod `A`, raport zbiorczy PDF/XLSX.
  3. **Świadome odrzucenia:** pełny sprzężony symulator stanów nieustalonych całego obiegu, MDI (wiele plików naraz), rozbudowany onboarding/webowe marginesy, przyciski `PAN`/`SPLIT_EDGE` i górny pasek jednostek.

## 5. Rejestr odłożonych usterek dla Testera
- Rozszerzyć `ProjectEdgeSI` o `label_offset` i `ProjectNodeSI` o `symbol_kind` w Fali 4 podczas integracji powłoki GUI v2.

## 6. Następny krok
1. Zrealizować równolegle **Falę 3A** (`bom_opex.py` oraz `workbench_helpers.py` w dwóch czatach `/programista` na modelu `Średni`), a po zielonej bramce wystawić **Falę 3B** (`module_panels.py` + `schematic_editor_v2.py`).