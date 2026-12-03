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
  ["ses","Sesiones clínicas",vSesionesClinicas],
  ["rec","Salas y equipos",vRec],
  ["ter","Terapias y precios",vTer],
  ["msg","Mensajes",vMsg],
  ["aud","Auditoría",vAud],
  ["rie","Riesgo de fuga",vRiesgo],
  ["perfil","Mi cuenta",vPerfil]
];
iniciarPanel("admin",TABS);

/* ---------------- Auditoría ---------------- */
async function vAud(el){
  const acciones=await api("/admin/auditoria/acciones");
  el.innerHTML=head("Auditoría de acciones críticas")+`<form id="fa" class="card grid" style="max-width:900px">
    <label>Acción<select name="accion"><option value="">Todas</option>${acciones.map(a=>`<option value="${esc(a.accion)}">${esc(a.accion)} (${a.n})</option>`).join("")}</select></label>
    <label>Buscar<input name="q" placeholder="correo, detalle o acción"></label>
    <label>Desde<input type="date" name="desde"></label>
    <label>Hasta<input type="date" name="hasta"></label>
    <label>Filas<select name="limite"><option>50</option><option selected>100</option><option>200</option></select></label>
    <button class="btn">Filtrar</button></form><div id="aud"></div>`;
  const box=$("#aud",el);
  const cargar=async pagina=>{
    const f=Object.fromEntries(new FormData($("#fa",el)));
    const p=new URLSearchParams({pagina:pagina||1,limite:f.limite||100});
    Object.entries(f).forEach(([k,v])=>{if(v) p.set(k,v)});
    box.innerHTML=`<p class="empty">Cargando…</p>`;
    try{
      const r=await api("/admin/auditoria?"+p.toString());
      const max=Math.max(1,Math.ceil(r.total/(r.limite||100)));
      box.innerHTML=`<p class="hint">${r.total} registro(s) · página ${r.pagina} de ${max}</p>`+
        tbl([["fecha","Fecha"],["usuario","Usuario",x=>esc(x.usuario||"Sistema")+(x.correo?`<small>${esc(x.correo)}</small>`:"")],
             ["accion","Acción",x=>`<code>${esc(x.accion)}</code>`],["tabla_afectada","Tabla"],
             ["registro_id","ID"],["detalle","Detalle",x=>`<small title="${esc(x.detalle||"")}">${esc((x.detalle||"").slice(0,180))}</small>`],
             ["ip_origen","IP"]],r.items)+
        `<div class="hd" style="justify-content:flex-end"><button class="btn o" id="ant" ${r.pagina<=1?"disabled":""}>Anterior</button><button class="btn o" id="sig" ${r.pagina>=max?"disabled":""}>Siguiente</button></div>`;
      if($("#ant",box))$("#ant",box).onclick=()=>cargar(r.pagina-1);
      if($("#sig",box))$("#sig",box).onclick=()=>cargar(r.pagina+1);
    }catch(x){box.innerHTML=`<p class="err">${esc(x.message)}</p>`}
  };
  $("#fa",el).onsubmit=e=>{e.preventDefault();cargar(1)};
  cargar(1);
}

/* ---------------- Riesgo de fuga ---------------- */
async function vRiesgo(el,dias){
  const r=await api("/admin/riesgo"+(dias?`?dias=${dias}`:""));
  el.innerHTML=head("Riesgo de fuga")+`<form id="rf" class="card grid" style="max-width:520px">
    <label>Días sin asistencia para considerar inactivo<input type="number" name="dias" min="1" max="3650" value="${r.dias_umbral}"></label>
    <button class="btn">Actualizar</button></form>
    <p class="hint">${r.total} paciente(s) en riesgo · se consideran también ${r.ausencias_umbral} o más inasistencias.</p>
    <div id="rlist"></div>`;
  $("#rlist",el).innerHTML=tbl([["nombre","Paciente",p=>`${esc(p.nombre)}<small>${esc(p.email||"")}</small>`],
    ["telefono","Teléfono"],["ultima_asistencia","Última asistencia",p=>p.ultima_asistencia||"Ninguna"],
    ["dias_sin_asistencia","Días sin asistir",p=>p.dias_sin_asistencia??"—"],["ausencias","Inasistencias"],
    ["proxima_cita","Próxima cita",p=>p.proxima_cita||"—"],["riesgo","Riesgo",p=>badge(p.riesgo)],
    ["motivos","Motivos",p=>`<small>${esc((p.motivos||[]).join(" · "))}</small>`]],r.pacientes);
  $("#rf",el).onsubmit=e=>{e.preventDefault();const d=+e.target.dias.value;if(d>0)vRiesgo(el,d)};
}
