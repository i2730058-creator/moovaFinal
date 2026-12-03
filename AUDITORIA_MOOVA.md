# AUDITORÍA MOOVA CLINIC

**Fecha:** 2026-12-02  
**Alcance:** Auditoría técnica y funcional del repositorio `F:\nuevo plataforma\moova-clinic` (sin modificar base de datos ni lógica de negocio).  
**URL actual:** https://moovafinal-uu86.onrender.com/index.html  
**Repositorio:** `i2730058-creator/moovaFinal` (rama `main`)

## 1. Resumen ejecutivo

MOOVA Clinic es un **monolito FastAPI + frontend estático** para un centro de rehabilitación. Ya cuenta con autenticación por token, roles (`admin`, `especialista`, `paciente`), catálogo clínico, citas, tratamientos, evaluaciones, pagos (reales/demo), auditoría, recordatorios SMS y reporte de riesgo de fuga. 

El sistema **no debe reconstruirse desde cero**. La base es funcional, pero requiere evolución por etapas para cumplir el objetivo de plataforma clínica integral: expediente clínico completo, sesiones clínicas trazables, documentos protegidos, calendario integral, pagos/caja financiera, reportes exportables, UI moderna por rol y endurecimiento de seguridad/autorización.

## 2. Arquitectura y tecnologías

| Capa | Tecnología | Evidencia |
|---|---|---|
| Backend | Python 3, FastAPI, Pydantic, Uvicorn | `main.py`, `requirements.txt`, `Procfile` |
| Frontend | HTML/CSS/JS estático vanilla, `fetch` a `/api` | `static/*.html`, `static/js/*.js`, `static/css/*.css` |
| BD principal | MySQL/MariaDB (si `DB_HOST`) | `main.py` (`MYSQL`, `MYSQL_SCHEMA`, PyMySQL) |
| BD fallback | SQLite (`moova.db` por defecto) si no hay `DB_HOST` | `main.py` (`DB_PATH`, `SCHEMA`) |
| Pagos | Yape, Plin, Niubiz + modo demo | `payments.py`, `PAYMENTS.md` |
| SMS | TextBee | `sms.py` |
| Despliegue | Render/Procfile, puerto `$PORT` | `Procfile`, `README.md` |
| Pruebas | `python test_api.py` con TestClient + SQLite temporal | `test_api.py`, `README.md` |

**Estructura clave:**
- `main.py`: API, modelos, auth, DB, migraciones, seed, estáticos.
- `payments.py`: clientes de pago; no simula aprobación real.
- `sms.py`: cliente TextBee y normalización telefónica.
- `static/`: páginas por rol y JS compartido (`core.js`, `panel.js`, `pagos.js`).
- `moova_mysql.sql`: esquema completo con DROP; **solo desde cero**.
- `moova_integrado.sql`: integración idempotente con modelo anterior.

## 3. Inventario funcional actual

### 3.1 Público / landing
- Landing en `index.html` + `landing.js`: servicios, profesionales, instalaciones, beneficios, ubicación Huancayo, FAQ, contacto.
- Auth de página completa split-screen: `auth.html`, `auth.js`, `auth.css`.
- DNI por ApisPeru vía backend `/api/dni/{dni}`; fallback manual si no hay token.
- Formulario de contacto guarda en `mensajes`.

### 3.2 Autenticación y cuentas
- Registro público crea solo pacientes.
- Login devuelve Bearer token; token en `sesiones`, válido 7 días.
- `/api/yo`, cambio de contraseña, dirección paciente, foto perfil.
- Seed demo opcional (`SEED_DEMO=1`) solo si no hay usuarios.

### 3.3 Administrador
- Tabs actuales: Resumen, Citas, Pacientes, Especialistas, Administradores, Horarios, Tratamientos, Salas y equipos, Terapias y precios, Mensajes, Auditoría, Riesgo de fuga, Mi cuenta.
- CRUD admin para catálogos genéricos: `terapias`, `servicios`, `salas`, `equipos`, `horarios`, `mensajes`.
- Gestión de admins/pacientes/especialistas.
- Stats, ocupación, auditoría, riesgo de fuga, ejecución manual de pagos vencidos/recordatorios.

