# Setup

How to build the lab from scratch. Expect about an hour, most of it waiting on Azure.

## 1. Deploy the infrastructure

```bash
az group create -n rg-research-lab -l northcentralus
az deployment group create -g rg-research-lab -f azure/main.bicep \
  -p sshPublicKey="$(cat ~/.ssh/id_ed25519.pub)" tailscaleAuthKey=<one-time key>
```

Parameters: `agentVmSize` (default `Standard_D8as_v7`), `computeVmSize` (default `Standard_F32as_v7`) and `computeSpot` (default `false`; Spot needs Spot vCPU quota in your region). The compute box gets the private IP `10.40.1.10`.

Deallocate the compute box right after the deployment. `cbox` starts it when a job needs it:

```bash
az vm deallocate -g rg-research-lab -n compute-box --no-wait
```

## 2. Prepare the agent box

SSH in over Tailscale, then:

1. Install Claude Code, git, tmux, Python 3, rsync and the Azure CLI. Log in to Claude Code.
2. Run `az login --identity` once to confirm the managed identity works.
3. Put the subscription id in `~/.config/cbox/subscription` (or set `CBOX_SUB`). Point `CBOX_RG` and `CBOX_VM` at your resource group and VM if you renamed them.
4. Add a `compute-box` host alias in `~/.ssh/config` for `10.40.1.10`, and install the agent box's SSH key on the compute box.

## 3. Install this repo

```bash
cp bin/* ~/bin/ && chmod +x ~/bin/*
mkdir -p ~/.claude/agents && cp claude/agents/*.md ~/.claude/agents/ && cp claude/loop.md claude/settings.json ~/.claude/
mkdir -p ~/comps && cp comps/CLAUDE.md ~/comps/
sudo cp systemd/* /etc/systemd/system/ && sudo systemctl daemon-reload
sudo systemctl enable --now cbox-watchdog.timer agent-compact.timer comps-digest.timer
```

The unit files assume the user `rahul` and paths under `/home/rahul`. Change them to your own.

## 4. Slack (optional)

Create a Slack app with Socket Mode on. Put its tokens in `~/.config/comps-notify/` (`slack_bot_token`, `slack_app_token`, `slack_webhook`, and your user id in `owner_id`), create a virtualenv at `~/.local/share/comps-slack/venv` with `slack_bolt`, copy `slack/*.py` next to it, and enable `comps-slack-bot.service`.

## 5. Start a project

```bash
git init ~/comps/<project>
start-agents <project>              # opens the orchestrator in tmux with Remote Control
kickoff-agent <project> <url>       # sends the kickoff prompt and starts /loop
```

To bring an orchestrator back after a reboot automatically, copy `systemd/squares-autostart.service`, change the project name, and enable it.

## Keeping this repo current

The live files on the agent box are the source of truth. After changing one, run `infra-sync --push` to copy everything here, scan it for secrets, commit and push.
