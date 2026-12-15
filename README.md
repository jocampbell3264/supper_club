# Supper Club

Plan group dinners: find the best night, rotate who picks the restaurant, and
keep a history with ratings. Users sign up, create or join groups, and each
group has its own calendar, dinners, and history.

```
supper-club/
├── index.html        the app (all pages); server address is set in CONFIG at the top of its script
├── server.py         Flask API + serves index.html
├── setup_db.py       creates the database tables
├── seed_db.py        fills the database with demo users and groups
├── requirements.txt  Python dependency (Flask)
└── .gitignore        keeps the database out of GitHub
```

## Run it locally (Windows: use `py` if `python` isn't recognized)

```
python -m pip install -r requirements.txt
python seed_db.py --reset      # demo data (skip for an empty database)
python server.py
```

Open **http://localhost:5000**.

Demo accounts: `josh`, `sarah`, `mike`, `emily`, `jake`, `alex`. The password for all of them is `supper123`.
Josh and Sarah each have a notification waiting. Or tap **Sign up** to make your own account.

If you ran the earlier version, your old database is backed up automatically as `supper_club_old.db`.

## Pages

- **Sign in / Sign up:** unique username, personal password (6+ characters).
- **Home:** your groups, **Create group**, **Join group**, and **Notifications**.
- **Create group:** name it and invite people by username.
- **Join group:** search group names, or search people to see their groups, then request to join.
- **Notifications:** accept or decline invites (to you) and join requests (to groups you own). Messages stay until you dismiss them:
  a monthly "add your availability" reminder for each group, and a notice when someone cancels a planned dinner.
- **Group page:** Calendar, Dinner, History, Members (with invite).
- **Messages tab:** a message board for each group. Only members can read or post (500 characters each). You can delete your own messages, and the group owner can delete anyone's. The 100 newest are shown.
- **Dinner tab:** the restaurant picker enters the city (everyone in the group sees it right away) and the restaurant
  (hidden from everyone else until the day before).
- Anything typed but not sent (the create-group form, the join search, unsaved dinner details) is cleared when you leave that screen or tab.

## Updating an existing database

The server upgrades an older database automatically when it starts (it adds the `city` column and the `notices` and `messages` tables and keeps all existing data).
Monthly reminders are created the first time someone opens the app in a new month, so no scheduled job is needed. The server's clock (UTC on most hosts) decides when the month changes.

## Settings

Edit `CONFIG` at the top of the script in `index.html`. Leave `API_URL` as `""` (blank) when the server itself serves the page, which is the normal case locally and online. Only fill it in if the page is hosted somewhere other than the server.

## Putting it on GitHub and online

GitHub stores the code, but **GitHub Pages can only host static files**, so it can serve
`index.html` but cannot run `server.py` or keep the database. To get a working URL you need:

1. `index.html` on GitHub Pages (or served by the Flask server itself), and
2. `server.py` running on a Python host (Render, Railway, PythonAnywhere, etc.), with `API_URL`
   in `index.html` set to that server's address.

Before going public: use HTTPS, and note that SQLite files can be wiped on some free hosts, so
check how your host stores files. Passwords are stored hashed, but there is no email recovery or rate limiting yet.
