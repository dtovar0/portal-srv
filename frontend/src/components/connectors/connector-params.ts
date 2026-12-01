/**
 * Parámetros por tipo de conector (DIS-042; contrato `conectores-y-ejecuciones.md`
 * 1.4: `api` FNC-051, `ssh` FNC-052, `bd` FNC-053).
 *
 * - Cada campo tiene una clave con puntos (`otorgar.metodo`) que se arma como
 *   objeto anidado al enviar. El servidor valida el esquema cerrado; aquí solo
 *   se anticipa lo evidente y se marca el campo si responde `params.<ruta>`.
 * - Sin secretos: el usuario y el secreto salen de la credencial del gestor
 *   (ADR-005). `huellas` son huellas públicas de la llave del host.
 * - Sin SQL libre ni marcas de usuario: las marcas son datos del servidor.
 */

import type { Connector, ConnectorType } from '@/lib/access/types';

export type TipoCampo = 'texto' | 'area' | 'select' | 'lista' | 'enteros' | 'entero' | 'json';

export interface CampoParametro {
  /** Ruta con puntos dentro de `params` (`base_path`, `otorgar.ruta`). */
  clave: string;
  etiqueta: string;
  pista: string;
  tipo?: TipoCampo;
  grupo?: GrupoId;
  /** Paso (desde 0) de una operación `api` con pasos encadenados (DIS-167). */
  paso?: number;
  obligatorio?: boolean;
  opciones?: { valor: string; texto: string }[];
  /** Separador al mostrar una lista (`lista` y `enteros`). */
  unir?: string;
  /** Solo se muestra (y se envía) si devuelve `true`. */
  visible?: (valores: Record<string, string>) => boolean;
  /** Mensaje de error de formato; `null` si es válido. Recibe el valor recortado. */
  validar?: (valor: string, valores: Record<string, string>) => string | null;
}

export type GrupoId = 'general' | 'auth' | 'niveles' | 'otorgar' | 'revocar' | 'consultar';

export const GRUPOS: Record<GrupoId, { titulo: string; opcional?: boolean }> = {
  general: { titulo: 'General' },
  auth: { titulo: 'Autenticación' },
  niveles: { titulo: 'Valores por nivel' },
  otorgar: { titulo: 'Otorgar acceso' },
  revocar: { titulo: 'Revocar acceso' },
  consultar: { titulo: 'Consultar acceso (opcional)', opcional: true },
};

export const OBLIGATORIO_PARAM = 'Es obligatorio.';
export const MARCAS = ['correo', 'nivel', 'plataforma'] as const;

/** Marcas del tipo `api` (contrato 1.8): datos del servidor, nunca texto del usuario. */
const MARCAS_API_TEXTO = '{correo}, {usuario}, {nivel}, {plataforma}, {nivel.campo}, {capturado.nombre}';
const MARCA_API = /\{(correo|usuario|nivel|plataforma|nivel\.[a-z][a-z0-9_]{0,29}|capturado\.[a-z][a-z0-9_]{0,29})\}/g;
const AYUDA_MARCAS = `Marcas: ${MARCAS_API_TEXTO}. {usuario} es el uid del directorio; {capturado.nombre} solo en pasos posteriores al que lo captura.`;

export const MAX_PASOS = 3;
type Operacion = 'otorgar' | 'revocar' | 'consultar';
const OPERACIONES: Operacion[] = ['otorgar', 'revocar', 'consultar'];
const esObjeto = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);

/** Pasos que tiene una operación `api` en el formulario (1 a `MAX_PASOS`). */
export function pasosDe(valores: Record<string, string>, op: string): number {
  const n = Number(valores[`${op}.pasos`]);
  return Number.isInteger(n) ? Math.min(Math.max(n, 1), MAX_PASOS) : 1;
}
/** Prefijo de clave del paso `n` (desde 0): el primero conserva `otorgar.ruta`; luego `otorgar.paso2.ruta`. */
const prefijoPaso = (op: string, n: number) => (n === 0 ? op : `${op}.paso${n + 1}`);

