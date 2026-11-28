/**
 * DIS-159: los puntos de color del filtro «Estado» de Áreas (`SelectorToolbar`, `adorno`) tienen
 * 3:1 (WCAG 1.4.11) contra el fondo del botón (`fondo`, `superficie` al destacar), de la opción
 * (`panel-fill`) y de la opción elegida (`primary/15` sobre `panel-fill`), en los dos temas.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { cargarContextos, resolver } from '../../utils/tokens-css';
import { MIN_NO_TEXTO, componer, parseColor, razonContraste } from '../../utils/wcag';

const FUENTE = readFileSync(resolve(import.meta.dirname, '../../../src/components/platform-admin.tsx'), 'utf8');
const CONTEXTOS = cargarContextos();
const TEMAS = ['claro', 'html.dark', 'so-oscuro'] as const;
const PUNTOS = { activas: '--color-success-text', inactivas: '--color-warning-text' };

const color = (v: Record<string, string>, token: string) => parseColor(resolver(v, token));

describe('Filtro Estado de Áreas: contraste de los puntos (DIS-159)', () => {
  it('los puntos usan los tonos de texto (`*-text`), no los rellenos', () => {
    expect(FUENTE).toMatch(/texto: 'Activas', adorno: <span className="[^"]*\bbg-success-text\b/);
    expect(FUENTE).toMatch(/texto: 'Inactivas', adorno: <span className="[^"]*\bbg-warning-text\b/);
  });

  for (const tema of TEMAS) {
    it.each(Object.entries(PUNTOS))(`${tema}: punto %s con 3:1 en botón, opción y opción elegida`, (_, token) => {
      const v = CONTEXTOS[tema];
      const punto = color(v, token);
      const panel = color(v, '--color-panel-fill');
      const primario = color(v, '--color-primary');
      const fondos = {
        boton: color(v, '--color-fondo'),
        destacado: color(v, '--color-superficie'),
        opcion: panel,
        elegida: componer({ ...primario, a: 0.15 }, panel),
      };
      for (const [nombre, fondo] of Object.entries(fondos)) {
        expect(razonContraste(punto, fondo), `${tema} ${token} sobre ${nombre}`).toBeGreaterThanOrEqual(MIN_NO_TEXTO);
      }
    });
  }
});
