# ZESZYT TEMATYCZNY 08: INTERFEJS OKIENKOWY, PŁÓTNO SCHEMATU, RAPORTY I ZESTAWIENIE MATERIAŁOWE (BOM)

## 1. Wizja architektoniczna i żelazne granice warstwy prezentacji

Niniejszy zeszyt definiuje czysto koncepcyjną logikę interaktywnego środowiska pracy inżyniera (Etap M5) oraz generatora zestawień materiałowych i raportów wykonawczych (Etap M6).

### 1.1. Zasada Cienkiej Powłoki Okienkowej (Headless-First)
Cała geometria płótna 2D, przyciąganie do siatki, prowadzenie tras ortogonalnych, operacje topologiczne na rysunku (przecinanie rur, przesuwanie grupowe), dwukierunkowa konwersja jednostek wyświetlania, koordynacja obliczeń w tle, agregacja materiałowa BOM oraz generowanie wektorowych schematów i raportów stanowią deterministyczną logikę bezokienkową. Widżety graficzne pełnią wyłącznie rolę cienkiej warstwy wyświetlającej gotowy stan i przekazującej zdarzenia myszy oraz klawiatury.

### 1.2. Rozdział geometrii schematu 2D od fizycznej geometrii 3D instalacji
Schemat chłodniczy na płótnie jest rysunkiem funkcjonalno-izometrycznym, a nie rzutem architektonicznym w skali 1:1 (rurociąg główny o długości $35\text{ m}$ i podejście o długości $1.5\text{ m}$ muszą być jednocześnie czytelne na jednym ekranie). Obowiązują trzy nienaruszalne reguły:
1. **Niezależność wymiarów fizycznych:** przesunięcie węzła lub załamania trasy na płótnie 2D zmienia wyłącznie współrzędne rysunkowe i nigdy nie nadpisuje po cichu fizycznej długości rury $L\ [\text{m}]$ ani zmiany rzędnej wysokości $\Delta z\ [\text{m}]$.
2. **Jawna relacja zakrętów 2D do armatury katalogowej:** liczba załamań $90^\circ$ odczytana z łamanej 2D służy jako wskaźnik pomocniczy i może zaktualizować liczbę kolan w odcinku wyłącznie na jawne polecenie użytkownika (nigdy automatycznie w tle podczas przesuwania etykiet lub węzłów).
3. **Zachowanie niezmienników przy przecinaniu rury:** podział istniejącego odcinka nowym węzłem dzieli wielkości ekstensywne ciągłe ($L$, $\Delta z$, strumień ciepła z otoczenia $\dot{Q}_{\text{ot}}$) ściśle według współczynnika podziału $\alpha \in (0, 1)$, natomiast dyskretne sztuki armatury zachowuje jako liczby całkowite bez ułamkowych części kształtek.

---

## 2. Moduł A: Kamera 2D, układ współrzędnych płótna i detekcja wskazania

### (1) Dane wejściowe i jednostki
- Współrzędne świata płótna $(x_w, y_w)$ wyrażone w bezwymiarowych jednostkach siatki schematu (zakres roboczy $[-10^5, 10^5]$).
- Współrzędne ekranowe $(x_s, y_s)$ wyrażone w pikselach widoku ($x_s$ rośnie w prawo, $y_s$ rośnie w dół; ten sam zwrot osi obowiązuje na płótnie świata, aby uniknąć lustrzanego odwracania etykiet).
- Parametry kamery: współczynnik powiększenia $s \in [s_{\min}, s_{\max}]$ (domyślnie $s_{\min} = 0.10$, $s_{\max} = 5.00$, wartość bazowa $s = 1.0$) oraz przesunięcie ekranowe $(t_x, t_y)$ w pikselach.
- Krok siatki przyciągania $g > 0$ w jednostkach świata (domyślnie $g = 20.0$) oraz flaga aktywności przyciągania.
- Promień czułości wskazania kursorem $\tau_s > 0$ w pikselach ekranowych (domyślnie $\tau_s = 8.0\text{ px}$).

### (2) Dane wyjściowe i gwarancje
- Odwracalne z dokładnością zmiennoprzecinkową odwzorowanie punktów i prostokątów między układem świata a układem ekranu.
- Zaktualizowany stan kamery po operacji panoramowania, powiększania względem punktu kotwiczenia lub dopasowania kadru do zawartości strefy.
- Przyciągnięte współrzędne świata $(x_{\text{snap}}, y_{\text{snap}})$ leżące dokładnie na wielokrotnościach kroku siatki $g$.
- Jednoznaczny wynik testu trafienia kursorem: identyfikator wskazanego węzła (priorytet wyższy), identyfikator wskazanej rury wraz z parametrem położenia rzutu $\alpha \in [0, 1]$ na łamanej (priorytet niższy) albo brak trafienia.

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Transformacja afiniczna świat $\leftrightarrow$ ekran:**
   $$x_s = s \cdot x_w + t_x, \qquad y_s = s \cdot y_w + t_y$$
   $$x_w = \frac{x_s - t_x}{s}, \qquad y_w = \frac{y_s - t_y}{s}$$
