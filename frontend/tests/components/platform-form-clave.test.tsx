/**
 * DIS-171: campo «Clave» del formulario de plataforma (contrato `plataformas-integracion.md` 1.7):
 * propuesta desde el nombre, solo lectura para el admin de área, validación y errores.
 */
import { cleanup, fireEvent, render as rtlRender, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '@/components/toast';
import { ApiError } from '@/lib/api';
import type { Area, ManagedUser, Platform } from '@/lib/types';

function render(ui: React.ReactElement, options?: Parameters<typeof rtlRender>[1]) {
  return rtlRender(<ToastProvider>{ui}</ToastProvider>, options);
}

vi.mock('@/lib/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('@/lib/api')>();
  return {
    ApiError: real.ApiError,
    api: {
      areas: vi.fn(), platforms: vi.fn(), users: vi.fn(),
      createPlatform: vi.fn(), updatePlatform: vi.fn(), deletePlatform: vi.fn(),
      createArea: vi.fn(), updateArea: vi.fn(), deleteArea: vi.fn(),
      platformAccess: vi.fn(), grantPlatformAccess: vi.fn(), revokeAccess: vi.fn(),
    },
  };
});

// DIS-137: resumen de la bandeja para «N por aprobar» de la tarjeta de área.
vi.mock('@/lib/access/requests', () => ({ requestsApi: { inboxStats: vi.fn() } }));

const permisos = { is_admin: false, is_area_admin: true };
vi.mock('@/components/session-provider', () => ({
  useSession: () => ({ session: { permissions: permisos }, loading: false, error: null }),
}));
vi.mock('next/link', () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>{children}</a>
  ),
}));

import { api } from '@/lib/api';
import { requestsApi } from '@/lib/access/requests';
import { PlatformAdmin } from '@/components/platform-admin';
import { AYUDA_CLAVE } from '@/components/platforms/platform-form';
import { MENSAJE_CLAVE_INVALIDA, proponerClave } from '@/components/platforms/platform-payload';
import { clearAsyncCache } from '@/lib/use-async';
import { elegirEnSelector, opcionesSelector, selector, valorSelector } from '../utils/selector-toolbar';

const AREAS = [{ id: 3, name: 'Finanzas' }] as Area[];
const PLATAFORMA = {
  id: 12, name: 'Contabilidad', description: 'ERP contable', area_id: 3, area_name: 'Finanzas',
  clave: 'contabilidad', direct_link: 'https://erp.ejemplo.local', bg_color: '', text_color: '', status: 'Activo',
} as Platform;

function comoSuperadmin() {
  permisos.is_admin = true;
  permisos.is_area_admin = false;
}

function respuesta(warnings: { code: string; message: string }[] = []) {
  return { status: 'success', platform: { ...PLATAFORMA, name: 'Nueva' }, warnings };
}

beforeEach(() => {
  vi.clearAllMocks();
  if (typeof window !== 'undefined') {
    window.history.replaceState({}, '', '/');
    window.localStorage.clear();
  }
  permisos.is_admin = false;
  permisos.is_area_admin = true;
  vi.mocked(api.areas).mockResolvedValue(AREAS);
  vi.mocked(api.platforms).mockResolvedValue([PLATAFORMA]);
  vi.mocked(api.users).mockResolvedValue([]);
  vi.mocked(api.platformAccess).mockResolvedValue({ items: [], total: 0 });
  vi.mocked(api.createPlatform).mockResolvedValue(respuesta());
  vi.mocked(api.updatePlatform).mockResolvedValue(respuesta());
  vi.mocked(requestsApi.inboxStats).mockResolvedValue({
    total: 0, by_status: { pendiente: 0, aprobada: 0, rechazada: 0 }, by_area: [], by_platform: [],
    pending_by_area: [],
  });
});

afterEach(() => cleanup());

function dialogo() {
  return within(screen.queryByRole('alertdialog') ?? screen.getByRole('dialog'));
}

async function abrirAlta() {
  render(<PlatformAdmin />);
  fireEvent.click(await screen.findByText('Finanzas'));
  await screen.findByText('Contabilidad');
  fireEvent.click(screen.getByRole('button', { name: /nuevo/i }));
  const modal = dialogo();
  fireEvent.change(modal.getByLabelText(/^Nombre/), { target: { value: 'Nueva' } });
  fireEvent.change(modal.getByLabelText(/^Descripción/), { target: { value: 'Descripción' } });
  // DIS-133: sin «Omitir enlace» el enlace es obligatorio.
  fireEvent.change(modal.getByLabelText(/^Enlace/), { target: { value: 'https://nueva.ejemplo.local' } });
  return modal;
}

