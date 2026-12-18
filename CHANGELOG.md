# Changelog

What changed in each K4NZA ADS-B Feeder release. The newest release is at the top.
The feeder's **Updates** page shows the newest entry as "What's new".

## v3.0.15-49 (2026-12-18)

**SkyStats**
- **Route lookups use https** and fall back to adsb.lol when the first route service doesn't answer. The route service can be changed with a setting.
- **The SkyStats Home page loads faster:** its answers are kept for 30 seconds, so opening it again or on several screens doesn't redo the database work.
- Fewer error lines in the log while the feeder starts and the database isn't ready yet.
- **New installs keep 730 days of SkyStats data** instead of keeping it forever, so the database can no longer fill the SD card over the years. Older days are rolled into summaries first, so records and totals are kept. A feeder that was already set up keeps its current setting (forever, unless you changed it).

**Fixes**
- The status card at the foot of the menu no longer says "No data from the radio" while the radio is working.
- The Ko-fi links go to ko-fi.com/k4nza.

## v3.0.15-48 (2026-12-13)

**Look and menu**
- **The menu is a sidebar on computers too**, grouped as Live, Station, System and Help. Live map and
  its views (Heatmap, Tracks, Replay) are listed under it with a ↗ mark, as they open in a new tab.
  SkyStats and its sections (Activity, Routes, Interesting, Records) are listed under SkyStats.
- **New name block at the top of the menu:** a radar mark, your station name (from Basic setup) in
  monospace capitals, or ADS-B FEEDER when none is set, and "k4nza build -48" under it.
- **Status card at the foot of the menu** on every page: "All systems normal", or what needs attention
  (no radio data, disk getting full, storage errors, low power), the message rate, and whether a feeder
  or Pi OS update is waiting.
- **SkyStats opens in the same tab** and has the same sidebar, name block and status card, so every
  feeder page is one click away and there is no extra tab to close.

## v3.0.15-47 (2026-12-11)

**Backups**
- **NAS backups now include the live map's replay history** (replay and heatmap), so a dead SD card or a
  reflash no longer loses past days. It goes to one `replay-history` folder on the NAS; each backup copies
  only new or changed files (the first one takes longer), and nothing in it is ever deleted.
