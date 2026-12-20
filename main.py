import os
import io
import re
import json
import time
import html
import signal
import threading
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

DEFAULT_ETA_MSG = (
    "🚗 הזמנה #{id} בדרך אליכם!\n\n"
    "🌿 השליח כבר יצא לדרך — צפי הגעה: עד 45 דקות 💙"
)

DEFAULT_CLOSED_MSG = "🔒 העסק סגור כרגע ולא מקבל הזמנות חדשות. אפשר לדפדף ולחזור אלינו בקרוב — נשמח לראותכם! 💙"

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
                     "first_gift": "צמח מיני במתנה 🌱", "referral_amount": 50},
        "meta": {"saved_at": 0, "backup_msg_id": None, "last_backup": 0, "last_daily": ""},
    }


def normalize(d):
    base = default_data()
    for k, v in base.items():
        if k not in d:
            d[k] = v
    for k, v in base["settings"].items():
        d["settings"].setdefault(k, v)
    for k, v in base["meta"].items():
        d["meta"].setdefault(k, v)
    for p in d["products"].values():
        p.setdefault("stock", None)
        p.setdefault("photo", None)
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


def restore_from_telegram():
    """בעליה: מחפש גיבוי מוצמד בצ'אט המנהל ומשחזר אותו אם הוא חדש מהמקומי."""
    try:
        chat = bot.get_chat(ADMIN_CHAT_ID)
        pm = getattr(chat, "pinned_message", None)
        doc = getattr(pm, "document", None) if pm else None
        if not doc or (doc.file_name or "") != BACKUP_FILENAME:
            return "לא נמצא גיבוי קודם"
        info = bot.get_file(doc.file_id)
        raw = bot.download_file(info.file_path)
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
def main_menu():
    try:
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True, is_persistent=True)
    except TypeError:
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
        send_home(chat_id, f"שלום שוב {esc(user_name(u))}! 💙")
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
    safe_send(m.chat.id, f"🚚 שלום {esc(cour['name'])}! הוגדרת כשליח. הזמנות למשלוח יגיעו אליך כאן.",
              parse_mode="HTML")
    safe_send(ADMIN_CHAT_ID, f"✅ השליח {esc(cour['name'])} התחבר בהצלחה.", parse_mode="HTML")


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
    uname = f"\n@{u['username']}" if u.get("username") else ""
    try:
        bot.send_photo(ADMIN_CHAT_ID, u["id_photo"], caption=f"🪪 תעודת זהות — {user_name(u)}\n🆔 {u['id']}")
    except Exception as e:
        print("שליחת תעודה למנהל נכשלה:", e)
    cap = f"🤳 סלפי — {user_name(u)}{uname}\n🆔 {u['id']}"

    def mk(w):
        mk_ = types.InlineKeyboardMarkup()
        mk_.row(btn("✅ אשר", f"ver_ok_{u['id']}"), btn("❌ דחה", f"ver_no_{u['id']}"))
        mk_.row(*chat_row(u, w))
        return mk_

    sent = None
    for flag in (True, False):
        try:
            sent = bot.send_photo(ADMIN_CHAT_ID, u["selfie"], caption=cap, reply_markup=mk(flag))
            break
        except Exception as e:
            print("שליחת סלפי נכשלה:", e)
    if sent:
        admin_reply_map[sent.message_id] = u["id"]


def finish_registration(u):
    uid = u["id"]
    safe_send(
        uid,
        f"🎉 מעולה {esc(u['name'])}, סיימנו! עכשיו אפשר להזמין, לדבר עם נציג ועוד.\nבחרו אפשרות מהתפריט:" + gift_line(u),
        reply_markup=main_menu(), parse_mode="HTML",
    )
    send_home(uid, "", keyboard=False)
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
        m.row(btn("📋 כרטיס לקוח", f"cust_{u['id']}"))
        return m

    sent = send_with_fallback(ADMIN_CHAT_ID, text, mk, parse_mode="HTML")
    if sent:
        admin_reply_map[sent.message_id] = u["id"]


