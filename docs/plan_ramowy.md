# RAMOWY PLAN ARCHITEKTURY I ROZWOJU APLIKACJI: COOLNET-PY

## 1. Wizja systemu i Żelazne Zasady Architektury
Aplikacja inżynierska do obliczeń hydraulicznych, termodynamicznych, cieplnych i normowych sieci rurociągów chłodniczych oraz obiegów pośrednich (glikolowych/wodnych), wyposażona w interaktywne środowisko projektowania schematów 2D oraz moduły wyceny inwestycyjno-eksploatacyjnej.

### Żelazne Zasady (nienaruszalne we wszystkich generacjach systemu)
1. **Wewnętrzny standard SI:** wszystkie obliczenia wewnętrzne operują wyłącznie na podstawowych jednostkach SI ($\text{Pa}$ absolutne, $\text{K}$, $\text{m}$, $\text{m}^2$, $\text{m}^3$, $\text{kg/s}$, $\text{kg/m}^3$, $\text{Pa}\cdot\text{s}$, $\text{J/kg}$, $\text{W}$). Jednostki warsztatowe i nadciśnienia istnieją wyłącznie na brzegu prezentacji i formularzy.
2. **Zasada Cienkiej Powłoki Okienkowej (Headless-First):** cała fizyka, termodynamika, izolacja cieplna, dobór średnic, ocena normowa, geometria płótna, kalibracja podkładów i kosztorysowanie działają deterministycznie bez bibliotek okienkowych.
3. **Samowystarczalność i migracja pliku projektu:** każdy zapisany projekt przechowuje migawki użytych rur, materiałów i armatury oraz podlega automatycznej migracji ze starszych wersji schematu danych.
4. **Dwuwarstwowość katalogów:** rekordy fabryczne są chronione przed nadpisaniem i oddzielone od warstwy własnej użytkownika.
5. **Modularność i limit rozmiaru kodu:** każdy nowo tworzony lub rozbudowywany moduł zachowuje pojedynczą odpowiedzialność i nie przekracza 400 linii kodu.

---

## 2. Rozdział I — Fundament Pre-Alfa (ZAMKNIĘTY: `v0.5.0-prealpha`)
* **Etap M1 (Rdzeń odcinka):** konwersja jednostek z rozróżnieniem $p_{\text{abs}}/p_{\text{wzgl}}$ oraz $T/\Delta T$, termodynamika czynników jednorodnych, mieszanin z poślizgiem i stanów nadkrytycznych ($\text{CO}_2$), tablice offline, glikole MEG/MPG, katalogi rur i oporów miejscowych, przepływ jednofazowy ściśliwy i nieściśliwy oraz konsolowy interfejs CLI.
* **Etap M2 (Specyfika chłodnicza i dwufaza):** bilans obiegu, dokładne $\Delta T_{\text{sat}}$, detekcja wtórnego odparowania cieczy (*flash gas*), kryteria porywania oleju w poziomach i pionach przy obciążeniu nominalnym i częściowym, dobór pojedynczej średnicy oraz przepływ dwufazowy.
* **Etap M3 (Sieci drzewiaste i plik projektu):** walidacja grafu skierowanego, bilans masowo-entalpowy w trójnikach, iteracyjny solver strefowy ze ścieżką krytyczną i ładunkiem czynnika, format projektu z autozapisem, szablony i historia cofania/ponawiania zmian.
* **Etap M4–M5 (Środowisko modułowe GUI v2 i BOM/OPEX):** przełącznik 7 modułów roboczych, wektorowe płótno schematu z nawigacją CAD, przecinaniem rur, bezkolizyjnymi etykietami i szybką naprawą średnicy, obliczenia w tle bez wyścigów wątków oraz zestawienie materiałowe BOM z ekwiwalentem emisji $\text{CO}_2\text{e}$ i analizą OPEX/SPBT.

---

## 3. Rozdział II — Faza Alfa: Automatyzacja Inżynierska, Izolacja, Normy i Podkład CAD (AKTYWNY: `v0.6.0-alpha` -> `v0.9.0-alpha`)

### Etap A1: Czystość Architektury Po Pre-Alfie i Szybki Inspektor
* Całkowite usunięcie historycznego prototypu okienkowego z epoki wczesnych testów i oparcie kalkulatora pojedynczego odcinka wyłącznie na czystej warstwie bezokienkowej.
* Optymalizacja panelu inspektora właściwości do odświeżania wartości i symboli jednostek w miejscu (*in-place*), bez niszczenia i ponownego budowania drzewa kontrolek przy przełączaniu jednostek lub zaznaczenia.

