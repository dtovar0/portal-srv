# Despliegue

Dos servicios tras un reverse proxy y un worker en segundo plano:

| Servicio | Escucha | Sirve |
|---|---|---|
| `<nombre>-backend` (Flask/Gunicorn) | loopback:5001 | API `/api/v1` |
| `<nombre>-frontend` (Next.js) | loopback:3000 | La interfaz |
| `<nombre>-worker` (`flask provisioning worker`, RQ) | no escucha | Otorgar y revocar accesos con reintentos (FNC-049, ADR-003) |

`<nombre>` lo define `--name`; por defecto, el nombre de la carpeta del código (FNC-129).

Nginx enruta `/api/` al backend y el resto al frontend. Ambos van
bajo el mismo dominio a propósito: así la cookie de sesión que emite Flask
llega al frontend sin CORS, y Authelia sigue siendo la autoridad de
autenticación.

## Instalación automatizada (Rocky/RHEL 8 o 9)

- **En sitio** (FNC-129): se clona el repositorio donde se instalará, normalmente `/opt/<nombre>`, y el instalador se corre ahí.
- El instalador instala dependencias, compila, **aplica las migraciones** (`alembic upgrade head`, FNC-178) y configura servicios: usa el código de esa carpeta y **no copia nada** a otro lugar. La BD y su usuario deben existir.
- El nombre por defecto es el de la carpeta (`/opt/portal` → `portal`); `--name` lo cambia.
- `--prefix` ya no existe: si se pasa, termina con código 2.
- Antes de instalar, crear `.env` en la carpeta a partir de `.env.example` y rellenar las credenciales.
- **Actualizar** = `sudo git -C /opt/<nombre> pull` + `sudo ./deploy/install.sh --actualizar` (FNC-153; no hace falta `safe.directory`: el código es de root).

```bash
sudo git clone <url-del-repositorio> /opt/portal
cd /opt/portal
./deploy/preflight.sh                              # evaluación, no modifica nada
sudo ./deploy/install.sh --domain portal.ejemplo.com

# Actualizar (valida, detiene, dependencias, migra y arranca; no toca nginx ni unidades)
sudo git -C /opt/portal pull
sudo /opt/portal/deploy/install.sh --actualizar
```

### Actualizar sin reinstalar (FNC-153, FNC-159)

`--actualizar` sigue este orden, con un mensaje `[n/6]` por paso (`deploy/actualizar.sh`):

| Paso | Qué hace | Si falla |
|---|---|---|
| 1. Validaciones | Las del instalador (`.env`, puertos, Vaultwarden, OIDC, motor de BD) y `preflight.sh --actualizar` (BD y Redis alcanzables, Python, Node, disco, salida a Internet, unidades instaladas; puertos en uso solo por los propios servicios) | Nada se detiene ni se cambia; los servicios siguen con la versión anterior |
| 2. Detener | `systemctl stop` de frontend, worker y backend; comprueba que ninguno siga activo | Se detiene ahí |
| 3. Respaldo | No hay respaldo automático de la BD (`docs/operacion/RESPALDOS.md`): solo se avisa | — |
| 4. Dependencias | `pip install -r requirements.txt`, `npm ci` + `next build` | Servicios **detenidos** |
| 5. Migraciones | `alembic upgrade head` | Servicios **detenidos**; se muestra el error (la migración fallida se revierte) |
| 6. Arrancar | `systemctl start`, espera a que queden activos y pide `/api/v1/auth/context` al backend | Muestra las últimas líneas del journal de la unidad que falló |

- Motivo del orden: la app crea tablas al arrancar; un servicio que arrancaba con el código nuevo antes de migrar creaba la tabla y la migración fallaba con `DuplicateTable` (FNC-159).
- Si falla del paso 2 al 5, los servicios quedan detenidos **a propósito**: el código nuevo no arranca sobre un esquema viejo. Nunca se borran datos. Se corrige la causa y se repite `sudo ./deploy/install.sh --actualizar` (seguro: no repite migraciones).
- No toca paquetes, usuario, unidades systemd, `/etc/nginx/conf.d/<nombre>.conf`, firewall ni `.env`. Exige una instalación previa.
- `preflight.sh --actualizar` también se puede correr a mano antes de actualizar.
- Sin `--actualizar` (instalación completa) los servicios también se reinician: antes un servicio ya activo seguía con el código anterior.

