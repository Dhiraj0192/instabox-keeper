# instabox-keeper

Keeps an Instabox free-plan sandbox awake from GitHub's servers, independent of any laptop.

Every 5 minutes the workflow runs `keeper.py`:

- `exec true` in the sandbox — counts as "use", so the 30-minute idle pause never fires and the free-plan run limit grows (120 → 240 → 360 → 480 minutes).
- At 420 minutes of run time it pauses then resumes the machine. That ends the run with no cooldown owed and restarts the 120-minute run clock, so the free-plan cooldown ladder never starts.
- A machine paused or stopped by hand is left alone.

Secrets: `INSTABOX_API_KEY` (repo secret). No key lives in this repository.
