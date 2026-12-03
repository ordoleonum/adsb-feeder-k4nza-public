import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from sys import argv

from flask import Flask, Response, redirect, render_template, request, url_for
from utils import k4nza_csrf
from utils.auth import WebAuth

# Import authentication utilities (using relative import from parent directory)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def print_err(*args, **kwargs):
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + ".{0:03.0f}Z".format(math.modf(time.time())[0] * 1000)
    print(*((timestamp,) + args), file=sys.stderr, **kwargs)


app = Flask(__name__)


# to stay as independent from the larger code base as possible, manually load the required config keys
class ConfigClass:
    def __init__(self) -> None:
        self._enabled = False
        self._app_secret = ""
        self._user_name = ""
        self._password_hash = ""

    def get_config_json(self):
        try:
            config = json.load(open("/opt/adsb/config/config.json"))
            self._enabled = config.get("_ADSBIM_WEB_AUTH_ENABLED", False)
            self._user_name = config.get("_ADSBIM_WEB_AUTH_USERNAME", "")
            self._password_hash = config.get("_ADSBIM_WEB_AUTH_PASSWORD_HASH", "")
            self._app_secret = config.get("_ADSBIM_APP_SECRET", "")
        except Exception as ex:
            # oops, that sucks
            print_err(f"reading config from recovery app failed with {ex}")

    def enabled(self):
        self.get_config_json()
        return self._enabled

    def user_name(self):
        self.get_config_json()
        return self._user_name

    def password_hash(self):
        self.get_config_json()
        return self._password_hash

    def app_secret(self):
        self.get_config_json()
        return self._app_secret


# Initialize authentication
c = ConfigClass()
auth = WebAuth(
    app,
    c.app_secret(),
    c.user_name,
    c.password_hash,
    c.enabled,
)


# links on this page that change something (reboot, roll back, reinstall)
RECOVERY_RISKY_GETS = ("/reboot", "/rollback", "/recover-to/")


# another website must not change anything through the visitor's browser
@app.before_request
def refuse_cross_site():
    if k4nza_csrf.is_cross_site(
        request.method,
        request.path,
        request.host,
        request.headers.get("Origin"),
        request.headers.get("Referer"),
        request.headers.get("Sec-Fetch-Site"),
        request.headers.getlist("X-Forwarded-Host"),
        request.scheme,
        RECOVERY_RISKY_GETS,
    ):
        return Response("Refused: this change was sent from another website.", status=403)
    return None


# Add authentication check before each request
@app.before_request
def check_authentication():
    # List of routes that don't require authentication
    public_routes = ["login", "logout", "static", "stream_log"]
    if request.endpoint and request.endpoint in public_routes:
        return None

    # If authentication is enabled and user is not authenticated, redirect to login
    if not auth.is_authenticated():
        return redirect(url_for("login", next=request.full_path.rstrip("?")))

    return None


logfile = "/run/adsb-feeder-image.log"
theme = "auto"
rollback_in_progress = False
rollback_target_version = None
recovery_process = None

# K4NZA: releases are the k4nza-v* tags of the public repo. feeder-update keeps
# the installed one in k4nza.version and the one before it in k4nza.version.prev,
# and installs the release named in k4nza-update-target (else the newest one).
# Nothing here goes online: this page must work when the main app or the
# network is broken, and it must not slow down or write to the SD card on every
# page load. (Kept apart from utils/k4nza_updates.py on purpose, so a broken
# release can't break recovery as well.)
BASE_DIR = "/opt/adsb"
TAG_RE = re.compile(r"^k4nza-v[0-9][0-9.]*-[0-9]+$")
FIRST_KEPT_RELEASE = 33  # older tags were removed when the public history restarted at -34


def _read(name):
    try:
        with open(os.path.join(BASE_DIR, name)) as f:
            return f.read().strip()
    except OSError:
        return ""


def get_current_version():
    v = _read("k4nza.version")
    if TAG_RE.match(v):
        return v
    return _read("adsb.im.version") or None


def get_previous_version():
    """The release this feeder ran before its last update, if it can go back to it."""
    v = _read("k4nza.version.prev")
    if not TAG_RE.match(v) or v == get_current_version():
        return None
    if int(v.rsplit("-", 1)[1]) < FIRST_KEPT_RELEASE:
        return None
    return v


@app.route("/login", methods=["GET", "POST"])
def login():
    """Handle login for web authentication."""
    if request.method == "GET":
        # Check if already authenticated
        if auth.is_authenticated():
            return redirect(url_for("recovery"))

        # Check if next parameter was provided
        next_page = request.args.get("next", "")
        return render_template("recovery-login.html", error=None, next=next_page, theme=theme)

    # POST method - process login
    username = request.form.get("username", "")
    password = request.form.get("password", "")
    next_page = request.form.get("next", "") or request.args.get("next", "")

    if auth.login(username, password):
        # Successful login
        if k4nza_csrf.safe_next(next_page):
            return redirect(k4nza_csrf.safe_next(next_page))
        return redirect(url_for("recovery"))
    else:
        # Failed login
        return render_template("login.html", error="Invalid username or password", next=next_page, theme=theme)


