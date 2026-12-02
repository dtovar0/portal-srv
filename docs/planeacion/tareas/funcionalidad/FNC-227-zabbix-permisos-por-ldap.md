# FNC-227 — Zabbix: permisos por el mapeo LDAP (sin `por_nivel`)

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-02 (dueño: «los permisos ya están en app-{plataforma}-{admins/users}; para qué los replicas») |
| **Vinculada a** | FNC-224 |

## Decisión del dueño
- Los permisos viven en un solo lugar: el grupo LDAP que maneja el portal + el *User group mapping* de Zabbix (ya definido por el dueño). El conector no repite rol ni grupo.

## Cambios
- `conectores/zabbix.py`:
  - otorgar: `user.create` solo con `username` (uid LDAP) y, opcional, `userdirectoryid`; luego `user.provision [userid]` para que Zabbix asigne rol y grupos por el mapeo.
  - «already exists» (solo en `user.create`): se re-aprovisiona si el usuario está ligado al mismo directorio de `params.directorio` → `sin_cambios`; una cuenta local o de otro directorio no se adopta (error permanente).
  - consultar y revocar sin cambio (`user.get`; `user.delete`).
  - `params`: `directorio` (userdirectoryid, obligatorio) y `grupo_base` (usrgrpid, opcional, solo si Zabbix exige un grupo al crear). Se retira `por_nivel`.
- `conectores/conectores.yaml`: ejemplo sin `por_nivel` (`params: {}`).
- Pruebas: `test_script_zabbix.py`, `test_scripts_cargador.py`, `test_scripts_ejecucion.py`, `scripts_apoyo.py`.

## No verificado (requiere el Zabbix del dueño)
- Si `user.create` acepta crear sin `roleid`/`usrgrps` (si no, usar `grupo_base`).
- Que `user.provision` aplique el mapeo con JIT desactivado. Probar con `flask conectores probar zabbix --correo …` y un alta real.
- El cambio de nivel (usuario ↔ admin) lo aplicaría un nuevo `user.provision`; hoy el portal solo mueve el grupo (FNC-198).

## Impacto
- Solo `conectores/zabbix.py` y su ejemplo; el tipo `api` (FNC-222) conserva `por_nivel` para otros conectores.

## auditor-seguridad
- Aprobado. Corregidos los dos hallazgos Bajos: SEG-FNC227-01 (comparar el directorio) y SEG-FNC227-02 («already exists» solo en `user.create`). `directorio` pasa a obligatorio (evita cuentas «0» huérfanas al reintentar). `tests/connectors`: 973 passed (salida 0).
