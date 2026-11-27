# ZESZYT TEMATYCZNY 04: SILNIK HYDRAULICZNY PRZEPŁYWU JEDNOFAZOWEGO W ODCINKU

## Zakres i zasady nadrzędne
Dokument definiuje obliczenia kinematyczne, wyznaczanie oporów liniowych i miejscowych, składową hydrostatyczną oraz dyskretyzację ekspandujących rurociągów gazowych dla pojedynczego odcinka rurociągu w jednostkach podstawowych SI. Zależności fizyczne oparto na publikacjach:
* C.F. Colebrook, *J. Inst. Civil Eng.*, Vol. 11, No. 4, 1939, s. 133–156 (równanie tarcia na s. 135),
* *VDI Heat Atlas*, wyd. 2, Springer, 2010, sekcja L1.2, s. 1057–1063,
* *Crane Technical Paper No. 410*, rozdz. 1–3 oraz Dodatek A, s. A-26,
* I.E. Idelchik, *Handbook of Hydraulic Resistance*, wyd. 3, CRC Press, 1994, rozdz. 4 (s. 159–175) i rozdz. 5 (s. 239–255).

---

## Moduł 4.1: Kinematyka przepływu jednofazowego i liczba Reynoldsa ($\text{Re}$)

1. **Dane wejściowe i jednostki:**
   * Strumień masy $\dot{m}$ ($\text{kg/s}$), średnica wewnętrzna rury $d_w$ ($\text{m}$), pole przekroju $A$ ($\text{m}^2$), gęstość płynu $\rho$ ($\text{kg/m}^3$) oraz lepkość dynamiczna $\mu$ ($\text{Pa}\cdot\text{s}$).
2. **Dane wyjściowe i gwarancje:**
   * Gęstość strumienia masy $G$ ($\text{kg/(m}^2\cdot\text{s)}$), strumień objętości $\dot{V}$ ($\text{m}^3/\text{s}$), średnia prędkość przepływu $v$ ($\text{m/s}$), ciśnienie dynamiczne $p_{\text{dyn}}$ ($\text{Pa}$), bezwymiarowa liczba Reynoldsa $\text{Re}$ oraz znacznik reżimu przepływu (**spoczynek**, **laminarny**, **przejściowy**, **turbulentny**).
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * Dla przepływu niezerowego ($\dot{m} \ge \dot{m}_{\text{min}} = 10^{-9}\text{ kg/s}$):
     $$G = \frac{\dot{m}}{A}, \qquad \dot{V} = \frac{\dot{m}}{\rho}, \qquad v = \frac{G}{\rho}, \qquad p_{\text{dyn}} = \frac{\rho \cdot v^2}{2} = \frac{G^2}{2 \cdot \rho}, \qquad \text{Re} = \frac{G \cdot d_w}{\mu}$$
   * Klasyfikacja reżimu wg *VDI Heat Atlas* (s. 1058): $\text{Re} = 0$ — spoczynek; $0 < \text{Re} \le 2300$ — laminarny; $2300 < \text{Re} < 4000$ — przejściowy; $\text{Re} \ge 4000$ — turbulentny.
4. **Sytuacje brzegowe i awaryjne:**
   * Dla $\dot{m} = 0\text{ kg/s}$ wielkości $G, \dot{V}, v, p_{\text{dyn}}, \text{Re}$ przyjmują dokładnie wartość $0$.
5. **Trwałość i zależności logiczne:**
   * Korzysta z walidacji Zeszytu 01, właściwości Zeszytu 02 i geometrii Zeszytu 03; zasila Moduły 4.2–4.5.

---

## Moduł 4.2: Ciągłe wyznaczanie współczynnika tarcia liniowego ($\lambda$)

1. **Dane wejściowe i jednostki:**
   * Liczba Reynoldsa $\text{Re} \ge 0$ oraz chropowatość względna $\varepsilon_r = k / d_w \ge 0$.
