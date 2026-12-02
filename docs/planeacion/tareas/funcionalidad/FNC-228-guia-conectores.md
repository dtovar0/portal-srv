# FNC-228 — Guía para crear conectores

| Campo | Valor |
|---|---|
| **Carril** | Funcionalidad |
| **Plataforma** | backend |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-02 (pedido del dueño: «documentación de cómo generar los próximos conectores») |
| **Vinculada a** | FNC-224, FNC-227 |

## Cambios
- `conectores/GUIA.md` (nuevo): cuándo hace falta un conector, datos necesarios, credencial y host por entorno, plantilla de script REST, reglas (imports, idempotencia, no adoptar cuentas, sin datos del tercero), estados HTTP, entrada del YAML, plantilla de pruebas con transporte simulado, validar/probar/activar y lista de revisión.
- `conectores/README.md` y `conectores.yaml`: enlace a la guía.

## Verificación
- La plantilla de script y la de pruebas de la guía se copiaron a un módulo temporal y se ejecutaron: pasan la revisión estática del cargador y 4/4 pruebas (después se borraron).
