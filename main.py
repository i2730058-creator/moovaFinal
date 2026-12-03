"""MOOVA Clinic - API (FastAPI + MySQL/MariaDB o SQLite). Sirve también el frontend en /static."""
import os, re, json, hmac, secrets, hashlib, threading, time, logging, urllib.parse, urllib.request, datetime as dt
from contextlib import contextmanager, asynccontextmanager
from typing import Optional
from fastapi import FastAPI, HTTPException, Depends, Header, Query, Request, UploadFile, File
from fastapi.openapi.docs import get_swagger_ui_html, get_redoc_html
from fastapi.responses import JSONResponse
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from payments import (NiubizClient, YapeClient, PlinClient,
                      PaymentNotConfigured, PaymentProviderError, qr_url,
                      demo_activo, adelanto_factor, demo_qr)
import sms

logger = logging.getLogger("moova")

# Motor: se usa MySQL cuando hay DB_HOST (o DB_DRIVER=mysql); si no, SQLite local.
MYSQL = bool(os.getenv("DB_HOST")) or os.getenv("DB_DRIVER", "").lower() in ("mysql", "mariadb")
DB = os.getenv("DB_PATH", "moova.db")
MYSQL_CFG = dict(host=os.getenv("DB_HOST", "localhost"), port=int(os.getenv("DB_PORT", "3306")),
                 user=os.getenv("DB_USER", "root"), password=os.getenv("DB_PASSWORD", ""),
                 database=os.getenv("DB_NAME", "moova"), charset="utf8mb4",
                 connect_timeout=10, read_timeout=30, write_timeout=30)
_thread = threading.local()   # una conexión MySQL por hilo, reutilizada
if MYSQL:
    import pymysql
    from pymysql.cursors import DictCursor
    from pymysql.err import IntegrityError as DBIntegrityError
else:
    import sqlite3
    DBIntegrityError = sqlite3.IntegrityError
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
FECHA = r"^\d{4}-\d{2}-\d{2}$"
HORA = r"^([01]\d|2[0-3]):[0-5]\d$"
ESTADOS = ["pendiente", "confirmada", "atendida", "cancelada", "ausente"]
RECIENTE = ("s.creado > DATE_SUB(NOW(), INTERVAL 7 DAY)" if MYSQL
            else "s.creado > datetime('now','-7 days')")
# Token de ApisPeru SOLO en el servidor (variable de entorno); nunca se envía al navegador.
APISPERU_TOKEN = os.getenv("APISPERU_TOKEN", "").strip()
_dni_cache, _dni_lock = {}, threading.Lock()

# ---------------- configuración de seguridad / jobs ----------------
def _env_int(nombre, default, minimo=1):
    try:
        return max(minimo, int(os.getenv(nombre, str(default))))
    except (TypeError, ValueError):
        return default

PRODUCTION = os.getenv("APP_ENV", os.getenv("ENV", "")).lower() in ("production", "prod", "produccion")
TRUST_PROXY = os.getenv("TRUST_PROXY", "0") == "1"
DOCS_ENABLED = os.getenv("DOCS_ENABLED", "1") == "1"

LOGIN_MAX_INTENTOS = _env_int("LOGIN_MAX_INTENTOS", 5)
LOGIN_VENTANA_MIN = _env_int("LOGIN_VENTANA_MIN", 10)
LOGIN_BLOQUEO_MIN = _env_int("LOGIN_BLOQUEO_MIN", 15)

PAGOS_VENCIDOS_ENABLED = os.getenv("PAGOS_VENCIDOS_ENABLED", "1") == "1"
PAGO_VENCIMIENTO_HORAS = _env_int("PAGO_VENCIMIENTO_HORAS", 24)
PAGO_VENCIDO_CANCELA_CONFIRMADAS = os.getenv("PAGO_VENCIDO_CANCELA_CONFIRMADAS", "0") == "1"
PAGOS_VENCIDOS_INTERVALO_MIN = _env_int("PAGOS_VENCIDOS_INTERVALO_MIN", 60)

RECORDATORIO_HORA = os.getenv("RECORDATORIO_HORA", "18:00")
RECORDATORIO_INTERVALO_MIN = _env_int("RECORDATORIO_INTERVALO_MIN", 15)
RECORDATORIOS_ENABLED = os.getenv("RECORDATORIOS_ENABLED", "1" if sms.configurado() else "0") == "1"
SMS_TERAPEUTA_ENABLED = os.getenv("SMS_TERAPEUTA_ENABLED", "1") == "1"
RIESGO_DIAS_UMBRAL = _env_int("RIESGO_DIAS_UMBRAL", 30)
RIESGO_AUSENCIAS_UMBRAL = _env_int("RIESGO_AUSENCIAS_UMBRAL", 2)
LIMA_TZ = dt.timezone(dt.timedelta(hours=-5))  # America/Lima, sin horario de verano.

