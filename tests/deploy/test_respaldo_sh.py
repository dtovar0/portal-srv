"""Respaldo y restauración (FNC-230): `utils/respaldar.sh` y `utils/restaurar.sh`.

Los scripts se copian a un prefijo temporal (con los módulos de deploy/ que
reutilizan) y corren con comandos falsos en un bin/ antepuesto al PATH:
`id -u` (root), `systemctl`, `journalctl`, `curl`, `sleep`, `chown`, `nginx`,
`mysqldump`, `mysql`, `pg_dump`, `pg_restore`, `psql`, `gpg` y `alembic`.
SQLite es real (API de backup de Python): ida y vuelta de verdad.
"""
import getpass
import hashlib
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tarfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
UTILS = ('respaldar.sh', 'restaurar.sh', 'respaldo_comun.sh')
MODULOS = ('nombre_despliegue.sh', 'motor_bd.sh', 'unidades.sh', 'actualizar.sh',
           'env_seguro.sh', 'propiedad.sh', 'puertos.sh')
NOMBRE = 'portal'
SECRETO = 'S3cr3t"con\\raros:y@'
PATRON = re.compile(r'^portal-respaldo-\d{8}T\d{6}Z\.tar\.gz(\.gpg)?$')

FALSOS = {
    'id': r'''#!/usr/bin/env bash
if [[ "$*" == "-u" ]]; then echo "${ID_FALSO:-0}"; exit 0; fi
if [[ "$*" == "-u root" ]]; then exec /usr/bin/id -u; fi
exec /usr/bin/id "$@"
''',
    'systemctl': r'''#!/usr/bin/env bash
echo "systemctl $*" >> "$REG"
orden="$1"; shift
case "$orden" in
    list-unit-files)
        for a in "$@"; do
            [[ "$a" == *.service && -e "$UNI/${a%.service}" ]] && echo "$a enabled"
        done; exit 0 ;;
    is-active) [[ "$1" == --quiet ]] && shift; [[ -e "$EST/$1" ]]; exit ;;
    stop)  for u in "$@"; do rm -f "$EST/$u"; done ;;
    start) for u in "$@"; do touch "$EST/$u"; done ;;
    show)
        [[ "$2" == User ]] && echo "$CUENTA_FALSA"
        [[ "$2" == ReadWritePaths ]] && echo "$LOGDIR_FALSO"
        exit 0 ;;
esac
exit 0
''',
    'journalctl': '#!/usr/bin/env bash\necho "journalctl $*" >> "$REG"\n',
    'curl': '#!/usr/bin/env bash\necho "curl $*" >> "$REG"\nprintf 200\n',
    'sleep': '#!/usr/bin/env bash\nexit 0\n',
    'chown': '#!/usr/bin/env bash\necho "chown $*" >> "$REG"\n',
    'nginx': '#!/usr/bin/env bash\necho "nginx $*" >> "$REG"\n',
    # Credenciales: solo por --defaults-extra-file (primera opción) y 600.
    'mysqldump': r'''#!/usr/bin/env bash
echo "mysqldump $*" >> "$ARGS"
f="${1#--defaults-extra-file=}"
[[ "$1" == --defaults-extra-file=* && "$(stat -c %a "$f")" == 600 ]] || exit 9
echo "$f" >> "$CREDS"
grep -q '^password=' "$f" || exit 8
[[ -n "${FALLA_DUMP:-}" ]] && { echo "-- a medias"; exit 1; }
echo "CREATE TABLE t (x int);"
echo "-- Dump completed on 2026-12-02"
''',
    # --version: MySQL o MariaDB (MYSQL_VERSION_FALSA); `--no-defaults OPCIÓN
    # --version` prueba si el cliente admite OPCIÓN (MYSQL_OPCIONES_FALSAS).
    'mysql': r'''#!/usr/bin/env bash
echo "mysql $*" >> "$ARGS"
version="${MYSQL_VERSION_FALSA:-mysql  Ver 8.0.46 for Linux on x86_64}"
[[ "$*" == --version ]] && { echo "$version"; exit 0; }
if [[ "$1" == --no-defaults && "$3" == --version ]]; then
    [[ " ${MYSQL_OPCIONES_FALSAS---skip-system-command --sandbox} " == *" $2 "* ]] \
        || { echo "mysql: [ERROR] unknown option '$2'." >&2; exit 2; }
    echo "$version"; exit 0
fi
f="${1#--defaults-extra-file=}"
[[ "$1" == --defaults-extra-file=* && "$(stat -c %a "$f")" == 600 ]] || exit 9
if [[ " $* " == *" -e "* ]]; then printf 't1\tBASE TABLE\nv1\tVIEW\n'; exit 0; fi
cat > "$CARGA"
''',
    'pg_dump': r'''#!/usr/bin/env bash
echo "pg_dump $*" >> "$ARGS"
[[ "$(stat -c %a "$PGPASSFILE")" == 600 ]] || exit 9
echo "$PGPASSFILE" >> "$CREDS"
for a in "$@"; do [[ "$a" == --file=* ]] && echo "PGDMP falso" > "${a#--file=}"; done
exit 0
''',
    'pg_restore': '#!/usr/bin/env bash\necho "pg_restore $*" >> "$ARGS"\n',
    'psql': '#!/usr/bin/env bash\necho "psql $*" >> "$ARGS"\n',
    # GPG falso: «cifra» anteponiendo una cabecera con la frase hasheada.
    'gpg': r'''#!/usr/bin/env bash
echo "gpg $*" >> "$ARGS"
frase="" salida="" modo="" entrada=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --passphrase-file) frase="$(sha256sum < "$2" | cut -c1-16)"; shift 2 ;;
        --output) salida="$2"; shift 2 ;;
        --homedir|--cipher-algo|--pinentry-mode) shift 2 ;;
        --symmetric) modo=c; shift ;;
        --decrypt) modo=d; shift ;;
        --*) shift ;;
        *) entrada="$1"; shift ;;
    esac
done
if [[ "$modo" == c ]]; then { echo "GPGFALSO $frase"; cat "$entrada"; } > "$salida"
else [[ "$(head -n 1 "$entrada")" == "GPGFALSO $frase" ]] || exit 2
     tail -n +2 "$entrada" > "$salida"; fi
''',
    'gpgconf': '#!/usr/bin/env bash\nexit 0\n',
}
ALEMBIC = '#!/usr/bin/env bash\necho "alembic $*" >> "$REG"\necho "0024 (head)"\n'