### 3.4 Especialista
- Tabs: Citas de hoy, Agenda, Pacientes, Tratamientos, Historial, Mi cuenta.
- Ve citas propias, historial propio, pacientes relacionados, tratamientos.

### 3.5 Paciente
- Tabs: Mis citas, Tratamiento, Historial, Mis datos.
- Reserva cita, ve historial, tratamiento, edita dirección/contraseña/foto.

### 3.6 Citas y disponibilidad
- Reserva con validación de slots, sala libre, índices únicos anti-cruce (`ux_cita_esp`, `ux_cita_sala`, `ux_cita_pac`).
- Estados: `pendiente`, `confirmada`, `atendida`, `cancelada`, `ausente`.
- Reprogramación/cancelación con reglas por rol.

### 3.7 Pagos
- `pagos` con estados `pendiente`, `pagado`, `vencido`.
- Demo: inicia QR sin persistir; confirma crea cita+pago en transacción.
- Real: Yape/Plin/Niubiz, verificación/webhook HMAC.
- Job de vencidos libera citas impagas.

### 3.8 SMS/Auditoría/Riesgo
- Recordatorios SMS de citas de mañana; aviso a terapeuta por reprogramación/cancelación.
- `logs_auditoria` registra acciones críticas.
- `notificaciones` guarda envíos.
- Riesgo de fuga por inactividad/inasistencias.

## 4. Modelo de datos (actual)

### 4.1 Tablas principales (16 + 2 nuevas aditivas)
| Tabla | Propósito | Observaciones |
|---|---|---|
| `usuarios` | Cuenta y rol | `rol`, `activo`, `foto`, `pw` PBKDF2 |
| `sesiones` | Tokens Bearer | expiración 7 días |
| `terapias` | Catálogo terapias | `precio` |
| `servicios` | Servicios | ahora con `precio`,`descripcion` (aditivo) |
| `especialistas` | Perfil especialista | `terapia_id`, `cmp`, `bio`, `formacion`,`experiencia` |
| `pacientes` | Perfil paciente | `dni`,`nacimiento`,`direccion`,`antecedentes`,`contacto_emergencia`,`observaciones_admin` |
| `horarios` | Disponibilidad | por especialista/día |
| `salas` | Salas | activo |
| `equipos` | Equipos | estado, prox mantenimiento |
| `citas` | Citas | estado, recordatorios, `servicio_id`,`duracion_min`,`notas` aditivos |
| `tratamientos` | Planes | `sesiones_total`,`sesiones_completadas`,`servicio_id` aditivos |
| `evaluaciones` | Evaluación clínica | ligada a cita/paciente/especialista |
| `mensajes` | Contacto | público |
| `pagos` | Cobros | cita/paciente/metodo/estado/referencia |
| `logs_auditoria` | Trazabilidad | acción, tabla, registro, detalle, IP |
| `notificaciones` | SMS/notifs | canal, tipo, estado |
| `sesiones_clinicas` | **Nueva, aditiva** | registro por sesión clínica; aún sin endpoints UI completos |
| `documentos_paciente` | **Nueva, aditiva** | metadatos de adjuntos; aún sin endpoints UI completos |

### 4.2 Relaciones relevantes
- `usuarios` 1-1 `pacientes` / 1-1 `especialistas`.
- `especialistas` N-1 `terapias`.
- `citas` N-1 `pacientes`, `especialistas`, `salas`; opcional `servicios`.
- `tratamientos` N-1 `pacientes`, `especialistas`; opcional `servicios`.
- `evaluaciones` N-1 `pacientes`, `especialistas`; 0..1 `citas`.
- `pagos` N-1 `citas`, `pacientes`.
- `sesiones_clinicas` N-1 `pacientes`, `especialistas`; opcional `tratamientos`, `citas`.
- `documentos_paciente` N-1 `pacientes`; `subido_por` -> `usuarios`.

