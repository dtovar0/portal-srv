"""Código de confirmación contra bajas accidentales (FNC-241).

- `POST /users/<id>/confirmacion-borrado` emite un código de `LARGO_CODIGO`
  caracteres sin ambiguos (sin 0/O/1/I/L) con `secrets`; el servidor guarda solo
  su HMAC (`SECRET_KEY`) en `user_delete_confirmations`, atado al actor y a la
  cuenta, con vencimiento de `VIGENCIA_CODIGO_SEGUNDOS`.
- `DELETE /users/<id>` lo exige: `consumir` lo verifica en tiempo constante y
  lo borra al acertar (un solo uso). Tras `MAX_INTENTOS_CODIGO` fallos el código
  se invalida; el conteo se confirma aunque la baja responda 422.
- Una fila por (actor, cuenta): pedir otro código reemplaza el anterior.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

from flask import current_app

from app import db
from app.modules.provisioning.reloj import ahora
from app.modules.users.models import ConfirmacionBaja

# Sin 0/O/1/I/L: no se confunden al escribirlos.
ALFABETO_CODIGO = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
LARGO_CODIGO = 6
VIGENCIA_CODIGO_SEGUNDOS = 300
MAX_INTENTOS_CODIGO = 5

MENSAJE_CODIGO_FALTA = 'Escribe el código de confirmación.'
MENSAJE_CODIGO_INVALIDO = ('El código es incorrecto, venció o ya se usó. '
                           'Pide uno nuevo.')


def _hash(codigo, actor_id, target_id):
    llave = current_app.config['SECRET_KEY'].encode()
    mensaje = f'{actor_id}:{target_id}:{codigo}'.encode()
    return hmac.new(llave, mensaje, hashlib.sha256).hexdigest()


def _normalizar(codigo):
    return codigo.strip().upper() if isinstance(codigo, str) else ''


def emitir(actor_id, target_id):
    """Crea (o reemplaza) el código; devuelve `(codigo, expira_en)`. Sin commit."""
    ConfirmacionBaja.query.filter_by(actor_id=actor_id,
                                     target_id=target_id).delete()
    ConfirmacionBaja.query.filter(ConfirmacionBaja.expires_at < ahora()).delete()
    codigo = ''.join(secrets.choice(ALFABETO_CODIGO)
                     for _ in range(LARGO_CODIGO))
    vence = ahora() + timedelta(seconds=VIGENCIA_CODIGO_SEGUNDOS)
    db.session.add(ConfirmacionBaja(
        actor_id=actor_id, target_id=target_id, expires_at=vence,
        code_hash=_hash(codigo, actor_id, target_id)))
    return codigo, vence


def consumir(actor_id, target_id, codigo):
    """`None` si el código es válido (queda usado), o el mensaje de error.

    Hace `commit` cuando cuenta un intento fallido o invalida el código. El
    llamador confirma el uso correcto junto con la baja.
    """
    codigo = _normalizar(codigo)
    if not codigo:
        return MENSAJE_CODIGO_FALTA
    fila = (ConfirmacionBaja.query
            .filter_by(actor_id=actor_id, target_id=target_id)
            .with_for_update().first())
    if fila is None:
        return MENSAJE_CODIGO_INVALIDO
    if fila.expires_at < ahora() or fila.attempts >= MAX_INTENTOS_CODIGO:
        db.session.delete(fila)
        db.session.commit()
        return MENSAJE_CODIGO_INVALIDO
    if hmac.compare_digest(fila.code_hash,
                           _hash(codigo, actor_id, target_id)):
        db.session.delete(fila)  # un solo uso: se confirma con la baja
        return None
    fila.attempts += 1
    if fila.attempts >= MAX_INTENTOS_CODIGO:
        db.session.delete(fila)
    db.session.commit()
    return MENSAJE_CODIGO_INVALIDO
