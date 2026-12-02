# FNC-224 — Conectores en código (YAML + módulos Python)

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-01 (dueño: los conectores dejan de configurarse desde la web) |
| **Contrato** | `conectores-y-ejecuciones.md` 1.9 |
| **Relacionada** | DIS-169 (web, otro worktree: quita la pantalla); FNC-222 (`{usuario}`), FNC-196 (grupo LDAP) |
| **Fuera de alcance** | Borrar la API, la tabla `platform_connectors` o los tipos `api`/`ssh`/`bd`; el frontend; el cambio de nivel por conector (FNC-198) |

## Cambios
- `conectores/` (raíz): `conectores.yaml` (esquema cerrado, Zabbix de ejemplo `activo: false`), `README.md` (interfaz del script) y `zabbix.py` (Zabbix 7.2 JSON-RPC).
- `connectors/scripts_config.py`: lee el YAML con `yaml.safe_load` (clave repetida = error; una entrada rota no afecta a las demás) y valida clave, `destino`, `credencial` y `params`.
- `connectors/scripts_cargador.py`: revisión estática (imports de lista cerrada, sin `eval`/`open`/`getattr`/atributos privados), importación solo de `conectores/<nombre>.py` declarado (sin enlaces simbólicos) y `validar_params`.
- `connectors/scripts_contexto.py`: `Contexto` (`cuenta`, `usuario` perezoso, `nivel`, `plataforma`, `params`, `credencial`, `http`) y `ClienteHttp` atado al destino (reutiliza `ConectorApi`: envío, TLS, cabeceras y `destino_seguro`).
- `connectors/scripts_conector.py`: adaptador `ConectorScript(Conector)`; `scripts_catalogo.py`: caché por fecha del YAML y de los scripts, y búsqueda por clave de grupo; `cli.py`: `flask conectores validar|probar`.
- `provider.py` y `consultas.conector_disponible`: usan la entrada del YAML si la plataforma está en él. `saneo.py`: motivo `conector_mal_configurado`. `connectors/__init__.py` y `app/__init__.py`: carga al arrancar (solo registra) y comando.
- `requirements.txt`: `PyYAML==6.0.3`. `tests/conftest.py`: las pruebas no leen el YAML del repositorio.
- Docs: contrato 1.9, `backend/README.md`, `VARIABLES.md`, `HISTORIAL.md`, `.env.example`, catálogo de reutilización, CHANGELOG, log.

## Decisiones
- **Clave de la plataforma** = `platforms/grupos.py::identificador(nombre)`, la misma función que deriva el grupo `app-{plataforma}-{nivel}`; la clave del YAML debe venir ya en esa forma. Sin otra derivación.
- **Prioridad** (decisión del orquestador): si la plataforma está en el YAML manda el YAML, también si está `activo: false` (sin conector, no cae a la base de datos); si no está, se usa el de la base de datos. Una entrada rota y no declarada inactiva cuenta como activa: el trabajo falla con `conector_mal_configurado` (permanente) en lugar de dar solo el grupo en silencio.
- **Un YAML ilegible** no tumba el portal: queda en el log y en `validar`; las plataformas usan la base de datos. Riesgo: una plataforma que dependía del YAML daría solo el grupo hasta corregirlo.
- **Entradas inactivas** solo validan estructura (host y `params` pueden ser de relleno, como el ejemplo de Zabbix).
- **Scripts** solo desde `conectores/` (la variable cambia el YAML, no la carpeta de código); `activo` por omisión `false`; puerto fijo 443 (no pedido otro).
- **Revisión de código**: barrera de revisión, no *sandbox*; el script es código del repositorio. La prueba de imports usa la misma función que el cargador.
- **Resultados**: el script usa `ResultadoProveedor`/`permanente`/`transitorio` y los `MOTIVO_*`/`RESULTADO_*` (únicos nombres importables del proyecto, para no exponer `os` a través de otro módulo). Un fallo del `ctx` (red, HTTP, JSON, uid) se lanza como `FalloDeConector` y el adaptador lo convierte; el script no lo captura.
- **`probar`** exige plataforma en el portal con esa clave y la cuenta en el portal (usa el mismo proveedor que el ejecutor).
- **Dependencia**: `PyYAML==6.0.3` (con `safe_load`) porque el dueño pidió YAML y la biblioteca estándar no lo lee; instalada en el `venv` compartido.
- Reutilización a través de miembros privados de `api_http` (`_RUTA`, `_valores_seguros`, `ConectorApi._enviar/_contexto/_cabecera_auth/_usuario_ldap/_error_http`): evita duplicar el envío seguro; riesgo de acoplamiento anotado abajo.

