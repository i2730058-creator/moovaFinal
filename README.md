# MOOVA Clinic

Sistema de gestión para un centro de rehabilitación: landing pública, reserva de
citas, agenda por especialista, historia clínica, evaluaciones, tratamientos,
salas/equipos, catálogo de terapias y cobros (reales o de demostración).

Es un **monolito**: un solo proceso de FastAPI sirve el frontend estático y
toda la API. No hay microservicios, ni colas, ni comunicación interna por red.
La persistencia es **MariaDB/MySQL** (`moovaclinic_db`) y hay un **fallback a
SQLite** (`moova.db`) cuando no se define `DB_HOST`.

---

## Arquitectura

```
                 ┌─────────────────────────────────────────┐
                 │ Navegador                               │
                 │ static/*.html + CSS/JS (fetch a /api)   │
                 └────────────────────┬────────────────────┘
                                      │ HTTP/JSON + Bearer token
                 ┌────────────────────▼────────────────────┐
                 │ Un proceso FastAPI (main.py)            │
                 │  - rutas /api/...                       │
                 │  - StaticFiles en /  y  /imagenes       │
                 └───────────┬───────────────┬─────────────┘
                             │               │
              ┌──────────────▼──────┐  ┌──────▼──────────────┐
              │ Capa de negocio      │  │ payments.py          │
              │ auth, roles, citas,  │  │ Yape / Plin / Niubiz │
              │ historias, admin     │  │ + modo demo          │
              └──────────────┬──────┘  └──────┬──────────────┘
                             │               │
              ┌──────────────▼───────────────▼──────┐
              │ MariaDB/MySQL `moovaclinic_db`       │
              │ o SQLite `moova.db` si no hay DB_HOST│
              └──────────────────────────────────────┘
```

Todo se valida en servidor con modelos Pydantic y se ejecuta con consultas
parametrizadas. La autorización se resuelve con dependencias (`user()` y
`need("admin")`, `need("paciente")`, `need("especialista")`) antes de tocar la
base de datos.

`payments.py` es el único módulo de integración externa: contiene los clientes
reales de Yape, Plin y Niubiz y las utilidades del modo demo. Nunca marca un
pago como aprobado si el proveedor no lo confirmó.

---

## Requisitos

- Python 3 (ejecutado con Python 3.13 durante el desarrollo).
- MariaDB/MySQL (probado con MariaDB 11.4.13) **o** SQLite incluido en Python.
- Dependencias de `requirements.txt`: `fastapi`, `uvicorn`, `pymysql`, `requests`.

No se necesita Docker para desarrollar. Para producción basta un servicio que
ejecute el `Procfile`.

---

## Puesta en marcha

