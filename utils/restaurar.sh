#!/usr/bin/env bash
#
# Restauración de un respaldo de utils/respaldar.sh (FNC-230).
#
#   sudo utils/restaurar.sh ARCHIVO [--si] [--solo-bd | --solo-archivos]
#                           [--con-sistema] [--frase-archivo ARCHIVO]
#                           [--destino DIR] [--name NOMBRE] [--user CUENTA]
#                           [--permitir-archivo-ajeno]
#
# En este orden:
#   1. verifica el archivo: debe ser de root, igual que su carpeta, y sin
#      escritura de grupo ni de otros (--permitir-archivo-ajeno lo acepta con
#      un aviso); lo copia a una carpeta de trabajo de root y solo usa esa
#      copia: descifra si es .gpg (--frase-archivo, 600), solo admite archivos
#      y carpetas con rutas seguras, y comprueba el MANIFIESTO y el SHA-256 de
#      cada archivo; si algo no coincide, no toca nada. Las sumas detectan
#      daño accidental, no alteraciones: solo el cifrado (--cifrar al
#      respaldar) protege frente a quien no tiene la frase
#   2. si el respaldo es de otro motor de BD que el del .env actual, se niega
#   3. muestra qué va a restaurar y pide escribir el nombre del despliegue
#      (--si lo omite, para automatizar)
#   4. detiene frontend, worker y backend
#   5. respalda el estado actual con utils/respaldar.sh (sin retención;
#      cifrado si se pasó --frase-archivo); si falla, vuelve a arrancar los
#      servicios sin haber tocado nada
#   6. restaura la BD en la BD del .env ACTUAL (MySQL: vacía sus tablas y
#      carga el volcado con el cliente sin comandos del sistema; PostgreSQL:
#      borra los objetos del usuario en public y pg_restore --clean
#      --if-exists; SQLite: reemplaza instance/nexus.db)
#   7. restaura .env, conectores/conectores.yaml, conectores/*.py, instance/,
#      uploads/ y storage/ con su dueño y permisos. Root no crea ni cambia
#      nada dentro de carpetas de la cuenta de servicio: cada archivo o
#      carpeta se prepara con su dueño y modo en una carpeta de root del
#      prefijo y entra con un rename
#   8. con --con-sistema, instala también el .conf de nginx y las unidades
#      systemd del respaldo (sin ella no se tocan: install.sh las genera)
#   9. alembic upgrade head (el respaldo puede ser de una versión anterior)
#  10. arranca los servicios y comprueba que queden activos y que el backend
#      responda (como deploy/actualizar.sh)
#
# --solo-bd / --solo-archivos limitan el paso 6 o el 7 (con --solo-archivos no
# se migra). --destino es donde queda el respaldo previo (por omisión
# /var/backups/<nombre>). --user fija la cuenta de servicio si no hay unidad
# <nombre>-backend de la que leerla. El prefijo debe ser de root y sin
# escritura de grupo ni de otros (como lo deja install.sh).
#
# Códigos de salida: 0 bien; 1 falló (ver el mensaje: dice cómo volver al
# estado previo); 2 opción no válida; 3 falta un requisito; 4 el respaldo no
# pasa la verificación; 5 cancelado; 6 el respaldo es de otro motor de BD.

set -Eeuo pipefail
umask 077

# shellcheck source=utils/respaldo_comun.sh
. "$(dirname "$(realpath "${BASH_SOURCE[0]}")")/respaldo_comun.sh"
# shellcheck source=deploy/env_seguro.sh
. "$RESPALDO_PREFIJO/deploy/env_seguro.sh"
# shellcheck source=deploy/propiedad.sh
. "$RESPALDO_PREFIJO/deploy/propiedad.sh"
# shellcheck source=deploy/puertos.sh
. "$RESPALDO_PREFIJO/deploy/puertos.sh"

ARCHIVO=""
SI=0
SOLO_BD=0
SOLO_ARCHIVOS=0
CON_SISTEMA=0
FRASE_ARCHIVO=""
DESTINO=""
NOMBRE_OPCION=""
CUENTA_OPCION=""
PERMITIR_AJENO=0

uso() { sed -n '2,/^$/p' "$0"; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --si)             SI=1; shift ;;
        --solo-bd)        SOLO_BD=1; shift ;;
        --solo-archivos)  SOLO_ARCHIVOS=1; shift ;;
        --con-sistema)    CON_SISTEMA=1; shift ;;
        --permitir-archivo-ajeno) PERMITIR_AJENO=1; shift ;;
        --frase-archivo)  FRASE_ARCHIVO="${2:-}"; shift 2 || { uso >&2; exit "$RESPALDO_ERR_USO"; } ;;
        --destino)        DESTINO="${2:-}"; shift 2 || { uso >&2; exit "$RESPALDO_ERR_USO"; } ;;
        --name)           NOMBRE_OPCION="${2:-}"; shift 2 || { uso >&2; exit "$RESPALDO_ERR_USO"; } ;;
        --user)           CUENTA_OPCION="${2:-}"; shift 2 || { uso >&2; exit "$RESPALDO_ERR_USO"; } ;;
        -h|--help)        uso; exit "$RESPALDO_OK" ;;
        -*) _resp_error "opción desconocida: $1 (ver --help)"; exit "$RESPALDO_ERR_USO" ;;
        *)
            [[ -z "$ARCHIVO" ]] || { _resp_error "solo se restaura un archivo"; exit "$RESPALDO_ERR_USO"; }
            ARCHIVO="$1"; shift ;;
    esac