function avanzarYGuardar(modal: ReturnType<typeof dialogo>) {
  // Límite de pasos: si una validación bloquea el avance, la prueba falla en
  // lugar de quedarse en un bucle infinito.
  for (let i = 0; i < 5 && modal.queryByText('Guardar') === null && modal.queryByText('Siguiente') !== null; i++) {
    fireEvent.click(modal.getByText('Siguiente'));
  }
  fireEvent.click(modal.getByText('Guardar'));
}

describe('proponerClave', () => {
  it('minúsculas, sin acentos y con guiones', () => {
    expect(proponerClave('Contabilidad ERP')).toBe('contabilidad-erp');
    expect(proponerClave('  Gestión de Años_Ñandú!! ')).toBe('gestion-de-anos-nandu');
    expect(proponerClave('---')).toBe('');
    expect(proponerClave('a'.repeat(49) + ' b')).toHaveLength(49);
  });
});

describe('PlatformForm: clave', () => {
  it('en el alta se propone desde el nombre hasta que se edita a mano', async () => {
    const modal = await abrirAlta();
    const clave = modal.getByLabelText(/^Clave/) as HTMLInputElement;
    expect(clave.value).toBe('nueva');
    fireEvent.change(modal.getByLabelText(/^Nombre/), { target: { value: 'Gestión Total' } });
    expect(clave.value).toBe('gestion-total');
    fireEvent.change(clave, { target: { value: 'mi-clave' } });
    fireEvent.change(modal.getByLabelText(/^Nombre/), { target: { value: 'Otro nombre' } });
    expect(clave.value).toBe('mi-clave');
    expect(modal.getByText(AYUDA_CLAVE)).toBeTruthy();
    expect(clave.getAttribute('aria-describedby')).toContain('platform-clave-ayuda');
  });

  it('se envía la clave en el alta; vacía no se envía', async () => {
    const modal = await abrirAlta();
    avanzarYGuardar(modal);
    await waitFor(() => expect(api.createPlatform).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.createPlatform).mock.calls[0][0]).toMatchObject({ clave: 'nueva' });
    cleanup();
    vi.clearAllMocks();
    vi.mocked(api.areas).mockResolvedValue(AREAS);
    vi.mocked(api.platforms).mockResolvedValue([PLATAFORMA]);
    vi.mocked(api.users).mockResolvedValue([]);
    vi.mocked(api.createPlatform).mockResolvedValue(respuesta());
    const modal2 = await abrirAlta();
    fireEvent.change(modal2.getByLabelText(/^Clave/), { target: { value: '' } });
    avanzarYGuardar(modal2);
    await waitFor(() => expect(api.createPlatform).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.createPlatform).mock.calls[0][0]).not.toHaveProperty('clave');
  });

  it('valida el patrón antes de enviar', async () => {
    const modal = await abrirAlta();
    fireEvent.change(modal.getByLabelText(/^Clave/), { target: { value: 'Mala_Clave' } });
    fireEvent.click(modal.getByText('Siguiente'));
    expect(await modal.findByText(MENSAJE_CLAVE_INVALIDA)).toBeTruthy();
    expect(api.createPlatform).not.toHaveBeenCalled();
  });

  it('al editar, el admin de área la ve de solo lectura y no la envía', async () => {
    render(<PlatformAdmin />);
    fireEvent.click(await screen.findByText('Finanzas'));
    fireEvent.click(await screen.findByLabelText('Seleccionar Contabilidad'));
    fireEvent.click(screen.getByRole('button', { name: /Editar Contabilidad/i }));
    const modal = dialogo();
    const clave = modal.getByLabelText(/^Clave/) as HTMLInputElement;
    expect(clave.value).toBe('contabilidad');
    expect(clave.readOnly).toBe(true);
    expect(modal.getByText(/Solo el superadmin puede cambiarla\./)).toBeTruthy();
    fireEvent.change(modal.getByLabelText(/^Nombre/), { target: { value: 'Contabilidad 2' } });
    expect(clave.value).toBe('contabilidad');
    avanzarYGuardar(modal);
    await waitFor(() => expect(api.updatePlatform).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.updatePlatform).mock.calls[0][1]).not.toHaveProperty('clave');
  });

  it('al editar, el superadmin la cambia y solo se envía si cambió', async () => {
    comoSuperadmin();
    render(<PlatformAdmin />);
    fireEvent.click(await screen.findByText('Finanzas'));
    fireEvent.click(await screen.findByLabelText('Seleccionar Contabilidad'));
    fireEvent.click(screen.getByRole('button', { name: /Editar Contabilidad/i }));
    const modal = dialogo();
    const clave = modal.getByLabelText(/^Clave/) as HTMLInputElement;
    expect(clave.readOnly).toBe(false);
    fireEvent.change(clave, { target: { value: 'conta-nueva' } });
    avanzarYGuardar(modal);
    await waitFor(() => expect(api.updatePlatform).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.updatePlatform).mock.calls[0][1]).toMatchObject({ clave: 'conta-nueva' });
  });

  it('la tabla muestra la clave junto al nombre', async () => {
    render(<PlatformAdmin />);
    fireEvent.click(await screen.findByText('Finanzas'));
    expect(await screen.findByText('contabilidad')).toBeTruthy();
  });
});