2. **Powiększanie z niezmiennikiem punktu pod kursorem:** przy zmianie skali z $s_1$ na $s_2 = \min(s_{\max}, \max(s_{\min}, s_1 \cdot \gamma))$ względem kursora $(x_s^*, y_s^*)$, punkt świata $(x_w^*, y_w^*)$ pod kursorem pozostaje nieruchomy na ekranie:
   $$t_x' = x_s^* - s_2 \cdot \frac{x_s^* - t_x}{s_1}, \qquad t_y' = y_s^* - s_2 \cdot \frac{y_s^* - t_y}{s_1}$$
3. **Przyciąganie do siatki:** dla włączonej siatki każda współrzędna podlega symetrycznemu zaokrągleniu do najbliższego węzła siatki:
   $$x_{\text{snap}} = g \cdot \left\lfloor \frac{x_w}{g} + 0.5 \right\rfloor, \qquad y_{\text{snap}} = g \cdot \left\lfloor \frac{y_w}{g} + 0.5 \right\rfloor$$
4. **Detekcja wskazania (hit-testing):** promień ekranowy przeliczany jest na promień świata $\tau_w = \tau_s / s$.
   - Dla węzłów sprawdzana jest odległość euklidesowa $d_i = \sqrt{(x_w - x_i)^2 + (y_w - y_i)^2} \le \tau_w_{\text{węzeł}}$ (z uwzględnieniem promienia symbolu węzła). W razie nałożenia wygrywa węzeł o najmniejszym $d_i$ (przy remisie — porządek leksykograficzny identyfikatora).
   - Dla krawędzi rurociągu (łamanej $P_0, P_1, \dots, P_k$) dla każdego odcinka $P_j P_{j+1}$ o wektorze $\vec{v}_j = P_{j+1} - P_j$ wyznaczany jest zrzutowany parametr:
     $$u_j = \min\left(1, \max\left(0, \frac{(Q - P_j) \cdot \vec{v}_j}{\|\vec{v}_j\|^2}\right)\right)$$
     oraz odległość $d_j = \|Q - (P_j + u_j \vec{v}_j)\|$. Trafienie zachodzi dla $\min_j d_j \le \tau_w$, a globalny udział długości wzdłuż całej łamanej wynosi:
     $$\alpha = \frac{\sum_{m=0}^{j^*-1} \|\vec{v}_m\| + u_{j^*} \|\vec{v}_{j^*}\|}{\sum_{m=0}^{k-1} \|\vec{v}_m\|}$$
5. **Dopasowanie kadru do schematu:** dla obwiedni węzłów i punktów trasy $[x_{\min}, x_{\max}] \times [y_{\min}, y_{\max}]$ oraz rozmiaru widoku $(W_s, H_s)$ z marginesem ekranowym $m_s$ ($2 m_s < \min(W_s, H_s)$):
   $$s = \min\left(s_{\max}, \max\left(s_{\min}, \min\left(\frac{W_s - 2 m_s}{\max(\Delta x_w, g)}, \frac{H_s - 2 m_s}{\max(\Delta y_w, g)}\right)\right)\right)$$
   z wycentrowaniem środka obwiedni w punkcie $(W_s / 2, H_s / 2)$.

### (4) Sytuacje brzegowe i awaryjne
- Pusta strefa bez węzłów lub węzły bez przypisanych współrzędnych płótna: dopasowanie kadru ustawia $s = 1.0$ i środek świata $(0, 0)$ w centrum widoku; dla stref wczytanych z pliku bez geometrii 2D udostępniany jest deterministyczny układ automatyczny warstw drzewa (od korzenia do liści).
- Zdegenerowany odcinek łamanej ($\|\vec{v}_j\| < 10^{-9}$): traktowany jako punkt pojedynczy bez dzielenia przez zero; jeśli cała łamana ma zerową długość rysunkową, parametr podziału przyjmuje wartość $\alpha = 0.5$.
- Odrzucenie wartości nieliczbowych (`NaN`, `inf`) oraz niedodatnich wymiarów widoku $(W_s \le 0, H_s \le 0)$ lub kroku siatki $g \le 0$.

### (5) Trwałość i zależności logiczne
- Współrzędne świata węzłów oraz punkty pośrednie łamanych zapisywane są w pliku projektu; stan kamery $(s, t_x, t_y)$ jest ulotnym stanem sesji widoku.

---

## 3. Moduł B: Prowadzenie ortogonalne tras i operacje edycji graficznej

