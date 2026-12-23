#!/bin/bash
# Proton Mail Bridge container entrypoint (OpenSpec change deploy-to-coolify, design D4).
#
#   run      (default) Bridge without a terminal, and IMAP forwarded from port 11143 to Bridge's 127.0.0.1:1143.
#            SMTP is not forwarded: the app only reads mail.
#   init     one-time set-up: a GPG key and the `pass` store Bridge keeps its vault key in, usage diagnostics
#            and automatic updates off, then Bridge's own command line (login, info, ...). Run it interactively.
#   cert     print Bridge's TLS certificate (cert.pem), for the app's BRIDGE_CERT_PATH file. The private key
#            exported with it never leaves the container.
#   version  print Bridge's version.
# Only one Bridge may use the volume. init and cert start their own, so they refuse while another one holds
# Bridge's lock; run waits for it instead, because a rolling redeploy starts the new container first.
set -euo pipefail

IMAP_PORT=1143
FORWARD_PORT=11143
# Bridge holds an exclusive flock on this file while it runs (go-singleinstance)
LOCK="${HOME}/.cache/protonmail/bridge-v3/bridge-v3.lock"
LOCK_WAIT_SECONDS=120

keychain_ready() {
    [ -f "${HOME}/.password-store/.gpg-id" ]
}

refuse_if_running() {
    if [ -e "${LOCK}" ] && ! flock -n "${LOCK}" true; then
        echo "Bridge is running on this volume: stop proton-bridge first (see deploy/bridge/README.md)." >&2
        exit 1
    fi
}

case "${1:-run}" in
    init)
        refuse_if_running
        if ! keychain_ready; then
            echo "Creating the GPG key and the pass store for Bridge's vault key..."
            # No passphrase: Bridge must start unattended. The volume is what protects it (see README).
            gpg --batch --pinentry-mode loopback --passphrase '' \
                --quick-generate-key "Proton Mail Bridge (ynab-flow) <bridge@localhost>" default default never
            fingerprint="$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr:/ {print $10; exit}')"
            pass init "${fingerprint}"
            # The image pins Bridge's version (updates come from a rebuild), and diagnostics stay off
            printf 'telemetry disable\nupdates autoupdates disable\nexit\n' | bridge --cli >/dev/null 2>&1
        fi
        exec bridge --cli
        ;;
    run)
        if ! keychain_ready; then
            echo "Bridge is not set up: run this image once with 'init' (see deploy/bridge/README.md)." >&2
            exit 1
        fi
        if [ -e "${LOCK}" ] && ! flock -n "${LOCK}" true; then
            echo "Waiting for the previous Bridge to stop (up to ${LOCK_WAIT_SECONDS} s)..."
            if ! flock -w "${LOCK_WAIT_SECONDS}" "${LOCK}" true; then
                echo "Another Bridge still holds ${LOCK}." >&2
                exit 1
            fi
        fi
        bridge --noninteractive &
        bridge_pid=$!
        # Bridge listens on loopback only; the forwarder is what other containers reach
        socat TCP-LISTEN:${FORWARD_PORT},fork,reuseaddr TCP:127.0.0.1:${IMAP_PORT} &
        socat_pid=$!
        trap 'kill -TERM "${bridge_pid}" "${socat_pid}" 2>/dev/null; wait' TERM INT
        # If either process ends, stop the container so the platform restarts it
        set +e
        wait -n "${bridge_pid}" "${socat_pid}"
        status=$?
        kill -TERM "${bridge_pid}" "${socat_pid}" 2>/dev/null
        wait
        exit "${status}"
        ;;
    cert)
        if ! keychain_ready; then
            echo "Bridge is not set up: run this image once with 'init' first." >&2
            exit 1
        fi
        refuse_if_running
        # Bridge v3 keeps its certificate in the vault; its CLI exports it with the private key, which is
        # removed with the temporary directory
        export_dir="$(mktemp -d)"
        trap 'rm -rf "${export_dir}"' EXIT
        printf 'cert export\n%s\nexit\n' "${export_dir}" | bridge --cli >/dev/null 2>&1 || true
        if [ ! -s "${export_dir}/cert.pem" ]; then
            echo "The certificate could not be exported." >&2
            exit 1
        fi
        cat "${export_dir}/cert.pem"
        ;;
    version)
        exec bridge --version
        ;;
    *)
        echo "Usage: bridge-entrypoint [run|init|cert|version]" >&2
        exit 2
        ;;
esac
