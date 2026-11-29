# Zeszyt 07: Model Projektu Wielostrefowego, Trwałość Pliku, Autozapis, Szablony i Historia Zmian (Etap M4)

## 1. Cel i rola w systemie
Warstwa projektu i trwałości spina niezależne obliczenia pojedynczych stref rurociągowych w spójny, wielostrefowy dokument inżynierski **Projektu CoolNet**. Odpowiada za:
- przechowywanie kompletnego stanu instalacji w ścisłym układzie jednostek **SI** (`Pa`, `K`, `m`, `kg/s`, `J/kg`, `W`) wraz z preferencjami prezentacji i opcjonalną geometrią schematu 2D,
- pełną samowystarczalność obliczeniową dokumentu poprzez zamrożone migawki parametrów fizycznych rur i armatury,
- bezpieczny, atomowy zapis i odczyt plików projektu z wersjonowaniem i migracją starszych schematów oraz mechanizmem autozapisu awaryjnego,
- deterministyczną obsługę cofania i ponawiania zmian (`Cofnij / Ponów`) oraz transakcji grupowych,
- dostarczanie fabrycznych szablonów instalacji i układów referencyjnych oraz czystego mostka obliczeniowego do silnika sieciowego.

---

## 2. Architektura koncepcyjna (Matryca Czarnych Skrzynek)

### Obszar 1: Kontener Projektu Wielostrefowego, geometria schematu i dwupoziomowe niezmienniki

1. **Dane wejściowe i jednostki:**
   - **Metadane dokumentu:** unikalny identyfikator projektu, nazwa projektu, autor/inżynier, opis techniczny, znaczniki czasu utworzenia i ostatniej modyfikacji w standardzie UTC ISO-8601.
   - **Preferencje prezentacji i odniesienia:** lokalne ciśnienie atmosferyczne odniesienia $p_{\text{atm}} \in [30\,000,\, 115\,000]\ \text{Pa}$ (domyślnie $101\,325\ \text{Pa}$) oraz wybrane jednostki wyświetlania (ciśnienie stanu, spadek ciśnienia, temperatura, różnica temperatur, długość, średnica, strumień masy, moc cieplna).
   - **Uporządkowana kolekcja Stref Sieciowych**, z których każda zawiera:
     - unikalny identyfikator strefy, nazwę wyświetlaną, typ strefy ciśnienia oraz opcjonalną wskazówkę archetypu drzewa (rozbieżne / zbieżne),
     - definicję medium roboczego: nazwę czynnika chłodniczego **albo** specyfikację nośnika wtórnego (typ nośnika i ułamek masowy $\in [0, 0{,}6]$),
     - zbiór węzłów strefy: identyfikator węzła, rola topologiczna (źródło, ujście, przelot, trójnik), etykieta, opcjonalna rzędna wysokościowa $z\ [\text{m}]$ oraz opcjonalne współrzędne położenia na płótnie schematu $(x, y)$,
     - zbiór krawędzi rurociągowych: identyfikator krawędzi, węzeł początkowy i końcowy, zamrożona migawka rury w SI, długość $L > 0\ [\text{m}]$, opcjonalna zmiana wysokości $\Delta z\ [\text{m}]$, krotka zamontowanej armatury (zamrożone migawki kształtek i zaworów z liczebnością $\ge 1$), krotka zmian przekroju, dodatkowy współczynnik oporu miejscowego $\zeta_{\text{dod}} \ge 0$, wymiana ciepła z otoczeniem $\dot{Q}_{\text{ot}}\ [\text{W}]$ oraz opcjonalna uporządkowana sekwencja punktów załamania trasy na płótnie 2D,
     - konfigurację obliczeniową i brzegową strefy: wybrany wariant propagacji ciśnienia, ciśnienie i stan cieplny w korzeniu, warunki w liściach (strumienie nominalne i ułamki obciążenia częściowego, stany cieplne liści, limity ciśnień w liściach), opcjonalny kontrolny strumień masy w korzeniu, tryb obciążenia częściowego i minimalny ułamek obciążenia strefy, flagę automatycznych zmian przekroju w węzłach, tolerancje zbieżności ciśnienia ($\text{Pa}$) i entalpii ($\text{J/kg}$), limit iteracji oraz opcjonalne nadpisania kryteriów diagnostycznych strefy.