### 1. Dependencias

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows
source .venv/bin/activate     # Linux/Mac
pip install -r requirements.txt
```

### 2. Base de datos

Si existe `DB_HOST`, la app usa MySQL/MariaDB; si no, usa `moova.db` en la
raíz del proyecto. En el arranque se ejecuta `MYSQL_SCHEMA` (o `SCHEMA` en
SQLite), se crean los triggers de ocupación y se llama a `migrar_pagos()`.

Para una base ya existente, importa primero el SQL no destructivo:

```bash
mysql -u TU_USUARIO -p moovaclinic_db < moova_integrado.sql
```

> **No importes `moova_mysql.sql` sobre datos reales**: incluye
> `DROP TABLE IF EXISTS` y reemplaza las tablas. Es solo para crear una base
> desde cero o en un entorno desechable.

`moova_integrado.sql` es idempotente: no borra filas, agrega columnas puente,
vincula el esquema web con las tablas anteriores (`especialidades`,
`terapeutas`, `horarios_medico`, `historial_citas`, `pagos_legacy`, ...),
crea 9 vistas `v_int_*` y dispara la sincronización de catálogos. El detalle
está en [INTEGRACION_SQL.md](INTEGRACION_SQL.md).

### 3. Variables de entorno

Copia `.env.example` a `.env` y completa los valores. **Nunca subas `.env`**:
está en `.gitignore`, junto con `.env.*` (excepto `.env.example`).

Variables principales:

| Variable | Para qué |
|---|---|
| `DB_HOST` | Si está definida, activa MariaDB/MySQL. Si falta, se usa SQLite. |
| `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Conexión MySQL/MariaDB. |
| `DB_PATH` | Archivo SQLite cuando no hay `DB_HOST` (por defecto `moova.db`). |
| `APISPERU_TOKEN` | Token de ApisPeru, **solo en el backend**, para autocompletar nombre desde DNI. |
| `ADMIN_PASSWORD` | Contraseña del administrador inicial si la base está vacía. |
| `SEED_DOCTOR_PASSWORD`, `SEED_PACIENTE_PASSWORD` | Contraseñas iniciales de las cuentas demo de especialista/paciente. |
| `SEED_DEMO` | `1` (por defecto) crea datos de ejemplo si no hay usuarios. Poner `0` para no sembrar. |
| `PAGOS_DEMO` | `1` habilita el QR de prueba; `0` lo desactiva. |
| `PAGO_ADELANTO` | Fracción del total a pagar por adelantado (ej. `0.5` = 50%). |
| `PAYMENTS_WEBHOOK_SECRET` | Secreto HMAC para validar webhooks de Yape/Plin. |
| `YAPE_*`, `PLIN_*`, `NIUBIZ_*` | Credenciales de pasarelas reales, descritas en [PAYMENTS.md](PAYMENTS.md). |
| `APP_ENV` | `production` activa HSTS; en desarrollo déjalo en `development`. |
| `TRUST_PROXY` | `1` solo detrás de un proxy de confianza; usa el primer `X-Forwarded-For`. |
| `DOCS_ENABLED` | `1` expone `/docs` y `/openapi.json`, siempre con token de administrador. |
| `LOGIN_MAX_INTENTOS`, `LOGIN_VENTANA_MIN`, `LOGIN_BLOQUEO_MIN` | Límite de login por IP y correo (5 intentos/10 min, bloqueo 15 min por defecto). |
| `PAGOS_VENCIDOS_ENABLED`, `PAGO_VENCIMIENTO_HORAS` | Job de pagos impagos y plazo antes de marcarlos `vencido`. |
| `PAGO_VENCIDO_CANCELA_CONFIRMADAS` | `1` también libera citas `confirmada` impagas (por defecto solo `pendiente`). |
| `PAGOS_VENCIDOS_INTERVALO_MIN` | Cada cuántos minutos corre el job de pagos vencidos (60 por defecto). |
| `RECORDATORIOS_ENABLED`, `RECORDATORIO_HORA` | Recordatorios SMS de las citas de mañana (apagados sin token TextBee). |
| `RECORDATORIO_INTERVALO_MIN` | Cada cuántos minutos el scheduler revisa recordatorios pendientes. |
| `SMS_TERAPEUTA_ENABLED` | Envía SMS al terapeuta al reprogramar o cancelar una cita. |
| `TEXTBEE_API_KEY`, `TEXTBEE_DEVICE_ID`, `TEXTBEE_API_URL` | Credenciales del proveedor SMS. |
| `SMS_DRY_RUN` | `1` simula los SMS sin llamar a TextBee (tests). |
| `RIESGO_DIAS_UMBRAL`, `RIESGO_AUSENCIAS_UMBRAL` | Umbrales del reporte de riesgo de fuga (30 días / 2 inasistencias). |
| `DISABLE_SCHEDULER` | `1` desactiva los hilos de fondo; los tests lo usan siempre. |

Ejemplo en PowerShell:

```powershell
$env:DB_HOST="mysql-moovaclinic.alwaysdata.net"
$env:DB_NAME="moovaclinic_db"
$env:DB_USER="moovaclinic"
$env:DB_PASSWORD="..."
$env:DB_PORT="3306"
$env:APISPERU_TOKEN="..."
$env:PAGOS_DEMO="1"
$env:PAGO_ADELANTO="0.5"
$env:ADMIN_PASSWORD="una-clave-larga-y-unica"
$env:APP_ENV="development"
$env:RECORDATORIOS_ENABLED="0"
$env:TEXTBEE_API_KEY=""
$env:TEXTBEE_DEVICE_ID=""
uvicorn main:app --reload
```

