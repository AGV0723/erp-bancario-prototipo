# ERP Bancario Integral Cloud — Prototipo

Prototipo funcional de la solución diseñada en el informe *Arquitectura TI del ERP Bancario Integral Cloud*
(Diseño de Software 2026-30). Implementa el **Core Banking transaccional** y los **9 dominios** con
**Clean Architecture**: una operación financiera queda **registrada, validada, contabilizada y auditada**,
que es el resultado del caso de uso principal *Gestionar integralmente las operaciones bancarias*.

**Equipo:** Paul Lagares Ramirez · Adrian Gonzalezrubio Villa · Nicolas Dickson Ocampo

---

## 1. Ejecutar el prototipo

Requisitos: Python 3.11 o superior.

```bash
pip install -r requirements.txt
uvicorn erp.main:api --app-dir src --reload
```

| Qué | Dónde |
|---|---|
| Aplicación web (canal web / backoffice) | http://localhost:8000 |
| Documentación interactiva de la API (Swagger) | http://localhost:8000/docs |
| Documentación alternativa (ReDoc) | http://localhost:8000/redoc |

Con contenedores: `docker compose up --build`.
Pruebas automáticas: `pytest -v` (11 pruebas de dominio, casos de uso y API).

Al arrancar por primera vez se crean los roles, los usuarios y unos **datos de demostración** (dos clientes,
cuentas, un CDT, un crédito desembolsado con su plan y una cuota pagada), creados con los mismos casos de
uso, así que también quedan contabilizados y auditados. Para empezar de cero, borre `erp_bancario.db`.

### Usuarios de prueba (cabecera `X-Usuario`)

En la web se elige en el selector "Operando como". En la API se envía en la cabecera `X-Usuario`.

| Usuario | Rol | Puede |
|---|---|---|
| `asesor` | Asesor comercial | Vincular clientes, abrir cuentas y CDT |
| `cajero` | Cajero / Operador | Depósitos, retiros, transferencias, desembolsos y pagos |
| `analista` | Analista de crédito | Evaluar créditos hasta $100.000.000 |
| `gerente` | Gerente de oficina | Evaluar créditos hasta $1.000.000.000 |
| `dirfin` | Director financiero | Contabilidad y tablero BI |
| `riesgos` | Oficial de riesgos | Exposición por calificación y alertas |
| `seguridad` | Oficial de seguridad | Usuarios, roles y auditoría |
| `auditor` | Auditor interno | Auditoría y contabilidad |
| `admin` | Administrador de TI | Todo |
| `app_movil` | Canal digital | Consultas, transferencias, solicitudes de crédito y pagos |

### Recorrido sugerido para la demostración

1. **Tablero BI** (`admin`): indicadores, transacciones por canal y la alerta de riesgo por el depósito de $80 millones.
2. **Clientes** (`asesor`): vincular un cliente. Pruebe el documento `99999999`: queda rechazado por listas restrictivas (AML).
3. **Captación y operaciones**: abrir una cuenta, depositar, transferir. Un retiro mayor al saldo responde *Fondos insuficientes*.
4. **Créditos**: solicitar (`app_movil`) → evaluar (`analista`) → desembolsar (`cajero`) → pagar cuota (`app_movil`).
   Un crédito de más de $100 millones exige al `gerente`; un documento terminado en 0 tiene mal historial en el buró y se rechaza.
5. **Contabilidad** (`dirfin`): el balance de prueba siempre cuadra (partida doble).
6. **Auditoría y eventos** (`auditor`): la traza de cada acción y los eventos publicados.

---

## 2. Arquitectura del código (Clean Architecture)

La regla de dependencia se cumple en el código: **las capas externas importan a las internas, nunca al
revés**. `domain` no importa nada del proyecto, `application` solo importa `domain`, y solo
`infrastructure` conoce los adaptadores concretos.

```
src/erp/
├── domain/                     CAPA 1 · Entidades
│   ├── entities.py             14 entidades del modelo de datos y sus reglas de negocio
│   └── errors.py               Errores del dominio
├── application/                CAPA 2 · Casos de uso
│   ├── ports.py                Puertos (interfaces): repositorio, eventos, buró, listas AML, notificaciones
│   ├── core_banking.py         Core Banking: autorización RBAC, transacción + partida doble + auditoría + evento
│   └── use_cases/
│       ├── clientes_captacion.py      Clientes (CRM), Captación y Operaciones
│       └── colocacion_corporativo.py  Colocación, Gestión financiera, Riesgos, BI y Gobierno
├── adapters/                   CAPA 3 · Adaptadores
│   ├── inbound/api.py          Entrada: API REST (FastAPI) para web, app móvil, portal y backoffice
│   └── outbound/
│       ├── persistencia.py     Salida: repositorio SQLite (en AWS: Aurora PostgreSQL)
│       └── integraciones.py    Salida: bus de eventos (MSK), buró de crédito, listas AML, notificaciones
├── infrastructure/             CAPA 4 · Infraestructura
│   └── container.py            Inyección de dependencias, roles, usuarios y datos demo
├── web/index.html              Canal web (consume la API)
└── main.py                     Punto de entrada (uvicorn)
k8s/core-banking.yaml           Despliegue en Amazon EKS: Deployment en 2 zonas, Service, Ingress (ALB), HPA
Dockerfile, docker-compose.yml  Contenedor del servicio
.github/workflows/ci.yml        Integración continua: pruebas y construcción de la imagen
tests/test_erp.py               Pruebas automáticas
```

### Correspondencia con el informe