### nginx editado a mano (FNC-153)

- Si `<nombre>.conf` existe y es distinto de la plantilla, en una terminal se pregunta: **[C]onservar** (por defecto) o **[r]eemplazar**.
- Sin terminal se conserva. `--nginx-conf conservar|reemplazar` fija la respuesta.
- Reemplazar guarda `<nombre>.conf.bak-AAAAMMDD-HHMMSS`; conservar deja la plantilla en `<nombre>.conf.nuevo` para comparar (ninguno termina en `.conf`: nginx no los carga).

### Propiedad de la carpeta (FNC-129, SEG-1)

- El código es de **root** y sin escritura de grupo ni de otros: `deploy/`, `.git/`, `app/`, `frontend/`, `requirements.txt`, etc.
- `venv/`, `frontend/node_modules/` y `frontend/.next/` los crea root (`umask 022`); los servicios solo los leen.
- La cuenta de servicio solo es dueña de lo que escribe: `instance/`, `uploads/`, `storage/`, `backups/` (si existen) y el directorio de registros.
- `.env`: `root:<grupo de servicio>`, 640.
- Antes de cargar nada, `install.sh` se niega a seguir si el código o una carpeta superior no son de root o tienen escritura de grupo u otros, y dice cómo corregirlo (`sudo chown -R root:root <carpeta> && sudo chmod -R go-w <carpeta>`).
- Un `sudo git clone` normal ya cumple.
- Motivo: si la cuenta de servicio pudiera editar el código, el siguiente `sudo install.sh` ejecutaría su código como root.
- Next en ejecución no escribe en `.next` (`ProtectSystem=strict` ya lo impedía).
- Prueba: `pytest tests/deploy/test_propiedad_codigo.py`.

`preflight.sh` termina con código 1 si encuentra algo bloqueante. Revisa:

- Distribución y arquitectura
- Espacio (2 GB) y memoria (1 GB; `next build` es lo que más consume)
- Python **3.11 o superior** con `venv`, y Node `^22.13.0 || >=24.0.0` (FNC-073)
- Cabeceras de compilación (`gcc`, `openssl-devel`, `libffi-devel`), que
  `cryptography`, `cffi`, `bcrypt` y `PyNaCl` necesitan si no hay rueda
  binaria para la plataforma; PyMySQL y ldap3 son puro Python (FNC-125)
- Servicio de BD local detectado (`mysqld`, `mariadb` o `mysql`), o ninguno
  si la BD es remota
- Conectividad real con la base de datos y con Redis, leyendo `.env`; Redis
  es **obligatorio** (lo exige el worker), `REDIS_HOST` debe ser un nombre de
  host y `REDIS_PASS` debe tener valor (no se imprime)
- Que `SECRET_KEY` esté definida
- Puertos del backend y del frontend libres (por defecto 5001 y 3000; ver «Puertos»)
- nginx, SELinux (`httpd_can_network_connect`) y firewalld

`install.sh` acepta `--name`, `--logdir`, `--title`, `--user`, `--domain`,
`--python`, `--proxy`, `--no-proxy`, `--db-service`, `--web-port`,
`--api-port`, `--create-user`, `--skip-packages` y `--force`/`--reinstall`. Es idempotente: repetirlo actualiza la instalación, sin preguntar nada.

- Prueba: `pytest tests/deploy/test_instalar_en_sitio.py`.

### El `.env` vive en la carpeta del código

- El instalador **nunca crea, sobrescribe ni borra** `<carpeta>/.env` (FNC-125, FNC-129).
- Si no existe, se detiene pidiendo crearlo desde `.env.example`.
- Debe ser un **archivo regular**: si es un enlace simbólico, un directorio o tiene otro enlace duro, el instalador se detiene.
- Queda `root:<grupo de servicio>` con 640: backend y worker lo leen por el grupo (`EnvironmentFile=` lo lee systemd como root; `load_dotenv` de la app, por el grupo).
- Dueño y permisos se aplican sobre el archivo ya abierto sin seguir enlaces (`O_NOFOLLOW` + `fchown`/`fchmod`).
- Prueba: `pytest tests/deploy/test_env_seguro_sh.py`.

