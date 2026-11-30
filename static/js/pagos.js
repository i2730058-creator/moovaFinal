/* pagos.js — modal de pago real al reservar una cita.
   NUNCA marca un pago como exitoso: espera la confirmación del proveedor. */

async function cancelarCita(cita_id){
  try{await api("/citas/"+cita_id,"PATCH",{estado:"cancelada"})}catch{}
}

function cargarScript(src){
  return new Promise((res,rej)=>{
    const s=document.createElement("script");s.src=src;s.async=true;
    s.onload=()=>res();s.onerror=()=>rej(new Error("No se pudo cargar el SDK de pagos"));
    document.head.appendChild(s);
  });
}

function tokenizarNiubiz(){
  return new Promise((res,rej)=>{
    let done=false;
    const cb=(err,data)=>{if(done)return;done=true;err?rej(new Error(err.message||String(err))):res(data)};
    let r;
    try{r=window.payform.createToken(cb)}catch(e){rej(e);return}
    if(r&&typeof r.then==="function")r.then(d=>{if(!done){done=true;res(d)}},e=>{if(!done){done=true;rej(e)}});
  });
}

async function abrirPago(cita_id,terapia_id){
  const t=(S.pub.terapias||[]).find(x=>x.id==terapia_id);
  const monto=t?.precio||0;
  let metodos;
  try{metodos=await api("/pagos/metodos")}
  catch(x){toast(x.message,1);await cancelarCita(cita_id);return false}

  const activos=metodos.filter(m=>m.configurado);
  if(!activos.length){
    const m=openModal(`<h3>Pagos no disponibles</h3><p>Para cobrar en línea hay que contratar Yape Empresas, Plin Empresas o Niubiz y configurar sus credenciales. Revisa <b>PAYMENTS.md</b>.</p><p class="err">No se simuló ningún pago.</p><button class="btn o" id="pc">Cancelar reserva</button>`);
    return new Promise(res=>{$("#pc",m).onclick=async()=>{await cancelarCita(cita_id);closeModal();res(false)}});
  }

  return new Promise(resolve=>{
    const m=openModal(`<h3>Pagar cita</h3>
      <p>${esc(t?.nombre||"Sesión")} · <b>${money(monto)}</b></p>
      <div class="pay-methods">${metodos.map(x=>`<button type="button" class="pay-method" data-m="${x.id}" ${x.configurado?"":"disabled title='Sin contrato configurado'"}>${x.nombre}<small>${x.configurado?esc(x.detalle):"No configurado"}</small></button>`).join("")}</div>
      <div id="pay-body" class="pay-box">Elige un método de pago</div>
      <p class="err" id="pay-err"></p><button type="button" class="lk" id="pc">Cancelar reserva</button>`);

    let pago=null,timer=null,terminado=false;
    const body=$("#pay-body",m),err=$("#pay-err",m);
    const finish=async ok=>{
      if(terminado)return;terminado=true;
      if(timer)clearInterval(timer);
      closeModal();resolve(ok);
    };
    $("#pc",m).onclick=async()=>{await cancelarCita(cita_id);await finish(false)};

    async function elegir(metodo){
      $$(".pay-method",m).forEach(b=>b.classList.toggle("on",b.dataset.m===metodo));
      body.innerHTML="Generando cobro…";err.textContent="";
      try{pago=await api("/pagos/iniciar","POST",{cita_id,metodo})}
      catch(x){body.innerHTML="No se pudo iniciar el cobro.";err.textContent=x.message;return}
      if(pago.ya_pagado){body.innerHTML=`<p class="pay-ok">Esta cita ya está pagada.</p>`;setTimeout(()=>finish(true),900);return}
      if(metodo==="tarjeta")return tarjeta(pago);
      qr(pago,metodo);
    }

    function qr(p,metodo){
      body.innerHTML=`<img class="qr" src="${esc(p.qr)}" alt="QR de ${metodo}"><p>Escanea con ${metodo==="yape"?"Yape":"tu app bancaria Plin"}</p>
        <p class="pay-ref">${esc(p.referencia)}</p><button type="button" class="btn" id="ver">Verificar pago</button><p class="hint" id="pe">Esperando confirmación del proveedor…</p>`;
      const ver=$("#ver",m);
      const comprobar=async manual=>{
        if(terminado)return;
        if(manual){ver.disabled=true;ver.textContent="Verificando…"}
        try{const r=await api("/pagos/"+p.pago_id+"/verificar","POST");
          if(r.pagado){$("#pe",m).innerHTML=`<span class="pay-ok">Pago confirmado por ${metodo.toUpperCase()}</span>`;await finish(true)}
          else if(manual){toast("El proveedor todavía no confirma el pago",1)}
        }catch(x){if(manual)err.textContent=x.message}
        if(manual&&!terminado){ver.disabled=false;ver.textContent="Verificar pago"}
      };
      ver.onclick=()=>comprobar(true);
      timer=setInterval(()=>comprobar(false),5000);
    }

    async function tarjeta(p){
      body.innerHTML=`<p>Conectando con Niubiz…</p>`;
      try{
        await cargarScript(p.sdk_url);
        if(!window.payform||typeof window.payform.build!=="function")throw new Error("El SDK de Niubiz no cargó correctamente");
        body.innerHTML=`<div id="niubiz-form"></div><label style="margin-top:10px">CVV<input id="pcvv" inputmode="numeric" maxlength="4" placeholder="123"></label><button type="button" class="btn" id="ptar">Pagar ${money(p.monto)}</button>`;
        try{window.payform.build(p.merchantId,p.sessionKey,"niubiz-form")}
        catch(e){window.payform.build({merchantId:p.merchantId,sessionKey:p.sessionKey,containerId:"niubiz-form"})}
        $("#ptar",m).onclick=async()=>{
          err.textContent="";
          try{
            const tk=await tokenizarNiubiz();
            const token=tk.cardToken||tk.token||tk.tokenId;
            if(!token)throw new Error("Niubiz no devolvió un token de tarjeta");
            $("#ptar",m).disabled=true;$("#ptar",m).textContent="Autorizando…";
            await api("/pagos/tarjeta/cobrar","POST",{pago_id:p.pago_id,card_token:token,cvv:$("#pcvv",m).value.trim()});
            await finish(true);
          }catch(x){err.textContent=x.message;$("#ptar",m).disabled=false;$("#ptar",m).textContent="Pagar "+money(p.monto)}
        };
      }catch(x){body.innerHTML="No se pudo iniciar el pago con tarjeta.";err.textContent=x.message}
    }

    $$(".pay-method",m).forEach(b=>{if(!b.disabled)b.onclick=()=>elegir(b.dataset.m)});
  });
}

