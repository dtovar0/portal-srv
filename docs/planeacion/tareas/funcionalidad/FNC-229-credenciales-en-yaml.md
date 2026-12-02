# FNC-229 — Credenciales en el YAML de conectores

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-02 (decisión del dueño) |
| **Vinculada a** | FNC-224, FNC-228 |

## Decisión del dueño (2026-12-02)
- El YAML de conectores contiene toda la información que el conector necesita, incluidos token o usuario/password, «siempre y cuando se requiera».
- El archivo del repositorio es una **plantilla** (como `.env.example`); cada instalación llena el suyo.

## Diferencia con el lineamiento «sin secretos en código»
- La plantilla versionada (`conectores.example.yaml`) no lleva datos reales (solo `<...>`); el archivo real (`conectores.yaml`) no se versiona.
- Mitigación: `.gitignore`; regla del pre-commit (`scripts/lineamientos/reglas.py`); valores `<...>` reconocidos como plantilla sin llenar (entrada activa → `conector_mal_configurado`); valores nunca en log, mensajes, `validar`/`probar`, `repr` ni bitácora; aviso si el archivo es legible por grupo u otros (decisión: es problema en `validar` y aviso en el log, **no bloquea** la ejecución); instalador con 600 sin pisar; valores de 4 a 512 caracteres sin controles.

## Cambios
- `conectores/conectores.yaml` → `conectores/conectores.example.yaml` (Zabbix con `credencial: {token: "<TOKEN_DE_API>"}`, `activo: false`); el real, en `.gitignore`.
- `app/modules/connectors/scripts_credencial.py` (nuevo): esquema de `credencial` con valores, plantilla, `CredencialEnValor` con `repr` oculto.
- `scripts_config.py` (forma objeto, aviso de permisos, `Definicion.valores`), `scripts_conector.py` y `provider.py` (usan el valor sin pasar por el gestor), `scripts_catalogo.py` (la firma incluye el modo), `credenciales.py` (`Credencial.usuario` con `repr` oculto).
- Instalador: `deploy/conectores_conf.sh` (nuevo; crea el real desde la plantilla solo si no existe, 600, sin tocar enlaces) y `deploy/install.sh` (lo llama; `codigo_protegido` no exige root a ese archivo).
- Pre-commit: `scripts/lineamientos/reglas.py` rechaza `conectores/conectores.<cualquier cosa>` salvo `.example.`; `.gitignore` cubre `conectores.y*ml*`.
- Docs: `conectores/README.md`, `conectores/GUIA.md`, contrato 1.11, `VARIABLES.md`, `docs/backend/README.md`, CHANGELOG, log.
- Pruebas: `tests/connectors/test_credencial_en_yaml.py`, `tests/test_precommit_conectores.py`, `tests/deploy/test_conectores_conf_sh.py`, `tests/deploy/test_propiedad_codigo.py`, `tests/connectors/test_scripts_cargador.py`.

## Verificación
- Suite completa y pruebas nuevas: ver el cierre en el reporte (código de salida y conteo).
- `auditor-seguridad`: Aprobado, sin Medio o superior. Bajos corregidos: largo mínimo 4 de los valores (B4) y patrón del pre-commit ampliado (B5). Pendientes (Bajos): B1 (un campo desconocido a nivel de entrada se nombra en el mensaje; un secreto mal indentado como clave saldría en el log), B2 (un texto que parezca referencia se acepta), B3 (el instalador no revisa permisos de un archivo existente).
- No verificado: `install.sh` real como root (solo `conectores_conf.sh` con pruebas y revisión estática de `install.sh`); Zabbix real.

## Impacto en elementos compartidos
- `Credencial` (`credenciales.py`): `usuario` ya no sale en `repr`; usan `Credencial` los conectores `api`, `ssh`, `bd` y los scripts.
- `provider._credencial`, `ConfiguracionEnCodigo`, `scripts_config.Definicion`: solo los conectores en código.
- `reglas.py`, `.gitignore`, `install.sh`: pre-commit, instalación.
- Reglas del hook global (`~/.claude/hooks/...`): no se tocaron; conviene agregar `conectores/conectores.yaml` allí.

## Bitácora
- 2026-12-02: implementada, auditada y cerrada.

## Cierre del orquestador (B1 corregido)
- B1: el mensaje de campo desconocido ya no repite su nombre (lista los válidos) y las claves de entrada sin forma de clave de plataforma salen como `<clave no válida>` en `flask conectores validar` y en el log (`clave_visible`). Pruebas de regresión (fallaron antes del cambio). `tests/connectors` + pre-commit: 1053 passed.
