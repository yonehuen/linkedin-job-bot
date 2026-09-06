#!/usr/bin/env python3
"""
LinkedIn Job Scraper Bot - Linux SysAdmin / Infraestructura
Busca empleos en Argentina/Remoto y notifica por Telegram.
"""

import os
import sys
import time
import random
import logging
import signal
import html
import hashlib
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Configuración de logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("linkedin-bot")

# ---------------------------------------------------------------------------
# Variables de entorno
# ---------------------------------------------------------------------------
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_IDS = [cid.strip() for cid in os.environ.get("TELEGRAM_CHAT_ID", "").split(",") if cid.strip()]
DATA_DIR = Path(os.environ.get("DATA_DIR", "/app/data"))
SEEN_FILE = DATA_DIR / "seen_jobs.txt"
# Jitter aleatorio por corrida (0 a JITTER_MAX_MINUTES minutos) y tope de
# ofertas recordadas en seen_jobs.txt (poda automática).
JITTER_MAX_MINUTES = int(os.environ.get("JITTER_MAX_MINUTES", "5"))
MAX_SEEN_JOBS = int(os.environ.get("MAX_SEEN_JOBS", "2000"))
# Completitud de búsqueda: páginas por keyword, rango temporal y modalidad.
# F_WT_MODE: 1=remoto, 2=presencial, 3=híbrido (combinables con comas); vacío = sin filtro.
SEARCH_PAGE_SIZE = 10
MAX_PAGES_KEYWORD = int(os.environ.get("MAX_PAGES_KEYWORD", "3"))
F_TPR_RANGE = os.environ.get("F_TPR_RANGE", "r86400")  # r86400=24h | r604800=7d
F_WT_MODE = os.environ.get("F_WT_MODE", "").strip()

if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_IDS:
    log.error("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en variables de entorno.")
    sys.exit(1)

DATA_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Keywords de búsqueda (itera sobre cada una)
# ---------------------------------------------------------------------------
KEYWORDS = [
    "Linux SysAdmin",
    "Administrador Linux",
    "Administrador de Sistemas",
    "Red Hat",
    "RHEL",
    "SUSE",
    "SLES",
    "Debian",
    "DevOps",
    "DevOps Linux",
    "Site Reliability Engineer",
    "SRE",
    "Infrastructure Engineer",
    "Unix",
    "Unix Administrator",
    "Cloud Engineer",
    "Ingeniero Cloud",
    "Network Engineer",
    "Administrador de Redes",
]

# ---------------------------------------------------------------------------
# Filtros positivos: el título DEBE contener al menos uno de estos términos
# para considerarse relevante (case-insensitive).
# ---------------------------------------------------------------------------
REQUIRE_KEYWORDS = [
    "linux",
    "sysadmin",
    "sre",
    "devops",
    "infrastructure",
    "infraestructura",
    "cloud",
    "aws",
    "azure",
    "gcp",
    "red hat",
    "rhel",
    "suse",
    "sles",
    "debian",
    "ubuntu",
    "centos",
    "unix",
    "ansible",
    "docker",
    "kubernetes",
    "k8s",
    "terraform",
    "jenkins",
    "ci/cd",
    "gitlab",
    "grafana",
    "prometheus",
    "nagios",
    "zabbix",
    "network",
    "redes",
    "servidor",
    "server",
    "site reliability",
    "platform engineer",
    "noc",
    "datacenter",
    "data center",
    "shell",
    "bash",
    "python",
    "monitoring",
    "monitoreo",
    "virtualización",
    "virtualization",
    "vmware",
    "openstack",
    "firewall",
    "dns",
    "administrador",
    "administración",
    "administrator",
]

