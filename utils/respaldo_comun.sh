# shellcheck shell=bash
#
# Lo común de utils/respaldar.sh y utils/restaurar.sh (FNC-230). Se carga con
# `.`; no se ejecuta solo. Reutiliza los módulos del instalador (deploy/*.sh):
# nombre del despliegue, motor de BD, unidades systemd y arranque/parada.
#
# Reglas:
# - El .env nunca se carga con `source` (corre como root y puede no ser de
#   confianza): cada clave se lee con grep, sin imprimir valores.
# - Las credenciales de la BD van a un archivo temporal 600 (MySQL:
#   --defaults-extra-file; PostgreSQL: PGPASSFILE), nunca a la línea de
#   comandos ni a la salida. Lo borra respaldo_limpiar (trap EXIT).

# Raíz del código: la carpeta que contiene utils/ y deploy/.
RESPALDO_PREFIJO="$(realpath "$(dirname "${BASH_SOURCE[0]}")/..")"

# Carpeta base de los respaldos; el destino por omisión es BASE/<nombre>.
RESPALDO_DESTINO_BASE="/var/backups"
# Carpetas del sistema que no valen como --destino exacto (quedaría en 700).
RESPALDO_DESTINOS_PROHIBIDOS=(/ /var "$RESPALDO_DESTINO_BASE" /etc /opt /home /root)
# Días que se conservan los respaldos (0 = no borrar ninguno).
RESPALDO_RETENER_DIAS_POR_DEFECTO=14
# Algoritmo del cifrado simétrico de GPG (--cifrar).
RESPALDO_CIFRADO_ALGORITMO="AES256"
# BD SQLite de desarrollo: la de app/utils/uri_bd.py (`sqlite:///nexus.db`),
# que Flask-SQLAlchemy guarda en instance/.
RESPALDO_SQLITE_RELATIVA="instance/nexus.db"
# Carpetas de datos que se respaldan si existen (las de DATOS_SERVICIO de
# install.sh salvo backups/, que es la de los propios respaldos).
RESPALDO_DIRECTORIOS_DATOS=(instance uploads storage)
# Lo que nunca entra en un respaldo (patrones de tar, en cualquier nivel).
RESPALDO_EXCLUIDOS=(venv node_modules .next __pycache__ '*.pyc' .pytest_cache .cache)
# Archivo real de los conectores (deploy/conectores_conf.sh, FNC-229).
RESPALDO_CONECTORES_REAL="conectores/conectores.yaml"
# Versión del formato del MANIFIESTO.
RESPALDO_FORMATO=1
# Unidades y nginx que genera el instalador (sobrescribibles para pruebas).
RESPALDO_SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"
RESPALDO_NGINX_DIR="${NGINX_CONF_DIR:-/etc/nginx/conf.d}"
# Sufijos de las unidades del portal: servicios y el respaldo diario.
RESPALDO_UNIDADES_SERVICIO=(frontend worker backend)
RESPALDO_UNIDAD_DIARIA="respaldo"

# Códigos de salida.
RESPALDO_OK=0
RESPALDO_ERR_FALLO=1        # falló a mitad (no queda respaldo incompleto)
RESPALDO_ERR_USO=2          # opción desconocida o valor no válido
RESPALDO_ERR_REQUISITO=3    # sin root, sin .env, sin herramienta, frase insegura
RESPALDO_ERR_VERIFICACION=4 # manifiesto o SHA-256 no coinciden (restaurar)
RESPALDO_ERR_CANCELADO=5    # la persona no confirmó (restaurar)
RESPALDO_ERR_MOTOR=6        # el respaldo es de otro motor de BD (restaurar)

# shellcheck source=deploy/nombre_despliegue.sh
. "$RESPALDO_PREFIJO/deploy/nombre_despliegue.sh"
# shellcheck source=deploy/motor_bd.sh
. "$RESPALDO_PREFIJO/deploy/motor_bd.sh"
# shellcheck source=deploy/unidades.sh
. "$RESPALDO_PREFIJO/deploy/unidades.sh"
# shellcheck source=deploy/actualizar.sh
. "$RESPALDO_PREFIJO/deploy/actualizar.sh"

_resp_nota()  { printf '    %s\n' "$1"; }
_resp_paso()  { printf '\n==> %s\n' "$1"; }
_resp_error() { printf 'ERROR: %s\n' "$1" >&2; }

# Temporales que borra respaldo_limpiar (archivos o carpetas).
RESPALDO_TEMPORALES=()
respaldo_limpiar() {
    local t
    for t in "${RESPALDO_TEMPORALES[@]}"; do
        [[ -n "$t" ]] && rm -rf -- "$t"
    done
    RESPALDO_TEMPORALES=()
}

