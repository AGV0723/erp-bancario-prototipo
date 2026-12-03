"""Capa 4 - Composición de la aplicación (inyección de dependencias) y datos semilla.

Aquí, y solo aquí, se decide qué adaptador concreto implementa cada puerto.
Cambiar SQLite por Aurora PostgreSQL o el bus en memoria por Amazon MSK es un
cambio en este archivo, no en las entidades ni en los casos de uso.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal

from ..adapters.outbound.integraciones import (BuroCreditoSimulado, BusEventosMemoria,
                                               ListasRestrictivasSimuladas, NotificadorMemoria)
from ..adapters.outbound.persistencia import BaseDatos, RepositorioSQLite
from ..application.core_banking import CoreBanking, Dependencias
from ..application.use_cases.clientes_captacion import Captacion, GestionClientes, Operaciones
from ..application.use_cases.colocacion_corporativo import (AnaliticaBI, Colocacion, GestionFinanciera, Gobierno,
                                                            Riesgos)
from ..domain.entities import Rol, Usuario

CIUDADES = ["Barranquilla", "Bogotá", "Medellín", "Cali", "Cartagena"]

# (id, nombre, permisos, nivel de atribución para aprobar créditos)
ROLES = [
    (1, "ASESOR_COMERCIAL", {"clientes.crear", "captacion.abrir", "captacion.consultar", "operaciones.depositar",
                             "colocacion.solicitar"}, 0),
    (2, "CAJERO_OPERADOR", {"operaciones.depositar", "operaciones.retirar", "operaciones.transferir",
                            "captacion.consultar", "colocacion.desembolsar", "colocacion.pagar"}, 0),
    (3, "ANALISTA_CREDITO", {"colocacion.evaluar", "colocacion.cartera", "captacion.consultar"}, 100_000_000),
    (4, "GERENTE_OFICINA", {"colocacion.evaluar", "colocacion.cartera", "captacion.consultar", "clientes.crear",
                            "captacion.abrir", "bi.ver"}, 1_000_000_000),
    (5, "DIRECTOR_FINANCIERO", {"contabilidad.ver", "bi.ver"}, 0),
    (6, "OFICIAL_RIESGOS", {"riesgos.ver", "colocacion.cartera", "bi.ver"}, 0),
    (7, "OFICIAL_SEGURIDAD", {"seguridad.ver", "auditoria.ver"}, 0),
    (8, "AUDITOR_INTERNO", {"auditoria.ver", "contabilidad.ver"}, 0),
    (9, "ADMINISTRADOR_TI", {"*"}, 0),
    (10, "CANAL_DIGITAL", {"captacion.consultar", "operaciones.transferir", "colocacion.solicitar",
                           "colocacion.pagar"}, 0),
]

USUARIOS = [
    (1, "asesor", "Ana Asesora", 1), (2, "cajero", "Carlos Cajero", 2), (3, "analista", "Andrea Analista", 3),
    (4, "gerente", "Gustavo Gerente", 4), (5, "dirfin", "Diana Directora Financiera", 5),
    (6, "riesgos", "Rafael Riesgos", 6), (7, "seguridad", "Sofía Seguridad", 7), (8, "auditor", "Arturo Auditor", 8),
    (9, "admin", "Administrador TI", 9), (10, "app_movil", "Canal App Móvil / Portal", 10),
]


@dataclass
class Aplicacion:
    """Agrupa los casos de uso listos para que los usen los adaptadores de entrada."""
    deps: Dependencias
    core: CoreBanking
    clientes: GestionClientes
    captacion: Captacion
    operaciones: Operaciones
    colocacion: Colocacion
    financiera: GestionFinanciera
    riesgos: Riesgos
    bi: AnaliticaBI
    gobierno: Gobierno


def construir(ruta_bd: str | None = None, datos_demo: bool = True) -> Aplicacion:
    """Crea los adaptadores, los inyecta en los casos de uso y carga roles, usuarios y datos demo."""
    bd = BaseDatos(ruta_bd or os.getenv("ERP_DB", "erp_bancario.db"))
    repo = lambda tabla, llave: RepositorioSQLite(bd, tabla, llave)  # noqa: E731
    deps = Dependencias(
        clientes=repo("cliente", "id_cliente"), personas=repo("cliente_persona", "id_cliente"),
        empresas=repo("cliente_empresa", "id_cliente"), ahorros=repo("cuenta_ahorro", "id_cuenta"),
        corrientes=repo("cuenta_corriente", "id_cuenta"), cdts=repo("cdt", "id_cdt"),
        creditos=repo("credito", "id_credito"), planes=repo("plan_amortizacion", "id_plan"),
        transacciones=repo("transaccion", "id_transaccion"), asientos=repo("asiento_contable", "id_asiento"),
        usuarios=repo("usuario", "id_usuario"), roles=repo("rol", "id_rol"),
        auditoria=repo("registro_auditoria", "id_registro"), eventos=BusEventosMemoria(),
        buro=BuroCreditoSimulado(), listas=ListasRestrictivasSimuladas(), notificador=NotificadorMemoria())
    core = CoreBanking(deps)
    app = Aplicacion(deps, core, GestionClientes(core), Captacion(core), Operaciones(core), Colocacion(core),
                     GestionFinanciera(core), Riesgos(core), AnaliticaBI(core), Gobierno(core))
    if not deps.roles.listar():
        _sembrar_seguridad(deps)
        if datos_demo:
            _sembrar_demo(app)
    return app


def _sembrar_seguridad(deps: Dependencias) -> None:
    for id_rol, nombre, permisos, atribucion in ROLES:
        deps.roles.guardar(Rol(id_rol=id_rol, nombre_rol=nombre, permisos=permisos,
                               nivel_atribucion=Decimal(atribucion)))
    for i, (id_u, username, nombre, id_rol) in enumerate(USUARIOS):
        deps.usuarios.guardar(Usuario(id_usuario=id_u, username=username, nombre_completo=nombre, id_rol=id_rol,
                                      ciudad=CIUDADES[i % 5], oficina=f"Oficina {CIUDADES[i % 5]}",
                                      email=f"{username}@banco.demo"))


def _sembrar_demo(app: Aplicacion) -> None:
    """Datos de demostración creados con los mismos casos de uso (quedan contabilizados y auditados)."""
    laura = app.clientes.registrar_cliente("asesor", {
        "tipo_cliente": "PERSONA", "numero_documento": "1001234567", "ciudad": "Barranquilla", "nombres": "Laura",
        "apellidos": "Martínez", "email": "laura@correo.demo", "ingresos": 6_500_000})
    empresa = app.clientes.registrar_cliente("asesor", {
        "tipo_cliente": "EMPRESA", "numero_documento": "900123456", "ciudad": "Bogotá",
        "razon_social": "Comercializadora del Caribe SAS", "representante_legal": "Pedro Gómez",
        "sector_economico": "Comercio", "ingresos": 2_400_000_000})
    ahorro = app.captacion.abrir_cuenta_ahorro("asesor", laura.id_cliente, 5_000_000)
    corriente = app.captacion.abrir_cuenta_corriente("asesor", empresa.id_cliente, 20_000_000)
    app.operaciones.depositar("cajero", "CORRIENTE", corriente.id_cuenta, 80_000_000)
    app.captacion.constituir_cdt("asesor", laura.id_cliente, ahorro.id_cuenta, 2_000_000, 10.5, 180)
    credito = app.colocacion.solicitar("app_movil", laura.id_cliente, "LIBRE_INVERSION", 15_000_000, 36)
    app.colocacion.evaluar("analista", credito.id_credito)
    app.colocacion.desembolsar("cajero", credito.id_credito, ahorro.id_cuenta)
    app.colocacion.pagar_cuota("app_movil", credito.id_credito, ahorro.id_cuenta)
