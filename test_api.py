import datetime as dt
from fastapi.testclient import TestClient
import main
c = TestClient(main.app)
def tok(e,p): return {"Authorization":"Bearer "+c.post("/api/login",json={"email":e,"password":p}).json()["token"]}
A=tok("admin@moova.pe","Admin123!"); D=tok("dra.quispe@moova.pe","Doctor123!"); P=tok("paciente@moova.pe","Paciente123!")
assert c.post("/api/login",json={"email":"x@y.pe","password":"zzz"}).status_code==401
assert c.get("/").status_code==200 and c.get("/api/citas").status_code==401
d=dt.date.today()+dt.timedelta(days=1)
while d.weekday()>4: d+=dt.timedelta(days=1)
f=d.isoformat(); sl=c.get(f"/api/slots?especialista_id=1&fecha={f}").json(); print("slots",sl[:4]); assert sl
h=sl[0]
r=c.post("/api/citas",headers=P,json={"especialista_id":1,"fecha":f,"hora":h}); print("reserva",r.status_code); assert r.status_code==200
# otro paciente intenta el mismo horario
R=c.post("/api/registro",json={"nombre":"Luis Perez","email":"luis@x.pe","password":"Clave1234","dni":"12345678"}); assert R.status_code==200
L=tok("luis@x.pe","Clave1234")
r2=c.post("/api/citas",headers=L,json={"especialista_id":1,"fecha":f,"hora":h}); print("doble reserva",r2.status_code,r2.json()); assert r2.status_code==409
assert h not in c.get(f"/api/slots?especialista_id=1&fecha={f}").json()
# permisos
assert c.get("/api/admin/stats",headers=P).status_code==403
cid=r.json()["id"]; assert c.patch(f"/api/citas/{cid}",headers=L,json={"estado":"cancelada"}).status_code==403
assert c.patch(f"/api/citas/{cid}",headers=P,json={"estado":"confirmada"}).status_code==403
assert c.patch(f"/api/citas/{cid}",headers=D,json={"estado":"confirmada"}).status_code==200
# reprogramar y cancelar
h2=sl[1]; assert c.patch(f"/api/citas/{cid}",headers=P,json={"fecha":f,"hora":h2}).status_code==200
assert c.patch(f"/api/citas/{cid}",headers=P,json={"estado":"cancelada"}).status_code==200
assert h in c.get(f"/api/slots?especialista_id=1&fecha={f}").json()
# evaluación y historial
cita=c.get("/api/citas",headers=D).json()[0]
assert c.post("/api/evaluaciones",headers=D,json={"cita_id":cita["id"],"evaluacion":"Buena evolución","progreso":60}).status_code==200
assert len(c.get("/api/historial",headers=P).json()["evaluaciones"])>=1
assert c.get("/api/pacientes/1/historial",headers=tok("marco.huaman@moova.pe","Doctor123!")).status_code==403
# admin CRUD
assert c.post("/api/admin/salas",headers=A,json={"nombre":"Sala 5","tipo":"Test","activo":1}).status_code==200
assert c.post("/api/admin/horarios",headers=A,json={"especialista_id":1,"dia":5,"inicio":"10:00","fin":"09:00"}).status_code==422
assert c.post("/api/admin/especialistas",headers=A,json={"nombre":"Lic. Nuevo Test","email":"n@x.pe","password":"Clave1234","terapia_id":1}).status_code==200
assert c.post("/api/admin/pacientes",headers=A,json={"nombre":"Ana","email":"a@x.pe","password":"abc"}).status_code==422
print(c.get("/api/admin/stats",headers=A).json()["por_estado"]); print(c.get(f"/api/admin/ocupacion?fecha={f}",headers=A).status_code)
print("TODO OK")
