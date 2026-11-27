# ZESZYT TEMATYCZNY 01: SYSTEM JEDNOSTEK MIAR I WALIDACJA FIZYCZNA WEJŚCIA

## Zakres i zasady nadrzędne
Dokument definiuje pierwszą bramkę wejściową i wyjściową systemu COOLNET-PY. Wewnątrz silnika obliczeniowego obowiązują wyłącznie podstawowe jednostki układu SI. Wersja bazowa obsługuje metryczne jednostki inżynierskie i warsztatowe (jednostki imperialne przewidziano jako przyszłe rozszerzenie słownika bez zmian w silniku). Współczynniki przeliczeniowe i stałe oparto na normach ISO 80000-1 oraz ISO 2533.

---

## Moduł 1.1: Dwukierunkowy przelicznik wielkości proporcjonalnych (z zerem bezwzględnym)

1. **Dane wejściowe i jednostki:**
   * Wartość liczbowa rzeczywista, kategoria wymiarowa oraz jednostka źródłowa/docelowa:
     * **Długość i chropowatość:** $\text{m}$ *(baza SI)*, $\text{cm}$, $\text{mm}$, $\mu\text{m}$.
     * **Pole przekroju:** $\text{m}^2$ *(baza SI)*, $\text{cm}^2$, $\text{mm}^2$.
     * **Objętość:** $\text{m}^3$ *(baza SI)*, $\text{dm}^3\text{ (L)}$, $\text{cm}^3$.
     * **Strumień masy:** $\text{kg/s}$ *(baza SI)*, $\text{kg/h}$, $\text{g/s}$.
     * **Strumień objętości:** $\text{m}^3\text{/s}$ *(baza SI)*, $\text{m}^3\text{/h}$, $\text{L/s}$, $\text{L/min}$.
     * **Prędkość:** $\text{m/s}$ *(baza SI)*.
     * **Gęstość:** $\text{kg/m}^3$ *(baza SI)*, $\text{g/cm}^3$.
     * **Lepkość dynamiczna:** $\text{Pa}\cdot\text{s}$ *(baza SI)*, $\text{mPa}\cdot\text{s (cP)}$.
     * **Entalpia właściwa:** $\text{J/kg}$ *(baza SI)*, $\text{kJ/kg}$.
     * **Moc cieplna / chłodnicza:** $\text{W}$ *(baza SI)*, $\text{kW}$.
2. **Dane wyjściowe i gwarancje:**
   * Wartość przeliczona do bazy SI (na wejściu do obliczeń) lub z bazy SI na jednostkę prezentacji (na wyjściu).
   * Odwracalność przeliczenia z błędem względnym $\le 10^{-14}$.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * Przeliczanie liniowe przez dokładny współczynnik skali $k$ względem bazy SI:
     $$x_{\text{SI}} = x_{\text{wej}} \cdot k \quad \Longleftrightarrow \quad x_{\text{wyj}} = \frac{x_{\text{SI}}}{k}$$
   * Kluczowe mnożniki $k$:
     * Długość: $1\text{ cm} = 10^{-2}\text{ m}$, $1\text{ mm} = 10^{-3}\text{ m}$, $1\text{ }\mu\text{m} = 10^{-6}\text{ m}$.
     * Pole i objętość: $1\text{ cm}^2 = 10^{-4}\text{ m}^2$, $1\text{ mm}^2 = 10^{-6}\text{ m}^2$; $1\text{ L} = 10^{-3}\text{ m}^3$, $1\text{ cm}^3 = 10^{-6}\text{ m}^3$.
     * Przepływy: $1\text{ kg/h} = \frac{1}{3600}\text{ kg/s}$, $1\text{ g/s} = 10^{-3}\text{ kg/s}$; $1\text{ m}^3\text{/h} = \frac{1}{3600}\text{ m}^3\text{/s}$, $1\text{ L/s} = 10^{-3}\text{ m}^3\text{/s}$, $1\text{ L/min} = \frac{10^{-3}}{60}\text{ m}^3\text{/s}$.
     * Właściwości i moc: $1\text{ g/cm}^3 = 1000\text{ kg/m}^3$, $1\text{ mPa}\cdot\text{s} = 1\text{ cP} = 10^{-3}\text{ Pa}\cdot\text{s}$, $1\text{ kJ/kg} = 1000\text{ J/kg}$, $1\text{ kW} = 1000\text{ W}$.
