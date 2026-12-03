/* panel.js — layout del panel y vistas compartidas por los tres roles.
   Para cambiar una tabla o un formulario de un rol, edita este archivo o el
   archivo <rol>.js que define qué pestañas ve cada usuario. */
let PANEL = null;

function subirFoto(){
  const inp=document.createElement('input'); inp.type='file'; inp.accept='image/png,image/jpeg,image/webp,image/gif';
  inp.onchange=async()=>{
    const f=inp.files[0]; if(!f) return;
    if(f.size>5*1024*1024){toast('La imagen no debe superar 5 MB',1);return}
    const fd=new FormData(); fd.append('file',f);
    try{
      const r=await fetch('/api/yo/foto',{method:'PUT',headers:{'Authorization':'Bearer '+(S.token||'')},body:fd});
      const ct=r.headers.get('content-type')||''; const d=ct.includes('json')?await r.json():{detail:await r.text()};
      if(!r.ok) throw new Error(d.detail||d.error||'No se pudo subir la foto');
      S.user.foto=d.foto; toast('Foto de perfil actualizada'); panelHead(PANEL.rol, PANEL.tab);
      const pv=document.getElementById('pfotoPrev'); if(pv) pv.innerHTML=fotoHTML(S.user,64);
    }catch(e){toast(e.message,1)}
  };
  inp.click();
}
function fotoHTML(u,size){
  size=size||36; const ini=esc((u?.nombre||'?').trim().split(/\s+/).slice(0,2).map(x=>x[0]||'').join('').toUpperCase());
  if(u?.foto) return `<img class="pavatar" src="${esc(u.foto)}" alt="Foto de perfil" style="width:${size}px;height:${size}px">`;
  return `<span class="pavatar pini" style="width:${size}px;height:${size}px;font-size:${Math.max(11,Math.round(size*.38))}px">${ini}</span>`;
}
function panelHead(rol, active){
  const n=$("#nav");if(!n)return;
  const tabs=(PANEL&&PANEL.tabs)||[];
  active=active||PANEL?.tab||tabs[0]?.[0];
  const rolLbl={admin:'Admin',especialista:'Doctor',paciente:'Paciente'}[rol]||rol;
  const u=S.user||{};
  const links=tabs.map(t=>`<a href="?tab=${t[0]}" class="${t[0]===active?"on":""}">${t[1]}</a>`).join("");

  if(rol==="admin"){
    document.body.classList.add("admin-layout");
    n.classList.remove("admin-nav");
    n.innerHTML=logo()+`<div class="sp"><button class="btn" id="out">Salir</button></div>`;
    let sb=document.getElementById("sidebar");
    if(!sb){sb=document.createElement("aside");sb.id="sidebar";sb.className="sidebar";n.insertAdjacentElement("afterend",sb);}
    sb.innerHTML=`<div class="sb-profile" id="sbperfil" title="Cambiar foto de perfil">${fotoHTML(u,52)}<div class="sb-pinfo"><b>${esc(u.nombre||'')}</b><small>${rolLbl}</small></div></div><nav class="sb-nav">${links}</nav>`;
    const sp=$("#sbperfil",sb); if(sp) sp.onclick=subirFoto;
  } else {
    document.body.classList.remove("admin-layout");
    const sb=document.getElementById("sidebar"); if(sb) sb.remove();
    n.classList.toggle("admin-nav", false);
    n.innerHTML=logo()+`<nav class="pnav">${links}</nav><div class="sp"><button class="pperfil" id="pperfil" type="button" title="Cambiar foto de perfil">${fotoHTML(u,38)}<span class="pinfo"><b>${esc(u.nombre||'')}</b><small>${rolLbl}</small></span></button><button class="btn" id="out">Salir</button></div>`;
    const pp=$("#pperfil",n); if(pp) pp.onclick=subirFoto;
  }
  $("#out",n).onclick=async()=>{try{await api("/logout","POST")}catch{}S.token=null;S.user=null;localStorage.removeItem("t");location.href="/index.html"};
}

async function iniciarPanel(rol,tabs){
  PANEL={rol,tabs};
  if(!S.user&&S.token)await cargar();
  if(!S.user){location.href="/index.html";return}
  if(S.user.rol!==rol){location.href=destino();return}
  try{S.pub=await api("/publico")}catch(e){toast(e.message,1)}
  const p=new URLSearchParams(location.search),tab=p.get("tab")||tabs[0][0];
  await renderPanel(tab);
  if(p.get("reservar")==="1"&&rol==="paciente")setTimeout(reservar,250);
}
async function renderPanel(tab){
  if(!PANEL)return;
  const tabs=PANEL.tabs;tab=tabs.find(t=>t[0]===tab)||tabs[0];
    PANEL.tab=tab[0];
  panelHead(PANEL.rol, tab[0]);
  $("#app").innerHTML=`<div id="v"><p class="empty">Cargando…</p></div>`;
  try{await tab[2]($("#v"))}catch(e){$("#v").innerHTML=`<p class="err">${esc(e.message)}</p>`}
}
async function recargar(){const tab=new URLSearchParams(location.search).get("tab")||PANEL.tabs[0][0];await renderPanel(tab)}

