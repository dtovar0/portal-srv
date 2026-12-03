/**
 * Baja de cuentas (DIS-172, contrato `usuarios-directorio.md` v4, FNC-241).
 *
 * `DELETE /users/<id>` sin código borra la cuenta sin historial (`200`) y responde
 * `409 confirmacion_requerida` si tiene accesos o solicitudes: entonces se pide el código
 * (`POST .../confirmacion-borrado`) y se reintenta con él. Con código, `200` (baja aplicada)
 * o `202` (baja pendiente de N revocaciones).
 */

import { api, ApiError } from './api';
import { eliminarEnLote } from './eliminar-en-lote';

export type ResultadoBaja =
  | { estado: 'eliminada' }
  | { estado: 'pendiente'; revocaciones: number }
  | { estado: 'requiere_codigo' };

/** Una baja; `requiere_codigo` cuando el servidor exige confirmar con código. Otros errores se propagan. */
export async function darDeBaja(id: number, codigo?: string): Promise<ResultadoBaja> {
  try {
    const respuesta = codigo ? await api.deleteUser(id, codigo) : await api.deleteUser(id);
    if (respuesta?.eliminacion_pendiente) {
      return { estado: 'pendiente', revocaciones: respuesta.revocaciones ?? 0 };
    }
    return { estado: 'eliminada' };
  } catch (error) {
    if (error instanceof ApiError && error.code === 'confirmacion_requerida') {
      return { estado: 'requiere_codigo' };
    }
    throw error;
  }
}

export interface ResultadoBajaEnLote<T> {
  eliminadas: T[];
  /** Con `202`: quedan inactivas hasta que terminen sus revocaciones; no cuentan como eliminadas. */
  pendientes: { elemento: T; revocaciones: number }[];
  /** Con historial: no se borran en lote, se eliminan una por una con código. */
  conHistorial: T[];
  error: unknown | null;
}

/** Baja en lote: se salta las cuentas que piden código y separa las pendientes de las eliminadas. */
export async function darDeBajaEnLote<T extends { id: number }>(
  elementos: readonly T[],
): Promise<ResultadoBajaEnLote<T>> {
  const pendientes: ResultadoBajaEnLote<T>['pendientes'] = [];
  const conHistorial: T[] = [];
  const { eliminados, error } = await eliminarEnLote(elementos, async (elemento) => {
    const resultado = await darDeBaja(elemento.id);
    if (resultado.estado === 'pendiente') {
      pendientes.push({ elemento, revocaciones: resultado.revocaciones });
    } else if (resultado.estado === 'requiere_codigo') {
      conHistorial.push(elemento);
    }
  });
  const aparte = new Set<T>([...pendientes.map((p) => p.elemento), ...conHistorial]);
  return {
    eliminadas: eliminados.filter((e) => !aparte.has(e)),
    pendientes,
    conHistorial,
    error,
  };
}

export const plural = (n: number, uno: string, varios: string) => `${n} ${n === 1 ? uno : varios}`;

/** Aviso final de un lote: cuentas con historial y bajas pendientes (vacío si no hubo ninguna). */
export function avisosDeLote(r: { pendientes: unknown[]; conHistorial: unknown[] }): string[] {
  const avisos: string[] = [];
  if (r.conHistorial.length > 0) {
    avisos.push(
      r.conHistorial.length === 1
        ? '1 cuenta tiene historial: elimínala una por una para confirmar con código.'
        : `${r.conHistorial.length} cuentas tienen historial: elimínalas una por una para confirmar con código.`,
    );
  }
  if (r.pendientes.length > 0) {
    avisos.push(`${plural(r.pendientes.length, 'cuenta quedará eliminada', 'cuentas quedarán eliminadas')} cuando terminen sus revocaciones.`);
  }
  return avisos;
}

/** Texto del toast de una baja pendiente (`202`). */
export function mensajeBajaPendiente(revocaciones: number): string {
  return `La cuenta quedará eliminada cuando terminen ${plural(revocaciones, 'revocación', 'revocaciones')}.`;
}
