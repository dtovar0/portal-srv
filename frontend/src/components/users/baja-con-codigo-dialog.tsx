'use client';

/**
 * Baja de una cuenta con accesos o solicitudes (DIS-172, `usuarios-directorio.md` v4, FNC-241):
 * muestra el código que dio el servidor, pide escribirlo para habilitar «Eliminar», avisa qué se
 * revocará y qué no (SEG-03) y cuenta el tiempo que le queda al código (300 s). Al vencer permite
 * pedir otro. Sobre `AlertDialog`; mismo patrón de campo que `RevokeAccessDialog`.
 */

import { useEffect, useState } from 'react';
import { api, ApiError } from '@/lib/api';
import { darDeBaja, plural, type ResultadoBaja } from '@/lib/baja-usuarios';
import type { CodigoBaja, ManagedUser } from '@/lib/types';
import { AlertDialog } from '../alert-dialog';
import { Button, Field, TextInput } from '../form';
import { Note } from '../note';
import { FieldErrorNote, FieldHint, describedBy } from '../platforms/field-notes';
import { useToast } from '../toast';

const FORM_ID = 'baja-usuario-codigo';
const CODIGO_ID = 'baja-usuario-codigo-campo';
const PISTA_ID = 'baja-usuario-codigo-pista';
const ERROR_ID = 'baja-usuario-codigo-error';
const EFECTO_ID = 'baja-usuario-efecto';
const AVISO_ID = 'baja-usuario-aviso';
const LARGO_CODIGO = 6;

const MENSAJE_GENERICO = 'No se pudo eliminar la cuenta. Inténtalo de nuevo.';

/** Resumen de lo que revoca la baja (texto del dueño). */
export function efectoDeLaBaja(accesosActivos: number): string {
  const historial = 'La cuenta se dará de baja; su historial se conserva.';
  if (accesosActivos === 0) return historial;
  const accesos = plural(accesosActivos, 'acceso activo', 'accesos activos');
  return `Se ${accesosActivos === 1 ? 'revocará' : 'revocarán'} ${accesos} (sale de los grupos del directorio y de las plataformas con conector). ${historial}`;
}

/** Segundos que le quedan al código; 0 si venció o la fecha no es válida. */
export function segundosRestantes(expiraEn: string, ahora: number): number {
  const fin = Date.parse(expiraEn);
  return Number.isNaN(fin) ? 0 : Math.max(0, Math.ceil((fin - ahora) / 1000));
}

export function formatoTiempo(segundos: number): string {
  return `${Math.floor(segundos / 60)}:${String(segundos % 60).padStart(2, '0')}`;
}