def _ejecutable(ruta, texto):
    ruta.write_text(texto)
    ruta.chmod(0o755)


def _bd(ruta, filas):
    con = sqlite3.connect(ruta)
    con.execute('CREATE TABLE IF NOT EXISTS t (x INTEGER)')
    con.execute('DELETE FROM t')
    con.executemany('INSERT INTO t VALUES (?)', [(f,) for f in filas])
    con.commit()
    con.close()


def _filas(ruta):
    con = sqlite3.connect(ruta)
    try:
        return [f[0] for f in con.execute('SELECT x FROM t ORDER BY x')]
    finally:
        con.close()


@pytest.fixture
def e(tmp_path):
    pre = tmp_path / NOMBRE
    (pre / 'utils').mkdir(parents=True)
    # El prefijo es de «root» (el usuario de la prueba) y sin escritura de grupo
    # ni de otros, como deja install.sh el código (umask 002 la daría).
    pre.chmod(0o755)
    (pre / 'deploy').mkdir()
    for n in UTILS:
        shutil.copy2(RAIZ / 'utils' / n, pre / 'utils' / n)
    for n in MODULOS:
        shutil.copy2(RAIZ / 'deploy' / n, pre / 'deploy' / n)
    (pre / '.env').write_text(f'APP_NAME={NOMBRE}\nAPP_ENV=development\nDB_ENGINE=sqlite\n'
                              f"DB_PASS='{SECRETO}'\nAPI_PORT=5001\n")
    (pre / '.env').chmod(0o640)
    (pre / 'conectores').mkdir()
    (pre / 'conectores').chmod(0o755)
    (pre / 'conectores' / 'conectores.yaml').write_text('zabbix: {credencial: {token: "x"}}\n')
    (pre / 'conectores' / 'conectores.yaml').chmod(0o600)
    (pre / 'conectores' / 'zabbix.py').write_text('def otorgar(ctx): pass\n')
    (pre / 'instance' / '__pycache__').mkdir(parents=True)
    (pre / 'instance' / '__pycache__' / 'x.pyc').write_text('basura')
    (pre / 'instance' / 'otro.txt').write_text('instancia')
    _bd(pre / 'instance' / 'nexus.db', [1, 2])
    (pre / 'uploads' / 'node_modules').mkdir(parents=True)
    (pre / 'uploads' / 'node_modules' / 'm.js').write_text('basura')
    (pre / 'uploads' / 'a.txt').write_text('original')
    (pre / 'venv' / 'bin').mkdir(parents=True)
    _ejecutable(pre / 'venv' / 'bin' / 'alembic', ALEMBIC)
    binf = tmp_path / 'bin'
    binf.mkdir()
    for n, t in FALSOS.items():
        _ejecutable(binf / n, t)
    etc_sd, etc_ng = tmp_path / 'systemd', tmp_path / 'nginx'
    etc_sd.mkdir()
    etc_ng.mkdir()
    etc_sd.chmod(0o755)
    etc_ng.chmod(0o755)
    (etc_sd / f'{NOMBRE}-backend.service').write_text('[Service]\nUser=x\n')
    (etc_ng / f'{NOMBRE}.conf').write_text('server {}\n')
    uni, est = tmp_path / 'uni', tmp_path / 'est'
    uni.mkdir()
    est.mkdir()
    for s in ('backend', 'worker', 'frontend'):
        (uni / f'{NOMBRE}-{s}').touch()
        (est / f'{NOMBRE}-{s}').touch()
    env = {**os.environ, 'PATH': f'{binf}:{os.environ["PATH"]}',
           'REG': str(tmp_path / 'reg.log'), 'ARGS': str(tmp_path / 'args.log'),
           'CREDS': str(tmp_path / 'creds.log'), 'CARGA': str(tmp_path / 'carga.sql'),
           'UNI': str(uni), 'EST': str(est), 'CUENTA_FALSA': getpass.getuser(),
           'LOGDIR_FALSO': str(tmp_path / 'log'),
           'SYSTEMD_DIR': str(etc_sd), 'NGINX_CONF_DIR': str(etc_ng)}
    env.pop('VIRTUAL_ENV', None)
    return {'pre': pre, 'tmp': tmp_path, 'env': env, 'dest': tmp_path / 'respaldos',
            'est': est, 'reg': tmp_path / 'reg.log', 'args': tmp_path / 'args.log',
            'bin': binf}


