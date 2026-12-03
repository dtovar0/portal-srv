#!/usr/bin/env bash
#
# Instalación de Aduana en Rocky/RHEL 8 o 9.
#
#   sudo ./deploy/install.sh [--name miapp] [--user cuenta] [--force]
#                            [--domain portal.example.com] [--python /usr/bin/python3.11]
#                            [--proxy http://proxy:3128] [--no-proxy localhost,.intranet.example]
#                            [--db-service mariadb]
#                            [--web-port 3000] [--api-port 5001]
#                            [--nginx-conf conservar|reemplazar]
#   sudo ./deploy/install.sh --actualizar      # tras un git pull (FNC-153)
#   sudo ./deploy/install.sh --actualizar-frontend   # solo el frontend (FNC-162)
#
# --actualizar-frontend (FNC-162): tras un `git pull` que solo cambia el
# frontend. Valida, detiene SOLO el frontend, npm ci + build + estáticos y lo
# arranca comprobando que quede activo. Backend, worker, BD, nginx, unidades y
# .env no se tocan. El `git pull` lo haces tú antes: el script no se actualiza
# a sí mismo mientras corre.
#
# --actualizar (FNC-153, FNC-159), en este orden y sin tocar paquetes, usuario,
# unidades systemd, nginx, firewall ni .env; exige una instalación previa:
#   1. validaciones previas (las del instalador y preflight.sh --actualizar);
#      si fallan, los servicios siguen en marcha y no se cambia nada
#   2. detiene backend, worker y frontend: nada arranca con código nuevo
#      sobre un esquema sin migrar
#   3. respaldo de la BD: no hay mecanismo automático; solo se avisa
#   4. dependencias (pip y npm) y build del frontend
#   5. alembic upgrade head
#   6. arranca los servicios y comprueba que queden activos y que el backend
#      responda; si no, muestra su journal
# Si falla del paso 2 al 5, los servicios quedan detenidos a propósito y se
# indica cómo reintentar; nunca se borran datos (deploy/actualizar.sh).
#
# --nginx-conf: si /etc/nginx/conf.d/NOMBRE.conf existe y es distinto de la
# plantilla (editado a mano), en una terminal se pregunta si conservarlo o
# reemplazarlo; sin terminal se conserva. La opción fija la respuesta. Al
# reemplazar queda una copia NOMBRE.conf.bak-FECHA; al conservar, la versión
# de la plantilla queda en NOMBRE.conf.nuevo (FNC-153).
#
# Trabaja en sitio (FNC-129): el prefijo es la carpeta donde se clonó el
# código (la que contiene deploy/); no se copia nada a otro lugar. Clonar el
# repositorio donde se quiera instalar (p. ej. /opt/portal) y ejecutar ahí.
#
# --name define el nombre del despliegue: unidades NOMBRE-backend,
# NOMBRE-frontend y NOMBRE-worker, registros /var/log/NOMBRE y
# /etc/nginx/conf.d/NOMBRE.conf. Por defecto, el nombre de la carpeta del
# código. --logdir cambia los registros y --title solo el texto descriptivo.
#
# --force (o --reinstall) limpia antes una instalación previa del mismo nombre
# (unidades, .conf de nginx, venv, node_modules, .next y registros), tras
# confirmar escribiendo el nombre en una terminal. Nunca toca el .env, el
# código, la BD ni los datos locales. Ver deploy/reinstalar.sh.
#
# --user debe ser una cuenta existente (por defecto, quien invoca sudo); con
# --create-user el script la crea si no está.
#
# Usa el Python del sistema si es 3.11 o superior; solo instala uno si no hay.
#
# Las unidades arrancan después del servicio de la BD local, que se detecta
# según DB_ENGINE (mysqld, mariadb o mysql; postgresql); --db-service lo
# fuerza. Sin BD local no dependen de ninguno.
#
# --web-port y --api-port fijan los puertos de loopback del frontend y del
# backend (por defecto 3000 y 5001; enteros de 1024 a 65535, distintos).
# Precedencia: opción > variable WEB_PORT/API_PORT > .env del prefijo > defecto.
#
# Ejecutar antes ./deploy/preflight.sh: este script asume que la evaluación pasó.
# Es idempotente: se puede repetir para actualizar una instalación existente;
# reinicia los servicios para que tomen el código nuevo.
#
# Qué hace, en orden:
#   1. Paquetes del sistema (Python, Node, nginx, cabeceras de compilación)
#   2. Comprobación del usuario de servicio (solo lo crea con --create-user)
#   3. .env de la carpeta (debe existir) y permisos
#   4. venv del backend y build del frontend
#   5. alembic upgrade head (FNC-178)
#   6. Unidades systemd (backend, frontend y worker de aprovisionamiento)
#   7. nginx como reverse proxy, con SELinux y firewalld
#
# Base de datos: corre `alembic upgrade head` antes de arrancar los servicios
# (FNC-178; idempotente), y --actualizar lo hace con los servicios detenidos.
# No crea la BD ni el usuario del motor: deben existir (preflight lo valida).

set -Eeuo pipefail
# Lo que crea el instalador (venv, node_modules, .next) queda sin escritura de
# grupo ni de otros (FNC-129, SEG-1).
umask 022

