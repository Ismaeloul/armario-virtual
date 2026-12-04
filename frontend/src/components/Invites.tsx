import { useEffect, useState } from "react";
import { t } from "../i18n/es";
import { api, type Invite } from "../lib/api";
import { ConfirmDialog } from "./ConfirmDialog";
import { useCopy } from "./CopyButton";
import { Field, Segmented, inputClass } from "./Controls";
import { Icon } from "./Icon";

const DURATIONS = ["0", "1", "7", "30"];

const fecha = (iso: string) =>
  new Date(iso).toLocaleDateString("es-ES", { day: "numeric", month: "short", year: "numeric" });

/** «hace 5 min», «hace 3 días»… */
function hace(iso: string) {
  const seconds = (new Date(iso).getTime() - Date.now()) / 1000;
  const rtf = new Intl.RelativeTimeFormat("es", { numeric: "auto" });
  const steps: [Intl.RelativeTimeFormatUnit, number][] = [
    ["day", 86400],
    ["hour", 3600],
    ["minute", 60],
  ];
  for (const [unit, size] of steps) {
    if (Math.abs(seconds) >= size) return rtf.format(Math.round(seconds / size), unit);
  }
  return rtf.format(0, "minute");
}

function when(invite: Invite) {
  if (invite.status === "revocada" && invite.revoked_at) return t.invitaciones.revocadaEl(fecha(invite.revoked_at));
  if (!invite.expires_at) return t.invitaciones.permanente;
  return invite.status === "caducada"
    ? t.invitaciones.caducó(fecha(invite.expires_at))
    : t.invitaciones.caduca(fecha(invite.expires_at));
}

