import asyncio
import base64
import html
import io
import json
import os
import re
from urllib.parse import parse_qs, urlparse
import requests
from PIL import Image
from playwright.async_api import async_playwright

try:
    from rembg import remove as remove_bg
    REMBG_AVAILABLE = True
except ImportError:
    REMBG_AVAILABLE = False

API_KEY = os.getenv("ALI_API_KEY")
API_SECRET = os.getenv("ALI_SECRET")
TRACKING_ID = os.getenv("ALI_TRACKING_ID")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID")
TEST_CHAT_ID = os.getenv("TEST_CHAT_ID")

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
    ),
    "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
}


def resolve_url(raw_url: str, timeout: int = 15) -> str:
    """
    يفك الروابط القصيرة (مثل a.aliexpress.com أو s.click.aliexpress.com)
    ويتبع التحويلات للوصول إلى الرابط النهائي.
    """
    url = (raw_url or "").strip()
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    current_url = url
    try:
        with requests.Session() as session:
            session.headers.update(DEFAULT_HEADERS)
            resp = session.get(current_url, allow_redirects=True, timeout=timeout)
            if resp.url:
                current_url = resp.url

            # أحياناً يكون رابط التحويل داخل وسم meta refresh أو query مثل redirectUrl
            parsed = urlparse(current_url)
            qs = parse_qs(parsed.query)
            for key in ("redirectUrl", "targetUrl", "url", "u"):
                if key in qs and qs[key]:
                    candidate = qs[key][0]
                    if candidate.startswith(("http://", "https://")):
                        current_url = candidate
                        break

            if "/item/" not in current_url and resp.text:
                meta_match = re.search(
                    r'https?://[^"\'\s<>]+/item/\d+\.html[^"\'\s<>]*',
                    resp.text,
                )
                if meta_match:
                    current_url = meta_match.group(0)
    except Exception as exc:
        print(f"تنبيه أثناء فك الرابط ({url}): {exc}")

    return current_url


def extract_product_id(url: str) -> str | None:
    """يستخرج معرف المنتج (product_id) من مختلف صيغ روابط AliExpress."""
    if not url:
        return None

    # 1. صيغة /item/1005001234567890.html أو /i/1005001234567890.html
    match = re.search(r"/(?:item|i)/(\d{6,20})(?:\.html)?", url)
    if match:
        return match.group(1)

    # 2. معاملات الاستعلام مثل ?productId=... أو &itemId=...
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    for param in ("productId", "product_id", "itemId", "item_id", "objectId"):
        if param in qs and qs[param]:
            val = re.sub(r"\D", "", qs[param][0])
            if len(val) >= 6:
                return val

    # 3. احتياط عام إذا كان رقم منتج واضح في الرابط
    fallback = re.search(r"(?:item|product)[=_-](\d{8,20})", url, re.IGNORECASE)
    if fallback:
        return fallback.group(1)

    return None


def remove_background_to_data_uri(image_source: str) -> str:
    """
    يحوّل رابط صورة أو مسار صورة محلية إلى صورة مفرّغة الخلفية بصيغة Base64 Data URI
    لتظهر بشكل موحّد داخل إطار البطاقة.
    """
    if not image_source:
        return ""

    try:
        if image_source.startswith(("http://", "https://")):
            resp = requests.get(image_source, headers=DEFAULT_HEADERS, timeout=20)
            resp.raise_for_status()
            raw_bytes = resp.content
        elif os.path.exists(image_source):
            with open(image_source, "rb") as f:
                raw_bytes = f.read()
        else:
            return ""

        cutout_bytes = remove_bg(raw_bytes) if REMBG_AVAILABLE else raw_bytes
        img = Image.open(io.BytesIO(cutout_bytes)).convert("RGBA")
        out_buf = io.BytesIO()
        img.save(out_buf, format="PNG")
        b64 = base64.b64encode(out_buf.getvalue()).decode("utf-8")
        return f"data:image/png;base64,{b64}"

    except Exception as exc:
        print(f"تحذير: تعذرت معالجة صورة المنتج ({exc}). سيتم المتابعة بدون صورة.")
        return ""


