# Status projektu CoolNet-Py

## 1. Cel i architektura
- **Cel:** Inzynierska aplikacja desktopowa (Python 3.12+, `tkinter`/`ttk`, `CoolProp`, `networkx`) do projektowania, obliczen hydrauliczno-termicznych oraz kosztorysowania (BOM/OPEX) sieci rurociagow chlodniczych (ssawnych, tlocznych, cieczowych, dwufazowych oraz obiegow glikolowych).
- **Zasady kluczowe:**
  - **Headless-First:** cala fizyka, grafy, BOM/OPEX oraz logika warsztatowa w czystym Pythonie bez importow `tkinter`.
  - **Konwencja ASCII-PL:** brak polskich znakow diakrytycznych w interfejsie UI oraz czysty ASCII w komentarzach i komunikatach wyjatkow `.py`.
  - **Workbench Switcher (GUI v2):** 7 modulow (`Start`, `Siec`, `Szybki odcinek`, `Czynnik`, `Armatura`, `BOM/Wycena`, `OPEX`) z wspoldzielonym `ProjectSessionController` i pelnym `Undo/Redo`.

## 2. Srodowisko i narzedzia kontroli jakosci
- **Repozytorium:** `crocens88/coolnet-py` (galaz `main`, Trunk-Based Development).
- **Python / venv:** `.venv` (Python 3.14.7), `ruff`, `pytest`, `hypothesis`.
- **Pelna bramka jakosci:** `.\scripts\check.ps1` (`ruff check .` + `pytest` + `python .\tools\sync_map.py --check`).
- **Automatyczna mapa kodu:** `python .\tools\sync_map.py` (aktualizuje `docs/mapa_kodu.md` na podstawie AST).
- **Telemetria sesji LLM:** `.\scripts\llm_log.ps1` (zapisuje metryki LOC, szacowane tokeny, poprawki i czas myslenia do `docs/llm_metrics.csv` oraz `docs/llm_metrics.md`).

## 3. Postep kamieni milowych
- **[DONE] Etap M1:** Silnik fizyczny pojedynczego odcinka (`CoolProp`, mieszaniny zeotropowe, glikole, opory, diagnostyka powrotu oleju Wallisa).
- **[DONE] Etap M2:** Solvery drzewiastych sieci rurociagow, sciezka krytyczna, obciazenia czesciowe i ladunek czynnika.
- **[DONE] Etap M3:** Model projektu `.coolnet.json`, katalogi, szablony fabryczne, runner i CLI.
- **[DONE] Etap M4:** GUI v1 (`canvas_geometry.py`, `canvas_widget.py`, `graph_editing.py`, `unit_presenter.py`, `calc_coordinator.py`, `session_controller.py`, `main_window.py`).
- **[DONE] Etap M5 — GUI v2 ("Wersja modulowa" CAD + BOM/OPEX):**
  - **[DONE] Fale 1-3B:** koncepcja Zeszytu 08, presenter/sesja, `bom_opex.py`, `workbench_helpers.py`, `module_panels.py`, `schematic_canvas_v2.py` i `schematic_panels_v2.py` (w tym zamkniecie `[BUG-M5-01]`).
  - **[DONE] Fala 4 (Kroki 5.8a-5.8c):** trwaly zapis `symbol_kind` i `label_offset` w modelu oraz `.coolnet.json` (bez przeliczania fizyki), integracja `main_window.py` z Workbench Switcher (7 modulow), pasek jednostek w stopce, HiDPI, leniwy `coolnet.ui`, `coolnet gui`, testy akceptacyjne `test_m5_acceptance.py`, wyzerowanie ostrzezen Tcl/Tk GC (`539 passed, 0 warnings`) oraz skrocenie czasu suity do `50.32 s`.

## 4. Rejestr odlozonych optymalizacji i kolejnych etapow (poza M5)
1. **[PERF-M6-01 / Propozycja ADR] Aktualizacja in-place w `SchematicInspectorPanel`:** przy zmianie jednostek (`set_display_preferences`) inspektor odbudowuje ~27 widzetow `ttk` od zera mimo aktualizacji buforow in-place (`~81%` czasu `test_inspector_no_rounding_drift_and_no_recalc_on_unit_switches` = `10.45 s`). Do rozwazenia jako ADR przy kolejnym kroku UI (aktualizacja istniejacych `StringVar` i etykiet jednostek bez przebudowy drzewa widzetow gdy nie zmienia sie tryb/obiekt).
2. **[TODO] Etap M6 — Eksporty wektorowe/rastrowe, raporty HTML/PDF i CSV, kalibracja i dystrybucja:** eksport SVG/PNG, generator raportow i CSV (z GUI i CLI), walidacja krzyzowa i paczka wykonywalna.

## 5. Rejestr decyzji architektonicznych (ADR)
- **ADR-M5-01 (Workbench Switcher + ASCII-PL):** Zastapienie pojedynczego ekranu roboczego lewym przelacznikiem 7 modulow; usuniecie z gornego paska trybow `PAN`/`SPLIT_EDGE` oraz paska jednostek (jednostki trafiaja na dolny pasek statusu).
- **ADR-M5-02 (Podzial Fali 3B na 3 niezalezne moduly):** Rozbicie `schematic_editor_v2` na `schematic_canvas_v2.py` oraz `schematic_panels_v2.py` obok `module_panels.py`.
- **ADR-M5-03 (Telemetria LLM):** Automatyczne rejestrowanie rozmiaru wygenerowanego kodu (`LOC`), szacowanych tokenow i liczby rund poprawkowych przez `scripts/llm_log.ps1`.

## 6. Dokladny nastepny krok (wydanie `v0.5.0-m5` i start Etapu M6)
1. Zatwierdzic wydanie `v0.5.0-m5` (commit + opisany tag na `main` + `git push origin main --tags`).
2. W kolejnym czacie `/boss` (z zalaczonymi `docs/status.md`, `docs/mapa_kodu.md` oraz `docs/zeszyt_08_interfejs_plotno_i_raporty.md`) rozpoczac Etap M6 (eksport SVG/PNG, raporty HTML/PDF i CSV).
