import os
import io
import re
import json
import time
import html
import signal
import hashlib
import hmac
import secrets
import threading
import urllib.parse
from collections import Counter
from datetime import datetime, timedelta, tzinfo
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

import telebot
from telebot import types

# =====================================================================
#  הגדרות
# =====================================================================
BOT_TOKEN = (os.environ.get("BOT_TOKEN") or "").strip()
ADMIN_CHAT_ID = (os.environ.get("ADMIN_CHAT_ID") or "").strip()
DATA_FILE = os.environ.get("DATA_FILE", "data.json")
BACKUP_FILENAME = "zmach_backup.json"

if not BOT_TOKEN:
    raise ValueError("חסר BOT_TOKEN במשתני הסביבה")
if not ADMIN_CHAT_ID:
    raise ValueError("חסר ADMIN_CHAT_ID במשתני הסביבה")

ADMIN_KEY = ADMIN_CHAT_ID
bot = telebot.TeleBot(BOT_TOKEN)
START_TIME = time.time()


# =====================================================================
#  אזור זמן (ישראל)
# =====================================================================
class _IsraelTZ(tzinfo):
    """גיבוי למקרה שאין מאגר אזורי זמן במערכת."""

    def _last_sunday(self, y, m):
        d = datetime(y, m, 31)
        return d - timedelta(days=(d.weekday() + 1) % 7)

    def _is_dst(self, dt):
        if dt is None:
            return False
        n = dt.replace(tzinfo=None)
        start = (self._last_sunday(n.year, 3) - timedelta(days=2)).replace(hour=2)
        end = self._last_sunday(n.year, 10).replace(hour=2)
        return start <= n < end

    def utcoffset(self, dt):
        return timedelta(hours=3 if self._is_dst(dt) else 2)

    def dst(self, dt):
        return timedelta(hours=1 if self._is_dst(dt) else 0)

    def tzname(self, dt):
        return "IDT" if self._is_dst(dt) else "IST"


try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Asia/Jerusalem")
except Exception:
    TZ = _IsraelTZ()


def local_dt(ts=None):
    return datetime.fromtimestamp(ts if ts else time.time(), TZ)


def now_str(ts=None):
    return local_dt(ts).strftime("%d/%m/%Y %H:%M")


def day_start(days_back=0):
    d = local_dt().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_back)
    return d.timestamp()


# =====================================================================
#  טקסטים
# =====================================================================
WELCOME = (
    "🍄💙 ברוכים הבאים לבוס הגדול! 💙🍄\n\n"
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

DEFAULT_ETA_MSG = (
    "🚗 הזמנה #{id} בדרך אליכם!\n\n"
    "🌿 השליח כבר יצא לדרך — צפי הגעה: עד 45 דקות 💙"
)

DEFAULT_CLOSED_MSG = "🔒 העסק סגור כרגע ולא מקבל הזמנות חדשות. אפשר לדפדף ולחזור אלינו בקרוב — נשמח לראותכם! 💙"

# ---------- אנגלית (לקוח שבחר English) ----------
WELCOME_EN = (
    "🍄💙 Welcome to The Big Boss! 💙🍄\n\n"
    "We're glad you're here 🌿\n"
    "Ordering is easy and hassle-free, and it all happens right in this chat."
)
WHY_US_EN = (
    "✨ Why us?\n\n"
    "🛡️ Reliability: we keep our promises.\n"
    "🌟 Quality: only products we would buy ourselves.\n"
    "🤝 Service: we're with you from the order to your door.\n\n"
    "Reliability, quality and service. No compromises. 💙"
)
VERIFY_INTRO_EN = (
    "To keep everyone safe and make sure every order is genuine, we ask for a short verification (about a minute).\n"
    "The photos are sent to management only, for verification.\n\n"
    "📸 Step 1 of 2:\n"
    "Send a clear photo of your ID (the side with your details and photo)."
)
ASK_SELFIE_EN = (
    "👍 Got it!\n\n"
    "🤳 Step 2 of 2:\n"
    "Now a selfie, with your face visible and in good light. "
    "You can hold your ID next to your face."
)
SENT_FOR_REVIEW_EN = (
    "✅ Thank you! Your request was sent for review.\n"
    "We'll update you here as soon as you're approved. It usually doesn't take long."
)
ETA_MSG_EN = (
    "🚗 Order #{id} is on its way to you!\n\n"
    "🌿 The courier has already left. Estimated arrival: up to 45 minutes 💙"
)
CLOSED_MSG_EN = "🔒 We're closed right now and not taking new orders. Feel free to browse and come back soon! 💙"
MENU_EN = {"products": "🌱 Products", "deals": "🔥 Deals", "featured": "⭐ Our picks", "cart": "🛒 My cart",
           "orders": "📦 My orders", "rep": "💬 Talk to us", "invite": "🎁 Refer a friend", "reviews": "⭐ Reviews"}
STATUS_EN = {"התקבלה": "Received", "אושרה": "Confirmed", "בדרך אליכם": "On its way", "נמסרה": "Delivered"}
WORDS_EN = {"פותוס": "Pothos", "מונסטרה": "Monstera", "לבנדר": "Lavender", "רוזמרין": "Rosemary",
            "צמח מיני במתנה 🌱": "a free mini plant 🌱"}


def is_en(uid):
    u = DATA["users"].get(str(uid)) if uid is not None else None
    return bool(u and u.get("lang") == "en")


def L(uid, he, en):
    """הטקסט בשפה שהלקוח בחר (ברירת מחדל: עברית)."""
    return en if is_en(uid) else he


def pname(p, uid=None):
    if is_en(uid):
        return p.get("name_en") or WORDS_EN.get(p["name"], p["name"])
    return p["name"]


def pdesc(p, uid=None):
    return (is_en(uid) and p.get("desc_en")) or p.get("desc") or ""


def pprice(p, uid=None):
    if p.get("price_text") and is_en(uid):
        return p.get("price_text_en") or p["price_text"]
    return price_label(p)


def gname(g, uid=None):
    return WORDS_EN.get(g, g) if is_en(uid) else g


def item_title(item, uid=None):
    return MENU_EN.get(item.get("kind"), item["title"]) if is_en(uid) else item["title"]


def closed_text(uid):
    own = DATA["settings"].get("closed_msg") or DEFAULT_CLOSED_MSG
    if not is_en(uid):
        return own
    return CLOSED_MSG_EN if own == DEFAULT_CLOSED_MSG else f"{CLOSED_MSG_EN}\n\n{own}"


def eta_text(uid, oid):
    own = DATA["settings"].get("eta_msg") or DEFAULT_ETA_MSG
    if is_en(uid):
        own = ETA_MSG_EN if own == DEFAULT_ETA_MSG else "🚗 Order #{id} is on its way to you!\n\n" + own
    return own.replace("{id}", str(oid))


def lang_button(uid):
    return btn("🇮🇱 עברית", "lang_he") if is_en(uid) else btn("🇬🇧 English", "lang_en")


def lang_kb(uid):
    m = types.InlineKeyboardMarkup()
    m.add(lang_button(uid))
    return m


DEFAULT_PRODUCTS = {
    "p1": {"name": "פותוס", "price": 45, "category": "כללי", "on_deal": False, "deal_price": None,
           "stock": None, "photo": None, "desc": "", "featured": True},
    "p2": {"name": "מונסטרה", "price": 120, "category": "כללי", "on_deal": False, "deal_price": None,
           "stock": None, "photo": None, "desc": "", "featured": True},
    "p3": {"name": "לבנדר", "price": 30, "category": "כללי", "on_deal": False, "deal_price": None,
           "stock": None, "photo": None, "desc": "", "featured": False},
    "p4": {"name": "רוזמרין", "price": 25, "category": "כללי", "on_deal": False, "deal_price": None,
           "stock": None, "photo": None, "desc": "", "featured": False},
}

DEFAULT_MENU = [
    {"id": "products", "kind": "products", "title": "🌱 מוצרים"},
    {"id": "deals", "kind": "deals", "title": "🔥 מבצעים"},
    {"id": "featured", "kind": "featured", "title": "⭐ הנבחרים שלנו"},
    {"id": "cart", "kind": "cart", "title": "🛒 העגלה שלי"},
    {"id": "orders", "kind": "orders", "title": "📦 ההזמנות שלי"},
    {"id": "rep", "kind": "rep", "title": "💬 לדבר עם נציג"},
    {"id": "invite", "kind": "invite", "title": "🎁 חבר מביא חבר"},
    {"id": "reviews", "kind": "reviews", "title": "⭐ ביקורות"},
]

STATUS_NEW = "התקבלה"
STATUS_OK = "אושרה"
STATUS_COURIER = "נשלחה לשליח"
STATUS_DONE = "נמסרה"
STATUS_CANCEL = "בוטלה"
OPEN_STATUSES = (STATUS_NEW, STATUS_OK, STATUS_COURIER)
STAGES = [(STATUS_NEW, "התקבלה"), (STATUS_OK, "אושרה"), (STATUS_COURIER, "בדרך אליכם"), (STATUS_DONE, "נמסרה")]

# =====================================================================
#  נתונים (נשמרים בקובץ + גיבוי אוטומטי מוצמד בטלגרם)
# =====================================================================
LOCK = threading.RLock()
DATA = {}
_backup_lock = threading.Lock()
_backup_state = {"dirty": False}


DEFAULT_QUICK = ["שלום! איך אפשר לעזור? 🌿", "יש במלאי ✅", "אזל כרגע, נעדכן אותך כשיחזור 🌱",
                 "ההזמנה בדרך אליך, תגיע בעוד כ-45 דקות 🚚", "אפשר לשלוח לי כתובת מדויקת?", "תודה רבה! 💙"]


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
        "settings": {"open": True, "closed_msg": DEFAULT_CLOSED_MSG, "low_stock": 3, "eta_msg": DEFAULT_ETA_MSG,
                     "gift_rules": [{"who": "new", "min": 0, "gift": "צמח מיני במתנה 🌱"}], "referral_amount": 50, "panel_pw": None,
                     "quick": DEFAULT_QUICK,
                     "welcome_promo": "",
                     "ad_title": "🌿 הבוס הגדול — מה יש היום", "ad_footer": "🚚 משלוחים עד הבית"},
        "chats": {},
        "reviews": [],
        "targets": {},
        "pending_targets": {},
        "schedules": [],
        "chat_meta": {},
        "sessions": {},
        "meta": {"saved_at": 0, "backup_msg_id": None, "last_backup": 0, "last_daily": "", "chat_seq": 0, "review_seq": 0, "sched_seq": 0},
    }


def normalize(d):
    base = default_data()
    for k, v in base.items():
        if k not in d:
            d[k] = v
    st0 = d["settings"]
    if "gift_rules" not in st0:          # מעבר מהגרסאות הישנות: מתנה אחת → חוקי מתנות
        rules = []
        fg = (st0["first_gift"] if "first_gift" in st0 else "צמח מיני במתנה 🌱") or ""
        if fg.strip() not in ("", "-"):
            rules.append({"who": "new", "min": 0, "gift": fg.strip()})
        og = (st0.get("order_gift") or "").strip()
        if og not in ("", "-"):
            rules.append({"who": "all", "min": 0, "gift": og})
        st0["gift_rules"] = rules
    if not st0.get("reviews_menu_added"):   # כפתור ביקורות בתפריט הלקוח (פעם אחת)
        if not any(x.get("id") == "reviews" for x in d["menu"]):
            d["menu"].append({"id": "reviews", "kind": "reviews", "title": "⭐ ביקורות"})
        st0["reviews_menu_added"] = True
    old_name = "הבית של " + "הדרדסים"     # השם הקודם של העסק, אם נשמר במודעה
    if old_name in (st0.get("ad_title") or ""):
        st0["ad_title"] = st0["ad_title"].replace(old_name, "הבוס הגדול")
    for k, v in base["settings"].items():
        d["settings"].setdefault(k, v)
    for k, v in base["meta"].items():
        d["meta"].setdefault(k, v)
    for p in d["products"].values():
        p.setdefault("stock", None)
        p.setdefault("photo", None)
        p.setdefault("video", None)
        p.setdefault("desc", "")
        p.setdefault("featured", False)
        p.setdefault("on_deal", False)
        p.setdefault("deal_price", None)
        p.setdefault("category", "כללי")
    for o in d["orders"]:
        o.setdefault("note", "")
        o.setdefault("events", [])
        o.setdefault("rating", None)
        o.setdefault("courier", None)
        o.setdefault("discount", 0)
    for u in d["users"].values():
        u.setdefault("blocked", False)
        u.setdefault("credit", 0)
        u.setdefault("ref", None)
    # מיגרציית תפריט מגרסה קודמת
    kinds = [m.get("kind") for m in d["menu"]]
    for m in d["menu"]:
        if m.get("id") == "featured" and m.get("kind") == "text":
            m["kind"] = "featured"
            m.pop("text", None)
    if "cart" not in kinds:
        for i, m in enumerate(d["menu"]):
            if m.get("id") == "contact":
                d["menu"][i] = {"id": "cart", "kind": "cart", "title": "🛒 העגלה שלי"}
                break
        else:
            if len(d["menu"]) < 7:
                d["menu"].append({"id": "cart", "kind": "cart", "title": "🛒 העגלה שלי"})
    if not any(m.get("kind") == "invite" for m in d["menu"]):
        inv = {"id": "invite", "kind": "invite", "title": "🎁 חבר מביא חבר"}
        for i, m in enumerate(d["menu"]):
            if m.get("id") == "why":
                d["menu"][i] = inv
                break
        else:
            if len(d["menu"]) < 7:
                d["menu"].append(inv)
    return d


def load_data():
    d = None
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        pass
    except Exception as e:
        print("שגיאה בטעינת הנתונים:", e)
    DATA.clear()
    DATA.update(normalize(d if isinstance(d, dict) else {}))


def write_local_file():
    try:
        with LOCK:
            tmp = DATA_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(DATA, f, ensure_ascii=False)
            os.replace(tmp, DATA_FILE)
    except Exception as e:
        print("שגיאה בשמירת הנתונים:", e)


def save_data():
    with LOCK:
        DATA["meta"]["saved_at"] = time.time()
        write_local_file()
        _backup_state["dirty"] = True


load_data()

# מצבים זמניים (בזיכרון בלבד)
carts = {}            # uid -> {pid: qty}
drafts = {}           # uid -> {"note": ""}
pending_input = {}    # uid -> "note" | "addr" | "phone"
rep_mode = set()
admin_state = {"state": None, "tmp": {}, "chat_with": None}
admin_reply_map = {}
BOT_USERNAME = os.environ.get("BOT_USERNAME", "")


# ---------- גיבוי בטלגרם ----------
def do_backup(force=False):
    """שומר את כל הנתונים כקובץ מוצמד בצ'אט של המנהל (ועורך אותו בכל פעם)."""
    if not _backup_lock.acquire(timeout=8 if force else 0.01):
        return False
    try:
        _backup_state["dirty"] = False
        with LOCK:
            blob = json.dumps(DATA, ensure_ascii=False).encode("utf-8")
            n_users, n_orders = len(DATA["users"]), len(DATA["orders"])
            mid = DATA["meta"].get("backup_msg_id")
        caption = f"💾 גיבוי אוטומטי • {now_str()} • {n_users} לקוחות • {n_orders} הזמנות"
        done = False
        if mid:
            try:
                f = io.BytesIO(blob)
                f.name = BACKUP_FILENAME
                bot.edit_message_media(types.InputMediaDocument(f, caption=caption), ADMIN_CHAT_ID, mid)
                done = True
            except Exception as e:
                if "not modified" in str(e).lower():
                    done = True
                else:
                    print("עדכון הגיבוי נכשל, יוצר חדש:", e)
        if not done:
            f = io.BytesIO(blob)
            f.name = BACKUP_FILENAME
            sent = bot.send_document(ADMIN_CHAT_ID, f, caption=caption, disable_notification=True)
            try:
                bot.pin_chat_message(ADMIN_CHAT_ID, sent.message_id, disable_notification=True)
            except Exception as e:
                print("הצמדת הגיבוי נכשלה:", e)
            with LOCK:
                DATA["meta"]["backup_msg_id"] = sent.message_id
            if mid:
                try:
                    bot.delete_message(ADMIN_CHAT_ID, mid)
                except Exception:
                    pass
        with LOCK:
            DATA["meta"]["last_backup"] = time.time()
        write_local_file()
        return True
    except Exception as e:
        print("גיבוי נכשל:", repr(e))
        _backup_state["dirty"] = True
        return False
    finally:
        _backup_lock.release()


def _startup_retry(fn, what):
    """תקלת רשת בעלייה: מנסים שוב במקום לעלות ריקים. תשובת שגיאה מטלגרם (4xx) לא תשתנה, לכן נזרקת מיד."""
    delay, tries = 2, 0
    while True:
        try:
            return fn()
        except Exception as e:
            code = getattr(e, "error_code", None)
            if code is not None and code < 500 and code != 429:
                raise
            tries += 1
            print(f"{what} נכשלה (ניסיון {tries}):", repr(e))
            if tries >= 5 and DATA["meta"].get("saved_at"):
                raise                    # יש נתונים מקומיים, אפשר לעלות איתם
            time.sleep(delay)
            delay = min(delay * 2, 30)


def _get_admin_chat():
    try:
        return _startup_retry(lambda: bot.get_chat(ADMIN_CHAT_ID), "קריאת צ'אט המנהל")
    except Exception as e:
        if getattr(e, "error_code", None) in (400, 403):
            return None
        raise


def restore_from_telegram():
    """בעליה: מחפש גיבוי מוצמד בצ'אט המנהל ומשחזר אותו אם הוא חדש מהמקומי."""
    try:
        chat = _get_admin_chat()
        if chat is None:
            return "אין גיבוי: המנהל עוד לא פתח צ'אט עם הבוט הזה (שלח לו /start)"
        pm = getattr(chat, "pinned_message", None)
        doc = getattr(pm, "document", None) if pm else None
        if not doc or (doc.file_name or "") != BACKUP_FILENAME:
            return "לא נמצא גיבוי קודם"
        raw = _startup_retry(lambda: bot.download_file(bot.get_file(doc.file_id).file_path), "הורדת הגיבוי")
        remote = json.loads(raw.decode("utf-8"))
        if not isinstance(remote, dict) or "users" not in remote:
            return "קובץ הגיבוי לא תקין"
        remote_ts = (remote.get("meta") or {}).get("saved_at", 0)
        with LOCK:
            local_ts = DATA["meta"].get("saved_at", 0)
            if remote_ts > local_ts:
                DATA.clear()
                DATA.update(normalize(remote))
                DATA["meta"]["backup_msg_id"] = pm.message_id
                write_local_file()
                return "הנתונים שוחזרו מהגיבוי"
            DATA["meta"]["backup_msg_id"] = pm.message_id
            return "הנתונים המקומיים עדכניים"
    except Exception as e:
        print("שחזור מגיבוי נכשל:", repr(e))
        return "שחזור מגיבוי לא הצליח"


def backup_worker():
    while True:
        time.sleep(5)
        try:
            last = DATA["meta"].get("last_backup", 0)
            if _backup_state["dirty"] and time.time() - last >= 20:
                do_backup()
        except Exception as e:
            print("שגיאת גיבוי:", repr(e))


# =====================================================================
#  עזרים
# =====================================================================
def esc(s):
    return html.escape(str(s if s is not None else ""))


def is_admin(chat_id):
    return str(chat_id) == ADMIN_KEY


def is_open():
    return bool(DATA["settings"].get("open", True))


def item_price(p):
    if p.get("price_text"):
        return 0
    if p.get("on_deal") and p.get("deal_price"):
        return p["deal_price"]
    return p["price"]


def parse_price(text):
    """מספר ← ('num', n). כל טקסט אחר ← ('text', טקסט) למשל 'החל מ-30 לפי גודל'."""
    t = (text or "").strip()
    n = re.sub(r"[₪,\s]|ש\"ח|שקל(ים)?", "", t)
    if re.fullmatch(r"\d+(\.\d+)?", n):
        return "num", int(round(float(n)))
    return "text", t[:80]


def price_label(p):
    if p.get("price_text"):
        return p["price_text"]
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
                "id_photo": None, "selfie": None, "blocked": False,
            }
            DATA["users"][uid] = rec
        full = " ".join(x for x in [tg_user.first_name, tg_user.last_name] if x)
        changed = is_new or rec.get("tg_name") != full or rec.get("username") != (tg_user.username or "")
        rec["tg_name"] = full
        rec["username"] = tg_user.username or ""
        if changed:
            save_data()
    return rec, is_new


def get_user(uid):
    return DATA["users"].get(str(uid))


def find_order(oid):
    try:
        oid = int(oid)
    except (TypeError, ValueError):
        return None
    return next((o for o in DATA["orders"] if o["id"] == oid), None)


def answer(call, text=None, alert=False):
    try:
        bot.answer_callback_query(call.id, text, show_alert=alert)
    except Exception:
        pass


# =====================================================================
#  מקלדות
# =====================================================================
def main_menu(uid=None):
    try:
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True, is_persistent=True)
    except TypeError:
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    titles = [item_title(m, uid) for m in DATA["menu"]]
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
BTN_CHATS = "💬 צ'אטים (אפליקציה)"
ADMIN_BUTTONS = [BTN_DASH, BTN_CUSTOMERS, BTN_ORDERS, BTN_PRODUCTS, BTN_COURIERS, BTN_MENU, BTN_PENDING, BTN_CHATS]


def admin_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add(types.KeyboardButton(BTN_DASH), types.KeyboardButton(BTN_CUSTOMERS))
    markup.add(types.KeyboardButton(BTN_ORDERS), types.KeyboardButton(BTN_PRODUCTS))
    markup.add(types.KeyboardButton(BTN_COURIERS), types.KeyboardButton(BTN_MENU))
    markup.add(types.KeyboardButton(BTN_PENDING), types.KeyboardButton(BTN_CHATS))
    return markup


def chat_row(u, with_url):
    row = []
    if with_url:
        row.append(types.InlineKeyboardButton("💬 צ'אט פרטי בטלגרם", url=chat_url(u)))
    row.append(types.InlineKeyboardButton("💬 צ'אט כאן", callback_data=f"chat_{u['id']}"))
    return row


def btn(text, data):
    return types.InlineKeyboardButton(text, callback_data=data)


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
    if u.get("ref"):
        ru = get_user(u["ref"])
        text += f"\n🤝 הגיע דרך חבר: {esc(user_name(ru)) if ru else u['ref']}"

    def mk(w):
        m = types.InlineKeyboardMarkup()
        m.row(*chat_row(u, w))
        return m

    sent = send_with_fallback(ADMIN_CHAT_ID, text, mk, parse_mode="HTML")
    if sent:
        admin_reply_map[sent.message_id] = u["id"]


def send_step_prompt(u):
    uid = u["id"]
    st = u["status"]
    if st == "id":
        safe_send(uid, L(uid, VERIFY_INTRO, VERIFY_INTRO_EN), reply_markup=lang_kb(uid))
    elif st == "selfie":
        safe_send(uid, L(uid, ASK_SELFIE, ASK_SELFIE_EN), reply_markup=lang_kb(uid))
    elif st == "pending":
        safe_send(uid, L(uid, "⏳ הבקשה שלכם בבדיקה אצלנו. נעדכן כאן ברגע שהאימות יאושר 💙",
                         "⏳ Your request is being reviewed. We'll update you here once you're approved 💙"),
                  reply_markup=lang_kb(uid))
    elif st == "name":
        safe_send(uid, L(uid, "מה השם המלא שלכם?", "What is your full name?"), reply_markup=lang_kb(uid))
    elif st == "address":
        safe_send(uid, L(uid, "מה כתובת המשלוח? (רחוב, מספר, עיר)", "What is the delivery address? (street, number, city)"))
    elif st == "phone":
        extra = ""
        if u.get("username"):
            extra = L(uid, "\n(אפשר גם לכתוב 'דלג' ונדבר איתכם בטלגרם)", "\n(You can also type 'skip' and we'll contact you on Telegram)")
        safe_send(uid, L(uid, "ומספר טלפון ליצירת קשר?", "And a contact phone number?") + extra)
    elif st == "rejected":
        u["status"] = "id"
        save_data()
        send_step_prompt(u)


