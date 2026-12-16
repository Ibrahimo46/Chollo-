import asyncio
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import html
import io
import json
import os
import re
import time
from urllib.parse import parse_qs, urlparse

from PIL import Image
from playwright.async_api import async_playwright
import requests

try:
    from rembg import remove as remove_bg

    REMBG_AVAILABLE = True
except ImportError:
    REMBG_AVAILABLE = False

API_KEY = os.getenv("ALI_API_KEY") or os.getenv("API_KEY")
API_SECRET = os.getenv("ALI_SECRET") or os.getenv("SECRET")
TRACKING_ID = os.getenv("ALI_TRACKING_ID") or os.getenv("TRACKING_ID")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("BOT_TOKEN")
CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID") or os.getenv("CHANNEL_ID")
TEST_CHAT_ID = os.getenv("TEST_CHAT_ID")

ALI_GATEWAY_URL = "https://api-sg.aliexpress.com/sync"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
    ),
    "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
}


def resolve_url(raw_url: str, timeout: int = 15) -> str:
    """يفك الروابط القصيرة (مثل a.aliexpress.com أو s.click.aliexpress.com) ويتبع التحويلات."""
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

    match = re.search(r"/(?:item|i)/(\d{6,20})(?:\.html)?", url)
    if match:
        return match.group(1)

    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    for param in ("productId", "product_id", "itemId", "item_id", "objectId"):
        if param in qs and qs[param]:
            val = re.sub(r"\D", "", qs[param][0])
            if len(val) >= 6:
                return val

    fallback = re.search(r"(?:item|product)[=_-](\d{8,20})", url, re.IGNORECASE)
    if fallback:
        return fallback.group(1)

    return None


