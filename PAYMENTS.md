# Pagos — MOOVA Clinic

Hay dos modos: **demo** (para probar reservas) y **real** (Yape/Plin/Niubiz).

## Modo DEMO — adelanto con QR de prueba

Se enciende con `PAGOS_DEMO=1` (apagado por defecto, ideal dejarlo apagado en producción).

1. El paciente elige terapia, especialista, fecha y hora y pulsa **Continuar al pago**.
2. Aparece un modal con el **adelanto** (`PAGO_ADELANTO=0.5` = 50%, `0.3333` ≈ 1/3), un
   **QR de prueba** y una referencia.
3. **La cita NO existe todavía.** Solo se crea —junto con su pago `metodo='demo'`— cuando
   el paciente pulsa **Confirmar pago realizado**.
4. Si cierra el modal, pulsa Escape o **Cancelar (no reservar)**, no se guarda nada: la
   cita no se reserva y el horario sigue libre.

El pago demo queda marcado como `metodo='demo'` y `estado='pagado'` con un `transaccion_id`
prefijado `DEMO-`. Es solo para demostración: **no representa dinero real**. Al apagar
`PAGOS_DEMO`, este botón desaparece.

## Modo REAL

El flujo de pago se muestra **cuando el paciente reserva una cita**. La cita se crea primero
para bloquear el horario; si el pago no se puede iniciar, la cita se cancela automáticamente.

> **Nunca se simula un pago exitoso con proveedores reales.** Si falta configuración, la
> interfaz muestra el error del proveedor y la cita queda cancelada. Solo se marca `pagado`
> cuando Yape/Plin/Niubiz confirma la operación por API o webhook.

## 1. Precio de cada terapia

El precio está en la tabla `terapias`, columna `precio` (soles). Edítalo desde
**Panel admin → Terapias → Editar**, o en phpMyAdmin:

```sql
UPDATE terapias SET precio = 60.00 WHERE nombre = 'Fisioterapia';
UPDATE terapias SET precio = 70.00 WHERE nombre = 'Rehabilitación';
UPDATE terapias SET precio = 55.00 WHERE nombre = 'Masoterapia';
```

Si la columna no existe, la app la crea sola al arrancar con valor `60.00`.

## 2. Variables de entorno

Copia `.env.example` y llena solo los proveedores que hayas contratado.

### Yape Empresas (BCP)
```env
YAPE_API_URL=https://url-que-entrega-bcp
YAPE_CLIENT_ID=...
YAPE_CLIENT_SECRET=...
YAPE_MERCHANT_ID=...
```

### Plin Empresas
```env
PLIN_API_URL=https://url-que-entrega-tu-banco
PLIN_CLIENT_ID=...
PLIN_CLIENT_SECRET=...
PLIN_MERCHANT_ID=...
```

### Tarjeta (Niubiz / VisaNet)
```env
NIUBIZ_MODE=sandbox
NIUBIZ_USER=...
NIUBIZ_PASSWORD=...
NIUBIZ_MERCHANT_ID=...
NIUBIZ_SDK_URL=https://apisandbox.vnforappstest.com/js/niubiz-sdk.js
```
En producción cambia `NIUBIZ_MODE=live`.

### Webhooks (opcional pero recomendado)
```env
PAYMENTS_WEBHOOK_SECRET=cambia-este-secreto
```
Configura en el proveedor la URL `https://tu-dominio/api/pagos/webhook/yape` (o `plin`).
El backend valida la firma HMAC-SHA256 del cuerpo en la cabecera `X-MOOVA-SIGNATURE`.

## 3. Cómo se ve el flujo

1. El paciente elige terapia, especialista, fecha y hora.
2. Se crea la cita en estado `pendiente` (el horario queda bloqueado).
3. Aparece el modal **Pagar cita** con Yape, Plin y Tarjeta.
4. Yape/Plin muestran el QR real del proveedor. El paciente paga y toca **Verificar pago**.
5. El backend consulta al proveedor. Si responde `pagado`, marca el pago como pagado y
   la cita pasa a `confirmada`. Si no, sigue pendiente.
6. Tarjeta usa el SDK de Niubiz en el navegador; el número de tarjeta nunca llega a este servidor.

## 4. Estados en la base de datos

Tabla `pagos`:

| Campo | Significado |
|---|---|
| `estado` | `pendiente` o `pagado` |
| `metodo` | `yape`, `plin` o `tarjeta` |
| `referencia` | código único de la operación |
| `cobro_id` | id devuelto por el proveedor |
| `transaccion_id` | id de la transacción aprobada |
| `pagado_en` | fecha de confirmación real |