@bot.message_handler(commands=["start"])
def cmd_start(m):
    if m.chat.type != "private":
        return
    chat_id = m.chat.id
    parts = (m.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ""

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
    if u.get("blocked"):
        return
    rep_mode.discard(u["id"])
    pending_input.pop(u["id"], None)
    if is_new and payload.startswith("ref_"):
        try:
            rid = int(payload[4:])
        except ValueError:
            rid = None
        if rid and rid != u["id"] and get_user(rid):
            u["ref"] = rid
            save_data()
    if is_new:
        lead_notification(u)

    if u["status"] == "active":
        send_home(chat_id, L(chat_id, "שלום שוב", "Welcome back") + f" {esc(user_name(u))}! 💙")
        return

    if u["status"] in ("id", "rejected"):
        send_welcome(chat_id)
    send_step_prompt(u)


def send_welcome(uid):
    safe_send(uid, L(uid, WELCOME, WELCOME_EN), reply_markup=lang_kb(uid))
    if promo_text():
        safe_send(uid, promo_text())
    safe_send(uid, L(uid, WHY_US, WHY_US_EN), reply_markup=types.ReplyKeyboardRemove())


def set_language(call, code):
    """הלקוח בחר שפה. עובד בכל שלב, גם לפני האימות."""
    uid = call.message.chat.id
    u = get_user(uid)
    if not u or u.get("blocked"):
        answer(call)
        return
    u["lang"] = "en" if code == "en" else "he"
    save_data()
    answer(call, L(uid, "עברנו לעברית ✅", "Switched to English ✅"))
    if u["status"] == "active":
        send_home(uid, L(uid, "שלום", "Hello") + f" {esc(user_name(u))}! 💙")
        return
    if u["status"] in ("id", "rejected"):
        send_welcome(uid)
    send_step_prompt(u)


def join_courier(m, code):
    with LOCK:
        cour = next((c for c in DATA["couriers"].values() if c.get("code") == code), None)
        if not cour:
            safe_send(m.chat.id, "הקישור לא תקין או שפג תוקפו.")
            return
        if cour.get("chat_id"):          # הקישור חד-פעמי: מי שכבר מחובר לא מוחלף
            if cour["chat_id"] == m.chat.id:
                safe_send(m.chat.id, "אתה כבר מחובר כשליח 🚚")
            else:
                safe_send(m.chat.id, "הקישור כבר נוצל. בקשו מהמנהל קישור חדש.")
            return
        cour["chat_id"] = m.chat.id
        save_data()
    safe_send(m.chat.id, f"🚚 שלום {esc(cour['name'])}! הוגדרת כשליח. הזמנות למשלוח יגיעו אליך כאן.",
              parse_mode="HTML")
    fu = m.from_user
    who = " ".join(x for x in [fu.first_name, fu.last_name] if x) + (f" (@{fu.username})" if fu.username else "")
    safe_send(ADMIN_CHAT_ID, f"✅ השליח {esc(cour['name'])} התחבר מהחשבון: {esc(who)}\n"
                             "לא הוא? לחץ על שמו ב'🚚 שליחים' ונתק אותו.", parse_mode="HTML")


def customer_registration(m, u):
    st = u["status"]
    uid = u["id"]

    if st in ("id", "selfie"):
        file_id = None
        if m.content_type == "photo":
            file_id = m.photo[-1].file_id
        elif m.content_type == "document" and (getattr(m.document, "mime_type", "") or "").startswith("image/"):
            file_id = m.document.file_id
        if not file_id:
            safe_send(uid, L(uid, "צריך לשלוח תמונה 📸 (לא טקסט).", "Please send a photo 📸 (not text)."), reply_markup=lang_kb(uid))
            return True
        with LOCK:                       # שתי תמונות שנשלחות יחד מטופלות אחת אחרי השנייה
            st = u["status"]
            if st == "id":
                u["id_photo"] = file_id
                u["status"] = "selfie"
                save_data()
            elif st == "selfie":
                u["selfie"] = file_id
                u["status"] = "pending"
                save_data()
        if st == "id":
            send_step_prompt(u)
        elif st == "selfie":
            safe_send(uid, L(uid, SENT_FOR_REVIEW, SENT_FOR_REVIEW_EN))
            notify_admin_verification(u)
        return True

    if st == "pending":
        safe_send(uid, L(uid, "⏳ הבקשה שלכם בבדיקה. נעדכן ברגע שתאושר 💙", "⏳ Your request is being reviewed. We'll update you once it's approved 💙"))
        return True

    if st in ("name", "address", "phone"):
        if m.content_type != "text":
            safe_send(uid, L(uid, "אפשר לכתוב כאן בטקסט 🙂", "Please type your answer as text 🙂"))
            return True
        text = m.text.strip()
        if text.startswith("/"):
            send_step_prompt(u)
            return True
        if st == "name":
            u["name"] = text
            u["status"] = "address"
        elif st == "address":
            u["address"] = text
            u["status"] = "phone"
        else:
            if text.lower() in ("דלג", "skip") and u.get("username"):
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


def clear_verification_photos(u, extra_mid=None):
    """מוחק את תמונות האימות מהנתונים ומצ'אט המנהל. מחזיר כמה הודעות טלגרם לא הרשה למחוק."""
    with LOCK:
        mids = set(u.pop("ver_msgs", None) or [])
        u["id_photo"] = None
        u["selfie"] = None
        save_data()
    if extra_mid:
        mids.add(extra_mid)
    failed = 0
    for x in mids:
        try:
            bot.delete_message(ADMIN_CHAT_ID, x)
        except Exception as e:
            if "not found" not in str(e).lower():
                failed += 1
                print("מחיקת תמונת אימות נכשלה:", e)
    return failed


def old_photo_users():
    """לקוחות שכבר טופלו ועדיין שמורות להם תמונות אימות."""
    return [u for u in list(DATA["users"].values())
            if (u.get("id_photo") or u.get("selfie")) and u["status"] not in ("selfie", "pending")]


def remember_ver_msg(u, sent):
    if sent:
        with LOCK:
            u.setdefault("ver_msgs", []).append(sent.message_id)
            save_data()


def notify_admin_verification(u):
    uname = f"\n@{u['username']}" if u.get("username") else ""
    missing = False
    try:
        remember_ver_msg(u, bot.send_photo(ADMIN_CHAT_ID, u["id_photo"], caption=f"🪪 תעודת זהות — {user_name(u)}\n🆔 {u['id']}"))
    except Exception as e:
        missing = True
        print("שליחת תעודה למנהל נכשלה:", e)
    cap = f"🤳 סלפי — {user_name(u)}{uname}\n🆔 {u['id']}"

    def mk(w):
        mk_ = types.InlineKeyboardMarkup()
        mk_.row(btn("✅ אשר", f"ver_ok_{u['id']}"), btn("❌ דחה", f"ver_no_{u['id']}"))
        if missing:
            mk_.row(btn("📸 בקש תמונות מחדש", f"ver_re_{u['id']}"))
        mk_.row(*chat_row(u, w))
        return mk_

    sent = None
    for flag in (True, False):
        try:
            sent = bot.send_photo(ADMIN_CHAT_ID, u["selfie"], caption=cap, reply_markup=mk(flag))
            break
        except Exception as e:
            print("שליחת סלפי נכשלה:", e)
    if not sent:
        missing = True
    if missing:                          # למשל תמונות שנשלחו לבוט קודם: עדיין חייבים כפתורי החלטה
        sent_txt = send_with_fallback(
            ADMIN_CHAT_ID,
            f"⏳ {user_name(u)} מחכה לאישור שלך{uname}\n🆔 {u['id']}\n\n"
            "⚠️ לא הצלחתי להציג את כל תמונות האימות (קורה אחרי מעבר לבוט חדש). אפשר לבקש ממנו לשלוח שוב.", mk)
        remember_ver_msg(u, sent_txt)
        if sent_txt:
            admin_reply_map[sent_txt.message_id] = u["id"]
    if sent:
        remember_ver_msg(u, sent)
        admin_reply_map[sent.message_id] = u["id"]


def finish_registration(u):
    uid = u["id"]
    safe_send(
        uid,
        L(uid, f"🎉 מעולה {esc(u['name'])}, סיימנו! עכשיו אפשר להזמין, לדבר עם נציג ועוד.\nבחרו אפשרות מהתפריט:",
          f"🎉 Great {esc(u['name'])}, all done! You can now order, talk to us and more.\nChoose an option from the menu:") + gift_line(u) + (f"\n\n{esc(promo_text())}" if promo_text() else ""),
        reply_markup=main_menu(uid), parse_mode="HTML",
    )
    send_home(uid, "", keyboard=False)
    uname = f"@{esc(u['username'])}" if u.get("username") else "אין שם משתמש"
    text = (
        "✅ <b>לקוח חדש אומת ונכנס למערכת</b>\n\n"
        f"👤 {mention(u)}\n"
        f"🔗 {uname}\n"
        f"📞 {esc(u['phone']) or '—'}\n"
        f"📍 {esc(u['address'])}\n"
        + ("🌐 שפה: אנגלית\n" if is_en(uid) else "") +
        f"🆔 <code>{u['id']}</code>"
    )

    def mk(w):
        m = types.InlineKeyboardMarkup()
        m.row(*chat_row(u, w))
        m.row(btn("📋 כרטיס לקוח", f"cust_{u['id']}"))
        return m

    sent = send_with_fallback(ADMIN_CHAT_ID, text, mk, parse_mode="HTML")
    if sent:
        admin_reply_map[sent.message_id] = u["id"]


# =====================================================================
#  צד לקוח: מוצרים
# =====================================================================
PAGE = 5


def product_text(p, uid=None):
    lines = [f"🌿 <b>{esc(pname(p, uid))}</b>"]
    if pdesc(p, uid):
        lines.append(esc(pdesc(p, uid)))
    lines.append(f"💰 {esc(pprice(p, uid))}")
    st = p.get("stock")
    if st is not None:
        if st <= 0:
            lines.append(L(uid, "❌ אזל מהמלאי", "❌ Out of stock"))
        elif st <= 5:
            lines.append(L(uid, f"⚠️ נותרו רק {st}", f"⚠️ Only {st} left"))
    return "\n".join(lines)


def send_product_card(uid, pid):
    p = DATA["products"].get(pid)
    if not p:
        return
    m = types.InlineKeyboardMarkup()
    if p.get("stock") is not None and p["stock"] <= 0:
        m.add(btn(L(uid, "❌ אזל", "❌ Sold out"), "noop"))
    else:
        m.add(btn(L(uid, "➕ הוסף לעגלה", "➕ Add to cart"), f"add_{pid}"))
    text = product_text(p, uid)
    if p.get("photo"):
        if p.get("video"):
            m.add(btn(L(uid, "🎬 צפה בסרטון", "🎬 Watch video"), f"pv_{pid}"))
        try:
            bot.send_photo(uid, p["photo"], caption=text, parse_mode="HTML", reply_markup=m)
            return
        except Exception as e:
            print("שליחת תמונת מוצר נכשלה:", e)
    elif p.get("video"):
        try:
            bot.send_video(uid, p["video"], caption=text, parse_mode="HTML", reply_markup=m)
            return
        except Exception as e:
            print("שליחת סרטון מוצר נכשלה:", e)
    safe_send(uid, text, parse_mode="HTML", reply_markup=m)


def send_nav(uid):
    m = types.InlineKeyboardMarkup()
    m.row(btn(L(uid, "🛒 לעגלה", "🛒 Cart"), "cart"), btn(L(uid, "🌱 לכל המוצרים", "🌱 All products"), "browse"))
    safe_send(uid, L(uid, "מה הלאה? 👇", "What next? 👇"), reply_markup=m)


def show_products(uid):
    if not DATA["products"]:
        safe_send(uid, L(uid, "אין כרגע מוצרים זמינים.", "No products available right now."))
        return
    show_category(uid, 0, 0)


def show_category(uid, ci, page):
    """רשימת כל המוצרים (בלי קטגוריות), 5 בכל עמוד."""
    pids = list(DATA["products"].keys())
    chunk = pids[page * PAGE:(page + 1) * PAGE]
    if not chunk:
        safe_send(uid, L(uid, "אין עוד מוצרים.", "No more products."))
        return
    for pid in chunk:
        send_product_card(uid, pid)
    m = types.InlineKeyboardMarkup()
    row = []
    if (page + 1) * PAGE < len(pids):
        row.append(btn(L(uid, "➡️ עוד מוצרים", "➡️ More products"), f"cat_0_{page + 1}"))
    row.append(btn(L(uid, "🛒 לעגלה", "🛒 Cart"), "cart"))
    m.row(*row)
    shown = min((page + 1) * PAGE, len(pids))
    safe_send(uid, L(uid, "🌱 המוצרים שלנו", "🌱 Our products") + f" • {shown}/{len(pids)}", reply_markup=m)


def show_deals(uid):
    deals = [pid for pid, p in DATA["products"].items() if p.get("on_deal") and p.get("deal_price")]
    if not deals:
        safe_send(uid, L(uid, "אין כרגע מבצעים פעילים, חזרו לבדוק בקרוב! 🌸", "No active deals right now, check back soon! 🌸"))
        return
    safe_send(uid, L(uid, "🔥 <b>המבצעים שלנו כרגע</b>", "🔥 <b>Our current deals</b>"), parse_mode="HTML")
    for pid in deals[:10]:
        send_product_card(uid, pid)
    send_nav(uid)


def show_featured(uid):
    feats = [pid for pid, p in DATA["products"].items() if p.get("featured")]
    if not feats:
        safe_send(uid, L(uid, "הנבחרים שלנו יעלו כאן בקרוב 🌿", "Our picks will be here soon 🌿"))
        return
    safe_send(uid, L(uid, "⭐ <b>הנבחרים שלנו</b>", "⭐ <b>Our picks</b>"), parse_mode="HTML")
    for pid in feats[:10]:
        send_product_card(uid, pid)
    send_nav(uid)


# =====================================================================
#  צד לקוח: עגלה, הזמנה, מעקב, דירוג
# =====================================================================
def cart_items(uid):
    cart = carts.setdefault(uid, {})
    items = []
    for pid in list(cart):
        p = DATA["products"].get(pid)
        if not p or cart[pid] <= 0:
            cart.pop(pid, None)
            continue
        items.append((pid, p, cart[pid]))
    return items


def _edit_or_send(uid, edit, text, markup):
    if edit:
        try:
            bot.edit_message_text(text, edit[0], edit[1], reply_markup=markup, parse_mode="HTML")
            return
        except Exception as e:
            if "not modified" in str(e).lower():
                return
            print("עריכת הודעה נכשלה:", e)
    safe_send(uid, text, reply_markup=markup, parse_mode="HTML")


def cart_line(p, q, uid=None):
    if p.get("price_text"):
        return f"• {esc(pname(p, uid))} ×{q} — {esc(pprice(p, uid))}"
    return f"• {esc(pname(p, uid))} ×{q} — {item_price(p) * q}₪"


def order_line(i, uid=None):
    name, ptext = i["name"], i.get("ptext")
    if is_en(uid):
        p = DATA["products"].get(i.get("pid"))
        if p and p["name"] == name:
            name = pname(p, uid)
            if ptext and ptext == p.get("price_text"):
                ptext = pprice(p, uid)
        else:
            name = WORDS_EN.get(name, name)
    if ptext:
        return f"• {esc(name)} ×{i['qty']} — {esc(ptext)}"
    return f"• {esc(name)} ×{i['qty']} — {i['price'] * i['qty']}₪"


TEXT_PRICE_NOTE = "\n📌 יש מוצר במחיר לתיאום — נסכם איתכם את המחיר לפני המשלוח."
TEXT_PRICE_NOTE_EN = "\n📌 One of the items has a price to be agreed. We'll confirm it with you before delivery."


def show_cart(uid, edit=None):
    items = cart_items(uid)
    m = types.InlineKeyboardMarkup()
    if not items:
        text = L(uid, "🛒 העגלה שלכם ריקה כרגע.", "🛒 Your cart is empty.")
        m.add(btn(L(uid, "🌱 למוצרים", "🌱 Products"), "browse"))
    else:
        total = sum(item_price(p) * q for _, p, q in items)
        lines = [cart_line(p, q, uid) for _, p, q in items]
        text = L(uid, "🛒 <b>העגלה שלכם</b>", "🛒 <b>Your cart</b>") + "\n\n" + "\n".join(lines) + "\n\n💰 <b>" + L(uid, "סה״כ", "Total") + f": {total}₪</b>"
        if any(p.get("price_text") for _, p, _q in items):
            text += L(uid, TEXT_PRICE_NOTE, TEXT_PRICE_NOTE_EN)
        for pid, p, q in items:
            m.row(btn("➖", f"cq_m_{pid}"), btn(f"{pname(p, uid)} ×{q}", "noop"), btn("➕", f"cq_p_{pid}"))
        m.row(btn(L(uid, "✅ סיום הזמנה", "✅ Checkout"), "checkout"))
        m.row(btn(L(uid, "🌱 להמשיך לקנות", "🌱 Keep shopping"), "browse"), btn(L(uid, "🗑️ ריקון", "🗑️ Empty cart"), "clearcart"))
    _edit_or_send(uid, edit, text, m)


def show_checkout(uid, edit=None):
    u = get_user(uid)
    items = cart_items(uid)
    if not items or not u:
        show_cart(uid, edit)
        return
    total = sum(item_price(p) * q for _, p, q in items)
    lines = [cart_line(p, q, uid) for _, p, q in items]
    note = drafts.setdefault(uid, {"note": ""}).get("note", "")
    pr = pricing(u, total)
    no_phone = L(uid, "נדבר איתכם בטלגרם", "We'll contact you on Telegram")
    text = (
        L(uid, "📋 <b>סיכום ההזמנה</b>", "📋 <b>Order summary</b>") + "\n\n" + "\n".join(lines) +
        pricing_lines(pr, uid) + L(uid, f"\n\n💰 <b>סה״כ לתשלום: {pr['final']}₪</b> (מזומן לשליח)",
                                   f"\n\n💰 <b>Total to pay: {pr['final']}₪</b> (cash to the courier)")
        + (L(uid, TEXT_PRICE_NOTE, TEXT_PRICE_NOTE_EN) if any(p.get("price_text") for _, p, _q in items) else "") + "\n"
        f"📍 {esc(u.get('address'))}\n"
        f"📞 {esc(u.get('phone')) or no_phone}"
    )
    if note:
        text += f"\n📝 {esc(note)}"
    m = types.InlineKeyboardMarkup()
    m.row(btn(L(uid, "✅ אישור הזמנה", "✅ Confirm order"), "confirm_order"))
    m.row(btn(L(uid, "📝 הערה למשלוח", "📝 Delivery note"), "ck_note"))
    m.row(btn(L(uid, "📍 שינוי כתובת", "📍 Change address"), "ck_addr"), btn(L(uid, "📞 שינוי טלפון", "📞 Change phone"), "ck_phone"))
    m.row(btn(L(uid, "⬅️ חזרה לעגלה", "⬅️ Back to cart"), "backcart"))
    _edit_or_send(uid, edit, text, m)


def place_order(u, note=""):
    """מחזיר (הזמנה, בעיות). בעיות = פריטים שאזלו."""
    uid = u["id"]
    alerts = []
    with LOCK:
        items, total, problems = [], 0, []
        for pid, p, qty in cart_items(uid):
            st = p.get("stock")
            if st is not None and qty > st:
                problems.append(f"{pname(p, uid)} (" + L(uid, "נותרו", "left:") + f" {max(st, 0)})")
                continue
            price = item_price(p)
            it = {"pid": pid, "name": p["name"], "price": price, "qty": qty}
            if p.get("price_text"):
                it["ptext"] = p["price_text"]
            items.append(it)
            total += price * qty
        if problems:
            return None, problems
        if not items:
            return None, []
        pr = pricing(u, total)
        o = {
            "id": DATA["next_order_id"],
            "user_id": uid,
            "items": items,
            "total": pr["final"],
            "gross": total,
            "discount": pr["discount"],
            "credit_used": pr["credit"],
            "first": pr["first"],
            "gifts": gifts_for(pr["first"], pr["final"]),
            "status": STATUS_NEW,
            "created": time.time(),
            "courier": None,
            "note": note,
            "events": [[STATUS_NEW, time.time()]],
            "rating": None,
        }
        DATA["next_order_id"] += 1
        DATA["orders"].append(o)
        if pr["credit"]:
            u["credit"] = max(0, u.get("credit", 0) - pr["credit"])
        low = DATA["settings"].get("low_stock", 3)
        for it in items:
            p = DATA["products"].get(it["pid"])
            if p and p.get("stock") is not None:
                p["stock"] = max(0, p["stock"] - it["qty"])
                if p["stock"] <= low:
                    alerts.append((p["name"], p["stock"]))
        carts[uid] = {}                  # בתוך הנעילה: לחיצה כפולה לא יוצרת שתי הזמנות
        drafts.pop(uid, None)
        save_data()
    for name, st in alerts:
        safe_send(ADMIN_CHAT_ID, f"⚠️ מלאי נמוך: <b>{esc(name)}</b> — נותרו {st}", parse_mode="HTML")
    return o, []


def progress_line(status, uid=None):
    if status == STATUS_CANCEL:
        return L(uid, "❌ <b>ההזמנה בוטלה</b>", "❌ <b>Order cancelled</b>")
    idx = next((i for i, (s, _) in enumerate(STAGES) if s == status), 0)
    parts = []
    for i, (_, label) in enumerate(STAGES):
        label = L(uid, label, STATUS_EN.get(label, label))
        if i < idx:
            parts.append(f"✔️ {label}")
        elif i == idx:
            parts.append(f"🔸 <b>{label}</b>")
        else:
            parts.append(f"▫️ {label}")
    return " ➜ ".join(parts)


def customer_order_text(o):
    uid = o["user_id"]
    lines = [order_line(i, uid) for i in o["items"]]
    text = (f"🧾 <b>{L(uid, 'הזמנה', 'Order')} #{o['id']}</b> • {now_str(o['created'])}\n"
            f"{progress_line(o['status'], uid)}\n\n" + "\n".join(lines) +
            (f"\n🏷️ {L(uid, 'הנחה', 'Discount')}: −{o['discount']}₪" if o.get("discount") else "") +
            L(uid, f"\n💰 סה״כ לתשלום: {o['total']}₪ (מזומן לשליח)", f"\n💰 Total to pay: {o['total']}₪ (cash to the courier)"))
    if o.get("note"):
        text += f"\n📝 {esc(o['note'])}"
    text += gift_lines(o.get("gifts") or [], uid)
    if o.get("rating"):
        text += f"\n{'⭐' * o['rating']}"
    return text


def show_my_orders(uid):
    mine = [o for o in DATA["orders"] if o["user_id"] == uid]
    if not mine:
        safe_send(uid, L(uid, "עדיין אין לכם הזמנות 🙂 כשתזמינו — תוכלו לעקוב אחריהן כאן.", "You have no orders yet 🙂 Once you order, you can track it here."))
        return
    for o in mine[-5:]:
        m = types.InlineKeyboardMarkup()
        m.add(btn(L(uid, "🔁 הזמן שוב", "🔁 Order again"), f"reorder_{o['id']}"))
        safe_send(uid, customer_order_text(o), parse_mode="HTML", reply_markup=m)


def avg_rating():
    rs = [o["rating"] for o in DATA["orders"] if o.get("rating")]
    return (sum(rs) / len(rs), len(rs)) if rs else (0, 0)


def short_name(u):
    n = user_name(u).strip()
    return (n.split() or ["לקוח"])[0]


def show_reviews(uid):
    avg, n = avg_rating()
    ok = [r for r in DATA["reviews"] if r["status"] == "ok"][-8:][::-1]
    m = types.InlineKeyboardMarkup()
    m.row(btn(L(uid, "🌱 למוצרים", "🌱 Products"), "browse"))
    if not ok and not n:
        safe_send(uid, L(uid, "⭐ עדיין אין ביקורות.\nאחרי ההזמנה הראשונה אפשר להיות הראשונים לכתוב 💙",
                         "⭐ No reviews yet.\nAfter your first order you can be the first to write one 💙"), reply_markup=m)
        return
    text = L(uid, "⭐ <b>מה הלקוחות אומרים</b>\n", "⭐ <b>What our customers say</b>\n")
    if n:
        text += L(uid, f"דירוג ממוצע: <b>{avg:.1f}</b> מתוך 5 ({n} דירוגים)\n", f"Average rating: <b>{avg:.1f}</b> out of 5 ({n} ratings)\n")
    text += "\n"
    for r in ok:
        text += f"{'⭐' * r['stars']} <b>{esc(r['name'])}</b>\n״{esc(r['text'])}״\n\n"
    safe_send(uid, text.strip(), parse_mode="HTML", reply_markup=m)


def handle_review_text(u, kind, text):
    try:
        _, oid, stars = kind.split(":")
        oid, stars = int(oid), int(stars)
    except ValueError:
        return
    if not text:
        return
    with LOCK:
        DATA["meta"]["review_seq"] = DATA["meta"].get("review_seq", 0) + 1
        r = {"id": DATA["meta"]["review_seq"], "uid": u["id"], "oid": oid, "stars": stars,
             "text": text[:400], "name": short_name(u), "status": "pending", "ts": time.time()}
        DATA["reviews"].append(r)
        save_data()
    safe_send(u["id"], L(u["id"], "תודה רבה! 💙 הביקורת תופיע ללקוחות אחרי שנאשר אותה.", "Thank you! 💙 Your review will appear once we approve it."))
    m = types.InlineKeyboardMarkup()
    m.row(btn("✅ אשר להצגה", f"rv_ok_{r['id']}"), btn("🗑️ מחק", f"rv_del_{r['id']}"))
    safe_send(ADMIN_CHAT_ID, f"✍️ <b>ביקורת חדשה</b>\n{'⭐' * stars} מאת {esc(user_name(u))}\n״{esc(r['text'])}״",
              parse_mode="HTML", reply_markup=m)


def show_reviews_admin(chat_id):
    revs = DATA["reviews"][-12:][::-1]
    avg, n = avg_rating()
    head = "⭐ <b>ביקורות</b>" + (f" — ממוצע {avg:.1f} ({n} דירוגים)" if n else "")
    if not revs:
        safe_send(chat_id, head + "\n\nעדיין אין ביקורות כתובות.", parse_mode="HTML")
        return
    text = head + "\n(ללקוחות מוצגות רק הביקורות המאושרות)\n\n"
    m = types.InlineKeyboardMarkup()
    for r in revs:
        icon = "✅" if r["status"] == "ok" else "⏳"
        text += f"{icon} #{r['id']} {'⭐' * r['stars']} <b>{esc(r['name'])}</b>: ״{esc(r['text'])}״\n\n"
        row = []
        if r["status"] != "ok":
            row.append(btn(f"✅ אשר #{r['id']}", f"rv_ok_{r['id']}"))
        row.append(btn(f"🗑️ מחק #{r['id']}", f"rv_del_{r['id']}"))
        m.row(*row)
    safe_send(chat_id, text, parse_mode="HTML", reply_markup=m)


def request_rating(o):
    if o.get("rating_asked"):
        return
    o["rating_asked"] = True
    save_data()
    m = types.InlineKeyboardMarkup()
    m.row(*[btn("⭐" * n, f"rate_{o['id']}_{n}") for n in range(1, 6)])
    safe_send(o["user_id"], L(o["user_id"], "📦 ההזמנה נמסרה! תודה שבחרתם בנו 💙\nאיך היה השירות? נשמח לדירוג קצר:",
                              "📦 Your order was delivered! Thank you for choosing us 💙\nHow was the service? We'd love a quick rating:"), reply_markup=m)


def set_status(o, status):
    """שינוי סטטוס אחד לכל המערכת: שמירה, החזרת מלאי בביטול, הודעה ללקוח."""
    with LOCK:
        if o["status"] == status:
            return
        if status == STATUS_CANCEL and not o.get("restocked"):
            for it in o["items"]:
                p = DATA["products"].get(it.get("pid"))
                if p and p.get("stock") is not None:
                    p["stock"] += it["qty"]
            o["restocked"] = True
        if status == STATUS_CANCEL and o.get("credit_used") and not o.get("credit_refunded"):
            cu = get_user(o["user_id"])
            if cu:
                cu["credit"] = cu.get("credit", 0) + o["credit_used"]
            o["credit_refunded"] = True
        o["status"] = status
        o.setdefault("events", []).append([status, time.time()])
        reward = None
        if status == STATUS_DONE:
            o["delivered"] = time.time()
            cu = get_user(o["user_id"])
            if cu and cu.get("ref") and not cu.get("ref_rewarded"):
                ru = get_user(cu["ref"])
                if ru:
                    amt = int(DATA["settings"].get("referral_amount", 50) or 0)
                    ru["credit"] = ru.get("credit", 0) + amt
                    cu["ref_rewarded"] = True
                    reward = (ru, cu, amt)
        save_data()
    if reward:
        ru, cu, amt = reward
        safe_send(ru["id"], L(ru["id"], f"🎉 החבר שהבאתם השלים הזמנה אצלנו! קיבלתם {amt}₪ הנחה להזמנה הבאה 💙",
                              f"🎉 The friend you referred completed an order! You got {amt}₪ off your next order 💙"))
        safe_send(ADMIN_CHAT_ID, f"🤝 {esc(user_name(cu))} השלים הזמנה ראשונה דרך {esc(user_name(ru))} — ניתן קרדיט {amt}₪.",
                  parse_mode="HTML")
    uid = o["user_id"]
    if status == STATUS_OK:
        safe_send(uid, L(uid, f"✅ הזמנה #{o['id']} אושרה ואנחנו מכינים אותה!", f"✅ Order #{o['id']} is confirmed and being prepared!"))
    elif status == STATUS_COURIER:
        safe_send(uid, eta_text(uid, o["id"]))
    elif status == STATUS_DONE:
        request_rating(o)
    elif status == STATUS_CANCEL:
        safe_send(uid, L(uid, f"הזמנה #{o['id']} בוטלה. לשאלות אפשר לדבר עם נציג 💬", f"Order #{o['id']} was cancelled. Questions? Just message us 💬"))


def pid_by_name(name):
    return next((k for k, v in DATA["products"].items() if v["name"] == name), None)


def gift_rules():
    return DATA["settings"].get("gift_rules") or []


def gifts_for(first, amount):
    """כל המתנות שמגיעות להזמנה: לפי לקוח חדש וסכום."""
    return [r["gift"] for r in gift_rules()
            if (r.get("who") == "all" or first) and amount >= int(r.get("min", 0) or 0)]


def gift_hint(first, amount, uid=None):
    """רמז מכירתי: כמה חסר כדי לקבל מתנה נוספת."""
    nxt = [r for r in gift_rules() if (r.get("who") == "all" or first) and amount < int(r.get("min", 0) or 0)]
    if not nxt:
        return ""
    r = min(nxt, key=lambda x: int(x["min"]))
    more = int(r["min"]) - amount
    return L(uid, f"💡 עוד {more}₪ ותקבלו מתנה: {r['gift']}", f"💡 Spend {more}₪ more to get a gift: {gname(r['gift'], uid)}")


def rule_text(r):
    who = "לקוח חדש בהזמנה ראשונה" if r.get("who") == "new" else "כל לקוח"
    cond = f", קנייה מעל {int(r['min'])}₪" if int(r.get("min", 0) or 0) else ", בלי מינימום"
    return f"{who}{cond} ⟵ {r['gift']}"


def gift_lines(gifts, uid=None):
    return "".join(f"\n🎁 {L(uid, 'מתנה', 'Gift')}: {esc(gname(g, uid))}" for g in gifts)


def _opt_text(key):
    g = (DATA["settings"].get(key) or "").strip()
    return "" if g in ("", "-") else g


def promo_text():
    """הודעה שכל לקוח חדש מקבל כשהוא נכנס לבוט."""
    return _opt_text("welcome_promo")


def pricing(u, gross):
    amt = int(DATA["settings"].get("referral_amount", 50) or 0)
    has_prev = any(o["user_id"] == u["id"] and o["status"] != STATUS_CANCEL for o in DATA["orders"])
    welcome = amt if (u.get("ref") and not has_prev) else 0
    credit = max(0, int(u.get("credit", 0) or 0))
    disc = min(gross, welcome + credit)
    welcome_used = min(welcome, disc)
    return {"gross": gross, "welcome": welcome_used, "credit": disc - welcome_used,
            "discount": disc, "final": gross - disc, "first": not has_prev}


def pricing_lines(pr, uid=None):
    s = ""
    if pr["discount"]:
        s += f"\n🏷️ {L(uid, 'לפני הנחה', 'Before discount')}: {pr['gross']}₪"
        if pr["welcome"]:
            s += f"\n🤝 {L(uid, 'הנחת חבר מביא חבר', 'Referral discount')}: −{pr['welcome']}₪"
        if pr["credit"]:
            s += f"\n💳 {L(uid, 'קרדיט מהפניית חבר', 'Referral credit')}: −{pr['credit']}₪"
    s += gift_lines(gifts_for(pr["first"], pr["final"]), uid)
    hint = gift_hint(pr["first"], pr["final"], uid)
    if hint:
        s += f"\n{esc(hint)}"
    return s


def gift_line(u):
    s = ""
    uid = u["id"]
    news = [r for r in gift_rules() if r.get("who") == "new"]
    if news:
        s += "\n"
        for r in news:
            cond = L(uid, f" (בקנייה מעל {int(r['min'])}₪)", f" (on orders over {int(r['min'])}₪)") if int(r.get("min", 0) or 0) else ""
            s += f"\n🎁 {L(uid, 'מתנה בהזמנה הראשונה', 'Gift with your first order')}: {esc(gname(r['gift'], uid))}{cond}"
    if u.get("ref"):
        amt = DATA["settings"].get("referral_amount", 50)
        s += L(uid, f"\n🤝 ובגלל שהגעתם דרך חבר — {amt}₪ הנחה על ההזמנה הראשונה!",
               f"\n🤝 And because a friend referred you: {amt}₪ off your first order!")
    return s


def send_invite(uid):
    u = get_user(uid) or {}
    amt = DATA["settings"].get("referral_amount", 50)
    link = f"https://t.me/{bot_username()}?start=ref_{uid}"
    text = L(uid,
        "🎁 <b>חבר מביא חבר</b>\n\n"
        f"שלחו לחבר את הקישור האישי שלכם. הוא מקבל <b>{amt}₪ הנחה</b> בהזמנה הראשונה, "
        f"ואתם מקבלים <b>{amt}₪ הנחה</b> להזמנה הבאה כשההזמנה שלו נמסרת. 💙\n\n"
        f"{link}",
        "🎁 <b>Refer a friend</b>\n\n"
        f"Send a friend your personal link. They get <b>{amt}₪ off</b> their first order, "
        f"and you get <b>{amt}₪ off</b> your next order once theirs is delivered. 💙\n\n"
        f"{link}")
    if u.get("credit"):
        text += f"\n\n💳 {L(uid, 'הקרדיט שלכם כרגע', 'Your current credit')}: <b>{u['credit']}₪</b>"
    safe_send(uid, text, parse_mode="HTML", disable_web_page_preview=True)


def start_rep(uid):
    rep_mode.add(uid)
    safe_send(uid, L(uid, "💬 אפשר לכתוב כאן את ההודעה שלכם — היא תגיע ישירות לנציג, ונחזור אליכם בהקדם 🙋",
                     "💬 Write your message here. It goes straight to our team and we'll reply soon 🙋"))


CHAT_KEEP = 120
KIND_LABEL = {"photo": "📷 תמונה", "voice": "🎤 הודעה קולית", "sticker": "🏷️ סטיקר", "document": "📎 קובץ",
              "video": "🎬 וידאו", "audio": "🎵 אודיו", "video_note": "🎬 וידאו", "location": "📍 מיקום",
              "contact": "👤 איש קשר"}


def chat_log(uid, direction, kind="text", text="", fid=None, tgid=None):
    """שומר הודעה בהיסטוריית הצ'אט של הלקוח (לאפליקציית הצ'אטים)."""
    try:
        with LOCK:
            DATA["meta"]["chat_seq"] = DATA["meta"].get("chat_seq", 0) + 1
            lst = DATA["chats"].setdefault(str(uid), [])
            lst.append({"i": DATA["meta"]["chat_seq"], "ts": time.time(), "d": direction, "k": kind,
                        "x": (text or "")[:1500], "f": fid,
                        "m": tgid if isinstance(tgid, int) else None})
            if len(lst) > CHAT_KEEP:
                del lst[:len(lst) - CHAT_KEEP]
            save_data()
    except Exception as e:
        print("שמירת הודעת צ'אט נכשלה:", e)


def msg_fields(m):
    kind = getattr(m, "content_type", "text") or "text"
    text = getattr(m, "text", None) or getattr(m, "caption", None) or ""
    fid = None
    try:
        if kind == "photo":
            fid = m.photo[-1].file_id
    except Exception:
        fid = None
    return kind, text, fid


def forward_customer_message(m, u):
    chat_log(u["id"], "c", *msg_fields(m), tgid=getattr(m, "message_id", None))
    header = (f"💬 <b>{esc(user_name(u))}</b>" + (f" (@{esc(u['username'])})" if u.get("username") else "") +
              f"\n🆔 <code>{u['id']}</code>")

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


def home_markup(more_from=None, uid=None):
    """כפתורי קיצור מתחת לכרטיסי המוצרים (+ 'עוד מוצרים' אם יש)."""
    m = types.InlineKeyboardMarkup()
    if more_from is not None:
        m.add(btn(L(uid, "➡️ עוד מוצרים", "➡️ More products"), f"cat_0_{more_from}"))
    by_id = {x["id"]: x for x in DATA["menu"]}

    def b(mid):
        it = by_id.get(mid)
        return btn(item_title(it, uid), f"menu_{mid}") if it else None

    for row in (("cart", "orders"), ("deals", "featured"), ("rep", "invite"), ("reviews",)):
        btns = [x for x in (b(i) for i in row) if x]
        if btns:
            m.row(*btns)
    m.row(lang_button(uid))
    return m


def send_home(uid, text, keyboard=True):
    """ברכה, מתחתיה כרטיס לכל מוצר (תמונה + שם + מחיר + הוסף לעגלה), ואז קיצורים."""
    head = text or ""
    if not is_open():
        head += ("\n\n" if head else "") + L(uid, "🔒 העסק סגור כרגע להזמנות — אפשר להסתכל ולחזור בקרוב.", "🔒 We're closed for orders right now. Have a look and come back soon.")
    if head:
        safe_send(uid, head, parse_mode="HTML")
    pids = list(DATA["products"].keys())
    for pid in pids[:PAGE]:
        send_product_card(uid, pid)
    more = PAGE if len(pids) > PAGE else None
    if not pids:
        label = L(uid, "המוצרים יעלו כאן בקרוב 🌱", "Products will be here soon 🌱")
    else:
        label = L(uid, "👆 לחצו ➕ על מוצר כדי להוסיף לעגלה", "👆 Tap ➕ on a product to add it to your cart")
    safe_send(uid, label, reply_markup=home_markup(more, uid), parse_mode="HTML")
    if keyboard:
        safe_send(uid, L(uid, "⌨️ התפריט המהיר זמין גם בכפתורים למטה.", "⌨️ The quick menu is also in the buttons below."), reply_markup=main_menu(uid))


def run_menu_item(uid, item):
    rep_mode.discard(uid)
    pending_input.pop(uid, None)
    kind = item["kind"]
    if kind == "products":
        show_products(uid)
    elif kind == "deals":
        show_deals(uid)
    elif kind == "featured":
        show_featured(uid)
    elif kind == "cart":
        show_cart(uid)
    elif kind == "orders":
        show_my_orders(uid)
    elif kind == "rep":
        start_rep(uid)
    elif kind == "invite":
        send_invite(uid)
    elif kind == "reviews":
        show_reviews(uid)
    else:
        safe_send(uid, item.get("text") or "—")


def handle_pending_input(m, u, kind):
    uid = u["id"]
    text = (m.text or "").strip()
    pending_input.pop(uid, None)
    if str(kind).startswith("review:"):
        handle_review_text(u, kind, text)
        return
    if kind == "note":
        drafts.setdefault(uid, {})["note"] = text[:300]
    elif kind == "addr":
        u["address"] = text[:200]
        save_data()
    elif kind == "phone":
        u["phone"] = text[:30]
        save_data()
    show_checkout(uid)


def route_customer(m, u):
    if customer_registration(m, u):
        return
    if u["status"] != "active":
        return
    uid = u["id"]
    u["last_seen"] = time.time()
    text = (m.text or "").strip() if m.content_type == "text" else ""

    item = next((x for x in DATA["menu"] if text and text in (x["title"], MENU_EN.get(x.get("kind")))), None)
    if item:
        run_menu_item(uid, item)
        return

    if text == "/menu":
        send_home(uid, L(uid, "בחרו מוצר או אפשרות:", "Choose a product or an option:"))
        return
    if text == "/cart":
        show_cart(uid)
        return

    kind = pending_input.get(uid)
    if kind and m.content_type == "text":
        handle_pending_input(m, u, kind)
        return

    # הודעה חופשית -> לנציג
    first_time = uid not in rep_mode
    rep_mode.add(uid)
    forward_customer_message(m, u)
    if first_time:
        safe_send(uid, L(uid, "ההודעה הועברה לנציג, נחזור אליכם בהקדם 🙂", "Your message was passed on, we'll get back to you soon 🙂"))


# =====================================================================
#  צד מנהל: הזמנות
# =====================================================================
def admin_order_text(o):
    u = get_user(o["user_id"]) or {"id": o["user_id"]}
    lines = [order_line(i) for i in o["items"]]
    uname = f"@{esc(u['username'])}" if u.get("username") else "אין שם משתמש"
    extra = ""
    if o.get("note"):
        extra += f"\n📝 הערה: {esc(o['note'])}"
    if o.get("courier"):
        extra += f"\n🚚 שליח: {esc(o['courier'])}"
    if o.get("rating"):
        extra += f"\n{'⭐' * o['rating']}"
    if o.get("discount"):
        extra += f"\n🏷️ ניתנה הנחה: {o['discount']}₪ (לפני: {o.get('gross', o['total'] + o['discount'])}₪)"
    if o.get("gifts"):
        extra += "\n🎁 <b>לצרף מתנה:</b> " + esc(", ".join(o["gifts"]))
    if any(i.get("ptext") for i in o["items"]):
        extra += "\n📌 <b>יש מוצר במחיר לתיאום — לסכם מחיר עם הלקוח</b>"
    return (
        f"🧾 <b>הזמנה #{o['id']}</b> — <b>{esc(o['status'])}</b>\n"
        f"🕐 {now_str(o['created'])}\n\n"
        f"👤 {mention(u) if (u.get('tg_name') or u.get('name')) else esc(o['user_id'])}\n"
        f"🔗 {uname}\n"
        f"📞 {esc(u.get('phone')) or '—'}\n"
        f"📍 {esc(u.get('address')) or '—'}\n"
        f"🆔 <code>{o['user_id']}</code>\n\n"
        "🛒 מה הוזמן:\n" + "\n".join(lines) + "\n\n"
        f"💰 <b>סה״כ לתשלום: {o['total']}₪</b> (מזומן)" + extra
    )


def order_markup(o, with_url):
    u = get_user(o["user_id"]) or {"id": o["user_id"]}
    m = types.InlineKeyboardMarkup()
    closed = o["status"] in (STATUS_DONE, STATUS_CANCEL)
    if not closed:
        if o["status"] == STATUS_NEW:
            m.row(btn("✅ אשר ללקוח", f"o_ok_{o['id']}"))
        if o["status"] in (STATUS_NEW, STATUS_OK):
            m.row(btn("🚗 בדרך ללקוח", f"o_way_{o['id']}"))
        m.row(btn("🚚 שלח לשליח", f"o_cour_{o['id']}"))
    m.row(*chat_row(u, with_url))
    if not closed:
        m.row(btn("✔️ נמסרה", f"o_done_{o['id']}"), btn("❌ בטל", f"o_cancel_{o['id']}"))
    return m


def refresh_admin_order(o, chat_id, message_id):
    edit_with_fallback(chat_id, message_id, admin_order_text(o), lambda w: order_markup(o, w), parse_mode="HTML")


def courier_text(o):
    u = get_user(o["user_id"]) or {}
    lines = [f"• {esc(i['name'])} ×{i['qty']}" for i in o["items"]]
    text = (
        f"🚚 <b>משלוח חדש — הזמנה #{o['id']}</b>\n\n"
        f"👤 {esc(user_name(u)) if u else ''}\n"
        f"📞 {esc(u.get('phone')) or '—'}\n"
        f"📍 {esc(u.get('address')) or '—'}\n\n"
        + "\n".join(lines) + "\n\n"
        f"💰 <b>לגבות במזומן: {o['total']}₪</b>"
    )
    if o.get("gifts"):
        text += "\n🎁 לצרף מתנה: " + esc(", ".join(o["gifts"]))
    if any(i.get("ptext") for i in o["items"]):
        text += "\n📌 יש מוצר במחיר לתיאום — לתאם סכום מול המנהל"
    if o.get("note"):
        text += f"\n📝 {esc(o['note'])}"
    return text


def orders_nav():
    m = types.InlineKeyboardMarkup()
    m.row(btn("🟢 פתוחות", "ord_open"), btn("📜 היסטוריה", "ord_hist"))
    return m


def show_orders_admin(chat_id, mode="open"):
    orders = DATA["orders"]
    if mode == "open":
        sel = [o for o in orders if o["status"] in OPEN_STATUSES][-10:]
        empty = "אין הזמנות פתוחות 👌"
    else:
        sel = orders[-8:]
        empty = "אין הזמנות עדיין."
    if not sel:
        safe_send(chat_id, empty, reply_markup=orders_nav())
        return
    title = "🟢 הזמנות פתוחות" if mode == "open" else "📜 ההזמנות האחרונות"
    safe_send(chat_id, f"{title} ({len(sel)}):")
    for o in sel:
        sent = send_with_fallback(chat_id, admin_order_text(o), lambda w, o=o: order_markup(o, w), parse_mode="HTML")
        if sent:
            admin_reply_map[sent.message_id] = o["user_id"]
    safe_send(chat_id, "עוד:", reply_markup=orders_nav())


# =====================================================================
#  צד מנהל: דשבורד ודוחות
# =====================================================================
def report_text(days):
    since = day_start(0 if days == 0 else days - 1)
    title = "היום" if days == 0 else f"{days} הימים האחרונים"
    orders = [o for o in DATA["orders"] if o["created"] >= since]
    valid = [o for o in orders if o["status"] != STATUS_CANCEL]
    done = [o for o in valid if o["status"] == STATUS_DONE]
    open_ = [o for o in valid if o["status"] in OPEN_STATUSES]
    canc = len(orders) - len(valid)
    revenue = sum(o["total"] for o in done)
    pending = sum(o["total"] for o in open_)
    avg = sum(o["total"] for o in valid) / len(valid) if valid else 0
    new_customers = sum(1 for u in DATA["users"].values() if u["created"] >= since)
    prod = Counter()
    spend = Counter()
    for o in valid:
        spend[o["user_id"]] += o["total"]
        for i in o["items"]:
            prod[i["name"]] += i["qty"]
    ratings = [o["rating"] for o in orders if o.get("rating")]
    text = (
        f"📈 <b>דוח — {title}</b>\n\n"
        f"🧾 הזמנות: <b>{len(valid)}</b>" + (f" (בוטלו: {canc})" if canc else "") + "\n"
        f"💰 נמסרו ושולמו: <b>{revenue}₪</b>\n"
        f"🕓 בדרך / ממתין לגבייה: <b>{pending}₪</b>\n"
        f"🧮 ממוצע להזמנה: {avg:.0f}₪\n"
        f"🆕 לקוחות חדשים: {new_customers}"
    )
    if ratings:
        text += f"\n⭐ דירוג ממוצע: {sum(ratings) / len(ratings):.1f} ({len(ratings)} דירוגים)"
    if prod:
        text += "\n\n🏆 <b>הנמכרים ביותר</b>\n" + "\n".join(f"{n}. {esc(name)} — {q}" for n, (name, q) in enumerate(prod.most_common(5), 1))
    if spend:
        top = []
        for n, (uid, amt) in enumerate(spend.most_common(3), 1):
            u = get_user(uid)
            top.append(f"{n}. {esc(user_name(u)) if u else uid} — {amt}₪")
        text += "\n\n👑 <b>הלקוחות המובילים</b>\n" + "\n".join(top)
    return text


def dashboard_text(days=0):
    users = list(DATA["users"].values())
    cnt = Counter(u["status"] for u in users)
    in_reg = sum(cnt.get(s, 0) for s in ("id", "selfie", "name", "address", "phone"))
    open_orders = [o for o in DATA["orders"] if o["status"] in OPEN_STATUSES]
    last_b = DATA["meta"].get("last_backup") or 0
    backup = now_str(last_b) if last_b else "עדיין לא בוצע"
    low = DATA["settings"].get("low_stock", 3)
    low_items = [p["name"] for p in DATA["products"].values() if p.get("stock") is not None and p["stock"] <= low]
    text = (
        "📊 <b>דשבורד</b>\n\n"
        f"{'🟢 העסק פתוח להזמנות' if is_open() else '🔒 העסק סגור להזמנות'}\n\n"
        f"👥 לידים: <b>{len(users)}</b> • ✅ מאומתים: <b>{cnt.get('active', 0)}</b>\n"
        f"⏳ ממתינים לאישורך: <b>{cnt.get('pending', 0)}</b> • 📝 בהרשמה: {in_reg}\n"
        f"🧾 הזמנות פתוחות עכשיו: <b>{len(open_orders)}</b>\n"
    )
    if low_items:
        text += f"⚠️ מלאי נמוך: {esc(', '.join(low_items[:6]))}\n"
    text += f"💾 גיבוי אחרון: {backup}\n\n" + report_text(days)
    return text



# =====================================================================
#  קבוצות וערוצים: חיבור, שידור, פרסום אוטומטי ומודעת תפריט
# =====================================================================
DAYSETS = {"all": ([0, 1, 2, 3, 4, 5, 6], "כל יום"), "sun_thu": ([6, 0, 1, 2, 3], "א׳–ה׳"),
           "fri": ([4], "שישי"), "sat": ([5], "שבת")}


def target_ids():
    return [int(k) for k, t in DATA["targets"].items() if t.get("active", True)]


def target_label(t):
    return ("📢 " if t.get("type") == "channel" else "👥 ") + str(t.get("title") or t.get("id"))


def request_target(chat):
    """ערוץ/קבוצה שלא המנהל הוסיף: לא מתחבר בלי אישור בלחיצה."""
    key = str(chat.id)
    with LOCK:
        if key in DATA["targets"] or key in DATA["pending_targets"]:
            return
        DATA["pending_targets"][key] = {"id": chat.id, "title": (getattr(chat, "title", None) or key)[:100],
                                        "type": chat.type, "username": getattr(chat, "username", None) or ""}
        save_data()
    t = DATA["pending_targets"][key]
    m = types.InlineKeyboardMarkup()
    m.row(btn("✅ אשר חיבור", f"tgok_{key}"), btn("❌ דחה", f"tgno_{key}"))
    safe_send(ADMIN_CHAT_ID, f"🔔 <b>בקשה לחיבור</b>\n{esc(target_label(t))}"
              + (f"\nt.me/{esc(t['username'])}" if t["username"] else "")
              + "\n\nאשר רק אם זה שלך. בלי אישור לא יפורסם שם כלום.",
              parse_mode="HTML", reply_markup=m, disable_web_page_preview=True)


def register_target(chat, status=None):
    with LOCK:
        DATA["pending_targets"].pop(str(chat.id), None)
        DATA["targets"][str(chat.id)] = {"id": chat.id, "title": getattr(chat, "title", None) or str(chat.id),
                                         "type": chat.type, "active": True, "added": time.time()}
        save_data()
    note = ""
    if chat.type == "channel" and status not in (None, "administrator"):
        note = "\n⚠️ בערוץ צריך להפוך את הבוט למנהל עם הרשאת פרסום הודעות."
    safe_send(ADMIN_CHAT_ID, f"🔗 חובר בהצלחה: <b>{esc(target_label(DATA['targets'][str(chat.id)]))}</b>{note}",
              parse_mode="HTML")


def on_bot_membership(upd):
    chat = upd.chat
    if chat.type not in ("group", "supergroup", "channel"):
        return
    status = getattr(upd.new_chat_member, "status", "")
    by_admin = str(getattr(upd.from_user, "id", "")) == ADMIN_KEY
    if status in ("member", "administrator"):
        if str(chat.id) in DATA["targets"]:
            return
        if by_admin:
            register_target(chat, status)
        else:
            request_target(chat)
    elif status in ("left", "kicked"):
        with LOCK:
            t = DATA["targets"].pop(str(chat.id), None)
            DATA["pending_targets"].pop(str(chat.id), None)
            save_data()
        if t:
            safe_send(ADMIN_CHAT_ID, f"🔌 הבוט הוסר מ-{esc(target_label(t))} והחיבור נותק.", parse_mode="HTML")


def show_targets(chat_id):
    m = types.InlineKeyboardMarkup()
    ts = list(DATA["targets"].values())
    if ts:
        text = "📡 <b>קבוצות וערוצים מחוברים</b>\n\n" + "\n".join(f"• {esc(target_label(t))}" for t in ts)
        m.row(btn("📣 שדר לכולם", "tg_bc_all"))
        for t in ts:
            m.row(btn(f"📣 שדר ל-{str(t['title'])[:18]}", f"tg_bc_{t['id']}"), btn("🗑️ הסר", f"tg_rm_{t['id']}"))
    else:
        text = ("📡 <b>קבוצות וערוצים</b>\n\nעוד לא חיברת אף אחד.\n\n"
                f"<b>איך מחברים:</b>\n1. פתח את הקבוצה או הערוץ בטלגרם\n"
                f"2. הוסף את @{bot_username()} (בערוץ: כמנהל עם הרשאת פרסום)\n"
                "3. תקבל כאן הודעה עם כפתור אישור. אם לא, כתוב שם /connect")
    pend = list(DATA["pending_targets"].values())[:10]
    if pend:
        text += "\n\n🔔 <b>מחכים לאישור שלך</b>\n" + "\n".join(f"• {esc(target_label(t))}" for t in pend)
        for t in pend:
            m.row(btn(f"✅ אשר {str(t['title'])[:18]}", f"tgok_{t['id']}"), btn("❌ דחה", f"tgno_{t['id']}"))
    m.row(btn("⏰ פרסום אוטומטי", "sched"), btn("🖼️ מודעת תפריט", "adm"))
    safe_send(chat_id, text, parse_mode="HTML", reply_markup=m)


def menu_ad_text():
    st = DATA["settings"]
    lines = []
    for p in DATA["products"].values():
        if p.get("stock") is not None and p["stock"] <= 0:
            continue
        deal = " 🔥" if (p.get("on_deal") and p.get("deal_price") and not p.get("price_text")) else ""
        lines.append(f"• {esc(p['name'])} — {esc(price_label(p))}{deal}")
    text = f"<b>{esc(st.get('ad_title') or '')}</b>\n\n" + ("\n".join(lines) if lines else "בקרוב מוצרים חדשים 🌱")
    if (st.get("ad_footer") or "").strip():
        text += "\n\n" + esc(st["ad_footer"])
    return text


def order_kb():
    m = types.InlineKeyboardMarkup()
    if DATA["settings"].get("ad_bot_button"):      # כבוי כברירת מחדל: לקוח חדש פונה קודם למנהל
        m.add(types.InlineKeyboardButton("🛒 להזמנה בבוט", url=f"https://t.me/{bot_username()}"))
    contact = (DATA["settings"].get("contact_user") or "BossOfOrders").lstrip("@").strip()
    if contact:
        m.add(types.InlineKeyboardButton("📩 לפנייה", url=f"https://t.me/{contact}"))
    return m


def send_post(chat, sch):
    k = sch.get("kind")
    if k == "menu":
        bot.send_message(chat, menu_ad_text(), parse_mode="HTML", reply_markup=order_kb(), disable_web_page_preview=True)
    elif k == "photo":
        bot.send_photo(chat, sch["file"], caption=(sch.get("text") or None))
    elif k == "video":
        bot.send_video(chat, sch["file"], caption=(sch.get("text") or None))
    else:
        bot.send_message(chat, sch.get("text") or "", disable_web_page_preview=True)


def post_to_targets(sch):
    sent, failed = 0, []
    for cid in target_ids():
        try:
            send_post(cid, sch)
            sent += 1
        except Exception as e:
            print("פרסום נכשל ב", cid, e)
            failed.append(str(DATA["targets"].get(str(cid), {}).get("title", cid)))
        time.sleep(0.05)
    return sent, failed


def run_schedule(sch):
    if not target_ids():
        safe_send(ADMIN_CHAT_ID, f"⚠️ הפרסום האוטומטי #{sch['id']} לא נשלח: אין קבוצות או ערוצים מחוברים.")
        return
    sent, failed = post_to_targets(sch)
    text = f"📣 פרסום אוטומטי #{sch['id']} נשלח ל-{sent} יעדים ✅"
    if failed:
        text += "\n⚠️ נכשל ב: " + ", ".join(failed) + "\n(בדוק שהבוט עדיין מנהל עם הרשאת פרסום)"
    safe_send(ADMIN_CHAT_ID, text)


def schedule_tick(lt):
    """נקרא כל חצי דקה. שולח פרסומים שהגיע זמנם (עד 20 דקות איחור, אם הבוט ישן)."""
    key = lt.strftime("%Y-%m-%d")
    now_min = lt.hour * 60 + lt.minute
    for sch in list(DATA["schedules"]):
        if not sch.get("active", True) or lt.weekday() not in sch["days"] or sch.get("last") == key:
            continue
        try:
            hh, mm = sch["time"].split(":")
            late = now_min - (int(hh) * 60 + int(mm))
        except ValueError:
            continue
        if 0 <= late <= 20:
            sch["last"] = key
            save_data()
            run_schedule(sch)


def schedule_worker():
    while True:
        time.sleep(30)
        try:
            schedule_tick(local_dt())
        except Exception as e:
            print("שגיאת פרסום אוטומטי:", repr(e))


def show_schedules(chat_id):
    m = types.InlineKeyboardMarkup()
    text = "⏰ <b>פרסום אוטומטי</b>\n"
    if DATA["schedules"]:
        text += "\n"
        for sc in DATA["schedules"]:
            kind = {"menu": "מודעת תפריט (מתעדכנת)", "photo": "תמונה", "video": "סרטון"}.get(sc["kind"], "הודעה")
            days = next((v[1] for v in DAYSETS.values() if v[0] == sc["days"]), "ימים נבחרים")
            text += f"{'✅' if sc.get('active', True) else '⏸️'} #{sc['id']} • {sc['time']} • {days} • {kind}\n"
            m.row(btn(("⏸️ השהה" if sc.get("active", True) else "▶️ הפעל") + f" #{sc['id']}", f"sc_tg_{sc['id']}"),
                  btn(f"🗑️ מחק #{sc['id']}", f"sc_del_{sc['id']}"))
    else:
        text += "\nאין פרסומים מתוזמנים."
    text += f"\n\nהפרסום יוצא ל-{len(target_ids())} קבוצות וערוצים מחוברים."
    m.row(btn("➕ פרסום חדש", "sc_add"))
    m.row(btn("🖼️ פרסום מודעת תפריט", "sc_menu"))
    safe_send(chat_id, text, parse_mode="HTML", reply_markup=m)


def show_ad_menu(chat_id):
    safe_send(chat_id, "👇 <b>כך תיראה מודעת התפריט:</b>", parse_mode="HTML")
    safe_send(chat_id, menu_ad_text(), parse_mode="HTML", reply_markup=order_kb(), disable_web_page_preview=True)
    m = types.InlineKeyboardMarkup()
    m.row(btn("📣 פרסם עכשיו בקבוצות", "adm_now"))
    m.row(btn("⏰ קבע פרסום אוטומטי", "sc_menu"))
    m.row(btn("✏️ כותרת", "ad_title"), btn("✏️ פרטים בתחתית", "ad_footer"))
    m.row(btn("🙈 הסתר כפתור לבוט" if DATA["settings"].get("ad_bot_button") else "🛒 הצג כפתור לבוט", "ad_botbtn"))
    safe_send(chat_id, "המודעה נבנית אוטומטית מהמוצרים שיש במלאי, והיא תמיד מעודכנת.", reply_markup=m)


def bc_recipients():
    return [int(uid) for uid, u in DATA["users"].items()
            if u.get("status") == "active" and not u.get("blocked") and str(uid) != ADMIN_KEY]


def bc_list(to):
    if to == "customers":
        return bc_recipients()
    if to == "groups":
        return target_ids()
    return [int(to)] if str(to).lstrip("-").isdigit() and str(int(to)) in DATA["targets"] else []


def bc_preview(chat_id, m):
    to = (admin_state.get("tmp") or {}).get("bc_to", "customers")
    admin_state["tmp"] = {"bc_mid": m.message_id, "bc_to": to}
    admin_state["state"] = None
    n = len(bc_list(to))
    who = "לקוחות" if to == "customers" else "קבוצות וערוצים"
    try:
        bot.copy_message(chat_id, chat_id, m.message_id)
    except Exception as e:
        print("תצוגה מקדימה נכשלה:", e)
    kb = types.InlineKeyboardMarkup()
    kb.row(btn(f"✅ שלח ל-{n} {who}", "bc_go"))
    kb.row(btn("❌ ביטול", "bc_cancel"))
    safe_send(chat_id, "👆 כך ההודעה תיראה ללקוחות. לשלוח?", reply_markup=kb)


def bc_run(admin_chat, mid, to="customers"):
    sent = failed = 0
    for uid in bc_list(to):
        try:
            bot.copy_message(uid, admin_chat, mid)
            sent += 1
        except Exception as e:
            failed += 1
            print("שידור נכשל ללקוח", uid, e)
        time.sleep(0.06)
    what = "לקוחות" if to == "customers" else "קבוצות וערוצים"
    safe_send(admin_chat, f"📣 השידור הסתיים: נשלח ל-{sent} {what}"
              + (f", נכשל ל-{failed}" + (" (כנראה חסמו את הבוט)" if to == "customers" else " (בדוק שהבוט מנהל עם הרשאת פרסום)") if failed else "") + " ✅")


def show_gift_rules(chat_id):
    rules = gift_rules()
    m = types.InlineKeyboardMarkup()
    if rules:
        text = "🎁 <b>חוקי המתנות</b>\nכל חוק שמתקיים מצורף להזמנה אוטומטית:\n\n"
        for i, r in enumerate(rules):
            text += f"{i + 1}. {esc(rule_text(r))}\n"
            m.row(btn(f"🗑️ מחק חוק {i + 1}", f"gr_del_{i}"))
    else:
        text = "🎁 <b>חוקי המתנות</b>\nאין חוקים כרגע — אף אחד לא מקבל מתנה."
    text += "\n💡 הלקוח רואה גם כמה חסר לו כדי לקבל מתנה נוספת."
    m.row(btn("➕ הוסף חוק מתנה", "gr_add"))
    safe_send(chat_id, text, reply_markup=m, parse_mode="HTML")


def show_english_products(chat_id):
    m = types.InlineKeyboardMarkup()
    missing = 0
    for pid, p in list(DATA["products"].items())[:90]:
        en = p.get("name_en") or WORDS_EN.get(p["name"])
        missing += 0 if en else 1
        m.row(btn(f"✅ {p['name']} — {en}" if en else f"✏️ {p['name']} — חסר", f"pen_{pid}"))
    text = "🇬🇧 <b>מוצרים באנגלית</b>\nלחץ על מוצר כדי לכתוב לו שם ותיאור באנגלית."
    text += f"\n\nחסר שם באנגלית ל-{missing} מוצרים. עד שתוסיף, הם יופיעו בעברית." if missing else "\n\nלכל המוצרים יש שם באנגלית ✅"
    safe_send(chat_id, text, parse_mode="HTML", reply_markup=m)


def dashboard_markup():
    m = types.InlineKeyboardMarkup()
    m.row(btn("היום", "dash_0"), btn("7 ימים", "dash_7"), btn("30 ימים", "dash_30"))
    m.row(btn("🔒 סגור את העסק" if is_open() else "🔓 פתח את העסק", "open_toggle"))
    m.row(btn("✏️ הודעת סגירה", "closedmsg"), btn("✏️ הודעת 'בדרך'", "etamsg"))
    m.row(btn("🎁 מתנות וחוקים", "gifts"), btn("🤝 סכום הפניה", "refamount"))
    m.row(btn("🎉 הודעה ללקוחות חדשים", "welcomepromo"))
    m.row(btn("📣 שידור ללקוחות", "bc_start"), btn("⭐ ביקורות", "reviews"))
    m.row(btn("📡 קבוצות וערוצים", "targets"), btn("🖼️ מודעת תפריט", "adm"))
    m.row(btn("🇬🇧 מוצרים באנגלית", "english"))
    m.row(btn("💾 גיבוי עכשיו", "backup_now"))
    old = len(old_photo_users())
    if old:
        m.row(btn(f"🧹 מחק תמונות אימות ישנות ({old})", "verpurge"))
    return m


def send_daily_summary():
    pend = sum(1 for u in DATA["users"].values() if u["status"] == "pending")
    open_n = sum(1 for o in DATA["orders"] if o["status"] in OPEN_STATUSES)
    today_n = sum(1 for o in DATA["orders"] if o["created"] >= day_start(0))
    if not (pend or open_n or today_n):
        return
    text = "🌙 <b>סיכום יומי</b>\n\n" + report_text(0)
    text += f"\n\n⏳ ממתינים לאימות: {pend}\n🧾 הזמנות פתוחות: {open_n}"
    safe_send(ADMIN_CHAT_ID, text, parse_mode="HTML")


def daily_worker():
    while True:
        time.sleep(60)
        try:
            lt = local_dt()
            key = lt.strftime("%Y-%m-%d")
            if lt.hour >= 21 and DATA["meta"].get("last_daily") != key:
                DATA["meta"]["last_daily"] = key
                save_data()
                send_daily_summary()
        except Exception as e:
            print("שגיאת סיכום יומי:", repr(e))


# =====================================================================
#  צד מנהל: לקוחות
# =====================================================================
def show_customers(chat_id):
    users = sorted(DATA["users"].values(), key=lambda x: x["created"], reverse=True)[:40]
    if not users:
        safe_send(chat_id, "עדיין אין לקוחות.")
        return
    icons = {"active": "✅", "pending": "⏳", "rejected": "🚫"}
    m = types.InlineKeyboardMarkup()
    for u in users:
        icon = "🚫" if u.get("blocked") else icons.get(u["status"], "📝")
        m.add(btn(f"{icon} {user_name(u)}", f"cust_{u['id']}"))
    safe_send(chat_id, "👥 הלקוחות שלך (מהחדש לישן):", reply_markup=m)


def customer_card(u):
    orders = [o for o in DATA["orders"] if o["user_id"] == u["id"]]
    valid = [o for o in orders if o["status"] != STATUS_CANCEL]
    spent = sum(o["total"] for o in valid)
    labels = {"active": "מאומת ✅", "pending": "ממתין לאימות ⏳", "rejected": "נדחה 🚫"}
    uname = f"@{esc(u['username'])}" if u.get("username") else "אין שם משתמש"
    text = (
        "📋 <b>כרטיס לקוח</b>\n\n"
        f"👤 {mention(u)}\n"
        f"🔗 {uname}\n"
        f"📞 {esc(u.get('phone')) or '—'}\n"
        f"📍 {esc(u.get('address')) or '—'}\n"
        f"📌 סטטוס: {labels.get(u['status'], 'בהרשמה 📝')}" + (" • 🚫 חסום" if u.get("blocked") else "") + "\n"
        f"🕐 נכנס: {now_str(u['created'])}\n"
        f"🆔 <code>{u['id']}</code>\n\n"
    )
    if u.get("ref"):
        ru = get_user(u["ref"])
        text += f"🤝 הגיע דרך: {esc(user_name(ru)) if ru else u['ref']}\n"
    if is_en(u["id"]):
        text += "🌐 שפה: אנגלית\n"
    if u.get("credit"):
        text += f"💳 קרדיט: {u['credit']}₪\n"
    if orders:
        text += f"🧾 <b>הזמנות ({len(orders)})</b>\n"
        for o in orders[-10:]:
            items = ", ".join(f"{i['name']}×{i['qty']}" for i in o["items"])
            text += f"#{o['id']} • {esc(items)} • {o['total']}₪ • {esc(o['status'])}\n"
        text += f"\n💰 <b>סה״כ הוזמן: {spent}₪</b>"
    else:
        text += "עדיין לא הזמין."
    return text


def cust_markup(u, with_url):
    m = types.InlineKeyboardMarkup()
    m.row(*chat_row(u, with_url))
    row = []
    if u.get("id_photo"):
        row.append(btn("🪪 תמונות אימות", f"ver_view_{u['id']}"))
    row.append(btn("✅ בטל חסימה" if u.get("blocked") else "🚫 חסום", f"blk_{u['id']}"))
    m.row(*row)
    return m


# =====================================================================
#  צד מנהל: מוצרים, שליחים, תפריט
# =====================================================================
PROD_PAGE = 8     # טלגרם מגביל ל-100 כפתורים בהודעה


def admin_products_markup():
    m = types.InlineKeyboardMarkup()
    prods = list(DATA["products"].items())
    pages = max(1, (len(prods) + PROD_PAGE - 1) // PROD_PAGE)
    page = admin_state["prod_page"] = max(0, min(admin_state.get("prod_page", 0), pages - 1))
    for pid, p in prods[page * PROD_PAGE:(page + 1) * PROD_PAGE]:
        stock = "∞" if p.get("stock") is None else p["stock"]
        star = "⭐ " if p.get("featured") else ""
        m.add(btn(f"{star}{p['name']} — {price_label(p)} • מלאי {stock}", "noop"))
        m.row(btn("✏️ שם", f"editname_{pid}"), btn("💰 מחיר", f"editprice_{pid}"), btn("📦 מלאי", f"pstock_{pid}"))
        m.row(btn("🖼️ תמונה", f"pphoto_{pid}"),
              btn("🎬 הסר סרטון", f"pvdel_{pid}") if p.get("video") else btn("🎬 סרטון", f"pvideo_{pid}"),
              btn("📝 תיאור", f"pdesc_{pid}"))
        m.row(btn("☆ נבחר" if not p.get("featured") else "⭐ הסר", f"pfeat_{pid}"))
        m.row(btn("❌ כבה מבצע" if p.get("on_deal") else "🔥 מבצע", f"dealoff_{pid}" if p.get("on_deal") else f"dealon_{pid}"),
              btn("🗑️ מחק", f"pdel_{pid}"))
    if pages > 1:
        m.row(btn("➡️ הקודם", f"ppage_{(page - 1) % pages}"), btn(f"עמוד {page + 1}/{pages}", "noop"),
              btn("הבא ⬅️", f"ppage_{(page + 1) % pages}"))
    m.add(btn("➕ הוסף מוצר", "addproduct"))
    return m


def show_products_admin(chat_id):
    safe_send(chat_id, "🛍️ ניהול מוצרים:", reply_markup=admin_products_markup())


def couriers_markup():
    m = types.InlineKeyboardMarkup()
    for cid, c in DATA["couriers"].items():
        status = "✅ מחובר" if c.get("chat_id") else "⏳ ממתין להתחברות"
        m.row(btn(f"🚚 {c['name']} — {status}", f"crinfo_{cid}"), btn("🗑️", f"crdel_{cid}"))
    m.add(btn("➕ הוסף שליח", "cr_add"))
    return m


def show_couriers(chat_id):
    safe_send(chat_id, "🚚 מאגר השליחים שלך:", reply_markup=couriers_markup())


_BOT_USERNAME_VERIFIED = False


def bot_username():
    """
    מחזיר את שם המשתמש האמיתי של הבוט מטלגרם.
    משתנה הסביבה BOT_USERNAME משמש רק כגיבוי אם Telegram לא זמין.
    """
    global BOT_USERNAME, _BOT_USERNAME_VERIFIED

    if not _BOT_USERNAME_VERIFIED:
        configured_username = (BOT_USERNAME or "").strip().lstrip("@")
        try:
            me = bot.get_me()
            actual_username = (getattr(me, "username", None) or "").strip().lstrip("@")
            if not actual_username:
                raise RuntimeError("Telegram לא החזיר username לבוט")
            BOT_USERNAME = actual_username
        except Exception as e:
            if configured_username:
                BOT_USERNAME = configured_username
                print(
                    "אזהרה: לא ניתן לאמת את שם המשתמש מול Telegram; "
                    f"משתמשים בערך BOT_USERNAME מהסביבה. סיבה: {e!r}"
                )
                return configured_username      # גיבוי זמני: בפעם הבאה בודקים שוב מול טלגרם
            else:
                raise RuntimeError(
                    "לא ניתן לקבל את שם המשתמש של הבוט מ-Telegram. "
                    "בדוק BOT_TOKEN ואת החיבור לאינטרנט."
                ) from e
        _BOT_USERNAME_VERIFIED = True

    return (BOT_USERNAME or "").strip().lstrip("@")


def menu_admin_markup():
    m = types.InlineKeyboardMarkup()
    for i, item in enumerate(DATA["menu"]):
        m.add(btn(f"{i + 1}. {item['title']}", "noop"))
        row = [btn("✏️ שם הכפתור", f"mn_name_{i}")]
        if item["kind"] == "text":
            row.append(btn("📝 תוכן", f"mn_text_{i}"))
        m.row(*row)
    return m


def show_menu_admin(chat_id):
    safe_send(chat_id, "🍽️ 7 כפתורי התפריט שהלקוחות רואים.\nאפשר לשנות שם לכל כפתור, ותוכן לכפתורי הטקסט:",
              reply_markup=menu_admin_markup())


def show_pending(chat_id):
    pend = [u for u in DATA["users"].values() if u["status"] == "pending"]
    if not pend:
        safe_send(chat_id, "אין כרגע לקוחות שממתינים לאימות 👌")
        return
    for u in pend:
        notify_admin_verification(u)


# ---------- מצבי קלט של המנהל ----------
def parse_stock(text):
    t = text.strip()
    if t in ("-", "ללא", "אין הגבלה", "∞"):
        return True, None
    try:
        v = int(t)
        if v < 0:
            raise ValueError
        return True, v
    except ValueError:
        return False, None


def handle_admin_state(m):
    st = admin_state["state"]
    text = (m.text or "").strip()
    tmp = admin_state["tmp"]
    cid = m.chat.id

    if st == "set_pw":
        try:
            bot.delete_message(cid, m.message_id)
        except Exception:
            pass
        if len(text) < 6:
            safe_send(cid, "הסיסמה קצרה מדי, צריך לפחות 6 תווים. נסה שוב (או /cancel):")
            return
        set_panel_password(text)
        admin_state["state"] = None
        safe_send(cid, "✅ הסיסמה נקבעה (ההודעה עם הסיסמה נמחקה).\n"
                       "במכשיר נוסף: פתח את הקישור שמופיע ב'💬 צ'אטים' והכנס את הסיסמה.",
                  reply_markup=admin_menu())
        return

    if st.startswith("editname:"):
        pid = st.split(":", 1)[1]
        if pid in DATA["products"]:
            DATA["products"][pid]["name"] = text
            DATA["products"][pid].pop("name_en", None)
            save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ השם עודכן", reply_markup=admin_products_markup())
    elif st.startswith("editprice:") or st.startswith("dealprice:"):
        kind, pid = st.split(":", 1)
        mode, val = parse_price(text)
        if kind == "dealprice" and mode != "num":
            safe_send(cid, "מחיר מבצע צריך להיות מספר. נסה שוב (או /cancel):")
            return
        if pid in DATA["products"]:
            if kind == "editprice":
                if mode == "num":
                    DATA["products"][pid]["price"] = val
                    DATA["products"][pid].pop("price_text", None)
                else:
                    DATA["products"][pid]["price"] = 0
                    DATA["products"][pid]["price_text"] = val
                DATA["products"][pid].pop("price_text_en", None)
            else:
                DATA["products"][pid]["deal_price"] = val
                DATA["products"][pid]["on_deal"] = True
            save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ עודכן", reply_markup=admin_products_markup())
    elif st.startswith("pstock:"):
        pid = st.split(":", 1)[1]
        ok, val = parse_stock(text)
        if not ok:
            safe_send(cid, "שלח מספר (0 = אזל), או '-' ללא הגבלה. (או /cancel)")
            return
        if pid in DATA["products"]:
            DATA["products"][pid]["stock"] = val
            save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ המלאי עודכן", reply_markup=admin_products_markup())
    elif st.startswith("pdesc:"):
        pid = st.split(":", 1)[1]
        if pid in DATA["products"]:
            DATA["products"][pid]["desc"] = "" if text == "-" else text
            DATA["products"][pid].pop("desc_en", None)
            save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ התיאור עודכן", reply_markup=admin_products_markup())
    elif st.startswith("pen_"):
        step, pid = st[4:].split(":", 1)
        p = DATA["products"].get(pid)
        if not p:
            admin_state["state"] = None
            safe_send(cid, "המוצר לא קיים")
            return
        key = {"name": "name_en", "desc": "desc_en", "price": "price_text_en"}[step]
        if text == "-":
            p.pop(key, None)
        else:
            p[key] = text[:600]
        save_data()
        if step == "name" and p.get("desc"):
            admin_state["state"] = f"pen_desc:{pid}"
            safe_send(cid, f"✅ עכשיו התיאור באנגלית ('-' לדילוג).\nבעברית: {p['desc']}")
        elif step in ("name", "desc") and p.get("price_text"):
            admin_state["state"] = f"pen_price:{pid}"
            safe_send(cid, f"✅ עכשיו המחיר באנגלית ('-' לדילוג).\nבעברית: {p['price_text']}")
        else:
            admin_state["state"] = None
            safe_send(cid, "✅ נשמר")
            show_english_products(cid)
    elif st == "welcomepromo":
        DATA["settings"]["welcome_promo"] = "" if text == "-" else text[:600]
        save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ בוטל" if text == "-" else "✅ נשמר. כך זה יופיע ללקוחות:\n\n" + text[:600])
    elif st in ("ad_title", "ad_footer"):
        DATA["settings"][st] = "" if text == "-" else text[:400]
        save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ נשמר")
        show_ad_menu(cid)
    elif st == "sc_time":
        mt = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text)
        if not mt:
            safe_send(cid, "שלח שעה בפורמט כמו 09:30 (או /cancel)")
            return
        tmp["sc_time"] = f"{int(mt.group(1)):02d}:{mt.group(2)}"
        admin_state["state"] = None
        kb = types.InlineKeyboardMarkup()
        kb.row(btn("כל יום", "sc_day_all"), btn("א׳–ה׳", "sc_day_sun_thu"))
        kb.row(btn("שישי", "sc_day_fri"), btn("שבת", "sc_day_sat"))
        safe_send(cid, "באילו ימים?", reply_markup=kb)
    elif st == "gr_min":
        mode, val = parse_price(text)
        if mode != "num":
            safe_send(cid, "שלח מספר בלבד (0 = בלי מינימום). או /cancel")
            return
        tmp["gr_min"] = val
        admin_state["state"] = "gr_gift"
        safe_send(cid, "מה המתנה? (למשל: שתיל מתנה / משלוח חינם / 10% הנחה בפעם הבאה)")
    elif st == "gr_gift":
        with LOCK:
            DATA["settings"].setdefault("gift_rules", []).append(
                {"who": tmp.get("gr_who", "all"), "min": int(tmp.get("gr_min", 0)), "gift": text[:200]})
            save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ נוסף חוק מתנה:\n" + rule_text(DATA["settings"]["gift_rules"][-1]))
        show_gift_rules(cid)
    elif st == "refamount":
        try:
            v = int(text)
            if v < 0:
                raise ValueError
        except ValueError:
            safe_send(cid, "שלח מספר (0 = בלי הנחת הפניה). או /cancel")
            return
        DATA["settings"]["referral_amount"] = v
        save_data()
        admin_state["state"] = None
        safe_send(cid, f"✅ הנחת חבר מביא חבר: {v}₪")
    elif st == "etamsg":
        DATA["settings"]["eta_msg"] = text
        save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ הודעת 'בדרך' עודכנה. הלקוח יקבל אותה כשתלחץ על 'בדרך'.")
    elif st == "closedmsg":
        DATA["settings"]["closed_msg"] = text
        save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ הודעת הסגירה עודכנה")
    elif st == "np_name":
        tmp["name"] = text
        admin_state["state"] = "np_price"
        safe_send(cid, "מחיר המוצר. אפשר מספר (45), או כל טקסט שתרצה (למשל: החל מ-30₪, לפי גודל, מחיר לתיאום):")
    elif st == "np_price":
        mode, val = parse_price(text)
        tmp["price"] = val if mode == "num" else 0
        tmp["price_text"] = val if mode == "text" else None
        with LOCK:
            pid = f"p{DATA['next_product_num']}"
            DATA["next_product_num"] += 1
            DATA["products"][pid] = {
                "name": tmp["name"], "price": tmp["price"], "category": "כללי",
                "on_deal": False, "deal_price": None, "stock": None, "photo": None, "video": None, "desc": "", "featured": False,
            }
            if tmp.get("price_text"):
                DATA["products"][pid]["price_text"] = tmp["price_text"]
            save_data()
        admin_state["state"] = None
        admin_state["prod_page"] = len(DATA["products"])      # קפיצה לעמוד האחרון, שם המוצר החדש
        safe_send(cid, f"✅ המוצר {tmp['name']} נוסף. אפשר להוסיף לו עכשיו תמונה, תיאור ומלאי:",
                  reply_markup=admin_products_markup())
    elif st == "cr_name":
        with LOCK:
            cid_ = f"c{DATA['next_courier_num']}"
            DATA["next_courier_num"] += 1
            code = secrets.token_hex(8)
            DATA["couriers"][cid_] = {"name": text, "chat_id": None, "code": code}
            save_data()
        admin_state["state"] = None
        link = f"https://t.me/{bot_username()}?start=courier_{code}"
        safe_send(
            cid,
            f"✅ השליח {text} נוסף.\n\nשלח לו את הקישור הזה — כשילחץ עליו הוא יתחבר למערכת ויקבל משלוחים:\n{link}",
            reply_markup=couriers_markup(), disable_web_page_preview=True,
        )
    elif st.startswith("mn_name:"):
        i = int(st.split(":", 1)[1])
        titles = [x["title"] for x in DATA["menu"]]
        if text in titles and titles[i] != text:
            safe_send(cid, "כבר יש כפתור בשם הזה, בחר שם אחר:")
            return
        DATA["menu"][i]["title"] = text
        save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ שם הכפתור עודכן", reply_markup=menu_admin_markup())
    elif st.startswith("mn_text:"):
        i = int(st.split(":", 1)[1])
        DATA["menu"][i]["text"] = m.text
        save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ התוכן עודכן", reply_markup=menu_admin_markup())


def relay_admin_to_customer(m, uid):
    try:
        res = bot.copy_message(uid, m.chat.id, m.message_id)
        chat_log(uid, "a", *msg_fields(m), tgid=getattr(res, "message_id", None))
        bot.send_message(m.chat.id, "נשלח ללקוח ✅")
    except Exception as e:
        print("שליחה ללקוח נכשלה:", e)
        bot.send_message(m.chat.id, "לא הצלחתי לשלוח ללקוח (אולי חסם את הבוט).")


def route_admin(m):
    text = (m.text or "").strip() if m.content_type == "text" else ""
    chat_id = m.chat.id

    if text in ("/cancel", "/end"):
        admin_state["state"] = None
        admin_state["chat_with"] = None
        safe_send(chat_id, "בוטל ✅", reply_markup=admin_menu())
        return

    # מענה ב-Reply (כמו וואטסאפ), גם אחרי הפעלה מחדש
    rep = m.reply_to_message
    if rep is not None:
        uid = admin_reply_map.get(rep.message_id)
        if not uid:
            src = (getattr(rep, "text", None) or getattr(rep, "caption", None) or "")
            mt = re.search(r"🆔\s*(\d{5,})", src)
            if mt:
                uid = int(mt.group(1))
        if uid:
            relay_admin_to_customer(m, uid)
            return

    # תמונת מוצר
    st = admin_state["state"] or ""
    if st.startswith("pphoto:") and m.content_type == "photo":
        pid = st.split(":", 1)[1]
        if pid in DATA["products"]:
            DATA["products"][pid]["photo"] = m.photo[-1].file_id
            save_data()
        admin_state["state"] = None
        safe_send(chat_id, "✅ התמונה נשמרה", reply_markup=admin_products_markup())
        return

    if st == "bc_msg" and not text.startswith("/") and text not in ADMIN_BUTTONS:
        bc_preview(chat_id, m)
        return

    if st == "sc_content" and not text.startswith("/") and text not in ADMIN_BUTTONS:
        ct = m.content_type
        cap = (getattr(m, "caption", None) or "")[:1000]
        if ct == "text":
            sc_ = {"kind": "text", "text": text[:3500]}
        elif ct == "photo":
            sc_ = {"kind": "photo", "text": cap, "file": m.photo[-1].file_id}
        elif ct == "video":
            sc_ = {"kind": "video", "text": cap, "file": m.video.file_id}
        else:
            safe_send(chat_id, "אפשר לשלוח טקסט, תמונה או סרטון. נסה שוב או /cancel")
            return
        admin_state["tmp"] = {"sc": sc_}
        admin_state["state"] = "sc_time"
        safe_send(chat_id, "באיזו שעה לפרסם? (למשל 09:30)")
        return

    if st.startswith("pvideo:") and not text.startswith("/") and text not in ADMIN_BUTTONS:
        if m.content_type == "video":
            pid = st.split(":", 1)[1]
            if pid in DATA["products"]:
                DATA["products"][pid]["video"] = m.video.file_id
                save_data()
            admin_state["state"] = None
            safe_send(chat_id, "✅ הסרטון נשמר. הלקוח יראה כפתור 🎬 בכרטיס המוצר", reply_markup=admin_products_markup())
        else:
            safe_send(chat_id, "צריך לשלוח סרטון (לא תמונה או קובץ). נסה שוב, או /cancel")
        return

    is_cmd = text.startswith("/") or text in ADMIN_BUTTONS

    if is_cmd:
        admin_state["state"] = None      # מעבר למסך אחר מבטל פעולה שהתחילה ולא הסתיימה

    if admin_state["state"] and m.content_type == "text":
        handle_admin_state(m)
        return

    if text in ("/admin", "/dashboard", BTN_DASH):
        safe_send(chat_id, dashboard_text(0), parse_mode="HTML", reply_markup=dashboard_markup())
    elif text in (BTN_CUSTOMERS, "/customers"):
        show_customers(chat_id)
    elif text in (BTN_ORDERS, "/orders"):
        show_orders_admin(chat_id, "open")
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
    elif text in (BTN_CHATS, "/app"):
        open_app_message(chat_id)
    elif text == "/backup":
        ok = do_backup(force=True)
        safe_send(chat_id, "💾 הגיבוי עודכן ✅" if ok else "הגיבוי נכשל, נסה שוב.")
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
        if m.chat.type in ("group", "supergroup") and (m.text or "").startswith("/connect") \
                and str(getattr(m.from_user, "id", "")) == ADMIN_KEY:
            register_target(m.chat)
            return
        if m.chat.type != "private":
            return
        if any(c.get("chat_id") == m.chat.id for c in DATA["couriers"].values()):
            safe_send(m.chat.id, "אתה מוגדר כשליח. הזמנות יגיעו אליך כאן 🚚")
            return
        u, is_new = get_or_create_user(m.from_user)
        if u.get("blocked"):
            return
        if is_new:
            lead_notification(u)
        route_customer(m, u)
    except Exception as e:
        print("שגיאה בטיפול בהודעה:", repr(e))


@bot.my_chat_member_handler()
def on_my_chat_member(upd):
    try:
        on_bot_membership(upd)
    except Exception as e:
        print("שגיאת חיבור קבוצה:", repr(e))


@bot.channel_post_handler(content_types=["text"])
def on_channel_post(m):
    try:
        if (m.text or "").strip().startswith("/connect"):
            request_target(m.chat)      # בערוץ לא רואים מי כתב, לכן תמיד מבקשים אישור
            try:
                bot.delete_message(m.chat.id, m.message_id)
            except Exception:
                pass
    except Exception as e:
        print("שגיאת חיבור ערוץ:", repr(e))


CUSTOMER_EXACT = {"rv_skip", "cart", "clearcart", "checkout", "confirm_order", "browse", "ck_note", "ck_addr", "ck_phone", "backcart"}
CUSTOMER_PREFIX = ("pv_", "add_", "cq_", "cat_", "rate_", "reorder_", "menu_")


def handle_customer_callback(call, data):
    chat_id = call.message.chat.id
    mid = call.message.message_id
    u = get_user(chat_id)
    if not u or u["status"] != "active" or u.get("blocked"):
        answer(call, L(chat_id, "לא זמין כרגע", "Not available right now"))
        return

    if data == "rv_skip":
        if str(pending_input.get(chat_id, "")).startswith("review:"):
            pending_input.pop(chat_id, None)
        answer(call, L(chat_id, "בסדר, תודה! 💙", "OK, thank you! 💙"))
        return

    if data.startswith("pv_"):
        p = DATA["products"].get(data[3:])
        answer(call)
        if p and p.get("video"):
            mk_ = types.InlineKeyboardMarkup()
            if not (p.get("stock") is not None and p["stock"] <= 0):
                mk_.add(btn(L(chat_id, "➕ הוסף לעגלה", "➕ Add to cart"), f"add_{data[3:]}"))
            try:
                bot.send_video(chat_id, p["video"], caption=f"🎬 {pname(p, chat_id)}", reply_markup=mk_)
            except Exception as e:
                print("שליחת סרטון נכשלה:", e)
                safe_send(chat_id, L(chat_id, "לא הצלחנו לשלוח את הסרטון כרגע 🙏", "We couldn't send the video right now 🙏"))
        return

    if data.startswith("menu_"):
        item = next((x for x in DATA["menu"] if x["id"] == data[5:]), None)
        answer(call)
        if item:
            run_menu_item(chat_id, item)
        return

    if data.startswith("add_"):
        if not is_open():
            answer(call, L(chat_id, "העסק סגור כרגע 🔒", "We're closed right now 🔒"), True)
            return
        pid = data[4:]
        p = DATA["products"].get(pid)
        if not p:
            answer(call, L(chat_id, "המוצר לא זמין", "This product isn't available"))
            return
        cart = carts.setdefault(chat_id, {})
        st = p.get("stock")
        if st is not None and cart.get(pid, 0) + 1 > st:
            answer(call, L(chat_id, "אין עוד במלאי 😕", "No more in stock 😕"), True)
            return
        cart[pid] = cart.get(pid, 0) + 1
        answer(call, L(chat_id, f"{p['name']} נוסף ✅ (בעגלה: {sum(cart.values())})",
                       f"{pname(p, chat_id)} added ✅ (in cart: {sum(cart.values())})"))
        return

    if data.startswith("cq_"):
        _, op, pid = data.split("_", 2)
        cart = carts.setdefault(chat_id, {})
        p = DATA["products"].get(pid)
        if op == "p" and p:
            st = p.get("stock")
            if st is not None and cart.get(pid, 0) + 1 > st:
                answer(call, L(chat_id, "אין עוד במלאי 😕", "No more in stock 😕"), True)
                return
            cart[pid] = cart.get(pid, 0) + 1
        elif op == "m":
            cart[pid] = cart.get(pid, 0) - 1
            if cart[pid] <= 0:
                cart.pop(pid, None)
        answer(call)
        show_cart(chat_id, edit=(chat_id, mid))
        return

    if data == "cart":
        answer(call)
        show_cart(chat_id)
        return
    if data == "backcart":
        answer(call)
        show_cart(chat_id, edit=(chat_id, mid))
        return
    if data == "browse":
        answer(call)
        show_products(chat_id)
        return
    if data == "clearcart":
        carts[chat_id] = {}
        answer(call, L(chat_id, "העגלה נוקתה", "Cart emptied"))
        show_cart(chat_id, edit=(chat_id, mid))
        return
    if data.startswith("cat_"):
        _, ci, page = data.split("_")
        answer(call)
        show_category(chat_id, int(ci), int(page))
        return
    if data == "checkout":
        answer(call)
        if not is_open():
            safe_send(chat_id, closed_text(chat_id))
            return
        show_checkout(chat_id, edit=(chat_id, mid))
        return
    if data in ("ck_note", "ck_addr", "ck_phone"):
        kind = {"ck_note": "note", "ck_addr": "addr", "ck_phone": "phone"}[data]
        pending_input[chat_id] = kind
        prompts = {"note": L(chat_id, "📝 כתבו הערה למשלוח (למשל: קומה, קוד לשער, שעה מועדפת):", "📝 Write a delivery note (for example: floor, gate code, preferred time):"),
                   "addr": L(chat_id, "📍 כתבו את הכתובת החדשה:", "📍 Write the new address:"), "phone": L(chat_id, "📞 כתבו את מספר הטלפון:", "📞 Write the phone number:")}
        answer(call)
        safe_send(chat_id, prompts[kind])
        return
    if data == "confirm_order":
        if not is_open():
            answer(call, L(chat_id, "העסק סגור כרגע 🔒", "We're closed right now 🔒"), True)
            safe_send(chat_id, closed_text(chat_id))
            return
        o, problems = place_order(u, drafts.get(chat_id, {}).get("note", ""))
        if problems:
            answer(call, L(chat_id, "חלק מהפריטים אזלו", "Some items are sold out"), True)
            safe_send(chat_id, L(chat_id, "😕 חלק מהפריטים אזלו או שהכמות במלאי קטנה:\n", "😕 Some items are sold out or low in stock:\n") + "\n".join(f"• {esc(x)}" for x in problems) +
                      L(chat_id, "\nעדכנו את העגלה ונסו שוב.", "\nPlease update your cart and try again."), parse_mode="HTML")
            show_cart(chat_id)
            return
        if not o:
            answer(call, L(chat_id, "העגלה ריקה", "Your cart is empty"))
            return
        answer(call, L(chat_id, "ההזמנה נשלחה ✅", "Order sent ✅"))
        try:
            bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
        except Exception:
            pass
        safe_send(chat_id, L(chat_id, "תודה! ההזמנה התקבלה ✅\n\n", "Thank you! We received your order ✅\n\n") + customer_order_text(o) +
                  L(chat_id, "\n\nנעדכן אתכם כאן בכל שלב 💙", "\n\nWe'll update you here at every step 💙"), parse_mode="HTML", reply_markup=main_menu(chat_id))
        sent = send_with_fallback(ADMIN_CHAT_ID, "🆕 <b>הזמנה חדשה!</b>\n\n" + admin_order_text(o) +
                                  "\n\n👇 השיבו (Reply) להודעה כדי לכתוב ללקוח",
                                  lambda w: order_markup(o, w), parse_mode="HTML")
        if sent:
            admin_reply_map[sent.message_id] = u["id"]
        return
    if data.startswith("reorder_"):
        o = find_order(data[8:])
        if not o or o["user_id"] != chat_id:
            answer(call, L(chat_id, "לא נמצא", "Not found"))
            return
        cart = carts[chat_id] = {}
        skipped = []
        for it in o["items"]:
            pid = it.get("pid") if it.get("pid") in DATA["products"] else pid_by_name(it["name"])
            p = DATA["products"].get(pid) if pid else None
            if not p:
                skipped.append(it["name"])
                continue
            qty = it["qty"]
            if p.get("stock") is not None:
                qty = min(qty, p["stock"])
            if qty <= 0:
                skipped.append(it["name"])
                continue
            cart[pid] = qty
        answer(call, L(chat_id, "הוספנו לעגלה 🛒", "Added to cart 🛒"))
        if skipped:
            safe_send(chat_id, L(chat_id, "לא הצלחנו להוסיף (אזל/לא קיים): ", "We couldn't add (sold out / unavailable): ") + ", ".join(skipped))
        show_cart(chat_id)
        return
    if data.startswith("rate_"):
        _, oid, n = data.split("_")
        o = find_order(oid)
        if not o or o["user_id"] != chat_id or o.get("rating"):
            answer(call, L(chat_id, "תודה!", "Thank you!"))
            return
        n = max(1, min(5, int(n)))
        o["rating"] = n
        save_data()
        answer(call, L(chat_id, "תודה על הדירוג! 💙", "Thanks for the rating! 💙"))
        try:
            bot.edit_message_text(L(chat_id, f"תודה על הדירוג! {'⭐' * n}\nנשמח לראותכם שוב 🌿", f"Thanks for the rating! {'⭐' * n}\nHope to see you again 🌿"), chat_id, mid)
        except Exception:
            pass

        def mk(w):
            mk_ = types.InlineKeyboardMarkup()
            mk_.row(*chat_row(u, w))
            return mk_

        send_with_fallback(ADMIN_CHAT_ID, f"{'⭐' * n} דירוג {n}/5 להזמנה #{o['id']} מאת {esc(user_name(u))}"
                           + ("\n⚠️ דירוג נמוך — כדאי ליצור קשר" if n <= 3 else ""), mk, parse_mode="HTML")
        pending_input[chat_id] = f"review:{o['id']}:{n}"
        sk = types.InlineKeyboardMarkup()
        sk.row(btn(L(chat_id, "⏭️ דלג", "⏭️ Skip"), "rv_skip"))
        safe_send(chat_id, L(chat_id, "✍️ רוצים להוסיף כמה מילים? שלחו עכשיו הודעה קצרה, והיא תוצג ללקוחות אחרי אישור.", "✍️ Want to add a few words? Send a short message now, and it will be shown to customers after approval."), reply_markup=sk)
        return
    answer(call)


@bot.callback_query_handler(func=lambda c: True)
def on_callback(call):
    try:
        data = call.data or ""
        chat_id = call.message.chat.id
        mid = call.message.message_id

        if data == "noop":
            answer(call)
            return

        # ---------- לקוח ----------
        if not is_admin(chat_id) and data in ("lang_en", "lang_he"):
            set_language(call, data[5:])
            return
        if not is_admin(chat_id) and (data in CUSTOMER_EXACT or data.startswith(CUSTOMER_PREFIX)):
            handle_customer_callback(call, data)
            return

        # ---------- שליח ----------
        if data.startswith("c_done_"):
            o = find_order(data[7:])
            cour = next((c for c in DATA["couriers"].values() if c.get("chat_id") == chat_id), None)
            if not o or not cour:
                answer(call, "לא נמצא")
                return
            mine = [(k, c) for k, c in DATA["couriers"].items() if c.get("chat_id") == chat_id]
            if o.get("courier_id"):
                cour = next((c for k, c in mine if k == o["courier_id"]), None)
            else:                        # הזמנות ישנות: נשמר בהן רק שם השליח
                cour = next((c for k, c in mine if c["name"] == o.get("courier")), None)
            if not cour:
                answer(call, "ההזמנה הזו לא משויכת אליך", True)
                return
            if o["status"] == STATUS_CANCEL:
                answer(call, "ההזמנה בוטלה", True)
                return
            answer(call, "סומן כנמסר ✅")
            try:
                bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
            except Exception:
                pass
            set_status(o, STATUS_DONE)
            safe_send(ADMIN_CHAT_ID, f"✅ השליח {esc(cour['name'])} סימן שהזמנה #{o['id']} נמסרה ({o['total']}₪).",
                      parse_mode="HTML")
            return

        # ---------- מכאן ומטה: מנהל בלבד ----------
        if not is_admin(chat_id):
            answer(call)
            return

        if data.startswith("dash_"):
            days = int(data[5:])
            answer(call)
            try:
                bot.edit_message_text(dashboard_text(days), chat_id, mid, parse_mode="HTML",
                                      reply_markup=dashboard_markup())
            except Exception as e:
                if "not modified" not in str(e).lower():
                    print("עדכון דשבורד נכשל:", e)
            return
        if data == "open_toggle":
            DATA["settings"]["open"] = not is_open()
            save_data()
            answer(call, "העסק פתוח 🟢" if is_open() else "העסק סגור 🔒")
            try:
                bot.edit_message_text(dashboard_text(0), chat_id, mid, parse_mode="HTML",
                                      reply_markup=dashboard_markup())
            except Exception:
                pass
            return
        if data == "closedmsg":
            admin_state["state"] = "closedmsg"
            answer(call)
            safe_send(chat_id, "שלח את ההודעה שלקוחות יקבלו כשהעסק סגור.\nההודעה הנוכחית:\n\n" +
                      (DATA["settings"].get("closed_msg") or DEFAULT_CLOSED_MSG))
            return
        if data == "etamsg":
            admin_state["state"] = "etamsg"
            answer(call)
            safe_send(chat_id, "שלח את ההודעה שהלקוח יקבל כשההזמנה בדרך (אפשר לכתוב {id} במקום מספר ההזמנה).\nההודעה הנוכחית:\n\n" +
                      (DATA["settings"].get("eta_msg") or DEFAULT_ETA_MSG))
            return
        if data == "reviews":
            answer(call)
            show_reviews_admin(chat_id)
            return
        if data == "targets":
            answer(call)
            show_targets(chat_id)
            return
        if data.startswith(("tgok_", "tgno_")):
            key = data[5:]
            with LOCK:
                t = DATA["pending_targets"].pop(key, None)
                if t and data.startswith("tgok_"):
                    DATA["targets"][key] = {"id": t["id"], "title": t["title"], "type": t["type"],
                                            "active": True, "added": time.time()}
                save_data()
            if not t:
                answer(call, "הבקשה כבר טופלה", True)
                return
            try:
                bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
            except Exception:
                pass
            if data.startswith("tgok_"):
                answer(call, "חובר ✅")
                safe_send(chat_id, f"🔗 חובר בהצלחה: <b>{esc(target_label(t))}</b>", parse_mode="HTML")
            else:
                answer(call, "נדחה")
                try:
                    bot.leave_chat(t["id"])
                except Exception as e:
                    print("יציאה מהצ'אט נכשלה:", e)
                safe_send(chat_id, f"❌ נדחה. הבוט יצא מ-{esc(target_label(t))}.", parse_mode="HTML")
            return
        if data == "english":
            answer(call)
            show_english_products(chat_id)
            return
        if data.startswith("pen_"):
            p = DATA["products"].get(data[4:])
            answer(call)
            if p:
                admin_state["state"] = f"pen_name:{data[4:]}"
                admin_state["tmp"] = {}
                safe_send(chat_id, f"כתוב את השם באנגלית של {p['name']} ('-' למחיקה, /cancel לביטול):")
            return
        if data.startswith("tg_bc_"):
            to = "groups" if data == "tg_bc_all" else data[6:]
            if not bc_list(to):
                answer(call, "אין יעד מחובר", True)
                return
            answer(call)
            admin_state["state"] = "bc_msg"
            admin_state["tmp"] = {"bc_to": to}
            safe_send(chat_id, "📣 שלח עכשיו את ההודעה לפרסום (טקסט, תמונה או סרטון עם כיתוב). לפני השליחה תראה תצוגה ותאשר. /cancel לביטול.")
            return
        if data.startswith("tg_rm_"):
            with LOCK:
                DATA["targets"].pop(data[6:], None)
                save_data()
            answer(call, "הוסר מהרשימה")
            show_targets(chat_id)
            return
        if data == "adm":
            answer(call)
            show_ad_menu(chat_id)
            return
        if data == "adm_now":
            if not target_ids():
                answer(call, "אין קבוצות או ערוצים מחוברים", True)
                return
            answer(call, "מפרסם…")
            sent, failed = post_to_targets({"kind": "menu"})
            safe_send(chat_id, f"📣 המודעה נשלחה ל-{sent} יעדים ✅" + (f"\n⚠️ נכשל ב: {', '.join(failed)}" if failed else ""))
            return
        if data == "ad_botbtn":
            DATA["settings"]["ad_bot_button"] = not DATA["settings"].get("ad_bot_button")
            save_data()
            answer(call, "עודכן ✅")
            show_ad_menu(chat_id)
            return
        if data in ("ad_title", "ad_footer"):
            answer(call)
            admin_state["state"] = data
            safe_send(chat_id, ("שלח כותרת חדשה למודעה:" if data == "ad_title" else "שלח את הפרטים שיופיעו בתחתית (משלוחים, מינימום הזמנה וכו'). '-' למחיקה:")
                      + "\nכרגע: " + (DATA["settings"].get(data) or "אין"))
            return
        if data == "sched":
            answer(call)
            show_schedules(chat_id)
            return
        if data in ("sc_add", "sc_menu"):
            answer(call)
            if data == "sc_menu":
                admin_state["tmp"] = {"sc": {"kind": "menu"}}
                admin_state["state"] = "sc_time"
                safe_send(chat_id, "באיזו שעה לפרסם את מודעת התפריט? (למשל 09:30)")
            else:
                admin_state["tmp"] = {}
                admin_state["state"] = "sc_content"
                safe_send(chat_id, "שלח עכשיו את התוכן לפרסום: טקסט, או תמונה/סרטון עם כיתוב. /cancel לביטול.")
            return
        if data.startswith("sc_day_"):
            key = data[7:]
            tmp_ = admin_state.get("tmp") or {}
            if key not in DAYSETS or not tmp_.get("sc") or not tmp_.get("sc_time"):
                answer(call, "התהליך פג, התחל מחדש", True)
                return
            with LOCK:
                DATA["meta"]["sched_seq"] = DATA["meta"].get("sched_seq", 0) + 1
                sch = dict(tmp_["sc"], id=DATA["meta"]["sched_seq"], time=tmp_["sc_time"],
                           days=list(DAYSETS[key][0]), active=True, last="")
                DATA["schedules"].append(sch)
                save_data()
            admin_state["tmp"] = {}
            answer(call, "נשמר ✅")
            safe_send(chat_id, f"✅ נקבע פרסום #{sch['id']}: {sch['time']}, {DAYSETS[key][1]}")
            show_schedules(chat_id)
            return
        if data.startswith(("sc_tg_", "sc_del_")):
            try:
                sid = int(data.split("_")[2])
            except (IndexError, ValueError):
                answer(call)
                return
            with LOCK:
                if data.startswith("sc_del_"):
                    DATA["schedules"] = [x for x in DATA["schedules"] if x["id"] != sid]
                else:
                    for x in DATA["schedules"]:
                        if x["id"] == sid:
                            x["active"] = not x.get("active", True)
                save_data()
            answer(call, "עודכן ✅")
            show_schedules(chat_id)
            return
        if data.startswith(("rv_ok_", "rv_del_")):
            try:
                rid = int(data.split("_")[2])
            except (IndexError, ValueError):
                answer(call)
                return
            r = next((x for x in DATA["reviews"] if x["id"] == rid), None)
            if not r:
                answer(call, "הביקורת כבר לא קיימת")
                return
            with LOCK:
                if data.startswith("rv_ok_"):
                    r["status"] = "ok"
                else:
                    DATA["reviews"] = [x for x in DATA["reviews"] if x["id"] != rid]
                save_data()
            answer(call, "אושרה ✅ — תוצג ללקוחות" if data.startswith("rv_ok_") else "נמחקה 🗑️")
            try:
                bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
            except Exception:
                pass
            return
        if data == "bc_start":
            answer(call)
            admin_state["state"] = "bc_msg"
            admin_state["tmp"] = {"bc_to": "customers"}
            safe_send(chat_id, f"📣 <b>שידור לכל הלקוחות</b> ({len(bc_recipients())} לקוחות פעילים)\n\n"
                               "שלח עכשיו את ההודעה: טקסט, או תמונה/סרטון עם כיתוב.\n"
                               "לפני השליחה תראה איך זה ייראה ותאשר. /cancel לביטול.", parse_mode="HTML")
            return
        if data == "bc_cancel":
            admin_state["tmp"] = {}
            answer(call, "בוטל")
            try:
                bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
            except Exception:
                pass
            return
        if data == "bc_go":
            bmid = (admin_state.get("tmp") or {}).get("bc_mid")
            bto = (admin_state.get("tmp") or {}).get("bc_to", "customers")
            if not bmid:
                answer(call, "אין הודעה לשידור", True)
                return
            admin_state["tmp"] = {}
            answer(call, "השידור התחיל 📣")
            try:
                bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
            except Exception:
                pass
            threading.Thread(target=bc_run, args=(chat_id, bmid, bto), daemon=True).start()
            return
        if data.startswith("pvdel_"):
            p = DATA["products"].get(data[6:])
            if p:
                p["video"] = None
                save_data()
            answer(call, "הסרטון הוסר")
            try:
                bot.edit_message_reply_markup(chat_id, mid, reply_markup=admin_products_markup())
            except Exception:
                pass
            return
        if data == "welcomepromo":
            admin_state["state"] = data
            answer(call)
            safe_send(chat_id, "🎉 שלח את ההודעה שכל לקוח חדש יקבל כשהוא נכנס לבוט (למשל: ברוכים הבאים! לקוחות חדשים מקבלים מתנה 🌱).\n"
                               "'-' לביטול.\nכרגע: " + (promo_text() or "אין"))
            return
        if data == "gifts":
            answer(call)
            show_gift_rules(chat_id)
            return
        if data == "gr_add":
            answer(call)
            admin_state["state"] = None
            m = types.InlineKeyboardMarkup()
            m.row(btn("👋 ללקוח חדש (הזמנה ראשונה)", "gr_who_new"))
            m.row(btn("👥 לכל לקוח, בכל הזמנה", "gr_who_all"))
            safe_send(chat_id, "למי המתנה מיועדת?", reply_markup=m)
            return
        if data in ("gr_who_new", "gr_who_all"):
            answer(call)
            admin_state["tmp"] = {"gr_who": "new" if data == "gr_who_new" else "all"}
            admin_state["state"] = "gr_min"
            safe_send(chat_id, "מה סכום הקנייה המינימלי ב-₪ כדי לקבל את המתנה?\n(למשל 200. שלח 0 אם אין מינימום)")
            return
        if data.startswith("gr_del_"):
            try:
                i = int(data[7:])
                with LOCK:
                    DATA["settings"]["gift_rules"].pop(i)
                    save_data()
                answer(call, "החוק נמחק ✅")
            except (ValueError, IndexError):
                answer(call, "לא נמצא")
            show_gift_rules(chat_id)
            return
        if data == "refamount":
            admin_state["state"] = "refamount"
            answer(call)
            safe_send(chat_id, f"שלח את סכום ההנחה ב-₪ לחבר מביא חבר (כרגע {DATA['settings'].get('referral_amount', 50)}₪).")
            return
        if data == "backup_now":
            ok = do_backup(force=True)
            answer(call, "💾 הגיבוי עודכן ✅" if ok else "הגיבוי נכשל", not ok)
            return

        if data.startswith("ver_re_"):
            u = get_user(data[7:])
            if not u or u["status"] != "pending":
                answer(call, "הבקשה הזו כבר טופלה", True)
                return
            u["status"] = "id"
            clear_verification_photos(u, mid)
            answer(call, "ביקשתי תמונות מחדש 📸")
            safe_send(u["id"], L(u["id"], "📸 צריך לשלוח שוב את תמונות האימות.", "📸 Please send your verification photos again."))
            send_step_prompt(u)
            safe_send(chat_id, f"📸 ביקשתי מ-{user_name(u)} לשלוח שוב את התמונות. כשישלח, תקבל כאן כפתור אישור.")
            return
        if data.startswith("ver_ok_") or data.startswith("ver_no_"):
            uid = data.split("_", 2)[2]
            u = get_user(uid)
            if not u:
                answer(call, "לא נמצא")
                return
            if u["status"] != "pending":     # הודעה ישנה: לא משנים לקוח שכבר טופל
                answer(call, "הבקשה הזו כבר טופלה", True)
                try:
                    bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
                except Exception:
                    pass
                return
            if data.startswith("ver_ok_"):
                u["status"] = "name"
                save_data()
                answer(call, "אושר ✅")
                safe_send(u["id"], L(u["id"], "🎉 האימות אושר! עוד כמה פרטים קצרים ונתחיל.", "🎉 You're approved! Just a few short details and we'll begin."))
                send_step_prompt(u)
                label = "✅ אושר"
            else:
                u["status"] = "rejected"
                save_data()
                answer(call, "נדחה")
                safe_send(u["id"], L(u["id"], "לא הצלחנו לאמת את הפרטים. אפשר לנסות שוב — שלחו /start ותמונות ברורות יותר.",
                                    "We couldn't verify your details. You can try again: send /start and clearer photos."))
                label = "❌ נדחה"
            try:
                bot.edit_message_caption(f"{call.message.caption or ''}\n\n{label}", chat_id, mid, reply_markup=None)
            except Exception:
                pass
            failed = clear_verification_photos(u, mid)
            done = safe_send(chat_id, f"{label}: {user_name(u)}\n🆔 {u['id']}\n" + (
                "🧹 תמונות האימות נמחקו." if not failed else
                "⚠️ התמונות נמחקו מהבוט, אבל טלגרם לא הרשה למחוק חלק מההודעות כאן (כנראה עברו 48 שעות). מחק אותן ידנית."))
            if done:
                admin_reply_map[done.message_id] = u["id"]
            return
        if data == "verpurge":
            answer(call)
            m = types.InlineKeyboardMarkup()
            m.row(btn("🗑️ כן, מחק", "verpurge_yes"), btn("ביטול", "noop"))
            safe_send(chat_id, f"למחוק מהבוט את תמונות האימות של {len(old_photo_users())} לקוחות שכבר טופלו?\n"
                               "אי אפשר לשחזר. לקוחות שמחכים לאישור לא נכללים.", reply_markup=m)
            return
        if data == "verpurge_yes":
            olds = old_photo_users()
            for u in olds:
                clear_verification_photos(u)
            answer(call, "נמחק ✅")
            safe_send(chat_id, f"🧹 נמחקו תמונות האימות של {len(olds)} לקוחות מהבוט.\n"
                               "תמונות ישנות שנשלחו לצ'אט הזה צריך למחוק מכאן ידנית.")
            return
        if data.startswith("ver_view_"):
            u = get_user(data[9:])
            answer(call)
            if u and u.get("id_photo"):
                try:
                    remember_ver_msg(u, bot.send_photo(chat_id, u["id_photo"], caption=f"🪪 {user_name(u)}\n🆔 {u['id']}"))
                    if u.get("selfie"):
                        remember_ver_msg(u, bot.send_photo(chat_id, u["selfie"], caption=f"🤳 {user_name(u)}\n🆔 {u['id']}"))
                except Exception as e:
                    print("שליחת תמונות אימות נכשלה:", e)
            return
        if data.startswith("blk_"):
            u = get_user(data[4:])
            if u:
                u["blocked"] = not u.get("blocked")
                save_data()
                answer(call, "הלקוח נחסם 🚫" if u["blocked"] else "החסימה בוטלה ✅")
                try:
                    bot.edit_message_text(customer_card(u), chat_id, mid, parse_mode="HTML",
                                          reply_markup=cust_markup(u, True))
                except Exception:
                    try:
                        bot.edit_message_reply_markup(chat_id, mid, reply_markup=cust_markup(u, False))
                    except Exception:
                        pass
            return

        if data == "app_pw":
            answer(call)
            admin_state["state"] = "set_pw"
            safe_send(chat_id, "🔑 שלח עכשיו את הסיסמה החדשה לאפליקציה (לפחות 6 תווים).\n"
                               "ההודעה תימחק מיד. /cancel לביטול.")
            return
        if data == "app_out":
            answer(call, "כל המכשירים נותקו ✅", True)
            with LOCK:
                DATA["sessions"].clear()
                save_data()
            return

        if data.startswith("chat_"):
            uid = int(data[5:])
            u = get_user(uid)
            admin_state["chat_with"] = uid
            admin_state["state"] = None
            answer(call, "מצב צ'אט פעיל")
            safe_send(chat_id, f"💬 מצב צ'אט עם {user_name(u) if u else uid} פעיל.\n"
                               "כל הודעה שתכתוב עכשיו תישלח אליו. /end לסיום.")
            return

        if data.startswith("cust_"):
            u = get_user(data[5:])
            answer(call)
            if u:
                send_with_fallback(chat_id, customer_card(u), lambda w: cust_markup(u, w), parse_mode="HTML")
            return

        # הזמנות
        if data == "ord_open" or data == "ord_hist":
            answer(call)
            show_orders_admin(chat_id, "open" if data == "ord_open" else "hist")
            return
        if data.startswith("o_ok_"):
            o = find_order(data[5:])
            if o and o["status"] == STATUS_NEW:
                set_status(o, STATUS_OK)
                answer(call, "הלקוח קיבל אישור ✅")
                refresh_admin_order(o, chat_id, mid)
            else:
                answer(call)
            return
        if data.startswith("o_way_"):
            o = find_order(data[6:])
            if o and o["status"] in (STATUS_NEW, STATUS_OK):
                set_status(o, STATUS_COURIER)
                answer(call, "הלקוח קיבל: בדרך אליו 🚗")
                refresh_admin_order(o, chat_id, mid)
            else:
                answer(call)
            return
        if data.startswith("o_cour_"):
            o = find_order(data[7:])
            answer(call)
            if not o:
                return
            if not DATA["couriers"]:
                safe_send(chat_id, "אין שליחים במאגר. הוסף שליח דרך '🚚 שליחים'.")
                return
            m = types.InlineKeyboardMarkup()
            for cid, c in DATA["couriers"].items():
                tag = "" if c.get("chat_id") else " (לא מחובר)"
                m.add(btn(f"🚚 {c['name']}{tag}", f"o_send_{o['id']}_{cid}"))
            safe_send(chat_id, f"למי לשלוח את הזמנה #{o['id']}?", reply_markup=m)
            return
        if data.startswith("o_send_"):
            _, _, oid, cid = data.split("_", 3)
            o = find_order(oid)
            c = DATA["couriers"].get(cid)
            if not o or not c:
                answer(call, "לא נמצא")
                return
            if o["status"] in (STATUS_DONE, STATUS_CANCEL):
                answer(call, "ההזמנה כבר סגורה", True)
                return
            if not c.get("chat_id"):
                answer(call, "השליח עדיין לא התחבר דרך הקישור שלו", True)
                return
            km = types.InlineKeyboardMarkup()
            km.add(btn("✅ נמסר", f"c_done_{o['id']}"))
            sent = safe_send(c["chat_id"], courier_text(o), reply_markup=km, parse_mode="HTML")
            if not sent:
                answer(call, "השליחה לשליח נכשלה", True)
                return
            o["courier"] = c["name"]
            o["courier_id"] = cid
            save_data()
            set_status(o, STATUS_COURIER)
            answer(call, "נשלח לשליח ✅")
            safe_send(chat_id, f"🚚 הזמנה #{o['id']} נשלחה ל{esc(c['name'])}.", parse_mode="HTML")
            return
        if data.startswith("o_done_"):
            o = find_order(data[7:])
            if o and o["status"] not in (STATUS_DONE, STATUS_CANCEL):
                set_status(o, STATUS_DONE)
                answer(call, "סומן כנמסר")
                refresh_admin_order(o, chat_id, mid)
            else:
                answer(call)
            return
        if data.startswith("o_cancel_"):
            o = find_order(data[9:])
            if o and o["status"] not in (STATUS_DONE, STATUS_CANCEL):
                set_status(o, STATUS_CANCEL)
                answer(call, "בוטלה (המלאי הוחזר)")
                refresh_admin_order(o, chat_id, mid)
            else:
                answer(call)
            return

        # מוצרים
        if data.startswith("ppage_"):
            admin_state["prod_page"] = int(data[6:])
            answer(call)
            try:
                bot.edit_message_reply_markup(chat_id, mid, reply_markup=admin_products_markup())
            except Exception as e:
                print("מעבר עמוד נכשל:", e)
            return
        if data.startswith(("editname_", "editprice_", "dealon_", "pstock_", "pdesc_", "pphoto_", "pvideo_")):
            kind, pid = data.split("_", 1)
            if pid not in DATA["products"]:
                answer(call, "המוצר לא נמצא")
                return
            state_name = {"editname": "editname", "editprice": "editprice", "dealon": "dealprice",
                          "pstock": "pstock", "pdesc": "pdesc", "pphoto": "pphoto", "pvideo": "pvideo"}[kind]
            admin_state["state"] = f"{state_name}:{pid}"
            answer(call)
            prompts = {
                "editname": "שלח שם חדש", "editprice": "שלח מחיר חדש: מספר (45) או כל טקסט (למשל: החל מ-30₪, לפי גודל)", "dealon": "שלח מחיר מבצע (מספר)",
                "pstock": "שלח כמות במלאי (מספר, 0 = אזל, '-' = ללא הגבלה)",
                "pdesc": "שלח תיאור קצר למוצר ('-' למחיקה)", "pphoto": "שלח עכשיו תמונה של המוצר 📷", "pvideo": "שלח עכשיו סרטון קצר של המוצר 🎬",
            }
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
        if data.startswith("pfeat_"):
            pid = data[6:]
            if pid in DATA["products"]:
                DATA["products"][pid]["featured"] = not DATA["products"][pid].get("featured")
                save_data()
            answer(call, "עודכן ⭐")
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
                m.row(btn("🗑️ כן, מחק", f"pdelc_{pid}"), btn("ביטול", "noop"))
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
            elif c:
                m = types.InlineKeyboardMarkup()
                m.row(btn("🔄 נתק והפק קישור חדש", f"crnew_{data[7:]}"), btn("ביטול", "noop"))
                safe_send(chat_id, f"🚚 {c['name']} מחובר.\nאם החליף טלפון או שמישהו אחר התחבר במקומו, אפשר לנתק ולהפיק קישור חדש:",
                          reply_markup=m)
            return
        if data.startswith("crnew_"):
            c = DATA["couriers"].get(data[6:])
            if not c:
                answer(call, "לא נמצא")
                return
            with LOCK:
                c["chat_id"] = None
                c["code"] = secrets.token_hex(8)
                save_data()
            answer(call, "נותק ✅")
            link = f"https://t.me/{bot_username()}?start=courier_{c['code']}"
            safe_send(chat_id, f"הקישור החדש של {c['name']}:\n{link}", disable_web_page_preview=True)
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


# =====================================================================
#  אפליקציית צ'אטים (Mini App בתוך טלגרם) + שרת בריאות
# =====================================================================
APP_URL = (os.environ.get("APP_URL") or os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("RAILWAY_PUBLIC_DOMAIN")
           or "https://zmach-bot-1.onrender.com").strip().rstrip("/")
if not APP_URL.startswith(("http://", "https://")):
    APP_URL = "https://" + APP_URL
SESSION_SECONDS = 30 * 86400
_login_fails = {}   # ip -> [מספר כישלונות, חסום עד]
_login_lock = threading.Lock()
_login_recent = []  # זמני ניסיונות הסיסמה האחרונים, מכל הכתובות יחד
LOGIN_WINDOW = 600
LOGIN_MAX_TOTAL = 20


def login_attempt_allowed(ip):
    """סופר ניסיון סיסמה לפני הבדיקה. המגבלה הכללית עובדת גם אם מזייפים כתובת IP."""
    now = time.time()
    with _login_lock:
        _login_recent[:] = [t for t in _login_recent if now - t < LOGIN_WINDOW]
        for k in [k for k, v in _login_fails.items() if now - v[2] > LOGIN_WINDOW]:
            del _login_fails[k]
        rec = _login_fails.get(ip, [0, 0, now])
        if rec[1] > now or len(_login_recent) >= LOGIN_MAX_TOTAL:
            return False
        _login_recent.append(now)
        rec = [rec[0] + 1, 0, now]
        if rec[0] >= 5:
            rec = [0, now + 300, now]
        _login_fails[ip] = rec
        return True


def login_succeeded(ip):
    with _login_lock:
        _login_fails.pop(ip, None)
        _login_recent.clear()


def _hash_pw(pw, salt_hex):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt_hex), 120000).hex()


