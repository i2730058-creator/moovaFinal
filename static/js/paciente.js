/* paciente.js — pestañas del panel del PACIENTE.
   Para agregar una pestaña, añade [id, etiqueta, función] a TABS y crea la función. */
const TABS=[
  ["citas","Mis citas",el=>vCitas(el,false)],
  ["trat","Tratamiento",vTrat],
  ["hist","Historial",vHist],
  ["perfil","Mis datos",vPerfil]
];
iniciarPanel("paciente",TABS);