/* ---------------- Citas y reserva (con pago real) ---------------- */
async function vCitas(el,solo=false){
  const r=PANEL.rol,d=await api("/citas");
  el.innerHTML=head(solo===true?"Citas de hoy":r==="especialista"?"Agenda":r==="admin"?"Citas":"Mis citas",r!=="especialista"?`<button class="btn" id="nc">Reservar cita</button>`:"")+
  tbl([["f","Fecha y hora",c=>fmt(c.fecha,c.hora)],...(r!=="paciente"?[["paciente","Paciente"]]:[]),...(r!=="especialista"?[["especialista","Especialista"]]:[]),["terapia","Servicio"],["sala","Sala"],["estado","Estado",c=>badge(c.estado)]],d,(c,i)=>{
    let h="";if(["pendiente","confirmada"].includes(c.estado)&&r==="admin")h+=bt("conf","Confirmar",i)+bt("eva","Evaluación",i)+bt("aus","Ausente",i);
    if(["pendiente","confirmada"].includes(c.estado)&&r!=="especialista")h+=bt("mod","Modificar",i)+bt("can","Cancelar",i);
    if(r==="admin")h+=bt("del","Eliminar",i,"x");return h});
  if($("#nc",el))$("#nc",el).onclick=()=>reservar();
  const up=async(c,o,t)=>{try{await api("/citas/"+c.id,"PATCH",o);toast(t);recargar()}catch(x){toast(x.message,1)}};
  wire(el,d,{conf:c=>up(c,{estado:"confirmada"},"Cita confirmada"),aus:c=>up(c,{estado:"ausente"},"Marcada como ausente"),mod:c=>reservar(c),
    can:c=>confirm("¿Cancelar esta cita?")&&up(c,{estado:"cancelada"},"Cita cancelada"),
    del:async c=>{if(confirm("¿Eliminar la cita definitivamente?")){try{await api("/citas/"+c.id,"DELETE");toast("Cita eliminada");recargar()}catch(x){toast(x.message,1)}}},
    eva:c=>formulario("Evaluación de "+c.paciente,[{n:"evaluacion",l:"Evaluación",t:"textarea",r:1},{n:"observaciones",l:"Observaciones",t:"textarea"},{n:"indicaciones",l:"Indicaciones para el paciente",t:"textarea"},{n:"progreso",l:"Progreso del tratamiento (0 a 100)",t:"number",num:1,r:1,x:'min="0" max="100"'}],async v=>{await api("/evaluaciones","POST",{...v,cita_id:c.id});toast("Evaluación registrada");recargar()},{progreso:0})})}

function reservar(c=null){
  const adm=PANEL.rol==="admin",T=S.pub.terapias||[],E=S.pub.especialistas||[];
  const m=openModal(`<h3>${c?"Modificar cita":"Reservar cita"}</h3><form class="grid">${adm&&!c?`<label>Paciente<select name="paciente_id" id="pp" required></select></label>`:""}${c?`<p>${esc(c.terapia)} con ${esc(c.especialista)}</p>`:`<label>Tipo de rehabilitación<select id="tt">${T.map(t=>`<option value="${t.id}">${esc(t.nombre)} · ${money(t.precio)}</option>`).join("")}</select></label><label>Especialista<select name="especialista_id" id="ee" required></select></label>`}<label>Fecha<input type="date" name="fecha" min="${hoy()}" required></label><div><small>Horarios disponibles</small><div class="slots" id="ss"><span class="empty">Elige una fecha</span></div></div><label>Motivo de la consulta<textarea name="motivo" maxlength="300">${esc(c?.motivo)}</textarea></label><input type="hidden" name="hora"><p class="err"></p><button class="btn">${c?"Guardar cambios":"Continuar al pago"}</button></form>`);
  const f=$("form",m),esp=()=>c?c.especialista_id:f.especialista_id.value;
  async function slots(){f.hora.value="";const box=$("#ss",m);if(!f.fecha.value||!esp()){box.innerHTML=`<span class="empty">Elige una fecha</span>`;return}
    try{const h=await api(`/slots?especialista_id=${esp()}&fecha=${f.fecha.value}${c?"&ignorar="+c.id:""}`);box.innerHTML=h.length?h.map(x=>`<button type="button" class="slot" data-h="${x}">${x}</button>`).join(""):`<span class="empty">Sin horarios libres ese día</span>`;
      $$(".slot",box).forEach(b=>b.onclick=()=>{f.hora.value=b.dataset.h;$$(".slot",box).forEach(x=>x.classList.toggle("on",x===b))})}catch(e){box.textContent=e.message}}
  if(adm&&!c)api("/admin/pacientes").then(P=>$("#pp",m).innerHTML=P.filter(p=>p.activo).map(p=>`<option value="${p.id}">${esc(p.nombre)}</option>`).join(""));
  if(!c){const fill=()=>{$("#ee",m).innerHTML=E.filter(e=>e.terapia_id==$("#tt",m).value).map(e=>`<option value="${e.id}">${esc(e.nombre)}</option>`).join("");slots()};$("#tt",m).onchange=fill;$("#ee",m).onchange=slots;fill()}
  f.fecha.onchange=slots;
  f.onsubmit=async e=>{e.preventDefault();if(!f.hora.value)return $(".err",m).textContent="Elige un horario";
    try{const o={fecha:f.fecha.value,hora:f.hora.value,motivo:f.motivo.value||null};
      if(c){await api("/citas/"+c.id,"PATCH",o);closeModal();toast("Cita actualizada");recargar();return}
      if(adm){
        await api("/citas","POST",{...o,especialista_id:+f.especialista_id.value,paciente_id:+f.paciente_id.value});
        closeModal();toast("Cita reservada");recargar();return
      }
      const tid=+$("#tt",m).value;
      closeModal();
      const pago=await abrirPagoAdelanto({terapia_id:tid,especialista_id:+f.especialista_id.value,...o});
      if(pago){toast("¡Cita reservada! Adelanto confirmado");recargar()}
      else toast("No se reservó la cita",1);
    }catch(x){$(".err",m).textContent=x.message}}
}