def correr(e, script, *args, entrada=None, **extra):
    return subprocess.run(['bash', str(e['pre'] / 'utils' / script), *args],
                          capture_output=True, text=True, timeout=60, input=entrada,
                          env={**e['env'], **extra})


def respaldar(e, *args, **extra):
    return correr(e, 'respaldar.sh', '--destino', str(e['dest']), *args, **extra)


def respaldos(e):
    return sorted(p for p in e['dest'].iterdir() if PATRON.match(p.name))


def _texto(ruta):
    return ruta.read_text() if ruta.exists() else ''


def modo(ruta):
    return stat.S_IMODE(ruta.stat().st_mode)


# --- respaldar.sh ----------------------------------------------------------------

def test_respaldo_sqlite_incluye_lo_importante_y_excluye_lo_demas(e):
    r = respaldar(e, '--sin-servicios')
    assert r.returncode == 0, r.stderr
    [archivo] = respaldos(e)
    with tarfile.open(archivo) as t:
        nombres = set(t.getnames())
        copia = e['tmp'] / 'copia.db'
        copia.write_bytes(t.extractfile('bd/sqlite.db').read())
    assert _filas(copia) == [1, 2]
    for n in ('MANIFIESTO', 'prefijo/.env', 'prefijo/conectores/conectores.yaml',
              'prefijo/conectores/zabbix.py', 'prefijo/instance/otro.txt',
              'prefijo/uploads/a.txt', f'sistema/nginx/{NOMBRE}.conf',
              f'sistema/systemd/{NOMBRE}-backend.service'):
        assert n in nombres, n
    for n in nombres:
        assert not re.search(r'node_modules|__pycache__|venv|\.pyc$|instance/nexus\.db', n), n
    # Sin --destino ni nada propio dentro; ningún temporal queda en el destino.
    assert [p.name for p in e['dest'].iterdir()] == [archivo.name]


def test_manifiesto_con_metadatos_y_sha256_de_cada_archivo(e):
    assert respaldar(e, '--sin-servicios').returncode == 0
    [archivo] = respaldos(e)
    with tarfile.open(archivo) as t:
        m = t.extractfile('MANIFIESTO').read().decode()
        cabecera, lista = m.split('archivos:\n')
        for clave in ('formato: 1', f'nombre: {NOMBRE}', 'motor_bd: sqlite',
                      'bd: bd/sqlite.db', 'alembic: 0024', 'git_commit: desconocido'):
            assert clave in cabecera, clave
        assert re.search(r'fecha_utc: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', cabecera)
        lineas = lista.strip().splitlines()
        regulares = {m.name for m in t.getmembers() if m.isreg()} - {'MANIFIESTO'}
        assert {l[66:] for l in lineas} == regulares
        for l in lineas:
            suma, ruta = l[:64], l[66:]
            assert hashlib.sha256(t.extractfile(ruta).read()).hexdigest() == suma, ruta


