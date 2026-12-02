"""Los scripts de `conectores/` no abren conexiones por su cuenta (FNC-224).

Revisa el código de cada `conectores/*.py` del repositorio con la misma
función que usa el cargador: imports de red, procesos y archivos prohibidos.
"""
import ast

import pytest

from app.modules.connectors.scripts_cargador import revisar_codigo
from tests.connectors.scripts_apoyo import RAIZ

SCRIPTS = sorted((RAIZ / 'conectores').glob('*.py'))
PROHIBIDOS = {'socket', 'subprocess', 'requests', 'urllib', 'http', 'ssl',
              'os', 'sys', 'asyncio', 'paramiko', 'pexpect', 'importlib',
              'ctypes', 'shutil', 'pathlib', 'multiprocessing', 'threading'}


def test_hay_scripts_que_revisar():
    assert SCRIPTS


@pytest.mark.parametrize('ruta', SCRIPTS, ids=lambda r: r.name)
def test_los_scripts_del_repositorio_cumplen_las_reglas(ruta):
    assert revisar_codigo(ruta.read_text(encoding='utf-8')) == []


@pytest.mark.parametrize('ruta', SCRIPTS, ids=lambda r: r.name)
def test_ningun_script_importa_red_ni_procesos(ruta):
    importados = set()
    for nodo in ast.walk(ast.parse(ruta.read_text(encoding='utf-8'))):
        if isinstance(nodo, ast.Import):
            importados |= {a.name.split('.')[0] for a in nodo.names}
        elif isinstance(nodo, ast.ImportFrom):
            importados.add((nodo.module or '').split('.')[0])
    assert importados.isdisjoint(PROHIBIDOS)
