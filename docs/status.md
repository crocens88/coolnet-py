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
- **[IN PROGRESS] Etap M5 — GUI v2 ("Wersja modulowa" CAD + BOM/OPEX):**
  - **[DONE] Fala 1 & 2:** koncepcja Zeszytu 08 + fundamenty presentera i sesji.
  - **[DONE] Fala 3A (Krok 5.6):** `src/coolnet/ui/bom_opex.py` + `src/coolnet/ui/workbench_helpers.py` (zielone testy, zacommitowane).
  - **[IN PROGRESS — 1 OTWARTA LATKA] Fala 3B:**
    - **[DONE] Krok 5.7a:** `src/coolnet/ui/module_panels.py` + `tests/test_ui_module_panels.py` (`8 passed`, `ruff=0`).
    - **[DONE] Krok 5.7b-2:** `src/coolnet/ui/schematic_panels_v2.py` + `tests/test_ui_schematic_panels_v2.py` (`5 passed`, `ruff=0`).
    - **[DO ZALATANIA] Krok 5.7b-1:** `src/coolnet/ui/schematic_canvas_v2.py` (`ruff=0`) + `tests/test_ui_schematic_canvas_v2.py` (`5 passed, 1 failed` — szczegoly w Sekcji 4, pkt 1).
  - **[TODO] Fala 4 (Krok 5.8):** Integracja finalna GUI v2, trwaly zapis `symbol_kind` / `label_offset`, czyszczenie ostrzezen GC i testy akceptacyjne M5 (szczegoly w Sekcji 4, pkt 2-5).

## 4. CO TRZEBA JESZCZE ZALATAC (otwarte usterki i braki przed zamknieciem Etapu M5)

### A. Pilne do zalatania od razu (domkniecie Fali 3B)
1. **[BUG-M5-01] `tests/test_ui_schematic_canvas_v2.py::test_context_menus_and_quick_fix_with_undo` (linia ~310 — `FAILED`):**
   - **Objaw:** `AssertionError` na `assert edge_actions[0].startswith("Napraw: zmien na ")` — `build_context_menu_actions` zwraca `'Wstaw trojnik tutaj'` zamiast sugestii Quick-Fix.
   - **Przyczyna zrodlowa (potwierdzona diagnostyka):** petla `for cand in reversed(smaller_specs):` testuje rury od najmniejszej srednicy (`cu_imp_1_1_8`). Dla skrajnie malej rury solver wchodzi w `ZoneRunStatus.FAILED` (`diagnostics=None`, przez co `suggest_quick_fix_pipe` zwraca `None`), a petla w tescie przerywa juz na pierwszym `level >= VisualDiagnosticLevel.WARNING` zamiast szukac kandydata z aktywna sugestia `qfix_now is not None` (np. `cu_met_28x1_5`, dla ktorej `status=solved`, `lvl=CRITICAL_ALARM`, `qfix='Napraw: zmien na Cu 1 1/8" (28.58x1.27 mm)'`).
   - **Plan naprawy:** spatchowac petle doboru kandydata w `tests/test_ui_schematic_canvas_v2.py`, aby przerywala dopiero gdy jednoczesnie `level >= WARNING` oraz `suggest_quick_fix_pipe(...) is not None`, puscic `.\scripts\check.ps1` i zalogowac naprawe w `scripts/llm_log.ps1`.

### B. Odlozone do zalatania w Fali 4 (Krok 5.8 — `/tester`)
2. **[WARN-M5-02] 4 ostrzezenia Tcl/Tk GC w Pythonie 3.14 podczas `pytest`:**
   - **Objaw:** `PytestUnraisableExceptionWarning` (`RuntimeError: main thread is not in main loop` w `tkinter.Variable.__del__`) oraz `RuntimeWarning: the Tcl interpreter is leaked` w `tests/test_ui_canvas_widget.py`, `tests/test_ui_module_panels.py`, `tests/test_ui_session_controller.py`, `tests/test_ui_workbench_helpers.py`.
   - **Plan naprawy:** dodac jawne `session.close()` oraz `root.update_idletasks(); root.destroy(); gc.collect()` w watku glownym po zakonczeniu testow UI.
3. **[PERF-M5-03] Wzrost czasu pelnej suity testow (z ~38.9 s do ~54.6 s):**
   - **Plan naprawy:** uruchomic `pytest -q --durations=15 --durations-min=0.5`, zidentyfikowac najwolniejsze testy (szczegolnie powtarzane wywolania `CoolProp` / `ProjectSessionController`) i zoptymalizowac bez oslabiania asercji ani `max_examples`.
4. **[FEAT-M5-04] Trwaly zapis metadanych ukladu UI (`symbol_kind` i `label_offset`) w `.coolnet.json`:**
   - **Plan naprawy:** dodac opcjonalne pola `symbol_kind: str | None = None` na `ProjectNodeSI` oraz `label_offset: CanvasPoint2D | None = None` na `ProjectEdgeSI` (wraz z `project/schema.py` z zachowaniem wstecznej kompatybilnosci dla starszych plikow JSON) i podpiac je w `SchematicCanvasV2`.
5. **[FEAT-M5-05] Finalna integracja `main_window.py` + testy akceptacyjne M5:**
   - **Plan naprawy:** przepiac `src/coolnet/ui/main_window.py` na lewy `Workbench Switcher` (7 modulow: `Start`, `Siec`, `Szybki odcinek`, `Czynnik`, `Armatura`, `BOM/Wycena`, `OPEX`), dodac klikalny pasek jednostek w dolnym pasku statusu, obsluge Windows HiDPI, zaktualizowac `src/coolnet/ui/__init__.py` oraz CLI (`coolnet gui`), napisac `tests/test_m5_acceptance.py` i wydac tag `v0.5.0-m5`.

## 5. Rejestr decyzji architektonicznych (ADR)
- **ADR-M5-01 (Workbench Switcher + ASCII-PL):** Zastapienie pojedynczego ekranu roboczego lewym przelacznikiem 7 modulow; usuniecie z gornego paska trybow `PAN`/`SPLIT_EDGE` oraz paska jednostek (jednostki trafiaja na dolny pasek statusu).
- **ADR-M5-02 (Podzial Fali 3B na 3 niezalezne moduly):** Rozbicie `schematic_editor_v2` na `schematic_canvas_v2.py` oraz `schematic_panels_v2.py` obok `module_panels.py`.
- **ADR-M5-03 (Telemetria LLM):** Automatyczne rejestrowanie rozmiaru wygenerowanego kodu (`LOC`), szacowanych tokenow i liczby rund poprawkowych przez `scripts/llm_log.ps1`.

## 6. Dokladny nastepny krok (na start nowego czatu `/boss`)
1. Zalatac `[BUG-M5-01]` w `tests/test_ui_schematic_canvas_v2.py` (1 chirurgiczny `Patch-File`), puscic pelna bramke `.\scripts\check.ps1` i zrobic czysty commit Fali 3B (`feat(m5): complete wave 3B GUI v2 modules`).
2. Wystawic **`ZLECENIE DLA TESTERA`** (zalecany model: **`Sredni`** lub **`Carbon`**) na zalatanie punktow `[WARN-M5-02]`..`[FEAT-M5-05]` (Fala 4 / Krok 5.8), odebrac raport QA, otagowac `v0.5.0-m5` i wypchnac na GitHub (`git push origin main --tags`).
