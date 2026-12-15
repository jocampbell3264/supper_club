# Supper Club

A web app for planning recurring group dinners. Friends sign up, form a group, tap the nights they are free,
and the app finds the best date, rotates who picks the restaurant, and keeps a history with ratings.

**Try it live:** https://jocampbell3264.pythonanywhere.com  
Built for ME 273 (Boise State), Culminating Project. Code and documents are in this repository.

![Systems map](docs/systems_map.png)

## Try it (about 2 minutes)

A dinner needs at least **3 people**, so to see a whole dinner plan you need three accounts. The easiest way:

1. Open the site in three browser windows (use a private/incognito window for the second and third, so the sign-ins stay separate).
2. In each window tap **Sign up** and make a username and password (for example `reviewer1`, `reviewer2`, `reviewer3`).
3. In window 1: **Create group**, give it a name, and invite the other two usernames. In windows 2 and 3: **Notifications**, then **Accept**.
4. In all three windows open the group's **Calendar** and tap the same two or three upcoming Thursday to Sunday dates (they turn pink).
5. In window 1 (the group owner): tap **Plan dinner**. Open the **Dinner** tab to see the date, the attendees and the restaurant picker.
6. Try **Messages** (a pink number appears on the tab in the other windows), **Members** (make owner, public/private, remove or leave),
   and **Remove me from this dinner** (the dinner is cancelled only if fewer than 3 people remain).

Please do not use a password you use anywhere else.

## Where to look in the code

| What | Where |
| --- | --- |
| Screens and best-date logic (JavaScript) | `index.html` (`planDinner`, `ownerMustPlan`, `calendarTab`) |
| Rules and database access (Python, Flask) | `server.py` (`drop_from_dinner`, `create_dinner`, `ensure_monthly_reminders`) |
| Table definitions and upgrades | `setup_db.py` |
| Demo data | `seed_db.py` (local use only) |
| Systems map | `docs/systems_map.png` |
| Pseudocode of the main logic | `docs/pseudocode.md` |
| Screenshots and availability plot | `docs/` |
| Technical report (PDF) | `docs/Supper Club Culminating Project Report.pdf` |
| AI use documentation | `docs/AI Use Documentation Supper Club Part 3.docx` |

## Tech stack

Python 3 and Flask, SQLite (one file, `supper_club.db`), plain HTML, CSS and JavaScript (no framework), hosted on PythonAnywhere.

```
supper-club/
├── index.html        the app (all pages); server address is set in CONFIG at the top of its script
├── server.py         Flask API + serves index.html
├── setup_db.py       creates and upgrades the database tables
├── seed_db.py        fills a LOCAL database with demo users and groups
├── requirements.txt  Python dependency (Flask)
├── docs/             systems map, pseudocode, screenshots, report, AI documentation
└── .gitignore        keeps the database out of GitHub
```

## Run it locally (Windows: use `py` if `python` isn't recognized)

```
python -m pip install -r requirements.txt
python seed_db.py --reset      # demo data (skip for an empty database)
python server.py
```

Open **http://localhost:5000**.

Demo accounts (local only): `josh`, `sarah`, `mike`, `emily`, `jake`, `alex`. The password for all of them is `supper123`.
Josh and Sarah each have a notification waiting. Or tap **Sign up** to make your own account.
**Never run `seed_db.py` on the live site**, because it creates accounts with that known password.

## Pages

- **Sign in / Sign up:** unique username, personal password (6+ characters).
- **Home:** your groups, **Create group**, **Join group**, and **Notifications**.
- **Create group:** name it and invite people by username.
- **Join group:** search group names, or search people to see their groups, then request to join.
- **Notifications:** accept or decline invites (to you) and join requests (to groups you own). Messages stay until you dismiss them:
  a monthly "add your availability" reminder for each group, and a notice when a planned dinner is cancelled or someone leaves it.
- **Group page:** Calendar, Dinner, Messages, History, Members (with invite).
- **Owner:** the person who creates a group is its owner. The owner receives join requests, can hand ownership to another member
  (Members tab > Make owner), can switch the group between public and private, and can delete any group message.
- **Removing and leaving:** the owner can remove a member (Members tab > Remove). Members can leave on their own (Members tab > Leave group); the owner must hand
  ownership to someone else first. Either way the person comes off the planned dinner (same rules as "Remove me from this dinner"), and their available dates,
  rating for the planned dinner, and pending invites are cleared. Their old messages and history stay, with their name. A removed person gets a notice, and can
  ask to rejoin a public group; a private group needs a new invite.
- **Public and private groups:** public groups appear in search and anyone can ask to join. Private groups are invite only: they don't
  appear in search (or in a person's group list), and join requests are refused. Choose this when creating the group, or change it later on the Members tab.
- **Planning a dinner:** the owner plans it. Anyone else can plan it only when the owner has not marked themselves available on the best date(s),
  so owners should mark their own availability.
- **Leaving a dinner:** there is no "cancel for everyone" button. Each person can remove themselves from (or add themselves back to) the planned dinner.
  The dinner is cancelled automatically only when fewer than 3 people are left, and everyone is notified. If the restaurant picker leaves,
  the pick passes to another attendee (not one of the last two pickers if possible) and the city and restaurant are cleared.
- **Messages tab:** a message board for each group. Only members can read or post (500 characters each). You can delete your own messages, and the group owner can delete anyone's. The 100 newest are shown. A small pink number appears on the Messages tab when other people have posted since you last opened it (it is remembered per person, so it follows you between devices).
- **Dinner tab:** the restaurant picker enters the city (everyone in the group sees it right away) and the restaurant
  (hidden from everyone else until the day before).
- Anything typed but not sent (the create-group form, the join search, unsaved dinner details) is cleared when you leave that screen or tab.

## Updating an existing database

The server upgrades an older database automatically when it starts (it adds the `city` and `is_public` columns and the `notices`, `messages`, and `message_reads` tables, and keeps all existing data; groups that already exist stay public).
Monthly reminders are created the first time someone opens the app in a new month, so no scheduled job is needed. The server's clock (UTC on most hosts) decides when the month changes.

## Settings

Edit `CONFIG` at the top of the script in `index.html`. Leave `API_URL` as `""` (blank) when the server itself serves the page, which is the normal case locally and online. Only fill it in if the page is hosted somewhere other than the server.

## Hosting

The live site runs the Flask app on PythonAnywhere (free plan, so it has to be renewed by hand about monthly). To update it:
commit and push here, then in a PythonAnywhere Bash console run `cd ~/supper_club && git pull`, and press **Reload** on the Web tab.
`debug` is off, and the database file is never committed.

## Known limits

Sign-ins never expire; no password reset or limit on wrong passwords; the tie-break vote is simulated in the browser;
the restaurant is hidden on screen only (the server still sends it); Cyrillic look-alike letters are not caught by the group-name check.
