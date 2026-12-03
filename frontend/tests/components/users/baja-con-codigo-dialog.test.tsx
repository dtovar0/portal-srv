import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CodigoBaja, ManagedUser } from '@/lib/types';

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  api: { deleteUser: vi.fn(), requestUserDeletionCode: vi.fn() },
}));

import { api, ApiError } from '@/lib/api';
import {
  BajaConCodigoDialog, efectoDeLaBaja, formatoTiempo,
} from '@/components/users/baja-con-codigo-dialog';

const USER = { id: 8, email: 'eva@ejemplo.local', name: 'Eva Mora' } as ManagedUser;
const codigo = (segundos: number, valor = 'K7M2QX', accesos = 3): CodigoBaja => ({
  status: 'success', codigo: valor, expira_en: new Date(Date.now() + segundos * 1000).toISOString(),
  resumen: { accesos_activos: accesos },
});

function montar(inicial = codigo(300)) {
  const props = { onClose: vi.fn(), onBaja: vi.fn(), onError: vi.fn() };
  render(<BajaConCodigoDialog user={USER} inicial={inicial} {...props} />);
  return props;
}
const campo = () => screen.getByLabelText('Escribe el código para confirmar') as HTMLInputElement;
const eliminar = () => screen.getByRole('button', { name: 'Eliminar' });

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

describe('BajaConCodigoDialog (DIS-172)', () => {
  it('muestra el código, el resumen, el aviso de Authelia y el tiempo restante', () => {
    montar();
    expect(screen.getByTestId('codigo-baja').textContent).toBe('K7M2QX');
    expect(screen.getByText(/Se revocarán 3 accesos activos \(sale de los grupos del directorio/)).toBeTruthy();
    expect(screen.getByText(/su historial se conserva/)).toBeTruthy();
    expect(screen.getByText(/no quita el acceso por el inicio de sesión \(Authelia\)/)).toBeTruthy();
    expect(screen.getByText('Vence en 5:00.')).toBeTruthy();
  });

  it('«Eliminar» se habilita solo cuando el código escrito coincide (sin importar mayúsculas)', () => {
    montar();
    expect(eliminar().hasAttribute('disabled')).toBe(true);
    fireEvent.change(campo(), { target: { value: 'k7m2q' } });
    expect(eliminar().hasAttribute('disabled')).toBe(true);
    fireEvent.change(campo(), { target: { value: 'k7m2qx' } });
    expect(eliminar().hasAttribute('disabled')).toBe(false);
  });

  it('200: confirma con el código y avisa la baja aplicada', async () => {
    vi.mocked(api.deleteUser).mockResolvedValue({ status: 'success', eliminado: true });
    const p = montar();
    fireEvent.change(campo(), { target: { value: 'K7M2QX' } });
    fireEvent.click(eliminar());
    await waitFor(() => expect(p.onBaja).toHaveBeenCalledWith({ estado: 'eliminada' }));
    expect(api.deleteUser).toHaveBeenCalledWith(8, 'K7M2QX');
  });

  it('202: baja pendiente con N revocaciones', async () => {
    vi.mocked(api.deleteUser).mockResolvedValue(
      { status: 'accepted', eliminacion_pendiente: true, revocaciones: 3 });
    const p = montar();
    fireEvent.change(campo(), { target: { value: 'K7M2QX' } });
    fireEvent.click(eliminar());
    await waitFor(() => expect(p.onBaja).toHaveBeenCalledWith({ estado: 'pendiente', revocaciones: 3 }));
  });

  it('422: marca el campo con su mensaje, lo enfoca y no cierra', async () => {
    vi.mocked(api.deleteUser).mockRejectedValue(
      new ApiError(422, 'Datos inválidos.', { code: 'validacion', fields: { codigo: 'Código incorrecto.' } }));
    const p = montar();
    fireEvent.change(campo(), { target: { value: 'K7M2QX' } });
    fireEvent.click(eliminar());
    expect((await screen.findByText('Código incorrecto.')).textContent).toBe('Código incorrecto.');
    expect(campo().getAttribute('aria-invalid')).toBe('true');
    expect(p.onBaja).not.toHaveBeenCalled();
    expect(p.onError).not.toHaveBeenCalled();
  });

  it('otro error (409 revocacion_fallida): lo informa al padre', async () => {
    vi.mocked(api.deleteUser).mockRejectedValue(
      new ApiError(409, 'Una revocación falló.', { code: 'revocacion_fallida' }));
    const p = montar();
    fireEvent.change(campo(), { target: { value: 'K7M2QX' } });
    fireEvent.click(eliminar());
    await waitFor(() => expect(p.onError).toHaveBeenCalledWith('Una revocación falló.'));
  });

  it('al vencer deshabilita «Eliminar» y permite pedir otro código', async () => {
    vi.mocked(api.requestUserDeletionCode).mockResolvedValue(codigo(300, 'NEW234'));
    montar(codigo(1));
    fireEvent.change(campo(), { target: { value: 'K7M2QX' } });
    expect(eliminar().hasAttribute('disabled')).toBe(false);
    expect(await screen.findByText('El código venció.', {}, { timeout: 3000 })).toBeTruthy();
    expect(eliminar().hasAttribute('disabled')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Pedir otro código' }));
    await waitFor(() => expect(screen.getByTestId('codigo-baja').textContent).toBe('NEW234'));
    expect(api.requestUserDeletionCode).toHaveBeenCalledWith(8);
    expect(document.activeElement).toBe(campo());
    expect(campo().value).toBe('');
  });
});

describe('textos', () => {
  it('efecto de la baja según los accesos activos', () => {
    expect(efectoDeLaBaja(1)).toContain('Se revocará 1 acceso activo');
    expect(efectoDeLaBaja(0)).toBe('La cuenta se dará de baja; su historial se conserva.');
  });
  it('formato de tiempo', () => expect(formatoTiempo(65)).toBe('1:05'));
});
