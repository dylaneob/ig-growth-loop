# Setup, step by step

Claude: do one step, check it worked, then go on. Do yourself whatever you can, and tell the owner exactly what to click for the rest. Meta moves its menus often. If a button is not where this says, ask the owner what they see and find the closest match. Never have them paste a key, a password or a code into the chat.

Contents: 1 the account, 2 numbers from an export file, 3 the Instagram API, 4 automatic posting, 5 the schedule, 6 the first week, 7 when something breaks.

## 1. The account and the folder
1. Instagram app > Settings > Account type and tools > switch to a professional account (creator or business). It is free. The account has to be public for trial reels.
2. Claude: run `ig.py start`. It makes `~/ig-growth`, where everything is kept.
3. Claude: ask the profile questions and save `~/ig-growth/PROFILE.md`.

On a Mac without Python 3.9 or newer, `xcode-select --install` adds it.

## 2. Numbers from an export file (no API needed)
1. On a computer, open business.facebook.com and sign in. Instagram has to be connected there.
2. Insights > Content > **Export data** (top right). Pick Instagram, the account, posts, and the dates. One file covers about three months, so download two to four for a year.
3. Press Generate, then download the CSV.
4. Claude: `ig.py import FILE.csv`, once per file.

This file has one thing the API does not: **followers gained per reel**. So keep downloading a fresh one every week or two, even after part 3. Whether trial reels are in it has not been confirmed. Check for one you know.

Good to know: its times are Pacific time wherever you live. The tool converts them.

## 3. The Instagram API
This lets Claude read your numbers every day by itself, and later put posts up. It is Meta's official way, it is free, and for your own account it needs no review by Meta. No Facebook page is needed on this path.

**Make the app**
1. Go to developers.facebook.com, sign in with Facebook and accept the developer terms (your decision, read them).
2. My Apps > Create app. Any name, for example "My Insights".
3. Use case: **Manage messaging and content on Instagram**. If it asks for a business portfolio, you can leave it out.
4. Create the app and leave it unpublished for now. Reading your own numbers works that way.

**Give it the right permissions**
5. In the app: Use cases > Customize > **API setup with Instagram login**. If you see "API setup with Facebook login" too, that is a different path. Use the Instagram one.
6. Under Permissions, add these three and nothing else:
   - `instagram_business_basic`
   - `instagram_business_manage_insights`
   - `instagram_business_content_publish` (only for automatic posting; leave it out if you only want numbers)

   A button may offer to "add all required permissions". That also adds comments and messages, which this does not use.

**Connect your account**
7. App roles > Roles > Add people > **Instagram Tester**, and type your handle.
8. On instagram.com in a browser (not the phone app): Settings > Website permissions > Apps and websites > **Tester invites** > Accept.

**Make the key**
9. Back in API setup with Instagram login: Generate access tokens > Add account, sign in, then **Generate token**. Tick the box and copy it. It is shown once.
10. Put it in the file yourself, not in the chat. On a Mac, right after copying it, run this in Terminal:

    ```bash
    pbpaste > ~/ig-growth/token.txt && chmod 600 ~/ig-growth/token.txt
    ```

    On Windows, paste it into a new text file saved as `ig-growth\token.txt` in your user folder.
11. Claude: `ig.py pull`. The first run reads up to two years and can take a while. Later runs take a few minutes.

**About the key.** Treat it like a password. It lasts 60 days, and the tool renews it every 20 days when it runs. If it ran out or got out, make a new one at step 9. To cut it off, remove the app on instagram.com under Apps and websites. The "app secret" on the same page is never needed here.

**If you added a permission later**, make a new key. The old one does not get it.

## 4. Automatic posting
How it works: you put a finished video in line with a time and a caption, watch it, and say yes. At that time the tool hands it to Instagram. Instagram only accepts a web address, not a file, so your computer opens a temporary link to that one video under a random name nobody can guess, for the few minutes Instagram needs, and then closes it. The link runs through Cloudflare's free tunnel service, or through another free one, Pinggy, when Cloudflare does not answer. So the video passes through one of those two companies before it is public.

