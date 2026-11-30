/* admin.js — pestañas del panel de ADMINISTRACIÓN.
   Aquí se crean los doctores (Especialista → Agregar) y se edita el precio de cada terapia. */
const TABS=[
  ["res","Resumen",vRes],
  ["citas","Citas",el=>vCitas(el,false)],
  ["pac","Pacientes",el=>personas(el,"pacientes")],
  ["esp","Especialistas",el=>personas(el,"especialistas")],
  ["adm","Administradores",vAdmins],
  ["hor","Horarios",vHor],
  ["trat","Tratamientos",vTrat],
  ["rec","Salas y equipos",vRec],
  ["ter","Terapias y precios",vTer],
  ["msg","Mensajes",vMsg],
  ["perfil","Mi cuenta",vPerfil]
];
iniciarPanel("admin",TABS);
