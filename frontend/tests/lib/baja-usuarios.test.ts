import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  api: { deleteUser: vi.fn() },
}));

import { api, ApiError } from '@/lib/api';
import { avisosDeLote, darDeBaja, darDeBajaEnLote, mensajeBajaPendiente } from '@/lib/baja-usuarios';

const requiereCodigo = () => new ApiError(409, 'Confirma con código.', { code: 'confirmacion_requerida' });

beforeEach(() => vi.clearAllMocks());

describe('darDeBaja (DIS-172)', () => {
  it('sin historial: 200 sin código', async () => {
    vi.mocked(api.deleteUser).mockResolvedValue({ status: 'success', eliminado: true });
    expect(await darDeBaja(4)).toEqual({ estado: 'eliminada' });
    expect(api.deleteUser).toHaveBeenCalledWith(4);
  });

  it('409 confirmacion_requerida: pide el código', async () => {
    vi.mocked(api.deleteUser).mockRejectedValue(requiereCodigo());
    expect(await darDeBaja(4)).toEqual({ estado: 'requiere_codigo' });
  });

  it('con código: 202 queda pendiente con sus revocaciones', async () => {
    vi.mocked(api.deleteUser).mockResolvedValue(
      { status: 'accepted', eliminacion_pendiente: true, revocaciones: 3 });
    expect(await darDeBaja(4, 'ABC234')).toEqual({ estado: 'pendiente', revocaciones: 3 });
    expect(api.deleteUser).toHaveBeenCalledWith(4, 'ABC234');
  });

  it('otros errores se propagan', async () => {
    vi.mocked(api.deleteUser).mockRejectedValue(new ApiError(409, 'Falló.', { code: 'revocacion_fallida' }));
    await expect(darDeBaja(4)).rejects.toThrow('Falló.');
  });
});

describe('darDeBajaEnLote (DIS-172)', () => {
  it('lote mixto: salta las de historial, separa las pendientes y no las cuenta como eliminadas', async () => {
    vi.mocked(api.deleteUser).mockImplementation(async (id: number) => {
      if (id === 2) throw requiereCodigo();
      if (id === 3) return { status: 'accepted', eliminacion_pendiente: true, revocaciones: 2 };
      return { status: 'success', eliminado: true };
    });
    const r = await darDeBajaEnLote([{ id: 1 }, { id: 2 }, { id: 3 }, { id: 4 }]);
    expect(r.eliminadas).toEqual([{ id: 1 }, { id: 4 }]);
    expect(r.conHistorial).toEqual([{ id: 2 }]);
    expect(r.pendientes).toEqual([{ elemento: { id: 3 }, revocaciones: 2 }]);
    expect(r.error).toBeNull();
    expect(api.deleteUser).toHaveBeenCalledTimes(4);
    expect(api.deleteUser).not.toHaveBeenCalledWith(expect.anything(), expect.anything());
  });

  it('se detiene en un error distinto', async () => {
    vi.mocked(api.deleteUser).mockImplementation(async (id: number) => {
      if (id === 2) throw new Error('boom');
      return { status: 'success', eliminado: true };
    });
    const r = await darDeBajaEnLote([{ id: 1 }, { id: 2 }, { id: 3 }]);
    expect(r.eliminadas).toEqual([{ id: 1 }]);
    expect(r.error).toBeInstanceOf(Error);
  });
});

describe('mensajes', () => {
  it('aviso de cuentas con historial', () => {
    expect(avisosDeLote({ pendientes: [], conHistorial: [1, 2, 3] })).toEqual(
      ['3 cuentas tienen historial: elimínalas una por una para confirmar con código.']);
    expect(avisosDeLote({ pendientes: [], conHistorial: [] })).toEqual([]);
  });
  it('toast del 202', () => {
    expect(mensajeBajaPendiente(3)).toBe('La cuenta quedará eliminada cuando terminen 3 revocaciones.');
    expect(mensajeBajaPendiente(1)).toBe('La cuenta quedará eliminada cuando terminen 1 revocación.');
  });
});
