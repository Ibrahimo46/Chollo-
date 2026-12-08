import os
import re
import html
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
POST_TYPE = os.environ.get("POST_TYPE", "gainers3")  # gainers3 | losers3 | trending3 | digest | swap | compare | alert | tip
SLOT = os.environ.get("POST_SLOT", "apertura")

CARD_IMAGE_PATH = "chollo_card.png"

# --- Comparador de swaps (usa /quotes de Cholloswap en Railway) ---
API_URL = os.environ.get("API_URL", "").rstrip("/")
MINI_APP_URL = os.environ.get("MINI_APP_URL", "").rstrip("/")   # ej: https://t.me/ChollooOficial_bot/app
MIN_PLATFORMS = int(os.environ.get("MIN_PLATFORMS", "3"))
MIN_DIFF_PCT = float(os.environ.get("MIN_DIFF_PCT", "1"))
# formato: desde:hasta:cantidad  (la moneda puede llevar red: usdt:trx)
COMPARE_PAIRS = [
    x.strip().split(":") for x in
    os.environ.get("COMPARE_PAIRS", "btc:eth:0.01,eth:usdt:0.5,sol:usdt:5,ltc:btc:2").split(",")
    if x.strip()
]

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


def send_to_telegram(text, image_path=None, buttons=None, silent=False):
    if not BOT_TOKEN:
        print("Error: BOT_TOKEN no está configurado.")
        return
    if not image_path or not os.path.isfile(image_path):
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
        with open(image_path, "rb") as img_file:
            r = requests.post(url, data=data, files={"photo": img_file}, timeout=45)
        if r.status_code == 200:
            print("Publicado con foto.")
            return
        print(f"Error con foto: {r.text}")
    except Exception as e:
        print(f"Error con foto: {e}")

    send_text(text, buttons, silent)


# ---------- Datos CoinGecko ----------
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
            "vs_currency": "eur",
            "order": "market_cap_desc",
            "per_page": 100,
            "page": 1,
            "sparkline": "true",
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


# ---------- Formateo ----------
def esc(x):
    return html.escape(str(x))


def tag(symbol):
    return "#" + re.sub(r"[^A-Za-z0-9_]", "", symbol.upper())


def pct(v):
    if v is None:
        return "0.00%"
    return f"{v:+.2f}%"


def price_eur(p):
    if p is None:
        return "—"
    if p >= 1000:
        return f"{p:,.2f} €"
    if p >= 1:
        return f"{p:.2f} €"
    return f"{p:.4f}".rstrip("0").rstrip(".") + " €"


def compact_eur(n):
    if n is None:
        return "—"
    for limit, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= limit:
            return f"{n / limit:.2f}{suffix} €"
    return f"{n:,.0f} €"


# ---------- Generador de Tarjeta Visual Chollo ----------
def build_sparkline_svg(prices, is_positive):
    color = "#16a34a" if is_positive else "#dc2626"
    fill_id = "gradPos" if is_positive else "gradNeg"
    if not prices or len(prices) < 2:
        pts = "0,35 50,32 100,36 150,30 200,34"
    else:
        sample = prices[-30:]
        mn, mx = min(sample), max(sample)
        span = (mx - mn) or 1e-9
        coords = []
        for idx, val in enumerate(sample):
            x = round((idx / (len(sample) - 1)) * 200, 1)
            y = round(48 - ((val - mn) / span) * 38, 1)
            coords.append(f"{x},{y}")
        pts = " ".join(coords)

    return f"""
    <svg viewBox="0 0 200 56" class="spark">
      <defs>
        <linearGradient id="{fill_id}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="{color}" stop-opacity="0.18"/>
          <stop offset="100%" stop-color="{color}" stop-opacity="0.0"/>
        </linearGradient>
      </defs>
      <polygon points="0,56 {pts} 200,56" fill="url(#{fill_id})"/>
      <polyline fill="none" stroke="{color}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" points="{pts}"/>
    </svg>
    """