# ---------------------------------------------------------------------------
# Filtros negativos (títulos que NO queremos aunque匹配 el positivo)
# ---------------------------------------------------------------------------
EXCLUDE_KEYWORDS = [
    "soporte técnico",
    "help desk",
    "service desk",
    "call center",
    "telemarketing",
    "ventas",
    "comercial",
    "junior sin experiencia",
    "cajero",
    "cajera",
    "atendente",
    "atención al cliente",
    "auxiliar",
    "sub gerente",
    "store manager",
    "cuentas a pagar",
    "cuentas a cobrar",
    "transporte",
    "logística",
    "logistica",
    " RRHH ",
    "recursos humanos",
    "selección",
    "seleccion",
    "reclutamiento",
    "marketing",
    "community manager",
    "content manager",
    "analista de negocios",
    "business analyst",
    "project manager",
    "scrum master",
    "product owner",
    "abogado",
    "legal",
    "contable",
    "contador",
    "accounting",
    "finance",
    "finanzas",
    "compras",
    "purchasing",
    "quality",
    "calidad",
    "manufactura",
    "fabrica",
    "fábrica",
    "operador",
    "operario",
    "operador de maquina",
    "embalaje",
    "deposito",
    "almacén",
    "almacen",
    "limpieza",
    "security guard",
    "guardia de seguridad",
    "vendedor",
    "vendedora",
    "representante de ventas",
    # Puestos 100% database (DBA / base de datos)
    "database",
    "dba",
    "sql",
    "mysql",
    "postgres",
    "postgresql",
    "oracle",
    "mssql",
    "sqlserver",
    "mongodb",
    "nosql",
    "base de datos",
    "bases de datos",
]

# ---------------------------------------------------------------------------
# Horarios de corrida diaria (hora Argentina) con jitter aleatorio
# ---------------------------------------------------------------------------
CRON_TIMES = ["09:00", "18:00"]

# ---------------------------------------------------------------------------
# Headers HTTP realistas
# ---------------------------------------------------------------------------
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Referer": "https://www.linkedin.com/jobs/search/",
}

# ---------------------------------------------------------------------------
# Funciones auxiliares
# ---------------------------------------------------------------------------

def load_seen_jobs() -> set:
    """Carga los IDs de ofertas ya procesadas desde el archivo persistente."""
    if not SEEN_FILE.exists():
        return set()
    return set(SEEN_FILE.read_text().strip().splitlines())


def save_seen_job(job_id: str) -> None:
    """Guarda un ID de oferta procesada en el archivo persistente."""
    with open(SEEN_FILE, "a") as f:
        f.write(job_id + "\n")


def prune_seen_file() -> None:
    """Deduplica seen_jobs.txt y lo limita a las últimas MAX_SEEN_JOBS entradas."""
    if not SEEN_FILE.exists():
        return
    lines = SEEN_FILE.read_text().splitlines()
    unique = []
    present = set()
    for line in reversed(lines):
        if line and line not in present:
            unique.append(line)
            present.add(line)
    unique.reverse()
    if len(unique) > MAX_SEEN_JOBS:
        unique = unique[-MAX_SEEN_JOBS:]
    content = "\n".join(unique)
    SEEN_FILE.write_text(content + ("\n" if content else ""))


def generate_job_id(title: str, company: str, location: str, url: str) -> str:
    """Genera un ID único. Prioriza el job ID real de LinkedIn si está en la URL."""
    # Intentar extraer el ID numérico del job desde la URL
    parsed = urlparse(url)
    parts = parsed.path.rstrip("/").split("/")
    for part in reversed(parts):
        if part.isdigit():
            return f"li_{part}"
    # Fallback: hash de título + empresa + ubicación (la URL de tracking varía
    # entre corridas y duplicaría la misma oferta).
    raw = f"{title.strip().lower()}|{company.strip().lower()}|{location.strip().lower()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def is_excluded(title: str) -> bool:
    """Verifica si el título debe ser descartado (positivo o negativo)."""
    title_lower = title.lower()
    # Descartar si contiene palabra negativa
    if any(kw in title_lower for kw in EXCLUDE_KEYWORDS):
        return True
    # Descartar si NO contiene ninguna palabra positiva
    if not any(kw in title_lower for kw in REQUIRE_KEYWORDS):
        return True
    return False


def clean_linkedin_url(url: str) -> str:
    """Limpia la URL de tracking y parámetros innecesarios de LinkedIn."""
    parsed = urlparse(url)
    clean = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    # Extraer el ID real del trackParam si existe
    qs = parse_qs(parsed.query)
    if "currentJobId" in qs:
        clean = f"https://www.linkedin.com/jobs/view/{qs['currentJobId'][0]}"
    return clean


def telegram_send(text: str) -> bool:
    """Envía un mensaje HTML a todos los chats de Telegram configurados."""
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    all_ok = True
    for chat_id in TELEGRAM_CHAT_IDS:
        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        try:
            resp = requests.post(url, json=payload, timeout=15)
            if resp.status_code != 200:
                log.warning("Telegram API respondió %s para chat %s: %s", resp.status_code, chat_id, resp.text)
                all_ok = False
        except requests.RequestException as e:
            log.error("Error al enviar Telegram a %s: %s", chat_id, e)
            all_ok = False
    return all_ok


