# LinkedIn Job Bot - Linux SysAdmin / Infraestructura

Bot que busca ofertas de empleo en LinkedIn (Argentina/Remoto) relacionadas con Linux, SysAdmin, DevOps, SRE e infraestructura, y las notifica por Telegram.

Filtra automáticamente puestos no relevantes (Windows, soporte técnico, call center, etc.) y evita duplicados.

## Requisitos

- Docker + Docker Compose
- Una cuenta de Telegram

## Setup

### 1. Crear bot de Telegram

1. Abrí Telegram y buscá a [@BotFather](https://t.me/BotFather)
2. Mandá `/newbot` y seguí las instrucciones
3. Copiá el **token** que te dé (algo como `123456:ABC-DEF...`)

### 2. Obtener tu Chat ID

1. Abrí Telegram y buscá a [@userinfobot](https://t.me/userinfobot)
2. Mandá `/start`
3. Copiá tu **Chat ID** (un número como `123456789`)

> Si querés notificar a varias personas, separá los IDs con coma en el `.env`.

### 3. Configurar el proyecto

```bash
cp .env.example .env
```

Editar `.env` con los valores obtenidos:

```env
TELEGRAM_BOT_TOKEN=123456:ABC-DEF...
TELEGRAM_CHAT_ID=123456789
```

### 4. Desplegar

```bash
docker compose up -d
```

Verificar que esté corriendo:

```bash
docker compose logs -f
```

El bot ejecuta una búsqueda inmediata al iniciar y luego a las **09:00** y **18:00** (hora Argentina) con jitter aleatorio.

## Personalizar keywords

Para cambiar los términos de búsqueda, editar `bot.py`:

- `KEYWORDS` (línea 48): términos que se buscan en LinkedIn
- `REQUIRE_KEYWORDS` (línea 66): el título DEBE contener al menos uno
- `EXCLUDE_KEYWORDS` (línea 124): títulos que se descartan siempre

## Comandos útiles

```bash
# Ver logs en tiempo real
docker compose logs -f

# Reiniciar
docker compose restart

# Detener
docker compose down

# Reconstruir tras cambios en bot.py
docker compose up -d --build
```

## Estructura

```
linkedin-job-bot/
├── bot.py              # Código principal
├── .env                # Variables de entorno (no commitear)
├── .env.example        # Plantilla
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
└── data/
    └── seen_jobs.txt   # IDs de ofertas ya vistas (persistente)
```

## Notas

- El archivo `data/seen_jobs.txt` persiste las ofertas ya notificadas para evitar duplicados entre reinicios.
- El bot hace scraping de la API pública de LinkedIn (guest). Si recibe HTTP 429/403, espera automáticamente antes de reintentar.
- Los logs se guardan con rotación (10MB x 3 archivos).
