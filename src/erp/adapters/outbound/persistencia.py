"""Adaptador de salida: persistencia en SQLite.

Implementa el puerto ``Repositorio`` para cualquier entidad. En el prototipo se
usa SQLite (un archivo local); en producción el mismo puerto se implementaría
contra Amazon Aurora PostgreSQL sin tocar los casos de uso.

Cada entidad se guarda serializada (columna ``datos``) junto con una copia JSON
legible (columna ``json``) para inspección y auditoría.
"""
from __future__ import annotations

import json
import pickle
import sqlite3
import threading
from dataclasses import asdict
from typing import Any


class BaseDatos:
    """Conexión compartida a SQLite (segura entre hilos con un candado)."""

    def __init__(self, ruta: str = "erp_bancario.db"):
        self.conexion = sqlite3.connect(ruta, check_same_thread=False)
        self.candado = threading.RLock()


class RepositorioSQLite:
    """Repositorio genérico: una tabla por entidad, identificada por su llave primaria."""

    def __init__(self, bd: BaseDatos, tabla: str, llave: str):
        self.bd, self.tabla, self.llave = bd, tabla, llave
        with self.bd.candado:
            self.bd.conexion.execute(
                f"create table if not exists {tabla} (id integer primary key, datos blob not null, json text)")
            self.bd.conexion.commit()

    def siguiente_id(self) -> int:
        """Siguiente valor de la llave primaria (equivale a una secuencia de PostgreSQL)."""
        with self.bd.candado:
            fila = self.bd.conexion.execute(f"select coalesce(max(id), 0) + 1 from {self.tabla}").fetchone()
            self.bd.conexion.execute(f"insert into {self.tabla} (id, datos) values (?, ?)", (fila[0], b""))
            self.bd.conexion.commit()
            return fila[0]

    def guardar(self, entidad):
        """Inserta o actualiza la entidad (upsert)."""
        id_ = getattr(entidad, self.llave)
        legible = json.dumps(asdict(entidad), default=str, ensure_ascii=False)
        with self.bd.candado:
            self.bd.conexion.execute(
                f"insert into {self.tabla} (id, datos, json) values (?, ?, ?) "
                f"on conflict(id) do update set datos = excluded.datos, json = excluded.json",
                (id_, pickle.dumps(entidad), legible))
            self.bd.conexion.commit()
        return entidad

    def obtener(self, id_: int):
        """Devuelve la entidad o lanza ``KeyError`` si no existe."""
        with self.bd.candado:
            fila = self.bd.conexion.execute(f"select datos from {self.tabla} where id = ?", (int(id_),)).fetchone()
        if not fila or not fila[0]:
            raise KeyError(id_)
        return pickle.loads(fila[0])

    def listar(self, **filtros: Any) -> list:
        """Lista las entidades que cumplen todos los filtros de igualdad por atributo."""
        with self.bd.candado:
            filas = self.bd.conexion.execute(
                f"select datos from {self.tabla} where length(datos) > 0 order by id").fetchall()
        entidades = [pickle.loads(f[0]) for f in filas]
        return [e for e in entidades if all(getattr(e, k) == v for k, v in filtros.items())]
