-- =====================================================================================
-- Vellum · datum: catálogo de herramientas y conversaciones del asistente
-- =====================================================================================
-- Las dos tablas de Datum (fase 06), el asistente que consulta los planos y propone cambios:
--   datum_tools      herramientas (kind = tool) y guías (kind = skill) que ve el modelo, en un orden fijo
--   datum_sessions   cada conversación con su transcripción, sus tokens y su coste
--
-- Vienen de ops.chat_tools y ops.chat_sessions de hack-tc03 (migración 0501), con estos cambios:
--   · Sin embedding ni embedded_hash: eran de un modelo de Databricks y el chat nunca los usó para elegir guía;
--     search_skills busca por palabras en la descripción y los ejemplos.
--   · Sin handler: todas las herramientas son funciones Python de Datum (target es su nombre en el registro). Las
--     funciones SQL de Unity Catalog no tienen equivalente y ninguna fila las usaba.
--   · El dueño de una conversación es su usuario de Supabase Auth (user_id), no su correo, y messages es un jsonb
--     con la lista de mensajes en vez de ARRAY<STRING>.
--
-- La fuente de verdad del catálogo es el código (vellum.fase06_revision.datum) y sus guías en Markdown: la tabla se
-- rellena con «python -m vellum datum publicar», que añade lo nuevo, actualiza lo que cambió y desactiva lo que ya no
-- está en el código. Una herramienta se quita sin desplegar poniendo enabled = false: publicar no lo deshace.
--
-- Acceso: escribe solo la API de Datum con la clave secreta. Con sesión, la web lee el catálogo activo y sus propias
-- conversaciones; anon no ve nada.
-- =====================================================================================

-- ---------------------------------------------------------------- datum_tools
create table if not exists public.datum_tools (
  name          text not null,
  kind          text not null,
  description   text not null,
  input_schema  jsonb,
  target        text,
  skill         text,
  read_only     boolean not null default true,
  enabled       boolean not null default true,
  position      integer not null,
  body          text,
  triggers      text[] not null default '{}',
  examples      text[] not null default '{}',
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  constraint pk_datum_tools primary key (name),
  constraint ck_datum_tools_name check (name ~ '^[a-z0-9_]+$'),
  constraint ck_datum_tools_kind check (kind in ('tool', 'skill')),
  constraint ck_datum_tools_forma check (
    (kind = 'tool' and input_schema is not null and target is not null and body is null)
    or (kind = 'skill' and body is not null and input_schema is null and target is null and skill is null)),
  constraint fk_datum_tools_skill foreign key (skill) references public.datum_tools (name) deferrable initially deferred
);
create index if not exists ix_datum_tools_skill on public.datum_tools (skill);

comment on table public.datum_tools is 'Datum · 1 fila = una herramienta o una guía (skill) del asistente. El orden (position) es fijo: forma parte del prefijo que se cachea';
comment on column public.datum_tools.name is 'Nombre que ve el modelo: minúsculas, dígitos y _ (consultar_campo, boquillas)';
comment on column public.datum_tools.kind is 'tool · skill';
comment on column public.datum_tools.description is 'Lo que lee el modelo: cuándo usarla (tool) o de qué trata (skill). En español';
comment on column public.datum_tools.input_schema is 'tool: JSON Schema (type object) de los argumentos, plano y sin objetos anidados. Nulo en una skill';
comment on column public.datum_tools.target is 'tool: función de Datum que la ejecuta (consulta.consultar_campo, chat.load_skill). Nulo en una skill';
comment on column public.datum_tools.skill is 'tool: guía de la que cuelga → datum_tools. Si el modelo la usa sin la guía delante, la guía llega con el resultado';
comment on column public.datum_tools.read_only is 'tool: true si no escribe nada. Una que escribe no corre sin la guía de su skill delante ni sin el permiso del botón';
comment on column public.datum_tools.enabled is 'false la quita del catálogo sin borrar la fila';
comment on column public.datum_tools.position is 'Orden en el catálogo y en la lista de guías';
comment on column public.datum_tools.body is 'skill: la guía, en Markdown y en español. Nulo en una tool';
comment on column public.datum_tools.triggers is 'skill: disparadores deterministas (pantalla = el usuario tiene un plano abierto en la web)';
comment on column public.datum_tools.examples is 'skill: frases que diría el usuario; search_skills las usa para proponer la guía';
comment on column public.datum_tools.created_at is 'Cuándo se publicó por primera vez';
comment on column public.datum_tools.updated_at is 'Última publicación que la cambió';

-- ---------------------------------------------------------------- datum_sessions
create table if not exists public.datum_sessions (
  session_id    uuid not null default gen_random_uuid(),
  user_id       uuid not null,
  tag           text,
  title         text,
  model         text,
  messages      jsonb not null default '[]'::jsonb,
  tokens_in     bigint not null default 0,
  tokens_out    bigint not null default 0,
  cost_usd      numeric(12,6) not null default 0,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  constraint pk_datum_sessions primary key (session_id),
  constraint ck_datum_sessions_messages check (jsonb_typeof(messages) = 'array'),
  constraint fk_datum_sessions_user_id foreign key (user_id) references auth.users (id) on delete cascade
);
create index if not exists ix_datum_sessions_user_updated on public.datum_sessions (user_id, updated_at desc);

comment on table public.datum_sessions is 'Datum · 1 fila = una conversación con el asistente, con su transcripción. Solo la lee su dueño';
comment on column public.datum_sessions.session_id is 'Id de la conversación';
comment on column public.datum_sessions.user_id is 'Dueño → auth.users. Solo él la lee y le añade mensajes';
comment on column public.datum_sessions.tag is 'Equipo que tenía abierto en la web al empezar, si había';
comment on column public.datum_sessions.title is 'Primeras palabras del primer mensaje';
comment on column public.datum_sessions.model is 'Modelo de la última vuelta';
comment on column public.datum_sessions.messages is 'Transcripción: lista de mensajes {role, content (los bloques de la API tal cual), at y, en las respuestas, model, tokens_in, tokens_out, cost_usd}. Solo crece';
comment on column public.datum_sessions.tokens_in is 'Suma de tokens de entrada de todas las vueltas';
comment on column public.datum_sessions.tokens_out is 'Suma de tokens de salida (razonamiento incluido)';
comment on column public.datum_sessions.cost_usd is 'Coste estimado con la tarifa pública de cada modelo. Nunca cero si hubo tokens';
comment on column public.datum_sessions.created_at is 'Primer mensaje';
comment on column public.datum_sessions.updated_at is 'Último mensaje: ordena la lista de conversaciones';

-- ---------------------------------------------------------------- acceso
alter table public.datum_tools enable row level security;
alter table public.datum_sessions enable row level security;
revoke all on public.datum_tools, public.datum_sessions from anon, authenticated;
grant all on public.datum_tools, public.datum_sessions to service_role;

grant select on public.datum_tools to authenticated;
drop policy if exists "datum: catálogo activo" on public.datum_tools;
create policy "datum: catálogo activo" on public.datum_tools for select to authenticated using (enabled);

grant select on public.datum_sessions to authenticated;
drop policy if exists "datum: mis conversaciones" on public.datum_sessions;
create policy "datum: mis conversaciones" on public.datum_sessions for select to authenticated
  using (user_id = (select auth.uid()));