def format_job_message(title: str, company: str, location: str, url: str) -> str:
    """Formatea el mensaje HTML para Telegram con emojis (campos escapados)."""
    safe_title = html.escape(title)
    safe_company = html.escape(company)
    safe_location = html.escape(location)
    safe_url = html.escape(url, quote=True)
    return (
        f"\U0001F4BC <b>Nueva oferta Linux/Infra</b>\n\n"
        f"\U0001F4E6 <b>Título:</b> {safe_title}\n"
        f"\U0001F3E2 <b>Empresa:</b> {safe_company}\n"
        f"\U0001F4CD <b>Ubicación:</b> {safe_location}\n\n"
        f"\U0001F517 <a href=\"{safe_url}\">Ver y postularse en LinkedIn</a>"
    )


def fetch_jobs_for_keyword(keyword: str, seen: set) -> list:
    """
    Consulta la API pública de LinkedIn Guest para una keyword específica,
    paginando hasta MAX_PAGES_KEYWORD páginas (~10 ofertas por página).
    Retorna una lista de diccionarios con la info de cada oferta nueva.
    """
    base_url = (
        "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
    )
    params = {
        "keywords": keyword,
        "location": "Argentina",
        "f_TPR": F_TPR_RANGE,  # r86400 = últimas 24 horas
        "start": 0,
    }
    if F_WT_MODE:
        params["f_WT"] = F_WT_MODE

    new_jobs = []
    local_seen = set()
    page = 0
    pages_fetched = 0
    total_cards = 0

    while page < MAX_PAGES_KEYWORD:
        pages_fetched += 1
        params["start"] = page * SEARCH_PAGE_SIZE

        try:
            resp = requests.get(
                base_url, headers=HEADERS, params=params, timeout=20
            )
        except requests.RequestException as e:
            log.error(
                "Error de red para keyword '%s' (página %d): %s",
                keyword, page + 1, e,
            )
            break

        # Manejo de rate-limit y baneos
        if resp.status_code == 429:
            wait = random.randint(120, 300)
            log.warning(
                "HTTP 429 (Too Many Requests). Pausando %d segundos...", wait
            )
            time.sleep(wait)
            break
        if resp.status_code == 403:
            wait = random.randint(300, 600)
            log.warning(
                "HTTP 403 (Forbidden). Pausando %d segundos...", wait
            )
            time.sleep(wait)
            break
        if resp.status_code != 200:
            log.warning(
                "HTTP %s para keyword '%s' (página %d). Saltando.",
                resp.status_code, keyword, page + 1,
            )
            break

        soup = BeautifulSoup(resp.text, "lxml")
        cards = soup.find_all("li")

        if not cards:
            log.info(
                "Sin resultados para keyword '%s' (página %d).",
                keyword, page + 1,
            )
            break

        total_cards += len(cards)

        for card in cards:
            try:
                title_tag = card.select_one(".base-search-card__title")
                company_tag = card.select_one(".base-search-card__subtitle")
                location_tag = card.select_one(".job-search-card__location")
                link_tag = card.select_one("a.base-card__full-link")

                if not title_tag or not link_tag:
                    continue

                title = title_tag.get_text(strip=True)
                company = company_tag.get_text(strip=True) if company_tag else "N/D"
                location = location_tag.get_text(strip=True) if location_tag else "N/D"
                url = clean_linkedin_url(link_tag.get("href", ""))

                job_id = generate_job_id(title, company, location, url)

                # Filtro negativo
                if is_excluded(title):
                    log.debug("Descartado (filtro): %s", title)
                    continue

                # Anti-duplicados (globales o de esta keyword, ante páginas solapadas)
                if job_id in seen or job_id in local_seen:
                    log.debug("Ya visto: %s", title)
                    continue

                new_jobs.append(
                    {
                        "id": job_id,
                        "title": title,
                        "company": company,
                        "location": location,
                        "url": url,
                    }
                )
                local_seen.add(job_id)
            except Exception as e:
                log.debug("Error parseando card: %s", e)
                continue

        # Si la página no vino completa, no hay más resultados que pedir
        if len(cards) < SEARCH_PAGE_SIZE:
            break

        page += 1
        # Pausa corta entre páginas de la misma keyword
        time.sleep(random.uniform(2, 5))

    if pages_fetched:
        log.info(
            "Keyword '%s': %d candidatos en %d página(s), %d nuevos.",
            keyword, total_cards, pages_fetched, len(new_jobs),
        )

    return new_jobs