| Informe (Enterprise Architect) | Código |
|---|---|
| 1. Capa entidades (14 tablas) | `domain/entities.py`: Cliente, ClientePersona, ClienteEmpresa, CuentaAhorro, CuentaCorriente, CDT, Credito, PlanAmortizacion, Cuota, Transaccion, AsientoContable, Usuario, Rol, RegistroAuditoria |
| 3. Casos de uso: Core Banking + 9 dominios | `application/core_banking.py` y `application/use_cases/` |
| 2. Adaptadores de entrada y salida | `adapters/inbound` y `adapters/outbound` |
| 4. Infraestructura Cloud (AWS) | `infrastructure/`, `Dockerfile`, `k8s/`, CI |

### Cómo fluye una operación (por ejemplo, un depósito)

1. El canal envía `POST /operaciones/deposito` con `X-Usuario: cajero` → **adaptador de entrada** (`api.py`).
2. El caso de uso `Operaciones.depositar` pide al Core Banking **autorizar** al usuario según su rol (RBAC).
3. La **entidad** `Cuenta.depositar` aplica la regla de negocio (cuenta activa, monto positivo).
4. `CoreBanking.registrar_transaccion` guarda la **Transaccion**, genera los **asientos** débito/crédito y
   valida la **partida doble**, escribe el **RegistroAuditoria**, publica el **evento** y **notifica** al cliente.
5. Si el monto es de $50 millones o más, se publica además una **alerta de riesgo**.

### Casos de uso implementados

| ID | Caso de uso | Dominio | Endpoint |
|---|---|---|---|
| UC-001 | Registrar y administrar clientes (con KYC/AML) | Clientes | `POST /clientes`, `GET /clientes` |
| UC-002 | Abrir cuenta de ahorro | Captación | `POST /cuentas/ahorro` |
| UC-003 | Abrir cuenta corriente (cupo de sobregiro) | Captación | `POST /cuentas/corriente` |
| UC-004 | Constituir CDT (interés compuesto E.A.) | Captación | `POST /cdts` |
| UC-005 | Consultar saldos y movimientos | Captación | `GET /clientes/{id}/posicion` |
| UC-006 | Solicitar crédito | Colocación | `POST /creditos` |
| UC-007 | Evaluar y aprobar (buró + atribución del rol) | Colocación | `POST /creditos/{id}/evaluacion` |
| UC-008 | Desembolsar crédito | Colocación | `POST /creditos/{id}/desembolso` |
| UC-009 | Cuotas y amortización (sistema francés) | Colocación | `GET /creditos/{id}/plan`, `POST /creditos/{id}/pago-cuota` |
| UC-010 | Pagos y recaudos | Operaciones | `POST /operaciones/deposito`, `/retiro`, `/transferencia` |
| UC-011 | Cartera y cobranza | Colocación | `GET /cartera` |
| UC-012 | Contabilidad bancaria | Gestión financiera | `GET /contabilidad/libro-diario`, `/balance-prueba` |
| UC-013 | Riesgos financieros | Riesgos | `GET /riesgos/exposicion` |
| UC-015 | Identidades y accesos (RBAC) | Gobierno | `GET /seguridad/usuarios` |
| UC-018 | Data Lake y BI (indicadores) | BI y analítica | `GET /bi/tablero` |
| UC-019 | Auditoría y trazabilidad | Gobierno | `GET /auditoria` |
| UC-020 | Canales digitales | Canales | Aplicación web + API |
| — | Eventos transaccionales (simula Amazon MSK) | Integración | `GET /eventos` |

UC-014 (informes regulatorios), UC-016 (infraestructura Cloud) y UC-017 (respaldo) quedan cubiertos a nivel
de diseño y despliegue (`k8s/`, CI) y no tienen pantalla en este prototipo.

### Reglas de negocio implementadas

- Solo un cliente **activo y con KYC aprobado** puede tener productos; un documento en lista restrictiva bloquea la vinculación.
- La cuenta de ahorro **no** permite sobregiro; la corriente sí, hasta su cupo.
- CDT: plazo mínimo de 30 días; intereses con tasa efectiva anual sobre base 365.
- Crédito: plazo de 6 a 360 meses; el buró define la calificación A–E (E se rechaza); la tasa es la base del
  producto más un margen por riesgo; si el monto supera la **atribución del rol**, se exige un rol superior.
- Plan de amortización francés: cuota fija `C = P·i / (1 − (1 + i)^−n)` con tasa mensual equivalente a la E.A.
- Cada transacción genera asientos de **partida doble** y se rechaza si no cuadra.
- Cada acción (incluidos los permisos denegados) queda en el **registro de auditoría**.

### Supuestos del prototipo

- Tasas, cuentas contables (estilo PUC) y umbrales son **valores de ejemplo**, no parámetros oficiales del banco.
- El buró, las listas AML, el bus de eventos y las notificaciones están **simulados** detrás de sus puertos;
  cambiarlos por los servicios reales (API del buró, Amazon MSK, SNS) solo toca `infrastructure/container.py`.
- La identidad del usuario llega en una cabecera; en producción vendría de un token OIDC del proveedor de identidad.

---

## 3. Del prototipo a la nube (AWS)

| Prototipo | Producción (informe, capa 4) |
|---|---|
| SQLite (`persistencia.py`) | Amazon Aurora PostgreSQL Multi-AZ |
| Bus de eventos en memoria | Amazon MSK (Kafka) → S3 Data Lake → Redshift |
| Contenedor Docker | Amazon ECR + Amazon EKS (`k8s/core-banking.yaml`, 2 zonas, autoescalado) |
| `/salud` | Readiness/liveness de Kubernetes y health check del ALB |
| Notificador en memoria | Amazon SNS / SES |
| Registro de auditoría | CloudWatch + SIEM |