/* ---------------- Historiales y tratamientos ---------------- */
function evals(h){return (h.evaluaciones&&h.evaluaciones.length?h.evaluaciones.map(v=>`<article class="card"><h4>${fmt(v.fecha,"09:00").split(",")[0]} · ${esc(v.especialista)}</h4><p><b>Evaluación:</b> ${esc(v.evaluacion)}</p>${v.observaciones?`<p><b>Observaciones:</b> ${esc(v.observaciones)}</p>`:""}${v.indicaciones?`<p><b>Indicaciones:</b> ${esc(v.indicaciones)}</p>`:""}<div class="bar"><i style="width:${v.progreso}%"></i></div><small>Progreso ${v.progreso}%</small></article>`).join(""):`<p class="empty">Aún no hay evaluaciones registradas.</p>`)}
function sesionesClinicasHTML(h, puedeCrear, pid){
  const list=(h.sesiones_clinicas||[]);
  const rows=list.length?list.map(s=>`<article class="card"><h4>${esc(s.fecha||"")} · Sesión ${s.numero_sesion??"—"} · ${esc(s.especialista||"")}</h4>${s.objetivo?`<p><b>Objetivo:</b> ${esc(s.objetivo)}</p>`:""}${s.actividades?`<p><b>Actividades:</b> ${esc(s.actividades)}</p>`:""}${s.evolucion?`<p><b>Evolución:</b> ${esc(s.evolucion)}</p>`:""}${s.observaciones?`<p><b>Observaciones:</b> ${esc(s.observaciones)}</p>`:""}${s.recomendaciones?`<p><b>Recomendaciones:</b> ${esc(s.recomendaciones)}</p>`:""}</article>`).join(""):`<p class="empty">Aún no hay sesiones clínicas registradas.</p>`;
  const btn=puedeCrear?`<div class="hd"><h4>Sesiones clínicas</h4><button class="btn" id="nsesion">Registrar sesión</button></div>`:`<h4>Sesiones clínicas</h4>`;
  return `${btn}${rows}`;
}
function docsHTML(h, puedeSubir, pid){
  const list=(h.documentos||[]);
  const rows=list.length?`<div class="tw"><table><thead><tr><th>Fecha</th><th>Documento</th><th>Tipo</th><th></th></tr></thead><tbody>${list.map(d=>`<tr><td>${esc((d.creado||"").slice(0,10))}</td><td>${esc(d.nombre||"")}</td><td>${esc(d.tipo||"")}</td><td class="ac"><button class="lk" data-docdl="${d.id}" data-docname="${esc(d.nombre||'documento')}">Descargar</button></td></tr>`).join("")}</tbody></table></div>`:`<p class="empty">Aún no hay documentos.</p>`;
  const btn=puedeSubir?`<div class="hd"><h4>Documentos</h4><button class="btn" id="ndoc">Subir documento</button></div>`:`<h4>Documentos</h4>`;
  return `${btn}${rows}`;
}
async function descargarDoc(id, nombre){
  try{
    const r=await fetch(`/api/documentos/${id}/descargar`,{headers:{...(S.token?{Authorization:"Bearer "+S.token}:{})}});
    if(!r.ok){let d=null;try{d=await r.json()}catch{};throw new Error(d?.detail||'No se pudo descargar')}
    const blob=await r.blob(); const url=URL.createObjectURL(blob);
    const a=document.createElement('a'); a.href=url; a.download=nombre||'documento'; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),1500);
  }catch(e){toast(e.message,1)}
}
function wireDocs(el){
  $$("[data-docdl]",el).forEach(b=>b.onclick=()=>descargarDoc(b.dataset.docdl,b.dataset.docname));
}
async function formSesionClinica(pid, onOk){
  let espOpts=[];
  if(PANEL.rol==="admin"){
    try{const E=await api("/admin/especialistas"); espOpts=E.map(e=>[e.id,e.nombre]);}catch{}
  }
  const F=[
    ...(PANEL.rol==="admin"?[{n:"especialista_id",l:"Especialista",t:"select",num:1,o:espOpts}]:[]),
    {n:"fecha",l:"Fecha",t:"date",r:1},
    {n:"numero_sesion",l:"N° sesión (opcional)",t:"number",num:1,x:'min="1" max="500"'},
    {n:"objetivo",l:"Objetivo",t:"textarea"},
    {n:"actividades",l:"Actividades realizadas",t:"textarea"},
    {n:"evolucion",l:"Evolución",t:"textarea",r:1},
    {n:"observaciones",l:"Observaciones",t:"textarea"},
    {n:"recomendaciones",l:"Recomendaciones",t:"textarea"},
    {n:"proxima_sesion",l:"Próxima sesión (opcional)",t:"date"}
  ];
  const init={fecha:hoy()};
  if(PANEL.rol==="admin"&&espOpts[0]) init.especialista_id=espOpts[0][0];
  formulario("Registrar sesión clínica",F, async v=>{v.paciente_id=pid; await api("/sesiones-clinicas","POST",v); toast("Sesión clínica registrada"); onOk&&onOk(); }, init);
}
function formDocumento(pid, onOk){
  const m=openModal(`<h3>Subir documento</h3><form class="grid"><label>Archivo<input type="file" name="file" required accept=".pdf,.png,.jpg,.jpeg,.webp,.txt,.doc,.docx,.xls,.xlsx"></label><p class="hint">Máx. 10 MB. El documento se almacena de forma privada y solo usuarios autorizados pueden descargarlo.</p><p class="err"></p><button class="btn">Subir</button></form>`);
  $("form",m).onsubmit=async e=>{e.preventDefault(); const f=e.target.file.files[0]; if(!f)return; const fd=new FormData(); fd.append('file',f);
    try{
      const r=await fetch(`/api/pacientes/${pid}/documentos`,{method:'POST',headers:{...(S.token?{Authorization:"Bearer "+S.token}:{})},body:fd});
      const ct=r.headers.get('content-type')||''; const d=ct.includes('json')?await r.json():{detail:await r.text()};
      if(!r.ok) throw new Error(d.detail||'No se pudo subir');
      closeModal(); toast('Documento subido'); onOk&&onOk();
    }catch(x){$(".err",m).textContent=x.message}
  };
}
async function vHist(el){
  const h=await api("/mi-expediente");
  el.innerHTML=head("Mi expediente clínico")+
    `<div class="card"><p><b>Paciente:</b> ${esc(h.paciente?.nombre||S.user?.nombre||'')}</p><p class="hint">Información clínica visible según autorización del profesional responsable.</p></div>`+
    head("Tratamientos")+((h.tratamientos&&h.tratamientos.length)?h.tratamientos.map(t=>`<div class="card"><b>${esc(t.diagnostico)}</b> ${badge(t.estado)}<p>${t.hechas}/${t.sesiones_total} sesiones · ${esc(t.indicaciones||"")}</p></div>`).join(""):`<p class="empty">Sin tratamientos registrados.</p>`)+
    head("Evaluaciones")+evals(h)+
    head("Sesiones clínicas")+sesionesClinicasHTML(h,false)+
    head("Documentos")+docsHTML(h,false);
  wireDocs(el);
}
async function vHistEsp(el){
  const [h,ses]=await Promise.all([api("/especialista/historial"), api("/sesiones-clinicas").catch(()=>[])]);
  const citas=h.citas.length?tbl([["f","Fecha y hora",c=>fmt(c.fecha,c.hora)],["paciente","Paciente"],["terapia","Servicio"],["sala","Sala"],["estado","Estado",c=>badge(c.estado)]],h.citas):`<p class="empty">Aún no tienes citas atendidas.</p>`;
  const evs=h.evaluaciones.length?h.evaluaciones.map(v=>`<article class="card"><h4>${fmt(v.fecha,"09:00").split(",")[0]} · ${esc(v.paciente)}</h4><p><b>Evaluación:</b> ${esc(v.evaluacion)}</p>${v.observaciones?`<p><b>Observaciones:</b> ${esc(v.observaciones)}</p>`:""}${v.indicaciones?`<p><b>Indicaciones:</b> ${esc(v.indicaciones)}</p>`:""}<div class="bar"><i style="width:${v.progreso}%"></i></div><small>Progreso ${v.progreso}%</small></article>`).join(""):`<p class="empty">Aún no registraste evaluaciones.</p>`;
  const trat=h.tratamientos.length?tbl([["paciente","Paciente"],["diagnostico","Diagnóstico"],["s","Avance",t=>`${t.hechas}/${t.sesiones_total}`],["estado","Estado",t=>badge(t.estado)]],h.tratamientos):`<p class="empty">Aún no registraste tratamientos.</p>`;
  const sesHTML=(ses&&ses.length)?ses.map(s=>`<article class="card"><h4>${esc(s.fecha||"")} · ${esc(s.paciente||"")} · Sesión ${s.numero_sesion??"—"}</h4>${s.objetivo?`<p><b>Objetivo:</b> ${esc(s.objetivo)}</p>`:""}${s.evolucion?`<p><b>Evolución:</b> ${esc(s.evolucion)}</p>`:""}${s.recomendaciones?`<p><b>Recomendaciones:</b> ${esc(s.recomendaciones)}</p>`:""}</article>`).join(""):`<p class="empty">Aún no registraste sesiones clínicas.</p>`;
  el.innerHTML=head("Mi historial de atención")+head("Sesiones atendidas")+citas+head("Evaluaciones registradas")+evs+head("Sesiones clínicas registradas")+sesHTML+head("Tratamientos a tu cargo")+trat;
}
async function vTrat(el){
  const r=PANEL.rol,d=await api("/tratamientos");
  if(r==="paciente"){const ci=(await api("/citas")).filter(c=>c.fecha>=hoy()&&["pendiente","confirmada"].includes(c.estado)).reverse();
    el.innerHTML=head("Mi tratamiento")+(d.length?d.map(t=>`<article class="card"><h4>${esc(t.terapia)} · ${esc(t.diagnostico)}</h4><p>Con ${esc(t.especialista)} desde ${t.inicio} ${badge(t.estado)}</p><div class="bar"><i style="width:${Math.min(100,t.hechas/t.sesiones_total*100)}%"></i></div><p><b>${t.hechas}</b> de ${t.sesiones_total} sesiones realizadas</p><p><b>Indicaciones:</b> ${esc(t.indicaciones||"Sin indicaciones registradas")}</p></article>`).join(""):`<p class="empty">Todavía no tienes un tratamiento registrado.</p>`)+head("Próximas sesiones")+tbl([["f","Fecha y hora",c=>fmt(c.fecha,c.hora)],["especialista","Especialista"],["sala","Sala"],["estado","Estado",c=>badge(c.estado)]],ci);return}
  const P=await api(r==="admin"?"/admin/pacientes":"/pacientes"),E=r==="admin"?await api("/admin/especialistas"):[];
  const F=[{n:"paciente_id",l:"Paciente",t:"select",num:1,o:P.map(p=>[p.id,p.nombre])},...(r==="admin"?[{n:"especialista_id",l:"Especialista",t:"select",num:1,o:E.map(e=>[e.id,e.nombre])}]:[]),{n:"diagnostico",l:"Diagnóstico",r:1},{n:"sesiones_total",l:"Sesiones totales",t:"number",num:1,r:1,x:'min="1" max="100"'},{n:"estado",l:"Estado",t:"select",o:[["activo","Activo"],["pausado","Pausado"],["finalizado","Finalizado"]]},{n:"indicaciones",l:"Indicaciones para el paciente",t:"textarea"}];
  el.innerHTML=head("Tratamientos",`<button class="btn" id="n">Registrar tratamiento</button>`)+tbl([["paciente","Paciente"],["terapia","Servicio"],["diagnostico","Diagnóstico"],["s","Avance",t=>`${t.hechas}/${t.sesiones_total}`],["estado","Estado",t=>badge(t.estado)]],d,(t,i)=>bt("e","Editar",i)+(r==="admin"?bt("d","Eliminar",i,"x"):""));
  $("#n",el).onclick=()=>formulario("Nuevo tratamiento",F,async v=>{await api("/tratamientos","POST",v);toast("Tratamiento registrado");recargar()});
  wire(el,d,{e:t=>formulario("Editar tratamiento",F.filter(f=>!/_id$/.test(f.n)),async v=>{await api("/tratamientos/"+t.id,"PUT",v);toast("Actualizado");recargar()},t),d:async t=>{if(confirm("¿Eliminar este tratamiento?")){await api("/tratamientos/"+t.id,"DELETE");toast("Eliminado");recargar()}}})}

