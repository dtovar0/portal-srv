"""Conectores de plataformas sin Authelia (FNC-050, ADR-005).

- `base.py`: interfaz `Conector`; `registry.py`: tipos registrados;
  `models.py`: configuración por plataforma (`platform_connectors`);
  `validacion.py`: reglas del contrato; `credenciales.py`: resolvedor de
  credenciales con caché; `provider.py`: proveedor `conector` del ejecutor
  (FNC-049); `noop.py`: tipo de prueba; `api_http.py`: tipo `api` (FNC-051)
  con `destino_seguro.py` (DNS e IP públicas) y `http_transporte.py` (HTTPS);
  `base_de_datos.py`: tipo `bd` (FNC-053) con `bd_sentencias.py`, `bd_motores.py`
  y `bd_configuracion.py`.
  `ssh.py`: tipo `ssh` (FNC-052) con `ssh_transporte.py` (paramiko).
  `scripts_*.py` y `cli.py`: conectores en código (FNC-224), declarados en
  `conectores/conectores.yaml` con un módulo Python por plataforma.
- `registrar(app)` corre en `create_app()`: registra el proveedor, los tipos `api`, `bd` y `ssh` y, solo en
  dev (`APP_ENV=development`) o pruebas (`TESTING`), el tipo `noop`.
"""
import os

from app.modules.connectors import (api_http, base_de_datos, bd_configuracion,
                                    noop, registry, scripts_catalogo, ssh)
from app.modules.connectors.credenciales import ENTORNO_DESARROLLO, VAR_ENTORNO
from app.modules.connectors.provider import ProveedorConector
from app.modules.provisioning.providers import registrar_proveedor
from app.modules.provisioning.tipos import PROVEEDOR_CONECTOR


def _dev_o_pruebas(app):
    entorno = (os.environ.get(VAR_ENTORNO) or '').strip().lower()
    return bool(app.config.get('TESTING')) or entorno == ENTORNO_DESARROLLO


def registrar(app):
    registrar_proveedor(PROVEEDOR_CONECTOR, ProveedorConector)
    registry.registrar_tipo(api_http.TIPO)
    registry.registrar_tipo(base_de_datos.TIPO)
    bd_configuracion.validar_al_arrancar()  # FNC-053: variables CONNECTOR_DB_*
    registry.registrar_tipo(ssh.TIPO)
    # FNC-224: un error del YAML o de un script no detiene el arranque; se
    # registra en el log y esa plataforma queda sin conector.
    scripts_catalogo.limpiar_catalogo()
    scripts_catalogo.obtener_catalogo()
    if _dev_o_pruebas(app):
        registry.registrar_tipo(noop.TIPO)
    else:
        registry.quitar_tipo(noop.TIPO.nombre)
