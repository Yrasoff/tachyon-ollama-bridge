"""Interactive provisioning. No password is passed to the application."""

from core import KEY, SSH, DEFAULT, DATA, validate, ssh_args
import subprocess, json

cfg = DEFAULT.copy()
if (DATA / "settings.json").exists():
    cfg.update(json.loads((DATA / "settings.json").read_text(encoding="utf-8")))
validate(cfg)
target = "root@" + cfg["router"]
print("Install a dedicated ED25519 public key on", target)
print("For OpenWrt Dropbear. Enables SSH forwarding. No password is stored by Bridge.")
print("If the old tunnel still runs, close it before starting automatic SSH.")
if input("Type YES to continue: ") != "YES":
    raise SystemExit("Cancelled")
KEY.parent.mkdir(exist_ok=True, parents=True)
pub = KEY.with_suffix(".pub")
if not KEY.exists():
    if pub.exists():
        raise SystemExit("Existing .pub file without private key. Check .ssh folder.")
    print(
        "Use a passphrase with ssh-agent, or an empty passphrase only on a trusted PC."
    )
    subprocess.run(
        ["ssh-keygen", "-t", "ed25519", "-f", str(KEY), "-C", "tachyon-bridge-v03"],
        check=True,
    )
parts = pub.read_text(encoding="ascii").split()
import re

if parts[0] != "ssh-ed25519" or not re.fullmatch("[A-Za-z0-9+/=]+", parts[1]):
    raise SystemExit("Invalid public key")
forced = ssh_args(cfg["router"], "")[-1]
line = (
    'command="'
    + forced
    + '",no-pty,no-agent-forwarding,no-X11-forwarding ssh-ed25519 '
    + parts[1]
    + " tachyon-bridge-v03"
)
cmd = (
    """set -e
test -d /etc/dropbear || exit 10
umask 077
f=/etc/dropbear/authorized_keys
IFS= read -r line
if [ -f "$f" ] && grep -qF '"""
    + parts[1]
    + """' "$f"; then echo 'Key already present'; exit 0; fi
printf '\\n%s\\n' "$line" >> "$f"
echo 'Public key added'
"""
)
subprocess.run(
    [SSH, "-T", target, cmd], input=(line + "\n").encode("ascii"), check=True
)
print(
    "Enable automatic SSH in Bridge. With a passphrase, add the key to ssh-agent first."
)
