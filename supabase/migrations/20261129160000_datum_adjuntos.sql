-- =====================================================================================
-- Vellum · Datum: PDF adjuntos al chat
-- =====================================================================================
-- El ingeniero adjunta un PDF en el chat (clip, arrastrar o pegar) para registrarlo como plano o revisión. Mientras
-- no pulsa «Registrar», el fichero espera en el bucket privado `datum`, en `<user_id>/<adjunto_id>/`, junto a su
-- `meta.json` (nombre, tamaño, SHA-256, páginas y el texto del principio, que le sirve al asistente para saber de qué
-- equipo es). Al registrarlo pasa al bucket `documents` por la Edge Function documents-upload, con los permisos del
-- usuario, y se borra de aquí.
--
-- Acceso: ninguna política. Solo la API de Datum (clave secreta) lee y escribe; el navegador sube su fichero con
-- una URL firmada que le da la API para esa clave.
-- =====================================================================================

insert into storage.buckets (id, name, public)
values ('datum', 'datum', false)
on conflict (id) do nothing;
