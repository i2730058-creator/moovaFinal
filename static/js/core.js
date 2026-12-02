/* core.js — sesión, utilidades y modal de acceso. Se usa en TODAS las páginas. */
const $=(s,e=document)=>e.querySelector(s), $$=(s,e=document)=>[...e.querySelectorAll(s)];
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const S={token:localStorage.getItem("t"),user:null,pub:null};
const hoy=()=>new Date(Date.now()-new Date().getTimezoneOffset()*6e4).toISOString().slice(0,10);
const fmt=(f,h)=>new Date(f+"T"+h).toLocaleString("es-PE",{weekday:"short",day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"});
const badge=e=>`<span class="b ${String(e).split(" ")[0]}">${esc(e)}</span>`;
const DIAS=["Lunes","Martes","Miércoles","Jueves","Domingo"].slice(0,3).concat(["Jueves","Viernes","Sábado","Domingo"]);
const bt=(a,t,i,c="")=>`<button class="lk ${c}" data-a="${a}" data-i="${i}">${t}</button>`;
const head=(t,x="")=>`<div class="hd"><h3>${t}</h3>${x}</div>`;
const wire=(el,d,H)=>$$("[data-a]",el).forEach(b=>b.onclick=()=>H[b.dataset.a](d[b.dataset.i]));
const money=n=>"S/ "+Number(n||0).toFixed(2);

async function api(p,m="GET",b){
  const r=await fetch("/api"+p,{method:m,headers:{"Content-Type":"application/json",...(S.token?{Authorization:"Bearer "+S.token}:{})},body:b?JSON.stringify(b):undefined});
  let d=null;try{d=await r.json()}catch{}
  if(!r.ok){
    if(r.status===401&&S.token){S.token=null;S.user=null;localStorage.removeItem("t");location.href="/index.html"}
    const x=d?.detail;throw new Error(Array.isArray(x)?x.map(e=>e.loc.slice(-1)[0]+": "+e.msg).join("; "):x||"Ocurrió un error")
  }
  return d
}
function toast(t,bad){const e=$("#toast");if(!e)return;e.textContent=t;e.className="show"+(bad?" bad":"");clearTimeout(toast.t);toast.t=setTimeout(()=>e.className="",3400)}
function openModal(h){const m=$("#modal");m.innerHTML=`<div role="dialog" aria-modal="true">${h}</div>`;m.classList.add("show");m.onclick=e=>{if(e.target===m)closeModal()};return m.firstChild}
function closeModal(){$("#modal").classList.remove("show")}
addEventListener("keydown",e=>{if(e.key==="Escape")closeModal()});

const logo=()=>`<a class="logo" href="/index.html"><img src="/imagenes/clinic_nuevoantiguo1.png" alt="MOOVA Clinic"></a>`;

function tbl(cols,data,acts){return `<div class="tw"><table><thead><tr>${cols.map(c=>`<th>${c[1]}</th>`).join("")}${acts?"<th></th>":""}</tr></thead><tbody>${data.length?data.map((r,i)=>`<tr>${cols.map(c=>`<td>${c[2]?c[2](r):esc(r[c[0]])}</td>`).join("")}${acts?`<td class="ac">${acts(r,i)}</td>`:""}</tr>`).join(""):`<tr><td colspan="9" class="empty">Aún no hay registros.</td></tr>`}</tbody></table></div>`}

function formulario(t,F,sub,v={},ok="Guardar"){
  const m=openModal(`<h3>${esc(t)}</h3><form class="grid">${F.map(f=>`<label>${f.l}${f.t==="select"?`<select name="${f.n}">${f.o.map(o=>`<option value="${esc(o[0])}" ${String(v[f.n]??"")===String(o[0])?"selected":""}>${esc(o[1])}</option>`).join("")}</select>`:f.t==="textarea"?`<textarea name="${f.n}">${esc(v[f.n])}</textarea>`:`<input name="${f.n}" type="${f.t||"text"}" value="${esc(v[f.n])}" ${f.r?"required":""} ${f.x||""}>`}</label>`).join("")}<p class="err"></p><button class="btn">${ok}</button></form>`);
  $("form",m).onsubmit=async e=>{e.preventDefault();const o=Object.fromEntries(new FormData(e.target));
    F.forEach(f=>{if(o[f.n]==="")o[f.n]=null;else if(f.num)o[f.n]=Number(o[f.n])});
    try{await sub(o);closeModal()}catch(x){$(".err",m).textContent=x.message}}
}
function icon(i){const p=["M6 4v8M18 12v8M6 12a6 6 0 0 0 12 0M12 12v0","M12 4a5 5 0 0 0-5 5c0 2 1 3 1 5h8c0-2 1-3 1-5a5 5 0 0 0-5-5zM9 18h6M10 21h4","M3 14l4-4 3 3 4-6 3 4 4-2","M12 7a3 3 0 1 0 0-.1M6 21v-6a6 6 0 0 1 12 0v6"];return `<svg viewBox="0 0 24 24"><path d="${p[i%4]}"/></svg>`}

async function cargar(){try{S.user=await api("/yo")}catch{S.user=null}}
function destino(){return S.user?.rol==="admin"?"/admin.html":S.user?.rol==="especialista"?"/especialista.html":"/paciente.html"}
function nav(){const n=$("#nav");if(!n)return;
  n.innerHTML=logo()+`<nav><a href="/index.html#servicios">Servicios</a><a href="/index.html#equipo">Profesionales</a><a href="/index.html#instalaciones">Instalaciones</a><a href="/index.html#beneficios">Beneficios</a><a href="/index.html#ubicacion">Ubicación</a><a href="/index.html#faq">Preguntas</a><a href="/index.html#contacto">Contacto</a></nav><div class="sp">`+
  (S.user?`<a class="btn o" href="${destino()}">Mi panel</a><button class="btn" id="out">Salir</button>`:`<button class="btn o" id="li">Ingresar</button><button class="btn" id="rs">Reservar cita</button>`)+`</div>`;
  if(S.user)$("#out",n).onclick=async()=>{try{await api("/logout","POST")}catch{}S.token=null;S.user=null;localStorage.removeItem("t");location.href="/index.html"};
  else{$("#li",n).onclick=()=>auth("login");$("#rs",n).onclick=reservarCTA}
}
function reservarCTA(){if(!S.user)return auth("reg","Crea tu cuenta para reservar tu cita.","/paciente.html?tab=citas&reservar=1");if(S.user.rol!=="paciente"){location.href=destino();return}location.href="/paciente.html?tab=citas&reservar=1"}

function auth(modo,nota="",next=""){
  const p=new URLSearchParams({modo:modo||"login"});
  if(nota) p.set("nota",nota);
  if(next) p.set("next",next);
  location.href="/auth.html?"+p.toString();
}
