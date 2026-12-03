# RAMOWY PLAN ARCHITEKTURY I ROZWOJU APLIKACJI: COOLNET-PY

## 1. Wizja systemu i Żelazne Zasady Architektury
CoolNet-Py to precyzyjne narzędzie inżynierskie do obliczeń termodynamicznych i kinetycznych (hydraulicznych) pojedynczych odcinków oraz rozgałęzionych sieci rurociągów z czynnikami chłodniczymi, wodą i roztworami glikoli, wyposażone w przejrzysty edytor schematów 2D, automatyczny dobór średnic oraz diagnostykę alarmową.

Po etapie szybkiego prototypowania (`v0.1`–`v0.8.0-alpha`), w którym w jednym środowisku nagromadziło się wiele słabo powiązanych funkcji pobocznych, projekt przechodzi świadomy reset porządkowy oparty na czterech sekwencyjnych fazach: **cięcie balastu -> konsolidacja i rozbudowa czystego rdzenia obliczeniowego -> świadome przeprojektowanie interfejsu -> modularne dokładanie kolejnych rozszerzeń**.

### Żelazne Zasady (nienaruszalne we wszystkich fazach)
1. **Wewnętrzny standard SI:** wszystkie obliczenia wewnętrzne operują wyłącznie na podstawowych jednostkach SI ($\text{Pa}$ absolutne, $\text{K}$, $\text{m}$, $\text{m}^2$, $\text{m}^3$, $\text{kg/s}$, $\text{kg/m}^3$, $\text{Pa}\cdot\text{s}$, $\text{J/kg}$, $\text{W}$). Jednostki warsztatowe i nadciśnienia istnieją wyłącznie na brzegu prezentacji i formularzy.
2. **Zasada Cienkiej Powłoki Okienkowej (Headless-First):** cała fizyka, termodynamika, hydraulika, dobór średnic, diagnostyka alarmowa, zarządzanie dokumentem projektu, historia zmian i eksporty danych działają deterministycznie bez bibliotek okienkowych. Warstwa graficzna nigdy nie zawiera wzorów obliczeniowych ani logiki biznesowej.
3. **Samowystarczalność i migracja pliku projektu:** każdy zapisany projekt przechowuje migawki użytych rur, materiałów i armatury oraz podlega bezpiecznej migracji ze starszych wersji schematu danych.
4. **Dwuwarstwowość katalogów:** rekordy fabryczne są chronione przed nadpisaniem i trwale oddzielone od warstwy własnej użytkownika.
5. **Spójna modularność i czystość zależności:** moduły zachowują pojedynczą odpowiedzialność i orientacyjny rozmiar ok. 200–400 linii (bez sztucznego dzielenia spójnej logiki). Obowiązuje ścisła hierarchia warstw bez zależności cyklicznych: rdzeń obliczeniowy i katalogi nie znają warstwy projektu, a warstwa projektu nie zna interfejsu graficznego.
6. **Dyscyplina zakresu faz:** zakazuje się wciągania funkcji z Fazy 4 podczas realizacji Faz 1–3. Każde przyszłe rozszerzenie ma wpinać się w czyste punkty rozszerzeń rdzenia, zamiast zanieczyszczać model podstawowy.

---

## 2. Punkt wyjścia i Zamrożone Archiwum (`v0.8.0-alpha`)
- **Sprawdzony fundament obliczeniowy (dziedziczony bezpośrednio):** rdzeń konwersji jednostek ($p_{\text{abs}}/p_{\text{wzgl}}$, $T/\Delta T$), termodynamika czynników jednorodnych, zeotropowych i nadkrytycznych, tablice offline, obliczanie własności wody i glikoli (MEG/MPG), katalogi fabryczne i użytkownika, hydraulika jednofazowa (ściśliwa i nieściśliwa), przepływ dwufazowy, kryteria chłodnicze ($\Delta T_{\text{sat}}$, detekcja *flash gas*, porywanie oleju, piony podwójne), solver sieci drzewiastych oraz silnik automatycznego doboru średnic.
- **Zamrożony magazyn funkcji (`v0.8.0-alpha` w historii Git):** wcześniej zaimplementowane moduły izolacji cieplnej, zgodności normowej (EN 378 / F-gaz / PED) oraz zestawień BOM/OPEX (a także poboczne zakładki startowa i koszyka armatury) pozostają bezpiecznie zapisane w historii repozytorium. W Fazie 1 są odcinane od aktywnej aplikacji, natomiast podkłady architektoniczne PDF/PNG z kalibracją dwupunktową i miarką zostają zachowane w bazie głównej.