def set_panel_password(pw):
    salt = secrets.token_hex(16)
    with LOCK:
        DATA["settings"]["panel_pw"] = {"salt": salt, "hash": _hash_pw(pw, salt)}
        for k in [k for k, v in DATA["sessions"].items() if v.get("kind") == "pw"]:
            del DATA["sessions"][k]
        save_data()


def check_panel_password(pw):
    rec = DATA["settings"].get("panel_pw")
    if not rec or not pw:
        return False
    try:
        return hmac.compare_digest(_hash_pw(pw, rec["salt"]), rec["hash"])
    except Exception:
        return False


def new_session(kind):
    tok = secrets.token_urlsafe(32)
    h = hashlib.sha256(tok.encode()).hexdigest()
    now = time.time()
    with LOCK:
        ss = DATA["sessions"]
        for k in [k for k, v in ss.items() if v.get("exp", 0) < now]:
            del ss[k]
        while len(ss) >= 30:
            del ss[min(ss, key=lambda k: ss[k].get("exp", 0))]
        ss[h] = {"exp": now + SESSION_SECONDS, "kind": kind}
        save_data()
    return tok


def valid_session(tok):
    if not tok:
        return False
    rec = DATA["sessions"].get(hashlib.sha256(tok.encode()).hexdigest())
    return bool(rec and rec.get("exp", 0) > time.time())