async function vSesionesClinicas(el){
  const r=PANEL.rol;
  const reqs=[api("/sesiones-clinicas"), api(r==="admin"?"/admin/pacientes":"/pacientes")];
  if(r==="admin") reqs.push(api("/admin/especialistas"));
  const [ses,P,E]=await Promise.all(reqs);
  const puedeCrear=r==="admin"||r==="especialista";
  el.innerHTML=head("Sesiones clínicas", puedeCrear?`<button class="btn" id="nsc">Registrar sesión</button>`:"")+
    (ses.length?tbl([["fecha","Fecha"],["paciente","Paciente"],["especialista","Especialista"],["numero_sesion","N°"],["objetivo","Objetivo",s=>esc((s.objetivo||"").slice(0,80))],["evolucion","Evolución",s=>esc((s.evolucion||"").slice(0,80))]], ses):`<p class="empty">Aún no hay sesiones clínicas registradas.</p>`);
  if(puedeCrear){
    $("#nsc",el).onclick=()=>{
      const pacOpts=P.map(p=>[p.id,p.nombre]);
      if(!pacOpts.length){toast("No hay pacientes disponibles",1);return}
      const F=[
        {n:"paciente_id",l:"Paciente",t:"select",num:1,o:pacOpts},
        ...(r==="admin"?[{n:"especialista_id",l:"Especialista",t:"select",num:1,o:(E||[]).map(e=>[e.id,e.nombre])}]:[]),
        {n:"fecha",l:"Fecha",t:"date",r:1},
        {n:"numero_sesion",l:"N° sesión (opcional)",t:"number",num:1,x:'min="1" max="500"'},
        {n:"objetivo",l:"Objetivo",t:"textarea"},
        {n:"actividades",l:"Actividades realizadas",t:"textarea"},
        {n:"evolucion",l:"Evolución",t:"textarea",r:1},
        {n:"observaciones",l:"Observaciones",t:"textarea"},
        {n:"recomendaciones",l:"Recomendaciones",t:"textarea"},
        {n:"proxima_sesion",l:"Próxima sesión (opcional)",t:"date"}
      ];
      const init={fecha:hoy(),paciente_id:pacOpts[0][0]};
      if(r==="admin"&&E&&E[0]) init.especialista_id=E[0].id;
      formulario("Registrar sesión clínica",F, async v=>{await api("/sesiones-clinicas","POST",v); toast("Sesión clínica registrada"); recargar();}, init);
    };
  }
}