---

## 3. Cztery Fazy Rozwoju

### Faza 1 — Cięcie balastu i czysta baza (`v0.9.0-clean`)
**Cel:** Odchudzenie repozytorium i modelu danych projektu do ścisłego rdzenia termodynamiczno-kinetycznego rur i sieci, bez martwych pól i niepowiązanych modułów pobocznych.
- **Odcięcie funkcji pobocznych z aktywnej aplikacji:** usunięcie z aktywnej ścieżki obliczeniowej i interfejsu modułów niezwiązanych z bieżącym celem: izolacji cieplnej, zgodności normowej (EN 378 / F-gaz / PED) oraz kosztorysowania BOM/OPEX. Podkłady architektoniczne PDF/PNG z kalibracją skali i miarką (wraz z obsługą obrazów i PDF) pozostają w aktywnej bazie.
- **Porządek w modelu projektu i kartach parametrów:** oczyszczenie definicji strefy, węzła i odcinka z pól nienależących do termodynamiki i kinetyki (kubatury pomieszczeń, flagi F-gaz, parametry otuliny i punktu rosy), przy zachowaniu ręcznego strumienia ciepła z otoczenia na odcinku oraz definicji podkładu architektonicznego na strefie. Cicha migracja starszych plików projektu do wersji schematu 3.
- **Usunięcie dubli w warstwie interfejsu:** wyeliminowanie zdublowanej implementacji płótna v1 oraz odcięcie zakładek pobocznych (Ekran startowy, Koszyk armatury, BOM, OPEX, Zgodność normowa); pozostawienie 3-modułowej powłoki roboczej (`Sieć 2D` z podkładem i miarką, `Szybki odcinek`, `Czynniki`) jako czystej bazy do czasu Fazy 3.
- **Zielona bramka czystej bazy:** spójne testy dla pozostawionego zakresu, czysta mapa kodu i brak martwego kodu.

### Faza 2 — Maksymalny, spójny rdzeń termodynamiczno-kinetyczny (`v0.10.0-core`)
**Cel:** Zbudowanie kompletnego, spójnego i rygorystycznie zweryfikowanego silnika obliczeniowego dla rur, armatury i powiązanych sieci chłodniczych, wodnych i glikolowych — jeszcze przed ostatecznym kształtowaniem UI.
- **Pełna spójność obliczeń odcinkowych i sieciowych:**
  - Ujednolicenie obsługi aktywnych mediów projektowych: podkrytycznych czynników chłodniczych HFC/HFO/HC (ciecz przechłodzona, para przegrzana, dwufaza, mieszaniny zeotropowe z poślizgiem; CO2 i amoniak pozostają wyłącznie pasywnie w bazie własności i czekają na Fazę 4.5+) oraz wody i glikoli (MEG/MPG z kontrolą marginesu krzepnięcia).
  - Czysta, jednoznaczna obsługa zadawania obciążenia (mocą chłodniczą/cieplną, strumieniem masy lub objętości), kierunków obliczeń oraz warunków brzegowych ciśnieniowo-termicznych.
- **Powiązanie stref w ramach jednego układu:**
  - Zastąpienie odizolowanych, „ślepy na siebie” stref mechanizmem spójnego obiegu: odbiorniki, moce i przepływy masowe zdefiniowane w układzie automatycznie przenoszą się między powiązanymi strefami (ssanie, tłoczenie, ciecz) bez ręcznego przepisywania i ryzyka rozjazdu bilansu.
