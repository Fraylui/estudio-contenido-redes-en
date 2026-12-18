import React from "react";
import { AbsoluteFill, Easing, Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { z } from "zod";

// Mapa animado de "cómo llegar": la ruta se dibuja sobre un mapa real y los lugares aparecen cuando la línea pasa.
const punto = z.tuple([z.number(), z.number()]);
export const rutaSchema = z.object({
  titulo: z.string(),
  subtitulo: z.string(),
  mapa: z.string(),
  altoMapa: z.number(),
  ruta: z.array(punto),
  colorRuta: z.string(),
  rutaGris: z.array(punto).optional(),
  local: punto,
  nombreLocal: z.string(),
  ladoLocal: z.enum(["izquierda", "derecha", "abajo"]).default("izquierda"),
  colorLocal: z.string(),
  lugares: z.array(z.object({ nombre: z.string(), punto, color: z.string(), lado: z.enum(["izquierda", "derecha", "abajo", "arriba"]) })),
  zonas: z.array(z.object({ poligono: z.array(punto), color: z.string() })).default([]),
  calles: z.array(z.object({ nombre: z.string(), punto, angulo: z.number() })).default([]),
  banda: z.string(),
  subir: z.number().default(0),
  duracion: z.number(),
});
type Props = z.infer<typeof rutaSchema>;

const AZUL_FONDO = "#0a1c3c";
const largo = (r: [number, number][]) => r.slice(1).reduce((s, p, i) => s + Math.hypot(p[0] - r[i][0], p[1] - r[i][1]), 0);
const enRuta = (r: [number, number][], d: number): [number, number] => {
  let resto = d;
  for (let i = 1; i < r.length; i++) {
    const t = Math.hypot(r[i][0] - r[i - 1][0], r[i][1] - r[i - 1][1]);
    if (resto <= t) return [r[i - 1][0] + ((r[i][0] - r[i - 1][0]) * resto) / t, r[i - 1][1] + ((r[i][1] - r[i - 1][1]) * resto) / t];
    resto -= t;
  }
  return r[r.length - 1];
};
// Distancia a lo largo de la ruta del punto de la ruta más cercano a un lugar (para saber cuándo aparece)
const cuandoPasa = (r: [number, number][], q: [number, number]) => {
  let mejor = Infinity, dist = 0, acumulado = 0;
  for (let i = 1; i < r.length; i++) {
    const t = Math.hypot(r[i][0] - r[i - 1][0], r[i][1] - r[i - 1][1]);
    for (let k = 0; k <= 20; k++) {
      const x = r[i - 1][0] + ((r[i][0] - r[i - 1][0]) * k) / 20, y = r[i - 1][1] + ((r[i][1] - r[i - 1][1]) * k) / 20;
      const e = Math.hypot(x - q[0], y - q[1]);
      if (e < mejor) { mejor = e; dist = acumulado + (t * k) / 20; }
    }
    acumulado += t;
  }
  return mejor < 60 ? dist : 0;
};

const Etiqueta: React.FC<{ texto: string; x: number; y: number; color: string; lado: string; escala: number; grande?: boolean; fondo?: string }> = ({
  texto, x, y, color, lado, escala, grande, fondo = "#fff",
}) => {
  const tr = lado === "izquierda" ? "translate(-100%, -50%)" : lado === "derecha" ? "translate(0, -50%)" : lado === "arriba" ? "translate(-50%, -100%)" : "translate(-50%, 0)";
  const dx = lado === "izquierda" ? -34 : lado === "derecha" ? 34 : 0;
  const dy = lado === "abajo" ? 30 : lado === "arriba" ? -8 : 0;
  return (
    <div style={{ position: "absolute", left: x + dx, top: y + dy, transform: `${tr} scale(${escala})`, transformOrigin: lado === "izquierda" ? "right center" : lado === "derecha" ? "left center" : lado === "arriba" ? "center bottom" : "center top",
      background: fondo, border: `6px solid ${color}`, borderRadius: 14, padding: grande ? "12px 20px" : "8px 16px", whiteSpace: "pre", fontFamily: "DejaVu Sans, sans-serif",
      fontWeight: 800, fontSize: grande ? 38 : 36, lineHeight: 1.15, color: fondo === "#fff" ? AZUL_FONDO : "#fff", boxShadow: "0 6px 18px rgba(0,0,0,.35)" }}>
      {texto}
    </div>
  );
};

export const Ruta: React.FC<Props> = (p) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const top = (1920 - p.altoMapa) / 2 + 20 - p.subir;
  const L = largo(p.ruta);
  const fin = p.duracion * fps;
  // La línea se dibuja entre el segundo 0.6 y el 75 % de la escena
  const avance = interpolate(frame, [0.6 * fps, fin * 0.75], [0, L], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.cubic) });
  const cabeza = enRuta(p.ruta, avance);
  const zoom = interpolate(frame, [0, fin], [1, 1.03], { extrapolateRight: "clamp" });
  const entrada = spring({ frame, fps, config: { damping: 16 } });
  const pinLocal = spring({ frame: frame - fin * 0.75, fps, config: { damping: 9 } });
  const pulso = 1 + 0.12 * Math.sin(frame / 5) * (frame > fin * 0.75 ? 1 : 0);
  const pts = p.ruta.map((q) => q.join(",")).join(" ");
  return (
    <AbsoluteFill style={{ background: AZUL_FONDO }}>
      <div style={{ position: "absolute", top: top - 230, width: "100%", textAlign: "center", fontFamily: "DejaVu Sans, sans-serif", opacity: entrada, transform: `translateY(${(1 - entrada) * -40}px)` }}>
        <div style={{ color: "#fff", fontSize: 84, fontWeight: 900 }}>{p.titulo}</div>
        <div style={{ color: "#ffd600", fontSize: 38, fontWeight: 700, marginTop: 14 }}>{p.subtitulo}</div>
      </div>
      <div style={{ position: "absolute", top, width: 1080, height: p.altoMapa, overflow: "hidden" }}>
        <div style={{ position: "absolute", inset: 0, transform: `scale(${zoom})`, transformOrigin: "50% 50%" }}>
          <Img src={staticFile(p.mapa)} style={{ width: 1080, height: p.altoMapa, filter: "saturate(0.45) brightness(1.05)" }} />
          <div style={{ position: "absolute", inset: 0, background: "rgba(255,255,255,0.28)" }} />
          <svg width={1080} height={p.altoMapa} style={{ position: "absolute", inset: 0 }}>
            {p.zonas.map((z, i) => <polygon key={i} points={z.poligono.map((q) => q.join(",")).join(" ")} fill={z.color} fillOpacity={0.3 * entrada} stroke={z.color} strokeWidth={5} strokeOpacity={entrada} />)}
            {p.rutaGris && <polyline points={p.rutaGris.map((q) => q.join(",")).join(" ")} fill="none" stroke="#9a9a9a" strokeWidth={12} strokeLinecap="round" strokeLinejoin="round" opacity={0.8} />}
            <polyline points={pts} fill="none" stroke="#fff" strokeWidth={26} strokeLinecap="round" strokeLinejoin="round" strokeDasharray={L} strokeDashoffset={L - avance} />
            <polyline points={pts} fill="none" stroke={p.colorRuta} strokeWidth={14} strokeLinecap="round" strokeLinejoin="round" strokeDasharray={L} strokeDashoffset={L - avance} />
            {avance > 0 && avance < L && <circle cx={cabeza[0]} cy={cabeza[1]} r={16} fill="#fff" stroke={p.colorRuta} strokeWidth={6} />}
          </svg>
          {p.calles.map((c) => {
            const t0 = interpolate(cuandoPasa(p.ruta, c.punto), [0, L], [0.6 * fps, fin * 0.75]);
            const o = interpolate(frame, [t0, t0 + 8], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
            return (
              <div key={c.nombre} style={{ position: "absolute", left: c.punto[0], top: c.punto[1], transform: `translate(-50%, -50%) rotate(${c.angulo}deg)`, opacity: o,
                background: AZUL_FONDO, color: "#fff", fontFamily: "DejaVu Sans, sans-serif", fontWeight: 800, fontSize: 27, padding: "4px 12px", borderRadius: 8, whiteSpace: "nowrap" }}>
                {c.nombre}
              </div>
            );
          })}
          {p.lugares.map((l) => {
            const pasa = cuandoPasa(p.ruta, l.punto);
            const t0 = interpolate(pasa, [0, L], [0.6 * fps, fin * 0.75]);
            const s = spring({ frame: frame - t0 + 4, fps, config: { damping: 12 } });
            return (
              <React.Fragment key={l.nombre}>
                {l.lado !== "arriba" && <div style={{ position: "absolute", left: l.punto[0] - 24, top: l.punto[1] - 24, width: 48, height: 48, borderRadius: 24, background: l.color, border: "5px solid #fff", transform: `scale(${s})` }} />}
                <Etiqueta texto={l.nombre} x={l.punto[0]} y={l.punto[1]} color={l.color} lado={l.lado} escala={s} />
              </React.Fragment>
            );
          })}
          <div style={{ position: "absolute", left: p.local[0] - 32, top: p.local[1] - 32, width: 64, height: 64, borderRadius: 32, background: p.colorLocal, border: "6px solid #fff", transform: `scale(${pinLocal * pulso})`, boxShadow: "0 0 0 10px rgba(0,74,190,.25)" }} />
          <Etiqueta texto={p.nombreLocal} x={p.local[0]} y={p.local[1] + (p.ladoLocal === "abajo" ? 10 : 6)} color="#fff" lado={p.ladoLocal} escala={pinLocal} grande fondo={p.colorLocal} />
        </div>
        <div style={{ position: "absolute", right: 0, bottom: 0, background: "rgba(255,255,255,.8)", padding: "2px 8px", fontSize: 20, color: "#333", fontFamily: "DejaVu Sans, sans-serif", fontWeight: 700 }}>© OpenStreetMap</div>
      </div>
      {p.banda && <div style={{ position: "absolute", top: top + p.altoMapa + 48, left: 70, right: 70, height: 84, borderRadius: 24, background: p.colorRuta, color: "#fff",
        display: "flex", alignItems: "center", justifyContent: "center", fontFamily: "DejaVu Sans, sans-serif", fontWeight: 800, fontSize: 36,
        opacity: interpolate(frame, [fps * 0.3, fps * 0.9], [0, 1], { extrapolateRight: "clamp" }) }}>
        {p.banda}
      </div>}
    </AbsoluteFill>
  );
};
