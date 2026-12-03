"""Casos de uso de Colocación, Gestión financiera, Riesgos, BI y Gobierno.

- UC-006 Solicitar crédito
- UC-007 Evaluar y aprobar crédito (buró + nivel de atribución del rol)
- UC-008 Desembolsar crédito (genera el plan de amortización)
- UC-009 Administrar cuotas y amortizaciones (pago de cuota)
- UC-011 Gestionar cartera y cobranza
- UC-012 Gestionar contabilidad bancaria (libro diario y balance de prueba)
- UC-013 Administrar riesgos financieros (cartera por calificación y alertas)
- UC-018 Gestionar Data Lake y BI (indicadores del tablero)
- UC-019 Gestionar auditoría y trazabilidad
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from ...domain.entities import (Credito, EstadoCredito, PlanAmortizacion, TipoCredito, TipoTransaccion, dinero)
from ...domain.errors import PermisoDenegadoError, ReglaNegocioError
from ..core_banking import CoreBanking

# Tasa efectiva anual de referencia por producto (valores de ejemplo para el prototipo).
TASA_BASE = {TipoCredito.HIPOTECARIO: Decimal("12.5"), TipoCredito.VEHICULAR: Decimal("16.0"),
             TipoCredito.EDUCATIVO: Decimal("13.0"), TipoCredito.LIBRE_INVERSION: Decimal("22.0")}


def calificar(puntaje: int) -> str:
    """Convierte el puntaje del buró en una calificación de riesgo A-E."""
    for minimo, letra in ((800, "A"), (700, "B"), (600, "C"), (500, "D")):
        if puntaje >= minimo:
            return letra
    return "E"


class Colocacion:
    """Dominio 2 - Colocación: ciclo de vida del crédito."""

    def __init__(self, core: CoreBanking):
        self.core, self.d = core, core.d

    def solicitar(self, username: str, id_cliente: int, tipo_credito: str, monto, plazo_meses: int) -> Credito:
        """UC-006. Radica la solicitud de crédito del cliente."""
        usuario = self.core.autorizar(username, "colocacion.solicitar")
        cliente = self.core.obtener(self.d.clientes, id_cliente, "Cliente")
        cliente.verificar_habilitado()
        if not 6 <= int(plazo_meses) <= 360:
            raise ReglaNegocioError("El plazo debe estar entre 6 y 360 meses.")
        cid = self.d.creditos.siguiente_id()
        credito = Credito(id_credito=cid, numero_credito=f"CR-{cid:08d}", id_cliente=id_cliente,
                          tipo_credito=TipoCredito(tipo_credito), monto_solicitado=dinero(monto),
                          plazo_meses=int(plazo_meses))
        self.d.creditos.guardar(credito)
        self.core.auditar(usuario, "SOLICITAR_CREDITO", "Credito", cid, "OK", despues=credito)
        self.d.eventos.publicar("colocacion", {"tipo": "CREDITO_SOLICITADO", "id_credito": cid})
        return credito

    def evaluar(self, username: str, id_credito: int) -> dict:
        """UC-007. Consulta el buró, califica el riesgo y decide dentro de la atribución del rol.

        - Puntaje < 500 (calificación E): se rechaza.
        - Si el monto supera el nivel de atribución del rol, se exige un rol superior.
        - En otro caso se aprueba con la tasa base del producto más un margen por riesgo.
        """
        usuario = self.core.autorizar(username, "colocacion.evaluar")
        credito = self.core.obtener(self.d.creditos, id_credito, "Crédito")
        cliente = self.core.obtener(self.d.clientes, credito.id_cliente, "Cliente")
        puntaje = self.d.buro.consultar_puntaje(cliente.tipo_documento, cliente.numero_documento)
        calificacion = calificar(puntaje)
        antes = {"estado": credito.estado.value}
        if calificacion == "E":
            credito.rechazar(usuario.id_usuario, calificacion)
            decision = "RECHAZADO"
        else:
            rol = self.core.rol_de(usuario)
            if credito.monto_solicitado > rol.nivel_atribucion:
                self.core.auditar(usuario, "EVALUAR_CREDITO", "Credito", id_credito, "FUERA_DE_ATRIBUCION")
                raise PermisoDenegadoError(
                    f"El monto supera la atribución del rol {rol.nombre_rol} (${rol.nivel_atribucion:,.0f}). "
                    "Debe aprobarlo un rol con mayor atribución (gerente de oficina).")
            margen = {"A": Decimal("0"), "B": Decimal("1.5"), "C": Decimal("3"), "D": Decimal("5")}[calificacion]
            credito.aprobar(credito.monto_solicitado, TASA_BASE[credito.tipo_credito] + margen, usuario.id_usuario,
                            calificacion)
            decision = "APROBADO"
        self.d.creditos.guardar(credito)
        self.core.auditar(usuario, "EVALUAR_CREDITO", "Credito", id_credito, decision, antes=antes, despues=credito)
        self.d.eventos.publicar("colocacion", {"tipo": f"CREDITO_{decision}", "id_credito": id_credito,
                                               "puntaje_buro": puntaje})
        return {"credito": credito, "puntaje_buro": puntaje, "calificacion": calificacion, "decision": decision}

    def desembolsar(self, username: str, id_credito: int, id_cuenta_ahorro: int) -> dict:
        """UC-008. Abona el crédito a una cuenta de ahorro del cliente y genera el plan de amortización."""
        usuario = self.core.autorizar(username, "colocacion.desembolsar")
        credito = self.core.obtener(self.d.creditos, id_credito, "Crédito")
        cuenta = self.core.obtener(self.d.ahorros, id_cuenta_ahorro, "Cuenta de ahorro")
        if cuenta.id_cliente != credito.id_cliente:
            raise ReglaNegocioError("La cuenta de desembolso no pertenece al titular del crédito.")
        credito.desembolsar(id_cuenta_ahorro)
        cuenta.depositar(credito.monto_aprobado)
        plan = PlanAmortizacion.generar(self.d.planes.siguiente_id(), credito, date.today())
        self.d.creditos.guardar(credito)
        self.d.ahorros.guardar(cuenta)
        self.d.planes.guardar(plan)
        tx = self.core.registrar_transaccion(usuario, credito.id_cliente, TipoTransaccion.DESEMBOLSO, "CREDITO",
                                             id_credito, credito.monto_aprobado, "OFICINA", "CARTERA", "AHORRO",
                                             f"Desembolso crédito {credito.numero_credito}")
        self.d.eventos.publicar("colocacion", {"tipo": "CREDITO_DESEMBOLSADO", "id_credito": id_credito})
        return {"credito": credito, "transaccion": tx, "plan": plan}

    def plan(self, id_credito: int) -> PlanAmortizacion:
        """UC-009. Consulta el plan de amortización de un crédito."""
        planes = self.d.planes.listar(id_credito=id_credito)
        if not planes:
            raise ReglaNegocioError("El crédito aún no tiene plan de amortización (no se ha desembolsado).")
        return planes[0]

    def pagar_cuota(self, username: str, id_credito: int, id_cuenta_ahorro: int) -> dict:
        """UC-009. Paga la siguiente cuota pendiente debitando la cuenta de ahorro del cliente.

        Contabiliza el capital contra cartera y el interés como ingreso.
        """
        usuario = self.core.autorizar(username, "colocacion.pagar")
        credito = self.core.obtener(self.d.creditos, id_credito, "Crédito")
        plan = self.plan(id_credito)
        cuota = plan.siguiente_pendiente()
        if cuota is None:
            raise ReglaNegocioError("El crédito no tiene cuotas pendientes.")
        cuenta = self.core.obtener(self.d.ahorros, id_cuenta_ahorro, "Cuenta de ahorro")
        if cuenta.id_cliente != credito.id_cliente:
            raise ReglaNegocioError("La cuenta no pertenece al titular del crédito.")
        cuenta.retirar(cuota.valor_total)
        tx = self.core.registrar_transaccion(usuario, credito.id_cliente, TipoTransaccion.PAGO_CUOTA, "CREDITO",
                                             id_credito, cuota.capital, "APP_MOVIL", "AHORRO", "CARTERA",
                                             f"Abono a capital cuota {cuota.numero_cuota}")
        self.core.registrar_transaccion(usuario, credito.id_cliente, TipoTransaccion.PAGO_CUOTA, "CREDITO",
                                        id_credito, cuota.interes, "APP_MOVIL", "AHORRO", "INGRESO_INTERES",
                                        f"Intereses cuota {cuota.numero_cuota}")
        cuota.estado, cuota.id_transaccion_pago = "PAGADA", tx.id_transaccion
        if plan.siguiente_pendiente() is None:
            credito.estado = EstadoCredito.PAGADO
        self.d.ahorros.guardar(cuenta)
        self.d.planes.guardar(plan)
        self.d.creditos.guardar(credito)
        return {"cuota": cuota, "saldo_cuenta": cuenta.saldo, "estado_credito": credito.estado}

    def cartera(self, username: str) -> list[dict]:
        """UC-011. Cartera vigente con saldo de capital y cuotas vencidas para cobranza."""
        self.core.autorizar(username, "colocacion.cartera")
        hoy, salida = date.today(), []
        for cr in self.d.creditos.listar():
            if cr.estado != EstadoCredito.DESEMBOLSADO:
                continue
            plan = self.plan(cr.id_credito)
            pendientes = [c for c in plan.cuotas if c.estado == "PENDIENTE"]
            vencidas = [c for c in pendientes if c.fecha_vencimiento < hoy]
            saldo = pendientes[0].saldo_pendiente + pendientes[0].capital if pendientes else Decimal("0")
            salida.append({"credito": cr.numero_credito, "id_cliente": cr.id_cliente, "saldo_capital": dinero(saldo),
                           "cuotas_pendientes": len(pendientes), "cuotas_vencidas": len(vencidas),
                           "calificacion": cr.calificacion_riesgo,
                           "accion_cobranza": "GESTION_PREVENTIVA" if not vencidas else "COBRO_ADMINISTRATIVO"})
        return salida


class GestionFinanciera:
    """Dominio 5 - Gestión financiera: contabilidad bancaria (UC-012)."""

    def __init__(self, core: CoreBanking):
        self.core, self.d = core, core.d

    def libro_diario(self, username: str) -> list:
        self.core.autorizar(username, "contabilidad.ver")
        return sorted(self.d.asientos.listar(), key=lambda a: a.id_asiento)

    def balance_prueba(self, username: str) -> dict:
        """Saldos débito y crédito por cuenta contable; verifica que el total cuadre."""
        self.core.autorizar(username, "contabilidad.ver")
        cuentas = defaultdict(lambda: {"debitos": Decimal("0"), "creditos": Decimal("0")})
        for a in self.d.asientos.listar():
            cuentas[a.cuenta_contable]["debitos" if a.tipo_movimiento == "DEBITO" else "creditos"] += a.valor
        tot_d = sum((c["debitos"] for c in cuentas.values()), Decimal("0"))
        tot_c = sum((c["creditos"] for c in cuentas.values()), Decimal("0"))
        return {"cuentas": dict(sorted(cuentas.items())), "total_debitos": dinero(tot_d),
                "total_creditos": dinero(tot_c), "cuadrado": dinero(tot_d) == dinero(tot_c)}


class Riesgos:
    """Dominio 4 - Riesgos: exposición por calificación y alertas (UC-013)."""

    def __init__(self, core: CoreBanking):
        self.core, self.d = core, core.d

    def exposicion(self, username: str) -> dict:
        self.core.autorizar(username, "riesgos.ver")
        por_calif = defaultdict(lambda: Decimal("0"))
        for cr in self.d.creditos.listar():
            if cr.estado in (EstadoCredito.APROBADO, EstadoCredito.DESEMBOLSADO):
                por_calif[cr.calificacion_riesgo] += cr.monto_aprobado
        alertas = [e for e in self.d.eventos.historial() if e["topico"] == "riesgos.alertas"]
        return {"exposicion_por_calificacion": dict(sorted(por_calif.items())), "alertas": alertas}


class AnaliticaBI:
    """Dominio 8 - BI y analítica: indicadores para el tablero (UC-018)."""

    def __init__(self, core: CoreBanking):
        self.core, self.d = core, core.d

    def tablero(self, username: str) -> dict:
        self.core.autorizar(username, "bi.ver")
        txs = self.d.transacciones.listar()
        por_canal, por_tipo = defaultdict(int), defaultdict(int)
        for t in txs:
            por_canal[t.canal] += 1
            por_tipo[t.tipo_transaccion.value] += 1
        captaciones = (sum((c.saldo for c in self.d.ahorros.listar()), Decimal("0"))
                       + sum((c.saldo for c in self.d.corrientes.listar()), Decimal("0"))
                       + sum((c.monto for c in self.d.cdts.listar()), Decimal("0")))
        cartera = sum((c.monto_aprobado for c in self.d.creditos.listar()
                       if c.estado == EstadoCredito.DESEMBOLSADO), Decimal("0"))
        clientes = self.d.clientes.listar()
        return {"clientes": len(clientes),
                "clientes_por_ciudad": dict(sorted(_contar(c.ciudad for c in clientes).items())),
                "total_captaciones": dinero(captaciones), "total_cartera": dinero(cartera),
                "transacciones": len(txs), "transacciones_por_canal": dict(por_canal),
                "transacciones_por_tipo": dict(por_tipo), "eventos_publicados": len(self.d.eventos.historial())}


class Gobierno:
    """Dominio 9 - Gobierno, seguridad y auditoría (UC-015 y UC-019)."""

    def __init__(self, core: CoreBanking):
        self.core, self.d = core, core.d

    def auditoria(self, username: str, limite: int = 100) -> list:
        self.core.autorizar(username, "auditoria.ver")
        return sorted(self.d.auditoria.listar(), key=lambda r: r.id_registro, reverse=True)[:limite]

    def usuarios(self, username: str) -> list[dict]:
        self.core.autorizar(username, "seguridad.ver")
        return [{"usuario": u, "rol": self.d.roles.obtener(u.id_rol).nombre_rol} for u in self.d.usuarios.listar()]


def _contar(valores) -> dict:
    conteo = defaultdict(int)
    for v in valores:
        conteo[v] += 1
    return conteo