- **Restore from your NAS** on the Restore page: pick a backup from the list and bring back the settings
  and graphs, the replay history (only days this feeder doesn't have) and the SkyStats data - no download
  and upload through a computer any more.
- NAS backups can now run **every hour** or **every 3 hours**. The page shows how far back the kept
  copies reach.
- **Backup page reorganized:** three clear choices (Settings / Settings and graphs / Full backup) that
  say what each one contains, how big it is on this feeder and when to use it; Full backup is the
  recommended one.
- **Keep replay history** (Forever, 2 years, 1 year, 6 months, 90 days) is a choice on the Backup page
  instead of a `MAX_GLOBE_HISTORY` line on the Expert page (a line already typed there still wins).

## v3.0.15-46 (2026-12-10)

**System**
- **Fixed a false "SD card is failing" warning after an OS update.** The weekly file check could run
  while an update was replacing files and report one as damaged. It now waits for installs to
  finish, starts over if one begins mid-check, checks every flagged file a second time before
  reporting it, and runs again by itself after each install. A result from before the last install
  is no longer shown.
- **Settings can no longer be wiped by a damaged settings file.** If the card hands back a broken
  `config.json` (after a power cut or SD card trouble), the feeder used to start with default
  settings and save those over it. Now it keeps the damaged copy, recovers the settings from a daily
  backup copy (or from the `.env` file), and never overwrites a file it can't read. Settings are
  also flushed to the card before they replace the old file.
- The full system-file check now runs **once a week** (a missed week is made up after the next
  start), not 30 minutes after every start: it reads every program file on the card.
- **WiFi country:** a feeder whose country is already set (from `k4nza-wifi.txt` or raspi-config) no
  longer has it switched to Panama at every start.
- Containers that fail to start are retried by the system every 5 minutes (before: only a banner on
  Home), with a short pause between the three attempts.
- Start-up order: the saved ACARS data is put back before Docker starts the containers, and the
  services that need the network now wait for it properly.
- The health check now notices a missing decoder status file on a normal feeder (it only did so
  before setup), and a hung USB bus can no longer stop the web interface from starting.
- USB plug-in and power warnings resume within a minute (not an hour) if their watcher stops.
- The network watchdog's reboot log is written even on a feeder that never saved a log before.
- **"Your feeder has been updated" popup** now shows this release's notes (from GitHub). It used to
  ask adsb.im for a changelog of K4NZA versions it doesn't know, and showed an error.
- The internet name check (the "lost DNS" warning) uses github.com instead of adsb.im.
- **SkyStats restore runs in the background:** after the upload you can leave the page; the Restore
  page shows how far it has got and the result. It only starts when the SD card has room for the
  restored data next to the current data (plus 1 GB to spare), so a big backup can no longer fill
  the card.
- Updates restart the small background helpers whose settings changed (they used to keep the old
  settings until the next reboot), and load changed service files before starting them.
- A temperature sensor that keeps failing stops retrying after 5 tries in 10 minutes (it used to
  restart every 5 seconds forever); choosing the sensor again on the Advanced page restarts it.

**Removed**
- **TEMPer USB temperature sensors** (their driver was removed in -44, so choosing one made the
  sensor service crash in a loop). A feeder set to TEMPer has the sensor turned off at the next start.
- Unused scripts and settings left over from adsb.im: `ethplugd.sh`, `pingfail`, the dummy
  `adsb-nonimage` service and the nightly adsb.im feeder-update check.

## v3.0.15-45 (2026-12-10)

**Home**
- **Station health** tiles in a new order: CPU temperature, power supply, SkyStats data, disk free,
  card writes, SD card. (The outside temperature, when you have that sensor, stays next to the CPU.)

**SkyStats**
- Every link from one SkyStats view to another opens in a new browser tab, so the page you
  clicked from keeps its place: registrations in **Records** and **Notable events**, aircraft types
  and notable visitors on **Activity**, **All interesting aircraft**, and the group headers on
  **Interesting** (its registrations already worked this way).

**System**
- **Pi 5: SD card command queuing turned off.** On A2-rated cards (budget ones especially) the Pi 5
  uses a fast SD mode that has been linked to data going bad on the card after it was written.
  New images ship with it off; existing feeders get it with this update, effective at the next reboot.
  A feeder doesn't need the speed.
- **Weekly check of the system files.** 30 minutes after each start and then once a week, the Pi
  compares its installed program files with the checksums recorded when they were installed, at low
  priority. A failing card can hand back damaged files without any filesystem error; the **SD card**
  tile and the warning on Home now catch that too, usually long before the Pi stops starting.
- **A small system log kept on the card** (`/var/log/k4nza/system.log`, at most 2 MB): warnings and
  errors from the kernel, WiFi and system services, plus a status line every 30 minutes (memory,
  load, temperature). The full log stays in memory to spare the card, so until now a hang or power
  loss left no trace; this one survives it and can be read even from the card in a PC.

## v3.0.15-44 (2026-12-03)

**Security**
- Other websites open in your browser can no longer read the feeder's aggregator keys or its
  exact location (the settings pages a stage 2 feeder reads no longer allow that).
- With the login turned on, the feeder's `/api` pages need the login too, except the few the
  live map and the update itself use.
- Restoring a backup only touches the files the restore page offered; a made-up file name can no
  longer make it delete other folders.

**Updates and recovery**
- The recovery page (port 1089) works with K4NZA releases: **Go back** to the previous release,
  **Reinstall** the installed one, or **Install the newest release**. Opening the page no longer
  goes online or writes to the SD card.
- An update stops before changing anything when the SD card has under 500 MB free, and says so.
- After copying the new files, the update makes sure they are on the card before it says
  "complete", so a power cut right after an update can't leave empty files.
- Updates install the published release the Updates page shows, not a newer tag whose build is
  still running.
- A release only counts as installed once its containers are running; if they didn't start, the
  Updates page offers the same release again.
- An update can no longer empty `config.json` (all settings) if a small step in it fails.
- Two OS updates can't run at once (the nightly one and the button); the second one doesn't start.

**SD card**
- New **Card writes** tile in Station health: how much is written to the card per day.
- If the setup app keeps crashing, its log is saved at most every 10 minutes instead of a new
  file every few seconds.
- When the router is down for a long time, the feeder reboots at most 3 times a day, then only
  restarts its network (it used to reboot every 12 minutes for the whole outage).

**SkyStats**
- An aircraft's highest altitude (and the day's "Highest" card) only counts readings that agree
  twice in a row, so a single garbled altitude no longer becomes a record.