### Etap A2: Fizyka Izolacji Cieplnej i Karty Parametrów Technologicznych Elementów
* Obliczanie liniowego i całkowitego strumienia wymiany ciepła z otoczeniem na podstawie grubości i przewodności cieplnej otuliny, temperatury otoczenia, prędkości powietrza i wilgotności względnej — wraz z wyznaczaniem temperatury płaszcza zewnętrznego, punktu rosy i minimalnej grubości przeciwroszeniowej.
* Wprowadzenie dedykowanych kart parametrów inżynierskich dla każdego rodzaju elementu na schemacie:
  * **Parownik / Chłodnica:** zadawanie wydajności mocą chłodniczą $\dot{Q}_0$ (lub strumieniem masy / objętości), temperatury odparowania, przegrzania użytecznego, parametrów cieczy przed zaworem, stopnia obciążenia minimalnego i współczynnika jednoczesności.
  * **Sprężarka / Zespół:** ciśnienie/temperatura ssania lub tłoczenia, temperatura gorącego gazu albo sprawność izentropowa sprężania, minimalny stopień modulacji wydajności zespołu oraz udział cyrkulacji oleju.
  * **Skraplacz / Chłodnica gazu / Zbiornik:** temperatura skraplania (lub ciśnienie i temperatura wylotu dla obiegu transkrytycznego), dochłodzenie wyjściowe i rzędna króćca.
  * **Trójnik / Kolektor / Redukcja oraz Zawór:** typ geometryczny rozgałęzienia, kąt stożka zwężki, tryb zadania oporu zaworu ($K_v$, $\zeta$, $L_{\text{eq}}/D$, stałe $\Delta p$) i ciśnienie dopuszczalne $PS$.
  * **Odcinek rurociągu:** flaga blokady średnicy przed automatycznym doborem, powiązanie z modelem izolacji cieplnej oraz tryb pionu pojedynczego lub podwójnego.

### Etap A3: Automatyczny Dobór Średnic Całej Sieci i Zgodność Normowa (EN 378 / F-gaz / PED)
* Algorytm automatycznego doboru średnic wszystkich niezablokowanych odcinków drzewiastej strefy rurociągowej z alokacją budżetu spadku temperatury nasycenia $\Delta T_{\text{sat}}$, kontrolą prędkości maksymalnej, weryfikacją powrotu oleju na obciążeniu częściowym oraz jawnym wskazywaniem wymaganych pionów podwójnych (*double riser*).
* Silnik oceny zgodności normowej projektu: klasyfikacja bezpieczeństwa czynnika (A1/A2L/A2/A3, B1/B2L), kontrola maksymalnego dopuszczalnego ładunku w pomieszczeniu wg EN 378-1 (toksyczność i palność względem kubatury i kategorii dostępu), harmonogram obowiązkowych kontroli szczelności oraz detekcji wycieku wg rozporządzenia F-gaz UE 2024/573 (progi w $\text{t CO}_2\text{e}$ dla HFC oraz progi masowe w $\text{kg}$ dla HFO) i automatyczna kategoryzacja każdego rurociągu wg dyrektywy ciśnieniowej PED 2014/68/UE ($PS$, $DN$, $PS \cdot DN \to$ Art. 4 ust. 3 / Kat. I–III).

### Etap A4: Skalowany Podkład Architektoniczny na Płótnie i Miarka Długości
* Wczytywanie podkładu rastrowego rzutu budynku (PNG/JPG) pod siatkę schematu 2D z regulacją przezroczystości, blokadą przesunięcia i bezpiecznym wycinaniem widocznego kadru przed skalowaniem.
* Dwupunktowa kalibracja skali podkładu na podstawie znanego wymiaru rzeczywistego (np. rozstawu osi konstrukcyjnych) oraz interaktywne narzędzie miarki pozwalające zmierzyć długość trasy na rzucie i przekazać ją jednym kliknięciem jako długość fizyczną $L$ wybranego odcinka.

### Etap A5: Samodzielna Dystrybucja Wykonywalna Windows
* Zapakowanie kompletnej aplikacji (wraz z bibliotekami termodynamicznymi, graficznymi, katalogami fabrycznymi i szablonami) do samodzielnej paczki wykonywalnej `.exe` dla systemu Windows niewymagającej zainstalowanego interpretera Pythona, potwierdzone automatycznym testem dymnym uruchomienia.