const SEPARADOR = /[\s,]+/;
const partes = (valor: string) => valor.split(SEPARADOR).filter(Boolean);

// --- Validadores de formato (espejo parcial del backend; el servidor decide) ---

function rutaValida(permiteMarcas: boolean) {
  return (valor: string): string | null => {
    let resto = valor;
    if (permiteMarcas) resto = resto.replace(MARCA_API, 'x');
    const ok = /^\/[A-Za-z0-9._~/:-]*$/.test(resto) && !resto.includes('..');
    return ok ? null : 'Empieza con "/", usa letras, dígitos y . _ ~ / : - y no incluyas "..".';
  };
}

function enterosEn(min: number, max: number, maxItems = 20) {
  return (valor: string): string | null => {
    const lista = partes(valor);
    const ok = lista.length <= maxItems
      && lista.every((n) => /^\d{1,3}$/.test(n) && Number(n) >= min && Number(n) <= max);
    return ok ? null : `Usa números enteros entre ${min} y ${max}, separados por comas.`;
  };
}

function objetoJson(valor: string, tipoValores?: 'texto'): string | null {
  let dato: unknown;
  try {
    dato = JSON.parse(valor);
  } catch {
    return 'Escribe un objeto JSON válido.';
  }
  if (typeof dato !== 'object' || dato === null || Array.isArray(dato)) return 'Escribe un objeto JSON válido.';
  if (tipoValores === 'texto') {
    const entradas = Object.entries(dato as Record<string, unknown>);
    if (entradas.length > 5 || entradas.some(([, v]) => typeof v !== 'string')) {
      return 'Hasta 5 campos, todos de texto.';
    }
  }
  return null;
}

const METODOS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map((m) => ({ valor: m, texto: m }));
const CON_CUERPO = (valores: Record<string, string>, prefijo: string) =>
  ['POST', 'PUT', 'PATCH'].includes(valores[`${prefijo}.metodo`] ?? '');

const RUTA_SIMPLE = /^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+){0,5}$/;
const NOMBRE_CLAVE = /^[a-z][a-z0-9_]{0,29}$/;
const rutaSimple = (valor: string): string | null =>
  (valor.length <= 100 && RUTA_SIMPLE.test(valor) ? null
    : 'Ruta simple en la respuesta: hasta 6 segmentos de letras, dígitos, "_" o "-" separados por ".", por ejemplo result.0.userid.');

function jsonOpcion(valor: string): unknown {
  try { return JSON.parse(valor); } catch { return undefined; }
}

/** Nombres que capturan los pasos anteriores al paso `n` de la operación. */
function capturadosAntes(valores: Record<string, string>, op: string, n: number): Set<string> {
  const nombres = new Set<string>();
  for (let i = 0; i < n; i++) {
    const dato = jsonOpcion(valores[`${prefijoPaso(op, i)}.capturar`] ?? '');
    if (esObjeto(dato)) Object.keys(dato).forEach((k) => nombres.add(k));
  }
  return nombres;
}

/** `{capturado.x}` solo si un paso anterior captura `x`. */
function capturasValidas(texto: string, valores: Record<string, string>, op: string, n: number): string | null {
  const previos = capturadosAntes(valores, op, n);
  for (const [, nombre] of texto.matchAll(/\{capturado\.([A-Za-z0-9_]+)\}/g)) {
    if (!previos.has(nombre)) return `{capturado.${nombre}} solo puede usarse si un paso anterior lo captura.`;
  }
  return null;
}