**Other**
- Map settings asks before erasing the range outline.
- Cleanup: unused files (about 1.6 MB less per update), the build variants this image never uses,
  and leftover adsb.im code that never ran on K4NZA.

## v3.0.15-43 (2026-12-01)

**Fixes**
- The top bar's station name, menu and buttons sat a little high on computers (8 px above the
  middle of the bar). They are centered again.
- After an update, your browser could keep showing the old SkyStats for hours or days (old
  header, old Records view, registrations opening in the same tab) until you forced a reload.
  SkyStats now tells the browser to check for a new version on every visit.
- On narrow windows and phones, SkyStats now puts its sections (Activity, Routes, Interesting,
  Records, Search) behind a menu button at the left, the same way the feeder's top bar does,
  instead of a row of tabs that scrolled sideways.
- Home: the "Your feeds on other sites" cards under **Feed status details and links** are gone.
  They repeated the **You are feeding** table above them, which still links to each site's map
  and feed status page.

## v3.0.15-42 (2026-12-01)

**NAS backup**
- Choose **how often** the NAS backup runs: every 6 hours, every 12 hours, every night or once a
  week (pick the day). Settings saved before this update keep backing up every night.
- **Every update backs up first.** When NAS backup is on, a Pi OS update (from the Updates page or
  the nightly one) and a feeder update first save a backup to the NAS. If that backup fails, the
  update does not run: the Updates page says why and offers **Update anyway**. The nightly OS
  update simply tries again the next night.
- Without NAS backup, updates still run, and the Updates page reminds you to make a backup first.
- **Go back** and the recovery page never wait for a backup, so they work even when the NAS is down.

**SD card health**
- The dashboard's Station health card has a new **SD card** tile. When the Pi records errors
  reading the card (a sign it is wearing out and returning damaged data), the tile turns red and a
  red warning appears: make a backup and move to a new card before the Pi stops starting. The
  Updates page shows the same warning, because an update and the restart after it are when a
  failing card usually gives out.

**Menus**
- **Graphs** moved from the top menu bar into the **System** menu, right under Management (also in
  the phone menu). The top bar is now Overview, Live map, SkyStats, Setup and System.
- The feeder's and SkyStats' top bars now match on computers: your station name at the left
  edge, the menu in the middle of the window, the buttons at the right edge. SkyStats' bar now
  runs the full width like the feeder's. Phones are unchanged.

**Notable events**
- The firsts say what kind they are: **First type**, **First airline** and **First country**
  (they all read "First"), on the dashboard card and in SkyStats' Records log.
- SkyStats' Records log shows **one day at a time**: arrows step to the earlier or later day that
  had events (quiet days are skipped), with **Back to today**. It stays the same size however long
  your history gets, instead of a list of days that kept growing.

**SkyStats**
- Clicking a registration on the **Interesting** tab opens its search in a new browser tab, so
  the Interesting list stays where you were.

## v3.0.15-41 (2026-11-23)

