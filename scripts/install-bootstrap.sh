#!/usr/bin/env bash
# Safe both from a file and stdin: do not execute a partially delivered script.
_kid_agent_bootstrap() (
    set -euo pipefail
    if [[ $(id -u) == 0 ]]; then echo 'Run this as your normal user, not root.' >&2; exit 1; fi
    if [[ ! -r /etc/os-release ]]; then echo 'Cannot identify this system.' >&2; exit 1; fi
    . /etc/os-release
    case "${ID}:${VERSION_ID:-}" in
        ubuntu:24.04|ubuntu:25.*|ubuntu:26.*)
            native=(python3 git curl ca-certificates bubblewrap desktop-file-utils pkg-config build-essential libcairo2-dev libseccomp2 libgirepository-2.0-dev fonts-noto-color-emoji gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-vte-3.91 gir1.2-webkit-6.0 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good)
            # From 25.10 GTK includes the GStreamer backend in libgtk-4-1.
            [[ $VERSION_ID != 24.04 && $VERSION_ID != 25.04 ]] || native+=(libgtk-4-media-gstreamer)
            manager=(apt-get install --no-upgrade --no-remove);;
        fedora:4[2-9]|fedora:5[0-9])
            native=(python3 git curl ca-certificates bubblewrap desktop-file-utils pkgconf-pkg-config gcc cairo-devel libseccomp glib2-devel google-noto-color-emoji-fonts gtk4 libadwaita vte291-gtk4 webkitgtk6.0 gstreamer1 gstreamer1-plugins-base gstreamer1-plugins-good); manager=(dnf --setopt=defaultyes=True install);;
        *) echo "Unsupported distribution: $PRETTY_NAME. This release targets recent Ubuntu and Fedora." >&2; exit 1;;
    esac
    if [[ ! -r /dev/tty ]]; then echo 'Run in a terminal so you can review prerequisites.' >&2; exit 1; fi
    if [[ $ID == ubuntu ]]; then
        missing=(); for p in "${native[@]}"; do dpkg-query -W -f='${db:Status-Status}' "$p" 2>/dev/null | grep -qx installed || missing+=("$p"); done
    else
        missing=(); for p in "${native[@]}"; do rpm -q "$p" >/dev/null 2>&1 || missing+=("$p"); done
    fi
    if ((${#missing[@]})); then
        printf 'Required native packages not installed:\n  %s\n' "${missing[*]}" >&2
        printf 'Install these packages with sudo (no distribution upgrade)? [Y/n] ' >/dev/tty
        IFS= read -r answer </dev/tty || exit 1
        case ${answer,,} in ''|y|yes) ;; *) exit 1;; esac
        sudo "${manager[@]}" "${missing[@]}" </dev/tty
    fi
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 \
        git -c core.hooksPath=/dev/null clone --quiet --depth=1 --branch main --single-branch \
        https://github.com/jessemcg/kid-agent.git "$tmp/source"
    cd "$tmp/source"
    env -u PYTHONPATH -u PYTHONHOME PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m kid_agent.maintenance.cli --install
    printf '\nOffline Play is installed. Pi itself is installed separately. Wikipedia articles and pictures for Learn need no key.\n'
    printf 'Review the provider terms and optional setup instructions in the Kid Agent README before enabling them.\n'
    env -u PYTHONPATH -u PYTHONHOME PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m kid_agent.agent.openui ||
        printf 'Optional visual setup was not completed. Kid Agent is installed.\n' >&2
)
_kid_agent_bootstrap "$@"
