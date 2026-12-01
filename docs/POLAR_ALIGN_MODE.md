# Modo de alineación polar diurna (`POLAR_ALIGN_MODE`) — versión A

Plan guardado para refinarlo. Enfoque elegido: **una sola pasada** midiendo
deriva en **RA y Dec** (sin esperar a que el Sol cambie de ángulo horario).
Todo debe poder gestionarse **desde la GUI**.

## 1. Objetivo

Un modo del script que, **de día y sin capturar SER**, use el Sol para medir el
error de alineación polar y **aconseje qué tornillo mover, hacia dónde y cuánto**
(altitud y azimut), en **una sola pasada**.

## 2. Por qué una pasada (y no el método clásico)

El método clásico separa altitud y azimut midiendo la deriva en Dec en **dos**
posiciones (meridiano → azimut; horizonte E/O → altitud). Con solo el Sol no
podemos colocarlo donde queramos. Solución: medir **las dos componentes** de la
deriva (RA y Dec) en la posición actual del Sol y resolver el sistema.

## 3. Física

La deriva del Sol vista por un monte mal alineado es:

```
d = ω · (P − t) × s
```

- `P` = dirección del polo verdadero, `t` = eje polar del monte, `s` = dirección
  del Sol (unitarios), `ω` = velocidad sidérea.
- `m = P − t` es la desalineación; para errores pequeños `m = Δalt·u + Δaz·e`,
  con `u`/`e` las direcciones "arriba"/"este" en el polo (⊥ a `P`).
- Por linealidad, `d = M · (Δalt, Δaz)ᵀ`, con `M` (2×2) función de la posición
  del Sol `(H, δ)` y de la **latitud**. Se resuelve `(Δalt, Δaz) = M⁻¹ · d`.

Comprobación de magnitud (relación de tasa máxima): `offset(") ≈ tasa("/min) × 229`.

Hay que **restar el movimiento propio del Sol** (efeméride): RA ≈ 2.5"/min,
Dec ≈ 1"/min. La refracción se ignora (alineación "decente").

## 4. Config nueva (entra en `CONFIG_SCHEMA` → aparece sola en la GUI)

- `POLAR_ALIGN_MODE = False`
- `SITE_LATITUDE = 0.0`, `SITE_LONGITUDE = 0.0` (grados, +E). Si son 0, se leen
  del monte (`mount.SiteLatitude`/`SiteLongitude`); si tampoco, error claro.
  (Ahora sí son necesarias: la latitud entra en `M` y la longitud en el HA.)
- `PA_DURATION = 300` (s), `PA_SAMPLE_SECONDS = 20` (s)
- `PA_MIN_DRIFT_ARCSEC = 3.0`

Añadir a `docs/nightscribe-scan.cfg.reference` (lo exige el test de referencia).

## 5. Efeméride solar y geometría (baja precisión, ~0.01°)

- `ephemeris_solar_position()` → `(ra_deg, dec_deg)` del Sol para "ahora".
- `solar_rate()` → tasas RA/Dec del Sol ("/min) por diferencia finita.
- `local_sidereal_time(lon)`, `solar_hour_angle(lon)`.
- `site_coordinates()` → (lat, lon): monte → config → error legible.
- `build_misalignment_matrix(H, dec, lat)` → `M` (2×2) tal que `d = M·(Δalt,Δaz)`.
  Construida a partir de `u`, `e`, `s` (producto vectorial `ω (m × s)`).

## 6. Medición (solo live view)

- Extraer la sonda de ganancia de `center_dec()` a `_dec_gain()`.
- `run_polar_align()`:
  1. `find_solar_limb()`; medir la ganancia (sonda corta en Dec).
  2. Muestrear:
     - **Dec**: `_dec_offset()` (barato, frecuente).
     - **RA**: posición del limbo (`find_solar_limb`, más lento → menos muestras).
  3. Ajuste lineal → `dRA`, `dDec` ("/min).
  4. Restar `solar_rate()` → deriva polar.
- Robustez: descartar muestras sin señal; mínimo de muestras; abortable.

## 7. Consejo

- `(Δalt, Δaz) = M⁻¹ · d` → mover **altitud** y **azimut** con su magnitud.
- Iterar: repetir la pasada y ver cómo baja la deriva.

## 8. Integración en el script

- En `run_capture()`, si `POLAR_ALIGN_MODE`, llamar a `run_polar_align()`.
- Sin captura de SER. Reutiliza `FrameWatcher`, `find_solar_limb`, `_dec_offset`.

## 9. GUI (requisito: todo desde el panel)

- **Config**: campos automáticos vía `CONFIG_SCHEMA` (`/api/schema`).
- **Selector de modo**: checkbox "Polar alignment" en `renderSession()`
  (nightscribe-ui.html) + atenuado de los controles que no apliquen en
  `updateSessionState()`.
- **Start/Stop**: ya cableados (`/api/start` → `run_capture()`).
- **Estado en vivo**: `run_polar_align()` escribe en `state` (p. ej.
  `state["detail"]`) las muestras, `dRA`/`dDec` y el consejo (`Δalt`, `Δaz`);
  la GUI lo muestra con el `refreshStatus()` que ya existe.

## 10. Tests

- `ephemeris_solar_position()` contra RA/Dec conocidos.
- `solar_hour_angle()` con UTC/longitud conocidos.
- `build_misalignment_matrix` + inversión: con `(Δalt, Δaz)` sintéticos y una
  posición del Sol dada, generar `d` y recuperar `(Δalt, Δaz)`.
- Ajuste lineal de la deriva con una serie sintética.
- `site_coordinates()`: monte → config → error.
- Parseo IronPython 3.4.

## 11. Limitaciones (documentar)

- Requiere que el disco quepa en la rendija (como `center_dec`).
- Ignora la refracción cerca del horizonte.
- Asume seguimiento sidéreo en RA (confirmado).
- La deriva en RA es más ruidosa (error periódico, tasa de seguimiento): la
  estimación es gruesa → iterar.

## 12. Cuestiones abiertas (a refinar)

- Derivar/validar `M` con precisión (la referencia esconde las fórmulas en
  imágenes; se puede derivar del producto vectorial y validar contra un caso).
- Coste de la RA: cada muestra = un `find_solar_limb`. Dimensionar los tiempos.
- Condicionamiento de `M`: comprobar en qué posiciones del Sol es mal
  condicionada y avisar.
- ¿Histórico de medidas para ver la mejora entre iteraciones?
- ¿Texto grande en la GUI para el consejo, o basta la línea de estado?

## 13. Orden de implementación (rebanadas)

1. Efeméride solar + HA + `site_coordinates()` + `build_misalignment_matrix` + tests.
2. `_dec_gain()` + `run_polar_align()` (medición + consejo por consola) + tests.
3. Branch en `run_capture()` + `state` en vivo.
4. GUI: checkbox de modo + atenuado + visualización del detalle.
5. Docs (`USER_GUIDE` / `GUIA_USUARIO` / referencia de config).

## 14. Referencias

- Método de deriva: <https://canburytech.net/DriftAlign/DriftAlign_1.html>
  y ecuaciones: <https://canburytech.net/DriftAlign/Equations.html>
- Commits relacionados: `39fd4db` (signo Dec), `394e67c` (calibración),
  `dcbd20d` (deriva polar limpia).
