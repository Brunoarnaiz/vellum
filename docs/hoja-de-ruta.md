# Hoja de ruta

Lo que Vellum todavía no hace, en un solo sitio. El resto de la documentación describe solo lo que ya funciona.

## Producto

| | |
|---|---|
| **Equipos mecánicos** | Bombas y compresores: leer sus tablas de conexiones (terminal points con coordenadas), una rama de inferencia propia para máquinas (hoy solo hay recipientes) y su plantilla en el motor IFC. Hoy se detienen en la extracción |
| **Contestar las preguntas** | Responder desde la web, con un clic, las preguntas que deja la inferencia: cada respuesta como versión nueva en `modified_extractions` y, si vale para todo el proyecto, como regla propuesta. Hoy el ingeniero fija esos valores desde el chat de Datum |
| **Reglas de proyecto en el worker** | El worker resuelve sin proyecto; las reglas `APPROVED` de `inference_rules` se aplican con `python -m vellum inferencia run --proyecto` |
| **Gates de calidad de datos** | Requisitos de ingeniería por perfil de equipo, versionados, que bloqueen o avisen antes del IFC |
| **Compartir desde la web** | Que el dueño de un plano cambie su visibilidad y lo comparta desde la interfaz (hoy, `python -m vellum ingesta access`) |
| **Banco de medición** | El scoreboard que mide lo mismo que el jurado del reto sobre los planos sintéticos y un banco sintético de revisiones para el delta |

## Integraciones

Las tablas ya están en el esquema (`clients`, `client_contacts`, `mailboxes`, `inbound_emails`); falta el código.

| | |
|---|---|
| **CRM** | Alta de clientes, proveedores, proyectos y equipos desde el CRM de la empresa: webhook genérico, HubSpot, Salesforce y Dynamics 365 |
| **Entrada por correo** | Buzones de Microsoft 365 o Gmail conectados: los planos que llegan adjuntos de remitentes conocidos entran solos |
| **Avisos** | Bandeja de salida de eventos (IFC publicado, revisión con cambios, pregunta para ingeniería) hacia el CRM y el correo (Resend, Microsoft Graph o Gmail) |
| **API para integradores** | API con una clave por empresa para que otros sistemas suban planos y lean modelos |

## Seguridad

| | |
|---|---|
| **TAG de un plano nuevo** | Al abrir un plano nuevo desde la web, comprobar que su TAG no pertenece a un equipo que el usuario no puede ver; hoy daría acceso a ese equipo. Hasta entonces, mantener cerrada el alta libre de usuarios (ver la instalación en el [README](../README.md#3-usuarios)) |
| **Gasto de Datum** | Tope de gasto por usuario y modelos permitidos por rol. Hoy cada usuario elige el modelo en el chat y el coste solo se registra (`datum_sessions.cost_usd`): usa el límite de gasto del proveedor |
| **Storage** | Políticas de lectura con sesión para los buckets `extractions` y `reports` (hoy solo se leen con la clave secreta) |

## Operación y rendimiento

| | |
|---|---|
| **Reextracción tras corregir un equipo** | Corregir la clase o el perfil de un equipo debería volver a encolar su extracción; hoy hay que relanzarla a mano |
| **Publicación con muchos equipos** | El refresco de la publicación relee las versiones de todos los equipos por cada par equipo y revisión: hay que filtrarlo por equipo |
| **Trazas de intentos** | Enlazar cada extracción con el intento del worker que la produjo (`extractions.attempt_id`) |
| **Perfiles** | Rellenar `det_rules_version` y `supported_layouts` en `processing_profiles` |
| **Datum por defecto** | Cambiar el modelo por defecto del código de Haiku a Sonnet (hoy se fija con `VELLUM_DATUM_MODELO=sonnet`; ver [modelos](modelos.md)) |

## Calidad del código

- Partir `fase03_inferencia/resolutor/a_to_em.py`, `em_to_b.py` y `gap_resolver.py`, y `apps/web/src/visor/Visor.tsx`
  y `engine.ts`, en módulos más pequeños.
- El informe de validación marca G08 como fallido cuando lo que falla es el IDS (el estado del artefacto es correcto).
- `ficheros compare` (G11) sale con 0 aunque la comparación falle.
- Docstrings que aún citan la procedencia del código o una cola anterior (`ops.ifc_jobs`).
