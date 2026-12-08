# Newsletter Studio

Web App en FastAPI para gestionar y enviar newsletters por lotes respetando límite diario, intervalo mínimo entre tandas, tamaño de lote y franja horaria. Diseñada para correr en **Vercel + Supabase + cron-job.org** (100% gratuito) o en local con **SQLite**.

## Despliegue rápido en local

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
uvicorn app.main:app --reload
```

## Pruebas automatizadas

```bash
pytest -v
```

## Despliegue en la nube (Vercel + Supabase + cron-job.org)

1. Crear proyecto en **Supabase**, ejecutar `supabase_schema.sql` en el **SQL Editor** y crear un bucket público llamado `newsletter-images` en **Storage**.
2. Subir `newsletter-app` a GitHub e importar en **Vercel**.
3. Configurar las variables de entorno de `.env.example` en Vercel (`STORAGE_MODE=supabase`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `SUPABASE_BUCKET`, `ADMIN_PASSWORD`, `CRON_SECRET`, `PUBLIC_BASE_URL`).
4. Crear una tarea en **cron-job.org** cada 5–10 minutos apuntando a:
   `https://TU-APP.vercel.app/api/cron/process?secret=TU_CRON_SECRET`
