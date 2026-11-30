# Configurar Vellum para tu empresa

Vellum se afinó con los planos de un reto: TAGs como `30V07`, `KX-C-0001` o `KP-T-710` y ficheros
`GAD_<TAG>_revN.pdf`, `HDM_<TAG>.pdf`, `VESOR_<TAG>.pdf` y `ESTRUCTURA_<TAG>.pdf`. Esta página dice qué revisar
después de la [instalación](../README.md#instalación-en-tu-infraestructura) para que lea bien **tus** planos, en orden
de importancia.

## Resumen

| # | Qué | Dónde vive | Se cambia con | Si no lo tocas |
|---|---|---|---|---|
| 1 | Nombres de fichero y TAG | `fase01_ingesta/nombres.py` y su copia `supabase/functions/_shared/ids.ts` | Código (o renombrar los ficheros) | Un fichero que no sigue el patrón no entra en ningún equipo y no se procesa |
| 2 | Letra de tipología del TAG | `fase01_ingesta/clasificacion/reglas.py` | Código | La clase sale solo del texto: más equipos en `NEEDS_REVIEW` |
| 3 | Usuarios y acceso | Tablas `app_users`, `plan_acl`, `plan_members` | CLI | Nadie es ADMIN; lo subido sin dueño solo lo ven los ADMIN |
| 4 | Perfiles por tipo de equipo | Tabla `processing_profiles` | SQL | Vienen rellenos: valen tal cual para recipientes y tanques |
| 5 | Vocabulario del extractor | `fase02_extraccion/vocabulario.yaml` | YAML | Cabeceras y rótulos que no estén ahí no se leen |
| 6 | Reglas de proyecto | Tabla `inference_rules` | SQL + CLI | Lo que el plano no dice se dibuja con valores de referencia (WN, RF, 150#…) |
| 7 | Priors y conocimiento de empresa | `fase03_inferencia/reglas/conocimiento.yaml` | YAML | Priors genéricos sin calibrar |
| 8 | Normas (bridas, tubería, materiales) | `core/normas/` | Código | Solo ASME B16.5; PN se convierte a clase ASME |
| 9 | Impacto de revisiones | `fase06_revision/delta/reglas_impacto.yaml` | YAML | Sin coste ni plazo en el resumen; horas del enunciado del reto |
| 10 | Requisitos IDS (G09) | `fase05_validacion_ifc/g09_ids/ga2model.ids` | Fichero IDS | Se valida contra los requisitos de Vellum |
| 11 | IFC de referencia (G11) | Tabla `documents` (`doc_type = REFERENCE_MODEL`) | Subir `<TAG>.ifc` | G11 queda `SKIPPED` y no bloquea la publicación |
| 12 | Datum | Tabla `datum_tools` | CLI | El chat no tiene herramientas |
| 13 | Clientes y proveedores | Tablas `clients`, `client_contacts` | SQL | Nada: hoy ningún código las lee |

Las rutas de código son relativas a `src/vellum/`.

### Cambios en ficheros del paquete

Los YAML de los puntos 5, 7 y 9 y el IDS del punto 10 van dentro del paquete Python. La CLI instalada con
`make install` los lee al momento, pero el worker y la API de Datum llevan su propia copia:

```bash
docker build -f infra/worker.Dockerfile -t vellum-worker .     # y reinicia el contenedor
apps/datum-api/desplegar.sh                                     # o reinicia «python -m vellum datum servir»
```

Lo que cambies por SQL guárdalo también como migración propia (`supabase/migrations/<fecha>_empresa.sql`): así una
instalación nueva lo repite con `make db-push`.

## Lo imprescindible

### 1. Nombres de fichero y TAG

**Qué es.** El nombre del fichero da el TAG, el tipo de documento y la revisión. El TAG decide el equipo
(`equipment_id` es un uuid5 del TAG en mayúsculas): todos los documentos con el mismo TAG se clasifican, extraen y
modelan juntos.

**Qué trae** (`fase01_ingesta/nombres.py`):

| Nombre | Tipo | Notas |
|---|---|---|
| `GAD_<TAG>[_revN].pdf` | GA | |
| `HDM_<TAG>[_revN].pdf` | DATASHEET | |
| `VESOR_<TAG>[_revN].pdf` | ORIENTATION | |
| `ESTRUCTURA_<TAG>[_revN].pdf` | STRUCTURE | |
| `<TAG>.ifc` · `<TAG>.ifcZIP` | REFERENCE_MODEL | TAG solo con letras, números y guiones |
| `<NOMBRE>-revN.pdf` o `<NOMBRE>_revN.pdf` | GA si el nombre lleva `GA`, si no OTHER | El TAG es el nombre entero sin la revisión |
| Cualquier otro | OTHER, sin TAG | Se registra y preprocesa, pero no entra en ningún equipo |

Prefijos y `revN` no distinguen mayúsculas. La clasificación contrasta luego el tipo con el contenido.

**Qué pasa si no se toca.** Con otra convención (`30V07-GA-R1.pdf`, `Plano general 30V07.pdf`…) el fichero cae en
`<NOMBRE>-revN` con un TAG equivocado (`30V07-GA`) o en «sin TAG». Sin TAG no hay equipo, y sin equipo no hay
extracción ni IFC. No hay comando para ponerle TAG a un documento ya registrado: `ingesta link` solo cambia el plano.

**Cómo se resuelve**, de menos a más esfuerzo:

1. **Renombrar antes de subir** al patrón de la tabla. Es lo recomendado para la carga por lotes
   (`python -m vellum ingesta upload`).
2. **Subir desde la web** (**Subir plano**): el ingeniero escribe el TAG y elige el tipo; el nombre del fichero da
   igual. El TAG tiene que cumplir `^[A-Z0-9][A-Z0-9-]{0,38}[A-Z0-9]$` (letras, números y guiones; 2–40 caracteres).
3. **Cambiar el código.** Prefijos (`PREFIX_TYPES` y `_STANDARD`) y patrones están en
   [`nombres.py`](../src/vellum/fase01_ingesta/nombres.py) y, copiados, en
   [`ids.ts`](../supabase/functions/_shared/ids.ts) (la Edge Function de subida). Hay que cambiar los dos:
   [`tests/fase01_ingesta/test_paridad_web.py`](../tests/fase01_ingesta/test_paridad_web.py) compara ambas
   implementaciones y falla si difieren. Después, `supabase functions deploy documents-upload` y reconstruir el
   worker.

**Reglas para el TAG, sea cual sea la convención:**

- Escríbelo siempre igual. `30V07` y `30-V-07` son dos equipos distintos; las mayúsculas, en cambio, dan igual.
- Solo letras, números y guiones. El nombre `GAD_<TAG>` admitiría un `_` dentro del TAG, pero la web y el nombre
  `<TAG>.ifc` no.
- El TAG se busca también en el contenido del plano (`documents.tag_source`: `CONTENT`, `MISMATCH` o `FILENAME`). Solo
  se encuentra si tiene entre 4 y 16 caracteres; si no, queda `FILENAME`, que no bloquea nada.

**Carpeta de la carga por lotes.** El bucket `documents` trata distinto lo que sube a `datos_reto/` (la carpeta por
defecto de `ingesta upload`) y lo que sube a cualquier otra:

| | `datos_reto/` (por defecto) | Otra carpeta (`--prefix proyecto-x`) |
|---|---|---|
| Visibilidad | `EXAMPLE`: la ve todo usuario con sesión | `PRIVATE` del dueño de `register --owner` |
| Revisiones | El nombre agrupa `rev1`, `rev2`… del mismo TAG y tipo en un plano | Cada fichero es un plano propio hasta que se enlaza |

En otra carpeta, enlaza las revisiones a mano o súbelas como revisión:

```bash
python -m vellum ingesta link --doc GAD_30V07_rev2.pdf --to GAD_30V07_rev1.pdf
python -m vellum ingesta add-revision GAD_30V07_rev3.pdf --of GAD_30V07_rev2.pdf --owner ana@tuempresa.com
```

El nombre `datos_reto` está fijo en `fase01_ingesta/config.py` (`DATOS_RETO`): cambiarlo es código.

### 2. Letra de tipología del TAG

**Qué es.** Una pista de clase de equipo que sale del TAG (`tag_letter` en
[`clasificacion/reglas.py`](../src/vellum/fase01_ingesta/clasificacion/reglas.py)). Reconoce dos formas:
`<1–3 letras>-<letra>-<dígito>…` (`KX-C-0001` → C, `KP-T-710` → T) y `<1–3 dígitos><letra><dígito>…`
(`30V07` → V).

| Letra | Clase (`TAG_LETTER_CLASS`) | Familia (`TAG_LETTER_FAMILY`) |
|---|---|---|
| C | COLUMN | STATIC |
| T | TANK | STATIC |
| V, D | — | STATIC |
| P | PUMP | ROTATING |
| K | COMPRESSOR | ROTATING |

**Qué pasa si no se toca.** Si tu TAG no tiene una de esas dos formas, la letra no aporta nada y la clase sale solo
del texto del plano (`TEXT_RULES`). Si la tiene pero con otro significado (tu `P` no es una bomba), es peor: la letra
propone con confianza 0,55, basta una fuente que discrepe con ≥ 0,50 para romper el acuerdo, y esos equipos quedan
siempre en `NEEDS_REVIEW`. Otra señal (0,60) es la primera carpeta bajo el prefijo: `vessels/` → STATIC,
`mechanical/` → ROTATING (`FAMILY_FROM_FOLDER`).

**Cómo se ajusta.** Es código: los dos diccionarios y las dos expresiones de `tag_letter`. Sin tocarlo, corrige cada
equipo dudoso:

```bash
python -m vellum ingesta review --list
python -m vellum ingesta review --tag KX-C-0001 --set EQUIPMENT_CLASS=COLUMN SUPPORT_TYPE=SKIRT
python -m vellum extraccion run --tag KX-C-0001 --all     # la corrección no reencola la extracción sola
```

Lo que confirma o corrige una persona gana siempre a una reclasificación automática posterior.

### 3. Usuarios y acceso

**Qué es.** Tres tablas de la migración [`20261128140000_sec.sql`](../supabase/migrations/20261128140000_sec.sql):

| Tabla | Columnas clave | Se rellena |
|---|---|---|
| `app_users` | `user_id` (→ `auth.users`), `email`, `role` (`ADMIN` · `USER`), `active` | Sola al crear el usuario en Supabase Auth, con rol `USER` |
| `plan_acl` | `doc_family_id`, `visibility` (`EXAMPLE` · `PRIVATE`), `owner_id`, `equipment_id` | Sola al registrar cada plano |
| `plan_members` | `doc_family_id`, `user_id`, `access` (`READ` · `WRITE`) | Con `ingesta access --share` |

**Qué pasa si no se toca.** Sin ADMIN nadie ve lo que se sube por lotes sin `--owner`. Un plano `PRIVATE` solo lo
ven su dueño, los ADMIN y sus miembros.

**Cómo se rellena:**

```bash
python -m vellum ingesta users --email ana@tuempresa.com --role ADMIN          # el usuario tiene que existir en Auth
python -m vellum ingesta users --list
python -m vellum ingesta register --prefix proyecto-x --owner ana@tuempresa.com
python -m vellum ingesta access --tag 30V07                                     # acceso de los planos de un equipo
python -m vellum ingesta access --plan GAD_30V07_rev1.pdf --share bea@tuempresa.com:WRITE
python -m vellum ingesta access --plan GAD_30V07_rev1.pdf --set EXAMPLE         # visible para todos
```

Compartir es por plano (el original y sus revisiones), no por equipo ni por proyecto. Detalle:
[acceso por plano](fases/01-ingesta.md#acceso-por-plano).

### 4. Perfiles de procesado (`processing_profiles`)

**Qué es.** Una fila por tipo de equipo. La clasificación elige el perfil activo cuyo `match_family` es la familia
del equipo y cuyo `match_classes` contiene su clase; si ninguno encaja, el de reserva (`is_fallback`) y
`NEEDS_REVIEW`.

**Qué trae** ([`20261128120100_datos_iniciales.sql`](../supabase/migrations/20261128120100_datos_iniciales.sql)):

| `profile_id` | `match_family` | `match_classes` | `ifc_template` |
|---|---|---|---|
| `STATIC_VESSEL` | STATIC | VERTICAL_VESSEL, HORIZONTAL_VESSEL, COLUMN | `vessel` |
| `STATIC_TANK` | STATIC | TANK | `tank` |
| `ROTATING_GENERIC` | ROTATING | PUMP, COMPRESSOR, TURBINE | `rotating` |
| `GENERIC` | — (`is_fallback`) | — | `generic_box` |

**Qué columnas actúan hoy:**

| Columna | Efecto |
|---|---|
| `match_family`, `match_classes`, `active`, `is_fallback` | Eligen el perfil. Restricciones: un solo perfil de reserva activo y ninguna clase en dos perfiles activos |
| `ifc_template` | `generic_box` dibuja el equipo como caja y `rotating` como máquina; con los demás valores la geometría la decide la clase |
| `required_fields` | Cuenta los obligatorios que faltan (`extractions.n_required_missing`, en `extraccion status` e `inferencia status`). Es un indicador: no bloquea ni reclasifica |
| `description`, `review_checklist`, `validation_ruleset`, `det_rules_version`, `supported_layouts`, `llm_prompt_version`, `json_schema_version` | Descriptivas. Solo `supported_layouts` vacío deja un aviso en la orden de extracción |

**Qué pasa si no se toca.** Nada: los perfiles valen para recipientes, columnas y tanques.

**Cómo se ajusta.** Por SQL (editor de Supabase o `psql "$DATABASE_URL"`). Por ejemplo, quitar un obligatorio que tus
planos nunca traen:

```sql
update public.processing_profiles
set required_fields = array_remove(required_fields, 'SUPPORT.height'), updated_at = now()
where profile_id = 'STATIC_VESSEL';
```

`required_fields` cuenta en las extracciones nuevas. Si cambias `match_family`, `match_classes` o `active`, relanza
`python -m vellum ingesta classify --all` para que cada equipo tome su perfil.

**Lo que no se puede por SQL.** Una clase nueva (intercambiador, reactor, filtro…) no es «una fila nueva»: las clases
válidas están cerradas en código (`VOCAB` de `fase01_ingesta/clasificacion/modelo.py`), igual que las reglas de texto
que las detectan, la clase del modelo (`EquipmentType` de `core/contrato/esquema/dominio.py`) y la geometría del motor
IFC (`fase04_motor_ifc/geometria/`). Un perfil con una clase fuera de `VOCAB` no lo elige nunca nadie.

## Para afinar la lectura

### 5. Vocabulario del extractor

**Qué es.** [`fase02_extraccion/vocabulario.yaml`](../src/vellum/fase02_extraccion/vocabulario.yaml): listas de
expresiones regulares (sin distinguir mayúsculas) con las que el extractor determinista reconoce cabeceras, rótulos y
valores. Trae inglés, español, alemán y algo de neerlandés.

| Clave | Qué reconoce |
|---|---|
| `header_roles` | Papel de cada columna en tablas de boquillas **sin líneas**: MARK, QTY, SIZE, TYPE, FACING, RATING, SCHEDULE, PROJECTION, SERVICE, ELEVATION, ORIENTATION |
| `elevation_prefixes`, `to_tangent_line`, `tangent_line` | Notación de cotas (`EL.+1500`, `+30700 TO T.L.`) |
| `tangent_length_labels`, `datasheet_rows` | Rótulos de TL-TL, diámetro interior y altura en planos y hojas de datos |
| `table_sections`, `deleted_marks`, `not_applicable` | Secciones de accesorios, boquillas anuladas y celdas «N/A» |
| `support_base_labels`, `supports`, `head_types` | Base del soporte, tipo de soporte y tipo de fondo |
| `hold` | Datos pendientes (`HOLD`, `TBD`, `A DEFINIR`) |
| `design_labels`, `weight_labels`, `weight_label_exclude`, `design_codes` | Datos de diseño, pesos y norma |
| `inner_diameter`, `inner_diameter_after` | Rótulos del diámetro interior antes y después del número |
| `class_keywords` | Clase vista en el plano (`class_seen`) |

**Qué pasa si no se toca.** Una cabecera o rótulo que no esté en la lista no se lee: el campo queda vacío, la fase 03
lo rellena con un valor de referencia y deja una pregunta.

**Cómo se añade un término.** Se añade a su lista y se sube `version`:

```yaml
version: vocab-6            # era vocab-5
header_roles:
  MARK: ['nozzle', 'item', 'mark', 'marca', …, 'rep[eè]re']
```

La versión entra en `extractions.extractor_version` y en la huella de cada orden, pero subirla **no reextrae nada
solo**: hay que pedirlo. Después reconstruye el worker (ver arriba) y:

```bash
python -m vellum extraccion run --all     # reextrae lo que no tenga extracción de esta versión
```

El worker recoge las extracciones nuevas y sigue con la inferencia y el IFC.

**Lo que no está en el YAML (es código):**

- Las cabeceras de tablas **con rejilla**: `_ROLES` de `fase01_ingesta/tablas/cabecera.py`.
- Las palabras de las reglas de clasificación (clase, soporte, norma, bridas): `RULES` de
  `fase01_ingesta/clasificacion/reglas.py`.
- La detección de idioma (EN, ES, DE, NL): `_LANG_WORDS` de `fase01_ingesta/preprocesado/texto.py`.
- Los idiomas del OCR con Tesseract, `eng` y `spa`: `_langs_of` de `fase01_ingesta/preprocesado/ocr.py` y los paquetes
  de `infra/worker.Dockerfile`. Con Azure Document Intelligence (`AZURE_DI_*`) no hace falta.
- Las marcas de boquilla: 1–3 letras, 1–3 dígitos y una letra opcional (`N1`, `N01`, `M2A`), en `MARK_RE` de
  `fase02_extraccion/determinista/texto.py`.

Para medir si un cambio mejora: `python -m vellum extraccion evaluate` compara con la verdad leída a mano en
`VELLUM_DATOS/verdad` ([fase 02](fases/02-extraccion.md)).

### 6. Reglas de proyecto (`inference_rules`)

**Qué es.** Convenciones de un proyecto que sustituyen a los valores de referencia de la fase 03 cuando el plano no
dice nada. Nunca pisan un valor leído; el valor entra con grado C y un aviso.

**Qué se aplica hoy** (`fase03_inferencia/resolutor/reglas_proyecto.py`, `active_defaults`): solo filas con
`status = 'APPROVED'`, `scope = 'project'`, el `scope_id` que se pasa con `--proyecto`, la `equipment_class` del
equipo (`VERTICAL_VESSEL`, `HORIZONTAL_VESSEL`, `COLUMN` o `TANK`) y uno de estos siete `param_key`:

| `param_key` | Valor de referencia | Valores |
|---|---|---|
| `NOZZLE.flange_type` | `WN` | `WN` · `LWN` · `SO` · `BL` · `LJ` · `SW` · `THD` · `PAD` · `OTHER` |
| `NOZZLE.facing` | `RF` | `RF` · `FF` · `RTJ` · `MFM` · `TG` · `OTHER` |
| `NOZZLE.rating_class` | `150` | Clase ASME (número) |
| `SUPPORT.contact_angle` | `120` | Grados |
| `SUPPORT.base_ring_thickness` | 2 × espesor del faldón, mín. 20 | mm |
| `PLATFORM.thickness` | `30` | mm |
| `LADDER.width` | `600` | mm |

Las capas `company` y `client` que menciona el comentario de la tabla **no las lee ningún código**: una fila con
`scope = 'company'` no hace nada.

**Qué pasa si no se toca.** La tabla nace vacía: se dibuja con los valores de referencia y cada uno deja su aviso y,
si es importante, una pregunta.

**Cómo se rellena.** Columnas obligatorias: `rule_key`, `rule_id`, `scope`, `param_key`, `param_value` (jsonb),
`origin` (`NOTE` · `SPEC` · `ANSWER` · `MANUAL`) y `status`. La clave sigue el formato
`PROJECT.<TIPO>_<PARAM>@1|project|<proyecto>|<clase>|<TIPO>.<param>`:

```sql
insert into public.inference_rules (
  rule_key, rule_id, scope, scope_id, equipment_class, param_key, param_value, origin,
  source_text, status, proposed_by, approved_by, approved_at, valid_from, updated_at
) values (
  'PROJECT.NOZZLE_FACING@1|project|P-001|COLUMN|NOZZLE.facing', 'PROJECT.NOZZLE_FACING@1',
  'project', 'P-001', 'COLUMN', 'NOZZLE.facing', '"RF"'::jsonb, 'SPEC',
  'Especificación de tuberías del proyecto: bridas con cara RF', 'APPROVED',
  'ana@tuempresa.com', 'bea@tuempresa.com', now(), now(), now()
);
```

Los guardarraíles del módulo (al menos 3 equipos, aprobación de otra persona, backtest ≥ 90 %) solo se comprueban si
la regla sale de respuestas por código; una fila escrita a mano como `APPROVED` se aplica sin más. Que la apruebe otra
persona.

**Cómo se aplica.** El worker resuelve **sin proyecto** ([hoja de ruta](hoja-de-ruta.md)). Hay que relanzar la
inferencia de los equipos del proyecto:

```bash
python -m vellum inferencia run --proyecto P-001 --tag 30V07 KX-C-0001 --reprocess
```

El worker compila después el IFC de la versión nueva. Si un equipo se reextrae, el worker vuelve a inferir sin
proyecto: repite el comando.

### 7. Priors y conocimiento de empresa

**Qué es.** La capa de inferencia lee sus números por capas: `physics` < `public` < `company` < `client` < `project`
< `equipment`. [`conocimiento.yaml`](../src/vellum/fase03_inferencia/reglas/conocimiento.yaml) trae `physics` y
`public` y deja `company`, `client`, `project` y `equipment` vacías. Los parámetros que se pueden sobrescribir son los
de la capa `public` (`empty_weight_factor`, `gasket_thickness_mm`, `anchor_bolts_multiple_of`,
`nozzle_material_by_shell`…); `python -m vellum ficheros infer-rules` lista las reglas que los usan.

**Qué pasa si no se toca.** El peso en vacío se estima con un prior genérico sin calibrar
(`empty_weight_factor`: p05 1,10 · p50 1,35 · p95 1,90).

**Cómo se calibra con tus equipos.** `infer-fit` ajusta `empty_weight_factor` con equipos validados que tengan el
peso en vacío leído (al menos 3):

```bash
python -m vellum inferencia show --tag 30V07 --json > 30V07.json        # uno por equipo aprobado
python -m vellum ficheros infer-fit 30V07.json KX-C-0001.json KP-T-710.json --out empresa.yaml
```

Sale un YAML con la capa `company`:

```yaml
company:
  empty_weight_factor:
    value: {p05: …, p50: …, p95: …}
    source: Ajustado con N equipos validados (peso en vacío / acero de envolvente y fondos)
```

**Dónde se usa:**

- Sobre ficheros: `python -m vellum ficheros infer MODELO.json --rules empresa.yaml` (y `ficheros ifc --infer --rules
  empresa.yaml`).
- En la tubería con Supabase (worker e `inferencia run`) **no hay opción `--rules`**: copia el contenido bajo
  `company:` de `conocimiento.yaml`, reconstruye el worker y relanza `python -m vellum inferencia run --reprocess`.

### 8. Normas

**Qué es.** Tablas transcritas en [`core/normas/`](../src/vellum/core/normas/__init__.py) para dibujar y validar, no
para calcular:

| Módulo | Contenido |
|---|---|
| `bridas.py` | ASME B16.5 welding neck (clases 150–2500) y tabla presión–temperatura. `PN` se convierte a clase ASME (`_PN_TO_CLASS`: PN16 → 150, PN40 → 300…) |
| `tuberia.py` | Diámetros y espesores ASME B36.10M / B36.19M, NPS ↔ DN |
| `materiales.py` | Tensión admisible (ASME II-D, aproximada) y densidad de los materiales de la lista |
| `fondos.py` | Perfiles de fondos (2:1, F&D, Klöpper…) |

**Qué pasa si no se toca.** Con bridas EN 1092-1 el IFC dibuja la brida con las medidas de la clase ASME
equivalente. Un material fuera de la lista no tiene tensión admisible para los validadores de plausibilidad.

**Cómo se cambia.** Es código: añadir tablas o materiales en esos módulos.

## Opcional

### 9. Impacto de revisiones

[`fase06_revision/delta/reglas_impacto.yaml`](../src/vellum/fase06_revision/delta/reglas_impacto.yaml) alimenta el
resumen ejecutivo de cada cambio de revisión (`executive_summary.json`, `python -m vellum revision summary`).

| `parametros` | Trae | Qué hacer |
|---|---|---|
| `tarifa_eur_h` | `null` | Tu tarifa en €/h. Sin ella el resumen no da coste |
| `horas_por_dia` | `null` | Tus horas por día. Sin ellas no da plazo |
| `horas_por_revision`, `equipos_proyecto`, `revisiones_por_equipo` | Las del enunciado del reto (2–4 h, 300–500 equipos, 3–5 revisiones) | Pon las tuyas y cambia `fuente_horas`, que cita el reto |
| `distancia_plataforma_mm`, `umbral_peso_civil_pct` | 1000 mm, 5 % | Umbrales para avisar a estructuras y civil |

También son tuyos `palabras_instrumento` (siglas que marcan una boquilla de instrumento) y los puntos y entregables
de cada regla. Sube `version` al cambiarlo. Las tolerancias del diff (cuándo un cambio cuenta) están en
`tolerancias.yaml`, en la misma carpeta.

### 10. Requisitos IDS propios (G09)

G09 valida cada IFC con [`g09_ids/ga2model.ids`](../src/vellum/fase05_validacion_ifc/g09_ids/ga2model.ids): identidad,
datos de diseño, boquillas con marca, tamaño y clase, puertos y trazabilidad, en los psets `GA2M_*` que escribe el
motor IFC. Si el fichero existe se usa tal cual; si no, se genera con `build_ids()` del mismo módulo.

- Para añadir requisitos de tu empresa, edita ese IDS (o `build_ids()` y regenera con `write_ids()`).
- Pruébalo antes con un IFC: `python -m vellum ficheros validate X.ifc --html ids.html`.
- Un IFC que falla G09 queda en `DRAFT` y **no se publica**. Si pides un pset que Vellum no escribe, no se publicará
  nada: añadir psets al IFC es código (`fase04_motor_ifc`).
- Para revalidar lo ya compilado: `python -m vellum ifc run --all`.

### 11. IFC de referencia para G11

G11 compara la malla de cada IFC con un IFC de referencia del mismo equipo: el documento `REFERENCE_MODEL` más
reciente de ese `equipment_id`.

- Por lotes: un fichero `<TAG>.ifc` con el mismo TAG que los PDF (`ingesta upload`; si pasa de
  `VELLUM_STORAGE_MAX_MB` se sube como `.ifcZIP`).
- Desde la web: **Subir plano**, tipo modelo 3D de referencia (solo `.ifc`).

Sin referencia, G11 queda `SKIPPED_REFERENCE_UNAVAILABLE` y no impide publicar. Con referencia, una nota de fidelidad
por debajo de 60 bloquea la publicación. Cuando llega una referencia nueva, el tramo IFC vuelve a validar contra ella
([fase 05](fases/05-validacion-ifc.md#g11)).

### 12. Datum

Tras desplegar la API, carga sus herramientas y guías en `datum_tools`:

```bash
python -m vellum datum publicar --ver     # qué cambiaría
python -m vellum datum publicar
python -m vellum datum catalogo           # lo que queda activo
```

Datum reconoce los TAG comparándolos con los que hay en la base, así que no depende de su formato. Los ejemplos de
las guías (`fase06_revision/datum/guias/*.md`) citan TAGs del reto: puedes cambiarlos por los tuyos y volver a
publicar. Modelo y coste: [modelos](modelos.md).

### 13. Clientes y proveedores

`clients` (`name`, `role` `CLIENT` · `SUPPLIER` · `BOTH`, `email_domains`, `crm_system`, `crm_external_id`) y
`client_contacts` (`client_id`, `email`) están en el esquema
([`20261129150000_crm_correo.sql`](../supabase/migrations/20261129150000_crm_correo.sql)), igual que
`documents.client_id` y `supplier_id`. **Ningún código las lee ni las escribe todavía**: la clasificación no
reconoce cliente ni proveedor por el cajetín ni por el remitente. Rellenarlas no cambia nada hoy
([hoja de ruta](hoja-de-ruta.md#integraciones)).

## Alcance

Antes de cargar planos, comprueba que encajan en lo que Vellum cubre:

- **Recipientes**: verticales, horizontales, columnas y tanques de fondo plano. Bombas y compresores se clasifican,
  pero se detienen en la extracción ([hoja de ruta](hoja-de-ruta.md)).
- **Idiomas**: inglés, español, alemán y neerlandés en las reglas; OCR con Tesseract en inglés y español.
- **Unidades**: no se configuran. El preprocesado detecta el formato de número y la clasificación el sistema de
  unidades (`METRIC`, `IMPERIAL`, `MIXED`) por las cotas.

## Lista de comprobación tras el setup

- [ ] Hay al menos un ADMIN (`python -m vellum ingesta users --list`).
- [ ] Tus ficheros siguen `GAD_<TAG>` / `HDM_<TAG>` / `VESOR_<TAG>` / `ESTRUCTURA_<TAG>` [`_revN`] `.pdf` y
      `<TAG>.ifc`, o los subes desde la web indicando TAG y tipo.
- [ ] Cada TAG se escribe igual en todos sus ficheros, solo con letras, números y guiones.
- [ ] Decidido dónde va la carga por lotes: `datos_reto/` (visible para todos, revisiones agrupadas por nombre) u otra
      carpeta con `--owner` (privada, revisiones con `link` o `add-revision`).
- [ ] Probado con unos pocos equipos: `python -m vellum ingesta status` y `python -m vellum ingesta review --list`;
      ningún documento importante sin TAG y las clases correctas.
- [ ] Si tu letra de tipología no es la del reto: corregidos en `review` los equipos dudosos (o cambiado
      `TAG_LETTER_CLASS`).
- [ ] Revisados los obligatorios faltantes (`python -m vellum extraccion status`): si siempre falta lo mismo, añadidos
      los términos a `vocabulario.yaml`, subida `version`, reconstruido el worker y lanzado `extraccion run --all`.
- [ ] Reglas de proyecto en `inference_rules` (si hay especificación) y `inferencia run --proyecto … --reprocess`.
- [ ] `tarifa_eur_h`, `horas_por_dia` y las horas del reto sustituidas en `reglas_impacto.yaml`.
- [ ] IFC de referencia subidos para los equipos que los tengan.
- [ ] Con Datum: `python -m vellum datum publicar`.
- [ ] Los cambios por SQL, guardados como migración propia.
