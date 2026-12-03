"""Puertos (interfaces) que necesitan los casos de uso.

Los casos de uso solo conocen estas abstracciones. Las implementaciones
concretas (SQLite/PostgreSQL, Kafka, buró de crédito, notificaciones) viven en
la capa de adaptadores, así que se pueden cambiar sin tocar el núcleo.
"""
from __future__ import annotations

from typing import Any, Generic, Protocol, TypeVar

T = TypeVar("T")


class Repositorio(Protocol, Generic[T]):
    """Puerto de persistencia genérico (adaptador de salida: base de datos)."""

    def siguiente_id(self) -> int: ...
    def guardar(self, entidad: T) -> T: ...
    def obtener(self, id_: int) -> T: ...
    def listar(self, **filtros: Any) -> list[T]: ...


class PublicadorEventos(Protocol):
    """Puerto de event streaming (en AWS: Amazon MSK / Kafka)."""

    def publicar(self, topico: str, evento: dict) -> None: ...
    def historial(self, topico: str | None = None) -> list[dict]: ...


class BuroCredito(Protocol):
    """Puerto hacia el buró de crédito externo (consulta de historial)."""

    def consultar_puntaje(self, tipo_documento: str, numero_documento: str) -> int: ...


class ListasRestrictivas(Protocol):
    """Puerto de validación KYC/AML contra listas restrictivas."""

    def esta_reportado(self, numero_documento: str) -> bool: ...


class Notificador(Protocol):
    """Puerto de notificaciones al cliente (SMS, correo, push)."""

    def notificar(self, id_cliente: int, mensaje: str) -> None: ...


class RelojContable(Protocol):
    """Puerto para obtener la fecha contable (permite pruebas deterministas)."""

    def hoy(self): ...