# respaldo_exigir_root: `id -u` (no $EUID) para poder probarlo con un id falso.
respaldo_exigir_root() {
    if [[ "$(id -u)" != 0 ]]; then
        _resp_error "hay que ejecutarlo como root (sudo): lee el .env y escribe respaldos con secretos"
        return 1
    fi
}

# respaldo_valor_env CLAVE [ARCHIVO]: valor de CLAVE en el .env (por omisión el
# del prefijo), sin cargarlo. Última línea `CLAVE=`; quita \r final y un par de
# comillas envolventes. Vacío si no está. No se usa para imprimir: solo para
# pasarlo a un archivo 600 o compararlo.
respaldo_valor_env() {
    local env="${2:-$RESPALDO_PREFIJO/.env}" valor
    [[ -f "$env" && ! -L "$env" ]] || return 0
    valor="$({ grep -E "^${1}=" "$env" 2>/dev/null || true; } | tail -n 1 | cut -d= -f2-)"
    valor="${valor%$'\r'}"
    if [[ ${#valor} -ge 2 && ( ( "${valor:0:1}" == '"' && "${valor: -1}" == '"' ) \
            || ( "${valor:0:1}" == "'" && "${valor: -1}" == "'" ) ) ]]; then
        valor="${valor:1:${#valor}-2}"
    fi
    printf '%s' "$valor"
}

# respaldo_motor: mysql, postgresql o sqlite (sin DB_ENGINE: sqlite, como
# uri_bd.py). Otro valor: error.
respaldo_motor() {
    local motor
    motor="$(motor_bd_de_env "$RESPALDO_PREFIJO/.env")"
    : "${motor:=sqlite}"
    case "$motor" in
        mysql|postgresql|sqlite) printf '%s' "$motor" ;;
        *) _resp_error "DB_ENGINE no válido en el .env (mysql, postgresql o sqlite)"; return 1 ;;
    esac
}

# respaldo_nombre [NOMBRE]: el indicado, el APP_NAME del .env (lo escribe
# install.sh) o el de la carpeta del código. Validado con NOMBRE_DESPLIEGUE_REGEX.
respaldo_nombre() {
    local nombre="${1:-}"
    [[ -n "$nombre" ]] || nombre="$(respaldo_valor_env APP_NAME)"
    [[ -n "$nombre" ]] || nombre="$(nombre_por_defecto "$RESPALDO_PREFIJO")"
    if ! nombre_despliegue_valido "$nombre"; then
        _resp_error "nombre de despliegue no válido; indicarlo con --name (minúsculas, dígitos, '-' o '_', máx. 32)"
        return 1
    fi
    printf '%s' "$nombre"
}