# =====================================================================
#  צד לקוח: מוצרים
# =====================================================================
PAGE = 5


def product_text(p):
    lines = [f"🌿 <b>{esc(p['name'])}</b>"]
    if p.get("desc"):
        lines.append(esc(p["desc"]))
    lines.append(f"💰 {price_label(p)}")
    st = p.get("stock")
    if st is not None:
        if st <= 0:
            lines.append("❌ אזל מהמלאי")
        elif st <= 5:
            lines.append(f"⚠️ נותרו רק {st}")
    return "\n".join(lines)


def send_product_card(uid, pid):
    p = DATA["products"].get(pid)
    if not p:
        return
    m = types.InlineKeyboardMarkup()
    if p.get("stock") is not None and p["stock"] <= 0:
        m.add(btn("❌ אזל", "noop"))
    else:
        m.add(btn("➕ הוסף לעגלה", f"add_{pid}"))
    text = product_text(p)
    if p.get("photo"):
        try:
            bot.send_photo(uid, p["photo"], caption=text, parse_mode="HTML", reply_markup=m)
            return
        except Exception as e:
            print("שליחת תמונת מוצר נכשלה:", e)
    safe_send(uid, text, parse_mode="HTML", reply_markup=m)


def send_nav(uid):
    m = types.InlineKeyboardMarkup()
    m.row(btn("🛒 לעגלה", "cart"), btn("🌱 לכל המוצרים", "browse"))
    safe_send(uid, "מה הלאה? 👇", reply_markup=m)


def show_products(uid):
    if not DATA["products"]:
        safe_send(uid, "אין כרגע מוצרים זמינים.")
        return
    show_category(uid, 0, 0)


def show_category(uid, ci, page):
    """רשימת כל המוצרים (בלי קטגוריות), 5 בכל עמוד."""
    pids = list(DATA["products"].keys())
    chunk = pids[page * PAGE:(page + 1) * PAGE]
    if not chunk:
        safe_send(uid, "אין עוד מוצרים.")
        return
    for pid in chunk:
        send_product_card(uid, pid)
    m = types.InlineKeyboardMarkup()
    row = []
    if (page + 1) * PAGE < len(pids):
        row.append(btn("➡️ עוד מוצרים", f"cat_0_{page + 1}"))
    row.append(btn("🛒 לעגלה", "cart"))
    m.row(*row)
    shown = min((page + 1) * PAGE, len(pids))
    safe_send(uid, f"🌱 המוצרים שלנו • {shown}/{len(pids)}", reply_markup=m)


def show_deals(uid):
    deals = [pid for pid, p in DATA["products"].items() if p.get("on_deal") and p.get("deal_price")]
    if not deals:
        safe_send(uid, "אין כרגע מבצעים פעילים, חזרו לבדוק בקרוב! 🌸")
        return
    safe_send(uid, "🔥 <b>המבצעים שלנו כרגע</b>", parse_mode="HTML")
    for pid in deals[:10]:
        send_product_card(uid, pid)
    send_nav(uid)


def show_featured(uid):
    feats = [pid for pid, p in DATA["products"].items() if p.get("featured")]
    if not feats:
        safe_send(uid, "הנבחרים שלנו יעלו כאן בקרוב 🌿")
        return
    safe_send(uid, "⭐ <b>הנבחרים שלנו</b>", parse_mode="HTML")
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


def show_cart(uid, edit=None):
    items = cart_items(uid)
    m = types.InlineKeyboardMarkup()
    if not items:
        text = "🛒 העגלה שלכם ריקה כרגע."
        m.add(btn("🌱 למוצרים", "browse"))
    else:
        total = sum(item_price(p) * q for _, p, q in items)
        lines = [f"• {esc(p['name'])} ×{q} — {item_price(p) * q}₪" for _, p, q in items]
        text = "🛒 <b>העגלה שלכם</b>\n\n" + "\n".join(lines) + f"\n\n💰 <b>סה״כ: {total}₪</b>"
        for pid, p, q in items:
            m.row(btn("➖", f"cq_m_{pid}"), btn(f"{p['name']} ×{q}", "noop"), btn("➕", f"cq_p_{pid}"))
        m.row(btn("✅ סיום הזמנה", "checkout"))
        m.row(btn("🌱 להמשיך לקנות", "browse"), btn("🗑️ ריקון", "clearcart"))
    _edit_or_send(uid, edit, text, m)