done
[[ -n "$ARCHIVO" ]] || { _resp_error "falta el archivo del respaldo (ver --help)"; exit "$RESPALDO_ERR_USO"; }
if (( SOLO_BD && SOLO_ARCHIVOS )); then
    _resp_error "--solo-bd y --solo-archivos no se combinan"; exit "$RESPALDO_ERR_USO"
fi
RESTAURAR_BD=$(( ! SOLO_ARCHIVOS ))
RESTAURAR_ARCHIVOS=$(( ! SOLO_BD ))

respaldo_exigir_root || exit "$RESPALDO_ERR_REQUISITO"
PREFIJO="$RESPALDO_PREFIJO"
ENV="$PREFIJO/.env"
if [[ -L "$ENV" ]]; then
    _resp_error "$ENV es un enlace simbólico; debe ser un archivo regular"; exit "$RESPALDO_ERR_REQUISITO"
fi
if [[ ! -f "$ENV" ]] && (( RESTAURAR_BD )); then
    _resp_error "falta $ENV: la BD se restaura en la del .env actual (o usar --solo-archivos)"
    exit "$RESPALDO_ERR_REQUISITO"
fi
MOTOR_ACTUAL=""
if [[ -f "$ENV" ]]; then
    MOTOR_ACTUAL="$(respaldo_motor)" || exit "$RESPALDO_ERR_REQUISITO"
fi
NOMBRE="$(respaldo_nombre "$NOMBRE_OPCION")" || exit "$RESPALDO_ERR_USO"
: "${DESTINO:=$RESPALDO_DESTINO_BASE/$NOMBRE}"

if [[ -L "$ARCHIVO" || ! -f "$ARCHIVO" ]]; then
    _resp_error "$ARCHIVO no existe o no es un archivo regular"; exit "$RESPALDO_ERR_REQUISITO"
fi
ARCHIVO="$(realpath -- "$ARCHIVO")"
# Sin cifrar, el respaldo no está autenticado: quien pueda escribir el archivo
# o su carpeta podría cambiarlo por uno falsificado (un .env, unidades o un
# volcado a su gusto) que root restauraría.
if ! respaldo_de_root "$ARCHIVO" || ! respaldo_de_root "$(dirname -- "$ARCHIVO")"; then
    if (( PERMITIR_AJENO )); then
        printf 'AVISO: %s o su carpeta no son de root o tienen escritura de grupo u otros; se restaura igual (--permitir-archivo-ajeno): confirmar que nadie más pudo cambiarlo\n' "$ARCHIVO" >&2
    else
        _resp_error "$ARCHIVO o su carpeta no son de root o tienen escritura de grupo u otros: alguien más pudo cambiarlo. Moverlo a una carpeta de root (chown root; chmod go-w) o, si se confía en su origen, usar --permitir-archivo-ajeno"
        exit "$RESPALDO_ERR_REQUISITO"
    fi
fi
CIFRADO=0
[[ "$ARCHIVO" == *.gpg ]] && CIFRADO=1
if (( CIFRADO )) && [[ -z "$FRASE_ARCHIVO" ]]; then
    _resp_error "el respaldo está cifrado: indicar --frase-archivo ARCHIVO"; exit "$RESPALDO_ERR_USO"
fi
# Con frase, también el respaldo previo del estado actual sale cifrado.
if [[ -n "$FRASE_ARCHIVO" ]]; then
    respaldo_exigir_frase "$FRASE_ARCHIVO" || exit "$RESPALDO_ERR_REQUISITO"
fi
PY="$(respaldo_python)" || exit "$RESPALDO_ERR_REQUISITO"
for h in tar gzip sha256sum find; do
    command -v "$h" >/dev/null 2>&1 || { _resp_error "falta la herramienta '$h'"; exit "$RESPALDO_ERR_REQUISITO"; }
done
respaldo_preparar_destino "$DESTINO" || exit "$RESPALDO_ERR_REQUISITO"
DESTINO="$(realpath -- "$DESTINO")"