const porNivelValido = (valor: string): string | null => {
  const dato = jsonOpcion(valor);
  if (!esObjeto(dato)) return 'Escribe un objeto JSON válido.';
  const niveles = Object.entries(dato);
  const formato = 'Usa {"usuario": {"campo": "valor"}, "admin": {…}}: hasta 10 campos [a-z][a-z0-9_], los mismos en cada nivel, con valores de texto de 1 a 200 caracteres sin llaves.';
  if (niveles.some(([nivel, campos]) => !['usuario', 'admin'].includes(nivel) || !esObjeto(campos))) return formato;
  const nombres = niveles.map(([, campos]) => Object.keys(campos as object).sort().join('|'));
  const ok = niveles.every(([, campos]) => {
    const entradas = Object.entries(campos as Record<string, unknown>);
    return entradas.length >= 1 && entradas.length <= 10 && entradas.every(([k, v]) => NOMBRE_CLAVE.test(k)
      && typeof v === 'string' && v.length >= 1 && v.length <= 200 && !/[{}\u0000-\u001f\u007f]/.test(v)
      && v !== '.' && v !== '..');
  });
  return ok && nombres.every((n) => n === nombres[0]) ? null : formato;
};

const capturarValido = (valor: string, valores: Record<string, string>, op: string, n: number): string | null => {
  const dato = jsonOpcion(valor);
  const formato = 'Objeto {"nombre": "ruta"} de hasta 3 capturas: nombre [a-z][a-z0-9_] y ruta simple, por ejemplo {"userid": "result.0.userid"}.';
  if (!esObjeto(dato)) return 'Escribe un objeto JSON válido.';
  const entradas = Object.entries(dato);
  if (entradas.length > MAX_PASOS || entradas.some(([k, v]) => !NOMBRE_CLAVE.test(k) || typeof v !== 'string' || rutaSimple(v))) {
    return formato;
  }
  const previos = capturadosAntes(valores, op, n);
  return entradas.some(([k]) => previos.has(k)) ? 'Ese nombre ya lo captura otro paso.' : null;
};

const sinCambiosRespuesta = (valor: string, valores: Record<string, string>, prefijo: string): string | null => {
  const dato = jsonOpcion(valor);
  if (!Array.isArray(dato) || dato.length < 1 || dato.length > 10
    || dato.some((v) => !((typeof v === 'string' && v.length >= 1 && v.length <= 100) || Number.isInteger(v)))) {
    return 'Lista JSON de hasta 10 textos (de hasta 100 caracteres) o enteros, por ejemplo ["already exists"].';
  }
  return (valores[`${prefijo}.evaluar.error`] ?? '').trim() ? null : 'Requiere la ruta del error.';
};

