import os
import re
import html
import time
import requests
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright

try:
    from zoneinfo import ZoneInfo
    MADRID = ZoneInfo("Europe/Madrid")
except Exception:
    MADRID = timezone.utc

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@CholloOficial")
CG_API_KEY = os.environ.get("COINGECKO_API_KEY")
APP_URL = os.environ.get("APP_URL")
POST_TYPE = os.environ.get("POST_TYPE", "gainers3")  # digest | gainers3 | losers3 | trending3 | swap | tip | alert
SLOT = os.environ.get("POST_SLOT", "apertura")       # apertura | seguimiento | conversion | cierre

SCREENSHOT_PATH = "chollo_screen.png"

# ---------- Botones (desactivados por ahora) ----------
BOT_URL = "https://t.me/ChollooOficial_bot"
SHOW_COINGECKO_BUTTON = False
SHOW_BOT_BUTTON = False


def keyboard(rows):
    clean = [[b for b in row if b] for row in rows]
    clean = [row for row in clean if row]
    if not clean:
        return None
    return {"inline_keyboard": [[{"text": t, "url": u} for t, u in row] for row in clean]}


def chart_button(coin_id, label="📈 Ver en CoinGecko"):
    if not SHOW_COINGECKO_BUTTON:
        return None
    return (label, f"https://www.coingecko.com/es/monedas/{coin_id}")


def bot_button():
    return ("🛒 Chollos de hoy", BOT_URL) if SHOW_BOT_BUTTON else None


# ---------- Captura de pantalla manteniendo el logo arriba ----------
def filter_page_to_symbols(page, symbols):
    """
    يحافظ دائماً على الهيدر العلوي وشعار Chollo في القمة،
    ويُبقي فقط البطاقات المطابقة للرموز المطلوبة عند تحديدها.
    """
    clean_symbols = [s.strip().upper() for s in (symbols or []) if s and s.strip()]
    if not clean_symbols:
        return

    page.evaluate(
        """(targetSymbols) => {
            const targets = new Set(targetSymbols.map(s => s.toUpperCase()));

            // ضمان بقاء العناصر العلوية التي تحتوي على شعار أو اسم Chollo ظاهرة
            const topElements = Array.from(document.querySelectorAll('header, nav, div, span, img'));
            const protectedNodes = new Set();
            for (const el of topElements) {
                const rect = el.getBoundingClientRect();
                const txt = (el.innerText || '').toUpperCase();
                const alt = (el.getAttribute && (el.getAttribute('alt') || '')).toUpperCase();
                if (rect.top >= 0 && rect.top < 170 && (txt.includes('CHOLLO') || alt.includes('CHOLLO') || el.tagName === 'HEADER')) {
                    let cur = el;
                    while (cur && cur !== document.body) {
                        protectedNodes.add(cur);
                        cur = cur.parentElement;
                    }
                }
            }

            const cardSelectors = [
                '[data-coin]',
                '[data-symbol]',
                '.coin-card',
                '.market-card',
                '.asset-card',
                'article'
            ];

            let cards = [];
            for (const sel of cardSelectors) {
                const found = Array.from(document.querySelectorAll(sel));
                if (found.length >= 2) {
                    cards = found;
                    break;
                }
            }

            if (cards.length === 0) {
                const candidates = Array.from(document.querySelectorAll('div, li, a'));
                cards = candidates.filter(el => {
                    if (protectedNodes.has(el)) return false;
                    const rect = el.getBoundingClientRect();
                    const text = (el.innerText || '').trim();
                    const lines = text.split('\\n').map(l => l.trim()).filter(Boolean);
                    return (
                        rect.top >= 150 &&
                        rect.width >= 90 && rect.width <= 360 &&
                        rect.height >= 75 && rect.height <= 320 &&
                        lines.length >= 2 && lines.length <= 8 &&
                        !el.querySelector('div > div > div > div')
                    );
                });
            }

            if (cards.length === 0) return;

            const matchedParents = new Set(protectedNodes);
            for (const card of cards) {
                if (protectedNodes.has(card)) continue;
                const txt = (card.innerText || '').toUpperCase();
                const words = txt.split(/[^A-Z0-9]+/);
                const isMatch = words.some(w => targets.has(w));
                if (isMatch) {
                    card.style.display = '';
                    let p = card.parentElement;
                    while (p && p !== document.body) {
                        matchedParents.add(p);
                        p = p.parentElement;
                    }
                } else {
                    card.style.display = 'none';
                }
            }

            for (const node of protectedNodes) {
                node.style.display = '';
            }
        }""",
        clean_symbols,
    )