def verify_init_data(init):
    """בודק חתימה של טלגרם ושהמשתמש הוא המנהל."""
    try:
        pairs = dict(urllib.parse.parse_qsl(init, keep_blank_values=True))
        got = pairs.pop("hash", "")
        check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got):
            return False
        if time.time() - int(pairs.get("auth_date", "0")) > 86400:
            return False
        return str(json.loads(pairs.get("user", "{}")).get("id")) == ADMIN_KEY
    except Exception:
        return False


def _preview(x):
    if not x:
        return ""
    body = x["x"] or KIND_LABEL.get(x["k"], "") or "הודעה"
    if x["k"] != "text" and x["x"]:
        body = KIND_LABEL.get(x["k"], "") + " " + x["x"]
    body = body.replace("\n", " ")[:80]
    return ("אתה: " if x["d"] == "a" else "") + body


def api_chats():
    out = []
    with LOCK:
        for uid, u in DATA["users"].items():
            msgs = DATA["chats"].get(uid) or []
            last = msgs[-1] if msgs else None
            rd = DATA["chat_meta"].get(uid, {}).get("read", 0)
            out.append({
                "id": uid, "name": user_name(u), "un": u.get("username", ""), "blocked": bool(u.get("blocked")),
                "last": _preview(last), "ts": last["ts"] if last else 0,
                "unread": sum(1 for x in msgs if x["d"] == "c" and x["ts"] > rd),
            })
    out.sort(key=lambda c: (-c["ts"], c["name"]))
    return {"chats": out[:400]}