1. Claude, on a Mac with Homebrew (brew.sh): `brew install ffmpeg cloudflared`. Ask first. ffmpeg checks the file, cloudflared makes the link. No account needed for either.
2. Publish the Meta app: in the App Dashboard, the Publish page. OB's app was already published when he started posting, so posting from an unpublished one has not been tried. Meta asks for a web link to a privacy policy. A Google Doc anyone with the link can read worked for OB. Claude can draft it: it says the app reads your own account's numbers, posts your own content, and sells or shares nothing. The owner reads it, shares it and presses Publish.
3. Check that the key can post: `post.py quota`.
4. First test, with a real video you would be happy to have up, as a trial. Set the time about 10 minutes from now:

   ```bash
   python3 ~/.claude/skills/ig-growth/scripts/post.py add VIDEO.mp4 --at "YYYY-MM-DD HH:MM" --caption-file caption.txt --trial
   ```

   Then `post.py queue`, watch the copy it names, say yes, and `post.py approve P1 --said "your words"`.
5. The schedule is not on yet, so when that time has come, Claude runs `post.py run`. Look at your profile's trial reels. Once part 5 is done, this happens by itself.

A video that was up before, in any version, is added with `--copy-of CODE`, where CODE is the last part of that post's link. That is how the repost rules get checked. Without it the tool takes the video for a new one.

What the tool will not do: post without your yes, post a file, caption or time that changed after your yes, post a video marked as a repost that has not earned it, put two feed posts closer than 20 minutes, post within 30 minutes of one you put up by hand, or send the same upload twice when an answer gets lost.

What the API cannot do, so do these by hand in the app: add Instagram's own music (put the sound in the video first), and move a trial reel to your followers (a tap in the app). It has not been checked for AI labels or paid partnership labels, so post those by hand too.

Files: MP4 or MOV, H.264 or HEVC with AAC sound, 3 seconds to 15 minutes, 300 MB at most, 9:16 for reels. A carousel is a folder with `01.jpg`, `02.jpg` and so on, 2 to 10 pictures. OB's account may post 50 times in 24 hours through the API (read December 23, 2026). `quota` shows yours.

## 5. The schedule (Mac)
1. Claude: `post.py schedule show` prints exactly what it would add. Explain it, and ask.
2. `post.py schedule on` starts two small jobs: at 6:00 the numbers are pulled and scored, and every 10 minutes the poster looks for an approved post that is due. `post.py schedule off` removes both.
3. The computer has to be awake and online. System Settings > Battery (or Energy) > keep it from sleeping while plugged in. A post up to 3 hours late still goes out. After that it waits for a new time and says so.
4. Read `~/ig-growth/schedule.log` the first few days.

On Windows or Linux, `schedule show` prints the commands to put in Task Scheduler or cron. That has not been tried.

## 6. The first week
| Day | Do |
|---|---|
| 1 | Parts 1 and 2. Sort the reels into kinds, mark which were reposts and which were trials, first audit |
| 2 | Part 3 |
| 3 | Pick a pace you can keep. Film two or three from the ideas page |
| 4 | Part 4, with one trial reel |
| 5 | Part 5, with two days in line |
| 7 | Read the audit. Expect few answers yet: numbers settle after 3 days, and a kind needs 4 or more posts |

## 7. When something breaks
| What you see | What it is |
|---|---|
| "No key yet" | `token.txt` is missing or empty |
| "Instagram said no ... expired" or "cannot parse access token" | Make a new key (part 3, step 9). Copy all of it |
| "does not have permission" when posting | The publishing permission was added after the key was made. Make a new key |
| Tester invite is not there | Look in a browser, not the phone app, signed in to the right account |
| Numbers look a day old | Instagram's own delay. It can be up to two days |
| "no link to this computer worked" | The free link service is down or the wifi blocks it. It tries again every 10 minutes, four times |
| A post is `failed` | `post.py queue` says why. `move` gives it a new time, and it needs a new yes |
| "may be public" | Look at your profile first. Never add it again before you looked |
| No API menu like the one described | Meta changed it. Use part 2 meanwhile and look up "Instagram API with Instagram Login" in Meta's documentation |
