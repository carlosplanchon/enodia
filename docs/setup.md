# Setting up the machine

Five things about the laptop have to be settled before an outing, and `enodia --preflight`
tells you whether they are, and under `Next steps` the commands to put right what it can. This page
is what is behind them. Everything here is shown for Arch Linux with systemd. The lid, the radio and
the voice usually need nothing. The button usually does. The clock needs a network once, before you
leave it behind.

## Having Enodia run the commands

On its own the preflight runs none of them. With `--fix` it asks about each thing and runs what you
say yes to:

```bash
enodia --preflight --fix
```

The commands are on the screen before the question, and what runs is what they say. Only `y` or
`yes` is a yes: Enter leaves that thing as it is and goes on to the next. `sudo` asks for your
password as it always does, and Enodia never sees it. After that every check is made again.

| What it asks about | How long it lasts |
|---|---|
| a Wi-Fi radio that is switched off | until you switch it off again |
| [the headset's button](#reading-the-headset-button) | until the laptop restarts |
| [the lid](#the-lid), where systemd does not let Enodia see to it | until the laptop restarts |
| [the clock](#the-clock) | for good: the laptop keeps it right from then on |
| [iwd in developer mode](#a-daemon-that-can-be-told-which-channels-to-sweep) | until the laptop restarts |

iwd comes last, because starting it again drops the connection. Over SSH it is not asked about.

`--fix` installs nothing and puts you in no group. Those stay on the laptop, so they are shown for
you to type. And it never offers to let you read the keyboard.

## The lid

Closing the lid suspends the laptop on any default systemd setup, and Enodia with it. So Enodia
keeps the laptop awake for as long as a walk goes on, or `--locate --watch`, and there is nothing
to set up. systemd has an [inhibitor lock](https://systemd.io/INHIBITOR_LOCKS/) for exactly this.
It asks for no password, it changes nothing on the machine, and it is gone when Enodia ends, even
one that is killed, so the lid goes back to doing what it did. Meanwhile `systemd-inhibit --list`
has it under Enodia's name.

The preflight's `lid` line tries it the way the walk will, and says `OK` when systemd agrees. It
agrees for whoever is at the laptop, **and not over SSH**. There the line goes by what logind was
told to do about the lid, and says `FAIL` when that ends the walk. Starting the walk at the laptop
itself settles it.

To start one over SSH and shut the lid afterwards, logind has to be told to leave the lid alone.
What the preflight proposes, and `--fix` asks about, is the drop-in below in
`/run/systemd/logind.conf.d`, which is emptied when the laptop restarts. In `/etc` it is for good,
and survives package updates where editing `/etc/systemd/logind.conf` might not:

```bash
sudo mkdir -p /etc/systemd/logind.conf.d
sudo tee /etc/systemd/logind.conf.d/lid.conf <<'EOF'
[Login]
HandleLidSwitch=ignore
EOF
sudo systemctl kill -s HUP systemd-logind      # logind rereads its configuration, no restart
```

With `ignore`, closing the lid does nothing, on battery or plugged in, and not only for Enodia:
the laptop stays on inside any bag. That is the trade, and it is why Enodia does without it where
it can.

Two things can still suspend a laptop that Enodia keeps awake:

- A desktop environment such as GNOME or KDE, on a systemd older than 257. It may take the lid over
  from logind and decide on its own, and there a lock does not count against the user who holds it,
  who is also the desktop's. The preflight's line says so when it is the case, and then the
  desktop's power settings are the ones that count. The same goes for a lid that logind was told to
  `ignore`.
- Another session on the screen. The lock counts for the lid while the session Enodia runs in is the
  one being shown, and not after switching to another user or to another console.

The test that settles it is the same in every case: with Enodia running, close the lid for a minute
and open it. If it does not say "The laptop slept for one minute", the lid is done.

## The Wi-Fi daemon

Enodia never touches the radio itself. It asks whichever daemon is running, iwd,
NetworkManager or wpa_supplicant, over D-Bus, and that daemon decides whether to answer. So
what has to be settled here is not a driver but a permission.

The preflight's `scan` line is the test, and it asks **every** interface the walk will use
rather than the first, since a second card that cannot scan is a warning about that card and
not a reason to stay home:

```bash
enodia --preflight
```

It says `FAIL` with the daemon's own error when the answer was refused. The usual cause is that
the user is not on the daemon's D-Bus policy, and the usual fix is a group: `wheel` or
`network`, depending on which one the distribution's policy files name.

```bash
sudo usermod -aG network "$USER"     # or wheel, whichever the policy names
```

The `-a` matters: without it, `-G` replaces your supplementary groups instead of adding one.
Group membership is read when a session starts: log out and back in.

A `scan` line saying the daemon scanned and found no networks is not a permission problem. That
is a quiet street, and it is reported as a warning rather than a failure for that reason.

A `scan` line saying the daemon has no such interface to scan with is not one either. The daemon
does not have the card: a name typed wrong after `-i`, as a rule, and then the `interfaces` line
says `no such Wi-Fi interface` and the next step names the ones the machine has. A card the
machine has and the daemon has not is one that another daemon runs, or none. Either way no walk
can scan with it, where it used to be reported as a quiet street.

Two neighbouring lines. `--no-fresh` reads the daemon's cached view instead of asking for a
scan, which is faster and can be days out of date, so it is not what an outing wants. And
`scan mac` reports whether the daemon randomises the address it scans with, which is about what
your laptop broadcasts rather than about what it hears. It asks which daemon answers for your cards
and reads what that one was told. iwd and NetworkManager both do it unless told not to. iwd does it
only while it is joined to no network, which on a walk is most of the time.

### A daemon that can be told which channels to sweep

By default each cycle asks for some channels rather than all of them (`--sweep busy`), on the
walk and with `--locate --watch`, and only two daemons can be told which: wpa_supplicant running
on its own, and iwd started in developer mode. NetworkManager cannot, nor iwd as it is usually
started, and either sweeps every channel whatever it is asked. The run notices that from what
the kernel says was swept and goes on sweeping every channel, every five seconds, which is the
walk of `--sweep all`, and it says so once on the screen if you asked for `--sweep busy`
yourself. `enodia --preflight` asks beforehand, and its `channels` line says for each card which
daemon answers for it and whether it can be told: a warning when it cannot, never a failure,
since the walk is then one at the pace of `--sweep all`.

Developer mode is iwd's `-E` flag, and a drop-in starts iwd with it. The empty `ExecStart=`
clears the line that starts iwd, and the next one is that line with the flag added:
`systemctl cat iwd` shows it, and on Arch it is `/usr/lib/iwd/iwd`.

```bash
sudo mkdir -p /run/systemd/system/iwd.service.d
sudo tee /run/systemd/system/iwd.service.d/developer.conf <<'EOF'
[Service]
ExecStart=
ExecStart=/usr/lib/iwd/iwd -E
EOF
sudo systemctl daemon-reload
sudo systemctl restart iwd     # drops the connection you are on
```

In `/run` it lasts until the laptop restarts, which is what the preflight proposes too, and what
`--fix` asks about. The same file in `/etc/systemd/system/iwd.service.d` is for good, and then the
laptop starts without Wi-Fi every time, for the reason below.

Do not do that over SSH on the same connection: iwd does not join a network by itself afterwards, and
there is no way back in but the laptop's own keyboard. `--fix` does not ask about it there.

The preflight's `channels` line then says that iwd in developer mode sweeps the channels it is
asked for.

Developer mode also has iwd join no network by itself, every time it starts and every time the
card is switched back on. For the walk that is just as well, since a scan asked for while iwd is
connecting is refused. At home, `iwctl debug wlan0 autoconnect on` turns joining back on until
the next of those. Restarting the laptop puts iwd back as it was, and so does deleting
`developer.conf`, then the same two `systemctl` commands. From `/etc`, only deleting it does.

## The voice

One engine is supported, **espeak-ng**, and the classic `espeak` binary is accepted in its
place. It is not required: without it, Enodia prints what it would have said and the walk is
otherwise unaffected. SVOX Pico used to be the other engine, and was dropped because nobody
maintains it any more.

```bash
enodia --voice espeak              # and treat a missing engine as a failure, not a warning
enodia --voice none                # print instead of speaking
```

The preflight's `voice` line **actually runs the engine** rather than looking for a binary: it
works out a word in each language the walk speaks, the one of `--lang` and the one of
`--ssid-lang`, without a sound. That says the engine works, and not that you will hear it. For
that, put the headphones on and ask for it aloud, at least before the first walk on a machine
and whenever the headphones change:

```bash
enodia --preflight --aloud         # "Testing English voice", "Testeando voz en español"
```

`WARN` means there is no engine, or that `--voice none` turned it off, and Enodia will print. `FAIL` means the engine asked for with `--voice espeak` is not
installed, that it could not be started, or that it ran and failed in one of those languages. The reason is the message, and
an espeak-ng that ran and failed explains itself above the report.

If it says `FAIL`, or passes and nothing is heard with `--aloud`, the engine is the place to start, outside
Enodia:

```bash
espeak-ng "preflight"              # does the engine itself speak?
espeak-ng -v es "preflight"        # in Spanish? Enodia asks it for es when told es-ES
```

## Reading the headset button

Reading `/dev/input` is what the button needs, and the devices there belong to `root` and the
`input` group, mode `crw-rw----`. The preflight names the headset it could not read, and proposes a
[udev](https://wiki.archlinux.org/title/Udev) rule that lets you read that one alone. `--fix` asks
and puts it there. This is the one for a headset called `JBL TUNE760NC (AVRCP)` and a user whose
number is 1000, in `/run/udev/rules.d/70-enodia-JBL-TUNE760NC-AVRCP.rules`:

```
ACTION!="remove", SUBSYSTEM=="input", KERNEL=="event*", ATTRS{name}=="JBL TUNE760NC (AVRCP)", ENV{ID_INPUT_KEYBOARD}!="1", RUN+="/usr/bin/setfacl -m u:1000:r $devnode"
```

A rule, and not a permission given once: a headset that is connected again is a new device, often
with another number, and what was allowed on the old one is gone with it. The rule lasts until the
laptop restarts. For good, run the same commands with `/etc/udev/rules.d` in place of
`/run/udev/rules.d`.

It never proposes the keyboard. A laptop's keyboard has a play key, so it is among the devices
found, and being let read it lets whatever you run read all that you type. The rule leaves out
whatever udev takes for a keyboard, even one that is called the same as the headset.

The preflight's `button` line says `WARN` when there is no headset's button or it cannot be read,
because a walk can do without one: the crossings go in the notebook by the spoken time, or come from
a GPS. It says `FAIL` only for a device you named with `--button /dev/input/eventN`.

A keyboard's play key does not count, even where you can read it. So with the headset left at home
the line says `no headset button, only keyboard keys`. A walk prints the same line as it starts, and
says "No headset button". Anything else with a play key passes for a headset: a remote control, or a
headphone jack that reports buttons, which is there even with nothing plugged in. The line gives the
name of each, so look for your headset's.

If the headset still cannot be read after that, two commands say why. udev runs `setfacl`, of the
`acl` package, which Arch always has:

```bash
getfacl /dev/input/event13         # is your user there, with an r? the number the preflight gives
journalctl -b -u systemd-udevd     # what udev could not do
```

### Joining the `input` group instead

The group is the wider way, and nothing here needs it:

```bash
sudo usermod -aG input "$USER"
```

Being in `input` means being able to read every input device, the keyboard included, from any
process that runs as you. It is the usual arrangement on Arch and what `evtest` needs anyway,
but it is a real widening.

The `-a` matters here too. Without it, `-G` replaces your supplementary groups and you lose
`wheel`. Group membership is read when a session starts, so log out and back in, or reboot.
Opening a new terminal is not enough. To try it right away in one shell, `newgrp input` starts a
shell that already has the group.

If the button still cannot be read, three commands say why:

```bash
id                          # does this session have the group? look for "input"
getent group input          # are you in the group at all? your user should be listed
ls -l /dev/input/event3     # is the device readable by the group? "root input", "crw-rw----"
```

If `getent` lists you and `id` does not, the session predates the `usermod`: log out and back
in. If `getent` does not list you, the `usermod` did not run for this user. If the device is not
owned by the `input` group, the group cannot help, and the rule can.

### Which device is the headset

`enodia --button list` names them all without needing any permission, since it reads `/sys`.

The devices are read straight from `/dev/input`, with no library in between: the kernel's
`struct input_event` is a stable interface, and `/sys/class/input` says which devices have media
keys. Whether a 3.5 mm headset's button reaches the kernel at all depends on the sound codec
(many laptop jacks only detect the plug), while USB and Bluetooth headsets report their buttons
reliably. `evtest /dev/input/eventN` shows what a device actually sends, and is the way to find
out before an outing rather than after.

See also the [README](../README.md) for what the button does during a walk, and
[the CLI reference](cli.md) for `--button`.

## A GPS, if you walk with one

Enodia needs none. If [asterpipe](https://github.com/carlosplanchon/asterpipe) is bringing in a
phone's, the preflight's `gps` line asks it how it is doing, with `asterpipe status`:

- `OK` when positions are coming in and being logged, with the error of the last one and the file.
- `WARN` when asterpipe was started without `--log`. The positions arrive, nothing keeps them, and
  there would be no `gps.jsonl` to give `--notebook-from-gps` or `--gps` afterwards.
- `WARN` when there is no position, or the last is more than 15 seconds old. Indoors that is
  ordinary: look again outside, with `asterpipe status`.
- `OK`, `not in use`, when asterpipe is not running. A GPS log written by something else is not
  seen here.

It is how things are at that moment, and no promise about the rest of the walk.

## The clock

The laptop's clock dates every scan and every mark. NTP keeps it right while there is a network,
and a walk has none, so the time to set it is before leaving. The preflight's `clock` line says
whether the kernel holds it to be synchronized and, with systemd-timesyncd, how long ago it last
was. It is a warning at most: a walk whose clock is off still reconciles, because its times agree
with each other. What needs it right is comparing them with somebody else's, a GPS log above all.
When it is not synchronized the preflight proposes this, and `--fix` asks about it:

```bash
sudo timedatectl set-ntp true     # keep it synchronized from now on
timedatectl                       # "System clock synchronized: yes"
```
