"""Valores enumerados y largos de las solicitudes (contrato `solicitudes.md` v1)."""

ESTADO_PENDIENTE = 'pendiente'
ESTADO_APROBADA = 'aprobada'
ESTADO_RECHAZADA = 'rechazada'
ESTADOS = (ESTADO_PENDIENTE, ESTADO_APROBADA, ESTADO_RECHAZADA)
# Filtro de la bandeja (FNC-218): sin filtro de estado, para el historial.
ESTADO_TODAS = 'todas'
# Historial de la bandeja (decisión del dueño 2026-11-28): `todas`, `aprobada` y
# `rechazada` solo traen lo creado en los últimos `HISTORIAL_DIAS` días y como
# máximo `HISTORIAL_MAXIMO` registros (lo que se alcance primero). `pendiente`
# no se limita: son las que hay que decidir.
HISTORIAL_DIAS = 7
HISTORIAL_MAXIMO = 50

# Valor de `slot_pendiente` mientras la solicitud está pendiente (NULL al
# decidirse: MySQL y SQLite admiten varios NULL en un índice único).
PENDIENTE = 1

# Justificación: el dueño decidió no pedirla (2026-10-20); si llega, ≤ 500.
ACCESS_REQUEST_JUSTIFICATION_MAX_LENGTH = 500

# Motivo del rechazo: obligatorio (RF-06), 10–500 caracteres (FNC-057).
ACCESS_REQUEST_REJECTION_MIN_LENGTH = 10

# Largos de columna.
LARGO_NIVEL = 10
LARGO_ESTADO = 20
LARGO_TEXTO = 500
ACCESS_REQUEST_REJECTION_MAX_LENGTH = LARGO_TEXTO  # columna `rejection_reason`
