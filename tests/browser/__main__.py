"""Run named browser suites against a disposable loopback test stack."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tests.support.isolated_browser_redis import require_disposable_redis_url

ROOT = Path(__file__).parent
PERFORMANCE = ("long_history", "performance")
SMOKE = ("smoke",)
RICH = ("rich_composer", "rich_history_short", "rich_album")
REGRESSION = (
    "smoke", "interface", "attachments", "blocked_users", "channels",
    "chat_archive", "chat_favorites", "chat_categories", "chat_polish", "history_scroll_media", "conversation_metadata", "contact_panel_close",
    "direct_visibility", "emoji_acl", "reaction_picker", "group_roles", "independent_blocks",
    "manual_unread", "mentions", "refactor", "search", "threads", "thread_follows",
    "user_directory", "workspace_style", "sidebar_compact", "appearance_accents", "visual_density", "unified_composer", "inline_video", "inline_editing", "message_groups", "video_posters", "video_layout", "video_cover", "build_update", "about", "profile_navigation", "profile_editor", "security_profile", "settings_polish", "sessions_about_polish", "branding", "lazy_panels", "mobile_viewport", "message_permalink", "last_seen", "saved_messages", "pinned_messages", "chat_files", "search_filters", "draft_persistence", "notification_preferences", "temporary_dnd", "scheduled_dnd", "message_markup", "composer_formatting", "visual_composer", "composer_caret", "notification_links", "admin_invites", "password_recovery", "totp", "admin_workspace", "storage_admin", "media_diagnostics", "media_maintenance", "admin_users", "active_sessions", "server_roles", "bot_management", "incoming_webhooks", "outgoing_webhooks", "message_rate_limit",
)
SUITES = {
    "smoke": SMOKE,
    "regression": REGRESSION,
    "performance": PERFORMANCE,
    "all": REGRESSION + PERFORMANCE,
    "rich": RICH,
}


def reset_isolated_login_counters():
    from redis import Redis

    redis_url = require_disposable_redis_url()
    digest = hashlib.sha256(os.environ.get("ADMIN_USERNAME", "admin").encode()).hexdigest()[:32]
    with Redis.from_url(redis_url, socket_timeout=3) as client:
        client.delete(
            "login:attempts:ip:127.0.0.1", f"login:attempts:account:{digest}",
            f"login:attempts:pair:127.0.0.1:{digest}",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=SUITES, default="regression")
    parser.add_argument("--case", choices=SUITES["all"]+RICH, action="append", help="Run selected cases instead of a suite")
    parser.add_argument("--list", action="store_true", help="Show selected cases without running them")
    parser.add_argument("--reset-isolated-login-counters", action="store_true",
                        help="Reset only known test counters on a disposable non-default loopback Redis")
    args = parser.parse_args()
    discovered = {p.stem for p in ROOT.glob("*.py") if p.stem not in ("__init__", "__main__", "support")}
    if set(SUITES["all"]+RICH) != discovered or len(SUITES["all"]+RICH) != len(discovered):
        parser.error("Update the suite list to include every browser scenario exactly once")
    cases = args.case or SUITES[args.suite]
    if args.list:
        print("\n".join(cases))
        return
    if not all(os.environ.get(key) for key in ("BASE_URL", "WEB_URL", "ADMIN_PASSWORD")):
        parser.error("Set BASE_URL, WEB_URL and ADMIN_PASSWORD for your disposable local stack")
    for case in cases:
        if args.reset_isolated_login_counters:
            reset_isolated_login_counters()
        print(f"=== Browser: {case} ===", flush=True)
        subprocess.run([sys.executable, "-m", "tests.browser." + case], check=True)
    print(f"PASS: {len(cases)} browser scenarios")


if __name__ == "__main__":
    main()
