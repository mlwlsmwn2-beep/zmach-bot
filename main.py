import os
import json
import time
import html
import threading
from collections import Counter
from datetime import datetime, timezone, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler

import telebot
from telebot import types

# =====================================================================
#  הגדרות
# =====================================================================
BOT_TOKEN = os.environ.get("BOT_TOKEN")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID")
DATA_FILE = os.environ.get("DATA_FILE", "data.json")

if not BOT_TOKEN:
    raise ValueError("חסר BOT_TOKEN במשתני הסביבה")
if not ADMIN_CHAT_ID:
    raise ValueError("חסר ADMIN_CHAT_ID במשתני הסביבה")

ADMIN_KEY = str(ADMIN_CHAT_ID).strip()
bot = telebot.TeleBot(BOT_TOKEN)

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Asia/Jerusalem")
except Exception:
    TZ = timezone(timedelta(hours=2))

# =====================================================================
#  טקסטים
# =====================================================================
WELCOME = (
    "🍄💙 ברוכים הבאים לבית של הדרדסים! 💙🍄\n\n"
    "שמחים שהגעתם אלינו 🌿\n"
    "כאן מזמינים בקלות, בנעימות ובלי כאב ראש — הכול דרך הצ'אט הזה."
)

WHY_US = (
    "✨ למה אנחנו?\n\n"
    "🛡️ אמינות — מה שמבטיחים, מקיימים.\n"
    "🌟 איכות — רק מוצרים שהיינו קונים בעצמנו.\n"
    "🤝 שירות — אנחנו לצידכם מההזמנה ועד הדלת.\n\n"
    "על אמינות, איכות ושירות — אנחנו לא מתפשרים. 💙"
)

VERIFY_INTRO = (
    "כדי לשמור על כולם ולוודא שכל הזמנה אמינה, אנחנו מבקשים אימות קצר (דקה אחת).\n"
    "התמונות נשלחות להנהלה בלבד, לצורך אימות.\n\n"
    "📸 שלב 1 מתוך 2:\n"
    "שלחו תמונה ברורה של תעודת הזהות (הצד עם הפרטים והתמונה)."
)

ASK_SELFIE = (
    "👍 קיבלנו!\n\n"
    "🤳 שלב 2 מתוך 2:\n"
    "עכשיו סלפי שלכם — פנים גלויות ובתאורה טובה. "
    "אפשר להחזיק את התעודה ליד הפנים."
)

SENT_FOR_REVIEW = (
    "✅ תודה! הבקשה נשלחה לבדיקה.\n"
    "נעדכן אתכם כאן ברגע שהאימות יאושר — בדרך כלל זה לוקח זמן קצר."
)

DEFAULT_PRODUCTS = {
    "p1": {"name": "פותוס", "price": 45, "category": "עציצי בית", "on_deal": False, "deal_price": None},
    "p2": {"name": "מונסטרה", "price": 120, "category": "עציצי בית", "on_deal": False, "deal_price": None},
    "p3": {"name": "לבנדר", "price": 30, "category": "צמחי גינה", "on_deal": False, "deal_price": None},
    "p4": {"name": "רוזמרין", "price": 25, "category": "צמחי גינה", "on_deal": False, "deal_price": None},
}

DEFAULT_MENU = [
    {"id": "products", "kind": "products", "title": "🌱 מוצרים"},
    {"id": "deals", "kind": "deals", "title": "🔥 מבצעים"},
    {"id": "featured", "kind": "text", "title": "⭐ הנבחרים שלנו",
     "text": "הנבחרים שלנו כרגע:\n🌿 מונסטרה - 120₪\n🌿 פותוס - 45₪"},
    {"id": "orders", "kind": "orders", "title": "📦 ההזמנות שלי"},
    {"id": "rep", "kind": "rep", "title": "💬 לדבר עם נציג"},
    {"id": "why", "kind": "text", "title": "🛡️ למה אנחנו", "text": WHY_US},
    {"id": "contact", "kind": "text", "title": "📞 יצירת קשר",
     "text": "אפשר לכתוב לנו בכל שעה דרך 'לדבר עם נציג' ונחזור אליכם בהקדם 💙"},
]

STATUS_NEW = "התקבלה"
STATUS_OK = "אושרה"
STATUS_COURIER = "נשלחה לשליח"
STATUS_DONE = "נמסרה"
STATUS_CANCEL = "בוטלה"

# =====================================================================
#  נתונים (נשמרים לקובץ JSON)
# =====================================================================
LOCK = threading.RLock()
DATA = {}


def default_data():
    return {
        "users": {},
        "products": json.loads(json.dumps(DEFAULT_PRODUCTS, ensure_ascii=False)),
        "menu": json.loads(json.dumps(DEFAULT_MENU, ensure_ascii=False)),
        "orders": [],
        "couriers": {},
        "next_order_id": 1,
        "next_product_num": 5,
        "next_courier_num": 1,
    }


def load_data():
    global DATA
    base = default_data()
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        base.update(loaded)
    except FileNotFoundError:
        pass
    except Exception as e:
        print("שגיאה בטעינת הנתונים:", e)
    DATA = base


def save_data():
    with LOCK:
        try:
            tmp = DATA_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(DATA, f, ensure_ascii=False)
            os.replace(tmp, DATA_FILE)
        except Exception as e:
            print("שגיאה בשמירת הנתונים:", e)


load_data()

# מצבים זמניים (בזיכרון בלבד)
carts = {}            # uid -> [pid, ...]
rep_mode = set()      # לקוחות שנמצאים כרגע "בשיחה עם נציג"
admin_state = {"state": None, "tmp": {}, "chat_with": None}
admin_reply_map = {}  # message_id אצל המנהל -> uid של הלקוח
BOT_USERNAME = os.environ.get("BOT_USERNAME", "")

# =====================================================================
#  עזרים
# =====================================================================


def esc(s):
    return html.escape(str(s if s is not None else ""))


def now_str(ts=None):
    dt = datetime.fromtimestamp(ts or time.time(), TZ)
    return dt.strftime("%d/%m/%Y %H:%M")


def is_admin(chat_id):
    return str(chat_id) == ADMIN_KEY


def item_price(p):
    if p.get("on_deal") and p.get("deal_price"):
        return p["deal_price"]
    return p["price"]


def price_label(p):
    if p.get("on_deal") and p.get("deal_price"):
        return f"{p['price']}₪ ➜ 🔥{p['deal_price']}₪"
    return f"{p['price']}₪"


def user_name(u):
    if u.get("name"):
        return u["name"]
    return u.get("tg_name") or u.get("username") or f"לקוח {u['id']}"