# --- Salida: limpieza y estado -------------------------------------------------
FASE=""            # verificando | detenidos | restaurando | arrancando | terminado
DETENIDAS=()
PREVIO=""
# Opciones que necesita la orden de vuelta atrás con el respaldo previo.
VOLVER_OPCIONES=""
(( CON_SISTEMA )) && VOLVER_OPCIONES+=" --con-sistema"
[[ -n "$FRASE_ARCHIVO" ]] && VOLVER_OPCIONES+=" --frase-archivo $FRASE_ARCHIVO"
al_salir() {
    local codigo=$?
    trap - EXIT
    set +e
    if [[ -n "${GNUPG_DIR:-}" && -d "${GNUPG_DIR:-}" ]]; then
        gpgconf --homedir "$GNUPG_DIR" --kill gpg-agent >/dev/null 2>&1
    fi
    respaldo_limpiar
    if (( codigo != 0 )); then
        case "$FASE" in
            detenidos)
                printf '\nNo se restauró nada. Se vuelven a arrancar los servicios.\n' >&2
                (( ${#DETENIDAS[@]} )) && actualizar_arrancar "${DETENIDAS[@]}" >&2 ;;
            restaurando)
                printf '\nLa restauración quedó A MEDIAS y los servicios DETENIDOS.\nVolver al estado anterior con el respaldo previo:\n  sudo %s %s --si%s\n' \
                    "$PREFIJO/utils/restaurar.sh" "$PREVIO" "$VOLVER_OPCIONES" >&2 ;;
            arrancando)
                printf '\nLa restauración se aplicó pero algún servicio no quedó en marcha (ver\narriba). Estado anterior en: %s\n' "$PREVIO" >&2 ;;
        esac
        case "$codigo" in 2|3|4|5|6) ;; *) codigo=$RESPALDO_ERR_FALLO ;; esac
    fi
    exit "$codigo"
}
trap al_salir EXIT

FASE=verificando
TRABAJO="$(mktemp -d "$DESTINO/.restaurar.XXXXXX")"
RESPALDO_TEMPORALES+=("$TRABAJO")
X="$TRABAJO/x"
mkdir -m 700 "$X"

# --- 1. Verificar -----------------------------------------------------------
_resp_paso "Verificar $(basename -- "$ARCHIVO")"
# Todo se hace sobre una copia en la carpeta de trabajo de root: lo que se
# valida es exactamente lo que se extrae, aunque el original cambie después.
TARGZ="$TRABAJO/respaldo.tar.gz"
if (( CIFRADO )); then
    cp -- "$ARCHIVO" "$TRABAJO/respaldo.gpg"
    GNUPG_DIR="$TRABAJO/gnupg"
    mkdir -m 700 "$GNUPG_DIR"
    if ! gpg --homedir "$GNUPG_DIR" --batch --yes --quiet --pinentry-mode loopback \
            --passphrase-file "$FRASE_ARCHIVO" --decrypt --output "$TARGZ" "$TRABAJO/respaldo.gpg"; then
        _resp_error "no se pudo descifrar (frase incorrecta o archivo alterado)"; exit "$RESPALDO_ERR_VERIFICACION"
    fi
    _resp_nota "descifrado"
else
    cp -- "$ARCHIVO" "$TARGZ"
fi
# Solo archivos y carpetas, con rutas relativas sin '..' y bajo las partes
# conocidas: un archivo alterado no escribe fuera ni deja enlaces.
if ! "$PY" -I - "$TARGZ" <<'PYEOF'
import sys, tarfile
PARTES = {'MANIFIESTO', 'bd', 'prefijo', 'sistema'}
try:
    with tarfile.open(sys.argv[1], 'r:gz') as t:
        for m in t:
            n = m.name
            p = n.split('/')
            if (not n or n.startswith('/') or '..' in p or p[0] not in PARTES
                    or any(ord(c) < 32 or c == '\\' for c in n)
                    or not (m.isreg() or m.isdir())):
                sys.exit(f'miembro no admitido en el respaldo: {n!r}')
except (tarfile.TarError, OSError, EOFError) as e:
    sys.exit(f'el archivo no es un respaldo legible ({e.__class__.__name__})')
PYEOF
then
    exit "$RESPALDO_ERR_VERIFICACION"
fi
tar -C "$X" --no-same-owner -xzf "$TARGZ"
# Segunda barrera: tras extraer, nada que no sea archivo regular o carpeta.
raro="$(find "$X" ! -type f ! -type d -print -quit)"
if [[ -n "$raro" ]]; then
    _resp_error "miembro no admitido en el respaldo (no es archivo ni carpeta): ${raro#"$X"/}"
    exit "$RESPALDO_ERR_VERIFICACION"
fi
M="$X/MANIFIESTO"
[[ -f "$M" ]] || { _resp_error "el respaldo no tiene MANIFIESTO"; exit "$RESPALDO_ERR_VERIFICACION"; }
manifiesto() { sed -n '/^archivos:$/q; s/^'"$1"': //p' "$M" | head -n 1; }
[[ "$(manifiesto formato)" == "$RESPALDO_FORMATO" ]] \
    || { _resp_error "formato de MANIFIESTO desconocido"; exit "$RESPALDO_ERR_VERIFICACION"; }