USER_STATUS_LABEL = {"id": "ממתין לתעודה", "selfie": "ממתין לסלפי", "pending": "ממתין לאישור שלך",
                     "name": "ממלא פרטים", "address": "ממלא פרטים", "phone": "ממלא פרטים",
                     "active": "מאומת ✅", "rejected": "נדחה ❌"}


def api_chat(uid, after):
    u = get_user(uid)
    if not u:
        return None
    with LOCK:
        msgs = [x for x in (DATA["chats"].get(str(uid)) or []) if x["i"] > after]
        DATA["chat_meta"].setdefault(str(uid), {})["read"] = time.time()
        orders = [o for o in DATA["orders"] if str(o["user_id"]) == str(uid)]
        done = [o for o in orders if o["status"] == STATUS_DONE]
        info = {
            "name": user_name(u), "un": u.get("username", ""), "phone": u.get("phone", ""),
            "address": u.get("address", ""), "status": USER_STATUS_LABEL.get(u.get("status"), u.get("status", "")),
            "credit": u.get("credit", 0), "blocked": bool(u.get("blocked")),
            "orders": len(orders), "done": len(done), "spent": sum(o.get("total", 0) for o in done),
            "open": ", ".join(f"#{o['id']} ({o['status']})" for o in orders if o["status"] in OPEN_STATUSES),
            "created": now_str(u.get("created")), "tg": chat_url(u) if u.get("username") else "",
            "orders_list": [{"id": o["id"], "status": o["status"], "total": o.get("total", 0),
                             "items": ", ".join(f"{i['name']} ×{i['qty']}" for i in o.get("items", []))[:120],
                             "actions": order_actions(o)} for o in orders[-6:][::-1]],
        }
    return {"msgs": msgs, "info": info}


