/** DIS-172: flujo de baja en Gestión > Usuarios (sin historial, con código, 202, lote, insignias). */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ManagedUser } from '@/lib/types';

const avisar = vi.fn();
vi.mock('@/components/toast', () => ({ useToast: () => ({ avisar, cerrar: vi.fn() }) }));
vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  api: {
    users: vi.fn(), areas: vi.fn(), platforms: vi.fn(), deleteUser: vi.fn(),
    requestUserDeletionCode: vi.fn(),
  },
}));
vi.mock('@/components/session-provider', () => ({
  useSession: () => ({
    session: { managed_areas: [], permissions: { is_admin: true, is_area_admin: false } },
  }),
}));

import { api, ApiError } from '@/lib/api';
import { UsersList } from '@/components/users-list';

const base: ManagedUser = {
  id: 5, email: 'luis@ejemplo.local', name: 'Luis Paz', role: 'usuario', is_active: true,
  auth_source: 'local', areas: [], managed_areas: [], last_login_at: null,
};
const LUIS = base;
const EVA: ManagedUser = { ...base, id: 6, email: 'eva@ejemplo.local', name: 'Eva Mora' };
const requiereCodigo = () => new ApiError(409, 'Confirma.', { code: 'confirmacion_requerida' });

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.users).mockResolvedValue([LUIS]);
  vi.mocked(api.areas).mockResolvedValue([]);
  vi.mocked(api.platforms).mockResolvedValue([]);
});
afterEach(cleanup);

async function pedirEliminar(nombre: string) {
  render(<UsersList />);
  await screen.findByText(nombre);
  fireEvent.click(screen.getByLabelText(`Seleccionar a ${nombre}`));
  fireEvent.click(screen.getByRole('button', { name: `Eliminar ${nombre}` }));
  fireEvent.click(await screen.findByRole('button', { name: 'Eliminar' }));
}

describe('UsersList: baja de cuentas (DIS-172)', () => {
  it('sin historial: se elimina como antes, sin código ni pasos extra', async () => {
    vi.mocked(api.deleteUser).mockResolvedValue({ status: 'success', eliminado: true });
    await pedirEliminar('Luis Paz');
    await waitFor(() => expect(avisar).toHaveBeenCalledWith(
      'success', 'Cuenta de luis@ejemplo.local retirada.', 'Usuario eliminado'));
    expect(api.requestUserDeletionCode).not.toHaveBeenCalled();
    expect(screen.queryByTestId('codigo-baja')).toBeNull();
  });

  it('con historial: 409 → pide el código y abre el diálogo con código; 202 avisa la baja pendiente', async () => {
    vi.mocked(api.deleteUser)
      .mockRejectedValueOnce(requiereCodigo())
      .mockResolvedValueOnce({ status: 'accepted', eliminacion_pendiente: true, revocaciones: 2 });
    vi.mocked(api.requestUserDeletionCode).mockResolvedValue({
      status: 'success', codigo: 'K7M2QX', resumen: { accesos_activos: 2 },
      expira_en: new Date(Date.now() + 300_000).toISOString(),
    });
    await pedirEliminar('Luis Paz');
    expect((await screen.findByTestId('codigo-baja')).textContent).toBe('K7M2QX');
    fireEvent.change(screen.getByLabelText('Escribe el código para confirmar'), { target: { value: 'K7M2QX' } });
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
    await waitFor(() => expect(avisar).toHaveBeenCalledWith(
      'info', 'La cuenta quedará eliminada cuando terminen 2 revocaciones.', 'Eliminación pendiente'));
    expect(api.deleteUser).toHaveBeenLastCalledWith(5, 'K7M2QX');
    await waitFor(() => expect(screen.queryByTestId('codigo-baja')).toBeNull());
  });

  it('lote mixto: salta las cuentas con historial y lo informa', async () => {
    vi.mocked(api.users).mockResolvedValue([LUIS, EVA]);
    vi.mocked(api.deleteUser).mockImplementation(async (id: number) => {
      if (id === 6) throw requiereCodigo();
      return { status: 'success', eliminado: true };
    });
    render(<UsersList />);
    await screen.findByText('Luis Paz');
    fireEvent.click(screen.getByLabelText('Seleccionar todos los usuarios'));
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar 2 usuarios seleccionados' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Eliminar' }));
    await waitFor(() => expect(avisar).toHaveBeenCalledWith(
      'warning', '1 cuenta tiene historial: elimínala una por una para confirmar con código.',
      'Eliminación incompleta'));
    expect(api.requestUserDeletionCode).not.toHaveBeenCalled();
    expect(avisar).toHaveBeenCalledWith('success', 'Cuenta de luis@ejemplo.local retirada.', 'Usuario eliminado');
  });

  it('muestra «Eliminación pendiente» y el motivo del fallo', async () => {
    vi.mocked(api.users).mockResolvedValue([
      { ...LUIS, is_active: false, deletion_pending: true },
      { ...EVA, is_active: false, deletion_pending: true, deletion_error: 'Plataforma Wiki no respondió.' },
    ]);
    render(<UsersList />);
    await screen.findByText('Luis Paz');
    expect(screen.getAllByText('Eliminación pendiente')).toHaveLength(2);
    expect(screen.getByText(/No se pudo completar la baja: Plataforma Wiki no respondió\./)).toBeTruthy();
  });
});
