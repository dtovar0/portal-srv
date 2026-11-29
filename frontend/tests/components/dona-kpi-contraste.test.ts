/**
 * DIS-153: contraste de las series de `DonaKpi` (y de las donas que la usan) y tooltip con tokens.
 * Series: 3:1 contra el fondo real de la tarjeta (`bg-panel-fill`, WCAG 1.4.11). Texto del tooltip:
 * 4.5:1 contra su fondo (`--color-panel-fill`).
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { cargarContextos, resolver } from '../utils/tokens-css';
import { MIN_NO_TEXTO, MIN_TEXTO, componer, parseColor, razonContraste } from '../utils/wcag';

const SRC = resolve(import.meta.dirname, '../../src');
const leer = (ruta: string) => readFileSync(resolve(SRC, ruta), 'utf8');

const ARCHIVOS_DONA = [
  'components/dashboard/dona-kpi.tsx',
  'components/access/dona-areas.tsx',
  'components/access/dona-conectores.tsx',
  'components/access/dona-estados.tsx',
  'components/access/dona-usuarios.tsx',
];

/** Tokens `--color-indicador-*` de serie que usa cada dona (PAR_DOS_SERIES incluido). */
const SERIES = [...new Set(
  ARCHIVOS_DONA.flatMap((a) => leer(a).match(/--color-indicador-[a-z]+(?:-[a-z]+)*(?=')/g) ?? []),
)].filter((t) => !t.endsWith('-fin') && !t.endsWith('-icono'));

const CONTEXTOS = cargarContextos();
const TEMAS = ['claro', 'html.dark', 'so-oscuro'] as const;

const color = (v: Record<string, string>, token: string) => parseColor(resolver(v, token));
/** Los tokens de superficie son opacos; se compone igual por si alguno trae alpha. */
const fondo = (v: Record<string, string>) => componer(color(v, '--color-panel-fill'), { r: 255, g: 255, b: 255, a: 1 });

describe('DonaKpi: contraste (DIS-153)', () => {
  it('detecta las series de las cuatro donas y PAR_DOS_SERIES', () => {
    expect(SERIES.length).toBeGreaterThanOrEqual(8);
    expect(SERIES).toContain('--color-indicador-plataformas');
    expect(SERIES).toContain('--color-indicador-solicitudes');
  });

  for (const tema of TEMAS) {
    describe(`tema ${tema}`, () => {
      const v = CONTEXTOS[tema];
      for (const token of SERIES) {
        it(`${token} >= 3:1 contra la tarjeta`, () => {
          const razon = razonContraste(componer(color(v, token), fondo(v)), fondo(v));
          expect(razon, `${token} en ${tema}: ${razon.toFixed(2)}`).toBeGreaterThanOrEqual(MIN_NO_TEXTO);
        });
      }
      it('texto del tooltip >= 4.5:1 contra su fondo', () => {
        const razon = razonContraste(color(v, '--color-body-text'), fondo(v));
        expect(razon, `texto/tooltip en ${tema}: ${razon.toFixed(2)}`).toBeGreaterThanOrEqual(MIN_TEXTO);
      });
    });
  }
});

describe('DonaKpi: tooltip con tokens (DIS-153)', () => {
  const fuente = leer('components/dashboard/dona-kpi.tsx');
  const bloque = fuente.slice(fuente.indexOf('<Tooltip'), fuente.indexOf('</PieChart>'));

  it('sin colores literales ni medidas en px', () => {
    expect(bloque).not.toMatch(/#[0-9a-f]{3,8}\b/i);
    expect(bloque).not.toMatch(/\brgba?\(/i);
    // El grosor `1px solid` del borde es la única medida permitida (no hay token de grosor).
    expect(bloque.replace('1px solid', '')).not.toMatch(/\d+(\.\d+)?px/);
  });

  it('usa los tokens de color de la tarjeta (fondo, borde y texto)', () => {
    expect(bloque).toContain('colores.fondo');
    expect(bloque).toContain('colores.rejilla');
    expect(bloque).toContain('colores.texto');
    expect(fuente).toMatch(/fondo: '--color-panel-fill'/);
    expect(fuente).toMatch(/texto: '--color-body-text'/);
    expect(bloque).toContain('var(--radius-md)');
    expect(bloque).toContain('var(--text-xs)');
  });
});
