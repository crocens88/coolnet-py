# RAMOWY PLAN ARCHITEKTURY I BUDOWY APLIKACJI: COOLNET-PY

## 1. Wizja i granice odpowiedzialności systemu
Aplikacja inżynierska służąca do obliczeń hydraulicznych i termodynamicznych rurociągów chłodniczych oraz interaktywnego projektowania schematów sieci rurociągowych.
* **Cel główny:** precyzyjne wyznaczanie spadków ciśnienia ($\Delta p$), równoważnych spadków temperatury nasycenia ($\Delta T_{\text{sat}}$), prędkości przepływu ($v$), warunków powrotu oleju oraz ryzyka wtórnego odparowania cieczy (*flash gas*) w pojedynczych rurach i rozgałęzionych sieciach.
* **Kluczowe rozgraniczenie modelowe:** system w wersji bazowej analizuje **niezależne strefy ciśnienia** (strefa ssawna, strefa tłoczna, strefa cieczowa, spływ skroplin) przy zadanych przez inżyniera parametrach brzegowych pracy układu. Pełne sprzężenie zwrotne całego zamkniętego obiegu chłodniczego z charakterystykami sprężarek stanowi osobny kierunek przyszłej rozbudowy i nie komplikuje rdzenia sieciowego.

---

## 2. Fundamenty nienaruszalne (Żelazne Zasady)
1. **Wewnętrzny standard SI:** wszystkie wielkości wewnątrz silnika obliczeniowego wyrażone są w podstawowych jednostkach SI: ciśnienie absolutne ($\text{Pa}$), temperatura ($\text{K}$), różnica temperatur ($\text{K}$), długość ($\text{m}$), pole ($\text{m}^2$), objętość ($\text{m}^3$), strumień masy ($\text{kg/s}$), gęstość ($\text{kg/m}^3$), lepkość dynamiczna ($\text{Pa}\cdot\text{s}$), entalpia właściwa ($\text{J/kg}$), moc cieplna ($\text{W}$). Jednostki warsztatowe i katalogowe istnieją wyłącznie w warstwie prezentacji i wprowadzania danych.
2. **Czysty podział warstw:**
   * *Warstwa fizyki i sieci* — czysta matematyka, termodynamika, hydraulika i topologia; nie wie nic o oknach, myszce, plikach ani bazach danych.
   * *Warstwa katalogów i trwałości* — słowniki fabryczne, elementy własne użytkownika, zapis/odczyt projektów oraz generowanie raportów.
   * *Warstwa interfejsu (konsolowego lub graficznego)* — przyjmowanie poleceń użytkownika, konwersja jednostek wyświetlania, rysowanie schematu i prezentacja alarmów.
3. **Samowystarczalność pliku projektu:** każdy zapisany projekt instalacji przechowuje pełną kopię parametrów fizycznych użytych w nim rur, materiałów i armatury. Otwarcie projektu na innym komputerze lub po aktualizacji bazy katalogowej zawsze daje identyczne wyniki obliczeń.
4. **Dwuwarstwowość katalogów:** dane fabryczne (normy rur, standardowe kształtki) są oddzielone od elementów dopisanych przez użytkownika, dzięki czemu aktualizacje programu nigdy nie kasują własnych bibliotek inżyniera.

---

## 3. Kamienie milowe (Poprawiona kolejność przyczynowo-skutkowa)