def show_checkout(uid, edit=None):
    u = get_user(uid)
    items = cart_items(uid)
    if not items or not u:
        show_cart(uid, edit)
        return
    total = sum(item_price(p) * q for _, p, q in items)
    lines = [f"• {esc(p['name'])} ×{q} — {item_price(p) * q}₪" for _, p, q in items]
    note = drafts.setdefault(uid, {"note": ""}).get("note", "")
    pr = pricing(u, total)
    text = (
        "📋 <b>סיכום ההזמנה</b>\n\n" + "\n".join(lines) +
        pricing_lines(pr) + f"\n\n💰 <b>סה״כ לתשלום: {pr['final']}₪</b> (מזומן לשליח)\n"
        f"📍 {esc(u.get('address'))}\n"
        f"📞 {esc(u.get('phone')) or 'נדבר איתכם בטלגרם'}"
    )
    if note:
        text += f"\n📝 {esc(note)}"
    m = types.InlineKeyboardMarkup()
    m.row(btn("✅ אישור הזמנה", "confirm_order"))
    m.row(btn("📝 הערה למשלוח", "ck_note"))
    m.row(btn("📍 שינוי כתובת", "ck_addr"), btn("📞 שינוי טלפון", "ck_phone"))
    m.row(btn("⬅️ חזרה לעגלה", "backcart"))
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
                problems.append(f"{p['name']} (נותרו {max(st, 0)})")
                continue
            price = item_price(p)
            items.append({"pid": pid, "name": p["name"], "price": price, "qty": qty})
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
        save_data()
    carts[uid] = {}
    drafts.pop(uid, None)
    for name, st in alerts:
        safe_send(ADMIN_CHAT_ID, f"⚠️ מלאי נמוך: <b>{esc(name)}</b> — נותרו {st}", parse_mode="HTML")
    return o, []


def progress_line(status):
    if status == STATUS_CANCEL:
        return "❌ <b>ההזמנה בוטלה</b>"
    idx = next((i for i, (s, _) in enumerate(STAGES) if s == status), 0)
    parts = []
    for i, (_, label) in enumerate(STAGES):
        if i < idx:
            parts.append(f"✔️ {label}")
        elif i == idx:
            parts.append(f"🔸 <b>{label}</b>")
        else:
            parts.append(f"▫️ {label}")
    return " ➜ ".join(parts)


def customer_order_text(o):
    lines = [f"• {esc(i['name'])} ×{i['qty']} — {i['price'] * i['qty']}₪" for i in o["items"]]
    text = (f"🧾 <b>הזמנה #{o['id']}</b> • {now_str(o['created'])}\n"
            f"{progress_line(o['status'])}\n\n" + "\n".join(lines) +
            (f"\n🏷️ הנחה: −{o['discount']}₪" if o.get("discount") else "") +
            f"\n💰 סה״כ לתשלום: {o['total']}₪ (מזומן לשליח)")
    if o.get("note"):
        text += f"\n📝 {esc(o['note'])}"
    if o.get("first") and gift_text():
        text += f"\n🎁 מתנה בהזמנה הראשונה: {esc(gift_text())}"
    if o.get("rating"):
        text += f"\n{'⭐' * o['rating']}"
    return text


def show_my_orders(uid):
    mine = [o for o in DATA["orders"] if o["user_id"] == uid]
    if not mine:
        safe_send(uid, "עדיין אין לכם הזמנות 🙂 כשתזמינו — תוכלו לעקוב אחריהן כאן.")
        return
    for o in mine[-5:]:
        m = types.InlineKeyboardMarkup()
        m.add(btn("🔁 הזמן שוב", f"reorder_{o['id']}"))
        safe_send(uid, customer_order_text(o), parse_mode="HTML", reply_markup=m)