### 4.3 Brechas de modelo para el objetivo final
- Falta expediente clínico rico: motivo consulta estructurado, objetivos, consentimiento, evaluaciones posteriores separadas, archivos protegidos.
- Falta paquete/contrato de sesiones comercial (sesiones contratadas/consumidas por paquete, política de no descuento).
- Falta caja/transacciones financieras detalladas (parcial, adelanto, comprobante, método, estado contable).
- Falta notificaciones internas para portal paciente (leídas/estado).
- Falta configuración de clínica y catálogo de permisos/ajustes.
- `servicios.precio/descripcion` existen en BD pero no están expuestos en `RES/datos` del CRUD genérico admin.

## 5. Autenticación, roles y permisos

### 5.1 Mecanismo
- Login: `POST /api/login`, PBKDF2-SHA256 100k iteraciones (`hp/vp`).
- Token aleatorio en `sesiones`, enviado como `Authorization: Bearer <token>`.
- `user()` valida sesión; `need(*roles)` valida rol; `perfil()` resuelve id paciente/especialista.

### 5.2 Matriz resumida
| Área | Admin | Especialista | Paciente |
|---|---:|---:|---:|
| Dashboard/gestión global | Sí | No | No |
| CRUD catálogos/admin | Sí | No | No |
| Ver agenda propia | Sí (global) | Sí | Sí (propia) |
| Crear cita | Sí | No | Sí |
| Reprogramar/cancelar | Según reglas | Según reglas | Según reglas |
| Evaluaciones/tratamientos | Sí | Sí (propio) | Lectura propia |
| Historial paciente | Sí | Solo relacionado | Solo propio |
| Auditoría/riesgo | Sí | No | No |
| Docs OpenAPI | Sí | No | No |

### 5.3 Hallazgos de autorización
- **Positivo:** rutas sensibles usan `Depends(user/need)`, SQL parametrizado, docs desactivadas públicamente y reexpuestas solo admin.
- **Riesgo:** reglas de objeto fino deben revisarse módulo por módulo al agregar expediente/sesiones/documentos (especialista solo pacientes asignados/autorizados; paciente solo propios; descargas protegidas).
- **Riesgo:** CRUD genérico `/api/admin/{r}` es admin-only y con whitelist `RES`, pero cualquier tabla agregada a `RES` debe revisarse cuidadosamente.
- **Riesgo:** no hay recuperación de contraseña/flujo de reset seguro (solo cambio autenticado).

## 6. Rutas y módulos (inventario técnico)

### 6.1 Backend (principales)
- Público/sesión: `/api/publico`, `/api/contacto`, `/api/dni/{dni}`, `/api/registro`, `/api/login`, `/api/logout`, `/api/yo*`.
- Citas: `/api/slots`, `/api/citas`, `/api/citas/{id}`.
- Pagos: `/api/pagos/*`, webhook, demo, vencidos ejecutar.
- Clínica: `/api/pacientes`, `/api/historial`, `/api/especialista/historial`, `/api/pacientes/{pid}/historial`, `/api/evaluaciones`, `/api/tratamientos`.
- Admin: `/api/admin/pacientes|especialistas|admins`, `/api/admin/stats`, `/api/admin/ocupacion`, `/api/admin/auditoria*`, `/api/admin/riesgo`, `/api/admin/{r}` CRUD genérico.

### 6.2 Frontend
- Páginas: `index.html`, `auth.html`, `paciente.html`, `especialista.html`, `admin.html`.
- JS: `core.js` (API/sesión/util), `landing.js`, `panel.js` (vistas compartidas), `pagos.js`, `admin.js`, `especialista.js`, `paciente.js`.
- CSS: `landing.css`, `panel.css`, `auth.css`.