### 4. Arrancar

```bash
uvicorn main:app --reload
```

La app queda en <http://localhost:8000> por defecto (o en el puerto que
indique `$PORT` en producción). El `Procfile` ya contiene:

```
web: uvicorn main:app --host 0.0.0.0 --port $PORT
```

---

## Roles y cuentas

La autoridad para el acceso es `usuarios.rol`, con tres valores:

| Rol | Cómo se crea | Acceso |
|---|---|---|
| `admin` | Otro admin, en **Administradores → Agregar**, o por `ADMIN_PASSWORD` en el seed inicial. | Panel completo. |
| `especialista` | Admin, en **Especialistas → Agregar**. | Agenda, pacientes asignados, tratamientos, historial propio. |
| `paciente` | Registro público o admin, en **Pacientes → Agregar**. | Mis citas, tratamiento, historial y mis datos. |

El registro público (**Crea tu cuenta**) solo crea pacientes: pide DNI (8
dígitos), consulta ApisPeru y rellena el nombre automáticamente. El backend
**ignora el nombre que envíe el navegador** y usa siempre el de ApisPeru.
Si el token falta o falla, el formulario lo indica y no inventa datos.

Cuentas de ejemplo cuando la base está vacía (`SEED_DEMO=1`):

| Correo | Rol |
|---|---|
| `admin@moova.pe` | Administrador |
| `dra.quispe@moova.pe` | Especialista |
| `paciente@moova.pe` | Paciente |

El seed no contiene contraseñas fijas: toma `ADMIN_PASSWORD`,
`SEED_DOCTOR_PASSWORD` y `SEED_PACIENTE_PASSWORD`. Si alguna falta, genera una
contraseña temporal aleatoria y la imprime una sola vez en la consola del
servidor. Cámbiala desde **Mi cuenta** después del primer acceso.
`moova_mysql.sql` inserta las cuentas demo con el hash inválido `!`, por lo que
no permiten iniciar sesión hasta que se les asigne una contraseña.

El perfil del paciente es de solo lectura para nombre, DNI, correo, teléfono y
nacimiento: solo puede cambiar su **dirección** y su **contraseña**. Cualquier
intento de enviar otros campos a `/api/yo` es ignorado por el servidor.

### Crear más administradores

El panel admin tiene una pestaña **Administradores** con:

- `GET/POST /api/admin/admins` para listar/crear.
- `PUT /api/admin/admins/{id}` para editar.
- `DELETE /api/admin/admins/{id}` (ruta genérica `/api/admin/{tipo}/{id}`) para desactivar.

No se puede desactivar la propia cuenta ni dejar menos de un administrador
activo. Crear 2 o 3 administradores se hace desde esa pestaña.

---

## Páginas y frontend

El frontend es estático y se sirve desde `static/`. Cada rol tiene su propio
HTML y su propio archivo de pestañas:

| Página | Quién la usa | Pestañas |
|---|---|---|
| `static/index.html` | Público | Servicios, Profesionales, Instalaciones, Beneficios, Ubicación, Preguntas, Contacto. |
| `static/paciente.html` | Paciente | Mis citas, Tratamiento, Historial, Mis datos. |
| `static/especialista.html` | Especialista | Citas de hoy, Agenda, Pacientes, Tratamientos, Historial, Mi cuenta. |
| `static/admin.html` | Administrador | Resumen, Citas, Pacientes, Especialistas, Administradores, Horarios, Tratamientos, Salas y equipos, Terapias y precios, Mensajes, Auditoría, Riesgo de fuga, Mi cuenta. |

Archivos compartidos:

- `core.js`: sesión (`S.token` en `localStorage`), helper `api()`, modal de
  login/registro, lógica de DNI, utilidades y navegación.
- `panel.js`: layout del panel, tablas, reserva, historiales y formularios.
  Para agregar una pestaña basta una entrada `[id, etiqueta, función]` en el
  arreglo `TABS` del rol.