/** Campos de un paso (desde 0) de una operación `api`; el paso 1 conserva las claves de siempre. */
function pasoApi(op: Operacion, n: number): CampoParametro[] {
  const prefijo = prefijoPaso(op, n);
  const obligatorio = true; // en `consultar` solo se exige si el grupo se completa
  const hay = (v: Record<string, string>) => pasosDe(v, op) > n;
  const ultimo = (v: Record<string, string>) => pasosDe(v, op) === n + 1;
  const base = { grupo: op, paso: n } as const;
  const conMarcas = (validarJson?: (v: string) => string | null) => (v: string, valores: Record<string, string>) =>
    validarJson?.(v) ?? capturasValidas(v, valores, op, n);
  return [
    { ...base, clave: `${prefijo}.metodo`, etiqueta: 'Método HTTP', tipo: 'select', obligatorio, opciones: METODOS,
      visible: hay, pista: 'Método de la llamada.' },
    { ...base, clave: `${prefijo}.ruta`, etiqueta: 'Ruta', obligatorio, visible: hay,
      validar: (v, valores) => rutaValida(true)(v) ?? capturasValidas(v, valores, op, n),
      pista: `Empieza con "/", por ejemplo /usuarios/{correo}. ${AYUDA_MARCAS}` },
    { ...base, clave: `${prefijo}.consulta`, etiqueta: 'Parámetros de consulta (JSON)', tipo: 'json', visible: hay,
      validar: conMarcas((v) => objetoJson(v, 'texto')),
      pista: `Opcional. Objeto con hasta 5 campos de texto; admite marcas, por ejemplo {"email": "{correo}"}.` },
    { ...base, clave: `${prefijo}.cuerpo`, etiqueta: 'Cuerpo (JSON)', tipo: 'json',
      visible: (v) => hay(v) && CON_CUERPO(v, prefijo), validar: conMarcas((v) => objetoJson(v)),
      pista: 'Opcional, solo con POST, PUT o PATCH. Objeto JSON de hasta 4 niveles; las marcas solo en valores de texto.' },
    { ...base, clave: `${prefijo}.sin_cambios`, etiqueta: 'Estados «ya estaba así»', tipo: 'enteros', unir: ', ',
      visible: hay, validar: enterosEn(400, 499),
      pista: 'Opcional. Estados HTTP 400 a 499 separados por comas, por ejemplo 404, 410.' },
    { ...base, clave: `${prefijo}.evaluar.error`, etiqueta: 'Evaluar: ruta del error', visible: hay, validar: rutaSimple,
      pista: 'Opcional. Ruta del error en la respuesta JSON (error, result.0.id); si existe en una respuesta 2xx, la operación falla. Útil en APIs que responden 200 con error.' },
    { ...base, clave: `${prefijo}.evaluar.error_sin_cambios`, etiqueta: 'Evaluar: errores «ya estaba así» (JSON)', tipo: 'json',
      visible: (v) => op !== 'consultar' && hay(v),
      validar: (v, valores) => sinCambiosRespuesta(v, valores, prefijo),
      pista: 'Opcional, con la ruta del error. Lista de textos o enteros que, dentro del error, cuentan como «sin cambios», por ejemplo ["already exists"]. Usa textos específicos.' },
    ...(op === 'consultar' ? [{
      ...base, clave: `${prefijo}.evaluar.ausente_si_vacio`, etiqueta: 'Evaluar: lista vacía = sin acceso',
      visible: ultimo, validar: rutaSimple,
      pista: 'Opcional, solo en el último paso. Ruta de una lista en la respuesta: vacía significa que no tiene acceso.',
    } satisfies CampoParametro] : []),
    { ...base, clave: `${prefijo}.capturar`, etiqueta: 'Capturar valores (JSON)', tipo: 'json', visible: hay,
      validar: (v, valores) => capturarValido(v, valores, op, n),
      pista: 'Opcional. Guarda valores de la respuesta para pasos posteriores: {"nombre": "ruta"}, hasta 3. Se usan como {capturado.nombre}.' },
    { ...base, clave: `${prefijo}.si_falta_captura`, etiqueta: 'Si falta lo capturado', tipo: 'select',
      opciones: [{ valor: 'error', texto: 'Error' }, { valor: 'sin_cambios', texto: 'Sin cambios' }],
      visible: (v) => hay(v) && (v[`${prefijo}.capturar`] ?? '').trim() !== '',
      pista: 'Por defecto, error. «Sin cambios» termina la operación sin error; en revocar da la baja por hecha, así que prueba antes la ruta con consultar.' },
  ];
}

function operacionApi(op: Operacion): CampoParametro[] {
  return Array.from({ length: MAX_PASOS }, (_, n) => pasoApi(op, n)).flat();
}

function operacionSsh(op: 'otorgar' | 'revocar' | 'consultar'): CampoParametro[] {
  const obligatorio = true; // en `consultar` solo se exige si el grupo se completa
  const comando: CampoParametro = {
    clave: `${op}.comando`, etiqueta: 'Comando', grupo: op, obligatorio, tipo: 'lista', unir: ' ',
    validar: (v) => {
      const piezas = partes(v);
      const ok = piezas.length >= 1 && piezas.length <= 8
        && piezas.every((p) => p.length <= 100 && /^[A-Za-z0-9._/=:+-]+$/.test(p))
        && piezas[0].startsWith('/') && !piezas.some((p) => p.includes('..'));
      return ok ? null : 'Hasta 8 palabras de letras, dígitos y . _ / = : + -; la primera, una ruta absoluta sin "..".';
    },
    pista: 'Comando fijo, separado por espacios; el primero es una ruta absoluta, por ejemplo /usr/local/bin/acceso otorgar. Los datos de la solicitud viajan por la entrada estándar, no en el comando.',
  };
  const codigos = (clave: string, etiqueta: string, pista: string): CampoParametro => ({
    clave: `${op}.${clave}`, etiqueta, pista, grupo: op, tipo: 'enteros', unir: ', ', validar: enterosEn(1, 255),
  });
  const campos = [comando];
  if (op !== 'consultar') {
    campos.push(codigos('sin_cambios', 'Códigos «ya estaba así»', 'Opcional. Códigos de salida 1 a 255 separados por comas.'));
  } else {
    campos.push(codigos('ausente', 'Códigos «sin acceso»', 'Opcional. Códigos de salida 1 a 255 que significan que no tiene acceso.'));
  }
  campos.push(codigos('transitorios', 'Códigos transitorios',
    'Opcional. Códigos 1 a 255 que se reintentan (por defecto 75). No puede repetirse en otra lista.'));
  return campos;
}

