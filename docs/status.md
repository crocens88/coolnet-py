# Status projektu CoolNet-Py

> **Skille LLM (2026-12-03):** Aktualne definicje rol (`boss`, `programista`, `tester` - standard `Get-MergedSlices` + `Stage-Patch`) ma konto **biuro**.

## 1. Cel, faza projektu i rygory architektoniczne
- **Aktualny etap:** **Faza 3 ? Czysty interfejs 2D, podglad czynnikow i eksporty (`v1.0.0`) ? start: burza mozgow UX i opracowanie `docs/zeszyt_12_*.md`**.
- **Cel glowny (Fazy 1-3 -> `v1.0.0`):** Czyste, spojne narzedzie do obliczen termodynamicznych i kinetycznych rur oraz sieci z podkrytycznymi czynnikami chlodniczymi HFC/HFO/HC, woda i glikolami ? ze sprzezonym obiegiem trzystrefowym, automatycznym doborem srednic, rownowazeniem Kv, przeprojektowanym po burzy mozgow GUI 2D i podgladem wlasnosci czynnikow.
- **Zelazne zasady wykonawcze:**
  - **Miekka wskazowka rozmiaru pliku:** orientacyjnie ~200-400 linii kodu (bez sztucznego dzielenia spojnych modulow; twardy limit dotyczy wylacznie `ruff E501 <= 100`).
  - **Headless-First + SI:** cala fizyka, hydraulika, auto-dobor, diagnostyka i eksporty danych w czystym Pythonie bez importow `tkinter`; zakaz odwrotnej zaleznosci `project/ -> ui/`.
  - **Dyscyplina zakresu faz:** zakaz wciagania funkcji z Fazy 4 (izolacja, normy, BOM/OPEX, DXF, pelne krzywe TEV, doradca alarmowy, CO2/NH3) podczas realizacji Faz 2-3.
  - **Minimalizm w kodzie + Tryb Telegraf:** zero docstringow w nowych `.py`/testach, zero komentarzy `#` w skryptach PowerShell, czysty ASCII w `.py`, konwencja ASCII-PL w UI, wycinki AST + transakcyjny `Stage-Patch`/`Commit-Patches`.

## 2. Srodowisko i bramka jakosci
- **Repozytorium:** `crocens88/coolnet-py` (`main`, Trunk-Based Development).
- **Pelna bramka:** `.\scripts\check.ps1` (`ruff check .` + `pytest -q -n 4 --dist worksteal` + `python .\tools\sync_map.py --check`).
- **Mapa kodu AST:** `python .\tools\sync_map.py` -> `docs/mapa_kodu.md`.
- **Higiena kontekstu do nowych czatow `/boss`:** zalaczaj `docs/status.md`, `docs/mapa_kodu.md` oraz aktywny `docs/zeszyt_XX_*.md` (`docs/plan_ramowy.md` wylacznie przy zmianie fazy).

## 3. Postep kamieni milowych

### [ARCHIVED / DONE] Epoka prototypowa (`v0.8.0-alpha`, `766 passed`) + Faza 1 (`v0.9.0-clean`, `734 passed`)
- **[DONE] Faza 1 ? Ciecie balastu i czysta baza (`v0.9.0-clean`, `docs/zeszyt_10_ciecie_balastu.md`):** odciecie izolacji, norm i BOM/OPEX, zachowanie podkladu PDF/PNG z kalibracja i miarka oraz recznego `ambient_heat_w`, cicha migracja `v0..v2 -> v3`, redukcja UI do 3 zakladek (`network`, `quick_pipe`, `fluid`).

### [DONE] Faza 2 ? Spojny rdzen termodynamiczno-kinetyczny (`v0.10.0-core`, `810 passed`, `docs/zeszyt_11_rdzen_v10.md`)
- **[DONE] Sesja 1:** `core/valve_sizing.py` (rownowazenie Kv, autorytet zaworu, punkt graniczny EXP), karty porownawcze sasiadow `-1/+1 DN` w `pipe_sizing.py` i `network_sizing.py`, oczyszczenie list popularnych czynnikow i formularzy z `R744`/`R717` oraz trybu transkrytycznego.
- **[DONE] Sesja 2:** model sprzezonego obiegu `CoupledCircuitSI`, blokada `R744`/`R717`/nadkrytyku, schemat projektu `v4` z cicha migracja `0..3 -> 4`, spiety szablon 3-strefowy `R448A`, bezokienkowy `project/circuit_runner.py` z kaskadowym auto-doborem obiegu oraz integracja z `runner.py` i `calc_coordinator.py`.
- **[DONE] Sesja 3:** zamrozony pakiet walidacji krzyzowej (`tests/test_phase2_cross_validation.py`), niezalezny odbior QA w trybie slepego startu (`tests/test_qa_phase2_core.py`), poprawka `-PathType Leaf` w `scripts/llm_log.ps1` oraz wydanie tagu `v0.10.0-core` (`810 passed`).

