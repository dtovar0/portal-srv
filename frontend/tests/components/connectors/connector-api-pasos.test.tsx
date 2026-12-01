/**
 * DIS-167: formulario del conector `api` con el esquema 1.8 (`por_nivel`, pasos,
 * `evaluar`, `capturar`, `si_falta_captura`). Sin pérdida de datos al guardar, edición
 * de los campos nuevos y errores del servidor junto a cada campo. Sin secretos.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ConnectorItem } from '@/lib/access/types';

vi.mock('@/lib/access/connectors', () => ({
  connectorsApi: { create: vi.fn(), update: vi.fn() },
}));

import { ApiError } from '@/lib/api';
import { connectorsApi } from '@/lib/access/connectors';
import { ConnectorForm } from '@/components/connectors/connector-form';
import { cuerpoConector, formularioDesde } from '@/components/connectors/connector-catalog';
import { describeConnectorSaveError } from '@/components/connectors/connector-errors';
import { PLANTILLAS_CONECTOR } from '@/components/connectors/connector-plantillas';
import { validarParametros } from '@/components/connectors/connector-params';

const save = vi.mocked(connectorsApi.update);

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const BUSCAR = { jsonrpc: '2.0', id: 1, method: 'user.get', params: { filter: { username: '{usuario}' }, output: ['userid'] } };

/** Ejemplo de Zabbix 7.2 del contrato `conectores-y-ejecuciones.md` 1.8. */
const ZABBIX_PARAMS = {
  auth: { esquema: 'bearer' },
  por_nivel: { usuario: { rol: 'ROL_USUARIO', grupo: 'GRUPO_USUARIO' }, admin: { rol: 'ROL_ADMIN', grupo: 'GRUPO_ADMIN' } },
  otorgar: {
    metodo: 'POST', ruta: '/api_jsonrpc.php',
    cuerpo: { jsonrpc: '2.0', id: 1, method: 'user.create',
      params: { username: '{usuario}', roleid: '{nivel.rol}', usrgrps: [{ usrgrpid: '{nivel.grupo}' }] } },
    evaluar: { error: 'error', error_sin_cambios: ['already exists'] },
  },
  consultar: { metodo: 'POST', ruta: '/api_jsonrpc.php', cuerpo: BUSCAR, evaluar: { error: 'error', ausente_si_vacio: 'result' } },
  revocar: [
    { metodo: 'POST', ruta: '/api_jsonrpc.php', cuerpo: BUSCAR, evaluar: { error: 'error' },
      capturar: { userid: 'result.0.userid' }, si_falta_captura: 'sin_cambios' },
    { metodo: 'POST', ruta: '/api_jsonrpc.php',
      cuerpo: { jsonrpc: '2.0', id: 1, method: 'user.delete', params: ['{capturado.userid}'] }, evaluar: { error: 'error' } },
  ],
};

function conector(params: Record<string, unknown>): ConnectorItem {
  return {
    id: 4, name: 'Zabbix', platform: { id: 12, name: 'Monitoreo', area_id: 3, area: 'TI' },
    platform_id: 12, type: 'api', host: 'zabbix.ejemplo.local', port: 443, params, credential_ref: 'pokemon/zabbix-api',
    credential_status: 'ok', active: true, updated_at: '2026-12-01T10:00:00Z',
  };
}
const ZABBIX = conector(ZABBIX_PARAMS);
const SIMPLE = conector({
  auth: { esquema: 'bearer' },
  otorgar: { metodo: 'POST', ruta: '/usuarios', cuerpo: { rol: '{nivel}' } },
  revocar: { metodo: 'DELETE', ruta: '/usuarios/{correo}' },
});

function abrir(guardado: ConnectorItem) {
  render(<ConnectorForm conectorId={4} guardado={guardado} onSaved={vi.fn()} onStale={vi.fn()} />);
}
const guardar = () => fireEvent.click(screen.getByRole('button', { name: 'Guardar conector' }));
const grupoPaso = (n: number, de: number) => screen.getAllByRole('group', { name: `Paso ${n} de ${de}` });

