# MOOVA Clinic

Sistema de gestión para un centro de rehabilitación: FastAPI + MySQL/MariaDB (o SQLite local) + frontend web (HTML/CSS/JS) servido por el mismo backend.

## Ejecutar
```
pip install -r requirements.txt
uvicorn main:app --reload      # http://localhost:8000
python test_api.py             # pruebas del flujo completo
```
La base se crea sola con datos de demostración.

## Cuentas

El registro público (**Crea tu cuenta**) crea **solo pacientes**. El administrador gestiona el resto desde el panel:

- **Pacientes → Agregar**: crea pacientes.
- **Especialistas → Agregar**: crea doctores; se les asigna correo y contraseña para ver su agenda, pacientes, tratamientos e historial.
- **Administradores → Agregar**: crea más cuentas de administrador (mínimo debe quedar una activa; no puedes desactivar tu propia cuenta).

Las contraseñas se eligen al crear cada cuenta. La contraseña inicial del administrador se puede definir con `ADMIN_PASSWORD` en `.env` (ver [.env.example](.env.example)); **no se documentan contraseñas fijas en este repositorio**.

## Páginas (una por rol, fácil de editar)

Cada pantalla tiene su **propio HTML** y sus propios archivos para que sepas dónde corregir o agregar cosas:

| Página | Quién la usa | Pestañas se editan en |
|---|---|---|
| [static/index.html](static/index.html) | Público (inicio) | `static/js/landing.js` + `static/css/landing.css` |
| [static/paciente.html](static/paciente.html) | Paciente | `static/js/paciente.js` (arreglo `TABS`) |
| [static/especialista.html](static/especialista.html) | Doctor | `static/js/especialista.js` (arreglo `TABS`) |
| [static/admin.html](static/admin.html) | Administrador | `static/js/admin.js` (arreglo `TABS`) |

Código compartido: `static/js/core.js` (sesión, login, registro con DNI, modal), `static/js/panel.js` (tablas, citas, historiales, catálogos) y `static/css/panel.css`. Para agregar una pestaña a un rol, añade una entrada `[id, etiqueta, función]` a su arreglo `TABS`.

## Pagos al reservar una cita

El precio se toma de `terapias.precio` y se edita en **Panel admin → Terapias y precios**.

> **Nunca se simula un pago exitoso con proveedores reales.** Si no hay credenciales configuradas (Yape, Plin o Niubiz), la reserva no se marca como pagada. Solo se confirma cuando el proveedor responde por API o webhook.

Para **probar reservas sin contratos**, activa `PAGOS_DEMO=1`: aparece un modal con el adelanto (50% por defecto, configurable con `PAGO_ADELANTO`), un QR de prueba y el botón **Confirmar pago realizado**. La cita y el pago solo se guardan al pulsar ese botón; si se cierra, se cancela o se pulsa Escape, **no queda ninguna cita**. El registro queda marcado como `metodo='demo'` (no es dinero real). Apágalo en producción.

Para contratar y configurar los proveedores, consulta [PAYMENTS.md](PAYMENTS.md) y copia las variables de [.env.example](.env.example). Mientras no configures ningún proveedor, los botones aparecen deshabilitados «No configurado».

## Publicar (Railway/Render)
1. Sube la carpeta a GitHub y conéctala. El `Procfile` ya inicia el servidor.
2. Configura las variables de MySQL de la sección siguiente.
3. Cambia las contraseñas de demostración antes de publicar.

## Seguridad
Contraseñas con PBKDF2-SHA256 + sal, sesiones con token aleatorio (7 días), permisos por rol en cada endpoint, consultas parametrizadas y validación en servidor.

## MySQL / MariaDB (configuración actual)
La app usa **MySQL cuando existe `DB_HOST`**; si no, usa SQLite local (`DB_PATH`). Copia `.env.example` a `.env` (o define las variables en el panel de Railway/Render). **Nunca subas `.env` al repositorio.**

| Variable | Valor |
|---|---|
| `DB_HOST` | `mysql-moovaclinic.alwaysdata.net` |
| `DB_PORT` | `3306` |
| `DB_NAME` | `moovaclinic_db` |
| `DB_USER` | `moovaclinic` |
| `DB_PASSWORD` | la contraseña del usuario MySQL |
| `APISPERU_TOKEN` | token de ApisPeru para el autocompletado por DNI |

El formulario de registro pide el **DNI primero**; al escribir 8 dígitos el backend consulta ApisPeru y rellena el nombre. El token se lee de `APISPERU_TOKEN` y **nunca se escribe en el HTML ni se expone al navegador**. Si la variable falta, el formulario sigue funcionando y el usuario escribe su nombre manualmente.

```powershell
$env:DB_HOST="mysql-moovaclinic.alwaysdata.net"; $env:DB_NAME="moovaclinic_db"; $env:DB_USER="moovaclinic"; $env:DB_PASSWORD="..."; $env:DB_PORT="3306"
uvicorn main:app --reload
```

Al arrancar, la app crea las tablas que falten y, si la base está vacía, inserta los datos de demostración. El catálogo inicial se copió de la BD anterior del proyecto: **3 terapias** (Fisioterapia, Rehabilitación, Masoterapia) y **2 servicios** (Fisioterapia 30 min, Masoterapia 45 min).

`moova_mysql.sql` es el equivalente para importar manualmente (phpMyAdmin o `mysql ... < moova_mysql.sql`). **Ojo:** incluye `DROP TABLE IF EXISTS` y reemplaza las tablas de `moovaclinic_db`. Guarda un backup antes. Probado en MariaDB 11.4.13.

Si la base está vacía, el arranque crea cuentas de ejemplo con contraseñas tomadas de `.env` (o valores por defecto solo para desarrollo). **Cámbialas antes de usar datos reales.**