sed -n '/^archivos:$/,$p' "$M" | tail -n +2 > "$TRABAJO/sumas"
if grep -qvE '^[0-9a-f]{64}  [^ ].*$' "$TRABAJO/sumas"; then
    _resp_error "MANIFIESTO con líneas de sumas no válidas"; exit "$RESPALDO_ERR_VERIFICACION"
fi
(cd "$X" && find . -type f ! -path ./MANIFIESTO -printf '%P\n' | LC_ALL=C sort) > "$TRABAJO/reales"
cut -c67- "$TRABAJO/sumas" | LC_ALL=C sort > "$TRABAJO/listados"
if ! cmp -s "$TRABAJO/reales" "$TRABAJO/listados"; then
    _resp_error "los archivos del respaldo no coinciden con el MANIFIESTO (sobran o faltan)"
    exit "$RESPALDO_ERR_VERIFICACION"
fi
if ! (cd "$X" && sha256sum --quiet --strict -c "$TRABAJO/sumas" >&2); then
    _resp_error "algún SHA-256 no coincide: el respaldo está dañado (las sumas detectan daño accidental; solo el cifrado protege frente a alteraciones)"
    exit "$RESPALDO_ERR_VERIFICACION"
fi
MOTOR_RESPALDO="$(manifiesto motor_bd)"
BD_ARCHIVO="$(manifiesto bd)"
case "$MOTOR_RESPALDO:$BD_ARCHIVO" in
    mysql:bd/mysql.sql|postgresql:bd/postgresql.dump|sqlite:bd/sqlite.db) ;;
    *) _resp_error "motor o volcado de BD no válidos en el MANIFIESTO"; exit "$RESPALDO_ERR_VERIFICACION" ;;
esac
[[ -f "$X/$BD_ARCHIVO" ]] || { _resp_error "falta $BD_ARCHIVO en el respaldo"; exit "$RESPALDO_ERR_VERIFICACION"; }
_resp_nota "MANIFIESTO y SHA-256 correctos ($(wc -l < "$TRABAJO/sumas") archivos)"

# --- 2. Motor -------------------------------------------------------------------
if [[ -n "$MOTOR_ACTUAL" && "$MOTOR_RESPALDO" != "$MOTOR_ACTUAL" ]]; then
    _resp_error "el respaldo es de $MOTOR_RESPALDO y este despliegue usa $MOTOR_ACTUAL (DB_ENGINE): no se restaura entre motores; migrar los datos aparte"
    exit "$RESPALDO_ERR_MOTOR"
fi

# --- 3. Resumen y confirmación ------------------------------------------------
DIRECTORIOS="$(manifiesto directorios)"
NOMBRE_RESPALDO="$(manifiesto nombre)"
cat <<FIN

Se va a restaurar $(basename -- "$ARCHIVO")
  despliegue del respaldo  $NOMBRE_RESPALDO (este: $NOMBRE)
  fecha (UTC)              $(manifiesto fecha_utc)
  git                      $(manifiesto git_version) ($(manifiesto git_commit))
  revisión de Alembic      $(manifiesto alembic)
  motor de BD              $MOTOR_RESPALDO
FIN
if (( RESTAURAR_BD )); then
    if [[ "$MOTOR_RESPALDO" == sqlite ]]; then
        echo "  BD                       reemplaza $RESPALDO_SQLITE_RELATIVA"
    else
        echo "  BD                       REEMPLAZA todo el contenido de DB_NAME del .env actual"
    fi
