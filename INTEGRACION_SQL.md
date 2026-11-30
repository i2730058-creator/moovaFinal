# Integración SQL de MOOVA Clinic

Archivo generado: **`moova_integrado.sql`** (en la raíz del proyecto).

Es un SQL **nuevo, completo y no destructivo**. No contiene `DROP TABLE` y no
borra ni una fila: se puede importar las veces que quieras sobre `moovaclinic_db`.

```bash
mysql -u TU_USUARIO -p moovaclinic_db < moova_integrado.sql
```

También funciona desde phpMyAdmin → **Importar**.

> No guarda contraseñas ni tokens. La app sigue leyendo `DB_HOST`,
> `DB_PASSWORD`, `APISPERU_TOKEN`, `PAGOS_DEMO` y `PAGO_ADELANTO` desde
> variables de entorno.

---

## 1. Por qué parecía que la BD “no estaba vinculada”

La base tiene **32 tablas** y conviven **dos modelos**:

| Modelo | Tablas | Estado |
|---|---|---|
| **Web actual** (`main.py`) | `usuarios`, `sesiones`, `terapias`, `servicios`, `especialistas`, `pacientes`, `horarios`, `salas`, `equipos`, `citas`, `tratamientos`, `evaluaciones`, `mensajes`, `pagos` | 14 tablas. Son las que usan los paneles y la landing. |
| **Esquema anterior** | `roles`, `configuracion`, `especialidades`, `terapeutas`, `horarios_medico`, `excepciones_horario`, `historial_citas`, `notas_clinicas`, `notificaciones`, `evaluaciones_iniciales`, `pagos_legacy`, `paquetes_sesiones`, `paquete_sesiones_uso`, `rehabilitaciones`, `consentimientos`, `opiniones`, `otp_verificaciones`, `logs_auditoria` | 18 tablas. La web nueva nunca las escribió. |

Los conceptos estaban duplicados y sin llave entre sí:

- `terapias` (web) ≈ `especialidades` (legacy) ≈ `servicios` (web).
- `especialistas` (web) ≈ `terapeutas` (legacy).
- `horarios` (web) ≈ `horarios_medico` (legacy).
- `citas` (web) ≈ `historial_citas` (legacy).
- `notas_clinicas`, `notificaciones`, `pagos_legacy` y `paquete_sesiones_uso`
  apuntaban con FK a `historial_citas`, que estaba **vacía** → por eso no podían
  tener filas válidas.

---

## 2. Qué hace el script nuevo

1. **Crea si faltan** las 14 tablas de la web con sus FK y sus 6 triggers de
   reserva (especialista / sala / paciente no se pueden cruzar).
2. **Crea si faltan** las 18 tablas legacy y les agrega columnas puente:
   `terapia_id`, `especialista_id`, `cita_id`, `cita_web_id`, etc.
3. **Vincula catálogos**
   - `especialidades.terapia_id` → `terapias.id` (normaliza acentos:
     “Rehabilitacion” = “Rehabilitación”).
   - `servicios.terapia_id` → `terapias.id`.
   - `terapeutas.especialista_id` → `especialistas.id` (por `usuario_id`).
   - `terapeutas.terapia_id` → la terapia del especialista (la web manda).
4. **Completa lo que faltaba**
   - Crea el `servicio` que faltaba para **Rehabilitación** (antes solo había
     Fisioterapia y Masoterapia).
   - Crea los `terapeutas` que faltaban para los especialistas 3 y 4.
   - Agrega los roles `paciente` y `especialista` (solo existían `admin` y
     `terapeuta`).
   - Llena `historial_citas` desde `citas`.
5. **Sincronización automática** con triggers:
   - Una terapia nueva crea su especialidad y servicio equivalentes.
   - Un especialista nuevo crea su terapeuta legacy.
   - Una cita nueva/actualizada se refleja en `historial_citas`.
6. **Vistas listas para usar**
   - `v_int_citas`: cita + paciente + usuario + especialista + terapia + sala +
     servicio + pago + evaluaciones.
   - `v_int_pacientes`, `v_int_especialistas`, `v_int_pagos`,
     `v_int_historial`, `v_int_catalogo`, `v_int_agenda`.
   - `v_int_estado_tablas`: conteo de las 32 tablas.
   - `v_int_diagnostico`: registros huérfanos o pendientes.

Consultas rápidas después de importar:

