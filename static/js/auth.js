/* auth.js - página completa de ingreso/registro (split screen) */
function authNota(){
  const n=new URLSearchParams(location.search).get("nota");
  return n?`<p class="sub">${esc(n)}</p>`:`<p class="sub">${modoActual()==="reg"?"Completa tus datos para reservar tu cita.":"Ingresa con tu correo y contraseña."}</p>`;
}
function modoActual(){
  const m=new URLSearchParams(location.search).get("modo");
  return m==="reg"?"reg":"login";
}
function nextDestino(){
  const n=new URLSearchParams(location.search).get("next");
  if(n && n.startsWith("/") && !n.startsWith("//")) return n;
  return null;
}
function renderAuth(){
  const reg=modoActual()==="reg";
  document.title=(reg?"Crear cuenta":"Ingresar")+" · MOOVA Clinic";
  const box=$("#authBox"); if(!box) return;
  box.innerHTML=`<h2>${reg?"Crea tu cuenta":"Ingresa a MOOVA"}</h2>${authNota()}<form class="grid" novalidate>
    ${reg?`<label>DNI<input id="dni" name="dni" inputmode="numeric" pattern="\\d{8}" maxlength="8" placeholder="8 dígitos" title="Solo números" required autocomplete="off"></label><p class="hint" id="dh">Ingresa tu DNI y completaremos tu nombre automáticamente.</p><label>Nombre completo<input id="rn" name="nombre" required minlength="3" readonly placeholder="Se completa con tu DNI" autocomplete="off"></label>`:""}
    <label>Correo<input name="email" type="email" required autocomplete="email"></label>
    ${reg?`<label>Teléfono<input name="telefono" pattern="[0-9+ ]{6,15}" placeholder="964000111" autocomplete="tel"></label>`:""}
    <label>Contraseña<input name="password" type="password" required ${reg?'minlength="8" autocomplete="new-password"':'autocomplete="current-password"'}></label>
    <p class="err" id="err"></p>
    <button class="btn" id="submitBtn">${reg?"Registrarme":"Ingresar"}</button>
    <button type="button" class="lk" id="sw">${reg?"Ya tengo cuenta":"¿Aún no tienes cuenta? Regístrate"}</button>
  </form>`;

  if(reg){
    const di=$("#dni",box),nm=$("#rn",box),hint=$("#dh",box);let ultimo="";
    const buscar=async()=>{
      const v=di.value.replace(/\D/g,"");if(di.value!==v)di.value=v;
      if(v.length!==8||v===ultimo)return;
      ultimo=v;hint.className="hint cargando";hint.textContent="Consultando DNI...";
      try{const d=await api("/dni/"+v);if(di.value!==v)return;
        nm.value=d.nombre;nm.readOnly=true;hint.className="hint ok";hint.textContent="DNI verificado: "+d.nombre;
      }catch(x){if(di.value!==v)return;nm.readOnly=false;nm.placeholder="Escribe tu nombre completo";hint.className="hint err";hint.textContent=x.message}
    };
    di.oninput=()=>{
      di.value=di.value.replace(/\D/g,"").slice(0,8);
      if(di.value.length===8)buscar();
      else{ultimo="";nm.value="";nm.readOnly=true;nm.placeholder="Se completa con tu DNI";hint.className="hint";hint.textContent="Ingresa tu DNI y completaremos tu nombre automáticamente."}
    };
    di.onblur=buscar;
  }

  $("#sw",box).onclick=()=>{
    const p=new URLSearchParams(location.search);
    p.set("modo", reg?"login":"reg");
    history.replaceState(null,"","/auth.html?"+p.toString());
    renderAuth();
  };

  $("form",box).onsubmit=async e=>{
    e.preventDefault();
    const err=$("#err",box), btn=$("#submitBtn",box);
    err.textContent="";
    const o=Object.fromEntries(new FormData(e.target));
    $$("input",box).forEach(i=>{if(o[i.name]==="")o[i.name]=null});
    if(reg){
      const dni=(o.dni||"").replace(/\D/g,"");
      if(dni.length!==8){err.textContent="El DNI debe tener 8 dígitos"; return}
      o.dni=dni;
      if(!o.nombre||o.nombre.trim().length<3){err.textContent="Ingresa tu nombre completo"; return}
      if(!o.password||o.password.length<8){err.textContent="La contraseña debe tener al menos 8 caracteres"; return}
    }
    btn.disabled=true; btn.textContent=reg?"Creando cuenta…":"Ingresando…";
    try{
      if(reg) await api("/registro","POST",o);
      const r=await api("/login","POST",{email:o.email,password:o.password});
      S.token=r.token; localStorage.setItem("t",r.token);
      await cargar();
      const next=nextDestino();
      location.href=next || destino();
    }catch(x){
      err.textContent=x.message;
      btn.disabled=false; btn.textContent=reg?"Registrarme":"Ingresar";
    }
  };
}

(async()=>{
  if(S.token) await cargar();
  if(S.user){
    location.href=nextDestino() || destino();
    return;
  }
  renderAuth();
})();
