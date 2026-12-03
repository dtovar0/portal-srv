# Rol `nginx_vhost`

Despliega `/etc/nginx/conf.d/<plataforma>.conf` desde la plantilla del rol de la plataforma, valida con `nginx -t` y recarga nginx solo si cambió.

| Variable | Qué es |
|---|---|
| `vhost_nombre` | Nombre del archivo sin `.conf` (p. ej. `zabbix`) |
| `vhost_plantilla` | Plantilla Jinja2 del rol de la plataforma |