### [NEXT] Kolejne fazy (`docs/plan_ramowy.md`)
- **Faza 3 (`v1.0.0`, Zeszyt 12):** Burza mozgow UX przed kodowaniem + czysty interfejs 2D, podglad czynnikow, tabela alarmow i eksporty.
- **Faza 4 (`v1.1+`, Zeszyty 13+):** Modulowe rozszerzenia (4.1 izolacja i punkt rosy; 4.2 normy; 4.3 CAD + DXF; 4.4 BOM/OPEX; 4.5 doradca alarmowy, pelne TEV, CO2/NH3, log(p)-h, `.exe`).

## 4. Rejestr funkcji odlozonych na Faze 4
1. **[PHASE 4.1 ? priorytet pierwszy]** Izolacja cieplna i punkt rosy (kod referencyjny na tagu `v0.8.0-alpha`).
2. **[PHASE 4.2]** Zgodnosc normowa EN 378 / F-gaz UE 2024/573 / PED (kod referencyjny na tagu `v0.8.0-alpha`).
3. **[PHASE 4.3]** Integracja CAD podkladu oraz wielowarstwowy eksport `.DXF`.
4. **[PHASE 4.4]** Zestawienia BOM, cenniki i analiza OPEX/SPBT.
5. **[PHASE 4.5]** Rozbudowany doradca diagnostyczny/naprawczy, pelna charakterystyka zaworow rozpreznych, obiegi CO2 (`R744`) i amoniakalne (`R717`), wykres log(p)-h, sprezarki oraz `CoolNet.exe`.
6. **[PARKED ? opcjonalne]** Propozycje mikro-optymalizacji `ADR-perf-1..3`.

## 5. Rejestr decyzji architektonicznych (ADR)
- **ADR-A1..A4 (`v0.5`-`v0.8.0-alpha`):** architektura Headless-First + SI, schemat projektu z migracjami, rownolegla bramka `pytest-xdist` oraz auto-dobor sieci w czystym `core/`.
- **ADR-RESET-01 & ADR-RESET-02 (`v0.9.0-clean`):** reset porzadkowy do 4 faz, zachowanie podkladu PDF/PNG z kalibracja i miarka oraz recznego `ambient_heat_w`, cicha migracja `v0..v2 -> v3`, powloka UI z 3 modulami.
- **ADR-PROC-01:** Wycinki AST (`lineno..end_lineno`) + gotowe paczki `1x Ctrl+V` + transakcyjny `Stage-Patch`/`Commit-Patches` z `ruff I001 --fix`.
- **ADR-CORE-01 (`v0.10.0-core` / Zeszyt 11):** (1) Sprzezenie stref `ciecz + ssanie + tloczenie` ponad drzewiastymi strefami ze zredukowanym strumieniem ssania wg `simultaneity_factor`; (2) `R744` (CO2), `R717` (amoniak) i tryb transkrytyczny wylaczone z aktywnego projektowania/szablonow/presetow (pasywnie zachowane w `thermo`) i przeniesione do Fazy 4.5+; (3) pelne rownowazenie Kv/autorytetu dla wody i glikoli oraz czysty punkt graniczny EXP na koncach cieczy DX; (4) rozbudowany doradca alarmowy przeniesiony do Fazy 4 (zachowany lekki `ValidationIssue`); (5) zapis powiazan w schemacie projektu `v4` z cicha migracja `0..3 -> 4`.

## 6. Dokladny nastepny krok
- **Biezacy krok:** **Start Fazy 3 (`/boss`)** ? otworz nowy czat z zalacznikami `docs/status.md`, `docs/mapa_kodu.md` oraz `docs/plan_ramowy.md`, przeprowadz burze mozgow UX interfejsu `v1.0.0` przed kodowaniem i opracuj `docs/zeszyt_12_*.md`.
