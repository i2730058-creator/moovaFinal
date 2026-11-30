"""Envío de SMS por TextBee.

Se usa para recordatorios de citas y avisos al terapeuta. Nunca se registra
ni se devuelve la API key. Si faltan credenciales, el llamador recibe
SmsNotConfigured y decide si lo registra o lo ignora.
"""
import os
import re

import requests

API_TIMEOUT = 15
DEFAULT_API_URL = "https://api.textbee.dev/api/v1/gateway/devices/{device_id}/send-sms"


class SmsNotConfigured(Exception):
    """Faltan TEXTBEE_API_KEY o TEXTBEE_DEVICE_ID."""


class SmsProviderError(Exception):
    """TextBee respondió con error o con un cuerpo inesperado."""


def configurado():
    return bool(os.getenv("TEXTBEE_API_KEY", "").strip() and os.getenv("TEXTBEE_DEVICE_ID", "").strip())


def dry_run():
    return os.getenv("SMS_DRY_RUN", "0") == "1"


def normalizar_telefono(telefono):
    """Devuelve un número peruano en formato +51XXXXXXXXX o None si no sirve."""
    if not telefono:
        return None
    digitos = re.sub(r"\D", "", str(telefono))
    if len(digitos) == 9 and digitos.startswith("9"):
        return "+51" + digitos
    if len(digitos) == 11 and digitos.startswith("51"):
        return "+" + digitos
    if len(digitos) == 12 and digitos.startswith("519"):
        return "+" + digitos
    return None


class TextBeeClient:
    def __init__(self):
        self.api_key = os.getenv("TEXTBEE_API_KEY", "").strip()
        self.device_id = os.getenv("TEXTBEE_DEVICE_ID", "").strip()
        self.api_url = os.getenv("TEXTBEE_API_URL", DEFAULT_API_URL).strip() or DEFAULT_API_URL

    def is_configured(self):
        return bool(self.api_key and self.device_id)

    def enviar(self, telefono, mensaje):
        numero = normalizar_telefono(telefono)
        if not numero:
            raise SmsProviderError("Teléfono no válido para SMS")
        if dry_run():
            return {"ok": True, "proveedor_id": "dry-run", "telefono": numero}
        if not self.is_configured():
            raise SmsNotConfigured("TextBee no está configurado (TEXTBEE_API_KEY / TEXTBEE_DEVICE_ID)")
        url = self.api_url.format(device_id=self.device_id)
        try:
            r = requests.post(
                url,
                json={"recipients": [numero], "message": mensaje},
                headers={"x-api-key": self.api_key, "Content-Type": "application/json"},
                timeout=API_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise SmsProviderError("No se pudo contactar al proveedor SMS") from exc
        if r.status_code >= 400:
            raise SmsProviderError("El proveedor SMS respondió con estado %s" % r.status_code)
        try:
            data = r.json()
        except ValueError:
            data = {}
        proveedor_id = None
        if isinstance(data, dict):
            proveedor_id = data.get("id") or data.get("messageId") or data.get("message_id")
            if isinstance(proveedor_id, dict):
                proveedor_id = proveedor_id.get("id")
        return {"ok": True, "proveedor_id": str(proveedor_id) if proveedor_id else None, "telefono": numero}


def enviar(telefono, mensaje):
    return TextBeeClient().enviar(telefono, mensaje)
