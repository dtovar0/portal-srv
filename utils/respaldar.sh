#!/usr/bin/env bash
#
# Respaldo de la base de datos y de los archivos importantes del portal (FNC-230).
#
#   sudo utils/respaldar.sh [--destino DIR] [--retener-dias N] [--sin-servicios]
#                           [--cifrar --frase-archivo ARCHIVO] [--name NOMBRE]
#
# Genera DESTINO/<nombre>-respaldo-AAAAMMDDTHHMMSSZ.tar.gz (fecha UTC; con
# --cifrar, .tar.gz.gpg) con:
#   MANIFIESTO   formato, nombre, fecha UTC, commit y versión de git, revisión
#                de Alembic, motor de BD y el SHA-256 de cada archivo
#   bd/          volcado de la BD según DB_ENGINE del .env:
#                  mysql       mysqldump --single-transaction --routines --triggers
#                  postgresql  pg_dump -Fc
#                  sqlite      API de backup de SQLite (nunca cp en caliente)
#   prefijo/     .env, conectores/conectores.yaml, conectores/*.py, instance/,
#                uploads/ y storage/ (si existen); sin venv, node_modules, .next,
#                cachés, la BD SQLite viva ni la carpeta de respaldos
#   sistema/     /etc/nginx/conf.d/<nombre>.conf y las unidades systemd del
#                portal (<nombre>-backend, -frontend, -worker y -respaldo)
#
# --destino        carpeta de los respaldos (por omisión /var/backups/<nombre>);
#                  queda 700 y cada respaldo 600, de root: llevan secretos.
# --retener-dias   borra los respaldos de este despliegue de más de N días (por
#                  omisión 14; 0 = no borra). Solo en el destino y solo archivos
#                  con el patrón <nombre>-respaldo-<fecha>.tar.gz[.gpg].
# --sin-servicios  no detiene nada (p. ej. al programarlo con cron). El
#                  volcado de MySQL y PostgreSQL es consistente en caliente y el
#                  de SQLite también (API de backup); los archivos de uploads/,
#                  storage/ e instance/ pueden diferir de la BD por segundos.
#                  Sin esta opción se detienen frontend, worker y backend
#                  mientras se copian la BD y los archivos, y se vuelven a
#                  arrancar los que estaban activos.
# --cifrar         cifra con GPG simétrico (AES256). La frase se lee de
#                  --frase-archivo (600 o 400, de root); nunca por argumento.
# --name           nombre del despliegue (por omisión APP_NAME del .env o el
#                  de la carpeta del código).
#
# Las credenciales de la BD se leen del .env al ejecutar y van por archivo
# temporal 600 (--defaults-extra-file o PGPASSFILE), nunca en la línea de
# comandos ni en la salida. Si algo falla a la mitad no queda respaldo
# incompleto.
#
# Códigos de salida: 0 bien; 1 falló a la mitad; 2 opción no válida;
# 3 falta un requisito (root, .env, herramienta, frase insegura).

set -Eeuo pipefail
umask 077

# shellcheck source=utils/respaldo_comun.sh
. "$(dirname "$(realpath "${BASH_SOURCE[0]}")")/respaldo_comun.sh"

DESTINO=""
RETENER_DIAS="$RESPALDO_RETENER_DIAS_POR_DEFECTO"
SIN_SERVICIOS=0
CIFRAR=0
FRASE_ARCHIVO=""
NOMBRE_OPCION=""

uso() { sed -n '2,46p' "$0"; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --destino)        DESTINO="${2:-}"; shift 2 || { uso >&2; exit "$RESPALDO_ERR_USO"; } ;;
        --retener-dias)   RETENER_DIAS="${2:-}"; shift 2 || { uso >&2; exit "$RESPALDO_ERR_USO"; } ;;
        --frase-archivo)  FRASE_ARCHIVO="${2:-}"; shift 2 || { uso >&2; exit "$RESPALDO_ERR_USO"; } ;;
        --name)           NOMBRE_OPCION="${2:-}"; shift 2 || { uso >&2; exit "$RESPALDO_ERR_USO"; } ;;
        --sin-servicios)  SIN_SERVICIOS=1; shift ;;
        --cifrar)         CIFRAR=1; shift ;;
        -h|--help)        uso; exit "$RESPALDO_OK" ;;
        *) _resp_error "opción desconocida: $1 (ver --help)"; exit "$RESPALDO_ERR_USO" ;;
    esac