/* ---------------- Personas (pacientes y especialistas) ---------------- */
const PF=(esp,T)=>[{n:"nombre",l:"Nombre completo",r:1},{n:"email",l:"Correo",t:"email",r:1},{n:"password",l:"Contraseña (nueva)",t:"password",x:'minlength="8" autocomplete="new-password"'},{n:"telefono",l:esp?"Teléfono (SMS)":"Teléfono",x:'pattern="[0-9+ ]{6,15}"'},
  ...(esp?[{n:"terapia_id",l:"Especialidad",t:"select",num:1,o:T.map(t=>[t.id,t.nombre])},{n:"cmp",l:"Colegiatura"},{n:"bio",l:"Presentación",t:"textarea"}]:[{n:"dni",l:"DNI",x:'pattern="\\d{8}"'},{n:"nacimiento",l:"Fecha de nacimiento",t:"date"},{n:"direccion",l:"Dirección"}]),{n:"activo",l:"Estado",t:"select",num:1,o:[[1,"Activo"],[0,"Inactivo"]]}];
async function personas(el,tipo){
  const adm=PANEL.rol==="admin",esp=tipo==="especialistas",d=await api(adm?"/admin/"+tipo:"/pacientes"),T=esp?S.pub.terapias:[];
  el.innerHTML=head(esp?"Especialistas":"Pacientes",adm?`<button class="btn" id="n">Agregar</button>`:"")+tbl([["nombre",esp?"Especialista":"Paciente"],esp?["terapia","Especialidad"]:["dni","DNI"],["email","Correo"],["telefono","Teléfono"],["activo","Estado",p=>p.activo?"Activo":"Inactivo"]],d,(p,i)=>(esp?"":bt("h","Historial",i))+(adm?bt("e","Editar",i)+bt("d","Desactivar",i,"x"):""));
  if(adm){const nom=esp?"especialista":"paciente";$("#n",el).onclick=()=>formulario("Nuevo "+nom,PF(esp,T),async v=>{await api("/admin/"+tipo,"POST",v);toast("Registrado");recargar()},{activo:1})}
  wire(el,d,{h:async p=>{try{
    const h=await api(`/pacientes/${p.id}/expediente`);
    const puedeRegistrar=PANEL.rol==="admin"||PANEL.rol==="especialista";
    const m=openModal(`<h3>Expediente de ${esc(p.nombre)}</h3>
      <h4>Tratamientos</h4>${(h.tratamientos&&h.tratamientos.length)?h.tratamientos.map(t=>`<div class="card"><b>${esc(t.diagnostico)}</b> ${badge(t.estado)}<p>${t.hechas}/${t.sesiones_total} sesiones · ${esc(t.indicaciones||"")}</p></div>`).join(""):`<p class="empty">Sin tratamientos registrados.</p>`}
      <h4>Evaluaciones</h4>${evals(h)}
      ${sesionesClinicasHTML(h, puedeRegistrar, p.id)}
      ${docsHTML(h, puedeRegistrar, p.id)}
      <div style="margin-top:14px"><button class="btn o" id="cl">Cerrar</button></div>`);
    wireDocs(m);
    $("#cl",m).onclick=closeModal;
    const ns=$("#nsesion",m); if(ns) ns.onclick=()=>{closeModal(); formSesionClinica(p.id, ()=>{ recargar(); });};
    const nd=$("#ndoc",m); if(nd) nd.onclick=()=>{ closeModal(); formDocumento(p.id, ()=>{ recargar(); }); };
  }catch(x){toast(x.message,1)}},
    e:p=>formulario("Editar",PF(esp,T),async v=>{await api(`/admin/${tipo}/${p.id}`,"PUT",v);toast("Actualizado");recargar()},p),
    d:async p=>{if(confirm("Se desactivará la cuenta y se conservará su historial. ¿Continuar?")){await api(`/admin/${tipo}/${p.id}`,"DELETE");toast("Cuenta desactivada");recargar()}}})}

