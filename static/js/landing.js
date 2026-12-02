/* landing.js — página pública (inicio). */
/* ---------- landing ---------- */
const DIR_CLINICA = "Jr. Federico Galvez Durand #235, Huancayo, Peru, 12001";
const BANNER_URL = "/imagenes/" + encodeURIComponent("Banner médico Moova Clinic.png");
/* ---------- landing ---------- */
function landing(){const P=S.pub,T=P.terapias||[],E=P.especialistas||[],SV=P.servicios||[],SL=P.salas||[],
  MAP_Q=encodeURIComponent(DIR_CLINICA);
  const cifras=[[T.length,"Especialidades"],[E.length,"Especialistas"],[SL.length,"Salas de atención"],[P.equipos||0,"Equipos operativos"]];
  $("#app").innerHTML=`<section class="hero" style="--hero-img:url('${BANNER_URL}')"><div>
    <div class="kicker">Centro de rehabilitación · Huancayo</div>
    <h1>Recupera el movimiento,<br>sesión a sesión.</h1>
    <p class="lead">Terapia física con especialistas colegiados, citas en línea sin cruces de horario y tu tratamiento siempre a la mano.</p>
    <div class="cta"><button class="btn" id="h1">Reservar una cita</button><button class="btn o" id="h2">Registrarme</button></div></div></section>
  <div class="strip">${cifras.map(c=>`<div><b>${c[0]}</b><small>${c[1]}</small></div>`).join("")}</div>

  <section class="sec" id="servicios">
    <div class="kicker">Lo que ofrecemos</div><h2>Terapias y servicios</h2>
    <p class="lead">Cada plan se adapta a tu diagnóstico y queda registrado en tu historia: sesiones, avances e indicaciones de tu especialista.</p>
    <div class="grid3">${T.map((t,i)=>`<div class="card">${icon(i)}<h4>${esc(t.nombre)}</h4><p>${esc(t.descripcion)}</p></div>`).join("")}</div>
    ${SV.length?`<div class="chips">${SV.map(s=>`<span>${esc(s.nombre)} · ${esc(s.duracion_min)} min</span>`).join("")}</div>`:""}
  </section>

  <section class="sec alt" id="equipo">
    <div class="kicker">Quiénes te atienden</div><h2>Profesionales que te acompañan</h2>
    <p class="lead">Especialistas colegiados con experiencia en rehabilitación física, neurológica y deportiva.</p>
    <div class="grid3">${E.map((e,i)=>{const F=[
      "/imagenes/especialistas/Becky%20Ventosilla.png",
      "/imagenes/especialistas/lic.Bryan%20Navarro.png",
      "/imagenes/especialistas/lic.Myriam%20Trigoso.png",
      "/imagenes/especialistas/m%C3%A9dic.png"
    ];const foto=F[i];const ava=foto?`<img class="ava foto" src="${foto}" alt="${esc(e.nombre)}">`:`<div class="ava">${esc(e.nombre.split(" ").slice(-2).map(x=>x[0]).join(""))}</div>`;return `<div class="card">${ava}<h4>${esc(e.nombre)}</h4><b>${esc(e.terapia)}</b><p>${esc(e.bio||"")}</p><p><small>${esc(e.cmp||"")}</small></p></div>`;}).join("")}</div>
  </section>

  <section class="sec" id="instalaciones"><div class="two">
    <div><div class="kicker">Nuestro espacio</div><h2>Instalaciones pensadas para tu recuperación</h2>
      <p class="lead">${SL.length} ambientes de atención y ${P.equipos||0} equipos operativos, con mantenimiento controlado para que cada sesión sea segura.</p></div>
    <div class="chips">${SL.map(s=>`<span>${esc(s.nombre)}</span>`).join("")}</div>
  </div></section>

  <section class="sec alt" id="beneficios">
    <div class="kicker">Por qué elegirnos</div><h2>Tu recuperación, más simple y más clara</h2>
    <p class="lead">Todo el circuito de atención en un solo lugar, pensado para que solo te ocupes de mejorar.</p>
    <div class="grid3">${[["Reserva en línea","Elige especialista, día y hora sin llamar ni esperar."],["Sin cruces de horario","El sistema bloquea automáticamente los horarios ya tomados."],["Tu tratamiento visible","Revisa tus sesiones realizadas, próximas citas y progreso."],["Indicaciones a la mano","Lo que tu especialista registra queda guardado en tu cuenta."]].map(b=>`<div class="feat"><h4>${b[0]}</h4><p>${b[1]}</p></div>`).join("")}</div>
  </section>

  <section class="sec alt" id="faq">
    <div class="kicker">Dudas frecuentes</div><h2>Todo lo que necesitas saber</h2>
    <div class="faq">
      <details open><summary>¿Cómo reservo una cita?</summary><p>Crea tu cuenta o ingresa, haz clic en “Reservar cita”, elige la terapia, al especialista, la fecha y el horario disponible.</p></details>
      <details><summary>¿Puedo elegir especialista y horario?</summary><p>Sí. La plataforma muestra los horarios libres de cada especialista y bloquea automáticamente los que ya están reservados.</p></details>
      <details><summary>¿Dónde y cuándo atienden?</summary><p>Estamos en ${esc(DIR_CLINICA)}. Atendemos de lunes a viernes, de 8:00 a 19:00.</p></details>
      <details><summary>¿Qué información puede ver mi especialista?</summary><p>Su evaluación, las indicaciones registradas y el progreso de cada sesión, para ajustar el tratamiento a tu evolución.</p></details>
      <details><summary>¿Puedo reprogramar o cancelar mi cita?</summary><p>Sí. Desde “Mi panel → Mis citas” puedes modificar el horario o cancelar la reserva cuando lo necesites.</p></details>
    </div>
  </section>

  <section class="sec ubi-sec" id="ubicacion">
    <div class="kicker">Ubicación</div><h2>Encuéntranos en Huancayo</h2>
    <div class="ubi-grid">
      <div>
        <p class="lead"><b>${esc(DIR_CLINICA)}</b></p>
        <div class="mapa">
          <iframe title="Ubicación de MOOVA Clinic en Google Maps"
            src="https://www.google.com/maps?q=${MAP_Q}&z=17&hl=es&output=embed"
            loading="lazy" referrerpolicy="no-referrer-when-downgrade" allowfullscreen></iframe>
        </div>
        <div class="mapa-fallback"><p><b>MOOVA Clinic</b><br>${esc(DIR_CLINICA)}</p><a class="btn o" href="https://www.google.com/maps/search/?api=1&query=${MAP_Q}" target="_blank" rel="noopener">Abrir en Google Maps</a></div>
        <div class="chips"><a class="lk" href="https://www.google.com/maps/search/?api=1&query=${MAP_Q}" target="_blank" rel="noopener">Cómo llegar en Google Maps ↗</a></div>
      </div>
      <div class="hero-art">
        <span class="tag">Seguimiento objetivo</span>
        <svg class="gonio" viewBox="0 0 360 300" role="img" aria-label="Goniómetro midiendo el rango de movimiento"><path pathLength="100" class="g-arc" d="M260 240A200 200 0 0 0 128.4 52.1"/><path class="g-base" d="M60 240H300"/><g class="arm"><line x1="60" y1="240" x2="260" y2="240"/><circle cx="260" cy="240" r="11"/></g><text x="70" y="215" id="deg">0°</text></svg>
      </div>
    </div>
  </section>

  <section class="banner"><div><h2>¿Listo para volver a moverte?</h2><p>Agenda tu primera evaluación en pocos minutos.</p></div><button class="btn" id="h3">Reservar una cita</button></section>

  <section class="sec alt" id="contacto"><div class="two">
    <div><div class="kicker">Escríbenos</div><h2>Estamos para ayudarte</h2>
      <p class="lead">${esc(DIR_CLINICA)} · Lunes a viernes, 8:00 a 19:00. Responderemos a tu correo en horario de atención.</p>
      <div class="chips"><span>Citas en línea</span><span>Seguimiento de tratamiento</span><span>Huancayo · Junín</span></div></div>
    <form class="grid" id="cf"><label>Nombre<input name="nombre" required minlength="2"></label><label>Correo<input name="email" type="email" required></label><label>Mensaje<textarea name="mensaje" required minlength="5"></textarea></label><p class="err"></p><button class="btn">Enviar mensaje</button></form>
  </div></section>

  <footer><div class="fcols">
    <div><h4 style="font-size:1.3rem;color:#fff">moova <span style="color:#C8F7FA">CLINIC</span></h4>
      <p>Rehabilitación y movimiento en Huancayo. Citas en línea, sin cruces de horario y con seguimiento de tu progreso.</p></div>
    <div><h4>Especialidades</h4>${T.slice(0,6).map(t=>`<a href="#/servicios">${esc(t.nombre)}</a><br>`).join("")}</div>
    <div><h4>Explora</h4><a href="#/">Inicio</a><br><a href="#/equipo">Profesionales</a><br><a href="#/instalaciones">Instalaciones</a><br><a href="#/beneficios">Beneficios</a><br><a href="#/ubicacion">Ubicación</a><br><a href="#/faq">Preguntas frecuentes</a></div>
    <div><h4>Atención</h4><p>${esc(DIR_CLINICA)}<br>Lunes a viernes<br>8:00 a 19:00</p></div>
  </div><div class="fbot">© ${new Date().getFullYear()} MOOVA Clinic · Huancayo, Perú</div></footer>`;
  $("#h1").onclick=reservarCTA;$("#h2").onclick=()=>auth("reg");$("#h3").onclick=reservarCTA;
  const dg=$("#deg"),t0=performance.now();(function f(t){const k=Math.min(1,(t-t0-200)/2200);dg.textContent=Math.round(70*(1-Math.pow(1-Math.max(0,k),3)))+"°";if(k<1&&$("#deg")===dg)requestAnimationFrame(f)})(t0);
  setTimeout(()=>{if($("#deg")===dg)dg.textContent="70°"},2400);   // valor final aunque rAF esté pausado
  $("#cf").onsubmit=async e=>{e.preventDefault();try{await api("/contacto","POST",Object.fromEntries(new FormData(e.target)));e.target.reset();toast("Mensaje enviado. ¡Gracias!")}catch(x){$(".err",e.target).textContent=x.message}}}


async function renderLanding(){
  if(!S.pub){try{S.pub=await api("/publico")}catch(e){toast(e.message,1)}}
  nav();
  landing();
  const id=(location.hash||"#/").slice(2);
  if(id)setTimeout(()=>document.getElementById(id)?.scrollIntoView(),120);
}
addEventListener("hashchange",()=>{if(location.hash.startsWith("#/"))renderLanding()});
(async()=>{if(S.token)await cargar();await renderLanding()})();
