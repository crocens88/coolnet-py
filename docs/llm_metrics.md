# Telemetria sesji LLM (CoolNet-Py)

<!-- Generowane automatycznie przez scripts/llm_log.ps1 -->

| Data | Zadanie | Rola | Model | Ustawienia | Poprawki | Linie_kodu | Tok_est | Myslenie_s | Status | Pliki | Uwagi |
|---|---|---|---|---|---:|---:|---:|---:|---|---|---|
| 2026-11-29 17:14 | 5.7b2_panels_v2 | Programista | Sredni | default | 0 | 1485 | 15542 | - | FAIL | src\coolnet\ui\schematic_panels_v2.py; tests\test_ui_schematic_panels_v2.py | 1. strzal: SchematicInspectorPanel + SchematicBottomTablesPanel |
| 2026-11-29 17:16 | 5.7b2_panels_v2 | Programista | Sredni | default | 1 | 1502 | 15800 | - | FAIL | src\coolnet\ui\schematic_panels_v2.py; tests\test_ui_schematic_panels_v2.py | Poprawka 1: E501 + ekstrakcja ZoneCalculationReportSI i rura Quick-Fix bez dlawienia solvera |
| 2026-11-29 17:17 | 5.7b2_panels_v2 | Programista | Sredni | default | 2 | 1504 | 15806 | - | OK | src\coolnet\ui\schematic_panels_v2.py; tests\test_ui_schematic_panels_v2.py | Poprawka 2: zawiniecie linii E501 w test_ui_schematic_panels_v2.py |
| 2026-11-29 17:18 | 5.7b1_canvas_v2 | Programista | Carbon | default | 0 | 1749 | 18818 | - | FAIL | src\coolnet\ui\schematic_canvas_v2.py; tests\test_ui_schematic_canvas_v2.py | 1. strzal |
| 2026-11-29 17:19 | 5.7b1_canvas_v2 | Programista | Carbon | default | 1 | 1852 | 19089 | - | FAIL | src\coolnet\ui\schematic_canvas_v2.py; tests\test_ui_schematic_canvas_v2.py | Latka 1: ruff + import canvas_geometry |
| 2026-11-29 17:20 | 5.7b1_canvas_v2 | Programista | Carbon | default | 2 | 1871 | 19332 | - | FAIL | src\coolnet\ui\schematic_canvas_v2.py; tests\test_ui_schematic_canvas_v2.py | Latka 2: siatka bez compute_grid_render_plan + ruff E501 |
| 2026-11-29 17:24 | 5.7b1_canvas_v2 | Programista | Carbon | default | 3 | 1923 | 19784 | - | FAIL | src\coolnet\ui\schematic_canvas_v2.py; tests\test_ui_schematic_canvas_v2.py | Latka 3: adaptery SessionSelectionState + polilinia Quick-Fix |
| 2026-11-29 17:26 | 5.7b1_canvas_v2 | Programista | Carbon | default | 4 | 1950 | 19997 | - | FAIL | src\coolnet\ui\schematic_canvas_v2.py; tests\test_ui_schematic_canvas_v2.py | Latka 4: rekurencyjne _extract_zone_report + dobor rury z alarmem |
| 2026-11-29 17:38 | 5.7b1_canvas_v2 | Programista | Carbon | patched | 5 | 1956 | 20095 | - | FAIL | src\coolnet\ui\schematic_canvas_v2.py; tests\test_ui_schematic_canvas_v2.py | fix wait_for_calculations in quick-fix test |
| 2026-11-29 18:00 | BUG-M5-01_schematic_canvas_v2_qa | Tester | Sredni | default | 1 | 392 | 4209 | - | OK | tests\test_ui_schematic_canvas_v2.py | Dobor kandydata Quick-Fix ze sprawdzeniem SOLVED, WARNING i suggest_quick_fix_pipe |
| 2026-11-29 18:14 | compact_sync_map | Tester | NEON | default | 1 | 1585 | 31810 | - | OK | tools\sync_map.py; tests\test_sync_map.py; docs\mapa_kodu.md | Kompaktowy format AST mapa_kodu.md: lines=2137->925 (-56.7%), chars=116217->93426 (-19.6%) |
| 2026-11-29 18:44 | FEAT-M5-04_krok_5_8a_qa | Tester | Sredni | default | 1 | 7873 | 77301 | - | OK | src/coolnet/project/models.py; src/coolnet/project/persistence.py; src/coolnet/ui/calc_coordinator.py; src/coolnet/ui/workbench_helpers.py; src/coolnet/ui/schematic_canvas_v2.py; tests/test_project_persistence.py; tests/test_ui_calc_coordinator.py; tests/test_ui_workbench_helpers.py; tests/test_ui_schematic_canvas_v2.py | Persisted symbol_kind and label_offset in v1 JSON, physics signature isolation, Canvas v2 Undo/Redo |
| 2026-11-29 18:53 | FEAT-M5-05_krok_5_8b | Tester | Sredni | default | 1 | 3206 | 30609 | - | FAIL | src\coolnet\ui\main_window.py; src\coolnet\ui\__init__.py; src\coolnet\cli\main.py; tests\test_ui_main_window.py; tests\test_cli.py; tests\test_m5_acceptance.py | Integracja GUI v2 w main_window, PEP 562 ui/__init__, CLI gui i testy akceptacyjne M5 |
| 2026-11-29 18:55 | FEAT-M5-05_krok_5_8b | Tester | Sredni | default | 2 | 1605 | 14196 | - | FAIL | src\coolnet\ui\main_window.py; src\coolnet\ui\__init__.py; tests\test_m5_acceptance.py | Poprawka static __all__ PEP 562, seed quick_pipe ze strefy i E501/dobor rury w test_m5_acceptance |
| 2026-11-29 18:58 | FEAT-M5-05_krok_5_8b | Tester | Sredni | default | 2 | 3249 | 30878 | - | FAIL | src\coolnet\ui\main_window.py; src\coolnet\ui\__init__.py; src\coolnet\cli\main.py; tests\test_ui_main_window.py; tests\test_cli.py; tests\test_m5_acceptance.py | Weryfikacja bramki koncowej M5 po poprawkach |
| 2026-11-29 19:02 | FEAT-M5-05_krok_5_8b | Tester | Sredni | default | 3 | 327 | 2822 | - | OK | tests\test_m5_acceptance.py | Dobor rozwiazywalnej rury wywolujacej Quick-Fix zamiast AcousticChokingError na 1/4 cala |
| 2026-11-29 19:28 | krok_5_8c_warn_perf | Tester | Sredni | default | 1 | 2241 | 22196 | - | FAIL | tests\conftest.py; tests\test_ui_main_window.py; tests\test_ui_canvas_widget.py; tests\test_ui_module_panels.py; tests\test_ui_schematic_canvas_v2.py; tests\test_ui_schematic_panels_v2.py | Shared session tk_root with main-thread GC cleanup, session.close() in canvas tests, optimized UI Hypothesis loops |
| 2026-11-29 19:40 | krok_5_8c_warn_perf | Tester | Sredni | default | 2 | 4474 | 61065 | - | OK | src\coolnet\ui\schematic_panels_v2.py; tests\conftest.py; tests\test_ui_main_window.py; tests\test_ui_canvas_widget.py; tests\test_ui_module_panels.py; tests\test_ui_schematic_canvas_v2.py; tests\test_ui_schematic_panels_v2.py; docs\mapa_kodu.md | Break StringVar trace cycles in SchematicInspectorPanel.destroy, remove redundant CoolProp init runs in UI tests, sync mapa_kodu.md |
| 2026-11-29 20:21 | A1.1_thermal_insulation | Programista | Sredni | default | 0 | 647 | 5871 | - | FAIL | src\coolnet\core\thermal_insulation.py; tests\test_thermal_insulation.py | 1. strzal |
| 2026-11-29 20:21 | A1.1_thermal_insulation | Programista | Sredni | default | 1 | 618 | 5480 | - | OK | src\coolnet\core\thermal_insulation.py; tests\test_thermal_insulation.py | fix E501 + limit LOC |
| 2026-11-29 20:22 | A1.2_compliance | Programista | Sredni | default | 0 | 794 | 7216 | - | OK | src\coolnet\core\compliance.py; tests\test_compliance.py | 1. strzal |
| 2026-11-29 20:23 | A1.3_underlay_geometry | Programista | Sredni | default | 0 | 521 | 5466 | - | FAIL | src\coolnet\ui\underlay_geometry.py; tests\test_underlay_geometry.py | 1. strzal |
| 2026-11-29 20:24 | A1.3_underlay_geometry | Programista | Sredni | default | 1 | 523 | 5491 | - | OK | src\coolnet\ui\underlay_geometry.py; tests\test_underlay_geometry.py | I001 + asercja proporcji wycinka |
| 2026-11-29 20:42 | A1_QA_clean_gui_sandbox_and_perf_inspector | Tester | Sredni | default | 1 | 5497 | 57712 | - | FAIL | src\coolnet\ui\quick_pipe_calc.py; src\coolnet\ui\main_window.py; src\coolnet\ui\module_panels.py; src\coolnet\ui\schematic_panels_v2.py; tests\test_quick_pipe_calc.py | CLEAN-A1-01 gui_sandbox removal + PERF-M6-01 inspector in-place refresh |
| 2026-11-29 20:53 | A1_QA_clean_gui_sandbox_and_perf_inspector | Tester | Sredni | default | 2 | 5528 | 58029 | - | OK | src\coolnet\ui\quick_pipe_calc.py; src\coolnet\ui\main_window.py; src\coolnet\ui\module_panels.py; src\coolnet\ui\schematic_panels_v2.py; tests\test_quick_pipe_calc.py | Fix E501/LOC in quick_pipe_calc + in-place unit-switch refresh |
| 2026-11-29 21:10 | element_params_a2_1 | Programista | Sredni | default | 0 | 1776 | 17458 | - | FAIL | src\coolnet\project\element_params.py; tests\test_element_params.py | 1. strzal |
| 2026-11-29 21:15 | element_params_a2_1 | Programista | Sredni | default | 1 | 1869 | 18149 | - | OK | src\coolnet\project\element_params.py; tests\test_element_params.py | Proba 1: fallback p_sat dla R448A, pumped recirculation i ruff |
| 2026-11-29 21:47 | A3.1_network_sizing | Programista | Carbon | default | 0 | 1693 | 14847 | - | FAIL | src\coolnet\core\network_sizing.py; tests\test_network_sizing.py | 1. strzal |
| 2026-11-29 21:49 | A3.1_network_sizing | Programista | Carbon | default | 1 | 1695 | 14856 | - | FAIL | src\coolnet\core\network_sizing.py; tests\test_network_sizing.py | Poprawka 1: ruff + parametry testow |
| 2026-11-29 21:52 | A3.1_network_sizing | Programista | Carbon | default | 2 | 1701 | 14880 | - | OK | src\coolnet\core\network_sizing.py; tests\test_network_sizing.py | Poprawka 2: korekta parametrow testow double_riser i undersized |

## Podsumowanie wedlug modelu

| Model | Sesje | Poprawki | Linie_kodu | Suma_tok_est | Srednio_tok | Sr_myslenie_s |
|---|---:|---:|---:|---:|---:|---:|
| Sredni | 20 | 22 | 45631 | 471296 | 23565 | - |
| Carbon | 9 | 18 | 16390 | 161698 | 17966 | - |
| NEON | 1 | 1 | 1585 | 31810 | 31810 | - |