# Prefijo: la carpeta del código, donde está este script (FNC-129). Es de
# root: la cuenta de servicio solo es dueña de sus datos y registros.
PREFIX="$(realpath "$(dirname "${BASH_SOURCE[0]}")/..")"
# Nombre del despliegue. De él se derivan las unidades systemd, el directorio
# de registros y el fichero de nginx. Vacío: el nombre de la carpeta.
APP_NAME=""
APP_TITLE=""                   # por defecto, APP_NAME capitalizado
LOGDIR=""                      # por defecto, $LOGDIR_BASE/$APP_NAME
# Base de los registros; con --force, el logdir debe estar debajo (SEG-3).
LOGDIR_BASE="/var/log"
# Directorios de datos del prefijo que escribe la cuenta de servicio: se le
# entregan si existen y no se exigen de root (FNC-129, SEG-1).
DATOS_SERVICIO=(instance uploads storage backups)
# Limpiar antes una instalación previa del mismo nombre (--force, FNC-129).
FORCE=0
# Dónde se instalan las unidades systemd y la configuración de nginx.
SYSTEMD_DIR="/etc/systemd/system"
NGINX_CONF_DIR="/etc/nginx/conf.d"
# Usuario con el que corren los servicios. Debe existir ya: el script no crea
# cuentas. Por defecto, el que invoca sudo.
SVC_USER="${SUDO_USER:-$(id -un)}"
# Crear la cuenta solo si se pide explícitamente, con --create-user o
# CREATE_USER=1. Sin ello, el usuario indicado tiene que existir ya.
CREATE_USER="${CREATE_USER:-0}"
DOMAIN=""
# El proyecto funciona con Python 3.11 o superior. Se usa el intérprete que ya
# haya en el sistema; --python fuerza uno concreto.
PY_MIN_MINOR=11
PY_BIN=""
NODE_MAJOR="22"                # Node LTS que se instala
# Mínimo de Node: el mismo rango que "engines" de frontend/package.json
# (^22.13.0 || >=24.0.0). Lo fijan vitest 4 y jsdom 29; Next 15 pide menos.
# Node 23 (impar, sin LTS) queda fuera porque vitest no lo admite.
NODE_MIN_MINOR=13              # menor mínima dentro de NODE_MAJOR
NODE_NEXT_MAJOR=24             # primera mayor posterior que se acepta completa
NODE_RANGO="^${NODE_MAJOR}.${NODE_MIN_MINOR}.0 || >=${NODE_NEXT_MAJOR}.0.0"
SKIP_PKGS=0
ACTUALIZAR=0
ACTUALIZAR_FRONTEND=0
NGINX_MODO="${NGINX_MODO:-}"
# Servicio systemd de la BD local para After=/Wants= (FNC-125). Vacío: se
# detecta; --db-service o DB_SERVICE lo fuerzan.
DB_SERVICE="${DB_SERVICE:-}"
# Proxy de salida. Se toma de --proxy o del entorno; vacío = conexión directa.
PROXY_URL="${PROXY_URL:-${https_proxy:-${HTTPS_PROXY:-${http_proxy:-${HTTP_PROXY:-}}}}}"
NO_PROXY_LIST="${no_proxy:-${NO_PROXY:-localhost,127.0.0.1,::1}}"
# Puertos de loopback (FNC-127). Vacío: se toman del .env del prefijo o del
# valor por defecto de deploy/puertos.sh.
WEB_PORT="${WEB_PORT:-}"
API_PORT="${API_PORT:-}"
PORTADA_OPCION="${PORTADA_OPCION:-}"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --name)   APP_NAME="$2"; shift 2 ;;
        --title)  APP_TITLE="$2"; shift 2 ;;
        --logdir) LOGDIR="$2"; shift 2 ;;
        --prefix|--prefix=*)
            echo "ERROR: --prefix ya no existe: el instalador trabaja sobre la carpeta del código; clona el repositorio donde quieras instalarlo." >&2
            exit 2 ;;
        --force|--reinstall) FORCE=1; shift ;;
        --user)   SVC_USER="$2"; shift 2 ;;
        --domain) DOMAIN="$2"; shift 2 ;;
        --python) PY_BIN="$2"; shift 2 ;;
        --proxy)  PROXY_URL="$2"; shift 2 ;;
        --create-user) CREATE_USER=1; shift ;;
        --no-proxy) NO_PROXY_LIST="$2"; shift 2 ;;
        --db-service) DB_SERVICE="$2"; shift 2 ;;
        --web-port) WEB_PORT="$2"; shift 2 ;;
        --api-port) API_PORT="$2"; shift 2 ;;
        --skip-packages) SKIP_PKGS=1; shift ;;
        --actualizar) ACTUALIZAR=1; SKIP_PKGS=1; shift ;;
        --actualizar-frontend) ACTUALIZAR_FRONTEND=1; SKIP_PKGS=1; shift ;;
        --portada) PORTADA_OPCION="$2"; shift 2 ;;
        --con-portada) PORTADA_OPCION="true"; shift ;;
        --sin-portada) PORTADA_OPCION="false"; shift ;;
        --nginx-conf) NGINX_MODO="$2"; shift 2 ;;
        -h|--help) sed -n '2,80p' "$0"; exit 0 ;;
        *) echo "Opción desconocida: $1" >&2; exit 2 ;;
    esac
done

# --actualizar no reinstala: no se combina con --force (FNC-153).
if (( ACTUALIZAR )) && (( FORCE )); then
    echo "ERROR: --actualizar y --force no se combinan" >&2; exit 2
fi
if (( ACTUALIZAR_FRONTEND )) && (( ACTUALIZAR || FORCE )); then
    echo "ERROR: --actualizar-frontend no se combina con --actualizar ni con --force" >&2; exit 2
fi
if [[ -n "$NGINX_MODO" && "$NGINX_MODO" != conservar && "$NGINX_MODO" != reemplazar ]]; then
    echo "ERROR: --nginx-conf debe ser conservar o reemplazar" >&2; exit 2
fi