### `conectores/conectores.yaml` (FNC-229)

- Es el archivo **real** de los conectores en código, con las credenciales; no se versiona. La plantilla es `conectores/conectores.example.yaml`.
- El instalador lo crea copiando la plantilla **solo si no existe** (nunca pisa uno existente ni toca un enlace), con dueño la cuenta de servicio y permisos 600; después hay que llenar sus credenciales.
- El chequeo de propiedad del código (`codigo_protegido`) lo exceptúa, como al `.env`.
- Tras actualizar desde una versión anterior, si el archivo no existe, crearlo desde la plantilla y pasar la referencia o los valores de cada conector.
- Prueba: `pytest tests/deploy/test_conectores_conf_sh.py`.

### Reinstalación limpia (`--force`)

- **Cuándo:** una instalación previa del mismo nombre quedó a medias o mal (unidades rotas, `venv` o build corruptos).
- `--reinstall` es un alias.
- Antes de borrar, muestra la lista exacta y pide escribir el nombre de la instalación; si no coincide o no hay terminal, aborta sin tocar nada.
- **Borra** (solo de `<nombre>`): unidades `<nombre>-backend`, `-frontend` y `-worker` (las detiene, deshabilita y hace `daemon-reload`), `/etc/nginx/conf.d/<nombre>.conf`, `venv/`, `frontend/node_modules/`, `frontend/.next/` y el directorio de registros.
- **Nunca toca:** `.env`, código, `.git`, base de datos, Redis, cuenta de servicio, `instance/`, `backups/`, `uploads/` ni `storage/`.
- Valida nombre y rutas antes de borrar, y otra vez justo antes de cada `rm` (una carpeta que pasa por un enlace detiene la limpieza).
- Con `--force`, `--logdir` debe estar bajo `/var/log/` y terminar en `/<nombre>`.
- Después sigue la instalación normal.
- Sin `--force` no se pregunta ni se borra nada.
- Prueba: `pytest tests/deploy/test_reinstalar_sh.py`.

```bash
sudo ./deploy/install.sh --force
```

### Puertos del backend y del frontend

- `--web-port` (frontend Next.js, por defecto `3000`) y `--api-port` (backend Gunicorn, por defecto `5001`) (FNC-127).
- Precedencia: opción > variable `WEB_PORT`/`API_PORT` > `<carpeta>/.env` > por defecto.
- Del `.env` solo se leen esas dos líneas (sin cargarlo ni imprimir nada más).
- Enteros de 1024 a 65535 y distintos entre sí; si no, el instalador se detiene.
- Siempre en loopback (`127.0.0.1`): solo cambia el número. nginx, las unidades y el `BACKEND_URL` del SSR usan el mismo valor.
- `preflight.sh` comprueba los mismos puertos (entorno > `.env` > por defecto).
- Caso típico: Grafana ya ocupa el 3000.

```bash
WEB_PORT=3100 APP_NAME=portal ./deploy/preflight.sh
sudo ./deploy/install.sh --name portal --web-port 3100 …
```

- Prueba: `pytest tests/deploy/test_puertos_sh.py`.

### Servicio de la base de datos

- Backend y worker arrancan después del servicio de BD local: `@DB_SERVICE@` en las plantillas (FNC-125).
- Detección según `DB_ENGINE` (FNC-146): con `mysql`, en este orden `mysqld.service`, `mariadb.service`, `mysql.service` (los alias no cuentan); con `postgresql`, `postgresql.service` y, si no está, el de PGDG de versión mayor (`postgresql-17.service`, FNC-148).
- Sin ninguno (BD remota): la dependencia se quita de `After=`/`Wants=`.
- Forzarlo: `--db-service mariadb` (o `DB_SERVICE=mariadb`); se valida como nombre de unidad.
- Cliente de BD (opcional, para respaldos): solo si no hay uno. Con `mysql`: paquete `mariadb` con MariaDB y `mysql` en los demás casos (en el9 chocan). Con `postgresql`: `psql` del paquete `postgresql`. Si falla, es un aviso y sigue.
- Prueba: `pytest tests/deploy/test_servicio_bd_sh.py`.

