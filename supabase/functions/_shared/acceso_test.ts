import { assertEquals } from "jsr:@std/assert@1.0.13";
import { type EstadoEquipo, puedeAbrirPlano } from "./acceso.ts";

const ANA = "11111111-1111-1111-1111-111111111111";
const LUIS = "22222222-2222-2222-2222-222222222222";

const estado = (p: Partial<EstadoEquipo>): EstadoEquipo => ({
  existe: true, esAdmin: false, planes: [], conEscritura: new Set(), ...p,
});

Deno.test("un TAG nuevo lo abre cualquiera", () => {
  assertEquals(puedeAbrirPlano(estado({ existe: false }), LUIS), true);
});

Deno.test("el TAG de un equipo ajeno no da acceso", () => {
  const e = estado({ planes: [{ doc_family_id: "F1", owner_id: ANA }] });
  assertEquals(puedeAbrirPlano(e, LUIS), false);
});

Deno.test("un equipo de la carga inicial (sin dueño) solo lo amplía un ADMIN", () => {
  const e = estado({ planes: [{ doc_family_id: "F1", owner_id: null }] });
  assertEquals(puedeAbrirPlano(e, LUIS), false);
  assertEquals(puedeAbrirPlano({ ...e, esAdmin: true }, LUIS), true);
});

Deno.test("un equipo existente sin planes tampoco es una puerta", () => {
  assertEquals(puedeAbrirPlano(estado({}), LUIS), false);
});

Deno.test("el dueño de un plano del equipo puede abrir otro", () => {
  const e = estado({ planes: [{ doc_family_id: "F1", owner_id: ANA }, { doc_family_id: "F2", owner_id: LUIS }] });
  assertEquals(puedeAbrirPlano(e, LUIS), true);
});

Deno.test("compartido con escritura sí; solo con lectura no", () => {
  const planes = [{ doc_family_id: "F1", owner_id: ANA }];
  assertEquals(puedeAbrirPlano(estado({ planes, conEscritura: new Set(["F1"]) }), LUIS), true);
  assertEquals(puedeAbrirPlano(estado({ planes, conEscritura: new Set() }), LUIS), false);
});
