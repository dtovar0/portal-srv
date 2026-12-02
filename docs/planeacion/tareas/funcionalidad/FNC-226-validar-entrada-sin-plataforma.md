# FNC-226 — `flask conectores validar`: entrada sin plataforma

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-02 (dueño: «cómo le digo a una plataforma qué conector usar») |
| **Vinculada a** | FNC-224 |

## Cambios
- `connectors/cli.py` (`validar`): una entrada `activo: true` cuya clave no da ninguna plataforma (`plataformas_con_clave` vacío) es problema (salida 1); inactiva, solo aviso.
- `scripts_catalogo.py`: `MENSAJE_SIN_PLATAFORMA`.
- `conectores/README.md`: cómo se valida la clave.
- Pruebas en `tests/connectors/test_scripts_ejecucion.py` (fallaron antes del cambio).

## Impacto
- Solo la CLI; la ejecución no cambia (una plataforma sin entrada sigue solo con su grupo LDAP).