## 7. Errores, incompletos y riesgos

### 7.1 Funcionales incompletos
1. **Expediente clínico completo** no existe como módulo unificado (antecedentes estructurados, objetivos, evaluación inicial/posterior, adjuntos, trazabilidad clínica).
2. **Sesiones clínicas**: tabla `sesiones_clinicas` creada aditivamente, pero faltan endpoints, permisos, UI y reglas de no sobrescritura/versionado.
3. **Documentos**: tabla creada; falta carga segura, almacenamiento privado, autorización por descarga, tipos/tamaño/auditoría.
4. **Calendario interactivo**: hay agenda/lista y slots; falta vista calendario visual diaria/semanal/mensual con drag/reprogramación UX.
5. **Tratamientos/paquetes**: no hay paquetes contratados, saldo de sesiones por paquete, política configurable de descuento por inasistencia/cancelación.
6. **Pagos/caja**: no hay pagos parciales/adelantos/saldo por tratamiento, comprobantes, caja diaria/mensual completa, historial financiero por paciente robusto.
7. **Reportes PDF/Excel**: no implementado.
8. **Notificaciones portal**: modelo parcial SMS; faltan notificaciones in-app/panel paciente.
9. **Configuración del sistema**: no hay módulo admin de configuración/auditoría visual completa de cambios.
10. **Recuperación de acceso**: no hay flujo de reset de contraseña.

### 7.2 Riesgos de seguridad
| Riesgo | Severidad | Detalle | Recomendación |
|---|---:|---|---|
| Documentos clínicos en ruta pública | Alta | `/imagenes` está montado como StaticFiles; fotos perfil hoy son públicas. Futuros documentos clínicos no deben ir ahí. | Crear almacenamiento privado fuera de static, descarga por endpoint autenticado y autorizado. |
| Falta CSP | Media | Solo headers básicos; no hay Content-Security-Policy. | Definir CSP compatible con scripts/styles actuales. |
| Rate limit en memoria | Media | Login limit no compartido entre réplicas. | Redis/DB o límite en proxy para multi-instancia. |
| Sin recuperación de contraseña segura | Media | Usuarios dependen de admin/cambio autenticado. | Flujo token temporal, expiración, auditoría, email/SMS. |
| Validación de autorización por objeto | Alta | Debe reforzarse al crear expedientes/sesiones/documentos. | Checks server-side por ownership/asignación en cada endpoint. |
| Carga de archivos | Media | Foto perfil valida tipo/tamaño básico; faltan controles antivirus/nombre seguro/política. | Reutilizar validación estricta y storage privado para clínicos. |
| Exposición de logs/consola seed | Baja/Media | Seed puede imprimir contraseña temporal en consola. | Aceptable en primer arranque controlado; documentar rotación. |
| Dependencia de proveedor SMS/pagos | Media | Errores externos pueden afectar operación. | Manejo de fallos, colas/reintentos, estados claros. |

### 7.3 Calidad/mantenibilidad
- `main.py` concentra demasiada responsabilidad (rutas, DB, auth, migraciones, seed, jobs).
- Frontend en `panel.js` grande; difícil escalar sin modularizar.
- No hay suite pytest/CI; `test_api.py` cubre flujos base pero no todo el nuevo dominio clínico.
- `RES` del CRUD genérico no incluye campos nuevos de `servicios`.

## 8. Compatibilidad y despliegue (Render)

- Procfile actual: `uvicorn main:app --host 0.0.0.0 --port $PORT`.
- Render usa filesystem efímero en plan Free: **uploads locales pueden perderse**; crítico para documentos clínicos/comprobantes.
- DB externa AlwaysData configurada por env vars; migraciones aditivas al arranque son compatibles.
- Variables requeridas: DB, APP_ENV, TRUST_PROXY, secrets, pagos/sms según habilitación.
- Antes de cada despliegue: pruebas locales, revisar migración idempotente, backup/confirmación de no usar SQL destructivo.