def mention(u):
    return f'<a href="tg://user?id={u["id"]}">{esc(user_name(u))}</a>'


def chat_url(u):
    if u.get("username"):
        return f"https://t.me/{u['username']}"
    return f"tg://user?id={u['id']}"


def safe_send(chat_id, text, **kw):
    try:
        return bot.send_message(chat_id, text, **kw)
    except Exception as e:
        print("שליחה נכשלה:", chat_id, e)
        return None


def send_with_fallback(chat_id, text, make_markup, **kw):
    """שולח עם כפתור צ'אט פרטי; אם טלגרם דוחה את הכפתור - שולח בלעדיו."""
    try:
        return bot.send_message(chat_id, text, reply_markup=make_markup(True), **kw)
    except Exception as e:
        print("שליחה עם כפתור נכשלה, מנסה בלי:", e)
        try:
            return bot.send_message(chat_id, text, reply_markup=make_markup(False), **kw)
        except Exception as e2:
            print("שליחה נכשלה:", e2)
            return None


def edit_with_fallback(chat_id, message_id, text, make_markup, **kw):
    for flag in (True, False):
        try:
            bot.edit_message_text(text, chat_id, message_id, reply_markup=make_markup(flag), **kw)
            return True
        except Exception as e:
            if "not modified" in str(e).lower():
                return True
            print("עריכה נכשלה:", e)
    return False


def get_or_create_user(tg_user):
    uid = str(tg_user.id)
    with LOCK:
        rec = DATA["users"].get(uid)
        is_new = rec is None
        if is_new:
            rec = {
                "id": tg_user.id,
                "status": "id",       # id -> selfie -> pending -> name -> address -> phone -> active / rejected
                "created": time.time(),
                "name": "", "address": "", "phone": "",
                "id_photo": None, "selfie": None,
            }
            DATA["users"][uid] = rec
        full = " ".join(x for x in [tg_user.first_name, tg_user.last_name] if x)
        rec["tg_name"] = full
        rec["username"] = tg_user.username or ""
        save_data()
    return rec, is_new


def get_user(uid):
    return DATA["users"].get(str(uid))


# =====================================================================
#  מקלדות
# =====================================================================


def main_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    titles = [m["title"] for m in DATA["menu"]]
    for i in range(0, len(titles), 2):
        markup.add(*[types.KeyboardButton(t) for t in titles[i:i + 2]])
    return markup


BTN_DASH = "📊 דשבורד"
BTN_CUSTOMERS = "👥 לקוחות"
BTN_ORDERS = "🧾 הזמנות"
BTN_PRODUCTS = "🛍️ מוצרים"
BTN_COURIERS = "🚚 שליחים"
BTN_MENU = "🍽️ תפריט לקוחות"
BTN_PENDING = "⏳ ממתינים לאימות"
ADMIN_BUTTONS = [BTN_DASH, BTN_CUSTOMERS, BTN_ORDERS, BTN_PRODUCTS, BTN_COURIERS, BTN_MENU, BTN_PENDING]


def admin_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add(types.KeyboardButton(BTN_DASH), types.KeyboardButton(BTN_CUSTOMERS))
    markup.add(types.KeyboardButton(BTN_ORDERS), types.KeyboardButton(BTN_PRODUCTS))
    markup.add(types.KeyboardButton(BTN_COURIERS), types.KeyboardButton(BTN_MENU))
    markup.add(types.KeyboardButton(BTN_PENDING))
    return markup


def chat_row(u, with_url):
    """שורת כפתורים: צ'אט פרטי + צ'אט כאן בבוט."""
    row = []
    if with_url:
        row.append(types.InlineKeyboardButton("💬 צ'אט פרטי בטלגרם", url=chat_url(u)))
    row.append(types.InlineKeyboardButton("💬 צ'אט כאן", callback_data=f"chat_{u['id']}"))
    return row


# =====================================================================
#  /start ותהליך האימות של הלקוח
# =====================================================================


def lead_notification(u):
    uname = f"@{esc(u['username'])}" if u.get("username") else "אין שם משתמש"
    text = (
        "🆕 <b>ליד חדש נכנס לבוט!</b>\n\n"
        f"👤 {mention(u)}\n"
        f"🔗 {uname}\n"
        f"🆔 <code>{u['id']}</code>\n"
        f"🕐 {now_str(u['created'])}"
    )

    def mk(w):
        m = types.InlineKeyboardMarkup()
        m.row(*chat_row(u, w))
        return m

    sent = send_with_fallback(ADMIN_CHAT_ID, text, mk, parse_mode="HTML")
    if sent:
        admin_reply_map[sent.message_id] = u["id"]


def send_step_prompt(u):
    """שולח ללקוח את ההנחיה של השלב שבו הוא נמצא."""
    uid = u["id"]
    st = u["status"]
    if st == "id":
        safe_send(uid, VERIFY_INTRO, reply_markup=types.ReplyKeyboardRemove())
    elif st == "selfie":
        safe_send(uid, ASK_SELFIE)
    elif st == "pending":
        safe_send(uid, "⏳ הבקשה שלכם בבדיקה אצלנו. נעדכן כאן ברגע שהאימות יאושר 💙")
    elif st == "name":
        safe_send(uid, "מה השם המלא שלכם?", reply_markup=types.ReplyKeyboardRemove())
    elif st == "address":
        safe_send(uid, "מה כתובת המשלוח? (רחוב, מספר, עיר)")
    elif st == "phone":
        extra = ""
        if u.get("username"):
            extra = "\n(אפשר גם לכתוב 'דלג' ונדבר איתכם בטלגרם)"
        safe_send(uid, "ומספר טלפון ליצירת קשר?" + extra)
    elif st == "rejected":
        u["status"] = "id"
        save_data()
        send_step_prompt(u)