```sql
SELECT * FROM v_int_estado_tablas ORDER BY filas DESC;
SELECT * FROM v_int_diagnostico WHERE n > 0;
SELECT * FROM v_int_citas ORDER BY fecha DESC, hora;
SELECT * FROM v_int_catalogo;
SELECT * FROM v_int_pagos ORDER BY creado DESC;
SELECT * FROM v_int_historial ORDER BY fecha_cita DESC;
```

---

## 3. Por qué hay tablas vacías

Estaban vacías **antes** de importar el SQL (15 de 32):

| Tabla | ¿Por qué estaba vacía? | Después del script |
|---|---|---|
| `historial_citas` | Era el “historial” del proyecto anterior; la web escribe en `citas`. | Se llena desde `citas` y se mantiene solo. |
| `horarios_medico` | Horarios del modelo `terapeutas`; la web usa `horarios`. | Queda vinculada a `especialistas`. Sigue vacía porque no se cargaron datos viejos. |
| `excepciones_horario` | Igual que arriba: nadie registró excepciones. | Vinculada a `especialistas`. |
| `notas_clinicas` | Su FK apuntaba al `historial_citas` vacío. | Ahora tiene `cita_web_id` y FK directa a `citas`. |
| `notificaciones` | Misma razón; además no hay envío de SMS/WhatsApp aún. | Vinculada a `citas`. |
| `pagos_legacy` | Misma razón; los pagos nuevos están en `pagos`. | Vinculada a `citas` como respaldo histórico. |
| `paquete_sesiones_uso` | Misma razón; no se ha vendido ningún paquete. | Vinculada a `citas`. |
| `paquetes_sesiones` | Módulo de paquetes de sesiones no está en la web actual. | Vinculado a `terapias`. Sigue vacío a propósito. |
| `rehabilitaciones` | Ficha clínica del proyecto anterior; la web usa `evaluaciones`. | Vinculada a `citas`/`especialistas`. Sigue vacía a propósito. |
| `evaluaciones_iniciales` | Formulario de evaluación inicial no está en la UI actual. | Vinculada a `especialistas`. |
| `consentimientos` | No existe flujo de consentimiento informado en la web aún. | Se deja para cuando se implemente. |
| `opiniones` | Los testimonios se quitaron de la landing a petición tuya. | Se deja vacía a propósito (ya acepta `paciente_id`/`cita_id`). |
| `otp_verificaciones` | El registro valida DNI con ApisPeru; no hay OTP. | Se deja vacía a propósito. |
| `logs_auditoria` | Auditoría no implementada en el backend actual. | Se deja vacía a propósito. |
| `mensajes` | Es de la web (formulario de contacto), pero nadie ha enviado mensajes todavía. | Se llena solo cuando alguien use “Contáctanos”. |

---

## 4. Hallazgos concretos de tus datos

- `terapias` tiene **3** filas, `servicios` tenía **2**: faltaba **Rehabilitación**
  → el script la agrega.
- `especialistas` tiene **4**, `terapeutas` tenía **2**: faltaban los usuarios 4 y 5
  → el script los agrega.
- `especialidades` guardaba `Rehabilitacion` sin tilde → se mapea con
  `terapias` = `Rehabilitación`.
- El terapeuta del usuario 3 tenía `Masoterapia`, pero el especialista de la web
  tiene `Rehabilitación`. **Se respeta la web** como fuente de verdad.
- `roles` tenía `admin` y `terapeuta`, pero `usuarios.rol` usa `especialista` y
  `paciente` → se agregan esos roles.
- Hay **4 citas confirmadas/atendidas sin pago**: son citas de demostración
  creadas antes del flujo de pagos. Es informativo, no un error de integridad.
- El pago demo existente (`DEMO-...`, `S/ 30.00`) quedó intacto y sigue marcado
  como `metodo='demo'`.

---

## 5. Estado de la prueba

El script se probó **sobre una copia de los datos reales** (tablas temporales
`zz_*`), no sobre la base en producción:

- 168 sentencias ejecutadas sin errores.
- 32 tablas, 9 vistas y los triggers creados correctamente.
- `historial_citas` quedó con 10 filas (una por cita).
- Trigger verificado: al insertar una cita nueva se crea su fila en
  `historial_citas`.
- Diagnóstico final: solo el aviso informativo de citas antiguas sin pago.
- La base real quedó sin cambios (0 objetos `zz_*`, mismos conteos que antes).

Para aplicarlo de verdad, ejecuta el import indicado al inicio. No necesitas
reiniciar el servidor; la web seguirá usando sus tablas de siempre y las vistas
quedarán disponibles para reportes.