function operacionBd(op: 'otorgar' | 'revocar' | 'consultar'): CampoParametro[] {
  const obligatorio = true; // en `consultar` solo se exige si el grupo se completa
  const verbos = op === 'otorgar' ? ['INSERT', 'UPDATE'] : op === 'revocar' ? ['DELETE', 'UPDATE'] : ['SELECT'];
  const campos: CampoParametro[] = [
    {
      clave: `${op}.sentencia`, etiqueta: 'Sentencia', tipo: 'area', grupo: op, obligatorio,
      validar: (v, valores) => {
        if (v.length > 500 || /[\r\n]/.test(v)) return 'Una sola línea de hasta 500 caracteres.';
        if (/[;'"`\\]|--|#|\/\*|\*\//.test(v)) return 'Sin ";", comillas, comentarios ni barras invertidas.';
        if (!verbos.includes((v.split(/\s+/)[0] ?? '').toUpperCase())) return `Debe empezar con ${verbos.join(' o ')}.`;
        if (/^(UPDATE|DELETE)/i.test(v) && !/\bWHERE\b/i.test(v)) return 'UPDATE y DELETE llevan WHERE.';
        const marcadores = (v.match(/%s/g) ?? []).length;
        if (marcadores !== partes(valores[`${op}.parametros`] ?? '').length) {
          return 'Cada %s necesita una marca en «Parámetros», en el mismo orden.';
        }
        return null;
      },
      pista: `Plantilla fija de una línea; ${verbos.join(' o ')}. Los valores van como %s y se llenan con «Parámetros». Sin ";", comentarios ni comillas.`,
    },
    {
      clave: `${op}.parametros`, etiqueta: 'Parámetros de la sentencia', grupo: op, tipo: 'lista', unir: ', ',
      validar: (v) => {
        const lista = partes(v);
        return lista.length <= 10 && lista.every((m) => (MARCAS as readonly string[]).includes(m))
          ? null : `Hasta 10 marcas entre ${MARCAS.join(', ')}.`;
      },
      pista: `Una marca por cada %s, separadas por comas: ${MARCAS.join(', ')}.`,
    },
  ];
  if (op !== 'consultar') {
    campos.push({
      clave: `${op}.max_filas`, etiqueta: 'Máximo de filas afectadas', grupo: op, tipo: 'entero',
      validar: (v) => (/^\d+$/.test(v) && Number(v) >= 1 && Number(v) <= 10 ? null : 'Usa un entero entre 1 y 10.'),
      pista: 'Opcional, de 1 a 10 (por defecto 1). Si se afectan más filas, el cambio se deshace.',
    });
  }
  return campos;
}

/** Parámetros con editor por tipo (sin secretos). */
export const PARAMETROS_POR_TIPO: Record<ConnectorType, CampoParametro[]> = {
  api: [
    { clave: 'base_path', etiqueta: 'Ruta base', grupo: 'general', validar: (v) => (v.includes('{') ? 'No admite marcas.' : rutaValida(false)(v)),
      pista: 'Opcional. Ruta de la API, por ejemplo /usuarios.' },
    { clave: 'auth.esquema', etiqueta: 'Esquema de autenticación', tipo: 'select', grupo: 'auth', obligatorio: true,
      opciones: [
        { valor: 'bearer', texto: 'Bearer (Authorization: Bearer)' },
        { valor: 'basic', texto: 'Basic (Authorization: Basic)' },
        { valor: 'cabecera', texto: 'Cabecera propia' },
      ],
      pista: 'Cómo se envía la credencial del gestor. Basic requiere que la credencial traiga usuario.' },
    { clave: 'auth.nombre', etiqueta: 'Nombre de la cabecera', grupo: 'auth', obligatorio: true,
      visible: (v) => v['auth.esquema'] === 'cabecera',
      validar: (v) => (/^[A-Za-z0-9-]{1,100}$/.test(v) ? null : 'Usa letras, dígitos y guion.'),
      pista: 'Cabecera donde viaja el secreto, por ejemplo X-Api-Key. No puede ser Host, Authorization ni Content-Type.' },
    { clave: 'por_nivel', etiqueta: 'Valores por nivel (JSON)', tipo: 'json', grupo: 'niveles', validar: porNivelValido,
      pista: 'Opcional. Valores distintos por nivel de acceso, por ejemplo {"usuario": {"rol": "3"}, "admin": {"rol": "7"}}; se usan como {nivel.rol}. Niveles usuario y admin, hasta 10 campos, los mismos en ambos.' },
    ...operacionApi('otorgar'), ...operacionApi('revocar'), ...operacionApi('consultar'),
  ],
  ssh: [
    { clave: 'huellas', etiqueta: 'Huellas de la llave del host', tipo: 'lista', unir: '\n', grupo: 'general',
      validar: (v) => {
        const lista = partes(v);
        return lista.length >= 1 && lista.length <= 5 && lista.every((h) => /^SHA256:[A-Za-z0-9+/]{43}$/.test(h))
          ? null : 'De 1 a 5 huellas con el formato SHA256:<base64> (43 caracteres).';
      },
      pista: 'Una por línea, formato SHA256:<base64> (ssh-keygen -lf). Varias sirven para rotar la llave. Obligatoria salvo que el despliegue tenga un archivo de hosts conocidos.' },
    { clave: 'auth.metodo', etiqueta: 'Método de autenticación', tipo: 'select', grupo: 'auth',
      opciones: [{ valor: 'llave', texto: 'Llave privada (recomendado)' }, { valor: 'contrasena', texto: 'Contraseña' }],
      pista: 'Opcional (por defecto llave). Usuario y secreto salen de la credencial del gestor; la contraseña solo si la plataforma no admite llave.' },
    ...operacionSsh('otorgar'), ...operacionSsh('revocar'), ...operacionSsh('consultar'),
  ],
  bd: [
    { clave: 'motor', etiqueta: 'Motor', tipo: 'select', grupo: 'general', obligatorio: true,
      opciones: [{ valor: 'mysql', texto: 'MySQL o MariaDB' }, { valor: 'postgresql', texto: 'PostgreSQL' }],
      pista: 'Motor de la base de datos del host indicado arriba.' },
    { clave: 'base_datos', etiqueta: 'Base de datos', grupo: 'general', obligatorio: true,
      validar: (v) => (/^[A-Za-z0-9_-]{1,64}$/.test(v) ? null : 'Usa letras, dígitos, "_" y "-", hasta 64.'),
      pista: 'Nombre de la base, hasta 64 caracteres. Usuario y contraseña salen de la credencial del gestor.' },
    ...operacionBd('otorgar'), ...operacionBd('revocar'), ...operacionBd('consultar'),
  ],
};

export function parametrosDe(tipo: string): CampoParametro[] {
  return tipo in PARAMETROS_POR_TIPO ? PARAMETROS_POR_TIPO[tipo as ConnectorType] : [];
}

// --- Conversión entre el objeto `params` y los valores de texto del formulario ---

function leer(objeto: Record<string, unknown>, clave: string): unknown {
  let actual: unknown = objeto;
  for (const parte of clave.split('.')) {
    if (typeof actual !== 'object' || actual === null) return undefined;
    actual = (actual as Record<string, unknown>)[parte];
  }
  return actual;
}

function escribir(objeto: Record<string, unknown>, clave: string, valor: unknown) {
  const partesClave = clave.split('.');
  let actual = objeto;
  for (const parte of partesClave.slice(0, -1)) {
    const siguiente = actual[parte];
    actual[parte] = typeof siguiente === 'object' && siguiente !== null ? siguiente : {};
    actual = actual[parte] as Record<string, unknown>;
  }
  actual[partesClave[partesClave.length - 1]] = valor;
}

function aTexto(campo: CampoParametro, valor: unknown): string {
  if (valor === undefined || valor === null) return '';
  switch (campo.tipo) {
    case 'lista': case 'enteros':
      return Array.isArray(valor) ? valor.map(String).join(campo.unir ?? ', ') : '';
    case 'json':
      return typeof valor === 'object' ? JSON.stringify(valor, null, 2) : '';
    default:
      return typeof valor === 'string' || typeof valor === 'number' ? String(valor) : '';
  }
}

function desdeTexto(campo: CampoParametro, texto: string): unknown {
  switch (campo.tipo) {
    case 'lista': return partes(texto);
    case 'enteros': return partes(texto).map(Number);
    case 'entero': return Number(texto);
    case 'json': return JSON.parse(texto);
    default: return texto;
  }
}

/**
 * Operaciones `api` en lista (pasos) → un objeto con el paso 1 y `paso2`, `paso3`,
 * para leer cada campo por su clave (DIS-167). No pierde nada: son los mismos datos.
 */
function aplanarPasos(params: Record<string, unknown>): Record<string, unknown> {
  const copia = { ...params };
  for (const op of OPERACIONES) {
    const pasos = params[op];
    if (!Array.isArray(pasos)) continue;
    const [primero, ...resto] = pasos;
    const plano: Record<string, unknown> = esObjeto(primero) ? { ...primero } : {};
    resto.slice(0, MAX_PASOS - 1).forEach((paso, i) => { plano[`paso${i + 2}`] = paso; });
    copia[op] = plano;
  }
  return copia;
}

/** Inversa de `aplanarPasos`: con más de un paso la operación vuelve a ser una lista. */
function armarPasos(params: Record<string, unknown>, valores: Record<string, string>) {
  for (const op of OPERACIONES) {
    const plano = params[op];
    if (!esObjeto(plano)) continue;
    const { paso2, paso3, ...primero } = plano;
    const pasos = pasosDe(valores, op);
    params[op] = pasos === 1 ? primero : [primero, paso2 ?? {}, paso3 ?? {}].slice(0, pasos);
  }
}

/** Valores de texto de los parámetros guardados de un conector del tipo dado. */
export function valoresDesde(connector: Pick<Connector, 'type' | 'params'> | null): Record<string, string> {
  const valores: Record<string, string> = {};
  if (!connector) return valores;
  const params = connector.type === 'api' ? aplanarPasos(connector.params) : connector.params;
  for (const campo of parametrosDe(connector.type)) {
    valores[campo.clave] = aTexto(campo, leer(params, campo.clave));
  }
  if (connector.type === 'api') {
    for (const op of OPERACIONES) {
      const lista = connector.params[op];
      if (Array.isArray(lista) && lista.length > 1) valores[`${op}.pasos`] = String(Math.min(lista.length, MAX_PASOS));
    }
  }
  return valores;
}

const raiz = (clave: string) => clave.split('.')[0];

/** Claves de primer nivel sin editor: se conservan al guardar (mismo tipo). */
export function parametrosSinEditor(connector: Pick<Connector, 'type' | 'params'> | null, tipo: string): Record<string, unknown> {
  if (!connector || connector.type !== tipo) return {};
  const conEditor = new Set(parametrosDe(tipo).map((c) => raiz(c.clave)));
  return Object.fromEntries(Object.entries(connector.params).filter(([clave]) => !conEditor.has(clave)));
}

/** Campos visibles según los valores (p. ej. la cabecera solo con ese esquema). */
export function camposVisibles(tipo: string, valores: Record<string, string>): CampoParametro[] {
  return parametrosDe(tipo).filter((c) => !c.visible || c.visible(valores));
}

/** Objeto `params` del contrato: los campos vacíos y los ocultos no se envían. */
export function construirParams(tipo: string, valores: Record<string, string>): Record<string, unknown> {
  const params: Record<string, unknown> = {};
  for (const campo of camposVisibles(tipo, valores)) {
    const texto = (valores[campo.clave] ?? '').trim();
    if (!texto) continue;
    try {
      escribir(params, campo.clave, desdeTexto(campo, texto));
    } catch {
      /* JSON inválido: `validarParametros` ya lo marcó y no se envía. */
    }
  }
  if (tipo === 'api') armarPasos(params, valores);
  return params;
}

/** Errores por clave; los grupos opcionales solo exigen lo obligatorio si tienen algo escrito. */
export function validarParametros(tipo: string, valores: Record<string, string>): Record<string, string> {
  const errores: Record<string, string> = {};
  const visibles = camposVisibles(tipo, valores);
  const grupoUsado = (grupo?: GrupoId) => visibles.some(
    (c) => c.grupo === grupo && (valores[c.clave] ?? '').trim() !== '',
  );
  for (const campo of visibles) {
    const texto = (valores[campo.clave] ?? '').trim();
    const exige = campo.obligatorio && (!campo.grupo || !GRUPOS[campo.grupo].opcional || grupoUsado(campo.grupo));
    if (!texto) {
      if (exige) errores[campo.clave] = OBLIGATORIO_PARAM;
      continue;
    }
    const invalido = campo.validar?.(texto, valores);
    if (invalido) errores[campo.clave] = invalido;
  }
  return errores;
}

/**
 * Campo que corresponde a una ruta del servidor (`otorgar.cuerpo.email`,
 * `huellas.0`): el de clave más larga que sea su prefijo. `null` si no hay.
 */
export function claveDeError(tipo: string, rutaServidor: string): string | null {
  // El servidor numera los pasos desde 1 (`revocar.2.ruta`); aquí el primero es `revocar.ruta`.
  const paso = tipo === 'api' ? /^(otorgar|revocar|consultar)\.(\d)\.(.+)$/.exec(rutaServidor) : null;
  const ruta = paso ? (paso[2] === '1' ? `${paso[1]}.${paso[3]}` : `${paso[1]}.paso${paso[2]}.${paso[3]}`) : rutaServidor;
  const claves = parametrosDe(tipo).map((c) => c.clave)
    .filter((clave) => ruta === clave || ruta.startsWith(`${clave}.`))
    .sort((a, b) => b.length - a.length);
  return claves[0] ?? null;
}

/** Texto de lectores de pantalla al cambiar de tipo: cuántos campos y grupos hay. */
export function resumenParametros(tipoTexto: string, tipo: string, valores: Record<string, string>): string {
  const visibles = camposVisibles(tipo, valores);
  const grupos = new Set(visibles.map((c) => c.grupo ?? 'general')).size;
  if (visibles.length === 0) return `Parámetros de ${tipoTexto}: sin campos editables. Se descartaron los del tipo anterior.`;
  return `Parámetros de ${tipoTexto}: ${visibles.length} campos en ${grupos} grupos. Se descartaron los del tipo anterior.`;
}

/** Aviso de los campos que aparecen o se ocultan al cambiar un valor (`visible`). */
export function avisoVisibilidad(tipo: string, antes: Record<string, string>, despues: Record<string, string>): string {
  const a = new Set(camposVisibles(tipo, antes).map((c) => c.clave));
  const d = camposVisibles(tipo, despues);
  const nuevos = d.filter((c) => !a.has(c.clave)).map((c) => c.etiqueta);
  const dSet = new Set(d.map((c) => c.clave));
  const fuera = camposVisibles(tipo, antes).filter((c) => !dSet.has(c.clave)).map((c) => c.etiqueta);
  return [
    nuevos.length ? `Aparece: ${nuevos.join(', ')}.` : '',
    fuera.length ? `Se oculta: ${fuera.join(', ')}.` : '',
  ].filter(Boolean).join(' ');
}