@bot.message_handler(commands=["start"])
def cmd_start(m):
    chat_id = m.chat.id
    parts = (m.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ""

    # הצטרפות שליח דרך קישור
    if payload.startswith("courier_"):
        join_courier(m, payload.replace("courier_", "", 1))
        return

    if is_admin(chat_id):
        admin_state["state"] = None
        admin_state["chat_with"] = None
        safe_send(
            chat_id,
            "👑 שלום מנהל! זה לוח הניהול שלך.\nבחר פעולה מהכפתורים למטה.\n\n"
            "💡 כדי לראות איך הלקוחות רואים את הבוט — היכנס אליו מחשבון טלגרם אחר.",
            reply_markup=admin_menu(),
        )
        return

    u, is_new = get_or_create_user(m.from_user)
    rep_mode.discard(u["id"])
    if is_new:
        lead_notification(u)

    if u["status"] == "active":
        safe_send(chat_id, f"שלום שוב {esc(user_name(u))}! 💙\nבחרו אפשרות מהתפריט:", reply_markup=main_menu())
        return

    if u["status"] in ("id", "rejected"):
        safe_send(chat_id, WELCOME)
        safe_send(chat_id, WHY_US)
    send_step_prompt(u)


def join_courier(m, code):
    with LOCK:
        cour = next((c for c in DATA["couriers"].values() if c.get("code") == code), None)
        if not cour:
            safe_send(m.chat.id, "הקישור לא תקין או שפג תוקפו.")
            return
        cour["chat_id"] = m.chat.id
        save_data()
    safe_send(m.chat.id, f"🚚 שלום {esc(cour['name'])}! הוגדרת כשליח. הזמנות למשלוח יגיעו אליך כאן.")
    safe_send(ADMIN_CHAT_ID, f"✅ השליח {esc(cour['name'])} התחבר בהצלחה.", parse_mode="HTML")


def customer_registration(m, u):
    """מטפל בהודעות בשלבי ההרשמה. מחזיר True אם טופל."""
    st = u["status"]
    uid = u["id"]

    if st in ("id", "selfie"):
        file_id = None
        if m.content_type == "photo":
            file_id = m.photo[-1].file_id
        elif m.content_type == "document" and (m.document.mime_type or "").startswith("image/"):
            file_id = m.document.file_id
        if not file_id:
            safe_send(uid, "צריך לשלוח תמונה 📸 (לא טקסט).")
            return True
        if st == "id":
            u["id_photo"] = file_id
            u["status"] = "selfie"
            save_data()
            send_step_prompt(u)
        else:
            u["selfie"] = file_id
            u["status"] = "pending"
            save_data()
            safe_send(uid, SENT_FOR_REVIEW)
            notify_admin_verification(u)
        return True

    if st == "pending":
        safe_send(uid, "⏳ הבקשה שלכם בבדיקה. נעדכן ברגע שתאושר 💙")
        return True

    if st in ("name", "address", "phone"):
        if m.content_type != "text":
            safe_send(uid, "אפשר לכתוב כאן בטקסט 🙂")
            return True
        text = m.text.strip()
        if st == "name":
            u["name"] = text
            u["status"] = "address"
        elif st == "address":
            u["address"] = text
            u["status"] = "phone"
        else:
            if text == "דלג" and u.get("username"):
                u["phone"] = ""
            else:
                u["phone"] = text
            u["status"] = "active"
        save_data()
        if u["status"] == "active":
            finish_registration(u)
        else:
            send_step_prompt(u)
        return True

    return False


def notify_admin_verification(u):
    try:
        bot.send_photo(ADMIN_CHAT_ID, u["id_photo"], caption=f"🪪 תעודת זהות — {user_name(u)}")
        cap = (
            f"🤳 סלפי — {user_name(u)}\n"
            f"@{u['username']}" if u.get("username") else f"🤳 סלפי — {user_name(u)}"
        )
    except Exception as e:
        print("שליחת תמונות למנהל נכשלה:", e)
        cap = f"🤳 סלפי — {user_name(u)}"

    def mk(w):
        mk_ = types.InlineKeyboardMarkup()
        mk_.row(
            types.InlineKeyboardButton("✅ אשר", callback_data=f"ver_ok_{u['id']}"),
            types.InlineKeyboardButton("❌ דחה", callback_data=f"ver_no_{u['id']}"),
        )
        mk_.row(*chat_row(u, w))
        return mk_

    try:
        sent = bot.send_photo(ADMIN_CHAT_ID, u["selfie"], caption=cap, reply_markup=mk(True))
    except Exception:
        try:
            sent = bot.send_photo(ADMIN_CHAT_ID, u["selfie"], caption=cap, reply_markup=mk(False))
        except Exception as e:
            print("שליחת סלפי נכשלה:", e)
            sent = None
    if sent:
        admin_reply_map[sent.message_id] = u["id"]


def finish_registration(u):
    uid = u["id"]
    safe_send(
        uid,
        f"🎉 מעולה {esc(u['name'])}, סיימנו! עכשיו אפשר להזמין, לדבר עם נציג ועוד.\nבחרו אפשרות מהתפריט:",
        reply_markup=main_menu(),
    )
    uname = f"@{esc(u['username'])}" if u.get("username") else "אין שם משתמש"
    text = (
        "✅ <b>לקוח חדש אומת ונכנס למערכת</b>\n\n"
        f"👤 {mention(u)}\n"
        f"🔗 {uname}\n"
        f"📞 {esc(u['phone']) or '—'}\n"
        f"📍 {esc(u['address'])}\n"
        f"🆔 <code>{u['id']}</code>"
    )

    def mk(w):
        m = types.InlineKeyboardMarkup()
        m.row(*chat_row(u, w))
        m.row(types.InlineKeyboardButton("📋 כרטיס לקוח", callback_data=f"cust_{u['id']}"))
        return m

    sent = send_with_fallback(ADMIN_CHAT_ID, text, mk, parse_mode="HTML")
    if sent:
        admin_reply_map[sent.message_id] = u["id"]


# =====================================================================
#  צד לקוח - תפריט והזמנות
# =====================================================================


def cart_summary(uid):
    cart = carts.get(uid, [])
    counts = Counter(cart)
    lines, total = [], 0
    for pid, qty in counts.items():
        p = DATA["products"].get(pid)
        if not p:
            continue
        sub = item_price(p) * qty
        total += sub
        lines.append(f"• {esc(p['name'])} ×{qty} — {sub}₪")
    return lines, total


def show_products(uid):
    markup = types.InlineKeyboardMarkup()
    if not DATA["products"]:
        safe_send(uid, "אין כרגע מוצרים זמינים.")
        return
    for pid, p in DATA["products"].items():
        markup.add(types.InlineKeyboardButton(
            f"{p['name']} — {price_label(p)} ({p['category']})", callback_data=f"add_{pid}"))
    safe_send(uid, "בחרו מוצרים להוספה להזמנה:", reply_markup=markup)


def show_deals(uid):
    deals = [p for p in DATA["products"].values() if p.get("on_deal") and p.get("deal_price")]
    if not deals:
        safe_send(uid, "אין כרגע מבצעים פעילים, חזרו לבדוק בקרוב! 🌸")
        return
    text = "🔥 המבצעים שלנו כרגע:\n\n"
    for p in deals:
        text += f"🌿 {p['name']} — {p['price']}₪ ➜ {p['deal_price']}₪\n"
    safe_send(uid, text)


def customer_order_text(o):
    lines = [f"• {esc(i['name'])} ×{i['qty']} — {i['price'] * i['qty']}₪" for i in o["items"]]
    return (f"🧾 <b>הזמנה #{o['id']}</b> — {esc(o['status'])}\n"
            + "\n".join(lines) + f"\n💰 סה״כ: {o['total']}₪ (מזומן לשליח)")


def show_my_orders(uid):
    mine = [o for o in DATA["orders"] if o["user_id"] == uid]
    if not mine:
        safe_send(uid, "עדיין אין לכם הזמנות 🙂")
        return
    safe_send(uid, "\n\n".join(customer_order_text(o) for o in mine[-10:]), parse_mode="HTML")


def start_rep(uid):
    rep_mode.add(uid)
    safe_send(uid, "💬 אפשר לכתוב כאן את ההודעה שלכם — היא תגיע ישירות לנציג, ונחזור אליכם בהקדם 🙋")


def forward_customer_message(m, u):
    """מעביר הודעת לקוח למנהל (כמו וואטסאפ) עם אפשרות מענה ב-Reply."""
    header = f"💬 <b>{esc(user_name(u))}</b>" + (f" (@{esc(u['username'])})" if u.get("username") else "")

    def mk(w):
        mk_ = types.InlineKeyboardMarkup()
        mk_.row(*chat_row(u, w))
        return mk_

    sent = send_with_fallback(ADMIN_CHAT_ID, header, mk, parse_mode="HTML")
    if sent:
        admin_reply_map[sent.message_id] = u["id"]
    try:
        cp = bot.copy_message(ADMIN_CHAT_ID, m.chat.id, m.message_id)
        admin_reply_map[cp.message_id] = u["id"]
    except Exception as e:
        print("העתקת הודעה נכשלה:", e)
    # אם המנהל במצב צ'אט פעיל עם הלקוח - אין צורך בהודעת אישור נוספת


def route_customer(m, u):
    if customer_registration(m, u):
        return
    if u["status"] != "active":
        return
    uid = u["id"]
    text = (m.text or "").strip() if m.content_type == "text" else ""

    item = next((x for x in DATA["menu"] if x["title"] == text), None)
    if item:
        rep_mode.discard(uid)
        kind = item["kind"]
        if kind == "products":
            show_products(uid)
        elif kind == "deals":
            show_deals(uid)
        elif kind == "orders":
            show_my_orders(uid)
        elif kind == "rep":
            start_rep(uid)
        else:
            safe_send(uid, item.get("text") or "—")
        return

    # הודעה חופשית -> לנציג (גם בלי ללחוץ על הכפתור)
    first_time = uid not in rep_mode
    rep_mode.add(uid)
    forward_customer_message(m, u)
    if first_time:
        safe_send(uid, "ההודעה הועברה לנציג, נחזור אליכם בהקדם 🙂")


# ---------- עגלה והזמנה ----------

def place_order(u):
    uid = u["id"]
    cart = carts.get(uid, [])
    counts = Counter(cart)
    items, total = [], 0
    for pid, qty in counts.items():
        p = DATA["products"].get(pid)
        if not p:
            continue
        price = item_price(p)
        items.append({"name": p["name"], "price": price, "qty": qty})
        total += price * qty
    if not items:
        return None
    with LOCK:
        o = {
            "id": DATA["next_order_id"],
            "user_id": uid,
            "items": items,
            "total": total,
            "status": STATUS_NEW,
            "created": time.time(),
            "courier": None,
        }
        DATA["next_order_id"] += 1
        DATA["orders"].append(o)
        save_data()
    carts[uid] = []
    return o


def admin_order_text(o):
    u = get_user(o["user_id"]) or {"id": o["user_id"]}
    lines = [f"• {esc(i['name'])} ×{i['qty']} — {i['price'] * i['qty']}₪" for i in o["items"]]
    uname = f"@{esc(u['username'])}" if u.get("username") else "אין שם משתמש"
    courier = ""
    if o.get("courier"):
        courier = f"\n🚚 שליח: {esc(o['courier'])}"
    return (
        f"🧾 <b>הזמנה #{o['id']}</b> — <b>{esc(o['status'])}</b>\n"
        f"🕐 {now_str(o['created'])}\n\n"
        f"👤 {mention(u) if u.get('tg_name') or u.get('name') else esc(o['user_id'])}\n"
        f"🔗 {uname}\n"
        f"📞 {esc(u.get('phone')) or '—'}\n"
        f"📍 {esc(u.get('address')) or '—'}\n\n"
        "🛒 מה הוזמן:\n" + "\n".join(lines) + "\n\n"
        f"💰 <b>סה״כ לתשלום: {o['total']}₪</b> (מזומן)" + courier
    )


def order_markup(o, with_url):
    u = get_user(o["user_id"]) or {"id": o["user_id"]}
    m = types.InlineKeyboardMarkup()
    closed = o["status"] in (STATUS_DONE, STATUS_CANCEL)
    if not closed:
        if o["status"] == STATUS_NEW:
            m.row(types.InlineKeyboardButton("✅ אשר ללקוח", callback_data=f"o_ok_{o['id']}"))
        m.row(types.InlineKeyboardButton("🚚 שלח לשליח", callback_data=f"o_cour_{o['id']}"))
    m.row(*chat_row(u, with_url))
    if not closed:
        m.row(
            types.InlineKeyboardButton("✔️ נמסרה", callback_data=f"o_done_{o['id']}"),
            types.InlineKeyboardButton("❌ בטל", callback_data=f"o_cancel_{o['id']}"),
        )
    return m


def refresh_admin_order(o, chat_id, message_id):
    edit_with_fallback(chat_id, message_id, admin_order_text(o), lambda w: order_markup(o, w), parse_mode="HTML")


def courier_text(o):
    u = get_user(o["user_id"]) or {}
    lines = [f"• {esc(i['name'])} ×{i['qty']}" for i in o["items"]]
    return (
        f"🚚 <b>משלוח חדש — הזמנה #{o['id']}</b>\n\n"
        f"👤 {esc(user_name(u)) if u else ''}\n"
        f"📞 {esc(u.get('phone')) or '—'}\n"
        f"📍 {esc(u.get('address')) or '—'}\n\n"
        + "\n".join(lines) + "\n\n"
        f"💰 <b>לגבות במזומן: {o['total']}₪</b>"
    )


def find_order(oid):
    return next((o for o in DATA["orders"] if o["id"] == int(oid)), None)


# =====================================================================
#  צד מנהל
# =====================================================================


def dashboard_text():
    users = list(DATA["users"].values())
    orders = DATA["orders"]
    active = [o for o in orders if o["status"] != STATUS_CANCEL]
    done = [o for o in orders if o["status"] == STATUS_DONE]
    open_ = [o for o in orders if o["status"] in (STATUS_NEW, STATUS_OK, STATUS_COURIER)]
    cnt = Counter(u["status"] for u in users)
    waiting = cnt.get("pending", 0)
    in_reg = sum(cnt.get(s, 0) for s in ("id", "selfie", "name", "address", "phone"))
    return (
        "📊 <b>דשבורד</b>\n\n"
        f"👥 לידים שנכנסו: <b>{len(users)}</b>\n"
        f"✅ לקוחות מאומתים: <b>{cnt.get('active', 0)}</b>\n"
        f"⏳ ממתינים לאישורך: <b>{waiting}</b>\n"
        f"📝 באמצע הרשמה: {in_reg}\n"
        f"🚫 נדחו: {cnt.get('rejected', 0)}\n\n"
        f"🧾 הזמנות: <b>{len(orders)}</b> (פתוחות: {len(open_)}, נמסרו: {len(done)})\n"
        f"💰 נמסרו ושולמו: <b>{sum(o['total'] for o in done)}₪</b>\n"
        f"🕓 בדרך / ממתין לגבייה: <b>{sum(o['total'] for o in open_)}₪</b>\n"
        f"📈 סה״כ הזמנות (ללא ביטולים): {sum(o['total'] for o in active)}₪"
    )


def show_customers(chat_id):
    users = sorted(DATA["users"].values(), key=lambda x: x["created"], reverse=True)[:40]
    if not users:
        safe_send(chat_id, "עדיין אין לקוחות.")
        return
    icons = {"active": "✅", "pending": "⏳", "rejected": "🚫"}
    m = types.InlineKeyboardMarkup()
    for u in users:
        m.add(types.InlineKeyboardButton(
            f"{icons.get(u['status'], '📝')} {user_name(u)}", callback_data=f"cust_{u['id']}"))
    safe_send(chat_id, "👥 הלקוחות שלך (מהחדש לישן):", reply_markup=m)


def customer_card(u):
    orders = [o for o in DATA["orders"] if o["user_id"] == u["id"]]
    spent = sum(o["total"] for o in orders if o["status"] != STATUS_CANCEL)
    labels = {"active": "מאומת ✅", "pending": "ממתין לאימות ⏳", "rejected": "נדחה 🚫"}
    uname = f"@{esc(u['username'])}" if u.get("username") else "אין שם משתמש"
    text = (
        f"📋 <b>כרטיס לקוח</b>\n\n"
        f"👤 {mention(u)}\n"
        f"🔗 {uname}\n"
        f"📞 {esc(u.get('phone')) or '—'}\n"
        f"📍 {esc(u.get('address')) or '—'}\n"
        f"📌 סטטוס: {labels.get(u['status'], 'בהרשמה 📝')}\n"
        f"🕐 נכנס: {now_str(u['created'])}\n\n"
    )
    if orders:
        text += f"🧾 <b>הזמנות ({len(orders)})</b>\n"
        for o in orders:
            items = ", ".join(f"{i['name']}×{i['qty']}" for i in o["items"])
            text += f"#{o['id']} • {esc(items)} • {o['total']}₪ • {esc(o['status'])}\n"
        text += f"\n💰 <b>סה״כ הוזמן: {spent}₪</b>"
    else:
        text += "עדיין לא הזמין."
    return text


def show_orders_admin(chat_id):
    orders = DATA["orders"]
    if not orders:
        safe_send(chat_id, "אין הזמנות עדיין.")
        return
    recent = orders[-8:]
    safe_send(chat_id, f"🧾 {len(recent)} ההזמנות האחרונות (מתוך {len(orders)}):")
    for o in recent:
        send_with_fallback(chat_id, admin_order_text(o), lambda w, o=o: order_markup(o, w), parse_mode="HTML")


def show_pending(chat_id):
    pend = [u for u in DATA["users"].values() if u["status"] == "pending"]
    if not pend:
        safe_send(chat_id, "אין כרגע לקוחות שממתינים לאימות 👌")
        return
    for u in pend:
        notify_admin_verification(u)


# ---------- ניהול מוצרים ----------

def admin_products_markup():
    m = types.InlineKeyboardMarkup()
    for pid, p in DATA["products"].items():
        m.add(types.InlineKeyboardButton(f"{p['name']} — {price_label(p)}", callback_data="noop"))
        row = [
            types.InlineKeyboardButton("✏️ שם", callback_data=f"editname_{pid}"),
            types.InlineKeyboardButton("💰 מחיר", callback_data=f"editprice_{pid}"),
        ]
        if p.get("on_deal"):
            row.append(types.InlineKeyboardButton("❌ כבה מבצע", callback_data=f"dealoff_{pid}"))
        else:
            row.append(types.InlineKeyboardButton("🔥 מבצע", callback_data=f"dealon_{pid}"))
        row.append(types.InlineKeyboardButton("🗑️", callback_data=f"pdel_{pid}"))
        m.row(*row)
    m.add(types.InlineKeyboardButton("➕ הוסף מוצר", callback_data="addproduct"))
    return m


def show_products_admin(chat_id):
    safe_send(chat_id, "🛍️ ניהול מוצרים:", reply_markup=admin_products_markup())


# ---------- ניהול שליחים ----------

def couriers_markup():
    m = types.InlineKeyboardMarkup()
    for cid, c in DATA["couriers"].items():
        status = "✅ מחובר" if c.get("chat_id") else "⏳ ממתין להתחברות"
        m.row(
            types.InlineKeyboardButton(f"🚚 {c['name']} — {status}", callback_data=f"crinfo_{cid}"),
            types.InlineKeyboardButton("🗑️", callback_data=f"crdel_{cid}"),
        )
    m.add(types.InlineKeyboardButton("➕ הוסף שליח", callback_data="cr_add"))
    return m


def show_couriers(chat_id):
    safe_send(chat_id, "🚚 מאגר השליחים שלך:", reply_markup=couriers_markup())


def bot_username():
    global BOT_USERNAME
    if not BOT_USERNAME:
        try:
            BOT_USERNAME = bot.get_me().username
        except Exception:
            BOT_USERNAME = "ZmachAmiti_bot"
    return BOT_USERNAME


# ---------- ניהול תפריט הלקוחות (7 כפתורים) ----------

def menu_admin_markup():
    m = types.InlineKeyboardMarkup()
    for i, item in enumerate(DATA["menu"]):
        m.add(types.InlineKeyboardButton(f"{i + 1}. {item['title']}", callback_data="noop"))
        row = [types.InlineKeyboardButton("✏️ שם הכפתור", callback_data=f"mn_name_{i}")]
        if item["kind"] == "text":
            row.append(types.InlineKeyboardButton("📝 תוכן", callback_data=f"mn_text_{i}"))
        m.row(*row)
    return m


def show_menu_admin(chat_id):
    safe_send(chat_id, "🍽️ 7 כפתורי התפריט שהלקוחות רואים.\nאפשר לשנות שם לכל כפתור, ותוכן לכפתורי הטקסט:",
              reply_markup=menu_admin_markup())


# ---------- מצבי קלט של המנהל ----------

def handle_admin_state(m):
    st = admin_state["state"]
    text = (m.text or "").strip()
    tmp = admin_state["tmp"]

    if st.startswith("editname:"):
        pid = st.split(":", 1)[1]
        if pid in DATA["products"]:
            DATA["products"][pid]["name"] = text
            save_data()
        admin_state["state"] = None
        safe_send(m.chat.id, "✅ השם עודכן", reply_markup=admin_products_markup())
    elif st.startswith("editprice:") or st.startswith("dealprice:"):
        kind, pid = st.split(":", 1)
        try:
            val = int(text)
        except ValueError:
            safe_send(m.chat.id, "צריך לשלוח מספר בלבד, נסה שוב (או /cancel):")
            return
        if pid in DATA["products"]:
            if kind == "editprice":
                DATA["products"][pid]["price"] = val
            else:
                DATA["products"][pid]["deal_price"] = val
                DATA["products"][pid]["on_deal"] = True
            save_data()
        admin_state["state"] = None
        safe_send(m.chat.id, "✅ עודכן", reply_markup=admin_products_markup())
    elif st == "np_name":
        tmp["name"] = text
        admin_state["state"] = "np_price"
        safe_send(m.chat.id, "מחיר המוצר (מספר):")
    elif st == "np_price":
        try:
            tmp["price"] = int(text)
        except ValueError:
            safe_send(m.chat.id, "צריך מספר, נסה שוב:")
            return
        admin_state["state"] = "np_cat"
        safe_send(m.chat.id, "קטגוריה (למשל: עציצי בית / צמחי גינה):")
    elif st == "np_cat":
        with LOCK:
            pid = f"p{DATA['next_product_num']}"
            DATA["next_product_num"] += 1
            DATA["products"][pid] = {
                "name": tmp["name"], "price": tmp["price"], "category": text,
                "on_deal": False, "deal_price": None,
            }
            save_data()
        admin_state["state"] = None
        safe_send(m.chat.id, f"✅ המוצר {tmp['name']} נוסף", reply_markup=admin_products_markup())
    elif st == "cr_name":
        with LOCK:
            cid = f"c{DATA['next_courier_num']}"
            DATA["next_courier_num"] += 1
            code = os.urandom(4).hex()
            DATA["couriers"][cid] = {"name": text, "chat_id": None, "code": code}
            save_data()
        admin_state["state"] = None
        link = f"https://t.me/{bot_username()}?start=courier_{code}"
        safe_send(
            m.chat.id,
            f"✅ השליח {text} נוסף.\n\nשלח לו את הקישור הזה — כשילחץ עליו הוא יתחבר למערכת ויקבל משלוחים:\n{link}",
            reply_markup=couriers_markup(),
            disable_web_page_preview=True,
        )
    elif st.startswith("mn_name:"):
        i = int(st.split(":", 1)[1])
        titles = [x["title"] for x in DATA["menu"]]
        if text in titles and titles[i] != text:
            safe_send(m.chat.id, "כבר יש כפתור בשם הזה, בחר שם אחר:")
            return
        DATA["menu"][i]["title"] = text
        save_data()
        admin_state["state"] = None
        safe_send(m.chat.id, "✅ שם הכפתור עודכן", reply_markup=menu_admin_markup())
    elif st.startswith("mn_text:"):
        i = int(st.split(":", 1)[1])
        DATA["menu"][i]["text"] = m.text
        save_data()
        admin_state["state"] = None
        safe_send(m.chat.id, "✅ התוכן עודכן", reply_markup=menu_admin_markup())


def relay_admin_to_customer(m, uid):
    try:
        bot.copy_message(uid, m.chat.id, m.message_id)
        bot.send_message(m.chat.id, "נשלח ללקוח ✅")
    except Exception as e:
        print("שליחה ללקוח נכשלה:", e)
        bot.send_message(m.chat.id, "לא הצלחתי לשלוח ללקוח (אולי חסם את הבוט).")


def route_admin(m):
    text = (m.text or "").strip() if m.content_type == "text" else ""
    chat_id = m.chat.id

    if text == "/cancel" or text == "/end":
        admin_state["state"] = None
        admin_state["chat_with"] = None
        safe_send(chat_id, "בוטל ✅", reply_markup=admin_menu())
        return

    # מענה ב-Reply (כמו וואטסאפ)
    if m.reply_to_message is not None:
        uid = admin_reply_map.get(m.reply_to_message.message_id)
        if uid:
            relay_admin_to_customer(m, uid)
            return

    is_cmd = text.startswith("/") or text in ADMIN_BUTTONS

    # קלט למצב עריכה
    if admin_state["state"] and not is_cmd and m.content_type == "text":
        handle_admin_state(m)
        return

    if text in ("/admin", BTN_DASH, "/dashboard"):
        safe_send(chat_id, dashboard_text(), parse_mode="HTML")
    elif text in (BTN_CUSTOMERS, "/customers"):
        show_customers(chat_id)
    elif text in (BTN_ORDERS, "/orders"):
        show_orders_admin(chat_id)
    elif text in (BTN_PRODUCTS, "/products"):
        show_products_admin(chat_id)
    elif text == "/addproduct":
        admin_state["state"] = "np_name"
        admin_state["tmp"] = {}
        safe_send(chat_id, "שם המוצר החדש:")
    elif text in (BTN_COURIERS, "/couriers"):
        show_couriers(chat_id)
    elif text in (BTN_MENU, "/menu"):
        show_menu_admin(chat_id)
    elif text in (BTN_PENDING, "/pending"):
        show_pending(chat_id)
    elif admin_state["chat_with"] and not is_cmd:
        relay_admin_to_customer(m, admin_state["chat_with"])
    else:
        safe_send(chat_id, "בחר פעולה מהכפתורים למטה 👇", reply_markup=admin_menu())


# =====================================================================
#  נתבי הודעות וכפתורים
# =====================================================================
ALL_TYPES = ["text", "photo", "document", "voice", "video", "audio", "sticker", "video_note", "location", "contact"]


@bot.message_handler(content_types=ALL_TYPES)
def on_message(m):
    try:
        if is_admin(m.chat.id):
            route_admin(m)
            return
        if m.chat.type != "private":
            return
        # שליחים לא נרשמים כלקוחות
        if any(c.get("chat_id") == m.chat.id for c in DATA["couriers"].values()):
            safe_send(m.chat.id, "אתה מוגדר כשליח. הזמנות יגיעו אליך כאן 🚚")
            return
        u, is_new = get_or_create_user(m.from_user)
        if is_new:
            lead_notification(u)
        route_customer(m, u)
    except Exception as e:
        print("שגיאה בטיפול בהודעה:", repr(e))


def answer(call, text=None, alert=False):
    try:
        bot.answer_callback_query(call.id, text, show_alert=alert)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda c: True)