2. **Dane wyjściowe i gwarancje:**
   - Całkowicie niemutowalne drzewo wartości reprezentujące stan projektu — żadna operacja edycyjna nie modyfikuje istniejących struktur w miejscu ani nie współdzieli mutowalnych kolekcji.
   - Gwarancja integralności dokumentowej (Walidacja Poziomu A) po każdej operacji edycyjnej, umożliwiająca bezpieczne zapisywanie i cofanie również niekompletnych szkiców instalacji będących w trakcie rysowania.

3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   - **Walidacja Poziomu A (integralność dokumentowa — wymuszana zawsze):**
     1. Sprawdzenie skończoności wszystkich liczb zmiennoprzecinkowych (odrzucenie wartości nieoznaczonych i nieskończonych) oraz odrzucenie wartości logicznych w polach liczbowych.
     2. Weryfikacja granic ciśnienia atmosferycznego $30\,000\ \text{Pa} \le p_{\text{atm}} \le 115\,000\ \text{Pa}$, dodatniości długości odcinków i tolerancji zbieżności oraz nieujemności $\zeta_{\text{dod}}$.
     3. Weryfikacja unikalności identyfikatorów stref w projekcie oraz unikalności identyfikatorów węzłów i krawędzi w obrębie każdej strefy.
     4. Weryfikacja rozłączności definicji czynnika: strefa nie może jednocześnie deklarować czynnika chłodniczego i nośnika wtórnego (dopuszcza się stan przejściowy przed wyborem medium w nowym szkicu albo wymaga jednego z dwóch typów medium zgodnie z kontraktem strefy).
     5. Weryfikacja integralności referencyjnej wewnątrz strefy: każda krawędź musi wskazywać na istniejące, różne węzły ($u \neq v$) należące do tej samej strefy, a każdy rekord warunku brzegowego liścia musi wskazywać na istniejący węzeł tej strefy i mieć unikalny identyfikator węzła w swojej grupie warunków.
   - **Kaskadowa spójność operacji edycyjnych:** usunięcie węzła ze strefy automatycznie i atomowo usuwa wszystkie krawędzie incydentne z tym węzłem oraz wszelkie przypisane do niego warunki brzegowe liścia. Usunięcie strefy usuwa całą jej zawartość bez wpływu na pozostałe strefy.

4. **Sytuacje brzegowe i awaryjne:**
   - Pusty projekt (0 stref) oraz strefa w budowie (0 węzłów lub niepołączone jeszcze węzły) stanowią poprawne stany dokumentowe Poziomu A.
   - Próba dodania zduplikowanego identyfikatora, krawędzi spinającej węzeł sam ze sobą lub krawędzi wskazującej na nieistniejący węzeł kończy się natychmiastowym błędem domenowym bez zmiany stanu projektu.

5. **Trwałość i zależności logiczne:**
   - Moduł zależy wyłącznie od podstawowych struktur katalogowych (zamrożone migawki rur i armatury) oraz słowników wyliczeniowych i struktur granic warstwy rdzenia; nie wywołuje obliczeń termodynamicznych ani bibliotek okienkowych.

---

### Obszar 2: Format pliku projektu, zapis atomowy, autozapis awaryjny i potok migracji

1. **Dane wejściowe i jednostki:**
   - Przy zapisie: poprawny stan Projektu CoolNet w jednostkach SI oraz ścieżka docelowa pliku na dysku.
   - Przy odczycie: strumień znakowy UTF-8 lub ścieżka do pliku projektu (lub pliku autozapisu) w formacie tekstowym JSON.

2. **Dane wyjściowe i gwarancje:**
   - Ustrukturyzowany dokument JSON z jawnym nagłówkiem identyfikującym format aplikacji, dodatnią całkowitą wersją schematu danych (bieżąca wersja: `1`), metadanymi, preferencjami prezentacji oraz uporządkowaną listą stref w układzie SI.
   - **Niezmiennik bezstratnej odwracalności (*round-trip*):** dla dowolnego poprawnego projektu $P$ odczyt po zapisie odtwarza stan $P'$ identyczny pod względem wszystkich parametrów fizycznych, topologicznych, brzegowych, preferencji i geometrii 2D.
   - **Gwarancja atomowości dyskowej:** przerwanie zapisu w dowolnym momencie nie uszkadza ani nie skraca wcześniej istniejącego poprawnego pliku projektu.