done

if [[ ! "$RETENER_DIAS" =~ ^[0-9]{1,4}$ ]]; then
    _resp_error "--retener-dias debe ser un entero de 0 a 9999"; exit "$RESPALDO_ERR_USO"
fi
if (( CIFRAR )) && [[ -z "$FRASE_ARCHIVO" ]]; then
    _resp_error "--cifrar necesita --frase-archivo ARCHIVO (la frase nunca va por argumento)"; exit "$RESPALDO_ERR_USO"
fi
if (( ! CIFRAR )) && [[ -n "$FRASE_ARCHIVO" ]]; then
    _resp_error "--frase-archivo solo se usa con --cifrar"; exit "$RESPALDO_ERR_USO"
fi

respaldo_exigir_root || exit "$RESPALDO_ERR_REQUISITO"
PREFIJO="$RESPALDO_PREFIJO"
ENV="$PREFIJO/.env"
if [[ -L "$ENV" || ! -f "$ENV" ]]; then
    _resp_error "$ENV no existe o no es un archivo regular"; exit "$RESPALDO_ERR_REQUISITO"
fi
NOMBRE="$(respaldo_nombre "$NOMBRE_OPCION")" || exit "$RESPALDO_ERR_USO"
MOTOR="$(respaldo_motor)" || exit "$RESPALDO_ERR_REQUISITO"
: "${DESTINO:=$RESPALDO_DESTINO_BASE/$NOMBRE}"

# Herramientas, antes de tocar nada.
necesarias=(tar gzip sha256sum find)
case "$MOTOR" in
    mysql)      necesarias+=(mysqldump) ;;
    postgresql) necesarias+=(pg_dump pg_restore) ;;
esac
(( CIFRAR )) && necesarias+=(gpg)
for h in "${necesarias[@]}"; do
    command -v "$h" >/dev/null 2>&1 \
        || { _resp_error "falta la herramienta '$h'"; exit "$RESPALDO_ERR_REQUISITO"; }
done
if [[ "$MOTOR" == sqlite ]]; then
    PY="$(respaldo_python)" || exit "$RESPALDO_ERR_REQUISITO"
fi
if [[ "$MOTOR" != sqlite ]]; then
    DB_NAME="$(respaldo_valor_env DB_NAME)"
    # Nombre de BD sin forma de opción ni caracteres raros.
    if [[ ! "$DB_NAME" =~ ^[A-Za-z0-9_][A-Za-z0-9_\$-]{0,63}$ ]]; then
        _resp_error "DB_NAME del .env vacío o no válido"; exit "$RESPALDO_ERR_REQUISITO"
    fi
fi
if (( CIFRAR )); then
    respaldo_exigir_frase "$FRASE_ARCHIVO" || exit "$RESPALDO_ERR_REQUISITO"
fi
respaldo_preparar_destino "$DESTINO" || exit "$RESPALDO_ERR_REQUISITO"
DESTINO="$(realpath -- "$DESTINO")"

FECHA="$(date -u +%Y%m%dT%H%M%SZ)"
FECHA_ISO="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
FINAL="$DESTINO/$NOMBRE-respaldo-$FECHA.tar.gz"
(( CIFRAR )) && FINAL+=".gpg"
if [[ -e "$FINAL" || -L "$FINAL" ]]; then
    _resp_error "ya existe $FINAL; repetir en un segundo"; exit "$RESPALDO_ERR_FALLO"
fi