export function BajaConCodigoDialog({
  user,
  inicial,
  onClose,
  onBaja,
  onError,
}: {
  user: ManagedUser;
  /** Código ya pedido al servidor al recibir `409 confirmacion_requerida`. */
  inicial: CodigoBaja;
  onClose: () => void;
  /** La baja se aplicó (`eliminada`) o quedó pendiente de revocaciones (`pendiente`). */
  onBaja: (resultado: ResultadoBaja) => void;
  /** Error que no es del campo (404, 409, red): el padre avisa, cierra y recarga. */
  onError: (mensaje: string) => void;
}) {
  const toast = useToast();
  const [codigo, setCodigo] = useState<CodigoBaja>(inicial);
  const [escrito, setEscrito] = useState('');
  const [sending, setSending] = useState(false);
  const [renovando, setRenovando] = useState(false);
  const [errorCodigo, setErrorCodigo] = useState<string | undefined>();
  const [renovado, setRenovado] = useState(0);
  const [ahora, setAhora] = useState(() => Date.now());

  useEffect(() => {
    const id = setInterval(() => setAhora(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  // El botón «Pedir otro código» se desmonta al renovar: el foco vuelve al campo ya renderizado.
  useEffect(() => {
    if (renovado > 0) document.getElementById(CODIGO_ID)?.focus();
  }, [renovado]);

  const restantes = segundosRestantes(codigo.expira_en, ahora);
  const vencido = restantes === 0;
  const coincide = escrito.trim().toUpperCase() === codigo.codigo;
  const habilitado = coincide && !vencido && !sending;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!habilitado) return;
    setSending(true);
    setErrorCodigo(undefined);
    try {
      onBaja(await darDeBaja(user.id, codigo.codigo));
    } catch (err) {
      if (err instanceof ApiError && err.fields.codigo) {
        setErrorCodigo(err.fields.codigo);
        document.getElementById(CODIGO_ID)?.focus();
      } else {
        const mensaje = err instanceof ApiError && err.message ? err.message : MENSAJE_GENERICO;
        toast.avisar('error', mensaje, 'Error al eliminar');
        onError(mensaje);
      }
      setSending(false);
    }
  }

  async function pedirOtro() {
    setRenovando(true);
    setErrorCodigo(undefined);
    try {
      setCodigo(await api.requestUserDeletionCode(user.id));
      setEscrito('');
      setAhora(Date.now());
      setRenovado((n) => n + 1);
    } catch (err) {
      const mensaje = err instanceof ApiError && err.message ? err.message : MENSAJE_GENERICO;
      toast.avisar('error', mensaje, 'Error al pedir el código');
    } finally {
      setRenovando(false);
    }
  }

  return (
    <AlertDialog
      open={true}
      title="Eliminar usuario"
      onClose={onClose}
      type="aviso"
      confirmVariant="danger"
      confirmLabel={sending ? 'Eliminando…' : 'Eliminar'}
      cancelLabel="Cancelar"
      confirmDisabled={!habilitado}
      confirmForm={FORM_ID}
      confirmType="submit"
      confirmAriaDescribedBy={PISTA_ID}
      describedBy={`${EFECTO_ID} ${AVISO_ID}`}
      busy={sending}
    >
      <form id={FORM_ID} onSubmit={submit} noValidate aria-busy={sending} className="space-y-5">
        <p id={EFECTO_ID} className="text-sm text-body-text">
          Se eliminará la cuenta de {user.email}. {efectoDeLaBaja(codigo.resumen.accesos_activos)}
        </p>
        <Note id={AVISO_ID} tone="warning" role="note">
          Eliminarla no quita el acceso por el inicio de sesión (Authelia). Si la persona sigue en
          los grupos del directorio, podrá entrar como cuenta nueva: quítala también de esos
          grupos o desactívala.
        </Note>

        <div className="space-y-1.5">
          <p className="text-xs font-bold uppercase tracking-wider text-label">Código de confirmación</p>
          <p
            data-testid="codigo-baja"
            className="select-all font-mono text-lg font-black tracking-widest text-primary-text"
          >
            {codigo.codigo}
          </p>
          <p className="text-xs text-label">
            {vencido ? 'El código venció.' : `Vence en ${formatoTiempo(restantes)}.`}
          </p>
          <div role="status" className="space-y-2">
            {vencido ? (
              <>
                <p className="text-xs font-bold text-error-text">Pide otro código para continuar.</p>
                <Button type="button" variant="secondary" busy={renovando} onClick={pedirOtro}>
                  Pedir otro código
                </Button>
              </>
            ) : null}
          </div>
        </div>

        <div>
          <Field label="Escribe el código para confirmar">
            <TextInput
              id={CODIGO_ID}
              value={escrito}
              onChange={(event) => setEscrito(event.target.value)}
              maxLength={LARGO_CODIGO}
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              className="font-mono uppercase tracking-widest"
              {...describedBy([ERROR_ID, errorCodigo], [PISTA_ID, true])}
            />
          </Field>
          <FieldHint id={PISTA_ID}>
            «Eliminar» se habilita cuando el código escrito coincide y no ha vencido.
          </FieldHint>
          <FieldErrorNote id={ERROR_ID} message={errorCodigo} />
        </div>
      </form>
    </AlertDialog>
  );
}
