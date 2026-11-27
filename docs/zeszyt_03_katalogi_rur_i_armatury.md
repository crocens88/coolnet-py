# ZESZYT TEMATYCZNY 03: KATALOGI RUR, MATERIAŁÓW I ARMATURY

## Zakres i zasady nadrzędne
Dokument definiuje dwuwarstwowy system katalogowy rur, materiałów konstrukcyjnych oraz armatury miejscowej, a także regułę samowystarczalności danych w pliku projektu. Wewnątrz obliczeń wszystkie wymiary geometryczne i chropowatości przechowywane są w podstawowych jednostkach SI ($\text{m}$, $\text{m}^2$, $\text{m}^3$), a limity ciśnieniowe w $\text{Pa}$. Dane normowe i modele oporów oparto na normach PN-EN 12735-1, EN 12449, PN-EN 10216-2, PN-EN 10216-5, PN-EN 10217-7, PN-EN ISO 15874, PN-EN 12201, PN-EN 60534-2-1 oraz publikacjach Crane Technical Paper No. 410 (rozdz. 2–3, Dodatek A) i I.E. Idelchik, *Handbook of Hydraulic Resistance* (rozdz. 4–6).

---

## Moduł 3.1: Architektura dwuwarstwowego katalogu i migawka projektowa (*snapshot*)

1. **Dane wejściowe i jednostki:**
   * Zapytania o dostępne materiały, typoszeregi rur i armaturę miejscową oraz definicje własnych elementów wprowadzanych przez użytkownika.
2. **Dane wyjściowe i gwarancje:**
   * Połączony widok katalogu z jawnym rozróżnieniem źródła rekordu (**element fabryczny — niemodyfikowalny** vs **element użytkownika — edytowalny**).
   * Kompletna kopia parametrów fizycznych wybranego elementu (*migawka*) przekazywana do obliczanego odcinka i zapisywana w projekcie.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * **Warstwa 1 (Baza fabryczna):** dostarczana wraz z aplikacją baza normowych materiałów, rur metrycznych i calowych oraz typowych kształtek. Aktualizacja programu nigdy nie nadpisuje bazy użytkownika.
   * **Warstwa 2 (Baza użytkownika):** osobny zbiór elementów dodanych lub sklonowanych i zmodyfikowanych przez inżyniera (np. konkretne serie zaworów producentów).
   * **Zasada migawki (*snapshot*):** przypisanie rury lub zaworu do odcinka kopiuje wszystkie parametry liczbowe ($d_z$, $e$, $d_w$, chropowatość $k$, maksymalne ciśnienie robocze $p_{\text{max}}$, typ modelu oporu i jego współczynniki) bezpośrednio do struktury projektu.
4. **Sytuacje brzegowe i awaryjne:**
   * Próba edycji lub usunięcia elementu fabrycznego jest blokowana (dopuszczalne jest wyłącznie utworzenie kopii w warstwie użytkownika).
   * Brak elementu w lokalnym katalogu użytkownika podczas otwierania cudzego projektu nie przerywa pracy — obliczenia korzystają z kopii zapisanej wewnątrz pliku projektu.
5. **Trwałość i zależności logiczne:**
   * Fizyczny rozdział zapisu bazy fabrycznej od bazy użytkownika; niezależność zapisanych projektów od późniejszych zmian w katalogach.

---

## Moduł 3.2: Materiały rurociągowe, typoszeregi wymiarowe i klasy ciśnieniowe

1. **Dane wejściowe i jednostki:**
   * **Materiał:** oznaczenie, chropowatość bezwzględna ścianki wewnętrznej $k$ ($\text{m}$, prezentowana w $\text{mm}$), gęstość tworzywa ($\text{kg/m}^3$) oraz reguły kompatybilności z grupami czynników.
   * **Rura z typoszeregu:** etykieta handlowa (metryczna lub calowa chłodnicza), średnica zewnętrzna $d_z$ ($\text{m}$), grubość ścianki $e$ ($\text{m}$), maksymalne dopuszczalne ciśnienie robocze $p_{\text{max}}$ ($\text{Pa}$, prezentowane w $\text{bar}$) w temperaturze odniesienia.
2. **Dane wyjściowe i gwarancje:**
   * Średnica wewnętrzna $d_w$ ($\text{m}$), pole przekroju przepływu $A$ ($\text{m}^2$), pojemność jednostkowa $V_1$ ($\text{m}^3/\text{m}$), chropowatość bezwzględna $k$ ($\text{m}$), chropowatość względna $\varepsilon_r = k / d_w$ (bezwymiarowa) oraz limit ciśnienia roboczego $p_{\text{max}}$ ($\text{Pa}$).
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * Zależności geometryczne przekroju kołowego:
     $$d_w = d_z - 2 \cdot e$$
     $$A = \frac{\pi \cdot d_w^2}{4}, \qquad V_1 = A \cdot 1\text{ m}, \qquad \varepsilon_r = \frac{k}{d_w}$$
   * Zakres bazy fabrycznej na start:
     * **Miedź chłodnicza Cu-DHP (PN-EN 12735-1):** zarówno szereg metryczny (np. `Cu 22x1.0 mm`), jak i szereg calowy chłodniczy od $1/4''$ do $4\,1/8''$ z dokładnymi wymiarami metrycznymi pod spodem (np. `Cu 7/8" (22.22x1.14 mm)`), $k = 1.5 \cdot 10^{-6}\text{ m}$ ($0.0015\text{ mm}$).
     * **Stop miedziowo-żelazny CuFe2P / K65 pod wysokie ciśnienia $\text{CO}_2$ (EN 12449):** szeregi na $80\text{ bar}$, $120\text{ bar}$ i $130\text{ bar}$, $k = 1.5 \cdot 10^{-6}\text{ m}$.
     * **Stal węglowa bez szwu (PN-EN 10216-2):** instalacje amoniakalne i przemysłowe, $k = 4.5 \cdot 10^{-5}\text{ m}$ ($0.045\text{ mm}$).
     * **Stal kwasoodporna / nierdzewna (PN-EN 10216-5 / 10217-7):** $k = 1.5 \cdot 10^{-5}\text{ m}$ ($0.015\text{ mm}$).
     * **Tworzywa PP-R oraz PE100 (PN-EN ISO 15874 / PN-EN 12201):** szeregi SDR dla obiegów wody lodowej i glikoli, $k = 7.0 \cdot 10^{-6}\text{ m}$ ($0.007\text{ mm}$).
