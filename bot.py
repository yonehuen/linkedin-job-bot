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
import hashlib
from pathlib import Path
from urllib.parse import quote_plus, urlparse, parse_qs

import requests
from bs4 import BeautifulSoup
import schedule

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
    "Red Hat",
    "RHEL",
    "SUSE",
    "SLES",
    "Debian",
    "DevOps Linux",
    "Site Reliability Engineer",
    "SRE",
    "Infrastructure Engineer",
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
    "sre",
    "noC",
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
    "linux",
]

# ---------------------------------------------------------------------------
# Filtros negativos (títulos que NO queremos aunque匹配 el positivo)
# ---------------------------------------------------------------------------
EXCLUDE_KEYWORDS = [
    "windows",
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
]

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


def generate_job_id(title: str, company: str, url: str) -> str:
    """Genera un ID único. Prioriza el job ID real de LinkedIn si está en la URL."""
    # Intentar extraer el ID numérico del job desde la URL
    parsed = urlparse(url)
    parts = parsed.path.rstrip("/").split("/")
    for part in reversed(parts):
        if part.isdigit():
            return f"li_{part}"
    # Fallback: hash
    raw = f"{title.strip().lower()}|{company.strip().lower()}"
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
    """Formatea el mensaje HTML para Telegram con emojis."""
    return (
        f"\U0001F4BC <b>Nueva oferta Linux/Infra</b>\n\n"
        f"\U0001F4E6 <b>Título:</b> {title}\n"
        f"\U0001F3E2 <b>Empresa:</b> {company}\n"
        f"\U0001F4CD <b>Ubicación:</b> {location}\n\n"
        f"\U0001F517 <a href=\"{url}\">Ver y postularse en LinkedIn</a>"
    )


def fetch_jobs_for_keyword(keyword: str, seen: set) -> list:
    """
    Consulta la API pública de LinkedIn Guest para una keyword específica.
    Retorna una lista de diccionarios con la info de cada oferta nueva.
    """
    encoded_kw = quote_plus(keyword)
    base_url = (
        "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
    )
    params = {
        "keywords": encoded_kw,
        "location": "Argentina",
        "f_TPR": "r86400",   # Últimas 24 horas
        "start": 0,
    }

    new_jobs = []

    try:
        resp = requests.get(base_url, headers=HEADERS, params=params, timeout=20)
    except requests.RequestException as e:
        log.error("Error de red para keyword '%s': %s", keyword, e)
        return new_jobs

    # Manejo de rate-limit y baneos
    if resp.status_code == 429:
        wait = random.randint(120, 300)
        log.warning("HTTP 429 (Too Many Requests). Pausando %d segundos...", wait)
        time.sleep(wait)
        return new_jobs
    if resp.status_code == 403:
        wait = random.randint(300, 600)
        log.warning("HTTP 403 (Forbidden). Pausando %d segundos...", wait)
        time.sleep(wait)
        return new_jobs
    if resp.status_code != 200:
        log.warning(
            "HTTP %s para keyword '%s'. Saltando.", resp.status_code, keyword
        )
        return new_jobs

    soup = BeautifulSoup(resp.text, "lxml")
    cards = soup.find_all("li")

    if not cards:
        log.info("Sin resultados para keyword '%s'.", keyword)
        return new_jobs

    log.info("Keyword '%s': %d candidatos encontrados.", keyword, len(cards))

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

            job_id = generate_job_id(title, company, url)

            # Filtro negativo
            if is_excluded(title):
                log.debug("Descartado (filtro): %s", title)
                continue

            # Anti-duplicados
            if job_id in seen:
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
        except Exception as e:
            log.debug("Error parseando card: %s", e)
            continue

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


# ---------------------------------------------------------------------------
# Scheduler con jitter
# ---------------------------------------------------------------------------

def schedule_with_jitter() -> None:
    """
    Ejecuta run_search_cycle a las 09:00 y 18:00 (hora Argentina)
    con un jitter aleatorio de 0 a 5 minutos.
    """
    now_seconds = time.time()
    hour = int(time.strftime("%H"))

    # Calcular cuándo corre (próxima ejecución programada)
    target_hour = 9 if hour < 9 else 18 if hour < 18 else 9
    if hour >= 18:
        target_hour = 9  # mañana

    jitter = random.randint(0, 300)  # 0-5 minutos en segundos
    log.info(
        "Próxima ejecución programada a las %02d:00 con jitter de %d seg (~%d min).",
        target_hour,
        jitter,
        jitter // 60,
    )
    return target_hour, jitter


def start_scheduler() -> None:
    """Configura el scheduler con schedule y jitter."""
    log.info("Iniciando scheduler...")

    # Programar a las 09:00 y 18:00
    schedule.every().day.at("09:00").do(run_search_cycle)
    schedule.every().day.at("18:00").do(run_search_cycle)

    # Ejecutar inmediatamente al inicio
    log.info("Ejecución inicial inmediata...")
    run_search_cycle()

    while True:
        schedule.run_pending()
        time.sleep(30)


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
