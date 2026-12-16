import os
import re
import json
import html
import time
import hashlib
import requests
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright

try:
    from zoneinfo import ZoneInfo
    MADRID = ZoneInfo("Europe/Madrid")
except Exception:
    MADRID = timezone.utc

# ================== الإعدادات الأساسية ==================
BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@CholloOficial")

APP_KEY = os.environ.get("ALIEXPRESS_APP_KEY")
APP_SECRET = os.environ.get("ALIEXPRESS_APP_SECRET")
TRACKING_ID = os.environ.get("TRACKING_ID", "chollo_telegram")

POST_TYPE = os.environ.get("POST_TYPE", "review").strip().lower()
CUSTOM_KEYWORD = os.environ.get("CUSTOM_KEYWORD", "").strip()

POSTED_FILE = "posted.json"
CARD_IMAGE_PATH = "chollo_card.png"

KEYWORDS = [
    "aspirador coche",
    "organizador cocina",
    "auriculares bluetooth",
    "lampara led escritorio",
    "soporte movil coche",
    "accesorios mascotas",
    "cuidado piel facial",
    "reloj inteligente",
]


# ================== دوال Telegram ==================
def keyboard(rows):
    clean = [[b for b in row if b] for row in rows]
    clean = [row for row in clean if row]
    if not clean:
        return None
    return {"inline_keyboard": [[{"text": t, "url": u} for t, u in row] for row in clean]}


def send_text(text, buttons=None, silent=False):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHANNEL_ID,
        "text": text[:4096],
        "parse_mode": "HTML",
        "disable_notification": silent,
        "link_preview_options": {"is_disabled": True},
    }
    if buttons:
        payload["reply_markup"] = buttons
    r = requests.post(url, json=payload, timeout=30)
    if r.status_code == 200:
        print("✅ Texto enviado.")
        return True
    print(f"❌ Error texto: {r.text}")
    return False


def send_to_telegram(text, image_path=None, buttons=None, silent=False):
    if not BOT_TOKEN:
        print("❌ Error: BOT_TOKEN no configurado.")
        return False
    text = text[:1024]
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
        data["reply_markup"] = json.dumps(buttons)

    try:
        with open(image_path, "rb") as img_file:
            r = requests.post(url, data=data, files={"photo": img_file}, timeout=45)
        if r.status_code == 200:
            print("✅ Publicado con foto.")
            return True
        print(f"❌ Error con foto: {r.text}")
    except Exception as e:
        print(f"❌ Error con foto: {e}")

    return send_text(text, buttons, silent)


# ================== دوال AliExpress Affiliate API ==================
def sign_params(params):
    sorted_keys = sorted(params.keys())
    sign_str = APP_SECRET
    for k in sorted_keys:
        sign_str += f"{k}{params[k]}"
    sign_str += APP_SECRET
    return hashlib.md5(sign_str.encode("utf-8")).hexdigest().upper()


def fix_image_url(url):
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    for size in ["_220x220.jpg", "_350x350.jpg", "_640x640.jpg", "_50x50.jpg"]:
        if size in url:
            url = url.replace(size, "_1000x1000.jpg")
            break
    return url


def fetch_products(keyword):
    if not APP_KEY or not APP_SECRET:
        print("❌ Faltan ALIEXPRESS_APP_KEY o ALIEXPRESS_APP_SECRET")
        return []

    url = "https://api-sg.aliexpress.com/sync"
    params = {
        "app_key": APP_KEY,
        "method": "aliexpress.affiliate.product.query",
        "timestamp": str(int(time.time() * 1000)),
        "format": "json",
        "v": "2.0",
        "sign_method": "md5",
        "keywords": keyword,
        "target_currency": "EUR",
        "target_language": "ES",
        "ship_to_country": "ES",
        "sort": "LAST_VOLUME_DESC",
        "page_no": "1",
        "page_size": "20",
        "tracking_id": TRACKING_ID,
    }
    params["sign"] = sign_params(params)

    try:
        r = requests.get(url, params=params, timeout=30)
        data = r.json()
    except Exception as e:
        print(f"❌ Error API AliExpress: {e}")
        return []

    paths = [
        ("aliexpress_affiliate_product_query_response", "resp_result", "result", "products", "product"),
        ("aliexpress_affiliate_product_query_response", "result", "products", "product"),
    ]
    for path in paths:
        cur = data
        try:
            for k in path:
                cur = cur[k]
            if isinstance(cur, list):
                return cur
        except (KeyError, TypeError):
            continue

    print("⚠️ Respuesta sin productos:", str(data)[:300])
    return []