## Correcciones tras auditor-seguridad y revisor
- **H1 (Alta)**: un admin de área podía tomar el conector del YAML renombrando su plataforma (la clave sale del nombre). Ahora: (a) solo el superadmin crea o renombra una plataforma con un nombre cuya clave está en el YAML (`422 name`, `platforms/api.py`); (b) si dos plataformas dan la misma clave, ninguna usa el conector (`conector_mal_configurado`) y `flask conectores validar` lo avisa.
- **H2 (Media)**: la revisión de código bloquea también `sys`/`os`/`modules`/`builtins`/`format`… como atributo o import (`from enum import sys`, `typing.sys`), nombres *dunder* (`__builtins__`) y `match`. Sigue siendo barrera de revisión, no *sandbox*.
- **H3 (Media)**: Zabbix ya no adopta una cuenta existente: «already exists» es `sin_cambios` solo si el usuario tiene el rol y el grupo del nivel (`user.get` con `selectUsrgrps`); si no, error permanente. Desviación del pedido («already exists» → sin_cambios), decidida por seguridad.
- Revalidación del auditor: `typing` sale de los imports permitidos (`get_type_hints` evalúa texto y llegaba a `os`). Quedan como observaciones Bajas: una plataforma creada antes que su entrada del YAML la toma (el superadmin lo ve al agregar la entrada) y `revocar` borra cualquier cuenta con ese username en Zabbix.
- **H4 (Baja)**: se ejecuta el texto ya revisado (`compile`/`exec`), no el archivo ni un `.pyc`.
- Revisor: `ctx.usuario` guardado en el contexto; constante `LARGO_MENSAJE_PARAMS`; deuda de miembros privados de `validacion` anotada.
- **Propuesta FNC-225** (Baja, preexistente): `referencia_reservada` compara el texto exacto y no la variable de dev que resulta (`pokemon/ldap.bind` vs `pokemon/ldap-bind`).

## Riesgos y deuda (Propuesta)
- `scripts_config.py` usa miembros privados de `connectors/validacion.py` (`_claves_sensibles`, `_DemasiadoProfundo`).
- `obtener_catalogo` revisa fechas de archivos en cada llamada (`GET /platforms` lo hace por plataforma): costo menor a vigilar.
- Hacer públicas las utilidades de `api_http` que ahora se usan desde `scripts_contexto.py` y separar `api_http.py` (>650 renglones, FNC-222).
- La API y el formulario web de conectores de la base de datos siguen activos hasta DIS-169; una plataforma en el YAML ignora lo configurado allí (sin aviso en la web).
- No se compara `credencial` del YAML contra las de la base de datos al validar (sí al ejecutar, `referencias_en_conflicto`).

## Impacto en elementos compartidos
`impacto.py` contra `develop` marca 49 elementos, casi todos por nombres genéricos (`usuario`, `conector`, `registrar`…) de funciones nuevas sin relación con los usos que lista. Los compartidos realmente modificados (revisión manual):

| Elemento | Qué cambió | Usos a validar |
|---|---|---|
| `consultas.conector_disponible` | si la plataforma está en el YAML, cuenta su `activo` | `platforms/estado.tiene_conector` (`has_connector` en `GET /platforms`), `access/services` (acceso manual), `provisioning/compuesto` (paso del conector) |
| `provider.ProveedorConector._configuracion` | usa la entrada del YAML antes que la base de datos | ejecutor (worker), `flask conectores probar`; la prueba de la web (`prueba.py`) usa el mismo proveedor |
| `connectors.registrar(app)` | carga el catálogo al arrancar (solo registra problemas) | `create_app` (web, worker, CLI) |
| `platforms/api.py` (`create_platform`, `update_platform`) | un admin de área no usa un nombre cuya clave está en el YAML (`422 name`) | Plataformas > crear y editar (validar el mensaje en la web) |
| `saneo.MENSAJES` | motivo `conector_mal_configurado` | bitácora y errores de trabajos |
| `tests/conftest.py` | fixture `autouse` que deja vacío el YAML | toda la suite |

## Verificación
- Pruebas nuevas (fallaron antes del cambio: módulos y comportamiento inexistentes): `tests/connectors/test_scripts_cargador.py` (válido, clave desconocida, script inexistente y fuera de la carpeta, host fuera de la lista blanca, credencial mal formada, YAML inválido, claves repetidas, etiquetas Python, revisión de código), `test_scripts_imports.py` (imports prohibidos de los `conectores/*.py`), `test_script_zabbix.py` (crear, ya existe, consultar presente y ausente, revocar en dos pasos, inexistente, error JSON-RPC, `ctx`/`ClienteHttp`) y `test_scripts_ejecucion.py` (prioridad YAML > base de datos, caída a la base de datos, inactiva, mal configurada, CLI `validar` y `probar`).
- Suite completa (`pytest -q -p no:cacheprovider`, worktree): **4076 passed, código de salida 0** (22 min). Después se quitó `typing` de los imports permitidos; se reejecutó `tests/connectors` y `tests/platforms` (verde) y no la suite entera.
- Revisor: Requiere cambios (H1 revisión evadible, H2 falta auditor, H3 ficha incompleta) → atendidos. Auditor-seguridad: Bloqueante (H1 Alta) → corregido; revalidación: Aprobado con observaciones.
- No verificado: contra un Zabbix, un LDAP ni un gestor de secretos reales.

## Bitácora
- 2026-12-01: tarea aprobada por el dueño; implementada en `pokemon-wt-054`.
