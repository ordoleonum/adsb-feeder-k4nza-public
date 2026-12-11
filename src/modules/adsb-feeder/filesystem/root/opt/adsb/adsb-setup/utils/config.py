import json
import os
import os.path
import shutil
import tempfile
import threading
import time
from copy import deepcopy

from .k4nza_backup_info import replay_keep_env_line
from .paths import ADSB_CONFIG_DIR, CONFIG_JSON_FILE, ENV_FILE, USER_ENV_FILE
from .util import print_err, report_issue

config_lock = threading.Lock()
config_cache = None
config_cache_updated = 0.0

# K4NZA: a damaged config.json (SD card trouble, power cut) must never be
# replaced by default settings. A good copy is kept next to it (at most one
# write a day), and while the file can't be read and nothing could be
# recovered, nothing is written over it.
BACKUP_SUFFIX = ".bak"
BACKUP_MAX_AGE = 24 * 3600
config_unreadable = False


def _backup_path():
    return str(CONFIG_JSON_FILE) + BACKUP_SUFFIX


def _load_json_file(path):
    with open(path, "r") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def _keep_damaged_copy():
    damaged = f"{CONFIG_JSON_FILE}.damaged-{time.strftime('%Y%m%d-%H%M%S')}"
    try:
        shutil.copyfile(CONFIG_JSON_FILE, damaged)
        print_err(f"kept the damaged settings file as {damaged}")
    except Exception as e:
        print_err(f"could not keep a copy of the damaged settings file: {e}")


def _recover_config():
    """config.json exists but can't be read: keep the damaged copy, then
    recover from the daily backup or, failing that, from .env."""
    global config_unreadable
    _keep_damaged_copy()
    values = {}
    source = ""
    try:
        values = _load_json_file(_backup_path())
        source = "the backup copy from " + time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(_backup_path())))
    except Exception:
        values = read_values_from_env_file()
        source = "the .env file" if values else ""
    if not values:
        config_unreadable = True
        report_issue(
            "The feeder's settings file (config.json) is damaged and could not be recovered. "
            "Nothing was overwritten: restore a backup on the Restore page."
        )
        return {}
    config_unreadable = False
    write_values_to_config_json(values, reason=f"config.json was damaged, recovered from {source}")
    report_issue(f"The feeder's settings file (config.json) was damaged; settings were recovered from {source}.")
    return values


def read_values_from_config_json(no_cache=False):
    global config_cache
    global config_cache_updated
    global config_unreadable
    # the config cache means we don't need to do as much json parsing
    # mostly this speeds up the startup of the app
    if not no_cache and config_cache and time.time() - config_cache_updated < 1:
        return config_cache
    print_err("reading config.json file", level=8)
    if not os.path.exists(CONFIG_JSON_FILE):
        # this must be either a first run after an install,
        # or the first run after an upgrade from a version that didn't use the config.json
        print_err("WARNING: config.json doesn't exist, populating from .env")
        values = read_values_from_env_file()
        write_values_to_config_json(values, reason="config.json didn't exist")

    ret = {}
    try:
        with open(CONFIG_JSON_FILE, "r") as f:
            ret = json.load(f)
        if not isinstance(ret, dict):
            raise ValueError("not a JSON object")
    except Exception as e:
        print_err(f"Failed to read .json file: {e}")
        if config_unreadable:
            return {}
        ret = _recover_config()
        if not ret:
            return {}
    config_unreadable = False
    config_cache = deepcopy(ret)
    config_cache_updated = time.time()
    return ret


def _fsync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return  # not possible on every OS
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_json_durable(data: dict, target: str):
    # write a temp file, flush it to the card, then swap it in
    fd, tmp = tempfile.mkstemp(dir=str(ADSB_CONFIG_DIR))
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, target)
    _fsync_dir(str(ADSB_CONFIG_DIR))


def _refresh_backup(data: dict):
    try:
        if os.path.exists(_backup_path()) and time.time() - os.path.getmtime(_backup_path()) < BACKUP_MAX_AGE:
            return
        _write_json_durable(data, _backup_path())
    except Exception as e:
        print_err(f"could not update the config.json backup copy: {e}")


def write_values_to_config_json(data: dict, reason="no reason provided"):
    global config_cache
    global config_cache_updated
    global config_unreadable
    if config_unreadable:
        # only write once the damaged file is gone or readable again
        # (e.g. replaced by a restore)
        try:
            if os.path.exists(CONFIG_JSON_FILE):
                _load_json_file(CONFIG_JSON_FILE)
            config_unreadable = False
        except Exception:
            print_err(f"config.json is damaged, not overwriting it ({reason})")
            return
    try:
        print_err(f"config.json write: {reason}")
        _write_json_durable(data, str(CONFIG_JSON_FILE))
    except Exception as e:
        print_err(f"Error writing config.json to {CONFIG_JSON_FILE}: {e}")
    else:
        config_cache = deepcopy(data)
        config_cache_updated = time.time()
        _refresh_backup(data)


