/**
 * DIS-168: columna «Plataformas» de Gestión > Usuarios (chips, «+N», modal ícono → plataforma).
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ManagedUser } from '@/lib/types';

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  api: { users: vi.fn(), areas: vi.fn(), platforms: vi.fn() },
}));
vi.mock('@/components/session-provider', () => ({
  useSession: () => ({
    session: { managed_areas: [], permissions: { is_admin: true, is_area_admin: false } },
  }),
}));

import { api } from '@/lib/api';
import { UsersList } from '@/components/users-list';
import { PlataformasUsuario } from '@/components/users/plataformas-usuario';

const plat = (id: number, name: string, level: 'usuario' | 'admin' = 'usuario') => ({
  id, name, icon: null, bg_color: null, level,
});
const BASE: ManagedUser = {
  id: 5, email: 'luis@ejemplo.local', name: 'Luis Paz', role: 'usuario', is_active: true,
  auth_source: 'local', areas: [], managed_areas: [], last_login_at: null,
};
const SEIS = [
  plat(1, 'Alfa'), plat(2, 'Beta', 'admin'), plat(3, 'Gamma'),
  plat(4, 'Delta'), plat(5, 'Epsilon'), plat(6, 'Zeta'),
];

afterEach(cleanup);

describe('PlataformasUsuario', () => {
  it('sin plataformas (o ausente) muestra el texto tenue y ningún botón', () => {
    render(<PlataformasUsuario user={BASE} />);
    expect(screen.getByText('Sin plataformas')).toBeTruthy();
    expect(screen.queryByRole('button')).toBeNull();
    cleanup();
    render(<PlataformasUsuario user={{ ...BASE, platforms: [] }} />);
    expect(screen.getByText('Sin plataformas')).toBeTruthy();
  });

  it('con 2 plataformas muestra 2 chips y no «+N»', () => {
    render(<PlataformasUsuario user={{ ...BASE, platforms: SEIS.slice(0, 2) }} />);
    const boton = screen.getByRole('button', { name: 'ver 2 plataformas de Luis Paz: Alfa, Beta' });
    expect(boton.querySelectorAll('.nx-chip-solid')).toHaveLength(2);
    expect(boton.textContent).not.toContain('+');
  });

  it('con 4 plataformas muestra las 4 sin «+N»', () => {
    render(<PlataformasUsuario user={{ ...BASE, platforms: SEIS.slice(0, 4) }} />);
    const boton = screen.getByRole('button', { name: /^ver 4 plataformas de Luis Paz/ });
    expect(boton.querySelectorAll('.nx-chip-solid')).toHaveLength(4);
    expect(boton.textContent).not.toContain('+');
  });

  it('con 6 plataformas muestra 3 chips y «+3»', () => {
    render(<PlataformasUsuario user={{ ...BASE, platforms: SEIS }} />);
    // WCAG 2.5.3: el nombre empieza con el texto visible «+3» y nombra las plataformas.
    const boton = screen.getByRole('button', {
      name: '+3, ver 6 plataformas de Luis Paz: Alfa, Beta, Gamma, Delta, Epsilon, Zeta',
    });
    expect(boton.querySelectorAll('.nx-chip-solid')).toHaveLength(3);
    expect(boton.textContent).toContain('+3');
    expect(boton.className).toContain('foco-visible');
    // Chips superpuestos con anillo del borde de control (3:1 sobre la superficie).
    for (const chip of boton.querySelectorAll('.nx-chip-solid')) expect(chip.className).toContain('ring-panel-border');
  });

  it('el clic abre el modal con la tabla plataforma → nivel', () => {
    render(<PlataformasUsuario user={{ ...BASE, platforms: SEIS }} />);
    fireEvent.click(screen.getByRole('button', { name: /ver 6 plataformas de Luis Paz/ }));
    const dialogo = screen.getByRole('dialog', { name: 'Plataformas de Luis Paz' });
    const tabla = within(dialogo).getByRole('table');
    expect(within(tabla).getAllByRole('row')).toHaveLength(7); // encabezado + 6
    expect(within(tabla).getByRole('row', { name: /Beta.*Admin/ })).toBeTruthy();
    expect(within(tabla).getByRole('row', { name: /Alfa.*Usuario/ })).toBeTruthy();
  });
});

describe('UsersList: columna Plataformas', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.users).mockResolvedValue([{ ...BASE, platforms: SEIS }]);
    vi.mocked(api.areas).mockResolvedValue([]);
    vi.mocked(api.platforms).mockResolvedValue([]);
  });

  it('tiene la columna y abrir el modal no selecciona la fila', async () => {
    render(<UsersList />);
    expect(await screen.findByRole('columnheader', { name: 'Plataformas' })).toBeTruthy();
    const boton = await screen.findByRole('button', { name: /ver 6 plataformas de Luis Paz/ });
    const marcada = () =>
      (screen.getByRole('checkbox', { name: 'Seleccionar a Luis Paz' }) as HTMLInputElement).checked;
    fireEvent.click(boton);
    const dialogo = await screen.findByRole('dialog', { name: 'Plataformas de Luis Paz' });
    expect(marcada()).toBe(false);
    // Un clic dentro del modal tampoco alterna la selección (los eventos suben por el portal).
    fireEvent.click(within(dialogo).getByRole('table'));
    expect(marcada()).toBe(false);
  });
});