## 9. Plan de implementación por etapas

> No se modifica BD en auditoría. Las siguientes etapas serán incrementales, con pruebas y documentación por etapa.

### Etapa 1 — Auditoría (esta entrega)
- **Estado:** completada.
- **Entregable:** `AUDITORIA_MOOVA.md`.
- **Cambios BD:** ninguno.

### Etapa 2 — Fundaciones clínicas seguras
- Extender modelos/API para expediente, sesiones clínicas, documentos, tratamientos/paquetes.
- Endpoints con autorización por objeto y auditoría.
- Almacenamiento privado para documentos/comprobantes.
- Migraciones aditivas y reversibles documentadas.
- Pruebas API nuevas.

### Etapa 3 — Admin profesional
- Dashboard real completo con KPIs y gráficos.
- Gestión pacientes/especialistas/citas/servicios/tratamientos con buscadores, filtros, ficha.
- Calendario admin interactivo.

### Etapa 4 — Panel especialista
- Agenda diaria/semanal, pacientes asignados, expediente autorizado, registro de sesiones/evolución.
- No sobrescribir historial clínico.

### Etapa 5 — Portal paciente
- Mi perfil, citas, especialista, tratamiento, sesiones, progreso, pagos, comprobantes, notificaciones.
- Solo información propia y autorizada.

### Etapa 6 — Pagos/caja/reportes
- Pagos parciales, adelantos, saldos, comprobantes, caja diaria/mensual, reportes PDF/Excel.
- Confirmación real de pago; no marcar por adjunto.

### Etapa 7 — UI/UX, seguridad y QA
- Rediseño responsive por rol, menús, tablas, modales, notificaciones.
- CSP, hardening, protección de archivos, pruebas E2E/manuales, checklist de despliegue Render.

## 10. Criterios de aceptación por etapa

- No se elimina funcionalidad existente.
- No se pierden datos; migraciones aditivas.
- Permisos validados en backend.
- Sin botones decorativos sin función.
- Pruebas ejecutadas y documentadas.
- Documentación de archivos modificados, pendientes y rollback.

## 11. Inventario de funcionalidades (estado)

| Funcionalidad | Estado | Nota |
|---|---|---|
| Landing pública | Funciona | Mejorable visualmente |
| Auth login/registro/DNI | Funciona | Falta reset contraseña |
| Roles admin/especialista/paciente | Funciona | Reforzar objeto fino en nuevos módulos |
| Citas y slots | Funciona | Falta calendario visual completo |
| Tratamientos básicos | Funciona | Falta paquete/saldo/consumo automático |
| Evaluaciones básicas | Funciona | Falta expediente estructurado |
| Pagos demo/reales | Funciona | Falta caja, parciales, comprobantes |
| Auditoría | Funciona | Ampliar a cambios clínicos/documentos |
| SMS recordatorio/terapeuta | Funciona con config | Depende de TextBee |
| Riesgo fuga | Funciona | Mejorar UI/reportes |
| Sesiones clínicas | Parcial (BD) | Falta API/UI/permisos |
| Documentos paciente | Parcial (BD) | Falta storage privado/API/UI |
| Reportes PDF/Excel | No existe | Pendiente |
| Notificaciones in-app | No existe | Pendiente |
| UI moderna completa por rol | Parcial | Pendiente rediseño integral |

## 12. Próximo paso recomendado

Iniciar **Etapa 2 (Fundaciones clínicas seguras)** con este alcance mínimo:
1. API de sesiones clínicas (crear/listar por rol, no sobrescribir historial, auditoría).
2. API de expediente paciente (lectura consolidada con permisos).
3. Almacenamiento privado para documentos/comprobantes y endpoint de descarga autorizado.
4. Pruebas `test_api.py`/nuevas pruebas para permisos y persistencia.
5. Solo después, conectar UI por rol.

*Auditoría realizada sin modificar la base de datos.*