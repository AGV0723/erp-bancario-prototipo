"""Adaptador de entrada: API REST (FastAPI) para los canales del banco.

Traduce solicitudes HTTP de la web corporativa, la app móvil, el portal
empresarial y el backoffice en llamadas a los casos de uso. El usuario que
opera se envía en la cabecera ``X-Usuario`` (en producción vendría de un token
OIDC emitido por el proveedor de identidad).

La documentación interactiva queda en ``/docs`` (Swagger UI) y ``/redoc``.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Header, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from ...domain.errors import NoEncontradoError, PermisoDenegadoError, ReglaNegocioError
from ...infrastructure.container import Aplicacion

WEB = Path(__file__).resolve().parents[2] / "web" / "index.html"


# ----------------------------------------------------------------------------- esquemas de entrada
class ClienteIn(BaseModel):
    tipo_cliente: str = Field(..., examples=["PERSONA"], description="PERSONA o EMPRESA")
    numero_documento: str = Field(..., examples=["1045678901"])
    ciudad: str = Field(..., examples=["Barranquilla"])
    tipo_documento: str | None = None
    email: str = ""
    telefono: str = ""
    ingresos: float = 0
    nombres: str | None = None
    apellidos: str | None = None
    fecha_nacimiento: str | None = None
    razon_social: str | None = None
    representante_legal: str | None = None
    sector_economico: str | None = None


class AperturaIn(BaseModel):
    id_cliente: int
    deposito_inicial: float = 0
    cupo_sobregiro: float = 0


class CdtIn(BaseModel):
    id_cliente: int
    id_cuenta_origen: int
    monto: float
    tasa_ea: float = 10.5
    plazo_dias: int = 180
    renovacion_automatica: bool = False


class MovimientoIn(BaseModel):
    tipo_cuenta: str = Field(..., examples=["AHORRO"], description="AHORRO o CORRIENTE")
    id_cuenta: int
    monto: float
    canal: str = "OFICINA"


class TransferenciaIn(BaseModel):
    tipo_origen: str
    id_origen: int
    tipo_destino: str
    id_destino: int
    monto: float
    canal: str = "APP_MOVIL"


class SolicitudCreditoIn(BaseModel):
    id_cliente: int
    tipo_credito: str = Field(..., examples=["LIBRE_INVERSION"])
    monto: float
    plazo_meses: int


class CuentaPagoIn(BaseModel):
    id_cuenta_ahorro: int


def crear_api(app: Aplicacion) -> FastAPI:
    """Construye la aplicación FastAPI con todas las rutas, agrupadas por dominio."""
    api = FastAPI(title="ERP Bancario Integral Cloud - API", version="1.0.0",
                  description="Prototipo del Core Banking transaccional y sus 9 dominios (Clean Architecture). "
                              "Envíe el usuario que opera en la cabecera `X-Usuario` (por ejemplo `asesor`, "
                              "`cajero`, `analista`, `gerente`, `dirfin`, `riesgos`, `auditor`, `app_movil`).")

    # ------------------------------------------------------------------- traducción de errores del dominio
    @api.exception_handler(ReglaNegocioError)
    async def _regla(_: Request, exc: ReglaNegocioError):
        return JSONResponse(status_code=422, content={"error": "regla_de_negocio", "detalle": str(exc)})

    @api.exception_handler(PermisoDenegadoError)
    async def _permiso(_: Request, exc: PermisoDenegadoError):
        return JSONResponse(status_code=403, content={"error": "permiso_denegado", "detalle": str(exc)})

    @api.exception_handler(NoEncontradoError)
    async def _no_encontrado(_: Request, exc: NoEncontradoError):
        return JSONResponse(status_code=404, content={"error": "no_encontrado", "detalle": str(exc)})

    @api.exception_handler(ValueError)
    async def _valor(_: Request, exc: ValueError):
        return JSONResponse(status_code=422, content={"error": "dato_invalido", "detalle": str(exc)})

    J = jsonable_encoder  # noqa: N806

    # ------------------------------------------------------------------- canal web
    @api.get("/", include_in_schema=False)
    def inicio():
        return FileResponse(WEB)

    @api.get("/salud", tags=["Infraestructura"], summary="Prueba de vida para el balanceador / Kubernetes")
    def salud():
        return {"estado": "OK", "servicio": "core-banking"}

    # ------------------------------------------------------------------- 3. Clientes (CRM)
    @api.post("/clientes", tags=["Clientes (CRM)"], summary="UC-001 Registrar cliente (con validación KYC/AML)")
    def registrar_cliente(datos: ClienteIn, x_usuario: str = Header(...)):
        return J(app.clientes.registrar_cliente(x_usuario, datos.model_dump(exclude_none=True)))

    @api.get("/clientes", tags=["Clientes (CRM)"], summary="UC-001 Listar clientes")
    def listar_clientes():
        return J(app.clientes.listar())

    @api.get("/clientes/{id_cliente}/posicion", tags=["Captación"], summary="UC-005 Saldos y movimientos")
    def posicion(id_cliente: int, x_usuario: str = Header(...)):
        return J(app.captacion.consultar_posicion(x_usuario, id_cliente))

    # ------------------------------------------------------------------- 1. Captación
    @api.post("/cuentas/ahorro", tags=["Captación"], summary="UC-002 Abrir cuenta de ahorro")
    def abrir_ahorro(datos: AperturaIn, x_usuario: str = Header(...)):
        return J(app.captacion.abrir_cuenta_ahorro(x_usuario, datos.id_cliente, datos.deposito_inicial))

    @api.post("/cuentas/corriente", tags=["Captación"], summary="UC-003 Abrir cuenta corriente")
    def abrir_corriente(datos: AperturaIn, x_usuario: str = Header(...)):
        return J(app.captacion.abrir_cuenta_corriente(x_usuario, datos.id_cliente, datos.cupo_sobregiro))

    @api.post("/cdts", tags=["Captación"], summary="UC-004 Constituir CDT")
    def constituir_cdt(datos: CdtIn, x_usuario: str = Header(...)):
        return J(app.captacion.constituir_cdt(x_usuario, datos.id_cliente, datos.id_cuenta_origen, datos.monto,
                                              datos.tasa_ea, datos.plazo_dias, datos.renovacion_automatica))

    # ------------------------------------------------------------------- 6. Operaciones
    @api.post("/operaciones/deposito", tags=["Operaciones"], summary="UC-010 Depósito / recaudo")
    def deposito(datos: MovimientoIn, x_usuario: str = Header(...)):
        return J(app.operaciones.depositar(x_usuario, datos.tipo_cuenta, datos.id_cuenta, datos.monto, datos.canal))

    @api.post("/operaciones/retiro", tags=["Operaciones"], summary="UC-010 Retiro")
    def retiro(datos: MovimientoIn, x_usuario: str = Header(...)):
        return J(app.operaciones.retirar(x_usuario, datos.tipo_cuenta, datos.id_cuenta, datos.monto, datos.canal))

    @api.post("/operaciones/transferencia", tags=["Operaciones"], summary="UC-010 Transferencia entre cuentas")
    def transferencia(datos: TransferenciaIn, x_usuario: str = Header(...)):
        return J(app.operaciones.transferir(x_usuario, datos.tipo_origen, datos.id_origen, datos.tipo_destino,
                                            datos.id_destino, datos.monto, datos.canal))

    # ------------------------------------------------------------------- 2. Colocación
    @api.post("/creditos", tags=["Colocación"], summary="UC-006 Solicitar crédito")
    def solicitar(datos: SolicitudCreditoIn, x_usuario: str = Header(...)):
        return J(app.colocacion.solicitar(x_usuario, datos.id_cliente, datos.tipo_credito, datos.monto,
                                          datos.plazo_meses))

    @api.get("/creditos", tags=["Colocación"], summary="Listar créditos")
    def listar_creditos():
        return J(app.deps.creditos.listar())

    @api.post("/creditos/{id_credito}/evaluacion", tags=["Colocación"], summary="UC-007 Evaluar y aprobar")
    def evaluar(id_credito: int, x_usuario: str = Header(...)):
        return J(app.colocacion.evaluar(x_usuario, id_credito))

    @api.post("/creditos/{id_credito}/desembolso", tags=["Colocación"], summary="UC-008 Desembolsar")
    def desembolsar(id_credito: int, datos: CuentaPagoIn, x_usuario: str = Header(...)):
        return J(app.colocacion.desembolsar(x_usuario, id_credito, datos.id_cuenta_ahorro))

    @api.get("/creditos/{id_credito}/plan", tags=["Colocación"], summary="UC-009 Plan de amortización")
    def plan(id_credito: int):
        return J(app.colocacion.plan(id_credito))

    @api.post("/creditos/{id_credito}/pago-cuota", tags=["Colocación"], summary="UC-009 Pagar cuota")
    def pagar(id_credito: int, datos: CuentaPagoIn, x_usuario: str = Header(...)):
        return J(app.colocacion.pagar_cuota(x_usuario, id_credito, datos.id_cuenta_ahorro))

    @api.get("/cartera", tags=["Colocación"], summary="UC-011 Cartera y cobranza")
    def cartera(x_usuario: str = Header(...)):
        return J(app.colocacion.cartera(x_usuario))

    # ------------------------------------------------------------------- 5. Gestión financiera
    @api.get("/contabilidad/libro-diario", tags=["Gestión financiera"], summary="UC-012 Libro diario")
    def libro(x_usuario: str = Header(...)):
        return J(app.financiera.libro_diario(x_usuario))

    @api.get("/contabilidad/balance-prueba", tags=["Gestión financiera"], summary="UC-012 Balance de prueba")
    def balance(x_usuario: str = Header(...)):
        return J(app.financiera.balance_prueba(x_usuario))

    # ------------------------------------------------------------------- 4. Riesgos / 8. BI / 9. Gobierno
    @api.get("/riesgos/exposicion", tags=["Riesgos"], summary="UC-013 Exposición y alertas")
    def exposicion(x_usuario: str = Header(...)):
        return J(app.riesgos.exposicion(x_usuario))

    @api.get("/bi/tablero", tags=["BI y analítica"], summary="UC-018 Indicadores del tablero")
    def tablero(x_usuario: str = Header(...)):
        return J(app.bi.tablero(x_usuario))

    @api.get("/eventos", tags=["Integración"], summary="Eventos transaccionales publicados (simula Amazon MSK)")
    def eventos():
        return J(app.deps.eventos.historial())

    @api.get("/auditoria", tags=["Gobierno y seguridad"], summary="UC-019 Registro de auditoría")
    def auditoria(x_usuario: str = Header(...), limite: int = 100):
        return J(app.gobierno.auditoria(x_usuario, limite))

    @api.get("/seguridad/usuarios", tags=["Gobierno y seguridad"], summary="UC-015 Usuarios y roles")
    def usuarios(x_usuario: str = Header(...)):
        return J(app.gobierno.usuarios(x_usuario))

    return api
