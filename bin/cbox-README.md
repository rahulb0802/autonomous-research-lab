# cbox: run heavy jobs on compute-box

`compute-box` is a 32 vCPU / 128 GB VM (Standard_F32as_v7) with no public IP, shared by all four
competitions. It sits **deallocated** (not billing) until a job needs it. `cbox` lives on agent-box at
`~/bin/cbox` and drives the box over the private network (`ssh compute-box` -> 10.40.1.10).

## Commands

| Command | What it does |
|---|---|
| `cbox run <comp> <job_dir> --cores N [--name NAME]` | Start the box if needed, rsync `<job_dir>` to `~/jobs/<comp>/<job_id>/` on the box (a snapshot taken now), and run its `run.sh` pinned to N cores in tmux session `job_<job_id>`. If N cores aren't free, the job is **queued** and starts automatically when they are. Prints the `job_id`. Default N is 16. |
| `cbox status` | Power state, cores in use, each competition's usage vs its 16-core share, running jobs (with their CPUs), and the queue. |
| `cbox list` | All jobs across competitions and their states. |
| `cbox logs <job_id> [-f] [-n N]` | Tail the job's `job.log` (`-f` follows). If the box is off, shows the fetched copy. |
| `cbox fetch <job_id>` | rsync the job's `results/` (and `job.log`) into `~/comps/<comp>/results/<job_id>/`. |
| `cbox cancel <job_id>` | Stop a running or queued job and free its cores (fetches what it has first). Only for your own competition's jobs. |
| `cbox start` | Start the box, wait for SSH, then launch queued jobs and **resume evicted/interrupted jobs** from their checkpoints. |
| `cbox stop` | Fetch results, then **deallocate** (never plain "stop": an allocated VM still bills). Refuses while any job is running or queued. |
| `cbox stop --force` | **Rahul only** (refuses unless `CBOX_ALLOW_FORCE=1` is set). Interrupts all running jobs (marked `interrupted`; they resume on next `cbox start`), holds the queue, and deallocates. Agents must never use it. |

`<comp>` is one of `quantum`, `santa`, `squares`, `bdb`.

Job states: `queued` -> `running` -> `done` | `failed` | `cancelled`; `running` -> `evicted` (box was
evicted / lost the session) or `interrupted` (`cbox stop --force`) -> `running` again on resume.

## Cores and the queue

- Each job reserves N cores and is pinned to exactly those CPUs (`taskset`). Inside the job,
  `CBOX_CORES`, `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `NUMBA_NUM_THREADS`,
  `POLARS_MAX_THREADS` and `RAYON_NUM_THREADS` are set to N. Size worker pools from `$CBOX_CORES`
  (`nproc` also reports N); never from the machine's total CPU count.
- **Fair share.** Each active competition (bdb, squares) is guaranteed 16 cores (32 / 2) whenever it has work waiting.
  - A competition below its 16 gets cores reserved for its next job, so borrowers can't take them.
  - Idle, unreserved cores can be **borrowed** by competitions already at or over their share.
  - Running jobs are never killed: a borrower simply gets no new cores until it's back under its share.
  - Priority **quantum > santa > bdb > squares** only breaks ties (among competitions under their share,
    and among borrowers).
  - Within one competition: resumed (evicted/interrupted) jobs first, then first come, first served.
  - **Backfill:** if the job first in line doesn't fit, a competition under its 16-core share may use idle
    cores for a job that fits within its remaining share. Competitions already over their share don't backfill.
- Ask for what the job can actually use. Up to 16 cores is always guaranteed eventually; bigger
  jobs rely on other competitions leaving cores idle, so they may wait when the box is busy.
- Queued jobs start on the next `cbox` command or watchdog run (within 10 minutes) after cores free up.

## Job contract

- A job is a directory with an executable `run.sh`.
- The job writes results to `results/` and a checkpoint to `checkpoint/` **at least every 10 minutes**.
- On start, a job **must resume from `checkpoint/` if it exists**. Spot boxes can be evicted at any time.
- The job writes `results/DONE` when it finishes.

Notes:
- `run.sh` runs from the job directory with `~/comps/.venv` activated. stdout/stderr go to `job.log`.
  `CBOX_JOB_ID`, `CBOX_COMP` and `CBOX_CORES` are set.
- Write checkpoints atomically (write to a temp file, then `mv`), so an eviction mid-write never
  leaves a corrupt checkpoint.
- On resume, the same remote directory is reused (the OS disk survives deallocation and eviction).
  A resumed job may get different CPUs (same count).
- A `run.sh` that exits non-zero without writing `results/DONE` is marked `failed`.

A full working example (checkpoint + resume) is in `~/bin/cbox-example-job/`. Minimal `run.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail
mkdir -p results checkpoint
python solve.py --workers "$CBOX_CORES" --checkpoint-dir checkpoint --out results
touch results/DONE
```

## Watchdog and eviction

- `cbox-watchdog.timer` (systemd, every 10 min) runs `cbox watchdog`:
  - launches queued jobs when cores are free;
  - if the box is running with no running or queued jobs for 20 minutes, fetches all results and
    deallocates it; if it's running but unreachable over SSH for 30 minutes, deallocates it too;
  - if the box is off but jobs are evicted or queued, starts it and resumes them (it does **not**
    restart jobs Rahul interrupted with `stop --force`).
- On eviction, Azure deallocates the box. The next `cbox` command or watchdog run marks the running
  jobs `evicted`, and they resume from `checkpoint/` when the box is back.
- Every action is logged to `~/comps/cbox.log`.

## Daily compute cap

The box may be allocated at most **12 hours per Central day** (resets at midnight Central). After 11 hours no
new jobs launch. At 12 hours the watchdog fetches results, pauses running jobs and deallocates the box. Paused
jobs show as `evicted` and resume from `checkpoint/` after midnight. Jobs submitted while capped stay queued.
`cbox status` shows hours used. Plan around it: checkpoint properly, and prefer the jobs most worth the hours.

## Shared box etiquette

Check `cbox status` before launching big jobs. Run `cbox stop` when **your** jobs are done; it refuses
if others are still running or queued, which is the point; the watchdog deallocates once idle.
Never run work on compute-box outside `cbox run` (no ad-hoc ssh jobs): cbox and the watchdog can only
see jobs it launched, so anything else can be killed by a deallocate.
