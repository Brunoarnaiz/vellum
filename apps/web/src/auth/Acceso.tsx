// Pantalla de entrada (Supabase Auth). Tres formas: correo y contraseña, enlace mágico por correo y crear cuenta.
// Un usuario nuevo entra como USER (trigger sec.alta_usuario): ve los planos de ejemplo y los que suba o le compartan.
// El perfil ADMIN se da con `python -m vellum ingesta users --email … --role ADMIN`.
import { useState, type FormEvent } from "react";
import { Icon } from "../icons";
import { supabase } from "../supabase";

type Modo = "clave" | "enlace" | "alta";

export function Acceso() {
  const [modo, setModo] = useState<Modo>("clave");
  const [email, setEmail] = useState("");
  const [clave, setClave] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [aviso, setAviso] = useState<{ k: "ok" | "err"; t: string } | null>(null);

  const enviar = async (e: FormEvent) => {
    e.preventDefault();
    setOcupado(true);
    setAviso(null);
    try {
      const redirect = `${location.origin}${location.pathname}`;
      if (modo === "clave") {
        const { error } = await supabase.auth.signInWithPassword({ email, password: clave });
        if (error) throw error;
      } else if (modo === "enlace") {
        const { error } = await supabase.auth.signInWithOtp({ email, options: { emailRedirectTo: redirect, shouldCreateUser: false } });
        if (error) throw error;
        setAviso({ k: "ok", t: `Te hemos enviado un enlace a ${email}. Ábrelo en este navegador para entrar.` });
      } else {
        const { data, error } = await supabase.auth.signUp({ email, password: clave, options: { emailRedirectTo: redirect } });
        if (error) throw error;
        if (!data.session) setAviso({ k: "ok", t: `Cuenta creada. Confirma el correo que te hemos enviado a ${email} y vuelve a entrar.` });
      }
    } catch (err) {
      const m = (err as Error).message || String(err);
      setAviso({ k: "err", t: /invalid login credentials/i.test(m) ? "Correo o contraseña incorrectos" : /signups not allowed|signup is disabled/i.test(m)
        ? "El registro está cerrado: pide a un ADMIN que te invite" : m });
    } finally {
      setOcupado(false);
    }
  };

  return (
    <div className="acceso">
      <form className="card pad acceso-card" onSubmit={enviar}>
        <span className="mark">vellum<i /></span>
        <h1 className="h2" style={{ margin: "18px 0 6px" }}>Planos GA → IFC trazable</h1>
        <p className="label" style={{ fontWeight: 400, margin: "0 0 20px" }}>Entra con tu cuenta del proyecto: solo verás los planos de ejemplo, los tuyos y los que te compartan.</p>

        <div className="seg" role="tablist" style={{ marginBottom: 18 }}>
          {([["clave", "Contraseña"], ["enlace", "Enlace por correo"], ["alta", "Crear cuenta"]] as [Modo, string][]).map(([k, l]) => (
            <button key={k} type="button" role="tab" aria-pressed={modo === k} onClick={() => { setModo(k); setAviso(null); }}>{l}</button>
          ))}
        </div>

        <label className="label" htmlFor="acc-email">Correo</label>
        <input id="acc-email" className="input" type="email" autoComplete="email" required value={email} autoFocus
          onChange={(e) => setEmail(e.target.value.trim())} placeholder="nombre@empresa.com" />
        {modo !== "enlace" && (
          <>
            <label className="label" htmlFor="acc-clave" style={{ marginTop: 12 }}>Contraseña</label>
            <input id="acc-clave" className="input" type="password" required minLength={modo === "alta" ? 8 : 1} value={clave}
              autoComplete={modo === "alta" ? "new-password" : "current-password"} onChange={(e) => setClave(e.target.value)} />
          </>
        )}

        {aviso && <div className={`aviso ${aviso.k}`} style={{ marginTop: 14 }}><Icon n={aviso.k === "ok" ? "check" : "alerta"} s={16} /><span>{aviso.t}</span></div>}

        <button className="btn pri lg" type="submit" disabled={ocupado} style={{ marginTop: 20, width: "100%", justifyContent: "center" }}>
          {ocupado ? <span className="spin" /> : <Icon n="der" s={17} />}
          {modo === "clave" ? "Entrar" : modo === "enlace" ? "Enviarme el enlace" : "Crear cuenta"}
        </button>
      </form>
    </div>
  );
}

/** Tras entrar con el enlace de una invitación o de recuperación: la contraseña con la que entrarás las próximas veces. */
export function PonerClave({ email, onHecho }: { email: string; onHecho: () => void }) {
  const [clave, setClave] = useState("");
  const [otra, setOtra] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const guardar = async (e: FormEvent) => {
    e.preventDefault();
    if (clave !== otra) { setError("Las dos contraseñas no coinciden"); return; }
    setOcupado(true);
    setError(null);
    const { error: err } = await supabase.auth.updateUser({ password: clave });
    setOcupado(false);
    if (err) setError(err.message);
    else onHecho();
  };

  return (
    <div className="acceso">
      <form className="card pad acceso-card" onSubmit={guardar}>
        <span className="mark">vellum<i /></span>
        <h1 className="h2" style={{ margin: "18px 0 6px" }}>Pon tu contraseña</h1>
        <p className="label" style={{ fontWeight: 400, margin: "0 0 20px" }}>Has entrado como <b>{email}</b>. Con esta contraseña entrarás las próximas veces.</p>
        <label className="label" htmlFor="pc-clave">Contraseña (8 caracteres o más)</label>
        <input id="pc-clave" className="input" type="password" required minLength={8} autoComplete="new-password" autoFocus
          value={clave} onChange={(e) => setClave(e.target.value)} />
        <label className="label" htmlFor="pc-otra" style={{ marginTop: 12 }}>Repítela</label>
        <input id="pc-otra" className="input" type="password" required minLength={8} autoComplete="new-password"
          value={otra} onChange={(e) => setOtra(e.target.value)} />
        {error && <div className="aviso err" style={{ marginTop: 14 }}><Icon n="alerta" s={16} /><span>{error}</span></div>}
        <button className="btn pri lg" type="submit" disabled={ocupado} style={{ marginTop: 20, width: "100%", justifyContent: "center" }}>
          {ocupado ? <span className="spin" /> : <Icon n="check" s={17} />} Guardar y entrar
        </button>
        <button className="btn ghost sm" type="button" onClick={onHecho} style={{ marginTop: 10, alignSelf: "center" }}>
          Ahora no (podrás entrar con un enlace por correo)
        </button>
      </form>
    </div>
  );
}

/** Falta VITE_SUPABASE_URL o VITE_SUPABASE_PUBLISHABLE_KEY: explica dónde se ponen en vez de una página en blanco. */
export function SinConfigurar() {
  return (
    <div className="acceso">
      <div className="card pad acceso-card">
        <span className="mark">vellum<i /></span>
        <h1 className="h2" style={{ margin: "18px 0 10px" }}>Falta la configuración de Supabase</h1>
        <p className="label" style={{ fontWeight: 400 }}>
          Define <span className="mono">VITE_SUPABASE_URL</span> y <span className="mono">VITE_SUPABASE_PUBLISHABLE_KEY</span>: en local, en
          <span className="mono"> apps/web/.env.local</span> (copia <span className="mono">.env.example</span>); en Vercel, en Project Settings →
          Environment Variables, y vuelve a desplegar.
        </p>
      </div>
    </div>
  );
}