- `pagos.js`: modal de pago y flujo del QR de prueba.
- `landing.js`: comportamiento de la landing.
- `css/landing.css` y `css/panel.css`: estilos.

Las imágenes del banner y del logo se sirven desde `/imagenes/`
(`Banner médico Moova Clinic.png` y `clinic_nuevoantiguo1.png`).
La landing no muestra testimonios; la ubicación incluye dirección y mapa de
Google Maps sin clave de API.

---

## API HTTP

Todas las rutas están bajo `/api`. Las que requieren sesión esperan la
cabecera `Authorization: Bearer <token>` devuelta por `/api/login`.
El token se guarda en `sesiones` y caduca a los 7 días.

### Público y sesión

| Método | Ruta | Uso |
|---|---|---|
| GET | `/api/publico` | Catálogo público: terapias, servicios, especialistas, salas, equipos. |
| POST | `/api/contacto` | Guarda un mensaje en `mensajes`. |
| GET | `/api/dni/{dni}` | Proxy de ApisPeru; el token nunca llega al navegador. |
| POST | `/api/registro` | Crea un paciente; el nombre se toma de ApisPeru. |
| POST | `/api/login` | Devuelve un token Bearer. |
| POST | `/api/logout` | Borra el token de la sesión. |
| GET | `/api/yo` | Datos del usuario autenticado. |
| PUT | `/api/yo/direccion` | Dirección del paciente. |
| PUT | `/api/yo/password` | Cambio de contraseña del paciente. |
| PUT | `/api/yo` | Datos editables según rol. |
| GET | `/docs`, `/redoc`, `/openapi.json` | Documentación interactiva, solo con token de administrador (`Authorization` o `?token=`). |

### Citas

| Método | Ruta | Uso |
|---|---|---|
| GET | `/api/slots` | Horas libres de un especialista en una fecha (`ignorar` permite reprogramar). |
| GET | `/api/citas` | Citas visibles según rol. |
| POST | `/api/citas` | Reserva (paciente o admin). |
| PATCH | `/api/citas/{id}` | Modificar fecha/hora, motivo o estado. |
| DELETE | `/api/citas/{id}` | Eliminación definitiva (solo admin). |

Los índices únicos y los triggers impiden que un mismo especialista, sala o
paciente tenga dos citas activas a la misma hora. Al cancelar, el horario se
libera.

### Pagos

| Método | Ruta | Uso |
|---|---|---|
| GET | `/api/pagos/metodos` | Métodos disponibles y si están configurados. |
| POST | `/api/pagos/iniciar` | Crea un cobro real (Yape/Plin) o sesión Niubiz. |
| POST | `/api/pagos/tarjeta/cobrar` | Autoriza con `card_token` del SDK de Niubiz. |
| POST | `/api/pagos/demo/iniciar` | Calcula adelanto y QR de prueba; **no escribe en BD**. |
| POST | `/api/pagos/demo/confirmar` | Crea cita + pago demo en una sola transacción. |
| POST | `/api/pagos/{id}/verificar` | Consulta el estado al proveedor real. |
| GET | `/api/pagos/{id}` | Estado de un pago propio. |
| POST | `/api/pagos/webhook/{proveedor}` | Webhook de Yape/Plin con firma HMAC. |

### Historia clínica

| Método | Ruta | Uso |
|---|---|---|
| GET | `/api/pacientes` | Pacientes visibles para admin o especialista. |
| GET | `/api/historial` | Historial del paciente autenticado. |
| GET | `/api/especialista/historial` | Citas, evaluaciones y tratamientos propios. |
| GET | `/api/pacientes/{pid}/historial` | Historia de un paciente (admin o su especialista). |
| POST | `/api/evaluaciones` | Registra evaluación y marca la cita como atendida. |
| GET/POST | `/api/tratamientos` | Listar/crear tratamientos. |
| PUT/DELETE | `/api/tratamientos/{id}` | Editar/eliminar tratamiento. |

### Administración

