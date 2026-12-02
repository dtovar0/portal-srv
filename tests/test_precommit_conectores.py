"""El YAML real de los conectores no se versiona (FNC-229).

`conectores/conectores.yaml` lleva credenciales: está en `.gitignore` y el
pre-commit del proyecto rechaza un commit que lo agregue. La plantilla
`conectores/conectores.example.yaml` sí se versiona.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts' / 'lineamientos'))
from reglas import es_archivo_secreto  # noqa: E402

ENTORNO_GIT = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull,
               'GIT_CONFIG_SYSTEM': os.devnull,
               'GIT_AUTHOR_NAME': 'p', 'GIT_AUTHOR_EMAIL': 'p@pruebas.local',
               'GIT_COMMITTER_NAME': 'p', 'GIT_COMMITTER_EMAIL': 'p@pruebas.local'}


def git(carpeta, *args):
    return subprocess.run(['git', *args], cwd=carpeta, env=ENTORNO_GIT,
                          capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize('ruta', ['conectores/conectores.yaml',
                                  './conectores/conectores.yaml',
                                  'a/b/conectores/conectores.yaml',
                                  'conectores/conectores.yaml.bak',
                                  'conectores/conectores.yml'])
def test_el_yaml_real_es_un_archivo_secreto(ruta):
    assert es_archivo_secreto(ruta)


@pytest.mark.parametrize('ruta', ['conectores/conectores.example.yaml',
                                  'conectores/GUIA.md',
                                  'conectores/zabbix.py',
                                  'otra/conectores.yaml'])
def test_la_plantilla_y_lo_demas_no_lo_son(ruta):
    assert not es_archivo_secreto(ruta)


@pytest.fixture
def repo(tmp_path):
    raiz = tmp_path / 'proyecto'
    (raiz / 'docs' / 'planeacion').mkdir(parents=True)
    (raiz / 'docs' / 'planeacion' / 'TABLERO.md').write_text('x\n')
    (raiz / 'conectores').mkdir()
    shutil.copytree(RAIZ / 'scripts' / 'lineamientos',
                    raiz / 'scripts' / 'lineamientos',
                    ignore=shutil.ignore_patterns('__pycache__'))
    assert git(raiz, 'init', '-b', 'develop').returncode == 0
    git(raiz, 'add', 'docs')
    assert git(raiz, 'commit', '-m', 'base').returncode == 0
    assert git(raiz, 'checkout', '-b', 'fnc/FNC-999-prueba').returncode == 0
    return raiz


def precommit(raiz):
    return subprocess.run(
        [sys.executable, str(raiz / 'scripts' / 'lineamientos' / 'precommit.py')],
        cwd=raiz, env=ENTORNO_GIT, capture_output=True, text=True, timeout=30)


def test_el_precommit_rechaza_agregar_el_yaml_real(repo):
    (repo / 'conectores' / 'conectores.yaml').write_text(
        'zabbix:\n  credencial: {token: "valor"}\n')
    git(repo, 'add', '-f', 'conectores/conectores.yaml')
    r = precommit(repo)
    assert r.returncode == 1
    assert 'conectores/conectores.yaml' in r.stderr
    assert 'valor' not in r.stderr


def test_el_precommit_acepta_la_plantilla(repo):
    shutil.copy(RAIZ / 'conectores' / 'conectores.example.yaml',
                repo / 'conectores' / 'conectores.example.yaml')
    git(repo, 'add', 'conectores/conectores.example.yaml')
    r = precommit(repo)
    assert r.returncode == 0, r.stderr


def test_el_yaml_real_esta_en_gitignore_y_la_plantilla_no():
    if shutil.which('git') is None or not (RAIZ / '.git').exists():
        pytest.skip('sin repositorio git')
    ignorado = git(RAIZ, 'check-ignore', 'conectores/conectores.yaml')
    assert ignorado.returncode == 0
    assert git(RAIZ, 'check-ignore',
               'conectores/conectores.example.yaml').returncode == 1
