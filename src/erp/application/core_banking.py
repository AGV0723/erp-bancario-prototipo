"""Core Banking transaccional: servicios comunes que usan los 9 dominios.

Toda operación financiera pasa por aquí para quedar, como exige el caso de uso
principal, **registrada** (Transaccion), **validada** (Usuario y Rol),
**contabilizada** (AsientoContable por partida doble) y **auditada**
(RegistroAuditoria). Además publica un evento transaccional (Amazon MSK en AWS).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from decimal import Decimal

from ..domain.entities import (AsientoContable, RegistroAuditoria, Transaccion, TipoTransaccion,
                               Usuario, dinero, validar_partida_doble)
from ..domain.errors import NoEncontradoError, PermisoDenegadoError
from .ports import (BuroCredito, ListasRestrictivas, Notificador, PublicadorEventos, Repositorio)

# Cuentas contables usadas por el prototipo (códigos ilustrativos estilo PUC, a validar por contabilidad).
CTA = {
    "CAJA": "1105",            # Caja y bancos
    "CARTERA": "1410",         # Cartera de créditos
    "AHORRO": "2120",          # Depósitos de ahorro
    "CORRIENTE": "2105",       # Depósitos en cuenta corriente
    "CDT": "2107",             # Certificados de depósito a término
    "INGRESO_INTERES": "4102",  # Ingresos por intereses de cartera
}

# Umbral a partir del cual una transacción genera una alerta de riesgo (dominio Riesgos).
UMBRAL_ALERTA = Decimal("50000000")


@dataclass
class Dependencias:
    """Puertos inyectados en los casos de uso (los construye la capa de infraestructura)."""
    clientes: Repositorio
    personas: Repositorio
    empresas: Repositorio
    ahorros: Repositorio
    corrientes: Repositorio
    cdts: Repositorio
    creditos: Repositorio
    planes: Repositorio
    transacciones: Repositorio
    asientos: Repositorio
    usuarios: Repositorio
    roles: Repositorio
    auditoria: Repositorio
    eventos: PublicadorEventos
    buro: BuroCredito
    listas: ListasRestrictivas
    notificador: Notificador


class CoreBanking:
    """Servicios transversales del núcleo: autorización, transacciones, contabilidad y auditoría."""

    def __init__(self, deps: Dependencias):
        self.d = deps

    # ------------------------------------------------------------------ seguridad (dominio 9)
    def autorizar(self, username: str, permiso: str) -> Usuario:
        """Valida que el usuario exista, esté activo y su rol tenga el permiso (RBAC)."""
        usuarios = self.d.usuarios.listar(username=username)
        if not usuarios or usuarios[0].estado != "ACTIVO":
            raise PermisoDenegadoError(f"Usuario '{username}' no existe o está inactivo.")
        usuario = usuarios[0]
        rol = self.d.roles.obtener(usuario.id_rol)
        if permiso not in rol.permisos and "*" not in rol.permisos:
            self.auditar(usuario, permiso, "Permiso", permiso, "DENEGADO")
            raise PermisoDenegadoError(f"El rol {rol.nombre_rol} no tiene el permiso '{permiso}'.")
        return usuario

    def rol_de(self, usuario: Usuario):
        return self.d.roles.obtener(usuario.id_rol)

    # ------------------------------------------------------------------ auditoría (UC-019)
    def auditar(self, usuario: Usuario | None, accion: str, entidad: str, id_entidad, resultado: str = "OK",
                antes=None, despues=None) -> RegistroAuditoria:
        """Guarda una traza inmutable de la acción."""
        def _txt(v):
            if v is None:
                return ""
            return json.dumps(asdict(v) if hasattr(v, "__dataclass_fields__") else v, default=str,
                              ensure_ascii=False)
        reg = RegistroAuditoria(id_registro=self.d.auditoria.siguiente_id(),
                                id_usuario=usuario.id_usuario if usuario else None, accion=accion,
                                entidad_afectada=entidad, id_entidad=str(id_entidad), resultado=resultado,
                                valor_anterior=_txt(antes), valor_nuevo=_txt(despues), direccion_ip="10.0.1.25")
        return self.d.auditoria.guardar(reg)

    # ------------------------------------------------------------------ transacción + contabilidad
    def registrar_transaccion(self, usuario: Usuario, id_cliente: int, tipo: TipoTransaccion, tipo_producto: str,
                              id_producto: int, monto: Decimal, canal: str, debito: str, credito: str,
                              descripcion: str) -> Transaccion:
        """Registra la transacción, la contabiliza por partida doble, la audita y publica el evento.

        ``debito`` y ``credito`` son las llaves de ``CTA`` que se afectan.
        """
        monto = dinero(monto)
        tx = Transaccion(id_transaccion=self.d.transacciones.siguiente_id(), id_cliente=id_cliente,
                         tipo_transaccion=tipo, tipo_producto=tipo_producto, id_producto=id_producto,
                         monto=monto, canal=canal, referencia=f"TX-{tipo.value[:3]}-{id_producto}",
                         id_usuario=usuario.id_usuario)
        self.d.transacciones.guardar(tx)
        asientos = [
            AsientoContable(self.d.asientos.siguiente_id(), tx.id_transaccion, CTA[debito], "DEBITO", monto,
                            descripcion),
        ]
        self.d.asientos.guardar(asientos[0])
        asientos.append(AsientoContable(self.d.asientos.siguiente_id(), tx.id_transaccion, CTA[credito], "CREDITO",
                                        monto, descripcion))
        self.d.asientos.guardar(asientos[1])
        validar_partida_doble(asientos)
        self.auditar(usuario, tipo.value, "Transaccion", tx.id_transaccion, "OK", despues=tx)
        self.d.eventos.publicar("transacciones", {"tipo": tipo.value, "id_transaccion": tx.id_transaccion,
                                                  "id_cliente": id_cliente, "monto": str(monto), "canal": canal})
        if monto >= UMBRAL_ALERTA:
            self.d.eventos.publicar("riesgos.alertas", {"motivo": "Transacción de alto valor",
                                                        "id_transaccion": tx.id_transaccion,
                                                        "monto": str(monto)})
        self.d.notificador.notificar(id_cliente, f"{descripcion}: ${monto:,.2f}")
        return tx

    def obtener(self, repo: Repositorio, id_: int, nombre: str):
        try:
            return repo.obtener(id_)
        except KeyError as exc:
            raise NoEncontradoError(f"{nombre} {id_} no existe.") from exc