4. **Sytuacje brzegowe i awaryjne:**
   * Geometria niefizyczna ($e \le 0$ lub $2 \cdot e \ge d_z$) jest odrzucana na etapie walidacji katalogu.
   * **Blokada niekompatybilności chemicznej:** połączenie miedzi (Cu-DHP) lub stopów miedzi (K65) z amoniakiem (`R717`) generuje twardy błąd bezpieczeństwa.
   * **Kontrola wytrzymałości ciśnieniowej:** przekroczenie $p > p_{\text{max}}$ dla wybranej rury zgłasza alarm przekroczenia dopuszczalnego ciśnienia roboczego.
5. **Trwałość i zależności logiczne:**
   * Przekazuje parametry przekroju do silnika hydraulicznego (Zeszyt 04) oraz pojemność jednostkową do zestawień zładu i materiałów (Etap M5).

---

## Moduł 3.3: Modele oporów miejscowych kształtek i armatury ($\zeta$, $L_{\text{eq}}$, $K_{f_T}$, $K_v$)

1. **Dane wejściowe i jednostki:**
   * Wykaz armatury i kształtek na odcinku (liczba sztuk $n_i \in \mathbb{N}_+$, wybrany model oporu i jego parametry), średnica wewnętrzna rury odcinka $d_w$ ($\text{m}$), pole przekroju $A$ ($\text{m}^2$), gęstość płynu $\rho$ ($\text{kg/m}^3$), strumień masy $\dot{m}$ ($\text{kg/s}$) oraz współczynnik tarcia liniowego w rurze $\lambda$.
2. **Dane wyjściowe i gwarancje:**
   * Jednostkowy i sumaryczny spadek ciśnienia na elementach miejscowych $\Delta p_{\text{miejsc}}$ ($\text{Pa}$) oraz efektywny współczynnik oporu miejscowego $\zeta_{\text{eff}}$ odniesiony do przekroju rury $d_w$.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   Obsługiwane są cztery równoważne modele katalogowe sprowadzane do wspólnego mianownika:
   * **Model 1 — Stały współczynnik oporu miejscowego $\zeta$:**
     $$\zeta_{\text{eff}} = \zeta_{\text{kat}}, \qquad \Delta p_i = n_i \cdot \zeta_{\text{eff}} \cdot \frac{\dot{m}^2}{2 \cdot \rho \cdot A^2}$$
   * **Model 2 — Stosunek długości równoważnej $(L_{\text{eq}} / d_w)$ lub jawna długość równoważna $L_{\text{eq}}$ ($\text{m}$):**
     $$\zeta_{\text{eff}} = \lambda \cdot \left(\frac{L_{\text{eq}}}{d_w}\right) \qquad \text{lub} \qquad \zeta_{\text{eff}} = \lambda \cdot \frac{L_{\text{eq}[\text{m}]}}{d_{w[\text{m}]}}$$
   * **Model 3 — Mnożnik tarcia w strefie pełnej turbulencji $K_{f_T}$ (metoda Crane TP-410):**
     $$\lambda_T = \frac{1}{\left[-2 \log_{10}\left(\frac{k / d_w}{3.7}\right)\right]^2}, \qquad \zeta_{\text{eff}} = K_{f_T} \cdot \lambda_T$$
   * **Model 4 — Współczynnik przepływu zaworu $K_v$ (wg PN-EN 60534-2-1, wartość katalogowa w $\text{m}^3/\text{h}$ wody o $\rho_0 = 1000\text{ kg/m}^3$ przy $\Delta p_0 = 10^5\text{ Pa}$):**
     $$\Delta p_{K_v[\text{Pa}]} = n_i \cdot \frac{1.296 \cdot 10^9 \cdot \dot{m}^2}{\rho \cdot K_v^2}, \qquad \zeta_{\text{eff}} = \frac{2.592 \cdot 10^9 \cdot A^2}{K_v^2}$$
4. **Sytuacje brzegowe i awaryjne:**
   * Dla spoczynku ($\dot{m} = 0\text{ kg/s}$) straty miejscowe we wszystkich modelach wynoszą dokładnie $0\text{ Pa}$.
   * W Modelu 3 dla rury hydraulicznie idealnie gładkiej ($k = 0\text{ m}$), gdzie $\lambda_T$ dążyłoby do zera, przyjmowana jest bezpieczna dolna granica chropowatości odniesienia $k_{\text{min}} = 10^{-7}\text{ m}$ lub przejście na bieżące $\lambda$.
   * W Modelu 4 dla przepływu gazu/pary, gdy $\Delta p_{K_v} / p_{\text{wej}} > 0.10$, system dołącza ostrzeżenie o istotnej ściśliwości czynnika w zaworze (wyjście poza zakres nieściśliwego wzoru $K_v$ wg PN-EN 60534-2-1).
5. **Trwałość i zależności logiczne:**
   * Przekazuje wyznaczone opory miejscowe do bilansu całkowitego spadku ciśnienia na odcinku w Zeszycie 04.