"""Adaptadores de salida hacia sistemas externos (simulados en el prototipo).

| Puerto              | Prototipo                      | Producción (AWS / terceros)           |
|---------------------|--------------------------------|---------------------------------------|
| PublicadorEventos   | Bus en memoria con historial   | Amazon MSK (Kafka)                    |
| BuroCredito         | Puntaje determinista simulado  | API del buró de crédito               |
| ListasRestrictivas  | Lista local de documentos      | Servicio KYC/AML                      |
| Notificador         | Bandeja en memoria + log       | Amazon SNS / SES (SMS, correo, push)  |
"""
from __future__ import annotations

import logging
from datetime import datetime

log = logging.getLogger("erp.integraciones")


class BusEventosMemoria:
    """Simula Amazon MSK: guarda cada evento publicado con su tópico y fecha."""

    def __init__(self):
        self._eventos: list[dict] = []

    def publicar(self, topico: str, evento: dict) -> None:
        registro = {"offset": len(self._eventos), "topico": topico, "fecha": datetime.now().isoformat(timespec="seconds"),
                    **evento}
        self._eventos.append(registro)
        log.info("evento %s %s", topico, evento)

    def historial(self, topico: str | None = None) -> list[dict]:
        return [e for e in self._eventos if topico is None or e["topico"] == topico]


class BuroCreditoSimulado:
    """Devuelve un puntaje entre 300 y 900 calculado a partir del documento (siempre el mismo para un documento).

    Los documentos que terminan en ``0`` simulan un mal historial (puntaje < 500).
    """

    def consultar_puntaje(self, tipo_documento: str, numero_documento: str) -> int:
        digitos = [int(c) for c in numero_documento if c.isdigit()] or [0]
        if digitos[-1] == 0:
            return 420
        return 600 + (sum(digitos) * 37) % 290


class ListasRestrictivasSimuladas:
    """Lista local de documentos reportados (KYC/AML)."""

    REPORTADOS = {"99999999", "900999999"}

    def esta_reportado(self, numero_documento: str) -> bool:
        return numero_documento in self.REPORTADOS


class NotificadorMemoria:
    """Bandeja de notificaciones al cliente (en AWS se enviarían por SNS/SES)."""

    def __init__(self):
        self.enviadas: list[dict] = []

    def notificar(self, id_cliente: int, mensaje: str) -> None:
        self.enviadas.append({"id_cliente": id_cliente, "mensaje": mensaje,
                              "fecha": datetime.now().isoformat(timespec="seconds")})