| Método | Ruta | Uso |
|---|---|---|
| GET/POST | `/api/admin/pacientes` | Listar/crear pacientes. |
| GET/POST | `/api/admin/especialistas` | Listar/crear especialistas. |
| GET/POST | `/api/admin/admins` | Listar/crear administradores. |
| PUT | `/api/admin/admins/{id}` | Editar administrador. |
| PUT | `/api/admin/pacientes/{id}` | Editar paciente. |
| PUT | `/api/admin/especialistas/{id}` | Editar especialista. |
| DELETE | `/api/admin/{tipo}/{id}` | Desactivar personas o borrar catálogos. |
| GET | `/api/admin/stats` | Resumen: citas, pacientes, especialistas, estados. |
| GET | `/api/admin/ocupacion` | Ocupación de salas por fecha. |
| POST | `/api/admin/pagos/vencidos/ejecutar` | Ejecuta manualmente la liberación de pagos vencidos. |
| POST | `/api/admin/recordatorios/ejecutar` | Envía ahora los recordatorios SMS pendientes (`force=1` por defecto). |
| GET | `/api/admin/auditoria` | Consulta paginada de `logs_auditoria` con filtros `accion`, `usuario_id`, `q`, `desde`, `hasta`. |
| GET | `/api/admin/auditoria/acciones` | Acciones registradas y su frecuencia. |
| GET | `/api/admin/riesgo` | Pacientes inactivos o con inasistencias (`dias`, `ausencias`). |
| GET/POST/PUT | `/api/admin/{r}` | CRUD genérico de `terapias`, `servicios`, `salas`, `equipos`, `horarios`, `mensajes`. |

---

## Seguridad

- **Contraseñas**: PBKDF2-SHA256 con sal aleatoria y 100 000 iteraciones
  (`hp()` en `main.py`). Nunca se guardan en texto plano.
- **Sesiones**: token aleatorio de 32 bytes en `sesiones`, válido 7 días;
  se elimina en `/api/logout`.
- **Permisos por rol**: cada endpoint sensible usa `need(...)`. Un paciente no
  puede ver el historial de otro ni administrar catálogos.
- **Datos del paciente blindados**: el backend ignora cambios de nombre, DNI,
  teléfono y nacimiento enviados por el cliente.
- **ApisPeru**: el token se lee de `APISPERU_TOKEN` en el servidor; el proxy
  `/api/dni/{dni}` solo devuelve nombre y apellidos, y cachea el resultado.
- **Validación**: Pydantic valida formats de correo, DNI, fechas, horas y
  longitudes antes de ejecutar SQL.
- **SQL parametrizado**: no se concatenan valores del usuario en las consultas.
- **Webhooks**: `PAYMENTS_WEBHOOK_SECRET` + HMAC-SHA256 en la cabecera
  `X-MOOVA-SIGNATURE`; sin secreto responde 503 y con firma inválida 401.
- **Modo demo aislado**: `PAGOS_DEMO=1` solo debe usarse en pruebas. Los pagos
  se guardan con `metodo='demo'` y `estado='pagado'`, nunca como cobro real.
- **Cabeceras de seguridad**: `X-Content-Type-Options`, `X-Frame-Options`,
  `Referrer-Policy` y `Permissions-Policy` en todas las respuestas. HSTS solo
  cuando `APP_ENV=production`.
- **Documentación protegida**: `/docs`, `/redoc` y `/openapi.json` están
  desactivados en FastAPI y se reexponen con un endpoint propio que exige token
  de administrador. También se pueden apagar con `DOCS_ENABLED=0`.
- **Límite de login**: 5 fallos por IP y por correo en 10 minutos; el sexto
  responde `429` y bloquea 15 minutos. El contador vive en memoria del proceso.
- **Auditoría**: `logs_auditoria` registra login/fallo/bloqueo, citas, pagos,
  cambios de precio, evaluaciones, notificaciones SMS y avisos al terapeuta.

Limitación actual: el rate limit es por proceso (no compartido entre varias
instancias) y no se incluye `Content-Security-Policy`. Si se despliega en
varias réplicas, mueve el contador a Redis o a la base de datos y añade CSP en
el proxy.