### Nombre del despliegue

`--name` define todo lo que lleva el nombre, de una sola vez:

```bash
sudo ./deploy/install.sh --name portal --domain portal.ejemplo.com
```

| Qué | Valor |
|---|---|
| Unidades systemd | `portal-backend`, `portal-frontend`, `portal-worker` |
| Carpeta del código (prefijo) | La clonada, p. ej. `/opt/portal` |
| Registros | `/var/log/portal` |
| Log de eventos | Con `DEBUG_EVENTOS=true` en el `.env`: `/var/log/portal/eventos.log` (o la carpeta de `LOG_DIR`) y el journal (`journalctl -u portal-backend -f`); el worker, solo en el journal de `portal-worker`. Permisos 0600; retención 5 copias de 5 MB (se descarta lo más antiguo) |
| Config de nginx | `/etc/nginx/conf.d/portal.conf` |
| Upstreams de nginx | `portal_api`, `portal_web` |

Los registros se ajustan aparte con `--logdir`; `--title` cambia
solo el texto de `Description=`. Sin `--name`, el nombre es el de la carpeta;
si no es válido, el instalador se detiene pidiendo `--name`. El nombre admite minúsculas, dígitos, `-` y
`_`, hasta 32 caracteres: acaba en rutas, unidades systemd y nombres de
upstream, y debe ser válido en los tres.

Para que `preflight.sh` compruebe otro nombre que el de la carpeta:

```bash
APP_NAME=portal ./deploy/preflight.sh
```

### Usuario de servicio

El script **no crea cuentas por defecto**. Usa la que indique `--user`, y si se
omite, la que invoca sudo:

```bash
sudo ./deploy/install.sh --user www-data      # cuenta existente
```

Si la cuenta no existe, aborta indicando cómo proceder. Para que la cree —una
cuenta de sistema sin shell ni directorio propio— hay que pedirlo:

```bash
sudo ./deploy/install.sh --user portal --create-user
```

Sobre una cuenta que ya existe, `--create-user` no la modifica. El grupo se
toma del que tenga el usuario, sin asumir que coincida con su nombre.

### Servidor detrás de un proxy corporativo

Si el servidor no tiene salida directa a Internet, hay que indicar el proxy o
la instalación fallará al descargar paquetes:

```bash
PROXY_URL=http://proxy.empresa.com:3128 ./deploy/preflight.sh
sudo ./deploy/install.sh --proxy http://proxy.empresa.com:3128 \
                        --no-proxy localhost,.empresa.com
```

Cada herramienta lee el proxy de un sitio distinto, y el script cubre los tres:

| Herramienta | De dónde lo lee |
|---|---|
| `dnf` | `/etc/dnf/dnf.conf` — ignora las variables de entorno |
| `pip` | `--proxy` por línea de órdenes |
| `npm` | `--proxy` / `--https-proxy` por línea de órdenes |

Los dos últimos se pasan explícitamente porque `sudo -u` no hereda el entorno
del invocador. Antes de tocar `dnf.conf` se guarda una copia.

`preflight.sh` comprueba la salida real contra pypi.org y el registro de npm, y
enmascara las credenciales del proxy al mostrarlas.

Si el proxy usa autenticación, conviene exportar `PROXY_URL` en lugar de pasar
`--proxy` en la orden, para que la contraseña no quede en el historial de bash:

```bash
export PROXY_URL='http://usuario:clave@proxy.empresa.com:3128'
sudo -E ./deploy/install.sh --domain portal.ejemplo.com
```

### Notas propias de Rocky/RHEL 8

- **Python**: el proyecto funciona con 3.11 o superior, y el instalador
  reutiliza el intérprete que ya haya en el servidor para no acumular
  versiones. Solo si no encuentra ninguno válido instala `python311` desde
  AppStream (Rocky 8 trae 3.6 de serie). Con `--python /ruta/al/python` se
  fuerza uno concreto.
