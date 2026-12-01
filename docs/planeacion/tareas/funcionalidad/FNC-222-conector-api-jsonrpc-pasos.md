# FNC-222 — Conector `api` genérico: respuesta JSON-RPC, valores por nivel, `{usuario}` y pasos

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-01 (dueño: crear y borrar usuarios en Zabbix 7.2 por API al otorgar y revocar) |
| **Contrato** | `conectores-y-ejecuciones.md` 1.8 |
| **Genera** | DIS-167 (web, `Aprobada`: formulario con los parámetros nuevos) |
| **Fuera de alcance** | FNC-198 (cambio de nivel por conector) |

## Cambios
- `connectors/api_http.py`: `por_nivel`; marcas `{usuario}`, `{nivel.campo}`, `{capturado.nombre}`; operaciones de 1 a `MAXIMO_PASOS` (3) pasos con `evaluar`, `capturar` y `si_falta_captura`; `_ejecutar` encadena los pasos (cada uno con DNS y destino seguro propios).
- `connectors/api_respuesta.py` (nuevo): rutas simples (`result.0.userid`), análisis acotado del JSON, `error_sin_cambios`, `ausente_si_vacio` y capturas validadas.
- `connectors/usuario_directorio.py` (nuevo): `resolver_uid` (búsqueda exacta por correo en LDAP).
- `connectors/base.py`: `SolicitudConector.usuario_ldap` (opcional) y `UsuarioNoResuelto`; `provider.py` lo arma perezoso.
- `connectors/http_transporte.py`: `RespuestaHttp.cuerpo/excedido` y `enviar(limite_cuerpo=None)`; sin límite no se lee el cuerpo, como antes.
- `provisioning/saneo.py`: motivo `respuesta_no_valida`.
- Docs: contrato 1.8 (con el ejemplo de Zabbix 7.2 y referencia `pokemon/zabbix-api`), VARIABLES/HISTORIAL, catálogo de reutilización, `backend/README.md`, CHANGELOG, log.

## Decisiones
- **`{usuario}` se resuelve al ejecutar y solo si el paso la usa**: sin cambio de esquema ni dato guardado que pueda envejecer; los conectores sin la marca no tocan LDAP. Sin uid, error claro y nunca el correo.
- Zabbix es solo un `params`; no hay código específico en `app/`.
- Un reintento transitorio repite todos los pasos (idempotentes: consultar antes de borrar).
- Detalle de errores: fijo (`error de la API (código N)`, `HTTP N (paso M)`); `message`/`data` del tercero nunca se guardan.
- Se corrigió tras revisión: `por_nivel` rechaza `.`/`..` (revisor M2); `ErrorConfiguracionDirectorio` → permanente `directorio_no_configurado` (revisor M1).

## Riesgos y deuda
- Auditor-seguridad (Bajos, sin corregir): `error_sin_cambios` por subcadena y `si_falta_captura: sin_cambios` en `revocar` pueden dar una baja por hecha con un patrón o ruta mal puestos (advertido en el contrato); sin plazo total de lectura del cuerpo (acotado por el tiempo del trabajo RQ); capturas admiten `%` y Unicode (se codifican; mismo trato que `{correo}`).
- Hasta DIS-167, editar desde la web un conector con el formato nuevo perdería `evaluar`/`capturar` (advertido en el contrato).
- `api_http.py` supera los 650 renglones y `usuario_directorio.py` repite la clasificación de `ldap_provider._error_directorio`: candidatos a división y utilidad común (Propuesta, no hecha de paso).

## Impacto en elementos compartidos (`impacto.py`: ninguno detectado contra `develop` antes del commit; revisión manual)
| Elemento | Usos |
|---|---|
| `SolicitudConector` (campo opcional), `RespuestaHttp`/`TransporteHttps.enviar` (opcionales) | `provider.py`, `api_http.py`, `bd_motores.py` (solo contexto TLS), pruebas de conectores |
| `_valores_seguros` (mismo comportamiento) | `base_de_datos.py` |
| `validar_params` del tipo `api` (esquema ampliado, aditivo) | `PUT /platforms/<id>/connector`, `/connectors/<id>`, `POST .../test`; formulario web (DIS-167) |
| `saneo.MENSAJES` (motivo nuevo) | bitácora y reintento de trabajos |

## Verificación
- `tests/connectors/test_api_pasos.py` (150 casos, nuevo; falló antes del cambio por importación) y 3 en `test_api_http_tls.py`: Zabbix simulado (crear, ya existe, consultar presente/ausente, revocar en dos pasos, inexistente, error JSON-RPC), `{usuario}`, validación del esquema, inyección en capturas, compatibilidad y pruebas por plataforma y por conector.
- `pytest tests/connectors`: 801 passed. Suite completa: 3914 passed, código de salida 0.
- Revisor: Requiere cambios (ficha, M1, M2, M3 documentado) → atendidos. Auditor-seguridad: Aprobado (4 Bajos).
- No verificado: contra un Zabbix ni un LDAP reales.
