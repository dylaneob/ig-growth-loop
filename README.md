# Instagram growth loop

The system OB uses to run and grow his Instagram with Claude, cleaned up so any account can use it. It reads your own numbers, shows which videos turn viewers into followers, decides which old videos have earned another run, puts posts you approved up on time, and learns from the result every day.

It is a skill (instructions Claude follows) plus two small programs. Nothing to buy. It never posts anything you did not say yes to.

## Start here

You need the Claude desktop app (Code tab) or Claude Code in a terminal. Open a new session and paste this:

> Clone https://github.com/dylaneob/ig-growth-loop into `~/ig-growth-loop` and copy its folder `skills/ig-growth` to `~/.claude/skills/ig-growth`. Then read `~/.claude/skills/ig-growth/SKILL.md` and `references/setup.md`, and set me up one step at a time. Do everything you can yourself, tell me exactly what to click for the rest, and wait for me after each step.

Got this as a zip instead? Unzip it, tell Claude where the folder is, and use the same words from "copy its folder" on.

After that, talk to it normally: "audit my Instagram", "what should I post", "what can go out again", "queue this for tomorrow at 9", "how is today doing".

## What only you can do

Claude does the rest. The full walkthrough is in [setup.md](skills/ig-growth/references/setup.md).

| Step | Time (a guess) | Needed for |
|---|---|---|
| 1. Switch Instagram to a professional account (free) | 2 min | everything |
| 2. Answer Claude's questions about your account, once | 10 min | everything |
| 3. Download your numbers from Meta Business Suite | 5 min | the first audit |
| 4. Make a free Meta developer app and create a key. For posting: also share a short privacy policy (Claude drafts it) and press Publish on the app | 30 to 40 min | daily numbers on their own, and automatic posting |
| 5. Let Claude install two free tools (ffmpeg, cloudflared) | 5 min | automatic posting |
| 6. Film, watch each post before it goes out, and say yes | daily | growth |

Steps 1 to 3 are enough to get your first audit today. Do 4 and 5 when you want it to run by itself.

## What is in here

| File | What it is |
|---|---|
| `skills/ig-growth/SKILL.md` | The routine Claude follows |
| `skills/ig-growth/references/setup.md` | Every setup step: account, numbers, the API, automatic posting, the schedule |
| `skills/ig-growth/references/posting.md` | How to post: the feed, trial reels, reposts, spacing, what to look at first |
| `skills/ig-growth/references/ideas-and-scripts.md` | Where ideas come from, and how to write a script that holds |
| `skills/ig-growth/references/what-we-saw.md` | What OB's numbers showed, with counts and what is still unproven |
| `skills/ig-growth/PROFILE.template.md` | The questions about your account |
| `skills/ig-growth/scripts/ig.py` | Reads your numbers and does the counting |
| `skills/ig-growth/scripts/post.py` | Puts approved posts up at their time |
| `tests/test_kit.py` | Runs everything against a pretend Instagram |

## Honest limits

- The thresholds come from one coaching account. They are starting points. The tool moves the repost bar with your own results.
- No tool makes a weak video grow. In OB's best stretch, three videos brought about half of the followers Instagram credited to that stretch's reels. This helps you find those and make more of them.
- Automatic posting needs your computer awake and online. It is built for a Mac. The numbers side has no Mac-only parts, but it has not been tried on Windows.
- Your key and your numbers stay on your computer, in `~/ig-growth`. Never paste the key into a chat.