function InviteRow({ invite, onRevoke, onDelete }: { invite: Invite; onRevoke: () => void; onDelete: () => void }) {
  const [copied, copy] = useCopy();
  const active = invite.status === "activa";
  const canShare = typeof navigator !== "undefined" && typeof navigator.share === "function";
  return (
    <li className="flex flex-col gap-2 border-t border-control py-3 first:border-t-0 first:pt-0">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate font-display text-sm font-semibold">{invite.name}</p>
          <p className="text-[11px] text-text-2">{when(invite)}</p>
          <p className="text-[11px] text-text-3">
            {invite.last_seen_at ? t.invitaciones.visto(hace(invite.last_seen_at), invite.visits) : t.invitaciones.sinAbrir}
          </p>
        </div>
        <span
          className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
            active ? "bg-primary text-on-primary" : "bg-chip text-on-chip"
          }`}
        >
          {t.invitaciones.estado[invite.status]}
        </span>
      </div>
      {active ? (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => copy(invite.url)}
            aria-label={t.comun.copiar(t.invitaciones.enlaceDe(invite.name))}
            className="flex min-h-10 items-center gap-1.5 rounded-full bg-chip px-3.5 text-xs font-semibold text-on-chip active:scale-95"
          >
            <Icon name={copied ? "check" : "link"} size={16} />
            {copied ? t.comun.copiado : t.invitaciones.copiarEnlace}
          </button>
          {canShare && (
            <button
              type="button"
              onClick={() =>
                navigator
                  .share({ title: t.app, text: t.invitaciones.mensaje(invite.name), url: invite.url })
                  .catch(() => undefined)
              }
              className="flex min-h-10 items-center gap-1.5 rounded-full bg-chip px-3.5 text-xs font-semibold text-on-chip active:scale-95"
            >
              <Icon name="open_in_new" size={16} />
              {t.invitaciones.compartir}
            </button>
          )}
          <button
            type="button"
            onClick={onRevoke}
            className="ml-auto flex min-h-10 items-center px-2 text-xs font-semibold text-danger"
          >
            {t.invitaciones.revocar}
          </button>
        </div>
      ) : (
        <button
          type="button"
          onClick={onDelete}
          className="-ml-2 flex min-h-10 items-center self-start px-2 text-[11px] text-text-2"
        >
          {t.invitaciones.borrar}
        </button>
      )}
    </li>
  );
}

/** Ajustes → Invitaciones: crear enlaces de solo lectura, ver quién entra y revocarlos. */
export function Invites() {
  const [invites, setInvites] = useState<Invite[] | null>(null);
  const [name, setName] = useState("");
  const [days, setDays] = useState("0");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<{ invite: Invite; action: "revoke" | "delete" } | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);

  useEffect(() => {
    api.invites().then(setInvites).catch(() => setError(t.comun.errorRed));
  }, []);

  const create = () => {
    if (!name.trim() || creating) return;
    setCreating(true);
    setError(null);
    api
      .createInvite(name.trim(), days === "0" ? null : Number(days))
      .then((invite) => {
        setInvites((list) => [invite, ...(list ?? [])]);
        setName("");
      })
      .catch(() => setError(t.comun.errorRed))
      .finally(() => setCreating(false));
  };

  const runConfirm = () => {
    if (!confirm) return;
    const { invite, action } = confirm;
    setBusy(true);
    setConfirmError(null);
    const done =
      action === "revoke"
        ? api.revokeInvite(invite.id).then((saved) => setInvites((l) => (l ?? []).map((i) => (i.id === saved.id ? saved : i))))
        : api.deleteInvite(invite.id).then(() => setInvites((l) => (l ?? []).filter((i) => i.id !== invite.id)));
    done
      .then(() => setConfirm(null))
      .catch(() => setConfirmError(t.comun.errorRed))
      .finally(() => setBusy(false));
  };

  return (
    <>
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          create();
        }}
      >
        <Field label={t.invitaciones.paraQuien}>
          <input
            className={inputClass}
            value={name}
            maxLength={60}
            placeholder={t.invitaciones.paraQuienEjemplo}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <div className="flex flex-col gap-1.5">
          <span className="label-caps text-text-2">{t.invitaciones.duracion}</span>
          <Segmented
            value={days}
            onChange={setDays}
            options={DURATIONS.map((value) => ({ value, label: t.invitaciones.duraciones[value] }))}
          />
        </div>
        <button
          type="submit"
          disabled={!name.trim() || creating}
          className="flex min-h-11 items-center justify-center gap-2 rounded-xl bg-primary px-4 font-display text-xs font-semibold text-on-primary active:scale-[0.99] disabled:opacity-40"
        >
          <Icon name="person_add" size={17} />
          {creating ? t.invitaciones.creando : t.invitaciones.crear}
        </button>
        <p className="px-0.5 text-[11px] text-text-3">{t.invitaciones.ayuda}</p>
        {error && (
          <p role="alert" className="px-0.5 text-[11px] text-danger">
            {error}
          </p>
        )}
      </form>

      {invites && (
        <div className="border-t border-control pt-3">
          {invites.length === 0 ? (
            <p className="px-0.5 text-xs text-text-3">{t.invitaciones.ninguna}</p>
          ) : (
            <ul className="flex flex-col">
              {invites.map((invite) => (
                <InviteRow
                  key={invite.id}
                  invite={invite}
                  onRevoke={() => {
                    setConfirmError(null);
                    setConfirm({ invite, action: "revoke" });
                  }}
                  onDelete={() => {
                    setConfirmError(null);
                    setConfirm({ invite, action: "delete" });
                  }}
                />
              ))}
            </ul>
          )}
        </div>
      )}

      <ConfirmDialog
        open={confirm !== null}
        title={
          confirm
            ? confirm.action === "revoke"
              ? t.invitaciones.revocarTitulo(confirm.invite.name)
              : t.invitaciones.borrarTitulo(confirm.invite.name)
            : ""
        }
        text={confirm?.action === "revoke" ? t.invitaciones.revocarTexto : t.invitaciones.borrarTexto}
        confirmLabel={confirm?.action === "revoke" ? t.invitaciones.revocarBoton : t.invitaciones.borrarBoton}
        destructive={confirm?.action === "revoke"}
        busy={busy}
        error={confirmError}
        onConfirm={runConfirm}
        onCancel={() => setConfirm(null)}
      />
    </>
  );
}
