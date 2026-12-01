'use client';

/**
 * Columna «Plataformas» de Gestión > Usuarios (DIS-168): hasta 4 chips y, al hacer clic, un modal
 * con la tabla chip → plataforma (y nivel). Más de 4: se muestran 3 y «+N».
 */

import { useCallback, useState } from 'react';
import type { ManagedUser } from '@/lib/types';
import { DataTable, type DataColumn } from '../data-table';
import { Modal } from '../form';
import { ChipPlataforma } from '../platforms/chip-plataforma';

type PlataformaUsuario = NonNullable<ManagedUser['platforms']>[number];

/** Chips que caben sin «+N»; con más se muestran `CHIPS_CON_RESTO` y el resto como «+N». */
export const CHIPS_MAXIMOS = 4;
export const CHIPS_CON_RESTO = 3;

/**
 * Nombre accesible del botón (WCAG 2.5.3): empieza con el texto visible («+N» si lo hay) y
 * nombra las plataformas, no solo la cantidad.
 */
export function nombreBoton(nombres: string[], resto: number, usuario: string): string {
  const visible = resto > 0 ? `+${resto}, ` : '';
  const cuantas = nombres.length === 1 ? '1 plataforma' : `${nombres.length} plataformas`;
  return `${visible}ver ${cuantas} de ${usuario}: ${nombres.join(', ')}`;
}

const NIVEL: Record<PlataformaUsuario['level'], string> = { usuario: 'Usuario', admin: 'Admin' };

const COLUMNAS: DataColumn<PlataformaUsuario>[] = [
  {
    key: 'plataforma',
    header: 'Plataforma',
    headerClassName: 'px-4 py-2 font-black tracking-wider text-primary-text select-none',
    cellClassName: 'px-4 py-1.5',
    cell: (p) => (
      <div className="flex items-center gap-2">
        <ChipPlataforma nombre={p.name} color={p.bg_color} />
        <span className="text-sm text-primary-text">{p.name}</span>
      </div>
    ),
  },
  {
    key: 'nivel',
    header: 'Nivel',
    headerClassName: 'px-4 py-2 font-black tracking-wider text-primary-text select-none',
    cellClassName: 'px-4 py-1.5 text-sm text-primary-text',
    cell: (p) => NIVEL[p.level] ?? p.level,
  },
];

export function PlataformasUsuario({ user }: { user: ManagedUser }) {
  const [abierto, setAbierto] = useState(false);
  const cerrar = useCallback(() => setAbierto(false), []);
  const plataformas = user.platforms ?? [];

  if (plataformas.length === 0) {
    return <span className="text-xs text-label italic">Sin plataformas</span>;
  }

  const visibles =
    plataformas.length > CHIPS_MAXIMOS ? plataformas.slice(0, CHIPS_CON_RESTO) : plataformas;
  const resto = plataformas.length - visibles.length;

  return (
    // El modal se pinta en un portal, pero sus eventos suben por el árbol de React hasta la fila:
    // se detienen aquí para no alternar la selección.
    <div onClick={(e) => e.stopPropagation()}>
      <button
        type="button"
        onClick={() => setAbierto(true)}
        aria-label={nombreBoton(plataformas.map((p) => p.name), resto, user.name)}
        aria-haspopup="dialog"
        className="foco-visible inline-flex min-h-12 min-w-12 cursor-pointer items-center gap-1 rounded-lg"
      >
        <span className="flex items-center">
          {visibles.map((p) => (
            <ChipPlataforma
              key={p.id}
              nombre={p.name}
              color={p.bg_color}
              className="-ml-2 border-2 border-panel-fill ring-1 ring-panel-border first:ml-0"
            />
          ))}
        </span>
        {resto > 0 ? <span className="text-xs font-semibold text-label">+{resto}</span> : null}
      </button>
      {abierto ? (
        <Modal title={`Plataformas de ${user.name}`} onClose={cerrar} size="md">
          <DataTable
            label={`Plataformas de ${user.name}`}
            columns={COLUMNAS}
            rows={plataformas}
            rowKey={(p) => p.id}
            emptyMessage="Sin plataformas."
            striped={false}
          />
        </Modal>
      ) : null}
    </div>
  );
}