def request_rating(o):
    if o.get("rating_asked"):
        return
    o["rating_asked"] = True
    save_data()
    m = types.InlineKeyboardMarkup()
    m.row(*[btn("⭐" * n, f"rate_{o['id']}_{n}") for n in range(1, 6)])
    safe_send(o["user_id"], "📦 ההזמנה נמסרה! תודה שבחרתם בנו 💙\nאיך היה השירות? נשמח לדירוג קצר:", reply_markup=m)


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
        safe_send(ru["id"], f"🎉 החבר שהבאתם השלים הזמנה אצלנו! קיבלתם {amt}₪ הנחה להזמנה הבאה 💙")
        safe_send(ADMIN_CHAT_ID, f"🤝 {esc(user_name(cu))} השלים הזמנה ראשונה דרך {esc(user_name(ru))} — ניתן קרדיט {amt}₪.",
                  parse_mode="HTML")
    uid = o["user_id"]
    if status == STATUS_OK:
        safe_send(uid, f"✅ הזמנה #{o['id']} אושרה ואנחנו מכינים אותה!")
    elif status == STATUS_COURIER:
        safe_send(uid, (DATA["settings"].get("eta_msg") or DEFAULT_ETA_MSG).replace("{id}", str(o["id"])))
    elif status == STATUS_DONE:
        request_rating(o)
    elif status == STATUS_CANCEL:
        safe_send(uid, f"הזמנה #{o['id']} בוטלה. לשאלות אפשר לדבר עם נציג 💬")


def pid_by_name(name):
    return next((k for k, v in DATA["products"].items() if v["name"] == name), None)


def gift_text():
    g = (DATA["settings"].get("first_gift") or "").strip()
    return "" if g in ("", "-") else g


def pricing(u, gross):
    amt = int(DATA["settings"].get("referral_amount", 50) or 0)
    has_prev = any(o["user_id"] == u["id"] and o["status"] != STATUS_CANCEL for o in DATA["orders"])
    welcome = amt if (u.get("ref") and not has_prev) else 0
    credit = max(0, int(u.get("credit", 0) or 0))
    disc = min(gross, welcome + credit)
    welcome_used = min(welcome, disc)
    return {"gross": gross, "welcome": welcome_used, "credit": disc - welcome_used,
            "discount": disc, "final": gross - disc, "first": not has_prev}


def pricing_lines(pr):
    s = ""
    if pr["discount"]:
        s += f"\n🏷️ לפני הנחה: {pr['gross']}₪"
        if pr["welcome"]:
            s += f"\n🤝 הנחת חבר מביא חבר: −{pr['welcome']}₪"
        if pr["credit"]:
            s += f"\n💳 קרדיט מהפניית חבר: −{pr['credit']}₪"
    if pr["first"] and gift_text():
        s += f"\n🎁 מתנה בהזמנה הראשונה: {esc(gift_text())}"
    return s


def gift_line(u):
    s = ""
    if gift_text():
        s += f"\n\n🎁 מתנה בהזמנה הראשונה: {esc(gift_text())}"
    if u.get("ref"):
        s += f"\n🤝 ובגלל שהגעתם דרך חבר — {DATA['settings'].get('referral_amount', 50)}₪ הנחה על ההזמנה הראשונה!"
    return s


def send_invite(uid):
    u = get_user(uid) or {}
    amt = DATA["settings"].get("referral_amount", 50)
    link = f"https://t.me/{bot_username()}?start=ref_{uid}"
    text = (
        "🎁 <b>חבר מביא חבר</b>\n\n"
        f"שלחו לחבר את הקישור האישי שלכם. הוא מקבל <b>{amt}₪ הנחה</b> בהזמנה הראשונה, "
        f"ואתם מקבלים <b>{amt}₪ הנחה</b> להזמנה הבאה כשההזמנה שלו נמסרת. 💙\n\n"
        f"{link}"
    )
    if u.get("credit"):
        text += f"\n\n💳 הקרדיט שלכם כרגע: <b>{u['credit']}₪</b>"
    safe_send(uid, text, parse_mode="HTML", disable_web_page_preview=True)