def order_actions(o):
    st = o["status"]
    if st == STATUS_NEW:
        return ["ok", "way", "cancel"]
    if st == STATUS_OK:
        return ["way", "done", "cancel"]
    if st == STATUS_COURIER:
        return ["done", "cancel"]
    return []


def api_order(oid, action):
    o = find_order(oid)
    if not o:
        return False, "הזמנה לא נמצאה"
    if action not in order_actions(o):
        return False, "הפעולה לא זמינה בסטטוס הנוכחי"
    target = {"ok": STATUS_OK, "way": STATUS_COURIER, "done": STATUS_DONE, "cancel": STATUS_CANCEL}[action]
    set_status(o, target)
    chat_log(o["user_id"], "a", "text", f"📦 עדכון: הזמנה #{o['id']} — {target}")
    return True, ""


def api_products():
    return {"products": [{"id": pid, "name": p["name"], "price": price_label(p), "stock": p.get("stock")}
                         for pid, p in DATA["products"].items()]}


def api_sendproduct(uid, pid):
    u, p = get_user(uid), DATA["products"].get(pid)
    if not u or not p:
        return False, "לא נמצא"
    send_product_card(int(uid), pid)
    chat_log(uid, "a", "photo" if p.get("photo") else "text", f"🌿 {p['name']} — {price_label(p)}", p.get("photo"))
    return True, ""


