"""Pruebas del prototipo: reglas del dominio, casos de uso y API REST."""
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from erp.adapters.inbound.api import crear_api
from erp.domain.entities import (AsientoContable, Credito, CuentaAhorro, CuentaCorriente, PlanAmortizacion,
                                 TipoCredito, validar_partida_doble)
from erp.domain.errors import PermisoDenegadoError, ReglaNegocioError
from erp.infrastructure.container import construir


@pytest.fixture()
def app():
    return construir(":memory:", datos_demo=True)


@pytest.fixture()
def cliente_http(app):
    return TestClient(crear_api(app))


# ------------------------------------------------------------------ capa de entidades
def test_cuenta_ahorro_no_permite_sobregiro():
    c = CuentaAhorro(id_cuenta=1, numero_cuenta="AH-1", id_cliente=1)
    c.depositar(Decimal("100"))
    with pytest.raises(ReglaNegocioError):
        c.retirar(Decimal("100.01"))


def test_cuenta_corriente_usa_cupo_de_sobregiro():
    c = CuentaCorriente(id_cuenta=1, numero_cuenta="CC-1", id_cliente=1, cupo_sobregiro=Decimal("500"))
    c.retirar(Decimal("300"))
    assert c.saldo == Decimal("-300.00")


def test_plan_frances_amortiza_todo_el_capital():
    cr = Credito(1, "CR-1", 1, TipoCredito.VEHICULAR, Decimal("12000000"), 24)
    cr.aprobar(Decimal("12000000"), Decimal("16"), 3, "B")
    plan = PlanAmortizacion.generar(1, cr, date(2026, 12, 2))
    assert len(plan.cuotas) == 24
    assert sum(c.capital for c in plan.cuotas) == Decimal("12000000.00")
    assert plan.cuotas[-1].saldo_pendiente == Decimal("0.00")


def test_partida_doble_descuadrada_falla():
    with pytest.raises(ReglaNegocioError):
        validar_partida_doble([AsientoContable(1, 1, "1105", "DEBITO", Decimal("10"), "x"),
                               AsientoContable(2, 1, "2120", "CREDITO", Decimal("9"), "x")])


# ------------------------------------------------------------------ casos de uso
def test_flujo_completo_queda_registrado_contabilizado_y_auditado(app):
    cli = app.clientes.registrar_cliente("asesor", {"tipo_cliente": "PERSONA", "numero_documento": "1122334455",
                                                    "ciudad": "Cali", "nombres": "Mario", "apellidos": "Ruiz",
                                                    "ingresos": 3_000_000})
    cta = app.captacion.abrir_cuenta_ahorro("asesor", cli.id_cliente, 1_000_000)
    cr = app.colocacion.solicitar("app_movil", cli.id_cliente, "EDUCATIVO", 6_000_000, 12)
    assert app.colocacion.evaluar("analista", cr.id_credito)["decision"] == "APROBADO"
    res = app.colocacion.desembolsar("cajero", cr.id_credito, cta.id_cuenta)
    assert len(res["plan"].cuotas) == 12
    pago = app.colocacion.pagar_cuota("app_movil", cr.id_credito, cta.id_cuenta)
    assert pago["cuota"].estado == "PAGADA"
    assert app.financiera.balance_prueba("dirfin")["cuadrado"] is True
    acciones = {r.accion for r in app.gobierno.auditoria("auditor", 500)}
    assert {"VINCULAR_CLIENTE", "EVALUAR_CREDITO", "DESEMBOLSO", "PAGO_CUOTA"} <= acciones


def test_cliente_en_lista_restrictiva_se_rechaza(app):
    with pytest.raises(ReglaNegocioError):
        app.clientes.registrar_cliente("asesor", {"tipo_cliente": "PERSONA", "numero_documento": "99999999",
                                                  "ciudad": "Cali", "nombres": "X", "apellidos": "Y"})


def test_rbac_cajero_no_puede_vincular_clientes(app):
    with pytest.raises(PermisoDenegadoError):
        app.clientes.registrar_cliente("cajero", {"tipo_cliente": "PERSONA", "numero_documento": "123",
                                                  "ciudad": "Cali", "nombres": "X", "apellidos": "Y"})


def test_monto_fuera_de_atribucion_requiere_gerente(app):
    cr = app.colocacion.solicitar("app_movil", 1, "HIPOTECARIO", 250_000_000, 180)
    with pytest.raises(PermisoDenegadoError):
        app.colocacion.evaluar("analista", cr.id_credito)
    assert app.colocacion.evaluar("gerente", cr.id_credito)["decision"] == "APROBADO"


def test_buro_con_mal_historial_rechaza(app):
    cli = app.clientes.registrar_cliente("asesor", {"tipo_cliente": "PERSONA", "numero_documento": "1234567890",
                                                    "ciudad": "Medellín", "nombres": "Eva", "apellidos": "Paz"})
    cr = app.colocacion.solicitar("app_movil", cli.id_cliente, "LIBRE_INVERSION", 5_000_000, 24)
    assert app.colocacion.evaluar("analista", cr.id_credito)["decision"] == "RECHAZADO"


def test_transaccion_de_alto_valor_genera_alerta(app):
    alertas = app.riesgos.exposicion("riesgos")["alertas"]
    assert any(a["motivo"] == "Transacción de alto valor" for a in alertas)


# ------------------------------------------------------------------ API REST
def test_api_transferencia_y_errores(cliente_http):
    h = {"X-Usuario": "app_movil"}
    ok = cliente_http.post("/operaciones/transferencia", headers=h, json={
        "tipo_origen": "AHORRO", "id_origen": 1, "tipo_destino": "CORRIENTE", "id_destino": 1, "monto": 10000})
    assert ok.status_code == 200
    sin_fondos = cliente_http.post("/operaciones/retiro", headers={"X-Usuario": "cajero"}, json={
        "tipo_cuenta": "AHORRO", "id_cuenta": 1, "monto": 10 ** 12})
    assert sin_fondos.status_code == 422
    assert cliente_http.get("/auditoria", headers={"X-Usuario": "asesor"}).status_code == 403
    assert cliente_http.get("/clientes/999/posicion", headers={"X-Usuario": "cajero"}).status_code == 404
    assert cliente_http.get("/salud").json()["estado"] == "OK"
    assert cliente_http.get("/").status_code == 200
