"""Capa 1 - Entidades del ERP Bancario Integral Cloud.

Contiene los modelos y las reglas del negocio bancario. No depende de ningún
framework, base de datos ni proveedor Cloud (regla de dependencia de Clean
Architecture): solo usa la biblioteca estándar de Python.

Las 14 entidades corresponden al modelo de datos de la "Capa entidades" en
Enterprise Architect.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum

from .errors import ReglaNegocioError

CENT = Decimal("0.01")


def dinero(valor) -> Decimal:
    """Normaliza un valor monetario a Decimal con 2 decimales (redondeo bancario estándar)."""
    return Decimal(str(valor)).quantize(CENT, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------- enumeraciones
class TipoCliente(str, Enum):
    PERSONA = "PERSONA"
    EMPRESA = "EMPRESA"


class EstadoProducto(str, Enum):
    ACTIVO = "ACTIVO"
    BLOQUEADO = "BLOQUEADO"
    CANCELADO = "CANCELADO"


class TipoCredito(str, Enum):
    HIPOTECARIO = "HIPOTECARIO"
    VEHICULAR = "VEHICULAR"
    EDUCATIVO = "EDUCATIVO"
    LIBRE_INVERSION = "LIBRE_INVERSION"


class EstadoCredito(str, Enum):
    SOLICITADO = "SOLICITADO"
    APROBADO = "APROBADO"
    RECHAZADO = "RECHAZADO"
    DESEMBOLSADO = "DESEMBOLSADO"
    PAGADO = "PAGADO"


class TipoTransaccion(str, Enum):
    DEPOSITO = "DEPOSITO"
    RETIRO = "RETIRO"
    TRANSFERENCIA = "TRANSFERENCIA"
    DESEMBOLSO = "DESEMBOLSO"
    PAGO_CUOTA = "PAGO_CUOTA"
    APERTURA_CDT = "APERTURA_CDT"


# --------------------------------------------------------------------------- clientes (CRM)
@dataclass
class Cliente:
    """Cliente del banco (raíz del agregado de clientes). Se especializa en persona o empresa."""
    id_cliente: int
    tipo_cliente: TipoCliente
    tipo_documento: str
    numero_documento: str
    ciudad: str
    email: str = ""
    telefono: str = ""
    estado_kyc: str = "PENDIENTE"
    nivel_riesgo: str = "BAJO"
    fecha_vinculacion: date = field(default_factory=date.today)
    estado: str = "ACTIVO"

    def aprobar_kyc(self, nivel_riesgo: str) -> None:
        """Marca la vinculación como validada (KYC/AML) con el nivel de riesgo calculado."""
        self.estado_kyc = "APROBADO"
        self.nivel_riesgo = nivel_riesgo

    def verificar_habilitado(self) -> None:
        """Regla: solo un cliente activo con KYC aprobado puede tener productos."""
        if self.estado != "ACTIVO" or self.estado_kyc != "APROBADO":
            raise ReglaNegocioError("El cliente no está activo o no tiene el KYC aprobado.")


@dataclass
class ClientePersona:
    """Datos de la persona natural (especialización 1:1 de Cliente)."""
    id_cliente: int
    nombres: str
    apellidos: str
    fecha_nacimiento: date
    ocupacion: str = ""
    ingresos_mensuales: Decimal = Decimal("0")


@dataclass
class ClienteEmpresa:
    """Datos de la empresa (especialización 1:1 de Cliente)."""
    id_cliente: int
    razon_social: str
    nit: str
    representante_legal: str
    sector_economico: str = ""
    ingresos_anuales: Decimal = Decimal("0")


# --------------------------------------------------------------------------- captación
@dataclass
class Cuenta:
    """Comportamiento común de las cuentas de depósito (ahorro y corriente)."""
    id_cuenta: int
    numero_cuenta: str
    id_cliente: int
    saldo: Decimal = Decimal("0.00")
    fecha_apertura: date = field(default_factory=date.today)
    estado: EstadoProducto = EstadoProducto.ACTIVO

    def _verificar_activa(self) -> None:
        if self.estado != EstadoProducto.ACTIVO:
            raise ReglaNegocioError(f"La cuenta {self.numero_cuenta} no está activa.")

    def depositar(self, monto: Decimal) -> None:
        """Abona un valor positivo a la cuenta."""
        self._verificar_activa()
        monto = dinero(monto)
        if monto <= 0:
            raise ReglaNegocioError("El monto del depósito debe ser mayor que cero.")
        self.saldo = dinero(self.saldo + monto)

    def disponible(self) -> Decimal:
        """Saldo que se puede retirar. Las subclases agregan cupos (por ejemplo, sobregiro)."""
        return self.saldo

    def retirar(self, monto: Decimal) -> None:
        """Debita un valor si hay fondos disponibles."""
        self._verificar_activa()
        monto = dinero(monto)
        if monto <= 0:
            raise ReglaNegocioError("El monto del retiro debe ser mayor que cero.")
        if monto > self.disponible():
            raise ReglaNegocioError("Fondos insuficientes.")
        self.saldo = dinero(self.saldo - monto)


@dataclass
class CuentaAhorro(Cuenta):
    """Cuenta de ahorro (UC-002). No permite sobregiro."""
    tasa_interes: Decimal = Decimal("3.00")
    exenta_gmf: bool = False


@dataclass
class CuentaCorriente(Cuenta):
    """Cuenta corriente (UC-003). Permite sobregiro hasta el cupo aprobado."""
    cupo_sobregiro: Decimal = Decimal("0.00")

    def disponible(self) -> Decimal:
        return dinero(self.saldo + self.cupo_sobregiro)


@dataclass
class CDT:
    """Certificado de depósito a término (UC-004)."""
    id_cdt: int
    numero_titulo: str
    id_cliente: int
    monto: Decimal
    tasa_ea: Decimal
    plazo_dias: int
    fecha_apertura: date
    fecha_vencimiento: date
    renovacion_automatica: bool = False
    estado: EstadoProducto = EstadoProducto.ACTIVO

    def __post_init__(self) -> None:
        if dinero(self.monto) <= 0:
            raise ReglaNegocioError("El monto del CDT debe ser mayor que cero.")
        if self.plazo_dias < 30:
            raise ReglaNegocioError("El plazo mínimo del CDT en este prototipo es de 30 días.")

    def intereses_al_vencimiento(self) -> Decimal:
        """Interés compuesto con tasa efectiva anual sobre el plazo en días (base 365)."""
        factor = (1 + float(self.tasa_ea) / 100) ** (self.plazo_dias / 365) - 1
        return dinero(float(self.monto) * factor)


# --------------------------------------------------------------------------- colocación
@dataclass
class Credito:
    """Crédito hipotecario, vehicular, educativo o de libre inversión (UC-006 a UC-009)."""
    id_credito: int
    numero_credito: str
    id_cliente: int
    tipo_credito: TipoCredito
    monto_solicitado: Decimal
    plazo_meses: int
    fecha_solicitud: date = field(default_factory=date.today)
    monto_aprobado: Decimal | None = None
    tasa_interes: Decimal | None = None  # tasa efectiva anual %
    fecha_aprobacion: date | None = None
    fecha_desembolso: date | None = None
    id_analista: int | None = None
    calificacion_riesgo: str | None = None
    id_cuenta_desembolso: int | None = None
    estado: EstadoCredito = EstadoCredito.SOLICITADO

    def aprobar(self, monto: Decimal, tasa_ea: Decimal, id_analista: int, calificacion: str) -> None:
        """Aprueba el crédito. Regla: el monto aprobado no supera el solicitado."""
        if self.estado != EstadoCredito.SOLICITADO:
            raise ReglaNegocioError("Solo se puede aprobar un crédito en estado SOLICITADO.")
        if dinero(monto) > dinero(self.monto_solicitado):
            raise ReglaNegocioError("El monto aprobado no puede superar el solicitado.")
        self.monto_aprobado, self.tasa_interes = dinero(monto), Decimal(str(tasa_ea))
        self.id_analista, self.calificacion_riesgo = id_analista, calificacion
        self.fecha_aprobacion, self.estado = date.today(), EstadoCredito.APROBADO

    def rechazar(self, id_analista: int, calificacion: str) -> None:
        if self.estado != EstadoCredito.SOLICITADO:
            raise ReglaNegocioError("Solo se puede rechazar un crédito en estado SOLICITADO.")
        self.id_analista, self.calificacion_riesgo, self.estado = id_analista, calificacion, EstadoCredito.RECHAZADO

    def desembolsar(self, id_cuenta: int) -> None:
        if self.estado != EstadoCredito.APROBADO:
            raise ReglaNegocioError("Solo se puede desembolsar un crédito APROBADO.")
        self.id_cuenta_desembolso, self.fecha_desembolso = id_cuenta, date.today()
        self.estado = EstadoCredito.DESEMBOLSADO


@dataclass
class Cuota:
    """Cuota del plan de amortización."""
    id_cuota: int
    id_plan: int
    numero_cuota: int
    fecha_vencimiento: date
    capital: Decimal
    interes: Decimal
    valor_total: Decimal
    saldo_pendiente: Decimal
    id_transaccion_pago: int | None = None
    estado: str = "PENDIENTE"


@dataclass
class PlanAmortizacion:
    """Plan de pagos del crédito con sistema francés (cuota fija)."""
    id_plan: int
    id_credito: int
    numero_cuotas: int
    valor_cuota: Decimal
    sistema_amortizacion: str = "FRANCES"
    fecha_generacion: date = field(default_factory=date.today)
    cuotas: list[Cuota] = field(default_factory=list)

    @staticmethod
    def tasa_mensual(tasa_ea: Decimal) -> float:
        """Convierte una tasa efectiva anual (%) a tasa efectiva mensual (fracción)."""
        return (1 + float(tasa_ea) / 100) ** (1 / 12) - 1

    @classmethod
    def generar(cls, id_plan: int, credito: Credito, inicio: date) -> "PlanAmortizacion":
        """Genera las cuotas con la fórmula de anualidad: C = P * i / (1 - (1 + i)^-n)."""
        if credito.monto_aprobado is None or credito.tasa_interes is None:
            raise ReglaNegocioError("El crédito debe estar aprobado para generar el plan.")
        p, n, i = float(credito.monto_aprobado), credito.plazo_meses, cls.tasa_mensual(credito.tasa_interes)
        valor = dinero(p * i / (1 - (1 + i) ** -n)) if i > 0 else dinero(p / n)
        plan = cls(id_plan=id_plan, id_credito=credito.id_credito, numero_cuotas=n, valor_cuota=valor)
        saldo = dinero(p)
        for k in range(1, n + 1):
            interes = dinero(float(saldo) * i)
            capital = saldo if k == n else dinero(valor - interes)
            saldo = dinero(saldo - capital)
            mes = inicio.month - 1 + k
            venc = date(inicio.year + mes // 12, mes % 12 + 1, min(inicio.day, 28))
            plan.cuotas.append(Cuota(id_cuota=id_plan * 1000 + k, id_plan=id_plan, numero_cuota=k,
                                     fecha_vencimiento=venc, capital=capital, interes=interes,
                                     valor_total=dinero(capital + interes), saldo_pendiente=saldo))
        return plan

    def siguiente_pendiente(self) -> Cuota | None:
        return next((c for c in self.cuotas if c.estado == "PENDIENTE"), None)


# --------------------------------------------------------------------------- operaciones y contabilidad
@dataclass
class Transaccion:
    """Movimiento financiero de cualquier canal."""
    id_transaccion: int
    id_cliente: int
    tipo_transaccion: TipoTransaccion
    tipo_producto: str
    id_producto: int
    monto: Decimal
    canal: str
    referencia: str
    fecha_hora: datetime = field(default_factory=datetime.now)
    id_usuario: int | None = None
    estado: str = "APLICADA"


@dataclass
class AsientoContable:
    """Línea de un comprobante contable por partida doble."""
    id_asiento: int
    id_transaccion: int
    cuenta_contable: str
    tipo_movimiento: str  # DEBITO | CREDITO
    valor: Decimal
    descripcion: str
    fecha_contable: date = field(default_factory=date.today)


def validar_partida_doble(asientos: list[AsientoContable]) -> None:
    """Regla contable: la suma de débitos debe ser igual a la suma de créditos."""
    deb = sum((a.valor for a in asientos if a.tipo_movimiento == "DEBITO"), Decimal("0"))
    cre = sum((a.valor for a in asientos if a.tipo_movimiento == "CREDITO"), Decimal("0"))
    if dinero(deb) != dinero(cre):
        raise ReglaNegocioError(f"Comprobante descuadrado: débitos {deb} ≠ créditos {cre}.")


# --------------------------------------------------------------------------- seguridad y auditoría
@dataclass
class Rol:
    """Rol de acceso (RBAC) con nivel de atribución para aprobar créditos."""
    id_rol: int
    nombre_rol: str
    permisos: set[str]
    nivel_atribucion: Decimal = Decimal("0")
    descripcion: str = ""


@dataclass
class Usuario:
    """Colaborador del banco que opera el sistema."""
    id_usuario: int
    username: str
    nombre_completo: str
    id_rol: int
    ciudad: str
    oficina: str = ""
    email: str = ""
    mfa_habilitado: bool = True
    estado: str = "ACTIVO"


@dataclass
class RegistroAuditoria:
    """Traza inmutable de cada acción: quién, qué, cuándo y con qué resultado."""
    id_registro: int
    id_usuario: int | None
    accion: str
    entidad_afectada: str
    id_entidad: str
    resultado: str
    valor_anterior: str = ""
    valor_nuevo: str = ""
    direccion_ip: str = ""
    fecha_hora: datetime = field(default_factory=datetime.now)
