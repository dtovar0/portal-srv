# Playbooks de las plataformas

    Ansible para instalar y configurar las plataformas que gestiona el portal y su nginx (FNC-231). Se escriben y revisan aquí; **se ejecutan desde un equipo con acceso a los servidores** (en la laptop de desarrollo ejecutar Ansible está bloqueado por el entorno).

    ## Estructura

    | Ruta | Para qué |
    |---|---|
    | `ansible.cfg` | Configuración (inventario y roles) |
    | `requirements.yml` | Colecciones (`community.docker`, `ansible.posix`) |
    | `inventario/ejemplo.yml` | Inventario de ejemplo; el real (`inventario/produccion.yml`) va fuera de git |
    | `group_vars/all.yml` | Variables comunes sin secretos |
    | `site.yml` | Todas las plataformas |
    | `<plataforma>.yml` | Una plataforma |
    | `roles/nginx_vhost/` | Despliega el `.conf` de nginx, valida con `nginx -t` y recarga |
    | `roles/<plataforma>/` | Instalación, variables y plantilla de nginx de cada plataforma |

    ## Plataformas

    | Plataforma | Rol | Playbook | Instalación |
    |---|---|---|---|
    | GitLab | `gitlab` | `gitlab.yml` | Pendiente: documentar cómo está instalada |
| BookStack | `bookstack` | `bookstack.yml` | Pendiente: documentar cómo está instalada |
| Airflow | `airflow` | `airflow.yml` | Pendiente: documentar cómo está instalada |
| Grafana | `grafana` | `grafana.yml` | Pendiente: documentar cómo está instalada |
| ownCloud | `owncloud` | `owncloud.yml` | Docker: contenedor definido (falta confirmar volúmenes y variables de entorno) |
| Semaphore | `semaphore` | `semaphore.yml` | Docker: contenedor definido (falta confirmar volúmenes y variables de entorno) |
| PowerAdmin | `poweradmin` | `poweradmin.yml` | Pendiente: documentar cómo está instalada |
| Terminal Packet (JumpServer) | `terminal_packet` | `terminal_packet.yml` | Docker con el instalador oficial de JumpServer (jmsctl): pendiente de automatizar |
| Graylog | `graylog` | `graylog.yml` | Pendiente: documentar cómo está instalada |
| IPAM | `ipam` | `ipam.yml` | Pendiente: documentar cómo está instalada |
| NetBox | `netbox` | `netbox.yml` | Pendiente: documentar cómo está instalada |
| Oxidized | `oxidized` | `oxidized.yml` | Docker: contenedor definido (falta confirmar volúmenes y variables de entorno) |
| Widget | `widget` | `widget.yml` | Pendiente: documentar cómo está instalada |
| Zabbix | `zabbix` | `zabbix.yml` | Pendiente: documentar cómo está instalada |
| OpenLDAP | `openldap` | `openldap.yml` | Pendiente: documentar cómo está instalada |
| Vaultwarden | `vaultwarden` | `vaultwarden.yml` | Pendiente: documentar cómo está instalada |
| TACACS+ | `tacacs` | `tacacs.yml` | Docker: contenedor definido (falta confirmar volúmenes y variables de entorno) |

    ## Uso

    ```bash
    cd playbooks
    ansible-galaxy collection install -r requirements.yml
    ansible-playbook -i inventario/produccion.yml site.yml --check --diff   # simulacro
    ansible-playbook -i inventario/produccion.yml zabbix.yml                # una plataforma
    ```

    ## Reglas

    - Sin IPs: solo nombres de host. Los puertos de Docker solo locales usan `bind_local` (la loopback, de los hechos de Ansible).
    - Sin secretos en claro: `ansible-vault` (`group_vars/all/vault.yml`) y `no_log: true` en tareas que los usen.
    - Inventarios reales y `vault.yml` fuera de git (`.gitignore`).
    - Imágenes de Docker con versión fija; las que hoy corren `:latest` (Semaphore, Oxidized) están marcadas para fijarlas.
    - Cada cambio de nginx se valida con `nginx -t` antes de recargar.

    ## Cómo completar una plataforma

    1. Pegar su `.conf` actual en `roles/<plataforma>/templates/nginx.conf.j2` y cambiar los valores fijos por variables.
    2. Ajustar `defaults/main.yml` (host, upstream, versión, volúmenes).
    3. Escribir en `tasks/main.yml` lo que falta de la instalación (paquetes o contenedor, base de datos, servicio, LDAP/OIDC).
    4. Probar con `--check --diff` en un servidor de prueba.
