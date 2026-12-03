"""Casos de uso de los dominios Clientes (CRM), Captación y Operaciones.

- UC-001 Registrar y administrar clientes
- UC-002 Abrir cuenta de ahorro
- UC-003 Abrir cuenta corriente
- UC-004 Constituir y administrar CDT
- UC-005 Consultar saldos y movimientos
- UC-010 Gestionar pagos y recaudos (depósitos, retiros y transferencias)
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from ...domain.entities import (CDT, Cliente, ClienteEmpresa, ClientePersona, CuentaAhorro, CuentaCorriente,
                                TipoCliente, TipoTransaccion, dinero)
from ...domain.errors import ReglaNegocioError
from ..core_banking import CoreBanking


class GestionClientes:
    """Dominio 3 - Clientes (CRM): vinculación con validación KYC/AML."""

    def __init__(self, core: CoreBanking):
        self.core, self.d = core, core.d

    def registrar_cliente(self, username: str, datos: dict) -> Cliente:
        """UC-001. Vincula una persona o empresa; valida listas restrictivas (dominio Riesgos)."""
        usuario = self.core.autorizar(username, "clientes.crear")
        tipo = TipoCliente(datos["tipo_cliente"])
        if self.d.clientes.listar(numero_documento=datos["numero_documento"]):
            raise ReglaNegocioError("Ya existe un cliente con ese número de documento.")
        cliente = Cliente(id_cliente=self.d.clientes.siguiente_id(), tipo_cliente=tipo,
                          tipo_documento=datos.get("tipo_documento", "CC" if tipo == TipoCliente.PERSONA else "NIT"),
                          numero_documento=datos["numero_documento"], ciudad=datos["ciudad"],
                          email=datos.get("email", ""), telefono=datos.get("telefono", ""))
        if self.d.listas.esta_reportado(cliente.numero_documento):
            cliente.estado_kyc, cliente.estado = "RECHAZADO", "BLOQUEADO"
            self.d.clientes.guardar(cliente)
            self.core.auditar(usuario, "VINCULAR_CLIENTE", "Cliente", cliente.id_cliente, "RECHAZADO_AML",
                              despues=cliente)
            self.d.eventos.publicar("riesgos.alertas", {"motivo": "Cliente en lista restrictiva",
                                                        "documento": cliente.numero_documento})
            raise ReglaNegocioError("El cliente aparece en listas restrictivas (AML). Vinculación rechazada.")
        ingresos = Decimal(str(datos.get("ingresos", 0)))
        cliente.aprobar_kyc("MEDIO" if ingresos == 0 else "BAJO")
        self.d.clientes.guardar(cliente)
        if tipo == TipoCliente.PERSONA:
            self.d.personas.guardar(ClientePersona(
                id_cliente=cliente.id_cliente, nombres=datos["nombres"], apellidos=datos["apellidos"],
                fecha_nacimiento=date.fromisoformat(datos.get("fecha_nacimiento", "1990-01-01")),
                ocupacion=datos.get("ocupacion", ""), ingresos_mensuales=dinero(ingresos)))
        else:
            self.d.empresas.guardar(ClienteEmpresa(
                id_cliente=cliente.id_cliente, razon_social=datos["razon_social"], nit=datos["numero_documento"],
                representante_legal=datos.get("representante_legal", ""),
                sector_economico=datos.get("sector_economico", ""), ingresos_anuales=dinero(ingresos)))
        self.core.auditar(usuario, "VINCULAR_CLIENTE", "Cliente", cliente.id_cliente, "OK", despues=cliente)
        self.d.eventos.publicar("clientes", {"tipo": "CLIENTE_VINCULADO", "id_cliente": cliente.id_cliente})
        return cliente

    def detalle(self, id_cliente: int) -> dict:
        """Ficha del cliente con su especialización (persona o empresa)."""
        cliente = self.core.obtener(self.d.clientes, id_cliente, "Cliente")
        repo = self.d.personas if cliente.tipo_cliente == TipoCliente.PERSONA else self.d.empresas
        extra = repo.listar(id_cliente=id_cliente)
        return {"cliente": cliente, "detalle": extra[0] if extra else None}

    def listar(self) -> list[dict]:
        return [self.detalle(c.id_cliente) for c in self.d.clientes.listar()]


class Captacion:
    """Dominio 1 - Captación: cuentas de ahorro, corrientes y CDT."""

    def __init__(self, core: CoreBanking):
        self.core, self.d = core, core.d

    def _numero(self, prefijo: str, id_: int) -> str:
        return f"{prefijo}-{id_:08d}"

    def abrir_cuenta_ahorro(self, username: str, id_cliente: int, deposito_inicial=0) -> CuentaAhorro:
        """UC-002. Abre una cuenta de ahorro y aplica el depósito inicial si lo hay."""
        usuario = self.core.autorizar(username, "captacion.abrir")
        cliente = self.core.obtener(self.d.clientes, id_cliente, "Cliente")
        cliente.verificar_habilitado()
        cid = self.d.ahorros.siguiente_id()
        cuenta = self.d.ahorros.guardar(CuentaAhorro(id_cuenta=cid, numero_cuenta=self._numero("AH", cid),
                                                     id_cliente=id_cliente))
        self.core.auditar(usuario, "ABRIR_CUENTA_AHORRO", "CuentaAhorro", cid, "OK", despues=cuenta)
        if dinero(deposito_inicial) > 0:
            Operaciones(self.core).depositar(username, "AHORRO", cid, deposito_inicial, "OFICINA")
        return self.d.ahorros.obtener(cid)

    def abrir_cuenta_corriente(self, username: str, id_cliente: int, cupo_sobregiro=0) -> CuentaCorriente:
        """UC-003. Abre una cuenta corriente con cupo de sobregiro (solo empresas o persona con ingresos)."""
        usuario = self.core.autorizar(username, "captacion.abrir")
        cliente = self.core.obtener(self.d.clientes, id_cliente, "Cliente")
        cliente.verificar_habilitado()
        cid = self.d.corrientes.siguiente_id()
        cuenta = self.d.corrientes.guardar(CuentaCorriente(id_cuenta=cid, numero_cuenta=self._numero("CC", cid),
                                                           id_cliente=id_cliente,
                                                           cupo_sobregiro=dinero(cupo_sobregiro)))
        self.core.auditar(usuario, "ABRIR_CUENTA_CORRIENTE", "CuentaCorriente", cid, "OK", despues=cuenta)
        return cuenta

    def constituir_cdt(self, username: str, id_cliente: int, id_cuenta_origen: int, monto, tasa_ea, plazo_dias: int,
                       renovacion_automatica: bool = False) -> CDT:
        """UC-004. Constituye un CDT debitando el dinero de una cuenta de ahorro del cliente."""
        usuario = self.core.autorizar(username, "captacion.abrir")
        cuenta = self.core.obtener(self.d.ahorros, id_cuenta_origen, "Cuenta de ahorro")
        if cuenta.id_cliente != id_cliente:
            raise ReglaNegocioError("La cuenta de origen no pertenece al cliente.")
        hoy = date.today()
        cdt = CDT(id_cdt=self.d.cdts.siguiente_id(), numero_titulo="", id_cliente=id_cliente, monto=dinero(monto),
                  tasa_ea=Decimal(str(tasa_ea)), plazo_dias=plazo_dias, fecha_apertura=hoy,
                  fecha_vencimiento=hoy + timedelta(days=plazo_dias), renovacion_automatica=renovacion_automatica)
        cdt.numero_titulo = self._numero("CDT", cdt.id_cdt)
        cuenta.retirar(cdt.monto)
        self.d.ahorros.guardar(cuenta)
        self.d.cdts.guardar(cdt)
        self.core.registrar_transaccion(usuario, id_cliente, TipoTransaccion.APERTURA_CDT, "CDT", cdt.id_cdt,
                                        cdt.monto, "OFICINA", "AHORRO", "CDT", "Constitución de CDT")
        return cdt

    def consultar_posicion(self, username: str, id_cliente: int) -> dict:
        """UC-005. Saldos de todos los productos del cliente y sus últimos movimientos."""
        self.core.autorizar(username, "captacion.consultar")
        self.core.obtener(self.d.clientes, id_cliente, "Cliente")
        movs = sorted(self.d.transacciones.listar(id_cliente=id_cliente), key=lambda t: t.id_transaccion,
                      reverse=True)
        return {"cuentas_ahorro": self.d.ahorros.listar(id_cliente=id_cliente),
                "cuentas_corrientes": self.d.corrientes.listar(id_cliente=id_cliente),
                "cdts": [{"cdt": c, "intereses_al_vencimiento": c.intereses_al_vencimiento()}
                         for c in self.d.cdts.listar(id_cliente=id_cliente)],
                "creditos": self.d.creditos.listar(id_cliente=id_cliente),
                "movimientos": movs[:20]}


class Operaciones:
    """Dominio 6 - Operaciones: depósitos, retiros, transferencias, pagos y recaudos (UC-010)."""

    REPO = {"AHORRO": "ahorros", "CORRIENTE": "corrientes"}

    def __init__(self, core: CoreBanking):
        self.core, self.d = core, core.d

    def _cuenta(self, tipo: str, id_cuenta: int):
        if tipo not in self.REPO:
            raise ReglaNegocioError("Tipo de cuenta inválido: use AHORRO o CORRIENTE.")
        repo = getattr(self.d, self.REPO[tipo])
        return repo, self.core.obtener(repo, id_cuenta, f"Cuenta {tipo.lower()}")

    def depositar(self, username: str, tipo: str, id_cuenta: int, monto, canal: str = "OFICINA"):
        """Recaudo o depósito en efectivo: débito a caja y crédito al depósito del cliente."""
        usuario = self.core.autorizar(username, "operaciones.depositar")
        repo, cuenta = self._cuenta(tipo, id_cuenta)
        antes = cuenta.saldo
        cuenta.depositar(Decimal(str(monto)))
        repo.guardar(cuenta)
        tx = self.core.registrar_transaccion(usuario, cuenta.id_cliente, TipoTransaccion.DEPOSITO, tipo, id_cuenta,
                                             Decimal(str(monto)), canal, "CAJA", tipo, "Depósito")
        return {"transaccion": tx, "saldo_anterior": antes, "saldo_actual": cuenta.saldo}

    def retirar(self, username: str, tipo: str, id_cuenta: int, monto, canal: str = "OFICINA"):
        """Retiro: débito al depósito del cliente y crédito a caja."""
        usuario = self.core.autorizar(username, "operaciones.retirar")
        repo, cuenta = self._cuenta(tipo, id_cuenta)
        cuenta.retirar(Decimal(str(monto)))
        repo.guardar(cuenta)
        tx = self.core.registrar_transaccion(usuario, cuenta.id_cliente, TipoTransaccion.RETIRO, tipo, id_cuenta,
                                             Decimal(str(monto)), canal, tipo, "CAJA", "Retiro")
        return {"transaccion": tx, "saldo_actual": cuenta.saldo}

    def transferir(self, username: str, tipo_origen: str, id_origen: int, tipo_destino: str, id_destino: int, monto,
                   canal: str = "APP_MOVIL"):
        """Transferencia entre cuentas del banco (canales digitales)."""
        usuario = self.core.autorizar(username, "operaciones.transferir")
        repo_o, origen = self._cuenta(tipo_origen, id_origen)
        repo_d, destino = self._cuenta(tipo_destino, id_destino)
        if (tipo_origen, id_origen) == (tipo_destino, id_destino):
            raise ReglaNegocioError("La cuenta de origen y la de destino deben ser distintas.")
        monto = Decimal(str(monto))
        origen.retirar(monto)
        destino.depositar(monto)
        repo_o.guardar(origen)
        repo_d.guardar(destino)
        tx = self.core.registrar_transaccion(usuario, origen.id_cliente, TipoTransaccion.TRANSFERENCIA, tipo_origen,
                                             id_origen, monto, canal, tipo_origen, tipo_destino,
                                             f"Transferencia a {destino.numero_cuenta}")
        return {"transaccion": tx, "saldo_origen": origen.saldo, "saldo_destino": destino.saldo}