def test_permisos_700_del_destino_y_600_del_respaldo(e):
    e['dest'].mkdir(mode=0o755)
    e['dest'].chmod(0o755)
    assert respaldar(e, '--sin-servicios').returncode == 0
    assert modo(e['dest']) == 0o700
    [archivo] = respaldos(e)
    assert modo(archivo) == 0o600


def test_retencion_solo_borra_respaldos_propios_viejos(e):
    e['dest'].mkdir(mode=0o700)
    viejo = e['dest'] / f'{NOMBRE}-respaldo-20200101T000000Z.tar.gz'
    viejo_gpg = e['dest'] / f'{NOMBRE}-respaldo-20200101T000000Z.tar.gz.gpg'
    ajenos = [e['dest'] / 'otro-respaldo-20200101T000000Z.tar.gz',
              e['dest'] / f'{NOMBRE}-respaldo-20200101T000000Z.tar.gz.bak',
              e['dest'] / 'notas.txt']
    sub = e['dest'] / 'sub'
    sub.mkdir()
    ajenos.append(sub / f'{NOMBRE}-respaldo-20200101T000000Z.tar.gz')
    fuera = e['tmp'] / f'{NOMBRE}-respaldo-20200101T000000Z.tar.gz'
    ajenos.append(fuera)
    for p in (viejo, viejo_gpg, *ajenos):
        p.write_text('x')
    r = respaldar(e, '--sin-servicios', '--retener-dias', '14')
    assert r.returncode == 0, r.stderr
    assert not viejo.exists() and not viejo_gpg.exists()
    assert all(p.exists() for p in ajenos)
    assert len(respaldos(e)) == 1


def test_retencion_cero_no_borra(e):
    e['dest'].mkdir(mode=0o700)
    viejo = e['dest'] / f'{NOMBRE}-respaldo-20200101T000000Z.tar.gz'
    viejo.write_text('x')
    assert respaldar(e, '--sin-servicios', '--retener-dias', '0').returncode == 0
    assert viejo.exists()


def test_credenciales_mysql_por_archivo_600_nunca_en_argumentos_ni_salida(e):
    texto = (e['pre'] / '.env').read_text().replace('DB_ENGINE=sqlite', 'DB_ENGINE=mysql')
    (e['pre'] / '.env').write_text(texto + 'DB_USER=app\nDB_NAME=portal_bd\nDB_HOST=bd.ejemplo\n')
    r = respaldar(e, '--sin-servicios')
    assert r.returncode == 0, r.stderr
    args = _texto(e['args'])
    assert '--single-transaction' in args and '--routines' in args and '--triggers' in args
    assert SECRETO not in args and 'S3cr3t' not in args
    assert 'S3cr3t' not in r.stdout + r.stderr
    # El archivo de credenciales se borró al terminar.
    for ruta in _texto(e['tmp'] / 'creds.log').split():
        assert not Path(ruta).exists()
    [archivo] = respaldos(e)
    with tarfile.open(archivo) as t:
        assert 'bd/mysql.sql' in t.getnames()


def test_credenciales_postgresql_por_pgpassfile(e):
    texto = (e['pre'] / '.env').read_text().replace('DB_ENGINE=sqlite', 'DB_ENGINE=postgresql')
    (e['pre'] / '.env').write_text(texto + 'DB_USER=app\nDB_NAME=portal_bd\n')
    r = respaldar(e, '--sin-servicios')
    assert r.returncode == 0, r.stderr
    args = _texto(e['args'])
    assert '--format=custom' in args and 'S3cr3t' not in args
    assert 'S3cr3t' not in r.stdout + r.stderr
    for ruta in _texto(e['tmp'] / 'creds.log').split():
        assert not Path(ruta).exists()


