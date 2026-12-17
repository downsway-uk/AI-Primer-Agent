# SysAdmin - Linux Targets

Template workspace for remote diagnostics and repair of Linux servers, workstations, and SBCs (Manjaro, Debian/Ubuntu, Proxmox, Raspberry Pi, Jetson) over OpenSSH + Bash.

## Target Quick Reference (On Linux Target)
- Turn SSH ON  : `sudo systemctl start ssh` (or `sshd` on Arch/Manjaro/RHEL)
- Turn SSH OFF : `sudo systemctl stop ssh` (or `sshd`)
- Key file     : `~/.ssh/authorized_keys` (`chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys`)