### (1) Dane wejściowe i jednostki
- Położenie węzła początkowego $P_{\text{start}} = (x_0, y_0)$ i końcowego $P_{\text{end}} = (x_k, y_k)$ na płótnie oraz opcjonalna orientacja portów wyjścia/wejścia (pozioma lub pionowa).
- Lista punktów pośrednich trasy zadanych ręcznie przez użytkownika lub wygenerowanych automatycznie.
- Parametry fizyczne edytowanego odcinka w układzie SI: długość $L\ [\text{m}]$, zmiana wysokości $\Delta z\ [\text{m}]$, ciepło z otoczenia $\dot{Q}_{\text{ot}}\ [\text{W}]$, dodatkowy opór miejscowy $\zeta_{\text{dod}}\ [-]$, lista zamontowanych kształtek i lokalnych zmian przekroju.

### (2) Dane wyjściowe i gwarancje
- Znormalizowana łamana ortogonalna, w której każdy segment ma zerowe odchylenie w pionie ($\Delta y = 0$) lub w poziomie ($\Delta x = 0$), pozbawiona duplikatów punktów i zbędnych wierzchołków współliniowych.
- Liczba geometrycznych załamań $90^\circ$ na trasie 2D ($N_{\text{zakręt,2D}} \in \mathbb{Z}_{\ge 0}$) oraz wskaźnik rozbieżności względem sumy kolan $90^\circ$ wpisanych w armaturze odcinka.
- Nowe, niemutowalne i spójne referencyjnie drzewo strefy po operacjach: wstawienia węzła w istniejącą rurę (przecięcia odcinka), przesunięcia pojedynczego lub grupowego węzłów oraz usunięcia grupowego zaznaczonych elementów.

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Automatyczne prowadzenie ortogonalne (routing typu L / Z):**
   - Jeżeli $x_0 = x_k$ lub $y_0 = y_k$, trasa jest pojedynczym odcinkiem prostym $[P_{\text{start}}, P_{\text{end}}]$ (brak punktów pośrednich).
   - Dla orientacji poziomej portu wyjściowego i poziomej wejściowego generowana jest symetryczna trasa trzysegmentowa typu Z przez punkt środkowy $x_m = \text{snap}((x_0 + x_k)/2)$:
     $$P_{\text{start}} \to (x_m, y_0) \to (x_m, y_k) \to P_{\text{end}}$$
   - Dla orientacji mieszanej (pozioma $\to$ pionowa) generowana jest trasa dwusegmentowa typu L z jednym narożnikiem $(x_k, y_0)$ lub $(x_0, y_k)$.
2. **Upraszczanie i ortogonalizacja łamanej:**
   - Kolejne punkty odległe o mniej niż $\varepsilon_{\text{geom}} = 10^{-6}$ są scalane.
   - Trójka kolejnych punktów $A, B, C$ współliniowych (iloczyn wektorowy $|(B - A) \times (C - B)| \le 10^{-9}$) redukowana jest do pary $A, C$.
3. **Zliczanie zakrętów $90^\circ$ na schemacie:**
   - Po redukcji współliniowości każdy wewnętrzny wierzchołek $P_i$ ($1 \le i \le k-1$), w którym jednostkowe wektory kierunkowe sąsiednich segmentów spełniają $|\vec{u}_{i-1} \cdot \vec{u}_i| < 10^{-6}$, zwiększa licznik $N_{\text{zakręt,2D}}$ o $1$.
4. **Operacja przecięcia rury nowym węzłem (wstawienie trójnika lub punktu zmiany średnicy):**
   - Współczynnik podziału $\alpha$ (z rzutu kursora na łamaną lub wpisany ręcznie) jest ograniczany do bezpiecznego przedziału $[\alpha_{\min}, 1 - \alpha_{\min}]$, gdzie $\alpha_{\min} = \max(10^{-3}, L_{\min} / L)$ gwarantuje, że oba pododcinki zachowają dodatnią długość fizyczną powyżej progu tolerancji walidacji.
   - Podział wielkości ciągłych (ścisłe zachowanie sumy):
     $$L_1 = \alpha L, \qquad L_2 = L - L_1$$
     $$\Delta z_1 = \alpha \Delta z, \qquad \Delta z_2 = \Delta z - \Delta z_1$$
     $$\dot{Q}_1 = \alpha \dot{Q}_{\text{ot}}, \qquad \dot{Q}_2 = \dot{Q}_{\text{ot}} - \dot{Q}_1$$
   - Jeżeli oba węzły końcowe dzielonej rury mają jawnie zadaną rzędną wysokości $z_{\text{start}}, z_{\text{end}}$, nowo wstawiony węzeł otrzymuje spójną rzędną interpolowaną $z_{\text{nowy}} = z_{\text{start}} + \alpha (z_{\text{end}} - z_{\text{start}})$.
   - Dyskretna armatura zamontowana, zmiany przekroju oraz $\zeta_{\text{dod}}$ przypisywane są deterministycznie do pierwszego pododcinka (od strony napływu), a drugi pododcinek startuje z pustą listą armatury — liczba sztuk kształtek w strefie pozostaje niezmieniona i całkowita.
   - Łamana 2D dzielona jest w punkcie rzutu na dwie ortogonalne podtrasy dochodzące do nowego węzła.