def test_fallo_a_la_mitad_no_deja_respaldo_incompleto(e):
    texto = (e['pre'] / '.env').read_text().replace('DB_ENGINE=sqlite', 'DB_ENGINE=mysql')
    (e['pre'] / '.env').write_text(texto + 'DB_NAME=portal_bd\n')
    r = respaldar(e, '--sin-servicios', FALLA_DUMP='1')
    assert r.returncode == 1
    assert list(e['dest'].iterdir()) == []
    assert 'no quedó ningún archivo incompleto' in r.stderr


def test_por_omision_detiene_y_vuelve_a_arrancar_los_servicios(e):
    r = respaldar(e)
    assert r.returncode == 0, r.stderr
    reg = _texto(e['reg'])
    assert 'systemctl stop' in reg
    assert reg.index('systemctl stop') < reg.index('systemctl start')
    assert {p.name for p in e['est'].iterdir()} == {f'{NOMBRE}-{s}' for s in ('backend', 'worker', 'frontend')}


def test_sin_servicios_no_detiene_nada(e):
    assert respaldar(e, '--sin-servicios').returncode == 0
    assert 'systemctl stop' not in _texto(e['reg'])


def test_cifrado_con_frase_en_archivo_600(e):
    frase = e['tmp'] / 'frase'
    frase.write_text('frase larga de prueba\n')
    frase.chmod(0o600)
    r = respaldar(e, '--sin-servicios', '--cifrar', '--frase-archivo', str(frase))
    assert r.returncode == 0, r.stderr
    [archivo] = respaldos(e)
    assert archivo.name.endswith('.tar.gz.gpg') and modo(archivo) == 0o600
    assert '--cipher-algo AES256' in _texto(e['args'])
    assert 'frase larga' not in _texto(e['args'])
    # Fecha anterior: el previo (ahora también cifrado) puede caer en el mismo segundo.
    archivo = archivo.rename(archivo.with_name(f'{NOMBRE}-respaldo-20260101T000000Z.tar.gz.gpg'))
    # Ida y vuelta cifrada.
    _bd(e['pre'] / 'instance' / 'nexus.db', [9])
    r = correr(e, 'restaurar.sh', str(archivo), '--si', '--destino', str(e['dest']),
               '--frase-archivo', str(frase))
    assert r.returncode == 0, r.stderr
    assert _filas(e['pre'] / 'instance' / 'nexus.db') == [1, 2]


def test_frase_con_permisos_abiertos_o_por_falta_se_rechaza(e):
    frase = e['tmp'] / 'frase'
    frase.write_text('x')
    frase.chmod(0o644)
    assert respaldar(e, '--cifrar', '--frase-archivo', str(frase)).returncode == 3
    assert respaldar(e, '--cifrar').returncode == 2
    assert not e['dest'].exists() or respaldos(e) == []


def test_sin_root_no_hace_nada(e):
    r = respaldar(e, ID_FALSO='1000')
    assert r.returncode == 3 and 'root' in r.stderr
    assert not e['dest'].exists()


# --- restaurar.sh ------------------------------------------------------------------

def _respaldo(e):
    r = respaldar(e, '--sin-servicios')
    assert r.returncode == 0, r.stderr
    [archivo] = respaldos(e)
    # Fecha anterior: el respaldo previo de restaurar puede caer en el mismo segundo.
    antiguo = archivo.with_name(f'{NOMBRE}-respaldo-20260101T000000Z.tar.gz')
    archivo.rename(antiguo)
    return antiguo


def restaurar(e, archivo, *args, entrada=None, **extra):
    return correr(e, 'restaurar.sh', str(archivo), '--destino', str(e['dest']), *args,
                  entrada=entrada, **extra)


def test_restaurar_sqlite_ida_y_vuelta_con_respaldo_previo(e):
    archivo = _respaldo(e)
    _bd(e['pre'] / 'instance' / 'nexus.db', [7])
    (e['pre'] / 'uploads' / 'a.txt').write_text('cambiado')
    (e['pre'] / 'uploads' / 'nuevo.txt').write_text('nuevo')
    r = restaurar(e, archivo, '--si')
    assert r.returncode == 0, r.stdout + r.stderr
    assert _filas(e['pre'] / 'instance' / 'nexus.db') == [1, 2]
    assert (e['pre'] / 'uploads' / 'a.txt').read_text() == 'original'
    assert not (e['pre'] / 'uploads' / 'nuevo.txt').exists()
    assert (e['pre'] / 'instance' / 'otro.txt').read_text() == 'instancia'
    assert modo(e['pre'] / '.env') == 0o640
    assert modo(e['pre'] / 'conectores' / 'conectores.yaml') == 0o600
    # Respaldo previo con el estado de antes (la fila 7).
    previos = [p for p in respaldos(e) if p != archivo]
    assert len(previos) == 1
    with tarfile.open(previos[0]) as t:
        copia = e['tmp'] / 'previo.db'
        copia.write_bytes(t.extractfile('bd/sqlite.db').read())
    assert _filas(copia) == [7]
    reg = _texto(e['reg'])
    orden = [reg.index(x) for x in ('systemctl stop', 'alembic upgrade head', 'systemctl start')]
    assert orden == sorted(orden)
    assert f'chown -R -h {getpass.getuser()}:' in reg
    assert 'curl' in reg and 'localhost:5001' in reg
    # Sin --con-sistema no toca nginx ni unidades.
    assert 'daemon-reload' not in reg
    assert not list(e['pre'].glob('.restaura*'))


