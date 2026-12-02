# Status projektu CoolNet-Py

## 1. Cel, faza projektu i rygory architektoniczne
- **Aktualny etap:** **Reset porzadkowy — start Fazy 1 (`v0.9.0-clean`, Zeszyt 10)** po zatwierdzeniu nowego 4-fazowego `docs/plan_ramowy.md`.
- **Cel glowny (Fazy 1-3 -> `v1.0.0`):** Czyste, spojne narzedzie do obliczen termodynamicznych i kinetycznych rur oraz sieci z czynnikami chlodniczymi, woda i glikolami — z automatycznym doborem srednic, ustrukturyzowanym systemem alarmow, przeprojektowanym po burzy mozgow GUI 2D i podgladem wlasnosci czynnikow.
- **Zelazne zasady wykonawcze:**
  - **Miekka wskazowka rozmiaru pliku:** orientacyjnie ~200-400 linii kodu (bez sztucznego dzielenia spojnych modulow; twardy limit dotyczy wylacznie `ruff E501 <= 100`).
  - **Headless-First + SI:** cala fizyka, hydraulika, auto-dobor, diagnostyka i eksporty danych w czystym Pythonie bez importow `tkinter`; zakaz odwrotnej zaleznosci `project/ -> ui/`.
  - **Dyscyplina zakresu faz:** zakaz wciagania funkcji z Fazy 4 (izolacja, normy, BOM/OPEX, podklady CAD) podczas realizacji Faz 1-3.
  - **Minimalizm w kodzie + Tryb Telegraf:** zero docstringow w nowych `.py`/testach, zero komentarzy w skryptach PowerShell, czysty ASCII w `.py`, konwencja ASCII-PL w UI, odczyt wycinkowy duzych plikow (>300 linii).

## 2. Srodowisko i bramka jakosci
- **Repozytorium:** `crocens88/coolnet-py` (`main`, Trunk-Based Development).
- **Pelna bramka:** `.\scripts\check.ps1` (`ruff check .` + `pytest -q -n 4 --dist worksteal` + `python .\tools\sync_map.py --check`).
- **Mapa kodu AST:** `python .\tools\sync_map.py` -> `docs/mapa_kodu.md`.
- **Higiena kontekstu do nowych czatow `/boss`:** zalaczaj `docs/status.md`, `docs/mapa_kodu.md` oraz `docs/plan_ramowy.md` (lub aktywny `docs/zeszyt_XX_*.md`).

## 3. Postep kamieni milowych i plan 4 Faz

### [ARCHIVED / DONE] Epoka prototypowa (`v0.1` -> `v0.8.0-alpha`, `766 passed`)
- **[DONE] Zeszyty 01-09:** pelny silnik fizyczny (jednostki SI, termodynamika, zeotropy, glikole, katalogi, hydraulika 1-fazowa i 2-fazowa, kryteria chlodnicze, solver sieci drzewiastych, auto-dobor) oraz prototypowe rozszerzenia (izolacja, EN 378/F-gaz/PED, BOM/OPEX, podklad PDF/PNG).
- **[ARCHIVE TAG]** Stan przed cieciem zamrozony w Git jako `v0.8.0-alpha` (baza referencyjna dla przyszlej Fazy 4).

### [TODO] Nowy cykl rozwojowy (4 Fazy wg `docs/plan_ramowy.md`)
1. **[NEXT] Faza 1 — Ciecie balastu i czysta baza (`v0.9.0-clean`, Zeszyt 10):** odciecie modulow spoza rdzenia termodynamiczno-kinetycznego (izolacja, normy, BOM/OPEX, podklady), odchudzenie modelu projektu z bezpieczna migracja starszych plikow, usuniecie dubli w `ui/` (np. zdublowanego plotna).
2. **[TODO] Faza 2 — Maksymalny, spojny rdzen termodynamiczno-kinetyczny (`v0.10.0-core`, Zeszyt 11):** powiazanie stref w ramach jednego obiegu, wzmocniony auto-dobor z uzasadnieniem odrzucen, dobor armatury koncowej ($K_v$, dyspozycyjne $\Delta p$), ustrukturyzowany model diagnostyki/alarmow oraz pakiet walidacji krzyzowej.
3. **[TODO] Faza 3 — Burza mozgow UX i czysty interfejs graficzny (`v1.0.0`, Zeszyt 12):** obowiazkowa sesja projektowa UX przed kodowaniem; dopracowane plotno 2D, podglad czynnikow, przeprojektowany dolny panel alarmow, zapis/odczyt/eksporty.
4. **[TODO] Faza 4 — Modulowe dokladanie rozszerzen (`v1.1+`, Zeszyty 13+):** pojedyncze wpinanie funkcji na czysty rdzen (priorytet 1: izolacja cieplna i punkt rosy; dalej: normy EN 378/F-gaz/PED, podklad CAD + DXF, BOM/OPEX, wykres log(p)-h i `.exe`).

## 4. Rejestr funkcji odcietych / odlozonych na Faze 4
1. **[PHASE 4.1 — priorytet pierwszy]** Izolacja cieplna i punkt rosy (kod referencyjny na tagu `v0.8.0-alpha`).
2. **[PHASE 4.2]** Zgodnosc normowa EN 378 / F-gaz UE 2024/573 / PED (kod referencyjny na tagu `v0.8.0-alpha`).
3. **[PHASE 4.3]** Podklad architektoniczny PNG/JPG/PDF, miarka oraz eksport `.DXF`.
4. **[PHASE 4.4]** Zestawienia BOM, cenniki i analiza OPEX/SPBT.
5. **[PHASE 4.5]** Wykres log(p)-h, modelowanie sprezarek oraz dystrybucja standalone `CoolNet.exe`.
6. **[PARKED — opcjonalne]** Propozycje mikro-optymalizacji `ADR-perf-1..3` (cache termodynamiki, odcinanie par `double_riser`, `canvas.move`).

## 5. Rejestr decyzji architektonicznych (ADR)
- **ADR-A1..A4 (historyczne `v0.5`-`v0.8.0-alpha`):** ustanowienie architektury Headless-First + SI, schematu projektu z migracjami, rownoleglej bramki `pytest-xdist` oraz modulu auto-doboru sieci w czystym `core/`.
- **ADR-RESET-01:** Swiadomy reset porzadkowy po `v0.8.0-alpha` na rzecz 4-fazowego planu. Zamiast pisania od zera lub latania rozproszonego GUI stosujemy ciecie warstwowe w obecnym repozytorium: zachowujemy sprawdzony rdzen termodynamiczno-kinetyczny (`core/` + `catalog/`), odchudzamy `project/`, a docelowe `ui/` projektujemy od nowa w Fazie 3 po wspolnej burzy mozgow. Odciete moduly pozostaja bezpieczne w historii Git pod tagiem `v0.8.0-alpha`.

## 6. Dokladny nastepny krok
- Otwarcie **Fazy 1 (`v0.9.0-clean`, Zeszyt 10)**: przygotowanie specyfikacji ciecia balastu (dokladna lista plikow, zaleznosci i pol modelu projektu do usuniecia vs zachowania oraz zasady migracji starych plikow projektu) i rozpisanie pierwszej sesji porzadkowej.