/* ---------------- Administradores ---------------- */
const SN=[[1,"Activo"],[0,"Inactivo"]];
const AF=(crear)=>[{n:"nombre",l:"Nombre completo",r:1},{n:"email",l:"Correo",t:"email",r:1},
  {n:"password",l:crear?"Contraseña":"Nueva contraseña (opcional)",t:"password",r:crear?1:0,x:'minlength="8" autocomplete="new-password"'},
  {n:"telefono",l:"Teléfono",x:'pattern="[0-9+ ]{6,15}"'},{n:"activo",l:"Estado",t:"select",num:1,o:SN}];
async function vAdmins(el){
  const d=await api("/admin/admins");
  el.innerHTML=head("Administradores",`<button class="btn" id="n">Agregar administrador</button>`)+
    tbl([["nombre","Administrador"],["email","Correo"],["telefono","Teléfono"],["activo","Estado",a=>a.activo?"Activo":"Inactivo"]],d,
      (a,i)=>bt("e","Editar",i)+bt("d","Desactivar",i,"x"));
  $("#n",el).onclick=()=>formulario("Nuevo administrador",AF(true),async v=>{await api("/admin/admins","POST",v);toast("Administrador creado");recargar()},{activo:1});
  wire(el,d,{e:a=>formulario("Editar administrador",AF(false),async v=>{await api("/admin/admins/"+a.id,"PUT",v);toast("Actualizado");recargar()},a),
    d:async a=>{if(confirm("Se desactivará esta cuenta de administrador. ¿Continuar?")){try{await api("/admin/admins/"+a.id,"DELETE");toast("Cuenta desactivada");recargar()}catch(x){toast(x.message,1)}}}})
}

