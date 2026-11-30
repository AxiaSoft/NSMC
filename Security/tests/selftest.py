#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
خودآزمایی ربات NSMC (Self-Test) — سازگار با پایتون ۳.۹ تا ۳.۱۴
=================================================================
این اسکریپت بدون اتصال به تلگرام و بدون ارسال هیچ پیامی، سلامت محیط اجرا و
سازگاری `bot.py` را با کتابخانه نصب‌شده بررسی می‌کند.

نحوه اجرا (از پوشه Security یا هر جای دیگر):
    python tests/selftest.py                 # بررسی‌های سازگاری
    python tests/selftest.py --startup       # + تست سرتاسری روشن/خاموش شدن (آفلاین)
    python tests/selftest.py --sim314        # + شبیه‌سازی رفتار asyncio پایتون ۳.۱۴
    python tests/selftest.py --all           # همه موارد بالا

خروجی: لیست بررسی‌ها با ok/FAIL و در پایان RESULT: PASS یا FAIL (کد خروج ۰ یا ۱).

⚠️ این اسکریپت پیش از اجرا از config.json / bot_state.json / فایل‌های session
   نسخه پشتیبان می‌گیرد و در پایان دقیقاً همان‌ها را بازمی‌گرداند.
"""
import asyncio
import copy
import importlib.util
import time
import inspect
import os
import re
import shutil
import sys
import threading
import traceback
from pathlib import Path
from types import SimpleNamespace

SEC = Path(__file__).resolve().parents[1]
BOT_FILE = SEC / "bot.py"
BACKUP_DIR = Path(__file__).resolve().parent / ".selftest_backup"
PROTECTED = ["config.json", "bot_state.json", "config.save"]

CHECKS = 0
FAILS = []


# --------------------------------------------------------------------------- #
# خروجی و ابزارها
# --------------------------------------------------------------------------- #
def check(name, cond, extra=""):
    global CHECKS
    CHECKS += 1
    if cond:
        print(f"  ok    {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name} {extra}")


def info(msg):
    print(f"  ..    {msg}")


def section(title):
    print("\n" + "-" * 74)
    print(title)
    print("-" * 74)


def backup():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    for n in os.listdir(SEC):
        if n in PROTECTED or n.endswith(".session") or n.endswith(".session-journal"):
            shutil.copy2(SEC / n, BACKUP_DIR / n)


def restore():
    if not BACKUP_DIR.exists():
        return
    for f in BACKUP_DIR.iterdir():
        shutil.copy2(f, SEC / f.name)
    shutil.rmtree(BACKUP_DIR, ignore_errors=True)


def load_bot():
    spec = importlib.util.spec_from_file_location("nsmc_bot", BOT_FILE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["nsmc_bot"] = mod
    spec.loader.exec_module(mod)
    return mod


def install_strict_get_event_loop():
    """شبیه‌سازی پایتون ۳.۱۴: get_event_loop() به‌جای ساخت لوپ، خطا می‌دهد."""
    import asyncio.events as _events

    policy_getter = getattr(_events, "_get_event_loop_policy",
                            getattr(_events, "get_event_loop_policy"))

    def strict():
        running = _events._get_running_loop()
        if running is not None:
            return running
        policy = policy_getter()
        local = getattr(policy, "_local", None)
        if local is None or getattr(local, "_loop", None) is None:
            raise RuntimeError("There is no current event loop in thread %r."
                               % threading.current_thread().name)
        return policy.get_event_loop()

    asyncio.get_event_loop = strict
    _events.get_event_loop = strict


# --------------------------------------------------------------------------- #
# شبه‌کلاینت برای تست‌های آفلاین
# --------------------------------------------------------------------------- #
class RecClient:
    def __init__(self):
        self.calls = []

    async def edit_message_text(self, **kw):
        self.calls.append(("edit_message_text", kw))
        return "edited"

    async def send_message(self, **kw):
        self.calls.append(("send_message", kw))
        return "sent"


class StubMessage:
    """جایگزین سبک Message؛ هر ویژگی ناشناخته None برمی‌گرداند."""

    def __init__(self, client):
        self._client = client
        self.client = client
        self.id = 11
        self.chat = type("C", (), {"id": -100123, "type": None, "title": "stub"})()
        self.business_connection_id = None
        self.text = None
        self.caption = None
        self.date = None
        self.forward_origin = None

    def __getattr__(self, item):
        return None


# --------------------------------------------------------------------------- #
# ۱) لایه سازگاری preview
# --------------------------------------------------------------------------- #
def test_preview_patch(bot):
    section("۱) لایه سازگاری disable_web_page_preview")
    from pyrogram.types import Message
    info(f"پچ‌شده‌ها: {bot.PREVIEW_COMPAT_PATCHED or 'نیاز نبود'}")

    async def run():
        results = {}
        for meth in ("edit_text", "reply_text"):
            c = RecClient()
            m = StubMessage(c)
            fn = getattr(Message, meth)
            try:
                res = fn(m, "salam", disable_web_page_preview=True)
                if inspect.isawaitable(res):
                    await res
                results[meth] = ("ok", c.calls)
            except TypeError as e:
                results[meth] = ("TypeError", str(e))
            except Exception as e:
                results[meth] = ("other", f"{type(e).__name__}: {e}")
        c = RecClient()
        try:
            res = RecClient.send_message(c, chat_id=1, text="x", disable_web_page_preview=True)
            if inspect.isawaitable(res):
                await res
            results["send_message"] = ("ok", c.calls)
        except TypeError as e:
            results["send_message"] = ("TypeError", str(e))
        return results

    for meth, (status, detail) in asyncio.run(run()).items():
        check(f"{meth}(disable_web_page_preview=True) پذیرفته شد", status == "ok", f"-> {status}: {detail}")
        if status == "ok" and detail:
            kw = detail[-1][1]
            legacy = "disable_web_page_preview" in kw
            modern = kw.get("link_preview_options") is not None
            check(f"{meth} پرچم جلوگیری از پیش‌نمایش را منتقل می‌کند",
                  bool(legacy or modern), f"-> keys={sorted(kw)}")
            if modern:
                check(f"{meth} LinkPreviewOptions(is_disabled=True)",
                      bool(getattr(kw["link_preview_options"], "is_disabled", False)))


# --------------------------------------------------------------------------- #
# ۲) مجوزها و فیلدهای فوروارد
# --------------------------------------------------------------------------- #
def test_permissions(bot):
    section("۲) ساخت مجوزهای چت (ChatPermissions)")
    p = bot.restricted_chat_permissions()
    check("restricted_chat_permissions().can_send_messages == False", p.can_send_messages is False)
    u = bot.unrestricted_chat_permissions()
    check("unrestricted_chat_permissions().can_send_messages == True", u.can_send_messages is True)
    modern = [k for k in ("can_send_photos", "can_send_videos", "can_send_audios") if hasattr(u, k)]
    info(f"نوع امضا: {'جدید (تفکیک رسانه)' if modern else 'قدیمی (can_send_media_messages)'}")


def test_forward_helpers(bot):
    section("۳) دسترسی به اطلاعات پیام فورواردشده")
    m_new = StubMessage(RecClient())
    m_new.__dict__["forward_origin"] = type("O", (), {
        "sender_user": type("U", (), {"id": 777, "first_name": "A", "username": "aa"})(),
        "sender_user_name": "Hidden",
        "chat": type("Ch", (), {"id": -100555, "type": None})(),
        "sender_chat": None,
        "date": 1700000000,
    })()

    m_old = StubMessage(RecClient())
    m_old.__dict__["forward_origin"] = None
    m_old.forward_from = type("U", (), {"id": 888, "first_name": "B", "username": "bb"})()
    m_old.forward_from_id = 888
    m_old.forward_from_chat = type("Ch", (), {"id": -100666, "type": None})()
    m_old.forward_sender_name = "LegacyHidden"
    m_old.forward_date = 1600000000

    m_hidden = StubMessage(RecClient())
    m_hidden.__dict__["forward_origin"] = type("O", (), {
        "sender_user": None, "sender_user_name": "X", "chat": None, "sender_chat": None,
        "sender_user_id": 999, "date": 1,
    })()
    m_hidden.forward_from = None
    m_hidden.forward_from_id = 999
    m_hidden.forward_from_chat = None
    m_hidden.forward_sender_name = "X"
    m_hidden.forward_date = 1

    check("get_forward_user_id(new) == 777", bot.get_forward_user_id(m_new) == 777)
    check("get_forward_user_id(old) == 888", bot.get_forward_user_id(m_old) == 888)
    check("get_forward_user_id(hidden) == 999", bot.get_forward_user_id(m_hidden) == 999)
    check("is_forwarded_message(new)", bot.is_forwarded_message(m_new) is True)
    check("is_forwarded_message(old)", bot.is_forwarded_message(m_old) is True)
    check("get_forward_chat(new).id == -100555", getattr(bot.get_forward_chat(m_new), "id", None) == -100555)
    check("get_forward_chat(old).id == -100666", getattr(bot.get_forward_chat(m_old), "id", None) == -100666)
    check("get_forward_sender_name(new) == 'Hidden'", bot.get_forward_sender_name(m_new) == "Hidden")
    check("get_forward_sender_name(old) == 'LegacyHidden'", bot.get_forward_sender_name(m_old) == "LegacyHidden")
    check("get_forward_date(new) == 1700000000", bot.get_forward_date(m_new) == 1700000000)
    check("get_forward_date(old) == 1600000000", bot.get_forward_date(m_old) == 1600000000)
    check("get_forward_user(new).id == 777", getattr(bot.get_forward_user(m_new), "id", None) == 777)
    check("get_forward_user(old).id == 888", getattr(bot.get_forward_user(m_old), "id", None) == 888)


# --------------------------------------------------------------------------- #
# ۴) گزارش محیط اجرا و نقطه ورود
# --------------------------------------------------------------------------- #
def test_report(bot):
    section("۴) گزارش محیط اجرا")
    rep = bot.runtime_report()
    info(f"کتابخانه: {rep['library']} {rep['library_version']} | پایتون: {rep['python']} | "
         f"رمزنگاری سریع: {rep['crypto']} | نصب تداخلی: {rep['mixed'] or 'ندارد'}")
    info(f"روش اجرا: {rep['entrypoint']} | لایه‌های پچ‌شده: {rep['patched'] or '—'}")
    warns = bot.compatibility_warnings()
    info(f"هشدارهای سازگاری: {len(warns)} مورد")
    for w in warns:
        for line in str(w).splitlines():
            print(f"        {line}")
    check("runtime_report همه کلیدها را دارد",
          all(k in rep for k in ("python", "library", "library_version", "crypto", "patched",
                                 "official", "mixed", "entrypoint")))
    check("نصب تداخلی کتابخانه تلگرام وجود ندارد", rep["mixed"] == [], f"-> {rep['mixed']}")
    check("روش اجرای تشخیص‌داده‌شده معتبر است",
          rep["entrypoint"] in ("app.run(main())", "asyncio.run(main())"), f"-> {rep['entrypoint']}")
    return rep


def test_entrypoint(bot, rep):
    section("۵) نقطه ورود (run_bot) — سازگاری با kurigram")
    style = rep["entrypoint"]
    real_run = bot.app.run
    real_asyncio_run = asyncio.run
    real_sig = inspect.signature(real_run)
    info(f"امضای واقعی app.run در کتابخانه نصب‌شده: {real_sig}")

    async def dummy_main():
        return "done"

    took, took2 = [], []

    def fake_app_run(*args, **kwargs):
        took.append("app.run")
        for a in args:
            if inspect.iscoroutine(a):
                a.close()

    fake_app_run.__signature__ = real_sig  # تا تشخیص run_bot تغییری نکند

    def fake_asyncio_run(coro, **kwargs):
        took.append("asyncio.run")
        if inspect.iscoroutine(coro):
            coro.close()

    def fake_asyncio_run2(coro, **kwargs):
        took2.append("asyncio.run")
        if inspect.iscoroutine(coro):
            coro.close()

    def exploding_run(coroutine=None, **kw):
        raise TypeError("Run.run() takes 1 positional argument but 2 were given")

    exploding_run.__signature__ = inspect.Signature(parameters=[
        inspect.Parameter("coroutine", inspect.Parameter.POSITIONAL_OR_KEYWORD, default=None)])

    try:
        bot.app.run = fake_app_run
        bot.asyncio.run = fake_asyncio_run
        bot.run_bot(dummy_main)
    finally:
        bot.app.run = real_run
        bot.asyncio.run = real_asyncio_run
    check("run_bot دقیقاً از یک مسیر استفاده کرد", len(took) == 1, f"-> {took}")
    if took:
        expected = "app.run" if style == "app.run(main())" else "asyncio.run"
        check(f"run_bot از {expected} استفاده کرد", took[0] == expected, f"-> {took[0]}")

    try:
        bot.app.run = exploding_run
        bot.asyncio.run = fake_asyncio_run2
        bot.run_bot(dummy_main)
    finally:
        bot.app.run = real_run
        bot.asyncio.run = real_asyncio_run
    check("در صورت TypeError به asyncio.run برمی‌گردد", took2 == ["asyncio.run"], f"-> {took2}")


def test_align_loop(bot):
    section("۶) هم‌ترازسازی لوپ dispatcher")
    disp = bot.app.dispatcher
    if not hasattr(disp, "loop"):
        info("در این کتابخانه dispatcher ویژگی 'loop' ندارد → هم‌ترازسازی بدون اثر (بی‌خطر)")
        check("align_running_loop بدون خطا اجرا شد", True)
        return

    async def run():
        original = disp.loop
        stale = asyncio.new_event_loop()
        try:
            disp.loop = stale
            bot.align_running_loop()
            return disp.loop is asyncio.get_running_loop()
        finally:
            stale.close()
            disp.loop = original

    check("align_running_loop لوپ dispatcher را به لوپ جاری وصل می‌کند", asyncio.run(run()))


# --------------------------------------------------------------------------- #
# ۷) منوها و هندلرها
# --------------------------------------------------------------------------- #
def test_menus(bot):
    section("۷) منوها و محدودیت‌های تلگرام")
    rendered, oversized, long_cb = 0, [], []
    for fname in sorted(dir(bot)):
        if not fname.startswith("build_"):
            continue
        fn = getattr(bot, fname)
        if not callable(fn):
            continue
        sig = inspect.signature(fn)
        required = [p for p in sig.parameters.values()
                    if p.default is inspect.Parameter.empty
                    and p.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)]
        if required:
            continue
        try:
            out = fn()
        except Exception as e:
            FAILS.append(f"{fname}() raised {type(e).__name__}: {e}")
            print(f"  FAIL  {fname}() raised {type(e).__name__}: {e}")
            continue
        rendered += 1
        if not isinstance(out, tuple) or len(out) != 2:
            continue
        text, kb = out
        if len(text) > 4096:
            oversized.append((fname, len(text)))
        for row in (getattr(kb, "inline_keyboard", []) or []):
            for btn in row:
                data = getattr(btn, "callback_data", None)
                if data and len(data.encode("utf-8")) > 64:
                    long_cb.append((fname, data))

    info(f"{rendered} منوی بدون آرگومان ساخته شد")
    check("تعداد منوهای ساخته‌شده کافی است", rendered >= 12, f"-> {rendered}")
    for key in ("build_main_menu", "build_system_info_menu", "build_compat_menu", "build_help_menu"):
        check(f"{key} وجود دارد", callable(getattr(bot, key, None)))
    check("هیچ منویی از ۴۰۹۶ کاراکتر تلگرام بلندتر نیست", not oversized, f"-> {oversized}")
    check("هیچ callback_data از ۶۴ بایت بلندتر نیست", not long_cb, f"-> {long_cb[:3]}")

    text, kb = bot.build_compat_menu()
    check("منوی سازگاری دکمه menu:compat دارد", "menu:compat" in str(getattr(kb, "inline_keyboard", "")))
    check("منوی سازگاری نام کتابخانه فعال را نشان می‌دهد", bot.TELEGRAM_LIB.lower() in text.lower())
    check("منوی سازگاری دستور نصب دارد", "pip install" in text)
    check("منوی سازگاری روش اجرا را نشان می‌دهد", "asyncio.run" in text or "app.run" in text)
    info(f"طول منوی سازگاری: {len(text)} کاراکتر")


def test_handlers(bot):
    section("۸) هندلرهای ثبت‌شده")
    disp = bot.app.dispatcher
    loop = getattr(disp, "loop", None)
    if loop is not None:
        try:
            loop.run_until_complete(asyncio.sleep(0.15))
        except Exception as e:
            info(f"امکان تخلیه لوپ dispatcher نبود: {type(e).__name__}: {e}")

    groups = disp.groups
    total = sum(len(v) for v in groups.values())

    def resolve(cb, depth=0):
        name = getattr(cb, "__name__", None) or getattr(cb, "__qualname__", None) or "?"
        wrapped = getattr(cb, "__wrapped__", None)
        if wrapped is not None and depth < 6:
            inner = resolve(wrapped, depth + 1)
            if inner != "?":
                return inner
        for cell in (getattr(cb, "__closure__", None) or []):
            try:
                obj = cell.cell_contents
            except ValueError:
                continue
            if callable(obj) and getattr(obj, "__name__", "").startswith(("handle_", "on_")):
                return obj.__name__
        return name

    names = [resolve(getattr(h, "callback", None)) for v in groups.values() for h in v]
    info(f"{total} هندلر ثبت شده است")
    for n in names:
        print(f"        - {n}")
    check("تعداد هندلرها >= ۱۸", total >= 18, f"-> {total}")

    resolved = [n for n in names if n.startswith(("handle_", "on_"))]
    if len(resolved) >= max(1, total // 2):
        check("handle_compat_command ثبت شده است", any("compat" in n for n in resolved), f"-> {resolved}")
    else:
        src = BOT_FILE.read_text(encoding="utf-8")
        decorated = bool(re.search(r'@app\.on_message\(filters\.command\(\[[^\]]*"compat"', src))
        is_coro = inspect.iscoroutinefunction(getattr(bot, "handle_compat_command", None))
        info(f"این کتابخانه نام کال‌بک‌ها را پنهان می‌کند ({len(resolved)}/{total}) → بررسی از راه سورس")
        check("handle_compat_command ثبت شده است (بررسی سورس)", decorated and is_coro)


# --------------------------------------------------------------------------- #
# ۹.۵) رفتار «قفل اد»: ورود با لینک، حذف واقعی، گزارش صادقانه
# --------------------------------------------------------------------------- #
class LockStubClient:
    """شبه‌کلاینت تلگرام برای آزمون مسیر قفل اد (کاملاً آفلاین)"""

    def __init__(self, bot, status_after_ban=None, ban_error=None,
                 kick_sticks=True, me_id=999000):
        self.bot = bot
        self.calls = []
        self.ban_error = ban_error
        self.kick_sticks = kick_sticks
        self.me_id = me_id
        CMS = bot.ChatMemberStatus
        self.status_after_ban = CMS.LEFT if status_after_ban is None else status_after_ban
        self.member_status = CMS.MEMBER
        self.ban_count = 0
        self.unban_count = 0
        self.restrict_calls = []
        self.sent_group_messages = []

    # --- API های مورد نیاز مسیر قفل ---
    async def get_me(self):
        self.calls.append(("get_me",))
        return SimpleNamespace(id=self.me_id, first_name="ربات", username="nsmc_bot",
                               is_bot=True, mention="@nsmc_bot")

    async def get_chat_member(self, chat_id, user_id):
        self.calls.append(("get_chat_member", chat_id, user_id))
        if int(user_id) == int(self.me_id):
            return SimpleNamespace(
                status=self.bot.ChatMemberStatus.ADMINISTRATOR,
                privileges=SimpleNamespace(can_restrict_members=True, can_change_info=True),
                permissions=None, user=None)
        return SimpleNamespace(
            status=self.member_status,
            permissions=SimpleNamespace(can_invite_users=True, can_send_messages=True),
            privileges=None, user=None)

    async def ban_chat_member(self, chat_id, user_id, **kw):
        self.calls.append(("ban_chat_member", chat_id, user_id, kw))
        self.ban_count += 1
        if self.ban_error is not None:
            raise self.ban_error
        self.member_status = self.status_after_ban
        return True

    async def unban_chat_member(self, chat_id, user_id, **kw):
        self.calls.append(("unban_chat_member", chat_id, user_id))
        self.unban_count += 1
        if self.kick_sticks:
            self.member_status = self.bot.ChatMemberStatus.LEFT
        return True

    async def restrict_chat_member(self, chat_id, user_id, permissions, **kw):
        self.calls.append(("restrict_chat_member", chat_id, user_id))
        self.restrict_calls.append((chat_id, user_id, permissions))
        return SimpleNamespace(status=self.bot.ChatMemberStatus.RESTRICTED)

    async def send_message(self, chat_id, text, **kw):
        self.calls.append(("send_message", chat_id))
        self.sent_group_messages.append((chat_id, text, kw))
        return SimpleNamespace(id=4242, chat=SimpleNamespace(id=chat_id))

    async def delete_messages(self, *a, **kw):
        self.calls.append(("delete_messages",))
        return True

    async def get_chat(self, chat_id):
        self.calls.append(("get_chat", chat_id))
        return SimpleNamespace(
            id=chat_id, title="گروه تست", invite_link="https://t.me/+TEST",
            permissions=SimpleNamespace(can_invite_users=True, can_send_messages=True,
                                        can_send_media_messages=True, can_add_web_page_previews=True,
                                        can_send_polls=True))

    async def set_chat_permissions(self, chat_id, permissions, **kw):
        self.calls.append(("set_chat_permissions", chat_id, permissions))
        return True

    async def get_chat_members(self, *a, **kw):
        # تابع باید «async generator» باشد تا async for روی آن کار کند
        self.calls.append(("get_chat_members",))
        if False:  # pragma: no cover - ژنراتور تهی
            yield None

    def names(self):
        return [c[0] for c in self.calls]


def _stub_user(bot, uid, first_name="کاربر", username=None, is_bot=False):
    return SimpleNamespace(id=uid, first_name=first_name, username=username, is_bot=is_bot,
                           mention=f"[{first_name}](tg://user?id={uid})",
                           status=getattr(bot.ChatMemberStatus, "MEMBER", None))


def test_add_lock(bot):
    section("۹.۵) قفل اد: ورود با لینک، حذف واقعی و گزارش صادقانه")

    saved_config = copy.deepcopy(bot.config)
    saved_state_fns = (bot.save_state,)
    saved_log_fns = (bot._send_to_owner_pv, bot._send_to_log_channel)
    logs = []

    async def fake_owner_pv(text, **kw):
        logs.append(text)
        return 1

    async def fake_channel(text, **kw):
        logs.append(("CHANNEL", text))
        return True

    bot.save_state = lambda *a, **kw: None
    bot._send_to_owner_pv = fake_owner_pv
    bot._send_to_log_channel = fake_channel

    CH = -1001234567890
    MEMBER = 555000111
    INVITER = 777000222

    def reset_state():
        bot.recent_events_cache.clear()
        bot.unverified_joins.clear()
        bot.pending_verifications.clear()
        bot.user_add_history.clear()
        bot.link_join_history.clear()
        bot.lock_restricted_adders.clear()
        bot.lock_removal_counts.clear()
        logs.clear()

    def set_lock(active, **extra):
        bot.config.setdefault("modules", {})["anti_add"] = True
        # ماژول لاگ باید روشن باشد تا گزارش‌ها (برای بررسی) به پیوی اونر بروند
        bot.config["modules"]["logging"] = True
        bot.config.setdefault("notifications", {})["send_logs_to_channel"] = False
        bot.config.setdefault("anti_add", {})["max_adds_per_day"] = 0 if active else 3
        defaults = {
            "lock_blocks_link_joins": True,
            "lock_action": "kick",
            "restrict_adder_on_lock": True,
            "lock_escalate_to_ban": True,
            "verify_removal": True,
            "kick_unban_delay": 0,
            "lock_chat_invite_permission": False,
        }
        defaults.update(extra)
        bot.config["anti_add"].update(defaults)

    def cancel_pending():
        for info in list(bot.pending_verifications.values()):
            task = info.get("task")
            if task is not None:
                task.cancel()
        bot.pending_verifications.clear()

    try:
        # --- ۱) تعریف توابع جدید ---
        for fn in ("is_add_lock_active", "get_lock_action", "remove_member", "kick_member",
                   "enforce_lock_removal", "restrict_adder_invite", "restore_restricted_adders",
                   "set_chat_invite_permission", "apply_chat_invite_lock", "is_member_gone",
                   "build_lock_settings_menu"):
            check(f"تابع/منوی {fn} وجود دارد", callable(getattr(bot, fn, None)))

        # --- ۲) تشخیص فعال بودن قفل ---
        set_lock(True)
        check("is_add_lock_active با سقف ۰ مقدار True می‌دهد", bot.is_add_lock_active() is True)
        set_lock(False)
        check("is_add_lock_active با سقف ۳ مقدار False می‌دهد", bot.is_add_lock_active() is False)
        set_lock(True)
        bot.config["modules"]["anti_add"] = False
        check("با خاموش بودن ماژول ضد اد، قفل فعال گزارش نمی‌شود", bot.is_add_lock_active() is False)
        bot.config["modules"]["anti_add"] = True

        # --- ۳) حذف واقعی: Kick موفق ---
        reset_state()
        set_lock(True)
        c = LockStubClient(bot)
        ok, detail = asyncio.run(bot.remove_member(c, CH, MEMBER, mode="kick"))
        names = c.names()
        check("Kick موفق: ban پیش از unban صدا زده می‌شود",
              names.index("ban_chat_member") < names.index("unban_chat_member"))
        check("Kick موفق: وضعیت کاربر واقعاً بررسی می‌شود",
              "get_chat_member" in names)
        check("Kick موفق: نتیجه True است", ok is True, f"-> {detail}")
        check("Kick موفق: توضیح شامل «تأیید» است", "تأیید" in detail, f"-> {detail}")

        # --- ۴) حذف واقعی: Kick اثر نمی‌کند → بن دائمی ---
        reset_state()
        CMS = bot.ChatMemberStatus
        c = LockStubClient(bot, status_after_ban=CMS.MEMBER, kick_sticks=False)
        ok, detail = asyncio.run(bot.remove_member(c, CH, MEMBER, mode="kick"))
        check("Kick بی‌اثر: دو بار بن ارسال می‌شود (ارتقا به بن دائمی)", c.ban_count == 2,
              f"-> ban_count={c.ban_count}")
        check("Kick بی‌اثر: نتیجه False و توضیح صادقانه است", ok is False and "❌" in detail,
              f"-> ok={ok} detail={detail}")
        check("Kick بی‌اثر: ادعای دروغ «اخراج شد» گزارش نمی‌شود", "اخراج تأیید شد" not in detail)

        # --- ۵) خطای دسترسی: UserAdminInvalid ---
        reset_state()
        err = bot.UserAdminInvalid()
        c = LockStubClient(bot, ban_error=err)
        ok, detail = asyncio.run(bot.remove_member(c, CH, MEMBER, mode="kick"))
        check("خطای UserAdminInvalid: نتیجه False است", ok is False)
        check("خطای UserAdminInvalid: دلیل خوانا گزارش می‌شود",
              ("UserAdminInvalid" in detail) or ("اجازه بن" in detail), f"-> {detail}")
        check("خطای UserAdminInvalid: unban اصلاً صدا زده نمی‌شود", c.unban_count == 0)

        # --- ۶) تأخیر بین بن و آن‌بن ---
        reset_state()
        set_lock(True, kick_unban_delay=0.25)
        c = LockStubClient(bot)
        t0 = time.time()
        ok, detail = asyncio.run(bot.remove_member(c, CH, MEMBER, mode="kick"))
        elapsed = time.time() - t0
        check("فاصله بن تا آن‌بن رعایت می‌شود (>= ۰.۲ ثانیه)", elapsed >= 0.2, f"-> {elapsed:.3f}s")
        check("تنظیم kick_unban_delay خوانده می‌شود", abs(bot.kick_unban_delay_seconds() - 0.25) < 1e-6)
        set_lock(True)

        # --- ۷) ban mode هیچ unban نمی‌کند ---
        reset_state()
        c = LockStubClient(bot)
        ok, detail = asyncio.run(bot.remove_member(c, CH, MEMBER, mode="ban"))
        check("حالت ban: آن‌بن انجام نمی‌شود", c.unban_count == 0)
        check("حالت ban: نتیجه True است", ok is True, f"-> {detail}")

        # --- ۸) ورود با لینک هنگام قفل → حذف می‌شود (باگ اصلی نسخه ۴.۱.x) ---
        reset_state()
        set_lock(True)
        bot.config["modules"]["captcha"] = True
        c = LockStubClient(bot)
        member = _stub_user(bot, MEMBER, "ورودی با لینک")
        asyncio.run(bot.process_member_join_or_add(c, CH, member, None, None))
        cancel_pending()
        check("ورود با لینک هنگام قفل: کاربر بن/حذف می‌شود", c.ban_count >= 1,
              f"-> calls={c.names()}")
        check("ورود با لینک هنگام قفل: کپچا ارسال نمی‌شود",
              not any(chat == CH for chat, _t, _k in c.sent_group_messages))
        joined = "\n".join(str(x) for x in logs)
        check("ورود با لینک هنگام قفل: لاگ «ورود با لینک دعوت» ثبت می‌شود",
              "ورود با لینک دعوت" in joined)
        check("ورود با لینک هنگام قفل: نتیجه واقعی در لاگ می‌آید", "نتیجه واقعی" in joined)

        # --- ۸.۵) گزارش صادقانه در لاگ وقتی حذف ناموفق است ---
        reset_state()
        set_lock(True)
        c = LockStubClient(bot, status_after_ban=bot.ChatMemberStatus.MEMBER, kick_sticks=False)
        asyncio.run(bot.process_member_join_or_add(c, CH, _stub_user(bot, MEMBER, "لینک"), None, None))
        cancel_pending()
        joined = "\n".join(str(x) for x in logs)
        check("لاگ شکست: عنوان «حذف کاربر ناموفق بود» دارد", "حذف کاربر ناموفق بود" in joined)
        check("لاگ شکست: ادعای دروغ «مسدود شد» ندارد", "مسدود شد" not in joined)
        check("لاگ شکست: راهنمای رفع دسترسی ادمین دارد", "Ban Users" in joined)

        # --- ۹) ورود با لینک وقتی قفل خاموش است → فقط کپچا ---
        reset_state()
        set_lock(False)
        c = LockStubClient(bot)
        member = _stub_user(bot, MEMBER, "ورودی عادی")
        asyncio.run(bot.process_member_join_or_add(c, CH, member, None, None))
        cancel_pending()
        check("بدون قفل: ورود با لینک بن نمی‌شود", c.ban_count == 0)
        check("بدون قفل: کپچا در گروه ارسال می‌شود",
              any(chat == CH for chat, _t, _k in c.sent_group_messages))

        # --- ۱۰) مسدودسازی ورود لینکی قابل خاموش کردن است ---
        reset_state()
        set_lock(True, lock_blocks_link_joins=False)
        c = LockStubClient(bot)
        asyncio.run(bot.process_member_join_or_add(c, CH, _stub_user(bot, MEMBER, "لینک"), None, None))
        cancel_pending()
        check("با خاموش بودن lock_blocks_link_joins کاربر لینکی حذف نمی‌شود", c.ban_count == 0)

        # --- ۱۱) اد مخاطب هنگام قفل: حذف عضو + گرفتن دسترسی دعوت ادکننده ---
        reset_state()
        set_lock(True)
        c = LockStubClient(bot)
        inviter = _stub_user(bot, INVITER, "ادکننده")
        member = _stub_user(bot, MEMBER, "عضو اد شده")
        asyncio.run(bot.process_member_join_or_add(c, CH, member, inviter, None))
        cancel_pending()
        check("اد هنگام قفل: عضو اضافه‌شده حذف می‌شود", c.ban_count >= 1)
        check("اد هنگام قفل: دسترسی دعوت ادکننده گرفته می‌شود",
              any(uid == INVITER for _cid, uid, _p in c.restrict_calls),
              f"-> {c.restrict_calls}")
        locked_perms = [p for _cid, uid, p in c.restrict_calls if uid == INVITER]
        check("دسترسی گرفته‌شده: can_invite_users=False است",
              bool(locked_perms) and getattr(locked_perms[0], "can_invite_users", None) is False)
        check("دسترسی گرفته‌شده: بقیه دسترسی‌ها دست‌نخورده می‌ماند",
              bool(locked_perms) and getattr(locked_perms[0], "can_send_messages", None) is not False)
        joined = "\n".join(str(x) for x in logs)
        check("اد هنگام قفل: نتیجه واقعی حذف در لاگ می‌آید", "نتیجه واقعی" in joined)
        check("اد هنگام قفل: رکورد فرد محدودشده ثبت می‌شود", len(bot.lock_restricted_adders) == 1)

        # --- ۱۲) ارتقای خودکار Kick به Ban در ورود دوم ---
        reset_state()
        set_lock(True)
        c1 = LockStubClient(bot)
        _ok1, _d1, mode1 = asyncio.run(bot.enforce_lock_removal(c1, CH, MEMBER))
        c2 = LockStubClient(bot)
        _ok2, _d2, mode2 = asyncio.run(bot.enforce_lock_removal(c2, CH, MEMBER))
        check("حذف اول با Kick انجام می‌شود", mode1 == "kick", f"-> {mode1}")
        check("حذف دوم به بن دائمی ارتقا می‌یابد", mode2 == "ban", f"-> {mode2}")
        check("در حذف دوم آن‌بن انجام نمی‌شود", c2.unban_count == 0)
        set_lock(True, lock_escalate_to_ban=False)
        bot.lock_removal_counts.clear()
        c3 = LockStubClient(bot)
        asyncio.run(bot.enforce_lock_removal(c3, CH, MEMBER))
        _ok, _d, mode3 = asyncio.run(bot.enforce_lock_removal(c3, CH, MEMBER))
        check("با خاموش بودن ارتقا، حذف دوم هم Kick می‌ماند", mode3 == "kick", f"-> {mode3}")

        # --- ۱۳) بازگردانی دسترسی دعوت ---
        reset_state()
        set_lock(True)
        bot.lock_restricted_adders[bot.member_key(CH, INVITER)] = {
            "chat_id": CH, "user_id": INVITER, "name": "ادکننده", "time": time.time()}
        c = LockStubClient(bot)
        ok_n, fail_n, errs = asyncio.run(bot.restore_restricted_adders(c))
        check("بازگردانی دسترسی دعوت موفق است", ok_n == 1 and fail_n == 0, f"-> {errs}")
        check("پس از بازگردانی رکورد پاک می‌شود", len(bot.lock_restricted_adders) == 0)
        opened = [p for _cid, uid, p in c.restrict_calls if uid == INVITER]
        check("بازگردانی: can_invite_users=True می‌شود",
              bool(opened) and getattr(opened[0], "can_invite_users", None) is True)

        # --- ۱۴) قفل سراسری «دعوت» در مجوزهای پیش‌فرض گروه ---
        reset_state()
        c = LockStubClient(bot)
        ok, err = asyncio.run(bot.set_chat_invite_permission(c, CH, False))
        check("set_chat_invite_permission موفق است", ok is True, f"-> {err}")
        perm_calls = [x for x in c.calls if x[0] == "set_chat_permissions"]
        check("مجوزهای پیش‌فرض گروه به‌روزرسانی شد", len(perm_calls) == 1)
        if perm_calls:
            perms = perm_calls[0][2]
            check("can_invite_users در مجوزهای گروه False شد",
                  getattr(perms, "can_invite_users", None) is False)
            check("سایر مجوزهای گروه حفظ شد",
                  getattr(perms, "can_send_messages", None) is True)

        bot.known_groups[str(CH)] = {"id": CH, "title": "گروه تست", "updated_at": time.time()}
        c = LockStubClient(bot)
        done, failures = asyncio.run(bot.apply_chat_invite_lock(c, False))
        check("apply_chat_invite_lock روی گروه‌های شناخته‌شده اعمال می‌شود", done == 1 and not failures,
              f"-> done={done} failures={failures}")
        bot.known_groups.pop(str(CH), None)

        # --- ۱۵) منوی تنظیمات قفل اد ---
        text, kb = bot.build_lock_settings_menu()
        flat = str(getattr(kb, "inline_keyboard", ""))
        check("منوی قفل اد ساخته می‌شود", "قفل اد" in text or "قفل افزودن عضو" in text)
        check("منوی قفل اد وضعیت ورود با لینک را نشان می‌دهد", "لینک" in text)
        check("منوی قفل اد نتیجه/بررسی واقعی را نشان می‌دهد", "بررسی واقعی حذف" in text)
        for cb in ("toggle:lock_link_joins:lock", "set_lockact:kick", "set_lockact:ban",
                   "toggle:chat_invite_lock:lock", "lock:restore_invites", "menu:params"):
            check(f"دکمه {cb} در منوی قفل اد هست", cb in flat)
        oversized = [getattr(b, "callback_data", "") for row in (getattr(kb, "inline_keyboard", []) or [])
                     for b in row
                     if getattr(b, "callback_data", None) and len(b.callback_data.encode("utf-8")) > 64]
        check("callback_data های منوی قفل اد کوتاه‌تر از ۶۴ بایت است", not oversized, f"-> {oversized}")
        check("متن منوی قفل اد زیر ۴۰۹۶ کاراکتر است", len(text) <= 4096, f"-> {len(text)}")

        ptext, pkb = bot.build_params_menu()
        check("منوی پارامترها به تنظیمات قفل اد لینک دارد", "menu:lock" in str(getattr(pkb, "inline_keyboard", "")))
        etext, ekb = bot.build_emergency_menu()
        check("منوی اضطراری به تنظیمات قفل اد لینک دارد", "menu:lock" in str(getattr(ekb, "inline_keyboard", "")))
        check("منوی اضطراری وضعیت ورود با لینک را نشان می‌دهد", "ورود با لینک" in etext)

        # --- ۱۶) بررسی‌های سطح سورس برای باگ‌های گزارش‌شده ---
        src = BOT_FILE.read_text(encoding="utf-8")
        check("شاخه ورود با لینک، قفل اد را بررسی می‌کند",
              "is_add_lock_active()" in src.split("is_self_join", 1)[-1][:6000])
        check("لاگ قفل اد نتیجه واقعی را چاپ می‌کند", src.count("نتیجه واقعی") >= 2)
        check("مسدودسازی بی‌قید «کاربر اخراج شده» حذف شده است",
              "await kick_member(client, chat_id, member.id)\n        # ارسال لاگ" not in src)
        check("روتَر دکمه‌ها lock: را می‌شناسد", "|lock:|" in src or "|lock:" in src)
        check("unban فوری بدون تأخیر در kick_member باقی نمانده",
              "ban_chat_member(chat_id, user_id)\n        await client.unban_chat_member" not in src)
    finally:
        cancel_pending()
        bot.save_state = saved_state_fns[0]
        bot._send_to_owner_pv, bot._send_to_log_channel = saved_log_fns
        bot.config.clear()
        bot.config.update(saved_config)
        reset_state()


def test_source_checks(bot):
    section("۹) بررسی‌های سطح سورس")
    src = BOT_FILE.read_text(encoding="utf-8")
    check("روتر دکمه menu:compat را مدیریت می‌کند", 'data == "menu:compat"' in src)
    tail = src.split("if __name__")[-1]
    tail_code = "\n".join(ln for ln in tail.splitlines() if ln.strip() and not ln.strip().startswith("#"))
    check("نقطه ورود run_bot(main) است", "run_bot(main)" in tail_code)
    check("نقطه ورود دیگر app.run(main()) مستقیم نیست", "app.run(main())" not in tail_code)
    check("main() لوپ را هم‌تراز می‌کند", "align_running_loop()" in src)
    check("هدر sh/python (اجرای ناخواسته با bash) وجود دارد", src.splitlines()[0].startswith("#!"))
    check("دسترسی مستقیم به message.forward_from_chat حذف شده", "src_chat = message.forward_from_chat" not in src)


# --------------------------------------------------------------------------- #
# ۱۰) تست سرتاسری روشن/خاموش شدن (کاملاً آفلاین)
# --------------------------------------------------------------------------- #
def test_startup(bot):
    section("۱۰) تست سرتاسری startup/shutdown (آفلاین، بدون تلگرام)")
    log = {"events": [], "sent": []}
    app = bot.app

    class FakeUser:
        id = 424242
        first_name = "NSMC"
        username = "NSMC_test_bot"
        is_bot = True

        @property
        def mention(self):
            return "@NSMC_test_bot"

    class FakeMessage:
        id = 1

        async def delete(self, *a, **kw):
            return None

    async def fake_start(*a, **kw):
        log["events"].append("start")

    async def fake_get_me(*a, **kw):
        log["events"].append("get_me")
        return FakeUser()

    async def fake_send_message(*a, **kw):
        log["events"].append("send_message")
        log["sent"].append((kw.get("chat_id"), kw.get("text") or ""))
        return FakeMessage()

    async def fake_stop(*a, **kw):
        log["events"].append("stop")

    async def fake_idle():
        log["events"].append("idle")

    real = {"start": app.start, "get_me": app.get_me, "send_message": app.send_message,
            "stop": app.stop, "idle": bot.pyrogram.idle}
    app.start = fake_start
    app.get_me = fake_get_me
    app.send_message = fake_send_message
    app.stop = fake_stop
    bot.pyrogram.idle = lambda *a, **kw: fake_idle()
    try:
        bot.run_bot(bot.main)
    except TypeError as e:
        check("اجرای نقطه ورود بدون TypeError", False, f"-> {e}")
        return
    except Exception as e:
        check("اجرای کامل startup/shutdown", False, f"-> {type(e).__name__}: {e}")
        traceback.print_exc()
        return
    finally:
        app.start, app.get_me = real["start"], real["get_me"]
        app.send_message, app.stop = real["send_message"], real["stop"]
        bot.pyrogram.idle = real["idle"]

    events = log["events"]
    info(f"رویدادها: {events}")
    info(f"پیام‌های ارسال‌شده (شبیه‌سازی): {len(log['sent'])} مورد")
    for chat_id, text in log["sent"]:
        head = text[:64].replace("\n", " | ")
        print(f"        -> chat {chat_id}: {head}")

    for step in ("start", "get_me", "idle", "stop"):
        check(f"مرحله «{step}» اجرا شد", step in events)
    if "idle" in events and "stop" in events:
        check("ترتیب درست است (stop بعد از idle)", events.index("stop") > events.index("idle"))
    check("اعلان آنلاین به پیوی اونر ارسال شد", any("آنلاین" in t for _, t in log["sent"]))
    check("اعلان آفلاین به پیوی اونر ارسال شد", any("آفلاین" in t for _, t in log["sent"]))
    bad = [c for c, _ in log["sent"] if isinstance(c, int) and c < 0]
    check("هیچ اعلانی به گروه/کانال نرفت", not bad, f"-> {bad}")


# --------------------------------------------------------------------------- #
def main():
    args = set(sys.argv[1:])
    do_startup = bool(args & {"--startup", "--all"})
    do_sim = bool(args & {"--sim314", "--all"})

    print("=" * 74)
    print("خودآزمایی ربات NSMC (Security bot self-test)")
    print(f"پایتون: {sys.version.split()[0]} | مفسر: {sys.executable}")
    print(f"پوشه ربات: {SEC}")
    if do_sim:
        install_strict_get_event_loop()
        try:
            asyncio.get_event_loop()
            print("SIM-FAULT: شبیه‌سازی پایتون ۳.۱۴ فعال نشد")
            return 2
        except RuntimeError as e:
            print(f"شبیه‌سازی asyncio پایتون ۳.۱۴ فعال شد -> RuntimeError: {e}")
    print("=" * 74)

    backup()
    try:
        # زیر شبیه‌سازی پایتون ۳.۱۴، «import pyrogram» خام (بدون شیم bot.py) با
        # Pyrogram رسمی دقیقاً همان خطایی را می‌دهد که کاربر دیده است. این انتظار
        # ثبت می‌شود و سپس bot.py با شیم خودش همان import را سالم انجام می‌دهد.
        try:
            import pyrogram
            print(f"ماژول pyrogram: {pyrogram.__version__}")
        except RuntimeError as e:
            if not do_sim:
                raise
            print(f"⚠️  import pyrogram بدون شیم، زیر شبیه‌سازی ۳.۱۴ شکست خورد: {e}")
            print("    (این همان خطای پایتون ۳.۱۴ است؛ شیم داخل bot.py جلوی آن را می‌گیرد)")

        bot = load_bot()
        import pyrogram  # حالا امن است: شیم bot.py لوپ را ساخته و ثبت کرده است
        print(f"bot.py با موفقیت import شد | نسخه ربات: {bot.BOT_VERSION} | "
              f"کتابخانه: {bot.TELEGRAM_LIB} {bot.TELEGRAM_LIB_VERSION}")
        test_preview_patch(bot)
        test_permissions(bot)
        test_forward_helpers(bot)
        rep = test_report(bot)
        test_entrypoint(bot, rep)
        test_align_loop(bot)
        test_menus(bot)
        test_handlers(bot)
        test_add_lock(bot)
        test_source_checks(bot)
        if do_startup:
            # نکته: asyncio.run در پایان کار، لوپ جاری سیاست را None می‌کند. در اجرای
            # واقعی ربات هیچ‌گاه پیش از start این اتفاق نمی‌افتد (شیم bot.py لوپ را
            # نگه می‌دارد)، ولی اینجا چون چند تست قبلی asyncio.run داشته‌ایم، لوپ را
            # دقیقاً مثل شیم bot.py بازمی‌گردانیم تا شرایط اجرای واقعی بازسازی شود.
            try:
                asyncio.get_event_loop()
            except RuntimeError:
                asyncio.set_event_loop(asyncio.new_event_loop())
                info("لوپ پیش‌فرض برای تست startup بازگردانده شد (مثل کاری که شیم bot.py می‌کند)")
            test_startup(bot)
        else:
            info("تست سرتاسری startup اجرا نشد (برای اجرای آن: --startup یا --all)")
    except Exception:
        FAILS.append("self-test crashed")
        traceback.print_exc()
    finally:
        restore()

    print("\n" + "=" * 74)
    print(f"تعداد بررسی‌ها: {CHECKS} | خطاها: {len(FAILS)}")
    for f in FAILS:
        print(f"  FAILED: {f}")
    print("RESULT:", "PASS" if not FAILS else "FAIL")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