def start_rep(uid):
    rep_mode.add(uid)
    safe_send(uid, "💬 אפשר לכתוב כאן את ההודעה שלכם — היא תגיע ישירות לנציג, ונחזור אליכם בהקדם 🙋")


def forward_customer_message(m, u):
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


def home_markup(more_from=None):
    """כפתורי קיצור מתחת לכרטיסי המוצרים (+ 'עוד מוצרים' אם יש)."""
    m = types.InlineKeyboardMarkup()
    if more_from is not None:
        m.add(btn("➡️ עוד מוצרים", f"cat_0_{more_from}"))
    by_id = {x["id"]: x for x in DATA["menu"]}

    def b(mid):
        it = by_id.get(mid)
        return btn(it["title"], f"menu_{mid}") if it else None

    for row in (("cart", "orders"), ("deals", "featured"), ("rep", "invite")):
        btns = [x for x in (b(i) for i in row) if x]
        if btns:
            m.row(*btns)
    return m


def send_home(uid, text, keyboard=True):
    """ברכה, מתחתיה כרטיס לכל מוצר (תמונה + שם + מחיר + הוסף לעגלה), ואז קיצורים."""
    head = text or ""
    if not is_open():
        head += ("\n\n" if head else "") + "🔒 העסק סגור כרגע להזמנות — אפשר להסתכל ולחזור בקרוב."
    if head:
        safe_send(uid, head, parse_mode="HTML")
    pids = list(DATA["products"].keys())
    for pid in pids[:PAGE]:
        send_product_card(uid, pid)
    more = PAGE if len(pids) > PAGE else None
    if not pids:
        label = "המוצרים יעלו כאן בקרוב 🌱"
    else:
        label = "👆 לחצו ➕ על מוצר כדי להוסיף לעגלה"
    safe_send(uid, label, reply_markup=home_markup(more), parse_mode="HTML")
    if keyboard:
        safe_send(uid, "⌨️ התפריט המהיר זמין גם בכפתורים למטה.", reply_markup=main_menu())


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
    else:
        safe_send(uid, item.get("text") or "—")


def handle_pending_input(m, u, kind):
    uid = u["id"]
    text = (m.text or "").strip()
    pending_input.pop(uid, None)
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

    item = next((x for x in DATA["menu"] if x["title"] == text), None)
    if item:
        run_menu_item(uid, item)
        return

    if text == "/menu":
        send_home(uid, "בחרו מוצר או אפשרות:")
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
        safe_send(uid, "ההודעה הועברה לנציג, נחזור אליכם בהקדם 🙂")


# =====================================================================
#  צד מנהל: הזמנות
# =====================================================================
def admin_order_text(o):
    u = get_user(o["user_id"]) or {"id": o["user_id"]}
    lines = [f"• {esc(i['name'])} ×{i['qty']} — {i['price'] * i['qty']}₪" for i in o["items"]]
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
    if o.get("first") and gift_text():
        extra += f"\n🎁 הזמנה ראשונה — לצרף מתנה: {esc(gift_text())}"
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
    if o.get("first") and gift_text():
        text += f"\n🎁 לצרף מתנה: {esc(gift_text())}"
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