- **Node 22** puede no estar en AppStream según la versión menor de Rocky; si
  falta el módulo, el script cae al repositorio de NodeSource.
- **SELinux** en `Enforcing` impide que nginx conecte con los upstream locales,
  y responde 502 sin explicación clara. El script activa
  `httpd_can_network_connect`.
- **firewalld** suele venir activo: el script permite `http` y `https`.

### Notas propias de RHEL 9 (el9)

- **Servicios**: MySQL es `mysqld.service`, MariaDB `mariadb.service` y Redis `redis.service`; el instalador detecta el de la BD.
- **Python 3.12**: paquete `python3.12` (no es módulo); si `cryptography` no trae rueda para la plataforma, instalar `python3.12-devel`.
- **Node 24** en `/usr/bin/node` cumple el rango; el instalador no instala otro.
- **Redis 6.2**: la configuración está en `/etc/redis/redis.conf` o `/etc/redis.conf` según el paquete (`requirepass` y `bind` de loopback van ahí).

## Instalación manual

```bash
# Backend — sirve cualquier Python >= 3.11
python3.11 -m venv venv          # o python3.12, el que tengas
venv/bin/pip install -r requirements.txt

# Frontend
cd frontend && npm ci && npm run build
```

El build usa `output: standalone`, así que el servicio arranca
`.next/standalone/server.js` — **`next start` no funciona con esa
configuración** y Next lo advierte al arrancar.

`standalone` **no copia los estáticos**, hay que ponerlos donde `server.js` los
busca, o la interfaz carga sin CSS:

```bash
cp -r frontend/.next/static frontend/.next/standalone/.next/static
[ -d frontend/public ] && cp -r frontend/public frontend/.next/standalone/
```

`server.js` resuelve esas rutas relativas a su propio directorio, por eso la
unidad systemd usa `WorkingDirectory=.../.next/standalone`.

### Worker de aprovisionamiento

Plantilla `deploy/worker.service.tmpl` → unidad `<nombre>-worker`
(FNC-067). Corre `venv/bin/flask --app run:app provisioning worker` con la
misma cuenta de servicio y el mismo `.env` que el backend.

| Aspecto | Valor |
|---|---|
| Requisitos | MySQL migrado, Redis con `requirepass` y `REDIS_PASS` en el `.env` (SEG-29); sin ellos sale con código 1 |
| Redis | En el mismo servidor, escuchando **solo en loopback** y con `REDIS_HOST=localhost` (SEC-CFG-08) |
| Orden de arranque | Después de la red, el servicio de BD local detectado (`mysqld`, `mariadb` o `mysql`; ninguno si es remota) y `redis.service` |
| Reinicio | `Restart=on-failure` cada 30 s; tras 10 fallos en 15 min queda en `failed` |
| Apagado | `SIGTERM` termina el intento en curso; `TimeoutStopSec=630` (600 s máx. de intento + 30 s de margen) y después `SIGKILL` |
| Registros | journald: `journalctl -u <nombre>-worker -f` |
| Endurecimiento | Sin privilegios ni capacidades, `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, `PrivateDevices`, kernel y cgroups protegidos, solo familias `AF_UNIX`/`AF_INET`/`AF_INET6`; no escribe en disco |

**Redis remoto (excepción):** solo con TLS hacia Redis y aprobación del dueño
registrada. La app aún no habla TLS con Redis, así que hoy no se admite: hace
falta antes una tarea de backend. Una conexión en claro por la red expondría
`REDIS_PASS` y los mensajes de la cola.

Tras agotar los reinicios:

```bash
sudo systemctl reset-failed <nombre>-worker && sudo systemctl start <nombre>-worker
```

Reversión: `sudo systemctl disable --now <nombre>-worker` (los trabajos quedan en
la BD y se retoman al volver a arrancarlo).

### Servicios y nginx

En `deploy/` solo hay **plantillas**; `install.sh` las rellena y las instala. A mano, sustituir los marcadores `@...@` (por ejemplo `@APP_NAME@`, `@PREFIX@`, `@DB_SERVICE@`) con los mismos valores que usaría `install.sh`; sin BD local, quitar `@DB_SERVICE@` de `After=`/`Wants=` (y la línea `Wants=` si queda vacía):

| Plantilla | Destino |
|---|---|
| `backend.service.tmpl` | `/etc/systemd/system/<nombre>-backend.service` |
| `frontend.service.tmpl` | `/etc/systemd/system/<nombre>-frontend.service` |
| `worker.service.tmpl` | `/etc/systemd/system/<nombre>-worker.service` |
| `nginx.conf.tmpl` | `/etc/nginx/conf.d/<nombre>.conf` (rellenar `server_name` y certificados) |

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now <nombre>-backend <nombre>-frontend <nombre>-worker
sudo nginx -t && sudo systemctl reload nginx
```