@app.route("/logout")
def logout():
    """Handle logout for web authentication."""
    auth.logout()
    return redirect(url_for("login"))


@app.route("/stream-log")
def stream_log():
    def tail():
        with open(logfile, "r") as file:
            ansi_escape = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
            tmp = file.read()[-16 * 1024 :]
            # discard anything but the last 16 kB
            while True:
                tmp += file.read(16 * 1024)
                if tmp and tmp.find("\n") != -1:
                    block, tmp = tmp.rsplit("\n", 1)
                    block = ansi_escape.sub("", block)
                    lines = block.split("\n")
                    data = "".join(["data: " + line + "\n" for line in lines])
                    yield data + "\n\n"
                else:
                    time.sleep(0.2)

    return Response(tail(), mimetype="text/event-stream")


def start_recovery(target_version):
    """target_version: a k4nza-v* release, or None for the newest one."""
    global rollback_in_progress, rollback_target_version, recovery_process

    if os.path.exists("/opt/adsb/adsb.im.secure_image"):
        return (False, "Secure Image is set, rollback is disabled.")

    if rollback_in_progress:
        return (False, "Recovery already in progress")

    if target_version is not None and not TAG_RE.match(target_version):
        return (False, f"{target_version} is not a K4NZA release")

    print_err(f"Starting recovery to version {target_version or 'the newest release'}")
    try:
        # feeder-update reads the release to install from this file (it ignores
        # its arguments on K4NZA); no file means the newest release
        target_file = os.path.join(BASE_DIR, "k4nza-update-target")
        if target_version:
            with open(target_file, "w") as f:
                f.write(target_version + "\n")
        elif os.path.exists(target_file):
            os.remove(target_file)

        # Mark rollback as in progress
        rollback_in_progress = True
        rollback_target_version = target_version or "the newest release"

        recovery_process = subprocess.Popen(
            ["/opt/adsb/feeder-update"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Give it a moment to start
        time.sleep(1)
        return True, None
    except Exception as e:
        print_err(f"Failed to start recovery: {e}")
        rollback_in_progress = False
        rollback_target_version = None
        recovery_process = None
        return False, str(e)


@app.route("/reboot")
def reboot():

    if os.path.exists("/opt/adsb/adsb.im.secure_image"):
        return Response("Secure Image is set, reboot is disabled.", status=403)

    print_err("Reboot requested via recovery app!")

    # reboot in a thread so we can redirect to / before we do it

    def do_reboot():
        time.sleep(2)
        subprocess.Popen(
            ["/usr/sbin/reboot"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    threading.Thread(target=do_reboot).start()

    return redirect("/")


@app.route("/rollback")
def rollback():
    previous = get_previous_version()
    if not previous:
        print_err("Cannot determine previous version for rollback")
        return "Cannot determine previous version", 500

    success, error = start_recovery(previous)
    if not success:
        return f"Failed to start rollback: {error}", 500

    return redirect("/")


@app.route("/recover-to/<target>")
def recover_to_tag(target):
    # "latest" = the newest release; otherwise one k4nza-v* release (feeder-update
    # checks that it still exists on GitHub)
    success, error = start_recovery(None if target == "latest" else target)
    if not success:
        return f"Failed to start recovery: {error}", 400

    return redirect("/")


@app.route("/recovery-status")
def recovery_status():
    global rollback_in_progress, rollback_target_version, recovery_process

    if not rollback_in_progress:
        return "not-started"

    # Check if process is still running
    if recovery_process and recovery_process.poll() is None:
        return "in-progress"

    # Process finished so let the UI know
    rollback_in_progress = False
    rollback_target_version = None
    recovery_process = None
    return "completed"


@app.route("/restart")
def restarting():
    return "stream-log"


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def recovery(path):
    current = get_current_version()
    previous = get_previous_version()

    return render_template(
        "recovery.html",
        theme=theme,
        current_version=current,
        previous_version=previous,
        rollback_in_progress=rollback_in_progress,
        rollback_target_version=rollback_target_version,
    )


if __name__ == "__main__":
    port = 1089
    if len(argv) >= 2:
        port = int(argv[1])
    if len(argv) >= 3:
        logfile = argv[2]

    print_err(f"Starting recovery-app.py on port {port} streaming logfile {logfile}")
    if os.path.exists("/opt/adsb/config/config.json"):
        with open("/opt/adsb/config/config.json") as f:
            config = json.load(f)
        theme = config.get("_ASDBIM_CSS_THEME", "auto")

    # Suppress Flask development server warning
    import logging

    log = logging.getLogger("werkzeug")
    log.setLevel(logging.ERROR)

    app.run(host="0.0.0.0", port=port)
