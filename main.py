"""MOOVA Clinic - API (FastAPI + MySQL/MariaDB o SQLite). Sirve también el frontend en /static."""
import os, re, json, hmac, secrets, hashlib, threading, urllib.parse, urllib.request, datetime as dt
from contextlib import contextmanager
from typing import Optional
from fastapi import FastAPI, HTTPException, Depends, Header, Query, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from payments import (NiubizClient, YapeClient, PlinClient,
                      PaymentNotConfigured, PaymentProviderError, qr_url,
                      demo_activo, adelanto_factor, demo_qr)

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

SCHEMA = """
CREATE TABLE IF NOT EXISTS usuarios(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, email TEXT UNIQUE NOT NULL, pw TEXT NOT NULL,
  rol TEXT NOT NULL CHECK(rol IN('admin','especialista','paciente')), telefono TEXT, activo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sesiones(token TEXT PRIMARY KEY, usuario_id INTEGER NOT NULL REFERENCES usuarios(id), creado TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS terapias(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, descripcion TEXT, precio REAL NOT NULL DEFAULT 60, activo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS servicios(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, duracion_min INTEGER, activo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS especialistas(id INTEGER PRIMARY KEY, usuario_id INTEGER UNIQUE NOT NULL REFERENCES usuarios(id),
  terapia_id INTEGER NOT NULL REFERENCES terapias(id), cmp TEXT, bio TEXT);
CREATE TABLE IF NOT EXISTS pacientes(id INTEGER PRIMARY KEY, usuario_id INTEGER UNIQUE NOT NULL REFERENCES usuarios(id), dni TEXT, nacimiento TEXT, direccion TEXT);
CREATE TABLE IF NOT EXISTS horarios(id INTEGER PRIMARY KEY, especialista_id INTEGER NOT NULL REFERENCES especialistas(id),
  dia INTEGER NOT NULL CHECK(dia BETWEEN 0 AND 6), inicio TEXT NOT NULL, fin TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS salas(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, tipo TEXT, activo INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS equipos(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, sala_id INTEGER REFERENCES salas(id),
  estado TEXT DEFAULT 'operativo' CHECK(estado IN('operativo','mantenimiento','fuera de servicio')), prox_mantenimiento TEXT);
CREATE TABLE IF NOT EXISTS citas(id INTEGER PRIMARY KEY, paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
  especialista_id INTEGER NOT NULL REFERENCES especialistas(id), sala_id INTEGER NOT NULL REFERENCES salas(id),
  fecha TEXT NOT NULL, hora TEXT NOT NULL, motivo TEXT, estado TEXT DEFAULT 'pendiente');
CREATE UNIQUE INDEX IF NOT EXISTS ux_cita_esp ON citas(especialista_id,fecha,hora) WHERE estado<>'cancelada';
CREATE UNIQUE INDEX IF NOT EXISTS ux_cita_sala ON citas(sala_id,fecha,hora) WHERE estado<>'cancelada';
CREATE UNIQUE INDEX IF NOT EXISTS ux_cita_pac ON citas(paciente_id,fecha,hora) WHERE estado<>'cancelada';
CREATE TABLE IF NOT EXISTS tratamientos(id INTEGER PRIMARY KEY, paciente_id INTEGER NOT NULL REFERENCES pacientes(id),
  especialista_id INTEGER NOT NULL REFERENCES especialistas(id), diagnostico TEXT NOT NULL, sesiones_total INTEGER NOT NULL,
  estado TEXT DEFAULT 'activo', indicaciones TEXT, inicio TEXT DEFAULT CURRENT_DATE);
CREATE TABLE IF NOT EXISTS evaluaciones(id INTEGER PRIMARY KEY, cita_id INTEGER UNIQUE REFERENCES citas(id) ON DELETE SET NULL,
  paciente_id INTEGER NOT NULL REFERENCES pacientes(id), especialista_id INTEGER NOT NULL REFERENCES especialistas(id),
  fecha TEXT NOT NULL, evaluacion TEXT, observaciones TEXT, indicaciones TEXT, progreso INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS mensajes(id INTEGER PRIMARY KEY, nombre TEXT, email TEXT, mensaje TEXT, creado TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS pagos(id INTEGER PRIMARY KEY AUTOINCREMENT, cita_id INTEGER NOT NULL REFERENCES citas(id),
  paciente_id INTEGER NOT NULL REFERENCES pacientes(id), metodo TEXT NOT NULL, monto REAL NOT NULL,
  referencia TEXT UNIQUE NOT NULL, cobro_id TEXT, estado TEXT NOT NULL DEFAULT 'pendiente',
  transaccion_id TEXT, creado TEXT DEFAULT CURRENT_TIMESTAMP, pagado_en TEXT);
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
  `duracion_min` INT DEFAULT NULL, `activo` TINYINT(1) NOT NULL DEFAULT 1, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `especialistas` (
  `id` INT NOT NULL AUTO_INCREMENT, `usuario_id` INT NOT NULL, `terapia_id` INT NOT NULL,
  `cmp` VARCHAR(30) DEFAULT NULL, `bio` VARCHAR(400) DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_especialistas_usuario` (`usuario_id`),
  CONSTRAINT `fk_especialistas_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `usuarios` (`id`),
  CONSTRAINT `fk_especialistas_terapia` FOREIGN KEY (`terapia_id`) REFERENCES `terapias` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `pacientes` (
  `id` INT NOT NULL AUTO_INCREMENT, `usuario_id` INT NOT NULL,
  `dni` VARCHAR(20) DEFAULT NULL, `nacimiento` DATE DEFAULT NULL, `direccion` VARCHAR(150) DEFAULT NULL,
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
  PRIMARY KEY (`id`), KEY `idx_citas_fecha` (`fecha`),
  CONSTRAINT `fk_citas_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`),
  CONSTRAINT `fk_citas_especialista` FOREIGN KEY (`especialista_id`) REFERENCES `especialistas` (`id`),
  CONSTRAINT `fk_citas_sala` FOREIGN KEY (`sala_id`) REFERENCES `salas` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `tratamientos` (
  `id` INT NOT NULL AUTO_INCREMENT, `paciente_id` INT NOT NULL, `especialista_id` INT NOT NULL,
  `diagnostico` VARCHAR(200) NOT NULL, `sesiones_total` INT NOT NULL,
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
CREATE TABLE IF NOT EXISTS `mensajes` (
  `id` INT NOT NULL AUTO_INCREMENT, `nombre` VARCHAR(80) DEFAULT NULL,
  `email` VARCHAR(255) DEFAULT NULL, `mensaje` TEXT,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE IF NOT EXISTS `pagos` (
  `id` INT NOT NULL AUTO_INCREMENT, `cita_id` INT NOT NULL, `paciente_id` INT NOT NULL,
  `metodo` VARCHAR(20) NOT NULL, `monto` DECIMAL(10,2) NOT NULL,
  `referencia` VARCHAR(80) NOT NULL, `cobro_id` VARCHAR(120) DEFAULT NULL,
  `estado` ENUM('pendiente','pagado') NOT NULL DEFAULT 'pendiente',
  `transaccion_id` VARCHAR(120) DEFAULT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, `pagado_en` DATETIME DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_pagos_referencia` (`referencia`), KEY `idx_pagos_cita` (`cita_id`),
  CONSTRAINT `fk_pagos_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`),
  CONSTRAINT `fk_pagos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`)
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

def hp(p, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", p.encode(), salt.encode(), 100_000).hex()

def chk(p, h): return secrets.compare_digest(hp(p, h.split("$")[0]), h)

def pw_ok(p):
    if not (len(p) >= 8 and re.search(r"[A-Za-z]", p) and re.search(r"\d", p)):
        raise HTTPException(422, "La contraseña debe tener al menos 8 caracteres, con letras y números")

app = FastAPI(title="MOOVA Clinic")

def user(authorization: str = Header(None)):
    t = (authorization or "").replace("Bearer ", "")
    u = one("SELECT u.* FROM sesiones s JOIN usuarios u ON u.id=s.usuario_id WHERE s.token=? AND u.activo=1 AND " + RECIENTE, (t,))
    if not u: raise HTTPException(401, "Sesión no válida o vencida")
    return u

def need(*roles):
    def dep(u=Depends(user)):
        if u["rol"] not in roles: raise HTTPException(403, "No tienes permiso para esta acción")
        return u
    return dep

def perfil(u, tabla):
    r = one(f"SELECT id FROM {tabla} WHERE usuario_id=?", (u["id"],))
    if not r: raise HTTPException(403, "Perfil no encontrado")
    return r["id"]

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
        raise HTTPException(503, "La consulta de DNI no está configurada en el servidor")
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
    # El nombre SIEMPRE viene de ApisPeru: no se acepta el que envíe el navegador.
    if not p.dni: raise HTTPException(422, "El DNI es obligatorio")
    d = consultar_dni(p.dni)
    p.nombre, p.dni = d["nombre"], d["dni"]
    p.activo = 1
    return crear_persona(p, "paciente")

@app.post("/api/login")
def login(b: Login):
    u = one("SELECT * FROM usuarios WHERE email=? AND activo=1", (b.email.lower().strip(),))
    if not u or not chk(b.password, u["pw"]): raise HTTPException(401, "Correo o contraseña incorrectos")
    t = secrets.token_urlsafe(32); run("INSERT INTO sesiones(token,usuario_id) VALUES(?,?)", (t, u["id"])); return {"token": t}

@app.post("/api/logout")
def logout(authorization: str = Header(None)):
    run("DELETE FROM sesiones WHERE token=?", ((authorization or "").replace("Bearer ", ""),)); return {"ok": True}

@app.get("/api/yo")
def yo(u=Depends(user)):
    d = {k: u[k] for k in ("id", "nombre", "email", "rol", "telefono")}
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
def cita_nueva(b: CitaIn, u=Depends(need("paciente", "admin"))):
    pid = perfil(u, "pacientes") if u["rol"] == "paciente" else b.paciente_id
    if not pid: raise HTTPException(422, "Selecciona un paciente")
    if b.hora not in horas_libres(b.especialista_id, b.fecha): raise HTTPException(409, "Ese horario ya no está disponible")
    return {"id": run("INSERT INTO citas(paciente_id,especialista_id,sala_id,fecha,hora,motivo,estado) VALUES(?,?,?,?,?,?,?)",
        (pid, b.especialista_id, sala_libre(b.fecha, b.hora), b.fecha, b.hora, b.motivo, "confirmada" if u["rol"] == "admin" else "pendiente"))}

def mi_cita(id, u):
    c = one("SELECT * FROM citas WHERE id=?", (id,))
    if not c: raise HTTPException(404, "Cita no encontrada")
    if (u["rol"] == "paciente" and c["paciente_id"] != perfil(u, "pacientes")) or \
       (u["rol"] == "especialista" and c["especialista_id"] != perfil(u, "especialistas")):
        raise HTTPException(403, "Esta cita no te pertenece")
    return c

@app.patch("/api/citas/{id}")
def cita_up(id: int, b: CitaUp, u=Depends(user)):
    c = mi_cita(id, u); activa = c["estado"] in ("pendiente", "confirmada")
    if b.fecha and b.hora:
        if not activa: raise HTTPException(409, "Solo se pueden modificar citas pendientes o confirmadas")
        if b.hora not in horas_libres(c["especialista_id"], b.fecha, id): raise HTTPException(409, "Ese horario no está disponible")
        run("UPDATE citas SET fecha=?,hora=?,sala_id=?,estado=? WHERE id=?", (b.fecha, b.hora, sala_libre(b.fecha, b.hora, id),
            "pendiente" if u["rol"] == "paciente" else c["estado"], id))
    if b.motivo is not None: run("UPDATE citas SET motivo=? WHERE id=?", (b.motivo, id))
    if b.estado:
        if b.estado not in ESTADOS: raise HTTPException(422, "Estado no válido")
        if u["rol"] == "paciente" and (b.estado != "cancelada" or not activa): raise HTTPException(403, "Solo puedes cancelar citas activas")
        run("UPDATE citas SET estado=? WHERE id=?", (b.estado, id))
    return {"ok": True}

@app.delete("/api/citas/{id}")
def cita_del(id: int, u=Depends(need("admin"))):
    run("DELETE FROM citas WHERE id=?", (id,)); return {"ok": True}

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
    ahora = dt.datetime.now() if MYSQL else dt.datetime.now().isoformat(sep=" ")
    run("UPDATE pagos SET estado='pagado',pagado_en=?,transaccion_id=COALESCE(?,transaccion_id) WHERE id=?",
        (ahora, transaccion_id or None, p["id"]))
    run("UPDATE citas SET estado='confirmada' WHERE id=? AND estado='pendiente'", (p["cita_id"],))
    return one("SELECT * FROM pagos WHERE id=?", (p["id"],))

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
def pago_iniciar(b: PagoIn, u=Depends(need("paciente"))):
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
def demo_confirmar(b: DemoIn, u=Depends(need("paciente"))):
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

@app.post("/api/evaluaciones")
def evaluar(b: EvalIn, u=Depends(need("admin", "especialista"))):
    c = mi_cita(b.cita_id, u)
    id = run("INSERT INTO evaluaciones(cita_id,paciente_id,especialista_id,fecha,evaluacion,observaciones,indicaciones,progreso) VALUES(?,?,?,?,?,?,?,?)",
             (c["id"], c["paciente_id"], c["especialista_id"], c["fecha"], b.evaluacion, b.observaciones, b.indicaciones, b.progreso))
    if c["estado"] in ("pendiente", "confirmada"): run("UPDATE citas SET estado='atendida' WHERE id=?", (c["id"],))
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
def a_pac_new(p: Persona, u=Depends(need("admin"))): return crear_persona(p, "paciente")

@app.post("/api/admin/especialistas")
def a_esp_new(p: Persona, u=Depends(need("admin"))): return crear_persona(p, "especialista")

# ---------- administradores (solo los crean otros administradores) ----------
@app.get("/api/admin/admins")
def a_adm(u=Depends(need("admin"))):
    return rows("SELECT id,nombre,email,telefono,activo FROM usuarios WHERE rol='admin' ORDER BY nombre")

@app.post("/api/admin/admins")
def a_adm_new(p: Persona, u=Depends(need("admin"))):
    if not p.password: raise HTTPException(422, "La contraseña es obligatoria")
    pw_ok(p.password)
    uid = run("INSERT INTO usuarios(nombre,email,pw,rol,telefono,activo) VALUES(?,?,?,?,?,?)",
              (p.nombre, p.email.lower(), hp(p.password), "admin", p.telefono, 1 if p.activo is None else p.activo))
    return {"id": uid}

@app.put("/api/admin/admins/{id}")
def a_adm_up(id: int, p: Persona, u=Depends(need("admin"))):
    r = one("SELECT id,activo FROM usuarios WHERE id=? AND rol='admin'", (id,))
    if not r: raise HTTPException(404, "Administrador no encontrado")
    if r["activo"] and p.activo == 0 and id == u["id"]:
        raise HTTPException(422, "No puedes desactivar tu propia cuenta")
    if r["activo"] and p.activo == 0 and one("SELECT COUNT(*) n FROM usuarios WHERE rol='admin' AND activo=1")["n"] <= 1:
        raise HTTPException(422, "Debe quedar al menos un administrador activo")
    run("UPDATE usuarios SET nombre=?,email=?,telefono=?,activo=COALESCE(?,activo) WHERE id=?",
        (p.nombre, p.email.lower(), p.telefono, p.activo, id))
    if p.password: pw_ok(p.password); run("UPDATE usuarios SET pw=? WHERE id=?", (hp(p.password), id))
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
def a_pac_up(id: int, p: Persona, u=Depends(need("admin"))): return persona_up("pacientes", id, p)

@app.put("/api/admin/especialistas/{id}")
def a_esp_up(id: int, p: Persona, u=Depends(need("admin"))): return persona_up("especialistas", id, p)

@app.delete("/api/admin/{tipo}/{id}")
def a_desactivar(tipo: str, id: int, u=Depends(need("admin"))):
    if tipo == "admins":
        r = one("SELECT id,activo FROM usuarios WHERE id=? AND rol='admin'", (id,))
        if not r: raise HTTPException(404, "Administrador no encontrado")
        if id == u["id"]: raise HTTPException(422, "No puedes desactivar tu propia cuenta")
        if r["activo"] and one("SELECT COUNT(*) n FROM usuarios WHERE rol='admin' AND activo=1")["n"] <= 1:
            raise HTTPException(422, "Debe quedar al menos un administrador activo")
        run("UPDATE usuarios SET activo=0 WHERE id=?", (id,)); return {"ok": True}
    if tipo in ("pacientes", "especialistas"):  # se desactiva para conservar el historial clínico
        run(f"UPDATE usuarios SET activo=0 WHERE id=(SELECT usuario_id FROM {tipo} WHERE id=?)", (id,)); return {"ok": True}
    return borrar(tipo, id)

RES = {"terapias": ["nombre", "descripcion", "precio", "activo"], "servicios": ["nombre", "duracion_min", "activo"], "salas": ["nombre", "tipo", "activo"],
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
    if r == "terapias":
        try: d["precio"] = round(float(d["precio"] or 0), 2)
        except (TypeError, ValueError): raise HTTPException(422, "El precio debe ser un número")
        if d["precio"] <= 0: raise HTTPException(422, "El precio debe ser mayor a 0")
    return d

@app.get("/api/admin/stats")
def stats(u=Depends(need("admin"))):
    hoy = dt.date.today().isoformat()
    return {"pacientes": one("SELECT COUNT(*) n FROM pacientes p JOIN usuarios u ON u.id=p.usuario_id WHERE u.activo=1")["n"],
            "especialistas": one("SELECT COUNT(*) n FROM especialistas e JOIN usuarios u ON u.id=e.usuario_id WHERE u.activo=1")["n"],
            "hoy": one("SELECT COUNT(*) n FROM citas WHERE fecha=? AND estado<>'cancelada'", (hoy,))["n"],
            "pendientes": one("SELECT COUNT(*) n FROM citas WHERE estado='pendiente'")["n"],
            "mantenimiento": one("SELECT COUNT(*) n FROM equipos WHERE estado<>'operativo'")["n"],
            "por_estado": rows("SELECT estado k,COUNT(*) n FROM citas GROUP BY estado"),
            "por_terapia": rows("SELECT t.nombre k,COUNT(*) n FROM citas c JOIN especialistas e ON e.id=c.especialista_id JOIN terapias t ON t.id=e.terapia_id "
                                "WHERE c.estado<>'cancelada' GROUP BY t.id")}

@app.get("/api/admin/ocupacion")
def ocupacion(fecha: str = Query(pattern=FECHA), u=Depends(need("admin"))):
    return {"salas": rows("SELECT s.id,s.nombre,s.activo,(SELECT COUNT(*) FROM equipos q WHERE q.sala_id=s.id AND q.estado='operativo') eq_ok,"
                          "(SELECT COUNT(*) FROM equipos q WHERE q.sala_id=s.id AND q.estado<>'operativo') eq_mant FROM salas s"),
            "uso": rows("SELECT sala_id,hora FROM citas WHERE fecha=? AND estado<>'cancelada'", (fecha,))}

@app.get("/api/admin/{r}")
def a_list(r: str, u=Depends(need("admin"))):
    if r not in RES: raise HTTPException(404, "Recurso desconocido")
    return rows(LIST.get(r, f"SELECT * FROM {r}"))

@app.post("/api/admin/{r}")
def a_new(r: str, d: dict, u=Depends(need("admin"))):
    d = datos(r, d); k = list(d)
    return {"id": run(f"INSERT INTO {r}({','.join(k)}) VALUES({','.join('?' * len(k))})", [d[x] for x in k])}

@app.put("/api/admin/{r}/{id}")
def a_up(r: str, id: int, d: dict, u=Depends(need("admin"))):
    d = datos(r, d); run(f"UPDATE {r} SET {','.join(k + '=?' for k in d)} WHERE id=?", [*d.values(), id]); return {"ok": True}

def borrar(r, id):
    if r not in RES: raise HTTPException(404, "Recurso desconocido")
    try:
        with conn() as c: c.execute(f"DELETE FROM {r} WHERE id=?", (id,))
    except DBIntegrityError:
        raise HTTPException(409, "No se puede eliminar: tiene citas o registros asociados. Desactívalo en su lugar")
    return {"ok": True}

# ---------- datos de demostración ----------
def seed():
    d0 = dt.date.today(); f = lambda n: (d0 + dt.timedelta(days=n)).isoformat()
    # Catálogo copiado de la BD anterior del proyecto: especialidades y servicios.
    for a, b in [("Fisioterapia", "Sesiones de fisioterapia, 30 min por sesión"),
                 ("Rehabilitación", "Rehabilitación integral y funcional"),
                 ("Masoterapia", "Sesiones de masoterapia, 45 min por sesión")]:
        run("INSERT INTO terapias(nombre,descripcion) VALUES(?,?)", (a, b))
    for n, m in [("Fisioterapia", 30), ("Masoterapia", 45)]:
        run("INSERT INTO servicios(nombre,duracion_min) VALUES(?,?)", (n, m))
    run("INSERT INTO usuarios(nombre,email,pw,rol) VALUES(?,?,?,?)", ("Administración MOOVA", "admin@moova.pe", hp(os.getenv("ADMIN_PASSWORD", "Admin123!")), "admin"))
    dpw = hp("Doctor123!")
    for n, em, t, cmp, bio in [("Dra. Lucía Quispe", "dra.quispe@moova.pe", 1, "CTMP 10234", "Especialista en lesiones de rodilla y columna. 9 años de experiencia."),
                               ("Lic. Marco Huamán", "marco.huaman@moova.pe", 2, "CTMP 11877", "Neurorehabilitación del adulto, marcha y equilibrio."),
                               ("Lic. Andrea Rojas", "andrea.rojas@moova.pe", 3, "CTMP 12456", "Readaptación deportiva y prevención de recaídas."),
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
    ppw = hp("Paciente123!")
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
  `estado` ENUM('pendiente','pagado') NOT NULL DEFAULT 'pendiente',
  `transaccion_id` VARCHAR(120) DEFAULT NULL,
  `creado` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, `pagado_en` DATETIME DEFAULT NULL,
  PRIMARY KEY (`id`), UNIQUE KEY `uq_pagos_referencia` (`referencia`), KEY `idx_pagos_cita` (`cita_id`),
  CONSTRAINT `fk_pagos_cita` FOREIGN KEY (`cita_id`) REFERENCES `citas` (`id`),
  CONSTRAINT `fk_pagos_paciente` FOREIGN KEY (`paciente_id`) REFERENCES `pacientes` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

def migrar_pagos():
    """Agrega lo nuevo a una base ya existente sin borrar datos."""
    if MYSQL:
        if not one("SELECT 1 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() "
                   "AND TABLE_NAME='terapias' AND COLUMN_NAME='precio'"):
            run("ALTER TABLE terapias ADD COLUMN precio DECIMAL(10,2) NOT NULL DEFAULT 60.00")
        cols = {r["COLUMN_NAME"] for r in rows(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='pagos'")}
        if cols and "metodo" not in cols:
            # Tabla `pagos` del esquema anterior (metodo_pago / historial_citas).
            # Se conserva con otro nombre y se crea la nueva; no se pierden filas.
            legacy = "pagos_legacy"
            if one("SELECT 1 FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() "
                   "AND TABLE_NAME=%s", (legacy,)):
                legacy = "pagos_legacy_" + dt.datetime.now().strftime("%Y%m%d%H%M%S")
            run("RENAME TABLE `pagos` TO `%s`" % legacy)
            with conn() as c: c.executescript(PAGOS_DDL_MYSQL)
    else:
        if "precio" not in [r["name"] for r in rows("PRAGMA table_info(terapias)")]:
            run("ALTER TABLE terapias ADD COLUMN precio REAL NOT NULL DEFAULT 60")

if not MYSQL and os.path.dirname(DB): os.makedirs(os.path.dirname(DB), exist_ok=True)
with conn() as c:
    c.executescript(MYSQL_SCHEMA if MYSQL else SCHEMA)
    if MYSQL:
        for trig in MYSQL_TRIGGERS: c.execute(trig)
migrar_pagos()
if os.getenv("SEED_DEMO", "1") == "1" and not one("SELECT 1 FROM usuarios"): seed()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Imágenes de la clínica (banner del INICIO, etc.) se sirven desde /imagenes/.
app.mount("/imagenes", StaticFiles(directory=os.path.join(BASE_DIR, "imagenes")), name="imagenes")
app.mount("/", StaticFiles(directory=os.path.join(BASE_DIR, "static"), html=True), name="web")