5. **Przesuwanie grupowe zbioru węzłów $S$ o wektor $(\Delta x, \Delta y)$:**
   - Jeśli oba końce rury należą do $S$, wszystkie jej punkty pośrednie przesuwane są o $(\Delta x, \Delta y)$ (pełne zachowanie kształtu trasy).
   - Jeśli tylko jeden koniec rury należy do $S$, przeliczana jest trasa ortogonalna między nowym położeniem przesuniętego końca a nieruchomym drugim końcem.

### (4) Sytuacje brzegowe i awaryjne
- Próba przecięcia rury tak krótkiej, że $L < 2 L_{\min}$: operacja jest odrzucana czytelnym komunikatem domenowym zamiast tworzenia niepoprawnego geometrycznie odcinka.
- Próba połączenia węzła z samym sobą (pętla własna) lub zduplikowania identyfikatora elementu: natychmiastowa blokada na poziomie integralności dokumentu.
- Usunięcie grupowe węzłów: kaskadowo usuwa wszystkie przyległe krawędzie oraz osierocone warunki brzegowe liści w ramach jednej atomowej transakcji historii zmian.

### (5) Trwałość i zależności logiczne
- Każda złożona operacja graficzna (przecięcie rury = usunięcie 1 krawędzi + dodanie 1 węzła + dodanie 2 krawędzi; przesunięcie grupowe $N$ elementów) odkłada dokładnie **jeden** wpis na stosie cofania/ponawiania zmian.

---

## 4. Moduł C: Dwukierunkowa warstwa jednostek wyświetlania i inspektor właściwości

### (1) Dane wejściowe i jednostki
- Model projektu oraz raport obliczeniowy wyrażone w podstawowych jednostkach SI ($\text{Pa}$, $\text{K}$, $\text{m}$, $\text{m}^2$, $\text{m}^3$, $\text{kg/s}$, $\text{J/kg}$, $\text{W}$).
- Zestaw preferencji wyświetlania projektu: lokalne ciśnienie atmosferyczne $p_{\text{atm}} \in [30\,000, 115\,000]\ \text{Pa}$ oraz wybrane jednostki dla: ciśnienia stanu, spadku ciśnienia, temperatury punktowej, różnicy temperatur, długości, średnicy rury, strumienia masy i mocy cieplnej.
- Tekstowe wartości wprowadzane przez użytkownika w polach formularza inspektora.

### (2) Dane wyjściowe i gwarancje
- Gotowe modele prezentacyjne (wiersze tabel węzłów i rur, zwięzłe etykiety nad rurami na schemacie, wielowierszowe dymki szczegółowe, pola inspektora) wyrażone w wybranych jednostkach użytkownika wraz z jawnym symbolem jednostki.
- Natychmiastowe odświeżenie wszystkich widoków po przełączeniu jednostek wyświetlania lub zmianie $p_{\text{atm}}$ **bez ponownego uruchamiania silnika obliczeniowego**.
- Gwarancja braku dryfu zaokrągleń (*brak pełzania wartości przy przełączaniu jednostek*): dopóki użytkownik jawnie nie zmodyfikuje wartości danego pola, oryginalna liczba zmiennoprzecinkowa SI w modelu projektu pozostaje nienaruszona bit po bicie.

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Rygorystyczne rozróżnienie czterech kategorii termiczno-ciśnieniowych:**
   - **Ciśnienie stanu ($p_{\text{abs}}$ w węzłach, ciśnienie nasycenia, granica wrzenia):** przy wyborze jednostki nadciśnienia (np. bar nadciśnienia) stosowane jest przesunięcie o lokalne $p_{\text{atm}}$ projektu:
     $$p_{\text{wyśw}} = \frac{p_{\text{abs}} - p_{\text{atm}}}{k_p}$$
   - **Spadek lub zapas ciśnienia ($\Delta p_{\text{lin}}, \Delta p_{\text{miejsc}}, \Delta p_{\text{stat}}, \Delta p_{\text{całk}}$, rezerwa ciśnienia):** przeskalowanie czysto proporcjonalne **bez** odejmowania $p_{\text{atm}}$:
     $$\Delta p_{\text{wyśw}} = \frac{\Delta p_{\text{SI}}}{k_{\Delta p}}$$
   - **Temperatura punktowa ($T$, $T_{\text{wrzenia}}$, $T_{\text{rosy}}$, $T_{\text{zamarz}}$):** przesunięcie afiniczne ($T[^\circ\text{C}] = T[\text{K}] - 273.15$).
   - **Różnica i zapas temperatury ($\Delta T_{\text{sat}}$, przegrzanie, dochłodzenie, brakujące dochłodzenie, poślizg temperaturowy, zapas od zamarzania):** przeskalowanie czysto liniowe ($\Delta T[^\circ\text{C}] = \Delta T[\text{K}]$).