def build_card_html(deal: dict, image_data_uri: str = "") -> str:
    """يركّب بيانات المنتج داخل قالب HTML/CSS الخاص بالبطاقة."""
    status_color = deal.get("status_color", "#22C55E")
    status_text = html.escape(str(deal.get("status_text", "صفقة موثوقة")))
    title = html.escape(str(deal.get("title", "")))
    price = html.escape(str(deal.get("price", "")))
    old_price = html.escape(str(deal.get("old_price", "")))
    rating = html.escape(str(deal.get("rating", "4.8")))
    orders = html.escape(str(deal.get("orders", "+100")))
    pros = html.escape(str(deal.get("pros", "")))
    cons = html.escape(str(deal.get("cons", "")))
    tip = html.escape(str(deal.get("tip", "")))

    old_price_html = (
        f'<span class="old-price" dir="ltr">{old_price}</span>' if old_price else ""
    )

    product_box_html = ""
    if image_data_uri:
        product_box_html = f"""
        <div class="product-frame">
          <img src="{image_data_uri}" alt="صورة المنتج" />
        </div>
        """

    return f"""
    <!DOCTYPE html>
    <html lang="ar" dir="rtl">
    <head>
      <meta charset="UTF-8" />
      <style>
        * {{
          box-sizing: border-box;
        }}
        body {{
          margin: 0;
          padding: 24px;
          background: #0B1120;
          color: #F8FAFC;
          font-family: 'Segoe UI', Tahoma, Arial, sans-serif;
          display: inline-block;
        }}
        .card {{
          width: 920px;
          background: #111827;
          border: 1px solid #1F2937;
          border-radius: 22px;
          padding: 24px;
          text-align: right;
        }}
        .top-row {{
          display: flex;
          justify-content: space-between;
          align-items: flex-start;
          gap: 20px;
        }}
        .info-col {{
          flex: 1;
          min-width: 0;
        }}
        .badge {{
          display: inline-block;
          padding: 6px 14px;
          border-radius: 999px;
          background: {status_color}22;
          color: {status_color};
          font-weight: 700;
          font-size: 16px;
        }}
        .title {{
          font-size: 24px;
          font-weight: 700;
          margin: 12px 0 14px;
          line-height: 1.45;
          text-align: right;
        }}
        .price-row {{
          display: flex;
          flex-wrap: wrap;
          gap: 14px;
          align-items: center;
          margin-bottom: 10px;
        }}
        .price {{
          font-size: 32px;
          font-weight: 800;
          color: #4ADE80;
          unicode-bidi: isolate;
        }}
        .old-price {{
          font-size: 20px;
          color: #94A3B8;
          text-decoration: line-through;
          unicode-bidi: isolate;
        }}
        .meta {{
          font-size: 18px;
          color: #CBD5E1;
          unicode-bidi: isolate;
        }}
        .product-frame {{
          width: 170px;
          height: 170px;
          flex-shrink: 0;
          background: radial-gradient(circle at top, #1E293B 0%, #0F172A 100%);
          border: 1px solid #2A384D;
          border-radius: 18px;
          padding: 12px;
          display: flex;
          align-items: center;
          justify-content: center;
          overflow: hidden;
        }}
        .product-frame img {{
          width: 100%;
          height: 100%;
          object-fit: contain;
        }}
        .box {{
          width: 100%;
          background: #1E293B;
          border-right: 4px solid #38BDF8;
          border-radius: 12px;
          padding: 14px 16px;
          margin-top: 12px;
          font-size: 18px;
          line-height: 1.55;
          text-align: right;
        }}
      </style>
    </head>
    <body>
      <div class="card">
        <div class="top-row">
          <div class="info-col">
            <span class="badge">{status_text}</span>
            <div class="title">{title}</div>
            <div class="price-row">
              <span class="price" dir="ltr">{price}</span>
              {old_price_html}
              <span class="meta">⭐ {rating} &nbsp;|&nbsp; 🛒 {orders}</span>
            </div>
          </div>
          {product_box_html}
        </div>

        <div class="box"><b>✓ أعجب المشترين:</b> {pros}</div>
        <div class="box" style="border-color:#FBBF24;"><b>! ملاحظة متكررة:</b> {cons}</div>
        <div class="box" style="border-color:#22C55E;"><b>⚡ تنبيه الشراء:</b> {tip}</div>
      </div>
    </body>
    </html>
    """