---

## 4. Rozdział III — Faza Beta i Wydanie `v1.0.0` (Mapa Drogowa Dokumentacji Wykonawczej)
Kolejny rozdział po zamknięciu Fazy Alfa, przekształcający zweryfikowane środowisko obliczeniowe w generator pełnej dokumentacji projektowej i powykonawczej:
* **Etap B1 — Eksporty i Raporty Inżynierskie:** bezokienkowy eksport schematu do wektorowego SVG i rastrowego PNG, eksport tabel węzłów, rur, izolacji, norm i BOM do arkuszy CSV oraz generator kompletnego raportu obliczeniowego HTML/PDF gotowego do druku.
* **Etap B2 — Eksport CAD `.DXF`:** generowanie wielowarstwowych rysunków wektorowych `.dxf` (osobne warstwy stref ciśnienia, symboli urządzeń, wymiarów rur i alarmów) do bezpośredniego podczytywania w programach AutoCAD, BricsCAD i ZWCAD.
* **Etap B3 — Okienkowy Menedżer Katalogów Użytkownika:** edytor graficzny własnych typoszeregów rur, materiałów izolacyjnych, zaworów producentów oraz cenników bez edycji plików tekstowych.
* **Etap B4 — Pakiet Walidacji Krzyżowej i Certyfikacja `v1.0.0`:** zamrożony zestaw testów porównawczych względem uznanych tablic branżowych (ASHRAE, producenci armatury i rur) z jawnym raportem dokładności numerycznej.

---

## 5. Rozdział IV — Generacja `v2.0+` (Mapa Drogowa Symulacji Układowej i Sezonowej)
Długofalowe kierunki rozwoju po wydaniu `v1.0.0`, zachowujące pełną czystość rdzenia strefowego:
* **Etap V2.1 — Dobór Armatury Rozprężnej i Regulacyjnej:** wyznaczanie dyspozycyjnego spadku ciśnienia i wymaganego $K_v$ zaworów rozprężnych (TEV/EEV) i regulacyjnych na każdym odbiorniku z kontrolą pracy zimowej przy obniżonym ciśnieniu skraplania (*floating condensing*).
* **Etap V2.2 — Pełne Sprzężenie Wielostrefowe i Wykres $\log(p)\text{-}h$:** zamknięcie bilansu całego obiegu chłodniczego (strefa ssawna + sprężarka z wielomianami EN 12900 + strefa tłoczna + skraplacz + strefa cieczowa) wraz z interaktywnym wykresem termodynamicznym $\log(p)\text{-}h$ pokazującym rzeczywisty wpływ strat ciśnienia i zysków ciepła na współczynnik COP.
* **Etap V2.3 — Sezonowa Analiza Energetyczna OPEX / LCC:** wielopunktowa symulacja rocznych kosztów energii w koszykach temperaturowych klimatu z uwzględnieniem modulacji obciążenia i pływającego skraplania.

---

## 6. Wykaz Zeszytów Tematycznych
* **Zeszyt 01–08:** dokumentacja koncepcyjna Fundamentu Pre-Alfa (jednostki, termodynamika, katalogi, hydraulika odcinka, kryteria chłodnicze i dwufaza, solver sieci drzewiastych, plik projektu i historia zmian, płótno schematu i BOM/OPEX).
* **Zeszyt 09 (`zeszyt_09_alfa_inzynieria_i_podklad.md`):** fizyka izolacji cieplnej i punktu rosy, karty parametrów technologicznych elementów instalacji, automatyczny dobór średnic całej sieci, zgodność normowa EN 378 / F-gaz / PED, skalowany podkład architektoniczny z miarką oraz dystrybucja wykonywalna. *( Rozdział II — Faza Alfa)*
* **Zeszyt 10 *(planowany na Fazę Beta)*:** generatory raportów wykonawczych HTML/PDF/CSV, eksporter warstwowy DXF, menedżer katalogów i metodyka walidacji krzyżowej.
* **Zeszyt 11 *(planowany na Generację v2.0)*:** dobór zaworów rozprężnych, sprzężony obieg zamknięty z wielomianami sprężarek, wykres $\log(p)\text{-}h$ i sezonowe koszyki klimatyczne OPEX.