def api_block(uid, blocked):
    u = get_user(uid)
    if not u:
        return False
    with LOCK:
        u["blocked"] = bool(blocked)
        save_data()
    return True


def api_quick_get():
    return {"list": list(DATA["settings"].get("quick") or [])}


def api_quick_save(lst):
    clean = [str(x).strip()[:300] for x in (lst or []) if str(x).strip()][:20]
    with LOCK:
        DATA["settings"]["quick"] = clean
        save_data()


def api_sendphoto(uid, data, caption):
    u = get_user(uid)
    if not u:
        return False, "לקוח לא נמצא"
    if len(data) < 100 or len(data) > 6 * 1024 * 1024:
        return False, "התמונה לא תקינה או גדולה מדי"
    f = io.BytesIO(data)
    f.name = "photo.jpg"
    try:
        sent = bot.send_photo(int(uid), f, caption=(caption or "")[:900] or None)
    except Exception as e:
        print("שליחת תמונה מהאפליקציה נכשלה:", e)
        return False, "לא הצלחתי לשלוח (אולי הלקוח חסם את הבוט)"
    fid = None
    try:
        fid = sent.photo[-1].file_id
    except Exception:
        pass
    chat_log(uid, "a", "photo", caption or "", fid, tgid=getattr(sent, "message_id", None))
    return True, ""


def api_send(uid, text):
    u = get_user(uid)
    if not u:
        return False, "לקוח לא נמצא"
    text = (text or "").strip()
    if not text:
        return False, "הודעה ריקה"
    try:
        sent = bot.send_message(int(uid), text[:3500])
    except Exception as e:
        print("שליחה מהאפליקציה נכשלה:", e)
        return False, "לא הצלחתי לשלוח (אולי הלקוח חסם את הבוט)"
    chat_log(uid, "a", "text", text[:3500], tgid=getattr(sent, "message_id", None))
    return True, ""


def api_delete(uid, i, everyone):
    with LOCK:
        msg = next((x for x in (DATA["chats"].get(str(uid)) or []) if x["i"] == i), None)
    if not msg:
        return False, "ההודעה לא נמצאה"
    if everyone:
        if not msg.get("m"):
            return False, "את ההודעה הזו אי אפשר למחוק אצל הלקוח, אפשר רק מהאפליקציה"
        try:
            bot.delete_message(int(uid), msg["m"])
        except Exception as e:
            print("מחיקת הודעה אצל הלקוח נכשלה:", e)
            return False, "טלגרם לא מאפשר למחוק אותה אצל הלקוח (עברו יותר מ-48 שעות או שכבר נמחקה)"
    with LOCK:
        lst = DATA["chats"].get(str(uid)) or []
        DATA["chats"][str(uid)] = [x for x in lst if x["i"] != i]
        save_data()
    return True, ""


def api_file(fid):
    if not re.fullmatch(r"[\w\-]{10,250}", fid or ""):
        return None, None
    info = bot.get_file(fid)
    data = bot.download_file(info.file_path)
    if len(data) > 8 * 1024 * 1024:
        return None, None
    path = (info.file_path or "").lower()
    ctype = "image/png" if path.endswith(".png") else "image/webp" if path.endswith(".webp") else "image/jpeg"
    return data, ctype


APP_READY = threading.Event()   # האפליקציה נפתחת רק אחרי שהשחזור הסתיים, כדי שלא תדרוס את הגיבוי


class AppHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _reply(self, code, body, ctype="application/json; charset=utf-8", cache="no-store"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, obj):
        self._reply(code, json.dumps(obj, ensure_ascii=False))

    def _ip(self):
        fwd = self.headers.get("X-Forwarded-For", "")
        return (fwd.split(",")[0].strip() if fwd else self.client_address[0]) or "?"

    def _token(self, q):
        h = self.headers.get("Authorization", "")
        if h.startswith("Bearer "):
            return h[7:].strip()
        return (q.get("t") or [""])[0]

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > 20000:
            if n > 0:
                self.close_connection = True
            return {}
        try:
            d = json.loads(self.rfile.read(n).decode("utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def do_HEAD(self):
        self._reply(200, b"", "text/plain; charset=utf-8")

    def do_GET(self):
        try:
            url = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(url.query)
            p = url.path
            if p in ("/app", "/app/"):
                self._reply(200, APP_HTML, "text/html; charset=utf-8")
                return
            if not p.startswith("/api/"):
                self._reply(200, b"OK", "text/plain; charset=utf-8")
                return
            if not APP_READY.is_set():
                self._json(503, {"error": "הבוט עולה, נסה שוב בעוד רגע"})
                return
            if not valid_session(self._token(q)):
                self._json(401, {"error": "נדרשת כניסה"})
                return
            if p == "/api/me":
                self._json(200, {"ok": True})
            elif p == "/api/chats":
                self._json(200, api_chats())
            elif p == "/api/chat":
                try:
                    after = int((q.get("after") or ["0"])[0])
                except ValueError:
                    after = 0
                r = api_chat((q.get("uid") or [""])[0], after)
                self._json(200, r) if r else self._json(404, {"error": "לקוח לא נמצא"})
            elif p == "/api/quick":
                self._json(200, api_quick_get())
            elif p == "/api/products":
                self._json(200, api_products())
            elif p == "/api/file":
                data, ctype = api_file((q.get("id") or [""])[0])
                if data:
                    self._reply(200, data, ctype, cache="private, max-age=86400")
                else:
                    self._json(404, {"error": "קובץ לא נמצא"})
            else:
                self._json(404, {"error": "לא נמצא"})
        except Exception as e:
            print("שגיאת שרת:", repr(e))
            try:
                self._json(500, {"error": "שגיאה בשרת"})
            except Exception:
                pass

    def do_POST(self):
        try:
            url = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(url.query)
            p = url.path
            if not APP_READY.is_set():
                self.close_connection = True
                self._json(503, {"error": "הבוט עולה, נסה שוב בעוד רגע"})
                return
            if p == "/api/sendphoto":
                if not valid_session(self._token(q)):
                    self.close_connection = True
                    self._json(401, {"error": "נדרשת כניסה"})
                    return
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = 0
                if n <= 0 or n > 6 * 1024 * 1024:
                    self.close_connection = True
                    self._json(400, {"error": "התמונה גדולה מדי"})
                    return
                raw = self.rfile.read(n)
                ok, err = api_sendphoto((q.get("uid") or [""])[0], raw, (q.get("cap") or [""])[0])
                self._json(200, {"ok": True}) if ok else self._json(400, {"error": err})
                return
            body = self._body()
            if p == "/api/login":
                if body.get("initData"):
                    if verify_init_data(str(body["initData"])):
                        self._json(200, {"token": new_session("tg")})
                    else:
                        self._json(401, {"error": "החשבון הזה לא מורשה. אפשר להיכנס עם סיסמה."})
                    return
                if not DATA["settings"].get("panel_pw"):
                    self._json(401, {"error": "עוד לא נקבעה סיסמה. בבוט: צ'אטים ← הגדר סיסמה."})
                    return
                ip = self._ip()
                if not login_attempt_allowed(ip):
                    self._json(429, {"error": "יותר מדי ניסיונות. נסה שוב בעוד כמה דקות, או היכנס דרך טלגרם."})
                    return
                if check_panel_password(str(body.get("password", ""))):
                    login_succeeded(ip)
                    self._json(200, {"token": new_session("pw")})
                else:
                    self._json(401, {"error": "סיסמה שגויה"})
                return
            if not valid_session(self._token(q)):
                self._json(401, {"error": "נדרשת כניסה"})
                return
            if p == "/api/send":
                ok, err = api_send(str(body.get("uid", "")), str(body.get("text", "")))
                self._json(200, {"ok": True}) if ok else self._json(400, {"error": err})
            elif p == "/api/order":
                try:
                    oid = int(body.get("oid"))
                except (TypeError, ValueError):
                    oid = 0
                ok, err = api_order(oid, str(body.get("action", "")))
                self._json(200, {"ok": True}) if ok else self._json(400, {"error": err})
            elif p == "/api/sendproduct":
                ok, err = api_sendproduct(str(body.get("uid", "")), str(body.get("pid", "")))
                self._json(200, {"ok": True}) if ok else self._json(400, {"error": err})
            elif p == "/api/block":
                ok = api_block(str(body.get("uid", "")), bool(body.get("blocked")))
                self._json(200, {"ok": True}) if ok else self._json(404, {"error": "לקוח לא נמצא"})
            elif p == "/api/quick":
                api_quick_save(body.get("list") if isinstance(body.get("list"), list) else [])
                self._json(200, {"ok": True})
            elif p == "/api/delete":
                try:
                    mi = int(body.get("i"))
                except (TypeError, ValueError):
                    mi = -1
                ok, err = api_delete(str(body.get("uid", "")), mi, bool(body.get("everyone")))
                self._json(200, {"ok": True}) if ok else self._json(400, {"error": err})
            elif p == "/api/logout":
                tok = self._token(q)
                with LOCK:
                    DATA["sessions"].pop(hashlib.sha256(tok.encode()).hexdigest(), None)
                    save_data()
                self._json(200, {"ok": True})
            else:
                self._json(404, {"error": "לא נמצא"})
        except Exception as e:
            print("שגיאת שרת:", repr(e))
            try:
                self._json(500, {"error": "שגיאה בשרת"})
            except Exception:
                pass

    def log_message(self, *args):
        pass


def open_app_message(chat_id):
    """הודעת מנהל עם כפתור שפותח את אפליקציית הצ'אטים."""
    has_pw = bool(DATA["settings"].get("panel_pw"))
    m = types.InlineKeyboardMarkup()
    try:
        m.add(types.InlineKeyboardButton("💬 פתח את הצ'אטים", web_app=types.WebAppInfo(url=APP_URL + "/app")))
    except Exception:
        m.add(types.InlineKeyboardButton("💬 פתח את הצ'אטים", url=APP_URL + "/app"))
    m.row(btn("🔑 הגדר / שנה סיסמה", "app_pw"), btn("🚪 נתק מכשירים", "app_out"))
    text = ("💬 <b>אפליקציית הצ'אטים</b>\n\n"
            "לחץ על הכפתור כדי לפתוח: רשימת כל הלקוחות, שיחה כמו בוואטסאפ ופרטי הלקוח.\n\n")
    if has_pw:
        text += f"📱 <b>במכשיר אחר</b>: פתח את הקישור והכנס את הסיסמה שקבעת:\n{APP_URL}/app"
    else:
        text += "📱 כדי להיכנס גם ממכשיר אחר: לחץ 🔑 והגדר סיסמה."
    safe_send(chat_id, text, parse_mode="HTML", reply_markup=m, disable_web_page_preview=True)


def setup_menu_button():
    """כפתור התפריט ליד תיבת ההקלדה אצל המנהל פותח ישר את האפליקציה."""
    try:
        bot.set_chat_menu_button(int(ADMIN_CHAT_ID),
                                 types.MenuButtonWebApp("💬 צ'אטים", types.WebAppInfo(url=APP_URL + "/app")))
    except Exception as e:
        print("הגדרת כפתור התפריט נכשלה:", e)


def run_health_server():
    port = int(os.environ.get("PORT", 10000))
    server = ThreadingHTTPServer(("0.0.0.0", port), AppHandler)
    server.daemon_threads = True
    server.serve_forever()


APP_HTML = r"""<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Heebo:wght@500;700;900&display=swap">
<title>צ'אטים</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{--bg:#0b0b0d;--panel:#17171c;--ink:#f5f5ef;--mute:#8f8f9a;--lime:#c6ff00;--pink:#ff2e93;--cyan:#00e5ff;--line:#2b2b33;--tape:#ffe600}
*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent}
html,body{height:100%;font-family:"Heebo",system-ui,-apple-system,"Segoe UI",Arial,sans-serif;background:var(--bg);color:var(--ink)}
.screen{position:fixed;inset:0;display:flex;flex-direction:column;
  background:
   radial-gradient(520px 320px at 0% 0%,#ff2e9322,transparent 70%),
   radial-gradient(520px 360px at 100% 100%,#c6ff0018,transparent 70%),
   repeating-linear-gradient(135deg,#ffffff06 0 2px,transparent 2px 14px),var(--bg)}
.hidden{display:none!important}
.bar{background:#000;color:var(--ink);padding:10px 12px;display:flex;align-items:center;gap:10px;min-height:60px;border-bottom:3px solid var(--lime);box-shadow:0 4px 0 var(--pink)}
.bar h1{font-size:23px;flex:1;font-weight:900;letter-spacing:.5px;color:var(--lime);text-shadow:0 0 12px #c6ff0099,2px 2px 0 var(--pink);transform:rotate(-1.2deg)}
.bar .sub{font-size:12px;color:var(--cyan);font-weight:600}
.ib{background:#111;border:2px solid var(--line);color:var(--ink);font-size:20px;padding:5px 9px;border-radius:10px;cursor:pointer;box-shadow:2px 2px 0 #000}
.ib:active{transform:translate(2px,2px);box-shadow:none}
.av{width:44px;height:44px;border-radius:50%;background:#000;color:var(--lime);border:2.5px solid var(--lime);box-shadow:0 0 10px #c6ff0066,3px 3px 0 var(--pink);display:flex;align-items:center;justify-content:center;font-weight:900;font-size:19px;flex:none}
#login{align-items:center;justify-content:center;padding:24px;gap:12px;text-align:center}
#login .card{background:#000;border:3px solid var(--lime);border-radius:6px;padding:26px 22px;width:100%;max-width:360px;box-shadow:8px 8px 0 var(--pink);display:flex;flex-direction:column;gap:14px;transform:rotate(-1deg)}
#login h2{color:var(--lime);font-weight:900;font-size:26px;text-shadow:0 0 14px #c6ff0088}
input,textarea{font:inherit;color:var(--ink);border:2px solid var(--line);border-radius:12px;padding:11px 13px;width:100%;outline:none;background:#101014}
input:focus,textarea:focus{border-color:var(--lime);box-shadow:0 0 0 3px #c6ff0033}
::placeholder{color:#6b6b75}
.btn{background:var(--lime);color:#000;border:2.5px solid #000;border-radius:10px;padding:12px;font:inherit;font-weight:900;font-size:16px;cursor:pointer;box-shadow:4px 4px 0 var(--pink);text-transform:uppercase}
.btn:active{transform:translate(3px,3px);box-shadow:1px 1px 0 var(--pink)}
.btn:disabled{opacity:.5}
.err{color:var(--pink);font-size:14px;min-height:18px;font-weight:700}
.search{padding:10px 12px;background:transparent}
.search input{background:#000;border:2px solid var(--line);border-radius:30px;padding:10px 16px}
#ul{flex:1;overflow-y:auto;padding:4px 0 16px}
.row{display:flex;align-items:center;gap:12px;padding:11px 13px;margin:9px 12px;background:var(--panel);border:2px solid var(--line);border-radius:14px;box-shadow:4px 4px 0 #000;cursor:pointer}
.row:active{transform:translate(3px,3px);box-shadow:1px 1px 0 #000}
.row.hot{border-color:var(--lime);box-shadow:4px 4px 0 var(--pink)}
.row .mid{flex:1;min-width:0}
.row .nm{font-weight:900;font-size:17px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.row .lm{color:var(--mute);font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:2px}
.row .end{display:flex;flex-direction:column;align-items:flex-end;gap:6px;font-size:12px;color:var(--mute)}
.row .end.un{color:var(--lime)}
.badge{background:var(--pink);color:#fff;border-radius:6px;min-width:24px;height:24px;padding:0 7px;display:flex;align-items:center;justify-content:center;font-size:13px;font-weight:900;box-shadow:0 0 10px #ff2e9399;transform:rotate(-4deg)}
.empty{padding:40px 20px;text-align:center;color:var(--mute);font-weight:600}
#info{background:#0e0e12cc;border-bottom:2px dashed var(--line);padding:12px 16px;font-size:14px;line-height:1.7;max-height:48vh;overflow-y:auto}
#info b{color:var(--cyan)}
#info a.btn{display:inline-block;margin-top:8px;text-decoration:none;padding:8px 14px;font-size:14px}
#msgs{flex:1;overflow-y:auto;padding:12px 10px 8px;display:flex;flex-direction:column;gap:6px}
.day{align-self:center;background:var(--tape);color:#000;font-size:12px;font-weight:900;padding:3px 16px;margin:10px 0;transform:rotate(-2deg);box-shadow:2px 2px 0 #000;clip-path:polygon(0 8%,3% 0,97% 0,100% 8%,98% 50%,100% 92%,97% 100%,3% 100%,0 92%,2% 50%)}
.b{max-width:84%;padding:8px 11px 5px;border-radius:14px;font-size:15.5px;line-height:1.4;word-wrap:break-word;overflow-wrap:anywhere;white-space:pre-wrap;cursor:pointer}
.b.c{align-self:flex-start;background:#1c1c22;color:var(--ink);border:2px solid var(--line);border-top-right-radius:3px;box-shadow:3px 3px 0 #000}
.b.a{align-self:flex-end;background:var(--lime);color:#000;font-weight:600;border:2px solid #000;border-top-left-radius:3px;box-shadow:3px 3px 0 var(--pink)}
.b img{display:block;max-width:100%;max-height:300px;border-radius:8px;margin-bottom:4px;border:2px solid #000}
.b .tm{display:block;text-align:left;font-size:11px;opacity:.6;margin-top:2px;font-weight:700}
.b .lbl{opacity:.75;font-style:italic}
.tools{display:flex;gap:8px;padding:8px 10px 2px;background:#000;overflow-x:auto;border-top:3px solid var(--pink)}
.chip{background:#000;color:var(--lime);border:2px solid var(--lime);border-radius:8px;padding:6px 12px;font:inherit;font-size:13.5px;font-weight:800;cursor:pointer;white-space:nowrap;box-shadow:2px 2px 0 var(--pink)}
.chip:active{transform:translate(2px,2px);box-shadow:none}
#comp{background:#000;padding:8px 10px;display:flex;gap:8px;align-items:flex-end;padding-bottom:max(10px,env(safe-area-inset-bottom))}
#comp textarea{border-radius:22px;max-height:120px;resize:none;height:46px}
#send{width:48px;height:48px;border-radius:50%;background:var(--lime);color:#000;border:2.5px solid #000;font-size:21px;font-weight:900;flex:none;cursor:pointer;box-shadow:3px 3px 0 var(--pink)}
#send:active{transform:translate(2px,2px);box-shadow:none}
#send:disabled{opacity:.5}
#sheet{position:fixed;inset:0;background:#000a;display:flex;align-items:flex-end;z-index:8}
#sheet .box{background:#0f0f13;width:100%;max-height:78vh;border-radius:18px 18px 0 0;display:flex;flex-direction:column;border-top:4px solid var(--lime);box-shadow:0 -6px 0 var(--pink)}
#sheet .hd{display:flex;align-items:center;padding:14px 16px;font-weight:900;font-size:17px;border-bottom:2px dashed var(--line);gap:8px;color:var(--lime)}
#sheet .bd{overflow-y:auto;padding:4px 0 14px}
.it{padding:13px 16px;border-bottom:1px solid var(--line);display:flex;gap:10px;align-items:center;cursor:pointer}
.it .t{flex:1}
.sm{background:var(--lime);color:#000;border:2px solid #000;border-radius:8px;padding:6px 13px;font:inherit;font-size:13px;font-weight:900;cursor:pointer;box-shadow:2px 2px 0 var(--pink)}
.sm.red{background:var(--pink);color:#fff}.sm.gray{background:#2b2b33;color:var(--ink)}.sm:disabled{opacity:.5}
.ord{border:2px solid var(--line);border-radius:10px;padding:9px 11px;margin-top:9px;background:#14141a}
.ord .acts{display:flex;gap:7px;flex-wrap:wrap;margin-top:8px}
#toast{position:fixed;bottom:90px;left:50%;transform:translateX(-50%) rotate(-1deg);background:var(--pink);color:#fff;padding:10px 18px;border-radius:6px;font-size:14px;font-weight:900;z-index:9;max-width:90%;box-shadow:4px 4px 0 #000}
</style>
</head>
<body>
<div id="login" class="screen hidden">
  <div class="card">
    <h2>🔥 הבוס הגדול</h2>
    <div style="color:#667781;font-size:14px">כניסה למנהל</div>
    <input id="pw" type="password" placeholder="סיסמה" autocomplete="current-password">
    <button class="btn" id="lbtn">כניסה</button>
    <div class="err" id="lerr"></div>
    <div style="color:#667781;font-size:12px">אם עוד לא קבעת סיסמה: בבוט לחץ "💬 צ'אטים" ואז "🔑 הגדר סיסמה".</div>
  </div>
</div>

<div id="list" class="screen hidden">
  <div class="bar"><h1>🔥 צ'אטים</h1><button class="ib" id="logout" title="יציאה">🚪</button></div>
  <div class="search"><input id="q" placeholder="חיפוש לקוח…"></div>
  <div id="ul"></div>
</div>

<div id="chat" class="screen hidden">
  <div class="bar">
    <button class="ib" id="back">➜</button>
    <div class="av" id="cav">?</div>
    <div style="flex:1;min-width:0"><div id="cnm" style="font-weight:600;font-size:17px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis"></div><div class="sub" id="csub"></div></div>
    <button class="ib" id="ibtn" title="פרטי לקוח">ℹ️</button>
  </div>
  <div id="info" class="hidden"></div>
  <div id="msgs"></div>
  <div class="tools">
    <button class="chip" id="tq">⚡ תשובות מהירות</button>
    <button class="chip" id="tp">📦 שלח מוצר</button>
    <button class="chip" id="tc">📷 תמונה</button>
    <input type="file" id="file" accept="image/*" class="hidden">
  </div>
  <div id="comp">
    <textarea id="ta" rows="1" placeholder="הקלד הודעה…"></textarea>
    <button id="send">➤</button>
  </div>
</div>
<div id="sheet" class="hidden"><div class="box"><div class="hd"><span id="sht" style="flex:1"></span><button class="sm gray" id="shx">סגור</button></div><div class="bd" id="shb"></div></div></div>
<div id="toast" class="hidden"></div>

<script>
(function(){
var tg=window.Telegram&&window.Telegram.WebApp;
if(tg){try{tg.ready();tg.expand();}catch(e){}}
function $(id){return document.getElementById(id);}
function el(tag,cls,txt){var e=document.createElement(tag);if(cls)e.className=cls;if(txt!==undefined&&txt!==null)e.textContent=txt;return e;}
var token='';try{token=localStorage.getItem('zt')||'';}catch(e){}
function setTok(t){token=t;try{localStorage.setItem('zt',t);}catch(e){}}
var pollT=null,cur=null,lastI=0,lastDay='',chats=[],lastInfo='',seen={};
function stopPolls(){if(pollT){clearInterval(pollT);pollT=null;}}
function poll(fn,ms){stopPolls();pollT=setInterval(function(){if(!document.hidden)fn();},ms);}
function show(id){['login','list','chat'].forEach(function(s){$(s).classList.toggle('hidden',s!==id);});}
function toast(t){var x=$('toast');x.textContent=t;x.classList.remove('hidden');setTimeout(function(){x.classList.add('hidden');},2600);}
function api(path,body){
  var o={headers:{'Authorization':'Bearer '+token}};
  if(body!==undefined){o.method='POST';o.headers['Content-Type']='application/json';o.body=JSON.stringify(body);}
  return fetch(path,o).then(function(r){
    if(r.status===401){showLogin();throw new Error('auth');}
    return r.json().then(function(j){if(!r.ok)throw new Error(j.error||'שגיאה');return j;});
  });
}
function login(body){
  return fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
    .then(function(r){return r.json().then(function(j){return {ok:r.ok,j:j};});});
}
function showLogin(msg){stopPolls();show('login');$('lerr').textContent=msg||'';}
var TZ='Asia/Jerusalem';
function hhmm(ts){return new Date(ts*1000).toLocaleTimeString('he-IL',{hour:'2-digit',minute:'2-digit',timeZone:TZ});}
function dkey(ts){return new Date(ts*1000).toLocaleDateString('en-CA',{timeZone:TZ});}
function dlabel(ts){var k=dkey(ts),t=dkey(Date.now()/1000),y=dkey(Date.now()/1000-86400);
  if(k===t)return 'היום';if(k===y)return 'אתמול';return new Date(ts*1000).toLocaleDateString('he-IL',{day:'numeric',month:'long',year:'numeric',timeZone:TZ});}
function stamp(ts){if(!ts)return '';var k=dkey(ts);if(k===dkey(Date.now()/1000))return hhmm(ts);
  if(k===dkey(Date.now()/1000-86400))return 'אתמול';return new Date(ts*1000).toLocaleDateString('he-IL',{day:'numeric',month:'numeric',timeZone:TZ});}
function ini(n){n=(n||'?').trim();return n?n.charAt(0):'?';}

/* ---------- רשימה ---------- */
function showList(){cur=null;show('list');loadList();poll(loadList,5000);}
function loadList(){api('/api/chats').then(function(j){chats=j.chats;renderList();}).catch(function(){});}
function renderList(){
  var q=$('q').value.trim().toLowerCase(),ul=$('ul');ul.textContent='';
  var f=chats.filter(function(c){return !q||((c.name||'')+' '+(c.un||'')).toLowerCase().indexOf(q)>-1;});
  if(!f.length){ul.appendChild(el('div','empty','אין לקוחות להצגה'));return;}
  f.forEach(function(c){
    var r=el('div','row'+(c.unread?' hot':'')),av=el('div','av',ini(c.name)),mid=el('div','mid'),end=el('div','end'+(c.unread?' un':''));
    mid.appendChild(el('div','nm',c.name+(c.blocked?' 🚫':'')));
    mid.appendChild(el('div','lm',c.last||'אין הודעות עדיין'));
    end.appendChild(el('div','',stamp(c.ts)));
    if(c.unread)end.appendChild(el('div','badge',String(c.unread)));
    r.appendChild(av);r.appendChild(mid);r.appendChild(end);
    r.onclick=function(){openChat(c);};
    ul.appendChild(r);
  });
}
$('q').oninput=renderList;
$('logout').onclick=function(){try{api('/api/logout',{});}catch(e){}setTok('');showLogin();};

/* ---------- צ'אט ---------- */
function openChat(c){
  cur=c.id;lastI=0;lastDay='';lastInfo='';seen={};$('msgs').textContent='';$('info').classList.toggle('hidden',infoPref()==='0');
  $('cnm').textContent=c.name;$('csub').textContent=c.un?('\u2066@'+c.un+'\u2069'):'';$('cav').textContent=ini(c.name);
  show('chat');loadChat(true);poll(function(){loadChat(false);},2500);
}
function nearBottom(){var m=$('msgs');return m.scrollHeight-m.scrollTop-m.clientHeight<140;}
function loadChat(first){
  var id=cur;if(!id)return;
  api('/api/chat?uid='+encodeURIComponent(id)+'&after='+lastI).then(function(j){
    if(cur!==id)return;
    var stick=first||nearBottom(),m=$('msgs');
    j.msgs.forEach(function(x){addMsg(x);if(x.i>lastI)lastI=x.i;});
    renderInfo(j.info);
    if(stick&&j.msgs.length)m.scrollTop=m.scrollHeight;
    if(first&&!j.msgs.length&&!m.children.length)m.appendChild(el('div','empty','אין הודעות עדיין. כתוב משהו ללקוח 👇'));
    if(j.msgs.length){var e=m.querySelector('.empty');if(e)e.remove();}
  }).catch(function(){});
}
var KL={photo:'📷 תמונה',voice:'🎤 הודעה קולית',sticker:'🏷️ סטיקר',document:'📎 קובץ',video:'🎬 וידאו',audio:'🎵 אודיו',video_note:'🎬 וידאו',location:'📍 מיקום',contact:'👤 איש קשר'};
function addMsg(x){
  if(seen[x.i])return;seen[x.i]=1;
  var m=$('msgs'),k=dkey(x.ts);
  if(k!==lastDay){lastDay=k;m.appendChild(el('div','day',dlabel(x.ts)));}
  var b=el('div','b '+(x.d==='a'?'a':'c'));
  if(x.k==='photo'&&x.f){var im=document.createElement('img');im.loading='lazy';
    im.src='/api/file?id='+encodeURIComponent(x.f)+'&t='+encodeURIComponent(token);b.appendChild(im);}
  else if(x.k!=='text'){b.appendChild(el('div','lbl',KL[x.k]||('['+x.k+']')));}
  if(x.x)b.appendChild(el('div','',x.x));
  b.appendChild(el('span','tm',hhmm(x.ts)));
  b.onclick=function(){msgMenu(x,b);};
  m.appendChild(b);
}
function msgMenu(x,node){
  var b=sheet('פעולות על ההודעה');
  function item(label,fn,cls){var r=el('div','it');r.appendChild(el('div','t',label));if(cls)r.firstChild.style.color=cls;r.onclick=fn;b.appendChild(r);return r;}
  if(x.x)item('📋 העתק טקסט',function(){
    try{navigator.clipboard.writeText(x.x);toast('הועתק ✅');}catch(e){toast('לא הצלחתי להעתיק');}closeSheet();});
  function del(everyone,r){
    var armed=r.getAttribute('data-a');
    if(!armed){r.setAttribute('data-a','1');r.firstChild.textContent='⚠️ בטוח? לחץ שוב';setTimeout(function(){r.removeAttribute('data-a');},3000);return;}
    api('/api/delete',{uid:cur,i:x.i,everyone:everyone}).then(function(){node.remove();toast('נמחק ✅');closeSheet();})
      .catch(function(e){if(e.message!=='auth')toast(e.message||'המחיקה נכשלה');closeSheet();});
  }
  if(x.m){var r1=item('🗑️ מחק לכולם (גם אצל הלקוח)',function(){del(true,r1);},'#ff2e93');}
  var r2=item('🧹 מחק רק מהאפליקציה',function(){del(false,r2);});
}
var AL={ok:'✅ אשר',way:'🚗 בדרך',done:'✔️ נמסרה',cancel:'❌ בטל'};
function renderInfo(i){
  var d=$('info');if(!i)return;var sig=JSON.stringify(i);if(sig===lastInfo)return;lastInfo=sig;d.textContent='';
  function line(l,v){if(v===''||v===null||v===undefined)return;var p=el('div');p.appendChild(el('b','',l+': '));p.appendChild(document.createTextNode(String(v)));d.appendChild(p);}
  line('שם',i.name);line('שם משתמש',i.un?('\u2066@'+i.un+'\u2069'):'');line('טלפון',i.phone);line('כתובת',i.address);
  line('סטטוס',i.status);line('הזמנות',i.orders+' (נמסרו: '+i.done+')');line('סה"כ רכישות',i.spent+'₪');
  if(i.credit)line('קרדיט',i.credit+'₪');if(i.open)line('הזמנות פתוחות',i.open);
  line('הצטרף',i.created);if(i.blocked)line('חסום','כן');
  if(i.orders_list&&i.orders_list.length){var h=el('div');h.style.marginTop='8px';h.appendChild(el('b','','הזמנות אחרונות:'));d.appendChild(h);
    i.orders_list.forEach(function(o){var w=el('div','ord');w.appendChild(el('div','','#'+o.id+' • '+o.status+' • '+o.total+'₪'));
      var it=el('div','',o.items);it.style.color='#667781';w.appendChild(it);
      if(o.actions.length){var ac=el('div','acts');o.actions.forEach(function(a){var lb=AL[a],bt=el('button','sm'+(a==='cancel'?' red':''),lb),armed=false;
        bt.onclick=function(){if(a==='cancel'&&!armed){armed=true;bt.textContent='בטוח? לחץ שוב';setTimeout(function(){armed=false;bt.textContent=lb;},3000);return;}
          bt.disabled=true;api('/api/order',{oid:o.id,action:a}).then(function(){toast('עודכן ✅');loadChat(true);}).catch(function(e){toast(e.message);bt.disabled=false;});};
        ac.appendChild(bt);});w.appendChild(ac);}
      d.appendChild(w);});}
  var bb=el('button','sm'+(i.blocked?'':' red'),i.blocked?'✅ שחרר חסימה':'🚫 חסום לקוח');bb.style.margin='10px 0 0';
  bb.onclick=function(){api('/api/block',{uid:cur,blocked:!i.blocked}).then(function(){toast('עודכן ✅');loadChat(true);}).catch(function(e){toast(e.message);});};
  d.appendChild(bb);
  if(i.tg){var a=el('a','btn','פתח בטלגרם');a.href=i.tg;a.target='_blank';a.rel='noopener';
    a.onclick=function(e){if(tg&&tg.openTelegramLink&&i.tg.indexOf('https://t.me/')===0){e.preventDefault();tg.openTelegramLink(i.tg);}};d.appendChild(a);}
}
function infoPref(){try{return localStorage.getItem('zi');}catch(e){return null;}}
$('ibtn').onclick=function(){var h=$('info').classList.toggle('hidden');try{localStorage.setItem('zi',h?'0':'1');}catch(e){}};
$('back').onclick=function(){showList();};
function sendMsg(){
  var ta=$('ta'),t=ta.value.trim();if(!t||!cur)return;
  var btn=$('send');btn.disabled=true;
  api('/api/send',{uid:cur,text:t}).then(function(){ta.value='';ta.style.height='44px';loadChat(true);})
    .catch(function(e){if(e.message!=='auth')toast(e.message||'השליחה נכשלה');})
    .then(function(){btn.disabled=false;});
}
$('send').onclick=sendMsg;
$('ta').oninput=function(){this.style.height='44px';this.style.height=Math.min(this.scrollHeight,120)+'px';};
$('ta').onkeydown=function(e){if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();sendMsg();}};
document.addEventListener('visibilitychange',function(){if(!document.hidden){if(cur)loadChat(false);else if(!$('list').classList.contains('hidden'))loadList();}});

/* ---------- כלים בצ'אט ---------- */
function sheet(title){$('sht').textContent=title;var b=$('shb');b.textContent='';$('sheet').classList.remove('hidden');return b;}
function closeSheet(){$('sheet').classList.add('hidden');}
$('shx').onclick=closeSheet;
$('sheet').onclick=function(e){if(e.target===this)closeSheet();};
$('tq').onclick=function(){
  api('/api/quick').then(function(j){
    var b=sheet('⚡ תשובות מהירות');
    j.list.forEach(function(t){var r=el('div','it');r.appendChild(el('div','t',t));
      r.onclick=function(){var ta=$('ta');ta.value=(ta.value?ta.value+' ':'')+t;ta.oninput();closeSheet();ta.focus();};b.appendChild(r);});
    var ed=el('div','it'),eb=el('button','sm gray','✏️ ערוך את התשובות');eb.onclick=function(){editQuick(j.list);};ed.appendChild(eb);b.appendChild(ed);
  }).catch(function(){});
};
function editQuick(list){
  var b=sheet('✏️ תשובות מהירות — שורה לכל תשובה');
  var t=document.createElement('textarea');t.style.height='220px';t.value=list.join('\n');
  var w=el('div','it');w.style.flexDirection='column';w.style.alignItems='stretch';w.appendChild(t);
  var sv=el('button','sm','שמור');sv.style.padding='10px';
  sv.onclick=function(){api('/api/quick',{list:t.value.split('\n')}).then(function(){toast('נשמר ✅');closeSheet();}).catch(function(e){toast(e.message);});};
  w.appendChild(sv);b.appendChild(w);
}
$('tp').onclick=function(){
  api('/api/products').then(function(j){
    var b=sheet('📦 שלח מוצר ללקוח');
    if(!j.products.length)b.appendChild(el('div','empty','אין מוצרים'));
    j.products.forEach(function(p){var r=el('div','it');
      r.appendChild(el('div','t',p.name+' — '+p.price+((p.stock!==null&&p.stock<=0)?' (אזל)':'')));
      var s=el('button','sm','שלח');
      s.onclick=function(){s.disabled=true;api('/api/sendproduct',{uid:cur,pid:p.id}).then(function(){toast('נשלח ללקוח ✅');closeSheet();loadChat(true);}).catch(function(e){toast(e.message);s.disabled=false;});};
      r.appendChild(s);b.appendChild(r);});
  }).catch(function(){});
};
$('tc').onclick=function(){$('file').click();};
$('file').onchange=function(){
  var f=this.files&&this.files[0];this.value='';if(!f||!cur)return;
  var img=new Image(),url=URL.createObjectURL(f),uid=cur;
  img.onload=function(){
    var sc=Math.min(1,1280/Math.max(img.width,img.height)),c=document.createElement('canvas');
    c.width=Math.round(img.width*sc);c.height=Math.round(img.height*sc);
    c.getContext('2d').drawImage(img,0,0,c.width,c.height);URL.revokeObjectURL(url);
    c.toBlob(function(bl){
      var cap=$('ta').value.trim();toast('שולח תמונה…');
      fetch('/api/sendphoto?uid='+encodeURIComponent(uid)+'&cap='+encodeURIComponent(cap),
        {method:'POST',headers:{'Authorization':'Bearer '+token,'Content-Type':'image/jpeg'},body:bl})
      .then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||'שגיאה');});})
      .then(function(){$('ta').value='';toast('נשלח ✅');loadChat(true);})
      .catch(function(e){toast(e.message);});
    },'image/jpeg',0.85);
  };
  img.onerror=function(){toast('לא הצלחתי לקרוא את התמונה');};img.src=url;
};

/* ---------- כניסה ---------- */
function doPw(){
  var p=$('pw').value;if(!p)return;$('lbtn').disabled=true;$('lerr').textContent='';
  login({password:p}).then(function(r){
    if(r.ok){setTok(r.j.token);$('pw').value='';showList();}else{$('lerr').textContent=r.j.error||'שגיאה';}
  }).catch(function(){$('lerr').textContent='אין חיבור, נסה שוב';}).then(function(){$('lbtn').disabled=false;});
}
$('lbtn').onclick=doPw;
$('pw').onkeydown=function(e){if(e.key==='Enter')doPw();};
if(tg&&tg.initData){
  login({initData:tg.initData}).then(function(r){
    if(r.ok){setTok(r.j.token);showList();}else{showLogin(r.j.error);}
  }).catch(function(){showLogin('אין חיבור, נסה שוב');});
}else if(token){
  api('/api/me').then(function(){showList();}).catch(function(){showLogin();});
}else{showLogin();}
})();
</script>
</body>
</html>
"""


# =====================================================================
#  הפעלה
# =====================================================================
def _on_term(signum, frame):
    print("התקבל SIGTERM - מבצע גיבוי אחרון")
    try:
        if APP_READY.is_set():           # באמצע שחזור אסור לדרוס את הגיבוי
            do_backup(force=True)
    except Exception:
        pass
    os._exit(0)


def run_bot():
    backoff = 5
    last_alert = 0
    while True:
        try:
            bot.infinity_polling(skip_pending=False)
            time.sleep(2)
        except Exception as e:
            print("שגיאת polling:", repr(e))
            if time.time() - last_alert > 900:
                last_alert = time.time()
                try:
                    bot.send_message(ADMIN_CHAT_ID, f"⚠️ הבוט נתקל בתקלת חיבור וינסה שוב אוטומטית.\n{repr(e)[:200]}")
                except Exception:
                    pass
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    threading.Thread(target=run_health_server, daemon=True).start()
    setup_menu_button()
    try:
        signal.signal(signal.SIGTERM, _on_term)
    except Exception as e:
        print("לא ניתן לרשום SIGTERM:", e)
    status = restore_from_telegram()
    APP_READY.set()
    print("מצב נתונים:", status)
    try:
        bot_name = "@" + bot_username()
    except Exception as e:
        bot_name = "שם הבוט לא זוהה"
        print("זיהוי שם הבוט נכשל:", repr(e))
    print("מחובר כ:", bot_name, "| אפליקציה:", APP_URL + "/app")
    try:
        bot.remove_webhook()             # webhook פעיל חוסם קבלת הודעות ב-polling
    except Exception as e:
        print("ניקוי webhook נכשל:", repr(e))
    if not DATA["meta"].get("backup_msg_id"):
        _backup_state["dirty"] = True
    threading.Thread(target=backup_worker, daemon=True).start()
    threading.Thread(target=daily_worker, daemon=True).start()
    threading.Thread(target=schedule_worker, daemon=True).start()
    try:
        bot.send_message(
            ADMIN_CHAT_ID,
            f"✅ הבוט פעיל: {bot_name}\n🔗 {APP_URL}/app\n💾 {status}\n👥 {len(DATA['users'])} לקוחות • 🧾 {len(DATA['orders'])} הזמנות",
            disable_notification=True,
        )
    except Exception as e:
        print("הודעת הפעלה למנהל נכשלה:", e)
    print("הבוט פעיל ומאזין...")
    run_bot()