# ================== أدوات مساعدة ==================
def esc(x):
    return html.escape(str(x))


def fmt_price(val):
    try:
        return f"{float(val):.2f}".replace(".", ",") + " €"
    except Exception:
        return "—"


def parse_rating_5(p):
    r = str(p.get("evaluate_rate", "0")).strip()
    try:
        if "%" in r:
            return float(r.replace("%", "")) / 20.0
        v = float(r)
        return v if v <= 5 else v / 20.0
    except Exception:
        return 0.0


def parse_discount(p):
    d = str(p.get("discount", "0")).replace("%", "").strip()
    try:
        return int(float(d))
    except Exception:
        return 0


def clean_title(t, max_len=80):
    return esc((t or "").strip()[:max_len])


def is_valid(p, min_rating=4.2):
    if not p.get("promotion_link") or not p.get("product_main_image_url"):
        return False
    if parse_rating_5(p) < min_rating:
        return False
    try:
        return float(p.get("target_sale_price", "0") or 0) > 1
    except Exception:
        return False


def load_posted():
    if os.path.exists(POSTED_FILE):
        try:
            with open(POSTED_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()


def save_posted(posted_set):
    with open(POSTED_FILE, "w", encoding="utf-8") as f:
        json.dump(list(posted_set), f, ensure_ascii=False)


# ================== اختيار المنتجات ==================
def pick_single(products, posted):
    for p in products:
        if is_valid(p) and str(p.get("product_id")) not in posted:
            return p
    return None


def pick_pair(products, posted):
    cands = []
    for p in products:
        if not is_valid(p) or str(p.get("product_id")) in posted:
            continue
        try:
            cands.append((float(p.get("target_sale_price", "0")), parse_rating_5(p), p))
        except Exception:
            continue
    if len(cands) < 2:
        return None, None
    cands.sort(key=lambda x: x[0])
    cheap = cands[0][2]
    expensive = None
    for c in reversed(cands[1:]):
        if c[0] > cands[0][0] * 1.3:
            expensive = c[2]
            break
    if not expensive:
        expensive = cands[-1][2]
    return cheap, expensive


def pick_triple(products, posted):
    cands = []
    for p in products:
        if not is_valid(p) or str(p.get("product_id")) in posted:
            continue
        try:
            cands.append((float(p.get("target_sale_price", "0")), p))
        except Exception:
            continue
    if len(cands) < 3:
        return []
    cands.sort(key=lambda x: x[0])
    n = len(cands)
    picks = [cands[0][1], cands[n // 2][1], cands[-1][1]]
    seen, result = set(), []
    for p in picks:
        pid = str(p.get("product_id"))
        if pid not in seen:
            seen.add(pid)
            result.append(p)
    if len(result) < 3:
        for _, p in cands:
            pid = str(p.get("product_id"))
            if pid not in seen:
                seen.add(pid)
                result.append(p)
            if len(result) == 3:
                break
    return result[:3]


def pick_flash(products, posted):
    best, best_d = None, 0
    for p in products:
        if not is_valid(p, min_rating=4.0) or str(p.get("product_id")) in posted:
            continue
        d = parse_discount(p)
        if d > best_d:
            best_d, best = d, p
    return best


# ================== تصميم البطاقات (Playwright) ==================
BASE_CSS = """
  * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; }
  body { width: 800px; background: #0e1621; color: #ffffff; padding: 20px; }
  .wrapper { background: #182533; border-radius: 20px; padding: 22px; box-shadow: 0 8px 24px rgba(0,0,0,0.45); }
  .header { display: flex; align-items: center; justify-content: space-between; padding-bottom: 14px; border-bottom: 1px solid #2b3a4a; margin-bottom: 18px; }
  .brand { display: flex; align-items: center; gap: 10px; }
  .logo-box { width: 42px; height: 42px; background: #ef4444; border-radius: 12px; display: flex; align-items: center; justify-content: center; font-weight: 900; font-size: 24px; color: #fff; }
  .brand-name { font-size: 22px; font-weight: 800; color: #fff; }
  .pill { background: #243447; color: #9fb3c8; font-size: 13px; font-weight: 700; padding: 6px 14px; border-radius: 999px; }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; position: relative; }
  .grid3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
  .card { background: #202f3f; border: 1px solid #2e4053; border-radius: 16px; padding: 14px; text-align: center; position: relative; }
  .card img { width: 100%; height: 250px; object-fit: contain; background: #ffffff; border-radius: 12px; margin-bottom: 12px; }
  .card3 img { height: 165px; }
  .badge { display: inline-block; font-size: 12px; font-weight: 800; padding: 5px 12px; border-radius: 999px; color: #fff; margin-bottom: 8px; }
  .b-blue { background: #3498db; }
  .b-orange { background: #e67e22; }
  .b-red { background: #e74c3c; }
  .price { font-size: 22px; font-weight: 900; color: #4cd964; }
  .old { font-size: 13px; color: #8a9aa8; text-decoration: line-through; }
  .rate { font-size: 14px; font-weight: 700; color: #f1c40f; margin-top: 4px; }
  .vs { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); background: #e74c3c; color: #fff; font-weight: 900; font-size: 20px; padding: 10px 14px; border-radius: 50%; border: 4px solid #182533; }
  .flash-hero { text-align: center; padding: 20px; background: linear-gradient(145deg, #2a1f16, #3a2a1f); border-radius: 16px; }
  .flash-hero img { width: 300px; height: 300px; object-fit: contain; background: #fff; border-radius: 14px; margin: 14px auto; display: block; }
  .flash-tag { font-size: 26px; font-weight: 900; color: #ff6b6b; }
  .footer-bar { margin-top: 16px; background: #202f3f; border-left: 4px solid #f1c40f; padding: 10px 14px; border-radius: 8px; font-size: 14px; color: #dce6f0; text-align: center; }
"""


def screenshot_html(html_doc, out_path, height=560):
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 800, "height": height}, device_scale_factor=2)
            page.set_content(html_doc, wait_until="networkidle")
            page.wait_for_timeout(1200)
            page.locator("body").screenshot(path=out_path)
            browser.close()
        return out_path if os.path.exists(out_path) else None
    except Exception as e:
        print(f"❌ Error generando imagen: {e}")
        return None


def render_review_card(p):
    img = esc(fix_image_url(p["product_main_image_url"]))
    html_doc = f"""<!DOCTYPE html><html lang="es"><head><meta charset="UTF-8"><style>{BASE_CSS}</style></head><body>
    <div class="wrapper">
      <div class="header">
        <div class="brand"><div class="logo-box">C</div><div class="brand-name">Chollo</div></div>
        <div class="pill">Análisis y Oferta</div>
      </div>
      <div class="card">
        <img src="{img}" onerror="this.style.opacity=0.2"/>
        <div class="price">{fmt_price(p.get('target_sale_price'))} <span class="old">{fmt_price(p.get('original_price'))}</span></div>
        <div class="rate">⭐ {parse_rating_5(p):.1f}/5 &nbsp;|&nbsp; 🔥 -{parse_discount(p)}%</div>
      </div>
      <div class="footer-bar">✅ Buena relación calidad-precio · Envío a España</div>
    </div></body></html>"""
    return screenshot_html(html_doc, CARD_IMAGE_PATH, height=620)


def render_comparison_card(p_a, p_b):
    img_a = esc(fix_image_url(p_a["product_main_image_url"]))
    img_b = esc(fix_image_url(p_b["product_main_image_url"]))
    html_doc = f"""<!DOCTYPE html><html lang="es"><head><meta charset="UTF-8"><style>{BASE_CSS}</style></head><body>
    <div class="wrapper">
      <div class="header">
        <div class="brand"><div class="logo-box">C</div><div class="brand-name">Chollo</div></div>
        <div class="pill">Comparativa A vs B</div>
      </div>
      <div class="grid2">
        <div class="card">
          <span class="badge b-blue">OPCIÓN ECONÓMICA</span>
          <img src="{img_a}" onerror="this.style.opacity=0.2"/>
          <div class="price">{fmt_price(p_a.get('target_sale_price'))}</div>
          <div class="old">antes {fmt_price(p_a.get('original_price'))}</div>
          <div class="rate">⭐ {parse_rating_5(p_a):.1f}/5</div>
        </div>
        <div class="card">
          <span class="badge b-orange">MEJOR CALIDAD</span>
          <img src="{img_b}" onerror="this.style.opacity=0.2"/>
          <div class="price">{fmt_price(p_b.get('target_sale_price'))}</div>
          <div class="old">antes {fmt_price(p_b.get('original_price'))}</div>
          <div class="rate">⭐ {parse_rating_5(p_b):.1f}/5</div>
        </div>
        <div class="vs">VS</div>
      </div>
      <div class="footer-bar">🏆 ¿Cuál merece la pena? Descubre el veredicto abajo</div>
    </div></body></html>"""
    return screenshot_html(html_doc, CARD_IMAGE_PATH, height=560)


def render_top3_card(products):
    cards = []
    badges = [("b-blue", "TOP #1"), ("b-orange", "TOP #2"), ("b-red", "TOP #3")]
    for i, p in enumerate(products):
        img = esc(fix_image_url(p["product_main_image_url"]))
        cls, label = badges[i]
        cards.append(f"""
        <div class="card card3">
          <span class="badge {cls}">{label}</span>
          <img src="{img}" onerror="this.style.opacity=0.2"/>
          <div class="price" style="font-size:18px">{fmt_price(p.get('target_sale_price'))}</div>
          <div class="old">antes {fmt_price(p.get('original_price'))}</div>
          <div class="rate">⭐ {parse_rating_5(p):.1f}/5 · -{parse_discount(p)}%</div>
        </div>""")
    html_doc = f"""<!DOCTYPE html><html lang="es"><head><meta charset="UTF-8"><style>{BASE_CSS}</style></head><body>
    <div class="wrapper">
      <div class="header">
        <div class="brand"><div class="logo-box">C</div><div class="brand-name">Chollo</div></div>
        <div class="pill">Top 3 Chollos del Día</div>
      </div>
      <div class="grid3">{''.join(cards)}</div>
      <div class="footer-bar">🥇 Ofertas seleccionadas para España · Envío disponible</div>
    </div></body></html>"""
    return screenshot_html(html_doc, CARD_IMAGE_PATH, height=540)


def render_flash_card(p):
    img = esc(fix_image_url(p["product_main_image_url"]))
    html_doc = f"""<!DOCTYPE html><html lang="es"><head><meta charset="UTF-8"><style>{BASE_CSS}</style></head><body>
    <div class="wrapper">
      <div class="header">
        <div class="brand"><div class="logo-box">C</div><div class="brand-name">Chollo</div></div>
        <div class="pill">⚡ Chollo Flash</div>
      </div>
      <div class="flash-hero">
        <div class="flash-tag">🚨 -{parse_discount(p)}% POR TIEMPO LIMITADO</div>
        <img src="{img}" onerror="this.style.opacity=0.2"/>
        <div class="price" style="font-size:30px">{fmt_price(p.get('target_sale_price'))}</div>
        <div class="old" style="font-size:16px">antes {fmt_price(p.get('original_price'))}</div>
        <div class="rate">⭐ {parse_rating_5(p):.1f}/5 · Envío a España</div>
      </div>
      <div class="footer-bar">⚡ ¡Corre, el stock vuela!</div>
    </div></body></html>"""
    return screenshot_html(html_doc, CARD_IMAGE_PATH, height=640)


# ================== نصوص المنشورات ==================
def format_post(badge, title, box_lines, tip_line, hashtags):
    parts = [f"{badge} <b>{esc(title)}</b>"]
    if box_lines:
        parts += ["", "<blockquote>" + "\n".join(box_lines) + "</blockquote>"]
    if tip_line:
        parts += ["", esc(tip_line)]
    parts += [
        "",
        "<i>*Este post contiene enlaces de afiliado. El precio no cambia para ti.</i>",
        hashtags,
    ]
    return "\n".join(parts)


def build_review(p):
    title = clean_title(p["product_title"], 80)
    price_now = fmt_price(p.get("target_sale_price"))
    price_old = fmt_price(p.get("original_price"))
    discount = parse_discount(p)
    rating = parse_rating_5(p)

    box = [
        f"💰 <b>Precio chollo:</b> <s>{price_old}</s> ➡️ <b>{price_now}</b> (-{discount}%)",
        f"⭐️ <b>Valoración:</b> {rating:.1f}/5",
        "✅ <b>Lo bueno:</b> Buena relación calidad-precio y opiniones positivas.",
        "❌ <b>A tener en cuenta:</b> Revisa el tiempo de envío a España.",
    ]
    text = format_post("🔥", title, box, "🚚 Envío disponible a España.", "#Chollo #Oferta #AliExpress")
    img = render_review_card(p)
    buttons = keyboard([[(f"🛒 Ver oferta · {price_now}", p["promotion_link"])]])
    return text, img, buttons


def build_comparison(p_a, p_b):
    price_a = fmt_price(p_a.get("target_sale_price"))
    price_b = fmt_price(p_b.get("target_sale_price"))
    box = [
        f"1️⃣ <b>Opción Económica:</b> {clean_title(p_a['product_title'], 50)}",
        f"• 💰 <b>{price_a}</b> · ⭐ {parse_rating_5(p_a):.1f}/5",
        "• ✅ Ideal si buscas gastar poco.",
        "• ❌ Menos potencia / acabados básicos.",
        "",
        f"2️⃣ <b>Mejor Calidad:</b> {clean_title(p_b['product_title'], 50)}",
        f"• 💰 <b>{price_b}</b> · ⭐ {parse_rating_5(p_b):.1f}/5",
        "• ✅ Mejor rendimiento y durabilidad.",
        "• ❌ Precio más alto.",
    ]
    tip = "🏆 Veredicto: Económica para uso ocasional · Calidad si quieres que dure."
    text = format_post("⚔️", "¿Cuál merece más la pena? Opción económica vs Mejor calidad", box, tip, "#Comparativa #Chollo #AliExpress")
    img = render_comparison_card(p_a, p_b)
    buttons = keyboard([[
        (f"🛒 Opción Económica · {price_a}", p_a["promotion_link"]),
        (f"🛒 Mejor Calidad · {price_b}", p_b["promotion_link"]),
    ]])
    return text, img, buttons


def build_top3(products):
    lines = []
    for i, p in enumerate(products, 1):
        lines.append(
            f"{i}️⃣ <b>{clean_title(p['product_title'], 55)}</b>\n"
            f"   💰 {fmt_price(p.get('target_sale_price'))} · ⭐ {parse_rating_5(p):.1f}/5 · -{parse_discount(p)}%"
        )
    tip = "🏅 Consejo: Los #1 y #2 ofrecen la mejor relación calidad-precio."
    text = format_post("🏆", "TOP 3 CHOLLOS DEL DÍA", lines, tip, "#Top3 #Chollos #AliExpress")
    img = render_top3_card(products)
    buttons = keyboard([
        [(f"🥇 Ver #1 · {fmt_price(products[0].get('target_sale_price'))}", products[0]["promotion_link"])],
        [(f"🥈 Ver #2 · {fmt_price(products[1].get('target_sale_price'))}", products[1]["promotion_link"])],
        [(f"🥉 Ver #3 · {fmt_price(products[2].get('target_sale_price'))}", products[2]["promotion_link"])],
    ])
    return text, img, buttons


def build_flash(p):
    title = clean_title(p["product_title"], 70)
    price_now = fmt_price(p.get("target_sale_price"))
    price_old = fmt_price(p.get("original_price"))
    discount = parse_discount(p)
    rating = parse_rating_5(p)

    box = [
        f"🔥 <b>-{discount}% por tiempo limitado</b>",
        f"⭐️ {rating:.1f}/5 · 🚚 Envío a España",
        f"💰 <s>{price_old}</s> ➡️ <b>{price_now}</b>",
        "⚡ ¡Corre, el stock vuela!",
    ]
    text = format_post("🚨", f"CHOLLO FLASH · {title}", box, "", "#CholloFlash #Oferta #AliExpress")
    img = render_flash_card(p)
    buttons = keyboard([[(f"🔥 Aprovechar oferta · {price_now}", p["promotion_link"])]])
    return text, img, buttons


# ================== Main ==================
def main():
    print(f"Tipo de publicación: {POST_TYPE}")
    keyword = CUSTOM_KEYWORD or KEYWORDS[datetime.now(MADRID).hour % len(KEYWORDS)]
    print(f"Keyword: {keyword}")

    posted = load_posted()
    products = fetch_products(keyword)
    print(f"Productos recibidos: {len(products)}")
    if not products:
        return

    result = None
    new_ids = []

    if POST_TYPE == "review":
        p = pick_single(products, posted)
        if not p:
            print("⚠️ Sin producto válido para review.")
            return
        result = build_review(p)
        new_ids = [str(p["product_id"])]

    elif POST_TYPE == "comparison":
        p_a, p_b = pick_pair(products, posted)
        if not p_a or not p_b:
            print("⚠️ Sin productos suficientes para comparación.")
            return
        result = build_comparison(p_a, p_b)
        new_ids = [str(p_a["product_id"]), str(p_b["product_id"])]

    elif POST_TYPE == "top3":
        picks = pick_triple(products, posted)
        if len(picks) < 3:
            print("⚠️ Sin 3 productos válidos para top3.")
            return
        result = build_top3(picks)
        new_ids = [str(p["product_id"]) for p in picks]

    elif POST_TYPE == "flash":
        p = pick_flash(products, posted)
        if not p:
            print("⚠️ Sin producto flash válido.")
            return
        result = build_flash(p)
        new_ids = [str(p["product_id"])]

    if not result:
        return

    text, img, buttons = result
    ok = send_to_telegram(text, img, buttons, silent=(POST_TYPE == "flash"))

    if ok:
        for pid in new_ids:
            posted.add(pid)
        save_posted(posted)
        print(f"✅ Proceso terminado: {POST_TYPE} | IDs: {new_ids}")
    else:
        print("❌ No se pudo enviar a Telegram; no se guardan los IDs.")


if __name__ == "__main__":
    main()
