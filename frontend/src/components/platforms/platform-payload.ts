/**
 * Validación previa y cuerpo de `POST/PUT /platforms` (DIS-017, contrato
 * `plataformas-integracion.md`). Sin estado ni interfaz.
 */

import { enlaceSeguro } from '@/lib/enlace-seguro';
import type { Platform, PlatformInput } from '@/lib/types';
import type { IntegrationValue } from './platform-integration-fields';

/** Largos de la lista blanca del contrato (`plataformas-integracion.md`). */
export const NOMBRE_MIN = 2;
export const NOMBRE_MAX = 100;
export const DESCRIPCION_MAX = 1000;
export const URL_MAX = 255;
/** Clave técnica (FNC-236): mismo patrón y largo que el backend. */
export const CLAVE_MAX = 50;
export const PATRON_CLAVE = /^[a-z0-9]+(-[a-z0-9]+)*$/;
/** Texto del contrato `plataformas-integracion.md` 1.7 (`fields.clave`). */
export const MENSAJE_CLAVE_INVALIDA =
  'Usa solo minúsculas, números y guiones (sin espacios, sin guion al inicio o al final ni dobles), hasta 50 caracteres.';
/** DIS-173: alta con la clave vacía y un nombre del que no se puede proponer. */
export const MENSAJE_CLAVE_SIN_ORIGEN = 'Escribe el nombre o una clave.';

/** Propone la clave desde el nombre: minúsculas, sin acentos y con guiones. */
export function proponerClave(nombre: string): string {
  return nombre
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, CLAVE_MAX)
    .replace(/-+$/g, '');
}

/**
 * Normaliza el enlace directo ingresado por el usuario.
 * Si el usuario omite el protocolo (ej. "google.com", "localhost:3000", "app.local/panel"),
 * se le antepone "https://" automáticamente para evitar errores de validación y agilizar el alta.
 */
export function normalizarEnlaceDirecto(valor: string | null | undefined): string {
  if (!valor) return '';
  const limpio = valor.trim();
  if (!limpio) return '';
  if (/^https:\/\//i.test(limpio)) return limpio;
  if (/^\/\//.test(limpio)) return `https:${limpio}`;
  if (/^(http:\/\/|ftp:\/\/|javascript:|mailto:|data:|file:)/i.test(limpio)) return limpio;
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//.test(limpio)) return limpio;
  return `https://${limpio}`;
}

/** Validación previa al envío; el backend vuelve a validar todo. */
/** DIS-133: sin «Omitir enlace» el enlace es obligatorio. */
export const MENSAJE_ENLACE_OBLIGATORIO = 'Escribe el enlace o activa «Omitir enlace».';

export function validate(
  form: PlatformInput,
  integration: IntegrationValue,
  { enlaceObligatorio = false, esAlta = false }: { enlaceObligatorio?: boolean; esAlta?: boolean } = {},
) {
  const errors: Record<string, string> = {};
  const name = form.name?.trim() ?? '';
  if (name.length < NOMBRE_MIN || name.length > NOMBRE_MAX) {
    errors.name = `El nombre debe tener entre ${NOMBRE_MIN} y ${NOMBRE_MAX} caracteres.`;
  }
  if (!form.description?.trim()) errors.description = 'La descripción es obligatoria.';
  if (!form.area_id) errors.area_id = 'Selecciona un área.';
  const clave = form.clave?.trim() ?? '';
  if (!clave && esAlta && !proponerClave(name)) {
    errors.clave = MENSAJE_CLAVE_SIN_ORIGEN;
  } else if (clave && (clave.length > CLAVE_MAX || !PATRON_CLAVE.test(clave))) {
    errors.clave = clave.length > CLAVE_MAX
      ? `La clave no puede superar ${CLAVE_MAX} caracteres.`
      : MENSAJE_CLAVE_INVALIDA;
  }
  const link = normalizarEnlaceDirecto(form.direct_link);
  if (link && !enlaceSeguro(link)) errors.direct_link = 'Usa una dirección https://.';
  else if (!link && enlaceObligatorio) errors.direct_link = MENSAJE_ENLACE_OBLIGATORIO;
  const dnUsuario = integration.ldap_group_user_dn.trim().toLowerCase();
  if (dnUsuario && dnUsuario === integration.ldap_group_admin_dn.trim().toLowerCase()) {
    errors.ldap_group_admin_dn = 'Los grupos de usuario y admin deben ser distintos.';
  }
  return errors;
}

/**
 * Cuerpo de `POST/PUT /platforms`. Un admin de área nunca envía DN ni, en la
 * edición, el tipo (`403 dn_solo_superadmin`); un DN vacío o sin cambios no
 * se envía (el backend lo deriva en el alta y lo conserva en la edición).
 */
export function buildPayload(
  form: PlatformInput,
  integration: IntegrationValue,
  initial: IntegrationValue,
  { isEdit, isSuperadmin, currentType, claveActual }: {
    isEdit: boolean; isSuperadmin: boolean; currentType: Platform['integration_type'] | null;
    /** Clave guardada de la plataforma que se edita. */
    claveActual?: string;
  },
): PlatformInput {
  const payload: PlatformInput = {
    ...form,
    name: form.name?.trim(),
    description: form.description?.trim(),
    direct_link: normalizarEnlaceDirecto(form.direct_link),
  };
  // Alta: vacía no se envía (el servidor la propone). Edición: solo el superadmin y si cambió.
  const clave = form.clave?.trim() ?? '';
  if (!clave || (isEdit && (!isSuperadmin || clave === claveActual))) delete payload.clave;
  else payload.clave = clave;
  if (!isEdit) {
    payload.integration_type = integration.integration_type || 'conector';
  } else if (integration.integration_type && isSuperadmin) {
    payload.integration_type = integration.integration_type;
  }
  const tipo = !isEdit ? payload.integration_type : (integration.integration_type || currentType || '');
  if (isSuperadmin && tipo === 'ldap') {
    for (const campo of ['ldap_group_user_dn', 'ldap_group_admin_dn'] as const) {
      const dn = integration[campo].trim();
      if (dn && dn !== initial[campo]) payload[campo] = dn;
    }
  }
  return payload;
}
