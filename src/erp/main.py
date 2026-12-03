"""Punto de entrada del servicio.

Ejecutar con:  ``uvicorn erp.main:api --app-dir src --reload``
"""
from .adapters.inbound.api import crear_api
from .infrastructure.container import construir

aplicacion = construir()
api = crear_api(aplicacion)