2. **Dane wyjściowe i gwarancje:**
   * Bezwymiarowy współczynnik oporu liniowego Darcy'ego-Weisbacha $\lambda \ge 0$, ciągły wraz z pierwszą pochodną ($C^1$) w całym zakresie $\text{Re} > 0$.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * **Strefa laminarna ($0 < \text{Re} \le 2300$):** prawo Hagena-Poiseuille'a $\lambda_{\text{lam}}(\text{Re}) = \frac{64}{\text{Re}}$ (dla $0 < \text{Re} < 1$ spadek liniowy liczony wprost ze wzoru $\Delta p_{\text{lin}} = \frac{32 \cdot \mu \cdot L \cdot v}{d_w^2}$ bez przepełnienia numerycznego).
   * **Strefa turbulentna ($\text{Re} \ge 4000$):** uwikłane równanie Colebrooka-White'a:
     $$\frac{1}{\sqrt{\lambda_{\text{turb}}}} = -2 \log_{10}\left(\frac{\varepsilon_r}{3.7} + \frac{2.51}{\text{Re} \cdot \sqrt{\lambda_{\text{turb}}}}\right)$$
     Rozwiązywane metodą Newtona-Raphsona względem $y = 1/\sqrt{\lambda}$ z przybliżeniem początkowym Haalanda $y_0 = -1.8 \log_{10}\left[(\varepsilon_r/3.7)^{1.11} + 6.9/\text{Re}\right]$ do zbieżności $|y_{n+1} - y_n| \le 10^{-12}$.
   * **Strefa przejściowa ($2300 < \text{Re} < 4000$):** interpolacja sześcienna Hermite'a dla $t = \frac{\text{Re} - 2300}{1700} \in (0, 1)$ przy $\Delta\text{Re} = 1700$:
     $$\lambda(t) = (2t^3 - 3t^2 + 1)\lambda_1 + (t^3 - 2t^2 + t)\Delta\text{Re}\cdot\lambda'_1 + (-2t^3 + 3t^2)\lambda_2 + (t^3 - t^2)\Delta\text{Re}\cdot\lambda'_2$$
     gdzie $\lambda_1, \lambda'_1$ pochodzą z wzoru laminarnego w $\text{Re}_1 = 2300$, a $\lambda_2, \lambda'_2$ z równania Colebrooka-White'a w $\text{Re}_2 = 4000$.
4. **Sytuacje brzegowe i awaryjne:**
   * Dla $\text{Re} = 0$ zwracane jest umowne $\lambda = 0$. Dla $\varepsilon_r = 0$ równanie przechodzi gładko we wzór dla rury hydraulicznie gładkiej.
5. **Trwałość i zależności logiczne:**
   * Moduł bezstanowy; zasila straty liniowe (Moduł 4.4) oraz opory kształtek w modelu $L_{\text{eq}}/d_w$ (Moduł 3.3).

---

## Moduł 4.3: Opory zmian przekroju (zwężki i rozszerzenia)

1. **Dane wejściowe i jednostki:**
   * Średnica wlotowa $d_1$ ($\text{m}$), średnica wylotowa $d_2$ ($\text{m}$), średnica odniesienia odcinka $d_{\text{ref}}$ ($\text{m}$) oraz kąt całkowity stożka $\theta \in (0^\circ, 180^\circ]$ ($\theta = 180^\circ$ dla nagłej zmiany przekroju).
2. **Dane wyjściowe i gwarancje:**
   * Współczynnik oporu miejscowego $\zeta_{\text{ref}} \ge 0$ odniesiony do prędkości w przekroju $d_{\text{ref}}$.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   Przy oznaczeniach $d_{\text{min}} = \min(d_1, d_2)$ oraz $\beta = \frac{d_{\text{min}}}{\max(d_1, d_2)}$ (wg *Crane TP-410*, s. A-26):
   * **Rozszerzenie ($d_1 < d_2$):** dla $\theta \le 45^\circ$: $\zeta_{\text{min}} = 2.6 \sin(\theta/2)(1 - \beta^2)^2$; dla $\theta > 45^\circ$: $\zeta_{\text{min}} = (1 - \beta^2)^2$.
   * **Zwężenie ($d_1 > d_2$):** dla $\theta \le 45^\circ$: $\zeta_{\text{min}} = 0.8 \sin(\theta/2)(1 - \beta^2)$; dla $\theta > 45^\circ$: $\zeta_{\text{min}} = 0.5 \sqrt{\sin(\theta/2)}(1 - \beta^2)$.
   * **Przeliczenie na przekrój odniesienia:** $\zeta_{\text{ref}} = \zeta_{\text{min}} \cdot \left(\frac{d_{\text{ref}}}{d_{\text{min}}}\right)^4$.
4. **Sytuacje brzegowe i awaryjne:**
   * Dla $|d_1 - d_2| \le 10^{-6}\text{ m}$ zwracane jest $\zeta_{\text{ref}} = 0$.
5. **Trwałość i zależności logiczne:**
   * Zasila sumę strat miejscowych odcinka (Moduł 4.4) oraz węzły redukcyjne sieci w Etapie M3.

---

## Moduł 4.4: Bilans strat na odcinku elementarnym i hydrostatyka

1. **Dane wejściowe i jednostki:**
   * Długość $L$ ($\text{m}$), średnica wewnętrzna $d_w$ ($\text{m}$), zmiana wysokości $\Delta z = z_{\text{wyj}} - z_{\text{wej}}$ ($\text{m}$), strumień masy $\dot{m}$ ($\text{kg/s}$), gęstość $\rho$ ($\text{kg/m}^3$), lepkość $\mu$ ($\text{Pa}\cdot\text{s}$), współczynnik $\lambda$ oraz opory miejscowe z Modułów 3.3 i 4.3.
