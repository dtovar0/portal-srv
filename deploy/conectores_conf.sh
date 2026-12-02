# shellcheck shell=bash
#
# Archivo real de los conectores en código (FNC-229). Lo carga install.sh con
# `.`; no se ejecuta sola.
#
# `conectores/conectores.example.yaml` (versionado) es la plantilla y
# `conectores/conectores.yaml` el archivo real de cada instalación, con las
# credenciales en valor; no se versiona. El instalador lo crea copiando la
# plantilla SOLO si no existe: nunca pisa uno existente (ni lo toca, aunque sea
# un enlace). Queda <usuario de servicio>:<grupo> 600: solo el servicio que lo
# lee; el código de la carpeta sigue siendo de root.

CONECTORES_PLANTILLA="conectores/conectores.example.yaml"
CONECTORES_REAL="conectores/conectores.yaml"

# preparar_conectores_yaml PREFIJO USUARIO GRUPO
# Imprime el resultado: creado, existente o sin-plantilla.
preparar_conectores_yaml() {
    local prefijo="$1" usuario="$2" grupo="$3"
    local plantilla="$prefijo/$CONECTORES_PLANTILLA" real="$prefijo/$CONECTORES_REAL"
    if [[ -e "$real" || -L "$real" ]]; then
        printf 'existente\n'
        return 0
    fi
    if [[ ! -f "$plantilla" || -L "$plantilla" ]]; then
        printf 'sin-plantilla\n'
        return 0
    fi
    # umask 077 y `cp -n`: nace 600 y nunca sustituye un archivo que aparezca
    # entre la comprobación y la copia.
    (umask 077 && cp -n --no-preserve=mode,ownership -- "$plantilla" "$real") || return 1
    chown -h "$usuario:$grupo" "$real" && chmod 600 "$real" || return 1
    printf 'creado\n'
}
