/**
 * DIS-170: interruptor «Solo administradores» del formulario de área (solo superadmin),
 * confirmación al activarlo en un área existente e insignia «Solo admin» en las 10 variantes.
 */
import { cleanup, fireEvent, render as rtlRender, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '@/components/toast';
import { ApiError } from '@/lib/api';
import type { Area } from '@/lib/types';

function render(ui: React.ReactElement) {
  return rtlRender(<ToastProvider>{ui}</ToastProvider>);
}

vi.mock('@/lib/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('@/lib/api')>();
  return {
    ApiError: real.ApiError,
    api: { users: vi.fn(), createArea: vi.fn(), updateArea: vi.fn(), setAreaUsers: vi.fn() },
  };
});
vi.mock('@/lib/access/users', () => ({ usersApi: { setManagedAreas: vi.fn() } }));

const permisos = { is_admin: true, is_area_admin: false };
vi.mock('@/components/session-provider', () => ({
  useSession: () => ({ session: { permissions: permisos }, loading: false, error: null }),
}));
vi.mock('next/link', () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>{children}</a>
  ),
}));

import { api } from '@/lib/api';
import { AreaForm } from '@/components/areas/area-form';
import { TarjetaArea } from '@/components/areas/tarjeta-area';
import { clearAsyncCache } from '@/lib/use-async';

const AREA = {
  id: 3, name: 'Finanzas', description: 'x', icon: 'areas', color: '', status: 'Activo',
  solo_admin: false, platforms_count: 0, users_count: 0,
} as Area;

beforeEach(() => {
  vi.clearAllMocks();
  clearAsyncCache();
  permisos.is_admin = true;
  vi.mocked(api.users).mockResolvedValue([]);
  vi.mocked(api.updateArea).mockResolvedValue({ status: 'success', area: AREA } as never);
});
afterEach(() => cleanup());

function montar(area: Area | null = AREA) {
  const onSaved = vi.fn();
  render(<AreaForm area={area} onClose={vi.fn()} onSaved={onSaved} />);
  return { onSaved };
}

describe('AreaForm: Solo administradores', () => {
  it('el superadmin ve el interruptor habilitado y activarlo pide confirmación antes de guardar', async () => {
    montar();
    const interruptor = screen.getByRole('switch', { name: 'Solo administradores' });
    expect((interruptor as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(interruptor);
    expect(interruptor.getAttribute('aria-checked')).toBe('true');
    // Guardar desde el paso 1 → Siguiente → Guardar (paso 2).
    fireEvent.click(screen.getByRole('button', { name: /Siguiente/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Guardar/ }));
    expect(api.updateArea).not.toHaveBeenCalled();
    const dialogo = within(screen.getByRole('alertdialog'));
    expect(
      dialogo.getByText(/Solo los administradores verán esta área\. Se revocarán los accesos de los usuarios que no son administradores y se rechazarán sus solicitudes pendientes\. Desactivarlo después no los restaura\./),
    ).toBeTruthy();
    fireEvent.click(dialogo.getByRole('button', { name: 'Activar' }));
    await waitFor(() => expect(api.updateArea).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.updateArea).mock.calls[0][1]).toMatchObject({ solo_admin: true });
  });

  it('cancelar la confirmación no guarda', () => {
    montar();
    fireEvent.click(screen.getByRole('switch', { name: 'Solo administradores' }));
    fireEvent.click(screen.getByRole('button', { name: /Siguiente/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Guardar/ }));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Cancelar' }));
    expect(api.updateArea).not.toHaveBeenCalled();
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('en un alta o al desactivarlo no hay confirmación', async () => {
    montar({ ...AREA, solo_admin: true });
    fireEvent.click(screen.getByRole('switch', { name: 'Solo administradores' }));
    fireEvent.click(screen.getByRole('button', { name: /Siguiente/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Guardar/ }));
    await waitFor(() => expect(api.updateArea).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.updateArea).mock.calls[0][1]).toMatchObject({ solo_admin: false });
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('el admin de área lo ve deshabilitado con su explicación y no envía solo_admin', async () => {
    permisos.is_admin = false;
    montar();
    const interruptor = screen.getByRole('switch', { name: 'Solo administradores' }) as HTMLButtonElement;
    expect(interruptor.disabled).toBe(true);
    expect(screen.getByText('Solo el superadministrador puede cambiar esta opción.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Siguiente/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Guardar/ }));
    await waitFor(() => expect(api.updateArea).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.updateArea).mock.calls[0][1]).not.toHaveProperty('solo_admin');
  });

  it('un 403 solo_superadmin se muestra en el toast con su mensaje', async () => {
    permisos.is_admin = false;
    vi.mocked(api.updateArea).mockRejectedValue(
      new ApiError(403, 'Solo el superadmin.', { code: 'solo_superadmin' }),
    );
    montar();
    fireEvent.click(screen.getByRole('button', { name: /Siguiente/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Guardar/ }));
    const avisos = await screen.findAllByText('Solo el superadministrador puede cambiar «Solo administradores».');
    expect(avisos.length).toBeGreaterThan(0);
  });
});

describe('TarjetaArea: insignia «Solo admin»', () => {
  it.each(['estandar', 'glass', 'flotante', 'portada', 'banner', 'split', 'onda', 'directorio', 'bento', 'medallon'] as const)(
    'variante %s',
    (variante) => {
      const { rerender } = render(
        <TarjetaArea area={{ ...AREA, solo_admin: true }} conteo={0} plataformas={[]} variante={variante} onSelect={vi.fn()} />,
      );
      expect(screen.getByText('Solo admin').closest('.nx-badge-solo-admin')).toBeTruthy();
      rerender(
        <ToastProvider>
          <TarjetaArea area={AREA} conteo={0} plataformas={[]} variante={variante} onSelect={vi.fn()} />
        </ToastProvider>,
      );
      expect(screen.queryByText('Solo admin')).toBeNull();
    },
  );
});