2. **Dane wyjściowe i gwarancje:**
   * Składowe w $\text{Pa}$: strata liniowa $\Delta p_{\text{lin}} \ge 0$, strata miejscowa $\Delta p_{\text{loc}} \ge 0$, całkowita strata tarciowa $\Delta p_{\text{f}} = \Delta p_{\text{lin}} + \Delta p_{\text{loc}}$, składowa hydrostatyczna $\Delta p_{\text{stat}}$, całkowita zmiana ciśnienia $\Delta p_{\text{tot}}$ oraz jednostkowy spadek tarciowy $R = \Delta p_{\text{f}} / L$ ($\text{Pa/m}$ dla $L > 0$).
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   $$\Delta p_{\text{lin}} = \lambda \cdot \frac{L}{d_w} \cdot \frac{\rho v^2}{2}, \qquad \Delta p_{\text{loc}} = \left(\sum_i n_i \zeta_{\text{eff, }i}\right) \frac{\rho v^2}{2}, \qquad \Delta p_{\text{stat}} = \rho \cdot g \cdot \Delta z$$
   $$\Delta p_{\text{tot}} = \Delta p_{\text{lin}} + \Delta p_{\text{loc}} + \Delta p_{\text{stat}}, \qquad p_{\text{wyj}} = p_{\text{wej}} - \Delta p_{\text{tot}}$$
   Konwencja znaków: $\Delta z > 0$ oznacza przepływ w górę ($\Delta p_{\text{stat}} > 0$ obniża ciśnienie wylotowe); $\Delta z < 0$ oznacza spływ w dół ($\Delta p_{\text{stat}} < 0$ podnosi ciśnienie wylotowe).
4. **Sytuacje brzegowe i awaryjne:**
   * Odzysk hydrostatyczny przewyższający tarcie w pionie opadającym daje $\Delta p_{\text{tot}} < 0$ ($p_{\text{wyj}} > p_{\text{wej}}$), co jest stanem fizycznie poprawnym.
   * Spadek $p_{\text{wyj}}$ poniżej dolnej granicy stosowalności czynnika przerywa obliczenia błędem zdławienia ciśnienia.
5. **Trwałość i zależności logiczne:**
   * Podstawowy krok obliczeniowy pojedynczego segmentu dla Modułu 4.5.

---

## Moduł 4.5: Dyskretyzacja długich rurociągów gazowych i kierunek obliczeń

1. **Dane wejściowe i jednostki:**
   * Dane geometryczne i materiałowe odcinka, czynnik oraz warunki brzegowe w jednym z dwóch trybów:
     * **Tryb współbieżny (znany wlot):** zadane $(p_{\text{wej}}, T_{\text{wej}} / h_{\text{wej}})$, szukane parametry wylotu.
     * **Tryb przeciwbieżny (znany wylot):** zadane $(p_{\text{wyj}}, T_{\text{wyj}} / h_{\text{wyj}})$, szukane wymagane parametry wlotu.
2. **Dane wyjściowe i gwarancje:**
   * Pełne stany termodynamiczne i prędkości na wlocie i wylocie ($v_{\text{wej}}, v_{\text{wyj}}, v_{\text{max}}$), strata przyspieszenia strugi $\Delta p_{\text{acc}}$ ($\text{Pa}$) oraz sumaryczne $\Delta p_{\text{tot}}$ ($\text{Pa}$).
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * Założenie przemiany adiabatycznej (izentalpowej $h = \text{const}$ wzdłuż zaizolowanej rury).
   * Dla cieczy lub gdy $|\Delta p_{\text{tot, 1}}| / p_{\text{ref}} \le 0.02$: obliczenie jednoetapowe na średnich właściwościach końca i początku odcinka.
   * Dla par, gazów i stanów nadkrytycznych przy $|\Delta p_{\text{tot, 1}}| / p_{\text{ref}} > 0.02$: automatyczny podział na $N = \min\left(100, \max\left(5, \lceil |\Delta p_{\text{tot, 1}}| / (0.01 \cdot p_{\text{ref}}) \rceil\right)\right)$ równych segmentów z uwzględnieniem składowej przyspieszenia w każdym segmencie:
     $$\Delta p_{\text{acc, }k} = G^2 \cdot \left(\frac{1}{\rho_{k\text{, wyj}}} - \frac{1}{\rho_{k\text{, wej}}}\right)$$
   * Tryb przeciwbieżny (znany wylot) rozwiązywany jest metodą siecznych dla warunku $p_{\text{wyj, obl}}(p_{\text{wej}}) - p_{\text{wyj, zad}} = 0$ z tolerancją $\le 0.1\text{ Pa}$.
4. **Sytuacje brzegowe i awaryjne:**
   * Przekroczenie $0.8$ prędkości dźwięku (liczba Macha $\text{Ma} > 0.8$) lub utrata zbieżności wskutek spadku ciśnienia zgłasza błąd zdławienia akustycznego (zbyt mała średnica rury).
   * Przekroczenie linii wrzenia cieczy ($h_{\text{wej}} > h_L(p_k)$) zatrzymuje model jednofazowy ze znacznikiem wtórnego odparowania (*flash gas*).
5. **Trwałość i zależności logiczne:**
   * Integruje Zeszyty 01–04 w kompletny silnik pojedynczego odcinka dla interfejsu CLI w Etapie M1.