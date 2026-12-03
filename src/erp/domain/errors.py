"""Errores del dominio. Los adaptadores de entrada los traducen a respuestas HTTP."""


class ErrorDominio(Exception):
    """Base de los errores del negocio bancario."""


class ReglaNegocioError(ErrorDominio):
    """Se violó una regla del negocio (fondos insuficientes, estado inválido, etc.)."""


class NoEncontradoError(ErrorDominio):
    """La entidad solicitada no existe."""


class PermisoDenegadoError(ErrorDominio):
    """El usuario no tiene el permiso o la atribución para la operación."""