## Migraciones

Las aplica el instalador (Alembic, FNC-039): `install.sh` corre
`alembic upgrade head` antes de arrancar los servicios (FNC-178) y
`install.sh --actualizar` con los servicios detenidos (FNC-159). Es idempotente.
Respaldar la BD antes de actualizar (no hay respaldo automático). Una BD
heredada sin Alembic se marca una vez con `venv/bin/alembic stamp 0001` (ver
`docs/backend/README.md` §7).

Los SQL sueltos de `utils/migrations/001-004` se retiraron en FNC-028: la línea base `0001` ya contiene su efecto. Si un portal heredado aún guarda el logo como ruta `/assets/...` en `system_config.portal_icon`, hay que volver a subirlo desde Ajustes.

## Correo (SMTP)

Dos formas de configurarlo, y una variable que decide cuál manda:

| `SMTP_FORCE_ENV` | Qué se usa |
|---|---|
| `false` (por defecto) | Lo guardado desde la interfaz. El `.env` solo actúa de respaldo si en la base de datos no hay nada. |
| `true` | Siempre el `.env`. La interfaz pasa a solo lectura y `PUT /api/v1/smtp` responde 409. |

Forzar el entorno sirve para fijar el servidor de correo por despliegue: nadie
puede cambiarlo desde la interfaz, ni siquiera un administrador global.

Las `SMTP_*` (servidor, puerto, cifrado, usuario, remitente) y sus valores por
defecto están en [`docs/configuracion/VARIABLES.md`](../docs/configuracion/VARIABLES.md);
`SMTP_PASSWORD` es secreto (Vaultwarden en staging y producción).

Con `SMTP_FORCE_ENV=true` y `SMTP_SERVER` vacío no se envía nada y la interfaz
lo advierte: se prefiere fallar de forma visible a enviar por un servidor
distinto del previsto.

`ENABLE_NOTIFICATIONS=false` corta todo el correo, al margen de lo anterior.

## Secretos de staging y producción (Vaultwarden, FNC-068)

- `preflight.sh` e `install.sh` cargan `deploy/secretos.sh` (`revisar_vaultwarden`): fuera de `APP_ENV=development` comprueban que cada `VAULTWARDEN_*` obligatoria tenga valor (nunca lo imprimen), que `VAULTWARDEN_URL` sea `https://` con nombre de host y que el bind LDAP use **una** fuente (`LDAP_BIND_PASSWORD_REF` o `LDAP_BIND_PASSWORD`). Con un `FALTA`, `install.sh` se detiene.
- Sin ninguna `VAULTWARDEN_*`: solo `AVISO` (los conectores fallan cerrado).
- Las variables las pone una persona en `<carpeta>/.env` (640, `root:<grupo de servicio>`). Procedimiento completo, alta de ítems y rotación: [`docs/operacion/SECRETOS.md`](../docs/operacion/SECRETOS.md).
- Prueba: `pytest tests/deploy/test_secretos_sh.py` (`.env` sintéticos).

## Inicio de sesión con Authelia (OIDC, FNC-143)

