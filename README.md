# Autonomous Research Lab

**Claude Code agents that do machine learning research around the clock.** They read the literature, design experiments, run them on a shared Azure compute box, judge the results and report to you on Slack. You steer; they do the work.

[![Claude Code](https://img.shields.io/badge/agents-Claude%20Code-d97757)](https://docs.claude.com/en/docs/claude-code)
[![Azure](https://img.shields.io/badge/infra-Azure%20%2B%20Bicep-0078d4)](azure/main.bicep)
[![Tests](https://img.shields.io/badge/tests-8%20passing-2ea44f)](tests/test_scheduler.py)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

## Results

Run on up to four Kaggle competitions at once, from Nov 21 to Dec 8, 2026:

| | |
|---|---|
| **Rank 32 of 2,901** | in a Kaggle optimization competition (top 2%), reached by agents |
| **881** experiments | designed, run and logged by agents in that competition alone, over 1,476 commits |
| **357** compute jobs | about 2,200 core-hours, scheduled across competitions without a human |
| **12 h/day** compute cap | the 32-core box only bills while jobs run, and shuts itself down when idle |

## How it works

```mermaid
flowchart LR
    you(["You<br/>Slack · Remote Control"]) <-->|digest · alerts · steering| orch

    subgraph agent["agent-box (always on)"]
        orch["Orchestrator<br/>one per project, /loop"]
        orch --> exp["Experimenters<br/>Opus · own git worktree"]
        orch --> res["Researchers<br/>Sonnet · web + papers"]
        orch --> ana["Analysts<br/>Sonnet · score results"]
        orch --> ver["Verifier<br/>Opus · checks submissions"]
        exp -->|cbox run| sched["cbox scheduler"]
    end

    sched -->|start · ssh · fetch · deallocate| compute["compute-box<br/>32 vCPU, on demand"]
```

Each project gets an **orchestrator**: a long-running Claude Code session that keeps an experiment log and an idea backlog, and never does heavy work itself. Every loop it collects finished jobs, has an analyst score them, merges what helped, and keeps three experimenters busy, one of them always on a high-risk idea. Before anything is submitted, an independent verifier must return PASS.

Experiments run as plain job directories on a separate compute box, managed by **`cbox`**:

```bash
cbox run squares ./jobs/wide-census --cores 16 --name wide-census   # queue a job, returns its id
cbox status                                                          # box state, cores, cap, queue
cbox logs squares-20261208-143319-ys40 -f                            # follow a running job
cbox fetch squares-20261208-143319-ys40                              # pull results/ back
```

A job is a folder with an executable `run.sh` that sizes itself from `$CBOX_CORES`, writes to `results/`, checkpoints to `checkpoint/` every 10 minutes, and resumes from it on restart. See [`bin/cbox-README.md`](bin/cbox-README.md).

## Design highlights

- **Fair-share scheduling.** Each project is guaranteed an equal slice of the box and can borrow idle cores. Cores are reserved for any project below its share, so borrowers can't starve it, and running jobs are never preempted.
- **Cost control.** The compute box starts on demand, deallocates after 20 idle minutes, and stops for the day at a daily cap, with a one-hour drain before it. Temporary extensions are a one-line config change.
- **Fault tolerance.** Jobs checkpoint and resume, so they survive Spot evictions and the daily pause. After Azure once moved the agent box off failing hardware, a systemd unit now resumes the orchestrator after any reboot, with its conversation intact.
- **Long-running agents.** Orchestrators run for weeks. `agent-compact` watches each session's context and compacts it past 400k tokens, only when the prompt is idle.
- **Least privilege.** No public IPs and no inbound ports: you reach the agent box over Tailscale. Its managed identity can start and stop the compute box and nothing else. Secrets never enter this repo, and `infra-sync` refuses to commit anything that looks like a token.
- **Human in the loop.** A daily Slack digest written by Claude, urgent alerts capped at 5 a day, and `tell-agent` to steer any orchestrator mid-run. Agents never pick final submissions, accept rules or make anything public.

## Repository

| Path | What's in it |
|---|---|
| [`bin/`](bin) | `cbox` scheduler, `start-agents`, `tell-agent`, `agent-compact`, Slack digest and alerts |
| [`claude/`](claude) | Subagent definitions, the orchestrator `/loop` prompt, Claude Code settings |
| [`comps/CLAUDE.md`](comps/CLAUDE.md) | The rulebook every agent follows: phases, experiment discipline, git, reporting |
| [`slack/`](slack) | Socket Mode bot that routes your Slack replies to the right agent |
| [`systemd/`](systemd) | Timers for the scheduler watchdog, compaction, digest, data refresh and autostart |
| [`azure/main.bicep`](azure/main.bicep) | Both VMs, private network, locked-down NSG and the scoped role assignment |
| [`tests/`](tests) | Scheduler and compute-cap tests |

## Getting started

```bash
az group create -n rg-research-lab -l northcentralus
az deployment group create -g rg-research-lab -f azure/main.bicep \
  -p sshPublicKey="$(cat ~/.ssh/id_ed25519.pub)" tailscaleAuthKey=<one-time key>
```

Then install the scripts and timers on the agent box and start an orchestrator with `start-agents <project>`. The full walkthrough is in [docs/setup.md](docs/setup.md).

Run the tests with `python3 tests/test_scheduler.py`. They need no Azure access.

## License

[MIT](LICENSE)
