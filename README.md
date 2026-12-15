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

## Putting it on GitHub and online

GitHub stores the code, but **GitHub Pages can only host static files**, so it can serve
`index.html` but cannot run `server.py` or keep the database. To get a working URL you need:

1. `index.html` on GitHub Pages (or served by the Flask server itself), and
2. `server.py` running on a Python host (Render, Railway, PythonAnywhere, etc.), with `API_URL`
   in `index.html` set to that server's address.

Before going public: use HTTPS, and note that SQLite files can be wiped on some free hosts, so
check how your host stores files. Passwords are stored hashed, but there is no email recovery or rate limiting yet.