3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   - **Serializacja deterministyczna:** przekształcenie drzewa projektu na słowniki typów prostych z jawnym odrzuceniem wartości nieliczbowych (`NaN`, `Inf`, `-Inf`) przed zapisem.
   - **Zapis atomowy:** zapis pełnej treści UTF-8 do pliku tymczasowego utworzonego w tym samym katalogu co plik docelowy, wymuszenie zrzutu buforów systemu operacyjnego na nośnik fizyczny, zamknięcie uchwytu i atomowa podmiana ścieżki docelowej.
   - **Dwuetapowy odczyt i potok migracji:**
     1. Parsowanie składni JSON i weryfikacja obecności nagłówka formatu oraz wersji schematu $v$. Jeśli $v > v_{\text{bieżąca}}$, natychmiastowe przerwanie z błędem nieobsługiwanej nowszej wersji programu. Jeśli $v < 1$ (np. archiwalny schemat testowy $v = 0$), wykonanie łańcucha czystych funkcji migracyjnych słownika $v \to v+1 \to \dots \to v_{\text{bieżąca}}$.
     2. Rygorystyczna rekonstrukcja typów domenowych ze sprawdzaniem typów każdego pola (w tym odrzuceniem wartości logicznych tam, gdzie oczekiwana jest liczba całkowita lub zmiennoprzecinkowa) oraz uruchomieniem Walidacji Poziomu A.
   - **Cykl życia autozapisu awaryjnego (*sidecar*):**
     - Dla pliku głównego `nazwa.coolnet.json` ścieżka autozapisu przyjmuje deterministyczną postać pliku pobocznego `nazwa.coolnet.autosave.json` w tym samym katalogu.
     - Wywołanie autozapisu wykonuje zapis atomowy do pliku pobocznego bez modyfikacji pliku głównego i bez kasowania flagi niezapisanych zmian w sesji roboczej.
     - Jawny zapis projektu do pliku głównego usuwa istniejący plik poboczny autozapisu po udanej podmianie pliku głównego.
     - Funkcja inspekcji przed otwarciem projektu wykrywa obecność pliku pobocznego i pozwala wczytać stan odzyskany po awarii albo odrzucić i usunąć osierocony plik autozapisu.

4. **Sytuacje brzegowe i awaryjne:**
   - Uszkodzony JSON, brakujące klucze wymagane, błędne typy pól, nieznane wartości wyliczeniowe lub naruszenie integralności referencyjnej zgłaszane są dedykowanym błędem warstwy trwałości wskazującym dokładną ścieżkę uszkodzonego pola (np. indeks strefy i identyfikator krawędzi).

5. **Trwałość i zależności logiczne:**
   - Plik projektu nie przechowuje wyników obliczeń solvera (ciśnień węzłowych, prędkości, komunikatów diagnostycznych) — są one w całości wyznaczane deterministycznie po wczytaniu z zamrożonych parametrów wejściowych SI.

---

### Obszar 3: Deterministyczny silnik historii operacji (`Cofnij / Ponów`) i transakcji grupowych

1. **Dane wejściowe i jednostki:**
   - Początkowy stan Projektu CoolNet, maksymalna głębokość historii $N_{\max} \ge 1$ (domyślnie $100$) oraz strumień operacji edycyjnych opatrzonych zwięzłą etykietą opisową dla użytkownika.

2. **Dane wyjściowe i gwarancje:**
   - Dostęp w czasie stałym do bieżącego stanu projektu, flagi modyfikacji względem ostatniego zapisu na dysk, flag możliwości cofnięcia i ponowienia oraz uporządkowanych list opisów kroków na obu stosach.
   - **Niezmiennik ścisłej odwracalności:** dla każdej zakończonej sukcesem operacji zmieniającej stan $S_0 \to S_1$, wywołanie cofnięcia przywraca stan dokładnie równy $S_0$, a kolejne wywołanie ponowienia przywraca stan dokładnie równy $S_1$.