async def render_card_png(html_content: str, output_path: str = "card.png") -> str:
    """يحوّل البطاقة فقط إلى صورة PNG دقيقة دون فراغ إضافي في الأسفل."""
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(
            viewport={"width": 1000, "height": 900},
            device_scale_factor=2,
        )
        await page.set_content(html_content, wait_until="networkidle")
        card_locator = page.locator(".card")
        await card_locator.screenshot(path=output_path)
        await browser.close()
    return output_path


def send_photo_to_telegram(
    chat_id: str,
    image_path: str,
    caption: str,
    buy_url: str | None = None,
):
    """يرسل صورة البطاقة إلى محادثة أو قناة في تيليغرام."""
    if not BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN غير مضبوط في متغيرات البيئة.")
    if not chat_id:
        raise RuntimeError("لا يوجد TEST_CHAT_ID ولا TELEGRAM_CHANNEL_ID للإرسال.")

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    payload = {
        "chat_id": chat_id,
        "caption": caption,
        "parse_mode": "HTML",
    }

    if buy_url:
        payload["reply_markup"] = json.dumps({
            "inline_keyboard": [
                [{"text": "🛒 عرض المنتج", "url": buy_url}]
            ]
        })

    with open(image_path, "rb") as img:
        response = requests.post(
            url,
            data=payload,
            files={"photo": img},
            timeout=30,
        )

    if not response.ok:
        print("Telegram error response:", response.text)
    response.raise_for_status()
    return response.json()


def fetch_deal_data(raw_url: str) -> dict:
    """
    يستقبل أي رابط (عادي أو قصير)، يفكّه، يستخرج product_id،
    ثم يجهّز بيانات المنتج (وهنا نربط استدعاء AliExpress Portals API).
    """
    resolved_url = resolve_url(raw_url)
    product_id = extract_product_id(resolved_url) or extract_product_id(raw_url)

    print(f"الرابط الأصلي: {raw_url}")
    print(f"الرابط بعد الفك: {resolved_url}")
    print(f"معرّف المنتج المستخرج: {product_id}")

    # TODO: استبدل هذا القاموس باستدعاء AliExpress Portals API باستخدام product_id
    # و API_KEY / API_SECRET / TRACKING_ID لتوليد رابط الأفلييت والبيانات الحقيقية.
    return {
        "product_id": product_id,
        "title": "سماعة لاسلكية بتقليل ضوضاء وبطارية تدوم طويلاً",
        "price": "$24.90",
        "old_price": "$45.00",
        "rating": "4.8",
        "orders": "+850",
        "status_color": "#22C55E",
        "status_text": "صفقة موثوقة",
        "pros": "صوت واضح وثبات اتصال جيد مقابل السعر.",
        "cons": "العلبة الخارجية تجمع الخدوش بسهولة.",
        "tip": "تحقق من خيار النسخة وتكلفة الشحن قبل الدفع.",
        "image_url": "",
        "link": resolved_url or raw_url,
    }


async def main():
    target_chat_id = TEST_CHAT_ID or CHANNEL_ID

    # مثال رابط اختباري (يمكن تمريره لاحقاً من رسالة المستخدم في البوت)
    test_input_url = "https://a.aliexpress.com/_Ez16UhM"
    deal = fetch_deal_data(test_input_url)

    image_data_uri = remove_background_to_data_uri(deal.get("image_url", ""))
    card_html = build_card_html(deal, image_data_uri=image_data_uri)
    image_path = await render_card_png(card_html, "card.png")

    safe_title = html.escape(deal["title"])
    safe_price = html.escape(deal["price"])
    caption = (
        f"<b>{safe_title}</b>\n"
        f"السعر الحالي: <b>{safe_price}</b>"
    )

    send_photo_to_telegram(
        chat_id=target_chat_id,
        image_path=image_path,
        caption=caption,
        buy_url=deal.get("link"),
    )
    print(f"تم توليد البطاقة وإرسالها بنجاح إلى: {target_chat_id}")


if __name__ == "__main__":
    asyncio.run(main())