def read_values_from_env_file():
    # print_err("reading .env file")
    ret = {}
    try:
        with open(ENV_FILE, "r") as f:
            for line in f.readlines():
                if line.strip().startswith("#"):
                    continue
                key, var = line.partition("=")[::2]
                if key in conversion.keys():
                    key = conversion[key]
                ret[key.strip()] = var.strip()
    except Exception:
        print_err("Failed to read .env file")
    return ret


def write_values_to_env_file(values):
    # print_err("writing .env file")

    fd, tmp = tempfile.mkstemp(dir=str(ADSB_CONFIG_DIR))
    with os.fdopen(fd, "w") as f:
        for key, value in sorted(values.items()):
            key = key.strip()
            # _ADSBIM_STATE variables aren't needed in the .env file
            if key.startswith("_ADSBIM_STATE"):
                continue
            if type(value) == list:
                print_err(f"WARNING: ==== key {key} has list value {value}")
                for i in range(len(value)):
                    suffix = "" if i == 0 else f"_{i}"
                    env_line = f"{key}{suffix}={value[i]}\n"
                    f.write(env_line)
                    print_err(f"wrote {env_line[:-1]} to .env", level=8)
            else:
                env_line = f"{key}={value}\n"
                f.write(env_line)
                print_err(f"wrote {env_line[:-1]} to .env", level=8)
        f.flush()
        os.fsync(f.fileno())

    os.rename(tmp, ENV_FILE)

    # write the user env in the form that can be easily inserted into the yml file
    # using the name here so it comes from the values passed in
    val = values.get("_ADSBIM_STATE_EXTRA_ENV", None) or ""
    # K4NZA: "Keep replay history" on the Backup page (a line the user typed on the
    # Expert page wins)
    keep = replay_keep_env_line(values.get("_ADSBIM_STATE_K4NZA_REPLAY_KEEP_DAYS", ""), val)
    lines = [line.strip() for line in val.split("\r\n") if line.strip()]
    if keep:
        lines.append(keep)
    if not lines and os.path.isfile(USER_ENV_FILE):
        # truncate the file if it exists and no value is set
        with open(USER_ENV_FILE, "w") as f:
            pass
    if lines:
        with open(USER_ENV_FILE, "w") as f:
            for line in lines:
                f.write(f"      - {line}\n")


conversion = {
    # web ports, needed in docker-compose files
    "_ADSBIM_STATE_WEBPORT": "AF_WEBPORT",
    "_ADSBIM_STATE_DAZZLE_PORT": "AF_DAZZLE_PORT",
    "_ADSBIM_STATE_TAR1090_PORT": "AF_TAR1090_PORT",
    "_ADSBIM_STATE_PIAWAREMAP_PORT": "AF_PIAWAREMAP_PORT",
    "_ADSBIM_STATE_PIAWARESTAT_PORT": "AF_PIAWARESTAT_PORT",
    "_ADSBIM_STATE_FLIGHTRADAR_PORT": "AF_FLIGHTRADAR_PORT",
    "_ADSBIM_STATE_PLANEFINDER_PORT": "AF_PLANEFINDER_PORT",
    # flag variables, used by shell scripts
    "_ADSBIM_STATE_IS_BASE_CONFIG_FINISHED": "AF_IS_BASE_CONFIG_FINISHED",
    "_ADSBIM_STATE_IS_FLIGHTRADAR24_ENABLED": "AF_IS_FLIGHTRADAR24_ENABLED",
    "_ADSBIM_STATE_IS_PLANEWATCH_ENABLED": "AF_IS_PLANEWATCH_ENABLED",
    "_ADSBIM_STATE_IS_FLIGHTAWARE_ENABLED": "AF_IS_FLIGHTAWARE_ENABLED",
    "_ADSBIM_STATE_IS_RADARBOX_ENABLED": "AF_IS_RADARBOX_ENABLED",
    "_ADSBIM_STATE_IS_PLANEFINDER_ENABLED": "AF_IS_PLANEFINDER_ENABLED",
    "_ADSBIM_STATE_IS_ADSBHUB_ENABLED": "AF_IS_ADSBHUB_ENABLED",
    "_ADSBIM_STATE_IS_OPENSKY_ENABLED": "AF_IS_OPENSKY_ENABLED",
    "_ADSBIM_STATE_IS_RADARVIRTUEL_ENABLED": "AF_IS_RADARVIRTUEL_ENABLED",
    "_ADSBIM_STATE_IS_1090UK_ENABLED": "AF_IS_1090UK_ENABLED",
    "_ADSBIM_STATE_IS_AIRSPY_ENABLED": "AF_IS_AIRSPY_ENABLED",
    "_ADSBIM_STATE_IS_SECURE_IMAGE": "AF_IS_SECURE_IMAGE",
    "_ADSBIM_STATE_IS_NIGHTLY_BASE_UPDATE_ENABLED": "AF_IS_NIGHTLY_BASE_UPDATE_ENABLED",
    "_ADSBIM_STATE_IS_NIGHTLY_FEEDER_UPDATE_ENABLED": "AF_IS_NIGHTLY_FEEDER_UPDATE_ENABLED",
}
