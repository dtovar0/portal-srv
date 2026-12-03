/**
 * Traduce el error de `POST/PUT /platforms` a mensaje general y errores por
 * campo (DIS-017, contrato `plataformas-integracion.md`, sección "Errores").
 */

import { ApiError } from '@/lib/api';

/** Campos que el formulario muestra junto a su control. */
export const CAMPOS_DEL_FORMULARIO = [
  'name', 'description', 'area_id', 'direct_link',
  'integration_type', 'ldap_group_user_dn', 'ldap_group_admin_dn', 'clave',
] as const;

/** Nombre visible de los campos que no tienen control propio en el formulario. */
const ETIQUETAS: Record<string, string> = {
  logo_url: 'Logo',
  icon: 'Icono',
  bg_color: 'Color de fondo',
  text_color: 'Color de texto',
  status: 'Estado',
};

/** Mensajes por `code` del contrato; si llega otro, se usa el del backend. */
const MENSAJES: Record<string, string> = {
  dn_solo_superadmin:
    'Solo el superadmin define los grupos del directorio o cambia el tipo de integración.',
  plataforma_con_accesos:
    'No se puede cambiar el tipo, los grupos ni el área con accesos vigentes.',
  grupos_iguales: 'Los grupos de usuario y admin deben ser distintos.',
  grupo_en_uso: 'El grupo ya pertenece a otra plataforma.',
  clave_solo_superadmin: 'Solo el superadmin puede cambiar la clave de la plataforma.',
  clave_en_uso: 'Ya existe una plataforma con esa clave.',
};

const MENSAJE_404 = 'El área o la plataforma ya no está en tu alcance. Recarga la lista.';
export const MENSAJE_REVISA_CAMPOS = 'Revisa los campos marcados.';
const MENSAJE_GENERICO = 'No se pudo guardar la plataforma.';

export interface SaveErrorView {
  message: string;
  fields: Record<string, string>;
}

export function describeSaveError(err: unknown): SaveErrorView {
  if (!(err instanceof ApiError)) {
    return { message: err instanceof Error ? err.message : MENSAJE_GENERICO, fields: {} };
  }
  if (err.status === 404) return { message: MENSAJE_404, fields: {} };

  if (err.code === 'grupos_iguales') {
    return { message: MENSAJES.grupos_iguales, fields: { ldap_group_admin_dn: MENSAJES.grupos_iguales } };
  }
  const propios = CAMPOS_DEL_FORMULARIO as readonly string[];
  // 409 `clave_en_uso` y `grupo_en_uso` traen `fields` con el control que choca (FNC-236):
  // se marca, y el mensaje del servidor (que nombra el grupo o la clave) queda en el campo y el toast usa el del contrato.
  if (err.code === 'clave_en_uso' || err.code === 'grupo_en_uso') {
    const marcados: Record<string, string> = {};
    for (const [campo, mensaje] of Object.entries(err.fields)) {
      if (propios.includes(campo)) marcados[campo] = mensaje;
    }
    return { message: MENSAJES[err.code], fields: marcados };
  }
  if (err.code && MENSAJES[err.code]) return { message: MENSAJES[err.code], fields: {} };

  const fields: Record<string, string> = {};
  const otros: string[] = [];
  for (const [campo, mensaje] of Object.entries(err.fields)) {
    if (propios.includes(campo)) fields[campo] = mensaje;
    else otros.push(`${ETIQUETAS[campo] ?? campo}: ${mensaje}`);
  }
  if (Object.keys(fields).length > 0 || otros.length > 0) {
    return { message: [MENSAJE_REVISA_CAMPOS, ...otros].join(' '), fields };
  }
  return { message: err.message || MENSAJE_GENERICO, fields: {} };
}

/** Mensajes fijos de `DELETE /platforms/<id>` por estado (sin detalles del servidor). */
const MENSAJES_BAJA: Record<number, string> = {
  403: 'No tienes permiso para eliminar esta plataforma.',
  404: 'La plataforma ya no existe o no está en tu alcance. Recarga la lista.',
  409: 'No se puede eliminar una plataforma con accesos vigentes.',
};
const MENSAJE_BAJA_GENERICO = 'No se pudo eliminar la plataforma.';

export function describeDeleteError(err: unknown): string {
  if (err instanceof ApiError) return MENSAJES_BAJA[err.status] ?? MENSAJE_BAJA_GENERICO;
  return MENSAJE_BAJA_GENERICO;
}