# respaldo_de_root RUTA: 0 si RUTA (archivo o carpeta, no enlace) es del
# usuario que ejecuta (root) y no tiene escritura de grupo ni de otros.
respaldo_de_root() {
    local dueno modo
    [[ -e "$1" && ! -L "$1" ]] || return 1
    read -r dueno modo < <(stat -c '%u %a' -- "$1") || return 1
    [[ "$dueno" == "$EUID" ]] && (( (8#$modo & 8#022) == 0 ))
}

# respaldo_preparar_destino DIR: lo crea 700 si falta; si existe debe ser una
# carpeta real (no enlace) del usuario que ejecuta, y se deja en 700. Nunca una
# carpeta del sistema (RESPALDO_DESTINOS_PROHIBIDOS): solo se cambia la propia.
respaldo_preparar_destino() {
    local dir="$1" normal p
    normal="$(realpath -m -- "$dir")" || return 1
    for p in "${RESPALDO_DESTINOS_PROHIBIDOS[@]}"; do
        if [[ "$normal" == "$p" ]]; then
            _resp_error "el destino $normal es una carpeta del sistema; usar una carpeta propia (p. ej. $RESPALDO_DESTINO_BASE/<nombre>)"
            return 1
        fi
    done
    if [[ -L "$dir" ]]; then
        _resp_error "el destino $dir es un enlace simbólico; debe ser una carpeta real"
        return 1
    fi
    if [[ ! -e "$dir" ]]; then
        (umask 077 && mkdir -p -- "$dir") || return 1
    fi
    if [[ ! -d "$dir" ]]; then
        _resp_error "el destino $dir no es una carpeta"
        return 1
    fi
    if [[ "$(stat -c %u -- "$dir")" != "$EUID" ]]; then
        _resp_error "el destino $dir no es del usuario que ejecuta (debe ser de root)"
        return 1
    fi
    chmod 700 -- "$dir"
}

# respaldo_exigir_frase ARCHIVO: archivo regular, no enlace, del usuario que
# ejecuta, sin permisos de grupo ni de otros (600 o 400) y no vacío.
respaldo_exigir_frase() {
    local f="$1" modo
    if [[ -z "$f" || -L "$f" || ! -f "$f" ]]; then
        _resp_error "--frase-archivo debe ser un archivo regular (no un enlace)"
        return 1
    fi
    modo="$(stat -c %a -- "$f")"
    if (( (8#$modo & 8#077) != 0 )) || [[ "$(stat -c %u -- "$f")" != "$EUID" ]]; then
        _resp_error "el archivo de la frase debe ser 600 (o 400) y de root"
        return 1
    fi
    if [[ ! -s "$f" ]]; then
        _resp_error "el archivo de la frase está vacío"
        return 1
    fi
}

# respaldo_temporal_archivo: crea un archivo temporal 600, lo registra para
# borrarse y deja su ruta en RESPALDO_TEMPORAL. No se llama dentro de $(...):
# en un subshell el registro se perdería y el archivo quedaría.
RESPALDO_TEMPORAL=""
respaldo_temporal_archivo() {
    RESPALDO_TEMPORAL="$(umask 077 && mktemp)" || return 1
    RESPALDO_TEMPORALES+=("$RESPALDO_TEMPORAL")
}

# respaldo_credenciales_mysql: archivo [client] 600 con usuario, contraseña,
# host y puerto del .env. Deja su ruta en RESPALDO_CRED.
RESPALDO_CRED=""
respaldo_credenciales_mysql() {
    local f clave valor
    respaldo_temporal_archivo || return 1
    f="$RESPALDO_TEMPORAL"
    {
        printf '[client]\n'
        for clave in DB_USER:user DB_PASS:password DB_HOST:host DB_PORT:port DB_TLS_CA_FILE:ssl-ca; do
            valor="$(respaldo_valor_env "${clave%%:*}")"
            [[ -n "$valor" ]] || continue
            # Formato de archivo de opciones: entre comillas, con \ y " escapados.
            valor="${valor//\\/\\\\}"
            valor="${valor//\"/\\\"}"
            printf '%s="%s"\n' "${clave#*:}" "$valor"
        done
    } > "$f"
    RESPALDO_CRED="$f"
}

# respaldo_credenciales_pg: PGPASSFILE 600 (host:puerto:bd:usuario:contraseña,
# con \ y : escapados). Deja su ruta en RESPALDO_CRED.
respaldo_credenciales_pg() {
    local f campo partes=() k
    respaldo_temporal_archivo || return 1
    f="$RESPALDO_TEMPORAL"
    for k in DB_HOST DB_PORT DB_NAME DB_USER DB_PASS; do
        campo="$(respaldo_valor_env "$k")"
        [[ "$k" == DB_HOST || "$k" == DB_PORT ]] && [[ -z "$campo" ]] && campo='*'
        campo="${campo//\\/\\\\}"
        campo="${campo//:/\\:}"
        partes+=("$campo")
    done
    local IFS=:
    printf '%s\n' "${partes[*]}" > "$f"
    RESPALDO_CRED="$f"
}

# respaldo_args_pg: argumentos de conexión de psql/pg_dump/pg_restore, uno
# por línea (sin contraseña: va en PGPASSFILE).
respaldo_args_pg() {
    local host puerto
    host="$(respaldo_valor_env DB_HOST)"; puerto="$(respaldo_valor_env DB_PORT)"
    [[ -n "$host" ]] && printf -- '--host=%s\n' "$host"
    [[ -n "$puerto" ]] && printf -- '--port=%s\n' "$puerto"
    printf -- '--username=%s\n' "$(respaldo_valor_env DB_USER)"
    printf -- '--dbname=%s\n' "$(respaldo_valor_env DB_NAME)"
    printf -- '--no-password\n'
}

# respaldo_entorno_pg_tls: con DB_TLS_CA_FILE, exige TLS verificado (como la app).
respaldo_entorno_pg_tls() {
    local ca
    ca="$(respaldo_valor_env DB_TLS_CA_FILE)"
    if [[ -n "$ca" ]]; then
        export PGSSLMODE=verify-full PGSSLROOTCERT="$ca"
    fi
}

# respaldo_python: el del venv del proyecto o python3 del sistema.
respaldo_python() {
    if [[ -x "$RESPALDO_PREFIJO/venv/bin/python" ]]; then
        printf '%s' "$RESPALDO_PREFIJO/venv/bin/python"
    elif command -v python3 >/dev/null 2>&1; then
        command -v python3
    else
        _resp_error "falta python3"
        return 1
    fi
}

# respaldo_unidades NOMBRE: unidades de servicio del portal que existen, en el
# orden de parada (frontend, worker, backend).
respaldo_unidades() {
    local s
    for s in "${RESPALDO_UNIDADES_SERVICIO[@]}"; do
        if unidad_systemd_existe "$1-$s"; then printf '%s\n' "$1-$s"; fi
    done
}

# respaldo_patron NOMBRE: regex de los nombres de respaldo de este despliegue.
respaldo_patron() {
    printf '^%s-respaldo-[0-9]{8}T[0-9]{6}Z\\.tar\\.gz(\\.gpg)?$' "$1"
}