---

## Pagos

El precio se toma de `terapias.precio` y se edita en
**Panel admin → Terapias y precios**.

### Proveedores reales

Yape, Plin y Niubiz están implementados en `payments.py`. Los clientes
consultan la API del proveedor y **nunca simulan éxito**: si faltan credenciales
se lanza `PaymentNotConfigured` y la UI muestra «No configurado». Solo se
marca `pagos.estado='pagado'` y `citas.estado='confirmada'` cuando el proveedor
confirma por API o por webhook. La tarjeta usa el flujo PCI-DSS de Niubiz: el
navegador genera el `card_token` con el SDK y los datos de tarjeta no tocan el
servidor.

### Modo demo

Con `PAGOS_DEMO=1`:

1. `/api/pagos/demo/iniciar` calcula el adelanto (`PAGO_ADELANTO`, 0.5 por
   defecto = 50%) y devuelve un QR de prueba y una referencia `DEMO-...`.
   **No crea ni la cita ni el pago.**
2. El paciente ve el importe, por ejemplo `S/ 30.00` de `S/ 60.00`.
3. Solo al pulsar **Confirmar pago realizado** se llama a
   `/api/pagos/demo/confirmar`, que inserta cita y pago en una transacción:
   cita `confirmada`, pago `metodo='demo'`, `estado='pagado'`.
4. Cerrar el modal, cancelar o pulsar Escape **no deja ninguna cita**.

Este modo existe para probar el flujo sin contratos. Se apaga con
`PAGOS_DEMO=0`. Los pagos demo se distinguen de los reales por `metodo`.

### Webhook

URL: `https://<dominio>/api/pagos/webhook/yape` (o `/plin`). La firma se calcula
como HMAC-SHA256 del cuerpo con `PAYMENTS_WEBHOOK_SECRET` y se envía en
`X-MOOVA-SIGNATURE`. Solo se aceptan estados `pagado`, `paid` o `confirmed`.

---

## Jobs, SMS y riesgo de fuga

### Pagos vencidos

Un pago real creado con `/api/pagos/iniciar` queda `pendiente`. El job
`liberar_pagos_vencidos()` lo pasa a `vencido` cuando supera
`PAGO_VENCIMIENTO_HORAS` (24 por defecto) y libera la cita si sigue
`pendiente`; con `PAGO_VENCIDO_CANCELA_CONFIRMADAS=1` también libera las
`confirmada`. Corre cada `PAGOS_VENCIDOS_INTERVALO_MIN` minutos y se puede
forzar desde **Auditoría** o con `POST /api/admin/pagos/vencidos/ejecutar`.
Se desactiva con `PAGOS_VENCIDOS_ENABLED=0`.

Si el proveedor confirma un pago ya vencido, la cita se reactiva solo cuando
el horario sigue libre; si ya fue ocupado, el pago queda `pagado` y la
incidencia se registra como `pago_tardio_sin_cupo` en `logs_auditoria`.

### Recordatorios SMS

`enviar_recordatorios()` busca citas `pendiente`/`confirmada` de mañana y envía
un SMS de TextBee una sola vez por cita. Deja constancia en
`citas.recordatorio_enviado`, `citas.recordatorio_enviado_en`,
`citas.recordatorio_error`, en `notificaciones` y en `logs_auditoria`.

- Requiere `TEXTBEE_API_KEY` y `TEXTBEE_DEVICE_ID`; sin ellos el scheduler no
  arranca aunque `RECORDATORIOS_ENABLED=1`.
- `RECORDATORIO_HORA` (18:00 por defecto) define desde qué hora se envía.
- `SMS_DRY_RUN=1` simula el envío y sirve para pruebas.
- Disparo manual: `POST /api/admin/recordatorios/ejecutar` o el botón de la
  pestaña **Auditoría**.

### Aviso al terapeuta

