"""
Módulo de integración real de pagos para MOOVA Clinic.

Clientes para:
  - Yape Empresas (BCP)        -> YapeClient
  - Plin Empresas (multi-banco) -> PlinClient
  - Tarjeta (Niubiz / VisaNet)  -> NiubizClient

IMPORTANTE:
  Este módulo NUNCA simula un pago exitoso. Si faltan credenciales se lanza
  PaymentNotConfigured y la UI muestra un error claro. Solo cuando el
  proveedor confirma el pago (API o webhook) se marca el pago como 'pagado'.

Revisa PAYMENTS.md y .env.example para saber qué credenciales contratar.
"""
import os
import requests

API_TIMEOUT = 20


class PaymentNotConfigured(Exception):
    """Se lanza cuando faltan credenciales/contratos del proveedor."""


class PaymentProviderError(Exception):
    """El proveedor devolvió un error o una respuesta inesperada."""


# ===================================================================
# NIUBIZ (VisaNet Perú) — pagos con tarjeta débito/crédito
# ===================================================================
class NiubizClient:
    """
    Flujo PCI-DSS (los datos de tarjeta NUNCA tocan tu servidor):
      1. get_session_key()  -> sessionKey + merchantId para el SDK del navegador
      2. El navegador (SDK de Niubiz) cifra la tarjeta y genera un cardToken
      3. cobrar()           -> autoriza el cobro con el cardToken
    """

    SANDBOX_URL = os.getenv("NIUBIZ_SANDBOX_URL", "https://apisandbox.vnforappstest.com")
    LIVE_URL = os.getenv("NIUBIZ_LIVE_URL", "https://api.viacel.com")

    def __init__(self):
        self.mode = (os.getenv("NIUBIZ_MODE") or "sandbox").lower()
        self.user = os.getenv("NIUBIZ_USER") or ""
        self.password = os.getenv("NIUBIZ_PASSWORD") or ""
        self.merchant_id = os.getenv("NIUBIZ_MERCHANT_ID") or ""
        self.base_url = self.LIVE_URL if self.mode == "live" else self.SANDBOX_URL
        self.sdk_url = os.getenv("NIUBIZ_SDK_URL") or (
            f"{self.base_url}/js/niubiz-sdk.js" if self.mode == "live"
            else "https://apisandbox.vnforappstest.com/js/niubiz-sdk.js"
        )

    def is_configured(self):
        return bool(self.user and self.password and self.merchant_id)

    def _require_config(self):
        if not self.is_configured():
            raise PaymentNotConfigured(
                "Tarjeta: falta configurar NIUBIZ_USER, NIUBIZ_PASSWORD y "
                "NIUBIZ_MERCHANT_ID (contrato de comercio con Niubiz)."
            )

    def get_token(self):
        """Obtiene el token de seguridad (válido ~15 min)."""
        self._require_config()
        url = f"{self.base_url}/api.security/v1/security"
        try:
            resp = requests.post(
                url,
                auth=(self.user, self.password),
                headers={"Content-Type": "application/json"},
                data="{}",
                timeout=API_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError(f"Niubiz: no se pudo conectar ({exc}).") from exc
        if resp.status_code not in (200, 201):
            raise PaymentProviderError(
                f"Niubiz: autenticación fallida (HTTP {resp.status_code})."
            )
        return resp.json().get("security")

    def get_session_key(self):
        """Devuelve sessionKey + merchantId para el SDK del navegador."""
        token = self.get_token()
        url = f"{self.base_url}/api.core/v1/security/cards/session"
        try:
            resp = requests.post(
                url,
                headers={"Authorization": token, "Content-Type": "application/json"},
                data="{}",
                timeout=API_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError(f"Niubiz: no se pudo conectar ({exc}).") from exc
        if resp.status_code not in (200, 201):
            raise PaymentProviderError(
                f"Niubiz: no se obtuvo la sesión de pago (HTTP {resp.status_code})."
            )
        data = resp.json()
        return {"sessionKey": data.get("sessionKey"), "merchantId": self.merchant_id}

    def cobrar(self, card_token, cvv, purchase_number, monto):
        """
        Autoriza el cobro. 'monto' debe estar en SOLES (ej. 60.00).
        card_token lo genera el SDK de Niubiz en el navegador.
        """
        self._require_config()
        token = self.get_token()
        url = f"{self.base_url}/api.authorization/v3/authorization"
        body = {
            "channel": "web",
            "captureType": "auth",
            "countable": True,
            "order": {
                "tokenId": card_token,
                "purchaseNumber": str(purchase_number),
                "amount": int(round(monto * 100)),
                "currency": "PEN",
            },
            "card": {
                "token": card_token,
                "expiration": "9999",
                "security": cvv,
                "name": "",
            },
        }
        try:
            resp = requests.post(
                url,
                headers={"Authorization": token, "Content-Type": "application/json"},
                json=body,
                timeout=API_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError(f"Niubiz: no se pudo conectar ({exc}).") from exc
        if resp.status_code not in (200, 201):
            raise PaymentProviderError(
                f"Niubiz: autorización fallida (HTTP {resp.status_code})."
            )
        data = resp.json() or {}
        action = (data.get("dataMap") or {}).get("ACTION_CODE", "")
        tx_id = (data.get("dataMap") or {}).get("TRANSACTION_ID", "")
        if action != "000":
            raise PaymentProviderError(
                f"Niubiz: transacción rechazada (código {action})."
            )
        return {"transaccion_id": tx_id, "monto": monto}


# ===================================================================
# YAPE EMPRESAS (BCP)
# ===================================================================
class YapeClient:
    """Cobros con QR dinámico. Requiere contrato 'Yape Empresas' con BCP."""

    def __init__(self):
        self.base_url = (os.getenv("YAPE_API_URL") or "").rstrip("/")
        self.client_id = os.getenv("YAPE_CLIENT_ID") or ""
        self.client_secret = os.getenv("YAPE_CLIENT_SECRET") or ""
        self.merchant_id = os.getenv("YAPE_MERCHANT_ID") or ""

    def is_configured(self):
        return bool(self.base_url and self.client_id and self.client_secret and self.merchant_id)

    def _require_config(self):
        if not self.is_configured():
            raise PaymentNotConfigured(
                "Yape: falta configurar YAPE_API_URL, YAPE_CLIENT_ID, "
                "YAPE_CLIENT_SECRET y YAPE_MERCHANT_ID (contrato Yape Empresas con BCP)."
            )

    def _token(self):
        self._require_config()
        url = f"{self.base_url}/oauth/token"
        try:
            resp = requests.post(
                url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
                timeout=API_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError(f"Yape: no se pudo conectar ({exc}).") from exc
        if resp.status_code not in (200, 201):
            raise PaymentProviderError(f"Yape: autenticación fallida (HTTP {resp.status_code}).")
        return resp.json().get("access_token")

    def crear_cobro(self, monto, concepto, referencia):
        """Crea el cobro y devuelve el QR en base64 para mostrar en el modal."""
        token = self._token()
        url = f"{self.base_url}/api/v1/cobros"
        body = {
            "monto": round(float(monto), 2),
            "moneda": "PEN",
            "concepto": concepto,
            "referencia": referencia,
            "negocio": self.merchant_id,
        }
        try:
            resp = requests.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=body,
                timeout=API_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError(f"Yape: no se pudo conectar ({exc}).") from exc
        if resp.status_code not in (200, 201):
            raise PaymentProviderError(
                f"Yape: no se pudo crear el cobro (HTTP {resp.status_code})."
            )
        data = resp.json() or {}
        cobro_id = data.get("id") or data.get("cobro_id")
        qr_b64 = data.get("qr") or data.get("qr_base64")
        if not cobro_id or not qr_b64:
            raise PaymentProviderError("Yape: la respuesta no incluyó el QR ni el id del cobro.")
        return {"cobro_id": str(cobro_id), "qr_base64": qr_b64}

    def consultar_pago(self, cobro_id):
        """Consulta el estado real del pago. Solo 'pagado' se acepta."""
        token = self._token()
        url = f"{self.base_url}/api/v1/cobros/{cobro_id}"
        try:
            resp = requests.get(
                url,
                headers={"Authorization": f"Bearer {token}"},
                timeout=API_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError(f"Yape: no se pudo conectar ({exc}).") from exc
        if resp.status_code not in (200, 201):
            raise PaymentProviderError(
                f"Yape: no se pudo consultar el pago (HTTP {resp.status_code})."
            )
        data = resp.json() or {}
        estado = (data.get("estado") or data.get("status") or "").lower()
        return {"pagado": estado in ("pagado", "paid", "confirmed")}


# ===================================================================
# PLIN EMPRESAS (multi-banco)
# ===================================================================
class PlinClient:
    """Cobros QR de Plin Empresas con un banco participante."""

    def __init__(self):
        self.base_url = (os.getenv("PLIN_API_URL") or "").rstrip("/")
        self.client_id = os.getenv("PLIN_CLIENT_ID") or ""
        self.client_secret = os.getenv("PLIN_CLIENT_SECRET") or ""
        self.merchant_id = os.getenv("PLIN_MERCHANT_ID") or ""

    def is_configured(self):
        return bool(self.base_url and self.client_id and self.client_secret and self.merchant_id)

    def _require_config(self):
        if not self.is_configured():
            raise PaymentNotConfigured(
                "Plin: falta configurar PLIN_API_URL, PLIN_CLIENT_ID, "
                "PLIN_CLIENT_SECRET y PLIN_MERCHANT_ID (acuerdo Plin Empresas con un banco)."
            )

    def _token(self):
        self._require_config()
        url = f"{self.base_url}/oauth/token"
        try:
            resp = requests.post(
                url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
                timeout=API_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError(f"Plin: no se pudo conectar ({exc}).") from exc
        if resp.status_code not in (200, 201):
            raise PaymentProviderError(f"Plin: autenticación fallida (HTTP {resp.status_code}).")
        return resp.json().get("access_token")

    def crear_cobro(self, monto, concepto, referencia):
        """Crea el cobro y devuelve el QR en base64 para mostrar en el modal."""
        token = self._token()
        url = f"{self.base_url}/api/v1/cobros"
        body = {
            "monto": round(float(monto), 2),
            "moneda": "PEN",
            "concepto": concepto,
            "referencia": referencia,
            "negocio": self.merchant_id,
        }
        try:
            resp = requests.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=body,
                timeout=API_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError(f"Plin: no se pudo conectar ({exc}).") from exc
        if resp.status_code not in (200, 201):
            raise PaymentProviderError(
                f"Plin: no se pudo crear el cobro (HTTP {resp.status_code})."
            )
        data = resp.json() or {}
        cobro_id = data.get("id") or data.get("cobro_id")
        qr_b64 = data.get("qr") or data.get("qr_base64")
        if not cobro_id or not qr_b64:
            raise PaymentProviderError("Plin: la respuesta no incluyó el QR ni el id del cobro.")
        return {"cobro_id": str(cobro_id), "qr_base64": qr_b64}

    def consultar_pago(self, cobro_id):
        """Consulta el estado real del pago. Solo 'pagado' se acepta."""
        token = self._token()
        url = f"{self.base_url}/api/v1/cobros/{cobro_id}"
        try:
            resp = requests.get(
                url,
                headers={"Authorization": f"Bearer {token}"},
                timeout=API_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError(f"Plin: no se pudo conectar ({exc}).") from exc
        if resp.status_code not in (200, 201):
            raise PaymentProviderError(
                f"Plin: no se pudo consultar el pago (HTTP {resp.status_code})."
            )
        data = resp.json() or {}
        estado = (data.get("estado") or data.get("status") or "").lower()
        return {"pagado": estado in ("pagado", "paid", "confirmed")}


def qr_url(data_b64):
    """Convierte un base64 de imagen (con o sin 'data:...;base64,') a data URI."""
    if not data_b64:
        return ""
    if data_b64.startswith("data:"):
        return data_b64
    return f"data:image/png;base64,{data_b64}"


# ===================================================================
# MODO DEMO (solo demostración) — QR de prueba y adelanto
# ===================================================================
def demo_activo():
    """El modo demo está APAGADO por defecto; se enciende con PAGOS_DEMO=1."""
    return (os.getenv("PAGOS_DEMO") or "").strip().lower() in ("1", "true", "si", "yes")


def adelanto_factor():
    """Fracción del total a pagar por adelantado (0.5 = 50%, 0.3333 ≈ 1/3)."""
    try:
        f = float(os.getenv("PAGO_ADELANTO") or "0.5")
    except ValueError:
        return 0.5
    return f if 0 < f <= 1 else 0.5


def demo_qr(referencia):
    """Genera un QR *de prueba* (SVG) a partir de la referencia. No es un QR cobrable."""
    import hashlib
    import urllib.parse

    n = 25
    h = hashlib.sha256(referencia.encode("utf-8")).digest()
    usados = set()

    def finder(ox, oy):
        puntas = set()
        for y in range(-1, 8):
            for x in range(-1, 8):
                xx, yy = ox + x, oy + y
                if not (0 <= xx < n and 0 <= yy < n):
                    continue
                dentro = 0 <= x <= 6 and 0 <= y <= 6
                if dentro:
                    on = (x in (0, 6) or y in (0, 6) or (2 <= x <= 4 and 2 <= y <= 4))
                else:
                    on = False          # separador blanco alrededor del finder
                if on:
                    puntas.add((xx, yy))
                usados.add((xx, yy))
        return puntas

    celdas = set()
    for ox, oy in ((0, 0), (n - 7, 0), (0, n - 7)):
        celdas |= finder(ox, oy)

    for y in range(n):
        for x in range(n):
            if (x, y) in usados:
                continue
            if h[(y * n + x) % len(h)] & (1 << (x % 8)):
                celdas.add((x, y))

    rects = "".join(f'<rect x="{x}" y="{y}" width="1" height="1"/>' for x, y in sorted(celdas))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" '
           f'shape-rendering="crispEdges"><rect width="{n}" height="{n}" fill="#fff"/>'
           f'<g fill="#0f2942">{rects}</g></svg>')
    return "data:image/svg+xml;charset=utf-8," + urllib.parse.quote(svg)
