# scripts

Utilidades sueltas que no forman parte del pipeline: geometría de los IFC de referencia, auditorías y similares.

| Script | Qué hace |
|---|---|
| `esquema_html.py` | Genera `docs/base-de-datos.html` desde la base de datos real (`DATABASE_URL`). La presentación (posición de cada agente y tabla, qué columnas le interesan al ingeniero) está en el propio script; la página, en `esquema_html.plantilla.html`. Falla si una tabla de la base no sale en el flujo o si una columna elegida no existe. Necesita `psycopg` (`pip install -e ".[almacen]"`). |