**Dashboard**
- Today's notable events: "back after a week or more" is gone. It caught nearly every regular
  (36 on one day at a station in the middle of the country). In its place:
  - **First airline:** the first flight ever of an airline ("First Icelandair flight"), from the
    code at the start of its callsign.
  - **First country:** the first aircraft registered in a country ("First aircraft from Iceland").
  - **Busiest day ever:** once today has more different aircraft than any day before ("1,812
    different aircraft so far, old best 1,784 on Fri, Nov 20"); it keeps counting through the day.
- The order is records, then firsts (types, airlines, countries), then milestones.

**SkyStats**
- The notable events log on the Records tab is much shorter: one line per day ("Today: 2 records,
  11 firsts, 1 milestone"), today open; tap a day to see it. Inside a day the best of each kind
  shows and the rest fold under "Show 7 more new types".
- The "back" events logged by -40 are removed.

## v3.0.15-40 (2026-11-23)

**Dashboard**
- New **Today's notable events** card: things that happened at your station for the first time
  ever. A new farthest distance in some direction ("Farthest ever to the south-southwest: 194 mi,
  old best 184 mi"), an aircraft type you've never seen before, an aircraft back after a week or
  more away, and round numbers of different aircraft (your 1,000th, 5,000th...) or how close the
  next one is. Records come first, then firsts, returns and milestones. When there are several of
  one kind the best one shows and the rest fold under "Show 2 more". Each aircraft opens in
  SkyStats Search, and **Past events** opens the whole log. The card is hidden on days with
  nothing new, and records, firsts and returns wait until the station has a week of history.
- "Today, hour by hour" has an aircraft-count scale on the left, with faint lines at each step,
  in the Day, Week and Month views.

**SkyStats**
- **Notable events log** at the top of the Records tab: every record, first, return and
  milestone, by day, newest first. SkyStats checks for new ones once a minute and keeps them for
  good, even after the flights behind them are trimmed from the history.
- The dashboard's summary is much quicker. Finding the rarest type of the day counted every
  flight in the history once for each type, which took about a second after two weeks and grew
  every day.
- Search shows the plane-alert-db category and tags of an aircraft (for example "Hired Gun",
  "Cargo", "Government Contractor") under its type.
- The Activity tab's range and signal charts cover the same days as the rest of the tab: since
  the station's midnight, the last 7 days or the last 30, instead of a rolling 24 hours, week or
  month. The signal chart says how many readings the period has, not how many dots it draws
  (at most 2,500).
- The Activity tab refreshes every 20 seconds (it was every minute), so its numbers keep up with
  the dashboard; the range and signal charts refresh every minute.

## v3.0.15-39 (2026-11-22)

**SkyStats**
- Unidentified aircraft (TIS-B radar relays and other targets without a real aircraft address,
  shown with a "~" in front) no longer appear on the Fastest, Slowest, Highest and Lowest lists.
  Nothing says what they are, and their speeds don't come from the aircraft itself.
- An empty record list keeps its title and says when records appear, instead of a bare
  "No data available".
- The background jobs that fill the record lists and Interesting can no longer get stuck on a
  single unreadable row (one row with an empty field used to stop the job for good).

**Updates**
- Updating no longer logs two harmless errors (a ZeroTier file on feeders without ZeroTier, and
  a "malformed object name origin/stable" from a release channel this build doesn't use).

## v3.0.15-38 (2026-11-22)

**SkyStats**
- Fastest aircraft only shows speeds that check out. One bad reading could set a record (an
  airliner at 949 mph); a speed now counts only when two readings in a row agree, match how far
  the aircraft actually moved, come from its own ADS-B (not MLAT or TIS-B) and stay under
  800 knots. The Fastest list starts over after this update, because the old entries can't be
  checked. This bug was in the original SkyStats.
- Fastest, Slowest, Highest and Lowest judge each visit once it is over. They used to judge it
  within 2 minutes of the aircraft appearing and never again, so Slowest listed planes taxiing
  before take-off (an RV-6 at 3 knots that went on to fly at 162) and Lowest planes just after
  take-off. Slowest also leaves out aircraft that never left the ground. Highest, Lowest and
  Slowest are rebuilt from the history already recorded. Also from the original SkyStats.
- A visit seen too briefly for its speed to be checked shows a blank max speed in Search and
  the exports instead of a number that may be wrong.
- Indicated and true airspeed were saved in each other's columns in the Fastest and Slowest
  lists (also from the original).
- The Activity page no longer has "Tracking right now" at the bottom. It asked the database
  what was overhead every 2 seconds for every open tab, even in the background; the dashboard
  and live map already show that.

## v3.0.15-37 (2026-11-22)

**Dashboard**
- "Since midnight" (in the headline and under "Never seen before") is SkyStats' own "today"
  count whenever SkyStats is on, so the dashboard and SkyStats always show the same number
  (aircraft with a position). With SkyStats off it is the receiver's own count, as before
  (every aircraft heard, also those that sent no position).
- "Today, hour by hour" follows the station's clock, also when the page is opened on a device
  set to another time zone.
- The status tooltip on the setup pages said the plane total counts from midnight UTC; it
  counts from local midnight.

**SkyStats**
- Every day starts at the station's midnight (the feeder's time zone in Basic setup), whichever
  time zone the phone or computer viewing it is in: "today", the charts, the Activity tab and
  export ranges. Dates and times in Search, highlights and the record tables are shown on the
  station's clock too.

## v3.0.15-36 (2026-11-22)

**Live map**
- The distance scale stays in the bottom-left corner while an aircraft is open (it kept jumping
  between the corner and the side of the aircraft pane).

**SkyStats**
- The download button is gone from the top bar. Export is still in SkyStats Settings and in the
  feeder backup.

## v3.0.15-35 (2026-11-21)

**Dashboard**
- Phones: the headline breaks after "23 aircraft," like on a computer, so the two numbers sit on
  lines of their own instead of side by side.
- While SkyStats is off, the home page says what it adds (history search, highlights, Week and
  Month, replay links and more) with a **Turn on SkyStats** button. The card goes away once it's on.
- Browser tabs read "station · page", and the home tab says "station · Overview" instead of
  showing the station name twice.

**Photos (dashboard, live map, SkyStats)**
- "Typical type" photos pick the right Wikipedia page more often: a Robinson R44 shows an R44
  (not a crash article or a Cessna), a Cessna 172 and twin-engine helicopters are no longer
  skipped for mentioning an engine, and a UH-60 Black Hawk beats the HH-60 Pave Hawk page.

**Live map**
- The altitude key is about twice as big and runs along the bottom (up to 1000 px wide, beside the
  aircraft pane), so its numbers can be read, also in Plane-Alert screenshots. The Follow / Isolate /
  Dim / Replay bar sits just above it, the aircraft pane ends level with that bar, the distance
  scale sits in the bottom-left corner and zoom in the bottom-right corner.

**Setup**
- Advanced: SkyStats is the first section, and while it's off it lists what needs it and recommends
  turning it on (unless the Pi has 1 GB of memory or less).
- Data sharing: the AirNav Radar privacy shield is labelled "Privacy Policy" (it said "Terms of Use")
  and is as easy to tap on a phone as the others.

**Security and reliability**
- Another website can no longer change the feeder through your browser (for example add an SSH key or
  start an update). Changes are accepted only from the feeder's own pages, at whatever address you
  opened it (IP, `.local`, Tailscale, ZeroTier, NetBird), with nothing to set up.
- With the login turned on, logging in takes you back to the page you were opening (it always went
  to Home), and a link can no longer send you to another website after logging in. Sharing the logs
  (Support) now needs the login too.
- **Shared logs no longer contain secrets they shouldn't:** the WiFi password, the login password and
  login key, the radiosonde password and AIS keys are now blanked out like the aggregator keys were.
  Because older shared logs could contain the login key, -35 makes a new one once: if you use the
  login, you'll be asked to log in again after the update.
- Passwords and keys you type into the settings pages are no longer written to the feeder's log
  (which the log viewer and older shared logs could show).
- The recovery page's Reboot and Roll back links can no longer be set off by another website.
- Share diagnostics only downloads or shows the logs; the old upload to public paste sites is gone.
- SkyStats data backup: if the backup can't be finished, the download now shows as failed in your
  browser instead of saving a cut-off file that only fails when you restore it.
- Each update keeps a dated copy of your settings (the ten newest) instead of overwriting the last one.
- The SkyStats database password no longer shows in the Pi's process list during backups.
- Image builds check the Raspberry Pi OS download against its official checksum and use a fixed
  version of the build tools.

## v3.0.15-34

The first public release of this history. It is based on adsb.im v3.0.15, and this entry lists
everything the K4NZA build adds or changes. From here on, every change is its own commit and
every release tag is kept (-33 stays too, so a feeder updating from it can go back).

**A new look: Daylight**
- One look across the feeder, the live map and SkyStats, in light and dark, with a light/dark
  switch on every page. Fonts are bundled, nothing is fetched from the internet. The feeder's
  choice carries over when it opens the map or SkyStats.
- A new K4NZA mark (an antenna sending and hearing waves) in the top bar, as the tab icon and as
  the phone home-screen icon.
- Feeder menu: a top bar on a computer (Overview, Live map, SkyStats, Graphs, Setup, System) with
  **k4nza build -34** under the station name. Phones keep their menu.
- Feeder pages tidied up: content lines up with the page titles, normal-sized buttons, clearer
  labels and hints, bigger checkboxes and tap targets on phones.

**Dashboard (feeder home page)**
- "Currently tracking 28 aircraft, 1,064 since midnight", then messages and positions per second,
  the farthest and never-seen-before aircraft today, the closest aircraft right now, and which sites you share with.
  The live numbers show within seconds after a restart and refresh every few seconds.
- Today's busiest and quietest hours, with Week and Month views.
- Highlights (Military, Highest, Rarest type, Farthest) with a photo, each opening in SkyStats.
- Pi health tiles: CPU temperature (amber from 70 °C), power supply, disk space and SkyStats history size, turning
  amber or red with advice. Tap any tile to read its advice.
- An aircraft search box that searches your whole SkyStats history.
- "Your feeds on other sites": a card for every site you feed, with its map and feed status page.
- "Aircraft today" counts from midnight in the feeder's time zone, not midnight UTC.

**Live map**
- A new button layout: view tools in a top bar centred over the map, Layers, List, Settings and
  light/dark at the top right, Follow, Isolate, Dim, Replay and More at the bottom. Every button
  shows its keyboard shortcut and a plain-English tooltip, and buttons that are on are lit.
  Phones get icons only and the map opens without the list covering it.
- The **Feeder** button closes the map's tab and you're back on the feeder (or opens the feeder at
  the address you're using, e.g. over Tailscale).
- Aircraft photos are asked for again when the photo service is slow; aircraft with no photo show
  a photo of their type from Wikipedia, marked "not this aircraft".
- A route the route service couldn't confirm ("??", often another leg of a reused flight number)
  is replaced by the one SkyStats looked up, or marked "route unverified".
- Replay: links from SkyStats open the replay of that moment with the aircraft selected, followed
  and isolated; the buttons, aircraft pane and altitude key move up above the replay bar.
- Full screen works on a computer and is hidden where the browser can't do it.

**SkyStats-K4NZA**
- Its own public repository ([ordoleonum/skystats-k4nza](https://github.com/ordoleonum/skystats-k4nza)),
  still crediting Tom Carman's original SkyStats.
- **Search** every aircraft ever seen by registration, hex, callsign, operator or type (code or
  name: "KC-135", "Stratotanker", "737", "Black Hawk"): every visit with route, closest distance,
  highest altitude and time in view, a photo, a link to ADSBExchange, a link to the map's replay,
  sortable columns and CSV download. Before you search it shows the interesting groups and the
  aircraft seen most recently.
- The Activity tab is a report for Today, Week, Month or All time: four key numbers, when your sky
  is busiest, range by direction, signal vs distance (at each aircraft's closest approach, with
  how-to-read notes), aircraft types, who flew over most, where they were going, and notable
  visitors with photos.
- Interesting aircraft: each group (Military, Government, Police, Civilian) has its own colour,
  and a group heading lists every aircraft of that group ever seen. Aircraft the feeder's own
  database marks as military count as Military even when plane-alert-db doesn't have them.
- Type names in words ("Boeing E-6 Mercury", not "E6") and cleaner operator names.
- Records how close each aircraft came; keeps all-time totals in small summary tables, so they
  stay right and fast however long the history grows.
- Fixed: "today" counts read 0 every evening (UTC midnight), registration lookups stopped at the
  first TIS-B target, and about 40 database deadlocks a day.
- Refuses settings changes that come from other websites.

**Updates and backup**
- Updates come from this project's GitHub releases. The Updates page shows what's new, lets you go
  back to the version you ran before (-33 or later), and shows SkyStats download
  progress, restarting a stalled download.
- Pi OS updates include new kernels, remove packages nothing needs, and offer **Restart now** when
  a kernel was updated. Home checks for them at most once a day.
- Nightly backup to a NAS (System → Backup → Network backup) of your settings, graphs and SkyStats
  database, with **Test connection** and **Back up now**. Off unless you turn it on.

**Privacy and the Pi**
- No check-in with adsb.im: stock adsb.im sent the image name, board, version and the sites you
  feed on page loads and every day. Lookups you start yourself are unchanged.
- The live map container only opens the network ports something uses; the readsb API (30152, no
  password) is closed.
- Container logs stay in memory and the SkyStats rollback copy is stored compressed, for fewer SD
  card writes. WiFi power saving is off (it caused delay spikes).
- The footer shows the feeder's IP address, for devices where `adsb-feeder.local` doesn't work.
- The pages, menu and WiFi setup hotspot (**K4NZA-Feeder-Setup**, still http://192.168.199.1) say
  this is an unofficial K4NZA build and send problem reports to this project, not to adsb.im.

**Behind the scenes**
- Automatic tests for the feeder and SkyStats (including a real database) on every build.
- Every release first checks the live map against the newest tar1090; if tar1090 changes something
  the map relies on, the release isn't built.