3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   - Każda unikalna wersja stanu projektu w zarządcy historii otrzymuje ściśle rosnący, całkowity **identyfikator rewizji** $r \in \{0, 1, 2, \dots\}$.
   - **Detekcja zmian pozornych (*no-op*):** jeżeli wynik operacji (lub całej transakcji grupowej) nie zmienia merytorycznej zawartości projektu względem stanu wejściowego (porównanie strukturalne z pominięciem znacznika czasu ostatniej modyfikacji), zarządca historii nie odkłada nowego wpisu na stos cofania, nie czyści stosu ponawiania i nie zmienia identyfikatora rewizji.
   - **Rejestracja rzeczywistej zmiany:** gdy stan uległ zmianie, poprzednia para $(S_{\text{stary}}, r_{\text{stary}}, \text{opis})$ trafia na wierzchołek stosu cofania (przy przekroczeniu $N_{\max}$ najstarszy wpis z dołu stosu jest usuwany), stos ponawiania zostaje wyczyszczony, a stan bieżący otrzymuje nowy identyfikator rewizji $r_{\text{nowy}}$.
   - **Śledzenie punktu zapisu:** zarządca przechowuje identyfikator rewizji ostatniego trwałego zapisu $r_{\text{zapis}}$ (początkowo $r_0 = 0$). Flaga niezapisanych zmian jest prawdziwa wtedy i tylko wtedy, gdy $r_{\text{bieżący}} \neq r_{\text{zapis}}$. Wywołanie oznaczenia zapisu ustawia $r_{\text{zapis}} := r_{\text{bieżący}}$. Dzięki temu:
     - cofnięcie zmian dokładnie do punktu ostatniego zapisu automatycznie zeruje flagę modyfikacji,
     - cofnięcie zmian, a następnie wykonanie nowej edycji (odrzucającej gałąź, na której leżał $r_{\text{zapis}}$) lub wypadnięcie punktu zapisu poza limit $N_{\max}$ trwale utrzymuje flagę modyfikacji w stanie prawdy aż do kolejnego zapisu.
   - **Transakcje grupowe:** otwarcie transakcji zapamiętuje stan wejściowy sprzed serii zmian; wszystkie operacje wewnątrz bloku modyfikują stan roboczy, a przy zamknięciu transakcji cały blok rejestrowany jest na stosie cofania jako pojedynczy krok o wspólnej etykiecie.

4. **Sytuacje brzegowe i awaryjne:**
   - Wywołanie cofnięcia przy pustym stosie cofania lub ponowienia przy pustym stosie ponawiania zgłasza dedykowany błąd historii bez modyfikacji stanu.
   - Wystąpienie dowolnego błędu walidacji podczas pojedynczej operacji lub wewnątrz transakcji grupowej atomowo przywraca stan sprzed rozpoczęcia tej operacji/transakcji i pozostawia oba stosy historii nienaruszone.
   - Zagnieżdżone otwarcie nowej transakcji w trakcie już aktywnej transakcji jest jawnie odrzucane błędem stanu (lub obsługiwane z jednoznacznym kontraktem spłaszczania bez częściowych wpisów na stosie).

5. **Trwałość i zależności logiczne:**
   - Zarządca historii operuje wyłącznie w pamięci sesji roboczej na niemutowalnych obiektach Projektu CoolNet i nie zależy od systemu plików.

---

### Obszar 4: Mostek obliczeniowy stref, szablony startowe i układy referencyjne

1. **Dane wejściowe i jednostki:**
   - Dokument pojedynczej strefy lub całego Projektu CoolNet w jednostkach SI (dla mostka obliczeniowego) albo identyfikator wybranego szablonu fabrycznego wraz z katalogiem fabrycznym (dla generatora szablonów).