def test_restaurar_rechaza_un_archivo_alterado(e):
    archivo = _respaldo(e)
    x = e['tmp'] / 'x'
    with tarfile.open(archivo) as t:
        t.extractall(x)
    (x / 'prefijo' / 'uploads' / 'a.txt').write_text('alterado')
    alterado = e['dest'] / f'{NOMBRE}-respaldo-20990101T000000Z.tar.gz'
    with tarfile.open(alterado, 'w:gz') as t:
        for n in ('MANIFIESTO', 'bd', 'prefijo', 'sistema'):
            t.add(x / n, arcname=n)
    alterado.chmod(0o600)
    r = restaurar(e, alterado, '--si')
    assert r.returncode == 4, r.stderr
    assert 'SHA-256' in r.stderr
    # Las sumas detectan daño, no alteración: el mensaje no promete más.
    assert 'alterado' not in r.stderr and 'dañado' in r.stderr
    assert 'systemctl stop' not in _texto(e['reg'])
    assert len(respaldos(e)) == 2     # no hubo respaldo previo


def test_restaurar_rechaza_un_archivo_de_mas_o_un_enlace(e):
    archivo = _respaldo(e)
    x = e['tmp'] / 'x'
    with tarfile.open(archivo) as t:
        t.extractall(x)
    (x / 'prefijo' / 'intruso.txt').write_text('x')
    de_mas = e['tmp'] / 'de-mas.tar.gz'
    with tarfile.open(de_mas, 'w:gz') as t:
        for n in ('MANIFIESTO', 'bd', 'prefijo'):
            t.add(x / n, arcname=n)
    de_mas.chmod(0o600)
    assert restaurar(e, de_mas, '--si').returncode == 4
    (x / 'prefijo' / 'intruso.txt').unlink()
    (x / 'prefijo' / 'enlace').symlink_to('/etc/passwd')
    con_enlace = e['tmp'] / 'enlace.tar.gz'
    with tarfile.open(con_enlace, 'w:gz') as t:
        for n in ('MANIFIESTO', 'bd', 'prefijo'):
            t.add(x / n, arcname=n)
    con_enlace.chmod(0o600)
    r = restaurar(e, con_enlace, '--si')
    assert r.returncode == 4 and 'no admitido' in r.stderr


def test_restaurar_pide_confirmacion_escrita(e):
    archivo = _respaldo(e)
    _bd(e['pre'] / 'instance' / 'nexus.db', [7])
    r = restaurar(e, archivo, entrada='no\n')
    assert r.returncode == 5
    assert _filas(e['pre'] / 'instance' / 'nexus.db') == [7]
    assert 'systemctl stop' not in _texto(e['reg'])
    r = restaurar(e, archivo, entrada=f'{NOMBRE}\n')
    assert r.returncode == 0, r.stderr
    assert _filas(e['pre'] / 'instance' / 'nexus.db') == [1, 2]


def test_restaurar_se_niega_con_otro_motor(e):
    archivo = _respaldo(e)
    texto = (e['pre'] / '.env').read_text().replace('DB_ENGINE=sqlite', 'DB_ENGINE=mysql')
    (e['pre'] / '.env').write_text(texto)
    r = restaurar(e, archivo, '--si')
    assert r.returncode == 6
    assert 'sqlite' in r.stderr and 'mysql' in r.stderr
    assert 'systemctl stop' not in _texto(e['reg'])