2. **Ochrona przed dryfem zaokrągleń w inspektorze:**
   - Każde pole edycyjne przechowuje parę: *(oryginalna wartość SI, tekst sformatowany do wyświetlenia, flaga ręcznej edycji przez użytkownika)*.
   - Zatwierdzenie formularza przelicza tekst wejściowy na SI wyłącznie dla pól z ustawioną flagą ręcznej edycji.
3. **Formatowanie etykiet schematu:**
   - Etykieta odcinka pokazuje w zwięzłej formie wymiar katalogowy rury, prędkość przepływu $v\ [\text{m/s}]$, całkowity spadek ciśnienia $\Delta p_{\text{całk}}$ oraz (dla stref fazowych) równoważny spadek temperatury nasycenia $\Delta T_{\text{sat}}$.

### (4) Sytuacje brzegowe i awaryjne
- Podciśnienie poniżej lokalnego ciśnienia atmosferycznego ($p_{\text{abs}} < p_{\text{atm}}$, np. głęboka próżnia na ssaniu czynników niskociśnieniowych): w jednostkach nadciśnienia wyświetlana jest poprawna wartość ujemna z czytelnym oznaczeniem podciśnienia, natomiast wprowadzenie ciśnienia odpowiadającego $p_{\text{abs}} \le 0\ \text{Pa}$ jest blokowane walidacją fizyczną.
- Lokalizacyjne separatory dziesiętne: parser wejścia w formularzach akceptuje zarówno kropkę (`12.5`), jak i przecinek (`12,5`), odrzucając wieloznaczne zapisy i ciągi nieliczbowe.

### (5) Trwałość i zależności logiczne
- Zmiana preferencji jednostek wyświetlania modyfikuje sekcję preferencji dokumentu projektu (podlega zapisowi w pliku projektu i historii zmian), natomiast zmiana $p_{\text{atm}}$ przelicza wyłącznie prezentację nadciśnienia, nie zmieniając bezwzględnych ciśnień SI już zapisanych w węzłach.

---

## 5. Moduł D: Asynchroniczny koordynator obliczeń w tle, wizualizacja diagnostyki i autozapis

### (1) Dane wejściowe i jednostki
- Niemutowalna migawka projektu wraz z bieżącym monotonicznym identyfikatorem rewizji $r \in \mathbb{Z}_{\ge 0}$.
- Czas wyciszenia szybkich serii edycji $\Delta t_{\text{debounce}} \ge 0$ (domyślnie $150\text{ ms}$) oraz interwał czasowy autozapisu pobocznego $\Delta t_{\text{auto}} > 0$ (domyślnie $60\text{ s}$).

### (2) Dane wyjściowe i gwarancje
- Brak blokowania pętli zdarzeń interfejsu podczas obliczeń termodynamicznych i iteracyjnych sieci.
- Gwarancja spójności rewizji (*brak wyścigów wątków*): na schemacie i w tabelach nigdy nie pojawi się wynik obliczeń pochodzący ze starszej rewizji dokumentu niż bieżąca rewizja edytowana przez użytkownika.
- Klasyfikacja stylu wizualnego dla każdego węzła i odcinka oraz uporządkowana lista wpisów Centrum Diagnostyki z pełnym adresem nawigacyjnym *(identyfikator strefy, typ i identyfikator elementu, nazwa problematycznego pola)*.

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Maszyna stanów koordynatora obliczeń:**
   - `Aktualny`: dostępny raport obliczeniowy wyznaczony dokładnie dla $r_{\text{wynik}} = r_{\text{bież}}$.
   - `Przeliczanie w tle`: wątek roboczy liczy migawkę $r_{\text{rob}}$; interfejs pozostaje w pełni responsywny.
   - `Odrzucenie przestarzałego wyniku`: gdy wątek roboczy kończy pracę dla $r_{\text{rob}} < r_{\text{bież}}$, jego wynik jest natychmiast odrzucany i uruchamiane jest przeliczenie dla aktualnego $r_{\text{bież}}$.
2. **Czteropoziomowa hierarchia wizualizacji na schemacie (od najwyższego priorytetu):**
   - **Poziom 4 — Alarm krytyczny (czerwony, linia ciągła pogrubiona + znacznik błędu):** błąd zbieżności lub dławienia w strefie, obecność wtórnego odparowania cieczy (*flash gas*), przekroczenie maksymalnego ciśnienia roboczego rury, brak powrotu oleju w warunkach nominalnych, przekroczenie maksymalnej prędkości lub dopuszczalnego spadku $\Delta T_{\text{sat}}$.
   - **Poziom 3 — Ostrzeżenie inżynierskie (bursztynowy, linia ciągła):** brak powrotu oleju wyłącznie przy obciążeniu częściowym, mały zapas od temperatury zamarzania glikolu, ostrzeżenia o wydłużonej dyskretyzacji lub dławieniu zaworu $K_v$.
   - **Poziom 2 — Ścieżka krytyczna bez błędów (wyrazisty kolor akcentu z obwiednią):** aktywne odcinki należące do najbardziej niekorzystnej hydraulicznie ścieżki od korzenia do liścia wyznaczonej przez diagnostykę strefy.
   - **Poziom 1 — Praca poprawna poza ścieżką krytyczną (stonowany zielony/niebieski)** oraz **Poziom 0 — Gałąź nieaktywna lub szkic przed obliczeniem (szary, linia przerywana)**.