def dashboard_markup():
    m = types.InlineKeyboardMarkup()
    m.row(btn("היום", "dash_0"), btn("7 ימים", "dash_7"), btn("30 ימים", "dash_30"))
    m.row(btn("🔒 סגור את העסק" if is_open() else "🔓 פתח את העסק", "open_toggle"))
    m.row(btn("✏️ הודעת סגירה", "closedmsg"), btn("✏️ הודעת 'בדרך'", "etamsg"))
    m.row(btn("🎁 מתנת הזמנה ראשונה", "firstgift"), btn("🤝 סכום הפניה", "refamount"))
    m.row(btn("💾 גיבוי עכשיו", "backup_now"))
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
def admin_products_markup():
    m = types.InlineKeyboardMarkup()
    for pid, p in DATA["products"].items():
        stock = "∞" if p.get("stock") is None else p["stock"]
        star = "⭐ " if p.get("featured") else ""
        m.add(btn(f"{star}{p['name']} — {price_label(p)} • מלאי {stock}", "noop"))
        m.row(btn("✏️ שם", f"editname_{pid}"), btn("💰 מחיר", f"editprice_{pid}"), btn("📦 מלאי", f"pstock_{pid}"))
        m.row(btn("🖼️ תמונה", f"pphoto_{pid}"), btn("📝 תיאור", f"pdesc_{pid}"),
              btn("☆ נבחר" if not p.get("featured") else "⭐ הסר", f"pfeat_{pid}"))
        m.row(btn("❌ כבה מבצע" if p.get("on_deal") else "🔥 מבצע", f"dealoff_{pid}" if p.get("on_deal") else f"dealon_{pid}"),
              btn("🗑️ מחק", f"pdel_{pid}"))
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


def bot_username():
    global BOT_USERNAME
    if not BOT_USERNAME:
        try:
            BOT_USERNAME = bot.get_me().username
        except Exception:
            BOT_USERNAME = "ZmachAmiti_bot"
    return BOT_USERNAME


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

    if st.startswith("editname:"):
        pid = st.split(":", 1)[1]
        if pid in DATA["products"]:
            DATA["products"][pid]["name"] = text
            save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ השם עודכן", reply_markup=admin_products_markup())
    elif st.startswith("editprice:") or st.startswith("dealprice:"):
        kind, pid = st.split(":", 1)
        try:
            val = int(text)
        except ValueError:
            safe_send(cid, "צריך לשלוח מספר בלבד, נסה שוב (או /cancel):")
            return
        if pid in DATA["products"]:
            if kind == "editprice":
                DATA["products"][pid]["price"] = val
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
            save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ התיאור עודכן", reply_markup=admin_products_markup())
    elif st == "firstgift":
        DATA["settings"]["first_gift"] = text
        save_data()
        admin_state["state"] = None
        safe_send(cid, "✅ המתנה עודכנה" if text != "-" else "✅ המתנה בוטלה")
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
        safe_send(cid, "מחיר המוצר (מספר):")
    elif st == "np_price":
        try:
            tmp["price"] = int(text)
        except ValueError:
            safe_send(cid, "צריך מספר, נסה שוב:")
            return
        with LOCK:
            pid = f"p{DATA['next_product_num']}"
            DATA["next_product_num"] += 1
            DATA["products"][pid] = {
                "name": tmp["name"], "price": tmp["price"], "category": "כללי",
                "on_deal": False, "deal_price": None, "stock": None, "photo": None, "desc": "", "featured": False,
            }
            save_data()
        admin_state["state"] = None
        safe_send(cid, f"✅ המוצר {tmp['name']} נוסף. אפשר להוסיף לו עכשיו תמונה, תיאור ומלאי:",
                  reply_markup=admin_products_markup())
    elif st == "cr_name":
        with LOCK:
            cid_ = f"c{DATA['next_courier_num']}"
            DATA["next_courier_num"] += 1
            code = os.urandom(4).hex()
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
        bot.copy_message(uid, m.chat.id, m.message_id)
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

    is_cmd = text.startswith("/") or text in ADMIN_BUTTONS

    if admin_state["state"] and not is_cmd and m.content_type == "text":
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


CUSTOMER_EXACT = {"cart", "clearcart", "checkout", "confirm_order", "browse", "ck_note", "ck_addr", "ck_phone", "backcart"}
CUSTOMER_PREFIX = ("add_", "cq_", "cat_", "rate_", "reorder_", "menu_")


