# Modo de alineación polar diurna (`POLAR_ALIGN_MODE`)

Plan guardado para refinarlo más adelante. Todo debe poder gestionarse **desde
la GUI** (panel HTML).

## 1. Objetivo

Un modo del script que, **de día y sin capturar SER**, use el Sol como
"estrella" del método de deriva para medir el error de alineación polar y
**aconseje qué tornillo mover y hacia dónde** (y, si se puede, cuánto).

## 2. Contexto y piezas ya existentes

- El monte sigue en **RA (sidérea)**; la Dec queda fija → la deriva en Dec del
  Sol respecto a la rendija refleja el error polar (+ el propio movimiento del
  Sol en Dec).
- La métrica L/R (`_dec_offset()`) mide el offset del Sol en Dec respecto a la
  rendija. Requiere que el disco quepa en la rendija (como `center_dec`).
- La sonda de ganancia de `center_dec()` convierte el offset (normalizado) a
  arcsec.
- El resumen de deriva (commit `dcbd20d`) ya separa `Dec mount` de `Dec frame`.

## 3. Física (método de deriva; ref. canburytech.net/DriftAlign)

La **tasa** de deriva en Dec depende del ángulo horario (HA):

- Error de **azimut** → máxima tasa de deriva en Dec **cerca del meridiano**
  (HA ≈ 0).
- Error de **altitud** → máxima tasa **cerca del horizonte E/O** (HA ≈ ±6 h).

Tablas (hemisferio norte; invertir en el sur):

| Sol en… | Deriva al… | Eje polar | Mover |
| --- | --- | --- | --- |
| Meridiano (HA≈0) | N | al O de N | azimut al **E** |
| Meridiano (HA≈0) | S | al E de N | azimut al **O** |
| Horizonte **E** (HA≈18h) | N | por encima | **bajar** altitud |
| Horizonte **E** (HA≈18h) | S | por debajo | **subir** altitud |
| Horizonte **O** (HA≈6h) | N | por debajo | **subir** altitud |
| Horizonte **O** (HA≈6h) | S | por encima | **bajar** altitud |

Magnitud (tasa máxima): `offset(") ≈ tasa("/min) × 229`. Es una estimación;
lo práctico es **iterar** hasta que la deriva sea ~0.

Nota: el Sol se mueve en Dec ~1"/min por su órbita; hay que **restarlo** de la
deriva medida (o la polar buena parecería derivar).

## 4. Config nueva (entra en `CONFIG_SCHEMA` → aparece sola en la GUI)

- `POLAR_ALIGN_MODE = False` — activa el asistente en vez de la sesión.
- `SITE_LATITUDE = 0.0`, `SITE_LONGITUDE = 0.0` (grados, +E). Si son 0, se leen
  del monte (`mount.SiteLatitude`/`SiteLongitude`); si tampoco, error claro
  pidiéndolas. (MPC Z41: se resuelve por el monte o a mano; no hace falta tabla.)
- `PA_DURATION = 300` (s de observación).
- `PA_SAMPLE_SECONDS = 20` (s entre muestras).
- `PA_MIN_DRIFT_ARCSEC = 3.0` (umbral para considerar la deriva significativa).

Añadir también a `docs/nightscribe-scan.cfg.reference` (el test
`test_config_schema_matches_the_reference_file` lo exige).

## 5. Efeméride solar y ángulo horario

Nuevas funciones (baja precisión, ~0.01°):

- `ephemeris_solar_position()` → `(ra_deg, dec_deg)` del Sol para "ahora".
  Fórmulas: día juliano → longitud media, anomalía media, longitud eclíptica,
  oblicuidad → RA/Dec.