describe('PlatformForm: errores de la clave', () => {
  async function guardarConError(error: ApiError) {
    comoSuperadmin();
    vi.mocked(api.createPlatform).mockRejectedValue(error);
    const modal = await abrirAlta();
    avanzarYGuardar(modal);
    return modal;
  }

  it('409 clave_en_uso: marca el campo y avisa en el toast', async () => {
    const modal = await guardarConError(new ApiError(409, 'x', {
      code: 'clave_en_uso', fields: { clave: 'La clave «nueva» ya la usa «Otra».' },
    }));
    expect(await modal.findByText('La clave «nueva» ya la usa «Otra».')).toBeTruthy();
    expect(modal.getByLabelText(/^Clave/).getAttribute('aria-invalid')).toBe('true');
    expect(screen.getAllByText('Ya existe una plataforma con esa clave.').length).toBeGreaterThan(0);
  });

  it('422 con fields.clave: marca el campo y vuelve al paso de la clave', async () => {
    comoSuperadmin();
    vi.mocked(api.createPlatform).mockRejectedValue(
      new ApiError(422, 'Datos no válidos.', { code: 'validacion', fields: { clave: 'Clave no válida.' } }),
    );
    const modal = await abrirAlta();
    fireEvent.click(modal.getByText('Siguiente'));
    fireEvent.click(modal.getByText('Siguiente'));
    fireEvent.click(modal.getByText('Guardar'));
    expect(await modal.findByText('Clave no válida.')).toBeTruthy();
    expect(modal.getByLabelText(/^Clave/)).toBeTruthy();
  });

  it('409 grupo_en_uso: el toast muestra el mensaje del contrato', async () => {
    const modal = await guardarConError(new ApiError(409, 'x', {
      code: 'grupo_en_uso', fields: { ldap_group_user_dn: 'Ya lo usa «Otra».' },
    }));
    expect((await modal.findAllByText('El grupo ya pertenece a otra plataforma.')).length).toBeGreaterThan(0);
  });

  it('403 clave_solo_superadmin y 409 plataforma_con_accesos: mensaje en el toast', async () => {
    for (const [code, status, mensaje] of [
      ['clave_solo_superadmin', 403, 'Solo el superadmin puede cambiar la clave de la plataforma.'],
      ['plataforma_con_accesos', 409, 'No se puede cambiar el tipo, los grupos ni el área con accesos vigentes.'],
    ] as const) {
      cleanup();
      const modal = await guardarConError(new ApiError(status, 'x', { code }));
      expect((await modal.findAllByText(mensaje)).length).toBeGreaterThan(0);
    }
  });

  it('el aviso clave_sin_renombrar_grupos se muestra tras guardar', async () => {
    vi.mocked(api.createPlatform).mockResolvedValue(
      respuesta([{ code: 'clave_sin_renombrar_grupos', message: 'Renombra los grupos del directorio a la clave nueva.' }]),
    );
    const modal = await abrirAlta();
    avanzarYGuardar(modal);
    expect(await screen.findByText('Guardada con avisos')).toBeTruthy();
    expect(screen.getAllByText(/Renombra los grupos del directorio a la clave nueva\./).length).toBeGreaterThan(0);
  });
});