def capture_app_screenshot(url, out_path=SCREENSHOT_PATH, tab_text=None, focus_symbols=None):
    """يفتح التطبيق بنفس النمط الداكن مع شعار Chollo في القمة."""
    if not url:
        return None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 390, "height": 844},
                device_scale_factor=2,
            )
            page = context.new_page()
            page.goto(url, wait_until="networkidle", timeout=45000)

            if tab_text:
                locator = page.get_by_text(tab_text, exact=False).first
                if locator.count() > 0:
                    locator.click()
                    page.wait_for_timeout(1200)

            page.wait_for_timeout(2000)

            if focus_symbols:
                filter_page_to_symbols(page, focus_symbols)
                page.wait_for_timeout(600)

            # إرجاع التمرير للأعلى لضمان ظهور الشعار في قمة اللقطة
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(300)
            page.screenshot(path=out_path, full_page=False)
            browser.close()
        return out_path if os.path.exists(out_path) else None
    except Exception as e:
        print(f"Error al capturar pantalla de la app: {e}")
        return None


# ---------- Telegram ----------
def send_text(text, buttons=None, silent=False):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_notification": silent,
        "link_preview_options": {"is_disabled": True},
    }
    if buttons:
        payload["reply_markup"] = buttons
    r = requests.post(url, json=payload, timeout=30)
    print("Texto enviado." if r.status_code == 200 else f"Error: {r.text}")


def send_to_telegram(text, image_source=None, buttons=None, silent=False):
    """Foto (archivo local o URL) + texto. Si falla la foto, se envía solo el texto."""
    if not BOT_TOKEN:
        print("Error: BOT_TOKEN no está configurado.")
        return
    if not image_source:
        return send_text(text, buttons, silent)

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    data = {
        "chat_id": CHANNEL_ID,
        "caption": text,
        "parse_mode": "HTML",
        "disable_notification": silent,
    }
    if buttons:
        data["reply_markup"] = buttons

    try:
        if os.path.isfile(image_source):
            with open(image_source, "rb") as img_file:
                r = requests.post(url, data=data, files={"photo": img_file}, timeout=45)
        else:
            payload = {**data, "photo": image_source}
            r = requests.post(url, json=payload, timeout=30)

        if r.status_code == 200:
            print("Publicado con foto.")
            return
        print(f"Error con foto: {r.text}")
    except Exception as e:
        print(f"Error con foto: {e}")

    send_text(text, buttons, silent)


# ---------- Datos ----------
def cg_get(path, params=None):
    headers = {"x-cg-demo-api-key": CG_API_KEY} if CG_API_KEY else {}
    try:
        r = requests.get(
            f"https://api.coingecko.com/api/v3/{path}",
            params=params,
            headers=headers,
            timeout=30,
        )
        return r.json() if r.status_code == 200 else None
    except Exception as e:
        print(f"Error CoinGecko ({path}): {e}")
        return None


def get_market_data():
    return cg_get(
        "coins/markets",
        {
            "vs_currency": "usd",
            "order": "market_cap_desc",
            "per_page": 100,
            "page": 1,
            "sparkline": "false",
            "price_change_percentage": "1h,24h",
        },
    )


FNG_ES = {
    "Extreme Fear": "Miedo extremo",
    "Fear": "Miedo",
    "Neutral": "Neutral",
    "Greed": "Codicia",
    "Extreme Greed": "Codicia extrema",
}


def get_fear_greed():
    try:
        r = requests.get("https://api.alternative.me/fng/?limit=1", timeout=20)
        d = r.json()["data"][0]
        return int(d["value"]), FNG_ES.get(d["value_classification"], d["value_classification"])
    except Exception as e:
        print(f"Error Fear & Greed: {e}")
        return None


