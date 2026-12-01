/**
 * Plantillas de parámetros del conector `api` (DIS-167). Rellenan el formulario
 * (no se guarda nada hasta pulsar «Guardar conector»). Solo datos: la credencial
 * es la referencia del gestor, nunca el secreto.
 */

import type { ConnectorType } from '@/lib/access/types';

export interface PlantillaConector {
  id: string;
  nombre: string;
  tipo: ConnectorType;
  /** Referencia del ítem del gestor de secretos. */
  credential_ref: string;
  params: Record<string, unknown>;
  /** Qué debe reemplazar la persona. */
  aviso: string;
}

const SOLICITUD = '/api_jsonrpc.php';
const BUSCAR_USUARIO = {
  jsonrpc: '2.0', id: 1, method: 'user.get', params: { filter: { username: '{usuario}' }, output: ['userid'] },
};

/** Ejemplo de Zabbix 7.2 del contrato `conectores-y-ejecuciones.md` 1.8. */
export const PLANTILLAS_CONECTOR: PlantillaConector[] = [{
  id: 'zabbix',
  nombre: 'Zabbix (JSON-RPC)',
  tipo: 'api',
  credential_ref: 'pokemon/zabbix-api',
  aviso: 'Reemplaza ROL_USUARIO, GRUPO_USUARIO, ROL_ADMIN y GRUPO_ADMIN por los identificadores reales y revisa el host.',
  params: {
    auth: { esquema: 'bearer' },
    por_nivel: {
      usuario: { rol: 'ROL_USUARIO', grupo: 'GRUPO_USUARIO' },
      admin: { rol: 'ROL_ADMIN', grupo: 'GRUPO_ADMIN' },
    },
    otorgar: {
      metodo: 'POST', ruta: SOLICITUD,
      cuerpo: {
        jsonrpc: '2.0', id: 1, method: 'user.create',
        params: { username: '{usuario}', roleid: '{nivel.rol}', usrgrps: [{ usrgrpid: '{nivel.grupo}' }] },
      },
      evaluar: { error: 'error', error_sin_cambios: ['already exists'] },
    },
    consultar: {
      metodo: 'POST', ruta: SOLICITUD, cuerpo: BUSCAR_USUARIO,
      evaluar: { error: 'error', ausente_si_vacio: 'result' },
    },
    revocar: [
      {
        metodo: 'POST', ruta: SOLICITUD, cuerpo: BUSCAR_USUARIO, evaluar: { error: 'error' },
        capturar: { userid: 'result.0.userid' }, si_falta_captura: 'sin_cambios',
      },
      {
        metodo: 'POST', ruta: SOLICITUD,
        cuerpo: { jsonrpc: '2.0', id: 1, method: 'user.delete', params: ['{capturado.userid}'] },
        evaluar: { error: 'error' },
      },
    ],
  },
}];

export const plantillasDe = (tipo: string) => PLANTILLAS_CONECTOR.filter((p) => p.tipo === tipo);
