import { useEffect, useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import { BottomSheet } from "../components/BottomSheet";
import { Icon } from "../components/Icon";
import { FadeImg, GridSkeleton, stagger } from "../components/Skeleton";
import { ZoomViewer } from "../components/ZoomViewer";
import { cap, t } from "../i18n/es";
import { ApiError, api, mediaUrl, type GuestGarment, type GuestView } from "../lib/api";

const fecha = (iso: string) => new Date(iso).toLocaleDateString("es-ES", { day: "numeric", month: "long" });

function Header() {
  return (
    <header className="fixed inset-x-0 top-0 z-40 mx-auto max-w-md border-b border-line bg-bg/85 pt-safe backdrop-blur-xl">
      <div className="flex h-14 items-center gap-2 px-5">
        <Icon name="checkroom" className="text-primary" />
        <h1 className="font-display text-lg font-semibold tracking-tight">{t.app}</h1>
      </div>
    </header>
  );
}

/** La ficha de una prenda para la invitada: fotos y datos, nada que tocar. */
function GuestSheet({ garment, view, onClose }: { garment: GuestGarment; view: GuestView; onClose: () => void }) {
  const [index, setIndex] = useState(0);
  const [zoom, setZoom] = useState(false);
  const photos = garment.photos;
  const d = t.invitada.datos;
  const colors = [garment.color_primary, ...garment.colors_secondary];
  const rows: [string, string | null][] = [
    [d.tipo, cap(garment.type)],
    [d.color, colors.map((c) => cap(c.name)).join(", ")],
    [d.estampado, cap(garment.pattern)],
    [d.estilo, cap(garment.style)],
    [d.temporada, view.seasons[garment.season] ?? cap(garment.season)],
    [d.marca, garment.brand],
    [d.talla, garment.size],
    [d.corte, garment.fit && cap(garment.fit)],
    [d.cierre, garment.closure && cap(garment.closure)],
    [d.grosor, garment.thickness && cap(garment.thickness)],
  ];
  return (
    <BottomSheet label={garment.name} onClose={onClose}>
      <div className="flex flex-col gap-4 px-5 pb-8">
        <div className="relative overflow-hidden rounded-2xl bg-card-2">
          <button type="button" onClick={() => setZoom(true)} aria-label={t.invitada.verGrande} className="block w-full">
            <FadeImg
              key={photos[index].url}
              src={mediaUrl(photos[index].url)}
              alt={garment.name}
              className="max-h-[55vh] w-full object-contain"
            />
          </button>
          {photos.length > 1 && (
            <>
              <button
                type="button"
                aria-label={t.comun.fotoAnterior}
                onClick={() => setIndex((i) => (i - 1 + photos.length) % photos.length)}
                className="absolute inset-y-0 left-0 w-1/4"
              />
              <button
                type="button"
                aria-label={t.comun.fotoSiguiente}
                onClick={() => setIndex((i) => (i + 1) % photos.length)}
                className="absolute inset-y-0 right-0 w-1/4"
              />
              <div className="pointer-events-none absolute inset-x-0 bottom-2 flex justify-center gap-1.5" aria-hidden>
                {photos.map((p, i) => (
                  <span
                    key={p.url}
                    className={`h-1.5 rounded-full transition-all ${i === index ? "w-4 bg-primary" : "w-1.5 bg-text-3/50"}`}
                  />
                ))}
              </div>
              <span className="sr-only" aria-live="polite">
                {t.invitada.foto(index + 1, photos.length)}
              </span>
            </>
          )}
        </div>

        <div>
          <span className="label-caps text-text-2">{view.categories[garment.category] ?? cap(garment.category)}</span>
          <h2 className="font-display text-xl font-semibold tracking-tight">{garment.name}</h2>
        </div>

        <div className="flex flex-wrap gap-2">
          {colors.map((c) => (
            <span key={c.name + c.hex} className="flex items-center gap-1.5 rounded-full bg-card-2 px-2.5 py-1 text-xs">
              <span className="h-3.5 w-3.5 rounded-full border border-line" style={{ background: c.hex }} />
              {cap(c.name)}
            </span>
          ))}
          {garment.hood && <span className="rounded-full bg-card-2 px-2.5 py-1 text-xs">{d.capucha}</span>}
        </div>

        <dl className="card grid grid-cols-2 gap-x-4 gap-y-3 p-4">
          {rows
            .filter(([, value]) => value)
            .map(([label, value]) => (
              <div key={label} className="min-w-0">
                <dt className="label-caps text-text-3">{label}</dt>
                <dd className="truncate text-sm font-medium">{value}</dd>
              </div>
            ))}
        </dl>

        {garment.details && (
          <div className="card p-4">
            <p className="label-caps text-text-3">{d.detalles}</p>
            <p className="mt-1 text-sm text-text-2">{garment.details}</p>
          </div>
        )}
      </div>
      {zoom && (
        <ZoomViewer
          photos={photos.map((p, i) => ({ label: t.invitada.foto(i + 1, photos.length), url: mediaUrl(p.url) }))}
          start={index}
          closeLabel={t.comun.cerrar}
          onClose={() => setZoom(false)}
        />
      )}
    </BottomSheet>
  );
}

/** Lo que ve quien abre un enlace de invitación: el armario, solo para mirar. */
export default function Invitada() {
  const { token = "" } = useParams();
  const [view, setView] = useState<GuestView | null>(null);
  const [failure, setFailure] = useState<"invalid" | "network" | null>(null);
  const [category, setCategory] = useState("todo");
  const [open, setOpen] = useState<number | null>(null);

  useEffect(() => {
    document.title = t.app;
    api
      .guest(token)
      .then(setView)
      .catch((e) => setFailure(e instanceof ApiError && e.status === 404 ? "invalid" : "network"));
  }, [token]);

  const counts = useMemo(() => {
    const result: Record<string, number> = {};
    for (const g of view?.garments ?? []) result[g.category] = (result[g.category] ?? 0) + 1;
    return result;
  }, [view]);
  const visible = (view?.garments ?? []).filter((g) => category === "todo" || g.category === category);
  const opened = view?.garments.find((g) => g.id === open) ?? null;

  return (
    <>
      <Header />
      <main className="mx-auto min-h-dvh max-w-md px-5 pb-safe pt-[calc(env(safe-area-inset-top)+4.5rem)]">
        {failure ? (
          <div className="mt-16 flex flex-col items-center gap-3 text-center">
            <span className="flex h-14 w-14 items-center justify-center rounded-full bg-card-2 text-text-2">
              <Icon name={failure === "invalid" ? "link" : "error"} size={26} />
            </span>
            {failure === "invalid" ? (
              <>
                <h2 className="font-display text-lg font-semibold">{t.invitada.noValida}</h2>
                <p className="max-w-xs text-sm text-text-2">{t.invitada.noValidaTexto}</p>
              </>
            ) : (
              <p className="max-w-xs text-sm text-text-2">{t.invitada.error}</p>
            )}
          </div>
        ) : !view ? (
          <GridSkeleton />
        ) : (
          <div className="animate-enter pb-8">
            <h2 className="font-display text-2xl font-semibold tracking-tight">{t.invitada.hola(view.guest)}</h2>
            <p className="mt-1 text-sm text-text-2">{t.invitada.texto}</p>
            {view.expires_at && <p className="mt-1 text-[11px] text-text-3">{t.invitada.caduca(fecha(view.expires_at))}</p>}

            {view.garments.length === 0 ? (
              <p className="mt-10 text-center text-sm text-text-3">{t.invitada.vacio}</p>
            ) : (
              <>
                <div className="-mx-5 mt-4 flex gap-2 overflow-x-auto px-5 pb-1">
                  {([["todo", t.invitada.todo, view.garments.length]] as (readonly [string, string, number])[])
                    .concat(
                      Object.entries(view.categories)
                        .filter(([key]) => counts[key])
                        .map(([key, label]) => [key, label, counts[key]] as const),
                    )
                    .map(([key, label, n]) => (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setCategory(key)}
                        aria-pressed={category === key}
                        className={`flex min-h-9 shrink-0 items-center gap-1.5 rounded-full px-3.5 text-xs font-semibold ${
                          category === key ? "bg-primary text-on-primary" : "bg-chip text-on-chip"
                        }`}
                      >
                        {label}
                        <span className="opacity-70">{n}</span>
                      </button>
                    ))}
                </div>

                <section key={category} className="mt-4 grid grid-cols-2 gap-3.5">
                  {visible.map((g, i) => (
                    <button
                      key={g.id}
                      type="button"
                      onClick={() => setOpen(g.id)}
                      style={stagger(i)}
                      className="card flex animate-enter flex-col p-2.5 text-left transition-transform active:scale-[0.97]"
                    >
                      <div className="aspect-[3/4] w-full overflow-hidden rounded-xl bg-card-2">
                        <FadeImg
                          src={mediaUrl(g.cover.thumb_url)}
                          alt={g.name}
                          loading="lazy"
                          className="h-full w-full object-cover"
                        />
                      </div>
                      <div className="flex flex-col px-1 pb-1 pt-2.5">
                        <span className="label-caps truncate text-text-2">
                          {cap(g.type)} · {cap(g.color_primary.name)}
                        </span>
                        <h3 className="mt-0.5 truncate font-display text-base font-semibold leading-6 tracking-tight">
                          {g.name}
                        </h3>
                      </div>
                    </button>
                  ))}
                </section>
              </>
            )}
          </div>
        )}
      </main>
      {opened && view && <GuestSheet garment={opened} view={view} onClose={() => setOpen(null)} />}
    </>
  );
}
