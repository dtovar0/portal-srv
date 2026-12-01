# DIS-168 — Gestión > Usuarios: columna «Plataformas»

| Campo | Valor |
|---|---|
| **Carril** | Diseño |
| **Plataforma** | web |
| **Fase** | 8 |
| **Estatus** | Hecha |
| **Creada / Aprobada / Finalizada** | 2026-12-01 (captura del dueño) |
| **Depende de** | FNC-223 (campo `platforms` de `GET /users`, contrato usuarios-directorio v3.4) |

## Cambios
- `users-list.tsx`: columna «Plataformas» tras «Áreas asignadas».
- `users/plataformas-usuario.tsx`: hasta 4 chips (con más, 3 y «+N»); «Sin plataformas» tenue; botón «Ver las N plataformas de {nombre}» (48 px) que abre `Modal` con `DataTable` plataforma → nivel. `stopPropagation` en el contenedor: ni el botón ni el modal (portal) alternan la selección de la fila.
- `platforms/chip-plataforma.tsx`: `ChipPlataforma` extraído (solo lo usa la columna nueva; las 4 copias existentes no se migran).
- `types.ts`: `ManagedUser.platforms?` (ausente = vacía).
- Catálogo `03-reutilizacion.md`, CHANGELOG, log y tablero.

## Verificación
- `tests/components/users/plataformas-usuario.test.tsx` (6): 0, 2, 4 y 6 plataformas; modal con la tabla; nombre accesible; no selecciona la fila (falla sin `stopPropagation`).
- typecheck, lint y vitest completos en verde (3816 pruebas). Sin verificación visual en navegador: tema claro/oscuro y responsive no vistos; solo tokens y clases existentes.

## Impacto en elementos compartidos
- `ManagedUser` (campo opcional nuevo): sin efecto en sus otros usos.
- `icono` (detectado por `impacto.py`): falso positivo, variable local de `users-list.tsx`.
- Ninguna clase, token ni componente compartido modificado.

## Correcciones de auditor-accesibilidad
- Nombre accesible con el texto visible y las plataformas: «+N, ver M plataformas de {usuario}: A, B…» (WCAG 2.5.3).
- Chips superpuestos con anillo `ring-panel-border` (3:1 sobre la superficie) además del borde `panel-fill`.
- Botón con `foco-visible`.
- tsc 0, eslint 0, vitest 3816/3816 (salida 0); 5 pruebas fallan sin las correcciones.