- **Wzmocniony automatyczny dobór rurociągów i armatury końcowej:**
  - Udoskonalenie doboru średnic całej sieci pod zadany budżet $\Delta T_{\text{sat}}$ lub $\Delta p$, limity prędkości, porywanie oleju w poziomach i pionach na obciążeniu nominalnym i częściowym (w tym piony podwójne) oraz blokowanie wybranych odcinków — wraz z czytelnym wyjaśnieniem, dlaczego odrzucono sąsiednie średnice.
  - Równoważenie hydrauliczne obiegów wodno-glikolowych (dyspozycyjne $\Delta p$, wymagane $K_v$ i autorytet zaworów na gałęziach) oraz wyznaczanie warunków punktu rozprężnego na końcach gałęzi cieczowych DX (dyspozycyjne $\Delta p$, dochłodzenie dolotowe, ciekłe $K_v$) jako czystego interfejsu pod przyszły model zaworu rozprężnego w Fazie 4.
  - Zachowanie lekkiego modelu błędów i ostrzeżeń walidacyjnych w rdzeniu (rozbudowany doradca diagnostyczny z opisami skutków fizycznych i receptami naprawczymi zostaje przeniesiony do Fazy 4).
- **Pakiet walidacji krzyżowej rdzenia:**
  - Zamrożony zestaw wzorcowych testów porównawczych względem uznanych tablic branżowych (chłodnictwo i hydraulika glikolowa) potwierdzający wiarygodność liczbową przed wejściem w Fazę 3.

### Faza 3 — Burza mózgów UX i czysty interfejs graficzny (`v1.0.0`)
**Cel:** Zaprojektowanie od podstaw spójnego, wygodnego środowiska pracy na gotowym rdzeniu z Fazy 2 — zachowując mocne strony prototypu i naprawiając jego bolączki.
- **Krok 0 (obowiązkowy przed kodowaniem) — Burza mózgów i projekt przepływu pracy:**
  - Wspólne ustalenie dokładnego układu ekranu, ścieżek kliknięć i priorytytetów wizualnych zanim powstanie pierwsza linia nowego interfejsu.
  - Zachowanie cenionego, czytelnego stylu ogólnego przy wyeliminowaniu rozproszenia na niepowiązane moduły.
- **Dopracowane płótno schematu 2D:**
  - Intuicyjne rysowanie, przesuwanie, przecinanie i edycja łamań tras, sensowna siatka, skalowanie, czytelne i bezkolizyjne etykiety odcinków, wyraźne rozróżnienie ścieżki krytycznej oraz szybka podmiana/blokada średnicy wprost ze schematu.
- **Podgląd parametrów termodynamicznych czynników:**
  - Wygodne, zawsze dostępne narzędzie do odczytywania własności czynników (tabele nasycenia, poślizg temperaturowy, obliczanie punktu stanu, przegrzanie/dochłodzenie, gęstość, entalpia, punkt krzepnięcia glikoli) z bezpośrednim powiązaniem z aktywnym projektem.
- **Przeprojektowany dolny panel alarmów i diagnostyki:**
  - Wyraźny podział na błędy krytyczne, ostrzeżenia i informacje, filtrowanie, brak szumu powtarzających się komunikatów, kliknięcie przenoszące bezpośrednio do elementu i konkretnego pola oraz akcje szybkiej naprawy dla typowych naruszeń (np. zbyt duża prędkość, brak powrotu oleju, zbyt duży spadek $\Delta T_{\text{sat}}$).
- **Otoczka projektowa i wyjścia robocze:**
  - Bezpieczny zapis i odczyt pliku projektu, autozapis z odzyskiwaniem, historia zmian (cofnij/ponów), przełączanie jednostek bez utraty precyzji SI, szablony startowe oraz czyste eksporty (tabele wyników do CSV, zwięzły raport obliczeniowy gotowy do druku, wektorowy eksport schematu).