def test_restaurar_mysql_vacia_y_carga_sin_credenciales_en_argumentos(e):
    texto = (e['pre'] / '.env').read_text().replace('DB_ENGINE=sqlite', 'DB_ENGINE=mysql')
    (e['pre'] / '.env').write_text(texto + 'DB_USER=app\nDB_NAME=portal_bd\n')
    archivo = _respaldo(e)
    r = restaurar(e, archivo, '--si', '--solo-bd')
    assert r.returncode == 0, r.stderr
    carga = _texto(e['tmp'] / 'carga.sql')
    assert 'DROP TABLE IF EXISTS `t1`;' in carga and 'DROP VIEW IF EXISTS `v1`;' in carga
    assert carga.index('DROP TABLE') < carga.index('CREATE TABLE t')
    assert 'S3cr3t' not in _texto(e['args']) and 'S3cr3t' not in r.stdout + r.stderr
    assert (e['pre'] / 'uploads' / 'a.txt').read_text() == 'original'


def test_restaurar_falla_el_previo_y_rearranca_sin_tocar_nada(e):
    archivo = _respaldo(e)
    _bd(e['pre'] / 'instance' / 'nexus.db', [7])
    # respaldar.sh falla: el respaldo previo no se completa.
    (e['pre'] / 'utils' / 'respaldar.sh').write_text('#!/usr/bin/env bash\nexit 1\n')
    r = restaurar(e, archivo, '--si')
    assert r.returncode == 1
    assert _filas(e['pre'] / 'instance' / 'nexus.db') == [7]
    assert 'No se restauró nada' in r.stderr
    assert len(list(e['est'].iterdir())) == 3


# --- Auditoría de seguridad (FNC-230) ---------------------------------------------

ATACANTE = r'''#!/usr/bin/env bash
echo "NOMBRE $*" >> "$REG"
destino="${!#}"
case "$destino" in
    INSTANCIA/*)
        if [[ -L "$destino" || ! -d "$destino" ]]; then
            rm -f -- "$destino"; ln -s VICTIMA "$destino"
        fi ;;
esac
exec REAL "$@"
'''


def _atacante(e, victima):
    """cp y chmod falsos que, antes de actuar, cambian su destino dentro de
    instance/ (carpeta de la cuenta de servicio) por un enlace a VICTIMA: la
    carrera que podría ganar un proceso de la cuenta mientras root restaura."""
    for nombre in ('cp', 'chmod'):
        texto = (ATACANTE.replace('NOMBRE', nombre)
                 .replace('INSTANCIA', str(e['pre'] / 'instance'))
                 .replace('VICTIMA', str(victima))
                 .replace('REAL', shutil.which(nombre)))
        _ejecutable(e['bin'] / nombre, texto)


def test_restaurar_sqlite_no_escribe_ni_cambia_dueno_a_traves_de_un_enlace(e):
    archivo = _respaldo(e)
    victima = e['tmp'] / 'shadow'
    victima.write_text('contenido de root\n')
    victima.chmod(0o640)
    _atacante(e, victima)
    _bd(e['pre'] / 'instance' / 'nexus.db', [7])
    r = restaurar(e, archivo, '--si')
    assert victima.read_text() == 'contenido de root\n'
    assert modo(victima) == 0o640
    # Ningún cp, chmod ni chown de root apunta a algo dentro de instance/.
    instancia = f"{e['pre']}/instance/"
    for linea in _texto(e['reg']).splitlines():
        if linea.split(' ', 1)[0] in ('cp', 'chmod', 'chown'):
            assert instancia not in linea, linea
    assert r.returncode == 0, r.stdout + r.stderr
    assert _filas(e['pre'] / 'instance' / 'nexus.db') == [1, 2]
    assert not (e['pre'] / 'instance' / 'nexus.db').is_symlink()


def test_restaurar_rechaza_un_enlace_que_apunta_fuera(e):
    archivo = _respaldo(e)
    x = e['tmp'] / 'x'
    with tarfile.open(archivo) as t:
        t.extractall(x)
    (x / 'prefijo' / '.env').unlink()
    m = tarfile.TarInfo('prefijo/.env')
    m.type = tarfile.SYMTYPE
    m.linkname = '../../../../etc/hostname'
    malo = e['dest'] / 'enlace-env.tar.gz'
    with tarfile.open(malo, 'w:gz') as t:
        for n in ('MANIFIESTO', 'bd', 'prefijo'):
            t.add(x / n, arcname=n)
        t.addfile(m)
    malo.chmod(0o600)
    antes = (e['pre'] / '.env').read_text()
    r = restaurar(e, malo, '--si')
    assert r.returncode == 4 and 'no admitido' in r.stderr
    assert (e['pre'] / '.env').read_text() == antes
    assert not (e['pre'] / '.env').is_symlink()
    assert 'systemctl stop' not in _texto(e['reg'])