3. **Nawigacja z Centrum Diagnostyki:**
   - Kliknięcie dowolnego alarmu lub ostrzeżenia przełącza aktywną kartę na wskazaną strefę, zaznacza docelowy węzeł lub rurę, centruje kamerę 2D na obwiedni tego elementu (z zachowaniem czytelnego powiększenia) i ustawia fokus na powiązanym polu w inspektorze właściwości.
4. **Cykl autozapisu pobocznego i odzyskiwania po awarii:**
   - Jeśli projekt ma powiązaną ścieżkę pliku i flaga niezapisanych zmian jest aktywna, a ostatni autozapis wykonano dla starszej rewizji ($r_{\text{auto}} < r_{\text{bież}}$), zapisywany jest atomowo plik poboczny **bez** zerowania flagi niezapisanych zmian w historii.
   - Przy otwieraniu pliku projektu, obok którego istnieje nowszy plik poboczny autozapisu, użytkownik otrzymuje jawny wybór: *Przywróć odzyskaną wersję roboczą* albo *Odrzuć autozapis i otwórz ostatni zapis główny*.

### (4) Sytuacje brzegowe i awaryjne
- Awaria obliczeń w jednej strefie wielostrefowego projektu (np. błędne ciśnienie zadane na tłoczeniu): pozostałe poprawne strefy zachowują pełną wizualizację wyników na swoich schematach.
- Zamknięcie okna z niezapisanymi zmianami: blokowane dialogiem potwierdzenia (*Zapisz / Odrzuć / Anuluj*); wybór *Odrzuć* czyści poboczny plik autozapisu, natomiast awaryjne przerwanie procesu zostawia plik poboczny do odzyskania.

### (5) Trwałość i zależności logiczne
- Raporty obliczeniowe i stany wizualizacji nie są zapisywane w pliku projektu — są zawsze odtwarzane deterministycznie z zapisanych danych wejściowych SI.

---

## 6. Moduł E: Automatyczne zestawienie materiałowe (BOM) z zapasem montażowym

### (1) Dane wejściowe i jednostki
- Model projektu (wybrana strefa lub wszystkie strefy projektu) oraz opcjonalny aktualny raport obliczeniowy (dostarczający masę ładunku czynnika z obliczonych gęstości roboczych).
- Współczynnik zapasu montażowego długości rur $\kappa_{\text{rury}} \in [0, 1]$ (np. $0.10$ dla $+10\%$, domyślnie $0.0$) oraz współczynnik zapasu sztuk armatury $\kappa_{\text{arm}} \in [0, 1]$ (domyślnie $0.0$).
- Flaga określająca, czy uwzględniać gałęzie o zerowym przepływie nominalnym (rezerwowe).

### (2) Dane wyjściowe i gwarancje
- Zbiorcza tabela rur pogrupowana według klucza materiałowo-wymiarowego z długością netto i brutto, masą suchą rur, pojemnością wewnętrzną oraz ładunkiem czynnika.
- Zbiorcza tabela armatury i zaworów pogrupowana z uwzględnieniem wymiaru rury macierzystej (eliminacja błędu łączenia kształtek różnych średnic w jedną pozycję magazynową!), z całkowitoliczbową liczbą sztuk netto i brutto.
- Pomocnicze zestawienie węzłowych zmian przekroju (redukcji) oraz trójników wynikających z topologii połączeń.

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Agregacja rurociągów według klucza `(identyfikator rury, materiał, etykieta wymiaru, średnica zewnętrzna, grubość ścianki, maksymalne ciśnienie)`:**
   - Długość projektowa netto i zamówieniowa brutto dla grupy odcinków $G$:
     $$L_{\text{netto}} = \sum_{e \in G} L_e \quad [\text{m}], \qquad L_{\text{brutto}} = L_{\text{netto}} \cdot (1 + \kappa_{\text{rury}}) \quad [\text{m}]$$
   - Pole przekroju ścianki oraz masa sucha rurociągu (z gęstości materiału $\rho_{\text{mat}}\ [\text{kg/m}^3]$ zapisanej w migawce rury):
     $$A_{\text{ścianki}} = \frac{\pi}{4}\left(D_{\text{zew}}^2 - D_{\text{wew}}^2\right) \quad [\text{m}^2]$$
     $$m_{\text{rury,netto}} = \rho_{\text{mat}} \cdot A_{\text{ścianki}} \cdot L_{\text{netto}} \quad [\text{kg}], \qquad m_{\text{rury,brutto}} = \rho_{\text{mat}} \cdot A_{\text{ścianki}} \cdot L_{\text{brutto}} \quad [\text{kg}]$$
   - Pojemność geometryczna wewnętrzna:
     $$V_{\text{wew}} = \sum_{e \in G} \frac{\pi}{4} D_{\text{wew},e}^2 L_e \quad [\text{m}^3]$$