# ---------- Formato y plantilla unificada ----------
def esc(x):
    return html.escape(str(x))


def tag(symbol):
    return "#" + re.sub(r"[^A-Za-z0-9_]", "", symbol.upper())


def pct(v):
    return f"{v:+.2f}%"


def price(p):
    if p is None:
        return "—"
    if p >= 1:
        return f"${p:,.2f}"
    return "$" + f"{p:.6f}".rstrip("0").rstrip(".")


def compact(n):
    if n is None:
        return "—"
    for limit, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= limit:
            return f"${n / limit:.2f}{suffix}"
    return f"${n:,.0f}"


def format_unified_post(badge, title, box_lines, tip_line, hashtags):
    parts = [f"{badge} <b>{esc(title)}</b>"]
    if box_lines:
        parts += ["", "<blockquote>" + "\n".join(box_lines) + "</blockquote>"]
    if tip_line:
        parts += ["", esc(tip_line)]
    parts += ["", hashtags]
    return "\n".join(parts)


# ---------- Tipos de contenido variados ----------
def generate_top3_list(data, mode="gainers", screenshot=None):
    movers = [c for c in data if c.get("price_change_percentage_24h") is not None]
    if mode == "losers":
        top3 = sorted(movers, key=lambda c: c["price_change_percentage_24h"])[:3]
        badge, title = "📉", "Top 3 Perdedoras (24h)"
        tip = "💡 Revisa soporte y liquidez antes de comprar en caída."
        ht = "#Perdedoras #Cripto #Chollo"
    elif mode == "trending":
        trending = cg_get("search/trending") or {}
        trend_syms = [c["item"]["symbol"].upper() for c in (trending.get("coins") or [])[:3]]
        top3 = [c for c in data if c["symbol"].upper() in trend_syms][:3]
        if not top3:
            top3 = data[:3]
        badge, title = "🔥", "Top 3 Tendencia"
        tip = "💡 El interés alto trae volatilidad; revisa bien el momento."
        ht = "#Tendencia #Cripto #Chollo"
    else:
        top3 = sorted(movers, key=lambda c: c["price_change_percentage_24h"], reverse=True)[:3]
        badge, title = "🚀", "Top 3 Ganadoras (24h)"
        tip = "💡 Evita entradas impulsivas tras subidas fuertes."
        ht = "#Ganadoras #Cripto #Chollo"

    lines = [
        f"#{i} <b>{esc(c['symbol'].upper())}</b> · {price(c['current_price'])} ({pct(c['price_change_percentage_24h'])})"
        for i, c in enumerate(top3, start=1)
    ]
    text = format_unified_post(badge, title, lines, tip, ht)
    symbols = [c["symbol"].upper() for c in top3]
    return text, symbols, None


def generate_swap_post(data):
    btc = next((c for c in data if c["symbol"] == "btc"), None)
    eth = next((c for c in data if c["symbol"] == "eth"), None)
    lines = ["🔄 Compara rutas, comisiones de red y rapidez al convertir."]
    if btc:
        lines.append(f"₿ BTC: <b>{price(btc['current_price'])}</b> ({pct(btc['price_change_percentage_24h'])})")
    if eth:
        lines.append(f"Ξ ETH: <b>{price(eth['current_price'])}</b> ({pct(eth['price_change_percentage_24h'])})")
    text = format_unified_post(
        "🔁",
        "Swap & Conversión en Chollo",
        lines,
        "💡 Confirma siempre la red antes de enviar tus fondos.",
        "#Swap #Cripto #Chollo",
    )
    focus = [s for s in ["BTC", "ETH"] if s]
    return text, focus, None


