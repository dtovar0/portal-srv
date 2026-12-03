/**
 * DIS-173: toast legible sobre cualquier modal, error de campo sin ocupar altura
 * (ícono + `title` + texto `sr-only`), validación de «Clave» y modal de altura estable.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { Field, Modal, TextInput } from '@/components/form';
import { ToastProvider, useToast } from '@/components/toast';
import {
  MENSAJE_CLAVE_INVALIDA,
  MENSAJE_CLAVE_SIN_ORIGEN,
  validate,
} from '@/components/platforms/platform-payload';
import tailwind from '../../tailwind.config';
import { crearRaiz, simularCajas } from '../utils/dom-simulado';

beforeEach(() => {
  simularCajas();
  crearRaiz();
});
afterEach(cleanup);

const FUENTE = (ruta: string) => readFileSync(resolve(import.meta.dirname, '../../src', ruta), 'utf8');

function AvisoYModal() {
  const { avisar } = useToast();
  return (
    <>
      <button type="button" onClick={() => avisar('warning', 'Revisa los campos marcados', 'Datos incompletos')}>
        Avisar
      </button>
      <Modal title="Prueba" onClose={() => {}}>
        <p>Cuerpo</p>
      </Modal>
    </>
  );
}

describe('DIS-173: toast sobre el modal', () => {
  it('la región de avisos va en la capa z-60, por encima del modal (z-50), con z-60 definida', () => {
    render(<ToastProvider><AvisoYModal /></ToastProvider>);
    screen.getByRole('button', { name: 'Avisar' }).click();
    const region = document.querySelector('[data-fuera-de-trampa]') as HTMLElement;
    const velo = screen.getByRole('dialog').parentElement as HTMLElement;
    expect(region.className).toContain('z-60');
    expect(velo.className).toContain('z-50');
    expect((tailwind.theme?.extend as { zIndex: Record<string, string> }).zIndex['60']).toBe('60');
  });

  it('la tarjeta del toast es opaca: usa bg-panel-fill sin una opacidad fuera de la escala de Tailwind (/98 no existía y la dejaba transparente)', async () => {
    render(<ToastProvider><AvisoYModal /></ToastProvider>);
    screen.getByRole('button', { name: 'Avisar' }).click();
    const tarjeta = await screen.findByText('Revisa los campos marcados');
    const clases = (tarjeta.closest('.nx-toast') as HTMLElement).className;
    expect(clases).toMatch(/(^|\s)bg-panel-fill(\s|$)/);
    expect(FUENTE('components/toast.tsx')).not.toMatch(/bg-[a-z-]+\/98/);
  });
});

describe('DIS-173: error de campo sin altura', () => {
  it('sin error no hay ícono ni texto', () => {
    render(<Field label="Nombre"><TextInput id="n" /></Field>);
    expect(document.querySelector('[data-campo-error-icono]')).toBeNull();
  });

  it('con error: texto sr-only enlazado, ícono aria-hidden con title y sin min-h-5', () => {
    render(
      <Field label="Nombre" error="El nombre es obligatorio." errorId="n-error">
        <TextInput id="n" aria-invalid={true} aria-describedby="n-error" />
      </Field>,
    );
    const texto = document.getElementById('n-error') as HTMLElement;
    expect(texto.className).toContain('sr-only');
    expect(texto.textContent).toBe('El nombre es obligatorio.');
    expect(texto.className).not.toContain('min-h-5');
    expect(screen.getByLabelText('Nombre').getAttribute('aria-describedby')).toBe('n-error');
    const icono = document.querySelector('[data-campo-error-icono]') as HTMLElement;
    expect(icono.getAttribute('aria-hidden')).toBe('true');
    expect(icono.getAttribute('title')).toBe('El nombre es obligatorio.');
    expect(icono.className).toContain('pointer-events-none');
    // Mensaje visible al enfocar o pasar el puntero: sale del atributo (CSS), sin texto extra en el DOM.
    expect(icono.parentElement!.className).toContain('nx-campo-error');
    expect(icono.parentElement!.getAttribute('data-mensaje-error')).toBe('El nombre es obligatorio.');
    expect(screen.getAllByText('El nombre es obligatorio.')).toHaveLength(1);
    // El control sigue en el mismo sitio del DOM con y sin error (no se remonta ni pierde el foco).
    expect(icono.previousElementSibling).toBe(screen.getByLabelText('Nombre'));
  });

  it('el texto de error no va dentro de la etiqueta (no ensucia el nombre accesible)', () => {
    render(
      <Field label="Nombre" error="Falta." errorId="n-error">
        <TextInput id="n" />
      </Field>,
    );
    expect(document.getElementById('n-error')!.closest('label')).toBeNull();
  });
});

describe('DIS-173: validación de «Clave»', () => {
  const integracion = { integration_type: '', ldap_group_user_dn: '', ldap_group_admin_dn: '' } as never;
  const base = { name: '', description: 'x', area_id: 1, clave: '' } as never;

  it('alta con clave vacía y nombre sin origen: «Escribe el nombre o una clave.»', () => {
    expect(validate(base, integracion, { esAlta: true }).clave).toBe(MENSAJE_CLAVE_SIN_ORIGEN);
    expect(MENSAJE_CLAVE_SIN_ORIGEN).toBe('Escribe el nombre o una clave.');
    expect(validate({ ...(base as object), name: '¡¡' } as never, integracion, { esAlta: true }).clave).toBe(
      MENSAJE_CLAVE_SIN_ORIGEN,
    );
  });

  it('alta con nombre que permite proponer, o con clave escrita: sin error de clave', () => {
    expect(validate({ ...(base as object), name: 'Zabbix' } as never, integracion, { esAlta: true }).clave).toBeUndefined();
    expect(validate({ ...(base as object), clave: 'mi-clave' } as never, integracion, { esAlta: true }).clave).toBeUndefined();
  });

  it('edición: una clave vacía no bloquea (solo la propone el servidor en el alta)', () => {
    expect(validate(base, integracion, { esAlta: false }).clave).toBeUndefined();
  });

  it('formato inválido o largo > 50: texto del contrato 1.7', () => {
    for (const clave of ['Mayus', 'con espacio', '-guion', 'doble--guion', 'fin-', 'a'.repeat(51)]) {
      expect(validate({ ...(base as object), name: 'Zabbix', clave } as never, integracion, { esAlta: true }).clave).toBeTruthy();
    }
    expect(validate({ ...(base as object), name: 'Zabbix', clave: 'Mal' } as never, integracion, { esAlta: true }).clave).toBe(
      MENSAJE_CLAVE_INVALIDA,
    );
    expect(MENSAJE_CLAVE_INVALIDA).toBe(
      'Usa solo minúsculas, números y guiones (sin espacios, sin guion al inicio o al final ni dobles), hasta 50 caracteres.',
    );
  });
});

describe('DIS-173: modal de altura estable', () => {
  it('sin la opción sigue centrado en escritorio y con tope de alto', () => {
    render(<Modal title="A" onClose={() => {}}>x</Modal>);
    const velo = screen.getByRole('dialog').parentElement as HTMLElement;
    expect(velo.className).toContain('sm:items-center');
    expect(velo.className).not.toContain('nx-modal-capa-alta');
    expect(screen.getByRole('dialog').className).not.toContain('nx-modal-alto-estable');
  });

  it.each(['sm', 'md', 'lg'] as const)('altoEstable="%s": anclado arriba, sin tope y cuerpo con su altura', (tam) => {
    render(<Modal title="A" onClose={() => {}} altoEstable={tam}>x</Modal>);
    const dialogo = screen.getByRole('dialog');
    const velo = dialogo.parentElement as HTMLElement;
    expect(velo.className).toContain('nx-modal-capa-alta');
    expect(velo.className).not.toContain('sm:items-center');
    expect(dialogo.className).toContain('nx-modal-alto-estable');
    const cuerpo = screen.getByText('x');
    expect(cuerpo.className).toContain(`nx-modal-cuerpo-estable-${tam}`);
    expect(cuerpo.className).not.toContain('min-h-0');
  });

  it('el orden de lectura y el foco no cambian: cabecera, cuerpo y pie en el mismo orden', () => {
    render(<Modal title="A" onClose={() => {}} altoEstable="md" footer={<button>Pie</button>}><input aria-label="Campo" /></Modal>);
    const dialogo = screen.getByRole('dialog');
    expect(Array.from(dialogo.children).map((e) => e.tagName)).toEqual(['DIV', 'DIV', 'DIV']);
    expect(document.activeElement).toBe(screen.getByLabelText('Campo'));
  });

  it('los tokens de altura y margen existen en tokens.css', () => {
    const tokens = FUENTE('styles/tokens.css');
    for (const t of ['--modal-margen-superior', '--modal-cuerpo-alto-sm', '--modal-cuerpo-alto-md', '--modal-cuerpo-alto-lg']) {
      expect(tokens).toContain(`${t}:`);
    }
  });
});

describe('DIS-173: mensaje flotante (WCAG 1.4.13) y umbrales de altura', () => {
  it('se muestra con el puntero o el foco, se descarta con Esc sin mover el foco ni cerrar el diálogo', () => {
    let cerrado = false;
    render(
      <Modal title="A" onClose={() => { cerrado = true; }}>
        <Field label="Nombre" error="Falta el nombre." errorId="n-error">
          <TextInput id="n" aria-invalid={true} aria-describedby="n-error" />
        </Field>
      </Modal>,
    );
    const campo = screen.getByLabelText('Nombre');
    const envoltura = document.querySelector('.nx-campo-error') as HTMLElement;
    // El diálogo enfoca el primer campo: el mensaje se muestra por el foco; con el puntero también.
    expect(document.activeElement).toBe(campo);
    fireEvent.pointerEnter(envoltura);
    expect(envoltura.hasAttribute('data-mensaje-visible')).toBe(true);
    const antes = document.activeElement;
    const evento = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
    act(() => { document.dispatchEvent(evento); });
    expect(evento.defaultPrevented).toBe(true);
    expect(envoltura.hasAttribute('data-mensaje-visible')).toBe(false);
    expect(document.activeElement).toBe(antes);
    expect(cerrado).toBe(false);
    // Con el puntero aún dentro sigue descartado; al salir de todo, vuelve a poder mostrarse.
    fireEvent.pointerLeave(envoltura);
    fireEvent.blur(campo);
    fireEvent.pointerEnter(envoltura);
    expect(envoltura.hasAttribute('data-mensaje-visible')).toBe(true);
    // Sin mensaje visible, Esc llega al diálogo y lo cierra.
    fireEvent.pointerLeave(envoltura);
    expect(envoltura.hasAttribute('data-mensaje-visible')).toBe(false);
    const otro = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
    act(() => { document.dispatchEvent(otro); });
    expect(cerrado).toBe(true);
  });

  it('el CSS del mensaje es hoverable (pointer-events activos si es visible) y pegado al campo', () => {
    const css = FUENTE('styles/components.css');
    expect(css).toMatch(/\.nx-campo-error\[data-mensaje-visible\]::after\s*\{[^}]*pointer-events:\s*auto/);
    expect(css).toMatch(/\.nx-campo-error::after\s*\{[^}]*bottom:\s*100%/);
  });

  it('cada umbral de min-height cubre margen + cabecera + cuerpo + pie + margen (calculado de los tokens)', () => {
    const tokens = FUENTE('styles/tokens.css');
    const css = FUENTE('styles/components.css');
    const rem = (t: string) => parseFloat(new RegExp(`${t}:\\s*([0-9.]+)rem`).exec(tokens)![1]);
    const CABECERA = 4.5; // h-18 de la cabecera del Modal
    const PIE = 5.125; // 82 px medidos: borde + py-4 + botón de 48 px
    const margen = rem('--modal-margen-superior');
    for (const tam of ['sm', 'md', 'lg']) {
      const umbral = parseFloat(
        new RegExp(`@media \\(min-height: ([0-9.]+)rem\\)\\s*\\{\\s*\\.nx-modal-cuerpo-estable-${tam}`).exec(css)![1],
      );
      const necesario = margen + CABECERA + rem(`--modal-cuerpo-alto-${tam}`) + PIE + margen;
      expect(umbral).toBeGreaterThanOrEqual(necesario);
      expect(umbral - necesario).toBeLessThan(1);
    }
  });
});
