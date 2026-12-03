/* especialista.js — pestañas del panel del DOCTOR.
   Su historial aparece en la pestaña "Historial" (vHistEsp en panel.js). */
const TABS=[
  ["hoy","Citas de hoy",el=>vCitas(el,true)],
  ["citas","Agenda",el=>vCitas(el,false)],
  ["pac","Pacientes",el=>personas(el,"pacientes")],
  ["ses","Sesiones clínicas",vSesionesClinicas],
  ["trat","Tratamientos",vTrat],
  ["hist","Historial",vHistEsp],
  ["perfil","Mi cuenta",vPerfil]
];
iniciarPanel("especialista",TABS);
