# vibe
**So vibe is a proactive discipline inducer as well as tracker for your Linux desktop**

The main goal of the project is to let you control your distrations and increase your attention span by using music,visual themes and security measures to break the dopamine cycle.

**==REQUIREMENTS==**

Linux Mint 21+ with the Cinnamon desktop on X11 (the Linux port is in progress on the `linux-port` branch)

Python 3.11 or newer

No admin/root rights needed

**--First Launch--**

```bash
sudo apt install python3-venv python3-gi gir1.2-webkit2-4.1 python3-dbus
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m vibe --dry-run   # try it without changing your desktop
.venv/bin/python -m vibe             # normal run
```

Settings are saved in `~/.config/vibe`, history in `~/.local/share/vibe`, and the log in `~/.local/state/vibe/vibe.log`.

**//FEATURES\\**
1.You can choose music that plays based on the preset moods based on the music files present in the folder.

2.Apps get blocked and terminated forcing you to stay focuesed to your tasks the apps that get blocked can be changed in the guardian app

3.Binural audio is used to stimulate the brain into staying in the preset mood and also relax it

4.The guardian screen has a special feature that breaks the dopamine cycle check it out and see how it feels like.

more features coming soon in the next release....

**{CREDITS}**
The wallpapers are from the website pexels.com