### Faza 4 — Modułowe dokładanie rozszerzeń na czysty soft (`v1.1+`)
**Cel:** Stopniowe rozbudowywanie czystej, ustabilizowanej wersji `v1.0.0` o kolejne wyspecjalizowane możliwości — pojedynczo, bez psucia prostoty rdzenia. Każde rozszerzenie może korzystać z algorytmów zamrożonych w archiwum `v0.8.0-alpha`.
- **Rozszerzenie 4.1 (Priorytet pierwszy) — Izolacja cieplna i punkt rosy:** dobór materiałów izolacyjnych, straty/zyski ciepła z otoczenia, sprzężenie bilansu cieplnego z obliczeniami sieci, temperatura płaszcza zewnętrznego i minimalna grubość przeciwroszeniowa.
- **Rozszerzenie 4.2 — Zgodność normowa (EN 378 / F-gaz / PED):** klasyfikacja czynników, dopuszczalne ładunki w pomieszczeniach, harmonogramy kontroli szczelności oraz kategoryzacja ciśnieniowa rurociągów.
- **Rozszerzenie 4.3 — Integracja CAD na podkładzie i eksport `.DXF`:** rozbudowa istniejącego podkładu PDF/PNG o spójny tryb automatycznego wyliczania długości rur z geometrii podkładu + pionów $\Delta z$ oraz wielowarstwowy eksport `.DXF` do programów CAD.
- **Rozszerzenie 4.4 — Zestawienia materiałowe (BOM), koszty i OPEX/SPBT:** zliczanie rur, armatury, masy suchej i ładunków czynnika, import/eksport cenników oraz analiza ekonomiczna wariantów średnic.
- **Rozszerzenie 4.5 — Zaawansowana symulacja układowa, doradca diagnostyczny, CO2/NH3 i dystrybucja:** rozbudowany system alarmów z opisem skutków fizycznych i receptami naprawczymi, pełna charakterystyka zaworów rozprężnych, obiegi transkrytyczne CO2 (`R744`) i amoniakalne (`R717`), wykres $\log(p)\text{-}h$, modelowanie sprężarek oraz samodzielna paczka wykonywalna dla Windows.

---

## 4. Wytyczne dla przyszłych Bossów
1. **Szczegóły techniczne powstają dopiero na etapie Zeszytu:** niniejszy dokument wyznacza kolejność faz i granice zakresu. Szczegółowe wzory, matryce wejść/wyjść, podział na sesje i kontrakty techniczne Boss opracowuje dopiero przy otwieraniu Zeszytu Tematycznego dla bieżącej fazy.
2. **Zabezpieczenie przed cięciem w Fazie 1:** zanim padnie pierwsza komenda usuwająca kod w Fazie 1, należy potwierdzić istnienie czystego tagu archiwalnego `v0.8.0-alpha` w repozytorium Git.
3. **Zakaz pośpiechu w Fazie 3:** nie wolno zaczynać kodowania nowego GUI przed wspólną sesją projektową UX z użytkownikiem (burza mózgów nad układem, skrótami i przepływem pracy).
4. **Kolejność w Fazie 4 jest elastyczna:** po zamknięciu `v1.0.0` użytkownik decyduje, które rozszerzenie z Fazy 4 wchodzi jako następne (domyślnym pierwszym kandydatem jest Izolacja cieplna).

---

## 5. Wykaz Zeszytów Tematycznych
- **Zeszyty 01–09 (Archiwum prototypowe `v0.1`–`v0.8.0-alpha`):** dokumentacja koncepcyjna z okresu budowy fundamentu obliczeniowego oraz prototypu Fazy Alfa (źródło wzorów i założeń dla rdzenia oraz przyszłej Fazy 4).
- **Zeszyt 10 *(Faza 1)*:** Specyfikacja cięcia balastu, odchudzonego modelu projektu, migracji danych ze starszych wersji oraz minimalnej bazy po porządkach.
- **Zeszyt 11 *(Faza 2)*:** Specyfikacja spójnego rdzenia termodynamiczno-kinetycznego (powiązanie stref obiegu HFC/HFO/HC, wzmocniony auto-dobór z sąsiadami `-1/+1 DN`, równoważenie $K_v$ i punkt graniczny EXP, migracja `v4` i walidacja krzyżowa).
- **Zeszyt 12 *(Faza 3)*:** Koncepcja UX po burzy mózgów oraz specyfikacja czystego interfejsu 2D, podglądu czynników, dolnego panelu alarmów i eksportów roboczych.
- **Zeszyty 13+ *(Faza 4)*:** Osobne zeszyty tematyczne dla każdego kolejnego rozszerzenia (zaczynając od izolacji cieplnej i punktu rosy).
