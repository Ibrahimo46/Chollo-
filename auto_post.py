import asyncio
import html
import json
import os
import requests
from playwright.async_api import async_playwright

API_KEY = os.getenv("ALI_API_KEY")
API_SECRET = os.getenv("ALI_SECRET")
TRACKING_ID = os.getenv("ALI_TRACKING_ID")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID")
TEST_CHAT_ID = os.getenv("TEST_CHAT_ID")


def build_card_html(deal: dict) -> str:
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
    image_src = deal.get("image_src", "").strip()

    old_price_html = (
        f'<span class="old-price" dir="ltr">{old_price}</span>' if old_price else ""
    )

    product_box_html = ""
    if image_src:
        safe_img = html.escape(image_src)
        product_box_html = f"""
        <div class="product-frame">
          <img src="{safe_img}" alt="صورة المنتج" />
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
          width: 165px;
          height: 165px;
          flex-shrink: 0;
          background: #0F172A;
          border: 1px solid #263244;
          border-radius: 16px;
          padding: 10px;
          display: flex;
          align-items: center;
          justify-content: center;
          overflow: hidden;
        }}
        .product-frame img {{
          width: 100%;
          height: 100%;
          object-fit: contain;
          border-radius: 10px;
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


async def main():
    target_chat_id = TEST_CHAT_ID or CHANNEL_ID

    sample_deal = {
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
        "image_src": "",  # ضع هنا رابط صورة المنتج أو مسار صورة مفرّغة الخلفية
        "link": "https://s.click.aliexpress.com/example",
    }

    card_html = build_card_html(sample_deal)
    image_path = await render_card_png(card_html, "card.png")

    safe_title = html.escape(sample_deal["title"])
    safe_price = html.escape(sample_deal["price"])
    caption = (
        f"<b>{safe_title}</b>\n"
        f"السعر الحالي: <b>{safe_price}</b>"
    )

    send_photo_to_telegram(
        chat_id=target_chat_id,
        image_path=image_path,
        caption=caption,
        buy_url=sample_deal.get("link"),
    )
    print(f"تم توليد البطاقة وإرسالها بنجاح إلى: {target_chat_id}")


if __name__ == "__main__":
    asyncio.run(main())
