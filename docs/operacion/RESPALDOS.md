# Respaldos y restauración

Scripts en `utils/` (FNC-230). Se ejecutan como root en el servidor; no tocan el instalador.

| Qué se respalda | Frecuencia | Retención | Dónde se guarda | Cifrado | Responsable |
|---|---|---|---|---|---|
| Base de datos (`DB_ENGINE`: MySQL/MariaDB, PostgreSQL o SQLite) | Manual o programada (cron) | 14 días (`--retener-dias`) | `/var/backups/<nombre>/` (700; cada respaldo 600) | Opcional: GPG AES256 (`--cifrar`) | Dueño del servidor |
| `.env`, `conectores/conectores.yaml` y `conectores/*.py` | Igual | Igual | Igual | Igual | Igual |
| `instance/`, `uploads/`, `storage/` | Igual | Igual | Igual | Igual | Igual |
| nginx (`/etc/nginx/conf.d/<nombre>.conf`) y unidades systemd del portal | Igual | Igual | Igual | Igual | Igual |

El respaldo **lleva secretos** (`.env`, credenciales de conectores): guárdalo con el mismo cuidado que el `.env`; si sale del servidor, cífralo.

**Integridad:** los SHA-256 del `MANIFIESTO` detectan daño accidental, **no alteraciones**: quien pueda escribir el archivo puede rehacer el `MANIFIESTO`. Solo `--cifrar` (GPG con frase) protege frente a alteraciones de quien no tiene la frase. Un respaldo sin cifrar falsificado podría traer un `.env`, unidades systemd (`--con-sistema`) o un volcado a su gusto: restaura solo archivos que hayan estado siempre en carpetas de root.

## Respaldar

```bash
sudo utils/respaldar.sh                                   # respalda (detiene y vuelve a arrancar los servicios)
sudo utils/respaldar.sh --sin-servicios                   # sin detener nada (consistente en caliente)
sudo utils/respaldar.sh --cifrar --frase-archivo /root/frase-respaldo   # cifrado (frase en archivo 600)
sudo utils/respaldar.sh --destino /respaldos --retener-dias 30
```

- Un archivo por respaldo: `<nombre>-respaldo-AAAAMMDDTHHMMSSZ.tar.gz[.gpg]` con `MANIFIESTO` (commit, revisión de Alembic, motor y SHA-256 de cada archivo).
- Credenciales de la BD: se leen del `.env` al ejecutar y van por archivo temporal 600; nunca en argumentos ni en la salida.
- Programarlo (opcional), p. ej. diario a las 02:30 en el crontab de root: `30 2 * * * /opt/<nombre>/utils/respaldar.sh --sin-servicios`.

## Procedimiento de restauración

```bash
sudo utils/restaurar.sh /var/backups/<nombre>/<nombre>-respaldo-<fecha>.tar.gz
```

1. Exige que el archivo y su carpeta sean de root y sin escritura de grupo ni de otros (`--permitir-archivo-ajeno` lo acepta con un aviso). Lo copia a una carpeta de trabajo de root y solo usa esa copia: descifra si es `.gpg`, solo admite archivos y carpetas con rutas seguras (antes y después de extraer) y comprueba `MANIFIESTO` y SHA-256; si algo no coincide, no toca nada.
2. Se niega si el respaldo es de otro motor de BD que el del `.env` actual.
3. Pide escribir el nombre del despliegue (`--si` lo omite).
4. Detiene frontend, worker y backend y **respalda el estado actual** antes de pisarlo (cifrado si se pasó `--frase-archivo`).
5. Restaura la BD y los archivos con su dueño y permisos; `--con-sistema` también nginx y unidades.
   - MySQL/MariaDB: el cliente carga el volcado con `--skip-system-command` (MySQL 8.0.40+) o `--sandbox` (MariaDB 10.5.25+); si el cliente no la admite, no restaura.
   - Root no escribe dentro de carpetas de la cuenta de servicio: cada archivo o carpeta se prepara con su dueño y modo en una carpeta de root del prefijo y entra con un `rename`. Por eso el prefijo debe ser de root sin escritura de grupo ni de otros, e `instance/` debe estar en el mismo sistema de archivos (si no, la BD SQLite se restaura a mano).
6. `alembic upgrade head`, arranca los servicios y comprueba que el backend responda.

Opciones: `--solo-bd`, `--solo-archivos`, `--frase-archivo`, `--destino` (dónde queda el respaldo previo; nunca `/`, `/var`, `/var/backups`, `/etc`, `/opt`, `/home` ni `/root` exactos), `--name`, `--user`, `--permitir-archivo-ajeno`. Si falla a mitad, el mensaje da la orden de vuelta atrás con las opciones necesarias (`--con-sistema`, `--frase-archivo`). Códigos de salida: 0 bien, 1 falló, 2 opción, 3 requisito, 4 verificación, 5 cancelado, 6 otro motor.

## Pruebas de restauración

| Fecha | Qué se restauró | Entorno | Resultado | Tiempo | Responsable |
|---|---|---|---|---|---|

Un respaldo que nunca se restauró no cuenta como probado: la primera prueba en el servidor está pendiente (FNC-230 solo se probó con comandos simulados).