describe('sin pérdida de datos (esquema 1.8)', () => {
  it('cargar y guardar sin cambios conserva todos los params del ejemplo de Zabbix', () => {
    const { params } = cuerpoConector(formularioDesde(ZABBIX), ZABBIX);
    expect(params).toEqual(ZABBIX_PARAMS);
  });

  it('el formulario guarda sin cambios los mismos params (sin bloquearlos la validación local)', async () => {
    save.mockResolvedValue({ status: 'success', connector: ZABBIX });
    abrir(ZABBIX);
    guardar();
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][1].params).toEqual(ZABBIX_PARAMS);
  });

  it('muestra los pasos de revocar y sus campos nuevos', () => {
    abrir(ZABBIX);
    expect(grupoPaso(1, 2)).toHaveLength(1);
    const segundo = within(grupoPaso(2, 2)[0]);
    expect((segundo.getByLabelText('Capturar valores (JSON)') as HTMLTextAreaElement).value).toBe('');
    expect((screen.getByLabelText('Valores por nivel (JSON)') as HTMLTextAreaElement).value).toContain('ROL_ADMIN');
    expect((screen.getAllByLabelText('Evaluar: ruta del error')[0] as HTMLInputElement).value).toBe('error');
  });
});

describe('edición de los campos nuevos', () => {
  it('edita por_nivel y lo envía como objeto', async () => {
    save.mockResolvedValue({ status: 'success', connector: ZABBIX });
    abrir(ZABBIX);
    fireEvent.change(screen.getByLabelText('Valores por nivel (JSON)'), {
      target: { value: '{"usuario": {"rol": "3"}, "admin": {"rol": "7"}}' },
    });
    guardar();
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls[0][1].params).toEqual({ ...ZABBIX_PARAMS, por_nivel: { usuario: { rol: '3' }, admin: { rol: '7' } } });
  });

  it('valida por_nivel: niveles conocidos, mismos campos y valores sin llaves', () => {
    const base = formularioDesde(ZABBIX).params;
    const con = (valor: string) => validarParametros('api', { ...base, por_nivel: valor }).por_nivel;
    expect(con('{"usuario": {"rol": "1"}}')).toBeUndefined();
    expect(con('{"otro": {"rol": "1"}}')).toBeTruthy();
    expect(con('{"usuario": {"rol": "1"}, "admin": {"grupo": "1"}}')).toBeTruthy();
    expect(con('{"usuario": {"rol": "{x}"}}')).toBeTruthy();
  });

  it('agrega y quita pasos (1 a 3) y arma la lista', async () => {
    save.mockResolvedValue({ status: 'success', connector: SIMPLE });
    abrir(SIMPLE);
    expect(screen.queryAllByRole('group', { name: /^Paso / })).toHaveLength(0);
    fireEvent.click(screen.getAllByRole('button', { name: 'Agregar paso' })[1]); // revocar
    const segundo = within(grupoPaso(2, 2)[0]);
    fireEvent.change(segundo.getByLabelText('Método HTTP *'), { target: { value: 'POST' } });
    fireEvent.change(segundo.getByLabelText('Ruta *'), { target: { value: '/baja/{capturado.id}' } });
    // {capturado.id} necesita un paso anterior que lo capture.
    guardar();
    expect(save).not.toHaveBeenCalled();
    expect(within(grupoPaso(2, 2)[0]).getByLabelText('Ruta *').getAttribute('aria-invalid')).toBe('true');
    const primero = within(grupoPaso(1, 2)[0]);
    fireEvent.change(primero.getByLabelText('Capturar valores (JSON)'), { target: { value: '{"id": "result.0.id"}' } });
    guardar();
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls[0][1].params.revocar).toEqual([
      { metodo: 'DELETE', ruta: '/usuarios/{correo}', capturar: { id: 'result.0.id' } },
      { metodo: 'POST', ruta: '/baja/{capturado.id}' },
    ]);
    // Quitar el último vuelve a un solo paso (objeto) y no envía el paso quitado.
    save.mockClear();
    const quitar = screen.getByRole('button', { name: 'Quitar el paso 2' });
    quitar.focus();
    fireEvent.click(quitar);
    expect(screen.queryAllByRole('group', { name: /^Paso / })).toHaveLength(0);
    // El botón «Quitar» desaparece: el foco va a «Agregar paso» de esa operación, no a `body`.
    await waitFor(() => expect((document.activeElement as HTMLElement | null)?.textContent).toBe('Agregar paso'));
    expect(document.activeElement).not.toBe(document.body);
    fireEvent.change(screen.getAllByLabelText('Capturar valores (JSON)')[1], { target: { value: '' } });
    guardar();
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls[0][1].params.revocar).toEqual({ metodo: 'DELETE', ruta: '/usuarios/{correo}' });
  });

  it('con tres pasos no permite agregar más', () => {
    abrir(SIMPLE);
    const agregar = () => screen.getAllByRole('button', { name: 'Agregar paso' })[0];
    fireEvent.click(agregar());
    fireEvent.click(agregar());
    expect(grupoPaso(3, 3)).toHaveLength(1);
    expect(agregar().getAttribute('aria-disabled')).toBe('true');
  });

  it('«Evaluar» y «Si falta lo capturado» aparecen según el contexto', () => {
    abrir(ZABBIX);
    // ausente_si_vacio solo en consultar; error_sin_cambios no en consultar.
    expect(screen.getAllByLabelText('Evaluar: lista vacía = sin acceso')).toHaveLength(1);
    expect(screen.getAllByLabelText('Evaluar: errores «ya estaba así» (JSON)')).toHaveLength(3);
    expect(screen.getAllByLabelText('Si falta lo capturado')).toHaveLength(1);
  });
});