# --- Limpieza y servicios ------------------------------------------------------
DETENIDAS=()
ARRANQUE_FALLIDO=0
arrancar_detenidas() {
    (( ${#DETENIDAS[@]} )) || return 0
    local orden=() i
    for (( i = ${#DETENIDAS[@]} - 1; i >= 0; i-- )); do orden+=("${DETENIDAS[i]}"); done
    DETENIDAS=()
    _resp_paso "Arrancar de nuevo los servicios detenidos"
    actualizar_arrancar "${orden[@]}" || { ARRANQUE_FALLIDO=1; return 1; }
}
al_salir() {
    local codigo=$?
    trap - EXIT
    set +e
    if [[ -n "${GNUPG_DIR:-}" && -d "${GNUPG_DIR:-}" ]]; then
        gpgconf --homedir "$GNUPG_DIR" --kill gpg-agent >/dev/null 2>&1
    fi
    respaldo_limpiar
    arrancar_detenidas
    if (( codigo != 0 )); then
        case "$codigo" in
            2|3) ;;
            *) codigo=$RESPALDO_ERR_FALLO ;;
        esac
        [[ -e "$FINAL" ]] \
            || printf 'ERROR: el respaldo no se completó; no quedó ningún archivo incompleto en %s\n' "$DESTINO" >&2
    fi
    exit "$codigo"
}
trap al_salir EXIT

TRABAJO="$(mktemp -d "$DESTINO/.en-curso.XXXXXX")"
RESPALDO_TEMPORALES+=("$TRABAJO")
PARCIAL="$DESTINO/.parcial-$NOMBRE-$FECHA.tar.gz"
RESPALDO_TEMPORALES+=("$PARCIAL" "$PARCIAL.gpg")
mkdir -m 700 "$TRABAJO/bd" "$TRABAJO/prefijo"

printf 'Respaldo de %s (%s) en %s\n' "$NOMBRE" "$MOTOR" "$DESTINO"

if (( ! SIN_SERVICIOS )); then
    _resp_paso "Detener servicios mientras se copian la BD y los archivos"
    activas=()
    while IFS= read -r u; do
        [[ -n "$u" ]] || continue
        systemctl is-active --quiet "$u" && activas+=("$u")
    done < <(respaldo_unidades "$NOMBRE")
    if (( ${#activas[@]} )); then
        DETENIDAS=("${activas[@]}")
        actualizar_detener "${activas[@]}"
    else
        _resp_nota "ningún servicio del portal activo"
    fi
fi

# --- Base de datos -------------------------------------------------------------
_resp_paso "Base de datos ($MOTOR)"
case "$MOTOR" in
    mysql)
        BD_ARCHIVO="bd/mysql.sql"
        respaldo_credenciales_mysql; cred="$RESPALDO_CRED"
        # --defaults-extra-file debe ser la primera opción.
        mysqldump --defaults-extra-file="$cred" --single-transaction --routines \
            --triggers --no-tablespaces "$DB_NAME" > "$TRABAJO/$BD_ARCHIVO"
        # Un volcado cortado no termina con la marca de mysqldump.
        tail -n 1 "$TRABAJO/$BD_ARCHIVO" | grep -q 'Dump completed' \
            || { _resp_error "el volcado de MySQL está incompleto"; exit "$RESPALDO_ERR_FALLO"; }
        ;;
    postgresql)
        BD_ARCHIVO="bd/postgresql.dump"
        respaldo_credenciales_pg; cred="$RESPALDO_CRED"
        readarray -t args_pg < <(respaldo_args_pg)
        respaldo_entorno_pg_tls
        PGPASSFILE="$cred" pg_dump --format=custom --file="$TRABAJO/$BD_ARCHIVO" "${args_pg[@]}"
        pg_restore --list "$TRABAJO/$BD_ARCHIVO" >/dev/null \
            || { _resp_error "el volcado de PostgreSQL no es legible"; exit "$RESPALDO_ERR_FALLO"; }
        ;;
    sqlite)
        BD_ARCHIVO="bd/sqlite.db"
        origen="$PREFIJO/$RESPALDO_SQLITE_RELATIVA"
        if [[ -L "$origen" || ! -f "$origen" ]]; then
            _resp_error "no está la BD SQLite $RESPALDO_SQLITE_RELATIVA"; exit "$RESPALDO_ERR_FALLO"
        fi
        "$PY" -I - "$origen" "$TRABAJO/$BD_ARCHIVO" <<'PYEOF'
import sqlite3, sys
origen = sqlite3.connect(sys.argv[1])
destino = sqlite3.connect(sys.argv[2])
with destino:
    origen.backup(destino)
origen.close()
if destino.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
    sys.exit('la copia de SQLite no pasa integrity_check')
destino.close()
PYEOF
        ;;
esac
_resp_nota "$BD_ARCHIVO ($(du -h "$TRABAJO/$BD_ARCHIVO" | cut -f1))"

# --- Archivos del prefijo ------------------------------------------------------
_resp_paso "Archivos (.env, conectores y datos)"
miembros=(./.env)
if [[ -L "$PREFIJO/$RESPALDO_CONECTORES_REAL" ]]; then
    _resp_nota "AVISO: $RESPALDO_CONECTORES_REAL es un enlace simbólico; no se respalda"
elif [[ -f "$PREFIJO/$RESPALDO_CONECTORES_REAL" ]]; then
    miembros+=("./$RESPALDO_CONECTORES_REAL")
fi
for py in "$PREFIJO"/conectores/*.py; do
    [[ -f "$py" && ! -L "$py" ]] && miembros+=("./conectores/${py##*/}")
done
DIRECTORIOS=()
for d in "${RESPALDO_DIRECTORIOS_DATOS[@]}"; do
    if [[ -L "$PREFIJO/$d" ]]; then
        _resp_nota "AVISO: $d es un enlace simbólico; no se respalda"
    elif [[ -d "$PREFIJO/$d" ]]; then
        miembros+=("./$d"); DIRECTORIOS+=("$d")
    fi
done
excluir=()
for e in "${RESPALDO_EXCLUIDOS[@]}"; do excluir+=("--exclude=$e"); done
# La BD SQLite viva nunca se copia con tar (va por la API de backup).
excluir+=("--exclude=./$RESPALDO_SQLITE_RELATIVA" "--exclude=./$RESPALDO_SQLITE_RELATIVA-*")
case "$DESTINO/" in
    "$PREFIJO"/*) excluir+=("--exclude=./${DESTINO#"$PREFIJO"/}") ;;
esac
set +e
tar -C "$PREFIJO" "${excluir[@]}" -cf - -- "${miembros[@]}" | tar -C "$TRABAJO/prefijo" -xf -
estados=("${PIPESTATUS[@]}")
set -e
# tar sale con 1 si un archivo cambió mientras se leía (servicios en marcha).
if (( estados[1] != 0 || estados[0] > 1 )); then
    _resp_error "falló la copia de los archivos"; exit "$RESPALDO_ERR_FALLO"
fi
(( estados[0] == 1 )) && _resp_nota "AVISO: algún archivo cambió mientras se copiaba (servicios en marcha)"
# Ni enlaces ni archivos especiales (un enlace de la cuenta de servicio a
# /etc/shadow no debe acabar en un respaldo de root), ni nombres que el
# manifiesto no puede representar.
omitidos="$(find "$TRABAJO/prefijo" \( ! -type f ! -type d \) -o -name $'*\n*' -o -name '*\\*' | wc -l)"
if (( omitidos > 0 )); then
    find "$TRABAJO/prefijo" -depth \( \( ! -type f ! -type d \) -o -name $'*\n*' -o -name '*\\*' \) -exec rm -rf -- {} +
    _resp_nota "AVISO: se omitieron $omitidos enlaces, archivos especiales o nombres no representables"
fi
_resp_nota "incluidos: ${miembros[*]#./}"

# --- nginx y unidades del portal ----------------------------------------------
sistema=()
[[ -f "$RESPALDO_NGINX_DIR/$NOMBRE.conf" && ! -L "$RESPALDO_NGINX_DIR/$NOMBRE.conf" ]] \
    && sistema+=("$RESPALDO_NGINX_DIR/$NOMBRE.conf:nginx")
for s in "${RESPALDO_UNIDADES_SERVICIO[@]}" "$RESPALDO_UNIDAD_DIARIA"; do
    for ext in service timer; do
        f="$RESPALDO_SYSTEMD_DIR/$NOMBRE-$s.$ext"
        [[ -f "$f" && ! -L "$f" ]] && sistema+=("$f:systemd")
    done
done
if (( ${#sistema[@]} )); then
    for par in "${sistema[@]}"; do
        mkdir -p -m 700 "$TRABAJO/sistema/${par##*:}"
        cp --preserve=mode,timestamps -- "${par%:*}" "$TRABAJO/sistema/${par##*:}/"
    done
    _resp_nota "configuración del sistema: ${#sistema[@]} archivos (nginx y unidades)"
fi

# Datos copiados: los servicios pueden volver ya.
arrancar_detenidas || true

# --- Manifiesto ----------------------------------------------------------------
_resp_paso "Manifiesto y archivo"
git_commit="desconocido"; git_version="desconocida"
if [[ "$(git -C "$PREFIJO" rev-parse --show-toplevel 2>/dev/null || true)" == "$PREFIJO" ]]; then
    git_commit="$(git -C "$PREFIJO" rev-parse HEAD 2>/dev/null || echo desconocido)"
    git_version="$(git -C "$PREFIJO" describe --tags --always --dirty 2>/dev/null || echo desconocida)"
fi
alembic_rev="desconocida"
if [[ -x "$PREFIJO/venv/bin/alembic" ]]; then
    rev="$(cd "$PREFIJO" && "$PREFIJO/venv/bin/alembic" current 2>/dev/null \
           | grep -oE '^[0-9A-Za-z_]+' | head -n 1 || true)"
    [[ -n "$rev" ]] && alembic_rev="$rev"
fi
partes=(bd prefijo)
[[ -d "$TRABAJO/sistema" ]] && partes+=(sistema)
{
    printf '# Respaldo del portal (FNC-230). No editar: utils/restaurar.sh lo verifica.\n'
    printf 'formato: %s\n' "$RESPALDO_FORMATO"
    printf 'nombre: %s\n' "$NOMBRE"
    printf 'fecha_utc: %s\n' "$FECHA_ISO"
    printf 'git_commit: %s\n' "$git_commit"
    printf 'git_version: %s\n' "$git_version"
    printf 'alembic: %s\n' "$alembic_rev"
    printf 'motor_bd: %s\n' "$MOTOR"
    printf 'bd: %s\n' "$BD_ARCHIVO"
    printf 'directorios: %s\n' "${DIRECTORIOS[*]}"
    printf 'archivos:\n'
    (cd "$TRABAJO" && find "${partes[@]}" -type f -print0 | sort -z | xargs -0 sha256sum)
} > "$TRABAJO/MANIFIESTO"

tar -C "$TRABAJO" --numeric-owner -czf "$PARCIAL" MANIFIESTO "${partes[@]}"
if (( CIFRAR )); then
    GNUPG_DIR="$TRABAJO/gnupg"
    mkdir -m 700 "$GNUPG_DIR"
    gpg --homedir "$GNUPG_DIR" --batch --yes --quiet --pinentry-mode loopback \
        --passphrase-file "$FRASE_ARCHIVO" --symmetric \
        --cipher-algo "$RESPALDO_CIFRADO_ALGORITMO" --output "$PARCIAL.gpg" "$PARCIAL"
    rm -f -- "$PARCIAL"
    PARCIAL+=".gpg"
fi
chmod 600 -- "$PARCIAL"
mv -- "$PARCIAL" "$FINAL"
_resp_nota "$(basename -- "$FINAL") ($(du -h "$FINAL" | cut -f1)), git $git_version, alembic $alembic_rev"

# --- Retención -----------------------------------------------------------------
if (( RETENER_DIAS > 0 )); then
    _resp_paso "Retención: más de $RETENER_DIAS días"
    patron="$(respaldo_patron "$NOMBRE")"
    corte="$(date -u -d "-$RETENER_DIAS days" +%Y%m%dT%H%M%SZ)"
    borrados=0
    for f in "$DESTINO"/*; do
        base="${f##*/}"
        [[ "$base" =~ $patron ]] || continue
        [[ -f "$f" && ! -L "$f" ]] || continue
        sello="${base#"$NOMBRE"-respaldo-}"; sello="${sello%%.*}"
        if [[ "$sello" < "$corte" ]]; then
            rm -f -- "$f"; borrados=$((borrados + 1)); _resp_nota "borrado $base"
        fi
    done
    (( borrados )) || _resp_nota "nada que borrar"
fi

if (( ARRANQUE_FALLIDO )); then
    _resp_error "el respaldo está completo ($FINAL), pero algún servicio no volvió a arrancar"
    exit "$RESPALDO_ERR_FALLO"
fi
printf '\nRespaldo completo: %s\n' "$FINAL"