def sign_aliexpress_params(params: dict, app_secret: str) -> str:
    """يولّد توقيع HMAC-SHA256 المطلوب لطلبات AliExpress Portals API."""
    sorted_keys = sorted(params.keys())
    base_string = "".join(f"{k}{params[k]}" for k in sorted_keys)
    digest = hmac.new(
        app_secret.encode("utf-8"),
        base_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest.upper()


def call_aliexpress_api(method: str, extra_params: dict | None = None) -> dict:
    """يرسل طلباً موقعاً إلى AliExpress Portals API."""
    if not API_KEY or not API_SECRET:
        raise RuntimeError("ALI_API_KEY أو ALI_SECRET غير مضبوط.")

    timestamp_ms = str(int(time.time() * 1000))
    params = {
        "app_key": API_KEY,
        "method": method,
        "timestamp": timestamp_ms,
        "sign_method": "sha256",
        "format": "json",
        "v": "2.0",
    }
    if extra_params:
        for k, v in extra_params.items():
            if v is not None and v != "":
                params[k] = str(v)

    params["sign"] = sign_aliexpress_params(params, API_SECRET)
    resp = requests.post(ALI_GATEWAY_URL, data=params, timeout=25)
    resp.raise_for_status()
    return resp.json()


def get_affiliate_link(target_url: str) -> str:
    """يولّد رابط أفلييت عبر aliexpress.affiliate.link.generate إذا توفر TRACKING_ID."""
    if not target_url:
        return ""
    if not (API_KEY and API_SECRET and TRACKING_ID):
        return target_url

    try:
        data = call_aliexpress_api(
            "aliexpress.affiliate.link.generate",
            {
                "promotion_link_type": "0",
                "source_values": target_url,
                "tracking_id": TRACKING_ID,
            },
        )
        promo_links = (
            data.get("aliexpress_affiliate_link_generate_response", {})
            .get("resp_result", {})
            .get("result", {})
            .get("promotion_links", {})
            .get("promotion_link", [])
        )
        if promo_links and isinstance(promo_links, list):
            aff_url = promo_links[0].get("promotion_link")
            if aff_url:
                return aff_url
    except Exception as exc:
        print(f"تنبيه أثناء توليد رابط الأفلييت: {exc}")

    return target_url


def fetch_product_details_from_api(product_id: str) -> dict | None:
    """يجلب تفاصيل المنتج من aliexpress.affiliate.product.details.get."""
    if not product_id or not (API_KEY and API_SECRET):
        return None

    data = call_aliexpress_api(
        "aliexpress.affiliate.product.details.get",
        {
            "product_ids": product_id,
            "target_currency": "USD",
            "target_language": "AR",
            "tracking_id": TRACKING_ID or "",
        },
    )

    products = (
        data.get("aliexpress_affiliate_product_details_get_response", {})
        .get("resp_result", {})
        .get("result", {})
        .get("products", {})
        .get("product", [])
    )
    if products and isinstance(products, list):
        return products[0]
    return None


def remove_background_to_data_uri(image_source: str) -> str:
    """يحوّل رابط صورة أو مسار صورة محلية إلى صورة مفرّغة الخلفية بصيغة Base64 Data URI."""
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
        f'<span class="old-price">{old_price}</span>' if old_price else ""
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
        html, body {{
          margin: 0;
          padding: 0;
          background: transparent;
          font-family: 'Segoe UI', Tahoma, Arial, sans-serif;
        }}
        .card {{
          width: 540px;
          background: #111827;
          border: 1px solid #1F2937;
          border-radius: 20px;
          padding: 18px;
          direction: rtl;
          text-align: right;
          color: #F8FAFC;
        }}
        .top-row {{
          display: flex;
          flex-direction: row;
          justify-content: space-between;
          align-items: center;
          gap: 14px;
        }}
        .info-col {{
          flex: 1;
          min-width: 0;
          text-align: right;
        }}
        .badge {{
          display: inline-block;
          padding: 4px 12px;
          border-radius: 999px;
          background: {status_color}22;
          color: {status_color};
          font-weight: 700;
          font-size: 13px;
        }}
        .title {{
          font-size: 21px;
          font-weight: 700;
          margin: 8px 0 10px;
          line-height: 1.38;
          text-align: right;
        }}
        .price-wrap {{
          display: flex;
          justify-content: flex-start;
        }}
        .price-row {{
          display: inline-flex;
          flex-direction: row;
          direction: ltr;
          align-items: center;
          gap: 10px;
          flex-wrap: wrap;
        }}
        .price {{
          font-size: 26px;
          font-weight: 800;
          color: #4ADE80;
          white-space: nowrap;
        }}
        .old-price {{
          font-size: 17px;
          color: #94A3B8;
          text-decoration: line-through;
          white-space: nowrap;
        }}
        .meta {{
          font-size: 15px;
          color: #CBD5E1;
          white-space: nowrap;
        }}
        .product-frame {{
          width: 122px;
          height: 122px;
          flex-shrink: 0;
          background: radial-gradient(circle at top, #1E293B 0%, #0F172A 100%);
          border: 1px solid #2A384D;
          border-radius: 16px;
          padding: 8px;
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
          display: block;
          width: 100%;
          background: #1E293B;
          border-right: 4px solid #38BDF8;
          border-radius: 10px;
          padding: 10px 12px;
          margin-top: 9px;
          font-size: 16px;
          line-height: 1.45;
          direction: rtl;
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
            <div class="price-wrap">
              <div class="price-row">
                <span class="price">{price}</span>
                {old_price_html}
                <span class="meta">⭐ {rating} | 🛒 {orders}</span>
              </div>
            </div>
          </div>
          {product_box_html}
        </div>

        <div class="box"><b>✓ أعجب المشترين:</b> {pros}</div>
        <div class="box" style="border-color:#FBBF24;"><b>ملاحظة متكررة:</b> {cons}</div>
        <div class="box" style="border-color:#22C55E;"><b>تنبيه الشراء:</b> {tip}</div>
      </div>
    </body>
    </html>
    """


async def render_card_png(html_content: str, output_path: str = "card.png") -> str:
    """يحوّل البطاقة فقط إلى صورة PNG دقيقة دون فراغ إضافي في الأسفل."""
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(
            viewport={"width": 600, "height": 800},
            device_scale_factor=2,
        )
        await page.set_content(html_content, wait_until="networkidle")
        card_locator = page.locator(".card")
        await card_locator.screenshot(path=output_path, omit_background=True)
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
    ويجلب بيانات المنتج الحقيقية ورابط الأفلييت من AliExpress Portals API.
    """
    resolved_url = resolve_url(raw_url)
    product_id = extract_product_id(resolved_url) or extract_product_id(raw_url)

    print(f"الرابط الأصلي: {raw_url}")
    print(f"الرابط بعد الفك: {resolved_url}")
    print(f"معرّف المنتج المستخرج: {product_id}")

    fallback_link = get_affiliate_link(resolved_url or raw_url)

    try:
        product = fetch_product_details_from_api(product_id) if product_id else None
        if product:
            title = product.get("product_title") or "منتج من AliExpress"
            sale_price = (
                product.get("target_sale_price")
                or product.get("app_sale_price")
                or product.get("target_original_price")
                or ""
            )
            orig_price = product.get("target_original_price") or ""
            currency = product.get("target_sale_price_currency") or "$"
            symbol = "$" if currency == "USD" else currency

            price_str = f"{symbol}{sale_price}" if sale_price and not str(sale_price).startswith(symbol) else str(sale_price or "$0.00")
            old_price_str = (
                f"{symbol}{orig_price}"
                if orig_price and str(orig_price) != str(sale_price) and not str(orig_price).startswith(symbol)
                else ""
            )

            rating_val = product.get("evaluate_rate") or "4.8"
            orders_val = product.get("lastest_volume") or "+100"
            image_url = product.get("product_main_image_url") or ""
            promo_link = product.get("promotion_link") or fallback_link

            discount_raw = str(product.get("discount") or "").replace("%", "").strip()
            try:
                discount_num = float(discount_raw)
            except ValueError:
                discount_num = 0.0

            if discount_num >= 25:
                status_color = "#22C55E"
                status_text = f"خصم قوي {int(discount_num)}%"
            elif discount_num > 0:
                status_color = "#F59E0B"
                status_text = f"عرض نشط {int(discount_num)}%"
            else:
                status_color = "#22C55E"
                status_text = "صفقة موثوقة"

            return {
                "product_id": product_id,
                "title": title,
                "price": price_str,
                "old_price": old_price_str,
                "rating": str(rating_val),
                "orders": f"+{orders_val}" if not str(orders_val).startswith("+") else str(orders_val),
                "status_color": status_color,
                "status_text": status_text,
                "pros": "معلومات السعر والطلب مجلوبة مباشرة من AliExpress Portals API.",
                "cons": "تختلف مدة الشحن وخيارات النسخ حسب البائع والبلد.",
                "tip": "تحقق من تفاصيل الشحن والكوبونات قبل إتمام الطلب.",
                "image_url": image_url,
                "link": promo_link,
            }
    except Exception as exc:
        print(f"تنبيه أثناء استدعاء AliExpress Portals API: {exc}")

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
        "link": fallback_link,
    }


async def main():
    target_chat_id = TEST_CHAT_ID or CHANNEL_ID

    test_input_url = "https://a.aliexpress.com/_Ez16UhM"
    deal = fetch_deal_data(test_input_url)

    image_data_uri = remove_background_to_data_uri(deal.get("image_url", ""))
    card_html = build_card_html(deal, image_data_uri=image_data_uri)
    image_path = await render_card_png(card_html, "card.png")

    safe_title = html.escape(deal["title"])
    safe_price = html.escape(deal["price"])
    caption = (
        f"<b>{safe_title}</b>\n"
        f"السعر الحالي: <code>{safe_price}</code>"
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