2. **Agregacja armatury i zaworów według klucza `(identyfikator armatury, kategoria, nazwa, typ modelu strat, identyfikator i etykieta rury macierzystej)`:**
   - Suma sztuk projektowych netto:
     $$N_{\text{netto}} = \sum_{e \in G} n_e \in \mathbb{Z}_{\ge 0}$$
   - Całkowita liczba sztuk zamówieniowych brutto z osłoną numeryczną $\varepsilon = 10^{-12}$ chroniącą przed zawyżeniem sufitu przez niedokładność reprezentacji binarnej ułamków dziesiętnych:
     $$N_{\text{brutto}} = \begin{cases} 0 & \text{gdy } N_{\text{netto}} = 0 \\ \left\lceil N_{\text{netto}} \cdot (1 + \kappa_{\text{arm}}) - 10^{-12} \right\rceil & \text{gdy } N_{\text{netto}} > 0 \end{cases}$$
3. **Wykaz topologicznych kształtek węzłowych (sekcja informacyjna):**
   - Każdy węzeł rozgałęźny o łącznym stopniu $\deg_{\text{in}} + \deg_{\text{out}} = 3$ raportowany jest jako wymagany trójnik (rozdzielający lub łączący) z podaniem średnic przyległych rur $(D_1, D_2, D_3)$.
   - Węzły o stopniu powyżej $3$ oznaczane są jako kolektory wielogałęziowe, a węzły przelotowe łączące dwie rury o różnych średnicach ($|D_1 - D_2| > 10^{-6}\text{ m}$) — jako redukcje złączkowe $D_1 \to D_2$.

### (4) Sytuacje brzegowe i awaryjne
- Strefa w stanie szkicu (brak ważnego rozwiązania termodynamicznego): rury, masa sucha, pojemność geometryczna i sztuki armatury wyliczane są w 100% dokładnie z samej geometrii projektu, natomiast kolumna masy ładunku czynnika ma jawny status *nieobliczono* zamiast mylącego zera $0.0\text{ kg}$.
- Odrzucenie ujemnych lub przekraczających $100\%$ współczynników zapasu ($\kappa < 0$ lub $\kappa > 1$) czytelnym błędem walidacji.

### (5) Trwałość i zależności logiczne
- Moduł BOM korzysta wyłącznie z migawek rur i armatury osadzonych w projekcie (pełna samowystarczalność nawet po usunięciu elementu z lokalnego katalogu użytkownika).

---

## 7. Moduł F: Eksport wektorowy schematu oraz generator raportów inżynierskich

### (1) Dane wejściowe i jednostki
- Model projektu, preferencje jednostek wyświetlania, raport obliczeniowy oraz wygenerowane zestawienie materiałowe BOM.
- Opcje eksportu: wybór stref, motyw kolorystyczny wydruku (jasny dokumentacyjny pod drukarki biurowe), skala i rozdzielczość dla formatu rastrowego.

### (2) Dane wyjściowe i gwarancje
- Samodzielny plik wektorowy SVG schematu strefy (wiernie odwzorowujący trasy ortogonalne, symbole węzłów, kolorystykę diagnostyczną, wyróżnienie ścieżki krytycznej, etykiety nad rurami, legendę oraz tabliczkę rysunkową) generowany deterministycznie bez konieczności otwierania okna graficznego.
- Plik rastrowy PNG wyrenderowany w zadanej rozdzielczości dla dokumentacji prezentacyjnej.
- Zestaw plików tabelarycznych CSV (kodowanie UTF-8, spójne nagłówki z jednostkami w nawiasach kwadratowych) dla: tabeli węzłów, tabeli hydraulicznej odcinków oraz zestawienia BOM.
- Kompletny raport obliczeniowy w formacie gotowym do druku i zapisu PDF (samowystarczalny dokument HTML ze stylami stronicowania `@media print` oraz opcjonalny bezpośredni zapis PDF), zawierający osadzone wektorowe schematy SVG.

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Struktura raportu inżynierskiego (kolejność sekcji):**
   - Metryka projektu (nazwa, identyfikator, autor, znacznik czasu UTC wygenerowania raportu, przyjęte ciśnienie atmosferyczne $p_{\text{atm}}$ i wykaz użytych jednostek).
   - Podsumowanie wykonawcze stref (status rozwiązania, czynnik roboczy, całkowity ładunek czynnika, status kryteriów diagnostycznych).
   - Dla każdej strefy: warunki brzegowe i tryb propagacji ciśnień, podsumowanie ścieżki krytycznej, osadzony wektorowy schemat SVG strefy, pełna tabela stanów termodynamicznych w węzłach, pełna tabela hydrauliczno-chłodnicza odcinków rur oraz rejestr ostrzeżeń i alarmów.
   - Zbiorcze zestawienie materiałowe rur, armatury oraz kształtek węzłowych (BOM) z wyszczególnionym przyjętym procentem zapasu montażowego.