def on_callback(call):
    try:
        data = call.data or ""
        chat_id = call.message.chat.id
        mid = call.message.message_id

        # ---------- לקוח ----------
        if data.startswith("add_"):
            pid = data[4:]
            p = DATA["products"].get(pid)
            u = get_user(chat_id)
            if not p or not u or u["status"] != "active":
                answer(call, "לא ניתן להוסיף")
                return
            carts.setdefault(chat_id, []).append(pid)
            answer(call, f"{p['name']} נוסף ✅")
            lines, total = cart_summary(chat_id)
            m = types.InlineKeyboardMarkup()
            m.add(types.InlineKeyboardButton("🛒 סיום הזמנה", callback_data="checkout"))
            m.add(types.InlineKeyboardButton("➕ להמשיך לבחור", callback_data="continue_shopping"))
            m.add(types.InlineKeyboardButton("🗑️ ניקוי עגלה", callback_data="clearcart"))
            safe_send(chat_id, "🛒 העגלה שלכם:\n" + "\n".join(lines) + f"\n💰 סה״כ: {total}₪",
                      reply_markup=m, parse_mode="HTML")
            return
        if data == "continue_shopping":
            answer(call)
            show_products(chat_id)
            return
        if data == "clearcart":
            carts[chat_id] = []
            answer(call, "העגלה נוקתה")
            return
        if data == "checkout":
            answer(call)
            lines, total = cart_summary(chat_id)
            if not lines:
                safe_send(chat_id, "העגלה ריקה, בחרו קודם מוצרים 🙂")
                return
            u = get_user(chat_id)
            m = types.InlineKeyboardMarkup()
            m.add(types.InlineKeyboardButton("✅ אישור הזמנה", callback_data="confirm_order"))
            m.add(types.InlineKeyboardButton("❌ ביטול", callback_data="clearcart"))
            safe_send(
                chat_id,
                "📋 סיכום ההזמנה:\n" + "\n".join(lines) + f"\n\n💰 סה״כ: {total}₪ (תשלום במזומן לשליח)\n"
                f"📍 משלוח ל: {esc(u.get('address'))}\n📞 {esc(u.get('phone')) or 'נדבר איתכם בטלגרם'}",
                reply_markup=m, parse_mode="HTML")
            return
        if data == "confirm_order":
            u = get_user(chat_id)
            if not u or u["status"] != "active":
                answer(call)
                return
            o = place_order(u)
            answer(call, "ההזמנה נשלחה ✅" if o else "העגלה ריקה")
            if not o:
                return
            safe_send(chat_id, "תודה! ההזמנה התקבלה ✅\n\n" + customer_order_text(o) + "\n\nנחזור אליכם בהקדם לתיאום המשלוח.",
                      parse_mode="HTML", reply_markup=main_menu())
            sent = send_with_fallback(ADMIN_CHAT_ID, admin_order_text(o) + "\n\n👇 השיבו (Reply) להודעה כדי לכתוב ללקוח",
                                      lambda w: order_markup(o, w), parse_mode="HTML")
            if sent:
                admin_reply_map[sent.message_id] = u["id"]
            return

        # ---------- שליח ----------
        if data.startswith("c_done_"):
            o = find_order(data[7:])
            cour = next((c for c in DATA["couriers"].values() if c.get("chat_id") == chat_id), None)
            if not o or not cour:
                answer(call, "לא נמצא")
                return
            o["status"] = STATUS_DONE
            save_data()
            answer(call, "סומן כנמסר ✅")
            try:
                bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
            except Exception:
                pass
            safe_send(ADMIN_CHAT_ID, f"✅ השליח {esc(cour['name'])} סימן שהזמנה #{o['id']} נמסרה ({o['total']}₪).",
                      parse_mode="HTML")
            safe_send(o["user_id"], "📦 ההזמנה נמסרה! תודה שבחרתם בנו 💙")
            return

        # ---------- מכאן ומטה: מנהל בלבד ----------
        if not is_admin(chat_id):
            answer(call)
            return

        if data == "noop":
            answer(call)
            return

        if data.startswith("ver_ok_") or data.startswith("ver_no_"):
            uid = data.split("_", 2)[2]
            u = get_user(uid)
            if not u:
                answer(call, "לא נמצא")
                return
            if data.startswith("ver_ok_"):
                u["status"] = "name"
                save_data()
                answer(call, "אושר ✅")
                safe_send(u["id"], "🎉 האימות אושר! עוד כמה פרטים קצרים ונתחיל.")
                send_step_prompt(u)
                label = "✅ אושר"
            else:
                u["status"] = "rejected"
                save_data()
                answer(call, "נדחה")
                safe_send(u["id"], "לא הצלחנו לאמת את הפרטים. אפשר לנסות שוב — שלחו /start ותמונות ברורות יותר.")
                label = "❌ נדחה"
            try:
                bot.edit_message_caption(f"{call.message.caption or ''}\n\n{label}", chat_id, mid, reply_markup=None)
            except Exception:
                pass
            return

        if data.startswith("chat_"):
            uid = int(data[5:])
            u = get_user(uid)
            admin_state["chat_with"] = uid
            answer(call, "מצב צ'אט פעיל")
            safe_send(chat_id, f"💬 מצב צ'אט עם {user_name(u) if u else uid} פעיל.\n"
                               "כל הודעה שתכתוב עכשיו תישלח אליו. /end לסיום.")
            return

        if data.startswith("cust_"):
            u = get_user(data[5:])
            answer(call)
            if u:
                send_with_fallback(chat_id, customer_card(u),
                                   lambda w: _cust_markup(u, w), parse_mode="HTML")
            return

        # הזמנות
        if data.startswith("o_ok_"):
            o = find_order(data[5:])
            if o:
                o["status"] = STATUS_OK
                save_data()
                safe_send(o["user_id"], f"✅ הזמנה #{o['id']} אושרה ואנחנו מכינים אותה!")
                answer(call, "הלקוח קיבל אישור ✅")
                refresh_admin_order(o, chat_id, mid)
            return
        if data.startswith("o_cour_"):
            o = find_order(data[7:])
            answer(call)
            if not DATA["couriers"]:
                safe_send(chat_id, "אין שליחים במאגר. הוסף שליח דרך '🚚 שליחים'.")
                return
            m = types.InlineKeyboardMarkup()
            for cid, c in DATA["couriers"].items():
                tag = "" if c.get("chat_id") else " (לא מחובר)"
                m.add(types.InlineKeyboardButton(f"🚚 {c['name']}{tag}", callback_data=f"o_send_{o['id']}_{cid}"))
            safe_send(chat_id, f"למי לשלוח את הזמנה #{o['id']}?", reply_markup=m)
            return
        if data.startswith("o_send_"):
            _, _, oid, cid = data.split("_", 3)
            o = find_order(oid)
            c = DATA["couriers"].get(cid)
            if not o or not c:
                answer(call, "לא נמצא")
                return
            if not c.get("chat_id"):
                answer(call, "השליח עדיין לא התחבר דרך הקישור שלו", alert=True)
                return
            km = types.InlineKeyboardMarkup()
            km.add(types.InlineKeyboardButton("✅ נמסר", callback_data=f"c_done_{o['id']}"))
            sent = safe_send(c["chat_id"], courier_text(o), reply_markup=km, parse_mode="HTML")
            if not sent:
                answer(call, "השליחה לשליח נכשלה", alert=True)
                return
            o["status"] = STATUS_COURIER
            o["courier"] = c["name"]
            save_data()
            safe_send(o["user_id"], f"🚚 הזמנה #{o['id']} יצאה אליכם — השליח בדרך!")
            answer(call, "נשלח לשליח ✅")
            safe_send(chat_id, f"🚚 הזמנה #{o['id']} נשלחה ל{esc(c['name'])}.", parse_mode="HTML")
            return
        if data.startswith("o_done_"):
            o = find_order(data[7:])
            if o:
                o["status"] = STATUS_DONE
                save_data()
                safe_send(o["user_id"], "📦 ההזמנה נמסרה! תודה שבחרתם בנו 💙")
                answer(call, "סומן כנמסר")
                refresh_admin_order(o, chat_id, mid)
            return
        if data.startswith("o_cancel_"):
            o = find_order(data[9:])
            if o:
                o["status"] = STATUS_CANCEL
                save_data()
                safe_send(o["user_id"], f"הזמנה #{o['id']} בוטלה. לשאלות אפשר לדבר עם נציג.")
                answer(call, "בוטלה")
                refresh_admin_order(o, chat_id, mid)
            return

        # מוצרים
        if data.startswith("editname_") or data.startswith("editprice_") or data.startswith("dealon_"):
            kind, pid = data.split("_", 1)
            state_name = {"editname": "editname", "editprice": "editprice", "dealon": "dealprice"}[kind]
            admin_state["state"] = f"{state_name}:{pid}"
            answer(call)
            prompts = {"editname": "שלח שם חדש", "editprice": "שלח מחיר חדש (מספר)", "dealon": "שלח מחיר מבצע (מספר)"}
            safe_send(chat_id, f"{prompts[kind]} עבור {DATA['products'][pid]['name']}:")
            return
        if data.startswith("dealoff_"):
            pid = data[8:]
            if pid in DATA["products"]:
                DATA["products"][pid]["on_deal"] = False
                DATA["products"][pid]["deal_price"] = None
                save_data()
            answer(call, "המבצע כובה")
            try:
                bot.edit_message_reply_markup(chat_id, mid, reply_markup=admin_products_markup())
            except Exception:
                pass
            return
        if data == "addproduct":
            admin_state["state"] = "np_name"
            admin_state["tmp"] = {}
            answer(call)
            safe_send(chat_id, "שם המוצר החדש:")
            return
        if data.startswith("pdel_"):
            pid = data[5:]
            p = DATA["products"].get(pid)
            answer(call)
            if p:
                m = types.InlineKeyboardMarkup()
                m.row(types.InlineKeyboardButton("🗑️ כן, מחק", callback_data=f"pdelc_{pid}"),
                      types.InlineKeyboardButton("ביטול", callback_data="noop"))
                safe_send(chat_id, f"למחוק את {p['name']}?", reply_markup=m)
            return
        if data.startswith("pdelc_"):
            DATA["products"].pop(data[6:], None)
            save_data()
            answer(call, "נמחק")
            safe_send(chat_id, "🗑️ המוצר נמחק", reply_markup=admin_products_markup())
            return

        # שליחים
        if data == "cr_add":
            admin_state["state"] = "cr_name"
            answer(call)
            safe_send(chat_id, "שם השליח:")
            return
        if data.startswith("crdel_"):
            DATA["couriers"].pop(data[6:], None)
            save_data()
            answer(call, "השליח הוסר")
            try:
                bot.edit_message_reply_markup(chat_id, mid, reply_markup=couriers_markup())
            except Exception:
                pass
            return
        if data.startswith("crinfo_"):
            c = DATA["couriers"].get(data[7:])
            answer(call)
            if c and not c.get("chat_id"):
                link = f"https://t.me/{bot_username()}?start=courier_{c['code']}"
                safe_send(chat_id, f"הקישור להתחברות של {c['name']}:\n{link}", disable_web_page_preview=True)
            return

        # תפריט לקוחות
        if data.startswith("mn_name_") or data.startswith("mn_text_"):
            kind = "mn_name" if data.startswith("mn_name_") else "mn_text"
            i = int(data.rsplit("_", 1)[1])
            admin_state["state"] = f"{kind}:{i}"
            answer(call)
            what = "שם חדש לכפתור" if kind == "mn_name" else "תוכן חדש (ההודעה שהלקוח יקבל)"
            safe_send(chat_id, f"שלח {what} עבור \"{DATA['menu'][i]['title']}\":")
            return

        answer(call)
    except Exception as e:
        print("שגיאה בכפתור:", repr(e))
        answer(call, "אירעה שגיאה")


def _cust_markup(u, with_url):
    m = types.InlineKeyboardMarkup()
    m.row(*chat_row(u, with_url))
    return m


# =====================================================================
#  שרת בריאות (כדי ש-Render ידע שהשירות חי)
# =====================================================================
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def run_health_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    print("הבוט פעיל ומאזין...")
    bot.infinity_polling(skip_pending=True)
