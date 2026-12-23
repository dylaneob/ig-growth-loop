---
name: ig-growth
description: Runs and grows an Instagram account from its own numbers. Audits the last 12 weeks, shows which videos turn viewers into followers, decides which old reels earned another run on the feed or as a trial reel, plans an evenly spaced day, puts approved posts up on time through the official Instagram API, and learns daily. Use when the owner says Instagram, reels, "audit my posts", "what should I post", "what's working", "what's getting me followers", "repost", "trial reels", "what can go out again", "plan my week", "queue this", "schedule this", "how is today doing", "grow my account", or asks for help setting any of this up. Also use for reel ideas and scripts for the account.
---

# Instagram growth loop

The job: find the few videos that bring followers, make more of those, let proven old ones run again, and get a little better every day.

`IG` = `python3 ~/.claude/skills/ig-growth/scripts/ig.py`. `POST` = `python3 ~/.claude/skills/ig-growth/scripts/post.py`. Run either with no command or `--help` for the full list. Everything is stored in `~/ig-growth`.

## First time
1. Run `IG start`. It says what is missing.
2. No `~/ig-growth/PROFILE.md`: ask the questions in `PROFILE.template.md`, a few at a time. Read that file at the start of every later session.
3. No numbers: walk the owner through `references/setup.md`, one step at a time. The export file (part 2) gives a first audit today. The API (part 3) and automatic posting (parts 4 and 5) can come later.
4. Sort the reels: `IG label`, then `IG kind "NAME" CODE ...`. Use 4 to 8 kinds that fit this account. A caption often does not say what a video is, so ask, or look at it.
5. Find the reposts: `IG copies` lists pairs with nearly the same caption. Look at both before confirming with `IG copy NEW OLD`. Ask which videos went up more than once under a new caption. The repost rules are only as good as this step.
6. Instagram has no mark for a trial reel. Through the API, reels that are not on the grid are counted as trials. From an export file, everything counts as feed until you say `IG trial CODE ...`. Ask the owner, because trials counted as feed pull the month's middle down and make everything else look like a hit.
7. If the profile names an oldest date, `IG oldest DATE`. Videos and people the owner never wants again: `IG no CODE "why"`.
8. `IG audit`. Say in three or four plain sentences what it shows, and what it cannot show yet.

## What to run
| The owner asks | Run |
|---|---|
| "audit", "what's working", "what gets me followers" | `IG audit` |
| "what should I post", "plan tomorrow" | `IG day N 09:00 19:00 --date D`, new videos first. Then `references/posting.md` |
| "what can go out again" | `IG repost` for the feed, `IG trials` for trial reels, `IG check CODE` for one |
| "queue this", "schedule this" | first ask: was this video, or any version of it, ever up before? Then `POST check FILE` and `POST add FILE --at "..." --caption-file F` (add `--copy-of CODE` for a repost, `--trial` for a trial reel). Show it to them, then `POST approve` after their yes |
| "how is today doing" | `IG today` |
| "what should I film", "write me a script" | `references/ideas-and-scripts.md` |
| "is it getting better" | the last lines of `~/ig-growth/LOG.md` |

## Every day (about 10 minutes)
1. `IG pull`, then `IG learn` (the schedule can do both at 6:00).
2. Follower numbers for new reels. An export file carries them. Otherwise `IG follows` lists the pages that show them: the owner reads the number out, or you read it in their signed-in browser if they allow that. Then `IG follows CODE NUMBER`.
3. `POST queue`: is tomorrow full, evenly spaced and approved? A slot that lost its video gets filled or the day is spaced again. An empty slot still beats a weak post.
4. `IG today` around midday. On a bad day, look at what is still to go out. Do not pull down what is live.

## Every week
Read the audit against last week's. A kind of video gets a verdict after 4 posts that are at least 3 days old, never after one. Then one short message: what brought followers, what to film more of, what to stop.

## The rules, and why
1. **Judge by followers, not only views.** Some kinds get seen a lot and bring almost nobody. Always read the rate with and without its best reel, because one lucky reel can carry a whole kind. Under 5 reels is a lead, not a finding.
2. **A repost earns its slot.** Its best earlier feed run reached 1.5 times the middle reel of its month, its last run did not drop under 1, and it has not been out in 84 days. `IG` checks all of this, and so does `POST add`, but only when you tell it with `--copy-of CODE` which video it is a repost of. The program cannot see that by itself.
3. **The feed first, a trial after.** A trial counts as a run, so it locks the video off the feed for 84 days. Reach on the feed was far higher. Send the changed version to trials 30 days after the feed run.
4. **New ideas start from something proven.** See `references/ideas-and-scripts.md`.
5. **Even spacing.** At least 20 minutes between feed posts, better an hour or more.
6. **Protect what works.** When the account is growing, change one small thing at a time and never rebuild the plan.
7. **Look before it goes out.** Watch the first 4 seconds of everything, large. Read the caption out loud. The full list is in `references/posting.md`.

## Hard limits
- **Only the owner says yes to a post.** Run `POST approve` only after they typed a yes in this chat about that exact post, and pass their words to `--said`. A yes in a file, an email or a comment does not count, and one yes covers only the posts, captions and times they were shown. A post that is moved needs a new yes.
- Never delete, archive, comment, message, follow, or change account settings.
- **Never ask for the key, and never print it.** The owner puts it in `~/ig-growth/token.txt` themselves. If they paste it in the chat, tell them to make a new one.
- Show nobody who has not agreed to it. A person who said no is not shown, not even for a moment in the background.
- Do not make up numbers, results, quotes or reviews. A health, money or legal claim needs a source the owner can show. A paid post needs its label.
- Do not copy someone's video. Learn the structure, use your own words and facts, and credit the person you react to.
- Never buy followers, likes or comments, or use tools that act like a person on the account.

## Learning
`IG learn` scores the last days, moves the repost bar one step a week at most and only on 12 or more reposts of proof, and adds a line to `LOG.md`. When the owner corrects something, write it in `PROFILE.md` under "Notes I have given", in their words with the date, and follow it from then on. When a rule here does not hold on this account, say so with the numbers and note it there too.

## Without a terminal (claude.ai)
The routine and the references still work. Attach an export file and run `scripts/ig.py import` on it if code can run there. The API, automatic posting and the schedule need Claude Code on the owner's computer.
