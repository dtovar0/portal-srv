"""`deploy/conectores_conf.sh` (FNC-229): crea el YAML real desde la plantilla
solo si no existe, con permisos 600, sin pisar uno existente."""
import getpass
import grp
import os
import stat
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / 'deploy'
SCRIPT = DEPLOY / 'conectores_conf.sh'
INSTALL = DEPLOY / 'install.sh'
PLANTILLA = 'zabbix:\n  credencial: {token: "<TOKEN_DE_API>"}\n'


@pytest.fixture
def prefijo(tmp_path):
    carpeta = tmp_path / 'portal' / 'conectores'
    carpeta.mkdir(parents=True)
    (carpeta / 'conectores.example.yaml').write_text(PLANTILLA)
    return tmp_path / 'portal'


def preparar(prefijo):
    grupo = grp.getgrgid(os.getgid()).gr_name
    return subprocess.run(
        ['bash', '-c', f'set -Eeuo pipefail; . "{SCRIPT}"; '
         'preparar_conectores_yaml "$1" "$2" "$3"', '_', str(prefijo),
         getpass.getuser(), grupo], capture_output=True, text=True, timeout=30)


def modo(ruta):
    return stat.S_IMODE(ruta.stat().st_mode)


def test_crea_el_archivo_real_con_600_desde_la_plantilla(prefijo):
    r = preparar(prefijo)
    real = prefijo / 'conectores' / 'conectores.yaml'
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == 'creado'
    assert real.read_text() == PLANTILLA and modo(real) == 0o600


def test_no_pisa_un_archivo_existente_ni_cambia_sus_permisos(prefijo):
    real = prefijo / 'conectores' / 'conectores.yaml'
    real.write_text('zabbix:\n  credencial: {token: "propio"}\n')
    real.chmod(0o640)
    r = preparar(prefijo)
    assert r.returncode == 0 and r.stdout.strip() == 'existente'
    assert 'propio' in real.read_text() and modo(real) == 0o640


def test_no_toca_un_enlace_simbolico(prefijo, tmp_path):
    destino = tmp_path / 'otro.yaml'
    destino.write_text('x: 1\n')
    (prefijo / 'conectores' / 'conectores.yaml').symlink_to(destino)
    r = preparar(prefijo)
    assert r.stdout.strip() == 'existente'
    assert destino.read_text() == 'x: 1\n'


def test_sin_plantilla_no_crea_nada(prefijo):
    (prefijo / 'conectores' / 'conectores.example.yaml').unlink()
    r = preparar(prefijo)
    assert r.returncode == 0 and r.stdout.strip() == 'sin-plantilla'
    assert not (prefijo / 'conectores' / 'conectores.yaml').exists()


def test_es_idempotente(prefijo):
    assert preparar(prefijo).stdout.strip() == 'creado'
    assert preparar(prefijo).stdout.strip() == 'existente'


def test_install_la_carga_y_la_llama_antes_de_entregar_datos():
    texto = INSTALL.read_text()
    assert '. "$PREFIX/deploy/conectores_conf.sh"' in texto
    llamada = texto.index('preparar_conectores_yaml "$PREFIX"')
    assert llamada < texto.index('entregar_datos_a_servicio "$PREFIX"')
    assert llamada > texto.index('. "$PREFIX/deploy/oidc.sh"')