4. **Sytuacje brzegowe i awaryjne:**
   * Niezgodność kategorii wymiarowych lub nieznany symbol jednostki przerywa operację błędem niezgodności wymiarowej.
   * Wartości nieliczbowe (`NaN`, $\pm\infty$) są odrzucane na wejściu.
5. **Trwałość i zależności logiczne:**
   * Moduł bezstanowy, niemodyfikowalny z poziomu użytkownika, brak zależności zewnętrznych.

---

## Moduł 1.2: Przelicznik temperatur stanu ($T$) oraz różnic temperatur ($\Delta T$)

1. **Dane wejściowe i jednostki:**
   * Wartość liczbowa, jawny typ wielkości (**temperatura punktowa stanu** albo **różnica/przyrost temperatury**) oraz jednostka ($\text{K}$ lub $^\circ\text{C}$).
2. **Dane wyjściowe i gwarancje:**
   * Temperatura stanu w $\text{K}$ lub różnica temperatur w $\text{K}$ (oraz przeliczenie odwrotne do prezentacji).
   * Gwarancja oddzielenia skali położenia od skali interwałowej (brak omyłkowego przesunięcia o $273.15$ dla przegrzania, dochłodzenia, poślizgu i $\Delta T_{\text{sat}}$).
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * **Temperatura punktowa stanu ($T$):**
     $$T_{[\text{K}]} = t_{[^\circ\text{C}]} + 273.15 \quad \Longleftrightarrow \quad t_{[^\circ\text{C}]} = T_{[\text{K}]} - 273.15$$
   * **Różnica temperatur ($\Delta T$):**
     $$\Delta T_{[\text{K}]} = \Delta t_{[^\circ\text{C}]}$$
4. **Sytuacje brzegowe i awaryjne:**
   * Temperatura stanu poniżej lub równa zeru bezwzględnemu ($T_{[\text{K}]} \le 0$, tj. $t \le -273.15^\circ\text{C}$) zgłasza twardy błąd fizyczny.
   * Różnica temperatur $\Delta T$ może przyjmować wartości dodatnie, zerowe lub ujemne zależnie od kontekstu zjawiska.
5. **Trwałość i zależności logiczne:**
   * Moduł bezstanowy; obowiązkowa bramka przed modułem termodynamiki (Zeszyt 02).

---

## Moduł 1.3: Przelicznik ciśnień absolutnych ($p_{\text{abs}}$), manometrycznych ($p_{\text{g}}$) i spadków ciśnienia ($\Delta p$)

1. **Dane wejściowe i jednostki:**
   * Wartość liczbowa, jawny tryb ciśnienia oraz lokalne ciśnienie atmosferyczne odniesienia $p_{\text{atm}}$ (domyślnie $p_{\text{atm, std}} = 101\,325\text{ Pa}$ wg ISO 2533):
     * **Ciśnienie absolutne ($p_{\text{abs}}$):** $\text{Pa(a)}$ *(baza SI)*, $\text{kPa(a)}$, $\text{MPa(a)}$, $\text{bar(a)}$.
     * **Nadciśnienie manometryczne ($p_{\text{g}}$):** $\text{Pa(g)}$, $\text{kPa(g)}$, $\text{MPa(g)}$, $\text{bar(g)}$.
     * **Spadek / różnica ciśnienia ($\Delta p$):** $\text{Pa}$ *(baza SI)*, $\text{hPa}$, $\text{mbar}$, $\text{kPa}$, $\text{MPa}$, $\text{bar}$.
2. **Dane wyjściowe i gwarancje:**
   * Dla stanu termodynamicznego zawsze **ciśnienie absolutne w $\text{Pa}$** ($p_{\text{abs}} > 0$).
   * Dla strat hydraulicznych różnica ciśnienia w $\text{Pa}$ bez przesunięcia o $p_{\text{atm}}$.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * Współczynniki skali $k_p$: $1\text{ Pa} = 1$, $1\text{ hPa} = 1\text{ mbar} = 100\text{ Pa}$, $1\text{ kPa} = 10^3\text{ Pa}$, $1\text{ bar} = 10^5\text{ Pa}$, $1\text{ MPa} = 10^6\text{ Pa}$.
   * **Tryb absolutny:** $p_{\text{abs}[\text{Pa}]} = p_{\text{wej}} \cdot k_p$.
   * **Tryb manometryczny:**
     $$p_{\text{abs}[\text{Pa}]} = p_{\text{g, wej}} \cdot k_p + p_{\text{atm}[\text{Pa}]} \quad \Longleftrightarrow \quad p_{\text{g, wyj}} = \frac{p_{\text{abs}[\text{Pa}]} - p_{\text{atm}[\text{Pa}]}}{k_p}$$
   * **Tryb różnicowy ($\Delta p$):** $\Delta p_{[\text{Pa}]} = \Delta p_{\text{wej}} \cdot k_p$.