def generate_digest(data):
    glob = (cg_get("global") or {}).get("data") or {}
    fng = get_fear_greed()
    btc = next((c for c in data if c["symbol"] == "btc"), None)
    eth = next((c for c in data if c["symbol"] == "eth"), None)

    box_lines = []
    cap = (glob.get("total_market_cap") or {}).get("usd")
    chg = glob.get("market_cap_change_percentage_24h_usd")
    if cap:
        arrow = "" if chg is None else f" ({'▲' if chg >= 0 else '▼'} {abs(chg):.1f}%)"
        box_lines.append(f"🌍 Mercado: <b>{compact(cap)}</b>{arrow}")
    if fng:
        box_lines.append(f"📊 Sentimiento: <b>{fng[0]}/100</b> · {esc(fng[1])}")
    if btc:
        box_lines.append(f"₿ BTC: <b>{price(btc['current_price'])}</b> ({pct(btc['price_change_percentage_24h'])})")
    if eth:
        box_lines.append(f"Ξ ETH: <b>{price(eth['current_price'])}</b> ({pct(eth['price_change_percentage_24h'])})")

    text = format_unified_post(
        "📰",
        f"Resumen · {SLOT.capitalize()}",
        box_lines,
        "💡 Revisa precios y spreads antes de operar.",
        "#Cripto #Bitcoin #Chollo",
    )
    return text, ["BTC", "ETH"], None


def generate_volatility_alert(data):
    alerts = [
        c for c in data
        if c.get("price_change_percentage_1h_in_currency")
        and abs(c["price_change_percentage_1h_in_currency"]) >= 4.0
    ]
    if not alerts:
        return None
    top = max(alerts, key=lambda x: abs(x["price_change_percentage_1h_in_currency"]))
    h1 = top["price_change_percentage_1h_in_currency"]
    sym = top["symbol"].upper()
    verb = "sube" if h1 > 0 else "cae"
    icon = "🚀" if h1 > 0 else "📉"
    lines = [
        f"⏱ 1h: <b>{pct(h1)}</b>",
        f"💰 Precio: <b>{price(top['current_price'])}</b>",
    ]
    text = format_unified_post(
        icon,
        f"{esc(sym)} {verb} {abs(h1):.2f}%",
        lines,
        "💡 Revisa liquidez y spread antes de moverte.",
        f"{tag(sym)} #Cripto #Chollo",
    )
    buttons = keyboard([[chart_button(top["id"]), bot_button()]])
    return text, [sym], buttons


# ---------- Main ----------
def main():
    print(f"Tipo de publicación: {POST_TYPE}")

    if POST_TYPE == "swap":
        data = get_market_data() or []
        text, focus_syms, buttons = generate_swap_post(data)
        img = capture_app_screenshot(APP_URL, tab_text="Swap", focus_symbols=focus_syms)
        return send_to_telegram(text, img, buttons, silent=False)

    data = get_market_data()
    if not data or isinstance(data, dict):
        print("Error al obtener datos de CoinGecko.")
        return

    if POST_TYPE == "gainers3":
        text, focus_syms, buttons = generate_top3_list(data, mode="gainers")
        img = capture_app_screenshot(APP_URL, tab_text="Ganadoras", focus_symbols=focus_syms)
        return send_to_telegram(text, img, buttons, silent=False)

    if POST_TYPE == "losers3":
        text, focus_syms, buttons = generate_top3_list(data, mode="losers")
        img = capture_app_screenshot(APP_URL, tab_text="Perdedoras", focus_symbols=focus_syms)
        return send_to_telegram(text, img, buttons, silent=False)

    if POST_TYPE == "trending3":
        text, focus_syms, buttons = generate_top3_list(data, mode="trending")
        img = capture_app_screenshot(APP_URL, tab_text="Tendencia", focus_symbols=focus_syms)
        return send_to_telegram(text, img, buttons, silent=False)

    if POST_TYPE == "digest":
        text, focus_syms, buttons = generate_digest(data)
        img = capture_app_screenshot(APP_URL, tab_text="Mercados", focus_symbols=focus_syms)
        return send_to_telegram(text, img, buttons, silent=False)

    alert_pack = generate_volatility_alert(data)
    if not alert_pack:
        print("No hay alerta de volatilidad ahora.")
        return
    text, focus_syms, buttons = alert_pack
    img = capture_app_screenshot(APP_URL, tab_text="Hot", focus_symbols=focus_syms)
    send_to_telegram(text, img, buttons, silent=False)


if __name__ == "__main__":
    main()
