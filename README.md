# The Setup Checklist: Shorts cross-posting

Posts each Short to **TikTok, Instagram Reels and Facebook Reels** through Buffer, with no manual uploads.

## How it works
1. Finished Shorts live in `shorts/<episode>/short_N.mp4`.
2. `schedule.json` lists each post: file, caption, title, due time.
3. On every push (and once a day), the GitHub Action:
   - publishes `shorts/` to GitHub Pages, so each video has a public URL Buffer can fetch
   - runs `post.py`, which schedules every post due in the next 8 days on all three channels
   - records what it scheduled in `posted.json`, so nothing is posted twice

Buffer's free plan holds at most 10 queued posts per channel, which is why posts are queued in a rolling 8-day window and topped up daily.

## Adding a new episode
Copy the Shorts into `shorts/epNN/`, add entries to `schedule.json`, and push. That's it.

## Settings
- Repo secret `BUFFER_API_KEY`: personal key from Buffer, Settings → API
- Pages source: GitHub Actions
- TikTok and Instagram posts carry the AI-generated label (synthetic narration voice)