_DISABLE_SCHEDULER = os.getenv("DISABLE_SCHEDULER", "0") == "1"
_scheduler_stop = threading.Event()
_scheduler_threads = []
_scheduler_lock = threading.Lock()
_scheduler_started = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS usuarios(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, email TEXT UNIQUE NOT NULL, pw TEXT NOT NULL,
  rol TEXT NOT NULL CHECK(rol IN('admin','especialista','paciente')), telefono TEXT, foto TEXT, activo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sesiones(token TEXT PRIMARY KEY, usuario_id INTEGER NOT NULL REFERENCES usuarios(id), creado TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS terapias(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, descripcion TEXT, precio REAL NOT NULL DEFAULT 60, activo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS servicios(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, duracion_min INTEGER, precio REAL NOT NULL DEFAULT 0, descripcion TEXT, activo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS especialistas(id INTEGER PRIMARY KEY, usuario_id INTEGER UNIQUE NOT NULL REFERENCES usuarios(id),
  terapia_id INTEGER NOT NULL REFERENCES terapias(id), cmp TEXT, bio TEXT, formacion TEXT, experiencia TEXT);
CREATE TABLE IF NOT EXISTS pacientes(id INTEGER PRIMARY KEY, usuario_id INTEGER UNIQUE NOT NULL REFERENCES usuarios(id), dni TEXT, nacimiento TEXT, direccion TEXT,
  antecedentes TEXT, contacto_emergencia TEXT, observaciones_admin TEXT);
CREATE TABLE IF NOT EXISTS horarios(id INTEGER PRIMARY KEY, especialista_id INTEGER NOT NULL REFERENCES especialistas(id),
  dia INTEGER NOT NULL CHECK(dia BETWEEN 0 AND 6), inicio TEXT NOT NULL, fin TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS salas(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, tipo TEXT, activo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS equipos(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, sala_id INTEGER REFERENCES salas(id),
  estado TEXT DEFAULT 'operativo' CHECK(estado IN('operativo','mantenimiento','fuera de servicio')), prox_mantenimiento TEXT);
CREATE TABLE IF NOT EXISTS citas(id INTEGER PRIMARY KEY, paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
  especialista_id INTEGER NOT NULL REFERENCES especialistas(id), sala_id INTEGER NOT NULL REFERENCES salas(id),
  fecha TEXT NOT NULL, hora TEXT NOT NULL, motivo TEXT, estado TEXT DEFAULT 'pendiente',
  servicio_id INTEGER REFERENCES servicios(id), duracion_min INTEGER, notas TEXT,
  recordatorio_enviado INTEGER NOT NULL DEFAULT 0, recordatorio_enviado_en TEXT, recordatorio_error TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cita_esp ON citas(especialista_id,fecha,hora) WHERE estado<>'cancelada';
CREATE UNIQUE INDEX IF NOT EXISTS ux_cita_sala ON citas(sala_id,fecha,hora) WHERE estado<>'cancelada';
CREATE UNIQUE INDEX IF NOT EXISTS ux_cita_pac ON citas(paciente_id,fecha,hora) WHERE estado<>'cancelada';
CREATE TABLE IF NOT EXISTS tratamientos(id INTEGER PRIMARY KEY, paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
  especialista_id INTEGER NOT NULL REFERENCES especialistas(id), diagnostico TEXT NOT NULL, sesiones_total INTEGER NOT NULL,
  sesiones_completadas INTEGER NOT NULL DEFAULT 0, servicio_id INTEGER REFERENCES servicios(id),
  estado TEXT DEFAULT 'activo', indicaciones TEXT, inicio TEXT DEFAULT CURRENT_DATE);
CREATE TABLE IF NOT EXISTS evaluaciones(id INTEGER PRIMARY KEY, cita_id INTEGER UNIQUE REFERENCES citas(id) ON DELETE SET NULL,
  paciente_id INTEGER NOT NULL REFERENCES pacientes(id), especialista_id INTEGER NOT NULL REFERENCES especialistas(id),
  fecha TEXT NOT NULL, evaluacion TEXT, observaciones TEXT, indicaciones TEXT, progreso INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS sesiones_clinicas(id INTEGER PRIMARY KEY AUTOINCREMENT, tratamiento_id INTEGER REFERENCES tratamientos(id),
  cita_id INTEGER REFERENCES citas(id), paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
  especialista_id INTEGER NOT NULL REFERENCES especialistas(id), fecha TEXT NOT NULL,
  numero_sesion INTEGER, objetivo TEXT, actividades TEXT, observaciones TEXT, evolucion TEXT,
  recomendaciones TEXT, proxima_sesion TEXT, creado TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS documentos_paciente(id INTEGER PRIMARY KEY AUTOINCREMENT, paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
  nombre TEXT NOT NULL, ruta TEXT NOT NULL, tipo TEXT, subido_por INTEGER REFERENCES usuarios(id),
  creado TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS mensajes(id INTEGER PRIMARY KEY, nombre TEXT, email TEXT, mensaje TEXT, creado TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS pagos(id INTEGER PRIMARY KEY AUTOINCREMENT, cita_id INTEGER NOT NULL REFERENCES citas(id),
  paciente_id INTEGER NOT NULL REFERENCES pacientes(id), metodo TEXT NOT NULL, monto REAL NOT NULL,
  referencia TEXT UNIQUE NOT NULL, cobro_id TEXT, estado TEXT NOT NULL DEFAULT 'pendiente',
  transaccion_id TEXT, creado TEXT DEFAULT CURRENT_TIMESTAMP, pagado_en TEXT, vencido_en TEXT);
CREATE INDEX IF NOT EXISTS ix_citas_recordatorio ON citas(fecha,estado,recordatorio_enviado);
CREATE INDEX IF NOT EXISTS ix_pagos_estado_creado ON pagos(estado,creado);
CREATE TABLE IF NOT EXISTS logs_auditoria(id INTEGER PRIMARY KEY AUTOINCREMENT, usuario_id INTEGER,
  accion TEXT NOT NULL, tabla_afectada TEXT, registro_id INTEGER, detalle TEXT, ip_origen TEXT,
  creado TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS ix_logs_auditoria_creado ON logs_auditoria(creado);
CREATE INDEX IF NOT EXISTS ix_logs_auditoria_accion ON logs_auditoria(accion);
CREATE TABLE IF NOT EXISTS notificaciones(id INTEGER PRIMARY KEY AUTOINCREMENT, paciente_id INTEGER NOT NULL,
  cita_id INTEGER, canal TEXT NOT NULL, tipo TEXT NOT NULL, enviado_en TEXT,
  estado TEXT NOT NULL, cita_web_id INTEGER);
"""

# Esquema equivalente para MySQL/MariaDB. Los índices parciales de SQLite se
# simulan con columnas generadas que valen NULL cuando la cita está cancelada
# (MySQL permite varios NULL en un índice UNIQUE).
MYSQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS `usuarios` (
  `id` INT NOT NULL AUTO_INCREMENT,
  `nombre` VARCHAR(80) NOT NULL,
  `email` VARCHAR(255) NOT NULL,
  `pw` VARCHAR(255) NOT NULL,
  `rol` ENUM('admin','especialista','paciente') NOT NULL,
  `telefono` VARCHAR(20) DEFAULT NULL,
  `activo` TINYINT(1) NOT NULL DEFAULT 1,
  `foto` VARCHAR(255) DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_usuarios_email` (`email`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `sesiones` (
  `token` VARCHAR(64) NOT NULL, `usuario_id` INT NOT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`token`), KEY `idx_sesiones_creado` (`creado`),
  CONSTRAINT `fk_sesiones_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `usuarios` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `terapias` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(120) NOT NULL,
  `descripcion` TEXT, `precio` DECIMAL(10,2) NOT NULL DEFAULT 60.00,
  `activo` TINYINT(1) NOT NULL DEFAULT 1, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `servicios` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(120) NOT NULL,
  `duracion_min` INT DEFAULT NULL, `precio` DECIMAL(10,2) NOT NULL DEFAULT 0.00,
  `descripcion` TEXT DEFAULT NULL, `activo` TINYINT(1) NOT NULL DEFAULT 1, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `especialistas` (
  `id` INT NOT NULL AUTO_INCREMENT, `usuario_id` INT NOT NULL, `terapia_id` INT NOT NULL,
  `cmp` VARCHAR(30) DEFAULT NULL, `bio` VARCHAR(400) DEFAULT NULL,
  `formacion` TEXT DEFAULT NULL, `experiencia` TEXT DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_especialistas_usuario` (`usuario_id`),
  CONSTRAINT `fk_especialistas_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `usuarios` (`id`),
  CONSTRAINT `fk_especialistas_terapia` FOREIGN KEY (`terapia_id`) REFERENCES `terapias` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `pacientes` (
  `id` INT NOT NULL AUTO_INCREMENT, `usuario_id` INT NOT NULL,
  `dni` VARCHAR(20) DEFAULT NULL, `nacimiento` DATE DEFAULT NULL, `direccion` VARCHAR(150) DEFAULT NULL,
  `antecedentes` TEXT DEFAULT NULL, `contacto_emergencia` VARCHAR(120) DEFAULT NULL, `observaciones_admin` TEXT DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_pacientes_usuario` (`usuario_id`),
  CONSTRAINT `fk_pacientes_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `usuarios` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `horarios` (
  `id` INT NOT NULL AUTO_INCREMENT, `especialista_id` INT NOT NULL, `dia` TINYINT NOT NULL,
  `inicio` TIME NOT NULL, `fin` TIME NOT NULL, PRIMARY KEY (`id`),
  KEY `idx_horarios_esp_dia` (`especialista_id`,`dia`),
  CONSTRAINT `chk_horarios_dia` CHECK (`dia` BETWEEN 0 AND 6),
  CONSTRAINT `chk_horarios_orden` CHECK (`inicio` < `fin`),
  CONSTRAINT `fk_horarios_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `salas` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(80) NOT NULL,
  `tipo` VARCHAR(80) DEFAULT NULL, `activo` TINYINT(1) NOT NULL DEFAULT 1, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `equipos` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(120) NOT NULL, `sala_id` INT DEFAULT NULL,
  `estado` ENUM('operativo','mantenimiento','fuera de servicio') NOT NULL DEFAULT 'operativo',
  `prox_mantenimiento` DATE DEFAULT NULL, PRIMARY KEY (`id`),
  CONSTRAINT `fk_equipos_sala` FOREIGN KEY (`sala_id`) REFERENCES `salas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `citas` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `especialista_id` INT NOT NULL,
  `sala_id` INT NOT NULL, `fecha` DATE NOT NULL, `hora` CHAR(5) NOT NULL,
  `motivo` VARCHAR(300) DEFAULT NULL,
  `estado` ENUM('pendiente','confirmada','atendida','cancelada','ausente') NOT NULL DEFAULT 'pendiente',
  `servicio_id` INT DEFAULT NULL, `duracion_min` INT DEFAULT NULL, `notas` TEXT DEFAULT NULL,
  `recordatorio_enviado` TINYINT(1) NOT NULL DEFAULT 0,
  `recordatorio_enviado_en` DATETIME DEFAULT NULL,
  `recordatorio_error` VARCHAR(255) DEFAULT NULL,
  PRIMARY KEY (`id`), KEY `idx_citas_fecha` (`fecha`),
  KEY `idx_citas_recordatorio` (`fecha`,`estado`,`recordatorio_enviado`),
  CONSTRAINT `fk_citas_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_citas_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`),
  CONSTRAINT `fk_citas_sala` FOREIGN KEY (`sala_id`) REFERENCES `salas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `tratamientos` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `especialista_id` INT NOT NULL,
  `diagnostico` VARCHAR(200) NOT NULL, `sesiones_total` INT NOT NULL,
  `sesiones_completadas` INT NOT NULL DEFAULT 0, `servicio_id` INT DEFAULT NULL,
  `estado` ENUM('activo','pausado','finalizado') NOT NULL DEFAULT 'activo',
  `indicaciones` TEXT, `inicio` DATE NOT NULL DEFAULT (CURRENT_DATE), PRIMARY KEY (`id`),
  CONSTRAINT `fk_tratamientos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_tratamientos_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `evaluaciones` (
  `id` INT NOT NULL AUTO_INCREMENT, `cita_id` INT DEFAULT NULL,
  `paciente_id` INT NOT NULL, `especialista_id` INT NOT NULL, `fecha` DATE NOT NULL,
  `evaluacion` TEXT, `observaciones` TEXT, `indicaciones` TEXT,
  `progreso` INT NOT NULL DEFAULT 0, PRIMARY KEY (`id`),
  UNIQUE KEY `uq_evaluaciones_cita` (`cita_id`),
  CONSTRAINT `chk_evaluaciones_progreso` CHECK (`progreso` BETWEEN 0 AND 100),
  CONSTRAINT `fk_evaluaciones_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_evaluaciones_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_evaluaciones_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `sesiones_clinicas` (
  `id` INT NOT NULL AUTO_INCREMENT, `tratamiento_id` INT DEFAULT NULL, `cita_id` INT DEFAULT NULL,
  `paciente_id` INT NOT NULL, `especialista_id` INT NOT NULL, `fecha` DATE NOT NULL,
  `numero_sesion` INT DEFAULT NULL, `objetivo` TEXT DEFAULT NULL, `actividades` TEXT DEFAULT NULL,
  `observaciones` TEXT DEFAULT NULL, `evolucion` TEXT DEFAULT NULL, `recomendaciones` TEXT DEFAULT NULL,
  `proxima_sesion` DATE DEFAULT NULL, `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_sesiones_paciente` (`paciente_id`), KEY `idx_sesiones_especialista` (`especialista_id`),
  CONSTRAINT `fk_sesiones_tratamiento` FOREIGN KEY (`tratamiento_id`) REFERENCES `tratamientos` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_sesiones_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_sesiones_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_sesiones_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `documentos_paciente` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `nombre` VARCHAR(255) NOT NULL,
  `ruta` VARCHAR(255) NOT NULL, `tipo` VARCHAR(80) DEFAULT NULL, `subido_por` INT DEFAULT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`), KEY `idx_documentos_paciente` (`paciente_id`),
  CONSTRAINT `fk_documentos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_documentos_usuario` FOREIGN KEY (`subido_por`) REFERENCES `usuarios` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `mensajes` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(80) DEFAULT NULL,
  `email` VARCHAR(255) DEFAULT NULL, `mensaje` TEXT,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `pagos` (
  `id` INT NOT NULL AUTO_INCREMENT, `cita_id` INT NOT NULL, `paciente_id` INT NOT NULL,
  `metodo` VARCHAR(20) NOT NULL, `monto` DECIMAL(10,2) NOT NULL,
  `referencia` VARCHAR(80) NOT NULL, `cobro_id` VARCHAR(120) DEFAULT NULL,
  `estado` ENUM('pendiente','pagado','vencido') NOT NULL DEFAULT 'pendiente',
  `transaccion_id` VARCHAR(120) DEFAULT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, `pagado_en` DATETIME DEFAULT NULL,
  `vencido_en` DATETIME DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_pagos_referencia` (`referencia`), KEY `idx_pagos_cita` (`cita_id`),
  KEY `idx_pagos_estado_creado` (`estado`,`creado`),
  CONSTRAINT `fk_pagos_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`),
  CONSTRAINT `fk_pagos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `logs_auditoria` (
  `id` INT NOT NULL AUTO_INCREMENT, `usuario_id` INT DEFAULT NULL,
  `accion` VARCHAR(100) NOT NULL, `tabla_afectada` VARCHAR(50) DEFAULT NULL,
  `registro_id` INT DEFAULT NULL, `detalle` TEXT, `ip_origen` VARCHAR(45) DEFAULT NULL,
  `creado_en` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (`id`),
  KEY `idx_logs_auditoria_creado` (`creado_en`), KEY `idx_logs_auditoria_accion` (`accion`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `notificaciones` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `cita_id` INT DEFAULT NULL,
  `canal` ENUM('sms','whatsapp','email') NOT NULL, `tipo` VARCHAR(50) NOT NULL,
  `enviado_en` DATETIME DEFAULT NULL, `estado` ENUM('enviado','fallido','pendiente') NOT NULL,
  `cita_web_id` INT DEFAULT NULL, PRIMARY KEY (`id`),
  KEY `idx_notificaciones_cita` (`cita_id`), KEY `idx_notificaciones_estado` (`estado`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

# MariaDB no permite índices parciales y restringe las columnas generadas,
# así que la integridad de reservas se garantiza con triggers (MySQL y MariaDB).
MYSQL_TRIGGERS = []
for _campo, _nombre in (("especialista_id", "esp"), ("sala_id", "sala"), ("paciente_id", "pac")):
    for _momento, _prefijo in (("INSERT", "bi"), ("UPDATE", "bu")):
        _ign = " AND t.id <> NEW.id" if _momento == "UPDATE" else ""
        _nom = "mc_%s_cita_%s" % (_prefijo, _nombre)
        MYSQL_TRIGGERS.append("DROP TRIGGER IF EXISTS `%s`" % _nom)
        MYSQL_TRIGGERS.append("""CREATE TRIGGER `%s` BEFORE %s ON `citas` FOR EACH ROW
BEGIN
  IF NEW.estado <> 'cancelada' AND EXISTS (
    SELECT 1 FROM `citas` t WHERE t.%s = NEW.%s AND t.fecha = NEW.fecha AND t.hora = NEW.hora
      AND t.estado <> 'cancelada'%s
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Horario ya reservado';
  END IF;
END""" % (_nom, _momento, _campo, _campo, _ign))

class _MysqlConn:
    """Adapta la API de sqlite3 que usa el resto del código a PyMySQL."""
    def __init__(self, conn): self._conn = conn; self._c = conn.cursor()
    def execute(self, sql, a=()):
        self._c.execute(sql.replace("?", "%s"), a)
        return self._c                      # el cursor tiene lastrowid y es iterable
    def executescript(self, script):
        for stmt in script.split(";"):
            if stmt.strip(): self._c.execute(stmt)
    @property
    def lastrowid(self): return self._c.lastrowid

@contextmanager
def conn():
    if MYSQL:
        c = getattr(_thread, "c", None)
        if c is None:
            c = pymysql.connect(**MYSQL_CFG, cursorclass=DictCursor)
            _thread.c = c
        else:
            c.ping(reconnect=True)
        try:
            yield _MysqlConn(c); c.commit()
        except Exception:
            c.rollback(); raise
    else:
        c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; c.execute("PRAGMA foreign_keys=ON")
        try:
            yield c; c.commit()
        finally:
            c.close()

def rows(sql, a=()):
    with conn() as c: return [dict(r) for r in c.execute(sql, a)]

def one(sql, a=()):
    r = rows(sql, a); return r[0] if r else None

def es_conflicto(e):
    if isinstance(e, DBIntegrityError): return True
    return MYSQL and getattr(e, "args", (None,))[:1] == (1644,)   # SIGNAL de los triggers

def run(sql, a=()):
    try:
        with conn() as c: return c.execute(sql, a).lastrowid
    except Exception as e:
        if es_conflicto(e): raise HTTPException(409, "Conflicto: el dato ya existe, está en uso o el horario ya fue tomado")
        raise

def _ip(request):
    if request is None:
        return None
    if TRUST_PROXY:
        xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if xff:
            return xff[:45]
    return (request.client.host if request.client else None)

def auditar(accion, usuario=None, tabla=None, registro_id=None, detalle=None, request=None):
    """Registra una acción crítica sin romper la operación principal."""
    try:
        uid = usuario.get("id") if isinstance(usuario, dict) else usuario
        if detalle is not None and not isinstance(detalle, str):
            detalle = json.dumps(detalle, ensure_ascii=False, default=str)
        detalle = (detalle or "")[:4000] or None
        with conn() as c:
            if MYSQL:
                c.execute("INSERT INTO logs_auditoria(usuario_id,accion,tabla_afectada,registro_id,detalle,ip_origen) "
                          "VALUES(?,?,?,?,?,?)", (uid, accion[:100], tabla, registro_id, detalle, _ip(request)))
            else:
                c.execute("INSERT INTO logs_auditoria(usuario_id,accion,tabla_afectada,registro_id,detalle,ip_origen) "
                          "VALUES(?,?,?,?,?,?)", (uid, accion[:100], tabla, registro_id, detalle, _ip(request)))
    except Exception:
        logger.exception("No se pudo escribir en logs_auditoria")

def registrar_notificacion(paciente_id, cita_id, canal, tipo, estado, cita_web_id=None):
    """Registra el intento de notificación en la tabla puente si está disponible."""
    try:
        ahora = dt.datetime.now() if MYSQL else dt.datetime.now().isoformat(sep=" ")
        run("INSERT INTO notificaciones(paciente_id,cita_id,canal,tipo,enviado_en,estado,cita_web_id) "
            "VALUES(?,?,?,?,?,?,?)", (paciente_id, cita_id, canal, tipo, ahora, estado, cita_web_id))
    except Exception:
        logger.exception("No se pudo registrar la notificación")

def hp(p, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", p.encode(), salt.encode(), 100_000).hex()

def chk(p, h): return secrets.compare_digest(hp(p, h.split("$")[0]), h)

def pw_ok(p):
    if not (len(p) >= 8 and re.search(r"[A-Za-z]", p) and re.search(r"\d", p)):
        raise HTTPException(422, "La contraseña debe tener al menos 8 caracteres, con letras y números")

# ---------------- límite de intentos de login ----------------
_LOGIN_LIMIT = {}
_LOGIN_LOCK = threading.Lock()
_LOGIN_MSG = "Demasiados intentos. Espera unos minutos e inténtalo de nuevo."

def _login_keys(request, email):
    return ("ip:" + (_ip(request) or "desconocida"), "correo:" + (email or "").lower().strip())

def _login_estado(key, ahora):
    e = _LOGIN_LIMIT.get(key)
    if not e:
        return None
    if e["blocked_until"] > ahora:
        return e
    e["fallos"] = [t for t in e["fallos"] if ahora - t < LOGIN_VENTANA_MIN * 60]
    if not e["fallos"]:
        _LOGIN_LIMIT.pop(key, None)
        return None
    return e

def _login_check(keys):
    ahora = time.monotonic()
    with _LOGIN_LOCK:
        for key in keys:
            e = _login_estado(key, ahora)
            if e and (e["blocked_until"] > ahora or len(e["fallos"]) >= LOGIN_MAX_INTENTOS):
                e["blocked_until"] = max(e["blocked_until"], ahora + LOGIN_BLOQUEO_MIN * 60)
                _LOGIN_LIMIT[key] = e
                raise HTTPException(429, _LOGIN_MSG)

def _login_fallo(keys):
    ahora = time.monotonic()
    with _LOGIN_LOCK:
        for key in keys:
            e = _login_estado(key, ahora) or {"fallos": [], "blocked_until": 0.0}
            e["fallos"].append(ahora)
            e["fallos"] = [t for t in e["fallos"] if ahora - t < LOGIN_VENTANA_MIN * 60]
            if len(e["fallos"]) >= LOGIN_MAX_INTENTOS:
                e["blocked_until"] = ahora + LOGIN_BLOQUEO_MIN * 60
            _LOGIN_LIMIT[key] = e
        if len(_LOGIN_LIMIT) > 5000:
            for key in list(_LOGIN_LIMIT):
                _login_estado(key, ahora)

def _login_ok(keys):
    with _LOGIN_LOCK:
        for key in keys:
            _LOGIN_LIMIT.pop(key, None)

def reset_login_limits():
    """Utilidad para pruebas: deja el limitador en memoria como recién arrancado."""
    with _LOGIN_LOCK:
        _LOGIN_LIMIT.clear()

# ---------------- app, autenticación y documentación ----------------
@asynccontextmanager
async def lifespan(_app):
    iniciar_scheduler()
    try:
        yield
    finally:
        detener_scheduler()

app = FastAPI(title="MOOVA Clinic", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)

def _token_bearer(authorization):
    return (authorization or "").replace("Bearer ", "").strip()

def usuario_por_token(token):
    if not token:
        return None
    return one("SELECT u.* FROM sesiones s JOIN usuarios u ON u.id=s.usuario_id "
               "WHERE s.token=? AND u.activo=1 AND " + RECIENTE, (token,))

def user(authorization: str = Header(None)):
    u = usuario_por_token(_token_bearer(authorization))
    if not u: raise HTTPException(401, "Sesión no válida o vencida")
    return u

def _admin_docs(authorization=None, token=None):
    if not DOCS_ENABLED:
        raise HTTPException(404, "Documentación desactivada")
    u = usuario_por_token(token or _token_bearer(authorization))
    if not u:
        raise HTTPException(401, "Sesión de administrador requerida")
    if u["rol"] != "admin":
        raise HTTPException(403, "La documentación es solo para administradores")
    return u

def admin_docs(authorization: str = Header(None), token: Optional[str] = Query(None)):
    return _admin_docs(authorization, token)

@app.middleware("http")
async def cabeceras_de_seguridad(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    if PRODUCTION:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response

@app.get("/openapi.json", include_in_schema=False)
def openapi_docs(u=Depends(admin_docs)):
    return JSONResponse(app.openapi())

@app.get("/docs", include_in_schema=False)
def swagger_docs(u=Depends(admin_docs), token: Optional[str] = Query(None)):
    url = "/openapi.json" + ("?token=" + urllib.parse.quote(token) if token else "")
    resp = get_swagger_ui_html(openapi_url=url, title="MOOVA Clinic · API")
    resp.headers["Cache-Control"] = "no-store"
    return resp

@app.get("/redoc", include_in_schema=False)
def redoc_docs(u=Depends(admin_docs), token: Optional[str] = Query(None)):
    url = "/openapi.json" + ("?token=" + urllib.parse.quote(token) if token else "")
    resp = get_redoc_html(openapi_url=url, title="MOOVA Clinic · API")
    resp.headers["Cache-Control"] = "no-store"
    return resp

def need(*roles):
    def dep(u=Depends(user)):
        if u["rol"] not in roles: raise HTTPException(403, "No tienes permiso para esta acción")
        return u
    return dep

def perfil(u, tabla):
    r = one(f"SELECT id FROM {tabla} WHERE usuario_id=?", (u["id"],))
    if not r: raise HTTPException(403, "Perfil no encontrado")
    return r["id"]

def especialista_tiene_paciente(eid, pid):
    return bool(one("SELECT 1 FROM citas WHERE paciente_id=? AND especialista_id=? "
                    "UNION SELECT 1 FROM tratamientos WHERE paciente_id=? AND especialista_id=? LIMIT 1",
                    (pid, eid, pid, eid)))

def asegurar_paciente(u, pid, permitir_paciente=False):
    p = one("SELECT p.*,u.nombre,u.email,u.telefono,u.activo,u.foto FROM pacientes p JOIN usuarios u ON u.id=p.usuario_id WHERE p.id=?", (pid,))
    if not p: raise HTTPException(404, "Paciente no encontrado")
    if u["rol"] == "admin":
        return p
    if u["rol"] == "paciente":
        if permitir_paciente and p["usuario_id"] == u["id"]:
            return p
        raise HTTPException(403, "No tienes permiso para ver este paciente")
    if u["rol"] == "especialista":
        eid = perfil(u, "especialistas")
        if especialista_tiene_paciente(eid, pid):
            return p
        raise HTTPException(403, "No tienes permiso para ver este paciente")
    raise HTTPException(403, "No tienes permiso")

# ---------- disponibilidad ----------
def _ignorar_sql(ignorar):
    if ignorar is None: return "", ()
    return (" AND id <> ?" if MYSQL else " AND id IS NOT ?"), (ignorar,)

def sala_libre(fecha, hora, ignorar=None):
    ign, args = _ignorar_sql(ignorar)
    r = one("SELECT id FROM salas WHERE activo=1 AND id NOT IN (SELECT sala_id FROM citas WHERE fecha=? AND hora=? "
            "AND estado<>'cancelada'" + ign + ") LIMIT 1", (fecha, hora, *args))
    return r["id"] if r else None

def horas_libres(esp, fecha, ignorar=None):
    try: d = dt.date.fromisoformat(fecha)
    except ValueError: raise HTTPException(422, "Fecha no válida")
    if not one("SELECT 1 FROM especialistas e JOIN usuarios u ON u.id=e.usuario_id WHERE e.id=? AND u.activo=1", (esp,)): return []
    ign, args = _ignorar_sql(ignorar)
    tomadas = {r["hora"] for r in rows("SELECT hora FROM citas WHERE especialista_id=? AND fecha=? AND estado<>'cancelada'" + ign,
                                       (esp, fecha, *args))}
    def mins(v):
        if isinstance(v, dt.timedelta): return v.seconds // 60   # MySQL TIME -> timedelta
        p = str(v).split(":")
        return int(p[0]) * 60 + int(p[1])                        # SQLite TEXT -> "HH:MM"
    out, ahora = [], dt.datetime.now()
    for h in rows("SELECT inicio,fin FROM horarios WHERE especialista_id=? AND dia=?", (esp, d.weekday())):
        for m in range(mins(h["inicio"]), mins(h["fin"]), 60):
            hora = f"{m // 60:02d}:{m % 60:02d}"
            if hora not in tomadas and dt.datetime.combine(d, dt.time(m // 60, m % 60)) > ahora and sala_libre(fecha, hora, ignorar):
                out.append(hora)
    return sorted(set(out))

# ---------- modelos ----------
class Login(BaseModel):
    email: str; password: str
class Persona(BaseModel):
    nombre: str = Field(min_length=3, max_length=80)
    email: str = Field(pattern=EMAIL)
    password: Optional[str] = Field(None, max_length=72)
    telefono: Optional[str] = Field(None, pattern=r"^[0-9+ ]{6,15}$")
    dni: Optional[str] = Field(None, pattern=r"^\d{8}$")
    nacimiento: Optional[str] = Field(None, pattern=FECHA)
    direccion: Optional[str] = Field(None, max_length=150)
    terapia_id: Optional[int] = None
    cmp: Optional[str] = Field(None, max_length=30)
    bio: Optional[str] = Field(None, max_length=400)
    activo: Optional[int] = None
class Yo(BaseModel):
    nombre: str = Field(min_length=3, max_length=80)
    telefono: Optional[str] = Field(None, pattern=r"^[0-9+ ]{6,15}$")
    dni: Optional[str] = Field(None, pattern=r"^\d{8}$")
    nacimiento: Optional[str] = Field(None, pattern=FECHA)
    direccion: Optional[str] = Field(None, max_length=150)
    password: Optional[str] = Field(None, max_length=72)
class ContrasenaIn(BaseModel):
    password: str = Field(min_length=8, max_length=72)
class DireccionIn(BaseModel):
    direccion: Optional[str] = Field(None, max_length=150)
class CitaIn(BaseModel):
    especialista_id: int
    fecha: str = Field(pattern=FECHA); hora: str = Field(pattern=HORA)
    motivo: Optional[str] = Field(None, max_length=300); paciente_id: Optional[int] = None
class CitaUp(BaseModel):
    estado: Optional[str] = None
    fecha: Optional[str] = Field(None, pattern=FECHA); hora: Optional[str] = Field(None, pattern=HORA)
    motivo: Optional[str] = Field(None, max_length=300)
class EvalIn(BaseModel):
    cita_id: int; evaluacion: str = Field(min_length=3); observaciones: Optional[str] = None
    indicaciones: Optional[str] = None; progreso: int = Field(0, ge=0, le=100)
class TratIn(BaseModel):
    paciente_id: Optional[int] = None; especialista_id: Optional[int] = None
    diagnostico: str = Field(min_length=3, max_length=200); sesiones_total: int = Field(ge=1, le=100)
    estado: str = Field("activo", pattern="^(activo|pausado|finalizado)$"); indicaciones: Optional[str] = None
class SesionClinicaIn(BaseModel):
    paciente_id: int
    especialista_id: Optional[int] = None
    tratamiento_id: Optional[int] = None
    cita_id: Optional[int] = None
    fecha: str = Field(pattern=FECHA)
    numero_sesion: Optional[int] = Field(None, ge=1, le=500)
    objetivo: Optional[str] = Field(None, max_length=500)
    actividades: Optional[str] = Field(None, max_length=2000)
    observaciones: Optional[str] = Field(None, max_length=2000)
    evolucion: Optional[str] = Field(None, max_length=2000)
    recomendaciones: Optional[str] = Field(None, max_length=2000)
    proxima_sesion: Optional[str] = Field(None, pattern=FECHA)
class Contacto(BaseModel):
    nombre: str = Field(min_length=2, max_length=80); email: str = Field(pattern=EMAIL); mensaje: str = Field(min_length=5, max_length=600)
class PagoIn(BaseModel):
    cita_id: int
    metodo: str = Field(pattern="^(yape|plin|tarjeta)$")
class TarjetaIn(BaseModel):
    pago_id: int
    card_token: str = Field(min_length=4)
    cvv: str = Field(pattern=r"^\d{3,4}$")
class DemoIn(BaseModel):
    especialista_id: int
    fecha: str = Field(pattern=FECHA)
    hora: str = Field(pattern=HORA)
    motivo: Optional[str] = Field(None, max_length=300)
    referencia: Optional[str] = None

# ---------- público / auth ----------
@app.get("/api/publico")
def publico():
    return {"terapias": rows("SELECT * FROM terapias WHERE activo=1"),
            "servicios": rows("SELECT * FROM servicios WHERE activo=1"),
            "especialistas": rows("SELECT e.id,u.nombre,e.terapia_id,t.nombre terapia,e.cmp,e.bio FROM especialistas e "
                                  "JOIN usuarios u ON u.id=e.usuario_id JOIN terapias t ON t.id=e.terapia_id WHERE u.activo=1"),
            "salas": rows("SELECT nombre,tipo FROM salas WHERE activo=1"),
            "equipos": one("SELECT COUNT(*) n FROM equipos WHERE estado='operativo'")["n"]}

@app.post("/api/contacto")
def contacto(b: Contacto):
    run("INSERT INTO mensajes(nombre,email,mensaje) VALUES(?,?,?)", (b.nombre, b.email, b.mensaje)); return {"ok": True}

@app.get("/api/dni/{dni}")
def consultar_dni(dni: str):
    """Proxy de ApisPeru: el token se usa aquí y jamás llega al frontend."""
    if not re.fullmatch(r"\d{8}", dni):
        raise HTTPException(422, "El DNI debe tener 8 dígitos")
    if not APISPERU_TOKEN:
        raise HTTPException(503, "Autocompletado de DNI no disponible. Ingresa tu nombre manualmente.")
    with _dni_lock:
        if dni in _dni_cache: return _dni_cache[dni]
    url = "https://dniruc.apisperu.com/api/v1/dni/%s?token=%s" % (dni, urllib.parse.quote(APISPERU_TOKEN, safe=""))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MOOVA-Clinic/1.0", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise HTTPException(502, "No se pudo consultar el DNI en este momento") from exc
    if not data.get("success"):
        raise HTTPException(404, str(data.get("message") or "DNI no encontrado"))
    nombres = str(data.get("nombres") or "").strip()
    ap_pat = str(data.get("apellidoPaterno") or "").strip()
    ap_mat = str(data.get("apellidoMaterno") or "").strip()
    out = {"dni": str(data.get("dni") or dni), "nombres": nombres, "apellidoPaterno": ap_pat,
           "apellidoMaterno": ap_mat, "nombre": " ".join(x for x in (nombres, ap_pat, ap_mat) if x).title()}
    with _dni_lock: _dni_cache[dni] = out
    return out

def crear_persona(p: Persona, rol):
    if not p.password: raise HTTPException(422, "La contraseña es obligatoria")
    pw_ok(p.password)
    if rol == "especialista" and not p.terapia_id: raise HTTPException(422, "Elige una especialidad")
    uid = run("INSERT INTO usuarios(nombre,email,pw,rol,telefono) VALUES(?,?,?,?,?)", (p.nombre, p.email.lower(), hp(p.password), rol, p.telefono))
    if rol == "paciente": run("INSERT INTO pacientes(usuario_id,dni,nacimiento,direccion) VALUES(?,?,?,?)", (uid, p.dni, p.nacimiento, p.direccion))
    else: run("INSERT INTO especialistas(usuario_id,terapia_id,cmp,bio) VALUES(?,?,?,?)", (uid, p.terapia_id, p.cmp, p.bio))
    return {"id": one("SELECT id FROM %s WHERE usuario_id=?" % ("pacientes" if rol == "paciente" else "especialistas"), (uid,))["id"]}

@app.post("/api/registro")
def registro(p: Persona):
    if not p.dni: raise HTTPException(422, "El DNI es obligatorio")
    if APISPERU_TOKEN:
        # El nombre SIEMPRE viene de ApisPeru cuando el servicio está configurado.
        d = consultar_dni(p.dni)
        p.nombre, p.dni = d["nombre"], d["dni"]
    else:
        if not p.nombre or len(p.nombre.strip()) < 3:
            raise HTTPException(422, "Ingresa tu nombre completo")
        p.nombre = p.nombre.strip()
    p.activo = 1
    return crear_persona(p, "paciente")

@app.post("/api/login")
def login(b: Login, request: Request):
    email = b.email.lower().strip()
    keys = _login_keys(request, email)
    try:
        _login_check(keys)
    except HTTPException:
        auditar("login_bloqueado", tabla="usuarios", detalle={"email": email}, request=request)
        raise
    u = one("SELECT * FROM usuarios WHERE email=? AND activo=1", (email,))
    if not u or not chk(b.password, u["pw"]):
        _login_fallo(keys)
        auditar("login_fallido", tabla="usuarios", detalle={"email": email}, request=request)
        raise HTTPException(401, "Correo o contraseña incorrectos")
    _login_ok(keys)
    t = secrets.token_urlsafe(32)
    run("INSERT INTO sesiones(token,usuario_id) VALUES(?,?)", (t, u["id"]))
    auditar("login", usuario=u, request=request)
    return {"token": t}

@app.post("/api/logout")
def logout(authorization: str = Header(None)):
    run("DELETE FROM sesiones WHERE token=?", ((authorization or "").replace("Bearer ", ""),)); return {"ok": True}

@app.get("/api/yo")
def yo(u=Depends(user)):
    d = {k: u[k] for k in ("id", "nombre", "email", "rol", "telefono", "foto")}
    if u["rol"] == "paciente": d.update(one("SELECT id paciente_id,dni,nacimiento,direccion FROM pacientes WHERE usuario_id=?", (u["id"],)))
    if u["rol"] == "especialista": d.update(one("SELECT id especialista_id,terapia_id,cmp FROM especialistas WHERE usuario_id=?", (u["id"],)))
    return d

@app.put("/api/yo/direccion")
def yo_direccion(b: DireccionIn, u=Depends(user)):
    """El paciente puede registrar/actualizar su dirección; el resto lo gestiona la clínica."""
    if u["rol"] != "paciente": raise HTTPException(403, "Solo para pacientes")
    run("UPDATE pacientes SET direccion=? WHERE usuario_id=?", (b.direccion, u["id"]))
    return {"ok": True, "direccion": b.direccion}

@app.put("/api/yo/password")
def yo_password(b: ContrasenaIn, u=Depends(user)):
    """Contraseña es lo único que el paciente puede cambiar además de su dirección."""
    pw_ok(b.password)
    run("UPDATE usuarios SET pw=? WHERE id=?", (hp(b.password), u["id"]))
    return {"ok": True}

@app.put("/api/yo")
def yo_up(b: Yo, u=Depends(user)):
    if u["rol"] == "paciente":
        # DNI, nombre, teléfono y nacimiento NO son editables por el paciente.
        if b.direccion is not None:
            run("UPDATE pacientes SET direccion=? WHERE usuario_id=?", (b.direccion, u["id"]))
        if b.password:
            pw_ok(b.password)
            run("UPDATE usuarios SET pw=? WHERE id=?", (hp(b.password), u["id"]))
        return yo(u)
    run("UPDATE usuarios SET nombre=?,telefono=? WHERE id=?", (b.nombre, b.telefono, u["id"]))
    if b.password: pw_ok(b.password); run("UPDATE usuarios SET pw=? WHERE id=?", (hp(b.password), u["id"]))
    return {"ok": True}

@app.put("/api/yo/foto")
async def yo_foto(file: UploadFile = File(...), u=Depends(user)):
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(422, "Sube una imagen válida (JPG, PNG o WebP)")
    data = await file.read()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(422, "La imagen no debe superar 5 MB")
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}.get(file.content_type)
    if not ext:
        ext = os.path.splitext(file.filename or "")[1].lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            ext = ".jpg"
    base = os.path.dirname(os.path.abspath(__file__))
    d = os.path.join(base, "imagenes", "perfiles")
    os.makedirs(d, exist_ok=True)
    old = one("SELECT foto FROM usuarios WHERE id=?", (u["id"],))
    if old and old.get("foto"):
        try:
            op = os.path.join(base, old["foto"].lstrip("/").replace("/", os.sep))
            if os.path.isfile(op): os.remove(op)
        except Exception:
            pass
    name = f"u_{u['id']}_{secrets.token_hex(8)}{ext}"
    with open(os.path.join(d, name), "wb") as fh:
        fh.write(data)
    rel = f"/imagenes/perfiles/{name}"
    run("UPDATE usuarios SET foto=? WHERE id=?", (rel, u["id"]))
    return {"ok": True, "foto": rel}

@app.get("/api/slots")
def slots(especialista_id: int, fecha: str, ignorar: Optional[int] = None):
    return horas_libres(especialista_id, fecha, ignorar)

# ---------- citas ----------
BASE = ("SELECT c.*,up.nombre paciente,ue.nombre especialista,t.nombre terapia,s.nombre sala FROM citas c "
        "JOIN pacientes p ON p.id=c.paciente_id JOIN usuarios up ON up.id=p.usuario_id "
        "JOIN especialistas e ON e.id=c.especialista_id JOIN usuarios ue ON ue.id=e.usuario_id "
        "JOIN terapias t ON t.id=e.terapia_id JOIN salas s ON s.id=c.sala_id")

@app.get("/api/citas")
def citas(u=Depends(user)):
    if u["rol"] == "paciente": return rows(BASE + " WHERE c.paciente_id=? ORDER BY fecha DESC,hora", (perfil(u, "pacientes"),))
    if u["rol"] == "especialista": return rows(BASE + " WHERE c.especialista_id=? ORDER BY fecha DESC,hora", (perfil(u, "especialistas"),))
    return rows(BASE + " ORDER BY fecha DESC,hora")

@app.post("/api/citas")
def cita_nueva(b: CitaIn, request: Request, u=Depends(need("paciente", "admin"))):
    pid = perfil(u, "pacientes") if u["rol"] == "paciente" else b.paciente_id
    if not pid: raise HTTPException(422, "Selecciona un paciente")
    if b.hora not in horas_libres(b.especialista_id, b.fecha): raise HTTPException(409, "Ese horario ya no está disponible")
    cid = run("INSERT INTO citas(paciente_id,especialista_id,sala_id,fecha,hora,motivo,estado) VALUES(?,?,?,?,?,?,?)",
        (pid, b.especialista_id, sala_libre(b.fecha, b.hora), b.fecha, b.hora, b.motivo, "confirmada" if u["rol"] == "admin" else "pendiente"))
    auditar("cita_creada", usuario=u, tabla="citas", registro_id=cid,
            detalle={"paciente_id": pid, "especialista_id": b.especialista_id, "fecha": b.fecha, "hora": b.hora},
            request=request)
    return {"id": cid}

def mi_cita(id, u):
    c = one("SELECT * FROM citas WHERE id=?", (id,))
    if not c: raise HTTPException(404, "Cita no encontrada")
    if (u["rol"] == "paciente" and c["paciente_id"] != perfil(u, "pacientes")) or \
       (u["rol"] == "especialista" and c["especialista_id"] != perfil(u, "especialistas")):
        raise HTTPException(403, "Esta cita no te pertenece")
    return c

@app.patch("/api/citas/{id}")
def cita_up(id: int, b: CitaUp, request: Request, u=Depends(user)):
    c = mi_cita(id, u); activa = c["estado"] in ("pendiente", "confirmada")
    accion, cambios = "cita_actualizada", {}
    if b.fecha and b.hora:
        if not activa: raise HTTPException(409, "Solo se pueden modificar citas pendientes o confirmadas")
        if b.hora not in horas_libres(c["especialista_id"], b.fecha, id): raise HTTPException(409, "Ese horario no está disponible")
        run("UPDATE citas SET fecha=?,hora=?,sala_id=?,estado=? WHERE id=?", (b.fecha, b.hora, sala_libre(b.fecha, b.hora, id),
            "pendiente" if u["rol"] == "paciente" else c["estado"], id))
        accion = "cita_reprogramada"
        cambios.update({"fecha_anterior": str(c["fecha"]), "hora_anterior": c["hora"],
                        "fecha_nueva": b.fecha, "hora_nueva": b.hora})
    if b.motivo is not None: run("UPDATE citas SET motivo=? WHERE id=?", (b.motivo, id))
    if b.estado:
        if b.estado not in ESTADOS: raise HTTPException(422, "Estado no válido")
        if u["rol"] == "paciente" and (b.estado != "cancelada" or not activa): raise HTTPException(403, "Solo puedes cancelar citas activas")
        run("UPDATE citas SET estado=? WHERE id=?", (b.estado, id))
        accion = "cita_cancelada" if b.estado == "cancelada" else "cita_" + b.estado
        cambios.update({"estado_anterior": c["estado"], "estado_nuevo": b.estado})
    auditar(accion, usuario=u, tabla="citas", registro_id=id, detalle=cambios, request=request)
    if accion in ("cita_reprogramada", "cita_cancelada"):
        avisar_terapeuta(id, "reprogramada" if accion == "cita_reprogramada" else "cancelada",
                         usuario=u, request=request)
    return {"ok": True}

@app.delete("/api/citas/{id}")
def cita_del(id: int, request: Request, u=Depends(need("admin"))):
    run("DELETE FROM citas WHERE id=?", (id,))
    auditar("cita_eliminada", usuario=u, tabla="citas", registro_id=id, request=request)
    return {"ok": True}

# ---------- pagos reales (nunca se simula un pago aprobado) ----------
def cliente_pago(metodo):
    return {"yape": YapeClient, "plin": PlinClient, "tarjeta": NiubizClient}[metodo]()

def pago_visible(id, u):
    p = one("SELECT * FROM pagos WHERE id=?", (id,))
    if not p: raise HTTPException(404, "Pago no encontrado")
    if u["rol"] != "admin" and p["paciente_id"] != perfil(u, "pacientes"):
        raise HTTPException(403, "Este pago no te pertenece")
    return p

def confirmar_pago(p, transaccion_id=""):
    if p["estado"] == "pagado": return one("SELECT * FROM pagos WHERE id=?", (p["id"],))
    vencido = p["estado"] == "vencido"
    ahora = dt.datetime.now() if MYSQL else dt.datetime.now().isoformat(sep=" ")
    run("UPDATE pagos SET estado='pagado',pagado_en=?,transaccion_id=COALESCE(?,transaccion_id) WHERE id=?",
        (ahora, transaccion_id or None, p["id"]))
    cita = one("SELECT * FROM citas WHERE id=?", (p["cita_id"],))
    if cita and cita["estado"] == "cancelada" and vencido:
        # El proveedor confirmó después de vencer el plazo. Se intenta recuperar
        # la cita solo si el horario sigue libre; nunca se duplica una reserva.
        if cita["hora"] in horas_libres(cita["especialista_id"], cita["fecha"], cita["id"]):
            run("UPDATE citas SET estado='confirmada' WHERE id=?", (cita["id"],))
            auditar("cita_reactivada_tras_pago", tabla="citas", registro_id=cita["id"],
                    detalle={"pago_id": p["id"], "fecha": str(cita["fecha"]), "hora": cita["hora"]})
        else:
            auditar("pago_tardio_sin_cupo", tabla="pagos", registro_id=p["id"],
                    detalle={"cita_id": cita["id"], "motivo": "horario ocupado tras vencer"})
    else:
        run("UPDATE citas SET estado='confirmada' WHERE id=? AND estado='pendiente'", (p["cita_id"],))
    if vencido:
        auditar("pago_confirmado_vencido", tabla="pagos", registro_id=p["id"],
                detalle={"cita_id": p["cita_id"], "transaccion_id": transaccion_id or None})
    auditar("pago_confirmado", tabla="pagos", registro_id=p["id"],
            detalle={"cita_id": p["cita_id"], "metodo": p["metodo"], "monto": float(p["monto"]),
                     "referencia": p["referencia"], "vencido": vencido})
    return one("SELECT * FROM pagos WHERE id=?", (p["id"],))

def liberar_pagos_vencidos():
    """Marca como vencidos los pagos impagos y libera sus citas.

    Es idempotente: solo toca pagos en estado 'pendiente' que superaron el
    plazo configurado. Se ejecuta por el scheduler o manualmente desde admin.
    """
    if not PAGOS_VENCIDOS_ENABLED:
        return {"ok": False, "motivo": "PAGOS_VENCIDOS_ENABLED=0", "vencidos": 0, "citas_liberadas": 0}
    minutos = PAGO_VENCIMIENTO_HORAS * 60
    if MYSQL:
        criterio = "p.creado < DATE_SUB(NOW(), INTERVAL %d MINUTE)" % minutos
    else:
        criterio = "p.creado < datetime('now', '-%d minutes')" % minutos
    pendientes = rows(
        "SELECT p.id,p.cita_id,p.paciente_id,p.monto,p.referencia,p.creado,"
        "c.estado cita_estado,c.fecha cita_fecha,c.hora cita_hora "
        "FROM pagos p JOIN citas c ON c.id=p.cita_id "
        "WHERE p.estado='pendiente' AND " + criterio)
    ahora = dt.datetime.now() if MYSQL else dt.datetime.now().isoformat(sep=" ")
    vencidos = liberadas = 0
    for p in pendientes:
        run("UPDATE pagos SET estado='vencido',vencido_en=? WHERE id=? AND estado='pendiente'",
            (ahora, p["id"]))
        vencidos += 1
        auditar("pago_vencido", tabla="pagos", registro_id=p["id"],
                detalle={"cita_id": p["cita_id"], "monto": float(p["monto"]),
                         "referencia": p["referencia"], "horas": PAGO_VENCIMIENTO_HORAS})
        cancelar = p["cita_estado"] == "pendiente" or (
            PAGO_VENCIDO_CANCELA_CONFIRMADAS and p["cita_estado"] == "confirmada")
        if cancelar and one("SELECT 1 FROM pagos WHERE cita_id=? AND estado='pagado'", (p["cita_id"],)):
            cancelar = False  # la cita ya se pagó por otro medio: no se libera
        if cancelar:
            run("UPDATE citas SET estado='cancelada' WHERE id=? AND estado=?",
                (p["cita_id"], p["cita_estado"]))
            liberadas += 1
            auditar("cita_liberada_por_impago", tabla="citas", registro_id=p["cita_id"],
                    detalle={"pago_id": p["id"], "fecha": str(p["cita_fecha"]),
                             "hora": p["cita_hora"], "estado_anterior": p["cita_estado"]})
    if vencidos:
        logger.info("Pagos vencidos: %s; citas liberadas: %s", vencidos, liberadas)
    return {"ok": True, "vencidos": vencidos, "citas_liberadas": liberadas,
            "horas": PAGO_VENCIMIENTO_HORAS}

def _hora_recordatorio():
    try:
        hh, mm = [int(x) for x in RECORDATORIO_HORA.split(":")]
        return dt.time(max(0, min(hh, 23)), max(0, min(mm, 59)))
    except Exception:
        return dt.time(18, 0)

def _texto_recordatorio(c):
    fecha = dt.date.fromisoformat(str(c["fecha"])[:10]).strftime("%d/%m/%Y")
    return ("MOOVA Clinic: Hola %s, te recordamos tu cita de %s el %s a las %s con %s. "
            "Si no puedes asistir, cancela desde tu panel." %
            (str(c["paciente"]).split()[0], c["terapia"], fecha, c["hora"], c["especialista"]))

def enviar_recordatorios(force=False):
    """Envía SMS de recordatorio para las citas de mañana (una sola vez por cita)."""
    ahora_lima = dt.datetime.now(LIMA_TZ)
    if not force and ahora_lima.time() < _hora_recordatorio():
        return {"ok": False, "motivo": "Aún no es la hora configurada (%s)" % RECORDATORIO_HORA,
                "enviados": 0, "fallidos": 0, "omitidos": 0}
    objetivo = (ahora_lima.date() + dt.timedelta(days=1)).isoformat()
    citas = rows(
        "SELECT c.id,c.paciente_id,c.fecha,c.hora,up.nombre paciente,up.telefono,"
        "ue.nombre especialista,t.nombre terapia FROM citas c "
        "JOIN pacientes p ON p.id=c.paciente_id JOIN usuarios up ON up.id=p.usuario_id "
        "JOIN especialistas e ON e.id=c.especialista_id JOIN usuarios ue ON ue.id=e.usuario_id "
        "JOIN terapias t ON t.id=e.terapia_id "
        "WHERE c.fecha=? AND c.estado IN ('pendiente','confirmada') "
        "AND (c.recordatorio_enviado=0 OR c.recordatorio_enviado IS NULL) ORDER BY c.hora", (objetivo,))
    enviados = fallidos = 0
    for c in citas:
        mensaje = _texto_recordatorio(c)
        error = None
        try:
            sms.enviar(c["telefono"], mensaje)
        except Exception as exc:
            error = str(exc)[:255]
        marca = dt.datetime.now() if MYSQL else dt.datetime.now().isoformat(sep=" ")
        run("UPDATE citas SET recordatorio_enviado=1,recordatorio_enviado_en=?,recordatorio_error=? WHERE id=?",
            (marca, error, c["id"]))
        if error:
            fallidos += 1
            registrar_notificacion(c["paciente_id"], c["id"], "sms", "recordatorio", "fallido")
            auditar("recordatorio_sms_fallido", tabla="citas", registro_id=c["id"],
                    detalle={"paciente_id": c["paciente_id"], "error": error})
        else:
            enviados += 1
            registrar_notificacion(c["paciente_id"], c["id"], "sms", "recordatorio", "enviado")
            auditar("recordatorio_sms_enviado", tabla="citas", registro_id=c["id"],
                    detalle={"paciente_id": c["paciente_id"], "fecha": str(c["fecha"]), "hora": c["hora"]})
    if citas:
        logger.info("Recordatorios SMS: %s enviados, %s fallidos", enviados, fallidos)
    return {"ok": True, "fecha": objetivo, "enviados": enviados, "fallidos": fallidos,
            "omitidos": 0, "total": len(citas)}

def _mascara_telefono(telefono):
    digitos = re.sub(r"\D", "", str(telefono or ""))
    return ("***" + digitos[-4:]) if digitos else None

def avisar_terapeuta(cita_id, evento, usuario=None, request=None):
    """Envía al terapeuta un SMS por reprogramación/cancelación.

    El resultado (enviado, fallido u omitido) siempre queda en logs_auditoria.
    """
    if not SMS_TERAPEUTA_ENABLED:
        return {"ok": False, "motivo": "SMS_TERAPEUTA_ENABLED=0"}
    c = one("SELECT c.id,c.especialista_id,c.fecha,c.hora,up.nombre paciente,ue.nombre especialista,"
            "ue.telefono,t.nombre terapia FROM citas c "
            "JOIN pacientes p ON p.id=c.paciente_id JOIN usuarios up ON up.id=p.usuario_id "
            "JOIN especialistas e ON e.id=c.especialista_id JOIN usuarios ue ON ue.id=e.usuario_id "
            "JOIN terapias t ON t.id=e.terapia_id WHERE c.id=?", (cita_id,))
    if not c:
        return {"ok": False, "motivo": "cita no encontrada"}
    fecha = dt.date.fromisoformat(str(c["fecha"])[:10]).strftime("%d/%m/%Y")
    if evento == "reprogramada":
        texto = ("MOOVA Clinic: la cita de %s (%s) se reprogramó para el %s a las %s." %
                 (c["paciente"], c["terapia"], fecha, c["hora"]))
    else:
        texto = ("MOOVA Clinic: la cita de %s (%s) del %s a las %s fue cancelada." %
                 (c["paciente"], c["terapia"], fecha, c["hora"]))
    if not sms.configurado() and not sms.dry_run():
        auditar("sms_terapeuta_omitido", usuario=usuario, tabla="citas", registro_id=cita_id,
                detalle={"evento": evento, "especialista_id": c["especialista_id"],
                         "motivo": "TextBee no configurado"}, request=request)
        return {"ok": False, "motivo": "TextBee no configurado"}
    error = None
    try:
        sms.enviar(c["telefono"], texto)
    except Exception as exc:
        error = str(exc)[:255]
    accion = "sms_terapeuta_fallido" if error else "sms_terapeuta_enviado"
    auditar(accion, usuario=usuario, tabla="citas", registro_id=cita_id,
            detalle={"evento": evento, "especialista_id": c["especialista_id"],
                     "telefono": _mascara_telefono(c["telefono"]), "error": error}, request=request)
    return {"ok": not bool(error), "error": error}

@app.post("/api/admin/pagos/vencidos/ejecutar")
def admin_ejecutar_pagos_vencidos(request: Request, u=Depends(need("admin"))):
    res = liberar_pagos_vencidos()
    auditar("job_pagos_vencidos_manual", usuario=u, detalle=res, request=request)
    return res

@app.post("/api/admin/recordatorios/ejecutar")
def admin_ejecutar_recordatorios(request: Request, force: bool = True, u=Depends(need("admin"))):
    res = enviar_recordatorios(force=force)
    auditar("job_recordatorios_manual", usuario=u, detalle=res, request=request)
    return res

@app.get("/api/pagos/metodos")
def metodos_pago(u=Depends(user)):
    yape, plin, niubiz = YapeClient(), PlinClient(), NiubizClient()
    return [{"id": "demo", "nombre": "Demo", "detalle": "QR de prueba con adelanto · no es un pago real",
             "configurado": demo_activo(), "adelanto": adelanto_factor()},
            {"id": "yape", "nombre": "Yape", "detalle": "Escanea el QR con la app Yape", "configurado": yape.is_configured()},
            {"id": "plin", "nombre": "Plin", "detalle": "Escanea el QR con tu banco", "configurado": plin.is_configured()},
            {"id": "tarjeta", "nombre": "Tarjeta", "detalle": "Débito o crédito con Niubiz", "configurado": niubiz.is_configured(),
             "sdk_url": niubiz.sdk_url if niubiz.is_configured() else None}]

@app.post("/api/pagos/iniciar")
def pago_iniciar(b: PagoIn, request: Request, u=Depends(need("paciente"))):
    pid = perfil(u, "pacientes")
    c = one(BASE + " WHERE c.id=? AND c.paciente_id=?", (b.cita_id, pid))
    if not c: raise HTTPException(404, "Cita no encontrada")
    if c["estado"] not in ("pendiente", "confirmada"): raise HTTPException(409, "Esta cita ya no admite pago")
    ya = one("SELECT * FROM pagos WHERE cita_id=? AND estado='pagado'", (c["id"],))
    if ya: return {"pago_id": ya["id"], "ya_pagado": True, "monto": float(ya["monto"]),
                   "referencia": ya["referencia"], "metodo": ya["metodo"]}
    t = one("SELECT precio FROM terapias WHERE id=?", (c["terapia_id"],))
    monto = float(t["precio"] or 0) if t else 0
    if monto <= 0: raise HTTPException(422, "Esta terapia no tiene precio configurado")
    referencia = "MOOVA-%s-%s" % (c["id"], secrets.token_hex(4).upper())
    pago_id = run("INSERT INTO pagos(cita_id,paciente_id,metodo,monto,referencia) VALUES(?,?,?,?,?)",
                  (c["id"], pid, b.metodo, monto, referencia))
    auditar("pago_iniciado", usuario=u, tabla="pagos", registro_id=pago_id,
            detalle={"cita_id": c["id"], "metodo": b.metodo, "monto": monto, "referencia": referencia},
            request=request)
    cliente = cliente_pago(b.metodo)
    try:
        if b.metodo == "tarjeta":
            extra = cliente.get_session_key()
            if not extra.get("sessionKey"): raise PaymentProviderError("Niubiz no devolvió sessionKey")
            datos = {"modo": "sdk", **extra, "sdk_url": cliente.sdk_url}
        else:
            cobro = cliente.crear_cobro(monto, "Cita MOOVA · " + str(c["terapia"]), referencia)
            run("UPDATE pagos SET cobro_id=? WHERE id=?", (cobro["cobro_id"], pago_id))
            datos = {"modo": "qr", "qr": qr_url(cobro["qr_base64"]), "cobro_id": cobro["cobro_id"]}
    except (PaymentNotConfigured, PaymentProviderError) as ex:
        run("DELETE FROM pagos WHERE id=?", (pago_id,))
        raise HTTPException(503 if isinstance(ex, PaymentNotConfigured) else 502, str(ex))
    return {"pago_id": pago_id, "metodo": b.metodo, "monto": monto, "referencia": referencia, **datos}

@app.post("/api/pagos/tarjeta/cobrar")
def pago_tarjeta(b: TarjetaIn, u=Depends(need("paciente"))):
    p = pago_visible(b.pago_id, u)
    if p["metodo"] != "tarjeta": raise HTTPException(422, "Este pago no es con tarjeta")
    if p["estado"] == "pagado": return {"pagado": True, "pago": p}
    try:
        res = NiubizClient().cobrar(b.card_token, b.cvv, p["referencia"], float(p["monto"]))
    except PaymentNotConfigured as ex: raise HTTPException(503, str(ex))
    except PaymentProviderError as ex: raise HTTPException(502, str(ex))
    return {"pagado": True, "pago": confirmar_pago(p, res.get("transaccion_id") or "")}

# ---------- modo DEMO: adelanto con QR de prueba (nada se guarda hasta confirmar) ----------
def demo_validar(b):
    if not demo_activo():
        raise HTTPException(403, "El modo demo está desactivado (PAGOS_DEMO)")
    t = one("SELECT t.id,t.nombre,t.precio FROM especialistas e "
            "JOIN terapias t ON t.id=e.terapia_id WHERE e.id=?", (b.especialista_id,))
    if not t: raise HTTPException(422, "Especialista no válido")
    if b.hora not in horas_libres(b.especialista_id, b.fecha):
        raise HTTPException(409, "Ese horario ya no está disponible")
    total = float(t["precio"] or 0)
    if total <= 0: raise HTTPException(422, "Esta terapia no tiene precio configurado")
    factor = adelanto_factor()
    return round(total * factor, 2), total, t["nombre"], factor

@app.post("/api/pagos/demo/iniciar")
def demo_iniciar(b: DemoIn, u=Depends(need("paciente"))):
    """Solo calcula el adelanto y muestra el QR. NO crea la cita ni el pago."""
    monto, total, terapia, factor = demo_validar(b)
    referencia = b.referencia or "DEMO-" + secrets.token_hex(4).upper()
    return {"monto": monto, "total": total, "terapia": terapia, "adelanto": factor,
            "referencia": referencia, "qr": demo_qr(referencia), "demo": True}

@app.post("/api/pagos/demo/confirmar")
def demo_confirmar(b: DemoIn, request: Request, u=Depends(need("paciente"))):
    """Crea la cita Y su pago simulado juntos, solo cuando el paciente confirma."""
    monto, total, terapia, factor = demo_validar(b)
    if not b.referencia: raise HTTPException(422, "Falta la referencia del pago demo")
    pid = perfil(u, "pacientes")
    sala = sala_libre(b.fecha, b.hora)
    if not sala: raise HTTPException(409, "No hay sala disponible en ese horario")
    ahora = dt.datetime.now() if MYSQL else dt.datetime.now().isoformat(sep=" ")
    try:
        with conn() as c:
            cita_id = c.execute(
                "INSERT INTO citas(paciente_id,especialista_id,sala_id,fecha,hora,motivo,estado) "
                "VALUES(?,?,?,?,?,?,'confirmada')",
                (pid, b.especialista_id, sala, b.fecha, b.hora, b.motivo)).lastrowid
            c.execute(
                "INSERT INTO pagos(cita_id,paciente_id,metodo,monto,referencia,estado,pagado_en,transaccion_id) "
                "VALUES(?,?,'demo',?,?,'pagado',?,?)",
                (cita_id, pid, monto, b.referencia, ahora,
                 b.referencia if b.referencia.startswith("DEMO-") else "DEMO-" + b.referencia))
    except Exception as e:
        if es_conflicto(e): raise HTTPException(409, "El horario ya fue tomado por otra persona")
        raise
    auditar("pago_demo_confirmado", usuario=u, tabla="pagos",
            detalle={"cita_id": cita_id, "monto": monto, "referencia": b.referencia,
                     "fecha": b.fecha, "hora": b.hora}, request=request)
    auditar("cita_creada", usuario=u, tabla="citas", registro_id=cita_id,
            detalle={"origen": "pago_demo", "fecha": b.fecha, "hora": b.hora}, request=request)
    return {"ok": True, "cita_id": cita_id, "monto": monto, "referencia": b.referencia, "demo": True}

@app.post("/api/pagos/{id}/verificar")
def pago_verificar(id: int, u=Depends(need("paciente"))):
    p = pago_visible(id, u)
    if p["estado"] == "pagado": return {"pagado": True, "pago": p}
    if p["metodo"] == "tarjeta": raise HTTPException(422, "Los pagos con tarjeta se confirman con el SDK")
    if not p["cobro_id"]: raise HTTPException(409, "Este cobro no tiene identificador del proveedor")
    try:
        res = cliente_pago(p["metodo"]).consultar_pago(p["cobro_id"])
    except PaymentNotConfigured as ex: raise HTTPException(503, str(ex))
    except PaymentProviderError as ex: raise HTTPException(502, str(ex))
    if not res.get("pagado"): return {"pagado": False, "pago": p}
    return {"pagado": True, "pago": confirmar_pago(p)}

@app.get("/api/pagos/{id}")
def pago_estado(id: int, u=Depends(user)):
    p = pago_visible(id, u)
    return {"id": p["id"], "estado": p["estado"], "metodo": p["metodo"], "monto": float(p["monto"]),
            "referencia": p["referencia"], "cita_id": p["cita_id"]}

@app.post("/api/pagos/webhook/{proveedor}")
async def pago_webhook(proveedor: str, request: Request, x_moova_signature: str = Header(None)):
    if proveedor not in ("yape", "plin"): raise HTTPException(404, "Proveedor desconocido")
    secreto = os.getenv("PAYMENTS_WEBHOOK_SECRET", "")
    if not secreto: raise HTTPException(503, "Webhook no configurado (PAYMENTS_WEBHOOK_SECRET)")
    cuerpo = await request.body()
    esperada = hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
    if not x_moova_signature or not hmac.compare_digest(esperada, x_moova_signature):
        raise HTTPException(401, "Firma de webhook inválida")
    try: datos = json.loads(cuerpo)
    except Exception: raise HTTPException(422, "Cuerpo JSON inválido")
    estado = str(datos.get("estado") or datos.get("status") or "").lower()
    if estado not in ("pagado", "paid", "confirmed"): return {"ok": True, "pagado": False}
    referencia = datos.get("referencia") or datos.get("reference")
    p = one("SELECT * FROM pagos WHERE referencia=? AND metodo=?", (referencia, proveedor))
    if not p: raise HTTPException(404, "Pago no encontrado para esa referencia")
    confirmar_pago(p, datos.get("transaccion_id") or datos.get("transaction_id") or "")
    return {"ok": True, "pagado": True}

# ---------- pacientes, evaluaciones, tratamientos ----------
PAC = "SELECT p.id,u.nombre,u.email,u.telefono,u.activo,p.dni,p.nacimiento,p.direccion FROM pacientes p JOIN usuarios u ON u.id=p.usuario_id"
TRAT = ("SELECT t.*,up.nombre paciente,ue.nombre especialista,te.nombre terapia,(SELECT COUNT(*) FROM citas c WHERE c.paciente_id=t.paciente_id "
        "AND c.especialista_id=t.especialista_id AND c.estado='atendida' AND c.fecha>=t.inicio) hechas FROM tratamientos t "
        "JOIN pacientes p ON p.id=t.paciente_id JOIN usuarios up ON up.id=p.usuario_id JOIN especialistas e ON e.id=t.especialista_id "
        "JOIN usuarios ue ON ue.id=e.usuario_id JOIN terapias te ON te.id=e.terapia_id")

@app.get("/api/pacientes")
def pacientes(u=Depends(need("admin", "especialista"))):
    if u["rol"] == "admin": return rows(PAC + " ORDER BY u.nombre")
    e = perfil(u, "especialistas")
    return rows(PAC + " WHERE p.id IN (SELECT paciente_id FROM citas WHERE especialista_id=? UNION SELECT paciente_id FROM tratamientos "
                      "WHERE especialista_id=?) ORDER BY u.nombre", (e, e))

def hist(pid):
    return {"evaluaciones": rows("SELECT v.*,u.nombre especialista FROM evaluaciones v JOIN especialistas e ON e.id=v.especialista_id "
                                 "JOIN usuarios u ON u.id=e.usuario_id WHERE v.paciente_id=? ORDER BY v.fecha DESC", (pid,)),
            "tratamientos": rows(TRAT + " WHERE t.paciente_id=? ORDER BY t.inicio DESC", (pid,))}

@app.get("/api/historial")
def historial(u=Depends(need("paciente"))): return hist(perfil(u, "pacientes"))

@app.get("/api/especialista/historial")
def historial_esp(u=Depends(need("especialista"))):
    """Historial propio del especialista: citas atendidas, evaluaciones y tratamientos."""
    e = perfil(u, "especialistas")
    return {"citas": rows(BASE + " WHERE c.especialista_id=? AND c.estado='atendida' ORDER BY c.fecha DESC,c.hora", (e,)),
            "evaluaciones": rows("SELECT v.*,up.nombre paciente,ue.nombre especialista FROM evaluaciones v "
                                 "JOIN pacientes p ON p.id=v.paciente_id JOIN usuarios up ON up.id=p.usuario_id "
                                 "JOIN especialistas ex ON ex.id=v.especialista_id JOIN usuarios ue ON ue.id=ex.usuario_id "
                                 "WHERE v.especialista_id=? ORDER BY v.fecha DESC", (e,)),
            "tratamientos": rows(TRAT + " WHERE t.especialista_id=? ORDER BY t.inicio DESC", (e,))}

@app.get("/api/pacientes/{pid}/historial")
def historial_pac(pid: int, u=Depends(need("admin", "especialista"))):
    if u["rol"] == "especialista":
        e = perfil(u, "especialistas")
        if not one("SELECT 1 FROM citas WHERE paciente_id=? AND especialista_id=? UNION SELECT 1 FROM tratamientos WHERE paciente_id=? "
                   "AND especialista_id=?", (pid, e, pid, e)): raise HTTPException(403, "Este paciente no está asignado a ti")
    return hist(pid)

def _sesiones_clinicas(pid=None, eid=None, tratamiento_id=None):
    where, args = ["1=1"], []
    if pid: where.append("sc.paciente_id=?"); args.append(pid)
    if eid: where.append("sc.especialista_id=?"); args.append(eid)
    if tratamiento_id: where.append("sc.tratamiento_id=?"); args.append(tratamiento_id)
    q = ("SELECT sc.*, up.nombre paciente, ue.nombre especialista, t.diagnostico tratamiento_diagnostico "
         "FROM sesiones_clinicas sc "
         "JOIN pacientes p ON p.id=sc.paciente_id JOIN usuarios up ON up.id=p.usuario_id "
         "JOIN especialistas e ON e.id=sc.especialista_id JOIN usuarios ue ON ue.id=e.usuario_id "
         "LEFT JOIN tratamientos t ON t.id=sc.tratamiento_id "
         "WHERE " + " AND ".join(where) + " ORDER BY sc.fecha DESC, sc.id DESC")
    return rows(q, args)

@app.get("/api/sesiones-clinicas")
def sesiones_clinicas(paciente_id: Optional[int] = None, tratamiento_id: Optional[int] = None, u=Depends(user)):
    if u["rol"] == "admin":
        return _sesiones_clinicas(pid=paciente_id, tratamiento_id=tratamiento_id)
    if u["rol"] == "especialista":
        eid = perfil(u, "especialistas")
        if paciente_id:
            asegurar_paciente(u, paciente_id)
            return _sesiones_clinicas(pid=paciente_id, eid=eid, tratamiento_id=tratamiento_id)
        return _sesiones_clinicas(eid=eid, tratamiento_id=tratamiento_id)
    if u["rol"] == "paciente":
        pid = perfil(u, "pacientes")
        return _sesiones_clinicas(pid=pid, tratamiento_id=tratamiento_id)
    raise HTTPException(403, "No tienes permiso")

@app.post("/api/sesiones-clinicas")
def sesion_clinica_nueva(b: SesionClinicaIn, request: Request, u=Depends(need("admin", "especialista"))):
    if not one("SELECT 1 FROM pacientes WHERE id=?", (b.paciente_id,)):
        raise HTTPException(404, "Paciente no encontrado")
    if u["rol"] == "especialista":
        eid = perfil(u, "especialistas")
        if not especialista_tiene_paciente(eid, b.paciente_id):
            raise HTTPException(403, "Este paciente no está asignado a ti")
        b_especialista = eid
    else:
        b_especialista = b.especialista_id
        if not b_especialista:
            raise HTTPException(422, "Selecciona un especialista")
        if not one("SELECT 1 FROM especialistas WHERE id=?", (b_especialista,)):
            raise HTTPException(404, "Especialista no encontrado")
    if b.tratamiento_id:
        t = one("SELECT * FROM tratamientos WHERE id=?", (b.tratamiento_id,))
        if not t: raise HTTPException(404, "Tratamiento no encontrado")
        if t["paciente_id"] != b.paciente_id: raise HTTPException(422, "El tratamiento no pertenece al paciente")
        if u["rol"] == "especialista" and t["especialista_id"] != b_especialista:
            raise HTTPException(403, "Tratamiento no autorizado")
    if b.cita_id:
        c = one("SELECT * FROM citas WHERE id=?", (b.cita_id,))
        if not c: raise HTTPException(404, "Cita no encontrada")
        if c["paciente_id"] != b.paciente_id: raise HTTPException(422, "La cita no pertenece al paciente")
        if u["rol"] == "especialista" and c["especialista_id"] != b_especialista:
            raise HTTPException(403, "Cita no autorizada")
    sid = run("INSERT INTO sesiones_clinicas(tratamiento_id,cita_id,paciente_id,especialista_id,fecha,numero_sesion,objetivo,actividades,observaciones,evolucion,recomendaciones,proxima_sesion) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
              (b.tratamiento_id, b.cita_id, b.paciente_id, b_especialista, b.fecha, b.numero_sesion, b.objetivo, b.actividades, b.observaciones, b.evolucion, b.recomendaciones, b.proxima_sesion))
    # actualizar contador de sesiones completadas si hay tratamiento
    if b.tratamiento_id:
        try:
            n = one("SELECT COUNT(*) n FROM sesiones_clinicas WHERE tratamiento_id=?", (b.tratamiento_id,))["n"]
            run("UPDATE tratamientos SET sesiones_completadas=? WHERE id=?", (int(n), b.tratamiento_id))
        except Exception:
            logger.exception("No se pudo actualizar sesiones_completadas")
    auditar("sesion_clinica_creada", usuario=u, tabla="sesiones_clinicas", registro_id=sid,
            detalle={"paciente_id": b.paciente_id, "especialista_id": b_especialista, "tratamiento_id": b.tratamiento_id, "cita_id": b.cita_id},
            request=request)
    return {"id": sid}

@app.get("/api/pacientes/{pid}/expediente")
def expediente_paciente(pid: int, u=Depends(user)):
    asegurar_paciente(u, pid, permitir_paciente=True)
    base = hist(pid)
    base["sesiones_clinicas"] = _sesiones_clinicas(pid=pid)
    base["documentos"] = rows("SELECT d.id,d.paciente_id,d.nombre,d.tipo,d.creado,d.subido_por,u.nombre subido_por_nombre "
                              "FROM documentos_paciente d LEFT JOIN usuarios u ON u.id=d.subido_por WHERE d.paciente_id=? ORDER BY d.id DESC", (pid,))
    base["paciente"] = one("SELECT p.*,u.nombre,u.email,u.telefono,u.activo,u.foto,u.rol FROM pacientes p JOIN usuarios u ON u.id=p.usuario_id WHERE p.id=?", (pid,))
    return base

@app.get("/api/mi-expediente")
def mi_expediente(u=Depends(need("paciente"))):
    pid = perfil(u, "pacientes")
    return expediente_paciente(pid, u)

@app.get("/api/pacientes/{pid}/documentos")
def documentos_paciente(pid: int, u=Depends(user)):
    asegurar_paciente(u, pid, permitir_paciente=True)
    return rows("SELECT d.id,d.paciente_id,d.nombre,d.tipo,d.creado,d.subido_por,u.nombre subido_por_nombre "
                "FROM documentos_paciente d LEFT JOIN usuarios u ON u.id=d.subido_por WHERE d.paciente_id=? ORDER BY d.id DESC", (pid,))

@app.post("/api/pacientes/{pid}/documentos")
async def subir_documento_paciente(pid: int, request: Request, file: UploadFile = File(...), u=Depends(need("admin","especialista"))):
    asegurar_paciente(u, pid, permitir_paciente=False)
    nombre = os.path.basename(file.filename or "documento")
    if not nombre: raise HTTPException(422, "Nombre de archivo inválido")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(422, "El archivo no debe superar 10 MB")
    ext = os.path.splitext(nombre)[1].lower()
    permitidos = {".pdf",".png",".jpg",".jpeg",".webp",".txt",".doc",".docx",".xls",".xlsx"}
    if ext not in permitidos:
        raise HTTPException(422, "Tipo de archivo no permitido")
    os.makedirs(DOCS_DIR, exist_ok=True)
    safe = f"p{pid}_{secrets.token_hex(8)}{ext}"
    ruta_abs = os.path.join(DOCS_DIR, safe)
    with open(ruta_abs, "wb") as fh:
        fh.write(data)
    ruta_rel = f"privado/documentos/{safe}"
    doc_id = run("INSERT INTO documentos_paciente(paciente_id,nombre,ruta,tipo,subido_por) VALUES(?,?,?,?,?)",
                 (pid, nombre[:255], ruta_rel, (file.content_type or ext.lstrip('.'))[:80], u["id"]))
    auditar("documento_paciente_subido", usuario=u, tabla="documentos_paciente", registro_id=doc_id,
            detalle={"paciente_id": pid, "nombre": nombre[:255]}, request=request)
    return {"id": doc_id, "nombre": nombre[:255], "tipo": (file.content_type or ext.lstrip('.'))[:80]}

@app.get("/api/documentos/{doc_id}/descargar")
def descargar_documento(doc_id: int, u=Depends(user)):
    d = one("SELECT * FROM documentos_paciente WHERE id=?", (doc_id,))
    if not d: raise HTTPException(404, "Documento no encontrado")
    asegurar_paciente(u, d["paciente_id"], permitir_paciente=True)
    ruta_rel = d.get("ruta") or ""
    # ruta segura: solo dentro de DOCS_DIR
    nombre_arch = os.path.basename(ruta_rel.replace("\\", "/"))
    ruta_abs = os.path.join(DOCS_DIR, nombre_arch)
    if not os.path.isfile(ruta_abs):
        raise HTTPException(404, "Archivo no disponible")
    auditar("documento_paciente_descargado", usuario=u, tabla="documentos_paciente", registro_id=doc_id,
            detalle={"paciente_id": d["paciente_id"]}, request=None)
    return FileResponse(ruta_abs, filename=d.get("nombre") or nombre_arch)

@app.post("/api/evaluaciones")
def evaluar(b: EvalIn, request: Request, u=Depends(need("admin", "especialista"))):
    c = mi_cita(b.cita_id, u)
    id = run("INSERT INTO evaluaciones(cita_id,paciente_id,especialista_id,fecha,evaluacion,observaciones,indicaciones,progreso) VALUES(?,?,?,?,?,?,?,?)",
             (c["id"], c["paciente_id"], c["especialista_id"], c["fecha"], b.evaluacion, b.observaciones, b.indicaciones, b.progreso))
    if c["estado"] in ("pendiente", "confirmada"): run("UPDATE citas SET estado='atendida' WHERE id=?", (c["id"],))
    auditar("evaluacion_creada", usuario=u, tabla="evaluaciones", registro_id=id,
            detalle={"cita_id": c["id"], "paciente_id": c["paciente_id"], "progreso": b.progreso}, request=request)
    return {"id": id}

@app.get("/api/tratamientos")
def tratamientos(u=Depends(user)):
    if u["rol"] == "paciente": return rows(TRAT + " WHERE t.paciente_id=? ORDER BY t.inicio DESC", (perfil(u, "pacientes"),))
    if u["rol"] == "especialista": return rows(TRAT + " WHERE t.especialista_id=? ORDER BY t.inicio DESC", (perfil(u, "especialistas"),))
    return rows(TRAT + " ORDER BY t.inicio DESC")

@app.post("/api/tratamientos")
def trat_nuevo(b: TratIn, u=Depends(need("admin", "especialista"))):
    eid = perfil(u, "especialistas") if u["rol"] == "especialista" else b.especialista_id
    if not b.paciente_id or not eid: raise HTTPException(422, "Selecciona paciente y especialista")
    return {"id": run("INSERT INTO tratamientos(paciente_id,especialista_id,diagnostico,sesiones_total,estado,indicaciones,inicio) VALUES(?,?,?,?,?,?,?)",
                      (b.paciente_id, eid, b.diagnostico, b.sesiones_total, b.estado, b.indicaciones, dt.date.today().isoformat()))}

@app.put("/api/tratamientos/{id}")
def trat_up(id: int, b: TratIn, u=Depends(need("admin", "especialista"))):
    t = one("SELECT * FROM tratamientos WHERE id=?", (id,))
    if not t or (u["rol"] == "especialista" and t["especialista_id"] != perfil(u, "especialistas")): raise HTTPException(403, "Tratamiento no disponible")
    run("UPDATE tratamientos SET diagnostico=?,sesiones_total=?,estado=?,indicaciones=? WHERE id=?", (b.diagnostico, b.sesiones_total, b.estado, b.indicaciones, id))
    return {"ok": True}

@app.delete("/api/tratamientos/{id}")
def trat_del(id: int, u=Depends(need("admin"))):
    run("DELETE FROM tratamientos WHERE id=?", (id,)); return {"ok": True}

# ---------- administración ----------
@app.get("/api/admin/pacientes")
def a_pac(u=Depends(need("admin"))): return rows(PAC + " ORDER BY u.nombre")

@app.get("/api/admin/especialistas")
def a_esp(u=Depends(need("admin"))):
    return rows("SELECT e.id,u.nombre,u.email,u.telefono,u.activo,e.terapia_id,t.nombre terapia,e.cmp,e.bio FROM especialistas e "
                "JOIN usuarios u ON u.id=e.usuario_id JOIN terapias t ON t.id=e.terapia_id ORDER BY u.nombre")

@app.post("/api/admin/pacientes")
def a_pac_new(p: Persona, request: Request, u=Depends(need("admin"))):
    r = crear_persona(p, "paciente")
    auditar("usuario_creado", usuario=u, tabla="pacientes", registro_id=r["id"],
            detalle={"email": p.email, "rol": "paciente"}, request=request)
    return r

@app.post("/api/admin/especialistas")
def a_esp_new(p: Persona, request: Request, u=Depends(need("admin"))):
    r = crear_persona(p, "especialista")
    auditar("usuario_creado", usuario=u, tabla="especialistas", registro_id=r["id"],
            detalle={"email": p.email, "rol": "especialista"}, request=request)
    return r

# ---------- administradores (solo los crean otros administradores) ----------
@app.get("/api/admin/admins")
def a_adm(u=Depends(need("admin"))):
    return rows("SELECT id,nombre,email,telefono,activo FROM usuarios WHERE rol='admin' ORDER BY nombre")

@app.post("/api/admin/admins")
def a_adm_new(p: Persona, request: Request, u=Depends(need("admin"))):
    if not p.password: raise HTTPException(422, "La contraseña es obligatoria")
    pw_ok(p.password)
    uid = run("INSERT INTO usuarios(nombre,email,pw,rol,telefono,activo) VALUES(?,?,?,?,?,?)",
              (p.nombre, p.email.lower(), hp(p.password), "admin", p.telefono, 1 if p.activo is None else p.activo))
    auditar("admin_creado", usuario=u, tabla="usuarios", registro_id=uid,
            detalle={"email": p.email}, request=request)
    return {"id": uid}

@app.put("/api/admin/admins/{id}")
def a_adm_up(id: int, p: Persona, request: Request, u=Depends(need("admin"))):
    r = one("SELECT id,activo FROM usuarios WHERE id=? AND rol='admin'", (id,))
    if not r: raise HTTPException(404, "Administrador no encontrado")
    if r["activo"] and p.activo == 0 and id == u["id"]:
        raise HTTPException(422, "No puedes desactivar tu propia cuenta")
    if r["activo"] and p.activo == 0 and one("SELECT COUNT(*) n FROM usuarios WHERE rol='admin' AND activo=1")["n"] <= 1:
        raise HTTPException(422, "Debe quedar al menos un administrador activo")
    run("UPDATE usuarios SET nombre=?,email=?,telefono=?,activo=COALESCE(?,activo) WHERE id=?",
        (p.nombre, p.email.lower(), p.telefono, p.activo, id))
    if p.password: pw_ok(p.password); run("UPDATE usuarios SET pw=? WHERE id=?", (hp(p.password), id))
    auditar("admin_actualizado", usuario=u, tabla="usuarios", registro_id=id,
            detalle={"email": p.email, "activo": p.activo, "password_cambiada": bool(p.password)},
            request=request)
    return {"ok": True}

def persona_up(tabla, id, p: Persona):
    r = one(f"SELECT usuario_id FROM {tabla} WHERE id=?", (id,))
    if not r: raise HTTPException(404, "No encontrado")
    uid = r["usuario_id"]
    run("UPDATE usuarios SET nombre=?,email=?,telefono=?,activo=COALESCE(?,activo) WHERE id=?", (p.nombre, p.email.lower(), p.telefono, p.activo, uid))
    if p.password: pw_ok(p.password); run("UPDATE usuarios SET pw=? WHERE id=?", (hp(p.password), uid))
    if tabla == "pacientes": run("UPDATE pacientes SET dni=?,nacimiento=?,direccion=? WHERE id=?", (p.dni, p.nacimiento, p.direccion, id))
    else: run("UPDATE especialistas SET terapia_id=COALESCE(?,terapia_id),cmp=?,bio=? WHERE id=?", (p.terapia_id, p.cmp, p.bio, id))
    return {"ok": True}

@app.put("/api/admin/pacientes/{id}")
def a_pac_up(id: int, p: Persona, request: Request, u=Depends(need("admin"))):
    r = persona_up("pacientes", id, p)
    auditar("paciente_actualizado", usuario=u, tabla="pacientes", registro_id=id,
            detalle={"email": p.email, "password_cambiada": bool(p.password)}, request=request)
    return r

@app.put("/api/admin/especialistas/{id}")
def a_esp_up(id: int, p: Persona, request: Request, u=Depends(need("admin"))):
    r = persona_up("especialistas", id, p)
    auditar("especialista_actualizado", usuario=u, tabla="especialistas", registro_id=id,
            detalle={"email": p.email, "telefono": p.telefono, "terapia_id": p.terapia_id,
                     "password_cambiada": bool(p.password)}, request=request)
    return r

@app.delete("/api/admin/{tipo}/{id}")
def a_desactivar(tipo: str, id: int, request: Request, u=Depends(need("admin"))):
    if tipo == "admins":
        r = one("SELECT id,activo FROM usuarios WHERE id=? AND rol='admin'", (id,))
        if not r: raise HTTPException(404, "Administrador no encontrado")
        if id == u["id"]: raise HTTPException(422, "No puedes desactivar tu propia cuenta")
        if r["activo"] and one("SELECT COUNT(*) n FROM usuarios WHERE rol='admin' AND activo=1")["n"] <= 1:
            raise HTTPException(422, "Debe quedar al menos un administrador activo")
        run("UPDATE usuarios SET activo=0 WHERE id=?", (id,))
        auditar("admin_desactivado", usuario=u, tabla="usuarios", registro_id=id, request=request)
        return {"ok": True}
    if tipo in ("pacientes", "especialistas"):  # se desactiva para conservar el historial clínico
        run(f"UPDATE usuarios SET activo=0 WHERE id=(SELECT usuario_id FROM {tipo} WHERE id=?)", (id,))
        auditar("usuario_desactivado", usuario=u, tabla=tipo, registro_id=id, request=request)
        return {"ok": True}
    r = borrar(tipo, id)
    auditar("admin_registro_eliminado", usuario=u, tabla=tipo, registro_id=id, request=request)
    return r

RES = {"terapias": ["nombre", "descripcion", "precio", "activo"], "servicios": ["nombre", "duracion_min", "precio", "descripcion", "activo"], "salas": ["nombre", "tipo", "activo"],
       "equipos": ["nombre", "sala_id", "estado", "prox_mantenimiento"], "horarios": ["especialista_id", "dia", "inicio", "fin"],
       "mensajes": ["nombre", "email", "mensaje"]}
LIST = {"horarios": "SELECT h.*,u.nombre especialista FROM horarios h JOIN especialistas e ON e.id=h.especialista_id JOIN usuarios u ON u.id=e.usuario_id ORDER BY u.nombre,dia,inicio",
        "equipos": "SELECT q.*,s.nombre sala FROM equipos q LEFT JOIN salas s ON s.id=q.sala_id ORDER BY q.nombre",
        "mensajes": "SELECT * FROM mensajes ORDER BY id DESC"}

def datos(r, d):
    if r not in RES: raise HTTPException(404, "Recurso desconocido")
    d = {k: (None if d.get(k) == "" else d.get(k)) for k in RES[r]}
    if r == "horarios":
        if not (isinstance(d["dia"], int) and 0 <= d["dia"] <= 6 and re.match(HORA, d["inicio"] or "") and re.match(HORA, d["fin"] or "") and d["inicio"] < d["fin"]):
            raise HTTPException(422, "Revisa el día y que la hora de inicio sea menor a la de fin (HH:MM)")
    if r in ("terapias", "servicios", "salas", "equipos") and not (d["nombre"] or "").strip(): raise HTTPException(422, "El nombre es obligatorio")
    if r in ("terapias","servicios"):
        try: d["precio"] = round(float(d.get("precio") or 0), 2)
        except (TypeError, ValueError): raise HTTPException(422, "El precio debe ser un número")
        if d["precio"] < 0: raise HTTPException(422, "El precio no puede ser negativo")
        if r == "terapias" and d["precio"] <= 0: raise HTTPException(422, "El precio debe ser mayor a 0")
    return d

@app.get("/api/admin/stats")
def stats(u=Depends(need("admin"))):
    hoy = dt.date.today().isoformat()
    mes = hoy[:7]
    # rangos de ingresos
    if MYSQL:
        dia_sql = "DATE(COALESCE(pagado_en,creado))=%s"
        sem_sql = "YEARWEEK(COALESCE(pagado_en,creado),1)=YEARWEEK(%s,1)"
        mes_sql = "DATE_FORMAT(COALESCE(pagado_en,creado),'%%Y-%%m')=%s"
        nuevos_mes_sql = "DATE_FORMAT(u_creado.creado,'%%Y-%%m')=%s" if False else None
    else:
        dia_sql = "date(COALESCE(pagado_en,creado))=?"
        sem_sql = "strftime('%Y-%W',COALESCE(pagado_en,creado))=strftime('%Y-%W',?)"
        mes_sql = "strftime('%Y-%m',COALESCE(pagado_en,creado))=?"
    # nuevos pacientes del mes: usamos usuarios.creado si existe, sino fallback 0
    try:
        if MYSQL:
            nuevos_mes = one("SELECT COUNT(*) n FROM pacientes p JOIN usuarios u ON u.id=p.usuario_id WHERE DATE_FORMAT(p.id*0+CURRENT_DATE,'%%Y-%%m')=%s AND 1=0", (mes,))["n"]
        else:
            nuevos_mes = 0
    except Exception:
        nuevos_mes = 0
    # mejor intento con usuarios.creado / created
    try:
        ucols = _columnas_mysql("usuarios") if MYSQL else _columnas_sqlite("usuarios")
        ccol = "creado" if "creado" in ucols else ("created_at" if "created_at" in ucols else None)
        if ccol:
            if MYSQL:
                nuevos_mes = one(f"SELECT COUNT(*) n FROM pacientes p JOIN usuarios u ON u.id=p.usuario_id WHERE u.rol='paciente' AND DATE_FORMAT(u.{ccol},'%Y-%m')=%s", (mes,))["n"]
            else:
                nuevos_mes = one(f"SELECT COUNT(*) n FROM pacientes p JOIN usuarios u ON u.id=p.usuario_id WHERE u.rol='paciente' AND strftime('%Y-%m',u.{ccol})=?", (mes,))["n"]
    except Exception:
        pass
    def ingreso(where_sql, param):
        try:
            r = one(f"SELECT COALESCE(SUM(monto),0) n FROM pagos WHERE estado='pagado' AND {where_sql}", (param,))
            return float(r["n"] or 0)
        except Exception:
            return 0.0
    ingresos = {"diario": ingreso(dia_sql, hoy), "semanal": ingreso(sem_sql, hoy), "mensual": ingreso(mes_sql, mes)}
    base = {
        "pacientes": one("SELECT COUNT(*) n FROM pacientes p JOIN usuarios u ON u.id=p.usuario_id WHERE u.activo=1")["n"],
        "especialistas": one("SELECT COUNT(*) n FROM especialistas e JOIN usuarios u ON u.id=e.usuario_id WHERE u.activo=1")["n"],
        "hoy": one("SELECT COUNT(*) n FROM citas WHERE fecha=? AND estado<>'cancelada'", (hoy,))["n"],
        "pendientes": one("SELECT COUNT(*) n FROM citas WHERE estado='pendiente'")["n"],
        "completadas": one("SELECT COUNT(*) n FROM citas WHERE estado='atendida'")["n"],
        "canceladas": one("SELECT COUNT(*) n FROM citas WHERE estado='cancelada'")["n"],
        "nuevos_pacientes_mes": nuevos_mes,
        "ingresos": ingresos,
        "tratamientos_activos": one("SELECT COUNT(*) n FROM tratamientos WHERE estado='activo'")["n"],
        "pacientes_seguimiento": one("SELECT COUNT(DISTINCT paciente_id) n FROM tratamientos WHERE estado='activo'")["n"],
        "mantenimiento": one("SELECT COUNT(*) n FROM equipos WHERE estado<>'operativo'")["n"],
        "por_estado": rows("SELECT estado k,COUNT(*) n FROM citas GROUP BY estado"),
        "por_terapia": rows("SELECT t.nombre k,COUNT(*) n FROM citas c JOIN especialistas e ON e.id=c.especialista_id JOIN terapias t ON t.id=e.terapia_id "
                            "WHERE c.estado<>'cancelada' GROUP BY t.id"),
    }
    return base

@app.get("/api/admin/ocupacion")
def ocupacion(fecha: str = Query(pattern=FECHA), u=Depends(need("admin"))):
    return {"salas": rows("SELECT s.id,s.nombre,s.activo,(SELECT COUNT(*) FROM equipos q WHERE q.sala_id=s.id AND q.estado='operativo') eq_ok,"
                          "(SELECT COUNT(*) FROM equipos q WHERE q.sala_id=s.id AND q.estado<>'operativo') eq_mant FROM salas s"),
            "uso": rows("SELECT sala_id,hora FROM citas WHERE fecha=? AND estado<>'cancelada'", (fecha,))}

def _fecha_auditoria():
    """Devuelve la columna de fecha real (creado_en en MariaDB, creado en SQLite)."""
    if MYSQL:
        return "creado_en"
    return "creado" if "creado" in _columnas_sqlite("logs_auditoria") else "creado_en"

@app.get("/api/admin/auditoria")
def admin_auditoria(accion: Optional[str] = None, usuario_id: Optional[int] = None,
                    q: Optional[str] = None, desde: Optional[str] = Query(None, pattern=FECHA),
                    hasta: Optional[str] = Query(None, pattern=FECHA),
                    limite: int = Query(100, ge=1, le=500), pagina: int = Query(1, ge=1),
                    u=Depends(need("admin"))):
    fc = _fecha_auditoria()
    where, args = ["1=1"], []
    if accion:
        where.append("l.accion=?"); args.append(accion)
    if usuario_id:
        where.append("l.usuario_id=?"); args.append(usuario_id)
    if desde:
        where.append("l.%s >= ?" % fc); args.append(desde + " 00:00:00")
    if hasta:
        where.append("l.%s <= ?" % fc); args.append(hasta + " 23:59:59")
    if q:
        like = "%" + q.strip() + "%"
        where.append("(l.accion LIKE ? OR l.detalle LIKE ? OR us.nombre LIKE ? OR us.email LIKE ?)")
        args.extend([like, like, like, like])
    w = " AND ".join(where)
    total = one("SELECT COUNT(*) n FROM logs_auditoria l LEFT JOIN usuarios us ON us.id=l.usuario_id "
                "WHERE " + w, args)["n"]
    items = rows("SELECT l.id,l.usuario_id,l.accion,l.tabla_afectada,l.registro_id,l.detalle,l.ip_origen,"
                 "l.%s fecha,us.nombre usuario,us.email correo FROM logs_auditoria l "
                 "LEFT JOIN usuarios us ON us.id=l.usuario_id WHERE %s "
                 "ORDER BY l.%s DESC,l.id DESC LIMIT ? OFFSET ?" % (fc, w, fc),
                 [*args, limite, (pagina - 1) * limite])
    return {"total": total, "pagina": pagina, "limite": limite, "items": items}

@app.get("/api/admin/auditoria/acciones")
def admin_auditoria_acciones(u=Depends(need("admin"))):
    return rows("SELECT accion,COUNT(*) n FROM logs_auditoria GROUP BY accion ORDER BY accion")

@app.get("/api/admin/riesgo")
def admin_riesgo(dias: Optional[int] = Query(None, ge=1, le=3650),
                 ausencias: Optional[int] = Query(None, ge=1, le=100),
                 u=Depends(need("admin"))):
    """Pacientes con riesgo de fuga por inactividad o inasistencias."""
    dias_umbral = dias or RIESGO_DIAS_UMBRAL
    aus_umbral = ausencias or RIESGO_AUSENCIAS_UMBRAL
    hoy = dt.date.today()
    base = rows(
        "SELECT p.id,u.nombre,u.email,u.telefono,"
        "(SELECT MAX(c.fecha) FROM citas c WHERE c.paciente_id=p.id AND c.estado='atendida') ultima_asistencia,"
        "(SELECT COUNT(*) FROM citas c WHERE c.paciente_id=p.id AND c.estado='ausente') ausencias,"
        "(SELECT COUNT(*) FROM citas c WHERE c.paciente_id=p.id AND c.estado<>'cancelada') total_citas,"
        "(SELECT MIN(c.fecha) FROM citas c WHERE c.paciente_id=p.id AND c.estado IN ('pendiente','confirmada') "
        "AND c.fecha>=?) proxima_cita "
        "FROM pacientes p JOIN usuarios u ON u.id=p.usuario_id WHERE u.activo=1", (hoy.isoformat(),))
    resultado = []
    for p in base:
        ultima = str(p["ultima_asistencia"])[:10] if p["ultima_asistencia"] else None
        dias_sin = None
        if ultima:
            try:
                dias_sin = (hoy - dt.date.fromisoformat(ultima)).days
            except ValueError:
                dias_sin = None
        motivos = []
        if dias_sin is not None and dias_sin >= dias_umbral:
            motivos.append("Sin asistencia hace %d días" % dias_sin)
        if not ultima and p["total_citas"]:
            motivos.append("Sin asistencias registradas")
        if p["ausencias"] >= aus_umbral:
            motivos.append("%d inasistencias" % p["ausencias"])
        if not motivos:
            continue
        if (p["ausencias"] >= aus_umbral or (not ultima and p["total_citas"])
                or (dias_sin is not None and dias_sin >= dias_umbral)):
            riesgo = "alto"
        elif (dias_sin is not None and dias_sin >= max(1, dias_umbral // 2)) or p["ausencias"] > 0:
            riesgo = "medio"
        else:
            riesgo = "bajo"
        resultado.append({**p, "ultima_asistencia": ultima, "dias_sin_asistencia": dias_sin,
                          "proxima_cita": str(p["proxima_cita"])[:10] if p["proxima_cita"] else None,
                          "riesgo": riesgo, "motivos": motivos})
    resultado.sort(key=lambda x: ({"alto": 0, "medio": 1, "bajo": 2}[x["riesgo"]],
                                  -(x["ausencias"] or 0), -(x["dias_sin_asistencia"] or 0)))
    return {"dias_umbral": dias_umbral, "ausencias_umbral": aus_umbral,
            "total": len(resultado), "pacientes": resultado}

@app.get("/api/admin/{r}")
def a_list(r: str, u=Depends(need("admin"))):
    if r not in RES: raise HTTPException(404, "Recurso desconocido")
    return rows(LIST.get(r, f"SELECT * FROM {r}"))

@app.post("/api/admin/{r}")
def a_new(r: str, d: dict, request: Request, u=Depends(need("admin"))):
    d = datos(r, d); k = list(d)
    rid = run(f"INSERT INTO {r}({','.join(k)}) VALUES({','.join('?' * len(k))})", [d[x] for x in k])
    auditar("precio_creado" if r == "terapias" else "admin_registro_creado", usuario=u, tabla=r,
            registro_id=rid, detalle=d if r == "terapias" else None, request=request)
    return {"id": rid}

@app.put("/api/admin/{r}/{id}")
def a_up(r: str, id: int, d: dict, request: Request, u=Depends(need("admin"))):
    anterior = one(f"SELECT * FROM {r} WHERE id=?", (id,)) if r == "terapias" else None
    d = datos(r, d); run(f"UPDATE {r} SET {','.join(k + '=?' for k in d)} WHERE id=?", [*d.values(), id])
    if r == "terapias":
        auditar("precio_actualizado", usuario=u, tabla=r, registro_id=id,
                detalle={"anterior": dict(anterior) if anterior else None, "nuevo": d}, request=request)
    else:
        auditar("admin_registro_actualizado", usuario=u, tabla=r, registro_id=id, detalle=d, request=request)
    return {"ok": True}

def borrar(r, id):
    if r not in RES: raise HTTPException(404, "Recurso desconocido")
    try:
        with conn() as c: c.execute(f"DELETE FROM {r} WHERE id=?", (id,))
    except DBIntegrityError:
        raise HTTPException(409, "No se puede eliminar: tiene citas o registros asociados. Desactívalo en su lugar")
    return {"ok": True}

# ---------- datos de demostración ----------
def _seed_password(variable, email):
    valor = os.getenv(variable, "").strip()
    if valor:
        return valor
    valor = secrets.token_urlsafe(12)
    print("[seed] %s: contraseña temporal %s (define %s para fijarla)" % (email, valor, variable))
    return valor

def seed():
    d0 = dt.date.today(); f = lambda n: (d0 + dt.timedelta(days=n)).isoformat()
    # Catálogo copiado de la BD anterior del proyecto: especialidades y servicios.
    for a, b in [("Fisioterapia", "Sesiones de fisioterapia, 30 min por sesión"),
                 ("Rehabilitación", "Rehabilitación integral y funcional"),
                 ("Masoterapia", "Sesiones de masoterapia, 45 min por sesión")]:
        run("INSERT INTO terapias(nombre,descripcion) VALUES(?,?)", (a, b))
    for n, m in [("Fisioterapia", 30), ("Masoterapia", 45)]:
        run("INSERT INTO servicios(nombre,duracion_min) VALUES(?,?)", (n, m))
    admin_pw = _seed_password("ADMIN_PASSWORD", "admin@moova.pe")
    doctor_pw = _seed_password("SEED_DOCTOR_PASSWORD", "dra.quispe@moova.pe")
    paciente_pw = _seed_password("SEED_PACIENTE_PASSWORD", "paciente@moova.pe")
    run("INSERT INTO usuarios(nombre,email,pw,rol) VALUES(?,?,?,?)", ("Administración MOOVA", "admin@moova.pe", hp(admin_pw), "admin"))
    dpw = hp(doctor_pw)
    for n, em, t, cmp, bio in [("Lic. Becky Ventosilla", "dra.quispe@moova.pe", 1, "CTMP 10234", "Especialista en lesiones de rodilla y columna. 9 años de experiencia."),
                               ("Lic. Bryan Navarro", "marco.huaman@moova.pe", 2, "CTMP 11877", "Neurorehabilitación del adulto, marcha y equilibrio."),
                               ("Lic. Myriam Trigoso", "andrea.rojas@moova.pe", 3, "CTMP 12456", "Readaptación deportiva y prevención de recaídas."),
                               ("Lic. Diego Salas", "diego.salas@moova.pe", 2, "CTMP 13092", "Estimulación motriz y terapia lúdica infantil.")]:
        uid = run("INSERT INTO usuarios(nombre,email,pw,rol) VALUES(?,?,?,?)", (n, em, dpw, "especialista"))
        eid = run("INSERT INTO especialistas(usuario_id,terapia_id,cmp,bio) VALUES(?,?,?,?)", (uid, t, cmp, bio))
        for dia in range(5):
            for i, e in (("08:00", "13:00"), ("15:00", "19:00")): run("INSERT INTO horarios(especialista_id,dia,inicio,fin) VALUES(?,?,?,?)", (eid, dia, i, e))
    for n, t in [("Sala Movimiento 1", "Fisioterapia"), ("Sala Movimiento 2", "Fisioterapia"), ("Gimnasio terapéutico", "Ejercicio"), ("Sala Neuro", "Neurorehabilitación")]:
        run("INSERT INTO salas(nombre,tipo) VALUES(?,?)", (n, t))
    for n, s, e, m in [("Ultrasonido terapéutico", 1, "operativo", f(60)), ("Electroestimulador TENS", 1, "operativo", f(5)), ("Barras paralelas", 3, "operativo", f(90)),
                       ("Cinta de marcha", 3, "mantenimiento", f(3)), ("Láser terapéutico", 2, "operativo", f(45)), ("Exoesqueleto de marcha", 4, "operativo", f(30))]:
        run("INSERT INTO equipos(nombre,sala_id,estado,prox_mantenimiento) VALUES(?,?,?,?)", (n, s, e, m))
    ppw = hp(paciente_pw)
    for n, em, dni in [("Carlos Mendoza", "paciente@moova.pe", "72345678"), ("Rosa Paucar", "rosa.paucar@moova.pe", "41234567")]:
        uid = run("INSERT INTO usuarios(nombre,email,pw,rol,telefono) VALUES(?,?,?,?,?)", (n, em, ppw, "paciente", "964000111"))
        run("INSERT INTO pacientes(usuario_id,dni) VALUES(?,?)", (uid, dni))
    for p, e, s, fe, h, es, mo in [(1, 1, 1, f(-14), "09:00", "atendida", "Dolor de tobillo tras torcedura"), (1, 1, 1, f(-7), "09:00", "atendida", "Control de evolución"),
                                   (1, 1, 1, f(1), "10:00", "pendiente", "Sesión de fortalecimiento"), (2, 1, 2, f(0), "15:00", "confirmada", "Dolor lumbar"),
                                   (2, 2, 4, f(2), "11:00", "confirmada", "Evaluación de marcha")]:
        run("INSERT INTO citas(paciente_id,especialista_id,sala_id,fecha,hora,motivo,estado) VALUES(?,?,?,?,?,?,?)", (p, e, s, fe, h, mo, es))
    run("INSERT INTO tratamientos(paciente_id,especialista_id,diagnostico,sesiones_total,indicaciones,inicio) VALUES(1,1,'Esguince de tobillo grado II',10,'Hielo 15 min dos veces al día. Evitar saltos. Hacer los ejercicios de movilidad indicados.',?)", (f(-14),))
    run("INSERT INTO evaluaciones(cita_id,paciente_id,especialista_id,fecha,evaluacion,observaciones,indicaciones,progreso) VALUES(1,1,1,?,'Edema moderado y dolor al apoyar. Flexión dorsal limitada.','Buena respuesta al frío local.','Reposo relativo y hielo.',20)", (f(-14),))
    run("INSERT INTO evaluaciones(cita_id,paciente_id,especialista_id,fecha,evaluacion,observaciones,indicaciones,progreso) VALUES(2,1,1,?,'Edema reducido. Apoya sin dolor.','Inicia fortalecimiento suave.','Ejercicios con banda elástica, 3 series de 12.',45)", (f(-7),))

PAGOS_DDL_MYSQL = """
CREATE TABLE IF NOT EXISTS `pagos` (
  `id` INT NOT NULL AUTO_INCREMENT, `cita_id` INT NOT NULL, `paciente_id` INT NOT NULL,
  `metodo` VARCHAR(20) NOT NULL, `monto` DECIMAL(10,2) NOT NULL,
  `referencia` VARCHAR(80) NOT NULL, `cobro_id` VARCHAR(120) DEFAULT NULL,
  `estado` ENUM('pendiente','pagado','vencido') NOT NULL DEFAULT 'pendiente',
  `transaccion_id` VARCHAR(120) DEFAULT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, `pagado_en` DATETIME DEFAULT NULL,
  `vencido_en` DATETIME DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_pagos_referencia` (`referencia`), KEY `idx_pagos_cita` (`cita_id`),
  KEY `idx_pagos_estado_creado` (`estado`,`creado`),
  CONSTRAINT `fk_pagos_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`),
  CONSTRAINT `fk_pagos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

def _columnas_mysql(tabla):
    return {r["COLUMN_NAME"]: r for r in rows(
        "SELECT COLUMN_NAME,COLUMN_TYPE FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=?", (tabla,))}

def _indice_mysql(tabla, nombre):
    return bool(one("SELECT 1 FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() "
                    "AND TABLE_NAME=? AND INDEX_NAME=?", (tabla, nombre)))

def _columnas_sqlite(tabla):
    return {r["name"] for r in rows("PRAGMA table_info(%s)" % tabla)}

def migrar_pagos():
    """Agrega lo nuevo a una base ya existente sin borrar datos.

    Es idempotente y se ejecuta al arrancar. Funciona igual en MariaDB y en
    SQLite: solo agrega columnas, índices o amplía el ENUM de pagos.
    """
    if MYSQL:
        if not one("SELECT 1 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() "
                   "AND TABLE_NAME='terapias' AND COLUMN_NAME='precio'"):
            run("ALTER TABLE terapias ADD COLUMN precio DECIMAL(10,2) NOT NULL DEFAULT 60.00")
        ucols = _columnas_mysql("usuarios")
        if ucols and "foto" not in ucols:
            run("ALTER TABLE usuarios ADD COLUMN foto VARCHAR(255) DEFAULT NULL")
        cols = _columnas_mysql("pagos")
        if cols and "metodo" not in cols:
            # Tabla `pagos` del esquema anterior (metodo_pago / historial_citas).
            # Se conserva con otro nombre y se crea la nueva; no se pierden filas.
            legacy = "pagos_legacy"
            if one("SELECT 1 FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() "
                   "AND TABLE_NAME=%s", (legacy,)):
                legacy = "pagos_legacy_" + dt.datetime.now().strftime("%Y%m%d%H%M%S")
            run("RENAME TABLE `pagos` TO `%s`" % legacy)
            with conn() as c: c.executescript(PAGOS_DDL_MYSQL)
            cols = _columnas_mysql("pagos")
        if cols:
            tipo_estado = (cols.get("estado") or {}).get("COLUMN_TYPE", "")
            if "vencido" not in tipo_estado:
                run("ALTER TABLE pagos MODIFY COLUMN estado ENUM('pendiente','pagado','vencido') "
                    "NOT NULL DEFAULT 'pendiente'")
            if "vencido_en" not in cols:
                run("ALTER TABLE pagos ADD COLUMN vencido_en DATETIME DEFAULT NULL")
            if not _indice_mysql("pagos", "idx_pagos_estado_creado"):
                run("ALTER TABLE pagos ADD KEY idx_pagos_estado_creado(estado,creado)")
        ccols = _columnas_mysql("citas")
        if ccols:
            if "recordatorio_enviado" not in ccols:
                run("ALTER TABLE citas ADD COLUMN recordatorio_enviado TINYINT(1) NOT NULL DEFAULT 0")
            if "recordatorio_enviado_en" not in ccols:
                run("ALTER TABLE citas ADD COLUMN recordatorio_enviado_en DATETIME DEFAULT NULL")
            if "recordatorio_error" not in ccols:
                run("ALTER TABLE citas ADD COLUMN recordatorio_error VARCHAR(255) DEFAULT NULL")
            if not _indice_mysql("citas", "idx_citas_recordatorio"):
                run("ALTER TABLE citas ADD KEY idx_citas_recordatorio(fecha,estado,recordatorio_enviado)")
        # Tablas de auditoría/notificaciones creadas por instalaciones antiguas.
        lcols = _columnas_mysql("logs_auditoria")
        if lcols:
            for col, ddl in (("usuario_id", "INT DEFAULT NULL"),
                             ("tabla_afectada", "VARCHAR(50) DEFAULT NULL"),
                             ("registro_id", "INT DEFAULT NULL"),
                             ("detalle", "TEXT"),
                             ("ip_origen", "VARCHAR(45) DEFAULT NULL")):
                if col not in lcols:
                    run("ALTER TABLE logs_auditoria ADD COLUMN `%s` %s" % (col, ddl))
            if "creado_en" in lcols and not _indice_mysql("logs_auditoria", "idx_logs_auditoria_creado"):
                run("ALTER TABLE logs_auditoria ADD KEY idx_logs_auditoria_creado(creado_en)")
            if not _indice_mysql("logs_auditoria", "idx_logs_auditoria_accion"):
                run("ALTER TABLE logs_auditoria ADD KEY idx_logs_auditoria_accion(accion)")
        ncols = _columnas_mysql("notificaciones")
        if ncols:
            if "cita_web_id" not in ncols:
                run("ALTER TABLE notificaciones ADD COLUMN cita_web_id INT DEFAULT NULL")
            if not _indice_mysql("notificaciones", "idx_notificaciones_cita"):
                run("ALTER TABLE notificaciones ADD KEY idx_notificaciones_cita(cita_id)")
    else:
        ucols = _columnas_sqlite("usuarios")
        if ucols and "foto" not in ucols:
            run("ALTER TABLE usuarios ADD COLUMN foto TEXT")
        tcols = _columnas_sqlite("terapias")
        if "precio" not in tcols:
            run("ALTER TABLE terapias ADD COLUMN precio REAL NOT NULL DEFAULT 60")
        ccols = _columnas_sqlite("citas")
        if "recordatorio_enviado" not in ccols:
            run("ALTER TABLE citas ADD COLUMN recordatorio_enviado INTEGER NOT NULL DEFAULT 0")
        if "recordatorio_enviado_en" not in ccols:
            run("ALTER TABLE citas ADD COLUMN recordatorio_enviado_en TEXT")
        if "recordatorio_error" not in ccols:
            run("ALTER TABLE citas ADD COLUMN recordatorio_error TEXT")
        pcols = _columnas_sqlite("pagos")
        if pcols and "metodo" not in pcols:
            # `pagos` del esquema anterior en SQLite: se conserva con otro nombre.
            legacy = "pagos_legacy"
            if _columnas_sqlite(legacy):
                legacy = "pagos_legacy_" + dt.datetime.now().strftime("%Y%m%d%H%M%S")
            run("ALTER TABLE pagos RENAME TO %s" % legacy)
            with conn() as c: c.executescript(SCHEMA)
            pcols = _columnas_sqlite("pagos")
        for col, ddl in (("cobro_id", "TEXT"), ("transaccion_id", "TEXT"),
                         ("pagado_en", "TEXT"), ("creado", "TEXT"), ("vencido_en", "TEXT")):
            if col not in pcols:
                run("ALTER TABLE pagos ADD COLUMN %s %s" % (col, ddl))
        lcols = _columnas_sqlite("logs_auditoria")
        for col, ddl in (("usuario_id", "INTEGER"), ("tabla_afectada", "TEXT"),
                         ("registro_id", "INTEGER"), ("detalle", "TEXT"), ("ip_origen", "TEXT")):
            if col not in lcols:
                run("ALTER TABLE logs_auditoria ADD COLUMN %s %s" % (col, ddl))
        ncols = _columnas_sqlite("notificaciones")
        if "cita_web_id" not in ncols:
            run("ALTER TABLE notificaciones ADD COLUMN cita_web_id INTEGER")
        with conn() as c:
            c.execute("CREATE INDEX IF NOT EXISTS ix_citas_recordatorio ON citas(fecha,estado,recordatorio_enviado)")
            c.execute("CREATE INDEX IF NOT EXISTS ix_pagos_estado_creado ON pagos(estado,creado)")
            c.execute("CREATE INDEX IF NOT EXISTS ix_logs_auditoria_accion ON logs_auditoria(accion)")


if not MYSQL and os.path.dirname(DB): os.makedirs(os.path.dirname(DB), exist_ok=True)
with conn() as c:
    c.executescript(MYSQL_SCHEMA if MYSQL else SCHEMA)
    if MYSQL:
        for trig in MYSQL_TRIGGERS: c.execute(trig)
def _tabla_mysql(nombre):
    return bool(one("SELECT 1 FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s", (nombre,)))

def _tabla_sqlite(nombre):
    return bool(one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (nombre,)))

def migrar_mejoras():
    """Migraciones aditivas para mejoras del sistema (idempotente)."""
    if MYSQL:
        # columnas pacientes
        pcols = _columnas_mysql("pacientes")
        for col, ddl in [("antecedentes","ALTER TABLE pacientes ADD COLUMN antecedentes TEXT DEFAULT NULL"),
                         ("contacto_emergencia","ALTER TABLE pacientes ADD COLUMN contacto_emergencia VARCHAR(120) DEFAULT NULL"),
                         ("observaciones_admin","ALTER TABLE pacientes ADD COLUMN observaciones_admin TEXT DEFAULT NULL")]:
            if pcols and col not in pcols: run(ddl)
        ec = _columnas_mysql("especialistas")
        for col, ddl in [("formacion","ALTER TABLE especialistas ADD COLUMN formacion TEXT DEFAULT NULL"),
                         ("experiencia","ALTER TABLE especialistas ADD COLUMN experiencia TEXT DEFAULT NULL")]:
            if ec and col not in ec: run(ddl)
        sc = _columnas_mysql("servicios")
        for col, ddl in [("precio","ALTER TABLE servicios ADD COLUMN precio DECIMAL(10,2) NOT NULL DEFAULT 0.00"),
                         ("descripcion","ALTER TABLE servicios ADD COLUMN descripcion TEXT DEFAULT NULL")]:
            if sc and col not in sc: run(ddl)
        cc = _columnas_mysql("citas")
        for col, ddl in [("servicio_id","ALTER TABLE citas ADD COLUMN servicio_id INT DEFAULT NULL"),
                         ("duracion_min","ALTER TABLE citas ADD COLUMN duracion_min INT DEFAULT NULL"),
                         ("notas","ALTER TABLE citas ADD COLUMN notas TEXT DEFAULT NULL")]:
            if cc and col not in cc: run(ddl)
        tc = _columnas_mysql("tratamientos")
        for col, ddl in [("sesiones_completadas","ALTER TABLE tratamientos ADD COLUMN sesiones_completadas INT NOT NULL DEFAULT 0"),
                         ("servicio_id","ALTER TABLE tratamientos ADD COLUMN servicio_id INT DEFAULT NULL")]:
            if tc and col not in tc: run(ddl)
        # tablas nuevas
        if not _tabla_mysql("sesiones_clinicas"):
            run("""CREATE TABLE IF NOT EXISTS `sesiones_clinicas` (
  `id` INT NOT NULL AUTO_INCREMENT, `tratamiento_id` INT DEFAULT NULL, `cita_id` INT DEFAULT NULL,
  `paciente_id` INT NOT NULL, `especialista_id` INT NOT NULL, `fecha` DATE NOT NULL,
  `numero_sesion` INT DEFAULT NULL, `objetivo` TEXT DEFAULT NULL, `actividades` TEXT DEFAULT NULL,
  `observaciones` TEXT DEFAULT NULL, `evolucion` TEXT DEFAULT NULL, `recomendaciones` TEXT DEFAULT NULL,
  `proxima_sesion` DATE DEFAULT NULL, `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_sesiones_paciente` (`paciente_id`), KEY `idx_sesiones_especialista` (`especialista_id`),
  CONSTRAINT `fk_sesiones_tratamiento` FOREIGN KEY (`tratamiento_id`) REFERENCES `tratamientos` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_sesiones_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_sesiones_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_sesiones_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
        if not _tabla_mysql("documentos_paciente"):
            run("""CREATE TABLE IF NOT EXISTS `documentos_paciente` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `nombre` VARCHAR(255) NOT NULL,
  `ruta` VARCHAR(255) NOT NULL, `tipo` VARCHAR(80) DEFAULT NULL, `subido_por` INT DEFAULT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`), KEY `idx_documentos_paciente` (`paciente_id`),
  CONSTRAINT `fk_documentos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_documentos_usuario` FOREIGN KEY (`subido_por`) REFERENCES `usuarios` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    else:
        pcols = _columnas_sqlite("pacientes")
        for col, ddl in [("antecedentes","ALTER TABLE pacientes ADD COLUMN antecedentes TEXT"),
                         ("contacto_emergencia","ALTER TABLE pacientes ADD COLUMN contacto_emergencia TEXT"),
                         ("observaciones_admin","ALTER TABLE pacientes ADD COLUMN observaciones_admin TEXT")]:
            if pcols and col not in pcols: run(ddl)
        ec = _columnas_sqlite("especialistas")
        for col, ddl in [("formacion","ALTER TABLE especialistas ADD COLUMN formacion TEXT"),
                         ("experiencia","ALTER TABLE especialistas ADD COLUMN experiencia TEXT")]:
            if ec and col not in ec: run(ddl)
        sc = _columnas_sqlite("servicios")
        for col, ddl in [("precio","ALTER TABLE servicios ADD COLUMN precio REAL NOT NULL DEFAULT 0"),
                         ("descripcion","ALTER TABLE servicios ADD COLUMN descripcion TEXT")]:
            if sc and col not in sc: run(ddl)
        cc = _columnas_sqlite("citas")
        for col, ddl in [("servicio_id","ALTER TABLE citas ADD COLUMN servicio_id INTEGER REFERENCES servicios(id)"),
                         ("duracion_min","ALTER TABLE citas ADD COLUMN duracion_min INTEGER"),
                         ("notas","ALTER TABLE citas ADD COLUMN notas TEXT")]:
            if cc and col not in cc: run(ddl)
        tc = _columnas_sqlite("tratamientos")
        for col, ddl in [("sesiones_completadas","ALTER TABLE tratamientos ADD COLUMN sesiones_completadas INTEGER NOT NULL DEFAULT 0"),
                         ("servicio_id","ALTER TABLE tratamientos ADD COLUMN servicio_id INTEGER REFERENCES servicios(id)")]:
            if tc and col not in tc: run(ddl)
        if not _tabla_sqlite("sesiones_clinicas"):
            run("""CREATE TABLE IF NOT EXISTS sesiones_clinicas(id INTEGER PRIMARY KEY AUTOINCREMENT, tratamiento_id INTEGER REFERENCES tratamientos(id),
  cita_id INTEGER REFERENCES citas(id), paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
  especialista_id INTEGER NOT NULL REFERENCES especialistas(id), fecha TEXT NOT NULL,
  numero_sesion INTEGER, objetivo TEXT, actividades TEXT, observaciones TEXT, evolucion TEXT,
  recomendaciones TEXT, proxima_sesion TEXT, creado TEXT DEFAULT CURRENT_TIMESTAMP)""")
        if not _tabla_sqlite("documentos_paciente"):
            run("""CREATE TABLE IF NOT EXISTS documentos_paciente(id INTEGER PRIMARY KEY AUTOINCREMENT, paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
  nombre TEXT NOT NULL, ruta TEXT NOT NULL, tipo TEXT, subido_por INTEGER REFERENCES usuarios(id),
  creado TEXT DEFAULT CURRENT_TIMESTAMP)""")

migrar_pagos()
migrar_mejoras()
if os.getenv("SEED_DEMO", "1") == "1" and not one("SELECT 1 FROM usuarios"): seed()

def _bucle_pagos_vencidos():
    """Ejecuta la liberación de pagos vencidos cada N minutos."""
    while not _scheduler_stop.is_set():
        try:
            liberar_pagos_vencidos()
        except Exception:
            logger.exception("Error al liberar pagos vencidos")
        if _scheduler_stop.wait(PAGOS_VENCIDOS_INTERVALO_MIN * 60):
            break

def _bucle_recordatorios():
    """Envía recordatorios SMS cada N minutos (la función respeta la hora)."""
    while not _scheduler_stop.is_set():
        try:
            enviar_recordatorios()
        except Exception:
            logger.exception("Error al enviar recordatorios SMS")
        if _scheduler_stop.wait(RECORDATORIO_INTERVALO_MIN * 60):
            break

def iniciar_scheduler():
    """Arranca los jobs de fondo (idempotente y desactivable por entorno)."""
    global _scheduler_started
    if _DISABLE_SCHEDULER:
        logger.info("Scheduler desactivado por DISABLE_SCHEDULER=1")
        return
    with _scheduler_lock:
        if _scheduler_started:
            return
        _scheduler_stop.clear()
        if PAGOS_VENCIDOS_ENABLED:
            t = threading.Thread(target=_bucle_pagos_vencidos, name="pagos-vencidos", daemon=True)
            t.start()
            _scheduler_threads.append(t)
        if RECORDATORIOS_ENABLED and (sms.configurado() or sms.dry_run()):
            t = threading.Thread(target=_bucle_recordatorios, name="recordatorios-sms", daemon=True)
            t.start()
            _scheduler_threads.append(t)
        else:
            logger.info("Recordatorios SMS desactivados (RECORDATORIOS_ENABLED/token TextBee)")
        _scheduler_started = True

def detener_scheduler():
    """Detiene los hilos del scheduler al apagar la aplicación."""
    global _scheduler_started
    with _scheduler_lock:
        _scheduler_stop.set()
        hilos = list(_scheduler_threads)
        _scheduler_threads.clear()
        _scheduler_started = False
    for t in hilos:
        t.join(timeout=5)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PRIV_DIR = os.path.join(BASE_DIR, "data_privada")
DOCS_DIR = os.path.join(PRIV_DIR, "documentos")
# Imágenes de la clínica (banner del INICIO, etc.) se sirven desde /imagenes/.
@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(os.path.join(BASE_DIR, "static", "favicon.ico"))

app.mount("/imagenes", StaticFiles(directory=os.path.join(BASE_DIR, "imagenes")), name="imagenes")
app.mount("/", StaticFiles(directory=os.path.join(BASE_DIR, "static"), html=True), name="web")