Al reprogramar o cancelar una cita se envía un SMS al `usuarios.telefono` del
especialista. El campo se edita en **Especialistas → Editar → Teléfono (SMS)**.
El resultado se guarda como `sms_terapeuta_enviado`, `sms_terapeuta_fallido` o
`sms_terapeuta_omitido` en `logs_auditoria`. Se apaga con
`SMS_TERAPEUTA_ENABLED=0`.

### Riesgo de fuga

`GET /api/admin/riesgo` y la pestaña **Riesgo de fuga** listan pacientes
activos con:

- última asistencia hace más de `RIESGO_DIAS_UMBRAL` días (30), o
- `RIESGO_AUSENCIAS_UMBRAL` o más citas `ausente` (2), o
- citas registradas pero ninguna asistencia.

Devuelve `riesgo` (`alto`/`medio`), días sin asistir, inasistencias, próxima
cita y motivos. Los umbrales se pueden ajustar por query (`?dias=45&ausencias=3`).

---

## Base de datos

La base web usa 16 tablas:

| Dominio | Tablas |
|---|---|
| Acceso | `usuarios`, `sesiones` |
| Catálogo | `terapias`, `servicios`, `especialistas`, `salas`, `equipos`, `horarios` |
| Personas | `pacientes` |
| Operación | `citas`, `tratamientos`, `evaluaciones`, `mensajes`, `pagos` |
| Control | `logs_auditoria`, `notificaciones` |

Además, después de importar `moova_integrado.sql`, conviven 16 tablas del
modelo anterior que la web nueva no usa (`roles`, `configuracion`,
`especialidades`, `terapeutas`, `horarios_medico`, `excepciones_horario`,
`historial_citas`, `notas_clinicas`, `evaluaciones_iniciales`, `pagos_legacy`,
`paquetes_sesiones`, `paquete_sesiones_uso`, `rehabilitaciones`,
`consentimientos`, `opiniones`, `otp_verificaciones`). Ese script comparte
`notificaciones` y `logs_auditoria` con el modelo actual y conserva los pagos
previos en `pagos_legacy`. Todo queda vinculado mediante columnas puente,
triggers y vistas `v_int_*`, pero la web nueva escribe en las 16 tablas del
modelo actual.

`migrar_pagos()` es no destructivo y se ejecuta al arrancar tanto en MariaDB
como en SQLite:

- Agrega `terapias.precio` si falta.
- Si existe una tabla `pagos` antigua con otras columnas, la renombra a
  `pagos_legacy` (o `pagos_legacy_<timestamp>`) y crea la nueva.
- Amplía `pagos.estado` con `vencido`, agrega `pagos.vencido_en` y su índice.
- Agrega a `citas` las columnas `recordatorio_enviado`,
  `recordatorio_enviado_en`, `recordatorio_error` y su índice.
- Completa `logs_auditoria` y `notificaciones` si vienen de una instalación
  antigua.

Nunca uses `moova_mysql.sql` sobre la base real: ese archivo hace `DROP TABLE`.
Para una base con datos, la app aplica las migraciones anteriores sola; si
vienes del modelo anterior, importa primero `moova_integrado.sql`.

---

## Desarrollo y tests

Verificación rápida:

```bash
python -m py_compile main.py payments.py
python test_api.py
```

> `test_api.py` crea una base SQLite temporal en `%TEMP%`, elimina `DB_HOST`
> del entorno, desactiva el scheduler, usa `SMS_DRY_RUN=1`, simula ApisPeru y
> define contraseñas de prueba. **Nunca toca la MariaDB real.** Cubre las seis
> fases: seguridad, pagos vencidos, auditoría, recordatorios, aviso al
> terapeuta y riesgo de fuga.

Si quieres comprobar solo que el servidor responde:

```bash
uvicorn main:app --reload
curl http://localhost:8000/api/publico
```

No hay suite `pytest` ni CI en este repositorio. La sintaxis de los archivos
JavaScript se puede revisar con un parser de ES2020 (por ejemplo `esprima`) si
está disponible en el entorno.

---

## Despliegue

El `Procfile` permite desplegar en Railway, Render o cualquier plataforma que
ejecute comandos desde él:

```
web: uvicorn main:app --host 0.0.0.0 --port $PORT
```

Antes de publicar:

1. Configura las variables de entorno en el panel de la plataforma,
   **nunca en el repositorio**.
2. Importa `moova_integrado.sql` en la base existente si vienes del esquema
   anterior. Las columnas nuevas de las fases 2–6 se agregan solas al arrancar.
3. Define `ADMIN_PASSWORD`, `SEED_DOCTOR_PASSWORD` y `SEED_PACIENTE_PASSWORD`
   para el seed, o copia la contraseña temporal de la consola. Desactiva
   `PAGOS_DEMO`.
4. Configura los webhooks de Yape/Plin con `PAYMENTS_WEBHOOK_SECRET`.
5. Si usarás SMS, define `TEXTBEE_API_KEY`, `TEXTBEE_DEVICE_ID`,
   `RECORDATORIOS_ENABLED=1` y `SMS_TERAPEUTA_ENABLED=1`.
6. En producción define `APP_ENV=production`, `TRUST_PROXY` según tu proxy y
   revisa `PAGOS_VENCIDOS_ENABLED`, `PAGO_VENCIMIENTO_HORAS` y los umbrales de
   riesgo.

La plataforma no crea la base: esta debe existir y ser accesible desde el
servicio.

---

## Estructura

```
.
├── main.py                 # FastAPI: modelos, endpoints, auth, seed y montaje
├── payments.py             # clientes Yape/Plin/Niubiz + modo demo
├── sms.py                  # cliente TextBee y normalización de teléfonos
├── requirements.txt        # dependencias
├── Procfile                # arranque en producción
├── .env.example            # todas las variables, sin valores reales
├── .gitignore              # excluye .env, .env.*, *.db, __pycache__
├── README.md
├── PAYMENTS.md             # detalle de credenciales y proveedores
├── INTEGRACION_SQL.md      # explicación del SQL no destructivo
├── moova_integrado.sql     # integración idempotente con tablas anteriores
├── moova_mysql.sql         # esquema completo con DROP (solo desde cero)
├── test_api.py             # prueba del flujo con TestClient
├── imagenes/               # banner y logo usados por la landing
└── static/
    ├── index.html          # landing pública
    ├── paciente.html
    ├── especialista.html
    ├── admin.html
    ├── css/
    │   ├── landing.css
    │   └── panel.css
    └── js/
        ├── core.js         # sesión, API, login/registro, DNI
        ├── landing.js
        ├── panel.js        # vistas compartidas de los paneles
        ├── pagos.js        # modal de pago
        ├── paciente.js     # TABS del paciente
        ├── especialista.js # TABS del especialista
        └── admin.js        # TABS del administrador
```

---

## Documentación adicional

- [PAYMENTS.md](PAYMENTS.md): contratación y variables de Yape, Plin y Niubiz.
- [INTEGRACION_SQL.md](INTEGRACION_SQL.md): por qué hay dos modelos de tablas,
  qué hace `moova_integrado.sql` y por qué algunas tablas están vacías.
- [.env.example](.env.example): variables consolidadas.

---

## Notas conocidas

- Los SMS dependen de TextBee y de un teléfono válido (`9XXXXXXXX` o `+51`).
  Si faltan credenciales, no se envía nada y el motivo queda auditado.
- El límite de login y el estado del scheduler viven en memoria del proceso;
  con varias réplicas cada una lleva su propio contador.
- No hay venta de paquetes de sesiones narrada en la UI, aunque la base
  anterior tiene tablas preparadas para ello.
- No hay reembolsos automáticos: cancelar una cita cancela el pago pendiente,
  pero no devuelve dinero.
- Solo están integrados Yape, Plin y Niubiz; no hay transferencia bancaria.
- Los testimonios se retiraron de la landing a petición del negocio; la tabla
  `opiniones` se conserva vacía en la base integrada.
- El modo demo es deliberadamente falso: está marcado como `metodo='demo'` y
  debe estar apagado en producción.
- No hay suite `pytest` ni CI; la verificación es `python test_api.py`.