4. **Sytuacje brzegowe i awaryjne:**
   * Niejednoznaczna jednostka ciśnienia stanu bez oznaczenia `(a)` lub `(g)` jest odrzucana błędem niejednoznaczności wejścia.
   * Podciśnienie dające $p_{\text{abs}} \le 0\text{ Pa}$ zgłasza twardy błąd fizyczny (przekroczona próżnia absolutna).
   * Ciśnienie atmosferyczne odniesienia poza zakresem $30\,000\text{ Pa} \le p_{\text{atm}} \le 115\,000\text{ Pa}$ zgłasza błąd konfiguracji środowiska.
5. **Trwałość i zależności logiczne:**
   * Przyjęte $p_{\text{atm}}$ podlega trwałemu zapisowi w pliku projektu (Etap M3), gwarantując identyczną interpretację nadciśnień na każdym stanowisku.

---

## Moduł 1.4: Stałe fizyczne, tolerancje numeryczne i bramka walidacji wejścia

1. **Dane wejściowe i jednostki:**
   * Wielkości stanu i geometrii odcinka przeliczone do podstawowych jednostek SI ($\text{Pa}, \text{K}, \text{m}, \text{kg/s}, \text{W}$).
2. **Dane wyjściowe i gwarancje:**
   * Zweryfikowany zestaw danych SI gotowy do obliczeń wraz z listą ewentualnych ostrzeżeń miękkich, albo zatrzymanie obliczeń ze zbiorczą listą wszystkich wykrytych błędów twardych.
3. **Mechanizm wewnętrzny, stałe i reguły walidacji:**
   * **Stałe i tolerancje:**
     * Przyspieszenie ziemskie: $g = 9.80665\text{ m/s}^2$.
     * Tolerancja porównań zmiennoprzecinkowych: $\varepsilon_{\text{rel}} = 10^{-12}$.
     * Próg zerowania strumienia masy: $\dot{m}_{\text{min}} = 10^{-9}\text{ kg/s}$ (wartości $0 \le \dot{m} < 10^{-9}\text{ kg/s}$ przyjmowane są jako dokładnie $0\text{ kg/s}$).
     * Tolerancja geometryczna długości: $\varepsilon_L = 10^{-6}\text{ m}$.
   * **Błędy twarde (blokujące obliczenia):**
     * Wartości `NaN` lub $\pm\infty$.
     * Ciśnienie absolutne: $p_{\text{abs}} \le 0\text{ Pa}$ lub $p_{\text{abs}} > 50 \cdot 10^6\text{ Pa}$ ($500\text{ bar(a)}$).
     * Temperatura stanu: $T < 50\text{ K}$ lub $T > 600\text{ K}$.
     * Średnica wewnętrzna rury: $d_w < 0.0005\text{ m}$ lub $d_w > 1.5\text{ m}$.
     * Długość odcinka: $L < 0\text{ m}$.
     * Sprzeczność wysokości z długością rury: $|\Delta z| > L + \varepsilon_L$.
     * Chropowatość bezwzględna: $k < 0\text{ m}$ lub $k \ge 0.5 \cdot d_w$.
     * Ujemne wielkości kierunkowe: $\dot{m} < 0\text{ kg/s}$, $\dot{Q} < 0\text{ W}$.
     * Parametry armatury: współczynnik oporu miejscowego $\zeta < 0$, współczynnik przepływu $K_v \le 0$.
   * **Ostrzeżenia miękkie (nieblokujące obliczeń):**
     * Chropowatość względna $k / d_w > 0.05$.
     * Pojedynczy odcinek o długości $L > 500\text{ m}$.
4. **Sytuacje brzegowe i awaryjne:**
   * Stan spoczynkowy ($\dot{m} = 0\text{ kg/s}$) oraz element miejscowy bez rury prostej ($L = 0\text{ m}$ przy $\Delta z = 0\text{ m}$) są stanami poprawnymi i nie powodują dzielenia przez zero w dalszych modułach.
   * Walidator sprawdza wszystkie reguły jednocześnie i zwraca pełną listę niezgodności w jednym przebiegu.
5. **Trwałość i zależności logiczne:**
   * Korzysta z Modułów 1.1–1.3 i stanowi obowiązkowy filtr przed modułami Zeszytów 02–06.