def handle_customer_callback(call, data):
    chat_id = call.message.chat.id
    mid = call.message.message_id
    u = get_user(chat_id)
    if not u or u["status"] != "active" or u.get("blocked"):
        answer(call, "לא זמין כרגע")
        return

    if data.startswith("menu_"):
        item = next((x for x in DATA["menu"] if x["id"] == data[5:]), None)
        answer(call)
        if item:
            run_menu_item(chat_id, item)
        return

    if data.startswith("add_"):
        if not is_open():
            answer(call, "העסק סגור כרגע 🔒", True)
            return
        pid = data[4:]
        p = DATA["products"].get(pid)
        if not p:
            answer(call, "המוצר לא זמין")
            return
        cart = carts.setdefault(chat_id, {})
        st = p.get("stock")
        if st is not None and cart.get(pid, 0) + 1 > st:
            answer(call, "אין עוד במלאי 😕", True)
            return
        cart[pid] = cart.get(pid, 0) + 1
        answer(call, f"{p['name']} נוסף ✅ (בעגלה: {sum(cart.values())})")
        return

    if data.startswith("cq_"):
        _, op, pid = data.split("_", 2)
        cart = carts.setdefault(chat_id, {})
        p = DATA["products"].get(pid)
        if op == "p" and p:
            st = p.get("stock")
            if st is not None and cart.get(pid, 0) + 1 > st:
                answer(call, "אין עוד במלאי 😕", True)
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
        answer(call, "העגלה נוקתה")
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
            safe_send(chat_id, DATA["settings"].get("closed_msg") or DEFAULT_CLOSED_MSG)
            return
        show_checkout(chat_id, edit=(chat_id, mid))
        return
    if data in ("ck_note", "ck_addr", "ck_phone"):
        kind = {"ck_note": "note", "ck_addr": "addr", "ck_phone": "phone"}[data]
        pending_input[chat_id] = kind
        prompts = {"note": "📝 כתבו הערה למשלוח (למשל: קומה, קוד לשער, שעה מועדפת):",
                   "addr": "📍 כתבו את הכתובת החדשה:", "phone": "📞 כתבו את מספר הטלפון:"}
        answer(call)
        safe_send(chat_id, prompts[kind])
        return
    if data == "confirm_order":
        if not is_open():
            answer(call, "העסק סגור כרגע 🔒", True)
            safe_send(chat_id, DATA["settings"].get("closed_msg") or DEFAULT_CLOSED_MSG)
            return
        o, problems = place_order(u, drafts.get(chat_id, {}).get("note", ""))
        if problems:
            answer(call, "חלק מהפריטים אזלו", True)
            safe_send(chat_id, "😕 חלק מהפריטים אזלו או שהכמות במלאי קטנה:\n" + "\n".join(f"• {esc(x)}" for x in problems) +
                      "\nעדכנו את העגלה ונסו שוב.", parse_mode="HTML")
            show_cart(chat_id)
            return
        if not o:
            answer(call, "העגלה ריקה")
            return
        answer(call, "ההזמנה נשלחה ✅")
        try:
            bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
        except Exception:
            pass
        safe_send(chat_id, "תודה! ההזמנה התקבלה ✅\n\n" + customer_order_text(o) +
                  "\n\nנעדכן אתכם כאן בכל שלב 💙", parse_mode="HTML", reply_markup=main_menu())
        sent = send_with_fallback(ADMIN_CHAT_ID, "🆕 <b>הזמנה חדשה!</b>\n\n" + admin_order_text(o) +
                                  "\n\n👇 השיבו (Reply) להודעה כדי לכתוב ללקוח",
                                  lambda w: order_markup(o, w), parse_mode="HTML")
        if sent:
            admin_reply_map[sent.message_id] = u["id"]
        return
    if data.startswith("reorder_"):
        o = find_order(data[8:])
        if not o or o["user_id"] != chat_id:
            answer(call, "לא נמצא")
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
        answer(call, "הוספנו לעגלה 🛒")
        if skipped:
            safe_send(chat_id, "לא הצלחנו להוסיף (אזל/לא קיים): " + ", ".join(skipped))
        show_cart(chat_id)
        return
    if data.startswith("rate_"):
        _, oid, n = data.split("_")
        o = find_order(oid)
        if not o or o["user_id"] != chat_id or o.get("rating"):
            answer(call, "תודה!")
            return
        n = max(1, min(5, int(n)))
        o["rating"] = n
        save_data()
        answer(call, "תודה על הדירוג! 💙")
        try:
            bot.edit_message_text(f"תודה על הדירוג! {'⭐' * n}\nנשמח לראותכם שוב 🌿", chat_id, mid)
        except Exception:
            pass

        def mk(w):
            mk_ = types.InlineKeyboardMarkup()
            mk_.row(*chat_row(u, w))
            return mk_

        send_with_fallback(ADMIN_CHAT_ID, f"{'⭐' * n} דירוג {n}/5 להזמנה #{o['id']} מאת {esc(user_name(u))}"
                           + ("\n⚠️ דירוג נמוך — כדאי ליצור קשר" if n <= 3 else ""), mk, parse_mode="HTML")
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
        if data == "firstgift":
            admin_state["state"] = "firstgift"
            answer(call)
            safe_send(chat_id, "שלח מה תהיה המתנה בהזמנה הראשונה (למשל: צמח מיני במתנה 🌱). '-' לביטול.\nכרגע: " +
                      (gift_text() or "אין"))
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
        if data.startswith("ver_view_"):
            u = get_user(data[9:])
            answer(call)
            if u and u.get("id_photo"):
                try:
                    bot.send_photo(chat_id, u["id_photo"], caption=f"🪪 {user_name(u)}\n🆔 {u['id']}")
                    if u.get("selfie"):
                        bot.send_photo(chat_id, u["selfie"], caption=f"🤳 {user_name(u)}\n🆔 {u['id']}")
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
        if data.startswith(("editname_", "editprice_", "dealon_", "pstock_", "pdesc_", "pphoto_")):
            kind, pid = data.split("_", 1)
            if pid not in DATA["products"]:
                answer(call, "המוצר לא נמצא")
                return
            state_name = {"editname": "editname", "editprice": "editprice", "dealon": "dealprice",
                          "pstock": "pstock", "pdesc": "pdesc", "pphoto": "pphoto"}[kind]
            admin_state["state"] = f"{state_name}:{pid}"
            answer(call)
            prompts = {
                "editname": "שלח שם חדש", "editprice": "שלח מחיר חדש (מספר)", "dealon": "שלח מחיר מבצע (מספר)",
                "pstock": "שלח כמות במלאי (מספר, 0 = אזל, '-' = ללא הגבלה)",
                "pdesc": "שלח תיאור קצר למוצר ('-' למחיקה)", "pphoto": "שלח עכשיו תמונה של המוצר 📷",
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
#  שרת בריאות (כדי ש-Render ידע שהשירות חי)
# =====================================================================
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"OK")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def run_health_server():
    port = int(os.environ.get("PORT", 10000))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


# =====================================================================
#  הפעלה
# =====================================================================
def _on_term(signum, frame):
    print("התקבל SIGTERM - מבצע גיבוי אחרון")
    try:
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
    try:
        signal.signal(signal.SIGTERM, _on_term)
    except Exception as e:
        print("לא ניתן לרשום SIGTERM:", e)
    status = restore_from_telegram()
    print("מצב נתונים:", status)
    if not DATA["meta"].get("backup_msg_id"):
        _backup_state["dirty"] = True
    threading.Thread(target=backup_worker, daemon=True).start()
    threading.Thread(target=daily_worker, daemon=True).start()
    try:
        bot.send_message(
            ADMIN_CHAT_ID,
            f"✅ הבוט פעיל\n💾 {status}\n👥 {len(DATA['users'])} לקוחות • 🧾 {len(DATA['orders'])} הזמנות",
            disable_notification=True,
        )
    except Exception as e:
        print("הודעת הפעלה למנהל נכשלה:", e)
    print("הבוט פעיל ומאזין...")
    run_bot()