- El acceso de personas es solo por OIDC con Authelia (ADR-009), desde la app: nginx **no** usa `auth_request` y solo borra `Remote-*` si el cliente las envía (defensa).
- `preflight.sh` e `install.sh` cargan `deploy/oidc.sh` (`revisar_oidc`): fuera de `APP_ENV=development` exigen `OIDC_ISSUER_URL`, `OIDC_CLIENT_SECRET` y `OIDC_REDIRECT_URI`, con `https` y nombre de host (nunca IP). `OIDC_CLIENT_SECRET` solo se comprueba que tenga valor: **nunca se imprime**. Con un `FALTA`, `install.sh` se detiene.
- En desarrollo sin ninguna `OIDC_*` es normal: se entra por `/acceso-emergencia` (sin enlace visible).
- Configuración del cliente `portal` en Authelia (**4.38 o mayor**; `authelia --version`), alta y rotación del secreto, prueba de humo y vuelta atrás: [`docs/operacion/AUTHELIA-OIDC.md`](../docs/operacion/AUTHELIA-OIDC.md). Nada de esto se ha probado contra un Authelia real.
- Prueba: `pytest tests/deploy/test_oidc_sh.py` (`.env` sintéticos).

## Sesión y CSRF (FNC-008)

- Fuera de desarrollo la cookie de sesión es `Secure`: el portal debe servirse por **HTTPS** (con http el navegador no la envía y no se puede iniciar sesión).
- Toda escritura a `/api/` desde otro sitio (`Origin`/`Referer` ajeno o `Sec-Fetch-Site: cross-site`) responde `403 csrf_invalido`; nginx debe reenviar el `Host` original (`proxy_set_header Host $host`).

## Primer superadmin (FNC-003)

- El portal ya no crea `admin`/`admin123` al arrancar con la base vacía.
- Instalación nueva: `cd /opt/portal && sudo -u <usuario de servicio> venv/bin/flask --app run:app cuentas superadmin` (pide la contraseña dos veces; 16+ caracteres con mayúsculas, minúsculas, números y símbolos).
- Instalación existente con `admin123`: el mismo comando con `--restablecer` cambia la contraseña de esa cuenta local.
- No crea un segundo superadmin; `--correo` elige el identificador (por defecto `admin`).

## Base de datos (FNC-134, FNC-146)

- Fuera de desarrollo (`APP_ENV` distinto de `development`, incluido vacío) el `.env` debe tener `DB_ENGINE=mysql` (MySQL o MariaDB) o `DB_ENGINE=postgresql`; SQLite solo existe con `APP_ENV=development`.
- Con PostgreSQL: crear la base y el usuario dueño de ella (`CREATE DATABASE … OWNER …`), poner `DB_PORT=5432` (o vacío) y correr el instalador (aplica `alembic upgrade head`, FNC-178). El controlador (`psycopg2-binary`) ya está en `requirements.txt`.
- Cambiar de motor no mueve los datos: una instalación con datos en MySQL necesita migrarlos aparte (p. ej. `pgloader`) con respaldo previo.
- La app y Alembic no arrancan sin él; `preflight.sh` marca `FALTA` e `install.sh` se detiene (`deploy/motor_bd.sh`, solo lee `APP_ENV` y `DB_ENGINE`).

## Seguridad

> El portal **no se expone** en un entorno accesible antes de cerrar la fase 5
> (seguridad), hoy en pausa por decisión del dueño ([ROADMAP](../docs/planeacion/ROADMAP.md)).

Los puertos de ambos servicios deben escuchar **solo en loopback**. El backend
ya no deduce la identidad de cabeceras `Remote-*` (ADR-009): la sesión nace del
flujo OIDC. Nginx las borra igualmente si las envía el cliente, como defensa.
`TRUSTED_PROXIES` solo fija la IP real del cliente (auditoría y límite de
intentos).

## Notas

- El `venv` del repositorio es de desarrollo y no es portable entre máquinas
  con versiones distintas de Python: hay que recrearlo en el servidor.
- El backend no sirve ningún archivo estático. El logo del portal se guarda
  como data URI en la base de datos, así que no hace falta volumen persistente
  más allá de la BD.
- `FRONTEND_URL` se retiró (FNC-027): el backend ya no redirige a ninguna
  pantalla; sin sesión responde `401` JSON y el frontend lleva al login.