describe('errores del servidor por campo', () => {
  it('asigna params.<operación>.<paso>.<campo> al campo del paso', () => {
    const err = new ApiError(422, 'x', { code: 'validation_error', fields: {
      'params.revocar.2.ruta': 'x', 'params.revocar.1.capturar': 'x', 'params.por_nivel': 'x', 'params.otorgar.evaluar.error': 'x',
    } });
    const { paramFields } = describeConnectorSaveError(err, 'api');
    expect(Object.keys(paramFields).sort()).toEqual(
      ['otorgar.evaluar.error', 'por_nivel', 'revocar.capturar', 'revocar.paso2.ruta'],
    );
  });

  it('un 422 marca el campo del segundo paso y lo enfoca', async () => {
    save.mockRejectedValue(new ApiError(422, 'x', { code: 'validation_error', fields: { 'params.revocar.2.ruta': 'x' } }));
    abrir(ZABBIX);
    guardar();
    await waitFor(() => {
      const ruta = within(grupoPaso(2, 2)[0]).getByLabelText('Ruta *');
      expect(ruta.getAttribute('aria-invalid')).toBe('true');
      expect(document.activeElement).toBe(ruta);
    });
  });
});

describe('ayuda y plantilla', () => {
  it('la pista de la ruta lista las marcas y la regla de {capturado.x}', () => {
    abrir(SIMPLE);
    const pista = document.getElementById(screen.getAllByLabelText('Ruta *')[0].getAttribute('aria-describedby')!.split(' ').pop()!);
    for (const marca of ['{correo}', '{usuario}', '{nivel}', '{plataforma}', '{nivel.campo}', '{capturado.nombre}']) {
      expect(pista?.textContent).toContain(marca);
    }
    expect(pista?.textContent).toContain('solo en pasos posteriores');
  });

  it('«Zabbix (JSON-RPC)» rellena el formulario con el ejemplo y la referencia, sin pedir secretos', async () => {
    render(<ConnectorForm conectorId={null} guardado={null} onSaved={vi.fn()} onStale={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('Plantilla'), { target: { value: 'zabbix' } });
    expect((screen.getByLabelText('Referencia de la credencial *') as HTMLInputElement).value).toBe('pokemon/zabbix-api');
    expect(grupoPaso(2, 2)).toHaveLength(1);
    expect(document.querySelector('input[type="password"]')).toBeNull();
    expect(cuerpoConector({ ...formularioDesde(null), params: formularioDesde(ZABBIX).params }, null).params).toEqual(ZABBIX_PARAMS);
    expect(PLANTILLAS_CONECTOR[0].params).toEqual(ZABBIX_PARAMS);
    expect(JSON.stringify(PLANTILLAS_CONECTOR)).not.toMatch(/passw|secret|token/i);
  });
});