/* ---------------- Catálogos y administración ---------------- */
async function crud(el,c){
  const d=await api("/admin/"+c.p),re=()=>crud(el,c);
  el.innerHTML=head(c.t,c.ro?"":`<button class="btn" id="n">Agregar</button>`)+tbl(c.cols,d,(r,i)=>(c.ro?"":bt("e","Editar",i))+bt("d","Eliminar",i,"x"));
  if(!c.ro)$("#n",el).onclick=()=>formulario(c.t,c.f,async v=>{await api("/admin/"+c.p,"POST",v);toast("Guardado");re()});
  wire(el,d,{e:r=>formulario("Editar",c.f,async v=>{await api(`/admin/${c.p}/${r.id}`,"PUT",v);toast("Actualizado");re()},r),
    d:async r=>{if(confirm("¿Eliminar este registro?")){try{await api(`/admin/${c.p}/${r.id}`,"DELETE");toast("Eliminado");re()}catch(x){toast(x.message,1)}}}})}
const vTer=el=>crud(el,{t:"Terapias y precios",p:"terapias",cols:[["nombre","Nombre"],["descripcion","Descripción"],["precio","Precio",t=>money(t.precio)],["activo","Estado",r=>r.activo?"Activa":"Inactiva"]],f:[{n:"nombre",l:"Nombre",r:1},{n:"descripcion",l:"Descripción",t:"textarea"},{n:"precio",l:"Precio de la sesión (S/)",t:"number",num:1,r:1,x:'min="1" step="0.01"'},{n:"activo",l:"Estado",t:"select",num:1,o:SN}]});
const vMsg=el=>crud(el,{t:"Mensajes de contacto",p:"mensajes",ro:1,cols:[["creado","Fecha"],["nombre","Nombre"],["email","Correo"],["mensaje","Mensaje"]]});
async function vHor(el){const E=await api("/admin/especialistas");return crud(el,{t:"Horarios de atención",p:"horarios",cols:[["especialista","Especialista"],["dia","Día",r=>DIAS[r.dia]],["inicio","Desde"],["fin","Hasta"]],f:[{n:"especialista_id",l:"Especialista",t:"select",num:1,o:E.map(e=>[e.id,e.nombre])},{n:"dia",l:"Día",t:"select",num:1,o:DIAS.map((d,i)=>[i,d])},{n:"inicio",l:"Desde",t:"time",r:1},{n:"fin",l:"Hasta",t:"time",r:1}]})}
async function vRec(el){
  el.innerHTML=`<div id="r1"></div><div id="r2" style="margin-top:28px"></div><div id="r3" style="margin-top:28px"></div>`;
  const S2=await api("/admin/salas");
  await crud($("#r1"),{t:"Salas",p:"salas",cols:[["nombre","Sala"],["tipo","Tipo"],["activo","Estado",r=>r.activo?"Activa":"Inactiva"]],f:[{n:"nombre",l:"Nombre",r:1},{n:"tipo",l:"Tipo"},{n:"activo",l:"Estado",t:"select",num:1,o:SN}]});
  await crud($("#r2"),{t:"Equipos y mantenimiento",p:"equipos",cols:[["nombre","Equipo"],["sala","Sala"],["estado","Estado",r=>badge(r.estado)],["prox_mantenimiento","Próximo mantenimiento",r=>{const p=r.prox_mantenimiento;return p&&p<=hoy()?`<b style="color:var(--bad)">${p} (vencido)</b>`:esc(p)}]],f:[{n:"nombre",l:"Equipo",r:1},{n:"sala_id",l:"Sala",t:"select",num:1,o:S2.map(s=>[s.id,s.nombre])},{n:"estado",l:"Estado",t:"select",o:[["operativo","Operativo"],["mantenimiento","En mantenimiento"],["fuera de servicio","Fuera de servicio"]]},{n:"prox_mantenimiento",l:"Próximo mantenimiento",t:"date"}]});
  await ocup($("#r3"))}
async function ocup(el){const f=el.dataset.f||hoy(),o=await api("/admin/ocupacion?fecha="+f),H=[...Array(12).keys()].map(i=>String(i+8).padStart(2,"0")+":00");
  el.innerHTML=`<div class="hd"><h3>Ocupación de salas</h3><input type="date" value="${f}" style="width:auto"></div><div class="tw"><table class="occ"><tr><th>Sala</th>${H.map(h=>`<th>${h.slice(0,2)}</th>`).join("")}</tr>${o.salas.map(s=>`<tr><td>${esc(s.nombre)}${s.activo?"":" (inactiva)"}<small>${s.eq_ok} equipos operativos${s.eq_mant?` · ${s.eq_mant} en mantenimiento`:""}</small></td>${H.map(h=>`<td class="${o.uso.some(u=>u.sala_id===s.id&&u.hora===h)?"on":""}"></td>`).join("")}</tr>`).join("")}</table></div>`;
  $("input",el).onchange=e=>{el.dataset.f=e.target.value;ocup(el)}}
