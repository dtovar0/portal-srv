# FNC-230 — Scripts de respaldo y restauración (`utils/`)

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | infra |
| **Fase** | 8 |
| **Estatus** | Hecha (sin probar en servidor) |
| **Creada / Aprobada / Finalizada** | 2026-12-02 (pedido del dueño: «en utils, respaldar y restaurar la db, configuración, conectores y demás archivos importantes») |

## Cambios
- `utils/respaldar.sh`, `utils/restaurar.sh` y `utils/respaldo_comun.sh` (nuevos; `utils/` se había retirado en FNC-028). Reutilizan `deploy/actualizar.sh`, `propiedad.sh`, `env_seguro.sh` y la detección de nombre, motor y unidades.
- `docs/operacion/RESPALDOS.md`: qué se respalda, uso, restauración y registro de pruebas.
- Pruebas `tests/deploy/test_respaldo_sh.py` (21) con comandos simulados (mysqldump, pg_dump, systemctl, gpg) y SQLite real.

## Decisiones
- **Solo `utils/`** (decisión del dueño, 2026-12-02): sin integración con el instalador ni temporizador systemd; programarlo es opcional (cron, documentado).
- Respaldos 600 en carpeta 700 de root (llevan secretos); cifrado GPG opcional con frase en archivo; retención 14 días.
- Restaurar respalda antes el estado actual y se niega si el motor de BD no coincide.
- Corrección durante el desarrollo: el archivo temporal de credenciales se creaba en un subshell y no se borraba; prueba de regresión.

## auditor-seguridad (2026-12-02): Bloqueante → corregido
| Hallazgo | Corrección | Prueba de regresión (fallaba antes) |
|---|---|---|
| ALTA: carrera de enlace al restaurar SQLite (root hacía `cp`/`chown`/`chmod` en `instance/`, de la cuenta) | Root no escribe dentro de carpetas de la cuenta: la BD se prepara con dueño y modo en `ETAPA` (carpeta 700 de root en el prefijo, mismo sistema de archivos) y entra con `mv -fT`; si `instance/` está en otro sistema de archivos, se niega. Se exige prefijo de root sin escritura de grupo/otros. `.env`, `conectores.yaml`, `conectores/*.py` y nginx/systemd: `reemplazar_archivo` prepara dueño y modo antes del `rename` y solo en carpetas de root. `instance/`, `uploads/`, `storage/`: dueño asignado (`chown -h`) dentro de la carpeta nueva 700 antes de entrar; la BD viva se copia con `O_NOFOLLOW` y un solo enlace duro | `test_restaurar_sqlite_no_escribe_ni_cambia_dueno_a_traves_de_un_enlace` (sí: la víctima quedaba sobrescrita) |
| MEDIA: TOCTOU validación/extracción y enlaces fuera del MANIFIESTO | `ARCHIVO` se copia a `TRABAJO` antes de validar y se usa solo la copia; tras extraer, `find ! -type f ! -type d` rechaza; archivo y carpeta deben ser de root sin escritura de grupo/otros (`--permitir-archivo-ajeno` lo acepta con AVISO) | `test_restaurar_rechaza_un_enlace_que_apunta_fuera` (pasaba: ya lo frenaba la validación previa), `test_restaurar_rechaza_un_archivo_con_escritura_ajena_salvo_opcion` (sí) |
| MEDIA: respaldo no autenticado (`\!` en `mysql.sql`, unidades con `--con-sistema`) | Cliente con `--skip-system-command` (MySQL) o `--sandbox` (MariaDB, por `mysql --version`); si no la admite, código 3 sin detener nada. Mensaje de SHA-256: «dañado», no «alterado». `RESPALDOS.md`: solo `--cifrar` protege frente a alteraciones | `test_restaurar_mysql_sin_comandos_del_sistema` (sí), aserción nueva en `test_restaurar_rechaza_un_archivo_alterado` (sí) |
| BAJA: vuelta atrás sin `--con-sistema` | La orden sugerida lleva `--con-sistema` y `--frase-archivo` si se usaron | `test_restaurar_con_frase_cifra_el_previo_y_la_vuelta_atras_lleva_las_opciones` (sí) |
| BAJA: `--destino` en carpeta de sistema | Se rechazan `/`, `/var`, `/var/backups`, `/etc`, `/opt`, `/home`, `/root` exactos (normalizados); el chmod 700 solo cae en la carpeta propia | `test_destino_de_sistema_se_rechaza` ×7 (sí, por el mensaje) |
| BAJA: respaldo previo sin cifrar | Con `--frase-archivo`, el previo sale cifrado | misma prueba de la vuelta atrás (sí) |

- Pruebas ajustadas: el fixture deja prefijo, `conectores/` y carpetas de sistema en 755 (umask 002); archivos armados a mano en 600; dos pruebas fechan atrás el respaldo o borran el previo para no chocar en el mismo segundo.
- Verificación: `bash -n` de los tres scripts (rc 0); `pytest -q -p no:cacheprovider tests/deploy` 306 passed (rc 0), `test_respaldo_sh.py` 33 passed seis veces seguidas.
- Impacto (`impacto.py`): solo coincidencias de nombre de funciones locales de la prueba (falsos positivos). Compartido real: `respaldo_preparar_destino` y `respaldo_de_root` de `utils/respaldo_comun.sh`, usados solo por `respaldar.sh` y `restaurar.sh`.
- Pendiente: nueva revisión de `auditor-seguridad` sobre estas correcciones.

## No verificado
- Nada en un servidor real (MySQL, MariaDB, PostgreSQL, GPG, systemd, nginx, root): ni `--skip-system-command`/`--sandbox` con clientes reales salvo la prueba de opción con el mysql 8.0.46 local, ni la carrera con un proceso real de la cuenta de servicio. `shellcheck` no se corrió (no instalado). La primera restauración de prueba queda en `RESPALDOS.md`.

## Revalidación de auditor-seguridad (ebabb5ce): Aprobado
- Bajas residuales registradas en FNC-232 (Propuesta): verificar que todo el código del prefijo (venv/, deploy/) sea de root antes de ejecutarlo; `--local-infile=0` en el cliente MySQL; rechazar destinos con sticky bit o escribibles por otros (`/tmp`, `/srv`…); con `--solo-bd` y SQLite sin `instance/`, crearla con el dueño correcto.