### Etap M1: Fundament, Właściwości Czynnika i Pojedynczy Odcinek (Tryb Tekstowy)
Zbudowanie kompletnego, weryfikowalnego rdzenia dla pojedynczego odcinka rurociągu działającego z wiersza poleceń:
* Przygotowanie izolowanego środowiska uruchomieniowego, kontroli wersji i automatycznych testów.
* Dwukierunkowy system konwersji jednostek miar (w tym rozróżnienie ciśnienia absolutnego i nadciśnienia względem ciśnienia atmosferycznego oraz rozróżnienie temperatury punktowej od przyrostu $\Delta T$) i walidacja fizyczna danych wejściowych.
* Moduł właściwości termodynamicznych czynników chłodniczych (gęstość, lepkość, entalpia, krzywe wrzenia i rosy, zabezpieczenie stanów bliskich nasyceniu oraz stanów nadkrytycznych, obsługa trybu tablicowego offline).
* System katalogowy rur, materiałów i armatury (rozdział bazy fabrycznej od własnej, obsługa oporów stałych, zależnych od średnicy oraz współczynników przepływu $K_v$).
* Silnik hydrauliczny przepływu jednofazowego: kinematyka, liczba Reynoldsa ($\text{Re}$), ciągłe wyznaczanie współczynnika tarcia liniowego ($\lambda$), straty liniowe (z opcją dyskretyzacji długich rurociągów gazowych przy znacznej zmianie gęstości), opory miejscowe oraz składowa hydrostatyczna ($\Delta p_{\text{stat}}$).
* Prosty interfejs tekstowy (CLI) pozwalający policzyć pojedynczy odcinek i zweryfikować wyniki z zewnętrznymi kalkulatorami chłodniczymi.

### Etap M2: Specyfika Chłodnicza, Diagnostyka Inżynierska i Dwufaza
Wzbogacenie silnika odcinka o pełną wiedzę branżową chłodnictwa:
* Wyznaczanie strumienia masy czynnika z bilansu mocy chłodniczej parownika i parametrów obiegu.
* Dokładne przeliczanie spadków ciśnienia na równoważną stratę temperatury nasycenia ($\Delta T_{\text{sat}}$) z uwzględnieniem poślizgu temperaturowego mieszanin zeotropowych (*glide*).
* Analiza zapasu dochłodzenia cieczy i detekcja zjawiska wtórnego odparowania (*flash gas*) przed elementem rozprężnym.
* Kryteria minimalnej prędkości porywania oleju (osobno dla odcinków poziomych i pionów wznoszących, z kontrolą pracy przy obciążeniu częściowym) oraz limity maksymalnej prędkości ze względu na hałas, erozję i uderzenia hydrauliczne.
* Automatyczny dobór optymalnej średnicy rury z wybranego typoszeregu i klasy ciśnieniowej.
* Izolowany moduł obliczeń spadku ciśnienia i słupa hydrostatycznego dla przepływu dwufazowego (odcinki za zaworem rozprężnym, spływ skroplin, układy pompowe).

### Etap M3: Sieci Rozgałęzione, Solver Strefowy i Plik Projektu
Przejście od pojedynczej rury do pełnej instalacji wielogałęziowej (wciąż testowane bez okienek):
* Reprezentacja instalacji w danej strefie ciśnienia jako grafu skierowanego (węzły źródłowe, odbiorniki, trójniki łączące i rozdzielające, zmiany średnic).
* Walidacja topologiczna połączeń (wykrywanie elementów wiszących, rozspójnień, błędnych kierunków przepływu i niezamierzonych pętli).
* Bilansowanie strumieni masy oraz entalpii mieszania w węzłach rozgałęźnych.
* Algorytm propagacji ciśnień w układach drzewiastych z iteracyjnym sprzężeniem gęstości czynnika z ciśnieniem oraz wyznaczaniem ścieżki krytycznej (najbardziej niekorzystnego odbiornika).
* Samowystarczalny format zapisu i odczytu projektu z wersjonowaniem schematu danych, obsługą szablonów oraz mechanizmem cofania i ponawiania zmian.
* Zestaw plików referencyjnych sieci i pełny raport tabelaryczny w konsoli (bramka jakościowa przed budową grafiki).

### Etap M4: Aplikacja Okienkowa i Interaktywne Płótno Schematu
Nałożenie wygodnego środowiska pracy na przetestowany silnik obliczeniowy:
* Główne okno robocze z dokowanymi panelami narzędzi, inspektorem właściwości, tabelą zbiorczą i szybkim kalkulatorem pojedynczej rury.
* Wektorowe płótno rysowania schematów z siatką, przyciąganiem, prowadzeniem ortogonalnym rur, portami przyłączeniowymi i operacjami grupowymi.
* Wykonywanie obliczeń sieci w tle bez blokowania interfejsu oraz dynamiczne przełączanie jednostek wyświetlania w locie.
* Wizualizacja wyników na schemacie (kolorowanie ostrzeżeń/alarmów, etykiety nad rurami, dymki szczegółowe) oraz interaktywne centrum diagnostyki prowadzące użytkownika wprost do problematycznego odcinka.

