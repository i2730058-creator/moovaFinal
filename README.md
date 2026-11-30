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
| `SEED_DEMO` | `1` (por defecto) crea datos de ejemplo si no hay usuarios. Poner `0` para no sembrar. |
| `PAGOS_DEMO` | `1` habilita el QR de prueba; `0` lo desactiva. |
| `PAGO_ADELANTO` | Fracción del total a pagar por adelantado (ej. `0.5` = 50%). |
| `PAYMENTS_WEBHOOK_SECRET` | Secreto HMAC para validar webhooks de Yape/Plin. |
| `YAPE_*`, `PLIN_*`, `NIUBIZ_*` | Credenciales de pasarelas reales, descritas en [PAYMENTS.md](PAYMENTS.md). |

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

Sus contraseñas son valores de desarrollo definidos en `seed()` y en
`ADMIN_PASSWORD`; **cámbialas antes de usar datos reales**. No se documentan
contraseñas fijas en este repositorio.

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
| `static/admin.html` | Administrador | Resumen, Citas, Pacientes, Especialistas, Administradores, Horarios, Tratamientos, Salas y equipos, Terapias y precios, Mensajes, Mi cuenta. |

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

Limitación actual: no hay límite de intentos de login, ni `Content-Security-
Policy` ni cabeceras de seguridad globales. Si se publica en Internet, deben
añadirse delante de la app (proxy/gateway) o implementarse en una fase posterior.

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

## Base de datos

La base web usa 14 tablas:

| Dominio | Tablas |
|---|---|
| Acceso | `usuarios`, `sesiones` |
| Catálogo | `terapias`, `servicios`, `especialistas`, `salas`, `equipos`, `horarios` |
| Personas | `pacientes` |
| Operación | `citas`, `tratamientos`, `evaluaciones`, `mensajes`, `pagos` |

Además, después de importar `moova_integrado.sql`, conviven 18 tablas del
modelo anterior (incluidas `roles`, `configuracion`, `especialidades`,
`terapeutas`, `horarios_medico`, `historial_citas`, `notas_clinicas`,
`notificaciones`, `pagos_legacy`, `paquetes_sesiones`, `opiniones`,
`otp_verificaciones`, `logs_auditoria`). Están vinculadas mediante columnas
puente, triggers y vistas `v_int_*`, pero la web nueva escribe en las 14
tablas del modelo actual.

`migrar_pagos()` es no destructivo: si existe una tabla `pagos` antigua con
otras columnas, la renombra a `pagos_legacy` (o `pagos_legacy_<timestamp>`) y
crea la nueva; también agrega `terapias.precio` si falta.

---

## Desarrollo y tests

Verificación rápida:

```bash
python -m py_compile main.py payments.py
python test_api.py
```

> `test_api.py` usa `fastapi.testclient.TestClient` contra `main.app`. Si
> `DB_HOST` apunta a la base real, el test inserta y cancela datos. Ejecútalo
> con `DB_HOST` sin definir (SQLite local) o contra una base desechable.

Si quieres comprobar solo que el servidor responde:

```bash
uvicorn main:app --reload
curl http://localhost:8000/api/publico
```

No hay suite `pytest` ni CI en este repositorio. La sintaxis de los archivos
JavaScript se puede revisar con un parser de ES2017 (por ejemplo `esprima`) si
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
   anterior.
3. Cambia las contraseñas de desarrollo y desactiva `PAGOS_DEMO`.
4. Configura los webhooks de Yape/Plin con `PAYMENTS_WEBHOOK_SECRET`.

La plataforma no crea la base: esta debe existir y ser accesible desde el
servicio.

---

## Estructura

```
.
├── main.py                 # FastAPI: modelos, endpoints, auth, seed y montaje
├── payments.py             # clientes Yape/Plin/Niubiz + modo demo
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

- No hay módulos de notificaciones por SMS/WhatsApp ni OTP: el acceso es con
  correo y contraseña; el alta pública valida DNI con ApisPeru.
- No hay venta de paquetes de sesiones narrada en la UI, aunque la base
  anterior tiene tablas preparadas para ello.
- No hay reembolsos automáticos: cancelar una cita cancela el pago pendiente,
  pero no devuelve dinero.
- Solo están integrados Yape, Plin y Niubiz; no hay transferencia bancaria.
- Los testimonios se retiraron de la landing a petición del negocio; la tabla
  `opiniones` se conserva vacía en la base integrada.
- La auditoría (`logs_auditoria`) y el reporte de riesgo de abandono no están
  implementados en este backend; las tablas quedan como base para fases
  futuras.
- El modo demo es deliberadamente falso: está marcado como `metodo='demo'` y
  debe estar apagado en producción.