2. **Dane wyjściowe i gwarancje:**
   - Dla pojedynczej strefy: kompletny wynik przeliczenia obejmujący zwalidowaną topologię, rozwiązanie bilansu i ciśnień oraz pełną diagnostykę inżynierską strefy **albo** ustrukturyzowany status niegotowości/błędu obliczeniowego z listą komunikatów walidacyjnych.
   - Dla całego projektu: uporządkowany raport wyników wszystkich stref, w którym błąd lub stan szkicu w jednej strefie nie przerywa obliczeń pozostałych poprawnych stref.
   - Zestaw fabrycznych szablonów startowych i projektów referencyjnych w SI, gotowych do natychmiastowego przeliczenia bez modyfikacji.

3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   - **Walidacja Poziomu B i wykonanie obliczeń strefy:**
     1. Sprawdzenie obecności wybranego czynnika chłodniczego albo nośnika wtórnego oraz weryfikacja braku węzłów i krawędzi pustych (strefa nie może być pustym szkicem).
     2. Weryfikacja zgodności chemicznej czynnika chłodniczego z listą wykluczeń na zamrożonych migawkach rur wszystkich krawędzi strefy przed uruchomieniem iteracji.
     3. Przekształcenie węzłów i krawędzi dokumentu na wejście walidatora topologii drzewa, a następnie złożenie wejścia solvera sieciowego dla wybranego wariantu brzegowego i wywołanie diagnostyki strefowej z domyślnymi lub nadpisanymi kryteriami projektowymi.
   - **Szablony fabryczne i konwersja do szablonu:**
     - Wbudowany katalog szablonów dostarcza deterministyczne wzorce w SI oparte na zamrożonych migawkach z bazy fabrycznej: (a) pusty projekt, (b) rozgałęziona strefa ssawna DX (drzewo zbieżne), (c) rozgałęziona linia cieczowa DX (drzewo rozbieżne), (d) kompletny układ trójstrefowy DX (ssanie, tłoczenie, ciecz), (e) rozgałęziony obieg wtórny wodnego roztworu glikolu propylenowego.
     - Operacja utworzenia nowego projektu z szablonu (lub wyeksportowania istniejącego projektu jako szablonu) nadaje świeży unikalny identyfikator projektu, ustawia bieżące znaczniki czasu UTC i zachowuje pełną niemutowalność migawek materiałowych.

4. **Sytuacje brzegowe i awaryjne:**
   - Niekompletna strefa (np. brak krawędzi, rozspójniony graf, brak zadanego strumienia w liściu lub brak ciśnienia w korzeniu dla wariantu ze znanym korzeniem) zwraca czytelny status niegotowości obliczeniowej ze wskazaniem brakujących danych zamiast nieobsłużonego wyjątku zatrzymującego cały projekt.

5. **Trwałość i zależności logiczne:**
   - Mostek łączy warstwę projektu z czterema bezstanowymi modułami obliczeniowymi sieci (topologia, bilans, solver, diagnostyka) oraz fabrycznym katalogiem rur i armatury, pozostając całkowicie niezależnym od warstwy interfejsu graficznego.

---

## 3. Kryteria odbioru Etapu M4 (Zeszyt 07)
1. Pełna bezstratność zapisu i odczytu (`round-trip`) wielostrefowych projektów (zarówno kompletnych instalacji, jak i szkiców w trakcie edycji z geometrią 2D i niestandardowym $p_{\text{atm}}$) potwierdzona testami własnościowymi.
2. Poprawna migracja archiwalnego schematu `v0 -> v1`, odrzucenie wersji przyszłych (`v > 1`), ochrona przed wartościami nieliczbowymi i błędnymi typami logicznymi oraz pełna atomowość zapisu głównego i cyklu autozapisu awaryjnego.
3. Ścisła odwracalność stosu `Cofnij / Ponów`, pomijanie operacji pozornych (*no-op*), atomowość wycofywania transakcji grupowych po błędzie oraz bezbłędne śledzenie flagi modyfikacji względem punktu zapisu.
4. Przeliczanie projektów wielostrefowych z izolacją błędów między strefami, komplet przeliczalnych szablonów referencyjnych oraz pełny raport tabelaryczny projektu sieciowego z poziomu interfejsu wiersza poleceń (CLI) przed rozpoczęciem budowy GUI.
5. Zero zależności pakietu projektu i trwałości od bibliotek graficznych.