/* ==================================================================
   MODO DEMO — adelanto con QR de prueba.
   La cita NO se guarda hasta que el paciente pulse "Confirmar pago
   realizado". Si cierra o cancela, no queda ninguna cita creada.
   Si PAGOS_DEMO=0, cae al flujo de proveedores reales de arriba.
   ================================================================== */
async function abrirPagoAdelanto(datos){
  let metodos;
  try{metodos=await api("/pagos/metodos")}
  catch(x){toast(x.message,1);return false}
  const demo=metodos.find(m=>m.id==="demo");

  if(!demo?.configurado){
    // Sin modo demo: flujo real (se crea la cita primero para bloquear el horario)
    try{
      const nueva=await api("/citas","POST",{especialista_id:datos.especialista_id,
        fecha:datos.fecha,hora:datos.hora,motivo:datos.motivo});
      return await abrirPago(nueva.id,datos.terapia_id);
    }catch(x){toast(x.message,1);return false}
  }

  let info;
  try{info=await api("/pagos/demo/iniciar","POST",datos)}
  catch(x){toast(x.message,1);return false}

  return new Promise(resolve=>{
    const pct=Math.round((info.adelanto||0.5)*100);
    const nombre=info.terapia||((S.pub?.terapias||[]).find(t=>t.id==datos.terapia_id)?.nombre)||"Sesión";
    const m=openModal(`<h3>Adelanto para reservar</h3>
      <p class="hint" style="color:#8a5d00">Modo demostración · QR de prueba, no es un pago real.</p>
      <div class="pay-box">
        <p>${esc(nombre)} · Total <b>${money(info.total)}</b></p>
        <img class="qr" src="${esc(info.qr)}" alt="QR de prueba">
        <p>Adelanto ${pct}%: <b style="font-size:1.3rem;color:var(--brand)">${money(info.monto)}</b></p>
        <p class="pay-ref">${esc(info.referencia)}</p>
      </div>
      <p class="err" id="de"></p>
      <button class="btn" id="dc" style="width:100%">Confirmar pago realizado</button>
      <button class="lk" id="dx" style="width:100%">Cancelar (no reservar)</button>`);

    const overlay=$("#modal"),anterior=overlay.onclick;
    let listo=false;
    const tecla=e=>{if(e.key==="Escape")fin(false)};
    const fin=ok=>{
      if(listo)return;listo=true;
      removeEventListener("keydown",tecla);
      overlay.onclick=anterior;
      closeModal();resolve(ok);
    };
    addEventListener("keydown",tecla);
    overlay.onclick=e=>{if(e.target===overlay)fin(false);else if(anterior)anterior(e)};
    $("#dx",m).onclick=()=>fin(false);
    $("#dc",m).onclick=async()=>{
      const b=$("#dc",m);b.disabled=true;b.textContent="Reservando…";
      try{
        await api("/pagos/demo/confirmar","POST",{...datos,referencia:info.referencia});
        fin(true);
      }catch(x){
        $("#de",m).textContent=x.message;
        b.disabled=false;b.textContent="Confirmar pago realizado";
      }
    };
  });
}