def test_restaurar_rechaza_un_archivo_con_escritura_ajena_salvo_opcion(e):
    archivo = _respaldo(e)
    archivo.chmod(0o664)
    r = restaurar(e, archivo, '--si')
    assert r.returncode == 3 and '--permitir-archivo-ajeno' in r.stderr
    assert 'systemctl stop' not in _texto(e['reg'])
    archivo.chmod(0o600)
    e['dest'].chmod(0o777)
    r = restaurar(e, archivo, '--si')
    assert r.returncode == 3, r.stderr
    e['dest'].chmod(0o700)
    archivo.chmod(0o664)
    r = restaurar(e, archivo, '--si', '--permitir-archivo-ajeno')
    assert r.returncode == 0, r.stderr
    assert 'AVISO' in r.stdout + r.stderr


def test_restaurar_mysql_sin_comandos_del_sistema(e):
    texto = (e['pre'] / '.env').read_text().replace('DB_ENGINE=sqlite', 'DB_ENGINE=mysql')
    (e['pre'] / '.env').write_text(texto + 'DB_USER=app\nDB_NAME=portal_bd\n')
    archivo = _respaldo(e)

    def carga():
        lineas = [l for l in _texto(e['args']).splitlines()
                  if l.startswith('mysql --defaults-extra-file') and ' -e ' not in l]
        return lineas[-1] if lineas else ''

    def sin_previos():
        # Dos restauraciones seguidas: el previo de la segunda puede caer en el
        # mismo segundo que el de la primera.
        for p in respaldos(e):
            if p != archivo:
                p.unlink()

    r = restaurar(e, archivo, '--si', '--solo-bd')
    assert r.returncode == 0, r.stderr
    assert '--skip-system-command' in carga()
    sin_previos()
    r = restaurar(e, archivo, '--si', '--solo-bd',
                  MYSQL_VERSION_FALSA='mysql from 11.4.2-MariaDB, client 15.2')
    assert r.returncode == 0, r.stderr
    assert '--sandbox' in carga()
    # Un cliente que no admite la opción: requisito; no se detiene ni carga nada.
    (e['tmp'] / 'carga.sql').unlink()
    e['reg'].unlink(missing_ok=True)
    r = restaurar(e, archivo, '--si', '--solo-bd', MYSQL_OPCIONES_FALSAS='')
    assert r.returncode == 3
    assert 'skip-system-command' in r.stderr
    assert not (e['tmp'] / 'carga.sql').exists()
    assert 'systemctl stop' not in _texto(e['reg'])


@pytest.mark.parametrize('destino', ['/', '/var', '/var/backups/', '/etc', '/opt', '/home', '/root'])
def test_destino_de_sistema_se_rechaza(e, destino):
    r = correr(e, 'respaldar.sh', '--sin-servicios', '--destino', destino)
    assert r.returncode == 3 and 'carpeta del sistema' in r.stderr


def test_restaurar_con_frase_cifra_el_previo_y_la_vuelta_atras_lleva_las_opciones(e):
    archivo = _respaldo(e)
    frase = e['tmp'] / 'frase'
    frase.write_text('frase larga de prueba\n')
    frase.chmod(0o600)
    # Sin alembic falla a mitad (fase «restaurando»): hay que volver atrás.
    (e['pre'] / 'venv' / 'bin' / 'alembic').unlink()
    r = restaurar(e, archivo, '--si', '--con-sistema', '--frase-archivo', str(frase))
    assert r.returncode == 1
    previos = [p for p in e['dest'].iterdir() if PATRON.match(p.name) and p != archivo]
    assert len(previos) == 1 and previos[0].name.endswith('.tar.gz.gpg'), previos
    assert '--con-sistema' in r.stderr and f'--frase-archivo {frase}' in r.stderr
    assert str(previos[0]) in r.stderr


# --- Scripts -----------------------------------------------------------------

def test_scripts_ejecutables_y_sintaxis():
    for n in ('respaldar.sh', 'restaurar.sh'):
        assert os.access(RAIZ / 'utils' / n, os.X_OK)
    for n in UTILS:
        assert subprocess.run(['bash', '-n', str(RAIZ / 'utils' / n)]).returncode == 0