fi
if (( RESTAURAR_ARCHIVOS )); then
    echo "  archivos                 .env, conectores${DIRECTORIOS:+, $DIRECTORIOS} (se reemplazan)"
    # La BD va a la del .env actual; avisar si el .env del respaldo apunta a otra.
    if [[ -f "$X/prefijo/.env" && -f "$ENV" ]]; then
        distintas=()
        for k in DB_ENGINE DB_HOST DB_PORT DB_NAME DB_USER; do
            [[ "$(respaldo_valor_env "$k" "$X/prefijo/.env")" == "$(respaldo_valor_env "$k")" ]] || distintas+=("$k")
        done
        (( ${#distintas[@]} )) && echo "  AVISO                    el .env del respaldo cambia ${distintas[*]}: tras restaurar, la app usará esa BD"
    fi
fi
(( CON_SISTEMA )) && echo "  sistema                  nginx y unidades systemd del respaldo"
echo "  antes                    respaldo del estado actual en $DESTINO"
echo
if (( ! SI )); then
    respuesta=""
    IFS= read -r -p "Escribe el nombre del despliegue ($NOMBRE) para confirmar: " respuesta || true
    if [[ "$respuesta" != "$NOMBRE" ]]; then
        _resp_error "la confirmación no coincide; no se cambió nada"; exit "$RESPALDO_ERR_CANCELADO"
    fi
fi

# Cuenta de servicio: la de la unidad del backend o --user.
BACKEND="$NOMBRE-backend"
CUENTA="$CUENTA_OPCION"
[[ -n "$CUENTA" ]] || CUENTA="$(systemctl show -p User --value "$BACKEND" 2>/dev/null || true)"
if (( RESTAURAR_ARCHIVOS )) || [[ "$MOTOR_RESPALDO" == sqlite ]]; then
    if [[ -z "$CUENTA" ]] || ! id "$CUENTA" >/dev/null 2>&1; then
        _resp_error "no se pudo saber la cuenta de servicio (sin unidad $BACKEND): indicar --user"
        exit "$RESPALDO_ERR_REQUISITO"
    fi
    GRUPO="$(id -gn "$CUENTA")"
    # Las copias se preparan en una carpeta de root del prefijo (ETAPA) y
    # entran con rename: el prefijo no puede ser escribible por la cuenta.
    if ! respaldo_de_root "$PREFIJO"; then
        _resp_error "$PREFIJO debe ser de root y sin escritura de grupo ni de otros (como lo deja install.sh)"
        exit "$RESPALDO_ERR_REQUISITO"
    fi
    ETAPA="$(mktemp -d "$PREFIJO/.restaurando.XXXXXX")"
    RESPALDO_TEMPORALES+=("$ETAPA")
fi
# MySQL: el cliente carga el volcado sin comandos del sistema (`\!`, system):
# un volcado falsificado no ejecuta nada como root.
if (( RESTAURAR_BD )) && [[ "$MOTOR_RESPALDO" == mysql ]]; then
    command -v mysql >/dev/null || { _resp_error "falta el cliente mysql"; exit "$RESPALDO_ERR_REQUISITO"; }
    MYSQL_SIN_SISTEMA=--skip-system-command
    [[ "$(mysql --version 2>/dev/null)" == *MariaDB* ]] && MYSQL_SIN_SISTEMA=--sandbox
    if ! mysql --no-defaults "$MYSQL_SIN_SISTEMA" --version >/dev/null 2>&1; then
        _resp_error "el cliente mysql no admite $MYSQL_SIN_SISTEMA (MySQL 8.0.40+ o MariaDB 10.5.25+); sin ella un volcado podría ejecutar comandos del sistema: actualizar el cliente"
        exit "$RESPALDO_ERR_REQUISITO"
    fi
fi
LOGDIR="$(systemctl show -p ReadWritePaths --value "$BACKEND" 2>/dev/null | awk '{print $1}' || true)"
: "${LOGDIR:=/var/log/$NOMBRE}"

# --- 4. Detener ---------------------------------------------------------------
readarray -t UNIDADES < <(respaldo_unidades "$NOMBRE")
FASE=detenidos
_resp_paso "Detener servicios"
if (( ${#UNIDADES[@]} )); then
    actualizar_detener "${UNIDADES[@]}"
    for (( i = ${#UNIDADES[@]} - 1; i >= 0; i-- )); do DETENIDAS+=("${UNIDADES[i]}"); done
else
    _resp_nota "no hay unidades del portal"
fi

# --- 5. Respaldo previo -------------------------------------------------------
_resp_paso "Respaldo del estado actual"
args_previo=(--sin-servicios --name "$NOMBRE" --destino "$DESTINO" --retener-dias 0)
[[ -n "$FRASE_ARCHIVO" ]] && args_previo+=(--cifrar --frase-archivo "$FRASE_ARCHIVO")
salida_previo="$("$PREFIJO/utils/respaldar.sh" "${args_previo[@]}")" \
    || { printf '%s\n' "$salida_previo"; _resp_error "falló el respaldo previo"; exit "$RESPALDO_ERR_FALLO"; }
printf '%s\n' "$salida_previo" | sed 's/^/    /'
PREVIO="$(sed -n 's/^Respaldo completo: //p' <<< "$salida_previo")"
[[ -f "$PREVIO" ]] || { _resp_error "no se encontró el respaldo previo"; exit "$RESPALDO_ERR_FALLO"; }
_resp_nota "estado anterior en $PREVIO"

FASE=restaurando
# --- 6. Base de datos ---------------------------------------------------------
restaurar_mysql() {
    local cred db tablas sql nombre tipo
    respaldo_credenciales_mysql; cred="$RESPALDO_CRED"
    db="$(respaldo_valor_env DB_NAME)"
    [[ "$db" =~ ^[A-Za-z0-9_][A-Za-z0-9_\$-]{0,63}$ ]] || { _resp_error "DB_NAME no válido"; return 1; }
    # Vaciar antes: una tabla que el respaldo no conoce haría fallar las
    # migraciones posteriores (ya existiría).
    tablas="$(mysql --defaults-extra-file="$cred" "$MYSQL_SIN_SISTEMA" -N -B -e \
        "SELECT table_name, table_type FROM information_schema.tables WHERE table_schema = DATABASE()" "$db")"
    sql="$TRABAJO/vaciar.sql"
    printf 'SET FOREIGN_KEY_CHECKS=0;\n' > "$sql"
    while IFS=$'\t' read -r nombre tipo; do
        [[ -n "$nombre" ]] || continue
        nombre="${nombre//\`/\`\`}"
        if [[ "$tipo" == VIEW ]]; then
            printf 'DROP VIEW IF EXISTS `%s`;\n' "$nombre" >> "$sql"
        else
            printf 'DROP TABLE IF EXISTS `%s`;\n' "$nombre" >> "$sql"
        fi
    done <<< "$tablas"
    cat "$sql" "$X/$BD_ARCHIVO" <(printf 'SET FOREIGN_KEY_CHECKS=1;\n') \
        | mysql --defaults-extra-file="$cred" "$MYSQL_SIN_SISTEMA" "$db"
}

# Objetos del usuario de la BD en el esquema public (tablas, vistas,
# secuencias y tipos): se borran antes para que las migraciones no choquen con
# objetos más nuevos que el respaldo no conoce.
SQL_VACIAR_PG="DO \$\$
DECLARE r record;
BEGIN
  FOR r IN SELECT format('%I.%I', n.nspname, c.relname) AS nombre, c.relkind
           FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'public' AND c.relkind IN ('r','p','v','m','S','f')
             AND pg_get_userbyid(c.relowner) = current_user LOOP
    EXECUTE format(CASE r.relkind
        WHEN 'v' THEN 'DROP VIEW IF EXISTS %s CASCADE'
        WHEN 'm' THEN 'DROP MATERIALIZED VIEW IF EXISTS %s CASCADE'
        WHEN 'S' THEN 'DROP SEQUENCE IF EXISTS %s CASCADE'
        WHEN 'f' THEN 'DROP FOREIGN TABLE IF EXISTS %s CASCADE'
        ELSE 'DROP TABLE IF EXISTS %s CASCADE' END, r.nombre);
  END LOOP;
  FOR r IN SELECT format('%I.%I', n.nspname, t.typname) AS nombre, t.typtype
           FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
           WHERE n.nspname = 'public' AND t.typtype IN ('e','d')
             AND pg_get_userbyid(t.typowner) = current_user LOOP
    EXECUTE format(CASE r.typtype WHEN 'd' THEN 'DROP DOMAIN IF EXISTS %s CASCADE'
                   ELSE 'DROP TYPE IF EXISTS %s CASCADE' END, r.nombre);
  END LOOP;
END \$\$;"

restaurar_postgresql() {
    local cred args_pg
    respaldo_credenciales_pg; cred="$RESPALDO_CRED"
    readarray -t args_pg < <(respaldo_args_pg)
    respaldo_entorno_pg_tls
    PGPASSFILE="$cred" psql -X -q -v ON_ERROR_STOP=1 "${args_pg[@]}" -c "$SQL_VACIAR_PG"
    PGPASSFILE="$cred" pg_restore --clean --if-exists --no-owner --single-transaction \
        --exit-on-error "${args_pg[@]}" "$X/$BD_ARCHIVO"
}

# instance/ es de la cuenta de servicio: un proceso suyo podría cambiar
# cualquier ruta de dentro por un enlace (p. ej. a /etc/shadow) entre dos
# órdenes de root. Por eso la copia se prepara con dueño y modo en ETAPA (de
# root, mismo sistema de archivos) y entra con un rename, que reemplaza la
# entrada sin seguir enlaces (-T: tampoco entra en una carpeta).
restaurar_sqlite() {
    local destino="$PREFIJO/$RESPALDO_SQLITE_RELATIVA" carpeta nuevo
    carpeta="$(dirname -- "$destino")"
    [[ -L "$carpeta" || -L "$destino" ]] && { _resp_error "instance/ o la BD SQLite es un enlace"; return 1; }
    "$PY" -I -c 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); sys.exit(c.execute("PRAGMA integrity_check").fetchone()[0] != "ok")' \
        "$X/$BD_ARCHIVO" || { _resp_error "la BD SQLite del respaldo no pasa integrity_check"; return 1; }
    mkdir -p -- "$carpeta"
    if [[ "$(stat -c %d -- "$ETAPA")" != "$(stat -c %d -- "$carpeta")" ]]; then
        _resp_error "instance/ está en otro sistema de archivos que $PREFIJO: no se puede reemplazar la BD SQLite de forma atómica; restaurarla a mano"
        return 1
    fi
    nuevo="$ETAPA/${destino##*/}"
    cp -- "$X/$BD_ARCHIVO" "$nuevo"
    chown -h "$CUENTA:$GRUPO" "$nuevo"
    chmod 600 "$nuevo"
    rm -f -- "$destino-wal" "$destino-shm" "$destino-journal"
    mv -fT -- "$nuevo" "$destino"
}

if (( RESTAURAR_BD )); then
    _resp_paso "Restaurar la base de datos ($MOTOR_RESPALDO)"
    case "$MOTOR_RESPALDO" in
        mysql)      restaurar_mysql ;;
        postgresql) command -v psql >/dev/null && command -v pg_restore >/dev/null \
                        || { _resp_error "faltan psql o pg_restore"; exit "$RESPALDO_ERR_FALLO"; }
                    restaurar_postgresql ;;
        sqlite)     restaurar_sqlite ;;
    esac
    _resp_nota "BD restaurada"
fi

# --- 7. Archivos ----------------------------------------------------------------
# reemplazar_archivo ORIGEN DESTINO DUEÑO MODO: solo en una carpeta de root
# sin escritura de grupo ni de otros; la copia temporal se prepara junto al
# destino con su dueño y modo, y entra con rename (nunca a través de un enlace).
reemplazar_archivo() {
    local origen="$1" destino="$2" dueno="$3" modo="$4" dir tmp
    dir="$(dirname -- "$destino")"
    if [[ -L "$destino" ]] || [[ -e "$destino" && ! -f "$destino" ]]; then
        _resp_error "$destino es un enlace simbólico o no es un archivo regular; no se reemplaza"; return 1
    fi
    if ! respaldo_de_root "$dir"; then
        _resp_error "$dir no es de root o tiene escritura de grupo u otros; no se escribe ahí"; return 1
    fi
    tmp="$(mktemp "$dir/.restaurando.XXXXXX")"
    RESPALDO_TEMPORALES+=("$tmp")
    cp -- "$origen" "$tmp"
    chown -h "$dueno" "$tmp"
    chmod "$modo" "$tmp"
    mv -fT -- "$tmp" "$destino"
}

# copiar_sin_enlaces ORIGEN DESTINO: copia ORIGEN (en una carpeta de la cuenta
# de servicio) a DESTINO (nuevo, 600) solo si es un archivo regular con un
# solo enlace duro, comprobado sobre el descriptor abierto con O_NOFOLLOW: un
# enlace simbólico o duro a un archivo de root no se copia. Si no existe, nada.
copiar_sin_enlaces() {
    "$PY" -I - "$1" "$2" <<'PYEOF'
import os, shutil, stat, sys
origen, destino = sys.argv[1], sys.argv[2]
try:
    fd = os.open(origen, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
except FileNotFoundError:
    sys.exit(0)
except OSError as e:
    sys.exit(f'ERROR: no se pudo abrir {origen} sin seguir enlaces ({e.strerror})')
with os.fdopen(fd, 'rb') as f:
    st = os.fstat(f.fileno())
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        sys.exit(f'ERROR: {origen} no es un archivo regular propio (enlace duro u otro tipo)')
    fd2 = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd2, 'wb') as g:
        shutil.copyfileobj(f, g)
PYEOF
}

if (( RESTAURAR_ARCHIVOS )); then
    _resp_paso "Restaurar archivos"
    P="$X/prefijo"
    if [[ -f "$P/.env" ]]; then
        reemplazar_archivo "$P/.env" "$ENV" "root:$GRUPO" 640
        asegurar_env_prefijo "$PREFIJO" root "$GRUPO" "$PY"
        _resp_nota ".env (root:$GRUPO 640)"
    fi
    if [[ -f "$P/$RESPALDO_CONECTORES_REAL" ]]; then
        mkdir -p -m 755 -- "$PREFIJO/conectores"
        reemplazar_archivo "$P/$RESPALDO_CONECTORES_REAL" "$PREFIJO/$RESPALDO_CONECTORES_REAL" \
            "$CUENTA:$GRUPO" 600
        _resp_nota "$RESPALDO_CONECTORES_REAL ($CUENTA 600)"
    fi
    for py in "$P"/conectores/*.py; do
        [[ -f "$py" ]] || continue
        # Código: de root y sin escritura de grupo ni otros (FNC-129, SEG-1).
        reemplazar_archivo "$py" "$PREFIJO/conectores/${py##*/}" 0:0 644
        _resp_nota "conectores/${py##*/}"
    done
    restaurados=()
    # shellcheck disable=SC2086  # lista separada por espacios del MANIFIESTO
    for d in $DIRECTORIOS; do
        [[ " ${RESPALDO_DIRECTORIOS_DATOS[*]} " == *" $d "* && -d "$P/$d" ]] || continue
        [[ -L "$PREFIJO/$d" ]] && { _resp_error "$d es un enlace simbólico; no se reemplaza"; exit "$RESPALDO_ERR_FALLO"; }
        # Carpeta nueva de root (700) en el prefijo, también de root: la cuenta
        # no puede entrar hasta que todo dentro tenga ya su dueño.
        nuevo="$(mktemp -d "$PREFIJO/.restaurando-$d.XXXXXX")"
        RESPALDO_TEMPORALES+=("$nuevo")
        cp -a -- "$P/$d/." "$nuevo/"
        # La BD SQLite viva no va en instance/ del respaldo: se conserva la actual.
        if [[ "$d" == "${RESPALDO_SQLITE_RELATIVA%%/*}" ]]; then
            for f in "$PREFIJO/$RESPALDO_SQLITE_RELATIVA" "$PREFIJO/$RESPALDO_SQLITE_RELATIVA"-{wal,shm,journal}; do
                copiar_sin_enlaces "$f" "$nuevo/${f##*/}"
            done
        fi
        find "$nuevo" -mindepth 1 -exec chown -h "$CUENTA:$GRUPO" {} +
        chown -h "$CUENTA:$GRUPO" "$nuevo"
        chmod 755 "$nuevo"
        anterior=""
        if [[ -d "$PREFIJO/$d" ]]; then
            anterior="$(mktemp -u "$PREFIJO/.restaurar-anterior-$d.XXXXXX")"
            mv -- "$PREFIJO/$d" "$anterior"
        fi
        mv -- "$nuevo" "$PREFIJO/$d"
        # La carpeta anterior se borra solo cuando la nueva ya está en su sitio.
        [[ -n "$anterior" ]] && RESPALDO_TEMPORALES+=("$anterior")
        restaurados+=("$d")
    done
    if (( ${#restaurados[@]} )); then
        # Las carpetas ya entraron con su dueño; aquí solo los registros.
        entregar_datos_a_servicio "$PREFIJO" "$LOGDIR" "$CUENTA" "$GRUPO"
        _resp_nota "datos: ${restaurados[*]} ($CUENTA)"
    fi
fi

# --- 8. nginx y unidades (--con-sistema) -----------------------------------------
# instalar_sistema ORIGEN DESTINO: root:root 644, sin escribir a través de un enlace.
instalar_sistema() {
    reemplazar_archivo "$1" "$2" 0:0 644
}
if (( CON_SISTEMA )) && [[ -d "$X/sistema" ]]; then
    _resp_paso "Restaurar nginx y unidades systemd"
    for f in "$X"/sistema/systemd/*; do
        [[ -f "$f" ]] || continue
        base="${f##*/}"
        [[ "$base" =~ ^"$NOMBRE"-(backend|frontend|worker|$RESPALDO_UNIDAD_DIARIA)\.(service|timer)$ ]] \
            || { _resp_nota "AVISO: se omite $base (no es una unidad de $NOMBRE)"; continue; }
        instalar_sistema "$f" "$RESPALDO_SYSTEMD_DIR/$base"
        _resp_nota "$RESPALDO_SYSTEMD_DIR/$base"
    done
    if [[ -f "$X/sistema/nginx/$NOMBRE.conf" ]]; then
        instalar_sistema "$X/sistema/nginx/$NOMBRE.conf" "$RESPALDO_NGINX_DIR/$NOMBRE.conf"
        _resp_nota "$RESPALDO_NGINX_DIR/$NOMBRE.conf"
    fi
    systemctl daemon-reload
    if nginx -t >/dev/null 2>&1; then
        systemctl reload nginx || _resp_nota "AVISO: no se pudo recargar nginx"
    else
        _resp_nota "AVISO: 'nginx -t' falla con la configuración restaurada; revisar $RESPALDO_NGINX_DIR/$NOMBRE.conf"
    fi
fi

# --- 9. Migraciones -----------------------------------------------------------
if (( RESTAURAR_BD )); then
    _resp_paso "Migraciones (alembic upgrade head)"
    [[ -x "$PREFIJO/venv/bin/alembic" ]] || { _resp_error "falta $PREFIJO/venv (correr install.sh)"; exit "$RESPALDO_ERR_FALLO"; }
    (cd "$PREFIJO" && "$PREFIJO/venv/bin/alembic" upgrade head)
    _resp_nota "migraciones al día"
fi

# --- 10. Arrancar -------------------------------------------------------------
FASE=arrancando
if (( ${#DETENIDAS[@]} )); then
    _resp_paso "Arrancar servicios y comprobar"
    actualizar_arrancar "${DETENIDAS[@]}"
    if [[ " ${DETENIDAS[*]} " == *" $BACKEND "* ]]; then
        puerto="$(resolver_puerto "" "$ENV" API_PORT "$API_PORT_POR_DEFECTO")" \
            || { _resp_error "API_PORT del .env no válido"; exit "$RESPALDO_ERR_FALLO"; }
        actualizar_salud "$BACKEND" "$puerto"
    fi
fi
FASE=terminado
printf '\nRestauración terminada. Estado anterior en: %s\n' "$PREVIO"
