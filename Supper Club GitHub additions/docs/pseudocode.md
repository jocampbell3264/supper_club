# Supper Club: pseudocode

Plain-language outline of the finished app's main logic. The real code is in
`server.py` (rules, stored data) and `index.html` (screens, best-date search).
Function names in brackets point to the real code.

Constants: `MIN_ATTENDEES = 3`. Dinner days are Thursday to Sunday.

## 1. Sign up and sign in  [signup, login, current_user]

```
SIGN UP(username, password)
    IF username is not 3-20 letters, numbers or underscores: reject
    IF password shorter than 6 characters: reject
    IF the database already has that username (UNIQUE, case ignored): reject
    store user with a HASHED password
    create a session token, return it

SIGN IN(username, password)
    find user by username (case ignored)
    IF not found or hash does not match: reject (same message either way)
    create a session token, return it

EVERY OTHER REQUEST
    read the token from the "Authorization: Bearer" header
    IF no matching session: reject with 401
```

## 2. Groups, joining, privacy  [create_group, search, request_join, respond, update_group]

```
CREATE GROUP(name, is_public, usernames to invite)
    IF name is not 2-40 characters or has hidden characters: reject
    IF name_key matches an existing group (case, accents, look-alikes ignored): reject
    creator becomes the owner and first member
    FOR EACH invited username: send an invite notification

SEARCH(text)
    group matches: only PUBLIC groups whose name contains the text
    people matches: users whose name contains the text, with their PUBLIC groups
    mark each group as member / pending / none

REQUEST TO JOIN(group)
    IF group is private: reject (403)
    send a join request to the owner

RESPOND(request, accept or decline)
    only the person it was sent to may answer
    IF accepted: add the member (invite -> the invited person, request -> the requester)
    mark the request accepted or declined
```

## 3. Calendar and finding the best night  [set_availability, planDinner]

```
TAP A DATE(date)
    send (date, available yes/no) to the server
    server adds or deletes one availability row (group, user, date)

PLAN DINNER (the owner presses the button for the month being viewed)
    IF a dinner is already planned: stop
    IF ownerMustPlan(): stop      # see section 4
    dates  = every Thu-Sun date in the viewed month that is after today
    best   = highest number of members free on any one date
    IF best < MIN_ATTENDEES: report "fewer than 3 people available" and stop

    tied = all dates whose count equals best
    IF only one date in tied:
        chosen = that date
    ELSE:                                  # tie-break
        FOR EACH member free on 2 or more tied dates:
            cast one vote for a random one of those dates      (simulated vote)
        chosen = a random date among the dates with the most votes

    attendees = members free on chosen
    recent    = pickers of the last two completed dinners
    eligible  = attendees NOT in recent
    IF eligible is empty: eligible = attendees except the most recent picker
    IF still empty:       eligible = attendees
    picker    = random member of eligible

    send (chosen, attendees, picker) to the server
    server checks the date, attendees and owner rule again before saving
```

## 4. Who may plan  [ownerMustPlan on the screen, create_dinner on the server]

```
OWNER MUST PLAN?   (screen: decides whether the Plan button works for this person)
    IF the current user is the owner: no
    IF best < MIN_ATTENDEES: no
    best_dates = the date(s) with the highest availability
    IF the owner is free on AT LEAST ONE of best_dates: yes (only the owner plans)
    ELSE: no (anyone in the group may plan)

SERVER CHECK on the submitted date   (so the rule cannot be skipped)
    IF the caller is not the owner AND the owner is free on that date: reject (403)
```

## 5. Restaurant details  [update_restaurant, dinner_to_dict]

```
SAVE CITY AND RESTAURANT(city, restaurant)
    only the picker may save, and only while a dinner is planned
    city <= 60 characters, restaurant <= 80
    everyone sees the city at once
    the restaurant is shown to others only from the day before the dinner
```

## 6. Removing yourself from a dinner  [drop_from_dinner, leave_dinner, join_dinner]

```
DROP PERSON FROM DINNER(person)
    IF no planned dinner, or person is not on it: do nothing
    delete the person's rating for it
    remaining = attendees without the person

    IF number remaining < MIN_ATTENDEES:
        delete the dinner and its ratings
        notify everyone else in the group (a notice that stays until dismissed)
    ELSE IF the person was the picker:
        recent   = pickers of the last two completed dinners
        eligible = remaining not in recent (fall back like section 3)
        new picker = random member of eligible
        clear city and restaurant
        notify the new picker, notify the others
    ELSE:
        save the shorter attendee list
        notify the others

The same function is used when the owner removes a member and when a member leaves the group.
```

## 7. Removing and leaving a group  [remove_member, leave_group, remove_from_group, change_owner]

```
OWNER REMOVES MEMBER(member)
    reject if caller is not the owner, or member is the owner, or member is not in the group
    remove_from_group(member)
    notify the removed person

MEMBER LEAVES
    reject if caller is the owner (hand over ownership first)
    remove_from_group(caller)

REMOVE FROM GROUP(person)
    drop person from the planned dinner (section 6)
    delete their availability and message-read marker
    mark their pending invites/requests as declined
    delete their membership
    keep their old messages and history (their name stays visible)

MAKE OWNER(member): only the owner; member must be another person in the group;
    waiting join requests move to the new owner; the new owner gets a notice
```

## 8. Messages and the pink ping  [post_message, delete_message, mark_messages_read, group_detail]

```
POST(text)
    members only; trim; reject empty or > 500 characters; store with time

DELETE(message)
    allowed for the author, or the group owner

WHEN A MEMBER OPENS THE MESSAGES TAB
    save the id of the newest message as that user's "last read"

GROUP DETAIL (sent every few seconds to every open screen)
    messages        = the 100 newest
    unread_messages = count of messages by OTHER people newer than last read
    the screen shows the pink number on the Messages tab when unread_messages > 0
```

## 9. Notifications  [add_notice, ensure_monthly_reminders, dismiss_notice]

```
ENSURE MONTHLY REMINDERS(user)            # runs whenever the user's /api/me is called
    month = this month as "YYYY-MM"
    FOR EACH group the user belongs to:
        IF no 'reminder' notice exists with ref = month:
            add notice "It's a new month. Add your availability for <Month>."
    (no scheduler is needed; the first visit each month creates them)

NOTICES stay until the user presses Dismiss (or Dismiss all).
Kinds: reminder, cancelled, picker, left, owner, removed.
The badge on "Notifications" = pending invites/requests + undismissed notices.
```

## 10. Screen refresh  [poll, snapshot, clearDrafts]

```
EVERY 4 SECONDS
    ask the server for the current screen's data
    IF the data differs from the last copy AND the user is not typing in a field:
        redraw the screen
LEAVING A SCREEN OR TAB: clear any half-typed text (clearDrafts)
```
