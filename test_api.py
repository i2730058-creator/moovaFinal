import datetime as dt
import io
import os
import tempfile

# El test SIEMPRE usa una base SQLite temporal: nunca toca moovaclinic_db.
_TMP = tempfile.mkdtemp(prefix="moova-test-")
os.environ["DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ.pop("DB_HOST", None)
os.environ.pop("DB_DRIVER", None)
os.environ["DISABLE_SCHEDULER"] = "1"
os.environ["PAGOS_DEMO"] = "1"
os.environ["DOCS_ENABLED"] = "1"
os.environ["APP_ENV"] = "test"
os.environ["ADMIN_PASSWORD"] = "TestAdmin123!"
os.environ["SEED_DOCTOR_PASSWORD"] = "TestDoctor123!"
os.environ["SEED_PACIENTE_PASSWORD"] = "TestPaciente123!"
os.environ.setdefault("TEXTBEE_API_KEY", "")
os.environ.setdefault("TEXTBEE_DEVICE_ID", "")
os.environ["SMS_DRY_RUN"] = "1"
os.environ["RECORDATORIOS_ENABLED"] = "1"

from fastapi.testclient import TestClient
import main

# El registro público no debe llamar a ApisPeru durante las pruebas.
main.consultar_dni = lambda dni: {"dni": dni, "nombres": "Luis", "apellidoPaterno": "Perez",
                                  "apellidoMaterno": "Test", "nombre": "Luis Perez Test"}
main.reset_login_limits()
c = TestClient(main.app)

ADMIN_PW = os.environ["ADMIN_PASSWORD"]
DOCTOR_PW = os.environ["SEED_DOCTOR_PASSWORD"]
PACIENTE_PW = os.environ["SEED_PACIENTE_PASSWORD"]


def login(email, password):
    return c.post("/api/login", json={"email": email, "password": password})


def tok(email, password):
    r = login(email, password)
    assert r.status_code == 200, (r.status_code, r.text)
    return {"Authorization": "Bearer " + r.json()["token"]}


A = tok("admin@moova.pe", ADMIN_PW)
D = tok("dra.quispe@moova.pe", DOCTOR_PW)
P = tok("paciente@moova.pe", PACIENTE_PW)

# --- Fase 1: cabeceras, documentación y rate limit ---
assert c.get("/").status_code == 200
assert c.get("/api/citas").status_code == 401
r = c.get("/api/publico")
assert r.status_code == 200
assert r.headers.get("x-content-type-options") == "nosniff"
assert r.headers.get("x-frame-options") == "SAMEORIGIN"
assert r.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
assert "strict-transport-security" not in r.headers  # solo producción/HTTPS
assert c.get("/docs").status_code == 401
assert c.get("/openapi.json").status_code == 401
assert c.get("/docs", headers=P).status_code == 403
assert c.get("/docs", headers=A).status_code == 200
assert c.get("/redoc", headers=A).status_code == 200
assert c.get("/openapi.json", headers=A).status_code == 200
assert "swagger" in c.get("/docs", headers=A).text.lower()

# Rate limit: 5 fallos y el sexto se bloquea, sin revelar si el correo existe.
main.reset_login_limits()
for _ in range(5):
    rr = login("rate@x.pe", "incorrecta")
    assert rr.status_code == 401, rr.text
assert login("rate@x.pe", "incorrecta").status_code == 429
assert login("rate@x.pe", "otra") .status_code == 429
main.reset_login_limits()

assert c.post("/api/login", json={"email": "x@y.pe", "password": "zzz"}).status_code == 401

# --- Flujo funcional existente ---
d = dt.date.today() + dt.timedelta(days=1)
while d.weekday() > 4:
    d += dt.timedelta(days=1)
f = d.isoformat()
sl = c.get(f"/api/slots?especialista_id=1&fecha={f}").json()
print("slots", sl[:4])
assert sl
h = sl[0]
r = c.post("/api/citas", headers=P, json={"especialista_id": 1, "fecha": f, "hora": h})
print("reserva", r.status_code)
assert r.status_code == 200

# Otro paciente intenta el mismo horario.
R = c.post("/api/registro", json={"nombre": "Luis Perez", "email": "luis@x.pe", "password": "Clave1234", "dni": "12345678"})
assert R.status_code == 200
L = tok("luis@x.pe", "Clave1234")
r2 = c.post("/api/citas", headers=L, json={"especialista_id": 1, "fecha": f, "hora": h})
print("doble reserva", r2.status_code, r2.json())
assert r2.status_code == 409
assert h not in c.get(f"/api/slots?especialista_id=1&fecha={f}").json()

# Permisos.
assert c.get("/api/admin/stats", headers=P).status_code == 403
cid = r.json()["id"]
assert c.patch(f"/api/citas/{cid}", headers=L, json={"estado": "cancelada"}).status_code == 403
assert c.patch(f"/api/citas/{cid}", headers=P, json={"estado": "confirmada"}).status_code == 403
assert c.patch(f"/api/citas/{cid}", headers=D, json={"estado": "confirmada"}).status_code == 200

# Reprogramar y cancelar.
h2 = sl[1]
assert c.patch(f"/api/citas/{cid}", headers=P, json={"fecha": f, "hora": h2}).status_code == 200
assert c.patch(f"/api/citas/{cid}", headers=P, json={"estado": "cancelada"}).status_code == 200
assert h in c.get(f"/api/slots?especialista_id=1&fecha={f}").json()

# Evaluación e historial.
cita = c.get("/api/citas", headers=D).json()[0]
assert c.post("/api/evaluaciones", headers=D, json={"cita_id": cita["id"], "evaluacion": "Buena evolución", "progreso": 60}).status_code == 200
assert len(c.get("/api/historial", headers=P).json()["evaluaciones"]) >= 1
assert c.get("/api/pacientes/1/historial", headers=tok("marco.huaman@moova.pe", DOCTOR_PW)).status_code == 403

# Admin CRUD.
assert c.post("/api/admin/salas", headers=A, json={"nombre": "Sala 5", "tipo": "Test", "activo": 1}).status_code == 200
assert c.post("/api/admin/horarios", headers=A, json={"especialista_id": 1, "dia": 5, "inicio": "10:00", "fin": "09:00"}).status_code == 422
assert c.post("/api/admin/especialistas", headers=A, json={"nombre": "Lic. Nuevo Test", "email": "n@x.pe", "password": "Clave1234", "terapia_id": 1, "telefono": "987654321"}).status_code == 200
assert c.post("/api/admin/pacientes", headers=A, json={"nombre": "Ana", "email": "a@x.pe", "password": "abc"}).status_code == 422

# --- Fase 2: pago vencido y liberación de la cita ---
r = c.post("/api/citas", headers=P, json={"especialista_id": 1, "fecha": f, "hora": h})
assert r.status_code == 200, r.text
cita_vencida = r.json()["id"]
main.run("INSERT INTO pagos(cita_id,paciente_id,metodo,monto,referencia,estado,creado) "
         "VALUES(?,?,?,?,?,'pendiente',?)",
         (cita_vencida, 1, "yape", 50.0, "TEST-VENCIDO-1", "2020-01-01 00:00:00"))
res = c.post("/api/admin/pagos/vencidos/ejecutar", headers=A)
assert res.status_code == 200, res.text
assert res.json()["vencidos"] >= 1, res.text
assert res.json()["citas_liberadas"] >= 1, res.text
pv = main.one("SELECT * FROM pagos WHERE referencia='TEST-VENCIDO-1'")
assert pv["estado"] == "vencido" and pv["vencido_en"], pv
cv = main.one("SELECT * FROM citas WHERE id=?", (cita_vencida,))
assert cv["estado"] == "cancelada", cv
assert c.post("/api/admin/pagos/vencidos/ejecutar", headers=P).status_code == 403

# Confirmación tardía del proveedor: se recupera la cita si el horario sigue libre.
main.confirmar_pago(pv, "TX-TARDIA")
pv = main.one("SELECT * FROM pagos WHERE id=?", (pv["id"],))
cv = main.one("SELECT * FROM citas WHERE id=?", (cita_vencida,))
assert pv["estado"] == "pagado", pv
assert cv["estado"] == "confirmada", cv
assert main.one("SELECT 1 FROM logs_auditoria WHERE accion='pago_confirmado_vencido'")

# El job respeta el apagado por variable de entorno.
main.PAGOS_VENCIDOS_ENABLED = False
assert main.liberar_pagos_vencidos()["ok"] is False
main.PAGOS_VENCIDOS_ENABLED = True

# --- Fase 3: auditoría ---
assert c.get("/api/admin/auditoria", headers=P).status_code == 403
aud = c.get("/api/admin/auditoria?limite=50", headers=A).json()
assert aud["total"] >= 1 and aud["items"], aud
assert all("fecha" in i for i in aud["items"])
acciones = {a["accion"] for a in c.get("/api/admin/auditoria/acciones", headers=A).json()}
for esperada in ("login", "login_fallido", "cita_creada", "cita_cancelada",
                 "pago_vencido", "pago_confirmado_vencido", "pago_confirmado"):
    assert esperada in acciones, (esperada, acciones)
assert c.get("/api/admin/auditoria?accion=login", headers=A).json()["total"] >= 1
assert c.get("/api/admin/auditoria?usuario_id=1", headers=A).json()["total"] >= 1
assert c.get("/api/admin/auditoria?q=pago", headers=A).json()["total"] >= 1
assert c.get("/api/admin/auditoria?desde=2020-01-01&hasta=2099-12-31", headers=A).json()["total"] >= 1

t = c.get("/api/admin/terapias", headers=A).json()[0]
assert c.put(f"/api/admin/terapias/{t['id']}", headers=A,
             json={"nombre": t["nombre"], "descripcion": t["descripcion"],
                   "precio": float(t["precio"]) + 5, "activo": t["activo"]}).status_code == 200
assert c.get("/api/admin/auditoria?accion=precio_actualizado", headers=A).json()["total"] >= 1

# --- Fase 4: recordatorios SMS (dry-run, sin llamar a TextBee) ---
assert c.post("/api/admin/recordatorios/ejecutar", headers=P).status_code == 403
rec = c.post("/api/admin/recordatorios/ejecutar", headers=A).json()
assert rec["ok"] is True and rec["total"] >= 1 and rec["enviados"] >= 1, rec
cv = main.one("SELECT * FROM citas WHERE id=?", (cita_vencida,))
assert cv["recordatorio_enviado"] == 1 and not cv["recordatorio_error"], cv
assert main.one("SELECT 1 FROM notificaciones WHERE cita_id=? AND canal='sms' "
                "AND tipo='recordatorio' AND estado='enviado'", (cita_vencida,))
assert main.one("SELECT 1 FROM logs_auditoria WHERE accion='recordatorio_sms_enviado'")
rec2 = c.post("/api/admin/recordatorios/ejecutar", headers=A).json()
assert rec2["total"] == 0 and rec2["enviados"] == 0, rec2

# --- Fase 5: teléfono del terapeuta y aviso SMS al reprogramar/cancelar ---
assert len(sl) >= 4, sl
esp = c.get("/api/admin/especialistas", headers=A).json()[0]
assert c.put(f"/api/admin/especialistas/{esp['id']}", headers=A,
             json={"nombre": esp["nombre"], "email": esp["email"], "telefono": "987654321",
                   "terapia_id": esp["terapia_id"], "cmp": esp["cmp"], "bio": esp["bio"],
                   "activo": 1}).status_code == 200
esp = main.one("SELECT u.telefono FROM especialistas e JOIN usuarios u ON u.id=e.usuario_id WHERE e.id=?", (esp["id"],))
assert esp["telefono"] == "987654321", esp
r = c.post("/api/citas", headers=P, json={"especialista_id": 1, "fecha": f, "hora": sl[2]})
assert r.status_code == 200, r.text
cita_aviso = r.json()["id"]
assert c.patch(f"/api/citas/{cita_aviso}", headers=P, json={"fecha": f, "hora": sl[3]}).status_code == 200
assert main.one("SELECT 1 FROM logs_auditoria WHERE accion='sms_terapeuta_enviado' AND registro_id=?",
                (cita_aviso,))
assert c.patch(f"/api/citas/{cita_aviso}", headers=P, json={"estado": "cancelada"}).status_code == 200
assert main.one("SELECT COUNT(*) n FROM logs_auditoria WHERE accion='sms_terapeuta_enviado' "
                "AND registro_id=?", (cita_aviso,))["n"] >= 2, "debe auditar reprogramación y cancelación"

# --- Fase 6: riesgo de fuga ---
def nuevo_paciente(email):
    rr = c.post("/api/admin/pacientes", headers=A,
                json={"nombre": "Paciente " + email.split("@")[0], "email": email,
                      "password": "Clave1234", "dni": "87654321", "telefono": "999888777"})
    assert rr.status_code == 200, rr.text
    return rr.json()["id"]

rp = nuevo_paciente("riesgo@x.pe")
main.run("INSERT INTO citas(paciente_id,especialista_id,sala_id,fecha,hora,estado) "
         "VALUES(?,?,?,?,?,'ausente')", (rp, 2, 1, "2024-01-01", "07:00"))
main.run("INSERT INTO citas(paciente_id,especialista_id,sala_id,fecha,hora,estado) "
         "VALUES(?,?,?,?,?,'ausente')", (rp, 2, 1, "2024-01-02", "07:30"))
ip = nuevo_paciente("inactivo@x.pe")
main.run("INSERT INTO citas(paciente_id,especialista_id,sala_id,fecha,hora,estado) "
         "VALUES(?,?,?,?,?,'atendida')", (ip, 3, 1, "2024-02-01", "07:00"))
assert c.get("/api/admin/riesgo", headers=P).status_code == 403
rie = c.get("/api/admin/riesgo", headers=A).json()
assert rie["total"] >= 2, rie
por_id = {p["id"]: p for p in rie["pacientes"]}
assert por_id[rp]["ausencias"] >= 2 and por_id[rp]["riesgo"] == "alto", por_id.get(rp)
assert por_id[ip]["dias_sin_asistencia"] > 30 and por_id[ip]["riesgo"] == "alto", por_id.get(ip)
assert any("inasistencias" in m for m in por_id[rp]["motivos"])
assert any("Sin asistencia" in m for m in por_id[ip]["motivos"])
rie2 = c.get("/api/admin/riesgo?dias=3650&ausencias=99", headers=A).json()
assert rie2["dias_umbral"] == 3650 and rie2["ausencias_umbral"] == 99

print(c.get("/api/admin/stats", headers=A).json()["por_estado"])
print(c.get(f"/api/admin/ocupacion?fecha={f}", headers=A).status_code)

# --- Etapa 2: sesiones clinicas, expediente, documentos privados ---
_pacs = c.get("/api/admin/pacientes", headers=A).json()
_esps = c.get("/api/admin/especialistas", headers=A).json()
assert _pacs and _esps
_pid = _pacs[0]["id"]
_pid2 = _pacs[1]["id"] if len(_pacs) > 1 else _pid
_eid = _esps[0]["id"]
rsc = c.post("/api/sesiones-clinicas", headers=A, json={
    "paciente_id": _pid, "especialista_id": _eid, "fecha": f, "objetivo": "Obj", "actividades": "Act", "evolucion": "Evo"
})
assert rsc.status_code == 200, rsc.text
_scid = rsc.json()["id"]
lsc = c.get("/api/sesiones-clinicas", headers=A).json()
assert any(x["id"] == _scid for x in lsc)
yo_p = c.get("/api/yo", headers=P).json()
_pid_p = None
for px in _pacs:
    if px.get("email") == yo_p.get("email"):
        _pid_p = px["id"]
if _pid_p:
    exp = c.get("/api/mi-expediente", headers=P)
    assert exp.status_code == 200, exp.text
    other = _pid if _pid != _pid_p else _pid2
    if other != _pid_p:
        assert c.get(f"/api/pacientes/{other}/expediente", headers=P).status_code == 403
assert c.get(f"/api/pacientes/{_pid}/expediente", headers=A).status_code == 200
up = c.post(f"/api/pacientes/{_pid}/documentos", headers=A, files={"file": ("nota.txt", io.BytesIO(b"hola"), "text/plain")})
assert up.status_code == 200, up.text
_docid = up.json()["id"]
dl = c.get(f"/api/documentos/{_docid}/descargar", headers=A)
assert dl.status_code == 200 and dl.content == b"hola"
if _pid_p and _pid != _pid_p:
    assert c.get(f"/api/documentos/{_docid}/descargar", headers=P).status_code == 403
assert c.put(f"/api/sesiones-clinicas/{_scid}", headers=A, json={}).status_code in (404, 405)
print("ETAPA2 OK")

# --- Migración no destructiva de una tabla `pagos` antigua (SQLite) ---
# Reproduce una base ya existente y comprueba que migrar_pagos() conserva las
# filas antiguas en `pagos_legacy` y crea la tabla nueva sin borrar nada.
_dbfile_original = main.DB
main.DB = os.path.join(_TMP, "legacy.db")
try:
    with main.conn() as c:
        c.executescript(main.SCHEMA)
        c.execute("DROP TABLE pagos")
        c.execute("CREATE TABLE pagos(id INTEGER PRIMARY KEY, cita_id INTEGER, paciente_id INTEGER, "
                  "monto REAL, metodo_pago TEXT, fecha_pago TEXT)")
        c.execute("INSERT INTO pagos(id,cita_id,paciente_id,monto,metodo_pago,fecha_pago) "
                  "VALUES(1,1,1,50,'yape','2020-01-01')")
    main.migrar_pagos()
    main.migrar_pagos()  # segunda pasada: debe ser idempotente
    cols = main._columnas_sqlite("pagos")
    assert {"metodo", "estado", "creado", "vencido_en"} <= cols, cols
    assert main.one("SELECT COUNT(*) n FROM pagos")["n"] == 0
    assert main._columnas_sqlite("pagos_legacy"), "la tabla antigua debe conservarse"
    assert main.one("SELECT COUNT(*) n FROM pagos_legacy")["n"] == 1
    assert {"recordatorio_enviado", "recordatorio_enviado_en", "recordatorio_error"} \
        <= main._columnas_sqlite("citas")
finally:
    main.DB = _dbfile_original

print("TODO OK")