### Etap M5: Raportowanie, Zestawienia Materiałowe, Kalibracja i Dystrybucja
Domknięcie produktu gotowego do pracy inżynierskiej:
* Eksport schematów do formatów rastrowych i wektorowych oraz generator kompletnych raportów obliczeniowych do druku/PDF i arkuszy kalkulacyjnych.
* Automatyczne zestawienie materiałowe rur i armatury (BOM) z opcjonalnym zapasem montażowym.
* Walidacja krzyżowa z uznanymi programami branżowymi, testy odporności na ekstremalne dane wejściowe oraz zapakowanie aplikacji do samodzielnej wersji wykonywalnej niewymagającej instalacji Pythona.

---

## 4. Wykaz Zeszytów Tematycznych (Szczegółowa Dokumentacja Koncepcyjna)
Każdy zeszyt powstaje jako osobny plik przed rozpoczęciem kodowania danego obszaru i rozbija jego logikę na drobny mak (bez nazw kodowych):

* **Zeszyt 01 (`zeszyt_01_jednostki_i_walidacja.md`):** System jednostek miar, ciśnienie odniesienia, rozróżnienie temperatur i przyrostów, tolerancje numeryczne i granice poprawności fizycznej wejścia. *(Etap M1)*
* **Zeszyt 02 (`zeszyt_02_termodynamika_czynnikow.md`):** Wyznaczanie stanów czynników jednorodnych i mieszanin z poślizgiem, stany nadkrytyczne ($\text{CO}_2$), osobliwości przy linii nasycenia, tabele offline i buforowanie. *(Etap M1)*
* **Zeszyt 03 (`zeszyt_03_katalogi_rur_i_armatury.md`):** Dwuwarstwowa baza danych (fabryczna vs użytkownika), klasy ciśnieniowe, chropowatości, modele oporów kształtek i zaworów ($K_v$), samowystarczalność danych w projekcie. *(Etap M1)*
* **Zeszyt 04 (`zeszyt_04_hydraulika_odcinka.md`):** Kinematyka, równania tarcia we wszystkich reżimach, dyskretyzacja długich rur gazowych, opory zmian przekroju, hydrostatyka i bilans strat odcinka. *(Etap M1)*
* **Zeszyt 05 (`zeszyt_05_kryteria_chlodnicze_i_dwufaza.md`):** Bilans mocy i strumienia masy, dokładne $\Delta T_{\text{sat}}$, detekcja *flash gasu*, porywanie oleju w poziomach i pionach, dobór średnic oraz korelacje dwufazowe. *(Etap M2)*
* **Zeszyt 06 (`zeszyt_06_topologia_i_solver_sieci.md`):** Strefy ciśnienia, reguły poprawności grafu, mieszanie strumieni i entalpii w trójnikach, warianty propagacji ciśnień, pętla zbieżności gęstości i ścieżka krytyczna. *(Etap M3)*
* **Zeszyt 07 (`zeszyt_07_projekt_i_historia_zmian.md`):** Cykl życia pliku projektu, wersjonowanie i migracja starszych plików, odporność na uszkodzenia, autozapis, szablony i logika cofania operacji. *(Etap M3)*
* **Zeszyt 08 (`zeszyt_08_interfejs_plotno_i_raporty.md`):** Ergonomia rysowania schematu, reguły edycji graficznej (przecinanie rur, zliczanie kolan), wizualizacja diagnostyki, eksporty i zestawienie BOM. *(Etapy M4–M5)*

---

## 5. Rozszerzenie Etapow M4-M5 (Wersja Modulowa GUI v2)
- Polaczenie edytora schematu sieci (rury skosne z przyciaganiem co 45 stopni, nawigacja CAD, symbole chlodnicze, szybka naprawa srednicy) z pionowym przelacznikiem zintegrowanych modulow inzynierskich (Ekran Start, Szybki odcinek, Czynnik, Armatura, BOM z wycena i ekwiwalentem emisji, porownanie ekonomiczne CAPEX/OPEX) przy zachowaniu pelnej separacji logiki obliczeniowej od warstwy okienkowej.