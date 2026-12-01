import { atributoTexto, variablesChipPlataforma } from '@/lib/color-legible';
import { variablesCss } from '@/lib/variables-css';

/**
 * Chip de plataforma (DIS-168): iniciales sobre el color de la plataforma. El color viaja como `--chip-bg`
 * (`variablesChipPlataforma`) y `.nx-chip-solid` elige el texto legible en ambos temas.
 * Decorativo: el nombre accesible lo da quien lo contiene.
 */
export function ChipPlataforma({
  nombre,
  color,
  className = '',
}: {
  nombre: string;
  color: string | null | undefined;
  className?: string;
}) {
  return (
    <span
      className={`nx-chip-solid grid size-8 shrink-0 place-items-center rounded-lg text-xs font-semibold shadow-xs ${className}`}
      data-texto={atributoTexto(color)}
      style={variablesCss(variablesChipPlataforma(color))}
      aria-hidden
    >
      {nombre.slice(0, 2).toUpperCase()}
    </span>
  );
}