- `solar_dec_rate()` → tasa de Dec del Sol ("/min) por diferencia finita.
- `local_sidereal_time(longitude_deg)` → GMST + longitud.
- `solar_hour_angle(longitude_deg)` → LST − RA del Sol (normalizado a ±180°).
- `site_coordinates()` → (lat, lon): primero `mount.SiteLatitude/SiteLongitude`,
  luego `SITE_LATITUDE/SITE_LONGITUDE`; si faltan, lanzar error legible.

## 6. Medición (solo live view)

- Extraer la sonda de ganancia de `center_dec()` a `_dec_gain()` (reutilizable).
- `run_polar_align()`:
  1. `find_solar_limb()`; medir la ganancia (sonda corta en Dec).
  2. Muestrear `_dec_offset()` cada `PA_SAMPLE_SECONDS` durante `PA_DURATION`
     (el monte sigue en RA; no se toca Dec).
  3. Ajuste lineal del offset vs tiempo → **tasa de deriva en Dec** ("/min).
  4. Restar `solar_dec_rate()` → **deriva polar** en Dec.
- Robustez: descartar muestras sin señal; exigir un mínimo de muestras.

## 7. Consejo

- Calcular el HA del Sol.
- Según el HA y el signo de la deriva, imprimir el tornillo y la dirección
  (tablas §3), más la magnitud estimada (`×229`).
- Si el HA no es adecuado (ni meridiano ni horizonte), decir **cuándo volver**.
- Salida pensada también para la GUI (ver §9).

## 8. Integración en el script

- En `run_capture()`, si `POLAR_ALIGN_MODE`, llamar a `run_polar_align()` en vez
  de `run_sequence()`.
- Sin captura de SER. Reutiliza `FrameWatcher`, `find_solar_limb`, `_dec_offset`.
- Respetar `Ctrl+C`/abort como el resto.

## 9. GUI (requisito: todo desde el panel)

- **Campos de config**: aparecen automáticamente al añadirlos a `CONFIG_SCHEMA`
  (`/api/schema` → `render()`). Nada más que hacer para `POLAR_ALIGN_MODE`,
  `SITE_*`, `PA_*`.
- **Selector de modo**: en `renderSession()` (nightscribe-ui.html) añadir un
  control "Polar alignment" (checkbox ligado a `POLAR_ALIGN_MODE`) y, en
  `updateSessionState()`, **atenuar** los controles que no apliquen (mosaic /
  cycles / padding) cuando el modo polar esté activo.
- **Arranque/parada**: `Start` ya envía `collect()` a `/api/start` →
  `_start()` → `run_capture()`; con el branch de §8 funciona sin cambios.
- **Estado en vivo**: `state` (script) es lo que lee `/api/status` y pinta
  `refreshStatus()`. Añadir un campo (p. ej. `state["detail"]` o
  `state["pa"]`) que `run_polar_align()` vaya actualizando (muestras tomadas,
  deriva actual, HA, consejo). En la GUI, mostrar ese detalle (línea de estado o
  panel), refrescado con el `setInterval(refreshStatus, 1500)` que ya existe.
- **Persistencia**: los valores entran en el perfil/config como cualquier otro
  campo (ya funciona).

## 10. Tests

- `ephemeris_solar_position()` contra valores conocidos (RA/Dec del Sol en una
  fecha dada).
- `solar_hour_angle()` con UTC/longitud conocidos.
- Ajuste lineal de la deriva con una serie sintética → tasa correcta.
- `site_coordinates()`: monte → config → error.
- Consejo: para (HA, dirección) dados, el tornillo/dirección esperados.
- Parseo IronPython 3.4.

## 11. Limitaciones (documentar)

- Requiere que el disco quepa en la rendija; si desborda, haría falta el método
  de cuerda (fuera de alcance por ahora).
- Ignora la refracción cerca del horizonte (alineación "decente", no perfecta).
- Asume seguimiento sidéreo en RA (confirmado). Si algún día el monte sigue en
  Dec solar, el modo habría que cambiarlo.
- La magnitud `×229` es una estimación; iterar.

## 12. Cuestiones abiertas (a refinar)

- ¿El modo debe poder medir **azimut y altitud en una sola pasada** (resolviendo
  con el HA actual), o guiar al usuario a hacerlo en dos momentos (meridiano y
  horizonte)? Propuesta: hacer una pasada y, si el HA está en medio, dar consejo
  parcial + indicar cuándo volver.
- ¿Mostrar el consejo también como **texto grande** en la GUI, o basta la línea
  de estado?
- ¿Añadir un botón dedicado "Polar align" en la GUI además del checkbox?
- ¿Guardar un histórico de medidas (para ver la mejora entre iteraciones)?
- Nombre final del modo y de las constantes.

## 13. Orden de implementación (rebanadas)

1. Efeméride solar + HA + `site_coordinates()` + tests.
2. `_dec_gain()` + `run_polar_align()` (medición + consejo por consola) + tests.
3. Branch en `run_capture()` + `state` en vivo.
4. GUI: checkbox de modo + atenuado + visualización del detalle.
5. Docs (`USER_GUIDE` / `GUIA_USUARIO` / referencia de config).

## 14. Referencias

- Método de deriva: <https://canburytech.net/DriftAlign/DriftAlign_1.html>
- Commits relacionados: `39fd4db` (signo Dec), `394e67c` (calibración),
  `dcbd20d` (deriva polar limpia).