2. **Determinizm i bezpieczeństwo znaków w eksportach:**
   - Wszystkie nazwy własne wpisane przez użytkownika (opisy węzłów, nazwa projektu, autor) podlegają ścisłemu escapowaniu znaków specjalnych w SVG/HTML oraz ochronie przed wstrzyknięciem formuł w arkuszach CSV (prefiksowanie ciągów zaczynających się od `=`, `+`, `-`, `@` w polach tekstowych).

### (4) Sytuacje brzegowe i awaryjne
- Eksport raportu dla projektu zawierającego strefy niekompletne: raport generuje się bez awarii, wyraźnie oznaczając strefy szkicowe banerem ostrzegawczym *Strefa nieprzeliczona — dane wyłącznie geometryczne*.
- Zapis plików eksportowych realizowany jest bezpiecznie przez plik tymczasowy lub z pełną weryfikacją uprawnień zapisu do katalogu docelowego.

### (5) Trwałość i zależności logiczne
- Wszystkie generatory eksportów działają zarówno z poziomu aplikacji okienkowej, jak i z wiersza poleceń (CLI), co umożliwia automatyczną walidację regresyjną raportów w testach akceptacyjnych.

---

## 8. Architektura Modulowa GUI v2, Ergonomia CAD i Wycena BOM/OPEX

### 8.1. Uklad okna i zestaw modulow roboczych
Interfejs dziala w modelu jednego aktywnego projektu wielostrefowego z lewym pionowym przelacznikiem siedmiu modulow w jednolitej polskiej konwencji znakowej bez znakow diakrytycznych:
1. **Ekran Start:** kafelki modulow, ostatnio uzywane pliki oraz szybkie tworzenie projektu z szablonu.
2. **Siec rurowa:** glowny edytor schematu strefowego z lewa zwijana paleta elementow (parownik, sprezarka, skraplacz, trojnik, zawor/opor, rura), menu kontekstowym pod prawym przyciskiem myszy, rurami pod dowolnym katem (z przyciaganiem katowym co 45 stopni przy wcisnietym klawiszu modyfikujacym), panoramowaniem srodkowym przyciskiem myszy lub spacja, powiekszaniem kolkiem pod kursorem oraz prawym inspektorem pokazujacym parametry strefy przy braku zaznaczenia.
3. **Szybki odcinek:** dobor pojedynczej rury z dwukierunkowym przesylaniem danych z i do zaznaczonego odcinka sieci przez historie cofania.
4. **Czynnik chlodniczy:** tabela nasycenia oraz kalkulator punktu stanu z mozliwoscia ustawienia czynnika i warunkow bazowych aktywnej strefy.
5. **Armatura:** kalkulator oporow miejscowych i przelicznik wspolczynnika przeplywu na wspolczynnik oporu miejscowego oraz dlugosc rownowazna z mozliwoscia dopisania sumy oporow do zaznaczonej rury.
6. **Zestawienie BOM i Wycena:** automatyczne zestawienie dlugosci i masy rur, dlugosci otuliny, ladunku czynnika w kilogramach i tonach ekwiwalentu dwutlenku wegla oraz kosztu materialowego wedlug zewnetrznego, edytowalnego cennika jednostkowego.
7. **Analiza OPEX i dobor ekonomiczny:** porownanie dwoch sasiednich srednic rury zestawisjace roznice nakladu inwestycyjnego (rura i otulina) z rocznym kosztem energii wynikajacym ze straty temperatury nasycenia lub mocy pompowania oraz prostym czasem zwrotu nakladu.

### 8.2. Bezkolizyjne etykiety dwuliniowe i szybka naprawa alarmow
- Etykieta odcinka zawiera w pierwszym wierszu wymiar rury, predkosc i znacznik alarmu, a w drugim wierszu spadek cisnienia i spadek temperatury nasycenia; pozycja etykiety jest odsuwana prostopadle od osi rury, omija obwiednie symboli wezlow, nie wychodzi poza krawedz widoku i wspiera reczne przesuniecie przez uzytkownika.
- Dla odcinka z przekroczona predkoscia maksymalna, przekroczonym spadkiem temperatury nasycenia lub brakiem powrotu oleju wyznaczana jest rekomendacja sasiedniego wymiaru z tego samego typoszeregu materialowego wykonywana jednym kliknieciem przez stos cofania zmian.