# ---------------------------------------------------------------------------
# Job principal: ciclo completo de scraping + notificación
# ---------------------------------------------------------------------------

def run_search_cycle() -> None:
    """Ejecuta el ciclo completo: iterar keywords, filtrar, notificar."""
    log.info("=" * 60)
    log.info("Iniciando ciclo de búsqueda (%d keywords)...", len(KEYWORDS))
    log.info("=" * 60)

    seen = load_seen_jobs()
    total_notified = 0

    for i, keyword in enumerate(KEYWORDS):
        log.info(
            "[%d/%d] Buscando: '%s'",
            i + 1,
            len(KEYWORDS),
            keyword,
        )

        new_jobs = fetch_jobs_for_keyword(keyword, seen)

        for job in new_jobs:
            msg = format_job_message(
                job["title"], job["company"], job["location"], job["url"]
            )
            if telegram_send(msg):
                log.info("Notificado: %s @ %s", job["title"], job["company"])
                seen.add(job["id"])
                save_seen_job(job["id"])
                total_notified += 1
            else:
                log.warning("Fallo al notificar: %s", job["title"])

            # Pausa entre mensajes de Telegram
            time.sleep(random.uniform(2, 5))

        # Pausa entre keywords para no saturar LinkedIn
        if i < len(KEYWORDS) - 1:
            pause = random.uniform(5, 10)
            log.info("Pausa entre keywords: %.1f segundos...", pause)
            time.sleep(pause)

    log.info(
        "Ciclo finalizado. Total notificaciones enviadas: %d", total_notified
    )

    # Podar el archivo de vistos (dedupe + límite de tamaño)
    prune_seen_file()


# ---------------------------------------------------------------------------
# Scheduler con jitter
# ---------------------------------------------------------------------------

def build_daily_runs(run_date) -> list:
    """Genera los horarios de corrida del día con jitter aleatorio por corrida."""
    runs = []
    for base in CRON_TIMES:
        hour, minute = map(int, base.split(":"))
        jitter = random.randint(0, JITTER_MAX_MINUTES * 60)
        base_dt = datetime.combine(
            run_date, datetime.min.time()
        ).replace(hour=hour, minute=minute, second=0, microsecond=0)
        target = base_dt + timedelta(seconds=jitter)
        runs.append((target, jitter))
    return sorted(runs, key=lambda run: run[0])


def next_run_times(now: datetime) -> list:
    """Próximas corridas futuras: las que falten de hoy o las de mañana."""
    today_runs = build_daily_runs(now.date())
    future = [(t, j) for t, j in today_runs if t > now]
    if future:
        return future
    return build_daily_runs((now + timedelta(days=1)).date())


def start_scheduler() -> None:
    """
    Ejecuta inmediatamente al arrancar y luego a las 09:00 y 18:00 (hora
    Argentina) con un jitter aleatorio de 0 a JITTER_MAX_MINUTES minutos.
    """
    log.info("Iniciando scheduler...")

    # Ejecutar inmediatamente al inicio
    log.info("Ejecución inicial inmediata...")
    run_search_cycle()

    while True:
        now = datetime.now()
        target, jitter = next_run_times(now)[0]
        wait_seconds = int((target - now).total_seconds())
        log.info(
            "Próxima corrida programada: %s (en %d s, jitter +%d s).",
            target.strftime("%Y-%m-%d %H:%M:%S"),
            wait_seconds,
            jitter,
        )
        while datetime.now() < target:
            time.sleep(30)
        run_search_cycle()


# ---------------------------------------------------------------------------
# Manejo de señales para shutdown limpio
# ---------------------------------------------------------------------------

def handle_signal(signum, frame):
    log.info("Señal %d recibida. Saliendo limpiamente...", signum)
    sys.exit(0)


signal.signal(signal.SIGTERM, handle_signal)
signal.signal(signal.SIGINT, handle_signal)

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    log.info("LinkedIn Job Bot - Linux SysAdmin / Infraestructura")
    log.info("Telegram Chat IDs: %s", ", ".join(cid[:6] + "..." for cid in TELEGRAM_CHAT_IDS))
    log.info("Archivo de ofertas vistas: %s", SEEN_FILE)
    start_scheduler()
