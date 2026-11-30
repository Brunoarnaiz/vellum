// Quién puede abrir un plano nuevo de un equipo. Quien ve un plano ve su equipo y quien puede escribir en él puede
// modificar el equipo (Datum), así que un plano nuevo de un equipo que ya existe no puede ser la puerta de entrada:
// solo lo abre quien ya puede escribir en alguno de sus planos (ADMIN, su dueño o un miembro con WRITE), igual que
// para añadir una revisión. Un TAG nuevo crea su equipo y cualquiera puede abrirlo.

export interface PlanDelEquipo {
  doc_family_id: string;
  owner_id: string | null;
}

export interface EstadoEquipo {
  existe: boolean;                  // ya hay una fila en equipment con ese equipment_id
  esAdmin: boolean;                 // app_users: ADMIN activo
  planes: PlanDelEquipo[];          // plan_acl de ese equipo
  conEscritura: Set<string>;        // doc_family_id de los planes que el usuario tiene compartidos con WRITE
}

export function puedeAbrirPlano(e: EstadoEquipo, userId: string): boolean {
  if (!e.existe || e.esAdmin) return true;
  return e.planes.some((p) => p.owner_id === userId || e.conEscritura.has(p.doc_family_id));
}