# --- Código de root (FNC-129, SEG-1) -------------------------------------------
# Antes de cargar ningún deploy/*.sh: si la cuenta de servicio pudiera editar
# el código (este script, deploy/, plantillas, requirements, frontend, venv),
# el siguiente `sudo install.sh` ejecutaría su código como root.
# codigo_protegido PREFIJO UID: 0 si el prefijo y todo lo que contiene (salvo
# .env, conectores.yaml y DATOS_SERVICIO) es de UID y sin escritura de grupo ni
# de otros, y sus
# carpetas superiores son de root o de UID y sin esa escritura (salvo con
# sticky bit). Si no, imprime la primera ruta que falla y devuelve 1.
codigo_protegido() {
    local prefijo="$1" uid="$2" ruta d malo dueno modo
    # conectores.yaml (FNC-229) es de la cuenta de servicio, como el .env.
    local poda=(-path "$prefijo/.env" -o -path "$prefijo/conectores/conectores.yaml")
    for d in "${DATOS_SERVICIO[@]}"; do poda+=(-o -path "$prefijo/$d"); done
    if ! malo="$(find "$prefijo" -xdev \( "${poda[@]}" \) -prune -o \
            \( ! -uid "$uid" -o \( ! -type l -perm /022 \) \) -print -quit)"; then
        printf '%s (no se pudo revisar)\n' "$prefijo"
        return 1
    fi
    if [[ -n "$malo" ]]; then printf '%s\n' "$malo"; return 1; fi
    ruta="$prefijo"
    while [[ "$ruta" != / ]]; do
        ruta="$(dirname -- "$ruta")"
        read -r dueno modo < <(stat -c '%u %a' -- "$ruta")
        modo=$((8#$modo))
        if [[ "$dueno" != 0 && "$dueno" != "$uid" ]] \
                || (( (modo & 8#022) && !(modo & 8#1000) )); then
            printf '%s\n' "$ruta"
            return 1
        fi
    done
}
if (( EUID == 0 )) && ! malo="$(codigo_protegido "$PREFIX" 0)"; then
    cat >&2 <<FIN_ERR
ERROR: el código de $PREFIX debe ser de root y sin escritura para el grupo ni
para otros: la cuenta de servicio no puede poder cambiar lo que root ejecuta.
Falla en: $malo
Corregir (el instalador vuelve a entregar a la cuenta de servicio su .env,
sus datos y sus registros):
  sudo chown -R root:root $PREFIX && sudo chmod -R go-w $PREFIX
Si falla una carpeta superior, dejarla de root sin escritura de grupo ni otros.
FIN_ERR
    exit 1
fi

# shellcheck source=deploy/nombre_despliegue.sh
. "$PREFIX/deploy/nombre_despliegue.sh"

# Interacción en terminal interactiva si no se indicaron opciones por línea de órdenes
if [[ -t 0 ]] && (( ! ACTUALIZAR )) && (( ! ACTUALIZAR_FRONTEND )); then
    echo ""
    echo "======================================================================"
    echo "  ⚙️  Configuración de la Plataforma"
    echo "======================================================================"

    # 1. Nombre comercial / público de la plataforma (APP_TITLE)
    if [[ -z "$APP_TITLE" ]]; then
        sugerencia_titulo=""
        if [[ -f "$PREFIX/.env" ]]; then
            sugerencia_titulo="$(grep -E '^\s*(APP_TITLE|NEXT_PUBLIC_APP_TITLE)\s*=' "$PREFIX/.env" | head -n 1 | cut -d= -f2- | tr -d ' "\r')"
        fi
        : "${sugerencia_titulo:=Aduana}"
        read -r -p "  * Nombre comercial / visible de la plataforma [$sugerencia_titulo]: " entrada_title
        APP_TITLE="${entrada_title:-$sugerencia_titulo}"
    fi

    # 2. Identificador técnico del despliegue (APP_NAME para systemd, nginx y logs)
    if [[ -z "$APP_NAME" ]]; then
        sugerencia_name="$(tr '[:upper:]' '[:lower:]' <<< "$APP_TITLE" | sed -E 's/[^a-z0-9_-]+/-/g; s/^-+|-+$//g' | cut -c1-32)"
        sugerencia_name="${sugerencia_name:-$(nombre_por_defecto "$PREFIX")}"
        if ! nombre_despliegue_valido "$sugerencia_name"; then
            sugerencia_name="$(nombre_por_defecto "$PREFIX")"
        fi
        while true; do
            read -r -p "  * Identificador técnico (systemd, nginx, logs) [$sugerencia_name]: " entrada_name
            candidato_name="${entrada_name:-$sugerencia_name}"
            if nombre_despliegue_valido "$candidato_name"; then
                APP_NAME="$candidato_name"
                break
            else
                echo "    -> Identificador no válido. Debe comenzar con letra y contener solo minúsculas, dígitos, '-' o '_' (máx. 32 caracteres)." >&2
            fi
        done
    fi

    # 3. Dominio FQDN donde se instalará (DOMAIN)
    if [[ -z "$DOMAIN" ]]; then
        sugerencia_domain=""
        if [[ -f "$PREFIX/.env" ]]; then
            sugerencia_domain="$(grep -E '^\s*(DOMAIN|NEXT_PUBLIC_DOMAIN)\s*=' "$PREFIX/.env" | head -n 1 | cut -d= -f2- | tr -d ' "\r')"
        fi
        : "${sugerencia_domain:=portal.example.com}"
        read -r -p "  * Dominio o FQDN donde se instalará (ej. aduana.tuempresa.com) [$sugerencia_domain]: " entrada_domain
        DOMAIN="${entrada_domain:-$sugerencia_domain}"
    fi
    echo "======================================================================"
    echo ""
fi

# El nombre acaba en rutas, unidades systemd y nginx (ver nombre_despliegue.sh).
if [[ -z "$APP_NAME" ]]; then
    APP_NAME="$(nombre_por_defecto "$PREFIX")"
    nombre_despliegue_valido "$APP_NAME" \
        || { echo "ERROR: el nombre de la carpeta '$APP_NAME' ($PREFIX) no sirve como nombre del despliegue (minúsculas, dígitos, '-' o '_', máx. 32); indicar uno con --name" >&2; exit 2; }
fi
nombre_despliegue_valido "$APP_NAME" \
    || { echo "ERROR: --name debe ser minúsculas, dígitos, '-' o '_' (máx. 32)" >&2; exit 2; }

: "${LOGDIR:=$LOGDIR_BASE/$APP_NAME}"
: "${APP_TITLE:=$(tr '[:lower:]' '[:upper:]' <<< "${APP_NAME:0:1}")${APP_NAME:1}}"
BACKEND_UNIT="${APP_NAME}-backend"
FRONTEND_UNIT="${APP_NAME}-frontend"
# Worker de aprovisionamiento (FNC-049, FNC-067): exige Redis con contraseña.
WORKER_UNIT="${APP_NAME}-worker"

# shellcheck source=deploy/unidades.sh
. "$PREFIX/deploy/unidades.sh"

# Comprobación de instalación previa existente
if (( ! FORCE )) && (( ! ACTUALIZAR )) && (( ! ACTUALIZAR_FRONTEND )); then
    if unidad_systemd_existe "$BACKEND_UNIT"; then
        if [[ -t 0 ]]; then
            echo ""
            echo "⚠️  AVISO: Ya existe una instalación previa en este servidor con las unidades de '${APP_NAME}' (${BACKEND_UNIT}.service)."
            echo "   - Para actualizar código de forma transparente usa: sudo ./deploy/install.sh --actualizar"
            echo "   - Para reinstalar de cero limpiando servicios usa:   sudo ./deploy/install.sh --force"
            echo ""
            read -r -p "¿Deseas sobrescribir y reiniciar los servicios existentes? [s/N]: " resp_sobrescribir
            case "${resp_sobrescribir,,}" in
                s|si|y|yes) echo "Continuando con la sobrescritura de servicios existentes..." ;;
                *) echo "Instalación cancelada para proteger los servicios existentes." >&2; exit 1 ;;
            esac
        else
            echo "Aviso: instalación previa detectada para '${APP_NAME}'; sobrescribiendo servicios de forma idempotente"
        fi
    fi
fi

# shellcheck source=deploy/servicio_bd.sh
. "$PREFIX/deploy/servicio_bd.sh"
# shellcheck source=deploy/motor_bd.sh
. "$PREFIX/deploy/motor_bd.sh"
# Motor del .env (FNC-146): elige el servicio y el cliente de BD. Sin valor
# válido se asume mysql (ADR-001); la validación estricta va más abajo.
DB_MOTOR="$(motor_bd_de_env "$PREFIX/.env")"
[[ "$DB_MOTOR" == postgresql ]] || DB_MOTOR=mysql
# shellcheck source=deploy/env_seguro.sh
. "$PREFIX/deploy/env_seguro.sh"
# shellcheck source=deploy/puertos.sh
. "$PREFIX/deploy/puertos.sh"
# shellcheck source=deploy/reinstalar.sh
. "$PREFIX/deploy/reinstalar.sh"
# shellcheck source=deploy/propiedad.sh
. "$PREFIX/deploy/propiedad.sh"
# Actualización transparente (FNC-159). Desde aquí, si --actualizar falla, el
# aviso de salida dice en qué estado quedaron los servicios y cómo reintentar
# (sin las opciones: pueden llevar credenciales, p. ej. --proxy).
# shellcheck source=deploy/actualizar.sh
. "$PREFIX/deploy/actualizar.sh"
if (( ACTUALIZAR )); then
    ACTUALIZAR_REINTENTO="sudo $PREFIX/deploy/install.sh --actualizar  (con las mismas opciones)"
    ACTUALIZAR_FASE=validacion
    trap actualizar_aviso_salida EXIT
elif (( ACTUALIZAR_FRONTEND )); then
    ACTUALIZAR_REINTENTO="sudo $PREFIX/deploy/install.sh --actualizar-frontend  (con las mismas opciones)"
    ACTUALIZAR_FASE=validacion
    trap actualizar_aviso_salida EXIT
fi
if [[ -n "$DB_SERVICE" ]]; then
    DB_SERVICE="$(servicio_bd_valido "$DB_SERVICE")" \
        || { echo "ERROR: --db-service debe ser un nombre de unidad (letras, dígitos, ':', '_', '.', '@' o '-'), p. ej. mariadb" >&2; exit 2; }
fi
# Puertos indicados por opción o entorno: se validan ya, antes de pedir root.
# Los del .env se validan al leerlo (paso 3).
for par in "WEB_PORT:--web-port" "API_PORT:--api-port"; do
    var=${par%%:*}
    if [[ -n "${!var}" ]] && ! puerto_servicio_valido "${!var}"; then
        echo "ERROR: ${par#*:} / ${var} debe ser un entero entre ${PUERTO_SERVICIO_MIN} y ${PUERTO_SERVICIO_MAX}" >&2
        exit 2
    fi
done
if [[ -n "$WEB_PORT" && -n "$API_PORT" ]] && (( 10#$WEB_PORT == 10#$API_PORT )); then
    echo "ERROR: --web-port y --api-port no pueden ser iguales" >&2
    exit 2
fi

log()  { printf "\n==> %s\n" "$1"; }
note() { printf "    %s\n" "$1"; }
die()  { printf "\nERROR: %s\n" "$1" >&2; exit 1; }

# ¿La versión de Node ($1, salida de `node --version`) cumple NODE_RANGO?
node_cumple_minimo() {
    local v=${1#v} mayor menor
    mayor=${v%%.*}; v=${v#*.}; menor=${v%%.*}
    [[ "$mayor" =~ ^[0-9]+$ && "$menor" =~ ^[0-9]+$ ]] || return 1
    (( 10#$mayor == NODE_MAJOR && 10#$menor >= NODE_MIN_MINOR )) \
        || (( 10#$mayor >= NODE_NEXT_MAJOR ))
}

trap 'die "falló en la línea $LINENO. Nada más se ha modificado."' ERR

resolve_python() {
    # Rutas del sistema explícitas: con un venv activo, `command -v python3`
    # devolvería su intérprete y el venv nuevo quedaría anidado.
    local candidate minor
    for candidate in /usr/bin/python3.13 /usr/bin/python3.12 /usr/bin/python3.11 \
                     /usr/local/bin/python3.12 /usr/local/bin/python3.11 \
                     /usr/bin/python3; do
        [[ -x "$candidate" ]] || continue
        minor=$("$candidate" -c 'import sys; print(sys.version_info[1])' 2>/dev/null) || continue
        if [[ -n "$minor" ]] && (( minor >= PY_MIN_MINOR )); then
            printf '%s' "$candidate"
            return 0
        fi
    done
    return 1
}

[[ $EUID -eq 0 ]] || die "hay que ejecutarlo como root (sudo)."
[[ -f "$PREFIX/run.py" && -f "$PREFIX/frontend/package.json" ]] \
    || die "no encuentro el proyecto en $PREFIX"

# --- Limpieza previa (solo con --force) ---------------------------------------
# Antes de modificar nada; sin --force no se pregunta ni se borra nada.
if (( FORCE )); then
    log "Limpieza de la instalación previa '$APP_NAME' (--force)"
    reinstalar_limpio "$APP_NAME" "$PREFIX" "$LOGDIR" "$SYSTEMD_DIR" "$NGINX_CONF_DIR" "$LOGDIR_BASE" \
        || die "limpieza cancelada; no se ha modificado nada."
fi

# --- 0. Proxy de salida ------------------------------------------------------
# Cada herramienta lo lee de un sitio distinto: dnf de su propio fichero, pip y
# npm del entorno o de su configuración. Se cubren los tres.
# El separador de credenciales es el último @: una contraseña puede contener
# ese carácter, y con el primero quedaría parte visible.
mask_proxy() { sed -E 's#(://).*@#\1***@#' <<< "$1"; }

if [[ -n "$PROXY_URL" ]]; then
    log "Proxy de salida"
    note "usando $(mask_proxy "$PROXY_URL")"

    export http_proxy="$PROXY_URL"  HTTP_PROXY="$PROXY_URL"
    export https_proxy="$PROXY_URL" HTTPS_PROXY="$PROXY_URL"
    export no_proxy="$NO_PROXY_LIST" NO_PROXY="$NO_PROXY_LIST"

    # dnf ignora las variables de entorno: hay que dejarlo en su configuración.
    if [[ -f /etc/dnf/dnf.conf ]] && ! grep -qE '^\s*proxy\s*=' /etc/dnf/dnf.conf; then
        cp /etc/dnf/dnf.conf "/etc/dnf/dnf.conf.bak-$(date +%s 2>/dev/null || echo prev)"
        printf 'proxy=%s\n' "$PROXY_URL" >> /etc/dnf/dnf.conf
        note "proxy añadido a /etc/dnf/dnf.conf (copia previa guardada)"
    fi

    if ! curl -fsS --max-time 15 --proxy "$PROXY_URL" -o /dev/null \
              https://pypi.org/simple/ 2>/dev/null; then
        die "el proxy no da salida a pypi.org; revisar la URL y las credenciales"
    fi
    note "salida a Internet comprobada"
else
    log "Proxy de salida"
    note "no configurado; se asume conexión directa"
fi

# --- 0b. Servicio de la base de datos ----------------------------------------
# Antes de los paquetes: decide el cliente de BD y las unidades systemd.
log "Servicio de la base de datos"
if [[ -n "$DB_SERVICE" ]]; then
    note "servicio de BD: $DB_SERVICE (indicado)"
elif DB_SERVICE="$(detectar_servicio_bd "$DB_MOTOR")"; then
    note "servicio de BD local: $DB_SERVICE (las unidades arrancan después)"
else
    DB_SERVICE=""
    note "sin servicio de BD local (BD remota): las unidades no dependen de ella"
fi

# --- 1. Paquetes -------------------------------------------------------------
if (( SKIP_PKGS )); then
    log "Paquetes del sistema (omitido por --skip-packages)"
    [[ -z "$PY_BIN" ]] && PY_BIN="$(resolve_python || true)"
    [[ -n "$PY_BIN" && -x "$PY_BIN" ]] \
        || die "no hay Python >= 3.${PY_MIN_MINOR}; ejecutar sin --skip-packages"
    note "usando $PY_BIN"
    node_cumple_minimo "$(node --version 2>/dev/null || true)" \
        || die "no hay Node ${NODE_RANGO}; ejecutar sin --skip-packages"
    note "usando Node $(node --version)"
else
    log "Paquetes del sistema"

    # Se reutiliza el Python del sistema si sirve, para no acumular versiones.
    if [[ -z "$PY_BIN" ]]; then
        PY_BIN="$(resolve_python || true)"
    fi
    if [[ -n "$PY_BIN" && -x "$PY_BIN" ]]; then
        note "$($PY_BIN --version) ya presente en $PY_BIN; no se instala otro"
        "$PY_BIN" -c 'import venv' 2>/dev/null || \
            die "$PY_BIN no tiene el módulo venv; instalar su paquete -devel"
    else
        # Rocky/RHEL 8 trae 3.6: hace falta un módulo de AppStream. Se prefiere 3.11
        # por ser el mínimo que el proyecto necesita.
        note "no hay Python >= 3.${PY_MIN_MINOR}; instalando python311"
        dnf -y module reset python311 >/dev/null 2>&1 || true
        dnf -y module enable python311 >/dev/null 2>&1 || true
        dnf -y install python311 python311-devel || \
            die "no se pudo instalar Python; revisar los repositorios AppStream"
        PY_BIN="$(resolve_python)" || die "Python instalado pero no localizado"
    fi

    if ! node_cumple_minimo "$(node --version 2>/dev/null || true)"; then
        note "instalando Node ${NODE_MAJOR}"
        if dnf -y module list "nodejs:${NODE_MAJOR}" >/dev/null 2>&1; then
            dnf -y module reset nodejs >/dev/null 2>&1 || true
            dnf -y module enable "nodejs:${NODE_MAJOR}"
            dnf -y install nodejs npm
        else
            # AppStream de Rocky/RHEL 8 o 9 puede no llegar a Node 22; NodeSource sí.
            note "el módulo nodejs:${NODE_MAJOR} no está; usando NodeSource"
            # curl y el script de NodeSource ya ven el proxy por el entorno.
            curl -fsSL "https://rpm.nodesource.com/setup_${NODE_MAJOR}.x" | bash -
            dnf -y install nodejs
        fi
        # Si ya había otro Node de dnf, `install` no lo cambia de versión.
        node_cumple_minimo "$(node --version 2>/dev/null || true)" \
            || die "Node $(node --version 2>/dev/null || echo ausente) no cumple ${NODE_RANGO}; cambiar con 'dnf module switch-to nodejs:${NODE_MAJOR}' o quitar el Node anterior"
    else
        note "Node $(node --version) ya presente"
    fi

    # cryptography, cffi, bcrypt y PyNaCl compilan si no hay rueda para la
    # plataforma. PyMySQL y ldap3 son puro Python: no hacen falta
    # mariadb-devel ni openldap-devel (FNC-125).
    note "cabeceras de compilación y nginx"
    dnf -y install gcc make openssl-devel libffi-devel nginx \
        || die "no se pudieron instalar los paquetes; revisar los repositorios"
    # Cliente de BD: opcional y acorde al motor y al servidor (FNC-125, FNC-146).
    instalar_cliente_bd "$DB_SERVICE" "$DB_MOTOR"
fi

# --- 2. Usuario de servicio --------------------------------------------------
log "Usuario de servicio"
if id "$SVC_USER" >/dev/null 2>&1; then
    note "$SVC_USER ya existe; no se modifica"
elif [[ "$CREATE_USER" == "1" ]]; then
    # Cuenta de servicio: sin shell y sin directorio propio, solo ejecuta los
    # servicios. Se crea únicamente porque se ha pedido.
    useradd --system --no-create-home --shell /sbin/nologin "$SVC_USER" \
        || die "no se pudo crear el usuario '$SVC_USER'"
    note "creado $SVC_USER (cuenta de sistema, sin shell)"
else
    die "el usuario '$SVC_USER' no existe.
    Indicar una cuenta existente con --user NOMBRE, o añadir --create-user
    para que el script la cree."
fi
SVC_GROUP="$(id -gn "$SVC_USER")"
note "los servicios correrán como $SVC_USER:$SVC_GROUP"

# --- 3. Carpeta del código y .env --------------------------------------------
# En sitio (FNC-129): se usa el código ya clonado en $PREFIX; no se copia.
log "Proyecto en $PREFIX (en sitio, sin copia)"

# Contiene credenciales de base de datos: root:<grupo de servicio> 640; los
# servicios lo leen por el grupo y la cuenta no puede reescribirlo (SEG-1).
# Nunca a través de un enlace (FNC-125): ver asegurar_env_prefijo. Si falta,
# se detiene pidiendo crearlo desde .env.example.
asegurar_env_prefijo "$PREFIX" root "$SVC_GROUP" "$PY_BIN" \
    || die "el .env de $PREFIX no es válido; ver el mensaje anterior."
# Puertos (FNC-127): el .env solo se consulta para WEB_PORT y API_PORT, línea
# a línea y sin cargarlo; asegurar_env_prefijo ya descartó un enlace.
WEB_PORT="$(resolver_puerto "$WEB_PORT" "$PREFIX/.env" WEB_PORT "$WEB_PORT_POR_DEFECTO")" \
    || die "WEB_PORT del .env debe ser un entero entre ${PUERTO_SERVICIO_MIN} y ${PUERTO_SERVICIO_MAX}"
API_PORT="$(resolver_puerto "$API_PORT" "$PREFIX/.env" API_PORT "$API_PORT_POR_DEFECTO")" \
    || die "API_PORT del .env debe ser un entero entre ${PUERTO_SERVICIO_MIN} y ${PUERTO_SERVICIO_MAX}"
(( WEB_PORT != API_PORT )) || die "WEB_PORT y API_PORT no pueden ser iguales (${WEB_PORT})"
note "puertos de loopback: frontend ${WEB_PORT}, backend ${API_PORT}"
# Portada institucional y presentación de producto (DIS-118)
# shellcheck source=deploy/portada_conf.sh
. "$PREFIX/deploy/portada_conf.sh"
PORTADA_ESTADO="$(aplicar_portada_instalador "$PORTADA_OPCION" "$PREFIX/.env")" \
    || die "falló la configuración de PORTADA_ACTIVA en el .env"
if [[ "$PORTADA_ESTADO" == "true" ]]; then
    note "portada institucional: ACTIVA (/portada y presentación disponibles)"
else
    note "portada institucional: INACTIVA (ingreso directo a /login en productivo)"
fi

# Guardar nombre de plataforma, identificador y dominio en .env
fijar_env_clave() {
    local archivo="$1" clave="$2" valor="$3"
    touch "$archivo"
    if grep -qE "^\s*${clave}=" "$archivo"; then
        sed -i -E "s|^\s*${clave}=.*|${clave}=${valor}|g" "$archivo"
    else
        echo "${clave}=${valor}" >> "$archivo"
    fi
}

fijar_env_clave "$PREFIX/.env" "APP_NAME" "$APP_NAME"
fijar_env_clave "$PREFIX/.env" "APP_TITLE" "$APP_TITLE"
fijar_env_clave "$PREFIX/.env" "NEXT_PUBLIC_APP_TITLE" "$APP_TITLE"
if [[ -n "$DOMAIN" && "$DOMAIN" != "_" ]]; then
    fijar_env_clave "$PREFIX/.env" "DOMAIN" "$DOMAIN"
    fijar_env_clave "$PREFIX/.env" "NEXT_PUBLIC_DOMAIN" "$DOMAIN"
fi

# Actualizar páginas de error corporativas con el dominio y nombre de la plataforma
for err_html in "$PREFIX/deploy/errors"/*.html; do
    [[ -f "$err_html" ]] || continue
    if [[ -n "$DOMAIN" && "$DOMAIN" != "_" ]]; then
        sed -i -E "s|<meta name=\"portal-domain\" content=\"[^\"]*\"|<meta name=\"portal-domain\" content=\"${DOMAIN}\"|g" "$err_html"
    fi
    if [[ -n "$APP_TITLE" ]]; then
        sed -i -E "s|<meta name=\"portal-title\" content=\"[^\"]*\"|<meta name=\"portal-title\" content=\"${APP_TITLE}\"|g" "$err_html"
    fi
done
# Vaultwarden y bind LDAP (FNC-068): mismas reglas que preflight; los valores
# los pone una persona en el .env, nunca el instalador.
# shellcheck source=deploy/secretos.sh
. "$PREFIX/deploy/secretos.sh"
if ! salida_vw="$(revisar_vaultwarden "$PREFIX/.env")"; then
    printf '%s\n' "$salida_vw" | sed 's/^/    /'
    die "Corregir las variables de Vaultwarden del .env (ver deploy/README.md)."
fi
printf '%s\n' "$salida_vw" | sed 's/^/    /'
# OIDC_* de Authelia (FNC-143): mismas reglas que preflight; el secreto no se imprime.
# shellcheck source=deploy/oidc.sh
. "$PREFIX/deploy/oidc.sh"
if ! salida_oidc="$(revisar_oidc "$PREFIX/.env")"; then
    printf '%s\n' "$salida_oidc" | sed 's/^/    /'
    die "Corregir las variables OIDC_* del .env (ver docs/operacion/AUTHELIA-OIDC.md)."
fi
printf '%s\n' "$salida_oidc" | sed 's/^/    /'
# Fuera de desarrollo la BD debe ser MySQL o PostgreSQL (FNC-134, FNC-146);
# mismo criterio que preflight.
if ! salida_motor="$(revisar_motor_bd "$PREFIX/.env")"; then
    printf '%s\n' "$salida_motor" | sed 's/^/    /'
    die "DB_ENGINE debe ser mysql o postgresql fuera de desarrollo (ver deploy/README.md)."
fi
printf '%s\n' "$salida_motor" | sed 's/^/    /'
# Conectores en código (FNC-229): el archivo real se crea desde la plantilla solo
# si no existe, 600 de la cuenta de servicio; nunca se pisa uno existente.
# shellcheck source=deploy/conectores_conf.sh
. "$PREFIX/deploy/conectores_conf.sh"
estado_conectores="$(preparar_conectores_yaml "$PREFIX" "$SVC_USER" "$SVC_GROUP")" \
    || die "no se pudo crear conectores/conectores.yaml desde la plantilla."
case "$estado_conectores" in
    creado) note "conectores/conectores.yaml creado desde la plantilla (600); llenar sus credenciales" ;;
    existente) note "conectores/conectores.yaml existente: no se toca" ;;
esac
# El código sigue de root (SEG-1): la cuenta solo recibe sus datos y registros.
entregar_datos_a_servicio "$PREFIX" "$LOGDIR" "$SVC_USER" "$SVC_GROUP" "${DATOS_SERVICIO[@]}" \
    || die "no se pudieron entregar los datos a $SVC_USER; ver el mensaje anterior."
note "código de root; datos y registros de $SVC_USER"

# --- 4 y 5. Dependencias ------------------------------------------------------
# Las usan la instalación completa y --actualizar (con los servicios detenidos).
instalar_dependencias() {
    # --- 4. Backend --------------------------------------------------------------
    # venv, node_modules y .next los crea y posee root (SEG-1); los servicios
    # solo los leen (ProtectSystem=strict ya les impide escribir en el prefijo).
    log "Backend (venv y dependencias)"
    "$PY_BIN" -m venv "$PREFIX/venv"
    # El proxy se pasa a pip explícitamente, además del entorno.
    PIP_PROXY_ARG=()
    [[ -n "$PROXY_URL" ]] && PIP_PROXY_ARG=(--proxy "$PROXY_URL")
    "$PREFIX/venv/bin/pip" install --quiet "${PIP_PROXY_ARG[@]}" \
        --upgrade pip wheel
    "$PREFIX/venv/bin/pip" install --quiet "${PIP_PROXY_ARG[@]}" \
        -r "$PREFIX/requirements.txt" \
        || die "fallo instalando dependencias de Python"
    note "venv listo en $PREFIX/venv"

    # --- 5. Frontend -------------------------------------------------------------
    construir_frontend
}

# Frontend: npm ci, next build y estáticos (instalación, --actualizar y
# --actualizar-frontend, FNC-162).
construir_frontend() {
    log "Frontend (dependencias y build)"
    pushd "$PREFIX/frontend" >/dev/null
    # A npm también se le pasa el proxy por línea de órdenes.
    NPM_PROXY_ARG=()
    if [[ -n "$PROXY_URL" ]]; then
        NPM_PROXY_ARG=(--proxy "$PROXY_URL" --https-proxy "$PROXY_URL"
                       --noproxy "$NO_PROXY_LIST")
        note "npm usará el proxy"
    fi
    npm ci --no-audit --no-fund "${NPM_PROXY_ARG[@]}" \
        || die "fallo en npm ci"
    npm run build \
        || die "fallo en 'next build' (si es por memoria, añadir swap)"

    # El build standalone no copia los estáticos ni public/: hay que ponerlos donde
    # server.js los espera, o la página carga sin CSS ni imágenes.
    cp -r .next/static .next/standalone/.next/static
    [[ -d public ]] && cp -r public .next/standalone/public
    popd >/dev/null
    note "build en $PREFIX/frontend/.next/standalone"
}

# --- Solo el frontend (--actualizar-frontend, FNC-162) --------------------------
if (( ACTUALIZAR_FRONTEND )); then
    actualizar_frontend_validar() {
        [[ -f "${SYSTEMD_DIR}/${FRONTEND_UNIT}.service" ]] \
            || die "no hay instalación previa (falta ${FRONTEND_UNIT}.service): correr install.sh sin opciones"
        [[ -f "$PREFIX/frontend/package-lock.json" ]] \
            || die "falta frontend/package-lock.json (¿hiciste git pull en $PREFIX?)"
    }
    actualizar_frontend_construir() { construir_frontend; }
    trap 'die "falló en la línea $LINENO."' ERR
    actualizar_frontend_despliegue "$FRONTEND_UNIT"
    cat <<FIN

Frontend actualizado y en marcha. Backend, worker, base de datos, nginx,
unidades systemd y .env no se tocaron.
FIN
    exit 0
fi

# Esquema de la BD: fuera de desarrollo lo crean SOLO las migraciones
# (FNC-160). Lo usan la instalación nueva (FNC-178) y --actualizar. Es
# idempotente: con la BD al día no hace nada.
migrar_bd() {
    log "Migraciones de la base de datos (alembic upgrade head)"
    ( cd "$PREFIX" && "$PREFIX/venv/bin/alembic" upgrade head ) \
        || die "falló 'alembic upgrade head' (ver el error de arriba; BD existente de ADUANA: antes, una vez, alembic stamp 0001)"
    note "migraciones al día"
}

# --- Actualización (--actualizar, FNC-159) ------------------------------------
# validar → detener → dependencias → migrar → arrancar (deploy/actualizar.sh).
if (( ACTUALIZAR )); then
    actualizar_validar() {
        local unit
        for unit in "$BACKEND_UNIT" "$FRONTEND_UNIT" "$WORKER_UNIT"; do
            [[ -f "${SYSTEMD_DIR}/${unit}.service" ]] \
                || die "no hay instalación previa (falta ${unit}.service): correr install.sh sin --actualizar"
        done
        # .env, variables, BD y Redis alcanzables, Python, Node, disco, salida
        # a Internet, unidades y puertos (en uso por los propios servicios).
        ( cd "$PREFIX" && APP_NAME="$APP_NAME" SVC_USER="$SVC_USER" \
              WEB_PORT="$WEB_PORT" API_PORT="$API_PORT" PROXY_URL="$PROXY_URL" \
              bash "$PREFIX/deploy/preflight.sh" --actualizar ) \
            || die "las validaciones previas fallaron (puntos FALTA de arriba)"
    }
    actualizar_dependencias() { instalar_dependencias; }
    actualizar_migrar() { migrar_bd; }
    # Pasado el paso 1 ya se modificó algo: el mensaje genérico no lo niega.
    trap 'die "falló en la línea $LINENO."' ERR
    actualizar_despliegue "$BACKEND_UNIT" "$WORKER_UNIT" "$FRONTEND_UNIT" "$API_PORT"
    cat <<FIN

Actualización terminada: validaciones, servicios detenidos, dependencias,
frontend, migraciones y servicios en marcha. nginx, unidades systemd y .env
no se tocaron.
FIN
    exit 0
fi

instalar_dependencias
# Antes de arrancar los servicios: el backend no crea tablas fuera de
# desarrollo y arrancaría sin esquema (FNC-178).
migrar_bd

# --- 6. Servicios ------------------------------------------------------------
log "Servicios systemd"
render() {
    # Sustituye los marcadores de una plantilla. '|' como separador, así que los
    # valores no pueden contenerlo (las rutas no lo hacen).
    sed -e "s|@APP_NAME@|${APP_NAME}|g" \
        -e "s|@APP_TITLE@|${APP_TITLE}|g" \
        -e "s|@PREFIX@|${PREFIX}|g" \
        -e "s|@LOGDIR@|${LOGDIR}|g" \
        -e "s|@SVC_USER@|${SVC_USER}|g" \
        -e "s|@SVC_GROUP@|${SVC_GROUP}|g" \
        -e "s|@DOMAIN@|${DOMAIN:-_}|g" \
        "$1" | aplicar_servicio_bd "$DB_SERVICE" | aplicar_puertos "$WEB_PORT" "$API_PORT"
}

render "$PREFIX/deploy/backend.service.tmpl"  > "${SYSTEMD_DIR}/${BACKEND_UNIT}.service"
render "$PREFIX/deploy/frontend.service.tmpl" > "${SYSTEMD_DIR}/${FRONTEND_UNIT}.service"
render "$PREFIX/deploy/worker.service.tmpl"   > "${SYSTEMD_DIR}/${WORKER_UNIT}.service"
note "instaladas ${BACKEND_UNIT}.service, ${FRONTEND_UNIT}.service y ${WORKER_UNIT}.service"

# Un marcador sin sustituir dejaría la unidad inservible.
if grep -l "@[A-Z_]*@" "${SYSTEMD_DIR}/${BACKEND_UNIT}.service" \
        "${SYSTEMD_DIR}/${FRONTEND_UNIT}.service" \
        "${SYSTEMD_DIR}/${WORKER_UNIT}.service" 2>/dev/null; then
    die "quedaron marcadores sin sustituir en las unidades"
fi

systemctl daemon-reload
# Si una instalación previa agotó los reinicios del worker (StartLimitBurst),
# se limpia ese estado para que vuelva a arrancar; sin efecto si no lo hay.
systemctl reset-failed "$WORKER_UNIT" >/dev/null 2>&1 || true
systemctl enable "$BACKEND_UNIT" "$FRONTEND_UNIT" "$WORKER_UNIT"
# restart y no solo `enable --now`: un servicio ya activo seguiría con el
# código anterior (FNC-153).
systemctl restart "$BACKEND_UNIT" "$FRONTEND_UNIT" "$WORKER_UNIT"
sleep 3
for unit in "$BACKEND_UNIT" "$FRONTEND_UNIT" "$WORKER_UNIT"; do
    systemctl is-active --quiet "$unit" \
        && note "$unit activo" \
        || { journalctl -u "$unit" -n 20 --no-pager; die "$unit no arrancó"; }
done

# --- 7. Reverse proxy --------------------------------------------------------
log "nginx"
conf="${NGINX_CONF_DIR}/${APP_NAME}.conf"
# Un .conf editado a mano no se pierde: se pregunta o se conserva (FNC-153).
# shellcheck source=deploy/nginx_conf.sh
. "$PREFIX/deploy/nginx_conf.sh"
conf_plantilla="$(mktemp)"
render "$PREFIX/deploy/nginx.conf.tmpl" > "$conf_plantilla"
accion_conf="$(decidir_conf_nginx "$conf" "$conf_plantilla" "$NGINX_MODO")"
aplicar_conf_nginx "$conf" "$conf_plantilla" "$accion_conf" \
    || { rm -f "$conf_plantilla"; die "no se pudo escribir $conf"; }
rm -f "$conf_plantilla"
if [[ "$accion_conf" != conservar && -z "$DOMAIN" ]]; then
    note "falta ajustar server_name y certificados en $conf"
fi

if command -v getenforce >/dev/null 2>&1 && [[ "$(getenforce)" == "Enforcing" ]]; then
    # Sin este booleano nginx no puede conectar con los upstream y responde 502.
    setsebool -P httpd_can_network_connect 1
    note "SELinux: httpd_can_network_connect activado"
fi

if nginx -t 2>/dev/null; then
    systemctl enable --now nginx
    systemctl reload nginx
    note "nginx recargado"
else
    nginx -t || true
    note "AVISO: 'nginx -t' falla — revisar $conf (certificados, server_name)"
fi

if systemctl is-active --quiet firewalld; then
    firewall-cmd --permanent --add-service=https >/dev/null 2>&1 || true
    firewall-cmd --permanent --add-service=http  >/dev/null 2>&1 || true
    firewall-cmd --reload >/dev/null 2>&1 || true
    note "firewalld: http y https permitidos"
fi

# --- Resumen -----------------------------------------------------------------
cat <<FIN

Instalación terminada.

  plataforma ${APP_TITLE} (${APP_NAME})
  dominio    https://${DOMAIN:-_}
  backend    ${PREFIX} (127.0.0.1:${API_PORT})
  frontend   ${PREFIX}/frontend (127.0.0.1:${WEB_PORT})
  worker     ${WORKER_UNIT} (no escucha; journalctl -u ${WORKER_UNIT} -f)
  registros  ${LOGDIR}, journalctl -u ${BACKEND_UNIT} -f

Actualizar más adelante:  sudo git -C ${PREFIX} pull && sudo ${PREFIX}/deploy/install.sh --actualizar

Pendiente:
  1. Certificados y server_name en ${conf}
     (las migraciones ya se aplicaron: FNC-178; BD heredada de ADUANA sin
     Alembic: antes, una vez, venv/bin/alembic stamp 0001)
  2. Primer superadmin (instalación nueva) o cambiar la contraseña de \`admin\` (FNC-003):
       cd ${PREFIX} && sudo -u ${SVC_USER} venv/bin/flask --app run:app cuentas superadmin [--restablecer]
  3. Comprobar:  curl -s localhost:${API_PORT}/api/v1/auth/context
                 curl -s -o /dev/null -w '%{http_code}\\n' localhost:${WEB_PORT}/login

Los puertos ${API_PORT} y ${WEB_PORT} escuchan solo en loopback a propósito: todo el
tráfico entra por nginx (TLS, cabeceras de seguridad y páginas de error).
FIN