async function vRes(el){
  const s=await api("/admin/stats"), mx=a=>Math.max(1,...(a||[]).map(x=>+x.n||0));
  const bars=a=>(a&&a.length)?a.map(x=>`<div class="row"><span>${esc(x.k)}</span><div class="bar"><i style="width:${((+x.n||0)/mx(a)*100).toFixed(1)}%"></i></div><b>${x.n}</b></div>`).join(""):`<p class="empty">Sin datos.</p>`;
  const ing=s.ingresos||{};
  const kpis=[
    ["Citas hoy", s.hoy, "Agenda del día"],
    ["Pendientes", s.pendientes, "Por confirmar/atender"],
    ["Pacientes activos", s.pacientes, "Cuentas activas"],
    ["Especialistas", s.especialistas, "Profesionales activos"],
    ["Tratamientos activos", s.tratamientos_activos||0, "En seguimiento"],
    ["Nuevos pacientes (mes)", s.nuevos_pacientes_mes||0, "Este mes"],
    ["Ingresos diarios", money(ing.diario||0), "Pagos confirmados"],
    ["Ingresos mensuales", money(ing.mensual||0), "Mes actual"],
  ];
  el.innerHTML=head("Panel general", `<span class="hint">Datos en tiempo real</span>`)+
    `<div class="kpi-grid">${kpis.map(k=>`<div class="kpi"><div class="k">${esc(k[0])}</div><div class="v">${esc(k[1])}</div><small>${esc(k[2])}</small></div>`).join("")}</div>`+
    `<div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px">`+
      `<div class="card"><div class="hd" style="margin:0 0 10px"><h4>Citas por estado</h4></div>${bars(s.por_estado)}</div>`+
      `<div class="card"><div class="hd" style="margin:0 0 10px"><h4>Citas por servicio</h4></div>${bars(s.por_terapia)}</div>`+
    `</div>`+
    `<div class="card" style="margin-top:16px"><div class="hd" style="margin:0 0 10px"><h4>Indicadores operativos</h4></div>
      <div class="stats" style="margin:0">${[["Completadas",s.completadas||0],["Canceladas",s.canceladas||0],["Pacientes en seguimiento",s.pacientes_seguimiento||0],["Equipos fuera de operación",s.mantenimiento||0]].map(x=>`<div class="card" style="box-shadow:none;background:#f8fbfe"><b style="font-size:1.6rem">${esc(x[1])}</b>${esc(x[0])}</div>`).join("")}</div>
    </div>`;
}
async function vPerfil(el){const u=S.user,pa=u.rol==="paciente";
  const fotoBlock=`<div class="card" style="max-width:520px;display:flex;align-items:center;gap:16px;margin-bottom:14px"><div id="pfotoPrev" style="cursor:pointer" title="Cambiar foto de perfil">${fotoHTML(u,72)}</div><div><b>${esc(u.nombre||'')}</b><div class="hint" style="margin:4px 0 8px">${{admin:'Admin',especialista:'Doctor',paciente:'Paciente'}[u.rol]||u.rol}</div><button type="button" class="btn o" id="btnFoto">Cambiar foto</button></div></div>`;
  if(pa){
    const dato=(l,v)=>`<label>${l}<input value="${esc(v??"")}" disabled></label>`;
    el.innerHTML=head("Mis datos")+fotoBlock+`<div class="card grid" style="max-width:520px">
      ${dato("Nombre",u.nombre)}${dato("Correo",u.email)}${dato("Teléfono",u.telefono)}${dato("DNI",u.dni)}
      </div><p class="hint">Si necesitas corregir los datos anteriores, solicítalo en recepción.</p>
      ${head("Dirección y contraseña")}<form class="card grid" style="max-width:520px">
      <label>Dirección<input name="direccion" value="${esc(u.direccion??"")}" maxlength="150" placeholder="Av. Jr. / número / distrito"></label>
      <label>Nueva contraseña (opcional)<input type="password" name="password" minlength="8" autocomplete="new-password"></label>
      <p class="err"></p><button class="btn">Guardar cambios</button></form>`;
    $("#btnFoto",el).onclick=subirFoto; $("#pfotoPrev",el).onclick=subirFoto;
    $("form",el).onsubmit=async e=>{e.preventDefault();
      const f=e.target,dir=f.direccion.value.trim(),pwd=f.password.value;
      try{
        if(dir!==(u.direccion||"")){await api("/yo/direccion","PUT",{direccion:dir||null});u.direccion=dir||null}
        if(pwd){await api("/yo/password","PUT",{password:pwd});f.password.value=""}
        toast("Cambios guardados")
      }catch(x){$(".err",el).textContent=x.message}}
    return
  }
  el.innerHTML=head("Mis datos")+fotoBlock+`<form class="card grid" style="max-width:520px"><label>Nombre<input name="nombre" value="${esc(u.nombre)}" required minlength="3"></label><label>Correo<input value="${esc(u.email)}" disabled></label><label>Teléfono<input name="telefono" value="${esc(u.telefono)}" pattern="[0-9+ ]{6,15}"></label><label>Nueva contraseña (opcional)<input type="password" name="password" minlength="8" autocomplete="new-password"></label><p class="err"></p><button class="btn">Guardar cambios</button></form>`;
  $("#btnFoto",el).onclick=subirFoto; $("#pfotoPrev",el).onclick=subirFoto;
  $("form",el).onsubmit=async e=>{e.preventDefault();const o=Object.fromEntries(new FormData(e.target));Object.keys(o).forEach(k=>{if(o[k]==="")o[k]=null});
    try{await api("/yo","PUT",o);await cargar();toast("Datos actualizados");panelHead(PANEL.rol, PANEL.tab);const pv=document.getElementById('pfotoPrev'); if(pv) pv.innerHTML=fotoHTML(S.user,72);}catch(x){$(".err",el).textContent=x.message}}}
