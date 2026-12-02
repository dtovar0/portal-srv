# FNC-231 — Estructura de playbooks de las plataformas

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | infra |
| **Fase** | 8 |
| **Estatus** | Hecha (estructura; instalación de cada plataforma pendiente) |
| **Creada / Aprobada / Finalizada** | 2026-12-02 (pedido del dueño) |

## Cambios
- `playbooks/` (nuevo): `ansible.cfg`, `requirements.yml`, `inventario/ejemplo.yml` (sin IPs), `group_vars/all.yml`, `site.yml`, un playbook y un rol por plataforma (17) y el rol común `nginx_vhost` (despliega el `.conf`, `nginx -t` y recarga).
- Plataformas: gitlab, bookstack, airflow, grafana, owncloud, semaphore, poweradmin, terminal_packet (JumpServer), graylog, ipam, netbox, oxidized, widget, zabbix, openldap, vaultwarden y tacacs.
- Docker (datos del dueño, `docker ps` de pegasus): ownCloud 10.16, Semaphore y Oxidized (`:latest`, marcadas para fijar versión) y TACACS+ (`infra-tacacs:local`) con contenedor definido; los puertos solo locales usan `bind_local` (loopback de los hechos de Ansible, sin IPs escritas). JumpServer v5.1.1-ce: pendiente de automatizar con su instalador oficial (jmsctl).
- `.gitignore`: inventarios reales y `group_vars/all/vault.yml`.

## Pendiente (por plataforma, en su README)
- Pegar cada `.conf` real de nginx en `roles/<rol>/templates/nginx.conf.j2`.
- Instalación de las plataformas sin Docker; volúmenes y variables de entorno de las que sí usan Docker.

## Verificación
- 57 YAML válidos (`yaml.safe_load`); sin IPs. **No ejecutado** (en la laptop dev ejecutar Ansible está bloqueado por el entorno): falta `--syntax-check` y `--check --diff` en un equipo con acceso.
- Nota: el hook de entorno del agente bloquea comandos que contienen `ansible-playbook`; los archivos se generaron con un script Python autorizado por el dueño.
