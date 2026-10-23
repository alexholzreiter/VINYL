#!/usr/bin/env bash
# VINYL installer for Raspberry Pi OS (and other Debian or Ubuntu systems).
#
#   curl -fsSL https://vinyl.klickwerk.digital/install.sh | bash
#
# Installs DarkIce and Icecast from the system's package sources, sets them up for
# the USB audio interface, installs the latest VINYL release and starts everything
# as services. Run it again to update VINYL: settings, the record collection and the
# song memory stay, an existing DarkIce or Icecast setup is left as it is.
#
# Options (or the same as environment variables):
#   --yes                 don't ask, use what was found          (VINYL_YES=1)
#   --version v1.2.0      install this release, not the latest    (VINYL_VERSION)
#   --device plughw:...   ALSA capture device for DarkIce         (VINYL_DEVICE)
#   --dir ~/vinyl         where VINYL lives                       (VINYL_DIR)
#   VINYL_ARCHIVE=/path/to/vinyl.tar.gz installs from a local archive instead.

# Everything is inside main(), so a download cut off halfway runs nothing.
main() {
  set -euo pipefail

  local REPO=alexholzreiter/VINYL
  local STORE=https://apps.apple.com/app/id6824310306
  local VINYL_DIR=${VINYL_DIR:-$HOME/vinyl}
  local VERSION=${VINYL_VERSION:-}
  local DEVICE=${VINYL_DEVICE:-}
  local ARCHIVE=${VINYL_ARCHIVE:-}
  local YES=${VINYL_YES:-}
  local PACKAGES=(ca-certificates curl rsync alsa-utils python3 python3-venv ffmpeg
                  libopenblas0 libchromaprint-tools darkice icecast2 avahi-daemon)

  while [ $# -gt 0 ]; do
    case $1 in
      -y|--yes) YES=1 ;;
      --version) VERSION=$2; shift ;;
      --device) DEVICE=$2; shift ;;
      --dir) VINYL_DIR=$2; shift ;;
      -h|--help) sed -n '2,17p' "${BASH_SOURCE[0]}" 2>/dev/null | sed 's/^# \{0,1\}//'; return 0 ;;
      *) die "Unknown option: $1 (see --help)" ;;
    esac
    shift
  done

  # ── checks ──────────────────────────────────────────────────────────────────
  [ "$(id -u)" -ne 0 ] || die "Please run this as your normal user, not as root – it uses sudo where needed."
  command -v apt-get >/dev/null || die "This installer needs Raspberry Pi OS, Debian or Ubuntu (apt)."
  command -v sudo >/dev/null || die "sudo is missing."
  if [ -e "$VINYL_DIR" ] && [ ! -f "$VINYL_DIR/app.py" ] && [ -n "$(ls -A "$VINYL_DIR" 2>/dev/null)" ]; then
    die "$VINYL_DIR exists and is not a VINYL folder. Choose another one with --dir."
  fi

  local systemd=''
  [ -d /run/systemd/system ] && systemd=1
  local have_icecast='' have_darkice_cfg='' have_vinyl=''
  dpkg -s icecast2 >/dev/null 2>&1 && have_icecast=1
  [ -f /etc/darkice.cfg ] && have_darkice_cfg=1
  [ -f "$VINYL_DIR/app.py" ] && have_vinyl=1
  local missing=() package
  for package in "${PACKAGES[@]}"; do
    dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q 'ok installed' || missing+=("$package")
  done
  local old_version=''
  [ -n "$have_vinyl" ] && old_version=$(sed -n "s/^VERSION = '\(.*\)'.*/\1/p" "$VINYL_DIR/app.py" | head -n 1)

  # ── which release ──────────────────────────────────────────────────────────
  local url
  if [ -n "$ARCHIVE" ]; then
    VERSION=${VERSION:-local}
  else
    if [ -z "$VERSION" ]; then
      VERSION=$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null \
                | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -n 1) || true
    fi
    if [ -n "$VERSION" ]; then
      url="https://github.com/$REPO/archive/refs/tags/$VERSION.tar.gz"
    else
      VERSION=main
      url="https://github.com/$REPO/archive/refs/heads/main.tar.gz"
    fi
  fi

  # ── audio interface ────────────────────────────────────────────────────────
  if [ -z "$have_darkice_cfg" ] && [ -z "$DEVICE" ]; then
    DEVICE=$(pick_device "$YES") || true
  fi

  # ── what will happen ───────────────────────────────────────────────────────
  title "VINYL installer"
  echo "This will:"
  if [ ${#missing[@]} -gt 0 ]; then
    echo "  • install from your system's package sources: ${missing[*]}"
    case " ${missing[*]} " in *" darkice "*|*" icecast2 "*)
      echo "    (DarkIce and Icecast are separate open-source programs under the GNU GPL)" ;; esac
  else
    echo "  • all needed system packages are already installed"
  fi
  if [ -n "$have_icecast" ]; then echo "  • keep your Icecast setup"
  else echo "  • set up Icecast with random passwords, reachable only on this computer"; fi
  if [ -n "$have_darkice_cfg" ]; then echo "  • keep your DarkIce setup (/etc/darkice.cfg)"
  elif [ -n "$DEVICE" ]; then echo "  • set up DarkIce to stream the audio input $DEVICE"
  elif ! command -v arecord >/dev/null; then echo "  • set up DarkIce for your USB audio input"
  else echo "  • skip DarkIce for now: no USB audio input found (plug it in and run this again)"; fi
  if [ -n "$have_vinyl" ] && [ "v$old_version" = "$VERSION" ]; then echo "  • VINYL $VERSION is already installed in $VINYL_DIR – set it up again (settings, collection and memory stay)"
  elif [ -n "$have_vinyl" ]; then echo "  • update VINYL in $VINYL_DIR${old_version:+ from v$old_version} to $VERSION (settings, collection and memory stay)"
  else echo "  • install VINYL $VERSION in $VINYL_DIR"; fi
  [ -n "$systemd" ] && echo "  • start Icecast, DarkIce and VINYL as services that start with the computer"
  echo
  confirm "Continue?" "$YES" || { echo "Nothing was changed."; return 0; }
  sudo -v || die "sudo is needed for the system packages and services."

  # ── packages ───────────────────────────────────────────────────────────────
  local source_pw=''
  if [ -z "$have_icecast" ]; then
    source_pw=$(random_password)
    sudo debconf-set-selections <<EOF
icecast2 icecast2/icecast-setup boolean true
icecast2 icecast2/hostname string localhost
icecast2 icecast2/sourcepassword password $source_pw
icecast2 icecast2/relaypassword password $(random_password)
icecast2 icecast2/adminpassword password $(random_password)
EOF
  fi
  if [ ${#missing[@]} -gt 0 ]; then
    step "Installing ${missing[*]} (this can take a few minutes)"
    sudo apt-get update -qq
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing[@]}" >/dev/null
  fi

  if [ -z "$have_darkice_cfg" ] && [ -z "$DEVICE" ]; then
    DEVICE=$(pick_device "$YES") || true           # arecord may only be here now
  fi

  # ── Icecast ────────────────────────────────────────────────────────────────
  if [ -z "$have_icecast" ]; then
    step "Setting up Icecast"
    # only DarkIce and VINYL on this computer talk to Icecast; listeners go through VINYL
    sudo sed -i '0,/<port>8000<\/port>/s//<port>8000<\/port>\n            <bind-address>127.0.0.1<\/bind-address>/' /etc/icecast2/icecast.xml
    [ -f /etc/default/icecast2 ] && sudo sed -i 's/^ENABLE=.*/ENABLE=true/' /etc/default/icecast2
  fi

  # ── DarkIce ────────────────────────────────────────────────────────────────
  local mount
  if [ -n "$have_darkice_cfg" ]; then
    mount=$(sudo sed -n 's/^[[:space:]]*mountPoint[[:space:]]*=[[:space:]]*\([^[:space:]#]*\).*/\1/p' /etc/darkice.cfg | head -n 1)
  elif [ -n "$DEVICE" ]; then
    step "Setting up DarkIce"
    mount=vinyl.mp3
    [ -n "$source_pw" ] || source_pw=$(sudo sed -n 's:.*<source-password>\(.*\)</source-password>.*:\1:p' /etc/icecast2/icecast.xml | head -n 1)
    sudo sh -c 'umask 077; cat > /etc/darkice.cfg' <<EOF
# DarkIce for VINYL – written by the VINYL installer.
# Streams the turntable to Icecast on this computer; VINYL plays it in the browser.
[general]
duration        = 0
bufferSecs      = 1
reconnect       = yes

[input]
device          = $DEVICE
sampleRate      = 44100
bitsPerSample   = 16
channel         = 2

[icecast2-0]
bitrateMode     = cbr
format          = mp3
bitrate         = 128
server          = localhost
port            = 8000
password        = $source_pw
mountPoint      = $mount
name            = VINYL
description     = Turntable live stream
public          = no
EOF
  fi
  mount=${mount:-vinyl.mp3}
  if [ -n "$systemd" ] && [ -f /etc/darkice.cfg ] && ! systemctl cat darkice >/dev/null 2>&1; then
    sudo tee /etc/systemd/system/darkice.service >/dev/null <<'EOF'
[Unit]
Description=DarkIce: streams the turntable to Icecast
After=network-online.target sound.target icecast2.service
Wants=network-online.target

[Service]
ExecStart=/usr/bin/darkice -c /etc/darkice.cfg
Restart=always
RestartSec=5
Nice=-5

[Install]
WantedBy=multi-user.target
EOF
  fi

  # ── VINYL ──────────────────────────────────────────────────────────────────
  step "Installing VINYL $VERSION"
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  if [ -n "$ARCHIVE" ]; then cp "$ARCHIVE" "$tmp/vinyl.tar.gz"
  else curl -fsSL "$url" -o "$tmp/vinyl.tar.gz" || die "Could not download $url"; fi
  mkdir "$tmp/src"
  tar -xzf "$tmp/vinyl.tar.gz" -C "$tmp/src" --strip-components=1
  [ -f "$tmp/src/app.py" ] || die "The download does not contain VINYL."
  mkdir -p "$VINYL_DIR"
  rsync -a --delete --exclude /.venv --exclude /.env --exclude /data --exclude /.git --exclude /docs \
        "$tmp/src/" "$VINYL_DIR/"
  [ -x "$VINYL_DIR/.venv/bin/python" ] || python3 -m venv "$VINYL_DIR/.venv"
  "$VINYL_DIR/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$VINYL_DIR/requirements.txt"
  if [ ! -f "$VINYL_DIR/.env" ]; then
    sed "s#^VINYL_MOUNT=.*#VINYL_MOUNT=/$mount#" "$VINYL_DIR/.env.example" > "$VINYL_DIR/.env"
  fi

  # ── services ───────────────────────────────────────────────────────────────
  local port
  port=$(sed -n 's/^VINYL_PORT=\([0-9]*\).*/\1/p' "$VINYL_DIR/.env" | head -n 1)
  port=${port:-8080}
  if [ -n "$systemd" ]; then
    step "Starting the services"
    sed "s#/home/__USER__/vinyl#$VINYL_DIR#g; s/__USER__/$USER/g" "$VINYL_DIR/deploy/vinyl.service" \
      | sudo tee /etc/systemd/system/vinyl.service >/dev/null
    sudo systemctl daemon-reload
    sudo systemctl enable --quiet icecast2 vinyl
    sudo systemctl restart icecast2
    if [ -f /etc/darkice.cfg ]; then
      sudo systemctl enable --quiet darkice
      sudo systemctl restart darkice
    fi
    sudo systemctl restart vinyl
    local i
    for i in $(seq 1 30); do
      curl -fs -o /dev/null "http://127.0.0.1:$port/api/info" && break
      sleep 1
    done
    curl -fs -o /dev/null "http://127.0.0.1:$port/api/info" \
      || warn "VINYL did not answer yet. Check with: journalctl -u vinyl -n 50"
  else
    warn "No systemd here – start VINYL yourself: cd $VINYL_DIR && .venv/bin/python app.py"
  fi

  # ── done ───────────────────────────────────────────────────────────────────
  local ip
  ip=$(hostname -I 2>/dev/null | awk '{print $1}') || true
  local name
  name=$(hostname | tr '[:upper:]' '[:lower:]')
  if [ -n "$have_vinyl" ]; then title "VINYL is up to date: $VERSION"
  else title "VINYL $VERSION is ready"; fi
  echo "  Open    http://$name.local:$port${ip:+   or   http://$ip:$port}"
  [ -n "$have_vinyl" ] || echo "  Then    put on a record, click the gear and set an admin password."
  [ -f /etc/darkice.cfg ] || echo "  Audio   no USB audio input yet – plug it in and run this installer again."
  echo "  Update  run the same command again."
  echo "  TV      VINYL Deck for Apple TV finds it by itself: $STORE"
  echo
}

title() { printf '\n\033[1;33m%s\033[0m\n' "$1"; }
step()  { printf '\033[1;33m→\033[0m %s\n' "$1"; }
warn()  { printf '\033[1;31m!\033[0m %s\n' "$1" >&2; }
die()   { warn "$1"; exit 1; }

random_password() { head -c 18 /dev/urandom | base64 | tr -d '/+=\n'; }

# Ask on the terminal even when the script itself arrives through a pipe.
has_tty() { (exec < /dev/tty) 2>/dev/null; }
confirm() {
  [ -n "$2" ] && return 0
  has_tty || die "No terminal to ask on – run it again with --yes to go ahead."
  local answer=''
  read -r -p "$1 [Y/n] " answer < /dev/tty || true
  case $answer in [nN]*) return 1 ;; *) return 0 ;; esac
}

# The capture device for DarkIce: the USB audio input, or the user's choice of several.
pick_device() {
  command -v arecord >/dev/null || return 1
  local lines=() line
  while IFS= read -r line; do lines+=("$line"); done < <(
    arecord -l 2>/dev/null | sed -n 's/^card [0-9]*: \([^ ]*\) \[\(.*\)\], device \([0-9]*\):.*/\1|\2|\3/p' | grep -i usb || true)
  [ ${#lines[@]} -gt 0 ] || return 1
  local choice=1
  if [ ${#lines[@]} -gt 1 ] && [ -z "$1" ] && has_tty; then
    echo "Several USB audio inputs found:" > /dev/tty
    local i
    for i in "${!lines[@]}"; do
      IFS='|' read -r _ name _ <<< "${lines[$i]}"
      echo "  $((i + 1))) $name" > /dev/tty
    done
    read -r -p "Which one is the turntable? [1] " choice < /dev/tty || choice=1
    [[ $choice =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le ${#lines[@]} ] || choice=1
  fi
  local card dev
  IFS='|' read -r card _ dev <<< "${lines[$((choice - 1))]}"
  echo "plughw:CARD=$card,DEV=$dev"
}

main "$@"
