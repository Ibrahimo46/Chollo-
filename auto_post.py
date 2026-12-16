import asyncio
import os
import requests
from playwright.async_api import async_playwright

API_KEY = os.getenv("ALI_API_KEY")
API_SECRET = os.getenv("ALI_SECRET")
TRACKING_ID = os.getenv("ALI_TRACKING_ID")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID")


def build_card_html(deal: dict) -> str:
    """يركّب بيانات المنتج داخل قالب HTML/CSS الخاص بالبطاقة."""
    status_color = deal.get("status_color", "#22C55E")
    status_text = deal.get("status_text", "صفقة موثوقة")

    return f"""
    <!DOCTYPE html>
    <html lang="ar" dir="rtl">
    <head>
      <meta charset="UTF-8" />
      <style>
        body {{
          margin: 0;
          padding: 28px;
          background: #0B1120;
          color: #F8FAFC;
          font-family: 'Segoe UI', Tahoma, Arial, sans-serif;
        }}
        .card {{
          background: #111827;
          border: 1px solid #1F2937;
          border-radius: 20px;
          padding: 24px;
          max-width: 960px;
          margin: auto;
        }}
        .badge {{
          display: inline-block;
          padding: 6px 14px;
          border-radius: 999px;
          background: {status_color}22;
          color: {status_color};
          font-weight: bold;
          font-size: 16px;
        }}
        .title {{
          font-size: 24px;
          font-weight: 700;
          margin: 14px 0;
          line-height: 1.4;
        }}
        .price-row {{
          display: flex;
          gap: 16px;
          align-items: baseline;
          margin-bottom: 18px;
        }}
        .price {{
          font-size: 32px;
          font-weight: 800;
          color: #4ADE80;
        }}
        .old-price {{
          font-size: 20px;
          color: #94A3B8;
          text-decoration: line-through;
        }}
        .box {{
          background: #1E293B;
          border-right: 4px solid #38BDF8;
          border-radius: 12px;
          padding: 14px 16px;
          margin-top: 12px;
          font-size: 18px;
          line-height: 1.5;
        }}
      </style>
    </head>
    <body>
      <div class="card">
        <span class="badge">{status_text}</span>
        <div class="title">{deal["title"]}</div>
        <div class="price-row">
          <span class="price">{deal["price"]}</span>
          <span class="old-price">{deal.get("old_price", "")}</span>
          <span>⭐ {deal.get("rating", "4.8")} | 🛒 {deal.get("orders", "+100")}</span>
        </div>
        <div class="box"><b>✓ أعجب المشترين:</b> {deal["pros"]}</div>
        <div class="box" style="border-color:#FBBF24;"><b>! ملاحظة متكررة:</b> {deal["cons"]}</div>
        <div class="box" style="border-color:#22C55E;"><b>⚡ تنبيه الشراء:</b> {deal["tip"]}</div>
      </div>
    </body>
    </html>
    """


async def render_card_png(html_content: str, output_path: str = "card.png") -> str:
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1020, "height": 720}, device_scale_factor=2)
        await page.set_content(html_content, wait_until="load")
        await page.screenshot(path=output_path, full_page=True)
        await browser.close()
    return output_path


def send_photo_to_channel(image_path: str, caption: str):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    with open(image_path, "rb") as img:
        response = requests.post(
            url,
            data={
                "chat_id": CHANNEL_ID,
                "caption": caption,
                "parse_mode": "HTML",
            },
            files={"photo": img},
            timeout=30,
        )
    response.raise_for_status()
    return response.json()


async def main():
    # مؤقتاً: بيانات تجريبية حتى نربط دالة جلب المنتج من Portals API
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
        "link": "https://s.click.aliexpress.com/example",
    }

    html = build_card_html(sample_deal)
    image_path = await render_card_png(html, "card.png")

    caption = (
        f"<b>{sample_deal['title']}</b>\n"
        f"السعر: <b>{sample_deal['price']}</b>\n"
        f"<a href=\"{sample_deal['link']}\">رابط الشراء المباشر</a>"
    )
    send_photo_to_channel(image_path, caption)
    print("تم توليد البطاقة وإرسالها بنجاح.")


if __name__ == "__main__":
    asyncio.run(main())