def render_chollo_card(section_badge, section_title, coins, extra_banner=None, out_path=CARD_IMAGE_PATH):
    """
    يرسم بطاقة موحّدة مطابقة لتصميم Chollo الداكن مع الشعار في القمة
    ويحفظها كصورة عالية الجودة.
    """
    cards_html = []
    for idx, c in enumerate(coins, start=1):
        sym = esc(c["symbol"].upper())
        name = esc(c.get("name", sym))
        chg = c.get("price_change_percentage_24h") or 0.0
        is_pos = chg >= 0
        chg_class = "pos" if is_pos else "neg"
        img_url = esc(c.get("image", ""))
        spark_data = (c.get("sparkline_in_7d") or {}).get("price") or []
        svg = build_sparkline_svg(spark_data, is_pos)

        cards_html.append(f"""
        <div class="coin-card">
          <div class="card-top">
            <div class="coin-id">
              <img src="{img_url}" alt="{sym}" onerror="this.style.display='none'"/>
              <div>
                <div class="sym">{sym}</div>
                <div class="cname">{name}</div>
              </div>
            </div>
            <span class="rank">#{idx}</span>
          </div>
          {svg}
          <div class="price">{price_eur(c.get("current_price"))}</div>
          <div class="chg {chg_class}">{pct(chg)}</div>
        </div>
        """)

    grid_cols = "1fr" if len(coins) == 1 else "repeat(3, 1fr)" if len(coins) == 3 else "repeat(2, 1fr)"
    banner_html = f'<div class="banner">{extra_banner}</div>' if extra_banner else ""

    html_doc = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8"/>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; }}
  body {{
    width: 680px;
    background: #eef2f7;
    color: #0f172a;
    padding: 24px;
  }}
  .wrapper {{
    background: #ffffff;
    border: 1px solid #e2e8f0;
    box-shadow: 0 6px 24px rgba(15, 23, 42, 0.06);
    border-radius: 24px;
    padding: 22px;
  }}
  .header {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding-bottom: 18px;
    border-bottom: 1px solid #e2e8f0;
    margin-bottom: 18px;
  }}
  .brand {{
    display: flex;
    align-items: center;
    gap: 12px;
  }}
  .logo-box {{
    width: 42px;
    height: 42px;
    background: #ef4444;
    border-radius: 12px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 900;
    font-size: 24px;
    color: #ffffff;
    box-shadow: 0 4px 14px rgba(239, 68, 68, 0.25);
  }}
  .brand-name {{
    font-size: 23px;
    font-weight: 800;
    letter-spacing: -0.3px;
  }}
  .pill {{
    background: #f1f5f9;
    color: #475569;
    font-size: 13px;
    font-weight: 600;
    padding: 6px 14px;
    border-radius: 999px;
  }}
  .sec-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 16px;
  }}
  .sec-title {{
    font-size: 18px;
    font-weight: 700;
    color: #0f172a;
  }}
  .sec-sub {{
    font-size: 13px;
    color: #64748b;
    font-weight: 600;
  }}
  .grid {{
    display: grid;
    grid-template-columns: {grid_cols};
    gap: 14px;
  }}
  .coin-card {{
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 18px;
    padding: 16px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .card-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 10px;
  }}
  .coin-id {{
    display: flex;
    align-items: center;
    gap: 9px;
    min-width: 0;
  }}
  .coin-id img {{
    width: 32px;
    height: 32px;
    border-radius: 50%;
    background: #e2e8f0;
  }}
  .sym {{
    font-size: 16px;
    font-weight: 800;
    color: #0f172a;
  }}
  .cname {{
    font-size: 11px;
    color: #94a3b8;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 95px;
  }}
  .rank {{
    font-size: 12px;
    font-weight: 700;
    color: #64748b;
  }}
  .spark {{
    width: 100%;
    height: 54px;
    margin: 6px 0 10px 0;
  }}
  .price {{
    font-size: 18px;
    font-weight: 800;
    color: #0f172a;
    margin-bottom: 4px;
  }}
  .chg {{
    font-size: 14px;
    font-weight: 700;
  }}
  .pos {{ color: #16a34a; }}
  .neg {{ color: #dc2626; }}
  .banner {{
    margin-top: 16px;
    background: #f1f5f9;
    border: 1px solid #e2e8f0;
    border-radius: 14px;
    padding: 12px 16px;
    font-size: 14px;
    color: #334155;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }}
</style>
</head>
<body>
  <div class="wrapper">
    <div class="header">
      <div class="brand">
        <div class="logo-box">C</div>
        <div class="brand-name">Chollo</div>
      </div>
      <div class="pill">Mercados · 24h</div>
    </div>
    <div class="sec-head">
      <div class="sec-title">{section_badge} {esc(section_title)}</div>
      <div class="sec-sub">Datos en tiempo real</div>
    </div>
    <div class="grid">
      {''.join(cards_html)}
    </div>
    {banner_html}
  </div>
</body>
</html>"""

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 680, "height": 520}, device_scale_factor=2)
            page.set_content(html_doc, wait_until="networkidle")
            page.wait_for_timeout(800)
            wrapper = page.locator("body")
            wrapper.screenshot(path=out_path)
            browser.close()
        return out_path if os.path.exists(out_path) else None
    except Exception as e:
        print(f"Error generando tarjeta Chollo: {e}")
        return None


def format_unified_post(badge, title, box_lines, tip_line, hashtags):
    parts = [f"{badge} <b>{esc(title)}</b>"]
    if box_lines:
        parts += ["", "<blockquote>" + "\n".join(box_lines) + "</blockquote>"]
    if tip_line:
        parts += ["", esc(tip_line)]
    parts += ["", hashtags]
    return "\n".join(parts)


# ---------- Tipos de contenido variados ----------
def generate_top3(data, mode="gainers"):
    movers = [c for c in data if c.get("price_change_percentage_24h") is not None]
    if mode == "losers":
        coins = sorted(movers, key=lambda c: c["price_change_percentage_24h"])[:3]
        badge, title = "📉", "Perdedoras 24h"
        tip = "💡 Revisa soporte y liquidez antes de operar en retrocesos."
        ht = "#Perdedoras #Cripto #Chollo"
    elif mode == "trending":
        trending = cg_get("search/trending") or {}
        syms = [c["item"]["symbol"].upper() for c in (trending.get("coins") or [])[:3]]
        coins = [c for c in data if c["symbol"].upper() in syms][:3]
        if len(coins) < 3:
            coins = data[:3]
        badge, title = "🔥", "Tendencia 24h"
        tip = "💡 Las monedas en tendencia suelen tener mayor volatilidad."
        ht = "#Tendencia #Cripto #Chollo"
    else:
        coins = sorted(movers, key=lambda c: c["price_change_percentage_24h"], reverse=True)[:3]
        badge, title = "▲", "Ganadoras 24h"
        tip = "💡 Evita entrar por FOMO tras subidas verticales."
        ht = "#Ganadoras #Cripto #Chollo"

    lines = [
        f"#{i} <b>{esc(c['symbol'].upper())}</b> ({esc(c['name'])}) · <b>{price_eur(c['current_price'])}</b> ({pct(c['price_change_percentage_24h'])})"
        for i, c in enumerate(coins, start=1)
    ]
    img = render_chollo_card(badge, title, coins)
    text = format_unified_post("🚀" if mode == "gainers" else badge, f"Top 3 {title} en Chollo", lines, tip, ht)
    return text, img, None


def generate_digest(data):
    glob = (cg_get("global") or {}).get("data") or {}
    fng = get_fear_greed()
    coins = [c for c in data if c["symbol"] in ("btc", "eth", "sol")][:3]

    box_lines = []
    cap = (glob.get("total_market_cap") or {}).get("eur")
    chg = glob.get("market_cap_change_percentage_24h_usd")
    if cap:
        arrow = "" if chg is None else f" ({'▲' if chg >= 0 else '▼'} {abs(chg):.1f}%)"
        box_lines.append(f"🌍 Mercado global: <b>{compact_eur(cap)}</b>{arrow}")
    if fng:
        box_lines.append(f"📊 Sentimiento: <b>{fng[0]}/100</b> · {esc(fng[1])}")
    for c in coins:
        box_lines.append(f"• <b>{esc(c['symbol'].upper())}</b>: <b>{price_eur(c['current_price'])}</b> ({pct(c['price_change_percentage_24h'])})")

    banner = f"Sentimiento: <b>{fng[0]}/100 ({esc(fng[1])})</b>" if fng else "Resumen del mercado"
    img = render_chollo_card("🏆", "Principales del Mercado", coins, extra_banner=banner)
    text = format_unified_post(
        "📰",
        f"Resumen · {SLOT.capitalize()}",
        box_lines,
        "💡 Consulta gráficos y compara tasas en Chollo antes de moverte.",
        "#Cripto #Bitcoin #Chollo",
    )
    return text, img, None


def generate_swap_post(data):
    coins = [c for c in data if c["symbol"] in ("btc", "eth", "usdt")][:3]
    lines = [
        "🔄 Convierte entre redes y tokens comparando la mejor tasa disponible.",
    ]
    for c in coins:
        lines.append(f"• <b>{esc(c['symbol'].upper())}</b>: <b>{price_eur(c['current_price'])}</b> ({pct(c['price_change_percentage_24h'])})")

    img = render_chollo_card(
        "🔁",
        "Pares & Swap Rápido",
        coins,
        extra_banner="<span>⚡ Tasa flotante o fija</span><span>🔒 Sin custodia</span>",
    )
    text = format_unified_post(
        "🔁",
        "Swap instantáneo en Chollo",
        lines,
        "💡 Verifica siempre la red de destino antes de confirmar tu envío.",
        "#Swap #Cripto #Chollo",
    )
    return text, img, None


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
        f"⏱ Cambio 1h: <b>{pct(h1)}</b>",
        f"⏳ Cambio 24h: <b>{pct(top.get('price_change_percentage_24h'))}</b>",
        f"💰 Precio actual: <b>{price_eur(top['current_price'])}</b>",
    ]
    img = render_chollo_card(
        icon,
        f"Alerta de Volatilidad · {sym}",
        [top],
        extra_banner=f"<span>Movimiento 1h: <b>{pct(h1)}</b></span><span>Rank #{top.get('market_cap_rank', '—')}</span>",
    )
    text = format_unified_post(
        icon,
        f"{esc(sym)} ({top['name']}) {verb} {abs(h1):.2f}% en 1h",
        lines,
        "💡 Revisa liquidez y spread antes de operar movimientos bruscos.",
        f"{tag(sym)} #Cripto #Chollo",
    )
    buttons = keyboard([[chart_button(top["id"]), bot_button()]])
    return text, img, buttons


def fmt_amount(n):
    text = f"{n:.4f}" if n >= 1 else f"{n:.6f}"
    return text.rstrip("0").rstrip(".")


def get_swap_quotes(frm, to, amount):
    if not API_URL:
        print("API_URL no está configurado.")
        return None
    try:
        r = requests.get(f"{API_URL}/quotes", params={"from": frm, "to": to, "amount": amount}, timeout=45)
        return r.json() if r.status_code == 200 else None
    except Exception as e:
        print(f"Error /quotes: {e}")
        return None


def generate_swap_compare(data):
    """Comparación real de tasas entre plataformas. Devuelve None si no vale la pena publicar."""
    if not COMPARE_PAIRS:
        return None
    today = datetime.now(MADRID).date()
    pair = COMPARE_PAIRS[today.toordinal() % len(COMPARE_PAIRS)]
    frm, to, amount = pair[0], pair[1], pair[2]
    q = get_swap_quotes(frm, to, amount)
    if not q:
        return None

    results = sorted(
        [x for x in (q.get("results") or []) if (x.get("amountOut") or 0) > 0],
        key=lambda x: x["amountOut"],
        reverse=True,
    )
    if len(results) < MIN_PLATFORMS:
        print(f"Pocas plataformas ({len(results)}); no se publica.")
        return None
    best, worst = results[0], results[-1]
    diff = (best["amountOut"] - worst["amountOut"]) / worst["amountOut"] * 100
    if diff < MIN_DIFF_PCT:
        print(f"Diferencia {diff:.2f}% < {MIN_DIFF_PCT}%; no se publica.")
        return None

    F, T = frm.upper(), to.upper()
    lines = [f"Cambias <b>{esc(amount)} {esc(F)}</b>", ""]
    for i, x in enumerate(results[:5], start=1):
        lines.append(f"{i}. {esc(x['label'])}: <b>{fmt_amount(x['amountOut'])} {esc(T)}</b>")
    lines += ["", f"Ahorro: <b>{fmt_amount(best['amountOut'] - worst['amountOut'])} {esc(T)}</b>"]

    by_sym = {c["symbol"]: c for c in data}
    coins = [by_sym[s] for s in (frm, to) if s in by_sym]
    img = None
    if coins:
        img = render_chollo_card(
            "🔁",
            f"Mejor tasa {F} → {T}",
            coins,
            extra_banner=f"<span>Mejor: <b>{esc(best['label'])}</b></span><span>+{diff:.2f}% vs la peor</span>",
        )

    text = format_unified_post(
        "🔁",
        f"{F} a {T}: {best['label']} da un {diff:.2f}% más que {worst['label']}",
        lines,
        "💡 Tasas estimadas: cambian cada minuto. Compara antes de cambiar.",
        f"#{re.sub(r'[^A-Za-z0-9_]', '', F)} #{re.sub(r'[^A-Za-z0-9_]', '', T)} #Swap #Chollo",
    )
    buttons = None
    if MINI_APP_URL:
        start = re.sub(r"[^A-Za-z0-9_-]", "-", f"{frm}_{to}_ch")
        buttons = keyboard([[("Comparar ahora", f"{MINI_APP_URL}?startapp={start}")]])
    return text, img, buttons


TIPS = [
    ("Verifica dirección y red", "Las transferencias en blockchain son irreversibles. Confirma siempre la red exacta antes de enviar."),
    ("Comisiones de red (Gas)", "El coste varía según la congestión de cada red. Revisa el importe neto antes de confirmar."),
    ("Not your keys, not your coins", "Mantener tus claves en tu propia cartera te da control directo sobre tus activos."),
    ("Evita operar por FOMO", "Entrar tras una subida fuerte sin plan suele llevar a malas entradas. Define tu estrategia."),
]


def generate_tip(data):
    today = datetime.now(MADRID).date()
    title, body = TIPS[today.toordinal() % len(TIPS)]
    coins = [c for c in data if c["symbol"] in ("btc", "eth", "sol")][:3]
    img = render_chollo_card("💡", "Cripto en 30 segundos", coins, extra_banner=esc(title))
    text = format_unified_post(
        "💡",
        f"30s · {title}",
        [esc(body)],
        "💡 Guarda este apunte y consulta los pares en Chollo.",
        "#Aprende #Cripto #Chollo",
    )
    return text, img, None


# ---------- Main ----------
def main():
    print(f"Tipo de publicación: {POST_TYPE}")
    data = get_market_data()
    if not data or isinstance(data, dict):
        print("Error al obtener datos de CoinGecko.")
        return

    if POST_TYPE == "gainers3":
        text, img, buttons = generate_top3(data, mode="gainers")
    elif POST_TYPE == "losers3":
        text, img, buttons = generate_top3(data, mode="losers")
    elif POST_TYPE == "trending3":
        text, img, buttons = generate_top3(data, mode="trending")
    elif POST_TYPE == "swap":
        text, img, buttons = generate_swap_post(data)
    elif POST_TYPE == "compare":
        res = generate_swap_compare(data)
        if not res:
            print("No hay comparación publicable ahora.")
            return
        text, img, buttons = res
    elif POST_TYPE == "tip":
        text, img, buttons = generate_tip(data)
    elif POST_TYPE == "digest":
        text, img, buttons = generate_digest(data)
    else:
        res = generate_volatility_alert(data)
        if not res:
            print("No hay alerta de volatilidad ahora.")
            return
        text, img, buttons = res

    send_to_telegram(text, img, buttons, silent=(POST_TYPE == "tip"))


if __name__ == "__main__":
    main()
