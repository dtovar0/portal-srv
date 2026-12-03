# FNC-233 — `conectores.yaml`: `destino` → `host`

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-03 (pedido del dueño) |

## Cambios
- `scripts_config.py`: el campo del YAML es `host`; `host_de_url` acepta `servidor`, `https://servidor` y `/` final (sin esquema = HTTPS). `http://` se reconoce pero se rechaza con un mensaje claro (decisión del dueño: la credencial viajaría en claro). Puerto, ruta, usuario e IP no se admiten. `normalizar_host` (compartido) no cambia. El atributo interno `Definicion.destino` no cambia.
- `conectores.example.yaml` (`host: https://zabbix.ejemplo.local`), `README.md`, `GUIA.md` y contrato 1.12.
- Sin alias de `destino`: no había conectores en producción (dueño, 2026-12-02). Prueba de que `destino` se rechaza.
- Pruebas: `destino` rechazado; `host` con y sin `https://`; `http://` rechazado; puerto, ruta, usuario e IP rechazados. `tests/connectors` + pre-commit: 1064 passed.
